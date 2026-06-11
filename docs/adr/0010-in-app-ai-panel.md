# 앱 내 AI 패널 — 에이전트 권한·스냅샷·OAuth 강제·활성 스펙 가드

앱 밖의 Claude Code 개발 세션이 워크플로우 실험·백테스트까지 주도하다 보니 **사용자가 주인공인 도구**라는 원점에서 벗어났다. 슬라이스 1로 앱 안에 AI 조수 패널을 내장하여 대화로 워크스페이스를 구성·해석·수정하되, 운용 중인 자동매매 스펙은 AI 불가침으로 유지한다. 본 ADR은 에이전트 엔진 선택·도구 표면·권한 가드·워크스페이스 스냅샷·전송 채널의 결정을 담는다.

참조 스펙: [docs/superpowers/specs/2026-06-10-ai-panel-pivot-design.md](../superpowers/specs/2026-06-10-ai-panel-pivot-design.md).

## 결정

### ① 에이전트형: Claude Agent SDK + OAuth 강제

`claude-agent-sdk`(Python)를 에이전트 엔진으로 채택한다. 멀티턴 세션·커스텀 도구·스트리밍을 정식 지원하며, `claude -p` subprocess 방식(ADR 0009)과 마찬가지로 **Claude Code OAuth 재사용 — API 키 비용 0원**.

API 키 차단 구현이 중요하다. SDK는 `ANTHROPIC_API_KEY`를 환경 변수에서 자동 탐지하므로, `ClaudeAgentOptions(env=...)`로 키를 뺀 사본을 넘기는 방식은 **SDK의 병합 의미론(`os.environ` 위에 options.env를 덮어쓸 뿐 키 부재는 삭제가 아님)** 탓에 무효다. 실제 차단은 `os.environ.pop("ANTHROPIC_API_KEY", None)`으로 프로세스 환경에서 선행 제거한다(과금 강제 차단).

구현: `backend/src/swing_trader/chat/agent.py`, 어댑터 Protocol로 fake 격리(ADR 0009 패턴, `chat/session.py`에 주입).

### ② 도구 6개 pull 모델 + 표면 가드

AI는 아래 6개 도구로만 세상을 만진다:

| 도구 | 역할 |
|---|---|
| `read_node_catalog` | 노드 라이브러리 명세 조회 |
| `list_workspaces` | 워크스페이스 목록 |
| `read_workspace` | 워크스페이스 spec 읽기 |
| `write_workspace` | spec 생성·수정 (쓰기 전 자동 스냅샷) |
| `read_backtest_result` | 최근 백테스트 메트릭·진단·거래내역 요약 |
| `create_dev_issue` | 새 노드·기능 요구사항 백로그 기안 |

이 "6개만" 가드의 실체는 두 가지다:

- **내장 도구 전면 차단**: `tools=[]`로 SDK 내장 Bash/Read/Write/Edit 비활성. `strict_mcp_config=True`로 머신 글로벌 MCP 설정도 차단. `allowed_tools` 파라미터만으로는 *허용 목록*일 뿐 내장 도구를 끄지 않는다 — 이 오해를 경계한다.
- **도구 표면 고정 테스트**: `TOOL_NAMES` 상수 + 표면 테스트(`chat/tools.py`) — autotrade·settings 관련 도구가 실수로 추가되지 않도록 가드.

라이브 검증: 실제 에이전트 세션에서 Bash 호출 시도 → 거절 확인.

`run_backtest`(백테스트 실행)는 1차 제외 — 실행은 사용자 몫(주인공 원칙). 대신 `RunHistory`(`swing_trader/run_history.py`)가 최근 5회 결과를 보관(행 50개 절단·curve 컬럼 strip)하고 `read_backtest_result`가 pull한다.

### ③ ADR 0007 개정: 앱 내 AI 한정 직접 수정

