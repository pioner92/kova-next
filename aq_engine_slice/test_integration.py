#!/usr/bin/env python3
"""Self-contained live integration test & benchmark suite for native Kova `aq_engine_slice`.

Spawns the proof-certified `aq_engine_slice` daemon in an isolated temporary profile
directory on an OS-assigned ephemeral loopback port (`127.0.0.1:0`).
NEVER connects to or modifies `~/.agentsroom-custom`, `~/.agentsquarters`, or port `43120`.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import socket
import sqlite3
import stat
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


PKG_DIR = Path(__file__).resolve().parent
LANG_ROOT = PKG_DIR.parent
DEFAULT_ENGINE_BIN = PKG_DIR / "kova-out" / "proved-release" / "aq_engine_slice"
AQ_CLI_BIN = LANG_ROOT / "aq_cli" / "kova-out" / "release" / "aq_cli"
KOVA_PROVED_BIN = LANG_ROOT / "kova_fork" / "src_work" / "kova-out" / "release" / "kova_proved"
CERT_PATH = PKG_DIR / "aq_engine_slice.kproof"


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

    with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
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
                if meta.get("http_addr") and lock_meta.get("port", 0) > 0:
                    return {"instance": meta, "lock": lock_meta}
            except (OSError, json.JSONDecodeError):
                pass
        time.sleep(0.01)
    raise TimeoutError(f"daemon failed to become ready in {profile_dir}")


def start_daemon(engine_bin: Path, profile_dir: Path, profile_name: str = "slice-it") -> subprocess.Popen[str]:
    env = os.environ.copy()
    env.pop("AQ_ENGINE_SLICE_PROFILE_DIR", None)
    return subprocess.Popen(
        [
            str(engine_bin),
            "--profile-dir",
            str(profile_dir),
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


def get_rss_kib(pid: int) -> int:
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True).strip()
    return int(out)


def measure_build_times_ms() -> tuple[float, float]:
    env = os.environ.copy()
    env["KOVA_PROVED_CERT"] = str(CERT_PATH)
    with tempfile.TemporaryDirectory(prefix="aq_eng_bld_") as out_tmp:
        # Cold release build (--no-cache)
        t0 = time.perf_counter_ns()
        res_cold = subprocess.run(
            [
                str(KOVA_PROVED_BIN),
                "build",
                "--release",
                "--no-cache",
                f"--out-dir={out_tmp}",
                str(PKG_DIR),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        cold_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        assert res_cold.returncode == 0, f"cold build failed: {res_cold.stderr}"

        # Warm 1-file rebuild (touch src/handlers.kova mtime without changing content)
        handlers_file = PKG_DIR / "src" / "handlers.kova"
        st = handlers_file.stat()
        os.utime(handlers_file, (st.st_atime, time.time()))
        t1 = time.perf_counter_ns()
        res_warm = subprocess.run(
            [
                str(KOVA_PROVED_BIN),
                "build",
                "--release",
                f"--out-dir={out_tmp}",
                str(PKG_DIR),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        warm_ms = (time.perf_counter_ns() - t1) / 1_000_000.0
        assert res_warm.returncode == 0, f"warm build failed: {res_warm.stderr}"
    return cold_ms, warm_ms


def summarize_ms(samples: list[float]) -> tuple[float, float, float]:
    s = sorted(samples)
    med = statistics.median(s)
    p95 = s[max(0, int(len(s) * 0.95) - 1)]
    return s[0], med, p95


def main() -> int:
    engine_bin = resolve_engine_bin()
    if not engine_bin.is_file():
        print(f"ERROR: engine binary not found: {engine_bin}", file=sys.stderr)
        return 1
    if not AQ_CLI_BIN.is_file():
        print(f"ERROR: aq_cli binary not found: {AQ_CLI_BIN}", file=sys.stderr)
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
        try:
            ready1 = wait_for_engine_ready(pdir, proc1)
            port1 = int(ready1["lock"]["port"])
            inst1 = ready1["instance"]
            rss_samples_kib.append(get_rss_kib(proc1.pid))

            # 1. Permissions (0600) + lock JSON metadata + second daemon fails closed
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
            dup_out, dup_err = proc_dup.communicate(timeout=5)
            check(
                "1c. Second daemon start cleanly fails closed on active flock",
                proc_dup.returncode != 0
                and "already held" in dup_err
                and sock_path.exists()
                and lock_path.exists()
                and proc1.poll() is None,
                f"rc={proc_dup.returncode} err={dup_err!r}",
            )

            # 2. Live native Kova-to-Kova RPC via already-built aq_cli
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
            check(
                "2d. Native Kova aq_cli pair --ttl-secs 45 mints bootstrap code",
                r_pair.returncode == 0 and r_pair.stdout.strip().startswith("aqb_"),
                f"rc={r_pair.returncode} out={r_pair.stdout!r} err={r_pair.stderr!r}",
            )

            # 3. Loopback HTTP API v1 + security middleware
            sc, hdrs, body = raw_http_request(port1, "GET", "/v1/status")
            j_v1 = json.loads(body.decode("utf-8"))
            check(
                "3a. GET /v1/status -> 200, WAL mode, zero secrets, zero Access-Control-Allow-Origin",
                sc == 200
                and "access-control-allow-origin" not in hdrs
                and j_v1["ok"] is True
                and j_v1["journal_mode"].lower() == "wal"
                and "token" not in j_v1
                and "secret" not in j_v1,
                f"sc={sc} hdrs={hdrs} body={j_v1}",
            )

            sc_evil, hdrs_evil, _ = raw_http_request(
                port1, "GET", "/v1/status", headers={"Host": "evil.com"}, include_default_host=False
            )
            check(
                "3b. DNS-rebinding Host: evil.com -> 403 Forbidden (0 ACAO)",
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
            check(
                "3c. Cross-origin POST /v1/tasks -> 403 Forbidden",
                sc_xorig == 403,
                f"sc={sc_xorig}",
            )

            sc_nocsrf, _, _ = raw_http_request(
                port1, "POST", "/v1/tasks", body=b'{"title":"no csrf"}'
            )
            check(
                "3d. Mutating POST /v1/tasks without CSRF header -> 403 Forbidden",
                sc_nocsrf == 403,
                f"sc={sc_nocsrf}",
            )

            sc_trav, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers={"X-Requested-With": "AgentsQuarters"},
                body=b'{"title":"Escape","workspace_rel":"../etc/passwd"}',
            )
            check(
                "3e. POST /v1/tasks rejects path traversal via path_guard -> 400",
                sc_trav == 400,
                f"sc={sc_trav}",
            )

            sc_split, _, _ = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers={"X-Requested-With": "AgentsQuarters"},
                body=b'{"title":"Split","workspace_rel":"src","stay_count":2,"leave_count":0}',
            )
            check(
                "3f. POST /v1/tasks rejects DAG branch split via dag_guard -> 400",
                sc_split == 400,
                f"sc={sc_split}",
            )

            sc_tpost, _, b_tpost = raw_http_request(
                port1,
                "POST",
                "/v1/tasks",
                headers={"X-Requested-With": "AgentsQuarters"},
                body=b'{"title":"HTTP v1 persisted task","workspace_rel":"crates/engine"}',
            )
            j_tpost = json.loads(b_tpost.decode("utf-8"))
            check(
                "3g. POST /v1/tasks with CSRF -> 200 & task persisted",
                sc_tpost == 200 and j_tpost["ok"] is True and j_tpost["task"]["title"] == "HTTP v1 persisted task",
                f"sc={sc_tpost} body={j_tpost}",
            )

            # 4. Embedded MCP POST /mcp/control security, SHA-256 auth, anti-spoofing, and SQLite WAL
            mint_resp = unix_control_rpc(
                sock_path,
                {
                    "op": "mint_execution_token",
                    "execution_id": "exec-live-42",
                    "agent_id": "agent-verified-7",
                    "project_id": "proj-aq-core",
                    "ttl_secs": 300,
                },
            )
            check(
                "4a. Mint execution-scoped MCP token over 0600 control.sock",
                mint_resp.get("ok") is True and mint_resp["data"]["token"].startswith("aqmcp_"),
                f"mint={mint_resp}",
            )
            mcp_token = mint_resp["data"]["token"]
            expected_sha = hashlib.sha256(mcp_token.encode("utf-8")).hexdigest()

            # Verify SQLite stores ONLY SHA-256 hash, NEVER plaintext bearer token
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                rows = conn.execute("SELECT token_sha256, execution_id, agent_id FROM execution_tokens").fetchall()
                raw_db_bytes = db_path.read_bytes()
            finally:
                conn.close()
            check(
                "4b. SQLite execution_tokens stores ONLY SHA-256 digest (0 plaintext in DB)",
                len(rows) == 1
                and rows[0] == (expected_sha, "exec-live-42", "agent-verified-7")
                and mcp_token.encode("utf-8") not in raw_db_bytes,
                f"rows={rows}",
            )

            # Missing token -> 403 (NEVER 401)
            sc_m0, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            check("4c. MCP missing token -> 403 (never 401)", sc_m0 == 403, f"sc={sc_m0}")

            # Wrong token -> 403 (NEVER 401)
            sc_m1, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers={"Authorization": "Bearer aqmcp_wrong_token_value"},
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            check("4d. MCP wrong token -> 403 (never 401)", sc_m1 == 403, f"sc={sc_m1}")

            # Valid token + foreign Origin -> 403
            sc_m2, _, _ = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers={
                    "Authorization": f"Bearer {mcp_token}",
                    "Origin": "https://evil.com",
                },
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            check("4e. MCP valid token + Origin: https://evil.com -> 403", sc_m2 == 403, f"sc={sc_m2}")

            # Valid token + SAME-ORIGIN header -> STILL 403!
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
            check("4f. MCP valid token + same-origin Origin -> STILL 403", sc_m2b == 403, f"sc={sc_m2b}")

            # Valid SHA-256 bearer token -> initialize, tools/list, tools/call
            auth_hdr = {"Authorization": f"Bearer {mcp_token}"}
            sc_init, h_init, b_init = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers=auth_hdr,
                body=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
            )
            j_init = json.loads(b_init.decode("utf-8"))
            check(
                "4g. MCP initialize -> 200 + Mcp-Session-Id from authenticated token",
                sc_init == 200
                and h_init.get("mcp-session-id") == "exec-live-42"
                and j_init["result"]["protocolVersion"] == "2025-03-26",
                f"sc={sc_init} hdrs={h_init} body={j_init}",
            )

            sc_tl, _, b_tl = raw_http_request(
                port1,
                "POST",
                "/mcp/control",
                headers=auth_hdr,
                body=b'{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}',
            )
            j_tl = json.loads(b_tl.decode("utf-8"))
            tool_names = [t["name"] for t in j_tl["result"]["tools"]]
            check(
                "4h. MCP tools/list -> 200 with aq_status, aq_task_create, aq_task_list",
                sc_tl == 200 and tool_names == ["aq_status", "aq_task_create", "aq_task_list"],
                f"sc={sc_tl} tools={tool_names}",
            )

            # tools/call aq_task_create with SPOOFED agent_id & execution_id in arguments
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
                "4i. MCP aq_task_create -> 200 & caller identity strictly from token (anti-spoof)",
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
            j_tlist = json.loads(b_tlist.decode("utf-8"))
            tlist_inner = json.loads(j_tlist["result"]["content"][0]["text"])
            titles1 = [t["title"] for t in tlist_inner["tasks"]]
            check(
                "4j. MCP aq_task_list returns both persisted tasks from SQLite WAL",
                sc_tlist == 200 and titles1 == ["HTTP v1 persisted task", "MCP persisted task"],
                f"titles={titles1}",
            )

            # 5. GET /v1/events SSE framing check
            sc_sse, h_sse, b_sse = raw_http_request(port1, "GET", "/v1/events?count=2")
            sse_text = b_sse.decode("utf-8")
            data_lines = [ln for ln in sse_text.splitlines() if ln.startswith("data: ")]
            sse_snap = json.loads(data_lines[0][len("data: "):]) if data_lines else {}
            check(
                "5. GET /v1/events SSE framing (text/event-stream, no-cache, event: status, data: JSON)",
                sc_sse == 200
                and h_sse.get("content-type") == "text/event-stream"
                and h_sse.get("cache-control") == "no-cache"
                and "access-control-allow-origin" not in h_sse
                and "event: status\n" in sse_text
                and len(data_lines) == 2
                and sse_snap.get("queued_tasks") == 2
                and mcp_token not in sse_text,
                f"sc={sc_sse} hdrs={h_sse} text={sse_text!r}",
            )

            # --- Live Latency Benchmarks on Daemon #1 ---
            # Warmup 5 reqs each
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

            rss_samples_kib.append(get_rss_kib(proc1.pid))

            # 6. Graceful stop via native aq_cli stop -> exit 0 & lockfile/socket cleanup
            r_stop = run_aq_cli(["stop", "--profile-dir", str(pdir)])
            proc1.wait(timeout=5)
            check(
                "6a. Graceful stop via aq_cli stop -> daemon exits 0 & cleans lock/socket/instance",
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
                "6b. aq_cli status after stop -> exit 3 ('stopped', no stale metadata)",
                r_after.returncode == 3 and r_after.stdout.strip() == "stopped",
                f"rc={r_after.returncode} out={r_after.stdout!r}",
            )
        finally:
            if proc1.poll() is None:
                proc1.terminate()
                proc1.wait(timeout=5)

        # 7. Restart Daemon #2 on same temp dir -> verify SQLite WAL persistence & token revocation & SIGTERM
        proc2 = start_daemon(engine_bin, pdir, profile_name="slice-it")
        try:
            ready2 = wait_for_engine_ready(pdir, proc2)
            port2 = int(ready2["lock"]["port"])

            # Previously minted token AND persisted tasks survive daemon restart in SQLite WAL!
            sc_p2, _, b_p2 = raw_http_request(
                port2, "POST", "/mcp/control", headers=auth_hdr, body=list_payload
            )
            j_p2 = json.loads(b_p2.decode("utf-8"))
            tlist2 = json.loads(j_p2["result"]["content"][0]["text"])
            titles2 = [t["title"] for t in tlist2["tasks"]]
            check(
                "7a. SQLite WAL tasks & SHA-256 execution token survive daemon restart",
                sc_p2 == 200 and titles2 == ["HTTP v1 persisted task", "MCP persisted task"],
                f"sc={sc_p2} titles={titles2}",
            )

            # Revoke token over control.sock -> immediately 403 (never 401)
            rev_resp = unix_control_rpc(
                sock_path, {"op": "revoke_execution_token", "execution_id": "exec-live-42"}
            )
            sc_rev, _, _ = raw_http_request(
                port2, "POST", "/mcp/control", headers=auth_hdr, body=list_payload
            )
            check(
                "7b. Revoked MCP token immediately returns 403 (never 401)",
                rev_resp.get("ok") is True and sc_rev == 403,
                f"rev={rev_resp} sc={sc_rev}",
            )

            # Graceful SIGTERM shutdown cleans up files and exits 0
            proc2.send_signal(signal.SIGTERM)
            proc2.wait(timeout=5)
            check(
                "7c. Graceful SIGTERM shutdown -> exit 0 & lock/socket/instance cleanup",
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

    # Build time & binary size measurements
    file_size = engine_bin.stat().st_size
    size_out = subprocess.check_output(["size", str(engine_bin)], text=True).strip()
    cold_ms, warm_ms = measure_build_times_ms()

    st_min, st_med, st_p95 = summarize_ms(http_status_ms)
    mcp_min, mcp_med, mcp_p95 = summarize_ms(mcp_ctrl_ms)
    cli_min, cli_med, cli_p95 = summarize_ms(cli_rpc_ms)
    peak_rss_kib = max(rss_samples_kib)

    print(f"\nALL LIVE INTEGRATION CHECKS PASSED: {passed}/{total}")
    print("\n=== Measured Native Kova `aq_engine_slice` Benchmarks ===")
    print(f"Release binary (`kova_proved` + cert-v4): {file_size:,} bytes ({file_size / 1024.0:.1f} KiB)")
    print("Mach-O segments (`size`):")
    for line in size_out.splitlines():
        print(f"  {line}")
    print(f"Peak live daemon RSS (after 250+ RPCs)  : {peak_rss_kib:,} KiB ({peak_rss_kib / 1024.0:.2f} MiB)")
    print(f"Cold release build (`--no-cache`)       : {cold_ms:.1f} ms")
    print(f"Warm 1-file rebuild (`handlers.kova`)   : {warm_ms:.1f} ms")
    print(f"GET /v1/status (100 reqs, loopback)     : min={st_min:.3f} ms  median={st_med:.3f} ms  p95={st_p95:.3f} ms")
    print(f"POST /mcp/control (100 reqs, SHA256+DB) : min={mcp_min:.3f} ms  median={mcp_med:.3f} ms  p95={mcp_p95:.3f} ms")
    print(f"aq_cli -> aq_engine_slice AF_UNIX (50x) : min={cli_min:.2f} ms  median={cli_med:.2f} ms  p95={cli_p95:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
