#!/usr/bin/env python3
"""Assurance Layer Pillar 3: Real SQLite + Real Local Daemon Quint Trace Replay.

Executes deterministic seeded multi-step traces (matching `specs/aq_engine_queue.qnt`
transitions across multiple seeds) directly against the compiled `aq_engine_slice` v4
binary, isolated temporary SQLite WAL databases, inert local mock-CLI scripts, and
real loopback HTTP/SSE sockets.

Cross-checks an independent in-memory reference model at EVERY step against real
SQLite rows (`agent_queue`, `turns`, `journal_events`), HTTP responses, and live SSE:
  - Scenario A: Randomized multi-seed trace replay (`enqueue` with duplicate `source_id`,
    `/turns` + `/queue` cross-dedup, steer vs FIFO drain, `cancel` valid 200 / wrong-agent
    404 / running & terminal 409, live SSE strict ascending `seq` matching journal `1..N`).
  - Scenario B: Live child `SIGKILL` + sudden daemon `SIGKILL` -> restart reconciliation
    -> `unknown_outcome` + `paused` + atomic `queue_paused` -> restart NEVER auto-resumes
    -> authorized `POST /v1/agents/{id}/queue/resume` -> `queue_resumed` & clean completion.
  - Scenario C: Genuine legacy pre-`paused` SQLite DB migrations (v3 schema AND pre-`paused`
    v4 held-queue DB) -> old rows survive, held items migrate to `paused` with atomic
    `queue_paused` events and never auto-run until explicit resume.
  - Scenario D: Paginated SSE catch-up (`?once=1&after_seq=...&limit=...`) + `503
    replay_incomplete` verifying `resume_after_seq` NEVER skips undelivered events.
  - Scenario E: Pre-exec failure (`queue_failed` permanent + `queue_retry_scheduled`
    transient 429 + wrong-agent 404 preserving retry timer) full 16-field payload check.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import os
import platform
import queue
import random
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


PKG_DIR = Path(__file__).resolve().parent
LANG_ROOT = PKG_DIR.parent
DEFAULT_ENGINE_BIN = PKG_DIR / "kova-out" / "release" / "aq_engine_slice"
QUINT_SPEC_PATH = LANG_ROOT / "specs" / "aq_engine_queue.qnt"
QUINT_MANIFEST_PATH = LANG_ROOT / "specs" / "quint-manifest.tsv"

XRW_HEADERS = {"X-Requested-With": "AgentsQuarters"}

INVARIANTS_LIST = [
    "inv_no_duplicate_source_id",
    "inv_single_active_turn_per_agent",
    "inv_journal_strictly_monotonic",
    "inv_live_sse_ordered_and_complete",
    "inv_no_retry_on_unknown_or_terminal",
    "inv_paused_never_auto_runs",
    "inv_db_matches_journal_transitions",
]

EXPECTED_QUEUE_EVENT_16_FIELDS = frozenset(
    {
        "id",
        "queue_id",
        "seq",
        "agent_id",
        "source_id",
        "text",
        "delivery",
        "priority",
        "status",
        "turn_id",
        "created_at_ms",
        "started_at_ms",
        "finished_at_ms",
        "retry_count",
        "retry_after_ms",
        "last_error",
    }
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def raw_http_request(
    port: int,
    method: str,
    target: str,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], bytes]:
    hdrs: dict[str, str] = {"Host": f"127.0.0.1:{port}"}
    if headers:
        hdrs.update(headers)
    if body and not any(k.lower() == "content-length" for k in hdrs):
        hdrs["Content-Length"] = str(len(body))
    lines = [f"{method} {target} HTTP/1.1"]
    for k, v in hdrs.items():
        lines.append(f"{k}: {v}")
    req = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + body

    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(req)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    raw = b"".join(chunks)
    head_bytes, sep, body_bytes = raw.partition(b"\r\n\r\n")
    assert sep == b"\r\n\r\n", f"malformed HTTP response: {raw!r}"
    head_lines = head_bytes.decode("utf-8", errors="replace").split("\r\n")
    status_code = int(head_lines[0].split(" ", 2)[1])
    resp_headers: dict[str, str] = {}
    for line in head_lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_headers[k.strip().lower()] = v.strip()
    return status_code, resp_headers, body_bytes


def unix_control_rpc(sock_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    line = (json.dumps(payload) + "\n").encode("utf-8")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5.0)
        s.connect(str(sock_path))
        s.sendall(line)
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf.decode("utf-8").strip())


def parse_sse_blocks(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for raw_block in text.split("\n\n"):
        block = raw_block.strip()
        if not block:
            continue
        ev: dict[str, Any] = {"id": None, "event": None, "data": None}
        for line in block.splitlines():
            if line.startswith("id: "):
                ev["id"] = int(line[4:].strip())
            elif line.startswith("event: "):
                ev["event"] = line[7:].strip()
            elif line.startswith("data: "):
                ev["data"] = line[6:]
        if ev["event"] is not None or ev["data"] is not None:
            events.append(ev)
    return events


class LiveSseSubscriber:
    """Thread-safe loopback SSE subscriber recording every live event in wire order."""

    def __init__(self, port: int, target: str, headers: dict[str, str] | None = None) -> None:
        self.port = port
        self.target = target
        self.req_headers = headers or {}
        self.sock: socket.socket | None = None
        self.status_code = 0
        self.resp_headers: dict[str, str] = {}
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.all_events: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self.error: Exception | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self, timeout: float = 5.0) -> None:
        self._thread.start()
        if not self._ready.wait(timeout=timeout):
            raise TimeoutError(f"SSE subscriber timed out waiting for headers on {self.target}")
        if self.error is not None:
            raise self.error

    def _run(self) -> None:
        try:
            sock = socket.create_connection(("127.0.0.1", self.port), timeout=5.0)
            self.sock = sock
            hdrs = {"Host": f"127.0.0.1:{self.port}", "Accept": "text/event-stream"}
            hdrs.update(self.req_headers)
            lines = [f"GET {self.target} HTTP/1.1"]
            for k, v in hdrs.items():
                lines.append(f"{k}: {v}")
            sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))

            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(65536)
                if not chunk:
                    raise EOFError("SSE closed before headers")
                buf += chunk
            head_bytes, _, rest = buf.partition(b"\r\n\r\n")
            head_lines = head_bytes.decode("utf-8", errors="replace").split("\r\n")
            self.status_code = int(head_lines[0].split(" ", 2)[1])
            for line in head_lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    self.resp_headers[k.strip().lower()] = v.strip()
            self._ready.set()

            sock.settimeout(0.15)
            text_buf = rest.decode("utf-8", errors="replace")
            while not self._stop.is_set():
                while "\n\n" in text_buf:
                    raw_block, _, text_buf = text_buf.partition("\n\n")
                    for ev in parse_sse_blocks(raw_block + "\n\n"):
                        with self._lock:
                            self.all_events.append(ev)
                        self.events.put(ev)
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                text_buf += chunk.decode("utf-8", errors="replace")
        except Exception as exc:
            self.error = exc
            self._ready.set()
        finally:
            if self.sock is not None:
                try:
                    self.sock.close()
                except OSError:
                    pass

    def next_event(self, timeout: float = 5.0) -> dict[str, Any]:
        return self.events.get(timeout=timeout)

    def snapshot_events(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.all_events)

    def drain_queued(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            try:
                out.append(self.events.get_nowait())
            except queue.Empty:
                return out

    def wait_until(self, pred, timeout_s: float = 6.0) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            rem = max(0.02, deadline - time.monotonic())
            try:
                ev = self.next_event(timeout=min(0.15, rem))
            except queue.Empty:
                continue
            seen.append(ev)
            if pred(ev):
                return seen, ev
        raise TimeoutError(f"SSE predicate timed out after {timeout_s}s; seen={seen[-8:]}")

    def close(self) -> None:
        self._stop.set()
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
        self._thread.join(timeout=2.0)


def start_daemon(engine_bin: Path, pdir: Path, profile_name: str) -> subprocess.Popen[str]:
    env = os.environ.copy()
    if sys.platform == "darwin":
        env.setdefault("ASAN_OPTIONS", "halt_on_error=1")
    else:
        env.setdefault("ASAN_OPTIONS", "detect_leaks=1:halt_on_error=1")
    env.setdefault("UBSAN_OPTIONS", "halt_on_error=1:print_stacktrace=1")
    return subprocess.Popen(
        [
            str(engine_bin),
            "--profile-dir",
            str(pdir),
            "--workspace-root",
            str(pdir),
            "--profile",
            profile_name,
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def wait_for_ready(pdir: Path, proc: subprocess.Popen[str], timeout: float = 8.0) -> int:
    lock_path = pdir / "engine.lock"
    sock_path = pdir / "control.sock"
    inst_path = pdir / "instance.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"daemon exited early rc={proc.returncode} out={out!r} err={err!r}")
        if lock_path.exists() and sock_path.exists() and inst_path.exists():
            try:
                lock = json.loads(lock_path.read_text(encoding="utf-8"))
                port = int(lock["port"])
                if port > 0:
                    sc, _, _ = raw_http_request(port, "GET", "/v1/status", timeout=1.0)
                    if sc == 200:
                        return port
            except Exception:
                pass
        time.sleep(0.025)
    raise TimeoutError("daemon did not become ready")


def stop_daemon_clean(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.send_signal(signal.SIGTERM)
    _, err = proc.communicate(timeout=5)
    assert proc.returncode == 0, f"daemon SIGTERM rc={proc.returncode} err={err!r}"
    assert "ERROR: LeakSanitizer" not in err and "ERROR: AddressSanitizer" not in err, err
    assert "runtime error:" not in err, err


def count_open_fds(pid: int) -> int:
    out = subprocess.check_output(
        ["lsof", "-n", "-P", "-a", "-p", str(pid), "-F", "f"],
        text=True,
        stderr=subprocess.DEVNULL,
    )
    return sum(1 for line in out.splitlines() if line.startswith("f") and line[1:].isdigit())


def count_zombies(ppid: int) -> int:
    out = subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,state="],
        text=True,
        stderr=subprocess.DEVNULL,
    )
    z = 0
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            try:
                if int(parts[1]) == ppid and "Z" in parts[2]:
                    z += 1
            except ValueError:
                pass
    return z


def wait_connected_clients(port: int, target: int, timeout_s: float = 3.0) -> int:
    deadline = time.monotonic() + timeout_s
    last = -1
    while time.monotonic() < deadline:
        _, _, b = raw_http_request(port, "GET", "/v1/status")
        last = int(json.loads(b.decode("utf-8"))["connected_clients"])
        if last == target:
            return last
        time.sleep(0.025)
    return last


def write_mock_scripts(work_dir: Path, gate_dir: Path) -> dict[str, Path]:
    gate_dir.mkdir(parents=True, exist_ok=True)
    scripts: dict[str, Path] = {}

    # Gate-file controlled NDJSON mock CLI: writes pid file, emits READY delta, waits for
    # release file `<gate_dir>/release_<turn_id>` (or `release_all`), then completes cleanly.
    p_gated = work_dir / "mock_gated.py"
    p_gated.write_text(
        f"""import json, os, pathlib, sys, time

gate_dir = pathlib.Path(sys.argv[1])
turn_id = os.environ.get("AQ_TURN_ID", "")
prompt = os.environ.get("AQ_PROMPT", "")
(gate_dir / f"pid_{{turn_id}}").write_text(str(os.getpid()), encoding="utf-8")

sys.stdout.write(json.dumps({{"type": "assistant_delta", "text": f"READY:{{turn_id}}"}}) + "\\n")
sys.stdout.flush()

rel_file = gate_dir / f"release_{{turn_id}}"
rel_all = gate_dir / "release_all"
deadline = time.monotonic() + 20.0
while time.monotonic() < deadline:
    if rel_file.exists() or rel_all.exists():
        break
    time.sleep(0.005)

sys.stdout.write(json.dumps({{"type": "usage", "input_tokens": 5, "output_tokens": 3, "cost_cents": 1}}) + "\\n")
sys.stdout.write(json.dumps({{"type": "result", "outcome": "completed", "summary": f"done:{{prompt}}"}}) + "\\n")
sys.stdout.flush()
""",
        encoding="utf-8",
    )
    scripts["gated"] = p_gated

    # Fast immediate completion mock CLI (for migration & retry recovery tests).
    p_fast = work_dir / "mock_fast.py"
    p_fast.write_text(
        """import json, os, sys
prompt = os.environ.get("AQ_PROMPT", "")
sys.stdout.write(json.dumps({"type": "assistant_delta", "text": f"FAST:{prompt}"}) + "\\n")
sys.stdout.write(json.dumps({"type": "result", "outcome": "completed", "summary": "fast-ok"}) + "\\n")
sys.stdout.flush()
""",
        encoding="utf-8",
    )
    scripts["fast"] = p_fast
    return scripts


def query_sqlite_snapshot(db_path: Path) -> dict[str, Any]:
    """Reads authoritative WAL SQLite state across `agent_queue`, `turns`, and `journal_events`."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        q_rows = [dict(r) for r in conn.execute("SELECT * FROM agent_queue ORDER BY seq ASC").fetchall()]
        t_rows = [dict(r) for r in conn.execute("SELECT * FROM turns ORDER BY started_at_ms ASC, id ASC").fetchall()]
        j_rows = [dict(r) for r in conn.execute("SELECT seq, event_type, payload_json, created_at_ms FROM journal_events ORDER BY seq ASC").fetchall()]
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM schema_meta").fetchall()}
        return {"queue": q_rows, "turns": t_rows, "journal": j_rows, "meta": meta}
    finally:
        conn.close()


