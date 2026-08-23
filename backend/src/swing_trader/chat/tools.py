"""ChatToolService — 앱 내 AI 패널의 도구 10개 (ADR 0010).

FastAPI를 모르는 순수 서비스 — 어댑터(agent.py)가 이 메서드들을 MCP 도구로
노출한다. 모든 반환은 JSON 직렬화 가능한 dict/list, 모든 거부는 ValueError
(어댑터가 is_error 도구 결과로 변환해 모델이 자연어로 우회하게 한다).

권한 경계: 이 표면에는 autotrade·settings 접근이 **없다** — 자동매매 활성
스펙은 spec JSON 사본(AutotradeStore)이라 워크스페이스 쓰기로는 변경 자체가
불가능하고, 이 서비스가 그 외 변경 경로를 제공하지 않는 것이 가드다
(test_tool_surface_is_exactly_ten가 고정).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from ..nodes import Pipeline, PipelineSpec
from ..nodes.registry import list_nodes
from ..run_history import RunHistory, backtest_period
from ..workspaces import WorkspaceMeta, WorkspaceStore
from .run_compare import diff_specs
from .snapshots import WorkspaceSnapshotStore
from .wskey import ALLOWED_NAMESPACES, DRAFT, NAME_PATTERN, validate_workspace

if TYPE_CHECKING:  # 순환 import 회피 — backtest_runner도 chat 패키지 안이라
    from .backtest_runner import BacktestRunner
    from .findings import FindingsReader

TOOL_NAMES = (
    "read_node_catalog",
    "list_workspaces",
    "read_workspace",
    "write_workspace",
    "read_backtest_result",
    "create_dev_issue",
    "run_backtest",
    "list_runs",
    "compare_runs",
    "read_verified_findings",
)


# 이슈 파일명의 선두 번호 — 자릿수 무관(`07-`, `100-`, `1000-` 전부).
_ISSUE_NUMBER = re.compile(r"(\d+)-")
# 같은 번호·같은 슬러그가 이미 있을 때 다음 번호로 미는 상한 (무한루프 방지).
_ISSUE_NUMBER_PROBE = 1000


# LLM 컨텍스트 보호 — read-time 투영 (ADR 0010; 저장 시점 절단에서 이동,
# .scratch/streamsets-ux/issues/03). 저장은 전량 — 사용자 이력 API가 전량을 본다.
_TRADE_ROW_CAP = 50


def _project_summary_for_llm(summary: dict) -> dict:
    trades = summary.get("trades") or []
    light = {
        k: v
        for k, v in summary.items()
        if k not in ("equity_curve", "capital_curve", "daily_node_counts")
    }
    light["trades"] = trades[:_TRADE_ROW_CAP]
    light["trades_truncated"] = max(0, len(trades) - _TRADE_ROW_CAP)
    return light


class ChatToolService:
    def __init__(
        self,
        *,
        workspaces: WorkspaceStore,
        snapshots: WorkspaceSnapshotStore,
        run_history: RunHistory,
        scratch_root: Path,
        on_action: Callable[[dict], None] | None = None,
        on_progress: Callable[[dict], None] | None = None,
        backtest_runner: BacktestRunner | None = None,
        cancel_event: threading.Event | None = None,
        findings: FindingsReader | None = None,
    ) -> None:
        self._workspaces = workspaces
        self._snapshots = snapshots
        self._run_history = run_history
        self._scratch_root = Path(scratch_root)
        self._on_action = on_action or (lambda _a: None)
        # run_backtest 진행 보이스 — on_action과 달리 매 턴 어댑터가
        # set_progress_callback으로 emit 직결 함수로 갈아끼운다(§run_backtest 참조).
        # on_action과 달리 no-op로 채우지 않고 리스너 없으면 그대로 None으로
        # 둔다 — run_backtest가 이걸 BacktestRunner.run(progress=...)에 그대로
        # 넘기므로, no-op를 채우면 "리스너가 없다"는 사실이 실행기에서 안
        # 보여 스로틀 장부 기록 등 죽은 일을 계속 하게 된다(fix round 1 Minor).
        self._on_progress = on_progress
        self._current_workspace: str | None = None
        # 실행기 없이 조립되는 기존 테스트가 깨지지 않도록 기본 None —
        # 다만 호출 시엔 명확히 거부한다(run_backtest 참조).
        self._backtest_runner = backtest_runner
        # 어댑터가 매 턴 set_cancel_event로 갱신한다 — 있으면 실행기에 그대로
        # 넘기고 없으면 None을 넘겨 취소 불가한 실행으로 돈다(기존 동작과 동일).
        self._cancel_event = cancel_event
        # 검증 기록(ADR·CONTEXT) 열람 — 저장소 것이라 사용자별로 안 쪼갠다
        # (scratch_root와 같은 이유). 배선 없으면 read_verified_findings가 거부.
        self._findings = findings

    def set_current_workspace(self, workspace: str | None) -> None:
        """현재 대화 중인 캔버스 키 — 어댑터가 매 턴 설정 (전역 1턴 직렬화라 레이스 없음)."""
        if workspace is not None:
            validate_workspace(workspace)
        self._current_workspace = workspace

    def set_cancel_event(self, event: threading.Event | None) -> None:
        """진행 중 백테스트를 채팅 ⏹가 끊을 수 있게 하는 신호 (턴마다 갱신)."""
        self._cancel_event = event

    def set_progress_callback(self, callback: Callable[[dict], None] | None) -> None:
        """run_backtest 진행 이벤트를 받을 콜백 (턴마다 어댑터가 갱신).

        set_cancel_event와 같은 패턴 — 어댑터가 턴 시작 시 emit에 직결된
        함수로 갈아끼우고, 턴이 끝나면 None으로 되돌려 다음 턴의 새 emit
        클로저를 참조하지 않게 한다(오래된 큐를 향한 배달 방지). None을 그대로
        보존한다(no-op로 채우지 않음) — BacktestRunner.run이 "리스너 없음"을
        보고 진행 이벤트 생성·스로틀 장부 기록 자체를 건너뛸 수 있어야 한다."""
        self._on_progress = callback

    @staticmethod
    def _validate_ref(namespace: str, name: str) -> None:
        # draft 캔버스 = 서버 미러 단일 슬롯 ("draft","draft") —
        # AI가 사용자의 미저장 캔버스를 읽고 수정하는 통로 (이슈 02)
        if namespace == DRAFT:
            if name != DRAFT:
                raise ValueError("draft 캔버스는 name='draft' 단일 슬롯이다")
            return
        if namespace not in ALLOWED_NAMESPACES:
            raise ValueError(
                f"허용되지 않은 namespace {namespace!r} — "
                f"{sorted(ALLOWED_NAMESPACES)} 또는 draft만 가능"
            )
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"이름 {name!r}은 [a-zA-Z0-9_-]+ 형식이어야 한다")

    # ── 읽기 도구 3종 ────────────────────────────────────────────────────────

    def read_node_catalog(self) -> list[dict]:
        """노드 라이브러리 메타 (GET /nodes와 동일 원천)."""
        return list_nodes()

    def list_workspaces(self) -> list[dict]:
        """허용 namespace 전체 + draft 미러의 워크스페이스 메타 목록."""
        out: list[dict] = []
        for ns in sorted(ALLOWED_NAMESPACES):
            out.extend(m.model_dump(mode="json") for m in self._workspaces.list(ns))
        draft = self._workspaces.get(DRAFT, DRAFT)
        if draft is not None:
            out.append(WorkspaceMeta.from_workspace(draft).model_dump(mode="json"))
        return out

    def read_workspace(self, namespace: str, name: str) -> dict:
        """워크스페이스 전문(spec 포함) 반환."""
        self._validate_ref(namespace, name)
        ws = self._workspaces.get(namespace, name)
        if ws is None:
            raise ValueError(f"워크스페이스 {namespace}/{name}을 찾을 수 없다")
        return ws.model_dump(mode="json")

    # ── 쓰기 도구 ────────────────────────────────────────────────────────────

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
        except Exception as e:  # noqa: BLE001 — pydantic·그래프 검증 실패 모두 ValueError로
            raise ValueError(f"spec 검증 실패: {e}") from e

        existing = self._workspaces.get(namespace, name)
        snapshot_saved = False
        if existing is not None:
            self._snapshots.save(existing)
            snapshot_saved = True
        self._workspaces.put(namespace, name, spec=parsed, label=label,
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

    # ── 조회·생성 도구 ───────────────────────────────────────────────────────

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
                if g.workspace is not None:
                    hint = (
                        f"캔버스 {target!r}에 run_index={run_index}에 해당하는 백테스트 기록이 없다. "
                        "global_latest 런을 볼지 사용자에게 물어보고, 원하면 workspace 인자로 조회하라."
                    )
                else:
                    hint = (
                        f"캔버스 {target!r}에 run_index={run_index}에 해당하는 백테스트 기록이 없다. "
                        "global_latest는 캔버스 미상(외부/구버전) 실행이라 workspace 인자로 조회할 수 없다 — "
                        "사용자에게 캔버스에서 백테스트를 새로 실행해 달라고 안내하라."
                    )
                return {
                    "no_run_for_workspace": target,
                    "run_index": run_index,
                    "global_latest": {
                        "workspace": g.workspace,
                        "at": g.at.isoformat(),
                        "run_id": g.run_id,
                    },
                    "hint": hint,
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
            "trade_summaries": [
                _project_summary_for_llm(s) for s in rec.trade_summaries
            ],
        }

    def create_dev_issue(self, title: str, body: str) -> dict:
        """새 노드/기능 요구를 이슈 트래커에 기안 (docs/agents/issue-tracker.md 규약).

        채번은 **자릿수 무관**이다. 두 자리 glob(`[0-9][0-9]-*.md`)로 세던 이전
        구현은 100번대 파일을 못 봐서 99 이후 계속 100을 재발급했고, 제목이 같으면
        조용히 덮어썼다(감사 우려 4 — 실측 `98,99,100,100,…`).
        쓰기도 배타 생성(`x`)이라 같은 이름이 이미 있으면 덮지 않고 다음 번호로 민다.
        """
        if not title.strip():
            raise ValueError("title이 비어 있다")
        issues = self._scratch_root / "ai-panel-backlog" / "issues"
        issues.mkdir(parents=True, exist_ok=True)
        used = [
            int(m.group(1))
            for p in issues.glob("*.md")
            if (m := _ISSUE_NUMBER.match(p.name))
        ]
        slug = re.sub(r"[^a-z0-9가-힣]+", "-", title.lower())[:40].strip("-") or "issue"
        body_text = (
            f"# {title}\n\nStatus: needs-triage\nSource: 앱 내 AI 패널 (ADR 0010)\n\n{body}\n"
        )
        nn = max(used, default=0) + 1
        for candidate in range(nn, nn + _ISSUE_NUMBER_PROBE):
            path = issues / f"{candidate:02d}-{slug}.md"
            try:
                with path.open("x", encoding="utf-8") as f:
                    f.write(body_text)
                break
            except FileExistsError:
                continue  # 같은 번호·같은 제목이 이미 있다 — 덮지 않고 다음 번호로
        else:
            raise ValueError(
                f"이슈 번호를 배정하지 못했다 ({nn}부터 {_ISSUE_NUMBER_PROBE}개 시도) — "
                "백로그 디렉토리를 정리해 달라고 사용자에게 안내하라"
            )
        action = {"kind": "issue_created", "path": str(path), "title": title}
        self._on_action(action)
        return action | {"ok": True}

    # ── 실행 도구 ────────────────────────────────────────────────────────────

    def run_backtest(self, namespace: str, name: str) -> dict:
        """저장된 캔버스를 지목해 백테스트를 실행하고 결과 요약을 반환한다.

        **입력이 스펙 본문이 아니라 캔버스 참조인 것이 계약이다.** 인라인 spec을
        받으면 "화면에 보이는 것"과 "돌린 것"이 갈린다 — 실행된 것은 언제나
        사용자가 열어 볼 수 있는 캔버스여야 한다.
        """
        self._validate_ref(namespace, name)
        if self._backtest_runner is None:
            raise ValueError("이 세션에는 백테스트 실행기가 배선되지 않았다")
        ws = self._workspaces.get(namespace, name)
        if ws is None:
            raise ValueError(f"워크스페이스 {namespace}/{name}을 찾을 수 없다")
        workspace = f"{namespace}/{name}" if namespace != DRAFT else DRAFT
        rec = self._backtest_runner.run(
            ws.spec,
            workspace=workspace,
            cancel_event=self._cancel_event,
            progress=self._on_progress,
        )
        action = {
            "kind": "backtest_ran",
            "workspace": workspace,
            "run_id": rec.run_id,
            "experiment_index": rec.experiment_index,
            "in_sample_repeat": rec.in_sample_repeat,
        }
        self._on_action(action)
        return {
            **action,
            "at": rec.at.isoformat(),
            "period": list(backtest_period(rec.spec_nodes)),
            "summaries": [_project_summary_for_llm(s) for s in rec.trade_summaries],
        }

    # ── 실험 왕복 도구 2종 ───────────────────────────────────────────────────

    def list_runs(self, workspace: str | None = None, limit: int = 20) -> list[dict]:
        """실험 목록 — 새 것부터. **거래 행은 싣지 않는다**(목록이 컨텍스트를
        먹으면 정작 비교할 여력이 없다). 상세는 read_backtest_result·compare_runs로.

        ``RunHistory.list_for``/``latest``는 이미 최신순으로 내려준다 — 여기서
        다시 뒤집으면 도로 오래된 순이 되므로 ``limit``만큼 앞에서 자를 뿐 순서는
        건드리지 않는다.
        """
        target = workspace or self._current_workspace
        if target is not None:
            validate_workspace(target)
            records = list(self._run_history.list_for(target))[:limit]
        else:
            records = [
                r for r in (self._run_history.latest(i) for i in range(limit))
                if r is not None
            ]
        return [
            {
                "run_id": rec.run_id,
                "at": rec.at.isoformat(),
                "workspace": rec.workspace,
                "experiment_index": rec.experiment_index,
                "in_sample_repeat": rec.in_sample_repeat,
                "period": list(backtest_period(rec.spec_nodes)),
                "metrics": [
                    {"node_id": s.get("node_id"), "metrics": s.get("metrics") or {}}
                    for s in rec.trade_summaries
                ],
            }
            for rec in records
        ]

    def compare_runs(self, run_id_a: str, run_id_b: str) -> dict:
        """두 런을 나란히 — 지표 + 스펙 diff + 구간 경고."""
        a = self._run_history.find(run_id_a)
        b = self._run_history.find(run_id_b)
        if a is None or b is None:
            missing = run_id_a if a is None else run_id_b
            raise ValueError(f"런 {missing}을 찾을 수 없다")
        pa, pb = backtest_period(a.spec_nodes), backtest_period(b.spec_nodes)
        note = None
        if pa != pb:
            # 구간이 다른 비교에서 성과 차이를 전략 차이로 읽으면 안 된다.
            note = (
                f"두 런의 백테스트 구간이 다르다 (A: {pa[0]}~{pa[1]}, B: {pb[0]}~{pb[1]}) "
                "— 성과 차이를 전략 차이로 단정하지 말라."
            )
        return {
            "a": {
                "run_id": a.run_id, "workspace": a.workspace, "period": list(pa),
                "metrics": [
                    {"node_id": s.get("node_id"), "metrics": s.get("metrics") or {}}
                    for s in a.trade_summaries
                ],
            },
            "b": {
                "run_id": b.run_id, "workspace": b.workspace, "period": list(pb),
                "metrics": [
                    {"node_id": s.get("node_id"), "metrics": s.get("metrics") or {}}
                    for s in b.trade_summaries
                ],
            },
            "spec_diff": diff_specs(a.spec_nodes, a.spec_edges, b.spec_nodes, b.spec_edges),
            "period_note": note,
        }

    # ── 검증 기록 열람 ───────────────────────────────────────────────────────

    def read_verified_findings(self, doc: str | None = None) -> dict | list:
        """이미 검증된 결론(ADR·CONTEXT). doc 생략 시 목록.

        새 전략·파라미터를 제안하기 전에 여기부터 확인하라는 것이 시스템
        프롬프트의 규칙이다 — 책·데이터로 이미 반증된 아이디어를 그럴듯한
        일반론으로 재제안한 것이 이 저장소의 가장 비싼 실패였다(findings.py 참조).
        """
        if self._findings is None:
            raise ValueError("이 세션에는 검증 기록 열람이 배선되지 않았다")
        return self._findings.list() if doc is None else self._findings.read(doc)
