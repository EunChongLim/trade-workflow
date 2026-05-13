# MVP 0 / 작업 단위 1 — 프로젝트 골격 설정

- **날짜**: 2026-05-13
- **상태**: Approved
- **연관 문서**: [implementation-plan.md](../../implementation-plan.md) — MVP 0 § 작업 단위 1, [CONTEXT.md](../../../CONTEXT.md) — 기술 스택 결정 부분

## 목표

swing-trader 프로젝트의 백엔드/프론트엔드 골격과 개발 환경을 세팅한다. 골격은 다음 MVP 0 작업 단위(노드 시스템, 데이터 소스, FastAPI API, 노드 캔버스)들이 올라설 수 있는 최소 기반이어야 한다.

본 작업 단위 자체로는 비즈니스 기능이 없다. 풀스택 통신(프론트 → 백엔드 헬스체크)이 한 번 성공하는 것이 완료 기준.

## 확정된 기술 스택 결정

| 영역 | 선택 | 비고 |
|---|---|---|
| Python 환경/의존성 | uv | Astral 기반, pyproject.toml 표준 |
| Python 버전 | 3.12 | `.python-version`으로 고정 |
| Node 패키지 매니저 | pnpm | corepack 기반 |
| Node 버전 | 20 LTS 이상 | |
| 백엔드 프레임워크 | FastAPI + uvicorn | CONTEXT.md 결정 |
| 프론트 빌드 도구 | Vite | `react-ts` 템플릿 |
| 프론트 언어 | TypeScript | CONTEXT.md 결정 |
| 디렉토리 구조 | Flat 분리 | backend/, frontend/, docs/ 동등 위치 |
| 동시 실행 도구 | concurrently | cross-platform |

각 결정의 trade-off 논의 이력은 본 문서 작성 직전 brainstorming 세션 참조.

## 디렉토리 구조

```
swing-trader/
├── backend/
│   ├── pyproject.toml
│   ├── .python-version              # "3.12"
│   ├── src/
│   │   └── swing_trader/
│   │       ├── __init__.py
│   │       └── main.py              # FastAPI 앱 + GET /health
│   ├── tests/
│   │   ├── __init__.py
│   │   └── test_health.py
│   └── README.md                    # 백엔드 단독 실행/테스트 가이드
├── frontend/
│   ├── package.json
│   ├── tsconfig.json
│   ├── tsconfig.node.json
│   ├── vite.config.ts               # /api → localhost:8000 proxy
│   ├── index.html
│   ├── src/
│   │   ├── main.tsx
│   │   ├── App.tsx                  # 헬스체크 호출 + 결과 표시
│   │   └── vite-env.d.ts
│   └── README.md                    # 프론트 단독 실행 가이드
├── docs/                            # 기존 유지
│   ├── adr/
│   ├── implementation-plan.md
│   ├── node-catalog.md
│   └── superpowers/specs/           # 본 문서 포함
├── package.json                     # concurrently devDependency + dev 스크립트
├── pnpm-workspace.yaml              # frontend/만 등록
├── .gitignore
├── README.md                        # 루트 안내 (CONTEXT.md 링크)
└── CONTEXT.md                       # 기존 유지
```

### 경계 원칙

- `backend/`와 `frontend/`는 의존성 측면에서 완전히 독립. 공유 코드 패키지 도입은 MVP 1 이후 필요 시.
- 루트 `package.json`은 **dev orchestrator 전용**. 애플리케이션 의존성은 두지 않음.
- 본 작업 단위에서 만든 파일 외에는 아무것도 추가하지 않음 (YAGNI).

## 백엔드 골격 상세

### pyproject.toml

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

`pandas`는 MVP 0 노드 시스템에서 즉시 쓰이므로 골격 단계에서 포함. 다른 라이브러리(pykrx 등)는 해당 작업 단위에서 추가.

### main.py (FastAPI 진입점)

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

CORS는 개발 편의를 위해 Vite 기본 포트만 허용. 실제 호출은 Vite proxy를 거치므로 직접 호출되지 않지만 직접 접근 디버깅 편의용.

### tests/test_health.py

```python
from fastapi.testclient import TestClient
from swing_trader.main import app

client = TestClient(app)

def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

### 단독 실행 명령

- 의존성 동기화: `uv sync`
- 테스트: `uv run pytest`
- 서버 실행: `uv run uvicorn swing_trader.main:app --reload --port 8000`

## 프론트엔드 골격 상세

### 생성 방식

`frontend/` 디렉토리에서 Vite `react-ts` 템플릿 구조를 채택. `pnpm create vite . --template react-ts` 결과물을 기준으로, 다음만 수정:

1. `App.tsx`를 헬스체크 표시 컴포넌트로 교체.
2. `vite.config.ts`에 proxy 추가.
3. 불필요한 boilerplate(SVG/CSS 데모) 제거.

### package.json (핵심 부분)

```json
{
  "name": "swing-trader-frontend",
  "private": true,
  "version": "0.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "react": "^18.3.0",
    "react-dom": "^18.3.0"
  },
  "devDependencies": {
    "@types/react": "^18.3.0",
    "@types/react-dom": "^18.3.0",
    "@vitejs/plugin-react": "^4.3.0",
    "typescript": "^5.5.0",
    "vite": "^5.4.0"
  }
}
```

버전은 작성 시점 기준 안정 메이저. `pnpm install`이 잠금 파일을 생성.

### vite.config.ts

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

### App.tsx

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
      <p>백엔드 헬스체크: <strong>{status}</strong></p>
      <pre>{detail}</pre>
    </main>
  );
}
```

