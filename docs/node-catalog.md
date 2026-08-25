# 노드 카탈로그

swing-trader에 **실제로 등록된** 노드 라이브러리 명세. 이 문서는 `backend/src/swing_trader/nodes/library/__init__.py`의 `ALL_LIBRARY_NODES`(= `GET /nodes`가 노출하는 목록)를 그대로 옮긴 것이다.

- **총 43개** — Source 4 · Filter 20 · Score 10 · Combine 1 · Output 6 · Liquidation 1 · Meta 1.
- 표의 **type**은 `PipelineSpec`에 저장되는 노드 타입 문자열(워크스페이스 JSON·AI 도구가 쓰는 이름)이다.
- 파라미터는 **주요 항목과 기본값**만 적는다. 전량·검증 규칙·설명은 각 노드 `Params` 클래스의 JSON Schema가 단일 출처이며 UI 파라미터 폼과 AI의 `read_node_catalog`가 거기서 읽는다.
- 모든 일반 노드는 **DataFrame in → DataFrame out**. 메타 노드(Trade)만 예외 — 자신의 입력 파이프라인 정의를 시점마다 재실행하는 시점 재실행기([ADR 0001](adr/0001-backtest-as-meta-node.md)).

> 문서와 코드가 어긋나면 **코드가 옳다**. 갱신 시 손으로 세지 말고 레지스트리를 열거할 것:
> `uv run python -c "from swing_trader.nodes.library import register_all_nodes; from swing_trader.nodes.registry import list_nodes; register_all_nodes(); print(len(list_nodes()))"`

---

## Source (4)

종목 집합의 시작점. 입력 없음, 출력은 종목 DataFrame.

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `custom_tickers_source` | 사용자 정의 종목 | 직접 입력한 ticker 리스트를 시작점으로 (이름은 `get_ticker_names`로 채움) | `tickers` (필수) |
| `all_market_source` | 전체 시장 | 코스피(옵션으로 코스닥 포함) 전 종목 | `include_kosdaq=false` |
| `watchlist_source` | 관심종목 (watchlist) | 엔진이 주입한 현재 watchlist를 방출 — **퇴출·타점 역할 파이프라인의 입력원** | 없음 |
| `positions_source` | 보유 포지션 (positions) | 엔진이 주입한 현재 보유 포지션을 방출 — **청산 역할 파이프라인의 입력원** | 없음 |

`watchlist_source`·`positions_source`는 외부 데이터가 아니라 **엔진 주입 상태**를 읽는다(노드는 stateless, 상태 이월은 Trade 메타노드 — [ADR 0008](adr/0008-rule-pipelines-and-watchlist-state.md)). 주입이 없으면 `ticker` 컬럼만 가진 빈 DataFrame.

> **KOSPI200은 primitive Source가 아니다** — `전체 시장`(코스피) + `시가총액 규모`(`sizes=[large, mid]`) **레시피**로 근사한다. KIS는 과거·벌크 top-N 시총을 주지 못하므로 `.mst` 내장 KRX 시총규모 분류를 쓴다(API 0콜). [ADR 0004](adr/0004-kis-sole-data-source.md) 2026-05-17 재개정.

---

## Filter (23)

조건을 통과한 종목만 출력. 행 줄임, 컬럼 유지.

모든 노드는 시간축 계약 두 가지를 선언한다 (ADR 0013/0014, 카탈로그 API의
`timeframes`·`data_timeframe` 필드): **supported_timeframes** = 이 노드가
존재할 수 있는 스펙 봉 단위, **data_timeframe** = 읽는 데이터의 봉 단위
(`execution`=실행 봉[15m 스펙이면 15분봉으로 판정 — 타점 포트 자격],
`D`=항상 일봉[게이트류], `none`=시세 무관). **period류 파라미터의 단위는
data_timeframe이 결정한다** — execution의 20은 "20봉", D의 20은 "20영업일".

