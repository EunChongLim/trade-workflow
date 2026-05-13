# MVP 0 / 작업 단위 1 — 프로젝트 골격 설정 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** swing-trader의 백엔드(FastAPI)와 프론트엔드(Vite + React + TS) 골격을 만들고, 풀스택 통신(프론트 → 백엔드 `/health`)이 한 번 성공하는 것을 확인한다.

**Architecture:** Flat 분리 디렉토리(`backend/`, `frontend/`, `docs/`). 백엔드는 uv로 관리, 프론트는 pnpm + Vite. 루트에 `concurrently` 기반 dev orchestrator를 두어 cross-platform으로 두 서버를 한 번에 띄운다.

**Tech Stack:** Python 3.12 + uv + FastAPI + uvicorn + pandas / Node 20+ + pnpm + Vite + React 18 + TypeScript / concurrently

**Spec:** [2026-05-13-mvp0-task1-project-skeleton-design.md](../specs/2026-05-13-mvp0-task1-project-skeleton-design.md)

---

## 사전 준비 (시작 전 1회 확인)

- 작업 디렉토리: `C:\Users\ecLim\Desktop\ToyProject\swing-trader` (이미 git 초기화됨)
- 필요 도구 (PATH에 있어야 함):
  - `uv` — `uv --version` 으로 확인. 없으면 `winget install --id=astral-sh.uv` 또는 [공식 설치 가이드](https://docs.astral.sh/uv/) 참조.
  - `node` (>=20) — `node --version`
  - `pnpm` — Node 20+ 의 corepack으로 활성화: `corepack enable && corepack prepare pnpm@latest --activate`
  - `git` — `git --version`
- Windows의 경우 PowerShell 스크립트 실행 정책이 막혀 있을 수 있음. `pnpm` 실행 시 막히면 관리자 PowerShell에서 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

준비가 안 되어 있으면 진행을 멈추고 사용자에게 알릴 것.

---

## Task 1 — 루트 메타 파일 + 첫 commit

기존 디자인 문서들(CONTEXT.md, docs/) + 새 메타 파일을 첫 commit으로 묶어 추적 시작.

**Files:**
- Create: `.gitignore`
- Create: `README.md`

- [ ] **Step 1: `.gitignore` 작성**

파일 경로: `C:\Users\ecLim\Desktop\ToyProject\swing-trader\.gitignore`

```
# Python
__pycache__/
*.py[cod]
*.egg-info/
.venv/
.pytest_cache/
.ruff_cache/

# uv
.python-version

# Node
node_modules/
dist/
*.tsbuildinfo
.pnpm-store/

# IDE
.vscode/
.idea/

# OS
.DS_Store
Thumbs.db

# Logs
*.log
```

- [ ] **Step 2: 루트 `README.md` 작성**

파일 경로: `C:\Users\ecLim\Desktop\ToyProject\swing-trader\README.md`

~~~markdown
# swing-trader

AlphaForge에 영감을 받은 한국 주식 시장 대상 1인용 시각 매매 분석 도구. 사용자가 노드 조합으로 본인만의 매매 분석/기법을 직접 정의할 수 있는 메타 빌더.

도메인 모델, 아키텍처 결정, 구현 계획은 [CONTEXT.md](CONTEXT.md) 와 [docs/](docs/) 를 참조한다.

## 빠른 시작

전제: `uv`, `node` (>=20), `pnpm`, `git` 이 설치되어 있을 것.

```bash
# 1) 의존성 설치 (최초 1회)
pnpm install
cd backend && uv sync && cd ..

# 2) 개발 서버 동시 기동
pnpm dev
```

브라우저로 http://localhost:5173 접속.

## 구조

- `backend/` — FastAPI + 노드 시스템 (Python, uv 관리)
- `frontend/` — Vite + React + TypeScript (pnpm 관리)
- `docs/` — 도메인/디자인/구현 문서
- `package.json` — 루트 dev orchestrator (concurrently)
~~~

(outer fence는 `~~~` 이므로 내부 백틱 3개는 그대로 README에 들어간다.)

- [ ] **Step 3: 첫 commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add .gitignore README.md CONTEXT.md docs/
git commit -m "chore: initial commit — context, ADRs, plan, gitignore"
```

Expected: 1 commit 생성. `git log --oneline` 으로 확인.

---

## Task 2 — 백엔드 스캐폴드 (디렉토리/메타파일)

uv 프로젝트와 패키지 구조만 만든다. 코드 없음.

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/.python-version`
- Create: `backend/src/swing_trader/__init__.py`
- Create: `backend/tests/__init__.py`
- Create: `backend/README.md`

- [ ] **Step 1: `backend/pyproject.toml` 작성**

```toml
[project]
name = "swing-trader-backend"
version = "0.0.0"
description = "swing-trader 백엔드 — 노드 시스템 및 FastAPI 서버"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "pandas>=2.2",
]

[dependency-groups]
dev = [
    "pytest>=8.0",
    "httpx>=0.27",
    "ruff>=0.6",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/swing_trader"]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]

[tool.ruff]
line-length = 100
target-version = "py312"
```

- [ ] **Step 2: `backend/.python-version` 작성**

```
3.12
```

- [ ] **Step 3: 패키지 디렉토리 + `__init__.py` 2개 생성**

```bash
mkdir -p backend/src/swing_trader backend/tests
```

빈 파일 생성:
- `backend/src/swing_trader/__init__.py` — 내용 빈 파일
- `backend/tests/__init__.py` — 내용 빈 파일

- [ ] **Step 4: `backend/README.md` 작성**

~~~markdown
# swing-trader backend

FastAPI 기반 백엔드. 노드 시스템 실행 엔진과 HTTP API를 제공한다.

## 자주 쓰는 명령

```bash
# 의존성 동기화 (가상환경 자동 생성/관리)
uv sync

# 테스트
uv run pytest

# 개발 서버 (포트 8000)
uv run uvicorn swing_trader.main:app --reload --port 8000

# 린트
uv run ruff check .
uv run ruff format .
```

## 구조

- `src/swing_trader/` — 패키지 소스
  - `main.py` — FastAPI 진입점
- `tests/` — pytest 테스트
- `pyproject.toml` — uv 의존성 명세
~~~

(outer fence는 `~~~`, 내부 백틱 3개는 그대로 README에 들어간다.)

- [ ] **Step 5: 의존성 동기화 (실패 가능성 검증)**

```bash
cd backend && uv sync
```

Expected: `.venv/` 디렉토리 생성, `uv.lock` 생성, "Installed N packages" 출력. 실패 시 uv 설치 상태/Python 3.12 가용 여부 확인.

- [ ] **Step 6: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/pyproject.toml backend/.python-version backend/README.md \
        backend/src/swing_trader/__init__.py backend/tests/__init__.py \
        backend/uv.lock
git commit -m "chore(backend): scaffold uv project and package structure"
```

Expected: commit 성공. `.venv/` 는 .gitignore로 제외됨.

---

## Task 3 — 백엔드 헬스체크 엔드포인트 (TDD)

테스트 먼저 → 실패 확인 → 구현 → 통과 확인.

**Files:**
- Create: `backend/tests/test_health.py`
- Create: `backend/src/swing_trader/main.py`

- [ ] **Step 1: 실패하는 테스트 작성**

파일: `backend/tests/test_health.py`

```python
from fastapi.testclient import TestClient

from swing_trader.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: 테스트 실행 → 실패 확인**

```bash
cd backend && uv run pytest tests/test_health.py -v
```

Expected: `ModuleNotFoundError: No module named 'swing_trader.main'` 또는 ImportError. 즉 collect 단계에서 실패.

- [ ] **Step 3: 최소 구현 작성**

파일: `backend/src/swing_trader/main.py`

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="swing-trader")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```

- [ ] **Step 4: 테스트 재실행 → 통과 확인**

```bash
cd backend && uv run pytest tests/test_health.py -v
```

Expected: `test_health_returns_ok PASSED`, 1 passed.

- [ ] **Step 5: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/main.py backend/tests/test_health.py
git commit -m "feat(backend): add /health endpoint with CORS for Vite dev server"
```

