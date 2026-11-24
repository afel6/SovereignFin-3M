"""build_index: what is indexed, how points are grouped, and input errors."""

import uuid

import pandas as pd
import pytest

from rag_engine import api, store

MARKER = "zzmarkerzz"
PAYLOAD_KEYS = {"context_id", "ticker", "filing", "text", "row_ids", "is_table"}


def _scroll(client):
    points, _ = client.scroll(store.COLLECTION, limit=1000, with_payload=True, with_vectors=True)
    return points


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def test_answers_and_questions_never_indexed(
    tmp_path, memory_client, fake_embedder, write_cleaned, monkeypatch
):
    """Catches an index that reads or embeds the answer or question column."""
    rows = [
        {"context": "alpha beta gamma", "answer": f"{MARKER} one", "question": "quibblex wonder"},
        {"context": "delta epsilon zeta", "answer": f"{MARKER} two", "question": "quibblex other"},
    ]
    path = write_cleaned(tmp_path / "c.parquet", rows)
    requested = []
    real = pd.read_parquet

    def spy(*args, **kwargs):
        requested.append(kwargs.get("columns"))
        return real(*args, **kwargs)

    monkeypatch.setattr(pd, "read_parquet", spy)
    api.build_index(path)

    assert requested
    for columns in requested:
        assert columns is not None
        assert "answer" not in columns
        assert "question" not in columns
    for point in _scroll(memory_client):
        assert set(point.payload) == PAYLOAD_KEYS
        for text in _strings(point.payload):
            assert MARKER not in text
            assert "quibblex" not in text
    assert fake_embedder.seen
    for text in fake_embedder.seen:
        assert MARKER not in text
        assert "quibblex" not in text


def test_one_point_per_context_id(tmp_path, memory_client, write_cleaned):
    """Catches one point per row, a wrong row_ids order or a wrong ticker order."""
    shared = "shared words appear here"
    rows = [
        {"row_id": "row-b", "raw_index": 7, "ticker": "BBB", "context": shared},
        {"row_id": "row-c", "raw_index": 4, "ticker": "AAA", "context": shared},
        {"row_id": "row-a", "raw_index": 2, "ticker": "AAA", "context": shared},
        {"row_id": "row-z", "raw_index": 9, "ticker": "CCC", "context": "lonely other text"},
    ]
    path = write_cleaned(tmp_path / "c.parquet", rows)

    assert api.build_index(path) == 2
    assert memory_client.count(store.COLLECTION).count == 2
    by_text = {p.payload["text"]: p for p in _scroll(memory_client)}
    point = by_text[shared]
    assert point.payload["row_ids"] == ["row-a", "row-b", "row-c"]
    assert point.payload["ticker"] == ["AAA", "BBB"]
    assert point.payload["context_id"] == rows_context_id(path, shared)
    assert str(point.id) == str(uuid.uuid5(uuid.NAMESPACE_OID, point.payload["context_id"]))
    assert by_text["lonely other text"].payload["is_table"] is False


def rows_context_id(path, text):
    frame = pd.read_parquet(path)
    return frame.loc[frame["context"] == text, "context_id"].iloc[0]


def test_rebuild_leaves_no_stale_points(tmp_path, memory_client, write_cleaned):
    """Catches a rebuild that adds to the old collection instead of replacing it."""
    big = write_cleaned(
        tmp_path / "big.parquet", [{"context": f"bigword{i} text"} for i in range(5)]
    )
    small = write_cleaned(tmp_path / "small.parquet", [{"context": "smallword text"}])

    assert api.build_index(big) == 5
    assert api.build_index(small) == 1
    points = _scroll(memory_client)
    assert [p.payload["text"] for p in points] == ["smallword text"]


def test_missing_file(tmp_path, memory_client):
    """Catches a missing file that leaks FileNotFoundError or a path."""
    with pytest.raises(store.RetrievalError) as err:
        api.build_index(tmp_path / "nope.parquet")
    assert str(err.value) == api.CLEANED_MISSING


def test_not_parquet(tmp_path, memory_client):
    """Catches a non-parquet file that leaks an Arrow error."""
    path = tmp_path / "bad.parquet"
    path.write_text("this is not parquet", encoding="utf-8")
    with pytest.raises(store.RetrievalError) as err:
        api.build_index(path)
    assert str(err.value) == api.CLEANED_UNREADABLE


def test_missing_column_named(tmp_path, memory_client, write_cleaned):
    """Catches a missing column reported without its name."""
    path = write_cleaned(tmp_path / "c.parquet", [{}], omit=("context_id",))
    with pytest.raises(store.RetrievalError, match="context_id"):
        api.build_index(path)


def test_null_context_named(tmp_path, memory_client, write_cleaned):
    """Catches a null context that is indexed as 'None' or crashes without naming the column."""
    path = write_cleaned(tmp_path / "c.parquet", [{"context": None, "context_id": "abc"}])
    with pytest.raises(store.RetrievalError, match="context"):
        api.build_index(path)
