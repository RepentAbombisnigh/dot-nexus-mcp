# dot-nexus-mcp

[English](README.md) | [한국어](README.ko.md) | [中文](README.zh.md)

**ChatGPT Dot ↔ 로컬 코딩 에이전트(Claude Code / Cursor / Codex)**를 연결하는 하이브리드 커스텀 MCP 서버입니다.

[`uezo/dots-bridge`](https://github.com/uezo/dots-bridge)의 안정적인 브리지 인프라(SQLite WAL 영속화·멱등성·취소·SSE·Push)와 [`gulagala001/DotMCP`](https://github.com/gulagala001/DotMCP)의 멀티 서브에이전트 오케스트레이션(최대 6병렬·모델/사고강도/환경 지정·파일 송수신)을 하나로 통합했습니다.

**Tailscale, ngrok, 인바운드 웹훅 없이 오직 OpenAI Secure MCP Tunnel(`tunnel-client`)만 사용합니다.**

---

## 면책 조항 및 이용 주의사항

- **비공식 프로젝트:** 본 프로젝트는 독립적인 커뮤니티 오픈소스이며 **OpenAI와 무관한 비공식 프로젝트**입니다.
- **공식 표준 기반:** 비공개 API 리버스 엔지니어링이나 인증 우회를 사용하지 않으며, 표준 MCP 프로토콜과 공식 OpenAI Secure MCP Tunnel만을 사용합니다.
- **이용약관 준수:** 본 도구는 **개인 로컬 개발 보조 용도**로 제작되었습니다. ChatGPT 구독 계정을 타인에게 재판매(Proxy/Reselling)하거나, 24시간 과도한 자동화 폴링 루프를 돌려 OpenAI 이용약관(ToS)을 위반하는 용도로 사용하지 마세요.
- **보안 주의:** `tunnel-client.yaml`, `*.key`, `dot_nexus.db`, `.nexus_store/`는 절대 공개 레포지토리에 커밋하지 마세요.

---

## 아키텍처

```text
[로컬 메인 에이전트 (Claude Code / Cursor / Codex)]
        │  (stdio MCP: dot-nexus-agent)
        ▼
[dot-nexus-mcp 코어 서버 (127.0.0.1:8765, SQLite WAL + 디스크 스토어 + SSE)]
        ▲
        │  (로컬 HTTP: http://127.0.0.1:8765/dot/mcp)
[openai/tunnel-client] ──(아웃바운드 HTTPS 443)──▶ [OpenAI Secure MCP Tunnel] ──▶ [ChatGPT Dot]
```

## 주요 기능 (v0.2)

- **무웹훅·무인바운드 포트:** `127.0.0.1` 로컬 바인딩 + `asyncio.Condition` 기반 신호 누락 없는 Long-Poll(`poll_tasks`)
- **병렬 서브에이전트 오케스트레이션 + `wait_any`:** 최대 6개 Dot 서브에이전트를 병렬 파견하며, `get_task_status` / `get_batch_status`는 **다른 레인이 계속 도는 동안 어느 하나라도 완료되거나 질문(추문)을 던지면 즉시 깨어나 결과를 반환**합니다.
- **디스크 기반 파일 아티팩트:** 대용량 첨부/결과 파일은 `.nexus_store/`에 바이너리로 저장하고 SQLite에는 경로·크기·SHA256 메타데이터만 기록해 DB 성능을 유지합니다.
- **멈춘 작업 자동 복구 & DB 정리:** 백그라운드 Janitor가 일정 시간(기본 10분) 응답 없는 `running` 작업을 `timed_out`으로 전환하고, 오래된 완료 작업 및 파일(기본 30일)을 자동 정리합니다.
- **크로스 플랫폼 CLI:** Windows / macOS / Linux에서 `dot-nexus-server`, `dot-nexus-agent` 명령어로 바로 실행합니다.

---

## 빠른 시작

### 1. 설치 및 코어 서버 실행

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

### 2. OpenAI Secure MCP Tunnel 연결
1. **OpenAI Platform → Settings → Tunnels**에서 새 터널을 생성하고 `tunnel_id`를 복사합니다.
2. **API Keys**에서 `Tunnels (Read + Use)` 권한만 가진 Restricted Key를 발급받아 `~/.config/tunnel-client/runtime.key`에 저장합니다.
3. 설정 파일을 만들고 터널을 실행합니다:
```bash
cp tunnel-client.yaml.example tunnel-client.yaml
# tunnel-client.yaml 안에 runtime.key 경로와 tunnel_id 입력

# macOS: brew install openai/tools/tunnel-client
# Windows: OpenAI 공식 릴리스에서 tunnel-client 바이너리 다운로드
tunnel-client doctor --profile-file ./tunnel-client.yaml --explain
tunnel-client run --profile-file ./tunnel-client.yaml
```

### 3. ChatGPT Dot에 MCP 등록
1. **ChatGPT → Connectors / Plugins → Add custom MCP server**로 이동합니다.
2. Connection에서 **Tunnel**을 선택하고 위에서 만든 `tunnel_id`를 연결합니다.
3. Dot 대화창에 아래 프롬프트를 입력해 대기 루프를 시작합니다:

> `dot-nexus-mcp` 연결을 `get_current_user`로 확인하고, `channel="default"`로 `poll_tasks(wait_seconds=25)`를 반복 호출해 로컬 작업을 수신해줘.
> - `new_tasks`가 여러 개면 각 작업의 `model`, `reasoning_effort`, `environment`에 맞춰 서브에이전트를 병렬 실행해.
> - `attached_files`가 있으면 `download_attached_file`로 읽고, 진행 상황은 `report_progress(idempotency_key)`로 보고해.
> - 추가 확인은 `ask_followup`, 결과 파일은 `upload_artifact`, 최종 답변은 `reply_to_app`으로 반환해.

### 4. 로컬 메인 에이전트(Claude Code / Cursor 등) 등록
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
