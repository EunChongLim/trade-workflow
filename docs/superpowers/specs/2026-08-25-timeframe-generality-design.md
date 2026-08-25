# 최종 설계 결정문 — intraday(분봉) 지원: "정직 가드 우선" 백본 + 접목 하이브리드

**결정일**: 2026-08-25 / **상태**: 채택 (ADR 0013·0014로 성문화 예정)
**심사 합의**: 정직성 렌즈 C(8.5) 추천, 비용 렌즈 A(7) 추천(단, C의 '가드 먼저' 순서 접목 조건), 제품 렌즈 C(7) 추천(단, 접목 2건 필수 조건). 2/3 렌즈가 C 백본을 지지하고, A 추천 렌즈조차 C의 순서를 필수 접목으로 요구했다.

---

## ① 결정 요약

**접근 C(정직 가드 우선 + 단계 로드맵)를 백본으로 채택한다.** 단, 원안 그대로가 아니라 심사에서 지목된 치명 결함을 해소하는 4개의 필수 접목을 포함한 하이브리드다:

1. **C의 순서** — 정직 가드(timeframe 계약)를 intraday 능력보다 먼저 출시. 현재 살아있는 제품 결함("일봉 조합을 초단타로 포장해도 시스템이 거부하지 않음")을 분봉 코드 0줄 상태에서 제거한다. 순서가 곧 제품 결정이다.
2. **C의 엔진 형태** — 단일 엔진 BarKey 일반화(A의 이중 엔진 드리프트 회피) + **일별 MTM 자산곡선 진실원본 유지**(ADR 0011 불변 — B의 진실원본 교체·지표 혼합 오독 회피) + 역할별 이중 시간축(발굴/퇴출=D, 타점/청산=spec.timeframe).
3. **B에서 접목** — (a) CutoffDataSource의 **date 메서드 장중 가시성 규칙**(A의 치명 결함이었던 혼합 가시성 구멍을 메우는 단일 술어), (b) **timeframe-generic 노드 재해석**(`data_timeframe` 분류 + `load_bars` 헬퍼)으로 어휘를 3개→30여 개로 확장(C의 치명 결함이었던 어휘 빈곤 해소 — 사용자 원 전략인 15분봉 60/120 정배열이 기존 SMA/크로스 노드로 표현 가능해짐), (c) 결측 봉 skip 정책, (d) 벤치마크 정직성 규칙, (e) 체결 의도 레코드 `bar_ts` 필드 선예약.
4. **A에서 접목** — (a) **하드 검증기**(C의 소프트 경고 단독의 실효 부족 보강 — 단, 거짓 양성을 낳던 rule 3은 "타점 포트 한정"으로 완화), (b) 완결 봉(bar_close) 정의 문구, (c) intraday+slippage=0 경고, (d) diagnostics 격리(trades_per_day 등), (e) intraday 노드 어휘와 `lookback_bars` 명명 규율.

**B(전면 일반화)는 불채택한다.** 근거: 슬라이스 1 "무해한 일반화" 게이트가 설계 내부 순서(now() datetime화=슬1, 43노드 이관=슬4)로 성립 불가한 내부 모순, DataSource abstractmethod 추가가 base.py:118-121에 명문화된 저장소 교훈을 정면 위배, ADR 0011 뒤집기·metrics 어휘 개명 등 비가역 표면 최대, 80~130커밋 규모 master 불안정이 1인 완주를 위협. 다만 B의 "일봉=특수 케이스" 지형은 장기적으로 옳을 수 있으므로, 이번 설계는 **B로 가는 길을 막지 않는 additive 결정만** 한다(비범위 절에 명기).

**A(병렬 intraday 경로)는 불채택한다.** 근거: 이중 엔진의 정직성 드리프트가 fill 로직(체결·청산·차단기 핵심 ~300줄이 인스턴스 메서드라 실제로는 재작성)에 영구 상주하며, 이는 초보 사용자가 감지할 수 없는 종류의 제품 신뢰 결함이다. 혼합 시간축의 일봉 가시성 미정의는 진짜 look-ahead 경로였다. 단 A의 방어선 3겹 구조·정직성 불변식 문구·diagnostics 설계는 대부분 흡수한다.

