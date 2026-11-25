"""HTTP API: POST /ask answers a question through the graph, GET /health reports the services.

Run it with `uv run --env-file .env python -m orchestrator` (binds 127.0.0.1:8000).
"""

import logging
import os

os.environ["HF_HUB_OFFLINE"] = "1"
for _tracing_name in (
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING",
):
    os.environ[_tracing_name] = "false"
logging.getLogger("httpx").setLevel(logging.WARNING)

import asyncio  # noqa: E402
import sqlite3  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from collections.abc import AsyncIterator, Callable  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from contextlib import ExitStack, asynccontextmanager  # noqa: E402
from pathlib import Path  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

import psycopg  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.encoders import jsonable_encoder  # noqa: E402
from fastapi.exception_handlers import http_exception_handler  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402
from langgraph.checkpoint.base import BaseCheckpointSaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402
from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402
from psycopg.conninfo import conninfo_to_dict  # noqa: E402
from starlette.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402
from starlette.types import ASGIApp, Message, Receive, Scope, Send  # noqa: E402

from database.queries import QueryError  # noqa: E402
from orchestrator import graph, llm, safety  # noqa: E402
from orchestrator.api_contract import (  # noqa: E402
    AskRequest,
    AskResponse,
    ErrorDetail,
    HealthComponents,
    HealthResponse,
)
from orchestrator.mock_server import ALLOWED_ORIGINS  # noqa: E402
from rag_engine import api as rag_api  # noqa: E402
from rag_engine.store import RetrievalError  # noqa: E402

logger = logging.getLogger(__name__)

ASK_WORKERS = 4
ASK_TIMEOUT_S = 90.0
GRAPH_DEADLINE_S = 88.0
RETRY_AFTER_S = "20"
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
LIBPQ_OVERRIDES = ("PGHOSTADDR", "PGSERVICE")
CHECKPOINT_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "checkpoints" / "orchestrator.sqlite"
)
POSTGRES_CONNECT_TIMEOUT_S = 2
WARM_UP_QUERY = "warm up"
HEALTH_QUERY = "health"
MS_PER_SECOND = 1000
REDACTED_LOGGERS = ("", "uvicorn", "uvicorn.error", "uvicorn.access")
# Secrets the server never uses; it drops them from its environment once the log filter has them.
UNUSED_SECRET_NAMES = (
    "DATABASE_URL_OWNER",
    "DATABASE_URL_ADMIN",
    "POSTGRES_PASSWORD",
    "SF_OWNER_PASSWORD",
)
ASK_PATH = "/ask"
MAX_BODY_BYTES = 32 * 1024
ECHOED_ERROR_KEYS = ("input", "ctx")
BODY_NOT_PARSED = "There was an error parsing the body"  # json.loads error other than bad syntax
UNPARSABLE_BODY = {"type": "json_invalid", "loc": ["body", 0], "msg": "JSON decode error"}

ERROR_RESPONSES = {500: {"model": ErrorDetail}, 503: {"model": ErrorDetail}}
LLM_UNAVAILABLE = "LLM unavailable"
QDRANT_UNAVAILABLE = "Qdrant unavailable"
POSTGRES_UNAVAILABLE = "Postgres unavailable"
INTERNAL_ERROR = "Internal error"
BODY_TOO_LARGE = "Request body too large"
NOT_LOOPBACK = "{key} must point to 127.0.0.1"
CHECKPOINT_FOLDER_FAILED = "The checkpoint folder data/checkpoints cannot be created ({error})."
CHECKPOINT_FILE_FAILED = (
    "The checkpoint database data/checkpoints/orchestrator.sqlite "
    "cannot be opened for writing ({error})."
)


class StartupError(RuntimeError):
    """The server cannot start safely; the message is one friendly line."""


def _not_loopback(key: str) -> StartupError:
    return StartupError(NOT_LOOPBACK.format(key=key))


def _entries_are_loopback(value: str) -> bool:
    return all(entry in LOOPBACK_HOSTS for entry in value.split(","))


def _check_database_url(url: str) -> None:
    for name in LIBPQ_OVERRIDES:
        if name in os.environ:
            raise _not_loopback(name)
    try:
        parts = conninfo_to_dict(url)
    except Exception:
        raise _not_loopback("DATABASE_URL") from None
    if "service" in parts or "host" not in parts:
        raise _not_loopback("DATABASE_URL")
    if not _entries_are_loopback(str(parts["host"])):
        raise _not_loopback("DATABASE_URL")
    if "hostaddr" in parts and not _entries_are_loopback(str(parts["hostaddr"])):
        raise _not_loopback("DATABASE_URL")


