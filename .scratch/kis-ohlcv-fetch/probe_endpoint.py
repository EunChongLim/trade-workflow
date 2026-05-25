"""KIS FHKST03010100 라이브 동작 검증 — 5 case로 응답 방향·row 측정.

목적: 코드 가정(`_fetch_ohlcv_paged`)이 실제 endpoint 동작과 일치하는지 확정.
- DATE_1·DATE_2 의미 (시작/종료)는 엑셀 스펙으로 확정.
- 응답 정렬 방향(forward vs backward)과 한 호출 최대치는 라이브로 확정.

각 case는 첫 호출 단발만 — 페이지네이션 동작은 코드가 아니라 endpoint 자체.
"""

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))
load_dotenv(ROOT / "backend" / ".env", override=False)

from swing_trader.data_sources.kis.source import KisDataSource  # noqa: E402

# 기존 token 재사용 — cache_dir은 backend/.cache
ds = KisDataSource.from_env(ROOT / "backend" / ".cache")
client = ds.client

PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
TR = "FHKST03010100"
TICKER = "005930"


def probe(label: str, date_1: str, date_2: str) -> None:
    body = client.get(
        PATH,
        TR,
        {
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_INPUT_ISCD": TICKER,
            "FID_INPUT_DATE_1": date_1,
            "FID_INPUT_DATE_2": date_2,
            "FID_PERIOD_DIV_CODE": "D",
            "FID_ORG_ADJ_PRC": "0",
        },
    )
    out2 = [r for r in (body.get("output2") or []) if r.get("stck_bsop_date")]
    n = len(out2)
    if n == 0:
        print(f"[{label}] DATE_1={date_1} DATE_2={date_2} -> rows=0 (EMPTY)")
        return
    dates = [r["stck_bsop_date"] for r in out2]
    first = dates[0]   # response array 첫 행
    last = dates[-1]   # response array 마지막 행
    earliest = min(dates)
    latest = max(dates)
    direction = "BACKWARD (first=latest)" if first == latest else (
        "FORWARD (first=earliest)" if first == earliest else "MIXED"
    )
    print(
        f"[{label}] DATE_1={date_1} DATE_2={date_2} -> rows={n}  "
        f"first_in_array={first} last_in_array={last}  "
        f"earliest={earliest} latest={latest}  {direction}"
    )


# Case 1: 짧은 range (~21영업일, 엑셀 예시 그대로)
probe("C1 short range", "20220411", "20220509")

# Case 2: 정확히 ~100영업일 사이
probe("C2 ~100bd range", "20250101", "20250602")

# Case 3: 매우 긴 range (9년) — 페이지네이션 함정 확인
probe("C3 9y range", "20170821", "20260523")

# Case 4: 과거 short (~62영업일)
probe("C4 past short", "20200101", "20200401")

# Case 5: 과거 long (~990영업일, 3년)
probe("C5 past 3y", "20200101", "20231231")
