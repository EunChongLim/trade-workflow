# 미캐시 구간 전체시장 백테스트가 KIS 실호출로 600초+ 타임아웃

Status: needs-triage
Source: AI 패널 라이브 스모크 (T15, 2026-06-11)

## 증상

AI 패널이 `all_market_source`로 만든 매매법을 캐시 범위 밖(또는 부분 캐시) 기준 시점으로
백테스트하면, 미캐시 종목 전부를 KIS API로 실호출해 한 실행이 600초를 넘긴다.
스모크에서는 AI self-heal(custom_tickers_source로 spec 수정)로 우회했다.

## 후보 방향

- 백테스트 실행 전 캐시 커버리지 사전 점검 + "이 기간은 캐시에 없어 오래 걸립니다" 경고
- AI 패널 시스템 프롬프트에 캐시 범위 안내(현재 2021-05~2024-12) 추가 — 가장 싼 1차
- 명시적 캐시 워밍 액션(기간 지정 fetch — `feedback_explicit_over_automatic` 패턴)

## 참조

- `.scratch/ai-panel/smoke-scenario-result.md` 발견 1
- `backend/src/swing_trader/data_sources/cached.py` (Parquet 캐시)
