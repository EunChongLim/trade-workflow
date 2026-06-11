# 핸드오프 — AI 패널 슬라이스 1 완성·master 머지 (2026-06-11)

> 선행: [2026-06-10 게이트 OFF 검증](2026-06-10-gate-off-verified.md)(직전 백테스트 검증 단계의 끝).
> 이 세션에서 **사용 모델 전환**("주인공이 바뀌어 있었다" — 사용자 주도 앱 + 앱 내 AI 조수)이
> 브레인스토밍 → 설계 → 플랜 → 구현 → 라이브 검증 → 머지까지 완주됨.

## 현재 상태 (한 줄)

**앱 내 AI 패널(슬라이스 1)이 master에 머지 완료** — 게이트 전부 그린(pytest 784 ·
vitest 61 · tsc · ruff · lint), 라이브 수용 시나리오 6/6 완주. 사용자 UI 스모크 진행 중
첫 발견("연결 끊김" 고착)은 자동 backoff 재연결로 픽스됨(`f26b336`·`94a21fb`).
**origin push는 미실행**(로컬 master가 origin보다 ~40커밋 앞 — 사용자 결정 대기).

## 이번 세션 한 일 (산출물은 참조로 — 중복 기술 안 함)

1. **방향 전환 브레인스토밍**: 핵심 정정 = 검증 루프 자체는 가치 있었으나 도구가 "Claude의
   실험실"이 됨 → 사용자=주인공 / 앱 내 AI 패널=조수 / Claude 개발 세션=정비공.
   → 스펙 [2026-06-10-ai-panel-pivot-design.md](../superpowers/specs/2026-06-10-ai-panel-pivot-design.md)
   (로드맵 4슬라이스 포함) → 플랜 [2026-06-10-ai-panel-slice1.md](../superpowers/plans/2026-06-10-ai-panel-slice1.md).
2. **선행 정리**: A35 근거 '수익→계좌 보존' 정정([ADR 0008](../adr/0008-rule-pipelines-and-watchlist-state.md)
   개정 섹션 + 시드 sizing-v1 description).
3. **subagent-driven 구현 16태스크** (태스크별 구현→스펙 리뷰→품질 리뷰→픽스 루프).
   결과 구조는 [ADR 0010](../adr/0010-in-app-ai-panel.md)이 권위. 리뷰 루프가 머지 전에 잡은 것:
   스냅샷 파일명 Windows 틱 충돌(백업 소실), **SDK `options.env`=병합이라 키 제거 무효**(OAuth
   강제는 `os.environ.pop`), **`allowed_tools`≠차단**(내장 Bash가 열려 있었음 → `tools=[]`+
   `strict_mcp_config=True`가 실체, 라이브 Bash 거절 검증), 결과 페이로드 폭탄(curve 컬럼 strip),
   배지 stale closure(기능 사망급) 등.
4. **라이브 수용 시나리오 6/6**: 생성→실행(**self-heal**: AI가 백테스트 에러 받고 스스로 spec
   수정)→수치 해석→수정/되돌리기→백로그 기안→재시작 후 **resume** 맥락 유지.
   기록 [.scratch/ai-panel/smoke-scenario-result.md](../../.scratch/ai-panel/smoke-scenario-result.md).
5. **master 머지** (feat/entry-quality-patch → feat/ai-panel 순차 ff, 머지 후 게이트 재확인,
   두 브랜치 삭제).
6. **UI 스모크 첫 버그 픽스**: 페이지를 백엔드보다 먼저 열면 "연결 끊김" 배너 영구 고착 —
   `connectChat`만 기존 관용구(subscribeWorkspaces의 backoff 자동 재연결)를 빠뜨린 것.
   동형 정렬 + onStatus(onopen 기준) + reconnectNow + fake WS 테스트 6개.

## 다음 작업 (우선순위)

1. **사용자 UI 스모크 계속** (브라우저 체험): `cd backend && uv run uvicorn swing_trader.main:app
   --port 8000` + `cd frontend && npm run dev` → 🤖 버튼. `user/smoke-gc` 워크스페이스와 대화
   기록이 남아 있어 이어서 대화 가능. 발견되는 UX 거칢은 단건 픽스.
