"""가설 7·8b OOS spec을 단일 시점에서 시뮬레이션 — 발굴(gc/foreign) 정상 작동 검증.

옛 cache poisoning에서 진단 1 결과:
  | 시점 | size | gc | foreign |
  | 2020-06-15 | 99 | 0 | 0 |
  | 2022-06-15 | 99 | 0 | 0 |

새 cache 정책에서 gc/foreign이 > 0이면 cache poisoning 완전 해결. (실제 가설 7
백테스트의 거래 ≥20건 acceptance는 시점 순회라 별 트랙 — POST /pipeline/run 권장.)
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
    ForeignNetBuyFilterNode,
    GoldenCrossFilterNode,
    GoldenCrossFilterParams,
    MarketCapSizeFilterNode,
    MarketCapSizeFilterParams,
)
from swing_trader.nodes.library.sources import (  # noqa: E402
    AllMarketSourceNode,
    AllMarketSourceParams,
)

CACHE_DIR = ROOT / "backend" / ".cache"
ds = CachedDataSource(KisDataSource.from_env(CACHE_DIR), CACHE_DIR)

for ref in [date(2020, 6, 15), date(2022, 6, 15), date(2024, 6, 15)]:
    ctx = ExecutionContext(data_source=ds, reference_time=ref)

    t0 = time.time()
    src = AllMarketSourceNode(AllMarketSourceParams())
    df_market = src.run([], ctx)

    size = MarketCapSizeFilterNode(MarketCapSizeFilterParams(sizes=["large"]))
    df_large = size.run([df_market], ctx)

    gc = GoldenCrossFilterNode(
        GoldenCrossFilterParams(short=5, long=20, within_days=3)
    )
    df_gc = gc.run([df_large], ctx)

    foreign = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=1_000_000_000)
    )
    df_foreign = foreign.run([df_gc], ctx)
    dt = time.time() - t0

    print(
        f"{ref}: market={len(df_market):3d} large={len(df_large):3d} "
        f"gc={len(df_gc):3d} foreign={len(df_foreign):3d}  ({dt:.1f}s)"
    )
