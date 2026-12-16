import asyncio
import contextlib
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from storage import NexusStorage

HOST = os.getenv("DOT_NEXUS_HOST", "127.0.0.1")
PORT = int(os.getenv("DOT_NEXUS_PORT", "8765"))
STALL_SEC = int(os.getenv("DOT_NEXUS_STALL_SEC", "180"))
STUCK_TIMEOUT_SEC = int(os.getenv("DOT_NEXUS_STUCK_TIMEOUT_SEC", "600"))
PRUNE_DAYS = int(os.getenv("DOT_NEXUS_PRUNE_DAYS", "30"))
JANITOR_INTERVAL_SEC = int(os.getenv("DOT_NEXUS_JANITOR_INTERVAL_SEC", "60"))

VERSION = "0.5.1"
DASHBOARD_HTML = Path(__file__).resolve().parent / "nexus_web" / "dashboard.html"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

store = NexusStorage()

# Dot presence, shown on the dashboard. In-memory only: it describes this server run.
dot_presence: dict[str, Any] = {"last_seen": None, "active_polls": 0}

# Race-free wakeup primitives using monotonic version counters + asyncio.Condition
dot_cond = asyncio.Condition()
dot_channel_versions: dict[str, int] = {}

agent_cond = asyncio.Condition()
task_versions: dict[str, int] = {}

sse_subscribers: list[asyncio.Queue] = []

ACTIONABLE_STATUSES = {"stalled", "completed", "waiting_followup", "cancelled", "timed_out"}


async def _notify_dot(channel: str) -> None:
    async with dot_cond:
        dot_channel_versions[channel] = dot_channel_versions.get(channel, 0) + 1
        dot_cond.notify_all()


async def _notify_agent(task_id: str, event_payload: dict[str, Any]) -> None:
    async with agent_cond:
        task_versions[task_id] = task_versions.get(task_id, 0) + 1
        agent_cond.notify_all()
    _broadcast(event_payload)


def _broadcast(event_payload: dict[str, Any]) -> None:
    """Push an event to SSE listeners without waking agents that wait on a task."""
    for q in list(sse_subscribers):
        try:
            q.put_nowait(event_payload)
        except asyncio.QueueFull:
            pass


async def _janitor_loop() -> None:
    """Background task: recover stuck running tasks and prune old terminal records."""
    last_prune = 0.0
    while True:
        try:
            await asyncio.sleep(JANITOR_INTERVAL_SEC)
            if 0 < STALL_SEC < STUCK_TIMEOUT_SEC:
                for alert in store.mark_stalled(STALL_SEC):
                    event = {"type": "stalled", **alert}
                    await _notify_agent(alert["task_id"], event)
                    await _notify_agent(alert["parent_task_id"], event)
                    await _notify_dot(alert["channel"])
            alerts = []
            recovered = store.recover_stuck_tasks(timeout_seconds=STUCK_TIMEOUT_SEC, alerts=alerts)
            for alert in alerts:
                await _notify_agent(alert["parent_task_id"], {"type": "worker_recovery", **alert})
                await _notify_dot(alert["channel"])
            for tid in recovered:
                await _notify_agent(tid, {"type": "timed_out", "task_id": tid})

            now = time.time()
            if now - last_prune >= 3600:
                store.prune_completed(days=PRUNE_DAYS)
                last_prune = now
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    janitor = asyncio.create_task(_janitor_loop())
    try:
        yield
    finally:
        janitor.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await janitor


app = FastAPI(title="dot-nexus-mcp", version=VERSION, lifespan=lifespan)


@app.middleware("http")
async def _local_callers_only(request: Request, call_next):
    """Stop other websites open in the user's browser from driving the local API.

    The Host check blocks DNS rebinding and the Origin check blocks cross-site requests.
    /dot/mcp is exempt because the tunnel may forward ChatGPT's own headers.
    """
    if request.url.path != "/dot/mcp":
        origin = request.headers.get("origin")
        host = urlsplit(f"//{request.headers.get('host', '')}").hostname
        allowed = LOCAL_HOSTS | {HOST}
        if host not in allowed or (origin and urlsplit(origin).hostname not in allowed):
            return JSONResponse({"detail": "local_access_only"}, status_code=403)
    return await call_next(request)


