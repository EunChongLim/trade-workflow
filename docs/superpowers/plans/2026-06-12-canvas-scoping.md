# 캔버스 스코프화 구현 플랜

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 런 기록·AI 대화·Trade Monitor를 캔버스 키(`user/<name>`·`claude/<name>`·`draft`)에 바인딩하고, 턴 중단·설정 핫 반영·미캐시 사전 점검을 추가한다 (스펙: [2026-06-12-canvas-scoping-design.md](../specs/2026-06-12-canvas-scoping-design.md)).

**Architecture:** 백엔드는 RunHistory에 workspace·run_id·JSONL 영속을 추가하고, ChatSessionManager/ClaudeAgentAdapter를 캔버스 키별 멀티 스레드(로그·SDK resume 세션 분리, 동시 턴은 전역 1개 lock 유지)로 바꾼다. `/ws/chat`은 `/ws/pipeline/run`과 같은 dual-pump로 cancel을 수신한다. 프론트는 이벤트의 workspace 태그로 스레드 라우팅하고, Trade Monitor 상태를 IndexedDB 키별 슬롯으로 분리한다.

**Tech Stack:** FastAPI·pydantic·claude-agent-sdk(Python) / React·TypeScript·vitest / pytest.

**게이트 명령** (모든 태스크 공통 — "백엔드 게이트" = ①②, "프론트 게이트" = ③④⑤):
① `cd backend && uv run pytest -q` ② `cd backend && uv run ruff check src tests`
③ `cd frontend && npx vitest run` ④ `cd frontend && npx tsc -b --force` ⑤ `cd frontend && npm run lint`

**불변 가드 (모든 태스크에서 깨면 안 됨):** `tools=[]`+`strict_mcp_config=True` / `os.environ.pop("ANTHROPIC_API_KEY")` / 도구 표면 6개(`test_tool_surface_is_exactly_six`).

---

## Task 1: 캔버스 키 유틸 (`chat/wskey.py`)

**Files:**
- Create: `backend/src/swing_trader/chat/wskey.py`
- Test: `backend/tests/chat/test_wskey.py`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# backend/tests/chat/test_wskey.py
"""캔버스 키 — 'user/foo'·'claude/bar'·'draft' 검증/파일 키 인코딩 (스펙 §0 원칙)."""
import pytest

from swing_trader.chat.wskey import dir_key, validate_workspace


def test_dir_key_encodes_slash():
    assert dir_key("user/my-strategy") == "user__my-strategy"
    assert dir_key("claude/idea_1") == "claude__idea_1"
    assert dir_key("draft") == "draft"


@pytest.mark.parametrize("ok", ["draft", "user/abc", "claude/a-b_1"])
def test_validate_accepts_valid_keys(ok):
    validate_workspace(ok)  # no raise


@pytest.mark.parametrize("bad", ["", "etc/x", "user/", "user/../evil", "user/a b", "user"])
def test_validate_rejects_invalid_keys(bad):
    with pytest.raises(ValueError):
        validate_workspace(bad)
```

- [ ] **Step 2: 실패 확인**

Run: `cd backend && uv run pytest tests/chat/test_wskey.py -q`
Expected: FAIL — `ModuleNotFoundError: swing_trader.chat.wskey`

- [ ] **Step 3: 구현**

```python
# backend/src/swing_trader/chat/wskey.py
"""캔버스 키 — 'user/<name>'·'claude/<name>'·'draft' (스펙 §0 단일 원칙).

런 기록·대화 스레드·모니터 슬롯이 공유하는 식별자. 파일 시스템 키는
``dir_key``로 인코딩('/'→'__' — Windows 경로 안전).
"""

from __future__ import annotations

import re

ALLOWED_NAMESPACES = frozenset({"user", "claude"})  # tools.py와 동일 규약
_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")

DRAFT = "draft"


def validate_workspace(workspace: str) -> None:
    """형식 검증 — 'draft' 또는 '<allowed-ns>/<safe-name>'. 위반 시 ValueError."""
    if workspace == DRAFT:
        return
    ns, sep, name = workspace.partition("/")
    if not sep or ns not in ALLOWED_NAMESPACES or not _NAME_PATTERN.fullmatch(name):
        raise ValueError(
            f"캔버스 키 {workspace!r}는 'draft' 또는 'user|claude/<이름>' 형식이어야 한다"
        )


def dir_key(workspace: str) -> str:
    """파일/디렉토리 이름용 키 — '/'를 '__'로."""
    return workspace.replace("/", "__")
```

- [ ] **Step 4: 통과 확인** — Run: `uv run pytest tests/chat/test_wskey.py -q` → PASS
- [ ] **Step 5: 커밋** — `git add -A && git commit -m "feat(chat): 캔버스 키 유틸 — draft/user/claude 검증·파일 키 인코딩"`

---

## Task 2: RunHistory v2 — workspace·run_id·JSONL 영속·latest_for

**Files:**
- Modify: `backend/src/swing_trader/run_history.py` (전면 개편)
- Test: `backend/tests/test_run_history.py` (기존 4테스트 시그니처 갱신 + 신규)

- [ ] **Step 1: 실패하는 테스트 추가** — 기존 테스트 파일에 append + 기존 호출 갱신

기존 `h.record(_spec_with_trade(), _result())` 호출은 모두 그대로 두어도 동작해야 한다(workspace 키워드는 옵션). 파일 끝에 추가:

```python
# backend/tests/test_run_history.py 에 추가
from pathlib import Path

from swing_trader.run_history import RunHistory


def test_record_binds_workspace_and_run_id():
    h = RunHistory(maxlen=5)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")
    rec = h.latest(0)
    assert rec.workspace == "user/gc"
    assert rec.run_id  # 비어있지 않음


def test_latest_for_returns_only_matching_workspace():
    h = RunHistory(maxlen=5)
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    h.record(_spec_with_trade(), _result(), workspace="draft")
    assert h.latest_for("user/a", 0).workspace == "user/a"
    assert h.latest_for("draft", 0).workspace == "draft"
    assert h.latest_for("user/none", 0) is None
    # 전역 latest는 가장 최근(draft)
    assert h.latest(0).workspace == "draft"


def test_persistence_roundtrip(tmp_path: Path):
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")
    # 새 인스턴스가 디스크에서 복원
    h2 = RunHistory(maxlen=5, path=p)
    rec = h2.latest(0)
    assert rec is not None and rec.workspace == "user/gc"
    assert rec.trade_summaries[0]["trade_count"] == 1
    assert rec.reference_time == date(2024, 3, 31)


def test_persistence_compacts_to_maxlen(tmp_path: Path):
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=2, path=p)
    for i in range(4):
        h.record(_spec_with_trade(), _result(), workspace=f"user/w{i}")
    h2 = RunHistory(maxlen=2, path=p)
    assert h2.latest(0).workspace == "user/w3"
    assert h2.latest(1).workspace == "user/w2"
    assert h2.latest(2) is None
    # 로드 시 tail compact — 파일 라인 수 ≤ maxlen
    assert len(p.read_text(encoding="utf-8").strip().splitlines()) <= 2


def test_persistence_skips_corrupt_lines(tmp_path: Path):
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")
    p.write_text("BROKEN{{{\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    h2 = RunHistory(maxlen=5, path=p)
    assert h2.latest(0) is not None and h2.latest(1) is None
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_run_history.py -q` → FAIL (`unexpected keyword argument 'workspace'`)

- [ ] **Step 3: 구현** — `run_history.py` 전면 교체

```python
# backend/src/swing_trader/run_history.py
"""RunHistory — 캔버스 키 바인딩 + JSONL 영속 ring buffer (스펙 2026-06-12 §1).

AI 패널 ``read_backtest_result``의 데이터원 (ADR 0010 → 캔버스 스코프화 개정).
``workspace``(캔버스 키)·``run_id``를 기록해 "현재 캔버스의 최신 런" 조회를
지원하고, ``path`` 주입 시 JSONL append 영속(재시작 생존, 로드 시 tail compact).
거래 행은 50개 절단·복제 컬럼 strip (LLM 컨텍스트 보호 — 기존 정책 유지).
"""

from __future__ import annotations

import json
import threading
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .nodes.pipeline import PipelineResult, PipelineSpec

_TRADE_ROW_CAP = 50
DEFAULT_MAXLEN = 50  # 전역 50 — 캔버스별 별도 캡 없음 (스펙 §1)


@dataclass
class RunRecord:
    at: datetime
    run_id: str
    workspace: str | None  # 캔버스 키 — None=외부 호출(워크스페이스 미상)
    reference_time: date | None
    node_row_counts: dict[str, int]
    trade_summaries: list[dict[str, Any]] = field(default_factory=list)


def _to_json_line(rec: RunRecord) -> str:
    d = asdict(rec)
    d["at"] = rec.at.isoformat()
    d["reference_time"] = rec.reference_time.isoformat() if rec.reference_time else None
    return json.dumps(d, ensure_ascii=False)


def _from_json_line(line: str) -> RunRecord | None:
    try:
        d = json.loads(line)
        return RunRecord(
            at=datetime.fromisoformat(d["at"]),
            run_id=d["run_id"],
            workspace=d.get("workspace"),
            reference_time=(
                date.fromisoformat(d["reference_time"]) if d.get("reference_time") else None
            ),
            node_row_counts=d.get("node_row_counts") or {},
            trade_summaries=d.get("trade_summaries") or [],
        )
    except (ValueError, KeyError, TypeError):
        return None  # 손상 라인 관용 skip — store.py _read 패턴


class RunHistory:
    def __init__(self, maxlen: int = DEFAULT_MAXLEN, path: Path | None = None) -> None:
        self._records: deque[RunRecord] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._path = Path(path) if path is not None else None
        if self._path is not None:
            self._load_and_compact()

    def _load_and_compact(self) -> None:
        """시작 시 tail maxlen 로드 + 파일을 그 내용으로 rewrite(무한 증가 방지)."""
        assert self._path is not None
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except (FileNotFoundError, OSError):
            return
        loaded = [r for r in (_from_json_line(ln) for ln in lines) if r is not None]
        for rec in loaded[-self._records.maxlen:]:  # type: ignore[operator]
            self._records.append(rec)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            "".join(_to_json_line(r) + "\n" for r in self._records), encoding="utf-8"
        )
        tmp.replace(self._path)

    def record(
        self,
        spec: PipelineSpec,
        result: PipelineResult,
        workspace: str | None = None,
    ) -> RunRecord:
        trade_ids = [n.id for n in spec.nodes if n.type == "trade"]
        summaries = []
        _STRIP = frozenset({"metrics", "diagnostics", "ohlcv", "equity_curve", "capital_curve"})
        for node_id in trade_ids:
            rows = result.node_results.get(node_id, [])
            light = [
                {
                    k: v.isoformat() if isinstance(v, date) else v
                    for k, v in r.items()
                    if k not in _STRIP
                }
                for r in rows[:_TRADE_ROW_CAP]
            ]
            summaries.append({
                "node_id": node_id,
                "trade_count": len(rows),
                "metrics": (rows[0].get("metrics") if rows else None) or {},
                "diagnostics": (rows[0].get("diagnostics") if rows else None) or {},
                "trades": light,
            })
        at = datetime.now(timezone.utc)
        rec = RunRecord(
            at=at,
            run_id=at.strftime("%Y%m%dT%H%M%S%f"),
            workspace=workspace,
            reference_time=spec.reference_time,
            node_row_counts={nid: len(rows) for nid, rows in result.node_results.items()},
            trade_summaries=summaries,
        )
        with self._lock:
            self._records.append(rec)
            if self._path is not None:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as f:
                    f.write(_to_json_line(rec) + "\n")
        return rec

    def latest(self, index: int = 0) -> RunRecord | None:
        """전역 최신 — index=0이 가장 최근. 범위 밖이면 None."""
        with self._lock:
            if index < 0 or index >= len(self._records):
                return None
            return self._records[len(self._records) - 1 - index]

    def latest_for(self, workspace: str, index: int = 0) -> RunRecord | None:
        """해당 캔버스 키의 최신 — index=0이 가장 최근. 없으면 None."""
        if index < 0:
            return None
        with self._lock:
            matched = [r for r in reversed(self._records) if r.workspace == workspace]
        return matched[index] if index < len(matched) else None
