import base64
import hashlib
import json
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

DB_PATH = Path("dot_nexus.db")
ARTIFACT_ROOT = Path(".nexus_store")


class NexusStorage:
    def __init__(self, db_path: Path = DB_PATH, artifact_root: Path = ARTIFACT_ROOT):
        self.db_path = Path(db_path)
        self.artifact_root = Path(artifact_root)
        self.artifact_root.mkdir(parents=True, exist_ok=True)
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
                reasoning_effort TEXT DEFAULT 'auto',
                environment TEXT DEFAULT 'auto',
                status TEXT NOT NULL DEFAULT 'queued',
                final_answer TEXT,
                superseded_by TEXT,
                cancel_reason TEXT,
                used_model TEXT,  -- reported by Dot, may differ from the requested model
                used_effort TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_batch_id ON tasks(batch_id);
            CREATE INDEX IF NOT EXISTS idx_tasks_channel_status ON tasks(channel, status);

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
                rel_path TEXT,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                sha256 TEXT DEFAULT '',
                content_b64 TEXT DEFAULT '', -- legacy fallback only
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
            # Lightweight migration for existing v0.1 databases
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(artifacts)").fetchall()}
            if "rel_path" not in cols:
                conn.execute("ALTER TABLE artifacts ADD COLUMN rel_path TEXT")
            if "size_bytes" not in cols:
                conn.execute("ALTER TABLE artifacts ADD COLUMN size_bytes INTEGER NOT NULL DEFAULT 0")
            if "sha256" not in cols:
                conn.execute("ALTER TABLE artifacts ADD COLUMN sha256 TEXT DEFAULT ''")
            task_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
            for col in ("used_model", "used_effort"):
                if col not in task_cols:
                    conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} TEXT")

    def _write_artifact_file(self, task_id: str, direction: str, filename: str, content_b64: str) -> tuple[str, int, str]:
        raw_bytes = base64.b64decode(content_b64)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        safe_name = Path(filename).name
        target_dir = self.artifact_root / task_id / direction
        target_dir.mkdir(parents=True, exist_ok=True)
        unique_name = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}_{safe_name}"
        file_path = target_dir / unique_name
        file_path.write_bytes(raw_bytes)
        rel_path = str(file_path.relative_to(self.artifact_root))
        return rel_path, len(raw_bytes), sha256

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
                        spec.get("reasoning_effort", "auto"),
                        spec.get("environment", "auto"),
                        now,
                        now,
                    ),
                )
                for f in spec.get("files", []):
                    safe_name = Path(f["filename"]).name
                    rel_path, size_bytes, sha256 = self._write_artifact_file(
                        task_id, "to_dot", safe_name, f["content_b64"]
                    )
                    conn.execute(
                        """
                        INSERT INTO artifacts
                        (task_id, direction, filename, rel_path, size_bytes, sha256, content_b64, description, created_at)
                        VALUES (?, 'to_dot', ?, ?, ?, ?, '', ?, ?)
                        """,
                        (task_id, safe_name, rel_path, size_bytes, sha256, f.get("description", ""), now),
                    )
                created.append({"task_id": task_id, "lane_id": lane_id, "channel": channel, "status": "queued"})
        return batch_id, created

    def claim_pending_for_dot(self, channel: str = "default", limit: int = 6) -> dict[str, Any]:
        """Claim newly queued tasks and undelivered control events for Dot."""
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
                    """
                    SELECT filename, size_bytes, sha256, description
                    FROM artifacts
                    WHERE task_id = ? AND direction = 'to_dot'
                    """,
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
        """Record an event with optional idempotency_key deduplication."""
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

    def set_used_settings(self, task_id: str, model: str | None, effort: str | None) -> None:
        """Store the model and effort Dot says it used. Missing values keep the earlier report."""
        clean = [str(v).strip()[:80] or None if v else None for v in (model, effort)]
        if not any(clean):
            return
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE tasks SET used_model = COALESCE(?, used_model), used_effort = COALESCE(?, used_effort)
                WHERE task_id = ?
                """,
                (*clean, task_id),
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
                """
                SELECT id, direction, filename, size_bytes, sha256, description, created_at
                FROM artifacts WHERE task_id = ? ORDER BY id ASC
                """,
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

    def list_tasks(self, limit: int = 100) -> list[dict[str, Any]]:
        """Newest-first task summaries for the dashboard (prompt is truncated)."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT task_id, batch_id, lane_id, channel, substr(prompt, 1, 200) AS prompt,
                       status, model, reasoning_effort, used_model, used_effort, created_at, updated_at
                FROM tasks ORDER BY created_at DESC, rowid ASC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_tasks_by_ids(self, task_ids: list[str]) -> dict[str, dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}
        for tid in task_ids:
            task = self.get_task(tid)
            results[tid] = task if task is not None else {"error": "task_not_found"}
        return results

    def get_batch_task_ids(self, batch_id: str) -> list[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT task_id FROM tasks WHERE batch_id = ? ORDER BY created_at ASC",
                (batch_id,),
            ).fetchall()
            return [r["task_id"] for r in rows]

    def save_artifact(self, task_id: str, direction: str, filename: str, content_b64: str, description: str = "") -> dict[str, Any]:
        now = time.time()
        safe_name = Path(filename).name
        rel_path, size_bytes, sha256 = self._write_artifact_file(task_id, direction, safe_name, content_b64)
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO artifacts
                (task_id, direction, filename, rel_path, size_bytes, sha256, content_b64, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (task_id, direction, safe_name, rel_path, size_bytes, sha256, description, now),
            )
            conn.execute("UPDATE tasks SET updated_at = ? WHERE task_id = ?", (now, task_id))
        return {"filename": safe_name, "size_bytes": size_bytes, "sha256": sha256}

    def get_artifact(self, task_id: str, direction: str, filename: str) -> dict[str, Any] | None:
        safe_name = Path(filename).name
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT filename, rel_path, size_bytes, sha256, content_b64, description, created_at
                FROM artifacts
                WHERE task_id = ? AND direction = ? AND filename = ?
                ORDER BY id DESC LIMIT 1
                """,
                (task_id, direction, safe_name),
            ).fetchone()
            if not row:
                return None

            content_b64 = row["content_b64"] or ""
            if row["rel_path"]:
                disk_path = self.artifact_root / row["rel_path"]
                if disk_path.is_file():
                    content_b64 = base64.b64encode(disk_path.read_bytes()).decode("ascii")

            return {
                "filename": row["filename"],
                "content_b64": content_b64,
                "size_bytes": row["size_bytes"],
                "sha256": row["sha256"],
                "description": row["description"],
                "created_at": row["created_at"],
            }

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

    def recover_stuck_tasks(self, timeout_seconds: int = 600) -> list[str]:
        """Mark running tasks with no heartbeat/progress for timeout_seconds as timed_out."""
        cutoff = time.time() - timeout_seconds
        now = time.time()
        recovered: list[str] = []
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT task_id FROM tasks WHERE status = 'running' AND updated_at < ?",
                (cutoff,),
            ).fetchall()
            for r in rows:
                tid = r["task_id"]
                conn.execute(
                    "UPDATE tasks SET status = 'timed_out', cancel_reason = 'auto_timeout', updated_at = ? WHERE task_id = ?",
                    (now, tid),
                )
                conn.execute(
                    """
                    INSERT INTO task_events (task_id, event_type, payload_json, delivered_to_dot, created_at)
                    VALUES (?, 'timed_out', ?, 1, ?)
                    """,
                    (tid, json.dumps({"reason": f"No progress for {timeout_seconds}s"}), now),
                )
                recovered.append(tid)
        return recovered

    def prune_completed(self, days: int = 30) -> int:
        """Delete old terminal tasks and remove their disk artifacts."""
        cutoff = time.time() - days * 86400
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT task_id FROM tasks
                WHERE status IN ('completed', 'cancelled', 'timed_out') AND updated_at < ?
                """,
                (cutoff,),
            ).fetchall()
            task_ids = [r["task_id"] for r in rows]
            if not task_ids:
                return 0
            placeholders = ",".join("?" for _ in task_ids)
            cur = conn.execute(f"DELETE FROM tasks WHERE task_id IN ({placeholders})", task_ids)
            deleted = cur.rowcount

        for tid in task_ids:
            shutil.rmtree(self.artifact_root / tid, ignore_errors=True)
        return deleted