def _check_qdrant_url(url: str) -> None:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        raise _not_loopback("QDRANT_URL") from None
    if host not in LOOPBACK_HOSTS:
        raise _not_loopback("QDRANT_URL")


def _check_loopback() -> None:
    """Refuse to start when the database or vector store is not on this machine."""
    if url := os.environ.get("DATABASE_URL", ""):
        _check_database_url(url)
    if qdrant := os.environ.get("QDRANT_URL", ""):
        _check_qdrant_url(qdrant)


def _open_checkpoint_db() -> sqlite3.Connection:
    """Open the checkpoint database and prove it can be written."""
    try:
        CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StartupError(CHECKPOINT_FOLDER_FAILED.format(error=type(exc).__name__)) from None
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(CHECKPOINT_PATH, check_same_thread=False)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE sf_write_probe (x)")
        conn.rollback()
    except (sqlite3.Error, OSError) as exc:
        if conn is not None:
            conn.close()
        raise StartupError(CHECKPOINT_FILE_FAILED.format(error=type(exc).__name__)) from None
    return conn


def check_startup() -> None:
    """Run the checks that must pass before the server binds its port."""
    _check_loopback()
    _open_checkpoint_db().close()


def _install_redaction() -> Callable[[], None]:
    """Hide secret values in every log handler; the result undoes it."""
    secret_filter = safety.RedactSecretsFilter()
    root = logging.getLogger()
    added = None
    if not root.handlers:
        added = logging.StreamHandler(sys.stderr)
        root.addHandler(added)
    handlers = [h for name in REDACTED_LOGGERS for h in logging.getLogger(name).handlers]
    for handler in handlers:
        handler.addFilter(secret_filter)

    def remove() -> None:
        for handler in handlers:
            handler.removeFilter(secret_filter)
        if added is not None:
            root.removeHandler(added)

    return remove


def _hide_unused_secrets() -> Callable[[], None]:
    """Remove UNUSED_SECRET_NAMES from the environment; the result puts them back."""
    hidden = {name: os.environ.pop(name) for name in UNUSED_SECRET_NAMES if name in os.environ}
    return lambda: os.environ.update(hidden)


@asynccontextmanager
async def _run_lifespan(
    app: FastAPI, checkpointer: BaseCheckpointSaver | None, warm_up: bool
) -> AsyncIterator[None]:
    with ExitStack() as stack:
        stack.callback(_install_redaction())
        stack.callback(_hide_unused_secrets())
        _check_loopback()
        saver = checkpointer
        if saver is None:
            conn = _open_checkpoint_db()
            stack.callback(conn.close)
            # Only langgraph's own safe types are revived, never a class a checkpoint names.
            saver = SqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
        app.state.graphs = graph.build_graphs(saver)
        pool = ThreadPoolExecutor(max_workers=ASK_WORKERS, thread_name_prefix="ask")
        app.state.pool = pool
        stack.callback(pool.shutdown, wait=False, cancel_futures=True)
        if warm_up:
            _warm_up()
        yield


def _warm_up() -> None:
    try:
        rag_api.search(WARM_UP_QUERY, k=1)
    except Exception as exc:
        logger.warning("Warm-up search failed: %s", type(exc).__name__)


def _error_reply(status: int, text: str, retry_after: bool = False) -> JSONResponse:
    headers = {"Retry-After": RETRY_AFTER_S} if retry_after else None
    return JSONResponse(status_code=status, content={"detail": text}, headers=headers)


def _map_error(exc: Exception) -> JSONResponse:
    if isinstance(exc, llm.LLMError):
        if exc.kind == "not_configured":
            return _error_reply(503, str(exc))
        return _error_reply(503, LLM_UNAVAILABLE, retry_after=exc.kind == "rate_limited")
    if isinstance(exc, RetrievalError):
        return _error_reply(503, QDRANT_UNAVAILABLE)
    if isinstance(exc, QueryError):
        return _error_reply(503, POSTGRES_UNAVAILABLE)
    logger.error("POST /ask failed: %s", type(exc).__name__)
    return _error_reply(500, INTERNAL_ERROR)


