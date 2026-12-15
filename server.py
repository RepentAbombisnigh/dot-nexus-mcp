import asyncio
import json
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from storage import NexusStorage

app = FastAPI(title="dot-nexus-mcp")
store = NexusStorage()

dot_wake_events: dict[str, asyncio.Event] = {}
agent_wake_events: dict[str, asyncio.Event] = {}
sse_subscribers: list[asyncio.Queue] = []


def _get_dot_event(channel: str) -> asyncio.Event:
    return dot_wake_events.setdefault(channel, asyncio.Event())


def _get_agent_event(task_id: str) -> asyncio.Event:
    return agent_wake_events.setdefault(task_id, asyncio.Event())


def _notify_dot(channel: str) -> None:
    ev = _get_dot_event(channel)
    ev.set()


def _notify_agent(task_id: str, event_payload: dict[str, Any]) -> None:
    ev = _get_agent_event(task_id)
    ev.set()
    for q in list(sse_subscribers):
        try:
            q.put_nowait(event_payload)
        except asyncio.QueueFull:
            pass


DOT_MCP_TOOLS = [
    {
        "name": "get_current_user",
        "description": "Check tunnel connection health and local dot-nexus-mcp bridge status.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "poll_tasks",
        "description": (
            "Long-poll for new subagent tasks, follow-up answers, supplement instructions, or cancel requests "
            "over OpenAI Secure MCP Tunnel without webhooks. Returns immediately when work arrives."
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
        "description": "Send an idempotent progress update for a running task/subagent lane.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "message": {"type": "string"},
                "idempotency_key": {"type": "string"},
                "lane_id": {"type": "string"},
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
        "description": "Upload a generated file/diff/report from Dot back to the local workspace (base64 encoded).",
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


async def _handle_dot_tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "get_current_user":
        return {
            "status": "connected",
            "bridge": "dot-nexus-mcp",
            "transport": "openai-secure-mcp-tunnel",
            "timestamp": time.time(),
        }

    if name == "poll_tasks":
        channel = args.get("channel", "default")
        wait_seconds = min(max(int(args.get("wait_seconds", 25)), 0), 55)
        limit = min(max(int(args.get("limit", 6)), 1), 6)

        payload = store.claim_pending_for_dot(channel=channel, limit=limit)
        if payload["new_tasks"] or payload["control_events"] or wait_seconds == 0:
            return payload

        ev = _get_dot_event(channel)
        ev.clear()
        try:
            await asyncio.wait_for(ev.wait(), timeout=wait_seconds)
        except asyncio.TimeoutError:
            pass
        return store.claim_pending_for_dot(channel=channel, limit=limit)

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

    if name == "report_progress":
        inserted = store.add_event(
            task_id=args["task_id"],
            event_type="progress",
            payload={"message": args["message"], "lane_id": args.get("lane_id")},
            idempotency_key=args["idempotency_key"],
        )
        if inserted:
            _notify_agent(args["task_id"], {"type": "progress", "task_id": args["task_id"], "message": args["message"]})
        return {"ok": True, "deduplicated": not inserted}

    if name == "ask_followup":
        inserted = store.add_event(
            task_id=args["task_id"],
            event_type="followup_question",
            payload={"question": args["question"]},
            idempotency_key=args["idempotency_key"],
        )
        store.set_task_status(args["task_id"], "waiting_followup")
        if inserted:
            _notify_agent(args["task_id"], {"type": "followup_question", "task_id": args["task_id"], "question": args["question"]})
        return {"ok": True, "status": "waiting_followup"}

    if name == "upload_artifact":
        store.save_artifact(
            task_id=args["task_id"],
            direction="from_dot",
            filename=args["filename"],
            content_b64=args["content_base64"],
            description=args.get("description", ""),
        )
        _notify_agent(args["task_id"], {"type": "artifact_uploaded", "task_id": args["task_id"], "filename": args["filename"]})
        return {"ok": True, "filename": args["filename"]}

    if name == "reply_to_app":
        store.set_task_status(args["task_id"], "completed", final_answer=args["final_answer"])
        store.add_event(args["task_id"], "final_answer", {"final_answer": args["final_answer"]})
        _notify_agent(args["task_id"], {"type": "completed", "task_id": args["task_id"], "final_answer": args["final_answer"]})
        return {"ok": True, "status": "completed"}

    if name == "cancel_request":
        store.set_task_status(
            args["task_id"],
            "cancelled",
            superseded_by=args.get("superseded_by"),
            cancel_reason=args.get("reason", ""),
        )
        _notify_agent(args["task_id"], {"type": "cancelled", "task_id": args["task_id"]})
        return {"ok": True, "status": "cancelled"}

    if name == "send_to_app":
        channel = args.get("channel", "default")
        msg_id = store.add_push_message(channel, args["message"], args.get("metadata", {}))
        _notify_agent("push", {"type": "push_message", "id": msg_id, "channel": channel, "message": args["message"]})
        return {"ok": True, "message_id": msg_id}

    raise ValueError(f"Unknown tool: {name}")


@app.post("/dot/mcp")
async def dot_mcp_endpoint(request: Request) -> JSONResponse:
    body = await request.json()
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
                "serverInfo": {"name": "dot-nexus-mcp", "version": "0.1.0"},
            },
        })

    if method in ("notifications/initialized", "ping"):
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": DOT_MCP_TOOLS}})

    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments") or {}
        try:
            result = await _handle_dot_tool_call(tool_name, tool_args)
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


