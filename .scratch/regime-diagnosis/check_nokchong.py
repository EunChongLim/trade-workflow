"""녹십자(006280) 2024-10~11 일별 — 종가/시가 vs 10·20일선, 매수 시점 정밀 분석."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402

cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)

o = ds.get_ohlcv(["006280"], date(2024, 6, 1), date(2024, 12, 10))
o = o[o["ticker"] == "006280"].copy()
o["date"] = pd.to_datetime(o["date"])
o = o.sort_values("date").reset_index(drop=True)
o["ma10"] = o["close"].astype(float).rolling(10).mean()
o["ma20"] = o["close"].astype(float).rolling(20).mean()

view = o[(o["date"] >= "2024-10-14") & (o["date"] <= "2024-11-08")]
print(f"{'날짜':12s}{'시가':>9s}{'종가':>9s}{'10일선':>9s}{'20일선':>9s}  종가위치     비고")
print("-" * 78)
for _, r in view.iterrows():
    d = r["date"].date()
    pos10 = "10선↑" if r["close"] >= r["ma10"] else "10선↓"
    pos20 = "20선↑" if r["close"] >= r["ma20"] else "20선↓"
    note = ""
    if str(d) == "2024-10-28":
        note = "← 신호일(종가로 타점 판정)"
    elif str(d) == "2024-10-29":
        note = "← 매수 체결(이날 시가)"
    print(
        f"{str(d):12s}{r['open']:9,.0f}{r['close']:9,.0f}"
        f"{r['ma10']:9,.0f}{r['ma20']:9,.0f}  {pos10} {pos20}  {note}"
    )