# ============================================================
# 1. Dot MCP Tools (via OpenAI Secure MCP Tunnel)
# ============================================================

USED_SETTINGS_SCHEMA = {
    "used_model": {
        "type": "string",
        "description": "Model actually running this task, e.g. gpt-6.3-astra. Omit if you do not know; never guess.",
    },
    "used_effort": {
        "type": "string",
        "description": "Reasoning effort actually used: low, medium, high, xhigh, max, ultra or persistent. Omit if you do not know.",
    },
}

WORKER_WRITES = {"report_progress", "ask_followup", "upload_artifact", "reply_to_app", "cancel_request"}
WORKER_FIELDS = {
    "worker_id": {"type": "string", "minLength": 1,
                  "description": "When writing for a worker, use the leader task_id plus this stable per-run ID. "
                                 "The first write creates the worker. Reuse the returned task_id."},
    "worker_name": {"type": "string", "description": "Worker role for the sidebar."},
    "assignment": {"type": "string", "description": "Work delegated to this worker."},
}


def caller_identity(meta, headers):
    """Best-effort correlation, never authorization. Ignore user, session, request and turn IDs."""
    meta = meta if isinstance(meta, dict) else {}
    for key in ("openai/worker_id", "openai/workerId", "worker_id", "workerId",
                "openai/agent_id", "openai/agentId", "agent_id", "agentId", "threadId", "thread_id"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            return ("thread" if key in ("threadId", "thread_id") else key, value.strip())
    turn = meta.get("x-codex-turn-metadata") or headers.get("x-codex-turn-metadata")
    if isinstance(turn, str):
        try:
            turn = json.loads(turn)
        except (ValueError, RecursionError):
            return None
    thread = turn.get("thread_id") if isinstance(turn, dict) else None
    return ("thread", thread.strip()) if isinstance(thread, str) and thread.strip() else None


WORKER_ID_HINT = (
    "This write was credited to the leader because it had no worker_id and the caller could not be identified. "
    "If you are the leader, ignore this. If you are a worker, send it again now with the same task_id plus the "
    "worker_id your leader gave you, then use the returned task_id for every later write. "
    "Never guess or reuse another worker's ID."
)

RECOVERY_POLICY = (
    "Leader: immediately inspect get_task(worker_task_id), its reports, instructions and files. "
    "Report a brief status and next step to the user via report_progress on your leader ID. "
    "If stalled, check the native worker and ask it to resume. Do not duplicate its work. "
    "If it resumed, drop the alert. If timed out, verify what already finished, stop or check the old "
    "run, then finish only missing work yourself. If safe and can_reassign is true, you may instead "
    "delegate the unfinished part once to a fresh worker_id and register that real run. "
    "Never repeat external actions such as sends, purchases or deletions. If their outcome is uncertain, "
    "use ask_followup. Respect cancellations. Record verified completion or replacement using "
    "resolve_worker_recovery. Include recovered results and limitations in the final synthesis."
)


DOT_MCP_TOOLS = [
    {
        "name": "resolve_worker_recovery",
        "description": "Leader only. After handling a timeout, record verified work or link a newly registered "
                       "replacement. Omit replacement_task_id only after completing or verifying the remaining work.",
        "inputSchema": {
            "type": "object",
            "properties": {k: {"type": "string", "minLength": 1}
                           for k in ("leader_id", "worker_task_id", "summary", "replacement_task_id")},
            "required": ["leader_id", "worker_task_id", "summary"],
        },
    },
    {
        "name": "check_controls",
        "description": "Fetch pending instructions and inspect stalled_workers for this leader. "
                       "Set step_complete=true only at step boundaries to also collect queued instructions in order.",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"},
            "step_complete": {"type": "boolean", "default": False}}, "required": ["task_id"]},
    },
    {
        "name": "register_worker",
        "description": "Optionally declare a worker before its first update to track missing first reports. Reuse worker_id only for retries. "
                       "Use returned task_id for report_progress, ask_followup, reply_to_app or cancel_request.",
        "inputSchema": {
            "type": "object",
            "properties": {k: {"type": "string", "minLength": 1}
                           for k in ("leader_id", "worker_id", "name", "assignment")},
            "required": ["leader_id", "worker_id", "name", "assignment"],
        },
    },
    {
        "name": "get_current_user",
        "description": "Check the bridge. Show the returned dashboard_url to the user before polling.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "poll_tasks",
        "description": (
            "Long-poll for new subagent tasks, follow-up answers, supplement instructions, or cancel requests "
            "over OpenAI Secure MCP Tunnel. Follow each task’s latest chat_instruction in addition to Nexus reporting."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "default": "default"},
                "wait_seconds": {"type": "integer", "default": 25, "minimum": 0, "maximum": 55},
                "limit": {"type": "integer", "default": 6, "minimum": 1, "maximum": 6},
            },
        },
    },
    {
        "name": "get_task",
        "description": "Read full details, directive (model, reasoning_effort, environment), events, and attached file list for a task_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "download_attached_file",
        "description": "Download a file attached by the local main agent for a specific task (base64 encoded).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "filename": {"type": "string"},
            },
            "required": ["task_id", "filename"],
        },
    },
    {
        "name": "report_progress",
        "description": "Report progress. Use task_id=leader ID plus worker_id on a worker's first write, "
                       "then reuse its returned task_id. Inspect worker_id_hint, stalled_workers and control_events.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "message": {"type": "string"},
                "idempotency_key": {"type": "string"},
                "lane_id": {"type": "string"},
                "assigned_workers": {
                    "type": "array", "maxItems": 100,
                    "description": "Leader only. List delegated runs here to detect workers that never report.",
                    "items": {"type": "object", "required": ["worker_id", "name", "assignment"],
                              "properties": {k: {"type": "string", "minLength": 1}
                                             for k in ("worker_id", "name", "assignment")}},
                },
                **USED_SETTINGS_SCHEMA,
            },
            "required": ["task_id", "message", "idempotency_key"],
        },
    },
    {
        "name": "ask_followup",
        "description": "Ask the local main agent or user a clarifying question and pause this lane until answered.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "question": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["task_id", "question", "idempotency_key"],
        },
    },
    {
        "name": "upload_artifact",
        "description": "Upload a generated file/diff/report from Dot back to the local disk store (base64 encoded).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "description": {"type": "string", "default": ""},
            },
            "required": ["task_id", "filename", "content_base64"],
        },
    },
    {
        "name": "reply_to_app",
        "description": "Deliver the final answer and mark the task as completed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "final_answer": {"type": "string"},
                **USED_SETTINGS_SCHEMA,
            },
            "required": ["task_id", "final_answer"],
        },
    },
    {
        "name": "cancel_request",
        "description": "Mark an unfinished task as cancelled or superseded by a newer task_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "superseded_by": {"type": "string"},
                "reason": {"type": "string", "default": ""},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "send_to_app",
        "description": "Send a proactive push message from Dot to the local app/agent without an active task.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "default": "default"},
                "message": {"type": "string"},
                "metadata": {"type": "object", "default": {}},
            },
            "required": ["message"],
        },
    },
]


