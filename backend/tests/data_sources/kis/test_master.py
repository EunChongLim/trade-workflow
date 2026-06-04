"""KIS 종목 마스터(.mst) 파서 + 다운로드/캐시/stale 폴백 (ADR 0004).

part1: 단축코드=row[0:9], 한글명=row[21:len-PART2]. KOSPI part2 228 /
KOSDAQ 222. part2[0:2]=증권그룹코드.
"""

from __future__ import annotations

from datetime import date

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis import _master


def _kospi_line(
    code: str,
    name: str,
    group: str = "S",
    size: str = "0",
    big: str = "0000",
    mid: str = "0000",
    listing: str = "        ",
    shares: str = "0",
) -> str:
    # part1: code(0:9) + 표준코드(9:21) + name(21:) ; part2: 228자.
    # part2[0:2]=그룹코드, part2[3]=시총규모, part2[4:8]=지수업종 대분류,
    # part2[8:12]=지수업종 중분류, part2[106:114]=상장일자(YYYYMMDD),
    # part2[114:129]=상장주수(천 단위).
    part1 = code.ljust(9) + "X" * 12 + name
    part2 = list(" " * 228)
    part2[0:2] = list(group.ljust(2))
    part2[3] = size
    part2[4:8] = list(big.ljust(4))
    part2[8:12] = list(mid.ljust(4))
    part2[106:114] = list(listing.ljust(8))
    part2[114:129] = list(shares.rjust(15, "0"))
    return part1 + "".join(part2)


def _kosdaq_line(
    code: str,
    name: str,
    group: str = "S",
    listing: str = "        ",
    shares: str = "0",
) -> str:
    # part2[101:109]=상장일자, part2[109:124]=상장주수(천 단위)
    part2 = list(" " * 222)
    part2[0:2] = list(group.ljust(2))
    part2[101:109] = list(listing.ljust(8))
    part2[109:124] = list(shares.rjust(15, "0"))
    return code.ljust(9) + "X" * 12 + name + "".join(part2)


def test_parse_kospi_part1_and_group():
    lines = [
        _kospi_line("005930", "삼성전자", group="S"),
        _kospi_line("123450", "어떤종목", group="S"),
        _kospi_line("069500", "KODEX200", group="E"),  # ETF
    ]
    rows = _master.parse_master_lines(lines, "KOSPI")
    assert [(r.ticker, r.name, r.market, r.group_code) for r in rows] == [
        ("005930", "삼성전자", "KOSPI", "S"),
        ("123450", "어떤종목", "KOSPI", "S"),
        ("069500", "KODEX200", "KOSPI", "E"),
    ]


def test_parse_kospi_cap_size_code_mapped():
    # part2[3]: 1→large, 2→mid, 3→small, 그 외(0/공백)→"" (미분류)
    lines = [
        _kospi_line("005930", "삼성전자", size="1"),
        _kospi_line("000020", "동화약품", size="3"),
        _kospi_line("100000", "중형주", size="2"),
        _kospi_line("001525", "미분류주", size="0"),
    ]
    rows = _master.parse_master_lines(lines, "KOSPI")
    assert {r.ticker: r.cap_size for r in rows} == {
        "005930": "large",
        "000020": "small",
        "100000": "mid",
        "001525": "",
    }


def test_parse_kospi_industry_mid_with_big_fallback():
    # 종목 업종 = 중분류(part2[8:12])≠0000이면 중분류, else 대분류(part2[4:8]).
    # = KRX 업종지수 코드 (probe 실측: 0013 전기전자·0008 화학·0021 금융).
    lines = [
        _kospi_line("005930", "삼성전자", big="0027", mid="0013"),  # 제조→전기전자
        _kospi_line("051910", "LG화학", big="0027", mid="0008"),  # 제조→화학
        _kospi_line("105560", "KB금융", big="0021", mid="0000"),  # 금융→대분류 폴백
    ]
    rows = _master.parse_master_lines(lines, "KOSPI")
    by = {r.ticker: r.industry_code for r in rows}
    assert by["005930"] == "0013"
    assert by["051910"] == "0008"
    assert by["105560"] == "0021"


