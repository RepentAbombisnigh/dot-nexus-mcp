import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from storage import NexusStorage

# Import the app without opening or migrating the user's working database.
with patch("storage.NexusStorage"):
    import server


class TeamTests(unittest.TestCase):
    def test_orchestration(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = NexusStorage(Path(tmp) / "test.db", Path(tmp) / "files")
            with patch.object(server, "store", db):
                self.run_team(db)

    def run_team(self, db):
        c = TestClient(server.app, base_url="http://localhost")

        def tool(method, **args):
            result = c.post("/dot/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": method, "arguments": args}}).json()["result"]
            self.assertFalse(result["isError"], result)
            return json.loads(result["content"][0]["text"])

        with patch.object(server, "PORT", 18765), patch.object(server, "HOST", "127.0.0.1"):
            self.assertEqual(tool("get_current_user")["dashboard_url"], "http://127.0.0.1:18765/")
        c.post("/api/tasks/dispatch", json={"tasks": [
            {"prompt": "research", "is_leader": True, "reasoning_effort": "persistent"}]}).raise_for_status()
        leader = tool("poll_tasks", wait_seconds=0)["new_tasks"][0]
        self.assertIn("orchestration", leader)
        self.assertEqual(leader["reasoning_effort"], "persistent")
        root = leader["task_id"]
        self.assertEqual(leader["chat_sync"], "silent")
        self.assertIn("Do not mirror", leader["chat_instruction"])
        path = f"/api/tasks/{root}/chat-sync"
        self.assertEqual(c.post(path, json={"chat_sync": "invalid"}).status_code, 422)
        c.post(path, json={"chat_sync": "summary"}).raise_for_status()

        def spawn(key):
            return tool("register_worker", leader_id=root, worker_id=key, name="analyst", assignment="check")["task_id"]

        w = spawn("one")
        self.assertEqual(w, spawn("one"))
        self.assertEqual(tool("check_controls", task_id=w)["chat_sync"], "summary")
        self.assertEqual(c.post(f"/api/tasks/{w}/chat-sync", json={"chat_sync":"full"}).status_code, 409)
        c.post(path, json={"chat_sync": "full"}).raise_for_status()
        self.assertEqual(tool("get_task", task_id=w)["chat_sync"], "full")
        self.assertFalse(tool("poll_tasks", wait_seconds=0)["new_tasks"])
        for mode in ("queued", "immediate", "queued"):
            c.post(f"/api/tasks/{w}/supplement", json={"text": mode, "mode": mode}).raise_for_status()
        events = tool("report_progress", task_id=root, message="checking", idempotency_key="k")["control_events"]
        self.assertEqual(events[0]["chat_sync"], "full")
        self.assertEqual([e["payload"]["mode"] for e in events], ["immediate"])
        self.assertFalse(tool("check_controls", task_id=root)["control_events"])
        events = tool("check_controls", task_id=root, step_complete=True)["control_events"]
        self.assertEqual(len(events), 2)
        self.assertLess(events[0]["event_id"], events[1]["event_id"])
        c.post(f"/api/tasks/{w}/supplement", json={"text": "wait"}).raise_for_status()
        self.assertFalse(tool("reply_to_app", task_id=w, final_answer="early")["ok"])
        self.assertTrue(tool("reply_to_app", task_id=w, final_answer="done")["ok"])
        c.post(path, json={"chat_sync": "silent"}).raise_for_status()
        second = spawn("two")
        self.assertEqual(db.chat_mode(second), "silent")
        self.assertEqual(db.chat_mode(w), "full")
        early = tool("reply_to_app", task_id=root, final_answer="early")
        self.assertEqual(early["task_ids"], [second])
        db.create_tasks([{"prompt":"other"}]*101)
        rows = {x["task_id"]: x for x in c.get("/api/tasks?dashboard=true").json()["tasks"]}
        self.assertEqual(rows[w]["status"], "completed")
        self.assertEqual(rows[second]["parent_task_id"], root)
        self.assertEqual(rows[root]["activity"], "checking")
        self.assertEqual(rows[second]["status"], "running")
        self.assertTrue(tool("reply_to_app", task_id=second, final_answer="ok")["ok"])
        self.assertTrue(tool("reply_to_app", task_id=root, final_answer="ok")["ok"])
        self.assertEqual(c.post(path, json={"chat_sync":"full"}).status_code, 409)
        self.assertEqual(db.prune_completed(0), 3)
