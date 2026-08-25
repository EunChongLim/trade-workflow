# AI 패널 노드 빌드 잡 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AI 패널이 대화에서 새 노드를 요청받으면 — 사용자 승인 후 — 헤드리스 개발 에이전트를 worktree에 파견해 TDD로 구현하고, 게이트(테스트·diff 경계) 통과 시 master에 자동 머지, [적용(재시작)] 카드로 반영한다.

**Architecture:** 새 패키지 `backend/src/swing_trader/nodebuild/`에 순수 컴포넌트 5개(경계 검사기·레지스트리·worktree·게이트·빌더)를 두고, `job.py`가 background_runs.py 패턴(데몬 스레드+슬롯 레지스트리)으로 오케스트레이션한다. 채팅 도구 `request_node_build`(12번째)는 승인 카드 생성까지만 — 실행 트리거는 REST(owner 전용). 빌더는 ADR 0009의 `claude -p` CLI 패턴(runner 주입으로 테스트 격리).

**Tech Stack:** Python(FastAPI·subprocess git·claude CLI), React(ChatPanel 행동 카드), pytest·vitest.

**Spec:** `docs/superpowers/specs/2026-08-25-ai-node-build-design.md`

## Global Constraints

- 모든 도구·API 거부는 ValueError(서비스)/HTTPException(API) — 기존 관례.
- 채팅 도구 표면 테스트 `test_tool_surface_is_exactly_eleven`는 12개로 개명·갱신해야 한다 (가드 자체는 유지).
- 빌더·게이트 subprocess는 전부 주입 가능(runner 파라미터) — 실 claude/git/pytest 없이 TDD.
- git 조작 테스트는 tmp 실저장소로 한다(fake 아님) — worktree·머지·diff는 실동작이 계약.
- 동시 빌드 1개(1인 도구), 활성 스펙 가드 무관(빌드는 스펙을 건드리지 않음).
- 주석·docstring·에러 문구는 기존 코드처럼 한국어.
- 설정 키: `node_build_timeout_sec`(기본 1800), `node_build_model`(기본 `DEFAULT_CHAT_MODEL`).

---

### Task 1: diff 경계 검사기 (`nodebuild/boundary.py`)

**Files:**
- Create: `backend/src/swing_trader/nodebuild/__init__.py`
- Create: `backend/src/swing_trader/nodebuild/boundary.py`
- Test: `backend/tests/nodebuild/__init__.py`, `backend/tests/nodebuild/test_boundary.py`

**Interfaces:**
- Produces: `FileChange = tuple[str, str]` (status: `"A"|"M"|"D"|"R"`, repo 상대 posix 경로), `check_boundary(changes: list[FileChange]) -> list[str]` (위반 메시지 리스트, 빈 리스트=통과)

**허용 규칙 (스펙 §3.3):**
- 신규(A): `backend/src/swing_trader/nodes/library/**`, `backend/tests/**`, `backend/src/swing_trader/data_sources/**` (저장소의 데이터 어댑터 패키지는 `data/`가 아니라 `data_sources/`다 — 스펙 표기를 실경로로 정정), `.scratch/**`
- 수정(M): `backend/src/swing_trader/nodes/library/__init__.py`, `backend/src/swing_trader/data_sources/__init__.py`, `.scratch/**`, `backend/tests/**`
- 삭제(D)·개명(R): `.scratch/**` 외 전부 위반
- 그 외 전부 위반 — 메시지에 경로와 이유 포함

- [ ] **Step 1: 실패 테스트 작성** — 케이스 매트릭스: 신규 노드 파일 통과 / 신규 어댑터 통과 / rule_engine.py 수정 위반 / 기존 노드(filters.py) 수정 위반 / `library/__init__.py` 수정 통과 / 프론트엔드 파일 위반 / 삭제 위반 / `.scratch` 이슈 갱신 통과 / Windows 역슬래시 경로 정규화 통과.

