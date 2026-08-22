# Claude–Canvas 워크스페이스 동기화 (디자인-타임 협업 채널)

지금까지 swing-trader의 캔버스는 *사용자가* 노드를 드래그·연결해 짜는 단방향 도구다 — AI(이 도구의 협업 파트너인 Claude)가 PipelineSpec을 만들어내도 사용자가 그것을 *손으로* 다시 캔버스에 옮겨야 한다. 협업의 마지막 한 걸음(*시각적 동기화*)이 빠져 있다. 본 ADR은 그 걸음을 채우는 **디자인-타임 협업 채널**의 도메인 모델·저장소 모델·UI 정책·전송 채널 모델을 한 번에 박는다.

본 트랙은 4슬라이스로 나뉜 tracer-bullet 수직 슬라이스로 구현된다(슬라이스 1=백엔드 저장소 / 2=프론트 import / 3=실시간 푸시 / 4=가설 1·2번 첫 활용). 본 ADR은 그 모든 슬라이스가 공유하는 설계의 권위 출처다. 본 ADR이 **자동매매 활성 스펙**(`Trade.mode=실테스트`, [ADR 0005])과 직교한다는 점에 주의 — 워크스페이스는 *디자인-타임* 협업 단위이고 자동매매 활성 스펙은 *런타임* 실행 단위다. 두 추상화는 우연히 모두 "한 PipelineSpec을 영속화"하지만 의도·생명주기·정책이 다르며 본 트랙은 후자를 건드리지 않는다.

결정:

1. **워크스페이스 = PipelineSpec + 메타** 영속 추상화. `Workspace = {namespace, name, spec: PipelineSpec, label: str | None, description: str | None, created_at: datetime, updated_at: datetime}` — 한 워크스페이스가 정확히 한 PipelineSpec을 1:1로 담는다. `label`/`description`은 사용자/Claude가 선택적으로 채우고 *드롭다운 표시*·*Claude의 가설 설명 채널* 두 역할을 한다. `created_at`/`updated_at`은 정렬·캐시 무효화에 자동 부여.
2. **네임스페이스 평탄 2계층 + prefix 화이트리스트 가드**. 식별자는 `{namespace}/{name}`, `namespace ∈ {user, claude}` 화이트리스트. 다른 prefix는 422. 1인용 도구라 동시 멀티 Claude 세션은 *명명 규약*(예: `h1-2026-05-23`)으로 회피하며 코드 차원 격리는 두지 않는다. 미래 계층화 마이그레이션은 이름 prefix 추가만으로 역호환 깨지지 않는다.
3. **JSON 파일 트리 영속**. `.cache/workspaces/{namespace}/{name}.json`. atomic write(`.tmp → replace`), threading.Lock, 손상 회복(부재/JSON 디코드 실패는 빈 결과로 회복) — `SettingsStore`([backend/src/swing_trader/settings.py](../../backend/src/swing_trader/settings.py)) 패턴 그대로. LIST는 prefix 폴더 `scandir` + 각 파일 메타 추출.
4. **단방향 협업 — `claude/*`는 UI에서 read-only + 사본 강제**. 사용자가 `claude/h1`을 캔버스에 띄워 편집하려 하면 UI가 *"내 캔버스로 복제(`user/h1-from-claude`)"* 버튼만 제공한다. 백엔드 API는 PUT 자체를 거부하지 않는다(CLI/curl 사용자 자유, 1인용 신뢰 모델). 정책 강제는 *UI 차원에서만*. 이로써 `claude/*`의 의미 "Claude가 푸시한 진실"이 보존되고 슬라이스 3 실시간 푸시 충돌이 자연 회피된다.
5. **WebSocket 채널 분리 — 별도 `/ws/workspaces`**. 워크스페이스 갱신 이벤트는 *passive subscription* 채널로, 파이프라인 실행 `/ws/pipeline/run`(active interaction — 클라가 `cancel` 송신)과 라이프사이클·프로토콜·재연결 정책이 다르므로 분리. 구독은 `?prefix=claude` 등 단순 쿼리 필터. 동시 PUT은 `threading.Lock` 하에 *마지막 쓰기 승리*(낙관적 잠금 미도입 — 1인용에 가치 약함).

