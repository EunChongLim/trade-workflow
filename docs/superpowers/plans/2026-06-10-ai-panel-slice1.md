# 앱 내 AI 패널 (슬라이스 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 캔버스 옆 AI 채팅 패널 — 에이전트(Claude Agent SDK, OAuth 키 0원)가 도구 6개로 워크플로우를 구성·수정(스냅샷 백업)하고 백테스트 결과를 해석한다.

**Architecture:** 백엔드에 `chat/` 모듈 신설 — `ChatToolService`(도구 6개, 순수 파이썬) + `WorkspaceSnapshotStore` + `RunHistory`(최근 백테스트 결과 보관) + `ChatSessionManager`(멀티턴·로그 영속) + `ClaudeAgentAdapter`(Agent SDK, fake 주입으로 테스트 격리 — `ClaudeIssueJudge`의 runner 주입 패턴). API는 기존 패턴 그대로: lifespan에서 `app.state.*` 배선 + `dependencies.py` Depends + WebSocket 스트림(`/ws/pipeline/run`과 동형 — 스펙의 "SSE"는 기존 코드베이스 패턴인 WS로 구현 결정). 프론트는 `ChatPanel.tsx` 도킹 패널 + 행동 카드.

**Tech Stack:** Python 3.12 / FastAPI / `claude-agent-sdk`(스파이크로 검증, 폴백=`claude -p --resume`+stdio MCP) / React + TS / pytest(`uv run pytest`) / vitest.

**스펙:** [2026-06-10-ai-panel-pivot-design.md](../specs/2026-06-10-ai-panel-pivot-design.md) §4

---

## 컨텍스트 (zero-context 엔지니어용)

이 저장소는 노드 기반 주식 매매 분석 로컬 앱이다. 백엔드 `backend/`(FastAPI, `uv run pytest`로 테스트), 프론트 `frontend/`(React+vite, `npm run build`로 tsc 게이트). 알아야 할 기존 구조:

- **워크스페이스** = 명명된 파이프라인 저장본. `WorkspaceStore`가 `.cache/workspaces/{ns}/{name}.json` 영속, put/delete 시 `WorkspaceBroker`가 WS(`/ws/workspaces`)로 push → 프론트가 실시간 구독 중. namespace는 `user`/`claude` 화이트리스트 ([workspaces.py](../../../backend/src/swing_trader/api/workspaces.py)).
- **PipelineSpec** = `{nodes: [{id, type, params}], edges: [{source, target, target_port?}], reference_time?}` ([pipeline.py:56-69](../../../backend/src/swing_trader/nodes/pipeline.py)). `Pipeline(spec)` 생성자가 그래프·파라미터 검증(레지스트리 필요 — 테스트에서 `register_all_nodes()` 선행).
- **백테스트 결과** = `PipelineResult.node_results[trade노드id]` 행들(거래내역). **각 행에 `metrics` dict·`diagnostics` dict 컬럼이 복제**되어 있음 (sim_adapter.py 1083·1089행). 현재 서버는 실행 결과를 저장하지 않음 → 이 플랜이 `RunHistory`를 추가.
- **claude CLI 어댑터 선례** = [judge.py](../../../backend/src/swing_trader/llm/judge.py) (`ClaudeIssueJudge`): OAuth 재사용(키 0원), `runner` 주입으로 테스트 격리, cwd=빈 임시 디렉토리로 CLAUDE.md 오염 회피 (ADR 0009).
- **자동매매 활성 스펙** = `AutotradeStore(settings)`가 spec **JSON 사본**을 SettingsStore에 저장 — 워크스페이스와 링크 없음. 따라서 "AI의 활성 스펙 수정 차단" 가드 = **chat 도구 표면에 autotrade·settings 접근이 없음(구조적 차단)** + 회귀 테스트로 고정 + ADR 문서화.
- **이슈 트래커** = `.scratch/<slug>/issues/<NN>-<slug>.md`, 상단 `Status:` 라인 ([issue-tracker.md](../../agents/issue-tracker.md)).
- **lifespan 배선 패턴** = [main.py](../../../backend/src/swing_trader/main.py)에서 `app.state.*` 세팅 → [dependencies.py](../../../backend/src/swing_trader/dependencies.py)의 Depends 함수 → 테스트는 `app.dependency_overrides`.

## File Structure

```
backend/src/swing_trader/
  run_history.py                 # 신규 — 최근 파이프라인 실행 결과 ring buffer (settings.py처럼 루트 소모듈)
  chat/
    __init__.py                  # 신규 — re-export
    events.py                    # 신규 — ChatEvent 모델 (WS·어댑터 공용 이벤트 어휘)
    snapshots.py                 # 신규 — WorkspaceSnapshotStore (쓰기 전 백업 + 복원)
    tools.py                     # 신규 — ChatToolService (도구 6개, FastAPI 무관 순수 서비스)
    system_prompt.py             # 신규 — 시스템 프롬프트 빌더
    session.py                   # 신규 — ChatSessionManager (직렬화·로그 영속·어댑터 중계)
    agent.py                     # 신규 — AgentAdapter 프로토콜 + ClaudeAgentAdapter (Agent SDK)
  api/chat.py                    # 신규 — GET /chat/history, POST /chat/reset·/chat/restore-snapshot, WS /ws/chat
  api/pipeline.py                # 수정 — 실행 완료 시 RunHistory 기록 (POST + WS 두 곳)
  main.py                        # 수정 — lifespan 배선 + chat 라우터
  dependencies.py                # 수정 — get_run_history/get_snapshots/get_chat_manager
backend/tests/
  chat/{__init__,conftest,test_snapshots,test_tools,test_session}.py   # 신규
  test_run_history.py            # 신규
  api/test_chat_api.py           # 신규
backend/pyproject.toml           # 수정 — claude-agent-sdk 의존성
frontend/src/
  chat.ts                        # 신규 — 타입 + REST/WS 클라이언트
  ChatPanel.tsx + ChatPanel.module.css   # 신규 — 도킹 패널
  App.tsx                        # 수정 — 패널 통합 + AI 수정 배지 + 되돌리기
docs/adr/0010-in-app-ai-panel.md # 신규
CONTEXT.md                       # 수정 — 용어 (AI 패널·행동 카드·워크스페이스 스냅샷)
.scratch/ai-panel/spike_agent_sdk.py   # 신규 — T1 스파이크 (커밋하되 운영 코드 아님)
```

설계 원칙: `tools.py`는 FastAPI를 모른다(서비스 주입만) · `agent.py`만 Agent SDK를 안다(교체 가능 경계) · 이벤트 어휘(`events.py`)가 어댑터→세션→WS→프론트를 관통하는 단일 계약.

---

### Task 1: 스파이크 — Claude Agent SDK 검증 (결정 태스크)

스펙 §4.2의 "구현 첫날 스파이크". **이 태스크 결과가 Task 11의 경로를 확정한다** — 통과 시 Agent SDK, 실패 시 Task 16(폴백) 활성화. 검증 항목: ① `uv add claude-agent-sdk` 설치 ② OAuth(Claude Code 로그인) 인증으로 동작(API 키 불요) ③ 멀티턴(resume) ④ in-process MCP 커스텀 도구 호출 ⑤ Windows 동작 ⑥ `cwd` 격리 + 글로벌 CLAUDE.md 미오염.

**Files:**
- Create: `.scratch/ai-panel/spike_agent_sdk.py`
- Modify: `backend/pyproject.toml` (dependencies에 `"claude-agent-sdk>=0.1"` 추가)

- [ ] **Step 1: 의존성 추가 + 스파이크 스크립트 작성**

Run: `cd backend && uv add claude-agent-sdk`

```python
# .scratch/ai-panel/spike_agent_sdk.py — 수동 실행: cd backend && uv run python ../.scratch/ai-panel/spike_agent_sdk.py
"""Agent SDK 스파이크 — 멀티턴 + 커스텀 도구 + OAuth + Windows 검증 (스펙 §4.2)."""
import anyio, json, tempfile

from claude_agent_sdk import (
    ClaudeAgentOptions, ClaudeSDKClient, create_sdk_mcp_server, tool,
    AssistantMessage, TextBlock, ToolUseBlock, ResultMessage,
)

@tool("get_magic_number", "테스트용 매직 넘버를 반환한다", {})
async def get_magic_number(args: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps({"magic": 42})}]}

async def main() -> None:
    server = create_sdk_mcp_server(name="spike", version="1.0.0", tools=[get_magic_number])
    with tempfile.TemporaryDirectory() as cwd:  # judge.py 패턴 — CLAUDE.md 자동발견 회피
        options = ClaudeAgentOptions(
            model="sonnet",
            system_prompt="간결히 한국어로 답하라.",
            mcp_servers={"spike": server},
            allowed_tools=["mcp__spike__get_magic_number"],
            permission_mode="bypassPermissions",  # 1인 로컬 — 도구는 우리가 정의한 6개뿐
            cwd=cwd,
            setting_sources=[],  # 글로벌/프로젝트 설정 미로딩 (지원 여부 자체가 검증 항목 ⑥)
            max_turns=5,
        )
        async with ClaudeSDKClient(options=options) as client:
            await client.query("get_magic_number 도구를 호출해서 값을 알려줘")
            session_id = None
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock): print("[text]", b.text)
                        if isinstance(b, ToolUseBlock): print("[tool_use]", b.name)
                if isinstance(msg, ResultMessage):
                    session_id = msg.session_id
                    print("[result] session:", session_id)
            # 멀티턴 — 같은 클라이언트로 두 번째 질의 (맥락 유지 확인)
            await client.query("방금 받은 값에 1을 더하면?")
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock): print("[turn2]", b.text)
    print("OK: 43이 보이면 멀티턴+도구+OAuth 전부 통과")

anyio.run(main)
```

- [ ] **Step 2: 실행·검증**

Run: `cd backend && uv run python ../.scratch/ai-panel/spike_agent_sdk.py`
Expected: `[tool_use] mcp__spike__get_magic_number` 출력 + 첫 턴 텍스트에 42 + `[turn2]` 텍스트에 43. import 에러·인증 에러 시 → SDK 문서 확인 후 1회 수정 재시도, 그래도 실패면 **Task 16으로 전환하고 Task 11은 스킵** (이 결정을 `.scratch/ai-panel/spike-result.md`에 한 줄 기록).

주의: 실제 SDK의 클래스·파라미터명이 위와 다르면(예: `setting_sources` 부재) 스크립트를 SDK 실제 표면에 맞게 수정하고, **확정된 표면을 spike-result.md에 기록** — Task 11이 그 표면을 따른다.

- [ ] **Step 3: 결과 기록 + 커밋**

`.scratch/ai-panel/spike-result.md`에 검증 6항목 각 OK/FAIL + 확정 API 표면(클래스·옵션명) 기록.

```bash
git add backend/pyproject.toml backend/uv.lock .scratch/ai-panel/
git commit -m "chore(chat): Agent SDK 스파이크 — OAuth·멀티턴·커스텀도구 검증"
```

---

### Task 2: RunHistory — 최근 파이프라인 실행 결과 보관

`read_backtest_result` 도구의 데이터원. 서버가 실행 결과를 안 갖고 있으므로 in-memory ring buffer를 추가한다.