### 분봉 전용 (intraday — 15m 스펙에서만, 일봉 그래프에선 거부)

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `intraday_volume_surge_filter` | 분봉 거래량 급증 | 현재 봉 거래량 ≥ 직전 N봉 평균 × 배수 | `lookback_bars=20`, `multiplier=3.0` |
| `vwap_pullback_filter` | VWAP 눌림 | 현재 봉 종가가 당일 누적 VWAP ±band% 이내 (당일 완결 봉만, 세션 격리) | `band_pct=1.0`, `min_bars=3` |
| `opening_range_breakout_filter` | 시가 레인지 돌파 | 당일 첫 N봉 최고가를 현재 봉 종가가 돌파 (ORB) | `opening_bars=2` |

파라미터 명명 규율: 분봉 노드의 봉 수는 `*_bars` — 일봉 노드의 `period`(영업일)와
이름 층위에서 구분해 "20봉선을 20일선으로 오독"을 막는다. 분봉 판정 노드는
관심종목 소스 아래에만 — 전시장(all_market) 하류는 스펙 검증이 거부한다
(KIS 콜 볼륨 물리 제약, ADR 0014 규칙 4).

### 가격 · 추세

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `box_breakout_filter` | 박스권 돌파 | 직전 N일 박스권 상단을 X% 이상 돌파 | `box_period=60`, `breakout_pct=5.0` |
| `moving_average_aligned_filter` | 이평선 정배열 | 단기 > 중기 > 장기 이평 정렬 | `short=5`, `mid=20`, `long=60` |
| `moving_average_slope_filter` | 이평선 기울기 | N일 이평의 최근 변화율이 임계 초과 (횡보 보류 — 전황 ①) | `ma_period=120`, `slope_period=20`, `min_slope_pct=0.0` |
| `n_day_high_filter` | N일 신고가 | 직전 N일 최고가(또는 그 X% 이내) 돌파 | `period=60`, `tolerance_pct=0.0` |
| `price_vs_ma_filter` | 종가 이평선 위치 | 종가가 N일 이평 위/아래 (20선 이탈 = 퇴출·청산 신호) | `ma_period=20`, `direction=below` |
| `overheat_filter` | 과열/끝물 제외 | 최근 N일 상승률이 임계 이상이면 **제외** (고점 추격 차단, A35) | `enabled=true`, `lookback_days=20`, `max_return_pct=35.0` |
| `golden_cross_filter` | 골든크로스 | 단기 MA가 장기 MA를 최근 N영업일 내 상향 돌파 | `short=5`, `long=20`, `within_days=5` |
| `bollinger_breakout_filter` | 볼린저 밴드 돌파 | 볼린저 상단 돌파 / 하단 이탈 | `period=20`, `std_dev=2.0`, `direction=upper` |
| `rsi_range_filter` | RSI 범위 | RSI가 [min, max] 구간 | `period=14`, `min=30.0`, `max=70.0` |

`overheat_filter`의 `max_return_pct=35`는 **책에 나온 값이 아니라 2023–24 백테스트 검증값**이다(ADR 0008 슬라이스 7·8). 운영 고정값이 아니라 현 검증 기준값.

### 시장 · 섹터 게이트

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `market_trend_filter` | 시장 추세 | 지수 종가가 N일 이평 위/아래일 때만 입력 전체 통과 (**시장 와이드 게이트**) | `index=KOSPI`, `ma_period=50`, `direction=above` |
| `sector_trend_filter` | 섹터 추세 | 종목이 속한 *업종지수*가 정배열 + 우상향인 종목만 통과 (⑤) | `short=60`, `long=120`, `require_slope=true`, `slope_period=20`, `min_slope_pct=0.0` |
| `sector_momentum_filter` | 섹터 쏠림 | 전체 시장 업종 중 상승률 상위 N개 업종 소속만 통과 (④, *상대 순위*) | `period=20`, `top_n=3` |

