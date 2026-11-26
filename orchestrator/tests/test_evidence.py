"""Evidence builders: value formatting, passages, SQL rows, anomalies, KG facts, labels, windows."""

import hashlib
from datetime import date, datetime
from decimal import Decimal

import pytest

from atlas_kv.api import Fact
from orchestrator import evidence as ev
from orchestrator.tests.conftest import APPLE_PASSAGE, LATE_ROWS, TESLA_HITS, evidence_item
from rag_engine.api import Passage

LATE_PARAMS = {"start_date": "2023-01-01", "end_date": "2023-12-31", "min_days_late": 15}
NAN = float("nan")
INF = float("inf")


class Odd:
    """An object with no special handling."""

    def __str__(self) -> str:
        return "odd-object"


def passage(context_id: str, ticker: str, text: str = "t", score: float = 0.5) -> Passage:
    """A passage with only the fields the tests vary."""
    return Passage(
        context_id=context_id, ticker=ticker, filing="10-K", text=text, score=score, row_ids=[]
    )


def item(item_id: str) -> dict:
    """A minimal evidence item."""
    return evidence_item(item_id, item_id, "sql")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("21.50"), "21.50"),  # decimal_trailing_zero_lost
        (True, "true"),  # bool_as_int
        (False, "false"),
        (None, "none"),
        (date(2023, 11, 2), "2023-11-02"),
        (datetime(2023, 11, 2, 10, 30), "2023-11-02T10:30:00"),  # datetime_not_isoformat
        ([1, "a", None], "1, a, none"),
        ((Decimal("1.50"), True), "1.50, true"),  # list_items_not_formatted_recursively
        (7, "7"),
    ],
)
def test_fmt_value(value, expected):
    """fmt_value renders each type as the spec says."""
    assert ev.fmt_value(value) == expected


def test_fmt_amount_fixed_decimals():
    """float_not_decimal_str: amounts keep 2 decimals."""
    assert ev.fmt_amount(125000.0) == "125000.00"
    assert ev.fmt_amount(9950.5) == "9950.50"


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (0.99975413, "0.99975413"),
        (0.981, "0.981"),
        (0.9, "0.9"),
        (0.5, "0.5"),
        (1.0, "1"),
        (NAN, "nan"),
    ],
)
def test_fmt_score_keeps_the_digits_that_tell_scores_apart(score, expected):
    """Fails if scores print with 3 decimals ("1.000" for 0.99975413) or keep trailing zeros."""
    assert ev.fmt_score(score) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, "true"),  # bool_as_int
        (5, 5),
        (NAN, None),  # nan_leaks_into_json
        (INF, None),
        (-INF, None),
        (Decimal("21.50"), 21.5),  # decimal_as_str
        (Decimal("NaN"), None),
        (Decimal("Infinity"), None),
        (date(2023, 11, 2), "2023-11-02"),
        (datetime(2023, 11, 2, 10, 30), "2023-11-02T10:30:00"),
        ([1, True, None], "1; true; none"),  # list_joined_with_comma
        (Odd(), "odd-object"),
    ],
)
def test_json_safe(value, expected):
    """json_safe returns a chart-safe primitive for every type."""
    result = ev.json_safe(value)
    assert result == expected
    assert type(result) is type(expected)


def test_chart_row_maps_values_into_a_new_dict():
    """chart_row converts every value and does not return or mutate its input."""
    row = {"a": Decimal("1.50"), "b": NAN, "c": date(2023, 1, 2), "d": "x"}
    out = ev.chart_row(row)
    assert out == {"a": 1.5, "b": None, "c": "2023-01-02", "d": "x"}
    assert out is not row
    assert row["a"] == Decimal("1.50")


def test_passages_evidence_fields():
    """A passage becomes a rag item keyed by its context id."""
    want = {"id": "0f3a9c1d2e4b5a69", "source": "rag", "ticker": "AAPL", "text": APPLE_PASSAGE.text}
    assert ev.passages_evidence([APPLE_PASSAGE]) == [want]


def test_passages_evidence_text_capped_at_4000():
    """no_text_cap: a long passage is cut to 4000 characters."""
    out = ev.passages_evidence([passage("c1", "AAPL", "a" * 3999 + "bc")])
    assert out[0]["text"] == "a" * 3999 + "b"


def test_keep_tickers_empty_filter_keeps_everything():
    """filter_applied_when_tickers_empty: no tickers means no filter and no flag."""
    passages = [passage("c1", "AAPL"), passage("c2", "TSLA")]
    assert ev.keep_tickers(passages, []) == (passages, False)