for _tool in DOT_MCP_TOOLS:
    if _tool["name"] in WORKER_WRITES:
        _tool["inputSchema"]["properties"].update(WORKER_FIELDS)


CHAT_GUIDANCE = {
    "silent": "Use Nexus tools only. Do not mirror this task in the Dot chat.",
    "summary": (
        "Also post a short visible message in the current Dot chat at task start, important milestones, "
        "questions and completion. Summarize worker updates together. Skip routine progress."
    ),
    "full": (
        "Also post visible messages in the current Dot chat for the assignment, worker roles, each new "
        "progress update, question, user instruction, cancellation and final answer. Label the task or worker."
    ),
}


def _chat_policy(mode: str) -> dict[str, str]:
    instruction = CHAT_GUIDANCE.get(mode, CHAT_GUIDANCE["silent"])
    if mode in ("summary", "full"):
        instruction += " Keep using Nexus tools. Omit secrets, private reasoning and raw attachments. Never replay past events."
    return {"chat_sync": mode, "chat_instruction": instruction}


def _claim_for_dot(channel: str, limit: int, caller=None) -> dict[str, Any]:
    payload = store.claim_pending_for_dot(channel=channel, limit=limit, caller=caller)
    if payload["control_events"]:
        _broadcast({"type": "controls_delivered"})
    for task in payload["new_tasks"]:
        task.update(_chat_policy(task["chat_sync"]))
        task["environment_instruction"] = (
            "Report the actual environment in your first progress update when known. "
            "If the requested environment is unavailable, tell the user before switching. "
            "The environment choice does not grant access to any device."
        )
        task["steering"] = (
            "Call check_controls(task_id) about every 15s when possible and with step_complete=true after each step. "
            "Inspect control_events in every response, acknowledge instructions immediately via "
            "report_progress on the target task and honor cancellations. Never wait for a long poll while busy."
        )
        if task["is_leader"]:
            task["recovery_policy"] = RECOVERY_POLICY
            task["orchestration"] = (
                "Act as leader. Delegate suitable work. Assign a unique worker_id per run, include assigned_workers "
                "in your first report_progress after delegation, and pass each worker your task_id and its worker_id. "
                "Workers can write using the leader task_id plus worker_id and worker_name without register_worker. "
                "Reuse each returned task_id. Inspect stalled_workers on check_controls and report_progress, "
                "and handle worker_recovery notices automatically. Do not report fictitious progress. "
                "Report progress for leader and each active worker regularly. Use each returned task_id "
                "for worker updates and reply_to_app on completion or cancel_request on stop. "
                "Check control_events for all IDs. Synthesize results and reply to the leader last. "
                "If delegation is unavailable, report this explicitly. Never simulate workers."
            )
        _broadcast({"type": "claimed", "task_id": task["task_id"]})
    return payload


