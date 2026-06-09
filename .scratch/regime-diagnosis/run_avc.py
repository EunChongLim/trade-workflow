"""A30/A35 확정 검증 — 견고성(반기·장세·코스피구간) 사후분할 분석.

baseline/A30/A35 각 1 run(전체 2023-24)의 거래를 코스피 장세 구간으로 사후분할한다.
별도 run 없이 같은 거래 목록을 구간 라벨로 grouping(30+ run → 3 run).
수치는 전부 백테스트 가설. 가속 하네스(MemOhlcv, 절대 거래수 ±1) — config 간 상대비교는 정확.

주 분석축 = 전황식 코스피 1·2·3구간 (책 기준, 사용자 지정):
  1 정배열  : 코스피 ma20 > ma60 > ma120
  2 20선위  : 코스피 close >= ma20 (비정배열)
  3 20선아래: 코스피 close < ma20
보조축 = 200일선 상승/횡보/하락 (★책 원칙 그대로 아님 — 보조 장세분석):
  상승: close>ma200 & ma200 우상향 / 하락: close<ma200 & ma200 우하향 / 그 외 횡보
구간 정의·경계는 결과에 함께 출력(사용자 1c).

실행 (cwd 무관):
    .venv/Scripts/python.exe -u .scratch/regime-diagnosis/run_avc.py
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
_base_ds = CachedDataSource(KisDataSource.from_env(cache), cache_dir=cache)


class MemOhlcvDataSource:
    """측정 가속 래퍼 — 전체 ohlcv 1회 메모리 로드 후 슬라이싱. 미로드 종목 base fallback,
    ohlcv 외 호출(get_index_ohlcv 등)은 전부 base passthrough."""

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


def spec_for(a_pct=None):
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
    if a_pct is not None:
        spec.nodes.append(
            NodeSpec(id="ovh", type="overheat_filter",
                     params={"max_gain_pct": a_pct / 100.0, "gain_lookback": 20})
        )
        for e in spec.edges:
            if e.source == "trend_t" and e.target == "pullback":
                e.target = "ovh"
        spec.edges.append(EdgeSpec(source="ovh", target="pullback"))
    return spec


def run(spec):
    res = Pipeline(spec).run(ExecutionContext(data_source=ds))
    return res.node_results[res.terminal_node_ids[0]]


# ── 코스피 장세 구간 라벨 ───────────────────────────────────────────────
def kospi_regimes():
    idx = ds.get_index_ohlcv("0001", date(2022, 3, 1), date(2024, 12, 30))
    idx = idx.sort_values("date").reset_index(drop=True)
    idx["date"] = pd.to_datetime(idx["date"])
    c = idx["close"].astype("float64")
    idx["ma20"] = c.rolling(20).mean()
    idx["ma60"] = c.rolling(60).mean()
    idx["ma120"] = c.rolling(120).mean()
    idx["ma200"] = c.rolling(200).mean()
    idx["ma200_slope"] = idx["ma200"] - idx["ma200"].shift(20)
    idx["close_f"] = c

    def jh(r):
        if pd.isna(r["ma120"]):
            return None
        if r["close_f"] < r["ma20"]:
            return "3_20선아래"
        if r["ma20"] > r["ma60"] > r["ma120"]:
            return "1_정배열"
        return "2_20선위"

    def m2(r):
        if pd.isna(r["ma200"]) or pd.isna(r["ma200_slope"]):
            return None
        above = r["close_f"] > r["ma200"]
        up = r["ma200_slope"] > 0
        if above and up:
            return "상승"
        if (not above) and (not up):
            return "하락"
        return "횡보"

    idx["jh"] = idx.apply(jh, axis=1)
    idx["m2"] = idx.apply(m2, axis=1)
    return idx[["date", "jh", "m2"]]


def half(d):
    y, m = d.year, d.month
    return f"{y}H{1 if m <= 6 else 2}"


# ── run 3개 ────────────────────────────────────────────────────────────
CONFIGS = [("baseline", None), ("A30", 30), ("A35", 35)]
regimes = kospi_regimes()
print("[kospi] regime labels ready", flush=True)

dfs = {}
metas = {}
for name, pct in CONFIGS:
    t0 = time.time()
    rows = run(spec_for(pct))
    el = time.time() - t0
    df = pd.DataFrame(rows)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    df = df.merge(regimes, left_on="entry_date", right_on="date", how="left")
    df["half"] = df["entry_date"].apply(half)
    df["k"] = df["ticker"] + "_" + df["entry_date"].astype(str)
    dfs[name] = df
    metas[name] = rows[0]["metrics"]
    print(f"[{el:6.1f}s] {name} done (trades={len(rows)})", flush=True)


def winrate(s):
    return (s > 0).mean() if len(s) else float("nan")


# ── 0. 전체 요약 ───────────────────────────────────────────────────────
print("\n=== 0. 전체 요약 (capital=복리 전체값, 구간별은 거래단위) ===")
print(f"{'config':10s}{'거래':>5s}{'승률':>7s}{'capital':>10s}{'MDD':>9s}{'평균익':>8s}{'평균손':>8s}")
for name in dfs:
    df, m = dfs[name], metas[name]
    w = df[df["return_pct"] > 0]["return_pct"]
    lo = df[df["return_pct"] <= 0]["return_pct"]
    print(f"{name:10s}{len(df):>5d}{m['win_rate']:>7.3f}{m['capital_return']:>+10.4f}"
          f"{m['capital_max_drawdown']:>9.4f}{w.mean() * 100:>+7.2f}%{lo.mean() * 100:>+7.2f}%")

# ── 구간 경계 요약 (1c — 분류 결과 가시화) ──────────────────────────────
print("\n=== 구간 정의·코스피 일수 (2023-2024 영업일 기준) ===")
rg23 = regimes[(regimes["date"] >= "2023-01-01") & (regimes["date"] <= "2024-12-31")]
print("전황식 코스피:  " + "  ".join(
    f"{k}={int((rg23['jh'] == k).sum())}일" for k in ["1_정배열", "2_20선위", "3_20선아래"]))
print("200일선(보조):  " + "  ".join(
    f"{k}={int((rg23['m2'] == k).sum())}일" for k in ["상승", "횡보", "하락"]))


def regime_section(title, col, labels):
    print(f"\n=== {title} ===")
    print(f"{'구간':12s}{'config':10s}{'거래':>5s}{'승률':>7s}{'평균수익':>9s}{'평균익':>8s}{'평균손':>8s}")
    for lab in labels:
        for name in dfs:
            sub = dfs[name][dfs[name][col] == lab]
            n = len(sub)
            if n == 0:
                print(f"{lab:12s}{name:10s}{0:>5d}{'  -':>7s}{'  -':>9s}{'  -':>8s}{'  -':>8s}")
                continue
            r = sub["return_pct"]
            w = r[r > 0]
            lo = r[r <= 0]
            print(f"{lab:12s}{name:10s}{n:>5d}{winrate(r):>7.3f}{r.mean() * 100:>+8.2f}%"
                  f"{(w.mean() * 100 if len(w) else float('nan')):>+7.2f}%"
                  f"{(lo.mean() * 100 if len(lo) else float('nan')):>+7.2f}%")
        print()


# ── 1. 전황식 코스피 1·2·3구간 (주 분석축) ──────────────────────────────
regime_section("1. 전황식 코스피 1·2·3구간별 (★주 분석축, 책 기준)",
               "jh", ["1_정배열", "2_20선위", "3_20선아래"])

# ── 2. 200일선 상승/횡보/하락 (보조축) ──────────────────────────────────
regime_section("2. 200일선 상승/횡보/하락장별 (보조 장세분석, 책 원칙 그대로 아님)",
               "m2", ["상승", "횡보", "하락"])

# ── 3. 반기별 ──────────────────────────────────────────────────────────
regime_section("3. 반기별", "half", ["2023H1", "2023H2", "2024H1", "2024H2"])

# ── 4. A30/A35 차단 거래 분석 (baseline 대비) ───────────────────────────
base_k = set(dfs["baseline"]["k"])
for name in ["A30", "A35"]:
    blocked = dfs["baseline"][~dfs["baseline"]["k"].isin(set(dfs[name]["k"]))].copy()
    n = len(blocked)
    print(f"\n=== 4. {name} 차단 거래 분석 (baseline 대비, 음수일수록 나쁜거래 잘막음) ===")
    if n == 0:
        print("  차단 없음")
        continue
    avg = blocked["return_pct"].mean()
    stop = (blocked["exit_reason"] == "stop_loss").mean()
    missed = int((blocked["return_pct"] > 0).sum())
    win_avg = blocked[blocked["return_pct"] > 0]["return_pct"].mean() if missed else 0.0
    print(f"  차단 {n}건 | 평균손익 {avg * 100:+.2f}% | 손절비율 {stop * 100:.0f}% | "
          f"missed(수익차단) {missed}건(평균 {win_avg * 100:+.2f}%)")
    # 구간 분포
    print("  차단거래 전황식 구간 분포: " + "  ".join(
        f"{k}={int((blocked['jh'] == k).sum())}" for k in ["1_정배열", "2_20선위", "3_20선아래"]))
    print("  차단거래 손익 나쁜 10건:")
    for _, r in blocked.sort_values("return_pct").head(10).iterrows():
        print(f"    {r['ticker']} {r['entry_date'].date()} {r['return_pct'] * 100:+.1f}% "
              f"[{r.get('exit_reason', '')}] ({r['jh']})")

print("\ndone")
