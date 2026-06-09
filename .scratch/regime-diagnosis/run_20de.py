"""20-D/E 임시 실험 — 20선 아래 매수 '허용범위 축소' 측정 (baseline·20-B·A30·A35 대비).

목적: 20선 아래 매수를 *완전 차단*(20-B, 역효과 확인됨)이 아니라 *허용범위를 줄였을 때*
성과가 유지되는지. 정식 노드 아님 — 임시 실험. 수치는 전부 백테스트 가설.

책 정합성(반드시 분리해서 읽을 것):
- 20-B close>=ma20 : Strict 전황식(20선 이탈 매수 보류 최근접). 2023-24 성과 악화, 미채택.
- A30/A35 overheat : Strict 전황식(끝물 경계).
- 20-D/E           : 20선 아래 일부 허용 → 전황식 순수 구현 아님. Adaptive(성과 변형).
                     결과가 좋아도 '책 원칙 그대로'라고 표현하지 말 것.

20-D: close>=ma20 OR (close>=ma20*(1-margin) AND ma20_slope5>=0 AND rebound)
      rebound ∈ {prev_close, open, prev_low} 개별 측정.
20-E: close>=ma20*(1-margin), margin ∈ {0.01, 0.02, 0.03} 개별.

실행 (backend cwd):
    .venv/Scripts/python.exe -u ../.scratch/regime-diagnosis/run_20de.py \
        > ../.scratch/regime-diagnosis/20de_out.txt 2>&1
"""

from __future__ import annotations

import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from pydantic import Field

# cwd 독립 — 어디서 실행해도 backend 기준 (.cache/.env/workspaces 경로 안정)
os.chdir(Path(__file__).resolve().parents[2] / "backend")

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
from swing_trader.nodes.base import FilterNode, ParamsBase  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.nodes.registry import register_node  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402


class RelaxedMa20Params(ParamsBase):
    margin: float = Field(default=0.0, ge=0.0, description="close>=ma20*(1-margin) 허용폭")
    require_slope: bool = Field(default=False, description="ma20 5일 기울기>=0 요구")
    rebound: str | None = Field(default=None, description="prev_close/open/prev_low/None")
    ma_period: int = Field(default=20, ge=2)
    slope_period: int = Field(default=5, ge=1)


class RelaxedMa20Node(FilterNode):
    """20선 생존(완화) 실험 노드 — close>=ma20면 무조건 통과, 아래면 조건부 허용.

    margin=0 + slope/rebound off → 20-B(close>=ma20 strict)와 동치.
    20선 아래 매수를 일부 허용하므로 전황식 순수 구현 아님(Adaptive 성과 변형).
    기준일=직전 영업일(group.iloc[-1]), look-ahead 0 (다른 필터 노드 패턴 동일).
    """

    type_name = "relaxed_ma20_survive_exp"
    display_name = "20선 생존(완화·실험)"
    Params = RelaxedMa20Params

    def _filter(self, df, context):
        if context.data_source is None:
            raise RuntimeError("relaxed_ma20_survive_exp requires data_source")
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        p = self.params
        today = context.now()
        lookback = (p.ma_period + p.slope_period) * 2 + 14
        start = today - timedelta(days=lookback)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        passed: list[str] = []
        for t in tickers:
            g = ohlcv[ohlcv["ticker"] == t].sort_values("date")
            if len(g) < p.ma_period:
                continue
            closes = g["close"].astype("float64")
            cur = float(closes.iloc[-1])
            ma = float(closes.iloc[-p.ma_period :].mean())
            if ma <= 0:
                continue
            if cur >= ma:  # 20선 위 — 무조건 통과
                passed.append(t)
                continue
            # 20선 아래 — 완화 허용 판정
            if cur < ma * (1.0 - p.margin):  # margin 밖으로 이탈 → 제외
                continue
            if p.require_slope:
                ma_series = closes.rolling(p.ma_period).mean()
                if len(ma_series) < p.slope_period + 1:
                    continue
                ma_now = ma_series.iloc[-1]
                ma_past = ma_series.iloc[-(p.slope_period + 1)]
                if pd.isna(ma_now) or pd.isna(ma_past) or ma_past <= 0:
                    continue
                if (ma_now - ma_past) / ma_past < 0:  # 하락 기울기 → 제외
                    continue
            if p.rebound is not None:
                if len(g) < 2:
                    continue
                if p.rebound == "prev_close":
                    ok = cur > float(closes.iloc[-2])
                elif p.rebound == "open":
                    ok = cur > float(g["open"].iloc[-1])
                elif p.rebound == "prev_low":
                    ok = cur > float(g["low"].iloc[-2])
                else:
                    ok = True
                if not ok:  # 반등 신호 없음 → 제외
                    continue
            passed.append(t)
        return df[df["ticker"].isin(passed)].copy()


