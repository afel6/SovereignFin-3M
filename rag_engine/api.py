"""Public interface of the retrieval engine: passage search and index building."""

import uuid
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

DEFAULT_CLEANED = (
    Path(__file__).resolve().parents[1] / "data" / "processed" / "cleaned_10k_reports.parquet"
)
PREFETCH_LIMIT = 50  # candidates per branch before fusion (>= the largest k the evaluation uses)
# Best dense cosine inside the ticker filter below which the filtered result counts as a miss.
# Dev split: 0.2% of right-ticker queries fall back, 43% of wrong-ticker queries do.
MIN_FILTERED_DENSE_SCORE = 0.65
UPSERT_BATCH = 64
INDEX_COLUMNS = ("row_id", "raw_index", "ticker", "filing", "context", "context_id", "is_table")

CLEANED_MISSING = (
    "The cleaned dataset is missing: run `uv run python -m data_pipeline.download` and "
    "`uv run python -m data_pipeline.contract.build_reference --out-dir data/processed`."
)
CLEANED_UNREADABLE = (
    "The cleaned dataset cannot be read as Parquet: rebuild it with "
    "`uv run python -m data_pipeline.contract.build_reference --out-dir data/processed`."
)


class Passage(BaseModel):
    """A filing passage returned by search."""

    context_id: str
    ticker: str
    filing: str
    text: str
    score: float  # higher = more relevant
    row_ids: list[str]  # row_ids of the cleaned rows that share this context_id


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _as_list(value: Any) -> list[str]:
    """Read a payload field of any JSON shape as a list of strings."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v is not None]
    return [str(value)]


def _passage(point: Any, tickers: list[str] | None) -> Passage:
    payload = point.payload or {}
    payload_tickers = _as_list(payload.get("ticker"))
    wanted = [t for t in payload_tickers if tickers and t in tickers]
    return Passage(
        context_id=_text(payload.get("context_id")),
        ticker=(wanted or payload_tickers or [""])[0],
        filing=_text(payload.get("filing")),
        text=_text(payload.get("text")),
        score=point.score,
        row_ids=_as_list(payload.get("row_ids")),
    )


def _ranked(points: Sequence[Any], tickers: list[str], k: int) -> list[Passage]:
    """The k best passages: descending score, equal scores by context_id."""
    passages = [_passage(p, tickers) for p in points]
    return sorted(passages, key=lambda p: (-p.score, p.context_id))[:k]


def _replace_lone_surrogates(text: str) -> str:
    """Return the text with each lone surrogate as U+FFFD and each surrogate pair joined."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _storable(ticker: str) -> bool:
    """Whether Qdrant can hold the ticker (text with a lone surrogate is not UTF-8)."""
    try:
        ticker.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _fused(models: Any, store: Any, dense: list[float], sparse: Any, depth: int, flt: Any) -> Any:
    prefetch = [
        models.Prefetch(query=[dense], using=store.DENSE_VECTOR, limit=depth, filter=flt),
        models.Prefetch(query=sparse, using=store.SPARSE_VECTOR, limit=depth, filter=flt),
    ]
    # Every candidate of both branches, so equal scores are ordered before the k cut.
    return models.QueryRequest(
        prefetch=prefetch,
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=len(prefetch) * depth,
        with_payload=True,
    )


def _checked_ranked(
    models: Any, store: Any, client: Any, request_for: Any, dense: list[float], tickers: Any
) -> Any:
    """Rank `request_for(filter)` inside the ticker filter, else `request_for(None)`.

    The filtered result stands when it is not empty and the best dense cosine inside the
    filter reaches MIN_FILTERED_DENSE_SCORE (one batch call); otherwise one unfiltered call.
    """
    storable, k = tickers
    if storable:
        flt = _ticker_filter(models, storable)
        top_dense = models.QueryRequest(
            query=[dense], using=store.DENSE_VECTOR, filter=flt, limit=1
        )
        responses = store.run_query(
            lambda: client.query_batch_points(store.COLLECTION, [request_for(flt), top_dense])
        )
        points, dense_top = responses[0].points, responses[1].points
        if points and dense_top and dense_top[0].score >= MIN_FILTERED_DENSE_SCORE:
            return _ranked(points, storable, k)
    responses = store.run_query(
        lambda: client.query_batch_points(store.COLLECTION, [request_for(None)])
    )
    return _ranked(responses[0].points, storable, k)


def _hybrid_ranked(models: Any, store: Any, client: Any, emb: Any, text: str, tickers: Any) -> Any:
    """Fused dense and sparse search: the ranking of search()."""
    dense = emb.dense_query(text)
    sparse = emb.sparse_query(text)
    depth = max(PREFETCH_LIMIT, tickers[1])

    def fused(flt: Any) -> Any:
        return _fused(models, store, dense, sparse, depth, flt)

    return _checked_ranked(models, store, client, fused, dense, tickers)


def _sparse_ranked(models: Any, store: Any, client: Any, emb: Any, text: str, tickers: Any) -> Any:
    """BM25-only search with the ticker filter and fallback test of search().

    The dense query vector is used only for that fallback test, never for the ranking.
    """
    dense = emb.dense_query(text)
    sparse = emb.sparse_query(text)
    depth = max(PREFETCH_LIMIT, tickers[1])

    def request(flt: Any) -> Any:
        return models.QueryRequest(
            query=sparse, using=store.SPARSE_VECTOR, filter=flt, limit=depth, with_payload=True
        )

    return _checked_ranked(models, store, client, request, dense, tickers)


