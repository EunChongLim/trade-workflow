"""DART corpCode.xml 파서 — stock_code↔corp_code 매핑 (6a).

corpCode.xml 레이아웃(라이브 실측 .scratch/dart-probe):
``<result><list><corp_code/><corp_name/><stock_code/><modify_date/></list>...</result>``.
stock_code가 있는(상장) 기업만 매핑하고 빈/공백(비상장)은 제외한다.
"""

from __future__ import annotations

from swing_trader.data_sources.dart import _corp_master


def _xml(*rows: tuple[str, str, str]) -> str:
    body = "".join(
        f"<list><corp_code>{c}</corp_code><corp_name>{n}</corp_name>"
        f"<stock_code>{s}</stock_code><modify_date>20240101</modify_date></list>"
        for c, n, s in rows
    )
    return f"<result>{body}</result>"


def test_parse_corp_codes_maps_stock_to_corp_listed_only():
    xml = _xml(
        ("00126380", "삼성전자", "005930"),
        ("00164779", "SK하이닉스", "000660"),
        ("00999999", "비상장기업", " "),  # stock_code 공백 → 제외
        ("00888888", "비상장2", ""),  # stock_code 빈 → 제외
    )
    m = _corp_master.parse_corp_codes(xml)
    assert m == {"005930": "00126380", "000660": "00164779"}


def test_build_corp_index_caches_per_day_and_refetches_next_day(tmp_path):
    calls = {"n": 0}

    def fake_dl() -> str:
        calls["n"] += 1
        return _xml(("00126380", "삼성전자", "005930"))

    day = {"v": "20260604"}
    idx = _corp_master.build_corp_index(
        tmp_path, download=fake_dl, today=lambda: day["v"]
    )
    assert idx == {"005930": "00126380"}
    n1 = calls["n"]
    # 같은 날 → 캐시 (재다운로드 0)
    _corp_master.build_corp_index(tmp_path, download=fake_dl, today=lambda: day["v"])
    assert calls["n"] == n1
    # 다음 날 → 재다운로드
    day["v"] = "20260605"
    _corp_master.build_corp_index(tmp_path, download=fake_dl, today=lambda: day["v"])
    assert calls["n"] > n1


def test_build_corp_index_stale_fallback_on_download_error(tmp_path):
    def good() -> str:
        return _xml(("00126380", "삼성전자", "005930"))

    _corp_master.build_corp_index(tmp_path, download=good, today=lambda: "20260604")

    def boom() -> str:
        raise RuntimeError("network down")

    # 다음 날 다운로드 실패 → 마지막 캐시(stale) 사용
    idx = _corp_master.build_corp_index(
        tmp_path, download=boom, today=lambda: "20260605"
    )
    assert idx == {"005930": "00126380"}