@pytest.mark.parametrize(
    ("wanted", "kept", "flag"),
    [(["AAPL"], [0], True), (["AAPL", "MSFT", "TSLA"], [0, 1, 2], False), (["IBM"], [], True)],
)
def test_keep_tickers_drops_other_companies_and_flags(wanted, kept, flag):
    """Passages of other tickers are dropped and the flag says so; nothing dropped, no flag."""
    ps = [passage("c1", "AAPL"), passage("c2", "MSFT"), passage("c3", "TSLA")]
    assert ev.keep_tickers(ps, wanted) == ([ps[i] for i in kept], flag)


@pytest.mark.parametrize("score", [0.0, -3.0, 1e-9])
def test_keep_tickers_ignores_score(score):
    """score_thresholded: a passage of a wanted ticker stays whatever its score."""
    p = passage("c1", "AAPL", score=score)
    assert ev.keep_tickers([p], ["AAPL"]) == ([p], False)


DATES = {"start_date": "2023-01-01", "end_date": "2023-12-31"}


LATE_RULE = "; late means paid more than 15 days after the due date"
FLAG_RULE = "; flagged means an anomaly score of at least 0.7"
# fmt: off
HEADER_CASES = [
    ("late_payments", "AAPL", LATE_PARAMS, 2,
     "late_payments for AAPL, invoices 2023-01-01 to 2023-12-31: 2 rows" + LATE_RULE),
    ("anomaly_summary", "AAPL", {**DATES, "min_score": 0.7}, 3,
     "anomaly_summary for AAPL, across all years: 3 rows" + FLAG_RULE),
    ("vendor_payments", None, {}, 0,
     "vendor_payments for all companies, invoices any to any: 0 rows"),
    ("top_transactions", "TSLA", {"start_date": None, "end_date": "2023-06-30"}, 5,
     "top_transactions for TSLA, invoices any to 2023-06-30: 5 rows"),
    ("company_overview", "MSFT", {"start_date": "2022-01-01"}, 1,
     "company_overview for MSFT, across all years: 1 rows"),
]
# fmt: on


@pytest.mark.parametrize(
    ("name", "ticker", "params", "n_rows", "expected"),
    HEADER_CASES,
    ids=["late_rule", "flag_rule", "any_bounds_all_companies", "open_start", "open_end"],
)
def test_sql_header_text(name, ticker, params, n_rows, expected):
    """The header names the query, scope, bounds and, for two queries, the rule."""
    assert ev.sql_header_text(name, ticker, params, n_rows) == expected


@pytest.mark.parametrize(
    ("name", "ticker", "row", "expected"),
    [
        ("company_overview", None, {"ticker": "AAPL"}, "company_overview:AAPL"),
        ("company_overview", "MSFT", {}, "company_overview:MSFT"),
        ("company_overview", "MSFT", {"ticker": "AAPL"}, "company_overview:AAPL"),
        ("vendor_payments", "AAPL", {"vendor_id": 17}, "vendor_payments:AAPL:17"),
        ("vendor_payments", "AAPL", {"ticker": "TSLA", "vendor_id": 17}, "vendor_payments:AAPL:17"),
        ("late_payments", None, {"ticker": "AAPL", "vendor_id": 17}, "late_payments:AAPL:17"),
        ("late_payments", "MSFT", {"vendor_id": 42}, "late_payments:MSFT:42"),
        ("late_payments", "MSFT", {"ticker": "AAPL", "vendor_id": 42}, "late_payments:AAPL:42"),
        ("top_transactions", "AAPL", {"txn_id": "T-9"}, "top_transactions:T-9"),
        ("anomaly_summary", None, {"model_version": "gnn-v1"}, "anomaly_summary:all:gnn-v1"),
        ("anomaly_summary", "AAPL", {"model_version": "gnn-v1"}, "anomaly_summary:AAPL:gnn-v1"),
    ],
)
def test_sql_row_id(name, ticker, row, expected):
    """Each query builds its row id from the spec's pattern (row ticker before call ticker)."""
    assert ev.sql_row_id(name, ticker, row) == expected


LATE_HEADER = "late_payments for INTU, invoices 2023-01-01 to 2023-12-31: "


@pytest.mark.parametrize(
    ("n_rows", "total", "count"),
    [
        (10, 40, "showing 10 of 40 rows"),
        (10, 10, "10 rows"),
        (10, None, "10 rows"),
        (10, 3, "10 rows"),
    ],
    ids=["truncated", "equal", "none", "smaller"],
)
def test_sql_header_text_total_rows(n_rows, total, count):
    """Fails if the total is shown when it is not larger than the rows, or when it is None."""
    got = ev.sql_header_text("late_payments", "INTU", LATE_PARAMS, n_rows, total)
    assert got == LATE_HEADER + count + LATE_RULE