def _controls(task_id: str, include_queue: bool = False, *, heartbeat: bool = False) -> list[dict]:
    events = store.take_controls(task_id, include_queue, heartbeat=heartbeat)
    if events:
        _broadcast({"type": "controls_delivered"})
    return events


async def _handle_dot_tool_call(name: str, args: dict[str, Any], caller=None) -> dict[str, Any]:
    assigned = []
    if name in WORKER_WRITES:
        schema = next(t["inputSchema"] for t in DOT_MCP_TOOLS if t["name"] == name)
        if any(not isinstance(args.get(k), str) for k in schema["required"]):
            raise ValueError("Missing or invalid write fields")
        if "worker_id" in args and (not isinstance(args["worker_id"], str) or not args["worker_id"].strip()):
            raise ValueError("Invalid worker_id")
        roster = args.get("assigned_workers", [])
        if not isinstance(roster, list) or len(roster) > 100 or any(
            not isinstance(w, dict) or any(not isinstance(w.get(k), str) or not w[k].strip()
                                           for k in ("worker_id", "name", "assignment")) for w in roster
        ):
            raise ValueError("Invalid assigned_workers")
        if roster and (name != "report_progress" or "worker_id" in args):
            raise ValueError("Only a leader can declare assigned_workers")
        target = store.resolve_write(args["task_id"], None if roster else caller, args.get("worker_id"),
                                     args.get("worker_name"), args.get("assignment"))
        args = {**args, "task_id": target}
        if roster:
            for w in roster:
                worker = store.register_worker(target, w["worker_id"], w["name"], w["assignment"])
                assigned.append({"worker_id": w["worker_id"], "task_id": worker["task_id"]})
    result = await _run_dot_tool(name, args, caller)
    if name in WORKER_WRITES:
        result["task_id"] = args["task_id"]
        # A roster or worker_id already settles who wrote. Otherwise say so instead of misattributing silently.
        if not roster and "worker_id" not in args and store.unverified_leader_write(args["task_id"], caller):
            result["worker_id_hint"] = WORKER_ID_HINT
    if assigned:
        result["assigned_workers"] = assigned
    if name in ("check_controls", "report_progress", "get_task"):
        result["stalled_workers"] = store.stalled_workers(args["task_id"])
        recoveries = store.pending_recoveries(args["task_id"])
        if recoveries:
            result.update(recovery_policy=RECOVERY_POLICY, worker_recoveries=recoveries)
    for event in result.get("control_events", []):
        if event["event_type"] == "worker_recovery":
            event["recovery_policy"] = RECOVERY_POLICY
        event.update(_chat_policy(event["chat_sync"]))
    if name in {"register_worker", "check_controls", "report_progress", "ask_followup",
                "reply_to_app", "cancel_request", "get_task"} and "error" not in result:
        tid = result["task_id"] if name == "register_worker" else args["task_id"]
        mode = result["chat_sync"] if "chat_sync" in result else store.chat_mode(tid)
        result.update(_chat_policy(mode))
        if result.get("deduplicated") or result.get("ok") is False:
            result["chat_instruction"] = "Do not announce this duplicate or unaccepted update."
    return result