---

## Task 4 — 백엔드 단독 검증 (디자인 스펙 시나리오 A)

서버를 실제로 띄워서 정상 응답하는지 수동 확인.

- [ ] **Step 1: uvicorn 기동 (백그라운드)**

```bash
cd backend && uv run uvicorn swing_trader.main:app --port 8000
```

(Bash 도구 사용 시 `run_in_background: true`로 실행. PowerShell 도구로는 별도 창에서 실행.)

Expected: 로그에 `Uvicorn running on http://127.0.0.1:8000`.

- [ ] **Step 2: 헬스체크 호출**

별도 셸에서:

```bash
curl -s http://localhost:8000/health
```

PowerShell이라면:

```powershell
Invoke-RestMethod http://localhost:8000/health
```

Expected: `{"status":"ok"}` (또는 PowerShell의 경우 `status : ok` 형태로 표시).

- [ ] **Step 3: 서버 종료**

백그라운드 프로세스를 KillShell 또는 Ctrl+C로 종료.

이 Task는 코드 변경이 없으므로 commit 불필요.

---

## Task 5 — 프론트엔드 Vite 템플릿 스캐폴드

`pnpm create vite . --template react-ts`로 생성한 다음 boilerplate 정리.

**Files (자동 생성):**
- `frontend/package.json`
- `frontend/tsconfig.json`, `frontend/tsconfig.node.json`
- `frontend/vite.config.ts`
- `frontend/index.html`
- `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/App.css`, `frontend/src/assets/react.svg`, `frontend/public/vite.svg`
- `frontend/.gitignore` (Vite가 생성)

