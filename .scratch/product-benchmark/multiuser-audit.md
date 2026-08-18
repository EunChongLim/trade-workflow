# 멀티 유저 전환 아키텍처 감사 — 사실 수집

**작성일** 2026-08-18 · **브랜치** `feat/product-level-upgrade` · **성격** 읽기 전용 조사. 판단·스코프 결정 없음.

전제 문서: `README.md:11`(“1인용 로컬 웹 앱”), `CONTEXT.md:3`(“1인용 시각 매매 분석 도구”), `docs/adr/0007-claude-canvas-workspace-sync.md:33`(“**인증·인가 도입**: 1인용 도구에 과한 기계. prefix 가드 + 신뢰 모델로 충분(외부 위협 모델 부재)”).

---

## 0. 요약 지표

| 항목 | 값 | 근거 |
|---|---|---|
| 백엔드 Python 파일(src+tests+scripts) | 170 | `find backend -name "*.py"` |
| `.cache`/`cache_dir` 를 직접 만지는 src 파일 | **13** (pyc 제외) | 아래 §1.1 표 |
| 영속 스토어 클래스를 import 하는 테스트 파일 | **21** | §3.1 |
| 그 파일들의 테스트 함수 | **235** (전체 991 중) | §3.1 |
| 프론트 테스트 케이스 총량 | 440 (`it(`/`test(` 기준), 35개 파일 | `frontend/src/*.test.*` |
| 백엔드 인증/인가 코드 | **0건** | `grep Authorization\|HTTPBearer\|api_key` → api/ 아래 매치 없음 |

---

## 1. 단일 사용자 가정이 박혀 있는 지점

### 1.1 영속 저장소 — `.cache/` 아래 전수

**중요 사실**: 캐시 루트는 `main.py:35`에서 **`Path(".cache")` — 프로세스 cwd 상대 경로**다. `pnpm dev:backend`가 `cd backend`(`package.json:8`) 후 uvicorn을 띄우므로 실 경로는 `backend/.cache/`. 저장소 루트에도 옛 `.cache/`가 잔존한다(구 실행 흔적). 즉 **인스턴스당 디렉토리가 1개, 사용자 개념 없음**.

| 저장소 | 실 경로 | 형태 | (a) 단일 파일/디렉토리 | (b) 사용자 구분 | (c) 동시 쓰기 방어 | 근거 |
|---|---|---|---|---|---|---|
| `SettingsStore` | `.cache/settings.json` | 단일 JSON key→value | **단일 파일** | 없음 | `threading.Lock` + tmp→replace atomic | `settings.py:26-58`, `main.py:40` |
| `WorkspaceStore` | `.cache/workspaces/{ns}/{name}.json` | JSON 파일 트리 | 디렉토리(ns=`user`/`claude`/`draft`) | **없음** (ns는 “주체”가 아니라 “출처”) | `threading.Lock` + atomic write, **Last-Writer-Wins** | `workspaces/store.py:54-170`, ADR 0007 결정 5번 |
| `RunHistory` | `.cache/run_history.jsonl` | 단일 JSONL append + in-memory deque(maxlen=30) | **단일 파일 + 프로세스 전역 deque** | 캔버스 키(`workspace`)만, 사용자 아님 | `threading.Lock`(`run_history.py:202,251`) | `run_history.py:199-344`, `main.py:77` |
| 채팅 로그 | `.cache/chat/{dir_key}/conversations/{cid}/messages.jsonl` | 디렉토리 트리 | 디렉토리(캔버스 키 단위) | 없음 | append-only, 턴은 **전역 `asyncio.Lock` 1개** | `chat/session.py:50-358` |
| SDK resume 세션 | `.cache/chat/{dir_key}/conversations/{cid}/agent_session.json` | JSON | 파일 | 없음 | 없음(단일 writer 가정) | `chat/agent.py:363-380` |
| Claude OAuth 토큰 | `.cache/chat/oauth_token.json` | **평문 JSON** | **단일 파일** | **없음 — 인스턴스 1개** | 없음 | `chat/auth.py:29,122-130` |
| 워크스페이스 스냅샷 | `.cache/workspace_snapshots/{ns}/{name}/{ts}-{seq}.json` | 파일 트리, keep=50 | 디렉토리 | 없음 | `threading.Lock` + 프로세스 내 `_seq` | `chat/snapshots.py:23-45`, `main.py:83` |
| autotrade 원장 (`PaperLedger`) | `.cache/swing-trader.db` (SQLite, 테이블 `paper_order_intent`·`processed_trade_day`) | **단일 DB 파일, PK=(trade_date,ticker)** | 단일 파일 | **없음 — PK에 사용자 차원 없음** | sqlite 기본 잠금만, 앱 레벨 락 없음 | `autotrade/ledger.py:18-60`, `main.py:64` |
| 발굴 DB (`discovery_persist`) | 기본 `.cache/swing-trader.db`, 테이블명은 **노드 파라미터** | 같은 SQLite 파일, 테이블 분리 | 단일 파일 | **없음** (`db_path`도 노드 파라미터라 임의 경로 지정 가능) | 없음 | `nodes/library/persist.py:20-60` |
| KIS 데이터 토큰 | `.cache/kis_token.json`, `.cache/kis_trade_token.json` | JSON | 단일 파일 | 없음 | `threading.Lock`(메모리), 파일은 무보호 | `data_sources/kis/_token.py:23-64`, `source.py:120`, `_trade_client.py:96` |
| OHLCV/investor/지수 Parquet 캐시 | `.cache/ohlcv_v2/`, `investor_v3/`, `index_ohlcv_v2/` | ticker별 Parquet | 디렉토리 | 없음(시장 데이터라 공유 가능) | 미확인(락 여부 코드 미검) | `data_sources/cached.py:39-52` |
| KIS 마스터 / 영업일 | `.cache/kis_master_v6.json`, `kis_business_days.json` | JSON | 단일 파일 | 없음(공유 가능) | 미확인 | `kis/_master.py:155-162`, `kis/source.py:380-382` |
| DART corp 매핑 | `.cache/dart_corp_code_v1.json`, `.cache/dart/` | JSON | 단일 파일 | 없음(공유 가능) | 미확인 | `dart/_corp_master.py:57-64` |
| LLM 판단 캐시 | `.cache/issue_judge/{key}.json` | 파일 | 디렉토리 | 없음(결정론 캐시라 공유 가능) | 없음 | `llm/judge.py:155-167`, `main.py:72` |