`market_trend_filter`는 종목 단위 분기가 없다 — 시장 전체 진입을 막거나 여는 게이트다. 2022 약세장 OOS에서 **진입 자체를 거의 차단하는 안전장치**로 입증됐다(ADR 0008 2026-06-10 개정).

### 거래량 · 수급

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `volume_surge_filter` | 거래량 급증 | 기준일 거래량 ≥ 직전 N일 평균 × 배수 | `avg_period=20`, `multiplier=3.0` |
| `foreign_net_buy_filter` | 외국인 순매수 | N일 연속 외국인 순매수 + 일별 최소 금액 | `consecutive_days=3`, `min_amount=0` |
| `institution_net_buy_filter` | 기관 순매수 | N일 연속 기관 순매수 + 일별 최소 금액 | `consecutive_days=3`, `min_amount=0` |
| `trading_value_threshold_filter` | 거래대금 임계값 | 직전 N영업일 평균 거래대금(close×volume) ≥ 임계 | `avg_period=5`, `min_value=1e10` |

### 기본 정보

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `market_cap_range_filter` | 시가총액 범위 | 기준일 시총이 [min, max] 범위 (point-in-time 산출) | `min_marketcap=null`, `max_marketcap=null` |
| `market_cap_size_filter` | 시가총액 규모 | KRX 시총규모(대형/중형/소형) 분류로 필터 — `.mst` 내장, API 0콜 | `sizes=["large","mid"]` |
| `listed_period_filter` | 상장기간 | 상장 경과일 ≥ N (신규 상장 제외). 상장일 미상은 보수적 탈락 | `min_days_since_ipo=365` |

### 점수 기반

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `score_threshold_filter` | 점수 임계값 | Score 컬럼을 임계값과 비교(gte/lte)해 통과. NaN은 탈락 | `column`(필수), `threshold`(필수), `comparison=gte` |

---

## Score (10)

종목에 점수/메트릭 컬럼 추가. 행 개수 그대로, 컬럼 추가.

**두 계열을 구분할 것** — *백분위*(모집단 내 순위 0~100)와 *절대값*(스프레드·비율·배율). 절대값 계열만 `score_threshold_filter`로 의미 있는 임계 비교가 되고, `total_score` 가중합에서도 자가 다르다.

| type | 표시 이름 | 역할 | 추가 컬럼 | 주요 파라미터 |
|---|---|---|---|---|
| `volume_score` | 거래량 점수 | 평균 대비 거래량 비율의 **백분위** | `score_volume` | `avg_period=20` |
| `momentum_score` | 모멘텀 점수 | N일 수익률의 **백분위** | `score_momentum` | `period=20` |
| `demand_score` | 수급 점수 | 외국인+기관 순매수 가중합의 **백분위** | `score_demand` | `period=5`, `weight_foreign=1.0`, `weight_institution=1.0` |
| `relative_strength_score` | 상대강도 점수 | 종목 − 지수 N일 수익률 **스프레드**(>0 = 아웃퍼폼) | `score_rel_strength` | `index=KOSPI`, `period=20` |
| `volatility_score` | 변동성 점수 | 일간 수익률 표준편차의 **부호 반전**(저변동성 우대) | `score_volatility` | `period=20` |
| `volatility_ratio_score` | 변동성 비율 점수 | 단기 ÷ 장기 변동성 **비율**(<1 수축 = 눌림, >N 이탈 = 청산·퇴출) | `score_volatility_ratio` | `short_period=5`, `long_period=20` |
| `size_weight_score` | 비중 배율 (변동성 반비례) | 목표변동성 ÷ 종목변동성을 clamp한 **비중 배율** | `weight_size` | `target_volatility=0.02`, `floor=0.5`, `cap=2.0`, `period=20` |
| `regime_weight_score` | 시황 구간 배율 (지수 3구간) | 지수 3구간(정배열/20선 위/20선 아래)별 **시장 와이드 배율**(축소 전용) | `weight_regime` | `index=KOSPI`, `short=20`, `mid=60`, `long=120`, `regime1_weight=1.0`, `regime2_weight=0.8`, `regime3_weight=0.0` |
| `total_score` | 종합 점수 | `score_*` 컬럼 가중합 (백분위 아님 — 절대값 비교 가능) | `score_total` | `weights`(필수) |
| `issue_score` | 이슈 점수 (LLM) | 직전 N일 DART 공시를 LLM이 판단한 호재성 0~100 (⑥) | `score_issue` | `lookback_days=90` |

