"""Command line of the retrieval engine."""

import os

from rag_engine import api, embedding, store
from rag_engine.__main__ import main


def test_build_index_missing_file_one_line(tmp_path, capsys):
    """Catches a traceback or a multi-line message for a missing dataset."""
    code = main(["build-index", "--cleaned", str(tmp_path / "none.parquet")])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == api.CLEANED_MISSING + "\n"


def test_build_index_prints_count_and_collection(tmp_path, capsys, memory_client, write_cleaned):
    """Catches a success message without the count or the collection name."""
    path = write_cleaned(
        tmp_path / "c.parquet", [{"context": "first text"}, {"context": "second text"}]
    )
    code = main(["build-index", "--cleaned", str(path)])
    out = capsys.readouterr().out
    assert code == 0
    assert out == f"Indexed 2 passages into Qdrant collection {store.COLLECTION}.\n"


def test_prefetch_runs_online(monkeypatch, capsys):
    """Catches a pre-fetch that runs with HF_HUB_OFFLINE still set."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    seen = []
    monkeypatch.setattr(
        embedding, "prefetch_models", lambda: seen.append("HF_HUB_OFFLINE" in os.environ)
    )
    assert main(["prefetch-models"]) == 0
    assert seen == [False]
    assert "Embedding models are ready in data/models." in capsys.readouterr().out


def test_build_index_with_malformed_qdrant_url_prints_one_line(
    tmp_path, capsys, monkeypatch, fake_embedder, write_cleaned
):
    """Catches a ValueError traceback or the bad URL in the output."""
    path = write_cleaned(tmp_path / "c.parquet", [{"context": "first text"}])
    monkeypatch.setenv("QDRANT_URL", "ftp://x")
    assert main(["build-index", "--cleaned", str(path)]) == 1
    assert capsys.readouterr().err.splitlines() == [store.QDRANT_URL_INVALID]


def test_build_index_with_unbuildable_qdrant_url_prints_one_line(
    tmp_path, capsys, monkeypatch, fake_embedder, write_cleaned, block_network
):
    """Catches httpx.InvalidURL escaping the CLI, or a connection attempt."""
    path = write_cleaned(tmp_path / "c.parquet", [{"context": "first text"}])
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.256:6333")
    assert main(["build-index", "--cleaned", str(path)]) == 1
    assert capsys.readouterr().err.splitlines() == [store.QDRANT_URL_INVALID]
    assert block_network == []