class FileAttachment(BaseModel):
    filename: str
    content_b64: str
    description: str = ""


class TaskSpec(BaseModel):
    prompt: str
    lane_id: str | None = None
    channel: str = "default"
    model: str = "auto"
    reasoning_effort: str = Field(default="medium", pattern="^(low|medium|high|xhigh)$")
    environment: str = Field(default="auto", pattern="^(auto|local|cloud_computer|cloud_browser|pure_reasoning)$")
    files: list[FileAttachment] = Field(default_factory=list)


class DispatchRequest(BaseModel):
    tasks: list[TaskSpec] = Field(min_length=1, max_length=6)


class ControlInput(BaseModel):
    text: str
    files: list[FileAttachment] = Field(default_factory=list)


class CancelInput(BaseModel):
    superseded_by: str | None = None
    reason: str = ""


@app.post("/api/tasks/dispatch")
async def api_dispatch(req: DispatchRequest) -> dict[str, Any]:
    specs = [t.model_dump() for t in req.tasks]
    batch_id, created = store.create_tasks(specs)
    for c in created:
        _notify_dot(c["channel"])
    return {"batch_id": batch_id, "tasks": created}


@app.get("/api/tasks/{task_id}")
async def api_get_task(task_id: str, wait_seconds: int = 0) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    if wait_seconds > 0 and task["status"] in ("queued", "running"):
        ev = _get_agent_event(task_id)
        ev.clear()
        try:
            await asyncio.wait_for(ev.wait(), timeout=min(wait_seconds, 55))
        except asyncio.TimeoutError:
            pass
        task = store.get_task(task_id)
    return task


@app.post("/api/tasks/{task_id}/answer")
async def api_answer_followup(task_id: str, body: ControlInput) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    store.add_event(task_id, "followup_answer", {"answer": body.text}, delivered_to_dot=0)
    store.set_task_status(task_id, "running")
    _notify_dot(task["channel"])
    return {"ok": True}


@app.post("/api/tasks/{task_id}/supplement")
async def api_supplement(task_id: str, body: ControlInput) -> dict[str, Any]:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task_not_found")
    for f in body.files:
        store.save_artifact(task_id, "to_dot", f.filename, f.content_b64, f.description)
    store.add_event(
        task_id,
        "supplement",
        {"instruction": body.text, "attached_files": [f.filename for f in body.files]},
        delivered_to_dot=0,
    )
    _notify_dot(task["channel"])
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
    _notify_dot(task["channel"])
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


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765)