정리:
- **사용자 차원이 존재하는 저장소는 0개.** 가장 세분화된 축은 “캔버스 키”(`user/*`·`claude/*`·`draft`)이고, 이는 *작업 단위* 축이지 *주체* 축이 아니다.
- 동시 쓰기 방어는 **전부 프로세스 내 `threading.Lock`** — 멀티 프로세스/워커로 가는 순간 무효. `run_history.jsonl` append, SQLite, 토큰 파일은 프로세스 간 보호 없음.

### 1.2 워크스페이스 네임스페이스 — 사용자 구분에 재사용 가능한가

`user`/`claude` 화이트리스트는 **주체 구분이 아니라 “누가 만들었나(출처)” 구분**이다.

- `api/workspaces.py:26` `ALLOWED_NAMESPACES = frozenset({"user", "claude"})` — 그 외 prefix는 422.
- 같은 상수가 `chat/wskey.py:11`에도 중복 정의(“api/workspaces.py와 동일 규약” 주석).
- ADR 0007 결정 2번: “**1인용 도구라 동시 멀티 Claude 세션은 *명명 규약*으로 회피하며 코드 차원 격리는 두지 않는다**. 미래 계층화 마이그레이션은 이름 prefix 추가만으로 역호환 깨지지 않는다.”
- ADR 0007 “거부한 대안”: 계층 3계층(`claude/sessions/<sid>/h1`)은 오버엔지니어링으로 명시 거부(`0007:29`).
- 의미론: `claude/*`는 “Claude가 푸시한 진실”, UI에서 read-only(ADR 0007 결정 4번). ADR 0010 ③은 **앱 내 AI에 한해 `user/*` 직접 수정 허용**으로 개정.

→ 사실: 네임스페이스는 2값 고정 화이트리스트이며 의미가 이미 점유돼 있다. 사용자 축으로 쓰려면 **새 계층을 추가**하거나(ADR 0007이 “이름 prefix 추가로 역호환 유지 가능”이라 예고한 경로) 별도 축을 만들어야 한다. 현재 이름 패턴은 `[a-zA-Z0-9_-]+`(`api/workspaces.py:28`)라 `/`가 이름에 못 들어간다 = 3계층은 **파서·검증 변경 필요**.

### 1.3 프로세스 전역 상태

| 대상 | 사실 | 근거 |
|---|---|---|
| 앱 자원 전체 | `app.state.*`에 단일 인스턴스로 조립(data_source·settings·workspaces·broker·ledger·trade_client·snapshots·chat_manager·run_history·issue_judge·claude_auth·scheduler) | `main.py:28-131` |
| DI 함수 | 전부 `request.app.state.X` 반환 — 요청/사용자별 분기 지점 **없음** | `dependencies.py:10-94` |
| `CLAUDE_CODE_OAUTH_TOKEN` | `ClaudeAuthService.__init__`이 저장 토큰을 **`os.environ`에 주입**. `save_token`도 `os.environ[_ENV_KEY] = token`, `clear_token`은 `os.environ.pop` | `chat/auth.py:74-76,130,137` |
| `ANTHROPIC_API_KEY` | 어댑터 생성 시 **프로세스 환경에서 삭제**(`os.environ.pop`) — SDK 병합 의미론 우회 목적 | `chat/agent.py:123`, ADR 0010 ① |
| 채팅 턴 직렬화 | **전역 `asyncio.Lock` 1개** — “동시 턴은 전역 1개(1인 도구)” | `chat/session.py:54`, 스펙 §2 |
| 워크스페이스 pub/sub | `WorkspaceBroker` in-process, “단일 프로세스 in-memory 가정 (1인용 도구)” 명시 | `workspaces/broker.py:5,38-66` |
| WS 구독 필터 | `?prefix=user|claude`만 — 사용자 필터 없음. 즉 **모든 접속자가 모든 upsert 이벤트를 받는다** | `api/workspaces.py:144-161` |
| KIS in-flight 캡 | `KisClient` 1개 공유 + `_InFlightGate` 전역 세마포어. 설정 PUT이 **모두에게** 라이브 반영 | `main.py:46-49`, `_client.py:61,82,129,143`, `api/settings.py:67` |
| 스케줄러 | `BackgroundScheduler` 1개, cron(KST 15:40) + 기동 catch-up 1회 | `main.py:113-131` |
| ChatToolService 현재 캔버스 | `self._current_workspace` **단일 필드** — “전역 1턴 직렬화라 레이스 없음”이 전제 | `chat/tools.py:68,70-75` |
| SDK cwd | `cwd=str(self._state_dir)` 전역 고정 — “세션 분리는 session_id로” | `chat/agent.py:109-110,400` |

