# 02 — 캔버스 즉시 피드백 묶음 + ID 충돌 수리

Status: ready-for-agent

2·3·4·5번 중재 영역에서 중복 지시된 프론트 항목 통합 + 검증 단계가 승격시킨 실결함 1건.

## 작업 항목

- [ ] **`_nodeIdCounter` ID 충돌 수리 (실결함)**: `PipelineCanvas.tsx` 모듈 전역 카운터가 페이지 로드마다 0에서
      시작 — draft/워크스페이스 복원 후 같은 타입 드래그 시 기존 노드와 ID 충돌. 수정: 현재 그래프의
      기존 ID 최대치로 시드하거나 미사용 번호 탐색. 재현 테스트 포함
- [ ] `isValidConnection`: target 카테고리가 filter/score/output(max_inputs=1)인데 이미 입력 엣지가 있으면
      연결 드래그 거부. combine/meta는 통과. **판정 로직은 `validate.ts`의 카테고리 invariant 상수를 단일
      소스로 공유** (이중 정의 금지). 엣지 재연결 시 자기 자신을 세는 오탐 테스트. min 미달은 차단 안 함
- [ ] `ParameterPanel.tsx`: `params_schema.required` 필드 라벨에 필수 표식(*) + 값 비어 있으면 필드 경고
      스타일. **범위(min/max) 검증은 미러하지 않음** (백엔드 pydantic 권위 유지)
- [ ] `validate.ts`: 사이클 검출 추가(백엔드 `_topological_sort` 미러) — 참여 노드들을 issue로 반환
- [ ] 수동 '정렬' 버튼: `pipeline-spec.ts` `computePositions` export → 현재 nodes/edges 재적용 + fitView.
      readOnly(claude/*) 비활성. **정렬 전 배치 스냅샷 1회(되돌리기 토스트) 없이는 배포 금지** (undo 부재 보완)
- [ ] 캔버스 노드 배지에 통과 행 수: `App.tsx` finished 핸들러에서 `rows.length`만 상태 저장(rows 참조 금지),
      `CanvasNode.tsx` ✓ 옆 'N건' 렌더, 0건 강조색

## 제약 (중재 판정)

- 정렬은 자동이 아닌 버튼 (computePositions는 엣지 교차 최소화 없는 단순 grid — 손배치보다 못할 수 있음)
- 클릭 추가·도움 바·미니맵은 이 이슈 스코프 밖 (클릭 추가는 비도입, 미니맵은 갭 분석 11번 — 정렬 버튼과 같이
  넣어도 좋으나 S 유지 시에만)
- NumberInput/DictEditor remount 회귀 핀(vitest) 유지

## Decision log

(루프가 채운다)

## Comments
