"""Tests for atlas_kv.api.lookup and atlas_kv.index (knowledge-graph fact lookup)."""

import math
import threading
import time

import pytest

from atlas_kv import api, index
from atlas_kv.tests.build_fakes import row, write_kg

# --- k and blank queries ---------------------------------------------------------------


@pytest.mark.parametrize("k", [0, -1])
def test_k_below_one_returns_empty_without_io(kg, k):
    """Fails if k < 1 reads the (missing) files, embeds, or slices with a negative k."""
    _, fake = kg
    assert api.lookup("suppliers", None, k) == []
    assert fake.texts == []


@pytest.mark.parametrize("query", ["", "  \n\t"])
def test_blank_query_returns_empty_without_io(kg, query):
    """Fails if a blank query reaches the files or the embedder."""
    _, fake = kg
    assert api.lookup(query) == []
    assert fake.texts == []


# --- ranking ---------------------------------------------------------------------------


def test_ranks_by_cosine_not_dot_product(kg):
    """Fails if rows are not normalised (dot product ranks [3,0] above and scores 3.0)."""
    kg_dir, _ = kg
    write_kg(
        kg_dir,
        [row(tail="Far"), row(tail="Near"), row(tail="Diag")],
        [[0.0, 5.0], [3.0, 0.0], [1.0, 1.0]],
    )
    facts = api.lookup("suppliers")
    assert [f.tail for f in facts] == ["Near", "Diag", "Far"]
    assert [f.score for f in facts] == pytest.approx([1.0, 1 / math.sqrt(2), 0.0], abs=1e-6)


def test_query_vector_is_normalised(kg):
    """Fails if the query is not normalised: a [4,0] query would give a score of 4."""
    kg_dir, fake = kg
    fake.vector = [4.0, 0.0]
    write_kg(kg_dir, [row()], [[2.0, 0.0]])
    assert api.lookup("suppliers")[0].score == pytest.approx(1.0, abs=1e-6)


def test_fact_fields(kg):
    """Fails if relation is an enum, source is not the triple source, or score is not a float."""
    kg_dir, _ = kg
    write_kg(
        kg_dir,
        [row(head="Apple Inc.", relation="operates_in_sector", tail="Tech", source="reference")],
        [[2.0, 0.0]],
    )
    (fact,) = api.lookup("sector")
    assert fact.head == "Apple Inc."
    assert type(fact.relation) is str
    assert fact.relation == "operates_in_sector"
    assert fact.tail == "Tech"
    assert fact.source == "reference"
    assert type(fact.score) is float
    assert fact.score == pytest.approx(1.0, abs=1e-6)


def test_top_k_cut(kg):
    """Fails if k is ignored or the lowest-scoring rows are returned."""
    kg_dir, _ = kg
    write_kg(
        kg_dir,
        [row(tail="C"), row(tail="A"), row(tail="B")],
        [[0.0, 1.0], [1.0, 0.0], [1.0, 1.0]],
    )
    assert [f.tail for f in api.lookup("q", k=2)] == ["A", "B"]
    assert [f.tail for f in api.lookup("q", k=1)] == ["A"]
    assert len(api.lookup("q", k=50)) == 3


def test_equal_scores_keep_file_order(kg):
    """Fails if ties are broken by anything but the row order in the file."""
    kg_dir, _ = kg
    tails = ["Z", "M", "A", "Q"]
    write_kg(kg_dir, [row(tail=t) for t in tails], [[1.0, 0.0]] * 4)
    assert [f.tail for f in api.lookup("q")] == tails
    assert [f.tail for f in api.lookup("q", k=2)] == ["Z", "M"]


# --- ticker filter ---------------------------------------------------------------------


@pytest.fixture
def two_tickers(kg):
    kg_dir, fake = kg
    rows = [
        row(tail="A1", ticker="AAA"),
        row(tail="B1", ticker="BBB"),
        row(tail="N1", ticker=None),
        row(tail="A2", ticker="AAA"),
    ]
    write_kg(kg_dir, rows, [[1.0, 0.0], [1.0, 0.0], [1.0, 0.0], [0.5, 0.5]])
    return fake


