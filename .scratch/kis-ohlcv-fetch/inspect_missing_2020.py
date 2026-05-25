"""2020-06-15 시점에서 RSI 계산 실패한 13개 종목의 정체 — 미상장 vs 거래정지 확인."""

import sys
from datetime import date, timedelta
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
)
from swing_trader.nodes.library.sources import (  # noqa: E402
    AllMarketSourceNode,
    AllMarketSourceParams,
)

CACHE_DIR = ROOT / "backend" / ".cache"
ds = CachedDataSource(KisDataSource.from_env(CACHE_DIR), CACHE_DIR)

ctx = ExecutionContext(data_source=ds, reference_time=date(2020, 6, 15))

src = AllMarketSourceNode(AllMarketSourceParams())
df_market = src.run([], ctx)

size = MarketCapSizeFilterNode(MarketCapSizeFilterParams(sizes=["large"]))
df_large = size.run([df_market], ctx)

print(f"Large tickers: {len(df_large)}")

# RSI 계산을 위한 fetch range (RSI period 14 기본)
ref_date = date(2020, 6, 15)
start = ref_date - timedelta(days=14 * 3 + 14)  # filters.py 의 start 계산

ohlcv = ds.get_ohlcv(df_large["ticker"].tolist(), start, ref_date)
print(f"OHLCV rows total: {len(ohlcv)}")

# 종목별 OHLCV row 수
counts = ohlcv.groupby("ticker").size().to_dict()
listing_dates = {
    r["ticker"]: r["listing_date"]
    for _, r in ds.get_listing_dates(df_large["ticker"].tolist()).iterrows()
}

missing = []
for t in df_large["ticker"]:
    n = counts.get(t, 0)
    if n < 15:  # RSI period 14 + diff 1
        ld = listing_dates.get(t)
        name_row = df_large[df_large["ticker"] == t]
        name = name_row["name"].iloc[0] if len(name_row) > 0 else ""
        missing.append((t, name, n, ld))

missing.sort(key=lambda x: x[3] or date(1900, 1, 1), reverse=True)
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
print(f"\n[RSI fail] {len(missing)} tickers with n_ohlcv < 15:")
print(f"{'ticker':<8} {'name':<25} {'n_ohlcv':>7} {'listing':<12}")
for t, name, n, ld in missing:
    ld_s = ld.isoformat() if ld else "?"
    print(f"  {t:<8} {name[:25]:<25} {n:>7} {ld_s}")
