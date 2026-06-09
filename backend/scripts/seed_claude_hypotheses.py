"""Slice 4 — Claude–Canvas 첫 활용 (claude-canvas-sync/04).

가설 1·2번 PipelineSpec을 ``claude/*`` 워크스페이스로 시드. 사용자가 프론트 헤더
드롭다운에서 *Claude 캔버스* 그룹에서 선택해 캔버스로 불러와 백테스트 실행.

idempotent — 같은 이름 PUT은 upsert (updated_at 갱신, created_at 유지). 반복 실행 안전.

사용:
    cd backend && .venv/Scripts/python.exe scripts/seed_claude_hypotheses.py

전제: ``.cache/workspaces/claude/`` 에 직접 쓴다 — backend lifespan 없이 in-process.
프론트가 동작 중이면 *WebSocket push가 발생하지 않음* (broker가 lifespan 동안에만 live).
즉 사용자가 push 알림을 받으려면 *backend 띄운 상태에서* ``PUT /workspaces/...`` HTTP
호출이 필요. 본 시드 script는 *오프라인 시드*이며 backend가 다음 기동 시 새 파일을 LIST에
포함한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

from swing_trader.nodes import EdgeSpec, NodeSpec, PipelineSpec
from swing_trader.workspaces import WorkspaceStore

# Windows 기본 cp949에서 한글/em-dash 출력 — utf-8로 재구성.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HYPOTHESES = [
    {
        "name": "h1-breakout-momentum",
        "label": "돌파 모멘텀 (가설 1)",
        "description": (
            "전체 시장 → 시가총액 대/중 → 박스권(60일) 5% 돌파 + 거래량 급증(20일 2.0x) "
            "→ 거래량 점수 ≥ 60 → 백테스트(5일 보유, 손절 -3%, 익절 +5%, max_positions=5). "
            "직관: '박스권 뚫고 거래량 터진 종목 = 누군가 본격 매집 중'. "
            "2024-01-01 ~ 2025-12-31 기간."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                NodeSpec(
                    id="src",
                    type="all_market_source",
                    params={"include_kosdaq": False},
                ),
                NodeSpec(
                    id="size",
                    type="market_cap_size_filter",
                    params={"sizes": ["large", "mid"]},
                ),
                NodeSpec(
                    id="box",
                    type="box_breakout_filter",
                    params={"box_period": 60, "breakout_pct": 5.0},
                ),
                NodeSpec(
                    id="vol_surge",
                    type="volume_surge_filter",
                    params={"avg_period": 20, "multiplier": 2.0},
                ),
                NodeSpec(
                    id="vol_score",
                    type="volume_score",
                    params={"avg_period": 20},
                ),
                NodeSpec(
                    id="threshold",
                    type="score_threshold_filter",
                    params={"column": "score_volume", "threshold": 60.0},
                ),
                NodeSpec(
                    id="bt",
                    type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2025-12-31",
                        "max_positions": 5,
                        "entry_rule": "next_day_open",
                        "hold_days": 5,
                        "stop_loss_pct": 0.03,
                        "take_profit_pct": 0.05,
                        "sort_by_column": "score_volume",
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="box"),
                EdgeSpec(source="box", target="vol_surge"),
                EdgeSpec(source="vol_surge", target="vol_score"),
                EdgeSpec(source="vol_score", target="threshold"),
                EdgeSpec(source="threshold", target="bt"),
            ],
        ),
    },
    {
        "name": "h2-golden-cross-foreign",
        "label": "추세 전환 + 외국인 수급 (가설 2)",
        "description": (
            "전체 시장 → 시가총액 대형 → 골든크로스(5/20, 3일 이내 발생) + 외국인 3일 연속 "
            "순매수(≥10억) → 모멘텀 점수 ≥ 50 → 백테스트(7일 보유, 손절 -4%, max_positions=5). "
            "직관: '큰손이 추세 전환을 인정'. "
            "**KRX 회원 인증 필요** — 백엔드 .env에 `KRX_ID`/`KRX_PW` 설정 후 실행 가능 "
            "(외국인 데이터). 미설정 환경에서는 백테스트 시 명확한 에러 발생."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                NodeSpec(
                    id="src",
                    type="all_market_source",
                    params={"include_kosdaq": False},
                ),
                NodeSpec(
                    id="size",
                    type="market_cap_size_filter",
                    params={"sizes": ["large"]},
                ),
                NodeSpec(
                    id="gc",
                    type="golden_cross_filter",
                    params={"short": 5, "long": 20, "within_days": 3},
                ),
                NodeSpec(
                    id="foreign",
                    type="foreign_net_buy_filter",
                    params={
                        "consecutive_days": 3,
                        "min_amount": 1_000_000_000,
                    },
                ),
                NodeSpec(
                    id="mom",
                    type="momentum_score",
                    params={"period": 20},
                ),
                NodeSpec(
                    id="threshold",
                    type="score_threshold_filter",
                    params={"column": "score_momentum", "threshold": 50.0},
                ),
                NodeSpec(
                    id="bt",
                    type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2025-12-31",
                        "max_positions": 5,
                        "entry_rule": "next_day_open",
                        "hold_days": 7,
                        "stop_loss_pct": 0.04,
                        "sort_by_column": "score_momentum",
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="gc"),
                EdgeSpec(source="gc", target="foreign"),
                EdgeSpec(source="foreign", target="mom"),
                EdgeSpec(source="mom", target="threshold"),
                EdgeSpec(source="threshold", target="bt"),
            ],
        ),
    },
    {
        "name": "jeonhwang-v1",
        "label": "전황 대형주 추세추종 v1",
        "description": (
            "이종호(전황) 『대형주 추세추종 투자법칙』 방법론의 1차 자동화 가설 "
            "(jeonhwang-method 이슈 04). 코스피 대/중형주 → 시황(지수 50일선 위) "
            "→ 60/120 이평 정배열 → 거래대금 ≥100억 → 기관 3일연속 순매수(≥10억) "
            "→ 상대강도(지수 대비, 20일) ≥ 0 → 저변동성(일간 변동성 5% 이하) "
            "→ 백테스트(손절 -3%, 익절 +5%, 보유 10일, max_positions=3, "
            "상대강도 상위 정렬). 종목선정 6조건 중 자동화 가능분(①이평 ②거래대금 "
            "③상대강도 + 시황·수급·저변동성)을 노드 조합만으로 표현. 재료·이슈(⑥)와 "
            "섹터(④⑤)는 후속 이슈. 1차 시범 기간 2024-01-01~2024-03-31 — "
            "'거래 0건이 아닌 정상 결과'가 1차 목표. 임계값은 결과 보고 조정."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                NodeSpec(
                    id="src",
                    type="all_market_source",
                    params={"include_kosdaq": False},
                ),
                NodeSpec(
                    id="size",
                    type="market_cap_size_filter",
                    params={"sizes": ["large", "mid"]},
                ),
                NodeSpec(
                    id="trend",
                    type="market_trend_filter",
                    params={
                        "index": "KOSPI",
                        "ma_period": 50,
                        "direction": "above",
                    },
                ),
                NodeSpec(
                    id="ma",
                    type="moving_average_aligned_filter",
                    params={"short": 20, "mid": 60, "long": 120},
                ),
                NodeSpec(
                    id="value",
                    type="trading_value_threshold_filter",
                    params={"avg_period": 5, "min_value": 10_000_000_000},
                ),
                NodeSpec(
                    id="inst",
                    type="institution_net_buy_filter",
                    params={
                        "consecutive_days": 3,
                        "min_amount": 1_000_000_000,
                    },
                ),
                NodeSpec(
                    id="rs_score",
                    type="relative_strength_score",
                    params={"index": "KOSPI", "period": 20},
                ),
                NodeSpec(
                    id="rs_cut",
                    type="score_threshold_filter",
                    params={"column": "score_rel_strength", "threshold": 0.0},
                ),
                NodeSpec(
                    id="vol_score",
                    type="volatility_score",
                    params={"period": 20},
                ),
                NodeSpec(
                    id="vol_cut",
                    type="score_threshold_filter",
                    params={"column": "score_volatility", "threshold": -0.05},
                ),
                NodeSpec(
                    id="bt",
                    type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2024-03-31",
                        "max_positions": 3,
                        "entry_rule": "next_day_open",
                        "hold_days": 10,
                        "stop_loss_pct": 0.03,
                        "take_profit_pct": 0.05,
                        "sort_by_column": "score_rel_strength",
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="trend"),
                EdgeSpec(source="trend", target="ma"),
                EdgeSpec(source="ma", target="value"),
                EdgeSpec(source="value", target="inst"),
                EdgeSpec(source="inst", target="rs_score"),
                EdgeSpec(source="rs_score", target="rs_cut"),
                EdgeSpec(source="rs_cut", target="vol_score"),
                EdgeSpec(source="vol_score", target="vol_cut"),
                EdgeSpec(source="vol_cut", target="bt"),
            ],
        ),
    },
    {
        "name": "jeonhwang-watchlist-v1",
        "label": "전황 watchlist 4역할 v1",
        "description": (
            "전황 방법론을 4역할(발굴/타점/퇴출) watchlist 파이프라인으로 표현 "
            "(ADR 0008, watchlist-state-engine 슬라이스 1·2). "
            "발굴=대/중형 + 60/120 정배열 + 거래대금 ≥100억 "
            "+ 상대강도(지수 대비, 20일) ≥0 → watchlist 등록. "
            "타점=watchlist 중 시황(지수 20일선 위 — 약세장이면 진입 OFF·watchlist 계속) "
            "+ 단기선(10일) 되돌림 + 변동성 수축(비율 ≤0.8) → 진입. "
            "퇴출=watchlist 중 20일선 이탈 OR 변동성 이탈(비율 ≥2.0) → 관심종목 제거. "
            "청산=손절 -3%/익절 +5%/보유 10일(청산 노드, 슬라이스 3 — Trade의 같은 "
            "파라미터는 청산 포트 배선 시 미사용 폴백). "
            "max_positions=3, 상대강도 상위 정렬. 임시값 1차 — 2차 백테스트 최적화 대기. "
            "시범 2024-01-01~03-31. 라이브 검증: backend+frontend 띄워 헤더 드롭다운 "
            "'Claude 캔버스'에서 선택 후 실행."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                # ── 발굴 (target_port 미지정 = 발굴) ──
                NodeSpec(id="src", type="all_market_source", params={"include_kosdaq": False}),
                NodeSpec(id="size", type="market_cap_size_filter", params={"sizes": ["large", "mid"]}),
                NodeSpec(
                    id="ma", type="moving_average_aligned_filter",
                    params={"short": 20, "mid": 60, "long": 120},
                ),
                NodeSpec(
                    id="value", type="trading_value_threshold_filter",
                    params={"avg_period": 5, "min_value": 10_000_000_000},
                ),
                NodeSpec(id="rs_score", type="relative_strength_score", params={"index": "KOSPI", "period": 20}),
                NodeSpec(
                    id="rs_cut", type="score_threshold_filter",
                    params={"column": "score_rel_strength", "threshold": 0.0},
                ),
                # ── 타점: 시황 게이트 + watchlist 단기선 되돌림 + 변동성 수축 ──
                NodeSpec(id="wl_t", type="watchlist_source"),
                NodeSpec(
                    id="trend_t", type="market_trend_filter",
                    params={"index": "KOSPI", "ma_period": 20, "direction": "above"},
                ),
                NodeSpec(
                    id="pullback", type="price_vs_ma_filter",
                    params={"ma_period": 10, "direction": "below"},
                ),
                NodeSpec(id="vr_t", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_t", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 0.8, "comparison": "lte"},
                ),
                # ── 퇴출: watchlist 20일선 이탈 OR 변동성 이탈 ──
                NodeSpec(id="wl_e", type="watchlist_source"),
                NodeSpec(
                    id="ma20", type="price_vs_ma_filter",
                    params={"ma_period": 20, "direction": "below"},
                ),
                NodeSpec(id="vr_e", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_e", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 2.0, "comparison": "gte"},
                ),
                NodeSpec(id="exit_or", type="set_combine", params={"mode": "OR"}),
                # ── 청산: positions 손절/익절/시간 (슬라이스 3) ──
                NodeSpec(id="pos", type="positions_source"),
                NodeSpec(
                    id="liq",
                    type="liquidation_signal",
                    params={"stop_loss_pct": 0.03, "take_profit_pct": 0.05, "hold_days": 10},
                ),
                # ── Trade 메타노드 (4역할 수신) ──
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2024-03-31",
                        "max_positions": 3,
                        "entry_rule": "next_day_open",
                        "hold_days": 10,
                        "stop_loss_pct": 0.03,
                        "take_profit_pct": 0.05,
                        "sort_by_column": "score_rel_strength",
                    },
                ),
            ],
            edges=[
                # 발굴 (시황은 타점 게이트로 이동 — 약세장에도 watchlist 계속)
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="ma"),
                EdgeSpec(source="ma", target="value"),
                EdgeSpec(source="value", target="rs_score"),
                EdgeSpec(source="rs_score", target="rs_cut"),
                EdgeSpec(source="rs_cut", target="trade"),  # 발굴 포트
                # 타점
                EdgeSpec(source="wl_t", target="trend_t"),
                EdgeSpec(source="trend_t", target="pullback"),
                EdgeSpec(source="pullback", target="vr_t"),
                EdgeSpec(source="vr_t", target="vr_cut_t"),
                EdgeSpec(source="vr_cut_t", target="trade", target_port="타점"),
                # 퇴출 (20일선 이탈 OR 변동성 이탈)
                EdgeSpec(source="wl_e", target="ma20"),
                EdgeSpec(source="wl_e", target="vr_e"),
                EdgeSpec(source="vr_e", target="vr_cut_e"),
                EdgeSpec(source="ma20", target="exit_or"),
                EdgeSpec(source="vr_cut_e", target="exit_or"),
                EdgeSpec(source="exit_or", target="trade", target_port="퇴출"),
                # 청산
                EdgeSpec(source="pos", target="liq"),
                EdgeSpec(source="liq", target="trade", target_port="청산"),
            ],
        ),
    },
    {
        "name": "jeonhwang-watchlist-sizing-v1",
        "label": "전황 watchlist 4역할 + 비중 + 섹터 v1",
        "description": (
            "jeonhwang-watchlist-v1에 **비중(sizing)**을 더한 변종 (ADR 0008 슬라이스 4, "
            "책 5층). 발굴 끝에 비중 배율 노드(size_weight_score)를 끼워 변동성 반비례 "
            "비중을 부여 — 저변동성 종목에 큰 비중(목표 일변동성 2%, 배율 0.5~2.0배). "
            "엔진이 균등몫(자본÷max_positions)에 배율을 곱해 매수(decide_qty). + 계좌 10% "
            "차단기(account_stop_pct=0.10): 한 종목 평가손실이 계좌의 10%에 달하면 종가 청산. "
            "자본 레이어 활성(initial_capital 1,000만) — 비중·차단기는 자본 모델 전용. "
            "**ON/OFF 비교**: 이 워크스페이스에서 size_weight 노드만 떼면 같은 자본 레이어의 "
            "균등판 — 비중 기여도를 분리 측정(설계문서 §3.5). 임시값 1차, 2차 백테스트 최적화 대기."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                # ── 발굴 (+ 비중 배율 노드) ──
                NodeSpec(id="src", type="all_market_source", params={"include_kosdaq": False}),
                NodeSpec(id="size", type="market_cap_size_filter", params={"sizes": ["large", "mid"]}),
                NodeSpec(
                    id="ma", type="moving_average_aligned_filter",
                    params={"short": 20, "mid": 60, "long": 120},
                ),
                NodeSpec(
                    id="value", type="trading_value_threshold_filter",
                    params={"avg_period": 5, "min_value": 10_000_000_000},
                ),
                NodeSpec(id="rs_score", type="relative_strength_score", params={"index": "KOSPI", "period": 20}),
                NodeSpec(
                    id="rs_cut", type="score_threshold_filter",
                    params={"column": "score_rel_strength", "threshold": 0.0},
                ),
                NodeSpec(
                    id="sector", type="sector_trend_filter",
                    params={"short": 60, "long": 120, "require_slope": True, "slope_period": 20},
                ),
                NodeSpec(
                    id="sector_mom", type="sector_momentum_filter",
                    params={"period": 20, "top_n": 3},
                ),
                NodeSpec(
                    id="size_weight", type="size_weight_score",
                    params={"target_volatility": 0.02, "floor": 0.5, "cap": 2.0, "period": 20},
                ),
                # ── 타점: 시황 게이트 + 과열제외(A35) + watchlist 단기선 되돌림 + 변동성 수축 ──
                NodeSpec(id="wl_t", type="watchlist_source"),
                NodeSpec(
                    id="trend_t", type="market_trend_filter",
                    params={"index": "KOSPI", "ma_period": 20, "direction": "above"},
                ),
                NodeSpec(
                    id="overheat", type="overheat_filter",
                    params={"enabled": True, "lookback_days": 20, "max_return_pct": 35.0},
                ),
                NodeSpec(
                    id="pullback", type="price_vs_ma_filter",
                    params={"ma_period": 10, "direction": "below"},
                ),
                NodeSpec(id="vr_t", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_t", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 0.8, "comparison": "lte"},
                ),
                # ── 퇴출: watchlist 20일선 이탈 OR 변동성 이탈 ──
                NodeSpec(id="wl_e", type="watchlist_source"),
                NodeSpec(
                    id="ma20", type="price_vs_ma_filter",
                    params={"ma_period": 20, "direction": "below"},
                ),
                NodeSpec(id="vr_e", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_e", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 2.0, "comparison": "gte"},
                ),
                NodeSpec(id="exit_or", type="set_combine", params={"mode": "OR"}),
                # ── 청산: positions 손절/익절/시간 ──
                NodeSpec(id="pos", type="positions_source"),
                NodeSpec(
                    id="liq",
                    type="liquidation_signal",
                    params={
                        # 책 충실 (전황 손익비 p158·손절 3겹, ADR 0008 슬라이스 5):
                        # 2~5% 익절 빈도 누적('큰 한 방' 아님) + 3~5% 고정 손절②
                        # + 변동성 이탈①(평소 N배). 계좌 10%③는 엔진. ma_break/disaster는
                        # 노드 옵션이나 전황엔 미배선(책에 없음 — 20일선은 watchlist 퇴출에).
                        # 손절 0.05 = 슬6 그리드 최적·슬7 검증 기준값(운영 고정 아님).
                        "stop_loss_pct": 0.05,
                        "take_profit_pct": 0.05,
                        "vol_short_period": 5,
                        "vol_long_period": 20,
                        "vol_exit_ratio": 2.0,
                    },
                ),
                # ── Trade 메타노드 (+ 자본 레이어 + 계좌 차단기) ──
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2024-03-31",
                        "max_positions": 3,
                        "entry_rule": "next_day_open",
                        "hold_days": 10,
                        "stop_loss_pct": 0.05,
                        "take_profit_pct": 0.05,
                        "sort_by_column": "score_rel_strength",
                        "initial_capital": 10_000_000,
                        "account_stop_pct": 0.10,
                    },
                ),
            ],
            edges=[
                # 발굴 (rs_cut → 비중 배율 → 발굴 포트)
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="ma"),
                EdgeSpec(source="ma", target="value"),
                EdgeSpec(source="value", target="rs_score"),
                EdgeSpec(source="rs_score", target="rs_cut"),
                EdgeSpec(source="rs_cut", target="sector"),
                EdgeSpec(source="sector", target="sector_mom"),
                EdgeSpec(source="sector_mom", target="size_weight"),
                EdgeSpec(source="size_weight", target="trade"),  # 발굴 포트
                # 타점 (시황 → 과열제외 A35 → 눌림 → 변동성수축)
                EdgeSpec(source="wl_t", target="trend_t"),
                EdgeSpec(source="trend_t", target="overheat"),
                EdgeSpec(source="overheat", target="pullback"),
                EdgeSpec(source="pullback", target="vr_t"),
                EdgeSpec(source="vr_t", target="vr_cut_t"),
                EdgeSpec(source="vr_cut_t", target="trade", target_port="타점"),
                # 퇴출 (20일선 이탈 OR 변동성 이탈)
                EdgeSpec(source="wl_e", target="ma20"),
                EdgeSpec(source="wl_e", target="vr_e"),
                EdgeSpec(source="vr_e", target="vr_cut_e"),
                EdgeSpec(source="ma20", target="exit_or"),
                EdgeSpec(source="vr_cut_e", target="exit_or"),
                EdgeSpec(source="exit_or", target="trade", target_port="퇴출"),
                # 청산
                EdgeSpec(source="pos", target="liq"),
                EdgeSpec(source="liq", target="trade", target_port="청산"),
            ],
        ),
    },
    {
        "name": "jeonhwang-6layer-v1",
        "label": "전황 6층 완전체 (+ ⑥ LLM 이슈) v1",
        "description": (
            "jeonhwang-watchlist-sizing-v1에 **⑥ LLM 이슈 노드**를 더한 6층 완전체 "
            "(ADR 0009, 책 6층). 발굴 끝(sector_mom 뒤)에 issue_score(claude -p 호재성 "
            "판단, DART 공시 제목 → 0~100) → score_issue ≥40 필터로 악재 배제. 무이슈"
            "(공시 0건)는 중립 50 통과 — 추세추종은 이슈 없어도 추세로 산다. **⑥ ON** — "
            "sizing-v1(⑥ OFF)과 비교해 이슈 노드 기여도를 분리(비중 ON/OFF 패턴 동형). "
            "⚠️ 첫 백테스트는 발굴 통과분×시점만큼 claude -p 호출(무이슈 단축·캐시 후 0). "
            "임시값 1차 — 2차 백테스트 최적화 대기. 시범 2024-01-01~03-31."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                # ── 발굴 (+ ⑥ 이슈 + 비중 배율) ──
                NodeSpec(id="src", type="all_market_source", params={"include_kosdaq": False}),
                NodeSpec(id="size", type="market_cap_size_filter", params={"sizes": ["large", "mid"]}),
                NodeSpec(
                    id="ma", type="moving_average_aligned_filter",
                    params={"short": 20, "mid": 60, "long": 120},
                ),
                NodeSpec(
                    id="value", type="trading_value_threshold_filter",
                    params={"avg_period": 5, "min_value": 10_000_000_000},
                ),
                NodeSpec(id="rs_score", type="relative_strength_score", params={"index": "KOSPI", "period": 20}),
                NodeSpec(
                    id="rs_cut", type="score_threshold_filter",
                    params={"column": "score_rel_strength", "threshold": 0.0},
                ),
                NodeSpec(
                    id="sector", type="sector_trend_filter",
                    params={"short": 60, "long": 120, "require_slope": True, "slope_period": 20},
                ),
                NodeSpec(
                    id="sector_mom", type="sector_momentum_filter",
                    params={"period": 20, "top_n": 3},
                ),
                # ⑥ LLM 이슈 — 발굴 맨 끝(필터 통과 소수만 판단 → claude -p 호출 최소)
                NodeSpec(id="issue", type="issue_score", params={"lookback_days": 90}),
                NodeSpec(
                    id="issue_cut", type="score_threshold_filter",
                    params={"column": "score_issue", "threshold": 40.0, "comparison": "gte"},
                ),
                NodeSpec(
                    id="size_weight", type="size_weight_score",
                    params={"target_volatility": 0.02, "floor": 0.5, "cap": 2.0, "period": 20},
                ),
                # ── 타점: 시황 게이트 + 과열제외(A35) + watchlist 단기선 되돌림 + 변동성 수축 ──
                NodeSpec(id="wl_t", type="watchlist_source"),
                NodeSpec(
                    id="trend_t", type="market_trend_filter",
                    params={"index": "KOSPI", "ma_period": 20, "direction": "above"},
                ),
                NodeSpec(
                    id="overheat", type="overheat_filter",
                    params={"enabled": True, "lookback_days": 20, "max_return_pct": 35.0},
                ),
                NodeSpec(
                    id="pullback", type="price_vs_ma_filter",
                    params={"ma_period": 10, "direction": "below"},
                ),
                NodeSpec(id="vr_t", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_t", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 0.8, "comparison": "lte"},
                ),
                # ── 퇴출: watchlist 20일선 이탈 OR 변동성 이탈 ──
                NodeSpec(id="wl_e", type="watchlist_source"),
                NodeSpec(
                    id="ma20", type="price_vs_ma_filter",
                    params={"ma_period": 20, "direction": "below"},
                ),
                NodeSpec(id="vr_e", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_e", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 2.0, "comparison": "gte"},
                ),
                NodeSpec(id="exit_or", type="set_combine", params={"mode": "OR"}),
                # ── 청산: positions 손절/익절/시간 ──
                NodeSpec(id="pos", type="positions_source"),
                NodeSpec(
                    id="liq",
                    type="liquidation_signal",
                    params={
                        # 책 충실 (전황 손익비 p158·손절 3겹, ADR 0008 슬라이스 5):
                        # 2~5% 익절 빈도 누적('큰 한 방' 아님) + 3~5% 고정 손절②
                        # + 변동성 이탈①(평소 N배). 계좌 10%③는 엔진. ma_break/disaster는
                        # 노드 옵션이나 전황엔 미배선(책에 없음 — 20일선은 watchlist 퇴출에).
                        # 손절 0.05 = 슬6 그리드 최적·슬7 검증 기준값(운영 고정 아님).
                        "stop_loss_pct": 0.05,
                        "take_profit_pct": 0.05,
                        "vol_short_period": 5,
                        "vol_long_period": 20,
                        "vol_exit_ratio": 2.0,
                    },
                ),
                # ── Trade 메타노드 (+ 자본 레이어 + 계좌 차단기) ──
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2024-03-31",
                        "max_positions": 3,
                        "entry_rule": "next_day_open",
                        "hold_days": 10,
                        "stop_loss_pct": 0.05,
                        "take_profit_pct": 0.05,
                        "sort_by_column": "score_rel_strength",
                        "initial_capital": 10_000_000,
                        "account_stop_pct": 0.10,
                    },
                ),
            ],
            edges=[
                # 발굴 (rs_cut → 섹터 → ⑥ 이슈 → 비중 배율 → 발굴 포트)
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="ma"),
                EdgeSpec(source="ma", target="value"),
                EdgeSpec(source="value", target="rs_score"),
                EdgeSpec(source="rs_score", target="rs_cut"),
                EdgeSpec(source="rs_cut", target="sector"),
                EdgeSpec(source="sector", target="sector_mom"),
                EdgeSpec(source="sector_mom", target="issue"),
                EdgeSpec(source="issue", target="issue_cut"),
                EdgeSpec(source="issue_cut", target="size_weight"),
                EdgeSpec(source="size_weight", target="trade"),  # 발굴 포트
                # 타점 (시황 → 과열제외 A35 → 눌림 → 변동성수축)
                EdgeSpec(source="wl_t", target="trend_t"),
                EdgeSpec(source="trend_t", target="overheat"),
                EdgeSpec(source="overheat", target="pullback"),
                EdgeSpec(source="pullback", target="vr_t"),
                EdgeSpec(source="vr_t", target="vr_cut_t"),
                EdgeSpec(source="vr_cut_t", target="trade", target_port="타점"),
                # 퇴출 (20일선 이탈 OR 변동성 이탈)
                EdgeSpec(source="wl_e", target="ma20"),
                EdgeSpec(source="wl_e", target="vr_e"),
                EdgeSpec(source="vr_e", target="vr_cut_e"),
                EdgeSpec(source="ma20", target="exit_or"),
                EdgeSpec(source="vr_cut_e", target="exit_or"),
                EdgeSpec(source="exit_or", target="trade", target_port="퇴출"),
                # 청산
                EdgeSpec(source="pos", target="liq"),
                EdgeSpec(source="liq", target="trade", target_port="청산"),
            ],
        ),
    },
    {
        "name": "jeonhwang-watchlist-sizing-regime-v1",
        "label": "전황 watchlist 4역할 + 비중 + 시황 3구간 배율 v1",
        "description": (
            "jeonhwang-watchlist-sizing-v1에 **시황 3구간 비중 배율**을 더한 변종 "
            "(ADR 0008 슬라이스 7, 책 시황 '비중·타점 조정 기준'). 타점 파이프라인 끝에 "
            "regime_weight_score를 끼워 코스피 지수 3구간(1번 정배열 20>60>120=배율 1.0 / "
            "2번 20일선 위·정배열 아님=0.8 / 3번 20일선 아래=0.0)에 따라 진입 비중을 차등 — "
            "약세 국면 사전 노출 축소(보유분은 청산규칙대로). 3번 진입 OFF는 기존 게이트"
            "(market_trend_filter above)가 담당, regime3은 중복 안전망. 엔진이 "
            "weight_size(변동성 반비례)×weight_regime(시황)을 곱해 균등몫에 적용. 손절 -5%/"
            "익절 +5%(슬6 손절5 확정·책 '3 or 5%'). **ON/OFF 비교**: sizing-v1(시황차등 OFF)과 "
            "대조해 시황 기여도 분리(비중·⑥ ON/OFF 패턴 동형). 2번 배율 0.8은 임시값 — 2차 "
            "그리드(0.7/0.8/0.9). 시범 2024-01-01~03-31."
        ),
        "spec_factory": lambda: PipelineSpec(
            nodes=[
                # ── 발굴 (+ 비중 배율 노드) — sizing-v1과 동일 ──
                NodeSpec(id="src", type="all_market_source", params={"include_kosdaq": False}),
                NodeSpec(id="size", type="market_cap_size_filter", params={"sizes": ["large", "mid"]}),
                NodeSpec(
                    id="ma", type="moving_average_aligned_filter",
                    params={"short": 20, "mid": 60, "long": 120},
                ),
                NodeSpec(
                    id="value", type="trading_value_threshold_filter",
                    params={"avg_period": 5, "min_value": 10_000_000_000},
                ),
                NodeSpec(id="rs_score", type="relative_strength_score", params={"index": "KOSPI", "period": 20}),
                NodeSpec(
                    id="rs_cut", type="score_threshold_filter",
                    params={"column": "score_rel_strength", "threshold": 0.0},
                ),
                NodeSpec(
                    id="sector", type="sector_trend_filter",
                    params={"short": 60, "long": 120, "require_slope": True, "slope_period": 20},
                ),
                NodeSpec(
                    id="sector_mom", type="sector_momentum_filter",
                    params={"period": 20, "top_n": 3},
                ),
                NodeSpec(
                    id="size_weight", type="size_weight_score",
                    params={"target_volatility": 0.02, "floor": 0.5, "cap": 2.0, "period": 20},
                ),
                # ── 타점: 시황 게이트 + watchlist 단기선 되돌림 + 변동성 수축 + 시황 구간 배율 ──
                NodeSpec(id="wl_t", type="watchlist_source"),
                NodeSpec(
                    id="trend_t", type="market_trend_filter",
                    params={"index": "KOSPI", "ma_period": 20, "direction": "above"},
                ),
                NodeSpec(
                    id="pullback", type="price_vs_ma_filter",
                    params={"ma_period": 10, "direction": "below"},
                ),
                NodeSpec(id="vr_t", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_t", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 0.8, "comparison": "lte"},
                ),
                # 시황 3구간 배율 (ADR 0008 슬라이스 7) — 타점 통과분에 weight_regime 부여
                NodeSpec(
                    id="regime_w", type="regime_weight_score",
                    params={
                        "index": "KOSPI", "short": 20, "mid": 60, "long": 120,
                        "regime1_weight": 1.0, "regime2_weight": 0.8, "regime3_weight": 0.0,
                    },
                ),
                # ── 퇴출: watchlist 20일선 이탈 OR 변동성 이탈 ──
                NodeSpec(id="wl_e", type="watchlist_source"),
                NodeSpec(
                    id="ma20", type="price_vs_ma_filter",
                    params={"ma_period": 20, "direction": "below"},
                ),
                NodeSpec(id="vr_e", type="volatility_ratio_score", params={"short_period": 5, "long_period": 20}),
                NodeSpec(
                    id="vr_cut_e", type="score_threshold_filter",
                    params={"column": "score_volatility_ratio", "threshold": 2.0, "comparison": "gte"},
                ),
                NodeSpec(id="exit_or", type="set_combine", params={"mode": "OR"}),
                # ── 청산: positions 손절/익절/시간 (책 충실 — 슬5·슬6) ──
                NodeSpec(id="pos", type="positions_source"),
                NodeSpec(
                    id="liq",
                    type="liquidation_signal",
                    params={
                        "stop_loss_pct": 0.05,
                        "take_profit_pct": 0.05,
                        "vol_short_period": 5,
                        "vol_long_period": 20,
                        "vol_exit_ratio": 2.0,
                    },
                ),
                # ── Trade 메타노드 (+ 자본 레이어 + 계좌 차단기) ──
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2024-01-01",
                        "end_date": "2024-03-31",
                        "max_positions": 3,
                        "entry_rule": "next_day_open",
                        "hold_days": 10,
                        "stop_loss_pct": 0.05,
                        "take_profit_pct": 0.05,
                        "sort_by_column": "score_rel_strength",
                        "initial_capital": 10_000_000,
                        "account_stop_pct": 0.10,
                    },
                ),
            ],
            edges=[
                # 발굴 (rs_cut → 섹터 → 비중 배율 → 발굴 포트)
                EdgeSpec(source="src", target="size"),
                EdgeSpec(source="size", target="ma"),
                EdgeSpec(source="ma", target="value"),
                EdgeSpec(source="value", target="rs_score"),
                EdgeSpec(source="rs_score", target="rs_cut"),
                EdgeSpec(source="rs_cut", target="sector"),
                EdgeSpec(source="sector", target="sector_mom"),
                EdgeSpec(source="sector_mom", target="size_weight"),
                EdgeSpec(source="size_weight", target="trade"),  # 발굴 포트
                # 타점 (vr_cut_t → 시황 배율 → 타점 포트)
                EdgeSpec(source="wl_t", target="trend_t"),
                EdgeSpec(source="trend_t", target="pullback"),
                EdgeSpec(source="pullback", target="vr_t"),
                EdgeSpec(source="vr_t", target="vr_cut_t"),
                EdgeSpec(source="vr_cut_t", target="regime_w"),
                EdgeSpec(source="regime_w", target="trade", target_port="타점"),
                # 퇴출 (20일선 이탈 OR 변동성 이탈)
                EdgeSpec(source="wl_e", target="ma20"),
                EdgeSpec(source="wl_e", target="vr_e"),
                EdgeSpec(source="vr_e", target="vr_cut_e"),
                EdgeSpec(source="ma20", target="exit_or"),
                EdgeSpec(source="vr_cut_e", target="exit_or"),
                EdgeSpec(source="exit_or", target="trade", target_port="퇴출"),
                # 청산
                EdgeSpec(source="pos", target="liq"),
                EdgeSpec(source="liq", target="trade", target_port="청산"),
            ],
        ),
    },
    {
        "name": "jeonhwang-watchlist-sizing-a30-v1",
        "label": "전황 watchlist 4역할 + 비중 + 과열제외 A30 (보수)",
        "description": (
            "jeonhwang-watchlist-sizing-v1(기본 A35)의 **보수 변종** — 타점 과열제외 "
            "overheat_filter의 max_return_pct를 35→30으로 낮춰 더 많이 차단(ADR 0008 슬7). "
            "A30: capital +8.04%·MDD −9.04%(2023–24 백테스트 가설), A35보다 보수적이며 "
            "고려아연류 극단 끝물도 차단. 35·30 모두 책 직접 수치 아닌 검증값. 나머지 노드는 "
            "sizing-v1과 동일(발굴/타점/퇴출/청산·비중·자본레이어·손절5%). spec은 sizing-v1을 "
            "복제 후 overheat만 패치 — 중복 없이 단일 출처 유지."
        ),
        "spec_factory": lambda: _patch_overheat_pct(
            _factory_by_name("jeonhwang-watchlist-sizing-v1")(), 30.0
        ),
    },
]


def _factory_by_name(name: str):
    """HYPOTHESES에서 이름으로 spec_factory를 찾는다 (변종이 원본 spec을 재사용)."""
    return next(h["spec_factory"] for h in HYPOTHESES if h["name"] == name)


def _patch_overheat_pct(spec, pct: float):
    """spec 내 overheat 노드의 max_return_pct만 교체 (A35→A30 등 보수 변종용)."""
    for node in spec.nodes:
        if node.id == "overheat":
            node.params = {**node.params, "max_return_pct": pct}
    return spec


def main() -> None:
    cache_dir = Path(".cache") / "workspaces"
    store = WorkspaceStore(cache_dir)

    for h in HYPOTHESES:
        ws = store.put(
            "claude",
            h["name"],
            spec=h["spec_factory"](),
            label=h["label"],
            description=h["description"],
        )
        print(
            f"PUT claude/{ws.name} — {ws.label} "
            f"(updated_at={ws.updated_at.isoformat()})"
        )

    print(f"\n시드 완료. {len(HYPOTHESES)}개 가설을 claude/* 워크스페이스에 푸시했습니다.")
    print("프론트에서: 헤더 워크스페이스 드롭다운 → 'Claude 캔버스' 그룹 → 선택")


if __name__ == "__main__":
    main()
