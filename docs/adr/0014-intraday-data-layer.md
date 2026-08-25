# intraday 데이터·엔진 — 1m 원본·bar_close 정체성·2중 clip·BarKey 단일 엔진

분봉 지원 로드맵(ADR 0013, [설계 결정문](../superpowers/specs/2026-08-25-timeframe-generality-design.md))의
S2: 데이터 계층을 수직 관통한다 — KIS 일별분봉 어댑터 → 별도 캐시 → look-ahead
하네스. 엔진 봉 단위 일반화(S3~)는 이 ADR의 후속 개정으로 이어진다.

## 결정

### 1. 봉의 정체성 = bar_close

`ts` = 봉 **종료** 시각(naive KST). "봉이 보인다 ⇔ ts ≤ cutoff"가 look-ahead의
유일한 술어다 — 봉 시작/종료가 모호하면 한 봉짜리 미래참조가 잔존한다.

**KIS 라벨 실측** (2026-08-25, FHKST03010230, 005930): 하루 첫 라벨 = `090000`
→ 라벨은 봉 **시작** 분. `151900` 다음 라벨이 곧바로 `153000` — 15:20~15:29
봉은 존재하지 않고 `153000` 하나가 **종가 동시호가** 체결 전체를 담는다(직전
봉의 ~30배 거래량). 매핑: 일반 라벨 → ts=라벨+1분, `153000` → ts=15:30.
이 정의 덕에 15m 리샘플에서 동시호가가 마지막 버킷 (15:15, 15:30]에 **자연
병합**된다 — 별도 병합 규칙이 아니라 ts 정의의 귀결 (`data_sources/intraday.py`).

### 2. DataSource 확장 — `get_intraday_ohlcv` (NotImplementedError 기본)

`get_intraday_ohlcv(tickers, start: datetime, end: datetime, timeframe="1m")`,
컬럼 `[ticker, ts, open, high, low, close, volume]`. abstractmethod가 아닌
기본 구현 — `get_listing_dates` 3회 선례(분봉 안 쓰는 mock 일괄 파손 회피).
KIS 어댑터는 FHKST03010230(1콜 120건)을 역방향 페이지네이션. 서버 보관(약
1년)을 넘는 과거 요청은 `IntradayHistoryLimitError`로 **명시 거부** — 조용한
절단은 백테스트가 데이터 부재와 서버 한도를 구분 못 하게 한다.

### 3. 캐시 — 1m 원본만, 별도 계층

`.cache/ohlcv_intraday_v1/<ticker>/<yyyymm>.parquet` + ticker별 커버리지 메타
(`cached_intraday.py`). 기존 일봉 캐시와 분리한 이유: dedup 키 `(ticker, date)`
에 분봉을 넣으면 하루치가 한 행으로 뭉개진다 — "스키마가 다르면 디렉토리가
다르다"(ADR 0004 캐시 무효화 교훈).

- **1m 원본만 저장**, 15m 등은 읽기 때 리샘플 — 리샘플 규칙 오류가 원본을
  오염 못 하고, 봉 단위 전환에 재fetch 없음.
- **확정 경계 = 그날 16:00 KST 이후 그날 15:30까지**
  (`settle.last_settled_intraday_ts`) — 종가 동시호가 봉(15:30)이 태어난 뒤에만
  그날을 굳힌다. 미확정 구간은 반환은 하되 디스크에 남기지 않는다(일봉 18:00
  경계와 같은 비대칭 논리 — 늦은 경계=재fetch 1회 vs 이른 경계=영구 오염).
- **커버리지 = 요청 창** — 확정 창은 봉이 없어도(휴장·결측) 커버로 기록해
  재fetch를 막는다(확정 데이터는 다시 변하지 않으므로 안전).

### 4. 결측 봉 = skip (무합성)

VI·단축 세션으로 빈 버킷이면 행이 없다 — forward-fill로 가격을 지어내지
않는다. 갭은 갭으로 남는 것이 정직하다.

### 5. CutoffDataSource 2중 clip

`cutoff_ts`(장중 시점)를 받으면: ① 분봉 `ts ≤ cutoff_ts`만 노출(부분봉·진행중
봉 절대 비노출), ② **일봉을 포함한 전 date 메서드는 cutoff_ts가 15:30 전이면
당일 봉 비가시** — 15m 백테스트의 10:30 시점에 시황 게이트류 일봉 노드가 당일
종가를 읽는 미래참조를 차단한다. `cutoff_ts` 없는 기존 일봉 하네스는 동작 불변
(회귀 테스트 고정).