- [ ] **Step 1: Vite 템플릿 생성**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
mkdir -p frontend
cd frontend && pnpm create vite . --template react-ts
```

Expected: 대화형 프롬프트 없이 파일 생성. 만약 디렉토리에 파일이 있어 prompt가 뜬다면 비어 있지 않음을 의미 — 점검.

- [ ] **Step 2: React 18로 다운그레이드 (필요한 경우)**

생성된 `frontend/package.json`을 열어 `react`/`react-dom`/`@types/react`/`@types/react-dom` 버전을 확인. 19로 적혀 있으면 18로 수정.

수정 후 예시(MAJOR.MINOR만 고정):
```json
{
  "dependencies": {
    "react": "^18.3.0",
    "react-dom": "^18.3.0"
  },
  "devDependencies": {
    "@types/react": "^18.3.0",
    "@types/react-dom": "^18.3.0"
  }
}
```

(다른 devDependency — `@vitejs/plugin-react`, `vite`, `typescript`, `eslint` 관련 — 은 템플릿 기본값 유지.)

- [ ] **Step 3: `frontend/package.json`의 `name` 필드 수정**

`"name": "frontend"` → `"name": "swing-trader-frontend"` 로 변경. `"private": true` 유지.

- [ ] **Step 4: 불필요 boilerplate 삭제**

```bash
rm frontend/src/App.css frontend/src/index.css \
   frontend/src/assets/react.svg frontend/public/vite.svg
```

(이미 없으면 무시. 디렉토리가 빈 경우 디렉토리도 정리할 수 있음 — 단 `public/`은 비어도 유지.)

- [ ] **Step 5: 의존성 설치**

```bash
cd frontend && pnpm install
```

Expected: `frontend/node_modules/` 생성, `frontend/pnpm-lock.yaml` 생성. 경고는 무시 가능.

- [ ] **Step 6: commit (App.tsx/main.tsx는 아직 boilerplate 상태)**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add frontend/
git commit -m "chore(frontend): scaffold Vite + React 18 + TypeScript template"
```

(`frontend/node_modules/`는 .gitignore로 제외됨. `frontend/pnpm-lock.yaml`은 추적됨.)

---

## Task 6 — 프론트엔드 헬스체크 화면 + Vite proxy

**Files:**
- Modify: `frontend/vite.config.ts`
- Replace: `frontend/src/App.tsx`
- Modify: `frontend/src/main.tsx` (CSS import 제거)

