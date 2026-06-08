"""1차 패치 단계별 백테스트 비교 — baseline(sizing-v1) vs 가설별 단독 패치.

시드를 건드리지 않고 sizing-v1 spec에 필터를 동적 삽입해 비교한다.
1순위(20선 생존)는 백테스트 결과 역효과(-14%p)로 폐기.
2순위(과열/끝물)를 가설 A/B/C/E 단독으로 측정.

실행 (backend cwd):
    .venv/Scripts/python.exe ../.scratch/regime-diagnosis/run_patch_backtest.py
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

START, END = "2023-01-01", "2024-12-31"
# (종목, 이름, 매수일) — 날짜 매칭으로 정확히 그 거래를 찾는다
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


def add_overheat(spec, **oh):
    """타점: trend_t → pullback 사이에 과열/끝물 제외 삽입."""
    spec.nodes.append(NodeSpec(id="overheat", type="overheat_filter", params=oh))
    for e in spec.edges:
        if e.source == "trend_t" and e.target == "pullback":
            e.target = "overheat"
    spec.edges.append(EdgeSpec(source="overheat", target="pullback"))
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


def summ(rows, label):
    df = pd.DataFrame(rows)
    m = rows[0]["metrics"]
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    f6 = {}
    for tk, nm, buyd in FAIL6:
        bd = pd.Timestamp(buyd)
        sub = df[(df["ticker"] == tk) & ((df["entry_date"] - bd).abs() <= pd.Timedelta(days=3))]
        f6[nm] = "차단" if len(sub) == 0 else f"진입{sub.iloc[0]['return_pct']*100:+.1f}%"
    return {
        "label": label, "trades": m["trade_count"], "win": m["win_rate"],
        "cap": m["capital_return"], "mdd": m["capital_max_drawdown"],
        "avg": m["avg_return"], "hold": m["avg_hold_days"], "f6": f6,
    }


# 가설별 단독 (수치는 백테스트 가설)
CONFIGS = [
    ("baseline", None),
    ("A_gain20d>=30%", {"max_gain_pct": 0.30, "gain_lookback": 20}),
    ("B_dev60>=15%", {"max_dev_mid_pct": 0.15, "mid_period": 60}),
    ("C_dev120>=25%", {"max_dev_long_pct": 0.25, "long_period": 120}),
    ("E_drop>=15%", {"max_drop_pct": 0.15, "high_lookback": 20}),
]

results = []
for name, kw in CONFIGS:
    print(f"{name} 실행...")
    spec = base_spec()
    if kw:
        add_overheat(spec, **kw)
    results.append(summ(run(spec), name))

print(f"\n{'config':16s}{'거래':>6s}{'승률':>8s}{'capital':>11s}{'MDD':>10s}{'평균':>9s}")
print("-" * 60)
for r in results:
    print(f"{r['label']:16s}{r['trades']:>6.0f}{r['win']:>8.3f}"
          f"{r['cap']:>+11.4f}{r['mdd']:>10.4f}{r['avg']:>+9.4f}")

print("\n실패 6건 진입/차단 (날짜 매칭):")
print(f"{'종목':16s}" + "".join(f"{r['label'][:11]:>13s}" for r in results))
for _, nm, _ in FAIL6:
    print(f"{nm:16s}" + "".join(f"{r['f6'][nm]:>13s}" for r in results))
print("\ndone")