def test_without_total_drops_the_key_and_returns_the_total():
    """Fails if the rows are mutated, the key stays, or an empty list gives a number."""
    rows = [{"a": 1, "total_rows": 40}, {"a": 2, "total_rows": 40}]
    assert ev.without_total(rows) == ([{"a": 1}, {"a": 2}], 40)
    assert rows[0] == {"a": 1, "total_rows": 40}
    assert ev.without_total([{"a": 1}]) == ([{"a": 1}], None)
    assert ev.without_total([]) == ([], None)


def test_sql_evidence_total_reaches_the_header_only():
    """Fails if the total is left out of the header text."""
    out = ev.sql_evidence("late_payments", "INTU", LATE_PARAMS, LATE_ROWS, 40)
    assert out[0]["text"] == LATE_HEADER + "showing 2 of 40 rows" + LATE_RULE


def test_sql_evidence_header_then_rows():
    """The header comes first, then one item per row with readable label value text."""
    out = ev.sql_evidence("late_payments", "AAPL", LATE_PARAMS, LATE_ROWS)
    header = HEADER_CASES[0][4]
    assert out[0] == {
        "id": "late_payments:AAPL:header",
        "source": "sql",
        "ticker": "AAPL",
        "text": header,
    }
    assert [e["id"] for e in out[1:]] == ["late_payments:AAPL:17", "late_payments:AAPL:42"]
    assert out[1] == {
        "id": "late_payments:AAPL:17",
        "source": "sql",
        "ticker": "AAPL",
        "text": "Ticker AAPL; vendor id 17; vendor name Northwind Logistics; late count 4; "
        "average days late 21.50; maximum days late 30; late amount 48210.75",
    }


def test_sql_evidence_tickers_and_all_ids():
    """No call ticker names ids with 'all'; the header keeps the call ticker, rows their own."""
    rows = [{"ticker": "TSLA", "vendor_id": 3}, {"vendor_id": 4}]
    out = ev.sql_evidence("vendor_payments", None, {}, rows)
    assert out[0]["id"] == "vendor_payments:all:header"
    assert [e["ticker"] for e in out] == [None, "TSLA", None]  # row_ticker_ignored
    out = ev.sql_evidence("vendor_payments", "MSFT", {}, rows)
    assert [e["ticker"] for e in out] == ["MSFT", "TSLA", "MSFT"]
    empty = ev.sql_evidence("vendor_payments", None, {}, [])
    assert [(e["id"], e["ticker"]) for e in empty] == [("vendor_payments:all:empty", None)]


def test_sql_evidence_row_values_use_fmt_value():
    """None and bool render as none/true in a row's text."""
    row = {"txn_id": "T1", "memo": None, "flag": True, "day": date(2023, 1, 2)}
    out = ev.sql_evidence("top_transactions", "AAPL", {}, [row])
    assert out[1]["text"] == "Transaction id T1; memo none; flag true; day 2023-01-02"


def test_sql_evidence_caps_rows_at_20():
    """no_row_cap: 25 rows give the header and the first 20 rows only."""
    rows = [{"txn_id": f"T{i}"} for i in range(25)]
    out = ev.sql_evidence("top_transactions", "AAPL", {}, rows)
    ids = [e["id"] for e in out]
    assert len(out) == 21
    assert ids[0] == "top_transactions:AAPL:header"
    assert ids[1] == "top_transactions:T0"
    assert ids[-1] == "top_transactions:T19"


def test_sql_evidence_row_text_capped_at_300():
    """no_row_char_cap: a row's text is cut to 300 characters."""
    row = {"ticker": "AAPL", "vendor_id": 1, "vendor_name": "x" * 1000}
    out = ev.sql_evidence("vendor_payments", "AAPL", {}, [row])
    assert len(out[1]["text"]) == 300
    assert out[1]["text"].startswith("Ticker AAPL; vendor id 1; vendor name xxx")


def test_sql_evidence_no_rows_gives_one_empty_item():
    """header_dropped_over_cap aside, zero rows give one :empty item with the header text."""
    out = ev.sql_evidence("late_payments", "AAPL", LATE_PARAMS, [])
    assert out == [
        {
            "id": "late_payments:AAPL:empty",
            "source": "sql",
            "ticker": "AAPL",
            "text": "late_payments for AAPL, invoices 2023-01-01 to "
            "2023-12-31: 0 rows; late means paid more than 15 days after the due date",
        }
    ]


