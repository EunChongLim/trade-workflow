"""20선 아래 매수 반증 — 2022 약세장 OOS 검증.

목적: '20선 아래 눌림 매수'가 진짜 알파인가, 2023-24 강세장 산물인가.
기간 2022-01-01~2024-12-31 (2022 약세 = OOS; 기존 검증은 2023-24만 봤음).
baseline / A35(시드 sizing-v1, overheat on/off). 각 거래를 [진입시점 종목 close vs ma20]
×[코스피 장세]×[연도] 사후분류.

★핵심 판정: 2022 약세장의 '20선 아래 진입' 거래 손익 vs 강세장(2023-24).
  - 손실/baseline 미달이면 → "강세장 산물" 입증 → 책(20선 위) 재고.
  - 거래가 거의 없으면 → 시황 게이트가 약세장을 이미 막는 것(다른 결론).
20-B(20선 위만 hard filter)는 사용자 제약(되살리지 말 것)이라 미사용 — 사후분류로 직접 관찰.
수치=백테스트 가설. MemOhlcv 가속(run_avc 동형).

실행: .venv/Scripts/python.exe -u .scratch/regime-diagnosis/run_oos_2022.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import date, timedelta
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
ds = MemOhlcvDataSource(_base_ds, _tickers_all, date(2021, 5, 14), date(2024, 12, 30))
print(f"[mem] prefetched {len(_tickers_all)} tickers", flush=True)
store = WorkspaceStore(cache / "workspaces")
START, END = "2022-01-01", "2024-12-31"


def load(overheat_enabled: bool):
    spec = store.get("claude", "jeonhwang-watchlist-sizing-v1").spec.model_copy(deep=True)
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


def kospi_regimes():
    idx = ds.get_index_ohlcv("0001", date(2021, 5, 1), date(2024, 12, 30))
    idx = idx.sort_values("date").reset_index(drop=True)
    idx["date"] = pd.to_datetime(idx["date"])
    c = idx["close"].astype("float64")
    idx["ma20"] = c.rolling(20).mean()
    idx["ma60"] = c.rolling(60).mean()
    idx["ma120"] = c.rolling(120).mean()
    idx["cf"] = c

    def jh(r):
        if pd.isna(r["ma120"]):
            return None
        if r["cf"] < r["ma20"]:
            return "3_20선아래"
        if r["ma20"] > r["ma60"] > r["ma120"]:
            return "1_정배열"
        return "2_20선위"

    idx["kjh"] = idx.apply(jh, axis=1)
    return idx[["date", "kjh"]]


regimes = kospi_regimes()
print("[kospi] regime labels ready", flush=True)


def stock_above_ma20(tk: str, entry) -> bool | None:
    """진입 신호일(=진입 전 거래일) 종가가 직전 20일 ma20 위였나."""
    g = ds.get_ohlcv([tk], entry - timedelta(days=55), entry)
    g = g[g["ticker"] == tk].copy()
    g = g[pd.to_datetime(g["date"]) < pd.Timestamp(entry)].sort_values("date")
    if len(g) < 20:
        return None
    closes = g["close"].astype("float64")
    return bool(closes.iloc[-1] >= closes.iloc[-20:].mean())


def enrich(rows):
    df = pd.DataFrame(rows)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    df["year"] = df["entry_date"].dt.year
    df["ma20_above"] = [stock_above_ma20(t.ticker, t.entry_date) for t in df.itertuples()]
    df = df.merge(regimes, left_on="entry_date", right_on="date", how="left")
    return df


def wr(s):
    return (s > 0).mean() if len(s) else float("nan")


results = {}
for label, oh in [("baseline", False), ("A35", True)]:
    t0 = time.time()
    rows = run(load(oh))
    el = time.time() - t0
    df = enrich(rows)
    results[label] = (df, rows[0]["metrics"])
    print(f"[{el:6.1f}s] {label} done (trades={len(rows)})", flush=True)

# 0. 전체 + 연도별 (2022 포함이 핵심)
print("\n=== 0. 전체/연도별 (2022-24, capital=복리 전체값, 연도=거래단위) ===")
for label, (df, m) in results.items():
    print(f"\n[{label}] 전체 capital={m['capital_return']:+.4f} "
          f"MDD={m['capital_max_drawdown']:.4f} 거래={len(df)}")
    print(f"  {'연도':<6s}{'거래':>5s}{'승률':>7s}{'평균손익':>9s}")
    for y in [2022, 2023, 2024]:
        sub = df[df["year"] == y]
        r = sub["return_pct"]
        if len(sub):
            print(f"  {y:<6d}{len(sub):>5d}{wr(r):>7.3f}{r.mean() * 100:>+8.2f}%")
        else:
            print(f"  {y:<6d}{0:>5d}{'-':>7s}{'-':>9s}")

# 1. ★반증 핵심: 연도 × 진입시점 종목 20선 위/아래 (baseline)
print("\n=== 1. ★반증 핵심: [연도 × 진입시점 종목 20선] — baseline ===")
print("(2022=약세 OOS. '20선아래' 행이 손실이면 20선아래 매수=강세장 산물)")
print(f"{'연도':<6s}{'위치':10s}{'거래':>5s}{'승률':>7s}{'평균손익':>9s}")
bdf = results["baseline"][0]
for y in [2022, 2023, 2024]:
    for ab, lab in [(True, "종목20선위"), (False, "종목20선아래")]:
        sub = bdf[(bdf["year"] == y) & (bdf["ma20_above"] == ab)]
        r = sub["return_pct"]
        if len(sub):
            print(f"{y:<6d}{lab:10s}{len(sub):>5d}{wr(r):>7.3f}{r.mean() * 100:>+8.2f}%")
        else:
            print(f"{y:<6d}{lab:10s}{0:>5d}{'-':>7s}{'-':>9s}")
    na = bdf[(bdf["year"] == y) & (bdf["ma20_above"].isna())]
    if len(na):
        print(f"{y:<6d}{'(데이터미상)':10s}{len(na):>5d}")

# 2. 코스피 장세 × 진입시점 종목 20선 (baseline)
print("\n=== 2. [코스피 장세 × 진입시점 종목 20선] — baseline ===")
print(f"{'코스피장세':12s}{'위치':12s}{'거래':>5s}{'승률':>7s}{'평균손익':>9s}")
for reg in ["1_정배열", "2_20선위", "3_20선아래"]:
    for ab, lab in [(True, "종목20선위"), (False, "종목20선아래")]:
        sub = bdf[(bdf["kjh"] == reg) & (bdf["ma20_above"] == ab)]
        r = sub["return_pct"]
        if len(sub):
            print(f"{reg:12s}{lab:12s}{len(sub):>5d}{wr(r):>7.3f}{r.mean() * 100:>+8.2f}%")

print("\ndone")