### 1.4 인증·세션·네트워크 노출

| 항목 | 사실 | 근거 |
|---|---|---|
| 인증 | **없음.** api/ 아래 `Authorization`/`HTTPBearer`/api_key/쿠키 세션 코드 0건 | grep 결과 무매치 |
| 인가 | 없음. 유일한 가드는 namespace prefix 화이트리스트(422) + `claude/*` UI 차원 read-only | `api/workspaces.py:31-47`, ADR 0007 결정 4번 |
| CORS | `allow_origins=["http://localhost:5173"]`, `allow_methods=["*"]`, `allow_headers=["*"]` 하드코딩 | `main.py:139-144` |
| 백엔드 바인드 | `uvicorn swing_trader.main:app --reload --port 8000` — **`--host` 미지정 → uvicorn 기본 `127.0.0.1`** | `package.json:8`; `run.ps1`에 `--host` 없음(grep) |
| 프론트 바인드 | Vite `server.port: 5173`, `host` 미지정 → 기본 localhost | `frontend/vite.config.ts:19-33` |
| 프록시 | Vite가 `/api`→`http://localhost:8000`, `/ws`→`ws://localhost:8000` | 동 파일 21-31 |
| 위험 엔드포인트 | `POST /chat/claude-auth/open-login` → **서버 머신에 콘솔 창을 띄운다**(`subprocess.Popen(..., shell=True)`, Windows 전용). 인증 없음 | `api/chat.py:218-226`, `chat/auth.py:36-39,55-59` |

→ 현재는 loopback 바인딩이라 외부 노출이 기본은 아니다. 다만 `run.ps1 -BackendPort`는 포트만 바꿀 뿐 host 옵션이 없다(미확인 사항 없음 — grep으로 확인).

### 1.5 프론트 로컬 상태

| 키 | 저장소 | 사용자 구분 | 캔버스 구분 | 근거 |
|---|---|---|---|---|
| `swing-trader.theme` | localStorage | 없음 | 해당 없음 | `frontend/src/theme.ts:24` |
| `swing-trader.panelLayout` | localStorage | 없음 | 없음 | `frontend/src/panel-layout.ts:21` |
| `swing-trader.draftCanvas` | localStorage | 없음 | draft 전용(단일 슬롯) | `frontend/src/draft-canvas.ts:8` |
| `swing-trader.runResult` | sessionStorage | 없음(탭 단위) | 없음 | `frontend/src/App.tsx:92` |
| IndexedDB `swing-trader` / store `kv` | IndexedDB | **없음** | 키에 캔버스 포함: `tradeMonitorState:{캔버스 키}` | `frontend/src/idb.ts:11-14`, `trade-monitor-state.ts:20-22` |

→ 브라우저 저장소는 오리진 단위라, **같은 오리진에 접속한 두 사용자가 각자 브라우저를 쓰면 자연 분리**되지만 서버측 데이터는 공유된다. 즉 “로컬 상태만 갈리고 진실은 하나”인 상태.

---

## 2. 멀티 유저에서 위험해지는 지점 (사실)

### 2.1 KIS 증권 자격

| 사실 | 근거 |
|---|---|
| 자격은 **`backend/.env` 파일 1개**에 평문. 프로세스 기동 시 `load_dotenv`로 로드 | `main.py:25`, `backend/.env.example` |
| 데이터 키 `KIS_DATA_APP_KEY/SECRET` — `os.environ`에서 읽어 **전역 단일 `KisDataSource`** 조립 | `kis/source.py:88-128`, `main.py:36-37` |
| 주문 키 `KIS_TRADE_APP_KEY/SECRET/ACCOUNT` — 별도 `KisTradeClient` 1개 | `_trade_client.py:79-107`, `main.py:56` |
| **실거래/모의 분리 = 자격 네임스페이스 분리 + 도메인 코드 고정** | ADR 0006 결정 1·2번 |
| **하드가드 실제 위치**: `_trade_client.py:22` `_MOCK_BASE = "https://openapivts.koreainvestment.com:29443"`(모의 고정) + `_trade_client.py:60-70` 생성자 assert(`base_url != _MOCK_BASE` → `DataSourceError`) + `from_env`가 `base_url=_MOCK_BASE` 강제(`:104`) | 동 파일 |
| 실전 주문 TR_ID는 **코드에 존재하지 않는다**(주석 `_TR_BUY = "VTTC0012U"  # 실전 TTTC0012U는 본 클라 미보유`) | `_trade_client.py:27-30` |
| `mode=실운영` 거부 가드 | ADR 0006 결정 3번 (노드 측 위치는 `nodes/library/trade.py` — 본 감사에서 라인 미확인) |
| **계좌는 1개** — `KIS_TRADE_ACCOUNT` 단일 값. 누가 접속하든 같은 모의계좌로 주문 | `_trade_client.py:86,101` |

→ 사실 관계: 하드가드는 “실계좌로 못 간다”는 보증이지, “사용자 A가 사용자 B의 계좌를 못 건드린다”는 보증이 아니다. 멀티 유저에서는 **모든 사용자가 소유자 1인의 모의계좌·데이터 키·rate limit을 공유**한다.

### 2.2 자동매매 활성 스펙