def test_sql_evidence_row_text_example():
    """Fails if labels are not split on underscores or abbreviations are not spelled out."""
    row = {"ticker": "AAPL", "vendor_id": 7, "avg_days_late": 22.98, "min_amount": 1, "txn_id": "T"}
    out = ev.sql_evidence("vendor_payments", "AAPL", {}, [row])
    assert out[1]["text"] == (
        "Ticker AAPL; vendor id 7; average days late 22.98; minimum amount 1; transaction id T"
    )


def test_anomaly_text_exact_format():
    """The anomaly sentence matches the spec character for character."""
    assert ev.anomaly_text(TESLA_HITS[0]) == (
        "Transaction 90211 (TSLA, vendor Volt Parts, invoice 2023-11-02): amount 125000.00, "
        "anomaly score 0.981 (rank score, not a probability, model gnn-v1). "
        "Reasons: Amount is 14.2x the median of recent invoices from this vendor."
    )


@pytest.mark.parametrize(
    ("reasons", "tail"),
    [
        (["Paid on a weekend", "Round amount"], "Paid on a weekend; Round amount."),
        ([], "none listed."),
    ],
)
def test_anomaly_text_reasons(reasons, tail):
    """Reasons are joined with '; ' and an empty list reads 'none listed'."""
    hit = TESLA_HITS[1].model_copy(update={"reasons": reasons})
    assert ev.anomaly_text(hit).endswith("Reasons: " + tail)


def test_anomaly_text_weekend_reason_names_the_payment_date():
    """Fails if the weekend reason omits the payment date, or other reasons get one."""
    paid = TESLA_HITS[1].model_copy(update={"paid_on": date(2022, 3, 20)})
    assert ev.anomaly_text(paid).endswith("Reasons: Paid on a weekend (paid on 2022-03-20).")
    assert ev.anomaly_text(TESLA_HITS[1]).endswith("Reasons: Paid on a weekend.")
    other = TESLA_HITS[0].model_copy(update={"paid_on": date(2022, 3, 20)})
    assert "paid on 2022" not in ev.anomaly_text(other)


TIE = ev.Ties(count=15, score=0.99975413, exact=True)
TIE_TEXT = "15 transactions of TSLA share the top anomaly score 0.99975413"


@pytest.mark.parametrize(
    ("ties", "period", "text"),
    [
        (TIE, (None, None), TIE_TEXT + "; showing 2 by transaction id."),
        (
            TIE,
            ("2023-01-01", "2023-12-31"),
            "15 transactions of TSLA with invoices 2023-01-01 to 2023-12-31 share the top "
            "anomaly score 0.99975413; showing 2 by transaction id.",
        ),
        (
            ev.Ties(count=2, score=0.5, exact=True),
            (None, "2023-06-30"),
            "2 transactions of TSLA with invoices any to 2023-06-30 share the top anomaly "
            "score 0.5.",
        ),
        (
            ev.Ties(count=15, score=0.99975413, exact=False),
            (None, None),
            "At least " + TIE_TEXT + "; showing 2 by transaction id.",
        ),
    ],
    ids=["no_period", "period", "all_shown", "at_least"],
)
def test_anomaly_evidence_tie_item_first(ties, period, text):
    """Fails if the tie line is missing, not first, not a scope id, or loses period/at-least."""
    out = ev.anomaly_evidence(TESLA_HITS, "TSLA", period, ties)
    assert [e["id"] for e in out] == ["anomaly:TSLA:header", "90211", "90388"]
    assert out[0]["source"] == "anomaly"
    assert out[0]["ticker"] == "TSLA"
    assert out[0]["text"] == text
    assert ev.is_scope_item(out[0]["id"])


def test_anomaly_evidence_tie_line_names_all_companies():
    """Fails if a no-ticker tie line is not written for all companies."""
    out = ev.anomaly_evidence(TESLA_HITS, None, (None, None), TIE)
    assert out[0]["id"] == "anomaly:all:header"
    assert out[0]["text"].startswith("15 transactions of all companies share")


def test_anomaly_evidence_items():
    """Each hit becomes an anomaly item keyed by its transaction id."""
    out = ev.anomaly_evidence(TESLA_HITS, "TSLA", ("2023-01-01", "2023-12-31"))
    got = [(e["id"], e["source"], e["ticker"]) for e in out]
    assert got == [("90211", "anomaly", "TSLA"), ("90388", "anomaly", "TSLA")]
    assert out[0]["text"] == ev.anomaly_text(TESLA_HITS[0])


def test_anomaly_evidence_caps_at_10_hits():
    """no_anomaly_cap: only the first 10 of 12 hits are kept."""
    hits = [TESLA_HITS[0].model_copy(update={"transaction_id": str(i)}) for i in range(12)]
    out = ev.anomaly_evidence(hits, "TSLA", (None, None))
    assert [e["id"] for e in out] == [str(i) for i in range(10)]


