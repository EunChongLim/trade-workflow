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
]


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
