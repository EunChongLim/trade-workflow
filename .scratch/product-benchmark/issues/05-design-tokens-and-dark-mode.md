# 05 — 디자인 토큰 + 다크 모드 + 전역 에러 바운더리 + 앱 메타

Status: ready-for-agent
크기: M · 라운드 3 · 선행: 01·02·03·04 (앞 라운드 산출물까지 한 번에 흡수)

## 문제

- `frontend/src/*.module.css` **17개 전부 CSS 변수 사용 0건.** 색이 하드코딩 hex로 흩어져 있다
  (`#0a84ff`, `#f5f5f7`, `#1a1a1a`, `#e5e5e7` …). → 앞으로의 모든 UI 작업이 색을 복붙하며 부채를 곱한다.
- `prefers-color-scheme` 0건. 장 마감 후 저녁에 쓰는 도구인데 흰 화면 고정이고,
  `lightweight-charts` 배경까지 `#ffffff` 하드코딩(`BacktestMetricsView.tsx:201,260`).
- 에러 바운더리가 **결과 패널 한정**(`ResultErrorBoundary`). 캔버스나 헤더가 죽으면 흰 화면이고
  사용자가 할 수 있는 게 없다.
- `frontend/index.html`이 `<title>frontend</title>`, `lang="en"`.

## 할 일

### A. 디자인 토큰

- 신규 `frontend/src/tokens.css`를 `main.tsx`에서 import.
- `:root`에 색 토큰: `--bg-app`, `--bg-surface`, `--bg-raised`, `--border`, `--border-strong`,
  `--text`, `--text-muted`, `--text-faint`, `--accent`, `--accent-fg`, `--positive`, `--negative`,
  `--warning`, 노드 카테고리 색 7종(`--cat-source` … `--cat-liquidation`, `--cat-meta`).
- 17개 `*.module.css` + 라운드 1·2에서 새로 생긴 CSS의 하드코딩 색을 **기계적으로 `var(--…)` 치환**.
  기존 색과 시각적으로 동일한 라이트 팔레트를 먼저 만든 뒤 치환할 것 — **라이트 모드 외관은 변하면 안 된다.**
- 남은 하드코딩 색이 없는지 확인하는 스크립트/테스트를 하나 넣어라
  (예: `*.module.css`에서 `#[0-9a-f]{3,6}` 매치가 tokens.css 외에는 0건).

### B. 다크 모드

- `@media (prefers-color-scheme: dark)`에서 **토큰만 재정의**.
- `SettingsModal`에 **라이트 / 다크 / 시스템** 3택 셀렉트. localStorage 영속.
  `<html data-theme="light|dark">` 스탬프, `:root[data-theme="dark"]`가 미디어쿼리를 이기도록 CSS 순서 구성.
  (`data-theme` 미설정 = 시스템)
- 차트 테마: `BacktestMetricsView`·`CandleChartView`의 `lightweight-charts` 초기화 옵션을
  토큰에서 읽은 값으로 구성하고, 테마 변경 시 `applyOptions`로 갱신. 흰 배경 하드코딩 제거.
- 테마 해석 로직(`system` → 실제 테마, localStorage 읽기/쓰기)은
  `frontend/src/theme.ts` 순수 함수로 분리 + vitest.
- 다크 팔레트는 **눈으로 맞추는 선까지**. WCAG 수치 감사는 범위 밖. 단 본문 텍스트 대비는 명백히 읽히게.

### C. 전역 에러 바운더리

- 신규 `frontend/src/AppErrorBoundary.tsx`가 `App`을 감싼다.
- 크래시 시: "앱에 문제가 생겼습니다 / **캔버스는 로컬에 저장돼 있습니다**" +
  [새로고침] + [에러 상세 복사] 버튼 + 접힌 `<details>` 안에 스택.
- 기존 `ResultErrorBoundary`는 그대로 둔다(중첩 허용 — 결과 패널만 죽으면 앱 전체를 내리지 않는 게 낫다).

### D. 앱 메타

- `frontend/index.html`: `<title>swing-trader</title>`, `lang="ko"`.
- favicon 지정. `frontend/public/`에 이미 있는 자산을 먼저 확인하고, 없으면 간단한 SVG 하나 추가.
- 참조 0건인 죽은 파일 `frontend/public/canvas-presets/swing-momentum-babacktest.json`
  (정확한 파일명은 실제로 확인할 것 — `canvas-presets/` 아래 참조 0건 파일)을 삭제.
  **삭제 전 `grep`으로 참조가 정말 0건인지 확인하고, 결과를 보고에 남길 것.**

## 범위 밖

- 타이포그래피/간격 스케일 토큰화 (색만)
- 컴포넌트 라이브러리 도입·전면 리디자인
- 이모지 아이콘 → SVG 교체
- 모바일/태블릿 반응형

## 제약

- **라이트 모드의 기존 외관이 바뀌면 안 된다.** 토큰화는 리팩터링이지 리디자인이 아니다.
- 백엔드 변경 0건.
- 앞 라운드에서 생긴 신규 컴포넌트의 CSS도 빠짐없이 토큰화할 것 (라운드 1·2 산출물을 먼저 `git log`로 확인).
</content>