이렇게 결정한 이유:

1. **메타 포함이 슬라이스 2~3 표시·정렬에 필수**: 빈약 스키마(PipelineSpec만)로 시작하면 슬라이스 2 드롭다운에서 `claude/h1`만 떠 *이게 뭐였더라* 상태가 되고, 슬라이스 2~3에서 슬라이스 1을 다시 손봐야 한다(영속 파일 마이그레이션 비용). 한 번에 정직한 스키마. `description`은 *Claude가 사용자에게 가설을 설명*하는 채널이라 협업 채널의 핵심 가치다.
2. **평탄 2계층이 1인용 도구의 일반 use case에 충분**: 동시 멀티세션은 1인용 도구에서 코너 케이스이고 발생해도 *명명 규약*으로 충분히 회피된다. 평탄이 URL/저장/UI 모두 단순하고, 계층 3계층은 세션 ID 생명주기·만료·정리 정책의 [근거 약한 미래 투자](../../C:/Users/ecLim/.claude/projects/C--Users-ecLim-Desktop-ToyProject-swing-trader/memory/feedback_architecture_preference.md) 패턴 가깝다.
3. **JSON 파일 트리가 디버깅 우정 + 격리·회복성 면에서 최선**: 1인용 도구의 워크스페이스 ~수십 개 규모에 SQLite는 트랜잭션·인덱스 가치 약함이며 *근거 약한 미래 투자*. JSON 파일은 `cat`으로 손으로 열어볼 수 있고(Claude도 Read 도구로 점검 가능), 한 워크스페이스 손상이 다른 워크스페이스로 번지지 않는다. 단일 JSON은 settings 패턴이지만 그 손상 부재 위험을 워크스페이스로 확장하면 사고 비용이 너무 크다.
4. **단방향 채널이 협업 모델의 의미를 보존**: `claude/*`를 사용자가 자유 수정하면 *그 워크스페이스가 누구 의도인지* 불명해지고, Claude가 후속 PUT할 때 충돌 정책(누가 옳은가)이 복잡해진다. UI 차원의 read-only + 사본은 *Claude 푸시 = 항상 최신 진실* + *사용자 수정 = 자기 네임스페이스*라는 명료한 흐름을 만든다. 백엔드 가드를 *코드 차원 격리가 아닌 prefix 화이트리스트*로 한 이유는 1인용 신뢰 모델 — Claude도 같은 API 사용자라는 사실을 인정한다(외부 공격 방어가 아닌 *Claude의 실수* 방지).
5. **WS 채널 분리가 도메인 생명주기를 정직하게 표현**: 파이프라인 실행 이벤트는 `started → finished` 사이클에 close되고, 워크스페이스 구독은 *세션 내내 살아있는* passive subscription이다. 한 소켓에 섞으면 재연결·라우팅·예외 분기가 비대해지고 슬라이스 3 구현 비용이 커진다. 도메인별 WS 채널은 향후 다른 알림(예: 발굴 기록 DB 신규)에도 재사용 가능한 패턴이다.

거부한 대안:

