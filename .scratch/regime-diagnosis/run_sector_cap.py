"""A 섹터 조합 — A35 위에 '타점 후보 섹터 cap'(리스크관리 가설) 측정.

⚠️ 책 정합성: 발굴의 sector_trend/sector_momentum은 책 ⑤섹터추세/④업종쏠림과 정합(좋은
섹터 '집중'). 이번 sector_cap(타점 후보 '분산')은 '한 섹터 쏠림 축소' 리스크관리 가설로,
책의 강한 섹터 집중 원칙과 충돌 가능. 성과 좋아도 바로 채택 말 것 — 리스크관리 옵션으로
분리 판단. 엔진 미수정(타점 후보 임시 필터로만). 모든 수치=백테스트 가설.

cap_N = 같은 섹터 타점 후보 최대 N종목. max_positions=3이라 cap_3 ≈ baseline control.
섹터 내 선택 = 기존 score_rel_strength(있으면)·없으면 ticker deterministic (새 점수 안 만듦).
위치: vr_cut_t → sector_cap → trade(타점). MemOhlcv 가속(run_avc 동형).

실행: .venv/Scripts/python.exe -u .scratch/regime-diagnosis/run_sector_cap.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from pydantic import Field

os.chdir(Path(__file__).resolve().parents[2] / "backend")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.nodes import EdgeSpec, ExecutionContext, NodeSpec, Pipeline  # noqa: E402
from swing_trader.nodes.base import FilterNode, ParamsBase  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.nodes.registry import register_node  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402


class SectorCapParams(ParamsBase):
    max_per_sector: int = Field(default=1, ge=1)


class SectorCapNode(FilterNode):
    """같은 섹터 타점 후보 최대 max_per_sector개만 통과(리스크관리 가설·실험).

    섹터=get_industry(.mst, 0콜). 섹터 내 우선순위 = score_rel_strength desc(있으면)
    아니면 ticker asc(deterministic). 섹터 미상은 각자 고유 취급(제한 안 걸림).
    """

    type_name = "sector_cap_exp"
    display_name = "섹터 cap(실험)"
    Params = SectorCapParams
    _dbg: dict = {"done": False}

    def _filter(self, df, context):
        if len(df) == 0:
            return df.copy()
        ds = context.data_source
        ind = ds.get_industry(df["ticker"].tolist())
        ind_by = dict(zip(ind["ticker"], ind["industry_code"]))
        d = df.copy()
        sec = d["ticker"].map(ind_by)
        d["_sec"] = sec.where(sec.notna(), "UNK_" + d["ticker"])
        if not SectorCapNode._dbg["done"]:
            print(f"[dbg] 타점후보 컬럼: {list(df.columns)}", flush=True)
            SectorCapNode._dbg["done"] = True
        if "score_rel_strength" in d.columns:
            d = d.sort_values("score_rel_strength", ascending=False)
        else:
            d = d.sort_values("ticker", ascending=True)
        keep = d.groupby("_sec", sort=False).head(self.params.max_per_sector)["ticker"]
        return df[df["ticker"].isin(set(keep))].copy()


register_all_nodes()
register_node(SectorCapNode)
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
ds = MemOhlcvDataSource(_base_ds, _tickers_all, date(2021, 6, 1), date(2024, 12, 30))
print(f"[mem] prefetched {len(_tickers_all)} tickers", flush=True)
store = WorkspaceStore(cache / "workspaces")
START, END = "2023-01-01", "2024-12-31"
PHARMA = [("006280", "녹십자"), ("069620", "대웅제약"), ("207940", "삼성바이오로직스")]


def load(name, overheat_enabled=True, sector_cap=None):
    spec = store.get("claude", name).spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = START
            n.params["end_date"] = END
        if n.id == "overheat":
            n.params["enabled"] = overheat_enabled
    if sector_cap is not None:
        spec.nodes.append(
            NodeSpec(id="seccap", type="sector_cap_exp", params={"max_per_sector": sector_cap})
        )
        for e in spec.edges:
            if e.source == "vr_cut_t" and e.target == "trade" and getattr(e, "target_port", None) == "타점":
                e.target = "seccap"
                e.target_port = None
        spec.edges.append(EdgeSpec(source="seccap", target="trade", target_port="타점"))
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
    w = df[df["return_pct"] > 0]["return_pct"]
    lo = df[df["return_pct"] <= 0]["return_pct"]
    return {
        "trades": m["trade_count"], "win": m["win_rate"], "cap": m["capital_return"],
        "mdd": m["capital_max_drawdown"],
        "payoff": diag.get("payoff", {}).get("payoff_ratio", float("nan")),
        "avg_win": w.mean() if len(w) else float("nan"),
        "avg_loss": lo.mean() if len(lo) else float("nan"),
        "loss_streak": mx,
    }


def keyed(rows):
    df = pd.DataFrame(rows)
    df["k"] = df["ticker"] + "_" + pd.to_datetime(df["entry_date"]).astype(str)
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    return df


def sector_of(tickers):
    ind = _base_ds.get_industry(list(set(tickers)))
    return dict(zip(ind["ticker"], ind["industry_code"]))


CASES = [
    ("baseline", "기준", lambda: load("jeonhwang-watchlist-sizing-v1", False)),
    ("A35", "책 끝물경계 정합(채택)", lambda: load("jeonhwang-watchlist-sizing-v1", True)),
    ("A35+cap1", "리스크관리·강집중충돌 큼", lambda: load("jeonhwang-watchlist-sizing-v1", True, 1)),
    ("A35+cap2", "리스크관리 절충", lambda: load("jeonhwang-watchlist-sizing-v1", True, 2)),
    ("A35+cap3", "≈baseline control", lambda: load("jeonhwang-watchlist-sizing-v1", True, 3)),
    ("A30(보조)", "책 끝물경계(보수)", lambda: load("jeonhwang-watchlist-sizing-a30-v1", True)),
]

results = []
for label, book, factory in CASES:
    t0 = time.time()
    rows = run(factory())
    el = time.time() - t0
    results.append((label, book, met(rows), keyed(rows), rows))
    print(f"[{el:6.1f}s] {label} done (trades={len(rows)})", flush=True)

print("\n=== 메인 비교 (수치=백테스트 가설) ===")
hdr = (f"{'case':12s}{'거래':>5s}{'승률':>7s}{'capital':>10s}{'MDD':>9s}{'손익비':>7s}"
       f"{'평균익':>8s}{'평균손':>8s}{'연속손절':>9s}  책정합성")
print(hdr)
print("-" * 96)
for label, book, m, _, _ in results:
    print(f"{label:12s}{m['trades']:>5.0f}{m['win']:>7.3f}{m['cap']:>+10.4f}{m['mdd']:>9.4f}"
          f"{m['payoff']:>7.2f}{m['avg_win'] * 100:>+7.2f}%{m['avg_loss'] * 100:>+7.2f}%"
          f"{m['loss_streak']:>9.0f}  {book}")

# A35 대비 차단/missed (cap 케이스)
a35_k = next(kdf for lbl, _, _, kdf, _ in results if lbl == "A35")
a35_set = set(a35_k["k"])
print("\n=== A35 대비 차단 분석 (sector_cap이 A35에서 무엇을 막나) ===")
print(f"{'case':12s}{'차단수':>7s}{'차단평균손익':>13s}{'missed(수익차단)':>16s}")
for label, _, _, kdf, _ in results:
    if "cap" not in label:
        continue
    blocked = a35_k[~a35_k["k"].isin(set(kdf["k"]))]
    n = len(blocked)
    if n:
        avg = blocked["return_pct"].mean()
        missed = int((blocked["return_pct"] > 0).sum())
        print(f"{label:12s}{n:>7d}{avg * 100:>+12.2f}%{missed:>16d}")
    else:
        print(f"{label:12s}{0:>7d}{'  n/a':>13s}{0:>16d}")

# 섹터별 손실 집중도 / 수익 기여도 (A35 vs cap1 vs cap2)
print("\n=== 섹터별 손익 (수익기여 sum·손실거래수) — 상위 6섹터 ===")
for label in ["A35", "A35+cap1", "A35+cap2"]:
    rows = next(r for lbl, _, _, _, r in results if lbl == label)
    df = pd.DataFrame(rows)
    secmap = sector_of(df["ticker"].tolist())
    df["sec"] = df["ticker"].map(secmap).fillna("UNK")
    g = df.groupby("sec")["return_pct"].agg(
        contrib="sum", n="count", losses=lambda s: int((s <= 0).sum())
    ).sort_values("contrib")
    hhi = ((df.groupby("sec").size() / len(df)) ** 2).sum()
    print(f"\n  [{label}] 거래 {len(df)} · 섹터집중 HHI={hhi:.3f} "
          f"(↑일수록 한 섹터 쏠림)")
    worst = g.head(3)
    best = g.tail(3)
    print(f"    손실기여 worst3: " + " | ".join(
        f"{s}:{r.contrib * 100:+.1f}%({int(r.n)}건,손{int(r.losses)})" for s, r in worst.iterrows()))
    print(f"    수익기여 best3 : " + " | ".join(
        f"{s}:{r.contrib * 100:+.1f}%({int(r.n)}건,손{int(r.losses)})" for s, r in best.iterrows()))

# 10/29 제약바이오 3건 처리
print("\n=== 10/29 제약바이오 3건 처리 (entry 2024-10-29 ±3) ===")
print(f"{'종목':16s}" + "".join(f"{lbl[:9]:>11s}" for lbl, _, _, _, _ in results))
bd = pd.Timestamp("2024-10-29")
for tk, nm in PHARMA:
    cells = []
    for _, _, _, kdf, _ in results:
        sub = kdf[(kdf["ticker"] == tk) & ((kdf["entry_date"] - bd).abs() <= pd.Timedelta(days=3))]
        cells.append("차단" if len(sub) == 0 else f"{sub.iloc[0]['return_pct'] * 100:+.0f}%")
    print(f"{nm:16s}" + "".join(f"{x:>11s}" for x in cells))

print("\ndone")
