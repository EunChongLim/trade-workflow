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
