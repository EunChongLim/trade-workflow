from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.errors import register_exception_handlers
from .api.nodes import router as nodes_router
from .api.pipeline import router as pipeline_router
from .api.settings import router as settings_router
from .data_sources import CachedDataSource, KisDataSource
from .data_sources.errors import DataSourceError
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry
from .settings import DEFAULT_MAX_INFLIGHT, SettingsStore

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
    yield
    clear_registry()


app = FastAPI(title="swing-trader", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)
app.include_router(nodes_router)
app.include_router(pipeline_router)
app.include_router(settings_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
