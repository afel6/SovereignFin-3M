"""search: filtering, fallback, dedupe of windows, bounds and ordering."""

from types import SimpleNamespace

import pytest
from qdrant_client import models

from rag_engine import api, store

BAD_HOST_URL = "http://127.0.0.256:6333"

C1 = "zorblax quindle frumpet lanthor"  # AAA
C2 = "vexmire plunthak drobble wistrel"  # BBB
C3 = "gimlet snorvik palendra ouzel"  # AAA and BBB
C4 = "kelmor trandish yobble sprocan"  # AAA
LONG_WORDS = [f"longw{i}" for i in range(40)]  # five 8-word windows
LONG = " ".join(LONG_WORDS)  # BBB


@pytest.fixture
def indexed(tmp_path, memory_client, write_cleaned):
    rows = [
        {"ticker": "AAA", "context": C1},
        {"ticker": "BBB", "context": C2},
        {"ticker": "AAA", "context": C3},
        {"ticker": "BBB", "context": C3},
        {"ticker": "AAA", "context": C4},
        {"ticker": "BBB", "context": LONG},
    ]
    path = write_cleaned(tmp_path / "c.parquet", rows)
    ids = {}
    api.build_index(path)
    points, _ = memory_client.scroll(store.COLLECTION, limit=100, with_payload=True)
    for p in points:
        ids[p.payload["text"]] = p.payload["context_id"]
    return ids


@pytest.fixture
def calls(memory_client, monkeypatch):
    """Count query_batch_points calls on the shared client."""
    log = []
    real = memory_client.query_batch_points

    def counting(*args, **kwargs):
        log.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(memory_client, "query_batch_points", counting)
    return log


def _ids(passages):
    return [p.context_id for p in passages]


def test_ticker_filter_limits_results(indexed, calls):
    """Catches a search that ignores the tickers filter."""
    aaa = {indexed[C1], indexed[C3], indexed[C4]}
    result = api.search(C1, ["AAA"], k=5)
    assert set(_ids(result)) == aaa
    assert result[0].context_id == indexed[C1]
    assert len(calls) == 1


def test_shared_context_reports_requested_ticker(indexed):
    """Catches a Passage ticker that is always the first payload ticker."""
    found = [p for p in api.search(C3, ["BBB"], k=5) if p.context_id == indexed[C3]]
    assert [p.ticker for p in found] == ["BBB"]


def test_ticker_without_filter_is_first_payload_ticker(indexed):
    """Catches a Passage ticker taken from the wrong payload position."""
    found = [p for p in api.search(C3, None, k=5) if p.context_id == indexed[C3]]
    assert [p.ticker for p in found] == ["AAA"]
    assert found[0].row_ids == sorted(found[0].row_ids)
    assert len(found[0].row_ids) == 2


def test_unknown_ticker_falls_back_to_unfiltered(indexed, calls):
    """Catches an unknown ticker that returns nothing instead of unfiltered results."""
    result = api.search(C2, ["ZZZ"], k=5)
    assert result[0].context_id == indexed[C2]
    assert len(calls) == 2


def test_low_dense_score_falls_back(indexed, calls, monkeypatch):
    """Catches a fallback that ignores MIN_FILTERED_DENSE_SCORE."""
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.5)
    result = api.search(C2, ["AAA"], k=5)
    assert result[0].context_id == indexed[C2]
    assert len(calls) == 2


def test_high_dense_score_keeps_filtered_results(indexed, calls, monkeypatch):
    """Catches a fallback taken although the filtered dense top score is high enough."""
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.5)
    result = api.search("gimlet snorvik palendra vexmire", ["AAA"], k=5)
    assert indexed[C2] not in _ids(result)
    assert indexed[C3] in _ids(result)
    assert len(calls) == 1


def test_split_windows_dedupe(indexed, memory_client):
    """Catches one point per window, which returns the same context several times."""
    query = f"{LONG_WORDS[0]} {LONG_WORDS[9]} {LONG_WORDS[20]} {LONG_WORDS[33]}"
    ids = _ids(api.search(query, None, k=10))
    assert ids.count(indexed[LONG]) == 1
    points, _ = memory_client.scroll(
        store.COLLECTION, limit=100, with_payload=True, with_vectors=True
    )
    assert len(points) == len(indexed)
    long_point = next(p for p in points if p.payload["text"] == LONG)
    assert len(long_point.vector[store.DENSE_VECTOR]) == 5