async def _run_dot_tool(name: str, args: dict[str, Any], caller=None) -> dict[str, Any]:
    if name == "get_current_user":
        print(f"Dot MCP connected | Dashboard: {dashboard_url()}", flush=True)
        return {
            "dashboard_url": dashboard_url(),
            "next_step": "Show the user this dashboard link for the computer running Dot Nexus before polling.",
            "status": "connected",
            "bridge": "dot-nexus-mcp",
            "version": VERSION,
            "transport": "openai-secure-mcp-tunnel",
            "timestamp": time.time(),
        }

    if name == "resolve_worker_recovery":
        result = store.resolve_recovery(args["leader_id"], args["worker_task_id"], args["summary"],
                                        args.get("replacement_task_id"))
        if not result.get("deduplicated"):
            await _notify_agent(args["leader_id"], {"type": "recovery_result", "task_id": args["leader_id"]})
        return result

    if name == "check_controls":
        return {"control_events": _controls(args["task_id"], args.get("step_complete") is True, heartbeat=True)}

    if name == "register_worker":
        worker = store.register_worker(args["leader_id"], args["worker_id"], args["name"], args["assignment"])
        _broadcast({"type": "worker_registered", "leader_id": args["leader_id"], **worker})
        return worker

    if name == "poll_tasks":
        channel = args.get("channel", "default")
        wait_seconds = min(max(int(args.get("wait_seconds", 25)), 0), 55)
        limit = min(max(int(args.get("limit", 6)), 1), 6)

        # Record version BEFORE DB check to prevent lost-wakeup race condition
        observed_ver = dot_channel_versions.get(channel, 0)
        payload = _claim_for_dot(channel, limit, caller)
        if payload["new_tasks"] or payload["control_events"] or wait_seconds == 0:
            return payload

        dot_presence["active_polls"] += 1
        try:
            async with dot_cond:
                if dot_channel_versions.get(channel, 0) == observed_ver:
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(
                            dot_cond.wait_for(lambda: dot_channel_versions.get(channel, 0) > observed_ver),
                            timeout=wait_seconds,
                        )
        finally:
            dot_presence["active_polls"] -= 1
            dot_presence["last_seen"] = time.time()
        return _claim_for_dot(channel, limit, caller)

    if name == "get_task":
        task = store.get_task(args["task_id"])
        if not task:
            return {"error": "task_not_found"}
        return task

    if name == "download_attached_file":
        art = store.get_artifact(args["task_id"], "to_dot", args["filename"])
        if not art:
            return {"error": "file_not_found"}
        return art

    if name == "reply_to_app":
        pending = _controls(args["task_id"], True)
        if pending:
            return {"ok": False, "status": "apply_controls_before_reply", "control_events": pending}
        outstanding = [w for w in store.pending_recoveries(args["task_id"]) if w["status"] == "timed_out"]
        if outstanding:
            return {"ok": False, "status": "recovery_required", "worker_recoveries": outstanding,
                    "recovery_policy": RECOVERY_POLICY}
        active = store.active_workers(args["task_id"])
        if active:
            return {"ok": False, "status": "workers_still_active", "task_ids": active}
        task = store.get_task(args["task_id"])
        if not task or task["status"] in ("waiting_followup", "cancelled", "timed_out"):
            return {"ok": False, "status": task["status"] if task else "task_not_found"}

    if name in ("report_progress", "reply_to_app"):
        store.set_used_settings(args["task_id"], args.get("used_model"), args.get("used_effort"))

    if name == "report_progress":
        inserted = store.add_event(
            task_id=args["task_id"],
            event_type="progress",
            payload={"message": args["message"], "lane_id": args.get("lane_id")},
            idempotency_key=args["idempotency_key"],
        )
        if inserted:
            await _notify_agent(args["task_id"], {"type": "progress", "task_id": args["task_id"], "message": args["message"]})
        return {"ok": True, "deduplicated": not inserted, "control_events": _controls(args["task_id"])}

    if name == "ask_followup":
        inserted = store.add_event(
            task_id=args["task_id"],
            event_type="followup_question",
            payload={"question": args["question"]},
            idempotency_key=args["idempotency_key"],
        )
        if inserted:
            store.set_task_status(args["task_id"], "waiting_followup")
            await _notify_agent(args["task_id"], {"type": "followup_question", "task_id": args["task_id"], "question": args["question"]})
        return {"ok": True, "status": "waiting_followup"}

    if name == "upload_artifact":
        meta = store.save_artifact(
            task_id=args["task_id"],
            direction="from_dot",
            filename=args["filename"],
            content_b64=args["content_base64"],
            description=args.get("description", ""),
        )
        await _notify_agent(args["task_id"], {"type": "artifact_uploaded", "task_id": args["task_id"], **meta})
        return {"ok": True, **meta}

    if name == "reply_to_app":
        store.set_task_status(args["task_id"], "completed", final_answer=args["final_answer"])
        store.add_event(args["task_id"], "final_answer", {"final_answer": args["final_answer"]})
        await _notify_agent(args["task_id"], {"type": "completed", "task_id": args["task_id"], "final_answer": args["final_answer"]})
        return {"ok": True, "status": "completed"}

    if name == "cancel_request":
        store.set_task_status(
            args["task_id"],
            "cancelled",
            superseded_by=args.get("superseded_by"),
            cancel_reason=args.get("reason", ""),
        )
        await _notify_agent(args["task_id"], {"type": "cancelled", "task_id": args["task_id"]})
        return {"ok": True, "status": "cancelled"}

    if name == "send_to_app":
        channel = args.get("channel", "default")
        msg_id = store.add_push_message(channel, args["message"], args.get("metadata", {}))
        await _notify_agent("push", {"type": "push_message", "id": msg_id, "channel": channel, "message": args["message"]})
        return {"ok": True, "message_id": msg_id}

    raise ValueError(f"Unknown tool: {name}")


