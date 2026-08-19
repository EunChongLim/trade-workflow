"""CachedDataSource — 디스크 캐시 데코레이터 테스트.

기본 정책: ticker별 누적 Parquet (OHLCV/investor) + SQLite 메타 캐시.
``reference_date=None``(최신)은 캐시 hit 안 함.
"""

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.data_sources.cached import CachedDataSource
from swing_trader.data_sources.settle import last_settled_date, settled_when_written


class _CountingDataSource(DataSource):
    """호출 카운트를 기록하는 fake base. 페이로드는 생성자에서 받아 그대로 응답."""

    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        investor: pd.DataFrame | None = None,
        listed_shares: dict[str, int] | None = None,
        ticker_names: pd.DataFrame | None = None,
        all_tickers: pd.DataFrame | None = None,
        business_days: list[date] | None = None,
        index_ohlcv: dict[str, pd.DataFrame] | None = None,
    ):
        self._ohlcv = ohlcv
        self._investor = investor
        self._listed_shares = listed_shares
        self._ticker_names = ticker_names
        self._all_tickers = all_tickers
        self._business_days = business_days
        self._index_ohlcv = index_ohlcv
        self.calls: list[tuple] = []

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self.calls.append(("get_ohlcv", tuple(tickers), start, end))
        if self._ohlcv is None:
            raise NotImplementedError
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask]

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        self.calls.append(("get_investor_net_buy", tuple(tickers), start, end))
        if self._investor is None:
            raise NotImplementedError
        df = self._investor[self._investor["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask]

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_listed_shares", tuple(tickers)))
        if self._listed_shares is None:
            raise NotImplementedError
        return pd.DataFrame(
            [
                {"ticker": t, "listed_shares": self._listed_shares[t]}
                for t in tickers
                if t in self._listed_shares
            ],
            columns=["ticker", "listed_shares"],
        )

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_ticker_names", tuple(tickers)))
        if self._ticker_names is None:
            raise NotImplementedError
        return self._ticker_names[self._ticker_names["ticker"].isin(tickers)].copy()

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        self.calls.append(("get_all_tickers", include_kosdaq, reference_date))
        if self._all_tickers is None:
            raise NotImplementedError
        return self._all_tickers.copy()

    def get_business_days(self, start: date, end: date) -> list[date]:
        self.calls.append(("get_business_days", start, end))
        if self._business_days is None:
            raise NotImplementedError
        return [d for d in self._business_days if start <= d <= end]

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        self.calls.append(("get_index_ohlcv", index_code, start, end))
        if self._index_ohlcv is None or index_code not in self._index_ohlcv:
            return pd.DataFrame(
                columns=["date", "open", "high", "low", "close", "volume"]
            )
        df = self._index_ohlcv[index_code].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()


def _make_ohlcv(ticker: str, dates: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 102.0,
                "volume": 1000,
            }
            for d in dates
        ]
    )


def test_ohlcv_caches_repeated_call_with_same_range(tmp_path: Path):
    ohlcv = _make_ohlcv("005930", ["2025-01-02", "2025-01-03", "2025-01-06"])
    base = _CountingDataSource(ohlcv=ohlcv)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    df1 = cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 10))
    df2 = cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 10))

    # 두 번째 호출은 캐시 hit → base 호출 횟수 1
    base_ohlcv_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_ohlcv_calls) == 1
    assert len(df1) == 3
    assert len(df2) == 3


def test_market_cap_reuses_cached_ohlcv(tmp_path: Path):
    # get_market_cap(베이스 Template Method)은 캐시된 get_ohlcv를 재활용한다 —
    # OHLCV를 미리 캐시하면 get_market_cap이 base.get_ohlcv를 다시 부르지 않는다.
    ohlcv = _make_ohlcv("005930", ["2022-06-02"])  # close=102.0
    base = _CountingDataSource(ohlcv=ohlcv, listed_shares={"005930": 1_000_000})
    cached = CachedDataSource(base, cache_dir=tmp_path)

    # get_market_cap의 OHLCV 윈도우 [기준일-14, 기준일]을 미리 캐시에 적재
    cached.get_ohlcv(["005930"], date(2022, 5, 19), date(2022, 6, 2))
    ohlcv_calls_before = sum(c[0] == "get_ohlcv" for c in base.calls)

    out = cached.get_market_cap(["005930"], date(2022, 6, 2))

    assert out.iloc[0]["market_cap"] == 102_000_000  # 102.0 × 1,000,000
    # 캐시 재활용 — base.get_ohlcv 추가 호출 없음
    assert sum(c[0] == "get_ohlcv" for c in base.calls) == ohlcv_calls_before


def test_ohlcv_hits_cache_for_narrower_range(tmp_path: Path):
    # 첫 호출: 2025-01-01 ~ 2025-01-10. 다음 호출: 2025-01-03 ~ 2025-01-06 (좁은 범위)
    # → 캐시가 fetched 범위 안이므로 hit
    ohlcv = _make_ohlcv("005930", ["2025-01-02", "2025-01-03", "2025-01-06"])
    base = _CountingDataSource(ohlcv=ohlcv)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 10))
    df2 = cached.get_ohlcv(["005930"], date(2025, 1, 3), date(2025, 1, 6))

    base_ohlcv_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_ohlcv_calls) == 1
    # 좁은 범위 데이터 슬라이스 (2025-01-03, 2025-01-06)
    assert len(df2) == 2


def test_ohlcv_misses_cache_for_wider_range(tmp_path: Path):
    # 첫 호출 후 더 넓은 범위 요청 → 새로 base 호출
    ohlcv = _make_ohlcv("005930", ["2025-01-02", "2025-01-08", "2025-01-15"])
    base = _CountingDataSource(ohlcv=ohlcv)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 10))
    cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 20))

    base_ohlcv_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_ohlcv_calls) == 2