| 사실 | 근거 |
|---|---|
| 활성 스펙은 **`SettingsStore` 2키**(`active_autotrade_spec`·`autotrade_stopped`)에 저장 = **전역 싱글턴 1개** | `autotrade/scheduler.py:15-16,25-52` |
| API는 인증 없이 PUT/DELETE 가능 — 누구나 활성 스펙을 교체·해제 | `api/autotrade.py:89-116` |
| 활성화 검증은 “Trade(mode=실테스트) 노드 ≥1” + “우회(bypass) 노드 0” 두 가지뿐 | `api/autotrade.py:20-45,105-113` |
| 스케줄러는 **누구 것도 아닌 “그” 활성 스펙 1개**를 KST 15:40에 실행 | `main.py:117-131`, `scheduler.py:69-106,132-149` |
| 실행 실패 시 **전역 중지**(`set_stopped`) — 한 사용자의 스펙 실패가 전체를 멈춘다 | `scheduler.py:101-105` |
| 멱등 키 = `(trade_date, ticker)` — 사용자 축 없음. 두 사용자가 같은 종목을 같은 날 원하면 **하나가 조용히 dedup** | `ledger.py:30-33`, ADR 0006 결정 4번 |
| AI 불가침 가드는 “사본 구조 + 도구 표면 부재 + 내장도구 차단” 3겹이며, **사용자 간 격리와는 무관** | ADR 0010 ④ |

### 2.3 AI 패널 — Claude 자격의 프로세스 전역성

| 사실 | 근거 |
|---|---|
| Claude 자격은 **프로세스 env 단일 슬롯**. `CLAUDE_CODE_OAUTH_TOKEN`을 `os.environ`에 주입 | `chat/auth.py:74-76,130` |
| 토큰 저장은 `.cache/chat/oauth_token.json` **평문**, “KIS .env와 동일 신뢰 모델”로 명시 | `chat/auth.py:12-13,122-129` |
| `ANTHROPIC_API_KEY`는 프로세스에서 제거 — **OAuth(=소유자 구독) 강제** | `chat/agent.py:123`, ADR 0010 ① |
| SDK 옵션에 사용자 구분 없음. `cwd`·`model`·`system_prompt` 전역, 분기는 `resume=session_id`(대화 단위)뿐 | `chat/agent.py:381-405` |
| 모델·타임아웃은 **전역 `SettingsStore` 값**을 매 턴 재조회 — 한 사용자가 바꾸면 전원에게 적용 | `api/settings.py:68-72`, `settings.py:20-23` |
| 턴은 전역 락 1개 → **한 사용자의 긴 턴이 다른 모두를 블록**(기본 타임아웃 600초) | `chat/session.py:54,253`, `settings.py:23` |
| AI 도구가 보는 워크스페이스 목록은 **`user/*`+`claude/*` 전체 + draft** | `chat/tools.py:98-106` |
| `create_dev_issue`는 저장소 `.scratch/ai-panel-backlog/issues/`에 파일 생성 — 공유 자원 | `chat/tools.py:218-222`, `main.py:102` |
| `claude auth` 상태 확인은 CLI 1회 실행(`claude -p ok`), 로그인 창은 서버 데스크톱에 뜬다 | `chat/auth.py:33,55-59` |

→ 사실: **예, 사용자 A의 대화는 사용자 B(= 서버 소유자)의 Claude 구독을 쓴다.** 그것이 설계 의도(“API 키 비용 0원”, ADR 0010 ①)이며, 사용자별 자격 주입 지점은 존재하지 않는다.

### 2.4 그 외 부수 자원

| 자원 | 사실 | 근거 |
|---|---|---|
| 텔레그램 토큰 | `TELEGRAM_BOT_TOKEN` **프로세스 env 단일** — 노드 파라미터엔 `chat_id`만. 즉 봇은 1개, 목적지만 다름 | `nodes/library/notify.py:22,58-67`, `.env.example` |
| DART / Naver 키 | `DART_API_KEY`(`dart/source.py:80`, `_corp_master.py:41`), `NAVER_CLIENT_ID/SECRET`(.env.example) — 전부 프로세스 env 단일 |  |
| 엑셀 다운로드 | `excel_download` 노드가 `params.filename` 경로로 **서버 파일시스템에 직접 쓴다**("절대 또는 cwd 상대" 명시). 경로 화이트리스트 없음 | `nodes/library/outputs.py:29-32,61` |
| 발굴 DB 경로 | `db_path`가 노드 파라미터(기본 `.cache/swing-trader.db`) — 임의 경로 지정 가능. 테이블명만 정규식 검증 | `persist.py:20,28-33,52-58` |
| 실행 이력 상세 | `GET /run-history/{run_id}`는 **workspace 검증 없이 run_id만으로 전량 반환** — 캔버스 키를 몰라도 남의 런을 읽는다 | `api/run_history.py:82-92` |
| 파이프라인 실행 | `POST /pipeline/run?workspace=` / `/ws/pipeline/run` 첫 메시지의 `workspace` — **검증 없이 그대로 기록**(주석에 “검증 없이” 명시) | `api/pipeline.py:76-102,185-187` |
| KIS rate limit | 전역 in-flight 캡 K(기본 2). 사용자 N명이 동시에 백테스트하면 같은 게이트를 나눠 쓴다 | `main.py:46-49`, `_client.py:129` |

---

## 3. 규모 측정

### 3.1 사용자별로 쪼갤 때 영향받는 파일·테스트

**백엔드 src — 직접 수정 필요(스토어/경로 소유자)**

