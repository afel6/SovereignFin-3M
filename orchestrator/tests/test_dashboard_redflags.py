"""Red-flags shape: event-month heatmap, model windows, top flags per reason kind, Exhibit A."""

import datetime
import json
from decimal import Decimal

import pytest

import rdl_engine.data
import rdl_engine.features
from orchestrator.dashboard import __main__ as dash_main
from orchestrator.dashboard import shapes

KINDS = (
    "amount_spike",
    "duplicate_invoice",
    "weekend_payment",
    "new_vendor_large",
    "split_payment",
)
NO_FLAG_KIND = "new_vendor_large"
WINDOW_PREFIX = {"train": "train", "val": "validation", "test": "test"}
SPLIT_REASON = (
    "2 other invoices from this vendor within 3 days just under the {} approval threshold"
)
COMPANY = {"ticker": "AAPL", "company_name": "Apple Inc."}
VENDOR = {"vendor_id": 982, "vendor_name": "Ünï Vendor"}
EXHIBIT_KEYS = (
    "txn_id",
    "invoice_number",
    "invoice_date",
    "paid_on",
    "amount",
    "score",
    "flagged",
    "reason_kinds",
)


def exhibit_row(txn_id, day, score, reasons, kinds, *, paid=None, anchor=False):
    """One dash_exhibit row with psycopg-style values."""
    return {
        "is_anchor": anchor,
        **COMPANY,
        **VENDOR,
        "txn_id": txn_id,
        "invoice_number": f"INV-{txn_id}",
        "invoice_date": datetime.date(2023, 10, day),
        "paid_on": None if paid is None else datetime.date(2023, 10, paid),
        "amount": Decimal("9400.50"),
        "score": score,
        "flagged": score is not None and score >= 0.5,
        "reasons": reasons,
        "reason_kinds": kinds,
    }


def exhibit_rows(anchor_reasons=None, anchor_kinds=None):
    """The anchor's cluster in query order: unscored first (highest id), anchor third."""
    split = SPLIT_REASON.format("10,000")
    return [
        exhibit_row(50, 3, None, None, []),
        exhibit_row(40, 4, 0.91, [split], ["split_payment"], paid=9),
        exhibit_row(
            41,
            5,
            0.97,
            anchor_reasons or ["Paid on a weekend", split],
            anchor_kinds or ["weekend_payment", "split_payment"],
            paid=10,
            anchor=True,
        ),
        exhibit_row(42, 7, 0.12, [], []),
    ]


WINDOW_ROWS = [
    {
        "window": "train",
        "start": None,
        "end": datetime.date(2023, 6, 30),
        "invoices": 9,
        "flagged": 4,
    },
    {
        "window": "validation",
        "start": datetime.date(2023, 7, 1),
        "end": datetime.date(2023, 9, 30),
        "invoices": 5,
        "flagged": 2,
    },
    {
        "window": "test",
        "start": datetime.date(2023, 10, 1),
        "end": datetime.date(2023, 12, 31),
        "invoices": 3,
        "flagged": 1,
    },
]
OUTSIDE_ROW = {"window": None, "start": None, "end": None, "invoices": 1234, "flagged": 3}


def flag_row(kind):
    """One dash_top_flags row; the kind it was asked for is among its reason kinds."""
    return {
        "txn_id": 7,
        "ticker": "AAPL",
        "invoice_date": datetime.date(2023, 10, 2),
        "amount": Decimal("10.50"),
        "score": 0.99975,
        "reasons": ["Paid on a weekend"],
        "reason_kinds": [kind or "weekend_payment"],
        "total_rows": 9,
    }


def redflag_rows(name, params):
    """Fake run_named rows for the red-flags queries; other queries get one generic row."""
    if name == "dash_exhibit":
        return exhibit_rows()
    if name == "dash_flag_windows":
        return WINDOW_ROWS
    if name == "dash_top_flags":
        kind = params.get("kind")
        return [] if kind == NO_FLAG_KIND else [flag_row(kind)]
    return [{"name": name, "month": datetime.date(2023, 1, 1)}]


def json_row(row):
    """A fake row as the shape gives it: dates as text, Decimal as number."""
    out = {}
    for key, value in row.items():
        if isinstance(value, datetime.date):
            value = value.isoformat()
        elif isinstance(value, Decimal):
            value = float(value)
        out[key] = value
    return out


def bound_windows(windows):
    """The six dash_flag_windows bounds of a training split, as the runner is given them."""
    return {
        f"{WINDOW_PREFIX[w.name]}_{edge}": day
        for w in windows
        for edge, day in (("start", w.start), ("end", w.end))
    }


