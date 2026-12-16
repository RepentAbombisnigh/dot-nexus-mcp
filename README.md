# dot-nexus-mcp

**English** | [한국어](README.ko.md) | [中文](README.zh.md)

**Hand work to ChatGPT Dot from your own computer, up to 6 tasks at once, and collect the answers and files in one place.**

Write tasks in a local web dashboard, or let a coding agent such as Claude Code, Cursor or Codex send them. Dot picks them up through the OpenAI Secure MCP Tunnel, so you do not need ngrok, Tailscale or an open inbound port.

![Leader and workers with live updates and steering](docs/images/team-en.png)

<sub>Screenshots use example data.</sub>

## What you can do

- **Send several tasks together.** Give each one its own model, thinking effort (Light to Persistent), environment and attachments, or let Dot choose. These are requests, so what Dot can apply depends on your account. The task list shows the model and effort Dot reports using.

  ![Creating a leader with Persistent effort](docs/images/leader-en.png)

- **Stay in the loop.** Follow progress, answer Dot's questions, add requests or cancel, while the other tasks keep running.
- **Get results back.** Read the final answer and download the files Dot made. Light and dark themes are included.

  ![A finished task with a downloadable file, in the dark theme](docs/images/answer-dark-en.png)

The dashboard opens in English and can be switched to Korean or Chinese.

## Leaders and workers

Choose **New task → Mode → Create leader** or pass `is_leader: true` to `dispatch_tasks`. Give the leader a goal, such as comparing prices and lead times to shortlist two suppliers. The sidebar creates a group immediately.

- Select the leader for overall progress. **Active workers** shows each role and latest update. Select a worker to send it instructions directly.
- Expand **Worker history** for completed, cancelled and timed-out runs. Default retention is 30 days. Give each new run a distinct worker ID, even for the same role.
- Dot must call `register_worker` for each agent it spawns. Unreported internal agents are invisible. **Persistent** requests a reasoning effort subject to account support. Check the reported effort for actual use.

## Steering during a run

| Mode | Delivery |
| --- | --- |
| Intervene now | Wakes an idle poll and takes priority at the next poll, progress report or control check. |
| Add to queue | Delivered in order at `check_controls(step_complete=true)`. Pending instructions also hold the final reply until Dot can process them. |

**Pending** means stored locally. **Delivered to Dot** means included in a tool response. Look for a progress update confirming action. Dot is asked to check roughly every 15 seconds when possible. A long tool call may delay delivery.

**Upgrading** — Stop the server and back up the database and files. Update the full source, run `uv pip install -e .` in the original environment and restart from the same directory. Columns and indexes are added automatically. Refresh the MCP tool list if needed and resend the step 4 starter.

## Before you start

- Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/)
- A ChatGPT account with Dot that can add custom MCP servers. OpenAI's [help page](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) lists **Business, Enterprise and Edu, on ChatGPT web**. Plus and Pro are not listed. In a workspace, you may need an admin's permission.
- An OpenAI Platform account that can create tunnels

Dot receives only the tasks and files you send. This project does not give Dot access to the rest of your computer.

## Setup

### 1. Start the server

macOS / Linux:

```bash
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp
uv venv
uv pip install -e .
.venv/bin/dot-nexus-server
```

Windows (PowerShell):

```powershell
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp
uv venv
uv pip install -e .
.\.venv\Scripts\dot-nexus-server.exe
```

Open **http://127.0.0.1:8765/** to see the dashboard. Keep the server running.

### 2. Start the tunnel

