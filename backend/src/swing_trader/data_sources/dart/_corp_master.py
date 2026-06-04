"""DART corpCode.xml — stock_code↔corp_code 매핑 (6a).

DART list.json 등 공시 API는 corp_code(8자리 고유)로 조회하나 종목은 단축코드
(6자리)다. open DART corpCode.xml(전체 기업 ZIP, 키 필요)을 1회 다운로드·파싱해
매핑한다. ``.cache`` 1일 캐시 + 다운로드 실패 시 마지막 캐시(stale). KIS ``.mst``
종목 마스터와 동형 패턴 (ADR 0004 — DART는 KIS와 별개 소스).
"""

from __future__ import annotations

import io
import json
import os
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path

import requests

from ..errors import DataSourceError

_CORP_CODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
_CACHE_NAME = "dart_corp_code_v1.json"


def parse_corp_codes(xml: str) -> dict[str, str]:
    """corpCode.xml → ``{stock_code: corp_code}``. 상장(stock_code 있는)만, 비상장 제외."""
    root = ET.fromstring(xml)
    mapping: dict[str, str] = {}
    for item in root.findall("list"):
        stock = (item.findtext("stock_code") or "").strip()
        corp = (item.findtext("corp_code") or "").strip()
        if stock and corp:
            mapping[stock] = corp
    return mapping


def _download_corp_codes() -> str:
    key = os.environ.get("DART_API_KEY", "")
    if not key:
        raise DataSourceError(
            source="dart",
            query="corpCode.xml",
            cause=RuntimeError("DART_API_KEY 미설정 — backend/.env 확인"),
        )
    resp = requests.get(_CORP_CODE_URL, params={"crtfc_key": key}, timeout=120)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} for corpCode.xml")
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        member = next(n for n in zf.namelist() if n.endswith(".xml"))
        return zf.read(member).decode("utf-8")


def build_corp_index(
    cache_dir: Path,
    *,
    download: Callable[[], str] | None = None,
    today: Callable[[], str] | None = None,
) -> dict[str, str]:
    dl = download if download is not None else _download_corp_codes
    now = today() if today is not None else date.today().strftime("%Y%m%d")
    cache_path = Path(cache_dir) / _CACHE_NAME

    cached = _read_cache(cache_path)
    if cached is not None and cached[0] == now:
        return cached[1]

    try:
        mapping = parse_corp_codes(dl())
    except Exception as e:
        if cached is not None:
            return cached[1]  # stale 폴백 (네트워크 일시 장애)
        raise DataSourceError(source="dart", query="corpCode.xml", cause=e) from e

    _write_cache(cache_path, now, mapping)
    return mapping


def _read_cache(path: Path) -> tuple[str, dict[str, str]] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return str(raw["date"]), dict(raw["map"])
    except (ValueError, KeyError, OSError):
        return None


def _write_cache(path: Path, day: str, mapping: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"date": day, "map": mapping}, ensure_ascii=False),
        encoding="utf-8",
    )
