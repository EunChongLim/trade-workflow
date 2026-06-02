> *grill-with-docs 2026-06-02. 권위 출처 = 설계문서 §2.3·§5 + [ADR 0008](../../../docs/adr/0008-rule-pipelines-and-watchlist-state.md) "구현 결정 — 슬라이스 1".*

# [Feature] 메타노드 4역할 인프라 + watchlist 상태 이월 (슬라이스 1: 인프라 전용)

Status: ready-for-agent
Category: feature

Parent: [전황 마스터 설계문서](../../../docs/superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md) §5 로드맵 1 · [ADR 0008](../../../docs/adr/0008-rule-pipelines-and-watchlist-state.md)

## 목표

메타노드를 발굴 1개 sub-pipeline → **4역할(발굴/퇴출/타점/청산)** 을 받도록 확장하고, watchlist·positions의 **시점 간 상태 이월을 엔진**에 추가한다. 역할 파이프라인은 이번 슬라이스에선 빈 통과(퇴출 없음·타점 즉시통과·청산 기존 스칼라) — 04가 −15%로 터진 근본 원인인 **watchlist 영속 상태의 토대**만 박는다.

## 확정 결정 (grill-with-docs, ADR 0008 슬라이스 1 절)

1. **4역할 구분** = `EdgeSpec.target_port` optional(`발굴`/`퇴출`/`타점`/`청산`, None=발굴). `_extract_sub_spec`을 포트별 4 sub_spec 분리. 기존 spec/프론트는 target_port 미전송 → 전부 발굴(후방호환).
2. **주입** = `ExecutionContext.watchlist`/`positions`(immutable) + `WatchlistSourceNode`/`PositionsSourceNode`. 노드 stateless 유지, 엔진이 역할 sub-pipeline 실행 직전 주입.
3. **watchlist 스키마** = `ticker`+`name`+`register_date`(최초 유지)+발굴 `score_*` 보존.
4. **잔류 정책** = 단일 경로. 타점 통과+슬롯 확보만 pending+제거, 슬롯부족·타점미통과는 잔류. 발굴만 spec은 04와 **의미 동등**(비트 동일 아님).
5. **청산** = 범위 밖. 청산 포트는 비워두고 기존 `decide_exit` 스칼라 유지.
6. **범위** = 백엔드 + `claude/*` JSON 시드. 프론트 4핸들 UI는 후속.

## 작업 분해 (tracer-bullet, TDD red→green 순)

1. `EdgeSpec.target_port` 필드(optional Literal) + Pipeline 검증. 기존 spec 파싱 회귀(미전송 = 발굴).
2. `Pipeline._extract_sub_spec` → 포트별 4 sub_spec 분리(`_extract_role_sub_specs`). 발굴만이면 기존과 동등.
3. `ExecutionContext.watchlist`/`positions` 필드 + `WatchlistSourceNode`/`PositionsSourceNode`(빈 상태 = 빈 DataFrame).
4. `MetaNode.run_meta` 인터페이스 — 4역할 sub_runner 전달(역할별 `run_at` 또는 runner dict). 발굴만이면 기존 시그니처 동등.
5. 엔진(`_BacktestEngine`) watchlist 이월 — positions·pending에 watchlist 추가. 하루 1스텝 순서 **청산→퇴출→발굴→타점**. 역할 빈 통과 + 잔류 정책.
6. 후방호환 회귀 — 발굴만 spec = 기존 04와 interval=1 의미 동등(기존 백테스트 테스트 green 유지).
7. `[DEBUG-BT]` print 정리(`sim_adapter.py` `backtest-trade-modal-empty/01` 임시 진단 제거).
8. `claude/*` 4역할 표현 JSON 시드 1개 — 인프라 동작 라이브 검증(빈 통과 = 발굴 즉시진입).

## 회귀 기준

- 발굴만 갖춘 기존 워크스페이스(가설 1~8b)가 의미 동등하게 동작(슬롯 부족분 잔류로 인한 미세 변동은 ADR 0008 슬라이스 1 §4대로 수용).
- 백엔드 기존 테스트 green 유지(target_port 미전송 경로 불변).

## 범위 밖 (후속 슬라이스)

- 퇴출/타점/청산 규칙 파이프라인 실제 조립(변동성비율·20일선·기울기 노드 활용).
- Trade 노드 stop/take 파라미터 → 청산 노드 이전(ADR 0008 함의 3).
- 프론트 4핸들 연결 UI.
- watchlist 실거래 진실원본 비대칭 자가치유(ADR 0008 §함의, 실테스트 단계).

## 진행 (2026-06-02)

슬라이스 1 인프라 토대 완료 (커밋 `d1b09e8` + `fb37b2e`, 백엔드 628 통과·ruff clean):

- [x] 1 `EdgeSpec.target_port` + 검증 (None=발굴 후방호환)
- [x] 2 `Pipeline._extract_role_sub_specs` 역할별 분리
- [x] 3 `ExecutionContext.watchlist/positions` + `Watchlist/PositionsSourceNode`
- [x] 4 `SubPipelineRunner.run_role_at` + `has_role` (run_at=발굴 별칭)
- [x] 5 `_BacktestEngine` watchlist 이월 + 하루 1스텝(진입→청산→발굴→타점) + 잔류 정책
- [x] 6 후방호환 — 기존 백테스트 기대값(assert) 불변, fake sub-runner만 `run_role_at` 마이그레이션 (ADR §4 "의미 동등" 실증)
- [x] 7 `[DEBUG-BT]`/`[DEBUG-LOAD-CHECK]` 임시 진단 제거

**슬라이스 2 (다음)**: `run_role_at`에 watchlist/positions 주입 + `Watchlist/PositionsSourceNode` registry 등록 + 전황 타점(눌림)/퇴출(20일선·변동성) 노드 4역할 조립 + 4역할 JSON 시드. 타점/퇴출 정량규칙(임시값)은 설계문서 §3.4·§3.6 — grill 동반.
