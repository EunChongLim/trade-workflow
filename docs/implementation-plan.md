# Implementation Plan

swing-trader의 MVP 단계별 구현 작업 가이드. 다음 세션(다른 AI 세션 또는 본인)이 어디서 시작하고 어떤 순서로 진행할지 명확히 하기 위한 문서.

**관련 문서**:
- [CONTEXT.md](../CONTEXT.md) — 도메인 모델, 핵심 원칙
- [node-catalog.md](node-catalog.md) — Phase 1 노드 라이브러리 명세
- [ADR](adr/) — 핵심 디자인 결정

## 진행 원칙

- **각 MVP는 데모 가능한 상태로 종료**: 부분 동작 금지. MVP 0 끝나면 "노드 3개로 박스권 돌파 종목 발굴"이 실제로 동작해야 함.
- **상세 스펙은 작업 시점에 정의**: 본 문서는 큰 작업 단위만. 함수 시그니처/UI 디테일 등은 해당 작업 진행 시 결정.
- **다음 작업이 항상 명확해야 함**: 매 세션 종료 시 "현재 진행 상태" 섹션을 업데이트.
- **테스트는 노드 단위 + 통합 시나리오**: 노드별 단위 테스트(DataFrame in/out 검증) + MVP 완료 기준 시나리오를 E2E 검증.

---

## MVP 0 — 최소 동작 (3개 노드)

### 목표
노드 시스템의 핵심 골격(백엔드 실행 엔진 + 프론트 캔버스 + 통신)이 동작하는 것을 검증한다. 노드 3개로 실제 한국 주식 데이터를 분석해서 결과를 본다.

### 완료 기준
사용자가 다음 시나리오를 완수할 수 있다:
1. `python main.py` 실행 후 브라우저로 `localhost:포트` 접속
2. 빈 캔버스에서 라이브러리 패널에서 노드 3개 드래그: `코스피200`, `박스권 돌파`, `결과 리스트`
   - (역사적 기록 — `코스피200` 노드는 [ADR 0004](adr/0004-kis-sole-data-source.md) 2026-05-17 재개정으로 폐기. 동등 시나리오는 `전체 시장` + `시가총액 규모`(`sizes=[large,mid]`) 레시피로 구성한다.)
3. 노드들을 화살표로 연결
4. `박스권 돌파` 노드 파라미터 입력 (box_period=60, breakout_pct=5)
5. "실행" 버튼 클릭
6. 결과 리스트에 실제 박스권 돌파한 코스피200 종목이 표시됨 (실제 pykrx 데이터 기반)

### 작업 단위

1. **프로젝트 골격 설정**
   - 디렉토리 구조 (backend / frontend / docs)
   - Python (FastAPI) + Node.js (Vite + React + TypeScript) 환경 세팅
   - pyproject.toml / package.json
   - 개발 서버 동시 실행 스크립트

2. **노드 시스템 핵심 추상화 (Backend)**
   - `Node` 베이스 클래스 (카테고리, 파라미터, run 메서드)
   - `Pipeline` 클래스 (노드 그래프 + 실행 엔진)
   - DataFrame in → DataFrame out 시그니처 통일
   - 노드 등록 메커니즘 (라이브러리)

3. **데이터 소스 추상화 + pykrx 구현체**
   - `DataSource` 인터페이스
   - `PyKrxDataSource` 구현체 (OHLCV, 종목 정보, 코스피200 종목 리스트)
   - 단순 메모리 캐시 (MVP 0에는 SQLite/Parquet 캐시 불필요, MVP 2에서 추가)

4. **노드 3개 구현**
   - `KOSPI200SourceNode` (Source 카테고리)
   - `BoxBreakoutFilterNode` (Filter 카테고리)
   - `ResultListOutputNode` (Output/Display 카테고리)

5. **FastAPI 백엔드 API**
   - `POST /pipeline/run` — 파이프라인 JSON 정의를 받아 실행, 결과 DataFrame을 JSON으로 반환
   - `GET /nodes` — 등록된 노드 라이브러리 메타 정보 반환 (프론트 라이브러리 패널용)

6. **프론트엔드 노드 캔버스**
   - React Flow 캔버스 + 노드 드래그/연결
   - 노드 라이브러리 패널 (사이드바)
   - 노드 파라미터 폼 (선택 노드의 파라미터 입력)
   - "실행" 버튼 → 백엔드 API 호출 → 결과 표시
   - 결과 리스트 UI (DataFrame을 테이블로)

7. **E2E 통합 검증**
   - 완료 기준 시나리오 수동 테스트
   - 한 종목이라도 결과에 나오면 통과

### 작업 순서
- (1) 골격 설정 먼저
- (2) 노드 시스템 + (3) 데이터 소스 + (4) 노드 3개 — 백엔드 작업, 병렬 가능
- (5) FastAPI는 (2~4) 완료 후
- (6) 프론트엔드 — (5)와 병렬 가능 (Mock API로 시작 후 통합)
- (7) E2E 검증 마지막

### 예상 세션 수
3~5 세션 (작업 단위 1개당 약 1~2 세션)

---

## MVP 1 — 노드 풍부화 (~13개 노드)

### 목표
다양한 매매 분석을 노드 조합으로 표현 가능. AND/OR 결합과 점수 기반 정렬, 엑셀 다운로드까지.

### 완료 기준
다음 매매 분석을 사용자가 노드만 조합해서 구성하고 실행할 수 있다:

> "코스피200에서 박스권 돌파한 종목 AND 외국인 3일 연속 순매수한 종목 → 거래량 점수로 정렬 → 상위 5개 → 엑셀 다운로드"

### 작업 단위

1. **Filter 노드 추가 6개**: 이평선 정배열, N일 신고가, 거래량 급증, 외국인 순매수, 기관 순매수, 시가총액 범위 (목록은 [node-catalog.md](node-catalog.md) MVP=1 항목 참조)
2. **Score 노드 2개**: 거래량 점수, 모멘텀 점수
3. **Combine 노드**: `mode` 파라미터 (AND/OR/DIFFERENCE/XOR)
4. **점수 임계값 Filter 노드**: Score 노드 출력 컬럼 ≥ 임계값
5. **Source 노드 2개 추가**: 사용자 정의 종목, 전체 시장
6. **Output: 엑셀 다운로드 노드**
7. **노드 파라미터 UI 개선**: 필드 타입별 입력 컴포넌트 (int/float/enum/list)
8. **노드 결과 미리보기**: 노드 클릭 시 그 시점 DataFrame을 카드로 표시 (CONTEXT.md "노드 결과 관찰 모델" 결정대로)

### 예상 세션 수
3~5 세션

---

## MVP 2 — 백테스트 (메타 노드)

### 목표
사용자가 만든 파이프라인을 과거 기간에 시뮬레이션하여 수익률/MDD/승률 등 검증 가능. 종목별 캔들 차트.

### 완료 기준
다음 시나리오를 완수할 수 있다:

1. MVP 1에서 만든 발굴 파이프라인 끝에 `Backtest 노드` 연결
2. Backtest 노드 파라미터 입력 (시작/종료 날짜, 시뮬레이션 간격, 진입 규칙, 청산 규칙, max_positions)
3. "실행" → 시뮬레이션 진행
4. 결과로 누적 수익률 차트, MDD, 승률, 거래내역 표시
5. 거래내역에서 종목 클릭 시 캔들 차트 표시

### 작업 단위

1. **메타 노드 인프라 (Backend)**
   - 시점 파라미터(`reference_time`) 메커니즘
   - 모든 일반 노드의 시점 의존 동작 검증 (Look-ahead bias 방지 — [ADR 0001](adr/0001-backtest-as-meta-node.md) 원칙)
   - 메타 노드 베이스 클래스 (입력 파이프라인 정의 참조)

2. **데이터 소스 캐싱 강화**
   - SQLite + Parquet 캐시 (백테스트는 같은 과거 데이터 N번 조회 → 캐시 필수)
   - `DataSource` 인터페이스에 시점 파라미터 추가

3. **Backtest 노드 구현**
   - 진입 규칙 (시초가/종가/지정가 등), 청산 규칙 (시간/손절/익절), max_positions 파라미터
   - 시뮬레이션 엔진 (시점 순회, 매수/청산 처리, 자본 추적)
   - 결과 DataFrame 정의 (거래내역, 일별 자본, 메트릭)

