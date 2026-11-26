"""Template answers for sql-only and anomaly-only routes, checked through the output guard."""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from orchestrator import answer, evidence, guard_out, messages
from orchestrator.state import Evidence
from orchestrator.tests.conftest import LATE_ROWS, TESLA_HITS, evidence_item
from rdl_engine.api import AnomalyHit

QUESTION = "Show the vendor payment records for the companies"
RANGE = {"start_date": "2023-01-01", "end_date": "2023-12-31"}
LEAD = "Highest stored anomaly scores in the synthetic ERP data."


def _ev(text: str, id_: str = "row:1", source: str = "rag") -> Evidence:
    return evidence_item(id_, text, source)  # type: ignore[return-value]


def _labels(items: Sequence[Evidence]) -> dict[str, Evidence]:
    return evidence.label(items)


def _hit(n: int) -> AnomalyHit:
    return AnomalyHit(
        transaction_id=str(91000 + n),
        ticker="TSLA",
        vendor_id=400 + n,
        vendor_name=f"Vendor {n}",
        amount=1000.0 + n,
        invoice_date=date(2023, 11, 1 + n),
        score=0.9 - n / 100,
        reasons=["Paid on a weekend"],
        model_version="gnn-v1",
    )


def _vendor_row(i: int, name: str | None = None) -> dict[str, object]:
    return {
        "vendor_id": 17 + i,
        "vendor_name": name or f"Vendor {i}",
        "category": "Logistics",
        "country": "US",
        "txn_count": 4 + i,
        "total_amount": Decimal("48210.75"),
        "avg_days_to_pay": Decimal("21.50"),
        "last_paid_on": date(2023, 12, 20),
    }


# --- format ------------------------------------------------------------------------


def test_sentence_is_text_without_one_trailing_dot_then_label():
    """Dropping every dot or keeping the original dot gives a different sentence."""
    labels = {"E1": _ev("Row one.."), "E2": _ev("Row two"), "E3": _ev("Row three.")}
    out = answer.template(labels)
    assert out["outcome"] == "answered"
    assert out["answer"] == "Row one. [E1]. Row two [E2]. Row three [E3]."


def test_sentences_are_joined_with_single_space_in_label_order():
    """Joining with newlines or reordering labels changes the answer text."""
    labels = _labels([_ev("a"), _ev("b"), _ev("c")])
    assert answer.template(labels)["answer"] == "a [E1]. b [E2]. c [E3]."


def test_header_always_written_and_rows_capped_at_five():
    """Counting the header toward the cap would drop a fifth row."""
    items = [_ev("Scope: 8 rows", "q:all:header"), *[_ev(f"row {i}", f"r:{i}") for i in range(8)]]
    text = answer.template(_labels(items))["answer"]
    assert text.startswith("Scope: 8 rows [E1].")
    assert "[E6]" in text
    assert "[E7]" not in text and "[E9]" not in text


def test_header_after_the_cap_is_still_written():
    """A header reached after five rows must not be skipped like a row."""
    items = [_ev(f"row {i}", f"r:{i}") for i in range(6)] + [_ev("late header", "q:header")]
    text = answer.template(_labels(items))["answer"]
    assert "late header [E7]." in text and "[E6]" not in text


def test_empty_item_is_written():
    """An empty-result item must be quoted so the answer says nothing was found."""
    labels = _labels([_ev("No rows for the query", "q:all:empty")])
    assert answer.template(labels)["answer"] == "No rows for the query [E1]."


def test_exactly_five_rows_do_not_add_the_chart_sentence():
    """Appending the chart note without skipped items claims rows that do not exist."""
    labels = _labels([_ev(f"row {i}", f"r:{i}") for i in range(5)])
    assert answer.REST_IN_CHART not in answer.template(labels)["answer"]


def test_six_rows_write_five_and_append_chart_sentence():
    """A cap of six, or no note, fails here."""
    labels = _labels([_ev(f"row {i}", f"r:{i}") for i in range(6)])
    text = answer.template(labels)["answer"]
    assert "[E5]" in text and "[E6]" not in text
    assert text.endswith(" " + answer.REST_IN_CHART)


