"""S2 분봉 데이터 수직 관통 — 라이브 수용 검증 (ADR 0014).

보고된 정확한 경로(운영 조합 seam)에서 확인한다:
  KisDataSource.from_env → CachedDataSource → (CutoffDataSource)

검증 항목:
  1. 관심종목 3종목 × 최근 1개월 15분봉 수집 (실전 KIS, FHKST03010230)
  2. 재호출 = 캐시 히트 (KIS 콜 0)
  3. CutoffDataSource(cutoff_ts=장중 10:30) — 분봉 ts ≤ 10:30, 당일 일봉 비가시

실행: cd backend && uv run python scripts/verify_intraday_live.py
"""

from __future__ import annotations

import sys
import time as _time
from datetime import date, datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

_BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(_BACKEND / ".env")

from swing_trader.data_sources.cached import CachedDataSource  # noqa: E402
from swing_trader.data_sources.cutoff import CutoffDataSource  # noqa: E402
from swing_trader.data_sources.kis.source import KisDataSource  # noqa: E402
from swing_trader.data_sources.settle import last_settled_intraday_ts, now_kst  # noqa: E402

TICKERS = ["005930", "000660", "035420"]  # 삼성전자·SK하이닉스·NAVER


class _CountingClient:
    def __init__(self, inner):
        self._inner = inner
        self.calls = 0

    def get(self, *a, **k):
        self.calls += 1
        return self._inner.get(*a, **k)


def main() -> int:
    cache_dir = _BACKEND / ".cache"
    kis = KisDataSource.from_env(cache_dir)
    counting = _CountingClient(kis.client)
    kis._c = counting  # KIS 콜 계수 — 캐시 히트의 증거
    ds = CachedDataSource(kis, cache_dir)

    boundary = last_settled_intraday_ts(now_kst())
    end = boundary
    start = datetime.combine(boundary.date() - timedelta(days=30), datetime.min.time().replace(hour=9))
    print(f"[1] 15분봉 수집 — {TICKERS} / {start} ~ {end}")
    t0 = _time.monotonic()
    df = ds.get_intraday_ohlcv(TICKERS, start, end, timeframe="15m")
    calls_first = counting.calls
    print(f"    rows={len(df)} tickers={df['ticker'].nunique()} "
          f"KIS콜={calls_first} ({_time.monotonic() - t0:.1f}s)")
    per_day = df.assign(d=df["ts"].dt.date).groupby(["ticker", "d"]).size()
    print(f"    일별 15m 봉 수 분포: min={per_day.min()} max={per_day.max()} "
          f"(정규장 26 기대, 단축세션 예외)")
    ok_bars = per_day.max() <= 26
    last_ts = df["ts"].max()
    print(f"    마지막 ts={last_ts} (동시호가 15:30 병합 확인: "
          f"{last_ts.time().strftime('%H:%M')})")

    print("[2] 재호출 — 캐시 히트 확인")
    t0 = _time.monotonic()
    df2 = ds.get_intraday_ohlcv(TICKERS, start, end, timeframe="15m")
    calls_second = counting.calls - calls_first
    print(f"    rows={len(df2)} 추가 KIS콜={calls_second} "
          f"({_time.monotonic() - t0:.1f}s)")
    ok_cache = calls_second == 0 and len(df2) == len(df)

    print("[3] CutoffDataSource 2중 clip — 장중 10:30 시점")
    mid_day = sorted({d for d in df["ts"].dt.date})[len(set(df["ts"].dt.date)) // 2]
    cutoff_ts = datetime.combine(mid_day, datetime.min.time().replace(hour=10, minute=30))
    cut = CutoffDataSource(ds, cutoff_date=mid_day, cutoff_ts=cutoff_ts)
    intr = cut.get_intraday_ohlcv(TICKERS, start, end, timeframe="15m")
    daily = cut.get_ohlcv(TICKERS, start.date(), mid_day)
    max_intr = intr["ts"].max()
    max_daily = daily["date"].max()
    print(f"    cutoff_ts={cutoff_ts} → 분봉 max ts={max_intr} / "
          f"일봉 max date={max_daily}")
    ok_clip = max_intr <= cutoff_ts and max_daily.date() < mid_day

    verdict = ok_bars and ok_cache and ok_clip
    print(f"\n{'✅ PASS' if verdict else '❌ FAIL'} — "
          f"봉수:{ok_bars} 캐시:{ok_cache} clip:{ok_clip}")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())