**저장소 사실 정정(전 설계 공통)**: 데이터 키는 이미 실전 전용(kis/source.py:95, ADR 0004)이므로 "실전키 전용 API 관문"은 세 설계 모두 과대평가였다. 분봉 데이터 슬라이스는 리스크 스파이크가 아닌 통상 슬라이스로 취급한다(라이브 1콜 스모크는 싼 보험으로 유지).

---

## ② 아키텍처

### 2-1. 스키마 (nodes/pipeline.py, nodes/base.py)

```python
# nodes/pipeline.py
Timeframe = Literal["D", "60m", "30m", "15m", "5m"]   # 스키마는 5값 선언("어떤 전략이든" 확장 여지),
                                                       # 1m은 볼륨상 의도적 제외(종목당 ~800콜/년)
SUPPORTED_TIMEFRAMES: frozenset[str] = frozenset({"D"})  # 런타임 실지원 판정. S5에서 "15m" 추가.
                                                          # 30/60/5m은 1m 원본 리샘플 파생이라 15m 이후 저비용.

class PipelineSpec(BaseModel):
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]
    reference_time: date | None = None      # 불변 — B의 datetime화 불채택
    timeframe: Timeframe = "D"              # 필드 부재 = "D" (disabled 필드 하위호환 선례)
```

```python
# nodes/base.py — Node에 ClassVar 2개 (B 접목, C의 supported_timeframes와 통합)
supported_timeframes: ClassVar[frozenset[str]] = frozenset({"D"})  # 기존 43노드 기본값 무수정
data_timeframe: ClassVar[Literal["execution", "D"]] = "D"          # S4에서 generic 노드만 "execution" 전환
```

**검증기** — `Pipeline.__init__` + `write_workspace` + 워크스페이스 PUT API 공통 경유(모듈-레벨 함수 + frozen dataclass violation, `forbidden_bypass_nodes` 선례):

1. `spec.timeframe not in SUPPORTED_TIMEFRAMES` → 거부. **에러 문구에 다음 행동까지 박는다**: "timeframe '15m'은 아직 백테스트 엔진이 지원하지 않습니다. 현재 지원: D(일봉). 분봉 지원은 로드맵 — create_dev_issue로 기안하세요." (에러 텍스트 = AI self-heal 입력이라는 통찰을 거부 사유 전반에 적용)
2. 각 노드의 `supported_timeframes`에 `spec.timeframe` 부재 → 위반 노드 목록 담아 거부.
3. **(A 접목, 완화판)** `timeframe != "D"`인데 **타점 포트** 서브그래프에 intraday-capable 노드 0개 → 거부. 청산 포트는 검사하지 않는다 — stop/take/hold_bars 엔진 파라미터만으로 구성한 청산은 정당하다(A rule 3의 거짓 양성 제거). 발굴/퇴출 포트 노드는 "D" 지원 필수(역할별 이중 시간축의 검증 표현; intraday 발굴은 후속 완화 백로그로 명시).
4. **(A 접목)** `timeframe != "D"` + `slippage_pct == 0` → warning 텍스트(거부 아님): "분봉 시가 체결은 일봉보다 낙관 편향이 큽니다 — 가짜 체결가는 아니지만 낙관적 체결가입니다."
5. **(C 유지)** 자연어 라벨 소프트 경고: 스펙 이름에 초단타 키워드(초단타·단타·스캘핑·분봉·데이트레이딩)가 있는데 `timeframe=="D"` → warnings 반환. 하드 차단 불가(자연어는 검증 불가)를 정직하게 인정 — 이 잔여 한계는 ADR에 명기.

### 2-2. 데이터 계층

**data_sources/base.py** — `get_intraday_ohlcv(tickers, start: datetime, end: datetime, timeframe) -> DataFrame`을 **NotImplementedError 기본 구현 메서드**로 추가(abstractmethod 금지 — base.py:110-153에 3회 반복된 저장소 공식 idiom, B의 치명 결함 회피). 컬럼: `ticker, ts, open, high, low, close, volume`.

