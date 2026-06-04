"""DartDisclosureSource.get_disclosures — corp_code 매핑 + 주요사항보고서 조회 (6a).

corp 매핑(corpCode.xml)으로 종목→corp_code 변환 후, list.json(pblntf_ty=B)을
종목별로 조회해 공시 목록 DataFrame을 만든다. 라이브 HTTP는 test에서 주입으로 대체.
"""

from __future__ import annotations

from datetime import date

from swing_trader.data_sources.dart.source import DartDisclosureSource


def _corp_xml(*rows: tuple[str, str, str]) -> str:
    body = "".join(
        f"<list><corp_code>{c}</corp_code><corp_name>{n}</corp_name>"
        f"<stock_code>{s}</stock_code><modify_date>20240101</modify_date></list>"
        for c, n, s in rows
    )
    return f"<result>{body}</result>"


def test_get_disclosures_maps_ticker_to_corp_and_parses_rows(tmp_path):
    calls: list[tuple] = []

    def list_fetcher(corp_code, start, end):
        calls.append((corp_code, start, end))
        return [
            {
                "rcept_dt": "20240315",
                "report_nm": "주요사항보고서(유상증자결정)",
                "rcept_no": "20240315000123",
            },
            {
                "rcept_dt": "20240620",
                "report_nm": "주요사항보고서(자기주식취득결정)",
                "rcept_no": "20240620000456",
            },
        ]

    src = DartDisclosureSource(
        tmp_path,
        corp_loader=lambda: _corp_xml(("00126380", "삼성전자", "005930")),
        list_fetcher=list_fetcher,
    )
    df = src.get_disclosures(["005930"], date(2024, 1, 1), date(2024, 12, 31))

    assert calls == [("00126380", date(2024, 1, 1), date(2024, 12, 31))]
    assert list(df.columns) == ["ticker", "rcept_dt", "report_nm", "rcept_no"]
    assert set(df["ticker"]) == {"005930"}
    assert len(df) == 2
    assert df.iloc[0]["rcept_dt"] == date(2024, 3, 15)  # YYYYMMDD → date
    assert df.iloc[0]["report_nm"] == "주요사항보고서(유상증자결정)"


def test_get_disclosures_excludes_unmapped_ticker(tmp_path):
    src = DartDisclosureSource(
        tmp_path,
        corp_loader=lambda: _corp_xml(("00126380", "삼성전자", "005930")),
        list_fetcher=lambda c, s, e: [],
    )
    # 999999는 corp 매핑 없음 → 조회 안 하고 제외
    df = src.get_disclosures(["999999"], date(2024, 1, 1), date(2024, 12, 31))
    assert len(df) == 0


def test_get_disclosures_empty_tickers(tmp_path):
    src = DartDisclosureSource(
        tmp_path,
        corp_loader=lambda: _corp_xml(),
        list_fetcher=lambda c, s, e: [],
    )
    df = src.get_disclosures([], date(2024, 1, 1), date(2024, 12, 31))
    assert len(df) == 0
    assert list(df.columns) == ["ticker", "rcept_dt", "report_nm", "rcept_no"]