def test_ohlcv_caches_per_ticker_independently(tmp_path: Path):
    # 005930만 캐시된 상태에서 005930 + 000660 요청 → 000660만 base 호출
    ohlcv = pd.concat(
        [
            _make_ohlcv("005930", ["2025-01-02"]),
            _make_ohlcv("000660", ["2025-01-02"]),
        ],
        ignore_index=True,
    )
    base = _CountingDataSource(ohlcv=ohlcv)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 5))
    base.calls.clear()

    df = cached.get_ohlcv(["005930", "000660"], date(2025, 1, 1), date(2025, 1, 5))

    base_ohlcv_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    # 000660만 base 호출
    assert len(base_ohlcv_calls) == 1
    assert base_ohlcv_calls[0][1] == ("000660",)
    assert set(df["ticker"]) == {"005930", "000660"}


def test_investor_caches_repeated_call(tmp_path: Path):
    investor = pd.DataFrame(
        [
            {
                "ticker": "005930",
                "date": pd.Timestamp("2025-01-02"),
                "foreign_net_buy": 100,
                "institution_net_buy": 50,
            },
            {
                "ticker": "005930",
                "date": pd.Timestamp("2025-01-03"),
                "foreign_net_buy": 200,
                "institution_net_buy": 80,
            },
        ]
    )
    base = _CountingDataSource(investor=investor)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_investor_net_buy(["005930"], date(2025, 1, 1), date(2025, 1, 10))
    cached.get_investor_net_buy(["005930"], date(2025, 1, 1), date(2025, 1, 10))

    inv_calls = [c for c in base.calls if c[0] == "get_investor_net_buy"]
    assert len(inv_calls) == 1


def test_empty_response_is_still_cached(tmp_path: Path):
    # base가 빈 결과를 줘도 fetched 범위는 기록 — 재호출 방지
    base = _CountingDataSource(ohlcv=pd.DataFrame(columns=["ticker", "date"]))
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["UNKNOWN"], date(2025, 1, 1), date(2025, 1, 5))
    cached.get_ohlcv(["UNKNOWN"], date(2025, 1, 1), date(2025, 1, 5))

    base_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_calls) == 1


# ─────────────────────────────────────────────────────────────────────
# fetched_intervals — 호출 단위 분리 보존 (ADR 0004 2026-05-25 OHLCV fetch fix)
# 호출들의 fetched range를 *합집합 [min, max]*으로 박는 옛 정책은 호출
# 사이의 *물리적 gap*을 cache hit 빈 슬라이스로 변질시켰다 (가설 7·8b OOS
# 거래 0건 root cause). 새 정책은 호출 단위 interval list로 분리 보존.
# ─────────────────────────────────────────────────────────────────────


def test_ohlcv_gap_slice_misses_cache_with_disjoint_calls(tmp_path: Path):
    """분리된 두 호출 사이의 gap 슬라이스는 cache hit 빈 결과가 아니라 miss.

    옛 합집합 정책 메타는 [min, max]로 박혀 gap 요청을 hit으로 빈 슬라이스
    반환 → 본 회귀의 root cause. interval list는 호출 단위 분리 보존.
    """
    # 호출 A 범위([2017-08-21, 2018-01-02]) + 호출 B 범위([2024-08-01, 2026-05-22])
    # base는 gap 시점에도 실데이터 보유 — cache miss로 위임되어야 반환됨
    all_data = pd.concat(
        [
            _make_ohlcv("005930", ["2017-08-21", "2018-01-02"]),
            _make_ohlcv("005930", ["2024-08-01", "2025-12-31", "2026-05-22"]),
            _make_ohlcv("005930", ["2020-06-01", "2020-06-10"]),  # gap 시점
        ],
        ignore_index=True,
    )
    base = _CountingDataSource(ohlcv=all_data)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    # 호출 A: 과거 short range
    cached.get_ohlcv(["005930"], date(2017, 8, 21), date(2018, 1, 2))
    # 호출 B: 최근 long range
    cached.get_ohlcv(["005930"], date(2024, 8, 1), date(2026, 5, 23))
    base.calls.clear()

    # 호출 C: 호출 A·B 사이 gap → cache miss, base 위임
    df_c = cached.get_ohlcv(["005930"], date(2020, 4, 30), date(2020, 6, 15))

    base_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_calls) == 1, (
        "gap 시점은 cache miss여야 정상 (옛 합집합 정책이면 hit으로 0건)"
    )
    assert len(df_c) == 2  # base 데이터 2020-06-01, 2020-06-10


def test_ohlcv_touching_intervals_merge_into_single(tmp_path: Path):
    """calendar 1day로 닿는 interval은 단일로 병합되어 span 요청도 hit.

    backward 페이지네이션은 `cur_end = earliest - 1day`로 *항상 1day 인접*
    호출을 만들므로, 인접 병합 정책은 정상 페이지네이션 결과가 단일
    interval로 자연 수렴함을 보장한다.
    """
    all_data = _make_ohlcv("005930", ["2025-01-02", "2025-01-03", "2025-01-04"])
    base = _CountingDataSource(ohlcv=all_data)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 2), date(2025, 1, 3))  # interval A
    # A.end + 1day == B.start → 인접
    cached.get_ohlcv(["005930"], date(2025, 1, 4), date(2025, 1, 4))
    base.calls.clear()

    # span 요청: 인접 병합 시 단일 interval [2025-01-02, 2025-01-04] hit
    df = cached.get_ohlcv(["005930"], date(2025, 1, 2), date(2025, 1, 4))

    base_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_calls) == 0, "인접 interval 자동 병합 → span 요청도 hit"
    assert len(df) == 3