**봉의 정체성 = bar_close** (A/B 접목, 심사 지적의 모호성 제거): `ts`는 봉 **종료** 시각. "봉이 보인다 ⇔ ts ≤ cutoff"가 look-ahead의 유일한 술어. C 원안의 `ts > cutoff_ts` clip은 봉 시작/종료 모호성으로 한 봉짜리 look-ahead가 잔존한다는 지적을 이 정의로 해소한다.

**data_sources/kis/source.py** — FHKST03010230(일별분봉) 어댑터: 1분봉 fetch(1콜 120건, FID_INPUT_DATE_1+FID_INPUT_HOUR_1 역방향 페이지네이션), 기존 in-flight 캡 재사용. **저장은 1m 원본, 15m은 로컬 리샘플 파생**(09:00 앵커, 15:20~15:30 동시호가 구간 마지막 정규봉 병합 규칙을 명시 상수로) — 리샘플 규칙 오류가 원본을 오염 못 하고, interval 전환에 재fetch 불필요. 과거 1년 한도 초과 요청은 `IntradayHistoryLimitError` 명시 거부(조용한 절단 금지 = 백테스트 정직성).

**캐시** — 신규 `data_sources/cached_intraday.py`: `.cache/ohlcv_intraday_v1/<ticker>/<yyyymm>.parquet`, dedup `(ticker, ts)`. 기존 cached.py·ohlcv_v2 불가침(drop_duplicates(["ticker","date"]) 뭉개짐 원천 회피, 캐시 무효화 교훈 승계). **settle.py**에 `last_settled_intraday_ts(now)` 추가 — 당일 분봉은 16:00 KST 이후에만 확정 취급, 그 전엔 캐시 기록 자체를 안 함.

**data_sources/cutoff.py** — 2중 clip (렌즈 1이 A의 치명 결함으로 지목한 혼합 가시성 구멍의 해소, B 접목):
- `get_intraday_ohlcv`: `ts ≤ cutoff_ts` clip — 부분봉·진행중 봉 절대 비노출.
- **기존 12개 date 메서드**: `cutoff_ts.time() < 15:30`이면 당일 일봉 비가시(`clipped_end = 전 영업일`) — 15m 백테스트의 10:30 시점에 일봉 노드(시황 게이트 등)가 당일 종가를 보는 미래참조를 봉쇄. D 파이프라인에서는 컷오프가 항상 일 단위(15:30 이후 의미)라 **동작 불변**.

**결측 봉 정책** (B 접목): 단축 세션·VI로 캘린더 봉인데 데이터가 없으면 forward-fill이 아니라 **skip + 진단 카운트** — 없는 봉에 가격을 지어내지 않는다.

**볼륨 가드** (C 유지): 백테스트 시작 시 `len(watchlist) × 영업일수 × 4콜`로 예상 콜 수 사전 계산, 상한(기본 종목 30개 / 5,000콜) 초과 시 명시 에러 + 축소 안내. cache-coverage 사전경고(이슈02) 패턴 재사용. 전시장 분봉 스캔 불가라는 물리 제약을 코드 계약으로 승격.

### 2-3. 엔진 (nodes/sim_adapter.py — 단일 엔진 in-place 일반화)

**시간 원자 = BarKey `(date, bar_seq)`** (일봉 bar_seq=0, 15m은 0..25). 전순서 비교 튜플이라 당일 청산 금지 가드 3곳(sim_adapter.py:587, 729-730, 1098)의 `d <= pos.entry_date`가 `bar <= pos.entry_bar`로 치환 — 의미 정확 보존, intraday에선 "같은 봉 진입·청산 금지 + 다음 봉부터 청산 가능" = 하루 수회 왕복이 자연 성립.

