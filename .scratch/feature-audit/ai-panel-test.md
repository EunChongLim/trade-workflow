# AI 패널 심층 테스트 — 실경로 검증 보고서

날짜: 2026-08-19 / 브랜치: `feat/product-level-upgrade` / 담당: 테스트 전용 세션(코드 미수정)

## 0. 무엇을 했나

지금까지의 리뷰는 **401 에러 UI가 뜨는가**까지만 봤다. 이 검증은 그 뒤 —
**실제 대화, 도구 6종, AI의 캔버스 수정, 스냅샷·되돌리기, 세션 resume** — 을 실행했다.

사용자의 Claude 자격은 여전히 만료다(아래 §D 실측). 그래서 `chat/session.py:38`
`AgentAdapter` Protocol(ADR 0009 격리 패턴)에 **fake 어댑터만** 물리고, 나머지는
전부 실물로 태웠다:

| 층 | 실물 | fake |
|---|---|---|
| `ChatToolService` 도구 6종 | ✅ 실 코드 | — |
| `WorkspaceStore`·`RunHistory`·`WorkspaceSnapshotStore` | ✅ 실 스토어(디스크) | — |
| `ChatSessionManager`(턴 락·이벤트·재동기화·대화 CRUD) | ✅ 실 코드 | — |
| `ClaudeAgentAdapter`(타임아웃·resume·옵션 조립) | ✅ 실 코드 | `_run_turn_on_sdk_loop`(SDK 호출)만 대체 |
| `api/chat.py` 전 라우트 + `/ws/chat` dual-pump | ✅ 실 라우트 | — |
| 인증 게이트·사용자별 스토어 레지스트리 | ✅ 실 코드(계정 2개 실제 로그인) | — |
| 프론트 `ChatPanel.tsx`·`chat.ts` | ✅ 실 번들(격리 vite) | — |
| Claude 모델 호출 | — | fake (자격 만료) |

검증 규모: **자동 체크 214건 (PASS 209 / FAIL 0 / INFO 5)** + 라이브 브라우저 스모크 12스텝.
저장소 자체 테스트도 재확인: `pytest tests/chat tests/api/test_chat_api.py` → **150 passed**,
`vitest src/chat.test.ts src/ChatPanel.auth.test.tsx src/chat-models.test.ts src/App.draft-restore.test.tsx` → **55 passed**.

### 격리 증거 (`backend/.cache/` 무접촉)

| 시점 | 파일 수 | SHA-256(경로+크기+mtime) |
|---|---|---|
| 검증 전 | 9961 | `47996ee6c5562b6876f5a9f94ce270f210d21a269663e88d40ab7135e31bd62d` |
| 검증 중간 | 9961 | `47996ee6…62d` (동일) |
| 검증 후 | 9961 | `47996ee6…62d` (동일) |

- 하네스는 전부 `SWING_TRADER_CACHE_DIR`을 스크래치로 돌리고 cwd도 스크래치.
- 라이브 인스턴스는 백엔드 :8099 / 프론트 :5199(전용 vite 설정, 스크래치)로 띄웠고 검증 후 종료.
- 실거래 금지 준수: 자동매매 스케줄러 미기동(`SWING_TRADER_SCHEDULER` 미설정), KIS 주문·잔고 호출 0, `mode=실테스트` 미실행.
- 사용자 Claude 자격 무변경: `claude logout`·`setup-token` 미실행. 실행한 CLI는 **읽기 전용 `claude auth status --json` 1회**뿐.
- 하네스는 스크래치에만 있고 저장소에 커밋하지 않았다. 저장소 소스 무수정.

> 참고: 검증 중 다른 세션의 서버가 :8000·:8100에서 돌고 있었고 일부 로그가 섞였다.
> 그쪽은 `backend/.cache/`를 건드리지 않았다(위 지문 동일로 확인).

---

## A. 도구 6종을 실데이터로 (49건: PASS 48 / INFO 1)

