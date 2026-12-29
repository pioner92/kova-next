#!/usr/bin/env python3
"""Self-contained live Unix-domain-socket integration test & micro-benchmark for Kova aq_cli.

Uses an isolated temporary directory (`tempfile.TemporaryDirectory`) with a mock
AF_UNIX engine control server (`engine.lock` with `fcntl.flock(LOCK_EX)`,
`instance.json`, `control.sock`). Never touches `~/.agentsquarters`,
`~/.agentsroom-custom`, or port `43120`.
"""

from __future__ import annotations

import fcntl
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


def resolve_binary() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).resolve()
    pkg_dir = Path(__file__).resolve().parent
    return pkg_dir / "kova-out" / "release" / "aq_cli"


def run_cli(
    bin_path: Path,
    args: list[str],
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("AQ_PROFILE_DIR", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [str(bin_path), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )


class MockEngineServer:
    """Minimal POSIX AF_UNIX mock AgentsQuarters engine for isolated tests."""

    def __init__(self, profile_dir: Path, profile_name: str = "isolated-test") -> None:
        self.profile_dir = profile_dir
        self.profile_name = profile_name
        self.instance_id = "inst-mock-001"
        self.pid = os.getpid()
        self.lock_path = profile_dir / "engine.lock"
        self.instance_path = profile_dir / "instance.json"
        self.sock_path = profile_dir / "control.sock"
        self.lock_fd: int | None = None
        self.server_sock: socket.socket | None = None
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.require_force_stop = True
        self.last_requests: list[dict] = []
        self.master_epoch = 3
        self.escape_status_keys = False

    def start(self) -> None:
        # Hold exclusive flock on engine.lock
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.lock_fd = fd

        # Write instance.json
        meta = {
            "profile": self.profile_name,
            "instance_id": self.instance_id,
            "pid": self.pid,
            "started_at_ms": 1700000000000,
            "http_addr": "127.0.0.1:49876",
            "control_socket": str(self.sock_path),
        }
        self.instance_path.write_text(json.dumps(meta), encoding="utf-8")

        # Bind AF_UNIX control.sock
        if self.sock_path.exists():
            self.sock_path.unlink()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.sock_path))
        os.chmod(self.sock_path, 0o600)
        srv.listen(16)
        srv.settimeout(0.1)
        self.server_sock = srv

        self.thread = threading.Thread(target=self._serve_loop, daemon=True)
        self.thread.start()

    def _release_engine_files(self) -> None:
        if self.server_sock is not None:
            try:
                self.server_sock.close()
            except OSError:
                pass
            self.server_sock = None
        try:
            if self.sock_path.exists() or self.sock_path.is_symlink():
                self.sock_path.unlink()
        except OSError:
            pass
        try:
            if self.instance_path.exists():
                self.instance_path.unlink()
        except OSError:
            pass
        if self.lock_fd is not None:
            try:
                fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self.lock_fd)
            except OSError:
                pass
            self.lock_fd = None

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=3.0)
            self.thread = None
        self._release_engine_files()

    def _handle_request(self, req: dict) -> tuple[dict, bool]:
        self.last_requests.append(req)
        op = req.get("op")
        if op == "status":
            return (
                {
                    "ok": True,
                    "status": {
                        "profile": self.profile_name,
                        "instance_id": self.instance_id,
                        "pid": self.pid,
                        "started_at_ms": 1700000000000,
                        "phase": "running",
                        "background_mode": False,
                        "idle_grace_secs": 60,
                        "grace_deadline_ms": None,
                        "connected_clients": 2,
                        "active_executions": 0,
                        "queued_tasks": 0,
                        "pending_decisions": 0,
                        "running_commands": [],
                        "affected_projects": [],
                        "http_addr": "127.0.0.1:49876",
                        "journal_id": "j-mock",
                        "latest_seq": 7,
                        "waiting_reason": None,
                        "awake": "idle",
                        "modules": {},
                    },
                    "bootstrap_code": None,
                    "error": None,
                },
                False,
            )
        if op == "mint_bootstrap":
            ttl = req.get("ttl_secs", 60)
            return (
                {
                    "ok": True,
                    "bootstrap_code": f"boot-code-ttl-{ttl}",
                    "error": None,
                },
                False,
            )
        if op == "stop":
            force = bool(req.get("force", False))
            if self.require_force_stop and not force:
                return (
                    {
                        "ok": False,
                        "error": {
                            "code": "confirmation_required",
                            "message": "1 active execution running",
                            "retryable": False,
                            "details": {"active_executions": 1},
                        },
                    },
                    False,
                )
            return ({"ok": True, "error": None}, True)
        if op == "extension":
            mod = req.get("module")
            ext_op = req.get("ext_op")
            payload = req.get("payload", {})
            if mod == "remote" and ext_op == "status":
                return (
                    {
                        "ok": True,
                        "data": {
                            "phase": "active",
                            "enabled": True,
                            "canonical_origin": "https://mock.tailnet.ts.net:43443",
                            "master_epoch": self.master_epoch,
                        },
                    },
                    False,
                )
            if mod == "remote" and ext_op == "pair.approve":
                return (
                    {
                        "ok": True,
                        "data": {
                            "approved": True,
                            "request_id": payload.get("request_id"),
                            "sas": payload.get("sas"),
                            "scope": payload.get("scope"),
                            "label": payload.get("label"),
                            "expected_window_id": payload.get("expected_window_id"),
                        },
                    },
                    False,
                )
            if mod == "remote" and ext_op == "devices":
                return (
                    {
                        "ok": True,
                        "data": {
                            "devices": [
                                {
                                    "device_id": "dev-1",
                                    "label": "Alex iPhone",
                                    "client_kind": "ios",
                                    "scope": "owner_full",
                                    "revoked_at_ms": None,
                                }
                            ]
                        },
                    },
                    False,
                )
            if mod == "remote" and ext_op == "kill-all":
                self.master_epoch += 1
                return (
                    {
                        "ok": True,
                        "data": {
                            "master_epoch": self.master_epoch,
                            "revoked_sessions": ["sess-a", "sess-b"],
                        },
                    },
                    False,
                )
            return (
                {
                    "ok": False,
                    "error": {
                        "code": "not_found",
                        "message": f"unknown extension {mod}/{ext_op}",
                        "retryable": False,
                        "details": None,
                    },
                },
                False,
            )
        return (
            {
                "ok": False,
                "error": {
                    "code": "bad_request",
                    "message": f"unknown op {op}",
                    "retryable": False,
                    "details": None,
                },
            },
            False,
        )

    def _serve_loop(self) -> None:
        while not self.stop_event.is_set() and self.server_sock is not None:
            try:
                conn, _ = self.server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            should_shutdown = False
            try:
                conn.settimeout(2.0)
                buf = b""
                while b"\n" not in buf and len(buf) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                if buf:
                    line = buf.split(b"\n", 1)[0].decode("utf-8")
                    req = json.loads(line)
                    resp, should_shutdown = self._handle_request(req)
                    wire = json.dumps(resp)
                    if self.escape_status_keys and req.get("op") == "status":
                        wire = wire.replace('"status":', '"\\u0073tatus":', 1)
                    conn.sendall((wire + "\n").encode("utf-8"))
            except Exception as exc:
                err_resp = {
                    "ok": False,
                    "error": {
                        "code": "internal",
                        "message": str(exc),
                        "retryable": False,
                        "details": None,
                    },
                }
                try:
                    conn.sendall((json.dumps(err_resp) + "\n").encode("utf-8"))
                except OSError:
                    pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
            if should_shutdown:
                # Simulate brief engine shutdown then release lock & socket
                time.sleep(0.05)
                self.stop_event.set()
                self._release_engine_files()
                break


