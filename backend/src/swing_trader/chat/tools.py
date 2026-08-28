"""ChatToolService — 앱 내 AI 패널의 도구 12개 (ADR 0010; Task C1이 read_run_status,
ADR 0015가 request_node_build 추가).

FastAPI를 모르는 순수 서비스 — 어댑터(agent.py)가 이 메서드들을 MCP 도구로
노출한다. 모든 반환은 JSON 직렬화 가능한 dict/list, 모든 거부는 ValueError
(어댑터가 is_error 도구 결과로 변환해 모델이 자연어로 우회하게 한다).

권한 경계: 이 표면에는 autotrade·settings 접근이 **없다** — 자동매매 활성
스펙은 spec JSON 사본(AutotradeStore)이라 워크스페이스 쓰기로는 변경 자체가
불가능하고, 이 서비스가 그 외 변경 경로를 제공하지 않는 것이 가드다
(test_tool_surface_is_exactly_twelve가 고정).

## run_backtest는 이제 "시작"만 한다 (Task C1)

4년 백테스트를 헤드리스로 돌려 봤더니 23분을 넘긴 시점에도 CPU를 쓰고
있었다 — 그런 계산을 턴 안에 가두면 턴 타임아웃이 계산을 통째로 버린다
(실제로 2회 겪음). 그래서 ``run_backtest``는 백그라운드 스레드를 띄우고
``{job_id, workspace, status:"started"}``로 즉시 돌아온다(chat/background_runs.py).
``job_id``는 이 배경 작업 자체의 식별자다 — run_history의 **진짜** run_id가
아니다(완료 후 ``read_run_status``의 ``result.run_id``에만 있다. 리뷰에서
이름이 같아 ``GET /run-history/{job_id}``가 404 나는 사고가 났던 자리라
호출부마다 명시한다). 진행·완료는 ``read_run_status``로, 결과는
``read_backtest_result``·``list_runs``로 **별도 호출**에서 봐야 한다 — 이
호출 하나가 끝을 보장하지 않는다.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from ..nodes import (
    Pipeline,
    PipelineSpec,
    ai_run_violation_message,
    timeframe_label_warning,
)
from ..nodes.registry import list_nodes
from ..run_history import RunHistory, backtest_period
from ..workspaces import WorkspaceMeta, WorkspaceStore
from .background_runs import ActiveRunRegistry, start_background_run
from .run_compare import diff_specs
from .snapshots import WorkspaceSnapshotStore
from .wskey import ALLOWED_NAMESPACES, DRAFT, NAME_PATTERN, validate_workspace

if TYPE_CHECKING:  # 순환 import 회피 — backtest_runner도 chat 패키지 안이라
    from ..nodebuild.registry import NodeBuildRegistry
    from .backtest_runner import BacktestRunner
    from .findings import FindingsReader

logger = logging.getLogger(__name__)

TOOL_NAMES = (
    "read_node_catalog",
    "list_workspaces",
    "read_workspace",
    "write_workspace",
    "read_backtest_result",
    "create_dev_issue",
    "run_backtest",
    "read_run_status",
    "list_runs",
    "compare_runs",
    "read_verified_findings",
    "request_node_build",
)


# 이슈 파일명의 선두 번호 — 자릿수 무관(`07-`, `100-`, `1000-` 전부).
_ISSUE_NUMBER = re.compile(r"(\d+)-")
# 같은 번호·같은 슬러그가 이미 있을 때 다음 번호로 미는 상한 (무한루프 방지).
_ISSUE_NUMBER_PROBE = 1000


# LLM 컨텍스트 보호 — read-time 투영 (ADR 0010; 저장 시점 절단에서 이동,
# .scratch/streamsets-ux/issues/03). 저장은 전량 — 사용자 이력 API가 전량을 본다.
_TRADE_ROW_CAP = 50


def write_backlog_issue(scratch_root: Path, title: str, body: str) -> dict:
    """이슈 파일 1건을 백로그에 쓴다 — create_dev_issue와 빌드 실패 경로가 공유.

    채번은 **자릿수 무관**이다. 두 자리 glob(`[0-9][0-9]-*.md`)로 세던 이전
    구현은 100번대 파일을 못 봐서 99 이후 계속 100을 재발급했고, 제목이 같으면
    조용히 덮어썼다(감사 우려 4 — 실측 `98,99,100,100,…`).
    쓰기도 배타 생성(`x`)이라 같은 이름이 이미 있으면 덮지 않고 다음 번호로 민다.
    """
    if not title.strip():
        raise ValueError("title이 비어 있다")
    issues = Path(scratch_root) / "ai-panel-backlog" / "issues"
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
    return {"kind": "issue_created", "path": str(path), "title": title}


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
        backtest_runner: BacktestRunner | None = None,
        active_runs: ActiveRunRegistry | None = None,
        findings: FindingsReader | None = None,
        node_builds: NodeBuildRegistry | None = None,
    ) -> None:
        self._workspaces = workspaces
        self._snapshots = snapshots
        self._run_history = run_history
        self._scratch_root = Path(scratch_root)
        self._on_action = on_action or (lambda _a: None)
        self._current_workspace: str | None = None
        # 실행기 없이 조립되는 기존 테스트가 깨지지 않도록 기본 None —
        # 다만 호출 시엔 명확히 거부한다(run_backtest 참조).
        self._backtest_runner = backtest_runner
        # UserStores가 run_history와 나란히 사용자당 1개를 들고 배선해 준다
        # (Task C1). 안 넘겨도 여기서 바로 만든다 — run_backtest가 배경
        # 실행을 걸려면 항상 어딘가에 상태를 남겨야 하고, 그 자리가 없다고
        # "배선 안 됐다" 거부를 또 하나 만들 이유가 없다(backtest_runner와
        # 달리 이건 이 서비스가 스스로 완결할 수 있는 자원이다). 다만
        # 프로덕션에서 이 폴백이 밟히면 조용히 넘어가면 안 된다 — REST
        # (api/active_runs.py는 UserStores.active_runs만 본다)가 볼 수 없는
        # 자기만의 레지스트리로 배경 백테스트가 시작된다는 뜻이라, 취소
        # 요청이 "돌지 않는다"며 404를 내는 미배선 사고로 이어진다. 그래서
        # 잘못 조립됐다는 사실이 로그로라도 드러나게 경고한다(정상 경로인
        # 테스트 조립까지 시끄럽게 만들지 않도록 예외는 던지지 않는다).
        if active_runs is None:
            logger.warning(
                "ChatToolService가 active_runs 없이 조립됐다 — 자체 레지스트리로 "
                "폴백한다. UserStores.active_runs가 배선되지 않았다면 REST "
                "(/runs/active)가 이 배경 실행을 보지 못해 취소가 404로 실패한다."
            )
        self._active_runs = active_runs if active_runs is not None else ActiveRunRegistry()
        # 검증 기록(ADR·CONTEXT) 열람 — 저장소 것이라 사용자별로 안 쪼갠다
        # (scratch_root와 같은 이유). 배선 없으면 read_verified_findings가 거부.
        self._findings = findings
        # 노드 빌드 레지스트리(ADR 0015) — 저장소가 하나라 프로세스 전역 1개를
        # 주입받는다. 배선 없으면 request_node_build가 거부.
        self._node_builds = node_builds

    def set_current_workspace(self, workspace: str | None) -> None:
        """현재 대화 중인 캔버스 키 — 어댑터가 매 턴 설정 (전역 1턴 직렬화라 레이스 없음)."""
        if workspace is not None:
            validate_workspace(workspace)
        self._current_workspace = workspace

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
        # 라벨 정직성 (ADR 0013 규칙 5) — 초단타류 이름/라벨 + 일봉 스펙이면
        # 저장은 하되 사실을 되돌려 준다. 경고 없는 저장은 payload 불변(잡음 방지).
        label_warning = timeframe_label_warning(parsed, name, label, description)
        if label_warning is not None:
            action["warnings"] = [label_warning]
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

        본체는 모듈 함수 ``write_backlog_issue`` — 노드 빌드 잡의 실패 경로
        (nodebuild/job.py on_backlog)도 같은 채번·양식으로 기안해야 해서 뽑아냈다.
        """
        action = write_backlog_issue(self._scratch_root, title, body)
        self._on_action(action)
        return action | {"ok": True}

    def request_node_build(self, title: str, requirement_md: str) -> dict:
        """새 노드의 **빌드를 요청**한다 — 승인 카드 생성까지 (ADR 0015, 스펙 §3.1).

        즉시 실행이 아니다: 여기서는 승인 대기 슬롯만 만들고 행동 카드를 띄운다.
        잡 기동은 사용자가 카드에서 [승인]을 눌러야 하는 owner 전용 REST
        (POST /node-builds/{id}/approve)만 할 수 있다 — 주인공 원칙. 자동매매
        활성 스펙 가드와는 무관하다(빌드는 스펙을 건드리지 않는다).
        """
        if self._node_builds is None:
            raise ValueError("이 세션에는 노드 빌드가 배선되지 않았다")
        req = self._node_builds.request(title, requirement_md)
        action = {
            "kind": "node_build_requested",
            "build_id": req["build_id"],
            "title": title,
        }
        self._on_action(action)
        return {
            "build_id": req["build_id"],
            "status": req["status"],
            "ok": True,
            "hint": (
                "사용자가 채팅 카드에서 승인해야 빌드가 시작된다 — 수 분 걸리는 "
                "작업이니 결과를 지어내지 말고 기다려라. 완료·실패는 사용자가 "
                "카드로 보게 되며, 완료 후 사용자가 [적용(재시작)]을 눌러야 "
                "새 노드가 카탈로그에 나타난다."
            ),
        }

    # ── 실행 도구 ────────────────────────────────────────────────────────────

    def run_backtest(self, namespace: str, name: str) -> dict:
        """저장된 캔버스를 지목해 백테스트를 **시작**한다 — 끝을 기다리지 않는다.

        **입력이 스펙 본문이 아니라 캔버스 참조인 것이 계약이다.** 인라인 spec을
        받으면 "화면에 보이는 것"과 "돌린 것"이 갈린다 — 실행된 것은 언제나
        사용자가 열어 볼 수 있는 캔버스여야 한다.

        **반환은 시작 확인일 뿐 결과가 아니다** — 백테스트는 배경 스레드로
        넘어가 몇 분~몇십 분 계속 돈다(Task C1: 4년 스펙 헤드리스 실측 23분+).
        여기서 완주를 기다리면 예전처럼 턴 타임아웃에 작업 전체가 버려진다.
        반환의 ``job_id``는 이 배경 작업 자체의 식별자다 — run_history의
        진짜 ``run_id``가 아니다(그건 완료 후 read_run_status의
        ``result["run_id"]``에만 있다). 진행·완료는 read_run_status로, 결과는
        read_backtest_result·list_runs로 **나중에 별도 호출**에서 확인하라.
        이미 하나가 도는 중이면 새로 시작하지 않고 ValueError로 거부한다
        (1인용 로컬 도구라 동시 실행은 서로 절반 속도로 만들 뿐 이득이 없다)
        — 사용자에게 기다리라고 말하라, 대신 큐에 넣지 마라.
        """
        self._validate_ref(namespace, name)
        if self._backtest_runner is None:
            raise ValueError("이 세션에는 백테스트 실행기가 배선되지 않았다")
        ws = self._workspaces.get(namespace, name)
        if ws is None:
            raise ValueError(f"워크스페이스 {namespace}/{name}을 찾을 수 없다")
        # 스레드를 띄우기 전에 한 번 더 판정한다(리뷰 sweep 7) — 이 판정은
        # BacktestRunner.run() 안(배경 스레드)에도 그대로 남아 있다(방어
        # 4겹의 첫 겹 — 옮기는 게 아니라 이중화한다). 스레드 안에서만 걸리면
        # AI는 status:"started"를 받고 read_run_status로만 거부를 알 수
        # 있는데, 시스템 프롬프트가 그 도구를 반복 폴링하지 말라고 명시로
        # 시키므로 같은 턴 안에서 거부를 놓칠 수 있다 — 여기서 먼저 막으면
        # 같은 턴에서 바로 사용자에게 설명할 수 있다.
        denied = ai_run_violation_message(ws.spec)
        if denied is not None:
            raise ValueError(denied)
        workspace = f"{namespace}/{name}" if namespace != DRAFT else DRAFT
        started = start_background_run(
            self._backtest_runner,
            self._active_runs,
            ws.spec,
            workspace=workspace,
            # 실행을 요청한 대화의 캔버스 — ai/ 대리 실행이 원 캔버스 실험
            # 목록에 편입되는 근거다 (이슈 ai-panel-backlog/09). 대상과 같은
            # 키여도 그대로 남긴다(조회 술어가 or라 중복되지 않는다).
            origin=self._current_workspace,
        )
        self._on_action({"kind": "backtest_started", **started})
        return started

    def read_run_status(self) -> dict:
        """진행 중인 백테스트의 진행 상황, 없으면 마지막으로 끝난 백테스트의
        종료 상태(done/error/cancelled)를 반환한다. 아무 것도 돈 적이 없으면
        "실행 중인 백테스트가 없습니다"를 반환한다. 반환의 ``job_id``는 이
        배경 작업 자체의 식별자다 — run_history의 진짜 ``run_id``와는 다르며,
        완료(done) 시 ``result["run_id"]``에 있다.

        **반복 호출로 폴링하지 마라.** run_backtest는 시작만 하고 바로
        돌아온다 — 이 도구를 짧은 간격으로 계속 불러 완료를 기다리는 것은
        사용자를 기다리게 하면서 토큰만 태운다. 한 번 상태를 확인해 사용자에게
        알리고, 다음은 사용자가 다시 물어볼 때 확인하라. 완료(done) 이후의
        실제 결과(수익률·MDD 등)는 이 도구가 아니라 read_backtest_result·
        list_runs에 있다 — 여기의 progress·result는 진행 신호일 뿐이다.
        """
        snapshot = self._active_runs.snapshot()
        if snapshot is None:
            return {"message": "실행 중인 백테스트가 없습니다"}
        return snapshot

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
                "origin": rec.origin,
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