4. **Output: 캔들 차트 노드**
   - 선택 종목의 OHLCV 캔들 + 보조지표 차트
   - 백테스트 거래내역에서 종목 선택 시 매수/청산 시점 마킹

5. **대시보드 백테스트 결과 화면**
   - 수익률 차트, MDD, 승률, 샤프 메트릭 카드
   - 거래내역 표
   - 종목 클릭 시 캔들 차트 패널 표시

6. **명시적 "실행" 버튼 (메타 노드 예외 처리)**
   - 일반 노드는 자동 미리보기, 메타 노드는 명시적 실행 (CONTEXT.md 결정대로)
   - Backtest 실행 결과 캐시 → 클릭 시 재실행 없이 표시

### 예상 세션 수
4~6 세션

---

## Phase 1 완성 — 알림 + 보조

### 목표
실제 발굴 결과를 외부 채널로 알리고, 나머지 보조 노드까지 완성.

### 완료 기준
- 발굴 결과를 텔레그램 봇 메시지로 받을 수 있음
- 발굴 이력이 DB에 누적되어 시점별 추적 가능
- 자주 쓰이는 보조 노드(RSI, 종합 점수 등) 사용 가능

### 작업 단위
1. **발굴 기록 DB (Persist 노드)** — SQLite에 시점별 발굴 결과 저장
2. **보조 Filter/Score 노드** — RSI 범위, 골든크로스, 종합 점수 등 ([node-catalog.md](node-catalog.md) "후반" 표시 노드)
3. **종목 상세 카드 Output**
4. **UX 폴리싱** — 에러 처리, 로딩 상태, 단축키 등
5. **알림 노드** (텔레그램 봇 — 외부 API 의존성 있어 마지막으로 미룸)

### 예상 세션 수
3~4 세션

---

## Phase 2 — 자동매매 (Trade 노드 3모드 + 무인 데몬)

권위 출처: **[ADR 0005](adr/0005-trade-node-three-modes-and-autotrade-daemon.md)**(구조·실행모델), **[ADR 0006](adr/0006-paper-only-hard-guard-live-blocked.md)**(모의 전용 하드가드·실운영 차단). CONTEXT.md "Trade 노드(3 실행 모드)".

### 목표
백테스트로 검증한 매매 규칙을 **그대로 전진(실시간)으로 모의계좌에 무인 자동매매**(실테스트)하여, 백테스트 낙관(상한가/유동성 미체결)을 금전 리스크 0으로 실증한다. 실운영(실계좌)은 안전상 차단(별 go-live ADR 전까지 코드경로 0).

### 완료 기준
1. 캔버스에서 발굴 파이프라인 + `Trade` 노드(`mode=실테스트`, 진입/청산/max_positions 파라미터) 구성 → "활성화"
2. 백엔드 일일 EOD 스케줄러가 영업일 장마감 후 자동: 발굴 → 익일 시장가 진입 주문 → 매 영업일 stop/take/time 청산 주문 (KIS 모의계좌)
3. 재기동/크래시 후 다음 기동이 KIS 잔고 재조회로 자가치유(중복주문 없음), 주문 거부/미체결은 가정 체결 없이 로그
4. `mode=실운영` 선택 시 즉시 거부(차단 플레이스홀더), 실주문 코드경로 0·모의 도메인 하드가드 검증
5. 백테스트 모드 결과는 기존과 불변(공유 규칙 엔진 추출 회귀 0)

### 작업 단위 (tracer-bullet 수직 슬라이스, 상세는 `.scratch/`)
1. **공유 규칙 엔진 추출** — `BacktestNode._discover/_open_position/_check_exit`의 진입/청산/max_positions 결정 로직을 시뮬레이션과 분리, 실행 어댑터 인터페이스화. 기존 백테스트 결과 불변이 회귀 기준.
2. **Trade 3모드 노드** — `Trade` 메타노드 + `mode` 파라미터, 백테스트 흡수. `mode=실운영`은 즉시 거부 가드([ADR 0006]).
3. **KIS 모의 trade 클라이언트** — `KIS_TRADE_*` 키, 모의 도메인 고정+assert, 주문(POST)·잔고(`inquire-balance`), 멱등 dedup. 데이터 클라이언트와 분리([ADR 0004]/[ADR 0006]).
4. **거래일 멱등 원장** — SQLite에 의도·처리한 거래일·주문 dedup. KIS 잔고=진실, 원장=의도.
5. **EOD 스케줄러** — 백엔드 내 APScheduler, 활성 스펙 1개를 영업일 EOD 트리거 → 기존 엔진으로 Trade(실테스트) 실행. 자가치유·실패 시 중지+표면화.
6. **활성 스펙 배포 UI** — 파이프라인을 단일 활성 자동매매 스펙으로 명시 활성화/해제, 상태·체결·잔고 표시.
7. **무인 E2E 실증** — 모의계좌로 수영업일 무인 가동, 상한가/유동성 미체결이 실제로 관측되는지(백테스트 대비) 확인.

### 예상 세션 수
6~10 (안전-critical · 신규 인프라라 작업 단위당 1~2)

### Phase 2 이후 (참고, 별도 계획)
- 실운영(go-live) — 별 ADR(추가 가드·한도·수동확인·감사) 전까지 금지
- 사용자 정의 노드 GUI 빌더 / 포트폴리오·매매 관리 대시보드

---

## 현재 진행 상태

