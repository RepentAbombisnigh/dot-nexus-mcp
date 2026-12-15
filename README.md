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
- **Security:** Never commit `tunnel-client.yaml`, `*.key`, or `dot_nexus.db` to any public repository.

---

## Architecture

```text
[Local Main Agent (Claude Code / Cursor / Codex)]
        │  (stdio MCP: agent_mcp.py)
        ▼
[dot-nexus-mcp Core Server (127.0.0.1:8765, SQLite WAL + SSE)]
        ▲
        │  (Local HTTP: http://127.0.0.1:8765/dot/mcp)
[openai/tunnel-client] ──(Outbound HTTPS 443)──▶ [OpenAI Secure MCP Tunnel] ──▶ [ChatGPT Dot]
```

## Key Features

- **Zero Inbound Ports / Zero Webhooks:** Binds strictly to `127.0.0.1` and uses in-tunnel long-polling (`poll_tasks`) for bidirectional real-time communication.
- **Parallel Subagent Orchestration:** Dispatch up to 6 parallel Dot subagents with explicit `model`, `reasoning_effort`, and `environment` directives.
- **Reliable Bridge:** SQLite (WAL) persistence, `idempotency_key` deduplication, `superseded_by` cancellation, interactive follow-ups, and mid-flight supplement instructions.
- **Files & Push:** Bidirectional file artifact transfer, proactive push messages (`send_to_app`), and local SSE stream (`/api/events`).

---

## Quick Start

### 1. Install & Run Core Server
```bash
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp

uv venv && source .venv/bin/activate
uv pip install -e .
python server.py
```

### 2. Configure OpenAI Secure MCP Tunnel
1. Create a tunnel in **OpenAI Platform → Settings → Tunnels** and copy your `tunnel_id`.
2. Create a Restricted API Key with **Tunnels (Read + Use)** permissions only, and save it to `~/.config/tunnel-client/runtime.key` (`chmod 600`).
3. Create your local config and start the tunnel:
```bash
cp tunnel-client.yaml.example tunnel-client.yaml
# Edit tunnel-client.yaml with your runtime.key path and tunnel_id

brew install openai/tools/tunnel-client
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
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/dot-nexus-mcp", "python", "agent_mcp.py"]
    }
  }
}
```