def held_out(windows):
    """The training split's test window."""
    return next(w for w in windows if w.name == "test")


def calls_to(fakes, query):
    return [args[1] for name, args, _ in fakes.calls if name == "run_named" and args[0] == query]


@pytest.fixture
def red(fake_engines):
    """Fake run_named answering redflag_rows."""
    fake_engines.returns["run_named"] = redflag_rows
    return fake_engines


def test_redflags_keys_with_an_exhibit(red):
    """Fails if a panel is missing, or exhibit_note is sent although an exhibit exists."""
    shape = shapes.build_shape("redflags")
    assert set(shape) == {"heatmap", "top_flags", "reasons", "windows", "top_by_kind", "exhibit"}


def test_heatmap_states_event_months(red):
    """Fails if the heatmap panel lacks month_basis 'event' or changes its query or params."""
    assert shapes.build_shape("redflags")["heatmap"] == {
        "query": "dash_flag_heatmap",
        "params": {"min_score": 0.5},
        "rows": [{"name": "dash_flag_heatmap", "month": "2023-01-01"}],
        "month_basis": "event",
    }


def test_top_flags_and_reasons_unchanged(red):
    """Fails if top_flags gains a kind param or a key, the limit of 100 or a fixed bind changes."""
    shape = shapes.build_shape("redflags")
    assert shape["top_flags"] == {
        "query": "dash_top_flags",
        "params": {"limit": 100, "ticker": None, "min_score": 0.5},
        "rows": [json_row(flag_row(None))],
    }
    assert {"limit": 100, "ticker": None} in calls_to(red, "dash_top_flags")
    assert shape["reasons"] == {
        "query": "dash_flag_reasons",
        "params": {"min_score": 0.5},
        "rows": [{"name": "dash_flag_reasons", "month": "2023-01-01"}],
    }


def test_top_by_kind_has_a_top_25_panel_per_kind(red):
    """Fails if a kind is missing or extra, the limit is not 25, or a ticker filter is set."""
    by_kind = shapes.build_shape("redflags")["top_by_kind"]
    assert set(by_kind) == set(KINDS)
    for kind in KINDS:
        params = {"limit": 25, "ticker": None, "kind": kind}
        assert params in calls_to(red, "dash_top_flags")
        rows = [] if kind == NO_FLAG_KIND else [json_row(flag_row(kind))]
        shown = {**params, "min_score": 0.5}
        assert by_kind[kind] == {"query": "dash_top_flags", "params": shown, "rows": rows}


def test_kind_with_no_flags_is_an_empty_panel(red):
    """Fails if a kind without flagged invoices is dropped instead of kept with no rows."""
    panel = shapes.build_shape("redflags")["top_by_kind"][NO_FLAG_KIND]
    assert panel["rows"] == []


def test_windows_are_bound_from_the_training_split(red):
    """Fails if the bounds are not the GBDT split's windows or are echoed as non-JSON values."""
    windows = shapes.build_shape("redflags")["windows"]
    bound = bound_windows(rdl_engine.data.WINDOWS)
    assert calls_to(red, "dash_flag_windows") == [bound]
    dates = {k: None if v is None else v.isoformat() for k, v in bound.items()}
    assert windows["params"] == {**dates, "min_score": 0.5}
    assert windows["query"] == "dash_flag_windows"


def test_windows_and_exhibit_follow_a_changed_split(red, monkeypatch):
    """Fails if any window bound is a copied date instead of read from rdl_engine.data.WINDOWS."""
    Window = rdl_engine.data.Window
    moved = (
        Window("train", None, datetime.date(2022, 1, 31)),
        Window("val", datetime.date(2022, 2, 1), datetime.date(2022, 2, 28)),
        Window("test", datetime.date(2022, 3, 1), datetime.date(2022, 3, 31)),
    )
    monkeypatch.setattr(rdl_engine.data, "WINDOWS", moved)
    shapes.build_shape("redflags")
    assert calls_to(red, "dash_flag_windows") == [bound_windows(moved)]
    test = held_out(moved)
    assert [(p["test_start"], p["test_end"]) for p in calls_to(red, "dash_exhibit")] == [
        (test.start, test.end)
    ]


def test_windows_rows_in_order_without_a_remainder(red):
    """Fails if a window row is reordered, changed or a note is sent with nothing outside."""
    windows = shapes.build_shape("redflags")["windows"]
    assert windows["rows"] == [json_row(row) for row in WINDOW_ROWS]
    assert [row["window"] for row in windows["rows"]] == ["train", "validation", "test"]
    assert "note" not in windows
    assert "outside" not in windows