```python
from swing_trader.nodebuild.boundary import check_boundary

def test_new_node_and_test_pass():
    assert check_boundary([
        ("A", "backend/src/swing_trader/nodes/library/news_score.py"),
        ("A", "backend/tests/nodes/library/test_news_score.py"),
        ("M", "backend/src/swing_trader/nodes/library/__init__.py"),
    ]) == []

def test_engine_modification_rejected():
    violations = check_boundary([("M", "backend/src/swing_trader/nodes/rule_engine.py")])
    assert len(violations) == 1 and "rule_engine.py" in violations[0]

def test_existing_node_modification_rejected():
    assert check_boundary([("M", "backend/src/swing_trader/nodes/library/filters.py")])

def test_deletion_rejected_everywhere_but_scratch():
    assert check_boundary([("D", "backend/src/swing_trader/nodes/library/filters.py")])
    assert check_boundary([("D", ".scratch/ai-panel-backlog/issues/03-x.md")]) == []

def test_backslash_paths_normalized():
    assert check_boundary([
        ("A", "backend\\src\\swing_trader\\nodes\\library\\news_score.py"),
    ]) == []
```

- [ ] **Step 2: 실패 확인** — `cd backend && python -m pytest tests/nodebuild/test_boundary.py -q` → ModuleNotFoundError
- [ ] **Step 3: 구현** — `fnmatch`/`PurePosixPath.match` 대신 명시 prefix 비교(단순·감사 용이). 경로는 `path.replace("\\", "/")` 정규화 후 판정.
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: Commit** — `feat(nodebuild): diff 경계 검사기 — 허용 경로 밖 변경 기계 검증`

### Task 2: 빌드 레지스트리 (`nodebuild/registry.py`)

**Files:**
- Create: `backend/src/swing_trader/nodebuild/registry.py`
- Test: `backend/tests/nodebuild/test_registry.py`

**Interfaces:**
- Produces: `NodeBuildRegistry(history_path: Path)`
  - `.request(title: str, requirement_md: str) -> dict` — 상태 `pending_approval`, `build_id`(uuid hex) 발급. 이미 pending/실행 중 슬롯이 있으면 ValueError.
  - `.approve(build_id) -> dict` / `.reject(build_id) -> dict` — pending_approval에서만. 불일치 시 ValueError.
  - `.set_stage(build_id, stage: str)` — `building|testing|retrying|merging` 진행 표기.
  - `.finish(build_id, *, status: str, error: str | None = None, commit: str | None = None, issue_path: str | None = None)` — `ready|failed` 종결, JSONL(history_path)에 append.
  - `.snapshot() -> dict | None` — 현재 슬롯(진행/최종) 상태. ActiveRunRegistry.snapshot 관례.
  - `.wait_until_finished(build_id, timeout) -> bool` — 테스트 동기화(done_event).
- 상태 기계: `pending_approval → (approved) building → testing → [retrying → building…] → merging → ready | failed`, `pending_approval → rejected`(종결·JSONL 기록).

- [ ] **Step 1: 실패 테스트 작성** — 요청→승인→stage 전이→finish(ready) / 거절 / 승인 전 finish 시도 ValueError / 동시 2번째 request 거부 / 종결 후 새 request 허용 / JSONL append 내용(제목·상태·commit) 검증 / snapshot shape.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — `threading.Lock` + 단일 슬롯 `_Build` dataclass(ActiveRunRegistry 본뜸: build_id, title, requirement_md, status, stage, error, commit, issue_path, requested_at/finished_at, done_event). JSONL은 finish/reject 시에만 append(진행 상태는 in-memory — 재시작=잊음, background_runs 철학 동일).
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: Commit** — `feat(nodebuild): 빌드 레지스트리 — 승인 상태기계 + 단일 슬롯 + JSONL 이력`

### Task 3: git worktree 어댑터 (`nodebuild/worktree.py`)

**Files:**
- Create: `backend/src/swing_trader/nodebuild/worktree.py`
- Test: `backend/tests/nodebuild/test_worktree.py`

