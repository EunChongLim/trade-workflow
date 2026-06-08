"""1단계 점검 — 2024Q4 6건의 신호일 기준:
  · 변동성 수축비율 (실제 VolatilityRatioScoreNode 호출, ≤0.8이면 타점 통과)
  · 120일선 기울기 (최근 20일 변화율, 설계 §3.3 "우상향")
  · 고점 대비 급락폭 (직전 20일 최고 종가 대비)
  · 하락 일수 (종가가 10일선 아래로 연속 며칠)

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/check_filters.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

from swing_trader.nodes import ExecutionContext  # noqa: E402
from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.nodes.library.scores import VolatilityRatioScoreNode  # noqa: E402

cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)

trades = [
    ("207940", "삼성바이오로직스", "2024-10-29"),
    ("006280", "녹십자", "2024-10-29"),
    ("069620", "대웅제약", "2024-10-29"),
    ("015760", "한국전력", "2024-12-04"),
    ("010130", "고려아연", "2024-12-13"),
    ("017670", "SK텔레콤", "2024-12-17"),
]

vr_node = VolatilityRatioScoreNode(
    VolatilityRatioScoreNode.Params(short_period=5, long_period=20)
)

hdr = f"{'종목':14s}{'변동성비율':>10s}{'타점':>6s}{'120기울기':>10s}{'고점대비':>9s}{'하락일수':>8s}"
print(hdr)
print("-" * len(hdr))
for tk, nm, ed in trades:
    ed_d = pd.Timestamp(ed)
    o = ds.get_ohlcv([tk], (ed_d - pd.Timedelta(days=300)).date(), ed_d.date())
    o = o[o["ticker"] == tk].copy()
    o["date"] = pd.to_datetime(o["date"])
    o = o.sort_values("date")
    sig = o[o["date"] < ed_d]
    d = sig["date"].iloc[-1]

    # 변동성 수축비율 — 실제 노드 (신호일 기준)
    ctx = ExecutionContext(data_source=ds, reference_time=d.date())
    vr = vr_node.run([pd.DataFrame([{"ticker": tk}])], ctx)
    ratio = float(vr["score_volatility_ratio"].iloc[0])
    timing = "통과" if ratio <= 0.8 else "탈락"

    c = sig["close"].astype(float).reset_index(drop=True)
    ma120 = c.rolling(120).mean()
    slope = (ma120.iloc[-1] - ma120.iloc[-21]) / ma120.iloc[-21] * 100
    high20 = c.iloc[-20:].max()
    gap = (c.iloc[-1] - high20) / high20 * 100
    ma10 = c.rolling(10).mean()
    below = (c < ma10)
    cnt = 0
    for v in below.iloc[::-1]:
        if bool(v):
            cnt += 1
        else:
            break

    print(
        f"{nm:14s}{ratio:10.2f}{timing:>6s}{slope:+9.1f}%{gap:+8.1f}%{cnt:7d}일"
    )