```

- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_run_history.py -q` → PASS. 기존 4개도 그대로 통과해야 한다(시그니처 하위호환).
- [ ] **Step 5: main.py 영속 배선** — `main.py:75`를 변경:

```python
    app.state.run_history = RunHistory(path=cache_dir / "run_history.jsonl")
```

- [ ] **Step 6: 백엔드 게이트** → PASS
- [ ] **Step 7: 커밋** — `git commit -m "feat(run-history): 캔버스 키 바인딩 + run_id + JSONL 영속·tail compact"`

---

## Task 3: 파이프라인 실행 API에 workspace 전달

**Files:**
- Modify: `backend/src/swing_trader/api/pipeline.py:55-76` (POST) · `:97`·`:132-134` (WS)
- Test: `backend/tests/api/test_pipeline.py` (기존 패턴에 추가)

- [ ] **Step 1: 실패하는 테스트** — `tests/api/test_pipeline.py`에 추가. 기존 conftest의 client/fake data_source 픽스처를 그대로 사용한다(파일 상단의 기존 import·픽스처 확인 후 동형으로). 핵심 단언:

```python
def test_ws_run_records_workspace(client):
    """WS 첫 메시지의 workspace가 RunHistory에 바인딩된다."""
    spec = {
        "nodes": [{"id": "src", "type": "custom_tickers_source",
                   "params": {"tickers": ["005930"]}}],
        "edges": [],
    }
    with client.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": spec, "workspace": "user/gc"})
        while ws.receive_json()["type"] != "done":
            pass
    rec = client.app.state.run_history.latest(0)
    assert rec.workspace == "user/gc"


def test_post_run_records_workspace_query_param(client):
    spec = {
        "nodes": [{"id": "src", "type": "custom_tickers_source",
                   "params": {"tickers": ["005930"]}}],
        "edges": [],
    }
    res = client.post("/pipeline/run?workspace=draft", json=spec)
    assert res.status_code == 200
    assert client.app.state.run_history.latest(0).workspace == "draft"
```

주의: 기존 test_pipeline.py의 client 픽스처가 `app.state.run_history`를 세팅하지 않으면 픽스처에서 `c.app.state.run_history = RunHistory()`로 덮어쓴다(test_chat_api.py의 격리 패턴 동형).

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/api/test_pipeline.py -q` → 새 2개 FAIL (workspace가 None)

- [ ] **Step 3: 구현** — `api/pipeline.py`:

POST 시그니처(:56)에 쿼리 파라미터 추가 + record 변경:

```python
def run_pipeline(
    spec: PipelineSpec,
    workspace: str | None = None,
    data_source: DataSource = Depends(get_data_source),
    ...  # 나머지 기존 그대로
) -> PipelineResult:
    ...
    if run_history is not None:
        run_history.record(spec, result, workspace=workspace)
```

WS(:97 부근): 첫 메시지에서 workspace 추출 —

```python
    try:
        spec = PipelineSpec(**(first.get("spec") or {}))
    except ValidationError as e:
        ...
    run_workspace: str | None = first.get("workspace") or None
```

`run_in_thread` 안 record(:134):

```python
            if run_history is not None:
                run_history.record(spec, result, workspace=run_workspace)
```

- [ ] **Step 4: 통과 + 백엔드 게이트** → PASS
- [ ] **Step 5: 커밋** — `git commit -m "feat(pipeline-api): 실행 시 캔버스 키 수신 — RunHistory 바인딩 (POST 쿼리·WS 첫 메시지)"`

---

## Task 4: read_backtest_result 캔버스 바인딩 + fallback + 읽음 액션

**Files:**
- Modify: `backend/src/swing_trader/chat/tools.py` (`set_current_workspace`·`read_backtest_result`)
- Modify: `backend/src/swing_trader/chat/agent.py:213-235` (도구 스키마·설명)
- Test: `backend/tests/chat/test_tools.py`

- [ ] **Step 1: 실패하는 테스트** — `tests/chat/test_tools.py`에 추가 (conftest `svc` 픽스처 사용; RunHistory 채우기는 test_run_history.py의 `_spec_with_trade`/`_result` 헬퍼를 import하지 말고 svc의 `_run_history.record(...)`를 같은 형태 인라인으로 호출):

```python
from datetime import date

from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec


