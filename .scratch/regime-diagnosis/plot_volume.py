"""가격 + 거래량 2단 차트 — 끝물(거래량 동반 급등 후 고점) 확인.

실패 3건(고점 직후 첫 눌림) vs 성공 2건 비교. 매수 시점 거래량 강조.

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/plot_volume.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

for cand in ["Malgun Gothic", "NanumGothic", "AppleGothic"]:
    if any(cand in f.name for f in fm.fontManager.ttflist):
        plt.rcParams["font.family"] = cand
        break
plt.rcParams["axes.unicode_minus"] = False

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402

cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)

targets = [
    ("207940", "삼성바이오로직스", "2024-10-29", "실패", 1_555_633),
    ("006280", "녹십자", "2024-10-29", "실패", 163_100),
    ("069620", "대웅제약", "2024-10-29", "실패", 154_200),
    ("005490", "POSCO홀딩스", "2023-02-03", "성공", 302_000),
    ("000150", "두산", "2023-02-07", "성공", 87_700),
]

outdir = Path("..") / ".scratch" / "regime-diagnosis" / "charts_vol"
outdir.mkdir(parents=True, exist_ok=True)

for tk, nm, ed, tag, entry_px in targets:
    ed_d = pd.Timestamp(ed)
    o = ds.get_ohlcv([tk], (ed_d - pd.Timedelta(days=130)).date(),
                     (ed_d + pd.Timedelta(days=20)).date())
    o = o[o["ticker"] == tk].copy()
    if len(o) == 0:
        print(f"skip {nm}")
        continue
    o["date"] = pd.to_datetime(o["date"])
    o = o.sort_values("date").set_index("date")
    c = o["close"].astype(float)
    vol = o["volume"].astype(float)
    vol_ma20 = vol.rolling(20).mean()

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(12, 7), height_ratios=[3, 1], sharex=True
    )
    ax1.plot(c.index, c, color="black", lw=1.2, label="종가")
    ax1.plot(c.index, c.rolling(20).mean(), color="orange", lw=0.9, label="20일선")
    ax1.plot(c.index, c.rolling(60).mean(), color="green", lw=0.9, label="60일선")
    ax1.scatter([ed_d], [entry_px], marker="^", color="red", s=240, zorder=5,
                edgecolors="black", linewidths=0.8, label="매수")
    ax1.set_title(f"[{tag}] {nm} ({tk})   매수 {ed}", fontsize=13)
    ax1.legend(loc="best", fontsize=9)
    ax1.grid(alpha=0.3)

    # 거래량: 평소(20일평균)보다 큰 날은 빨강 강조
    colors = ["crimson" if v > m * 1.5 else "gray"
              for v, m in zip(vol, vol_ma20.fillna(vol.mean()))]
    ax2.bar(vol.index, vol, color=colors, width=1.0)
    ax2.plot(vol_ma20.index, vol_ma20, color="blue", lw=0.8, label="거래량 20일평균")
    ax2.axvline(ed_d, color="red", lw=0.8, ls="--")
    ax2.set_ylabel("거래량")
    ax2.legend(loc="upper left", fontsize=8)
    ax2.grid(alpha=0.3)

    fn = outdir / f"{tag}_{tk}_{nm}_vol.png"
    fig.savefig(fn, dpi=85, bbox_inches="tight")
    plt.close(fig)
    print(f"saved {fn.name}")
print("done")
