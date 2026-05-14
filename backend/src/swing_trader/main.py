from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.nodes import router as nodes_router
from .nodes.library import register_all_nodes
from .nodes.registry import clear_registry


@asynccontextmanager
async def lifespan(app: FastAPI):
    clear_registry()
    register_all_nodes()
    yield
    clear_registry()


app = FastAPI(title="swing-trader", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(nodes_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
