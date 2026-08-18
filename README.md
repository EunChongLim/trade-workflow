# swing-trader

![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)

> AlphaForge에 영감을 받은, 한국 주식 시장용 **노드 기반 시각 매매 분석 메타 도구**.

`swing-trader`는 **노드를 조립해 나만의 매매 분석 기법을 직접 정의**하고, 그것을 **과거 데이터로 백테스트**하는 1인용 로컬 웹 앱입니다. 특정 전략이 내장된 도구가 아니라, 사용자가 노드를 자유롭게 연결해 분석 파이프라인을 만드는 *메타 빌더*입니다.

> ℹ️ 이름의 "swing"은 라벨일 뿐 도메인 제약이 아닙니다. 스윙·단타·중장기 등 어떤 기법이든 노드 조합으로 표현할 수 있습니다.

<!-- TODO: 캔버스/대시보드 스크린샷 추가 (docs/assets/ 권장) -->

## 핵심 아이디어

- **모든 것이 노드** — 데이터 조회, 필터링, 점수화, 결합, 출력까지 매매 분석의 모든 단계가 노드입니다. n8n / AlphaForge 스타일 캔버스에서 드래그로 연결합니다.
- **DataFrame이 흐른다** — 각 노드는 `DataFrame in → DataFrame out`. 행 하나 = 종목 하나, 컬럼은 노드를 지날 때마다 동적으로 추가/감소합니다.
- **백테스트도 노드** — 별도 화면이 아니라, 입력 파이프라인을 과거 여러 시점으로 재실행하는 *메타 노드*입니다.
- **Look-ahead bias 방지** — 시점 t의 노드는 t 이전 데이터만 봅니다. 백테스트 정확도의 절대 원칙입니다.

## 빠른 시작

### 전제 조건

