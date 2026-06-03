# 핸드오프 — 전황 4역할 자동매매 (2026-06-03)

## 현재 상태

`watchlist-state-engine` **슬라이스 1·2·3 + 시황 게이트 완료** — 발굴/타점/퇴출/청산 **4역할 완전 노드화** + 시황(타점 게이트). 책 6층 중 종목선정·진입·퇴출·청산·시황 ✅, **섹터·비중 ⬜**. 백엔드 637 통과·ruff clean. 이번 세션 커밋 `d1b09e8` → `6f41e5b` (11개).

## 참조 (중복 금지 — 여기 보면 됨)

- **상태/방향**: 메모리 `project_swing_trader_autotrade_pivot` (SessionStart 자동 로드)
- **설계**: `docs/superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md` (6층 §3.1~3.7), [ADR 0008](../adr/0008-rule-pipelines-and-watchlist-state.md) (슬라이스 1·3 절)
- **이슈**: `.scratch/watchlist-state-engine/issues/01`(인프라)·`02`(타점/퇴출 조립)·`03`(청산)
- **시드/워크로드**: `backend/scripts/seed_claude_hypotheses.py` → `jeonhwang-watchlist-v1` (4역할 완전 배선)

## 다음 작업 (택1)

1. **비중** (책 5층, 큼) — 변동성 반비례 가중 Score 노드 + 계좌 10% 차단기(자본 의존→엔진). 설계 §3.5. 균등 대비 ON/OFF 비교 실험설계. 새 grill+tdd.
2. **섹터 ④⑤** (책 2층) — 업종 쏠림(상승률 순위) + 섹터 추세(업종지수 60/120). ⚠️ **업종코드 목록 KIS 확보 선행** (needs-info, `.mst` 파싱 or KIS MCP). 설계 §3.2.
3. **시황 통합 회귀 tracer** (작음) — 타점 watchlist 시황 차단→진입 0. `backend/tests/.../test_backtest.py` `_FakeDataSource`에 `get_index_ohlcv` 추가.

## 다음 세션 스킬

- **grill-with-docs**(설계 결정·ADR/CONTEXT 인라인) → **tdd**(red-green) → 정직검증. (이 프로젝트 정착 루프 — 메모리 `feedback_workflow_loop`)

## 라이브 검증 (사용자, 6층 완성 후)

`cd backend && .venv/Scripts/python.exe scripts/seed_claude_hypotheses.py` → 프론트 'Claude 캔버스' → `전황 watchlist 4역할 v1` 선택·실행. (KIS 환경 필요)
