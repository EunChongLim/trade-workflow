from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.errors import register_exception_handlers
from .api.nodes import router as nodes_router
from .api.pipeline import router as pipeline_router
from .data_sources import CachedDataSource, PyKrxDataSource
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry

# backend/.env 우선 로드 — KRX_ID/KRX_PW 등 비밀 값을 파일로 관리.
# 이미 셸 환경변수가 설정돼 있으면 그대로 유지(override=False).
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    clear_registry()
    register_all_nodes()
    # PyKrxDataSource를 기본 어댑터로 채택 — pykrx 1.2.x에서 OHLCV/지수/시총/티커
    # 리스트는 모두 정상 동작. 외국인/기관 순매수(get_market_trading_value_by_date)는
    # KRX 회원 인증이 필요하며 KRX_ID / KRX_PW 환경변수가 설정돼 있을 때만 동작.
    # 환경변수 없으면 외국인/기관/수급 노드는 사용 시 안내 에러를 던진다.
    # CachedDataSource로 wrap — 영업일 OHLCV/investor를 ``.cache/`` Parquet 디스크 캐시.
    base = PyKrxDataSource()
    app.state.data_source = CachedDataSource(base, cache_dir=Path(".cache"))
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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