def _ticker_filter(models: Any, storable: list[str]) -> Any:
    return models.Filter(
        must=[models.FieldCondition(key="ticker", match=models.MatchAny(any=storable))]
    )


def _dense_ranked(models: Any, store: Any, client: Any, emb: Any, text: str, tickers: Any) -> Any:
    """Dense-only search: the same filter and fallback as the hybrid search, without fusion."""
    storable, k = tickers
    dense = emb.dense_query(text)
    depth = max(PREFETCH_LIMIT, k)

    def run(flt: Any) -> Any:
        request = models.QueryRequest(
            query=[dense], using=store.DENSE_VECTOR, filter=flt, limit=depth, with_payload=True
        )
        responses = store.run_query(lambda: client.query_batch_points(store.COLLECTION, [request]))
        return responses[0].points

    if storable:
        points = run(_ticker_filter(models, storable))
        # The filtered dense top score is the first point's score.
        if points and points[0].score >= MIN_FILTERED_DENSE_SCORE:
            return _ranked(points, storable, k)
    return _ranked(run(None), storable, k)


def _search(query: str, tickers: list[str] | None, k: int, ranked: Any) -> list[Passage]:
    if k < 1 or not query.strip():
        return []
    from qdrant_client import models

    from rag_engine import embedding, store

    text = _replace_lone_surrogates(query)
    # A ticker Qdrant cannot hold matches no passage: it counts as an unknown ticker.
    storable = [t for t in tickers or [] if _storable(t)]
    emb = embedding.get_embedder()
    client = store.get_client()
    return ranked(models, store, client, emb, text, (storable, k))


def search(query: str, tickers: list[str] | None = None, k: int = 5) -> list[Passage]:
    """Return the k passages most relevant to the query, optionally limited to tickers."""
    return _search(query, tickers, k, _hybrid_ranked)


def dense_search(query: str, tickers: list[str] | None = None, k: int = 5) -> list[Passage]:
    """Dense-only search for the retrieval ablation in the evaluation.

    The question-answering service uses search().
    """
    return _search(query, tickers, k, _dense_ranked)


def sparse_search(query: str, tickers: list[str] | None = None, k: int = 5) -> list[Passage]:
    """BM25-only search for the retrieval ablation in the evaluation.

    The question-answering service uses search().
    """
    return _search(query, tickers, k, _sparse_ranked)


def require_values(frame: Any, columns: Sequence[str]) -> None:
    """Raise RetrievalError for the first of the columns that holds a null."""
    from rag_engine import store

    for column in columns:
        if frame[column].isna().any():
            raise store.RetrievalError(f"The cleaned dataset has empty values in column {column}.")


def _read_cleaned(path: Path) -> Any:
    import pandas as pd
    import pyarrow
    import pyarrow.parquet as pq

    from rag_engine import store

    try:
        names = pq.read_schema(path).names
        missing = [c for c in INDEX_COLUMNS if c not in names]
        if missing:
            raise store.RetrievalError(
                f"The cleaned dataset lacks the columns: {', '.join(missing)}."
            )
        frame = pd.read_parquet(path, columns=list(INDEX_COLUMNS))
    except FileNotFoundError as exc:
        raise store.RetrievalError(CLEANED_MISSING) from exc
    except (OSError, pyarrow.ArrowException) as exc:
        raise store.RetrievalError(CLEANED_UNREADABLE) from exc
    require_values(frame, INDEX_COLUMNS)
    return frame


def _records(frame: Any) -> list[dict[str, Any]]:
    ordered = frame.sort_values("raw_index", kind="stable")
    records = []
    for context_id, rows in ordered.groupby("context_id", sort=False):
        first = rows.iloc[0]
        records.append(
            {
                "context_id": str(context_id),
                "ticker": list(dict.fromkeys(str(t) for t in rows["ticker"])),
                "filing": str(first["filing"]),
                "text": str(first["context"]),
                "row_ids": sorted(str(r) for r in rows["row_id"]),
                "is_table": bool(first["is_table"]),
            }
        )
    return records


def _batches(records: Sequence[dict[str, Any]]) -> Iterator[Sequence[dict[str, Any]]]:
    for start in range(0, len(records), UPSERT_BATCH):
        yield records[start : start + UPSERT_BATCH]


def _points(models: Any, store: Any, emb: Any, batch: Sequence[dict[str, Any]]) -> list[Any]:
    windows = [emb.windows(r["text"]) for r in batch]
    vectors = emb.dense_passages([w for ws in windows for w in ws])
    sparse = emb.sparse_passages([r["text"] for r in batch])
    points = []
    position = 0
    for record, record_windows, sparse_vec in zip(batch, windows, sparse, strict=True):
        dense = vectors[position : position + len(record_windows)]
        position += len(record_windows)
        points.append(
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_OID, record["context_id"])),
                vector={store.DENSE_VECTOR: dense, store.SPARSE_VECTOR: sparse_vec},
                payload=record,
            )
        )
    return points


def build_index(cleaned_parquet: Path) -> int:
    """Build the index offline: one point per unique context_id, never the answer column.

    Returns the number of points written.
    """
    from qdrant_client import models

    from rag_engine import embedding, store

    records = _records(_read_cleaned(cleaned_parquet))
    emb = embedding.get_embedder()
    client = store.build_client()
    store.recreate_collection(client, emb.dim)
    for batch in _batches(records):
        points = _points(models, store, emb, batch)
        with store.qdrant_errors():
            client.upsert(store.COLLECTION, points, wait=True)
    return len(records)
