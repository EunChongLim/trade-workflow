import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .accounts.gate import AuthGateMiddleware
from .accounts.service import AccountService
from .api.accounts import router as accounts_router
from .api.active_runs import router as active_runs_router
from .api.autotrade import router as autotrade_router
from .api.chat import router as chat_router
from .api.cockpit import router as cockpit_router
from .api.errors import register_exception_handlers
from .api.node_builds import router as node_builds_router
from .api.nodes import router as nodes_router
from .api.pipeline import router as pipeline_router
from .api.run_history import router as run_history_router
from .api.settings import router as settings_router
from .api.workspaces import router as workspaces_router
from .data_sources import CachedDataSource, KisDataSource
from .data_sources.errors import DataSourceError
from .deployment import (
    ENV_SCHEDULER,
    configure_logging,
    cors_origins,
    log_startup_warnings,
    resolve_cache_dir,
    scheduler_enabled,
)
from .chat.tools import write_backlog_issue
from .env_keys import EnvKeyStore
from .nodebuild.builder import ClaudeNodeBuilder
from .nodebuild.job import start_build_job
from .nodebuild.registry import NodeBuildRegistry
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry
from .run_admission import RunAdmissionMiddleware, RunSlots
from .settings import (
    DEFAULT_MAX_INFLIGHT,
    DEFAULT_NODE_BUILD_MODEL,
    DEFAULT_NODE_BUILD_TIMEOUT_SEC,
    SettingsStore,
)
from .static_site import ApiPrefixMiddleware, register_frontend_routes
from .user_data import UserStoreRegistry

# backend/.env 우선 로드 — KIS_DATA_APP_KEY/SECRET 등 비밀 값을 파일로 관리.
# 이미 셸 환경변수가 설정돼 있으면 그대로 유지(override=False).
# EnvKeyStore 삭제 시 .env 폴백 복원(이슈 07)도 같은 파일을 본다.
_DOTENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(_DOTENV_PATH, override=False)

# 무인 EOD 스케줄러의 배선 로그 — 틱마다 무엇을 했는지 남긴다(감사 P0 #7).
_scheduler_logger = logging.getLogger("swing_trader.autotrade.tick")
# 기동 배선 로그 — 로그 파일 위치·스케줄러 온오프처럼 "이 프로세스가 무엇으로
# 떴는가"를 남긴다. 무인 운영에서 이 두 줄이 사후 재구성의 출발점이다.
_startup_logger = logging.getLogger("swing_trader.startup")


