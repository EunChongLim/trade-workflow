"""20-B(control) + 20-C(ma20 slope) 측정 — baseline 대비.

- 20-B: close>=ma20 hard filter (책 '20선 이탈 매수 보류' 최근접, control. 채택 후보 아님)
- 20-C: ma20 기울기>=0 (close<ma20 허용, 하락 전환만 제외 — 책 원칙 코드화 가설)
타점(trend_t→pullback 사이)에 동적 삽입. 수치는 백테스트 가설.

실행: .venv/Scripts/python.exe ../.scratch/regime-diagnosis/run_20bc.py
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
from swing_trader.nodes import EdgeSpec, ExecutionContext, NodeSpec, Pipeline  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402

START, END = "2023-01-01", "2024-12-31"
FAIL6 = [
    ("015760", "한국전력", "2024-12-04"), ("010130", "고려아연", "2024-12-13"),
    ("017670", "SK텔레콤", "2024-12-17"), ("006280", "녹십자", "2024-10-29"),
    ("069620", "대웅제약", "2024-10-29"), ("207940", "삼성바이오로직스", "2024-10-29"),
]

register_all_nodes()
cache = Path(".cache")
ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)
store = WorkspaceStore(cache / "workspaces")


def base_spec():
    spec = store.get("claude", "jeonhwang-watchlist-sizing-v1").spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = START
            n.params["end_date"] = END
            n.params["stop_loss_pct"] = 0.05
            n.params["take_profit_pct"] = 0.05
        if n.type == "liquidation_signal":
            n.params["stop_loss_pct"] = 0.05
            n.params["take_profit_pct"] = 0.05
    return spec


def add_filter(spec, nid, ntype, params):
    spec.nodes.append(NodeSpec(id=nid, type=ntype, params=params))
    for e in spec.edges:
        if e.source == "trend_t" and e.target == "pullback":
            e.target = nid
    spec.edges.append(EdgeSpec(source=nid, target="pullback"))
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


def met(rows):
    m = rows[0]["metrics"]
    df = pd.DataFrame(rows).sort_values("entry_date")
    streak = mx = 0
    for er in df["exit_reason"]:
        if er == "stop_loss":
            streak += 1
            mx = max(mx, streak)
        else:
            streak = 0
    return {"cap": m["capital_return"], "mdd": m["capital_max_drawdown"],
            "win": m["win_rate"], "trades": m["trade_count"], "avg": m["avg_return"],
            "streak": mx}


def keyed(rows):
    df = pd.DataFrame(rows)
    df["k"] = df["ticker"] + "_" + pd.to_datetime(df["entry_date"]).astype(str)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    return df


CONFIGS = [
    ("baseline", None),
    ("20B_close>=ma20", ("price_vs_ma_filter", {"ma_period": 20, "direction": "above"})),
    ("20C_slope5", ("moving_average_slope_filter",
                    {"ma_period": 20, "slope_period": 5, "min_slope_pct": 0.0})),
    ("20C_slope20", ("moving_average_slope_filter",
                     {"ma_period": 20, "slope_period": 20, "min_slope_pct": 0.0})),
]

results = []
for name, f in CONFIGS:
    print(f"{name} 실행...")
    spec = base_spec()
    if f:
        add_filter(spec, "f20", f[0], f[1])
    rows = run(spec)
    results.append((name, met(rows), keyed(rows)))

print(f"\n{'config':18s}{'거래':>6s}{'승률':>8s}{'capital':>11s}{'MDD':>10s}{'평균':>9s}{'연속손절':>8s}")
print("-" * 62)
for name, m, _ in results:
    print(f"{name:18s}{m['trades']:>6.0f}{m['win']:>8.3f}{m['cap']:>+11.4f}"
          f"{m['mdd']:>10.4f}{m['avg']:>+9.4f}{m['streak']:>8.0f}")

base_keyed = results[0][2]
print("\n실패 6건 진입/차단:")
print(f"{'종목':16s}" + "".join(f"{n[:12]:>13s}" for n, _, _ in results))
for tk, nm, buyd in FAIL6:
    bd = pd.Timestamp(buyd)
    cells = []
    for _, _, kdf in results:
        sub = kdf[(kdf["ticker"] == tk) & ((kdf["entry_date"] - bd).abs() <= pd.Timedelta(days=3))]
        cells.append("차단" if len(sub) == 0 else f"진입{sub.iloc[0]['return_pct']*100:+.0f}%")
    print(f"{nm:16s}" + "".join(f"{x:>13s}" for x in cells))
print("\ndone")