def test_ohlcv_overlapping_intervals_merge_into_single(tmp_path: Path):
    """겹치는 interval은 단일로 병합 (기존 wider-range 케이스의 자연 동작)."""
    all_data = _make_ohlcv(
        "005930", ["2025-01-02", "2025-01-05", "2025-01-08", "2025-01-12"]
    )
    base = _CountingDataSource(ohlcv=all_data)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 10))  # interval A
    cached.get_ohlcv(["005930"], date(2025, 1, 5), date(2025, 1, 15))  # 겹침
    base.calls.clear()

    # 병합된 단일 interval [2025-01-01, 2025-01-15] hit
    df = cached.get_ohlcv(["005930"], date(2025, 1, 2), date(2025, 1, 12))

    base_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_calls) == 0
    assert len(df) == 4


def test_ohlcv_request_spanning_two_disjoint_intervals_misses(tmp_path: Path):
    """두 분리 interval에 걸치는 요청은 단일 interval 풀 커버 안 되어 miss."""
    all_data = _make_ohlcv("005930", ["2025-01-02", "2025-01-20"])
    base = _CountingDataSource(ohlcv=all_data)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 2), date(2025, 1, 2))
    cached.get_ohlcv(["005930"], date(2025, 1, 20), date(2025, 1, 20))
    base.calls.clear()

    # 두 분리 interval 걸침 → 단일 interval 풀 커버 못함 → miss
    cached.get_ohlcv(["005930"], date(2025, 1, 2), date(2025, 1, 20))

    base_calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(base_calls) == 1, (
        "두 분리 interval에 걸치는 요청은 cache miss (단일 interval 풀 커버 검사)"
    )


def test_ohlcv_meta_persists_fetched_intervals_schema(tmp_path: Path):
    """메타 JSON은 `fetched_intervals` 배열 스키마로 영속 (옛 단일 스키마 폐기)."""
    import json

    all_data = _make_ohlcv("005930", ["2025-01-02"])
    base = _CountingDataSource(ohlcv=all_data)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_ohlcv(["005930"], date(2025, 1, 1), date(2025, 1, 5))
    cached.get_ohlcv(["005930"], date(2025, 2, 1), date(2025, 2, 5))  # 분리 호출

    # 디렉토리는 ohlcv_v2 (bump). 메타 파일 위치 확인.
    meta_path = tmp_path / "ohlcv_v2" / "005930.meta.json"
    assert meta_path.exists(), f"메타 파일 위치: {meta_path}"
    meta = json.loads(meta_path.read_text())
    assert "fetched_intervals" in meta, f"새 스키마 키 누락: {meta}"
    intervals = meta["fetched_intervals"]
    # 두 분리 호출 → interval 2개 (정상 정렬, 분리 보존)
    assert len(intervals) == 2
    assert intervals[0] == {"start": "2025-01-01", "end": "2025-01-05"}
    assert intervals[1] == {"start": "2025-02-01", "end": "2025-02-05"}


def test_index_ohlcv_gap_slice_misses_cache_with_disjoint_calls(tmp_path: Path):
    """지수 OHLCV도 동일 정책 — 분리 호출 사이 gap은 cache miss."""
    all_data = pd.concat(
        [
            _make_index_ohlcv(["2017-08-21", "2018-01-02"]),
            _make_index_ohlcv(["2024-08-01", "2026-05-22"]),
            _make_index_ohlcv(["2020-06-01"]),  # gap 시점
        ],
        ignore_index=True,
    )
    base = _CountingDataSource(index_ohlcv={"0001": all_data})
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_index_ohlcv("0001", date(2017, 8, 21), date(2018, 1, 2))
    cached.get_index_ohlcv("0001", date(2024, 8, 1), date(2026, 5, 23))
    base.calls.clear()

    df_c = cached.get_index_ohlcv("0001", date(2020, 4, 30), date(2020, 6, 15))

    base_calls = [c for c in base.calls if c[0] == "get_index_ohlcv"]
    assert len(base_calls) == 1, "지수 OHLCV gap도 cache miss"
    assert len(df_c) == 1


def _make_index_ohlcv(dates: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp(d),
                "open": 2500.0,
                "high": 2520.0,
                "low": 2480.0,
                "close": 2510.0,
                "volume": 100000,
            }
            for d in dates
        ]
    )


def test_index_ohlcv_caches_repeated_call_with_same_range(tmp_path: Path):
    base = _CountingDataSource(
        index_ohlcv={"0001": _make_index_ohlcv(["2025-01-02", "2025-01-03"])}
    )
    cached = CachedDataSource(base, cache_dir=tmp_path)

    df1 = cached.get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 1, 10))
    df2 = cached.get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 1, 10))

    base_calls = [c for c in base.calls if c[0] == "get_index_ohlcv"]
    assert len(base_calls) == 1
    assert len(df1) == 2
    assert len(df2) == 2
    assert list(df1.columns) == ["date", "open", "high", "low", "close", "volume"]


def test_index_ohlcv_hits_cache_for_narrower_range(tmp_path: Path):
    base = _CountingDataSource(
        index_ohlcv={
            "0001": _make_index_ohlcv(["2025-01-02", "2025-01-03", "2025-01-06"])
        }
    )
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 1, 10))
    df2 = cached.get_index_ohlcv("0001", date(2025, 1, 3), date(2025, 1, 6))

    base_calls = [c for c in base.calls if c[0] == "get_index_ohlcv"]
    assert len(base_calls) == 1
    assert len(df2) == 2  # 2025-01-03, 2025-01-06만 슬라이스


