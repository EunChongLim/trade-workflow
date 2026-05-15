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

## 환경 변수 (선택)

외국인/기관 순매수, 수급 점수 노드는 KRX 회원 인증이 필요한 endpoint를 호출합니다.
사용하려면 KRX 계정([data.krx.co.kr](https://data.krx.co.kr) 회원 가입) 후 환경변수
설정 — 설정 안 해도 다른 노드는 정상 동작합니다.

```bash
# PowerShell
$env:KRX_ID = "..."; $env:KRX_PW = "..."
uv run uvicorn swing_trader.main:app --reload --port 8000

# bash
KRX_ID=... KRX_PW=... uv run uvicorn swing_trader.main:app --reload --port 8000
```

환경변수 없이 외국인/기관 노드를 실행하면 안내 메시지가 결과 패널에 표시됩니다.
