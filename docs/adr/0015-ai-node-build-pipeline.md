# AI 노드 빌드 파이프라인 — 승인된 빌드 잡·worktree 격리·diff 경계

[ADR 0010](0010-in-app-ai-panel.md) ⑤가 못박은 "새 노드 = 백로그 기안만"을 개정한다.
실사례(2026-08-25, 뉴스 발굴 노드 부재로 대화가 멈춤)에서 사용자가 "AI 대화에서 만들 수
있어야 한다"를 확정했다 — 단, 설계 질문은 *가능하게 할 것인가*가 아니라 **개발 세션의
품질 게이트를 앱 안으로 어떻게 옮길 것인가**였다.

참조 스펙: [2026-08-25-ai-node-build-design.md](../superpowers/specs/2026-08-25-ai-node-build-design.md).

## 결정

### ① 코드 생성 주체 = 헤드리스 개발 에이전트 (채팅 에이전트 아님)

채팅 에이전트는 여전히 대화 안에서 코드를 만들 수 없다(도구 표면 불변 — ADR 0010 ②).
대신 12번째 도구 `request_node_build(title, requirement_md)`로 **빌드 승인 카드**를
띄울 수 있고, 사용자가 [승인]하면 서버가 **별도의 헤드리스 개발 에이전트**(`claude -p`,
내장 도구 전부 가용, OAuth 키 0원 — ADR 0009 패턴)를 git worktree에 파견한다.
검토했던 대안: 조건식(DSL) 노드(안전하나 데이터 소스형 커버 불가 — 후속 "빠른 경로"로
보류), 앱 내 자체 샌드박스(게이트 이중화 — 기각).

### ② 격리 = worktree, 신뢰 = 검증 3겹

빌더의 자제력(프롬프트 규약)은 가드가 아니다. 실제 가드:

1. **worktree 격리** — `nodebuild/<build_id>` 브랜치(베이스 master). 사용자 저장소
   상태·실행 중인 앱을 건드리지 않고, 실패 시 흔적 없이 폐기.
2. **diff 경계 검사** (`nodebuild/boundary.py`) — 머지 전에 커밋분+미커밋분 전량을
   기계 판정. 허용: `nodes/library/**`·`tests/**`·`data_sources/**` 신규,
   등록 파일(`__init__.py`)·테스트·`.scratch/**` 수정. 그 외(엔진·기존 노드·설정·
   프론트엔드·의존성) 전부 거부. **"대화 한 번으로 검증된 전략의 코드가 바뀌는" 사고를
   구조적으로 차단**한다.
3. **서버가 직접 돌리는 게이트** — pytest·ruff 전체 그린일 때만 master no-ff 머지.
   빌더의 "그린 확인했다" 주장은 판정에 쓰지 않는다.

### ③ 승인·실패·반영

- **승인 = owner 전용 REST** (`POST /node-builds/{id}/approve`, 게이트 2겹:
  `/node-builds`·`/system` 접두사 + `require_owner`). 도구 호출은 슬롯 생성까지 —
  주인공 원칙.
- **실패 = 1회 재시도 → 백로그 전환.** 실패 맥락(테스트 출력·경계 위반)을 프롬프트에
  담아 한 번만 재시도, 재실패 시 `write_backlog_issue`로 자동 기안(기존 정비공 경로로
  복귀). 토큰 낭비 상한.
- **반영 = [적용(재시작)] 카드.** 노드 레지스트리는 import 시점 등록이라 재시작 필요.
  `POST /system/restart`(self-exec) 후 프론트가 `/health` 회복을 기다렸다 새로고침.
  핫 리로드는 기각(상태 꼬임 대비 과투자). `uvicorn --reload`면 머지만으로 재로딩됨을
  응답(`auto_reload`)으로 알린다.
- **동시 빌드 1개**(단일 슬롯), 종결 이력은 JSONL(`node_builds.jsonl`) 영속.
- 자동매매 활성 스펙 불가침(ADR 0010 ④)·실운영 차단(ADR 0006)은 무관하게 유지 —
  새 노드가 생겨도 돈 걸린 스펙 배선은 사용자 몫.

## 구현

`backend/src/swing_trader/nodebuild/`(boundary·registry·worktree·gates·builder·job),
`api/node_builds.py`, `chat/tools.py::request_node_build`, 프론트 `NodeBuildCard`.
설정 노브: `node_build_model`·`node_build_timeout_sec`(기본 1800초).

## 함정 기록

- `git status --porcelain`은 통째로 untracked인 디렉토리를 `?? dir/`로 접는다 —
  `-uall` 없이는 경계 검사가 파일 경로 대신 디렉토리 문자열을 판정한다(실측 수리).
- 빌더가 커밋을 안 남기면 diff 경계는 통과해도 머지할 것이 없다 — 실패로 판정한다.
