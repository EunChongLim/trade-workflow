# 11 — 새로고침 후 엣지가 렌더되지 않음

Status: resolved

## 진단 결과 (2026-08-17)

**원인은 앱이 아니라 관측 환경이었다.** `preview_start`가 여는 Browser pane 탭은
`document.visibilityState === "hidden"`(비-compositing)이라 **rAF도
ResizeObserver 콜백도 영원히 실행되지 않는다.** React Flow는 노드 크기·핸들
좌표를 ResizeObserver로 DOM 실측해서 얻고(`updateNodeInternals`), 실측 전에는
`getEdgePosition()`이 `null`을 반환해 `EdgeWrapper`가 `null`을 렌더한다.
→ 노드는 보이는데 엣지만 0개.

계측 근거:
- store에 엣지는 **정상 2건**, `nodeLookup`의 `measured`는 전부 `{}`,
  `nodesInitialized: false`, RF error008 로그도 없음(= 핸들 매칭 이전 단계에서 탈락).
- 콘솔에서 `store.updateNodeInternals(...)`를 **동기로** 직접 호출하자
  즉시 `measured: {152,56}` + `handleBounds` 채워지고 엣지 path 2개가 그려짐.
- `document.hidden === true`, `requestAnimationFrame` 0회, ResizeObserver 콜백 0회 확인.
- 렌더되는 브라우저(gstack headless, `visibilityState: "visible"`)에서는
  **워크어라운드를 전부 제거한 뒤에도** 새로고침 후 엣지가 정상 렌더됨(19노드/19엣지).

부수 확인: 기존 `updateNodeInternals` 워크어라운드는 애초에 이 증상을 고칠 수
없었다 — `useUpdateNodeInternals`는 내부적으로 `requestAnimationFrame`으로
지연 실행되는데, 문제 환경에서는 rAF 자체가 안 돈다.

**교훈: 캔버스 라이브 검증은 compositing 되는 브라우저에서 할 것**
(Browser pane이 표시되지 않은 상태의 스크린샷/DOM 카운트는 신뢰할 수 없다).

## 조치

`edges: []` 시드 + `setTimeout(0)` 복원 + `updateNodeInternals` 우회를 **전부 제거**했다
(전제 "RF가 콜드 마운트 시 초기 엣지를 버린다"는 12.10.2에서 사실이 아님).
드래프트는 이제 노드·엣지를 같은 읽기에서 한 번에 시드한다 → 첫 페인트부터 선이 있다.
회귀 테스트: `frontend/src/App.draft-restore.test.tsx`.

---

원본 이슈 본문:

Status(원본): ready-for-agent
크기: S~M · 라운드 3 · 선행: 없음 · **이슈 02 검증 중 발견된 기존 결함(회귀 아님)**

## 문제

엣지가 있는 draft 캔버스를 새로고침하면 **노드는 뜨는데 연결선이 하나도 그려지지 않는다.**
저장한 파이프라인이 끊어져 보인다.

- App state와 localStorage에는 **엣지가 그대로 남아 있다** — 데이터 유실이 아니라 렌더 문제다.
  React Flow가 엣지를 받고도 그리지 않는다.
- `App.tsx:154-160`이 `nodes`는 draft로 시드하면서 `edges`는 의도적으로 `[]`로 시드하고,
  `App.tsx:317-322`의 `setTimeout(0)`이 나중에 엣지를 복원한다. 이건
  `PipelineCanvas`의 `updateNodeInternals` 워크어라운드와 짝을 이루는 구조인데,
  **현재 `@xyflow/react` 버전에서 더는 듣지 않는 것으로 보인다.**
- **회귀가 아님이 확인됨**: `App.tsx`·`PipelineCanvas.tsx`를 `616b2e6`(브랜치 이전 master)로
  임시 교체해도 동일하게 엣지 0개.

## 할 일

1. **먼저 재현하고 원인을 특정하라.** 추측으로 고치지 말 것.
   - dev 서버를 띄우고(`pnpm dev` 또는 `preview_start`), 엣지가 있는 캔버스를
     localStorage draft에 심은 뒤 새로고침해 재현.
   - React Flow가 엣지를 받았는지(props), 받고도 안 그리는지(핸들 미등록 등),
     아니면 애초에 못 받는지를 **구분해서** 확인하라.
   - 유력 가설: 커스텀 노드(`CanvasNode`)의 `Handle`이 등록되기 전에 엣지가 들어와
     source/target handle을 찾지 못하고 버려진다. `updateNodeInternals` 호출 시점이
     핵심일 가능성이 높다.
2. **워크어라운드를 걷어내고 제대로 고치는 쪽을 우선하라.**
   `edges: []` 시드 + `setTimeout(0)` 복원 + `updateNodeInternals` 조합은 그 자체가
   증상 대응이다. 근본 원인이 잡히면 이 우회를 제거할 수 있는지 검토하라.
   제거가 위험하면 유지하되 **왜 필요한지를 주석으로 남겨라**(현재는 이유가 없다).
3. **회귀 테스트**를 남겨라. React Flow 내부 렌더에 의존하는 부분은 단위 테스트가 어려우므로,
   최소한 "엣지가 있는 draft를 로드하면 `PipelineCanvas`에 전달되는 `edges` prop이
   비어 있지 않다"를 컴포넌트 테스트로 고정하라. 가능하면 렌더된 엣지 path 존재까지.
4. **라이브 검증 필수.** 실제 브라우저에서 새로고침 후 연결선이 보이는지 눈으로 확인하고
   그 결과를 보고하라. 테스트만 그린인 것으로는 완료가 아니다.

## 제약

- **백엔드 수정 금지.**
- **신규 npm 의존성 금지.** `@xyflow/react` 버전 업그레이드도 하지 말 것
  (다른 회귀를 부를 수 있고, 이 라운드에서 검증할 수 없다).
  버전 업이 유일한 해법이라고 판단되면 **고치지 말고 그 근거를 보고**하라.
- **다른 에이전트 점유 파일**: `BacktestMetricsView.tsx`, `backtest-metrics.ts`,
  `sim_adapter.py`, `nodes/library/trade.py`, 그리고 모든 `*.module.css`
  (라운드 3의 디자인 토큰 작업이 곧 전 CSS를 훑는다 — CSS는 최소한만 건드릴 것).
- 워크트리 생성·`git stash` 금지 (앞서 `node_modules` junction이 깨진 사고가 있었다).

## 완료 기준

새로고침 후 엣지가 보인다. 게이트 그린. 라이브 검증 결과가 보고에 있다.
</content>