def test_header_and_empty_items_alone_add_no_chart_sentence():
    """Header and empty items are never skipped, so they never set the flag."""
    labels = _labels([_ev("h", "a:header"), _ev("e", "b:empty")])
    assert answer.REST_IN_CHART not in answer.template(labels)["answer"]


def test_constants_match_the_spec():
    """Changing the cap or the note wording is a visible contract change."""
    assert answer.TEMPLATE_MAX_ITEMS == 5
    assert answer.REST_IN_CHART == "The rest are in the chart."


def test_sql_items_get_sql_lead_without_digit_or_citation():
    """A missing SQL lead, or the SQL lead before the anomaly hits, fails."""
    labels = _labels([_ev("Scope: 2 rows", "q:all:header", "sql"), _ev("row", "r:1", "sql")])
    text = answer.template(labels)["answer"]
    assert text.startswith(answer.SQL_LEAD + " Scope: 2 rows [E1].")
    both = _labels([*labels.values(), *evidence.anomaly_evidence(TESLA_HITS, "TSLA", (None, None))])
    both_text = answer.template(both)["answer"]
    assert both_text.startswith(f"{LEAD} Transaction 90211")
    assert both_text.index(answer.SQL_LEAD) > both_text.index("Transaction 90211")
    assert answer.SQL_LEAD not in answer.template(_labels([_ev("x")]))["answer"]


def test_anomaly_hits_get_lead_sentence_first_without_digit_or_citation():
    """A missing, repeated or cited lead differs from the spec sentence."""
    labels = _labels(evidence.anomaly_evidence(TESLA_HITS, "TSLA", (None, None)))
    text = answer.template(labels)["answer"]
    assert text.startswith(LEAD + " Transaction 90211")
    assert text.count(LEAD) == 1


def test_anomaly_lead_with_seven_hits_caps_items_at_five():
    """Seven hits: lead, five sentences, then the chart note."""
    labels = _labels(evidence.anomaly_evidence([_hit(n) for n in range(7)], "TSLA", (None, None)))
    text = answer.template(labels)["answer"]
    assert text.startswith(LEAD) and "[E5]" in text and "[E6]" not in text
    assert text.endswith(answer.REST_IN_CHART)


def test_empty_anomaly_item_gets_no_lead_sentence():
    """The lead claims scores exist, so it must not precede an empty item."""
    labels = _labels(evidence.anomaly_evidence([], "TSLA", ("2023-01-01", "2023-12-31")))
    text = answer.template(labels)["answer"]
    assert LEAD not in text
    assert text.endswith(" [E1].")


def test_sql_labels_get_no_lead_sentence():
    """A lead for sql-only evidence would mention anomaly scores that were not used."""
    labels = _labels(evidence.sql_evidence("late_payments", "AAPL", RANGE, LATE_ROWS))
    assert LEAD not in answer.template(labels)["answer"]


def test_template_does_not_modify_labels():
    """Mutating the caller's evidence breaks the citation text."""
    labels = _labels([_ev("row.")])
    before = {k: dict(v) for k, v in labels.items()}
    answer.template(labels)
    assert {k: dict(v) for k, v in labels.items()} == before


# --- every template passes the output guard -----------------------------------------


def _txn_rows() -> list[dict[str, object]]:
    return [
        {
            "txn_id": 5000 + i,
            "ticker": "AAPL",
            "invoice_number": f"INV-2023-{i:04d}",
            "invoice_date": date(2023, 3, i + 1),
            "due_date": date(2023, 4, i + 1),
            "paid_on": date(2023, 4, i + 3) if i % 2 else None,
            "amount": Decimal("12500.25") + i,
            "vendor_id": 17 + i,
            "vendor_name": f"Northwind {i}",
            "payment_method": "wire",
        }
        for i in range(8)
    ]


