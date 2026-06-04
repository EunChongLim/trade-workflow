"""KIS 종목 마스터 파일(.mst) — 전체 종목/이름 (ADR 0004).

KIS REST에는 "전체 상장 종목" 엔드포인트가 없어(닭-달걀) 공식 배포
마스터 파일을 1회 다운로드·파싱한다. ``.cache/`` 1일 캐시 + 다운로드
실패 시 마지막 캐시(stale) 사용. 레이아웃은 KIS 공개 레시피 기준:
part1 단축코드=row[0:9], 한글명=row[21:len-part2]; KOSPI part2 228자,
KOSDAQ 222자.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import requests

from ..errors import DataSourceError

KOSPI_PART2_LEN = 228
KOSDAQ_PART2_LEN = 222
_MASTER_URL = (
    "https://new.real.download.dws.co.kr/common/master/{name}_code.mst.zip"
)
# v6: 2026-06-04 — .mst 내장 지수업종 분류(industry_code) 필드 추가. 옛 7-튜플
# 캐시를 무시하고 8-튜플로 재다운로드. 섹터 추세 필터(⑤)가 종목→업종지수 매핑에
# 쓴다 (.scratch/sector-industry probe 실측).
# v5: 2026-05-22 — .mst 내장 상장주수(listed_shares) 필드 추가.
# v4: 2026-05-20 — .mst 내장 상장일자(listing_date) 필드 추가.
_CACHE_NAME = "kis_master_v6.json"

# part2[3] 시총규모 코드 → KRX 분류 (KOSPI 실측: 1대형/2중형/3소형,
# 0·공백=미분류). KOSDAQ도 동일 오프셋 가정.
_CAP_SIZE = {"1": "large", "2": "mid", "3": "small"}

# 상장일자 오프셋 — KIS 공식 GitHub 레시피의 field_specs 누적값(KOSPI 105 /
# KOSDAQ 100)에서 +1 위치가 실측 8자리 YYYYMMDD. 레시피의 pd.read_fwf는
# leading 0 stripping으로 7자리만 보여줘 어긋남을 숨기지만, raw part2 슬라이스
# 기준으로는 아래 오프셋이 정확하다 (4354 종목 전수 검증, 누락 0건).
_LISTING_OFFSET = {"KOSPI": 106, "KOSDAQ": 101}

# 상장주수 오프셋 — 검증된 상장일자(폭 8) 필드 바로 직후. .mst 값은 천(千)
# 단위라 파싱 시 ×1000한다 (KOSPI 레시피 컬럼명은 무표기지만 실측상 천 단위).
_LISTED_SHARES_OFFSET = {"KOSPI": 114, "KOSDAQ": 109}
_LISTED_SHARES_WIDTH = 15


@dataclass(frozen=True)
class MasterRow:
    ticker: str
    name: str
    market: str  # "KOSPI" | "KOSDAQ"
    group_code: str  # 증권그룹: "ST"=주권(보통주/우선주), "EF"=ETF, "EN"=ETN ...
    cap_size: str  # KRX 시총규모: "large"|"mid"|"small"|"" (미분류)
    listing_date: date | None  # 상장일자. 파싱 불가 시 None (보수적 탈락 의도).
    listed_shares: int | None  # 발행주식수(실제 주식수, .mst 천 단위×1000). 불가 시 None.
    industry_code: str  # KRX 업종지수 코드(KOSPI 중분류 폴백 대분류; KOSDAQ "" 1차). 미분류 "".


def _parse_listing(raw: str) -> date | None:
    s = raw.strip()
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


def _parse_shares(raw: str) -> int | None:
    """.mst 상장주수 필드(천 단위)를 실제 발행주식수로 환산. 빈·비숫자·0은 None."""
    s = raw.strip()
    if not s or not s.isdigit():
        return None
    shares = int(s) * 1000
    return shares if shares > 0 else None


def _parse_industry(part2: str, market: str) -> str:
    """KIS 지수업종 분류 → 종목 업종 코드(=KRX 업종지수 코드).

    제조업 종목은 중분류(part2[8:12])가 세부 업종(전기전자 0013·화학 0008 등),
    비제조는 대분류(part2[4:8])에 직접(금융 0021·전기가스 0017 등, 중분류 0000) —
    중분류≠0000이면 중분류, 아니면 대분류. 둘 다 0000(미분류)이면 "". 이 코드는
    ``get_index_ohlcv``에 넣는 업종지수 코드와 동일 체계라 바로 조회 가능
    (.scratch/sector-industry probe 실측). KOSDAQ 오프셋은 미검증이라 1차는
    KOSPI만 파싱(KOSDAQ ""; 1차 KOSPI 단독, 후속 슬라이스).
    """
    if market != "KOSPI":
        return ""
    big = part2[4:8].strip()
    mid = part2[8:12].strip()
    code = mid if (mid and mid != "0000") else big
    return code if (code and code != "0000") else ""


def parse_master_lines(lines: Iterable[str], market: str) -> list[MasterRow]:
    # KIS 공개 레시피: part2=row[-N:], part1=나머지. part1[0:9]=단축코드,
    # part1[21:]=한글명. part2[0:2]=그룹코드, part2[3]=시총규모,
    # part2[OFF:OFF+8]=상장일자, part2[SH:SH+15]=상장주수(천 단위).
    part2_len = KOSPI_PART2_LEN if market == "KOSPI" else KOSDAQ_PART2_LEN
    listing_off = _LISTING_OFFSET[market]
    shares_off = _LISTED_SHARES_OFFSET[market]
    rows: list[MasterRow] = []
    for raw in lines:
        row = raw.rstrip("\r\n")
        if len(row) <= part2_len:
            continue
        rf1 = row[: len(row) - part2_len]
        ticker = rf1[0:9].strip()
        name = rf1[21:].strip()
        if not ticker:
            continue
        part2 = row[len(row) - part2_len :]
        group_code = part2[0:2].strip()
        cap_size = _CAP_SIZE.get(part2[3:4].strip(), "")
        industry_code = _parse_industry(part2, market)
        listing_date = _parse_listing(part2[listing_off : listing_off + 8])
        listed_shares = _parse_shares(
            part2[shares_off : shares_off + _LISTED_SHARES_WIDTH]
        )
        rows.append(
            MasterRow(
                ticker,
                name,
                market,
                group_code,
                cap_size,
                listing_date,
                listed_shares,
                industry_code,
            )
        )
    return rows


def _download_master(market: str) -> list[str]:
    name = "kospi" if market == "KOSPI" else "kosdaq"
    resp = requests.get(_MASTER_URL.format(name=name))
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} for {name}_code.mst.zip")
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        member = next(n for n in zf.namelist() if n.endswith(".mst"))
        data = zf.read(member)
    # 고정폭(문자) 포맷이라 errors="ignore"는 바이트 drop으로 오프셋이
    # 밀린다 — KIS 공식 .mst는 유효 cp949이므로 strict 디코드.
    return data.decode("cp949").splitlines()


def build_master_index(
    cache_dir: Path,
    *,
    download: Callable[[str], list[str]] | None = None,
    today: Callable[[], str] | None = None,
) -> list[MasterRow]:
    dl = download if download is not None else _download_master
    now = today() if today is not None else date.today().strftime("%Y%m%d")
    cache_path = Path(cache_dir) / _CACHE_NAME

    cached = _read_cache(cache_path)
    if cached is not None and cached[0] == now:
        return cached[1]

    try:
        rows: list[MasterRow] = []
        rows += parse_master_lines(dl("KOSPI"), "KOSPI")
        rows += parse_master_lines(dl("KOSDAQ"), "KOSDAQ")
    except Exception as e:
        if cached is not None:
            return cached[1]  # stale 폴백 (네트워크 일시 장애)
        raise DataSourceError(
            source="kis", query="stock master file", cause=e
        ) from e

    _write_cache(cache_path, now, rows)
    return rows


def _read_cache(path: Path) -> tuple[str, list[MasterRow]] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = [
            MasterRow(
                r[0],
                r[1],
                r[2],
                r[3],
                r[4],
                date.fromisoformat(r[5]) if r[5] else None,
                r[6],
                r[7] if len(r) > 7 else "",
            )
            for r in raw["rows"]
        ]
        return str(raw["date"]), rows
    except (ValueError, KeyError, OSError, IndexError):
        return None


def _write_cache(path: Path, day: str, rows: list[MasterRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "date": day,
                "rows": [
                    [
                        r.ticker,
                        r.name,
                        r.market,
                        r.group_code,
                        r.cap_size,
                        r.listing_date.isoformat() if r.listing_date else "",
                        r.listed_shares,
                        r.industry_code,
                    ]
                    for r in rows
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
