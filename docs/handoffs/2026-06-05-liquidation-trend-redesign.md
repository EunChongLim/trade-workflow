# 핸드오프 — 청산 추세화 + 실작동 진단 (2026-06-05, 후속)

> ⚠️ **정정 (당일 후속, `4a77dcc`)**: 아래 '추세화'(고정 익절 제거·20일선까지 보유)는 **전황 책을 터틀류 일반 추세추종으로 덮은 오류**였다 — 사용자 지적 + 책 재대조로 **책 충실 복원**(ADR 0008 슬5 정정). 전황 청산 = 익절 2~5% 빈도(손익비 책 p158: *"큰 한 방 아님"*) + 손절 3~5% + 변동성 이탈① + 계좌10%③. **avg_hold 1.6일 = 추세추종 무력화가 아니라 전황 정상**(짧은 익절). ma_break/disaster_stop은 노드 라이브러리 옵션으로 보존(전황 미배선, 20일선은 watchlist 퇴출에). capital −0.06% 복원. 🎯 **다음 = 진입(타점)/시황 병목**(청산은 책 충실로 고정). **아래 '추세화' 서사는 히스토리로만 읽을 것.**

[2026-06-05-jeonhwang-6layer-diagnosis](2026-06-05-jeonhwang-6layer-diagnosis.md)의 청산 병목 후속.

## 완료 — 청산 추세화 (ADR 0008 슬라이스 5, `9a3d744`)

고정 손절-3%/익절+5%(avg_hold 1.6일로 추세추종 무력화)를 **추세 지표 청산**으로 재설계:

- **`decide_exit` 확장** — 새 트리거 3종(옵셔널, 후방호환): `ma_break`(종가 < 20MA, 종가 체결)·`volatility_exit`(단/장 변동성 비율 ≥ N, 종가)·`disaster_stop`(−10%, 갭-체결). 고정 익절 제거. first-trigger: 갭재앙 → 장중재앙 → 변동성 → 20일선 → 시간.
- **`LiquidationSignalNode`** — 과거 OHLCV(`get_ohlcv(~25일)`)로 20MA·변동성 비율 계산(`scores._return_volatility` 재활용) → 확장 `decide_exit`에 넘김(노드=데이터준비 / 순수=판정, ADR 0005 경계).
- **임시값**(시드): 20MA 20 · 변동성 5/20 ≥ 2.0 · 재앙 −10% · 시간 60. `sizing-v1`·`6layer-v1` 둘 다 갱신.
- 703 통과·ruff clean. CONTEXT(추세 이탈 청산) + ADR 0008 슬라이스 5.

## 🎯 핵심 진단 (2024 Q1, capital_return)

| | 고정 청산 | 추세 청산 |
|---|---|---|
| ⑥ ON | −0.06% | **−5.74%** |
| ⑥ OFF | +1.86% | **−4.37%** |
| avg_hold | 1.6일 | **5.0일** |

- **청산 재설계는 의도대로 작동** — avg_hold 1.6→5.0일(추세 3배 보유), 청산 전부 `ma_break`.
- **하지만 2024 Q1엔 추세 청산이 더 손실** — 진입 종목이 추세 못 타고 20일선까지 −5%대 하락. 고정 손절(−3%)은 빨리 끊어 손실이 작았던 것.
- **추세추종의 본질**: 추세장 큰 수익 / 횡보장 whipsaw 손실. 2024 Q1이 횡보였다면 정상. **단일 분기로 청산 우열 판단 불가.**

## 다음 작업

1. **추세장 포함 장기/다분기 백테스트** — 2024 Q1 단일 분기로는 청산(고정 vs 추세) 우열을 못 가린다. 추세장(예 2023, 2024 하반기)을 포함해 재검증.
2. **진입/시황 병목** — ⑥은 두 청산 모두 ON<OFF, 그리고 추세 없는 종목 진입이 손실 키움. 타점(눌림목) 품질·시황 게이트 점검.

## 참조

- 메모리 `project_swing_trader_autotrade_pivot`(자동 로드).
- [ADR 0008](../adr/0008-rule-pipelines-and-watchlist-state.md) 슬라이스 5 · [ADR 0009](../adr/0009-llm-issue-node-cached-nondeterminism.md).
- 백테스트: `cd backend && .venv/Scripts/python.exe scripts/run_hypothesis_backtest.py --name claude/jeonhwang-6layer-v1 --start <date> --end <date>` (LLM 판단캐시·OHLCV 캐시 웜이라 재실행 빠름).
