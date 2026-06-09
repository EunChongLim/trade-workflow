"""B3 재현 검증 — 시드 overheat 배선 후 baseline/A35/A30이 측정값을 재현하는가.

측정(run_avc, 손절5·MemOhlcv·2023-24): baseline 135/+3.61%, A30 123/+8.04%, A35 124/+11.28%.
이제 시드 내장:
  - sizing-v1     = 타점 trend_t→overheat(A35 enabled, max_return_pct=35)→pullback + 손절0.05
  - sizing-a30-v1 = 위에서 overheat.max_return_pct=30 (보수)
baseline = sizing-v1 로드 후 overheat.enabled=False (no-op). 기간만 2023-24 오버라이드
(손절은 시드 0.05 그대로). 같은 MemOhlcv 가속 하네스라 측정값과 정확 재현 기대.

실행: .venv/Scripts/python.exe -u .scratch/regime-diagnosis/run_verify_seed.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

os.chdir(Path(__file__).resolve().parents[2] / "backend")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.nodes import ExecutionContext, Pipeline  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402

register_all_nodes()
cache = Path(".cache")
_base_ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)


class MemOhlcvDataSource:
    """측정 가속 래퍼 — run_avc와 동일(전체 ohlcv 1회 로드 후 슬라이싱)."""

    def __init__(self, base, prefetch_tickers, start, end):
        self._base = base
        self._cache: dict = {}
        self._loaded: set = set()
        self._load(list(prefetch_tickers), start, end)

    def _load(self, tickers, start, end):
        df = self._base.get_ohlcv(tickers, start, end)
        if len(df):
            df = df.copy()
            df["date"] = pd.to_datetime(df["date"])
            for t, g in df.groupby("ticker"):
                self._cache[t] = g.sort_values("date").reset_index(drop=True)
        self._loaded.update(tickers)

    def get_ohlcv(self, tickers, start, end):
        miss = [t for t in tickers if t not in self._loaded]
        if miss:
            self._load(miss, start, end)
        s, e = pd.Timestamp(start), pd.Timestamp(end)
        frames = []
        for t in tickers:
            g = self._cache.get(t)
            if g is None or len(g) == 0:
                continue
            frames.append(g[(g["date"] >= s) & (g["date"] <= e)])
        if not frames:
            return pd.DataFrame(
                columns=["ticker", "date", "open", "high", "low", "close", "volume"]
            )
        return pd.concat(frames, ignore_index=True)

    def __getattr__(self, name):
        return getattr(self._base, name)


_tickers_all = [p.stem for p in (cache / "ohlcv_v2").glob("*.parquet")]
ds = MemOhlcvDataSource(_base_ds, _tickers_all, date(2021, 6, 1), date(2024, 12, 30))
print(f"[mem] prefetched {len(_tickers_all)} tickers", flush=True)
store = WorkspaceStore(cache / "workspaces")

START, END = "2023-01-01", "2024-12-31"


def load(name: str, overheat_enabled: bool):
    spec = store.get("claude", name).spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = START
            n.params["end_date"] = END
        if n.id == "overheat":
            n.params["enabled"] = overheat_enabled
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


# (label, workspace, overheat_enabled, expect_trades, expect_capital)
CASES = [
    ("baseline", "jeonhwang-watchlist-sizing-v1", False, 135, 0.0361),
    ("A35", "jeonhwang-watchlist-sizing-v1", True, 124, 0.1128),
    ("A30", "jeonhwang-watchlist-sizing-a30-v1", True, 123, 0.0804),
]

print(f"{'case':10s}{'trades':>7s}{'exp':>6s}{'capital':>10s}{'exp_cap':>9s}{'MDD':>9s}{'재현':>6s}")
print("-" * 57)
all_ok = True
for label, name, oh, et, ec in CASES:
    t0 = time.time()
    rows = run(load(name, oh))
    m = rows[0]["metrics"]
    el = time.time() - t0
    tr = len(rows)
    cap = m["capital_return"]
    mdd = m["capital_max_drawdown"]
    ok = tr == et and abs(cap - ec) < 0.005
    all_ok = all_ok and ok
    print(f"{label:10s}{tr:>7d}{et:>6d}{cap:>+10.4f}{ec:>+9.4f}{mdd:>9.4f}"
          f"{'O' if ok else 'X':>6s}  [{el:.0f}s]", flush=True)

print(f"\n전체 재현: {'OK' if all_ok else '불일치 — 확인 필요'}")
print("done")