2. **슬라이스 2 진입**: 자동매매 4역할 완성 + 텔레그램 알림 — 요건은
   [2026-06-09-paper-trading-4roles.md](2026-06-09-paper-trading-4roles.md)(기존 설계 대기분,
   스펙 로드맵 ②로 흡수됨). brainstorming부터.
3. **백로그 triage**: [ai-panel-backlog/01](../../.scratch/ai-panel-backlog/issues/01-feat-rsi-다이버전스-진입-노드.md)(RSI
   노드) · [02](../../.scratch/ai-panel-backlog/issues/02-uncached-backtest-timeout.md)(미캐시
   백테스트 600초+ — **triage 보강됨**: 영향 경로 2곳·재현 실측·진행률 후보).
4. **origin push** 여부 — 사용자 결정.

## 확정 (흔들지 말 것)

- **ADR 0010의 가드 3종은 끄지 말 것**: `tools=[]` + `strict_mcp_config=True`(내장 도구·외부
  MCP 차단) / `os.environ.pop("ANTHROPIC_API_KEY")`(OAuth 강제 — env 옵션 방식은 병합이라 무효)
  / 도구 표면 6개 고정(`test_tool_surface_is_exactly_six`).
- 사용 모델 경계: 패널은 코드 생성 불가(백로그 기안만), 백테스트 실행은 사용자 몫(run_backtest
  도구 1차 제외), **전황 파라미터 튜닝을 개발 세션이 주도하지 않는다**.
- 직전 단계 확정 유지: A35 단독·시황 게이트 끄지 말 것([선행 핸드오프](2026-06-10-gate-off-verified.md) §확정).

## 미해결 / 열린 질문

- 이슈 02(미캐시 타임아웃): 후보 방향 4개 기안됨 — 방향 미확정.
- 알려진 1차 한계(ADR 0010 Consequences): 동시 1대화, 턴 600초 타임아웃(hang 시 reset이 턴
  종료까지 대기), 미저장 캔버스와 AI 쓰기 충돌은 토스트 알림으로만, `chat_model` 변경은 백엔드
  재시작부터 반영.
- 스펙 §4.6 Out(2차+): AI의 백테스트 직접 실행(승인 버튼식), 워크플로우 diff 시각화.

## 미커밋 파일 (전부 이 작업 무관 — 세션 전부터 존재)

- `.scratch/result-download/analysis/analyze_h3.py` (M) · `-w` (?? — 쓰레기 추정, 삭제 후보) ·
  `.scratch/kis-ohlcv-fetch/_probe_cache/` (??)

## 참조

- 권위 문서: [ADR 0010](../adr/0010-in-app-ai-panel.md) · [스펙](../superpowers/specs/2026-06-10-ai-panel-pivot-design.md) · [플랜](../superpowers/plans/2026-06-10-ai-panel-slice1.md) · CONTEXT.md(용어: AI 패널·행동 카드·워크스페이스 스냅샷)
- 코드: `backend/src/swing_trader/chat/`(tools·snapshots·session·agent·system_prompt·events) ·
  `backend/src/swing_trader/run_history.py` · `backend/src/swing_trader/api/chat.py` ·
  `frontend/src/{chat.ts, ChatPanel.tsx}` · App.tsx 통합부
- Agent SDK 확정 표면: [.scratch/ai-panel/spike-result.md](../../.scratch/ai-panel/spike-result.md)
  (+ ADR 0010의 env 병합·allowed_tools 함정)
- 스모크 스크립트(재실행 가능): `.scratch/ai-panel/{smoke_ws,smoke_scenario}.py`

## 다음 세션 추천 스킬

- **UI 스모크 피드백 수정** = 단건 Edit(스킬 불요), 동작 버그면 **superpowers:systematic-debugging**
  (이번 연결끊김 픽스가 선례 — 증거 수집 먼저).
- **슬라이스 2(자동매매 4역할+텔레그램) 진입** → **superpowers:brainstorming**(4역할 요건 문서
  입력) → writing-plans → subagent-driven-development (이번 루프가 잘 작동했음 — 태스크별
  2단계 리뷰가 Critical 3건을 머지 전에 잡음).
- **이슈 02 처리** → superpowers:triage 또는 단건 구현.