def test_index_ohlcv_misses_cache_for_wider_range(tmp_path: Path):
    base = _CountingDataSource(
        index_ohlcv={
            "0001": _make_index_ohlcv(["2025-01-02", "2025-01-15"])
        }
    )
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 1, 10))
    cached.get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 1, 20))

    base_calls = [c for c in base.calls if c[0] == "get_index_ohlcv"]
    assert len(base_calls) == 2


def test_index_ohlcv_caches_per_index_code_independently(tmp_path: Path):
    # KOSPI 캐시 후 KOSDAQ 요청 → KOSDAQ만 base 호출
    base = _CountingDataSource(
        index_ohlcv={
            "0001": _make_index_ohlcv(["2025-01-02"]),
            "1001": _make_index_ohlcv(["2025-01-02"]),
        }
    )
    cached = CachedDataSource(base, cache_dir=tmp_path)

    cached.get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 1, 5))
    base.calls.clear()

    cached.get_index_ohlcv("1001", date(2025, 1, 1), date(2025, 1, 5))

    base_calls = [c for c in base.calls if c[0] == "get_index_ohlcv"]
    assert len(base_calls) == 1
    assert base_calls[0][1] == "1001"


def test_get_business_days_passthrough(tmp_path: Path):
    # 영업일 캘린더는 base에 위임 (base의 메모리 캐시가 hit/miss 처리)
    days = [date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6)]
    base = _CountingDataSource(business_days=days)
    cached = CachedDataSource(base, cache_dir=tmp_path)

    out = cached.get_business_days(date(2025, 1, 1), date(2025, 1, 10))
    assert out == days
    assert ("get_business_days", date(2025, 1, 1), date(2025, 1, 10)) in base.calls


def test_concurrent_same_ticker_fetch_is_thread_safe(tmp_path: Path):
    """동시 동일 ticker get_ohlcv — parquet read-merge-write 경합으로 손상/예외
    없이 모든 호출이 올바른 결과를 받아야 한다 (캐시 계층 잠금)."""
    import threading

    base_ohlcv = pd.DataFrame(
        [
            {
                "ticker": "005930",
                "date": pd.Timestamp(d),
                "open": 100.0 + i,
                "high": 101.0 + i,
                "low": 99.0 + i,
                "close": 100.0 + i,
                "volume": 1000 + i,
            }
            for i, d in enumerate(["2025-01-02", "2025-01-03", "2025-01-06"])
        ]
    )

    class _SlowBase(_CountingDataSource):
        def get_ohlcv(self, tickers, start, end):
            import time

            time.sleep(0.02)  # merge 경합 창 확대
            return super().get_ohlcv(tickers, start, end)

    base = _SlowBase(ohlcv=base_ohlcv)
    cached = CachedDataSource(base, cache_dir=tmp_path)
    start, end = date(2025, 1, 2), date(2025, 1, 6)

    results: list[pd.DataFrame] = []
    errors: list[Exception] = []

    def worker():
        try:
            results.append(cached.get_ohlcv(["005930"], start, end))
        except Exception as e:  # noqa: BLE001 — 경합 손상 포착
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"동시 접근 중 예외(parquet 손상): {errors[:3]}"
    assert len(results) == 16
    for df in results:
        assert sorted(df["ticker"].unique()) == ["005930"]
        assert len(df) == 3  # 손상 시 행 누락/중복
    # 캐시 파일 자체도 유효 (재구성 가능)
    again = cached.get_ohlcv(["005930"], start, end)
    assert len(again) == 3


# ─────────────────────────────────────────────────────────────────────
# 협력적 취소 — 실제 운영 래퍼 CachedDataSource(KisDataSource()) (ADR 0004)
# (보고된 버그: 전체→거래량급증 OHLCV …에서 멈춤 + 중지 무반응)
# ─────────────────────────────────────────────────────────────────────


def _kis_ohlcv_body():
    return {
        "rt_cd": "0",
        "output1": {},
        "output2": [
            {
                "stck_bsop_date": "20260501",
                "stck_oprc": "1", "stck_hgpr": "1",
                "stck_lwpr": "1", "stck_clpr": "1", "acml_vol": "1",
            }
        ],
    }


class _FakeKisClient:
    """KIS REST .get를 흉내. ticker별 호출 기록 + 훅(중지/에러 주입)."""

    def __init__(self):
        self.calls: list[str] = []
        self.hook = None

    def get(self, path, tr_id, params):
        tk = params["FID_INPUT_ISCD"]
        self.calls.append(tk)
        if self.hook is not None:
            self.hook(tk, len(self.calls))
        return _kis_ohlcv_body()


def _kis(client, cache_dir):
    from swing_trader.data_sources.kis.source import KisDataSource

    return CachedDataSource(KisDataSource(client, cache_dir=None), cache_dir)


def test_cancel_propagates_through_cached_kis_mid_loop(tmp_path):
    """운영 경로(CachedDataSource→KisDataSource) 종목 루프 도중 cancel →
    즉시 PipelineCancelledError, 부분 fetch."""
    import threading

    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    cancel = threading.Event()
    cl = _FakeKisClient()

    def hook(tk, n):
        if n == 5:
            cancel.set()

    cl.hook = hook
    ds = _kis(cl, tmp_path)
    tickers = [f"{i:06d}" for i in range(50)]

    prev = set_sink("vs", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError):
            ds.get_ohlcv(tickers, date(2026, 5, 1), date(2026, 5, 1))
    finally:
        restore_sink(prev)
    assert len(cl.calls) < 50  # 전체 다 돌기 전 중단