**Interfaces:**
- Produces: `GitWorktree(repo_root: Path, build_id: str)`
  - `.create() -> Path` — `git worktree add <repo>/.nodebuild-worktrees/<build_id> -b nodebuild/<build_id> master` (베이스=master HEAD). 반환=worktree 경로.
  - `.changed_files() -> list[FileChange]` — `git -C <wt> diff --name-status master...HEAD` + 미커밋분 `git -C <wt> status --porcelain` 파싱(빌더가 커밋을 빼먹어도 경계 검사가 전량을 본다). 상태 문자는 boundary.FileChange 규약으로 변환.
  - `.has_commits() -> bool` — master 대비 커밋 존재 여부.
  - `.merge_to_master(message: str) -> str` — 본 저장소에서 `git merge --no-ff nodebuild/<id> -m <message>` 후 HEAD 해시 반환. 충돌 시 `git merge --abort` 후 RuntimeError.
  - `.cleanup()` — `git worktree remove --force` + `git branch -D`(머지 후엔 -d). 실패는 로그만(치명 아님).
- 모든 git 호출은 `subprocess.run([...], capture_output=True, text=True, encoding="utf-8")`, 비0 종료면 stderr 담아 RuntimeError.

- [ ] **Step 1: 실패 테스트 작성** — pytest tmp_path에 실 git repo 조성(`git init -b master` + 초기 커밋 + `user.name/email` 로컬 설정) 후: create가 worktree 디렉토리·브랜치 생성 / worktree에 파일 추가·커밋 → changed_files가 ("A", 상대경로) 반환 / 미커밋 변경도 잡힘 / merge_to_master 후 본 repo에 파일 존재+커밋 메시지 확인 / 본 repo에 같은 파일 충돌 조성 시 merge가 RuntimeError·abort로 원복 / cleanup 후 worktree 디렉토리 부재.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: Commit** — `feat(nodebuild): git worktree 어댑터 — 격리 브랜치·diff 수집·no-ff 머지`

### Task 4: 게이트 러너 + 빌더 어댑터 (`nodebuild/gates.py`, `nodebuild/builder.py`)

**Files:**
- Create: `backend/src/swing_trader/nodebuild/gates.py`
- Create: `backend/src/swing_trader/nodebuild/builder.py`
- Test: `backend/tests/nodebuild/test_gates.py`, `backend/tests/nodebuild/test_builder.py`

**Interfaces:**
- `gates.run_gates(worktree: Path, *, runner=None) -> tuple[bool, str]` — 순서대로 `python -m pytest -q`(cwd=`<wt>/backend`), `python -m ruff check src tests`(cwd=`<wt>/backend`). 첫 실패에서 중단, (False, 출력 꼬리 4000자). 전부 통과 (True, ""). runner 주입(기본 subprocess.run).
- `builder.ClaudeNodeBuilder(*, model: str, timeout_sec: float, runner=None)`
  - `.build(worktree: Path, requirement_md: str, retry_context: str | None) -> None` — `claude -p <프롬프트> --model <m> --dangerously-skip-permissions` subprocess를 **cwd=worktree**로 실행(내장 도구 전부 가용 — 이 격리가 worktree의 존재 이유). 비0 종료·타임아웃이면 RuntimeError(stderr 꼬리 포함).
  - `builder.build_prompt(requirement_md, retry_context) -> str` — 순수 함수로 분리(테스트 대상): 요구사항 + 규약(아래) + retry_context(재시도 시 이전 실패 출력).
- 빌더 프롬프트 규약(문구는 함수 안에 상수로): ① TDD — 테스트 먼저 ② `backend/src/swing_trader/nodes/library/` 기존 노드 패턴·`@register_node` 준수, `library/__init__.py`에 import 등록 ③ 허용 경로 명시(boundary와 동일 목록) — 그 밖은 절대 수정 금지 ④ 외부 API 키는 `.env`/환경변수 참조만(값 하드코딩 금지) ⑤ LLM 판단 노드는 ADR 0009 캐시 패턴 ⑥ 완료 전 `cd backend && python -m pytest -q` 그린 확인 ⑦ 컨벤셔널 커밋으로 커밋하고 종료.