def test_parse_kospi_industry_blank_when_unclassified():
    # 대·중분류 모두 0000(미분류) → industry_code "" (섹터 필터 보수적 탈락)
    rows = _master.parse_master_lines(
        [_kospi_line("099999", "미분류", big="0000", mid="0000")], "KOSPI"
    )
    assert rows[0].industry_code == ""


def test_parse_kosdaq_industry_blank_first_phase():
    # KOSDAQ 업종 오프셋은 미검증(1차 KOSPI 단독) → industry_code "" (후속 슬라이스)
    rows = _master.parse_master_lines(
        [_kosdaq_line("035720", "카카오")], "KOSDAQ"
    )
    assert rows[0].industry_code == ""


def test_cache_roundtrip_preserves_industry_code(tmp_path):
    def dl(market):
        return (
            [_kospi_line("005930", "삼성전자", big="0027", mid="0013")]
            if market == "KOSPI"
            else []
        )

    _master.build_master_index(tmp_path, download=dl, today=lambda: "20260604")

    def boom(market):
        raise AssertionError("should read from cache")

    idx = _master.build_master_index(
        tmp_path, download=boom, today=lambda: "20260604"
    )
    by = {r.ticker: r.industry_code for r in idx}
    assert by["005930"] == "0013"


def test_parse_kosdaq_part1_group():
    rows = _master.parse_master_lines(
        [_kosdaq_line("035720", "카카오", group="S")], "KOSDAQ"
    )
    assert (rows[0].ticker, rows[0].name, rows[0].market, rows[0].group_code) == (
        "035720", "카카오", "KOSDAQ", "S"
    )


def test_build_index_caches_per_day_and_refetches_next_day(tmp_path):
    calls = {"n": 0}

    def fake_dl(market: str) -> list[str]:
        calls["n"] += 1
        return (
            [_kospi_line("005930", "삼성전자")]
            if market == "KOSPI"
            else [_kosdaq_line("035720", "카카오")]
        )

    day = {"v": "20260516"}
    idx = _master.build_master_index(
        tmp_path, download=fake_dl, today=lambda: day["v"]
    )
    assert {r.ticker for r in idx} == {"005930", "035720"}
    n1 = calls["n"]
    # 같은 날 → 캐시 (재다운로드 0)
    _master.build_master_index(tmp_path, download=fake_dl, today=lambda: day["v"])
    assert calls["n"] == n1
    # 다음 날 → 재다운로드
    day["v"] = "20260517"
    _master.build_master_index(tmp_path, download=fake_dl, today=lambda: day["v"])
    assert calls["n"] > n1


def test_cache_roundtrip_preserves_cap_size(tmp_path):
    # v3 스키마: build→JSON 캐시→재읽기 시 cap_size 보존
    def dl(market):
        return (
            [_kospi_line("005930", "삼성전자", size="1")]
            if market == "KOSPI"
            else []
        )

    _master.build_master_index(tmp_path, download=dl, today=lambda: "20260517")

    def boom(market):  # 2회차는 캐시 hit 강제 (다운로드 호출 시 실패)
        raise AssertionError("should read from cache, not re-download")

    idx = _master.build_master_index(
        tmp_path, download=boom, today=lambda: "20260517"
    )
    by = {r.ticker: r for r in idx}
    assert by["005930"].cap_size == "large"


def test_parse_kospi_listing_date_at_offset_106():
    rows = _master.parse_master_lines(
        [
            _kospi_line("005930", "삼성전자", listing="19750611"),
            _kospi_line("000660", "SK하이닉스", listing="19961226"),
        ],
        "KOSPI",
    )
    by = {r.ticker: r.listing_date for r in rows}
    assert by["005930"] == date(1975, 6, 11)
    assert by["000660"] == date(1996, 12, 26)


