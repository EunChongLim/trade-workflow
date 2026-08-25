"""ClaudeAgentAdapter._build_options() 단위 테스트 (ADR 0010 코드 리뷰 픽스).

라이브 SDK 호출 없이 옵션 객체만 검사 — ClaudeSDKClient 기동 불필요.
검증 항목:
  C2: tools=[] (내장 도구 전면 비활성), strict_mcp_config=True
  C2: allowed_tools 정확히 mcp__st__{11개}
  C1: os.environ에 ANTHROPIC_API_KEY 없음 (프로세스 환경에서 제거)
  캔버스 스코프(스펙 2026-06-12 §2): 세션 파일 키별 분리, reset(workspace) 격리,
    send가 도구에 현재 캔버스 바인딩
  핫 반영(스펙 §4): chat_model·chat_turn_timeout_sec을 settings에서 매 턴 재조회
"""

from __future__ import annotations

import asyncio
import os

import pytest

from swing_trader.chat.agent import ClaudeAgentAdapter, _MCP_SERVER_ALIAS
from swing_trader.chat.tools import TOOL_NAMES
from swing_trader.settings import DEFAULT_CHAT_MODEL, SettingsStore


def _mk_adapter(tmp_path, svc, **settings_values):
    """SettingsStore + 어댑터 조립 헬퍼 — conftest svc 재사용."""
    store = SettingsStore(tmp_path / "settings.json")
    for k, v in settings_values.items():
        store.set(k, v)
    return ClaudeAgentAdapter(svc, settings=store, state_dir=tmp_path / "chat"), store


@pytest.fixture()
def adapter(tmp_path, svc):
    """ClaudeAgentAdapter 인스턴스 — 실제 MCP 서버 포함."""
    a, _store = _mk_adapter(tmp_path, svc, chat_model="claude-sonnet-4-6")
    return a


# ── C2: 내장 도구 차단 ───────────────────────────────────────────────────────

def test_build_options_tools_empty(adapter):
    """tools=[] — 내장 Bash/Read/Write/Edit 전면 비활성."""
    opts = adapter._build_options("draft", "c1")
    assert opts.tools == [], f"내장 도구가 비활성화되지 않음: {opts.tools}"


def test_build_options_strict_mcp_config(adapter):
    """strict_mcp_config=True — 글로벌 MCP 서버 세션 로드 차단."""
    opts = adapter._build_options("draft", "c1")
    assert opts.strict_mcp_config is True


def test_build_options_allowed_tools_exactly_twelve_mcp(adapter):
    """allowed_tools == mcp__st__{TOOL_NAMES} 정확히 12개(ADR 0015: request_node_build 추가)."""
    opts = adapter._build_options("draft", "c1")
    expected = {f"mcp__{_MCP_SERVER_ALIAS}__{n}" for n in TOOL_NAMES}
    assert set(opts.allowed_tools) == expected
    assert len(opts.allowed_tools) == 12


def test_registered_mcp_tools_match_tool_names(adapter):
    """create_sdk_mcp_server(tools=[...])에 실제 등록된 도구 이름 == TOOL_NAMES.

    allowed_tools는 TOOL_NAMES에서 동적으로 만들어지므로, TOOL_NAMES에 이름만
    추가하고 tools=[...] 등록(_build_mcp_server의 create_sdk_mcp_server 호출)에
    새 @tool 함수를 넣는 걸 깜빡해도 위 test_build_options_allowed_tools_*는
    통과한다 — allowed_tools 쪽은 그냥 TOOL_NAMES를 그대로 베낀 것이지, 실제
    MCP 서버가 그 도구를 갖고 있는지 확인하지 않는다(Task 6에서 실제로 이 틈이
    있었다). MCP 서버가 tools/list에 무엇을 응답하는지 직접 물어야 잡힌다.
    """
    from mcp.types import ListToolsRequest

    instance = adapter._mcp_server["instance"]
    handler = instance.request_handlers[ListToolsRequest]
    result = asyncio.run(handler(ListToolsRequest(method="tools/list")))
    registered = {t.name for t in result.root.tools}
    assert registered == set(TOOL_NAMES)


# ── C1: OAuth 강제 — 프로세스 환경에서 키 제거 ────────────────────────────