def start_autotrade_scheduler(app: FastAPI):
    """Phase 2 자동매매 스케줄러 (ADR 0005 개정 S4 / 2026-08-18 발굴·발주 분리)
    — 백엔드 내 얇은 BackgroundScheduler(별 데몬 아님). **잡 두 개**:

      ① 발굴 15:40 — 확정 일봉으로 판정, 원장에 pending 의도 적재(발주 0)
      ② 발주 09:05 — 어제 의도를 정규장 안에서 시장가 집행

    한 잡이 둘을 다 할 수 없다: 일봉 확정은 15:30 이후, 시장가 발주는 15:30
    이전에만 가능하다. 각 잡마다 기동 catch-up 1회.

    lifespan 밖의 이름 있는 함수인 이유: **부르는 것이 곧 계좌에 손대는 결정**이라
    조건 한 줄에 딸려 들어가는 대신 눈에 보이는 자리에 둔다.
    """
    from apscheduler.schedulers.background import BackgroundScheduler

    from .autotrade.daily import (
        BRIEFING_HOUR,
        BRIEFING_MINUTE,
        CLOSE_HOUR,
        CLOSE_MINUTE,
        FILL_CHECK_HOUR,
        FILL_CHECK_MINUTE,
        briefing_tick,
        close_tick,
        fill_check_tick,
    )
    from .autotrade.execute import OPEN_HOUR, OPEN_MINUTE, execution_tick
    from .autotrade.scheduler import EOD_HOUR, EOD_MINUTE, KST, eod_tick

    def _tick(trigger: str) -> None:
        # 반환값을 버리지 않는다 (감사 P0 #7) — 무인 실행이라 이 로그가
        # "그날 무슨 일이 있었나"의 유일한 기록이다. eod_tick 자신이 예외를
        # 잡아 표면화하지만, APScheduler가 조용히 삼키는 경로를 확실히
        # 없애기 위해 여기서도 한 번 더 감싼다.
        try:
            result = eod_tick(
                settings=app.state.settings,
                ledger=app.state.ledger,
                data_source=app.state.data_source,
                trade_client=app.state.trade_client,
                trigger=trigger,
            )
            _scheduler_logger.info("자동매매 EOD 틱(%s) 결과: %s", trigger, result)
        except Exception:
            _scheduler_logger.exception("자동매매 EOD 틱(%s) 예외", trigger)

    def _order_tick(trigger: str) -> None:
        # 발주 잡 — 어제 적재한 pending 의도를 정규장 안에서 집행한다.
        # 발굴 틱과 같은 이유로 반환값을 버리지 않는다.
        try:
            result = execution_tick(
                settings=app.state.settings,
                ledger=app.state.ledger,
                data_source=app.state.data_source,
                trade_client=app.state.trade_client,
                trigger=trigger,
            )
            _scheduler_logger.info("자동매매 발주 틱(%s) 결과: %s", trigger, result)
        except Exception:
            _scheduler_logger.exception("자동매매 발주 틱(%s) 예외", trigger)

    def _notify_tick(name: str, fn, trigger: str, **extra) -> None:
        # 알림 잡 셋(브리핑·체결 확인·마감)의 공용 셸. 이 잡들은 **주문을 내지
        # 않는다** - 계좌·원장을 읽어 문장으로 옮길 뿐이라 새 주문 코드경로가
        # 늘지 않는다. 각 틱이 자기 예외를 잡지만 APScheduler가 조용히
        # 삼키는 경로를 확실히 없애기 위해 여기서도 한 번 더 감싼다.
        try:
            result = fn(
                settings=app.state.settings,
                ledger=app.state.ledger,
                trade_client=app.state.trade_client,
                trigger=trigger,
                **extra,
            )
            _scheduler_logger.info("자동매매 %s 틱(%s) 결과: %s", name, trigger, result)
        except Exception:
            _scheduler_logger.exception("자동매매 %s 틱(%s) 예외", name, trigger)

    def _briefing(trigger: str) -> None:
        _notify_tick("아침 브리핑", briefing_tick, trigger,
                     data_source=app.state.data_source)

    def _fill_check(trigger: str) -> None:
        _notify_tick("체결 확인", fill_check_tick, trigger)

    def _close(trigger: str) -> None:
        _notify_tick("마감 보고", close_tick, trigger,
                     data_source=app.state.data_source)

    scheduler = BackgroundScheduler()
    scheduler.add_job(
        _tick,
        "cron",
        args=["cron"],
        hour=EOD_HOUR,
        minute=EOD_MINUTE,
        timezone=KST,
    )
    scheduler.add_job(
        _order_tick,
        "cron",
        args=["cron"],
        hour=OPEN_HOUR,
        minute=OPEN_MINUTE,
        timezone=KST,
    )
    # 알림 4종 (S1) — 아침 브리핑 08:30 · 체결 후속 확인 09:20 · 마감 16:00.
    # **기동 catch-up을 두지 않는다**: 이 잡들은 "그 시각에 알린다"가 전부라,
    # 재기동할 때마다 지난 브리핑이 다시 오면 알림이 소음이 된다(정작 사고
    # 알림이 묻힌다 - 발굴/발주의 catch-up은 계좌 상태를 따라잡는 것이라
    # 목적이 다르다).
    for job, hour, minute in (
        (_briefing, BRIEFING_HOUR, BRIEFING_MINUTE),
        (_fill_check, FILL_CHECK_HOUR, FILL_CHECK_MINUTE),
        (_close, CLOSE_HOUR, CLOSE_MINUTE),
    ):
        scheduler.add_job(
            job, "cron", args=["cron"], hour=hour, minute=minute, timezone=KST
        )
    # 기동 catch-up — 즉시 1회(비차단), 두 잡 각각.
    # 발굴: run_eod가 "EOD 시각 이후"인지 스스로 판정하므로(is_after_eod)
    #   오전 재기동은 여기서 실행되지 않고 그날 정규 15:40 실행이 담당한다
    #   (감사 P0 #3). catch-up이 하는 일도 *의도 적재*까지다 — 집행은 하지
    #   않는다(발굴 잡은 애초에 발주하지 않는다).
    # 발주: run_execution이 "발주 창(09:05~15:30) 안인가"를 스스로 판정한다.
    #   장 밖 기동이면 무동작이고 의도는 그대로 남아 다음 개장 cron이 집행한다.
    #   장중 기동이면 어제 의도를 지금 집행한다 — 늦었지만 같은 세션이고,
    #   묵은 의도는 만료 정책이 따로 걸러낸다.
    scheduler.add_job(_tick, "date", args=["startup-catchup"])
    scheduler.add_job(_order_tick, "date", args=["startup-catchup"])
    scheduler.start()
    _startup_logger.info(
        "자동매매 스케줄러 기동 - 발굴 %02d:%02d / 발주 %02d:%02d KST "
        "(기동 catch-up 각 1회) · 알림 브리핑 %02d:%02d / 체결확인 %02d:%02d / "
        "마감 %02d:%02d KST",
        EOD_HOUR,
        EOD_MINUTE,
        OPEN_HOUR,
        OPEN_MINUTE,
        BRIEFING_HOUR,
        BRIEFING_MINUTE,
        FILL_CHECK_HOUR,
        FILL_CHECK_MINUTE,
        CLOSE_HOUR,
        CLOSE_MINUTE,
    )
    return scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 저장소 뿌리는 **주입 가능**하다 (루프 3 차단 이슈 A) — 기본은 종전 규약인
    # cwd 상대 ``.cache/``이고, ``SWING_TRADER_CACHE_DIR``로 옮길 수 있다. 테스트가
    # 실 데이터(워크스페이스·원장·설정)에 닿지 않게 하는 잠금장치가 여기다.
    cache_dir = resolve_cache_dir()
    app.state.cache_dir = cache_dir
    # 로깅 싱크 (루프 3 차단 이슈 C) — **가장 먼저** 단다. 이 아래에서 나오는
    # 기동 경고·배선 로그가 파일에 남아야 무인 운영의 사후 재구성이 가능하다.
    # lifespan에 두는 이유는 아래 경고와 같다: 어떤 진입점으로 떴든 반드시 돈다.
    log_path = configure_logging(cache_dir)
    # 배포 형태 경고 (이슈 17 B·C항) — 비루프백 바인드(HTTPS 미종단·평문 쿠키)와
    # 다중 워커(프로세스 내 락이 갈려 원자적 쓰기가 깨짐)를 **기동 로그에서** 알린다.
    # lifespan에 두는 이유: 어떤 진입점으로 떴든(serve.py / uvicorn 직접) 반드시 돈다.
    log_startup_warnings()
    if log_path is not None:
        _startup_logger.info("로그 파일: %s", log_path)
    clear_registry()
    register_all_nodes()
    # KIS Open API 단독 (ADR 0004) — 실전 데이터 키(.env KIS_DATA_*).
    # CachedDataSource로 wrap — OHLCV/investor를 ``.cache/`` Parquet 디스크 캐시
    # (KIS는 종목당 1요청·rate-limit 준수라 콜드 스캔 캐시가 필수).
    base = KisDataSource.from_env(cache_dir)
    app.state.data_source = CachedDataSource(base, cache_dir=cache_dir)
    # KIS 자격증명 핫리로드(이슈 07 후속) — env-keys PUT/DELETE가 kis_reload를
    # 통해 이 인스턴스의 내부 클라이언트를 제자리 재조립한다(재시작 불필요).
    app.state.kis_data_source = base
    # user_stores 레지스트리는 이 값이 서기 전(import 시점)에 이미 만들어져
    # 있다 — 생성자 인자로는 배선이 안 되므로 여기서 늦게 채운다(AI 패널
    # run_backtest용, user_data.UserStoreRegistry.set_data_source 참조).
    app.state.user_stores.set_data_source(app.state.data_source)
    # 동시 in-flight 캡 (ADR 0004 "추가") — 영속 설정을 시작 시 공유
    # KisClient에 적용. 설정 PUT이 같은 클라이언트에 라이브 반영.
    # **전역 설정**: 공유 자원 정책 + 거래 평면만. 개인 취향(chat_model 등)은
    # 사용자별 저장소로 갈렸다 (이슈 14 C항 — user_data.PERSONAL_SETTING_KEYS).
    app.state.settings = SettingsStore(cache_dir / "settings.json")
    # 워크스페이스 저장소·broker·스냅샷·실행 이력·AI 대화는 **사용자별**이라
    # 여기서 조립하지 않는다 — `app.state.user_stores`(아래 import 시점 배선)가
    # 요청의 사용자를 보고 해석한다 (ADR 0007 결정 3·5번은 사용자 안에서 유효).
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
    # 6b 뉴스 노드 — Naver 검색 어댑터 + claude -p 판단 어댑터 (issue와 동일
    # 결: 키는 호출 시 검증(NAVER_*), claude는 OAuth 재사용). NewsScoreNode가
    # ExecutionContext로 받는다.
    from .data_sources.naver_news import ClaudeNewsJudge, NaverNewsSource

    app.state.news_source = NaverNewsSource()
    app.state.news_judge = ClaudeNewsJudge(cache_dir / "news_judge")
    # AI 패널 실행기(chat/backtest_runner)도 같은 LLM 어댑터를 쓴다 —
    # data_source와 같은 늦은 배선 경로(user_data.set_data_source 참조).
    app.state.user_stores.set_llm_adapters(
        disclosure_source=app.state.disclosure_source,
        issue_judge=app.state.issue_judge,
        news_source=app.state.news_source,
        news_judge=app.state.news_judge,
    )
    # AI 패널 RunHistory·스냅샷·채팅 매니저는 **사용자별** — user_stores가 지연
    # 조립한다 (이슈 14 A항). 여기 남는 것은 전역 자원뿐이다.
    from .chat.auth import ClaudeAuthService

    # Claude 연결 (이슈 04) — 저장된 장기 토큰을 env로 복원.
    # **전역 1벌이 의도된 자원**이다: 앱 내 AI는 소유자 구독을 공유한다
    # (PRD 명시 비목표 — UI가 그 사실을 고지한다). 어댑터·judge 스폰 전에
    # 생성해 CLAUDE_CODE_OAUTH_TOKEN 주입이 선행되게 한다.
    app.state.claude_auth = ClaudeAuthService(cache_dir / "chat")
    # 무인 자동매매 스케줄러 — **기동은 명시 옵트인이다** (루프 3 차단 이슈 A).
    # 이 잡들은 실 KIS 모의계좌 클라이언트를 물고 기동 즉시 한 번 도는 catch-up을
    # 가진다. "앱을 띄우면 딸려 온다"는 형태였을 때 `TestClient(app)` 한 줄이 곧
    # 실주문 경로였다 — pytest가 09:05~15:30에 돌면 실제 주문이 나가고, 15:40
    # 이후면 그날 거래일을 "처리됨"으로 찍어 정규 실행을 훔쳤다.
    # 프로덕션 진입점(`serve.py`)이 ``SWING_TRADER_SCHEDULER``를 세우므로
    # `run.ps1 -Prod` 경로는 종전과 똑같이 뜬다. 개발 서버(`uvicorn --reload`)에서
    # 무인 매매를 돌리려면 같은 변수를 직접 켜면 된다.
    if scheduler_enabled():
        app.state.scheduler = start_autotrade_scheduler(app)
    else:
        app.state.scheduler = None
        _startup_logger.info(
            "자동매매 스케줄러 미기동 - %s 미설정 "
            "(프로덕션 기동 `python -m swing_trader.serve` 가 자동으로 켠다)",
            ENV_SCHEDULER,
        )
    yield
    if app.state.scheduler is not None:
        app.state.scheduler.shutdown(wait=False)
    clear_registry()


