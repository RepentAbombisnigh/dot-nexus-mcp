import base64
import os
from pathlib import Path
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

BRIDGE_URL = os.getenv("DOT_NEXUS_BRIDGE_URL", "http://127.0.0.1:8765")
mcp = FastMCP("dot-nexus-agent")


def _encode_files(file_paths: list[str] | None) -> list[dict[str, str]]:
    encoded = []
    for raw in file_paths or []:
        p = Path(raw).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"File not found: {raw}")
        encoded.append({
            "filename": p.name,
            "content_b64": base64.b64encode(p.read_bytes()).decode("ascii"),
            "description": str(p),
        })
    return encoded


@mcp.tool()
async def dispatch_tasks(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Dispatch 1 to 6 parallel tasks to ChatGPT Dot native subagents via OpenAI Secure MCP Tunnel.
    Each task needs "prompt" and may set "lane_id", "channel", "file_paths", "model" (a model id or "auto"),
    "reasoning_effort" (auto, low, medium, high, xhigh, max, ultra, persistent) and
    "environment" (auto, local, cloud_computer, cloud_browser, pure_reasoning).
    Choose chat_sync (silent by default, summary or full) to request visible Dot chat updates.
    Set is_leader=true to delegate to tracked workers and synthesize their results.
    Model and effort are requests: Dot applies them when the account supports them.
    Returns batch_id and created task_ids.
    """
    if not (1 <= len(tasks) <= 6):
        raise ValueError("tasks must contain between 1 and 6 items.")

    payload_tasks = []
    for t in tasks:
        item = {
            "chat_sync": t.get("chat_sync", "silent"),
            "is_leader": t.get("is_leader", False),
            "prompt": t["prompt"],
            "lane_id": t.get("lane_id"),
            "channel": t.get("channel", "default"),
            "model": t.get("model", "auto"),
            "reasoning_effort": t.get("reasoning_effort", "auto"),
            "environment": t.get("environment", "auto"),
            "files": _encode_files(t.get("file_paths")),
        }
        payload_tasks.append(item)

    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(f"{BRIDGE_URL}/api/tasks/dispatch", json={"tasks": payload_tasks})
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def get_task_status(
    task_ids: list[str],
    wait_seconds: int = 20,
    only_actionable: bool = True,
) -> dict[str, Any]:
    """
    Watch multiple task_ids concurrently (wait_any).
    Returns immediately as soon as ANY task finishes, asks a follow-up question, cancels, or times out,
    while the other parallel lanes continue running.
    """
    async with httpx.AsyncClient(timeout=65.0) as client:
        r = await client.post(
            f"{BRIDGE_URL}/api/tasks/wait",
            json={
                "task_ids": task_ids,
                "wait_seconds": wait_seconds,
                "only_actionable": only_actionable,
            },
        )
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def get_batch_status(
    batch_id: str,
    wait_seconds: int = 20,
    only_actionable: bool = True,
) -> dict[str, Any]:
    """
    Watch all parallel tasks in a batch_id concurrently (wait_any).
    Returns immediately as soon as ANY lane in the batch finishes or needs a follow-up answer.
    """
    async with httpx.AsyncClient(timeout=65.0) as client:
        r = await client.get(
            f"{BRIDGE_URL}/api/batches/{batch_id}",
            params={"wait_seconds": wait_seconds, "only_actionable": only_actionable},
        )
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def answer_followup(task_id: str, answer: str) -> dict[str, Any]:
    """Answer a clarifying question raised by a Dot subagent."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(f"{BRIDGE_URL}/api/tasks/{task_id}/answer", json={"text": answer})
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def supplement_task(task_id: str, instruction: str, file_paths: list[str] | None = None, mode: str = "immediate") -> dict[str, Any]:
    """Send instructions or files. Use immediate for priority or queued for the next step boundary."""
    files = _encode_files(file_paths)
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{BRIDGE_URL}/api/tasks/{task_id}/supplement",
            json={"text": instruction, "files": files, "mode": mode},
        )
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def cancel_task(task_id: str, superseded_by: str | None = None, reason: str = "") -> dict[str, Any]:
    """Cancel an active Dot task, optionally pointing to a newer replacement task_id."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{BRIDGE_URL}/api/tasks/{task_id}/cancel",
            json={"superseded_by": superseded_by, "reason": reason},
        )
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def download_artifact(task_id: str, filename: str, dest_dir: str = "./dot_artifacts") -> dict[str, Any]:
    """Download a file artifact generated by a Dot subagent and save it locally."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{BRIDGE_URL}/api/tasks/{task_id}/artifacts/{filename}")
        r.raise_for_status()
        art = r.json()

    out_dir = Path(dest_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(art["filename"]).name
    out_path = out_dir / safe_name
    out_path.write_bytes(base64.b64decode(art["content_b64"]))
    return {
        "saved_to": str(out_path),
        "size_bytes": art.get("size_bytes", 0),
        "sha256": art.get("sha256", ""),
        "description": art.get("description", ""),
    }


@mcp.tool()
async def read_push_messages(channel: str = "default", limit: int = 20) -> dict[str, Any]:
    """Read proactive push messages sent from Dot via send_to_app."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{BRIDGE_URL}/api/push", params={"channel": channel, "limit": limit})
        r.raise_for_status()
        return r.json()


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