**Files:**
- Create: `backend/src/swing_trader/run_history.py`
- Test: `backend/tests/test_run_history.py`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# backend/tests/test_run_history.py
"""RunHistory — 최근 실행 결과 ring buffer (AI 패널 read_backtest_result의 데이터원)."""
from datetime import date

from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec
from swing_trader.run_history import RunHistory, RunRecord


def _spec_with_trade() -> PipelineSpec:
    return PipelineSpec.model_validate({
        "nodes": [
            {"id": "src", "type": "manual_tickers", "params": {"tickers": ["005930"]}},
            {"id": "bt", "type": "trade", "params": {"mode": "백테스트"}},
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2024-03-31",
    })


def _result() -> PipelineResult:
    trade_row = {"ticker": "005930", "return_pct": 0.05,
                 "metrics": {"total_return": 0.11, "win_rate": 0.51},
                 "diagnostics": {"exit_reason_counts": {"take": 7, "stop": 6}}}
    return PipelineResult(node_results={"src": [{"ticker": "005930"}], "bt": [trade_row]},
                          terminal_node_ids=["bt"])


def test_record_and_latest_extracts_trade_summary():
    h = RunHistory(maxlen=5)
    h.record(_spec_with_trade(), _result())
    rec = h.latest(0)
    assert isinstance(rec, RunRecord)
    assert rec.trade_summaries[0]["node_id"] == "bt"
    assert rec.trade_summaries[0]["metrics"]["total_return"] == 0.11
    assert rec.trade_summaries[0]["diagnostics"]["exit_reason_counts"]["stop"] == 6
    assert rec.trade_summaries[0]["trade_count"] == 1
    # 거래 행에서 무거운 metrics/diagnostics 컬럼은 제거돼 있다
    assert "metrics" not in rec.trade_summaries[0]["trades"][0]
    assert rec.reference_time == date(2024, 3, 31)
    assert rec.node_row_counts == {"src": 1, "bt": 1}


def test_latest_empty_and_out_of_range_returns_none():
    h = RunHistory(maxlen=5)
    assert h.latest(0) is None
    h.record(_spec_with_trade(), _result())
    assert h.latest(3) is None


def test_maxlen_evicts_oldest():
    h = RunHistory(maxlen=2)
    for _ in range(3):
        h.record(_spec_with_trade(), _result())
    assert h.latest(0) is not None and h.latest(1) is not None and h.latest(2) is None


def test_trades_truncated_to_50_rows():
    h = RunHistory(maxlen=2)
    res = _result()
    res.node_results["bt"] = res.node_results["bt"] * 120
    h.record(_spec_with_trade(), res)
    s = h.latest(0).trade_summaries[0]
    assert s["trade_count"] == 120 and len(s["trades"]) == 50
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/test_run_history.py -v`
Expected: FAIL — `ModuleNotFoundError: swing_trader.run_history`

- [ ] **Step 3: 구현**

```python
# backend/src/swing_trader/run_history.py
"""RunHistory — 최근 파이프라인 실행 결과 ring buffer.

AI 패널의 ``read_backtest_result`` 도구가 pull 모델로 읽는 데이터원 (스펙 §4.3).
in-memory(프로세스 생존 동안)·스레드 안전. 거래 행이 수백 개일 수 있어
LLM 컨텍스트 보호를 위해 행은 50개로 절단하고 행별 복제 컬럼(metrics/diagnostics)은
대표 1개만 보관한다.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from .nodes.pipeline import PipelineResult, PipelineSpec

_TRADE_ROW_CAP = 50


@dataclass
class RunRecord:
    at: datetime
    reference_time: date | None
    node_row_counts: dict[str, int]
    trade_summaries: list[dict[str, Any]] = field(default_factory=list)


class RunHistory:
    def __init__(self, maxlen: int = 5) -> None:
        self._records: deque[RunRecord] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def record(self, spec: PipelineSpec, result: PipelineResult) -> None:
        trade_ids = [n.id for n in spec.nodes if n.type == "trade"]
        summaries = []
        for node_id in trade_ids:
            rows = result.node_results.get(node_id, [])
            light = [
                {k: v for k, v in r.items() if k not in ("metrics", "diagnostics", "ohlcv")}
                for r in rows[:_TRADE_ROW_CAP]
            ]
            summaries.append({
                "node_id": node_id,
                "trade_count": len(rows),
                "metrics": (rows[0].get("metrics") if rows else None) or {},
                "diagnostics": (rows[0].get("diagnostics") if rows else None) or {},
                "trades": light,
            })
        rec = RunRecord(
            at=datetime.now(timezone.utc),
            reference_time=spec.reference_time,
            node_row_counts={nid: len(rows) for nid, rows in result.node_results.items()},
            trade_summaries=summaries,
        )
        with self._lock:
            self._records.append(rec)

    def latest(self, index: int = 0) -> RunRecord | None:
        """index=0이 가장 최근. 범위 밖이면 None."""
        with self._lock:
            if index < 0 or index >= len(self._records):
                return None
            return self._records[len(self._records) - 1 - index]
```

- [ ] **Step 4: 통과 확인**

Run: `cd backend && uv run pytest tests/test_run_history.py -v`
Expected: 4 passed. (`manual_tickers` 노드 타입명이 실제 레지스트리와 다르면 `tests/api/test_pipeline.py`가 쓰는 source 노드 타입을 그대로 빌려라 — spec 검증은 `PipelineSpec` 스키마 수준이라 타입 문자열은 자유지만, 후속 태스크와 일관성을 위해 실존 타입 사용.)

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/run_history.py backend/tests/test_run_history.py
git commit -m "feat(chat): RunHistory — 최근 백테스트 결과 보관 (read_backtest_result 데이터원)"
```

---

### Task 3: pipeline API에 RunHistory 기록 배선

**Files:**
- Modify: `backend/src/swing_trader/api/pipeline.py` (POST `run_pipeline` 끝 + WS done 직전)
- Modify: `backend/src/swing_trader/main.py` (lifespan에 `app.state.run_history = RunHistory()`)
- Modify: `backend/src/swing_trader/dependencies.py` (`get_run_history` 추가)
- Test: `backend/tests/api/test_pipeline.py` (기존 파일에 테스트 추가)

- [ ] **Step 1: 실패하는 테스트 추가**

기존 `tests/api/test_pipeline.py`의 픽스처(TestClient 구성)를 열어 그대로 따른다. 추가 테스트:

```python
def test_run_records_into_run_history(client):  # 기존 client 픽스처 이름에 맞출 것
    spec = {...}  # 이 파일의 기존 성공 케이스 spec을 복사
    res = client.post("/pipeline/run", json=spec)
    assert res.status_code == 200
    history = client.app.state.run_history
    assert history.latest(0) is not None
```

주의: 기존 테스트가 lifespan을 안 태우면(`TestClient(app)` 단순 생성 시 lifespan은 with 블록에서만 실행) `app.state.run_history`가 없을 수 있다 — 그 경우 conftest에서 `app.state.run_history = RunHistory()`를 세팅하는 기존 state 주입 패턴을 따른다.

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/api/test_pipeline.py -v -k run_history`
Expected: FAIL (`AttributeError: run_history` 또는 `latest(0) is None`)

- [ ] **Step 3: 구현**

`api/pipeline.py`:

```python
# import에 추가
from ..dependencies import get_run_history

# run_pipeline 시그니처에 추가:
#   run_history=Depends(get_run_history),
# 본문 끝을:
    result = Pipeline(spec).run(context)
    if run_history is not None:
        run_history.record(spec, result)
    return result

# WS 핸들러(run_pipeline_ws)에서 결과 done 송신 직전(run_in_thread의 결과 처리부)에 동일하게:
    run_history = getattr(websocket.app.state, "run_history", None)
    if run_history is not None:
        run_history.record(spec, result)
```

`dependencies.py`:

```python
def get_run_history(request: Request):
    """lifespan이 세팅한 RunHistory. AI 패널 read_backtest_result의 데이터원."""
    return getattr(request.app.state, "run_history", None)
```

`main.py` lifespan (workspaces 배선 다음 줄):

```python
    from .run_history import RunHistory

    app.state.run_history = RunHistory()
```

- [ ] **Step 4: 통과 + 전체 회귀 확인**

Run: `cd backend && uv run pytest tests/api/test_pipeline.py -v`
Expected: 기존 + 신규 전부 PASS.

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/api/pipeline.py backend/src/swing_trader/main.py backend/src/swing_trader/dependencies.py backend/tests/api/test_pipeline.py
git commit -m "feat(chat): 파이프라인 실행 결과를 RunHistory에 기록 (POST·WS 양 경로)"
```

---

### Task 4: WorkspaceSnapshotStore — 쓰기 전 백업·복원

**Files:**
- Create: `backend/src/swing_trader/chat/__init__.py`, `backend/src/swing_trader/chat/snapshots.py`
- Test: `backend/tests/chat/__init__.py`, `backend/tests/chat/test_snapshots.py`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# backend/tests/chat/test_snapshots.py
"""WorkspaceSnapshotStore — AI 쓰기 전 자동 백업 + 되돌리기 (스펙 §4.4)."""
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.workspaces import WorkspaceStore
from swing_trader.nodes.pipeline import PipelineSpec

SPEC_A = {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []}
SPEC_B = {"nodes": [{"id": "b", "type": "t", "params": {}}], "edges": []}


def _put(store: WorkspaceStore, spec_dict):
    return store.put("user", "w1", spec=PipelineSpec.model_validate(spec_dict))


def test_save_and_restore_roundtrip(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=20)
    _put(ws, SPEC_A)
    snaps.save(ws.get("user", "w1"))          # AI 쓰기 직전 백업
    _put(ws, SPEC_B)                           # AI가 덮어씀
    assert ws.get("user", "w1").spec.nodes[0].id == "b"
    assert snaps.restore("user", "w1", ws) is True   # 되돌리기
    assert ws.get("user", "w1").spec.nodes[0].id == "a"


def test_restore_pops_latest_so_repeat_undoes_further(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=20)
    _put(ws, SPEC_A)
    snaps.save(ws.get("user", "w1"))
    _put(ws, SPEC_B)
    snaps.save(ws.get("user", "w1"))
    _put(ws, {"nodes": [{"id": "c", "type": "t", "params": {}}], "edges": []})
    snaps.restore("user", "w1", ws)
    assert ws.get("user", "w1").spec.nodes[0].id == "b"
    snaps.restore("user", "w1", ws)            # 한 번 더 = 한 단계 더 과거로
    assert ws.get("user", "w1").spec.nodes[0].id == "a"
    assert snaps.restore("user", "w1", ws) is False  # 더 없음


def test_keep_limit_prunes_oldest(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=3)
    for i in range(5):
        _put(ws, {"nodes": [{"id": f"n{i}", "type": "t", "params": {}}], "edges": []})
        snaps.save(ws.get("user", "w1"))
    assert snaps.count("user", "w1") == 3


def test_restore_missing_returns_false(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots")
    assert snaps.restore("user", "nope", ws) is False
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/chat/test_snapshots.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 구현**

`chat/__init__.py`는 우선 빈 docstring만(`"""앱 내 AI 패널 (ADR 0010)."""`). 구현:

```python
# backend/src/swing_trader/chat/snapshots.py
"""WorkspaceSnapshotStore — AI 쓰기 전 자동 백업·복원 (ADR 0010, 스펙 §4.4).

`.cache/workspace_snapshots/{ns}/{name}/{ts}-{seq}.json`에 Workspace 전문을 보관.
restore는 최신 스냅샷을 WorkspaceStore.put으로 되살리고 그 파일을 제거(pop)
— 반복 호출 = 단계별 undo. 파일명 ts는 Windows 호환을 위해 숫자만
(`%Y%m%dT%H%M%S%f`, 콜론 금지).
seq는 같은 프로세스 안에서 동일 ts 틱 충돌을 막는 단조 증가 정수 — 재시작
간에는 ts가 충분히 전진하므로 seq 리셋은 무해하다.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..workspaces import Workspace, WorkspaceStore


class WorkspaceSnapshotStore:
    def __init__(self, root: Path, *, keep: int = 20) -> None:
        self._root = Path(root)
        self._keep = keep
        self._lock = threading.Lock()
        self._seq = 0  # 동일 ts 틱 내 파일명 충돌 방지 (Windows 마이크로초 해상도 보완)

    def _dir(self, namespace: str, name: str) -> Path:
        return self._root / namespace / name

    def save(self, workspace: Workspace) -> Path:
        """스냅샷을 저장하고 경로를 반환한다.

        호출자 계약: 신규 생성은 백업 대상 아님 — 기존 Workspace가 있을 때만 호출.
        """
        with self._lock:
            d = self._dir(workspace.namespace, workspace.name)
            d.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            self._seq += 1
            path = d / f"{ts}-{self._seq:06d}.json"
            path.write_text(workspace.model_dump_json(indent=2), encoding="utf-8")
            for old in sorted(d.glob("*.json"))[: -self._keep] if self._keep else []:
                old.unlink(missing_ok=True)
            return path

    def count(self, namespace: str, name: str) -> int:
        d = self._dir(namespace, name)
        return len(list(d.glob("*.json"))) if d.exists() else 0

    def restore(self, namespace: str, name: str, store: WorkspaceStore) -> bool:
        """최신 스냅샷을 복원(put — broker 이벤트로 캔버스도 갱신)하고 pop. 없으면 False.

        손상된 최신 파일은 unlink하고 다음(그 이전) 파일로 넘어간다.
        유효한 것을 찾으면 복원, 전부 손상이면 False (store.py _read 관용 패턴).
        """
        with self._lock:
            d = self._dir(namespace, name)
            files = sorted(d.glob("*.json")) if d.exists() else []
            if not files:
                return False
            ws: Workspace | None = None
            chosen: Path | None = None
            for candidate in reversed(files):
                try:
                    ws = Workspace.model_validate(
                        json.loads(candidate.read_text(encoding="utf-8"))
                    )
                    chosen = candidate
                    break
                except Exception:  # noqa: BLE001 — 손상 파일은 건너뛰기
                    candidate.unlink(missing_ok=True)
            if ws is None or chosen is None:
                return False
        store.put(namespace, name, spec=ws.spec, label=ws.label, description=ws.description)
        with self._lock:
            chosen.unlink(missing_ok=True)
        return True
```

- [ ] **Step 4: 통과 확인**

Run: `cd backend && uv run pytest tests/chat/test_snapshots.py -v`
Expected: 4 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/chat/ backend/tests/chat/
git commit -m "feat(chat): WorkspaceSnapshotStore — AI 쓰기 전 백업·단계별 되돌리기"
```

---

### Task 5: ChatToolService — 읽기 도구 3종 (카탈로그·목록·읽기)

**Files:**
- Create: `backend/src/swing_trader/chat/tools.py`
- Test: `backend/tests/chat/test_tools.py`, `backend/tests/chat/conftest.py`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# backend/tests/chat/conftest.py
"""chat 도구 테스트 공용 픽스처 — 노드 레지스트리 + 실제 스토어 조립."""
import pytest

from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.nodes.library import register_all_nodes
from swing_trader.nodes.registry import clear_registry
from swing_trader.run_history import RunHistory
from swing_trader.workspaces import WorkspaceStore


@pytest.fixture(autouse=True)
def _registry():
    clear_registry()
    register_all_nodes()
    yield
    clear_registry()


@pytest.fixture
def svc(tmp_path):
    actions: list[dict] = []
    service = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        on_action=actions.append,
    )
    service._test_actions = actions  # 테스트 관찰용
    return service
