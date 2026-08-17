# 01 — 백테스트 지표 정직성 수술 + 코스피 벤치마크 병기

Status: ready-for-agent
크기: L · 라운드 1 · 선행: 없음 (03·06·08이 이걸 기다림)

## 문제

`_compute_equity_curve`(`backend/src/swing_trader/nodes/sim_adapter.py:1104-1140`)가 만드는 곡선은
성과 곡선이 아니다.

- `cum += float(t["return_pct"]) / max_positions` — **산술 합산**. 복리 아님.
- **청산일에만 포인트를 찍는다** → 시간축이 아니라 이벤트축. CAGR을 유도할 수 없다.
- 따라서 `max_drawdown = min(drawdown)`이 **실현 손익 기준**이다. 보유 중 평가손실을 통째로 무시하므로
  **구조적으로 과소 계상**된다.
- `sharpe_ratio`(`:1154-1156`)는 `mean(거래별 수익률)/pstdev(거래별 수익률)`. 기간 정규화·연율화·
  무위험수익률 전부 없음 → **이름이 거짓말을 한다**. 거래 빈도가 다른 두 런 사이 비교 불가.

`_CapitalBook.record_day`(`:265-273`)는 이미 정직한 일별 MTM 곡선을 만들지만 `initial_capital`을
설정한 경우에만 존재하고, headline 지표는 여전히 부정직한 쪽이다.
`backend/src/swing_trader/api/run_history.py:20`의 `_SUMMARY_METRIC_KEYS`도 부정직한 쪽만 노출한다.

## 절대 제약 (위반 시 반려)

**거래 시뮬레이션 결과가 바뀌어선 안 된다.** 같은 스펙·같은 기간이면 진입/청산 종목·날짜·가격이
바이트 동일해야 한다.

특히 **`initial_capital`에 기본값을 주입하지 말 것.** 자본 레이어가 켜지면 사이징이
주 단위 반올림(`decide_qty`)·현금 제약·계좌 10% 차단기를 타므로 거래 자체가 달라진다.
이 이슈는 *계측만* 고친다.

## 할 일

### A. 일별 MTM 곡선 (자본 레이어와 독립)

엔진은 이미 영업일을 순회한다. 자본 레이어가 꺼져 있어도 매 영업일 포트폴리오 가치를 기록하라.

- 슬롯 균등 분할(`max_positions`) 가정 유지. 포지션 미보유 슬롯은 현금(수익률 0).
- 보유 포지션의 **미실현** 기여는 `_day_close(ds, ticker, d)` 종가로 MTM.
- 청산된 포지션의 기여는 기존 `_net_return`(수수료·세금 반영) 확정값을 사용.
- 산출: `equity_curve = [{date, equity, cumulative_return, drawdown}]` — **모든 영업일** 포인트.
- `initial_capital`이 설정된 경우에는 `_CapitalBook.curve`(실제 현금계좌 MTM)를 진실원본으로 쓰고,
  위 슬롯 곡선은 만들지 않는다. 두 경우 모두 **같은 키 이름·같은 스키마**로 노출해
  프론트가 분기하지 않게 하라. 어느 쪽인지는 `equity_basis: "capital" | "slot"` 필드로 알린다.

### B. 지표 재정의

일별 수익률 `r_t = equity_t / equity_{t-1} - 1` 기반. 연 252영업일 가정.

| 키 | 정의 |
|---|---|
| `total_return` | `equity[-1]/equity[0] - 1` (복리 실현) |
| `max_drawdown` | `min(drawdown)` — **미실현 포함** |
| `cagr` | `(equity[-1]/equity[0]) ** (252/N) - 1`, N=영업일 수 |
| `sharpe_ratio` | `mean(r)/std(r) * sqrt(252)`, `std(r)==0`이면 0.0 |
| `sortino_ratio` | `mean(r)/downside_std(r) * sqrt(252)`, downside=`r<0`만. 하방 없으면 `None` |
| `calmar_ratio` | `cagr / abs(max_drawdown)`, MDD 0이면 `None` |
| `profit_factor` | `Σ(이익 거래 순손익) / abs(Σ(손실 거래 순손익))`, 손실 0이면 `None` |
| `exposure` | 보유 슬롯 비율의 일별 평균 = `mean(보유포지션수 / max_positions)` |

`win_rate`·`trade_count`·`avg_return`·`avg_hold_days`는 현행 유지.

### C. 하위호환 — 옛 숫자를 지우지 말 것