- [ ] **Step 1: `vite.config.ts` 작성**

기존 내용을 다음으로 교체:

```typescript
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
```

- [ ] **Step 2: `frontend/src/App.tsx` 교체**

기존 내용을 다음으로 교체:

```typescript
import { useEffect, useState } from "react";

type HealthStatus = "loading" | "ok" | "error";

export default function App() {
  const [status, setStatus] = useState<HealthStatus>("loading");
  const [detail, setDetail] = useState<string>("");

  useEffect(() => {
    fetch("/api/health")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((data) => {
        setStatus("ok");
        setDetail(JSON.stringify(data));
      })
      .catch((err) => {
        setStatus("error");
        setDetail(String(err));
      });
  }, []);

  return (
    <main style={{ fontFamily: "sans-serif", padding: 24 }}>
      <h1>swing-trader</h1>
      <p>
        백엔드 헬스체크: <strong>{status}</strong>
      </p>
      <pre>{detail}</pre>
    </main>
  );
}
```

- [ ] **Step 3: `frontend/src/main.tsx`에서 CSS import 제거**

기존 main.tsx에 `import "./index.css"` 같은 줄이 있으면 제거. 최종 형태(예시):

```typescript
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
```

(템플릿이 `App.tsx` 대신 `App` 또는 `./App.tsx` 로 import할 수 있음. 확장자 차이는 무관.)

- [ ] **Step 4: 프론트 단독 실행으로 컴파일 검증**

```bash
cd frontend && pnpm dev
```

(Bash 도구에서 `run_in_background: true`로 띄움.)

Expected: 로그에 `VITE v5.x ready in NNN ms`, `Local: http://localhost:5173/`. 컴파일 에러 없이 기동.

- 백엔드가 안 떠 있으므로 브라우저로 접속하면 화면에 `백엔드 헬스체크: error` 가 표시되는 것이 정상. (시나리오 B에서 ok 표시 검증.)

- 검증 후 종료.

- [ ] **Step 5: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add frontend/vite.config.ts frontend/src/App.tsx frontend/src/main.tsx
git commit -m "feat(frontend): wire health check page and /api proxy to backend"
```

---

## Task 7 — 루트 dev orchestrator (concurrently)

**Files:**
- Create: `package.json` (루트)
- Create: `pnpm-workspace.yaml`

- [ ] **Step 1: 루트 `package.json` 작성**

파일 경로: `C:\Users\ecLim\Desktop\ToyProject\swing-trader\package.json`

```json
{
  "name": "swing-trader",
  "private": true,
  "version": "0.0.0",
  "description": "swing-trader dev orchestrator (backend + frontend)",
  "scripts": {
    "dev": "concurrently -n backend,frontend -c blue,green \"pnpm run dev:backend\" \"pnpm run dev:frontend\"",
    "dev:backend": "cd backend && uv run uvicorn swing_trader.main:app --reload --port 8000",
    "dev:frontend": "cd frontend && pnpm dev"
  },
  "devDependencies": {
    "concurrently": "^9.0.0"
  }
}
```

- [ ] **Step 2: `pnpm-workspace.yaml` 작성**

파일 경로: `C:\Users\ecLim\Desktop\ToyProject\swing-trader\pnpm-workspace.yaml`

```yaml
packages:
  - "frontend"
```

- [ ] **Step 3: 루트에서 의존성 설치**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader && pnpm install
```

Expected: 루트 `node_modules/` + `pnpm-lock.yaml` 생성 (workspace 통합 lockfile). frontend의 lockfile은 통합되며 단일 lock으로 일원화.

만약 Task 5에서 만든 `frontend/pnpm-lock.yaml`이 충돌하면 삭제하고 재실행. workspace에서는 lockfile이 루트에 단일로 존재.

```bash
# 충돌 시
rm -f frontend/pnpm-lock.yaml
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader && pnpm install
```