app = FastAPI(title="swing-trader", lifespan=lifespan)

# 계정·세션 저장소는 **lifespan이 아니라 import 시점**에 조립한다 (이슈 13).
# 두 가지가 걸려 있다:
#  1. 인증 게이트는 lifespan 실행 여부와 무관하게 살아 있어야 한다. 기존 API
#     테스트 상당수가 lifespan 없이 ``TestClient(app)``을 쓴다 — 그때 게이트가
#     조용히 열려 버리면 "테스트에선 통과, 운영에선 잠김"의 반대(더 나쁜 쪽)가 된다.
#  2. 저장소는 경로만 받는 순수 파일 스토어라 조립 비용이 사실상 0이다.
# 경로 규약은 나머지 저장소와 같은 cwd 상대 ``.cache/``.
# 뿌리는 lifespan과 같은 판정자를 쓴다 — 여기만 cwd에 못 박혀 있으면 뿌리를
# 옮겼을 때 계정만 옛 자리에 남는다. (import 시점이라 env는 그 전에 서 있어야 한다.)
app.state.accounts = AccountService(resolve_cache_dir())

# 사용자별 저장소 레지스트리도 **같은 이유로 import 시점**이다 (이슈 14 A항):
# 격리는 lifespan 실행 여부에 기대면 안 된다. 실제 스토어는 사용자별 지연
# 생성이라 여기서 드는 비용은 0이고, 소유자의 첫 접근 때 전역 데이터 이관
# (이슈 14 B항)이 스토어 조립 **전에** 한 번 돈다.
# 런타임 API 키(설정 모달 표) — load_dotenv **뒤에** 적용해 스토어가 .env를
# 덮는다(UI에서 고친 값 = 최신 의도). 동적 노드(ADR 0015)의 키 등록 면.
app.state.env_keys = EnvKeyStore(
    resolve_cache_dir() / "env_keys.json", dotenv_path=_DOTENV_PATH
)
app.state.env_keys.apply_to_environ()

