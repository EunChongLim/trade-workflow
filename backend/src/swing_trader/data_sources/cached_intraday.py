"""분봉 디스크 캐시 — 1m 원본 월 파티션 + 확정 경계 (ADR 0014).

기존 ``cached.py``(일봉)와 **별도 계층**이다: 일봉 캐시의 dedup 키
``(ticker, date)``에 분봉을 넣으면 하루치가 한 행으로 뭉개진다. 스키마가
다르면 디렉토리가 다르다 — 캐시 무효화 교훈(ADR 0004)의 승계로 신규
``.cache/ohlcv_intraday_v1/<ticker>/<yyyymm>.parquet``를 쓴다.

원칙:
  1. **1m 원본만 저장** — 15m 등 파생은 읽기 때 리샘플. 리샘플 규칙 오류가
     원본을 오염시키지 못하고, 봉 단위 전환에 재fetch가 없다.
  2. **확정 경계** — ``last_settled_intraday_ts``(그날 16:00 KST 이후 그날
     15:30까지) 이후 봉은 반환은 하되 디스크에 굳히지 않는다.
  3. **커버리지 = 요청 창** — 확정 창은 봉이 없어도(휴장·결측) 커버로 기록해
     재fetch를 막는다. 확정 데이터는 다시 변하지 않으므로 안전하다.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from .intraday import INTRADAY_COLUMNS, resample_intraday
from .settle import last_settled_intraday_ts, now_kst

_DIR_NAME = "ohlcv_intraday_v1"
_META_NAME = "meta.json"
_MINUTE = timedelta(minutes=1)

# ── 볼륨 가드 (ADR 0014 S5) ─────────────────────────────────────────────────
# KIS 일별분봉은 1콜 120분치 — 미커버 gap의 예상 콜 수가 이 상한을 넘는 요청은
# fetch 전에 명시 거부한다. 스펙 검증(규칙 4 full_market_intraday)이 구조를
# 막는 1차 방어선이고, 이것은 데이터 계층의 2차 방어선 — 어떤 경로로 오든
# KIS 콜 예산을 조용히 태우지 않는다. 관심종목 규모(30종목 × 1개월 15m ≈
# 200콜)는 넉넉히 통과한다.
MAX_ESTIMATED_FETCH_CALLS = 2_500
_SESSION_MINUTES = 381  # 1m 봉/세션 (09:01~15:20 + 동시호가)
_BARS_PER_CALL = 120


def _estimate_calls(gaps_by_ticker: list[tuple[datetime, datetime]]) -> int:
    """미커버 gap들의 예상 KIS 콜 수 — 달력일→세션 근사(주 5일)."""
    total = 0
    for gs, ge in gaps_by_ticker:
        days = (ge.date() - gs.date()).days + 1
        sessions = max(1, math.ceil(days * 5 / 7))
        total += math.ceil(sessions * _SESSION_MINUTES / _BARS_PER_CALL)
    return total


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """겹치거나 1분 이내로 인접한 구간 병합 (분봉 격자 해상도)."""
    out: list[tuple[datetime, datetime]] = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1] + _MINUTE:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _subtract(
    window: tuple[datetime, datetime], covered: list[tuple[datetime, datetime]]
) -> list[tuple[datetime, datetime]]:
    """window에서 covered(병합·정렬됨)를 뺀 미커버 gap들."""
    s, e = window
    gaps: list[tuple[datetime, datetime]] = []
    cur = s
    for cs, ce in covered:
        if ce < cur:
            continue
        if cs > e:
            break
        if cs > cur:
            gaps.append((cur, min(cs - _MINUTE, e)))
        cur = max(cur, ce + _MINUTE)
        if cur > e:
            break
    if cur <= e:
        gaps.append((cur, e))
    return gaps


class CachedIntradayStore:
    """1m 분봉의 ticker별 월 파티션 캐시. base는 ``get_intraday_ohlcv`` duck-type."""

    def __init__(
        self,
        base,
        cache_dir: Path,
        *,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self._base = base
        self._now_fn = now_fn or now_kst
        self._dir = Path(cache_dir) / _DIR_NAME
        self._dir.mkdir(parents=True, exist_ok=True)
        self._io_lock = threading.Lock()

    # ── 메타 (커버리지) ────────────────────────────────────────────────────

    def _ticker_dir(self, ticker: str) -> Path:
        return self._dir / ticker

    def _load_covered(self, ticker: str) -> list[tuple[datetime, datetime]]:
        path = self._ticker_dir(ticker) / _META_NAME
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return []
        out = []
        for pair in raw.get("covered", []):
            try:
                out.append(
                    (datetime.fromisoformat(pair[0]), datetime.fromisoformat(pair[1]))
                )
            except (ValueError, IndexError, TypeError):
                continue
        return _merge(out)

    def _save_covered(
        self, ticker: str, covered: list[tuple[datetime, datetime]]
    ) -> None:
        d = self._ticker_dir(ticker)
        d.mkdir(parents=True, exist_ok=True)
        payload = {"covered": [[s.isoformat(), e.isoformat()] for s, e in covered]}
        tmp = d / (_META_NAME + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(d / _META_NAME)

    # ── 월 파티션 ──────────────────────────────────────────────────────────

    @staticmethod
    def _months(start: datetime, end: datetime) -> list[str]:
        out = []
        y, m = start.year, start.month
        while (y, m) <= (end.year, end.month):
            out.append(f"{y:04d}{m:02d}")
            m += 1
            if m > 12:
                y, m = y + 1, 1
        return out

    def _read_months(
        self, ticker: str, start: datetime, end: datetime
    ) -> pd.DataFrame:
        frames = []
        for month in self._months(start, end):
            path = self._ticker_dir(ticker) / f"{month}.parquet"
            if path.exists():
                frames.append(pd.read_parquet(path))
        if not frames:
            return pd.DataFrame(columns=INTRADAY_COLUMNS)
        df = pd.concat(frames, ignore_index=True)
        df["ts"] = pd.to_datetime(df["ts"])
        return df[(df["ts"] >= start) & (df["ts"] <= end)].reset_index(drop=True)

    def _persist(self, ticker: str, bars: pd.DataFrame) -> None:
        if len(bars) == 0:
            return
        d = self._ticker_dir(ticker)
        d.mkdir(parents=True, exist_ok=True)
        by_month = bars.groupby(pd.to_datetime(bars["ts"]).dt.strftime("%Y%m"))
        for month, group in by_month:
            path = d / f"{month}.parquet"
            if path.exists():
                existing = pd.read_parquet(path)
                existing["ts"] = pd.to_datetime(existing["ts"])
                group = pd.concat([existing, group], ignore_index=True)
            group = (
                group.drop_duplicates(subset=["ts"], keep="last")
                .sort_values("ts")
                .reset_index(drop=True)
            )
            tmp = path.with_suffix(".parquet.tmp")
            group[INTRADAY_COLUMNS].to_parquet(tmp, index=False)
            tmp.replace(path)

    # ── 공개 API ───────────────────────────────────────────────────────────

    def get(
        self,
        tickers: list[str],
        start: datetime,
        end: datetime,
        timeframe: str = "1m",
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=INTRADAY_COLUMNS)
        boundary = last_settled_intraday_ts(self._now_fn())
        # 볼륨 가드 — fetch 시작 전에 전체 요청의 미커버 gap 콜 수를 추정.
        settled_end = min(end, boundary)
        if start <= settled_end:
            all_gaps: list[tuple[datetime, datetime]] = []
            with self._io_lock:
                for ticker in tickers:
                    covered = self._load_covered(ticker)
                    all_gaps.extend(_subtract((start, settled_end), covered))
            estimated = _estimate_calls(all_gaps)
            if estimated > MAX_ESTIMATED_FETCH_CALLS:
                raise RuntimeError(
                    f"분봉 요청이 너무 큽니다 — 미커버 구간 예상 KIS 콜 "
                    f"{estimated:,}건 > 상한 {MAX_ESTIMATED_FETCH_CALLS:,}건. "
                    f"분봉은 **관심종목 한정**입니다(ADR 0014): 종목 수"
                    f"({len(tickers)}개)나 기간을 줄이세요. 전시장 스캔은 "
                    "일봉으로 하고, 분봉 판정은 발굴된 소수 종목에만 거세요."
                )
        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            frames.append(self._get_one(ticker, start, end, boundary))
        df = pd.concat(frames, ignore_index=True)
        if len(df) > 0:
            df = (
                df.drop_duplicates(subset=["ticker", "ts"], keep="last")
                .sort_values(["ts", "ticker"])
                .reset_index(drop=True)
            )
        return resample_intraday(df, timeframe)

    def _get_one(
        self, ticker: str, start: datetime, end: datetime, boundary: datetime
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        settled_end = min(end, boundary)
        if start <= settled_end:
            with self._io_lock:
                covered = self._load_covered(ticker)
            gaps = _subtract((start, settled_end), covered)
            fetched: list[pd.DataFrame] = []
            for gs, ge in gaps:
                got = self._base.get_intraday_ohlcv([ticker], gs, ge, "1m")
                fetched.append(got)
            if gaps:
                new_bars = (
                    pd.concat(fetched, ignore_index=True)
                    if fetched
                    else pd.DataFrame(columns=INTRADAY_COLUMNS)
                )
                # 확정 경계 재확인 — base가 경계 밖 봉을 줘도 굳히지 않는다.
                new_bars = new_bars[new_bars["ts"] <= boundary]
                with self._io_lock:
                    self._persist(ticker, new_bars)
                    self._save_covered(ticker, _merge(covered + gaps))
            with self._io_lock:
                frames.append(self._read_months(ticker, start, settled_end))
        if end > boundary:
            live_start = max(start, boundary + _MINUTE)
            if live_start <= end:
                frames.append(
                    self._base.get_intraday_ohlcv([ticker], live_start, end, "1m")
                )
        if not frames:
            return pd.DataFrame(columns=INTRADAY_COLUMNS)
        return pd.concat(frames, ignore_index=True)