register_all_nodes()
register_node(RelaxedMa20Node)

cache = Path(".cache")
_base_ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)


class MemOhlcvDataSource:
    """측정 가속 래퍼 — 전체 ohlcv 1회 메모리 로드 후 슬라이싱(거래일마다 반복되는 parquet read 제거).

    정확성: get_ohlcv 결과는 base(CachedDataSource)와 동일(같은 종목·[start,end]·date순).
    미로드 종목은 base로 fallback(정확성 보장). ohlcv 외 호출은 전부 base passthrough.
    """

    def __init__(self, base, prefetch_tickers, start, end):
        self._base = base
        self._cache: dict = {}
        self._loaded: set = set()
        self._load(list(prefetch_tickers), start, end)

    def _load(self, tickers, start, end):
        df = self._base.get_ohlcv(tickers, start, end)
        if len(df):
            df = df.copy()
            df["date"] = pd.to_datetime(df["date"])
            for t, g in df.groupby("ticker"):
                self._cache[t] = g.sort_values("date").reset_index(drop=True)
        self._loaded.update(tickers)

    def get_ohlcv(self, tickers, start, end):
        miss = [t for t in tickers if t not in self._loaded]
        if miss:
            self._load(miss, start, end)
        s, e = pd.Timestamp(start), pd.Timestamp(end)
        frames = []
        for t in tickers:
            g = self._cache.get(t)
            if g is None or len(g) == 0:
                continue
            frames.append(g[(g["date"] >= s) & (g["date"] <= e)])
        if not frames:
            return pd.DataFrame(
                columns=["ticker", "date", "open", "high", "low", "close", "volume"]
            )
        return pd.concat(frames, ignore_index=True)

    def __getattr__(self, name):
        return getattr(self._base, name)


_tickers_all = [p.stem for p in (cache / "ohlcv_v2").glob("*.parquet")]
ds = MemOhlcvDataSource(_base_ds, _tickers_all, date(2021, 6, 1), date(2024, 12, 30))
print(f"[mem] prefetched {len(_tickers_all)} tickers", flush=True)
store = WorkspaceStore(cache / "workspaces")

START, END = "2023-01-01", "2024-12-31"
FAIL6 = [
    ("015760", "한국전력", "2024-12-04"),
    ("010130", "고려아연", "2024-12-13"),
    ("017670", "SK텔레콤", "2024-12-17"),
    ("006280", "녹십자", "2024-10-29"),
    ("069620", "대웅제약", "2024-10-29"),
    ("207940", "삼성바이오로직스", "2024-10-29"),
]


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
    diag = rows[0].get("diagnostics", {})
    df = pd.DataFrame(rows)
    wins = df[df["return_pct"] > 0]["return_pct"]
    losses = df[df["return_pct"] <= 0]["return_pct"]
    return {
        "cap": m["capital_return"],
        "mdd": m["capital_max_drawdown"],
        "win": m["win_rate"],
        "trades": m["trade_count"],
        "payoff": diag.get("payoff", {}).get("payoff_ratio", float("nan")),
        "avg_win": wins.mean() if len(wins) else float("nan"),
        "avg_loss": losses.mean() if len(losses) else float("nan"),
    }


def keyed(rows):
    df = pd.DataFrame(rows)
    df["k"] = df["ticker"] + "_" + pd.to_datetime(df["entry_date"]).astype(str)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    return df


