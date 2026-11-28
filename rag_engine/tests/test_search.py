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
    """Record the requests list of each query_batch_points call on the shared client."""
    log = []
    real = memory_client.query_batch_points

    def counting(*args, **kwargs):
        log.append(args[1] if len(args) > 1 else kwargs["requests"])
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


def test_malformed_qdrant_url_is_one_friendly_error(use_qdrant_url, fake_embedder):
    """Catches a ValueError from the client escaping search, or the URL leaking."""
    use_qdrant_url("ftp://x")
    with pytest.raises(store.RetrievalError) as err:
        api.search("revenue words", k=3)
    assert str(err.value) == store.QDRANT_URL_INVALID
    assert "ftp" not in str(err.value)


def test_unbuildable_qdrant_url_is_one_friendly_error(use_qdrant_url, fake_embedder, block_network):
    """Catches httpx.InvalidURL escaping search, or a connection attempt."""
    use_qdrant_url(BAD_HOST_URL)
    with pytest.raises(store.RetrievalError) as err:
        api.search("revenue words", k=3)
    assert str(err.value) == store.QDRANT_URL_INVALID
    assert block_network == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a\ud800b", "a\ufffdb"),
        ("\udc00", "\ufffd"),
        ("end\ud800", "end\ufffd"),
        ("x\ud83d\ude00y", "x\U0001f600y"),
        ("\ufeffrevenue growth", "\ufeffrevenue growth"),
        ("", ""),
    ],
)
def test_lone_surrogates_are_replaced(text, expected):
    """Catches a sanitizer that keeps a lone surrogate, splits a pair, or alters other text."""
    assert api._replace_lone_surrogates(text) == expected


def test_query_with_lone_surrogate_reaches_the_embedder_as_utf8(indexed, fake_embedder):
    """Catches a raw query with a lone surrogate reaching a tokenizer that needs UTF-8."""
    result = api.search("zorblax \ud800 quindle", ["AAA"], k=5)
    assert result
    assert all(isinstance(p, api.Passage) for p in result)
    assert fake_embedder.queries
    for text in fake_embedder.queries:
        text.encode("utf-8")


def test_unstorable_ticker_is_an_unknown_ticker(indexed, calls):
    """Catches a ticker with a lone surrogate sent to Qdrant instead of being ignored."""
    assert api.search(C1, ["\ud800"], k=5) == api.search(C1, None, k=5)
    assert api.search(C1, ["AAA", "\ud800"], k=5) == api.search(C1, ["AAA"], k=5)
    assert calls
    for requests in calls:
        for request in requests:
            request.model_dump_json()


def _canned_points():
    return [
        SimpleNamespace(
            payload={
                "context_id": cid,
                "ticker": ["AAA"],
                "filing": "f",
                "text": cid,
                "row_ids": [],
            },
            score=score,
        )
        for cid, score in (("c", 0.5), ("b", 0.5), ("a", 0.5), ("d", 0.25))
    ]


@pytest.mark.parametrize("tickers", [None, ["AAA"]])
@pytest.mark.parametrize(("k", "expected"), [(2, ["a", "b"]), (4, ["a", "b", "c", "d"])])
def test_equal_scores_are_ordered_by_context_id_before_the_cut(
    monkeypatch, fake_embedder, tickers, k, expected
):
    """Catches a tie order that follows Qdrant, or a k cut made before the tie order."""
    canned = _canned_points()
    client = SimpleNamespace(
        query_batch_points=lambda collection, requests: [
            SimpleNamespace(points=canned[: r.limit]) for r in requests
        ]
    )
    monkeypatch.setattr(store, "get_client", lambda: client)
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.0)
    assert _ids(api.search("zorblax quindle", tickers, k=k)) == expected


@pytest.mark.parametrize("tickers", [None, ["AAA"], ["ZZZ"]])
@pytest.mark.parametrize("query", [C1, C3, "zorblax gimlet"])
def test_search_is_the_hybrid_form_of_the_shared_search(indexed, query, tickers):
    """Catches a public search that no longer returns the hybrid result of the shared body."""
    assert api.search(query, tickers, k=5) == api._search(query, tickers, 5, api._hybrid_ranked)


def test_dense_search_ranks_by_the_dense_score_alone(indexed):
    """Catches a dense_search that still fuses a sparse branch (fusion left in)."""
    query = "zorblax gimlet"
    hybrid = api.search(query, None, k=2)
    dense = api.dense_search(query, None, k=2)
    assert _ids(hybrid) == [indexed[C3], indexed[C1]]  # tied fused scores, ordered by context_id
    assert _ids(dense) == [indexed[C1], indexed[C3]]
    assert [p.score for p in dense] == pytest.approx([3**-0.5, 2**-0.5 / 2])


def test_dense_search_never_embeds_a_sparse_query(indexed, fake_embedder, monkeypatch):
    """Catches a dense_search that still computes the sparse query vector."""

    def refused(text):
        raise AssertionError("sparse_query must not be called")

    monkeypatch.setattr(fake_embedder, "sparse_query", refused)
    assert api.dense_search(C1, ["AAA"], k=3)
    assert fake_embedder.queries == [C1]


