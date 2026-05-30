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

## 환경 변수 (`backend/.env`)

시장 데이터는 KIS Open API(한국투자증권)로 조회합니다 ([ADR 0004](../docs/adr/0004-kis-sole-data-source.md)).
`backend/.env`에 키를 채우면 백엔드 시동 시 자동 로드됩니다. 발급·설정 상세와
안전 원칙은 루트 [README의 "개인 설정"](../README.md#개인-설정-필수)을 참조하세요.

```bash
cp backend/.env.example backend/.env
# .env 파일을 열어 KIS 키를 채우기
```

- `KIS_DATA_APP_KEY` / `KIS_DATA_APP_SECRET` — 실전 데이터 키 (사실상 필수)
- `KIS_DATA_ENV` — 데이터 도메인, 기본 `live`
- `KIS_TRADE_APP_KEY` / `KIS_TRADE_APP_SECRET` / `KIS_TRADE_ACCOUNT` — 모의투자 (Phase 2 자동매매)
- `TELEGRAM_BOT_TOKEN` — 텔레그램 알림 노드 (선택)

`.env`는 `.gitignore`에 포함되어 추적되지 않습니다 (커밋되는 건 `.env.example` 템플릿만).
셸 환경변수가 이미 설정돼 있으면 그쪽이 우선입니다 (`override=False`). 미설정 시
해당 기능 노드만 안내 에러를 던지고 다른 노드는 정상 동작합니다.