def test_scored_invoices_outside_every_window_are_stated(fake_engines):
    """Fails if invoices in no window are dropped silently or left among the window rows."""

    def with_remainder(name, params):
        if name == "dash_flag_windows":
            return [*WINDOW_ROWS, OUTSIDE_ROW]
        return redflag_rows(name, params)

    fake_engines.returns["run_named"] = with_remainder
    windows = shapes.build_shape("redflags")["windows"]
    assert windows["rows"] == [json_row(row) for row in WINDOW_ROWS]
    assert windows["outside"] == {"invoices": 1234, "flagged": 3}
    assert windows["note"] == shapes.WINDOWS_OUTSIDE_NOTE.format(invoices=1234, flagged=3)
    assert "1,234" in windows["note"]
    assert "\n" not in windows["note"]


def test_exhibit_fields(red):
    """Fails if the anchor is taken from the first row, a field is missing or rows keep reasons."""
    exhibit = shapes.build_shape("redflags")["exhibit"]
    rows = exhibit_rows()
    assert {k: v for k, v in exhibit.items() if k != "rule"} == {
        "anchor_txn_id": 41,
        "company": {"ticker": "AAPL", "name": "Apple Inc."},
        "vendor": {"vendor_id": 982, "vendor_name": "Ünï Vendor"},
        "window_days": 3,
        "threshold": 10000,
        "rows": [{key: json_row(row)[key] for key in EXHIBIT_KEYS} for row in rows],
        "source": "dash_exhibit",
    }
    assert [list(row) for row in exhibit["rows"]] == [list(EXHIBIT_KEYS)] * len(rows)
    assert exhibit["rows"][0]["score"] is None
    assert exhibit["rows"][0]["flagged"] is False


def test_exhibit_rule_is_one_plain_line_naming_the_test_window(red):
    """Fails if the selection rule is missing, spans lines or does not state its window."""
    rule = shapes.build_shape("redflags")["exhibit"]["rule"]
    test = held_out(rdl_engine.data.WINDOWS)
    assert isinstance(rule, str)
    assert "\n" not in rule
    assert test.start.isoformat() in rule
    assert test.end.isoformat() in rule
    assert "3 days" in rule


def test_exhibit_query_uses_the_test_window_and_the_split_rule_days(red):
    """Fails if the exhibit is bound to another window or to a window_days other than 3."""
    shapes.build_shape("redflags")
    test = held_out(rdl_engine.data.WINDOWS)
    days = rdl_engine.features.SPLIT_WINDOW_DAYS
    assert days == 3
    expected = {"test_start": test.start, "test_end": test.end, "window_days": days}
    assert calls_to(red, "dash_exhibit") == [expected]


@pytest.mark.parametrize(
    ("reasons", "kinds", "threshold"),
    [
        ([SPLIT_REASON.format("12,500")], ["split_payment"], 12500),
        ([None, SPLIT_REASON.format("750")], [None, "split_payment"], 750),
        (
            ["Paid on a weekend", SPLIT_REASON.format("1,000,000")],
            ["weekend_payment", "split_payment"],
            1000000,
        ),
        (["Something under the 5,000 approval threshold"], ["split_payment"], None),
        ([SPLIT_REASON.format("5,000")], ["Other text"], None),
    ],
)
def test_threshold_is_the_number_in_the_split_reason(fake_engines, reasons, kinds, threshold):
    """Fails if the threshold is a constant, read from another kind's reason or crashes on None."""

    def rows(name, params):
        if name == "dash_exhibit":
            return exhibit_rows(anchor_reasons=reasons, anchor_kinds=kinds)
        return redflag_rows(name, params)

    fake_engines.returns["run_named"] = rows
    assert shapes.build_shape("redflags")["exhibit"]["threshold"] == threshold


def test_no_anchor_gives_a_null_exhibit_and_a_note(fake_engines):
    """Fails if a missing anchor raises, sends an empty object, or has no one-line note."""

    def no_anchor(name, params):
        return [] if name == "dash_exhibit" else redflag_rows(name, params)

    fake_engines.returns["run_named"] = no_anchor
    shape = shapes.build_shape("redflags")
    test = held_out(rdl_engine.data.WINDOWS)
    assert shape["exhibit"] is None
    note = shape["exhibit_note"]
    assert isinstance(note, str) and note
    assert "\n" not in note
    assert test.start.isoformat() in note


def test_redflags_shape_renders_as_json(red):
    """Fails if a new field holds a value the snapshot or the route cannot write as JSON."""
    shape = shapes.build_shape("redflags")
    assert json.loads(dash_main.render(shape)) == json.loads(json.dumps(shape, allow_nan=False))
