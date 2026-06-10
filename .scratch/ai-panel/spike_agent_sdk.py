"""Agent SDK 스파이크 — 멀티턴 + 커스텀 도구 + OAuth + Windows 검증.

수동 실행:
    cd backend && uv run python ../.scratch/ai-panel/spike_agent_sdk.py

검증 항목:
    ① uv add 설치 — 이 스크립트 import 성공 시 OK
    ② OAuth(Claude Code 로그인) — API 키 불필요, claude CLI 재사용
    ③ 멀티턴 — 같은 ClaudeSDKClient로 두 번째 질의, 맥락 유지
    ④ 커스텀 도구 — create_sdk_mcp_server + @tool 인-프로세스 MCP
    ⑤ Windows 동작 — 이 머신에서 실행
    ⑥ cwd 격리 + 글로벌 CLAUDE.md 미오염 — tempdir cwd + setting_sources=[]
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

import anyio

# ANTHROPIC_API_KEY 가 셸 환경에 노출돼 있어도 SDK가 그것을 우선하지 않도록
# 환경변수에서 명시적으로 제거한다 (OAuth 검증 목적).
os.environ.pop("ANTHROPIC_API_KEY", None)

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
    tool,
)


@tool("get_magic_number", "테스트용 매직 넘버를 반환한다", {})
async def get_magic_number(args: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps({"magic": 42})}]}


async def main() -> None:
    server = create_sdk_mcp_server(name="spike", version="1.0.0", tools=[get_magic_number])

    # cwd=빈 임시 디렉토리 → 이 저장소 CLAUDE.md/hooks 자동발견 회피 (judge.py 패턴)
    # setting_sources=[] → 글로벌/프로젝트 설정 미로딩
    with tempfile.TemporaryDirectory() as cwd:
        options = ClaudeAgentOptions(
            model="claude-sonnet-4-5",
            system_prompt="간결히 한국어로 답하라.",
            mcp_servers={"spike": server},
            allowed_tools=["mcp__spike__get_magic_number"],
            permission_mode="bypassPermissions",
            cwd=cwd,
            setting_sources=[],  # ⑥ 격리 핵심
            max_turns=5,
        )

        print("=== 1차 질의: 도구 호출 ===")
        session_id: str | None = None

        async with ClaudeSDKClient(options=options) as client:
            await client.query("get_magic_number 도구를 호출해서 값을 알려줘")
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock):
                            print("[text]", b.text)
                        if isinstance(b, ToolUseBlock):
                            print("[tool_use]", b.name)
                if isinstance(msg, ResultMessage):
                    session_id = msg.session_id
                    print("[result] session:", session_id, "| error:", msg.is_error)

            # ③ 멀티턴: 같은 클라이언트로 두 번째 질의 (맥락 유지 확인)
            print("\n=== 2차 질의: 멀티턴 맥락 확인 ===")
            await client.query("방금 받은 값에 1을 더하면?")
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock):
                            print("[turn2]", b.text)
                if isinstance(msg, ResultMessage):
                    print("[result2] error:", msg.is_error)

    print("\n=== 검증 판정 ===")
    print("OK: 위 출력에서 [tool_use] mcp__spike__get_magic_number 가 보이고,")
    print("    [text]에 42, [turn2]에 43 이 보이면 ①②③④⑤⑥ 모두 통과")


anyio.run(main)
