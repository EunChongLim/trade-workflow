# 백테스트 지표 v2 — 일별 MTM 자산곡선을 진실원본으로

이 저장소의 판단 이력(손절 3→5%, 시황 게이트 ON/OFF, A35 채택, 가설 1~8b 비교)은 전부 백테스트 숫자 위에서 내려졌다. 그런데 그 숫자를 만들던 headline 곡선은 **성과 곡선이 아니었다** — 청산 이벤트에만 점을 찍는 산술 누적이라 시간축도 복리도 아니었고, 그래서 MDD가 실현 손익만 반영했다(보유 중 평가손실 무시 = **구조적 과소 계상**). 계측을 정직하게 고치되, **거래 시뮬레이션은 한 바이트도 바꾸지 않는다**는 것이 이 결정의 뼈대다.

근거 이슈: [.scratch/product-benchmark/issues/01-metrics-honesty-and-benchmark.md](../../.scratch/product-benchmark/issues/01-metrics-honesty-and-benchmark.md), PRD [.scratch/product-benchmark/PRD.md](../../.scratch/product-benchmark/PRD.md).

## 맥락 — 옛 headline이 무엇이었나 (수술 직전 커밋 `616b2e6` 기준)

- `_compute_equity_curve`(`sim_adapter.py:1104-1140`) — `cum += return_pct / max_positions`. **산술 합산**(복리 아님)이고 점을 **청산일에만** 찍는다(이벤트축). 시간축이 아니므로 CAGR을 유도할 수 없다.
- 그래서 `max_drawdown = min(drawdown)`(`:1159`)은 **실현 손익 기준**이다. 보유 중 평가손실이 곡선에 존재하지 않으니 구조적으로 얕게 나온다.
- `sharpe_ratio`(`:1155-1156`) — `mean(거래별 수익률) / pstdev(거래별 수익률)`. 기간 정규화·연율화·무위험수익률이 전부 없다. **이름이 거짓말을 한다**: 거래 빈도가 다른 두 런 사이에 비교가 성립하지 않는다.
- `_CapitalBook.record_day`(`:265-274`)는 **이미 정직한 일별 MTM 곡선**을 만들고 있었다. 다만 `initial_capital`을 설정한 런에만 존재했고(`capital_return`·`capital_max_drawdown`), headline은 여전히 부정직한 쪽이었다.
- `api/run_history.py`의 `_SUMMARY_METRIC_KEYS`도 부정직한 쪽만 노출했다 — 런 이력 목록과 AI 조수(`read_backtest_result`)가 보던 숫자가 그것이다.

## 결정

### ① 일별 MTM 곡선이 진실원본 — 자본 레이어와 독립

엔진은 이미 영업일을 순회한다. `initial_capital`이 꺼져 있어도 매 영업일 포트폴리오 가치를 기록한다(`_SlotBook`, `sim_adapter.py`).

- 슬롯 균등 분할(`max_positions`) 가정 유지 — 슬롯 하나가 `1/max_positions`, 포지션 없는 슬롯은 현금(기여 0).
- 청산분 기여 = `_net_return`(수수료·세금) 확정값, 보유분 기여 = 그날 종가를 **"지금 팔면 얼마"**로 환산한 MTM(같은 `_net_return` + 매도 슬리피지). 셋 중 하나라도 빠지면 청산 순간 곡선이 점프하고(불연속) 보유 내내 평가가 낙관 쪽으로 기운다.
- `initial_capital`이 설정된 런은 `_CapitalBook.curve`(실제 현금계좌 MTM)가 진실원본이고 슬롯 곡선은 만들지 않는다.
- 두 경우 모두 **같은 키·같은 스키마**(`equity_curve = [{date, equity, cumulative_return, drawdown}]`)로 노출하고, 어느 자로 잰 것인지는 `equity_basis: "capital" | "slot"`이 알린다. 프론트는 분기하지 않고 **고지만** 한다.

### ② 지표 재정의 — 일별 수익률 기반 (연 252영업일, 무위험수익률 0)