| # | 항목 | 결과 | 근거 |
|---|---|---|---|
| A0 | `TOOL_NAMES` 정확히 6종·전부 호출 가능 | **PASS** | read_node_catalog / list_workspaces / read_workspace / write_workspace / read_backtest_result / create_dev_issue |
| A1 | `read_node_catalog`가 43개 노드 전량 | **PASS** | 카탈로그 43 = 레지스트리 43, 타입 중복 0, `type/category/params_schema` 전부 존재 |
| A2 | `list_workspaces` 사용자 격리 | **PASS** | A는 `{user/alice_ws, claude/alice_alt}`만, B는 `{user/bob_ws}`만. 교집합 ∅. 디스크도 `cache/users/<id>/workspaces`로 분리 |
| A2d | 타 사용자 워크스페이스 `read_workspace` | **PASS(차단)** | `ValueError: 워크스페이스 user/alice_ws을 찾을 수 없다` |
| A3 | 없는 워크스페이스 / 허용외 namespace / 경로이탈 이름 / draft 슬롯 위반 / 공백 이름 | **PASS(전부 거부)** | 5종 모두 ValueError. `../../../etc/passwd` → 이름 형식 거부 |
| A4 | `write_workspace` 잘못된 스펙 거부 | **PASS** | 스키마 위반·미등록 노드 타입(`Unknown node type`)·필수 파라미터 누락·**순환 그래프**(`Cycle detected`) 전부 거부 |
| A4e~g | 네임스페이스 가드 | **PASS** | `system/` 거부, `user/../evil` 거부, `draft/notdraft` 거부. 거부 후 디스크 오염 0 |
| A4i~m | 정상 쓰기 | **PASS** | 신규=`created:true, snapshot_saved:false` / 덮어쓰기=`snapshot_saved:true` / 내용 실제 교체 / draft 미러 읽기·쓰기·목록 노출 |
| A5 | `_TRADE_ROW_CAP = 50` 투영 **실제 동작** | **PASS** | 거래 60건 런 → LLM에는 50건 + `trades_truncated:10`, `equity_curve`·`capital_curve`·`daily_node_counts` 스트립. **저장 원본은 60건 그대로**(사용자 이력 API용) |
| A5g~h | 잘못된 `run_index` / 기록 없는 캔버스 | **PASS** | 에러 대신 `no_run_for_workspace` + `global_latest` + `hint` 폴백 페이로드 |
| A5i~k | 잘못된 workspace 키·경로이탈·이력 전무 | **PASS** | 앞 둘은 ValueError, 이력 전무는 "백테스트를 실행해 달라고 안내하라" 에러 |
| A6 | `create_dev_issue` 기록 위치 | **PASS** | `<scratch_root>/ai-panel-backlog/issues/NN-slug.md`. 번호 자동 증가 |
| A6d | 경로 이탈 시도 | **PASS(차단)** | `"../../../../etc/passwd 침투"` → 슬러그화로 `03-etc-passwd-침투.md`, 디렉토리 밖 이탈 불가 |
| A6e~f | 빈 title 거부 / 300자 제목 | **PASS** | 빈 title ValueError, 긴 제목은 40자 컷 파일명 |
| A6g | 백로그가 사용자 간 **공유** | INFO | 설계 의도(개발 산출물). §6 우려 3 참조 |

## B. 세션 기계 (61건: PASS 60 / INFO 1)

