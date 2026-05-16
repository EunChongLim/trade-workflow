# Handoff — Phase 1 완성 작업 단위 4 진입

**작성일**: 2026-05-16
**다음 세션 작업**: Phase 1 완성 작업 단위 4 — UX 폴리싱 (또는 작업 단위 5 — 알림 노드)

## 다음 세션 첫 행동

새 작업 단위 시작 — 디자인 결정 묶음 질문(`AskUserQuestion` 3~4개)으로 일괄 확인 후
TDD 구현 (정착된 패턴). 작업 단위 4(UX 폴리싱)는 범위가 넓으니 먼저 묶음 질문으로
스코프를 좁힐 것. 후보 결정:

1. **UX 폴리싱 스코프 우선순위** — 에러 메시지 표면화 / 로딩·진행 표시 개선 / 단축키
   확장 / 노드 파라미터 UX / 빈 결과·실패 안내 중 이번 단위에서 어디까지
2. **작업 단위 4 vs 5 순서** — UX 폴리싱 먼저 vs 알림 노드(텔레그램) 먼저
3. (알림 노드 택 시) **봇 토큰 관리** — `.env`의 KRX_ID/KRX_PW와 동일하게
   `TELEGRAM_BOT_TOKEN`/`chat_id` 환경변수 + python-dotenv 패턴 재사용

## 어디까지 됐나

- 마지막 커밋 직전 상태(이 핸드오프 + 메모리 변경 전): 작업 단위 3 코드 완성, 미커밋
- master 브랜치
- 백엔드 **321 테스트 통과**, ruff OK, **tsc `-b` exit 0** (게이트 복구됨 — 아래 참조)
- 진행 상태 표: [docs/implementation-plan.md](../implementation-plan.md) "현재 진행 상태"
  - MVP 0/1/2 완료, Phase 1 완성 작업 단위 1·2·**3 ✅**
  - 남음: **UX 폴리싱** / **알림 노드(텔레그램)**

## 이번 세션 핵심 결정 (잊지 말 것)

1. **작업 단위 3 = 종목 상세 카드 + 상장기간 Filter 묶음** — Q4에서 사용자가 추천("분리")을
   정정해 "이번에 같이 진행" 선택. 아키텍처 선호 메모리(미래 추상화 미리 투자)와 일치.
2. **`DataSource.get_listing_dates`는 추상 메서드가 아니라 base의 concrete 기본 구현** —
   Q4 옵션 설명은 "추상 메서드를 base/pykrx/fdr/cached 4곳에"였으나, 구현 시 더 깊은
   모듈로 실현: early date(1990-01-01)부터 `get_ohlcv` 첫 거래일을 IPO 근사하는 Template
   Method. 모든 어댑터가 `get_ohlcv`만 있으면 자동 동작 → **어댑터 override·11개 테스트
   fake 마이그레이션 불필요**, 301→321 회귀 없음. 사용자에게 이 설계 변경을 사전 고지,
   "어댑터별 override 원하면 알려달라" 명시 (별도 반대 없었음).
3. **demand 묶음은 KRX 인증 게이트 회피 설계** — 기본 `metrics`에서 제외. 기본 경로는
   `get_investor_net_buy`를 **호출하지 않음**(테스트로 강제: investor=None이면 호출 시
   실패). `demand`를 명시 선택해야만 외국인·기관 N영업일 누적 조회.
4. **상장일 미상 종목은 ListedPeriodFilter에서 보수적 탈락** — "신규 상장 제외" 의도상
   검증 불가 종목을 통과시키지 않음 (테스트 명시).