- 루프(551): `for d in business_days` → `for bar in session_bars(business_days, timeframe)`. `timeframe="D"`면 기존 시퀀스와 동형 — 골든 런으로 증명.
- 진입(868-871): `entry_bar = next_bar(bar)` = 차봉 진입(신호 봉 체결 금지). `EntryRule`에 `next_bar_open`/`next_bar_close` 추가, D에서 `next_day_open`은 별칭(기존 저장물 호환).
- rule_engine.py: `Bar`에 ts, `days_held → bars_held`(+D 경로 동일값 별칭). 순수 결정자라 사실상 이름 변경이 전부. 갭-체결 우선순위(ADR 0001)·판정/체결 분리(`_sell_fill_price` 단일 정의)·`_CapitalBook`/`_SlotBook` 봉 단위 그대로 재사용 — **단일 엔진이므로 이 불변식들이 한 곳에만 존재**한다(A의 드리프트 리스크 구조적 소멸).
- `BacktestParams`: `timeframe="D"`, `hold_bars: int|None`(D에서 hold_days와 혼용 시 검증 에러), `overnight: bool=False`(기본 = 마지막 봉 종가 강제청산, exit_reason `end_of_session` — 실제 봉 종가이므로 정직).
- 재진입: `held_or_queued` 봉 단위 판정(같은 날 청산 후 재진입 허용 = 초단타 성립 조건), `block_readd_same_day`는 15m에서 "같은 봉 재등록 차단"으로 의미 재정의.
- **계좌 차단기·일별 MTM은 일 단위 유지**(1074-1126 주석의 이유 존중): 각 세션 마지막 봉 종가 MTM → 차단기 판정.
- **역할별 이중 시간축**: `_extract_role_sub_specs` 재사용, 발굴/퇴출役=D(EOD 확정 일봉, 15:40 시점 의미), 타점/청산役=spec.timeframe. 원 전략 메모("관심종목 등록 후 15분봉 매매")와 정확히 일치. **결합면 look-ahead 규칙**: d일 EOD 발굴 결과는 d+1 세션 첫 봉부터 타점에 노출 — CutoffDataSource 회귀 테스트를 이 결합면에 직접 배치(렌즈 1이 "조용한 look-ahead의 새 서식지"로 명명한 지점).
- `ExecutionContext.reference_time: date` **불변**, `now()` 계약 불변. 타점/청산 sub-pipeline 주입용 `reference_ts: datetime | None`만 additive 추가(끝 필드, 전 329회 kwargs 생성 확인됨).
- **체결 의도 레코드에 `bar_ts` 필드 선예약** (B 접목) — 3단계 원장 v2 마이그레이션 표면 최소화, 지금은 D 런에서 세션 종료 시각으로 채움.

### 2-4. 지표 (metrics_version=4)

- **진실원본 = 일별 자산곡선 유지**(ADR 0011 불변): 세션 마지막 봉 MTM으로 일별 집계 → `_daily_returns`·sqrt(252) 연율화·`_monthly_returns`·drawdown duration_days **무수정 재사용**. 곡선 포인트 폭발 없음 → run_history curve strip·WS 2초 스로틀·프론트 차트 전부 무변경. **v3 런과 v4 런의 Sharpe·MDD가 같은 통계 위에서 비교 가능** — B의 치명 결함(지표 혼합 오독)의 원천 부재.
- **diagnostics 격리** (A 접목, ADR 0008 슬6 선례): `trades_per_day`(제품 목표의 직접 계기판), `avg_hold_bars`(+환산 avg_hold_days 병기), `session_close_exits`, exit 분포에 `end_of_session`, 봉대별(오전/오후) 분포, 봉단위 equity **옵션**(상한 클립). 봉단위 equity에는 **벤치마크 정직성 규칙 이식**(B 접목): 일봉 벤치마크를 장중 곡선에 forward-fill하지 않는다 — 세션 종가 리샘플끼리만 비교.
- 신규 런만 v4 태깅, v3 기록은 그대로 읽힘(선례 그대로).
- **1년 데이터 한도 고지**: "2022 약세장 OOS 같은 다년 검증이 분봉에선 원천 불가 → 통계 신뢰 구조적 저하"를 결과 화면 + AI 프롬프트 양쪽에 명시(사용자=초보, 안 하면 백테스트 정직성의 정신을 데이터 창 크기에서 어긴다).

### 2-5. 노드 (nodes/library/ + 신규 nodes/lookback.py)

