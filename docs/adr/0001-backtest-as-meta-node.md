# 백테스트를 파이프라인 내 메타 노드로 통합

백테스트는 별도 기능/화면이 아니라 파이프라인 그래프 내의 **메타 노드**로 구현한다. 일반 노드(DataFrame in → DataFrame out)와 달리 자신의 입력 파이프라인 정의를 참조하여 **시점 파라미터(Reference Time)를 바꿔가며 반복 실행하는 "시점 재실행기"** 로 동작한다.

이렇게 결정한 이유는:

1. 도구의 핵심 원칙인 **"모든 것을 노드로"** 와 일관됨 (별도 기능으로 분리하면 노드 시스템 밖에 또 다른 추상화가 생김)
2. 한 파이프라인에 여러 Backtest 노드를 다른 파라미터로 동시 연결 가능 (단기 보유 vs 장기 보유 비교, 손절선 비교 등을 한 화면에서)
3. Backtest 노드의 결과 DataFrame을 다시 다른 노드(Output 시각화/Export 등)로 연결하여 메타 분석 가능
4. Live 모드(현재 시점 1회 실행)는 Backtest 모드(과거 N개 시점 실행)의 특수 케이스로 자연스럽게 통일됨

거부한 대안: 백테스트를 별도 기능 화면("백테스트 실행" 버튼)으로 두는 방식. 단순하지만 "모든 것을 노드로" 일관성을 해치고, 위의 (2), (3) 표현력을 잃는다.

함의: 일반 노드와 메타 노드는 동작 모델이 다르므로 노드 실행 엔진 구현 시 두 종류를 구분해야 한다. 또한 메타 노드는 실행이 무거우므로 노드 결과 미리보기에서 예외 처리(명시적 "실행" 버튼 + 결과 캐시)가 필요하다.

## 추가 — 2026-05-17: 메타-전용 상류 노드의 top-level 실행 skip

**상태**: 본 ADR 본문(백테스트=메타 노드, Live=Backtest 특수케이스, 다중 백테스트, 메타 결과 재연결)은 그대로 유효. 그 위에 **실행 효율 + 관측 계약** 결정을 추가한다. (이슈: `.scratch/backtest-redundant-upstream/issues/01-skip-meta-only-upstream-toplevel-run.md`.)

