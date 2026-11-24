"""Real models and a real Qdrant: run with `pytest -m needs_data rag_engine`."""

from pathlib import Path

import pandas as pd
import pytest
from tokenizers import Tokenizer

from rag_engine import api, embedding, store

ROOT = Path(__file__).resolve().parents[2]
CLEANED = ROOT / "data" / "processed" / "cleaned_10k_reports.parquet"
TEST_COLLECTION = "tenk_passages_needs_data"
SAMPLE_ROWS = 300
CHECKED_ROWS = [0, 60, 120, 180, 240]
LONG_TEXT_WORDS = 1500


def _dense_tokenizer() -> Tokenizer:
    for path in (ROOT / embedding.MODEL_CACHE_DIR).rglob("tokenizer.json"):
        if "bge-small" in str(path):
            return Tokenizer.from_file(str(path))
    raise AssertionError("dense tokenizer not found in the model cache")


@pytest.mark.needs_data
def test_real_embedder_loads_offline_and_windows_fit(monkeypatch, block_network):
    """Catches a loader that needs the network, or windows too long for the model."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    emb = embedding.FastEmbedder()
    text = " ".join(f"revenue{i % 97} growth{i % 89}" for i in range(LONG_TEXT_WORDS // 2))
    windows = emb.windows(text)
    tokenizer = _dense_tokenizer()
    tokenizer.no_truncation()
    assert len(windows) > 1
    for window in windows:
        assert len(tokenizer.encode(window).ids) <= embedding.MAX_MODEL_TOKENS


@pytest.mark.needs_data
def test_real_index_finds_source_context(tmp_path, monkeypatch):
    """Catches an index or search that does not retrieve the context a question came from."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(store, "COLLECTION", TEST_COLLECTION)
    store.get_client.cache_clear()
    embedding.get_embedder.cache_clear()
    sample = pd.read_parquet(CLEANED).head(SAMPLE_ROWS)
    path = tmp_path / "sample.parquet"
    sample.to_parquet(path)
    try:
        api.build_index(path)
        for position in CHECKED_ROWS:
            row = sample.iloc[position]
            found = api.search(row["question"], [row["ticker"]], k=5)
            assert row["context_id"] in [p.context_id for p in found]
    finally:
        client = store.build_client()
        if client.collection_exists(TEST_COLLECTION):
            client.delete_collection(TEST_COLLECTION)
        store.get_client.cache_clear()
        embedding.get_embedder.cache_clear()
