"""Knowledge-graph index: the triples lookup serves and their vectors, loaded once per process."""

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from atlas_kv.api import KG_MISMATCH, KG_NOT_BUILT, Fact, KGNotBuiltError

KG_DIR = Path(__file__).resolve().parents[1] / "data" / "kg"
TRIPLES_FILE = "kg_triples.parquet"
VECTORS_FILE = "kg_vectors.npy"
CORE_FILE = "core_triples.parquet"
FINGERPRINT_FILE = "kg_fingerprint.json"
TEXT_COLUMNS = ("head", "relation", "tail", "source")
MATRIX_DIMENSIONS = 2


@dataclass(frozen=True)
class KGIndex:
    """The served triples (row i of each field belongs to triple i) and their unit vectors."""

    heads: tuple[str, ...]
    relations: tuple[str, ...]
    tails: tuple[str, ...]
    sources: tuple[str, ...]
    rows_by_ticker: dict[str, np.ndarray]
    matrix: np.ndarray  # float32, one L2-normalised row per triple


def fingerprint(triples_data: bytes, vectors: np.ndarray) -> dict[str, object]:
    """What ties the served files together: the row count and a hash of each file's content.

    The triples are hashed as file bytes and the vectors as their float32 values, so files of two
    builds never pass as a pair, whatever order a build moved them into place in.
    """
    return {
        "rows": int(vectors.shape[0]),
        "triples_sha256": hashlib.sha256(triples_data).hexdigest(),
        "vectors_sha256": hashlib.sha256(vectors.tobytes()).hexdigest(),
    }


_lock = threading.Lock()
_cache: dict[Path, KGIndex] = {}


def embedder() -> Any:
    """Return the shared embedder of the retrieval engine; it reads local model files only."""
    from rag_engine import embedding

    return embedding.get_embedder()


def _unit_rows(matrix: np.ndarray) -> np.ndarray:
    """Scale every row to length 1; a NaN, an infinity or a zero row means a damaged file."""
    norms = np.linalg.norm(matrix.astype(np.float64), axis=1, keepdims=True)
    if not (np.isfinite(norms).all() and (norms > 0).all()):
        raise KGNotBuiltError(KG_MISMATCH)
    return (matrix / norms).astype(np.float32)


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        raise KGNotBuiltError(KG_MISMATCH) from None


def _read_fingerprint(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):  # missing, not UTF-8, not JSON, nested too deep
        raise KGNotBuiltError(KG_MISMATCH) from None


def _read_triples(data: bytes) -> dict[str, list[Any]]:
    names = (*TEXT_COLUMNS, "ticker")
    try:
        table = pq.read_table(pa.BufferReader(data), columns=list(names))
        columns = {name: table.column(name).to_pylist() for name in names}
    except Exception:  # pyarrow and its to_pylist decoding (bad UTF-8, dates out of range)
        raise KGNotBuiltError(KG_MISMATCH) from None
    texts_ok = all(isinstance(v, str) for name in TEXT_COLUMNS for v in columns[name])
    if not texts_ok or not all(v is None or isinstance(v, str) for v in columns["ticker"]):
        raise KGNotBuiltError(KG_MISMATCH)
    return columns


def _copy_if_valid(mapped: Any, rows: int) -> np.ndarray | None:
    if not isinstance(mapped, np.ndarray):  # an .npz archive under the .npy name
        mapped.close()
        return None
    shape_ok = mapped.ndim == MATRIX_DIMENSIONS and mapped.shape[0] == rows
    return np.array(mapped) if shape_ok and mapped.dtype == np.float32 else None


def _read_matrix(path: Path, rows: int) -> np.ndarray:
    """Copy the vectors out of a read-only mapping of the file.

    Mapping never allocates the shape a damaged header claims, and the mapping is released
    before this returns or raises, because Windows refuses to replace a mapped file.
    """
    try:
        mapped = np.load(path, mmap_mode="r", allow_pickle=False)
    except Exception:  # numpy's header parser also lets tokenize, ast and mmap errors out
        raise KGNotBuiltError(KG_MISMATCH) from None
    try:
        matrix = _copy_if_valid(mapped, rows)
    except Exception:  # the copy itself failed (memory): leave the except first, then raise
        matrix = None
    finally:
        del mapped
    if matrix is None:
        raise KGNotBuiltError(KG_MISMATCH)
    return matrix


