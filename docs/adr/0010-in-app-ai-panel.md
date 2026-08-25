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

**(개정 2026-08-22)** 아래 4종이 더해져 총 10개다 — 근거·전체 설계: [연구실 설계](../superpowers/specs/2026-08-22-ai-lab-design.md).

| 도구 | 역할 |
|---|---|
| `run_backtest(namespace, name)` | 저장된 캔버스를 지목해 인프로세스 백테스트 실행. 입력은 스펙 본문이 아니라 캔버스 참조 — "화면에 보이는 것"과 "돌린 것"이 갈리지 않도록 |
| `list_runs(workspace=None, limit=20)` | 실험 목록(새 것부터). 거래 행은 싣지 않음 — 목록이 컨텍스트를 먹으면 비교할 여력이 없다 |
| `compare_runs(run_id_a, run_id_b)` | 두 런을 지표 + 스펙 diff(`spec_fingerprint`와 동일 규약) + 구간 불일치 경고로 나란히 |
| `read_verified_findings(doc=None)` | `docs/adr/*.md` + `CONTEXT.md` 화이트리스트 열람 — 이미 반증된 아이디어를 그럴듯한 일반론으로 재제안하지 못하게 |

이 "10개만" 가드의 실체는 두 가지다:

- **내장 도구 전면 차단**: `tools=[]`로 SDK 내장 Bash/Read/Write/Edit 비활성. `strict_mcp_config=True`로 머신 글로벌 MCP 설정도 차단. `allowed_tools` 파라미터만으로는 *허용 목록*일 뿐 내장 도구를 끄지 않는다 — 이 오해를 경계한다.
- **도구 표면 고정 테스트**: `TOOL_NAMES` 상수 + 표면 테스트(`chat/tools.py`) — autotrade·settings 관련 도구가 실수로 추가되지 않도록 가드. 개수가 6→10으로 바뀌었을 뿐 테스트의 성격(고정 개수·화이트리스트)은 유지된다.

라이브 검증: 실제 에이전트 세션에서 Bash 호출 시도 → 거절 확인.

`run_backtest`(백테스트 실행)는 1차에서 제외했다 — 실행은 사용자 몫(주인공 원칙).
**(개정 2026-08-22)** 2차에서 도입했다. 승인 버튼이 아니라 **자율 실행 + 상한 없음**이며,
주인공 원칙은 "매번 승인"이 아니라 **격리(`ai/*`)·감사(실행 카드)·과최적화 경고**로 지킨다.
AI는 백테스트만 실행한다 — `ai_run_violation_message`가 비-백테스트 모드를 주체와
무관하게 거부하고, 실행 컨텍스트에 `trade_client`·`ledger`가 아예 없으며
`actor_is_owner=False`라 trade 노드의 마지막 방어선에도 걸린다.
근거: [연구실 설계](../superpowers/specs/2026-08-22-ai-lab-design.md)

기존 `RunHistory`(`swing_trader/run_history.py`) pull 경로(`read_backtest_result`)는 그대로 남는다 — `run_backtest`가 실행을, `read_backtest_result`가 해석을 맡는 역할 분리다.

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