NONE_FOR = "No stored anomaly scores for "


# fmt: off
@pytest.mark.parametrize(("ticker", "years", "item_id", "text"), [
    ("TSLA", (None, None), "anomaly:TSLA:empty", NONE_FOR + "TSLA."),
    ("TSLA", ("2022-01-01", "2023-12-31"), "anomaly:TSLA:empty",
     NONE_FOR + "TSLA with invoices 2022-01-01 to 2023-12-31."),
    (None, (None, None), "anomaly:all:empty", NONE_FOR + "all companies."),
    (None, ("2023-01-01", None), "anomaly:all:empty",
     NONE_FOR + "all companies with invoices 2023-01-01 to any."),
])
# fmt: on
def test_anomaly_evidence_no_hits(ticker, years, item_id, text):
    """With no hits one empty item says so, with the period when a bound is set."""
    out = ev.anomaly_evidence([], ticker, years, TIE)
    assert len(out) == 1
    assert out[0]["id"] == item_id
    assert out[0]["text"] == text


def kg_id(*parts: str) -> str:
    """The KG id from the spec's formula."""
    return "kg:" + hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]


def test_kg_evidence_fields_and_id():
    """The id is kg: plus the first 16 hex of the sha256 of the unit-separated parts."""
    fact = Fact(head="Apple", relation="supplier_of", tail="Foxconn", source="10-K", score=0.5)
    assert ev.kg_evidence([fact]) == [
        {
            "id": kg_id("Apple", "supplier_of", "Foxconn", "10-K"),
            "source": "kg",
            "ticker": None,
            "text": "Apple supplier_of Foxconn (source: 10-K)",
        }
    ]


def test_kg_id_uses_separator_and_utf8():
    """no_separator: shifting text between fields changes the id; non-ASCII is utf-8 encoded."""
    a = Fact(head="ab", relation="c", tail="d", source="s", score=0.1)
    b = Fact(head="a", relation="bc", tail="d", source="s", score=0.1)
    ida, idb = (ev.kg_evidence([f])[0]["id"] for f in (a, b))
    assert ida == kg_id("ab", "c", "d", "s")
    assert idb == kg_id("a", "bc", "d", "s")
    assert ida != idb
    z = Fact(head="Zürich", relation="r", tail="t", source="s", score=0.1)
    assert ev.kg_evidence([z])[0]["id"] == kg_id("Zürich", "r", "t", "s")


@pytest.mark.parametrize("count", [0, 1, 24])
def test_label_up_to_cap_keeps_all_in_order(count):
    """Up to 24 items are all kept under E1..En."""
    items = [item(f"x{i}") for i in range(count)]
    labels = ev.label(items)
    assert list(labels) == [f"E{i + 1}" for i in range(count)]
    assert list(labels.values()) == items


def test_label_over_cap_keeps_headers_and_empty_items():
    """header_dropped_over_cap: header and empty items survive, the rest fill the slots."""
    items = [item(f"x{i}") for i in range(30)]
    items[5], items[27], items[29] = item("a:header"), item("b:empty"), item("c:header")
    labels = ev.label(items)
    expected = (
        [f"x{i}" for i in range(5)]
        + ["a:header"]
        + [f"x{i}" for i in range(6, 22)]
        + ["b:empty", "c:header"]
    )
    assert list(labels) == [f"E{i + 1}" for i in range(24)]
    assert [e["id"] for e in labels.values()] == expected


SPAN = "".join(f"{i:04d}" for i in range(500))  # 2000 distinct-position characters


@pytest.mark.parametrize(
    ("text", "position", "expected"),
    [
        ("short text", 5, "short text"),
        ("short text", None, "short text"),
        (SPAN[:500], 499, SPAN[:500]),
        (SPAN, None, SPAN[:500]),
        (SPAN, 1000, SPAN[750:1250]),
        (SPAN, 100, SPAN[0:500]),
        (SPAN, 0, SPAN[0:500]),
        (SPAN, 1990, SPAN[1500:2000]),
        (SPAN, 5000, SPAN[1500:2000]),
    ],
    ids=[
        "short",
        "short_none",
        "exactly_500",
        "none_takes_head",
        "centred",
        "clamped_start",
        "position_zero",
        "clamped_end",
        "past_end",
    ],
)
def test_window(text, position, expected):
    """window returns at most 500 characters centred on the position and clamped to the text."""
    assert ev.window(text, position) == expected
    assert len(ev.window(text, position)) <= 500