# (name, kind, params, 책정합성)
CONFIGS = [
    ("baseline", None, None, "기준(필터없음)"),
    ("20B_m0", "relax", {"margin": 0.0}, "Strict(20선이탈보류 최근접)"),
    ("A30", "overheat", {"max_gain_pct": 0.30, "gain_lookback": 20}, "Strict(끝물경계)"),
    ("A35", "overheat", {"max_gain_pct": 0.35, "gain_lookback": 20}, "Strict(끝물경계)"),
    ("20D_m2_sl_pclose", "relax",
     {"margin": 0.02, "require_slope": True, "rebound": "prev_close"}, "Adaptive(20선아래허용)"),
    ("20D_m2_sl_open", "relax",
     {"margin": 0.02, "require_slope": True, "rebound": "open"}, "Adaptive(20선아래허용)"),
    ("20D_m2_sl_plow", "relax",
     {"margin": 0.02, "require_slope": True, "rebound": "prev_low"}, "Adaptive(20선아래허용)"),
    ("20E_m1", "relax", {"margin": 0.01}, "Adaptive(20선아래허용)"),
    ("20E_m2", "relax", {"margin": 0.02}, "Adaptive(20선아래허용)"),
    ("20E_m3", "relax", {"margin": 0.03}, "Adaptive(20선아래허용)"),
]

results = []
for name, kind, params, book in CONFIGS:
    t0 = time.time()
    spec = base_spec()
    if kind == "relax":
        add_filter(spec, "f20", "relaxed_ma20_survive_exp", params)
    elif kind == "overheat":
        add_filter(spec, "ovh", "overheat_filter", params)
    rows = run(spec)
    el = time.time() - t0
    results.append((name, met(rows), keyed(rows), book))
    print(f"[{el:6.1f}s] {name} done (trades={len(rows)})", flush=True)

print("\n=== 메인 비교 (수치=백테스트 가설) ===")
hdr = (f"{'config':18s}{'거래':>5s}{'승률':>7s}{'capital':>10s}{'MDD':>9s}"
       f"{'손익비':>7s}{'평균익':>8s}{'평균손':>8s}  책정합성")
print(hdr)
print("-" * 78)
for name, m, _, book in results:
    print(f"{name:18s}{m['trades']:>5.0f}{m['win']:>7.3f}{m['cap']:>+10.4f}"
          f"{m['mdd']:>9.4f}{m['payoff']:>7.2f}{m['avg_win'] * 100:>+7.2f}%"
          f"{m['avg_loss'] * 100:>+7.2f}%  {book}")

# baseline 대비 차단 분석
base_k = results[0][2]
print("\n=== baseline 대비 차단 분석 (음수일수록 '나쁜 거래 잘 막음') ===")
print(f"{'config':18s}{'차단수':>7s}{'차단평균손익':>13s}{'missed(수익차단)':>16s}")
for name, _, kdf, _ in results[1:]:
    blocked = base_k[~base_k["k"].isin(set(kdf["k"]))]
    n = len(blocked)
    if n:
        avg = blocked["return_pct"].mean()
        missed = int((blocked["return_pct"] > 0).sum())
        print(f"{name:18s}{n:>7d}{avg * 100:>+12.2f}%{missed:>16d}")
    else:
        print(f"{name:18s}{n:>7d}{'  n/a':>13s}{0:>16d}")

# 6건 차단표
print("\n=== 실패 6건 진입(수익률)/차단 ===")
print(f"{'종목':14s}" + "".join(f"{n[:10]:>11s}" for n, _, _, _ in results))
for tk, nm, buyd in FAIL6:
    bd = pd.Timestamp(buyd)
    cells = []
    for _, _, kdf, _ in results:
        sub = kdf[(kdf["ticker"] == tk) & ((kdf["entry_date"] - bd).abs() <= pd.Timedelta(days=3))]
        cells.append("차단" if len(sub) == 0 else f"{sub.iloc[0]['return_pct'] * 100:+.0f}%")
    print(f"{nm:14s}" + "".join(f"{x:>11s}" for x in cells))
print("\ndone")
