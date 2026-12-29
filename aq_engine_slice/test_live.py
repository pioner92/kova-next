#!/usr/bin/env python3
"""Comprehensive live v4 end-to-end test & benchmark suite for native Kova `aq_engine_slice`.

Exercises:
1. Streaming mock-CLI NDJSON turns (split/chunked lines, deltas, tool_call, usage, result,
   MCP aq_turn_report gated by aq_core report_gate, live SSE + ?after_seq replay, and live
   GET /v1/status latency during active streaming).
2. Malformed NDJSON & oversized-line resilience (turn_diagnostic, zero crashes/panics).
3. aq_core::RunSpend budget auto-cancel (SIGTERM -> SIGKILL -pgid, grandchild killed, 0 zombies).
4. Abrupt SIGKILL child death -> unknown_outcome + revoked MCP token (403) + paused queue safety.
5. Durable send queue: aq_core::authority 403/200 checks, idempotent source_id deduplication,
   steer vs queue priority, cancel queued (200) vs running/completed/cancelled (409), and
   automatic FIFO drain across 3 queued turns.
6. Cookie + X-AQ-CSRF middleware enforcement on v4 queue/turn routes.
7. Sudden daemon SIGKILL mid-turn -> restart crash reconciliation to unknown_outcome.
8. Live 8-thread concurrent stress + zero FD leaks (lsof) + zero zombies + peak RSS +
   binary size + warm 1-file rebuild benchmarks.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import queue
import re
import shutil
import signal
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


PKG_DIR = Path(__file__).resolve().parent
LANG_ROOT = PKG_DIR.parent
DEFAULT_ENGINE_BIN = PKG_DIR / "kova-out" / "release" / "aq_engine_slice"
KPROVE_BIN = Path(
    os.environ.get(
        "KPROVE",
        str(LANG_ROOT / "kprove" / "kova-out" / "release" / "kprove"),
    )
)
KOVA_PROVED_BIN = Path(
    os.environ.get(
        "KOVA_PROVED",
        str(LANG_ROOT / "kova_fork" / "src_work" / "kova-out" / "release" / "kova_proved"),
    )
)
CERT_PATH = Path(os.environ.get("KOVA_PROVED_CERT", str(PKG_DIR / "aq_engine_slice.kproof")))


def resolve_engine_bin() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).resolve()
    return DEFAULT_ENGINE_BIN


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


def unix_control_rpc(sock_path: Path, payload: dict) -> dict:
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


def parse_sse_blocks(text: str) -> list[dict]:
    events: list[dict] = []
    for raw_block in text.split("\n\n"):
        block = raw_block.strip()
        if not block:
            continue
        ev: dict = {"id": None, "event": None, "data": None}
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
    def __init__(self, port: int, target: str, headers: dict[str, str] | None = None) -> None:
        self.port = port
        self.target = target
        self.req_headers = headers or {}
        self.sock: socket.socket | None = None
        self.status_code = 0
        self.resp_headers: dict[str, str] = {}
        self.events: queue.Queue[dict] = queue.Queue()
        self.all_events: list[dict] = []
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

            sock.settimeout(0.2)
            text_buf = rest.decode("utf-8", errors="replace")
            while not self._stop.is_set():
                while "\n\n" in text_buf:
                    raw_block, _, text_buf = text_buf.partition("\n\n")
                    for ev in parse_sse_blocks(raw_block + "\n\n"):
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

    def next_event(self, timeout: float = 5.0) -> dict:
        return self.events.get(timeout=timeout)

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


def start_daemon(engine_bin: Path, pdir: Path, profile_name: str = "live-v4") -> subprocess.Popen:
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


def wait_for_ready(pdir: Path, proc: subprocess.Popen, timeout: float = 8.0) -> int:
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
        time.sleep(0.03)
    raise TimeoutError("daemon did not become ready")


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


def get_rss_kib(pid: int) -> int:
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True).strip()
    return int(out)


def is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def wait_pid_dead(pid: int, timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not is_pid_alive(pid):
            return True
        time.sleep(0.02)
    return not is_pid_alive(pid)


def wait_connected_clients(port: int, target: int, timeout_s: float = 3.0) -> int:
    deadline = time.monotonic() + timeout_s
    last = -1
    while time.monotonic() < deadline:
        _, _, b = raw_http_request(port, "GET", "/v1/status")
        last = int(json.loads(b.decode("utf-8"))["connected_clients"])
        if last == target:
            return last
        time.sleep(0.03)
    return last


def wait_turn_terminal(port: int, turn_id: str, timeout_s: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last: dict = {}
    while time.monotonic() < deadline:
        sc, _, body = raw_http_request(port, "GET", f"/v1/turns/{turn_id}")
        if sc == 200:
            last = json.loads(body.decode("utf-8"))
            st = last["turn"]["state"]
            if st not in ("queued", "running"):
                return last
        time.sleep(0.03)
    raise TimeoutError(f"turn {turn_id} did not reach terminal state: {last}")


def collect_sse_until(sub: LiveSseSubscriber, pred, timeout_s: float = 6.0) -> tuple[list[dict], dict | None]:
    seen: list[dict] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        rem = max(0.05, deadline - time.monotonic())
        try:
            ev = sub.next_event(timeout=min(0.2, rem))
        except queue.Empty:
            continue
        seen.append(ev)
        if pred(ev):
            return seen, ev
    return seen, None


def summarize_ms(samples: list[float]) -> tuple[float, float, float]:
    s = sorted(samples)
    p50 = statistics.median(s)
    p95 = s[max(0, int(len(s) * 0.95) - 1)]
    return s[0], p50, p95


def measure_rebuild_benchmarks_ms() -> tuple[float, float]:
    """Measures warm no-op build vs freshly-certified genuine 1-file post-edit rebuild
    (`handlers_v4.kova`) inside an isolated temp copy (R1-29: zero touch/mtime tricks; reseals a
    fresh `kprove` cert outside the timed build and asserts `rejected_or_stale=0` + distinct binary).
    """
    if not KOVA_PROVED_BIN.is_file() or not KPROVE_BIN.is_file():
        return -1.0, -1.0
    with tempfile.TemporaryDirectory(prefix="aq_v4_warm_") as tmp_dir:
        tmp_root = Path(tmp_dir).resolve()
        pkg_copy = tmp_root / "pkg"
        pkg_copy.mkdir()
        shutil.copytree(PKG_DIR / "src", pkg_copy / "src")
        shutil.copytree(PKG_DIR / "c", pkg_copy / "c")
        shutil.copy2(PKG_DIR / "c.h", pkg_copy / "c.h")
        toml = (PKG_DIR / "kova.toml").read_text(encoding="utf-8")
        toml = re.sub(
            r'path\s*=\s*"(\.\./[^"]+)"',
            lambda m: f'path = "{os.path.relpath((PKG_DIR / m.group(1)).resolve(), pkg_copy)}"',
            toml,
        )
        (pkg_copy / "kova.toml").write_text(toml, encoding="utf-8")

        out_tmp = tmp_root / "out"
        cert0 = tmp_root / "bench0.kproof"
        cert1 = tmp_root / "bench1.kproof"
        res_k0 = subprocess.run(
            [
                str(KPROVE_BIN),
                "--package",
                "--solver=both",
                "--audit-callers",
                f"--emit-proof-cert={cert0}",
                str(pkg_copy),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res_k0.returncode == 0, f"kprove bench cert0 failed: {res_k0.stdout}\n{res_k0.stderr}"

        env0 = os.environ.copy()
        env0["KOVA_PROVED_CERT"] = str(cert0)
        # Prime cache in out_tmp
        res0 = subprocess.run(
            [str(KOVA_PROVED_BIN), "build", "--release", f"--out-dir={out_tmp}", str(pkg_copy)],
            capture_output=True,
            text=True,
            env=env0,
            timeout=120,
        )
        assert res0.returncode == 0, f"prime build failed: {res0.stderr}"
        out_bin = out_tmp / "aq_engine_slice"
        h_prime = hashlib.sha256(out_bin.read_bytes()).hexdigest()

        # 1. Warm no-op build (0 bytes modified, freshly verified cert0)
        t0 = time.perf_counter_ns()
        res_noop = subprocess.run(
            [str(KOVA_PROVED_BIN), "build", "--release", f"--out-dir={out_tmp}", str(pkg_copy)],
            capture_output=True,
            text=True,
            env=env0,
            timeout=120,
        )
        warm_noop_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        assert res_noop.returncode == 0, f"warm no-op build failed: {res_noop.stderr}"
        assert hashlib.sha256(out_bin.read_bytes()).hexdigest() == h_prime

        # 2. Genuine semantic + byte edit in src/handlers_v4.kova + reseal fresh cert1 outside timing
        target_src = pkg_copy / "src" / "handlers_v4.kova"
        orig_txt = target_src.read_text(encoding="utf-8")
        assert '"agent not found"' in orig_txt
        target_src.write_text(
            orig_txt.replace('"agent not found"', '"agent is absent"', 1),
            encoding="utf-8",
        )
        res_k1 = subprocess.run(
            [
                str(KPROVE_BIN),
                "--package",
                "--solver=both",
                "--audit-callers",
                f"--emit-proof-cert={cert1}",
                str(pkg_copy),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res_k1.returncode == 0, f"kprove bench cert1 failed: {res_k1.stdout}\n{res_k1.stderr}"

        env1 = os.environ.copy()
        env1["KOVA_PROVED_CERT"] = str(cert1)
        env1["KOVA_PROVED_LOG"] = "1"
        t1 = time.perf_counter_ns()
        res_edit = subprocess.run(
            [str(KOVA_PROVED_BIN), "build", "--release", f"--out-dir={out_tmp}", str(pkg_copy)],
            capture_output=True,
            text=True,
            env=env1,
            timeout=120,
        )
        real_edit_ms = (time.perf_counter_ns() - t1) / 1_000_000.0
        assert res_edit.returncode == 0, f"real-edit rebuild failed: {res_edit.stderr}"
        verified_cnt = sum(
            1 for ln in res_edit.stderr.splitlines() if "kova-proved: verified cert for " in ln
        )
        stale_cnt = sum(
            1
            for ln in res_edit.stderr.splitlines()
            if ("STALE" in ln or "MEMBERSHIP MISMATCH" in ln or "rejecting cert" in ln)
        )
        assert verified_cnt >= 100 and stale_cnt == 0, (
            f"post-edit cert verification failed: verified={verified_cnt} rejected_or_stale={stale_cnt}\n{res_edit.stderr}"
        )
        assert hashlib.sha256(out_bin.read_bytes()).hexdigest() != h_prime
        return warm_noop_ms, real_edit_ms


def write_mock_cli_scripts(work_dir: Path) -> dict[str, Path]:
    scripts: dict[str, Path] = {}

    # 1. Streaming chunked NDJSON mock CLI (also calls MCP aq_turn_report via env AQ_EXEC_TOKEN!)
    p_stream = work_dir / "mock_stream.py"
    p_stream.write_text(
        """import json, os, sys, time, urllib.request

def emit_raw(s: str) -> None:
    sys.stdout.write(s)
    sys.stdout.flush()

prompt = os.environ.get("AQ_PROMPT", "")
turn_id = os.environ.get("AQ_TURN_ID", "")
engine_url = os.environ.get("AQ_ENGINE_URL", "")
exec_tok = os.environ.get("AQ_EXEC_TOKEN", "")
mode = sys.argv[1] if len(sys.argv) > 1 else "stream"

# Split a single JSON line across two chunks with a pause
line1 = json.dumps({"type": "assistant_delta", "text": "Hello "})
emit_raw(line1[:18])
time.sleep(0.03)
emit_raw(line1[18:] + "\\n")

# Emit tool_call + streaming deltas while parent measures live /v1/status latency
emit_raw(json.dumps({"type": "tool_call", "name": "workspace_search", "status": "running"}) + "\\n")
for i in range(6):
    emit_raw(json.dumps({"type": "assistant_delta", "text": f"[{i}]"}) + "\\n")
    time.sleep(0.025)
emit_raw(json.dumps({"type": "tool_call", "name": "workspace_search", "status": "completed"}) + "\\n")