| # | 항목 | 결과 | 근거 |
|---|---|---|---|
| B1 | 턴 락 — 동시 요청 시 두 번째 | **PASS(대기)** | 첫 턴 진행 중 두 번째는 이벤트 0·어댑터 호출 0. 순서 `one:text→one:done→two:text→two:done` 완전 직렬 |
| B2 | 취소(⏹) 중단이 실제로 되는가 | **PASS** | `aclose()` → 어댑터 제너레이터 정리(`cancelled=1`), **락 즉시 해제**, 다음 턴 정상 |
| B2e~f | 취소 후 상태 청결 | **PASS** | 중단 시점까지의 부분 응답(`부분1`) 영속, 사용자 메시지 유실 0 |
| B3 | `chat_turn_timeout_sec` 실제 적용 | **PASS** | 1초 설정 → 1.00초에 `응답 시간 초과(1초)` error |
| B3d | 설정 **핫 반영** | **PASS** | 2초로 변경 → 다음 턴 2.02초에 `(2초)` — 재기동 없이 반영 |
| B3e | 손편집 오타(`"10m"`) | **PASS(관용)** | 기본 600초로 폴백, 채팅 안 죽음 |
| B4 | resume — SDK `session_id` 보존 | **PASS** | `_build_options().resume == 저장된 session_id`, 새 대화는 `None` |
| B4b~c | **캔버스별·대화별 스레드 분리** | **PASS** | 같은 `conv1` id라도 `user/x`와 `claude/y`가 다른 세션 파일. 파일 경로 = `{dir_key}/conversations/{conv}/agent_session.json` |
| B4g | `reset`은 그 대화 세션만 삭제 | **PASS** | conv1 삭제 후 conv2 세션 생존 |
| B4h | 도구 6개만 가용 옵션 | **PASS** | `tools=[]`, `strict_mcp_config=True`, `setting_sources=[]`, `allowed_tools` 6개 |
| B5 | 대화 생성·선택·삭제·목록 | **PASS** | 생성 즉시 active / `updated_at desc` 정렬 / 제목=첫 사용자 메시지 / message_count 정확 |
| B5g~i | 캔버스 키 바인딩 | **PASS** | 캔버스별 스레드·히스토리 분리, 어댑터에 (캔버스, 대화) 전달 |
| B5m~n | 명시 `conversation` 라우팅 | **PASS** | 지정 대화로 라우팅 + 그 대화가 active로 승격 |
| B5o~r | 에러 경로 | **PASS** | 없는 대화·경로이탈 대화 id·잘못된 캔버스 키 → error 이벤트, **에러 후에도 락 해제** |
| B5s~u | 삭제 = 아카이브 이동 | **PASS** | 하드삭제 아님(`archive/{id}-{ts}`), 어댑터 세션 정리 호출 확인 |
| B5x | 대화 id 고유성 | **PASS** | 2000개 생성 전부 고유, 사전식 정렬 = 시간순 |
| B6 | `done` 후 히스토리 재동기화 | **PASS** | 조각 텍스트 합쳐 1건으로 영속(`본문 A\n본문 B`), action도 영속, 재조회 동일 |
| B6e~g | 401 원문 처리 | **PASS** | 원문 미노출·**미영속**, `auth_expired` 코드 실린 error 1건으로 대체(중복 삽입 없음) |
| B6h~i | 인증을 **주제로** 물었을 때 정상 답변 | **PASS(부분)** | `"401 에러가 뜨면 재로그인하세요…"`는 삼켜지지 않음. 단 §D1 한계 참조 |
| B6j~l | 어댑터 예외 | **PASS** | 채팅 error로 변환·락 해제, 인증성 예외는 `auth_expired` 코드 부착 |

**sticky 메시지**(최근 수리분)는 라이브 UI에서 직접 확인 — §라이브 스모크 8번.

## C. 캔버스 수정 + 되돌리기 (22건: PASS 21 / INFO 1)

| # | 항목 | 결과 | 근거 |
|---|---|---|---|
| C1 | 쓰기 **전에** 스냅샷이 찍히는가 | **PASS** | 스냅샷 파일 내용이 쓰기 이전 상태(`tickers=005930, label=v1`)이고 현재 캔버스는 새 상태. 코드 순서도 `snapshots.save` → `workspaces.put` |
| C1 | 신규 생성은 스냅샷 없음 | **PASS** | 백업 대상 아님(계약대로) |
| C2 | `/chat/restore-snapshot`으로 실제로 되돌아가는가 | **PASS** | 서비스 레벨·**HTTP 라우트**·**라이브 UI** 3중 확인 |
| C2b~e | 단계별 undo | **PASS** | 복원 후 pop, 반복 호출 = `v3→v2→v1` 역순, 소진 후 `False`/404 |
| C2f | 손상된 최신 스냅샷 | **PASS** | 깨진 파일 unlink 후 그 이전 스냅샷으로 복원 |
| C3 | 스냅샷 파일명 고유성 | **PASS** | 순차 800회 고유 800, **8스레드×100 동시 저장도 고유 800/800**(`ts+seq` 락) |
| C3d | `keep` 정책 | **PASS** | keep=5로 30회 저장 → 5개 유지 |
| C4 | **자동매매 활성 스펙 가드** | **PASS(구조적 차단)** | AI가 `user/`·`claude/`·`draft` 전부 덮어써도 `AutotradeStore.get_active_spec()` JSON 불변. `ChatToolService`는 settings·autotrade를 **import조차 하지 않음**(속성·import 목록 실측) |

## D. 인증 경로 (34건: PASS 32 / INFO 2)