# 노드 빌드 레지스트리(ADR 0015) — 저장소가 하나라 프로세스 전역 1개. import
# 시점 조립(순수 파일 경로 — 비용 0). 잡 기동 배선은 아래 _start_node_build.
app.state.node_builds = NodeBuildRegistry(
    history_path=resolve_cache_dir() / "node_builds.jsonl"
)

app.state.user_stores = UserStoreRegistry(
    resolve_cache_dir(),
    # AI의 `create_dev_issue`는 저장소의 개발 백로그에 쓴다 — 제품 데이터가
    # 아니라 개발 산출물이라 사용자별로 쪼개지 않는다.
    scratch_root=Path(__file__).resolve().parents[3] / ".scratch",
    node_builds=app.state.node_builds,
    # run_backtest(AI 실행기)용 data_source는 **여기서 넘기지 않는다** — 이
    # 줄은 import 시점에 돌고(위 주석과 같은 이유로 lifespan 밖), 반면
    # `app.state.data_source`는 lifespan(221행) 안에서만 채워진다. 지금 읽으면
    # 항상 미설정 — TestClient(app)도 lifespan 없이 흔히 뜨므로 "나중엔
    # 채워진다"고 가정할 수도 없다. 실제 배선은 lifespan이 자기 값을 채운
    # 직후 `set_data_source`로 늦게 흘려보낸다(아래).
)

