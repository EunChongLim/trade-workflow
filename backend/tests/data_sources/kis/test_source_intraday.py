"""KisDataSource.get_intraday_ohlcv — FHKST03010230 역방향 페이지네이션/정규화.

fake는 라이브 실측(2026-08-25)의 응답 형태를 그대로 모사한다:
  - 요청 (FID_INPUT_DATE_1, FID_INPUT_HOUR_1) 이하(포함)의 라벨을 최신순으로
    최대 120건 반환, 여러 날에 걸쳐 이어진다.
  - 라벨 = 봉 시작 분 (090000이 하루 첫 라벨), 153000 = 종가 동시호가.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from swing_trader.data_sources.intraday import (
    INTRADAY_COLUMNS,
    IntradayHistoryLimitError,
)
from swing_trader.data_sources.kis.source import KisDataSource

KST = ZoneInfo("Asia/Seoul")

_PAGE = 120


def _labels_for_day() -> list[str]:
    """정규장 하루의 실제 라벨열 — 090000..151900 + 153000 (총 381개)."""
    out = []
    for h in range(9, 16):
        for m in range(60):
            if (h, m) < (9, 0) or (h, m) > (15, 19):
                continue
            out.append(f"{h:02d}{m:02d}00")
    out.append("153000")
    return out


class _FakeMinuteClient:
    """(date_str, label) 오름차순 전개를 최신순 120건/콜로 페이지 반환."""

    def __init__(self, days: list[str]):
        rows = []
        for d in days:
            for i, label in enumerate(_labels_for_day()):
                px = 100.0 + i * 0.5
                rows.append((d, label, px))
        rows.sort(key=lambda r: (r[0], r[1]))
        self._rows = rows
        self.calls: list[dict] = []

    def get(self, path: str, tr_id: str, params: dict) -> dict:
        self.calls.append({"path": path, "tr_id": tr_id, "params": dict(params)})
        assert tr_id == "FHKST03010230"
        d1 = params["FID_INPUT_DATE_1"]
        h1 = params["FID_INPUT_HOUR_1"]
        eligible = [r for r in self._rows if (r[0], r[1]) <= (d1, h1)]
        page = list(reversed(eligible))[:_PAGE]
        out2 = [
            {
                "stck_bsop_date": d,
                "stck_cntg_hour": label,
                "stck_oprc": str(px),
                "stck_hgpr": str(px + 1),
                "stck_lwpr": str(px - 1),
                "stck_prpr": str(px + 0.5),
                "cntg_vol": "100",
            }
            for d, label, px in page
        ]
        return {"rt_cd": "0", "output1": {}, "output2": out2}


def _ds(client) -> KisDataSource:
    # 2026-08-25 12:00 KST 고정 시계 — 1년 한도 판정 결정화
    return KisDataSource(
        client,
        cache_dir=None,
        now_fn=lambda: datetime(2026, 8, 25, 12, 0, tzinfo=KST),
    )


def test_full_day_fetch_spans_pages_and_maps_ts():
    cl = _FakeMinuteClient(["20260821"])
    out = _ds(cl).get_intraday_ohlcv(
        ["005930"],
        datetime(2026, 8, 21, 9, 0),
        datetime(2026, 8, 21, 15, 30),
        timeframe="1m",
    )
    assert list(out.columns) == INTRADAY_COLUMNS
    # 정규장 하루 = 380 연속체결 봉 + 동시호가 1 = 381
    assert len(out) == 381
    assert out.iloc[0]["ts"] == datetime(2026, 8, 21, 9, 1)  # 090000 라벨
    assert out.iloc[-1]["ts"] == datetime(2026, 8, 21, 15, 30)  # 153000 라벨
    # 120건/콜이므로 하루에 최소 4콜
    assert len(cl.calls) >= 4


def test_range_filter_returns_only_requested_window():
    cl = _FakeMinuteClient(["20260820", "20260821"])
    out = _ds(cl).get_intraday_ohlcv(
        ["005930"],
        datetime(2026, 8, 21, 9, 0),
        datetime(2026, 8, 21, 9, 30),
        timeframe="1m",
    )
    assert out.iloc[0]["ts"] == datetime(2026, 8, 21, 9, 1)
    assert out.iloc[-1]["ts"] == datetime(2026, 8, 21, 9, 30)
    assert len(out) == 30


def test_multi_day_backward_pagination():
    cl = _FakeMinuteClient(["20260820", "20260821"])
    out = _ds(cl).get_intraday_ohlcv(
        ["005930"],
        datetime(2026, 8, 20, 9, 0),
        datetime(2026, 8, 21, 15, 30),
        timeframe="1m",
    )
    assert len(out) == 381 * 2
    assert out.iloc[0]["ts"] == datetime(2026, 8, 20, 9, 1)


def test_resample_applied_when_timeframe_15m():
    cl = _FakeMinuteClient(["20260821"])
    out = _ds(cl).get_intraday_ohlcv(
        ["005930"],
        datetime(2026, 8, 21, 9, 0),
        datetime(2026, 8, 21, 15, 30),
        timeframe="15m",
    )
    # 09:15 ~ 15:15 격자 25 + 15:30(동시호가 병합) = 26봉
    assert len(out) == 26
    assert out.iloc[0]["ts"] == datetime(2026, 8, 21, 9, 15)
    assert out.iloc[-1]["ts"] == datetime(2026, 8, 21, 15, 30)


def test_older_than_one_year_raises_history_limit():
    cl = _FakeMinuteClient(["20260821"])
    with pytest.raises(IntradayHistoryLimitError):
        _ds(cl).get_intraday_ohlcv(
            ["005930"],
            datetime(2025, 8, 1, 9, 0),  # now(2026-08-25) 기준 1년 초과
            datetime(2025, 8, 1, 15, 30),
            timeframe="1m",
        )


def test_empty_tickers_returns_empty_frame():
    out = _ds(_FakeMinuteClient([])).get_intraday_ohlcv(
        [], datetime(2026, 8, 21, 9, 0), datetime(2026, 8, 21, 15, 30)
    )
    assert list(out.columns) == INTRADAY_COLUMNS and len(out) == 0