| 파일 | 이유 |
|---|---|
| `backend/src/swing_trader/main.py` | 모든 자원의 조립 지점. `Path(".cache")` 단일 루트 + `app.state` 싱글턴 12개 |
| `dependencies.py` | DI 9개 전부 `app.state` 직행 — 사용자 해석 지점이 여기 |
| `settings.py` | 전역 key→value. autotrade 활성 스펙까지 여기 얹혀 있음 |
| `workspaces/store.py`, `workspaces/broker.py` | 경로 스킴 + pub/sub 필터 |
| `run_history.py` | 단일 JSONL + 전역 deque(maxlen 30) |
| `chat/session.py`, `chat/agent.py`, `chat/tools.py`, `chat/wskey.py`, `chat/snapshots.py`, `chat/auth.py` | 캔버스 키 스킴·전역 락·env 토큰 |
| `autotrade/scheduler.py`, `autotrade/ledger.py` | 활성 스펙 싱글턴 + PK에 사용자 없음 |
| `nodes/library/persist.py`, `outputs.py`, `notify.py` | 파일/DB 경로·토큰이 노드 파라미터 또는 전역 env |
| `data_sources/cached.py`, `kis/source.py`, `kis/_token.py`, `kis/_trade_client.py`, `kis/_master.py`, `dart/source.py`, `dart/_corp_master.py`, `llm/judge.py` | cache_dir 주입 — **시장 데이터는 공유해도 되는 축**이라 분리 대상은 토큰 계열에 한정 |
| `api/*.py` 7개 (`workspaces·chat·autotrade·pipeline·run_history·settings·nodes`) | 사용자 컨텍스트 파라미터/의존성 추가 지점 |

→ **src 파일 대략 28~30개**. 그중 “반드시”는 §1.1·§1.3에 나온 13 + api 7 + dependencies/main = **약 22개**.

**테스트 — 영속 스토어 클래스를 import 하는 21개 파일 / 235 테스트 함수**

| 파일 | 테스트 수 |
|---|---|
| `tests/test_run_history.py` | 35 |
| `tests/api/test_chat_api.py` | 21 |
| `tests/nodes/library/test_trade.py` | 20 |
| `tests/api/test_workspaces.py` | 19 |
| `tests/chat/test_agent_options.py` | 18 |
| `tests/chat/test_conversations.py` | 14 |
| `tests/chat/test_session.py` | 13 |
| `tests/api/test_pipeline.py` | 13 |
| `tests/workspaces/test_store.py` | 11 |
| `tests/autotrade/test_scheduler.py` | 10 |
| `tests/chat/test_conversation_ids.py` | 9 |
| `tests/chat/test_auth.py` | 9 |
| `tests/api/test_run_history_api.py` | 9 |
| `tests/api/test_autotrade.py` | 8 |
| `tests/autotrade/test_ledger.py` | 7 |
| `tests/api/test_settings_api.py` | 6 |
| `tests/api/test_pipeline_bypass.py` | 6 |
| `tests/chat/test_snapshots.py` | 5 |
| `tests/test_settings.py` | 2 |
| `tests/api/conftest.py` · `tests/chat/conftest.py` | 0 (픽스처) |
| **합계** | **235 / 991** |

**프론트** — 캔버스 키를 다루는 비테스트 파일 5개(`App.tsx`, `ChatPanel.tsx`, `RunHistoryModal.tsx`, `WorkspaceMenu.tsx`, `trade-monitor-state.ts`) + 스토리지 유틸 4개(`theme.ts`, `panel-layout.ts`, `draft-canvas.ts`, `idb.ts`) + `api.ts`(모든 호출 경유). 프론트 테스트 총 440건 중 영향 범위는 미측정(“어떤 축을 추가하느냐”에 따라 달라짐 — **미확인**).

### 3.2 이미 존재하는, 사용자 구분에 쓸 수 있는 seam

| seam | 상태 | 사용자 축으로 확장 가능한가 |
|---|---|---|
| `ExecutionContext` (`nodes/base.py:22-64`) | dataclass, 필드 9개(`data_source`·`trade_client`·`ledger`·`disclosure_source`·`issue_judge`·`watchlist`·`positions`…) 전부 **duck-typed 주입 채널** | **가장 강한 seam.** 노드는 stateless라 “누구의 ledger/trade_client인가”를 여기에 실으면 노드 코드 변경 0에 가깝다. 다만 `replace()` 기반이라 필드 추가 자체는 저비용 |
| `dependencies.py` DI 9개 | 전부 `request.app.state.X` 1줄 | 요청→사용자 해석을 **여기 한 층에 넣으면 라우트 시그니처가 대체로 유지**된다(라우트는 이미 `Depends(get_X)` 사용) |
| 캔버스 키(`chat/wskey.py`) | `draft` / `<ns>/<name>`, `dir_key()`가 `/`→`__` 인코딩. **런 기록·대화 스레드·모니터 슬롯이 공유하는 단일 식별자** | 3계층(`<user>/<ns>/<name>`)으로 늘리려면 `validate_workspace`·`NAME_PATTERN`·`ALLOWED_NAMESPACES`(2곳 중복 정의) 수정. `dir_key`는 이미 다중 `/`를 `__`로 치환 가능 |
| 스토어 생성자의 `path`/`root` 주입 | `SettingsStore(path)`, `WorkspaceStore(root)`, `RunHistory(path=)`, `WorkspaceSnapshotStore(root)`, `ChatSessionManager(log_dir=)`, `PaperLedger(db_path)`, `ClaudeAuthService(state_dir)` — **전부 경로를 인자로 받는다** | **강한 seam.** “사용자별 인스턴스를 사용자별 경로로 만든다”가 생성자 변경 없이 가능. 병목은 *언제 만들고 어디에 캐시하느냐*(현재는 lifespan 1회) |
| 어댑터 Protocol (`AgentAdapter`, ADR 0009/0010 격리 패턴) | `chat/session.py:35-39` | 사용자별 어댑터 인스턴스화 가능 — 단 Claude 자격이 `os.environ` 전역이라 **자격 축은 여전히 1개** |
| `WorkspaceBroker.subscribe(prefix)` | prefix 기반 필터 이미 존재 | prefix를 사용자 스코프 키로 확장 가능(현재는 namespace 2값 하드 검증) |
| `RunHistory.list_for/latest_for(workspace)` | 이미 키 필터 API 보유 | 키만 확장하면 그대로 동작. 단 `find(run_id)`는 **키 무관 전역 조회**(§2.4) |

