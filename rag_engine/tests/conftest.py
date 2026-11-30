"""Shared stand-ins for the retrieval tests: a deterministic embedder and an in-memory Qdrant."""

import math
import socket
import zlib
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from qdrant_client import QdrantClient, models

from data_pipeline.contract.reference import CLEANED_SCHEMA
from rag_engine import embedding, store

DIM = 256
SPARSE_SPACE = 2**31
WINDOW_WORDS = 8

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _words(text: str) -> list[str]:
    return text.casefold().split()


class FakeEmbedder:
    """Hashed bag-of-words embedder; records every passage text it is asked to embed."""

    dim = DIM

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.queries: list[str] = []

    def windows(self, text: str) -> list[str]:
        words = text.split()
        if len(words) <= WINDOW_WORDS:
            return [text]
        return [" ".join(words[i : i + WINDOW_WORDS]) for i in range(0, len(words), WINDOW_WORDS)]

    def _dense(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        for word, count in Counter(_words(text)).items():
            vec[zlib.crc32(word.encode("utf-8")) % DIM] += count
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec]

    def _sparse(self, text: str) -> models.SparseVector:
        counts: Counter[int] = Counter()
        for word in _words(text):
            counts[zlib.crc32(word.encode("utf-8")) % SPARSE_SPACE] += 1
        indices = sorted(counts)
        return models.SparseVector(indices=indices, values=[float(counts[i]) for i in indices])

    def dense_passages(self, texts):
        self.seen.extend(texts)
        return [self._dense(t) for t in texts]

    def dense_query(self, text):
        self.queries.append(text)
        return self._dense(text)

    def sparse_passages(self, texts):
        self.seen.extend(texts)
        return [self._sparse(t) for t in texts]

    def sparse_query(self, text):
        self.queries.append(text)
        return self._sparse(text)


@pytest.fixture
def fake_embedder(monkeypatch):
    emb = FakeEmbedder()
    monkeypatch.setattr(embedding, "get_embedder", lambda: emb)
    return emb


@pytest.fixture
def memory_client(monkeypatch, fake_embedder):
    client = QdrantClient(":memory:")
    monkeypatch.setattr(store, "get_client", lambda: client)
    monkeypatch.setattr(store, "build_client", lambda: client)
    yield client
    client.close()


@pytest.fixture
def write_cleaned():
    """Return write_cleaned(path, rows, omit=()): write a cleaned parquet with all columns."""

    def write(path: Path, rows: list[dict], omit: tuple[str, ...] = ()) -> Path:
        full = []
        for i, row in enumerate(rows):
            context = row.get("context", f"filler{i} text")
            cid = row.get("context_id", f"{zlib.crc32(str(context).encode('utf-8')):016x}")
            base = {
                "row_id": f"row{i}",
                "raw_index": i,
                "ticker": "AAA",
                "company_name": "Company",
                "filing": "10-K 2020",
                "question": f"question {i}",
                "answer": f"answer {i}",
                "context": context,
                "context_id": cid,
                "qgroup_id": f"qg{i}",
                "is_table": False,
                "mentions_company": False,
            }
            full.append({**base, **row, "context_id": row.get("context_id", cid)})
        columns = {f.name: [r[f.name] for r in full] for f in CLEANED_SCHEMA if f.name not in omit}
        schema = pa.schema([f for f in CLEANED_SCHEMA if f.name not in omit])
        pq.write_table(pa.table(columns, schema=schema), path)
        return path

    return write


@pytest.fixture
def block_network(monkeypatch):
    """Refuse every connection except to loopback; return the list of refused addresses."""
    refused: list = []
    real_connect = socket.socket.connect

    def guarded(self, address, *args):
        if isinstance(address, tuple) and address[0] in LOOPBACK:
            return real_connect(self, address, *args)
        refused.append(address)
        raise OSError("network blocked")

    monkeypatch.setattr(socket.socket, "connect", guarded)
    return refused


@pytest.fixture
def use_qdrant_url(monkeypatch):
    """Return use(url): point QDRANT_URL at url with a fresh query client; clear the cache after."""

    def use(url: str) -> None:
        monkeypatch.setenv("QDRANT_URL", url)
        store.get_client.cache_clear()

    yield use
    store.get_client.cache_clear()