- [ ] **Step 1: 실패 테스트 작성** — gates: fake runner가 (returncode, stdout) 시퀀스 반환 → pytest 실패 시 ruff 미실행·출력 포함 / 전부 0이면 (True, "") / 호출 argv·cwd 검증. builder: fake runner로 argv에 `-p`·`--model`·`--dangerously-skip-permissions` 포함, cwd=worktree 확인 / 비0 종료 RuntimeError / build_prompt에 요구사항·허용경로·retry_context 포함 여부.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: Commit** — `feat(nodebuild): 게이트 러너 + claude -p 빌더 어댑터 (runner 주입 격리)`

### Task 5: 빌드 잡 오케스트레이션 (`nodebuild/job.py`)

**Files:**
- Create: `backend/src/swing_trader/nodebuild/job.py`
- Test: `backend/tests/nodebuild/test_job.py`

**Interfaces:**
- Consumes: Task 1~4 전부.
- Produces: `start_build_job(registry, build_id, *, repo_root, builder, on_backlog: Callable[[str, str], dict], gates=run_gates, worktree_factory=GitWorktree) -> None` — 데몬 스레드 기동(background_runs._worker 패턴, BaseException 대비 finally 종결 보장).
- 스레드 내부 흐름: `set_stage(building)` → worktree.create → builder.build → `set_stage(testing)` → boundary(check_boundary(worktree.changed_files())) → gates → 실패 시 `set_stage(retrying)` 후 **1회만** retry_context 담아 builder.build부터 재수행 → 재실패 시 `on_backlog(title, requirement_md + 실패요약)` 호출(ChatToolService.create_dev_issue 배선)·`finish(status="failed", error=…, issue_path=…)` → 성공 시 `set_stage(merging)` → has_commits 확인(없으면 실패 처리) → merge_to_master → `finish(status="ready", commit=…)` → finally에서 cleanup + 미종결 시 강제 finish(error).

- [ ] **Step 1: 실패 테스트 작성** — tmp 실 git repo + fake builder(worktree에 실제 파일을 쓰고 커밋하는 콜러블) + fake gates로: 성공 경로(ready·master에 머지·cleanup) / 게이트 1차 실패→재시도 성공(builder 호출 2회·retry_context 전달) / 2차 실패→on_backlog 호출·failed·worktree 정리 / 경계 위반 파일 쓰는 fake builder→retry→failed / builder 예외→failed. 동기화는 `registry.wait_until_finished`.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: Commit** — `feat(nodebuild): 빌드 잡 오케스트레이션 — worktree→빌더→게이트→머지, 1회 재시도→백로그`

### Task 6: 채팅 도구 `request_node_build` (12번째)

**Files:**
- Modify: `backend/src/swing_trader/chat/tools.py` (TOOL_NAMES + 메서드, `node_builds` 생성자 주입)
- Modify: `backend/src/swing_trader/chat/agent.py` (MCP @tool 등록)
- Modify: `backend/src/swing_trader/chat/system_prompt.py` ("직접 코드를 만들 수 없다" → "간단 기안=create_dev_issue, 지금 필요한 노드=request_node_build(사용자 승인 필요)" 구분 안내)
- Modify: `backend/src/swing_trader/user_data.py` (UserStores에 `node_builds` 전달 — 전역 1개를 상위에서 주입)
- Test: `backend/tests/chat/` 기존 도구 표면 테스트 갱신(11→12) + `test_request_node_build.py`

**Interfaces:**
- Consumes: `NodeBuildRegistry.request`.
- Produces: `ChatToolService.request_node_build(title: str, requirement_md: str) -> dict` — registry.request 위임, 행동 이벤트 `{"kind": "node_build_requested", "build_id", "title"}` emit, 반환 `{…, "ok": True, "hint": "사용자가 채팅 카드에서 승인해야 빌드가 시작된다 — 결과를 지어내지 말고 기다려라"}`. 미배선(None) 시 ValueError. 이미 슬롯 점유 시 registry의 ValueError 전파.
- MCP description 요지: "새 노드를 개발 에이전트가 실제 구현하도록 **빌드를 요청**한다. 즉시 만들어지지 않는다 — 사용자가 승인 카드를 눌러야 시작되고 수 분 걸린다. 완료 여부는 사용자가 알려준다. 단순 아이디어 기록은 create_dev_issue를 쓰라."