### 3.3 “캔버스 스코프화” 작업(2026-06-12)이 바인딩한 키

원 문서: `docs/superpowers/specs/2026-06-12-canvas-scoping-design.md`, `docs/handoffs/2026-06-12-canvas-scoping-done.md`, ADR 0010(개정).

- 배경(스펙 §배경): UI 스모크에서 “AI가 거래 0건 응답” 사건 → 뿌리는 **“시스템 누구도 그 런이 어느 캔버스 것인지 모른다”**. 세 가지 전역성(런 기록 전역, AI 대화 전역 1스레드, Trade Monitor 전역 1모달)을 동시 해소.
- 원칙(스펙 §원칙): **“작업 데이터는 전부 캔버스 키에 바인딩한다.”** 키 = `user/<name>` · `claude/<name>` · `draft`. 파일명 인코딩 `/`→`__`, 인코딩 유틸은 백엔드 공통 1곳(`chat/wskey.py`).
- 바인딩된 것: `RunRecord.workspace`+`run_id`(`run_history.py:36-37`), 채팅 스레드 디렉토리(`chat/session.py:108-118`), SDK resume 세션 파일(`chat/agent.py:363-380`), 프론트 Trade Monitor IndexedDB 슬롯(`trade-monitor-state.ts:20`), `/ws/pipeline/run` 첫 메시지의 `workspace`(`api/pipeline.py:185-187`), `GET /run-history?workspace=`(`api/run_history.py:70-79`).

**사용자 키로 확장 가능한가 — 사실 관계**

- 확장에 유리한 점: (1) 키 파싱·인코딩이 **단일 모듈**(`chat/wskey.py`)에 모여 있고 `tools.py`가 이를 import해 “단일 원천”으로 쓴다(`wskey.py:12` 주석). (2) 이미 “키로 데이터를 가른다”는 패턴이 백엔드·프론트 양쪽에 관통돼 있다. (3) ADR 0007 결정 2번이 “**이름 prefix 추가만으로 역호환 깨지지 않는다**”고 마이그레이션 경로를 예고해 뒀다.
- 확장을 막는 점: (1) `ALLOWED_NAMESPACES`가 **`{"user","claude"}` 2값 고정이며 두 곳에 중복 정의**(`api/workspaces.py:26`, `chat/wskey.py:11`). (2) 이름 패턴이 `[a-zA-Z0-9_-]+`라 `/`를 이름에 못 넣음 → 3계층은 파서 변경 필수. (3) `draft`가 “단일 슬롯”으로 여러 곳에 하드코딩(`api/workspaces.py:92-105` `store.put("draft","draft")`, `chat/tools.py:78-84`, `api/chat.py:162-167`). (4) 키는 **작업 축**이라 사용자 축을 얹으면 축이 2개가 된다 — 곱집합이 될지 접두 병합이 될지는 설계 결정이며 현재 코드에 전례 없음(**미확인**).
- 결정적 사실: 캔버스 키는 **런 기록·대화·모니터에만** 적용됐다. **워크스페이스 파일 자체·settings·autotrade 활성 스펙·원장·토큰·발굴 DB는 이 스코프화의 대상이 아니었다.**

---

## 4. 현재 배포 형태

| 항목 | 사실 | 근거 |
|---|---|---|
| 백엔드 실행 | `cd backend && uv run uvicorn swing_trader.main:app --reload --port 8000` | `package.json:8` |
| 바인드 주소 | **`--host` 미지정 → uvicorn 기본 `127.0.0.1`** (0.0.0.0 아님) | 위와 동일, `run.ps1` grep에 `--host` 없음 |
| 프론트 실행 | `vite` (dev server), port 5173, host 미지정 | `frontend/package.json:7`, `vite.config.ts:19` |
| 오케스트레이션 | `concurrently`로 두 서버 동시 기동 | `package.json:7` |
| Windows 런처 | `run.ps1` (기존 프로세스 정리 → 전제조건 확인 → `.env` 생성 → 의존성 설치 → `pnpm dev`/`dev:backend`/`dev:frontend` → 브라우저 오픈). `-BackendPort`/`-FrontendPort`로 **포트만** 조절, host 옵션 없음 | `run.ps1:363-401`, README 옵션 표 |
| 정적 빌드 서빙 | **없음.** 백엔드에 `StaticFiles`/`app.mount` 코드 0건. 프론트 `build` 스크립트(`tsc -b && vite build`)와 `vite preview`는 있으나 **백엔드가 dist를 서빙하는 경로는 부재** | grep 무매치, `frontend/package.json:8,13` |
| 프로덕션 실행 경로 | **없음.** `--reload` 아닌 uvicorn 기동 스크립트·Dockerfile·프로세스 매니저 설정·systemd 유닛 미발견 | `package.json`, `run.ps1` 전량 확인 |
| API 경로 전제 | 프론트는 `/api`·`/ws` 상대 경로만 사용 → **Vite 프록시 전제**. 정적 서빙 시 리버스 프록시 필요 | `frontend/src/api.ts:14-15`, `vite.config.ts:21-31` |
| CORS | `http://localhost:5173` 하드코딩(환경변수 없음) | `main.py:141` |
| 비밀 관리 | `backend/.env` 평문 1파일, `.gitignore`로 제외. `.cache/`도 gitignore | `.gitignore:29,37-39` |
| 데이터 위치 | `.cache`가 **cwd 상대**라 실행 위치가 바뀌면 다른 데이터가 보인다(저장소 루트 `.cache/`와 `backend/.cache/`가 실제로 둘 다 존재) | `main.py:35`, 디렉토리 실측 |

