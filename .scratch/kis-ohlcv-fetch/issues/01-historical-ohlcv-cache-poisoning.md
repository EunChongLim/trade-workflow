Status: ready-for-human (검증 완료, 사용자 확인 대기 — H7·H8b OOS 백테스트 별 트랙)

# CachedDataSource 합집합 메타가 과거 OHLCV를 cache hit 빈 슬라이스로 영구 변질 (가설 7·8b OOS 거래 0건 root cause)

## 증상

가설 7·8b OOS spec(2020-2023)을 POST `/pipeline/run`으로 백테스트 → 거래 0건. 진단 (2026-05-25):

진단 1 (가설 7 발굴 파이프라인 단계별 통과 수):
| 시점 | size (large) | gc (골든크로스) | foreign |
|---|---|---|---|
| 2020-06-15 | 99 | **0** | **0** |
| 2022-06-15 | 99 | **0** | **0** |
| 2024-06-15 | 99 | **0** | **0** |

진단 4 (RSI 0~100 = NaN 아니면 모두 통과):
| 시점 | size | RSI 통과 |
|---|---|---|
| 2020-06-15 | 99 | 1 (1%) |
| 2022-06-15 | 99 | 3 (3%) |
| 2024-06-15 | 99 | 1 (1%) |

진단 3 (custom_tickers=[005930] + RSI[0,100]): 모든 시점 0건.

`.cache/ohlcv/005930.parquet` 상태 (cache evidence):
- rows=448, 메타 `[2017-08-21, 2026-05-22]` 풍부 커버
- 실제 분포: `{2017: 87, 2018: 1, 2019~2023: 0, 2024: 23, 2025: 242, 2026: 95}` — *2018~2023 6년 텅*

## Root cause (라이브 KIS 호출 + 임시 cache 시뮬레이션으로 확정)

1. **KIS endpoint 정상**: FHKST03010100 라이브 5 case (ticker=005930) — DATE_2 기준 backward 최대 100영업일치 반환, range < 100영업일은 그 범위 내 모든 영업일만 반환 (C1 21영업일 → 20 rows, C2 ~104영업일 → 100 rows, C3 9년 → 100 rows earliest=20251223, C4 ~62영업일 → 63 rows, C5 3년 → 100 rows earliest=20230802). 코드의 backward 페이지네이션 의도 정확.
2. **`_fetch_ohlcv_paged` 페이지네이션 정상**: 임시 cache 시뮬레이션 호출 B(2024-08-01~2026-05-23)에서 437 rows 정상 fetch (~5 페이지). `cur_end = earliest - 1day` 진행과 `len < 100 or earliest <= start_s` 종료 조건이 endpoint 실제 동작과 정합.
3. **`CachedDataSource._write_meta`의 합집합 정책이 단일 root cause**: 임시 cache에서 호출 A(2017-08-21~2018-01-02, 88 rows) + 호출 B(2024-08-01~2026-05-23, 437 rows) 순차 실행 후 호출 C(2020-04-30~2020-06-15) → **0 rows 반환**. prod cache evidence와 정확히 일치. `fs = min(existing, new); fe = max(existing, new)`로 호출들의 fetched range를 단일 [min, max]로 합집합 → 호출 A·B 사이 *물리적 gap* (2018-2023)이 메타에는 *풀 커버*로 기록 → `_read_cache_slice`가 *gap 슬라이스도 hit 판정* → 빈 parquet 슬라이스 영구 반환.

## 결정 (ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix" 절 참조)

- **메타 스키마**: `{fetched_intervals: [{start, end}, ...]}` 호출 단위 interval list. 옛 단일 `{fetched_start, fetched_end}` 폐기.
- **cache hit 판정**: 요청 [a, b]가 *어떤 단일 interval에 풀 포함*되면 hit. 두 interval에 걸치는 요청도 miss (단순·결정적).
- **merge 정책**: 새 호출 [start, end]를 list에 추가, *겹치거나 calendar 1day 인접*한 interval은 단일로 자동 병합. backward 페이지네이션의 `cur_end = earliest - 1day` 패턴이 자연 단일 interval로 수렴.
- **Cache 디렉토리 bump**: `.cache/ohlcv` → `ohlcv_v2`, `investor_v2` → `investor_v3`, `index_ohlcv` → `index_ohlcv_v2`. 모두 같은 cache 정책 공유. 옛 디렉토리 자연 잔존, 사용자 수동 정리.
- **페이지네이션 코드 무수정**: 라이브 검증으로 의도된 동작 확정.

