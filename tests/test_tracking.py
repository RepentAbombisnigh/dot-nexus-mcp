import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from storage import NexusStorage

with patch("storage.NexusStorage"):
    import server


class TrackingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = NexusStorage(Path(tmp.name)/"db", Path(tmp.name)/"files")
        self.enterContext(patch.object(server, "store", self.db))
        self.enterContext(patch.object(server, "dot_presence", dict(last_seen=None, active_polls=0)))
        self.c = TestClient(server.app, base_url="http://localhost")
        self.db.create_tasks([{"prompt": "review", "is_leader": True}])
        self.leader = self.tool("poll_tasks", {"threadId": "leader-ID"}, wait_seconds=0)["new_tasks"][0]["task_id"]

    def tool(self, method, meta=None, **args):
        response = self.c.post("/dot/mcp", json={"jsonrpc":"2.0", "method":"tools/call", "id": 1,
            "params":{"name":method, "_meta":meta, "arguments":args}}).json()["result"]
        self.assertFalse(response["isError"], response)
        return json.loads(response["content"][0]["text"])

    def report(self, meta=None, key="update", **kwargs):
        return self.tool("report_progress", meta, task_id=self.leader, message="working",
                         idempotency_key=key, **kwargs)

    def test_identity_and_idempotency(self):
        for i, meta in enumerate([{"threadId":"leader-ID"}, {"openai/session":"abc","turnId":"1"},
                                  {"openai/subject":"xyz"}, {"x-codex-turn-metadata":"malformed"}]):
            self.assertEqual(self.report(meta, str(i))["task_id"], self.leader)
        meta = {"x-codex-turn-metadata":json.dumps({"thread_id":"worker-A", "turn_id":"turn-A"})}
        first = self.report(meta, worker_name="Research")["task_id"]
        self.assertNotEqual(first, self.leader)
        retry = self.report({"threadId":"worker-A", "turnId":"turn-B"})
        self.assertEqual(first, retry["task_id"])
        self.assertTrue(retry["deduplicated"])
        second = self.report({"threadId":"worker-B"})["task_id"]
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.db.active_workers(self.leader)), 2)
        row = self.db.get_task(first)
        self.assertEqual(row["identity_source"], "thread")
        self.assertNotIn("worker-A", json.dumps(row))
        self.assertEqual(row["events"][0]["worker_id"], row["worker_id"])
        self.assertEqual(self.c.get("/api/status").json()["identity_source"], "thread")
        self.assertEqual(self.tool("reply_to_app", meta, task_id=self.leader, final_answer="ok")["task_id"], first)
        self.assertEqual(self.db.get_task(self.leader)["status"], "running")

    def test_explicit_registration_and_first_write(self):
        args = dict(leader_id=self.leader, worker_id="run", name="reviewer", assignment="review")
        tid = self.tool("register_worker", **args)["task_id"]
        meta = {"threadId":"other"}
        self.tool("report_progress", meta, task_id=tid, message="reading", idempotency_key="first")
        self.assertEqual(self.report(meta)["task_id"], tid)
        self.assertEqual(self.report(worker_id="run")["task_id"], tid)
        for tool, extra in [("ask_followup", dict(question="Why?", idempotency_key="q")),
                            ("upload_artifact", dict(filename="f", content_base64="YWJj")),
                            ("reply_to_app", dict(final_answer="ok")),
                            ("cancel_request", dict(reason="stop"))]:
            result = self.tool(tool, task_id=self.leader, worker_id=tool, **extra)
            self.assertNotEqual(result["task_id"], self.leader)
            self.assertEqual(self.db.get_task(result["task_id"])["worker_id"], tool)

    def test_stall_recovery_and_timeout(self):
        roster = [{"worker_id":"new","name":"analyst","assignment":"check"}]
        tid = self.report(assigned_workers=roster)["assigned_workers"][0]["task_id"]
        self.assertIsNone(self.db.get_task(tid)["last_activity_at"])
        start = self.db.get_task(tid)["created_at"]
        with patch("storage.time.time", return_value=start+181):
            self.tool("check_controls", task_id=tid)
            self.db.add_event(tid, "supplement", {"instruction":"hello"})
            self.assertEqual(self.db.mark_stalled(180)[0]["task_id"], tid)
            self.assertEqual(self.db.mark_stalled(180), [])
            self.assertEqual(self.tool("check_controls", task_id=self.leader)["stalled_workers"][0]["task_id"], tid)
            self.assertEqual(self.tool("reply_to_app", task_id=self.leader, final_answer="done")["status"],
                             "workers_still_active")
            self.report(worker_id="new")
            self.assertEqual(self.db.get_task(tid)["status"], "running")
            self.assertFalse(self.db.stalled_workers(self.leader))
        with patch("storage.time.time", return_value=start+370):
            self.report(worker_id="new")
            self.assertEqual(self.db.mark_stalled(180)[0]["task_id"], tid)
        with patch("storage.time.time", return_value=start+782):
            self.assertIn(tid, self.db.recover_stuck_tasks(600))
            self.assertEqual(self.db.get_task(tid)["status"], "timed_out")
            self.assertFalse(self.db.active_workers(self.leader))

    def test_waiting_exempt_and_answer_restarts_grace_period(self):
        tid = self.tool("ask_followup", task_id=self.leader, worker_id="one",
                        question="ok?", idempotency_key="q")["task_id"]
        start = self.db.get_task(tid)["created_at"]
        with patch("storage.time.time", return_value=start+700):
            self.assertEqual(self.db.mark_stalled(180), [])
            self.c.post(f"/api/tasks/{tid}/answer", json={"text":"yes"}).raise_for_status()
            self.assertEqual(self.db.mark_stalled(180), [])
            self.assertNotIn(tid, self.db.recover_stuck_tasks(600))

    def test_dedicated_worker_id_and_session_only(self):
        self.db.create_tasks([{"prompt":"next","is_leader": True}])
        root = self.tool("poll_tasks", {"openai/session":"same"}, wait_seconds=0)["new_tasks"][0]["task_id"]
        tid = self.tool("report_progress", {"openai/session":"same","workerId":"native"},
                        task_id=root, message="start", idempotency_key="a")["task_id"]
        self.assertNotEqual(tid, root)
        self.assertEqual(self.db.get_task(tid)["identity_source"], "workerId")
        self.assertEqual(self.db.get_task(tid)["parent_task_id"], root)
        self.assertEqual(self.db.active_workers(self.leader), [])

    def test_migrate_previous_database(self):
        from contextlib import closing
        tid = self.report(worker_id="existing")["task_id"]
        with closing(self.db._conn()) as conn, conn:
            conn.execute("DROP INDEX idx_worker_watch")
            for col in ("caller_ref", "watch_from", "last_activity_at", "recovery_state"):
                conn.execute(f"ALTER TABLE tasks DROP COLUMN {col}")
        migrated = NexusStorage(self.db.db_path, self.db.artifact_root)
        task = migrated.get_task(tid)
        self.assertEqual(task["last_activity_at"], task["events"][0]["created_at"])
        self.assertEqual(task["parent_task_id"], self.leader)
        self.assertEqual(task["watch_from"], task["updated_at"])

    def test_missing_worker_id_gets_a_hint(self):
        # Neither an ID nor caller metadata: credited to the leader, but no longer silently.
        lost = self.report()
        self.assertEqual(lost["task_id"], self.leader)
        self.assertIn("worker_id", lost["worker_id_hint"])
        # Following the hint with the same idempotency key registers the worker.
        fixed = self.report(worker_id="w1")
        self.assertNotEqual(fixed["task_id"], self.leader)
        self.assertFalse(fixed["deduplicated"])
        self.assertNotIn("worker_id_hint", fixed)
        again = self.tool("report_progress", task_id=fixed["task_id"], message="more", idempotency_key="2")
        self.assertNotIn("worker_id_hint", again)
        # A final answer sent to the leader by mistake is held and explained.
        held = self.tool("reply_to_app", task_id=self.leader, final_answer="mine")
        self.assertEqual(held["status"], "workers_still_active")
        self.assertIn("worker_id_hint", held)

    def test_no_hint_when_the_writer_is_known(self):
        self.assertNotIn("worker_id_hint", self.report({"threadId":"leader-ID"}))
        self.assertNotIn("worker_id_hint", self.report({"threadId":"worker-ID"}))
        roster = [{"worker_id":"r","name":"r","assignment":"r"}]
        self.assertNotIn("worker_id_hint", self.report(key="roster", assigned_workers=roster))
        self.assertIn("worker_id_hint", self.report({"openai/session":"shared"}, "session"))
        self.db.create_tasks([{"prompt":"solo"}])
        solo = self.tool("poll_tasks", wait_seconds=0)["new_tasks"][0]["task_id"]
        self.assertNotIn("worker_id_hint", self.tool("report_progress", task_id=solo, message="x", idempotency_key="x"))

    def test_caller_sources(self):
        self.assertEqual(server.caller_identity({}, {"x-codex-turn-metadata":'{"thread_id":"t"}'}), ("thread","t"))
        self.assertEqual(server.caller_identity({"openai/agentId":"a"}, {}), ("openai/agentId","a"))
        self.assertIsNone(server.caller_identity({"openai/session":"s","turnId":"t","threadId":42}, {}))

    def test_timeout_takeover_survives_restart_and_prevents_early_completion(self):
        tid = self.report(worker_id="research")["task_id"]
        stamp = self.db.get_task(tid)["created_at"]
        with patch("storage.time.time", return_value=stamp+601):
            alerts = []
            self.assertEqual(self.db.recover_stuck_tasks(600, alerts), [tid])
            self.assertEqual(alerts[0]["parent_task_id"], self.leader)
            self.assertEqual(self.db.get_task(self.leader)["status"], "running")
        restarted = NexusStorage(self.db.db_path, self.db.artifact_root)
        with patch.object(server, "store", restarted):
            alert = self.tool("poll_tasks", wait_seconds=0)["control_events"][0]
            self.assertEqual(alert["event_type"], "worker_recovery")
            self.assertEqual(alert["payload"]["worker_task_id"], tid)
            self.assertIn("recovery_policy", alert)
            self.assertFalse(self.tool("poll_tasks", wait_seconds=0)["control_events"])
            remaining = self.tool("check_controls", task_id=self.leader)["worker_recoveries"]
            self.assertEqual(remaining[0]["last_report"], "working")
            self.assertEqual(remaining[0]["recovery_state"], "takeover")
            self.assertEqual(self.tool("reply_to_app", task_id=self.leader, final_answer="early")["status"],
                             "recovery_required")
            args = dict(leader_id=self.leader, worker_task_id=tid, summary="Completed the remaining review")
            self.assertEqual(self.tool("resolve_worker_recovery", **args)["action"], "resolved")
            self.assertTrue(self.tool("resolve_worker_recovery", **args)["deduplicated"])
            self.assertTrue(self.tool("reply_to_app", task_id=self.leader, final_answer="done")["ok"])
            events = self.db.get_task(self.leader)["events"]
            self.assertEqual(sum(e["event_type"]=="recovery_result" for e in events), 1)

    def test_resumed_or_cancelled_worker_drops_stale_notice(self):
        tid = self.report(worker_id="paused")["task_id"]
        self.db.mark_stalled(0)
        self.report(worker_id="paused", key="resumed")
        self.assertEqual(self.db.get_task(self.leader)["events"][-1]["event_type"], "worker_resumed")
        self.assertFalse(self.tool("poll_tasks", wait_seconds=0)["control_events"])
        self.assertFalse(self.db.pending_recoveries(self.leader))
        self.db.mark_stalled(0)
        self.tool("cancel_request", task_id=tid, reason="user stopped")
        self.assertFalse(self.tool("check_controls", task_id=self.leader)["control_events"])
        self.assertFalse(self.db.pending_recoveries(self.leader))

    def test_one_replacement_and_no_retry_loop(self):
        tid = self.report(worker_id="first")["task_id"]
        self.db.recover_stuck_tasks(0)
        replacement = self.report(worker_id="replacement")["task_id"]
        outcome = self.tool("resolve_worker_recovery", leader_id=self.leader, worker_task_id=tid,
                            replacement_task_id=replacement, summary="Assigned unfinished checks")
        self.assertEqual(outcome["action"], "reassigned")
        self.assertEqual(self.db.get_task(tid)["superseded_by"], replacement)
        self.assertFalse(self.tool("poll_tasks", wait_seconds=0)["control_events"])
        self.assertEqual(self.db.recover_stuck_tasks(0), [replacement])
        pending = self.db.pending_recoveries(self.leader)
        self.assertFalse(pending[0]["can_reassign"])
        third = self.report(worker_id="third")["task_id"]
        with self.assertRaises(ValueError):
            self.db.resolve_recovery(self.leader, replacement, "retry again", third)
        with self.assertRaises(ValueError):
            self.db.resolve_recovery("another-leader", replacement, "wrong team")
        self.db.set_task_status(self.leader, "cancelled")
        self.assertFalse(self.db.pending_recoveries(self.leader))
        self.assertFalse(self.tool("poll_tasks", wait_seconds=0)["control_events"])