def _overview_rows() -> list[dict[str, object]]:
    return [
        {
            "ticker": "AAPL",
            "company_name": "Apple Inc.",
            "sector": "Technology",
            "size_tier": "large",
            "vendor_count": 120,
            "txn_count": 4521,
            "total_amount": Decimal("98765432.10"),
            "unpaid_count": 37,
            "first_invoice_date": date(2021, 1, 4),
            "last_invoice_date": date(2023, 12, 29),
        }
    ]


def _summary_rows() -> list[dict[str, object]]:
    return [
        {
            "model_version": "gnn-v1",
            "scored_count": 4521,
            "flagged_count": 88,
            "max_score": 0.981,
            "avg_score": 0.1234567,
            "data_snapshot": 1732490694,
            "last_scored_at": datetime(2024, 1, 16, 23, 24, 54, 945593, tzinfo=UTC),
        }
    ]


def _three_tickers() -> list[Evidence]:
    items: list[Evidence] = []
    for ticker in ("AAPL", "MSFT", "TSLA"):
        rows = [{**_vendor_row(i), "ticker": ticker} for i in range(20)]
        items += evidence.sql_evidence("vendor_payments", ticker, RANGE, rows)
    return items


def _sql(name: str, rows: list[dict[str, object]]) -> list[Evidence]:
    params = {**RANGE, "min_days_late": 15, "min_score": 0.8}
    return evidence.sql_evidence(name, "AAPL", params, rows)


GUARD_CASES = {
    "company_overview": lambda: _sql("company_overview", _overview_rows()),
    "vendor_payments": lambda: _sql("vendor_payments", [_vendor_row(i) for i in range(7)]),
    "late_payments": lambda: _sql("late_payments", LATE_ROWS),
    "top_transactions": lambda: _sql("top_transactions", _txn_rows()),
    "anomaly_summary": lambda: _sql("anomaly_summary", _summary_rows()),
    "company_overview_empty": lambda: _sql("company_overview", []),
    "vendor_payments_empty": lambda: _sql("vendor_payments", []),
    "late_payments_empty": lambda: _sql("late_payments", []),
    "top_transactions_empty": lambda: _sql("top_transactions", []),
    "anomaly_summary_empty": lambda: _sql("anomaly_summary", []),
    "anomaly_hits": lambda: evidence.anomaly_evidence(
        TESLA_HITS, "TSLA", ("2023-01-01", "2023-12-31")
    ),
    "anomaly_no_hits": lambda: evidence.anomaly_evidence([], "TSLA", ("2023-01-01", "2023-12-31")),
    "three_tickers_21_items_each": _three_tickers,
    "vendor_name_with_co_dot": lambda: _sql(
        "vendor_payments", [_vendor_row(1, "Acme Holdings Co.")]
    ),
}


@pytest.mark.parametrize("case", sorted(GUARD_CASES))
def test_template_passes_output_guard_answered_and_cited(case: str):
    """A template with an unsupported figure, a split sentence or no citation is pruned."""
    labels: Mapping[str, Evidence] = _labels(GUARD_CASES[case]())
    result = guard_out.check(answer.template(labels), labels, QUESTION)
    assert result["outcome"] == "answered"
    assert result["warnings"] == []
    assert result["answer"] != messages.NOT_FOUND
    assert len(result["citations"]) >= 1
    assert _cited_ids(result) == _quoted_ids(labels)


def _quoted_ids(labels: Mapping[str, Evidence]) -> list[str]:
    """Ids the template quotes: every scope item and the first TEMPLATE_MAX_ITEMS others."""
    others = [i["id"] for i in labels.values() if not evidence.is_scope_item(i["id"])]
    kept = set(others[: answer.TEMPLATE_MAX_ITEMS])
    return [i["id"] for i in labels.values() if evidence.is_scope_item(i["id"]) or i["id"] in kept]


def _cited_ids(result) -> list[str]:
    return [c["id"] for c in result["citations"]]


# --- templates over the column types the database driver returns -------------------