def test_parse_kosdaq_listing_date_at_offset_101():
    rows = _master.parse_master_lines(
        [_kosdaq_line("247540", "에코프로비엠", listing="20190305")],
        "KOSDAQ",
    )
    assert rows[0].listing_date == date(2019, 3, 5)


def test_parse_listing_date_invalid_yields_none():
    rows = _master.parse_master_lines(
        [
            _kospi_line("AAAAA", "공백", listing="        "),
            _kospi_line("BBBBB", "비숫자", listing="ABCDEFGH"),
            _kospi_line("CCCCC", "잘못된날짜", listing="20251301"),  # 13월
        ],
        "KOSPI",
    )
    by = {r.ticker: r.listing_date for r in rows}
    assert by["AAAAA"] is None
    assert by["BBBBB"] is None
    assert by["CCCCC"] is None


def test_cache_roundtrip_preserves_listing_date(tmp_path):
    def dl(market):
        return (
            [
                _kospi_line("005930", "삼성전자", listing="19750611"),
                _kospi_line("AAAAA", "상장일미상", listing="        "),
            ]
            if market == "KOSPI"
            else []
        )

    _master.build_master_index(tmp_path, download=dl, today=lambda: "20260520")

    def boom(market):
        raise AssertionError("should read from cache")

    idx = _master.build_master_index(
        tmp_path, download=boom, today=lambda: "20260520"
    )
    by = {r.ticker: r.listing_date for r in idx}
    assert by["005930"] == date(1975, 6, 11)
    assert by["AAAAA"] is None


def test_build_index_stale_fallback_on_download_error(tmp_path):
    ok = [_kospi_line("005930", "삼성전자")]

    def good(market):
        return ok if market == "KOSPI" else []

    _master.build_master_index(
        tmp_path, download=good, today=lambda: "20260516"
    )

    def boom(market):
        raise RuntimeError("network down")

    # 다음 날 다운로드 실패 → 마지막 캐시(stale) 사용
    idx = _master.build_master_index(
        tmp_path, download=boom, today=lambda: "20260517"
    )
    assert {r.ticker for r in idx} == {"005930"}


def test_build_index_error_when_no_cache_and_download_fails(tmp_path):
    def boom(market):
        raise RuntimeError("down")

    try:
        _master.build_master_index(
            tmp_path, download=boom, today=lambda: "20260516"
        )
        raised = False
    except DataSourceError:
        raised = True
    assert raised


def test_parse_kospi_listed_shares_thousands_unit_at_offset_114():
    # .mst 상장주수 필드는 천(千) 단위 → listed_shares는 실제 주식수(필드 × 1000)
    rows = _master.parse_master_lines(
        [
            _kospi_line("005930", "삼성전자", shares="5846278"),
            _kospi_line("000660", "SK하이닉스", shares="712702"),
        ],
        "KOSPI",
    )
    by = {r.ticker: r.listed_shares for r in rows}
    assert by["005930"] == 5_846_278_000
    assert by["000660"] == 712_702_000


def test_parse_kosdaq_listed_shares_thousands_unit_at_offset_109():
    rows = _master.parse_master_lines(
        [_kosdaq_line("247540", "에코프로비엠", shares="97830")],
        "KOSDAQ",
    )
    assert rows[0].listed_shares == 97_830_000


def test_parse_listed_shares_blank_or_zero_yields_none():
    rows = _master.parse_master_lines(
        [_kospi_line("AAAAA", "상장주수미상", shares="0")],
        "KOSPI",
    )
    assert rows[0].listed_shares is None


def test_cache_roundtrip_preserves_listed_shares(tmp_path):
    def dl(market):
        return (
            [_kospi_line("005930", "삼성전자", shares="5846278")]
            if market == "KOSPI"
            else []
        )

    _master.build_master_index(tmp_path, download=dl, today=lambda: "20260522")

    def boom(market):
        raise AssertionError("should read from cache")

    idx = _master.build_master_index(
        tmp_path, download=boom, today=lambda: "20260522"
    )
    by = {r.ticker: r.listed_shares for r in idx}
    assert by["005930"] == 5_846_278_000