`weight_*` 컬럼은 점수가 아니라 **사이징 입력**이다 — 노드가 배율을 산출하고 엔진(`decide_qty`)이 균등몫에 곱한다(ADR 0008 슬라이스 4). 미배선·NaN이면 1.0(균등)로 폴백.

`issue_score`는 `ExecutionContext`에 주입된 공시 소스와 판단기(`issue_judge`)를 쓴다. 비결정성은 **판단 캐시**로 결정화되고 look-ahead는 접수일 ≤ 기준 시점으로 막는다([ADR 0009](adr/0009-llm-issue-node-cached-nondeterminism.md)).

---

## Combine (1)

| type | 표시 이름 | 역할 | 주요 파라미터 |
|---|---|---|---|
| `set_combine` | 조합 | N개 입력을 ticker 기준 집합 연산으로 결합 | `mode`(필수: `AND`/`OR`/`DIFFERENCE`/`XOR`) |

- `AND` = 모든 입력에 있는 ticker(inner) · `OR` = 어느 한쪽이라도(outer) · `DIFFERENCE` = 첫 번째 − 두 번째(2-입력 한정) · `XOR` = 대칭차(2-입력 한정).
- 컬럼 충돌은 첫 번째 입력 우선. ([ADR 0002](adr/0002-dataframe-node-data-model.md) — pandas merge 기반)

---

## Output (6)

파이프라인 종착점. 입력은 그대로 passthrough되므로 Output 노드끼리 이어 붙일 수 있다(예: 엑셀 저장 → 텔레그램 알림).

| type | 표시 이름 | 하위 유형 | 역할 | 주요 파라미터 |
|---|---|---|---|---|
| `result_list` | 결과 리스트 | Display | 결과를 그대로 노출 (표시는 프론트 영역, 변형 없음) | 없음 |
| `candle_chart` | 캔들 차트 | Display | 종목별 OHLCV 캔들 + 이평선 부착. 거래 컬럼이 있으면 매수·청산 마커 | `period_days=120`, `ma_periods=[5,20,60]` |
| `stock_detail_card` | 종목 상세 카드 | Display | 종목별 메트릭 묶음 카드(price/fundamental/indicators/demand) | `metrics=["price","fundamental","indicators"]`, `rsi_period=14`, `ma_periods=[5,20,60]`, `demand_period_days=20` |
| `excel_download` | 엑셀 다운로드 | Export | DataFrame → xlsx 저장 | `filename`(필수), `include_columns=null` |
| `telegram_notify` | 텔레그램 알림 | Notify | 발굴 결과를 텔레그램 봇 메시지로 전송 | `chat_id`(필수), `include_columns=null`, `top_n=null` (봇 토큰은 `TELEGRAM_BOT_TOKEN` env — 스펙에 평문 미저장) |
| `discovery_persist` | 발굴 기록 DB | Persist | SQLite에 `(reference_date, ticker)` upsert로 발굴 이력 누적 | `table_name`(필수), `db_path=".cache/swing-trader.db"` |

`stock_detail_card`의 `demand` 묶음과 수급 계열 Filter/Score는 외국인·기관 데이터를 쓴다 — 명시 선택 시에만 조회한다.

---

## Liquidation (1)

보유 포지션의 청산 대상을 거르는 카테고리. 청산 역할 sub-pipeline의 종착점이며 결과를 엔진이 체결한다([ADR 0008](adr/0008-rule-pipelines-and-watchlist-state.md) 슬라이스 3).