- [ ] **Step 1: 실패 테스트 작성** — 표면 12개 고정(개명: `test_tool_surface_is_exactly_twelve`) / request_node_build가 registry에 pending 생성+action emit / 미배선 ValueError / title 공백 ValueError.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — tools.py 생성자에 `node_builds: NodeBuildRegistry | None = None`, agent.py `_build_mcp_server`에 @tool 추가, TOOL_NAMES에 `"request_node_build"`.
- [ ] **Step 4: 통과 확인** — chat 테스트 전체 `python -m pytest tests/chat -q`
- [ ] **Step 5: Commit** — `feat(chat): request_node_build 도구 — 노드 빌드 승인 요청 (12번째)`

### Task 7: REST API + 재시작 엔드포인트 + 배선

**Files:**
- Create: `backend/src/swing_trader/api/node_builds.py`
- Modify: `backend/src/swing_trader/dependencies.py` (`get_node_builds` — 전역 1개), `backend/src/swing_trader/main.py`(라우터 등록·레지스트리 생성: history_path=`<state_dir>/node_builds.jsonl`, repo_root는 scratch_root.parent 관례), `backend/src/swing_trader/settings.py`(DEFAULT_NODE_BUILD_TIMEOUT_SEC=1800, DEFAULT_NODE_BUILD_MODEL=DEFAULT_CHAT_MODEL)
- Test: `backend/tests/api/test_node_builds.py`

**Interfaces:**
- `GET /node-builds/active` — snapshot 또는 고정 EMPTY shape(active_runs.py 관례, 항상 200).
- `POST /node-builds/{build_id}/approve` — **owner 전용**(require_owner). registry.approve 후 `start_build_job` 기동(빌더는 settings에서 model·timeout 읽어 조립, on_backlog=owner ChatToolService.create_dev_issue 대신 **독립 함수**로 tools.py의 이슈 생성 로직 재사용 — 순환 의존 회피를 위해 create_dev_issue 본체를 `nodebuild/backlog.py` 헬퍼로 옮기지 말고, ChatToolService에서 이슈 파일 쓰기 부분을 모듈 함수 `chat/tools.py::write_backlog_issue(scratch_root, title, body) -> dict`로 추출해 양쪽이 호출). 404(모르는 id)/409(상태 불일치).
- `POST /node-builds/{build_id}/reject` — owner 전용, registry.reject.
- `POST /system/restart` — owner 전용. 응답 `{"ok": True}` 반환 후 0.5초 뒤 배경 스레드에서 `os.execv(sys.executable, [sys.executable, *sys.argv])`. Windows에서 execv 실패 시 로그 + 프로세스 유지(프론트가 폴링 실패로 "수동 재시작" 안내). **주의: 실행 전 실제 앱 기동 방식(uvicorn --reload 여부)을 README/serve.py에서 확인하고 --reload면 머지만으로 자동 반영됨을 응답에 표기**(`{"ok": True, "auto_reload": bool}` — serve 방식 감지: `os.environ.get("SWING_TRADER_RELOAD")` 같은 기존 신호가 없으면 sys.argv에 "--reload" 포함 여부로 판정).
- restart 스레드 기동 로직은 함수 주입(`restarter=os.execv`)으로 테스트 격리.

- [ ] **Step 1: 실패 테스트 작성** — TestClient로: active 고정 shape / request(서비스 경유)→approve가 잡 기동(fake builder 주입 지점: 테스트에서 registry에 직접 request 후 approve 핸들러의 job 시작을 monkeypatch로 캡처) / 비owner 403 / reject 후 approve 409 / restart가 restarter 호출 인자 검증.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `python -m pytest tests/api -q`
- [ ] **Step 5: Commit** — `feat(api): 노드 빌드 REST(approve·reject·active) + 재시작 엔드포인트`

### Task 8: 프론트엔드 — 승인·진행·완료 카드

