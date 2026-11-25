"""Text embedding: dense and sparse models, token windows and model pre-fetch."""

import functools
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from qdrant_client import models

from rag_engine.store import RetrievalError

DENSE_MODEL = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"
MODEL_CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "models"
MAX_MODEL_TOKENS = 512
WINDOW_TOKENS = 500
WINDOW_OVERLAP_TOKENS = 50
QUERY_INSTRUCTION = ""

MODELS_MISSING = (
    "Embedding models are not downloaded: run `uv run python -m rag_engine prefetch-models`."
)
DOWNLOAD_FAILED = "Could not download the embedding models: check the network connection and retry."


class Embedder(Protocol):
    """Dense and sparse embeddings for passages and queries."""

    dim: int

    def windows(self, text: str) -> list[str]: ...

    def dense_passages(self, texts: Sequence[str]) -> list[list[float]]: ...

    def dense_query(self, text: str) -> list[float]: ...

    def sparse_passages(self, texts: Sequence[str]) -> list[models.SparseVector]: ...

    def sparse_query(self, text: str) -> models.SparseVector: ...


def token_windows(text: str, offsets: Sequence[tuple[int, int]]) -> list[str]:
    """Split text into overlapping windows of WINDOW_TOKENS tokens.

    offsets are the (start, end) character offsets of the text's tokens.
    """
    count = len(offsets)
    if count <= WINDOW_TOKENS:
        return [text]
    step = WINDOW_TOKENS - WINDOW_OVERLAP_TOKENS
    windows: list[str] = []
    first = 0
    while True:
        last = min(first + WINDOW_TOKENS, count) - 1
        windows.append(text[offsets[first][0] : offsets[last][1]])
        if last == count - 1:
            return windows
        first += step


def _sparse_vector(item: object) -> models.SparseVector:
    return models.SparseVector(
        indices=item.indices.tolist(),  # type: ignore[attr-defined]
        values=item.values.tolist(),  # type: ignore[attr-defined]
    )


class FastEmbedder:
    """Embedder backed by fastembed models stored in a local cache folder."""

    def __init__(self, cache_dir: Path = MODEL_CACHE_DIR, local_files_only: bool = True) -> None:
        if local_files_only and not cache_dir.is_dir():
            # fastembed would create the folder before it finds no model in it.
            raise RetrievalError(MODELS_MISSING)
        from fastembed import SparseTextEmbedding, TextEmbedding
        from tokenizers import Tokenizer

        try:
            self._dense = TextEmbedding(
                DENSE_MODEL, cache_dir=str(cache_dir), local_files_only=local_files_only
            )
            self._sparse = SparseTextEmbedding(
                SPARSE_MODEL, cache_dir=str(cache_dir), local_files_only=local_files_only
            )
        except (ValueError, OSError, RuntimeError) as exc:
            raise RetrievalError(MODELS_MISSING if local_files_only else DOWNLOAD_FAILED) from exc
        self._tokenizer = Tokenizer.from_str(self._dense.model.tokenizer.to_str())
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()
        self.dim = len(next(iter(self._dense.embed(["dimension"]))))

    def windows(self, text: str) -> list[str]:
        """Return the text split into windows that fit the dense model."""
        encoding = self._tokenizer.encode(text, add_special_tokens=False)
        return token_windows(text, encoding.offsets)

    def dense_passages(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed passage texts with the dense model."""
        return [v.tolist() for v in self._dense.embed(list(texts))]

    def dense_query(self, text: str) -> list[float]:
        """Embed a query with the dense model."""
        return next(iter(self._dense.query_embed(QUERY_INSTRUCTION + text))).tolist()

    def sparse_passages(self, texts: Sequence[str]) -> list[models.SparseVector]:
        """Embed passage texts with the sparse model."""
        return [_sparse_vector(v) for v in self._sparse.embed(list(texts))]

    def sparse_query(self, text: str) -> models.SparseVector:
        """Embed a query with the sparse model."""
        return _sparse_vector(next(iter(self._sparse.query_embed(text))))


@functools.lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    """Return the shared embedder; it reads local model files only and never downloads."""
    return FastEmbedder()


def prefetch_models(cache_dir: Path = MODEL_CACHE_DIR) -> None:
    """Download the embedding models into the cache folder."""
    FastEmbedder(cache_dir, local_files_only=False)
