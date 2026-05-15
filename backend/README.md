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

## 환경 변수 (선택, `.env` 파일 권장)

외국인/기관 순매수, 수급 점수 노드는 KRX 회원 인증이 필요한 endpoint를 호출합니다.
사용하려면 KRX 계정([data.krx.co.kr](https://data.krx.co.kr) 회원 가입) 후
`backend/.env` 파일에 키를 채워 넣으세요. 백엔드 시동 시 자동 로드됩니다.

```bash
cp backend/.env.example backend/.env
# .env 파일을 열어 KRX_ID / KRX_PW 값 채우기
```

`.env`는 `.gitignore`에 포함되어 추적되지 않습니다 (커밋되는 건 `.env.example` 템플릿만).
셸 환경변수가 이미 설정돼 있으면 그쪽이 우선 (`override=False`). 미설정 시 다른
노드는 정상 동작하고 외국인/기관/수급 노드만 안내 에러를 던집니다.