- [`uv`](https://docs.astral.sh/uv/) (Python 패키지 매니저), [`node`](https://nodejs.org) >= 20, [`pnpm`](https://pnpm.io), `git`
- **KIS Open API 계정** — 시장 데이터 소스. 아래 [개인 설정](#개인-설정-필수)에서 발급·설정 안내.

### 설치 및 실행

```bash
git clone https://github.com/EunChongLim/trade-workflow.git
cd trade-workflow

# 1) 의존성 설치 (최초 1회)
pnpm install
cd backend && uv sync && cd ..

# 2) 개인 설정 — KIS 키 채우기 (아래 "개인 설정" 참조)
cp backend/.env.example backend/.env
#   backend/.env 를 열어 발급받은 KIS 키를 채워 넣으세요.

# 3) 개발 서버 동시 기동 (백엔드 :8000 + 프론트 :5173)
pnpm dev
```

브라우저로 **http://localhost:5173** 접속.

### Windows: `run.ps1` 한 방에 실행 / 재실행

위 3단계를 대신 해 주는 실행 스크립트가 있습니다. **실행과 재실행이 같은 명령**입니다 —
이미 떠 있는 서버가 있으면 먼저 정리하고 새로 띄웁니다.

```powershell
.\run.ps1
```

탐색기에서 **`run.cmd` 더블클릭**해도 됩니다.

하는 일: 기존 :8000 / :5173 프로세스 정리(uvicorn 리로더·concurrently 같은 감싸는 부모까지)
→ `uv` / `node>=20` / `pnpm` 확인 → `backend/.env` 없으면 `.env.example` 에서 생성 →
의존성 미설치면 `pnpm install` · `uv sync` → 두 서버 기동 → 준비되면 브라우저 자동 오픈.

| 옵션 | 설명 |
|---|---|
| `.\run.ps1` | 실행 (또는 재실행). `Ctrl+C` 로 종료 |
| `.\run.ps1 -Stop` | 띄워둔 서버만 정리 |
| `.\run.ps1 -Only backend` | 백엔드만 (`frontend` 도 가능) |
| `.\run.ps1 -Install` | 의존성 강제 재설치 후 실행 |
| `.\run.ps1 -NoBrowser` | 브라우저 자동 오픈 끄기 |
| `.\run.ps1 -BackendPort 8001` | 포트 변경 (`-FrontendPort` 도 가능) |

> macOS/Linux 에서는 `pnpm dev` 를 그대로 쓰세요.

## 개인 설정 (필수)

이 도구의 모든 개인 설정은 **`backend/.env` 파일 하나**에 모입니다.
(프론트엔드는 별도 설정이 필요 없습니다 — Vite가 `/api` 요청을 백엔드로 프록시합니다.)

### 1. KIS Open API 키 발급

[한국투자증권 KIS Developers](https://apiportal.koreainvestment.com) 에 가입한 뒤:

- **실전 앱 등록** → `App Key` / `App Secret` 확인 → **데이터 조회용 (필수)**
- *(선택)* **모의투자 신청** → 모의 앱 등록 → 모의 `App Key` / `App Secret` + 계좌번호 → **Phase 2 자동매매용**

### 2. `backend/.env` 작성

`cp backend/.env.example backend/.env` 후 값을 채웁니다. 백엔드 시동 시 자동으로 로드됩니다.

| 변수 | 필수 | 설명 |
|------|:---:|------|
| `KIS_DATA_APP_KEY` | ✅ | **실전 데이터** App Key |
| `KIS_DATA_APP_SECRET` | ✅ | **실전 데이터** App Secret |
| `KIS_DATA_ENV` | | 데이터 도메인. 기본값 `live`(실전). 거의 바꿀 일 없음 |
| `KIS_TRADE_APP_KEY` | | **모의투자** App Key *(Phase 2 자동매매)* |
| `KIS_TRADE_APP_SECRET` | | **모의투자** App Secret *(Phase 2 자동매매)* |
| `KIS_TRADE_ACCOUNT` | | 모의 계좌번호. `계좌(8)-상품(2)` 형식 (예: `12345678-01`) |
| `TELEGRAM_BOT_TOKEN` | | 텔레그램 알림 노드용 봇 토큰 (`@BotFather`로 발급) |
| `DART_API_KEY` | | 전자공시(DART) 인증키 — 이슈 점수(LLM) 노드용. 무료 발급 |
| `NAVER_CLIENT_ID` / `NAVER_CLIENT_SECRET` | | 네이버 검색(뉴스) API — 이슈 점수 노드 확장용. 무료 발급 |

> 미설정 시 해당 기능 노드만 안내 에러를 던지고 **나머지 노드는 정상 동작**합니다. 단 `KIS_DATA_*`는 거의 모든 파이프라인이 시장 데이터로 시작하므로 사실상 필수입니다.

### ⚠️ 안전 원칙 (꼭 읽어주세요)

- **데이터 키와 트레이드 키를 분리하세요.** `KIS_DATA_*`에는 반드시 **실전 데이터 키**를, `KIS_TRADE_*`에는 **모의 키**를 넣습니다.
- **실전 키를 써도 금전 리스크는 0입니다.** Phase 1(데이터·분석)은 주문 API를 *일절 호출하지 않고* 조회만 합니다.
- **모의 키를 `KIS_DATA_*`에 넣지 마세요.** 모의 키는 Phase 2 실거래 검증 전용으로 보존합니다 — 미검증 전략이 실전 키로 오발주되는 사고를 막기 위함입니다.
- **실계좌 주문은 차단되어 있습니다.** 모의 주문 도메인이 코드에 고정된 하드가드입니다 ([ADR 0006](docs/adr/0006-paper-only-hard-guard-live-blocked.md)). 실운영(실계좌)은 별도 go-live 결정 전까지 막혀 있습니다.

> 🔒 `backend/.env`는 `.gitignore`에 포함되어 **절대 커밋되지 않습니다.** 저장소에 공개되는 것은 빈 템플릿 `backend/.env.example`뿐입니다.

## 로그인 (최초 1회 소유자 계정)

앱을 처음 열면 **소유자 계정 만들기** 화면이 뜹니다. 여기서 만든 계정이 이 인스턴스의
소유자(`owner`)이고, 이후 이 화면은 다시 나타나지 않습니다(재실행으로 계정을 가로챌 수
없도록 서버가 409로 거부합니다). 계정 정보는 `backend/.cache/users.json`에 저장되며
비밀번호는 `hashlib.scrypt` 해시 + salt로만 들어갑니다 — 평문은 어디에도 남지 않습니다.

- 로그인하면 **모든 REST·WebSocket 엔드포인트**가 열립니다. 로그인 전에는 헬스체크와
  로그인/부트스트랩 외에는 전부 401입니다.
- 세션은 **HttpOnly 쿠키**(`swing_trader_session`)로만 오갑니다. 새로고침과 서버 재기동을
  견디고, 기본 만료는 30일입니다.
- 소유자만 쓸 수 있는 기능이 있습니다 — 사용자 관리, 그리고 서버 데스크톱에 창을 띄우는
  Claude 로그인 버튼.
- 계정 정보를 잊었다면 `backend/.cache/users.json`과 `sessions.json`을 지우고 앱을
  재시작하면 소유자 계정 만들기 화면부터 다시 시작합니다.

**선택 환경변수** (필요할 때만 `backend/.env` 또는 셸에):

| 변수 | 기본값 | 설명 |
|---|---|---|
| `SWING_TRADER_SESSION_TTL_DAYS` | `30` | 세션 만료 일수 |
| `SWING_TRADER_COOKIE_SECURE` | *off* | `1`이면 세션 쿠키에 `Secure` 부여(**https 전용**). 기본 개발 환경은 `http://localhost`라 꺼져 있습니다 — 켜면 로그인이 되지 않습니다 |
| `SWING_TRADER_ALLOWED_ORIGINS` | *비어 있음* | 허용 Origin 목록(쉼표 구분). **CSRF 판정과 CORS가 이 변수 하나를 공유합니다.** 루프백(`localhost`/`127.0.0.1`)은 포트와 무관하게 항상 허용되므로 보통 비워 둡니다 |

> 기본 바인드는 `127.0.0.1`(이 머신에서만 접속 가능)입니다. 다른 사람도 접속하게 하려면 아래 [프로덕션 실행](#프로덕션-실행-여러-사람이-쓰는-경우)을 보세요.

## 프로덕션 실행 (여러 사람이 쓰는 경우)

개발 모드는 서버가 둘(백엔드 :8000 + Vite dev :5173)이지만, 프로덕션 모드는
**프론트를 빌드해서 백엔드 하나가 화면까지 서빙**합니다 — 단일 오리진이라
프록시 설정이 필요 없습니다.

```powershell
.\run.ps1 -Prod                      # http://localhost:8000  (기본: 이 머신 전용)
.\run.ps1 -Prod -BindHost 0.0.0.0    # 같은 네트워크에 공개 (명시적 opt-in)
```

Windows가 아니라면:

```bash
pnpm run build      # frontend/dist 생성
pnpm start          # backend/ 에서 단일 워커 기동
```

### ⚠️ 외부에 열기 전에 꼭

- **HTTPS는 이 앱이 종단하지 않습니다.** `0.0.0.0` 같은 비루프백 주소로 뜨면 기동
  로그가 경고합니다. nginx·Caddy 같은 **리버스 프록시 뒤**에 두고 TLS는 프록시에서
  끝내세요. 그 뒤에 `SWING_TRADER_COOKIE_SECURE=1`을 켜야 세션 쿠키가 평문으로
  흐르지 않습니다(https가 아닌데 켜면 로그인이 되지 않습니다).
- **워커는 1개입니다 — 늘리지 마세요.** 이 앱의 동시성 방어는 전부 프로세스 안의
  `threading.Lock`입니다(설정·세션·워크스페이스·실행 이력·원장). 워커가 둘이면 락이
  프로세스 경계로 갈려 **원자적 쓰기가 조용히 깨집니다**(나중에 쓴 쪽이 남의 변경을
  통째로 덮음). `pnpm start`가 쓰는 진입점은 `--workers`를 아예 거부하고, 우회해서
  뜬 경우(`uvicorn --workers N`, `WEB_CONCURRENCY`)에는 기동 로그가 경고합니다.
  성능 때문에 늘려야 한다면 락을 프로세스 밖(파일 락/DB)으로 먼저 옮겨야 합니다.
- **로그인 화면(`index.html`·JS/CSS 번들)만 인증 없이 열립니다.** 모든 사용자에게
  같은 빌드 산출물이고, 데이터는 REST·WebSocket으로만 오가며 그 경로는 한 곳도
  열리지 않습니다.
- **시장 데이터(KIS) 호출 예산은 공유 자원입니다.** 한 사람이 독점하지 않도록
  **동시 실행은 사용자당 1건**으로 제한됩니다. 이미 실행 중일 때 또 돌리면 결과
  패널에 이유가 표시됩니다.

**배포 관련 환경변수**

| 변수 | 기본값 | 설명 |
|---|---|---|
| `SWING_TRADER_HOST` | `127.0.0.1` | 바인드 주소. 비루프백으로 바꾸는 것이 곧 "외부에 연다"는 결정입니다 |
| `SWING_TRADER_PORT` | `8000` | 바인드 포트 |
| `SWING_TRADER_FRONTEND_DIST` | `frontend/dist` | 서빙할 프론트 빌드 디렉토리 |

## 주요 개념 더 알아보기

### 노드 7 카테고리 (총 43개)

| 카테고리 | 역할 | 예시 |
|---------|------|------|
| **Source** | 데이터 시작점 (종목 집합 출력) | 전체 시장, 사용자 정의 종목, 관심종목·보유 포지션 |
| **Filter** | 조건 통과 종목만 (행 줄이기) | 박스권 돌파, 외국인 매수, 시총 규모, 시장·섹터 추세 |
| **Score** | 점수/메트릭 컬럼 추가 (행 유지) | 거래량 점수, 상대강도, 변동성, 비중 배율 |
| **Combine** | 두 흐름을 하나로 (`mode`로 AND/OR 등) | 교집합, 합집합, 차집합 |
| **Output** | 파이프라인 종착점 | 화면 표시, Export(엑셀), 알림, 발굴 기록 DB |
| **Liquidation** | 보유 포지션의 청산 대상 선별 | 청산 신호 (손절·익절·시간·변동성 이탈) |
| **Meta** | 입력 파이프라인을 시점마다 재실행 | Trade (백테스트 / 실테스트 / 실운영) |

> 노드 전량과 파라미터는 [docs/node-catalog.md](docs/node-catalog.md) 참조.

### 화면에서 할 수 있는 것

- **캔버스 편집** — 노드 검색(더블클릭으로 빈 곳에 추가) · 복제/복붙 · undo/redo · 미니맵 · 패널 접기/리사이즈. 단축키 목록은 `?` 키.
- **노드 우회(bypass)** — 노드를 지우지 않고 층만 빼서 "정확히 한 비트만 다른" 두 스펙을 비교. 우회된 노드가 있는 스펙은 자동매매 활성화가 거부됩니다.
- **백테스트 결과** — 일별 자산곡선에 **코스피 벤치마크 오버레이**, 수익/위험 2그룹 지표 카드, 월별·연도별 수익률 표, 드로다운 구간 표, 진단 뷰(퍼널·청산 사유·손익비·분기).
- **가정 고지 배너** — 그 런이 깔고 있는 거래비용·체결 규칙·평가 기준을 결과 옆에 항상 표시(생존편향 한계 포함).
- **실행 이력 · 런 A/B 비교** — 캔버스별 과거 런을 다시 열고, 두 런의 지표와 **스펙 diff**(무엇이 달랐나)를 나란히 비교.
- **앱 내 AI 조수** — 캔버스별 대화로 워크스페이스를 읽고 고치고 결과를 해석. 쓰기 전 자동 스냅샷 + [되돌리기], 자동매매 활성 스펙은 불가침 ([ADR 0010](docs/adr/0010-in-app-ai-panel.md)).
- **다크 모드** — 헤더 설정에서 라이트/다크/시스템 3택.

### Live 모드 vs Backtest 모드

- **Live 모드** — 파이프라인을 *오늘* 기준으로 한 번 실행. 결과는 오늘 발굴된 종목 리스트.
- **Backtest 모드** — 시점 파라미터를 과거 여러 값으로 바꿔가며 반복 실행하고, 각 시점 결과를 진입/청산 규칙으로 시뮬레이션해 수익률·MDD·승률을 계산.

### Trade 노드 (메타 노드, 3 실행 모드)

하나의 노드가 `mode` 파라미터로 세 실행 컨텍스트를 가집니다 — **백테스트**(과거 시뮬레이션), **실테스트**(모의계좌 자동주문, 금전 리스크 0), **실운영**(실계좌, *안전상 차단됨*). 세 모드는 동일한 매매 규칙과 규칙 엔진을 공유하고 실행 백엔드만 다릅니다.

> 📚 더 깊은 도메인 모델·용어·설계 결정은 [CONTEXT.md](CONTEXT.md)와 [docs/adr/](docs/adr/)에 정리되어 있습니다.

## 프로젝트 구조

```
swing-trader/
├─ backend/    # FastAPI + 노드 실행 엔진 + 백테스트 (Python, uv 관리)
├─ frontend/   # React + TypeScript + React Flow 캔버스 (pnpm 관리)
├─ docs/       # 도메인 모델(CONTEXT), ADR, 구현 계획, 노드 카탈로그
└─ .scratch/   # 이슈 / PRD 트래커 (마크다운 기반)
```

### 기술 스택

- **백엔드** — Python · FastAPI · pandas (백테스트 엔진 자체 구현) · SQLite + Parquet 캐시
- **프론트엔드** — React · TypeScript · React Flow(@xyflow) · lightweight-charts · Vite
- **데이터 소스** — KIS Open API(한국투자증권) 단독 ([ADR 0004](docs/adr/0004-kis-sole-data-source.md))

## 개발

```bash
# 백엔드 (backend/)
cd backend
uv run pytest            # 테스트
uv run ruff check .      # 린트
uv run ruff format .     # 포맷

# 프론트엔드 (frontend/)
cd frontend
pnpm test                # 테스트 (vitest)
pnpm lint                # 린트 (eslint)
pnpm build               # 타입체크 + 프로덕션 빌드
```

## 로드맵

- **Phase 1** — 사전 정의 노드 라이브러리 + 자유 조합, 백테스트, 대시보드
- **Phase 2 (진행 중)** — 사용자 정의 노드 GUI 빌더, 모의계좌 자동매매(실테스트), Claude–캔버스 워크스페이스 협업

## 면책 조항

이 프로젝트는 **교육·연구·개인 사용 목적**입니다. 제공되는 분석·백테스트·자동매매 기능은 투자 자문이 아니며, 이를 활용한 어떤 투자 결정이나 손실에 대해서도 작성자는 책임지지 않습니다. 실제 매매에 사용하기 전 반드시 본인이 충분히 검증하세요.

## 라이선스

[MIT](LICENSE) © 2026 Eunchong Lim
