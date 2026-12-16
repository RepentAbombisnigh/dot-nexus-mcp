# dot-nexus-mcp

[English](README.md) | **한국어** | [中文](README.zh.md)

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

## 리더와 워커

**새 작업 보내기 → 작업 방식 → 리더 만들기**를 선택하고 목표를 적으세요. 예를 들어 “공급사 4곳의 가격과 납기를 각각 검토하고 후보 두 곳을 추천해 줘”라고 입력합니다. 보내면 왼쪽에 리더 그룹이 생깁니다. 코딩 에이전트에서는 `dispatch_tasks`에 `is_leader: true`를 지정하세요.

- **리더**에서 전체 진행 보고를 확인하고, **활성 워커**에서 역할과 최근 보고를 확인합니다. 카드를 누르면 해당 작업에만 추가 요청을 보낼 수 있습니다.
- **워커 기록**을 펼치면 완료·취소·응답 없음으로 끝난 워커의 결과가 나옵니다. 기본 보관 기간은 30일입니다. 새 워커는 같은 역할이어도 새 실행 ID로 등록합니다.
- Dot이 실제로 만든 워커를 `register_worker`로 등록해야 표시됩니다. 보고되지 않은 내부 에이전트는 감지할 수 없습니다. **Persistent**는 계정에서 지원할 때 적용할 추론 요청이며, 실제 적용값은 Dot의 보고를 확인하세요.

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

1. [Platform → Tunnels](https://platform.openai.com/settings/organization/tunnels)에서 터널을 만들어 사용할 ChatGPT 워크스페이스에 연결하고 `tunnel_id`를 복사합니다.
2. **Tunnels: Read + Use** 권한만 있는 제한된 [API 키](https://platform.openai.com/settings/organization/api-keys)를 만들어 이 폴더 바깥에 파일로 저장합니다.
3. [공식 릴리스](https://github.com/openai/tunnel-client/releases)에서 `tunnel-client`를 설치합니다.
4. 터미널을 하나 더 열고 예시 설정을 복사해 `tunnel_id`와 키 파일 경로를 넣은 뒤 실행합니다.

```bash
cp tunnel-client.yaml.example tunnel-client.yaml
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. ChatGPT에 추가하기

1. ChatGPT 웹에서 [chatgpt.com/plugins](https://chatgpt.com/plugins)를 열고 **+ → Add custom MCP server**를 선택합니다.
2. **Connection**에서 **Tunnel**을 고르고 만든 터널을 선택합니다. 이 서버에는 자체 로그인이 없으니 인증은 없음으로 둡니다.
3. 안내를 읽고 동의한 뒤 **Create as a plugin**을 누릅니다.

> [!TIP]
> 명령어, 환경 변수, 패스스루를 입력하라고 나오나요? 그건 데스크톱 앱에서 로컬 MCP 서버를 추가하는 화면입니다. 위의 웹 페이지에서 추가하세요.

### 4. Dot에게 시작하라고 말하기

아래 문장을 Dot 대화창에 붙여넣으세요. 대시보드의 복사 버튼을 써도 됩니다.

> dot-nexus-mcp 연결을 get_current_user로 확인하고, channel="default"로 poll_tasks(wait_seconds=25)를 반복 호출해 작업을 받아줘.
>
> - orchestration과 steering을 따라. 워커마다 register_worker로 등록하고 반환된 task_id로 진행과 종료를 보고해. 단계마다 check_controls(step_complete=true)를 호출하고 모든 control_events를 바로 확인해서 report_progress로 알려줘.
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
