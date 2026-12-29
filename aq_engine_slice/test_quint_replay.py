#!/usr/bin/env python3
"""Assurance Layer Pillar 3: Real SQLite + Real Local Daemon Quint Trace Replay.

Runs isolated SQLite/WAL + local daemon tests (only inert mock-CLI scripts and
loopback HTTP/SSE) and a separate, actual Quint-exported deterministic trace.
The randomized Python reference test is an independently authored scenario, NOT
an exported Quint trace. Handwritten B–E and G scenarios check explicit landmarks.
Scenario F imports an ITF trace from the same model's executable subset and
compares expected/observed projected state after every transition. Neither
bounded simulation nor the executable subset proves arbitrary daemon behavior.

Scenarios:
  - Scenario A: Randomized multi-seed trace replay (`enqueue` with duplicate `source_id`,
    `/turns` + `/queue` cross-dedup, steer vs FIFO drain, `cancel` valid 200 / wrong-agent
    404 / running & terminal 409, live SSE strict ascending `seq` matching journal `1..N`).
  - Scenario B: Live child `SIGKILL` + sudden daemon `SIGKILL` -> restart reconciliation
    -> `unknown_outcome` + `paused` + atomic `queue_paused` -> restart NEVER auto-resumes
    -> authorized `POST /v1/agents/{id}/queue/resume` -> `queue_resumed` & clean completion.
  - Scenario C: Genuine legacy pre-`paused` SQLite DB migrations (v3 schema AND pre-`paused`
    v4 held-queue DB) -> old rows survive, held items migrate to `paused` with atomic
    `queue_paused` events and never auto-run until explicit resume; also clock-jump
    and already-paused-profile migrations (R4-04/R8-05).
  - Scenario D: Paginated SSE catch-up (`?once=1&after_seq=...&limit=...`) + `503
    replay_incomplete` verifying `resume_after_seq` NEVER skips undelivered events.
  - Scenario E: Pre-exec failure (`queue_failed` permanent + `queue_retry_scheduled`
    transient 429 + wrong-agent 404 preserving retry timer) full 16-field payload check.
  - Scenario F: Actual Quint-exported trace of 20 deterministic transitions,
    including child/daemon crash, restart, pause/resume and permanent pre-exec refusal.
    SQLite rollback injection and arbitrary migration histories are outside the
    exported model trace's coverage.
  - Scenario G: Handwritten local SQLite rollback-refusal fixture independently
    checks pending compensation dedup and authoritative enqueue/resume responses.
"""

from __future__ import annotations

import argparse
import codecs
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
    "inv_compensate_state_consistent",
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
            decoder = codecs.getincrementaldecoder("utf-8")()
            text_buf = decoder.decode(rest)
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
                text_buf += decoder.decode(chunk)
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


def stop_failed_fixture(proc: subprocess.Popen[str], gate_dir: Path | None = None) -> None:
    # Release only this fixture's inert mock children, then let its daemon clean
    # up its own process tree. Fall back to killing just the fixture Popen PID.
    if gate_dir is not None and gate_dir.is_dir():
        (gate_dir / "release_all").write_text("go\n", encoding="utf-8")
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate(timeout=5)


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
        # A read-only connection does not begin a transaction on SELECT by default.
        # Pin one WAL snapshot for ALL component reads.
        conn.execute("BEGIN")
        q_rows = [dict(r) for r in conn.execute("SELECT * FROM agent_queue ORDER BY seq ASC").fetchall()]
        t_rows = [dict(r) for r in conn.execute("SELECT * FROM turns ORDER BY started_at_ms ASC, id ASC").fetchall()]
        j_rows = [dict(r) for r in conn.execute("SELECT seq, event_type, payload_json, created_at_ms FROM journal_events ORDER BY seq ASC").fetchall()]
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM schema_meta").fetchall()}
        conn.rollback()  # release the read snapshot; no writes
        return {"queue": q_rows, "turns": t_rows, "journal": j_rows, "meta": meta}
    finally:
        conn.close()


# Journal rows have distinct queue and turn snapshots. Match immutable row fields
# across historical events, then match the latest applicable transition to the
# current status rather than expecting an old snapshot to equal a newer row.
QUEUE_EVENT_STATUS = {
    "queue_enqueued": "queued", "queue_cancelled": "cancelled",
    "queue_paused": "paused", "queue_resumed": "queued",
    "queue_retry_scheduled": "queued", "queue_failed": "failed",
}
TURN_QUEUE_STATUS = {
    "starting": "running", "running": "running", "completed": "completed",
    "failed": "failed", "unknown_outcome": "unknown_outcome",
    "budget_exceeded": "failed", "timed_out": "failed", "cancelled": "cancelled",
}
ACTIVE_STATES = {"starting", "running"}
TERMINAL_TURN_STATES = set(TURN_QUEUE_STATUS) - ACTIVE_STATES
QUEUE_IMMUTABLE_FIELDS = ("id", "agent_id", "source_id", "seq", "text", "delivery", "priority", "created_at_ms")
TURN_IMMUTABLE_FIELDS = ("id", "agent_id", "source_id", "queue_item_id", "project_id", "execution_id", "prompt", "command_redacted", "cwd_rel", "started_at_ms")
TURN_TERMINAL_FIELDS = ("assistant_text", "summary", "input_tokens", "output_tokens", "cost_cents", "spend_units", "spend_partial", "budget_cents")
QUEUE_EVENT_FIELDS = EXPECTED_QUEUE_EVENT_16_FIELDS - {"queue_id"}
TURN_EVENT_FIELDS = frozenset(TURN_IMMUTABLE_FIELDS + TURN_TERMINAL_FIELDS) | {"state", "finished_at_ms"}


def parse_json_record(text: str, where: str) -> dict[str, Any]:
    try:
        obj = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise AssertionError(f"{where}: malformed JSON") from exc
    assert isinstance(obj, dict), f"{where}: expected object payload, got {type(obj).__name__}"
    return obj


def sse_durable_ids(events: list[dict[str, Any]], base: int) -> list[int]:
    ids: list[int] = []
    for ev in events:
        if ev["event"] == "status":
            continue
        # All non-status events in the live subscription are durable.
        assert ev["id"] is not None, f"live event without durable id: {ev}"
        seq = int(ev["id"])
        assert seq > base, f"live event at/before subscribed cursor {base}: {ev}"
        ids.append(seq)
    return ids


