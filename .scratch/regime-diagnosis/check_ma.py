"""C 확인 — 2024Q4 실패 6건의 *매수 신호 시점*(매수일 직전 영업일) 종목 상태.

종가가 종목 20일선 위였나 아래였나 + 정배열(20MA>60MA>120MA) 유지였나를 데이터로.
"종목 20일선 위" 조건(A)이 이 6건을 걸렀을지, 그리고 퇴출(종가<20MA)과 발굴(정배열)이
충돌했는지 확인.

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/check_ma.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402

cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)

# 매수 체결일 (파일명 기준). 신호일 = 그 직전 영업일(다음날 시가 매수 규칙).
trades = [
    ("207940", "삼성바이오로직스", "2024-10-29"),
    ("006280", "녹십자", "2024-10-29"),
    ("069620", "대웅제약", "2024-10-29"),
    ("015760", "한국전력", "2024-12-04"),
    ("010130", "고려아연", "2024-12-13"),
    ("017670", "SK텔레콤", "2024-12-17"),
]

hdr = f"{'종목':14s}{'매수일':>12s}{'신호종가':>11s}{'10일선':>10s}{'20일선':>10s}{'60일선':>10s}{'120일선':>11s}  판정"
print(hdr)
print("-" * len(hdr))
for tk, nm, ed in trades:
    ed_d = pd.Timestamp(ed)
    o = ds.get_ohlcv([tk], (ed_d - pd.Timedelta(days=220)).date(), ed_d.date())
    o = o[o["ticker"] == tk].copy()
    o["date"] = pd.to_datetime(o["date"])
    o = o.sort_values("date")
    sig = o[o["date"] < ed_d]  # 신호일 = 매수일 직전까지
    if len(sig) < 120:
        print(f"{nm:14s} 데이터 부족 ({len(sig)})")
        continue
    c = sig["close"].astype(float)
    cur = c.iloc[-1]
    ma10 = c.iloc[-10:].mean()
    ma20 = c.iloc[-20:].mean()
    ma60 = c.iloc[-60:].mean()
    ma120 = c.iloc[-120:].mean()
    pos20 = "종가20선위" if cur >= ma20 else "종가20선아래"
    aligned = "정배열O" if ma20 > ma60 > ma120 else "정배열X"
    print(
        f"{nm:14s}{ed:>12s}{cur:11,.0f}{ma10:10,.0f}{ma20:10,.0f}"
        f"{ma60:10,.0f}{ma120:11,.0f}  {pos20} {aligned}"
    )