**(B 접목 — C의 어휘 빈곤 해소, 제품 렌즈 필수 조건 ①)**:
- `nodes/lookback.py` 신설: `load_bars(ctx, tickers, bars_needed)` — D는 기존 `today - timedelta(days=N*2+14)` 달력일 패딩 idiom을 캡슐화, intraday는 세션 수 환산. 일봉 전용 아티팩트의 분봉 복제 금지(A의 `intraday_lookback_window` 규율과 통합).
- **timeframe-generic 재해석(~30개)**: SMA·크로스·모멘텀·변동성·눌림류를 `data_timeframe="execution"` + `supported_timeframes` 확장으로 봉-generic화. **사용자 원 전략(15분봉 60/120 정배열)이 기존 노드로 즉시 표현 가능해진다.**
- **"20봉선 오해" 차단 3겹** (B의 치명 결함에 대한 해소책, 제품 렌즈 조건): ① `read_node_catalog`가 intraday 컨텍스트에서 period 단위를 "봉"으로 명시 + timeframe별 환산 표기(15m·period=20 → "20봉 = 5시간"), ② 캔버스 파라미터 라벨에 단위 표기, ③ 시스템 프롬프트 규범("15m 스펙의 period=20은 20일선이 아니라 20봉선이다 — 사용자에게 환산을 함께 말하라"). 신규 intraday 전용 노드는 파라미터명 자체를 `lookback_bars`로(A 규율).
- **일봉-네이티브(~13개)**: 시황 게이트·섹터④⑤·수급·LLM이슈⑥·A35 등 `data_timeframe="D"` 고정 — 15m 그래프 안에서도 항상 일봉 데이터를 쓰되 CutoffDataSource가 "직전 세션 확정 일봉까지"만 보여줌(§2-2). "일봉 시황 게이트 + 15분봉 타점" 혼합이 look-ahead 없이 성립 — 초단타의 실전형.
- **신규 intraday 노드 3개**(nodes/library/intraday.py, TDD): `IntradayVolumeSurgeFilterNode`(tracer), `VWAPPullbackFilterNode`(완결 봉 누적만 = stateless 유지), `OpeningRangeBreakoutFilterNode`. A의 gap/모멘텀 노드는 generic 재해석으로 상당 부분 커버되므로 후속 백로그.

### 2-6. AI 패널 (chat/)

3겹 방어(A 구조 이식) + 단계별 정직 답변(C 백본):
- **S1 완료 시**: "초단타는 현재 불가"를 **정확히** 답한다 — 카탈로그 `timeframes` 필드가 근거를 주고, `timeframe="15m"` 저장 시도는 서버 검증이 기안 안내가 담긴 에러로 되돌리며, AI는 일봉 최근접 대안(짧은 hold_days 스윙)을 **구분해서** 제시 + create_dev_issue 기안. 시스템 프롬프트에 "일봉 조합을 초단타로 라벨링해 저장하지 마라"를 기존 "없는 노드 지어내지 마라"와 같은 층위의 정직 규범으로 추가.
- **S6 완료 시**: 실제로 작성 가능 — read_node_catalog(timeframes·단위 확인) → write_workspace(timeframe=15m, 발굴=일봉 노드, 타점=intraday/generic 노드; 틀리면 검증 에러 텍스트로 self-heal — 라이브 6/6 입증 루프) → 사용자가 run_backtest(ADR 0010 역할 분담 불변) → read_backtest_result로 trades_per_day·end_of_session 해석. 도구 11개 표면 무변경.
- 프롬프트 필수 항목: timeframe 의미·선택 기준, 관심종목 한정 제약과 이유(콜 볼륨), 1년 한도=통계 신뢰 저하 고지, hold_bars 어휘, 봉 단위 환산 규범.

### 2-7. 실거래 — 이번 범위 밖 (§⑤)

---

## ③ 구현 슬라이스 순서

> 렌즈 2 지적 반영: C 원안 슬라이스 3의 낙관 견적을 인정하고 **골든 인프라 슬라이스(S3a)를 분리 선행**한다. 실전키 관문은 이미 열려 있으므로(데이터 키 실전 전용) S2는 통상 슬라이스.

### S1 — 정직 가드 (★ 이번 세션 구현 목표, ADR 0013)

