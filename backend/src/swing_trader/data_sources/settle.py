"""일봉 *확정 경계* — "어디까지가 다시는 변하지 않는 데이터인가".

캐시(디스크·메모리)는 **확정된 봉만** 재사용해야 한다. 장중에 받은 미완성
일봉을 캐시에 굳히면 그 종목의 그날 데이터가 영원히 미완성인 채 남아 이후
백테스트·자동매매 판단을 오염시킨다
(감사 `.scratch/feature-audit/autotrade-fitness.md` §4-4, P0 #4).

경계 시각을 **18:00 KST**로 잡은 근거:

- KRX 정규장은 15:30 마감이지만, 장 마감 후 시간외 종가매매(15:40~16:00)와
  시간외 단일가매매(16:00~18:00)가 이어지고 일별 시세의 누적거래량은 시간외
  체결을 포함해 늘어난다. 즉 15:31의 "오늘 봉"은 가격은 확정이어도
  **거래량이 미확정**이며, 이 도구는 거래대금·유동성 필터를 쓴다.
- 경계를 늦게 잡는 비용은 *재fetch 1회*, 이르게 잡는 비용은 *영구 오염*이라
  비대칭이다 — 늦은 쪽을 택한다.
- 자동매매 EOD(15:40)가 만드는 봉은 이 경계 밖이라 캐시에 남지 않는다.
  그날 18:00 이후 첫 호출에서 확정본이 캐시된다 (안전 방향).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
SETTLE_HOUR_KST = 18


def last_settled_date(now: datetime) -> date:
    """``now`` 시점에 *일봉이 더 이상 변하지 않는다*고 볼 수 있는 마지막 날짜.

    18:00 KST 이전이면 오늘 봉은 미확정 → 전날까지만 확정. 휴장일이면 애초에
    그 날짜의 봉이 존재하지 않으므로 경계가 하루 넉넉해도 무해하다.
    """
    n = now.astimezone(KST)
    if n.hour >= SETTLE_HOUR_KST:
        return n.date()
    return n.date() - timedelta(days=1)


def settled_when_written(mtime: float) -> date:
    """``mtime``(POSIX 초) 시점에 확정돼 있던 마지막 날짜.

    *이미 디스크에 있는* 캐시가 어디까지 믿을 만한지 되짚는 데 쓴다. 쓰기 시점에
    경계를 적용하지 않던 옛 코드가 남긴 파일은 "이 파일이 쓰인 순간의 경계"
    이후 구간이 미완성일 수 있다 — 그 구간을 읽기 때 무효화하면 옛 오염이
    재조회 1회로 자가치유된다 (리뷰 루프 3 차단 이슈 B).

    새 코드가 쓴 파일은 이미 ``end <= last_settled_date(쓰기시각)`` 이므로 이
    되짚기가 무해한 no-op이다 — 그래서 스키마 버전 분기 없이 일괄 적용한다.
    """
    return last_settled_date(datetime.fromtimestamp(mtime, KST))


def now_kst() -> datetime:
    return datetime.now(KST)


# ── 분봉 확정 경계 (ADR 0014) ───────────────────────────────────────────────
#
# 분봉은 일봉과 확정 논리가 다르다: 각 분봉은 그 분이 끝나면 가격·거래량이
# 다시 변하지 않는다. 그래도 경계를 "그날 16:00 이후 그날 전체"로 잡는 이유:
#   - 종가 동시호가(153000 라벨) 봉이 15:30에야 태어나고, 장중 재조회 시
#     당일 꼬리 구간의 부분 응답을 캐시에 굳히는 사고 면을 통째로 없앤다.
#   - 일봉 18:00 경계와 같은 비대칭(늦은 경계=재fetch 1회 vs 이른 경계=영구
#     오염)이되, 분봉은 시간외 체결이 섞이지 않아 16:00이면 충분하다.
INTRADAY_SETTLE_HOUR_KST = 16
_SESSION_CLOSE_HOUR = 15
_SESSION_CLOSE_MINUTE = 30


def last_settled_intraday_ts(now: datetime) -> datetime:
    """``now`` 시점에 분봉이 확정된 마지막 ts (naive KST, 봉 종료 시각).

    16:00 KST 이후면 그날 15:30(종가 동시호가 봉)까지, 이전이면 전날 15:30까지.
    휴장일은 애초에 봉이 없어 경계가 하루 넉넉해도 무해하다(일봉 경계와 동일
    논리). 반환은 naive KST — 분봉 경로의 시간대 규약(intraday.py).
    """
    n = now.astimezone(KST)
    day = n.date() if n.hour >= INTRADAY_SETTLE_HOUR_KST else n.date() - timedelta(days=1)
    return datetime(
        day.year, day.month, day.day, _SESSION_CLOSE_HOUR, _SESSION_CLOSE_MINUTE
    )