5. **tsc 게이트는 이전부터 깨져 있었음 (stale `.tsbuildinfo`가 가림)** — `git stash` 후
   `tsc -b --force` 검증: baseline 커밋 af4443b에서도 `api.ts`(PipelineResult 미사용),
   `BacktestMetricsView.tsx`(BacktestRow 미사용) 2건 존재. 이전 핸드오프의 "tsc OK"는
   부정확. 빌드(`npm run build` = `tsc -b && vite build`) 차단 요인이라 작업 단위 3
   프론트 검증 위해 두 죽은 선언 제거. **남은 eslint 경고**: `BacktestMetricsView.tsx`
   `react-refresh/only-export-components`(hasBacktestMetrics 동시 export) — 기존 부채,
   handoff 게이트(ruff/tsc)에 미포함, 작업 단위 3 무관. 정리 시 별도 단위 권장.

## 환경 메모 (이전 핸드오프에서 유효한 것 유지)

- **KRX 인증**: `backend/.env`의 `KRX_ID`/`KRX_PW` (python-dotenv 자동 로드). 미설정 시
  외국인/기관/수급/`StockDetailCard`의 `demand` 묶음만 첫 호출에서 안내 에러. 그 외는 정상.
- **사용자 시계 정상** (2026-05-16). KRX 2026년 데이터 정상 제공.
- **pykrx 1.2.8**, main.py 기본 어댑터 `PyKrxDataSource`(+`CachedDataSource` wrap).
- **pykrx에 주식 상장일 endpoint 없음** (`get_index_listing_date`는 지수용). 그래서
  get_listing_dates는 첫 OHLCV 거래일 근사. `get_listing_dates`는 1990-01-01부터
  전체 OHLCV를 fetch → pykrx/cached에서 큰 조회지만 인스턴스/parquet 캐시 hit, 상장기간
  Filter는 드물게 쓰이므로 허용 가능. 성능 이슈 시 SQLite 메타 캐시가 후속 최적화 후보.
- **dev 서버**:
  - 백엔드: `cd backend && .venv/Scripts/python.exe -m uvicorn swing_trader.main:app --port 8000 --host 127.0.0.1`
  - 프론트: `cd frontend && npm run dev`

## 신규 파일 / 변경 (작업 단위 3)

- `backend/src/swing_trader/data_sources/base.py` — `get_listing_dates` concrete 기본 구현
- `backend/src/swing_trader/nodes/library/filters.py` — `ListedPeriodFilterNode` 추가
- `backend/src/swing_trader/nodes/library/stock_detail_card.py` — 신규
- `backend/src/swing_trader/nodes/library/__init__.py` — 두 노드 등록
- `frontend/src/StockDetailCardView.tsx` + `.module.css` — 신규
- `frontend/src/ResultPanel.tsx` — `card` 분기 + HIDDEN 컬럼
- `frontend/src/api.ts`, `frontend/src/BacktestMetricsView.tsx` — 죽은 선언 제거(tsc 게이트 복구)
- 테스트: `test_listing_dates.py`(4) / `test_listed_period_filter.py`(6) / `test_stock_detail_card.py`(13)

## 다음 세션 추천 스킬

- `AskUserQuestion` — 작업 단위 4 스코프 좁히는 묶음 질문
- `/tdd` — 노드/로직 단위 TDD
- 작업 마무리 시 일반 git 커밋 + implementation-plan.md "현재 진행 상태" 갱신

## 분리된 후속 작업

- **알림 노드(텔레그램)** — Phase 1 완성 마지막. 봇 토큰 환경변수, 메시지 템플릿.
- **eslint 부채 정리** — `react-refresh/only-export-components` 등. `hasBacktestMetrics`
  /`hasStockDetailCard`/`hasOhlcvSeries` 같은 판별 함수를 별 파일로 분리하면 해소.
- **KIS API 어댑터** — Phase 2.

## 이번 세션 커밋 흐름 (작업 단위 3은 다음 커밋으로 묶일 예정)

```
af4443b docs: handoff for Phase 1 work unit 3 entry
5f5bde5 feat(nodes): add 5 supplementary Filter/Score nodes (work unit 2)
c5e2bc1 feat(nodes): add DiscoveryPersistOutputNode for SQLite-backed history
```
