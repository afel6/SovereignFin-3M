"""Reading rows files back, and the per-row metrics computed from ranks."""

import pytest

from evaluation.retrieval.rows import (
    ROWS_UNREADABLE,
    RankRow,
    mrr_from_ranks,
    read_rows,
    recall_from_ranks,
    row_metrics,
    write_rows,
)

PREFIX = "A rows file cannot be read: "
GOOD_HEADER = "row_id,split,mode,relevant,ranks"


def write_text(path, text):
    path.write_bytes(text.encode("utf-8"))
    return path


def test_read_rows_returns_what_write_rows_wrote_with_split_and_empty_ranks(tmp_path):
    """Catches a reader that drops the split, turns empty ranks into (0,) or misses a row."""
    path = tmp_path / "rows.csv"
    rows = [
        RankRow("a", "oracle", 2, (1, 4), "test"),
        RankRow("b", "on", 1, (), "test"),
        RankRow("c,d", 'o"ff', 3, (12,), "test"),
    ]
    write_rows(path, "test", rows)
    assert read_rows(path) == rows


def test_read_rows_of_a_header_only_file_is_empty(tmp_path):
    """Catches treating a file with no rows as unreadable."""
    assert read_rows(write_text(tmp_path / "r.csv", GOOD_HEADER + "\n")) == []


def test_rankrow_split_defaults_to_empty_and_is_last():
    """Catches a split field that is required or placed before the ranks."""
    assert RankRow("a", "on", 1, (1,)).split == ""
    assert RankRow("a", "on", 1, (1,), "dev").split == "dev"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "row_id,split,mode,relevant\na,dev,on,1\n",
        "ROW_ID,split,mode,relevant,ranks\na,dev,on,1,1\n",
        "mode,split,row_id,relevant,ranks\na,dev,on,1,1\n",
        GOOD_HEADER + ",extra\na,dev,on,1,1,x\n",
        GOOD_HEADER + "\na,dev,on,one,1\n",
        GOOD_HEADER + "\na,dev,on,1,1;x\n",
        GOOD_HEADER + "\na,dev,on,1,1;;3\n",
        GOOD_HEADER + "\na,dev,on,1\n",
        GOOD_HEADER + "\na,dev,on,1,1,9\n",
        GOOD_HEADER + "\na,dev,on,0,\n",
        GOOD_HEADER + "\na,dev,on,-2,1\n",
        GOOD_HEADER + "\na,dev,on,1,0\n",
        GOOD_HEADER + "\na,dev,on,2,3;-1\n",
    ],
)
def test_read_rows_refuses_a_bad_header_int_or_row_with_the_one_line(tmp_path, text):
    """Catches a reader that accepts a wrong header, lets int() errors escape or skips bad rows."""
    with pytest.raises(ValueError) as caught:
        read_rows(write_text(tmp_path / "r.csv", text))
    message = str(caught.value)
    assert message.startswith(PREFIX)
    assert "\n" not in message


def test_read_rows_refuses_a_missing_file_and_bytes_that_are_not_utf8(tmp_path):
    """Catches an OSError or UnicodeDecodeError escaping instead of ROWS_UNREADABLE."""
    with pytest.raises(ValueError, match="cannot be read"):
        read_rows(tmp_path / "missing.csv")
    bad = tmp_path / "bad.csv"
    bad.write_bytes(GOOD_HEADER.encode("utf-8") + b"\n\xff\xfe,dev,on,1,1\n")
    with pytest.raises(ValueError, match="cannot be read"):
        read_rows(bad)


def test_rows_unreadable_message_format_names_the_reason():
    """Catches a message without the reason slot."""
    assert ROWS_UNREADABLE.startswith(PREFIX)
    assert "{reason}" in ROWS_UNREADABLE


def test_recall_from_ranks_is_share_of_relevant_not_of_found_and_cuts_at_k():
    """Catches dividing by len(ranks), a hit rate, and a cut at k-1 or k+1."""
    assert recall_from_ranks((1, 5, 12), 4, 5) == 0.5
    assert recall_from_ranks((5, 6), 2, 5) == 0.5
    assert recall_from_ranks((5, 6), 2, 6) == 1.0
    assert recall_from_ranks((), 3, 10) == 0.0


def test_mrr_from_ranks_uses_the_best_rank_and_zero_past_k():
    """Catches using the first listed or the last rank, and counting a rank past k."""
    assert mrr_from_ranks((7, 3, 9), 10) == pytest.approx(1 / 3)
    assert mrr_from_ranks((10,), 10) == 0.1
    assert mrr_from_ranks((11,), 10) == 0.0
    assert mrr_from_ranks((), 10) == 0.0


def test_row_metrics_gives_recall_at_1_5_10_then_mrr_at_10():
    """Catches a wrong k tuple, a swapped order, or MRR cut at another k."""
    assert row_metrics(RankRow("a", "on", 2, (1, 7))) == (0.5, 0.5, 1.0, 1.0)
    assert row_metrics(RankRow("b", "on", 4, (4, 12))) == (0.0, 0.25, 0.25, 0.25)
    assert row_metrics(RankRow("c", "on", 1, (11,))) == (0.0, 0.0, 0.0, 0.0)