def test_fetch_error_during_active_cancel_is_cancelled_not_error(tmp_path):
    """중지 누른 상태에서 종목 fetch가 (타임아웃 등으로) 에러나면 fatal
    DataSourceError가 아니라 PipelineCancelledError로 — 사용자 의도(중지)
    가 우선. 보고된 '느린/행 fetch 중 중지' 시나리오의 핵심."""
    import threading

    from swing_trader.data_sources.errors import DataSourceError
    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    cancel = threading.Event()
    cl = _FakeKisClient()

    def hook(tk, n):
        if tk == "000003":
            cancel.set()  # 사용자가 이 시점에 중지 누름
            raise RuntimeError("KIS read timeout")  # 10s 타임아웃 모사

    cl.hook = hook
    ds = _kis(cl, tmp_path)
    tickers = [f"{i:06d}" for i in range(10)]

    prev = set_sink("vs", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError):
            ds.get_ohlcv(tickers, date(2026, 5, 1), date(2026, 5, 1))
        # cancel 미설정 상태의 일반 fetch 에러는 여전히 DataSourceError
        cancel.clear()
        cl2 = _FakeKisClient()

        def boom(tk, n):
            raise RuntimeError("KIS down")

        cl2.hook = boom
        with pytest.raises(DataSourceError):
            _kis(cl2, tmp_path / "b").get_ohlcv(
                ["000099"], date(2026, 5, 1), date(2026, 5, 1)
            )
    finally:
        restore_sink(prev)


def test_cached_io_lock_loops_honor_cancel(tmp_path):
    """CachedDataSource의 _io_lock 캐시-read 루프도 취소를 존중 — 캐시가
    웜이라 base fetch가 없어도 중지가 먹어야 한다."""
    import threading

    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    cl = _FakeKisClient()
    ds = _kis(cl, tmp_path)
    tickers = [f"{i:06d}" for i in range(40)]
    start = end = date(2026, 5, 1)
    ds.get_ohlcv(tickers, start, end)  # 캐시 워밍 (parquet 기록)

    cancel = threading.Event()
    cancel.set()  # 재호출 전 이미 중지 상태
    prev = set_sink("vs", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError):
            ds.get_ohlcv(tickers, start, end)  # 전부 캐시 hit → read 루프만
    finally:
        restore_sink(prev)


# ─────────────────────────────────────────────────────────────────────
# ohlcv_coverage — 실행 전 캐시 커버리지 사전 점검 (이슈 02, 스펙 2026-06-12 §5)
# 로컬 메타 JSON 검사만 — base(KIS) 호출 0.
# ─────────────────────────────────────────────────────────────────────


def test_ohlcv_coverage_counts_missing(tmp_path: Path):
    class _NoCallBase:  # coverage는 base 호출 0이어야 한다
        def __getattr__(self, name):
            raise AssertionError(f"base.{name} 호출되면 안 됨")

    src = CachedDataSource(base=_NoCallBase(), cache_dir=tmp_path)
    # ticker A만 메타 작성 (2024-01-01~2024-12-31 풀커버)
    src._write_meta(
        src._ohlcv_dir / "A.parquet",
        date(2024, 1, 1),
        date(2024, 12, 31),
        settled_through=date(2024, 12, 31),
    )

    cov = src.ohlcv_coverage(["A", "B"], date(2024, 3, 1), date(2024, 3, 31))

    assert cov == {"total": 2, "missing": 1}
    # 부분 커버는 miss (_read_cache_slice의 단일 interval 풀커버 규칙 동일)
    cov2 = src.ohlcv_coverage(["A"], date(2023, 12, 1), date(2024, 3, 31))
    assert cov2 == {"total": 1, "missing": 1}


# ─────────────────────────────────────────────────────────────────────
# 확정 경계 — 미확정(오늘) 봉은 디스크에 쓰지 않는다
# 감사 `.scratch/feature-audit/autotrade-fitness.md` §4-4 / P0 #4
# ─────────────────────────────────────────────────────────────────────

_TODAY = date(2026, 6, 10)  # 수요일


def _at(hhmm: str, d: date = _TODAY) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(d.year, d.month, d.day, h, m, tzinfo=ZoneInfo("Asia/Seoul"))


def _intraday_source(base, tmp_path: Path, when: str = "11:00") -> CachedDataSource:
    return CachedDataSource(base, cache_dir=tmp_path, now_fn=lambda: _at(when))


def test_last_settled_date_boundary_is_18h_kst():
    assert last_settled_date(_at("15:39")) == date(2026, 6, 9)
    assert last_settled_date(_at("17:59")) == date(2026, 6, 9)
    assert last_settled_date(_at("18:00")) == _TODAY
    # KST 아닌 tz로 들어와도 KST 기준으로 판정
    assert last_settled_date(
        datetime(2026, 6, 10, 3, 0, tzinfo=ZoneInfo("UTC"))  # = KST 12:00
    ) == date(2026, 6, 9)


def test_today_bar_is_returned_but_not_persisted(tmp_path: Path):
    """장중 호출: 오늘 봉은 반환하되 parquet·메타에는 남기지 않는다."""
    ohlcv = _make_ohlcv("005930", ["2026-06-08", "2026-06-09", "2026-06-10"])
    base = _CountingDataSource(ohlcv=ohlcv)
    src = _intraday_source(base, tmp_path)

    out = src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)

    assert len(out) == 3  # 메모리 반환은 오늘 봉 포함
    disk = pd.read_parquet(tmp_path / "ohlcv_v2" / "005930.parquet")
    assert pd.Timestamp(_TODAY) not in set(pd.to_datetime(disk["date"]))
    ivs = CachedDataSource._read_meta(
        tmp_path / "ohlcv_v2" / "005930.parquet",
        settled_through=date(2026, 6, 9),
    )
    assert ivs == [(date(2026, 6, 1), date(2026, 6, 9))]  # end가 확정 경계로 잘림