def test_anthropic_api_key_removed_from_environ(tmp_path, svc, monkeypatch):
    """__init__ 후 os.environ에 ANTHROPIC_API_KEY 없음."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-should-be-removed")
    _adapter, _store = _mk_adapter(tmp_path, svc)
    assert "ANTHROPIC_API_KEY" not in os.environ


# ── model·타임아웃 — settings 매 턴 재조회 (핫 반영) ────────────────────────

def test_build_options_model_defaults_when_unset(tmp_path, svc):
    """chat_model 미설정이면 DEFAULT_CHAT_MODEL 폴백."""
    adapter, _store = _mk_adapter(tmp_path, svc)
    assert adapter._build_options("draft", "c1").model == DEFAULT_CHAT_MODEL


def test_model_is_read_per_turn_from_settings(tmp_path, svc):
    adapter, store = _mk_adapter(tmp_path, svc, chat_model="claude-sonnet-4-6")
    assert adapter._build_options("draft", "c1").model == "claude-sonnet-4-6"
    store.set("chat_model", "claude-haiku-4-5-20251001")  # 핫 변경
    assert adapter._build_options("draft", "c1").model == "claude-haiku-4-5-20251001"


def test_turn_timeout_is_read_from_settings(tmp_path, svc):
    adapter, store = _mk_adapter(tmp_path, svc)
    assert adapter._turn_timeout() == 600.0
    store.set("chat_turn_timeout_sec", 120)
    assert adapter._turn_timeout() == 120.0


def test_turn_timeout_falls_back_on_corrupt_setting(tmp_path, svc):
    """settings.json 손편집 오타 — 기본값으로 관용, 채팅 턴을 죽이지 않는다."""
    adapter, store = _mk_adapter(tmp_path, svc)
    store.set("chat_turn_timeout_sec", "10m")  # 손편집 오타 시뮬레이션 (ValueError 경로)
    assert adapter._turn_timeout() == 600.0
    store.set("chat_turn_timeout_sec", None)  # null (TypeError 경로)
    assert adapter._turn_timeout() == 600.0


def test_build_options_system_prompt_not_empty(adapter):
    opts = adapter._build_options("draft", "c1")
    assert opts.system_prompt and len(opts.system_prompt) > 20


# ── resume: 대화별 세션 파일 (.scratch/ai-panel-conversations/01) ───────────

def test_build_options_resume_none_when_no_file(adapter):
    """session_id 파일 없으면 resume=None → 새 세션."""
    opts = adapter._build_options("draft", "c1")
    assert opts.resume is None


def test_session_files_are_per_conversation(tmp_path, svc):
    """같은 캔버스라도 대화가 다르면 세션이 갈린다 — 대화 선택 = 그 세션으로 resume."""
    adapter, _store = _mk_adapter(tmp_path, svc)
    adapter._save_session_id("user/a", "c1", "sid-a1")
    adapter._save_session_id("user/a", "c2", "sid-a2")
    adapter._save_session_id("draft", "c1", "sid-d")
    assert adapter._load_session_id("user/a", "c1") == "sid-a1"
    assert adapter._load_session_id("user/a", "c2") == "sid-a2"
    assert adapter._load_session_id("draft", "c1") == "sid-d"
    assert adapter._load_session_id("user/none", "c1") is None
    assert adapter._build_options("user/a", "c1").resume == "sid-a1"
    assert adapter._build_options("user/a", "c2").resume == "sid-a2"


def test_reset_clears_only_target_conversation_session(tmp_path, svc):
    adapter, _store = _mk_adapter(tmp_path, svc)
    adapter._save_session_id("user/a", "c1", "sid-a1")
    adapter._save_session_id("user/a", "c2", "sid-a2")
    asyncio.run(adapter.reset("user/a", "c1"))
    assert adapter._load_session_id("user/a", "c1") is None
    assert adapter._load_session_id("user/a", "c2") == "sid-a2"


def test_legacy_global_session_file_removed_on_init(tmp_path, svc):
    """캔버스 스코프 이전의 전역 agent_session.json은 __init__에서 1회 제거."""
    state_dir = tmp_path / "chat"
    state_dir.mkdir(parents=True)
    legacy = state_dir / "agent_session.json"
    legacy.write_text('{"session_id": "old"}', encoding="utf-8")
    _adapter, _store = _mk_adapter(tmp_path, svc)
    assert not legacy.exists()


# ── send: 도구에 현재 캔버스 바인딩 ─────────────────────────────────────────

def test_send_sets_current_workspace_on_tools(tmp_path, svc, monkeypatch):
    """send가 SDK 호출 전 tools에 현재 캔버스를 바인딩한다 (read_backtest 기본값의 실체)."""
    adapter, _store = _mk_adapter(tmp_path, svc)
    captured = {}
    adapter._tools.set_current_workspace = lambda ws: captured.setdefault("ws", ws)
    # 실 SDK subprocess 기동 차단 — set_current_workspace 이후 즉시 예외
    # (구현 계약: set_current_workspace가 _build_options보다 먼저 호출된다)
    monkeypatch.setattr(
        adapter,
        "_build_options",
        lambda ws, conv: (_ for _ in ()).throw(RuntimeError("stop")),
    )

    async def consume_one():
        agen = adapter.send("hi", workspace="user/a", conversation="c1")
        try:
            await asyncio.wait_for(agen.__anext__(), timeout=2)
        except Exception:
            pass  # error 이벤트/종료 무관 — set_current_workspace 호출만 검증
        finally:
            await agen.aclose()

    asyncio.run(consume_one())
    assert captured["ws"] == "user/a"


# ── state_dir 절대화 ────────────────────────────────────────────────────────

def test_state_dir_is_absolute(adapter):
    """state_dir가 절대경로로 저장된다 (resume 세션 키가 cwd에 묶이지 않도록)."""
    assert adapter._state_dir.is_absolute()


# ── 죽은 resume 자가 치유 (멀티에이전트 리뷰 확정 major) ────────────────────
# Claude Code 세션 트랜스크립트는 ~30일 청소되는데 agent_session.json 포인터는
# 영구 — 죽은 id로 resume하면 CLI가 hard-fail(exit 1)한다. 출력 0 상태의 기동
# 실패면 포인터를 무효화하고 새 세션으로 1회 재시도해야 한다.

class _FakeClientResumeDies:
    """resume 설정 시 기동에서 죽고, resume=None이면 정상(빈 응답)인 fake SDK 클라."""

    instances: list = []

    def __init__(self, options=None):
        type(self).instances.append(options)
        self._options = options

    async def __aenter__(self):
        if self._options.resume is not None:
            raise RuntimeError(
                "Command failed with exit code 1: No conversation found "
                f"with session ID: {self._options.resume}"
            )
        return self

    async def __aexit__(self, *args):
        return False

    async def query(self, text):
        pass

    async def receive_response(self):
        return
        yield  # pragma: no cover — async generator 표식


async def _drain_send(adapter, **kw):
    agen = adapter.send("hi", **kw)
    try:
        return [e async for e in agen]
    finally:
        await agen.aclose()


def test_dead_resume_pointer_self_heals(tmp_path, svc, monkeypatch):
    """죽은 session_id → 포인터 무효화 + 새 세션 재시도 → 턴이 done으로 완료."""
    from swing_trader.chat import agent as agent_mod

    adapter, _store = _mk_adapter(tmp_path, svc)
    adapter._save_session_id("draft", "c1", "sid-dead")
    _FakeClientResumeDies.instances = []
    monkeypatch.setattr(agent_mod, "ClaudeSDKClient", _FakeClientResumeDies)

    out = asyncio.run(_drain_send(adapter, workspace="draft", conversation="c1"))
    assert out[-1].type == "done", f"자가 치유 실패: {[e.model_dump() for e in out]}"
    # 1차(resume=sid-dead) + 2차(resume=None) 두 번 기동
    resumes = [o.resume for o in _FakeClientResumeDies.instances]
    assert resumes == ["sid-dead", None]
    # 죽은 포인터는 제거됨 — 다음 턴은 처음부터 새 세션
    assert adapter._load_session_id("draft", "c1") is None


def test_sdk_runs_on_dedicated_subprocess_loop(tmp_path, svc, monkeypatch):
    """SDK 턴은 전용 루프 스레드(chat-sdk-loop)에서 돈다.

    회귀 가드: Windows `uvicorn --reload`(README dev 명령)는 SelectorEventLoop라
    asyncio 서브프로세스를 지원하지 않아 서버 루프에서 spawn하면
    "Failed to start Claude Code: "(NotImplementedError, 빈 str)로 죽는다 — 실측.
    """
    import threading

    from swing_trader.chat import agent as agent_mod

    seen: dict = {}

    class _ThreadRecordingClient(_FakeClientResumeDies):
        instances: list = []

        async def __aenter__(self):
            seen["thread"] = threading.current_thread().name
            return self

    adapter, _store = _mk_adapter(tmp_path, svc)
    monkeypatch.setattr(agent_mod, "ClaudeSDKClient", _ThreadRecordingClient)
    out = asyncio.run(_drain_send(adapter, workspace="draft", conversation="c1"))
    assert out[-1].type == "done"
    assert seen["thread"] == "chat-sdk-loop"


def test_no_retry_without_resume_pointer(tmp_path, svc, monkeypatch):
    """resume 없이 죽는 기동 실패는 재시도 없이 error 이벤트 (이중 실행 방지)."""
    from swing_trader.chat import agent as agent_mod

    class _AlwaysDies(_FakeClientResumeDies):
        instances: list = []

        async def __aenter__(self):
            raise RuntimeError("CLI 없음")

    adapter, _store = _mk_adapter(tmp_path, svc)
    monkeypatch.setattr(agent_mod, "ClaudeSDKClient", _AlwaysDies)
    out = asyncio.run(_drain_send(adapter, workspace="draft", conversation="c1"))
    assert out[-1].type == "error"
    assert len(_AlwaysDies.instances) == 1  # 단 1회 기동