@app.post("/dot/mcp")
async def dot_mcp_endpoint(request: Request) -> Response:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            status_code=400,
        )
    req_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}

    if method == "initialize":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "dot-nexus-mcp", "version": VERSION},
            },
        })

    # JSON-RPC notifications carry no id and must not get a JSON-RPC response.
    if isinstance(method, str) and method.startswith("notifications/"):
        return Response(status_code=202)

    if method == "ping":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": DOT_MCP_TOOLS}})

    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments") or {}
        dot_presence["last_seen"] = time.time()
        try:
            caller = caller_identity(params.get("_meta"), request.headers)
            if caller:
                dot_presence["identity_source"] = caller[0]
            result = await _handle_dot_tool_call(tool_name, tool_args, caller)
            return JSONResponse({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": False,
                },
            })
        except Exception as exc:
            return JSONResponse({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            })

    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}},
        status_code=200,
    )


# ============================================================
# 2. Local Main Agent & App REST / SSE API (127.0.0.1 only)
# ============================================================

class FileAttachment(BaseModel):
    filename: str
    content_b64: str
    description: str = ""


ChatMode = Literal["silent", "summary", "full"]


class ChatSyncInput(BaseModel):
    chat_sync: ChatMode


class TaskSpec(BaseModel):
    chat_sync: ChatMode = "silent"
    is_leader: bool = False
    prompt: str
    lane_id: str | None = None
    channel: str = "default"
    model: str = "auto"
    reasoning_effort: str = Field(default="auto", pattern="^(auto|low|medium|high|xhigh|max|ultra|persistent)$")
    environment: str = Field(default="auto", pattern="^(auto|local|cloud_computer|cloud_browser|pure_reasoning)$")
    files: list[FileAttachment] = Field(default_factory=list)


class DispatchRequest(BaseModel):
    tasks: list[TaskSpec] = Field(min_length=1, max_length=6)


class WaitRequest(BaseModel):
    task_ids: list[str] = Field(min_length=1, max_length=12)
    wait_seconds: int = Field(default=20, ge=0, le=55)
    only_actionable: bool = Field(
        default=True,
        description="If True, wake up immediately when any task enters completed/waiting_followup/stalled/cancelled/timed_out.",
    )