| type | 표시 이름 | 역할 | 주요 파라미터 (전부 기본 `null` = 미사용) |
|---|---|---|---|
| `liquidation_signal` | 청산 신호 | 주입된 positions에 청산 규칙을 적용해 `exit_reason`·`price_policy` 부착, 미터치 종목은 제거 | `stop_loss_pct`, `take_profit_pct`, `hold_days`, `ma_break_period`, `disaster_stop_pct`, `vol_short_period`, `vol_long_period`, `vol_exit_ratio` |

`ma_break_period`·`disaster_stop_pct`·변동성 이탈 3종은 **노드 옵션으로 존재하지만 현행 전황 시드에는 배선돼 있지 않다**(ADR 0008 슬라이스 5 — 책 충실 복원 시 익절/손절/변동성 이탈만 유지).

---

## Meta (1)

| type | 표시 이름 | 역할 |
|---|---|---|
| `trade` | Trade | 입력 파이프라인을 `mode`에 따라 과거 시뮬 / 모의계좌 전진 / (차단된) 실계좌로 실행하는 시점 재실행기 |

**`mode`** = `백테스트`(과거 시점 시뮬) · `실테스트`(KIS 모의계좌 자동주문) · `실운영`(실계좌 — [ADR 0006](adr/0006-paper-only-hard-guard-live-blocked.md) 하드가드로 **즉시 거부**).

| 그룹 | 파라미터 |
|---|---|
| 공통 | `mode=백테스트`, `max_positions`(백테스트·실테스트 필수), `sort_by_column=null`, `stop_loss_pct=null`, `take_profit_pct=null`, `account_stop_pct=null`, `commission_pct=0.00015` |
| 백테스트 전용 | `start_date`·`end_date`(필수), `interval=1`, `entry_rule=next_day_open`(`next_day_close`/`limit_price`), `entry_limit_pct=null`, `hold_days=null`, `initial_capital=null`, `compounding=true`, `tax_pct=0.002`, `slippage_pct=0.0`, `benchmark_ticker="0001"` |
| 실험 | `block_readd_same_day=false` |

- 청산 규칙(`hold_days`/`stop_loss_pct`/`take_profit_pct`) 중 최소 하나는 있어야 한다.
- **`initial_capital`을 설정하면 거래 자체가 달라진다** — 사이징이 주 단위 반올림·현금 제약·계좌 차단기를 타기 때문. 지표를 정직하게 만들려고 이 값을 켜는 것은 금물이다([ADR 0011](adr/0011-backtest-metrics-v2-daily-mtm.md)).
- `slippage_pct` 기본 0.0 = 기존 결과와 바이트 동일. `benchmark_ticker`는 **계측 전용**이라 매매 결정에 쓰이지 않는다.
- 4역할(발굴/퇴출/타점/청산) 배선은 노드 파라미터가 아니라 **메타노드 진입 엣지의 역할 포트**(`EdgeSpec.target_port`)로 표현한다. 포트가 없으면 발굴로 해석(후방호환).

**출력**: 거래내역 DataFrame + `metrics`·`equity_curve`·`diagnostics`·`daily_node_counts` nested 컬럼 (자본 레이어를 켜면 `capital_curve` 추가). 지표 정의는 [ADR 0011](adr/0011-backtest-metrics-v2-daily-mtm.md), 진입/청산 규칙이 별도 노드가 아닌 이유는 [ADR 0003](adr/0003-entry-exit-rules-in-execution-node.md).

---

## 우회 (bypass) — 지우지 않고 층 빼기

`NodeSpec.disabled = true`인 노드는 **실행되지 않고 상류 DataFrame을 그대로 하류로 통과**시킨다. 데이터 소스도 호출하지 않는다(KIS 호출 절감은 부수 효과가 아니라 계약).

