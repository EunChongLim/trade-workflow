from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .accounts.gate import AuthGateMiddleware
from .accounts.service import AccountService
from .api.accounts import router as accounts_router
from .api.autotrade import router as autotrade_router
from .api.chat import router as chat_router
from .api.errors import register_exception_handlers
from .api.nodes import router as nodes_router
from .api.pipeline import router as pipeline_router
from .api.run_history import router as run_history_router
from .api.settings import router as settings_router
from .api.workspaces import router as workspaces_router
from .data_sources import CachedDataSource, KisDataSource
from .data_sources.errors import DataSourceError
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry
from .settings import DEFAULT_MAX_INFLIGHT, SettingsStore
from .workspaces import WorkspaceBroker, WorkspaceStore

# backend/.env 우선 로드 — KIS_DATA_APP_KEY/SECRET 등 비밀 값을 파일로 관리.
# 이미 셸 환경변수가 설정돼 있으면 그대로 유지(override=False).
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    clear_registry()
    register_all_nodes()
    # KIS Open API 단독 (ADR 0004) — 실전 데이터 키(.env KIS_DATA_*).
    # CachedDataSource로 wrap — OHLCV/investor를 ``.cache/`` Parquet 디스크 캐시
    # (KIS는 종목당 1요청·rate-limit 준수라 콜드 스캔 캐시가 필수).
    cache_dir = Path(".cache")
    base = KisDataSource.from_env(cache_dir)
    app.state.data_source = CachedDataSource(base, cache_dir=cache_dir)
    # 동시 in-flight 캡 (ADR 0004 "추가") — 영속 설정을 시작 시 공유
    # KisClient에 적용. 설정 PUT이 같은 클라이언트에 라이브 반영.
    app.state.settings = SettingsStore(cache_dir / "settings.json")
    # Claude–Canvas 협업 워크스페이스 저장소 + WS push broker (ADR 0007 결정 3·5번).
    app.state.broker = WorkspaceBroker()
    app.state.workspaces = WorkspaceStore(
        cache_dir / "workspaces", broker=app.state.broker
    )
    app.state.kis_client = base.client
    base.client.set_limit(
        app.state.settings.get("max_inflight", DEFAULT_MAX_INFLIGHT)
    )
    # Phase 2 모의 주문 클라이언트 (ADR 0005/0006) — KIS_TRADE_* 있을
    # 때만 조립(선택적). 미설정이면 None → 앱은 정상 기동하고 TradeNode
    # 실테스트 실행 시에만 명확한 안내 에러. 모의 도메인은 코드 고정.
    try:
        from .data_sources.kis._trade_client import KisTradeClient

        app.state.trade_client = KisTradeClient.from_env(cache_dir)
    except DataSourceError:
        app.state.trade_client = None
    # Phase 2 로컬 원장 (ADR 0005 개정 S3) — 진실 아님, 주문 의도·처리한
    # 거래일만. persist.py와 동일 .cache/swing-trader.db(테이블 분리).
    # 로컬 SQLite라 자격증명 불요 — 항상 가용(trade_client와 대칭 주입).
    from .autotrade.ledger import PaperLedger

    app.state.ledger = PaperLedger(cache_dir / "swing-trader.db")
    # ⑥ LLM 이슈 노드 (ADR 0009) — DART 공시 소스 + claude -p 판단 어댑터.
    # 키 불요 조립(DART_API_KEY는 호출 시 검증, claude는 OAuth 재사용). IssueScoreNode가
    # ExecutionContext로 받는다 — data_source/ledger와 동일 주입 채널.
    from .data_sources.dart import DartDisclosureSource
    from .llm import ClaudeIssueJudge

    app.state.disclosure_source = DartDisclosureSource(cache_dir)
    app.state.issue_judge = ClaudeIssueJudge(cache_dir / "issue_judge")
    # AI 패널 RunHistory — POST·WS 양 파이프라인 실행 결과 ring buffer (ADR 0010).
    from .run_history import RunHistory

    # 이력 승격으로 레코드가 커져(거래 전량+curve) ring 50→30 하향
    app.state.run_history = RunHistory(maxlen=30, path=cache_dir / "run_history.jsonl")
    # 워크스페이스 스냅샷 저장소 (ADR 0010) — 쓰기 전 자동 백업·복원.
    # AI 쓰기(chat tools) + 사용자 PUT 덮어쓰기 양쪽이 공유 — 사용자 저장이
    # 회전에 끼므로 keep을 20→50 상향 (파일 수 KB, 비용 무시 가능).
    from .chat.snapshots import WorkspaceSnapshotStore

    app.state.snapshots = WorkspaceSnapshotStore(
        cache_dir / "workspace_snapshots", keep=50
    )
    # AI 패널 채팅 매니저 (ADR 0010 Task 10) — ClaudeAgentAdapter(OAuth·키0)
    # + ChatSessionManager. chat_model·턴 타임아웃은 어댑터가 settings를
    # 매 턴 재조회(핫 반영 — PUT 후 다음 턴부터 적용).
    from .chat.agent import ClaudeAgentAdapter
    from .chat.auth import ClaudeAuthService
    from .chat.session import ChatSessionManager
    from .chat.tools import ChatToolService

    # Claude 연결 (이슈 04) — 저장된 장기 토큰을 env로 복원.
    # 어댑터·judge 스폰 전에 생성해 CLAUDE_CODE_OAUTH_TOKEN 주입이 선행되게 한다.
    app.state.claude_auth = ClaudeAuthService(cache_dir / "chat")

    chat_tools = ChatToolService(
        workspaces=app.state.workspaces,
        snapshots=app.state.snapshots,
        run_history=app.state.run_history,
        scratch_root=Path(__file__).resolve().parents[3] / ".scratch",
    )
    chat_adapter = ClaudeAgentAdapter(
        chat_tools,
        settings=app.state.settings,
        state_dir=cache_dir / "chat",
    )
    app.state.chat_manager = ChatSessionManager(chat_adapter, log_dir=cache_dir / "chat")
    # Phase 2 EOD 스케줄러 (ADR 0005 개정 S4) — 백엔드 내 얇은
    # BackgroundScheduler(별 데몬 아님). 매 영업일 KST 15:40 활성 스펙
    # 자동 구동 + 기동 catch-up 1회(오늘만). 결정 로직은 run_eod 공유.
    from apscheduler.schedulers.background import BackgroundScheduler

    from .autotrade.scheduler import EOD_HOUR, EOD_MINUTE, KST, eod_tick

    def _tick() -> None:
        eod_tick(
            settings=app.state.settings,
            ledger=app.state.ledger,
            data_source=app.state.data_source,
            trade_client=app.state.trade_client,
        )

    scheduler = BackgroundScheduler()
    scheduler.add_job(
        _tick, "cron", hour=EOD_HOUR, minute=EOD_MINUTE, timezone=KST
    )
    scheduler.add_job(_tick, "date")  # 기동 catch-up — 즉시 1회(비차단)
    scheduler.start()
    app.state.scheduler = scheduler
    yield
    scheduler.shutdown(wait=False)
    clear_registry()


