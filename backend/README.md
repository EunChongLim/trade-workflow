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
