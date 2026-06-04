"""섹터 선행 조사 — KIS .mst 업종 분류 오프셋 + 분포 실측 (공개 URL, 인증 불필요).

part2[4:8]=대분류, [8:12]=중분류(=KRX 업종지수 코드), [12:16]=소분류 가설 검증.
중분류가 KRX 업종지수(0013 전기전자·0008 화학 등)와 일치하면 get_index_ohlcv로 바로 조회.
"""

import io
import zipfile
from collections import Counter

import requests

URL = "https://new.real.download.dws.co.kr/common/master/kospi_code.mst.zip"
PART2 = 228

r = requests.get(URL, timeout=60)
r.raise_for_status()
zf = zipfile.ZipFile(io.BytesIO(r.content))
member = next(n for n in zf.namelist() if n.endswith(".mst"))
data = zf.read(member).decode("cp949").splitlines()

samples = {
    "005930": "삼성전자/전기전자(KRX0013)",
    "051910": "LG화학/화학(KRX0008)",
    "005490": "POSCO/철강금속(KRX0011)",
    "105560": "KB금융/금융업(KRX0021)",
    "035420": "NAVER/서비스업",
    "005380": "현대차/운수장비(KRX0015)",
    "015760": "한국전력/전기가스(KRX0017)",
}
print("== 샘플: 대[4:8] 중[8:12] 소[12:16] ==")
for line in data:
    tk = line[:9].strip()
    if tk in samples:
        p2 = line[len(line) - PART2 :]
        print(f"{tk} {samples[tk]:26} 대={p2[4:8]} 중={p2[8:12]} 소={p2[12:16]}")

mid: Counter = Counter()
zero_big: Counter = Counter()
n = 0
for line in data:
    p2 = line[len(line) - PART2 :]
    if p2[0:2] != "ST":
        continue
    n += 1
    mi = p2[8:12]
    mid[mi] += 1
    if mi == "0000":
        zero_big[p2[4:8]] += 1

print(f"\n== ST 주권 {n}종목, 중분류 {len(mid)}종 ==")
for code, cnt in sorted(mid.items()):
    print(f"  중분류 {code}: {cnt}종")
print(f"\n중분류 0000 = {mid.get('0000', 0)}종, 그 대분류 분포: {dict(zero_big)}")