D = Decimal
SCORED = datetime(2026, 11, 24, 23, 24, 54, 945593, tzinfo=UTC)
BASELINES: dict[str, dict[str, object]] = {
    "company_overview": _overview_rows()[0],
    "vendor_payments": _vendor_row(0),
    "late_payments": dict(LATE_ROWS[0]),
    "top_transactions": _txn_rows()[1],
    "anomaly_summary": _summary_rows()[0],
}
SWEEP_VALUES = {
    "dec_large": D("98765432.10"),
    "dec_negative": D("-0.50"),
    "dec_numeric_14_2_max": D("999999999999.99"),
    "date": date(2023, 12, 29),
    "dt_utc_micro": SCORED,
    "dt_minus8": datetime(2026, 11, 24, 23, 24, 54, tzinfo=timezone(timedelta(hours=-8))),
    "dt_naive": datetime(2026, 11, 24, 23, 24, 54),
    "int_max": 2**63 - 1,
    "int_min": -(2**63),
    "none": None,
    "float_long": 0.1234567890123456,
    "float_tiny": 1.5e-05,
    "invoice_code": "INV-2023-03-15-01",
}


def _sweep_cases():
    for name, base in BASELINES.items():
        for column in base:
            for key, value in SWEEP_VALUES.items():
                yield pytest.param(name, {**base, column: value}, id=f"{name}-{column}-{key}")


@pytest.mark.parametrize("name,row", list(_sweep_cases()))
def test_template_passes_output_guard_for_driver_typed_values(name: str, row):
    """Any value a driver column can hold is quoted verbatim, so the guard keeps every sentence."""
    labels = _labels(_sql(name, [row]))
    result = guard_out.check(answer.template(labels), labels, QUESTION)
    assert result["outcome"] == "answered"
    assert result["warnings"] == []
    assert _cited_ids(result) == _quoted_ids(labels)


def _hit_with(**changes) -> AnomalyHit:
    return _hit(1).model_copy(update=changes)


HIT_CASES = {
    "amount_cent": {"amount": 0.01},
    "amount_1e15": {"amount": 1e15},
    "amount_beyond_2_53": {"amount": float(2**53 + 1)},
    "score_zero": {"score": 0.0},
    "score_one": {"score": 1.0},
    "vendor_id_max": {"vendor_id": 2**63 - 1},
    "transaction_id_max": {"transaction_id": "9223372036854775807"},
    "invoice_date_jan_1": {"invoice_date": date(2021, 1, 1)},
    "no_reasons": {"reasons": []},
    "ratio_reason": {"reasons": ["Amount 3.5x the vendor median"]},
}


@pytest.mark.parametrize("changes", HIT_CASES.values(), ids=list(HIT_CASES))
def test_anomaly_template_passes_output_guard_for_edge_hit_values(changes):
    """Edge amounts, scores, ids and reasons of a stored hit survive the output guard."""
    labels = _labels(
        evidence.anomaly_evidence([_hit_with(**changes)], "TSLA", ("2023-01-01", "2023-12-31"))
    )
    result = guard_out.check(answer.template(labels), labels, QUESTION)
    assert result["outcome"] == "answered"
    assert result["warnings"] == []
    assert _cited_ids(result) == _quoted_ids(labels)


# --- sql and anomaly evidence together: anomaly section first ------------------------

TOP_PARAMS = {"start_date": None, "end_date": None, "limit": 5}
HIT_COUNT = 7
ROW_COUNT = 5


def _both(hit_count: int, row_count: int) -> dict[str, Evidence]:
    """SQL evidence first, then anomaly evidence, as the graph builds them."""
    rows = _txn_rows()[:row_count]
    sql_items = evidence.sql_evidence("top_transactions", "GOOGL", TOP_PARAMS, rows)
    hits = [_hit(n).model_copy(update={"ticker": "GOOGL"}) for n in range(1, hit_count + 1)]
    return _labels([*sql_items, *evidence.anomaly_evidence(hits, "GOOGL", (None, None))])


def _sentence(item: Evidence) -> str:
    return item["text"].rstrip(".")


def _quoted(labels: Mapping[str, Evidence], text: str) -> list[str]:
    """Ids of the items whose sentence is in the answer, in the order written."""
    found = [(text.index(_sentence(i)), i["id"]) for i in labels.values() if _sentence(i) in text]
    return [id_ for _, id_ in sorted(found)]


