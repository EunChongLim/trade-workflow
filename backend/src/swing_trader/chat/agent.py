"""ClaudeAgentAdapter — Claude Agent SDK 기반 멀티턴 에이전트 (ADR 0010).

ClaudeIssueJudge(ADR 0009)와 동일한 Claude Code OAuth를 SDK 경유로 재사용 —
API 키 비용 0원. SDK env 옵션은 병합(process_env = {**os.environ, **options.env})
이라 env 사본 조작으로는 OAuth 강제 불가 — 프로세스 환경에서 직접 제거한다
(이 백엔드는 ANTHROPIC_API_KEY를 쓰는 코드가 없음: judge.py도 claude CLI OAuth).
도구 12개는 in-process MCP 서버로 노출. 내장 Bash/Read/Write/Edit 등은
tools=[] + strict_mcp_config=True 로 전면 비활성화 — MCP 12개만 가용.
도구 실행의 행동 이벤트(on_action)는 ChatToolService 콜백 →
_pending_actions 큐 → 이벤트 스트림으로 인터리브.

## 멀티턴 방식 — resume 파라미터 사용 (대화 단위, .scratch/ai-panel-conversations/01)

SDK `ClaudeAgentOptions.resume` 파라미터에 ResultMessage.session_id를 전달해
이전 세션을 이어받는다. 스파이크에서 같은 클라이언트 재사용으로 검증했지만,
SDK가 `resume` 파라미터를 공식 지원하므로 이를 채택한다:
- 각 send()마다 새 ClaudeSDKClient 생성 → 메모리 누수 없음
- reset(workspace, conversation)은 그 대화의 session_id만 삭제 → 다음 send에서 새 세션
- session_id는 대화별 `{state_dir}/{dir_key}/conversations/{conv_id}/agent_session.json`에
  영속 — **이전 대화 선택 = 그 대화의 session_id로 resume** (세션ID 기반 재개의 실체)
- 타임아웃·모델은 settings 매 턴 재조회 — PUT 후 다음 턴부터 핫 반영 (스펙 §4)

## OAuth 강제 — API 키 비용 0원

SDK transport는 `process_env = {**os.environ, **options.env}` 병합을 사용하므로
options.env 사본에서 키를 제거해도 os.environ의 ANTHROPIC_API_KEY가 그대로 전달된다.
따라서 __init__에서 os.environ.pop("ANTHROPIC_API_KEY", None)으로 프로세스 환경
자체에서 제거한다. 이 백엔드는 해당 키를 쓰는 코드가 없으므로 부작용 없음.

## 내장 도구 차단 — '도구 12개뿐' 가드의 실체

SDK에서 allowed_tools는 자동 승인 목록이지 가용 도구 제한이 아니다.
내장 Bash/Read/Write/Edit 등을 비활성화하려면 tools=[] 옵션이 필요하다.
strict_mcp_config=True는 이 머신의 글로벌 MCP 서버가 세션에 로드되는 것을 차단.
결과: MCP 12개(mcp__st__*)만 가용.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
import threading
from collections.abc import AsyncIterator, Callable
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

from ..settings import DEFAULT_CHAT_MODEL, DEFAULT_CHAT_TURN_TIMEOUT_SEC, SettingsStore
from .events import ChatEvent
from .system_prompt import build_system_prompt
from .tools import TOOL_NAMES, ChatToolService
from .wskey import NAME_PATTERN, dir_key, validate_workspace

logger = logging.getLogger(__name__)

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


class ClaudeAgentAdapter:
    """Claude Agent SDK를 감싸는 어댑터 — AgentAdapter Protocol 구현.

    키 0원 = OAuth 강제. in-process MCP 서버 12개 도구.
    타임아웃·모델은 settings 매 턴 재조회(핫 반영), 세션 파일은 캔버스 키별
    ``{state_dir}/{dir_key}/agent_session.json``.
    내장 도구(Bash/Read/Write/Edit 등) 전면 차단 — MCP 12개만 가용.
    """

    def __init__(
        self,
        tools: ChatToolService,
        *,
        settings: SettingsStore,
        state_dir: Path,
    ) -> None:
        self._tools = tools
        self._settings = settings
        # resume 세션 키가 cwd에 묶이므로 절대화 (cwd는 전역 고정 — 세션 분리는 session_id로)
        self._state_dir = Path(state_dir).resolve()
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._pending_actions: list[dict] = []

        # 캔버스 스코프 이전의 전역 세션 파일은 의미를 잃음 — 1회 제거
        # (resume 포인터일 뿐 보존 가치 없음 — messages 아카이브와 달리 삭제)
        try:
            (self._state_dir / _SESSION_FILE).unlink(missing_ok=True)
        except OSError:
            pass  # 잠긴 파일 등 — 치명 아님, 다음 기동에서 재시도

        # SDK env 옵션은 병합이라 무효 — 프로세스 환경에서 제거 (ADR 0010 가드)
        # (이 백엔드는 ANTHROPIC_API_KEY를 쓰는 코드가 없음: judge.py도 claude CLI OAuth)
        os.environ.pop("ANTHROPIC_API_KEY", None)

        # on_action 콜백 주입 — 도구 실행 시 pending 큐에 추가
        # (ChatToolService는 이미 on_action을 지원하지만 여기서 재설정)
        self._tools._on_action = self._collect_action

        # in-process MCP 서버 구성
        self._mcp_server = self._build_mcp_server()

        # SDK 서브프로세스 전용 이벤트 루프 스레드 (lazy) — _ensure_sdk_loop 참조
        self._sdk_loop: asyncio.AbstractEventLoop | None = None
        self._sdk_thread: threading.Thread | None = None

    def _ensure_sdk_loop(self) -> asyncio.AbstractEventLoop:
        """SDK 턴을 돌릴 서브프로세스 가능 전용 루프 (daemon 스레드, lazy 기동).

        서버 루프에 의존하면 안 되는 이유: Windows에서 `uvicorn --reload`는
        SelectorEventLoop를 쓰고(README 기본 dev 명령), 이 루프는 asyncio
        서브프로세스를 지원하지 않아 SDK spawn이 NotImplementedError(str이 빈
        문자열) → "Failed to start Claude Code: "로 죽는다 — 실측 재현.
        전 플랫폼 단일 경로로 전용 루프를 사용한다 (win32=Proactor 강제).
        """
        if (
            self._sdk_loop is not None
            and self._sdk_thread is not None
            and self._sdk_thread.is_alive()
        ):
            return self._sdk_loop
        if sys.platform == "win32":
            loop: asyncio.AbstractEventLoop = asyncio.ProactorEventLoop()
        else:  # pragma: no cover — win32 개발 환경
            loop = asyncio.new_event_loop()
        thread = threading.Thread(
            target=loop.run_forever, name="chat-sdk-loop", daemon=True
        )
        thread.start()
        self._sdk_loop = loop
        self._sdk_thread = thread
        return loop

    def _model(self) -> str:
        """매 턴 settings 재조회 — chat_model 핫 반영 (스펙 §4)."""
        return self._settings.get("chat_model", DEFAULT_CHAT_MODEL)

    def _turn_timeout(self) -> float:
        raw = self._settings.get("chat_turn_timeout_sec", DEFAULT_CHAT_TURN_TIMEOUT_SEC)
        try:
            return float(raw)
        except (TypeError, ValueError):
            # settings.json 손편집 오타("10m"·null 등) — 기본값으로 관용 (채팅을 죽이지 않는다)
            return float(DEFAULT_CHAT_TURN_TIMEOUT_SEC)

    def timeout_message(self, timeout_sec: float) -> str:
        """타임아웃 안내 문구 — 그때까지 시작한 백테스트 횟수를 함께 말한다.

        (Task C1) run_backtest는 배경 스레드로 넘어가 턴이 끝난 뒤에도 계속
        돈다 — 그래서 턴이 타임아웃돼도 "돌린 것이 전부 날아갔다"가 아니다.
        오히려 그 반대: 시작된 백테스트는 타임아웃과 무관하게 백그라운드에서
        계속 실행되고, read_run_status로 진행을, 끝나면 list_runs로 결과를
        볼 수 있다는 사실을 붙인다. 인라인으로 문구를 조립하면 테스트하기
        어려워 메서드로 뽑아냈다.
        """
        started = sum(
            1 for a in self._pending_actions if a.get("kind") == "backtest_started"
        )
        tail = (
            f" 그때까지 백테스트를 {started}회 시작했습니다 — 백그라운드에서 계속 "
            "실행되니 다음 턴에 read_run_status로 진행을 확인하세요."
            if started
            else ""
        )
        return f"응답 시간 초과({int(timeout_sec)}초) — 다시 시도해 주세요.{tail}"

    def _session_path(self, workspace: str, conversation: str) -> Path:
        return (
            self._state_dir / dir_key(workspace) / "conversations"
            / conversation / _SESSION_FILE
        )

    @staticmethod
    def _validate_conversation(conversation: str) -> None:
        """심층 방어 — 대화 id 형식 검증 (session.py가 선검증하지만 이중 가드)."""
        if not NAME_PATTERN.fullmatch(conversation):
            raise ValueError(
                f"대화 id {conversation!r}는 [a-zA-Z0-9_-]+ 형식이어야 한다"
            )

    def _collect_action(self, action: dict) -> None:
        """ChatToolService on_action 콜백 — pending 큐에 누적."""
        self._pending_actions.append(action)

    def _drain_actions(self) -> list[ChatEvent]:
        """pending_actions를 ChatEvent(action) 리스트로 변환 후 큐 비우기."""
        events: list[ChatEvent] = []
        while self._pending_actions:
            action = self._pending_actions.pop(0)
            events.append(ChatEvent(type="action", action=action))
        return events

    def _build_mcp_server(self):
        """도구 12개를 in-process MCP 서버로 등록."""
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
            description=(
                "user/·claude/ namespace와 draft 미러(존재 시)의 "
                "워크스페이스 메타 목록을 반환한다."
            ),
            input_schema={},
        )
        async def _list_workspaces(args: dict) -> dict:
            try:
                return _text_result(svc.list_workspaces())
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="read_workspace",
            description=(
                "워크스페이스 전문(spec 포함)을 반환한다. "
                "사용자가 편집 중인 미저장 캔버스는 namespace='draft', name='draft'."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "namespace": {"type": "string",
                                  "description": "user·claude 또는 draft(미저장 캔버스)"},
                    "name": {"type": "string",
                             "description": "워크스페이스 이름 [a-zA-Z0-9_-]+ (draft면 'draft')"},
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
                "사용자가 편집 중인 캔버스를 직접 고치려면 namespace='draft', name='draft'. "
                "spec 형식: {nodes:[{id,type,params}], edges:[{source,target,target_port?}]}. "
                "방향이 전혀 다른 대안은 claude/ namespace로 새 워크스페이스를 만들어라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "namespace": {"type": "string",
                                  "description": "user·claude 또는 draft(미저장 캔버스)"},
                    "name": {"type": "string",
                             "description": "워크스페이스 이름 [a-zA-Z0-9_-]+ (draft면 'draft')"},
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
                "캔버스의 최근 백테스트 결과를 반환한다 — metrics(수익률·MDD·승률)와 "
                "diagnostics(청산 사유 분포·손익비·funnel·거래내역). 기본은 현재 대화 중인 "
                "캔버스의 최신 런(run_index=0). 결과의 workspace·at(실행 시각)을 해석문에 "
                "명시하라. no_run_for_workspace가 오면 그 캔버스 기록이 없는 것 — "
                "global_latest를 볼지 사용자에게 물어라. 수치 없이 단정하지 말라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "run_index": {
                        "type": "integer",
                        "description": "0=최신, 1=직전 등 (기본 0)",
                    },
                    "workspace": {
                        "type": "string",
                        "description": "조회할 캔버스 키 (예: user/foo, draft). 생략=현재 캔버스",
                    },
                },
                "required": [],
            },
        )
        async def _read_backtest_result(args: dict) -> dict:
            try:
                return _text_result(
                    svc.read_backtest_result(
                        args.get("run_index", 0), workspace=args.get("workspace")
                    )
                )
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

        @tool(
            name="run_backtest",
            description=(
                "저장된 캔버스의 백테스트를 **시작**한다 — 끝을 기다리지 않고 즉시 "
                "돌아온다. 먼저 write_workspace로 저장한 뒤 그 키로 실행하라 — 화면에 "
                "보이는 것과 돌린 것이 같아야 한다. 실험은 ai/ 네임스페이스에 쌓아라 "
                "(사용자 캔버스를 시행착오로 덮지 않기 위해서다). mode가 백테스트가 "
                "아닌 스펙은 거부된다 — AI는 주문을 낼 수 없다.\n"
                "**반환은 시작 확인일 뿐 결과가 아니다** — 몇 분~몇십 분 뒤에 끝난다. "
                "그 사이 결과를 지어내 보고하지 마라. 반환의 job_id는 이 실행 작업 "
                "자체의 식별자일 뿐 run_history의 run_id가 아니다 — 그 진짜 run_id는 "
                "완료 후 read_run_status의 result.run_id에만 있다. 이미 하나가 도는 "
                "중이면 새로 시작하지 않고 거부된다(사용자에게 기다리라고 말하라 — "
                "반복 재시도하지 마라). 진행·완료는 read_run_status로, 실제 결과 "
                "(수익률·MDD 등, in_sample_repeat 포함)는 끝난 뒤 "
                "read_backtest_result·list_runs로 **별도 호출**에서 확인하라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "namespace": {"type": "string", "description": "ai · user · claude · draft"},
                    "name": {"type": "string", "description": "캔버스 이름"},
                },
                "required": ["namespace", "name"],
            },
        )
        async def _run_backtest(args: dict) -> dict:
            try:
                return _text_result(svc.run_backtest(args["namespace"], args["name"]))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="read_run_status",
            description=(
                "진행 중인 백테스트의 진행 상황, 없으면 마지막으로 끝난 백테스트의 "
                "종료 상태(done/error/cancelled)를 반환한다. 아무 것도 돈 적이 없으면 "
                "그렇다고 말한다. 반환의 job_id는 이 배경 실행 작업 자체의 식별자다 — "
                "run_history의 진짜 run_id와는 다르며, 완료(done) 시 result.run_id에 있다.\n"
                "**반복 호출로 폴링하지 마라.** 한 번 상태를 확인해 사용자에게 알리고, "
                "다음은 사용자가 다시 물어볼 때 확인하라 — 짧은 간격으로 계속 부르는 "
                "것은 사용자를 기다리게 하면서 토큰만 태운다. 완료 이후의 실제 결과는 "
                "이 도구가 아니라 read_backtest_result·list_runs에 있다."
            ),
            input_schema={},
        )
        async def _read_run_status(args: dict) -> dict:
            try:
                return _text_result(svc.read_run_status())
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="list_runs",
            description=(
                "이 캔버스에서 지금까지 돌린 실험 목록(새 것부터). 비교할 런을 고르는 데 "
                "쓴다. 거래 내역은 실리지 않는다 — 상세는 read_backtest_result, 두 안의 "
                "차이는 compare_runs로 본다."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "workspace": {
                        "type": "string",
                        "description": "캔버스 키 (예: ai/exp-1). 생략=현재 캔버스",
                    },
                    "limit": {"type": "integer", "description": "최대 개수 (기본 20)"},
                },
                "required": [],
            },
        )
        async def _list_runs(args: dict) -> dict:
            try:
                return _text_result(
                    svc.list_runs(args.get("workspace"), args.get("limit", 20))
                )
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="read_verified_findings",
            description=(
                "이미 검증된 결론(ADR·CONTEXT.md)을 읽는다. doc 생략 시 목록(name+title), "
                "doc을 주면 그 문서 전문을 반환한다. 새 전략·파라미터를 제안하기 전에 "
                "먼저 확인하라 — 책·데이터로 이미 반증된 아이디어를 재제안하지 않기 위해서다."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "doc": {
                        "type": "string",
                        "description": (
                            "문서 이름 — ADR 번호 앞자리(예: '0008') 또는 'CONTEXT'. "
                            "생략하면 전체 목록."
                        ),
                    },
                },
                "required": [],
            },
        )
        async def _read_verified_findings(args: dict) -> dict:
            try:
                return _text_result(svc.read_verified_findings(args.get("doc")))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="request_node_build",
            description=(
                "매매법에 꼭 필요한데 카탈로그에 없는 노드의 **빌드를 요청**한다 — "
                "개발 에이전트가 실제로 구현한다(ADR 0015). 즉시 만들어지지 않는다: "
                "사용자가 채팅의 승인 카드를 눌러야 시작되고, 수 분 걸린다. 완료 후 "
                "사용자가 [적용(재시작)]을 눌러야 카탈로그에 나타난다 — 그때까지 "
                "결과를 지어내지 마라. requirement_md에는 노드의 역할(발굴/타점/퇴출/"
                "청산)·입출력 컬럼·파라미터·데이터 소스(외부 API면 명시)를 구체적으로 "
                "쓰라. 단순 아이디어 기록이나 노드 외 기능 요구는 create_dev_issue를 쓰라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "노드 이름/제목"},
                    "requirement_md": {
                        "type": "string",
                        "description": "요구사항 상세 (마크다운) — 역할·입출력·파라미터·데이터 소스",
                    },
                },
                "required": ["title", "requirement_md"],
            },
        )
        async def _request_node_build(args: dict) -> dict:
            try:
                return _text_result(
                    svc.request_node_build(args["title"], args["requirement_md"])
                )
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool(
            name="compare_runs",
            description=(
                "두 런을 나란히 놓는다 — 지표 차이와 **스펙 차이**를 함께 본다. "
                "period_note가 채워져 있으면 백테스트 구간이 서로 다른 비교이므로 "
                "성과 차이를 전략 차이로 단정하지 말라."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "run_id_a": {"type": "string", "description": "비교 대상 A의 run_id"},
                    "run_id_b": {"type": "string", "description": "비교 대상 B의 run_id"},
                },
                "required": ["run_id_a", "run_id_b"],
            },
        )
        async def _compare_runs(args: dict) -> dict:
            try:
                return _text_result(svc.compare_runs(args["run_id_a"], args["run_id_b"]))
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
                _run_backtest,
                _read_run_status,
                _list_runs,
                _compare_runs,
                _read_verified_findings,
                _request_node_build,
            ],
        )

    def _load_session_id(self, workspace: str, conversation: str) -> str | None:
        """해당 대화의 영속된 session_id 로드. 없으면 None."""
        try:
            data = json.loads(
                self._session_path(workspace, conversation).read_text(encoding="utf-8")
            )
            return data.get("session_id")
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

    def _save_session_id(self, workspace: str, conversation: str, session_id: str) -> None:
        p = self._session_path(workspace, conversation)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps({"session_id": session_id}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _build_options(self, workspace: str, conversation: str) -> ClaudeAgentOptions:
        """ClaudeAgentOptions 조립.

        - tools=[]: 내장 도구(Bash/Read/Write/Edit 등) 전면 비활성 — MCP 12개만 가용.
          이것이 '도구 12개뿐' 가드의 실체 (allowed_tools는 자동 승인 목록, 제한 아님).
        - strict_mcp_config=True: 이 머신의 글로벌 MCP 서버가 세션에 로드되는 것 차단.
        - setting_sources=[]: 글로벌/프로젝트 CLAUDE.md 미로딩 → system_prompt 오염 방지.
        - model: settings 매 턴 재조회 — chat_model 핫 반영.
        - resume: 해당 대화의 영속된 session_id → 대화별 멀티턴 컨텍스트 유지.
        """
        session_id = self._load_session_id(workspace, conversation)
        return ClaudeAgentOptions(
            model=self._model(),
            system_prompt=build_system_prompt(),
            mcp_servers={_MCP_SERVER_ALIAS: self._mcp_server},
            allowed_tools=[f"mcp__{_MCP_SERVER_ALIAS}__{n}" for n in TOOL_NAMES],
            tools=[],                        # 내장 도구 전부 비활성 + 우리 MCP 12개만
            strict_mcp_config=True,          # 글로벌 MCP 서버 세션 로드 차단
            permission_mode="bypassPermissions",
            cwd=str(self._state_dir),
            setting_sources=[],              # 글로벌 CLAUDE.md 규칙 미로딩
            max_turns=25,
            resume=session_id,               # None이면 SDK가 새 세션 시작
            stderr=lambda line: logger.debug("claude stderr: %s", line),
        )

    async def _run_turn(
        self,
        text: str,
        workspace: str,
        conversation: str,
        emit: Callable[[ChatEvent], None],
    ) -> bool:
        """SDK 세션 1회 실행 — 이벤트를 emit으로 흘리고 출력 발생 여부를 반환.

        전용 SDK 루프 스레드에서 실행된다(_ensure_sdk_loop) — emit은 호출자가
        메인 루프로 thread-safe하게 배달한다. 예외 시 이미 출력이 있었다면
        예외 객체에 ``_st_produced`` 표식 — 호출자(produce)의 죽은 resume
        재시도 게이트가 이중 실행을 차단한다.

        (Task C1) run_backtest가 더 이상 도구 호출 안에서 블로킹하지 않으므로
        —배경 스레드로 넘어가 즉시 반환한다(chat/background_runs.py)— 예전에
        여기 있던 ``tool_progress`` emit 직결 배선(턴이 도는 동안 진행을
        실시간으로 보여주려던 것)은 더 필요 없다. 진행은 이제
        ``read_run_status`` 도구 호출의 반환값으로, 완료 결과는
        ``read_backtest_result``·``list_runs``로 별도 확인한다.
        """
        produced = False
        try:
            options = self._build_options(workspace, conversation)
            async with ClaudeSDKClient(options=options) as client:
                await client.query(text)
                async for msg in client.receive_response():
                    # pending actions 먼저 flush (도구 호출 결과를 앞에 인터리브)
                    for ev in self._drain_actions():
                        produced = True
                        emit(ev)

                    if isinstance(msg, AssistantMessage):
                        for block in msg.content:
                            if isinstance(block, TextBlock) and block.text:
                                produced = True
                                emit(
                                    ChatEvent(type="assistant_text", text=block.text)
                                )
                    elif isinstance(msg, ResultMessage):
                        if msg.session_id:
                            self._save_session_id(
                                workspace, conversation, msg.session_id
                            )
                        if msg.is_error:
                            produced = True
                            emit(
                                ChatEvent(
                                    type="error",
                                    message=f"에이전트 오류 (session={msg.session_id})",
                                )
                            )
        except Exception as e:
            if produced:
                e._st_produced = True  # 재시도 게이트 표식 (자체 속성)
            raise
        return produced

    async def _run_turn_on_sdk_loop(
        self,
        text: str,
        workspace: str,
        conversation: str,
        queue: "asyncio.Queue[ChatEvent | None]",
    ) -> bool:
        """_run_turn을 전용 SDK 루프에서 실행하고 완료를 기다린다.

        이벤트는 call_soon_threadsafe로 메인 루프의 queue에 배달. 취소/타임아웃은
        wrap_future 취소 → run_coroutine_threadsafe가 SDK 루프의 태스크로 전파
        → SDK aexit 정리가 그 루프에서 계속 진행된다.
        """
        main_loop = asyncio.get_running_loop()

        def emit(ev: ChatEvent) -> None:
            try:
                main_loop.call_soon_threadsafe(queue.put_nowait, ev)
            except Exception:
                # 이벤트 전달 실패가 지금 도는 턴 자체를 죽이면 안 된다. 메인
                # 루프가 이미 닫혔으면(연결 종료 경합 등) call_soon_threadsafe가
                # RuntimeError를 던지는데, 그게 그대로 올라가면 SDK 정리가
                # 중간에 끊긴다. 이 이벤트는 유실되지만(받을 소비자가 이미
                # 없다) 정리는 계속된다.
                # (Task C1 리뷰) run_backtest는 더 이상 이 턴 안에서 블로킹하지
                # 않으므로 — 배경 스레드로 즉시 넘어간다 — emit이 블로킹 중인
                # 백테스트 안쪽에서 불릴 일은 더 없다. 배경 실행의 진행은
                # ActiveRunRegistry가 받고(chat/background_runs.py), UI는
                # GET /runs/active로 읽는다 — 이 emit·queue와는 별개 경로다.
                pass

        fut = asyncio.run_coroutine_threadsafe(
            self._run_turn(text, workspace, conversation, emit),
            self._ensure_sdk_loop(),
        )
        return await asyncio.wrap_future(fut)

    async def send(
        self, text: str, *, workspace: str, conversation: str
    ) -> AsyncIterator[ChatEvent]:
        """텍스트를 에이전트에 전송하고 ChatEvent를 비동기 스트림으로 반환한다.

        생산자 태스크 + Queue 구조:
        - produce() 태스크 안에 asyncio.timeout — yield 중단 없이 타임아웃 취소가
          SDK await에만 떨어진다 (yield 중 타임아웃 발화 시 소비자 태스크 죽음 방지).
        - 소비자(caller)가 aclose()하면 finally에서 태스크 취소 → SDK 정리 보장.
        턴 전체에 settings의 chat_turn_timeout_sec 타임아웃 적용(기본 600초)
        — hang 시 세션 lock 영구 점유 방지.

        (Task C1) run_backtest는 더 이상 이 턴 안에서 블로킹하지 않으므로
        —배경 스레드로 즉시 넘어간다(chat/background_runs.py)— 예전에 여기
        있던 턴 전용 ``cancel_event`` 주입(aclose→task.cancel()이 못 끊는
        동기 백테스트 루프를 협조적으로 멈추려던 것)은 더 필요 없다. 배경
        백테스트를 멈추는 유일한 경로는 이제 ``POST /runs/active/cancel``
        (해당 레지스트리 자신의 cancel_event를 set한다) — 채팅 ⏹는 SDK
        왕복(asyncio task)만 끊을 뿐 배경 스레드에는 닿지 않는다.
        """
        queue: asyncio.Queue[ChatEvent | None] = asyncio.Queue()

        async def produce() -> None:
            # 이전 턴 잔류물 차단 — produce 시작 시 명시적 초기화 (clear는 예외 불가)
            self._pending_actions.clear()
            # except 핸들러 참조 안전용 선바인딩(상수라 예외 불가) — 실값은 try 안에서 재조회.
            # 타임아웃 발화는 asyncio.timeout(timeout_sec) 진입 후에만 가능하므로
            # 타임아웃 메시지에는 항상 실제 사용된 값이 표기된다.
            timeout_sec = float(DEFAULT_CHAT_TURN_TIMEOUT_SEC)
            try:
                # 모든 가용 로직을 try 안에 — 어디서 예외가 나도 finally 센티널이
                # 큐에 들어가 소비자 영구 대기(=세션 lock 영구 점유)를 구조적으로 차단.
                validate_workspace(workspace)  # 심층 방어 — 위반 시 error 이벤트로 변환
                self._validate_conversation(conversation)
                # 도구 기본 캔버스 바인딩 — 전역 1턴 직렬화라 레이스 없음 (스펙 §2)
                self._tools.set_current_workspace(workspace)
                timeout_sec = self._turn_timeout()
                async with asyncio.timeout(timeout_sec):
                    had_resume = (
                        self._load_session_id(workspace, conversation) is not None
                    )
                    try:
                        produced = await self._run_turn_on_sdk_loop(
                            text, workspace, conversation, queue
                        )
                    except Exception as e:
                        # 죽은 resume 자가 치유 — Claude Code 트랜스크립트는 ~30일
                        # 청소되는데 포인터는 영구라 resume이 hard-fail할 수 있다.
                        # 출력 0의 기동 실패 + resume이 있었을 때만: 포인터 무효화
                        # 후 새 세션으로 1회 재시도 (출력이 있었으면 도구가 이미
                        # 실행됐을 수 있어 이중 실행 금지 — 재시도 안 함).
                        if (
                            not had_resume
                            or getattr(e, "_st_produced", False)
                            or self._pending_actions
                        ):
                            raise
                        logger.warning(
                            "resume 실패 — 세션 포인터 무효화 후 새 세션 재시도: %s", e
                        )
                        try:
                            self._session_path(workspace, conversation).unlink(
                                missing_ok=True
                            )
                        except OSError:
                            pass
                        produced = await self._run_turn_on_sdk_loop(
                            text, workspace, conversation, queue
                        )
                    del produced  # 반환값은 재시도 게이트용 — 이후 미사용
                    # 루프 후 마지막 flush
                    for ev in self._drain_actions():
                        queue.put_nowait(ev)
                queue.put_nowait(ChatEvent(type="done"))

            except (asyncio.TimeoutError, TimeoutError):
                # 문구는 pending_actions가 비워지기(drain) 전에 만든다 — 실행
                # 횟수를 세려면 아직 큐로 옮기지 않은 이번 턴의 행동이 필요하다.
                message = self.timeout_message(timeout_sec)
                # 타임아웃 전 실행된 도구 행동 보존 (write_workspace 스냅샷 정보 등)
                for ev in self._drain_actions():
                    queue.put_nowait(ev)
                queue.put_nowait(ChatEvent(type="error", message=message))
            except Exception as e:
                queue.put_nowait(ChatEvent(type="error", message=str(e)))
            finally:
                queue.put_nowait(None)  # 종료 센티널

        task = asyncio.create_task(produce())
        try:
            while True:
                ev = await queue.get()
                if ev is None:
                    break
                yield ev
        finally:
            if not task.done():
                task.cancel()  # 소비자 중단(aclose) 시 생산자도 정리
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def reset(self, workspace: str, conversation: str | None = None) -> None:
        """해당 대화의 SDK 세션만 초기화 — 다음 send에서 새 세션 시작.

        conversation=None이면 파일 조작 없음 (manager가 대화 단위로만 호출).
        """
        # 심층 방어 — session.reset이 선검증하므로 실경로 도달 불가 (위반 시 ValueError 전파)
        validate_workspace(workspace)
        if conversation is not None:
            self._validate_conversation(conversation)
            try:
                self._session_path(workspace, conversation).unlink(missing_ok=True)
            except OSError:
                pass
        self._pending_actions.clear()