def measure_latency_ms(bin_path: Path, args: list[str], runs: int = 50) -> tuple[float, float, float]:
    # Warmup 3 runs
    for _ in range(3):
        run_cli(bin_path, args)
    samples: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter_ns()
        res = run_cli(bin_path, args)
        dt_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        assert res.returncode in (0, 3), f"unexpected rc={res.returncode} for {args}: {res.stderr}"
        samples.append(dt_ms)
    samples.sort()
    med = statistics.median(samples)
    p95 = samples[int(len(samples) * 0.95) - 1]
    min_v = samples[0]
    return (min_v, med, p95)


def main() -> int:
    bin_path = resolve_binary()
    if not bin_path.is_file():
        print(f"ERROR: binary not found: {bin_path}", file=sys.stderr)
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

    print(f"Testing binary: {bin_path}")

    # 0. --help and --version
    r_ver = run_cli(bin_path, ["--version"])
    check("--version exits 0 and prints version", r_ver.returncode == 0 and "0.1.0" in r_ver.stdout, r_ver.stdout)
    r_help = run_cli(bin_path, ["--help"])
    check("--help exits 0 and lists commands", r_help.returncode == 0 and "status" in r_help.stdout and "remote" in r_help.stdout, r_help.stdout)

    with tempfile.TemporaryDirectory(prefix="aq_cli_test_") as tmp_root:
        root = Path(tmp_root)

        # 1. Stopped profile (empty directory) -> exit 3, "stopped"
        p_stopped = root / "stopped"
        p_stopped.mkdir()
        r1 = run_cli(bin_path, ["status", "--profile-dir", str(p_stopped)])
        check(
            "1. Stopped profile -> exit 3 & 'stopped'",
            r1.returncode == 3 and r1.stdout.strip() == "stopped",
            f"rc={r1.returncode} out={r1.stdout!r} err={r1.stderr!r}",
        )
        r1j = run_cli(bin_path, ["status", "--profile-dir", str(p_stopped), "--json"])
        j1 = json.loads(r1j.stdout)
        check(
            "1b. Stopped profile --json -> state=stopped stale_metadata=false",
            r1j.returncode == 3 and j1 == {"state": "stopped", "stale_metadata": False},
            f"rc={r1j.returncode} json={j1}",
        )

        # 2. Stale metadata (instance.json present without lock) -> exit 3, "stopped (stale metadata present)"
        p_stale = root / "stale"
        p_stale.mkdir()
        (p_stale / "instance.json").write_text('{"profile":"stale"}', encoding="utf-8")
        r2 = run_cli(bin_path, ["status", "--profile-dir", str(p_stale)])
        check(
            "2. Stale metadata -> exit 3 & 'stopped (stale metadata present)'",
            r2.returncode == 3 and r2.stdout.strip() == "stopped (stale metadata present)",
            f"rc={r2.returncode} out={r2.stdout!r}",
        )
        r2j = run_cli(bin_path, ["status", "--profile-dir", str(p_stale), "--json"])
        j2 = json.loads(r2j.stdout)
        check(
            "2b. Stale metadata --json -> stale_metadata=true",
            r2j.returncode == 3 and j2 == {"state": "stopped", "stale_metadata": True},
            f"rc={r2j.returncode} json={j2}",
        )

        # 3. Symlinked control.sock attack -> refused with exit 4 (unreachable)
        p_real = root / "real_target"
        p_real.mkdir()
        real_srv = MockEngineServer(p_real, profile_name="real-target")
        real_srv.start()
        p_sym = root / "sym_attack"
        p_sym.mkdir()
        sym_lock_fd = os.open(str(p_sym / "engine.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(sym_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (p_sym / "instance.json").write_text(
            json.dumps(
                {
                    "profile": "real-target",
                    "instance_id": real_srv.instance_id,
                    "pid": os.getpid(),
                    "started_at_ms": 1700000000000,
                    "http_addr": "127.0.0.1:49876",
                    "control_socket": str(p_sym / "control.sock"),
                }
            ),
            encoding="utf-8",
        )
        os.symlink(str(real_srv.sock_path), str(p_sym / "control.sock"))
        try:
            r3 = run_cli(bin_path, ["status", "--profile-dir", str(p_sym)])
            check(
                "3. Symlinked control.sock attack -> exit 4 & 'unreachable'",
                r3.returncode == 4 and r3.stdout.startswith("unreachable "),
                f"rc={r3.returncode} out={r3.stdout!r} err={r3.stderr!r}",
            )
            r3j = run_cli(bin_path, ["status", "--profile-dir", str(p_sym), "--json"])
            j3 = json.loads(r3j.stdout)
            check(
                "3b. Symlinked control.sock --json -> state=unreachable",
                r3j.returncode == 4 and j3.get("state") == "unreachable",
                f"rc={r3j.returncode} json={j3}",
            )
        finally:
            os.close(sym_lock_fd)
            real_srv.stop()

        # 4-8. Live running mock engine tests
        p_live = root / "live"
        p_live.mkdir()
        srv = MockEngineServer(p_live, profile_name="isolated-test")
        srv.start()
        try:
            # 4. Running mock server -> status exits 0 (human & --json)
            r4 = run_cli(bin_path, ["status", "--profile-dir", str(p_live)])
            expected_human = (
                f"running profile=isolated-test instance_id={srv.instance_id} "
                f"pid={srv.pid} phase=Running clients=2 http=127.0.0.1:49876"
            )
            check(
                "4. Running status human parity -> exit 0",
                r4.returncode == 0 and r4.stdout.strip() == expected_human,
                f"rc={r4.returncode} got={r4.stdout.strip()!r} expected={expected_human!r}",
            )
            r4j = run_cli(bin_path, ["status", "--profile-dir", str(p_live), "--json"])
            j4 = json.loads(r4j.stdout)
            check(
                "4b. Running status --json parity -> exit 0",
                r4j.returncode == 0
                and j4.get("state") == "running"
                and j4["status"]["instance_id"] == srv.instance_id
                and j4["status"]["connected_clients"] == 2
                and j4["metadata"]["pid"] == srv.pid,
                f"rc={r4j.returncode} json={j4}",
            )
            # Also verify AQ_PROFILE_DIR env var fallback works when --profile-dir omitted
            r4env = run_cli(bin_path, ["status"], env_extra={"AQ_PROFILE_DIR": str(p_live)})
            check(
                "4c. AQ_PROFILE_DIR env fallback -> exit 0",
                r4env.returncode == 0 and r4env.stdout.strip() == expected_human,
                f"rc={r4env.returncode} out={r4env.stdout!r}",
            )

            # 5. pair --ttl-secs 45 -> returns minted code, exits 0
            r5 = run_cli(bin_path, ["pair", "--profile-dir", str(p_live), "--ttl-secs", "45"])
            check(
                "5. pair --ttl-secs 45 -> minted code & exit 0",
                r5.returncode == 0 and r5.stdout.strip() == "boot-code-ttl-45",
                f"rc={r5.returncode} out={r5.stdout!r} err={r5.stderr!r}",
            )

            # 8. ext & remote commands while server is running
            r8_ext = run_cli(bin_path, ["ext", "remote", "status", "--profile-dir", str(p_live)])
            j8_ext = json.loads(r8_ext.stdout)
            check(
                "8a. ext remote status -> exit 0 & ok=true",
                r8_ext.returncode == 0
                and j8_ext.get("ok") is True
                and j8_ext["data"]["master_epoch"] == 3,
                f"rc={r8_ext.returncode} out={r8_ext.stdout!r}",
            )

            r8_rem_st = run_cli(bin_path, ["remote", "status", "--profile-dir", str(p_live)])
            check(
                "8b. remote status human output -> exit 0",
                r8_rem_st.returncode == 0
                and r8_rem_st.stdout.strip()
                == "phase=active enabled=true origin=https://mock.tailnet.ts.net:43443 master_epoch=3",
                f"rc={r8_rem_st.returncode} out={r8_rem_st.stdout!r}",
            )

            r8_app = run_cli(
                bin_path,
                [
                    "remote",
                    "approve",
                    "req-1",
                    "--sas",
                    "042819",
                    "--scope",
                    "observer",
                    "--label",
                    "Field iPad",
                    "--window-id",
                    "win-7",
                    "--json",
                    "--profile-dir",
                    str(p_live),
                ],
            )
            j8_app = json.loads(r8_app.stdout)
            check(
                "8c. remote approve req-1 --sas 042819 -> exit 0 & normalized scope",
                r8_app.returncode == 0
                and j8_app.get("approved") is True
                and j8_app.get("request_id") == "req-1"
                and j8_app.get("sas") == "042819"
                and j8_app.get("scope") == "observer_readonly"
                and j8_app.get("label") == "Field iPad"
                and j8_app.get("expected_window_id") == "win-7",
                f"rc={r8_app.returncode} json={j8_app}",
            )

            r8_bad_sas = run_cli(
                bin_path,
                ["remote", "approve", "req-1", "--sas", "123", "--profile-dir", str(p_live)],
            )
            check(
                "8d. remote approve invalid --sas 123 -> exit 2 & stderr error",
                r8_bad_sas.returncode == 2 and "6 ASCII digits" in r8_bad_sas.stderr,
                f"rc={r8_bad_sas.returncode} out={r8_bad_sas.stdout!r} err={r8_bad_sas.stderr!r}",
            )

            r8_devs = run_cli(bin_path, ["remote", "devices", "--profile-dir", str(p_live)])
            check(
                "8e. remote devices human formatting -> exit 0",
                r8_devs.returncode == 0
                and r8_devs.stdout.strip() == "dev-1\tactive\tios\towner_full\tAlex iPhone",
                f"rc={r8_devs.returncode} out={r8_devs.stdout!r}",
            )

            r8_kill = run_cli(bin_path, ["remote", "kill-all", "--profile-dir", str(p_live)])
            check(
                "8f. remote kill-all human formatting -> exit 0",
                r8_kill.returncode == 0
                and r8_kill.stdout.strip() == "killed_all sessions=2 master_epoch=4",
                f"rc={r8_kill.returncode} out={r8_kill.stdout!r}",
            )

            # 8g. R1-23: ext with valid pretty-printed multiline JSON payload succeeds over LF-delimited Unix socket
            pretty_payload = '{\n  "request_id": "req-multiline",\n  "sas": "042819",\n  "scope": "observer_readonly",\n  "label": "Multi\\nLine Label"\n}\n'
            r8_pretty = run_cli(
                bin_path,
                [
                    "ext",
                    "remote",
                    "pair.approve",
                    "--json",
                    pretty_payload,
                    "--profile-dir",
                    str(p_live),
                ],
            )
            j8_pretty = json.loads(r8_pretty.stdout) if r8_pretty.stdout.strip() else {}
            check(
                "8g. R1-23 ext with pretty-printed multiline JSON -> single LF-free line & exit 0",
                r8_pretty.returncode == 0
                and j8_pretty.get("ok") is True
                and j8_pretty.get("data", {}).get("request_id") == "req-multiline"
                and j8_pretty.get("data", {}).get("label") == "Multi\nLine Label",
                f"rc={r8_pretty.returncode} out={r8_pretty.stdout!r} err={r8_pretty.stderr!r}",
            )

            # 8h. R2-06: status response with escaped JSON key "\\u0073tatus" decodes cleanly
            srv.escape_status_keys = True
            try:
                r8_esc = run_cli(bin_path, ["status", "--profile-dir", str(p_live)])
                check(
                    "8h. R2-06 status with \\u0073tatus escaped JSON key -> exit 0 & parity",
                    r8_esc.returncode == 0 and r8_esc.stdout.strip() == expected_human,
                    f"rc={r8_esc.returncode} out={r8_esc.stdout!r} err={r8_esc.stderr!r}",
                )
            finally:
                srv.escape_status_keys = False

            # 9. Micro-benchmark while live server is running (50 runs each)
            v_min, v_med, v_p95 = measure_latency_ms(bin_path, ["--version"], runs=50)
            s_min, s_med, s_p95 = measure_latency_ms(
                bin_path, ["status", "--profile-dir", str(p_stopped)], runs=50
            )
            l_min, l_med, l_p95 = measure_latency_ms(
                bin_path, ["status", "--profile-dir", str(p_live)], runs=50
            )

            # 6. stop without --force -> confirmation_required -> exit 2
            r6 = run_cli(bin_path, ["stop", "--profile-dir", str(p_live)])
            check(
                "6. stop without --force (confirmation_required) -> exit 2",
                r6.returncode == 2 and "confirmation" in r6.stderr and "--force" in r6.stderr,
                f"rc={r6.returncode} out={r6.stdout!r} err={r6.stderr!r}",
            )
            r6j = run_cli(bin_path, ["stop", "--profile-dir", str(p_live), "--json"])
            j6 = json.loads(r6j.stdout)
            check(
                "6b. stop without --force --json -> exit 2 & JSON error on stdout",
                r6j.returncode == 2 and j6["error"]["code"] == "confirmation_required",
                f"rc={r6j.returncode} json={j6}",
            )

            # 7. stop --force -> server unlocks & removes socket -> polls and exits 0; subsequent status exits 3
            r7 = run_cli(bin_path, ["stop", "--force", "--profile-dir", str(p_live)])
            check(
                "7. stop --force -> polls until stopped & exits 0",
                r7.returncode == 0 and r7.stdout.strip() == "stopped",
                f"rc={r7.returncode} out={r7.stdout!r} err={r7.stderr!r}",
            )
            r7_after = run_cli(bin_path, ["status", "--profile-dir", str(p_live)])
            check(
                "7b. status after stop --force -> exits 3 ('stopped')",
                r7_after.returncode == 3 and r7_after.stdout.strip() == "stopped",
                f"rc={r7_after.returncode} out={r7_after.stdout!r}",
            )
            r7_again = run_cli(bin_path, ["stop", "--profile-dir", str(p_live)])
            check(
                "7c. stop on already-stopped profile -> exits 0 ('already stopped')",
                r7_again.returncode == 0 and r7_again.stdout.strip() == "already stopped",
                f"rc={r7_again.returncode} out={r7_again.stdout!r}",
            )
        finally:
            srv.stop()

    # Binary size & segment breakdown
    file_size = bin_path.stat().st_size
    size_out = subprocess.check_output(["size", str(bin_path)], text=True).strip()

    print(f"\nALL INTEGRATION CHECKS PASSED: {passed}/{total}")
    print(f"\nBinary size: {file_size:,} bytes ({file_size / 1024.0:.1f} KiB)")
    print("Mach-O segments (`size`):")
    for line in size_out.splitlines():
        print(f"  {line}")
    print("\nLatency micro-benchmark (50 runs after 3 warmups):")
    print(f"  --version               : min={v_min:.2f} ms  median={v_med:.2f} ms  p95={v_p95:.2f} ms")
    print(f"  status (stopped dir)    : min={s_min:.2f} ms  median={s_med:.2f} ms  p95={s_p95:.2f} ms")
    print(f"  status (live AF_UNIX)   : min={l_min:.2f} ms  median={l_med:.2f} ms  p95={l_p95:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
