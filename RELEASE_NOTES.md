# v0.5.1 — Hint for missing worker IDs

- **English** — A write credited to the leader without a `worker_id` or a recognizable caller now returns `worker_id_hint`, so a worker that forgot its ID can resend it correctly.
- **한국어** — 워커가 `worker_id`를 빠뜨려 리더의 기록으로 남으면 응답에 `worker_id_hint`를 표시해 올바르게 다시 보내도록 안내합니다.
- **中文** — 成员遗漏 `worker_id` 而被记在组长名下时，响应会返回 `worker_id_hint`，提示其正确重新发送。

The first, misattributed entry stays in the leader's timeline. Whether live Dot workers follow the hint remains unverified.

# v0.5.0 — Worker tracking, stall detection and leader recovery

- Leaders receive recovery notices and must record how they handled timed-out work before submitting a final answer. Refresh MCP tools to discover `resolve_worker_recovery`.
- 워커가 시간 초과되면 리더가 남은 일을 정리하고 처리 결과를 기록합니다. 새 MCP 도구를 불러오려면 도구 목록을 갱신하세요.
- 成员超时后由组长处理剩余工作，并在汇总前记录处理结果。请刷新 MCP 工具列表。

- **English** — A first write can register a worker by run ID or a distinct caller ID. Leaders can declare assignments in progress reports. A missed report triggers a recoverable warning after three minutes. See [tracking and limitations](README.md#automatic-worker-tracking).
- **한국어** — 첫 보고에서 워커를 식별하고, 배정 후 보고가 없는 워커도 추적합니다. 3분 후 정체 경고가 뜨며 새 활동이 있으면 복구됩니다. [설정과 제한 사항](README.ko.md#워커-자동-등록과-정체-감지)
- **中文** — 首次写入时识别成员，分配后未汇报也可跟踪。3 分钟后发出停滞提醒，有新进展时自动恢复。[配置与限制](README.zh.md#自动跟踪成员)

Existing databases migrate on startup. Refresh the MCP tool schema and starter after restarting. Local tests use simulated caller metadata. The presence of per-worker IDs in live Dot sessions remains unverified.

# v0.4.1 — Dot chat preferences and environment guide

- **English** — Choose Silent (default), Summary or Full per task. Change a leader’s setting to update active and future workers. See the [environment guide](README.md#choose-an-environment). Dot controls visible chat delivery.
- **한국어** — Silent(기본), Summary, Full 중 작업별로 선택하세요. 리더 설정은 활성 워커와 새 워커에 적용됩니다. [작업 환경 선택](README.ko.md#작업-환경-선택)에서 로컬과 클라우드 설정을 확인하세요. 채팅 표시는 Dot에 달려 있습니다.
- **中文** — 每项任务可选 Silent（默认）、Summary 或 Full。组长设置适用于活跃及后续成员。参阅[运行环境指南](README.zh.md#选择运行环境)。聊天消息的显示取决于 Dot。

# v0.4.0 — Leader groups, worker history and steering controls

Create a leader, follow each worker’s role and latest progress, and send instructions without losing track of completed runs.

![Leader and worker dashboard with example data](docs/images/team-en.png)

## What changed

- Choose **Create leader** in the dashboard or pass `is_leader: true` in `dispatch_tasks`. Each leader gets a sidebar group with active workers and expandable history. Active teams stay visible beyond the recent 100 tasks.
- Track worker roles, progress, questions, results and files. Repeated registration with the same leader and worker ID is idempotent. The server holds a leader’s final reply while workers are active.
- Choose **Intervene now** for priority delivery at the next available check, or **Add to queue** for ordered delivery after the current step. The timeline separates pending instructions from those returned to Dot.
- Request **Persistent** effort. Actual availability depends on the model and account.
- Batch SQLite reads, index task history and close connections promptly. A six-task status lookup uses three SELECT statements instead of up to eighteen.
- Updated English, Korean and Chinese guides and screenshots.

## Upgrade

Stop the server and back up `dot_nexus.db` and `.nexus_store/`. Update the full source, run `uv pip install -e .` in the original environment, restart the server in the same directory and restart the coding-agent connector if used. Refresh the MCP tool list and resend the updated starter from the dashboard. Database columns and indexes are added on startup.

## Integration notes

Dot must register each actual worker using `register_worker(leader_id, worker_id, name, assignment)`, then report progress and finish using the returned task ID. Use a fresh ID for each new run. The bridge cannot discover unreported agents.

Use `check_controls(task_id)` while active and set `step_complete=true` after each step. Inspect `control_events` in polling, progress, control and final reply responses. Acknowledge instructions with a progress report. Handle `apply_controls_before_reply` and `workers_still_active` before retrying completion. The local supplement endpoint accepts `mode` values `immediate` (default) and `queued`. Delivery indicates inclusion in a response. A running external tool cannot be forcibly interrupted.

## Verification

Local SQLite and FastAPI tests passed with `python -m unittest -v`. Chrome dashboard checks used example data in all three languages. Live Dot delegation, account-specific effort support and end-to-end tunnel latency remain unverified.

---

## 한국어

**v0.4.0에서 리더별로 워커를 관리하고 작업 도중 방향을 바꿀 수 있습니다.**

- **리더 만들기**를 선택하면 왼쪽에 그룹이 생깁니다. 역할과 최근 진행 보고를 확인하고, 종료된 워커는 **워커 기록**에서 다시 열 수 있습니다.
- **즉시 개입**은 다음 통신에서 우선 전달됩니다. **대기열에 추가**는 단계가 끝날 때 순서대로 전달됩니다. 전달 후 실제 반영 여부는 진행 보고에서 확인하세요.
- **Persistent** 추론을 요청할 수 있습니다. 적용 여부는 계정에 따라 달라집니다. 작업 6건을 조회할 때 SQL 조회문을 최대 18개에서 3개로 줄였습니다.
- 기존 DB와 첨부파일을 백업하고 전체 소스를 업데이트하세요. 서버 재시작 후 MCP 도구 목록을 갱신하고 [한국어 안내](README.ko.md)의 시작 문장을 다시 보내세요.

Dot이 등록한 워커만 표시됩니다. 외부 도구를 강제로 중단할 수 없으며 실제 터널의 응답 시간은 검증하지 않았습니다.

## 中文

**v0.4.0 支持按组长管理成员，并在执行过程中调整任务方向。**

- 选择**创建组长**后，左侧自动分组。可查看成员职责及最新进度，在**成员历史**中重新打开已结束的任务。
- **立即介入**在下次通信时优先传递。**加入队列**在当前步骤结束后按顺序传递。请通过进度报告确认指令是否已执行。
- 可请求 **Persistent** 推理强度，是否生效取决于账号。查询六个任务时，SQL 查询从最多 18 条减少至 3 条。
- 请先备份数据库和附件，再更新完整源码。重启服务，刷新 MCP 工具列表并重新发送[中文指南](README.zh.md)中的启动说明。

仅显示 Dot 已注册的成员。无法强制中断外部工具，实际隧道响应时间尚未验证。