### ⑤ 새 노드 = 백로그 기안만 *(개정 2026-08-25 — [ADR 0015](0015-ai-node-build-pipeline.md)로 완화: 승인된 빌드 잡 경유 허용)*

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
  **(개정 2026-08-22)** 2차에서 사용자가 승인 버튼 자체를 기각했다 — "유기적 흐름을 끊는다"는
  이유. 함께 제안했던 "턴당 실행 3회 상한"도 같은 이유로 기각됐다. 대신 채택된 것은 위 ②의
  10종 도구(`run_backtest` 포함, 상한 없음) + 격리(`ai/*`) + 감사(실행 카드·"이번 대화 실행
  N회" 카운터) + `in_sample_repeat` 과최적화 경고다. 실질적 경계는 승인이 아니라 채팅 턴
  타임아웃(`chat_turn_timeout_sec`, 기본 600초) 하나로 수렴했다 — 함의 절 참조.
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

## 개정 — StreamSets 설계 중재 이식 (2026-07-10)

StreamSets UI/기능 비교 분석(갭 분석 + 8영역 설계 중재 워크플로우, .scratch/streamsets-ux/)에서
"정책 축=현행 유지, 관측 축=속성만 얇게 이식" 판정을 받아 다음을 개정한다.

- **스냅샷 계약 확장**: `write_workspace`(AI) 전용 → **사용자 PUT 덮어쓰기 포함**.
  `put_workspace`가 기존 워크스페이스 존재 시 `store.put` 직전 스냅샷을 저장한다
  ("저장은 파괴적이지 않다" — StreamSets draft/publish에서 속성 하나만 이식, 버전 시스템 비도입).
  keep 20→50(사용자 저장이 회전 공유). [되돌리기]의 의미는 "AI 수정 취소"가 아니라
  **"직전 스냅샷 상태 복원"** — 사용자 저장 백업이 사이에 끼면 그것이 복원된다.
  신규 생성은 여전히 백업 대상 아님.
- **RunHistory 승격 — 저장 전량 + read-time 투영**: "거래 50건 절단·curve strip"은
  LLM 컨텍스트 보호라는 *소비자 사정*이므로 저장 스키마에서 제거하고
  `read_backtest_result` 응답 조립 시점 투영으로 이동(`trades_truncated` 고지 필드).
  저장에는 거래 전량·equity/capital curve·**spec_nodes 스냅샷**(노드별 type·파라미터 —
  "이 런이 어떤 정의에서 나왔나"에 항상 답)을 보존한다. ring 50→30(레코드 비대화).
  사용자 표면 `GET /run-history?workspace=`(요약 목록)·`GET /run-history/{run_id}`(전량 상세)
  + 헤더 🕘 이력 모달 신설 — 이력은 AI 전용이 아니라 **사용자 1급 객체**.

### 부록 — StreamSets 패턴 검토 후 비도입 목록 (재론 시 이 목록 먼저)

8영역 중재(2026-07-10)에서 근거와 함께 기각된 항목. 전제(무한 스트리밍·다인 협업·
선형 파이프라인·수백 스테이지·도메인 무관 운영 변수)가 이 프로젝트에서 전부 뒤집히기 때문.

| 비도입 | 기각 근거 요약 |
|---|---|
| 편집 가능 cron UI·잡 인스턴스 관리 | EOD 15:40은 look-ahead 차단 도메인 안전 상수(ADR 0005 grill 기각 유지) — 관측(틱 이력·run-now)만 이식 대상 |
| 클릭 추가·Pipeline Creation Help Bar | combine 분기 DAG에서 "끝" 개념 모호 + AI 패널(pull 조수)과 채널 중복 |
| 하단 대형 탭 패널·Apply 버튼·Show Advanced 전역 설정·탭 단위 오류 아이콘 | 다인 발행·수십 필드 커넥터 전제. 즉시 반영="보이는 값=실행될 값" 유지. 점진적 공개는 Trade 그룹 접기로 축소 이식 완료 |
| draft/publish 게시 게이팅·커밋 메시지 강제·버전 히스토리 diff UI | 1인 도구의 형상 관리는 git+스냅샷이 담당. "비파괴 저장" 속성만 이식 완료 |
| 에러 레코드 레인(분리 수집+계속 진행) | 유한 배치+정합성 우선 — 부분 데이터로 완주한 백테스트가 그럴듯한 숫자를 내는 것이 최악의 실패 모드. 현행 이원 모델(종목 결측=도메인 판단, 시스템 에러=전체 중단)이 더 정교 |
| Monitor 모드 자동 전환·EMA 처리량 그래프·Rules/Alerts 엔진 | 무한 스트리밍 관제 전제. 알림 요구는 텔레그램 단일 채널(로드맵 ②)로 구체적 |
| N회 재시도·과거 backfill | ADR 0005 grill 기각 유지 (transient는 ADR 0004가 흡수, 묵은 신호 일괄 주문 금지) |
| 프리뷰 데이터 손편집 후 재실행 | look-ahead 방지 절대 원칙의 정반대 — "조작된 데이터로 검증된 전략" 착각 사고 |

주의: "편집 중 상시 검증"은 비도입이 **아니다** — 채택·구현 완료(400ms 디바운스 노랑 배지).
기준 4(명시적 실행 선호)는 *무거운 작업*의 자동 트리거를 금지할 뿐, 1ms 순수 함수의
상시 실행은 해당 없음(폐기된 것은 자동 '미리보기 실행'이었음).

## 개정 — 대화 다중화 + draft 서버 미러 (2026-07-11)

사용자 요구(①대화 목록·새대화 ②세션ID로 이전 대화 재개 ③AI의 draft 읽기·수정)에 따라
개정한다 (.scratch/ai-panel-conversations/). 가드 3종(②④)·백테스트 실행=사용자 불변.

- **대화 다중화**: 캔버스 키당 스레드 1개 → **대화 N개**. 각 대화는
  `.cache/chat/{키}/conversations/{conv_id}/`에 `messages.jsonl` + `agent_session.json`
  (SDK resume session_id — **대화 선택 = 그 대화의 세션ID로 이어짐**)을 갖고,
  활성 포인터는 `{키}/active.json`. REST `GET/POST /chat/conversations`,
  `POST /chat/conversations/select`, `DELETE /chat/conversations/{id}` + WS context에
  `conversation` 전달/echo. 기존 단일 스레드는 기동 시 1회 마이그레이션으로 첫 대화로
  승격(로그·세션 연속성 보존). `reset`의 의미는 "활성 대화 아카이브"로 축소 —
  UI는 [＋ 새 대화]/[🗑 삭제]/드롭다운 목록으로 대체. 동시 턴은 전역 1개 유지.
- **SDK 전용 루프 스레드**: SDK 턴은 서버 루프가 아니라 전용 서브프로세스 가능
  루프(`chat-sdk-loop`, win32=Proactor)에서 실행 — Windows `uvicorn --reload`가
  SelectorEventLoop(서브프로세스 미지원)를 쓰는 탓에 CLI 스폰이
  "Failed to start Claude Code: "로 죽던 결함의 구조적 수리
  (.scratch/ai-panel-conversations/issues/03, 실측 재현·검증).
- **draft 서버 미러**: draft 캔버스(브라우저 localStorage 단독)를 WorkspaceStore의
  `("draft","draft")` 단일 슬롯으로 미러 — 프론트가 draft 편집을 400ms 디바운스로
  `PUT /draft`(스키마 검증만·스냅샷 없음 — 자동저장이 회전을 오염시키지 않게),
  AI 도구 `read_workspace`/`write_workspace`가 draft 슬롯 허용(쓰기는 기존 계약대로
  **풀 검증+스냅샷+행동 카드**, `restore-snapshot`도 draft 허용). 도구 표면 6개 불변
  (시그니처·검증 확장만). AI draft 쓰기 알림은 채팅 행동 카드+캔버스 배지
  (자동 덮어쓰기 없음 — 미저장 편집 보호 유지), [새로고침]/[열기]가 `GET /draft` 적용.
  localStorage 오토세이브(위치 보존·복원)는 그대로 — 미러는 AI 가시성 채널.

## 개정 — 실행 이력 × Trade Monitor 통합 (2026-07-11)

사용자 UI 피드백("스펙 스냅샷 텍스트는 이해 어려움 / 재실행 시 Trade Monitor가 덮임 —
둘을 합치자")에 따라 개정한다 (.scratch/history-monitor-merge/).

- **RunRecord 확장**: `spec_edges`(플로우 시각화) + trade summary에 `daily_node_counts`
  (일별 노드 카운트 — sim_adapter가 이벤트와 병행해 결과 컬럼으로 승격). 구 스키마 라인 관용 유지.
- **통합 모달**: Trade Monitor(라이브 스트림)와 실행 이력이 한 모달(헤더 📈) — 목록의
  라이브 카드 + 과거 런 탭(메트릭/거래 전량/노드 카운트/**플로우** — 스펙 스냅샷을
  read-only 미니 캔버스로 렌더). 재실행으로 라이브 슬롯이 덮여도 런별 데이터는 이력에서 재열람.
- **불변**: 라이브 슬롯 영속·소유권 가드(trade-monitor-state, 캔버스 스코프화)와
  LLM read-time 투영(daily_node_counts도 strip)은 그대로.

## 개정 — 다중 사용자 (2026-08-18)

앱이 여러 사람이 쓰는 형태로 가면서([ADR 0012](0012-two-plane-multi-user-boundary.md))
본 ADR이 명문화한 **단일 사용자 전제**를 개정한다. 가드 3종(②④)·백테스트 실행=사용자·
새 노드=백로그 기안(⑤)은 **불변**이다.

- **"단일 세션 한계(1인 로컬 도구)" 함의 폐기 → 사용자별로 갈린다.** 대화 로그·SDK resume
  세션·스냅샷·실행 이력이 전부 `.cache/users/<user_id>/` 아래로 내려간다
  (`chat/{캔버스 키}/conversations/{conv_id}/` 구조는 사용자 안에서 그대로).
  턴 직렬화 `asyncio.Lock`도 `ChatSessionManager`가 사용자별이라 **한 사용자의 긴 턴이
  다른 사용자를 막지 않는다**. "동시 턴 전역 1개"는 이제 "**사용자당** 동시 턴 1개"다.
- **자격은 여전히 소유자 것 한 벌이다 — ①은 불변.** `CLAUDE_CODE_OAUTH_TOKEN`은 프로세스
  env 단일 슬롯이고 `.cache/chat/oauth_token.json`은 이관에서 제외돼 전역에 남는다.
  즉 **멤버의 대화도 소유자 구독으로 돌고 소유자 계정에 과금·집계된다.** Agent SDK가 호출
  단위로 자격을 받는지는 **미확인**이라(감사 §6) 사용자별 구독은 시도하지 않았다 —
  대신 그 사실을 UI가 고지한다. 토큰을 갈아 끼우거나 지우는 경로
  (`POST|DELETE /chat/claude-auth/token`)와 서버 데스크톱에 창을 띄우는
  `POST /chat/claude-auth/open-login`은 **소유자 전용**이다(멤버가 전원의 AI 패널을 죽일 수
  있어서다).
- **모델·턴 타임아웃은 개인 설정으로 갈렸다.** `chat_model`·`chat_turn_timeout_sec`은
  `.cache/users/<id>/settings.json`이고, 전역에 남는 것은 공유 자원 정책(`max_inflight`,
  소유자 전용)뿐이다. "한 사람이 바꾸면 전원에게 적용"되던 상태가 해소됐다.
- **AI가 보는 워크스페이스는 그 사용자의 것뿐이다.** `list_workspaces`·`read_workspace`·
  `write_workspace`·`restore-snapshot`이 요청 사용자의 스토어를 보므로 "AI에게 남의 캔버스가
  보인다"가 성립하지 않는다. ⑥의 `read_backtest_result`도 그 사용자의 `RunHistory`를 읽는다.
- **`create_dev_issue`만 공유로 남긴다.** 백로그(`.scratch/ai-panel-backlog/issues/`)는 제품
  데이터가 아니라 **저장소의 개발 산출물**이다. 사용자별로 쪼개면 저장소에 남지 않는 이슈가
  생긴다.

## 개정 — 연구실: `run_backtest` 도입 + `ai/*` 신설 (2026-08-22)

사용자 요청("대화로 워크플로우도 직접 만들고 백테스트하고 결과 공유하며 토론") 을 받아
개정한다. 설계: [연구실 설계](../superpowers/specs/2026-08-22-ai-lab-design.md).
**바로 위 "다중 사용자" 개정이 불변으로 못박은 "백테스트 실행=사용자"는 이 개정으로
철회(supersede)된다** — 나머지(가드 ②④·⑤ 새 노드=백로그 기안)는 그대로 유효하다.

- **실행 권한 = 자율 실행, 상한 없음.** 원래 2차 검토 대상으로 예고했던 "사용자 승인 버튼"과,
  설계 중 추가로 제안했던 "턴당 실행 3회 상한"을 **사용자가 둘 다 기각했다** — "유기적 흐름을
  끊는다"는 이유. 대신 §②의 도구 표면·감사 카드·`in_sample_repeat` 과최적화 경고로 받는다
  (아래 "AI 실행 방어 4겹" 참조). 상세는 [연구실 설계](../superpowers/specs/2026-08-22-ai-lab-design.md) §1.
- **AI 실행 방어 4겹.** `BacktestRunner`(`chat/backtest_runner.py`)가 사용자 실행과 **같은
  코드**(`Pipeline.run_with_progress` + `RunHistory.record`)를 태우되, ①`ai_run_violation_message`가
  spec을 먼저 판정 — 비-백테스트 모드는 **주체와 무관하게** 거부한다. 이 함수는
  `owner_only_violation_message`(§④, 소유자에겐 항상 `None`)를 재사용할 수 **없다** — 그대로
  태우면 AI가 대리하는 소유자 세션에서 모의계좌 주문이 통과하기 때문이다. 판정을 통과해도
  실행 `ExecutionContext`에 ②`trade_client=None` ③`ledger=None` ④`actor_is_owner=False`(trade
  노드 안의 마지막 방어선 — `nodes/library/trade.py`의 `is False` 체크, `None`은 소유자
  자동화로 통과시키므로 반드시 `False`여야 막힌다)를 준다.
  ①이 뚫려도 나머지 셋이 각각 독립으로 막는다.
- **`ai` 네임스페이스 신설 — 벽이 아니라 기본 자리.** `ALLOWED_NAMESPACES`가
  `{user, claude}` → `{user, claude, ai}`로 늘었다. `ai/*`는 AI가 스스로 시행착오를 쌓는
  기본 자리이지만, AI의 `user/*`·`draft` 직접 수정 권한(§③)은 **회수하지 않는다** — 설계
  검토 중 "회수" 제안이 나왔으나 사용자가 뒤집었다: 스냅샷·[되돌리기]로 이미 보호되는데
  격리까지 더하면 흐름만 끊긴다는 판단. 상수는 이제 `workspaces/store.py`의
  `ALLOWED_NAMESPACES` **단일 원천**이고 `chat/wskey.py`·`api/workspaces.py`가 함께
  import한다 — ADR 0007 쪽에도 같은 사실을 적는다.
- **신설 도구 4종** — `run_backtest`·`list_runs`·`compare_runs`·`read_verified_findings`.
  표면이 6→10개로 늘었을 뿐 가드의 성격(고정 개수 테스트·autotrade/settings 부재)은
  그대로다. 상세는 위 §②.
- **실질적 상한은 턴 타임아웃 하나로 수렴한다.** 실행 횟수 상한이 없으므로, 한 턴 안에서
  AI가 백테스트를 몇 번이든 돌릴 수 있다. 실제 경계는 `chat_turn_timeout_sec`(기본 600초) —
  초과 시 턴이 취소되지만 **그때까지 실행된 결과는 `RunHistory`에 남는다**. 타임아웃 안내
  문구(`agent.py`의 `timeout_message`)가 "그때까지 N회 실행했고 결과는 실험 목록에 있습니다"를
  명시해, 턴이 끊겨도 결과가 사라지지 않았음을 사용자가 알 수 있게 한다.
- **새 탭 "연구실"이 생겼다.** 조종석·캔버스에 이은 세 번째 탭 — 왼쪽 대화, 오른쪽은
  대화를 따라다니는 읽기 전용 그래프 + 결과(지표/진단/실험 목록). `ChatPanel`은 앱 안에
  **정확히 한 번만 마운트**되고 캔버스 탭 도크와 연구실 탭 사이를 React portal로 오간다 —
  언마운트하면 `/ws/chat` 소켓이 끊겨 진행 중인 턴이 죽기 때문이다. 대화 스레드는 캔버스
  탭과 같은 캔버스 키 스레드를 공유한다(2026-06-12 캔버스 스코프화 규약 그대로).

## 개정 — 노드 빌드 파이프라인 (2026-08-25)

⑤("새 노드 = 백로그 기안만")를 [ADR 0015](0015-ai-node-build-pipeline.md)가 개정한다 —
채팅 에이전트가 대화 안에서 코드를 만들 수 없다는 사실은 불변이되(도구 표면 가드 ② 유지),
`request_node_build`(12번째 도구)로 **사용자 승인 → 헤드리스 개발 에이전트 파견 → 게이트
(테스트·diff 경계) 통과 시 master 자동 머지** 경로가 열렸다. 실패 시 백로그 기안으로
복귀하므로 ⑤의 정비공 경로는 폴백으로 살아 있다.