class ControlInput(BaseModel):
    mode: str = Field(default="immediate", pattern="^(immediate|queued)$")
    text: str
    files: list[FileAttachment] = Field(default_factory=list)


class CancelInput(BaseModel):
    superseded_by: str | None = None
    reason: str = ""


async def _wait_for_any_tasks(task_ids: list[str], wait_seconds: int, only_actionable: bool = True) -> dict[str, Any]:
    """Wait concurrently on multiple tasks; return as soon as any task becomes actionable or updates."""
    deadline = time.monotonic() + min(max(wait_seconds, 0), 55)

    while True:
        observed = {tid: task_versions.get(tid, 0) for tid in task_ids}
        tasks = store.get_tasks_by_ids(task_ids)
        ready_ids = [
            tid for tid, t in tasks.items()
            if isinstance(t, dict) and t.get("status") in ACTIONABLE_STATUSES
        ]
        all_done = all(
            isinstance(t, dict) and (t.get("status") in {"completed", "cancelled", "timed_out"} or "error" in t)
            for t in tasks.values()
        )

        remaining = deadline - time.monotonic()
        if ready_ids or all_done or remaining <= 0:
            return {
                "ready_task_ids": ready_ids,
                "all_done": all_done,
                "tasks": tasks,
            }

        async with agent_cond:
            def _any_changed() -> bool:
                return any(task_versions.get(tid, 0) > observed[tid] for tid in task_ids)

            if not _any_changed():
                try:
                    await asyncio.wait_for(agent_cond.wait_for(_any_changed), timeout=remaining)
                except asyncio.TimeoutError:
                    tasks = store.get_tasks_by_ids(task_ids)
                    ready_ids = [
                        tid for tid, t in tasks.items()
                        if isinstance(t, dict) and t.get("status") in ACTIONABLE_STATUSES
                    ]
                    return {
                        "ready_task_ids": ready_ids,
                        "all_done": all_done,
                        "tasks": tasks,
                    }

        if not only_actionable:
            tasks = store.get_tasks_by_ids(task_ids)
            ready_ids = [
                tid for tid, t in tasks.items()
                if isinstance(t, dict) and t.get("status") in ACTIONABLE_STATUSES
            ]
            changed_ids = [tid for tid in task_ids if task_versions.get(tid, 0) > observed[tid]]
            return {
                "ready_task_ids": ready_ids,
                "changed_task_ids": changed_ids,
                "all_done": all(
                    isinstance(t, dict) and (t.get("status") in {"completed", "cancelled", "timed_out"} or "error" in t)
                    for t in tasks.values()
                ),
                "tasks": tasks,
            }


@app.post("/api/tasks/dispatch")
async def api_dispatch(req: DispatchRequest) -> dict[str, Any]:
    specs = [t.model_dump() for t in req.tasks]
    batch_id, created = store.create_tasks(specs)
    channels = {c["channel"] for c in created}
    for ch in channels:
        await _notify_dot(ch)
    _broadcast({"type": "dispatched", "batch_id": batch_id})
    return {"batch_id": batch_id, "tasks": created}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def dashboard() -> HTMLResponse:
    return HTMLResponse(
        DASHBOARD_HTML.read_text(encoding="utf-8"),
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
        },
    )


@app.get("/api/status")
async def api_status() -> dict[str, Any]:
    last_seen = dot_presence["last_seen"]
    return {
        "version": VERSION,
        "identity_source": dot_presence.get("identity_source"),
        "dot_waiting": dot_presence["active_polls"] > 0,
        "dot_seconds_since_seen": None if last_seen is None else max(0.0, time.time() - last_seen),
    }


@app.get("/api/tasks")
async def api_list_tasks(limit: int = 100, dashboard: bool = False) -> dict[str, Any]:
    return {"tasks": store.list_tasks(limit=min(max(limit, 1), 500), dashboard=dashboard)}


@app.post("/api/tasks/wait")
async def api_wait_tasks(req: WaitRequest) -> dict[str, Any]:
    return await _wait_for_any_tasks(req.task_ids, req.wait_seconds, only_actionable=req.only_actionable)


