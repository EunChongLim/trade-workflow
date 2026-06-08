"""20-A only 백테스트 — baseline(block off) vs 20-A(block_readd_same_day=True).

전략 필터(close>=ma20·slope·과열) 미혼합. 순수 처리순서 버그 수정 효과만 측정.
6건 날짜매칭 차단 + SK텔레콤 2024-12-17 + 차단 거래 분석.

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/run_20a.py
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
from swing_trader.nodes import ExecutionContext, Pipeline  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402

START, END = "2023-01-01", "2024-12-31"
FAIL6 = [
    ("015760", "한국전력", "2024-12-04"),
    ("010130", "고려아연", "2024-12-13"),
    ("017670", "SK텔레콤", "2024-12-17"),
    ("006280", "녹십자", "2024-10-29"),
    ("069620", "대웅제약", "2024-10-29"),
    ("207940", "삼성바이오로직스", "2024-10-29"),
]

register_all_nodes()
cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)
store = WorkspaceStore(cache / "workspaces")


def spec_for(block):
    spec = store.get("claude", "jeonhwang-watchlist-sizing-v1").spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = START
            n.params["end_date"] = END
            n.params["stop_loss_pct"] = 0.05
            n.params["take_profit_pct"] = 0.05
            n.params["block_readd_same_day"] = block
        if n.type == "liquidation_signal":
            n.params["stop_loss_pct"] = 0.05
            n.params["take_profit_pct"] = 0.05
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


def met(rows):
    m = rows[0]["metrics"]
    p = rows[0].get("diagnostics", {}).get("payoff", {})
    df = pd.DataFrame(rows).sort_values("entry_date")
    streak = mx = 0
    for er in df["exit_reason"]:
        if er == "stop_loss":
            streak += 1
            mx = max(mx, streak)
        else:
            streak = 0
    return {
        "cap": m["capital_return"], "mdd": m["capital_max_drawdown"],
        "win": m["win_rate"], "trades": m["trade_count"], "avg": m["avg_return"],
        "win_pct": p.get("avg_win_pct", float("nan")),
        "loss_pct": p.get("avg_loss_pct", float("nan")),
        "payoff": p.get("payoff_ratio", float("nan")), "loss_streak": mx,
    }


def keyed(rows):
    df = pd.DataFrame(rows)
    df["k"] = df["ticker"] + "_" + pd.to_datetime(df["entry_date"]).astype(str)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    return df


print("baseline(block off) 실행...")
b_rows = run(spec_for(False))
print("20-A(block on) 실행...")
a_rows = run(spec_for(True))
mb, ma = met(b_rows), met(a_rows)

print("\n=== 20-A only: baseline vs block_readd ===")
hdr = f"{'config':14s}{'거래':>6s}{'승률':>8s}{'capital':>11s}{'MDD':>10s}{'평균손익':>9s}{'평균익':>8s}{'평균손':>8s}{'손익비':>7s}{'연속손절':>8s}"
print(hdr)
for lab, m in [("baseline", mb), ("20-A", ma)]:
    print(f"{lab:14s}{m['trades']:>6.0f}{m['win']:>8.3f}{m['cap']:>+11.4f}"
          f"{m['mdd']:>10.4f}{m['avg']:>+9.4f}{m['win_pct']:>+8.3f}"
          f"{m['loss_pct']:>+8.3f}{m['payoff']:>7.2f}{m['loss_streak']:>8.0f}")

b_df, a_df = keyed(b_rows), keyed(a_rows)
print("\n=== 실패 6건 (날짜매칭, baseline vs 20-A) ===")
print(f"{'종목':16s}{'baseline':>14s}{'20-A':>14s}")
for tk, nm, buyd in FAIL6:
    bd = pd.Timestamp(buyd)
    bsub = b_df[(b_df["ticker"] == tk) & ((b_df["entry_date"] - bd).abs() <= pd.Timedelta(days=3))]
    asub = a_df[(a_df["ticker"] == tk) & ((a_df["entry_date"] - bd).abs() <= pd.Timedelta(days=3))]
    bs = "차단" if len(bsub) == 0 else f"진입{bsub.iloc[0]['return_pct']*100:+.1f}%"
    as_ = "차단" if len(asub) == 0 else f"진입{asub.iloc[0]['return_pct']*100:+.1f}%"
    print(f"{nm:16s}{bs:>14s}{as_:>14s}")

blocked = b_df[~b_df["k"].isin(set(a_df["k"]))]
print(f"\n=== 20-A가 차단한 거래: {len(blocked)}건 ===")
if len(blocked):
    print(f"  평균손익 {blocked['return_pct'].mean()*100:+.2f}%, "
          f"손절비율 {(blocked['exit_reason']=='stop_loss').mean()*100:.0f}%, "
          f"missed(수익이었던) {int((blocked['return_pct']>0).sum())}건")
    for _, r in blocked.sort_values("return_pct").head(8).iterrows():
        print(f"    {r['ticker']} {r['entry_date'].date()} "
              f"{r['return_pct']*100:+.1f}% [{r.get('exit_reason','')}]")
print("\ndone")