과거 런 기록 30여 개와의 연속성을 위해 옛 값은 **개명해서 보존**한다.

- 옛 `total_return`(슬롯 산술합) → `slot_return_approx`
- 옛 `max_drawdown`(실현 기준) → `realized_max_drawdown`
- 옛 `sharpe_ratio`(거래별 평균/표준편차) → `trade_edge_ratio`
- `metrics_version: 2` 필드 추가. 기존 기록엔 없으므로 프론트는 없으면 v1로 간주.

`api/run_history.py`의 `_SUMMARY_METRIC_KEYS`를 신규 키 기준으로 갱신하고,
`RunHistoryModal` 목록에서 **v1 런에는 배지("구버전 지표")를 달아 신·구 숫자를 섞어 비교하는 사고를 UI가 차단**하라.

### D. 코스피 벤치마크 병기

- `BacktestParams`/`TradeParams`에 `benchmark_ticker: str | None` 추가(기본 = 코스피 지수 코드).
  `None`이면 벤치마크 전체를 건너뛴다.
- 백테스트 종료 시 `get_index_ohlcv`로 동일 기간 지수 일봉 조회 → `equity[0]` 기준 정규화한
  buy&hold 곡선을 `equity_curve` 각 포인트에 `benchmark_equity` 필드로 병기.
  **반드시 기존 cutoff 경로를 그대로 탈 것** (look-ahead 위협면 신설 금지).
- 지표 추가: `benchmark_return`, `benchmark_cagr`, `benchmark_max_drawdown`,
  `excess_cagr`(= `cagr - benchmark_cagr`),
  `beta` = `cov(r_s, r_b)/var(r_b)`, `alpha` = `(mean(r_s) - beta*mean(r_b)) * 252`.
- 지수 조회 실패는 **경고 로깅 후 벤치마크 없이 진행**(발굴 결과를 버리지 않는다 — 텔레그램 노드 패턴과 일관).

### E. 프론트 표시

`frontend/src/backtest-metrics.ts` 타입 확장 + `BacktestMetricsView.tsx`:

- 자본곡선 차트에 **회색 벤치마크 라인 오버레이**(범례 포함).
- 지표 카드를 2그룹으로: **[수익]** total_return · cagr · 코스피 대비(`excess_cagr`, "+N.Np" 표기) ·
  benchmark_return / **[위험·품질]** max_drawdown · sharpe · sortino · calmar · profit_factor ·
  win_rate · exposure · trade_count · avg_hold_days.
- 카드 그리드는 **섹션 + 카드 컴포넌트 구조**로 만들어 이후 이슈(03·06)가 카드만 꽂으면 되게 하라.
- 각 카드에 `title` 툴팁으로 정의 한 줄(예: "연율화 샤프 — 일별 수익률 기준, 무위험수익률 0 가정").
- v1 런(= `metrics_version` 없음)을 열면 신규 카드 자리에 "구버전 지표 — 재실행 필요" 안내.

## 테스트 (TDD)

- 곡선: 고정 거래 시나리오로 일별 포인트 수 = 영업일 수 검증, 보유 중 평가손실이 `max_drawdown`에
  반영되는지(실현 기준보다 깊어지는지) 회귀.
- 각 지표 공식별 단위 테스트(경계: 거래 0건, 손실 0건, 표준편차 0, MDD 0).
- **회귀 게이트(필수)**: 기존 백테스트 통합 테스트에서 *거래 레코드*가 변경 전후 동일함을 확인.
- 벤치마크: fake `get_index_ohlcv`로 beta/alpha/excess 검증 + 조회 실패 시 graceful degradation.
- 프론트: `backtest-metrics.ts` 포맷터/파생값 단위 테스트, v1/v2 분기.

## 건드릴 파일

`backend/src/swing_trader/nodes/sim_adapter.py`, `nodes/library/trade.py`,
`backend/src/swing_trader/api/run_history.py`, `backend/src/swing_trader/run_history.py`,
`frontend/src/backtest-metrics.ts`, `frontend/src/BacktestMetricsView.tsx`,
`frontend/src/RunHistoryModal.tsx`(v1 배지 + 요약 컬럼)

**손대지 말 것**: `frontend/src/ResultPanel.tsx`, `LibraryPanel.tsx`, `PipelineCanvas.tsx`,
`CanvasNode.tsx`, `App.tsx`, `types.ts` (라운드 1의 다른 작업과 충돌)
</content>