| # | 항목 | 결과 | 근거 |
|---|---|---|---|
| D1 | 좁은 판정(`classify_auth_failure_text`)이 정상 답변을 오탐하는가 | **부분 PASS — §6 우려 1** | 후보 8문장 중 좁은 판정 오탐 3건, 느슨한 판정 오탐 6건. 분리가 오탐을 절반으로 줄인 건 사실이나 **0은 아니다** |
| D1e~g | 실제 401 원문 탐지 | **PASS** | `Failed to authenticate. API Error: 401 …`·`OAuth token has expired`·`Invalid bearer token` 전부 탐지, 대소문자 무관, 빈 입력 안전 |
| D2 | `claude auth status` 2단 구조 | **PASS** | `status()`는 `auth status --json` **1회만**, `claude -p` 미호출. `verify()`는 status + `claude -p` 2회 |
| D2i~j | 2단이 필요한 이유 실측 | **PASS(입증)** | 만료 토큰인데 status는 `connected:true` / verify가 "자격 증명 만료·무효"로 잡아냄. **이 머신의 실제 상태와 일치**(아래) |
| D2k~o | 예외 경로 | **PASS** | CLI 부재·타임아웃·JSON 파싱 실패·미로그인 전부 명확한 안내 문구 |
| D3 | 장기 토큰 | **PASS** | 빈/공백 토큰 거부, 저장 후 env 주입, **값은 API 응답에 미노출**, clear가 파일·env 동시 제거 |
| D4 | 로그인 창 | **PASS** | 화이트리스트 2종만 기동, 임의 mode 거부(shell 주입면 없음), 미지원 플랫폼은 RuntimeError + 웹 안내 |
| D5 | 미인증 상태에서 채팅 입력 차단 | **부분 PASS — §6 우려 2** | `authBlocked = logged_in === false`. **토큰 만료는 `logged_in:true`라 입력이 안 막힌다** — 설계상 감수(status가 만료를 못 잡음). 대신 401을 맞은 뒤 복구 카드가 뜬다(라이브 확인) |

**이 머신의 실측 자격 상태**(읽기 전용 1회):

```
{ "loggedIn": true, "authMethod": "claude.ai",
  "email": "dladmschd123@gmail.com", "subscriptionType": "max" }
```
→ `claude -p`는 401. 즉 **2단 구조가 없으면 "연결됨"으로 표시되는 상태**다.

## E. 격리 — 실 앱 라우트로 실측 (54건: PASS 53 / INFO 1)

소유자·멤버 계정 2개를 실제로 `bootstrap_owner`/`create_member`+`login`하고,
브라우저와 같은 세션 쿠키·Origin 헤더로 전 라우트를 태웠다.

| # | 항목 | 결과 | 근거 |
|---|---|---|---|
| E1 | `/ws/chat` 왕복 + **실제 도구 호출** | **PASS** | `read_node_catalog` → "노드 43종", `write_workspace` → `action{kind:workspace_written, created:true}` 이벤트가 클라이언트까지 도달, REST `/workspaces/user/aiws`에서도 보임 |
| E1e | 덮어쓰기 행동 카드 | **PASS** | `snapshot_saved:true` 전달 |
| E2 | `/chat/restore-snapshot` | **PASS** | 200 → 실제 되돌아감(AI v2→AI v1), 소진 후 404, 경로이탈·draft 슬롯 위반 422 |
| E3 | 대화 CRUD 라우트 | **PASS** | 목록·생성·선택·삭제 + 404/422 에러 코드 정확, `/chat/reset` 후 히스토리 비움 |
| E4 | **취소(⏹) over WS** | **PASS** | dual-pump가 0.22초에 중단(30스텝×0.1s 미완주), `cancelled` 프레임 수신, 락 해제, 다음 턴 정상, 부분 응답 보존 |
| E4g | 턴 밖 cancel·빈 메시지 | **PASS** | 무시하고 정상 진행 |
| E5 | 사용자 A의 대화가 B에게 보이는가 | **PASS(안 보임)** | 같은 캔버스 키 `user/shared`에서 오너=`['오너 비밀 메시지']`, 멤버=`['멤버 메시지']`. 대화 id 교집합 ∅ |
| E5d | **AI 도구가 다른 사용자 워크스페이스에 닿는가** | **PASS(못 닿음)** | 멤버 AI의 `read_workspace("user","ownersecret")` → "찾을 수 없다". `list_workspaces`에도 미노출. 동명으로 쓰면 자기 영역에만 생성 |
| E6 | 미인증 차단 | **PASS** | `/chat/history`·`/chat/conversations`·`/chat/restore-snapshot` 401, `/ws/chat` 핸드셰이크 거부 |
| E7 | 소유자 전용(프로세스 전역 자격) | **PASS** | 멤버는 token POST/DELETE·open-login 전부 **403**, 오너는 라우트 도달(미배선 503). status/verify는 멤버도 접근 |
| E8 | 어댑터 미배선 | **PASS** | 503 + WS 거절 |

## 라이브 UI 스모크 (격리 인스턴스, 실 프론트 번들)

