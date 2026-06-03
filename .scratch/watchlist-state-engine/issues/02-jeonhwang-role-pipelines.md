> *grill-with-docs 2026-06-02. 슬라이스 1([01](01-meta-node-four-roles-infra.md)) 후속.*

# [Feature] 전황 타점/퇴출 규칙 노드 4역할 조립 (슬라이스 2)

Status: ready-for-agent
Category: feature

Parent: [전황 마스터 설계문서](../../../docs/superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md) §3.4·§3.6 · [ADR 0008](../../../docs/adr/0008-rule-pipelines-and-watchlist-state.md) · [이슈 01](01-meta-node-four-roles-infra.md)

## 목표

슬라이스 1 인프라(4역할 포트 · 주입 채널 · watchlist 이월) 위에 전황 **타점·퇴출 규칙을 기존 빌딩블록 노드 조합**으로 조립한다. `run_role_at` watchlist/positions 주입을 완성하고, 4역할 워크스페이스를 JSON 시드해 인프라가 실제 규칙으로 동작함을 검증한다.

## 확정 결정 (grill-with-docs)

1. **변동성 수축 표현** = `ScoreThresholdFilterNode`에 `comparison`(gte/lte) 파라미터 추가 (기본 gte → 기존 전부 후방호환). `VolatilityRatioScore`의 양방향 의도(수축<임계 / 이탈>N)를 완성 — 신규 단일목적 노드(ADR 0003 경계) 회피.

## 조립 (빌딩블록 재사용)

```
타점: WatchlistSource → PriceVsMA(단기선, below) → VolatilityRatioScore → ScoreThreshold(lte, 수축) → 타점포트
퇴출: WatchlistSource → [PriceVsMA(20, below)] ∪ [VolatilityRatioScore → ScoreThreshold(gte, 이탈)] → Combine(OR) → 퇴출포트
```

기존 노드: `PriceVsMovingAverageFilterNode`(ma_period/direction), `VolatilityRatioScoreNode`(short/long), `ScoreThresholdFilterNode`(+comparison), `SetCombineNode`(OR), 신규 `WatchlistSourceNode`(슬라이스 1).

## 작업 분해 (TDD)

1. `ScoreThresholdFilterNode`에 `comparison`(gte/lte) — 기본 gte 후방호환.
2. `SubPipelineRunner.run_role_at`에 watchlist/positions 주입 (ExecutionContext) — 타점/퇴출 sub-pipeline의 WatchlistSource가 주입분 방출. 엔진 `_apply_timing`/`_apply_exit_role`이 현재 상태 전달.
3. `WatchlistSourceNode`/`PositionsSourceNode` registry 등록 (`register_all_nodes`).
4. 엔진 `_apply_exit_role`(퇴출 역할 배선 시 watchlist 제거) 구현 — 슬라이스 1은 has_role False no-op이었음.
5. 4역할 JSON 시드 (`claude/jeonhwang-watchlist-v1`) + 라이브 검증(사용자).

## 임시값 (1차 — 2차 백테스트 최적화 대기, 설계문서 §4)

단기선 10일 · 수축 임계 0.8 · 이탈 비율(N) 2.0 · 20일선 퇴출 · slope 기존값.

## 범위 밖 (후속)

- 청산 stop/take 파라미터 → 청산 노드 이전 (ADR 0008 함의 3)
- 시황 3구간 게이트 · 섹터 노드군 · ⑥ LLM 이슈 노드
- 프론트 4핸들 연결 UI

## 진행 (2026-06-02)

- [x] 1 ScoreThreshold comparison(gte/lte) — `2f1e8c6`
- [x] 2 `run_role_at` watchlist/positions 주입 (ExecutionContext) — `62bc8ed`
- [x] 3 Watchlist/PositionsSourceNode registry 등록 — `62bc8ed`
- [x] 4 엔진 `_apply_exit_role`(퇴출) + 하루 1스텝 진입→청산→퇴출→발굴→타점 — `62bc8ed`
- [x] 5 4역할 JSON 시드(`claude/jeonhwang-watchlist-v1`) — seed 스크립트 항목 + spec 정합 검증(roles=발굴/타점/퇴출). 라이브 백테스트 실행은 사용자 KIS.

통합 tracer 2건(타점 주입 시 눌림만 진입 / 퇴출 시 잔류 이탈 종목 제거) GREEN.
백엔드 633 통과·ruff clean.

**🎉 슬라이스 2 완료** — 전황 타점/퇴출 규칙 4역할 조립 + watchlist 주입 + 시드.
라이브 검증(사용자): `cd backend && .venv/Scripts/python.exe scripts/seed_claude_hypotheses.py`로
시드 후 backend+frontend 띄워 헤더 'Claude 캔버스' → `전황 watchlist 4역할 v1` 선택·실행.

## 범위 밖 → 다음 슬라이스

청산 stop/take→노드 이전(ADR감 3) · 시황 게이트 · 섹터(④⑤) · ⑥ LLM 이슈 · 프론트 4핸들 UI ·
임시값 2차 백테스트 최적화(단기선/수축/이탈 임계).
