# Handoff — MVP 2 작업 단위 3b 진입

**작성일**: 2026-05-16
**다음 세션 작업**: MVP 2 작업 단위 3b — Backtest 시뮬레이션 엔진

## 다음 세션 첫 행동

이 문서를 읽고 곧바로 [아래 "시작 전 사용자 확인이 필요한 디자인 결정"](#시작-전-사용자-확인이-필요한-디자인-결정) 7항목을 사용자에게 묶음 질문(`AskUserQuestion`)으로 확인. 답이 모두 모인 뒤 `/tdd`로 시뮬레이션 엔진 구현 시작.

## 어디까지 됐나
- 마지막 커밋: `b6ee609 feat(nodes): add MetaNode interface and minimal BacktestNode (work unit 3a)`
- master 브랜치, 작업 트리 clean
- 백엔드 228 테스트 통과, 프론트엔드 tsc OK
- 전체 진행 표: [docs/implementation-plan.md](../implementation-plan.md) "현재 진행 상태" 섹션 — MVP 1 완료 + MVP 2 작업 단위 1·2·3a 완료, 3b·4·5·6 남음

## 3b가 무엇인지 (출처 문서)
- [docs/implementation-plan.md](../implementation-plan.md) MVP 2 / 작업 단위 3b 항목
- [docs/adr/0001-backtest-as-meta-node.md](../adr/0001-backtest-as-meta-node.md) — 메타 노드 본질
- [docs/adr/0003-entry-exit-rules-in-execution-node.md](../adr/0003-entry-exit-rules-in-execution-node.md) — 매매 규칙은 Backtest 파라미터로 통합 (별도 노드 X)
- [CONTEXT.md](../../CONTEXT.md) "백테스트 도메인" 섹션 — "발굴 종목 < max면 발굴된 만큼만 매수" 결정 확정

## 3a까지 만들어진 인프라
- `ExecutionContext.reference_time` + `now()` — 시점 파라미터
- `MetaNode.run_meta(sub_runner, context)` 추상 인터페이스
- `SubPipelineRunner.run_at(reference_time)` — sub-pipeline을 임의 시점으로 재실행
- `Pipeline` 엔진: 메타 노드 만나면 ancestor 그래프를 sub_spec으로 묶어 runner 전달
- `BacktestNode` (최소): 단일 시점에서 sub-pipeline 1회 실행 후 terminal 결과 반환
- `CachedDataSource`: 영업일 OHLCV/investor Parquet 디스크 캐시 — 백테스트의 반복 호출에 캐시 hit

## 시작 전 사용자 확인이 필요한 디자인 결정

이전 세션에서 사용자는 "다양한 규칙 지원"을 선택했지만 **구체 스키마는 미합의**. 첫 코드 작성 전 묶음 질문으로 확인.

1. **진입 규칙 표현**
   - 단일 enum: `entry_rule: Literal["next_day_open", "next_day_close", "limit_price"]` + 보조 `entry_limit_pct: float | None`
   - vs dict 형태 `{"type": "...", ...}` — 유연하지만 frontend select 입력 어려움
   - **추천**: 단일 enum + 보조 파라미터 (frontend 호환)

2. **청산 규칙 — 다중 조건 조합**
   - 후보: `hold_days`, `stop_loss_pct`, `take_profit_pct` 모두 optional
   - 의미: 어느 하나라도 trigger되면 청산 (OR + first-trigger 우선)
   - 모두 None이면? 영원히 보유 vs 에러 vs 강제 hold_days 기본값
   - **추천**: 모두 optional이되 최소 하나 필수 (`model_validator`)

3. **max_positions 풀 상태에서 신규 발굴**
   - CONTEXT에 "발굴 종목 < max면 발굴된 만큼만"만 명시. 만 찼을 때는 미결
   - 옵션: (a) skip — 자리 빌 때까지 대기, (b) 점수 낮은 기존 종목 청산 후 교체
   - **추천**: (a) skip이 단순. 교체는 후속

4. **거래내역 DataFrame 컬럼**
   - 후보: `ticker, name, entry_date, entry_price, exit_date, exit_price, hold_days, return_pct, exit_reason`
   - `exit_reason: Literal["time", "stop_loss", "take_profit"]`
   - sub-pipeline에 `score_*` 컬럼이 있었다면 entry 시점의 그 값도 함께 기록?

5. **초기 자본 / 포지션 사이징**
   - (a) 상대값 1.0, max_positions로 균등 분할 — 메트릭이 비율 위주
   - (b) 절대 금액 (default 1000만원) — 수수료/슬리피지 후속 도입 시 자연스러움
   - **추천**: (a) 상대값. 시연/검증에 충분

6. **시점 순회 간격**
   - `interval` 파라미터: 영업일 N일마다 sub-pipeline 재실행 (default 1)
   - 영업일 캘린더 → pandas `bdate_range` (간단) vs KRX 영업일 (정확)
   - **추천**: pandas `bdate_range`로 시작. KRX 휴장일 정확도는 후속

7. **sub-pipeline 출력 활용**
   - terminal 노드 출력 = 시점 t의 발굴 종목 DataFrame
   - `score_*` 컬럼 있으면 매수 우선순위(상위 max_positions) vs 행 순서 그대로
   - **추천**: `sort_by_column: str | None` 파라미터. None이면 행 순서

## 진행 권장 순서
1. 위 7개 결정사항 묶음 질문으로 사용자 확인
2. `BacktestParams` 확장 — `model_validator`로 청산 규칙 invariant
3. 시뮬레이션 엔진 — TDD: 각 청산 규칙 시나리오별 RED → GREEN
4. 거래내역 결과 DataFrame 빌더
5. Pipeline 통합 시나리오 — `Source → Filter → Score → Backtest` 한 그래프로 동작 검증
6. CachedDataSource 효과 확인 — 시점 N회 호출 vs base 호출 카운트

## 환경 메모 (중요)
- **시스템 시계가 미래**(이번 세션 기준 2026-05-16). KRX investor 데이터는 가용 범위 밖이라 빈 응답 → `DataSourceError`
- Backtest는 명시적 `reference_time`을 sub-runner에 전달하므로 영향 적음 — 다만 **sub-pipeline에 외국인/기관/수급 노드가 있고 reference_time이 KRX 가용 범위 밖이면 실패**
- 테스트는 fake DataSource로 격리. 실제 시연 시 `reference_time`을 2024년 등 KRX 응답 영업일로 설정

## 다음 세션 추천 스킬
- `/tdd` — 시뮬레이션 시나리오별 RED → GREEN이 명확
- `AskUserQuestion` — 위 7개 디자인 결정 묶음 (1~2회로 마무리 가능)
- 단위별 작업 마무리 시 일반 git 커밋 (별도 `/commit` 스킬 호출 불필요)

## 이번 세션 커밋 흐름 (역순 참고)
```
b6ee609 feat(nodes): add MetaNode interface and minimal BacktestNode (work unit 3a)
eeb8cb9 feat(data-sources): add CachedDataSource decorator with Parquet timeseries cache
3e72cd1 feat(nodes): introduce reference_time on ExecutionContext
08a4602 chore: ignore xlsx/csv pipeline outputs
f2a569e feat(frontend): preview node DataFrame on canvas selection           ← MVP 1 완료
efce81d feat(frontend): support enum, array, nullable parameter types
7b5d2fb feat(nodes): add ExcelDownloadOutputNode
59340a1 feat(nodes): add CustomTickers and AllMarket source nodes
37be7b2 feat(nodes): add ScoreThresholdFilterNode
10b51c0 feat(nodes): add SetCombineNode for set-operation joining
244748f feat(nodes): add 3 MVP 1 score nodes
4c2abc0 feat(nodes): add 6 MVP 1 filter nodes
```
