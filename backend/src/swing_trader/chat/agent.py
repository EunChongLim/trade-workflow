"""ClaudeAgentAdapter — Claude Agent SDK 기반 멀티턴 에이전트 (ADR 0010).

ClaudeIssueJudge(ADR 0009)와 동일한 Claude Code OAuth를 SDK 경유로 재사용 —
API 키 비용 0원(ANTHROPIC_API_KEY를 env 사본에서 제거해 OAuth를 강제한다).
도구 6개는 in-process MCP 서버로 노출. 도구 실행의 행동 이벤트(on_action)는
ChatToolService 콜백 → _pending_actions 큐 → 이벤트 스트림으로 인터리브.

## 멀티턴 방식 — resume 파라미터 사용

SDK `ClaudeAgentOptions.resume` 파라미터에 ResultMessage.session_id를 전달해
이전 세션을 이어받는다. 스파이크에서 같은 클라이언트 재사용으로 검증했지만,
SDK가 `resume` 파라미터를 공식 지원하므로 이를 채택한다:
- 각 send()마다 새 ClaudeSDKClient 생성 → 메모리 누수 없음
- reset()은 저장된 session_id만 삭제 → 다음 send에서 새 세션 시작
- session_id는 `{state_dir}/agent_session.json`에 영속

## OAuth 강제 — API 키 비용 0원

ClaudeAgentOptions(env=...)에 현재 환경변수에서 ANTHROPIC_API_KEY를 제거한
사본을 전달한다. 빈 문자열도 키로 인식될 수 있으므로 dict에서 완전 삭제.
이렇게 하면 SDK는 Claude Code OAuth를 자동 재사용한다.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    create_sdk_mcp_server,
    tool,
)

from .events import ChatEvent
from .system_prompt import build_system_prompt
from .tools import TOOL_NAMES, ChatToolService

_TURN_TIMEOUT_SEC = 600  # 턴 hang 시 세션 lock 영구 점유 방지 (T9 리뷰 이관)
_MCP_SERVER_ALIAS = "st"  # mcp__st__{tool_name}
_SESSION_FILE = "agent_session.json"


def _text_result(payload: Any) -> dict:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, ensure_ascii=False, default=str),
            }
        ]
    }


def _error_result(e: Exception) -> dict:
    return {
        "content": [{"type": "text", "text": f"오류: {e}"}],
        "is_error": True,
    }


def _env_without_api_key() -> dict[str, str]:
    """현재 환경변수에서 ANTHROPIC_API_KEY를 제거한 사본을 반환한다.

    키 0원 = OAuth 강제: ANTHROPIC_API_KEY가 있으면 SDK가 키 우선 사용해
    과금 발생. 키를 완전 제거(빈 문자열도 키 취급될 수 있으므로 del 방식).
    """
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)
    return env


class ClaudeAgentAdapter:
    """Claude Agent SDK를 감싸는 어댑터 — AgentAdapter Protocol 구현.

    키 0원 = OAuth 강제. in-process MCP 서버 6개 도구. 턴 타임아웃 600초.
    """

    def __init__(
        self,
        tools: ChatToolService,
        *,
        model: str,
        state_dir: Path,
    ) -> None:
        self._tools = tools
        self._model = model
        self._state_dir = Path(state_dir)
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._session_path = self._state_dir / _SESSION_FILE
        self._pending_actions: list[dict] = []

        # on_action 콜백 주입 — 도구 실행 시 pending 큐에 추가
        # (ChatToolService는 이미 on_action을 지원하지만 여기서 재설정)
        self._tools._on_action = self._collect_action

        # in-process MCP 서버 구성
        self._mcp_server = self._build_mcp_server()

    def _collect_action(self, action: dict) -> None:
        """ChatToolService on_action 콜백 — pending 큐에 누적."""
        self._pending_actions.append(action)

    def _flush_actions(self) -> list[ChatEvent]:
        """pending_actions를 ChatEvent(action) 리스트로 변환 후 큐 비우기."""
        events: list[ChatEvent] = []
        while self._pending_actions:
            action = self._pending_actions.pop(0)
            events.append(ChatEvent(type="action", action=action))
        return events

    def _build_mcp_server(self):
        """도구 6개를 in-process MCP 서버로 등록."""
        svc = self._tools

        @tool(
            name="read_node_catalog",
            description="노드 라이브러리 전체 목록을 반환한다. "
            "파이프라인 구성 전에 반드시 호출해 실존 노드 타입·파라미터를 확인하라.",
            input_schema={},
        )
        async def _read_node_catalog(args: dict) -> dict:
            try:
                return _text_result(svc.read_node_catalog())
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="list_workspaces",
            description="user/ 및 claude/ namespace의 워크스페이스 메타 목록을 반환한다.",
            input_schema={},
        )
        async def _list_workspaces(args: dict) -> dict:
            try:
                return _text_result(svc.list_workspaces())
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="read_workspace",
            description="워크스페이스 전문(spec 포함)을 반환한다.",
            input_schema={
                "type": "object",
                "properties": {
                    "namespace": {"type": "string", "description": "user 또는 claude"},
                    "name": {"type": "string", "description": "워크스페이스 이름 [a-zA-Z0-9_-]+"},
                },
                "required": ["namespace", "name"],
            },
        )
        async def _read_workspace(args: dict) -> dict:
            try:
                return _text_result(svc.read_workspace(args["namespace"], args["name"]))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="write_workspace",
            description=(
                "파이프라인 spec을 검증 후 워크스페이스에 저장한다. "
                "기존이면 스냅샷 백업 후 덮어씀(사용자에게 되돌리기 버튼 제공). "
                "spec 형식: {nodes:[{id,type,params}], edges:[{source,target,target_port?}]}. "
                "방향이 전혀 다른 대안은 claude/ namespace로 새 워크스페이스를 만들어라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "namespace": {"type": "string", "description": "user 또는 claude"},
                    "name": {"type": "string", "description": "워크스페이스 이름 [a-zA-Z0-9_-]+"},
                    "spec": {
                        "type": "object",
                        "description": "파이프라인 spec — nodes + edges",
                    },
                    "label": {"type": "string", "description": "표시 이름 (선택)"},
                    "description": {"type": "string", "description": "설명 (선택)"},
                },
                "required": ["namespace", "name", "spec"],
            },
        )
        async def _write_workspace(args: dict) -> dict:
            try:
                return _text_result(
                    svc.write_workspace(
                        args["namespace"],
                        args["name"],
                        args["spec"],
                        label=args.get("label"),
                        description=args.get("description"),
                    )
                )
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="read_backtest_result",
            description=(
                "최근 백테스트 결과를 반환한다 — metrics(수익률·MDD·승률)와 "
                "diagnostics(청산 사유 분포·손익비·funnel·거래내역). "
                "run_index=0이 최신. 수치 없이 단정하지 말고 이 도구 결과를 근거로 해석하라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "run_index": {
                        "type": "integer",
                        "description": "0=최신, 1=직전 등 (기본 0)",
                    }
                },
                "required": [],
            },
        )
        async def _read_backtest_result(args: dict) -> dict:
            try:
                return _text_result(svc.read_backtest_result(args.get("run_index", 0)))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="create_dev_issue",
            description=(
                "새 노드·기능 요구를 개발 백로그에 기안한다. "
                "매매법에 필요한데 노드가 없으면 이 도구로 기안하고 사용자에게 알려라 — "
                "직접 코드를 만들 수 없다."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "이슈 제목"},
                    "body": {"type": "string", "description": "상세 내용 (마크다운)"},
                },
                "required": ["title", "body"],
            },
        )
        async def _create_dev_issue(args: dict) -> dict:
            try:
                return _text_result(svc.create_dev_issue(args["title"], args["body"]))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        return create_sdk_mcp_server(
            name=_MCP_SERVER_ALIAS,
            version="1.0.0",
            tools=[
                _read_node_catalog,
                _list_workspaces,
                _read_workspace,
                _write_workspace,
                _read_backtest_result,
                _create_dev_issue,
            ],
        )

    def _load_session_id(self) -> str | None:
        """영속된 session_id 로드. 없으면 None."""
        try:
            data = json.loads(self._session_path.read_text(encoding="utf-8"))
            return data.get("session_id")
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

    def _save_session_id(self, session_id: str) -> None:
        self._session_path.write_text(
            json.dumps({"session_id": session_id}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _build_options(self) -> ClaudeAgentOptions:
        """ClaudeAgentOptions 조립.

        - env: ANTHROPIC_API_KEY 제거 사본 → OAuth 강제 (키 0원)
        - setting_sources=[]: 글로벌/프로젝트 CLAUDE.md 미로딩 → system_prompt 오염 방지
        - resume: 영속된 session_id → 멀티턴 컨텍스트 유지
        """
        session_id = self._load_session_id()
        return ClaudeAgentOptions(
            model=self._model,
            system_prompt=build_system_prompt(),
            mcp_servers={_MCP_SERVER_ALIAS: self._mcp_server},
            allowed_tools=[f"mcp__{_MCP_SERVER_ALIAS}__{n}" for n in TOOL_NAMES],
            permission_mode="bypassPermissions",
            cwd=str(self._state_dir),
            setting_sources=[],          # 글로벌 CLAUDE.md 규칙 미로딩
            max_turns=25,
            resume=session_id,           # None이면 SDK가 새 세션 시작
            env=_env_without_api_key(),  # ANTHROPIC_API_KEY 제거 → OAuth 강제
        )

    async def send(self, text: str) -> AsyncIterator[ChatEvent]:  # type: ignore[override]
        """텍스트를 에이전트에 전송하고 ChatEvent를 비동기 스트림으로 반환한다.

        턴 전체에 600초 타임아웃 적용 — hang 시 세션 lock 영구 점유 방지.
        """
        try:
            async with asyncio.timeout(_TURN_TIMEOUT_SEC):
                options = self._build_options()
                async with ClaudeSDKClient(options=options) as client:
                    await client.query(text)
                    async for msg in client.receive_response():
                        # pending actions 먼저 flush (도구 호출 결과를 앞에 인터리브)
                        for ev in self._flush_actions():
                            yield ev

                        if isinstance(msg, AssistantMessage):
                            for block in msg.content:
                                if isinstance(block, TextBlock) and block.text:
                                    yield ChatEvent(type="assistant_text", text=block.text)
                        elif isinstance(msg, ResultMessage):
                            if msg.session_id:
                                self._save_session_id(msg.session_id)
                            if msg.is_error:
                                yield ChatEvent(
                                    type="error",
                                    message=f"에이전트 오류 (session={msg.session_id})",
                                )

                # 루프 후 마지막 flush
                for ev in self._flush_actions():
                    yield ev

        except asyncio.TimeoutError:
            yield ChatEvent(
                type="error",
                message=f"응답 시간 초과({_TURN_TIMEOUT_SEC}초) — 세션을 재설정하거나 다시 시도하세요.",
            )
            return

        yield ChatEvent(type="done")

    async def reset(self) -> None:
        """세션을 초기화한다 — session_id 파일 삭제로 다음 send에서 새 세션 시작."""
        try:
            self._session_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._pending_actions.clear()