[ADR 0007](0007-claude-canvas-workspace-sync.md)의 "Claude → 사용자 단방향, `claude/*` 읽기 전용" 모델을 앱 내 AI에 한해 확장한다:

- **앱 내 AI**: `user/*` 직접 수정 허용 + 쓰기 전 자동 스냅샷 + 채팅 내 행동 카드 [되돌리기].
- **외부 Claude Code 개발 세션**: `claude/*` push·`user/*` 차단 — 기존 단방향 모델 유지.

두 채널은 다른 주체·다른 목적이라 정책이 다름은 당연하다.

### ④ 활성 스펙 가드 (3겹)

자동매매 활성 스펙(운용 중인 파이프라인 spec)은 AI가 변경할 수 없다. 가드는 단일 정책이 아니라 **3겹 중복**으로 구현된다:

1. **사본 구조**: 활성 스펙은 `AutotradeStore`가 보관하는 spec JSON의 독립 사본 — `write_workspace`가 워크스페이스 파일을 덮어써도 이미 복사된 활성 스펙에는 영향 없음.
2. **표면 부재**: 도구 6개에 autotrade·settings 관련 도구 없음(표면 테스트 고정).
3. **내장 도구 차단**: `tools=[]` + `strict_mcp_config=True`로 파일시스템 직접 접근 우회로 제거.

실운영 차단([ADR 0006](0006-paper-only-hard-guard-live-blocked.md))은 이 설계와 무관하게 별도 가드로 유지된다.

### ⑤ 새 노드 = 백로그 기안만

AI가 기존 노드 라이브러리에 없는 기능이 필요하다고 판단하면 `create_dev_issue`로 `.scratch/ai-panel-backlog/issues/` 아래 이슈만 기안한다. 코드 생성·직접 노드 추가는 불가. 구현은 Claude Code 개발 세션(정비공 역할)의 몫 — 역할 경계 유지.

### ⑥ 백테스트 실행 = 사용자 (RunHistory pull)

AI는 백테스트를 직접 실행하지 않는다. 백테스트 실행 버튼은 사용자 소관. `RunHistory`가 실행 결과를 최근 5회 보관하고, AI는 `read_backtest_result`로 그 결과를 읽어 해석한다. 진단 컬럼(exit 분포·손익비·funnel·분기별)은 ADR 0008 슬6 계측 재사용.

### ⑦ 전송: WS 채택 (스펙 SSE 대체)

설계 스펙에서 "SSE"로 기술했으나 기존 코드베이스 패턴(`/ws/pipeline/run`·`/ws/workspaces` — ADR 0007)이 WebSocket 동형이라 **`/ws/chat` WebSocket**으로 구현한다. SSE와 달리 서버→클라이언트 단방향만 아니라 취소 신호 수신도 단일 채널로 처리 가능하다. REST는 history(`GET /api/chat/history`), reset(`POST /api/chat/reset`), restore-snapshot(`POST /api/chat/restore-snapshot`).

### 세션 구조

`ChatSessionManager`(`chat/session.py`) — `asyncio.Lock` 직렬화(reset 포함), 메시지 JSONL 영속(`.cache/chat/`), session_id 영속으로 멀티턴 resume. 어댑터 턴 타임아웃 600초(producer task + Queue — 소비자 오발취소 방지).

### 워크스페이스 스냅샷

`chat/snapshots.py` — `write_workspace` 호출 직전 현재 파일을 `.cache/workspace_snapshots/{ns}/{name}/{ts}-{seq}.json`에 자동 보관. `{seq}`는 Windows 틱 충돌 방지용. 복원은 최신 스냅샷 pop — 반복 복원 = 단계별 undo. 손상 파일 관용 skip, 최근 20개 보관.

## 거부한 대안