이 저장소의 검증 이력이 전부 "이 층을 빼면 어떻게 되나"(A35 on/off, 시황게이트 on/off, ⑥ on/off, 섹터층 on/off)였다. 노드를 지웠다 다시 만들거나 워크스페이스를 복제하면 두 런 사이에 의도하지 않은 차이가 끼어든다 — 우회 토글은 **"정확히 한 비트만 다른 두 스펙"을 기계가 보장**한다.

| 카테고리 | 우회 | 이유 |
|---|:---:|---|
| `filter` · `score` · `output` · `liquidation` | ✅ | 단일 입력이라 "무엇을 통과시킬지"가 자명 |
| `source` | ❌ | 입력이 없어 통과 의미 자체가 없음 |
| `combine` | ❌ | 여러 입력 중 무엇을 통과시킬지가 임의적 |
| `meta` | ❌ | 하위 파이프라인 전체(시점 순회)의 의미가 무너짐 |

- 금지 카테고리를 우회로 표시한 스펙은 실행 시 **422 검증 에러**(프론트도 실행 버튼 단계에서 차단).
- **우회 노드가 하나라도 있는 스펙은 자동매매 활성 스펙으로 배포할 수 없다** — 실험용 스펙이 무인 데몬에 실리는 사고 차단(모의 하드가드 [ADR 0006](adr/0006-paper-only-hard-guard-live-blocked.md) 정신).
- 실행 중에는 기존 `skipped` 이벤트에 `reason: "bypassed"`를 실어 보고한다(메타-전용 상류 skip과 구분).
- `disabled`는 기본 `false`라 기존 저장 워크스페이스·런 스냅샷과 완전 하위호환이고, 런 스냅샷에 그대로 기록돼 스펙 diff가 「활성 → 우회」로 읽는다.

---

## 계획 (미구현)

아래는 **아직 없는** 노드다. 이전 판 카탈로그에 구현된 것처럼 적혀 있었으나 레지스트리에 없음을 확인해 분리한다.

| 카테고리 | 노드 | 비고 |
|---|---|---|
| Source | 섹터별 / 테마별 종목 | 섹터는 현재 Filter 층(`sector_trend_filter`·`sector_momentum_filter`)으로 다룬다. Source로서의 섹터 선택은 미구현. 테마는 별도 데이터 소스 필요 |
| Output (Export) | CSV 다운로드 | 결과 패널의 JSON 다운로드·실행 이력 모달의 CSV 내보내기가 프론트에 있어 우선순위 낮음 |
| Output (Notify) | 슬랙 알림 | 텔레그램으로 알림 채널 확보. 필요 시 같은 패턴으로 추가 |
| 사용자 정의 | GUI 수식 빌더 | 사용자가 코드 없이 새 노드를 정의 (Phase 2 이후) |

---

## 확장 가이드 (신규 노드 추가 시)

1. 카테고리 결정 (Source / Filter / Score / Combine / Output / Liquidation / Meta)
2. 입출력 DataFrame 시그니처 정의 (입력 컬럼, 추가/감소하는 컬럼)
3. `Params` 모델 정의 — **`Field(description=...)`가 UI 폼과 AI 카탈로그의 설명 출처**
4. 노드 클래스 구현 + **클래스 자체 docstring**(카테고리 베이스에서 상속되지 않는다 — 이게 `GET /nodes`의 `description`)
5. `library/__init__.py`의 `ALL_LIBRARY_NODES`에 등록
6. 프론트는 별도 등록이 필요 없다 — 카테고리 목록만 `frontend/src/node-categories.ts`(백엔드 `NodeCategory`와 1:1 단일 출처)

새 카테고리 추가는 매우 드물어야 한다(`liquidation`이 마지막 사례 — 그때도 UI 미노출 사고가 났다). 도입 시 ADR을 쓸 것. 새 **메타** 노드는 시점 재실행기 메커니즘([ADR 0001](adr/0001-backtest-as-meta-node.md)) 구현이 필요해 비용이 크다.
