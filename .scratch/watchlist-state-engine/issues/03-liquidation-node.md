> *grill-with-docs 2026-06-03. watchlist-state-engine 슬라이스 3.*

# [Feature] 청산 노드화 — 통합 청산 노드 (슬라이스 3, 4역할 완성)

Status: ready-for-agent
Category: feature

Parent: [ADR 0008](../../../docs/adr/0008-rule-pipelines-and-watchlist-state.md) "슬라이스 3" + 함의 3 · 설계문서 §3.6 · [이슈 01](01-meta-node-four-roles-infra.md)·[02](02-jeonhwang-role-pipelines.md)

## 목표

Trade 노드의 stop/take 스칼라 청산 → **통합 청산 노드**(positions 주입). 4역할(발굴/타점/퇴출/**청산**) 완전 노드화 완성.

## 확정 결정 (grill-with-docs, ADR 0008 슬라이스 3 절)

1. **통합 청산 노드** = `decide_exit` 로직(손절/익절/시간 first-trigger + 갭-체결 ADR 0001)을 한 노드에. 분리 기각(우선순위·체결가 충돌). 노드=청산대상+`exit_reason`+`price_policy`, 엔진=`_resolve_sim_exit_price` 체결.
2. **주입 스키마** = `PositionsSource`가 `avg_price` + `days_held`(엔진 영업일 계산) 방출. 실거래 days_held 부재 → time skip.
3. **후방호환** = 청산 포트 미배선 시 스칼라 `decide_exit` 폴백. Trade stop/take 보존. 기존 백테스트 회귀 0.
4. **스코프** = 백테스트만. 실테스트 청산 노드화 후속.
5. **카테고리** = 행 줄임 + reason 컬럼이라 Filter/Score 계약 부적합 → tdd 인터페이스 설계(전용 베이스 or 완화).

## 조립

```
청산: PositionsSource → 통합 청산 노드(stop/take/hold) → 청산 포트
```

(변동성이탈/20일선 청산은 후속 — 퇴출 노드 재사용 + 체결=종가.)

## 작업 분해 (TDD)

1. 통합 청산 노드 — params `stop_loss_pct`/`take_profit_pct`/`hold_days`, positions 주입(`avg_price`/`days_held`) + 당일 OHLCV(data_source), 출력 청산대상+`exit_reason`+`price_policy`(decide_exit 래핑). 카테고리/베이스 인터페이스 설계.
2. `PositionsSourceNode` days_held — 엔진이 positions 주입 시 `days_held`(현재 영업일 − 진입 영업일) 계산해 넣음.
3. 엔진 (B)청산: `has_role("청산")` ? 청산 sub-pipeline(positions 주입) → 청산 대상 → `_resolve_sim_exit_price` 체결 : 기존 스칼라.
4. 통합 tracer — 청산 노드 배선 시 손절/익절 트리거 + 갭-체결 보존, 미배선 시 스칼라 회귀 0.

## 범위 밖 (후속)

- 변동성 이탈/20일선 청산 노드(가격 기반, 퇴출 노드 재사용, 체결=종가)
- 실테스트 청산 노드화 (`_run_paper._exit_held`)
- 계좌 10% 차단기(자본 의존 → 엔진, 노드 불가 — 설계문서 §3.6)

## 진행 (2026-06-03)

- [x] 1 통합 청산 노드(`LiquidationSignalNode`) + `NodeCategory.LIQUIDATION` — `693001a`
- [x] 2 positions 주입 `days_held`(엔진 영업일 계산) — `2e9f1b6`
- [x] 3 청산 노드 `exit_price` + 엔진 `(B)청산` 분기 + `_apply_liquidation_role` — `2e9f1b6`
- [x] 4 통합 tracer(손절 트리거 + 갭-체결 `exit_price`, 미배선 회귀) — `2e9f1b6`

**🎉 슬라이스 3 완성 — 4역할(발굴/타점/퇴출/청산) 완전 노드화.** 백엔드 637 통과·ruff clean.

**남은 것**: `jeonhwang-watchlist-v1` 시드에 청산 노드 배선(책 워크로드 완성) · 시황/섹터/비중 슬라이스 · 변동성/20일선 청산 노드 · 실테스트 청산 노드화.