**Files:**
- Modify: `frontend/src/ChatPanel.tsx` (ActionCard에 `node_build_requested` 분기 + NodeBuildCard 컴포넌트: 승인/거절 버튼 → REST, 승인 후 `GET /node-builds/active` 5초 폴링, stage 표기, ready면 [적용(재시작)] → `POST /system/restart` → `/health` 폴링 후 새로고침, failed면 사유+백로그 안내)
- Modify: `frontend/src/ChatPanel.module.css` (기존 actionCard 스타일 재사용 — 최소 추가)
- Test: `frontend/src/ChatPanel.nodebuild-card.test.tsx`

**Interfaces:**
- Consumes: Task 6 action `{kind:"node_build_requested", build_id, title}`, Task 7 REST 4종.

- [ ] **Step 1: 실패 테스트 작성** — 기존 `ChatPanel.backtest-card.test.tsx` 관례를 따라: action 수신 시 카드에 제목+[승인][거절] 렌더 / 승인 클릭 → POST approve 호출(fetch mock) / active가 `{status:"building", stage:"testing"}`이면 진행 문구 / `{status:"ready"}`면 [적용(재시작)] / `{status:"failed", error}`면 사유 렌더.
- [ ] **Step 2: 실패 확인** — `cd frontend && npx vitest run src/ChatPanel.nodebuild-card.test.tsx`
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — vitest 전체 + `npx tsc -b --force`
- [ ] **Step 5: Commit** — `feat(frontend): 노드 빌드 카드 — 승인·진행·적용(재시작)·실패`

### Task 9: 전체 게이트 + ADR

**Files:**
- Create: `docs/adr/0015-ai-node-build-pipeline.md` (ADR 0010의 "코드 생성 금지" 1행 개정 — 승인된 빌드 잡 경유 허용, 경계=diff 검사·게이트·활성 스펙 불가침 유지. ADR 0010에 개정 링크 추가)
- Modify: `docs/adr/0010-*.md` (개정 링크 1줄)

- [ ] **Step 1:** `cd backend && python -m pytest -q` 전체 그린
- [ ] **Step 2:** `python -m ruff check src tests` 그린
- [ ] **Step 3:** `cd frontend && npx vitest run` + `npx tsc -b --force` + `npm run lint` 그린
- [ ] **Step 4:** ADR 0015 작성 + 0010 링크
- [ ] **Step 5: Commit** — `docs(adr): 0015 AI 노드 빌드 파이프라인 — ADR 0010 개정`

### Task 10: 라이브 E2E — issues/03 뉴스 노드 완주

**절차** (보고된 정확한 경로 — feedback_verify_exact_reported_path):
- [ ] **Step 1:** 백엔드 기동(launch.json 경유), AI 패널에서 뉴스 발굴 노드 요청 대화 → AI가 `request_node_build` 호출 → 승인 카드 확인
- [ ] **Step 2:** [승인] 클릭 → 빌드 잡 완주 관찰(stage 전이) — 실 claude CLI·실 worktree·실 게이트
- [ ] **Step 3:** ready 카드 → [적용(재시작)] → 카탈로그에 새 노드 확인 → AI에게 뉴스 단타 워크플로우 구성 요청 → 캔버스 확인
- [ ] **Step 4:** 실패 경로도 1회 검증(고의 불가능 요구로 백로그 전환 확인) — 선택이되 권장
- [ ] **Step 5:** issues/03 상태 갱신(resolved), 최종 커밋

## Self-Review 결과

- 스펙 커버리지: §3.1(Task 6)·§3.2(Task 4·7)·§3.3(Task 1)·§3.4(Task 7·8)·§3.5(Task 5)·§3.6(Task 2)·§4(각 태스크 테스트+Task 10) — 전부 매핑됨.
- 스펙의 `data/` 표기는 실저장소 경로 `data_sources/`로 정정(Task 1에 명시).
- 타입 일관성: FileChange는 Task 1이 정의, Task 3·5가 동일 규약 소비. build_id는 전 태스크 uuid hex 문자열.