- [ ] **Step 4: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add package.json pnpm-workspace.yaml pnpm-lock.yaml
# frontend/pnpm-lock.yaml 가 삭제됐다면 그것도 stage
git add -u frontend/pnpm-lock.yaml 2>/dev/null || true
git commit -m "chore(root): add dev orchestrator with concurrently and pnpm workspace"
```

---

## Task 8 — E2E 검증 (디자인 스펙 시나리오 B)

루트에서 한 번에 띄워서 풀스택 통신 확인.

- [ ] **Step 1: `pnpm dev` 실행**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader && pnpm dev
```

(Bash 도구에서 `run_in_background: true`로 실행.)

Expected:
- `[backend]` prefix로 `Uvicorn running on http://127.0.0.1:8000` 표시.
- `[frontend]` prefix로 `VITE v5.x ready ... Local: http://localhost:5173/` 표시.
- 두 prefix가 색깔(blue/green)로 구분.

- [ ] **Step 2: 백엔드 헬스체크 직접 호출 (sanity check)**

```bash
curl -s http://localhost:8000/health
```

Expected: `{"status":"ok"}`.

- [ ] **Step 3: 브라우저 접속 검증 (사용자 수동)**

사용자에게 안내:
> 브라우저로 http://localhost:5173 접속 → 페이지에 "백엔드 헬스체크: **ok**" 와 `{"status":"ok"}` 가 표시되는지 확인.

사용자 확인 결과를 받기 전까지는 다음 단계 진행하지 않음.

- [ ] **Step 4: 서버 종료**

KillShell로 background 프로세스 종료.

이 Task는 검증 전용이므로 commit 없음.

---

## Task 9 — implementation-plan.md 진행 상태 업데이트 + 마무리

**Files:**
- Modify: `docs/implementation-plan.md`

- [ ] **Step 1: "현재 진행 상태" 섹션 업데이트**

`docs/implementation-plan.md`의 다음 라인을 찾기:

```markdown
- [ ] **다음 작업: MVP 0 / 작업 단위 1 (프로젝트 골격 설정)**
```

다음으로 교체:

```markdown
- [x] MVP 0 / 작업 단위 1 (프로젝트 골격 설정)
- [ ] **다음 작업: MVP 0 / 작업 단위 2 (노드 시스템 핵심 추상화)**
```

- [ ] **Step 2: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add docs/implementation-plan.md
git commit -m "docs: mark MVP 0 task 1 (project skeleton) complete"
```

- [ ] **Step 3: 최종 git 로그 확인**

```bash
git log --oneline
```

Expected: 7개 이상의 commit (Task 1, 2, 3, 5, 6, 7, 9 — Task 4·8은 검증만).

---

## 완료 기준 재확인

본 plan을 끝까지 실행하면 다음이 모두 성립해야 한다:

1. `cd backend && uv run pytest` — 1 passed.
2. `cd /c/Users/ecLim/Desktop/ToyProject/swing-trader && pnpm dev` — 두 서버가 prefix로 구분되어 기동.
3. 브라우저 `http://localhost:5173` — "백엔드 헬스체크: ok" 표시.
4. `git log --oneline` — 작업 단위 1의 commit 7개+ 존재.
5. `docs/implementation-plan.md`의 "현재 진행 상태"가 작업 단위 2를 다음 작업으로 가리킴.

이 5개가 모두 만족되면 MVP 0 작업 단위 1 종료.

---

## 위험 및 회피

- **uv가 PATH에 없는 경우**: Task 2 Step 5에서 실패. 사용자에게 설치 안내 후 중단.
- **Node corepack 미활성화**: `pnpm` 명령이 인식 안 됨. `corepack enable` 안내.
- **포트 5173 또는 8000 사용 중**: 다른 프로세스가 점유 중일 수 있음. `netstat -ano | findstr :8000` 으로 확인 후 종료.
- **Windows PowerShell 실행 정책**: `pnpm` 첫 실행 시 막힐 수 있음. `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` 안내.
- **Vite 템플릿이 React 19 기본**: Task 5 Step 2의 다운그레이드 단계가 그래서 존재. 잊지 말 것.
- **`frontend/pnpm-lock.yaml`이 workspace lockfile과 충돌**: Task 7 Step 3의 fallback 명령으로 해결.
