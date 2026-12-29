#!/usr/bin/env python3
"""Self-contained live integration test & concurrent stress benchmark for native Kova `aq_engine_slice` v3.

Spawns the proof-certified `aq_engine_slice` daemon in an isolated temporary profile
directory on an OS-assigned ephemeral loopback port (`127.0.0.1:0`).
NEVER connects to or modifies `~/.agentsroom-custom`, `~/.agentsquarters`, or port `43120`.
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
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


PKG_DIR = Path(__file__).resolve().parent
LANG_ROOT = PKG_DIR.parent
DEFAULT_ENGINE_BIN = PKG_DIR / "kova-out" / "proved-release" / "aq_engine_slice"
AQ_CLI_BIN = LANG_ROOT / "aq_cli" / "kova-out" / "release" / "aq_cli"
KPROVE_BIN = Path(
    os.environ.get(
        "KPROVE",
        "/tmp/aq_r1r2_bin/kprove"
        if Path("/tmp/aq_r1r2_bin/kprove").is_file()
        else str(LANG_ROOT / "kprove" / "kova-out" / "release" / "kprove"),
    )
)
KOVA_PROVED_BIN = Path(
    os.environ.get(
        "KOVA_PROVED",
        "/tmp/aq_r1r2_bin/kova_proved"
        if Path("/tmp/aq_r1r2_bin/kova_proved").is_file()
        else str(LANG_ROOT / "kova_fork" / "src_work" / "kova-out" / "release" / "kova_proved"),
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
    include_default_host: bool = True,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], bytes]:
    hdrs: dict[str, str] = {}
    if include_default_host:
        hdrs["Host"] = f"127.0.0.1:{port}"
    if headers:
        hdrs.update(headers)
    if body and not any(k.lower() == "content-length" for k in hdrs):
        hdrs["Content-Length"] = str(len(body))

    lines = [f"{method} {target} HTTP/1.1"]
    for k, v in hdrs.items():
        lines.append(f"{k}: {v}")
    req_bytes = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + body

    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(req_bytes)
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
    """Background streaming SSE reader over a persistent raw loopback TCP connection."""

    def __init__(self, port: int, target: str, headers: dict[str, str] | None = None) -> None:
        self.port = port
        self.target = target
        self.req_headers = headers or {}
        self.sock: socket.socket | None = None
        self.status_code: int = 0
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
            raise TimeoutError(f"SSE subscriber did not receive headers on {self.target}")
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
                    raise EOFError("SSE connection closed before headers")
                buf += chunk
            head_bytes, _, rest = buf.partition(b"\r\n\r\n")
            head_lines = head_bytes.decode("utf-8", errors="replace").split("\r\n")
            self.status_code = int(head_lines[0].split(" ", 2)[1])
            for line in head_lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    self.resp_headers[k.strip().lower()] = v.strip()
            self._ready.set()

            sock.settimeout(0.25)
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
        self._thread.join(timeout=3.0)


def unix_control_rpc(sock_path: Path, req: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5.0)
        s.connect(str(sock_path))
        s.sendall((json.dumps(req) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    line = buf.split(b"\n", 1)[0].decode("utf-8")
    return json.loads(line)


def run_aq_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("AQ_PROFILE_DIR", None)
    return subprocess.run(
        [str(AQ_CLI_BIN), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )


def wait_for_engine_ready(profile_dir: Path, proc: subprocess.Popen[str], timeout_s: float = 5.0) -> dict:
    lock_path = profile_dir / "engine.lock"
    sock_path = profile_dir / "control.sock"
    inst_path = profile_dir / "instance.json"
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"daemon exited early rc={proc.returncode} out={out!r} err={err!r}")
        if lock_path.exists() and sock_path.exists() and inst_path.exists():
            try:
                meta = json.loads(inst_path.read_text(encoding="utf-8"))
                lock_meta = json.loads(lock_path.read_text(encoding="utf-8"))
                if (
                    meta.get("pid") == proc.pid
                    and lock_meta.get("pid") == proc.pid
                    and meta.get("http_addr")
                    and lock_meta.get("port", 0) > 0
                ):
                    return {"instance": meta, "lock": lock_meta}
            except (OSError, json.JSONDecodeError):
                pass
        time.sleep(0.01)
    raise TimeoutError(f"daemon failed to become ready in {profile_dir}")


def start_daemon(
    engine_bin: Path,
    profile_dir: Path,
    profile_name: str = "slice-it",
    extra_args: list[str] | None = None,
) -> subprocess.Popen[str]:
    env = os.environ.copy()
    env.pop("AQ_ENGINE_SLICE_PROFILE_DIR", None)
    cmd = [
        str(engine_bin),
        "--profile-dir",
        str(profile_dir),
        "--profile",
        profile_name,
        "--port",
        "0",
    ]
    if extra_args:
        cmd.extend(extra_args)
    return subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def get_rss_kib(pid: int) -> int:
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True).strip()
    return int(out)


def get_open_socket_count(pid: int) -> int:
    out = subprocess.check_output(
        ["lsof", "-n", "-P", "-a", "-p", str(pid), "-i", "TCP"],
        text=True,
        stderr=subprocess.DEVNULL,
    )
    return sum(1 for ln in out.splitlines()[1:] if ln.strip())


def wait_for_connected_clients(port: int, expected: int, timeout_s: float = 2.0) -> int:
    deadline = time.monotonic() + timeout_s
    last = -1
    while time.monotonic() < deadline:
        sc, _, body = raw_http_request(port, "GET", "/v1/status")
        if sc == 200:
            last = int(json.loads(body.decode("utf-8")).get("connected_clients", -1))
            if last == expected:
                return last
        time.sleep(0.02)
    return last


def extract_session_cookie(set_cookie_hdr: str) -> str:
    first = set_cookie_hdr.split(";", 1)[0].strip()
    assert first.startswith("aq_session="), f"unexpected Set-Cookie: {set_cookie_hdr!r}"
    return first[len("aq_session="):]


def measure_build_times_ms() -> tuple[float, float, float]:
    """Measures cold release build, warm no-op build, and genuine 1-file post-edit rebuild (R1-29)
    inside an isolated temporary copy (never uses touch/mtime-only tricks and never edits workspace).
    """
    with tempfile.TemporaryDirectory(prefix="aq_eng_bld_") as tmp_dir:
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

        out_cold = tmp_root / "out_cold"
        out_warm = tmp_root / "out_warm"
        cert0 = tmp_root / "cert0.kproof"
        cert1 = tmp_root / "cert1.kproof"

        res_cert0 = subprocess.run(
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
        assert res_cert0.returncode == 0, f"kprove cert0 failed: {res_cert0.stdout}\n{res_cert0.stderr}"

        env0 = os.environ.copy()
        env0["KOVA_PROVED_CERT"] = str(cert0)

        # 1. Cold release build (--no-cache)
        t0 = time.perf_counter_ns()
        res_cold = subprocess.run(
            [
                str(KOVA_PROVED_BIN),
                "build",
                "--release",
                "--no-cache",
                f"--out-dir={out_cold}",
                str(pkg_copy),
            ],
            capture_output=True,
            text=True,
            env=env0,
            timeout=120,
        )
        cold_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        assert res_cold.returncode == 0, f"cold build failed: {res_cold.stderr}"

        # Prime warm cache directory cleanly (without --no-cache)
        res_prime = subprocess.run(
            [
                str(KOVA_PROVED_BIN),
                "build",
                "--release",
                f"--out-dir={out_warm}",
                str(pkg_copy),
            ],
            capture_output=True,
            text=True,
            env=env0,
            timeout=120,
        )
        assert res_prime.returncode == 0, f"prime build failed: {res_prime.stderr}"
        out_bin = out_warm / "aq_engine_slice"
        h_prime = hashlib.sha256(out_bin.read_bytes()).hexdigest()

        # 2. Warm no-op build (0 bytes modified)
        t1 = time.perf_counter_ns()
        res_noop = subprocess.run(
            [
                str(KOVA_PROVED_BIN),
                "build",
                "--release",
                f"--out-dir={out_warm}",
                str(pkg_copy),
            ],
            capture_output=True,
            text=True,
            env=env0,
            timeout=120,
        )
        warm_noop_ms = (time.perf_counter_ns() - t1) / 1_000_000.0
        assert res_noop.returncode == 0, f"warm no-op build failed: {res_noop.stderr}"
        h_noop = hashlib.sha256(out_bin.read_bytes()).hexdigest()
        assert h_noop == h_prime, "warm no-op build unexpectedly changed binary"

        # 3. Genuine 1-file semantic + byte edit in src/handlers.kova (re-sealed for kova_proved)
        handlers_file = pkg_copy / "src" / "handlers.kova"
        src_txt = handlers_file.read_text(encoding="utf-8")
        assert '"Route not found"' in src_txt
        handlers_file.write_text(
            src_txt.replace('"Route not found"', '"Route is absent"', 1),
            encoding="utf-8",
        )
        res_cert1 = subprocess.run(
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
        assert res_cert1.returncode == 0, f"kprove cert1 failed: {res_cert1.stdout}\n{res_cert1.stderr}"
        env1 = os.environ.copy()
        env1["KOVA_PROVED_CERT"] = str(cert1)

        t2 = time.perf_counter_ns()
        res_edit = subprocess.run(
            [
                str(KOVA_PROVED_BIN),
                "build",
                "--release",
                f"--out-dir={out_warm}",
                str(pkg_copy),
            ],
            capture_output=True,
            text=True,
            env=env1,
            timeout=120,
        )
        real_edit_ms = (time.perf_counter_ns() - t2) / 1_000_000.0
        assert res_edit.returncode == 0, f"real-edit rebuild failed: {res_edit.stderr}"
        h_edit = hashlib.sha256(out_bin.read_bytes()).hexdigest()
        assert h_edit != h_prime, "real semantic edit must produce a distinct compiled binary"
    return cold_ms, warm_noop_ms, real_edit_ms


def summarize_ms(samples: list[float]) -> tuple[float, float, float]:
    s = sorted(samples)
    med = statistics.median(s)
    p95 = s[max(0, int(len(s) * 0.95) - 1)]
    return s[0], med, p95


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


def wait_pid_dead(pid: int, timeout_s: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not is_pid_alive(pid):
            return True
        time.sleep(0.02)
    return not is_pid_alive(pid)


def count_zombie_children(ppid: int) -> int:
    out = subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,state="], text=True, stderr=subprocess.DEVNULL
    )
    zombies = 0
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            try:
                p_ppid = int(parts[1])
            except ValueError:
                continue
            if p_ppid == ppid and "Z" in parts[2]:
                zombies += 1
    return zombies


def collect_sse_until(
    sub: LiveSseSubscriber,
    predicate,
    timeout_s: float = 5.0,
) -> tuple[list[dict], dict | None]:
    seen: list[dict] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        rem = max(0.05, deadline - time.monotonic())
        try:
            ev = sub.next_event(timeout=min(0.25, rem))
        except queue.Empty:
            continue
        seen.append(ev)
        if predicate(ev):
            return seen, ev
    return seen, None


def main() -> int:
    engine_bin = resolve_engine_bin()
    if not engine_bin.is_file():
        print(f"ERROR: engine binary not found: {engine_bin}", file=sys.stderr)
        return 1
    if not AQ_CLI_BIN.is_file():
        print(f"ERROR: aq_cli binary not found: {AQ_CLI_BIN}", file=sys.stderr)
        return 1
    if not KOVA_PROVED_BIN.is_file():
        print(f"ERROR: kova_proved binary not found: {KOVA_PROVED_BIN}", file=sys.stderr)
        return 1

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

    print(f"Engine binary : {engine_bin}")
    print(f"aq_cli binary : {AQ_CLI_BIN}")
    print(f"kova_proved   : {KOVA_PROVED_BIN}")

    # Short /tmp path keeps AF_UNIX sun_path comfortably under macOS 104-byte limit.
    with tempfile.TemporaryDirectory(prefix="aq_eng_", dir="/tmp") as tmp_dir:
        pdir = Path(tmp_dir)
        lock_path = pdir / "engine.lock"
        sock_path = pdir / "control.sock"
        inst_path = pdir / "instance.json"
        db_path = pdir / "state.db"

        # 0. Sanity: refusing to start without --profile-dir
        no_dir = subprocess.run([str(engine_bin)], capture_output=True, text=True, timeout=5)
        check(
            "0. Refuses startup without explicit --profile-dir (never defaults to live profile)",
            no_dir.returncode == 2 and "--profile-dir" in no_dir.stderr,
            f"rc={no_dir.returncode} err={no_dir.stderr!r}",
        )

        # Start Daemon #1
        proc1 = start_daemon(engine_bin, pdir, profile_name="slice-it")
        rss_samples_kib: list[int] = []
        persisted_session_cookie = ""
        persisted_session_csrf = ""
        persisted_proj_id = ""
        persisted_agent_id = ""
        try:
            ready1 = wait_for_engine_ready(pdir, proc1)
            port1 = int(ready1["lock"]["port"])
            inst1 = ready1["instance"]
            rss_samples_kib.append(get_rss_kib(proc1.pid))

            # --- Section 1: Lockfile, Socket, Permissions, Singleton Guard ---
            lock_mode = stat.S_IMODE(os.lstat(lock_path).st_mode)
            sock_mode = stat.S_IMODE(os.lstat(sock_path).st_mode)
            inst_mode = stat.S_IMODE(os.lstat(inst_path).st_mode)
            check(
                "1a. engine.lock is 0600 with valid {pid, port, version} JSON",
                lock_mode == 0o600
                and ready1["lock"]["pid"] == proc1.pid
                and port1 > 0
                and port1 != 43120
                and ready1["lock"]["version"] == "0.1.0",
                f"mode={oct(lock_mode)} lock={ready1['lock']}",
            )
            check(
                "1b. control.sock and instance.json have strict 0600 permissions",
                sock_mode == 0o600 and inst_mode == 0o600,
                f"sock={oct(sock_mode)} inst={oct(inst_mode)}",
            )

            proc_dup = start_daemon(engine_bin, pdir, profile_name="slice-it")
            _, dup_err = proc_dup.communicate(timeout=5)
            check(
                "1c. Second daemon start cleanly fails closed on active flock",
                proc_dup.returncode != 0
                and "already held" in dup_err
                and sock_path.exists()
                and lock_path.exists()
                and proc1.poll() is None,
                f"rc={proc_dup.returncode} err={dup_err!r}",
            )

            # --- Section 2: Native Kova-to-Kova RPC via aq_cli ---
            r_st = run_aq_cli(["status", "--profile-dir", str(pdir)])
            expected_st = (
                f"running profile=slice-it instance_id={inst1['instance_id']} "
                f"pid={proc1.pid} phase=Running clients=0 http=127.0.0.1:{port1}"
            )
            check(
                "2a. Native Kova aq_cli status <-> aq_engine_slice control.sock (human)",
                r_st.returncode == 0 and r_st.stdout.strip() == expected_st,
                f"rc={r_st.returncode} out={r_st.stdout!r} err={r_st.stderr!r}",
            )
            r_stj = run_aq_cli(["status", "--profile-dir", str(pdir), "--json"])
            j_st = json.loads(r_stj.stdout)
            check(
                "2b. Native Kova aq_cli status --json matches daemon state",
                r_stj.returncode == 0
                and j_st["state"] == "running"
                and j_st["status"]["instance_id"] == inst1["instance_id"]
                and j_st["metadata"]["pid"] == proc1.pid,
                f"rc={r_stj.returncode} json={j_st}",
            )
            r_rem = run_aq_cli(["remote", "status", "--profile-dir", str(pdir)])
            check(
                "2c. Native Kova aq_cli remote status <-> aq_engine_slice",
                r_rem.returncode == 0
                and r_rem.stdout.strip() == "phase=disabled enabled=false origin=- master_epoch=1",
                f"rc={r_rem.returncode} out={r_rem.stdout!r} err={r_rem.stderr!r}",
            )
            r_pair = run_aq_cli(["pair", "--profile-dir", str(pdir), "--ttl-secs", "45"])
            bootstrap_code_1 = r_pair.stdout.strip()
            check(
                "2d. Native Kova aq_cli pair --ttl-secs 45 mints persisted SHA-256 bootstrap code",
                r_pair.returncode == 0 and bootstrap_code_1.startswith("aqb_"),
                f"rc={r_pair.returncode} out={r_pair.stdout!r} err={r_pair.stderr!r}",
            )

            # --- Section 3: v2 Bootstrap Exchange, Cookie Sessions, CSRF & Logout ---
            expected_bsha = hashlib.sha256(bootstrap_code_1.encode("utf-8")).hexdigest()
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                b_rows = conn.execute(
                    "SELECT token_sha256, consumed FROM bootstrap_tokens"
                ).fetchall()
                raw_db_b1 = db_path.read_bytes()
            finally:
                conn.close()
            check(
                "3a. SQLite bootstrap_tokens stores ONLY SHA-256 hash (0 plaintext code in DB)",
                len(b_rows) == 1
                and b_rows[0] == (expected_bsha, 0)
                and bootstrap_code_1.encode("utf-8") not in raw_db_b1,
                f"b_rows={b_rows}",
            )

            ex_payload = json.dumps({"code": bootstrap_code_1}).encode("utf-8")
            sc_ex_evil, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/auth/exchange",
                headers={"Origin": "https://evil.com"},
                body=ex_payload,
            )
            check(
                "3b. POST /v1/auth/exchange rejects foreign Origin with 403 (code stays unconsumed)",
                sc_ex_evil == 403,
                f"sc={sc_ex_evil}",
            )

            sc_ex_ok, h_ex_ok, b_ex_ok = raw_http_request(
                port1,
                "POST",
                "/v1/auth/exchange",
                headers={"Origin": "null"},
                body=ex_payload,
            )
            j_ex_ok = json.loads(b_ex_ok.decode("utf-8"))
            sc_hdr = h_ex_ok.get("set-cookie", "")
            session_cookie_1 = extract_session_cookie(sc_hdr) if sc_hdr else ""
            csrf_1 = j_ex_ok.get("csrf_token", "")
            check(
                "3c. POST /v1/auth/exchange allows Origin: null -> 200 + HttpOnly/SameSite=Strict cookie + CSRF",
                sc_ex_ok == 200
                and "access-control-allow-origin" not in h_ex_ok
                and "HttpOnly" in sc_hdr
                and "SameSite=Strict" in sc_hdr
                and "Path=/" in sc_hdr
                and session_cookie_1.startswith("aqses_")
                and csrf_1.startswith("aqcsrf_")
                and j_ex_ok.get("ok") is True,
                f"sc={sc_ex_ok} hdrs={h_ex_ok} body={j_ex_ok}",
            )

            # Verify zero plaintext cookie OR CSRF token in SQLite web_sessions
            expected_ses_sha = hashlib.sha256(session_cookie_1.encode("utf-8")).hexdigest()
            expected_csrf_sha = hashlib.sha256(csrf_1.encode("utf-8")).hexdigest()
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                s_rows = conn.execute(
                    "SELECT token_sha256, csrf_sha256, revoked FROM web_sessions"
                ).fetchall()
                raw_db_s1 = db_path.read_bytes()
            finally:
                conn.close()
            check(
                "3d. SQLite web_sessions stores ONLY SHA-256 digests (0 plaintext session/CSRF in DB)",
                len(s_rows) == 1
                and s_rows[0] == (expected_ses_sha, expected_csrf_sha, 0)
                and session_cookie_1.encode("utf-8") not in raw_db_s1
                and csrf_1.encode("utf-8") not in raw_db_s1,
                f"s_rows={s_rows}",
            )

            # Replay of consumed bootstrap token MUST fail closed with 403!
            sc_ex_rep, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/auth/exchange",
                headers={"Origin": "null"},
                body=ex_payload,
            )
            check(
                "3e. Replay of consumed bootstrap token fails closed with 403",
                sc_ex_rep == 403,
                f"sc={sc_ex_rep}",
            )

            # GET /v1/auth/me: missing cookie -> 403, invalid cookie -> 403, valid cookie -> 200
            sc_me_none, _, _ = raw_http_request(port1, "GET", "/v1/auth/me")
            sc_me_bad, _, _ = raw_http_request(
                port1, "GET", "/v1/auth/me", headers={"Cookie": "aq_session=aqses_forged_token"}
            )
            sc_me_ok, _, b_me_ok = raw_http_request(
                port1, "GET", "/v1/auth/me", headers={"Cookie": f"aq_session={session_cookie_1}"}
            )
            j_me_ok = json.loads(b_me_ok.decode("utf-8"))
            check(
                "3f. GET /v1/auth/me -> 403 without/invalid cookie, 200 with valid cookie (zero secrets)",
                sc_me_none == 403
                and sc_me_bad == 403
                and sc_me_ok == 200
                and j_me_ok.get("authenticated") is True
                and j_me_ok.get("session_id") == j_ex_ok["session_id"]
                and session_cookie_1.encode("utf-8") not in b_me_ok
                and csrf_1.encode("utf-8") not in b_me_ok,
                f"none={sc_me_none} bad={sc_me_bad} ok={sc_me_ok} body={j_me_ok}",
            )

            # Browser-style mutating request requires valid cookie + matching X-AQ-CSRF
            browser_proj_body = b'{"name":"Browser Auth Project","workspace_rel_path":"crates/core"}'
            sc_br_nocsrf, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers={
                    "Origin": f"http://127.0.0.1:{port1}",
                    "Cookie": f"aq_session={session_cookie_1}",
                },
                body=browser_proj_body,
            )
            sc_br_badcsrf, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers={
                    "Origin": f"http://127.0.0.1:{port1}",
                    "Cookie": f"aq_session={session_cookie_1}",
                    "X-AQ-CSRF": "aqcsrf_wrong",
                },
                body=browser_proj_body,
            )
            sc_br_ok, _, b_br_ok = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers={
                    "Origin": f"http://127.0.0.1:{port1}",
                    "Cookie": f"aq_session={session_cookie_1}",
                    "X-AQ-CSRF": csrf_1,
                },
                body=browser_proj_body,
            )
            j_br_ok = json.loads(b_br_ok.decode("utf-8"))
            persisted_proj_id = j_br_ok["project"]["id"]
            check(
                "3g. Mutating browser POST /v1/projects enforces session cookie + X-AQ-CSRF (403 -> 200)",
                sc_br_nocsrf == 403
                and sc_br_badcsrf == 403
                and sc_br_ok == 200
                and j_br_ok["project"]["name"] == "Browser Auth Project"
                and j_br_ok["seq"] == 1,
                f"nocsrf={sc_br_nocsrf} badcsrf={sc_br_badcsrf} ok={sc_br_ok} body={j_br_ok}",
            )

            # POST /v1/auth/logout -> revokes session -> GET /v1/auth/me returns 403
            sc_lo, h_lo, _ = raw_http_request(
                port1,
                "POST",
                "/v1/auth/logout",
                headers={
                    "Cookie": f"aq_session={session_cookie_1}",
                    "X-AQ-CSRF": csrf_1,
                },
            )
            sc_me_post_lo, _, _ = raw_http_request(
                port1, "GET", "/v1/auth/me", headers={"Cookie": f"aq_session={session_cookie_1}"}
            )
            sc_proj_post_lo, _, _ = raw_http_request(
                port1, "GET", "/v1/projects", headers={"Cookie": f"aq_session={session_cookie_1}"}
            )
            check(
                "3h. POST /v1/auth/logout revokes session -> subsequent /v1/auth/me & /v1/projects return 403",
                sc_lo == 200
                and "Max-Age=0" in h_lo.get("set-cookie", "")
                and sc_me_post_lo == 403
                and sc_proj_post_lo == 403,
                f"lo={sc_lo} hdr={h_lo} me={sc_me_post_lo} proj={sc_proj_post_lo}",
            )

            # Mint a second session that stays active across daemon restart!
            r_pair2 = run_aq_cli(["pair", "--profile-dir", str(pdir), "--ttl-secs", "60"])
            bcode_2 = r_pair2.stdout.strip()
            sc_ex2, h_ex2, b_ex2 = raw_http_request(
                port1,
                "POST",
                "/v1/auth/exchange",
                headers={"Origin": f"http://127.0.0.1:{port1}"},
                body=json.dumps({"code": bcode_2}).encode("utf-8"),
            )
            assert sc_ex2 == 200
            persisted_session_cookie = extract_session_cookie(h_ex2["set-cookie"])
            persisted_session_csrf = json.loads(b_ex2.decode("utf-8"))["csrf_token"]

            # --- Section 4: Loopback HTTP Security Middleware + Projects, Agents & Tasks CRUD ---
            sc, hdrs, body = raw_http_request(port1, "GET", "/v1/status")
            j_v1 = json.loads(body.decode("utf-8"))
            check(
                "4a. GET /v1/status -> 200, WAL mode, foreign_keys=true, zero secrets, zero ACAO",
                sc == 200
                and "access-control-allow-origin" not in hdrs
                and j_v1["ok"] is True
                and j_v1["journal_mode"].lower() == "wal"
                and j_v1["foreign_keys"] is True
                and "token" not in j_v1
                and "secret" not in j_v1,
                f"sc={sc} hdrs={hdrs} body={j_v1}",
            )

            sc_evil, hdrs_evil, _ = raw_http_request(
                port1, "GET", "/v1/status", headers={"Host": "evil.com"}, include_default_host=False
            )
            check(
                "4b. DNS-rebinding Host: evil.com -> 403 Forbidden (0 ACAO)",
                sc_evil == 403 and "access-control-allow-origin" not in hdrs_evil,
                f"sc={sc_evil} hdrs={hdrs_evil}",
            )

            sc_xorig, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers={
                    "Origin": "https://evil.com",
                    "X-Requested-With": "AgentsQuarters",
                },
                body=b'{"title":"x"}',
            )
            check("4c. Cross-origin POST /v1/tasks -> 403 Forbidden", sc_xorig == 403, f"sc={sc_xorig}")

            sc_nocsrf, _, _ = raw_http_request(
                port1, "POST", "/v1/tasks", body=b'{"title":"no csrf"}'
            )
            check(
                "4d. Mutating POST /v1/tasks without CSRF header -> 403 Forbidden",
                sc_nocsrf == 403,
                f"sc={sc_nocsrf}",
            )

            # Projects path_guard checks: .., .git, absolute, NUL -> all 400
            xrw_hdr = {"X-Requested-With": "AgentsQuarters"}
            sc_p_trav, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers=xrw_hdr,
                body=b'{"name":"BadTrav","workspace_rel_path":"../etc/passwd"}',
            )
            sc_p_git, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers=xrw_hdr,
                body=b'{"name":"BadGit","workspace_rel_path":"repo/.git/config"}',
            )
            sc_p_abs, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers=xrw_hdr,
                body=b'{"name":"BadAbs","workspace_rel_path":"/etc/passwd"}',
            )
            sc_p_nul, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/projects",
                headers=xrw_hdr,
                body=b'{"name":"BadNul","workspace_rel_path":"src\\u0000evil"}',
            )
            check(
                "4e. POST /v1/projects rejects .., .git, absolute paths, and NUL via path_guard -> 400",
                sc_p_trav == 400 and sc_p_git == 400 and sc_p_abs == 400 and sc_p_nul == 400,
                f"trav={sc_p_trav} git={sc_p_git} abs={sc_p_abs} nul={sc_p_nul}",
            )

            # Agents FK check: unknown project_id -> 400; valid project_id -> 200
            sc_ag_fk, _, b_ag_fk = raw_http_request(
                port1,
                "POST",
                "/v1/agents",
                headers=xrw_hdr,
                body=b'{"project_id":"proj-nonexistent","name":"Orphan","kind":"claude"}',
            )
            sc_ag_ok, _, b_ag_ok = raw_http_request(
                port1,
                "POST",
                "/v1/agents",
                headers=xrw_hdr,
                body=json.dumps(
                    {
                        "project_id": persisted_proj_id,
                        "name": "Lead Coder",
                        "kind": "claude",
                        "state": "idle",
                    }
                ).encode("utf-8"),
            )
            j_ag_ok = json.loads(b_ag_ok.decode("utf-8"))
            persisted_agent_id = j_ag_ok["agent"]["id"]
            sc_ag_list, _, b_ag_list = raw_http_request(
                port1, "GET", f"/v1/agents?project_id={persisted_proj_id}"
            )
            j_ag_list = json.loads(b_ag_list.decode("utf-8"))
            check(
                "4f. POST /v1/agents enforces SQLite FK (unknown project_id -> 400) & persists valid agent",
                sc_ag_fk == 400
                and "foreign_key_violation" in b_ag_fk.decode("utf-8")
                and sc_ag_ok == 200
                and j_ag_ok["agent"]["project_id"] == persisted_proj_id
                and sc_ag_list == 200
                and len(j_ag_list["agents"]) == 1
                and j_ag_list["agents"][0]["id"] == persisted_agent_id,
                f"fk={sc_ag_fk} ok={sc_ag_ok} list={j_ag_list}",
            )

            sc_trav, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers=xrw_hdr,
                body=b'{"title":"Escape","workspace_rel":"../etc/passwd"}',
            )
            sc_split, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers=xrw_hdr,
                body=b'{"title":"Split","workspace_rel":"src","stay_count":2,"leave_count":0}',
            )
            sc_tpost, _, b_tpost = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers=xrw_hdr,
                body=b'{"title":"HTTP v1 persisted task","workspace_rel":"crates/engine"}',
            )
            j_tpost = json.loads(b_tpost.decode("utf-8"))
            check(
                "4g. POST /v1/tasks rejects path traversal & DAG split (400) and persists valid task (200)",
                sc_trav == 400
                and sc_split == 400
                and sc_tpost == 200
                and j_tpost["ok"] is True
                and j_tpost["task"]["title"] == "HTTP v1 persisted task",
                f"trav={sc_trav} split={sc_split} ok={sc_tpost}",
            )

            # --- Section 5: Embedded MCP POST /mcp/control ---
            mint_resp = unix_control_rpc(
                sock_path,
                {
                    "op": "mint_execution_token",
                    "execution_id": "exec-live-42",
                    "agent_id": "agent-verified-7",
                    "project_id": persisted_proj_id,
                    "ttl_secs": 300,
                },
            )
            check(
                "5a. Mint execution-scoped MCP token over 0600 control.sock",
                mint_resp.get("ok") is True and mint_resp["data"]["token"].startswith("aqmcp_"),
                f"mint={mint_resp}",
            )
            mcp_token = mint_resp["data"]["token"]
            expected_sha = hashlib.sha256(mcp_token.encode("utf-8")).hexdigest()

            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                rows = conn.execute(
                    "SELECT token_sha256, execution_id, agent_id FROM execution_tokens"
                ).fetchall()
                raw_db_bytes = db_path.read_bytes()
            finally:
                conn.close()
            check(
                "5b. SQLite execution_tokens stores ONLY SHA-256 digest (0 plaintext in DB)",
                len(rows) == 1
                and rows[0] == (expected_sha, "exec-live-42", "agent-verified-7")
                and mcp_token.encode("utf-8") not in raw_db_bytes,
                f"rows={rows}",
            )

            sc_m0, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            sc_m1, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers={"Authorization": "Bearer aqmcp_wrong_token_value"},
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            sc_m2, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers={"Authorization": f"Bearer {mcp_token}", "Origin": "https://evil.com"},
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            sc_m2b, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers={
                    "Authorization": f"Bearer {mcp_token}",
                    "Origin": f"http://127.0.0.1:{port1}",
                },
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            check(
                "5c. MCP rejects missing/wrong token and ANY Origin (incl. same-origin) with 403 (never 401)",
                sc_m0 == 403 and sc_m1 == 403 and sc_m2 == 403 and sc_m2b == 403,
                f"m0={sc_m0} m1={sc_m1} m2={sc_m2} m2b={sc_m2b}",
            )

            auth_hdr = {"Authorization": f"Bearer {mcp_token}"}
            sc_init, h_init, b_init = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers=auth_hdr,
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            j_init = json.loads(b_init.decode("utf-8"))
            sc_tl, _, b_tl = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers=auth_hdr,
                body=b'{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}',
            )
            tool_names = [t["name"] for t in json.loads(b_tl.decode("utf-8"))["result"]["tools"]]
            check(
                "5d. MCP initialize & tools/list -> 200 + Mcp-Session-Id",
                sc_init == 200
                and h_init.get("mcp-session-id") == "exec-live-42"
                and j_init["result"]["protocolVersion"] == "2025-03-26"
                and sc_tl == 200
                and tool_names == ["aq_status", "aq_task_create", "aq_task_list", "aq_turn_report"],
                f"init={sc_init} tl={sc_tl} tools={tool_names}",
            )

            create_payload = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "aq_task_create",
                        "arguments": {
                            "title": "MCP persisted task",
                            "workspace_rel": "libs/http_wire",
                            "agent_id": "SPOOFED_ROOT",
                            "execution_id": "SPOOFED_EXEC",
                        },
                    },
                }
            ).encode("utf-8")
            sc_tc, _, b_tc = raw_http_request(
                port1, "POST", "/mcp/control", headers=auth_hdr, body=create_payload
            )
            j_tc = json.loads(b_tc.decode("utf-8"))
            tc_inner = json.loads(j_tc["result"]["content"][0]["text"])
            check(
                "5e. MCP aq_task_create -> 200 & caller identity strictly from token (anti-spoof)",
                sc_tc == 200
                and j_tc["result"]["isError"] is False
                and tc_inner["task"]["title"] == "MCP persisted task"
                and tc_inner["task"]["created_by_exec_id"] == "exec-live-42"
                and tc_inner["task"]["created_by_agent_id"] == "agent-verified-7",
                f"sc={sc_tc} inner={tc_inner}",
            )

            list_payload = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "aq_task_list", "arguments": {}},
                }
            ).encode("utf-8")
            sc_tlist, _, b_tlist = raw_http_request(
                port1, "POST", "/mcp/control", headers=auth_hdr, body=list_payload
            )
            tlist_inner = json.loads(
                json.loads(b_tlist.decode("utf-8"))["result"]["content"][0]["text"]
            )
            titles1 = [t["title"] for t in tlist_inner["tasks"]]
            check(
                "5f. MCP aq_task_list returns persisted tasks from SQLite WAL",
                sc_tlist == 200 and titles1 == ["HTTP v1 persisted task", "MCP persisted task"],
                f"titles={titles1}",
            )

            # --- Section 6: Snapshot SSE + Live Multi-Client SSE Event Push + Cursor Replay ---
            sc_sse, h_sse, b_sse = raw_http_request(port1, "GET", "/v1/events?count=2")
            sse_text = b_sse.decode("utf-8")
            data_lines = [ln for ln in sse_text.splitlines() if ln.startswith("data: ")]
            sse_snap = json.loads(data_lines[0][len("data: "):]) if data_lines else {}
            check(
                "6a. GET /v1/events?count=2 snapshot mode (backward compat, 0 ACAO, 0 secrets)",
                sc_sse == 200
                and h_sse.get("content-type") == "text/event-stream"
                and h_sse.get("cache-control") == "no-cache"
                and "access-control-allow-origin" not in h_sse
                and "event: status\n" in sse_text
                and len(data_lines) == 2
                and sse_snap.get("queued_tasks") == 2
                and mcp_token not in sse_text,
                f"sc={sc_sse} hdrs={h_sse}",
            )

            # Open 2 concurrent persistent SSE subscribers on GET /v1/events?live=1
            base_tcp_fds = get_open_socket_count(proc1.pid)
            sub1 = LiveSseSubscriber(port1, "/v1/events?live=1")
            sub2 = LiveSseSubscriber(port1, "/v1/events?live=1")
            sub1.start()
            sub2.start()
            try:
                init_ev1 = sub1.next_event(timeout=3.0)
                init_ev2 = sub2.next_event(timeout=3.0)
                live_cnt = wait_for_connected_clients(port1, 2, timeout_s=2.0)
                check(
                    "6b. 2 concurrent live SSE subscribers connect (keep-alive, 0 ACAO, initial status, clients=2)",
                    sub1.status_code == 200
                    and sub2.status_code == 200
                    and sub1.resp_headers.get("content-type") == "text/event-stream"
                    and sub1.resp_headers.get("connection") == "keep-alive"
                    and "access-control-allow-origin" not in sub1.resp_headers
                    and init_ev1["event"] == "status"
                    and init_ev2["event"] == "status"
                    and live_cnt == 2,
                    f"st1={sub1.status_code} st2={sub2.status_code} cnt={live_cnt}",
                )

                # Mutate via POST /v1/projects, POST /v1/agents, POST /v1/tasks, AND MCP aq_task_create
                sc_lp, _, b_lp = raw_http_request(
                    port1,
                    "POST",
                    "/v1/projects",
                    headers=xrw_hdr,
                    body=b'{"name":"Live SSE Proj","workspace_rel_path":"web"}',
                )
                lp_j = json.loads(b_lp.decode("utf-8"))
                sc_la, _, b_la = raw_http_request(
                    port1,
                    "POST",
                    "/v1/agents",
                    headers=xrw_hdr,
                    body=json.dumps(
                        {
                            "project_id": lp_j["project"]["id"],
                            "name": "SSE Agent",
                            "kind": "codex",
                        }
                    ).encode("utf-8"),
                )
                la_j = json.loads(b_la.decode("utf-8"))
                sc_lt, _, b_lt = raw_http_request(
                    port1,
                    "POST",
                    "/v1/tasks",
                    headers=xrw_hdr,
                    body=b'{"title":"Live SSE HTTP Task","workspace_rel":"src"}',
                )
                lt_j = json.loads(b_lt.decode("utf-8"))
                mcp_live_task = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 77,
                        "method": "tools/call",
                        "params": {
                            "name": "aq_task_create",
                            "arguments": {"title": "Live SSE MCP Task", "workspace_rel": "."},
                        },
                    }
                ).encode("utf-8")
                sc_lm, _, b_lm = raw_http_request(
                    port1, "POST", "/mcp/control", headers=auth_hdr, body=mcp_live_task
                )
                lm_inner = json.loads(
                    json.loads(b_lm.decode("utf-8"))["result"]["content"][0]["text"]
                )
                expected_seqs = [lp_j["seq"], la_j["seq"], lt_j["seq"], lm_inner["seq"]]
                expected_types = [
                    "project_created",
                    "agent_created",
                    "task_created",
                    "task_created",
                ]

                evs1 = [sub1.next_event(timeout=3.0) for _ in range(4)]
                evs2 = [sub2.next_event(timeout=3.0) for _ in range(4)]
                check(
                    "6c. BOTH SSE subscribers receive all 4 live mutations (HTTP+MCP) in exact id: <seq> order (0 drops)",
                    sc_lp == 200
                    and sc_la == 200
                    and sc_lt == 200
                    and sc_lm == 200
                    and [e["id"] for e in evs1] == expected_seqs
                    and [e["id"] for e in evs2] == expected_seqs
                    and [e["event"] for e in evs1] == expected_types
                    and [e["event"] for e in evs2] == expected_types
                    and [e["data"] for e in evs1] == [e["data"] for e in evs2]
                    and expected_seqs == sorted(expected_seqs)
                    and len(set(expected_seqs)) == 4,
                    f"exp={expected_seqs} evs1={evs1} evs2={evs2}",
                )

                # Test ?after_seq=<N> cursor replay (both one-shot and live modes)
                cursor_seq = expected_seqs[0]
                sc_rep, _, b_rep = raw_http_request(
                    port1, "GET", f"/v1/events?once=1&after_seq={cursor_seq}"
                )
                rep_events = parse_sse_blocks(b_rep.decode("utf-8"))
                rep_domain = [e for e in rep_events if e["event"] != "status"]
                check(
                    "6d. GET /v1/events?after_seq=<N> replays exact missed journal_events + status snapshot",
                    sc_rep == 200
                    and [e["id"] for e in rep_domain] == expected_seqs[1:]
                    and [e["event"] for e in rep_domain] == expected_types[1:]
                    and rep_events[-1]["event"] == "status",
                    f"sc={sc_rep} rep={rep_events}",
                )
            finally:
                sub1.close()
                sub2.close()

            # Verify clean disconnect detection with 0 leaked SSE clients / TCP sockets
            after_close_cnt = wait_for_connected_clients(port1, 0, timeout_s=2.0)
            after_close_fds = get_open_socket_count(proc1.pid)
            check(
                "6e. Clean disconnect detection reaps BOTH closed SSE clients (connected_clients=0, 0 leaked TCP FDs)",
                after_close_cnt == 0 and after_close_fds == base_tcp_fds,
                f"connected_clients={after_close_cnt} tcp_fds={after_close_fds} base={base_tcp_fds}",
            )

            # Verify abrupt disconnect of one subscriber does not disrupt another subscriber
            sub_drop = LiveSseSubscriber(port1, "/v1/events?live=1")
            sub_keep = LiveSseSubscriber(port1, "/v1/events?live=1")
            sub_drop.start()
            sub_keep.start()
            try:
                _ = sub_drop.next_event(timeout=3.0)
                _ = sub_keep.next_event(timeout=3.0)
                sub_drop.close()
                sc_after_drop, _, b_ad = raw_http_request(
                    port1,
                    "POST",
                    "/v1/tasks",
                    headers=xrw_hdr,
                    body=b'{"title":"Post-disconnect SSE delivery","workspace_rel":"."}',
                )
                ad_seq = json.loads(b_ad.decode("utf-8"))["seq"]
                kept_ev = sub_keep.next_event(timeout=3.0)
                rem_cnt = wait_for_connected_clients(port1, 1, timeout_s=2.0)
                check(
                    "6f. Abrupt SSE peer disconnect handled cleanly (SIGPIPE ignored, remaining subscriber intact)",
                    sc_after_drop == 200
                    and kept_ev["id"] == ad_seq
                    and kept_ev["event"] == "task_created"
                    and rem_cnt == 1,
                    f"ev={kept_ev} rem_cnt={rem_cnt}",
                )
            finally:
                sub_keep.close()
            assert wait_for_connected_clients(port1, 0, timeout_s=2.0) == 0

            # --- Section 7: Single-Client Latency Benchmarks (v1-comparable) ---
            for _ in range(5):
                raw_http_request(port1, "GET", "/v1/status")
                raw_http_request(port1, "POST", "/mcp/control", headers=auth_hdr, body=list_payload)
            for _ in range(3):
                run_aq_cli(["status", "--profile-dir", str(pdir)])

            http_status_ms: list[float] = []
            for _ in range(100):
                t0 = time.perf_counter_ns()
                s_c, _, _ = raw_http_request(port1, "GET", "/v1/status")
                dt = (time.perf_counter_ns() - t0) / 1_000_000.0
                assert s_c == 200
                http_status_ms.append(dt)

            mcp_status_body = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {"name": "aq_status", "arguments": {}},
                }
            ).encode("utf-8")
            mcp_ctrl_ms: list[float] = []
            for _ in range(100):
                t0 = time.perf_counter_ns()
                s_c, _, _ = raw_http_request(
                    port1, "POST", "/mcp/control", headers=auth_hdr, body=mcp_status_body
                )
                dt = (time.perf_counter_ns() - t0) / 1_000_000.0
                assert s_c == 200
                mcp_ctrl_ms.append(dt)

            cli_rpc_ms: list[float] = []
            for _ in range(50):
                t0 = time.perf_counter_ns()
                r = run_aq_cli(["status", "--profile-dir", str(pdir)])
                dt = (time.perf_counter_ns() - t0) / 1_000_000.0
                assert r.returncode == 0
                cli_rpc_ms.append(dt)

            # --- Section 8: 8-Thread Concurrent Stress & Latency Benchmark + Live SSE ---
            stress_sse = LiveSseSubscriber(port1, "/v1/events?live=1")
            stress_sse.start()
            _ = stress_sse.next_event(timeout=3.0)  # initial status event

            stress_latencies: dict[str, list[float]] = {
                "status": [],
                "projects": [],
                "mcp": [],
                "cli": [],
            }
            stress_errors: list[str] = []
            stress_lock = threading.Lock()
            expected_stress_mutations = 80  # 2 * 25 projects + 2 * 15 mcp tasks

            def stress_worker(wid: int) -> int:
                local_count = 0
                if wid in (0, 1, 2):
                    for _ in range(100):
                        t0 = time.perf_counter_ns()
                        sc_w, _, _ = raw_http_request(port1, "GET", "/v1/status", timeout=10.0)
                        dt = (time.perf_counter_ns() - t0) / 1_000_000.0
                        if sc_w != 200:
                            with stress_lock:
                                stress_errors.append(f"w{wid} status={sc_w}")
                        else:
                            with stress_lock:
                                stress_latencies["status"].append(dt)
                        local_count += 1
                elif wid in (3, 4):
                    for k in range(25):
                        pb = json.dumps(
                            {"name": f"StressP-{wid}-{k}", "workspace_rel_path": "src"}
                        ).encode("utf-8")
                        t0 = time.perf_counter_ns()
                        sc_p, _, _ = raw_http_request(
                            port1, "POST", "/v1/projects", headers=xrw_hdr, body=pb, timeout=10.0
                        )
                        dt_p = (time.perf_counter_ns() - t0) / 1_000_000.0
                        if sc_p != 200:
                            with stress_lock:
                                stress_errors.append(f"w{wid} post_proj={sc_p}")
                        else:
                            with stress_lock:
                                stress_latencies["projects"].append(dt_p)
                        local_count += 1

                        for _ in range(2):
                            t1 = time.perf_counter_ns()
                            sc_g, _, _ = raw_http_request(
                                port1, "GET", "/v1/projects", timeout=10.0
                            )
                            dt_g = (time.perf_counter_ns() - t1) / 1_000_000.0
                            if sc_g != 200:
                                with stress_lock:
                                    stress_errors.append(f"w{wid} get_proj={sc_g}")
                            else:
                                with stress_lock:
                                    stress_latencies["projects"].append(dt_g)
                            local_count += 1
                elif wid in (5, 6):
                    for k in range(15):
                        mb = json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1000 + wid * 100 + k,
                                "method": "tools/call",
                                "params": {
                                    "name": "aq_task_create",
                                    "arguments": {
                                        "title": f"StressMcp-{wid}-{k}",
                                        "workspace_rel": ".",
                                    },
                                },
                            }
                        ).encode("utf-8")
                        t0 = time.perf_counter_ns()
                        sc_mc, _, _ = raw_http_request(
                            port1, "POST", "/mcp/control", headers=auth_hdr, body=mb, timeout=10.0
                        )
                        dt_mc = (time.perf_counter_ns() - t0) / 1_000_000.0
                        if sc_mc != 200:
                            with stress_lock:
                                stress_errors.append(f"w{wid} mcp_create={sc_mc}")
                        else:
                            with stress_lock:
                                stress_latencies["mcp"].append(dt_mc)
                        local_count += 1

                        for _ in range(4):
                            t1 = time.perf_counter_ns()
                            sc_ms, _, _ = raw_http_request(
                                port1,
                                "POST",
                                "/mcp/control",
                                headers=auth_hdr,
                                body=mcp_status_body,
                                timeout=10.0,
                            )
                            dt_ms = (time.perf_counter_ns() - t1) / 1_000_000.0
                            if sc_ms != 200:
                                with stress_lock:
                                    stress_errors.append(f"w{wid} mcp_status={sc_ms}")
                            else:
                                with stress_lock:
                                    stress_latencies["mcp"].append(dt_ms)
                            local_count += 1
                else:
                    for _ in range(30):
                        t0 = time.perf_counter_ns()
                        r = run_aq_cli(["status", "--profile-dir", str(pdir)])
                        dt = (time.perf_counter_ns() - t0) / 1_000_000.0
                        if r.returncode != 0:
                            with stress_lock:
                                stress_errors.append(f"w{wid} cli rc={r.returncode}")
                        else:
                            with stress_lock:
                                stress_latencies["cli"].append(dt)
                        local_count += 1
                return local_count

            stress_t0 = time.perf_counter_ns()
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                futs = [ex.submit(stress_worker, w) for w in range(8)]
                stress_total_reqs = sum(f.result() for f in futs)
            stress_wall_s = (time.perf_counter_ns() - stress_t0) / 1_000_000_000.0

            stress_sse_events: list[dict] = []
            try:
                for _ in range(expected_stress_mutations):
                    stress_sse_events.append(stress_sse.next_event(timeout=5.0))
            finally:
                stress_sse.close()

            stress_seqs = [e["id"] for e in stress_sse_events]
            strictly_inc = all(
                stress_seqs[i] < stress_seqs[i + 1] for i in range(len(stress_seqs) - 1)
            )
            stress_closed_cnt = wait_for_connected_clients(port1, 0, timeout_s=2.0)
            stress_end_fds = get_open_socket_count(proc1.pid)
            check(
                "7. 8-thread concurrent stress (630 reqs across HTTP/MCP/aq_cli) + 80/80 live SSE events in order (0 drops, 0 FD leaks)",
                len(stress_errors) == 0
                and stress_total_reqs == 630
                and len(stress_sse_events) == expected_stress_mutations
                and strictly_inc
                and stress_closed_cnt == 0
                and stress_end_fds == base_tcp_fds,
                f"errors={stress_errors[:5]} total={stress_total_reqs} sse={len(stress_sse_events)} inc={strictly_inc} cnt={stress_closed_cnt} fds={stress_end_fds}/{base_tcp_fds}",
            )

            # --- Section 8b: v3 Non-Blocking Subprocess Execution Supervisor ---
            worksub = pdir / "worksub"
            worksub.mkdir(exist_ok=True)
            esc_link = pdir / "esc_link"
            if not esc_link.exists():
                os.symlink("/tmp", esc_link)

            # 10a. Spawn validation: secret leakage, traversal, .git, absolute, timeout=0, symlink escape
            sc_ex_sec1, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"AQ_EXEC_TOKEN=leaked echo hi","cwd_rel":".","timeout_ms":5000}',
            )
            sc_ex_sec2, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"curl -H \\"Authorization: Bearer leaked\\" http://127.0.0.1","cwd_rel":".","timeout_ms":5000}',
            )
            sc_ex_trav, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"echo hi","cwd_rel":"../outside","timeout_ms":5000}',
            )
            sc_ex_git, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"echo hi","cwd_rel":"repo/.git","timeout_ms":5000}',
            )
            sc_ex_abs, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"echo hi","cwd_rel":"/tmp","timeout_ms":5000}',
            )
            sc_ex_t0, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"echo hi","cwd_rel":".","timeout_ms":0}',
            )
            sc_ex_sym, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/executions",
                headers=xrw_hdr,
                body=b'{"command":"echo hi","cwd_rel":"esc_link","timeout_ms":5000}',
            )
            sc_ex_404, _, _ = raw_http_request(port1, "GET", "/v1/executions/exec-nonexistent-99")
            check(
                "10a. POST /v1/executions rejects secret leakage, path traversal, .git, abs, symlink escape, timeout=0 (400) & unknown id (404)",
                sc_ex_sec1 == 400
                and sc_ex_sec2 == 400
                and sc_ex_trav == 400
                and sc_ex_git == 400
                and sc_ex_abs == 400
                and sc_ex_t0 == 400
                and sc_ex_sym == 400
                and sc_ex_404 == 404,
                f"sec1={sc_ex_sec1} sec2={sc_ex_sec2} trav={sc_ex_trav} git={sc_ex_git} abs={sc_ex_abs} t0={sc_ex_t0} sym={sc_ex_sym} g404={sc_ex_404}",
            )

            # 10b. Real child stdout/stderr + live SSE streaming + concurrent GET /v1/status < 2 ms
            exec_sse = LiveSseSubscriber(port1, "/v1/events?live=1")
            exec_sse.start()
            _ = exec_sse.next_event(timeout=3.0)  # initial status event
            noisy_status_ms: list[float] = []
            try:
                noisy_cmd = (
                    "pwd; echo 'HELLO_STDOUT_V3'; echo 'HELLO_STDERR_V3' >&2; "
                    "i=0; while [ $i -lt 300 ]; do echo \"NOISE_LINE_$i\"; i=$((i+1)); done"
                )
                sc_sp1, _, b_sp1 = raw_http_request(
                    port1,
                    "POST",
                    "/v1/executions",
                    headers=xrw_hdr,
                    body=json.dumps(
                        {
                            "project_id": persisted_proj_id,
                            "agent_id": persisted_agent_id,
                            "command": noisy_cmd,
                            "cwd_rel": "worksub",
                            "timeout_ms": 10000,
                        }
                    ).encode("utf-8"),
                )
                j_sp1 = json.loads(b_sp1.decode("utf-8"))
                exec1_id = j_sp1["execution"]["id"]

                # Hammer GET /v1/status concurrently while child floods stdout/stderr
                for _ in range(25):
                    t0 = time.perf_counter_ns()
                    sc_ns, _, _ = raw_http_request(port1, "GET", "/v1/status")
                    dt_ns = (time.perf_counter_ns() - t0) / 1_000_000.0
                    assert sc_ns == 200
                    noisy_status_ms.append(dt_ns)

                ev_list1, done_ev1 = collect_sse_until(
                    exec_sse,
                    lambda e: e["event"] == "execution.completed"
                    and json.loads(e["data"]).get("id") == exec1_id,
                    timeout_s=5.0,
                )
                ev_types1 = [e["event"] for e in ev_list1]
                out_chunks1 = [
                    json.loads(e["data"])
                    for e in ev_list1
                    if e["event"] == "execution.output"
                    and json.loads(e["data"]).get("execution_id") == exec1_id
                ]
                stdout_text1 = "".join(
                    c["chunk"] for c in out_chunks1 if c.get("stream") == "stdout"
                )
                stderr_text1 = "".join(
                    c["chunk"] for c in out_chunks1 if c.get("stream") == "stderr"
                )

                sc_det1, _, b_det1 = raw_http_request(port1, "GET", f"/v1/executions/{exec1_id}")
                det1 = json.loads(b_det1.decode("utf-8"))["execution"]
                _, noisy_p50, noisy_p95 = summarize_ms(noisy_status_ms)
                check(
                    "10b. Real child stdout/stderr -> live SSE (started+output+completed), persisted exit_code=0, concurrent /v1/status < 2 ms",
                    sc_sp1 == 200
                    and done_ev1 is not None
                    and "execution.started" in ev_types1
                    and "execution.output" in ev_types1
                    and "HELLO_STDOUT_V3" in stdout_text1
                    and "worksub" in stdout_text1
                    and "HELLO_STDERR_V3" in stderr_text1
                    and sc_det1 == 200
                    and det1["state"] == "completed"
                    and det1["exit_code"] == 0
                    and det1["signal_num"] is None
                    and "HELLO_STDOUT_V3" in det1["output_preview"]
                    and noisy_p50 < 2.0
                    and noisy_p95 < 2.0
                    and count_zombie_children(proc1.pid) == 0,
                    f"sp={sc_sp1} done={done_ev1} det={det1} noisy_p50={noisy_p50:.3f}ms noisy_p95={noisy_p95:.3f}ms",
                )

                # 10c. Non-zero exit code -> execution.failed + persisted exit_code=7
                sc_fail, _, b_fail = raw_http_request(
                    port1,
                    "POST",
                    "/v1/executions",
                    headers=xrw_hdr,
                    body=b'{"command":"echo FAIL_MARKER >&2; exit 7","cwd_rel":".","timeout_ms":5000}',
                )
                fail_id = json.loads(b_fail.decode("utf-8"))["execution"]["id"]
                _, fail_ev = collect_sse_until(
                    exec_sse,
                    lambda e: e["event"] == "execution.failed"
                    and json.loads(e["data"]).get("id") == fail_id,
                    timeout_s=5.0,
                )
                sc_fdet, _, b_fdet = raw_http_request(port1, "GET", f"/v1/executions/{fail_id}")
                fdet = json.loads(b_fdet.decode("utf-8"))["execution"]
                check(
                    "10c. Non-zero child exit -> execution.failed SSE + persisted exit_code=7",
                    sc_fail == 200
                    and fail_ev is not None
                    and sc_fdet == 200
                    and fdet["state"] == "failed"
                    and fdet["exit_code"] == 7
                    and "FAIL_MARKER" in fdet["output_preview"],
                    f"fail_ev={fail_ev} fdet={fdet}",
                )

                # 10d. Live child-to-engine MCP callback via env AQ_EXEC_TOKEN + ZERO secrets in ps/argv/DB + auto-revoke on exit!
                tok_capture_file = pdir / ".child_mcp_tok_test"
                mcp_script = worksub / "mcp_child.py"
                mcp_script.write_text(
                    "\n".join(
                        [
                            "import json, os, subprocess, sys, urllib.request",
                            "tok = os.environ['AQ_EXEC_TOKEN']",
                            "url = os.environ['AQ_ENGINE_URL']",
                            "eid = os.environ['AQ_EXECUTION_ID']",
                            "ps_self = subprocess.check_output(['ps', '-ww', '-o', 'args=', '-p', str(os.getpid())], text=True)",
                            "ps_parent = subprocess.check_output(['ps', '-ww', '-o', 'args=', '-p', str(os.getppid())], text=True)",
                            "assert tok not in ps_self and tok not in ps_parent, 'SECRET LEAKED IN ARGV!'",
                            f"open({str(tok_capture_file)!r}, 'w', encoding='utf-8').write(tok)",
                            "payload = json.dumps({'jsonrpc':'2.0','id':501,'method':'tools/call','params':{'name':'aq_task_create','arguments':{'title':'Child Live MCP Task','workspace_rel':'crates/engine','agent_id':'SPOOF_CHILD','execution_id':'SPOOF_EXEC'}}}).encode('utf-8')",
                            "req = urllib.request.Request(url + '/mcp/control', data=payload, method='POST', headers={'Authorization': 'Bear' + 'er ' + tok, 'Content-Type': 'application/json'})",
                            "with urllib.request.urlopen(req, timeout=5) as resp:",
                            "    body = json.loads(resp.read().decode('utf-8'))",
                            "    assert resp.status == 200, f'bad status {resp.status}'",
                            "    inner = json.loads(body['result']['content'][0]['text'])",
                            "    assert body['result']['isError'] is False",
                            "    assert inner['caller_execution_id'] == eid",
                            "    print('CHILD_MCP_OK:' + inner['task']['id'], flush=True)",
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                sc_mc, _, b_mc = raw_http_request(
                    port1,
                    "POST",
                    "/v1/executions",
                    headers=xrw_hdr,
                    body=json.dumps(
                        {
                            "project_id": persisted_proj_id,
                            "agent_id": persisted_agent_id,
                            "command": f"{sys.executable} mcp_child.py",
                            "cwd_rel": "worksub",
                            "timeout_ms": 10000,
                        }
                    ).encode("utf-8"),
                )
                mc_exec_id = json.loads(b_mc.decode("utf-8"))["execution"]["id"]
                mc_evs, mc_done = collect_sse_until(
                    exec_sse,
                    lambda e: e["event"] == "execution.completed"
                    and json.loads(e["data"]).get("id") == mc_exec_id,
                    timeout_s=5.0,
                )
                captured_child_tok = tok_capture_file.read_text(encoding="utf-8").strip()
                tok_capture_file.unlink(missing_ok=True)

                sc_mc_det, _, b_mc_det = raw_http_request(
                    port1, "GET", f"/v1/executions/{mc_exec_id}"
                )
                mc_det = json.loads(b_mc_det.decode("utf-8"))["execution"]

                # Verify post-exit reuse of exact child token immediately returns 403!
                sc_post_exit_mcp, _, _ = raw_http_request(
                    port1,
                    "POST",
                    "/mcp/control",
                    headers={"Authorization": f"Bearer {captured_child_tok}"},
                    body=mcp_status_body,
                )

                # Verify task created by child has authoritative caller identity & zero token in DB/SSE/HTTP
                sc_t_all, _, b_t_all = raw_http_request(port1, "GET", "/v1/tasks")
                all_tasks_v3 = json.loads(b_t_all.decode("utf-8"))["tasks"]
                child_tasks = [t for t in all_tasks_v3 if t["title"] == "Child Live MCP Task"]
                raw_db_after_child = db_path.read_bytes()
                sse_blob_mc = "".join(str(e.get("data", "")) for e in mc_evs)
                check(
                    "10d. Supervised child calls POST /mcp/control via env AQ_EXEC_TOKEN (0 in ps/argv/DB/SSE) -> 200 during run, 403 after exit!",
                    sc_mc == 200
                    and mc_done is not None
                    and captured_child_tok.startswith("aqmcp_")
                    and sc_mc_det == 200
                    and mc_det["state"] == "completed"
                    and mc_det["exit_code"] == 0
                    and "CHILD_MCP_OK:" in mc_det["output_preview"]
                    and captured_child_tok not in b_mc.decode("utf-8")
                    and captured_child_tok not in b_mc_det.decode("utf-8")
                    and captured_child_tok not in sse_blob_mc
                    and captured_child_tok.encode("utf-8") not in raw_db_after_child
                    and len(child_tasks) == 1
                    and child_tasks[0]["created_by_exec_id"] == mc_exec_id
                    and child_tasks[0]["created_by_agent_id"] == persisted_agent_id
                    and sc_post_exit_mcp == 403,
                    f"mc={sc_mc} det={mc_det} post_exit={sc_post_exit_mcp} tasks={child_tasks}",
                )

                # 10e. Timeout escalation (SIGTERM -> SIGKILL process group) kills stubborn child + sleeping grandchild!
                sc_to, _, b_to = raw_http_request(
                    port1,
                    "POST",
                    "/v1/executions",
                    headers=xrw_hdr,
                    body=json.dumps(
                        {
                            "command": "trap '' TERM; sleep 60 & echo GC_PID=$!; wait",
                            "cwd_rel": ".",
                            "timeout_ms": 350,
                            "grace_ms": 200,
                        }
                    ).encode("utf-8"),
                )
                to_exec = json.loads(b_to.decode("utf-8"))["execution"]
                to_exec_id = to_exec["id"]
                to_child_pid = int(to_exec["pid"])
                to_evs, to_done = collect_sse_until(
                    exec_sse,
                    lambda e: e["event"] == "execution.timed_out"
                    and json.loads(e["data"]).get("id") == to_exec_id,
                    timeout_s=5.0,
                )
                sc_to_det, _, b_to_det = raw_http_request(
                    port1, "GET", f"/v1/executions/{to_exec_id}"
                )
                to_det = json.loads(b_to_det.decode("utf-8"))["execution"]
                gc_pid = 0
                for line in to_det["output_preview"].splitlines():
                    if line.startswith("GC_PID="):
                        gc_pid = int(line.split("=", 1)[1].strip())
                child_dead = wait_pid_dead(to_child_pid, timeout_s=2.0)
                gc_dead = wait_pid_dead(gc_pid, timeout_s=2.0) if gc_pid > 0 else False
                to_dur = (
                    (to_det["finished_at_ms"] - to_det["started_at_ms"])
                    if to_det["finished_at_ms"] is not None
                    else 0
                )
                check(
                    "10e. Timeout escalation (SIGTERM -> SIGKILL -pgid) kills trapped child & sleeping grandchild (state=timed_out, sig=9, 0 zombies)",
                    sc_to == 200
                    and to_done is not None
                    and sc_to_det == 200
                    and to_det["state"] == "timed_out"
                    and to_det["signal_num"] == 9
                    and gc_pid > 0
                    and child_dead
                    and gc_dead
                    and to_dur >= 450
                    and count_zombie_children(proc1.pid) == 0,
                    f"to_det={to_det} gc_pid={gc_pid} child_dead={child_dead} gc_dead={gc_dead} dur={to_dur}",
                )

                # 10f. Explicit cancel via HTTP POST /v1/executions/<id>/cancel + stop confirmation guard + control.sock cancel_execution!
                sc_c1, _, b_c1 = raw_http_request(
                    port1,
                    "POST",
                    "/v1/executions",
                    headers=xrw_hdr,
                    body=b'{"command":"sleep 30","cwd_rel":".","timeout_ms":30000,"grace_ms":150}',
                )
                c1_exec = json.loads(b_c1.decode("utf-8"))["execution"]
                c1_id = c1_exec["id"]
                c1_pid = int(c1_exec["pid"])

                # Active execution MUST block non-force control.sock stop with confirmation_required!
                st_active = json.loads(raw_http_request(port1, "GET", "/v1/status")[2].decode("utf-8"))
                stop_guard_resp = unix_control_rpc(sock_path, {"op": "stop", "force": False})

                sc_can1, _, b_can1 = raw_http_request(
                    port1,
                    "POST",
                    f"/v1/executions/{c1_id}/cancel",
                    headers=xrw_hdr,
                )
                j_can1 = json.loads(b_can1.decode("utf-8"))
                _, c1_done = collect_sse_until(
                    exec_sse,
                    lambda e: e["event"] == "execution.cancelled"
                    and json.loads(e["data"]).get("id") == c1_id,
                    timeout_s=5.0,
                )
                c1_det = json.loads(
                    raw_http_request(port1, "GET", f"/v1/executions/{c1_id}")[2].decode("utf-8")
                )["execution"]
                c1_dead = wait_pid_dead(c1_pid, timeout_s=2.0)

                # Second cancel via control.sock cancel_execution
                sc_c2, _, b_c2 = raw_http_request(
                    port1,
                    "POST",
                    "/v1/executions",
                    headers=xrw_hdr,
                    body=b'{"command":"sleep 30","cwd_rel":".","timeout_ms":30000,"grace_ms":150}',
                )
                c2_exec = json.loads(b_c2.decode("utf-8"))["execution"]
                c2_id = c2_exec["id"]
                c2_pid = int(c2_exec["pid"])
                ctrl_can2 = unix_control_rpc(
                    sock_path, {"op": "cancel_execution", "execution_id": c2_id}
                )
                _, c2_done = collect_sse_until(
                    exec_sse,
                    lambda e: e["event"] == "execution.cancelled"
                    and json.loads(e["data"]).get("id") == c2_id,
                    timeout_s=5.0,
                )
                c2_det = json.loads(
                    raw_http_request(port1, "GET", f"/v1/executions/{c2_id}")[2].decode("utf-8")
                )["execution"]
                c2_dead = wait_pid_dead(c2_pid, timeout_s=2.0)
                st_after_cancel = json.loads(
                    raw_http_request(port1, "GET", "/v1/status")[2].decode("utf-8")
                )
                check(
                    "10f. Explicit cancel (HTTP + control.sock) & active stop confirmation guard -> state=cancelled, active=0, 0 zombies",
                    sc_c1 == 200
                    and st_active["active_executions"] == 1
                    and stop_guard_resp.get("ok") is False
                    and stop_guard_resp["error"]["code"] == "confirmation_required"
                    and sc_can1 == 200
                    and j_can1["cancelling"] is True
                    and c1_done is not None
                    and c1_det["state"] == "cancelled"
                    and c1_dead
                    and sc_c2 == 200
                    and ctrl_can2.get("ok") is True
                    and ctrl_can2["data"]["cancelling"] is True
                    and c2_done is not None
                    and c2_det["state"] == "cancelled"
                    and c2_dead
                    and st_after_cancel["active_executions"] == 0
                    and count_zombie_children(proc1.pid) == 0,
                    f"active={st_active['active_executions']} guard={stop_guard_resp} c1={c1_det} c2={c2_det}",
                )
            finally:
                exec_sse.close()
            assert wait_for_connected_clients(port1, 0, timeout_s=2.0) == 0

            rss_samples_kib.append(get_rss_kib(proc1.pid))

            # --- Section 9: Graceful Stop via native aq_cli stop ---
            r_stop = run_aq_cli(["stop", "--profile-dir", str(pdir)])
            proc1.wait(timeout=5)
            check(
                "8a. Graceful stop via aq_cli stop -> daemon exits 0 & cleans lock/socket/instance",
                r_stop.returncode == 0
                and r_stop.stdout.strip() == "stopped"
                and proc1.returncode == 0
                and not sock_path.exists()
                and not lock_path.exists()
                and not inst_path.exists(),
                f"cli_rc={r_stop.returncode} cli_out={r_stop.stdout!r} daemon_rc={proc1.returncode}",
            )
            r_after = run_aq_cli(["status", "--profile-dir", str(pdir)])
            check(
                "8b. aq_cli status after stop -> exit 3 ('stopped', no stale metadata)",
                r_after.returncode == 3 and r_after.stdout.strip() == "stopped",
                f"rc={r_after.returncode} out={r_after.stdout!r}",
            )
        finally:
            if proc1.poll() is None:
                proc1.terminate()
                proc1.wait(timeout=5)

        # --- Section 10: Restart Persistence (Projects, Agents, Tasks, Sessions, Tokens) + SIGTERM ---
        proc2 = start_daemon(engine_bin, pdir, profile_name="slice-it")
        try:
            ready2 = wait_for_engine_ready(pdir, proc2)
            port2 = int(ready2["lock"]["port"])

            # Projects, agents, tasks, MCP token, and web session ALL survive daemon restart!
            sc_pr2, _, b_pr2 = raw_http_request(port2, "GET", "/v1/projects")
            pr2_ids = [p["id"] for p in json.loads(b_pr2.decode("utf-8"))["projects"]]
            sc_ag2, _, b_ag2 = raw_http_request(
                port2, "GET", f"/v1/agents?project_id={persisted_proj_id}"
            )
            ag2_ids = [a["id"] for a in json.loads(b_ag2.decode("utf-8"))["agents"]]
            sc_p2, _, b_p2 = raw_http_request(
                port2, "POST", "/mcp/control", headers=auth_hdr, body=list_payload
            )
            tlist2 = json.loads(
                json.loads(b_p2.decode("utf-8"))["result"]["content"][0]["text"]
            )
            titles2 = [t["title"] for t in tlist2["tasks"]]
            check(
                "9a. SQLite WAL projects, agents, tasks & SHA-256 MCP token survive daemon restart",
                sc_pr2 == 200
                and persisted_proj_id in pr2_ids
                and sc_ag2 == 200
                and persisted_agent_id in ag2_ids
                and sc_p2 == 200
                and "HTTP v1 persisted task" in titles2
                and "MCP persisted task" in titles2,
                f"pr2={len(pr2_ids)} ag2={ag2_ids} tasks={len(titles2)}",
            )

            sc_me2, _, _ = raw_http_request(
                port2,
                "GET",
                "/v1/auth/me",
                headers={"Cookie": f"aq_session={persisted_session_cookie}"},
            )
            sc_lo2, _, _ = raw_http_request(
                port2,
                "POST",
                "/v1/auth/logout",
                headers={
                    "Cookie": f"aq_session={persisted_session_cookie}",
                    "X-AQ-CSRF": persisted_session_csrf,
                },
            )
            sc_me2_after, _, _ = raw_http_request(
                port2,
                "GET",
                "/v1/auth/me",
                headers={"Cookie": f"aq_session={persisted_session_cookie}"},
            )
            check(
                "9b. Web cookie session survives restart (200) and revokes cleanly via logout (403)",
                sc_me2 == 200 and sc_lo2 == 200 and sc_me2_after == 403,
                f"me2={sc_me2} lo2={sc_lo2} after={sc_me2_after}",
            )

            # Revoke MCP token over control.sock -> immediately 403 (never 401)
            rev_resp = unix_control_rpc(
                sock_path, {"op": "revoke_execution_token", "execution_id": "exec-live-42"}
            )
            sc_rev, _, _ = raw_http_request(
                port2, "POST", "/mcp/control", headers=auth_hdr, body=list_payload
            )
            check(
                "9c. Revoked MCP token immediately returns 403 (never 401)",
                rev_resp.get("ok") is True and sc_rev == 403,
                f"rev={rev_resp} sc={sc_rev}",
            )

            # Graceful SIGTERM shutdown cleans up files and exits 0
            proc2.send_signal(signal.SIGTERM)
            proc2.wait(timeout=5)
            check(
                "9d. Graceful SIGTERM shutdown -> exit 0 & lock/socket/instance cleanup",
                proc2.returncode == 0
                and not sock_path.exists()
                and not lock_path.exists()
                and not inst_path.exists(),
                f"rc={proc2.returncode}",
            )
        finally:
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=5)

        # --- Section 11: Crash-Recovery Invariant (SIGKILL Daemon Mid-Execution -> Startup Reconciliation) ---
        crash_tok_file = pdir / ".crash_mcp_tok_test"
        crash_script = pdir / "worksub" / "crash_sleeper.py"
        crash_script.write_text(
            "\n".join(
                [
                    "import os, time",
                    f"open({str(crash_tok_file)!r}, 'w', encoding='utf-8').write(os.environ['AQ_EXEC_TOKEN'])",
                    "print('CRASH_CHILD_READY', flush=True)",
                    "time.sleep(30)",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        crash_child_pid = 0
        crash_exec_id = ""
        crash_tok = ""
        proc3 = start_daemon(engine_bin, pdir, profile_name="slice-crash")
        try:
            ready3 = wait_for_engine_ready(pdir, proc3)
            port3 = int(ready3["lock"]["port"])
            sse3 = LiveSseSubscriber(port3, "/v1/events?live=1")
            sse3.start()
            _ = sse3.next_event(timeout=3.0)
            try:
                sc_cr, _, b_cr = raw_http_request(
                    port3,
                    "POST",
                    "/v1/executions",
                    headers={"X-Requested-With": "AgentsQuarters"},
                    body=json.dumps(
                        {
                            "command": f"{sys.executable} crash_sleeper.py",
                            "cwd_rel": "worksub",
                            "timeout_ms": 60000,
                        }
                    ).encode("utf-8"),
                )
                assert sc_cr == 200
                cr_exec = json.loads(b_cr.decode("utf-8"))["execution"]
                crash_exec_id = cr_exec["id"]
                crash_child_pid = int(cr_exec["pid"])
                _, ready_ev = collect_sse_until(
                    sse3,
                    lambda e: e["event"] == "execution.output"
                    and "CRASH_CHILD_READY" in json.loads(e["data"]).get("chunk", ""),
                    timeout_s=5.0,
                )
                assert ready_ev is not None, "crash sleeper did not emit ready marker"
                crash_tok = crash_tok_file.read_text(encoding="utf-8").strip()
                crash_tok_file.unlink(missing_ok=True)
                # Confirm token is live (200) right before SIGKILL
                sc_pre_kill, _, _ = raw_http_request(
                    port3,
                    "POST",
                    "/mcp/control",
                    headers={"Authorization": f"Bearer {crash_tok}"},
                    body=mcp_status_body,
                )
                assert sc_pre_kill == 200
            finally:
                sse3.close()

            # Simulate sudden daemon crash with SIGKILL while child is running!
            proc3.kill()
            proc3.wait(timeout=5)

            # Confirm SQLite WAL retained state='running' and revoked=0 before restart
            conn_cr = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                pre_row = conn_cr.execute(
                    "SELECT state FROM executions WHERE id = ?", (crash_exec_id,)
                ).fetchone()
                pre_tok = conn_cr.execute(
                    "SELECT revoked FROM execution_tokens WHERE execution_id = ?",
                    (crash_exec_id,),
                ).fetchone()
            finally:
                conn_cr.close()
            check(
                "11a. SIGKILL daemon mid-execution leaves SQLite WAL row in state='running' & token unrevoked",
                proc3.returncode == -9
                and pre_row == ("running",)
                and pre_tok == (0,),
                f"rc={proc3.returncode} pre_row={pre_row} pre_tok={pre_tok}",
            )

            # Restart daemon on the exact same profile dir -> startup crash reconciliation MUST run!
            proc4 = start_daemon(engine_bin, pdir, profile_name="slice-crash")
            try:
                ready4 = wait_for_engine_ready(pdir, proc4)
                port4 = int(ready4["lock"]["port"])
                sc_rec_det, _, b_rec_det = raw_http_request(
                    port4, "GET", f"/v1/executions/{crash_exec_id}"
                )
                rec_det = json.loads(b_rec_det.decode("utf-8"))["execution"]
                sc_rec_st, _, b_rec_st = raw_http_request(port4, "GET", "/v1/status")
                rec_st = json.loads(b_rec_st.decode("utf-8"))
                sc_rec_mcp, _, _ = raw_http_request(
                    port4,
                    "POST",
                    "/mcp/control",
                    headers={"Authorization": f"Bearer {crash_tok}"},
                    body=mcp_status_body,
                )
                sc_rec_ev, _, b_rec_ev = raw_http_request(
                    port4, "GET", "/v1/events?once=1&after_seq=0"
                )
                rec_events = parse_sse_blocks(b_rec_ev.decode("utf-8"))
                has_unk_ev = any(
                    e["event"] == "execution.unknown_outcome"
                    and json.loads(e["data"]).get("id") == crash_exec_id
                    for e in rec_events
                )
                check(
                    "11b. Restart reconciliation marks interrupted exec 'unknown_outcome' (NEVER completed/retried), emits journal event & revokes MCP token (403)",
                    sc_rec_det == 200
                    and rec_det["state"] == "unknown_outcome"
                    and rec_det["finished_at_ms"] is not None
                    and sc_rec_st == 200
                    and rec_st["active_executions"] == 0
                    and sc_rec_mcp == 403
                    and sc_rec_ev == 200
                    and has_unk_ev,
                    f"rec_det={rec_det} active={rec_st.get('active_executions')} mcp={sc_rec_mcp} has_unk={has_unk_ev}",
                )
                proc4.send_signal(signal.SIGTERM)
                proc4.wait(timeout=5)
                assert proc4.returncode == 0
            finally:
                if proc4.poll() is None:
                    proc4.kill()
                    proc4.wait(timeout=5)
        finally:
            if proc3.poll() is None:
                proc3.kill()
                proc3.wait(timeout=5)
            if crash_child_pid > 1:
                try:
                    os.killpg(crash_child_pid, signal.SIGKILL)
                except OSError:
                    try:
                        os.kill(crash_child_pid, signal.SIGKILL)
                    except OSError:
                        pass
            crash_tok_file.unlink(missing_ok=True)

    # Build time & binary size measurements
    file_size = engine_bin.stat().st_size
    size_out = subprocess.check_output(["size", str(engine_bin)], text=True).strip()
    cold_ms, warm_noop_ms, real_edit_ms = measure_build_times_ms()

    st_min, st_med, st_p95 = summarize_ms(http_status_ms)
    mcp_min, mcp_med, mcp_p95 = summarize_ms(mcp_ctrl_ms)
    cli_min, cli_med, cli_p95 = summarize_ms(cli_rpc_ms)

    all_http_stress = (
        stress_latencies["status"] + stress_latencies["projects"] + stress_latencies["mcp"]
    )
    all_stress = all_http_stress + stress_latencies["cli"]
    _, c_all_p50, c_all_p95 = summarize_ms(all_stress)
    _, c_http_p50, c_http_p95 = summarize_ms(all_http_stress)
    _, c_st_p50, c_st_p95 = summarize_ms(stress_latencies["status"])
    _, c_pr_p50, c_pr_p95 = summarize_ms(stress_latencies["projects"])
    _, c_mcp_p50, c_mcp_p95 = summarize_ms(stress_latencies["mcp"])
    _, c_cli_p50, c_cli_p95 = summarize_ms(stress_latencies["cli"])
    stress_rps = stress_total_reqs / stress_wall_s
    peak_rss_kib = max(rss_samples_kib)

    print(f"\nALL LIVE INTEGRATION CHECKS PASSED: {passed}/{total}")
    print("\n=== Measured Native Kova `aq_engine_slice` v3 Benchmarks ===")
    print(f"Release binary (`kova_proved` + cert-v4): {file_size:,} bytes ({file_size / 1024.0:.1f} KiB)")
    print("Mach-O segments (`size`):")
    for line in size_out.splitlines():
        print(f"  {line}")
    print(f"Peak live daemon RSS (after stress+SSE) : {peak_rss_kib:,} KiB ({peak_rss_kib / 1024.0:.2f} MiB)")
    print(f"Cold release build (`--no-cache`)       : {cold_ms:.1f} ms")
    print(f"Warm no-op build (0 bytes changed)      : {warm_noop_ms:.1f} ms")
    print(f"Real 1-file post-edit rebuild (`handlers`): {real_edit_ms:.1f} ms")
    print(f"GET /v1/status (100x single-client)     : min={st_min:.3f} ms  p50={st_med:.3f} ms  p95={st_p95:.3f} ms")
    _, nst_med, nst_p95 = summarize_ms(noisy_status_ms)
    print(f"GET /v1/status during noisy child (25x) : p50={nst_med:.3f} ms  p95={nst_p95:.3f} ms")
    print(f"POST /mcp/control (100x single-client)  : min={mcp_min:.3f} ms  p50={mcp_med:.3f} ms  p95={mcp_p95:.3f} ms")
    print(f"aq_cli -> control.sock (50x single)     : min={cli_min:.2f} ms  p50={cli_med:.2f} ms  p95={cli_p95:.2f} ms")
    print(
        f"8-thread stress ({stress_total_reqs} reqs + 80 live SSE) : "
        f"{stress_rps:.1f} req/s in {stress_wall_s:.3f}s  "
        f"(all p50={c_all_p50:.3f} ms, p95={c_all_p95:.3f} ms | "
        f"HTTP/MCP p50={c_http_p50:.3f} ms, p95={c_http_p95:.3f} ms)"
    )
    print(f"  - concurrent /v1/status   (300x)      : p50={c_st_p50:.3f} ms  p95={c_st_p95:.3f} ms")
    print(f"  - concurrent /v1/projects (150x R/W)  : p50={c_pr_p50:.3f} ms  p95={c_pr_p95:.3f} ms")
    print(f"  - concurrent /mcp/control (150x R/W)  : p50={c_mcp_p50:.3f} ms  p95={c_mcp_p95:.3f} ms")
    print(f"  - concurrent aq_cli status (30x)      : p50={c_cli_p50:.2f} ms  p95={c_cli_p95:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
