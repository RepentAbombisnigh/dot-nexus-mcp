# dot-nexus-mcp

[English](README.md) | [한국어](README.ko.md) | [中文](README.zh.md)

一个用于连接 **ChatGPT Dot** 与本地编程 Agent（**Claude Code / Cursor / Codex**）的混合自定义 MCP 服务器。

本项目融合了 [`uezo/dots-bridge`](https://github.com/uezo/dots-bridge) 的高可靠桥接基础设施（SQLite WAL 持久化、幂等性、任务取消、SSE、主动推送）与 [`gulagala001/DotMCP`](https://github.com/gulagala001/DotMCP) 的多子代理编排能力（最多 6 路并发子代理、模型/推理强度/运行环境指定、文件收发）。

**无需 Tailscale、无需 ngrok、无需入站 Webhook —— 仅使用官方 OpenAI Secure MCP Tunnel（`tunnel-client`）。**

---

## 免责声明与合规说明

- **非官方项目：** 本项目为独立的开源社区项目，**与 OpenAI 无任何官方关联、背书或赞助关系**。
- **仅基于标准协议：** 本工具仅使用标准 Model Context Protocol (MCP) 与官方 OpenAI Secure MCP Tunnel，不包含任何私有接口逆向或认证绕过逻辑。
- **遵守服务条款（ToS）：** 仅限**个人本地开发辅助**使用。请勿将本项目用于 ChatGPT 订阅转售/代理（Proxy/Reselling），或运行 24 小时高频自动化轮询等可能违反 OpenAI 服务条款的用途。
- **安全提示：** 切勿将 `tunnel-client.yaml`、`*.key`、`dot_nexus.db` 或 `.nexus_store/` 提交到任何公开仓库。

---

## 系统架构

```text
[本地主 Agent (Claude Code / Cursor / Codex)]
        │  (stdio MCP: dot-nexus-agent)
        ▼
[dot-nexus-mcp 核心服务 (127.0.0.1:8765, SQLite WAL + 磁盘存储 + SSE)]
        ▲
        │  (本地 HTTP: http://127.0.0.1:8765/dot/mcp)
[openai/tunnel-client] ──(仅出站 HTTPS 443)──▶ [OpenAI Secure MCP Tunnel] ──▶ [ChatGPT Dot]
```

## 核心特性 (v0.2)

- **零入站端口 / 零 Webhook：** 仅监听 `127.0.0.1`，采用基于 `asyncio.Condition` 的无竞态长轮询（`poll_tasks`）。
- **并发子代理编排 + `wait_any`：** 最多同时派发 6 个 Dot 子代理；`get_task_status` 与 `get_batch_status` 支持并发等待，**其余子代理继续运行时，只要任意一路完成或提出追问即刻返回**。
- **磁盘文件存储：** 附件与产出文件直接落盘至 `.nexus_store/`，SQLite 仅保存路径、大小与 SHA-256 校验和，保持数据库轻快。
- **卡死自动恢复与定期清理：** 后台 Janitor 自动将超时无响应的 `running` 任务标记为 `timed_out`（默认 10 分钟），并定期清理过期记录与文件（默认 30 天）。
- **跨平台 CLI 入口：** 在 Windows 与 macOS/Linux 上均可直接通过 `dot-nexus-server` 与 `dot-nexus-agent` 启动。

---

## 快速开始

### 1. 安装并启动核心服务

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

### 2. 配置 OpenAI Secure MCP Tunnel
1. 在 **OpenAI Platform → Settings → Tunnels** 中创建新隧道并复制 `tunnel_id`。
2. 在 **API Keys** 中创建仅包含 **Tunnels (Read + Use)** 权限的受限密钥（Restricted Key），保存至 `~/.config/tunnel-client/runtime.key`。
3. 创建本地配置文件并启动隧道：
```bash
cp tunnel-client.yaml.example tunnel-client.yaml
# 在 tunnel-client.yaml 中填入 runtime.key 路径与 tunnel_id

# macOS: brew install openai/tools/tunnel-client
# Windows: 从 OpenAI 官方发布页下载 tunnel-client
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. 在 ChatGPT Dot 中连接 MCP
1. 打开 **ChatGPT → Connectors / Plugins → Add custom MCP server**。
2. 连接方式选择 **Tunnel**，并绑定上述 `tunnel_id`。
3. 在 Dot 对话框中输入以下指令以启动监听循环：

> 请先调用 `get_current_user` 确认 `dot-nexus-mcp` 连接状态，然后循环调用 `poll_tasks(channel="default", wait_seconds=25)` 接收本地任务。
> - 当收到多个 `new_tasks` 时，按各任务的 `model`、`reasoning_effort` 和 `environment` 并发派发原生子代理执行。
> - 若存在 `attached_files`，请通过 `download_attached_file` 读取；进度通过 `report_progress(idempotency_key)` 上报；需确认信息时调用 `ask_followup`；产出文件通过 `upload_artifact` 上传；最终结果务必通过 `reply_to_app` 返回。

### 4. 在本地主 Agent（Claude Code / Cursor）中注册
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
