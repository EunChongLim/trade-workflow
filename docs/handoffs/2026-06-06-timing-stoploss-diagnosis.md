# 핸드오프 — 타점/손절 진단 + 진단 계측 도입 (2026-06-06)

> [2026-06-05 6층 진단](2026-06-05-jeonhwang-6layer-diagnosis.md)·[청산 복원](2026-06-05-liquidation-trend-redesign.md)의 **"진입(타점)/시황 병목"** 후속. 청산은 책충실 고정, 이번엔 진입품질을 팠다.

## 현재 상태

진단 계측(diagnostics) TDD 도입 + 타점/손절 진단 완료. 백엔드 **708 통과·ruff clean**. 핵심 성과: **손절폭 3→5%로 2023-24 capital −3.97%→+4.13%**(단일 변수, ⑥ OFF).

## 진단 계측 (TDD — `sim_adapter._compute_diagnostics` + `_summarize_funnel`)

성과 `metrics`와 **분리된 별도 `diagnostics` 컬럼**(7키 정확비교 테스트 회귀 0):
- **exit_reason 분포**(사유별 건수·평균수익) · **손익비**(payoff) · **funnel**(발굴→타점→진입 연인원·watchlist 크기·슬롯막힘) · **분기별 분해**.
- 목적: **진입량(funnel) vs 진입품질(exit/payoff)** 병목 분리. 테스트 5개. `run_hypothesis_backtest` 출력 + `--stop-loss/--take-profit` override. `scripts/grid_stop_take.py` 신규(손절×익절 그리드).

## 핵심 진단 (2023-2024, capital) — 가설→검증 루프 (grill→백테스트)

| 의심 | 검증 | 결과 |
|---|---|---|
| 타점 = 떨어지는 칼날 → 골든크로스 반등 | timing-gc-v1 백테스트 | ❌ **−14.2%** (눌림 −4%보다 악화) |
| 손절폭 −3% 타이트 | 손절/익절 그리드 | ✅ **−5%가 결정적** |

- **골든크로스 반증**: 일봉 5/10 GC는 "반등 시작"이 아니라 "이미 오른 뒤"=고점 추격. 눌림(저점 매수)이 책 충실(추세.txt *"우상향 종목을 낮은 가격에 매수"*). **반등 직관으로 책 덮을 뻔 → 데이터가 반증**(슬5 청산 교훈 재현 회피). 눌림 타점 확정.
- **손절폭 그리드**:
  - 손절 3→4→5%(익절 5%): capital −3.97→−0.23→**+4.13%**, 승률 40→47→**51.5%**, 손절:익절 98:65→**66:70**.
  - 익절 5→7→10%: 승률 **30%로 폭락**(−16~−24%) → **책 손익비("2~5% 익절 빈도, 큰 한 방 아님" p158) 데이터 재입증**. 익절 확대 = 큰 한 방 노림 = 실패.
  - **최적 (손절5/익절5)**: capital +4.13%, 승률 51.5%, avg_hold 3.6일(여전히 짧은 익절), MDD −15%. 8분기 중 5 플러스. 책충실(손절 "3 or 5%"·익절 "2~5% 상단").

## 변경

- 시드 `sizing-v1`·`6layer-v1` 손절 0.03→**0.05**(liquidation_signal + trade 폴백). `timing-gc-v1`(골든크로스, **실패 변종**) 보존.
- `sim_adapter`(`_compute_diagnostics`/`_summarize_funnel` + funnel 카운터), test_backtest 5개, `run_hypothesis_backtest`(diagnostics 출력 + stop/take override), `grid_stop_take.py`.

## 잔존 약점 → 다음

1. **2023Q2~Q3**(상승장 내 조정기): 손절완화가 역효과(−0.90·−0.85). *국면별 손절폭*?
2. **2024Q4 −5.99%**(계엄 갭 급락, 6건): 손절폭 무관 → **시황(B) 3구간 보유분 방어** 영역.
3. **⑥ON 재평가**: 6layer-v1(손절5 반영)로 ⑥ 기여 재측정(이전 ⑥ON<OFF는 손절3 때라 무효).
4. **(B) 시황 3구간 비중차등**(설계 §5 2차 과제 — 게이트→비중 노브).

## 참조

- 메모리 `project_swing_trader_autotrade_pivot`(자동 로드).
- [ADR 0008](../adr/0008-rule-pipelines-and-watchlist-state.md) 슬라이스 6.
- 백테스트: `cd backend && .venv/Scripts/python.exe scripts/run_hypothesis_backtest.py --name claude/jeonhwang-watchlist-sizing-v1 --start 2023-01-01 --end 2024-12-31 [--stop-loss 0.05 --take-profit 0.05]` · 그리드 `scripts/grid_stop_take.py`.