| 키 | 정의 |
|---|---|
| `total_return` | `equity[-1]/equity[0] − 1` |
| `max_drawdown` | `min(drawdown)` — **미실현 포함** |
| `cagr` | `(equity[-1]/equity[0]) ** (252/N) − 1`, N = 곡선 포인트 수 |
| `sharpe_ratio` | `mean(r)/pstdev(r) × √252`, 산포 0이면 0.0 |
| `sortino_ratio` | `mean(r)/하방편차 × √252`. 하방편차 = `√(Σ min(r,0)²/N)`(MAR=0 관례) — *손실들끼리의 산포*가 아니다. 하방 없으면 `None` |
| `calmar_ratio` | `cagr / abs(max_drawdown)`, MDD 0이면 `None` |
| `profit_factor` | `Σ(이익 거래 순손익) / abs(Σ(손실 거래 순손익))`, 손실 0건이면 `None` |
| `exposure` | 보유 슬롯 비율의 일별 평균 |

`win_rate`·`trade_count`·`avg_return`·`avg_hold_days`는 정의 불변(거래 집계라 곡선과 무관).

**정의할 수 없는 값은 0으로 꾸미지 않고 `None`으로 비운다.** 특히 자산이 0 이하로 소진된 런의 CAGR은 "성장 0%"가 아니라 미정의이며, 그 사실은 `equity_depleted` 플래그로 표면화한다(파산 런이 CAGR 0.0%로 보이던 오보의 수리).

### ③ 코스피 벤치마크 병기

`benchmark_ticker`(기본 `"0001"` = 코스피, `MarketTrendFilterNode`와 같은 체계)로 동일 기간 지수 일봉을 조회해 `equity[0]` 기준으로 정규화한 buy&hold 곡선을 각 포인트에 `benchmark_equity`로 병기하고, `benchmark_return`·`benchmark_cagr`·`benchmark_max_drawdown`·`excess_cagr`·`beta`·`alpha`를 낸다. 조회는 **기존 cutoff 경로**(`DataSource.get_index_ohlcv`)를 그대로 타 look-ahead 위협면을 새로 만들지 않는다. 조회 실패는 경고 로깅 후 벤치마크 없이 진행한다(텔레그램 노드 패턴과 일관 — 계측 사정으로 발굴 결과를 버리지 않는다).

### ④ `metrics_version: 2` + 옛 값 개명 보존

과거 런 기록과의 연속성을 위해 옛 headline을 지우지 않고 **개명해 보존**한다.

| 옛 키 (v1) | 새 이름 | 무엇이었나 |
|---|---|---|
| `total_return` | `slot_return_approx` | 거래별 수익률 ÷ 슬롯 수의 산술 합산 |
| `max_drawdown` | `realized_max_drawdown` | 실현 손익만 반영한 낙폭 |
| `sharpe_ratio` | `trade_edge_ratio` | 거래별 평균 ÷ 표준편차 (기간 정규화 없음) |

`_compute_realized_curve`는 headline에서 물러났을 뿐 **이 세 값의 산출원으로 남는다**. 기록에 `metrics_version`이 없으면 v1이다.

### ⑤ 혼합 비교는 UI가 차단

- 런 이력 목록·A/B 비교 뷰: v1 런에 **"구버전 지표" 배지**(`isLegacyMetrics` — *지표가 있는데 버전이 없을 때만*. 거래 0건 런은 애초에 `metrics`가 없고, 그건 "구버전"이 아니라 "지표 없음"이다).
- A/B 비교에서 한쪽이 v1이면 그 지표 행은 나란히 놓지 않고 이유를 문장으로 보여준다 — 같은 이름이어도 다른 자로 잰 값이기 때문.
- 지표 카드에는 `equity_basis` 고지(`formatBasisAssumption`)를 상시 노출한다. 슬롯 basis는 "비복리·주 단위 반올림 미반영"을 말로 밝힌다.

### ⑥ `_SUMMARY_METRIC_KEYS` 갱신

런 이력 목록 요약 = `total_return`·`cagr`·`excess_cagr`·`max_drawdown`·`sharpe_ratio`·`win_rate`·`trade_count`·`metrics_version`. AI 조수의 `read_backtest_result`도 같은 값을 읽는다 — **사람과 AI가 같은 숫자를 본다.**

## 거부한 대안

### `initial_capital` 기본값 자동 주입 (가장 중요한 기각)

"자본 레이어를 켜면 이미 정직한 곡선이 있으니 기본값을 주입하자"는 제안을 **기각한다.**

