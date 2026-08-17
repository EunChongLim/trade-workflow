# 06 — 월별·연도별 수익률 표 + 드로다운 이벤트 표 + 실험 카운터·과최적화 배지

Status: ready-for-agent
크기: M · 라운드 4 · 선행: 01 (일별 `equity_curve`가 있어야 성립)

## 배경

- "2023·24는 좋고 2022는 나빴다"는 **손으로 별도 런을 돌려** 확인한 사실이었다(2022 OOS 검증).
  연×월 표가 있으면 한 번의 장기 런으로 자동으로 드러난다.
- 더 중요한 건 과최적화 탐지 — **수익이 몇 달에 몰려 있으면 우연일 확률이 높다**는 신호는
  이 표에서만 보인다.
- MDD 숫자 하나는 "며칠 만에 회복했나"를 말해주지 않는다. 실제 감내 가능성은 회복 기간이 결정한다.
- 손절 3/5/7/10%, A35/A30, 20-B/C/D/E, 익절 5/7/10% — 수십 회의 파라미터 탐색을
  **아무도 세어주지 않았고**, 그 탐색 대부분이 **같은 2023-24 구간에서** 이뤄졌다.
  A35 채택(+11.28%)이 진짜 발견인지 그 구간 과적합인지 가르는 유일한 정보가 "몇 번째 시도였나"인데
  그 정보가 어디에도 없다.

## 할 일

### A. 월별·연도별 수익률 표 (백엔드 집계 + 프론트 표)

- 이슈 01의 일별 `equity_curve`에서 월말 equity 추출 → 월 수익률 행렬.
- 백엔드 산출: `metrics["monthly_returns"] = {"2024": {"01": 0.021, ..., "YTD": 0.153}, ...}`
  (키는 문자열, 값은 분수). 거래가 없는 달도 0.0으로 채운다(공백이면 표가 어긋난다).
- 프론트 `MonthlyReturnsTable.tsx`: 연(행) × 월 12열 + 연간 합계 열.
  셀 색상 = 수익/손실 농도(**색 방향은 이 저장소 기존 관례를 따를 것**).
  히트맵 이미지가 아니라 **숫자를 읽을 수 있는 표**로.
- 벤치마크(이슈 01의 `benchmark_equity`)가 있으면 각 연도 행 아래에 회색 벤치마크 행을 병기.

### B. 드로다운 이벤트 표

- `equity_curve`를 훑어 peak → 저점 → 회복 구간 추출. 깊이 내림차순 **상위 5개**.
- 컬럼: 고점일 / 저점일 / 회복일 / 깊이% / 지속 영업일 / 회복 소요일.
  미회복 구간은 회복일·회복 소요일을 "미회복"으로.
- 추출 로직은 순수 함수(백엔드 `sim_adapter.py` 또는 프론트 중 한 곳에만 — **백엔드 권장**,
  런 이력에 저장되어 나중에 비교 가능해야 하므로) + 단위 테스트.

### C. 실험 카운터 + 과최적화 배지

`run_history`에는 이미 캔버스 키별 런이 저장되어 있다.

- 결과 패널·이력 목록에 「이 캔버스에서 **N번째** 백테스트」 배지.
- 경고 배지 3종 — **차단하지 않고 카운터로만** (QuantConnect 파워 게이지 방식):
  1. `trade_count < 30` → 「표본 부족: 거래 N건」
  2. 연율화 `sharpe_ratio > 3` → 「비현실적 샤프 — 과최적화 의심」
     (이슈 01의 **진짜** 연율화 샤프 기준. v1 런에는 적용하지 말 것)
  3. 새 런의 `start_date`~`end_date`가 이 캔버스 직전 런과 같으면
     「in-sample 반복 M회 — OOS 구간 미검증」
- 이력 목록에 **백테스트 기간(start~end) 컬럼 추가** — 현재 없어서 기간이 다른 런이
  나란히 놓여도 구분이 안 된다. (이슈 08이 이 컬럼에 의존한다)

## 범위 밖

- PSR / Deflated Sharpe / 몬테카를로 유의성 검정
- 수익률 분포 히스토그램·롤링 지표 차트
- 자동 차단·강제 게이트 (**판단은 사용자 몫, 도구는 세어주기만 한다**)
- 기존 `diagnostics.quarter_breakdown`과의 통합 — **진입일 기준이라 다른 물건.** 둘 다 유지.

## 건드릴 파일

`backend/src/swing_trader/nodes/sim_adapter.py`, `backend/src/swing_trader/run_history.py`,
`backend/src/swing_trader/api/run_history.py`,
`frontend/src/BacktestMetricsView.tsx`, 신규 `MonthlyReturnsTable.tsx`,
`frontend/src/backtest-metrics.ts`, `frontend/src/RunHistoryModal.tsx`

**손대지 말 것**: `nodes/pipeline.py`, `nodes/base.py`, `CanvasNode.tsx`, `ParameterPanel.tsx`,
`PipelineCanvas.tsx`, `types.ts` (라운드 4의 다른 작업이 점유)

**색은 반드시 이슈 05의 디자인 토큰(`var(--…)`)을 쓸 것.** 하드코딩 hex 금지.
</content>
