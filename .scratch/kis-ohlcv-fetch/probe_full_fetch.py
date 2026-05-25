"""KIS source._fetch_ohlcv_paged 페이지네이션 trace — 임시 캐시 디렉토리에서.

가설: KIS endpoint는 정상이고, 페이지네이션 코드도 정상이며, cache 메타 *합집합*
정책만이 root cause.

검증: 005930 2017-08~2018-01 호출 + 2024-08~2026-05 호출 *순차*로 실행해서 cache
상태(parquet rows, meta) 측정. 옛 prod cache와 동일 패턴이면 가설 확정.
"""

import sys
import shutil
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))
load_dotenv(ROOT / "backend" / ".env", override=False)

from swing_trader.data_sources.cached import CachedDataSource  # noqa: E402
from swing_trader.data_sources.kis.source import KisDataSource  # noqa: E402

# 임시 캐시 디렉토리 (token만 prod에서 재사용)
tmp_cache = ROOT / ".scratch" / "kis-ohlcv-fetch" / "_probe_cache"
if tmp_cache.exists():
    shutil.rmtree(tmp_cache)
tmp_cache.mkdir(parents=True)

# token + master는 prod cache 재사용 (env 키 그대로지만 cache_dir만 임시)
# from_env가 cache_dir에 토큰 저장하므로 prod 토큰 복사
prod_token = ROOT / "backend" / ".cache" / "kis_token.json"
if prod_token.exists():
    shutil.copy(prod_token, tmp_cache / "kis_token.json")
prod_master = ROOT / "backend" / ".cache" / "kis_master_v5.json"
if prod_master.exists():
    shutil.copy(prod_master, tmp_cache / "kis_master_v5.json")

base = KisDataSource.from_env(tmp_cache)
ds = CachedDataSource(base, tmp_cache)

import json
import pandas as pd

def dump_cache(ticker: str, label: str) -> None:
    p = tmp_cache / "ohlcv" / f"{ticker}.parquet"
    m = tmp_cache / "ohlcv" / f"{ticker}.meta.json"
    if not p.exists():
        print(f"[{label}] {ticker}: NO parquet")
        return
    df = pd.read_parquet(p)
    df["date"] = pd.to_datetime(df["date"])
    meta = json.loads(m.read_text()) if m.exists() else {}
    by_year = df.groupby(df.date.dt.year).size().to_dict()
    print(
        f"[{label}] {ticker}: rows={len(df)}  "
        f"data=[{df.date.min().date()}..{df.date.max().date()}]  "
        f"by_year={by_year}  meta={meta}"
    )


print("=== Call A: 옛 시점 short range (2017-08-21 ~ 2018-01-02) ===")
df_a = ds.get_ohlcv(["005930"], date(2017, 8, 21), date(2018, 1, 2))
print(f"returned rows = {len(df_a)}")
dump_cache("005930", "after A")

print()
print("=== Call B: 최근 long range (2024-08-01 ~ 2026-05-23) ===")
df_b = ds.get_ohlcv(["005930"], date(2024, 8, 1), date(2026, 5, 23))
print(f"returned rows = {len(df_b)}")
dump_cache("005930", "after B")

print()
print("=== Call C: gap 시점 hit 시도 (2020-04-30 ~ 2020-06-15) ===")
df_c = ds.get_ohlcv(["005930"], date(2020, 4, 30), date(2020, 6, 15))
print(f"returned rows = {len(df_c)}  -- 빈 결과면 cache poisoning 재현 성공")
dump_cache("005930", "after C")
