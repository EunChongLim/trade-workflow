# 03 — 슬리피지 파라미터 + 백테스트 가정 고지 배너

Status: ready-for-agent
크기: S · 라운드 2 · 선행: 01

## 문제

거래비용은 이미 반영되어 있다 — `commission_pct`(기본 0.00015)·`tax_pct`(기본 0.0020)가
`_net_return`(`sim_adapter.py:939-949`)과 `_CapitalBook.sell`(`:260-263`)에서 왕복 적용된다.
(리서치 보고서의 "거래비용 미반영" 갭은 오보였다.)

남은 것은 두 가지다.

1. **슬리피지 0 가정**이 전 검증 이력에 미고지 상태로 걸려 있다.
2. **백테스트가 거짓말할 수 있는 경로**를 제품이 스스로 말하지 않는다.

전황식은 2~5% 익절을 반복 누적하는 구조라 비용 민감도가 극단적이다.
현재 왕복 비용 = `2*0.00015 + 0.0020 = 0.23%`. 슬리피지를 편도 0.1%만 더해도 `0.43%` —
익절 5% 거래 하나의 8.6%가 사라지고 손절 5%와의 손익비가 구조적으로 바뀐다.

## 할 일

### A. 슬리피지 파라미터

- `BacktestParams`·`TradeParams`에 `slippage_pct: float = 0.0` 추가 (`group: "백테스트"`,
  기존 `tax_pct`의 Field 설명 스타일을 그대로 따를 것).
- 적용 지점은 **체결가 해석 함수** `_resolve_sim_entry_price` / `_resolve_sim_exit_price`
  (`sim_adapter.py:952-992`)의 **반환값**: 매수 `×(1+s)`, 매도 `×(1−s)`.
  여기서 처리하면 `_net_return`과 `_CapitalBook` 양쪽이 자동 정합된다.
- **기본값 0.0에서 기존 백테스트 결과가 바이트 동일**해야 한다. 이를 보장하는 회귀 테스트 필수.
- `limit_price` 진입 규칙에서 지정가 도달 판정 자체는 슬리피지 적용 **전** 가격으로 한다
  (도달 여부는 시장 데이터의 문제, 체결가 악화는 별개). 이 해석을 코드 주석에 남길 것.

### B. 가정 고지 배너

`BacktestMetricsView` 상단(지표 카드 위)에 접을 수 있는 한 줄 배너. 기본은 접힘, 요약 한 줄만 노출.

요약 줄:
> 가정: 왕복 비용 **X.XX%** (수수료 c% ×2 · 세금 t% · 슬리피지 s% ×2) · 체결 `{entry_rule}` · 생존편향 있음 ⓘ

펼치면 4항목:

1. **거래비용** — 수수료/세금/슬리피지 각 값과 왕복 합계. 익절 목표(`take_profit_pct`)가
   설정돼 있으면 "익절 목표의 **N%**가 비용" 한 줄 추가.
2. **체결 가정** — `entry_rule` 값을 사람 말로("익일 시가 체결" 등). 호가단위 반올림·
   상하한가·VI·거래정지 미모델링임을 명시.
3. **생존편향** — 「유니버스 = KIS `.mst` **현재 상장 종목 스냅샷**. 상장폐지·거래정지 종목이
   빠져 있어 과거 구간 수익률이 과대 계상될 수 있음」
   (`nodes/library/sources.py`의 `get_all_tickers`가 현재 스냅샷이라 사실).
4. **지표 기준** — 이슈 01의 `equity_basis`(`capital` / `slot`)를 사람 말로.
   `slot`이면 "슬롯 균등분할 가정 — 실제 주 단위 반올림·현금제약 미반영".

배너는 **경고가 아니라 고지**다. 빨간 에러 톤이 아니라 중립 정보 톤으로.
값은 전부 결과 데이터에서 읽어야 한다(하드코딩 금지) — 파라미터가 결과에 실려 오지 않으면
`metrics`에 `assumptions` dict를 부착해 내려보내라.

## 테스트

- `slippage_pct=0.0`에서 거래 레코드·메트릭이 변경 전과 동일 (회귀 게이트).
- `slippage_pct>0`에서 진입가 상승·청산가 하락이 순수익률에 정확히 반영되는지 수치 검증.
- 왕복 비용 계산 순수 함수 + 프론트 포맷터 vitest.

## 건드릴 파일

`backend/src/swing_trader/nodes/sim_adapter.py`, `nodes/library/trade.py`,
`frontend/src/BacktestMetricsView.tsx`, `frontend/src/backtest-metrics.ts`

**손대지 말 것**: `ResultPanel.tsx`, `DiagnosticsView.tsx`, `RunHistoryModal.tsx`, `TradeMonitorModal.tsx`
(라운드 2의 다른 작업이 점유)
</content>