def test_k_below_one_returns_nothing(indexed, calls, fake_embedder):
    """Catches a k<1 search that still calls the model or Qdrant."""
    for k in (0, -1):
        assert api.search(C1, None, k=k) == []
    assert calls == []
    assert fake_embedder.queries == []


def test_k_one_and_k_large(indexed):
    """Catches a limit that is not applied, or a large k that repeats or drops points."""
    assert len(api.search(C1, None, k=1)) == 1
    everything = _ids(api.search(C1, None, k=100))
    assert len(everything) == len(set(everything)) == len(indexed)


@pytest.mark.parametrize("query", ["", "   \n"])
def test_blank_query_returns_nothing(indexed, calls, fake_embedder, query):
    """Catches a blank query that reaches the embedder or Qdrant."""
    assert api.search(query, None, k=5) == []
    assert calls == []
    assert fake_embedder.queries == []


def test_scores_descend_and_best_first(indexed):
    """Catches results re-sorted ascending, int scores, or a poor best match."""
    result = api.search(C4, None, k=10)
    scores = [p.score for p in result]
    assert all(isinstance(s, float) for s in scores)
    assert scores == sorted(scores, reverse=True)
    assert result[0].context_id == indexed[C4]
    assert result[0].text == C4


def _odd_point(fake_embedder, number, payload):
    return models.PointStruct(
        id=number,
        vector={
            store.DENSE_VECTOR: [fake_embedder.dense_query("oddtoken")],
            store.SPARSE_VECTOR: fake_embedder.sparse_query("oddtoken"),
        },
        payload=payload,
    )


def test_points_with_unexpected_payloads_still_become_passages(
    indexed, memory_client, fake_embedder
):
    """Catches a search that fails on payloads written by other tools."""
    odd = [
        {},
        {"context_id": "c2", "ticker": 7, "row_ids": ["a", None, 3]},
        {"context_id": "c3", "ticker": None, "row_ids": None},
        {"context_id": "c4", "ticker": "AAA", "row_ids": "r9"},
        {"context_id": "c5", "text": 12, "filing": None, "ticker": ["X", None]},
    ]
    memory_client.upsert(
        store.COLLECTION, [_odd_point(fake_embedder, 100 + i, p) for i, p in enumerate(odd)]
    )
    found = {p.context_id: p for p in api.search("oddtoken", k=20)}
    assert found[""].model_dump(exclude={"score"}) == {
        "context_id": "",
        "ticker": "",
        "filing": "",
        "text": "",
        "row_ids": [],
    }
    assert (found["c2"].ticker, found["c2"].row_ids) == ("7", ["a", "3"])
    assert (found["c3"].ticker, found["c3"].row_ids) == ("", [])
    assert (found["c4"].ticker, found["c4"].row_ids) == ("AAA", ["r9"])
    assert (found["c5"].text, found["c5"].filing, found["c5"].ticker) == ("12", "", "X")


def test_point_without_payload_becomes_empty_passage():
    """Catches a None payload that raises."""
    passage = api._passage(SimpleNamespace(payload=None, score=0.5), None)
    assert (passage.context_id, passage.ticker, passage.row_ids, passage.score) == ("", "", [], 0.5)


def test_malformed_qdrant_url_is_one_friendly_error(monkeypatch, fake_embedder):
    """Catches a ValueError from the client escaping search, or the URL leaking."""
    monkeypatch.setenv("QDRANT_URL", "ftp://x")
    store.get_client.cache_clear()
    try:
        with pytest.raises(store.RetrievalError) as err:
            api.search("revenue words", k=3)
    finally:
        store.get_client.cache_clear()
    assert str(err.value) == store.QDRANT_URL_INVALID
    assert "ftp" not in str(err.value)


def test_unbuildable_qdrant_url_is_one_friendly_error(monkeypatch, fake_embedder, block_network):
    """Catches httpx.InvalidURL escaping search, or a connection attempt."""
    monkeypatch.setenv("QDRANT_URL", BAD_HOST_URL)
    store.get_client.cache_clear()
    try:
        with pytest.raises(store.RetrievalError) as err:
            api.search("revenue words", k=3)
    finally:
        store.get_client.cache_clear()
    assert str(err.value) == store.QDRANT_URL_INVALID
    assert block_network == []