# 노드 빌드 잡 실물 배선(ADR 0015) — approve REST가 이 starter를 부른다.
# 요청 시점에만 돌므로 settings(lifespan 조립)를 읽을 수 있지만, lifespan 없는
# 조립(TestClient)에서도 안전하게 기본값으로 폴백한다.
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _start_node_build(build_id: str) -> None:
    settings = getattr(app.state, "settings", None)
    model = (
        settings.get("node_build_model", DEFAULT_NODE_BUILD_MODEL)
        if settings is not None
        else DEFAULT_NODE_BUILD_MODEL
    )
    timeout_raw = (
        settings.get("node_build_timeout_sec", DEFAULT_NODE_BUILD_TIMEOUT_SEC)
        if settings is not None
        else DEFAULT_NODE_BUILD_TIMEOUT_SEC
    )
    try:
        timeout = float(timeout_raw)
    except (TypeError, ValueError):  # settings.json 손편집 오타 관용 — 어댑터 관례
        timeout = float(DEFAULT_NODE_BUILD_TIMEOUT_SEC)
    start_build_job(
        app.state.node_builds,
        build_id,
        repo_root=_REPO_ROOT,
        builder=ClaudeNodeBuilder(model=model, timeout_sec=timeout),
        on_backlog=lambda title, body: write_backlog_issue(
            _REPO_ROOT / ".scratch", title, body
        ),
    )