**근거 — 코드로 검증된 중복**: 메타 노드는 `_extract_sub_spec`+`SubPipelineRunner.run_at`로 자기 조상 체인을 시점마다 *재실행*하며 부모 파이프라인의 `results[]`를 **읽지 않는다**. 그런데 top-level 위상 실행은 메타 노드의 조상도 일반 노드로 1회 실행(Live=오늘)해 `results[]`에 넣는다. 그 조상이 **메타 노드에만** 기여하면(비-메타 종착점으로 가는 meta-free 경로 없음) 그 1회 실행 결과는 어디서도 안 읽혀 **순수 낭비** — 전체시장+per-ticker면 비싼 콜드 풀스캔 낭비(ADR 0004 한계 #2/#3와 비용면 중첩).

**새 결정**:

1. **Prune 판정 (메타 = cut)**: 비-메타 종착점에서 비-메타 엣지만 역방향으로 타 **LIVE 집합**을 구한다 — 메타 노드에서 멈춘다(메타는 재실행하므로 부모로 liveness 전파 안 함). LIVE가 아니고 메타 후손이 있는 노드는 **top-level 실행 skip**. 메타 노드 자신·비-메타 종착점은 항상 실행. 판정은 특정 노드(backtest)가 아니라 `MetaNode` 일반(현재 backtest만 상속).
2. **메커니즘**: `_validate`에서 skip-set 사전계산, run 루프에서 그 노드의 `_execute_node`만 건너뜀. `_topological_levels`/`_topological_sort`/`terminal_node_ids`/협력적 취소·progress 단일채널/threadpool **무변경**(skip 노드는 메타에 연결돼 종착 아님; `_extract_sub_spec`는 `spec` 사용이라 무관). 순수 성능 + 관측 변경, 시뮬레이션 결과 불변.
3. **관측 계약 변경 (수용)**: meta-전용 상류 노드는 `PipelineResult.node_results`에서 **빠진다**. FE 노드 미리보기는 그 노드에 대해 "백테스트 전용 입력 — 백테스트 실행으로 확인" 안내(빈 상태). 본 ADR 함의의 "메타 노드 = 미리보기 예외(명시 실행+캐시)"를 **메타-전용 상류로 확장**한 것 — 폐기될 무거운 연산을 미리보기 채우려 수행하지 않는다(명시 실행+캐시 철학 일관). 기존 테스트·소비자 의존 없음(검증: 통합 테스트는 메타 출력만 단언).

**불변(코드로 확인, 재질문 불필요)**: ① look-ahead 무해 — 폐기될 오늘-패스 제거라 오히려 안전. ② 다중 백테스트/sub-runner 독립 — `_extract_sub_spec`는 `spec`(nodes/edges) 기반, 부모 `results[]` 무관이라 skip이 sub-run 정확성에 영향 없음. ③ 분기(`필터→{백테스트, Display}`)는 Display가 LIVE라 필터·그 상류가 LIVE로 유지돼 안 깨짐.

**거부한 대안**: ① 메타 직속 부모만 skip — 2홉 위 전체시장 등 이행적 상류를 못 잡아 낭비 잔존. ② `_extract_sub_spec` 조상 무조건 skip — 분기 토폴로지에서 Display 입력이 사라져 결과 오염(부정확). ③ topo/level 구성 전 노드셋 축소 — terminal/level 의미론 회귀 위험(skip-set 런루프 방식이 blast radius 최소). ④ 온디맨드 미리보기 — 별도 실행 경로·복잡도, 현 단계 과설계. ⑤ ADR 미작성 — node_results 계약 변경이 "연결됐는데 결과 없음, 왜?"라 맥락 유실(본 절로 명시).

### 진행 표시 귀결 (2026-05-17 추가 보강)

skip 결정의 UX 귀결 — 이슈 `.scratch/execution-progress-ux/`. skip 도입 후 `runProgress`(노드-카운트 done/total)가 `skipped`를 집계 안 해 "0/6 노드 완료"에서 멈추는 회귀가 드러났다. 단순히 skipped를 done에 합산하는 대안은 **기각**: 사용자 결정 — *"메타 노드가 있는 워크플로우에서는 노드 진행상황 자체가 무의미하다. 메타 노드의 진행 = 전체 진행"*. 메타 워크플로는 상류 대부분이 skip되고 실제 작업은 메타가 시점(일자)을 순회하는 것이라, 노드-카운트는 잘못된 프레이밍이다.

**결정**:

1. **전체(overall) 진행의 정의는 워크플로 유형에 따라 다르다**: 메타 노드 포함 시 overall = **메타 노드의 일자 진행**(`BacktestNode.run_meta`의 `for d in business_days` 인덱스, label=현재 일자). 메타 없으면 기존 노드-카운트(메타 없으면 skip도 없어 회귀 무관). → "0/6 멈춤"은 메타 워크플로가 노드-카운트를 *안 쓰는 것*으로 해소(skipped를 done에 욱여넣지 않음).
2. **진행 이벤트 계약**: 백테스트 day 루프가 기존 단일 채널 `report_progress`로 발행(메타 노드 sink 귀속 → 기존 `node_progress`, 신규 이벤트 없음 — sub-run per-ticker는 `progress_callback=None`이라 이미 무음, 충돌 없음). `node_progress`에 optional `unit` 추가(기본 "종목", 백테스트 "일") — FE가 단위를 정확히 렌더.
3. **표시 위치**: overall 요약은 화면 **상단 헤더**(메타면 일자 진행, 아니면 노드-카운트)에 상시. 노드별/일자 상세는 **결과 영역**. 기존 단일 슬롯 상호배타(node_progress가 전체 바 대체)를 폐기 — 둘은 다른 위치.
4. **기록 범위**: 진행 이벤트 계약·표시 위치는 ADR-급 아님(되돌리기 어렵지 않은 진행 UX) — 코드+주석. 본 절은 skip 결정과 직결된 "노드-카운트 무의미" 의미론만 명시(맥락 유실 방지).

## 추가 — 2026-05-18: 청산 갭-체결 현실화 (이상화 임계가 → 갭 관통 시 시가)

**상태**: 본 ADR 본문(백테스트=메타) + 모듈 docstring의 청산 first-trigger 모델은 유효. 그 위에 **청산 체결가** 의미론을 보정. 이슈: `.scratch/backtest-gap-fill/issues/01-exit-fills-at-threshold-ignoring-gaps.md`.

**근거**: `_check_exit`가 `low<=stop_price`/`high>=take_price`면 **정확히 임계가**에 체결 → 갭다운으로 손절선을 관통한 바도 손실을 −stop_loss_pct에 **바닥 고정**. 사용자 백테스트 84거래의 `return_pct`가 정확히 두 값(`+0.1474`/`−0.1021`)뿐 — 손실 왼쪽 꼬리(대형 손실) 제거로 성과 체계적 과대(한국 소형·동전주 갭/하한가 빈번). look-ahead는 아님(발굴 ≤ t, t+1 시가 진입, 청산 d>entry_date) — 단독 원인은 체결 이상화.

**결정 — 갭 방향이 선착을 결정하는 청산 체결 트리** (`_check_exit`):

1. `open ≤ stop_price` → 갭다운 관통 → **stop 체결 = `open`**
2. `elif open ≥ take_price` → 갭업 관통 → **take 체결 = `open`** (이 경우만 기존 stop-우선을 뒤집음 — 장 시작에 익절 체결, 그 바 장중 stop 무의미)
3. `elif low ≤ stop_price` → 장중 stop 터치 → 체결 `stop_price` (같은 바 `high≥take` 동시면 보수적으로 stop-우선 유지)
4. `elif high ≥ take_price` → 장중 take 터치 → 체결 `take_price`
5. `else` → hold_days/continue (불변)

갭 체결가도 기존 `_net_return`/`_finalize_trade`에 그대로 흘린다(별도 경로 신설 금지). look-ahead 무해: 청산일 `d`(>entry_date)의 *시가*는 `d` 처리 시점에 알려진 값.

**범위**: 슬리피지(bps)·거래정지→데이터끊김 종목 손실 인식(상폐)은 본 결정 밖 — 독립 메커니즘이라 별도 후속 이슈.

**거부한 대안**: ① 항상 stop-우선 유지 + 선택된 측만 `open` 보정 — 갭업 후 장중 폭락 바를 손절로 오기록(부정확, Q1에서 기각). ② 임계가 유지(현행) — 사용자 실증된 체계적 과대, CONTEXT.md "Look-ahead/백테스트 정확도" 원칙과 배치. ③ 풀-틱 시뮬레이션 — 일봉 OHLCV 범위·복잡도 과대, 현 데이터 모델 밖. ④ ADR 미작성 — 전 백테스트 수치를 바꾸는 핵심 의미론이라 "왜 갭은 open?" 맥락 유실.
