"""HTTP API: POST /ask answers a question through the graph, GET /health reports the services.

Run it with `uv run --env-file .env python -m orchestrator` (binds 127.0.0.1:8000).
"""

import asyncio
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from orchestrator import graph, llm
from orchestrator.api_contract import (
    AskRequest,
    AskResponse,
    ErrorDetail,
    HealthComponents,
    HealthResponse,
)
from orchestrator.mock_server import ALLOWED_ORIGINS

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver

ASK_WORKERS = 4
ASK_TIMEOUT_S = 90.0
GRAPH_DEADLINE_S = 88.0
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
MS_PER_SECOND = 1000


def create_app(checkpointer: "BaseCheckpointSaver | None" = None, warm_up: bool = True) -> FastAPI:
    """Build the API; the lifespan compiles the graphs and starts the worker pool."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.graphs = graph.build_graphs(checkpointer)
        pool = ThreadPoolExecutor(max_workers=ASK_WORKERS, thread_name_prefix="ask")
        app.state.pool = pool
        try:
            yield
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="SovereignFin-3M API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=False,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

    @app.post("/ask", response_model=AskResponse, responses={503: {"model": ErrorDetail}})
    async def ask(request: AskRequest) -> Response | AskResponse:
        started = time.perf_counter()
        llm.ensure_configured(request.mode)
        deadline = time.monotonic() + GRAPH_DEADLINE_S
        work = asyncio.get_running_loop().run_in_executor(
            app.state.pool, graph.answer, app.state.graphs, request, deadline
        )
        response = await asyncio.wait_for(work, ASK_TIMEOUT_S)
        latency_ms = max(0, round((time.perf_counter() - started) * MS_PER_SECOND))
        return response.model_copy(update={"latency_ms": latency_ms, "mode": request.mode})

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        components = HealthComponents(
            llm=_status(_llm_up()), qdrant=_status(_qdrant_up()), postgres=_status(_postgres_up())
        )
        up = components.llm == components.qdrant == components.postgres == "up"
        return HealthResponse(status="ok" if up else "degraded", components=components)

    return app


def _status(up: bool) -> str:
    return "up" if up else "down"


def _llm_up() -> bool:
    return False


def _qdrant_up() -> bool:
    return False


def _postgres_up() -> bool:
    return False


app = create_app()