## 라이브 수용 (2026-08-25, `scripts/verify_intraday_live.py`)

운영 조합 seam(KisDataSource.from_env → CachedDataSource → CutoffDataSource)
에서 3/3 PASS: ① 3종목 × 1개월 15m 1,554행 수집(190콜/17초, 일별 25~26봉,
동시호가 15:30 병합 확인) ② 재호출 KIS 콜 0(캐시 히트) ③ 장중 10:30 컷오프에서
분봉 max ts=10:30·일봉 max=전 영업일.

## 개정 — S3: 골든 픽스처 + 엔진 BarKey 일반화 (2026-08-25)

### 골든 픽스처 (S3a)

시드 2종(`tests/golden/specs/` — sizing-v1·6layer-v1, 2024 Q1 전시장)을
**캐시 전용 결정성 하네스**(`scripts/golden_backtest.py`)로 실행해 결과 전문
(거래·metrics·곡선·노드 카운트)을 캡처했다. KIS HTTP가 한 번이라도 발생하면
즉시 실패(_RaisingClient) — 라이브 fetch가 실행마다 다른 데이터를 물어오면
기준선이 흔들린다. 캡처는 연속 2회 실행 동일로 결정성부터 입증한다.

**발견**: `DartDisclosureSource`는 공시 *목록*을 캐시하지 않아(판단 캐시만,
ADR 0009) 6layer 골든이 DART 가용성에 묶였고 실제로 opendart 타임아웃으로
캡처가 깨졌다. 하네스 전용 목록 캐시(`tests/golden/dart_list_cache.json`,
커밋)로 결정화 — 제품 쪽 목록 캐시 도입은 별도 백로그.

### 엔진 = BarKey 단일 엔진 (S3b)

시간 원자를 `date`에서 **`BarKey(day, seq)`**(`nodes/bars.py`, 전순서 튜플)로
일반화했다 — 별도 intraday 엔진을 만들지 않는다(이중 엔진의 정직성 드리프트
회피가 설계 결정문의 A안 기각 사유).

- 루프 `for d in business_days` → `for bar in session_bars(business_days,
  timeframe)`. 일봉 = 하루 1봉이라 기존 순회와 동형 — **골든 런 비트 단위
  동일로 증명**(사전/사후 결과 전문 2.2MB 일치).
- 일봉의 3중 금지의 일반화: 익일 진입 고정 → **차봉 진입**(신호 봉 체결
  금지), 당일 청산 금지 `d <= entry_date` → **같은 봉 금지** `bar <=
  entry_bar`(3곳 치환 — 일봉에서 정확히 동치), 같은 날 재진입 차단은 봉
  단위 판정. intraday에선 하루 내 왕복(entry_date == exit_date,
  hold_days=0)이 자연 성립한다(tests/nodes/test_sim_intraday_engine.py).
- **역할별 이중 시간축**: 발굴·퇴출·계좌 차단기·일별 MTM은 **세션 마지막
  봉**에서만(EOD 확정 판정·종가 정합·ADR 0011 일별 곡선 불변), 진입·청산·
  타점은 매 봉.
- 시간 청산 입력 = 보유 **봉** 수(bars_held) — 일봉에선 영업일 수와 동치라
  `hold_days` 의미 불변. intraday는 `hold_bars`(혼용 검증 에러).
- 봉 데이터 seam `_bar_ohlcv`: D=일봉, intraday=`get_intraday_ohlcv`
  (ts=bar_close 단일 봉).
- 파라미터(`timeframe`/`hold_bars`/`overnight`)는 BacktestParams에만 —
  TradeParams(노드 표면)는 불변. timeframe의 원천은 PipelineSpec이고 엔진
  주입은 S5. 엔진도 `SUPPORTED_TIMEFRAMES` 가드를 자체 확인(스크립트 직접
  호출 경로 방어) — **데이터·격자가 생겼어도 문은 아직 닫혀 있다**.

## 개정 — S4: 노드 어휘 (2026-08-25)