1. Create a tunnel in [Platform → Tunnels](https://platform.openai.com/settings/organization/tunnels), link it to your ChatGPT workspace, and copy the `tunnel_id`.
2. Create a restricted [API key](https://platform.openai.com/settings/organization/api-keys) with only **Tunnels: Read + Use**, and save it to a file outside this folder.
3. Install `tunnel-client` from the [official releases](https://github.com/openai/tunnel-client/releases).
4. In a second terminal, copy the example config, fill in the `tunnel_id` and key file path, then run:

```bash
cp tunnel-client.yaml.example tunnel-client.yaml
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. Add it to ChatGPT

1. On ChatGPT web, open [chatgpt.com/plugins](https://chatgpt.com/plugins) and choose **+ → Add custom MCP server**.
2. Under **Connection**, choose **Tunnel** and select your tunnel. This server has no login of its own, so choose no authentication.
3. Read and accept the notice, then choose **Create as a plugin**.

> [!TIP]
> Does the form ask for a command, environment variables or passthrough? That is the desktop app's form for local MCP servers. Use the web page above instead.

### 4. Ask Dot to start

Paste this into your Dot chat. The dashboard also has a copy button for it.

> Check the dot-nexus-mcp connection with get_current_user, then keep calling poll_tasks(channel="default", wait_seconds=25) to receive tasks.
>
> - Follow orchestration and steering. Call register_worker for each worker and use its returned task_id for progress and completion. Call check_controls(step_complete=true) after each step and acknowledge all control_events via report_progress.
> - When several new_tasks arrive, run subagents in parallel using each task's model, reasoning_effort and environment. For auto, choose yourself. If a setting is unavailable, use the closest one and tell me.
> - In report_progress and reply_to_app, give the model and effort actually used as used_model and used_effort. If you do not know, leave them out instead of guessing.
> - Read attached_files with download_attached_file and report progress with report_progress.
> - If something is unclear, use ask_followup; the answer arrives in control_events from poll_tasks.
> - Return files with upload_artifact and always finish with reply_to_app.

The dashboard shows **Dot is waiting for tasks** once it works.

## Use it from a coding agent (optional)

Add this to your MCP client to let a local agent send tasks to Dot. The server from step 1 must be running.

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

Tools: `dispatch_tasks`, `get_task_status`, `get_batch_status`, `answer_followup`, `supplement_task`, `cancel_task`, `download_artifact`, `read_push_messages`.

## How it works

```mermaid
flowchart LR
    UI["Web dashboard"] <--> S["dot-nexus-server<br/>127.0.0.1:8765"]
    AG["Claude Code / Cursor / Codex"] <--> S
    S <--> T["tunnel-client"]
    T -->|"outbound HTTPS"| O["OpenAI Secure MCP Tunnel"]
    O <--> D["ChatGPT Dot"]
```

- Dot asks for work with a long poll, so new tasks arrive without a webhook.
- Tasks are kept in SQLite (`dot_nexus.db`) and files in `.nexus_store/`, in the folder you start the server from.
- A running task with no news for 10 minutes is marked as no response. Finished tasks are deleted after 30 days.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DOT_NEXUS_PORT` | `8765` | Server port |
| `DOT_NEXUS_STUCK_TIMEOUT_SEC` | `600` | Silence before a running task is stopped |
| `DOT_NEXUS_PRUNE_DAYS` | `30` | Days to keep finished tasks |

If you change the port, update `tunnel-client.yaml` and set `DOT_NEXUS_BRIDGE_URL` for the agent.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| `No module named 'mcp.server.fastmcp'` | An older install pulled in MCP 2.x. Update the repo and run `uv pip install -e .` again. |
| `field tunnel not found` from `tunnel-client` | The config uses the old layout. Copy `tunnel-client.yaml.example` again. |
| The tunnel is missing in ChatGPT | Link it to the right workspace, check the **Tunnels: Read + Use** role, and keep `tunnel-client` running. |
| The dashboard says Dot is not connected | Dot's loop has stopped. Paste the step 4 text again. |

## Safety and terms

- Unofficial community project, not affiliated with or endorsed by OpenAI.
- The server listens on `127.0.0.1` only and has no login. Do not expose it to a network.
- Task text and attachments are sent to ChatGPT. Do not send secrets.
- Never commit `tunnel-client.yaml`, key files, `dot_nexus.db` or `.nexus_store/`.
- Made for personal use. Do not resell access or run it as a nonstop automated loop against OpenAI's terms.

## Credits

Builds on ideas from [uezo/dots-bridge](https://github.com/uezo/dots-bridge) (reliable messaging) and [gulagala001/DotMCP](https://github.com/gulagala001/DotMCP) (parallel subagents). Licensed under [MIT](LICENSE).