- **PipelineSpec만 (빈약 스키마)**: 추후 필드 추가의 마이그레이션 비용 + 슬라이스 2~3에서 슬라이스 1 재손봄. Pydantic `extra=ignore`·default로 완화는 되지만 *0 비용은 아니다*. 한 번에 정직한 스키마가 작업 흐름상 깨끗.
- **결과 캐시까지 워크스페이스에 포함**: 백테스트 결과(거래내역·equity curve)는 입력보다 훨씬 큼. 입력/결과 결합은 캐시 무효화 정책을 복잡하게 만든다(spec 변경 시 결과만 invalidate 등). 워크스페이스(입력)와 결과 캐시(별 저장소)의 분리가 자연스럽다.
- **SQLite 단일 테이블** (`.cache/swing-trader.db`의 `workspaces` 테이블, 발굴 DB 동거): 트랜잭션·인덱스 가치 약함, 디버깅 우정 ↓(sqlite3 CLI 필요), 1인용 도구 규모에 과한 기계. *미래 트랜잭션 요구를 가정한* 근거 약한 미래 투자.
- **단일 JSON `.cache/workspaces.json`**: 한 워크스페이스 손상이 전체 손상이며 회복이 어렵다. 모든 PUT이 전체 파일 rewrite도 사고 시 데이터 분실 폭이 크다.
- **계층 3계층 네임스페이스** (`claude/sessions/<sid>/h1`): 세션 ID 생명주기·만료·정리 정책의 오버엔지니어링. 1인용 도구에 동시 멀티세션은 일반 use case가 아니다.
- **사용자가 `claude/*` 자유 PUT 허용**: 단방향 의미 해체. 슬라이스 3 실시간 푸시 충돌 정책이 *Last-Writer-Wins로는 부족*해지고 ETag 등 낙관적 잠금이 필요해짐 — 1인용 도구에 과한 기계.
- **명시 confirm 후 덮어쓰기**: 모달로 안전성은 늘지만 `claude/*` 의미가 흐려짐(수정된 워크스페이스가 Claude의 것인지 사용자의 것인지 불명).
- **기존 `/ws/pipeline/run` 확장**: 신규 URL 안 만들어도 되지만 두 도메인 생명주기가 한 소켓에 얽혀 재연결·라우팅 복잡, [api/pipeline.py](../../backend/src/swing_trader/api/pipeline.py)가 더 비대해진다.
- **인증·인가 도입**: 1인용 도구에 과한 기계. prefix 가드 + 신뢰 모델로 충분(외부 위협 모델 부재).

함의:

