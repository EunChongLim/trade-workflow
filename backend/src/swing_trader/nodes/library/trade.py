"""TradeNode — Phase 2 3모드 메타노드 (ADR 0005/0006).

같은 매매 분석 파이프라인을 mode로 3가지 실행: 백테스트(과거 시뮬,
기존 Backtest 위임)·실테스트(KIS 모의계좌 전진 자동주문)·실운영
(실계좌, **Phase 2 코드경로 0 — 즉시 거부**, ADR 0006). 진입/청산
규칙 파라미터·엔진 공유(ADR 0005; 본격 공유 엔진 추출은 S2).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

import pandas as pd
from pydantic import Field, model_validator

from ...data_sources.errors import DataSourceError
from ..base import ALL_TIMEFRAMES, ExecutionContext, MetaNode, ParamsBase
from ..errors import NodeContractError
from ..pipeline import UNRUN_PAPER_ROLES
from ..progress import (
    report_daily_node_counts,
    report_partial_trades,
    report_progress,
)
from ..rule_engine import Bar, EntryRule, decide_exit, decide_qty, select_entries
from ..sim_adapter import (
    DEFAULT_BENCHMARK_TICKER,
    _weight_multiplier,
    run_backtest,
)

Mode = Literal["백테스트", "실테스트", "실운영"]


def _entry_reason(cand: dict[str, Any], params: "TradeParams") -> str:
    """"왜 샀는지" 한 줄 - 무인 진입 사유를 의도에 실어 적는다.

    예전에는 빈 문자열이었다. 청산은 ``stop_loss``/``take_profit``/
    ``account_block``을 남기는데 진입만 비어 있어, 체결 알림과 조종석이
    "왜 이 종목을 샀나"에 답할 수 없었다(PRD §6 "아직 못 채우는 값").

    **지어내지 않는다.** 여기서 확실히 아는 사실은 둘뿐이다 - 발굴
    파이프라인의 마지막 노드를 통과했고, 정렬 기준 컬럼이 있으면 그 값으로
    상위에 뽑혔다는 것. 규칙 이름을 그럴듯하게 붙이는 대신 그 둘만 적는다.
    """
    col = getattr(params, "sort_by_column", None)
    value = cand.get(col) if col else None
    if col and isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"발굴 선정 (정렬 기준 {col}={value:.4g})"
    return "발굴 선정 (발굴 규칙 통과)"


class TradeParams(ParamsBase):
    mode: Mode = Field(
        default="백테스트",
        description=(
            "실행 모드. 백테스트=과거 시뮬, 실테스트=KIS 모의계좌 전진 "
            "자동주문, 실운영=실계좌(Phase 2 범위 밖, 별도 go-live ADR "
            "전까지 차단)."
        ),
    )
    sort_by_column: str | None = Field(
        default=None,
        description="발굴 상위 종목 선택 기준 컬럼(내림차순). 미지정=첫 행.",
    )
    stop_loss_pct: float | None = Field(
        default=None,
        gt=0,
        description="손절 비율. 진입가(평균단가) 대비 이만큼 하락 시 청산 (예: 0.1=-10%).",
    )
    take_profit_pct: float | None = Field(
        default=None,
        gt=0,
        description="익절 비율. 진입가(평균단가) 대비 이만큼 상승 시 청산 (예: 0.2=+20%).",
    )
    max_positions: int | None = Field(
        default=None,
        ge=1,
        description=(
            "동시 보유 최대 종목 수. 백테스트·실테스트 공유 sizing 정책 "
            "— 자본/max_positions 균등 분할 (ADR 0005 §sizing)."
        ),
    )
    commission_pct: float = Field(
        default=0.00015,
        ge=0,
        description=(
            "위탁수수료율(분수). 백테스트=시뮬 수수료, 실테스트=sizing 안전마진. "
            "매수·매도 양방향."
        ),
    )
    account_stop_pct: float | None = Field(
        default=None,
        gt=0,
        description=(
            "계좌 차단기(손절 3겹 ③). 한 종목 평가손실이 계좌 총자산의 이 비율에 "
            "도달하면 청산 (예: 0.1=계좌 10%). 백테스트=initial_capital, 실테스트=KIS "
            "잔고 equity 기준. 미설정=off (ADR 0008 슬라이스 4)."
        ),
    )
    # ── 백테스트 모드 전용 (ADR 0005: 동일 규칙 파라미터 흡수). 실테스트/
    #    실운영은 미사용 → Optional. mode=백테스트일 때만 검증 강제. ──
    start_date: date | None = Field(
        default=None,
        description="[백테스트] 시뮬레이션 시작 영업일 (YYYY-MM-DD).",
        json_schema_extra={"group": "백테스트"},
    )
    end_date: date | None = Field(
        default=None,
        description=(
            "[백테스트] 시뮬레이션 종료 영업일 — 창이 닫히는 날 (start_date 이상). "
            "신규 매수는 이 날을 넘지 않고, 남은 보유는 이 날 종가로 강제청산"
            "(end_of_data)된다. 지표·자산곡선도 이 창에서 끝난다."
        ),
        json_schema_extra={"group": "백테스트"},
    )
    interval: int = Field(
        default=1,
        ge=1,
        description="[백테스트] 발굴 주기(영업일). 1=매 영업일.",
        json_schema_extra={"group": "백테스트"},
    )
    entry_rule: EntryRule = Field(
        default="next_day_open",
        description=(
            "[백테스트] 매수 시점. next_day_open=다음날 시가, "
            "next_day_close=다음날 종가, limit_price=지정가(entry_limit_pct)."
        ),
        json_schema_extra={"group": "백테스트"},
    )
    entry_limit_pct: float | None = Field(
        default=None,
        description="[백테스트] 지정가 매수 기준 비율 (entry_rule=limit_price 시).",
        json_schema_extra={"group": "백테스트"},
    )
    hold_days: int | None = Field(
        default=None,
        ge=1,
        description=(
            "[백테스트] 보유 영업일 경과 시 청산(time). **timeframe=D 전용** — "
            "분봉 스펙에서는 hold_bars를 쓰세요(엔진이 혼용을 거부). 실테스트는 "
            "미사용 (KIS 잔고에 entry_date 없음 — time 청산은 S3, ADR 0005)."
        ),
        json_schema_extra={"group": "백테스트"},
    )
    hold_bars: int | None = Field(
        default=None,
        ge=1,
        description=(
            "[백테스트·분봉 전용] 보유 봉 수 경과 시 청산(time). 예: 15m에서 "
            "12 = 약 3시간. timeframe=D에서는 hold_days를 쓰세요 (ADR 0014 S5)."
        ),
        json_schema_extra={"group": "백테스트"},
    )
    initial_capital: float | None = Field(
        default=None,
        gt=0,
        description="[백테스트] 초기 자본금(원). 설정 시 원화 손익·자산곡선 추가.",
        json_schema_extra={"group": "백테스트"},
    )
    compounding: bool = Field(
        default=True,
        description="[백테스트] 복리 여부. False면 매 진입 고정 규모.",
        json_schema_extra={"group": "백테스트"},
    )
    tax_pct: float = Field(
        default=0.0020,
        ge=0,
        description="[백테스트] 증권거래세율(분수). 매도 시에만.",
        json_schema_extra={"group": "백테스트"},
    )
    slippage_pct: float = Field(
        default=0.0,
        ge=0,
        description=(
            "[백테스트] 슬리피지율(분수). 체결가를 매수 ×(1+s)·매도 ×(1−s)로 "
            "악화(편도, 왕복 2회). 기본 0.0=미반영."
        ),
        json_schema_extra={"group": "백테스트"},
    )
    block_readd_same_day: bool = Field(
        default=False,
        description=(
            "[실험/strict 모드] 같은 거래일에 퇴출된 종목의 당일 재등록·매수 금지 "
            "(당일 재진입 cooldown 정책, 20-A). 기본 False — 백테스트상 이 패턴"
            "(20선 아래 깊은 눌림 재진입)이 수익원이라 on 시 성과 훼손"
            "(2023-24 capital +4.1%→-15.7%, MDD -15%→-22%). 순수 전황식에 가까운 "
            "보수 모드이나 미채택, 실험 옵션으로만 유지(성과 적응형 변형과 분리)."
        ),
        json_schema_extra={"group": "실험"},
    )

    benchmark_ticker: str | None = Field(
        default=DEFAULT_BENCHMARK_TICKER,
        description=(
            "[백테스트] 자산곡선에 병기할 벤치마크 지수 코드(KIS 업종 코드, "
            "코스피=0001·코스닥=1001). 비우면 벤치마크 없이 진행. 계측 전용 — "
            "매매 결정에 쓰이지 않는다."
        ),
        json_schema_extra={"group": "백테스트"},
    )

    @property
    def has_stop_take(self) -> bool:
        """스칼라 손절/익절 규칙이 하나라도 있는가 — ``_exit_held`` 실행 조건."""
        return self.stop_loss_pct is not None or self.take_profit_pct is not None

    @property
    def paper_exit_rules(self) -> tuple[str, ...]:
        """실테스트에서 **실제로 매도 주문을 낼 수 있는** 규칙 이름들.

        ``_run_paper``의 두 청산 분기(``_exit_held`` / ``_apply_account_breaker_paper``)
        와 **같은 조건**이다 — 검증과 실행이 갈리면 "검증은 통과했는데 안 판다"가
        되므로 한 곳에서만 정의한다.

        ``hold_days``가 여기 없는 것이 핵심이다: 실테스트 청산은 ``hold_days=None``
        을 하드코딩해 ``decide_exit``에 넘긴다(KIS 잔고에 entry_date가 없다 —
        ADR 0005 개정 2026-05-19). 백테스트 검증이 hold_days를 청산 규칙으로
        인정하는 것과 갈리는 이유가 이것이다.
        """
        rules: list[str] = []
        if self.stop_loss_pct is not None:
            rules.append("stop_loss_pct")
        if self.take_profit_pct is not None:
            rules.append("take_profit_pct")
        if self.account_stop_pct is not None:
            rules.append("account_stop_pct")
        return tuple(rules)

    @model_validator(mode="after")
    def _validate(self) -> "TradeParams":
        # 공유 sizing 정책 — 백테스트·실테스트 모두 max_positions 필수
        # (ADR 0005 §sizing: 자본/max_positions 균등 분할).
        if self.mode in ("백테스트", "실테스트") and self.max_positions is None:
            raise ValueError(
                f"TradeParams(mode={self.mode}): max_positions 필수 "
                "(sizing 정책: 자본/max_positions 균등 분할)"
            )
        # 실테스트에도 "청산 규칙 최소 1개"를 건다. 없으면 ``_run_paper``의 두
        # 청산 분기가 모두 건너뛰어져 **매도 코드가 한 번도 돌지 않는다** —
        # 사기만 하고 절대 팔지 않는 무인 봇이 되고, 에러는 하나도 나지 않는다.
        # 청산을 청산 노드(liquidation_signal)에만 배선한 스펙이 정확히 이 형태다:
        # 실테스트는 발굴 역할만 실행하므로(pipeline.UNRUN_PAPER_ROLES) 그 노드가
        # 대체 경로가 되지 못한다.
        if self.mode == "실테스트" and not self.paper_exit_rules:
            raise ValueError(
                "TradeParams(mode=실테스트): 청산 규칙 최소 1개 "
                "(stop_loss_pct / take_profit_pct / account_stop_pct). "
                "없으면 매도 경로가 한 번도 실행되지 않아 사기만 하고 팔지 "
                "않는 봇이 됩니다. 청산 노드(liquidation_signal) 배선은 "
                "실테스트에서 실행되지 않아 대체가 되지 않고, hold_days는 "
                "실테스트 미사용입니다(KIS 잔고에 entry_date 없음)."
            )
        if self.mode != "백테스트":
            return self
        # 백테스트는 기존 BacktestParams와 동일 제약 (sim 어댑터 계약).
        if self.start_date is None or self.end_date is None:
            raise ValueError(
                "TradeParams(mode=백테스트): start_date·end_date 필수"
            )
        if (
            self.hold_days is None
            and self.hold_bars is None
            and self.stop_loss_pct is None
            and self.take_profit_pct is None
        ):
            raise ValueError(
                "TradeParams(mode=백테스트): 청산 규칙 최소 1개 "
                "(hold_days / stop_loss_pct / take_profit_pct)"
            )
        if self.entry_rule == "limit_price" and self.entry_limit_pct is None:
            raise ValueError(
                "TradeParams(mode=백테스트): entry_rule=limit_price는 "
                "entry_limit_pct 필요"
            )
        if self.end_date < self.start_date:
            raise ValueError(
                "TradeParams(mode=백테스트): end_date는 start_date 이상"
            )
        return self


class TradeNode(MetaNode):
    type_name = "trade"
    display_name = "Trade"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"
    Params = TradeParams

    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        params: TradeParams = self.params  # type: ignore[assignment]
        if params.mode == "실운영":
            # ADR 0006: 실운영(실계좌 자동주문)은 Phase 2 코드경로 0.
            # 발굴/주문 어떤 것도 수행하지 않고 즉시 거부.
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실운영(실계좌)은 Phase 2 범위 밖 — 별도 go-live ADR "
                    "전까지 차단됨 (ADR 0006). 모의 검증은 mode=실테스트."
                ),
            )
        if params.mode == "실테스트":
            # 이슈 15 C항 — **주문 직전의 마지막 방어선**. API·WS가 이미 실행
            # 전에 거부하지만(그쪽이 사용자에게 사유를 보여 주는 자리다), 여기
            # 노드 안에도 두는 이유는 주문을 내는 코드가 이 함수 아래에 있기
            # 때문이다. 새 실행 경로가 생겨도 계좌에 닿으려면 여기를 지나야 한다.
            #
            # ``is False``인 것이 계약이다 — ``None``(사용자 컨텍스트 없음 =
            # EOD 스케줄러·스크립트, 곧 소유자 본인의 자동화)은 통과시킨다.
            if context.actor_is_owner is False:
                raise NodeContractError(
                    type_name=self.type_name,
                    message=(
                        "실테스트(모의계좌 주문)는 소유자 계정만 실행할 수 "
                        "있습니다 — 증권 계좌는 소유자의 것 한 벌뿐입니다. "
                        "mode=백테스트는 제한 없이 실행됩니다."
                    ),
                )
            # 같은 자리의 두 번째 방어선 — **배선했는데 안 도는 역할**.
            # 실테스트는 ``sub_runner.run_at``(발굴)만 실행하므로 타점·퇴출·
            # 청산 포트 배선은 조용히 버려진다. 사용자가 백테스트로 검증한
            # 전략과 다른 전략이 계좌에서 도는 것이 이 침묵의 결과다. API가
            # 활성화 시점에 먼저 거부하지만(사유를 보여 주는 자리), 캔버스
            # 직접 실행·AI 패널 등 다른 경로도 여기를 지나야 주문에 닿는다.
            wired = [
                role
                for role in sorted(UNRUN_PAPER_ROLES)
                if sub_runner.has_role(role)
            ]
            if wired:
                raise NodeContractError(
                    type_name=self.type_name,
                    message=(
                        "실테스트는 발굴 역할만 실행합니다 — 배선된 "
                        f"{'·'.join(wired)} 역할은 실행되지 않습니다. 검증한 "
                        "전략과 다른 전략(발굴→즉시진입)이 계좌에서 돌게 되므로 "
                        "실행을 거부합니다. 청산은 Trade 노드의 stop_loss_pct·"
                        "take_profit_pct·account_stop_pct 파라미터로 배선하세요 "
                        "(mode=백테스트는 4역할을 모두 실행합니다)."
                    ),
                )
            return self._run_paper(sub_runner, context, params)
        # mode == "백테스트": 공유 규칙 엔진을 sim 어댑터로 구동
        # (ADR 0005 — BacktestNode 일원화). data_source 보장은 노드 책임.
        if context.data_source is None:
            raise NodeContractError(
                type_name=self.type_name,
                message="백테스트 모드는 ExecutionContext.data_source가 필요합니다.",
            )
        return run_backtest(params, sub_runner, context)

    _RESULT_COLS = [
        "action", "ticker", "ordered_qty", "filled_qty",
        "avg_price", "order_no", "status", "reason",
    ]

    def _run_paper(
        self, sub_runner, context: ExecutionContext, params: TradeParams
    ) -> pd.DataFrame:
        tc = context.trade_client
        if tc is None:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실테스트는 ExecutionContext.trade_client(모의 주문 "
                    "클라이언트)가 필요합니다 (ADR 0005/0006)."
                ),
            )
        ledger = context.ledger
        if ledger is None:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실테스트는 ExecutionContext.ledger(멱등 원장)가 "
                    "필요합니다 — trade_client와 대칭 (ADR 0005 개정 S3)."
                ),
            )
        today = context.now()
        # Q4: 거래일 이미 완주됨 → 전체 fast skip (불필요한 KIS/발굴 0).
        # 마커는 최적화·관측 — 정정성은 (거래일,종목) 멱등+KIS 진실.
        if ledger.is_trade_day_processed(today):
            return pd.DataFrame([], columns=self._RESULT_COLS)
        # 포지션 진실원본 = KIS 잔고 단독, 매 실행 새로 조회(로컬 불신).
        # 청산 대상이자 진입 배제 집합 — 1회 조회로 양쪽 공용.
        held = tc.inquire_balance()
        out_rows: list[dict[str, Any]] = []
        # 청산 단계 — stop/take 규칙 있을 때만. time 청산은 S3(원장)
        # 범위: KIS 잔고에 entry_date 없음 (ADR 0005 개정 2026-05-19).
        if params.has_stop_take:
            out_rows.extend(
                self._exit_held(tc, ledger, context, params, held)
            )
        # 계좌 차단기 (엔진, KIS equity 기준 종가 MTM) — _exit_held(stop/take) 통과
        # 보유분 평가손실 ≥ account_stop_pct×equity면 청산 (ADR 0008 슬라이스 4).
        if params.account_stop_pct is not None:
            out_rows.extend(
                self._apply_account_breaker_paper(
                    tc, ledger, context, params, held
                )
            )
        # 진입 단계 — 공유 select_entries(보유분 배제)로 1종목 선택·매수.
        out_rows.extend(
            self._enter_top1(sub_runner, tc, ledger, context, params, held)
        )
        # Q4: 끝까지 완주한 뒤에만 거래일 마킹(시작 마킹 금지 — crash가
        # 거래일을 "처리됨"에 가둬 포지션 미관리·누락 은폐).
        ledger.mark_trade_day_processed(today)
        # 라이브 모니터링 buffer flush — 1/1 일 progress가 마지막 emit 보장.
        # 실테스트는 빈도가 낮아 throttle 무영향, 백테스트 sim_adapter는
        # 자체 영업일 progress emit로 이미 flush.
        report_progress(1, 1, label=today.isoformat(), unit="일")
        return pd.DataFrame(out_rows, columns=self._RESULT_COLS)

    def _dedup_already_ordered(self, ledger, tc, today, ticker: str) -> bool:
        """(거래일,종목) 주문을 또 낼 것인가의 부정 — 로컬 의도 ∪ KIS 당일
        ccld(OR). 로컬은 거부 포함 권위적(재시도/은폐 0), KIS ccld는 crash로
        로컬 기록 못 한 제출의 안전망 (ADR 0005 개정 S3).

        세 번째 겹(ADR 0005 개정 2026-08-18) = **미집행 의도**. 발굴/발주가
        갈린 뒤로 "어제 판정했고 아직 안 산 종목"이라는 상태가 생겼는데, 그건
        KIS 잔고에도 당일 ccld에도 없어 앞의 두 겹을 전부 통과한다.
        """
        return (
            ledger.was_ordered(today, ticker)
            or ledger.has_open_intent(ticker)
            or tc.has_order_today(ticker)
        )

    def _submit_and_record(
        self,
        tc,
        ledger,
        today,
        ticker: str,
        side: str,
        qty: int,
        order_fn,
        *,
        defer: bool = False,
        reason: str = "",
        plan_price: float | None = None,
        size_multiplier: float | None = None,
        params: TradeParams | None = None,
    ) -> dict[str, Any]:
        """주문 제출 + 제출 후 원장 기록(거부 포함). 거부(DataSourceError)는
        가정 체결 없이 status=rejected로 표면화하고 재시도·은폐하지 않는다
        — 거부도 기록해 같은 (거래일,종목) 재발주를 차단(ADR 0005 개정
        S3; 지속 실패 중지 정책은 S4·ADR 0004 transport).

        ``defer=True``(무인 발굴 잡)면 **주문을 내지 않고** 원장에 ``pending``
        의도만 적는다. 여기서 ``submitted``라고 적고 넘어가는 대신 상태를
        따로 두는 이유가 원장의 정직함이다 — 화면과 알림이 "냈다"와
        "내기로 했다"를 구분하지 못하면 무인 매매 기록이 거짓이 된다
        (ADR 0005 개정 S5의 의도/체결 분리와 같은 원칙).
        """
        if defer:
            ledger.record_pending_intent(
                today,
                ticker,
                side,
                qty,
                reason=reason,
                plan_price=plan_price,
                size_multiplier=size_multiplier,
                max_positions=params.max_positions if params else None,
                commission_pct=params.commission_pct if params else None,
            )
            return {
                "order_no": "",
                "filled_qty": 0,
                "avg_price": 0.0,
                "status": "pending",
            }
        try:
            od = order_fn(ticker, qty)
        except DataSourceError:
            ledger.record_order(today, ticker, side, qty, "", "rejected")
            return {
                "order_no": "",
                "filled_qty": 0,
                "avg_price": 0.0,
                "status": "rejected",
            }
        order_no = str(od.get("output", {}).get("ODNO", ""))
        ledger.record_order(today, ticker, side, qty, order_no, "submitted")
        fill = tc.inquire_order_fill(order_no)
        return {
            "order_no": fill["order_no"],
            "filled_qty": fill["filled_qty"],
            "avg_price": fill["avg_price"],
            "status": fill["status"],
        }

    def _exit_held(
        self, tc, ledger, context: ExecutionContext, params: TradeParams,
        held: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        ds = context.data_source
        if ds is None:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실테스트 청산은 ExecutionContext.data_source(일봉 "
                    "조회용)가 필요합니다."
                ),
            )
        today = context.now()
        rows: list[dict[str, Any]] = []
        for pos in held:
            ticker = str(pos["ticker"])
            ohlcv = ds.get_ohlcv([ticker], today, today)
            if len(ohlcv) == 0:
                continue  # 데이터 없음(정지 등) — 다음 실행 재시도
            r = ohlcv.iloc[0]
            bar = Bar(
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
            )
            intent = decide_exit(
                entry_price=float(pos["avg_price"]),
                bar=bar,
                days_held=0,
                stop_loss_pct=params.stop_loss_pct,
                take_profit_pct=params.take_profit_pct,
                hold_days=None,  # time 청산은 S3 (KIS 잔고에 entry_date 無)
            )
            if intent is None:
                continue
            if self._dedup_already_ordered(ledger, tc, today, ticker):
                continue  # 그날 그 종목 이미 주문함 — 중복 발주 0
            res = self._submit_and_record(
                tc, ledger, today, ticker, "sell", int(pos["qty"]),
                tc.order_cash_sell,
                defer=context.defer_orders,
                reason=intent.reason,
                plan_price=bar.close,
                params=params,
            )
            rows.append(
                {
                    "action": "청산",
                    "ticker": ticker,
                    "ordered_qty": int(pos["qty"]),
                    "filled_qty": res["filled_qty"],
                    "avg_price": res["avg_price"],
                    "order_no": res["order_no"],
                    "status": res["status"],
                    "reason": intent.reason,
                }
            )
            report_partial_trades(
                [
                    {
                        "action": "청산",
                        "ticker": ticker,
                        "name": None,
                        "date": today.isoformat(),
                        "price": float(res["avg_price"]),
                        "qty": int(pos["qty"]),
                        "reason": intent.reason,
                    }
                ]
            )
        return rows

    def _apply_account_breaker_paper(
        self, tc, ledger, context: ExecutionContext, params: TradeParams,
        held: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """실테스트 종가 MTM 계좌 차단기 (ADR 0008 슬라이스 4). _exit_held(stop/take)
        통과 보유분을 KIS equity 기준 당일 종가에 평가 — 한 종목 평가손실 ≥
        account_stop_pct×equity면 시장가 청산. 백테스트 ``_apply_account_breaker``와
        동형(자본 출처만 KIS 잔고). 당일 이미 주문한 종목은 dedup으로 재발주 0.
        """
        ds = context.data_source
        if ds is None:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실테스트 계좌 차단기는 ExecutionContext.data_source(종가 "
                    "조회용)가 필요합니다."
                ),
            )
        today = context.now()
        equity = tc.inquire_cash_balance()["equity"]
        if equity <= 0:
            return []
        threshold = params.account_stop_pct * equity
        rows: list[dict[str, Any]] = []
        for pos in held:
            ticker = str(pos["ticker"])
            if self._dedup_already_ordered(ledger, tc, today, ticker):
                continue  # _exit_held가 이미 청산했거나 당일 주문함 — 재발주 0
            ohlcv = ds.get_ohlcv([ticker], today, today)
            if len(ohlcv) == 0:
                continue  # 데이터 없음(정지 등) — 다음 실행 재시도
            close = float(ohlcv.iloc[0]["close"])
            loss = (float(pos["avg_price"]) - close) * int(pos["qty"])
            if loss < threshold:
                continue
            res = self._submit_and_record(
                tc, ledger, today, ticker, "sell", int(pos["qty"]),
                tc.order_cash_sell,
                defer=context.defer_orders,
                reason="account_block",
                plan_price=close,
                params=params,
            )
            rows.append(
                {
                    "action": "청산",
                    "ticker": ticker,
                    "ordered_qty": int(pos["qty"]),
                    "filled_qty": res["filled_qty"],
                    "avg_price": res["avg_price"],
                    "order_no": res["order_no"],
                    "status": res["status"],
                    "reason": "account_block",
                }
            )
            report_partial_trades(
                [
                    {
                        "action": "청산",
                        "ticker": ticker,
                        "name": None,
                        "date": today.isoformat(),
                        "price": float(res["avg_price"]),
                        "qty": int(pos["qty"]),
                        "reason": "account_block",
                    }
                ]
            )
        return rows

    def _enter_top1(
        self, sub_runner, tc, ledger, context: ExecutionContext,
        params: TradeParams, held: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        today = context.now()
        result = sub_runner.run_at(today)
        # 라이브 깔때기 — 그 영업일 sub-pipeline 노드별 통과 행 수
        # (Trade Monitor 모달 "노드 카운트" 탭). 실테스트는 매일 1회.
        report_daily_node_counts(
            today.isoformat(),
            [
                {"node_id": nid, "count": len(rows)}
                for nid, rows in result.node_results.items()
            ],
        )
        rows = (
            result.node_results.get(result.terminal_node_ids[0], [])
            if result.terminal_node_ids
            else []
        )
        # 진입 선택 = 공유 규칙 엔진. 보유 종목(KIS 진실)은 엔진이
        # 구조적으로 배제 — sim/live 드리프트 0(ADR 0005 개정 S3).
        # max_positions - 보유 수 만큼 슬롯 (백테스트와 동형).
        slots = max(0, (params.max_positions or 1) - len(held))
        selected = select_entries(
            rows=rows,
            sort_by_column=params.sort_by_column,
            slots=slots,
            exclude_tickers={str(p["ticker"]) for p in held},
        )
        if not selected:
            return []
        # 자본 출처 = KIS 모의계좌 잔고 (ADR 0005 §14: KIS=진실원본).
        # sizing 정책 = 공유 decide_qty (백테스트와 동일 공식, ADR 0005 §sizing).
        cash_summary = tc.inquire_cash_balance()
        ds = context.data_source
        if ds is None:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실테스트 진입 sizing은 ExecutionContext.data_source(D 종가 "
                    "조회용)가 필요합니다."
                ),
            )
        out_rows: list[dict[str, Any]] = []
        for cand in selected:
            ticker = str(cand["ticker"])
            if self._dedup_already_ordered(ledger, tc, today, ticker):
                continue  # 그날 그 종목 이미 주문함 — 중복 발주 0
            # sizing 기준가 = D 종가 (발굴일 OHLCV close). 익일 시가 슬리피지는
            # commission_pct 안전마진이 흡수 (ADR 0005 §sizing).
            ohlcv = ds.get_ohlcv([ticker], today, today)
            if len(ohlcv) == 0:
                continue  # 발굴일 일봉 없음 (정지 등) — 다음 영업일 재시도
            entry_price = float(ohlcv.iloc[0]["close"])
            multiplier = _weight_multiplier(cand)
            qty = decide_qty(
                equity=cash_summary["equity"],
                cash=cash_summary["cash"],
                entry_price=entry_price,
                max_positions=int(params.max_positions or 1),
                commission_pct=params.commission_pct,
                size_multiplier=multiplier,
            )
            if qty < 1:
                # 현금 부족 / 단가 너무 높음 — skip + 표면화 (은폐 금지).
                skip_reason = (
                    f"decide_qty=0 (cash={cash_summary['cash']:.0f}, "
                    f"equity={cash_summary['equity']:.0f}, "
                    f"price={entry_price:.0f})"
                )
                out_rows.append(
                    {
                        "action": "진입_skip",
                        "ticker": ticker,
                        "ordered_qty": 0,
                        "filled_qty": 0,
                        "avg_price": 0.0,
                        "order_no": "",
                        "status": "insufficient_cash",
                        "reason": skip_reason,
                    }
                )
                report_partial_trades(
                    [
                        {
                            "action": "진입_skip",
                            "ticker": ticker,
                            "name": None,
                            "date": today.isoformat(),
                            "price": entry_price,
                            "qty": 0,
                            "reason": skip_reason,
                        }
                    ]
                )
                continue
            res = self._submit_and_record(
                tc, ledger, today, ticker, "buy", qty, tc.order_cash_buy,
                defer=context.defer_orders,
                reason=_entry_reason(cand, params),
                plan_price=entry_price,
                size_multiplier=multiplier,
                params=params,
            )
            out_rows.append(
                {
                    "action": "진입",
                    "ticker": ticker,
                    "ordered_qty": qty,
                    "filled_qty": res["filled_qty"],
                    "avg_price": res["avg_price"],
                    "order_no": res["order_no"],
                    "status": res["status"],
                    "reason": "",
                }
            )
            report_partial_trades(
                [
                    {
                        "action": "진입",
                        "ticker": ticker,
                        "name": None,
                        "date": today.isoformat(),
                        "price": float(res["avg_price"]) or entry_price,
                        "qty": qty,
                        "reason": "",
                    }
                ]
            )
            # 다음 종목 sizing을 위해 현금 차감 (보수적 추정 — 실 체결과
            # 미세 차이는 다음 거래일 재조회로 자가치유, ADR 0005 §14).
            cash_summary["cash"] -= qty * entry_price * (1.0 + params.commission_pct)
        return out_rows