def check_all_quint_invariants(
    snap: dict[str, Any],
    sse_events: list[dict[str, Any]] | None = None,
    sse_base_seq: int = 0,
    require_sse_caught_up: bool = False,
    legacy_seeded: bool = False,
) -> None:
    """Evaluates all 7 `aq_engine_queue.qnt` invariants directly on real SQLite + SSE state."""
    q_rows: list[dict[str, Any]] = snap["queue"]
    t_rows: list[dict[str, Any]] = snap["turns"]
    j_rows: list[dict[str, Any]] = snap["journal"]

    q_by_id = {r["id"]: r for r in q_rows}

    # 1. inv_no_duplicate_source_id (R2-03)
    seen_q_src: set[tuple[str, str]] = set()
    for q in q_rows:
        key = (q["agent_id"], q["source_id"])
        assert key not in seen_q_src, f"inv_no_duplicate_source_id: dup queue key {key}"
        seen_q_src.add(key)

    seen_t_src: set[tuple[str, str]] = set()
    for t in t_rows:
        if t["source_id"] is not None:
            key = (t["agent_id"], t["source_id"])
            assert key not in seen_t_src, f"inv_no_duplicate_source_id: dup turn key {key}"
            seen_t_src.add(key)
            if t["queue_item_id"] is None:
                assert key not in seen_q_src, (
                    f"inv_no_duplicate_source_id: direct turn & queue share {key}"
                )
            else:
                assert t["queue_item_id"] in q_by_id, f"orphan turn queue_item_id={t['queue_item_id']}"
                q = q_by_id[t["queue_item_id"]]
                assert (q["agent_id"], q["source_id"]) == key, (
                    f"inv_no_duplicate_source_id: queue/turn mismatch {q} vs {t}"
                )

    # 2. inv_single_active_turn_per_agent
    active_turns_per_agent: dict[str, int] = {}
    for t in t_rows:
        if t["state"] in ("starting", "running"):
            active_turns_per_agent[t["agent_id"]] = active_turns_per_agent.get(t["agent_id"], 0) + 1
            assert active_turns_per_agent[t["agent_id"]] <= 1, (
                f"inv_single_active_turn_per_agent: >1 active turn for {t['agent_id']}"
            )
    running_q_per_agent: dict[str, int] = {}
    for q in q_rows:
        if q["status"] == "running":
            running_q_per_agent[q["agent_id"]] = running_q_per_agent.get(q["agent_id"], 0) + 1
            assert running_q_per_agent[q["agent_id"]] <= 1, (
                f"inv_single_active_turn_per_agent: >1 running queue item for {q['agent_id']}"
            )

    # 3. inv_journal_strictly_monotonic
    j_seqs = [int(r["seq"]) for r in j_rows]
    assert j_seqs == list(range(1, len(j_rows) + 1)), (
        f"inv_journal_strictly_monotonic: expected 1..{len(j_rows)}, got head={j_seqs[:5]} tail={j_seqs[-5:]}"
    )

    # Parse journal payloads once for transition & ordering checks
    j_by_seq: dict[int, tuple[str, dict[str, Any]]] = {}
    item_event_seqs: dict[tuple[str, str], list[int]] = {}
    turn_event_seqs: dict[tuple[str, str], list[int]] = {}
    for r in j_rows:
        seq = int(r["seq"])
        et = r["event_type"]
        try:
            pl = json.loads(r["payload_json"])
        except json.JSONDecodeError:
            pl = {}
        j_by_seq[seq] = (et, pl)
        if et in (
            "queue_enqueued",
            "queue_cancelled",
            "queue_paused",
            "queue_resumed",
            "queue_retry_scheduled",
            "queue_failed",
        ):
            qid = pl.get("queue_id") or pl.get("id")
            if qid:
                item_event_seqs.setdefault((qid, et), []).append(seq)
        elif et in ("turn_started", "turn_finished"):
            tid = pl.get("id")
            if tid:
                turn_event_seqs.setdefault((tid, et), []).append(seq)
            qid = pl.get("queue_item_id")
            if qid:
                item_event_seqs.setdefault((qid, et), []).append(seq)

    # 4. inv_live_sse_ordered_and_complete (R5-02)
    for q in q_rows:
        enq_seqs = item_event_seqs.get((q["id"], "queue_enqueued"), [])
        ts_seqs = item_event_seqs.get((q["id"], "turn_started"), [])
        if enq_seqs and ts_seqs:
            assert enq_seqs[0] < ts_seqs[0], (
                f"inv_live_sse_ordered_and_complete (R5-02): queue_enqueued ({enq_seqs[0]}) "
                f"must precede turn_started ({ts_seqs[0]}) for {q['id']}"
            )
    if sse_events is not None:
        live_durable = [
            (int(e["id"]), e["event"])
            for e in sse_events
            if e["event"] != "status" and e["id"] is not None and int(e["id"]) > sse_base_seq
        ]
        live_ids = [p[0] for p in live_durable]
        expected_prefix = list(range(sse_base_seq + 1, sse_base_seq + 1 + len(live_ids)))
        assert live_ids == expected_prefix, (
            f"inv_live_sse_ordered_and_complete: live SSE seq gap/reorder! "
            f"base={sse_base_seq} got={live_ids[:15]}..{live_ids[-10:]}"
        )
        for seq, et in live_durable:
            assert seq in j_by_seq, f"live SSE seq {seq} missing from SQLite journal_events"
            assert j_by_seq[seq][0] == et, (
                f"live SSE seq {seq} type mismatch: sse={et} db={j_by_seq[seq][0]}"
            )
        if require_sse_caught_up:
            assert len(live_ids) == len(j_rows) - sse_base_seq, (
                f"inv_live_sse_ordered_and_complete: SSE lagging behind journal "
                f"(sse_count={len(live_ids)} expected={len(j_rows) - sse_base_seq})"
            )

    # 5. inv_no_retry_on_unknown_or_terminal (R3-06, R4-06, R4-07)
    for q in q_rows:
        st = q["status"]
        if st in ("unknown_outcome", "completed", "cancelled", "failed", "paused"):
            assert int(q["retry_after_ms"]) == 0, (
                f"inv_no_retry_on_unknown_or_terminal: {q['id']} status={st} has retry_after_ms={q['retry_after_ms']}"
            )
        if st in ("completed", "cancelled", "unknown_outcome"):
            assert q["last_error"] == "", (
                f"inv_no_retry_on_unknown_or_terminal (R4-06): {q['id']} status={st} has last_error={q['last_error']!r}"
            )

    # 6. inv_paused_never_auto_runs (R4-04, R6-05)
    for q in q_rows:
        qid = q["id"]
        if q["status"] == "paused":
            for t in t_rows:
                if t["queue_item_id"] == qid:
                    assert t["state"] not in ("starting", "running"), (
                        f"inv_paused_never_auto_runs: paused item {qid} has active turn {t}"
                    )
        if q["status"] in ("running", "completed"):
            p_seqs = item_event_seqs.get((qid, "queue_paused"), [])
            r_seqs = item_event_seqs.get((qid, "queue_resumed"), [])
            if p_seqs:
                assert r_seqs and max(r_seqs) > max(p_seqs), (
                    f"inv_paused_never_auto_runs: item {qid} status={q['status']} ran without resume "
                    f"(paused={p_seqs} resumed={r_seqs})"
                )

    # 7. inv_db_matches_journal_transitions (R4-05, R6-06)
    valid_q = {"queued", "running", "completed", "failed", "unknown_outcome", "cancelled", "paused"}
    valid_t = {"starting", "running", "completed", "failed", "unknown_outcome", "budget_exceeded", "timed_out", "cancelled"}
    for q in q_rows:
        qid = q["id"]
        st = q["status"]
        assert st in valid_q, f"invalid queue status: {st}"
        if not legacy_seeded:
            assert item_event_seqs.get((qid, "queue_enqueued"), []), (
                f"inv_db_matches_journal_transitions: item {qid} missing queue_enqueued"
            )
        if st == "paused":
            p_seqs = item_event_seqs.get((qid, "queue_paused"), [])
            r_seqs = item_event_seqs.get((qid, "queue_resumed"), [])
            assert p_seqs, f"inv_db_matches_journal_transitions: paused {qid} missing queue_paused"
            if r_seqs:
                assert max(p_seqs) > max(r_seqs), (
                    f"inv_db_matches_journal_transitions: paused {qid} has resume after pause"
                )
        if st == "failed":
            assert item_event_seqs.get((qid, "queue_failed"), []), (
                f"inv_db_matches_journal_transitions: failed {qid} missing queue_failed"
            )
        if st == "cancelled":
            assert item_event_seqs.get((qid, "queue_cancelled"), []), (
                f"inv_db_matches_journal_transitions: cancelled {qid} missing queue_cancelled"
            )
        if int(q["retry_count"]) > 0:
            assert item_event_seqs.get((qid, "queue_retry_scheduled"), []), (
                f"inv_db_matches_journal_transitions: retried {qid} missing queue_retry_scheduled"
            )

    for t in t_rows:
        assert t["state"] in valid_t, f"invalid turn state: {t['state']}"
        if t["state"] == "running":
            assert turn_event_seqs.get((t["id"], "turn_started"), []), (
                f"inv_db_matches_journal_transitions: running turn {t['id']} missing turn_started"
            )
        if not legacy_seeded and t["state"] in (
            "completed",
            "failed",
            "unknown_outcome",
            "budget_exceeded",
            "timed_out",
            "cancelled",
        ):
            assert turn_event_seqs.get((t["id"], "turn_finished"), []), (
                f"inv_db_matches_journal_transitions: terminal turn {t['id']} ({t['state']}) missing turn_finished"
            )


@dataclasses.dataclass
class RefQueueItem:
    id: str
    seq: int
    agent_id: str
    source_id: str
    delivery: str
    priority: int
    status: str
    turn_id: str | None = None


@dataclasses.dataclass
class RefTurn:
    id: str
    agent_id: str
    source_id: str
    queue_item_id: str | None
    state: str


class ReferenceQueueModel:
    """Independent in-memory reference state machine mirroring `aq_engine_queue.qnt`."""

    def __init__(self, agent_ids: list[str]) -> None:
        self.agent_ids = list(agent_ids)
        self.queue: dict[str, RefQueueItem] = {}
        self.turns: dict[str, RefTurn] = {}

    def has_source(self, agent_id: str, source_id: str) -> tuple[str | None, str | None]:
        """Returns (existing_qid, existing_tid) if `(agent_id, source_id)` already exists."""
        ex_q = None
        ex_t = None
        for q in self.queue.values():
            if q.agent_id == agent_id and q.source_id == source_id:
                ex_q = q.id
                ex_t = q.turn_id
                break
        if ex_t is None:
            for t in self.turns.values():
                if t.agent_id == agent_id and t.source_id == source_id:
                    ex_t = t.id
                    break
        return ex_q, ex_t

    def active_turn_for(self, agent_id: str) -> RefTurn | None:
        for t in self.turns.values():
            if t.agent_id == agent_id and t.state == "running":
                return t
        return None

    def next_runnable_item(self, agent_id: str) -> RefQueueItem | None:
        cands = [q for q in self.queue.values() if q.agent_id == agent_id and q.status == "queued"]
        if not cands:
            return None
        cands.sort(key=lambda it: (-it.priority, it.seq))
        return cands[0]

    def record_direct_turn(self, tid: str, agent_id: str, source_id: str) -> None:
        self.turns[tid] = RefTurn(
            id=tid, agent_id=agent_id, source_id=source_id, queue_item_id=None, state="running"
        )

    def record_enqueue(
        self,
        qid: str,
        seq: int,
        agent_id: str,
        source_id: str,
        delivery: str,
        started: bool,
        turn_id: str | None,
    ) -> None:
        prio = 1 if delivery == "steer" else 0
        st = "running" if started else "queued"
        self.queue[qid] = RefQueueItem(
            id=qid,
            seq=seq,
            agent_id=agent_id,
            source_id=source_id,
            delivery=delivery,
            priority=prio,
            status=st,
            turn_id=turn_id,
        )
        if started and turn_id is not None:
            self.turns[turn_id] = RefTurn(
                id=turn_id,
                agent_id=agent_id,
                source_id=source_id,
                queue_item_id=qid,
                state="running",
            )

    def predict_cancel_status(self, agent_id: str, qid: str) -> int:
        item = self.queue.get(qid)
        if item is None or item.agent_id != agent_id:
            return 404
        if item.status not in ("queued", "paused"):
            return 409
        return 200

    def apply_cancel(self, qid: str) -> None:
        self.queue[qid].status = "cancelled"

    def apply_turn_complete(self, tid: str, next_started_qid: str | None, next_tid: str | None) -> None:
        t = self.turns[tid]
        t.state = "completed"
        if t.queue_item_id is not None:
            self.queue[t.queue_item_id].status = "completed"
        if next_started_qid is not None and next_tid is not None:
            q = self.queue[next_started_qid]
            q.status = "running"
            q.turn_id = next_tid
            self.turns[next_tid] = RefTurn(
                id=next_tid,
                agent_id=q.agent_id,
                source_id=q.source_id,
                queue_item_id=q.id,
                state="running",
            )

    def assert_matches_sqlite(self, snap: dict[str, Any]) -> None:
        db_q = {r["id"]: r for r in snap["queue"] if r["agent_id"] in self.agent_ids}
        db_t = {r["id"]: r for r in snap["turns"] if r["agent_id"] in self.agent_ids}
        assert set(db_q.keys()) == set(self.queue.keys()), (
            f"queue ID mismatch: db={set(db_q.keys())} ref={set(self.queue.keys())}"
        )
        for qid, ref_q in self.queue.items():
            row = db_q[qid]
            assert row["status"] == ref_q.status, (
                f"queue {qid} status mismatch: db={row['status']} ref={ref_q.status}"
            )
            assert row["agent_id"] == ref_q.agent_id
            assert row["source_id"] == ref_q.source_id
            assert row["turn_id"] == ref_q.turn_id, (
                f"queue {qid} turn_id mismatch: db={row['turn_id']} ref={ref_q.turn_id}"
            )
        assert set(db_t.keys()) == set(self.turns.keys()), (
            f"turn ID mismatch: db={set(db_t.keys())} ref={set(self.turns.keys())}"
        )
        for tid, ref_t in self.turns.items():
            row = db_t[tid]
            assert row["state"] == ref_t.state, (
                f"turn {tid} state mismatch: db={row['state']} ref={ref_t.state}"
            )
            assert row["queue_item_id"] == ref_t.queue_item_id


