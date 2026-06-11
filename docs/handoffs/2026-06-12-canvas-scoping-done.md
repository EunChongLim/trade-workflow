# 핸드오프 — 캔버스 스코프화 완성·master 머지 (2026-06-12)

> 선행: [2026-06-11 AI 패널 슬라이스 1](2026-06-11-ai-panel-slice1-done.md).
> 사용자 UI 스모크 피드백("0건 오답·캔버스별 AI탭·컨텍스트 불투명·캔버스별 trade monitor·
> product-ready 다듬기")이 brainstorming → 설계 → 플랜 → subagent-driven 구현(16태스크)
> → 라이브 수용 → 머지까지 완주됨.

## 현재 상태 (한 줄)

**캔버스 스코프화가 master에 머지 완료**(22커밋 ff, 브랜치 삭제) — 게이트 전부 그린
(pytest 834 · vitest 69 · tsc · ruff · lint), **라이브 수용 5/5**. 백엔드가 새 코드로
:8000에 가동 중(프론트 :5173도 가동) — **사용자 UI 스모크 즉시 재개 가능**.
origin push는 미실행(로컬 master가 origin보다 ~101커밋 앞).

## 핵심 변화 — 단일 원칙

**작업 데이터는 전부 캔버스 키(`user/<name>`·`claude/<name>`·`draft`)에 바인딩** (스펙
[2026-06-12-canvas-scoping-design.md](../superpowers/specs/2026-06-12-canvas-scoping-design.md),
[ADR 0010 개정](../adr/0010-in-app-ai-panel.md)):

1. **런 기록**: workspace·run_id 바인딩 + `.cache/run_history.jsonl` 영속.
   `read_backtest_result` 기본 = 현재 캔버스 최신 런, 없으면 fallback 안내
   (no_run_for_workspace+global_latest) — 0건 오답의 뿌리 해소. 읽기마다
   "📊 …의 … 실행 결과 읽음" 카드.
2. **AI 대화**: 캔버스별 스레드(`.cache/chat/{키}/` 로그·SDK resume 키별). 패널 헤더에
   "💬 현재 캔버스" 표시. 캔버스 전환 시 대화 자동 전환.
3. **Trade Monitor**: 캔버스별 IndexedDB 슬롯 + 실행 시 슬롯 전체 초기화 — "옛 실행이
   새 것처럼 보이는" 혼동 제거. 모달 헤더에 "키 — 마지막 실행 시각".
4. **턴 중단**: /ws/chat dual-pump cancel — ⏹ 버튼으로 즉시 중단(600초 대기 함의 해소).
5. **설정 핫 반영**: chat_model·chat_turn_timeout_sec(신설, 30~3600) 매 턴 재조회.
6. **이슈 02 resolved**: cache-coverage 사전 점검 → 미캐시 N종목 confirm + KIS 진행
   label "KIS 실호출" 명시.

## 라이브 수용 5/5 ([기록](../../.scratch/ai-panel/canvas-scoping-smoke.md))

①런 바인딩 해석(run_id 일치·출처 명시) ②스레드 독립 ③fallback 안내 ④턴 중단 ⑤coverage API.

## 리뷰 루프가 머지 전에 잡은 것 (subagent 2단 리뷰)

- **StrictMode dev에서 새로고침마다 모니터 슬롯 소실**(Critical — ownedKeyRef 소유권 가드)
- produce() 예외 시 센티널 누락 → 전역 채팅 lock 영구 점유(Important)
- fallback의 run_index 모순 메시지·캔버스 미상 런 hint(Important 2)
- 테스트가 실 `.cache/run_history.jsonl` 오염(conftest 격리)
- coverage await 창의 캔버스 전환 레이스(wsKeyRef 가드)

## 다음 작업 (우선순위)

1. **사용자 UI 스모크 재개** — 서버 가동 중. 체크 포인트: 백테스트→"결과 해석해줘"가
   출처 명시로 정확한지 / 캔버스 전환 시 대화·모니터 독립 / ⏹ 중단 / 미캐시 confirm /
   설정 모달 타임아웃. 발견 거칢은 단건 픽스.
2. **슬라이스 2 진입**: 자동매매 4역할 완성+텔레그램 — 요건
   [2026-06-09-paper-trading-4roles.md](2026-06-09-paper-trading-4roles.md). brainstorming부터.
3. **백로그**: ai-panel-backlog/01(RSI 노드)만 잔존(02는 resolved).
4. **origin push** 여부 — 사용자 결정.

## 확정 (흔들지 말 것)

- ADR 0010 가드 3종 + 캔버스 스코프 불변(런 기록 workspace 누락=None — draft로 승격 금지).
- 직전 확정 유지: 사용 모델 경계(AI 코드 생성 불가·실행은 사용자)·A35·시황 게이트.

## 미해결 / 관찰 (비차단)

- `read_backtest_result`의 at이 UTC — 해석문 시각이 KST와 9시간 차(후속 후보: 로컬 병기).
- 실행 입구 workspace 무검증(외부 스크립트가 비정형 키 기록 가능 — 정직한 에러로 종결).
- vitest는 순수 함수 층만 — 컴포넌트(StrictMode·IndexedDB) 통합 테스트 인프라 부재.
- cancel 테스트 1회 플레이키 관찰(12회+ 무재현, 원인 후보는 session aclosing으로 봉인).

## 참조

- 권위: [ADR 0010 개정](../adr/0010-in-app-ai-panel.md) · [스펙](../superpowers/specs/2026-06-12-canvas-scoping-design.md) · [플랜](../superpowers/plans/2026-06-12-canvas-scoping.md) · CONTEXT.md(용어: 캔버스 키)
- 스모크 스크립트(재실행 가능): `.scratch/ai-panel/canvas_scoping_smoke.py`
