# 07 — 노드 bypass 토글: 지우지 않고 층 빼기

Status: ready-for-agent
크기: M · 라운드 4 · 선행: 없음 (독립)

## 배경 — 이건 UX 편의가 아니라 통제 변인 관리다

이 저장소의 검증 이력이 **전부 "이 층을 빼면 어떻게 되나"** 였다:
A35 on/off, 시황게이트 on/off, ⑥LLM 이슈층 on/off, 섹터층 ④⑤ on/off.

그런데 지금 그걸 하려면 **노드를 지웠다 다시 만들거나 워크스페이스를 통째 복제**해야 한다.
둘 다 A/B 두 런 사이에 **의도하지 않은 차이를 끼워 넣을 경로**다
(재생성 시 파라미터 오타, 복제 시 다른 필드가 함께 바뀜).

bypass 토글은 **"정확히 한 비트만 다른 두 스펙"을 기계가 보장**한다.

## 할 일

### A. 스펙 모델

- `PipelineSpec`의 노드에 `disabled: bool = False` 필드 추가.
  기본값이 `False`이므로 **기존 저장된 워크스페이스·런 스냅샷과 완전 하위호환**이어야 한다.
- 런 스냅샷에 그대로 기록되어 이슈 08의 스펙 diff가
  「④섹터 쏠림 필터: 활성 → 우회」로 읽을 수 있어야 한다.

### B. 실행기 pass-through

`backend/src/swing_trader/nodes/pipeline.py`:

- `disabled` 노드는 **상류 DataFrame을 그대로 하류로 통과**시킨다.
- 카테고리별 규칙:
  - `source` — bypass **금지**. 입력이 없어 통과 의미가 정의되지 않음 → 422 검증 에러.
  - `combine` — bypass **금지**. 여러 입력 중 무엇을 통과시킬지가 임의적 → 422.
  - `meta`(백테스트) — bypass **금지**. 하위 파이프라인 전체의 의미가 무너짐 → 422.
  - `filter` / `score` / `output` / `liquidation` — 허용. 단일 입력을 그대로 통과.
- 노드 상태는 기존 `skipped` 이벤트를 재사용해 보고한다
  (메타-전용 상류 skip과 구분되도록 사유 필드를 실어라 — `reason: "bypassed"`).
- **`disabled` 노드는 데이터 소스를 호출하지 않아야 한다** (KIS 호출 절감이 부수 효과가 아니라 계약).

### C. 자동매매 가드

- **`disabled` 노드가 포함된 스펙은 활성 스펙으로 배포할 수 없다.**
  `PUT /autotrade/active-spec`에서 422로 거부하고, 어느 노드가 우회 상태인지 메시지에 명시.
  (모의 하드가드 ADR 0006 정신 — 실험용 스펙이 무인 데몬에 실리는 사고 차단)

### D. 프론트

- 노드 선택 후 `ParameterPanel` 상단에 **[우회] 토글**.
  bypass 불가 카테고리는 토글을 disabled + tooltip으로 이유 표시.
- 바이패스된 노드 카드(`CanvasNode.tsx`): opacity 0.4 + 점선 테두리 + 우상단 `⤳` 배지.
  연결된 엣지도 점선으로.
- `ParameterPanel`에 "이 노드는 우회 상태입니다 — 실행 시 입력을 그대로 통과시킵니다" 배너 + [해제].
- 실행 전 검증(`frontend/src/validate.ts`)에 bypass 규칙 반영 —
  금지 카테고리를 우회로 표시한 스펙은 실행 버튼 단계에서 막고 이유를 보여줄 것.
- `pipeline-spec.ts`의 직렬화/역직렬화에 `disabled` 왕복 보존 + vitest.

## 범위 밖

- mute와 bypass의 구분 (bypass 하나면 충분)
- 그룹 단위 토글 (그룹 개념 자체가 없음)
- bypass 조합의 A/B 결과 자동 대조 (이슈 08)
- 단축키 바인딩

## 건드릴 파일

`backend/src/swing_trader/nodes/pipeline.py`, `nodes/base.py`,
`backend/src/swing_trader/api/pipeline.py`, `backend/src/swing_trader/api/autotrade.py`,
`frontend/src/types.ts`, `CanvasNode.tsx`, `CanvasNode.module.css`, `ParameterPanel.tsx`,
`pipeline-spec.ts`, `validate.ts`

**손대지 말 것**: `sim_adapter.py`, `run_history.py`, `BacktestMetricsView.tsx`,
`RunHistoryModal.tsx`, `backtest-metrics.ts` (라운드 4의 다른 작업이 점유)

**색은 반드시 이슈 05의 디자인 토큰(`var(--…)`)을 쓸 것.**
</content>