- **`claude -p --resume` 폴백**: 스파이크에서 Agent SDK가 정상 동작해 불필요.
- **`allowed_tools`만으로 내장 도구 제한**: `allowed_tools`는 자동 승인 목록 — 내장 도구를 *차단*하지 않는다. `tools=[]` + `strict_mcp_config=True` 필수.
- **SDK env 옵션으로 API 키 차단**: 병합 의미론 탓에 `ANTHROPIC_API_KEY`가 프로세스 환경에 있으면 덮어씌워지지 않음 — `os.environ.pop` 방식 필수.
- **`run_backtest` 도구 1차 포함**: 실행은 사용자 주인공 원칙 위반. 2차에 "사용자 승인 버튼" 방식으로 검토.
- **SSE 전송**: 기존 코드베이스 WS 패턴과 불일치, 취소 신호 별도 채널 필요 — WS 채택.

## 함의

- **단일 세션 한계**: 동시 1개 세션(1인 로컬 도구). reset이 진행 중인 세션을 취소하면 완료 대기 없이 즉시 초기화 — 장시간 도구 호출 중 reset 시 다음 요청까지 lock 반환을 기다린다.
- **600초 타임아웃**: 도구 호출 hang 시 사용자는 최대 600초 후 reset 가능 — 네트워크 장애 등 극단 케이스에서 긴 대기.
- **미저장 캔버스 충돌**: 캔버스 편집 중 AI가 동일 워크스페이스를 수정하면 토스트 알림으로 1차 처리(자동 새로고침 없음 — 미저장 보호).
- **chat_model 설정**: 사용 모델은 기존 설정 모달 `chat_model` 항목으로 노출 — 재시작 시 반영.
- **프론트 배지**: 캔버스에 "AI가 수정함" 배지 표시, 새로고침은 사용자 명시 액션 — 미저장 편집 보호.

근거 설계: 스펙 [docs/superpowers/specs/2026-06-10-ai-panel-pivot-design.md](../superpowers/specs/2026-06-10-ai-panel-pivot-design.md), 개정 [ADR 0007](0007-claude-canvas-workspace-sync.md).

## 개정 — 캔버스 스코프화 (2026-06-12)

UI 스모크에서 "AI가 어느 캔버스의 런을 읽는지 아무도 모른다"가 드러나
(스펙 [2026-06-12-canvas-scoping-design.md](../superpowers/specs/2026-06-12-canvas-scoping-design.md))
다음을 개정한다. 가드 3종(②④)은 불변.

- **세션 구조**: 전역 1 스레드 → **캔버스 키별 스레드**(`user/*`·`claude/*`·`draft`).
  로그 `.cache/chat/{키}/messages.jsonl`, SDK resume 세션도 키별. 동시 턴은 전역 1개 유지.
- **RunHistory**: 메모리 전용·워크스페이스 무관 → **캔버스 키 바인딩 + `.cache/run_history.jsonl`
  영속**(tail 50 compact, 영속 실패는 비치명). `read_backtest_result`는 기본이 현재 캔버스의
  최신 런이며, 기록이 없으면 fallback 안내(no_run_for_workspace + global_latest)를 반환한다.
  읽기에도 행동 카드(`backtest_result_read`)를 발행 — 어느 런을 읽었는지 항상 표시.
- **턴 중단**: `/ws/chat`이 dual-pump로 턴 중 `{"type":"cancel"}`을 수신 — "hang 시 600초 대기"
  함의 해소. 타임아웃·모델은 settings 매 턴 재조회(`chat_turn_timeout_sec` 신설,
  "chat_model 재시작 반영" 함의 폐기).
- **미캐시 백테스트(이슈 02)**: 실행 전 `POST /pipeline/cache-coverage` 사전 점검 +
  확인 confirm, KIS 진행 label "KIS 실호출" 명시.
- **Trade Monitor**(프론트): 전역 1 슬롯 → 캔버스 키별 IndexedDB 슬롯, 실행 시작 시 슬롯
  전체 초기화 — "옛 실행 데이터가 새 것처럼 보이는" 혼동 제거.