def test_dense_search_sends_one_dense_request_with_the_ticker_filter(indexed, calls):
    """Catches a dense_search that drops the ticker filter, adds a prefetch or a top-1 request."""
    result = api.dense_search(C1, ["AAA"], k=5)
    assert set(_ids(result)) == {indexed[C1], indexed[C3], indexed[C4]}
    assert result[0].context_id == indexed[C1]
    (requests,) = calls
    (request,) = requests
    assert request.prefetch is None
    assert request.using == store.DENSE_VECTOR
    assert request.limit == max(api.PREFETCH_LIMIT, 5)
    assert request.with_payload is True
    assert request.filter.must[0].match.any == ["AAA"]


@pytest.mark.parametrize(
    ("tickers", "requests_sent"), [(["AAA"], 2), (["ZZZ"], 2), (["\ud800"], 1)]
)
def test_dense_search_falls_back_to_unfiltered_dense(
    indexed, calls, monkeypatch, tickers, requests_sent
):
    """Catches a dense_search that keeps a weak filtered result or falls back to fusion."""
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.5)
    result = api.dense_search(C2, tickers, k=5)
    assert result[0].context_id == indexed[C2]
    assert len(calls) == requests_sent
    assert calls[-1][0].filter is None
    assert calls[-1][0].prefetch is None
    assert calls[-1][0].limit == max(api.PREFETCH_LIMIT, 5)


def test_dense_search_keeps_filtered_results_above_the_minimum_score(indexed, calls, monkeypatch):
    """Catches a dense_search that falls back although the filtered top score is high enough."""
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.5)
    result = api.dense_search("gimlet snorvik palendra vexmire", ["AAA"], k=5)
    assert indexed[C2] not in _ids(result)
    assert indexed[C3] in _ids(result)
    assert len(calls) == 1


@pytest.mark.parametrize(("query", "k"), [(C1, 0), (C1, -1), ("", 5), ("  \n", 5)])
def test_dense_search_with_no_work_returns_nothing(indexed, calls, fake_embedder, query, k):
    """Catches a dense_search with k<1 or a blank query that reaches the embedder or Qdrant."""
    assert api.dense_search(query, None, k=k) == []
    assert calls == []
    assert fake_embedder.queries == []


def test_dense_search_replaces_a_lone_surrogate_in_the_query(indexed, fake_embedder):
    """Catches a dense_search that sends the raw query with a lone surrogate to the embedder."""
    assert api.dense_search("zorblax \ud800 quindle", ["AAA"], k=5)
    assert fake_embedder.queries == ["zorblax � quindle"]


def _filter_tickers(flt):
    (condition,) = flt.must
    assert condition.key == "ticker"
    return condition.match.any


def test_sparse_search_ranks_by_the_sparse_score_alone(indexed):
    """Catches a sparse_search that fuses a dense branch, or ranks by the dense score."""
    query = "longw0 longw20 longw35 zorblax"
    result = api.sparse_search(query, None, k=5)
    # Sparse: LONG matches three query terms and C1 one, all terms equally rare (3:1).
    # Dense: C1 shares 1/2 of a window, no LONG window holds more than one query term.
    assert _ids(result) == [indexed[LONG], indexed[C1]]
    assert result[0].score == pytest.approx(3 * result[1].score)
    assert _ids(api.dense_search(query, None, k=5))[0] == indexed[C1]


@pytest.mark.parametrize("k", [5, 60])
def test_sparse_search_sends_one_batch_of_sparse_and_dense_top1(indexed, calls, fake_embedder, k):
    """Catches a sparse_search that drops the filter, fuses, or sends no dense top-1 request."""
    result = api.sparse_search(C1, ["AAA"], k=k)
    assert result[0].context_id == indexed[C1]
    (requests,) = calls
    sparse, top1 = requests
    assert sparse.prefetch is None
    assert sparse.query == fake_embedder.sparse_query(C1)
    assert sparse.using == store.SPARSE_VECTOR
    assert sparse.limit == max(api.PREFETCH_LIMIT, k)
    assert sparse.with_payload is True
    assert _filter_tickers(sparse.filter) == ["AAA"]
    assert top1.prefetch is None
    assert top1.query == [fake_embedder.dense_query(C1)]
    assert top1.using == store.DENSE_VECTOR
    assert top1.limit == 1
    assert _filter_tickers(top1.filter) == ["AAA"]


@pytest.mark.parametrize(
    ("query", "tickers", "requests_sent"),
    [
        ("zorblax vexmire plunthak drobble wistrel", ["AAA"], 2),  # filtered hit, weak dense
        (C2, ["AAA"], 2),  # filtered sparse result empty
        (C2, ["ZZZ"], 2),
        (C2, ["\ud800"], 1),
        (C2, None, 1),
        (C2, [], 1),
    ],
)
def test_sparse_search_falls_back_to_one_unfiltered_sparse_request(
    indexed, calls, fake_embedder, query, tickers, requests_sent
):
    """Catches a sparse_search that keeps a non-empty filtered result below the dense minimum."""
    result = api.sparse_search(query, tickers, k=5)
    assert result[0].context_id == indexed[C2]
    assert len(calls) == requests_sent
    (fallback,) = calls[-1]
    assert fallback.filter is None
    assert fallback.prefetch is None
    assert fallback.query == fake_embedder.sparse_query(query)
    assert fallback.using == store.SPARSE_VECTOR
    assert fallback.limit == max(api.PREFETCH_LIMIT, 5)
    assert fallback.with_payload is True