자본 레이어는 계측 레이어가 아니다. 켜지는 순간 사이징이 **주 단위 반올림**(`decide_qty`)·**현금 제약**·**계좌 10% 차단기**를 타고, 그래서 **진입 종목·수량·청산 시점 자체가 달라진다.** 즉 이 주입은 "지표를 고치는" 변경이 아니라 **시뮬레이션을 바꾸는** 변경이다. 계측을 고치려다 계측 대상을 바꾸면, 그 전후 숫자는 애초에 비교 불가가 되고 이 저장소의 판단 이력 전체가 근거를 잃는다.

**계측 수정이 시뮬레이션을 바꿔선 안 된다** — 이 원칙을 사람 눈이 아니라 기계가 지킨다: 3종목·15영업일·손절/익절/시간/데이터끝 혼합 시나리오의 거래 레코드와 자본 레이어 주수를 수술 *이전* 코드에서 떠 고정한 **골든 회귀 게이트**(커밋 `9a607af`, `tests/nodes/library/test_backtest_metrics.py`)가 그것이다.

대신 채택한 것이 결정 ① — 자본 레이어와 **무관하게** 일별 MTM 곡선을 산출해 미실현 포함 MDD를 확보한다.

### 옛 키 삭제 / 옛 런 일괄 마이그레이션

과거 런 30여 개는 그 시점 코드가 만든 기록이다. 새 정의로 소급 계산하려면 그 시점의 일별 종가가 곡선에 없다 — 없는 데이터를 지어내는 셈이라 하지 않는다. 대신 개명 보존 + 배지 + 비교 차단으로 "섞지 마라"만 보장한다.

### 슬롯 basis와 자본 basis의 평가식 통일

통일하지 않는다. 자본 basis의 보유분 평가(`_CapitalBook._equity`)는 `주수 × 종가`로, 아직 팔지 않았으니 매도 수수료·세금을 미리 빼지 않는 **실제 계좌 평가액**이다. 반면 슬롯 basis는 미실현분에도 왕복 비용 반영값(`_net_return`)을 쓴다. 그래서 같은 시나리오라도 두 basis의 MDD·샤프가 왕복 비용(≈0.2%p)만큼 체계적으로 어긋난다.

여기를 통일하려면 `_equity`를 고쳐야 하는데, 그 값은 `decide_qty`(복리 사이징)와 계좌 차단기 임계의 **입력**이다 — 건드리면 거래가 바뀐다(위 절대 제약 위반). 두 basis는 서로 다른 질문에 답한다: 자본 basis는 "내 계좌가 실제로 얼마였나", 슬롯 basis는 "확정분과 미실현분을 같은 자로 재면 얼마인가". `equity_basis`로 구분해 노출하고 **UI가 어느 자인지 항상 밝힌다**.

## 귀결 — 과거 검증 결론을 어떻게 다시 읽을 것인가

v1 MDD는 실현 기준이라 **과소 계상**돼 있었다. 다만 이 저장소의 결론들이 전부 같은 숫자를 본 것은 아니다. **어느 키를 인용했는지**에 따라 재해석 필요 여부가 갈린다.

### 재해석이 필요 없는 결론 — 자본 레이어(일별 MTM)로 이미 측정된 것

전황 방법론 진단([ADR 0008](0008-rule-pipelines-and-watchlist-state.md) 슬라이스 6·7·8 및 2026-06-10 개정)의 수치는 분석 스크립트(`.scratch/regime-diagnosis/run_*.py`)가 일관되게 **`capital_return`·`capital_max_drawdown`**을 인용했다 — 즉 `_CapitalBook`의 일별 MTM 곡선이고, v2 headline과 **같은 계보의 자**다.

- 손절 3→5% (capital −3.97% → +4.13%, 승률 40→51.5%)
- A35 채택 (capital +11.28%, MDD −14.96% → −9.50%)
- 2022 OOS·시황 게이트 OFF 반증 (capital +11.88% → −12.14%, MDD −9.48% → −22.55%)
- 섹터 cap 폐기 (cap1 capital +11.28% → +0.60%)
- 타점 골든크로스 반증(−14% vs 눌림 −4%), 청산 책 충실 복원(⑥ON −0.06% vs OFF +1.86%)

이 결론들의 **수익·MDD 대소 관계와 채택/기각 판정은 그대로 유효하다.** 단서 둘: (1) 자본 basis MDD는 매도 비용 미차감이라 슬롯 basis보다 왕복 비용만큼 낙관적이다(위 "통일하지 않는다" 참조), (2) 이 수치들은 여전히 2023–24 in-sample 가설값이라는 ADR 0008 개정의 단서가 그대로 살아 있다.

