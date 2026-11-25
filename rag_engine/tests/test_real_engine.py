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


@pytest.fixture(scope="module")
def sample_index(tmp_path_factory):
    """Build the sample index once for the module and yield the sample rows."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(store, "COLLECTION", TEST_COLLECTION)
        store.get_client.cache_clear()
        embedding.get_embedder.cache_clear()
        sample = pd.read_parquet(CLEANED).head(SAMPLE_ROWS)
        path = tmp_path_factory.mktemp("sample_index") / "sample.parquet"
        sample.to_parquet(path)
        try:
            api.build_index(path)
            yield sample
        finally:
            client = store.build_client()
            if client.collection_exists(TEST_COLLECTION):
                client.delete_collection(TEST_COLLECTION)
            store.get_client.cache_clear()
            embedding.get_embedder.cache_clear()
            path.unlink(missing_ok=True)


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
def test_real_index_finds_source_context(sample_index):
    """Catches an index or search that does not retrieve the context a question came from."""
    for position in CHECKED_ROWS:
        row = sample_index.iloc[position]
        found = api.search(row["question"], [row["ticker"]], k=5)
        assert row["context_id"] in [p.context_id for p in found]


@pytest.mark.needs_data
def test_real_search_survives_lone_surrogate_in_query(sample_index):
    """Catches a search that lets the tokenizer's TypeError escape for a lone-surrogate query."""
    ticker = sample_index.iloc[0]["ticker"]
    found = api.search("revenue \ud800 growth", [ticker], k=5)
    assert len(found) == 5
    assert all(isinstance(p, api.Passage) for p in found)


@pytest.mark.needs_data
def test_real_unstorable_ticker_gives_unfiltered_results(sample_index):
    """Catches a search that fails on a ticker the store cannot hold instead of ignoring it."""
    question = sample_index.iloc[0]["question"]
    filtered = api.search(question, ["\ud800"], k=5)
    unfiltered = api.search(question, None, k=5)
    assert [p.model_dump() for p in filtered] == [p.model_dump() for p in unfiltered]


@pytest.mark.needs_data
def test_real_embedder_loads_from_any_working_folder(tmp_path, monkeypatch):
    """Catches a model lookup relative to the working folder (fails or creates folders there)."""
    monkeypatch.chdir(tmp_path)
    embedding.get_embedder.cache_clear()
    try:
        emb = embedding.get_embedder()
        assert len(emb.dense_query("revenue growth")) == emb.dim
    finally:
        embedding.get_embedder.cache_clear()
    assert list(tmp_path.iterdir()) == []
