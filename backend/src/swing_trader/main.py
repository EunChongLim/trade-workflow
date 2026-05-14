from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.errors import register_exception_handlers
from .api.nodes import router as nodes_router
from .api.pipeline import router as pipeline_router
from .data_sources import PyKrxDataSource
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry


@asynccontextmanager
async def lifespan(app: FastAPI):
    clear_registry()
    register_all_nodes()
    app.state.data_source = PyKrxDataSource()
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
