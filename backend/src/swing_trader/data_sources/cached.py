"""디스크 캐시 데코레이터 DataSource.

*확정된* 영업일 데이터는 한 번 가져오면 변경되지 않으므로 영구 캐시한다.
**아직 확정되지 않은 봉(오늘 봉·미래 구간)은 디스크에 쓰지 않는다** —
장중에 받은 미완성 일봉이 parquet에 들어가면 그 종목의 그날 데이터가 영원히
미완성인 채 남아 이후 모든 백테스트·자동매매 판단을 오염시킨다
(감사 `.scratch/feature-audit/autotrade-fitness.md` §4-4 / P0 #4).

- OHLCV / investor: ``cache_dir/ohlcv_v2/<ticker>.parquet`` 등 ticker별 누적 Parquet.
  메타는 *호출 단위 fetched_intervals*(겹치거나 calendar 1day 인접한 interval은
  자동 병합) — 합집합 [min, max] 단일 range는 호출 사이 gap을 cache hit 빈
  슬라이스로 변질시키므로 폐기 (ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix").
  요청 [a, b]가 *단일 interval에 풀 포함*되면 hit, 아니면 base 호출 후 merge.
  기록되는 interval의 ``end``는 *확정 경계*(``last_settled_date``)로 잘린다.
- 확정 경계는 **쓰기·읽기 양쪽**에 건다. 쓰기 경계만으로는 그 장치가 생기기
  *전에* 이미 굳어 버린 장중 스냅샷을 되돌릴 수 없다 — 메타가 "그날까지 커버"를
  주장하는 한 영원히 hit 되기 때문. 그래서 ``_read_meta``가 interval end를
  ``min(지금 경계, 메타 mtime 시점 경계)``로 자르고, 잘린 구간은 miss가 되어
  확정본으로 덮어써진다(자가치유). 자세한 근거는 ``_read_meta`` docstring.
  **한계**: 오염 행이 이후 fetch로 *확장된* interval 안쪽에 묻히면 mtime 단서가
  사라져 이 되짚기가 닿지 않는다 — 그 경우엔 해당 parquet 수동 삭제가 필요하다.
- 메타(ticker_names/market_cap_size/listing_dates/listed_shares/all_tickers):
  마스터 기반 0 KIS콜 passthrough. market_cap은 캐시된 get_ohlcv 기반 베이스 Template Method.
- ``reference_date=None``(최신)은 캐시 hit 안 함 — 매일 변경될 수 있으므로.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .base import DataSource
from .cached_intraday import CachedIntradayStore
from .settle import last_settled_date, now_kst, settled_when_written

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLUMNS = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]
_INDEX_OHLCV_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


class CachedDataSource(DataSource):
    """``base`` DataSource를 감싸고 *확정된* 영업일 시계열을 Parquet 디스크 캐시."""

    def __init__(
        self,
        base: DataSource,
        cache_dir: Path,
        *,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self._base = base
        # 확정 경계 판정용 시계 — 테스트가 장중/장후를 결정적으로 재현하도록 주입 가능
        self._now_fn = now_fn or now_kst
        # 동시 노드 실행 시 같은 ticker parquet/메타 read-merge-write 경합 방지.
        # 잠금은 파일 IO 임계구역만 — base 네트워크 fetch는 락 밖에서 병렬 유지.
        self._io_lock = threading.Lock()
        self._cache_dir = Path(cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        # ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix": 메타 스키마 변경
        # (단일 [start, end] → fetched_intervals 리스트)에 따른 디렉토리 bump.
        # 옛 `.cache/ohlcv/`(합집합 메타로 cache poisoning 영구) 자연 잔존, 미사용.
        self._ohlcv_dir = self._cache_dir / "ohlcv_v2"
        self._ohlcv_dir.mkdir(parents=True, exist_ok=True)
        # ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix": investor도 동일 메타
        # 스키마 마이그레이션 (`investor_v2` → `investor_v3`). 동일 cache 정책 공유.
        self._investor_dir = self._cache_dir / "investor_v3"
        self._investor_dir.mkdir(parents=True, exist_ok=True)
        # 지수 OHLCV 캐시 — index_code별 단일 long parquet
        # ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix": 동일 스키마 bump.
        self._index_ohlcv_dir = self._cache_dir / "index_ohlcv_v2"
        self._index_ohlcv_dir.mkdir(parents=True, exist_ok=True)
        # 분봉 캐시 (ADR 0014) — dedup 키가 달라 별도 계층 (cached_intraday.py).
        # 지연 생성: 분봉을 안 쓰는 사용에는 디렉토리도 만들지 않는다.
        self._intraday_store: CachedIntradayStore | None = None

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        return self._fetch_timeseries_with_cache(
            tickers,
            start,
            end,
            dir_=self._ohlcv_dir,
            columns=_OHLCV_COLUMNS,
            base_fn=self._base.get_ohlcv,
        )

    def get_intraday_ohlcv(
        self,
        tickers: list[str],
        start: datetime,
        end: datetime,
        timeframe: str = "1m",
    ) -> pd.DataFrame:
        if self._intraday_store is None:
            self._intraday_store = CachedIntradayStore(
                self._base, self._cache_dir, now_fn=self._now_fn
            )
        return self._intraday_store.get(tickers, start, end, timeframe)

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        return self._fetch_timeseries_with_cache(
            tickers,
            start,
            end,
            dir_=self._investor_dir,
            columns=_INVESTOR_COLUMNS,
            base_fn=self._base.get_investor_net_buy,
        )

    # ---- 일단 passthrough — 후속 단위에서 캐싱 추가 ----

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_listed_shares(tickers)

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_ticker_names(tickers)

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_market_cap_size(tickers)

    def get_industry(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_industry(tickers)

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_listing_dates(tickers)

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return self._base.get_all_tickers(include_kosdaq, reference_date)

    def get_business_days(self, start: date, end: date) -> list[date]:
        # 영업일 캘린더는 작아서 별도 디스크 캐시 불필요 — base의 메모리 캐시 위임
        return self._base.get_business_days(start, end)

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        path = self._index_ohlcv_dir / f"{index_code}.parquet"
        settled = self._settled_through()
        with self._io_lock:
            cached = self._read_index_cache_slice(
                path, start, end, settled_through=settled
            )
        if cached is not None:
            return cached
        new_data = self._base.get_index_ohlcv(index_code, start, end)
        if len(new_data) > 0:
            new_data = new_data.copy()
            new_data["date"] = pd.to_datetime(new_data["date"])
        with self._io_lock:
            self._merge_index_into_cache(
                path, new_data, start, end, settled_through=settled
            )
        return new_data

    def _settled_through(self) -> date:
        """이 시점에 디스크 영속이 허용되는 마지막 날짜."""
        return last_settled_date(self._now_fn())

    def ohlcv_coverage(self, tickers: list[str], start: date, end: date) -> dict:
        """[start, end]를 풀커버하는 캐시가 없는 ticker 수 — 실행 전 사전 점검용.

        hit 판정은 ``_read_cache_slice``와 동일 규칙(단일 fetched interval 풀 포함).
        로컬 메타 JSON 검사만 — KIS 호출 0 (스펙 2026-06-12 §5).
        """
        missing = 0
        settled = self._settled_through()
        with self._io_lock:
            for t in tickers:
                ivs = self._read_meta(
                    self._ohlcv_dir / f"{t}.parquet", settled_through=settled
                )
                if ivs is None or not _covered_by_single_interval(ivs, start, end):
                    missing += 1
        return {"total": len(tickers), "missing": missing}

    # ---- 내부 ----

    def _fetch_timeseries_with_cache(
        self,
        tickers: list[str],
        start: date,
        end: date,
        *,
        dir_: Path,
        columns: list[str],
        base_fn,
    ) -> pd.DataFrame:
        """ticker별 누적 Parquet 캐시 패턴 — OHLCV/investor 공통.

        ``base_fn(tickers, start, end)``를 호출해 누락 ticker를 채운다. 캐시 hit 판정은
        sidecar JSON의 ``fetched_intervals`` 메타 사용 — 영업일 데이터에 빈
        날이 있어도 정확한 범위 커버 검증 가능.

        요청이 *확정 경계 이후*까지 걸치면(오늘 봉 등) 그 구간은 절대 캐시되지
        않는다. 다만 확정 구간이 이미 캐시돼 있으면 그 부분은 캐시에서 읽고
        **미확정 꼬리만** base에 물어본다 — 미확정 하루 때문에 전 구간을 다시
        내려받는 퇴행을 막는 절충.
        """
        # 지연 import — data_sources→nodes 임포트 순환 회피
        from ..nodes.progress import raise_if_cancelled

        settled = self._settled_through()
        tail_start = settled + timedelta(days=1)

        frames: list[pd.DataFrame] = []
        missing: list[str] = []
        tail_only: list[str] = []

        # 캐시 슬라이스 읽기 — 파일/메타 IO라 잠금 (write와 상호배제).
        # ~950종목 read가 느릴 때 진행/취소 없는 비취소 구간이 되지 않도록
        # 매 종목 취소 체크 (is_set()은 극히 저렴; raise 시 with가 잠금 해제).
        with self._io_lock:
            for ticker in tickers:
                raise_if_cancelled()
                path = dir_ / f"{ticker}.parquet"
                cached = self._read_cache_slice(
                    path, start, end, settled_through=settled, columns=columns
                )
                if cached is not None:
                    frames.append(cached)
                    continue
                if end >= tail_start and start <= settled:
                    head = self._read_cache_slice(
                        path, start, settled, settled_through=settled, columns=columns
                    )
                    if head is not None:
                        frames.append(head)
                        tail_only.append(ticker)
                        continue
                missing.append(ticker)

        if missing:
            # base 네트워크 fetch는 잠금 밖 — 동시 노드 간 병렬 유지
            new_data = base_fn(missing, start, end)
            if len(new_data) > 0:
                new_data = new_data.copy()
                new_data["date"] = pd.to_datetime(new_data["date"])
            # merge/write는 잠금 — 같은 ticker parquet·메타 경합/손상 방지.
            # 중복 fetch가 나도 _merge_into_cache의 drop_duplicates로 멱등.
            with self._io_lock:
                for ticker in missing:
                    raise_if_cancelled()
                    ticker_data = (
                        new_data[new_data["ticker"] == ticker]
                        if len(new_data) > 0
                        else pd.DataFrame(columns=columns)
                    )
                    self._merge_into_cache(
                        dir_ / f"{ticker}.parquet",
                        ticker_data,
                        start,
                        end,
                        settled_through=settled,
                    )
                    frames.append(ticker_data)

        if tail_only:
            # 미확정 구간 — 매번 base에 새로 묻고 **디스크에는 쓰지 않는다**
            tail_data = base_fn(tail_only, tail_start, end)
            if len(tail_data) > 0:
                tail_data = tail_data.copy()
                tail_data["date"] = pd.to_datetime(tail_data["date"])
            for ticker in tail_only:
                frames.append(
                    tail_data[tail_data["ticker"] == ticker]
                    if len(tail_data) > 0
                    else pd.DataFrame(columns=columns)
                )

        if not frames:
            return pd.DataFrame(columns=columns)
        return pd.concat(frames, ignore_index=True)

    @classmethod
    def _read_cache_slice(
        cls,
        path: Path,
        start: date,
        end: date,
        *,
        settled_through: date,
        columns: list[str],
    ) -> pd.DataFrame | None:
        """요청 [start, end]가 *단일 fetched interval에 풀 포함*되면 슬라이스 반환,
        아니면 ``None``.

        합집합 메타 [min, max] 단일 range 정책은 호출 사이 gap을 cache hit 빈
        슬라이스로 변질시켜 폐기 (ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix").
        두 분리 interval에 걸치는 요청도 miss — base 위임 후 다음 호출에서
        병합되면 hit. base가 빈 결과를 줘서 parquet 파일이 없어도 단일 interval
        풀 커버되면 빈 DataFrame을 hit로 반환 (재호출 방지).

        **빈 hit도 ``columns`` 스키마를 갖춘 프레임으로 돌려준다** — 메타만 있고
        parquet이 없는 상태(KIS가 빈 결과를 준 상장 직후·거래정지·폐지 종목)는
        실 캐시에 정상적으로 존재한다. 컬럼 없는 프레임을 흘리면 ``df["ticker"]``를
        읽는 노드 22개가 ``KeyError``로 죽는데, 혼합 배치에서는 정상 종목 프레임이
        컬럼을 채워 주어 *조용히 숨는다*. 1종목 파이프라인에서만 터진다.
        지수용 쌍둥이 ``_read_index_cache_slice``는 처음부터 이렇게 하고 있었다.
        """
        intervals = cls._read_meta(parquet_path=path, settled_through=settled_through)
        if intervals is None or not _covered_by_single_interval(
            intervals, start, end
        ):
            return None
        if not path.exists():
            return pd.DataFrame(columns=columns)
        df = pd.read_parquet(path)
        if len(df) == 0:
            return df
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()

    @classmethod
    def _merge_into_cache(
        cls,
        path: Path,
        new_data: pd.DataFrame,
        fetched_start: date,
        fetched_end: date,
        *,
        settled_through: date,
    ) -> None:
        eff_end = min(fetched_end, settled_through)
        if eff_end < fetched_start:
            # 요청 전 구간이 미확정 — 디스크 무접촉 (parquet도 메타도 안 씀)
            return
        persist = _drop_unsettled(new_data, eff_end)
        if path.exists() and len(persist) > 0:
            existing = pd.read_parquet(path)
            existing["date"] = pd.to_datetime(existing["date"])
            combined = pd.concat([existing, persist], ignore_index=True)
            combined = combined.drop_duplicates(
                subset=["ticker", "date"], keep="last"
            ).sort_values("date")
            combined.to_parquet(path, index=False)
        elif len(persist) > 0:
            persist.to_parquet(path, index=False)
        # 데이터가 비어도 *확정* fetched 범위는 메타에 기록 (재호출 방지)
        cls._write_meta(
            path, fetched_start, eff_end, settled_through=settled_through
        )

    @classmethod
    def _read_index_cache_slice(
        cls, path: Path, start: date, end: date, *, settled_through: date
    ) -> pd.DataFrame | None:
        """``_read_cache_slice``의 index 전용 변형 — ticker 컬럼 없음."""
        intervals = cls._read_meta(parquet_path=path, settled_through=settled_through)
        if intervals is None or not _covered_by_single_interval(
            intervals, start, end
        ):
            return None
        if not path.exists():
            return pd.DataFrame(columns=_INDEX_OHLCV_COLUMNS)
        df = pd.read_parquet(path)
        if len(df) == 0:
            return df
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()

    @classmethod
    def _merge_index_into_cache(
        cls,
        path: Path,
        new_data: pd.DataFrame,
        fetched_start: date,
        fetched_end: date,
        *,
        settled_through: date,
    ) -> None:
        eff_end = min(fetched_end, settled_through)
        if eff_end < fetched_start:
            return
        persist = _drop_unsettled(new_data, eff_end)
        if path.exists() and len(persist) > 0:
            existing = pd.read_parquet(path)
            existing["date"] = pd.to_datetime(existing["date"])
            combined = pd.concat([existing, persist], ignore_index=True)
            combined = combined.drop_duplicates(
                subset=["date"], keep="last"
            ).sort_values("date")
            combined.to_parquet(path, index=False)
        elif len(persist) > 0:
            persist.to_parquet(path, index=False)
        cls._write_meta(
            path, fetched_start, eff_end, settled_through=settled_through
        )

    @staticmethod
    def _meta_path(parquet_path: Path) -> Path:
        return parquet_path.with_suffix(".meta.json")

    @classmethod
    def _read_meta(
        cls, parquet_path: Path, *, settled_through: date
    ) -> list[tuple[date, date]] | None:
        """``fetched_intervals`` 리스트를 ``(start, end)`` 튜플로 반환.

        파일 없으면 ``None`` (메타 없음 = 첫 호출). 스키마는 ADR 0004 "추가 —
        2026-05-25 OHLCV fetch fix": ``{"fetched_intervals": [{"start": "...",
        "end": "..."}, ...]}``. 옛 단일 range 스키마(``fetched_start``/
        ``fetched_end``)는 디렉토리 bump로 자연 무시.

        **읽기 시점에도 확정 경계로 end를 자른다** — 쓰기 경계만으로는 *이미*
        디스크에 굳어 버린 장중 스냅샷을 되돌릴 수 없기 때문이다 (리뷰 루프 3
        차단 이슈 B). 경계는 둘의 min:

        - ``settled_through``: 지금 기준 경계. 오늘 봉을 캐시에서 서빙하지 않게.
        - ``settled_when_written(메타 mtime)``: *이 파일이 쓰인 순간*의 경계.
          그 이후 구간은 당시 미완성이었을 수 있으므로 신뢰하지 않는다. 새 코드가
          쓴 메타는 이미 경계 안이라 no-op, 옛 오염 메타만 줄어든다.

        잘린 결과 빈 interval은 버린다 → 그 요청은 miss가 되어 base에서 확정본을
        다시 받아 오고, ``_merge_into_cache``의 ``drop_duplicates(keep="last")``가
        parquet의 오염 행을 덮어써 **영구 치유**된다. 비용은 해당 파일당 재조회 1회.
        """
        mp = cls._meta_path(parquet_path)
        try:
            mtime = mp.stat().st_mtime
        except FileNotFoundError:
            return None
        bound = min(settled_through, settled_when_written(mtime))
        raw = json.loads(mp.read_text())
        out: list[tuple[date, date]] = []
        for iv in raw.get("fetched_intervals", []):
            s = date.fromisoformat(iv["start"])
            e = min(date.fromisoformat(iv["end"]), bound)
            if e >= s:
                out.append((s, e))
        return out

    @classmethod
    def _write_meta(
        cls,
        parquet_path: Path,
        fetched_start: date,
        fetched_end: date,
        *,
        settled_through: date,
    ) -> None:
        existing = cls._read_meta(parquet_path, settled_through=settled_through) or []
        merged = _add_interval(existing, fetched_start, fetched_end)
        cls._meta_path(parquet_path).write_text(
            json.dumps(
                {
                    "fetched_intervals": [
                        {"start": s.isoformat(), "end": e.isoformat()}
                        for s, e in merged
                    ]
                }
            )
        )


# ─────────────────────────────────────────────────────────────────────
# fetched_intervals 헬퍼 — 모듈 레벨, 다른 cache 정책에서도 재사용 가능
# (ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix")
# ─────────────────────────────────────────────────────────────────────


def _drop_unsettled(df: pd.DataFrame, settled_through: date) -> pd.DataFrame:
    """확정 경계 이후 행을 제거 — 미완성 봉이 parquet에 남지 않게."""
    if len(df) == 0:
        return df
    return df[pd.to_datetime(df["date"]) <= pd.Timestamp(settled_through)]


def _covered_by_single_interval(
    intervals: list[tuple[date, date]], start: date, end: date
) -> bool:
    """``[start, end]``를 풀 커버하는 단일 interval이 있는지."""
    return any(s <= start and e >= end for s, e in intervals)


def _add_interval(
    existing: list[tuple[date, date]], start: date, end: date
) -> list[tuple[date, date]]:
    """새 interval을 추가하면서 *겹치거나 calendar 1day 인접*한 interval들을
    단일로 병합. 결과는 start 오름차순 정렬, interval은 비-중첩.

    backward 페이지네이션은 ``cur_end = earliest - 1day``로 *항상 1day 인접*한
    호출을 만들어 자연 단일 interval로 수렴 — 정상 연속 fetch가 cache 정합성을
    유지하는 핵심 불변식.
    """
    all_ivs = sorted([*existing, (start, end)])
    merged: list[tuple[date, date]] = []
    for s, e in all_ivs:
        if merged and merged[-1][1] + timedelta(days=1) >= s:
            # 겹침 또는 calendar 1day 인접 — 단일 interval로 병합
            prev_s, prev_e = merged[-1]
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged
