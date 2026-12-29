#!/usr/bin/env python3
"""Hermetic gate integration tests; fixtures never stand in for canonical assurance."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import evidence_v1 as ev

# Isolated test-runner fixture only. The real gate marks the resulting report
# custom-checks, and validates each receipt's actual selected identities.
RECEIPT_FIXTURE = r'''
import argparse
import os
import sys
from pathlib import Path
import shutil
p = argparse.ArgumentParser()
p.add_argument('--json', action='store_true')
p.add_argument('--evidence-out', type=Path, required=True)
p.add_argument('--kova')
p.add_argument('--kprove')
p.add_argument('--engine-bin')
p.add_argument('--aq-root')
p.add_argument('--aq-rev')
p.add_argument('--reference-required', action='store_true')
p.add_argument('--no-cache', action='store_true')
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'scripts'))
import evidence_v1 as ev
import json
name = Path(__file__).stem
mode = os.environ.get('FIXTURE_MODE','')
if mode in ('parallel-overlap', 'parallel-failures', 'parallel-timeouts', 'parallel-signal') and name in ('assurance_numeric_oracle', 'warm_cold_matrix'):
    import signal, subprocess, time
    marker = Path(os.environ['FIXTURE_CHILD_PID_FILE'] + '.' + name)
    peer_name = 'warm_cold_matrix' if name == 'assurance_numeric_oracle' else 'assurance_numeric_oracle'
    peer = Path(os.environ['FIXTURE_CHILD_PID_FILE'] + '.' + peer_name)
    if mode == 'parallel-signal':
        # A detached grandchild can be stopped only via the inner runner's
        # cooperative handler, not by signalling the outer step group alone.
        child = subprocess.Popen([sys.executable, '-c', 'import time, pathlib, sys; time.sleep(2); pathlib.Path(sys.argv[1]).write_text("survived")', str(marker) + '.survived'], start_new_session=True)
        def on_term(signum, _frame):
            os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=2)
            Path(str(marker) + '.cleaned').write_text('cleaned')
            sys.exit(128 + signum)
        signal.signal(signal.SIGTERM, on_term)
        marker.write_text('ready')
        time.sleep(20)
    elif mode == 'parallel-timeouts':
        subprocess.Popen([sys.executable, '-c', 'import time, pathlib, sys; time.sleep(1.5); pathlib.Path(sys.argv[1]).write_text("survived")', str(marker) + '.survived'])
        marker.write_text('ready')
        time.sleep(20)
    else:
        # Deterministic rendezvous: each independent command must see the
        # other running before either completes. A serial gate cannot pass.
        marker.write_text('ready')
        deadline = time.monotonic() + 3
        while not peer.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        if not peer.exists():
            sys.exit(2)
        if mode == 'parallel-failures':
            if name == 'assurance_numeric_oracle':
                time.sleep(.2)
                sys.exit(41)
            sys.exit(51)
        if name == 'warm_cold_matrix':
            time.sleep(.2)
if name == 'assurance_numeric_oracle' and mode == 'missing-receipt':
    # A runner that completed without writing its required receipt.
    print('fixture completed')
    sys.exit(0)
if name == 'assurance_numeric_oracle' and mode == 'ordinary-failure':
    print('fixture failed', file=sys.stderr)
    sys.exit(1)
if name == 'assurance_numeric_oracle' and mode == 'inner-timeout':
    import subprocess
    marker = os.environ['FIXTURE_CHILD_PID_FILE']
    subprocess.Popen([sys.executable, '-c', 'import time, pathlib, sys; time.sleep(1.5); pathlib.Path(sys.argv[1]).write_text("survived")', marker],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print('fixture inner timeout', file=sys.stderr)
    sys.exit(124)
if name == 'assurance_numeric_oracle' and mode == 'timeout':
    # Child and grandchild share the gate-owned process group. If cleanup is
    # missing the grandchild could keep stdout/stderr open after parent exit.
    import subprocess, time
    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])
    time.sleep(20)
actual = {
    'kova': os.environ['KOVA_BIN'], 'kprove': os.environ['KPROVE_BIN'],
    'z3': shutil.which('z3'), 'cvc5': shutil.which('cvc5'),
    'quint': os.environ['QUINT_BIN'], 'aq_engine_slice': os.environ['AQ_ENGINE_BIN'],
    'kova_proved': os.environ['KOVA_PROVED_BIN'], 'clang': shutil.which('clang'),
    'kbind': str(root / 'kbind/kbind.py'), 'python3': sys.executable, 'libtool': shutil.which('libtool'), 'nm': shutil.which('nm'),
}
selected = {cid: actual[gid] for cid,gid in ev._CHILD_TOOLS[name].items()}
if name == 'assurance_numeric_oracle' and mode == 'different-compiler':
    # Test the normal situation of a child selecting a different tool file.
    selected['kova'] = str(root / 'tools/other-kova')
versions, digests = ev.collect_tool_metadata(selected)
ids = sorted(ev._CHILD_REQUIRED_CHECKS[name])
if name == 'abi_manifest' and a.aq_root:
    ids.append('aq_core_bridge')
sha, dirty = ev.collect_git_metadata(root)
doc = ev.build_evidence(mode='assurance', git_sha=sha, dirty=dirty,
    source_digest=ev.compute_source_digest(root / 'aq_pilot/core'), target=ev.detect_target(),
    tool_versions=versions, tool_digests=digests, required_checks=ids,
    checks=[])
for i in ids:
    role = ({'native_kova_vs_oracle':'kova', 'kprove_smt_vs_oracle':'kprove', 'kprove_emit_tests_conformance':'kprove'}.get(i) if name == 'assurance_numeric_oracle' else {'warm_cold_matrix':'kova_proved', 'quint_replay':'aq_engine_slice', 'domain_property':'kova'}.get(name))
    count = ev.CHILD_FIXED_COUNTS.get(name, {}).get(i, ev.CHILD_MIN_COUNTS.get(name, {}).get(i, 1))
    doc['checks'].append(ev.make_check_record(check_id=i, status='pass', duration_ms=1,
        expected_cases=count, actual_cases=count, oracle='isolated-unit-fixture', requires_binary=bool(role), binary_sha256=digests.get(role)))
doc['overall_status'] = ev.infer_overall_status(doc['mode'], doc['required_checks'], doc['checks'])
doc['tool_paths'] = {key: str(Path(path).resolve()) for key,path in selected.items()}
if name == 'domain_property':
    doc['cache_policy'] = 'no_cache' if a.no_cache else 'default'
    for row in doc['checks']:
        row.update(fresh_cases=row['actual_cases'], cached_cases=0)
    doc['scope'] = {'allocation':'mixed_explicit_automatic', 'execution':'sequential_cpu_model',
        'not_checked':['concurrent_allocator_calls','duplicate_explicit_manual_ids','direct_state_constructors','live_gpu']}
    doc['summary'] = dict(seeds_count=4, explicit_allocators_per_seed=2, auto_allocators_per_seed=4,
        ring_allocators_per_seed=6, owner_allocators_per_seed=6, rings_per_seed=12, slot_tables_per_seed=12,
        domain_id_collisions=0, validated_oracle_steps=4000, unvalidated_oracle_steps=0)
elif name == 'warm_cold_matrix':
    doc['cache_policy'] = 'deliberate-warm-and-no-cache-comparison'
    jobs = int(os.environ.get('WARM_COLD_MATRIX_JOBS', '1'))
    doc['options'] = {'jobs': 2 if mode == 'matrix-job-mismatch' else jobs}
elif name == 'assurance_numeric_oracle':
    doc['cache_policy'] = 'always-fresh-native-and-solver'
    count = sum(ev.CHILD_FIXED_COUNTS[name].values())
    doc.update(expected_cases=count, actual_cases=count, passed_cases=count, failed_cases=0, cases=[{'id':i,'status':'PASS'} for i in range(count)])
if name == 'quint_replay':
    doc['seeds'] = [42, 1337, 9001]
    doc['scenarios'] = {'scenario_a_randomized_replay': {'per_seed': [{'seed': seed, 'steps': 28} for seed in doc['seeds']]}}
    q = root / 'specs/aq_engine_queue.qnt'
    doc['quint_spec'] = {'path': str(q), 'sha256': ev.compute_file_sha256(q), 'manifest_sha256': ev.compute_file_sha256(root / 'specs/quint-manifest.tsv')}
    if mode == 'model-context-mismatch':
        # Valid child receipt for different model context; integration must reject.
        doc['quint_spec']['sha256'] = ev.compute_file_sha256(root / 'fixtures/quint_replay.py')
if name == 'abi_manifest':
    if a.aq_root:
        aqsha, aqdirty = ev.collect_git_metadata(a.aq_root)
        doc.update(abi_scope='cross_repo', reference_status='verified', reference={
            'path': a.aq_root, 'expected_sha': a.aq_rev, 'git_sha': aqsha,
            'dirty': aqdirty, 'status': 'verified'})
    else:
        doc.update(abi_scope='local', reference_status='not_checked', reference=None)
a.evidence_out.write_text(json.dumps(doc))
print(json.dumps(doc))
if name == 'domain_property' and mode == 'source-drift':
    # Simulate an ordinary edit concurrent with a long-running developer check.
    (root / 'aq_pilot/core/src/f.kova').write_text('pub fn f() u32 { return 2 }\n')
if name == 'domain_property' and mode == 'tool-drift':
    (root / 'tools/kova').write_text('#!/bin/sh\necho changed\n')
'''


class TestAssuranceGate(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="assurance-gate-unit-")
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.root = self.tmp / "repo"
        self.root.mkdir()
        for name in ("scripts", "specs", "tools", "fixtures", "aq_pilot/core/src", "kbind"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        for name in ("lang-gate.sh", "evidence_v1.py"):
            shutil.copy2(SCRIPTS / name, self.root / "scripts" / name)
        (self.root / ".gitignore").write_text("__pycache__/\n")
        (self.root / "aq_pilot/core/kova.toml").write_text('name = "fixture"\nversion = "0.1.0"\n')
        (self.root / "aq_pilot/core/src/f.kova").write_text("pub fn f() u32 { return 1 }\n")
        (self.root / "specs/aq_engine_queue.qnt").write_text("// hermetic model runner fixture\n")
        (self.root / "specs/quint-manifest.tsv").write_text("aq_engine_queue.qnt\tall_invariants\t" + ",".join(sorted(ev.QUEUE_MODEL_TESTS)) + "\t2000\t25\n")
        self.env = os.environ.copy()
        self.env["WARM_COLD_MATRIX_JOBS"] = "1"
        self.env["FIXTURE_CHILD_PID_FILE"] = str(self.tmp / "child.pid")
        self.env["PATH"] = str(self.root / "tools") + os.pathsep + self.env.get("PATH", "")
        for name in ("kova", "kprove", "kova_proved", "quint", "z3", "cvc5", "clang", "libtool", "nm", "aq_engine_slice", "other-kova"):
            tool = self.root / "tools" / name
            tool.write_text(f"#!/bin/sh\necho 'test runner fixture {name}'\n")
            tool.chmod(0o755)
        for key, name in (("KOVA_BIN", "kova"), ("KPROVE_BIN", "kprove"), ("KOVA_PROVED_BIN", "kova_proved"), ("QUINT_BIN", "quint"), ("Z3_BIN", "z3"), ("CVC5_BIN", "cvc5"), ("AQ_ENGINE_BIN", "aq_engine_slice")):
            self.env[key] = str(self.root / "tools" / name)
        self.env.pop("KOVA_PROVED_RECEIPT", None)
        self.env["QUINT_MANIFEST"] = str(self.root / "specs/quint-manifest.tsv")
        model_runner = self.root / "fixtures/model.sh"
        model_runner.write_text('#!/bin/sh\nif [ "$FIXTURE_MODE" = cached-model ]; then printf "QUINT CACHED [unit-fixture] seed=1\\n"; else printf "QUINT RUN [unit-fixture] seed=1 (1ms)\\n"; fi\n')
        self.env["QUINT_CACHED"] = str(model_runner)
        (self.root / "kbind/kbind.py").write_text("# fixture kbind identity\n")
        for env_key, name in (("ASSURANCE_NUMERIC_ORACLE", "assurance_numeric_oracle"), ("CHECK_ABI_MANIFEST", "abi_manifest"), ("WARM_COLD_MATRIX_TEST", "warm_cold_matrix"), ("QUINT_REPLAY_TEST", "quint_replay"), ("DOMAIN_PROPERTY_TEST", "domain_property")):
            path = self.root / "fixtures" / (name + ".py")
            path.write_text(RECEIPT_FIXTURE)
            self.env[env_key] = str(path)
        self.git_commit(self.root)

    @staticmethod
    def git_commit(root: Path) -> None:
        for args in (("init", "-q"), ("add", "."), ("-c", "user.name=Gate Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")):
            subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

    def run_gate(self, mode: str = "", extra: list[str] | None = None):
        env = dict(self.env, FIXTURE_MODE=mode)
        output = self.tmp / "result.json"
        result = subprocess.run(["bash", str(self.root / "scripts/lang-gate.sh"), "--assurance", "--require-clean", "--evidence-out", str(output), "--json", *(extra or [])], cwd=self.root, env=env, text=True, capture_output=True, timeout=30)
        self.assertTrue(output.is_file(), result.stdout + result.stderr)
        return result, json.loads(result.stdout), json.loads(output.read_text())

    def test_complete_local_receipts_bind_selected_tools_and_model(self):
        result, gate, doc = self.run_gate()
        self.assertEqual(result.returncode, 0, gate.get("evidence_validation_error"))
        self.assertEqual(doc["runner_scope"], "custom-checks")
        self.assertEqual(doc["abi_scope"], "local")
        self.assertEqual(doc["assurance_jobs"], 1)
        self.assertEqual(doc["warm_cold_matrix_jobs"], 1)
        self.assertEqual(set(doc["required_checks"]), ev.ASSURANCE_GATE_CHECKS)
        self.assertEqual(doc["input_identity"]["before"], doc["input_identity"]["after"])
        self.assertTrue(ev.validate_evidence(doc).ok)
        rows = {r["id"]: r for r in doc["checks"]}
        self.assertEqual(rows["warm_cold_matrix"]["child_evidence"]["options"]["jobs"], 1)
        self.assertEqual(rows["abi_manifest"]["child_evidence"]["reference_status"], "not_checked")
        self.assertIn("model_receipt", rows["quint_manifest"])
        self.assertEqual(rows["warm_cold_matrix"]["child_evidence"]["tool_digests"]["kova_proved"], doc["tool_digests"]["kova_proved"])
        self.assertEqual(rows["assurance_numeric_oracle"]["expected_cases"], 77)
        self.assertEqual(rows["warm_cold_matrix"]["expected_cases"], 92)
        self.assertEqual(len(rows["quint_replay"]["child_evidence"]["required_checks"]), 7)
        self.assertEqual(rows["quint_replay"]["expected_cases"], 126)  # minimum, no extra fixture drain
        self.assertEqual(rows["domain_property"]["expected_cases"], 4000)
        # Each canonical expansion is mandatory: a passing receipt from the
        # old, smaller inventory is not evidence that the new cases ran.
        for name, field, value in (("assurance_numeric_oracle", "kprove_emit_tests_conformance", 7),
                                   ("warm_cold_matrix", "M05_mixed_c_objc_archive_lazy_c", 5),
                                   ("quint_replay", "quint_replay.scenario_c_legacy_migrations", 4)):
            child = json.loads(json.dumps(rows[name]["child_evidence"]))
            record = next(c for c in child["checks"] if c["id"] == field)
            record.update(expected_cases=value, actual_cases=value)
            validation = ev.validate_assurance_child(name, child, expected_sha=doc["git_sha"],
                expected_dirty=doc["dirty"], target=doc["target"], expected_digests=doc["tool_digests"],
                abi_scope="local", aq_rev=None, require_pass=True)
            self.assertFalse(validation.ok, name)
            self.assertTrue(any("default case inventory mismatch" in err for err in validation.errors), validation.errors)
        # Backwards compatibility is limited to receipts that predate both
        # parent metadata and the matrix child jobs option.
        legacy = json.loads(json.dumps(doc))
        legacy.pop("assurance_jobs")
        legacy.pop("warm_cold_matrix_jobs")
        self.assertFalse(ev.validate_evidence(legacy).ok)
        legacy_matrix = next(row for row in legacy["checks"] if row["id"] == "warm_cold_matrix")
        legacy_matrix["child_evidence"]["options"].pop("jobs")
        legacy_matrix["artifact_sha256"] = ev.receipt_digest(legacy_matrix["child_evidence"])
        self.assertTrue(ev.validate_evidence(legacy).ok)
        for field, value in (("assurance_jobs", True), ("warm_cold_matrix_jobs", 2)):
            bad = dict(doc, **{field: value})
            self.assertFalse(ev.validate_evidence(bad).ok)
        partial = dict(doc)
        partial.pop("warm_cold_matrix_jobs")
        self.assertFalse(ev.validate_evidence(partial).ok)
        nested = dict(doc, assurance_jobs=2, warm_cold_matrix_jobs=2)
        self.assertFalse(ev.validate_evidence(nested).ok)

    def test_missing_receipt_and_failed_step_keep_independent_execution(self):
        for mode in ("missing-receipt", "ordinary-failure"):
            result, gate, doc = self.run_gate(mode)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(gate["steps"]), 6)
            self.assertIn("assurance_numeric_oracle", gate["failed_steps"])
            self.assertEqual(doc["overall_status"], "fail")
            self.assertFalse(ev.validate_evidence(doc).ok)

    def test_missing_receipt_fails_before_fail_fast_decision(self):
        result, gate, doc = self.run_gate("missing-receipt", extra=["--fail-fast"])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([r["name"] for r in gate["steps"]], ["quint_manifest", "assurance_numeric_oracle"])
        step = gate["steps"][-1]
        self.assertEqual(step["status"], "fail")
        self.assertNotEqual(step["rc"], 0)
        self.assertIn("missing/invalid required child evidence", step["stderr"])
        self.assertEqual(doc["overall_status"], "fail")
        self.assertEqual(next(r for r in doc["checks"] if r["id"] == "domain_property")["status"], "skipped")

    def test_inner_timeout_cleans_owned_group_after_child_exits(self):
        import time
        result, gate, doc = self.run_gate("inner-timeout")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(gate["steps"]), 6)
        self.assertIn("assurance_numeric_oracle", gate["failed_steps"])
        # The child would have written a marker if it weren't terminated.
        time.sleep(1.6)
        self.assertFalse((self.tmp / "child.pid").exists(), "owned fixture process survived inner timeout")

    def test_timeout_keeps_independent_checks_running(self):
        result, gate, doc = self.run_gate("timeout", extra=["--assurance-timeout", "1"])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(gate["steps"]), 6)
        step = next(r for r in gate["steps"] if r["name"] == "assurance_numeric_oracle")
        self.assertTrue(step["timed_out"])
        self.assertEqual(step["rc"], 124)
        self.assertEqual(step["status"], "infrastructure_error")
        self.assertEqual(doc["overall_status"], "fail")
        self.assertIn("domain_property", [r["name"] for r in gate["steps"] if r["status"] == "pass"])

    def test_final_validator_failure_publishes_failed_receipt(self):
        result, gate, doc = self.run_gate("model-context-mismatch")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(all(row["rc"] == 0 for row in gate["steps"]))
        self.assertIn("not tied to the same spec/manifest", gate["evidence_validation_error"])
        self.assertEqual(doc["overall_status"], "fail")
        self.assertEqual(gate["evidence"]["overall_status"], "fail")
        self.assertTrue(doc["validation_errors"])
        self.assertEqual(doc, gate["evidence"])
        merged = subprocess.run([sys.executable, str(SCRIPTS / "evidence_v1.py"), "emit", "--merge", str(self.tmp / "result.json"), "--validate"], text=True, capture_output=True)
        self.assertNotEqual(merged.returncode, 0)
        record = json.loads(merged.stdout)
        self.assertEqual(record["overall_status"], "fail")
        self.assertTrue(set(doc["validation_errors"]) <= set(record["validation_errors"]))

    def test_no_cache_policy_is_forwarded_and_cached_model_run_rejected(self):
        good, gate, doc = self.run_gate(extra=["--no-cache"])
        self.assertEqual(good.returncode, 0, gate.get("evidence_validation_error"))
        for name in ("quint_manifest", "domain_property"):
            self.assertIn("--no-cache", next(r["cmd"] for r in gate["steps"] if r["name"] == name))
        self.assertEqual(doc["cache_policy"]["warm_cold_matrix"], "deliberate-warm-and-no-cache-comparison")
        bad, gate, doc = self.run_gate("cached-model", extra=["--no-cache"])
        self.assertNotEqual(bad.returncode, 0)
        row = next(r for r in doc["checks"] if r["id"] == "quint_manifest")
        self.assertEqual(row["status"], "fail")
        self.assertEqual(row["model_receipt"]["cached_runs"], 1)
        bad, gate, doc = self.run_gate("cached-model", extra=["--no-cache", "--fail-fast"])
        self.assertNotEqual(bad.returncode, 0)
        self.assertEqual([r["name"] for r in gate["steps"]], ["quint_manifest"])
        self.assertEqual(gate["steps"][0]["status"], "fail")

    def test_selected_tool_mismatch_is_not_assurance_success(self):
        result, gate, doc = self.run_gate("different-compiler")
        self.assertNotEqual(result.returncode, 0)
        row = next(r for r in doc["checks"] if r["id"] == "assurance_numeric_oracle")
        self.assertNotEqual(row["status"], "pass")
        self.assertTrue(any("digest differs" in msg for msg in row["diagnostics"]))

    def test_edit_during_run_invalidates_identity(self):
        result, gate, doc = self.run_gate("source-drift")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("input identity changed during gate", gate["evidence_validation_error"])
        self.assertFalse(ev.validate_evidence(doc).ok)

    def test_explicit_cross_repo_scope(self):
        aq = self.tmp / "reference"
        aq.mkdir()
        (aq / "README").write_text("isolated reference fixture")
        self.git_commit(aq)
        sha, dirty = ev.collect_git_metadata(aq)
        self.assertFalse(dirty)
        result, gate, doc = self.run_gate(extra=["--aq-root", str(aq), "--aq-rev", sha, "--no-cache"])
        self.assertEqual(result.returncode, 0, gate.get("evidence_validation_error"))
        self.assertEqual(doc["abi_scope"], "cross_repo")
        self.assertEqual(doc["aq_reference_rev"], sha)
        self.assertTrue(ev.validate_evidence(doc).ok)
        merged = subprocess.run([sys.executable, str(SCRIPTS / "evidence_v1.py"), "emit", "--merge", str(self.tmp / "result.json"), "--validate"], text=True, capture_output=True)
        self.assertEqual(merged.returncode, 0, merged.stderr)
        self.assertEqual(json.loads(merged.stdout), doc)

    def test_parallel_runs_independent_steps_and_reduces_in_plan_order(self):
        result, gate, doc = self.run_gate("parallel-overlap", extra=["--assurance-jobs=2"])
        self.assertEqual(result.returncode, 0, gate.get("evidence_validation_error"))
        self.assertEqual(gate["assurance_jobs"], 2)
        self.assertEqual(gate["warm_cold_matrix_jobs"], 1)
        self.assertEqual(doc["assurance_jobs"], 2)
        self.assertEqual(doc["warm_cold_matrix_jobs"], 1)
        order = ["quint_manifest", "assurance_numeric_oracle", "abi_manifest", "warm_cold_matrix", "quint_replay", "domain_property"]
        self.assertEqual([row["name"] for row in gate["steps"]], order)
        self.assertEqual(doc["required_checks"], order)
        self.assertEqual([row["id"] for row in doc["checks"]], order)
        self.assertTrue(ev.validate_evidence(doc).ok)

    def test_parallel_failure_uses_plan_order_and_runs_remaining_steps(self):
        result, gate, doc = self.run_gate("parallel-failures", extra=["--assurance-jobs", "2"])
        # The matrix (51) fails first in wall-clock time, but the numeric
        # oracle (41) precedes it in the canonical plan.
        self.assertEqual(result.returncode, 41)
        self.assertEqual(gate["failed_steps"], ["assurance_numeric_oracle", "warm_cold_matrix"])
        self.assertEqual(len(gate["steps"]), 6)
        self.assertEqual(doc["overall_status"], "fail")
        self.assertTrue(any(row["name"] == "domain_property" and row["status"] == "pass" for row in gate["steps"]))

    def test_parallel_timeouts_clean_groups(self):
        import time
        result, gate, doc = self.run_gate("parallel-timeouts", extra=["--assurance-jobs=2", "--assurance-timeout=1"])
        self.assertEqual(result.returncode, 124)
        self.assertEqual(len(gate["steps"]), 6)
        for name in ("assurance_numeric_oracle", "warm_cold_matrix"):
            step = next(row for row in gate["steps"] if row["name"] == name)
            self.assertTrue(step["timed_out"])
            self.assertEqual(step["status"], "infrastructure_error")
        self.assertEqual(doc["overall_status"], "fail")
        self.assertTrue(any(row["name"] == "domain_property" and row["status"] == "pass" for row in gate["steps"]))
        time.sleep(1.6)
        self.assertFalse(list(self.tmp.glob("child.pid.*.survived")))

    def test_parallel_cancellation_cleans_nested_children_without_publishing(self):
        import signal
        import time
        for signum in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signum=signum):
                for marker in self.tmp.glob("child.pid.*"):
                    marker.unlink()
                output = self.tmp / "interrupted.json"
                env = dict(self.env, FIXTURE_MODE="parallel-signal")
                # The unrelated process must remain outside both gate-owned groups.
                unrelated = self.tmp / "unrelated.marker"
                control = subprocess.Popen([sys.executable, "-c", "import time, pathlib, sys; time.sleep(.3); pathlib.Path(sys.argv[1]).write_text('alive')", str(unrelated)], start_new_session=True)
                proc = subprocess.Popen(["bash", str(self.root / "scripts/lang-gate.sh"), "--assurance", "--assurance-jobs=2", "--require-clean", "--evidence-out", str(output), "--json"], cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
                names = ("assurance_numeric_oracle", "warm_cold_matrix")
                ready = [Path(self.env["FIXTURE_CHILD_PID_FILE"] + "." + name) for name in names]
                try:
                    deadline = time.monotonic() + 6
                    while not all(marker.exists() for marker in ready) and time.monotonic() < deadline:
                        if proc.poll() is not None:
                            self.fail(f"gate exited before simultaneous launch: {proc.communicate()}")
                        time.sleep(.02)
                    self.assertTrue(all(marker.exists() for marker in ready))
                    proc.send_signal(signum)
                    out, err = proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, 128 + signum, out + err)
                    self.assertFalse(output.exists(), "interrupted gate published evidence")
                    self.assertTrue(all(Path(str(marker) + ".cleaned").exists() for marker in ready))
                    self.assertEqual(control.wait(timeout=3), 0)
                    self.assertEqual(unrelated.read_text(), "alive")
                    time.sleep(2.1)
                    self.assertFalse(list(self.tmp.glob("child.pid.*.survived")))
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.communicate(timeout=10)
                    if control.poll() is None:
                        control.terminate()
                        control.wait(timeout=3)

    def test_parallel_rejects_missing_receipts_and_source_tool_drift(self):
        for mode, error in (("missing-receipt", "assurance_numeric_oracle"), ("different-compiler", "assurance_numeric_oracle"), ("source-drift", "input identity changed during gate: source")):
            with self.subTest(mode=mode):
                result, gate, doc = self.run_gate(mode, extra=["--assurance-jobs=2"])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(doc["overall_status"], "fail")
                self.assertEqual(len(gate["steps"]), 6)
                if mode == "source-drift":
                    self.assertIn(error, gate["evidence_validation_error"])
                else:
                    self.assertIn(error, gate["failed_steps"])

    def test_parallel_rejects_actual_tool_mutation(self):
        result, gate, doc = self.run_gate("tool-drift", extra=["--assurance-jobs=2"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("input identity changed during gate: tools", gate["evidence_validation_error"])
        self.assertEqual(doc["overall_status"], "fail")

    def test_matrix_job_settings_are_forwarded_and_receipt_bound(self):
        self.env["WARM_COLD_MATRIX_JOBS"] = "4"
        result, gate, doc = self.run_gate()
        self.assertEqual(result.returncode, 0, gate.get("evidence_validation_error"))
        self.assertEqual(doc["assurance_jobs"], 1)
        self.assertEqual(doc["warm_cold_matrix_jobs"], 4)
        child = next(row for row in doc["checks"] if row["id"] == "warm_cold_matrix")["child_evidence"]
        self.assertEqual(child["options"]["jobs"], 4)
        self.assertTrue(ev.validate_evidence(doc).ok)
        # A successful child with the wrong actual job count may not pass,
        # and fail-fast must stop before subsequent independent checks.
        bad, gate, doc = self.run_gate("matrix-job-mismatch", extra=["--fail-fast"])
        self.assertNotEqual(bad.returncode, 0)
        self.assertEqual(len(gate["steps"]), 4)
        self.assertEqual(gate["steps"][-1]["status"], "fail")
        self.assertIn("matrix receipt job count differs", gate["steps"][-1]["stderr"])
        self.assertEqual(doc["overall_status"], "fail")

    def test_parallel_no_cache_and_model_context_fail_closed(self):
        good, gate, doc = self.run_gate(extra=["--assurance-jobs=2", "--no-cache"])
        self.assertEqual(good.returncode, 0, gate.get("evidence_validation_error"))
        for name in ("quint_manifest", "domain_property"):
            self.assertIn("--no-cache", next(row["cmd"] for row in gate["steps"] if row["name"] == name))
        for mode, extra in (("cached-model", ["--no-cache"]), ("model-context-mismatch", [])):
            bad, gate, doc = self.run_gate(mode, extra=["--assurance-jobs=2", *extra])
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(len(gate["steps"]), 6)
            self.assertEqual(doc["overall_status"], "fail")
            self.assertFalse(ev.validate_evidence(doc).ok)

    def test_lost_group_leader_is_never_signalled(self):
        from unittest import mock
        source = (SCRIPTS / "lang-gate.sh").read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        namespace = {"__name__": "assurance_step_unit"}
        exec(compile(source, "lang-gate.sh", "exec"), namespace)
        # A mocked already-reaped child must fail closed without a group kill;
        # the numeric PID could now belong to an entirely unrelated process.
        with mock.patch.object(subprocess, "Popen", return_value=mock.Mock(pid=1234)), \
             mock.patch.object(os, "waitid", side_effect=ChildProcessError("fixture")), \
             mock.patch.object(os, "killpg") as kill:
            with self.assertRaisesRegex(OSError, "lost owned assurance child"):
                namespace["run_assurance_step"](["unused"], str(self.root), self.env, 1)
            kill.assert_not_called()

    def test_parallel_flag_scope_and_nested_budget(self):
        cmd = ["bash", str(self.root / "scripts/lang-gate.sh"), "--json", "--dry-run"]
        bad_options = [(["--fast", "--assurance-jobs=2"], self.env),
                       (["--assurance", "--fail-fast", "--assurance-jobs=2"], self.env),
                       (["--assurance", "--assurance-jobs=3"], self.env),
                       (["--assurance", "--assurance-jobs=2"], dict(self.env, WARM_COLD_MATRIX_JOBS="2")),
                       (["--assurance"], dict(self.env, WARM_COLD_MATRIX_JOBS="5"))]
        for args, env in bad_options:
            result = subprocess.run(cmd + args, cwd=self.root, env=env, text=True, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        good = subprocess.run(cmd + ["--assurance", "--assurance-jobs=1"], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=5)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(json.loads(good.stdout)["assurance_jobs"], 1)
        self.assertEqual(json.loads(good.stdout)["warm_cold_matrix_jobs"], 1)
        fast = subprocess.run(cmd + ["--fast"], cwd=self.root, env=dict(self.env, WARM_COLD_MATRIX_JOBS="ignored"), text=True, capture_output=True, timeout=5)
        self.assertEqual(fast.returncode, 0, fast.stdout + fast.stderr)
        self.assertNotIn("assurance_jobs", json.loads(fast.stdout))
        self.assertNotIn("warm_cold_matrix_jobs", json.loads(fast.stdout))


if __name__ == "__main__":
    unittest.main()
