# 캔버스 스코프화 — AI 패널·실행 데이터 product-ready 다듬기

2026-06-12. 선행: [2026-06-10 AI 패널 피벗 설계](2026-06-10-ai-panel-pivot-design.md) · [ADR 0010](../../adr/0010-in-app-ai-panel.md).
슬라이스 1 머지 후 사용자 UI 스모크에서 발견된 구조 결함의 일괄 해소 + product-ready 다듬기.

## 배경 — UI 스모크에서 드러난 구조 결함

2026-06-11 사용자 스모크에서 "백테스트 후 결과 해석 요청 → AI가 거래 0건 응답" 사건.
채팅 로그(`backend/.cache/chat/`) 검증 결과:

- AI가 읽은 런 기록에 실제로 trade_count=0이 기록되어 있었고, AI 스스로
  *"어떤 워크스페이스에서 실행하셨나요?"* 라고 되물었다 — **시스템 누구도 그 런이
  어느 캔버스 것인지 모른다**.
- 같은 시각 Trade Monitor 모달에는 거래가 보였다 — 이는 마지막 실행이 아니라
  **이전 실행의 잔존 데이터**(IndexedDB 영속 + 노드 키 단위 부분 초기화 탓에 캔버스를
  바꾸면 옛 캔버스 노드의 데이터가 새 것처럼 남음).

세 가지 전역성이 공통 뿌리다:

| 데이터 | 현재 | 문제 |
|---|---|---|
| 런 기록 (`run_history.py`) | 전역 최신 5개, 메모리 전용, 워크스페이스 무관 | AI가 "방금 그 캔버스" 결과를 보장 못 받음. 재시작 시 소실 |
| AI 대화 (`chat/session.py`) | 전역 1 스레드 (캔버스는 메시지 앞 텍스트 주입뿐) | 캔버스 전환해도 대화가 섞임. 어느 캔버스를 보고 판단하는지 불투명 |
| Trade Monitor (`App.tsx`) | 전역 1 모달, 노드 키 누적 | 여러 캔버스의 실행 데이터가 한 화면에 섞임 |

## 원칙 (단일)

**작업 데이터는 전부 캔버스 키에 바인딩한다.**

- 캔버스 키 = `user/<name>` · `claude/<name>` · `draft`(미저장 캔버스).
- **draft는 동급 1급 시민** — 런 기록·AI 대화·모니터 모두 `draft` 키로 동작.
  저장하면 그 시점부터 새 워크스페이스 키로 시작(이전 draft 데이터는 draft에 남음).
- 파일명 인코딩: `/` → `__` (`user__foo`). 인코딩 유틸은 백엔드 공통 1곳.

## 1. 런 기록: 캔버스 바인딩 + 디스크 영속

0건 버그의 뿌리 해결. `backend/src/swing_trader/run_history.py` 개편.

### 데이터 모델

- `RunRecord`에 추가: `workspace: str`(캔버스 키), `run_id: str`(시각 기반 유니크).
  기존 필드(at·reference_time·node_row_counts·trade_summaries) 유지.
- **영속**: `.cache/run_history.jsonl` append. 시작 시 tail 최근 50개 로드(전역 deque 50,
  ws당 별도 캡 없음), 로드 시 tail 50만 남기고 rewrite(무한 증가 방지).
- 직렬화 가능해야 함 — trade_summaries는 이미 JSON-safe(기존 record가 date→isoformat 처리).

### 기록 경로

- `/ws/pipeline/run` 첫 메시지 확장: `{"spec": ..., "workspace": "user/foo" | "draft"}`.
  프론트(App.tsx onRun)가 현재 캔버스 키를 항상 보냄. 누락 시 `"draft"`로 간주하지 않고
  `None` → 전역 조회에서만 보임(외부 스크립트 호출의 정직한 표현).
- `POST /pipeline/run`: 쿼리 파라미터 `?workspace=`(옵션, 같은 의미론).

### 조회 (read_backtest_result 변경)

- 시그니처: `read_backtest_result(run_index: int = 0, workspace: str | None = None)`.
  **기본 = 현재 대화 중인 캔버스**(§2의 컨텍스트 바인딩). `workspace` 명시 시 그 캔버스.
- 해당 캔버스 기록이 없으면: 에러가 아니라 **fallback 안내 페이로드** 반환 —
  `{"no_run_for_workspace": "user/foo", "global_latest": {"workspace": "draft", "at": ..., "run_id": ...}}`
  → AI가 "이 캔버스 실행 기록 없음 — 직전 draft 런(14:40)을 볼까요?"라고 정직하게 안내.
  (draft→저장 직후 흐름도 자연스럽게 처리. rebind 없음 — 사용자 확정)