# Call back into POST /mcp/control aq_turn_report using env-only AQ_EXEC_TOKEN
if engine_url and exec_tok and turn_id:
    req_body = json.dumps({
        "jsonrpc": "2.0",
        "id": 91,
        "method": "tools/call",
        "params": {
            "name": "aq_turn_report",
            "arguments": {"turn_id": turn_id, "status": "verified", "summary": f"mode={mode}"},
        },
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{engine_url}/mcp/control",
        data=req_body,
        headers={"Authorization": f"Bearer {exec_tok}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3.0) as resp:
        assert resp.status == 200

emit_raw(json.dumps({"type": "usage", "input_tokens": 120, "output_tokens": 45, "cost_cents": 7}) + "\\n")
emit_raw(json.dumps({"type": "assistant_delta", "text": f" ({prompt})"}) + "\\n")
emit_raw(json.dumps({"type": "usage", "input_tokens": 30, "output_tokens": 15, "cost_cents": 3}) + "\\n")
emit_raw(json.dumps({"type": "result", "outcome": "completed", "summary": "stream ok"}) + "\\n")
""",
        encoding="utf-8",
    )
    scripts["stream"] = p_stream

    # 2. Malformed & oversized NDJSON line resilience mock CLI
    p_mal = work_dir / "mock_malformed.py"
    p_mal.write_text(
        """import json, sys

def emit(s: str) -> None:
    sys.stdout.write(s + "\\n")
    sys.stdout.flush()

emit("plain log warning not json")
emit("{broken_json_missing_quote")
emit(json.dumps({"type": "mystery_frame", "foo": 1}))
# 40 KiB oversized single line (> 32 KiB bounded line buffer)
emit('{"type":"assistant_delta","text":"' + ('X' * 40000) + '"}')
sys.stderr.write("diagnostic stderr line\\n")
sys.stderr.flush()
emit(json.dumps({"type": "assistant_delta", "text": "survived malformed stream"}))
emit(json.dumps({"type": "usage", "input_tokens": 10, "output_tokens": 5, "cost_cents": 1}))
emit(json.dumps({"type": "result", "outcome": "completed", "summary": "recovered"}))
""",
        encoding="utf-8",
    )
    scripts["malformed"] = p_mal

    # 3. RunSpend budget overrun mock CLI (traps SIGTERM + spawns grandchild to prove -pgid SIGKILL)
    p_bud = work_dir / "mock_budget.py"
    p_bud.write_text(
        """import json, os, signal, subprocess, sys, time

signal.signal(signal.SIGTERM, signal.SIG_IGN)
gc_pid_file = sys.argv[1]
tok_file = sys.argv[2]
with open(tok_file, "w", encoding="utf-8") as f:
    f.write(os.environ["AQ_EXEC_TOKEN"])

gc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
with open(gc_pid_file, "w", encoding="utf-8") as f:
    f.write(str(gc.pid))

def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

emit({"type": "assistant_delta", "text": "spending..."})
emit({"type": "usage", "input_tokens": 100, "output_tokens": 50, "cost_cents": 15})
time.sleep(0.05)
# Exceeds budget_cents=30 (15 + 20 = 35 >= 30)!
emit({"type": "usage", "input_tokens": 200, "output_tokens": 100, "cost_cents": 20})
# Child ignores SIGTERM and sleeps until parent escalates SIGKILL to -pgid!
time.sleep(30)
""",
        encoding="utf-8",
    )
    scripts["budget"] = p_bud

    # 4. Abrupt SIGKILL crash mock CLI (writes pid + AQ_EXEC_TOKEN, emits delta, waits to be SIGKILLed)
    p_crash = work_dir / "mock_crash.py"
    p_crash.write_text(
        """import json, os, sys, time

pid_file = sys.argv[1]
tok_file = sys.argv[2]
with open(pid_file, "w", encoding="utf-8") as f:
    f.write(str(os.getpid()))
with open(tok_file, "w", encoding="utf-8") as f:
    f.write(os.environ["AQ_EXEC_TOKEN"])

sys.stdout.write(json.dumps({"type": "assistant_delta", "text": "CRASH_READY"}) + "\\n")
sys.stdout.flush()
time.sleep(30)
""",
        encoding="utf-8",
    )
    scripts["crash"] = p_crash

    # 5. Queue auto-drain mock CLI (records execution order + echoes AQ_PROMPT, optional delay on first item)
    p_queue = work_dir / "mock_queue.py"
    p_queue.write_text(
        """import json, os, sys, time

order_log = sys.argv[1]
prompt = os.environ.get("AQ_PROMPT", "")
turn_id = os.environ.get("AQ_TURN_ID", "")

if "HOLD_FIRST" in prompt:
    sys.stdout.write(json.dumps({"type": "assistant_delta", "text": "FIRST_STARTED:"}) + "\\n")
    sys.stdout.flush()
    time.sleep(0.35)

with open(order_log, "a", encoding="utf-8") as f:
    f.write(f"{prompt}|{turn_id}\\n")

sys.stdout.write(json.dumps({"type": "assistant_delta", "text": f"DONE:{prompt}"}) + "\\n")
sys.stdout.flush()
sys.stdout.write(json.dumps({"type": "usage", "input_tokens": 12, "output_tokens": 8, "cost_cents": 1}) + "\\n")
sys.stdout.flush()
sys.stdout.write(json.dumps({"type": "result", "outcome": "completed", "summary": f"ok:{prompt}"}) + "\\n")
sys.stdout.flush()
""",
        encoding="utf-8",
    )
    scripts["queue"] = p_queue

    return scripts


def main() -> int:
    engine_bin = resolve_engine_bin()
    if not engine_bin.is_file():
        print(f"ERROR: engine binary not found: {engine_bin}", file=sys.stderr)
        return 2

    print(f"Engine binary : {engine_bin}")
    is_sanitize = "sanitize" in str(engine_bin)

    passed = 0
    total = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            print(f"  PASS [{total:02d}] {name}")
        else:
            print(f"  FAIL [{total:02d}] {name}: {detail}", file=sys.stderr)
            raise AssertionError(f"Failed check: {name}: {detail}")

    xrw = {"X-Requested-With": "AgentsQuarters"}
    streaming_status_ms: list[float] = []
    stress_latencies_ms: list[float] = []
    rss_samples_kib: list[int] = []

    with tempfile.TemporaryDirectory(prefix="aq_v4_live_") as tmp:
        pdir = Path(tmp)
        work_sub = pdir / "work"
        work_sub.mkdir(mode=0o700)
        scripts = write_mock_cli_scripts(work_sub)

        proc = start_daemon(engine_bin, pdir)
        try:
            port = wait_for_ready(pdir, proc)
            sock_path = pdir / "control.sock"
            db_path = pdir / "state.db"
            rss_samples_kib.append(get_rss_kib(proc.pid))

            # Setup project & agents
            sc_p, _, b_p = raw_http_request(
                port,
                "POST",
                "/v1/projects",
                headers=xrw,
                body=json.dumps({"name": "V4 Live Project", "workspace_rel_path": "work"}).encode("utf-8"),
            )
            proj_id = json.loads(b_p.decode("utf-8"))["project"]["id"]
            check("1a. Create project in WAL SQLite (schema v4)", sc_p == 200 and bool(proj_id))

            sc_a1, _, b_a1 = raw_http_request(
                port,
                "POST",
                "/v1/agents",
                headers=xrw,
                body=json.dumps(
                    {
                        "project_id": proj_id,
                        "name": "Stream Runner",
                        "kind": "worker",
                        "provider_cwd_rel": "work",
                        "budget_cents": 50,
                    }
                ).encode("utf-8"),
            )
            agent1_id = json.loads(b_a1.decode("utf-8"))["agent"]["id"]
            check("1b. Create streaming agent with budget & workspace", sc_a1 == 200 and bool(agent1_id))

            # --- Test 2: End-to-end streaming mock-CLI NDJSON turn (chunked/split lines, tool_call, usage, MCP report, result, live SSE + ?after_seq replay + concurrent /v1/status latency) ---
            st0 = json.loads(raw_http_request(port, "GET", "/v1/status")[2].decode("utf-8"))
            pre_seq = int(st0["latest_seq"])

            sse = LiveSseSubscriber(port, "/v1/events?live=1")
            sse.start()
            _ = sse.next_event(timeout=3.0)  # initial status event
            try:
                sc_t1, _, b_t1 = raw_http_request(
                    port,
                    "POST",
                    f"/v1/agents/{agent1_id}/turns",
                    headers=xrw,
                    body=json.dumps(
                        {
                            "prompt": "analyze v4 streaming",
                            "cmd": sys.executable,
                            "args": ["mock_stream.py", "argv-direct"],
                            "cwd_rel": "work",
                            "budget_cents": 50,
                            "source_id": "turn-live-001",
                        }
                    ).encode("utf-8"),
                )
                j_t1 = json.loads(b_t1.decode("utf-8"))
                turn1_id = j_t1["turn_id"]
                exec1_id = j_t1["execution_id"]

                # Measure live GET /v1/status latency DURING active NDJSON streaming!
                for _ in range(30):
                    t_s0 = time.perf_counter_ns()
                    sc_st, _, _ = raw_http_request(port, "GET", "/v1/status")
                    dt_ms = (time.perf_counter_ns() - t_s0) / 1_000_000.0
                    assert sc_st == 200
                    streaming_status_ms.append(dt_ms)

                seen_t1, fin_ev1 = collect_sse_until(
                    sse,
                    lambda e: e["event"] == "turn_finished"
                    and json.loads(e["data"]).get("id") == turn1_id,
                    timeout_s=8.0,
                )
            finally:
                sse.close()

            ev_types_live = [e["event"] for e in seen_t1]
            sc_det1, _, b_det1 = raw_http_request(port, "GET", f"/v1/turns/{turn1_id}")
            det1 = json.loads(b_det1.decode("utf-8"))
            sc_list1, _, b_list1 = raw_http_request(port, "GET", f"/v1/agents/{agent1_id}/turns")
            list1 = json.loads(b_list1.decode("utf-8"))

            # ?after_seq replay verification
            sc_rep1, _, b_rep1 = raw_http_request(port, "GET", f"/v1/events?once=1&after_seq={pre_seq}")
            rep_events = parse_sse_blocks(b_rep1.decode("utf-8"))
            rep_types = [e["event"] for e in rep_events]
            rep_ids = [e["id"] for e in rep_events if e["id"] is not None]

            # Idempotent source_id on POST /v1/agents/{id}/turns returns existing turn
            sc_t1_dup, _, b_t1_dup = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{agent1_id}/turns",
                headers=xrw,
                body=json.dumps(
                    {
                        "prompt": "analyze v4 streaming",
                        "cmd": sys.executable,
                        "args": ["mock_stream.py", "argv-direct"],
                        "source_id": "turn-live-001",
                    }
                ).encode("utf-8"),
            )
            j_t1_dup = json.loads(b_t1_dup.decode("utf-8"))

            check(
                "2a. End-to-end streaming NDJSON turn (split lines, deltas, tool_call, usage, MCP aq_turn_report, result)",
                sc_t1 == 200
                and bool(turn1_id)
                and bool(exec1_id)
                and fin_ev1 is not None
                and sc_det1 == 200
                and det1["turn"]["state"] == "completed"
                and det1["turn"]["assistant_text"] == "Hello [0][1][2][3][4][5] (analyze v4 streaming)"
                and det1["turn"]["input_tokens"] == 150
                and det1["turn"]["output_tokens"] == 60
                and det1["turn"]["cost_cents"] == 10
                and det1["turn"]["spend_units"] == 10 * 10_000_000
                and det1["turn"]["summary"] == "stream ok"
                and sc_list1 == 200
                and any(t["id"] == turn1_id for t in list1["turns"])
                and sc_t1_dup == 200
                and j_t1_dup.get("deduplicated") is True
                and j_t1_dup.get("turn_id") == turn1_id,
                f"det1={det1} dup={j_t1_dup}",
            )
            check(
                "2b. Live SSE & ?after_seq replay deliver all turn events in strict monotonic seq order",
                "turn_started" in ev_types_live
                and "turn_delta" in ev_types_live
                and "turn_tool" in ev_types_live
                and "turn_usage" in ev_types_live
                and "turn_report" in ev_types_live
                and "turn_result" in ev_types_live
                and "turn_finished" in ev_types_live
                and sc_rep1 == 200
                and "turn_delta" in rep_types
                and "turn_usage" in rep_types
                and "turn_finished" in rep_types
                and rep_ids == sorted(rep_ids)
                and len(rep_ids) == len(set(rep_ids)),
                f"live={ev_types_live} rep={rep_types}",
            )

            # --- Test 3: Malformed NDJSON & oversized line resilience ---
            sc_mal, _, b_mal = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{agent1_id}/turns",
                headers=xrw,
                body=json.dumps(
                    {
                        "prompt": "test resilience",
                        "cmd": sys.executable,
                        "args": ["mock_malformed.py"],
                        "cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            turn_mal_id = json.loads(b_mal.decode("utf-8"))["turn_id"]
            det_mal = wait_turn_terminal(port, turn_mal_id)
            diag_reasons = [
                ev["payload"].get("reason")
                for ev in det_mal["events"]
                if ev["event_type"] == "turn_diagnostic"
            ]
            check(
                "3. Malformed JSON, unknown frame, stderr & 40KiB oversized line emit turn_diagnostic and finish cleanly",
                sc_mal == 200
                and det_mal["turn"]["state"] == "completed"
                and det_mal["turn"]["assistant_text"] == "survived malformed stream"
                and "malformed_json" in diag_reasons
                and "unknown_frame_type" in diag_reasons
                and "line_exceeded_limit" in diag_reasons
                and "stderr" in diag_reasons,
                f"state={det_mal['turn']['state']} reasons={diag_reasons}",
            )

            # --- Test 4: aq_core::RunSpend budget auto-cancel (SIGTERM -> SIGKILL -pgid, 0 zombies) ---
            gc_pid_file = work_sub / "budget_gc.pid"
            bud_tok_file = work_sub / "budget_tok.txt"
            sse_b = LiveSseSubscriber(port, "/v1/events?live=1")
            sse_b.start()
            _ = sse_b.next_event(timeout=3.0)
            try:
                sc_b, _, b_b = raw_http_request(
                    port,
                    "POST",
                    f"/v1/agents/{agent1_id}/turns",
                    headers=xrw,
                    body=json.dumps(
                        {
                            "prompt": "over budget run",
                            "cmd": sys.executable,
                            "args": ["mock_budget.py", str(gc_pid_file), str(bud_tok_file)],
                            "cwd_rel": "work",
                            "budget_cents": 30,
                            "grace_ms": 120,
                        }
                    ).encode("utf-8"),
                )
                turn_b_id = json.loads(b_b.decode("utf-8"))["turn_id"]
                seen_b, fin_b = collect_sse_until(
                    sse_b,
                    lambda e: e["event"] == "turn_finished"
                    and json.loads(e["data"]).get("id") == turn_b_id,
                    timeout_s=6.0,
                )
            finally:
                sse_b.close()

            det_b = wait_turn_terminal(port, turn_b_id)
            gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
            bud_tok = bud_tok_file.read_text(encoding="utf-8").strip()
            gc_dead = wait_pid_dead(gc_pid, timeout_s=2.0)
            sc_bud_mcp, _, _ = raw_http_request(
                port,
                "POST",
                "/mcp/control",
                headers={"Authorization": f"Bearer {bud_tok}"},
                body=b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"aq_status","arguments":{}}}',
            )
            usage_exceeded_sse = any(
                e["event"] == "turn_usage" and json.loads(e["data"]).get("budget_exceeded") is True
                for e in seen_b
            )
            check(
                "4. RunSpend budget auto-cancel kills SIGTERM-trapping child + grandchild (-pgid SIGKILL), 0 zombies, state=budget_exceeded, MCP 403",
                sc_b == 200
                and fin_b is not None
                and usage_exceeded_sse
                and det_b["turn"]["state"] == "budget_exceeded"
                and det_b["turn"]["cost_cents"] == 35
                and gc_dead
                and sc_bud_mcp == 403
                and count_zombies(proc.pid) == 0,
                f"det_b={det_b['turn']} gc_dead={gc_dead} mcp={sc_bud_mcp} z={count_zombies(proc.pid)}",
            )

            # --- Test 5: Abrupt SIGKILL child crash -> unknown_outcome + MCP 403 + paused queue safety ---
            crash_pid_file = work_sub / "crash_child.pid"
            crash_tok_file = work_sub / "crash_child.tok"
            sc_ac, _, b_ac = raw_http_request(
                port,
                "POST",
                "/v1/agents",
                headers=xrw,
                body=json.dumps(
                    {
                        "project_id": proj_id,
                        "name": "Crash Queue Agent",
                        "kind": "worker",
                        "provider_cmd": f"{sys.executable} mock_crash.py {crash_pid_file} {crash_tok_file}",
                        "provider_cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            crash_agent_id = json.loads(b_ac.decode("utf-8"))["agent"]["id"]
            assert sc_ac == 200

            sse_c = LiveSseSubscriber(port, "/v1/events?live=1")
            sse_c.start()
            _ = sse_c.next_event(timeout=3.0)
            try:
                sc_q_cr1, _, b_q_cr1 = raw_http_request(
                    port,
                    "POST",
                    f"/v1/agents/{crash_agent_id}/queue",
                    headers=xrw,
                    body=json.dumps({"text": "will crash", "source_id": "crash-1"}).encode("utf-8"),
                )
                j_q_cr1 = json.loads(b_q_cr1.decode("utf-8"))
                crash_turn_id = j_q_cr1["turn_id"]
                assert sc_q_cr1 == 200 and j_q_cr1["started"] is True

                # Enqueue a second item behind the running crashing turn
                sc_q_cr2, _, b_q_cr2 = raw_http_request(
                    port,
                    "POST",
                    f"/v1/agents/{crash_agent_id}/queue",
                    headers=xrw,
                    body=json.dumps({"text": "must stay paused", "source_id": "crash-2"}).encode("utf-8"),
                )
                j_q_cr2 = json.loads(b_q_cr2.decode("utf-8"))
                assert sc_q_cr2 == 200 and j_q_cr2["started"] is False

                _, ready_c = collect_sse_until(
                    sse_c,
                    lambda e: e["event"] == "turn_delta"
                    and "CRASH_READY" in json.loads(e["data"]).get("text", ""),
                    timeout_s=5.0,
                )
                assert ready_c is not None
                child_pid = int(crash_pid_file.read_text(encoding="utf-8").strip())
                child_tok = crash_tok_file.read_text(encoding="utf-8").strip()

                # Token works (200) right before abrupt SIGKILL
                sc_pre_mcp, _, _ = raw_http_request(
                    port,
                    "POST",
                    "/mcp/control",
                    headers={"Authorization": f"Bearer {child_tok}"},
                    body=b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"aq_status","arguments":{}}}',
                )
                assert sc_pre_mcp == 200

                # Abruptly SIGKILL the child process without a result frame!
                os.kill(child_pid, signal.SIGKILL)
                _, fin_c = collect_sse_until(
                    sse_c,
                    lambda e: e["event"] == "turn_finished"
                    and json.loads(e["data"]).get("id") == crash_turn_id,
                    timeout_s=5.0,
                )
                _, paused_c = collect_sse_until(
                    sse_c,
                    lambda e: e["event"] == "queue_paused"
                    and json.loads(e["data"]).get("source_id") == "crash-2",
                    timeout_s=5.0,
                )
            finally:
                sse_c.close()

            det_c = wait_turn_terminal(port, crash_turn_id)
            sc_post_mcp, _, _ = raw_http_request(
                port,
                "POST",
                "/mcp/control",
                headers={"Authorization": f"Bearer {child_tok}"},
                body=b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"aq_status","arguments":{}}}',
            )
            time.sleep(0.15)
            sc_q_after, _, b_q_after = raw_http_request(port, "GET", f"/v1/agents/{crash_agent_id}/queue")
            q_after_items = json.loads(b_q_after.decode("utf-8"))["items"]
            q_by_src = {it["source_id"]: it for it in q_after_items}
            paused_c_data = json.loads(paused_c["data"]) if paused_c is not None else {}
            check(
                "5. Abrupt SIGKILL -> turn=unknown_outcome (NEVER completed), MCP token 403, queue item 1=unknown_outcome & item 2 explicitly paused + live queue_paused event",
                fin_c is not None
                and paused_c is not None
                and int(paused_c["id"]) == int(fin_c["id"]) + 1
                and paused_c_data.get("status") == "paused"
                and paused_c_data.get("reason") == "turn_unknown_outcome"
                and paused_c_data.get("text") == "must stay paused"
                and det_c["turn"]["state"] == "unknown_outcome"
                and sc_post_mcp == 403
                and sc_q_after == 200
                and q_by_src["crash-1"]["status"] == "unknown_outcome"
                and q_by_src["crash-2"]["status"] == "paused"
                and count_zombies(proc.pid) == 0,
                f"turn={det_c['turn']['state']} mcp={sc_post_mcp} paused_ev={paused_c} q={q_by_src}",
            )
            # Clean up paused crash-2 item so pending queue count returns to 0 before stop checks
            sc_del_c2, _, _ = raw_http_request(
                port,
                "DELETE",
                f"/v1/agents/{crash_agent_id}/queue/{q_by_src['crash-2']['id']}",
                headers=xrw,
            )
            assert sc_del_c2 == 200

            # --- Test 6: Idempotent source_id queue + authority 403/200 + steer priority + cancel (200/409) + auto-drain across 3 queued turns ---
            order_log = work_sub / "queue_order.log"
            sc_aq, _, b_aq = raw_http_request(
                port,
                "POST",
                "/v1/agents",
                headers=xrw,
                body=json.dumps(
                    {
                        "project_id": proj_id,
                        "name": "Queue Drain Agent",
                        "kind": "worker",
                        "provider_cmd": f"{sys.executable} mock_queue.py {order_log}",
                        "provider_cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            q_agent_id = json.loads(b_aq.decode("utf-8"))["agent"]["id"]
            assert sc_aq == 200

            # Authority checks via zero-FFI aq_core::authority::authorize_action
            sc_auth_w, _, _ = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers={**xrw, "X-AQ-Actor-Kind": "worker"},
                body=b'{"text":"denied worker","source_id":"deny-1"}',
            )
            sc_auth_cp, _, _ = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers={
                    **xrw,
                    "X-AQ-Actor-Kind": "project_orchestrator",
                    "X-AQ-Actor-Project": "proj-other",
                },
                body=b'{"text":"denied cross-project","source_id":"deny-2"}',
            )
            sc_auth_ar, _, _ = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers={
                    **xrw,
                    "X-AQ-Actor-Kind": "personal_assistant",
                    "X-AQ-Actor-Archived": "true",
                },
                body=b'{"text":"denied archived","source_id":"deny-3"}',
            )
            check(
                "6a. aq_core::authority enforces 403 for worker, cross-project orchestrator, and archived actors",
                sc_auth_w == 403 and sc_auth_cp == 403 and sc_auth_ar == 403,
                f"w={sc_auth_w} cp={sc_auth_cp} ar={sc_auth_ar}",
            )

            # Enqueue turn 1 (starts immediately) via same-project ProjectOrchestrator!
            orch_hdr = {
                **xrw,
                "X-AQ-Actor-Kind": "project_orchestrator",
                "X-AQ-Actor-Project": proj_id,
            }
            sc_q1, _, b_q1 = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers=orch_hdr,
                body=json.dumps({"text": "HOLD_FIRST_1", "source_id": "q-src-1", "delivery": "queue"}).encode("utf-8"),
            )
            j_q1 = json.loads(b_q1.decode("utf-8"))
            q1_id = j_q1["item"]["id"]

            # Duplicate source_id -> idempotent deduplicated=true, same item ID!
            sc_q1_dup, _, b_q1_dup = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers=orch_hdr,
                body=json.dumps({"text": "HOLD_FIRST_1", "source_id": "q-src-1", "delivery": "queue"}).encode("utf-8"),
            )
            j_q1_dup = json.loads(b_q1_dup.decode("utf-8"))

            # Enqueue 3 items behind active turn + 1 item to cancel + 1 steer item!
            sc_q2, _, b_q2 = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers=xrw,
                body=json.dumps({"text": "FIFO_2", "source_id": "q-src-2", "delivery": "queue"}).encode("utf-8"),
            )
            sc_q3, _, b_q3 = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers=xrw,
                body=json.dumps({"text": "CANCEL_ME", "source_id": "q-src-cancel", "delivery": "queue"}).encode("utf-8"),
            )
            sc_q4, _, b_q4 = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers=xrw,
                body=json.dumps({"text": "FIFO_3", "source_id": "q-src-3", "delivery": "queue"}).encode("utf-8"),
            )
            sc_q5, _, b_q5 = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{q_agent_id}/queue",
                headers=xrw,
                body=json.dumps({"text": "STEER_NEXT", "source_id": "q-src-steer", "delivery": "steer"}).encode("utf-8"),
            )
            q_cancel_id = json.loads(b_q3.decode("utf-8"))["item"]["id"]
            q2_id = json.loads(b_q2.decode("utf-8"))["item"]["id"]

            # Cannot cancel already running q1 -> 409!
            sc_del_run, _, _ = raw_http_request(
                port, "DELETE", f"/v1/agents/{q_agent_id}/queue/{q1_id}", headers=xrw
            )
            # Cancel queued item -> 200; repeating cancel -> 409!
            sc_del_q, _, b_del_q = raw_http_request(
                port, "DELETE", f"/v1/agents/{q_agent_id}/queue/{q_cancel_id}", headers=xrw
            )
            sc_del_q2, _, _ = raw_http_request(
                port, "DELETE", f"/v1/agents/{q_agent_id}/queue/{q_cancel_id}", headers=xrw
            )

            # Wait for all 4 active/queued turns (q1 + steer + q2 + q4 = 3 auto-drained turns!) to complete
            deadline_q = time.monotonic() + 10.0
            final_q_items: list[dict] = []
            while time.monotonic() < deadline_q:
                _, _, b_ql = raw_http_request(port, "GET", f"/v1/agents/{q_agent_id}/queue")
                final_q_items = json.loads(b_ql.decode("utf-8"))["items"]
                if all(it["status"] in ("completed", "cancelled", "failed", "unknown_outcome") for it in final_q_items):
                    break
                time.sleep(0.04)

            # Cannot cancel already completed item -> 409!
            sc_del_done, _, _ = raw_http_request(
                port, "DELETE", f"/v1/agents/{q_agent_id}/queue/{q2_id}", headers=xrw
            )

            executed_prompts = [
                line.split("|", 1)[0]
                for line in order_log.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            q_map = {it["source_id"]: it["status"] for it in final_q_items}
            check(
                "6b. Idempotent source_id, cancel queued (200) vs running/cancelled/completed (409), steer priority & auto-drain across 3 queued turns",
                sc_q1 == 200
                and j_q1["started"] is True
                and sc_q1_dup == 200
                and j_q1_dup["deduplicated"] is True
                and j_q1_dup["item"]["id"] == q1_id
                and sc_q2 == 200
                and sc_q3 == 200
                and sc_q4 == 200
                and sc_q5 == 200
                and sc_del_run == 409
                and sc_del_q == 200
                and json.loads(b_del_q.decode("utf-8")).get("cancelled") is True
                and sc_del_q2 == 409
                and sc_del_done == 409
                and executed_prompts == ["HOLD_FIRST_1", "STEER_NEXT", "FIFO_2", "FIFO_3"]
                and q_map
                == {
                    "q-src-1": "completed",
                    "q-src-2": "completed",
                    "q-src-cancel": "cancelled",
                    "q-src-3": "completed",
                    "q-src-steer": "completed",
                }
                and count_zombies(proc.pid) == 0,
                f"order={executed_prompts} q_map={q_map} del=({sc_del_run},{sc_del_q},{sc_del_q2},{sc_del_done})",
            )

            # --- Test 7: Cookie + X-AQ-CSRF middleware enforcement on v4 routes ---
            mint_b = unix_control_rpc(sock_path, {"op": "mint_bootstrap", "ttl_secs": 60})
            bcode = mint_b["bootstrap_code"]
            sc_ex, h_ex, b_ex = raw_http_request(
                port,
                "POST",
                "/v1/auth/exchange",
                headers={"Origin": "null"},
                body=json.dumps({"code": bcode}).encode("utf-8"),
            )
            assert sc_ex == 200
            cookie_val = h_ex["set-cookie"].split(";", 1)[0].split("=", 1)[1]
            csrf_val = json.loads(b_ex.decode("utf-8"))["csrf_token"]

            sc_csrf_bad, _, _ = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{agent1_id}/queue",
                headers={"Origin": f"http://127.0.0.1:{port}", "Cookie": f"aq_session={cookie_val}"},
                body=b'{"text":"no csrf","source_id":"csrf-1"}',
            )
            sc_csrf_ok, _, b_csrf_ok = raw_http_request(
                port,
                "POST",
                f"/v1/agents/{agent1_id}/queue",
                headers={
                    "Origin": f"http://127.0.0.1:{port}",
                    "Cookie": f"aq_session={cookie_val}",
                    "X-AQ-CSRF": csrf_val,
                },
                body=b'{"text":"with csrf","source_id":"csrf-1"}',
            )
            csrf_qid = json.loads(b_csrf_ok.decode("utf-8"))["item"]["id"]
            sc_del_csrf_bad, _, _ = raw_http_request(
                port,
                "DELETE",
                f"/v1/agents/{agent1_id}/queue/{csrf_qid}",
                headers={"Origin": f"http://127.0.0.1:{port}", "Cookie": f"aq_session={cookie_val}"},
            )
            sc_del_csrf_ok, _, _ = raw_http_request(
                port,
                "DELETE",
                f"/v1/agents/{agent1_id}/queue/{csrf_qid}",
                headers={
                    "Origin": f"http://127.0.0.1:{port}",
                    "Cookie": f"aq_session={cookie_val}",
                    "X-AQ-CSRF": csrf_val,
                },
            )
            check(
                "7. Cookie + X-AQ-CSRF + Origin middleware strictly enforced on v4 POST/DELETE queue routes",
                sc_csrf_bad == 403 and sc_csrf_ok == 200 and sc_del_csrf_bad == 403 and sc_del_csrf_ok == 200,
                f"post=({sc_csrf_bad},{sc_csrf_ok}) del=({sc_del_csrf_bad},{sc_del_csrf_ok})",
            )

            # --- Test 8: Live 8-thread stress + zero FD leaks (lsof) + zero zombies ---
            assert wait_connected_clients(port, 0, timeout_s=2.0) == 0
            fd_before = count_open_fds(proc.pid)

            sse_s1 = LiveSseSubscriber(port, "/v1/events?live=1")
            sse_s2 = LiveSseSubscriber(port, "/v1/events?live=1")
            sse_s1.start()
            sse_s2.start()
            _ = sse_s1.next_event(timeout=3.0)
            _ = sse_s2.next_event(timeout=3.0)
            assert wait_connected_clients(port, 2, timeout_s=2.0) == 2

            # Mint an MCP token for concurrent MCP stress workers
            mint_m = unix_control_rpc(
                sock_path,
                {
                    "op": "mint_execution_token",
                    "execution_id": "exec-stress-v4",
                    "agent_id": agent1_id,
                    "project_id": proj_id,
                    "ttl_secs": 300,
                },
            )
            stress_tok = mint_m["data"]["token"]

            def stress_worker(wid: int) -> list[float]:
                lats: list[float] = []
                for i in range(60):
                    t0 = time.perf_counter_ns()
                    if wid in (0, 1, 2):
                        sc, _, _ = raw_http_request(port, "GET", "/v1/status")
                        assert sc == 200
                    elif wid in (3, 4):
                        sc, _, _ = raw_http_request(port, "GET", f"/v1/agents/{q_agent_id}/turns")
                        assert sc == 200
                    elif wid == 5:
                        sc, _, _ = raw_http_request(port, "GET", f"/v1/agents/{q_agent_id}/queue")
                        assert sc == 200
                    elif wid == 6:
                        # Idempotent enqueue on already-existing source_id (safe concurrent stress)
                        sc, _, b = raw_http_request(
                            port,
                            "POST",
                            f"/v1/agents/{q_agent_id}/queue",
                            headers=xrw,
                            body=b'{"text":"HOLD_FIRST_1","source_id":"q-src-1"}',
                        )
                        assert sc == 200 and json.loads(b.decode("utf-8"))["deduplicated"] is True
                    else:
                        sc, _, _ = raw_http_request(
                            port,
                            "POST",
                            "/mcp/control",
                            headers={"Authorization": f"Bearer {stress_tok}"},
                            body=b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"aq_status","arguments":{}}}',
                        )
                        assert sc == 200
                    lats.append((time.perf_counter_ns() - t0) / 1_000_000.0)
                return lats

            t_stress0 = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                futs = [pool.submit(stress_worker, w) for w in range(8)]
                for f in futs:
                    stress_latencies_ms.extend(f.result())
            stress_wall_s = time.perf_counter() - t_stress0

            rss_samples_kib.append(get_rss_kib(proc.pid))
            sse_s1.close()
            sse_s2.close()
            assert wait_connected_clients(port, 0, timeout_s=3.0) == 0
            time.sleep(0.1)
            fd_after = count_open_fds(proc.pid)
            rss_samples_kib.append(get_rss_kib(proc.pid))

            check(
                "8. 8-thread live stress (480 reqs + 2 live SSE) -> 0 errors, 0 FD leaks (lsof), 0 zombies",
                len(stress_latencies_ms) == 480
                and fd_after <= fd_before
                and count_zombies(proc.pid) == 0,
                f"n={len(stress_latencies_ms)} fd_before={fd_before} fd_after={fd_after} z={count_zombies(proc.pid)}",
            )

            # Graceful SIGTERM shutdown -> exit 0 (triggers LSan leak check cleanly on sanitize binary!)
            proc.send_signal(signal.SIGTERM)
            out1, err1 = proc.communicate(timeout=5)
            check(
                "9. Graceful SIGTERM shutdown exits 0 with zero ASan/UBSan/LSan diagnostics",
                proc.returncode == 0
                and "ERROR: LeakSanitizer" not in err1
                and "ERROR: AddressSanitizer" not in err1
                and "runtime error:" not in err1,
                f"rc={proc.returncode} err={err1!r}",
            )
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

        # --- Test 10: Sudden daemon SIGKILL mid-turn -> restart crash reconciliation ---
        dcrash_pid_file = work_sub / "dcrash.pid"
        dcrash_tok_file = work_sub / "dcrash.tok"
        dcrash_child_pid = 0
        proc2 = start_daemon(engine_bin, pdir, profile_name="live-v4-crash")
        try:
            port2 = wait_for_ready(pdir, proc2)
            sc_a2, _, b_a2 = raw_http_request(
                port2,
                "POST",
                "/v1/agents",
                headers=xrw,
                body=json.dumps(
                    {
                        "project_id": proj_id,
                        "name": "Daemon Crash Agent",
                        "kind": "worker",
                        "provider_cmd": f"{sys.executable} mock_crash.py {dcrash_pid_file} {dcrash_tok_file}",
                        "provider_cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            a2_id = json.loads(b_a2.decode("utf-8"))["agent"]["id"]
            assert sc_a2 == 200

            sse2 = LiveSseSubscriber(port2, "/v1/events?live=1")
            sse2.start()
            _ = sse2.next_event(timeout=3.0)
            try:
                sc_qdc, _, b_qdc = raw_http_request(
                    port2,
                    "POST",
                    f"/v1/agents/{a2_id}/queue",
                    headers=xrw,
                    body=json.dumps({"text": "daemon will sigkill", "source_id": "dc-1"}).encode("utf-8"),
                )
                j_qdc = json.loads(b_qdc.decode("utf-8"))
                dc_turn_id = j_qdc["turn_id"]
                assert sc_qdc == 200 and j_qdc["started"] is True
                _, r_dc = collect_sse_until(
                    sse2,
                    lambda e: e["event"] == "turn_delta"
                    and "CRASH_READY" in json.loads(e["data"]).get("text", ""),
                    timeout_s=5.0,
                )
                assert r_dc is not None
                dcrash_child_pid = int(dcrash_pid_file.read_text(encoding="utf-8").strip())
                dc_tok = dcrash_tok_file.read_text(encoding="utf-8").strip()
            finally:
                sse2.close()

            # Simulate sudden daemon crash with SIGKILL
            proc2.kill()
            proc2.wait(timeout=5)

            # Restart daemon on same profile dir -> startup reconciliation MUST mark turn & queue unknown_outcome + revoke token!
            proc3 = start_daemon(engine_bin, pdir, profile_name="live-v4-crash")
            try:
                port3 = wait_for_ready(pdir, proc3)
                sc_dt3, _, b_dt3 = raw_http_request(port3, "GET", f"/v1/turns/{dc_turn_id}")
                t3 = json.loads(b_dt3.decode("utf-8"))["turn"]
                sc_q3_r, _, b_q3_r = raw_http_request(port3, "GET", f"/v1/agents/{a2_id}/queue")
                q3_items = json.loads(b_q3_r.decode("utf-8"))["items"]
                sc_mcp3, _, _ = raw_http_request(
                    port3,
                    "POST",
                    "/mcp/control",
                    headers={"Authorization": f"Bearer {dc_tok}"},
                    body=b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"aq_status","arguments":{}}}',
                )
                check(
                    "10. Daemon SIGKILL mid-turn -> restart reconciles turn & queue to unknown_outcome and revokes MCP token (403)",
                    sc_dt3 == 200
                    and t3["state"] == "unknown_outcome"
                    and sc_q3_r == 200
                    and q3_items[0]["status"] == "unknown_outcome"
                    and sc_mcp3 == 403,
                    f"turn={t3['state']} q={q3_items} mcp={sc_mcp3}",
                )
                proc3.send_signal(signal.SIGTERM)
                _, err3 = proc3.communicate(timeout=5)
                assert proc3.returncode == 0 and "ERROR: LeakSanitizer" not in err3, err3
            finally:
                if proc3.poll() is None:
                    proc3.kill()
                    proc3.wait(timeout=5)
        finally:
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=5)
            if dcrash_child_pid > 1:
                try:
                    os.killpg(dcrash_child_pid, signal.SIGKILL)
                except OSError:
                    try:
                        os.kill(dcrash_child_pid, signal.SIGKILL)
                    except OSError:
                        pass

        # --- Test 11: Live R1-06 v3->v4 upgrade + R1-21 empty snapshot id=0 + R1-10 >250-event
        #     multi-page SSE replay + R1-22 split UTF-8 + R2-03 + R2-05 + R2-07 + R1-07 live drain ---
        v3_dir = Path(tmp) / "v3_upgrade_profile"
        v3_work = v3_dir / "work"
        v3_work.mkdir(parents=True)

        # Build a genuine v3 SQLite fixture BEFORE starting the daemon (no v4 columns/tables).
        v3_db = v3_dir / "state.db"
        conn = sqlite3.connect(str(v3_db))
        conn.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                workspace_rel_path TEXT NOT NULL,
                created_at_ms INTEGER NOT NULL
            );
            CREATE TABLE agents (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'idle',
                created_at_ms INTEGER NOT NULL
            );
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                workspace_rel TEXT NOT NULL,
                node_kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                created_by_exec_id TEXT,
                created_by_agent_id TEXT,
                created_at_ms INTEGER NOT NULL
            );
            CREATE TABLE execution_tokens (
                token_sha256 TEXT PRIMARY KEY,
                execution_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0,
                expires_at_ms INTEGER NOT NULL,
                created_at_ms INTEGER NOT NULL
            );
            CREATE TABLE bootstrap_tokens (
                token_sha256 TEXT PRIMARY KEY,
                expires_at_ms INTEGER NOT NULL,
                consumed INTEGER NOT NULL DEFAULT 0,
                created_at_ms INTEGER NOT NULL
            );
            CREATE TABLE web_sessions (
                session_id TEXT PRIMARY KEY,
                token_sha256 TEXT NOT NULL UNIQUE,
                csrf_sha256 TEXT NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0,
                expires_at_ms INTEGER NOT NULL,
                created_at_ms INTEGER NOT NULL
            );
            CREATE TABLE executions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                command_redacted TEXT NOT NULL,
                cwd_rel TEXT NOT NULL,
                pid INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL,
                exit_code INTEGER,
                signal_num INTEGER,
                output_preview TEXT NOT NULL DEFAULT '',
                started_at_ms INTEGER NOT NULL,
                finished_at_ms INTEGER,
                timeout_ms INTEGER NOT NULL
            );
            CREATE TABLE journal_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at_ms INTEGER NOT NULL
            );
            INSERT INTO schema_meta(key, value) VALUES ('schema_version', '3');
            INSERT INTO projects(id, name, workspace_rel_path, created_at_ms)
                VALUES ('proj-v3-live', 'Live V3 Project', '.', 1700000000001);
            INSERT INTO agents(id, project_id, name, kind, state, created_at_ms)
                VALUES ('agent-v3-live', 'proj-v3-live', 'Migrated V3 Bot', 'claude', 'idle', 1700000000002);
            """
        )
        conn.commit()
        conn.close()

        # Write a provider that splits 2/3/4-byte UTF-8 chars across separate os.write() calls (R1-22).
        utf8_script = v3_work / "mock_utf8_split.py"
        utf8_script.write_text(
            """import json, os, sys, time
prefix = b'{"type":"assistant_delta","text":"'
payload = "a\\u00e9\\u4e2d\\U0001f680z".encode("utf-8")
suffix = b'"}\\n'
os.write(1, prefix)
for b in payload:
    os.write(1, bytes([b]))
    time.sleep(0.01)
os.write(1, suffix)
os.write(1, (json.dumps({"type": "result", "outcome": "completed", "summary": "utf8-ok"}) + "\\n").encode("utf-8"))
""",
            encoding="utf-8",
        )
        fast_ok_script = v3_work / "mock_fast_ok.py"
        fast_ok_script.write_text(
            """import json, sys
sys.stdout.write(json.dumps({"type": "assistant_delta", "text": "drained"}) + "\\n")
sys.stdout.write(json.dumps({"type": "result", "outcome": "completed", "summary": "ok"}) + "\\n")
sys.stdout.flush()
""",
            encoding="utf-8",
        )

        proc4 = start_daemon(engine_bin, v3_dir, profile_name="live-r1r2")
        try:
            port4 = wait_for_ready(v3_dir, proc4)
            sock4 = v3_dir / "control.sock"

            # 11a. R1-21: empty journal DB snapshot advertises id: 0 (NEVER id: 1) & reconnect receives seq 1
            sc_e0, _, b_e0 = raw_http_request(port4, "GET", "/v1/events?count=1")
            e0_txt = b_e0.decode("utf-8")
            sc_v3a, _, b_v3a = raw_http_request(port4, "GET", "/v1/agents")
            v3_agents = json.loads(b_v3a.decode("utf-8")).get("agents", [])
            check(
                "11a. R1-06 + R1-21 real on-disk v3 DB upgrades cleanly to v4 & empty SSE snapshot emits id: 0",
                sc_e0 == 200
                and "id: 0\nevent: status\n" in e0_txt
                and "id: 1\n" not in e0_txt
                and sc_v3a == 200
                and len(v3_agents) == 1
                and v3_agents[0]["id"] == "agent-v3-live"
                and v3_agents[0]["timeout_ms"] == 30000,
                f"e0={e0_txt!r} agents={v3_agents}",
            )

            # 11b. R2-07: live control.sock status matches HTTP /v1/status
            http_st4 = json.loads(raw_http_request(port4, "GET", "/v1/status")[2].decode("utf-8"))
            ctrl_st4 = unix_control_rpc(sock4, {"op": "status"})["status"]
            check(
                "11b. R2-07 live control.sock status matches HTTP /v1/status (background_mode, phase, awake, counts)",
                ctrl_st4["background_mode"] == http_st4["background_mode"] is True
                and ctrl_st4["phase"] == http_st4["phase"] == "running"
                and ctrl_st4["awake"] == http_st4["awake"] == "idle"
                and ctrl_st4["pending_queue_items"] == http_st4["pending_queue_items"] == 0
                and ctrl_st4["agents_count"] == http_st4["agents_count"] == 1,
                f"ctrl={ctrl_st4} http={http_st4}",
            )

            # 11c. R1-22: byte-by-byte split 2/3/4-byte UTF-8 across read() preserved intact
            sc_u8, _, b_u8 = raw_http_request(
                port4,
                "POST",
                "/v1/agents/agent-v3-live/turns",
                headers=xrw,
                body=json.dumps(
                    {
                        "prompt": "utf8 split check",
                        "cmd": f"{sys.executable} mock_utf8_split.py",
                        "cwd_rel": "work",
                        "source_id": "live-utf8-src",
                    }
                ).encode("utf-8"),
            )
            j_u8 = json.loads(b_u8.decode("utf-8"))
            u8_tid = j_u8.get("turn_id", "")
            u8_turn: dict = {}
            deadline_u8 = time.monotonic() + 5.0
            while time.monotonic() < deadline_u8:
                _, _, bt = raw_http_request(port4, "GET", f"/v1/turns/{u8_tid}")
                u8_turn = json.loads(bt.decode("utf-8")).get("turn", {})
                if u8_turn.get("state") in ("completed", "failed", "unknown_outcome"):
                    break
                time.sleep(0.03)
            check(
                "11c. R1-22 byte-by-byte split 2/3/4-byte UTF-8 chars preserved intact across read()",
                sc_u8 == 200
                and u8_turn.get("state") == "completed"
                and u8_turn.get("assistant_text") == "a\u00e9\u4e2d\U0001f680z",
                f"sc={sc_u8} turn={u8_turn}",
            )

            # 11d. R2-03 + R2-05: re-submitting completed direct turn source_id to /queue returns
            #      prior turn cleanly without blocking queue, and invalid timeout_ms -> 400 on both!
            sc_dupq, _, b_dupq = raw_http_request(
                port4,
                "POST",
                "/v1/agents/agent-v3-live/queue",
                headers=xrw,
                body=json.dumps({"text": "dup direct", "source_id": "live-utf8-src"}).encode("utf-8"),
            )
            j_dupq = json.loads(b_dupq.decode("utf-8"))
            sc_badto_q, _, _ = raw_http_request(
                port4,
                "POST",
                "/v1/agents/agent-v3-live/queue",
                headers=xrw,
                body=b'{"text":"bad timeout","timeout_ms":"invalid"}',
            )
            sc_badto_t, _, _ = raw_http_request(
                port4,
                "POST",
                "/v1/agents/agent-v3-live/turns",
                headers=xrw,
                body=b'{"prompt":"bad timeout","cmd":"echo hi","timeout_ms":"invalid"}',
            )
            check(
                "11d. R2-03 unified source_id dedup (/turns -> /queue) + R2-05 invalid timeout_ms 400 parity",
                sc_dupq == 200
                and j_dupq.get("deduplicated") is True
                and j_dupq.get("turn_id") == u8_tid
                and j_dupq.get("item") is None
                and sc_badto_q == 400
                and sc_badto_t == 400,
                f"dup={j_dupq} badto=({sc_badto_q},{sc_badto_t})",
            )

            # 11e. R1-07: saturate MAX_CONCURRENT_EXECS (16) briefly so idle agent spawn fails
            #      pre-exec (429), verify daemon poll() retries automatically and completes once free!
            sc_ag_r, _, b_ag_r = raw_http_request(
                port4,
                "POST",
                "/v1/agents",
                headers=xrw,
                body=json.dumps(
                    {
                        "project_id": "proj-v3-live",
                        "name": "Retry Drain Bot",
                        "kind": "worker",
                        "provider_cmd": f"{sys.executable} mock_fast_ok.py",
                        "provider_cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            ag_retry_id = json.loads(b_ag_r.decode("utf-8"))["agent"]["id"]
            assert sc_ag_r == 200
            for _ in range(16):
                sc_fill, _, _ = raw_http_request(
                    port4,
                    "POST",
                    "/v1/executions",
                    headers=xrw,
                    body=b'{"command":"sleep 0.8","cwd_rel":"work","timeout_ms":5000}',
                )
                assert sc_fill == 200
            sc_qr, _, b_qr = raw_http_request(
                port4,
                "POST",
                f"/v1/agents/{ag_retry_id}/queue",
                headers=xrw,
                body=json.dumps({"text": "retry drain", "source_id": "live-retry-1"}).encode("utf-8"),
            )
            j_qr = json.loads(b_qr.decode("utf-8"))
            assert sc_qr == 200 and j_qr.get("started") is False
            retry_done = False
            deadline_r = time.monotonic() + 5.0
            q_retry_items: list[dict] = []
            while time.monotonic() < deadline_r:
                _, _, bql = raw_http_request(port4, "GET", f"/v1/agents/{ag_retry_id}/queue")
                q_retry_items = json.loads(bql.decode("utf-8")).get("items", [])
                if q_retry_items and q_retry_items[0].get("status") == "completed":
                    retry_done = True
                    break
                time.sleep(0.05)
            # Verify R4-06 directly in SQLite: completed retried item cleared retry_after_ms=0 & last_error=''!
            db_r_conn = sqlite3.connect(str(v3_db))
            db_r_row = db_r_conn.execute(
                "SELECT status, retry_count, retry_after_ms, last_error FROM agent_queue WHERE agent_id = ? AND source_id = 'live-retry-1'",
                (ag_retry_id,),
            ).fetchone()
            db_r_conn.close()
            check(
                "11e. R1-07 + R4-06 temporarily saturated supervisor (429) retries via poll(), completes & clears DB retry_after_ms/last_error",
                retry_done
                and q_retry_items[0].get("retry_count", 0) >= 1
                and q_retry_items[0].get("retry_after_ms") == 0
                and q_retry_items[0].get("last_error") == ""
                and db_r_row is not None
                and db_r_row[0] == "completed"
                and db_r_row[1] >= 1
                and db_r_row[2] == 0
                and db_r_row[3] == "",
                f"items={q_retry_items} db_row={db_r_row}",
            )

            # 11f. R1-10: generate >250 durable events and verify live SSE ?live=1&after_seq=0
            #      delivers 100% of events across multiple pages + live handoff with 0 gaps & 0 dups!
            for idx in range(260):
                sc_tk, _, _ = raw_http_request(
                    port4,
                    "POST",
                    "/v1/tasks",
                    headers=xrw,
                    body=json.dumps({"title": f"sse-page-{idx}", "workspace_rel": "."}).encode("utf-8"),
                )
                assert sc_tk == 200
            latest_before_sub = json.loads(raw_http_request(port4, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"]
            assert latest_before_sub >= 260
            sse_mp = LiveSseSubscriber(port4, "/v1/events?live=1&after_seq=0")
            sse_mp.start()
            try:
                mp_events, mp_snap = collect_sse_until(
                    sse_mp, lambda e: e["event"] == "status", timeout_s=8.0
                )
                assert mp_snap is not None
                replayed_ids = [
                    int(e["id"]) for e in mp_events if e["event"] != "status" and e["id"] is not None
                ]
                # Trigger 1 live event after handoff and verify exact next seq with 0 duplicates!
                sc_live_t, _, b_live_t = raw_http_request(
                    port4,
                    "POST",
                    "/v1/tasks",
                    headers=xrw,
                    body=b'{"title":"post-handoff-live","workspace_rel":"."}',
                )
                live_seq = json.loads(b_live_t.decode("utf-8"))["seq"]
                assert sc_live_t == 200
                _, live_ev = collect_sse_until(
                    sse_mp, lambda e: e["id"] == live_seq or str(e["id"]) == str(live_seq), timeout_s=5.0
                )
                expected_replayed = list(range(1, latest_before_sub + 1))
                check(
                    "11f. R1-10 >250 events multi-page SSE replay + live handoff: 0 gaps, 0 duplicates",
                    replayed_ids == expected_replayed
                    and live_ev is not None
                    and live_ev["event"] == "task_created",
                    f"replayed_count={len(replayed_ids)} expected={len(expected_replayed)} live_ev={live_ev}",
                )
            finally:
                sse_mp.close()

            # 11g. R1-10 partial: paginated catch-up GET /v1/events?after_seq=N&limit=50 across >250
            #      events delivers 100% of events 1..latest_seq with 0 skipped records & 0 duplicates!
            target_hi = json.loads(raw_http_request(port4, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"]
            pag_cursor = 0
            pag_ids: list[int] = []
            pag_chunks = 0
            while pag_cursor < target_hi and pag_chunks < 30:
                sc_pg, hdrs_pg, body_pg = raw_http_request(
                    port4, "GET", f"/v1/events?after_seq={pag_cursor}&limit=50"
                )
                assert sc_pg == 200
                chunk_txt = body_pg.decode("utf-8")
                chunk_ids: list[int] = []
                for block in chunk_txt.split("\n\n"):
                    bid = None
                    bev = None
                    for ln in block.splitlines():
                        if ln.startswith("id: "):
                            bid = int(ln[4:].strip())
                        elif ln.startswith("event: "):
                            bev = ln[7:].strip()
                    if bid is not None and bev not in ("status", "replay_chunk"):
                        chunk_ids.append(bid)
                pag_ids.extend(chunk_ids)
                last_deliv = int(hdrs_pg.get("x-aq-last-delivered-seq", "0"))
                assert chunk_ids and last_deliv == chunk_ids[-1], (last_deliv, chunk_ids[:3], chunk_ids[-3:])
                pag_cursor = last_deliv
                pag_chunks += 1
                if hdrs_pg.get("x-aq-replay-incomplete") != "true":
                    break
            check(
                "11g. R1-10 partial paginated catch-up (?after_seq&limit=50) delivers 1..hi_seq with 0 gaps & 0 dups",
                pag_ids == list(range(1, target_hi + 1)) and pag_chunks >= 5,
                f"got={len(pag_ids)} expected={target_hi} chunks={pag_chunks}",
            )

            # 11h. R5-02 live local-socket SSE ordering: POST /queue draining idle agent delivers
            #      BOTH queue_enqueued (seq=N) AND turn_started (seq=N+1) in exact journal order,
            #      matching ?once=1&after_seq reconnect!
            sc_ag502, _, b_ag502 = raw_http_request(
                port4,
                "POST",
                "/v1/agents",
                headers=xrw,
                body=json.dumps(
                    {
                        "project_id": "proj-v3-live",
                        "name": "R502 SSE Bot",
                        "kind": "worker",
                        "provider_cmd": f"{sys.executable} mock_fast_ok.py",
                        "provider_cwd_rel": "work",
                    }
                ).encode("utf-8"),
            )
            ag502_id = json.loads(b_ag502.decode("utf-8"))["agent"]["id"]
            assert sc_ag502 == 200
            base_seq_502 = json.loads(raw_http_request(port4, "GET", "/v1/status")[2].decode("utf-8"))["latest_seq"]
            sse_502 = LiveSseSubscriber(port4, "/v1/events?live=1")
            sse_502.start()
            _ = sse_502.next_event(timeout=3.0)
            try:
                sc_q502, _, b_q502 = raw_http_request(
                    port4,
                    "POST",
                    f"/v1/agents/{ag502_id}/queue",
                    headers=xrw,
                    body=json.dumps({"text": "r502 live sse order", "source_id": "live-r502-1"}).encode("utf-8"),
                )
                j_q502 = json.loads(b_q502.decode("utf-8"))
                assert sc_q502 == 200 and j_q502.get("started") is True
                t502_id = j_q502["turn_id"]
                evs_502, fin_502 = collect_sse_until(
                    sse_502,
                    lambda e: e["event"] == "turn_finished"
                    and json.loads(e["data"]).get("id") == t502_id,
                    timeout_s=5.0,
                )
                assert fin_502 is not None
            finally:
                sse_502.close()
            live_pairs_502 = [(int(e["id"]), e["event"]) for e in evs_502 if e["id"] is not None]
            sc_rep502, _, b_rep502 = raw_http_request(
                port4, "GET", f"/v1/events?once=1&after_seq={base_seq_502}"
            )
            assert sc_rep502 == 200
            replay_pairs_502: list[tuple[int, str]] = []
            for block in b_rep502.decode("utf-8").split("\n\n"):
                bid = None
                bev = None
                for ln in block.splitlines():
                    if ln.startswith("id: "):
                        bid = int(ln[4:].strip())
                    elif ln.startswith("event: "):
                        bev = ln[7:].strip()
                if bid is not None and bev not in (None, "status"):
                    replay_pairs_502.append((bid, bev))
            check(
                "11h. R5-02 live SSE delivers queue_enqueued (seq=N) BEFORE turn_started (seq=N+1), matching ?after_seq",
                len(live_pairs_502) >= 2
                and live_pairs_502[0][1] == "queue_enqueued"
                and live_pairs_502[1][1] == "turn_started"
                and live_pairs_502[1][0] == live_pairs_502[0][0] + 1
                and live_pairs_502 == replay_pairs_502,
                f"live={live_pairs_502} replay={replay_pairs_502}",
            )

            proc4.send_signal(signal.SIGTERM)
            _, err4 = proc4.communicate(timeout=5)
            assert proc4.returncode == 0 and "ERROR: LeakSanitizer" not in err4, err4
        finally:
            if proc4.poll() is None:
                proc4.kill()
                proc4.wait(timeout=5)

    # --- Test 12: R4-04 partial + R6-06 + R6-05 live transferred pre-`paused` DB migration,
    #     durable queue_paused, restart persistence, auth/CSRF gates, and POST /queue/resume ---
    with tempfile.TemporaryDirectory(prefix="aq_live_r5r6_mig_") as td_mig:
        mig_dir = Path(td_mig)
        mig_work = mig_dir / "work"
        mig_work.mkdir(parents=True, exist_ok=True)
        mig_db = mig_dir / "state.db"
        mig_fast = mig_work / "mock_fast_ok.py"
        mig_fast.write_text(
            """import json, sys
sys.stdout.write(json.dumps({"type": "assistant_delta", "text": "resumed-ok"}) + "\\n")
sys.stdout.write(json.dumps({"type": "result", "outcome": "completed", "summary": "resumed-done"}) + "\\n")
sys.stdout.flush()
""",
            encoding="utf-8",
        )
        # Pre-`paused` transferred SQLite DB (schema_version='4', NO queue_paused_v1_migrated flag):
        # agent has an unrecovered unknown_outcome turn and a held 'queued' (retry_count=0) item!
        mconn = sqlite3.connect(str(mig_db))
        mconn.executescript(
            f"""
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta(key, value) VALUES ('schema_version', '4');
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', provider_cmd TEXT NOT NULL DEFAULT '', provider_cwd_rel TEXT NOT NULL DEFAULT '.', budget_cents INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL DEFAULT 30000, created_at_ms INTEGER NOT NULL);
            CREATE TABLE turns (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), project_id TEXT NOT NULL, execution_id TEXT NOT NULL, queue_item_id TEXT, source_id TEXT, prompt TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, state TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_cents INTEGER NOT NULL DEFAULT 0, spend_units INTEGER NOT NULL DEFAULT 0, spend_partial INTEGER NOT NULL DEFAULT 0, budget_cents INTEGER NOT NULL DEFAULT 0, started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER);
            CREATE TABLE agent_queue (id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, agent_id TEXT NOT NULL REFERENCES agents(id), source_id TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, turn_id TEXT, cmd_override TEXT NOT NULL DEFAULT '', cwd_override TEXT NOT NULL DEFAULT '', budget_override INTEGER NOT NULL DEFAULT 0, timeout_override INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL, started_at_ms INTEGER, finished_at_ms INTEGER, retry_count INTEGER NOT NULL DEFAULT 0, retry_after_ms INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', UNIQUE(agent_id, source_id));
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO projects VALUES ('proj-mig', 'Migrated Proj', '.', 1700000000000);
            INSERT INTO agents VALUES ('ag-mig', 'proj-mig', 'Migrated Agent', 'worker', 'idle', '{sys.executable} mock_fast_ok.py', 'work', 0, 30000, 1700000000001);
            INSERT INTO turns VALUES ('turn-mig-uo', 'ag-mig', 'proj-mig', 'exec-mig-1', 'q-mig-1', 'mig-1', 'crashed before upgrade', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1700000000100, 1700000000200);
            INSERT INTO agent_queue VALUES ('q-mig-1', 1, 'ag-mig', 'mig-1', 'crashed before upgrade', 'queue', 0, 'unknown_outcome', 'turn-mig-uo', '', '', 0, 0, 1700000000090, 1700000000100, 1700000000200, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-mig-held', 2, 'ag-mig', 'mig-held', 'held behind crash', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1700000000150, NULL, NULL, 0, 0, '');
            """
        )
        mconn.commit()
        mconn.close()

        proc5 = start_daemon(engine_bin, mig_dir, profile_name="live-mig-r404")
        try:
            port5 = wait_for_ready(mig_dir, proc5)
            sock5 = mig_dir / "control.sock"
            # Wait >150ms across multiple poll() ticks: held item MUST migrate to 'paused' & NEVER auto-run!
            time.sleep(0.2)
            sc_qm, _, b_qm = raw_http_request(port5, "GET", "/v1/agents/ag-mig/queue")
            qm_items = {it["id"]: it for it in json.loads(b_qm.decode("utf-8"))["items"]}
            sc_ev_m, _, b_ev_m = raw_http_request(port5, "GET", "/v1/events?once=1&after_seq=0")
            ev_m_txt = b_ev_m.decode("utf-8")
            check(
                "12a. R4-04 partial + R6-06 transferred pre-paused DB migrates held item to paused with durable queue_paused event (never auto-runs)",
                sc_qm == 200
                and qm_items["q-mig-held"]["status"] == "paused"
                and sc_ev_m == 200
                and "event: queue_paused\n" in ev_m_txt
                and '"queue_id":"q-mig-held"' in ev_m_txt
                and '"reason":"migration_held_behind_failure"' in ev_m_txt,
                f"items={qm_items} ev={ev_m_txt!r}",
            )

            # Mint bootstrap -> cookie + CSRF for authorized POST /v1/agents/ag-mig/queue/resume
            boot5 = unix_control_rpc(sock5, {"op": "mint_bootstrap", "ttl_secs": 60})
            sc_ex5, hdrs_ex5, b_ex5 = raw_http_request(
                port5,
                "POST",
                "/v1/auth/exchange",
                headers=xrw,
                body=json.dumps({"code": boot5["bootstrap_code"]}).encode("utf-8"),
            )
            assert sc_ex5 == 200
            csrf5 = json.loads(b_ex5.decode("utf-8"))["csrf_token"]
            cookie5 = hdrs_ex5["set-cookie"].split(";", 1)[0]

            # Guard checks: cookie without X-AQ-CSRF -> 403; worker actor -> 403; GET -> 405
            sc_r_nocsrf, _, _ = raw_http_request(
                port5,
                "POST",
                "/v1/agents/ag-mig/queue/resume",
                headers={**xrw, "Cookie": cookie5},
            )
            sc_r_worker, _, _ = raw_http_request(
                port5,
                "POST",
                "/v1/agents/ag-mig/queue/resume",
                headers={"Cookie": cookie5, "X-AQ-CSRF": csrf5, "X-AQ-Actor-Kind": "worker"},
            )
            sc_r_get, _, _ = raw_http_request(
                port5,
                "GET",
                "/v1/agents/ag-mig/queue/resume",
                headers={"Cookie": cookie5},
            )

            # Subscribe live SSE, then invoke authorized POST /v1/agents/ag-mig/queue/resume!
            sse_res5 = LiveSseSubscriber(port5, "/v1/events?live=1")
            sse_res5.start()
            _ = sse_res5.next_event(timeout=3.0)
            try:
                sc_r_ok, _, b_r_ok = raw_http_request(
                    port5,
                    "POST",
                    "/v1/agents/ag-mig/queue/resume",
                    headers={
                        "Cookie": cookie5,
                        "X-AQ-CSRF": csrf5,
                        "X-AQ-Actor-Kind": "project_orchestrator",
                        "X-AQ-Actor-Project": "proj-mig",
                    },
                )
                j_r_ok = json.loads(b_r_ok.decode("utf-8"))
                evs_r5, fin_r5 = collect_sse_until(
                    sse_res5,
                    lambda e: e["event"] == "turn_finished",
                    timeout_s=5.0,
                )
                assert fin_r5 is not None
            finally:
                sse_res5.close()

            r5_pairs = [(int(e["id"]), e["event"]) for e in evs_r5 if e["id"] is not None]
            # Repeat resume -> idempotent resumed: 0
            sc_r_idem, _, b_r_idem = raw_http_request(
                port5,
                "POST",
                "/v1/agents/ag-mig/queue/resume",
                headers={"Cookie": cookie5, "X-AQ-CSRF": csrf5},
            )
            j_r_idem = json.loads(b_r_idem.decode("utf-8"))
            _, _, b_qm2 = raw_http_request(port5, "GET", "/v1/agents/ag-mig/queue")
            qm_items2 = {it["id"]: it for it in json.loads(b_qm2.decode("utf-8"))["items"]}
            check(
                "12b. R6-05 authorized POST /queue/resume enforces CSRF/authority, emits queue_resumed -> turn_started in order, drains to completed, and is idempotent",
                sc_r_nocsrf == 403
                and sc_r_worker == 403
                and sc_r_get == 405
                and sc_r_ok == 200
                and j_r_ok.get("resumed") == 1
                and len(r5_pairs) >= 2
                and r5_pairs[0][1] == "queue_resumed"
                and r5_pairs[1][1] == "turn_started"
                and r5_pairs[1][0] == r5_pairs[0][0] + 1
                and qm_items2["q-mig-held"]["status"] == "completed"
                and sc_r_idem == 200
                and j_r_idem.get("resumed") == 0,
                f"guards=({sc_r_nocsrf},{sc_r_worker},{sc_r_get}) ok={j_r_ok} sse={r5_pairs} q2={qm_items2} idem={j_r_idem}",
            )

            proc5.send_signal(signal.SIGTERM)
            _, err5 = proc5.communicate(timeout=5)
            assert proc5.returncode == 0 and "ERROR: LeakSanitizer" not in err5, err5
        finally:
            if proc5.poll() is None:
                proc5.kill()
                proc5.wait(timeout=5)

    # --- Test 13: Delta Review R7/R8 live regressions (R4-04 backward clock jump,
    #     R8-05 1007c95-shaped DB, R1-07 duplicate source_id during pending compensation,
    #     R4-06 authoritative running status + compensation_pending=true on enqueue & resume) ---
    with tempfile.TemporaryDirectory(prefix="aq_live_r7r8_") as td_r7:
        r7_dir = Path(td_r7)

        # 13a. R4-04: pre-paused DB with backward clock jump (completed T=2000 BEFORE unknown_outcome T=1500)
        clk_dir = r7_dir / "r404_clock"
        clk_work = clk_dir / "work"
        clk_work.mkdir(parents=True, exist_ok=True)
        clk_fast = clk_work / "mock_fast_ok.py"
        clk_fast.write_text(
            """import json, sys
sys.stdout.write(json.dumps({"type": "assistant_delta", "text": "ok"}) + "\\n")
sys.stdout.write(json.dumps({"type": "result", "outcome": "completed", "summary": "ok"}) + "\\n")
sys.stdout.flush()
""",
            encoding="utf-8",
        )
        clk_db = clk_dir / "state.db"
        c_conn = sqlite3.connect(str(clk_db))
        c_conn.executescript(
            f"""
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta(key, value) VALUES ('schema_version', '4');
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', provider_cmd TEXT NOT NULL DEFAULT '', provider_cwd_rel TEXT NOT NULL DEFAULT '.', budget_cents INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL DEFAULT 30000, created_at_ms INTEGER NOT NULL);
            CREATE TABLE turns (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), project_id TEXT NOT NULL, execution_id TEXT NOT NULL, queue_item_id TEXT, source_id TEXT, prompt TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, state TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_cents INTEGER NOT NULL DEFAULT 0, spend_units INTEGER NOT NULL DEFAULT 0, spend_partial INTEGER NOT NULL DEFAULT 0, budget_cents INTEGER NOT NULL DEFAULT 0, started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER);
            CREATE TABLE agent_queue (id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, agent_id TEXT NOT NULL REFERENCES agents(id), source_id TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, turn_id TEXT, cmd_override TEXT NOT NULL DEFAULT '', cwd_override TEXT NOT NULL DEFAULT '', budget_override INTEGER NOT NULL DEFAULT 0, timeout_override INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL, started_at_ms INTEGER, finished_at_ms INTEGER, retry_count INTEGER NOT NULL DEFAULT 0, retry_after_ms INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', UNIQUE(agent_id, source_id));
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO projects VALUES ('proj-clk', 'Clock Jump Proj', 'work', 1000);
            INSERT INTO agents VALUES ('ag-clk-j', 'proj-clk', 'Clock Journal Bot', 'worker', 'idle', '{sys.executable} mock_fast_ok.py', 'work', 0, 30000, 1001);
            INSERT INTO agents VALUES ('ag-clk-rid', 'proj-clk', 'Clock Rowid Bot', 'worker', 'idle', '{sys.executable} mock_fast_ok.py', 'work', 0, 30000, 1002);
            -- Earlier completed turn has HIGHER wall-clock timestamp (T=2000) than later unknown_outcome (T=1500)!
            INSERT INTO turns VALUES ('t-clk-ok', 'ag-clk-j', 'proj-clk', 'e-clk-1', NULL, NULL, 'early ok', 'echo', 'work', 'completed', '', 'ok', 0, 0, 0, 0, 0, 0, 1900, 2000);
            INSERT INTO turns VALUES ('t-clk-uo', 'ag-clk-j', 'proj-clk', 'e-clk-2', 'q-clk-uo', 's-clk-uo', 'later uo', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1400, 1500);
            INSERT INTO agent_queue VALUES ('q-clk-uo', 1, 'ag-clk-j', 's-clk-uo', 'later uo', 'queue', 0, 'unknown_outcome', 't-clk-uo', '', '', 0, 0, 1390, 1400, 1500, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-clk-held', 2, 'ag-clk-j', 's-clk-held', 'held behind backward-clock uo', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1450, NULL, NULL, 0, 0, '');
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (1, 'turn_started', '{{"id":"t-clk-ok","agent_id":"ag-clk-j"}}', 1900);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (2, 'turn_finished', '{{"id":"t-clk-ok","agent_id":"ag-clk-j","state":"completed"}}', 2000);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (3, 'turn_started', '{{"id":"t-clk-uo","agent_id":"ag-clk-j"}}', 1400);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (4, 'queue_enqueued', '{{"id":"q-clk-held","agent_id":"ag-clk-j"}}', 1450);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (5, 'turn_finished', '{{"id":"t-clk-uo","agent_id":"ag-clk-j","queue_item_id":"q-clk-uo","state":"unknown_outcome"}}', 1500);
            -- Rowid fallback agent (no journal entries): completed T=2000 (rowid earlier) vs unknown_outcome T=1500 (rowid later)
            INSERT INTO turns VALUES ('t-rid-ok', 'ag-clk-rid', 'proj-clk', 'e-rid-1', NULL, NULL, 'early ok', 'echo', 'work', 'completed', '', 'ok', 0, 0, 0, 0, 0, 0, 1900, 2000);
            INSERT INTO turns VALUES ('t-rid-uo', 'ag-clk-rid', 'proj-clk', 'e-rid-2', NULL, NULL, 'later uo', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1400, 1500);
            INSERT INTO agent_queue VALUES ('q-rid-held', 3, 'ag-clk-rid', 's-rid-held', 'held behind rowid uo', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1450, NULL, NULL, 0, 0, '');
            """
        )
        c_conn.commit()
        c_conn.close()

        proc6 = start_daemon(engine_bin, clk_dir, profile_name="live-r404-clk")
        try:
            port6 = wait_for_ready(clk_dir, proc6)
            time.sleep(0.22)
            _, _, bq_cj = raw_http_request(port6, "GET", "/v1/agents/ag-clk-j/queue")
            _, _, bq_cr = raw_http_request(port6, "GET", "/v1/agents/ag-clk-rid/queue")
            cj_map = {it["id"]: it["status"] for it in json.loads(bq_cj.decode("utf-8"))["items"]}
            cr_map = {it["id"]: it["status"] for it in json.loads(bq_cr.decode("utf-8"))["items"]}
            chk_conn = sqlite3.connect(str(clk_db))
            p_evs6 = chk_conn.execute(
                "SELECT event_type, payload_json FROM journal_events WHERE event_type = 'queue_paused'"
            ).fetchall()
            chk_conn.close()
            p_qids6 = {json.loads(r[1]).get("queue_id") for r in p_evs6}
            check(
                "13a. R4-04 backward wall-clock jump (completed T=2000 vs later unknown_outcome T=1500) migrates held items to paused via causal seq/rowid and keeps them non-runnable",
                cj_map.get("q-clk-held") == "paused"
                and cr_map.get("q-rid-held") == "paused"
                and p_qids6 == {"q-clk-held", "q-rid-held"},
                f"cj={cj_map} cr={cr_map} paused_qids={p_qids6}",
            )
            proc6.send_signal(signal.SIGTERM)
            _, err6 = proc6.communicate(timeout=5)
            assert proc6.returncode == 0 and "ERROR: LeakSanitizer" not in err6, err6
        finally:
            if proc6.poll() is None:
                proc6.kill()
                proc6.wait(timeout=5)

        # 13b. R8-05: real 1007c95-shaped SQLite DB with older paused + newer queued after failure
        p1007_dir = r7_dir / "r805_1007c95"
        p1007_work = p1007_dir / "work"
        p1007_work.mkdir(parents=True, exist_ok=True)
        p1007_fast = p1007_work / "mock_fast_ok.py"
        p1007_fast.write_text(clk_fast.read_text(encoding="utf-8"), encoding="utf-8")
        p1007_db = p1007_dir / "state.db"
        conn1007 = sqlite3.connect(str(p1007_db))
        conn1007.executescript(
            f"""
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta(key, value) VALUES ('schema_version', '4');
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_rel_path TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle', provider_cmd TEXT NOT NULL DEFAULT '', provider_cwd_rel TEXT NOT NULL DEFAULT '.', budget_cents INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL DEFAULT 30000, created_at_ms INTEGER NOT NULL);
            CREATE TABLE turns (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), project_id TEXT NOT NULL, execution_id TEXT NOT NULL, queue_item_id TEXT, source_id TEXT, prompt TEXT NOT NULL, command_redacted TEXT NOT NULL, cwd_rel TEXT NOT NULL, state TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_cents INTEGER NOT NULL DEFAULT 0, spend_units INTEGER NOT NULL DEFAULT 0, spend_partial INTEGER NOT NULL DEFAULT 0, budget_cents INTEGER NOT NULL DEFAULT 0, started_at_ms INTEGER NOT NULL, finished_at_ms INTEGER);
            CREATE TABLE agent_queue (id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, agent_id TEXT NOT NULL REFERENCES agents(id), source_id TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, turn_id TEXT, cmd_override TEXT NOT NULL DEFAULT '', cwd_override TEXT NOT NULL DEFAULT '', budget_override INTEGER NOT NULL DEFAULT 0, timeout_override INTEGER NOT NULL DEFAULT 0, created_at_ms INTEGER NOT NULL, started_at_ms INTEGER, finished_at_ms INTEGER, retry_count INTEGER NOT NULL DEFAULT 0, retry_after_ms INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', UNIQUE(agent_id, source_id));
            CREATE TABLE journal_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
            INSERT INTO projects VALUES ('proj-1007', '1007c95 Proj', 'work', 1000);
            INSERT INTO agents VALUES ('ag-1007-hold', 'proj-1007', 'Hold Bot', 'worker', 'idle', '', 'work', 0, 30000, 1001);
            INSERT INTO agents VALUES ('ag-1007-run', 'proj-1007', 'Run Bot', 'worker', 'idle', '{sys.executable} mock_fast_ok.py', 'work', 0, 30000, 1002);
            INSERT INTO turns VALUES ('t-1007-f1', 'ag-1007-hold', 'proj-1007', 'e-1007-1', 'q-1007-f1', 's-1007-f1', 'old fail', 'echo', 'work', 'unknown_outcome', '', '', 0, 0, 0, 0, 0, 0, 1100, 1200);
            INSERT INTO agent_queue VALUES ('q-1007-f1', 1, 'ag-1007-hold', 's-1007-f1', 'old fail', 'queue', 0, 'unknown_outcome', 't-1007-f1', '', '', 0, 0, 1090, 1100, 1200, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-1007-old', 2, 'ag-1007-hold', 's-1007-old', 'older paused item', 'queue', 0, 'paused', NULL, '', '', 0, 0, 1150, NULL, NULL, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-1007-new', 3, 'ag-1007-hold', 's-1007-new', 'newer submitted item', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1500, NULL, NULL, 0, 0, '');
            INSERT INTO turns VALUES ('t-1007-f2', 'ag-1007-run', 'proj-1007', 'e-1007-2', 'q-1007-f2', 's-1007-f2', 'old fail 2', 'echo', 'work', 'failed', '', '', 0, 0, 0, 0, 0, 0, 1100, 1200);
            INSERT INTO agent_queue VALUES ('q-1007-f2', 4, 'ag-1007-run', 's-1007-f2', 'old fail 2', 'queue', 0, 'failed', 't-1007-f2', '', '', 0, 0, 1090, 1100, 1200, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-1007-old-r', 5, 'ag-1007-run', 's-1007-old-r', 'older paused run', 'queue', 0, 'paused', NULL, '', '', 0, 0, 1150, NULL, NULL, 0, 0, '');
            INSERT INTO agent_queue VALUES ('q-1007-new-r', 6, 'ag-1007-run', 's-1007-new-r', 'newer runnable item', 'queue', 0, 'queued', NULL, '', '', 0, 0, 1500, NULL, NULL, 0, 0, '');
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (1, 'queue_enqueued', '{{"id":"q-1007-old","agent_id":"ag-1007-hold"}}', 1150);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (2, 'turn_finished', '{{"id":"t-1007-f1","agent_id":"ag-1007-hold","state":"unknown_outcome"}}', 1200);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (3, 'queue_enqueued', '{{"id":"q-1007-new","agent_id":"ag-1007-hold"}}', 1500);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (4, 'queue_enqueued', '{{"id":"q-1007-old-r","agent_id":"ag-1007-run"}}', 1150);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (5, 'turn_finished', '{{"id":"t-1007-f2","agent_id":"ag-1007-run","state":"failed"}}', 1200);
            INSERT INTO journal_events(seq, event_type, payload_json, created_at_ms) VALUES (6, 'queue_enqueued', '{{"id":"q-1007-new-r","agent_id":"ag-1007-run"}}', 1500);
            """
        )
        conn1007.commit()
        conn1007.close()

        proc7 = start_daemon(engine_bin, p1007_dir, profile_name="live-r805-1007")
        try:
            port7 = wait_for_ready(p1007_dir, proc7)
            deadline_r8 = time.monotonic() + 5.0
            run_map7: dict[str, str] = {}
            while time.monotonic() < deadline_r8:
                _, _, bqr7 = raw_http_request(port7, "GET", "/v1/agents/ag-1007-run/queue")
                run_map7 = {it["id"]: it["status"] for it in json.loads(bqr7.decode("utf-8"))["items"]}
                if run_map7.get("q-1007-new-r") == "completed":
                    break
                time.sleep(0.03)
            _, _, bqh7 = raw_http_request(port7, "GET", "/v1/agents/ag-1007-hold/queue")
            hold_map7 = {it["id"]: it["status"] for it in json.loads(bqh7.decode("utf-8"))["items"]}
            chk1007 = sqlite3.connect(str(p1007_db))
            qp_cnt7 = chk1007.execute(
                "SELECT COUNT(*) FROM journal_events WHERE event_type = 'queue_paused'"
            ).fetchone()[0]
            chk1007.close()
            check(
                "13b. R8-05 real 1007c95-shaped DB preserves old=paused and new=queued with ZERO spurious queue_paused events",
                hold_map7.get("q-1007-old") == "paused"
                and hold_map7.get("q-1007-new") == "queued"
                and run_map7.get("q-1007-old-r") == "paused"
                and run_map7.get("q-1007-new-r") == "completed"
                and qp_cnt7 == 0,
                f"hold={hold_map7} run={run_map7} queue_paused_cnt={qp_cnt7}",
            )
            proc7.send_signal(signal.SIGTERM)
            _, err7 = proc7.communicate(timeout=5)
            assert proc7.returncode == 0 and "ERROR: LeakSanitizer" not in err7, err7
        finally:
            if proc7.poll() is None:
                proc7.kill()
                proc7.wait(timeout=5)

        # 13c & 13d. R1-07 (duplicate source_id during pending compensation -> 503) &
        #            R4-06 (authoritative SQLite running status + compensation_pending=true on enqueue & resume)
        comp_dir = r7_dir / "r107_r406_comp"
        comp_work = comp_dir / "work"
        comp_work.mkdir(parents=True, exist_ok=True)
        comp_fast = comp_work / "mock_fast_ok.py"
        comp_fast.write_text(clk_fast.read_text(encoding="utf-8"), encoding="utf-8")
        comp_db = comp_dir / "state.db"

        proc8 = start_daemon(engine_bin, comp_dir, profile_name="live-r107-r406")
        try:
            port8 = wait_for_ready(comp_dir, proc8)
            sc_p8, _, b_p8 = raw_http_request(
                port8,
                "POST",
                "/v1/projects",
                headers=xrw,
                body=b'{"name":"R107 R406 Live","workspace_rel_path":"work"}',
            )
            assert sc_p8 == 200
            proj8 = json.loads(b_p8.decode("utf-8"))["project"]["id"]

            def mk_ag8(name: str, cmd: str, cwd: str) -> str:
                sc_a, _, b_a = raw_http_request(
                    port8,
                    "POST",
                    "/v1/agents",
                    headers=xrw,
                    body=json.dumps(
                        {
                            "project_id": proj8,
                            "name": name,
                            "kind": "worker",
                            "provider_cmd": cmd,
                            "provider_cwd_rel": cwd,
                        }
                    ).encode("utf-8"),
                )
                assert sc_a == 200
                return json.loads(b_a.decode("utf-8"))["agent"]["id"]

            ag8_dir = mk_ag8("R107 Direct", f"{sys.executable} mock_fast_ok.py", "work")
            ag8_enq = mk_ag8("R406 Enqueue", f"{sys.executable} mock_fast_ok.py", "nonexistent_r406_cwd")
            ag8_res = mk_ag8("R406 Resume", f"{sys.executable} mock_fast_ok.py", "nonexistent_r406_cwd")

            # Seed one paused item on ag8_res BEFORE installing rollback fault trigger.
            # Enqueue with no cmd on a helper or seed directly in SQLite after creating an item on ag8_res.
            # Use a temporary no-provider-style paused row directly via SQLite on ag8_res:
            def exec_comp_sql(sql: str) -> None:
                c = sqlite3.connect(str(comp_db), timeout=5.0)
                c.execute(sql)
                c.commit()
                c.close()

            exec_comp_sql(
                f"INSERT INTO agent_queue(id, seq, agent_id, source_id, text, delivery, priority, status, turn_id, cmd_override, cwd_override, budget_override, timeout_override, created_at_ms, started_at_ms, finished_at_ms, retry_count, retry_after_ms, last_error) VALUES ('q-res-comp-1', 100, '{ag8_res}', 'live-r406-res-1', 'resume comp item', 'queue', 0, 'paused', NULL, '', '', 0, 0, 1700000000100, NULL, NULL, 0, 0, '')"
            )

            # Inject transient rollback failure on DELETE FROM turns!
            exec_comp_sql(
                "CREATE TRIGGER inject_abort_fail BEFORE DELETE ON turns BEGIN SELECT RAISE(ABORT, 'injected rollback fault'); END;"
            )

            # 13c: Direct turn pre-exec failure (nonexistent cwd) + rollback failure ->
            # duplicate POST /turns and POST /queue with SAME source_id MUST return 503 compensation_pending!
            sc_d1, _, _ = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_dir}/turns",
                headers=xrw,
                body=json.dumps(
                    {
                        "prompt": "direct comp",
                        "cmd": f"{sys.executable} mock_fast_ok.py",
                        "cwd_rel": "nonexistent_r107_cwd",
                        "source_id": "live-r107-dir-1",
                    }
                ).encode("utf-8"),
            )
            sc_d_dup, _, b_d_dup = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_dir}/turns",
                headers=xrw,
                body=json.dumps(
                    {
                        "prompt": "direct comp",
                        "cmd": f"{sys.executable} mock_fast_ok.py",
                        "cwd_rel": "work",
                        "source_id": "live-r107-dir-1",
                    }
                ).encode("utf-8"),
            )
            j_d_dup = json.loads(b_d_dup.decode("utf-8"))
            sc_dq_dup, _, b_dq_dup = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_dir}/queue",
                headers=xrw,
                body=json.dumps({"text": "dup via queue", "source_id": "live-r107-dir-1"}).encode("utf-8"),
            )
            j_dq_dup = json.loads(b_dq_dup.decode("utf-8"))

            # 13d: R4-06 on BOTH POST /queue AND POST /queue/resume while rollback fault is active!
            sc_e406, _, b_e406 = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_enq}/queue",
                headers=xrw,
                body=json.dumps({"text": "enq comp", "source_id": "live-r406-enq-1"}).encode("utf-8"),
            )
            j_e406 = json.loads(b_e406.decode("utf-8"))
            # Duplicate /queue on same source_id while pending -> 503 compensation_pending!
            sc_e406_dup, _, b_e406_dup = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_enq}/queue",
                headers=xrw,
                body=json.dumps({"text": "enq comp", "source_id": "live-r406-enq-1"}).encode("utf-8"),
            )
            j_e406_dup = json.loads(b_e406_dup.decode("utf-8"))

            sc_r406, _, b_r406 = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_res}/queue/resume",
                headers=xrw,
            )
            j_r406 = json.loads(b_r406.decode("utf-8"))

            # Remove rollback fault -> verify synchronous flush settles direct turn cleanly AND poll settles queue rows!
            exec_comp_sql("DROP TRIGGER inject_abort_fail;")

            sc_d_retry, _, b_d_retry = raw_http_request(
                port8,
                "POST",
                f"/v1/agents/{ag8_dir}/turns",
                headers=xrw,
                body=json.dumps(
                    {
                        "prompt": "direct comp retry",
                        "cmd": f"{sys.executable} mock_fast_ok.py",
                        "cwd_rel": "work",
                        "source_id": "live-r107-dir-1",
                    }
                ).encode("utf-8"),
            )
            j_d_retry = json.loads(b_d_retry.decode("utf-8"))
            d_retry_tid = j_d_retry.get("turn_id", "")

            deadline_c8 = time.monotonic() + 5.0
            d_final_state = ""
            enq_settled = ""
            res_settled = ""
            while time.monotonic() < deadline_c8:
                if d_retry_tid:
                    _, _, bdt = raw_http_request(port8, "GET", f"/v1/turns/{d_retry_tid}")
                    d_final_state = json.loads(bdt.decode("utf-8")).get("turn", {}).get("state", "")
                _, _, bqe = raw_http_request(port8, "GET", f"/v1/agents/{ag8_enq}/queue")
                eq_items = json.loads(bqe.decode("utf-8")).get("items", [])
                if eq_items:
                    enq_settled = eq_items[0].get("status", "")
                _, _, bqr = raw_http_request(port8, "GET", f"/v1/agents/{ag8_res}/queue")
                rq_items = json.loads(bqr.decode("utf-8")).get("items", [])
                if rq_items:
                    res_settled = rq_items[0].get("status", "")
                if d_final_state == "completed" and enq_settled == "failed" and res_settled == "failed":
                    break
                time.sleep(0.03)

            check(
                "13c. R1-07 duplicate source_id during PendingPreExecCompensate returns 503 compensation_pending (never 200) and settles cleanly once unblocked",
                sc_d1 == 400
                and sc_d_dup == 503
                and j_d_dup.get("error") == "compensation_pending"
                and j_d_dup.get("retryable") is True
                and j_d_dup.get("source_id") == "live-r107-dir-1"
                and sc_dq_dup == 503
                and j_dq_dup.get("error") == "compensation_pending"
                and sc_e406_dup == 503
                and j_e406_dup.get("error") == "compensation_pending"
                and j_e406_dup.get("item_id") == j_e406.get("item", {}).get("id")
                and sc_d_retry == 200
                and j_d_retry.get("deduplicated") is False
                and d_final_state == "completed",
                f"d1={sc_d1} d_dup=({sc_d_dup},{j_d_dup}) dq=({sc_dq_dup},{j_dq_dup}) e_dup=({sc_e406_dup},{j_e406_dup}) retry=({sc_d_retry},{j_d_retry}) fin={d_final_state}",
            )
            check(
                "13d. R4-06 failed start with pending compensation on BOTH POST /queue AND POST /queue/resume returns authoritative running status + compensation_pending=true (never fabricated queued)",
                sc_e406 == 200
                and j_e406.get("started") is False
                and j_e406.get("compensation_pending") is True
                and j_e406.get("item", {}).get("status") == "running"
                and j_e406.get("item", {}).get("turn_id") is not None
                and sc_r406 == 200
                and j_r406.get("resumed") == 1
                and j_r406.get("compensation_pending") is True
                and len(j_r406.get("items", [])) == 1
                and j_r406["items"][0].get("status") == "running"
                and j_r406["items"][0].get("turn_id") is not None
                and enq_settled == "failed"
                and res_settled == "failed",
                f"enq={j_e406} res={j_r406} settled=({enq_settled},{res_settled})",
            )

            proc8.send_signal(signal.SIGTERM)
            _, err8 = proc8.communicate(timeout=5)
            assert proc8.returncode == 0 and "ERROR: LeakSanitizer" not in err8, err8
        finally:
            if proc8.poll() is None:
                proc8.kill()
                proc8.wait(timeout=5)

    file_size = engine_bin.stat().st_size
    size_out = subprocess.check_output(["size", str(engine_bin)], text=True).strip()
    st_min, st_p50, st_p95 = summarize_ms(streaming_status_ms)
    sr_min, sr_p50, sr_p95 = summarize_ms(stress_latencies_ms)
    stress_rps = len(stress_latencies_ms) / stress_wall_s
    peak_rss_kib = max(rss_samples_kib)
    warm_noop_ms, real_edit_ms = (-1.0, -1.0) if is_sanitize else measure_rebuild_benchmarks_ms()

    print(f"\nALL V4 LIVE CHECKS PASSED: {passed}/{total}")
    print("\n=== Measured Native Kova `aq_engine_slice` v4 Benchmarks ===")
    print(f"Binary ({engine_bin.name})              : {file_size:,} bytes ({file_size / 1024.0:.1f} KiB)")
    for line in size_out.splitlines():
        print(f"  {line}")
    print(f"Peak live daemon RSS (after stress+SSE) : {peak_rss_kib:,} KiB ({peak_rss_kib / 1024.0:.2f} MiB)")
    if warm_noop_ms >= 0:
        print(f"Warm no-op build (0 bytes changed)      : {warm_noop_ms:.1f} ms")
        print(f"Real 1-file post-edit rebuild (`handlers_v4`): {real_edit_ms:.1f} ms")
    print(
        f"GET /v1/status during active NDJSON (30x): min={st_min:.3f} ms  p50={st_p50:.3f} ms  p95={st_p95:.3f} ms"
    )
    print(
        f"8-thread v4 stress (480 reqs + 2 SSE)   : {stress_rps:.1f} req/s in {stress_wall_s:.3f}s "
        f"(min={sr_min:.3f} ms  p50={sr_p50:.3f} ms  p95={sr_p95:.3f} ms)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