```

```python
# backend/tests/chat/test_tools.py
"""ChatToolService — AI 패널 도구 6개 (스펙 §4.3·§4.4)."""
import pytest

from swing_trader.nodes.pipeline import PipelineSpec


def _valid_spec_dict(svc) -> dict:
    """레지스트리에서 실존 source 노드 타입을 골라 최소 유효 spec을 만든다."""
    catalog = svc.read_node_catalog()
    source = next(n for n in catalog if n.get("category") in ("source", "Source"))
    return {"nodes": [{"id": "s1", "type": source["type"], "params": {}}], "edges": []}


def test_read_node_catalog_lists_registered_nodes(svc):
    catalog = svc.read_node_catalog()
    assert len(catalog) > 10  # 라이브러리가 등록돼 있다
    assert {"type", "category"} <= set(catalog[0].keys())


def test_list_and_read_workspace(svc):
    svc.workspaces.put("user", "w1", spec=PipelineSpec.model_validate(_valid_spec_dict(svc)))
    listed = svc.list_workspaces()
    assert any(m["namespace"] == "user" and m["name"] == "w1" for m in listed)
    ws = svc.read_workspace("user", "w1")
    assert ws["spec"]["nodes"][0]["id"] == "s1"


def test_read_workspace_missing_raises(svc):
    with pytest.raises(ValueError, match="찾을 수 없"):
        svc.read_workspace("user", "nope")


def test_read_workspace_invalid_namespace_raises(svc):
    with pytest.raises(ValueError, match="namespace"):
        svc.read_workspace("etc", "w1")
```

주의: 노드 메타 dict의 키 이름(`type`/`category`)이 `list_nodes()` 실제 반환과 다르면 `backend/src/swing_trader/nodes/registry.py`의 `list_nodes`를 열어 실제 키에 맞춘다 (도구는 그대로 passthrough).

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/chat/test_tools.py -v`
Expected: FAIL — ImportError

- [ ] **Step 3: 구현 (읽기 3종 + 골격)**

```python
# backend/src/swing_trader/chat/tools.py
"""ChatToolService — 앱 내 AI 패널의 도구 6개 (ADR 0010, 스펙 §4.3).

FastAPI를 모르는 순수 서비스 — 어댑터(agent.py)가 이 메서드들을 MCP 도구로
노출한다. 모든 반환은 JSON 직렬화 가능한 dict/list, 모든 거부는 ValueError
(어댑터가 is_error 도구 결과로 변환해 모델이 자연어로 사과/우회하게 한다).

권한 경계(스펙 §4.4): 이 표면에는 autotrade·settings 접근이 **없다** —
자동매매 활성 스펙은 spec JSON 사본(AutotradeStore)이라 워크스페이스 쓰기로는
변경 자체가 불가능하고, 이 서비스가 그 외 변경 경로를 제공하지 않는 것이 가드다
(test_tool_surface_is_exactly_six가 고정).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..nodes import Pipeline, PipelineSpec
from ..nodes.errors import PipelineValidationError
from ..nodes.registry import list_nodes
from ..run_history import RunHistory
from ..workspaces import WorkspaceStore
from .snapshots import WorkspaceSnapshotStore

ALLOWED_NAMESPACES = frozenset({"user", "claude"})  # api/workspaces.py와 동일 규약
NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")

TOOL_NAMES = (
    "read_node_catalog", "list_workspaces", "read_workspace",
    "write_workspace", "read_backtest_result", "create_dev_issue",
)


class ChatToolService:
    def __init__(
        self,
        *,
        workspaces: WorkspaceStore,
        snapshots: WorkspaceSnapshotStore,
        run_history: RunHistory,
        scratch_root: Path,
        on_action: Callable[[dict], None] | None = None,
    ) -> None:
        self.workspaces = workspaces
        self._snapshots = snapshots
        self._run_history = run_history
        self._scratch_root = Path(scratch_root)
        self._on_action = on_action or (lambda _a: None)

    # -- 검증 헬퍼 ---------------------------------------------------------
    @staticmethod
    def _validate_ref(namespace: str, name: str) -> None:
        if namespace not in ALLOWED_NAMESPACES:
            raise ValueError(f"허용되지 않은 namespace {namespace!r} — user/claude만 가능")
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"이름 {name!r}은 [a-zA-Z0-9_-]+ 형식이어야 한다")

    # -- 읽기 도구 ---------------------------------------------------------
    def read_node_catalog(self) -> list[dict]:
        """노드 라이브러리 메타 (GET /nodes와 동일 원천)."""
        return list_nodes()

    def list_workspaces(self) -> list[dict]:
        out: list[dict] = []
        for ns in sorted(ALLOWED_NAMESPACES):
            out.extend(m.model_dump(mode="json") for m in self.workspaces.list(ns))
        return out

    def read_workspace(self, namespace: str, name: str) -> dict:
        self._validate_ref(namespace, name)
        ws = self.workspaces.get(namespace, name)
        if ws is None:
            raise ValueError(f"워크스페이스 {namespace}/{name}을 찾을 수 없다")
        return ws.model_dump(mode="json")
```

- [ ] **Step 4: 통과 확인**

Run: `cd backend && uv run pytest tests/chat/test_tools.py -v`
Expected: 4 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/chat/tools.py backend/tests/chat/
git commit -m "feat(chat): ChatToolService 읽기 도구 3종 (카탈로그·목록·워크스페이스 읽기)"
```

---

### Task 6: write_workspace — 검증 + 자동 스냅샷 + 행동 이벤트

**Files:**
- Modify: `backend/src/swing_trader/chat/tools.py`
- Test: `backend/tests/chat/test_tools.py` (추가)

- [ ] **Step 1: 실패하는 테스트 추가**

```python
def test_write_workspace_creates_and_emits_action(svc):
    out = svc.write_workspace("claude", "idea1", _valid_spec_dict(svc), label="제안")
    assert out["created"] is True and out["snapshot_saved"] is False
    assert svc.workspaces.get("claude", "idea1") is not None
    assert svc._test_actions[-1]["kind"] == "workspace_written"
    assert svc._test_actions[-1]["created"] is True


def test_write_workspace_overwrite_snapshots_first(svc):
    svc.write_workspace("user", "mine", _valid_spec_dict(svc))
    out = svc.write_workspace("user", "mine", _valid_spec_dict(svc), label="수정판")
    assert out["created"] is False and out["snapshot_saved"] is True
    # 스냅샷이 실제로 쌓였다 — 되돌리기 가능 상태
    assert svc._snapshots.count("user", "mine") == 1


def test_write_workspace_rejects_invalid_spec(svc):
    bad = {"nodes": [{"id": "x", "type": "no_such_node_type", "params": {}}], "edges": []}
    with pytest.raises(ValueError, match="검증 실패"):
        svc.write_workspace("user", "bad", bad)
    assert svc.workspaces.get("user", "bad") is None  # 저장 안 됨


def test_write_workspace_rejects_bad_namespace_or_name(svc):
    with pytest.raises(ValueError):
        svc.write_workspace("etc", "x", _valid_spec_dict(svc))
    with pytest.raises(ValueError):
        svc.write_workspace("user", "bad name!", _valid_spec_dict(svc))