이 화면이 `ok`로 표시되면 풀스택 통신 검증 완료.

### 단독 실행

- 의존성 설치: `pnpm install`
- 개발 서버: `pnpm dev` (5173 포트)

## 동시 실행 메커니즘

### 루트 package.json

```json
{
  "name": "swing-trader",
  "private": true,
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

### pnpm-workspace.yaml

```yaml
packages:
  - "frontend"
```

루트는 dev orchestrator 전용이라 워크스페이스로 등록하지 않음. `frontend`만 등록하여 `pnpm install`을 루트에서 실행할 때 frontend 의존성도 함께 처리.

### 사용자 흐름

```
git clone (또는 이미 디렉토리에 있음)
↓
pnpm install                          # 루트 + frontend 의존성
cd backend && uv sync && cd ..        # 백엔드 의존성
↓
pnpm dev                              # 두 서버 동시 기동
↓
브라우저 localhost:5173 접속
```

Windows/Linux/macOS 모두 동일. `cd` 는 Node.js가 cross-platform 처리.

## .gitignore

```
# Python
__pycache__/
*.py[cod]
.venv/
.pytest_cache/
.ruff_cache/

# Node
node_modules/
dist/
*.tsbuildinfo

# uv
.python-version  # 의도적으로 추적할 수도 있으나 1인 토이프로젝트 단순화

# IDE
.vscode/
.idea/

# OS
.DS_Store
Thumbs.db
```

`.python-version`은 사용자가 결정 — 추적이 협업에 유리하지만 1인 프로젝트라 어느 쪽이든 무방. **기본은 추적하지 않음**(.gitignore에 포함).

## 완료 기준 (검증)

다음 두 시나리오를 모두 통과하면 작업 단위 1 완료:

### 시나리오 A — 백엔드 단독

1. `cd backend && uv sync` — 의존성 동기화 성공
2. `uv run pytest` — `test_health_returns_ok` 통과
3. `uv run uvicorn swing_trader.main:app --port 8000` 실행 후
4. `curl http://localhost:8000/health` → `{"status":"ok"}`

### 시나리오 B — 풀스택 통신

1. 루트에서 `pnpm install` 성공
2. `pnpm dev` 실행 — `[backend]`/`[frontend]` 로그가 함께 출력되며 양쪽 서버 정상 기동
3. 브라우저 `http://localhost:5173` 접속 → 페이지에 "백엔드 헬스체크: ok"와 `{"status":"ok"}` 텍스트 표시
4. 페이지 새로고침해도 동일

위 검증은 사용자가 수동으로 실행해서 결과를 확인한다. 자동화 E2E는 작업 단위 7에서 도입 검토.

## 후속 작업 단위와의 연결

- **작업 단위 2 (노드 시스템 핵심 추상화)**: `backend/src/swing_trader/` 아래 `nodes/` 모듈 추가. 현재 골격이 그대로 받아들임.
- **작업 단위 3 (데이터 소스)**: `backend/src/swing_trader/` 아래 `data_sources/` 모듈 추가. `pykrx` 의존성을 pyproject에 추가.
- **작업 단위 5 (FastAPI API)**: `main.py`에 `/nodes`, `/pipeline/run` 라우터 추가. CORS는 이미 설정됨.
- **작업 단위 6 (프론트 캔버스)**: `frontend/`에 React Flow 등 의존성 추가. Vite proxy로 `/api/*` 호출 가능.

## 의도적으로 제외한 것 (YAGNI)

- Docker / docker-compose — 로컬 1인 작업
- CI 파이프라인 — Phase 1 후반 또는 GitHub 공개 시점
- pre-commit hook (ruff/타입체크 자동화) — 흐름 끊김, 필요 시 후반
- 공유 타입 패키지 — Phase 1 후반에 OpenAPI 타입 생성 검토
- 환경 변수 관리 (.env, pydantic-settings) — 로컬만이라 불필요
- React Flow, axios, zustand 등 — 작업 단위 6에서 도입
- 데이터베이스 / 캐시 — MVP 2에서 도입
- 로깅 설정 — uvicorn 기본 로깅으로 충분

## 위험 및 메모

- **uv가 처음인 경우 학습 곡선**: 명령어가 pip/venv와 다름. 백엔드 README에 자주 쓰는 명령 4~5개 정리.
- **pnpm corepack 활성화 필요**: Node 20+ 에 corepack은 내장이나 명시적 활성화 필요할 수 있음. 루트 README에 `corepack enable` 안내.
- **Windows PowerShell 실행 정책**: `pnpm` 첫 실행 시 스크립트 실행 정책에 막힐 수 있음. 안내 문구 필요.
