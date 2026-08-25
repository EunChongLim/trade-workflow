"""DART 공시 목록(list.json) 디스크 캐시 — *확정된 접수일* 구간 영구 캐시.

접수일(rcept_dt)이 지난 공시 목록은 다시는 변하지 않는다 — KIS ``cached.py``의
확정 경계 패턴과 동일한 근거로 영구 캐시한다. **오늘 접수분은 아직 늘어날 수
있으므로 디스크에 쓰지 않는다** (경계를 이르게 잡는 비용 = 영구 누락, 늦게
잡는 비용 = 재fetch 1회 — 비대칭이라 늦은 쪽: 어제까지만 확정).

- 파일: ``cache_dir/dart_list_v1/<corp_code>.json`` — corp별 누적 items +
  ``fetched_intervals`` 메타(겹침/1day 인접 자동 병합, KIS 메타와 동일 규약).
  요청 [a, b]가 단일 interval에 풀 포함되면 hit, 아니면 miss.
- 목록은 작아서 Parquet 대신 items를 메타와 같은 JSON에 넣는다.
- 접수일 파싱 불가 항목은 범위 필터가 불가능하므로 영속하지 않는다(라이브
  응답으로만 흘러감).
"""

from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from ..cached import _add_interval, _covered_by_single_interval
from ..settle import KST


def last_settled_rcept_date(now: datetime) -> date:
    """``now`` 시점에 공시 목록이 더 이상 변하지 않는 마지막 접수일.

    DART 접수는 당일 내내(야간 포함 규정상 가능) 이어질 수 있으므로 KIS 일봉의
    18:00 경계 대신 **어제**로 잡는다.
    """
    return now.astimezone(KST).date() - timedelta(days=1)


def parse_rcept_dt(s: str | None) -> date | None:
    s = (s or "").strip()
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


class DartListCache:
    """corp_code별 확정 구간 공시 목록 저장소. 스레드 안전(파일 IO 잠금)."""

    def __init__(self, dir_: Path) -> None:
        self._dir = Path(dir_)
        self._lock = threading.Lock()

    def read(self, corp_code: str, start: date, end: date) -> list[dict] | None:
        """[start, end]가 단일 fetched interval에 풀 포함되면 그 범위의 items,
        아니면 ``None``(miss). 0건 커버도 빈 리스트 hit — 재호출 방지."""
        with self._lock:
            raw = self._load(corp_code)
        if raw is None:
            return None
        intervals = [
            (date.fromisoformat(iv["start"]), date.fromisoformat(iv["end"]))
            for iv in raw.get("fetched_intervals", [])
        ]
        if not _covered_by_single_interval(intervals, start, end):
            return None
        out = []
        for it in raw.get("items", []):
            d = parse_rcept_dt(it.get("rcept_dt"))
            if d is not None and start <= d <= end:
                out.append(it)
        return out

    def merge(
        self,
        corp_code: str,
        items: list[dict],
        fetched_start: date,
        fetched_end: date,
        *,
        settled_through: date,
    ) -> None:
        """fetch 결과를 캐시에 병합. 기록 interval의 end는 확정 경계로 잘리고,
        경계 밖(오늘) 접수분·접수일 파싱 불가 항목은 영속하지 않는다."""
        eff_end = min(fetched_end, settled_through)
        if eff_end < fetched_start:
            return  # 전 구간 미확정 — 디스크 무접촉
        persist = []
        for it in items:
            d = parse_rcept_dt(it.get("rcept_dt"))
            if d is not None and fetched_start <= d <= eff_end:
                persist.append(it)
        with self._lock:
            raw = self._load(corp_code) or {"fetched_intervals": [], "items": []}
            by_no = {it.get("rcept_no"): it for it in raw["items"]}
            for it in persist:
                by_no[it.get("rcept_no")] = it
            intervals = _add_interval(
                [
                    (date.fromisoformat(iv["start"]), date.fromisoformat(iv["end"]))
                    for iv in raw.get("fetched_intervals", [])
                ],
                fetched_start,
                eff_end,
            )
            self._dir.mkdir(parents=True, exist_ok=True)
            self._path(corp_code).write_text(
                json.dumps(
                    {
                        "fetched_intervals": [
                            {"start": s.isoformat(), "end": e.isoformat()}
                            for s, e in intervals
                        ],
                        "items": sorted(
                            by_no.values(), key=lambda it: it.get("rcept_no") or ""
                        ),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

    def _path(self, corp_code: str) -> Path:
        return self._dir / f"{corp_code}.json"

    def _load(self, corp_code: str) -> dict | None:
        try:
            return json.loads(self._path(corp_code).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
