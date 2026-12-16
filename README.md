# dot-nexus-mcp

**English** | [한국어](README.ko.md) | [中文](README.zh.md)

[Open the task dashboard](http://127.0.0.1:8765/) on the computer running the server.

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

## Choose an environment

Use **New task → Environment** for each task. For example, choose **My connected computer** and **Summary** to review a quote on an authorized PC and request a concise chat update.

| Dashboard | `environment` | Example |
| --- | --- | --- |
| Let Dot choose | `auto` | Let Dot decide which tools to use |
| My connected computer | `local` | Use apps or files on an already connected and authorized PC |
| Cloud computer | `cloud_computer` | Process attachments in a remote workspace |
| Cloud browser | `cloud_browser` | Research websites in a remote browser |
| Reasoning only | `pure_reasoning` | Analyze supplied text without additional tools |

Open the dashboard on the server computer regardless of this choice. Selecting `local` grants no device access. Availability depends on the account and connections. Task details show the requested environment. Check Dot’s first progress report for the actual environment when known.

## Dot chat sync

Choose **New task → Dot chat sync** or change it at the top of an open task.

| Mode | Requested messages in the current Dot conversation |
| --- | --- |
| Silent (default) | Dashboard reporting only |
| Summary | Start, milestones, questions and a concise result |
| Full | Assignment, worker roles and updates, additional instructions, questions, cancellations and final answers |

A leader’s preference applies to active and future workers. Changes reach Dot on the next task-specific MCP response. Earlier events are not replayed. Full may leave task details in chat. Choose Silent for sensitive work. Dot still receives the task over MCP in Silent mode.

Dot authors the visible messages. Nexus cannot guarantee that the host displays or retains them. Check the dashboard for the task record. Restart the updated server and resend the starter in step 4.

Example `dispatch_tasks` arguments

```json
{"tasks":[{"prompt":"Compare the attached quotes","is_leader":true,"environment":"local","chat_sync":"summary"}]}
```

## Leaders and workers

Choose **New task → Mode → Create leader** or pass `is_leader: true` to `dispatch_tasks`. Give the leader a goal, such as comparing prices and lead times to shortlist two suppliers. The sidebar creates a group immediately.

- Select the leader for overall progress. **Active workers** shows each role and latest update. Select a worker to send it instructions directly.
- Expand **Worker history** for completed, cancelled and timed-out runs. Default retention is 30 days. Give each new run a distinct worker ID, even for the same role.
- **Persistent** requests a reasoning effort subject to account support. Check the reported effort for actual use.

### Automatic worker tracking

- Send the leader’s `task_id` and a unique `worker_id` on the first progress report, question, artifact upload, completion or cancellation. Reuse the returned worker `task_id`. Use a new ID for every new run.
- Include `assigned_workers` in the leader’s `report_progress` to catch missing first reports. Explicit `register_worker` remains supported. A worker that is neither announced nor observed cannot be tracked.
- **Caller ID observed** shows the identifier type seen by this server. If a write has a different ID of the same type as the leader’s claim, the bridge can track it separately. Dedicated worker IDs can also work without a leader baseline. Check the source in worker details. Use explicit `worker_id` when threads are shared or IDs rotate.
- A write sent to a leader with no `worker_id` and no recognizable caller is still credited to the leader, but the response includes `worker_id_hint`. A worker that sees it should resend with its assigned `worker_id`. The leader can ignore it.
- After three minutes without a report the worker becomes **Stalled**. Inspect `stalled_workers` in the leader’s `check_controls`, `report_progress` or `get_task` response. Fresh progress or an uploaded artifact restores running status until the ten-minute timeout. Waiting for a human pauses the clock. Polls and duplicate progress do not count. Transitions happen on the next scheduled check.
- Restart after updating, refresh MCP tools and resend the step 4 starter. Verify the actual identifiers supplied by your Dot connection.

Example leader `report_progress` arguments

```json
{
  "task_id": "task_LEADER",
  "message": "Checking prices and delivery dates",
  "idempotency_key": "assigned-1",
  "assigned_workers": [
    {"worker_id":"pricing-1", "name":"Pricing", "assignment":"Compare unit prices"},
    {"worker_id":"dates-1", "name":"Delivery", "assignment":"Check arrival dates"}
  ]
}
```

[ChatGPT metadata](https://developers.openai.com/plugins/reference) identifies conversations with `openai/session`. This is never used as a worker ID. The bridge can correlate [Codex thread metadata](https://github.com/openai/codex/blob/main/codex-rs/tui/src/dynamic_tools_mcp.rs) (`threadId` or `x-codex-turn-metadata.thread_id`). It stores a leader-scoped hash of client identifiers and does not use them for authentication.

### When a worker stops reporting

- **Stalled at three minutes** — The server requests a leader review. The leader checks progress and files, then tries to resume the original worker. Fresh activity clears the alert.
- **Timed out at ten minutes** — The leader reviews partial results, then finishes the missing work directly or assigns it once to a new worker if safe. Uncertain external actions such as sending a message, making a payment or deleting data require clarification before repeating them.
- The leader records a verified summary or a replacement task ID with `resolve_worker_recovery` before final synthesis. The leader timeline shows the handoff. If the replacement also times out, the leader takes over directly.
- The server persists outstanding cases and sends `worker_recovery` notices. An active Dot connection is needed to act on them. Reconnect and inspect the task if the leader disconnects. Refresh MCP tools after upgrading.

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

1. Check [organization roles](https://platform.openai.com/settings/organization/people/roles). Creating a tunnel needs Tunnels **Read + Manage**. Running it and selecting it in ChatGPT require **Read + Use**. ChatGPT plugin creation is a separate workspace permission.
2. In the correct organization, open [Tunnels](https://platform.openai.com/settings/organization/tunnels), create `dot-nexus`, associate your ChatGPT workspace, save and copy the `tunnel_id`.
3. In the same organization open [API Keys](https://platform.openai.com/settings/organization/api-keys), create a secret key named `dot-nexus-runtime`, choose **Restricted** and allow only Tunnels **Read + Use**. If unavailable, check your organization and role. Never use an admin key here.
4. Save the key alone as plain text in `.config/tunnel-client/runtime.key` under your personal folder. Restrict access to yourself and verify the extension. Keep the secret out of chat, source control and YAML.
5. Download the client for your OS from Tunnels, extract it and add its directory to PATH. Open a second terminal in this repository. On Windows use the commands below. Edit only the shown section of the copied example, using your actual ID and absolute key path. Skip copying if already configured. Save before running doctor. Once diagnostics pass, keep run active.

```yaml
control_plane:
  tunnel_id: tunnel_YOUR_ID
  api_key: file:C:/Users/YOUR_USER/.config/tunnel-client/runtime.key
```

```powershell
Copy-Item tunnel-client.yaml.example tunnel-client.yaml
notepad.exe .\tunnel-client.yaml
tunnel-client doctor --profile-file .\tunnel-client.yaml --explain
tunnel-client run --profile-file .\tunnel-client.yaml
```

On macOS/Linux use `file:/Users/YOUR_USER/.config/tunnel-client/runtime.key` or `file:/home/YOUR_USER/.config/tunnel-client/runtime.key`. Edit and save the copy after the first command.

```bash
cp tunnel-client.yaml.example tunnel-client.yaml
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. Add it to ChatGPT

1. On ChatGPT web, open [chatgpt.com/plugins](https://chatgpt.com/plugins) and choose **+ → Add custom MCP server**.
2. Under **Connection**, choose **Tunnel** and select your tunnel. This server has no login of its own, so choose no authentication.
3. Read and accept the notice, then choose **Create as a plugin**.

Name the plugin `dot-nexus-mcp`. If the tunnel is missing, try its ID and check workspace association and Use permission. Verify `get_current_user`, `poll_tasks`, `register_worker` and `check_controls` appear. Use the starter below in a Dot conversation with the plugin available.

Open the [task dashboard](http://127.0.0.1:8765/) to create leaders, inspect workers and steer tasks. [Tunnel status](http://127.0.0.1:8080/ui) shows readiness with the sample profile. `/dot/mcp` is the protocol endpoint. For custom ports use the returned `dashboard_url`. If needed paste it into a browser on the server computer. If Dot is idle and not polling, resend step 4.

[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [tunnel-client](https://github.com/openai/tunnel-client) · [ChatGPT MCP](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

> [!TIP]
> Does the form ask for a command, environment variables or passthrough? That is the desktop app's form for local MCP servers. Use the web page above instead.

### 4. Ask Dot to start

Paste this into your Dot chat. The dashboard also has a copy button for it.

> Call get_current_user on dot-nexus-mcp. First show dashboard_url as an “Open task dashboard” link for the computer running the server. Then keep calling poll_tasks(channel="default", wait_seconds=25).
>
> - Follow the latest chat_instruction for each task. Keep reporting to Nexus and post allowed updates as visible messages here. Omit secrets and raw attachments.
> - Include assigned_workers in the leader’s report_progress when delegating. Workers should send the leader task_id and a unique worker_id on first write, then reuse the returned task_id. Inspect stalled_workers and call check_controls(step_complete=true) after each step.
> - Route worker_recovery to the leader. Inspect stalled workers, take over unfinished work on timeout and follow recovery_policy. Record the outcome via resolve_worker_recovery before final synthesis.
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
| `DOT_NEXUS_STALL_SEC` | `180` | Seconds before a worker stalls. Set to 0 to disable the warning |
| `DOT_NEXUS_JANITOR_INTERVAL_SEC` | `60` | Seconds between stall and timeout checks |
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