app.state.node_build_starter = _start_node_build

# 미들웨어 순서 — Starlette은 **나중에 추가한 것이 바깥쪽**이다.
# 바깥 → 안쪽:  ApiPrefixMiddleware → CORS → AuthGate → RunAdmission → 라우터
#
#  1. ApiPrefix가 가장 바깥: 프로덕션 단일 오리진에서 들어오는 ``/api/...``를
#     Vite 프록시와 같은 규칙으로 벗긴다. 게이트보다 **반드시 바깥**이어야 한다 —
#     접두사가 붙은 채로 게이트에 닿으면 화이트리스트·소유자 전용 목록 어디에도
#     매칭되지 않아 인가가 fail-open 된다 (static_site.py 참조).
#  2. CORS가 게이트를 감싸야 preflight/에러 응답에도 CORS 헤더가 붙는다
#     (게이트는 OPTIONS를 통과시킨다).
#  3. RunAdmission은 게이트 **안쪽**: 게이트가 scope에 심어 둔 사용자를 읽는다.
#     실행 슬롯 카운터는 ``app.state``에도 걸어 둔다 — 미들웨어 스택을 파헤치지
#     않고 상태를 관찰할 수 있게(테스트·향후 진단용). 같은 객체 하나다.
app.state.run_slots = RunSlots()
app.add_middleware(RunAdmissionMiddleware, slots=app.state.run_slots)
app.add_middleware(AuthGateMiddleware)

app.add_middleware(
    CORSMiddleware,
    # 하드코딩 제거 (이슈 17 B항). 기본은 개발 오리진 1건 — 기존 동작 그대로이고,
    # 추가는 ``SWING_TRADER_ALLOWED_ORIGINS``(CSRF 판정과 같은 변수) 하나로 한다.
    allow_origins=cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(ApiPrefixMiddleware)

register_exception_handlers(app)
app.include_router(accounts_router)
app.include_router(nodes_router)
app.include_router(pipeline_router)
app.include_router(settings_router)
app.include_router(autotrade_router)
app.include_router(workspaces_router)
app.include_router(run_history_router)
app.include_router(active_runs_router)
app.include_router(chat_router)
app.include_router(cockpit_router)
app.include_router(node_builds_router)


# HEAD도 함께 등록한다 — FastAPI의 ``APIRoute``는 Starlette과 달리 GET에 HEAD를
# 자동으로 붙이지 않는다. 게이트가 ``("HEAD", "/health")``를 공개해도 라우트가
# 없으면 405라, HEAD로 찌르는 헬스체크 도구에는 여전히 실패로 보인다 (이슈 17 N-2).
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.head("/health", include_in_schema=False)
def health_head() -> dict[str, str]:
    return {"status": "ok"}


# 프론트 빌드 서빙은 **맨 마지막**에 붙인다 (이슈 17 A항) — catch-all이라
# 앞선 라우터가 항상 먼저 매칭돼야 한다. 빌드가 없으면(개발 모드) 이 라우트는
# 404 안내를 낼 뿐이고, 화면은 Vite dev 서버(:5173)가 그린다.
register_frontend_routes(app)
