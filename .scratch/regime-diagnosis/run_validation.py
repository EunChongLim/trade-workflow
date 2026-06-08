"""1차 후보 A 추가 검증 — 임계 그리드 + 연도 분리 + A 차단 거래 분석.

- A 그리드: 최근 20일 상승률 ≥ {20,25,30,35,40}% 제외 (full 2023-24)
- 연도 분리: 2023 단독 / 2024 단독, baseline vs A30
- A30 차단 거래: baseline 대비 차단된 거래의 평균손익·손절비율·missed(수익이었던)

수치는 전부 백테스트 가설. 필터 효과만 측정(버그 수정 효과는 2단계에서 분리).

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/run_validation.py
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
from swing_trader.nodes import (  # noqa: E402
    EdgeSpec,
    ExecutionContext,
    NodeSpec,
    Pipeline,
)
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402

register_all_nodes()
cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)
store = WorkspaceStore(cache / "workspaces")


def spec_for(start, end, a_pct=None):
    spec = store.get("claude", "jeonhwang-watchlist-sizing-v1").spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = start
            n.params["end_date"] = end
            n.params["stop_loss_pct"] = 0.05
            n.params["take_profit_pct"] = 0.05
        if n.type == "liquidation_signal":
            n.params["stop_loss_pct"] = 0.05
            n.params["take_profit_pct"] = 0.05
    if a_pct is not None:
        spec.nodes.append(
            NodeSpec(id="overheat", type="overheat_filter",
                     params={"max_gain_pct": a_pct / 100.0, "gain_lookback": 20})
        )
        for e in spec.edges:
            if e.source == "trend_t" and e.target == "pullback":
                e.target = "overheat"
        spec.edges.append(EdgeSpec(source="overheat", target="pullback"))
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


def met(rows):
    m = rows[0]["metrics"]
    diag = rows[0].get("diagnostics", {})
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
        "win": m["win_rate"], "trades": m["trade_count"],
        "avg": m["avg_return"],
        "payoff": diag.get("payoff", {}).get("payoff_ratio", float("nan")),
        "loss_streak": mx,
    }


def keyed(rows):
    df = pd.DataFrame(rows)
    df["k"] = df["ticker"] + "_" + pd.to_datetime(df["entry_date"]).astype(str)
    return df


FULL = ("2023-01-01", "2024-12-31")

print("=== 1. A 임계 그리드 (full 2023-2024) ===")
print(f"{'config':12s}{'거래':>6s}{'승률':>8s}{'capital':>11s}{'MDD':>10s}{'평균':>9s}{'손익비':>8s}{'연속손절':>9s}")
grid = {}
for pct in [None, 20, 25, 30, 35, 40]:
    rows = run(spec_for(*FULL, pct))
    grid[pct] = rows
    m = met(rows)
    lab = "baseline" if pct is None else f">={pct}%"
    print(f"{lab:12s}{m['trades']:>6.0f}{m['win']:>8.3f}{m['cap']:>+11.4f}"
          f"{m['mdd']:>10.4f}{m['avg']:>+9.4f}{m['payoff']:>8.2f}{m['loss_streak']:>9.0f}")

print("\n=== 2. 연도 분리 (baseline vs A30%) ===")
print(f"{'기간':8s}{'config':10s}{'거래':>6s}{'승률':>8s}{'capital':>11s}{'MDD':>10s}")
for yname, (s, e) in [("2023", ("2023-01-01", "2023-12-31")),
                      ("2024", ("2024-01-01", "2024-12-31"))]:
    for lab, pct in [("baseline", None), ("A>=30%", 30)]:
        m = met(run(spec_for(s, e, pct)))
        print(f"{yname:8s}{lab:10s}{m['trades']:>6.0f}{m['win']:>8.3f}"
              f"{m['cap']:>+11.4f}{m['mdd']:>10.4f}")

print("\n=== 3. A30%가 차단한 거래 분석 (full) ===")
b_df = keyed(grid[None])
a_df = keyed(grid[30])
blocked = b_df[~b_df["k"].isin(set(a_df["k"]))].copy()
n = len(blocked)
if n:
    avg_ret = blocked["return_pct"].mean()
    stop_ratio = (blocked["exit_reason"] == "stop_loss").mean()
    missed = int((blocked["return_pct"] > 0).sum())
    win_avg = blocked[blocked["return_pct"] > 0]["return_pct"].mean() if missed else 0.0
    print(f"차단된 거래: {n}건")
    print(f"  차단 거래 평균손익: {avg_ret*100:+.2f}%  (음수일수록 '나쁜 거래를 잘 막음')")
    print(f"  차단 중 손절 비율: {stop_ratio*100:.0f}%")
    print(f"  missed(차단했지만 수익): {missed}건 (그 평균 {win_avg*100:+.2f}%)")
    print("\n  차단 거래 손익 나쁜 순 10건:")
    for _, r in blocked.sort_values("return_pct").head(10).iterrows():
        print(f"    {r['ticker']} {pd.to_datetime(r['entry_date']).date()} "
              f"{r['return_pct']*100:+.1f}% [{r.get('exit_reason', '')}]")
print("\ndone")
