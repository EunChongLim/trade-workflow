Status: ready-for-human (검증 완료, 사용자 확인 대기)

# KIS 외국인/기관 endpoint를 과거 조회 가능한 FHPTJ04160001로 교체

## 증상

외국인 순매수 fetch가 *모든 시점·모든 종목에서 빈 응답*. 가설 2 백테스트 거래 0건. 진단 결과 (2026-05-25):

| 진단 | reference_time | 결과 |
|---|---|---|
| 1 | 2025-06-01 | foreign 0건 |
| 2 | 2025-06-01 (consec=1, min=0) | 0건 |
| 3 | 2025-06-01 + custom_tickers(005930,000660,035420) | 0건 |
| 4 | 2026-05-23 (custom 005930, consec=1, min=0) | 0건 |

## Root cause (라이브 KIS 호출로 확정)

1. **Endpoint 미스매치**: 현재 `FHKST01010900 inquire-investor`는 Request 파라미터에 날짜 없음 → 호출 시점 기준 최근 30영업일치만 반환. 005930 라이브 호출 결과 `20260409~20260522`만 받아옴. backtest의 과거 reference_time(2025-06-01)과 string 비교 미스매치로 어댑터 출력 0행 → 모든 필터 자연 탈락.
2. **단위 버그**: 응답값은 *백만원* 단위인데 어댑터가 그대로 *원*처럼 처리. 필터 default `min_amount=10_000_000_000`(100억원 의도)이 실제론 1경원 임계가 됨. 진단들이 min=0이라 표면화 안 됐을 뿐.
3. **진단 4 (reference=2026-05-23, custom 005930) 0건은 정상**: KIS 데이터는 들어왔지만(20260507~20260522) 가장 최근 영업일 20260522 005930 외인 = -1조 75억(매도) → consec=1 양매수 필터 자연 탈락. 사용자가 "절대 0일 리 없다"는 추정이 마침 빗나간 우연.

## 결정 (ADR 0004 "추가 — 2026-05-25" 절 참조)

- Endpoint: `FHPTJ04160001` / `investor-trade-by-stock-daily` — `FID_INPUT_DATE_1` 받음, 과거 일자 조회 OK (라이브 검증: 20250601 입력 → 20250416~20250530 30일치 반환)
- 30일 초과 lookback: `tr_cont` 페이지네이션 (OHLCV `cur_end` 페이지 패턴 동형)
- 단위: 응답값 × 1,000,000 (백만원 → 원) — filter description "(원)" 유지, default 100억원 의도대로 동작

## 검증 acceptance

- [x] `KisDataSource.get_investor_net_buy(['005930'], date(2025,5,16), date(2025,6,1))` → 라이브 호출 시 11행 반환 (과거 reference 정상 동작 회귀 게이트)
- [x] 단위: 005930 20260521 응답값 1095426 (백만원) × 1,000,000 = 1,095,426,000,000 원 (1.09조) 검증
- [x] `FID_INPUT_DATE_1` 페이지네이션: 단위 테스트(60영업일 → 2회 호출 + date1 감소) 통과 (`tr_cont` 헤더 안 씀, ADR 결정 2 수정)
- [x] POST `/pipeline/run`: 005930 + ref=2026-05-21(양매수일) + `foreign_net_buy_filter(consec=1, min=0)` → 1건 통과 (case A)
- [x] 단위 정확성 추가: 005930 + ref=2026-05-21 + min=10_000_000_000(100억원) → 1건 통과 (case C — 1.09조 > 100억)
- [x] 가설 2 mini backtest (2026-05-01 ~ 2026-05-22): **2거래 발생** (이전 0건 → 해소). 종목 034220·180640

## 추가 발견 (검증 중)

- `CachedDataSource._investor_dir`을 `investor` → `investor_v2`로 bump 필수 (옛 endpoint 시기 parquet + 광범위 fetched meta가 *cache hit으로 옛 데이터 반환*해 라이브 fix 무효화). ADR 0004 결정 4로 보강, 옛 디렉토리 `backend/.cache/investor/`는 사용자 수동 정리(자동 삭제 안 함).

## Comments

(이후 진행 이력)