- **`Node.data_timeframe`** 3값 계약: `"execution"`(실행 봉을 읽음 — 15m
  스펙이면 15분봉으로 판정), `"D"`(항상 일봉 — 시황·섹터·수급·이슈 게이트류.
  intraday 스펙 안에서도 직전 확정 일봉 기준, cutoff 2중 clip이 보장),
  `"none"`(시세 무관). **period류 파라미터의 단위는 이 값이 결정한다** —
  execution의 20 = 20봉, D의 20 = 20영업일. 카탈로그(`list_nodes`)가 노출하고
  AI 프롬프트가 환산 발화를 규범화("20봉선(15분봉 기준 5시간)").
- **가격-generic 전환 15개** (박스권·거래량급증·정배열·기울기·눌림·신고가·
  거래대금·RSI·골든크로스·볼린저 + 거래량/모멘텀/변동성/변동성비율/비중배율
  점수): 데이터 fetch를 `nodes/lookback.py::load_bars`로 교체.
  **D 분기 = 노드가 계산한 기존 달력일 창을 그대로 호출**(창 폭이 달라지면
  EMA류가 흔들려 골든이 깨진다 — 그래서 D 창 계산은 노드에 남긴다), intraday
  분기 = reference_ts까지의 완결 봉을 세션 환산 패딩으로 fetch 후 ts→date
  개명(노드의 봉 수 기반 iloc 계산이 두 경로 동일 성립). **골든 2종 비트
  동일로 무풍 증명.**
- **검증 규칙 강화**: 타점 포트 자격 = `data_timeframe="execution"` 노드
  (supported만으론 부족 — 일봉 게이트가 타점을 자처하면 일봉 초단타 흉내가
  되살아남). 신규 규칙 4 `full_market_intraday` — intraday 스펙에서 전시장
  소스(all_market) 하류의 execution 노드 거부: **관심종목 한정이라는 KIS 콜
  볼륨 물리 제약을 어휘 수준에서 강제**. 전시장 발굴(일봉 게이트) 자체는
  정당(EOD 1회 일봉 스캔 = 기존 비용).
- **intraday 전용 노드 3종** (`nodes/library/intraday.py`, `*_bars` 명명 규율,
  supported에서 D 제외): 분봉 거래량 급증 / VWAP 눌림(당일 완결 봉 누적,
  세션 격리) / 시가 레인지 돌파(ORB). 일봉 컨텍스트 직접 실행은 노드 자체
  가드가 거부(이중 방어).
- **혼합 look-ahead 하네스** (`tests/integration/test_intraday_lookahead.py`):
  미래 오후 봉·당일 일봉이 존재하는 base에서 full vs cutoff_ts 실행 동일 —
  generic·intraday 노드의 장중 미래참조 부재 회귀 고정.
- ExecutionContext에 `timeframe`·`reference_ts` additive 필드(기본 D/None =
  기존 생성처 전부 무변). `liquidation_signal`은 의도적으로 D 전용 유지 —
  intraday 청산은 엔진 stop/take가 담당(봉 단위 청산 노드는 백로그).

## 개정 — S5: 15m 개방 (2026-08-25)

`SUPPORTED_TIMEFRAMES = {"D", "15m"}` — 데이터(S2)·엔진(S3)·어휘(S4)·배선(S5)이
갖춰진 뒤에야 문을 열었다(ADR 0013 "가드가 능력보다 먼저"의 완주).

- **배선**: Pipeline.run이 spec.timeframe을 ExecutionContext로 전파, 역할
  sub-spec이 부모 timeframe 상속(안 하면 intraday 전용 노드가 서브 검증에서
  깨짐), 엔진이 봉 스텝마다 `reference_ts`(봉 종료 시각)를 역할 실행에 주입
  — D 실행은 kwarg 자체를 생략해 기존 duck-type 하위호환.
- **overnight=False 기본**: 세션 마지막 봉 종가 강제청산(`end_of_session`,
  실제 봉 종가라 정직) + 세션 마지막 봉 신규 진입 skip(같은 봉 왕복 방지).
  overnight=True면 이월(창 끝은 기존 end_of_data).
- **계측**: intraday 런의 거래에 `hold_bars`, assumptions에 `timeframe`,
  diagnostics에 `intraday{trades_per_day, avg_hold_bars, session_close_exits}`
  — D 런은 키 자체가 없어 스키마·골든 비트 불변. 자산곡선은 여전히 일별
  (ADR 0011 불변)이라 metrics 통계·프론트 차트 무변경.
