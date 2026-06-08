"""전황 sizing-v1 백테스트(2023-24, 손절5)의 실제 매매를 종목별 차트로.

2024Q4(약세장 진입=실패) + 평소 성공 사례를 대비로 그려 "왜 그 자리에서 샀나"를
시각화. 가격 + 20/60/120 이평선 + 매수(▲)/매도(▼) 마커.

실행 (backend cwd):
    cd backend && .venv/Scripts/python.exe ../.scratch/regime-diagnosis/plot_trades.py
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

# 한글 폰트 (Windows Malgun Gothic)
for cand in ["Malgun Gothic", "NanumGothic", "AppleGothic"]:
    if any(cand in f.name for f in fm.fontManager.ttflist):
        plt.rcParams["font.family"] = cand
        break
plt.rcParams["axes.unicode_minus"] = False

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.nodes import ExecutionContext, Pipeline  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402

register_all_nodes()
cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)
store = WorkspaceStore(cache / "workspaces")
ws = store.get("claude", "jeonhwang-watchlist-sizing-v1")
spec = ws.spec.model_copy(deep=True)
for n in spec.nodes:
    if n.type == "trade":
        n.params["start_date"] = "2023-01-01"
        n.params["end_date"] = "2024-12-31"
        n.params["stop_loss_pct"] = 0.05
        n.params["take_profit_pct"] = 0.05
    if n.type == "liquidation_signal":
        n.params["stop_loss_pct"] = 0.05
        n.params["take_profit_pct"] = 0.05

print("백테스트 실행 중... (2~3분)")
ctx = ExecutionContext(data_source=ds)
result = Pipeline(spec).run(ctx)
trades = result.node_results[result.terminal_node_ids[0]]
df = pd.DataFrame(trades)
df["entry_date"] = pd.to_datetime(df["entry_date"])
df["exit_date"] = pd.to_datetime(df["exit_date"])
print(f"총 {len(df)} 거래")

q4 = df[(df["entry_date"] >= "2024-10-01") & (df["entry_date"] <= "2024-12-31")]
wins = df[df["return_pct"] > 0.045].sort_values("entry_date").head(3)
picks = pd.concat([q4, wins]).drop_duplicates(subset=["ticker", "entry_date"])
print(f"차트 대상 {len(picks)} 거래 (2024Q4 {len(q4)} + 성공 {len(wins)})")

outdir = Path("..") / ".scratch" / "regime-diagnosis" / "charts"
outdir.mkdir(parents=True, exist_ok=True)

for _, t in picks.iterrows():
    ticker = t["ticker"]
    name = (t.get("name") or ticker)
    ed, xd = t["entry_date"], t["exit_date"]
    start = (ed - pd.Timedelta(days=130)).date()
    end = (xd + pd.Timedelta(days=20)).date()
    o = ds.get_ohlcv([ticker], start, end)
    o = o[o["ticker"] == ticker].copy()
    if len(o) == 0:
        print(f"skip {ticker} (데이터 없음)")
        continue
    o["date"] = pd.to_datetime(o["date"])
    o = o.sort_values("date").set_index("date")
    c = o["close"].astype(float)

    fig, ax = plt.subplots(figsize=(12, 6))
    ax.plot(c.index, c, color="black", lw=1.2, label="종가")
    ax.plot(c.index, c.rolling(20).mean(), color="orange", lw=0.9, label="20일선")
    ax.plot(c.index, c.rolling(60).mean(), color="green", lw=0.9, label="60일선")
    ax.plot(c.index, c.rolling(120).mean(), color="royalblue", lw=0.9, label="120일선")
    ax.scatter([ed], [t["entry_price"]], marker="^", color="red", s=260, zorder=5,
               edgecolors="black", linewidths=0.8, label=f"매수 {t['entry_price']:,.0f}")
    ax.scatter([xd], [t["exit_price"]], marker="v", color="blue", s=260, zorder=5,
               edgecolors="black", linewidths=0.8, label=f"매도 {t['exit_price']:,.0f}")
    ret = t["return_pct"] * 100
    reason = t.get("exit_reason", "")
    ax.set_title(
        f"{name} ({ticker})   {ret:+.1f}%  [{reason}]   {ed.date()} → {xd.date()}",
        fontsize=13,
    )
    ax.legend(loc="best", fontsize=9)
    ax.grid(alpha=0.3)
    tag = "Q4실패" if ed >= pd.Timestamp("2024-10-01") else "성공"
    safe = str(name).replace("/", "_")
    fn = outdir / f"{tag}_{ed.date()}_{ticker}_{safe}_{ret:+.0f}pct.png"
    fig.savefig(fn, dpi=85, bbox_inches="tight")
    plt.close(fig)
    print(f"saved {fn.name}")

print("done")
