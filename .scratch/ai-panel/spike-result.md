# Agent SDK 스파이크 결과 (2026-06-10)

## 검증 6항목

| # | 항목 | 결과 | 증거 |
|---|------|------|------|
| ① | `uv add claude-agent-sdk` 설치 | **OK** | `claude-agent-sdk==0.2.95` 설치, import 성공 |
| ② | OAuth(Claude Code 로그인) 인증 — API 키 불필요 | **OK** | `os.environ.pop("ANTHROPIC_API_KEY")` 후 정상 동작. claude CLI 재사용 확인 |
| ③ | 멀티턴 (같은 클라이언트 연속 질의, 맥락 유지) | **OK** | 2차 질의 "방금 받은 값에 1을 더하면?" → `[turn2] 42 + 1 = **43**` (맥락 보존) |
| ④ | in-process MCP 커스텀 도구 호출 | **OK** | `[tool_use] mcp__spike__get_magic_number` 출력 확인 |
| ⑤ | Windows 동작 | **OK** | Windows 10 (19045), Python 3.12, uv 실행 성공 |
| ⑥ | `cwd` 격리 + 글로벌 CLAUDE.md 미오염 | **OK** | `tempfile.TemporaryDirectory()` cwd + `setting_sources=[]` → 2차 응답이 한국어 간결 답변, superpowers/CLAUDE.md 규칙 언급 없음 |

**최종 판정: PASS → Agent SDK 채택**

---

## 실행 출력 (CP949 디코딩)

```
=== 1차 질의: 도구 호출 ===
[text] `get_magic_number` 도구를 매직 넘버를 확인하겠습니다.
[tool_use] ToolSearch          ← SDK 내부 ToolSearch (무시)
[tool_use] mcp__spike__get_magic_number   ← ④ 확인
[text] 매직 넘버는 **42**입니다.
[result] session: f2c7c32a-882b-4709-972a-a47179f09c2c | error: False

=== 2차 질의: 멀티턴 맥락 확인 ===
[turn2] 42 + 1 = **43**입니다.    ← ③ 확인
[result2] error: False
```

---

## 확정 SDK 표면 (Task 10 권위 출처)

### 패키지 및 버전

```
claude-agent-sdk==0.2.95
```

### import 경로

```python
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
    tool,
    SystemMessage,
    UserMessage,
    StreamEvent,
    RateLimitEvent,
)
```

### 도구 데코레이터 시그니처

```python
@tool(
    name: str,
    description: str,
    input_schema: type | dict[str, Any],  # 파라미터 없으면 {} 전달
    annotations: ToolAnnotations | None = None,
)
async def my_tool(args: dict) -> dict:
    # 반환: {"content": [{"type": "text", "text": "..."}]}
    # 에러 시: {"content": [...], "is_error": True}
    ...
```

### `create_sdk_mcp_server` 시그니처

```python
server = create_sdk_mcp_server(
    name="서버명",
    version="1.0.0",
    tools=[tool1, tool2],  # SdkMcpTool 리스트
) -> McpSdkServerConfig
```

### `ClaudeAgentOptions` 핵심 파라미터

```python
ClaudeAgentOptions(
    model="claude-sonnet-4-5",        # 또는 "claude-sonnet-4-6"
    system_prompt="...",
    mcp_servers={"서버명": server},   # dict[str, McpSdkServerConfig|...]
    allowed_tools=["mcp__서버명__도구명"],
    permission_mode="bypassPermissions",  # 1인 로컬 도구 전용
    cwd=cwd,                           # 격리용 임시 디렉토리
    setting_sources=[],                # 글로벌/프로젝트 설정 미로딩 ← ⑥ 핵심
    max_turns=5,
)
```

### `ClaudeSDKClient` 사용 패턴 (멀티턴)

```python
async with ClaudeSDKClient(options=options) as client:
    # 1차 질의
    await client.query("프롬프트 텍스트")
    async for msg in client.receive_response():
        if isinstance(msg, AssistantMessage):
            for b in msg.content:
                if isinstance(b, TextBlock): ...
                if isinstance(b, ToolUseBlock): ...
        if isinstance(msg, ResultMessage):
            session_id = msg.session_id  # str
            is_error   = msg.is_error    # bool

    # 2차 질의 (맥락 유지, 같은 client 인스턴스)
    await client.query("후속 질문")
    async for msg in client.receive_response():
        ...
```

### 메시지 타입 계층

| 타입 | 설명 |
|------|------|
| `AssistantMessage` | Claude 응답. `.content: list[TextBlock | ToolUseBlock | ...]` |
| `TextBlock` | `.text: str` |
| `ToolUseBlock` | `.name: str`, `.input: dict` |
| `ResultMessage` | 턴 종료 메타. `.session_id`, `.is_error`, `.num_turns`, `.total_cost_usd` |
| `UserMessage` | 사용자 메시지 에코 |
| `SystemMessage` | 시스템 메시지 |
| `StreamEvent` | 스트리밍 이벤트 |
| `RateLimitEvent` | 레이트 리밋 |

### `session_id` 위치

`ResultMessage.session_id` (str, 비어있지 않음)

### tool 이름 규칙

`mcp__{서버명}__{도구명}` — 예: `mcp__spike__get_magic_number`

---

## 주의사항

- **`ToolSearch` 자동 호출**: SDK가 내부적으로 ToolSearch 도구를 먼저 호출하는 경우가 있음 (무시해도 무방, `allowed_tools` 로 제한 가능)
- **Windows CP949 stderr**: `stderr` 기본값이 `sys.stderr`이며 Windows에서 한국어 출력 시 인코딩 깨짐 발생 — 실제 구현 시 `stderr=None` 또는 별도 처리 필요
- **`setting_sources=[]`**: 지원 확인됨 (항목 ⑥ 검증). 글로벌 `~/.claude/CLAUDE.md` 규칙이 system_prompt를 덮지 않음
- **`anyio.run(main)`**: Windows에서 정상 동작 (asyncio 백엔드)
- **OAuth 우선순위**: `ANTHROPIC_API_KEY` 가 환경에 없으면 Claude Code CLI OAuth를 자동 재사용. 있어도 `os.environ.pop()` 으로 제거하면 OAuth 강제