- 응답에 `workspace`·`at`·`run_id` 포함 — AI 해석문이 출처를 명시할 수 있게.
- **읽음 액션 발행**: `{"kind": "backtest_result_read", "workspace": ..., "at": ...}` —
  프론트 카드 "📊 user/foo의 14:44 실행 결과 읽음" (쓰기 카드와 동형, §2 투명화).
- 도구 개수 6개 불변(시그니처 확장만) — `test_tool_surface_is_exactly_six` 유지.

## 2. AI 대화: 캔버스별 스레드 + 투명화

### 백엔드 (`chat/session.py` · `chat/agent.py`)

- `ChatSessionManager`가 캔버스 키별 분리 보관:
  - 메시지 로그: `.cache/chat/{키}/messages.jsonl`, 아카이브 `.cache/chat/{키}/archive/`
  - SDK resume 세션: `.cache/chat/{키}/agent_session.json` — 어댑터 `send(text, session_key)`로
    키 전달, 키별 세션 파일 로드/저장 (`_build_options`의 resume이 키별로 갈림)
  - `history(workspace)` · `reset(workspace)` — API에 workspace 파라미터 추가
- **동시 턴은 지금처럼 전역 1개**(asyncio.Lock 전역 유지) — 1인 도구, SDK·자원 단순성.
- **컨텍스트 바인딩**: `send(text, context)`가 어댑터 호출 전
  `ChatToolService.set_current_workspace(키)` 설정 → `read_backtest_result` 기본값의 실체.
  (전역 1턴 직렬화라 레이스 없음. 기존 `[현재 캔버스: X]` 텍스트 prefix도 유지 — 모델 가독성)
- **마이그레이션(1회)**: 기존 `.cache/chat/messages.jsonl`은 시작 시 `archive/legacy-*`로
  이동, `agent_session.json`(resume 포인터 — 보존 가치 없음)은 제거 — 어느 캔버스
  대화인지 확정 불가하므로 특정 키로 옮기지 않는다.

### WS 프로토콜 (`api/chat.py`)

- 클라→서버: `{"text": str, "context": {"workspace": "<캔버스 키>"}}` — workspace **필수**
  (프론트가 항상 보냄; draft면 `"draft"`).
- 서버→클라 이벤트에 `workspace` 필드 추가(echo) — 턴 진행 중 캔버스를 전환해도
  프론트가 이벤트를 올바른 스레드 버퍼에 라우팅.

### 프론트 (`ChatPanel.tsx` · `chat.ts`)

- 캔버스 전환(저장 워크스페이스 로드/draft 복귀) 시 해당 스레드 히스토리 로드로 교체.
  진행 중 턴이 있으면 "이전 캔버스 턴 진행 중" 표시는 이벤트의 workspace 태그로 구분.
- 패널 헤더에 **"💬 user/foo와 대화 중"** 고정 표시(현재 캔버스 자동 추종).
- 읽음 카드(§1) 렌더 — 쓰기/이슈 카드와 동형.

## 3. Trade Monitor: 캔버스 스코프

`frontend/src/App.tsx` · `TradeMonitorModal.tsx`.

- `partialTrades`/`dailyNodeCounts`(+IndexedDB 영속)를 **캔버스 키별 슬롯**으로 분리.
  메모리에는 현재 캔버스 슬롯만, 전환 시 IndexedDB에서 해당 키 로드.
- **실행 시작(onRun) 시 현재 캔버스 슬롯 전체 초기화** — 기존 "노드 키 단위 부분 초기화"가
  만든 옛 데이터 잔존(이번 스모크의 혼란 원인) 제거.
- 모달 헤더에 **"user/foo — 마지막 실행 14:44"** 라벨(키 + 실행 시각).
- draft 키 동급.

## 4. 턴 중단 + 설정 핫 반영

### 중단 (⏹)

- `/ws/chat`을 `/ws/pipeline/run`과 같은 **dual-pump**(이벤트 송신 태스크 + 수신 태스크)로
  변경 — 턴 진행 중 `{"type": "cancel"}` 수신 → 제너레이터 `aclose()` → 어댑터의 기존
  취소 배관(produce task cancel → SDK 정리) 연결. 서버→클라 `cancelled` 이벤트.
- 프론트: 턴 진행 중 ⏹ 중단 버튼 표시.

### 설정 핫 반영

- `chat_turn_timeout_sec`(기본 600) 설정 항목 신설, `chat_model`과 함께 **설정 모달** 노출
  (기존 튜너블=설정 모달 패턴).
- 어댑터가 **매 턴 설정을 재조회**(settings provider 콜러블 주입 — `_build_options`가
  어차피 send마다 재조립되므로 비용 0). 재시작 불필요 — ADR 0010 함의("재시작부터 반영") 해소.