def test_intraday_bar_is_never_served_from_cache(tmp_path: Path):
    """같은 요청을 다시 해도 오늘 봉은 캐시가 아니라 base에서 새로 온다."""
    base = _CountingDataSource(
        ohlcv=_make_ohlcv("005930", ["2026-06-09", "2026-06-10"])
    )
    src = _intraday_source(base, tmp_path)
    src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)

    # 오늘 봉이 장중에 변했다 — 종가 102 → 150
    moved = _make_ohlcv("005930", ["2026-06-09", "2026-06-10"])
    moved.loc[moved["date"] == pd.Timestamp(_TODAY), "close"] = 150.0
    base._ohlcv = moved

    out = src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)

    today_row = out[pd.to_datetime(out["date"]) == pd.Timestamp(_TODAY)]
    assert list(today_row["close"]) == [150.0], "캐시된 옛 스냅샷이 나오면 안 됨"


def test_only_unsettled_tail_is_refetched_when_head_is_cached(tmp_path: Path):
    """확정 구간은 캐시에서, 미확정 꼬리만 base — 전 구간 재fetch 퇴행 방지."""
    base = _CountingDataSource(
        ohlcv=_make_ohlcv("005930", ["2026-06-08", "2026-06-09", "2026-06-10"])
    )
    src = _intraday_source(base, tmp_path)
    src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)
    base.calls.clear()

    out = src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)

    calls = [c for c in base.calls if c[0] == "get_ohlcv"]
    assert len(calls) == 1
    assert (calls[0][2], calls[0][3]) == (_TODAY, _TODAY), "꼬리 구간만 재호출"
    assert len(out) == 3  # 캐시 head + 실시간 tail


def test_fully_unsettled_request_touches_no_disk(tmp_path: Path):
    """[오늘, 오늘] 요청은 parquet도 메타도 만들지 않는다."""
    base = _CountingDataSource(ohlcv=_make_ohlcv("005930", ["2026-06-10"]))
    src = _intraday_source(base, tmp_path)

    out = src.get_ohlcv(["005930"], _TODAY, _TODAY)

    assert len(out) == 1
    assert list((tmp_path / "ohlcv_v2").iterdir()) == []


def test_after_settle_hour_today_bar_is_cached(tmp_path: Path):
    """18:00 이후에는 오늘 봉도 확정 — 정상 캐시(재호출 0)."""
    base = _CountingDataSource(
        ohlcv=_make_ohlcv("005930", ["2026-06-09", "2026-06-10"])
    )
    src = CachedDataSource(base, cache_dir=tmp_path, now_fn=lambda: _at("18:30"))

    src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)
    base.calls.clear()
    out = src.get_ohlcv(["005930"], date(2026, 6, 1), _TODAY)

    assert [c for c in base.calls if c[0] == "get_ohlcv"] == []
    assert len(out) == 2
    disk = pd.read_parquet(tmp_path / "ohlcv_v2" / "005930.parquet")
    assert pd.Timestamp(_TODAY) in set(pd.to_datetime(disk["date"]))


def test_investor_today_row_is_not_persisted(tmp_path: Path):
    investor = pd.DataFrame(
        [
            {
                "ticker": "005930",
                "date": pd.Timestamp(d),
                "foreign_net_buy": 1.0,
                "institution_net_buy": 2.0,
            }
            for d in ["2026-06-09", "2026-06-10"]
        ]
    )
    base = _CountingDataSource(investor=investor)
    src = _intraday_source(base, tmp_path)

    out = src.get_investor_net_buy(["005930"], date(2026, 6, 1), _TODAY)

    assert len(out) == 2
    disk = pd.read_parquet(tmp_path / "investor_v3" / "005930.parquet")
    assert pd.Timestamp(_TODAY) not in set(pd.to_datetime(disk["date"]))


def test_index_today_bar_is_not_persisted(tmp_path: Path):
    base = _CountingDataSource(
        index_ohlcv={"0001": _make_index_ohlcv(["2026-06-09", "2026-06-10"])}
    )
    src = _intraday_source(base, tmp_path)

    out = src.get_index_ohlcv("0001", date(2026, 6, 1), _TODAY)

    assert len(out) == 2  # 반환은 오늘 지수 포함
    disk = pd.read_parquet(tmp_path / "index_ohlcv_v2" / "0001.parquet")
    assert pd.Timestamp(_TODAY) not in set(pd.to_datetime(disk["date"]))
    # 다음 호출도 캐시 hit이 아니라 base 재호출
    base.calls.clear()
    src.get_index_ohlcv("0001", date(2026, 6, 1), _TODAY)
    assert [c for c in base.calls if c[0] == "get_index_ohlcv"]


# ─────────────────────────────────────────────────────────────────────
# 이미 오염된 캐시의 자가치유 — 쓰기 경계(P0 #4)만으로는 못 고치는 잔존 오염
# 리뷰 루프 3 차단 이슈 B. 장중에 굳은 옛 parquet+메타는 그날이 *확정된 뒤에도*
# 서빙되면 안 된다 (그 시점엔 "지금 기준 확정 경계"로는 걸러지지 않는다).
# ─────────────────────────────────────────────────────────────────────


def _set_mtime(path: Path, when: datetime) -> None:
    ts = when.timestamp()
    os.utime(path, (ts, ts))


def _seed_meta(path: Path, start: str, end: str, *, written_at: datetime) -> None:
    """``path`` 옆에 fetched_intervals 메타를 직접 심고 mtime을 고정."""
    mp = path.with_suffix(".meta.json")
    mp.write_text(
        json.dumps({"fetched_intervals": [{"start": start, "end": end}]})
    )
    _set_mtime(mp, written_at)