- **슬라이스 1** (`.scratch/claude-canvas-sync/issues/01-backend-workspaces-storage-api.md`): 백엔드 워크스페이스 저장소 API(`GET/PUT/LIST/DELETE /workspaces/{namespace}/{name}`), `WorkspaceStore`(SettingsStore 패턴 — atomic write/lock/회복), prefix 화이트리스트 가드, JSON 파일 트리 영속, TDD red→green. 본 ADR이 모든 fine-tune 결정의 권위.
- **슬라이스 2**: 프론트 헤더 네임스페이스 드롭다운(`user/...` vs `claude/...` 분리 표시) + 불러오기 버튼 + 캔버스 상태↔PipelineSpec 컨버터 연결. `claude/*` 워크스페이스는 *읽기 전용으로 렌더링*되고 *"내 캔버스로 복제(`user/<name>-from-claude`)"* 액션만 제공. 본 ADR의 결정 4번이 권위.
- **슬라이스 3**: 별도 `/ws/workspaces` WebSocket, prefix 구독 필터(`?prefix=claude`), 저장/삭제 이벤트 푸시. *사용자가 그 네임스페이스를 열어보고 있을 때만* 자동 갱신, 다른 네임스페이스 작업 중에는 토스트로만 알림(사용자 작업 보호). 본 ADR 결정 5번이 권위.
- **슬라이스 4**: 가설 1·2번(돌파 모멘텀 + 추세 전환·수급) PipelineSpec을 Claude 네임스페이스에 푸시 + 같은 기간·`max_positions`로 백테스트 실행 + 메트릭 매트릭스(총수익률/MDD/승률/샤프) 비교 — Claude–Canvas 협업의 *첫 실용 활용*.
- **CONTEXT.md** "워크스페이스 동기화 (Claude–Canvas 협업)" 절이 *워크스페이스*/*네임스페이스* 글로서리 entry. 본 ADR이 권위 출처(글로서리는 *무엇인가*를, ADR은 *왜 그렇게*를 담는다).
- **CLAUDE.md / 검증된 워크플로우**: 본 트랙은 [feedback_workflow_loop](../../C:/Users/ecLim/.claude/projects/C--Users-ecLim-Desktop-ToyProject-swing-trader/memory/feedback_workflow_loop.md)의 *triage → grill-with-docs (ADR 인라인) → tdd → 정직검증* 패턴 그대로 진행. 본 ADR 작성은 그 *grill-with-docs (ADR 인라인)* 단계의 산출물이다.
- **자동매매 활성 스펙과 직교**: 두 추상화 모두 한 PipelineSpec을 영속화하지만 *디자인-타임 협업 단위*(워크스페이스)와 *런타임 실행 단위*(자동매매 활성 스펙, [ADR 0005])는 의도·생명주기·정책이 다르다. 본 ADR은 후자를 건드리지 않는다(Phase 2 [ADR 0005]·[0006] 영역). 향후 활성 스펙이 워크스페이스를 *원본*으로 참조하는 통합은 별 ADR 영역.

---

**2026-06-11 개정 — 앱 내 AI 패널([ADR 0010](0010-in-app-ai-panel.md))에 한해 확장**: 앱 안에 내장된 AI 조수는 `user/*` 직접 수정을 허용하되 쓰기 전 자동 스냅샷·[되돌리기] 행동 카드로 보완한다. 외부 Claude Code 개발 세션의 단방향 모델(`claude/*` push / `user/*` 차단)은 기존 그대로 유지된다.

## 개정 — 2026-08-18: 거부한 대안 "인증·인가 도입" 철회 (다중 사용자 전환)

**상태**: 위 "거부한 대안"의 마지막 항목 *"인증·인가 도입: 1인용 도구에 과한 기계. prefix 가드 + 신뢰 모델로 충분(외부 위협 모델 부재)"* 를 **철회(supersede)**한다. 결정 1~5와 나머지 거부 대안은 그대로 유효하다. 새 경계의 권위 출처는 [ADR 0012](0012-two-plane-multi-user-boundary.md).

**그때는 왜 옳았나.** 이 판단은 *1인용*이라는 전제 위에 있었다. 사용자가 한 명이면 "Claude도 같은 API 사용자"라는 신뢰 모델이 성립하고, prefix 화이트리스트는 *외부 공격 방어*가 아니라 *Claude의 실수 방지*로 충분했다. 인증을 얹었다면 얻는 것 없이 로그인 화면만 늘었을 것이다. 전제가 유지되는 한 이 문단은 지금도 옳다.

**무엇이 바뀌었나.** 앱이 여러 사람이 쓰는 형태로 간다([PRD](../../.scratch/product-benchmark/PRD-multiuser.md)). 그 순간 "외부 위협 모델 부재"가 성립하지 않는다 — [감사](../../.scratch/product-benchmark/multiuser-audit.md) §1.4가 찾은 그대로, 인증 없는 `POST /chat/claude-auth/open-login`은 **서버 데스크톱에 콘솔 창을 띄우고**, `GET /run-history/{run_id}`는 워크스페이스 검증 없이 **런 전량을 반환**하며, 워크스페이스 broker WS는 **모든 접속자에게 모든 이벤트**를 보낸다. 이 셋은 1인용에서는 기능이었고 다인에서는 구멍이다.

**지금은 무엇이 걸렸나.** 라우터별 의존성이 아니라 **거부가 기본값인 순수 ASGI 게이트 하나**(`accounts/gate.py`)가 HTTP와 WebSocket을 같은 자리에서 판정한다. 공개 경로는 헬스체크·`/auth/state`·부트스트랩·로그인 5개뿐이고, 그 집합이 정확히 그 값인지 테스트가 단언한다. 새 라우트는 등록되는 즉시 잠긴다. 거래 평면(`/autotrade` 서브트리 등)은 그 위에 소유자 전용 층이 하나 더 있다.

**결정 2번(prefix 화이트리스트)은 폐기가 아니라 하강한다.** `namespace ∈ {user, claude, draft}`와 "1인용이라 코드 차원 격리는 두지 않는다"는 이제 **한 사용자 안에서** 유효하다. 저장 경로가 `.cache/workspaces/{ns}/{name}.json` → `.cache/users/<user_id>/workspaces/{ns}/{name}.json`로 한 계층 내려갔을 뿐, 네임스페이스의 의미(`claude/*` = Claude가 푸시한 진실)와 UI 단방향 정책은 그대로다. 결정 5번의 `/ws/workspaces` broker도 사용자별 인스턴스가 되어 "남의 upsert가 보이는" 문제가 함께 닫혔다.

**1인 사용자가 치르는 비용.** 정확히 두 번이다 — **부트스트랩 1회**(최초 소유자 계정 생성)와 **로그인 1회**(세션 기본 30일, 서버 재기동을 견딤). 그 대가로 기존 데이터는 소유자 디렉토리로 자동 이관되고(유실 0건, 멱등), 시장 데이터 캐시는 공유로 남아 KIS 호출이 늘지 않는다. 즉 혼자 쓰던 사람의 일상 동작은 달라지지 않는다. ⚠️ 단, 이관 대상은 **처음 부트스트랩한 계정**이다 — 소유자가 먼저 부트스트랩해야 한다.

## 개정 — 2026-08-22: `ai` 네임스페이스 신설 (연구실)

결정 2번(prefix 화이트리스트)에 `ai`를 더한다 — 근거: [연구실 설계](../superpowers/specs/2026-08-22-ai-lab-design.md), [ADR 0010 개정](0010-in-app-ai-panel.md#개정--연구실-run_backtest-도입--ai-신설-2026-08-22).

- **`namespace ∈ {user, claude, ai}`.** `ai`는 앱 내 AI의 실험실 — AI가 자기 시행착오를 쌓는
  **기본 자리**이지 벽이 아니다. 도입 이유는 사용자 캔버스를 오염시키지 않는 것이지, AI가
  `user/*`나 `draft`를 못 쓰게 막는 것이 아니다: AI는 이 확장 이후에도 `user/*` 직접 수정
  (위 2026-06-11 개정)과 `draft` 읽기·쓰기(2026-07-11 개정, ADR 0010 참조)를 그대로
  유지한다. `claude/*`의 단방향 read-only 의미(결정 4번)와 `ai/*`는 무관하다 — `ai/*`는
  앱 내 AI 자신이 주인인 네임스페이스라 애초에 "누구 의도인지 불명"해질 여지가 없다.
- **⚠️ 정정.** 바로 위 2026-08-18 절이 결정 2번을 `namespace ∈ {user, claude, draft}`로
  적었으나 이는 부정확하다 — `draft`는 두 세그먼트 네임스페이스(`{ns}/{name}`)의 멤버가
  아니라 그와 나란한 **예약 단일 키**(`chat/wskey.py`의 `DRAFT = "draft"`, `("draft","draft")`
  단일 슬롯으로 미러)다. `ALLOWED_NAMESPACES`가 실제로 판정하는 집합은 항상
  `{user, claude}`(당시) → `{user, claude, ai}`(지금) 이며 `draft`는 여기 속하지 않는다.
- **상수가 단일 원천이 됐다.** `ALLOWED_NAMESPACES`는 이제 `backend/src/swing_trader/workspaces/store.py`
  하나에서 정의되고, `chat/wskey.py`와 `api/workspaces.py`가 둘 다 그 객체를 import한다.
  예전엔 두 곳에 따로 선언돼 있어 한쪽만 고치면 "AI는 저장되는데 화면은 404"가 나는 종류의
  드리프트가 가능했다 — 이번 개정으로 그 클래스의 버그가 구조적으로 닫혔다.
