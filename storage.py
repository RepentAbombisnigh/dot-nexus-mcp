import base64
import hashlib
import json
import shutil
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

DB_PATH = Path("dot_nexus.db")
ARTIFACT_ROOT = Path(".nexus_store")


def caller_key(root_id: str, caller: tuple[str, str] | None) -> str | None:
    """Correlate only within one leader. Never persist a raw client identifier."""
    if not caller:
        return None
    source, value = caller
    digest = hashlib.sha256(f"{root_id}:{source}:{value}".encode()).hexdigest()
    return f"{source}:{digest[:32]}"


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
        with closing(self._conn()) as conn, conn:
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

            CREATE INDEX IF NOT EXISTS idx_controls ON task_events(task_id,id) WHERE delivered_to_dot=0;
            CREATE INDEX IF NOT EXISTS idx_tasks_recent ON tasks(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_events_order ON task_events(task_id, id);
            CREATE INDEX IF NOT EXISTS idx_artifacts_task ON artifacts(task_id);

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
            for col in ("used_model", "used_effort", "parent_task_id", "worker_id"):
                if col not in task_cols:
                    conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} TEXT")

            for field, kind in (("caller_ref", "TEXT"), ("last_activity_at", "REAL"), ("watch_from", "REAL")):
                if field not in task_cols:
                    conn.execute(f"ALTER TABLE tasks ADD COLUMN {field} {kind}")
            if "watch_from" not in task_cols:
                conn.execute("""
                    UPDATE tasks SET watch_from=updated_at,
                    last_activity_at=(SELECT MAX(created_at) FROM task_events e WHERE e.task_id=tasks.task_id
                                      AND e.event_type IN ('progress','followup_question','final_answer'))
                    WHERE parent_task_id IS NOT NULL
                """)
            if "chat_sync" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN chat_sync TEXT NOT NULL DEFAULT 'silent'")
            if "is_leader" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN is_leader INTEGER NOT NULL DEFAULT 0")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_worker ON tasks(parent_task_id,worker_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_worker_watch ON tasks(watch_from) "
                         "WHERE status='running' AND parent_task_id IS NOT NULL")

    def resolve_write(self, task_id: str, caller: tuple[str, str] | None, worker_id: str | None,
                      name: str | None, assignment: str | None) -> str:
        """A worker can address its own task, or send its first write to a leader."""
        with closing(self._conn()) as conn:
            task = conn.execute(
                "SELECT task_id, parent_task_id, worker_id, caller_ref, status, is_leader FROM tasks WHERE task_id=?",
                (task_id,),
            ).fetchone()
            if not task:
                raise ValueError("task_not_found")
            if task["status"] in ("completed", "cancelled", "timed_out"):
                raise ValueError("task_closed")
            if task["parent_task_id"]:
                if worker_id and worker_id != task["worker_id"]:
                    raise ValueError("worker_id does not match task")
                if caller and not task["caller_ref"]:
                    parent = task["parent_task_id"]
                    ref = caller_key(parent, caller)
                    with conn:
                        conn.execute("""
                            UPDATE tasks SET caller_ref=? WHERE task_id=? AND caller_ref IS NULL
                            AND EXISTS(SELECT 1 FROM tasks WHERE task_id=? AND caller_ref<>?
                                       AND caller_ref LIKE ?)
                        """, (ref, task_id, parent, ref, caller[0] + ":%"))
                return task_id
            ref = caller_key(task_id, caller)
            baseline = task["caller_ref"]
            # Only compare like identifiers. A session, request or turn is not a worker.
            distinct = bool(ref and ref != baseline and (
                (baseline and ref.split(":")[0] == baseline.split(":")[0])
                or caller[0] in {"worker_id", "workerId", "openai/worker_id", "openai/workerId"}
            ))
            if not worker_id:
                if not (distinct and task["is_leader"]):
                    return task_id
                match = conn.execute("SELECT worker_id FROM tasks WHERE parent_task_id=? AND caller_ref=?",
                                     (task_id, ref)).fetchall()
                if len(match) > 1:
                    raise ValueError("ambiguous caller, supply worker_id")
                if not match:
                    # An explicit assignment may already use the client's native ID.
                    match = conn.execute("SELECT worker_id FROM tasks WHERE parent_task_id=? AND worker_id=?",
                                         (task_id, caller[1])).fetchall()
                worker_id = match[0][0] if match else "auto-" + ref.split(":")[1]
        label = name or (f"Worker {worker_id[5:11]}" if worker_id.startswith("auto-") else worker_id)
        worker = self.register_worker(task_id, worker_id, label, assignment or label, ref if distinct else None)
        if worker["status"] in ("completed", "cancelled", "timed_out"):
            raise ValueError("worker_closed: use a new worker_id for a new run")
        return worker["task_id"]

    def register_worker(self, leader_id: str, worker_id: str, name: str, assignment: str,
                        caller_ref: str | None = None) -> dict:
        """Track an already spawned worker. Never enqueue it for a second execution."""
        if not all(isinstance(v, str) and v.strip() for v in (leader_id, worker_id, name, assignment)):
            raise ValueError("Worker registration requires nonempty strings")
        with closing(self._conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT task_id,status,chat_sync FROM tasks WHERE parent_task_id=? AND worker_id=?",
                (leader_id, worker_id),
            ).fetchone()
            if existing:
                if caller_ref:
                    conn.execute("UPDATE tasks SET caller_ref=COALESCE(caller_ref,?) WHERE task_id=?",
                                 (caller_ref, existing["task_id"]))
                return dict(existing)
            leader = conn.execute("SELECT * FROM tasks WHERE task_id=?", (leader_id,)).fetchone()
            if not leader or leader["parent_task_id"] or leader["status"] not in ("running", "waiting_followup"):
                raise ValueError("Expected an active root task")
            now = time.time()
            tid = f"task_{uuid.uuid4().hex[:12]}"
            conn.execute("UPDATE tasks SET is_leader=1,updated_at=? WHERE task_id=?", (now, leader_id))
            conn.execute("""
                INSERT INTO tasks(task_id, parent_task_id, worker_id, lane_id, prompt, batch_id,
                                  channel, environment, model, reasoning_effort, status, created_at, updated_at, chat_sync)
                VALUES (?,?,?,?,?,?,?,?,?,?,'running',?,?,?)
            """, (tid, leader_id, worker_id, name, assignment, leader["batch_id"], leader["channel"],
                  leader["environment"], leader["model"], leader["reasoning_effort"], now, now, leader["chat_sync"]))
            conn.execute("UPDATE tasks SET caller_ref=?, watch_from=? WHERE task_id=?", (caller_ref, now, tid))
            return {"task_id": tid, "status": "running", "chat_sync": leader["chat_sync"]}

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
        with closing(self._conn()) as conn, conn:
            for idx, spec in enumerate(specs, start=1):
                task_id = f"task_{uuid.uuid4().hex[:12]}"
                lane_id = spec.get("lane_id") or f"lane-{idx}"
                channel = spec.get("channel") or "default"
                conn.execute(
                    """
                    INSERT INTO tasks
                    (task_id, batch_id, lane_id, channel, prompt, model, reasoning_effort, environment, status, created_at, updated_at, chat_sync)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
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
                        spec.get("chat_sync", "silent"),
                    ),
                )
                if spec.get("is_leader"):
                    conn.execute("UPDATE tasks SET is_leader=1 WHERE task_id=?", (task_id,))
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

    def claim_pending_for_dot(self, channel: str = "default", limit: int = 6, caller=None) -> dict[str, Any]:
        """Claim newly queued tasks and undelivered control events for Dot."""
        now = time.time()
        with closing(self._conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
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
                    "UPDATE tasks SET status = 'running', updated_at = ?, caller_ref = ? WHERE task_id = ?",
                    (now, caller_key(r["task_id"], caller), r["task_id"]),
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
                item.pop("caller_ref", None)
                item["status"] = "running"
                item["attached_files"] = [dict(f) for f in files]
                new_tasks.append(item)

            controls = self._take_controls(conn, "t.channel = ?", (channel,))
        return {"new_tasks": new_tasks, "control_events": controls}

    def set_chat_sync(self, task_id: str, mode: str) -> bool:
        """Keep completed records unchanged. Registration reads the root in the same write lock."""
        with closing(self._conn()) as conn, conn:
            updated = conn.execute("""
                UPDATE tasks SET chat_sync=? WHERE task_id=? AND parent_task_id IS NULL
                AND status IN ('queued','running','stalled','waiting_followup')
            """, (mode, task_id))
            if not updated.rowcount:
                return False
            conn.execute("""
                UPDATE tasks SET chat_sync=? WHERE parent_task_id=?
                AND status IN ('running','stalled','waiting_followup')
            """, (mode, task_id))
            return True

    def chat_mode(self, task_id: str) -> str:
        with closing(self._conn()) as conn:
            row = conn.execute("SELECT chat_sync FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            return row[0] if row else "silent"

    def active_workers(self, task_id: str) -> list[str]:
        with closing(self._conn()) as conn:
            return [r[0] for r in conn.execute(
                "SELECT task_id FROM tasks WHERE parent_task_id=? AND status IN ('running','stalled','waiting_followup')",
                (task_id,),
            )]

    def take_controls(self, task_id: str, include_queue: bool = False, *, heartbeat: bool = False) -> list[dict]:
        with closing(self._conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if heartbeat:
                conn.execute("UPDATE tasks SET updated_at=? WHERE task_id=? AND status='running'",
                             (time.time(), task_id))
            return self._take_controls(conn, "(t.task_id=? OR t.parent_task_id=?)", (task_id, task_id), include_queue)

    @staticmethod
    def _take_controls(conn, scope, params, include_queue=False):
        ev_rows = conn.execute(
            f"""
            SELECT e.id, e.task_id, e.event_type, e.payload_json, e.created_at, t.chat_sync
            FROM task_events e
            JOIN tasks t ON e.task_id = t.task_id
            WHERE {scope} AND e.delivered_to_dot = 0
              AND e.event_type IN ('supplement', 'followup_answer', 'cancel_request')
              AND (? OR COALESCE(json_extract(e.payload_json,'$.mode'),'immediate') != 'queued')
            ORDER BY CASE WHEN e.event_type='cancel_request' THEN 0
                          WHEN json_extract(e.payload_json,'$.mode')='queued' THEN 2 ELSE 1 END,
                     e.id LIMIT 20
            """,
            (*params, include_queue),
        ).fetchall()
        control_events = []
        for er in ev_rows:
            conn.execute("UPDATE task_events SET delivered_to_dot = 1 WHERE id = ?", (er["id"],))
            control_events.append({
                "event_id": er["id"],
                "chat_sync": er["chat_sync"],
                "task_id": er["task_id"],
                "event_type": er["event_type"],
                "payload": json.loads(er["payload_json"]),
                "created_at": er["created_at"],
            })

        return control_events

    @staticmethod
    def _record_activity(conn, task_id, now):
        # Polling, duplicate updates and human input must not conceal a silent worker.
        conn.execute("""
            UPDATE tasks SET last_activity_at=?, watch_from=?, updated_at=?,
              status=CASE WHEN status='stalled' THEN 'running' ELSE status END
            WHERE task_id=? AND parent_task_id IS NOT NULL
        """, (now, now, now, task_id))
        conn.execute("""
            UPDATE tasks SET updated_at=? WHERE task_id=(SELECT parent_task_id FROM tasks WHERE task_id=?)
            AND status='running'
        """, (now, task_id))

    def stalled_workers(self, leader_id):
        with closing(self._conn()) as conn:
            return [dict(row) for row in conn.execute("""
                SELECT task_id, worker_id, lane_id, last_activity_at, created_at FROM tasks
                WHERE parent_task_id=? AND status='stalled'
            """, (leader_id,))]

    def mark_stalled(self, seconds: int) -> list[dict]:
        now = time.time()
        with closing(self._conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("""
                SELECT task_id,parent_task_id,worker_id,last_activity_at FROM tasks
                WHERE parent_task_id IS NOT NULL AND status='running' AND watch_from<=?
            """, (now-seconds,)).fetchall()
            for row in rows:
                conn.execute("UPDATE tasks SET status='stalled' WHERE task_id=?", (row["task_id"],))
                conn.execute("""
                    INSERT INTO task_events(task_id,event_type,payload_json,delivered_to_dot,created_at)
                    VALUES (?,'stalled',?,1,?)
                """, (row["task_id"], json.dumps({"seconds":seconds}), now))
            return [dict(row) for row in rows]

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
        with closing(self._conn()) as conn, conn:
            try:
                conn.execute(
                    """
                    INSERT INTO task_events (task_id, event_type, payload_json, idempotency_key, delivered_to_dot, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (task_id, event_type, json.dumps(payload, ensure_ascii=False), idempotency_key, delivered_to_dot, now),
                )
                conn.execute("UPDATE tasks SET updated_at = ? WHERE task_id = ?", (now, task_id))
                if event_type in ("progress", "followup_question", "final_answer"):
                    self._record_activity(conn, task_id, now)
                elif event_type == "followup_answer":
                    conn.execute("UPDATE tasks SET watch_from=? WHERE task_id=?", (now, task_id))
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
        with closing(self._conn()) as conn, conn:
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
        with closing(self._conn()) as conn, conn:
            conn.execute(
                """
                UPDATE tasks SET used_model = COALESCE(?, used_model), used_effort = COALESCE(?, used_effort)
                WHERE task_id = ?
                """,
                (*clean, task_id),
            )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        task = self.get_tasks_by_ids([task_id])[task_id]
        return None if "error" in task else task

    def list_tasks(self, limit: int = 100, *, dashboard: bool = False) -> list[dict[str, Any]]:
        """Newest-first task summaries for the dashboard (prompt is truncated)."""
        with closing(self._conn()) as conn, conn:
            # Keep active tasks and complete teams visible beyond the recent history window.
            tail = "ORDER BY created_at DESC, rowid ASC LIMIT ?"
            if dashboard:
                tail = """
                    WHERE is_leader=1 OR parent_task_id IS NOT NULL
                       OR status IN ('running','stalled','queued','waiting_followup')
                       OR task_id IN (SELECT task_id FROM tasks WHERE is_leader=0 AND parent_task_id IS NULL
                                      ORDER BY created_at DESC, rowid ASC LIMIT ?)
                    ORDER BY created_at DESC, rowid ASC
                """
            extra = """
                , (SELECT payload_json FROM task_events e WHERE e.task_id=tasks.task_id
                   AND event_type IN ('progress','followup_question') ORDER BY id DESC LIMIT 1) AS latest
                , EXISTS(SELECT 1 FROM task_events e WHERE e.task_id=tasks.task_id
                         AND delivered_to_dot=0 AND event_type IN ('supplement','followup_answer','cancel_request')) AS pending
            """ if dashboard else ""
            rows = conn.execute(
                f"""
                SELECT task_id, is_leader, parent_task_id, worker_id, last_activity_at, caller_ref, batch_id, lane_id, channel, substr(prompt, 1, 200) AS prompt,
                       status, model, reasoning_effort, used_model, used_effort, created_at, updated_at
                {extra} FROM tasks {tail}
                """,
                (limit,),
            ).fetchall()
            summaries = [dict(r) for r in rows]
            for summary in summaries:
                summary["identity_source"] = (summary.pop("caller_ref") or "").split(":")[0] or None
            if dashboard:
                for item in summaries:
                    payload = json.loads(item.pop("latest") or "{}")
                    item["activity"] = (payload.get("message") or payload.get("question") or "")[:200]
            return summaries

    def get_tasks_by_ids(self, task_ids: list[str]) -> dict[str, dict[str, Any]]:
        # Preserve request order and missing IDs even when SQLite reorders rows.
        results: dict[str, dict[str, Any]] = {tid: {"error": "task_not_found"} for tid in task_ids}
        if not results:
            return results
        ids = list(results)
        with closing(self._conn()) as conn:
            conn.execute("BEGIN")  # Read all three tables from the same snapshot.
            for start in range(0, len(ids), 500):
                batch = ids[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                where = f"WHERE task_id IN ({placeholders})"
                for row in conn.execute(f"SELECT * FROM tasks {where}", batch):
                    data = dict(row, events=[], artifacts=[])
                    data["identity_source"] = (data.pop("caller_ref") or "").split(":")[0] or None
                    results[row["task_id"]] = data
                for row in conn.execute(
                    f"SELECT task_id, id, event_type, payload_json, delivered_to_dot, created_at FROM task_events "
                    f"{where} ORDER BY task_id, id", batch
                ):
                    event = dict(row)
                    task = results[event.pop("task_id")]
                    delivered = event.pop("delivered_to_dot")
                    if event["event_type"] in ("supplement", "followup_answer", "cancel_request"):
                        event["delivered"] = bool(delivered)
                    event["payload"] = json.loads(event.pop("payload_json"))
                    if task["parent_task_id"]:
                        event["worker_id"] = task["worker_id"]
                    task["events"].append(event)
                for row in conn.execute(
                    f"SELECT task_id, id, direction, filename, size_bytes, sha256, description, created_at "
                    f"FROM artifacts {where} ORDER BY task_id, id", batch
                ):
                    artifact = dict(row)
                    task = results[artifact.pop("task_id")]
                    task["artifacts"].append(artifact)
        return results

    def get_batch_task_ids(self, batch_id: str) -> list[str]:
        with closing(self._conn()) as conn, conn:
            rows = conn.execute(
                "SELECT task_id FROM tasks WHERE batch_id = ? ORDER BY created_at ASC",
                (batch_id,),
            ).fetchall()
            return [r["task_id"] for r in rows]

    def save_artifact(self, task_id: str, direction: str, filename: str, content_b64: str, description: str = "") -> dict[str, Any]:
        now = time.time()
        safe_name = Path(filename).name
        rel_path, size_bytes, sha256 = self._write_artifact_file(task_id, direction, safe_name, content_b64)
        with closing(self._conn()) as conn, conn:
            conn.execute(
                """
                INSERT INTO artifacts
                (task_id, direction, filename, rel_path, size_bytes, sha256, content_b64, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (task_id, direction, safe_name, rel_path, size_bytes, sha256, description, now),
            )
            conn.execute("UPDATE tasks SET updated_at = ? WHERE task_id = ?", (now, task_id))
            if direction == "from_dot":
                self._record_activity(conn, task_id, now)
        return {"filename": safe_name, "size_bytes": size_bytes, "sha256": sha256}

    def get_artifact(self, task_id: str, direction: str, filename: str) -> dict[str, Any] | None:
        safe_name = Path(filename).name
        with closing(self._conn()) as conn, conn:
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
        with closing(self._conn()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO push_messages (channel, message, metadata_json, created_at) VALUES (?, ?, ?, ?)",
                (channel, message, json.dumps(metadata, ensure_ascii=False), now),
            )
            return int(cur.lastrowid)

    def list_push_messages(self, channel: str = "default", limit: int = 20) -> list[dict[str, Any]]:
        with closing(self._conn()) as conn, conn:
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
        with closing(self._conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """SELECT task_id FROM tasks WHERE status IN ('running','stalled')
                   AND CASE WHEN parent_task_id IS NULL THEN updated_at ELSE watch_from END <= ?""",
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
        with closing(self._conn()) as conn, conn:
            rows = conn.execute(
                """
                SELECT task_id FROM tasks
                WHERE status IN ('completed', 'cancelled', 'timed_out') AND updated_at < ?
                  AND NOT EXISTS (SELECT 1 FROM tasks w WHERE w.parent_task_id=tasks.task_id
                                  AND (w.updated_at >= ? OR w.status IN ('running','stalled','queued','waiting_followup')))
                """,
                (cutoff, cutoff),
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