def test_ticker_filter_keeps_only_that_ticker(two_tickers):
    """Fails if rows of other tickers or null tickers leak through the filter."""
    assert [f.tail for f in api.lookup("q", ["AAA"])] == ["A1", "A2"]


def test_ticker_filter_several_tickers(two_tickers):
    """Fails if only the first ticker of the list is honoured."""
    assert [f.tail for f in api.lookup("q", ["BBB", "AAA"])] == ["A1", "B1", "A2"]


@pytest.mark.parametrize("tickers", [[], None])
def test_no_ticker_filter(two_tickers, tickers):
    """Fails if an empty list is treated as 'match nothing' or None as a filter."""
    assert len(api.lookup("q", tickers)) == 4


def test_null_ticker_never_matches_a_filter(two_tickers):
    """Fails if null-ticker rows are returned for any filter."""
    assert "N1" not in [f.tail for f in api.lookup("q", ["AAA", "BBB", "None", ""])]


def test_filter_without_match_is_empty_and_skips_embedder(two_tickers):
    """Fails if no match falls back to all rows or still calls the embedder."""
    assert api.lookup("q", ["ZZZ"]) == []
    assert two_tickers.texts == []


# --- query text ------------------------------------------------------------------------


def test_lone_surrogate_becomes_replacement_char(kg):
    """Fails if a lone surrogate reaches the embedder (it cannot be UTF-8 encoded)."""
    kg_dir, fake = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    api.lookup("\ud800abc")
    assert fake.texts == ["�abc"]


# --- cache -----------------------------------------------------------------------------


def test_good_load_is_cached(kg):
    """Fails if every lookup re-reads the files."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    first = api.lookup("q")
    (kg_dir / index.TRIPLES_FILE).unlink()
    (kg_dir / index.VECTORS_FILE).unlink()
    assert api.lookup("q") == first


def test_failure_is_not_cached(kg):
    """Fails if a not-built error sticks after the files are written."""
    kg_dir, _ = kg
    with pytest.raises(api.KGNotBuiltError):
        api.lookup("q")
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    assert [f.tail for f in api.lookup("q")] == ["Vendor X"]


def test_query_dimension_mismatch_is_not_cached(kg):
    """Fails if vectors of another width raise anything but KG_MISMATCH, or stay cached."""
    kg_dir, fake = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0, 0.0]])
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("q")
    assert str(err.value) == api.KG_MISMATCH
    write_kg(kg_dir, [row(tail="Vendor Z")], [[1.0, 0.0]])
    assert [f.tail for f in api.lookup("q")] == ["Vendor Z"]


def test_files_that_cannot_be_checked_are_a_mismatch(kg, monkeypatch):
    """Fails if an access error while checking the files escapes instead of KG_MISMATCH."""

    def denied(self):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(index.Path, "is_file", denied)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("q")
    assert str(err.value) == api.KG_MISMATCH


def test_missing_file_wins_over_a_failed_check(kg, monkeypatch):
    """Fails if a missing vectors file is reported as a mismatch when the other check fails."""
    real_is_file = index.Path.is_file

    def check(self):
        if self.name == index.TRIPLES_FILE:
            raise PermissionError(13, "Access is denied")
        return real_is_file(self)

    monkeypatch.setattr(index.Path, "is_file", check)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("q")
    assert str(err.value) == api.KG_NOT_BUILT


def test_concurrent_lookups_load_once(kg, monkeypatch):
    """Fails if concurrent first lookups each load the files (no lock around the load)."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    real_load = index.load_index
    calls = []

    def slow_load(path):
        calls.append(path)
        time.sleep(0.2)
        return real_load(path)

    monkeypatch.setattr(index, "load_index", slow_load)
    results = [None] * 8
    gate = threading.Barrier(8)

    def work(i):
        gate.wait(timeout=60)
        results[i] = api.lookup("q")

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert len(calls) == 1
    assert all(r == results[0] and len(r) == 1 for r in results)