**프로덕트 레벨 완료 기준**: ① pytest 834+·vitest 69·`tsc -b --force`·ruff 전부 그린(기존 테스트 무수정 통과 — 위반 시 설계 오류로 간주), ② **라이브 시나리오 성립**: AI 패널에 "하루 여러 번 거래하는 초단타 워크플로우 작성해줘" → AI가 현재 불가를 정확히 고지 + 일봉 대안을 구분 제시 + create_dev_issue 기안, ③ `timeframe="15m"` 저장 시도가 기안 안내 문구가 담긴 검증 에러로 거부됨, ④ 초단타 키워드 이름 + D 스펙 저장 시 소프트 경고 반환. **이 시점에 "조용한 오해"(현재의 실질 제품 결함)가 제거 완료된다 — 이후 슬라이스가 좌초해도 이 가치는 남는다.**

파일 목록:
- `backend/src/swing_trader/nodes/pipeline.py`: `Timeframe` Literal 5값, `SUPPORTED_TIMEFRAMES=frozenset({"D"})`, `PipelineSpec.timeframe="D"`, 검증 함수 `timeframe_violations(spec) -> list[TimeframeViolation]`(모듈-레벨 + frozen dataclass, 규칙 1·2·3·5 — 규칙 3은 S5 전까지 자동 공집합), `Pipeline.__init__` 배선
- `backend/src/swing_trader/nodes/base.py`: `Node.supported_timeframes` ClassVar (기본 `{"D"}`, 43노드 무수정)
- `backend/src/swing_trader/nodes/registry.py:41`: `list_nodes()`에 `"timeframes"` 노출
- `backend/src/swing_trader/chat/system_prompt.py`: 시간축 섹션(불가 고지·대안 구분·라벨링 금지 규범)
- `backend/src/swing_trader/chat/tools.py`: `read_node_catalog` timeframes 자동 유입 확인, `write_workspace` 소프트 경고(초단타 키워드 검사)
- 워크스페이스 PUT API 핸들러: 검증 함수 배선
- `frontend/src/.../pipeline-spec.ts:20-23`: **target_port 미직렬화 갭 수정(선행 전제)** + timeframe 직렬화 — **단, 기본값 "D"면 키 생략**(렌즈 2가 3안 공통 누락으로 지목한 "우회 없는 스펙 바이트 동일" 규약 준수, disabled 선례)
- 프론트 캔버스: 헤더 timeframe 배지("일봉"), 카탈로그 카드 시간축 태그
- 테스트: `test_pipeline_timeframe.py`(검증 규칙 1·2·5 + 기본값 하위호환 + 기존 시드 2종 로드 무변경), registry 스냅샷 갱신, tools 소프트 경고 테스트, 프론트 vitest 라운드트립(옛 스펙 — 포트 없는 엣지·timeframe 없는 스펙 — 로드 회귀 포함, 직렬화 키 생략 검증)
- `docs/adr/0013-*.md` + CONTEXT.md 용어 추가

### S2 — 분봉 데이터 수직 관통 (ADR 0014 전반부)

- `data_sources/base.py`: `get_intraday_ohlcv` NotImplementedError 기본 구현(컬럼 계약 + **ts=bar_close** docstring)
- `data_sources/kis/source.py`: FHKST03010230 어댑터(1m fetch·역방향 페이지네이션·1년 한도 `IntradayHistoryLimitError`), 15m 리샘플 함수(09:00 앵커·동시호가 병합 상수)
- `data_sources/cached_intraday.py` 신규: `.cache/ohlcv_intraday_v1`, dedup (ticker, ts), 1m 원본 저장·파생 리샘플, `CachedDataSource` 컴포지션 위임
- `data_sources/settle.py`: `last_settled_intraday_ts`
- `data_sources/cutoff.py`: intraday `ts ≤ cutoff_ts` clip + **date 메서드 장중 가시성 규칙(15:30 전 = 당일 일봉 비가시)** — D 경로 동작 불변 회귀 테스트 필수
- 테스트: 페이지네이션 fake, 리샘플 에지(마감봉·결측 봉 skip+진단 카운트), cutoff 2중 clip 회귀(look-ahead 하네스 분봉 확장 — "이것이 없으면 어떤 분봉 노드도 머지 금지"), 캐시 확정경계
- 라이브 검증 스크립트: 관심종목 3종목 15분봉 1개월 수집·캐시 히트·clip 실확인(보고된 정확한 경로 검증 규율)