def _split(labels: Mapping[str, Evidence], hit_count: int, row_count: int):
    ids = [i["id"] for i in labels.values()]
    return ids[-hit_count:], ids[0], ids[1 : 1 + row_count]


def test_anomaly_section_comes_first_then_sql_section():
    """Catches SQL written first, hits sharing the SQL row budget, or hits 6-7 quoted."""
    labels = _both(HIT_COUNT, ROW_COUNT)
    text = answer.template(labels)["answer"]
    hit_ids, header, rows = _split(labels, HIT_COUNT, ROW_COUNT)
    assert text.startswith(answer.ANOMALY_LEAD)
    assert _quoted(labels, text) == [*hit_ids[:5], header, *rows]
    assert text.index(answer.SQL_LEAD) > text.index(
        _sentence(labels[_label_of(labels, hit_ids[4])])
    )
    assert text.index(answer.SQL_LEAD) < text.index(_sentence(labels[_label_of(labels, header)]))
    assert answer.REST_IN_CHART not in text


def test_both_sections_pass_output_guard_with_citations_in_section_order():
    """Catches citations numbered in label order (SQL first) instead of the written order."""
    labels = _both(HIT_COUNT, ROW_COUNT)
    result = guard_out.check(answer.template(labels), labels, QUESTION)
    hit_ids, header, rows = _split(labels, HIT_COUNT, ROW_COUNT)
    assert result["outcome"] == "answered"
    assert result["warnings"] == []
    assert _cited_ids(result) == [*hit_ids[:5], header, *rows]


def test_rest_in_chart_not_written_when_chart_shows_the_short_sql_section():
    """Catches a note triggered by unquoted hits when the chart shows the 3 SQL rows."""
    text = answer.template(_both(HIT_COUNT, 3))["answer"]
    assert answer.REST_IN_CHART not in text


def test_rest_in_chart_written_when_sql_rows_are_left_out():
    """Catches no note when 7 SQL rows are in the chart and only 5 are quoted."""
    labels = _both(2, 7)
    text = answer.template(labels)["answer"]
    hit_ids, header, rows = _split(labels, 2, 7)
    assert text.endswith(" " + answer.REST_IN_CHART)
    assert _quoted(labels, text) == [*hit_ids, header, *rows[:5]]


def _label_of(labels: Mapping[str, Evidence], id_: str) -> str:
    return next(k for k, v in labels.items() if v["id"] == id_)


# --- top-score tie line ----------------------------------------------------------------

TIES = evidence.Ties(count=9, score=0.9, exact=True)
TIE_SENTENCE = "9 transactions of TSLA share the top anomaly score 0.9; showing 7 by transaction id"


def _tie_labels() -> dict[str, Evidence]:
    hits = [_hit(n) for n in range(7)]
    return _labels(evidence.anomaly_evidence(hits, "TSLA", (None, None), TIES))


def test_template_quotes_the_tie_line_and_five_hits():
    """Fails if the tie line is skipped, or uses one of the five hit slots."""
    labels = _tie_labels()
    text = answer.template(labels)["answer"]
    assert text.startswith(f"{LEAD} {TIE_SENTENCE} [E1]. Transaction 91000")
    assert "[E6]" in text and "[E7]" not in text


def test_tie_line_is_not_a_hit():
    """Fails if the header item counts as a hit, which would let it satisfy the hit check."""
    hit_ids = [item["id"] for _, item in answer._hits(_tie_labels())]
    assert "anomaly:TSLA:header" not in hit_ids
    assert len(hit_ids) == 7


def test_appended_section_quotes_the_tie_line_but_not_an_empty_item():
    """Fails if the section appended after a draft leaves out the tie line or quotes empties."""
    labels = _tie_labels()
    draft = {"outcome": "answered", "answer": "Tesla lists risks [E1]."}
    text = answer._with_section(draft, labels)["answer"]
    assert TIE_SENTENCE in text
    empty = _labels(evidence.anomaly_evidence([], "TSLA", (None, None)))
    assert "No stored" not in answer._with_section(draft, empty)["answer"]
