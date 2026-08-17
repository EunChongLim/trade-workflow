# 02 — 캔버스 편집 UX 묶음

Status: ready-for-agent
크기: L · 라운드 1 · 선행: 없음 · **백엔드 변경 0건**

노드 43종(filter만 20종)을 다루는 편집 도구인데 검색·undo·복제·미니맵이 전부 없다.
편집 도구의 최소 기대치를 채운다.

## A. `liquidation` 카테고리 복구 — **결함 수정, 최우선**

백엔드에 등록·동작하는 `liquidation_signal` 노드가 **UI 팔레트에 아예 렌더되지 않는다**.
`frontend/src/LibraryPanel.tsx:19`의 `CATEGORY_ORDER`와 `frontend/src/types.ts:3-9`의
`NodeCategory`에 `liquidation`이 빠져 있기 때문.

- `types.ts`의 `NodeCategory`에 `liquidation` 추가
- `LibraryPanel`의 `CATEGORY_ORDER`/`CATEGORY_LABEL`에 추가(라벨: "청산")
- `CanvasNode.tsx`의 카테고리 색상 케이스 추가
- **회귀 테스트**: 백엔드 `registry`가 노출하는 카테고리 집합이 프론트 `NodeCategory`에
  전부 포함되는지 검사하는 테스트를 추가하라(다음에 카테고리가 늘어도 같은 사고가 안 나게).
  프론트에 카테고리 상수 배열을 단일 출처로 두고 vitest로 고정하는 방식이면 충분하다.

## B. 노드 팔레트 검색 + 캔버스 더블클릭 추가

- `LibraryPanel` 최상단 sticky 검색 입력(placeholder `노드 검색 — 이름·타입·설명`).
  `display_name`/`type`/`description` 부분일치(대소문자 무시). `Esc`로 비우기.
- 검색어가 있으면 카테고리 헤더에 `Filter (3/20)` 형식으로 필터 후/전 개수 표기.
  매칭 0건 섹션은 접는다.
- 캔버스 빈 곳 **더블클릭** → 마우스 위치에 검색 팝오버(같은 필터 함수 재사용).
  항목 클릭 시 그 좌표에 노드 생성. `Esc`로 닫기.
- 필터 로직은 `frontend/src/node-search.ts`로 **순수 함수 분리**하고 vitest로 고정.

## C. Undo / Redo

현재 히스토리 스택이 전무한데 `PipelineCanvas.tsx:218`에서 `deleteKeyCode`에 `Backspace`가
활성이라 **포커스가 빠진 상태의 Backspace 한 번이 노드를 영구 삭제**한다. 되돌릴 수단이 없다.

- 신규 `frontend/src/canvas-history.ts` — 노드/엣지 스냅샷 스택, 상한 50, **순수 로직 + vitest**.
- 드래그 이동처럼 연속 변경은 400ms 디바운스로 1건 병합.
- `Ctrl/Cmd+Z` undo, `Ctrl/Cmd+Shift+Z` 및 `Ctrl+Y` redo.
- 헤더 정렬(`⇥`) 버튼 옆에 `↶ ↷` 버튼. 스택 비면 disabled + tooltip "되돌릴 편집 없음".
- **실행 중(`running`)과 read-only 캔버스에서는 비활성.**
  - **정정(라운드 1 리뷰)**: undo만 끄면 안 된다. `PipelineCanvas`의 `deleteKeyCode`가
    `readOnly`만 보고 있어, 실행 중에는 **되돌릴 수단 없이 Backspace 삭제가 그대로 가능**했다
    (C항이 막으려던 바로 그 사고). `deleteKeyCode={canEdit ? [...] : null}`로 삭제도 함께 잠근다.
- 대상은 노드/엣지 **구조 변경**(추가·삭제·이동·연결). 파라미터 값 편집 단위 undo는 범위 밖.

## D. 복제 / 복사·붙여넣기

- `Ctrl/Cmd+D` — 선택 노드 즉시 복제(+40px 오프셋, 파라미터 값 승계, ID는 기존 채번 로직으로 재발급).
- `Ctrl/Cmd+C` / `Ctrl/Cmd+V` — 앱 내 메모리 클립보드. 선택 노드 + **선택 노드 사이의 엣지**만 복제.
- 시스템 클립보드 연동은 범위 밖.
- **정정(라운드 1 리뷰)**: 아래 "실행 중 신규 조작 비활성"은 **복사(`Ctrl+C`)에는 적용하지 않는다.**
  복사는 캔버스를 바꾸지 않는 읽기 조작이고, read-only인 `claude/*` 참조 캔버스에서 조각을
  복사해 내 캔버스에 붙이는 워크플로가 자연스럽다. 차단 대상은 붙여넣기·복제뿐.
  클립보드는 캔버스를 전환해도 유지된다(교차 캔버스 재사용이 의도된 동작 — `ShortcutsModal`에 고지).

## E. 단축키 도움말

- `?` 키(입력 포커스가 아닐 때) → 단축키 목록 모달(`ShortcutsModal.tsx`).
  기존 `Esc`/`Delete`/`Enter`까지 전부 한 화면에.
- 빈 캔버스 안내 문구에 "단축키는 `?`" 한 줄 추가.
- 모달은 기존 모달들의 `Esc` 닫기 패턴을 따르고 **포커스 트랩**을 넣어라(다른 모달의 참고 구현이 됨).

## F. 미니맵 + 패널 접기 / 리사이즈

- `PipelineCanvas`에 `<MiniMap pannable zoomable />` 추가. `nodeColor`는 카테고리 색 재사용.
  (`@xyflow/react`에 이미 포함 — 신규 의존성 0)
- `App.module.css`의 고정 4열 그리드(`240px / 1fr / 360px / 320px`)를 CSS 변수
  (`--w-library`, `--w-sidebar`, `--w-chat`)로 전환.
  → 채팅 패널을 열면 크롬이 920px을 먹어 1366px 화면에서 캔버스가 ~446px밖에 안 남는 문제 해소.
- 좌측 라이브러리·우측 사이드바 헤더에 접기 버튼(`«` / `»`). 접히면 12px 스트립만 남긴다.
- 패널 경계 드래그 리사이즈(min 200 / max 560). 접힘 상태·폭은 localStorage 영속
  (신규 `frontend/src/panel-layout.ts` + vitest).

## 제약

- **백엔드 파일을 건드리지 말 것.**
- 아래 파일은 라운드 1의 다른 작업이 점유 중이므로 **손대지 말 것**:
  `frontend/src/BacktestMetricsView.tsx`, `frontend/src/backtest-metrics.ts`,
  `frontend/src/RunHistoryModal.tsx`, `frontend/src/ResultPanel.tsx`
- 색은 기존 하드코딩 스타일을 따라도 된다(라운드 3에서 토큰으로 일괄 치환됨).
  단 **새로 만드는 CSS는 값을 파일 상단에 모아두어** 치환이 쉽게 하라.
- 실행 중에는 캔버스 편집 관련 신규 조작(undo/redo/복제/붙여넣기/더블클릭 추가)을 전부 비활성.

## 테스트

`node-search.ts`, `canvas-history.ts`, `panel-layout.ts` 전부 순수 함수로 분리해 vitest로 고정.
카테고리 정합 회귀 테스트(A) 필수.
</content>