## 검증 acceptance

- [x] 단위 테스트 6개 추가 (`test_cached.py`): gap 분리 보존 / 겹침·인접 병합 / 두 interval span miss / 메타 스키마 / 지수 OHLCV 동일 정책. 580 passed, 0 failed.
- [x] 진단 3 spec (custom_tickers=[005930] + RSI[0,100]) → **1/1 in all 3 timepoints** (2020-06-15, 2022-06-15, 2024-06-15).
- [x] 진단 4 spec (all_market → cap_size[large] → RSI[0,100]) → **상장 종목 기준 100% (86/86, 94/94, 97/97)**. 99 large 중 13/5/2개는 *각 시점에 미상장* (LG에너지솔루션·카카오뱅크·HD현대마린솔루션 등 — 2020년 이후 상장). ADR 0004 재개정 결정 5의 *수용된 look-ahead 캐비엇*과 동형으로 별 트랙. 옛 1/3/1 → 새 86/94/97 = 86배 개선.
- [x] H7 발굴 파이프라인 단일 시점 검증 (cache hit 동작 확인): 2024-06-15 → gc=20, foreign=2 (옛 0/0 대비 작동 evidence). 2020/2022 gc=0/foreign=0은 *실제 신호 부재* (cache fetch 정상, `min_len=23 ≤ 40 rows` 만족, `_filter` 통과 0).
- [ ] **가설 7·8b OOS 백테스트 거래 ≥20건** — 시점 순회 대용 클래스 작업(2020-2023 4년 × 영업일 ≈ 1000 시점, 각 시점에서 OHLCV·investor fetch). 별 트랙 권장: 사용자가 frontend 워크스페이스에서 POST `/pipeline/run`으로 실행.
- [x] `ruff check .` All checks passed (본 fix 외 sim_adapter f-prefix 3개 부수 cleanup).
- [x] ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix" 절 인라인 추가.

## 추가 발견 (검증 중)

- 진단 4 acceptance(≥90/99)는 *생존편향을 고려하지 않은* 수치 — `MarketCapSizeFilterNode`가 *현재 시점 KRX 마스터*로 large 분류하니 *과거 시점에 미상장이었던 종목*도 포함. *상장 종목 기준 100% 통과*가 물리적 maximum (86/94/97). ADR 0004 재개정 결정 5에서 이미 수용·문서화된 한계와 동형 — 추가 대응 없음.
- 옛 cache 디렉토리 (`.cache/ohlcv/`, `.cache/index_ohlcv/`)는 자연 잔존. 새 디렉토리(`ohlcv_v2` 등)는 처음 호출에서 KIS 라이브 fetch — *진단 4 첫 시점당 약 9초* (99 ticker × backward 페이지네이션).

## 권위 출처

- ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix" 절
- 검증 스크립트: `.scratch/kis-ohlcv-fetch/probe_endpoint.py` (5 case 라이브) · `probe_full_fetch.py` (cache poisoning 재현) · `verify_diagnostics.py` (진단 3·4 acceptance) · `verify_h7_h8b_single_point.py` (gc/foreign 단일 시점) · `inspect_missing_2020.py` (생존편향 확인)
- 코드: `backend/src/swing_trader/data_sources/cached.py` (`_read_meta`/`_write_meta`/`_covered_by_single_interval`/`_add_interval`)
- 단위 테스트: `backend/tests/data_sources/test_cached.py` (6개 추가 — `test_ohlcv_gap_slice_misses_cache_with_disjoint_calls` 등)
