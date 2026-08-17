# 10 — AI 대화 ID 충돌 (타임스탬프 기반 식별자)

Status: ready-for-agent
크기: S · 라운드 2 · 선행: 없음 · **이슈 02 작업 중 발견된 실제 제품 버그**

## 문제

`backend/src/swing_trader/chat/session.py`의 `_new_conversation_id()`가
`datetime.now().strftime("%Y%m%dT%H%M%S%f")` 형식이다.

Windows의 시계 해상도(~1ms)에서는 연속 생성 시 마이크로초 자리까지 동일해져
**같은 밀리초에 만든 두 대화가 같은 ID를 갖는다.** 결과적으로 대화 히스토리가 섞일 수 있다.

증상: `backend/tests/chat/test_conversations.py`가 실행마다 3~4건씩 실패한다
(`assert 'c20260817T123533058739' != 'c20260817T123533058739'`).
**머지베이스 `616b2e6`에서도 동일하게 재현** — 이번 작업으로 생긴 회귀가 아니라 기존 결함이다.

같은 타임스탬프 패턴이 아래에도 있다. 각각이 실제로 고유성을 요구하는지 확인하고,
요구한다면 함께 고쳐라. 요구하지 않으면(예: 정렬용 표시 시각) 건드리지 말고 보고에만 적어라.

- `chat/session.py:68`, `:182`, `:315`
- `chat/snapshots.py:39`

## 할 일

1. **먼저 실패를 재현**하라 (`cd backend; uv run pytest -q tests/chat/test_conversations.py`).
   재현되지 않으면 반복 실행하라. 재현 로그를 보고에 남길 것.
2. ID 생성을 충돌 불가능하게 바꾼다. 제약:
   - **시간순 정렬 가능성을 유지할 것** — 기존 ID가 사전식 정렬 = 시간순이라는 성질에
     의존하는 코드가 있는지 먼저 `grep`으로 확인하고, 있으면 그 성질을 보존하라.
   - **기존 저장된 대화 파일과 하위호환**이어야 한다. 옛 형식 ID를 읽지 못하게 되면 안 된다.
   - 권장 방향: 타임스탬프 접두 + 짧은 랜덤 접미(예: `c{ts}-{6자리 랜덤}`).
     단, 실제 코드를 보고 파일명 규칙·검증 정규식·프론트 파싱이 있는지 확인한 뒤 결정하라.
3. **테스트로 고정**: 루프에서 대량(예: 1000개) 생성해 전부 고유한지 검사.
   시간을 고정(freeze)해도 충돌하지 않는지 검사.
4. 프론트가 대화 ID 형식을 파싱·검증하는 곳이 있으면 함께 확인
   (`frontend/src/chat.ts`, `ChatPanel.tsx`).

## 완료 기준

`cd backend; uv run pytest -q` 를 **연속 3회** 실행해 전부 그린.
(현재 baseline은 `tests/chat/test_conversations.py` 제외 시 그린)

## 제약

- 실거래·자동매매 코드경로 무관. 건드리지 말 것.
- **아래 파일은 동시 작업 중이니 열지 말 것**: `nodes/sim_adapter.py`, `nodes/library/trade.py`,
  `frontend/src/ResultPanel.tsx`, `DiagnosticsView.tsx`, `RunHistoryModal.tsx`,
  `TradeMonitorModal.tsx`, `BacktestMetricsView.tsx`, `backtest-metrics.ts`
</content>