def test_sparse_search_keeps_filtered_results_above_the_minimum_dense_score(
    indexed, calls, monkeypatch
):
    """Catches a sparse_search that falls back although the filtered dense top score is high."""
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.5)
    result = api.sparse_search("gimlet snorvik palendra vexmire", ["AAA"], k=5)
    assert indexed[C2] not in _ids(result)
    assert indexed[C3] in _ids(result)
    assert len(calls) == 1


@pytest.mark.parametrize(("query", "k"), [(C1, 0), (C1, -1), ("", 5), ("  \n", 5)])
def test_sparse_search_with_no_work_returns_nothing(indexed, calls, fake_embedder, query, k):
    """Catches a sparse_search with k<1 or a blank query that reaches the embedder or Qdrant."""
    assert api.sparse_search(query, ["AAA"], k=k) == []
    assert calls == []
    assert fake_embedder.queries == []


def test_sparse_search_replaces_a_lone_surrogate_and_embeds_both_queries(indexed, fake_embedder):
    """Catches a raw surrogate reaching the embedder, or a missing dense query."""
    assert api.sparse_search("zorblax \ud800 quindle", ["AAA"], k=5)
    assert fake_embedder.queries == ["zorblax � quindle"] * 2


def test_sparse_search_reports_the_requested_ticker(indexed):
    """Catches a sparse_search Passage whose ticker ignores the requested ticker."""
    found = [p for p in api.sparse_search(C3, ["BBB"], k=5) if p.context_id == indexed[C3]]
    assert [(p.ticker, p.text, p.filing) for p in found] == [("BBB", C3, found[0].filing)]
    assert found[0].row_ids == sorted(found[0].row_ids)
    assert len(found[0].row_ids) == 2


@pytest.mark.parametrize("tickers", [None, ["AAA"]])
@pytest.mark.parametrize(("k", "expected"), [(2, ["a", "b"]), (4, ["a", "b", "c", "d"])])
def test_sparse_search_orders_equal_scores_by_context_id_before_the_cut(
    monkeypatch, fake_embedder, tickers, k, expected
):
    """Catches a sparse tie order that follows Qdrant, or a k cut made before the tie order."""
    canned = _canned_points()
    client = SimpleNamespace(
        query_batch_points=lambda collection, requests: [
            SimpleNamespace(points=canned[: r.limit]) for r in requests
        ]
    )
    monkeypatch.setattr(store, "get_client", lambda: client)
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.0)
    assert _ids(api.sparse_search("zorblax quindle", tickers, k=k)) == expected


def _assert_fused_request(request, fake_embedder, text, tickers, depth):
    dense_branch, sparse_branch = request.prefetch
    assert dense_branch.query == [fake_embedder.dense_query(text)]
    assert dense_branch.using == store.DENSE_VECTOR
    assert sparse_branch.query == fake_embedder.sparse_query(text)
    assert sparse_branch.using == store.SPARSE_VECTOR
    for branch in (dense_branch, sparse_branch):
        assert branch.limit == depth
        assert branch.prefetch is None
        if tickers is None:
            assert branch.filter is None
        else:
            assert _filter_tickers(branch.filter) == tickers
    assert request.query == models.FusionQuery(fusion=models.Fusion.RRF)
    assert request.limit == 2 * depth
    assert request.filter is None
    assert request.with_payload is True


@pytest.mark.parametrize("k", [5, 60])
def test_search_filtered_batch_is_fused_prefetch_plus_dense_top1(
    indexed, calls, fake_embedder, monkeypatch, k
):
    """Catches a search whose prefetch, RRF, limits, filter placement or top-1 request drift."""
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", 0.5)
    text = "gimlet snorvik palendra vexmire"
    api.search(text, ["AAA"], k=k)
    (requests,) = calls
    fused, top1 = requests
    _assert_fused_request(fused, fake_embedder, text, ["AAA"], max(api.PREFETCH_LIMIT, k))
    assert top1.prefetch is None
    assert top1.query == [fake_embedder.dense_query(text)]
    assert top1.using == store.DENSE_VECTOR
    assert top1.limit == 1
    assert _filter_tickers(top1.filter) == ["AAA"]


@pytest.mark.parametrize("k", [5, 60])
def test_search_fallback_is_one_unfiltered_fused_request(indexed, calls, fake_embedder, k):
    """Catches a fallback that keeps the filter in a prefetch or is not the same fused shape."""
    api.search(C2, ["ZZZ"], k=k)
    first, fallback = calls
    assert len(first) == 2
    (request,) = fallback
    _assert_fused_request(request, fake_embedder, C2, None, max(api.PREFETCH_LIMIT, k))
