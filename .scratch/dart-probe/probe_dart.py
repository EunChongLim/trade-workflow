"""6a 선행 조사 — DART open API corpCode.xml(매핑) + list.json(주요사항보고서 B) 실측.

.env의 DART_API_KEY 로드(값 미출력). 삼성전자 등 corp_code 매핑 + 최근 주요사항
보고서(pblntf_ty=B) 목록 스키마 확인. 키 노출 금지 — corp_code·공시만 출력.
"""

import io
import os
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / "backend" / ".env")
key = os.environ.get("DART_API_KEY", "")
if not key:
    raise SystemExit("DART_API_KEY 미설정 — backend/.env 확인")

# 1) corpCode.xml — stock_code↔corp_code 매핑 (ZIP)
r = requests.get(
    "https://opendart.fss.or.kr/api/corpCode.xml",
    params={"crtfc_key": key},
    timeout=120,
)
r.raise_for_status()
zf = zipfile.ZipFile(io.BytesIO(r.content))
xml = zf.read(zf.namelist()[0]).decode("utf-8")
root = ET.fromstring(xml)
items = root.findall("list")
listed = [it for it in items if (it.findtext("stock_code") or "").strip()]
print(f"corpCode.xml: {len(items)} 기업 / stock_code 보유(상장) {len(listed)}")

samples = {"005930": None, "000660": None, "035420": None}
for it in items:
    sc = (it.findtext("stock_code") or "").strip()
    if sc in samples:
        samples[sc] = (it.findtext("corp_code"), it.findtext("corp_name"))
for sc, v in samples.items():
    print(f"  {sc} → corp_code={v[0] if v else None} ({v[1] if v else '?'})")

# 2) list.json — 삼성전자 주요사항보고서(B), 2024년
corp = samples["005930"][0] if samples["005930"] else None
r2 = requests.get(
    "https://opendart.fss.or.kr/api/list.json",
    params={
        "crtfc_key": key,
        "corp_code": corp,
        "bgn_de": "20240101",
        "end_de": "20241231",
        "pblntf_ty": "B",
        "page_count": 10,
    },
    timeout=60,
)
data = r2.json()
print(
    f"\nlist.json status={data.get('status')} ({data.get('message')}) "
    f"total={data.get('total_count')}"
)
for d in data.get("list", [])[:6]:
    print(
        f"  rcept_dt={d.get('rcept_dt')} | {d.get('report_nm')} "
        f"| rcept_no={d.get('rcept_no')} | corp_cls={d.get('corp_cls')}"
    )
