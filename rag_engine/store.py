"""Qdrant access: client, collection schema, error mapping and the query time limit."""

import concurrent.futures
import contextlib
import functools
import os
import time
from collections.abc import Callable, Iterator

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
QUERY_WORKERS = 4
HTTP_NOT_FOUND = 404

QDRANT_DOWN = "Qdrant is unavailable: start it with `docker compose up -d qdrant`."
QDRANT_TIMEOUT = "Qdrant did not answer in time."
QDRANT_URL_INVALID = (
    "QDRANT_URL is not a valid Qdrant address: "
    "set it to an http:// or https:// address with host and port."
)
INDEX_MISSING = "The passage index is missing: run `uv run python -m rag_engine build-index`."

_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=QUERY_WORKERS)


class RetrievalError(RuntimeError):
    """A one-line, user-facing retrieval failure."""


def qdrant_url() -> str:
    """Return the Qdrant URL from QDRANT_URL, or the local default when unset or empty."""
    return os.environ.get("QDRANT_URL") or DEFAULT_QDRANT_URL


def _new_client(timeout: int) -> QdrantClient:
    try:
        return QdrantClient(url=qdrant_url(), timeout=timeout, check_compatibility=False)
    except ValueError as exc:
        raise RetrievalError(QDRANT_URL_INVALID) from exc


@functools.lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    """Return the shared query client (query time limit)."""
    return _new_client(QUERY_TIMEOUT_S)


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
    except (ResponseHandlingException, httpx.HTTPError, OSError) as exc:
        timed_out = isinstance(exc, httpx.TimeoutException) or isinstance(
            getattr(exc, "source", None), httpx.TimeoutException
        )
        raise RetrievalError(QDRANT_TIMEOUT if timed_out else QDRANT_DOWN) from exc


def _guarded[T](call: Callable[[], T]) -> T:
    with qdrant_errors():
        return call()


def run_query[T](call: Callable[[], T]) -> T:
    """Run one Qdrant call (a single attempt) within QUERY_TIMEOUT_S."""
    start = time.monotonic()
    future = _POOL.submit(_guarded, call)
    try:
        result = future.result(timeout=QUERY_TIMEOUT_S)
    except concurrent.futures.TimeoutError as exc:
        raise RetrievalError(QDRANT_TIMEOUT) from exc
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
