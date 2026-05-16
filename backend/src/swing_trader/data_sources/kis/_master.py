"""KIS 종목 마스터 파일(.mst) — 전체 종목/이름/KOSPI200 (ADR 0004).

KIS REST에는 "전체 상장 종목" 엔드포인트가 없어(닭-달걀) 공식 배포
마스터 파일을 1회 다운로드·파싱한다. ``.cache/`` 1일 캐시 + 다운로드
실패 시 마지막 캐시(stale) 사용. 레이아웃은 KIS 공개 레시피 기준:
part1 단축코드=row[0:9], 한글명=row[21:len-part2]; KOSPI part2 228자,
KOSDAQ 222자. KOSPI200 = KOSPI part2 offset 18 이 "0"/"" 아니면 편입.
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
# 그룹코드2+시총규모1+업종대4+중4+소4+제조1+저유동1+지배구조1 = 18
_KOSPI200_OFFSET = 18
_MASTER_URL = (
    "https://new.real.download.dws.co.kr/common/master/{name}_code.mst.zip"
)
_CACHE_NAME = "kis_master.json"


@dataclass(frozen=True)
class MasterRow:
    ticker: str
    name: str
    market: str  # "KOSPI" | "KOSDAQ"
    is_kospi200: bool
    group_code: str  # 증권그룹: "ST"=주권(보통주/우선주), "EF"=ETF, "EN"=ETN ...


def parse_master_lines(lines: Iterable[str], market: str) -> list[MasterRow]:
    # KIS 공개 레시피: part2=row[-N:], part1=나머지. part1[0:9]=단축코드,
    # part1[21:]=한글명. part2[0:2]=그룹코드(인덱스0,폭2),
    # part2[18:19]=KOSPI200섹터업종(인덱스8; 회원이면 "0"/"" 아님).
    part2_len = KOSPI_PART2_LEN if market == "KOSPI" else KOSDAQ_PART2_LEN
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
        is200 = market == "KOSPI" and part2[
            _KOSPI200_OFFSET : _KOSPI200_OFFSET + 1
        ].strip() not in ("", "0")
        rows.append(MasterRow(ticker, name, market, is200, group_code))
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
            MasterRow(r[0], r[1], r[2], bool(r[3]), r[4]) for r in raw["rows"]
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
                    [r.ticker, r.name, r.market, r.is_kospi200, r.group_code]
                    for r in rows
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