## 5. 미캐시 백테스트 (이슈 02)

채택 방향(사용자 확정): 사전 점검+경고 + 실행 중 miss 노출. 캐시 워밍 액션은 후보로 보류.

### 사전 점검 + 경고

- `POST /pipeline/cache-coverage`: spec을 받아 소스 종목 × trade 노드 기간으로 캐시 메타
  (`.cache/ohlcv_v2/` — `cached.py`의 단일 interval 풀커버 hit 판정과 동일 규칙) 검사 →
  `{"total": M, "missing": N, "checkable": bool}`. 로컬 파일 검사라 빠름.
- 1차 지원 소스: `all_market_source`(로컬 .mst 목록) · `custom_tickers_source`(spec 내장).
  `watchlist_source`/`positions_source` 등은 `checkable: false` → 경고 없이 진행(점검 불가 표시).
- 프론트: 실행 버튼 → 점검 → missing > 0이면 확인 모달
  *"미캐시 N/M종목 — KIS 실호출로 수 분 이상 걸립니다. 진행할까요?"* → 진행/취소.

### 실행 중 miss 노출

- 미스 종목 KIS 실호출 루프에 진행 콜백 추가 — 기존 progress 이벤트 채널로
  "KIS 실호출 n/m종목" 노출(헤더 진행률에 표시). 취소 배관(`raise_if_cancelled`)은 기존재 —
  사용자가 일찍 취소를 판단할 수 있게 하는 것이 목적.

## 6. 불변 (지키는 것)

- **ADR 0010 가드 3종**: `tools=[]`+`strict_mcp_config=True` / `os.environ.pop("ANTHROPIC_API_KEY")` /
  도구 표면 6개 고정 — 전부 그대로.
- **사용 모델 경계**: AI 코드 생성 불가(백로그 기안만)·백테스트 실행은 사용자
  (`run_backtest` 도구 추가 없음) — 이번 작업은 실행 권한이 아니라 **읽기의 정확성·투명성**.
- 전황 전략 확정(A35 단독·시황 게이트)과 무관 — 전략 파라미터 변경 없음.

## 7. 테스트 전략

TDD(기존 루프 동일). 게이트: pytest · vitest · `tsc -b --force` · ruff · lint 그린.

- pytest: run_history v2(바인딩·영속 round-trip·fallback 페이로드·tail 50 compact) /
  tools(현재 캔버스 기본값·workspace 명시·읽음 액션) / session(키별 로그 분리·reset 스코프·
  컨텍스트 바인딩) / 어댑터(키별 세션 파일·설정 재조회) / WS cancel(fake 어댑터) /
  cache-coverage(소스별 checkable·hit 판정 일치)
- vitest: ChatPanel 스레드 전환·이벤트 workspace 라우팅·읽음 카드·중단 버튼 /
  TradeMonitor 키 슬롯·실행 시 초기화·헤더 라벨 / 실행 경고 모달
- 라이브 수용: ①캔버스 A 백테스트→AI 해석이 A의 런을 명시 출처와 함께 해석
  ②캔버스 전환 시 대화·모니터 독립 ③기록 없는 캔버스에서 fallback 안내
  ④턴 중단 즉시 반응 ⑤미캐시 경고 모달

## Out of scope (이번 슬라이스 제외)

- 명시적 캐시 워밍 액션(이슈 02 후보 4안) — 다음 후보
- AI의 백테스트 직접 실행(승인 버튼식)·워크플로우 diff 시각화 — 스펙 §4.6 2차+ 유지
- 동시 멀티 턴(캔버스별 병렬 대화 실행) — 전역 1턴 유지
- draft→저장 시 런 기록 rebind — fallback 안내로 대체(사용자 확정)

## 결정 기록 (2026-06-11~12 사용자 확정)

| 결정 | 선택 | 비고 |
|---|---|---|
| AI 대화 스코프 | 캔버스별 스레드 | 전역 1대화+표시만 안 기각 |
| draft 취급 | 동급 1급 시민 | 저장 유도 안 기각 |
| draft→저장 런 처리 | fallback 안내 | rebind 기각(부수효과) |
| 이슈 02 방향 | 사전 점검+경고 & miss 진행 노출 | 프롬프트 안내·워밍 보류 |
| 턴 타임아웃 | 설정 모달 노출(기본 600)+핫 반영 | 고정 유지 기각 |
| 다듬기 범위 | 핵심 3종+중단 UX+이슈 02+설정 핫 반영 | 전부 포함 |
| 0건 사건 사실관계 | 캔버스 결과 패널도 빈 결과, Trade Monitor만 거래 표시 | 모니터 잔존 데이터 = 같은 뿌리 |
