# Handoff — Phase 1 완성 작업 단위 5 진입

**작성일**: 2026-05-16
**다음 세션 작업**: Phase 1 완성 작업 단위 5 — 알림 노드(텔레그램). Phase 1 완성의 마지막.

## 다음 세션 첫 행동

새 작업 단위 시작 — 디자인 결정 묶음 질문(`AskUserQuestion` 3~4개) 후 TDD 구현
(정착 패턴). 후보 결정:

1. **봇 토큰/대상 관리** — `.env`의 `KRX_ID`/`KRX_PW`와 동일하게
   `TELEGRAM_BOT_TOKEN`(+ chat_id) 환경변수 + python-dotenv 재사용 vs 노드
   파라미터로 직접 입력 (토큰이 PipelineSpec에 들어가 sessionStorage/DB에
   남는 보안 trade-off)
2. **메시지 템플릿** — 고정 포맷(상위 N종목 ticker/name) vs 사용자 지정 템플릿
   문자열(컬럼 보간) vs 컬럼 선택 파라미터
3. **전송 실패 처리** — 노드 에러로 파이프라인 중단 vs 경고 후 passthrough
   (외부 API 의존성 — 네트워크 실패가 발굴 결과를 버리게 하면 안 됨)
4. **외부 호출 테스트 전략** — `requests`/`httpx` monkeypatch mock (pykrx 테스트
   패턴과 동일, 실제 텔레그램 호출 없이 페이로드 검증)

node-catalog의 "텔레그램 알림 | `bot_token`, `chat_id`, `template`" 행 참조.
카테고리는 Output/Notify. 입력 passthrough (후속 노드 연결 가능).

## 어디까지 됐나

- 작업 단위 4 **커밋 완료** (`5bce6b4`). 이후 분리 작업/병합까지 master 반영:
  - `97c7d09` fix(deps): pnpm-lock.yaml ↔ lightweight-charts 선언 동기화
  - `4d57be7` fix(ui): meta 카테고리 노드 라이브러리 패널 렌더 (아래 "분리
    이슈"에 있던 BacktestNode 미표시 버그 — **해결됨**)
  - `ae373f4` Merge (claude/tender-meitner-8ea56e → master, clean)
- master 브랜치, 작업 트리 clean (미추적 `.claude/`만 — 로컬, 커밋 안 함)
- 병합 후 재검증: 백엔드 **322 통과**, ruff OK, 프론트 **tsc `-b --force`
  exit 0**, LibraryPanel/App/ResultPanel eslint 클린
- 진행 상태: [docs/implementation-plan.md](../implementation-plan.md)
  - MVP 0/1/2 완료, Phase 1 완성 작업 단위 1·2·3·**4 ✅** (+ meta UI 버그 픽스)
  - 남음: **알림 노드(텔레그램)** = 작업 단위 5 (Phase 1 완성 마지막)

## 이번 세션(작업 단위 4) 핵심 결정

1. **스코프 = 묶음 질문으로 4항목 확정** — 노드 역할 설명(사용자가 직접 추가한
   항목) / 에러 배너 / 결과 진행률 / 빈·실패 안내. **단축키는 Q2 다중선택에
   포함됐으나 Q4에서 "미도입" 선택으로 정정 → 스코프 제외**. (Q4가 Q2를 정정한
   것으로 해석 — 도메인 직관 정정 패턴.)
2. **노드 description = 클래스 자체 docstring** — `registry.list_nodes()`가
   `cls.__dict__["__doc__"]`(MRO 미상속) + `inspect.cleandoc`. `inspect.getdoc`은
   docstring 없을 때 부모(카테고리 베이스)의 일반 설명을 상속해 노드마다 같은
   텍스트가 나오므로 부적합. 단일 출처(docstring) deep module — 별도 description
   속성 미도입.
3. **에러는 App이 소유, ResultPanel은 결과만** — ResultPanel에서 `error` prop과
   에러 통째 치환 분기 제거. App이 dismissable 배너(`<pre>` pre-wrap)로 표시 →
   에러가 마지막 성공 결과를 가리지 않음. 새 실행 시 `setRunError(null)`로 자동
   클리어(기존 로직 유지).
4. **진행률은 결과 섹션에, 이전 결과와 공존** — `running && result`일 때
   ResultPanel은 옛 결과를 보여주므로, 진행률을 App 결과 섹션 상단에 별도
   렌더(노드 status 'done' 카운트 / total + 실패 수 + bar).

## 환경/검증 메모

- 프론트 tsc 게이트는 **`cd frontend && npx tsc -b --force`** 로 검증 (증분
  `.tsbuildinfo`가 무관 에러를 가림 — reference 메모리 참고). 작업 단위 3에서
  baseline 죽은 선언 2건 제거해 현재 깨끗.
- eslint는 추적 게이트 아님. 변경 파일만 클린 확인. **기존 부채 잔존**:
  `BacktestMetricsView.tsx` `react-refresh/only-export-components`(판별 함수
  동시 export). 해소하려면 `hasOhlcvSeries`/`hasStockDetailCard`/
  `hasBacktestMetrics` 등을 별 파일로 분리 — 작업 단위 5와 무관, 별도 정리 권장.
- KRX 인증/.env/pykrx 1.2.8/dev 서버 명령은 이전 핸드오프
  (`2026-05-16-phase1-work-unit-4.md`)와 동일.

## 알려진/분리 이슈 (작업 단위 5와 별개)

- ~~LibraryPanel이 `meta` 카테고리를 안 보여줌 (BacktestNode 드래그 불가)~~ →
  **해결** (`4d57be7`, master 병합됨). `CATEGORY_LABEL`/`CATEGORY_ORDER`에
  `meta` 추가 + `.category-meta` 스타일.
- eslint 부채(위 참조) — 미해결, 별도 정리 권장.
- 미추적 `.claude/` — 로컬 도구 디렉토리. `.gitignore` 추가 여부 검토 가능
  (현재는 의도적으로 커밋 제외 중).

## 신규/변경 파일 (작업 단위 4)

- `backend/src/swing_trader/nodes/registry.py` — `_own_docstring` + `description`
- 노드 docstring 추가: `filters.py`(외국인·기관·볼린저), `sources.py`(코스피200),
  `backtest.py`, `persist.py`, `candle_chart.py`, `stock_detail_card.py`
- `backend/tests/nodes/test_registry.py` — description TDD 테스트 +1
- 프론트: `types.ts`, `LibraryPanel.tsx`/`.module.css`, `ParameterPanel.tsx`/
  `.module.css`, `App.tsx`/`.module.css`, `ResultPanel.tsx`

## 다음 세션 추천 스킬

- `AskUserQuestion` — 알림 노드 디자인 묶음 질문
- `/tdd` — 노드 단위 TDD (외부 호출 monkeypatch mock)
- 작업 마무리 시 일반 git 커밋 + implementation-plan.md "현재 진행 상태" 갱신

## 최근 커밋

```
770cb5e feat(nodes): add StockDetailCard Output + ListedPeriod Filter (work unit 3)
af4443b docs: handoff for Phase 1 work unit 3 entry
5f5bde5 feat(nodes): add 5 supplementary Filter/Score nodes (work unit 2)
```
(작업 단위 4는 다음 커밋으로 묶일 예정)
