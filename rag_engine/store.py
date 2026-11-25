"""Qdrant access: client, collection schema, error mapping and the query time limit."""

import concurrent.futures
import contextlib
import functools
import json
import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from qdrant_client.models import (
    Distance,
    Modifier,
    MultiVectorComparator,
    MultiVectorConfig,
    PayloadSchemaType,
    SparseVectorParams,
    VectorParams,
)

COLLECTION = "tenk_passages"
DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
DEFAULT_QDRANT_URL = "http://127.0.0.1:6333"
QUERY_TIMEOUT_S = 5
BUILD_TIMEOUT_S = 120
HTTP_NOT_FOUND = 404
# httpcore trace events whose return value is the network stream a request uses
SOCKET_EVENTS = ("connection.connect_tcp.complete", "connection.start_tls.complete")

QDRANT_DOWN = "Qdrant is unavailable: start it with `docker compose up -d qdrant`."
QDRANT_TIMEOUT = "Qdrant did not answer in time."
QDRANT_URL_INVALID = (
    "QDRANT_URL is not a valid Qdrant address: "
    "set it to an http:// or https:// address with host and port."
)
INDEX_MISSING = "The passage index is missing: run `uv run python -m rag_engine build-index`."


class RetrievalError(RuntimeError):
    """A one-line, user-facing retrieval failure."""


def qdrant_url() -> str:
    """Return the Qdrant URL from QDRANT_URL, or the local default when unset or empty."""
    return os.environ.get("QDRANT_URL") or DEFAULT_QDRANT_URL


def _new_client(timeout: float, **http_options: Any) -> QdrantClient:
    # trust_env=False: connect straight to QDRANT_URL, whatever the proxy variables
    # (HTTP_PROXY, HTTPS_PROXY, ALL_PROXY) or the system proxy say; SSL_CERT_FILE,
    # SSL_CERT_DIR and .netrc are not read either.
    try:
        return QdrantClient(
            url=qdrant_url(),
            timeout=timeout,
            check_compatibility=False,
            trust_env=False,
            **http_options,
        )
    except ValueError as exc:
        raise RetrievalError(QDRANT_URL_INVALID) from exc


class _Call:
    """The sockets one Qdrant call opened, so that a call past its time limit can be ended."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._ended = False

    def trace(self, event: str, info: dict[str, Any]) -> None:
        """httpcore trace hook: keep the socket of each connection the call opens."""
        if event not in SOCKET_EVENTS:
            return
        sock = info["return_value"].get_extra_info("socket")
        with self._lock:
            self._sockets.append(sock)
            ended = self._ended
        if ended:
            _shut(sock)

    def end(self) -> None:
        """Shut the call's sockets, so its request ends whether or not bytes keep arriving."""
        with self._lock:
            self._ended = True
            sockets = list(self._sockets)
        for sock in sockets:
            _shut(sock)


def _shut(sock: socket.socket) -> None:
    # A socket the request already closed (or handed to TLS) has nothing left to end.
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


_CURRENT = threading.local()  # the _Call that the running worker thread serves


def _trace_call(request: httpx.Request) -> None:
    call = getattr(_CURRENT, "call", None)
    if call is not None:
        request.extensions["trace"] = call.trace


@functools.lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    """Return the shared query client; run_query ends its requests at the time limit.

    One connection per request (no keep-alive), so each request's socket is its own.
    """
    return _new_client(
        QUERY_TIMEOUT_S,
        limits=httpx.Limits(max_connections=None, max_keepalive_connections=0),
        event_hooks={"request": [_trace_call]},
    )


def build_client() -> QdrantClient:
    """Return a new client with the longer limit used for offline batch writes."""
    return _new_client(BUILD_TIMEOUT_S)


@contextlib.contextmanager
def qdrant_errors() -> Iterator[None]:
    """Turn Qdrant transport, timeout, URL and HTTP failures into RetrievalError."""
    try:
        yield
    except UnexpectedResponse as exc:
        if exc.status_code == HTTP_NOT_FOUND:
            raise RetrievalError(INDEX_MISSING) from exc
        raise RetrievalError(QDRANT_DOWN) from exc
    except httpx.InvalidURL as exc:
        raise RetrievalError(QDRANT_URL_INVALID) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        # A 200 reply whose body is not JSON: another service answers on the address.
        raise RetrievalError(QDRANT_DOWN) from exc
    except (ResponseHandlingException, httpx.HTTPError, OSError) as exc:
        timed_out = isinstance(exc, httpx.TimeoutException) or isinstance(
            getattr(exc, "source", None), httpx.TimeoutException
        )
        raise RetrievalError(QDRANT_TIMEOUT if timed_out else QDRANT_DOWN) from exc


def _guarded[T](call: Callable[[], T]) -> T:
    with qdrant_errors():
        return call()


def run_query[T](call: Callable[[], T]) -> T:
    """Run one Qdrant call (a single attempt) within QUERY_TIMEOUT_S.

    Each call runs on a worker of its own; when the limit passes, the sockets it opened
    are shut, so its HTTP request ends and holds nothing a later call needs.
    """
    start = time.monotonic()
    current = _Call()
    # ponytail: on Windows shutdown() does not wake a worker blocked in recv once bytes stop
    # arriving, so an abandoned worker can outlive the limit by up to the client read timeout
    # (QUERY_TIMEOUT_S) and delay interpreter exit by as much; the call itself still ends at
    # the limit. The worker's socket is never closed from this thread (descriptor reuse).

    def attempt() -> T:
        _CURRENT.call = current
        return _guarded(call)

    worker = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        result = worker.submit(attempt).result(timeout=QUERY_TIMEOUT_S)
    except concurrent.futures.TimeoutError as exc:
        current.end()
        raise RetrievalError(QDRANT_TIMEOUT) from exc
    finally:
        worker.shutdown(wait=False)
    if time.monotonic() - start > QUERY_TIMEOUT_S:
        raise RetrievalError(QDRANT_TIMEOUT)
    return result


def recreate_collection(client: QdrantClient, dim: int) -> None:
    """Replace the passage collection: dense multivector, IDF sparse, ticker index."""
    with qdrant_errors():
        if client.collection_exists(COLLECTION):
            client.delete_collection(COLLECTION)
        client.create_collection(
            COLLECTION,
            vectors_config={
                DENSE_VECTOR: VectorParams(
                    size=dim,
                    distance=Distance.COSINE,
                    multivector_config=MultiVectorConfig(comparator=MultiVectorComparator.MAX_SIM),
                )
            },
            sparse_vectors_config={SPARSE_VECTOR: SparseVectorParams(modifier=Modifier.IDF)},
        )
        client.create_payload_index(COLLECTION, "ticker", PayloadSchemaType.KEYWORD)
