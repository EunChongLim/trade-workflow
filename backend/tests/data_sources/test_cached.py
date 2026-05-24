"""CachedDataSource — 디스크 캐시 데코레이터 테스트.

기본 정책: ticker별 누적 Parquet (OHLCV/investor) + SQLite 메타 캐시.
``reference_date=None``(최신)은 캐시 hit 안 함.
"""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.data_sources.cached import CachedDataSource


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
