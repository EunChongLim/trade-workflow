"""DART 공시 목록(list.json) 디스크 캐시 — 확정(접수일 경과) 구간 영구 캐시.

⑥ 이슈 노드 백테스트가 매 실행 (corp_code, 구간)마다 opendart를 live 호출하는
문제의 제품 쪽 해결. KIS ``cached.py``의 확정 경계 패턴을 따른다: 접수일이
지난 구간의 공시 목록은 불변이므로 디스크 캐시, 오늘(미확정)은 영속 금지.
검증은 공개 인터페이스 ``DartDisclosureSource.get_disclosures``로만 한다.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from swing_trader.data_sources.dart.source import DartDisclosureSource

KST = ZoneInfo("Asia/Seoul")

# 테스트 기준 "지금" — 2024-07-10 정오 KST → 확정 경계는 2024-07-09
_NOW = datetime(2024, 7, 10, 12, 0, tzinfo=KST)


def _corp_xml(*rows: tuple[str, str, str]) -> str:
    body = "".join(
        f"<list><corp_code>{c}</corp_code><corp_name>{n}</corp_name>"
        f"<stock_code>{s}</stock_code><modify_date>20240101</modify_date></list>"
        for c, n, s in rows
    )
    return f"<result>{body}</result>"


def _item(rcept_dt: str, no: str = "0001") -> dict:
    return {
        "rcept_dt": rcept_dt,
        "report_nm": f"주요사항보고서({rcept_dt})",
        "rcept_no": f"{rcept_dt}{no}",
    }


def _make_source(tmp_path, list_fetcher, now=_NOW):
    return DartDisclosureSource(
        tmp_path,
        corp_loader=lambda: _corp_xml(("00126380", "삼성전자", "005930")),
        list_fetcher=list_fetcher,
        now_fn=lambda: now,
    )


def test_settled_range_is_served_from_disk_across_instances(tmp_path):
    calls: list[tuple] = []

    def fetcher(corp, start, end):
        calls.append((corp, start, end))
        return [_item("20240315")]

    src = _make_source(tmp_path, fetcher)
    df1 = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 6, 30))
    assert calls == [("00126380", date(2024, 1, 1), date(2024, 6, 30))]

    # 같은 cache_dir로 만든 *새 인스턴스*에서도 hit — 디스크 캐시 입증
    src2 = _make_source(tmp_path, fetcher)
    df2 = src2.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 6, 30))
    assert len(calls) == 1  # 재호출 없음
    assert df2.to_dict("records") == df1.to_dict("records")
    assert df2.iloc[0]["rcept_dt"] == date(2024, 3, 15)


def test_zero_disclosure_settled_range_is_cached(tmp_path):
    """공시 0건(DART status 013)도 확정 구간이면 캐시 — 재호출 방지가 핵심.

    대부분 종목이 특정 윈도에 주요사항보고서 0건이라(ADR 0009 무이슈 단축),
    0건을 캐시 못 하면 백테스트의 live 호출이 거의 줄지 않는다.
    """
    calls: list[tuple] = []

    def fetcher(corp, start, end):
        calls.append((corp, start, end))
        return []

    src = _make_source(tmp_path, fetcher)
    df1 = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 6, 30))
    df2 = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 6, 30))
    assert len(calls) == 1
    assert len(df1) == 0 and len(df2) == 0


def test_unsettled_tail_is_refetched_and_never_persisted(tmp_path):
    """오늘(미확정)에 걸치는 요청: 확정 head는 캐시에서, 꼬리는 매번 live.

    오늘 접수분은 아직 늘어날 수 있다 — 캐시에 굳히면 그날 이후 접수된 공시가
    영원히 누락된다(⑥ 판단 오염). 재조회 시 새로 접수된 공시가 보여야 한다.
    """
    calls: list[tuple] = []
    today_items: list[dict] = [_item("20240710", "0001")]

    def fetcher(corp, start, end):
        calls.append((corp, start, end))
        if start >= date(2024, 7, 10):
            return list(today_items)
        return [_item("20240301"), *today_items]

    src = _make_source(tmp_path, fetcher)  # 지금=2024-07-10 → 확정 경계 07-09
    df1 = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 7, 10))
    # miss → 전 구간 1회 fetch, 확정분(≤07-09)만 영속
    assert calls == [("00126380", date(2024, 1, 1), date(2024, 7, 10))]
    assert set(df1["rcept_dt"]) == {date(2024, 3, 1), date(2024, 7, 10)}

    # 오늘 공시가 하나 더 접수됨 — 재조회가 이를 봐야 한다
    today_items.append(_item("20240710", "0002"))
    df2 = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 7, 10))
    # head는 캐시 hit, 꼬리(07-10~)만 재호출
    assert calls[1:] == [("00126380", date(2024, 7, 10), date(2024, 7, 10))]
    assert len(df2[df2["rcept_dt"] == date(2024, 7, 10)]) == 2
    assert len(df2[df2["rcept_dt"] == date(2024, 3, 1)]) == 1


def test_subrange_hit_filters_to_requested_window(tmp_path):
    """넓은 확정 구간을 캐시한 뒤 부분 구간 요청 → hit + 범위 내 항목만.

    백테스트 rolling window가 정확히 이 패턴: (corp, 구간)이 매 기준일마다
    조금씩 다른 부분 구간이다. 범위 밖 항목이 새면 look-ahead다.
    """
    calls: list[tuple] = []

    def fetcher(corp, start, end):
        calls.append((corp, start, end))
        return [_item("20240110"), _item("20240315"), _item("20240620")]

    src = _make_source(tmp_path, fetcher)
    src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 6, 30))
    df = src.get_disclosures(["005930"], date(2024, 2, 1), date(2024, 4, 30))
    assert len(calls) == 1  # 부분 구간은 재호출 없이 hit
    assert set(df["rcept_dt"]) == {date(2024, 3, 15)}


def test_adjacent_fetches_merge_into_single_interval(tmp_path):
    """붙어 있는 두 구간을 차례로 fetch하면 합친 구간 요청도 hit (interval 병합).

    KIS 메타와 동일 규약 — 분리 interval 합집합을 hit로 치면 gap이 빈
    슬라이스로 변질되므로, *겹침/1day 인접만* 병합한다.
    """
    calls: list[tuple] = []

    def fetcher(corp, start, end):
        calls.append((corp, start, end))
        return [_item(start.strftime("%Y%m%d"))]

    src = _make_source(tmp_path, fetcher)
    src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 3, 31))
    src.get_disclosures(["005930"], date(2024, 4, 1), date(2024, 6, 30))
    df = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 6, 30))
    assert len(calls) == 2  # 세 번째 요청은 병합된 단일 interval에 hit
    assert set(df["rcept_dt"]) == {date(2024, 1, 1), date(2024, 4, 1)}


def test_fully_unsettled_range_never_touches_disk(tmp_path):
    """전 구간이 미확정(오늘~)이면 캐시 무접촉 — 매번 live, 파일도 안 생긴다."""
    calls: list[tuple] = []

    def fetcher(corp, start, end):
        calls.append((corp, start, end))
        return [_item("20240710")]

    src = _make_source(tmp_path, fetcher)  # 지금=2024-07-10 → 확정 경계 07-09
    src.get_disclosures(["005930"], date(2024, 7, 10), date(2024, 7, 10))
    src.get_disclosures(["005930"], date(2024, 7, 10), date(2024, 7, 10))
    assert len(calls) == 2  # 캐시 hit 없음
    assert not (tmp_path / "dart_list_v1").exists()