_POISON_DAY = date(2026, 6, 9)  # _TODAY 전날 — "지금" 기준으로는 이미 확정된 날


def test_meta_written_intraday_is_distrusted_after_that_day_settles(tmp_path: Path):
    """13시 스냅샷이 굳은 캐시는 다음 날에도 종가로 서빙되면 안 된다."""
    d = tmp_path / "ohlcv_v2"
    d.mkdir(parents=True)
    path = d / "005930.parquet"
    poisoned = _make_ohlcv("005930", ["2026-06-08", "2026-06-09"])
    poisoned.loc[
        poisoned["date"] == pd.Timestamp(_POISON_DAY), "close"
    ] = 999.0  # 장중 스냅샷
    poisoned.to_parquet(path, index=False)
    # 메타는 06-09까지 커버한다고 주장하지만 06-09 13:00(미확정)에 쓰였다
    _seed_meta(path, "2026-06-01", "2026-06-09", written_at=_at("13:00", _POISON_DAY))

    base = _CountingDataSource(
        ohlcv=_make_ohlcv("005930", ["2026-06-08", "2026-06-09"])  # 확정 종가 102.0
    )
    src = _intraday_source(base, tmp_path)  # 06-10 11:00 → 확정 경계는 06-09

    out = src.get_ohlcv(["005930"], date(2026, 6, 1), _POISON_DAY)

    row = out[pd.to_datetime(out["date"]) == pd.Timestamp(_POISON_DAY)]
    assert list(row["close"]) == [102.0], "장중 스냅샷(999.0)이 서빙되면 안 됨"


def test_poisoned_cache_heals_permanently_after_one_refetch(tmp_path: Path):
    """자가치유는 1회 재조회로 끝나야 한다 — 이후엔 캐시 hit, 디스크도 정정."""
    d = tmp_path / "ohlcv_v2"
    d.mkdir(parents=True)
    path = d / "005930.parquet"
    poisoned = _make_ohlcv("005930", ["2026-06-08", "2026-06-09"])
    poisoned.loc[poisoned["date"] == pd.Timestamp(_POISON_DAY), "close"] = 999.0
    poisoned.to_parquet(path, index=False)
    _seed_meta(path, "2026-06-01", "2026-06-09", written_at=_at("13:00", _POISON_DAY))

    base = _CountingDataSource(
        ohlcv=_make_ohlcv("005930", ["2026-06-08", "2026-06-09"])
    )
    src = _intraday_source(base, tmp_path)

    src.get_ohlcv(["005930"], date(2026, 6, 1), _POISON_DAY)  # 치유 재조회
    base.calls.clear()
    out2 = src.get_ohlcv(["005930"], date(2026, 6, 1), _POISON_DAY)

    assert [c for c in base.calls if c[0] == "get_ohlcv"] == [], "치유 후엔 캐시 hit"
    row = out2[pd.to_datetime(out2["date"]) == pd.Timestamp(_POISON_DAY)]
    assert list(row["close"]) == [102.0]
    disk = pd.read_parquet(path)
    disk_row = disk[pd.to_datetime(disk["date"]) == pd.Timestamp(_POISON_DAY)]
    assert list(disk_row["close"]) == [102.0], "parquet의 오염 행도 정정돼야"


def test_index_cache_written_intraday_is_distrusted(tmp_path: Path):
    """코스피 지수(시황 게이트 입력)도 같은 규칙."""
    d = tmp_path / "index_ohlcv_v2"
    d.mkdir(parents=True)
    path = d / "0001.parquet"
    poisoned = _make_index_ohlcv(["2026-06-08", "2026-06-09"])
    poisoned.loc[poisoned["date"] == pd.Timestamp(_POISON_DAY), "close"] = 999.0
    poisoned.to_parquet(path, index=False)
    _seed_meta(path, "2026-06-01", "2026-06-09", written_at=_at("13:00", _POISON_DAY))

    base = _CountingDataSource(
        index_ohlcv={"0001": _make_index_ohlcv(["2026-06-08", "2026-06-09"])}
    )
    src = _intraday_source(base, tmp_path)

    out = src.get_index_ohlcv("0001", date(2026, 6, 1), _POISON_DAY)

    row = out[pd.to_datetime(out["date"]) == pd.Timestamp(_POISON_DAY)]
    assert list(row["close"]) == [2510.0], "장중 지수 스냅샷이 서빙되면 안 됨"


def test_settled_meta_still_hits_no_extra_refetch(tmp_path: Path):
    """18:00 이후에 쓰인 메타는 그대로 신뢰 — 읽기 경계가 hit을 깨면 안 된다."""
    d = tmp_path / "ohlcv_v2"
    d.mkdir(parents=True)
    path = d / "005930.parquet"
    _make_ohlcv("005930", ["2026-06-08", "2026-06-09"]).to_parquet(path, index=False)
    # 06-09 18:30 — 그 시점 확정 경계가 이미 06-09였다
    _seed_meta(path, "2026-06-01", "2026-06-09", written_at=_at("18:30", _POISON_DAY))

    base = _CountingDataSource(ohlcv=_make_ohlcv("005930", ["2026-06-09"]))
    src = _intraday_source(base, tmp_path)

    out = src.get_ohlcv(["005930"], date(2026, 6, 1), _POISON_DAY)

    assert [c for c in base.calls if c[0] == "get_ohlcv"] == [], "재조회 0"
    assert len(out) == 2