app = FastAPI(title="swing-trader", lifespan=lifespan)

# 계정·세션 저장소는 **lifespan이 아니라 import 시점**에 조립한다 (이슈 13).
# 두 가지가 걸려 있다:
#  1. 인증 게이트는 lifespan 실행 여부와 무관하게 살아 있어야 한다. 기존 API
#     테스트 상당수가 lifespan 없이 ``TestClient(app)``을 쓴다 — 그때 게이트가
#     조용히 열려 버리면 "테스트에선 통과, 운영에선 잠김"의 반대(더 나쁜 쪽)가 된다.
#  2. 저장소는 경로만 받는 순수 파일 스토어라 조립 비용이 사실상 0이다.
# 경로 규약은 나머지 저장소와 같은 cwd 상대 ``.cache/``.
app.state.accounts = AccountService(Path(".cache"))

# 게이트를 **CORS보다 먼저 추가**한다 — Starlette은 나중에 추가한 미들웨어가
# 바깥쪽이므로, 이 순서라야 CORS가 게이트를 감싸 preflight/에러 응답에도
# CORS 헤더가 붙는다 (게이트는 OPTIONS를 통과시킨다).
app.add_middleware(AuthGateMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)
app.include_router(accounts_router)
app.include_router(nodes_router)
app.include_router(pipeline_router)
app.include_router(settings_router)
app.include_router(autotrade_router)
app.include_router(workspaces_router)
app.include_router(run_history_router)
app.include_router(chat_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