- [x] 도메인 그릴링 + CONTEXT.md
- [x] ADR 3개
- [x] 노드 카탈로그
- [x] 구현 계획 (이 문서)
- [x] MVP 0 / 작업 단위 1 (프로젝트 골격 설정)
- [x] MVP 0 / 작업 단위 2 (노드 시스템 핵심 추상화)
- [x] MVP 0 / 작업 단위 3 (데이터 소스 추상화 + pykrx 구현체)
- [x] MVP 0 / 작업 단위 4 (노드 3개 구현 — KOSPI200 Source / 박스권 돌파 Filter / 결과 리스트 Output)
- [x] MVP 0 / 작업 단위 5 (FastAPI 백엔드 API — `POST /pipeline/run`, `GET /nodes`)
- [x] MVP 0 / 작업 단위 6 (프론트엔드 노드 캔버스 — React Flow + 라이브러리 패널 + 파라미터 폼 + 실행 버튼 + 결과 리스트)
- [x] MVP 0 / 작업 단위 7 (E2E 통합 검증 — 코스피200 → 박스권 돌파 → 결과 리스트로 실제 종목 발굴 성공)
- [x] **🎉 MVP 0 완료** — 노드 3개로 한국 주식 분석이 실제 동작
- [x] MVP 1 / 작업 단위 1 (Filter 노드 6개 추가 — 거래량 급증 / 외국인 순매수 / 기관 순매수 / 이평선 정배열 / N일 신고가 / 시가총액 범위; `DataSource.get_investor_net_buy`·`get_market_cap` 추상 메서드 추가, 외국인/기관은 공통 베이스로 추출. **외국인/기관/수급(DemandScore) 노드는 KRX 회원 인증 필요** — `KRX_ID`/`KRX_PW` 환경변수 설정 후 사용 가능. 미설정 시 안내 에러)
- [x] MVP 1 / 작업 단위 2 (Score 노드 3개 추가 — 거래량 점수 / 모멘텀 점수 / 수급 점수; 모집단 백분위 순위 × 100 패턴, `_PercentileScoreNode` 공통 베이스, 데이터 부족 종목은 NaN)
- [x] MVP 1 / 작업 단위 3 (Combine 노드 — 단일 `SetCombineNode` + `mode` 파라미터 AND/OR/DIFFERENCE/XOR; AND/OR는 N-입력, DIFFERENCE/XOR는 2-입력 강제; 컬럼 충돌 시 첫 번째 입력 우선)
- [x] MVP 1 / 작업 단위 4 (`ScoreThresholdFilterNode` — `column` ≥ `threshold` 통과; NaN은 자동 탈락; Score 노드와 페어링 패턴)
- [x] MVP 1 / 작업 단위 5 (Source 노드 2개 — `CustomTickersSourceNode` / `AllMarketSourceNode`; `DataSource.get_ticker_names`·`get_all_tickers` 추상 메서드 추가, PyKrx/FDR 어댑터에 구현)
- [x] MVP 1 / 작업 단위 6 (`ExcelDownloadOutputNode` — `filename` 경로에 xlsx 저장, `include_columns`로 컬럼 선택; openpyxl 의존성 추가)
- [x] MVP 1 / 작업 단위 7 (노드 파라미터 UI 개선 — JSON Schema 분류기 `classifyField` 추가; enum=`<select>`, array=`<textarea>` 줄바꿈/쉼표 split, nullable=빈 값→null, anyOf 처리)
- [x] MVP 1 / 작업 단위 8 (노드 결과 미리보기 — 노드 선택 시 `result.node_results[id]`를 ResultPanel에 표시. 자동 실행 미리보기는 MVP 1 이후로 미룸)
- [x] **🎉 MVP 1 완료** — 시나리오: 코스피200 박스권 돌파 AND 외국인 순매수 → 거래량 점수 정렬 → 상위 5개 → 엑셀 다운로드, 노드 조합으로 표현 가능
- [x] MVP 2 / 작업 단위 1 (메타 노드 인프라 — `ExecutionContext.reference_time` + `now()`; 모든 일반 노드 `_today()` → `context.now()` 마이그레이션; `PipelineSpec.reference_time` 필드로 API에서 시점 명시 가능; `MetaNode` docstring 갱신, 본격 인터페이스는 작업 단위 3에서)
- [x] MVP 2 / 작업 단위 2 (데이터 소스 캐싱 강화 — `CachedDataSource` 데코레이터: OHLCV/investor를 ticker별 누적 Parquet + sidecar JSON 메타로 fetched 범위 추적; main.py가 `FinanceDataReaderDataSource`를 wrap하여 `.cache/` 디렉토리에 저장; 메타 메서드는 base의 메모리 캐시 위임. SQLite 디스크 캐시는 향후 최적화)
- [x] MVP 2 / 작업 단위 3a (메타 노드 인터페이스 + 최소 Backtest — `MetaNode.run_meta(sub_runner, context)` 추상 인터페이스; `SubPipelineRunner(sub_spec, base_context).run_at(reference_time)`; Pipeline 엔진이 메타 노드 만나면 ancestor 그래프를 sub_spec으로 묶어 runner 전달; 최소 `BacktestNode`는 단일 시점에서 sub-pipeline 1회 실행 후 terminal 결과 반환; `NodeCategory.META` 추가)
- [x] MVP 2 / 작업 단위 3b (Backtest 시뮬레이션 엔진 — `BacktestParams` 확장: `start_date`/`end_date`/`max_positions`/`interval`/`entry_rule`(`next_day_open`/`next_day_close`/`limit_price`)/`entry_limit_pct`/`hold_days`/`stop_loss_pct`/`take_profit_pct`/`sort_by_column`, `model_validator`로 청산 규칙 최소 하나 + limit_price↔entry_limit_pct invariant; `DataSource.get_business_days` 추상 메서드 추가, PyKrx는 KOSPI 종합지수(`1001`) OHLCV 인덱스로, FDR은 `KS11`로 영업일 추출; 시뮬레이션 엔진은 영업일 캘린더 매일 순회하며 진입 큐잉(시점 t → 다음 영업일 진입)·청산 first-trigger 우선순위(`stop_loss` > `take_profit` > `time`) + `end_of_data` 강제 청산; 거래내역 DataFrame: 기본 9컬럼 + entry 시점 `score_*` 컬럼 보존; max_positions 풀 가득 시 신규 발굴 skip)
- [x] MVP 2 / 작업 단위 4 (Output 캔들 차트 노드 — `CandleChartOutputNode`: 입력 DataFrame의 각 ticker에 대해 OHLCV+이평선을 `ohlcv` nested 컬럼으로 부착, `period_days`/`ma_periods` 파라미터; 백엔드는 `OutputNode.run`을 override하여 입력 컬럼 보존 + 데이터 enrichment, 거래 컬럼(entry_date/exit_date/entry_price/exit_price)은 변형 없이 통과; 프론트는 `lightweight-charts` 도입, `ResultPanel`이 `ohlcv` 컬럼 감지 시 `CandleChartView`로 분기, ticker 셀렉터 + 거래 마커(▲매수/▼청산) 자동 표시; Backtest→CandleChart 한 그래프 통합 검증)
- [x] MVP 2 / 작업 단위 5 (대시보드 백테스트 결과 화면 — BacktestNode 출력에 `metrics` nested dict + `equity_curve` nested list 자동 부착: total_return / max_drawdown / win_rate / sharpe_ratio / trade_count / avg_return / avg_hold_days 7개 메트릭 계산, equity curve는 청산일 오름차순 누적 수익률 + drawdown 기록(균등 분할 가정); 프론트 `BacktestMetricsView`: 7개 메트릭 카드 + lightweight-charts 기반 equity curve(누적 수익률 라인 + drawdown area 별도 pane); `ResultPanel`은 ohlcv > metrics > 일반 표 우선순위로 자동 분기, metrics/equity_curve/ohlcv 컬럼은 표에서 자동 숨김)
- [x] MVP 2 / 작업 단위 6 (명시적 "실행" 버튼 + 메타 노드 예외 — 처음에는 500ms 디바운스 자동 미리보기로 구현했으나 후속 작업 단위 7에서 폐기. 명시적 실행 + 결과 캐시 모델로 통합)
- [x] MVP 2 / 작업 단위 7 (WebSocket 실시간 실행 + 협력적 중지 + 노드 상태 시각화 — `Pipeline.run_with_progress(callback, cancel_event)` 추가, BacktestNode 매 영업일 cancel 체크, CandleChartOutputNode ticker별 cancel 체크. `WebSocket /ws/pipeline/run` 엔드포인트(thread + asyncio.Queue 다리, 클라가 `{type:"cancel"}` 송신 시 cancel_event.set()). 프론트 자동 미리보기 폐기, `runPipelineStream`으로 전환. CanvasNode 카드에 status 테두리/배지(pending/running/done/error/cancelled). 헤더 실행↔중지 버튼 토글. `PipelineCanvasHandle.focusNode()`로 에러 노드 자동 panning + 선택. 실행 전 검증 `validatePipelineForRun`(입력 수/필수 파라미터). 연결 snap radius 70px, 노드 삭제 UX(Delete/Backspace + 사이드바 빨간 버튼). 헤더에 `reference_time` 날짜 입력 UI)
- [x] MVP 2 / 작업 단위 8 (데이터 소스 정비 — pykrx 1.0.51 → 1.2.8 업그레이드. main.py 기본 어댑터 FinanceDataReader → PyKrxDataSource(OHLCV/시가총액/지수 모두 정상). 외국인/기관/수급 노드는 KRX 회원 인증 필요 — `backend/.env` + `python-dotenv`로 KRX_ID/KRX_PW 관리, .env.example 템플릿 + .gitignore. PyKrxDataSource.get_investor_net_buy에 ticker별 fault tolerance: 미인증이면 첫 호출에서 명확한 에러, 인증 OK 상태에서 ticker 빈 응답이면 그 ticker만 skip)
- [x] **🎉 MVP 2 완료** — 백테스트 + 시각화로 전략 검증 가능 (KOSPI200 박스권 돌파 → 거래량 점수 정렬 → Backtest → 메트릭/equity curve, 또는 → CandleChart로 거래 시점 마킹 차트)
- [x] Phase 1 완성 / 작업 단위 1 (발굴 기록 DB — `DiscoveryPersistOutputNode`: SQLite `.cache/swing-trader.db`에 `table_name`별 별도 테이블 자동 생성. 스키마는 `(reference_date, ticker, name, extra)` 고정 + JSON `extra`로 가변 컬럼(score_*/filter_* 등) 보존. `INSERT OR REPLACE` upsert로 같은 `(reference_date, ticker)` 재실행 시 최신화. table_name은 `[a-zA-Z_][a-zA-Z0-9_]*` 정규식으로 검증해 SQL injection 방지)
- [x] Phase 1 완성 / 작업 단위 2 (보조 Filter/Score 5개 — `TotalScoreNode`(Dict[str,float] weights 가중합 → `score_total`, NaN 전파), `TradingValueThresholdFilterNode`(직전 avg_period일 close×volume 평균 ≥ min_value), `RSIRangeFilterNode`(period=14 단순 평균 RSI ∈ [min,max]), `GoldenCrossFilterNode`(short=5/long=20/within_days=5, 마지막 within_days+1 영업일에 short MA가 long MA를 상향 돌파한 적 있는지), `BollingerBreakoutFilterNode`(period=20/std_dev=2.0/direction=upper|lower). 17건 단위 테스트. 상장기간 Filter는 DataSource에 IPO date 추상 메서드 추가가 필요해 분리, 다음 작업 단위로 미룸)
- [x] Phase 1 완성 / 작업 단위 3 (종목 상세 카드 Output + 상장기간 Filter — 사용자가 Q4에서 두 작업을 묶기로 정정. **`StockDetailCardOutputNode`**: CandleChart 패턴(다중 ticker 입력 passthrough + `run()` override로 행별 `card` nested dict 부착), `metrics` 묶음 파라미터 = `["price","fundamental","indicators"]` 기본 + `demand` opt-in(KRX 인증 게이트 회피 — 기본 경로는 `get_investor_net_buy` 미호출). price=현재가/등락률/52주H·L, fundamental=시총/최근거래량, indicators=RSI(period)/이평(ma_periods), demand=외국인·기관 N영업일 누적. **`ListedPeriodFilterNode`**: `min_days_since_ipo`(기본 365), 상장일 미상은 보수적 탈락. **`DataSource.get_listing_dates`**: 추상이 아닌 base의 concrete 기본 구현 — early date부터 `get_ohlcv` 첫 거래일을 IPO 근사하는 deep module(Template Method)이라 pykrx/fdr/cached가 `get_ohlcv`만 구현하면 자동 동작, 어댑터 override·테스트 fake 마이그레이션 불필요. 프론트 `StockDetailCardView`(종목 셀렉터 + 묶음별 카드 섹션, 등락 빨강/파랑), `ResultPanel`은 ohlcv > **card** > metrics > 표 우선순위 분기. 백엔드 +23 테스트(321 통과). tsc 게이트 복구 — 기존 stale `.tsbuildinfo`가 가리던 미사용 선언 2건(api.ts/BacktestMetricsView.tsx) 제거)
- [x] Phase 1 완성 / 작업 단위 4 (UX 폴리싱 — 스코프는 묶음 질문으로 확정. **노드 역할 설명**: `registry.list_nodes()`가 클래스 *자체* `__doc__`(MRO 미상속, `inspect.cleandoc`)을 `description`으로 노출 — 카테고리 베이스 일반 설명 상속 방지하는 deep 단일 출처. docstring 없던/빈약했던 8개 노드(외국인·기관 순매수/볼린저/코스피200/백테스트/발굴기록DB/캔들차트/종목상세카드)에 사용자 대상 역할 docstring 추가. 프론트 `NodeMeta.description` + LibraryPanel 카드 2줄 요약·전체 title 툴팁 + ParameterPanel 헤더 pre-wrap 설명. **에러 배너**: ResultPanel의 에러 통째 치환 제거(마지막 성공 결과 유지) → App이 dismissable `role=alert` 배너 소유, `<pre>` pre-wrap으로 다중 줄 검증 에러 가독성. **결과 진행률**: 실행 중 결과 섹션에 X/N 노드 완료 + 실패 수 + progress bar(이전 결과 보이는 중에도 노출). **빈/실패 안내**: "실행 결과 없음"·"(빈 결과)"·선택 노드 미존재 문구를 진단 힌트(앞단 Filter 과엄격/기준일 데이터 부족, 노드 클릭해 단계 확인)로 교체. **단축키는 Q4에서 "미도입" 선택**으로 스코프 제외. 백엔드 +1 TDD 테스트(322 통과), ruff/tsc/eslint(변경 파일) green)
- [x] Phase 1 완성 / 작업 단위 5 (알림 노드 — `TelegramNotifyOutputNode`(Output/Notify). 디자인 묶음 질문 4개 전부 추천 채택: **토큰=`TELEGRAM_BOT_TOKEN` env**(KRX_ID/PW와 동일 .env+python-dotenv, PipelineSpec/sessionStorage/발굴DB에 평문 잔존 방지, 미설정 시 `NodeContractError`), **chat_id=노드 파라미터**(비밀 아님, 파이프라인별 채널), **컬럼 선택+고정 포맷**(`include_columns`(엑셀 노드 패턴 — 누락 시 에러)/`top_n`, `발굴 N건` + 행별 `name(ticker) · col=val`), **전송 실패=경고 로깅 후 passthrough**(네트워크/HTTPStatus 모두 `except` → `logging.warning`, 발굴 결과 안 버림 — 수급 fault-tolerance 패턴과 일관), **httpx를 main 의존성 승격**(dev→main, telegram sendMessage POST). `_format_message`는 순수 함수로 분리(HTTP 없이 테스트). +9 TDD 테스트(331 통과), ruff green)
- [x] **🎉 Phase 1 완성 완료** — 발굴 파이프라인을 노드 조합으로 정의 + 백테스트 검증 + 발굴 이력 DB + 종목 상세 카드 + 텔레그램 알림까지. 노드 라이브러리 ~26개
- [x] KIS 전환 후속 / KOSPI200 폐기 (2026-05-17) — `get_kospi200`(`DataSource` ABC/KIS/Cached)·`KOSPI200SourceNode`·pykrx 의존성·`.mst` 죽은 `is_kospi200` 필드를 **완전 제거**(pykrx 0). 1차로 `시가총액 상위 N`(per-ticker `get_market_cap`) 레시피를 도입했으나 라이브에서 KIS `EGW00201`(초당 한도, 924종목 스캔)로 실현 불가 판명 → **동일자 재개정**: KIS `.mst` 내장 KRX 시총규모 분류로 전환. 신규 **`MarketCapSizeFilterNode`**(`market_cap_size_filter`, `sizes:list[Literal[large,mid,small]]` 기본 `[large,mid]`≈293≈KOSPI200근사, 미분류/마스터부재 탈락, 컬럼 보존), `MasterRow.cap_size`(.mst part2[3], 캐시 v3), `DataSource.get_market_cap_size`(KIS=마스터 0콜, Cached passthrough). KOSPI200 근사 = `전체 시장`+`시가총액 규모` 레시피(API 0콜·레이트 한도 없음). 의존 fake 전수 마이그레이션 + 레시피 E2E. **ADR 0004 "재개정 — 2026-05-17 (동일자)" 절이 권위 출처.** 백엔드 380 통과·ruff clean.
- [x] KIS 회복력 — transient 재시도 (2026-05-17) — `KisClient`가 transient 패밀리 `{EGW00201, EGW00316, OPSQ1002}`에 지수 backoff+jitter 재시도(base 0.5s ×2 cap 8s, 5회; backoff 전 `raise_if_cancelled` 협력적 중지 단일 채널). per-ticker 전체시장 스캔 완주(콜드 1회 느림, parquet 웜). 핸드오프 `docs/handoffs/2026-05-17-kis-resilience-complete.md`(superseded), 권위=ADR 0004 "추가/개정(병렬 부하 검증)" 절.
- [x] KIS 동시 in-flight 캡 + UI 설정 모달 (2026-05-17) — `KisClient` 가변 in-flight gate(취소-aware 획득, K≥1 강제, 기본 2) + `set_limit`, 최소 범용 `SettingsStore`(JSON 영속) + `GET/PUT /settings`(StrictInt≥1), FE 헤더 ⚙→`SettingsModal`. 병렬 필터 무제한(gate 대기)·동시 KIS 요청 K 캡. 이슈 `.scratch/kis-parallel-concurrency/`, 권위=ADR 0004 "추가 — 동시 in-flight 캡" 절. 비차단 후속: 안정 최대 K 라이브 사정.
- [x] 메타-전용 상류 top-level skip (2026-05-17) — 메타 노드가 시점마다 재실행하는 상류는 top-level 1회 실행이 낭비 → 비-메타 종착점으로 가는 meta-free 경로 없는 노드를 skip(`Pipeline._compute_skip_set`, 메타=cut), `skipped` WS 이벤트 + FE 안내. 이슈 `.scratch/backtest-redundant-upstream/`, 권위=ADR 0001 "추가 — 메타-전용 상류 … skip" 절.
- [x] 실행 진행 UX 개편 (2026-05-17) — 메타 워크플로는 노드-카운트 진행 무의미 → 백테스트 `business_days` 일자 진행을 단일 채널로 발행(`node_progress`에 `unit` 추가, 기본 "종목"/백테스트 "일"), 전체 요약은 상단 헤더(메타→일자, 비-메타→노드-카운트), skip 집계 회귀 흡수. 이슈 `.scratch/execution-progress-ux/`, 권위=ADR 0001 "진행 표시 귀결" 절.
- [x] Phase 2 설계 확정 (2026-05-18) — grill-with-docs 2라운드로 Trade 노드 3모드(백테스트/실테스트/실운영)·공유 규칙 엔진·무인 일일 EOD 데몬·KIS 모의계좌 진실원본·모의 전용 하드가드(실운영 코드경로 0) 확정. **[ADR 0005](adr/0005-trade-node-three-modes-and-autotrade-daemon.md)·[ADR 0006](adr/0006-paper-only-hard-guard-live-blocked.md)** 작성, CONTEXT.md "Trade 노드(3 실행 모드)" 글로서리 갱신, 본 문서 "Phase 2" 절에 작업 단위 7개 분해.
- [x] backtest-marketcap-lookahead/01 — `get_market_cap` point-in-time 수정 (2026-05-23) — `시가총액 범위` 필터가 KIS `inquire-price` 현재 스냅샷을 써 모든 과거 시점이 *오늘* 시총이던 look-ahead(1번 원칙 위반). `get_market_cap`을 `DataSource` 베이스 Template Method(수정종가 × `.mst` 발행주식수)로 재구성, `CachedDataSource`가 별도 override 없이 캐시된 `get_ohlcv` 자동 재활용. 정확도: 액면분할·무상증자는 수정주가가 흡수해 정확, 유상증자·자사주만 잔차. KIS `.mst` 발행주식수 오프셋(KOSPI 114·KOSDAQ 109, 천 단위×1000)은 실데이터 probe로 단위 함정 포함 검증. 죽은 `inquire-price` 코드 제거. 이슈 `.scratch/backtest-marketcap-lookahead/`, 권위=ADR 0004 "추가 — 2026-05-22". 백엔드 517 통과·ruff clean. 비차단 후속: 라이브 정직검증(실제 KIS로 과거 두 시점 `get_market_cap` 호출 → 값 다른지 확인).
- [x] filter-node-e2e/01 — 필터 노드 look-ahead 부재 회귀 매트릭스 (2026-05-23) — 백테스트 sub-pipeline이 매일 재실행하는 13개 시점 의존 필터에 1번 원칙 위반이 더 있는지를 사람 눈에 의존하지 않고 잡는 회귀 게이트. **`CutoffDataSource(base, cutoff_date)`**: 시점 인자 메서드(`get_ohlcv`/`get_investor_net_buy`/`get_business_days`) cutoff clip + 빈 범위 단축, `.mst` 메타 5개 passthrough. `get_market_cap`은 베이스 Template Method가 `self.get_ohlcv`를 호출해 wrapper override 없이 자동 clip — deep module 패턴 단위 테스트 7로 회귀 박힘. **통합 매트릭스**: `backend/tests/integration/test_filter_lookahead.py` 13필터 × 10 cutoff_dates(2022-01-01~05-31 시드 고정), `@pytest.mark.integration` 마커로 일반 `pytest`에서 자동 deselect, 모집단 session-scope(`전체 시장`+`시가총액 규모(대형+중형)` ≈ 290종목). KRX 인증 미설정 시 foreign/institution 자동 skip. fixture finalize로 `.scratch/filter-node-e2e/report.md` 자동 생성. **정직검증 결과**: 실 KIS 매트릭스 11 PASS + 2 SKIPPED (8분 01초), report=**PASS** — 현재 시점 코드 경로상 look-ahead 누설 0건. `market_cap_range_filter` 회귀 게이트가 박혀 직전 픽스 보호. 이슈 `.scratch/filter-node-e2e/`. 백엔드 525 unit 통과 + 13 integration deselected·ruff clean. 비차단 후속: KRX 인증 환경에서 foreign/institution 재실행 (코드 변경 불요).
- [x] claude-canvas-sync/01 — 백엔드 워크스페이스 저장소 API (2026-05-24) — Claude–Canvas 협업 채널의 최저층. `Workspace = {namespace, name, spec: PipelineSpec, label?, description?, created_at, updated_at}` + `WorkspaceStore`(SettingsStore 패턴 — atomic write·threading.Lock·손상 회복) + `.cache/workspaces/{namespace}/{name}.json` JSON 파일 트리 + 4 라우트(`PUT/GET/DELETE /workspaces/{ns}/{name}`, `GET /workspaces?prefix=`) + `namespace ∈ {user,claude}` 화이트리스트 가드 + `name ~ [a-zA-Z0-9_-]+` 정규식 가드. 11 사이클 tdd red→green + lifespan smoke로 정직검증. 백엔드 545 통과, 변경 파일 ruff clean. 권위 출처=[ADR 0007](adr/0007-claude-canvas-workspace-sync.md), CONTEXT.md "워크스페이스 동기화" 절 entry. 비차단 후속: 슬라이스 2(프론트 import + `claude/*` read-only) 진입 가능.
- [x] claude-canvas-sync/02 — 프론트 워크스페이스 import 토글 + `claude/*` read-only (2026-05-24) — 헤더 `WorkspaceMenu` 드롭다운(두 `<optgroup>` `user/*` / `claude/*` + 상단 *"드래프트 (저장 안 됨)"* + 💾 저장 버튼), 캔버스 read-only 풀 패키지(opacity 0.85 + 헤더 배너 + 편집 props 비활성 + [내 캔버스로 복제] in-line). `pipelineSpecToCanvas` 역변환(위상정렬 longest-path 깊이 기반 grid 배치) + `workspaces` API 클라이언트 4 함수 + `nextAvailableName` 충돌 회피. 4 그릴 결정(드롭다운 두 그룹·dirty modal·풀 패키지·동일 이름 suffix). 11 vitest 신규(`nextAvailableName` 4 + API 클라이언트 4 + `pipelineSpecToCanvas` 3), 전체 40 통과, tsc -b --force clean, eslint·vite build clean. **권위 출처**: [ADR 0007](adr/0007-claude-canvas-workspace-sync.md) 결정 4번 + `.scratch/claude-canvas-sync/issues/02-frontend-workspace-import-readonly.md` 그릴 절. 비차단 후속: 라이브 검증(사용자 브라우저 손), 슬라이스 3(`/ws/workspaces` 실시간 푸시) 진입 가능.
- [x] claude-canvas-sync/03 — `/ws/workspaces` 실시간 푸시 + 토스트 (2026-05-24) — 백엔드 `WorkspaceBroker` in-process pub/sub(asyncio.Queue + loop.call_soon_threadsafe worker-thread bridge) + `WorkspaceStore(..., broker=)` 옵션으로 put/delete 후 publish + `@router.websocket("/ws/workspaces?prefix=")` 라우트(잘못된 prefix close 1008). 프론트 `subscribeWorkspaces(prefix, onEvent)` 함수(자동 backoff 재연결 1→2→4→8s cap) + `WorkspaceToast` 단일 슬롯 컴포넌트(8s 자동 dismiss, open/reload variant 분기) + App.tsx 두 ns 구독 + 이벤트 핸들러(현재 보던 거 매치 + claude/* → 자동 갱신, user/* → 토스트 "다시 로드" 사용자 편집 보호, 그 외 → 토스트 "열기"). 5 그릴 자율 결정(토스트 정책·이벤트 스키마·재연결·구독 필터·사용자 보호). 백엔드 552 통과(+7 신규: broker 3·store-broker 2·WS 2), 프론트 40 통과 + tsc/eslint/vite build clean. 비차단 후속: 라이브 검증(두 브라우저 탭 PUT 동기화), 슬라이스 4(가설 1·2번 첫 활용) 진입 가능.
- [x] claude-canvas-sync/04 — 가설 1·2번 첫 활용 (2026-05-24) — `backend/scripts/seed_claude_hypotheses.py` 신규(idempotent 시드), `.cache/workspaces/claude/h1-breakout-momentum.json` + `h2-golden-cross-foreign.json` 푸시. 5 그릴 자율 결정(2024-01~2025-12 기간 / max_positions=5 / 메트릭 매트릭스 한 화면 비교 OOS / 결과 영속 분리 / 명명 규약 튜닝 사이클). 매트릭스 비교 UI는 OOS — 기존 `BacktestMetricsView`로 한 가설씩. 라이브 검증은 사용자 책임(backend+frontend 띄워 헤더 드롭다운 → Claude 캔버스 그룹에서 선택 → 실행). 가설 2는 `KRX_ID`/`KRX_PW` 설정 후 외국인 데이터 동작.
- [x] **🎉 claude-canvas-sync 트랙 완성** (2026-05-24) — 슬라이스 1·2·3·4 모두 done. 사용자 원 질문(*"스윙 매매 전략 워크플로우 + Claude가 웹에 직접 워크플로우 작성 연동"*) 답: 백엔드 저장소 + 프론트 import + 실시간 푸시 + 가설 1·2 시드까지 박힘. 권위 출처 = [ADR 0007](adr/0007-claude-canvas-workspace-sync.md).
- [x] result-download/01 (2026-05-24) — 결과 패널 📥 JSON 다운로드 버튼 + workspaceName 슬러그 파일이름. frontend memory → 사용자 파일 → Claude Read tool 분석 경로 (commit 4cb7864).
- [x] spawn — kis-investor-endpoint fix (2026-05-25) — KIS endpoint `FHKST01010900` → `FHPTJ04160001` 교체 + 백만원→원 단위 변환 + cache 디렉토리 v2 bump. ADR 0004 "추가 — 2026-05-25". 외국인/기관 데이터가 `KIS_DATA_APP_KEY/SECRET`만으로 작동 (commit 6231d2d).
- [x] spawn — market-trend-filter/01 (2026-05-25) — `market_trend_filter` 노드 + `DataSource.get_index_ohlcv` 추상 메서드 신설. 시장 와이드 KOSPI/KOSDAQ 지수 MA 조건 (commit 47db3f5).
- [x] hypothesis-tracking 1차 (2026-05-25) — Claude–Canvas 협업으로 가설 1·2·3·4·5·6·7·8X·8b *9개 가설* 시드/실행/분석. **추세/약세 시기 보완 포트폴리오 완성**: 가설 7(추세 시기 +16.14%/1년) + 가설 8b(약세 시기 +2.61%/1.5년, *2024 진입 14건* — 다른 가설 0건 함정 해소). 시그널 자체로 시기 자동 토글 — 적응형 layer 없이 robust. 권위 출처 = [.scratch/hypothesis-tracking/01-h1-h3-h4-analysis.md](../.scratch/hypothesis-tracking/01-h1-h3-h4-analysis.md).
- [x] OOS 검증 시도 (2026-05-25) — 가설 7·8b를 2020-2023 기간에 시드 PUT 후 실행 → **거래 0건**. 진단 4건으로 *KIS API 과거 OHLCV fetch 한계* 확정 (all_market+size→RSI[0,100]이 99종목 중 1~3건만 통과). 가설 7·8b는 *2024-25 한정* robustness만 검증 — *진짜 OOS는 데이터 인프라 강화 후*. spawn_task #3 (KIS 과거 OHLCV fetch 강화)로 분리.
- [x] spawn — OHLCV cache poisoning fix (2026-05-25, commit 2184afa) — Root cause **메인 세션 가설(KIS 페이지네이션 함정) 정정**: 진짜 원인은 `CachedDataSource._write_meta`의 *합집합 메타 정책*. 여러 호출의 fetched range를 단일 [min, max]로 박아 *호출 사이 물리적 gap이 cache hit 빈 슬라이스로 영구화*. KIS endpoint는 *backward 100영업일 정상* (라이브 5 case 확정). Fix: 메타 스키마 `fetched_intervals` 호출 단위 interval list / cache hit = 단일 interval 풀 커버 / 병합 = 겹침·1day 인접 자동 / `.cache/ohlcv_v2 / investor_v3 / index_ohlcv_v2` 디렉토리 bump. 페이지네이션 코드 무수정. 검증: 진단 3 (0→1/1), 진단 4 (1/99→86/86 등), H7 gc·foreign 2024-06-15 (0·0→20·2), pytest 580 passed. 권위 출처 = ADR 0004 "추가 — 2026-05-25 OHLCV fetch fix" 인라인 + `.scratch/kis-ohlcv-fetch/issues/01-historical-ohlcv-cache-poisoning.md`.
- [x] Phase 2 작업 단위 S1~S5 (~2026-05-25) — 모의 단발 진입(S1) / 공유 규칙 엔진 추출 + 청산 관리(S2) / 멱등 원장 + 자가치유(S3) / EOD 스케줄러(S4) / 활성 스펙 배포 UI(S5). 코드 산출물: `nodes/rule_engine.py` + `nodes/sim_adapter.py` + `autotrade/ledger.py` + `autotrade/scheduler.py` + `api/autotrade.py` + frontend `AutotradeModal.tsx` + `TradeMonitorModal.tsx`. 권위 출처 = [ADR 0005](adr/0005-trade-node-three-modes-and-autotrade-daemon.md) + [ADR 0006](adr/0006-paper-only-hard-guard-live-blocked.md). 이슈 = [.scratch/phase2-autotrade/issues/01·02·03·04·05](../.scratch/phase2-autotrade/issues/).
- [x] README + LICENSE (2026-05-30, `b8e68da`) — 저장소 첫인상 문서(핵심 아이디어·빠른 시작·`backend/.env` 표·안전 원칙·프로젝트 구조) + MIT LICENSE.
- [x] **전황(『대형주 추세추종』) 방법론 트랙 — ADR 0008 슬라이스 1~8** (2026-05-31 ~ 06-10) — 위 "다음 분기점 (F)"의 실행. 설계 PRD + 이슈 9건(`264b05e`)에서 시작해 매매 규칙을 **4역할(발굴/퇴출/타점/청산) 노드 파이프라인**으로 재구성하고 상태 이월(watchlist/positions)은 메타노드가 맡는 구조를 확립. 권위 출처 = [ADR 0008](adr/0008-rule-pipelines-and-watchlist-state.md)(슬라이스별 결정 절), 이슈 = [.scratch/jeonhwang-method/](../.scratch/jeonhwang-method/PRD.md).
  - **신규 노드**: 상대강도(`c0879d2`)·변동성(`79af18a`)·변동성 비율(`d5aed29`) Score, 이평선 기울기(`d7ec339`)·종가 이평선 위치(`374d76d`) Filter, `ScoreThreshold` lte 비교(`2f1e8c6`).
  - **슬라이스 1·2 (인프라 + 퇴출 역할)**: 메타노드 역할별 sub-pipeline 분리 + `ExecutionContext` watchlist/positions 주입 채널(`d1b09e8`), 엔진의 watchlist 이월 + 하루 1스텝 4역할 순서(`fb37b2e`, `62bc8ed`), 전황 v1 시드(`a6526dd`·`f8ace08`).
  - **슬라이스 3 (청산 노드화)**: `LIQUIDATION` 카테고리 + `liquidation_signal` 노드(`693001a`) + 엔진 체결 통합(`2e9f1b6`), 시황 게이트 타점 배선(`6f41e5b`).
  - **슬라이스 4 (비중)**: 변동성 반비례 배율 `size_weight_score` + 계좌 10% 차단기(종가 MTM 최후체크) — 배율 산출=노드 / 자본 곱하기=엔진 경계(`005b2f5`).
  - **섹터 ④⑤**: `.mst` 업종 분류(`get_industry`) + 업종지수 정배열 `sector_trend_filter`(`03f293e`), 전체 시장 업종 상승률 순위 `sector_momentum_filter`(`c5f5901`). ADR 0004 "추가 — 2026-06-04".
  - **⑥ LLM 이슈층**: `.env` 템플릿(`31f0ccc`) → DART 공시 어댑터(`43dcfe9`, 라이브 검증) → `issue_score` 노드(`a851d27`) → `claude -p` 판단기 + [ADR 0009](adr/0009-llm-issue-node-cached-nondeterminism.md)(`ee8ca64`) → 6층 완전체 시드 `jeonhwang-6layer-v1`(`2362d63`).
  - **슬라이스 5 (청산 = 책 충실)**: 추세추종 일반론으로 청산을 덮은 오류를 **사용자 지적으로 정정**(`9a3d744` → `4a77dcc`) — 짧은 익절 빈도 누적이 책 손익비. ADR 0008 슬5.
  - **슬라이스 6~8 (진단 계측 + 진입품질)**: `metrics`와 분리된 `diagnostics` 컬럼(exit 분포·손익비·funnel·분기별) 도입 + 타점 골든크로스 반증·손절 3→5%(`175d2f9`), 과열/끝물 제외 A35 확정·20선 막기 및 섹터 cap 폐기(`a0e516f`·`ea3bb0d`·`eef1917`) = **Adaptive 전황식**.
  - **2022 OOS + 시황 게이트 OFF 반증**(`4d08e0e`·`32cd8ec`·`933c1c4`) — 게이트를 끄니 capital +11.88%→−12.14%, MDD −9.48%→−22.55%. A35 채택 근거를 *수익 → 계좌 보존*으로 정정(ADR 0008 2026-06-10 개정).
- [x] **사용 모델 전환 — 앱 내 AI 패널 슬라이스 1** (2026-06-10 ~ 06-11) — "검증 루프의 주인공이 사용자가 아니라 Claude 세션이 돼 있었다"는 사용자 정정에서 출발. 설계 스펙(`5189355`) → Agent SDK 스파이크(`3153fbb`) → `RunHistory`·스냅샷·도구 6개·`/ws/chat`·`ChatPanel` 순으로 16태스크 TDD. 권위 출처 = [ADR 0010](adr/0010-in-app-ai-panel.md)(ADR 0007 개정 포함). 핵심 발견 둘: SDK `options.env`는 **병합**이라 키 제거가 무효(`os.environ.pop`이 실효) / `allowed_tools`는 승인 목록일 뿐이라 내장 도구 차단은 `tools=[]` + `strict_mcp_config`(`c64d72e`). 라이브 시나리오 스모크 6/6(`518e109`).
- [x] **캔버스 스코프화** (2026-06-12) — UI 스모크에서 "이 런이 어느 캔버스 것인지 아무도 모른다"가 드러나, 작업 데이터 전부를 **캔버스 키**(`user/*`·`claude/*`·`draft`)에 바인딩. RunHistory 키 바인딩 + JSONL 영속(`08090a1`), AI 대화 캔버스별 스레드 + SDK resume 키별(`6fd36de`·`162c523`), Trade Monitor 키별 IndexedDB 슬롯 + 소유권 가드(`23395e7`·`db4618d`), `/ws/chat` dual-pump 턴 중단(`4218064`), 미캐시 사전 점검 `POST /pipeline/cache-coverage`(`9210c00`) + "KIS 실호출" label(`532e382`). 스펙 = `docs/superpowers/specs/2026-06-12-canvas-scoping-design.md`, ADR 0010 개정(`6873ed8`), 라이브 수용 5/5(`f1eb660`).
- [x] 전황 최근 3개월 검증 기록 (2026-07-05, `3cc7bfc`) — 2026 Q2 구간 재검증 결과를 `.scratch/`에 기록(슈퍼 불장 소외·방어 유지). 코드 변경 없음.
- [x] **StreamSets UX 비교 → 설계 중재 이식** (2026-07-10) — 상용 파이프라인 도구와의 갭 분석 8영역을 "정책 축=현행 유지, 관측 축=속성만 얇게 이식"으로 판정(`62290ee`). 이식분: 비파괴 덮어쓰기 저장(사용자 PUT도 스냅샷 백업, `2ef1a40`) · 즉시 피드백 묶음(드래그 시점 연결 차단·사이클 검출·필수 표식·정렬 버튼·행수 배지 + 노드 ID 충돌 수리, `205a60e`) · 편집 중 상시 검증 배지 + Trade 파라미터 그룹 접기(`3a3d7f8`) · **실행 이력을 사용자 1급 객체로 승격**(저장 전량화 + `spec_nodes` 스냅샷 + `GET /run-history` + 헤더 🕘 모달, LLM 컨텍스트 보호는 read-time 투영으로 이동, `09f1013`). 기각 목록은 ADR 0010 "부록 — 비도입 목록"에 근거와 함께 박음(`2d58ce0`).
- [x] 실행 이력 × Trade Monitor 통합 (2026-07-11) — "스펙 스냅샷 텍스트는 이해 어렵다 / 재실행하면 모니터가 덮인다"는 사용자 피드백. `spec_edges` + `daily_node_counts`를 런 레코드로 승격(`60ef900`)하고 라이브 스트림과 과거 런을 한 모달로 합침(과거 런의 플로우를 read-only 미니 캔버스로 렌더, `2bbe8be`). ADR 0010 개정(`c98872f`).
- [x] AI 대화 다중화 + draft 서버 미러 + 설정 확장 (2026-07-11) — 캔버스 키당 대화 N개(세션ID로 재개) + draft 캔버스의 서버 미러로 AI가 미저장 캔버스를 읽고 고침(`cc2cbb4`), Windows `uvicorn --reload`에서 CLI 스폰이 죽던 결함을 SDK 전용 루프 스레드로 구조 수리(`f98352f`), AI 모델 selectbox(`4cb09bd`)·웹에서 Claude 연결(`616b2e6`). ADR 0010 개정.
- [x] **프로덕트 레벨 업그레이드 트랙 (벤치마크 기반, 이슈 01~11)** (2026-08-17 ~ 08-18) — 경쟁 제품 리서치 + 현행 인벤토리 → 두 심의위원(제품/UX · 분석 신뢰성) 중재로 9개 작업 확정. PRD = [.scratch/product-benchmark/PRD.md](../.scratch/product-benchmark/PRD.md).
  - [01](../.scratch/product-benchmark/issues/01-metrics-honesty-and-benchmark.md) **백테스트 지표 정직성 수술** — 일별 MTM 자산곡선을 진실원본으로, 미실현 포함 MDD·연율화 샤프·CAGR·소르티노·칼마·profit_factor·exposure, 코스피 벤치마크 병기(초과CAGR·베타·알파), `metrics_version: 2` + 옛 값 개명 보존. 거래 레코드 골든 회귀 게이트로 **시뮬레이션 불변**을 기계가 보장(`9a607af`·`483b67c`). 권위 출처 = **[ADR 0011](adr/0011-backtest-metrics-v2-daily-mtm.md)**.
  - [02](../.scratch/product-benchmark/issues/02-canvas-editing-ux.md) **캔버스 편집 UX** — `liquidation` 카테고리 복구(카테고리 단일 출처 `node-categories.ts`, `6c2991c`) · 노드 팔레트 검색 + 더블클릭 추가(`d232803`) · undo/redo(`4b49320`) · 복제·복붙(`081f9a6`) · 단축키 모달 `?`(`39e5f13`) · 미니맵 + 패널 접기/리사이즈(`6490920`).
  - [03](../.scratch/product-benchmark/issues/03-slippage-and-assumptions.md) 슬리피지 파라미터(기본 0.0 = 기존 결과 동일) + **백테스트 가정 고지 배너**(거래비용·체결·생존편향·지표 기준, `d78ecdf`·`eec5f99`).
  - [04](../.scratch/product-benchmark/issues/04-diagnostics-view-and-table-sort.md) diagnostics 전용 뷰(퍼널·청산사유·손익비·분기) + 결과/이력 표 정렬(`64f1794`) — 이미 산출되던 진단이 원시 JSON으로 새던 것을 화면으로.
  - [05](../.scratch/product-benchmark/issues/05-design-tokens-and-dark-mode.md) 디자인 토큰 + 다크 모드 3택 + 전역 에러 바운더리 + 앱 메타(`08aef80`). 색 리터럴은 `tokens.css`·`theme.ts`에만 — 회귀 고정 테스트.
  - [06](../.scratch/product-benchmark/issues/06-monthly-returns-and-experiment-counter.md) 월별·연도별 수익률 표 + 드로다운 구간 표 + 실험 카운터·과최적화 배지(`b2ee07b`).
  - [07](../.scratch/product-benchmark/issues/07-node-bypass-toggle.md) **노드 우회(bypass) 토글** — `NodeSpec.disabled` + pass-through + 자동매매 활성 스펙 거부 가드(`d723a0f`). "정확히 한 비트만 다른 두 스펙"을 기계가 보장(통제 변인 관리).
  - [08](../.scratch/product-benchmark/issues/08-run-compare-and-spec-diff.md) 런 A/B 비교 + 스펙 diff(`413ba8e`) — v1/v2 혼합 비교는 UI가 차단.
  - [09](../.scratch/product-benchmark/issues/09-docs-alignment.md) **문서 정합**(이 항목) — ADR 0011 신규, 노드 카탈로그를 레지스트리 기준(43개)으로 재생성, 본 계획서 2026-05-25 이후 공백 보충, README 갱신.
  - [10](../.scratch/product-benchmark/issues/10-conversation-id-collision.md) AI 대화 ID 충돌 수정 — 단조 시계 + 랜덤 접미(`a30690f`). [11](../.scratch/product-benchmark/issues/11-edges-not-rendered-after-reload.md) 드래프트 엣지 지연 복원 워크어라운드 제거(`c7fbfdc`, 원인은 비-compositing 프리뷰 탭).
- [x] **다중 사용자 전환 트랙 (두 평면 경계, 이슈 12~18)** (2026-08-18) — "여러 사람이 써도 되는 형태"로 올리는 트랙. 읽기 전용 [감사](../.scratch/product-benchmark/multiuser-audit.md)로 단일 사용자 가정이 박힌 지점을 전수 수집한 뒤, **KIS 증권 자격은 사용자별로 쪼개지 않는다**(서버가 타인의 증권 자격을 지지 않는다)를 축으로 앱을 **분석 평면(사용자별 격리) / 거래 평면(소유자 전용)** 두 평면으로 갈랐다. PRD = [.scratch/product-benchmark/PRD-multiuser.md](../.scratch/product-benchmark/PRD-multiuser.md), 권위 출처 = **[ADR 0012](adr/0012-two-plane-multi-user-boundary.md)**(+ [ADR 0007](adr/0007-claude-canvas-workspace-sync.md)·[0010](adr/0010-in-app-ai-panel.md) 개정).
  - [12](../.scratch/product-benchmark/issues/12-web-claude-auth.md) **Claude 재연결을 웹 안에서 완결**(`96376a1`) — 상태 확인 2단 분리(싼 `auth status --json` 기본 / 비싼 `claude -p` 실호출은 [호출 테스트] 명시 클릭), 채팅 401 → [연결 복구] 카드 → 설정 모달 해당 섹션 스크롤, `setup-token` 명령 복사 + 토큰 붙여넣기 절차. 서버가 `setup-token`을 스트리밍하지 못하는 이유(raw-mode TTY 요구)를 실측해 코드 주석에 고정.
  - [13](../.scratch/product-benchmark/issues/13-auth-and-session.md) **인증·세션 + 전 경로 게이트**(`798404b`·`b4f4c5d`·`c4cb3b5`, 보안 리뷰 봉합 `9979039`) — `accounts/` 신설(scrypt 해시·서버측 세션 파일·owner/member), **거부가 기본값인 순수 ASGI 게이트** 하나가 HTTP·WS를 같은 자리에서 판정(공개 경로 5개뿐, 테스트가 그 집합을 단언). 감사가 찾은 무인증 구멍 3건(콘솔 창 띄우기·런 전량 반환·broker 전체 브로드캐스트) 동시 봉합. 리뷰에서 **인가 fail-open**(`root_path` 미제거로 소유자 전용 판정이 빗나감)·인증 타이밍 오라클(212ms vs 0.00ms)을 잡아 수리.
  - [14](../.scratch/product-benchmark/issues/14-per-user-isolation.md) **분석 평면 사용자별 격리 + 이관**(`b2e54e3`·`f053560`) — 워크스페이스·실행 이력·AI 대화·스냅샷·개인 설정·발굴 DB·파일 출력을 `.cache/users/<id>/` 아래로. 기존 전역 데이터는 **소유자 첫 접근 시 1회 멱등 이관**(마커 `.migrated-from-global.json`, 유실 0건, 발굴 DB는 원장 동거 탓에 복사 후 원장 테이블 prune). 시장 데이터 캐시는 **공유 유지**(쪼개면 KIS 호출 N배). 파일 쓰기 노드는 사용자 디렉토리 밖으로 못 나간다. 프론트도 사용자 축(draft 캔버스·런 결과·Trade Monitor).
  - [15](../.scratch/product-benchmark/issues/15-trading-plane-owner-only.md) **거래 평면 소유자 전용**(`0379a0c`) — 게이트의 `/autotrade` 메서드 무관 서브트리 + 라우터 `require_owner` + REST/WS 공통 실행 전 판정 + `TradeNode` 안 마지막 방어선(`actor_is_owner is False`, `None`=스케줄러는 통과) 겹겹. 원장은 전역 1벌, `max_inflight`는 소유자만.
  - [17](../.scratch/product-benchmark/issues/17-deployment-readiness.md) **프로덕션 기동·단일 오리진·실행 공정성**(`0fc65eb`, 이슈 16 흡수) — 백엔드 하나가 프론트 빌드까지 서빙(`ApiPrefixMiddleware`가 Vite 프록시 rewrite와 동형, 정적은 `Mount`가 아니라 라우트라 전수 게이트 테스트가 유지됨), `serve.py`가 **워커 1개 고정·`--workers` 거부**, 기본 바인드 `127.0.0.1` + 비루프백 기동 경고, **사용자당 동시 실행 1건**(429 `run_slot_busy` / WS는 핸드셰이크 후 `fatal` — 이유가 사라지지 않게). `.\run.ps1 -Prod [-BindHost]`.
  - [18](../.scratch/product-benchmark/issues/18-docs-multiuser.md) **문서 정합**(이 항목) — ADR 0007의 거부 대안 "인증·인가 도입" 철회 개정, **ADR 0012 신규**(두 평면 경계·거부한 대안·알려진 한계), ADR 0010 단일 사용자 전제 개정, README(첫 실행 부트스트랩 ⚠️**데이터 이관 경고**·사용자 추가·역할표·Claude 재연결), 본 계획서 갱신.
- [ ] Phase 2 S6 (무인 E2E 실증, ready-for-human) — KIS 모의계좌 수 영업일 무인 가동 + 백테스트 대조 리포트. 코드 산출물보다 *운영 관찰·대조 리포트*가 결과물. **사용자 운영 액션이 주된 작업** (Claude 분 단위 도움 제한적). 분석 트랙 결과로 *가설 7(추세 시기 +16.14%)이 활성 스펙 유력 후보*. 이슈 = [.scratch/phase2-autotrade/issues/06](../.scratch/phase2-autotrade/issues/06-unattended-e2e-validation.md).
- [ ] **다음 분기점 (2026-05-25 시점 기록 — (F)는 위 전황 트랙으로 실행 완료)**: (A) **가설 7·8b OOS 재실행** — spawn #3 머지로 fetch 가능해짐. h7-oos-2020-2023 / h8b-oos-2020-2023 워크스페이스 실행 → 다운로드 → 분석. *진짜 robust 확정 또는 부정*. 새 cache 빈 상태라 콜드 1회만 느림. (B) **Phase 2 S6 (무인 E2E 실증)** — 평행 진행 가능. 가설 7을 KIS 모의계좌 활성 스펙으로 배포 + 수 영업일 무인 가동 + 대조 리포트. (C) 적응형 layer 슬라이스 — 시장 상태 감지 + 가설 7/8b 자동 토글 (OOS robust 확정 후). (D) 메트릭 매트릭스 비교 UI — 가설 비교 사용성. (E) backtest-trade-modal-empty WIP 정리 — 부채 청산 (선택). (F) **전황 방법론 구현** — [`.scratch/jeonhwang-method/`](../.scratch/jeonhwang-method/PRD.md)(PRD + 이슈 01~09). ready-for-agent **01 상대강도(지수대비) Score → 02 변동성 Score → 04 전황 가설 파이프라인 시드**(04는 01·02 blocked-by), 03 수동입력 Source는 독립. 확장 05~09 = needs-triage/needs-info·ready-for-human. 출처 = grill-with-docs 2026-05-30 + 메모리 reference_book_daehyungju_trend.md.
- [ ] **비차단 후속(소규모)** — ① 안정 최대 동시 in-flight K 라이브 throwaway-하니스 사정(현 기본 2). ~~② `market_cap_range_filter` parquet 미캐시 콜드 ~75s — 디스크 캐시/가드/deprecate 중 택1(원칙은 `시가총액 규모`로 대체).~~ ✅ ② 해소(backtest-marketcap-lookahead/01 — `get_market_cap`이 캐시된 `get_ohlcv` 재활용 경로로 합성). ③ 콜드 첫 스캔 일반 지연(parquet 웜 이후 빠름). ①·③은 ADR 0004 "개정(병렬 부하 검증)" 한계 절 기록.

---

## 다음 세션 시작 가이드

새 세션이 시작될 때 다음 순서로 컨텍스트 복구:

1. **[CONTEXT.md](../CONTEXT.md)** 읽기 — 도메인 모델, 노드 시스템 추상화, 핵심 원칙
2. **[node-catalog.md](node-catalog.md)** 읽기 — 어떤 노드를 만들 것인지
3. **이 문서의 "현재 진행 상태"** 확인 — 어디까지 됐는지
4. **현재 MVP의 다음 작업 단위** 진행
5. 작업 완료 시 "현재 진행 상태" 체크박스 업데이트

세션 종료 시 반드시 "현재 진행 상태" 섹션을 최신화할 것.