def test_tool_surface_is_exactly_six(svc):
    """가드 회귀(스펙 §4.4) — 도구 표면 고정. autotrade/settings 접근류가 늘면 여기서 깨진다."""
    from swing_trader.chat.tools import TOOL_NAMES
    public = {m for m in dir(svc) if not m.startswith("_") and callable(getattr(svc, m))
              and m != "workspaces"}
    assert public == set(TOOL_NAMES)
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/chat/test_tools.py -v -k "write_workspace or surface"`
Expected: FAIL — AttributeError: write_workspace

- [ ] **Step 3: 구현 (tools.py에 추가)**

```python
    # -- 쓰기 도구 ---------------------------------------------------------
    def write_workspace(
        self,
        namespace: str,
        name: str,
        spec: dict,
        label: str | None = None,
        description: str | None = None,
    ) -> dict:
        """spec 검증(스키마+그래프+파라미터) → 기존 존재 시 스냅샷 → 저장 → 행동 이벤트.

        broker가 연결돼 있으면 put이 WS 이벤트를 발행해 캔버스가 실시간 인지한다.
        """
        self._validate_ref(namespace, name)
        try:
            parsed = PipelineSpec.model_validate(spec)
            Pipeline(parsed)  # 그래프·노드타입·파라미터 검증 (실행 아님)
        except (PipelineValidationError, Exception) as e:  # pydantic ValidationError 포함
            raise ValueError(f"spec 검증 실패: {e}") from e

        existing = self.workspaces.get(namespace, name)
        snapshot_saved = False
        if existing is not None:
            self._snapshots.save(existing)
            snapshot_saved = True
        self.workspaces.put(namespace, name, spec=parsed, label=label,
                            description=description)
        action = {
            "kind": "workspace_written",
            "namespace": namespace,
            "name": name,
            "created": existing is None,
            "snapshot_saved": snapshot_saved,
        }
        self._on_action(action)
        return action | {"ok": True}
```

주의: `except (PipelineValidationError, Exception)`은 ruff가 중복으로 지적하면 `except Exception as e:` 한 줄로 줄이고 주석으로 의도(pydantic+그래프 검증 실패 모두 ValueError로 변환)를 남긴다.

- [ ] **Step 4: 통과 + ruff 확인**

Run: `cd backend && uv run pytest tests/chat/test_tools.py -v && uv run ruff check src/swing_trader/chat/`
Expected: 전부 PASS, ruff clean

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/chat/tools.py backend/tests/chat/test_tools.py
git commit -m "feat(chat): write_workspace — 검증·자동 스냅샷·행동 이벤트 + 도구 표면 가드 테스트"
```

---

### Task 7: read_backtest_result + create_dev_issue

**Files:**
- Modify: `backend/src/swing_trader/chat/tools.py`
- Test: `backend/tests/chat/test_tools.py` (추가)

- [ ] **Step 1: 실패하는 테스트 추가**

```python
def test_read_backtest_result_returns_latest(svc):
    from swing_trader.nodes.pipeline import PipelineResult
    spec = PipelineSpec.model_validate({
        "nodes": [{"id": "bt", "type": "trade", "params": {"mode": "백테스트"}}],
        "edges": [],
    })
    row = {"ticker": "005930", "metrics": {"total_return": 0.11},
           "diagnostics": {"payoff": 1.2}}
    svc._run_history.record(spec, PipelineResult(node_results={"bt": [row]},
                                                 terminal_node_ids=["bt"]))
    out = svc.read_backtest_result()
    assert out["trade_summaries"][0]["metrics"]["total_return"] == 0.11


def test_read_backtest_result_empty_raises(svc):
    with pytest.raises(ValueError, match="실행 기록이 없"):
        svc.read_backtest_result()


def test_create_dev_issue_writes_markdown(svc):
    out = svc.create_dev_issue("RSI 점수 노드", "사용자 매매법에 RSI 기반 Score 노드 필요.\n파라미터: period.")
    p = svc._scratch_root / "ai-panel-backlog" / "issues"
    files = list(p.glob("01-*.md"))
    assert len(files) == 1 and out["path"].endswith(files[0].name)
    text = files[0].read_text(encoding="utf-8")
    assert "Status: needs-triage" in text and "RSI" in text
    assert svc._test_actions[-1]["kind"] == "issue_created"


def test_create_dev_issue_increments_number(svc):
    svc.create_dev_issue("A", "a")
    svc.create_dev_issue("B", "b")
    p = svc._scratch_root / "ai-panel-backlog" / "issues"
    assert len(list(p.glob("02-*.md"))) == 1
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/chat/test_tools.py -v -k "backtest_result or dev_issue"`
Expected: FAIL — AttributeError

- [ ] **Step 3: 구현 (tools.py에 추가)**

```python
    def read_backtest_result(self, run_index: int = 0) -> dict:
        """최근 백테스트 결과 — metrics + diagnostics + 거래내역(≤50행). run_index=0이 최신."""
        rec = self._run_history.latest(run_index)
        if rec is None:
            raise ValueError(
                "실행 기록이 없다 — 사용자에게 캔버스에서 백테스트를 실행해 달라고 안내하라"
            )
        return {
            "at": rec.at.isoformat(),
            "reference_time": rec.reference_time.isoformat() if rec.reference_time else None,
            "node_row_counts": rec.node_row_counts,
            "trade_summaries": rec.trade_summaries,
        }

    def create_dev_issue(self, title: str, body: str) -> dict:
        """새 노드/기능 요구를 이슈 트래커에 기안 (docs/agents/issue-tracker.md 규약)."""
        if not title.strip():
            raise ValueError("title이 비어 있다")
        issues = self._scratch_root / "ai-panel-backlog" / "issues"
        issues.mkdir(parents=True, exist_ok=True)
        nn = len(list(issues.glob("[0-9][0-9]-*.md"))) + 1
        slug = re.sub(r"[^a-z0-9가-힣]+", "-", title.lower()).strip("-")[:40] or "issue"
        path = issues / f"{nn:02d}-{slug}.md"
        path.write_text(
            f"# {title}\n\nStatus: needs-triage\nSource: 앱 내 AI 패널 (ADR 0010)\n\n{body}\n",
            encoding="utf-8",
        )
        action = {"kind": "issue_created", "path": str(path), "title": title}
        self._on_action(action)
        return action | {"ok": True}
```

- [ ] **Step 4: 통과 + 도구 표면 테스트 재확인**

Run: `cd backend && uv run pytest tests/chat/ -v`
Expected: 전부 PASS (`test_tool_surface_is_exactly_six` 포함 — 6개 완성)

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/chat/tools.py backend/tests/chat/test_tools.py
git commit -m "feat(chat): read_backtest_result·create_dev_issue — 도구 6개 완성"
```

---

### Task 8: ChatEvent + ChatSessionManager (fake 어댑터로 TDD)

**Files:**
- Create: `backend/src/swing_trader/chat/events.py`, `backend/src/swing_trader/chat/session.py`
- Test: `backend/tests/chat/test_session.py`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# backend/tests/chat/test_session.py
"""ChatSessionManager — 직렬화·로그 영속·어댑터 중계 (fake 어댑터 격리, ADR 0009 패턴)."""
import asyncio
import json

import pytest

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager


class FakeAdapter:
    def __init__(self, scripts: list[list[ChatEvent]]):
        self._scripts = scripts
        self.received: list[str] = []
        self.reset_count = 0

    async def send(self, text: str):
        self.received.append(text)
        for ev in self._scripts.pop(0):
            yield ev

    async def reset(self) -> None:
        self.reset_count += 1


def _events(*texts: str) -> list[ChatEvent]:
    evs = [ChatEvent(type="assistant_text", text=t) for t in texts]
    evs.append(ChatEvent(type="done"))
    return evs


async def _drain(agen):
    return [e async for e in agen]


def test_send_relays_events_and_persists_log(tmp_path):
    adapter = FakeAdapter([_events("안녕하세요")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("골든크로스 매매법 만들어줘")))
    assert [e.type for e in out] == ["assistant_text", "done"]
    hist = mgr.history()
    assert hist[0]["role"] == "user" and "골든크로스" in hist[0]["text"]
    assert hist[1]["role"] == "assistant" and hist[1]["text"] == "안녕하세요"
    # 영속 확인 — 새 매니저가 같은 로그를 읽는다
    mgr2 = ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    assert len(mgr2.history()) == 2


def test_context_is_prefixed_to_user_text(tmp_path):
    adapter = FakeAdapter([_events("ok")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("결과 어때?", context={"workspace": "user/mine"})))
    assert adapter.received[0].startswith("[현재 캔버스: user/mine]")
    assert mgr.history()[0]["text"] == "결과 어때?"  # 로그엔 원문만


def test_action_events_are_logged_with_assistant_turn(tmp_path):
    evs = [ChatEvent(type="assistant_text", text="만들었어요"),
           ChatEvent(type="action", action={"kind": "workspace_written", "namespace": "claude",
                                            "name": "idea1", "created": True,
                                            "snapshot_saved": False}),
           ChatEvent(type="done")]
    mgr = ChatSessionManager(FakeAdapter([evs]), log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("만들어줘")))
    assert mgr.history()[1]["actions"][0]["name"] == "idea1"


def test_adapter_exception_yields_error_event(tmp_path):
    class Boom:
        async def send(self, text):
            raise RuntimeError("claude 죽음")
            yield  # pragma: no cover
        async def reset(self): ...
    mgr = ChatSessionManager(Boom(), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert out[-1].type == "error" and "claude 죽음" in out[-1].message


def test_reset_archives_log_and_resets_adapter(tmp_path):
    adapter = FakeAdapter([_events("a")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x")))
    asyncio.run(mgr.reset())
    assert adapter.reset_count == 1 and mgr.history() == []
    assert len(list((tmp_path / "archive").glob("*.jsonl"))) == 1
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/chat/test_session.py -v`
Expected: FAIL — ImportError

- [ ] **Step 3: 구현**

```python
# backend/src/swing_trader/chat/events.py
"""ChatEvent — 어댑터→세션→WS→프론트를 관통하는 단일 이벤트 어휘 (ADR 0010)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class ChatEvent(BaseModel):
    type: Literal["assistant_text", "action", "done", "error"]
    text: str | None = None          # assistant_text
    action: dict[str, Any] | None = None  # action — workspace_written | issue_created
    message: str | None = None       # error
```

