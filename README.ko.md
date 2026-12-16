# dot-nexus-mcp

[English](README.md) | **한국어** | [中文](README.zh.md)

[작업 대시보드 열기](http://127.0.0.1:8765/) · 서버를 실행한 컴퓨터에서 접속하세요.

**내 컴퓨터에서 ChatGPT Dot에게 최대 6개 작업을 한꺼번에 맡기고, 답변과 파일을 한곳에서 받으세요.**

로컬 웹 대시보드에 작업을 적거나, Claude Code·Cursor·Codex 같은 코딩 에이전트가 대신 보내게 할 수 있습니다. Dot은 OpenAI Secure MCP Tunnel로 작업을 받으므로 ngrok이나 Tailscale이 필요 없고, 외부에 포트를 열지 않아도 됩니다.

![리더와 워커의 진행 상황 및 추가 요청](docs/images/team-ko.png)

<sub>스크린샷은 예시 데이터입니다.</sub>

## 할 수 있는 일

- **여러 작업을 한 번에 보내기.** 작업마다 모델, 추론 정도(Light~Persistent), 작업 환경, 첨부 파일을 따로 정하거나 Dot에게 맡깁니다. 설정은 요청으로 전달되며, 실제로 적용되는 범위는 계정에 따라 다릅니다. Dot이 실제로 썼다고 보고한 모델과 추론 정도는 작업 목록에 표시됩니다.

  ![리더 만들기와 Persistent 선택](docs/images/leader-ko.png)

- **중간에 대화하기.** 진행 상황을 보면서 Dot의 질문에 답하고, 요청을 추가하거나 취소합니다. 다른 작업은 계속 진행됩니다.
- **결과 받기.** 최종 답변을 읽고 Dot이 만든 파일을 내려받습니다. 밝은 화면과 어두운 화면을 모두 지원합니다.

  ![파일이 첨부된 완료 작업을 어두운 화면으로 본 모습](docs/images/answer-dark-ko.png)

대시보드는 영어로 열리며, 오른쪽 위에서 한국어나 중국어로 바꿀 수 있습니다.

## 작업 환경 선택

**새 작업 보내기 → 작업 환경**에서 작업별로 선택합니다. 예를 들어 연결된 PC에서 견적 파일을 확인하고 채팅에는 결론만 남기려면 **연결된 내 컴퓨터**와 **Summary**를 선택하세요.

| 화면 표시 | `environment` | 권장 용도 |
| --- | --- | --- |
| Dot이 선택 | `auto` | 필요한 도구와 환경을 Dot에게 맡기기 |
| 연결된 내 컴퓨터 | `local` | 이미 연결하고 권한을 준 PC의 앱이나 파일로 작업하기 |
| 클라우드 컴퓨터 | `cloud_computer` | 원격 작업 공간에서 첨부 자료 처리하기 |
| 클라우드 브라우저 | `cloud_browser` | 원격 브라우저에서 웹 자료 조사하기 |
| 추론만 | `pure_reasoning` | 별도 도구 없이 제공한 텍스트 분석하기 |

대시보드는 어느 환경을 선택해도 서버를 실행한 PC에서 엽니다. 환경 선택은 Dot에 전달하는 요청입니다. `local`을 고르는 것만으로 PC 제어 권한이 생기지는 않습니다. 사용 가능한 환경은 계정과 연결 상태에 따라 달라집니다. 상세 화면의 환경은 요청값이며 실제 환경은 Dot의 첫 진행 보고에서 확인하세요.

## Dot 채팅 동기화

**새 작업 보내기 → Dot 채팅 동기화**에서 선택하세요. 작업 중에는 상세 화면 상단에서 바꿀 수 있습니다.

| 모드 | 현재 Dot 대화에 요청하는 내용 |
| --- | --- |
| Silent (기본) | 대시보드에만 보고 |
| Summary | 시작, 주요 진행, 질문, 최종 결과 요약 |
| Full | 작업 지시, 워커 역할과 진행 보고, 추가 요청, 질문, 취소 및 최종 답변 |

리더 설정은 활성 워커와 이후 등록되는 워커에 적용됩니다. 변경은 다음 작업별 MCP 응답부터 전달되며 이전 기록은 다시 올리지 않습니다. Full에서는 지시와 업무 내용이 대화에 남을 수 있습니다. 민감한 업무에는 Silent를 사용하세요. Silent에서도 Dot은 작업을 처리하기 위해 MCP 데이터를 받습니다.

일반 채팅 메시지는 Dot이 작성합니다. Nexus는 메시지 표시나 저장을 보장할 수 없습니다. 기록은 대시보드에서 확인하세요. 업데이트 후 서버를 재시작하고 아래 4단계의 새 시작 문장을 보내세요.

코딩 에이전트의 `dispatch_tasks` 요청 예시

```json
{"tasks":[{"prompt":"Compare the attached quotes","is_leader":true,"environment":"local","chat_sync":"summary"}]}
```

## 리더와 워커

**새 작업 보내기 → 작업 방식 → 리더 만들기**를 선택하고 목표를 적으세요. 예를 들어 “공급사 4곳의 가격과 납기를 각각 검토하고 후보 두 곳을 추천해 줘”라고 입력합니다. 보내면 왼쪽에 리더 그룹이 생깁니다. 코딩 에이전트에서는 `dispatch_tasks`에 `is_leader: true`를 지정하세요.

- **리더**에서 전체 진행 보고를 확인하고, **활성 워커**에서 역할과 최근 보고를 확인합니다. 카드를 누르면 해당 작업에만 추가 요청을 보낼 수 있습니다.
- **워커 기록**을 펼치면 완료·취소·응답 없음으로 끝난 워커의 결과가 나옵니다. 기본 보관 기간은 30일입니다. 새 워커는 같은 역할이어도 새 실행 ID로 등록합니다.
- **Persistent**는 계정에서 지원할 때 적용할 추론 요청이며, 실제 적용값은 Dot의 보고를 확인하세요.

### 워커 자동 등록과 정체 감지

- 워커가 첫 진행 보고, 질문, 파일 업로드, 완료 또는 취소 시 리더의 `task_id`와 실행별 `worker_id`를 보내면 자동으로 등록됩니다. 이후에는 반환된 워커 `task_id`를 사용하세요. 같은 역할을 다시 실행할 때는 새 `worker_id`를 지정하세요.
- 리더가 배정할 때 `report_progress`에 `assigned_workers`를 포함하면 한 번도 보고하지 않은 워커도 확인할 수 있습니다. 기존 `register_worker`도 지원합니다. 배정 정보도 없고 보고도 없는 워커는 서버에서 감지할 수 없습니다.
- 왼쪽 **감지된 호출 ID**는 서버가 관찰한 식별자 종류입니다. 리더가 작업을 가져갈 때와 같은 종류의 ID가 다른 값으로 들어오면 별도 워커로 추적합니다. 워커 전용 ID는 리더의 ID가 없어도 사용할 수 있습니다. 워커 상세에서 실제 식별 기준을 확인하세요. 같은 스레드를 공유하거나 ID가 바뀌는 환경은 명시적인 `worker_id`를 사용하세요.
- `worker_id`도 없고 호출자도 확인되지 않는 기록은 리더의 기록으로 남지만, 응답에 `worker_id_hint`가 함께 표시됩니다. 워커라면 배정받은 `worker_id`를 넣어 다시 보내고, 리더라면 무시하면 됩니다.
- 기본 3분 동안 보고가 없으면 **작업 정체**로 표시합니다. 리더의 `check_controls`, `report_progress`, `get_task` 응답에 `stalled_workers`가 나타납니다. 새 보고나 파일이 오면 진행 중으로 복구하고 10분간 신호가 없으면 시간 초과로 종료합니다. 사용자 답변을 기다리는 시간은 제외하며 지시 조회와 중복 보고는 활동으로 세지 않습니다. 실제 감지는 다음 점검 때 이루어집니다.
- 업데이트 후 서버를 재시작하고 MCP 도구 목록을 새로 고친 뒤 4단계 시작 문장을 다시 보내세요. 실제 Dot이 워커별 고유 ID를 보내는지는 연결 환경에 따라 확인해야 합니다.

리더의 `report_progress` 인수 예시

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

[ChatGPT 메타데이터](https://developers.openai.com/plugins/reference)의 `openai/session`은 대화 ID이므로 워커 구분에 쓰지 않습니다. [Codex 스레드 정보](https://github.com/openai/codex/blob/main/codex-rs/tui/src/dynamic_tools_mcp.rs)의 `threadId` 또는 `x-codex-turn-metadata.thread_id`를 지원합니다. 호출자 ID는 리더별 해시로 저장하고 인증에는 쓰지 않습니다.

### 워커가 멈추면 리더가 처리하는 방식

- **3분 정체** — 서버가 리더에게 점검을 요청합니다. 리더는 진행 기록과 파일을 확인하고 기존 워커의 재개를 시도합니다. 새 보고가 도착하면 점검 요청은 해제됩니다.
- **10분 시간 초과** — 워커 기록을 보존하고 리더에게 남은 작업을 인계합니다. 리더는 직접 마무리하거나, 중복 위험이 없는 경우 새 워커에게 한 차례만 재배정합니다. 기존 워커의 처리 결과를 확인할 수 없는 전송·결제·삭제 등은 반복하지 않고 사용자에게 확인합니다.
- 리더는 `resolve_worker_recovery`로 결과 요약 또는 대체 워커 ID를 남긴 뒤 최종 결과를 종합합니다. 이 기록은 리더 상세 화면에 표시됩니다. 대체 워커가 또 시간 초과되면 리더가 직접 맡습니다.
- 서버는 `worker_recovery` 알림을 보내고 미해결 건을 저장합니다. 실제 판단과 작업은 연결된 Dot이 수행합니다. 리더가 끊기면 서버가 대신 모델을 실행하지 않습니다. 서버와 Dot을 다시 연결하고 작업 상태를 확인하세요. 업데이트 시 MCP 도구 목록을 갱신하세요.

## 작업 중 방향 바꾸기

| 추가 요청 방식 | 전달 시점 |
| --- | --- |
| 즉시 개입 | 대기 중인 폴링을 깨우고 다음 폴링, 진행 보고 또는 지시 확인 때 우선 전달합니다. |
| 대기열에 추가 | 현재 단계가 끝나고 `check_controls(step_complete=true)`를 호출할 때 입력 순서대로 전달합니다. 미전달 지시가 있으면 최종 답변을 보류하고 먼저 전달합니다. |

**전달 대기**는 서버에 저장된 상태입니다. **Dot에 전달**은 서버가 도구 응답에 지시를 넣었다는 뜻입니다. 실제 반영 여부는 진행 보고에서 확인하세요. 작업 중 약 15초마다 확인하도록 요청하지만, 긴 도구 실행 중에는 지연될 수 있습니다.

**기존 설치 업데이트** — 서버를 종료하고 DB와 첨부파일을 백업하세요. 소스 전체를 교체하고 기존 환경에서 `uv pip install -e .`를 실행한 뒤 같은 작업 폴더에서 서버를 재시작하세요. DB 열과 인덱스는 자동 추가됩니다. 새 도구가 보이지 않으면 MCP 도구 목록을 갱신하고 아래 4단계 문장을 다시 보내세요.

## 준비물

- Python 3.11 이상과 [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Dot을 쓸 수 있고 커스텀 MCP 서버를 추가할 수 있는 ChatGPT 계정. OpenAI [도움말](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)에는 **ChatGPT 웹의 Business, Enterprise, Edu**가 지원 대상으로 나와 있습니다. Plus와 Pro는 적혀 있지 않습니다. 워크스페이스에서는 관리자 권한이 필요할 수 있습니다.
- 터널을 만들 수 있는 OpenAI Platform 계정

Dot은 보낸 작업과 파일만 받습니다. 이 프로젝트가 컴퓨터의 다른 파일에 접근할 권한을 주지는 않습니다.

## 설치

### 1. 서버 켜기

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

**http://127.0.0.1:8765/** 을 열면 대시보드가 나옵니다. 서버는 계속 켜두세요.

### 2. 터널 켜기

1. **권한 확인** — [Platform 조직 역할](https://platform.openai.com/settings/organization/people/roles)에서 터널 생성·수정에는 Tunnels **Read + Manage**, 실행과 ChatGPT 연결에는 **Read + Use**가 필요합니다. 직접 둘 다 하면 세 권한이 필요합니다. ChatGPT의 커스텀 MCP 생성 권한은 별도입니다.
2. **터널 생성** — 올바른 조직에서 [Tunnels](https://platform.openai.com/settings/organization/tunnels)를 열고 새 터널에 `dot-nexus`라는 이름을 지정합니다. 사용할 ChatGPT 워크스페이스를 연결하고 저장한 뒤 `tunnel_id`를 복사하세요.
3. **실행 키 발급** — 같은 조직의 [API Keys](https://platform.openai.com/settings/organization/api-keys)에서 새 비밀 키를 만들고 이름을 `dot-nexus-runtime`으로 지정합니다. 권한은 **Restricted**로 두고 Tunnels의 **Read + Use**만 허용하세요. 항목이 없으면 조직과 역할을 확인하세요. 관리자 키는 사용하지 마세요.
4. **파일 저장** — 표시된 키 한 줄만 개인 폴더에 일반 텍스트로 저장합니다. 예를 들어 사용자 폴더 아래 `.config/tunnel-client/runtime.key`를 만듭니다. 파일은 본인만 읽을 수 있게 하고 실제 확장자를 확인하세요. 키를 채팅, 저장소, YAML 본문에 붙이지 마세요.
5. **클라이언트 실행** — Tunnels 페이지에서 운영체제에 맞는 클라이언트를 내려받아 압축을 풀고 실행 파일 폴더를 PATH에 추가하세요. 두 번째 터미널에서 저장소로 이동합니다. 아래 YAML은 복사한 설정에서 교체할 부분입니다. 나머지 항목은 유지하고 `YOUR_USER`와 ID를 실제 값으로 바꾸세요. 기존 설정은 덮어쓰지 마세요. Windows에서는 메모장 저장 후 진단을 실행하고 성공하면 마지막 명령을 계속 켜 두세요.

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

macOS/Linux는 키 경로를 `file:/Users/YOUR_USER/.config/tunnel-client/runtime.key` 또는 `file:/home/YOUR_USER/.config/tunnel-client/runtime.key`로 바꾸세요. 아래 첫 줄 실행 후 설정을 편집하고 저장하세요.

```bash
cp tunnel-client.yaml.example tunnel-client.yaml
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. ChatGPT에 추가하기

1. ChatGPT 웹에서 [chatgpt.com/plugins](https://chatgpt.com/plugins)를 열고 **+ → Add custom MCP server**를 선택합니다.
2. **Connection**에서 **Tunnel**을 고르고 만든 터널을 선택합니다. 이 서버에는 자체 로그인이 없으니 인증은 없음으로 둡니다.
3. 안내를 읽고 동의한 뒤 **Create as a plugin**을 누릅니다.

**연결 확인** — 플러그인 이름은 `dot-nexus-mcp`로 지정하세요. 목록에 없으면 터널 ID 직접 입력을 시도하고 워크스페이스 연결과 Use 권한을 확인하세요. 생성 후 `get_current_user`, `poll_tasks`, `register_worker`, `check_controls`가 보여야 합니다. 플러그인을 사용할 수 있는 Dot 대화에서 아래 문장을 보내세요.

| 어디로 가나요? | 용도 |
| --- | --- |
| [작업 대시보드](http://127.0.0.1:8765/) | 리더 만들기, 워커 확인, 추가 요청 전송 |
| [터널 상태](http://127.0.0.1:8080/ui) | 예시 설정 기준으로 연결과 준비 상태 확인 |
| `http://127.0.0.1:8765/dot/mcp` | 터널이 호출하는 MCP 주소. 작업 화면은 위의 대시보드입니다. |

포트를 바꿨다면 `get_current_user`가 반환한 `dashboard_url`을 사용하세요. 링크가 열리지 않으면 서버 PC의 브라우저 주소창에 직접 붙여 넣으세요. 화면이 열려도 Dot이 대기하지 않으면 4단계 문장을 다시 보내세요.

[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [tunnel-client](https://github.com/openai/tunnel-client) · [ChatGPT MCP](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

> [!TIP]
> 명령어, 환경 변수, 패스스루를 입력하라고 나오나요? 그건 데스크톱 앱에서 로컬 MCP 서버를 추가하는 화면입니다. 위의 웹 페이지에서 추가하세요.

### 4. Dot에게 시작하라고 말하기

아래 문장을 Dot 대화창에 붙여넣으세요. 대시보드의 복사 버튼을 써도 됩니다.

> dot-nexus-mcp의 get_current_user를 호출해. 먼저 dashboard_url을 ‘작업 대시보드 열기’ 링크로 보여주고 서버를 실행한 컴퓨터에서 열라고 안내해. 그다음 channel="default"로 poll_tasks(wait_seconds=25)를 반복해.
>
> - 작업마다 최신 chat_instruction을 따라. 대시보드 보고는 계속하고, 허용된 내용만 이 대화에 일반 메시지로도 작성해. 비밀 키와 첨부 원문은 제외해.
> - 리더는 배정 즉시 report_progress에 assigned_workers를 포함해. 워커는 첫 보고에 리더 task_id와 실행별 worker_id를 보내고 이후 반환된 task_id를 사용해. check_controls의 stalled_workers를 확인하고 단계마다 step_complete=true로 지시를 확인해.
> - worker_recovery 알림은 리더에게 전달해. 정체된 워커를 점검하고 시간 초과 시 남은 일만 인계받아. recovery_policy를 따르고 resolve_worker_recovery로 처리 결과를 기록한 뒤 종합해.
> - new_tasks가 여러 개면 각 작업의 model, reasoning_effort, environment에 맞춰 서브에이전트를 병렬로 실행해. auto는 네가 정하고, 쓸 수 없는 설정이면 가장 가까운 것으로 하고 알려줘.
> - report_progress와 reply_to_app에는 실제로 쓴 모델과 추론 정도를 used_model, used_effort로 적어줘. 모르면 추측하지 말고 비워둬.
> - attached_files가 있으면 download_attached_file로 읽고, 진행 상황은 report_progress로 보고해.
> - 확인할 것이 있으면 ask_followup으로 묻고, 답은 poll_tasks의 control_events로 받아.
> - 결과 파일은 upload_artifact, 최종 답변은 reply_to_app으로 보내줘.

연결되면 대시보드에 **Dot이 작업을 기다리는 중**이라고 나옵니다.

## 코딩 에이전트에서 쓰기 (선택)

로컬 에이전트가 Dot에게 작업을 보내게 하려면 MCP 클라이언트에 아래 설정을 추가하세요. 1단계의 서버가 켜져 있어야 합니다.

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

도구: `dispatch_tasks`, `get_task_status`, `get_batch_status`, `answer_followup`, `supplement_task`, `cancel_task`, `download_artifact`, `read_push_messages`

## 작동 방식

```mermaid
flowchart LR
    UI["웹 대시보드"] <--> S["dot-nexus-server<br/>127.0.0.1:8765"]
    AG["Claude Code / Cursor / Codex"] <--> S
    S <--> T["tunnel-client"]
    T -->|"나가는 HTTPS 연결"| O["OpenAI Secure MCP Tunnel"]
    O <--> D["ChatGPT Dot"]
```

- Dot이 롱 폴링으로 작업을 가져가므로 웹훅이 필요 없습니다.
- 작업은 SQLite(`dot_nexus.db`)에, 파일은 `.nexus_store/`에 저장됩니다. 둘 다 서버를 실행한 폴더에 생깁니다.
- 진행 중인 작업에 10분 동안 소식이 없으면 응답 없음으로 바뀝니다. 끝난 작업은 30일 뒤 삭제됩니다.

| 환경 변수 | 기본값 | 용도 |
| --- | --- | --- |
| `DOT_NEXUS_PORT` | `8765` | 서버 포트 |
| `DOT_NEXUS_STALL_SEC` | `180` | 워커 정체 경고까지의 초. 0이면 경고 해제 |
| `DOT_NEXUS_JANITOR_INTERVAL_SEC` | `60` | 정체·시간 초과 점검 간격(초) |
| `DOT_NEXUS_STUCK_TIMEOUT_SEC` | `600` | 소식 없는 작업을 멈추기까지의 시간(초) |
| `DOT_NEXUS_PRUNE_DAYS` | `30` | 끝난 작업 보관 일수 |

포트를 바꾸면 `tunnel-client.yaml`도 고치고, 에이전트에는 `DOT_NEXUS_BRIDGE_URL`을 설정하세요.

## 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| `No module named 'mcp.server.fastmcp'` | 이전 버전을 설치하면서 MCP 2.x가 깔린 경우입니다. 저장소를 업데이트하고 `uv pip install -e .`를 다시 실행하세요. |
| `tunnel-client`의 `field tunnel not found` | 예전 형식의 설정 파일입니다. `tunnel-client.yaml.example`을 다시 복사하세요. |
| ChatGPT에 터널이 안 보임 | 올바른 워크스페이스에 연결했는지, **Tunnels: Read + Use** 권한이 있는지, `tunnel-client`가 켜져 있는지 확인하세요. |
| 대시보드에 Dot 연결 안 됨으로 나옴 | Dot의 대기가 멈춘 상태입니다. 4단계 문장을 다시 붙여넣으세요. |

## 안전과 약관

- OpenAI와 관련이 없는 비공식 커뮤니티 프로젝트입니다.
- 서버는 `127.0.0.1`에서만 열리고 로그인 기능이 없습니다. 네트워크에 공개하지 마세요.
- 작업 내용과 첨부 파일은 ChatGPT로 전송됩니다. 비밀 정보는 보내지 마세요.
- `tunnel-client.yaml`, 키 파일, `dot_nexus.db`, `.nexus_store/`는 커밋하지 마세요.
- 개인용으로 만들었습니다. 접근 권한을 재판매하거나, OpenAI 약관에 어긋나는 무중단 자동화에 쓰지 마세요.

## 참고한 프로젝트

[uezo/dots-bridge](https://github.com/uezo/dots-bridge)(안정적인 메시지 전달)와 [gulagala001/DotMCP](https://github.com/gulagala001/DotMCP)(병렬 서브에이전트)의 아이디어를 바탕으로 합니다. 라이선스는 [MIT](LICENSE)입니다.