### S3 — 골든 인프라(S3a) → 엔진 봉 일반화(S3b)

- **S3a**: 시드 2종(sizing-v1, jeonhwang-6layer-v1) 백테스트 결과를 골든 픽스처로 캡처(캐시 데이터 결정성 전제 검증 포함 — 이 인프라 구축 자체가 비기능 작업으로 기능만큼 크다는 C의 정직 견적 유지). **골든 없이 S3b 착수 금지.**
- **S3b**: BarKey·session_bars·next_bar·bars_held(+alias)·end_of_session·BacktestParams 확장 — **단 D만 실행 가능 유지**. 굴착 지점 전수 목록을 착수 전 작성: sim_adapter:488-609의 visit_set·bday_index·_DayClosePrices 프리페치·entry_day 비교·funnel·exposure (렌즈 2가 지목한 낙관 견적의 해소 — 대형 머지임을 인정하고 커밋 단위 분해).
- 게이트: **골든 런 수치 비트 단위 동일** + 834 테스트 그린.

### S4 — 노드 어휘 (generic 재해석 + 신규 intraday 3노드)

`nodes/lookback.py`·load_bars, generic ~30노드 기계 이관 + `data_timeframe`/`supported_timeframes` 선언, 단위 표기 3겹, intraday.py 3노드 TDD, look-ahead 하네스를 신규·이관 노드 전부에 적용. 게이트: 혼합 파이프라인(일봉 게이트+15m 타점) look-ahead 하네스 통과 + 전시장×분봉 조합 거부 테스트.

### S5 — 첫 15m 백테스트 E2E

`SUPPORTED_TIMEFRAMES`에 "15m" 추가, 역할별 이중 시간축 실행 + 결합면 규칙(d일 발굴→d+1 첫 봉) 회귀 테스트, 볼륨 가드, metrics v4 + diagnostics. 게이트: 고정 관심종목 3종목 × 1개월 15m 백테스트 완주, trades_per_day > 1인 정직한 런이 run_history에 남음.

### S6 — AI 패널 E2E (제품 목표 마감)

프롬프트 15m 규칙, 라이브 시나리오: "초단타 워크플로우 작성해줘" → AI 작성·저장·(사용자) 실행·결과 해석 완주 + 검증기 거부→self-heal 재시도 시나리오 + 불가능 조합 거부 설명 시나리오. **제품 목표 문장이 문자 그대로 라이브 검증되는 시점.**

---

## ④ 하위호환·마이그레이션

- **워크스페이스/시드**: `timeframe` 부재 = "D" 해석(pydantic 기본값) → 기존 저장 JSON·시드 2종 무수정 로드·동일 실행. 직렬화는 기본값 키 생략이라 드래프트 미러·이력 diff의 바이트 동일 규약 유지.
- **테스트 834개**: 전 변경 additive — Node ClassVar 기본값, DataSource NotImplementedError 기본 구현(idiom 3회 선례), ExecutionContext `reference_ts` 끝 필드(positional 생성처 0곳 실측), CutoffDataSource kwarg. S1은 스냅샷류 소수 갱신 외 무수정 통과가 완료 조건. S3b는 골든 선행이 착수 조건.
- **런 기록**: v3 그대로 읽힘, 신규 intraday 런만 v4. 곡선은 intraday 런도 일별 MTM이라 run_history strip·프론트 차트·WS 스로틀이 옛/새 런 구분 없이 처리. assumptions에 timeframe 태깅(부재=D 읽기 규약).
- **캐시**: ohlcv_v2 불가침, 분봉은 ohlcv_intraday_v1 별도 디렉토리. 스키마 변경 시 디렉토리 bump 규율 승계.
- **자동매매·원장**: date 기반 스케줄러·원장 PK 무수정 존치(실거래 유예와 정합). 체결 의도 `bar_ts`만 additive 예약.
- **계약 불변 목록**: `ExecutionContext.now() -> date`, ADR 0011 일별 곡선 진실원본, 계좌 차단기 일별 MTM 의미, EntryRule 구명(별칭 영구 수용).

## ⑤ 명시적 비범위

