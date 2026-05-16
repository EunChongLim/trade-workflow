"""KIS 종목 마스터(.mst) 파서 + 다운로드/캐시/stale 폴백 (ADR 0004).

part1: 단축코드=row[0:9], 한글명=row[21:len-PART2]. KOSPI part2 228 /
KOSDAQ 222. KOSPI200 = KOSPI part2 offset 18(그룹코드2+시총규모1+업종대4+
중4+소4+제조1+저유동1+지배구조1) 가 "0"/"" 아니면 편입.
"""

from __future__ import annotations

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis import _master


def _kospi_line(code: str, name: str, kospi200: str, group: str = "S") -> str:
    # part1: code(0:9) + 표준코드(9:21) + name(21:) ; part2: 228자.
    # part2[0:2]=그룹코드, part2[18]=KOSPI200섹터업종
    part1 = code.ljust(9) + "X" * 12 + name
    part2 = list("0" * 228)
    part2[0:2] = list(group.ljust(2))
    part2[18] = kospi200
    return part1 + "".join(part2)


def _kosdaq_line(code: str, name: str, group: str = "S") -> str:
    part2 = list("0" * 222)
    part2[0:2] = list(group.ljust(2))
    return code.ljust(9) + "X" * 12 + name + "".join(part2)


def test_parse_kospi_part1_group_and_kospi200_flag():
    lines = [
        _kospi_line("005930", "삼성전자", "1", group="S"),
        _kospi_line("123450", "어떤종목", "0", group="S"),
        _kospi_line("069500", "KODEX200", "0", group="E"),  # ETF
    ]
    rows = _master.parse_master_lines(lines, "KOSPI")
    assert [(r.ticker, r.name, r.market, r.group_code) for r in rows] == [
        ("005930", "삼성전자", "KOSPI", "S"),
        ("123450", "어떤종목", "KOSPI", "S"),
        ("069500", "KODEX200", "KOSPI", "E"),
    ]
    assert rows[0].is_kospi200 is True
    assert rows[1].is_kospi200 is False
    assert rows[2].is_kospi200 is False


def test_parse_kosdaq_part1_group():
    rows = _master.parse_master_lines(
        [_kosdaq_line("035720", "카카오", group="S")], "KOSDAQ"
    )
    assert (rows[0].ticker, rows[0].name, rows[0].market, rows[0].group_code) == (
        "035720", "카카오", "KOSDAQ", "S"
    )
    assert rows[0].is_kospi200 is False


def test_build_index_caches_per_day_and_refetches_next_day(tmp_path):
    calls = {"n": 0}

    def fake_dl(market: str) -> list[str]:
        calls["n"] += 1
        return (
            [_kospi_line("005930", "삼성전자", "1")]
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


def test_build_index_stale_fallback_on_download_error(tmp_path):
    ok = [_kospi_line("005930", "삼성전자", "1")]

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