async def _answer(app: FastAPI, request: AskRequest) -> AskResponse | JSONResponse:
    started = time.perf_counter()
    work: asyncio.Future[AskResponse] | None = None
    try:
        llm.ensure_configured(request.mode)
        deadline = time.monotonic() + GRAPH_DEADLINE_S
        work = asyncio.get_running_loop().run_in_executor(
            app.state.pool, graph.answer, app.state.graphs, request, deadline
        )
        response = await asyncio.wait_for(work, ASK_TIMEOUT_S)
    except TimeoutError as exc:
        if work is not None and work.cancelled():  # the cap, not a TimeoutError from the graph
            return _error_reply(503, LLM_UNAVAILABLE)
        return _map_error(exc)
    except Exception as exc:
        return _map_error(exc)
    latency_ms = max(0, round((time.perf_counter() - started) * MS_PER_SECOND))
    return response.model_copy(update={"latency_ms": latency_ms, "mode": request.mode})


def create_app(checkpointer: BaseCheckpointSaver | None = None, warm_up: bool = True) -> FastAPI:
    """Build the API; the lifespan compiles the graphs and starts the worker pool."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with _run_lifespan(app, checkpointer, warm_up):
            yield

    app = FastAPI(title="SovereignFin-3M API", version="0.1.0", lifespan=lifespan)
    app.add_exception_handler(RequestValidationError, _invalid_body)
    app.add_exception_handler(400, _unparsable_body)
    app.add_middleware(_AskBodyLimit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=False,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

    @app.post(ASK_PATH, response_model=AskResponse, responses=ERROR_RESPONSES)
    async def ask(request: AskRequest) -> Response | AskResponse:
        return await _answer(app, request)

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        components = HealthComponents(
            llm=_status(_llm_up()), qdrant=_status(_qdrant_up()), postgres=_status(_postgres_up())
        )
        up = components.llm == components.qdrant == components.postgres == "up"
        return HealthResponse(status="ok" if up else "degraded", components=components)

    return app


async def _invalid_body(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422 error list without the input and context it would echo."""
    detail = [{k: v for k, v in e.items() if k not in ECHOED_ERROR_KEYS} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(detail)})


async def _unparsable_body(request: Request, exc: HTTPException) -> Response:
    """A body json.loads cannot read (not UTF-8, a huge integer, deep nesting) is a 422 as well."""
    if exc.detail == BODY_NOT_PARSED:
        return JSONResponse(status_code=422, content={"detail": [UNPARSABLE_BODY]})
    return await http_exception_handler(request, exc)


class _AskBodyLimit:
    """Answer 413 to a POST /ask body over MAX_BODY_BYTES before the app reads any of it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != ASK_PATH:
            await self.app(scope, receive, send)
            return
        messages = None if _declares_too_much(scope) else await _read_capped(receive)
        if messages is None:
            await _error_reply(413, BODY_TOO_LARGE)(scope, receive, send)
            return
        await self.app(scope, _replay(messages, receive), send)


def _declares_too_much(scope: Scope) -> bool:
    """True when a Content-Length header is over MAX_BODY_BYTES."""
    for name, value in scope["headers"]:
        digits = value.lstrip(b"0")
        if name == b"content-length" and digits.isdigit():
            if len(digits) > len(str(MAX_BODY_BYTES)) or int(digits) > MAX_BODY_BYTES:
                return True
    return False


async def _read_capped(receive: Receive) -> list[Message] | None:
    """The body messages in order, or None as soon as their bytes pass MAX_BODY_BYTES."""
    messages: list[Message] = []
    size = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":  # the client went away; the app sees that
            return messages
        size += len(message.get("body", b""))
        if size > MAX_BODY_BYTES:
            return None
        if not message.get("more_body", False):
            return messages


def _replay(messages: list[Message], receive: Receive) -> Receive:
    """A receive that gives the messages already read, then the client's own."""
    pending = iter(messages)

    async def replayed() -> Message:
        message = next(pending, None)
        return message if message is not None else await receive()

    return replayed


def _status(up: bool) -> str:
    return "up" if up else "down"


def _llm_up() -> bool:
    try:
        llm.ensure_configured("cloud")
    except Exception:
        return False
    return True


def _qdrant_up() -> bool:
    try:
        rag_api.search(HEALTH_QUERY, k=1)
    except Exception:
        return False
    return True


def _postgres_up() -> bool:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        return False
    try:
        with psycopg.connect(url, connect_timeout=POSTGRES_CONNECT_TIMEOUT_S):
            pass
    except Exception:
        return False
    return True


app = create_app()
