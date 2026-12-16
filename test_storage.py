import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from storage import NexusStorage


class StorageTests(unittest.TestCase):
    def test_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = NexusStorage(Path(tmp) / "db", Path(tmp) / "files")
            _, rows = db.create_tasks([{"prompt": str(i)} for i in range(501)])
            ids = [row["task_id"] for row in rows]
            with closing(db._conn()) as conn, conn:
                for tid in [ids[-1], ids[0], ids[-1]]:
                    conn.execute(
                        "INSERT INTO task_events(task_id,event_type,payload_json,created_at) "
                        "VALUES (?, 'progress', ?, 0)", (tid, '[1]')
                    )
                    conn.execute(
                        "INSERT INTO artifacts(task_id,direction,filename,created_at) "
                        "VALUES (?, 'to_dot', 'a', 0)", (tid,)
                    )
            result = db.get_tasks_by_ids(ids + ["missing", ids[0]])
            self.assertEqual(list(result), ids + ["missing"])
            self.assertEqual(result["missing"], {"error": "task_not_found"})
            self.assertIsNone(db.get_task("missing"))
            self.assertEqual(db.get_tasks_by_ids([]), {})
            self.assertEqual(result[ids[-1]], db.get_task(ids[-1]))
            for key in ("events", "artifacts"):
                self.assertEqual([r["id"] for r in result[ids[-1]][key]], [1, 3])
                self.assertEqual(result[ids[1]][key], [])
                self.assertNotIn("task_id", result[ids[0]][key][0])
            self.assertEqual(result[ids[0]]["events"][0]["payload"], [1])
            self.assertEqual([r["task_id"] for r in db.list_tasks(6)], ids[:6])
