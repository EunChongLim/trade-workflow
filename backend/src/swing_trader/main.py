from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.errors import register_exception_handlers
from .api.nodes import router as nodes_router
from .api.pipeline import router as pipeline_router
from .data_sources import CachedDataSource, FinanceDataReaderDataSource
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry


@asynccontextmanager
async def lifespan(app: FastAPI):
    clear_registry()
    register_all_nodes()
    # FinanceDataReader: pykrx의 KRX 호출이 현재 호환성 이슈로 빈 응답을 받기
    # 때문에 기본 어댑터로 채택. KRX 정상화되면 PyKrxDataSource로 교체 가능.
    # CachedDataSource로 wrap — 영업일 OHLCV/investor를 ``.cache/`` Parquet 디스크 캐시.
    base = FinanceDataReaderDataSource()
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