- **볼륨 가드(2차 방어선)**: CachedIntradayStore가 미커버 gap의 예상 KIS 콜을
  추정해 상한(2,500콜) 초과 요청을 fetch 전에 명시 거부 — 규칙 4(구조)와
  별개로 어떤 경로로 와도 콜 예산을 조용히 태우지 않는다.
- **프론트**: 헤더 봉 단위 셀렉터(D·15m — 지원값만 노출), 드래프트 영속에
  timeframe 포함. **AI 프롬프트**: 15m 작성 규칙(타점 execution 노드·관심종목
  한정·hold_bars·세션 마감 청산)과 1년 한도 = 통계 신뢰 저하 고지 규범.
- **라이브 수용** (`scripts/verify_15m_backtest.py`): 관심종목 3종목 × 1개월
  실데이터 15m 백테스트 완주 — 47거래 전부 당일 왕복, trades_per_day 2.35,
  손절 24/익절 20/세션마감 3, capital −6.15%가 그대로 계측됨(1% 손익절
  단타가 비용·변동성에 지는 구조의 정직한 관측 — 시스템의 존재 이유).

## 개정 — S6: AI 패널 E2E 라이브 수용 (2026-08-25, 로드맵 완주)

실모델 3턴 시나리오("하루 여러 번 거래하는 진짜 초단타(15분봉) 워크플로우를
만들어 줘")가 제품 목표 문장을 문자 그대로 라이브 검증했다:

1. **작성**: AI가 카탈로그의 timeframes·data_timeframe을 읽고 timeframe=15m
   스펙(관심종목 3 + ORB∨분봉 거래량 급증 타점 + 손절 2%/익절 3%/hold_bars=16)
   을 작성·저장 — 검증 위반 0. 1년 한도·왕복 비용(≈0.43%)을 자발 고지.
2. **Self-heal**: 첫 실행이 청산 포트 오배선(positions_source 직결)으로 실패
   → AI가 에러 문구를 읽고("에러 메시지가 명확합니다") 청산 포트를 비우고
   Trade 파라미터 청산으로 스스로 교정·재실행 — "에러 텍스트 = self-heal
   입력" 설계(ADR 0013)의 실증.
3. **해석**: 59거래·하루 2.8건·평균 보유 8.2봉(≈2시간)·−10.4%(vs 코스피
   −0.19%)를 손익분기 승률 계산(49.5% 필요 vs 실제 33.9%)까지 해부하고,
   "매일 1~2% 수익은 구조적으로 불가능"을 수치로 판정 + 1개월 데이터 신뢰
   한계 고지 + 개선 방향 제시.

**시나리오가 드러낸 결함 2건 → 즉시 수정(TDD 회귀 고정)**:
- 청산 역할 행에 exit_price/exit_reason이 없으면 원시 `KeyError('exit_price')`
  — 계약 위반을 교정법과 함께 말하는 에러로 교체(위 self-heal이 이 수정 후
  재실행에서 성립했다).
- intraday에서 `hold_days`(영업일)가 조용히 무시됨 — 명시 거부 + hold_bars
  안내. `TradeParams.hold_bars` 신설(분봉 시간 청산 표면). D에서 hold_bars도
  대칭 거부.

## 한계·후속

- 시간대 규약: 분봉 경로 datetime은 전부 naive KST — tz-aware 입력은 경계
  (settle)에서 변환. 혼용 방지는 컨벤션+테스트(타입 강제 없음).
- 업종 분봉(FHKUP03500200)·당일분봉(FHKST03010200, 장중 실거래용)은 범위 밖.
- `overnight=False`(세션 마감 강제청산 end_of_session)의 실행 경로와 노드
  어휘·metrics v4·볼륨 가드는 S4~S5 — 이 ADR의 후속 개정으로 성문화 예정.
  `SUPPORTED_TIMEFRAMES`는 여전히 `{"D"}`(가드가 능력보다 먼저, ADR 0013).
- 6layer 골든은 리팩터 후 엔진으로 캡처한 **전진 기준선**이다(전/후 게이트는
  sizing-v1이 담당 — 두 시드의 엔진 코드 경로는 동일).