def test_ohlcv_coverage_reports_intraday_written_meta_as_missing(tmp_path: Path):
    """사전 커버리지 점검도 같은 규칙 — 오염 메타를 '있다'고 보고하면 안 된다."""
    d = tmp_path / "ohlcv_v2"
    d.mkdir(parents=True)
    path = d / "005930.parquet"
    _seed_meta(path, "2026-06-01", "2026-06-09", written_at=_at("13:00", _POISON_DAY))

    class _NoCallBase:
        def __getattr__(self, name):
            raise AssertionError(f"base.{name} 호출되면 안 됨")

    src = _intraday_source(_NoCallBase(), tmp_path)

    assert src.ohlcv_coverage(["005930"], date(2026, 6, 1), _POISON_DAY) == {
        "total": 1,
        "missing": 1,
    }


def test_settled_when_written_reconstructs_the_boundary_at_write_time():
    """mtime 되짚기 — 장중에 쓰인 파일은 그 전날까지만 신뢰."""
    assert settled_when_written(_at("13:00", _POISON_DAY).timestamp()) == date(
        2026, 6, 8
    )
    assert settled_when_written(_at("18:30", _POISON_DAY).timestamp()) == _POISON_DAY


# ─────────────────────────────────────────────────────────────────────
# 빈 cache hit의 컬럼 계약 (F-1, `.scratch/feature-audit/backend-test.md`)
#
# meta만 있고 parquet이 없는 상태는 **실 캐시에 정상적으로 존재한다** — KIS가
# 빈 결과를 준 종목(상장 직후·거래정지·폐지)에 `_merge_into_cache`가 "재호출
# 방지"로 메타만 쓰기 때문. 그때 컬럼 없는 프레임을 흘리면 `df["ticker"]`를
# 읽는 노드 22개가 KeyError로 죽는다.
#
# ⚠️ 이 결함은 **혼합 배치에서 조용히 숨는다** — 정상 종목 프레임이 concat에서
# 컬럼을 채워 주기 때문. 그래서 아래 회귀는 반드시 **1종목**이어야 한다.
# ─────────────────────────────────────────────────────────────────────


_OHLCV_COLS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLS = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]


def _cache_with_meta_only(tmp_path: Path, ticker: str, start: date, end: date):
    """`base`가 빈 결과를 준 종목의 캐시 상태를 실제 코드 경로로 만든다.

    직접 메타를 쓰지 않고 `_merge_into_cache`가 만들게 한다 — 이 상태가
    합성이 아니라 정상 경로의 산물임을 테스트 자신이 보증하도록.
    """
    base = _CountingDataSource(ohlcv=pd.DataFrame(columns=_OHLCV_COLS))
    cached = CachedDataSource(base, cache_dir=tmp_path)
    cached.get_ohlcv([ticker], start, end)  # miss → base 빈 결과 → 메타만 기록
    assert not (tmp_path / "ohlcv_v2" / f"{ticker}.parquet").exists()
    assert (tmp_path / "ohlcv_v2" / f"{ticker}.meta.json").exists()
    return base, cached


def test_empty_cache_hit_keeps_ohlcv_columns_for_single_ticker(tmp_path: Path):
    """parquet 없는 cache hit도 `DataSource.get_ohlcv` 컬럼 계약을 지킨다."""
    start, end = date(2024, 1, 1), date(2024, 3, 29)
    base, cached = _cache_with_meta_only(tmp_path, "999999", start, end)

    before = len([c for c in base.calls if c[0] == "get_ohlcv"])
    out = cached.get_ohlcv(["999999"], start, end)  # 이번엔 cache hit

    assert len([c for c in base.calls if c[0] == "get_ohlcv"]) == before  # hit 맞음
    assert len(out) == 0
    assert list(out.columns) == _OHLCV_COLS


def test_empty_cache_hit_keeps_investor_columns_for_single_ticker(tmp_path: Path):
    """investor 경로도 같은 계약 — 같은 `_read_cache_slice`를 탄다."""
    start, end = date(2024, 1, 1), date(2024, 3, 29)
    base = _CountingDataSource(investor=pd.DataFrame(columns=_INVESTOR_COLS))
    cached = CachedDataSource(base, cache_dir=tmp_path)
    cached.get_investor_net_buy(["999999"], start, end)

    out = cached.get_investor_net_buy(["999999"], start, end)

    assert len([c for c in base.calls if c[0] == "get_investor_net_buy"]) == 1
    assert list(out.columns) == _INVESTOR_COLS


def test_single_ticker_pipeline_survives_meta_only_cache(tmp_path: Path):
    """**1종목 파이프라인** 회귀 — 데이터 없는 종목 하나만 넣어도 노드가 살아야 한다.

    `custom_tickers_source(['999999']) → rsi_range_filter`가 감사에서
    `NodeExecutionError: ... failed: 'ticker'`로 죽었던 바로 그 경로.
    혼합 배치로 테스트하면 이 결함이 다시 숨으므로 종목은 **정확히 하나**다.
    """
    from swing_trader.nodes.base import ExecutionContext
    from swing_trader.nodes.library.filters import RSIRangeFilterNode

    reference = date(2024, 3, 29)
    _, cached = _cache_with_meta_only(
        tmp_path, "999999", date(2023, 12, 1), reference
    )
    # 노드가 요청할 창(period*3+14일)을 미리 같은 상태로 만들어 둔다
    node = RSIRangeFilterNode(RSIRangeFilterNode.Params())
    cached.get_ohlcv(
        ["999999"], reference - timedelta(days=node.params.period * 3 + 14), reference
    )

    out = node.run(
        [pd.DataFrame({"ticker": ["999999"], "name": ["없는종목"]})],
        ExecutionContext(data_source=cached, reference_time=reference),
    )

    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]