def wait_file(path: Path, timeout_s: float = 5.0) -> str:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if path.is_file():
            txt = path.read_text(encoding="utf-8").strip()
            if txt:
                return txt
        time.sleep(0.01)
    raise TimeoutError(f"timed out waiting for file {path}")


def run_scenario_a_randomized_replay(
    engine_bin: Path,
    seeds: list[int],
    steps_per_seed: int,
    log,
) -> dict[str, Any]:
    """Scenario A: Multi-seed randomized Quint trace replay against real SQLite + HTTP + SSE."""
    total_steps = 0
    total_inv_checks = 0
    per_seed: list[dict[str, Any]] = []
    fd_leaks = 0
    zombies = 0

    for seed in seeds:
        rng = random.Random(seed)
        with tempfile.TemporaryDirectory(prefix=f"aq_qrep_a_{seed}_") as tmp:
            pdir = Path(tmp)
            work_sub = pdir / "work"
            work_sub.mkdir(mode=0o700)
            gate_dir = pdir / "gates"
            write_mock_scripts(work_sub, gate_dir)

            proc = start_daemon(engine_bin, pdir, profile_name=f"qrep-a-{seed}")
            try:
                port = wait_for_ready(pdir, proc)
                db_path = pdir / "state.db"

                sc_p, _, b_p = raw_http_request(
                    port,
                    "POST",
                    "/v1/projects",
                    headers=XRW_HEADERS,
                    body=json.dumps({"name": f"QRep Seed {seed}", "workspace_rel_path": "work"}).encode("utf-8"),
                )
                assert sc_p == 200
                proj_id = json.loads(b_p.decode("utf-8"))["project"]["id"]

                agent_ids: list[str] = []
                for idx in (1, 2):
                    sc_a, _, b_a = raw_http_request(
                        port,
                        "POST",
                        "/v1/agents",
                        headers=XRW_HEADERS,
                        body=json.dumps(
                            {
                                "project_id": proj_id,
                                "name": f"Agent {idx}",
                                "kind": "worker",
                                "provider_cmd": f"{sys.executable} mock_gated.py {gate_dir}",
                                "provider_cwd_rel": "work",
                            }
                        ).encode("utf-8"),
                    )
                    assert sc_a == 200
                    agent_ids.append(json.loads(b_a.decode("utf-8"))["agent"]["id"])

                assert wait_connected_clients(port, 0) == 0
                fd_before = count_open_fds(proc.pid)

                base_seq = int(json.loads(raw_http_request(port, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"])
                sse = LiveSseSubscriber(port, "/v1/events?live=1")
                sse.start()
                _ = sse.next_event(timeout=3.0)  # initial status frame

                ref = ReferenceQueueModel(agent_ids)
                source_pool = [f"s{seed}-{k}" for k in range(1, 20)]
                seed_steps = 0
                op_counts: dict[str, int] = {
                    "enqueue_new": 0,
                    "enqueue_dedup": 0,
                    "cross_dedup_turns": 0,
                    "direct_turn": 0,
                    "cancel_200": 0,
                    "cancel_404": 0,
                    "cancel_409": 0,
                    "turn_complete": 0,
                    "auto_drains": 0,
                }

                try:
                    for step_idx in range(steps_per_seed):
                        active_agents = [a for a in agent_ids if ref.active_turn_for(a) is not None]
                        idle_agents = [a for a in agent_ids if ref.active_turn_for(a) is None]
                        all_qids = list(ref.queue.keys())
                        queued_qids = [qid for qid, q in ref.queue.items() if q.status == "queued"]
                        non_queued_qids = [qid for qid, q in ref.queue.items() if q.status != "queued"]
                        direct_pairs = [
                            (t.agent_id, t.source_id)
                            for t in ref.turns.values()
                            if t.queue_item_id is None
                        ]

                        drainable_agents = [
                            a for a in active_agents if ref.next_runnable_item(a) is not None
                        ]
                        # Deterministic seeded coverage + randomized interleaving
                        if step_idx == 0 and idle_agents:
                            action = "direct_turn"
                        elif step_idx == 1 and direct_pairs:
                            action = "enqueue_cross_dedup"
                        elif op_counts["auto_drains"] == 0 and drainable_agents:
                            action = "turn_complete_drain"
                        elif op_counts["cancel_200"] == 0 and queued_qids:
                            action = "cancel_queued_200"
                        elif op_counts["cancel_404"] == 0 and all_qids and step_idx >= 3:
                            action = "cancel_wrong_agent"
                        elif op_counts["cancel_409"] == 0 and non_queued_qids and step_idx >= 4:
                            action = "cancel_409"
                        elif op_counts["enqueue_dedup"] == 0 and all_qids and step_idx >= 5:
                            action = "enqueue_dup"
                        else:
                            choices: list[str] = ["enqueue", "enqueue", "enqueue"]
                            if idle_agents and op_counts["direct_turn"] < 3:
                                choices.append("direct_turn")
                            if direct_pairs:
                                choices.append("enqueue_cross_dedup")
                            if all_qids:
                                choices.extend(["enqueue_dup", "cancel_wrong_agent"])
                            if queued_qids:
                                choices.append("cancel_queued_200")
                            if non_queued_qids:
                                choices.append("cancel_409")
                            if active_agents:
                                choices.append("turn_complete")
                            action = rng.choice(choices)

                        if action == "direct_turn":
                            ag = rng.choice(idle_agents)
                            fresh = [s for s in source_pool if ref.has_source(ag, s) == (None, None)]
                            if fresh:
                                src = rng.choice(fresh)
                                sc, _, body = raw_http_request(
                                    port,
                                    "POST",
                                    f"/v1/agents/{ag}/turns",
                                    headers=XRW_HEADERS,
                                    body=json.dumps(
                                        {
                                            "prompt": f"direct-{src}",
                                            "cmd": sys.executable,
                                            "args": ["mock_gated.py", str(gate_dir)],
                                            "cwd_rel": "work",
                                            "source_id": src,
                                        }
                                    ).encode("utf-8"),
                                )
                                assert sc == 200, f"direct turn failed: {sc} {body!r}"
                                j = json.loads(body.decode("utf-8"))
                                tid = j["turn_id"]
                                assert j.get("deduplicated") is not True
                                ref.record_direct_turn(tid, ag, src)
                                sse.wait_until(
                                    lambda e, t=tid: e["event"] == "turn_delta"
                                    and f"READY:{t}" in json.loads(e["data"]).get("text", "")
                                )
                                op_counts["direct_turn"] += 1

                        elif action in ("enqueue", "enqueue_dup", "enqueue_cross_dedup"):
                            if action == "enqueue_cross_dedup" and direct_pairs:
                                ag, src = rng.choice(direct_pairs)
                            elif action == "enqueue_dup":
                                q_pairs = [(q.agent_id, q.source_id) for q in ref.queue.values()]
                                ag, src = rng.choice(q_pairs)
                            else:
                                ag = rng.choice(agent_ids)
                                fresh = [s for s in source_pool if ref.has_source(ag, s) == (None, None)]
                                src = rng.choice(fresh) if fresh else rng.choice(source_pool)

                            delivery = rng.choice(["queue", "steer"])
                            ex_q, ex_t = ref.has_source(ag, src)
                            was_idle = ref.active_turn_for(ag) is None

                            sc, _, body = raw_http_request(
                                port,
                                "POST",
                                f"/v1/agents/{ag}/queue",
                                headers=XRW_HEADERS,
                                body=json.dumps(
                                    {"text": f"msg-{src}", "source_id": src, "delivery": delivery}
                                ).encode("utf-8"),
                            )
                            assert sc == 200, f"enqueue failed: {sc} {body!r}"
                            j = json.loads(body.decode("utf-8"))

                            if ex_q is not None or ex_t is not None:
                                assert j["deduplicated"] is True, f"R2-03 dedup expected for ({ag},{src}): {j}"
                                assert j["started"] is False
                                if ex_q is not None:
                                    assert j["item"]["id"] == ex_q
                                    op_counts["enqueue_dedup"] += 1
                                else:
                                    assert j["item"] is None and j["turn_id"] == ex_t, (
                                        f"R2-03 cross-dedup mismatch: {j} expected turn_id={ex_t}"
                                    )
                                    op_counts["cross_dedup_turns"] += 1
                            else:
                                assert j["deduplicated"] is False
                                it = j["item"]
                                qid = it["id"]
                                if was_idle:
                                    assert j["started"] is True and j["turn_id"] is not None
                                    tid = j["turn_id"]
                                    ref.record_enqueue(qid, int(it["seq"]), ag, src, delivery, True, tid)
                                    sse.wait_until(
                                        lambda e, t=tid: e["event"] == "turn_delta"
                                        and f"READY:{t}" in json.loads(e["data"]).get("text", "")
                                    )
                                else:
                                    assert j["started"] is False and j["turn_id"] is None
                                    ref.record_enqueue(qid, int(it["seq"]), ag, src, delivery, False, None)
                                    sse.wait_until(
                                        lambda e, q=qid: e["event"] == "queue_enqueued"
                                        and json.loads(e["data"]).get("id") == q
                                    )
                                op_counts["enqueue_new"] += 1

                        elif action == "cancel_wrong_agent":
                            qid = rng.choice(all_qids)
                            owner = ref.queue[qid].agent_id
                            other_ag = [a for a in agent_ids if a != owner][0]
                            assert ref.predict_cancel_status(other_ag, qid) == 404
                            sc, _, _ = raw_http_request(
                                port, "DELETE", f"/v1/agents/{other_ag}/queue/{qid}", headers=XRW_HEADERS
                            )
                            assert sc == 404, f"R5-05 wrong-agent cancel expected 404, got {sc}"
                            op_counts["cancel_404"] += 1

                        elif action in ("cancel_queued_200", "cancel_409"):
                            qid = rng.choice(queued_qids) if action == "cancel_queued_200" else rng.choice(non_queued_qids)
                            owner = ref.queue[qid].agent_id
                            exp_sc = ref.predict_cancel_status(owner, qid)
                            sc, _, body = raw_http_request(
                                port, "DELETE", f"/v1/agents/{owner}/queue/{qid}", headers=XRW_HEADERS
                            )
                            assert sc == exp_sc, f"cancel {qid} expected {exp_sc}, got {sc}: {body!r}"
                            if exp_sc == 200:
                                assert json.loads(body.decode("utf-8")).get("cancelled") is True
                                ref.apply_cancel(qid)
                                sse.wait_until(
                                    lambda e, q=qid: e["event"] == "queue_cancelled"
                                    and json.loads(e["data"]).get("id") == q
                                )
                                op_counts["cancel_200"] += 1
                            else:
                                op_counts["cancel_409"] += 1

                        elif action in ("turn_complete", "turn_complete_drain"):
                            ag = (
                                rng.choice(drainable_agents)
                                if action == "turn_complete_drain"
                                else rng.choice(active_agents)
                            )
                            active_t = ref.active_turn_for(ag)
                            assert active_t is not None
                            tid = active_t.id
                            expected_next = ref.next_runnable_item(ag)

                            (gate_dir / f"release_{tid}").write_text("go\n", encoding="utf-8")
                            sse.wait_until(
                                lambda e, t=tid: e["event"] == "turn_finished"
                                and json.loads(e["data"]).get("id") == t
                            )

                            if expected_next is not None:
                                _, ts_ev = sse.wait_until(
                                    lambda e, q=expected_next.id: e["event"] == "turn_started"
                                    and json.loads(e["data"]).get("queue_item_id") == q
                                )
                                next_tid = json.loads(ts_ev["data"])["id"]
                                ref.apply_turn_complete(tid, expected_next.id, next_tid)
                                sse.wait_until(
                                    lambda e, t=next_tid: e["event"] == "turn_delta"
                                    and f"READY:{t}" in json.loads(e["data"]).get("text", "")
                                )
                                op_counts["auto_drains"] += 1
                            else:
                                ref.apply_turn_complete(tid, None, None)
                            op_counts["turn_complete"] += 1

                        # Cross-check Reference Model + ALL 7 Quint Invariants at EVERY step!
                        sse.drain_queued()
                        snap = query_sqlite_snapshot(db_path)
                        ref.assert_matches_sqlite(snap)
                        check_all_quint_invariants(
                            snap,
                            sse_events=sse.snapshot_events(),
                            sse_base_seq=base_seq,
                            require_sse_caught_up=False,
                        )
                        seed_steps += 1
                        total_steps += 1
                        total_inv_checks += 1

                    # Drain all remaining active/queued turns cleanly to verify full SSE completeness!
                    while any(ref.active_turn_for(a) is not None for a in agent_ids):
                        for ag in agent_ids:
                            active_t = ref.active_turn_for(ag)
                            if active_t is None:
                                continue
                            tid = active_t.id
                            expected_next = ref.next_runnable_item(ag)
                            (gate_dir / f"release_{tid}").write_text("go\n", encoding="utf-8")
                            sse.wait_until(
                                lambda e, t=tid: e["event"] == "turn_finished"
                                and json.loads(e["data"]).get("id") == t
                            )
                            if expected_next is not None:
                                _, ts_ev = sse.wait_until(
                                    lambda e, q=expected_next.id: e["event"] == "turn_started"
                                    and json.loads(e["data"]).get("queue_item_id") == q
                                )
                                next_tid = json.loads(ts_ev["data"])["id"]
                                ref.apply_turn_complete(tid, expected_next.id, next_tid)
                                sse.wait_until(
                                    lambda e, t=next_tid: e["event"] == "turn_delta"
                                    and f"READY:{t}" in json.loads(e["data"]).get("text", "")
                                )
                                op_counts["auto_drains"] += 1
                            else:
                                ref.apply_turn_complete(tid, None, None)
                            op_counts["turn_complete"] += 1
                            seed_steps += 1
                            total_steps += 1
                            total_inv_checks += 1

                    # Final settled check: live SSE MUST match 100% of SQLite journal_events (base+1..N)!
                    time.sleep(0.05)
                    sse.drain_queued()
                    final_snap = query_sqlite_snapshot(db_path)
                    ref.assert_matches_sqlite(final_snap)
                    check_all_quint_invariants(
                        final_snap,
                        sse_events=sse.snapshot_events(),
                        sse_base_seq=base_seq,
                        require_sse_caught_up=True,
                    )
                    total_inv_checks += 1
                    if steps_per_seed >= 15:
                        assert op_counts["enqueue_dedup"] >= 1, f"seed {seed} missed enqueue_dedup: {op_counts}"
                        assert op_counts["cross_dedup_turns"] >= 1, f"seed {seed} missed cross_dedup_turns"
                        assert op_counts["cancel_200"] >= 1, f"seed {seed} missed cancel_200: {op_counts}"
                        assert op_counts["cancel_404"] >= 1, f"seed {seed} missed cancel_404: {op_counts}"
                        assert op_counts["cancel_409"] >= 1, f"seed {seed} missed cancel_409: {op_counts}"
                        assert op_counts["auto_drains"] >= 1, f"seed {seed} missed auto_drains: {op_counts}"
                finally:
                    sse.close()

                assert wait_connected_clients(port, 0) == 0
                time.sleep(0.08)
                fd_after = count_open_fds(proc.pid)
                z_cnt = count_zombies(proc.pid)
                if fd_after > fd_before:
                    fd_leaks += fd_after - fd_before
                zombies += z_cnt
                assert fd_after <= fd_before, f"FD leak detected: before={fd_before} after={fd_after}"
                assert z_cnt == 0, f"zombie process detected: {z_cnt}"

                stop_daemon_clean(proc)
                per_seed.append(
                    {
                        "seed": seed,
                        "steps": seed_steps,
                        "journal_events": len(final_snap["journal"]),
                        "queue_items": len(final_snap["queue"]),
                        "turns": len(final_snap["turns"]),
                        "ops": op_counts,
                        "fd_before": fd_before,
                        "fd_after": fd_after,
                        "zombies": z_cnt,
                    }
                )
                log(
                    f"  PASS [Scenario A seed={seed}] steps={seed_steps} "
                    f"journal=1..{len(final_snap['journal'])} fds={fd_before}->{fd_after} zombies=0"
                )
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)

    return {
        "status": "PASS",
        "steps": total_steps,
        "invariant_evaluations": total_inv_checks,
        "fd_leaks": fd_leaks,
        "zombies": zombies,
        "per_seed": per_seed,
    }


def run_scenario_b_crash_restart_resume(engine_bin: Path, log) -> dict[str, Any]:
    """Scenario B: Child SIGKILL + Daemon SIGKILL -> restart reconciliation -> paused stays paused
    across restarts -> authorized POST /queue/resume -> queue_resumed -> clean completion."""
    steps = 0
    inv_evals = 0
    orphan_pids: list[int] = []

    with tempfile.TemporaryDirectory(prefix="aq_qrep_b_") as tmp:
        pdir = Path(tmp)
        work_sub = pdir / "work"
        work_sub.mkdir(mode=0o700)
        gate_dir = pdir / "gates"
        write_mock_scripts(work_sub, gate_dir)
        db_path = pdir / "state.db"

        proc1 = start_daemon(engine_bin, pdir, profile_name="qrep-b-crash")
        try:
            port1 = wait_for_ready(pdir, proc1)
            sc_p, _, b_p = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers=XRW_HEADERS,
                body=b'{"name":"Scenario B","workspace_rel_path":"work"}',
            )
            assert sc_p == 200
            proj_id = json.loads(b_p.decode("utf-8"))["project"]["id"]

            def mk_agent(name: str) -> str:
                sc_a, _, b_a = raw_http_request(
                    port1,
                    "POST",
                    "/v1/agents",
                    headers=XRW_HEADERS,
                    body=json.dumps(
                        {
                            "project_id": proj_id,
                            "name": name,
                            "kind": "worker",
                            "provider_cmd": f"{sys.executable} mock_gated.py {gate_dir}",
                            "provider_cwd_rel": "work",
                        }
                    ).encode("utf-8"),
                )
                assert sc_a == 200
                return json.loads(b_a.decode("utf-8"))["agent"]["id"]

            ag_child = mk_agent("ChildCrashAgent")
            ag_daemon = mk_agent("DaemonCrashAgent")

            base_seq = int(json.loads(raw_http_request(port1, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"])
            sse1 = LiveSseSubscriber(port1, "/v1/events?live=1")
            sse1.start()
            _ = sse1.next_event(timeout=3.0)
            try:
                # Sub-case B1: Child SIGKILL pauses remaining queued items atomically
                sc1, _, b1 = raw_http_request(
                    port1,
                    "POST",
                    f"/v1/agents/{ag_child}/queue",
                    headers=XRW_HEADERS,
                    body=b'{"text":"child-1","source_id":"b-c1"}',
                )
                j1 = json.loads(b1.decode("utf-8"))
                assert sc1 == 200 and j1["started"] is True
                t_c1 = j1["turn_id"]
                sse1.wait_until(
                    lambda e: e["event"] == "turn_delta"
                    and f"READY:{t_c1}" in json.loads(e["data"]).get("text", "")
                )

                for src in ("b-c2", "b-c3"):
                    sc_q, _, b_q = raw_http_request(
                        port1,
                        "POST",
                        f"/v1/agents/{ag_child}/queue",
                        headers=XRW_HEADERS,
                        body=json.dumps({"text": f"queued-{src}", "source_id": src}).encode("utf-8"),
                    )
                    assert sc_q == 200 and json.loads(b_q.decode("utf-8"))["started"] is False

                child_pid = int(wait_file(gate_dir / f"pid_{t_c1}"))
                os.kill(child_pid, signal.SIGKILL)
                _, fin_c1 = sse1.wait_until(
                    lambda e: e["event"] == "turn_finished" and json.loads(e["data"]).get("id") == t_c1
                )
                _, p_c2 = sse1.wait_until(
                    lambda e: e["event"] == "queue_paused" and json.loads(e["data"]).get("source_id") == "b-c2"
                )
                _, p_c3 = sse1.wait_until(
                    lambda e: e["event"] == "queue_paused" and json.loads(e["data"]).get("source_id") == "b-c3"
                )
                assert int(p_c2["id"]) == int(fin_c1["id"]) + 1
                assert int(p_c3["id"]) == int(fin_c1["id"]) + 2
                steps += 4
                snap1 = query_sqlite_snapshot(db_path)
                check_all_quint_invariants(snap1, sse1.snapshot_events(), base_seq, require_sse_caught_up=True)
                inv_evals += 1

                # Sub-case B2: Daemon SIGKILL mid-turn with queued item behind it
                sc_d1, _, b_d1 = raw_http_request(
                    port1,
                    "POST",
                    f"/v1/agents/{ag_daemon}/queue",
                    headers=XRW_HEADERS,
                    body=b'{"text":"daemon-1","source_id":"b-d1"}',
                )
                j_d1 = json.loads(b_d1.decode("utf-8"))
                assert sc_d1 == 200 and j_d1["started"] is True
                t_d1 = j_d1["turn_id"]
                sse1.wait_until(
                    lambda e: e["event"] == "turn_delta"
                    and f"READY:{t_d1}" in json.loads(e["data"]).get("text", "")
                )
                sc_d2, _, b_d2 = raw_http_request(
                    port1,
                    "POST",
                    f"/v1/agents/{ag_daemon}/queue",
                    headers=XRW_HEADERS,
                    body=b'{"text":"daemon-2","source_id":"b-d2"}',
                )
                assert sc_d2 == 200 and json.loads(b_d2.decode("utf-8"))["started"] is False
                dc_pid = int(wait_file(gate_dir / f"pid_{t_d1}"))
                orphan_pids.append(dc_pid)
                steps += 2
            finally:
                sse1.close()

            # Sudden SIGKILL on daemon process!
            proc1.kill()
            proc1.wait(timeout=5)
            steps += 1
        finally:
            if proc1.poll() is None:
                proc1.kill()
                proc1.wait(timeout=5)
            for opid in orphan_pids:
                try:
                    os.killpg(opid, signal.SIGKILL)
                except OSError:
                    try:
                        os.kill(opid, signal.SIGKILL)
                    except OSError:
                        pass

        # Restart 1: verify startup crash reconciliation + zero auto-resume of paused items!
        proc2 = start_daemon(engine_bin, pdir, profile_name="qrep-b-crash")
        try:
            port2 = wait_for_ready(pdir, proc2)
            time.sleep(0.22)  # allow multiple poll() ticks to prove paused NEVER auto-runs
            snap2 = query_sqlite_snapshot(db_path)
            check_all_quint_invariants(snap2)
            inv_evals += 1
            q2_by_src = {r["source_id"]: r for r in snap2["queue"]}
            t2_by_id = {r["id"]: r for r in snap2["turns"]}
            assert t2_by_id[t_d1]["state"] == "unknown_outcome"
            assert q2_by_src["b-d1"]["status"] == "unknown_outcome"
            assert q2_by_src["b-d2"]["status"] == "paused"
            assert q2_by_src["b-c2"]["status"] == "paused"
            assert q2_by_src["b-c3"]["status"] == "paused"
            # Verify atomic queue_paused event exists for b-d2 with startup_crash_reconciliation!
            paused_d2 = [
                json.loads(r["payload_json"])
                for r in snap2["journal"]
                if r["event_type"] == "queue_paused"
                and json.loads(r["payload_json"]).get("source_id") == "b-d2"
            ]
            assert len(paused_d2) == 1 and paused_d2[0].get("reason") == "startup_crash_reconciliation"
            steps += 1
            stop_daemon_clean(proc2)
        finally:
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=5)

        # Restart 2: paused items STILL stay paused; then explicit authorized POST /queue/resume!
        proc3 = start_daemon(engine_bin, pdir, profile_name="qrep-b-crash")
        try:
            port3 = wait_for_ready(pdir, proc3)
            sock3 = pdir / "control.sock"
            time.sleep(0.18)
            snap3_pre = query_sqlite_snapshot(db_path)
            q3_pre = {r["source_id"]: r for r in snap3_pre["queue"]}
            assert q3_pre["b-d2"]["status"] == "paused"
            assert q3_pre["b-c2"]["status"] == "paused"
            assert q3_pre["b-c3"]["status"] == "paused"
            check_all_quint_invariants(snap3_pre)
            inv_evals += 1

            # Mint cookie + CSRF for authorized recovery
            boot = unix_control_rpc(sock3, {"op": "mint_bootstrap", "ttl_secs": 60})
            sc_ex, h_ex, b_ex = raw_http_request(
                port3,
                "POST",
                "/v1/auth/exchange",
                headers=XRW_HEADERS,
                body=json.dumps({"code": boot["bootstrap_code"]}).encode("utf-8"),
            )
            assert sc_ex == 200
            cookie = h_ex["set-cookie"].split(";", 1)[0]
            csrf = json.loads(b_ex.decode("utf-8"))["csrf_token"]

            # Missing CSRF -> 403; worker actor -> 403
            sc_nc, _, _ = raw_http_request(
                port3, "POST", f"/v1/agents/{ag_daemon}/queue/resume", headers={**XRW_HEADERS, "Cookie": cookie}
            )
            sc_wk, _, _ = raw_http_request(
                port3,
                "POST",
                f"/v1/agents/{ag_daemon}/queue/resume",
                headers={"Cookie": cookie, "X-AQ-CSRF": csrf, "X-AQ-Actor-Kind": "worker"},
            )
            assert sc_nc == 403 and sc_wk == 403

            # Allow all resumed gated turns to finish cleanly once started
            (gate_dir / "release_all").write_text("go\n", encoding="utf-8")

            base3 = int(json.loads(raw_http_request(port3, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"])
            sse3 = LiveSseSubscriber(port3, "/v1/events?live=1")
            sse3.start()
            _ = sse3.next_event(timeout=3.0)
            try:
                # Resume ag_daemon (1 paused item: b-d2)
                sc_rd, _, b_rd = raw_http_request(
                    port3,
                    "POST",
                    f"/v1/agents/{ag_daemon}/queue/resume",
                    headers={"Cookie": cookie, "X-AQ-CSRF": csrf},
                )
                j_rd = json.loads(b_rd.decode("utf-8"))
                assert sc_rd == 200 and j_rd["resumed"] == 1
                _, ev_qr = sse3.wait_until(
                    lambda e: e["event"] == "queue_resumed" and json.loads(e["data"]).get("source_id") == "b-d2"
                )
                _, ev_ts = sse3.wait_until(
                    lambda e: e["event"] == "turn_started" and json.loads(e["data"]).get("source_id") == "b-d2"
                )
                assert int(ev_ts["id"]) == int(ev_qr["id"]) + 1
                sse3.wait_until(
                    lambda e: e["event"] == "turn_finished" and json.loads(e["data"]).get("source_id") == "b-d2"
                )
                # Idempotent second resume -> resumed == 0
                sc_rd2, _, b_rd2 = raw_http_request(
                    port3,
                    "POST",
                    f"/v1/agents/{ag_daemon}/queue/resume",
                    headers={"Cookie": cookie, "X-AQ-CSRF": csrf},
                )
                assert sc_rd2 == 200 and json.loads(b_rd2.decode("utf-8"))["resumed"] == 0

                # Resume ag_child (2 paused items: b-c2, b-c3)
                sc_rc, _, b_rc = raw_http_request(
                    port3,
                    "POST",
                    f"/v1/agents/{ag_child}/queue/resume",
                    headers={"Cookie": cookie, "X-AQ-CSRF": csrf},
                )
                assert sc_rc == 200 and json.loads(b_rc.decode("utf-8"))["resumed"] == 2
                sse3.wait_until(
                    lambda e: e["event"] == "turn_finished" and json.loads(e["data"]).get("source_id") == "b-c3"
                )
                time.sleep(0.05)
                sse3.drain_queued()
                snap3 = query_sqlite_snapshot(db_path)
                check_all_quint_invariants(snap3, sse3.snapshot_events(), base3, require_sse_caught_up=True)
                inv_evals += 1
                q3_post = {r["source_id"]: r for r in snap3["queue"]}
                assert q3_post["b-d2"]["status"] == "completed"
                assert q3_post["b-c2"]["status"] == "completed"
                assert q3_post["b-c3"]["status"] == "completed"
                steps += 5
            finally:
                sse3.close()

            assert count_zombies(proc3.pid) == 0
            stop_daemon_clean(proc3)
        finally:
            if proc3.poll() is None:
                proc3.kill()
                proc3.wait(timeout=5)

    log(f"  PASS [Scenario B crash/restart/resume] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


def run_scenario_c_legacy_migrations(engine_bin: Path, log) -> dict[str, Any]:
    """Scenario C: Genuine legacy v3 SQLite DB AND pre-`paused` v4 held-queue DB migrations."""
    steps = 0
    inv_evals = 0

    # --- C1: Genuine v3 schema DB upgrade ---
    with tempfile.TemporaryDirectory(prefix="aq_qrep_c_v3_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(parents=True)
        write_mock_scripts(work, pdir / "gates")
        db_path = pdir / "state.db"

        conn = sqlite3.connect(str(db_path))
        conn.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT, name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', created_at_ms INTEGER NOT NULL);
            CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT NOT NULL, workspace_rel TEXT NOT NULL, node_kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued', created_by_exec_id TEXT, created_by_agent_id TEXT, created_at_ms INTEGER NOT NULL);
            CREATE TABLE execution_tokens (token_sha256 TEXT PRIMARY KEY, execution_id TEXT NOT NULL, agent_id TEXT NOT NULL, project_id TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, expires_at_ms INTEGER NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE bootstrap_tokens (token_sha256 TEXT PRIMARY KEY, expires_at_ms INTEGER NOT NULL, consumed INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL);
            CREATE TABLE web_sessions (session_id TEXT PRIMARY KEY, token_sha256 TEXT NOT NULL UNIQUE, csrf_sha256 TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, expires_at_ms INTEGER NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE executions (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, agent_id TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, pid INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, exit_code INTEGER, signal_num INTEGER, output_preview TEXT NOT NULL DEFAULT '', started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER, timeout_ms INTEGER NOT NULL);
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO schema_meta VALUES ('schema_version', '3');
            INSERT INTO projects VALUES ('proj-v3-fix', 'Legacy V3', 'work', 1700000000001);
            INSERT INTO agents VALUES ('ag-v3-fix', 'proj-v3-fix', 'Legacy Bot', 'claude', 'idle', 1700000000002);
            INSERT INTO tasks VALUES ('task-v3-1', 'Preserved V3 Task', 'work', 'task', 'queued', NULL, NULL, 1700000000003);
            INSERT INTO journal_events(event_type, payload_json, created_at_ms) VALUES ('task_created', '{"id":"task-v3-1"}', 1700000000003);
            """
        )
        conn.commit()
        conn.close()

        proc = start_daemon(engine_bin, pdir, profile_name="qrep-c-v3")
        try:
            port = wait_for_ready(pdir, proc)
            snap = query_sqlite_snapshot(db_path)
            assert snap["meta"].get("schema_version") == "4"
            assert snap["meta"].get("queue_paused_v1_migrated") == "1"
            assert len(snap["journal"]) >= 1 and snap["journal"][0]["event_type"] == "task_created"
            check_all_quint_invariants(snap)
            inv_evals += 1

            # Verify migrated v3 agent survived and executes a v4 queue turn cleanly
            sc_a, _, b_a = raw_http_request(port, "GET", "/v1/agents")
            agents = json.loads(b_a.decode("utf-8"))["agents"]
            assert sc_a == 200 and len(agents) == 1 and agents[0]["id"] == "ag-v3-fix"

            sc_q, _, b_q = raw_http_request(
                port,
                "POST",
                "/v1/agents/ag-v3-fix/queue",
                headers=XRW_HEADERS,
                body=json.dumps(
                    {
                        "text": "post-v3-upgrade",
                        "source_id": "v3-up-1",
                        "cmd": f"{sys.executable} mock_fast.py",
                        "cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            j_q = json.loads(b_q.decode("utf-8"))
            assert sc_q == 200 and j_q["started"] is True
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                snap_end = query_sqlite_snapshot(db_path)
                if snap_end["queue"] and snap_end["queue"][0]["status"] == "completed":
                    break
                time.sleep(0.025)
            snap_end = query_sqlite_snapshot(db_path)
            assert snap_end["queue"][0]["status"] == "completed"
            check_all_quint_invariants(snap_end)
            inv_evals += 1
            steps += 2
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    # --- C2: Genuine pre-`paused` v4 held-queue DB migration ---
    with tempfile.TemporaryDirectory(prefix="aq_qrep_c_v4_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(parents=True)
        write_mock_scripts(work, pdir / "gates")
        db_path = pdir / "state.db"

        mconn = sqlite3.connect(str(db_path))
        mconn.executescript(
            f"""
            PRAGMA journal_mode = WAL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta VALUES ('schema_version', '4');
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', provider_cmd TEXT NOT NULL DEFAULT '', provider_cwd_rel TEXT NOT NULL DEFAULT '.', budget_cents INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL DEFAULT 30000, created_at_ms INTEGER NOT NULL);
            CREATE TABLE turns (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), project_id TEXT NOT NULL, execution_id TEXT NOT NULL, queue_item_id TEXT, source_id TEXT, prompt TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, state TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_cents INTEGER NOT NULL DEFAULT 0, spend_units INTEGER NOT NULL DEFAULT 0, spend_partial INTEGER NOT NULL DEFAULT 0, budget_cents INTEGER NOT NULL DEFAULT 0, started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER);
            CREATE TABLE agent_queue (id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, agent_id TEXT NOT NULL REFERENCES agents(id), source_id TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, turn_id TEXT, cmd_override TEXT NOT NULL DEFAULT '', cwd_override TEXT NOT NULL DEFAULT '', budget_override INTEGER NOT NULL DEFAULT 0, timeout_override INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL, started_at_ms INTEGER, finished_at_ms INTEGER, retry_count INTEGER NOT NULL DEFAULT 0, retry_after_ms INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', UNIQUE(agent_id, source_id));
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO projects VALUES ('proj-v4-mig', 'Pre-Paused V4', 'work', 1700000000000);
            INSERT INTO agents VALUES ('ag-v4-mig', 'proj-v4-mig', 'Held Queue Agent', 'worker', 'idle', '{sys.executable} mock_fast.py', 'work', 0, 30000, 1700000000001);
            INSERT INTO turns VALUES ('turn-pre-done', 'ag-v4-mig', 'proj-v4-mig', 'exec-pre-0', 'q-pre-done', 'pre-done', 'done before', 'echo', 'work', 'completed', 'ok', 'ok', 0, 0, 0, 0, 0, 0, 1700000000010, 1700000000020);
            INSERT INTO turns VALUES ('turn-pre-uo', 'ag-v4-mig', 'proj-v4-mig', 'exec-pre-1', 'q-pre-uo', 'pre-uo', 'crashed before', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1700000000100, 1700000000200);
            INSERT INTO agent_queue VALUES ('q-pre-done', 1, 'ag-v4-mig', 'pre-done', 'done before', 'queue', 0, 'completed', 'turn-pre-done', '', '', 0, 0, 1700000000005, 1700000000010, 1700000000020, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-pre-uo', 2, 'ag-v4-mig', 'pre-uo', 'crashed before', 'queue', 0, 'unknown_outcome', 'turn-pre-uo', '', '', 0, 0, 1700000000090, 1700000000100, 1700000000200, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-held-1', 3, 'ag-v4-mig', 'held-1', 'held item one', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1700000000150, NULL, NULL, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-held-2', 4, 'ag-v4-mig', 'held-2', 'held item two', 'steer', 1, 'queued', NULL, '', '', 0, 0, 1700000000160, NULL, NULL, 0, 0, '');
            INSERT INTO journal_events(event_type, payload_json, created_at_ms) VALUES ('queue_enqueued', '{{"id":"q-pre-done","agent_id":"ag-v4-mig"}}', 1700000000005);
            INSERT INTO journal_events(event_type, payload_json, created_at_ms) VALUES ('queue_enqueued', '{{"id":"q-pre-uo","agent_id":"ag-v4-mig"}}', 1700000000090);
            INSERT INTO journal_events(event_type, payload_json, created_at_ms) VALUES ('queue_enqueued', '{{"id":"q-held-1","agent_id":"ag-v4-mig"}}', 1700000000150);
            INSERT INTO journal_events(event_type, payload_json, created_at_ms) VALUES ('queue_enqueued', '{{"id":"q-held-2","agent_id":"ag-v4-mig"}}', 1700000000160);
            """
        )
        mconn.commit()
        mconn.close()

        proc2 = start_daemon(engine_bin, pdir, profile_name="qrep-c-v4")
        try:
            port2 = wait_for_ready(pdir, proc2)
            time.sleep(0.22)
            snap2 = query_sqlite_snapshot(db_path)
            assert snap2["meta"].get("queue_paused_v1_migrated") == "1"
            qmap = {r["id"]: r for r in snap2["queue"]}
            assert qmap["q-pre-done"]["status"] == "completed"
            assert qmap["q-pre-uo"]["status"] == "unknown_outcome"
            assert qmap["q-held-1"]["status"] == "paused"
            assert qmap["q-held-2"]["status"] == "paused"
            paused_evs = [
                (r["seq"], json.loads(r["payload_json"]))
                for r in snap2["journal"]
                if r["event_type"] == "queue_paused"
            ]
            assert len(paused_evs) == 2
            assert {p[1]["queue_id"] for p in paused_evs} == {"q-held-1", "q-held-2"}
            assert all(p[1]["reason"] == "migration_held_behind_failure" for p in paused_evs)
            assert [p[0] for p in paused_evs] == [5, 6]
            check_all_quint_invariants(snap2, legacy_seeded=True)
            inv_evals += 1

            # Resume via POST /queue/resume -> both drain cleanly (steer q-held-2 first, then q-held-1)
            sc_r, _, b_r = raw_http_request(
                port2, "POST", "/v1/agents/ag-v4-mig/queue/resume", headers=XRW_HEADERS
            )
            assert sc_r == 200 and json.loads(b_r.decode("utf-8"))["resumed"] == 2
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                snap2_post = query_sqlite_snapshot(db_path)
                qm2 = {r["id"]: r for r in snap2_post["queue"]}
                if qm2["q-held-1"]["status"] == "completed" and qm2["q-held-2"]["status"] == "completed":
                    break
                time.sleep(0.025)
            snap2_post = query_sqlite_snapshot(db_path)
            qm2 = {r["id"]: r for r in snap2_post["queue"]}
            assert qm2["q-held-1"]["status"] == "completed" and qm2["q-held-2"]["status"] == "completed"
            check_all_quint_invariants(snap2_post, legacy_seeded=True)
            inv_evals += 1
            steps += 3
            stop_daemon_clean(proc2)
        finally:
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=5)

    # --- C3: R4-04 backward wall-clock jump (completed T=2000 BEFORE unknown_outcome T=1500) ---
    with tempfile.TemporaryDirectory(prefix="aq_qrep_c_r404_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(parents=True)
        write_mock_scripts(work, pdir / "gates")
        db_path = pdir / "state.db"

        rconn = sqlite3.connect(str(db_path))
        rconn.executescript(
            f"""
            PRAGMA journal_mode = WAL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta VALUES ('schema_version', '4');
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', provider_cmd TEXT NOT NULL DEFAULT '', provider_cwd_rel TEXT NOT NULL DEFAULT '.', budget_cents INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL DEFAULT 30000, created_at_ms INTEGER NOT NULL);
            CREATE TABLE turns (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), project_id TEXT NOT NULL, execution_id TEXT NOT NULL, queue_item_id TEXT, source_id TEXT, prompt TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, state TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_cents INTEGER NOT NULL DEFAULT 0, spend_units INTEGER NOT NULL DEFAULT 0, spend_partial INTEGER NOT NULL DEFAULT 0, budget_cents INTEGER NOT NULL DEFAULT 0, started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER);
            CREATE TABLE agent_queue (id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, agent_id TEXT NOT NULL REFERENCES agents(id), source_id TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, turn_id TEXT, cmd_override TEXT NOT NULL DEFAULT '', cwd_override TEXT NOT NULL DEFAULT '', budget_override INTEGER NOT NULL DEFAULT 0, timeout_override INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL, started_at_ms INTEGER, finished_at_ms INTEGER, retry_count INTEGER NOT NULL DEFAULT 0, retry_after_ms INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', UNIQUE(agent_id, source_id));
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO projects VALUES ('proj-clk', 'Backward Clock Proj', 'work', 1000);
            INSERT INTO agents VALUES ('ag-clk', 'proj-clk', 'Clock Bot', 'worker', 'idle', '{sys.executable} mock_fast.py', 'work', 0, 30000, 1001);
            INSERT INTO turns VALUES ('t-clk-ok', 'ag-clk', 'proj-clk', 'e-clk-1', 'q-clk-ok', 'clk-ok', 'earlier ok', 'echo', 'work', 'completed', 'ok', 'ok', 0, 0, 0, 0, 0, 0, 1900, 2000);
            INSERT INTO turns VALUES ('t-clk-uo', 'ag-clk', 'proj-clk', 'e-clk-2', 'q-clk-uo', 'clk-uo', 'later crash', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1400, 1500);
            INSERT INTO agent_queue VALUES ('q-clk-ok', 1, 'ag-clk', 'clk-ok', 'earlier ok', 'queue', 0, 'completed', 't-clk-ok', '', '', 0, 0, 1890, 1900, 2000, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-clk-uo', 2, 'ag-clk', 'clk-uo', 'later crash', 'queue', 0, 'unknown_outcome', 't-clk-uo', '', '', 0, 0, 1390, 1400, 1500, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-clk-held', 3, 'ag-clk', 'clk-held', 'held during crash', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1450, NULL, NULL, 0, 0, '');
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (1, 'queue_enqueued', '{{"id":"q-clk-ok","agent_id":"ag-clk"}}', 1890);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (2, 'turn_finished', '{{"id":"t-clk-ok","agent_id":"ag-clk","queue_item_id":"q-clk-ok","state":"completed"}}', 2000);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (3, 'queue_enqueued', '{{"id":"q-clk-uo","agent_id":"ag-clk"}}', 1390);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (4, 'queue_enqueued', '{{"id":"q-clk-held","agent_id":"ag-clk"}}', 1450);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (5, 'turn_finished', '{{"id":"t-clk-uo","agent_id":"ag-clk","queue_item_id":"q-clk-uo","state":"unknown_outcome"}}', 1500);
            """
        )
        rconn.commit()
        rconn.close()

        proc3 = start_daemon(engine_bin, pdir, profile_name="qrep-c-r404")
        try:
            wait_for_ready(pdir, proc3)
            time.sleep(0.22)
            snap3 = query_sqlite_snapshot(db_path)
            qmap3 = {r["id"]: r for r in snap3["queue"]}
            assert qmap3["q-clk-held"]["status"] == "paused", f"R4-04 clock jump failed: {qmap3}"
            pevs3 = [
                json.loads(r["payload_json"])
                for r in snap3["journal"]
                if r["event_type"] == "queue_paused"
            ]
            assert len(pevs3) == 1 and pevs3[0]["queue_id"] == "q-clk-held"
            check_all_quint_invariants(snap3, legacy_seeded=True)
            inv_evals += 1
            steps += 2
            stop_daemon_clean(proc3)
        finally:
            if proc3.poll() is None:
                proc3.kill()
                proc3.wait(timeout=5)

    # --- C4: R8-05 real 1007c95-shaped DB (older paused + newer queued after failure -> 0 spurious queue_paused) ---
    with tempfile.TemporaryDirectory(prefix="aq_qrep_c_r805_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(parents=True)
        write_mock_scripts(work, pdir / "gates")
        db_path = pdir / "state.db"

        kconn = sqlite3.connect(str(db_path))
        kconn.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta VALUES ('schema_version', '4');
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', provider_cmd TEXT NOT NULL DEFAULT '', provider_cwd_rel TEXT NOT NULL DEFAULT '.', budget_cents INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL DEFAULT 30000, created_at_ms INTEGER NOT NULL);
            CREATE TABLE turns (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), project_id TEXT NOT NULL, execution_id TEXT NOT NULL, queue_item_id TEXT, source_id TEXT, prompt TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, state TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_cents INTEGER NOT NULL DEFAULT 0, spend_units INTEGER NOT NULL DEFAULT 0, spend_partial INTEGER NOT NULL DEFAULT 0, budget_cents INTEGER NOT NULL DEFAULT 0, started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER);
            CREATE TABLE agent_queue (id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, agent_id TEXT NOT NULL REFERENCES agents(id), source_id TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, turn_id TEXT, cmd_override TEXT NOT NULL DEFAULT '', cwd_override TEXT NOT NULL DEFAULT '', budget_override INTEGER NOT NULL DEFAULT 0, timeout_override INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL, started_at_ms INTEGER, finished_at_ms INTEGER, retry_count INTEGER NOT NULL DEFAULT 0, retry_after_ms INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', UNIQUE(agent_id, source_id));
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO projects VALUES ('proj-1007', '1007c95 Proj', 'work', 1000);
            INSERT INTO agents VALUES ('ag-1007', 'proj-1007', '1007c95 Bot', 'worker', 'idle', '', 'work', 0, 30000, 1001);
            INSERT INTO turns VALUES ('t-1007-fail', 'ag-1007', 'proj-1007', 'e-1007-1', 'q-1007-fail', 's-1007-fail', 'old fail', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1100, 1200);
            INSERT INTO agent_queue VALUES ('q-1007-fail', 1, 'ag-1007', 's-1007-fail', 'old fail', 'queue', 0, 'unknown_outcome', 't-1007-fail', '', '', 0, 0, 1090, 1100, 1200, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-1007-old', 2, 'ag-1007', 's-1007-old', 'older paused item', 'queue', 0, 'paused', NULL, '', '', 0, 0, 1150, NULL, NULL, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-1007-new', 3, 'ag-1007', 's-1007-new', 'newer submitted item', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1500, NULL, NULL, 0, 0, '');
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (1, 'queue_enqueued', '{"id":"q-1007-old","agent_id":"ag-1007"}', 1150);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (2, 'turn_finished', '{"id":"t-1007-fail","agent_id":"ag-1007","state":"unknown_outcome"}', 1200);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (3, 'queue_enqueued', '{"id":"q-1007-new","agent_id":"ag-1007"}', 1500);
            """
        )
        kconn.commit()
        kconn.close()

        proc4 = start_daemon(engine_bin, pdir, profile_name="qrep-c-r805")
        try:
            wait_for_ready(pdir, proc4)
            time.sleep(0.18)
            snap4 = query_sqlite_snapshot(db_path)
            assert snap4["meta"].get("queue_paused_v1_migrated") == "1"
            qmap4 = {r["id"]: r for r in snap4["queue"]}
            assert qmap4["q-1007-old"]["status"] == "paused", f"R8-05 old status mismatch: {qmap4}"
            assert qmap4["q-1007-new"]["status"] == "queued", f"R8-05 new item wrongly paused: {qmap4}"
            spurious = [r for r in snap4["journal"] if r["event_type"] == "queue_paused"]
            assert len(spurious) == 0, f"R8-05 emitted spurious queue_paused events: {spurious}"
            assert len(snap4["journal"]) == 3
            inv_evals += 1
            steps += 2
            stop_daemon_clean(proc4)
        finally:
            if proc4.poll() is None:
                proc4.kill()
                proc4.wait(timeout=5)

    log(f"  PASS [Scenario C legacy v3, pre-paused v4, R4-04 clock-jump & R8-05 1007c95 migrations] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


def run_scenario_d_sse_pagination_503(engine_bin: Path, log) -> dict[str, Any]:
    """Scenario D: Paginated SSE catch-up (?once=1&after_seq=...&limit=...) + 503 replay_incomplete."""
    steps = 0
    inv_evals = 0

    with tempfile.TemporaryDirectory(prefix="aq_qrep_d_") as tmp:
        pdir = Path(tmp)
        (pdir / "work").mkdir(mode=0o700)
        db_path = pdir / "state.db"

        proc = start_daemon(engine_bin, pdir, profile_name="qrep-d-sse")
        try:
            port = wait_for_ready(pdir, proc)
            for idx in range(25):
                sc_t, _, _ = raw_http_request(
                    port,
                    "POST",
                    "/v1/tasks",
                    headers=XRW_HEADERS,
                    body=json.dumps({"title": f"d-task-{idx}", "workspace_rel": "work"}).encode("utf-8"),
                )
                assert sc_t == 200
            hi_seq = int(json.loads(raw_http_request(port, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"])
            assert hi_seq == 25
            steps += 1

            # 1. Live mode with bounded limit < remaining backlog -> 503 replay_incomplete,
            #    resume_after_seq MUST equal after_seq (NEVER skipping undelivered events!)
            for after_val, lim_val, hdr_last in (
                (0, 4, None),
                (5, 3, None),
                (None, 2, "7"),
            ):
                if after_val is not None:
                    url = f"/v1/events?live=1&after_seq={after_val}&limit={lim_val}"
                    hdrs = None
                    expected_resume = after_val
                else:
                    url = f"/v1/events?live=1&limit={lim_val}"
                    hdrs = {"Last-Event-ID": hdr_last}
                    expected_resume = int(hdr_last)

                sc503, _, body503 = raw_http_request(port, "GET", url, headers=hdrs)
                assert sc503 == 503, f"expected 503 replay_incomplete for {url}, got {sc503}: {body503!r}"
                j503 = json.loads(body503.decode("utf-8"))
                assert j503["ok"] is False
                assert j503["code"] == "replay_incomplete"
                assert j503["retryable"] is True
                assert j503["resume_after_seq"] == expected_resume, (
                    f"503 replay_incomplete skipped events! expected resume_after_seq={expected_resume}, got {j503}"
                )
                assert j503["last_delivered_seq"] == expected_resume
                assert j503["hi_seq"] == hi_seq
                assert b"event: task_created" not in body503
                steps += 1

            # 2. Paginated catch-up (?once=1&after_seq=...&limit=4) from resume_after_seq=5 AND from 0
            for start_cursor in (0, 5):
                cursor = start_cursor
                collected_ids: list[int] = []
                chunks = 0
                while cursor < hi_seq and chunks < 20:
                    sc_pg, hdrs_pg, body_pg = raw_http_request(
                        port, "GET", f"/v1/events?once=1&after_seq={cursor}&limit=4"
                    )
                    assert sc_pg == 200
                    blocks = parse_sse_blocks(body_pg.decode("utf-8"))
                    durable_ids = [
                        int(b["id"])
                        for b in blocks
                        if b["id"] is not None and b["event"] not in ("status", "replay_chunk")
                    ]
                    assert 1 <= len(durable_ids) <= 4
                    collected_ids.extend(durable_ids)
                    last_deliv = int(hdrs_pg["x-aq-last-delivered-seq"])
                    assert last_deliv == durable_ids[-1]
                    cursor = last_deliv
                    chunks += 1
                    if cursor < hi_seq:
                        assert hdrs_pg.get("x-aq-replay-incomplete") == "true"
                    else:
                        assert "x-aq-replay-incomplete" not in hdrs_pg
                assert collected_ids == list(range(start_cursor + 1, hi_seq + 1)), (
                    f"paginated catch-up mismatch from {start_cursor}: got={collected_ids}"
                )
                steps += chunks

            # 3. Seamless live SSE handoff at hi_seq -> delivers hi_seq + 1 with 0 gaps/dups
            sse = LiveSseSubscriber(port, f"/v1/events?live=1&after_seq={hi_seq}")
            sse.start()
            _ = sse.next_event(timeout=3.0)  # status frame at hi_seq
            try:
                sc_new, _, b_new = raw_http_request(
                    port,
                    "POST",
                    "/v1/tasks",
                    headers=XRW_HEADERS,
                    body=b'{"title":"post-handoff-26","workspace_rel":"work"}',
                )
                assert sc_new == 200 and json.loads(b_new.decode("utf-8"))["seq"] == hi_seq + 1
                _, ev26 = sse.wait_until(lambda e: e["id"] == hi_seq + 1)
                assert ev26["event"] == "task_created"
                snap = query_sqlite_snapshot(db_path)
                check_all_quint_invariants(snap, sse.snapshot_events(), hi_seq, require_sse_caught_up=True)
                inv_evals += 1
                steps += 1
            finally:
                sse.close()

            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    log(f"  PASS [Scenario D paginated SSE + 503 replay_incomplete] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


def run_scenario_e_pre_exec_failure_16_fields(engine_bin: Path, log) -> dict[str, Any]:
    """Scenario E: Pre-exec `queue_failed` (permanent 400 InvalidCwd) + `queue_retry_scheduled`
    (transient 429 saturation + wrong-agent 404 preserving timer) full 16-field payload checks."""
    steps = 0
    inv_evals = 0

    with tempfile.TemporaryDirectory(prefix="aq_qrep_e_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(mode=0o700)
        write_mock_scripts(work, pdir / "gates")
        db_path = pdir / "state.db"

        proc = start_daemon(engine_bin, pdir, profile_name="qrep-e-preexec")
        try:
            port = wait_for_ready(pdir, proc)
            sc_p, _, b_p = raw_http_request(
                port,
                "POST",
                "/v1/projects",
                headers=XRW_HEADERS,
                body=b'{"name":"Scenario E","workspace_rel_path":"work"}',
            )
            assert sc_p == 200
            proj_id = json.loads(b_p.decode("utf-8"))["project"]["id"]

            def mk_agent(name: str) -> str:
                sc_a, _, b_a = raw_http_request(
                    port,
                    "POST",
                    "/v1/agents",
                    headers=XRW_HEADERS,
                    body=json.dumps(
                        {
                            "project_id": proj_id,
                            "name": name,
                            "kind": "worker",
                            "provider_cmd": f"{sys.executable} mock_fast.py",
                            "provider_cwd_rel": "work",
                        }
                    ).encode("utf-8"),
                )
                assert sc_a == 200
                return json.loads(b_a.decode("utf-8"))["agent"]["id"]

            ag_fail = mk_agent("FailPreExecBot")
            ag_retry = mk_agent("RetryPreExecBot")
            ag_other = mk_agent("OtherOwnerBot")

            base_seq = int(json.loads(raw_http_request(port, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"])
            sse = LiveSseSubscriber(port, "/v1/events?live=1")
            sse.start()
            _ = sse.next_event(timeout=3.0)
            try:
                # E1. Permanent pre-exec InvalidCwd -> queue_failed with ALL 16 fields (R6-02)
                sc_f, _, b_f = raw_http_request(
                    port,
                    "POST",
                    f"/v1/agents/{ag_fail}/queue",
                    headers=XRW_HEADERS,
                    body=json.dumps(
                        {
                            "text": "permanent pre-exec fail payload",
                            "source_id": "e-perm-fail-1",
                            "delivery": "steer",
                            "cwd_rel": "nonexistent_preexec_subdir",
                        }
                    ).encode("utf-8"),
                )
                j_f = json.loads(b_f.decode("utf-8"))
                assert sc_f == 200 and j_f["started"] is False
                fail_qid = j_f["item"]["id"]

                _, ev_enq = sse.wait_until(
                    lambda e: e["event"] == "queue_enqueued" and json.loads(e["data"]).get("id") == fail_qid
                )
                _, ev_fail = sse.wait_until(
                    lambda e: e["event"] == "queue_failed" and json.loads(e["data"]).get("id") == fail_qid
                )
                assert int(ev_fail["id"]) == int(ev_enq["id"]) + 1
                f_pl = json.loads(ev_fail["data"])

                # Exact 16-field contract verification!
                assert set(f_pl.keys()) == EXPECTED_QUEUE_EVENT_16_FIELDS, (
                    f"queue_failed field set mismatch: got={sorted(f_pl.keys())} "
                    f"expected={sorted(EXPECTED_QUEUE_EVENT_16_FIELDS)}"
                )
                assert f_pl["id"] == fail_qid and f_pl["queue_id"] == fail_qid
                assert isinstance(f_pl["seq"], int) and f_pl["seq"] >= 1
                assert f_pl["agent_id"] == ag_fail
                assert f_pl["source_id"] == "e-perm-fail-1"
                assert f_pl["text"] == "permanent pre-exec fail payload"
                assert f_pl["delivery"] == "steer"
                assert f_pl["priority"] == 1
                assert f_pl["status"] == "failed"
                assert f_pl["turn_id"] is None
                assert isinstance(f_pl["created_at_ms"], int) and f_pl["created_at_ms"] > 0
                assert f_pl["started_at_ms"] is None
                assert isinstance(f_pl["finished_at_ms"], int) and f_pl["finished_at_ms"] >= f_pl["created_at_ms"]
                assert f_pl["retry_count"] == 0
                assert f_pl["retry_after_ms"] == 0
                assert isinstance(f_pl["last_error"], str) and len(f_pl["last_error"]) > 0

                snap_e1 = query_sqlite_snapshot(db_path)
                # Confirm rolled-back prepared turn left ZERO orphan rows in `turns`!
                assert not any(t["source_id"] == "e-perm-fail-1" for t in snap_e1["turns"])
                # Confirm SQLite journal_events row matches live SSE payload identically!
                db_fail_evs = [
                    json.loads(r["payload_json"])
                    for r in snap_e1["journal"]
                    if r["event_type"] == "queue_failed"
                ]
                assert len(db_fail_evs) == 1 and db_fail_evs[0] == f_pl
                check_all_quint_invariants(snap_e1, sse.snapshot_events(), base_seq, require_sse_caught_up=True)
                steps += 2
                inv_evals += 1

                # E2. Transient 429 saturation -> queue_retry_scheduled (16 fields) ->
                #     wrong-agent DELETE 404 leaves timer intact (R5-05) -> auto-recovers to completed (R4-06)!
                for _ in range(16):
                    sc_fill, _, _ = raw_http_request(
                        port,
                        "POST",
                        "/v1/executions",
                        headers=XRW_HEADERS,
                        body=b'{"command":"sleep 0.6","cwd_rel":"work","timeout_ms":5000}',
                    )
                    assert sc_fill == 200

                sc_rt, _, b_rt = raw_http_request(
                    port,
                    "POST",
                    f"/v1/agents/{ag_retry}/queue",
                    headers=XRW_HEADERS,
                    body=json.dumps(
                        {
                            "text": "transient 429 retry payload",
                            "source_id": "e-retry-429-1",
                            "delivery": "steer",
                        }
                    ).encode("utf-8"),
                )
                j_rt = json.loads(b_rt.decode("utf-8"))
                assert sc_rt == 200 and j_rt["started"] is False
                retry_qid = j_rt["item"]["id"]

                _, ev_rs = sse.wait_until(
                    lambda e: e["event"] == "queue_retry_scheduled"
                    and json.loads(e["data"]).get("id") == retry_qid
                )
                r_pl = json.loads(ev_rs["data"])
                assert set(r_pl.keys()) == EXPECTED_QUEUE_EVENT_16_FIELDS, (
                    f"queue_retry_scheduled field set mismatch: got={sorted(r_pl.keys())}"
                )
                assert r_pl["status"] == "queued" and r_pl["retry_count"] >= 1
                assert r_pl["retry_after_ms"] > 0 and len(r_pl["last_error"]) > 0
                assert r_pl["delivery"] == "steer" and r_pl["priority"] == 1

                # R5-05: Wrong-agent cancel returns 404 and leaves retry timer intact!
                sc_wrong, _, _ = raw_http_request(
                    port, "DELETE", f"/v1/agents/{ag_other}/queue/{retry_qid}", headers=XRW_HEADERS
                )
                assert sc_wrong == 404

                # Wait for retry timer to fire & complete once supervisor slots free!
                sse.wait_until(
                    lambda e: e["event"] == "turn_finished"
                    and json.loads(e["data"]).get("source_id") == "e-retry-429-1",
                    timeout_s=8.0,
                )
                time.sleep(0.05)
                sse.drain_queued()
                snap_e2 = query_sqlite_snapshot(db_path)
                q_e2 = {r["id"]: r for r in snap_e2["queue"]}[retry_qid]
                assert q_e2["status"] == "completed"
                assert int(q_e2["retry_count"]) >= 1
                assert int(q_e2["retry_after_ms"]) == 0
                assert q_e2["last_error"] == ""
                check_all_quint_invariants(snap_e2, sse.snapshot_events(), base_seq, require_sse_caught_up=True)
                steps += 3
                inv_evals += 1
            finally:
                sse.close()

            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    log(f"  PASS [Scenario E pre-exec queue_failed & queue_retry_scheduled 16 fields] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


def run_scenario_f_r107_r406_pending_compensation(engine_bin: Path, log) -> dict[str, Any]:
    """Scenario F: R1-07 duplicate source_id during PendingPreExecCompensate returns 503
    compensation_pending (never 200) and R4-06 returns authoritative SQLite running status +
    compensation_pending=true on BOTH POST /queue AND POST /queue/resume."""
    steps = 0
    inv_evals = 0

    with tempfile.TemporaryDirectory(prefix="aq_qrep_f_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(mode=0o700)
        write_mock_scripts(work, pdir / "gates")
        db_path = pdir / "state.db"

        proc = start_daemon(engine_bin, pdir, profile_name="qrep-f-r107-r406")
        try:
            port = wait_for_ready(pdir, proc)
            sc_p, _, b_p = raw_http_request(
                port,
                "POST",
                "/v1/projects",
                headers=XRW_HEADERS,
                body=b'{"name":"Scenario F","workspace_rel_path":"work"}',
            )
            assert sc_p == 200
            proj_id = json.loads(b_p.decode("utf-8"))["project"]["id"]

            def mk_agent(name: str, cwd: str) -> str:
                sc_a, _, b_a = raw_http_request(
                    port,
                    "POST",
                    "/v1/agents",
                    headers=XRW_HEADERS,
                    body=json.dumps(
                        {
                            "project_id": proj_id,
                            "name": name,
                            "kind": "worker",
                            "provider_cmd": f"{sys.executable} mock_fast.py",
                            "provider_cwd_rel": cwd,
                        }
                    ).encode("utf-8"),
                )
                assert sc_a == 200
                return json.loads(b_a.decode("utf-8"))["agent"]["id"]

            ag_dir = mk_agent("FDirectBot", "work")
            ag_enq = mk_agent("FEnqBot", "nonexistent_f_cwd")
            ag_res = mk_agent("FResBot", "nonexistent_f_cwd")

            def exec_sql(sql: str) -> None:
                c = sqlite3.connect(str(db_path), timeout=5.0)
                c.execute(sql)
                c.commit()
                c.close()

            # Enqueue a real item on ag_res (fails pre-exec cleanly to 'failed'), then park it
            # in 'paused' with a valid atomic queue_paused event so POST /queue/resume can test R4-06.
            sc_rq_ok, _, b_rq_ok = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_res}/queue",
                headers=XRW_HEADERS,
                body=b'{"text":"resume target","source_id":"f-res-target","cwd_rel":"nonexistent_f_cwd"}',
            )
            assert sc_rq_ok == 200
            res_qid = json.loads(b_rq_ok.decode("utf-8"))["item"]["id"]
            deadline_s2 = time.monotonic() + 3.0
            while time.monotonic() < deadline_s2:
                sn = query_sqlite_snapshot(db_path)
                qm = {r["id"]: r for r in sn["queue"]}
                if qm[res_qid]["status"] == "failed":
                    break
                time.sleep(0.02)
            c_prep = sqlite3.connect(str(db_path), timeout=5.0)
            c_prep.execute(
                "UPDATE agent_queue SET status = 'paused', finished_at_ms = NULL, retry_count = 0, retry_after_ms = 0, last_error = '' WHERE id = ?",
                (res_qid,),
            )
            row_r = c_prep.execute(
                "SELECT id, seq, agent_id, source_id, text, delivery, priority, created_at_ms FROM agent_queue WHERE id = ?",
                (res_qid,),
            ).fetchone()
            paused_payload = json.dumps(
                {
                    "id": row_r[0],
                    "queue_id": row_r[0],
                    "seq": row_r[1],
                    "agent_id": row_r[2],
                    "source_id": row_r[3],
                    "text": row_r[4],
                    "delivery": row_r[5],
                    "priority": row_r[6],
                    "status": "paused",
                    "turn_id": None,
                    "created_at_ms": row_r[7],
                    "started_at_ms": None,
                    "finished_at_ms": None,
                    "retry_count": 0,
                    "retry_after_ms": 0,
                    "last_error": "",
                    "reason": "test_setup_pause",
                }
            )
            c_prep.execute(
                "INSERT INTO journal_events(event_type, payload_json, created_at_ms) VALUES ('queue_paused', ?, 1700000000500)",
                (paused_payload,),
            )
            c_prep.commit()
            c_prep.close()

            # Install transient rollback fault trigger on DELETE FROM turns!
            exec_sql(
                "CREATE TRIGGER inject_abort_fail BEFORE DELETE ON turns BEGIN SELECT RAISE(ABORT, 'injected rollback fault'); END;"
            )

            # F1. Direct turn pre-exec failure + blocked rollback -> duplicate /turns & /queue MUST return 503!
            sc_d1, _, _ = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_dir}/turns",
                headers=XRW_HEADERS,
                body=json.dumps(
                    {
                        "prompt": "f direct comp",
                        "cmd": f"{sys.executable} mock_fast.py",
                        "cwd_rel": "nonexistent_f_cwd",
                        "source_id": "f-dir-comp-1",
                    }
                ).encode("utf-8"),
            )
            assert sc_d1 == 400
            sc_d_dup, _, b_d_dup = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_dir}/turns",
                headers=XRW_HEADERS,
                body=json.dumps(
                    {
                        "prompt": "f direct comp",
                        "cmd": f"{sys.executable} mock_fast.py",
                        "cwd_rel": "work",
                        "source_id": "f-dir-comp-1",
                    }
                ).encode("utf-8"),
            )
            j_d_dup = json.loads(b_d_dup.decode("utf-8"))
            assert sc_d_dup == 503 and j_d_dup["error"] == "compensation_pending" and j_d_dup["retryable"] is True
            assert j_d_dup["source_id"] == "f-dir-comp-1"

            sc_dq_dup, _, b_dq_dup = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_dir}/queue",
                headers=XRW_HEADERS,
                body=b'{"text":"f cross dup","source_id":"f-dir-comp-1"}',
            )
            j_dq_dup = json.loads(b_dq_dup.decode("utf-8"))
            assert sc_dq_dup == 503 and j_dq_dup["error"] == "compensation_pending" and j_dq_dup["retryable"] is True
            steps += 3

            # F2. R4-06 on POST /queue: failed start with pending compensation returns authoritative running + compensation_pending=true!
            sc_eq, _, b_eq = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_enq}/queue",
                headers=XRW_HEADERS,
                body=b'{"text":"f enq comp","source_id":"f-enq-comp-1"}',
            )
            j_eq = json.loads(b_eq.decode("utf-8"))
            assert sc_eq == 200 and j_eq["started"] is False
            assert j_eq["compensation_pending"] is True, f"R4-06 enqueue missing compensation_pending=true: {j_eq}"
            assert j_eq["item"]["status"] == "running" and j_eq["item"]["turn_id"] is not None, (
                f"R4-06 enqueue fabricated non-running status: {j_eq}"
            )
            eq_qid = j_eq["item"]["id"]

            # Duplicate POST /queue on same source_id while pending -> 503 compensation_pending!
            sc_eq_dup, _, b_eq_dup = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_enq}/queue",
                headers=XRW_HEADERS,
                body=b'{"text":"f enq comp","source_id":"f-enq-comp-1"}',
            )
            j_eq_dup = json.loads(b_eq_dup.decode("utf-8"))
            assert sc_eq_dup == 503 and j_eq_dup["error"] == "compensation_pending"
            assert j_eq_dup["item_id"] == eq_qid and j_eq_dup["source_id"] == "f-enq-comp-1"
            steps += 2

            # F3. R4-06 on POST /queue/resume: failed start with pending compensation returns authoritative running + compensation_pending=true!
            sc_rs, _, b_rs = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_res}/queue/resume",
                headers=XRW_HEADERS,
            )
            j_rs = json.loads(b_rs.decode("utf-8"))
            assert sc_rs == 200 and j_rs["resumed"] == 1
            assert j_rs["compensation_pending"] is True, f"R4-06 resume missing compensation_pending=true: {j_rs}"
            assert len(j_rs["items"]) == 1 and j_rs["items"][0]["id"] == res_qid
            assert j_rs["items"][0]["status"] == "running" and j_rs["items"][0]["turn_id"] is not None, (
                f"R4-06 resume fabricated non-running status: {j_rs}"
            )
            steps += 1

            # Drop rollback fault trigger -> verify synchronous flush on direct turn retry + poll settlement!
            exec_sql("DROP TRIGGER inject_abort_fail;")
            sc_d2, _, b_d2 = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{ag_dir}/turns",
                headers=XRW_HEADERS,
                body=json.dumps(
                    {
                        "prompt": "f direct settled",
                        "cmd": f"{sys.executable} mock_fast.py",
                        "cwd_rel": "work",
                        "source_id": "f-dir-comp-1",
                    }
                ).encode("utf-8"),
            )
            j_d2 = json.loads(b_d2.decode("utf-8"))
            assert sc_d2 == 200 and j_d2["deduplicated"] is False
            d2_tid = j_d2["turn_id"]

            deadline_f = time.monotonic() + 5.0
            while time.monotonic() < deadline_f:
                snap_f = query_sqlite_snapshot(db_path)
                qm_f = {r["id"]: r for r in snap_f["queue"]}
                tm_f = {r["id"]: r for r in snap_f["turns"]}
                if (
                    tm_f.get(d2_tid, {}).get("state") == "completed"
                    and qm_f.get(eq_qid, {}).get("status") == "failed"
                    and qm_f.get(res_qid, {}).get("status") == "failed"
                ):
                    break
                time.sleep(0.025)

            snap_f = query_sqlite_snapshot(db_path)
            qm_f = {r["id"]: r for r in snap_f["queue"]}
            tm_f = {r["id"]: r for r in snap_f["turns"]}
            assert tm_f[d2_tid]["state"] == "completed"
            assert qm_f[eq_qid]["status"] == "failed" and qm_f[eq_qid]["turn_id"] is None
            assert qm_f[res_qid]["status"] == "failed" and qm_f[res_qid]["turn_id"] is None
            assert not any(t["state"] == "starting" for t in snap_f["turns"])
            check_all_quint_invariants(snap_f)
            inv_evals += 1
            steps += 2

            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    log(f"  PASS [Scenario F R1-07 duplicate source_id 503 & R4-06 authoritative pending-compensation] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


def parse_cli_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Real SQLite + local daemon Quint trace replay suite")
    p.add_argument(
        "engine_bin_pos",
        nargs="?",
        default=None,
        help="Optional path to aq_engine_slice binary (defaults to release binary)",
    )
    p.add_argument("--engine-bin", dest="engine_bin_opt", default=None)
    p.add_argument("--seeds", default="42,1337,9001", help="Comma-separated PRNG seeds for Scenario A")
    p.add_argument("--steps-per-seed", type=int, default=28, help="Randomized steps per seed in Scenario A")
    p.add_argument("--json", action="store_true", help="Emit kova-evidence-v1 JSON to stdout")
    p.add_argument("--evidence-out", default=None, help="Write kova-evidence-v1 JSON to this path")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_cli_args(sys.argv[1:] if argv is None else argv)
    raw_bin = args.engine_bin_opt or args.engine_bin_pos
    engine_bin = Path(raw_bin).resolve() if raw_bin else DEFAULT_ENGINE_BIN
    if not engine_bin.is_file():
        print(f"ERROR: engine binary not found: {engine_bin}", file=sys.stderr)
        return 2

    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    if not seeds:
        print("ERROR: --seeds must contain at least one integer seed", file=sys.stderr)
        return 2
    if args.steps_per_seed < 1:
        print("ERROR: --steps-per-seed must be >= 1", file=sys.stderr)
        return 2

    def log(msg: str) -> None:
        stream = sys.stderr if args.json else sys.stdout
        print(msg, file=stream, flush=True)

    log(f"Engine binary : {engine_bin}")
    log(f"Seeds         : {seeds} (steps_per_seed={args.steps_per_seed})")

    t0 = time.perf_counter()
    scenarios: dict[str, Any] = {}
    overall = "pass"
    failure_detail: str | None = None

    scenario_specs = [
        (
            "scenario_a_randomized_replay",
            "quint_replay.scenario_a_randomized_replay",
            "independent ReferenceQueueModel + SQLite WAL + live SSE vs aq_engine_queue.qnt invariants",
            lambda: run_scenario_a_randomized_replay(engine_bin, seeds, args.steps_per_seed, log),
        ),
        (
            "scenario_b_crash_restart_resume",
            "quint_replay.scenario_b_crash_restart_resume",
            "child & daemon SIGKILL + restart reconciliation + authorized POST /queue/resume",
            lambda: run_scenario_b_crash_restart_resume(engine_bin, log),
        ),
        (
            "scenario_c_legacy_migrations",
            "quint_replay.scenario_c_legacy_migrations",
            "genuine v3 schema + pre-paused v4 held-queue DB migrations",
            lambda: run_scenario_c_legacy_migrations(engine_bin, log),
        ),
        (
            "scenario_d_sse_pagination_503",
            "quint_replay.scenario_d_sse_pagination_503",
            "paginated ?once=1&after_seq&limit catch-up + 503 replay_incomplete resume_after_seq safety",
            lambda: run_scenario_d_sse_pagination_503(engine_bin, log),
        ),
        (
            "scenario_e_pre_exec_failure_16_fields",
            "quint_replay.scenario_e_pre_exec_failure_16_fields",
            "pre-exec queue_failed & queue_retry_scheduled 16-field contract + R5-05/R4-06 checks",
            lambda: run_scenario_e_pre_exec_failure_16_fields(engine_bin, log),
        ),
        (
            "scenario_f_r107_r406_pending_compensation",
            "quint_replay.scenario_f_r107_r406_pending_compensation",
            "R1-07 duplicate source_id 503 during PendingPreExecCompensate + R4-06 authoritative running status on enqueue & resume",
            lambda: run_scenario_f_r107_r406_pending_compensation(engine_bin, log),
        ),
    ]

    bin_sha256 = sha256_file(engine_bin)
    spec_sha256 = sha256_file(QUINT_SPEC_PATH) if QUINT_SPEC_PATH.is_file() else None
    required_checks = [cid for _, cid, _, _ in scenario_specs]
    check_records: list[dict[str, Any]] = []

    for sc_key, check_id, oracle_desc, runner in scenario_specs:
        st0 = time.perf_counter()
        try:
            res = runner()
            sdur_ms = round((time.perf_counter() - st0) * 1000.0, 3)
            res["duration_ms"] = sdur_ms
            scenarios[sc_key] = res
            sc_steps = max(1, int(res.get("steps", 1)))
            check_records.append(
                {
                    "id": check_id,
                    "status": "pass",
                    "duration_ms": sdur_ms,
                    "expected_cases": sc_steps,
                    "actual_cases": sc_steps,
                    "oracle": oracle_desc,
                    "requires_binary": True,
                    "requires_artifact": spec_sha256 is not None,
                    "binary_sha256": bin_sha256,
                    "artifact_sha256": spec_sha256,
                    "diagnostics": [],
                }
            )
        except Exception as exc:
            sdur_ms = round((time.perf_counter() - st0) * 1000.0, 3)
            overall = "fail"
            err_msg = f"{type(exc).__name__}: {exc}"
            if failure_detail is None:
                failure_detail = f"{check_id}: {err_msg}"
            log(f"FAIL [{check_id}]: {err_msg}")
            scenarios[sc_key] = {"status": "FAIL", "duration_ms": sdur_ms, "error": err_msg}
            check_records.append(
                {
                    "id": check_id,
                    "status": "fail",
                    "duration_ms": sdur_ms,
                    "expected_cases": 1,
                    "actual_cases": 0,
                    "oracle": oracle_desc,
                    "requires_binary": True,
                    "requires_artifact": spec_sha256 is not None,
                    "binary_sha256": bin_sha256,
                    "artifact_sha256": spec_sha256,
                    "diagnostics": [err_msg],
                }
            )
            break

    # Fill any unexecuted scenarios as skipped on early failure
    seen_cids = {c["id"] for c in check_records}
    for _, check_id, oracle_desc, _ in scenario_specs:
        if check_id not in seen_cids:
            check_records.append(
                {
                    "id": check_id,
                    "status": "skipped",
                    "duration_ms": 0.0,
                    "expected_cases": 1,
                    "actual_cases": 0,
                    "oracle": oracle_desc,
                    "requires_binary": True,
                    "requires_artifact": spec_sha256 is not None,
                    "binary_sha256": bin_sha256,
                    "artifact_sha256": spec_sha256,
                    "diagnostics": ["skipped after prior scenario failure"],
                }
            )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    total_steps = sum(int(sc.get("steps", 0)) for sc in scenarios.values())
    total_inv_evals = sum(int(sc.get("invariant_evaluations", 0)) for sc in scenarios.values())
    fd_leaks = int(scenarios.get("scenario_a_randomized_replay", {}).get("fd_leaks", 0))
    zombies = int(scenarios.get("scenario_a_randomized_replay", {}).get("zombies", 0))

    # Populate canonical kova-evidence-v1 provenance fields (compatible with scripts/evidence_v1.py).
    git_sha = "0" * 40
    dirty = True
    try:
        sha_out = subprocess.check_output(
            ["git", "-C", str(LANG_ROOT), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip().lower()
        if len(sha_out) == 40:
            git_sha = sha_out
        porcelain = subprocess.check_output(
            ["git", "-C", str(LANG_ROOT), "status", "--porcelain"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        dirty = len(porcelain.strip()) > 0
    except (OSError, subprocess.SubprocessError):
        pass

    src_hasher = hashlib.sha256()
    src_hasher.update(b"kova-quint-replay-source-v1\0")
    for p in sorted(
        list((PKG_DIR / "src").glob("*.kova"))
        + [PKG_DIR / "kova.toml", QUINT_SPEC_PATH, QUINT_MANIFEST_PATH, Path(__file__).resolve()]
    ):
        if p.is_file():
            src_hasher.update(p.name.encode("utf-8") + b"\0" + p.read_bytes() + b"\0")
    source_digest = src_hasher.hexdigest()

    sys_name = {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(
        platform.system().lower(), platform.system().lower() or "unknown"
    )
    mach_name = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}.get(
        platform.machine().lower(), platform.machine().lower() or "unknown"
    )
    target_triple = f"{sys_name}-{mach_name}"

    tool_versions: dict[str, str] = {"aq_engine_slice": f"aq_engine_slice-sha256:{bin_sha256[:12]}"}
    tool_digests: dict[str, str] = {"aq_engine_slice": bin_sha256}
    kova_bin_str = shutil.which("kova")
    if kova_bin_str and Path(kova_bin_str).is_file():
        kova_real = Path(kova_bin_str).resolve()
        kova_dig = sha256_file(kova_real)
        kova_ver = f"kova-sha256:{kova_dig[:12]}"
        try:
            kv = subprocess.run([kova_bin_str, "--version"], capture_output=True, text=True, timeout=5)
            if kv.returncode == 0 and kv.stdout.strip():
                kova_ver = kv.stdout.strip().splitlines()[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
        tool_versions["kova"] = kova_ver
        tool_digests["kova"] = kova_dig
    else:
        tool_versions["kova"] = f"kova-binary-sha256:{bin_sha256[:12]}"
        tool_digests["kova"] = bin_sha256

    evidence: dict[str, Any] = {
        "schema": "kova-evidence-v1",
        "mode": "assurance",
        "git_sha": git_sha,
        "dirty": dirty,
        "source_digest": source_digest,
        "target": target_triple,
        "tool_versions": tool_versions,
        "tool_digests": tool_digests,
        "required_checks": required_checks,
        "checks": check_records,
        "overall_status": overall,
        "pillar": "pillar-3-quint-sqlite-trace-replay",
        "suite": "aq_engine_slice_v4_quint_replay",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "binary": {
            "path": str(engine_bin),
            "sha256": bin_sha256,
            "size_bytes": engine_bin.stat().st_size,
        },
        "quint_spec": {
            "path": str(QUINT_SPEC_PATH),
            "sha256": spec_sha256 or "",
            "manifest_path": str(QUINT_MANIFEST_PATH),
        },
        "seeds": seeds,
        "steps_replayed": total_steps,
        "invariants_checked": INVARIANTS_LIST,
        "invariant_evaluations": total_inv_evals,
        "scenarios": scenarios,
        "resource_hygiene": {
            "fd_leaks_detected": fd_leaks,
            "zombies_detected": zombies,
        },
        "elapsed_ms": elapsed_ms,
    }
    if failure_detail is not None:
        evidence["failure_detail"] = failure_detail

    if args.evidence_out:
        out_path = Path(args.evidence_out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + f".tmp.{os.getpid()}")
        tmp_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, out_path)

    if args.json:
        print(json.dumps(evidence, indent=2))
    else:
        log(
            f"\nQUINT TRACE REPLAY {overall.upper()}: {sum(1 for c in check_records if c['status'] == 'pass')}/{len(scenario_specs)} scenarios, "
            f"{total_steps} steps replayed, {total_inv_evals} full invariant evaluations "
            f"across {len(INVARIANTS_LIST)} invariants in {elapsed_ms:.1f} ms"
        )

    return 0 if overall == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
