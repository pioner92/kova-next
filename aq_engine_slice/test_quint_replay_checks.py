#!/usr/bin/env python3
"""Offline regression tests for the executable Quint replay's own checker.

These do not open sockets or run the engine. The model export and real daemon
conformance are separate checks in the required replay suite.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

import test_quint_replay as replay


def journal(seq, event, payload):
    return {"seq": seq, "event_type": event, "payload_json": json.dumps(payload), "created_at_ms": seq}


def snapshot():
    q = dict(id="q1", seq=1, agent_id="a1-real", source_id="s1", text="sample", delivery="queue",
             priority=0, status="running", turn_id="t1", created_at_ms=1, started_at_ms=2, finished_at_ms=None,
             retry_count=0, retry_after_ms=0, last_error="")
    t = dict(id="t1", agent_id=q["agent_id"], source_id=q["source_id"], queue_item_id=q["id"], state="running",
             project_id="p1", execution_id="e1", prompt="sample", command_redacted="mock", cwd_rel="work",
             started_at_ms=2, finished_at_ms=None, assistant_text="", summary="", input_tokens=0, output_tokens=0,
             cost_cents=0, spend_units=0, spend_partial=False, budget_cents=0)
    enqueued = dict(q, status="queued", turn_id=None, started_at_ms=None)
    return {"queue": [q], "turns": [t], "journal": [journal(1, "queue_enqueued", enqueued), journal(2, "turn_started", t)]}


def completed():
    snap = snapshot()
    snap["queue"][0].update(status="completed", finished_at_ms=3)
    # Mutable output/usage changed AFTER the historical turn_started snapshot.
    # SQLite stores a Boolean as INTEGER; the journal wire representation is bool.
    snap["turns"][0].update(state="completed", finished_at_ms=3, assistant_text="result text",
                            summary="finished work", input_tokens=12, output_tokens=7, cost_cents=1,
                            spend_units=123, spend_partial=1, budget_cents=100)
    snap["journal"].append(journal(3, "turn_finished", dict(snap["turns"][0], spend_partial=True)))
    return snap


def events(snap):
    return [{"id": row["seq"], "event": row["event_type"], "data": row["payload_json"]} for row in snap["journal"]]


class CheckerTests(unittest.TestCase):
    def test_running_and_completed_consistent_snapshots(self):
        for snap in (snapshot(), completed()):
            replay.check_all_quint_invariants(snap, events(snap), require_sse_caught_up=True)

    def test_terminal_payload_matches_all_mutable_fields(self):
        # A self-consistent corrupted journal + SSE stream must still disagree
        # with the actual persisted terminal result, not pass as equivalent.
        bad_values = {"assistant_text": "wrong text", "summary": "wrong summary",
                      "input_tokens": 13, "output_tokens": 8, "cost_cents": 2,
                      "spend_units": 124, "spend_partial": False, "budget_cents": 101}
        for field, value in bad_values.items():
            with self.subTest(field=field):
                snap = completed()
                row = snap["journal"][-1]
                row["payload_json"] = json.dumps(dict(json.loads(row["payload_json"]), **{field: value}))
                with self.assertRaisesRegex(AssertionError, f"terminal {field} mismatch"):
                    replay.check_all_quint_invariants(snap, events(snap), require_sse_caught_up=True)

    def test_terminal_payload_preserves_wire_types(self):
        # Python equates True/1 and 12.0/12. Those are different JSON wire types.
        for field, value in (("spend_partial", 1), ("cost_cents", True), ("input_tokens", 12.0)):
            with self.subTest(field=field):
                snap = completed()
                row = snap["journal"][-1]
                row["payload_json"] = json.dumps(dict(json.loads(row["payload_json"]), **{field: value}))
                with self.assertRaisesRegex(AssertionError, f"terminal {field} mismatch"):
                    replay.check_all_quint_invariants(snap)
                snap = completed()
                sse = events(snap)
                sse[-1]["data"] = json.dumps(dict(json.loads(sse[-1]["data"]), **{field: value}))
                with self.assertRaisesRegex(AssertionError, "terminal payload type mismatch"):
                    replay.check_all_quint_invariants(snap, sse, require_sse_caught_up=True)

    def test_linked_lifecycle_inconsistent(self):
        snap = snapshot()
        snap["queue"][0]["status"] = "completed"
        with self.assertRaisesRegex(AssertionError, "lifecycle mismatch"):
            replay.check_all_quint_invariants(snap)

    def test_running_queue_missing_turn(self):
        snap = snapshot()
        snap["turns"].clear()
        snap["journal"].pop()
        with self.assertRaisesRegex(AssertionError, "references absent/mismatched turn"):
            replay.check_all_quint_invariants(snap)

    def test_journal_owner_mismatch(self):
        snap = snapshot()
        row = snap["journal"][0]
        row["payload_json"] = json.dumps(dict(json.loads(row["payload_json"]), agent_id="wrong"))
        with self.assertRaisesRegex(AssertionError, "owner mismatch"):
            replay.check_all_quint_invariants(snap)

    def test_live_sse_payload_mismatch_and_malformed_journal(self):
        snap = snapshot()
        sse = events(snap)
        sse[0]["data"] = json.dumps(dict(json.loads(sse[0]["data"]), text="different"))
        with self.assertRaisesRegex(AssertionError, "payload mismatch"):
            replay.check_all_quint_invariants(snap, sse, require_sse_caught_up=True)
        snap["journal"][0]["payload_json"] = "{invalid"
        with self.assertRaisesRegex(AssertionError, "malformed JSON"):
            replay.check_all_quint_invariants(snap)

    def test_wrong_immutable_payload_and_latest_transition(self):
        snap = snapshot()
        enq = snap["journal"][0]
        enq["payload_json"] = json.dumps(dict(json.loads(enq["payload_json"]), text="incorrect"))
        with self.assertRaisesRegex(AssertionError, "immutable text mismatch"):
            replay.check_all_quint_invariants(snap)
        snap = snapshot()
        q = snap["queue"][0]
        q.update(status="queued", turn_id=None, started_at_ms=None)
        snap["turns"].clear()
        snap["journal"].pop()
        snap["journal"].append(journal(2, "queue_cancelled", dict(q, status="cancelled")))
        with self.assertRaisesRegex(AssertionError, "latest event queue_cancelled"):
            replay.check_all_quint_invariants(snap)

    def test_paused_item_start_requires_prior_resume(self):
        snap = snapshot()
        start = snap["journal"].pop()
        q = snap["queue"][0]
        pause = dict(q, queue_id="q1", status="paused", turn_id=None, started_at_ms=None)
        snap["journal"].append(journal(2, "queue_paused", pause))
        start["seq"] = 3
        snap["journal"].append(start)
        with self.assertRaisesRegex(AssertionError, "without explicit resume"):
            replay.check_all_quint_invariants(snap)

    def test_legacy_exemption_is_only_for_named_terminal_turn(self):
        snap = completed()
        snap["journal"].pop()
        with self.assertRaises(AssertionError):
            replay.check_all_quint_invariants(snap, legacy_terminal_turn_ids=frozenset({"different-id"}))
        replay.check_all_quint_invariants(snap, legacy_terminal_turn_ids=frozenset({"t1"}))

    def test_present_legacy_terminal_event_is_not_exempt_from_parity(self):
        snap = completed()
        row = snap["journal"][-1]
        payload = json.loads(row["payload_json"])
        row["payload_json"] = json.dumps(dict(payload, summary="wrong summary"))
        with self.assertRaisesRegex(AssertionError, "terminal summary mismatch"):
            replay.check_all_quint_invariants(snap, legacy_terminal_turn_ids=frozenset({"t1"}))
        del payload["summary"]
        row["payload_json"] = json.dumps(payload)
        with self.assertRaisesRegex(AssertionError, "missing fields.*summary"):
            replay.check_all_quint_invariants(snap, legacy_terminal_turn_ids=frozenset({"t1"}))

    def test_preexisting_paused_row_marker_exception_is_narrow(self):
        snap = snapshot()
        q = snap["queue"][0]
        q.update(status="paused", turn_id=None, started_at_ms=None)
        snap["turns"].clear()
        snap["journal"].pop()
        with self.assertRaisesRegex(AssertionError, "missing/latest queue_paused"):
            replay.check_all_quint_invariants(snap, legacy_paused_queue_ids=frozenset({"unrelated"}))
        replay.check_all_quint_invariants(snap, legacy_paused_queue_ids=frozenset({"q1"}))
        # A newer event is still checked, even if the original row had no
        # historical pause event (the post-paused migration marker case).
        snap["journal"].append(journal(2, "queue_resumed", dict(q, status="queued", queue_id="q1")))
        with self.assertRaisesRegex(AssertionError, "missing/latest queue_paused"):
            replay.check_all_quint_invariants(snap, legacy_paused_queue_ids=frozenset({"q1"}))

    def test_seed_terminal_event_preserves_full_payload_and_sequence(self):
        snap = completed()
        row = snap["turns"][0]
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE turns (" + ", ".join(row.keys()) + ")")
            conn.execute("INSERT INTO turns VALUES (" + ", ".join("?" for _ in row) + ")", tuple(row.values()))
            conn.execute("CREATE TABLE journal_events (seq INTEGER, event_type TEXT, payload_json TEXT, created_at_ms INTEGER)")
            conn.execute("INSERT INTO journal_events VALUES (3, 'turn_finished', ?, 3)", (json.dumps({"id": "t1"}),))
            replay.seed_complete_terminal_event(conn, 3, "t1")
            seq, kind, payload, timestamp = conn.execute("SELECT * FROM journal_events").fetchone()
            self.assertEqual((seq, kind, timestamp), (3, "turn_finished", 3))
            self.assertEqual(json.loads(payload), dict(row, spend_partial=True))
            self.assertIs(json.loads(payload)["spend_partial"], True)
            snap["journal"][-1]["payload_json"] = payload
            replay.check_all_quint_invariants(snap)
        finally:
            conn.close()

    def test_snapshot_uses_one_read_transaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "fixture.db"
            writer = sqlite3.connect(file)
            try:
                writer.executescript("""
                    PRAGMA journal_mode=WAL;
                    CREATE TABLE agent_queue (seq INTEGER,status TEXT);
                    CREATE TABLE turns (id TEXT,started_at_ms INTEGER,state TEXT);
                    CREATE TABLE journal_events (seq INTEGER,event_type TEXT,payload_json TEXT,created_at_ms INTEGER);
                    CREATE TABLE schema_meta (key TEXT,value TEXT);
                    INSERT INTO agent_queue VALUES (1,'running');
                    INSERT INTO turns VALUES ('t1',0,'running');
                """)
                original_connect = sqlite3.connect
                class ConnectionProxy:
                    def __init__(self, real):
                        self.real = real
                    @property
                    def row_factory(self):
                        return self.real.row_factory
                    @row_factory.setter
                    def row_factory(self, value):
                        self.real.row_factory = value
                    def __getattr__(self, attr):
                        return getattr(self.real, attr)
                    def execute(self, query, *args):
                        cursor = self.real.execute(query, *args)
                        if query.startswith("SELECT * FROM agent_queue"):
                            writer.executescript("BEGIN; UPDATE agent_queue SET status='completed'; UPDATE turns SET state='completed'; COMMIT;")
                        return cursor
                with mock.patch.object(sqlite3, "connect", side_effect=lambda *a, **k: ConnectionProxy(original_connect(*a, **k))):
                    snap = replay.query_sqlite_snapshot(file)
                self.assertEqual(snap["queue"][0]["status"], "running")
                self.assertEqual(snap["turns"][0]["state"], "running")
                self.assertEqual(writer.execute("SELECT state FROM turns").fetchone()[0], "completed")
            finally:
                writer.close()

    def test_checkpoint_inventory_is_independent(self):
        self.assertEqual(replay.validate_checkpoint_inventory({"invariant_evaluations": 4}, 4), (4, 4))
        for result in ({"invariant_evaluations": 3}, {"expected_invariant_evaluations": 2, "invariant_evaluations": 2},
                       {"expected_invariant_evaluations": 5, "invariant_evaluations": 4}):
            with self.assertRaises(AssertionError):
                replay.validate_checkpoint_inventory(result, 4)

    def test_model_projection_uses_expected_state_and_stable_ids(self):
        snap = snapshot()
        model = {"queue": {1: {"agent": "a1", "source_id": "s1", "status": "running", "retry_count": 0}},
                 "turns": {1: {"agent": "a1", "source_id": "s1", "state": "running", "queue_item_id": 1}},
                 "journal": [{"kind": "queue_enqueued", "item_id": 1, "agent": "a1"},
                             {"kind": "turn_started", "item_id": 1, "agent": "a1"}], "retry_timers": set()}
        qmap, tmap = replay.compare_model_projection(snap, model, {"a1": "a1-real"}, {}, {})
        self.assertEqual((qmap, tmap), ({1: "q1"}, {1: "t1"}))
        with self.assertRaisesRegex(AssertionError, "remapped"):
            replay.compare_model_projection(snap, model, {"a1": "a1-real"}, {1: "other"}, {})
        tampered = copy.deepcopy(model)
        tampered["queue"][1]["status"] = "paused"
        with self.assertRaisesRegex(AssertionError, "model queue"):
            replay.compare_model_projection(snap, tampered, {"a1": "a1-real"}, qmap, tmap)
        tampered = copy.deepcopy(model)
        tampered["journal"].reverse()
        with self.assertRaisesRegex(AssertionError, "lifecycle journal differs"):
            replay.compare_model_projection(snap, tampered, {"a1": "a1-real"}, qmap, tmap)

    def test_itf_decode_and_inventory(self):
        self.assertEqual(replay.decode_itf({"#map": [[{"#bigint": "1"}, {"#set": ["s1"]}]]}), {1: {"s1"}})
        with self.assertRaises(AssertionError):
            replay.decode_itf({"#map": [[1, "a"], [1, "b"]]})
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "trace.itf.json"
            p.write_text(json.dumps({"vars": ["s", "replay_index", "replay_action"], "states": []}))
            with self.assertRaisesRegex(AssertionError, "incomplete Quint export"):
                replay.load_model_trace(p)


if __name__ == "__main__":
    unittest.main()
