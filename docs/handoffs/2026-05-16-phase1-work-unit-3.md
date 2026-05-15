# Handoff — Phase 1 완성 작업 단위 3 진입

**작성일**: 2026-05-16
**다음 세션 작업**: Phase 1 완성 작업 단위 3 — 종목 상세 카드 Output (또는 분리된 상장기간 Filter)

## 다음 세션 첫 행동

새 작업 단위 시작 — 디자인 결정 묶음 질문(`AskUserQuestion`) 3~4개로 일괄 확인 후 TDD 구현. 권장 질문 후보:

1. **노드 입력 모델** — 단일 ticker만 받는 형태(앞단에서 필터링) vs 다중 ticker 받고 행 선택 시 카드 표시 (캔들 차트 패턴과 동일)
2. **카드에 표시할 메트릭 묶음** — 가격(현재가/등락률/52주 high·low) / 기본(시가총액/거래량) / 수급(외국인·기관 N일 누적) / 보조지표(RSI/MA) 중 어디까지
3. **데이터 fetch 위치** — 백엔드 노드가 한 번에 fetch해서 nested 컬럼으로(캔들 차트 모델) vs 프론트가 행 선택 시 별도 API
4. **상장기간 Filter 분리 작업 같이 진행할지** — `DataSource`에 `get_listing_date()` 같은 추상 메서드 추가가 필요. pykrx에 `stock.get_market_ohlcv_by_date` 첫 영업일을 IPO 근사로 쓸 수도

## 어디까지 됐나

- 마지막 커밋: `5f5bde5 feat(nodes): add 5 supplementary Filter/Score nodes (work unit 2)`
- master 브랜치, 작업 트리 clean (이 핸드오프 + 메모리 변경 직전)
- 백엔드 **301 테스트 통과**, ruff/tsc OK
- 진행 상태 표: [docs/implementation-plan.md](../implementation-plan.md) "현재 진행 상태"
  - MVP 0/1/2 모두 완료 (작업 단위 8까지)
  - Phase 1 완성 / 작업 단위 1 (발굴 기록 DB) ✅
  - Phase 1 완성 / 작업 단위 2 (보조 Filter/Score 5개) ✅
  - 남음: **종목 상세 카드** / UX 폴리싱 / 알림(텔레그램) / 상장기간 Filter(분리)

## 이번 세션 핵심 결정 (잊지 말 것)

1. **KRX 인증 셋업** — `data.krx.co.kr` 회원 계정으로 `backend/.env`에 `KRX_ID`/`KRX_PW` 저장. main.py가 import 시점에 `python-dotenv`로 자동 로드. 미설정이면 `PyKrxDataSource.get_investor_net_buy`가 첫 호출에서 명확한 안내 에러. 인증 OK 상태에서 ticker 빈 응답은 자동 skip(fault tolerance).
2. **사용자 시계는 정상**(2026-05-16). 이전 핸드오프 메모의 "미래 시계 / KRX 가용 범위 밖" 추측은 **부정확**했음. KRX는 실제 2026년 시점 데이터 정상 제공. 검증: `2026-05-15 OHLCV` 4영업일, `2026-05-08~05-15 investor` 6영업일 모두 받음.
3. **KRX OpenAPI(`openapi.krx.co.kr`)에는 외국인/기관 데이터 없음** — 사용자가 메뉴 직접 확인 (지수/주식/증권상품/채권/파생/일반상품/ESG 카테고리만, 투자자별 거래 없음). pykrx 방식(회원 인증)이 유일한 무료 경로.
4. **KIS API 도입은 Phase 2 순서 그대로** — 외국인/기관이 동작하므로 우선순위 안 올림.
5. **기준일 UI** — 헤더의 `<input type="date">` (좌측 우측 ✕로 초기화). 비우면 Live (date.today()), 값 있으면 `PipelineSpec.reference_time` 송신.

## 환경 메모

- **pykrx 1.2.8** (1.0.51에서 업그레이드). 1.2.x는 KRX 회원 인증 필요한 endpoint(투자자별 거래)가 있고 OAuth가 아닌 사이트 로그인 mimic 방식.
- **main.py 기본 어댑터**: `PyKrxDataSource` (FDR 아님). OHLCV/지수/시총/티커 리스트 모두 PyKrx로 통일.
- **.env 파일**: `backend/.env` (.env.example만 git 추적). KRX_ID/KRX_PW 값은 사용자만 알고 우리는 모름.
- **디스크 캐시**:
  - `.cache/swing-trader.db` — DiscoveryPersistOutputNode SQLite
  - `.cache/ohlcv/*.parquet` + `*.meta.json` — CachedDataSource
  - `.cache/investor/*.parquet` + `*.meta.json`
- **dev 서버**:
  - 백엔드: `cd backend && .venv/Scripts/python.exe -m uvicorn swing_trader.main:app --port 8000 --host 127.0.0.1`
  - 프론트: `cd frontend && npm run dev` (포트 5173 또는 5174)

## 다음 세션 추천 스킬

- `AskUserQuestion` — 위 4개 디자인 결정 묶음 (1회로 마무리 가능)
- `/tdd` — 노드 단위 TDD (백엔드 + 프론트 카드 뷰)
- 작업 마무리 시 일반 git 커밋

## 분리된 후속 작업

- **상장기간 Filter** — `DataSource.get_listing_date(ticker) -> date` 추상 메서드 추가 + `ListedPeriodFilterNode` (param: `min_days_since_ipo`). pykrx에 정식 endpoint가 있는지 우선 조사. 이번 세션 작업 단위 3과 같이 묶을지 분리할지 사용자 결정.
- **알림 노드(텔레그램)** — Phase 1 완성 마지막. 봇 토큰 환경변수, 메시지 템플릿. 외부 API 의존성 때문에 후순위.
- **KIS API 어댑터** — Phase 2 (Trade 카테고리) 진입 시 도입. 사용자 모의투자 계정 보유.

## 이번 세션 커밋 흐름 (역순)

```
5f5bde5 feat(nodes): add 5 supplementary Filter/Score nodes (work unit 2)
c5e2bc1 feat(nodes): add DiscoveryPersistOutputNode for SQLite-backed history
f0fec25 docs: record MVP 2 work units 7-8
3b83406 fix(data-sources): per-ticker fault tolerance in investor fetch
a7b367d feat: reference_time UI + clearer investor empty-response error
e75a121 feat(backend): load secrets from .env file via python-dotenv
c44cb83 fix(data-sources): switch default to PyKrx + explain KRX auth
ac54b45 feat(canvas): pre-run validation + auto-focus on error nodes
f57f1ac feat(canvas): widen connection snap radius
b47b60f fix(candle-chart): cooperative cancel between per-ticker OHLCV fetches
fc8ab45 feat: WebSocket streaming run with per-node status + cooperative cancel
e075a21 fix(frontend): exclude Output nodes from auto-preview
982ada5 feat(frontend): node deletion via Delete key + sidebar button
fdb692b feat(frontend): auto-preview with meta-node exception (work unit 6)
```
