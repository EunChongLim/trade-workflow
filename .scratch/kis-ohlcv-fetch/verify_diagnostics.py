"""진단 4·3 spec 재현 검증 (acceptance criteria).

새 fetched_intervals cache 정책 적용 후:
- 진단 4: all_market_source → market_cap_size_filter[large] → rsi_range_filter[0,100]
  acceptance: 2020/2022/2024 모든 시점 ≥90/99 통과
- 진단 3: custom_tickers[005930] → rsi_range_filter[0,100]
  acceptance: 모든 시점 1 통과

새 디렉토리(.cache/ohlcv_v2)는 비어 있어 첫 호출은 KIS 라이브 fetch.
"""

import sys
import time
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))
load_dotenv(ROOT / "backend" / ".env", override=False)

from swing_trader.data_sources.cached import CachedDataSource  # noqa: E402
from swing_trader.data_sources.kis.source import KisDataSource  # noqa: E402
from swing_trader.nodes.base import ExecutionContext  # noqa: E402
from swing_trader.nodes.library.filters import (  # noqa: E402
    MarketCapSizeFilterNode,
    MarketCapSizeFilterParams,
    RSIRangeFilterNode,
    RSIRangeFilterParams,
)
from swing_trader.nodes.library.sources import (  # noqa: E402
    AllMarketSourceNode,
    AllMarketSourceParams,
    CustomTickersSourceNode,
    CustomTickersSourceParams,
)

CACHE_DIR = ROOT / "backend" / ".cache"
ds = CachedDataSource(KisDataSource.from_env(CACHE_DIR), CACHE_DIR)


def run_pipe_d4(ref_date: date) -> tuple[int, int, int]:
    ctx = ExecutionContext(data_source=ds, reference_time=ref_date)

    src = AllMarketSourceNode(AllMarketSourceParams())
    df_market = src.run([], ctx)

    size = MarketCapSizeFilterNode(MarketCapSizeFilterParams(sizes=["large"]))
    df_large = size.run([df_market], ctx)

    rsi = RSIRangeFilterNode(RSIRangeFilterParams(min=0, max=100))
    df_rsi = rsi.run([df_large], ctx)

    return len(df_market), len(df_large), len(df_rsi)


def run_pipe_d3(ref_date: date) -> int:
    ctx = ExecutionContext(data_source=ds, reference_time=ref_date)

    src = CustomTickersSourceNode(CustomTickersSourceParams(tickers=["005930"]))
    df_in = src.run([], ctx)

    rsi = RSIRangeFilterNode(RSIRangeFilterParams(min=0, max=100))
    df_rsi = rsi.run([df_in], ctx)

    return len(df_rsi)


print("=" * 70)
print("Diagnostic 4: all_market → cap_size[large] → RSI[0,100]")
print("Acceptance: ≥90/99 RSI 통과 in all 3 timepoints")
print("=" * 70)
for ref in [date(2020, 6, 15), date(2022, 6, 15), date(2024, 6, 15)]:
    t0 = time.time()
    market, large, rsi = run_pipe_d4(ref)
    dt = time.time() - t0
    ok = "OK" if rsi >= 90 else "FAIL"
    print(
        f"  {ref}: market={market:3d} large={large:3d} rsi={rsi:3d}/large  "
        f"[{ok}]  ({dt:.1f}s)"
    )

print()
print("=" * 70)
print("Diagnostic 3: custom_tickers[005930] → RSI[0,100]")
print("Acceptance: 1 통과 in all 3 timepoints")
print("=" * 70)
for ref in [date(2020, 6, 15), date(2022, 6, 15), date(2024, 6, 15)]:
    t0 = time.time()
    rsi = run_pipe_d3(ref)
    dt = time.time() - t0
    ok = "OK" if rsi == 1 else "FAIL"
    print(f"  {ref}: rsi={rsi}/1  [{ok}]  ({dt:.1f}s)")