---

## 5. 멀티 유저로 가려면 반드시 건드려야 하는 것

규모 추정 기준: **S** = 파일 1~3개·테스트 <20 / **M** = 파일 4~8개 또는 테스트 20~60 / **L** = 파일 9개+ 또는 테스트 60+ 또는 설계 결정 선행 필요.

| # | 항목 | 무엇이 문제인가 (사실) | 반드시 손대야 하는 곳 | 규모 |
|---|---|---|---|---|
| 1 | **인증·세션 도입** | 인증 코드 0건. ADR 0007이 “인증·인가 도입 = 과한 기계”로 **명시 거부**한 항목이라 ADR 개정이 선행 | 신규 auth 모듈 + `main.py` 미들웨어 + `dependencies.py` 전 함수 + api 7개 라우터 + 프론트 `api.ts`/`App.tsx` | **L** |
| 2 | **요청→사용자 해석 층** | DI 9개가 전부 `app.state.X` 직행. 사용자 축이 들어갈 자리 자체가 없음 | `dependencies.py`(9함수), `main.py` 조립, per-user 인스턴스 캐시 신설 | **M** |
| 3 | **저장소 경로 사용자화** | `.cache/` 루트 1개(cwd 상대), 사용자 차원 0. 다만 7개 스토어가 **경로를 생성자 인자로 받는다**(강한 seam) | `main.py:35-109`, `settings.py`, `workspaces/store.py`, `run_history.py`, `chat/{session,snapshots,auth,agent}.py`, `autotrade/ledger.py` | **L** (테스트 235건 중 다수가 여기 걸림) |
| 4 | **캔버스 키 → 사용자+캔버스 2축** | `ALLOWED_NAMESPACES`가 2값 고정·**2곳 중복 정의**, 이름 패턴이 `/` 불허, `draft`가 단일 슬롯으로 하드코딩(3곳) | `chat/wskey.py`, `api/workspaces.py:26-47,92-105`, `chat/tools.py:77-92`, `api/chat.py:162-167`, 프론트 5개 파일 | **M~L** (축을 곱집합으로 둘지 접두 병합할지 설계 결정 선행 — **미확인**) |
| 5 | **자동매매 활성 스펙 + 스케줄러** | 활성 스펙이 `SettingsStore` 2키 = 전역 싱글턴 1개. 스케줄러 job 1개가 “그” 스펙을 실행. 실패 시 **전역 중지**. 원장 PK `(trade_date,ticker)`에 사용자 없음 | `autotrade/scheduler.py:15-52,69-149`, `autotrade/ledger.py`(스키마 마이그레이션), `main.py:113-131`, `api/autotrade.py` | **L** (SQLite 스키마 변경 + 기존 데이터 마이그레이션 포함) |
| 6 | **KIS 자격·계좌** | `.env` 1벌 = 데이터 키 1개, 모의계좌 1개. 전 사용자 공유. 하드가드(ADR 0006)는 “실계좌 차단”이지 “사용자 간 격리”가 아님 | 자격 저장소 신설(현재 `.env`만 존재) + `kis/source.py:88-128`·`_trade_client.py:79-107` from_env 경로 + `main.py:36,56` + `_token.py` 캐시 경로 | **L** (비밀 저장 방식 결정 선행 — 현재 평문 파일 모델) |
| 7 | **Claude 자격 전역 env** | `CLAUDE_CODE_OAUTH_TOKEN`을 `os.environ`에 주입(`chat/auth.py:74-76,130`) → 프로세스 1슬롯. **사용자 A의 대화가 소유자 구독을 쓴다**(설계 의도, ADR 0010 ①). `ANTHROPIC_API_KEY`는 프로세스에서 제거됨 | `chat/auth.py` 전면, `chat/agent.py:123,381-405`(SDK 옵션에 자격 전달 경로 신설), ADR 0010 개정 | **L** (SDK가 per-call 자격을 받는지 **미확인** — 검증 필요) |
| 8 | **AI 턴 전역 락 + 전역 설정** | 턴 직렬화가 전역 `asyncio.Lock` 1개(`chat/session.py:54`) → 1인 턴이 전원 블록(기본 600초). `chat_model`·타임아웃이 전역 `SettingsStore` | `chat/session.py`, `chat/tools.py:68`(`_current_workspace` 단일 필드), `settings.py`, `api/settings.py` | **M** |
| 9 | **전역 in-flight 캡 / rate limit** | `KisClient` 1개 + 전역 세마포어. `PUT /settings`가 모두에게 즉시 반영(`api/settings.py:67`) | `main.py:46-49`, `kis/_client.py:61-145`, `api/settings.py` | **M** (KIS 계정당 rate limit이라 “사용자별 캡”이 물리적으로 성립하는지 **미확인**) |
| 10 | **broker / WS 구독 필터** | `?prefix=user|claude`만 검증 → **모든 접속자가 모든 워크스페이스 이벤트 수신**. in-process 단일 프로세스 가정 명시 | `workspaces/broker.py:38-66`, `api/workspaces.py:144-161` | **S~M** |
| 11 | **run_history 전역 조회 구멍** | `GET /run-history/{run_id}`가 **workspace 검증 없이 run_id만으로 전량 반환**. `/pipeline/run`의 `workspace`도 “검증 없이 그대로 기록”(주석 명시) | `api/run_history.py:82-92`, `api/pipeline.py:87-90,185-187`, `run_history.py:338-344` | **S** |
| 12 | **서버 파일시스템 쓰기 노드** | `excel_download`가 `params.filename`(“절대 또는 cwd 상대”)로 서버에 직접 write. `discovery_persist`도 `db_path` 임의 지정 가능 | `nodes/library/outputs.py:29-32,61`, `persist.py:20,28-33` | **S~M** |
| 13 | **텔레그램/DART/Naver 토큰 전역** | 전부 프로세스 env 1벌. 텔레그램은 봇 1개 공유(목적지 `chat_id`만 노드 파라미터) | `nodes/library/notify.py:22,58`, `dart/source.py:80`, `dart/_corp_master.py:41`, `.env` 로딩(`main.py:25`) | **M** |
| 14 | **프로세스 내 락 → 다중 워커 대응** | 동시성 방어가 전부 `threading.Lock`/`asyncio.Lock`. JSONL append·SQLite·토큰 파일은 프로세스 간 무보호. `--reload` 단일 워커 전제 | `settings.py:29`, `workspaces/store.py:63`, `run_history.py:202`, `snapshots.py:26`, `broker.py:40`, `chat/session.py:54` | **M~L** (워커를 늘릴 것인지에 따라 갈림) |
| 15 | **배포 경로 신설** | 정적 서빙 코드 0건, 프로덕션 기동 경로 0건, CORS `localhost:5173` 하드코딩, `.cache`가 cwd 상대. 프론트는 `/api`·`/ws` 상대 경로 = Vite 프록시 전제 | `main.py:35,139-144`, `package.json`, `run.ps1`, 신규 배포 산출물 | **M** |
| 16 | **`POST /chat/claude-auth/open-login`** | 인증 없는 엔드포인트가 **서버 머신에 콘솔 창을 띄운다**(`subprocess.Popen(shell=True)`, Windows 전용). “백엔드와 사용자가 같은 머신”이 성립 전제로 주석에 명시 | `api/chat.py:218-226`, `chat/auth.py:36-39,55-59` | **S** (제거/차단은 S, 대체 인증 UX 설계는 별건) |
| 17 | **문서·ADR 개정** | ADR 0007(결정 2·4번, 거부 대안 “인증·인가 도입”), ADR 0010(①·③·④), README·CONTEXT의 “1인용” 정의가 전부 단일 사용자 전제를 **명문화**하고 있음 | `docs/adr/0007`, `docs/adr/0010`, `README.md:11`, `CONTEXT.md:3` | **M** |