1. **장중 실거래(3단계, ADR 0015로 유예)** — 근거: (a) 무인 E2E가 일봉에서조차 0일 — 일봉 무인이 먼저다, (b) 15m 전략이 백테스트에서 엣지를 입증하기 전의 장중 집행 인프라는 투기적 seam(사용자 아키텍처 선호 위배), (c) 1년 데이터 한도로 실거래 승격 기준 정의가 선행 과제. 착수 시 골자: cron 2틱→장중 봉 틱 루프, FHKST03010200 당일분봉(집행 판정 전용, 백테스트 캐시 불가침), 원장 PK `(trade_date, ticker, seq)` 마이그레이션, ADR 0006 재검토.
2. **1m timeframe** — 볼륨(종목당 ~800콜/년)·통계 신뢰 부족. 후속 ADR 사안.
3. **intraday 발굴(관심종목 내 시가갭 스캔 등)** — 검증 규칙 v1은 발굴役=D 필수. 정당한 전략군임을 인정하고 완화를 백로그로 명시(A 치명 결함 지적의 잔여분).
4. **엔진 전면 일반화(사실상 B)** — intraday 검증이 가치를 입증하면 후속 ADR로 재론 가능. 이번 결정은 전부 additive라 그 길을 막지 않는다.
5. **업종 분봉(FHKUP03500200)·체결강도 노드·장중 평가손 기반 차단기** — 후속 백로그.

## ⑥ ADR 초안 골격

**ADR 0013 — timeframe 계약과 정직 가드** (S1과 동시 작성)
- Context: 일봉 조합이 "초단타"로 포장돼도 시스템이 거부하지 않는 조용한 오해 = 실질 제품 결함. 원 전략 메모의 15분봉 매매가 설계 부채로 밀려 있었음.
- Decision: PipelineSpec.timeframe(Literal 5값, 기본 D) + SUPPORTED_TIMEFRAMES 런타임 판정 / Node.supported_timeframes / 검증 규칙 5종(하드 3 + warning 2) / 에러 문구=self-heal 입력 설계 / AI 프롬프트 정직 규범 / 직렬화 기본값 키 생략.
- Honest limits: 자연어 라벨은 검증 불가 — 소프트 경고가 상한.
- Consequences: 가드가 능력보다 먼저 출시됨. 기존 저장물 비트-동일.

**ADR 0014 — intraday 데이터·엔진 (15분봉 관심종목 백테스트)** (S2~S5에 걸쳐 작성·개정)
- 봉의 정체성=bar_close, 가시성 술어 "ts ≤ cutoff" / date 메서드 장중 가시성(15:30 전 당일 일봉 비가시) / 결측 봉 skip(가짜 체결가 금지의 분봉 확장) / 1m 원본 저장·리샘플 파생 / 확정경계 16:00 / 단일 엔진 BarKey·차봉 진입·같은 봉 청산 금지 / 역할별 이중 시간축과 결합면 규칙(d EOD→d+1 첫 봉) / 일별 MTM 진실원본 유지(ADR 0011 불변 참조) / metrics v4·diagnostics 격리 / 벤치마크 세션 단위 정직성 / 1년 한도 고지 / generic 노드 봉 재해석과 단위 표기 3겹 / 볼륨 가드 / 백테스트-실거래 괴리 항목(장중 진행 봉 비가시의 보수성) 기록.

**ADR 0015 — 장중 실거래** (착수 시 작성, 지금은 0014의 '범위 밖' 절에서 참조만)
- 승격 기준 정의(백테스트 엣지 입증 + 일봉 무인 E2E 실적) → 원장 v2 → 장중 스케줄러 → 당일분봉 폴링 → ADR 0006 재검토.

---

**이번 세션 실행 지시**: S1(정직 가드)을 위 파일·테스트 목록대로 TDD 구현하고, 프로덕트 레벨 완료 기준 4항목(게이트 그린 / 라이브 불가-고지 시나리오 / 15m 저장 거부 / 소프트 경고)을 전부 라이브로 확인한 뒤 ADR 0013과 함께 커밋한다. S2 이후는 실전키 스모크 1콜(싼 보험)을 S1 종료 직후 수행해 다음 세션 착수 조건을 미리 확정한다.