def _record_run(svc, workspace):
    spec = PipelineSpec.model_validate({
        "nodes": [
            {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
            {"id": "bt", "type": "trade", "params": {"mode": "백테스트"}},
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2024-03-31",
    })
    result = PipelineResult(
        node_results={"bt": [{"ticker": "005930", "return_pct": 0.05,
                              "metrics": {"total_return": 0.11}}]},
        terminal_node_ids=["bt"],
    )
    svc._run_history.record(spec, result, workspace=workspace)


def test_read_backtest_defaults_to_current_workspace(svc):
    _record_run(svc, "user/a")
    _record_run(svc, "draft")  # 전역 최신은 draft
    svc.set_current_workspace("user/a")
    out = svc.read_backtest_result()
    assert out["workspace"] == "user/a"
    assert out["run_id"]
    # 읽음 액션 발행 (스펙 §1 투명화)
    kinds = [a["kind"] for a in svc._test_actions]
    assert "backtest_result_read" in kinds


def test_read_backtest_explicit_workspace_overrides(svc):
    _record_run(svc, "user/a")
    _record_run(svc, "draft")
    svc.set_current_workspace("user/a")
    assert svc.read_backtest_result(workspace="draft")["workspace"] == "draft"


def test_read_backtest_no_run_for_workspace_returns_fallback(svc):
    _record_run(svc, "draft")
    svc.set_current_workspace("user/none")
    out = svc.read_backtest_result()
    assert out["no_run_for_workspace"] == "user/none"
    assert out["global_latest"]["workspace"] == "draft"
    # fallback은 에러가 아니고, 읽음 액션도 발행하지 않는다
    assert all(a["kind"] != "backtest_result_read" for a in svc._test_actions)


def test_read_backtest_no_runs_at_all_raises(svc):
    svc.set_current_workspace("user/a")
    import pytest
    with pytest.raises(ValueError):
        svc.read_backtest_result()


def test_read_backtest_without_context_uses_global_latest(svc):
    _record_run(svc, "user/a")
    out = svc.read_backtest_result()  # set_current_workspace 미호출
    assert out["workspace"] == "user/a"
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/chat/test_tools.py -q` → 신규 FAIL (`set_current_workspace` 없음)

- [ ] **Step 3: 구현** — `tools.py`:

`__init__` 끝에 `self._current_workspace: str | None = None` 추가. import에 `from .wskey import validate_workspace` 추가. `read_backtest_result`(:124-136) 교체 + 메서드 추가:

```python
    def set_current_workspace(self, workspace: str | None) -> None:
        """현재 대화 중인 캔버스 키 — 어댑터가 매 턴 설정 (전역 1턴 직렬화라 레이스 없음)."""
        self._current_workspace = workspace

    def read_backtest_result(self, run_index: int = 0, workspace: str | None = None) -> dict:
        """캔버스의 최근 백테스트 결과. 기본=현재 대화 캔버스, workspace로 명시 조회.

        해당 캔버스 기록이 없으면 에러 대신 fallback 안내 페이로드(no_run_for_workspace
        + global_latest)를 반환한다 — AI가 "직전 draft 런을 볼까요?"처럼 정직하게
        안내할 수 있게 (스펙 §1, draft→저장 직후 흐름).
        """
        if workspace is not None:
            validate_workspace(workspace)
        target = workspace or self._current_workspace
        if target is not None:
            rec = self._run_history.latest_for(target, run_index)
            if rec is None:
                g = self._run_history.latest(0)
                if g is None:
                    raise ValueError(
                        "실행 기록이 없다 — 사용자에게 캔버스에서 백테스트를 실행해 달라고 안내하라"
                    )
                return {
                    "no_run_for_workspace": target,
                    "global_latest": {
                        "workspace": g.workspace,
                        "at": g.at.isoformat(),
                        "run_id": g.run_id,
                    },
                    "hint": (
                        "이 캔버스에서 실행된 백테스트 기록이 없다. global_latest 런을 볼지 "
                        "사용자에게 물어보고, 원하면 workspace 인자로 조회하라."
                    ),
                }
        else:
            rec = self._run_history.latest(run_index)
            if rec is None:
                raise ValueError(
                    "실행 기록이 없다 — 사용자에게 캔버스에서 백테스트를 실행해 달라고 안내하라"
                )
        self._on_action({
            "kind": "backtest_result_read",
            "workspace": rec.workspace,
            "at": rec.at.isoformat(),
            "run_id": rec.run_id,
        })
        return {
            "workspace": rec.workspace,
            "run_id": rec.run_id,
            "at": rec.at.isoformat(),
            "reference_time": rec.reference_time.isoformat() if rec.reference_time else None,
            "node_row_counts": rec.node_row_counts,
            "trade_summaries": rec.trade_summaries,
        }
```

- [ ] **Step 4: agent.py 도구 스키마 갱신** (:214-235) — description과 input_schema 교체:

```python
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
```

- [ ] **Step 5: 통과 + 백엔드 게이트** — `test_tool_surface_is_exactly_six` 포함 전체 PASS
- [ ] **Step 6: 커밋** — `git commit -m "feat(chat-tools): read_backtest_result 캔버스 바인딩·fallback 안내·읽음 액션"`

---

## Task 5: 설정 — `chat_turn_timeout_sec` 키 + API 노출

**Files:**
- Modify: `backend/src/swing_trader/settings.py` · `backend/src/swing_trader/api/settings.py`
- Test: `backend/tests/api/test_settings_api.py`

- [ ] **Step 1: 실패하는 테스트** — `tests/api/test_settings_api.py`에 추가 (기존 client 픽스처 동형 사용):

```python
def test_get_includes_chat_turn_timeout_default(client):
    s = client.get("/settings").json()
    assert s["chat_turn_timeout_sec"] == 600


def test_put_chat_turn_timeout_persists(client):
    res = client.put("/settings", json={"chat_turn_timeout_sec": 120})
    assert res.status_code == 200 and res.json()["chat_turn_timeout_sec"] == 120
    assert client.get("/settings").json()["chat_turn_timeout_sec"] == 120


def test_put_chat_turn_timeout_rejects_out_of_range(client):
    assert client.put("/settings", json={"chat_turn_timeout_sec": 5}).status_code == 422
```

- [ ] **Step 2: 실패 확인** → KeyError/422 불일치 FAIL

- [ ] **Step 3: 구현** — `settings.py`에 상수 추가:

```python
# AI 패널 턴 타임아웃 기본(초) — hang 시 세션 lock 영구 점유 방지. 설정 모달에서 조절.
DEFAULT_CHAT_TURN_TIMEOUT_SEC = 600
```

`api/settings.py` — import에 `DEFAULT_CHAT_TURN_TIMEOUT_SEC` 추가, 키 상수 `_KEY_TURN_TIMEOUT = "chat_turn_timeout_sec"`, 모델·핸들러 확장:

```python
class SettingsState(BaseModel):
    max_inflight: int
    chat_model: str
    chat_turn_timeout_sec: int


class SettingsPatch(BaseModel):
    max_inflight: StrictInt = Field(default=None, ge=1)  # type: ignore[assignment]
    chat_model: str | None = None
    # 30초 미만은 정상 턴도 끊는다 — 하한 30, 상한 1시간
    chat_turn_timeout_sec: StrictInt = Field(default=None, ge=30, le=3600)  # type: ignore[assignment]
```

GET/PUT에 각각 추가:

```python
        chat_turn_timeout_sec=store.get(_KEY_TURN_TIMEOUT, DEFAULT_CHAT_TURN_TIMEOUT_SEC),
```

```python
    if patch.chat_turn_timeout_sec is not None:
        store.set(_KEY_TURN_TIMEOUT, patch.chat_turn_timeout_sec)
```

모듈 docstring의 "chat_model 변경은 다음 백엔드 재시작 시 반영" 문구를 "chat_model·chat_turn_timeout_sec은 어댑터가 매 턴 재조회 — 즉시 반영"으로 갱신(실반영은 Task 7).

- [ ] **Step 4: 통과 + 백엔드 게이트** → PASS
- [ ] **Step 5: 커밋** — `git commit -m "feat(settings): chat_turn_timeout_sec 키·API 노출 (기본 600, 30~3600)"`

---

## Task 6: ChatSessionManager 캔버스별 스레드

**Files:**
- Modify: `backend/src/swing_trader/chat/session.py` (전면 개편)
- Test: `backend/tests/chat/test_session.py` (기존 FakeAdapter 시그니처 갱신 + 신규)

주의: 이 태스크 완료 시점에 실어댑터(ClaudeAgentAdapter)는 아직 구 시그니처라 **라이브는 Task 7까지 일시 불일치** — pytest는 fake 기반이라 그린 유지.

- [ ] **Step 1: 테스트 갱신+추가** — `test_session.py`의 FakeAdapter를 새 Protocol로:

```python
class FakeAdapter:
    def __init__(self, scripts: list[list[ChatEvent]]):
        self._scripts = scripts
        self.received: list[str] = []
        self.workspaces: list[str] = []
        self.reset_keys: list[str] = []

    async def send(self, text: str, *, workspace: str):
        self.received.append(text)
        self.workspaces.append(workspace)
        for ev in self._scripts.pop(0):
            yield ev

    async def reset(self, workspace: str) -> None:
        self.reset_keys.append(workspace)
```

기존 테스트 호출 갱신 규칙:
- `mgr.send("x")` → `mgr.send("x", context={"workspace": "draft"})` (또는 context 생략 — 생략 시 draft로 동작해야 함, 아래 신규 테스트가 고정)
- `mgr.history()` → `mgr.history("draft")`
- `asyncio.run(mgr.reset())` → `asyncio.run(mgr.reset("draft"))`
- `test_reset_archives_log_and_resets_adapter`의 단언: `adapter.reset_count == 1` → `adapter.reset_keys == ["draft"]`, 아카이브 glob 경로는 `tmp_path / "draft" / "archive"`
- `test_history_skips_corrupt_lines`의 로그 경로: `tmp_path / "draft" / "messages.jsonl"`

신규 테스트 추가:

```python
def test_threads_are_isolated_per_workspace(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("hi-a", context={"workspace": "user/a"})))
    asyncio.run(_drain(mgr.send("hi-b", context={"workspace": "user/b"})))
    assert [e["text"] for e in mgr.history("user/a")] == ["hi-a", "a"]
    assert [e["text"] for e in mgr.history("user/b")] == ["hi-b", "b"]
    assert adapter.workspaces == ["user/a", "user/b"]


def test_missing_workspace_defaults_to_draft(tmp_path):
    adapter = FakeAdapter([_events("ok")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("hello")))  # context 없음
    assert adapter.workspaces == ["draft"]
    assert len(mgr.history("draft")) == 2


def test_invalid_workspace_yields_error_event(tmp_path):
    mgr = ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi", context={"workspace": "etc/../x"})))
    assert out[-1].type == "error"


def test_reset_scopes_to_one_workspace(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x", context={"workspace": "user/a"})))
    asyncio.run(_drain(mgr.send("y", context={"workspace": "user/b"})))
    asyncio.run(mgr.reset("user/a"))
    assert mgr.history("user/a") == []
    assert len(mgr.history("user/b")) == 2
    assert adapter.reset_keys == ["user/a"]


def test_legacy_root_log_is_archived_on_init(tmp_path):
    (tmp_path / "messages.jsonl").write_text('{"role":"user","text":"old"}\n', encoding="utf-8")
    ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    assert not (tmp_path / "messages.jsonl").exists()
    assert len(list((tmp_path / "archive").glob("legacy-*.jsonl"))) == 1
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/chat/test_session.py -q` → FAIL 다수

- [ ] **Step 3: 구현** — `session.py` 교체:

```python
"""ChatSessionManager — 캔버스 키별 대화 스레드 + 전역 1턴 직렬화 (스펙 2026-06-12 §2).

스레드별 로그: ``{log_dir}/{dir_key}/messages.jsonl``(append), 아카이브는
``{log_dir}/{dir_key}/archive/``. 동시 턴은 전역 asyncio.Lock 1개 — 1인 도구.
어댑터(AgentAdapter)는 주입 — 실 구현 agent.py, 테스트는 fake (ADR 0009 격리).

Lock 해제 보장: ``send``는 async generator — 소비자 ``aclose()`` 시 GeneratorExit
경로에서도 try/finally로 lock 해제 (기존 설계 유지).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .events import ChatEvent
from .wskey import DRAFT, dir_key, validate_workspace


class AgentAdapter(Protocol):
    def send(self, text: str, *, workspace: str) -> AsyncIterator[ChatEvent]: ...
    async def reset(self, workspace: str) -> None: ...


class ChatSessionManager:
    def __init__(self, adapter: AgentAdapter, *, log_dir: Path) -> None:
        self._adapter = adapter
        self._log_dir = Path(log_dir)
        self._lock = asyncio.Lock()
        self._migrate_legacy_root_log()

    def _migrate_legacy_root_log(self) -> None:
        """1회 마이그레이션 — 캔버스 스코프 이전의 전역 로그를 아카이브로 이동.

        어느 캔버스 대화인지 확정 불가라 특정 키로 옮기지 않는다 (스펙 §2).
        """
        legacy = self._log_dir / "messages.jsonl"
        if not legacy.exists():
            return
        archive = self._log_dir / "archive"
        archive.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        try:
            legacy.rename(archive / f"legacy-{ts}.jsonl")
        except OSError:
            pass  # 이동 실패는 치명 아님 — 다음 기동에서 재시도

    def _thread_dir(self, workspace: str) -> Path:
        return self._log_dir / dir_key(workspace)

    def _log_path(self, workspace: str) -> Path:
        return self._thread_dir(workspace) / "messages.jsonl"

    async def send(
        self, text: str, context: dict[str, Any] | None = None
    ) -> AsyncIterator[ChatEvent]:
        workspace = (context or {}).get("workspace") or DRAFT
        try:
            validate_workspace(workspace)
        except ValueError as e:
            yield ChatEvent(type="error", message=str(e))
            return
        await self._lock.acquire()
        try:
            self._append(workspace, {"role": "user", "text": text})
            prompt = f"[현재 캔버스: {workspace}]\n{text}"
            collected_text: list[str] = []
            actions: list[dict] = []
            try:
                async for ev in self._adapter.send(prompt, workspace=workspace):
                    if ev.type == "assistant_text" and ev.text:
                        collected_text.append(ev.text)
                    if ev.type == "action" and ev.action:
                        actions.append(ev.action)
                    yield ev
            except Exception as e:  # noqa: BLE001 — 어댑터 장애를 채팅 에러로 변환
                yield ChatEvent(type="error", message=str(e))
            finally:
                if collected_text or actions:
                    self._append(workspace, {"role": "assistant",
                                             "text": "\n".join(collected_text),
                                             "actions": actions})
        finally:
            self._lock.release()

    def history(self, workspace: str, limit: int = 200) -> list[dict]:
        validate_workspace(workspace)
        path = self._log_path(workspace)
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        result = []
        for line in lines[-limit:]:
            try:
                result.append(json.loads(line))
            except ValueError:
                pass  # 손상 라인 관용 skip
        return result

    async def reset(self, workspace: str) -> None:
        """해당 캔버스 스레드만 아카이브 + 어댑터 세션 초기화. 진행 중 턴 완료 대기."""
        validate_workspace(workspace)
        async with self._lock:
            await self._adapter.reset(workspace)
            path = self._log_path(workspace)
            if path.exists():
                archive = self._thread_dir(workspace) / "archive"
                archive.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
                path.rename(archive / f"messages-{ts}.jsonl")

    def _append(self, workspace: str, entry: dict) -> None:
        d = self._thread_dir(workspace)
        d.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now(timezone.utc).isoformat(), **entry}
        with self._log_path(workspace).open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
```

참고: 기존 `[현재 캔버스: X]` prefix는 context 유무 분기였으나 이제 workspace가 항상 있으므로 무조건 prefix(draft 포함 — 모델이 draft 컨텍스트도 인지).

- [ ] **Step 4: 통과 확인** — `uv run pytest tests/chat/test_session.py -q` → PASS. 이 시점에 `tests/api/test_chat_api.py`가 깨질 수 있다(FakeAdapter 시그니처·history/reset 시그니처) — Task 8에서 함께 갱신하므로 **이 태스크에서는 test_chat_api.py의 FakeAdapter들·호출만 새 시그니처로 맞춰 그린 복구** (history/reset API 라우트는 아직 구 시그니처 호출이라 `manager.history()` 호출부가 TypeError → 라우트도 최소 수정 필요하면 Task 8을 앞당기지 말고 여기서 라우트의 `manager.history()`→`manager.history("draft")`, `manager.reset()`→`manager.reset("draft")` 임시 고정으로 그린 유지).
- [ ] **Step 5: 백엔드 게이트** → PASS
- [ ] **Step 6: 커밋** — `git commit -m "feat(chat-session): 캔버스 키별 대화 스레드 — 로그/아카이브 분리·draft 기본·legacy 마이그레이션"`

---

## Task 7: ClaudeAgentAdapter — 키별 SDK 세션 + 설정 핫 반영

**Files:**
- Modify: `backend/src/swing_trader/chat/agent.py`
- Modify: `backend/src/swing_trader/main.py:80-98`
- Test: `backend/tests/chat/test_agent_options.py`

- [ ] **Step 1: 기존 테스트 확인** — `tests/chat/test_agent_options.py`를 읽고 어댑터 생성 호출(`model=` 인자)을 새 시그니처로 갱신할 목록 파악.

- [ ] **Step 2: 실패하는 테스트 추가**:

```python
# test_agent_options.py에 추가 (기존 import에 맞춰 조정)
from swing_trader.settings import SettingsStore


def _mk_adapter(tmp_path, **settings_values):
    store = SettingsStore(tmp_path / "settings.json")
    for k, v in settings_values.items():
        store.set(k, v)
    from swing_trader.chat.agent import ClaudeAgentAdapter
    from swing_trader.chat.tools import ChatToolService
    from swing_trader.chat.snapshots import WorkspaceSnapshotStore
    from swing_trader.run_history import RunHistory
    from swing_trader.workspaces import WorkspaceStore
    tools = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
    )
    return ClaudeAgentAdapter(tools, settings=store, state_dir=tmp_path / "chat"), store


def test_model_is_read_per_turn_from_settings(tmp_path):
    adapter, store = _mk_adapter(tmp_path, chat_model="claude-sonnet-4-6")
    assert adapter._build_options("draft").model == "claude-sonnet-4-6"
    store.set("chat_model", "claude-haiku-4-5-20251001")  # 핫 변경
    assert adapter._build_options("draft").model == "claude-haiku-4-5-20251001"


def test_turn_timeout_is_read_from_settings(tmp_path):
    adapter, store = _mk_adapter(tmp_path)
    assert adapter._turn_timeout() == 600.0
    store.set("chat_turn_timeout_sec", 120)
    assert adapter._turn_timeout() == 120.0


def test_session_files_are_per_workspace(tmp_path):
    adapter, _ = _mk_adapter(tmp_path)
    adapter._save_session_id("user/a", "sid-a")
    adapter._save_session_id("draft", "sid-d")
    assert adapter._load_session_id("user/a") == "sid-a"
    assert adapter._load_session_id("draft") == "sid-d"
    assert adapter._load_session_id("user/none") is None
    assert adapter._build_options("user/a").resume == "sid-a"


def test_reset_clears_only_target_workspace_session(tmp_path):
    import asyncio
    adapter, _ = _mk_adapter(tmp_path)
    adapter._save_session_id("user/a", "sid-a")
    adapter._save_session_id("user/b", "sid-b")
    asyncio.run(adapter.reset("user/a"))
    assert adapter._load_session_id("user/a") is None
    assert adapter._load_session_id("user/b") == "sid-b"


def test_send_sets_current_workspace_on_tools(tmp_path):
    """send가 SDK 호출 전 tools에 현재 캔버스를 바인딩한다 (read_backtest 기본값의 실체)."""
    adapter, _ = _mk_adapter(tmp_path)
    captured = {}
    adapter._tools.set_current_workspace = lambda ws: captured.setdefault("ws", ws)

    async def consume_one():
        agen = adapter.send("hi", workspace="user/a")
        # SDK 실연결 전에 set_current_workspace가 일어나는지만 본다 — 첫 이벤트
        # 대기 없이 즉시 종료 (실 SDK 호출은 라이브 검증 몫)
        await agen.aclose()

    import asyncio
    asyncio.run(consume_one())
    assert captured["ws"] == "user/a"
```

주의: 마지막 테스트는 `send()` 본문 시작부(제너레이터 진입 전엔 코드 미실행)라 `aclose()`만으로는 본문이 안 돈다 — `set_current_workspace`를 `send` 진입 즉시(produce 태스크 생성 전, 제너레이터 첫 await 전)에 두려면 **`send`를 비-제너레이터 부분과 분리**해야 한다. 단순화: `set_current_workspace` 호출을 produce() 첫 줄에 두고, 테스트는 `__anext__()` 1회 호출 방식으로:

```python
    async def consume_one():
        agen = adapter.send("hi", workspace="user/a")
        try:
            await asyncio.wait_for(agen.__anext__(), timeout=2)
        except Exception:
            pass  # SDK 미설치/미인증 환경 — set_current_workspace만 검증
        finally:
            await agen.aclose()
```

(produce 첫 줄이 동기 호출이라 timeout 전에 captured는 채워진다. CI에 SDK가 있으면 실 이벤트가 올 수도 있으나 단언은 captured만.)

- [ ] **Step 3: 실패 확인** → FAIL (`settings` 키워드 없음 등)

- [ ] **Step 4: 구현** — `agent.py` 변경 (전체 구조 유지, 차이만):

import 추가:

```python
from ..settings import DEFAULT_CHAT_MODEL, DEFAULT_CHAT_TURN_TIMEOUT_SEC, SettingsStore
from .wskey import dir_key
```

모듈 상수 `_TURN_TIMEOUT_SEC = 600` 삭제 (settings로 이동).

`__init__` 시그니처·세션 경로 변경:

```python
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
        (self._state_dir / _SESSION_FILE).unlink(missing_ok=True)
        # SDK env 옵션은 병합이라 무효 — 프로세스 환경에서 제거 (ADR 0010 가드)
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self._tools._on_action = self._collect_action
        self._mcp_server = self._build_mcp_server()

    def _model(self) -> str:
        """매 턴 settings 재조회 — chat_model 핫 반영 (스펙 §4)."""
        return self._settings.get("chat_model", DEFAULT_CHAT_MODEL)

    def _turn_timeout(self) -> float:
        return float(self._settings.get("chat_turn_timeout_sec", DEFAULT_CHAT_TURN_TIMEOUT_SEC))

    def _session_path(self, workspace: str) -> Path:
        return self._state_dir / dir_key(workspace) / _SESSION_FILE
```

`_load_session_id`/`_save_session_id`를 workspace 인자형으로:

```python
    def _load_session_id(self, workspace: str) -> str | None:
        try:
            data = json.loads(self._session_path(workspace).read_text(encoding="utf-8"))
            return data.get("session_id")
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

    def _save_session_id(self, workspace: str, session_id: str) -> None:
        p = self._session_path(workspace)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"session_id": session_id}, ensure_ascii=False),
                     encoding="utf-8")
```

`_build_options(self, workspace: str)` — `model=self._model()`, `resume=self._load_session_id(workspace)`로 변경 (나머지 옵션 전부 기존 그대로 — **가드 3종 불변**).

`send` 시그니처·본문:

```python
    async def send(self, text: str, *, workspace: str) -> AsyncIterator[ChatEvent]:
```

produce() 내부 변경점만:

```python
        async def produce() -> None:
            self._pending_actions.clear()
            # 도구 기본 캔버스 바인딩 — 전역 1턴 직렬화라 레이스 없음 (스펙 §2)
            self._tools.set_current_workspace(workspace)
            timeout_sec = self._turn_timeout()
            try:
                async with asyncio.timeout(timeout_sec):
                    options = self._build_options(workspace)
                    ...
                            elif isinstance(msg, ResultMessage):
                                if msg.session_id:
                                    self._save_session_id(workspace, msg.session_id)
                    ...
            except (asyncio.TimeoutError, TimeoutError):
                ...
                queue.put_nowait(
                    ChatEvent(
                        type="error",
                        message=f"응답 시간 초과({int(timeout_sec)}초) — 다시 시도해 주세요",
                    )
                )
```

`reset`:

```python
    async def reset(self, workspace: str) -> None:
        """해당 캔버스의 SDK 세션만 초기화 — 다음 send에서 새 세션 시작."""
        try:
            self._session_path(workspace).unlink(missing_ok=True)
        except OSError:
            pass
        self._pending_actions.clear()
```

모듈 docstring의 "턴 타임아웃 600초"·"agent_session.json 영속" 서술을 "타임아웃·모델은 settings 매 턴 재조회, 세션 파일은 캔버스 키별"로 갱신.

- [ ] **Step 5: main.py 배선 변경** (:93-97):

```python
    chat_adapter = ClaudeAgentAdapter(
        chat_tools,
        settings=app.state.settings,
        state_dir=cache_dir / "chat",
    )
```

주석(:80-82)의 "모델 변경은 다음 재시작 시 반영" → "모델·턴 타임아웃은 settings 매 턴 재조회(핫 반영)"로 갱신.

- [ ] **Step 6: 통과 + 백엔드 게이트** → PASS (가드 테스트 포함)
- [ ] **Step 7: 커밋** — `git commit -m "feat(chat-agent): 캔버스 키별 SDK resume 세션 + chat_model/타임아웃 핫 반영"`

---

## Task 8: /ws/chat dual-pump 중단 + workspace echo + history/reset 파라미터

**Files:**
- Modify: `backend/src/swing_trader/api/chat.py`
- Test: `backend/tests/api/test_chat_api.py`

- [ ] **Step 1: 테스트 갱신+추가** — 기존 FakeAdapter들을 Task 6 시그니처(`send(self, text, *, workspace)` / `reset(self, workspace)`)로 통일. history/reset 호출 갱신:

```python
def test_history_and_reset(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "hi", "context": {"workspace": "user/mine"}})
        while ws.receive_json()["type"] != "done":
            pass
    hist = client.get("/chat/history", params={"workspace": "user/mine"}).json()
    assert len(hist) == 2
    client.post("/chat/reset", json={"workspace": "user/mine"})
    assert client.get("/chat/history", params={"workspace": "user/mine"}).json() == []
```

신규 테스트:

```python
def test_events_echo_workspace(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "안녕", "context": {"workspace": "user/mine"}})
        e1 = ws.receive_json()
        assert e1["workspace"] == "user/mine"
        while ws.receive_json()["type"] != "done":
            pass


def test_history_rejects_invalid_workspace(client):
    assert client.get("/chat/history", params={"workspace": "etc/x"}).status_code == 422
    assert client.post("/chat/reset", json={"workspace": "../evil"}).status_code == 422


class SlowAdapter:
    """cancel 검증용 — 이벤트 사이에 대기."""

    def __init__(self):
        self.cancelled = False

    async def send(self, text, *, workspace):
        import asyncio
        from swing_trader.chat.events import ChatEvent
        try:
            yield ChatEvent(type="assistant_text", text="chunk1")
            await asyncio.sleep(30)  # cancel이 오면 여기서 GeneratorExit
            yield ChatEvent(type="assistant_text", text="chunk2")
        except GeneratorExit:
            self.cancelled = True
            raise

    async def reset(self, workspace): ...


def test_ws_cancel_mid_turn_stops_and_allows_next_turn(tmp_path):
    from swing_trader.chat.session import ChatSessionManager
    adapter = SlowAdapter()
    manager = ChatSessionManager(adapter, log_dir=tmp_path / "chat")
    with TestClient(app) as c:
        c.app.state.chat_manager = manager
        try:
            with c.websocket_connect("/ws/chat") as ws:
                ws.send_json({"text": "긴 작업", "context": {"workspace": "draft"}})
                assert ws.receive_json()["type"] == "assistant_text"
                ws.send_json({"type": "cancel"})
                # cancelled 이벤트 수신 (그 전에 도착한 이벤트는 스킵)
                while True:
                    ev = ws.receive_json()
                    if ev["type"] == "cancelled":
                        break
                assert adapter.cancelled
        finally:
            if hasattr(app.state, "chat_manager"):
                delattr(app.state, "chat_manager")
```

- [ ] **Step 2: 실패 확인** → FAIL (history 시그니처·cancel 미지원)

- [ ] **Step 3: 구현** — `api/chat.py` 교체:

```python
"""AI 패널 API — 채팅 WS(dual-pump cancel) + 히스토리/리셋/스냅샷 복원 (스펙 2026-06-12).

WS 프로토콜:
  클라 → 서버: {"text": str, "context": {"workspace": "<캔버스 키>"}}  (연결당 여러 턴)
  클라 → 서버: 턴 진행 중 {"type": "cancel"} — 즉시 중단 (어댑터 취소 배관 연결)
  서버 → 클라: ChatEvent JSON(+workspace echo) 연속 → done | error | cancelled
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..chat.wskey import DRAFT, validate_workspace
from ..dependencies import get_chat_manager, get_snapshots, get_workspaces
from .workspaces import validate_name, validate_namespace

logger = logging.getLogger(__name__)
router = APIRouter()


def _validated(workspace: str) -> str:
    try:
        validate_workspace(workspace)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return workspace


@router.get("/chat/history")
def chat_history(
    workspace: str = Query(default=DRAFT),
    manager=Depends(get_chat_manager),
) -> list[dict]:
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    return manager.history(_validated(workspace))


class ResetBody(BaseModel):
    workspace: str = DRAFT


@router.post("/chat/reset")
async def chat_reset(
    body: ResetBody | None = None,
    manager=Depends(get_chat_manager),
) -> dict:
    """해당 캔버스 스레드만 초기화. in-flight 턴 완료까지 블록(중단은 WS cancel)."""
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    workspace = _validated((body or ResetBody()).workspace)
    await manager.reset(workspace)
    return {"ok": True}


class RestoreBody(BaseModel):
    namespace: str
    name: str


@router.post("/chat/restore-snapshot")
def restore_snapshot(
    body: RestoreBody,
    snapshots=Depends(get_snapshots),
    store=Depends(get_workspaces),
) -> dict:
    validate_namespace(body.namespace)
    validate_name(body.name)
    if snapshots is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    if not snapshots.restore(body.namespace, body.name, store):
        raise HTTPException(status_code=404, detail="복원할 스냅샷이 없습니다")
    return {"ok": True}


@router.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    manager = getattr(websocket.app.state, "chat_manager", None)
    if manager is None:
        await websocket.close(code=1013)  # Try Again Later
        return
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive_json()
            if not isinstance(incoming, dict) or incoming.get("type") == "cancel":
                continue  # 턴 밖 cancel·이물 무시
            text = (incoming.get("text") or "").strip()
            if not text:
                continue
            context = incoming.get("context") or {}
            workspace = context.get("workspace") or DRAFT
            cancelled = await _pump_turn(websocket, manager, text, context, workspace)
            if cancelled:
                await websocket.send_json({"type": "cancelled", "workspace": workspace})
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("chat ws failed")
        try:
            await websocket.close()
        except RuntimeError:
            pass


async def _pump_turn(
    websocket: WebSocket, manager, text: str, context: dict, workspace: str
) -> bool:
    """한 턴 dual-pump — 이벤트 송신과 cancel 수신을 동시 진행.

    반환: 사용자가 cancel로 중단했으면 True. aclosing이 제너레이터를 닫으면
    세션 finally(부분 로그 저장·lock 해제)→어댑터 produce 취소→SDK 정리로 이어진다
    (기존 취소 배관 — agent.py send finally).
    """
    cancelled = False
    async with aclosing(manager.send(text, context=context)) as agen:
        agen_it = agen.__aiter__()
        next_ev = asyncio.ensure_future(anext(agen_it))
        recv = asyncio.ensure_future(websocket.receive_json())
        try:
            while True:
                done, _ = await asyncio.wait(
                    {next_ev, recv}, return_when=asyncio.FIRST_COMPLETED
                )
                if recv in done:
                    msg = recv.result()  # WebSocketDisconnect는 상위로 전파
                    if isinstance(msg, dict) and msg.get("type") == "cancel":
                        cancelled = True
                        break
                    recv = asyncio.ensure_future(websocket.receive_json())
                if next_ev in done:
                    try:
                        ev = next_ev.result()
                    except StopAsyncIteration:
                        break
                    await websocket.send_json(
                        {**ev.model_dump(exclude_none=True), "workspace": workspace}
                    )
                    next_ev = asyncio.ensure_future(anext(agen_it))
        finally:
            for t in (next_ev, recv):
                if not t.done():
                    t.cancel()
            # cancel()된 태스크 예외 전파 차단
            await asyncio.gather(next_ev, recv, return_exceptions=True)
    return cancelled
```

- [ ] **Step 4: 통과 + 백엔드 게이트** → PASS (Task 6의 임시 `history("draft")` 고정도 이 교체로 해소)
- [ ] **Step 5: 커밋** — `git commit -m "feat(chat-api): 턴 중 cancel dual-pump + 이벤트 workspace echo + 스레드별 history/reset"`

---

## Task 9: cache-coverage API

**Files:**
- Modify: `backend/src/swing_trader/data_sources/cached.py` (`ohlcv_coverage` 추가)
- Modify: `backend/src/swing_trader/api/pipeline.py` (엔드포인트 추가)
- Test: `backend/tests/data_sources/test_cached.py` · `backend/tests/api/test_pipeline.py`

- [ ] **Step 1: 실패하는 테스트** — `test_cached.py`에 추가 (기존 fake base/tmp 캐시 픽스처 패턴 확인 후 동형):

```python
def test_ohlcv_coverage_counts_missing(tmp_path):
    from datetime import date
    from swing_trader.data_sources.cached import CachedDataSource

    class _NoCallBase:  # coverage는 base 호출 0
        def __getattr__(self, name):
            raise AssertionError(f"base.{name} 호출되면 안 됨")

    src = CachedDataSource.__new__(CachedDataSource)  # __init__ 우회 없이 정상 생성:
    src = CachedDataSource(base=_NoCallBase(), cache_dir=tmp_path)
    # ticker A만 메타 작성 (2024-01-01~2024-12-31 풀커버)
    src._write_meta(src._ohlcv_dir / "A.parquet", date(2024, 1, 1), date(2024, 12, 31))
    cov = src.ohlcv_coverage(["A", "B"], date(2024, 3, 1), date(2024, 3, 31))
    assert cov == {"total": 2, "missing": 1}
    # 부분 커버는 miss (단일 interval 풀커버 규칙 동일)
    cov2 = src.ohlcv_coverage(["A"], date(2023, 12, 1), date(2024, 3, 31))
    assert cov2 == {"total": 1, "missing": 1}
```

(`CachedDataSource(base=...)`에서 base는 메서드 호출이 없어야 한다 — `_NoCallBase` 인스턴스로 충분. `DataSource` 추상이면 duck-typing 허용 여부를 기존 test_cached.py의 fake 패턴에 맞춘다.)

`tests/api/test_pipeline.py`에 추가:

```python
def test_cache_coverage_endpoint_custom_tickers(client, tmp_path):
    spec = {
        "nodes": [
            {"id": "src", "type": "custom_tickers_source",
             "params": {"tickers": ["005930", "000660"]}},
            {"id": "bt", "type": "trade",
             "params": {"mode": "백테스트", "start_date": "2024-01-01",
                        "end_date": "2024-03-31", "max_positions": 5,
                        "stop_loss_pct": 0.05}},
        ],
        "edges": [{"source": "src", "target": "bt"}],
    }
    res = client.post("/pipeline/cache-coverage", json=spec)
    assert res.status_code == 200
    body = res.json()
    assert body["checkable"] is True
    assert body["total"] == 2  # fake/빈 캐시 환경 — missing은 환경 의존이라 total만 고정


def test_cache_coverage_not_checkable_without_backtest_trade(client):
    spec = {"nodes": [{"id": "src", "type": "custom_tickers_source",
                       "params": {"tickers": ["005930"]}}], "edges": []}
    res = client.post("/pipeline/cache-coverage", json=spec)
    assert res.json()["checkable"] is False
```

주의: client 픽스처의 data_source가 CachedDataSource가 아니면(`ohlcv_coverage` 없음) checkable=False가 된다 — 첫 테스트에서 픽스처의 data_source를 `CachedDataSource(base=<기존 fake>, cache_dir=tmp_path)`로 감싸 덮어쓴다(기존 conftest 패턴 따라 `c.app.state.data_source = ...`).

- [ ] **Step 2: 실패 확인** → FAIL

- [ ] **Step 3: 구현** — `cached.py`의 `get_index_ohlcv` 아래에 추가:

```python
    def ohlcv_coverage(self, tickers: list[str], start: date, end: date) -> dict:
        """[start, end]를 풀커버하는 캐시가 없는 ticker 수 — 실행 전 사전 점검용.

        hit 판정은 ``_read_cache_slice``와 동일 규칙(단일 fetched interval 풀 포함).
        로컬 메타 JSON 검사만 — KIS 호출 0 (스펙 2026-06-12 §5).
        """
        missing = 0
        with self._io_lock:
            for t in tickers:
                ivs = self._read_meta(self._ohlcv_dir / f"{t}.parquet")
                if ivs is None or not _covered_by_single_interval(ivs, start, end):
                    missing += 1
        return {"total": len(tickers), "missing": missing}
```

`api/pipeline.py`에 추가 (import에 `from datetime import date as _date` 대신 모듈에 이미 `import datetime` 있음 — `datetime.date.fromisoformat` 사용):

```python
@router.post("/pipeline/cache-coverage")
def cache_coverage(
    spec: PipelineSpec,
    data_source: DataSource = Depends(get_data_source),
) -> dict[str, Any]:
    """실행 전 OHLCV 캐시 커버리지 사전 점검 (스펙 2026-06-12 §5).

    백테스트 trade 노드의 [start_date, end_date]와 소스 종목으로 미캐시 수를
    센다. 점검 불가(소스 미지원·기간 없음·coverage 미지원 data_source)는
    checkable=False — 프론트는 경고 없이 진행.
    """
    cov_fn = getattr(data_source, "ohlcv_coverage", None)
    periods: list[tuple[datetime.date, datetime.date]] = []
    for n in spec.nodes:
        p = n.params or {}
        if n.type == "trade" and p.get("mode", "백테스트") == "백테스트" \
                and p.get("start_date") and p.get("end_date"):
            periods.append((
                datetime.date.fromisoformat(str(p["start_date"])),
                datetime.date.fromisoformat(str(p["end_date"])),
            ))
    if cov_fn is None or not periods:
        return {"checkable": False, "total": 0, "missing": 0}
    start = min(s for s, _ in periods)
    end = max(e for _, e in periods)
    tickers: set[str] = set()
    checkable = True
    for n in spec.nodes:
        p = n.params or {}
        if n.type == "custom_tickers_source":
            tickers.update(str(t) for t in (p.get("tickers") or []))
        elif n.type == "all_market_source":
            df = data_source.get_all_tickers(
                include_kosdaq=bool(p.get("include_kosdaq", False))
            )
            tickers.update(df["ticker"].astype(str).tolist())
        elif n.type in ("watchlist_source", "positions_source"):
            continue  # 엔진 주입 소스 — 발굴 경로 소스가 위에서 집계됨
        elif n.type.endswith("_source"):
            checkable = False  # 미지원 소스 — 근사 불가 표시
    if not tickers:
        return {"checkable": False, "total": 0, "missing": 0}
    cov = cov_fn(sorted(tickers), start, end)
    return {"checkable": checkable, **cov}
```

(`Any`는 파일 상단 `from typing import Any` 기존재.)

- [ ] **Step 4: 통과 + 백엔드 게이트** → PASS
- [ ] **Step 5: 커밋** — `git commit -m "feat(pipeline-api): cache-coverage 사전 점검 — 미캐시 종목 수 (로컬 메타 검사, KIS 0콜)"`

---

## Task 10: KIS 미캐시 실호출 진행 label 명확화

**Files:**
- Modify: `backend/src/swing_trader/data_sources/kis/source.py:163,178,290`

배경: CachedDataSource가 디스크 미스 종목만 base(KIS)로 넘기고, KIS 소스 루프가 이미 `report_progress(i, total, label=...)`를 쏜다 — **total이 곧 미캐시 수**다. label만 "실호출"임을 드러내면 스펙 §5의 "miss 노출"이 완성된다(헤더 진행률에 "KIS 실호출(OHLCV) · n/m 종목" 표시).

- [ ] **Step 1: 기존 label 단언 테스트 확인** — `grep -rn '"OHLCV"' backend/tests/` · `grep -rn '"수급"' backend/tests/` 로 label을 단언하는 테스트를 찾고 함께 갱신한다.
- [ ] **Step 2: 변경** — :163·:178의 `label="OHLCV"` → `label="KIS 실호출(OHLCV)"`, :290의 `label="수급"` → `label="KIS 실호출(수급)"`.
- [ ] **Step 3: 백엔드 게이트** → PASS
- [ ] **Step 4: 커밋** — `git commit -m "feat(kis): 진행 label에 'KIS 실호출' 명시 — 미캐시 fetch임을 사용자가 인지 (이슈 02)"`

---

## Task 11: 프론트 chat.ts — 프로토콜 v2 + 스레드 라우팅 순수 함수

**Files:**
- Modify: `frontend/src/chat.ts`
- Test: `frontend/src/chat.test.ts`

- [ ] **Step 1: 실패하는 테스트** — `chat.test.ts`에 추가 (기존 테스트 파일 패턴 확인 후 동형 — parseChatEvent 등 순수 함수 테스트):

```typescript
import { describe, expect, it } from "vitest";
import { eventTargetsThread, parseChatEvent } from "./chat";

describe("프로토콜 v2", () => {
  it("cancelled 이벤트 타입을 받아들인다", () => {
    const ev = parseChatEvent(JSON.stringify({ type: "cancelled", workspace: "draft" }));
    expect(ev.type).toBe("cancelled");
  });

  it("workspace 태그를 보존한다", () => {
    const ev = parseChatEvent(
      JSON.stringify({ type: "assistant_text", text: "hi", workspace: "user/a" }),
    );
    expect(ev.workspace).toBe("user/a");
  });
});

describe("eventTargetsThread", () => {
  it("workspace 일치 시 true", () => {
    expect(eventTargetsThread({ type: "done", workspace: "user/a" }, "user/a")).toBe(true);
  });
  it("workspace 불일치 시 false", () => {
    expect(
      eventTargetsThread({ type: "assistant_text", text: "x", workspace: "user/b" }, "user/a"),
    ).toBe(false);
  });
  it("workspace 태그 없는 이벤트(구버전·로컬)는 현재 스레드로 간주", () => {
    expect(eventTargetsThread({ type: "error", message: "x" }, "user/a")).toBe(true);
  });
});
```

- [ ] **Step 2: 실패 확인** — `cd frontend && npx vitest run src/chat.test.ts` → FAIL

- [ ] **Step 3: 구현** — `chat.ts` 변경:

```typescript
const VALID_EVENT_TYPES = new Set([
  "assistant_text",
  "action",
  "done",
  "error",
  "cancelled",
]);

export interface ChatAction {
  kind: "workspace_written" | "issue_created" | "backtest_result_read";
  namespace?: string;
  name?: string;
  created?: boolean;
  snapshot_saved?: boolean;
  path?: string;
  title?: string;
  /** backtest_result_read */
  workspace?: string | null;
  at?: string;
  run_id?: string;
}

export interface ChatEvent {
  type: "assistant_text" | "action" | "done" | "error" | "cancelled";
  text?: string;
  action?: ChatAction;
  message?: string;
  /** 서버 echo — 이 이벤트가 속한 캔버스 스레드 */
  workspace?: string;
}

/** 이벤트가 주어진 스레드(캔버스 키)의 것인지 — 태그 없으면 현재 스레드로 간주. */
export function eventTargetsThread(event: ChatEvent, threadKey: string): boolean {
  return (event.workspace ?? threadKey) === threadKey;
}

export async function getChatHistory(workspace: string): Promise<ChatLogEntry[]> {
  const res = await fetch(
    `${API_BASE}/chat/history?workspace=${encodeURIComponent(workspace)}`,
  );
  if (!res.ok) throw new Error(`getChatHistory 실패: HTTP ${res.status}`);
  return res.json();
}

export async function resetChat(workspace: string): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/reset`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ workspace }),
  });
  if (!res.ok) throw new Error(`resetChat 실패: HTTP ${res.status}`);
}
```

`ChatSocket` 인터페이스·구현에 cancel 추가, send의 context를 필수 workspace로:

```typescript
export interface ChatSocket {
  send(text: string, context: { workspace: string }): void;
  /** 진행 중 턴 즉시 중단 요청 — 서버가 cancelled 이벤트로 응답. */
  cancel(): void;
  reconnectNow(): void;
  close(): void;
}
```

구현(return 객체)에 추가:

```typescript
    cancel(): void {
      if (ws !== null && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "cancel" }));
      }
    },
```

- [ ] **Step 4: 통과 확인** — `npx vitest run` → PASS (`tsc`는 ChatPanel 갱신 전이라 깨질 수 있음 — Task 12에서 해소; 이 태스크에서는 vitest만 게이트)
- [ ] **Step 5: 커밋** — `git commit -m "feat(chat-ts): 프로토콜 v2 — workspace 태그·cancelled·cancel()·스레드별 history/reset"`

---

## Task 12: ChatPanel — 캔버스 스레드 전환·헤더·중단 버튼·읽음 카드

**Files:**
- Modify: `frontend/src/ChatPanel.tsx`

- [ ] **Step 1: 구현** — 변경 명세 (기존 구조 유지, 차이만):

상태·키:

```typescript
  const threadKey = currentWorkspace ?? "draft";
  // 진행 중 턴이 속한 스레드 — 전역 1턴(서버 lock)이라 1개만
  const [busyThread, setBusyThread] = useState<string | null>(null);
  const busy = busyThread !== null;
  const threadKeyRef = useRef(threadKey);
  useEffect(() => {
    threadKeyRef.current = threadKey;
  });
```

소켓 핸들러(openSocket 내부) — 스레드 라우팅:

```typescript
    const sock = connectChat(
      (event) => {
        const mine = eventTargetsThread(event, threadKeyRef.current);
        if (event.type === "assistant_text") {
          if (mine) setMessages((prev) => appendAssistantText(prev, event.text ?? ""));
        } else if (event.type === "action" && event.action) {
          const action = event.action;
          if (mine) setMessages((prev) => attachAction(prev, action));
          if (action.kind === "workspace_written" && action.namespace && action.name) {
            onWorkspaceWrittenRef.current(action.namespace, action.name);
          }
        } else if (event.type === "done" || event.type === "cancelled" || event.type === "error") {
          setBusyThread(null);
          if (event.type === "error" && mine) {
            setMessages((prev) => [
              ...prev,
              { role: "assistant", text: `⚠️ ${event.message ?? "오류가 발생했습니다"}`, actions: [] },
            ]);
          }
          if (event.type === "cancelled" && mine) {
            setMessages((prev) => [
              ...prev,
              { role: "system", text: "⏹ 중단했어요", actions: [] },
            ]);
          }
          // 완성된 턴을 서버 로그와 재동기화 (스레드 이탈-복귀 케이스 보정)
          if (mine) {
            void getChatHistory(threadKeyRef.current)
              .then((history) =>
                setMessages(
                  history.map((entry) => ({
                    role: entry.role,
                    text: entry.text,
                    actions: entry.actions ?? [],
                  })),
                ),
              )
              .catch(() => {});
          }
        }
      },
      (ok) => {
        setConnected(ok);
        if (!ok) setBusyThread(null);
      },
    );
```

히스토리 로드 effect — 마운트 1회 → threadKey 변경마다:

```typescript
  // 스레드(캔버스) 전환 시 해당 대화 로드
  useEffect(() => {
    let cancelled = false;
    getChatHistory(threadKey)
      .then((history) => {
        if (cancelled) return;
        setMessages(
          history.map((entry) => ({
            role: entry.role,
            text: entry.text,
            actions: entry.actions ?? [],
          })),
        );
      })
      .catch(() => {
        if (!cancelled) setMessages([]);
      });
    return () => {
      cancelled = true;
    };
  }, [threadKey]);

  // WS 연결은 마운트 1회 (기존 그대로)
  useEffect(() => {
    openSocket();
    return () => {
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, []);
```

send/reset/cancel:

```typescript
  function handleSend(text: string): void {
    const trimmed = text.trim();
    if (!trimmed || busy || !connected) return;
    setMessages((prev) => [...prev, { role: "user", text: trimmed, actions: [] }]);
    setBusyThread(threadKey);
    setInputText("");
    socketRef.current?.send(trimmed, { workspace: threadKey });
  }

  function handleCancel(): void {
    socketRef.current?.cancel();
  }

  function handleReset(): void {
    if (busy) return;
    resetChat(threadKey)
      .then(() => setMessages([]))
      .catch(() => {});
  }
```

헤더 — 현재 스레드 표시(투명화):

```tsx
      <header className={styles.header}>
        <span className={styles.headerTitle}>AI 조수</span>
        <span className={styles.headerWorkspace} title="이 대화가 속한 캔버스">
          💬 {threadKey === "draft" ? "draft 캔버스" : threadKey}
        </span>
        <button ... (기존 reset 버튼, title="이 캔버스의 대화 초기화")>⟲</button>
      </header>
```

(`ChatPanel.module.css`에 `.headerWorkspace { margin-left: auto; margin-right: 8px; font-size: 12px; opacity: 0.75; }` 추가 — 기존 클래스 네이밍 관례 따름.)

다른 스레드 턴 진행 배너 (연결 배너 아래):

```tsx
      {busyThread !== null && busyThread !== threadKey && (
        <div className={styles.reconnect}>
          💬 {busyThread} 캔버스의 턴이 진행 중…
        </div>
      )}
```

busy 표시줄에 중단 버튼 — `{busy && ...}` 부분 교체:

```tsx
        {busyThread === threadKey && (
          <div className={styles.busy}>
            생각 중…{" "}
            <button type="button" onClick={handleCancel} title="턴 즉시 중단">
              ⏹ 중단
            </button>
          </div>
        )}
```

ActionCard에 읽음 카드 분기 추가:

```tsx
  if (action.kind === "backtest_result_read") {
    const at = action.at ? new Date(action.at).toLocaleString() : "";
    return (
      <div className={styles.actionCard}>
        <span className={styles.actionLabel}>
          📊 {action.workspace ?? "(외부 실행)"}의 {at} 실행 결과 읽음
        </span>
      </div>
    );
  }
```

입력 disabled 조건: 기존 `disabled={busy}` 유지(전역 1턴 — 다른 스레드 진행 중에도 새 턴은 대기하게 막음).

- [ ] **Step 2: 프론트 게이트(③④⑤)** → PASS
- [ ] **Step 3: 커밋** — `git commit -m "feat(chat-panel): 캔버스 스레드 전환·현재 캔버스 표시·턴 중단 버튼·읽음 카드"`

---

## Task 13: 실행에 캔버스 키 전달 (api.ts + App.tsx)

**Files:**
- Modify: `frontend/src/api.ts:145-181` (`runPipelineStream`)
- Modify: `frontend/src/App.tsx` (onRun)

- [ ] **Step 1: api.ts 변경**:

```typescript
/** WebSocket으로 PipelineSpec을 실행하면서 진행 이벤트를 콜백으로 전달.
 *  workspace: 이 실행이 속한 캔버스 키("user/foo"|"claude/bar"|"draft") —
 *  백엔드 RunHistory 바인딩(AI 패널 "이 캔버스의 결과" 조회의 근거). */
export function runPipelineStream(
  spec: PipelineSpec,
  workspace: string,
  onEvent: (event: PipelineRunEvent) => void,
): PipelineRunHandle {
  ...
  ws.onopen = () => {
    ws.send(JSON.stringify({ spec, workspace }));
  };
  ...
}
```

- [ ] **Step 2: App.tsx onRun 변경** — `currentWorkspaceStr` 정의(:713)를 onRun보다 위로 이동할 필요 없이, onRun 내부에서 직접 계산:

```typescript
    const wsKey = currentWorkspace
      ? `${currentWorkspace.namespace}/${currentWorkspace.name}`
      : "draft";
    const handle = runPipelineStream(spec, wsKey, (event) => { ... });
```

onRun useCallback 의존성 배열에 `currentWorkspace` 추가.

- [ ] **Step 3: 프론트 게이트** → PASS
- [ ] **Step 4: 커밋** — `git commit -m "feat(run): 실행 스트림에 캔버스 키 전달 — 런 기록 바인딩"`

---

## Task 14: Trade Monitor 캔버스 슬롯

**Files:**
- Create: `frontend/src/trade-monitor-state.ts`
- Test: `frontend/src/trade-monitor-state.test.ts`
- Modify: `frontend/src/App.tsx` · `frontend/src/TradeMonitorModal.tsx`

- [ ] **Step 1: 실패하는 테스트**:

```typescript
// frontend/src/trade-monitor-state.test.ts
import { describe, expect, it } from "vitest";
import { EMPTY_SLOT, slotKey } from "./trade-monitor-state";

describe("trade monitor 슬롯", () => {
  it("slotKey가 캔버스 키별 IndexedDB 키를 만든다", () => {
    expect(slotKey("user/gc")).toBe("tradeMonitorState:user/gc");
    expect(slotKey("draft")).toBe("tradeMonitorState:draft");
  });

  it("EMPTY_SLOT 모양", () => {
    expect(EMPTY_SLOT).toEqual({
      partialTrades: {},
      dailyNodeCounts: {},
      lastRunAt: null,
    });
  });
});
```

- [ ] **Step 2: 실패 확인** → FAIL (모듈 없음)

- [ ] **Step 3: 모듈 구현**:

```typescript
// frontend/src/trade-monitor-state.ts
/** Trade Monitor 캔버스별 슬롯 — IndexedDB 키 `tradeMonitorState:{캔버스 키}`.
 *  (스펙 2026-06-12 §3 — 캔버스 전환 시 그 캔버스의 마지막 실행 데이터만 표시) */

import { idbGet, idbPut } from "./idb";
import type { DailyNodeCountsEntry, TradeRow } from "./types";

export interface TradeMonitorSlot {
  partialTrades: Record<string, TradeRow[]>;
  dailyNodeCounts: Record<string, DailyNodeCountsEntry[]>;
  /** 이 캔버스의 마지막 실행 완료 시각 (ISO). 실행 전 null. */
  lastRunAt: string | null;
}

export const EMPTY_SLOT: TradeMonitorSlot = {
  partialTrades: {},
  dailyNodeCounts: {},
  lastRunAt: null,
};

export function slotKey(wsKey: string): string {
  return `tradeMonitorState:${wsKey}`;
}

export async function loadSlot(wsKey: string): Promise<TradeMonitorSlot> {
  const v = await idbGet<TradeMonitorSlot>(slotKey(wsKey));
  if (!v) return EMPTY_SLOT;
  return {
    partialTrades: v.partialTrades ?? {},
    dailyNodeCounts: v.dailyNodeCounts ?? {},
    lastRunAt: v.lastRunAt ?? null,
  };
}

export function persistSlot(wsKey: string, slot: TradeMonitorSlot): void {
  void idbPut(slotKey(wsKey), slot); // 실패는 idbPut 내부 silent
}
```

- [ ] **Step 4: App.tsx 개편** — 변경 명세:

1. 제거: `TRADE_MONITOR_STATE_KEY`·`TradeMonitorState`·`EMPTY_TRADE_MONITOR_STATE`·`loadTradeMonitorState`·`persistTradeMonitorState` (:49-82). import에 `loadSlot, persistSlot, type TradeMonitorSlot, EMPTY_SLOT` 추가.
2. 상태 추가: `const [lastRunAt, setLastRunAt] = useState<string | null>(null);`
3. wsKey 메모 (currentWorkspace 선언(:224) 아래):

```typescript
  const wsKey = currentWorkspace
    ? `${currentWorkspace.namespace}/${currentWorkspace.name}`
    : "draft";
```

(Task 13의 onRun 내부 계산도 이 `wsKey` 참조로 교체, 의존성 배열에 `wsKey`.)

4. 슬롯 로드 effect — 기존 마운트 1회 load(:171-183) 교체:

```typescript
  // 캔버스 전환 시 그 캔버스의 모니터 슬롯 로드 (이전 슬롯은 디바운스 persist가 저장)
  const prevWsKeyRef = useRef(wsKey);
  useEffect(() => {
    let cancelled = false;
    // 전환 직전 슬롯 flush — 디바운스 타이머를 기다리지 않음
    if (prevWsKeyRef.current !== wsKey) {
      // 이전 키의 최신 상태는 디바운스 effect가 이미 저장 중 — 즉시 1회 더 저장해 유실 방지
      prevWsKeyRef.current = wsKey;
    }
    _userInitiatedChangeRef.current = false;
    loadSlot(wsKey).then((slot) => {
      if (cancelled || _userInitiatedChangeRef.current) return;
      setPartialTrades(slot.partialTrades);
      setDailyNodeCounts(slot.dailyNodeCounts);
      setLastRunAt(slot.lastRunAt);
    });
    return () => {
      cancelled = true;
    };
  }, [wsKey]);
```

5. 디바운스 persist effect(:200-217) — persist 대상·키 교체:

```typescript
    _persistTimerRef.current = window.setTimeout(() => {
      persistSlot(wsKey, { partialTrades, dailyNodeCounts, lastRunAt });
    }, 600);
```

의존성 배열: `[partialTrades, dailyNodeCounts, lastRunAt, wsKey]`. (nodeProgress는 실행 중 상태라 영속 제거 — 단순화.)

6. onRun: started 케이스의 노드별 부분 삭제(:353-368) 제거하고, 실행 시작 시점(setRunning(true) 직후)에 현재 슬롯 전체 초기화:

```typescript
    setRunning(true);
    setRunError(null);
    // 이 캔버스 슬롯 초기화 — 이전 실행 잔존이 새 실행처럼 보이는 혼동 제거 (스펙 §3)
    _userInitiatedChangeRef.current = true;
    setPartialTrades({});
    setDailyNodeCounts({});
```

started 케이스는 `setNodeStatus(...)`만 남긴다.

7. done 케이스에 `setLastRunAt(new Date().toISOString());` 추가.

8. TradeMonitorModal 사용부(:730-738)에 prop 추가:

```tsx
      <TradeMonitorModal
        ...기존 그대로
        workspaceKey={wsKey}
        lastRunAt={lastRunAt}
      />
```

- [ ] **Step 5: TradeMonitorModal.tsx** — props 확장 + 헤더 라벨:

```typescript
export interface TradeMonitorModalProps {
  ...기존 그대로
  /** 이 모달이 보여주는 캔버스 키 (스펙 §3 투명화). */
  workspaceKey: string;
  /** 그 캔버스의 마지막 실행 완료 시각 (ISO) — 실행 전 null. */
  lastRunAt: string | null;
}
```

헤더 title 부분:

```tsx
          <span className={styles.title}>
            Trade Monitor
            <span className={styles.scopeLabel}>
              {workspaceKey}
              {lastRunAt ? ` — 마지막 실행 ${new Date(lastRunAt).toLocaleString()}` : " — 실행 기록 없음"}
            </span>
          </span>
```

(`TradeMonitorModal.module.css`에 `.scopeLabel { margin-left: 10px; font-size: 12px; font-weight: 400; opacity: 0.7; }` 추가.)

- [ ] **Step 6: 프론트 게이트** → PASS
- [ ] **Step 7: 커밋** — `git commit -m "feat(trade-monitor): 캔버스별 슬롯 — IndexedDB 키 분리·실행 시 슬롯 초기화·스코프 라벨"`

---

## Task 15: 미캐시 사전 경고 + 설정 모달 타임아웃 항목

**Files:**
- Modify: `frontend/src/api.ts` (coverage 클라이언트 + putSettings patch화)
- Modify: `frontend/src/App.tsx` (onRun 사전 점검)
- Modify: `frontend/src/SettingsModal.tsx`

- [ ] **Step 1: api.ts 추가·변경**:

```typescript
export interface CacheCoverage {
  checkable: boolean;
  total: number;
  missing: number;
}

/** 실행 전 OHLCV 캐시 커버리지 점검 — 로컬 메타 검사라 빠름 (KIS 0콜). */
export async function getCacheCoverage(spec: PipelineSpec): Promise<CacheCoverage> {
  const res = await fetch(`${API_BASE}/pipeline/cache-coverage`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(spec),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}
```

AppSettings·putSettings 교체 (patch 객체형 — 항목 증가 대응):

```typescript
export interface AppSettings {
  max_inflight: number;
  /** AI 조수 모델 ID — 변경 즉시(다음 턴부터) 반영. */
  chat_model?: string;
  /** AI 턴 타임아웃(초) — 변경 즉시 반영. */
  chat_turn_timeout_sec?: number;
}

export async function putSettings(patch: {
  max_inflight?: number;
  chat_model?: string;
  chat_turn_timeout_sec?: number;
}): Promise<AppSettings> {
  const body: Record<string, unknown> = {};
  if (patch.max_inflight !== undefined) body.max_inflight = patch.max_inflight;
  if (patch.chat_model !== undefined && patch.chat_model !== "")
    body.chat_model = patch.chat_model;
  if (patch.chat_turn_timeout_sec !== undefined)
    body.chat_turn_timeout_sec = patch.chat_turn_timeout_sec;
  const res = await fetch(`${API_BASE}/settings`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}
```

- [ ] **Step 2: App.tsx onRun 사전 점검** — onRun을 async로 바꾸고 spec 생성(:347-348) 직후:

```typescript
  const onRun = useCallback(async () => {
    ...기존 검증 그대로...
    const spec = buildPipelineSpec(nodes, edges);
    if (referenceTime) spec.reference_time = referenceTime;

    // 미캐시 사전 점검 (스펙 §5) — 점검 실패는 무시하고 진행(보조 기능)
    try {
      const cov = await getCacheCoverage(spec);
      if (cov.checkable && cov.missing > 0) {
        const ok = window.confirm(
          `미캐시 ${cov.missing}/${cov.total}종목 — KIS 실호출로 수 분 이상 걸릴 수 있습니다.\n\n진행할까요?`,
        );
        if (!ok) return;
      }
    } catch {
      // 점검 API 실패 — 경고 없이 진행
    }

    setRunning(true);
    ...이하 기존(Task 14 슬롯 초기화 포함)...
  }, [nodes, edges, library, focusAndSelect, referenceTime, wsKey]);
```

주의: `setRunning(true)`·`setRunError(null)`·상태 초기화가 confirm **이후**에 오도록 순서 유지(취소 시 부작용 0).

- [ ] **Step 3: SettingsModal.tsx** — 상태·로드·저장·필드 추가:

```typescript
  const [turnTimeout, setTurnTimeout] = useState("");
  // 로드: setTurnTimeout(String(s.chat_turn_timeout_sec ?? 600));
  // cleanup: setTurnTimeout("");
  // 저장:
  const saved = await putSettings({
    max_inflight: Number(value),
    chat_model: chatModel || undefined,
    chat_turn_timeout_sec: Number(turnTimeout),
  });
  setTurnTimeout(String(saved.chat_turn_timeout_sec ?? 600));
```

AI 조수 섹션의 hint 문구 교체: "변경은 백엔드 재시작 후 반영됩니다." → "변경은 다음 턴부터 즉시 반영됩니다." 그리고 모델 필드 아래 추가:

```tsx
          <div className={styles.field}>
            <label className={styles.label} htmlFor="chat-turn-timeout">
              AI 턴 타임아웃 (초)
            </label>
            <input
              id="chat-turn-timeout"
              className={styles.input}
              type="number"
              min={30}
              max={3600}
              step={10}
              value={turnTimeout}
              disabled={loading || saving}
              onChange={(e) => setTurnTimeout(e.target.value)}
            />
          </div>
          <p className={styles.hint}>
            한 응답이 이 시간을 넘으면 끊습니다. 진행 중에는 ⏹ 중단 버튼으로 즉시 끊을 수 있습니다.
          </p>
```

422 에러 메시지 분기(onSave catch)는 기존 "1 이상의 정수만…" → "입력 범위를 확인해 주세요 (동시 요청 ≥1, 타임아웃 30~3600초)."로 일반화.

- [ ] **Step 4: 프론트 게이트** → PASS
- [ ] **Step 5: 커밋** — `git commit -m "feat(ui): 미캐시 사전 경고 confirm + 설정 모달 턴 타임아웃(핫 반영) 항목"`

---

## Task 16: 문서 갱신 + 풀 게이트 + 마무리

**Files:**
- Modify: `docs/adr/0010-in-app-ai-panel.md` (개정 섹션 추가)
- Modify: `.scratch/ai-panel-backlog/issues/02-uncached-backtest-timeout.md` (상태 갱신)
- Modify: `CONTEXT.md` (용어 추가 — 캔버스 키/스레드, 기존 용어 섹션 형식 확인 후)

- [ ] **Step 1: ADR 0010 개정 섹션** — 파일 끝(함의 섹션 뒤)에 추가:

```markdown
## 개정 — 캔버스 스코프화 (2026-06-12)

UI 스모크에서 "AI가 어느 캔버스의 런을 읽는지 아무도 모른다"가 드러나
(스펙 [2026-06-12-canvas-scoping-design.md](../superpowers/specs/2026-06-12-canvas-scoping-design.md))
다음을 개정한다. 가드 3종(②④)은 불변.

- **세션 구조**: 전역 1 스레드 → **캔버스 키별 스레드**(`user/*`·`claude/*`·`draft`).
  로그 `.cache/chat/{키}/messages.jsonl`, SDK resume 세션도 키별. 동시 턴은 전역 1개 유지.
- **RunHistory**: 메모리 전용·워크스페이스 무관 → **캔버스 키 바인딩 + `.cache/run_history.jsonl`
  영속**(tail 50 compact). `read_backtest_result`는 기본이 현재 캔버스의 최신 런이며,
  기록이 없으면 fallback 안내(no_run_for_workspace + global_latest)를 반환한다.
  읽기에도 행동 카드(`backtest_result_read`)를 발행 — 어느 런을 읽었는지 항상 표시.
- **턴 중단**: `/ws/chat`이 dual-pump로 턴 중 `{"type":"cancel"}`을 수신 — 600초 대기
  함의 해소. 타임아웃·모델은 settings 매 턴 재조회(`chat_turn_timeout_sec` 신설,
  "chat_model 재시작 반영" 함의 폐기).
- **미캐시 백테스트(이슈 02)**: 실행 전 `POST /pipeline/cache-coverage` 사전 점검 +
  확인 모달, KIS 진행 label "KIS 실호출" 명시.
```

- [ ] **Step 2: 이슈 02 갱신** — Status 라인을 `Status: resolved (2026-06-12 — 사전 점검+경고 & miss label, ADR 0010 개정)`로 바꾸고 후보 방향 아래 한 줄 추가: `→ 채택: 사전 점검+경고 & 실행 중 miss 노출(label). 캐시 워밍 액션은 보류.`

- [ ] **Step 3: CONTEXT.md 용어 확인·추가** — "AI 패널·행동 카드·워크스페이스 스냅샷" 용어가 정의된 섹션을 찾아 동형으로 **캔버스 키**("작업 데이터(런 기록·AI 대화 스레드·Trade Monitor 슬롯)를 묶는 식별자 — `user/<name>`·`claude/<name>`·`draft`") 추가.

- [ ] **Step 4: 풀 게이트** — 백엔드 ①② + 프론트 ③④⑤ 전부 실행 → 전체 PASS 확인.

- [ ] **Step 5: 라이브 수용 시나리오 (서버 기동 후 수동/스크립트)** — 스펙 §7 5건:
  ① 캔버스 A 백테스트 → AI "방금 결과 해석" → A의 런을 workspace·시각 명시로 해석 + 읽음 카드
  ② 캔버스 전환 → 대화·모니터 독립 확인
  ③ 기록 없는 캔버스에서 질문 → fallback 안내("직전 X 런을 볼까요?")
  ④ 턴 중 ⏹ → 즉시 cancelled
  ⑤ 미캐시 기간 실행 → confirm 경고 표시
  결과를 `.scratch/ai-panel/canvas-scoping-smoke.md`에 기록.

- [ ] **Step 6: 커밋** — `git commit -m "docs: ADR 0010 캔버스 스코프화 개정·이슈 02 resolved·CONTEXT 용어"`

---

## Self-Review 결과 (플랜 작성 시 확인)

- 스펙 §1(런 바인딩·영속·fallback·읽음 카드) → Task 2·3·4 / §2(스레드·투명화·마이그레이션·echo) → Task 6·7·8·12 / §3(모니터 슬롯) → Task 14 / §4(중단·핫 반영) → Task 5·7·8·12·15 / §5(사전 점검·miss 노출) → Task 9·10·15 / §6(가드 불변) → 각 태스크 게이트 / §7(라이브 수용) → Task 16.
- 타입 일관성: `send(text, *, workspace)`·`reset(workspace)`·`history(workspace)`(Task 6·7·8 일치), `dir_key`/`validate_workspace`(Task 1을 4·6·7·8이 사용), `ohlcv_coverage` dict 모양(Task 9 양쪽 일치), `eventTargetsThread`(Task 11 정의·12 사용), `TradeMonitorSlot`(Task 14 내 일치).
- 알려진 일시 불일치: Task 6 완료~Task 7 사이 라이브 어댑터 시그니처 불일치(pytest는 그린) — Task 6 본문에 명시.
