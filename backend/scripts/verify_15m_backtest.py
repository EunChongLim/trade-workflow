"""S5 라이브 수용 — 실데이터 15분봉 백테스트 완주 (ADR 0014).

관심종목 3종목 × 최근 1개월, 일봉 발굴(관심종목 등록) + 15m VWAP 눌림 타점 +
손익절 1% + 세션 마감 강제청산(overnight=False 기본). 전체 배선(spec.timeframe
→ Pipeline → 엔진 → 분봉 데이터/캐시)을 보고된 정확한 경로로 관통한다.

실행: cd backend && uv run python scripts/verify_15m_backtest.py
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

_BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(_BACKEND / ".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.data_sources.settle import last_settled_intraday_ts, now_kst  # noqa: E402
from swing_trader.nodes import ExecutionContext, Pipeline, PipelineSpec  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402

TICKERS = ["005930", "000660", "035420"]


def main() -> int:
    register_all_nodes()
    cache_dir = _BACKEND / ".cache"
    ds = CachedDataSource(KisDataSource.from_env(cache_dir), cache_dir=cache_dir)

    end_day = last_settled_intraday_ts(now_kst()).date()
    start_day = end_day - timedelta(days=30)
    spec = PipelineSpec.model_validate(
        {
            "timeframe": "15m",
            "nodes": [
                {"id": "src", "type": "custom_tickers_source",
                 "params": {"tickers": TICKERS}},
                {"id": "wl", "type": "watchlist_source", "params": {}},
                {"id": "vwap", "type": "vwap_pullback_filter",
                 "params": {"band_pct": 0.5, "min_bars": 3}},
                {"id": "bt", "type": "trade", "params": {
                    "mode": "백테스트",
                    "start_date": start_day.isoformat(),
                    "end_date": end_day.isoformat(),
                    "max_positions": 2,
                    "stop_loss_pct": 0.01,
                    "take_profit_pct": 0.01,
                    "initial_capital": 10_000_000,
                }},
            ],
            "edges": [
                {"source": "src", "target": "bt"},  # 발굴 (기본 포트)
                {"source": "wl", "target": "vwap"},
                {"source": "vwap", "target": "bt", "target_port": "타점"},
            ],
        }
    )
    print(f"▶ 15m 백테스트: {TICKERS} / {start_day} ~ {end_day}")
    result = Pipeline(spec).run(ExecutionContext(data_source=ds))
    rows = result.node_results.get("bt", [])
    print(f"  거래 수: {len(rows)}")
    if not rows:
        print("✗ 거래 0건 — 파라미터/데이터 확인 필요")
        return 1
    first = rows[0]
    m, diag = first["metrics"], first["diagnostics"]
    intr = diag.get("intraday") or {}
    print(f"  assumptions.timeframe: {m['assumptions'].get('timeframe')}")
    print(f"  trades_per_day: {intr.get('trades_per_day'):.2f}"
          f" / avg_hold_bars: {intr.get('avg_hold_bars'):.1f}"
          f" / session_close_exits: {intr.get('session_close_exits')}")
    print(f"  exit 분포: {dict(Counter(r['exit_reason'] for r in rows))}")
    same_day = sum(1 for r in rows if r["entry_date"] == r["exit_date"])
    print(f"  당일 왕복 거래: {same_day}/{len(rows)}")
    print(f"  capital_return: {m.get('capital_return', 0) * 100:+.2f}%"
          f" / MDD: {m.get('capital_max_drawdown', 0) * 100:.2f}%")
    for r in rows[:5]:
        print(f"    {r['ticker']} {r['entry_date']}→{r['exit_date']}"
              f" {r['exit_reason']:>16s} {r['return_pct'] * 100:+.2f}%"
              f" (보유 {r.get('hold_bars')}봉)")
    ok = (
        m["assumptions"].get("timeframe") == "15m"
        and intr.get("trades_per_day", 0) > 1.0
        and same_day > 0
    )
    print("\n" + ("✅ PASS — 하루 여러 번 거래가 실데이터로 성립"
                  if ok else "❌ FAIL — 수용 기준 미충족"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