### 총 규모 추정

- **백엔드 src**: 반드시 손대야 하는 파일 **약 22개** (main·dependencies·settings·workspaces 2·run_history·chat 6·autotrade 2·api 7 + 노드/데이터소스 일부).
- **백엔드 테스트**: 영속 스토어를 import 하는 **21파일 / 235 테스트**가 1차 영향권(전체 991 중 24%). 이 중 `run_history`(35)·`chat_api`(21)·`workspaces`(19)·`agent_options`(18)·`conversations`(14)·`session`(13)이 밀집 구간.
- **프론트**: 캔버스 키를 다루는 5개 + 스토리지 유틸 4개 + `api.ts` = **10개**. 테스트 영향 범위는 축 설계에 종속(**미확인**).
- **선행 결정(코드 아님)**: ① 인증 모델(ADR 0007 명시 거부 항목의 개정) ② 사용자×캔버스 두 축의 관계 ③ KIS/Claude 자격을 사용자별로 둘지 소유자 공유로 둘지 ④ 워커 수(프로세스 내 락 전제의 유효 범위).

### 반대로, 사용자별로 쪼갤 **필요가 없어 보이는** 자원 (사실 근거)

시장 데이터 캐시는 내용이 사용자 독립적이다 — OHLCV/investor/index Parquet(`cached.py:44-52`), KIS 마스터(`_master.py:162`), 영업일(`source.py:380`), DART corp 매핑(`_corp_master.py:64`), LLM 판단 캐시(`judge.py:155` — ADR 0009가 “캐시 = 백테스트 진실원본, 재현성” 목적으로 규정). 단 **KIS/KIS-trade 토큰 파일**(`kis_token.json`·`kis_trade_token.json`)은 자격에 묶이므로 §6과 같은 축이다.

---

## 6. 미확인 항목 (추측하지 않음)

- `mode=실운영` 거부 가드의 **정확한 코드 위치·라인** (ADR 0006 결정 3번에 정책은 명시. `nodes/library/trade.py` 미열람).
- Parquet 캐시(`cached.py`)의 **파일 락 유무** — 락 코드를 확인하지 않았다.
- Claude Agent SDK가 **호출 단위로 자격(토큰)을 받을 수 있는지** — 현재 코드는 프로세스 env 경로만 사용.
- KIS Open API의 rate limit이 **앱 키 단위인지 계정 단위인지** — 사용자별 캡 분할 가능성 판단에 필요.
- 프론트 440개 테스트 중 사용자 축 도입으로 깨지는 건수.
- `run.ps1`이 방화벽/네트워크 인터페이스를 건드리는지 (grep 범위: `--host`·`0.0.0.0` 없음까지만 확인).