거래 집계 지표(승률·거래 수·평균 보유일·손익비·exit 사유 분포·funnel·분기 분해)는 곡선과 무관해 **정의가 바뀌지 않았다** — 슬6의 진단 계측 결론은 전부 그대로다. 시뮬레이션 결과(진입/청산 종목·날짜·가격) 역시 골든 게이트로 불변이 고정돼 있다.

### 재해석이 필요한 결론 — headline(슬롯 산술합)으로 측정된 것

가설 1~8b 시리즈 비교([.scratch/hypothesis-tracking/01-h1-h3-h4-analysis.md](../../.scratch/hypothesis-tracking/01-h1-h3-h4-analysis.md), 2026-05-25)의 표는 `total_return`(= 이제 `slot_return_approx`)과 `Sharpe`(= 이제 `trade_edge_ratio`) 열로 가설을 줄 세웠다.

- **순위는 대체로 살아 있다** — 9개 가설이 같은 기간·같은 조건(initial_capital 100만·max_positions 5·복리)에서 *같은 자*로 재졌으므로 상대 비교의 근거가 사라지지는 않는다. 표에 `capital_return` 열이 병기돼 있는 점도 순위를 지지한다(가설 7이 두 열 모두 1위).
- **그러나 "Sharpe" 열은 연율화 샤프가 아니다.** 거래별 평균÷표준편차이므로 거래 수가 크게 다른 가설(예: 7건짜리 가설 6, 2건짜리 8X) 사이에서는 애초에 비교가 성립하지 않는다. `trade_edge_ratio`라는 이름으로 읽어야 한다.
- **가장 중요한 것: 그 표에는 MDD 열이 아예 없었다.** "추세/약세 시기 보완 포트폴리오 = robust"라는 결론은 *위험 축을 재지 않은 채* 내려진 것이다. v1에서 MDD를 봤더라도 실현 기준이라 얕게 나왔을 값이다. 이 결론을 유지하려면 v2로 **재실행**해 미실현 포함 MDD·exposure·calmar를 보고 다시 판단해야 한다.

### 일반 규칙

1. **v1 런과 v2 런의 `total_return`·`max_drawdown`·`sharpe_ratio`를 나란히 놓지 말 것.** 이름이 같고 자가 다르다 (UI가 차단하지만 사람 손으로 옛 문서를 옮겨 적을 때 뚫린다).
2. **옛 문서의 숫자를 고쳐 쓰지 말 것.** 그 시점 코드가 만든 기록이므로 그대로 두고, 어느 키였는지를 밝힌다.
3. **위험 판단이 걸린 결론은 재실행이 답이다.** 수익률 대소는 대체로 유지되나 위험 지표는 다시 읽어야 한다.

## 함의

- **슬롯 곡선의 `total_return`은 복리가 아니다.** 슬롯 몫이 항상 초기 자산의 `1/max_positions`라 손익이 다음 베팅 규모로 재투자되지 않는다. 여기서 얻는 것은 *시간축*과 *미실현 포함 평가*이지 복리가 아니다 — 진짜 복리 곡선은 `initial_capital`을 설정해야 나온다(그때는 거래 자체가 달라진다는 점이 위 기각 사유의 이면이다).
- **곡선 포인트가 늘어난다.** 이벤트축(청산 수) → 시간축(영업일 수)이라 런 기록·차트 데이터가 커진다. 런 이력의 read-time 투영(curve strip)이 이미 그 부담을 흡수한다(ADR 0010 개정 2026-07-10).
- **월별 수익률 표·드로다운 구간 표·과최적화 카운터는 이 곡선이 있어야 성립한다** — 이벤트축 곡선에서는 "그 달의 마지막 값"이 정의되지 않았다. 이슈 06의 산출물은 전부 이 결정의 파생이다.
- **CAGR·샤프·소르티노·칼마는 짧은 런에서 과장된다.** 252영업일 연율화는 표본이 짧을수록 외삽 폭이 커진다. `exposure`가 낮은(대부분 현금인) 런의 샤프도 같은 이유로 조심해서 읽어야 한다.
- **벤치마크 없는 런이 존재한다.** 지수 조회 실패 시 벤치마크 지표가 통째로 빠지므로 UI는 그 카드를 숨긴다(0으로 채우지 않는다).
