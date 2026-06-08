"""SK텔레콤(017670) 2024-12 처리 흐름 규명 (산출물 2).

signal_day(12/16) / entry_day(12/17) 분리. 일별 종가/10·20·60·120MA/정배열
+ 코스피 시황(20MA). 20-A 차단 0(재등록 아님) 결과와 결합해
'20선 아래 신규 발굴 + 10선 눌림 타점'을 논증한다.

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/run_sk_trace.py
"""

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

o = ds.get_ohlcv(["017670"], date(2024, 6, 1), date(2024, 12, 20))
o = o[o["ticker"] == "017670"].copy()
o["date"] = pd.to_datetime(o["date"])
o = o.sort_values("date").set_index("date")
c = o["close"].astype(float)
ma10 = c.rolling(10).mean()
ma20 = c.rolling(20).mean()
ma60 = c.rolling(60).mean()
ma120 = c.rolling(120).mean()

idx = ds.get_index_ohlcv("0001", date(2024, 6, 1), date(2024, 12, 20))
idx["date"] = pd.to_datetime(idx["date"])
idx = idx.sort_values("date").set_index("date")
ic = idx["close"].astype(float)
kma20 = ic.rolling(20).mean()

print("SK텔레콤(017670) + 코스피 시황 (2024-12-09~17)")
print(f"{'날짜':12s}{'종가':>9s}{'10MA':>9s}{'20MA':>9s}{'정배열':>7s}{'vs20':>7s}{'vs10':>7s}{'코스피20':>9s}")
print("-" * 70)
for d in c.index:
    if d < pd.Timestamp("2024-12-09") or d > pd.Timestamp("2024-12-17"):
        continue
    aligned = "O" if (ma20[d] > ma60[d] > ma120[d]) else "X"
    p20 = "위" if c[d] >= ma20[d] else "아래"
    p10 = "위" if c[d] >= ma10[d] else "아래"
    if d in ic.index:
        kospi = "위" if ic[d] >= kma20[d] else "아래"
    else:
        kospi = "?"
    print(f"{str(d.date()):12s}{c[d]:>9,.0f}{ma10[d]:>9,.0f}{ma20[d]:>9,.0f}"
          f"{aligned:>7s}{p20:>7s}{p10:>7s}{kospi:>9s}")

print("\n[해석 단서]")
print("- 발굴 조건: 정배열(20>60>120) — '종가≥20선' 조건 없음 → 종가 20선 아래여도 발굴 가능")
print("- 타점 조건: 코스피20선 위 + 종가<10선(눌림) + 변동성수축 — '종목 종가≥20선' 조건 없음")
print("- 20-A(재등록 금지) 백테스트에서 SK텔레콤 차단 0 → '당일 퇴출→재등록' 경로 아님")
print("  (만약 12/16 이전부터 watchlist 잔류였다면, 종가<20선인 날 퇴출→재등록되어 20-A에 걸렸을 것)")
