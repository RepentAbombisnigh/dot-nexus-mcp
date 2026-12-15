# dot-nexus-mcp

[English](README.md) | [한국어](README.ko.md) | [中文](README.zh.md)

A hybrid custom MCP server bridging **ChatGPT Dot** and local coding agents (**Claude Code, Cursor, Codex**).

It combines the reliable bridge infrastructure of [`uezo/dots-bridge`](https://github.com/uezo/dots-bridge) (SQLite WAL persistence, idempotency, cancellation, SSE, proactive push) with the multi-subagent orchestration of [`gulagala001/DotMCP`](https://github.com/gulagala001/DotMCP) (up to 6 parallel subagents, model/reasoning/environment directives, file transfer).

**Zero Tailscale, zero ngrok, and zero inbound webhooks — powered exclusively by OpenAI Secure MCP Tunnel (`tunnel-client`).**

---

## Disclaimer & Acceptable Use

- **Unofficial Project:** This is an independent, unofficial open-source community project and is **not affiliated with, endorsed by, or sponsored by OpenAI**.
- **Standard Protocol Only:** This tool relies solely on the standard Model Context Protocol (MCP) and the official OpenAI Secure MCP Tunnel. It does not reverse-engineer private endpoints or bypass authentication.
- **Compliance with ToS:** Intended strictly for **personal local development workflows**. Do **not** use this project to resell/proxy ChatGPT subscriptions or run excessive 24/7 automated polling loops that may violate OpenAI's Terms of Service.
- **Security:** Never commit `tunnel-client.yaml`, `*.key`, `dot_nexus.db`, or `.nexus_store/` to any public repository.

---

## Architecture

```text
[Local Main Agent (Claude Code / Cursor / Codex)]
        │  (stdio MCP: dot-nexus-agent)
        ▼
[dot-nexus-mcp Core Server (127.0.0.1:8765, SQLite WAL + Disk Store + SSE)]
        ▲
        │  (Local HTTP: http://127.0.0.1:8765/dot/mcp)
[openai/tunnel-client] ──(Outbound HTTPS 443)──▶ [OpenAI Secure MCP Tunnel] ──▶ [ChatGPT Dot]
```

## Key Features (v0.2)

- **Zero Inbound Ports / Zero Webhooks:** Binds strictly to `127.0.0.1` and uses race-free (`asyncio.Condition`) in-tunnel long-polling (`poll_tasks`).
- **Parallel Subagent Orchestration + `wait_any`:** Dispatch up to 6 parallel Dot subagents with explicit `model`, `reasoning_effort`, and `environment` directives. `get_task_status` and `get_batch_status` wake up **immediately** as soon as any lane finishes or asks a follow-up while the other lanes keep running.
- **Disk-Backed Artifacts:** Attached and generated files are stored on disk under `.nexus_store/` with SHA-256 metadata in SQLite so the DB stays fast and lightweight.
- **Auto-Recovery & Pruning:** Background janitor automatically marks silent/stuck `running` tasks as `timed_out` (default: 10 min) and prunes old terminal records + artifact folders (default: 30 days).
- **CLI Entrypoints:** Run directly with `dot-nexus-server` and `dot-nexus-agent` on both Windows and macOS/Linux.

---

## Quick Start

### 1. Install & Run Core Server

**macOS / Linux:**
```bash
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp

uv venv && source .venv/bin/activate
uv pip install -e .
dot-nexus-server
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp

uv venv
.\.venv\Scripts\Activate.ps1
uv pip install -e .
dot-nexus-server
```

**Windows (Git Bash / UCRT64):**
```bash
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp

uv venv && source .venv/Scripts/activate
uv pip install -e .
dot-nexus-server
```

### 2. Configure OpenAI Secure MCP Tunnel
1. Create a tunnel in **OpenAI Platform → Settings → Tunnels** and copy your `tunnel_id`.
2. Create a Restricted API Key with **Tunnels (Read + Use)** permissions only, and save it to `~/.config/tunnel-client/runtime.key` (`chmod 600` on macOS/Linux).
3. Create your local config and start the tunnel:
```bash
cp tunnel-client.yaml.example tunnel-client.yaml
# Edit tunnel-client.yaml with your runtime.key path and tunnel_id

# macOS: brew install openai/tools/tunnel-client
# Windows: download tunnel-client binary from OpenAI's official release
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. Connect to ChatGPT Dot
1. Go to **ChatGPT → Connectors / Plugins → Add custom MCP server**.
2. Select **Tunnel** as the connection method and attach your `tunnel_id`.
3. Start the worker loop in Dot:

> Verify the `dot-nexus-mcp` connection using `get_current_user`, then repeatedly call `poll_tasks(channel="default", wait_seconds=25)` to receive local tasks.
> - When multiple `new_tasks` arrive, dispatch native subagents in parallel according to each task's `model`, `reasoning_effort`, and `environment`.
> - Read any `attached_files` via `download_attached_file`, report progress with `report_progress(idempotency_key)`, ask clarifications via `ask_followup`, upload outputs via `upload_artifact`, and always finish with `reply_to_app`.

### 4. Register in Local Main Agent (Claude Code / Cursor)
```json
{
  "mcpServers": {
    "dot-nexus": {
      "command": "uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/dot-nexus-mcp", "dot-nexus-agent"]
    }
  }
}
```