| # | 스텝 | 결과 |
|---|---|---|
| 1 | 로그인 → 앱 로드 → AI 패널 표시(`💬 draft 캔버스`) | **PASS** |
| 2 | "노드 뭐 있어?" 전송 → WS 왕복 → "노드 라이브러리에 43종이 있습니다." | **PASS** |
| 3 | "저장:uiws" → 🛠 `user/uiws 생성됨` 행동 카드 + [열기] | **PASS** |
| 4 | "덮어:uiws" → 🛠 `수정됨` 카드 + **[되돌리기] 버튼 노출**(생성 카드에는 없음) | **PASS** |
| 5 | [되돌리기] 클릭 → `↩️ 되돌렸어요` + API 확인 시 spec이 이전 값으로 복귀 | **PASS** |
| 6 | 긴 턴 중 입력·전송 비활성 + `생각 중… ⏹ 중단` 노출 | **PASS** |
| 7 | [⏹ 중단] 클릭 → `⏹ 중단했어요`, 스트림 정지, 입력 재활성 | **PASS** |
| 8 | 401 경로 → **AuthRecoveryCard**("Claude 연결이 만료됐습니다 … [연결 복구]") 표시, 원문 미노출, **done 재동기화 후에도 카드 생존**(sticky 수리 확인) | **PASS** |
| 9 | [＋ 새 대화] → 메시지 초기화, 드롭다운에 2건 | **PASS** |
| 10 | 드롭다운으로 이전 대화 선택 → 그 대화 히스토리 복구 | **PASS** |
| 11 | 행동 카드 [열기] → 캔버스 전환 시 패널 헤더 `💬 user/uiws`로 바뀌고 **그 캔버스 전용 빈 스레드** | **PASS** |
| 12 | 새 캔버스에서 메시지 → 서버 히스토리가 `user/uiws`=1건, `draft`=5건으로 분리 | **PASS** |

정상 조작 중 콘솔 에러 0건(로그인 전 WS 핸드셰이크 거부 경고만 — 게이트 동작이며 `checkAuthAfterFailedHandshake`가 처리).

---

## 6. FAIL / 우려 목록

**하드 FAIL 0건.** 아래는 검증에서 드러난 실제 약점이다.

### 우려 1 (中) — 인증 텍스트 판정이 일부 정상 답변을 여전히 삼킨다
`classify_auth_failure_text`의 고정 문구를 **답변 본문에 그대로 인용하면** 그 답변이
통째로 폐기되고 일반 안내 카드로 대체된다. 실측 오탐 3/8:
- `"이 노드는 authentication_error 라는 문구를 로그에 남깁니다."`
- `"please run /login 이라는 안내가 나오면 로그인이 필요합니다."`
- `"invalid bearer token 이라는 메시지를 본 적 있으신가요?"`

느슨한 판정이면 6/8이 삼켜지므로 **분리 자체는 옳다**(오탐 절반). 다만 "오탐 없음"은 아니다.
주식 도구라는 도메인상 실제 발생 확률은 낮다. 폐기 대신 "이 답변은 인증 실패로 보입니다"
경고 첨부로 바꾸면 완전 해소.

### 우려 2 (中) — 만료 토큰에서는 입력 차단 게이트가 열려 있다
`authBlocked`는 `logged_in === false`일 때만 켜진다. **이 머신의 실제 상태(만료)에서는
입력이 막히지 않고**, 사용자는 메시지를 보낸 뒤에야 복구 카드를 본다. `status`가 만료를
못 잡는 CLI 제약 때문이고 코드 주석에도 명시돼 있으나, "미인증 시 입력 차단"은 **로그아웃
상태에만** 성립한다. 완전 해소하려면 `verify` 결과 캐시를 게이트에 반영해야 한다(비용 발생).

### 우려 3 (低) — 개발 백로그가 전 사용자 공유 쓰기 표면
`create_dev_issue`의 `scratch_root`는 사용자별로 갈리지 않는다(설계 의도: 개발 산출물).
결과적으로 **멤버 계정의 AI도 저장소 `.scratch/ai-panel-backlog/issues/`에 파일을 만든다.**
경로 이탈은 불가(슬러그화 확인)하고 내용은 마크다운뿐이라 위험은 낮지만, 다중 사용자에서
"누가 쓴 이슈인지" 추적할 수 없다. 파일에 작성자 기록을 남기는 정도로 충분.

