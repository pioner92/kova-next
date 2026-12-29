#!/usr/bin/env python3
"""Lightweight hermetic regressions for the TIA gate's execution boundary."""
from __future__ import annotations

import importlib.util
import json
import os
import py_compile
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent


class TiaGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        self.gate = self.scripts / "lang-gate.sh"
        shutil.copyfile(SCRIPTS / "lang-gate.sh", self.gate)
        (self.root / "pkg").mkdir()
        (self.root / "pkg/kova.toml").write_text("[package]\nname='fixture'\n")
        self.tia = self.scripts / "kova-tia.py"
        self.success = 'def execute_cli(*args, **kwargs):\n    return 0, "selected=1/1\\n  run: executed=1 passed=1 failed=0", ""\n'
        self.tia.write_text(self.success)
        self.proof = self.root / "kprove"
        self.proof.write_text('#!/bin/sh\necho proof_ran\n')
        self.proof.chmod(0o755)
        self.env = dict(os.environ, KOVA_BIN='/usr/bin/true', KPROVE_BIN=str(self.proof))
        self.env.pop('KOVA_TIA', None)

    def run_gate(self, *args, cwd=None, env=None):
        proc = subprocess.run(
            ['bash', str(self.gate), '--package', str(self.root / 'pkg'), '--changed', 'src/foo.kova', '--json', *args],
            cwd=cwd or self.root, env=env or self.env, text=True, capture_output=True,
        )
        return proc, json.loads(proc.stdout)

    def test_exact_source_ignores_stale_timestamp_bytecode(self):
        pyc = Path(py_compile.compile(str(self.tia), doraise=True))
        original = self.tia.stat()
        self.assertEqual(self.run_gate('--fast')[0].returncode, 0)
        self.tia.write_text(self.success.replace('return 0', 'return 1'))
        os.utime(self.tia, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(self.tia.stat().st_size, original.st_size)
        before = pyc.read_bytes()
        p, doc = self.run_gate('--fast')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual(doc['steps'][0]['status'], 'fail')
        self.assertEqual(pyc.read_bytes(), before)

    def test_clean_revision_evidence_cannot_be_green_for_old_bytecode(self):
        shutil.copyfile(SCRIPTS / "evidence_v1.py", self.scripts / "evidence_v1.py")
        (self.root / ".gitignore").write_text("__pycache__/\nevidence.json\n")
        def git(*args):
            return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.DEVNULL, text=True).strip()
        git('init', '-q')
        git('add', '.')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'initial')
        py_compile.compile(str(self.tia), doraise=True)
        original = self.tia.stat()
        self.tia.write_text(self.success.replace('return 0', 'return 1'))
        os.utime(self.tia, ns=(original.st_atime_ns, original.st_mtime_ns))
        git('add', 'scripts/kova-tia.py')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'new source')
        sha = git('rev-parse', 'HEAD')
        self.assertEqual(git('status', '--porcelain'), '')
        path = self.root / 'evidence.json'
        p, doc = self.run_gate('--fast', '--require-clean', '--evidence-out', str(path))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(doc['steps'][0]['status'], 'fail')
        ev = json.loads(path.read_text())
        self.assertEqual(ev['git_sha'], sha)
        self.assertFalse(ev['dirty'])
        self.assertNotEqual(ev['overall_status'], 'pass')

    def test_explicit_relative_override_resolves_against_runner_root(self):
        caller = self.root / 'caller'
        caller.mkdir()
        # Alias that matches the default only in the calling directory.
        (caller / 'override.py').symlink_to(self.tia)
        custom = self.root / 'override.py'
        custom.write_text('import sys\nprint("custom override ran")\nsys.exit(7)\n')
        for override in ('override.py', str(custom)):
            with self.subTest(override=override):
                p, doc = self.run_gate('--fast', cwd=caller, env=dict(self.env, KOVA_TIA=override))
                self.assertEqual(p.returncode, 7, p.stdout + p.stderr)
                self.assertIn('custom override ran', doc['steps'][0]['stdout'])

    def test_import_and_execution_failures_are_reported_fail_at_end(self):
        for source, diagnostic in (
            ('def missing_colon()\n', 'SyntaxError'),
            ('import no_such_tia_fixture_module\n', 'ModuleNotFoundError'),
            ('def execute_cli(*args, **kwargs):\n    raise RuntimeError("fixture failure")\n', 'RuntimeError'),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.tia.write_text(source)
                p, doc = self.run_gate('--pr', '--no-quint', '--fail-at-end')
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertEqual([x['status'] for x in doc['steps']], ['fail', 'pass'])
                self.assertIn(diagnostic, doc['steps'][0]['stderr'])
                self.assertIn('proof_ran', doc['steps'][1]['stdout'])
                p, doc = self.run_gate('--pr', '--no-quint', '--fail-fast')
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(len(doc['steps']), 1)

    def test_exact_selected_inventory(self):
        spec = importlib.util.spec_from_file_location('r10_tia_fixture', SCRIPTS / 'kova-tia.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        self.addCleanup(sys.modules.pop, spec.name)
        exec(compile(Path(spec.origin).read_bytes(), spec.origin, 'exec'), mod.__dict__)
        report = {'selected_count': 2, 'total_tests': 2, 'fallback_reason': None, 'selected_tests': [
            {'file': 'src/a.test.kova', 'name': 'a'}, {'file': 'src/a.test.kova', 'name': 'b'},
        ], 'skipped_tests': []}
        for names, expected_rc in ((['a', 'b'], 0), (['a'], 1), (['a', 'a'], 1), (['a', 'b', 'c'], 1)):
            with self.subTest(names=names):
                fixture = mod.parse_kova_test_output('\n'.join(f'pass  src/a.test.kova "{name}"' for name in names))
                fixture.update(returncode=0, test_run_ms=0, output='')
                with mock.patch.object(mod, '_invoke_kova_commands', return_value=fixture):
                    result = mod.run_selected_tests('kova', self.root, report, False, False, False)
                self.assertEqual(result['returncode'], expected_rc)

    def test_zero_discovered_tests_runs_native_fallback(self):
        spec = importlib.util.spec_from_file_location('r10_tia_fallback', SCRIPTS / 'kova-tia.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        self.addCleanup(sys.modules.pop, spec.name)
        exec(compile(Path(spec.origin).read_bytes(), spec.origin, 'exec'), mod.__dict__)
        base = {'selected_count': 0, 'total_tests': 0, 'selected_tests': [], 'skipped_tests': []}
        for fallback, native_rc, expected_rc, invoked in (
            (None, 1, 0, False),
            ('parse_error:src/bad.test.kova:missing brace', 1, 1, True),
            ('parse_error:src/bad.test.kova:missing brace', 0, 1, True),
            ('non_kova_build_input:kova.toml', 0, 0, True),
        ):
            with self.subTest(fallback=fallback, native_rc=native_rc):
                report = dict(base, fallback_reason=fallback)
                fixture = mod.parse_kova_test_output('')
                fixture.update(returncode=native_rc, test_run_ms=0, output='')
                with mock.patch.object(mod, '_invoke_kova_commands', return_value=fixture) as native:
                    result = mod.run_selected_tests('kova', self.root, report, True, False, True)
                self.assertEqual(result['returncode'], expected_rc)
                if invoked:
                    native.assert_called_once_with('kova', self.root, [['kova', 'test', '--sanitize', '--no-cache', str(self.root)]])
                else:
                    native.assert_not_called()

    def test_serial_signal_stops_owned_process(self):
        # Exercise the actual serial runner function without starting any
        # compiler/solver/Assurance workload. Parent sends SIGTERM only to gate.
        source = self.gate.read_text().split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
        runner = self.root / 'runner.py'
        runner.write_text(source.rsplit('    main()', 1)[0] + '''    import sys
    run_assurance_serial([sys.executable, '-c', sys.argv[1], sys.argv[2]], '.', os.environ, 30)
''')
        ready = self.root / 'ready'
        child = 'import os, pathlib, sys, time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(20)'
        p = subprocess.Popen([sys.executable, str(runner), child, str(ready)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        pid = None
        try:
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline and p.poll() is None:
                time.sleep(.02)
            if not ready.exists() and p.poll() is not None:
                self.fail(f"serial runner exited before launch: {p.communicate()}")
            self.assertTrue(ready.exists(), 'serial child not launched')
            pid = int(ready.read_text())
            p.send_signal(signal.SIGTERM)
            stdout, stderr = p.communicate(timeout=10)
            self.assertEqual(p.returncode, 128 + signal.SIGTERM, stdout + stderr)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            pid = None
        finally:
            if p.poll() is None:
                p.kill()
            p.communicate()
            if pid is not None:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


if __name__ == '__main__':
    unittest.main()
