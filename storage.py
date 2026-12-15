import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

DB_PATH = Path("dot_nexus.db")


class NexusStorage:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                batch_id TEXT,
                lane_id TEXT,
                channel TEXT NOT NULL DEFAULT 'default',
                prompt TEXT NOT NULL,
                model TEXT DEFAULT 'auto',
                reasoning_effort TEXT DEFAULT 'medium',
                environment TEXT DEFAULT 'auto',
                status TEXT NOT NULL DEFAULT 'queued',
                final_answer TEXT,
                superseded_by TEXT,
                cancel_reason TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS task_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                idempotency_key TEXT,
                delivered_to_dot INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE,
                UNIQUE(task_id, idempotency_key)
            );

            CREATE TABLE IF NOT EXISTS artifacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                direction TEXT NOT NULL, -- 'to_dot' | 'from_dot'
                filename TEXT NOT NULL,
                content_b64 TEXT NOT NULL,
                description TEXT DEFAULT '',
                created_at REAL NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS push_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel TEXT NOT NULL DEFAULT 'default',
                message TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );
            """)

    def create_tasks(self, specs: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        now = time.time()
        batch_id = f"batch_{uuid.uuid4().hex[:10]}"
        created = []
        with self._conn() as conn:
            for idx, spec in enumerate(specs, start=1):
                task_id = f"task_{uuid.uuid4().hex[:12]}"
                lane_id = spec.get("lane_id") or f"lane-{idx}"
                channel = spec.get("channel") or "default"
                conn.execute(
                    """
                    INSERT INTO tasks
                    (task_id, batch_id, lane_id, channel, prompt, model, reasoning_effort, environment, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                    """,
                    (
                        task_id,
                        batch_id,
                        lane_id,
                        channel,
                        spec["prompt"],
                        spec.get("model", "auto"),
                        spec.get("reasoning_effort", "medium"),
                        spec.get("environment", "auto"),
                        now,
                        now,
                    ),
                )
                for f in spec.get("files", []):
                    conn.execute(
                        """
                        INSERT INTO artifacts (task_id, direction, filename, content_b64, description, created_at)
                        VALUES (?, 'to_dot', ?, ?, ?, ?)
                        """,
                        (task_id, f["filename"], f["content_b64"], f.get("description", ""), now),
                    )
                created.append({"task_id": task_id, "lane_id": lane_id, "channel": channel, "status": "queued"})
        return batch_id, created

    def claim_pending_for_dot(self, channel: str = "default", limit: int = 6) -> dict[str, Any]:
        """Dot이 터널을 통해 가져갈 신규 작업 + 추가 지시/추문 답변/취소 신호를 반환."""
        now = time.time()
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tasks
                WHERE channel = ? AND status = 'queued'
                ORDER BY created_at ASC LIMIT ?
                """,
                (channel, limit),
            ).fetchall()
            new_tasks = []
            for r in rows:
                conn.execute(
                    "UPDATE tasks SET status = 'running', updated_at = ? WHERE task_id = ?",
                    (now, r["task_id"]),
                )
                files = conn.execute(
                    "SELECT filename, description FROM artifacts WHERE task_id = ? AND direction = 'to_dot'",
                    (r["task_id"],),
                ).fetchall()
                item = dict(r)
                item["status"] = "running"
                item["attached_files"] = [dict(f) for f in files]
                new_tasks.append(item)

            ev_rows = conn.execute(
                """
                SELECT e.id, e.task_id, e.event_type, e.payload_json, e.created_at
                FROM task_events e
                JOIN tasks t ON e.task_id = t.task_id
                WHERE t.channel = ? AND e.delivered_to_dot = 0
                  AND e.event_type IN ('supplement', 'followup_answer', 'cancel_request')
                ORDER BY e.id ASC LIMIT 20
                """,
                (channel,),
            ).fetchall()
            control_events = []
            for er in ev_rows:
                conn.execute("UPDATE task_events SET delivered_to_dot = 1 WHERE id = ?", (er["id"],))
                control_events.append({
                    "event_id": er["id"],
                    "task_id": er["task_id"],
                    "event_type": er["event_type"],
                    "payload": json.loads(er["payload_json"]),
                    "created_at": er["created_at"],
                })

        return {"new_tasks": new_tasks, "control_events": control_events}

    def add_event(
        self,
        task_id: str,
        event_type: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
        delivered_to_dot: int = 1,
    ) -> bool:
        """멱등성 키 지원 이벤트 기록. 중복이면 False 반환."""
        now = time.time()
        with self._conn() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO task_events (task_id, event_type, payload_json, idempotency_key, delivered_to_dot, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (task_id, event_type, json.dumps(payload, ensure_ascii=False), idempotency_key, delivered_to_dot, now),
                )
                conn.execute("UPDATE tasks SET updated_at = ? WHERE task_id = ?", (now, task_id))
                return True
            except sqlite3.IntegrityError:
                return False

    def set_task_status(
        self,
        task_id: str,
        status: str,
        final_answer: str | None = None,
        superseded_by: str | None = None,
        cancel_reason: str | None = None,
    ) -> None:
        now = time.time()
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET status = ?,
                    final_answer = COALESCE(?, final_answer),
                    superseded_by = COALESCE(?, superseded_by),
                    cancel_reason = COALESCE(?, cancel_reason),
                    updated_at = ?
                WHERE task_id = ?
                """,
                (status, final_answer, superseded_by, cancel_reason, now, task_id),
            )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None
            events = conn.execute(
                "SELECT id, event_type, payload_json, created_at FROM task_events WHERE task_id = ? ORDER BY id ASC",
                (task_id,),
            ).fetchall()
            artifacts = conn.execute(
                "SELECT id, direction, filename, description, created_at FROM artifacts WHERE task_id = ? ORDER BY id ASC",
                (task_id,),
            ).fetchall()
            data = dict(row)
            data["events"] = [
                {
                    "id": e["id"],
                    "event_type": e["event_type"],
                    "payload": json.loads(e["payload_json"]),
                    "created_at": e["created_at"],
                }
                for e in events
            ]
            data["artifacts"] = [dict(a) for a in artifacts]
            return data

    def save_artifact(self, task_id: str, direction: str, filename: str, content_b64: str, description: str = "") -> None:
        now = time.time()
        safe_name = Path(filename).name
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (task_id, direction, filename, content_b64, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (task_id, direction, safe_name, content_b64, description, now),
            )

    def get_artifact(self, task_id: str, direction: str, filename: str) -> dict[str, Any] | None:
        safe_name = Path(filename).name
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT filename, content_b64, description, created_at
                FROM artifacts
                WHERE task_id = ? AND direction = ? AND filename = ?
                ORDER BY id DESC LIMIT 1
                """,
                (task_id, direction, safe_name),
            ).fetchone()
            return dict(row) if row else None

    def add_push_message(self, channel: str, message: str, metadata: dict[str, Any]) -> int:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO push_messages (channel, message, metadata_json, created_at) VALUES (?, ?, ?, ?)",
                (channel, message, json.dumps(metadata, ensure_ascii=False), now),
            )
            return int(cur.lastrowid)

    def list_push_messages(self, channel: str = "default", limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, channel, message, metadata_json, created_at FROM push_messages WHERE channel = ? ORDER BY id DESC LIMIT ?",
                (channel, limit),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "channel": r["channel"],
                    "message": r["message"],
                    "metadata": json.loads(r["metadata_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def prune_completed(self, days: int = 30) -> int:
        cutoff = time.time() - days * 86400
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM tasks WHERE status IN ('completed', 'cancelled') AND updated_at < ?",
                (cutoff,),
            )
            return cur.rowcount