@app.get("/api/batches/{batch_id}")
async def api_get_batch(batch_id: str, wait_seconds: int = 0, only_actionable: bool = True) -> dict[str, Any]:
    task_ids = store.get_batch_task_ids(batch_id)
    if not task_ids:
        raise HTTPException(status_code=404, detail="batch_not_found")
    result = await _wait_for_any_tasks(task_ids, wait_seconds, only_actionable=only_actionable)
    return {"batch_id": batch_id, **result}


@app.get("/api/tasks/{task_id}")
async def api_get_task(task_id: str, wait_seconds: int = 0) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    if wait_seconds > 0 and task["status"] in ("queued", "running"):
        res = await _wait_for_any_tasks([task_id], wait_seconds, only_actionable=True)
        return res["tasks"][task_id]
    return task


@app.post("/api/tasks/{task_id}/chat-sync")
async def api_chat_sync(task_id: str, body: ChatSyncInput) -> dict[str, Any]:
    if not store.set_chat_sync(task_id, body.chat_sync):
        raise HTTPException(status_code=409, detail="Expected an open task or leader")
    _broadcast({"type": "chat_sync", "task_id": task_id})
    return {"chat_sync": body.chat_sync}


@app.post("/api/tasks/{task_id}/answer")
async def api_answer_followup(task_id: str, body: ControlInput) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    if task["status"] != "waiting_followup":
        raise HTTPException(status_code=409, detail="not_waiting")
    store.add_event(task_id, "followup_answer", {"answer": body.text}, delivered_to_dot=0)
    store.set_task_status(task_id, "running")
    await _notify_dot(task["channel"])
    _broadcast({"type": "followup_answer", "task_id": task_id})
    return {"ok": True}


@app.post("/api/tasks/{task_id}/supplement")
async def api_supplement(task_id: str, body: ControlInput) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    if task["status"] not in ("running", "stalled", "queued", "waiting_followup"):
        raise HTTPException(status_code=409, detail="task_closed")
    for f in body.files:
        store.save_artifact(task_id, "to_dot", f.filename, f.content_b64, f.description)
    store.add_event(
        task_id,
        "supplement",
        {"instruction": body.text, "mode": body.mode, "attached_files": [f.filename for f in body.files]},
        delivered_to_dot=0,
    )
    if body.mode == "immediate":
        await _notify_dot(task["channel"])
    _broadcast({"type": "supplement", "task_id": task_id})
    return {"ok": True}


@app.post("/api/tasks/{task_id}/cancel")
async def api_cancel(task_id: str, body: CancelInput) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    store.set_task_status(task_id, "cancelled", superseded_by=body.superseded_by, cancel_reason=body.reason)
    store.add_event(
        task_id,
        "cancel_request",
        {"superseded_by": body.superseded_by, "reason": body.reason},
        delivered_to_dot=0,
    )
    await _notify_dot(task["channel"])
    await _notify_agent(task_id, {"type": "cancelled", "task_id": task_id})
    return {"ok": True}


@app.get("/api/tasks/{task_id}/artifacts/{filename}")
async def api_download_artifact(task_id: str, filename: str) -> dict[str, Any]:
    art = store.get_artifact(task_id, "from_dot", filename)
    if not art:
        raise HTTPException(status_code=404, detail="artifact_not_found")
    return art


@app.get("/api/push")
async def api_push_messages(channel: str = "default", limit: int = 20) -> dict[str, Any]:
    return {"messages": store.list_push_messages(channel=channel, limit=limit)}


@app.get("/api/events")
async def api_sse_events():
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    sse_subscribers.append(q)

    async def stream():
        try:
            while True:
                item = await q.get()
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
        finally:
            sse_subscribers.remove(q)

    return StreamingResponse(stream(), media_type="text/event-stream")


def dashboard_url() -> str:
    host = "127.0.0.1" if HOST == "0.0.0.0" else HOST
    if ":" in host:
        host = "[::1]" if host == "::" else f"[{host}]"
    return f"http://{host}:{PORT}/"


def main() -> None:
    print(f"Dashboard: {dashboard_url()}", flush=True)
    # Open dashboards hold an SSE stream, so cap how long Ctrl+C waits for them.
    uvicorn.run(app, host=HOST, port=PORT, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