def query_live_snapshot(
    db_path: Path, sse: LiveSseSubscriber, base: int,
    *, caught_up: bool, timeout: float = 6.0,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Capture SSE prefix *before* one consistent SQLite read transaction.

    Durable frames are emitted after commit. Capturing the stream first avoids
    comparing later frames to an earlier DB snapshot. At a settled checkpoint,
    poll to a precise common sequence boundary rather than a fixed sleep.
    """
    deadline = time.monotonic() + timeout
    while True:
        if sse.error is not None:
            raise sse.error
        events = sse.snapshot_events()
        snap = query_sqlite_snapshot(db_path)
        hi = snap["journal"][-1]["seq"] if snap["journal"] else 0
        ids = sse_durable_ids(events, base)
        if not caught_up or (ids[-1] if ids else base) == hi:
            return snap, events
        # An event beyond the database's visible high-water mark cannot be
        # justified by a committed snapshot taken AFTER observing that event.
        assert not ids or ids[-1] <= hi, f"SSE ahead of durable SQLite high water: {ids[-1]} > {hi}"
        if time.monotonic() >= deadline:
            raise AssertionError(f"live SSE did not catch up to sequence {hi}, last={ids[-1] if ids else base}")
        time.sleep(0.005)


def check_all_quint_invariants(
    snap: dict[str, Any],
    sse_events: list[dict[str, Any]] | None = None,
    sse_base_seq: int = 0,
    require_sse_caught_up: bool = False,
    *,
    legacy_queue_ids: frozenset[str] = frozenset(),
    legacy_terminal_turn_ids: frozenset[str] = frozenset(),
    legacy_paused_queue_ids: frozenset[str] = frozenset(),
) -> None:
    """Checks the executable projection of the model properties + richer payload/link consistency.

    Legacy exceptions are *explicit entity IDs* for the synthetic historical
    fixture's absent event fields/history. They never exempt newly created rows.
    """
    q_rows = snap["queue"]
    t_rows = snap["turns"]
    j_rows = snap["journal"]
    q_by_id = {r["id"]: r for r in q_rows}
    t_by_id = {r["id"]: r for r in t_rows}
    assert len(q_by_id) == len(q_rows) and len(t_by_id) == len(t_rows)

    # 1. Unified source IDs and bidirectional typed links.
    seen_q_src: set[tuple[str, str]] = set()
    for q in q_rows:
        key = (q["agent_id"], q["source_id"])
        assert key not in seen_q_src, f"inv_no_duplicate_source_id: dup queue key {key}"
        seen_q_src.add(key)
    linked: dict[str, str] = {}
    seen_t_src: set[tuple[str, str]] = set()
    for t in t_rows:
        key = (t["agent_id"], t["source_id"])
        if t["source_id"] is not None:
            assert key not in seen_t_src, f"inv_no_duplicate_source_id: dup turn key {key}"
            seen_t_src.add(key)
        qid = t["queue_item_id"]
        if qid is None:
            if t["source_id"] is not None:
                assert key not in seen_q_src, f"inv_no_duplicate_source_id: direct turn & queue share {key}"
            continue
        assert qid in q_by_id, f"orphan turn queue_item_id={qid}"
        assert qid not in linked, f"multiple turns linked to queue item {qid}"
        linked[qid] = t["id"]
        q = q_by_id[qid]
        assert (q["agent_id"], q["source_id"]) == key, f"queue/turn source mismatch: {qid}, {t['id']}"
        assert q["turn_id"] == t["id"], f"queue {qid} does not link back to turn {t['id']}"
        assert t["state"] in TURN_QUEUE_STATUS, f"invalid turn state {t['state']}"
        assert q["status"] == TURN_QUEUE_STATUS[t["state"]], (
            f"queue/turn lifecycle mismatch: {qid} status={q['status']} turn={t['state']}"
        )
    for q in q_rows:
        if q["turn_id"] is not None:
            assert linked.get(q["id"]) == q["turn_id"], f"queue {q['id']} references absent/mismatched turn"
        # A pre-exec failed item does not necessarily have a turn. An orphaned
        # running item reconciled at startup may legitimately be unknown_outcome
        # without a turn. Running/completed ones may not.
        if q["status"] in ("running", "completed"):
            assert q["id"] in linked, f"{q['status']} queue {q['id']} missing corresponding turn"

    # 2. At most one active turn/running queue item per agent.
    active_turns_per_agent: dict[str, int] = {}
    for t in t_rows:
        if t["state"] in ACTIVE_STATES:
            active_turns_per_agent[t["agent_id"]] = active_turns_per_agent.get(t["agent_id"], 0) + 1
            assert active_turns_per_agent[t["agent_id"]] <= 1, f">1 active turn for {t['agent_id']}"
    running_q_per_agent: dict[str, int] = {}
    for q in q_rows:
        if q["status"] == "running":
            running_q_per_agent[q["agent_id"]] = running_q_per_agent.get(q["agent_id"], 0) + 1
            assert running_q_per_agent[q["agent_id"]] <= 1, f">1 running queue item for {q['agent_id']}"

    # 3. Monotonic journal and complete object payloads.
    j_seqs = [int(r["seq"]) for r in j_rows]
    assert j_seqs == list(range(1, len(j_rows) + 1)), f"journal sequence gap/reorder: {j_seqs[:5]}..{j_seqs[-5:]}"
    j_by_seq: dict[int, tuple[str, dict[str, Any]]] = {}
    item_event_seqs: dict[tuple[str, str], list[int]] = {}
    turn_event_seqs: dict[tuple[str, str], list[int]] = {}
    for r in j_rows:
        seq = int(r["seq"])
        et = r["event_type"]
        pl = parse_json_record(r["payload_json"], f"journal seq={seq} type={et}")
        j_by_seq[seq] = (et, pl)
        if et in QUEUE_EVENT_STATUS:
            qid = pl.get("id")
            assert qid in q_by_id, f"{et} for absent queue item {qid}"
            q = q_by_id[qid]
            assert pl.get("agent_id") == q["agent_id"], f"{et} owner mismatch for queue {qid}"
            partial_legacy = qid in legacy_queue_ids and et == "queue_enqueued"
            if not partial_legacy:
                assert QUEUE_EVENT_FIELDS <= pl.keys(), f"{et} missing fields for {qid}: {sorted(QUEUE_EVENT_FIELDS - pl.keys())}"
                assert pl["status"] == QUEUE_EVENT_STATUS[et], f"{et} state mismatch for {qid}: {pl['status']}"
            if et in ("queue_paused", "queue_resumed", "queue_retry_scheduled", "queue_failed"):
                assert pl.get("queue_id") == qid, f"{et} queue_id mismatch for {qid}"
            for k in QUEUE_IMMUTABLE_FIELDS:
                if k in pl:
                    assert pl[k] == q[k], f"{et} {qid} immutable {k} mismatch: {pl[k]!r} != {q[k]!r}"
            item_event_seqs.setdefault((qid, et), []).append(seq)
        elif et in ("turn_started", "turn_finished"):
            tid = pl.get("id")
            assert tid in t_by_id, f"{et} for absent turn {tid}"
            t = t_by_id[tid]
            assert TURN_EVENT_FIELDS <= pl.keys(), f"{et} missing fields for {tid}: {sorted(TURN_EVENT_FIELDS - pl.keys())}"
            for k in TURN_IMMUTABLE_FIELDS:
                assert pl[k] == t[k], f"{et} {tid} immutable {k} mismatch"
            if et == "turn_started":
                assert pl["state"] == "running", f"{et} wrong state for {tid}"
            else:
                assert pl["state"] in TERMINAL_TURN_STATES and pl["state"] == t["state"], f"{et} terminal state mismatch for {tid}"
                assert pl["finished_at_ms"] == t["finished_at_ms"], f"{et} timestamp mismatch for {tid}"
                # The finish snapshot is serialized from the terminal row, in
                # the same transaction. Unlike turn_started (which predates
                # assistant output and usage), its mutable fields must agree
                # with the settled SQLite row. Legacy fixture IDs may lack a
                # finish event entirely, but a present finish is never exempt.
                for k in TURN_TERMINAL_FIELDS:
                    expected = t[k]
                    if k == "spend_partial":
                        # SQLite INTEGER storage, canonical JSON boolean.
                        assert type(expected) in (int, bool) and expected in (0, 1), f"{et} {tid} invalid stored {k}: {expected!r}"
                        expected = bool(expected)
                    assert type(pl[k]) is type(expected) and pl[k] == expected, (
                        f"{et} {tid} terminal {k} mismatch: {pl[k]!r} != {expected!r}"
                    )
            turn_event_seqs.setdefault((tid, et), []).append(seq)
            if t["queue_item_id"] is not None:
                item_event_seqs.setdefault((t["queue_item_id"], et), []).append(seq)

    # 4. Queue enqueue precedes actual start and live frames match journal data.
    if sse_events is not None:
        ids = sse_durable_ids(sse_events, sse_base_seq)
        assert ids == list(range(sse_base_seq + 1, sse_base_seq + 1 + len(ids))), f"live SSE gap/reorder: base={sse_base_seq}, got={ids[:15]}..{ids[-10:]}"
        for ev in sse_events:
            if ev["event"] == "status":
                continue
            seq = int(ev["id"])
            assert seq in j_by_seq, f"live SSE seq {seq} absent from SQLite journal"
            et, pl = j_by_seq[seq]
            assert ev["event"] == et, f"live SSE seq {seq} type mismatch"
            observed = parse_json_record(ev["data"], f"SSE seq={seq}")
            assert observed == pl, f"live SSE seq {seq} payload mismatch"
            if et == "turn_finished":
                # Dict equality alone equates JSON true with 1 and integer
                # 12 with 12.0; preserve the verified terminal wire types.
                assert all(type(observed[k]) is type(pl[k]) for k in TURN_TERMINAL_FIELDS), f"live SSE seq {seq} terminal payload type mismatch"
        if require_sse_caught_up:
            assert len(ids) == len(j_rows) - sse_base_seq, f"SSE lagging behind journal: {len(ids)} vs {len(j_rows) - sse_base_seq}"

    valid_q = {"queued", "running", "completed", "failed", "unknown_outcome", "cancelled", "paused"}
    for q in q_rows:
        qid, st = q["id"], q["status"]
        assert st in valid_q, f"invalid queue status: {st}"
        # 5. Persisted retry state cleared on any terminal or paused queue item.
        if st in ("unknown_outcome", "completed", "cancelled", "failed", "paused"):
            assert int(q["retry_after_ms"]) == 0, f"{qid} status={st} has pending retry"
        if st in ("completed", "cancelled", "unknown_outcome"):
            assert q["last_error"] == "", f"{qid} status={st} has stale last_error"

        # 6–7. Owner-aware ordered journal lineage, not mere presence of an event.
        enq = item_event_seqs.get((qid, "queue_enqueued"), [])
        starts = item_event_seqs.get((qid, "turn_started"), [])
        finishes = item_event_seqs.get((qid, "turn_finished"), [])
        pauses = item_event_seqs.get((qid, "queue_paused"), [])
        resumes = item_event_seqs.get((qid, "queue_resumed"), [])
        retries = item_event_seqs.get((qid, "queue_retry_scheduled"), [])
        assert len(enq) == 1, f"queue item {qid} must have exactly one enqueue event"
        assert all(seq > enq[0] for seq in starts + finishes + pauses + resumes + retries), f"queue {qid} transition before enqueue"
        # R8-05 old profiles can carry a paused ROW marker with no historical
        # pause event. Exempt only the exact seeded ID with no subsequent
        # transitions; any present/new pause/resume/start still checks fully.
        legacy_row_only_pause = (qid in legacy_paused_queue_ids and st == "paused"
                                 and not (starts or finishes or pauses or resumes or retries))
        if st == "paused":
            assert legacy_row_only_pause or (pauses and max(pauses) > max(resumes, default=0)), f"paused {qid} missing/latest queue_paused"
        elif st in ("queued", "running", "completed") and pauses:
            assert max(resumes, default=0) > max(pauses), f"queue {qid} advanced without explicit resume"
        for start in starts:
            prior_pause = max((x for x in pauses if x < start), default=0)
            prior_resume = max((x for x in resumes if x < start), default=0)
            assert not prior_pause or prior_resume > prior_pause, f"queue {qid} started before explicit resume"
        if starts and finishes:
            assert min(finishes) > min(starts), f"queue {qid} finished before starting"
        if st == "failed" and qid not in linked:
            assert item_event_seqs.get((qid, "queue_failed")), f"unstarted failed {qid} missing queue_failed"
        if st == "cancelled" and qid not in linked:
            assert item_event_seqs.get((qid, "queue_cancelled")), f"unstarted cancelled {qid} missing queue_cancelled"
        if int(q["retry_count"]) > 0:
            assert retries, f"retried {qid} missing queue_retry_scheduled"
        if st in ("paused", "queued") and qid in linked:
            raise AssertionError(f"{st} queue item {qid} retains linked turn")

        direct_seqs = [seq for et in QUEUE_EVENT_STATUS for seq in item_event_seqs.get((qid, et), [])]
        last_seq = max(direct_seqs + starts + finishes)
        last_kind, last_payload = j_by_seq[last_seq]
        # A committed starting intent has no turn_started event yet. Reconciliation
        # of an orphan may mark unknown_outcome without synthesizing a turn.
        explicit_starting = qid in linked and t_by_id[linked[qid]]["state"] == "starting"
        reconciled_orphan = st == "unknown_outcome" and qid not in linked
        legacy_terminal = q.get("turn_id") in legacy_terminal_turn_ids
        if not explicit_starting and not reconciled_orphan and not legacy_terminal and not (legacy_row_only_pause and last_kind == "queue_enqueued"):
            if last_kind == "turn_started":
                assert st == "running", f"queue {qid}: latest event turn_started but status={st}"
            elif last_kind == "turn_finished":
                assert st == TURN_QUEUE_STATUS[last_payload["state"]], f"queue {qid}: latest turn_finished disagrees with status"
                assert q["finished_at_ms"] == last_payload["finished_at_ms"], f"queue/turn finish timestamp mismatch for {qid}"
            else:
                assert st == QUEUE_EVENT_STATUS[last_kind], f"queue {qid}: latest event {last_kind} but status={st}"
                # No later linked turn or queue transition superseded this queue
                # snapshot. Compare the retry/status/link fields as well.
                for key in QUEUE_EVENT_FIELDS:
                    if key in last_payload:
                        assert last_payload[key] == q[key], f"queue {qid}: latest event {last_kind} field {key} mismatch"

    for t in t_rows:
        tid, st = t["id"], t["state"]
        assert st in TURN_QUEUE_STATUS, f"invalid turn state {st}"
        starts = turn_event_seqs.get((tid, "turn_started"), [])
        finishes = turn_event_seqs.get((tid, "turn_finished"), [])
        assert len(starts) <= 1 and len(finishes) <= 1, f"duplicate turn lifecycle event for {tid}"
        if st == "running":
            assert len(starts) == 1 and not finishes, f"running turn {tid} missing start/has finish"
        if st == "starting":
            assert not starts and not finishes, f"starting turn {tid} has terminal/start events"
        if st in TERMINAL_TURN_STATES and tid not in legacy_terminal_turn_ids:
            assert len(finishes) == 1, f"terminal turn {tid} ({st}) missing turn_finished"
        if starts and finishes:
            assert starts[0] < finishes[0], f"terminal event precedes start for {tid}"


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
    total_expected_inv_checks = 0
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
                        idle_agents = [a for a in agent_ids if ref.active_turn_for(a) is None
                                       and any(ref.has_source(a, src) == (None, None) for src in source_pool)]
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
                        snap, events = query_live_snapshot(db_path, sse, base_seq, caught_up=False)
                        ref.assert_matches_sqlite(snap)
                        check_all_quint_invariants(
                            snap,
                            sse_events=events,
                            sse_base_seq=base_seq,
                            require_sse_caught_up=False,
                        )
                        seed_steps += 1
                        total_steps += 1
                        total_inv_checks += 1

                    # Independent plan from the reference state, before final drain;
                    # every still-active turn and queued item must be completed once.
                    planned_drain = sum(t.state == "running" for t in ref.turns.values()) + sum(q.status == "queued" for q in ref.queue.values())
                    drain_completed = 0
                    # Drain all remaining active/queued turns cleanly to verify full SSE completeness.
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
                            # Count only after actually checking the reference and the invariants.
                            snap, events = query_live_snapshot(db_path, sse, base_seq, caught_up=False)
                            ref.assert_matches_sqlite(snap)
                            check_all_quint_invariants(snap, events, base_seq)
                            drain_completed += 1
                            seed_steps += 1
                            total_steps += 1
                            total_inv_checks += 1

                    assert drain_completed == planned_drain, f"planned {planned_drain} final turns, completed {drain_completed}"
                    assert seed_steps == steps_per_seed + planned_drain
                    assert sum(count for name, count in op_counts.items() if name != "auto_drains") == seed_steps, "unexecuted random-loop iteration counted as an action"
                    total_expected_inv_checks += steps_per_seed + planned_drain + 1
                    # Final settled check: live SSE MUST match 100% of SQLite journal_events (base+1..N)!
                    time.sleep(0.05)
                    sse.drain_queued()
                    final_snap, events = query_live_snapshot(db_path, sse, base_seq, caught_up=True)
                    ref.assert_matches_sqlite(final_snap)
                    check_all_quint_invariants(
                        final_snap,
                        sse_events=events,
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
                    stop_failed_fixture(proc, gate_dir)

    assert total_inv_checks == total_expected_inv_checks
    return {
        "status": "PASS",
        "steps": total_steps,
        "expected_invariant_evaluations": total_expected_inv_checks,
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
    orphan_children: list[tuple[str, int]] = []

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

                child_pid = owned_fixture_pid(gate_dir, t_c1)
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
                snap1, events = query_live_snapshot(db_path, sse1, base_seq, caught_up=True)
                check_all_quint_invariants(snap1, events, base_seq, require_sse_caught_up=True)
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
                dc_pid = owned_fixture_pid(gate_dir, t_d1)
                orphan_children.append((t_d1, dc_pid))
                steps += 2
            finally:
                sse1.close()

            # Sudden SIGKILL on daemon process!
            proc1.kill()
            proc1.wait(timeout=5)
            steps += 1
        finally:
            if proc1.poll() is None:
                stop_failed_fixture(proc1)
            for tid, pid in orphan_children:
                try:
                    # No process-group signal: the PID must still identify the
                    # exact inert fixture child acquired before the daemon crash.
                    assert owned_fixture_pid(gate_dir, tid) == pid
                    os.kill(pid, signal.SIGKILL)
                except (AssertionError, OSError):
                    # Already exited / no longer the same child. Do not signal it.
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
                stop_failed_fixture(proc2, gate_dir)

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
                snap3, events = query_live_snapshot(db_path, sse3, base3, caught_up=True)
                check_all_quint_invariants(snap3, events, base3, require_sse_caught_up=True)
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
                stop_failed_fixture(proc3, gate_dir)

    log(f"  PASS [Scenario B crash/restart/resume] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


def seed_complete_terminal_event(conn: sqlite3.Connection, seq: int, tid: str) -> None:
    """Complete a historical fixture's turn snapshot BEFORE starting migration.

    Keep the deliberate causal event ordering and legacy queue payload shape,
    but do not weaken the checker for a terminal event which is actually present.
    This only constructs fixture input; expectations are checked after migration.
    """
    original = conn.execute("SELECT event_type, payload_json FROM journal_events WHERE seq = ?", (seq,)).fetchone()
    assert original is not None and original[0] == "turn_finished" and json.loads(original[1])["id"] == tid
    cursor = conn.execute("SELECT * FROM turns WHERE id = ?", (tid,))
    row = cursor.fetchone()
    assert row is not None
    fields = dict(zip((column[0] for column in cursor.description), row))
    payload = {field: fields[field] for field in sorted(TURN_EVENT_FIELDS)}
    assert payload["spend_partial"] in (0, 1)
    payload["spend_partial"] = bool(payload["spend_partial"])
    conn.execute("UPDATE journal_events SET payload_json = ? WHERE seq = ?", (json.dumps(payload), seq))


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
                stop_failed_fixture(proc, pdir / "gates")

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
            check_all_quint_invariants(snap2, legacy_queue_ids=frozenset({"q-pre-done", "q-pre-uo", "q-held-1", "q-held-2"}), legacy_terminal_turn_ids=frozenset({"turn-pre-done", "turn-pre-uo"}))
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
            check_all_quint_invariants(snap2_post, legacy_queue_ids=frozenset({"q-pre-done", "q-pre-uo", "q-held-1", "q-held-2"}), legacy_terminal_turn_ids=frozenset({"turn-pre-done", "turn-pre-uo"}))
            inv_evals += 1
            steps += 3
            stop_daemon_clean(proc2)
        finally:
            if proc2.poll() is None:
                stop_failed_fixture(proc2, pdir / "gates")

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
        seed_complete_terminal_event(rconn, 2, "t-clk-ok")
        seed_complete_terminal_event(rconn, 5, "t-clk-uo")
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
            check_all_quint_invariants(snap3, legacy_queue_ids=frozenset({"q-clk-ok", "q-clk-uo", "q-clk-held"}))
            inv_evals += 1
            steps += 2
            stop_daemon_clean(proc3)
        finally:
            if proc3.poll() is None:
                stop_failed_fixture(proc3, pdir / "gates")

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
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (1, 'queue_enqueued', '{"id":"q-1007-fail","agent_id":"ag-1007"}', 1090);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (2, 'queue_enqueued', '{"id":"q-1007-old","agent_id":"ag-1007"}', 1150);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (3, 'turn_finished', '{"id":"t-1007-fail","agent_id":"ag-1007","state":"unknown_outcome"}', 1200);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (4, 'queue_enqueued', '{"id":"q-1007-new","agent_id":"ag-1007"}', 1500);
            """
        )
        seed_complete_terminal_event(kconn, 3, "t-1007-fail")
        kconn.commit()
        kconn.close()
        pre_migration = query_sqlite_snapshot(db_path)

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
            # The old paused ROW (not any queue_paused event) is the migration
            # marker. No historical or new journal entry may be altered.
            assert snap4["journal"] == pre_migration["journal"]
            assert snap4["queue"] == pre_migration["queue"] and snap4["turns"] == pre_migration["turns"]
            check_all_quint_invariants(
                snap4, legacy_queue_ids=frozenset({"q-1007-fail", "q-1007-old", "q-1007-new"}),
                legacy_paused_queue_ids=frozenset({"q-1007-old"}),
            )
            inv_evals += 1
            steps += 2
            stop_daemon_clean(proc4)
        finally:
            if proc4.poll() is None:
                stop_failed_fixture(proc4, pdir / "gates")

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
                snap, events = query_live_snapshot(db_path, sse, hi_seq, caught_up=True)
                check_all_quint_invariants(snap, events, hi_seq, require_sse_caught_up=True)
                inv_evals += 1
                steps += 1
            finally:
                sse.close()

            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                stop_failed_fixture(proc, pdir / "gates")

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

                snap_e1, events_e1 = query_live_snapshot(db_path, sse, base_seq, caught_up=True)
                # Confirm rolled-back prepared turn left ZERO orphan rows in `turns`!
                assert not any(t["source_id"] == "e-perm-fail-1" for t in snap_e1["turns"])
                # Confirm SQLite journal_events row matches live SSE payload identically!
                db_fail_evs = [
                    json.loads(r["payload_json"])
                    for r in snap_e1["journal"]
                    if r["event_type"] == "queue_failed"
                ]
                assert len(db_fail_evs) == 1 and db_fail_evs[0] == f_pl
                check_all_quint_invariants(snap_e1, events_e1, base_seq, require_sse_caught_up=True)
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
                snap_e2, events_e2 = query_live_snapshot(db_path, sse, base_seq, caught_up=True)
                q_e2 = {r["id"]: r for r in snap_e2["queue"]}[retry_qid]
                assert q_e2["status"] == "completed"
                assert int(q_e2["retry_count"]) >= 1
                assert int(q_e2["retry_after_ms"]) == 0
                assert q_e2["last_error"] == ""
                check_all_quint_invariants(snap_e2, events_e2, base_seq, require_sse_caught_up=True)
                steps += 3
                inv_evals += 1
            finally:
                sse.close()

            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                stop_failed_fixture(proc, pdir / "gates")

    log(f"  PASS [Scenario E pre-exec queue_failed & queue_retry_scheduled 16 fields] steps={steps} inv_checks={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals}


# Fixed required action inventory. Unlike observed counters, this denominator is
# declared independently of the generated file / runner execution.
MODEL_TRACE_ACTIONS = (
    "init", "direct", "enqueue", "enqueue", "enqueue", "enqueue", "cancel", "cancel",
    "complete", "enqueue", "child_crash", "direct", "enqueue", "daemon_crash", "restart",
    "resume", "complete", "resume", "complete", "pre_exec_refusal", "cancel",
)


def resolve_local_tool(env_key: str, default: str, fallbacks: tuple[Path, ...] = ()) -> Path:
    configured = os.environ.get(env_key)
    if configured:
        found = shutil.which(configured)
        path = Path(found or configured).expanduser().resolve()
        if path.is_file() and os.access(path, os.X_OK):
            return path
        raise FileNotFoundError(f"{env_key} does not name an executable: {configured}")
    found = shutil.which(default)
    if found:
        return Path(found).resolve()
    for path in fallbacks:
        if path.is_file() and os.access(path, os.X_OK):
            return path.resolve()
    raise FileNotFoundError(f"{default} is required; set {env_key} to the actual tool path")


def resolve_quint_tool() -> Path:
    return resolve_local_tool("QUINT_BIN", "quint", (
        LANG_ROOT / "specs/node_modules/.bin/quint", LANG_ROOT / "node_modules/.bin/quint",
        LANG_ROOT.parent / "AgentsRoomCustom/specs/quint/node_modules/.bin/quint",
    ))


def decode_itf(value: Any) -> Any:
    """Strictly decode the ITF subset actually emitted by Quint for this model."""
    if isinstance(value, list):
        return [decode_itf(item) for item in value]
    if isinstance(value, dict):
        if "#bigint" in value:
            assert set(value) == {"#bigint"} and isinstance(value["#bigint"], str)
            return int(value["#bigint"])
        if "#map" in value:
            assert set(value) == {"#map"} and isinstance(value["#map"], list)
            out: dict[Any, Any] = {}
            for pair in value["#map"]:
                assert isinstance(pair, list) and len(pair) == 2
                k, v = map(decode_itf, pair)
                assert k not in out, f"duplicate ITF map key {k}"
                out[k] = v
            return out
        if "#set" in value:
            assert set(value) == {"#set"} and isinstance(value["#set"], list)
            out_set = set(map(decode_itf, value["#set"]))
            assert len(out_set) == len(value["#set"]), "duplicate ITF set element"
            return out_set
        assert not any(k.startswith("#") for k in value), f"unsupported ITF tag: {value.keys()}"
        return {k: decode_itf(v) for k, v in value.items()}
    assert value is None or isinstance(value, (str, bool, int)), f"unsupported ITF scalar {value!r}"
    return value


def load_model_trace(path: Path) -> list[dict[str, Any]]:
    doc = parse_json_record(path.read_text(encoding="utf-8"), "Quint ITF export")
    assert set(doc.get("vars", [])) == {"s", "replay_index", "replay_action"}
    observed = doc.get("states")
    assert isinstance(observed, list) and len(observed) == len(MODEL_TRACE_ACTIONS), (
        f"incomplete Quint export: expected {len(MODEL_TRACE_ACTIONS)} model states"
    )
    states = []
    for index, (raw, expected_kind) in enumerate(zip(observed, MODEL_TRACE_ACTIONS)):
        assert raw.get("#meta", {}).get("index") == index
        state = decode_itf({k: v for k, v in raw.items() if k != "#meta"})
        assert state["replay_index"] == index
        action = state["replay_action"]
        assert set(action) == {"kind", "agent", "source_id", "qid", "tid"}
        assert action["kind"] == expected_kind, f"ITF step {index}: expected {expected_kind}, got {action['kind']}"
        assert isinstance(action["qid"], int) and isinstance(action["tid"], int)
        assert action["qid"] >= 0 and action["tid"] >= 0
        assert isinstance(action["agent"], str) and isinstance(action["source_id"], str)
        assert set(state["s"]) == {"queue", "turns", "journal", "live_sse_sent", "retry_timers", "pending_compensate", "next_qid", "next_tid", "daemon_crashed", "last_http_status", "last_compensation_pending", "last_duplicate_pending"}
        assert not state["s"]["pending_compensate"], "observed executable trace contains unsupported compensation-failure transition"
        states.append(state)
    return states


def export_observed_model_trace(quint_bin: Path, tmp: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    # The main model module continues to run its manifest's independent
    # 2,000-sample simulation. This second module exports one explicit executable
    # subset, using the same transition and invariant functions, not a Python model.
    args = [str(quint_bin), "run", str(QUINT_SPEC_PATH), "--main=aq_engine_queue_replay",
            "--init=replay_init", "--step=replay_step", "--invariant=all_invariants", "--observation=replay_done",
            "--max-samples=1", f"--max-steps={len(MODEL_TRACE_ACTIONS)}", "--seed=42", "--backend=typescript",
            f"--out-itf={tmp / 'trace_{seq}.itf.json'}", "--verbosity=1"]
    res = subprocess.run(args, cwd=LANG_ROOT, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0 and "[observed] Observed replay_done" in res.stdout, f"Quint trace export failed: {res.stdout}\n{res.stderr}"
    paths = sorted(tmp.glob("trace_*.itf.json"))
    assert len(paths) == 1, f"expected one complete Quint trace, got {len(paths)}"
    path = paths[0]
    states = load_model_trace(path)
    return states, {
        "format": "quint-itf", "main": "aq_engine_queue_replay", "seed": 42,
        "sha256": sha256_file(path), "itf_json": path.read_bytes().decode("utf-8"),
        "expected_states": len(MODEL_TRACE_ACTIONS),
        "actual_states": len(states), "model_observation": "replay_done",
        "quint_sha256": sha256_file(quint_bin), "spec_sha256": sha256_file(QUINT_SPEC_PATH),
        "observed_actions": [state["replay_action"] for state in states],
        "scope": "deterministic executable subset; separate bounded full-model simulation and manually authored scenarios",
    }


def compare_model_projection(
    snap: dict[str, Any], expected: dict[str, Any], agents: dict[str, str],
    existing_qmap: dict[int, str], existing_tmap: dict[int, str],
) -> tuple[dict[int, str], dict[int, str]]:
    """Resolve abstract model IDs by immutable correlation keys, enforce bijection and stable mapping.

    Compare exactly the model-supported projection of the durable DB and ordered
    queue/turn lifecycle event sequence. Separate invariant checks compare full
    actual journal/SSE payloads. Extra unrelated daemon events are not modelled.
    """
    qmap, tmap = dict(existing_qmap), dict(existing_tmap)
    def by_key(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
        result = {(row["agent_id"], row["source_id"]): row for row in rows}
        assert len(result) == len(rows), "duplicate concrete correlation key"
        return result
    actual_q, actual_t = by_key(snap["queue"]), by_key(snap["turns"])
    model_q, model_t = expected["queue"], expected["turns"]
    assert set(actual_q) == {(agents[row["agent"]], row["source_id"]) for row in model_q.values()}, "model/SQLite queue key mismatch"
    assert set(actual_t) == {(agents[row["agent"]], row["source_id"]) for row in model_t.values()}, "model/SQLite turn key mismatch"
    for model_rows, actual_rows, idmap in ((model_q, actual_q, qmap), (model_t, actual_t, tmap)):
        for model_id, row in model_rows.items():
            actual_id = actual_rows[(agents[row["agent"]], row["source_id"])]["id"]
            assert model_id not in idmap or idmap[model_id] == actual_id, f"model id {model_id} remapped"
            idmap[model_id] = actual_id
        assert len(set(idmap.values())) == len(idmap), "model ID mapping is not injective"
    linked_tids = {t["queue_item_id"]: t_id for t_id, t in model_t.items() if t["queue_item_id"] != 0}
    for qid, q in model_q.items():
        row = actual_q[(agents[q["agent"]], q["source_id"])]
        assert row["status"] == q["status"], f"model queue {qid}: {q['status']} != SQLite {row['status']}"
        assert row["retry_count"] == q["retry_count"], f"model queue {qid} retry count mismatch"
        assert (row["retry_after_ms"] > 0) == (qid in expected["retry_timers"]), f"model queue {qid} durable retry metadata mismatch"
        tid = linked_tids.get(qid)
        assert row["turn_id"] == (tmap[tid] if tid else None), f"model queue {qid} linked turn mismatch"
    for tid, t in model_t.items():
        row = actual_t[(agents[t["agent"]], t["source_id"])]
        assert row["state"] == t["state"], f"model turn {tid}: {t['state']} != SQLite {row['state']}"
        qid = t["queue_item_id"]
        assert row["queue_item_id"] == (qmap[qid] if qid else None), f"model turn {tid} linked queue mismatch"
    inverse_agent = {value: key for key, value in agents.items()}
    inverse_q = {value: key for key, value in qmap.items()}
    projected = []
    for row in snap["journal"]:
        kind = row["event_type"]
        if kind not in QUEUE_EVENT_STATUS and kind not in ("turn_started", "turn_finished"):
            continue
        pl = parse_json_record(row["payload_json"], f"model projection journal {kind}")
        concrete_qid = pl["id"] if kind in QUEUE_EVENT_STATUS else pl["queue_item_id"]
        assert concrete_qid is None or concrete_qid in inverse_q
        assert pl["agent_id"] in inverse_agent
        projected.append((kind, inverse_q[concrete_qid] if concrete_qid is not None else 0, inverse_agent[pl["agent_id"]]))
    expected_events = [(row["kind"], row["item_id"], row["agent"]) for row in expected["journal"]]
    assert projected == expected_events, f"model/SQLite lifecycle journal differs: expected={expected_events}, actual={projected}"
    return qmap, tmap


def await_model_projection(
    db_path: Path, expected: dict[str, Any], agents: dict[str, str],
    qmap: dict[int, str], tmap: dict[int, str], *, timeout: float = 6.0,
) -> tuple[dict[str, Any], dict[int, str], dict[int, str]]:
    # Completion/drain and provider output occur asynchronously. Compare settled
    # model transition checkpoints, not every intermediate machine instruction.
    deadline = time.monotonic() + timeout
    while True:
        snap = query_sqlite_snapshot(db_path)
        try:
            qm, tm = compare_model_projection(snap, expected, agents, qmap, tmap)
            return snap, qm, tm
        except (AssertionError, KeyError) as exc:
            if time.monotonic() >= deadline:
                raise AssertionError(f"model projection never converged: {exc}") from exc
            time.sleep(0.01)


def owned_fixture_pid(gate_dir: Path, turn_id: str) -> int:
    """A PID from a fixture is only acted upon while it still belongs to our mock CLI."""
    pid = int(wait_file(gate_dir / f"pid_{turn_id}"))
    result = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0 and "mock_gated.py" in result.stdout and str(gate_dir) in result.stdout, f"PID {pid} no longer belongs to this isolated mock"
    return pid


def check_model_http(
    action: dict[str, Any], prior: dict[str, Any], expected: dict[str, Any],
    response: dict[str, Any], qmap: dict[int, str], tmap: dict[int, str],
) -> None:
    kind = action["kind"]
    if kind in ("enqueue", "direct", "pre_exec_refusal"):
        pair = (action["agent"], action["source_id"])
        prior_row = any((row["agent"], row["source_id"]) == pair for row in (*prior["queue"].values(), *prior["turns"].values()))
        assert response.get("deduplicated", False) is prior_row, f"HTTP dedup differs from model: {response}"
        model_q = next((row for row in expected["queue"].values() if (row["agent"], row["source_id"]) == pair), None)
        model_t = next((row for row in expected["turns"].values() if (row["agent"], row["source_id"]) == pair), None)
        if kind == "direct":
            assert model_t is not None and response["turn_id"] == tmap[model_t["id"]]
        else:
            started = not prior_row and model_t is not None and model_t["state"] == "running"
            assert response["started"] is started, f"HTTP started differs from model: {response}"
            if model_q is None:
                assert response["item"] is None and model_t is not None and response["turn_id"] == tmap[model_t["id"]]
            else:
                assert response["item"]["id"] == qmap[model_q["id"]]
                assert response["item"]["status"] == model_q["status"], f"HTTP item status differs from model: {response}"
                assert response["item"]["turn_id"] == (tmap[model_t["id"]] if model_t else None)
    elif kind == "cancel" and expected["last_http_status"] == 200:
        assert response.get("cancelled") is True
    elif kind == "resume":
        count = sum(q["status"] == "paused" and q["agent"] == action["agent"] for q in prior["queue"].values())
        assert response["resumed"] == count, f"HTTP resume count differs from model: {response}"
        resumed = {q["id"] for q in prior["queue"].values() if q["status"] == "paused" and q["agent"] == action["agent"]}
        by_id = {row["id"]: row for row in response["items"]}
        assert len(by_id) == count and set(by_id) == {qmap[qid] for qid in resumed}, "HTTP resume item inventory differs from model"
        linked_tids = {t["queue_item_id"]: tid for tid, t in expected["turns"].items() if t["queue_item_id"]}
        for qid in resumed:
            row = by_id[qmap[qid]]
            model_q = expected["queue"][qid]
            assert row["status"] == model_q["status"] and row["turn_id"] == (tmap[linked_tids[qid]] if qid in linked_tids else None), "HTTP resumed item state differs from model"


def run_scenario_f_observed_model_trace(engine_bin: Path, quint_bin: Path, log) -> dict[str, Any]:
    inv_evals = 0
    steps = 0
    with tempfile.TemporaryDirectory(prefix="aq_qrep_f_itf_") as tmp:
        pdir = Path(tmp)
        work = pdir / "work"
        work.mkdir(mode=0o700)
        gate_dir = pdir / "gates"
        write_mock_scripts(work, gate_dir)
        states, trace_receipt = export_observed_model_trace(quint_bin, pdir)
        db_path = pdir / "state.db"
        proc: subprocess.Popen[str] | None = start_daemon(engine_bin, pdir, "qrep-f-model")
        sse: LiveSseSubscriber | None = None
        qmap: dict[int, str] = {}
        tmap: dict[int, str] = {}
        agents: dict[str, str] = {}
        base = 0
        try:
            port = wait_for_ready(pdir, proc)
            sc, _, body = raw_http_request(port, "POST", "/v1/projects", headers=XRW_HEADERS,
                                           body=b'{"name":"Model Trace","workspace_rel_path":"work"}')
            assert sc == 200
            proj_id = json.loads(body)["project"]["id"]
            for name in ("a1", "a2"):
                sc, _, body = raw_http_request(port, "POST", "/v1/agents", headers=XRW_HEADERS,
                    body=json.dumps({"project_id": proj_id, "name": name, "kind": "worker",
                        "provider_cmd": f"{sys.executable} mock_gated.py {gate_dir}", "provider_cwd_rel": "work"}).encode())
                assert sc == 200
                agents[name] = json.loads(body)["agent"]["id"]
            snap = query_sqlite_snapshot(db_path)
            base = int(snap["journal"][-1]["seq"])
            sse = LiveSseSubscriber(port, f"/v1/events?live=1&after_seq={base}")
            sse.start()
            assert sse.status_code == 200
            prior = states[0]["s"]
            snap, events = query_live_snapshot(db_path, sse, base, caught_up=True)
            qmap, tmap = compare_model_projection(snap, prior, agents, qmap, tmap)
            check_all_quint_invariants(snap, events, base, require_sse_caught_up=True)
            inv_evals += 1

            for state in states[1:]:
                action, expected = state["replay_action"], state["s"]
                kind = action["kind"]
                ag = agents.get(action["agent"])
                src = action["source_id"]
                response = None
                if kind in ("enqueue", "direct", "pre_exec_refusal"):
                    assert ag is not None
                    if kind == "direct":
                        target = f"/v1/agents/{ag}/turns"
                        payload = {"prompt": f"model-{src}", "cmd": sys.executable,
                                   "args": ["mock_gated.py", str(gate_dir)], "cwd_rel": "work", "source_id": src}
                    else:
                        target = f"/v1/agents/{ag}/queue"
                        payload = {"text": f"model-{src}", "source_id": src, "delivery": "queue"}
                        if kind == "pre_exec_refusal":
                            payload["cwd_rel"] = "intentionally_missing_model_fixture_dir"
                    sc, _, body = raw_http_request(port, "POST", target, headers=XRW_HEADERS, body=json.dumps(payload).encode())
                    assert sc == expected["last_http_status"], f"step {state['replay_index']} HTTP: {sc} vs {expected['last_http_status']}"
                    response = parse_json_record(body.decode(), f"model step {kind} HTTP response")
                elif kind == "cancel":
                    sc, _, body = raw_http_request(port, "DELETE", f"/v1/agents/{ag}/queue/{qmap[action['qid']]}", headers=XRW_HEADERS)
                    assert sc == expected["last_http_status"], f"model cancel HTTP {sc} != {expected['last_http_status']}"
                    response = parse_json_record(body.decode(), "model cancel HTTP response")
                elif kind == "complete":
                    (gate_dir / f"release_{tmap[action['tid']]}").write_text("go\n", encoding="utf-8")
                elif kind == "child_crash":
                    pid = owned_fixture_pid(gate_dir, tmap[action["tid"]])
                    os.kill(pid, signal.SIGKILL)
                elif kind == "daemon_crash":
                    # No daemon processes other than this fixture are touched. Once
                    # the mock engine is gone, release its owned inert provider(s).
                    assert proc is not None and sse is not None
                    sse.close()
                    sse = None
                    proc.kill()
                    proc.wait(timeout=5)
                    proc = None
                    for tid, t in prior["turns"].items():
                        if t["state"] in ACTIVE_STATES:
                            (gate_dir / f"release_{tmap[tid]}").write_text("go\n", encoding="utf-8")
                elif kind == "restart":
                    assert proc is None and sse is None
                    base = int(snap["journal"][-1]["seq"])
                    proc = start_daemon(engine_bin, pdir, "qrep-f-model")
                    port = wait_for_ready(pdir, proc)
                    sse = LiveSseSubscriber(port, f"/v1/events?live=1&after_seq={base}")
                    sse.start()
                    assert sse.status_code == 200
                elif kind == "resume":
                    sc, _, body = raw_http_request(port, "POST", f"/v1/agents/{ag}/queue/resume", headers=XRW_HEADERS)
                    assert sc == expected["last_http_status"]
                    response = parse_json_record(body.decode(), "model resume HTTP response")
                else:
                    raise AssertionError(f"unhandled model transition {kind}")

                assert (proc is None) == expected["daemon_crashed"], "daemon state differs from model"
                snap, qmap, tmap = await_model_projection(db_path, expected, agents, qmap, tmap)
                # Wait until newly running mock providers have materialized their
                # PID marker before any later completion/kill transition.
                for tid, model_turn in expected["turns"].items():
                    if model_turn["state"] == "running" and not expected["daemon_crashed"]:
                        wait_file(gate_dir / f"pid_{tmap[tid]}")
                if response is not None:
                    check_model_http(action, prior, expected, response, qmap, tmap)
                if sse is not None:
                    snap, events = query_live_snapshot(db_path, sse, base, caught_up=True)
                    qmap, tmap = compare_model_projection(snap, expected, agents, qmap, tmap)
                    check_all_quint_invariants(snap, events, base, require_sse_caught_up=True)
                else:
                    check_all_quint_invariants(snap)
                inv_evals += 1
                steps += 1
                prior = expected
            assert inv_evals == len(MODEL_TRACE_ACTIONS) and steps == len(MODEL_TRACE_ACTIONS) - 1
            assert proc is not None and sse is not None
            sse.close()
            sse = None
            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
            proc = None
        finally:
            if sse is not None:
                sse.close()
            # Unblock only mock children in this private fixture on failure.
            (gate_dir / "release_all").write_text("go\n", encoding="utf-8")
            if proc is not None and proc.poll() is None:
                stop_failed_fixture(proc, gate_dir)
    log(f"  PASS [Scenario F actual Quint ITF trace] transitions={steps} checked_snapshots={inv_evals}")
    return {"status": "PASS", "steps": steps, "invariant_evaluations": inv_evals,
            "expected_invariant_evaluations": len(MODEL_TRACE_ACTIONS), "trace": trace_receipt}


def run_scenario_f_r107_r406_pending_compensation(engine_bin: Path, log) -> dict[str, Any]:
    """Scenario G (retains upstream check ID): duplicate source_id during PendingPreExecCompensate returns 503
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
                body=b'{"name":"Scenario G","workspace_rel_path":"work"}',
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
                try:
                    c.execute(sql)
                    c.commit()
                finally:
                    c.close()

            def checkpoint() -> dict[str, Any]:
                nonlocal inv_evals
                snap = query_sqlite_snapshot(db_path)
                check_all_quint_invariants(snap)
                inv_evals += 1
                return snap

            def check_authoritative_item(payload: dict[str, Any], snap: dict[str, Any], item_id: str) -> None:
                row = next(q for q in snap["queue"] if q["id"] == item_id)
                assert QUEUE_EVENT_FIELDS <= payload.keys()
                assert all(type(payload[k]) is type(row[k]) and payload[k] == row[k] for k in QUEUE_EVENT_FIELDS), "pending compensation API item differs from SQLite"
                turn = next(t for t in snap["turns"] if t["id"] == row["turn_id"])
                assert row["status"] == "running" and turn["state"] == "starting"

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
            assert qm[res_qid]["status"] == "failed", "resume fault fixture did not settle to expected pre-exec failure"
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
            assert next(q for q in checkpoint()["queue"] if q["id"] == res_qid)["status"] == "paused"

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
            direct_pending = checkpoint()
            direct_rows = [t for t in direct_pending["turns"] if t["agent_id"] == ag_dir]
            assert len(direct_rows) == 1 and direct_rows[0]["source_id"] == "f-dir-comp-1" and direct_rows[0]["state"] == "starting"
            assert not any(q["agent_id"] == ag_dir for q in direct_pending["queue"])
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
            check_authoritative_item(j_eq["item"], checkpoint(), eq_qid)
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
            check_authoritative_item(j_rs["items"][0], checkpoint(), res_qid)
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

            snap_f = checkpoint()
            qm_f = {r["id"]: r for r in snap_f["queue"]}
            tm_f = {r["id"]: r for r in snap_f["turns"]}
            assert tm_f[d2_tid]["state"] == "completed"
            assert qm_f[eq_qid]["status"] == "failed" and qm_f[eq_qid]["turn_id"] is None
            assert qm_f[res_qid]["status"] == "failed" and qm_f[res_qid]["turn_id"] is None
            assert not any(t["state"] == "starting" for t in snap_f["turns"])
            steps += 2

            assert wait_connected_clients(port, 0) == 0
            assert count_zombies(proc.pid) == 0
            stop_daemon_clean(proc)
        finally:
            if proc.poll() is None:
                stop_failed_fixture(proc, pdir / "gates")

    log(f"  PASS [Scenario G R1-07 duplicate source_id 503 & R4-06 authoritative pending-compensation] steps={steps} inv_checks={inv_evals}")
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


def collect_replay_context() -> tuple[str, bool, str]:
    git_sha = subprocess.check_output(["git", "-C", str(LANG_ROOT), "rev-parse", "HEAD"], text=True, timeout=5).strip().lower()
    assert len(git_sha) == 40
    dirty = bool(subprocess.check_output(["git", "-C", str(LANG_ROOT), "status", "--porcelain"], text=True, timeout=5).strip())
    h = hashlib.sha256()
    h.update(b"kova-quint-replay-source-v2\0")
    for path in sorted(list((PKG_DIR / "src").glob("*.kova")) + [PKG_DIR / "kova.toml", QUINT_SPEC_PATH, QUINT_MANIFEST_PATH, Path(__file__).resolve()]):
        assert path.is_file(), f"missing replay input: {path}"
        h.update(str(path.relative_to(LANG_ROOT)).encode() + b"\0" + path.read_bytes() + b"\0")
    return git_sha, dirty, h.hexdigest()


def validate_checkpoint_inventory(result: dict[str, Any], minimum_expected: int) -> tuple[int, int]:
    expected = result.get("expected_invariant_evaluations", minimum_expected)
    actual = result.get("invariant_evaluations")
    assert type(expected) is int and type(actual) is int and expected >= minimum_expected and actual == expected, (
        f"incomplete invariant-check inventory: expected={expected}, actual={actual}, minimum={minimum_expected}"
    )
    return expected, actual


def main(argv: list[str] | None = None) -> int:
    if not __debug__:
        print("ERROR: replay requires enabled Python assertions", file=sys.stderr)
        return 2
    args = parse_cli_args(sys.argv[1:] if argv is None else argv)
    raw_bin = args.engine_bin_opt or args.engine_bin_pos
    engine_bin = Path(raw_bin).resolve() if raw_bin else DEFAULT_ENGINE_BIN.resolve()
    if not engine_bin.is_file() or not os.access(engine_bin, os.X_OK):
        print(f"ERROR: engine binary not found/executable: {engine_bin}", file=sys.stderr)
        return 2
    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    if not seeds or len(set(seeds)) != len(seeds):
        print("ERROR: --seeds must contain distinct integer seeds", file=sys.stderr)
        return 2
    if args.steps_per_seed < 15:
        print("ERROR: --steps-per-seed must be >= 15 for required operation coverage", file=sys.stderr)
        return 2

    def log(msg: str) -> None:
        stream = sys.stderr if args.json else sys.stdout
        print(msg, file=stream, flush=True)

    try:
        kova_bin = resolve_local_tool("KOVA_BIN", "kova")
        quint_bin = resolve_quint_tool()
        selected_tools = {"aq_engine_slice": engine_bin, "kova": kova_bin, "quint": quint_bin}
        tool_digests = {key: sha256_file(path) for key, path in selected_tools.items()}
        bin_sha256 = tool_digests["aq_engine_slice"]
        spec_sha256 = sha256_file(QUINT_SPEC_PATH)
        manifest_sha256 = sha256_file(QUINT_MANIFEST_PATH)
        source_context = collect_replay_context()
        git_sha, dirty, source_digest = source_context
        tool_versions = {"aq_engine_slice": f"aq_engine_slice-sha256:{bin_sha256[:12]}"}
        for name in ("kova", "quint"):
            probe = subprocess.run([str(selected_tools[name]), "--version"], capture_output=True, text=True, timeout=5)
            if probe.returncode != 0 or not probe.stdout.strip():
                raise RuntimeError(f"actual {name} version probe failed")
            tool_versions[name] = probe.stdout.strip().splitlines()[0]
    except (OSError, ValueError, AssertionError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"ERROR: unable to establish replay tool/source identity: {exc}", file=sys.stderr)
        return 2

    log(f"Engine binary : {engine_bin}")
    log(f"Quint binary  : {quint_bin}")
    log(f"Seeds         : {seeds} (steps_per_seed={args.steps_per_seed})")

    t0 = time.perf_counter()
    scenarios: dict[str, Any] = {}
    overall = "pass"
    failure_detail: str | None = None
    # Independent invariant-check inventories for fixed scenarios; A's additional
    # drain count is planned from the reference state BEFORE executing the drain.
    scenario_specs = [
        ("scenario_a_randomized_replay", "quint_replay.scenario_a_randomized_replay",
         "handwritten seeded Python reference + SQLite WAL + live SSE (not Quint-generated)",
         len(seeds) * (args.steps_per_seed + 1), lambda: run_scenario_a_randomized_replay(engine_bin, seeds, args.steps_per_seed, log)),
        ("scenario_b_crash_restart_resume", "quint_replay.scenario_b_crash_restart_resume",
         "handwritten child & daemon SIGKILL + restart reconciliation + authorized resume", 4,
         lambda: run_scenario_b_crash_restart_resume(engine_bin, log)),
        ("scenario_c_legacy_migrations", "quint_replay.scenario_c_legacy_migrations",
         "handwritten v3/v4/clock-jump/post-paused SQLite migration fixtures (not modeled by Quint)", 6,
         lambda: run_scenario_c_legacy_migrations(engine_bin, log)),
        ("scenario_d_sse_pagination_503", "quint_replay.scenario_d_sse_pagination_503",
         "handwritten paginated catch-up + 503 replay_incomplete", 1,
         lambda: run_scenario_d_sse_pagination_503(engine_bin, log)),
        ("scenario_e_pre_exec_failure_16_fields", "quint_replay.scenario_e_pre_exec_failure_16_fields",
         "handwritten pre-exec queue_failed/retry event payload contract", 2,
         lambda: run_scenario_e_pre_exec_failure_16_fields(engine_bin, log)),
        ("scenario_f_observed_model_trace", "quint_replay.scenario_f_observed_model_trace",
         "actual Quint-exported ITF trace; observed model actions + expected state vs real SQLite/daemon", len(MODEL_TRACE_ACTIONS),
         lambda: run_scenario_f_observed_model_trace(engine_bin, quint_bin, log)),
        ("scenario_f_r107_r406_pending_compensation", "quint_replay.scenario_f_r107_r406_pending_compensation",
         "handwritten isolated rollback refusal; pending-compensation 503 dedup and authoritative enqueue/resume rows", 5,
         lambda: run_scenario_f_r107_r406_pending_compensation(engine_bin, log)),
    ]
    required_checks = [cid for _, cid, _, _, _ in scenario_specs]
    check_records = []
    for sc_key, check_id, oracle_desc, minimum_expected, runner in scenario_specs:
        st0 = time.perf_counter()
        expected_checks = minimum_expected
        trace_present = sc_key == "scenario_f_observed_model_trace"
        try:
            res = runner()
            sdur_ms = round((time.perf_counter() - st0) * 1000.0, 3)
            res["duration_ms"] = sdur_ms
            expected_checks, actual_checks = validate_checkpoint_inventory(res, minimum_expected)
            scenarios[sc_key] = res
            record = {"id": check_id, "status": "pass", "duration_ms": sdur_ms,
                      "expected_cases": expected_checks, "actual_cases": actual_checks,
                      "oracle": oracle_desc, "requires_binary": True, "requires_artifact": trace_present,
                      "binary_sha256": bin_sha256, "artifact_sha256": res["trace"]["sha256"] if trace_present else None,
                      "diagnostics": []}
            check_records.append(record)
        except Exception as exc:
            sdur_ms = round((time.perf_counter() - st0) * 1000.0, 3)
            overall = "fail"
            err_msg = f"{type(exc).__name__}: {exc}"
            if failure_detail is None:
                failure_detail = f"{check_id}: {err_msg}"
            log(f"FAIL [{check_id}]: {err_msg}")
            scenarios[sc_key] = {"status": "FAIL", "duration_ms": sdur_ms, "error": err_msg}
            check_records.append({"id": check_id, "status": "fail", "duration_ms": sdur_ms,
                                  "expected_cases": expected_checks, "actual_cases": 0,
                                  "oracle": oracle_desc, "requires_binary": True, "requires_artifact": trace_present,
                                  "binary_sha256": bin_sha256, "artifact_sha256": None,
                                  "diagnostics": [err_msg]})
            # Fail-at-end for independent scenarios: do not skip the remaining
            # checks after an ordinary fixture failure.
    try:
        assert source_context == collect_replay_context(), "replay source or git context changed during run"
        assert all(sha256_file(path) == tool_digests[name] for name, path in selected_tools.items()), "selected tool binary changed during replay"
        assert spec_sha256 == sha256_file(QUINT_SPEC_PATH) and manifest_sha256 == sha256_file(QUINT_MANIFEST_PATH), "model or manifest changed during execution"
    except (OSError, AssertionError, subprocess.SubprocessError) as exc:
        overall = "fail"
        failure_detail = failure_detail or str(exc)
        # All previous checks were tied to the initial identity; mark their
        # evidence invalid rather than claim this mixed context is verified.
        for rec in check_records:
            if rec["status"] == "pass":
                rec["status"] = "fail"
                rec["diagnostics"].append(str(exc))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    total_steps = sum(int(sc.get("steps", 0)) for sc in scenarios.values())
    total_inv_evals = sum(int(sc.get("invariant_evaluations", 0)) for sc in scenarios.values())
    fd_leaks = scenarios.get("scenario_a_randomized_replay", {}).get("fd_leaks")
    zombies = scenarios.get("scenario_a_randomized_replay", {}).get("zombies")
    sys_name = {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(platform.system().lower(), platform.system().lower() or "unknown")
    mach_name = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower() or "unknown")
    target_triple = f"{sys_name}-{mach_name}"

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
            "source_scope": "external-binary-no-source-build-receipt",
        },
        "tool_paths": {name: str(path) for name, path in selected_tools.items()},
        "quint_spec": {
            "path": str(QUINT_SPEC_PATH),
            "sha256": spec_sha256 or "",
            "manifest_path": str(QUINT_MANIFEST_PATH),
            "manifest_sha256": manifest_sha256,
            "full_model_simulation": "separate required quint_manifest gate receipt; not run by this executable driver",
        },
        "seeds": seeds,
        "steps_replayed": total_steps,
        "invariants_checked": INVARIANTS_LIST,
        "invariant_evaluations": total_inv_evals,
        "expected_invariant_evaluations": sum(rec["expected_cases"] for rec in check_records),
        "scenarios": scenarios,
        "coverage_scope": {"python_scenarios": "A–E and G handwritten, not exported model traces", "quint_trace": "F actual exported deterministic executable subset", "compensation_scope": "G checks one local rollback-refusal path and persisted/HTTP parity; model pending-compensation map is abstract", "not_covered_by_replay": ["arbitrary SQLite failure modes or arbitrary legacy migration histories", "compensation failure and legacy migrations in exported ITF trace"]},
        "resource_hygiene": {
            "scope": "scenario_a only; null means unavailable after failing scenario",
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
            f"{total_steps} scenario steps executed, {total_inv_evals} invariant checkpoints "
            f"across {len(INVARIANTS_LIST)} invariants in {elapsed_ms:.1f} ms"
        )

    return 0 if overall == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
