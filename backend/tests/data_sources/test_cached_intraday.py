"""분봉 디스크 캐시 (ADR 0014) — 1m 원본 월 파티션 + 확정 경계 + 리샘플 파생.

기존 cached.py(일봉)와 **별도 계층**인 이유: 일봉 캐시의 dedup 키가
(ticker, date)라 분봉을 넣으면 하루치가 한 행으로 뭉개진다. 스키마가 다르면
디렉토리가 다르다 — 캐시 무효화 교훈(ADR 0004)의 승계.

계약:
  1. 저장은 **1m 원본만** — 리샘플 파생(15m 등)은 읽기 때 계산. 리샘플 규칙
     오류가 원본을 오염시키지 못하고, 봉 단위 전환에 재fetch가 없다.
  2. 확정 경계 — ``last_settled_intraday_ts`` 이후 봉은 디스크에 굳히지 않는다.
  3. 확정 구간의 빈 창(휴장 등)도 커버리지로 기록 — 매번 재fetch하지 않는다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from swing_trader.data_sources.cached_intraday import CachedIntradayStore
from swing_trader.data_sources.intraday import INTRADAY_COLUMNS

KST = ZoneInfo("Asia/Seoul")


def _day_bars(day: str, ticker: str = "005930") -> pd.DataFrame:
    """0900~0902 3개 봉(ts 09:01~09:03) + 동시호가(15:30) — 미니 하루."""
    base = datetime.fromisoformat(day)
    rows = [
        {
            "ticker": ticker,
            "ts": base + timedelta(hours=9, minutes=m),
            "open": 100.0 + m, "high": 101.0 + m, "low": 99.0 + m,
            "close": 100.5 + m, "volume": 10,
        }
        for m in (1, 2, 3)
    ]
    rows.append(
        {
            "ticker": ticker,
            "ts": base + timedelta(hours=15, minutes=30),
            "open": 200.0, "high": 200.0, "low": 200.0, "close": 200.0,
            "volume": 999,
        }
    )
    return pd.DataFrame(rows, columns=INTRADAY_COLUMNS)


class _FakeBase:
    """get_intraday_ohlcv 호출을 세는 fake — 하루치 고정 봉 공급."""

    def __init__(self, frames: list[pd.DataFrame]):
        self._df = (
            pd.concat(frames, ignore_index=True)
            if frames
            else pd.DataFrame(columns=INTRADAY_COLUMNS)
        )
        self.calls: list[tuple] = []

    def get_intraday_ohlcv(self, tickers, start, end, timeframe="1m"):
        self.calls.append((tuple(tickers), start, end, timeframe))
        assert timeframe == "1m"  # 캐시는 1m 원본만 fetch한다
        df = self._df[self._df["ticker"].isin(tickers)]
        return df[(df["ts"] >= start) & (df["ts"] <= end)].reset_index(drop=True)


_AFTER_SETTLE = datetime(2026, 8, 22, 9, 0, tzinfo=KST)  # 8/21 분봉 확정 이후


def _store(tmp_path, base, now=_AFTER_SETTLE) -> CachedIntradayStore:
    return CachedIntradayStore(base, tmp_path, now_fn=lambda: now)


_START = datetime(2026, 8, 21, 9, 0)
_END = datetime(2026, 8, 21, 15, 30)


def test_settled_window_cached_second_call_no_base_call(tmp_path):
    base = _FakeBase([_day_bars("2026-08-21")])
    store = _store(tmp_path, base)
    first = store.get(["005930"], _START, _END, "1m")
    assert len(first) == 4
    n_calls = len(base.calls)
    second = store.get(["005930"], _START, _END, "1m")
    assert len(base.calls) == n_calls  # 캐시 히트 — base 무호출
    pd.testing.assert_frame_equal(first, second)


def test_month_partition_file_layout(tmp_path):
    base = _FakeBase([_day_bars("2026-08-21")])
    _store(tmp_path, base).get(["005930"], _START, _END, "1m")
    assert (tmp_path / "ohlcv_intraday_v1" / "005930" / "202608.parquet").exists()


def test_unsettled_bars_never_persisted(tmp_path):
    # 장중(8/21 10:00) — 확정 경계는 8/20 15:30. 오늘 봉은 캐시에 남으면 안 된다.
    base = _FakeBase([_day_bars("2026-08-21")])
    now = datetime(2026, 8, 21, 10, 0, tzinfo=KST)
    store = _store(tmp_path, base, now=now)
    out = store.get(["005930"], _START, datetime(2026, 8, 21, 10, 0), "1m")
    assert len(out) == 3  # 미확정 구간도 *반환*은 된다 (라이브 fetch)
    month = tmp_path / "ohlcv_intraday_v1" / "005930" / "202608.parquet"
    assert not month.exists()  # 하지만 디스크에는 굳히지 않는다
    # 같은 요청 반복 → 미확정 구간이라 매번 base 재호출
    n = len(base.calls)
    store.get(["005930"], _START, datetime(2026, 8, 21, 10, 0), "1m")
    assert len(base.calls) > n


def test_empty_settled_window_not_refetched(tmp_path):
    # 휴장일(봉 0개) 확정 창 — 커버리지가 기록돼 재호출하지 않는다.
    base = _FakeBase([])
    store = _store(tmp_path, base)
    sat = datetime(2026, 8, 22 - 7, 9, 0)  # 2026-08-15 (토, 봉 없음)
    sat_end = datetime(2026, 8, 15, 15, 30)
    assert len(store.get(["005930"], sat, sat_end, "1m")) == 0
    n = len(base.calls)
    assert len(store.get(["005930"], sat, sat_end, "1m")) == 0
    assert len(base.calls) == n


def test_resample_served_from_cached_1m(tmp_path):
    base = _FakeBase([_day_bars("2026-08-21")])
    store = _store(tmp_path, base)
    store.get(["005930"], _START, _END, "1m")
    n = len(base.calls)
    out15 = store.get(["005930"], _START, _END, "15m")
    assert len(base.calls) == n  # 리샘플은 캐시된 1m에서 파생 — 재fetch 없음
    assert list(out15["ts"]) == [
        datetime(2026, 8, 21, 9, 15),
        datetime(2026, 8, 21, 15, 30),
    ]


def test_partial_coverage_fetches_only_missing_gap(tmp_path):
    d1, d2 = _day_bars("2026-08-20"), _day_bars("2026-08-21")
    base = _FakeBase([d1, d2])
    store = _store(tmp_path, base)
    store.get(["005930"], datetime(2026, 8, 20, 9, 0),
              datetime(2026, 8, 20, 15, 30), "1m")
    base.calls.clear()
    out = store.get(["005930"], datetime(2026, 8, 20, 9, 0), _END, "1m")
    assert len(out) == 8
    # 이미 커버된 8/20 창은 다시 fetch하지 않는다 — 호출 구간이 8/20 마감 이후로 시작
    assert all(call[1] > datetime(2026, 8, 20, 15, 30) for call in base.calls)


def test_cached_datasource_delegates_intraday(tmp_path):
    """CachedDataSource가 분봉을 CachedIntradayStore로 위임 — 사용처는 한 진입점."""
    from swing_trader.data_sources.cached import CachedDataSource

    class _Base(_FakeBase):
        # CachedDataSource가 요구하는 DataSource 표면의 최소 구현은 불필요 —
        # 분봉 위임만 검증하므로 duck-type으로 충분하다.
        pass

    base = _Base([_day_bars("2026-08-21")])
    ds = CachedDataSource(base, tmp_path, now_fn=lambda: _AFTER_SETTLE)
    out = ds.get_intraday_ohlcv(["005930"], _START, _END, "1m")
    assert len(out) == 4
    n = len(base.calls)
    ds.get_intraday_ohlcv(["005930"], _START, _END, "1m")
    assert len(base.calls) == n  # 캐시 히트


def test_volume_guard_rejects_full_market_scale_request(tmp_path):
    """전시장 규모(수백 종목 × 수 주) 분봉 요청은 fetch 전에 명시 거부.

    스펙 검증(규칙 4)이 구조를 막지만, 데이터 계층도 자체 방어선을 가진다 —
    KIS 콜 예산을 조용히 태우는 대신 축소 안내가 담긴 에러로 멈춘다.
    """
    base = _FakeBase([])
    store = _store(tmp_path, base)
    tickers = [f"{i:06d}" for i in range(900)]
    with pytest.raises(Exception) as e:
        store.get(
            tickers,
            datetime(2026, 7, 20, 9, 0),
            datetime(2026, 8, 21, 15, 30),
            "15m",
        )
    assert "관심종목" in str(e.value)
    assert base.calls == []  # 예산을 태우기 전에 멈췄다


def test_volume_guard_allows_watchlist_scale(tmp_path):
    base = _FakeBase([_day_bars("2026-08-21")])
    store = _store(tmp_path, base)
    tickers = [f"{i:06d}" for i in range(30)] + ["005930"]
    out = store.get(tickers, _START, _END, "1m")
    assert len(out) == 4  # 관심종목 규모(31종목×1일)는 통과
