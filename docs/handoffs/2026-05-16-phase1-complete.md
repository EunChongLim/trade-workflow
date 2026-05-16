# Handoff — 🎉 Phase 1 완성 완료 / Phase 2 진입

**작성일**: 2026-05-16
**상태**: **Phase 1 완성의 모든 작업 단위(1~5) 종료.** 다음은 Phase 2 (별도 계획 필요).

## 다음 세션 첫 행동

Phase 1 완성이 끝났다. `docs/implementation-plan.md`는 MVP 0~Phase 1 완성까지만
다루며 Phase 2는 "범위 밖, 별도 계획 작성 예정"으로 명시되어 있다. 따라서 다음
세션은 **Phase 2 계획 수립**부터:

1. `CONTEXT.md` "Phase 2 (미래)" + "미래 카테고리(Trade)" 절 재확인
2. Phase 2 범위를 사용자와 정렬 — 후보:
   - **Trade 카테고리** (KIS 모의투자 API — 사용자가 한국투자증권 모의투자
     계정 보유, 메모리 `project_kis_account.md` 참조). Output과 의도적으로
     분리된 신규 카테고리, 안전장치 필요. `DataSource`처럼 broker seam 추상화.
   - **사용자 정의 노드 GUI 빌더** (정의의 자유 — Phase 1은 조합의 자유까지)
   - **포트폴리오/매매 기록 관리 대시보드**
3. Phase 2용 implementation-plan 섹션(또는 별도 문서) 작성 → 그릴링/ADR가
   필요한 결정(특히 Trade 카테고리 안전장치)은 ADR로
4. 이후 정착된 패턴 유지: 작업 단위 진입 시 `AskUserQuestion` 디자인 묶음
   3~4개 → TDD → implementation-plan 갱신 → 커밋 → 핸드오프

## Phase 1 완성 — 무엇이 됐나

- 작업 단위 1 발굴 기록 DB · 2 보조 Filter/Score 5개 · 3 종목 상세 카드 +
  상장기간 Filter · 4 UX 폴리싱 · **5 텔레그램 알림** — 전부 ✅
- 노드 라이브러리 **~26개** (Source/Filter/Score/Combine/Output + Backtest 메타)
- 백엔드 **331 테스트 통과**, ruff OK, 프론트 tsc `-b --force` exit 0

## 작업 단위 5 (이번 세션) 핵심 결정

`TelegramNotifyOutputNode` (`telegram_notify`, Output). 묶음 질문 4개 전부
추천 채택:

1. **토큰=`TELEGRAM_BOT_TOKEN` env, chat_id=노드 파라미터** — KRX_ID/PW와 동일
   .env+python-dotenv. 토큰이 PipelineSpec/sessionStorage/발굴DB에 평문 잔존
   안 함. 미설정 시 `NodeContractError`(명시적). `backend/.env.example`에 항목
   추가함.
2. **컬럼 선택 + 고정 포맷** — `include_columns`(엑셀 노드 패턴, 누락 시 에러)
   /`top_n`. 메시지: `발굴 N건` + 행별 `name(ticker) · col=val`.
   `_format_message`는 순수 함수로 분리(HTTP 없이 TDD).
3. **전송 실패=경고 로깅 후 passthrough** — 네트워크/HTTPStatus 모두 `except`
   → `logging.warning`, 입력 그대로 통과. 외부 API 장애가 발굴 결과를 안 버림
   (수급 per-ticker fault tolerance 패턴과 일관). `except Exception`은
   `noqa: BLE001` + 주석으로 의도 명시.
4. **httpx를 main 의존성 승격** — dev→main (`pyproject.toml`). 기존 venv에
   이미 설치되어 있어 재설치 불필요(httpx 0.28.1). 테스트는 `httpx.post`
   monkeypatch.

## 환경/검증 메모 (계속 유효)

- 프론트 tsc 게이트: **`cd frontend && npx tsc -b --force`** (증분
  `.tsbuildinfo`가 무관 에러 가림 — reference 메모리). eslint는 추적 게이트
  아님; 기존 부채 `BacktestMetricsView.tsx react-refresh` 잔존(별도 정리 권장).
- `.env`: `backend/.env`(git 미추적), 템플릿은 `backend/.env.example`(추적).
  이제 `KRX_ID`/`KRX_PW` + `TELEGRAM_BOT_TOKEN`.
- 텔레그램 실동작 확인하려면 사용자가 @BotFather로 봇 생성 → `.env`에 토큰 →
  백엔드 재시작 → 노드에 chat_id 입력. (이번 세션은 단위 테스트만, 실제 봇
  전송 미확인 — 외부 API.)
- 미추적 `.claude/` — 로컬 도구 디렉토리, 커밋 제외 중.
- KIS 모의투자 계정 보유 (Phase 2 Trade 카테고리 — 메모리
  `project_kis_account.md`).

## 알려진 부채 (Phase 2와 별개)

- eslint: `BacktestMetricsView.tsx` `react-refresh/only-export-components` —
  `hasOhlcvSeries`/`hasStockDetailCard`/`hasBacktestMetrics` 등 판별 함수를
  별 파일로 분리하면 해소.
- `.claude/` `.gitignore` 추가 검토 여지.

## 신규/변경 파일 (작업 단위 5)

- `backend/src/swing_trader/nodes/library/notify.py` — 신규
- `backend/src/swing_trader/nodes/library/__init__.py` — 등록
- `backend/pyproject.toml` — httpx dev→main
- `backend/.env.example` — TELEGRAM_BOT_TOKEN
- `backend/tests/nodes/library/test_notify.py` — +9 TDD
- `docs/implementation-plan.md`, `docs/node-catalog.md` — Phase 1 완성 표기

## 최근 커밋

```
ce297f4 docs: sync work-unit-5 handoff with committed/merged state
ae373f4 Merge branch 'claude/tender-meitner-8ea56e' into master
4d57be7 fix(ui): render meta-category nodes in node library panel
5bce6b4 feat(ux): node descriptions + error banner + run progress (work unit 4)
770cb5e feat(nodes): add StockDetailCard Output + ListedPeriod Filter (work unit 3)
```
(작업 단위 5는 다음 커밋으로 묶일 예정)