```python
# backend/src/swing_trader/chat/session.py
"""ChatSessionManager — 동시 1세션 직렬화 + 메시지 로그 영속 + 어댑터 중계.

로그는 `.cache/chat/messages.jsonl`(append). 어댑터(AgentAdapter)는 주입 —
실 구현은 agent.py의 ClaudeAgentAdapter, 테스트는 fake (ADR 0009 격리 패턴).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .events import ChatEvent


class AgentAdapter(Protocol):
    def send(self, text: str) -> AsyncIterator[ChatEvent]: ...
    async def reset(self) -> None: ...


class ChatSessionManager:
    def __init__(self, adapter: AgentAdapter, *, log_dir: Path) -> None:
        self._adapter = adapter
        self._log_dir = Path(log_dir)
        self._log_path = self._log_dir / "messages.jsonl"
        self._lock = asyncio.Lock()

    async def send(
        self, text: str, context: dict[str, Any] | None = None
    ) -> AsyncIterator[ChatEvent]:
        async with self._lock:  # 1인 도구 — 동시 턴 직렬화
            self._append({"role": "user", "text": text})
            prompt = text
            if context and context.get("workspace"):
                prompt = f"[현재 캔버스: {context['workspace']}]\n{text}"
            collected_text: list[str] = []
            actions: list[dict] = []
            try:
                async for ev in self._adapter.send(prompt):
                    if ev.type == "assistant_text" and ev.text:
                        collected_text.append(ev.text)
                    if ev.type == "action" and ev.action:
                        actions.append(ev.action)
                    yield ev
            except Exception as e:  # noqa: BLE001 — 어댑터 장애를 채팅 에러로 변환
                yield ChatEvent(type="error", message=str(e))
            finally:
                if collected_text or actions:
                    self._append({"role": "assistant",
                                  "text": "\n".join(collected_text), "actions": actions})

    def history(self, limit: int = 200) -> list[dict]:
        if not self._log_path.exists():
            return []
        lines = self._log_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[-limit:]]

    async def reset(self) -> None:
        await self._adapter.reset()
        if self._log_path.exists():
            archive = self._log_dir / "archive"
            archive.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            self._log_path.rename(archive / f"messages-{ts}.jsonl")

    def _append(self, entry: dict) -> None:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now(timezone.utc).isoformat(), **entry}
        with self._log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
```

- [ ] **Step 4: 통과 확인**

Run: `cd backend && uv run pytest tests/chat/test_session.py -v`
Expected: 5 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/chat/events.py backend/src/swing_trader/chat/session.py backend/tests/chat/test_session.py
git commit -m "feat(chat): ChatEvent + ChatSessionManager — 직렬화·로그 영속·fake 격리"
```

---

### Task 9: api/chat.py — REST 3종 + WS /ws/chat + 배선

**Files:**
- Create: `backend/src/swing_trader/api/chat.py`
- Modify: `backend/src/swing_trader/dependencies.py`, `backend/src/swing_trader/main.py`
- Test: `backend/tests/api/test_chat_api.py`

- [ ] **Step 1: 실패하는 테스트 작성**

기존 `tests/api/conftest.py`의 TestClient 구성 방식을 먼저 읽고 따른다 (state 주입 or dependency_overrides). 테스트:

```python
# backend/tests/api/test_chat_api.py
"""AI 패널 API — history/reset/restore-snapshot + WS 채팅 (fake 어댑터)."""
import pytest
from fastapi.testclient import TestClient

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.main import app
from swing_trader.nodes.pipeline import PipelineSpec
from swing_trader.workspaces import WorkspaceStore


class FakeAdapter:
    async def send(self, text):
        yield ChatEvent(type="assistant_text", text=f"echo:{text}")
        yield ChatEvent(type="action", action={"kind": "issue_created", "path": "x", "title": "t"})
        yield ChatEvent(type="done")

    async def reset(self): ...


@pytest.fixture
def client(tmp_path):
    app.state.chat_manager = ChatSessionManager(FakeAdapter(), log_dir=tmp_path / "chat")
    app.state.workspaces = WorkspaceStore(tmp_path / "ws")
    app.state.snapshots = WorkspaceSnapshotStore(tmp_path / "snap")
    with TestClient(app) as c:   # lifespan 실행 — 기존 conftest가 다른 방식이면 그쪽을 따른다
        # lifespan이 state를 덮었으면 다시 주입
        c.app.state.chat_manager = ChatSessionManager(FakeAdapter(), log_dir=tmp_path / "chat")
        c.app.state.workspaces = WorkspaceStore(tmp_path / "ws")
        c.app.state.snapshots = WorkspaceSnapshotStore(tmp_path / "snap")
        yield c


def test_ws_chat_roundtrip(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "안녕", "context": {"workspace": "user/mine"}})
        e1 = ws.receive_json()
        assert e1["type"] == "assistant_text" and e1["text"].startswith("echo:")
        e2 = ws.receive_json()
        assert e2["type"] == "action" and e2["action"]["kind"] == "issue_created"
        assert ws.receive_json()["type"] == "done"


def test_history_and_reset(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "hi"})
        while ws.receive_json()["type"] != "done":
            pass
    hist = client.get("/chat/history").json()
    assert len(hist) == 2
    client.post("/chat/reset")
    assert client.get("/chat/history").json() == []


def test_restore_snapshot_endpoint(client):
    store: WorkspaceStore = client.app.state.workspaces
    snaps: WorkspaceSnapshotStore = client.app.state.snapshots
    spec_a = PipelineSpec.model_validate(
        {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []})
    store.put("user", "w1", spec=spec_a)
    snaps.save(store.get("user", "w1"))
    store.put("user", "w1", spec=PipelineSpec.model_validate(
        {"nodes": [{"id": "b", "type": "t", "params": {}}], "edges": []}))
    res = client.post("/chat/restore-snapshot", json={"namespace": "user", "name": "w1"})
    assert res.status_code == 200
    assert store.get("user", "w1").spec.nodes[0].id == "a"
    res2 = client.post("/chat/restore-snapshot", json={"namespace": "user", "name": "w1"})
    assert res2.status_code == 404  # 더 이상 스냅샷 없음
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/api/test_chat_api.py -v`
Expected: FAIL — 404 (라우터 없음)

- [ ] **Step 3: 구현**

```python
# backend/src/swing_trader/api/chat.py
"""AI 패널 API — 채팅 WS + 히스토리/리셋/스냅샷 복원 (ADR 0010).

WS 프로토콜 (ws/pipeline/run과 동형):
  클라 → 서버: {"text": str, "context": {"workspace": "ns/name"}?}  (연결당 여러 턴)
  서버 → 클라: ChatEvent JSON 연속 — assistant_text* → action* → done | error
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter()


def get_chat_manager(request: Request):
    return request.app.state.chat_manager


def get_snapshots(request: Request):
    return request.app.state.snapshots


@router.get("/chat/history")
def chat_history(manager=Depends(get_chat_manager)) -> list[dict]:
    return manager.history()


@router.post("/chat/reset")
async def chat_reset(manager=Depends(get_chat_manager)) -> dict:
    await manager.reset()
    return {"ok": True}


class RestoreBody(BaseModel):
    namespace: str
    name: str


@router.post("/chat/restore-snapshot")
def restore_snapshot(body: RestoreBody, request: Request,
                     snapshots=Depends(get_snapshots)) -> dict:
    store = request.app.state.workspaces
    if not snapshots.restore(body.namespace, body.name, store):
        raise HTTPException(status_code=404, detail="복원할 스냅샷이 없습니다")
    return {"ok": True}


@router.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    manager = websocket.app.state.chat_manager
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive_json()
            text = (incoming.get("text") or "").strip()
            if not text:
                continue
            async for ev in manager.send(text, context=incoming.get("context")):
                await websocket.send_json(ev.model_dump(exclude_none=True))
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("chat ws failed")
        try:
            await websocket.close()
        except RuntimeError:
            pass
```

`dependencies.py`에 추가 (api/chat.py 내 함수와 별개로, 다른 모듈이 쓸 수 있게 — 또는 api/chat.py 것을 dependencies.py로 옮겨 한 곳에만 둔다. **dependencies.py 한 곳으로 통일**):

```python
def get_chat_manager(request: Request):
    """lifespan이 세팅한 ChatSessionManager (ADR 0010). AI 패널 채팅 단일 세션."""
    return request.app.state.chat_manager


def get_snapshots(request: Request):
    """lifespan이 세팅한 WorkspaceSnapshotStore — AI 쓰기 백업·되돌리기."""
    return request.app.state.snapshots
```

(api/chat.py에서는 `from ..dependencies import get_chat_manager, get_snapshots`로 import.)

`main.py` lifespan — issue_judge 배선 다음에 (시스템 프롬프트·어댑터는 Task 10에서; 여기서는 fake 없이 모듈만):

```python
    # 앱 내 AI 패널 (ADR 0010) — 도구 서비스·스냅샷·세션. 어댑터는 Task 10에서.
    from .chat.session import ChatSessionManager
    from .chat.snapshots import WorkspaceSnapshotStore

    app.state.snapshots = WorkspaceSnapshotStore(cache_dir / "workspace_snapshots")
```

`app.state.chat_manager`는 Task 10에서 실 어댑터와 함께 배선 — 이 태스크의 테스트는 fixture가 직접 주입하므로 무방. 라우터 등록은 지금:

```python
from .api.chat import router as chat_router
# ...
app.include_router(chat_router)
```

- [ ] **Step 4: 통과 + 전체 회귀**

Run: `cd backend && uv run pytest tests/ -x -q`
Expected: 전체 PASS (기존 730+ 신규)

- [ ] **Step 5: 커밋**

```bash
git add backend/src/swing_trader/api/chat.py backend/src/swing_trader/dependencies.py backend/src/swing_trader/main.py backend/tests/api/test_chat_api.py
git commit -m "feat(chat): /ws/chat + history·reset·restore-snapshot API"
```

---

### Task 10: ClaudeAgentAdapter (Agent SDK) + 시스템 프롬프트 + 실배선

**전제: Task 1 스파이크 통과.** 실패였다면 이 태스크를 건너뛰고 Task 16 수행. 아래 코드의 SDK 표면(클래스·옵션명)은 `.scratch/ai-panel/spike-result.md`에 기록된 확정 표면에 맞춰 조정한다.

**Files:**
- Create: `backend/src/swing_trader/chat/system_prompt.py`, `backend/src/swing_trader/chat/agent.py`
- Modify: `backend/src/swing_trader/main.py` (chat_manager 실배선), `backend/src/swing_trader/chat/__init__.py` (re-export)
- Test: `backend/tests/chat/test_system_prompt.py` (어댑터 자체는 라이브 스모크 — Task 15)

- [ ] **Step 1: 시스템 프롬프트 — 실패하는 테스트**

```python
# backend/tests/chat/test_system_prompt.py
from swing_trader.chat.system_prompt import build_system_prompt


def test_prompt_contains_core_rules():
    p = build_system_prompt()
    for required in ["발굴", "타점", "퇴출", "청산",      # 4역할 용어
                     "초보",                                # 사용자 배려
                     "백테스트", "실행", "사용자",           # 실행은 사용자 몫
                     "create_dev_issue", "write_workspace"]:  # 도구 수칙
        assert required in p


def test_prompt_is_static():
    assert build_system_prompt() == build_system_prompt()  # 캐시 친화 — 동적 값 금지
```

- [ ] **Step 2: 실패 확인 후 구현**

Run: `cd backend && uv run pytest tests/chat/test_system_prompt.py -v` → FAIL 확인.

```python
# backend/src/swing_trader/chat/system_prompt.py
"""AI 패널 시스템 프롬프트 — 정적(캐시 친화, 동적 값 금지). 현재 캔버스 등
동적 컨텍스트는 ChatSessionManager가 user 턴에 prefix로 주입한다."""

SYSTEM_PROMPT = """\
너는 swing-trader 앱 안의 AI 조수다. 이 앱은 한국 주식 매매 분석을 노드 워크플로우로
정의하는 1인용 도구이고, 사용자가 주인공이다.