### 우려 4 (低) — 이슈 번호가 99에서 멈춘다 (잠재 덮어쓰기)
`create_dev_issue`의 번호 산출 glob은 `[0-9][0-9]-*.md`라 **3자리 파일명을 못 본다.**
실측: 104회 기안 시 `98, 99, 100, 100, 100, 100, 100`. 슬러그가 달라 지금은 파일이
안 겹치지만, **99번 이후 같은 제목이 두 번 오면 조용히 덮어쓴다.** 현재 백로그는 2건이라
당장 문제는 아니다.

### 우려 5 (低) — 프론트 폴백 인증 판정이 느슨하다
`chat.ts`의 `authReconnectHint` 마커는 `"401"`·`"authentication"`을 포함해서,
인증과 무관한 백엔드 error 메시지에 `401`이 섞이면 "Claude 연결이 끊긴 것 같아요"로
오안내한다. 백엔드가 `code`를 싣는 지금은 폴백 경로라 노출 확률이 낮다.

### 우려 6 (低) — 프론트 컴포넌트 테스트 공백
`ChatPanel.auth.test.tsx`는 인증 경로만 덮는다. **대화 스트림·행동 카드·되돌리기 버튼·
⏹ 중단·대화 드롭다운에 대한 컴포넌트 테스트가 없다.** 이번엔 라이브 스모크로 전부
확인했지만 회귀를 잡아 줄 자동 테스트는 없는 상태다.

---

## 7. 재인증 후에만 확인 가능한 항목

fake 어댑터로는 **모델의 판단**을 대신할 수 없다. 아래는 `claude setup-token` 재연결 후
반드시 실측해야 한다.

| # | 항목 | 왜 지금 못 하나 |
|---|---|---|
| R1 | 실제 SDK 세션 기동(`ClaudeSDKClient`) 성공 여부 | `_run_turn_on_sdk_loop`를 대체했다 — 전용 SDK 루프 스레드(Proactor)·서브프로세스 spawn은 미검증 |
| R2 | **resume이 실제로 문맥을 이어받는가** | 세션 파일 저장·로드·`options.resume` 전달까지만 검증. "이전 대화를 실제로 기억하는가"는 모델 응답으로만 확인 가능 |
| R3 | 죽은 resume 자가 치유(포인터 무효화 후 1회 재시도) | 트랜스크립트 만료(~30일)를 인위적으로 만들 수 없음 |
| R4 | 모델이 도구 6개를 **적절히 선택**하는가 | 도구 실행 자체는 검증됨. 어떤 상황에 어떤 도구를 부르는지는 모델 판단 |
| R5 | MCP 서버 등록·`tools=[]`가 런타임에 내장 도구를 실제로 막는가 | 옵션 조립까지만 검증. Bash/Read/Write 차단의 런타임 실증은 세션 필요 |
| R6 | 시스템 프롬프트(`build_system_prompt`) 효과 | 문자열 생성은 확인 가능하나 행동 영향은 모델 필요 |
| R7 | `/chat/claude-auth/verify` 성공 경로(200 + `verified:true`) | 지금은 401만 나옴. fake runner로 성공 분기 로직은 검증 완료 |
| R8 | 실 턴에서의 타임아웃(600초 기본) | 배관은 검증(1초·2초). 실제 긴 모델 턴에서의 거동은 미검증 |
| R9 | 토큰 저장 후 SDK가 `CLAUDE_CODE_OAUTH_TOKEN`을 실제로 쓰는가 | env 주입까지만 확인 |
| R10 | 모델이 만든 spec의 품질(실행 가능한 파이프라인인가) | `write_workspace`의 검증은 확인. 모델이 통과하는 spec을 만드는지는 별개 |

---

## 8. 재현 방법

하네스는 스크래치에만 있다(저장소 미커밋):
`%TEMP%\claude\C--Users-ecLim-Desktop-ToyProject-swing-trader\<session>\scratchpad\harness\`

- `h_a_tools.py` — 도구 6종
- `h_b_session.py` — 세션 기계
- `h_c_snapshot.py` — 스냅샷·되돌리기·자동매매 가드
- `h_d_auth.py` — 인증
- `h_e_app.py` — 실 앱 라우트 + `/ws/chat` + 2사용자 격리
- `h_f_edge.py` — 경계(이슈 번호)
- `serve_fake.py` + `vite.fake.config.mjs` — 라이브 UI 스모크용 격리 인스턴스(:8099 / :5199)

실행: `PYTHONPATH=backend/src backend/.venv/Scripts/python.exe h_X.py` (각 스크립트가 cwd·캐시를 스크래치로 고정).
