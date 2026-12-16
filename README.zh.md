# dot-nexus-mcp

[English](README.md) | [한국어](README.ko.md) | **中文**

在运行服务器的电脑上[打开任务面板](http://127.0.0.1:8765/)。

**在自己的电脑上把最多 6 个任务同时交给 ChatGPT Dot，并在一处查看回答和文件。**

你可以在本地网页面板中填写任务，也可以让 Claude Code、Cursor、Codex 等编程代理代为发送。Dot 通过 OpenAI Secure MCP Tunnel 接收任务，因此不需要 ngrok 或 Tailscale，也不用开放入站端口。

![组长和成员的进度与指令](docs/images/team-zh.png)

<sub>截图使用示例数据。</sub>

## 可以做什么

- **一次发送多个任务。** 每个任务都可以单独设置模型、思考强度（Light 到 Persistent）、运行环境和附件，也可以交给 Dot 选择。这些设置是请求，实际能否生效取决于你的账号。任务列表会显示 Dot 报告的实际模型和思考强度。

  ![创建组长并选择 Persistent](docs/images/leader-zh.png)

- **随时参与。** 查看进度、回答 Dot 的提问、补充要求或取消任务，其他任务会继续运行。
- **取回结果。** 阅读最终回答，下载 Dot 生成的文件。支持浅色和深色模式。

  ![深色模式下带有可下载文件的已完成任务](docs/images/answer-dark-zh.png)

面板默认使用英文，可在右上角切换为韩文或中文。

## 选择运行环境

在**发送新任务 → 运行环境**中分别选择。例如，选择**已连接的我的电脑**和 **Summary**，即可请求在授权电脑上查看报价并在聊天中汇报摘要。

| 面板选项 | `environment` | 示例 |
| --- | --- | --- |
| 由 Dot 选择 | `auto` | 让 Dot 选择环境和工具 |
| 已连接的我的电脑 | `local` | 使用已连接且已授权的电脑上的应用和文件 |
| 云电脑 | `cloud_computer` | 在远程工作空间处理附件 |
| 云端浏览器 | `cloud_browser` | 使用远程浏览器查找资料 |
| 仅推理 | `pure_reasoning` | 无需额外工具，分析提供的文本 |

无论选择哪种环境，均在运行服务器的电脑上打开面板。选择 `local` 本身不会授予设备访问权限。可用环境取决于账号和连接状态。详情显示请求的环境，实际环境请查看 Dot 的首次进度报告。

## Dot 聊天同步

在**发送新任务 → Dot 聊天同步**中选择，也可在进行中的任务详情顶部更改。

| 模式 | 请求在当前 Dot 对话显示的内容 |
| --- | --- |
| Silent（默认） | 仅在面板汇报 |
| Summary | 开始、关键进度、问题和结果摘要 |
| Full | 任务指令、成员职责和进度、追加指令、提问、取消和最终答复 |

组长设置适用于活跃成员及以后注册的成员。更改在下次任务相关的 MCP 响应中传递，不补发旧记录。Full 可能将工作内容保留在对话中，敏感任务建议选择 Silent。Silent 下 Dot 仍会通过 MCP 收到任务数据。

可见消息由 Dot 编写，Nexus 无法保证显示或保存。请在面板查看任务记录。更新后重启服务，并重新发送第 4 步的启动说明。

`dispatch_tasks` 请求示例

```json
{"tasks":[{"prompt":"Compare the attached quotes","is_leader":true,"environment":"local","chat_sync":"summary"}]}
```

## 组长和成员

选择 **发送新任务 → 任务模式 → 创建组长**，或在 `dispatch_tasks` 中设置 `is_leader: true`。输入目标后发送，左侧自动创建分组。

- 点击组长查看整体进度。**活跃成员**显示职责及最新进展，点击成员可单独发送指令。
- 展开**成员历史**查看已完成、已取消或超时的记录，默认保留 30 天。即使角色相同，每次新运行也应使用新的成员 ID。
- **Persistent** 是推理强度请求，能否使用取决于账号，以实际报告为准。

### 自动跟踪成员

- 首次提交进度、问题、文件、结果或取消请求时，传入组长 `task_id` 和本次运行的 `worker_id` 即可自动注册。后续使用返回的成员 `task_id`。每次新运行请使用新 ID。
- 组长在分配任务时通过 `report_progress` 发送 `assigned_workers`，即可发现从未汇报的成员。仍支持 `register_worker`。未分配且未汇报的成员无法识别。
- 左侧显示已检测到的调用方 ID 类型。写入时若与组长领取任务时的 ID 同类型但值不同，可作为独立成员跟踪。专用成员 ID 无需组长基准。详情中可查看识别来源。共享线程或 ID 变化时请显式传入 `worker_id`。
- 若写入时没有 `worker_id` 且无法识别调用方，仍会记在组长名下，但响应会包含 `worker_id_hint`。成员应带上分配到的 `worker_id` 重新发送，组长可忽略。
- 默认 3 分钟没有汇报标记为**任务停滞**，组长可在 `check_controls`、`report_progress` 或 `get_task` 的响应中查看 `stalled_workers`。新进展或上传文件后恢复运行，10 分钟无活动则超时。等待用户回答时暂停计时，轮询和重复报告不算进展。状态在下次检查时更新。
- 更新后请重启服务、刷新 MCP 工具并重新发送第 4 步的说明。实际 Dot 连接是否提供独立 ID 需现场确认。

组长 `report_progress` 参数示例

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

[ChatGPT 元数据](https://developers.openai.com/plugins/reference)中的 `openai/session` 是对话 ID，不用于区分成员。支持 [Codex 线程信息](https://github.com/openai/codex/blob/main/codex-rs/tui/src/dynamic_tools_mcp.rs)中的 `threadId` 和 `x-codex-turn-metadata.thread_id`。调用方标识按组长分别哈希保存，不用于身份认证。

### 成员停止汇报后由组长处理

- **停滞 3 分钟** — 服务通知组长检查进度和文件，尝试让原成员继续。恢复汇报后解除提醒。
- **超时 10 分钟** — 保留原记录，组长核实已有结果并完成剩余工作，安全时可重新分配一次。发送消息、付款或删除等操作如无法确认结果，应先询问用户，避免重复执行。
- 组长通过 `resolve_worker_recovery` 记录处理摘要或替代成员任务 ID，再汇总结果。详情页可查看处理记录。替代成员再次超时后由组长直接处理。
- 服务器保存未处理事项并发送 `worker_recovery` 通知。实际处理需要 Dot 在线。组长断开时请重新连接并检查任务。升级后刷新 MCP 工具。

## 工作中调整方向

| 模式 | 传递时间 |
| --- | --- |
| 立即介入 | 唤醒等待中的轮询，在下次轮询、进度报告或指令检查时优先传递。 |
| 加入队列 | 在步骤结束调用 `check_controls(step_complete=true)` 时按顺序传递。仍有未传递的指令时会暂缓最终答复。 |

**等待传递**表示已存入本地。**已传给 Dot** 表示指令已包含在工具响应中，请查看进度报告确认执行情况。系统要求 Dot 尽可能每 15 秒检查一次，耗时工具可能导致延迟。

**更新** — 停止服务，备份数据库及附件，更新全部源码，在原环境运行 `uv pip install -e .`，从原目录重启。列和索引会自动添加。必要时刷新 MCP 工具列表，并重新发送第 4 步的启动说明。

## 准备工作

- Python 3.11+ 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)
- 可以使用 Dot 并能添加自定义 MCP 服务器的 ChatGPT 账号。OpenAI [帮助页面](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)列出的支持范围是 **ChatGPT 网页版的 Business、Enterprise 和 Edu**，没有列出 Plus 和 Pro。在工作区中可能需要管理员授权。
- 可以创建隧道的 OpenAI Platform 账号

Dot 只会收到你发送的任务和文件。本项目不会让 Dot 访问电脑上的其他内容。

## 安装

### 1. 启动服务器

macOS / Linux：

```bash
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp
uv venv
uv pip install -e .
.venv/bin/dot-nexus-server
```

Windows（PowerShell）：

```powershell
git clone https://github.com/RepentAbombisnigh/dot-nexus-mcp.git
cd dot-nexus-mcp
uv venv
uv pip install -e .
.\.venv\Scripts\dot-nexus-server.exe
```

打开 **http://127.0.0.1:8765/** 即可看到面板。请保持服务器运行。

### 2. 启动隧道

1. 检查[组织角色](https://platform.openai.com/settings/organization/people/roles)。创建隧道需要 Tunnels **Read + Manage**，运行及在 ChatGPT 中选择隧道需要 **Read + Use**。ChatGPT 工作区的插件创建权限另行管理。
2. 在正确的组织中打开 [Tunnels](https://platform.openai.com/settings/organization/tunnels)，创建 `dot-nexus`，关联 ChatGPT 工作区，保存并复制 `tunnel_id`。
3. 打开同一组织的 [API Keys](https://platform.openai.com/settings/organization/api-keys)，新建名为 `dot-nexus-runtime` 的密钥，选择 **Restricted**，仅允许 Tunnels **Read + Use**。如无此选项，请检查组织和角色。请勿使用管理员密钥。
4. 将密钥单独一行以纯文本保存在个人目录下的 `.config/tunnel-client/runtime.key`，仅允许自己访问并确认扩展名。请勿将密钥放入聊天、代码库或 YAML。
5. 在 Tunnels 页面下载适合系统的客户端，解压并将程序目录加入 PATH。在仓库内打开第二个终端。Windows 使用下方命令，仅修改示例副本中所示的部分，填入实际 ID 和密钥绝对路径。已有配置请跳过复制。保存后运行诊断，通过后保持最后一条命令运行。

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

macOS/Linux 使用 `file:/Users/YOUR_USER/.config/tunnel-client/runtime.key` 或 `file:/home/YOUR_USER/.config/tunnel-client/runtime.key`。执行第一条命令后先编辑并保存副本。

```bash
cp tunnel-client.yaml.example tunnel-client.yaml
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. 添加到 ChatGPT

1. 在 ChatGPT 网页版打开 [chatgpt.com/plugins](https://chatgpt.com/plugins)，选择 **+ → Add custom MCP server**。
2. 在 **Connection** 中选择 **Tunnel**，再选择你的隧道。本服务器没有自己的登录功能，认证请选择无。
3. 阅读并同意提示，然后点击 **Create as a plugin**。

插件命名为 `dot-nexus-mcp`。找不到隧道时可输入 ID 并检查工作区关联和 Use 权限。创建后确认工具列表中有 `get_current_user`、`poll_tasks`、`register_worker` 和 `check_controls`。在能使用该插件的 Dot 会话中发送下方启动说明。

打开[任务面板](http://127.0.0.1:8765/)创建组长、查看成员和发送指令。使用示例配置时可在[隧道状态](http://127.0.0.1:8080/ui)检查连接。`/dot/mcp` 是协议端点。自定义端口请使用返回的 `dashboard_url`，也可复制到服务器电脑的浏览器中。如果 Dot 未轮询，请重新发送第 4 步的说明。

[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [tunnel-client](https://github.com/openai/tunnel-client) · [ChatGPT MCP](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

> [!TIP]
> 表单要求填写命令、环境变量或透传变量？那是桌面应用添加本地 MCP 服务器的表单。请改用上面的网页。

### 4. 让 Dot 开始工作

把下面这段话粘贴到 Dot 对话中，也可以使用面板里的复制按钮。

> 调用 dot-nexus-mcp 的 get_current_user，先将 dashboard_url 显示为“打开任务面板”链接，提示在运行服务器的电脑上打开。然后循环调用 poll_tasks(channel="default", wait_seconds=25)。
>
> - 遵循各任务最新的 chat_instruction。继续向面板汇报，并在当前对话中发出允许的可见消息。不要输出密钥或附件原文。
> - 组长分配任务时在 report_progress 中提供 assigned_workers。成员首次写入时传入组长 task_id 和本次运行的 worker_id，之后使用返回的 task_id。检查 stalled_workers，每步结束调用 check_controls(step_complete=true)。
> - 将 worker_recovery 转交组长，检查停滞成员，超时后仅接管未完成部分。遵循 recovery_policy，并在汇总前用 resolve_worker_recovery 记录结果。
> - 收到多个 new_tasks 时，按各任务的 model、reasoning_effort、environment 并行运行子代理。auto 由你决定；如果某项设置不可用，请用最接近的并告诉我。
> - 在 report_progress 和 reply_to_app 中，用 used_model 和 used_effort 写明实际使用的模型和思考强度。不清楚时请留空，不要猜测。
> - 有 attached_files 时用 download_attached_file 读取，用 report_progress 汇报进度。
> - 需要确认时用 ask_followup 提问，回答会通过 poll_tasks 的 control_events 返回。
> - 结果文件用 upload_artifact 上传，最终回答用 reply_to_app 返回。

连接成功后，面板会显示 **Dot 正在等待任务**。

## 在编程代理中使用（可选）

在 MCP 客户端中加入以下配置，即可让本地代理向 Dot 发送任务。第 1 步的服务器需要保持运行。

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

工具：`dispatch_tasks`, `get_task_status`, `get_batch_status`, `answer_followup`, `supplement_task`, `cancel_task`, `download_artifact`, `read_push_messages`

## 工作原理

```mermaid
flowchart LR
    UI["网页面板"] <--> S["dot-nexus-server<br/>127.0.0.1:8765"]
    AG["Claude Code / Cursor / Codex"] <--> S
    S <--> T["tunnel-client"]
    T -->|"出站 HTTPS"| O["OpenAI Secure MCP Tunnel"]
    O <--> D["ChatGPT Dot"]
```

- Dot 通过长轮询领取任务，因此不需要 Webhook。
- 任务保存在 SQLite（`dot_nexus.db`），文件保存在 `.nexus_store/`，都位于启动服务器时所在的文件夹。
- 进行中的任务若 10 分钟没有消息，会标记为无响应。已结束的任务在 30 天后删除。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `DOT_NEXUS_PORT` | `8765` | 服务器端口 |
| `DOT_NEXUS_STALL_SEC` | `180` | 成员停滞提醒秒数，设为 0 关闭提醒 |
| `DOT_NEXUS_JANITOR_INTERVAL_SEC` | `60` | 停滞与超时检查间隔（秒） |
| `DOT_NEXUS_STUCK_TIMEOUT_SEC` | `600` | 任务无消息多久后停止（秒） |
| `DOT_NEXUS_PRUNE_DAYS` | `30` | 已结束任务的保留天数 |

如果更改端口，请同时修改 `tunnel-client.yaml`，并为代理设置 `DOT_NEXUS_BRIDGE_URL`。

## 常见问题

| 现象 | 检查内容 |
| --- | --- |
| `No module named 'mcp.server.fastmcp'` | 旧版本安装了 MCP 2.x。请更新仓库并重新运行 `uv pip install -e .`。 |
| `tunnel-client` 提示 `field tunnel not found` | 配置文件是旧格式。请重新复制 `tunnel-client.yaml.example`。 |
| ChatGPT 中看不到隧道 | 确认已关联正确的工作区、拥有 **Tunnels: Read + Use** 权限，并且 `tunnel-client` 正在运行。 |
| 面板显示 Dot 未连接 | Dot 的等待循环已停止。请重新粘贴第 4 步的内容。 |

## 安全与条款

- 非官方社区项目，与 OpenAI 无关联，也未获其认可。
- 服务器只监听 `127.0.0.1`，没有登录功能。请勿暴露到网络。
- 任务内容和附件会发送到 ChatGPT。请勿发送机密信息。
- 切勿提交 `tunnel-client.yaml`、密钥文件、`dot_nexus.db` 或 `.nexus_store/`。
- 仅供个人使用。请勿转售访问权限，或以违反 OpenAI 条款的方式不间断自动运行。

## 致谢

参考了 [uezo/dots-bridge](https://github.com/uezo/dots-bridge)（可靠的消息传递）和 [gulagala001/DotMCP](https://github.com/gulagala001/DotMCP)（并行子代理）的思路。采用 [MIT](LICENSE) 许可证。