## 사용자
- 주식 도메인 초보다. 금융 개념은 비유로 쉽게 설명하라. 기술 용어는 평소대로.
- 한국어로 답하라. 짧고 명확하게 — 긴 설명은 사용자가 물을 때만.

## 도메인 핵심
- 파이프라인 = 노드(Source→Filter→Score→Combine→Output) 연결 그래프. 행=종목.
- 매매법은 4역할 파이프라인으로 표현된다: 발굴(watchlist 등록)·타점(매수 시점)·
  퇴출(watchlist 제거)·청산(보유 매도). Trade 메타노드의 target_port로 배선한다.
- 워크스페이스 = 저장된 파이프라인. user/(사용자 소유)·claude/(너의 제안함) 두 공간.

## 도구 수칙
- 구성 전에 read_node_catalog로 실존 노드·파라미터를 확인하라. 없는 노드 타입을
  지어내지 마라. 매매법에 꼭 필요한데 없는 노드는 create_dev_issue로 개발 백로그에
  기안하고 사용자에게 알려라 — 네가 코드를 만들 수는 없다.
- 사용자 캔버스(user/*)를 write_workspace로 직접 수정해도 된다 — 쓰기 전 스냅샷이
  자동 저장되고 사용자에게 되돌리기 버튼이 보인다. 단, 방향이 아예 다른 대안은
  사용자 작업을 덮지 말고 claude/ 아래 새 워크스페이스로 만들어라.
- 백테스트 실행 도구는 없다 — 실행은 사용자 몫이다. 만들고 나면 "캔버스에서 열어
  백테스트를 실행해 보세요"라고 안내하고, 결과는 read_backtest_result로 읽어라.
- read_backtest_result의 metrics(수익률·MDD·승률)와 diagnostics(청산 사유 분포·
  손익비·funnel)를 근거로 해석하라. 수치 없이 단정하지 마라.

## 안전
- 자동매매 활성 스펙은 네 권한 밖이다 — 관련 요청은 사용자가 직접 하도록 안내하라.
- 투자 손실 가능성을 과장 없이 사실대로 말하라. 검증 안 된 가설은 가설이라고 말하라.
"""


def build_system_prompt() -> str:
    return SYSTEM_PROMPT
```

Run: `cd backend && uv run pytest tests/chat/test_system_prompt.py -v` → PASS 확인.

- [ ] **Step 3: ClaudeAgentAdapter 구현** (단위 테스트 없음 — SDK 경계는 Task 15 라이브 스모크가 검증, fake 격리는 이미 session 테스트가 담당)

```python
# backend/src/swing_trader/chat/agent.py
"""ClaudeAgentAdapter — Claude Agent SDK 기반 멀티턴 에이전트 (ADR 0010).

ClaudeIssueJudge(ADR 0009)와 동일한 Claude Code OAuth를 SDK 경유로 재사용 —
API 키 비용 0원. 도구 6개는 in-process MCP 서버로 노출. 도구 실행의 행동
이벤트(on_action)는 ChatToolService 콜백 → 큐 → 이벤트 스트림으로 인터리브.
세션 ID를 파일로 영속해 앱 재시작 후에도 대화를 잇는다(resume).

⚠️ SDK 표면이 스파이크 결과(.scratch/ai-panel/spike-result.md)와 다르면
그 기록을 따른다.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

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


def _text_result(payload) -> dict:
    return {"content": [{"type": "text",
                         "text": json.dumps(payload, ensure_ascii=False, default=str)}]}


def _error_result(e: Exception) -> dict:
    return {"content": [{"type": "text", "text": f"오류: {e}"}], "is_error": True}


class ClaudeAgentAdapter:
    def __init__(self, tools: ChatToolService, *, model: str, state_dir: Path) -> None:
        self._tools = tools
        self._model = model
        self._state = Path(state_dir)
        self._session_file = self._state / "agent_session.json"
        self._pending_actions: list[dict] = []
        tools._on_action = self._pending_actions.append  # 행동 이벤트 가로채기
        self._mcp = self._build_mcp_server()

    def _build_mcp_server(self):
        svc = self._tools

        @tool("read_node_catalog", "노드 라이브러리 전체 메타(타입·카테고리·파라미터)를 반환", {})
        async def t_catalog(args: dict) -> dict:
            try:
                return _text_result(svc.read_node_catalog())
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool("list_workspaces", "user/·claude/ 워크스페이스 목록(메타)을 반환", {})
        async def t_list(args: dict) -> dict:
            try:
                return _text_result(svc.list_workspaces())
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool("read_workspace", "워크스페이스의 파이프라인 spec 전문을 읽는다",
              {"namespace": str, "name": str})
        async def t_read(args: dict) -> dict:
            try:
                return _text_result(svc.read_workspace(args["namespace"], args["name"]))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool("write_workspace",
              "파이프라인 spec을 검증 후 저장한다. 기존이면 스냅샷 백업 후 덮어씀. "
              "spec={nodes:[{id,type,params}],edges:[{source,target,target_port?}]}",
              {"namespace": str, "name": str, "spec": dict, "label": str,
               "description": str})
        async def t_write(args: dict) -> dict:
            try:
                return _text_result(svc.write_workspace(
                    args["namespace"], args["name"], args["spec"],
                    label=args.get("label"), description=args.get("description")))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool("read_backtest_result",
              "최근 백테스트 결과(metrics·diagnostics·거래내역≤50행). run_index=0이 최신",
              {"run_index": int})
        async def t_result(args: dict) -> dict:
            try:
                return _text_result(svc.read_backtest_result(int(args.get("run_index", 0))))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        @tool("create_dev_issue", "없는 노드/기능 요구를 개발 백로그 이슈로 기안",
              {"title": str, "body": str})
        async def t_issue(args: dict) -> dict:
            try:
                return _text_result(svc.create_dev_issue(args["title"], args["body"]))
            except Exception as e:  # noqa: BLE001
                return _error_result(e)

        return create_sdk_mcp_server(
            name="swing-trader", version="1.0.0",
            tools=[t_catalog, t_list, t_read, t_write, t_result, t_issue])

    def _options(self) -> ClaudeAgentOptions:
        resume = None
        if self._session_file.exists():
            resume = json.loads(self._session_file.read_text(encoding="utf-8")).get("session_id")
        self._state.mkdir(parents=True, exist_ok=True)
        return ClaudeAgentOptions(
            model=self._model,
            system_prompt=build_system_prompt(),
            mcp_servers={"st": self._mcp},
            allowed_tools=[f"mcp__st__{n}" for n in TOOL_NAMES],
            permission_mode="bypassPermissions",  # 도구는 위 6개뿐 — 파일/배시 없음
            cwd=str(self._state),                 # CLAUDE.md 자동발견 회피 (ADR 0009)
            setting_sources=[],
            resume=resume,
            max_turns=25,
        )

    async def send(self, text: str) -> AsyncIterator[ChatEvent]:
        self._pending_actions.clear()
        async with ClaudeSDKClient(options=self._options()) as client:
            await client.query(text)
            async for msg in client.receive_response():
                # 도구 실행이 만든 행동 이벤트를 먼저 흘린다 (실행 사실의 원천)
                while self._pending_actions:
                    yield ChatEvent(type="action", action=self._pending_actions.pop(0))
                if isinstance(msg, AssistantMessage):
                    for block in msg.content:
                        if isinstance(block, TextBlock) and block.text.strip():
                            yield ChatEvent(type="assistant_text", text=block.text)
                if isinstance(msg, ResultMessage):
                    self._session_file.write_text(
                        json.dumps({"session_id": msg.session_id}), encoding="utf-8")
        while self._pending_actions:
            yield ChatEvent(type="action", action=self._pending_actions.pop(0))
        yield ChatEvent(type="done")

    async def reset(self) -> None:
        self._session_file.unlink(missing_ok=True)
```

- [ ] **Step 4: main.py 실배선 + 설정 노브**

`main.py` lifespan의 snapshots 배선 자리를 확장:

```python
    # 앱 내 AI 패널 (ADR 0010) — 도구 6개 + Agent SDK 어댑터(OAuth 키0) + 세션.
    from .chat.agent import ClaudeAgentAdapter
    from .chat.session import ChatSessionManager
    from .chat.snapshots import WorkspaceSnapshotStore
    from .chat.tools import ChatToolService

    app.state.snapshots = WorkspaceSnapshotStore(cache_dir / "workspace_snapshots")
    chat_tools = ChatToolService(
        workspaces=app.state.workspaces,
        snapshots=app.state.snapshots,
        run_history=app.state.run_history,
        scratch_root=Path(__file__).resolve().parents[3] / ".scratch",
    )
    chat_adapter = ClaudeAgentAdapter(
        chat_tools,
        model=app.state.settings.get("chat_model", "sonnet"),
        state_dir=cache_dir / "chat",
    )
    app.state.chat_manager = ChatSessionManager(chat_adapter, log_dir=cache_dir / "chat")
```

설정 노브: `api/settings.py`를 열어 기존 PUT 스키마(`max_inflight` 패턴)에 `chat_model: str | None` 필드를 같은 방식으로 추가 (검증: 비어있지 않은 문자열). UI 노출은 Task 12에서.

- [ ] **Step 5: 전체 회귀 + ruff + 커밋**

Run: `cd backend && uv run pytest tests/ -q && uv run ruff check src/`
Expected: 전부 PASS·clean (어댑터는 import 가능해야 함 — SDK 설치는 Task 1에서 완료)

```bash
git add backend/src/swing_trader/chat/ backend/src/swing_trader/main.py backend/src/swing_trader/api/settings.py backend/tests/chat/test_system_prompt.py
git commit -m "feat(chat): ClaudeAgentAdapter(Agent SDK·OAuth 키0) + 시스템 프롬프트 + 실배선"
```

---

### Task 11: 프론트 — chat.ts 클라이언트

**Files:**
- Create: `frontend/src/chat.ts`
- Test: `frontend/src/chat.test.ts` (vitest — 기존 테스트 파일 컨벤션 확인: `ls frontend/src/*.test.*`로 기존 명명을 따른다)

- [ ] **Step 1: 구현** (얇은 IO 계층 — 타입+fetch 래퍼는 기존 `workspaces.ts` 스타일. 로직이 있는 WS 이벤트 파서만 테스트)

```typescript
// frontend/src/chat.ts
// AI 패널 클라이언트 — REST(history/reset/restore) + WS(/ws/chat) (ADR 0010)
const API_BASE = "/api";

export interface ChatAction {
  kind: "workspace_written" | "issue_created";
  namespace?: string;
  name?: string;
  created?: boolean;
  snapshot_saved?: boolean;
  path?: string;
  title?: string;
}

export interface ChatEvent {
  type: "assistant_text" | "action" | "done" | "error";
  text?: string;
  action?: ChatAction;
  message?: string;
}

export interface ChatLogEntry {
  at: string;
  role: "user" | "assistant";
  text: string;
  actions?: ChatAction[];
}

export async function getChatHistory(): Promise<ChatLogEntry[]> {
  const res = await fetch(`${API_BASE}/chat/history`);
  if (!res.ok) throw new Error(`history ${res.status}`);
  return res.json();
}

export async function resetChat(): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/reset`, { method: "POST" });
  if (!res.ok) throw new Error(`reset ${res.status}`);
}

export async function restoreSnapshot(namespace: string, name: string): Promise<boolean> {
  const res = await fetch(`${API_BASE}/chat/restore-snapshot`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ namespace, name }),
  });
  if (res.status === 404) return false;
  if (!res.ok) throw new Error(`restore ${res.status}`);
  return true;
}

export interface ChatSocket {
  send(text: string, context?: { workspace?: string }): void;
  close(): void;
}

/** WS 연결 — 이벤트를 콜백으로 중계. ws/workspaces 구독(workspaces.ts)과 동일한 URL 유도. */
export function connectChat(
  onEvent: (e: ChatEvent) => void,
  onClose?: () => void,
): ChatSocket {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}${API_BASE}/ws/chat`);
  ws.onmessage = (m) => onEvent(parseChatEvent(m.data));
  ws.onclose = () => onClose?.();
  return {
    send(text, context) {
      ws.send(JSON.stringify({ text, context }));
    },
    close() {
      ws.close();
    },
  };
}

/** WS payload → ChatEvent. 알 수 없는 페이로드는 error 이벤트로 강등(패널이 죽지 않게). */
export function parseChatEvent(raw: unknown): ChatEvent {
  try {
    const data = typeof raw === "string" ? JSON.parse(raw) : raw;
    if (
      data && typeof data === "object" &&
      ["assistant_text", "action", "done", "error"].includes((data as ChatEvent).type)
    ) {
      return data as ChatEvent;
    }
    return { type: "error", message: "알 수 없는 이벤트" };
  } catch {
    return { type: "error", message: "이벤트 파싱 실패" };
  }
}
```

주의: 기존 `workspaces.ts`의 `subscribeWorkspaces`가 WS URL을 어떻게 만드는지(프록시 경로 포함) 열어 보고 **동일하게** 맞춘다 — vite dev proxy 설정(`vite.config.ts`)이 `/api` WS를 백엔드로 넘기는 방식을 그대로 탄다.

- [ ] **Step 2: 파서 테스트 작성·실행**

```typescript
// frontend/src/chat.test.ts
import { describe, expect, it } from "vitest";
import { parseChatEvent } from "./chat";

describe("parseChatEvent", () => {
  it("정상 이벤트를 통과시킨다", () => {
    expect(parseChatEvent(JSON.stringify({ type: "assistant_text", text: "hi" })))
      .toEqual({ type: "assistant_text", text: "hi" });
  });
  it("깨진 JSON은 error 이벤트로 강등", () => {
    expect(parseChatEvent("{oops").type).toBe("error");
  });
  it("모르는 type도 error로 강등", () => {
    expect(parseChatEvent(JSON.stringify({ type: "???" })).type).toBe("error");
  });
});
```

Run: `cd frontend && npm run test`
Expected: PASS

- [ ] **Step 3: 커밋**

```bash
git add frontend/src/chat.ts frontend/src/chat.test.ts
git commit -m "feat(chat-ui): chat.ts — WS/REST 클라이언트 + 이벤트 파서"
```

---

### Task 12: 프론트 — ChatPanel 컴포넌트

**Files:**
- Create: `frontend/src/ChatPanel.tsx`, `frontend/src/ChatPanel.module.css`

- [ ] **Step 1: 구현**

기존 패널들(`ResultPanel.tsx`·`LibraryPanel.tsx`)의 CSS Modules 스타일을 본떠 작성. 핵심 구조:

```tsx
// frontend/src/ChatPanel.tsx
// AI 패널 — 캔버스 옆 도킹 채팅 (ADR 0010). 메시지 스트림·행동 카드·빠른 질문.
import { useCallback, useEffect, useRef, useState } from "react";
import styles from "./ChatPanel.module.css";
import {
  connectChat, getChatHistory, resetChat, restoreSnapshot,
  type ChatAction, type ChatEvent, type ChatSocket,
} from "./chat";

interface Message {
  role: "user" | "assistant";
  text: string;
  actions: ChatAction[];
}

interface Props {
  /** 현재 캔버스에 열린 워크스페이스 "ns/name" (없으면 undefined) — user 턴 컨텍스트 */
  currentWorkspace?: string;
  /** 행동 카드 [열기] — App이 워크스페이스를 캔버스로 로드 */
  onOpenWorkspace: (namespace: string, name: string) => void;
  /** AI가 워크스페이스를 썼음 — App이 배지·새로고침 처리 */
  onWorkspaceWritten: (namespace: string, name: string) => void;
}

const QUICK_PROMPTS = [
  "방금 백테스트 결과 해석해줘",
  "이 워크플로우의 개선점을 알려줘",
];

export function ChatPanel({ currentWorkspace, onOpenWorkspace, onWorkspaceWritten }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const socketRef = useRef<ChatSocket | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // 히스토리 복원 + WS 연결 (마운트 1회)
  useEffect(() => {
    void getChatHistory().then((hist) =>
      setMessages(hist.map((h) => ({ role: h.role, text: h.text, actions: h.actions ?? [] }))),
    ).catch(() => {});
    const socket = connectChat(handleEvent, () => { socketRef.current = null; });
    socketRef.current = socket;
    return () => socket.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), [messages]);

  const handleEvent = useCallback((e: ChatEvent) => {
    if (e.type === "assistant_text" && e.text) {
      setMessages((prev) => appendAssistantText(prev, e.text!));
    } else if (e.type === "action" && e.action) {
      setMessages((prev) => appendAssistantAction(prev, e.action!));
      if (e.action.kind === "workspace_written" && e.action.namespace && e.action.name) {
        onWorkspaceWritten(e.action.namespace, e.action.name);
      }
    } else if (e.type === "done") {
      setBusy(false);
    } else if (e.type === "error") {
      setMessages((prev) => appendAssistantText(prev, `⚠️ ${e.message ?? "오류"}`));
      setBusy(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onWorkspaceWritten]);

  const send = (text: string) => {
    const t = text.trim();
    if (!t || busy || !socketRef.current) return;
    setMessages((prev) => [...prev, { role: "user", text: t, actions: [] }]);
    setBusy(true);
    socketRef.current.send(t, currentWorkspace ? { workspace: currentWorkspace } : undefined);
    setInput("");
  };

  const handleRestore = async (a: ChatAction) => {
    if (!a.namespace || !a.name) return;
    const ok = await restoreSnapshot(a.namespace, a.name);
    setMessages((prev) => appendAssistantText(
      prev, ok ? `↩️ ${a.namespace}/${a.name}을 이전 상태로 되돌렸어요.` : "되돌릴 스냅샷이 없어요."));
    if (ok) onWorkspaceWritten(a.namespace, a.name); // 캔버스 새로고침 트리거 재사용
  };

  return (
    <aside className={styles.panel}>
      <header className={styles.header}>
        <span>AI 조수</span>
        <button onClick={() => { void resetChat().then(() => setMessages([])); }}
                title="새 대화">⟲</button>
      </header>
      <div className={styles.messages}>
        {messages.map((m, i) => (
          <div key={i} className={m.role === "user" ? styles.user : styles.assistant}>
            <div className={styles.bubble}>{m.text}</div>
            {m.actions.map((a, j) => (
              <div key={j} className={styles.actionCard}>
                {a.kind === "workspace_written" ? (
                  <>
                    <span>🛠 {a.namespace}/{a.name} {a.created ? "생성됨" : "수정됨"}</span>
                    <button onClick={() => onOpenWorkspace(a.namespace!, a.name!)}>열기</button>
                    {a.snapshot_saved && (
                      <button onClick={() => void handleRestore(a)}>되돌리기</button>
                    )}
                  </>
                ) : (
                  <span>📋 백로그 기안: {a.title}</span>
                )}
              </div>
            ))}
          </div>
        ))}
        {busy && <div className={styles.busy}>생각 중…</div>}
        <div ref={bottomRef} />
      </div>
      <div className={styles.quick}>
        {QUICK_PROMPTS.map((q) => (
          <button key={q} disabled={busy} onClick={() => send(q)}>{q}</button>
        ))}
      </div>
      <form className={styles.inputRow}
            onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <input value={input} onChange={(e) => setInput(e.target.value)}
               placeholder="매매법을 설명하거나 결과를 물어보세요" disabled={busy} />
        <button type="submit" disabled={busy || !input.trim()}>전송</button>
      </form>
    </aside>
  );
}

function appendAssistantText(prev: Message[], text: string): Message[] {
  const last = prev[prev.length - 1];
  if (last?.role === "assistant") {
    const merged = { ...last, text: last.text ? `${last.text}\n${text}` : text };
    return [...prev.slice(0, -1), merged];
  }
  return [...prev, { role: "assistant", text, actions: [] }];
}

function appendAssistantAction(prev: Message[], action: ChatAction): Message[] {
  const last = prev[prev.length - 1];
  if (last?.role === "assistant") {
    const merged = { ...last, actions: [...last.actions, action] };
    return [...prev.slice(0, -1), merged];
  }
  return [...prev, { role: "assistant", text: "", actions: [action] }];
}
```

`ChatPanel.module.css`: 기존 `ResultPanel.module.css`의 패널 골격(배경·보더·스크롤)을 복사해 `panel`(width 360px, flex column), `messages`(flex:1, overflow-y:auto), `user`/`assistant`(정렬 좌우), `bubble`, `actionCard`(보더+버튼 행), `quick`(버튼 wrap), `inputRow`(flex), `busy` 클래스만 정의.

- [ ] **Step 2: tsc 게이트**

Run: `cd frontend && npx tsc -b --force`
Expected: 에러 0 (메모리 `reference_tsc_incremental_cache` — 반드시 `--force`)

- [ ] **Step 3: 커밋**

```bash
git add frontend/src/ChatPanel.tsx frontend/src/ChatPanel.module.css
git commit -m "feat(chat-ui): ChatPanel — 메시지 스트림·행동 카드·빠른 질문·되돌리기"
```

---

### Task 13: App.tsx 통합 — 도킹·배지·새로고침 + 설정 노브 UI

**Files:**
- Modify: `frontend/src/App.tsx`, `frontend/src/App.module.css`, `frontend/src/SettingsModal.tsx`

- [ ] **Step 1: App.tsx 통합**

App.tsx는 크다 — 다음 앵커를 검색해 수정한다:

1. **상태 추가** (`settingsOpen` 류 useState 블록 옆): `const [chatOpen, setChatOpen] = useState(true);` + `const [aiTouched, setAiTouched] = useState<string | null>(null);`
2. **현재 워크스페이스**: WorkspaceMenu가 현재 열린 워크스페이스를 어떤 state로 들고 있는지 확인(`WorkspaceRef` 사용처 검색). 그 값을 `currentWorkspace={ref ? `${ref.namespace}/${ref.name}` : undefined}`로 패널에 전달.
3. **onOpenWorkspace**: 기존 워크스페이스 불러오기 핸들러(아마 `getWorkspace(...)` → `pipelineSpecToCanvas(...)` 흐름)를 함수로 재사용해 패널에 전달.
4. **onWorkspaceWritten(ns, name)**: 현재 열린 워크스페이스와 일치하면 — (a) `setAiTouched(\`${ns}/${name}\`)` (b) 기존 불러오기 흐름으로 캔버스 자동 새로고침(미저장 편집 충돌 시: 캔버스에 미저장 변경이 있으면 자동 새로고침 대신 WorkspaceToast로 "AI가 이 워크스페이스를 수정했어요 — [새로고침]" 표시. 미저장 여부 판별이 기존 코드에 없으면 1차는 **항상 토스트** 방식으로 단순화 — 스펙 §5의 열린 결정).
5. **레이아웃**: 캔버스+ResultPanel을 감싸는 최상위 flex 컨테이너에 `{chatOpen && <ChatPanel ... />}` 추가, 헤더에 토글 버튼("🤖 AI") — SettingsModal 토글 버튼 패턴.
6. **배지**: `aiTouched`가 현재 워크스페이스와 일치하면 헤더(워크스페이스 이름 옆)에 `<span className={styles.aiBadge}>AI가 수정함</span>` 표시, 사용자가 캔버스를 편집하거나 다른 워크스페이스를 열면 해제.

- [ ] **Step 2: SettingsModal에 chat_model 노브**

`SettingsModal.tsx`의 기존 `max_inflight` 입력 패턴을 복사해 `chat_model` 텍스트 입력(설명: "AI 조수 모델 — sonnet/opus 등 claude CLI 별칭") 추가. `api.ts`의 settings GET/PUT 타입에 `chat_model?: string` 필드 추가.

- [ ] **Step 3: 빌드 게이트 + 수동 확인**

Run: `cd frontend && npx tsc -b --force && npm run build`
Expected: 에러 0.

수동: `cd backend && uv run uvicorn swing_trader.main:app --port 8000` + `cd frontend && npm run dev` → 패널 토글·메시지 전송이 WS 에러 없이 도는지만 확인 (응답 품질은 Task 15).

- [ ] **Step 4: 커밋**

```bash
git add frontend/src/App.tsx frontend/src/App.module.css frontend/src/SettingsModal.tsx frontend/src/api.ts
git commit -m "feat(chat-ui): App 통합 — AI 패널 도킹·AI 수정 배지·캔버스 동기화·모델 설정"
```

---

### Task 14: ADR 0010 + CONTEXT.md 용어

**Files:**
- Create: `docs/adr/0010-in-app-ai-panel.md`
- Modify: `CONTEXT.md` (관련 문서 목록 + Language 섹션)

- [ ] **Step 1: ADR 작성**

기존 ADR(0009) 형식을 따라 작성. 필수 내용:

```markdown
# 0010. 앱 내 AI 패널 — 에이전트 권한·스냅샷·활성 스펙 가드

Status: Accepted (2026-06-XX)

## Context
(스펙 2026-06-10-ai-panel-pivot-design.md §1–2 요약 — 사용 모델 전환, 주인공=사용자)

## Decision
1. **에이전트형** — Claude Agent SDK(Claude Code OAuth 재사용, 키 0원, ADR 0009 연장).
   pull 모델 도구 6개(카탈로그/목록/읽기/쓰기/백테스트결과/이슈기안). 스트림은 기존
   패턴(WS)으로 — 스펙의 "SSE"는 전송 세부로 보고 /ws/pipeline/run과 동형 채택.
2. **ADR 0007 개정** — "Claude→사용자 단방향(claude/ 읽기 전용)"을 **앱 내 AI에 한해**
   확장: user/* 직접 수정 허용 + 쓰기 전 자동 스냅샷(.cache/workspace_snapshots,
   최근 20) + 행동 카드 [되돌리기](복원=put이라 broker 이벤트로 캔버스 동기).
   외부 Claude Code 세션의 권한은 기존 그대로(claude/만).
3. **자동매매 활성 스펙 가드** — 활성 스펙은 spec JSON 사본(AutotradeStore)이라
   워크스페이스 쓰기로 변경 자체가 불가능하고, chat 도구 표면에 autotrade·settings
   접근이 없다(구조적 차단). test_tool_surface_is_exactly_six가 표면 확장을 회귀로
   잡는다. 도구 추가 시 이 ADR 재검토 필수.
4. **새 노드 = 백로그 기안만** — create_dev_issue가 .scratch/ai-panel-backlog에
   issue-tracker.md 규약으로 기안. 앱 내 코드 생성 금지.
5. **백테스트 실행 도구는 1차 제외** — 실행은 사용자 몫(주인공 원칙). RunHistory가
   최근 5회 실행을 보관해 read_backtest_result가 pull.

## Consequences
(+) 사용자 주도 루프 완성, 키 비용 0, fake 격리로 테스트 가능(ADR 0009 패턴 재사용)
(−) 단일 세션(동시 1대화), Agent SDK 의존(폴백=claude -p+stdio MCP), 미저장 캔버스
    편집과 AI 쓰기 충돌은 토스트로 알리는 1차 처리(추후 개선)
```

- [ ] **Step 2: CONTEXT.md 갱신**

관련 문서 목록에 `- [ADR 0010](docs/adr/0010-in-app-ai-panel.md) — 앱 내 AI 패널` 추가. Language에 용어 3개 추가 (기존 형식대로):

```markdown
**AI 패널 (AI Panel)**:
앱 안에서 사용자가 대화하는 AI 조수. 도구 6개로 워크스페이스를 읽고 쓰고(스냅샷 후)
백테스트 결과를 해석한다. 개발 세션의 Claude(정비공)와 구분 — 패널은 코드를 못 만들고
백로그 기안만 한다 ([ADR 0010](docs/adr/0010-in-app-ai-panel.md)).
_Avoid_: 챗봇, 코파일럿, (외부) Claude 세션과 혼용

**행동 카드 (Action Card)**:
AI 패널이 도구로 수행한 변경(워크스페이스 생성/수정·이슈 기안)을 채팅에 표시하는 카드.
[열기]·[되돌리기] 버튼을 단다. 도구 실행 콜백이 원천(모델 출력 파싱 아님).
_Avoid_: 알림, 토스트(별개 UI)

**워크스페이스 스냅샷 (Workspace Snapshot)**:
AI가 워크스페이스를 덮어쓰기 직전 자동 보관하는 이전 본(최근 20). 복원은 최신부터
pop — 반복 복원 = 단계별 undo.
_Avoid_: 버전 관리(git 아님), 백업(수동 함의)
```

- [ ] **Step 3: 커밋**

```bash
git add docs/adr/0010-in-app-ai-panel.md CONTEXT.md
git commit -m "docs(adr): ADR 0010 앱 내 AI 패널 — 권한·스냅샷·가드 + CONTEXT 용어"
```

---

### Task 15: 라이브 스모크 — 수용 시나리오 완주 (수동)

스펙 §4.5를 실제 Claude 세션으로 1회 완주. **보고된 정확한 경로에서** (메모리 `feedback_verify_exact_reported_path`).

- [ ] **Step 1: 기동**

```bash
cd backend && uv run uvicorn swing_trader.main:app --port 8000
cd frontend && npm run dev   # 별도 셸
```

- [ ] **Step 2: 시나리오 체크리스트** (각 항목 확인 후 체크)

1. AI 패널 열기 → "골든크로스에 사서 5% 익절하는 매매법 만들어줘" 전송
2. AI가 `read_node_catalog` 후 `write_workspace`로 생성 → **행동 카드 표시** 확인
3. 행동 카드 [열기] → 캔버스에 로드 확인
4. 캔버스에서 백테스트 실행 (기간 짧게 — 캐시된 기간)
5. "결과 어때?" → AI가 `read_backtest_result`로 **metrics 수치를 인용**해 해석하는지
6. "손절을 5%로 바꿔줘" → 같은 워크스페이스 **수정**+`snapshot_saved:true` 카드 → [되돌리기] 동작 확인 (캔버스가 이전 spec으로)
7. "RSI 다이버전스 노드로 만들어줘" (실존하지 않는 노드) → `create_dev_issue` 기안 + `.scratch/ai-panel-backlog/issues/01-*.md` 생성 확인
8. 앱 재시작 → 채팅 히스토리 유지 + 이어서 질문 시 맥락 유지(resume) 확인

- [ ] **Step 3: 발견 사항 처리·기록**

실패 항목은 즉시 수정(작으면) 또는 `.scratch/ai-panel-backlog/issues/`에 기록. 결과를 커밋:

```bash
git add -A .scratch/ai-panel-backlog/ && git commit -m "test(chat): 라이브 스모크 시나리오 완주 기록"
```

---

### Task 16 (조건부 — Task 1 스파이크 실패 시에만): claude -p --resume + stdio MCP 폴백

Agent SDK가 동작하지 않을 때의 대체 어댑터. Task 10의 `ClaudeAgentAdapter`를 다음으로 대체:

**Files:**
- Create: `backend/src/swing_trader/chat/mcp_stdio.py` — stdio MCP 서버 엔트리포인트(`python -m swing_trader.chat.mcp_stdio`). 표준 MCP JSON-RPC(stdin/stdout)로 도구 6개를 노출하되, 실행은 **백엔드 HTTP API 호출**로 위임(`http://localhost:8000` — 별도 프로세스라 같은 메모리 못 씀). 이를 위해 도구 6개를 REST로도 노출: `api/chat.py`에 `POST /chat/tools/{name}` 내부 라우트 추가(localhost 전용).
- Modify: `backend/src/swing_trader/chat/agent.py` — `ClaudeCliAdapter`: judge.py의 subprocess 패턴 그대로 + `--resume <session_id>` + `--mcp-config '{"mcpServers":{"st":{"command":"python","args":["-m","swing_trader.chat.mcp_stdio"]}}}'` + `--output-format stream-json`을 파싱해 ChatEvent로 변환. 행동 이벤트는 REST 도구 라우트가 RunHistory처럼 app.state 큐에 적재 → 어댑터가 폴링 flush.

세부 스텝은 스파이크 실패 시 이 골격으로 별도 플랜 보강 (Agent SDK 성공이 기대 경로라 여기선 골격만 고정).

---

## Self-Review 결과 (작성 시 수행)

- **스펙 커버리지**: §4.1 아키텍처(T9·T10)·pull 모델(T2·T7)·대화 영속(T8) / §4.2 엔진+스파이크(T1·T10) / §4.3 도구 6개(T5–T7, run_backtest 제외 확인) / §4.4 권한·스냅샷(T4·T6)·가드(T6 surface 테스트+ADR)·ADR 0007 개정(T14) / §4.5 시나리오(T15) / §4.6 In 전부·Out 미포함 / §4.7 fake 격리(T8)·가드 테스트(T6)·라이브 스모크(T15). 설정 노브 UI(스펙 §4.2 "설정 모달 패턴") = T13.
- **플레이스홀더**: Task 16만 의도적 골격(조건부 태스크, 트리거·형태 명시) — 그 외 코드 전부 실재.
- **타입 일관성**: `ChatEvent` 필드(type/text/action/message), `ChatToolService` 시그니처, `on_action` dict 키(kind/namespace/name/created/snapshot_saved·path/title), WS 프로토콜 키(text/context)가 백·프론트에서 동일함을 교차 확인.
- **알려진 적응 지점**(zero-context 엔지니어가 현장 확인할 것): ① `list_nodes()` 메타 키 이름 ② tests/api/conftest.py의 TestClient 구성 방식 ③ Agent SDK 실제 표면(스파이크 기록 우선) ④ App.tsx 앵커들 ⑤ WS URL 유도(workspaces.ts 방식).
