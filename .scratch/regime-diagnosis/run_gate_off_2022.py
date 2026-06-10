"""시황 게이트 OFF 검증 — 2022 약세장에서 게이트 방어 기여도 분리.

선행: run_oos_2022.py (게이트 ON 결과: 2022 진입 3건뿐 = 게이트가 약세장을 거의 차단).
이번 질문: trend_t(market_trend_filter, 코스피 20선)를 끄면(=게이트 OFF):
  1. 2022 진입이 몇 건으로 폭증하나 (3건 → ?)
  2. 게이트 없이 약세장 진입 시 손익이 깨지나 (= 게이트 방어 기여도 분리)
  3. 20선 아래 매수가 약세장에서 정말 위험한지 — 게이트 없을 때 표본 확보해 직접 측정

4-cell: {baseline(overheat off), A35(overheat on)} × {gate ON, gate OFF}.
  gate ON 2개 = run_oos_2022.py 재현(대조 + 결정론 재현성 확인).
  gate OFF 2개 = 신규(★핵심). gate OFF를 먼저 실행해 핵심 출력을 앞당김.
기간 2022-01-01~2024-12-31. 수치=백테스트 가설. MemOhlcv 가속(run_oos_2022 동형).

게이트 OFF 구현: market_trend_filter엔 enabled 파라미터가 없음(overheat와 다름).
  → spec에서 trend_t 노드를 제거하고 wl_t→overheat 직결로 배선 우회.

실행: .venv/Scripts/python.exe -u .scratch/regime-diagnosis/run_gate_off_2022.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

os.chdir(Path(__file__).resolve().parents[2] / "backend")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.nodes import ExecutionContext, Pipeline  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402

register_all_nodes()
cache = Path(".cache")
_base_ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)


class MemOhlcvDataSource:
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
ds = MemOhlcvDataSource(_base_ds, _tickers_all, date(2021, 5, 14), date(2024, 12, 30))
print(f"[mem] prefetched {len(_tickers_all)} tickers", flush=True)
store = WorkspaceStore(cache / "workspaces")
START, END = "2022-01-01", "2024-12-31"


def load(overheat_enabled: bool, gate_enabled: bool):
    """시드 spec 로드. gate_enabled=False면 trend_t 노드 제거 + wl_t→overheat 직결."""
    spec = store.get("claude", "jeonhwang-watchlist-sizing-v1").spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = START
            n.params["end_date"] = END
        if n.id == "overheat":
            n.params["enabled"] = overheat_enabled
    if not gate_enabled:
        # 게이트 우회: trend_t 제거 후 wl_t→trend_t 엣지를 wl_t→overheat로 재배선,
        # trend_t→overheat 엣지는 제거.
        spec.nodes = [n for n in spec.nodes if n.id != "trend_t"]
        new_edges = []
        for e in spec.edges:
            if e.source == "trend_t":
                continue
            if e.target == "trend_t":
                e = e.model_copy(update={"target": "overheat"})
            new_edges.append(e)
        spec.edges = new_edges
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


def kospi_regimes():
    idx = ds.get_index_ohlcv("0001", date(2021, 5, 1), date(2024, 12, 30))
    idx = idx.sort_values("date").reset_index(drop=True)
    idx["date"] = pd.to_datetime(idx["date"])
    c = idx["close"].astype("float64")
    idx["ma20"] = c.rolling(20).mean()
    idx["ma60"] = c.rolling(60).mean()
    idx["ma120"] = c.rolling(120).mean()
    idx["cf"] = c

    def jh(r):
        if pd.isna(r["ma120"]):
            return None
        if r["cf"] < r["ma20"]:
            return "3_20선아래"
        if r["ma20"] > r["ma60"] > r["ma120"]:
            return "1_정배열"
        return "2_20선위"

    idx["kjh"] = idx.apply(jh, axis=1)
    return idx[["date", "kjh"]]


regimes = kospi_regimes()
print("[kospi] regime labels ready", flush=True)


def stock_above_ma20(tk: str, entry) -> bool | None:
    """진입 신호일(=진입 전 거래일) 종가가 직전 20일 ma20 위였나."""
    g = ds.get_ohlcv([tk], entry - timedelta(days=55), entry)
    g = g[g["ticker"] == tk].copy()
    g = g[pd.to_datetime(g["date"]) < pd.Timestamp(entry)].sort_values("date")
    if len(g) < 20:
        return None
    closes = g["close"].astype("float64")
    return bool(closes.iloc[-1] >= closes.iloc[-20:].mean())


def enrich(rows):
    df = pd.DataFrame(rows)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    df["year"] = df["entry_date"].dt.year
    df["ma20_above"] = [stock_above_ma20(t.ticker, t.entry_date) for t in df.itertuples()]
    df = df.merge(regimes, left_on="entry_date", right_on="date", how="left")
    return df


def wr(s):
    return (s > 0).mean() if len(s) else float("nan")


# gate OFF 먼저(★핵심) → gate ON 재현. overheat off=baseline / on=A35.
COMBOS = [
    ("A35_gateOFF", True, False),
    ("base_gateOFF", False, False),
    ("A35_gateON", True, True),
    ("base_gateON", False, True),
]

results = {}
for label, oh, gate in COMBOS:
    t0 = time.time()
    rows = run(load(oh, gate))
    el = time.time() - t0
    df = enrich(rows)
    results[label] = (df, rows[0]["metrics"])
    print(f"[{el:6.1f}s] {label} done (trades={len(rows)})", flush=True)


def year_x_ma20(df, label):
    print(f"\n[{label}] 연도 × 진입시점 종목 20선")
    print(f"{'연도':<6s}{'위치':10s}{'거래':>5s}{'승률':>7s}{'평균손익':>9s}")
    for y in [2022, 2023, 2024]:
        for ab, lab in [(True, "종목20선위"), (False, "종목20선아래")]:
            sub = df[(df["year"] == y) & (df["ma20_above"] == ab)]
            r = sub["return_pct"]
            if len(sub):
                print(f"{y:<6d}{lab:10s}{len(sub):>5d}{wr(r):>7.3f}{r.mean() * 100:>+8.2f}%")
            else:
                print(f"{y:<6d}{lab:10s}{0:>5d}{'-':>7s}{'-':>9s}")
        na = df[(df["year"] == y) & (df["ma20_above"].isna())]
        if len(na):
            print(f"{y:<6d}{'(데이터미상)':10s}{len(na):>5d}")


def regime_x_ma20(df, label):
    print(f"\n[{label}] 코스피 장세 × 진입시점 종목 20선")
    print(f"{'코스피장세':12s}{'위치':12s}{'거래':>5s}{'승률':>7s}{'평균손익':>9s}")
    for reg in ["1_정배열", "2_20선위", "3_20선아래"]:
        for ab, lab in [(True, "종목20선위"), (False, "종목20선아래")]:
            sub = df[(df["kjh"] == reg) & (df["ma20_above"] == ab)]
            r = sub["return_pct"]
            if len(sub):
                print(f"{reg:12s}{lab:12s}{len(sub):>5d}{wr(r):>7.3f}{r.mean() * 100:>+8.2f}%")


# 0. 전체/연도별 (4조합)
print("\n=== 0. 전체/연도별 (2022-24, capital=복리 전체값, 연도=거래단위) ===")
for label, (df, m) in results.items():
    print(f"\n[{label}] 전체 capital={m['capital_return']:+.4f} "
          f"MDD={m['capital_max_drawdown']:.4f} 거래={len(df)}")
    print(f"  {'연도':<6s}{'거래':>5s}{'승률':>7s}{'평균손익':>9s}")
    for y in [2022, 2023, 2024]:
        sub = df[df["year"] == y]
        r = sub["return_pct"]
        if len(sub):
            print(f"  {y:<6d}{len(sub):>5d}{wr(r):>7.3f}{r.mean() * 100:>+8.2f}%")
        else:
            print(f"  {y:<6d}{0:>5d}{'-':>7s}{'-':>9s}")

# A. ★게이트 기여도 — 2022 약세장이 핵심 판정
print("\n=== A. ★게이트 기여도 분리 (gate ON vs OFF) ===")
print("(게이트 OFF면 2022 진입 폭증 예상 → 그 손익·전체 capital·MDD 변화가 방어 기여도)")
print(f"{'조합':14s}{'전체cap':>9s}{'MDD':>9s}{'총거래':>6s}"
      f"{'2022거래':>8s}{'22승률':>7s}{'22손익':>8s}")
for label, (df, m) in results.items():
    s22 = df[df["year"] == 2022]["return_pct"]
    w22 = wr(s22)
    a22 = s22.mean() * 100 if len(s22) else float("nan")
    print(f"{label:14s}{m['capital_return']:>+8.4f}{m['capital_max_drawdown']:>9.4f}"
          f"{len(df):>6d}{len(s22):>8d}{w22:>7.3f}{a22:>+7.2f}%")

# B. ★게이트 OFF에서 20선 아래가 약세장에 위험한가 — 표본 확보 후 직접 측정
print("\n=== B. ★게이트 OFF: 연도 × 진입시점 종목 20선 (표본 확보) ===")
print("(2022 행에 거래가 생기면 = 게이트가 막던 진입. 그 20선아래 손익이 핵심)")
for label in ["A35_gateOFF", "base_gateOFF"]:
    year_x_ma20(results[label][0], label)

# C. 게이트 OFF: 코스피 장세 × 종목 20선
print("\n=== C. 게이트 OFF: 코스피 장세 × 진입시점 종목 20선 ===")
for label in ["A35_gateOFF", "base_gateOFF"]:
    regime_x_ma20(results[label][0], label)

print("\ndone")