def _rows_by_ticker(tickers: list[str | None]) -> dict[str, np.ndarray]:
    grouped: dict[str, list[int]] = {}
    for row, ticker in enumerate(tickers):
        if ticker is not None:
            grouped.setdefault(ticker, []).append(row)
    return {t: np.asarray(rows, dtype=np.intp) for t, rows in grouped.items()}


def _is_file(path: Path) -> bool | None:
    """Say whether path is a file; None when the check itself fails."""
    try:
        return path.is_file()
    except OSError:
        return None


def load_index(kg_dir: Path) -> KGIndex:
    """Read the served triples and their vectors from kg_dir, checking that they belong together."""
    triples_path, vectors_path = kg_dir / TRIPLES_FILE, kg_dir / VECTORS_FILE
    checks = [_is_file(triples_path), _is_file(vectors_path)]
    if False in checks:
        raise KGNotBuiltError(KG_NOT_BUILT)
    if None in checks:  # access denied or a name too long: the files cannot be read
        raise KGNotBuiltError(KG_MISMATCH)
    stored = _read_fingerprint(kg_dir / FINGERPRINT_FILE)
    triples_data = _read_bytes(triples_path)
    columns = _read_triples(triples_data)
    matrix = _read_matrix(vectors_path, len(columns["head"]))
    if stored != fingerprint(triples_data, matrix):  # files of two builds, or changed after one
        raise KGNotBuiltError(KG_MISMATCH)
    return KGIndex(
        heads=tuple(columns["head"]),
        relations=tuple(columns["relation"]),
        tails=tuple(columns["tail"]),
        sources=tuple(columns["source"]),
        rows_by_ticker=_rows_by_ticker(columns["ticker"]),
        matrix=_unit_rows(matrix),
    )


def get_index(kg_dir: Path) -> KGIndex:
    """Return the index of kg_dir, loading it on first use; a failed load is retried next time."""
    with _lock:
        cached = _cache.get(kg_dir)
        if cached is None:
            cached = load_index(kg_dir)
            _cache[kg_dir] = cached
    return cached


def clear_cache() -> None:
    """Forget every loaded index, so the next lookup reads the files again."""
    with _lock:
        _cache.clear()


def _forget(index: KGIndex) -> None:
    """Drop a cached index that turned out not to match, so the next lookup reloads it."""
    with _lock:
        for kg_dir in [d for d, cached in _cache.items() if cached is index]:
            del _cache[kg_dir]


def _replace_lone_surrogates(text: str) -> str:
    """Return the text with each lone surrogate as U+FFFD and each surrogate pair joined."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _candidate_rows(index: KGIndex, tickers: list[str] | None) -> np.ndarray:
    if not tickers:
        return np.arange(len(index.heads), dtype=np.intp)
    parts = [index.rows_by_ticker[t] for t in dict.fromkeys(tickers) if t in index.rows_by_ticker]
    return np.sort(np.concatenate(parts)) if parts else np.empty(0, dtype=np.intp)


def search(
    index: KGIndex,
    query: str,
    tickers: list[str] | None,
    k: int,
    relations: frozenset[str] = frozenset(),
) -> list[Fact]:
    """Return the k facts whose triples are closest to the query by cosine similarity.

    With tickers, only triples of those tickers are candidates; with relations, only triples of
    those relations. Equal scores keep file order.
    """
    rows = _candidate_rows(index, tickers)
    if relations:
        rows = rows[[index.relations[r] in relations for r in rows]]
    if rows.size == 0:
        return []
    vector = np.asarray(embedder().dense_query(_replace_lone_surrogates(query)), dtype=np.float32)
    if vector.shape != (index.matrix.shape[1],):
        _forget(index)  # vectors from another model: a rebuild must be picked up
        raise KGNotBuiltError(KG_MISMATCH)
    norm = float(np.linalg.norm(vector))
    unit = vector / norm if norm > 0 else vector
    scores = index.matrix[rows] @ unit
    order = np.argsort(-scores, kind="stable")[:k]
    return [
        Fact(
            head=index.heads[rows[i]],
            relation=index.relations[rows[i]],
            tail=index.tails[rows[i]],
            source=index.sources[rows[i]],
            score=float(scores[i]),
        )
        for i in order
    ]
