> *grill-with-docs 2026-06-03. watchlist-state-engine 슬라이스 4(비중).*

# [Feature] 비중 (sizing) — 변동성 반비례 배율 + 계좌 10% 차단기 (슬라이스 4)

Status: ready-for-agent
Category: feature

Parent: [ADR 0008](../../../docs/adr/0008-rule-pipelines-and-watchlist-state.md) "슬라이스 4" + 설계문서 §3.5·§4 ADR감4 · 이슈 [01](01-meta-node-four-roles-infra.md)·[02](02-jeonhwang-role-pipelines.md)·[03](03-liquidation-node.md)

## 목표

균등 매수(`decide_qty` = `equity/max_positions`)에 **변동성 반비례 비중 배율** + **계좌 보존 차단기**. 책 6층 중 5층(비중). 균등 대비 ON/OFF 비교로 sizing 기여도 분리(설계문서 §3.5 실험설계).

## 확정 결정 (grill-with-docs, ADR 0008 슬라이스 4 절)

1. **고정 배율** — 균등몫 × 종목독립 배율. 진입이 시점에 1건씩이라 정규화 집합(Σweight=1)을 회피. cash 제약이 합 초과 흡수. 미배선=1.0 균등 환원.
2. **배율=노드 / 곱=엔진** — `SizeWeightScoreNode`(Score, `weight_size = clamp(목표vol÷종목vol, [floor,cap])`) / `decide_qty(size_multiplier)`. ADR 0008 경계 일관.
3. **발굴 시점 배치** — 실테스트(`run_at`=발굴 별칭)도 커버. `score_*`→`weight_*` 운반 일반화로 발굴→watchlist→pending→진입 운반.
4. **계좌 차단기 = 엔진 종가 MTM** — `(진입가−종가)×주수 ≥ account_stop_pct × 당일 종가 equity` → 종가 청산 `account_block`. 자본 레이어 전용. "최우선"=종가 단계 내 우선(장중 stop 통과분 최후체크).
5. **스코프** — 백테스트+실테스트(`decide_qty` 공유). 실테스트 4역할化는 후속.
6. **후방호환** — 미배선 multiplier=1.0, `account_stop_pct` None=차단기 off. 기존 회귀 0.

## 조립 (시드 2벌)

```
균등판: jeonhwang-watchlist-v1 (그대로 유지)
비중판: jeonhwang-watchlist-sizing-v1
  발굴: … → rs_cut → size_weight(배율 노드) → trade(발굴 포트)
  trade params: + account_stop_pct=0.10 + initial_capital(자본 레이어 활성)
```

## 작업 분해 (TDD)

1. **`SizeWeightScoreNode`** (Score) — params `target_volatility`/`floor`/`cap`/`period`, `weight_size = clamp(target÷stdev, [floor,cap])`, stdev `_return_volatility` 재사용, 데이터부족/vol≤0 → NaN. (test_scores)
2. **`decide_qty` 확장** — `size_multiplier: float = 1.0` 인자, `base_alloc = equity/max_positions × multiplier`. 후방호환(기본 1.0 = 기존 비트동일). (test_rule_engine)
3. **weight 운반 일반화** — `score_`|`weight_` 둘 다 watchlist·pending 운반(`_discover_to_watchlist`·`_extract_score_cols`). (test_backtest)
4. **백테스트 진입 multiplier** — `_open_position`/`_CapitalBook.size_and_buy`가 pending `weight_size`(NaN→1.0)를 `decide_qty`에 전달. (test_backtest)
5. **계좌 차단기 백테스트** — `account_stop_pct` param(Trade·BacktestParams), book 종가 MTM 단계: 청산(노드/스칼라) 후 살아남은 positions 평가손실≥pct×equity → 종가 청산 `account_block`. (test_backtest)
6. **실테스트 multiplier + 차단기** — `_enter_top1` cand `weight_size`→`decide_qty`, `_exit_held` 후 `inquire_cash_balance` equity로 종가 차단기. (test_trade)
7. **시드 `jeonhwang-watchlist-sizing-v1`** — 발굴에 배율 노드 + `account_stop_pct` + `initial_capital`.

## 범위 밖 (후속)

- 실테스트 4역할化(타점·watchlist·시황 게이트 — 현재 발굴→즉시진입)
- ② 시황 구간별 총노출(볼륨 배율) — 2차(시황 ON/OFF 검증 후)
- 퍼센트 모델 비중(자본 레이어 전용 — initial_capital 없으면 균등)

## 진행 (2026-06-03)

- [x] 1 `SizeWeightScoreNode`(Score) + clamp + NaN — test_scores 10건
- [x] 2 `decide_qty` size_multiplier=1.0 (후방호환 비트-동일) — test_rule_engine 3건
- [x] 3 weight 운반 일반화(`score_`|`weight_`) — test_backtest
- [x] 4 백테스트 진입 multiplier(`_open_position`·`size_and_buy`·`_weight_multiplier`) — test_backtest
- [x] 5 계좌 차단기 백테스트(`_apply_account_breaker`, 종가 MTM, `account_block`) — test_backtest 2건
- [x] 6 실테스트 multiplier + 차단기(`_enter_top1`·`_apply_account_breaker_paper`) — test_trade 2건
- [x] 7 시드 `jeonhwang-watchlist-sizing-v1`(발굴 배율 노드 + 자본 레이어 + 차단기) — 5 specs valid

**🎉 슬라이스 4 완성 — 비중(변동성 반비례 배율 + 계좌 10% 차단기).** 백엔드 656 통과·ruff clean.

**남은 것**: 라이브 검증(`seed_claude_hypotheses.py` → 프론트 '전황 watchlist 4역할 + 비중 v1') · 실테스트 4역할化 · ② 시황 구간별 총노출(2차).
