"""Integration tests of the red-flag queries: model windows, the exhibit and top flags per kind.

The `seeded` fixture writes dash_seed's scores, then gives a few invoices a role around the
exhibit (the anchor, a tied split flag, two decoys, an unflagged and an unscored neighbour).
Expected values come from the same scores, held in Python; the model windows come from
rdl_engine.data.WINDOWS, the split the GBDT training uses.
"""

import time
from datetime import timedelta

import psycopg
import pytest

from database.tests.dash_seed import (
    FLAG_SCORE,
    INTU,
    LATEST,
    MAX_LIMIT,
    OLDER,
    QUERY_LIMIT_SECONDS,
    RAW_REASON,
    REASON_SETS,
    SCORE_MODULUS,
    SPLIT_REASON,
    WEEKEND_REASON,
    delete_scores,
    group_by,
    kinds_of,
    run_query,
    seed_scores,
)
from rdl_engine.data import WINDOWS

pytestmark = pytest.mark.integration

LABELS = {"train": "train", "val": "validation", "test": "test"}
TEST = next(w for w in WINDOWS if w.name == "test")
WINDOW_DAYS = 3
TOP_BY_KIND = 25
STORED_KINDS = (
    "amount_spike",
    "duplicate_invoice",
    "weekend_payment",
    "new_vendor_large",
    "split_payment",
)
TOP_SCORE, LOW_SCORE = 1.0, 0.1
SCORE_TOLERANCE = 1e-6
WINDOW_COLUMNS = "window start end invoices flagged".split()
EXHIBIT_COLUMNS = (
    "is_anchor ticker company_name vendor_id vendor_name txn_id invoice_number invoice_date "
    "paid_on amount score flagged reasons reason_kinds"
).split()
FACT_KEYS = EXHIBIT_COLUMNS[1:10]
UPDATE_LATEST = (
    "UPDATE anomaly_scores SET score = %s, reasons = %s WHERE txn_id = %s AND model_version = %s"
)
DELETE_ONE = "DELETE FROM anomaly_scores WHERE txn_id = %s AND model_version = %s"
UPSERT_OLDER = (
    "INSERT INTO anomaly_scores (txn_id, model_version, score, reasons, data_snapshot, scored_at) "
    "VALUES (%s, %s, %s, %s, 1, now() - interval '1 day') ON CONFLICT (txn_id, model_version) "
    "DO UPDATE SET score = EXCLUDED.score, reasons = EXCLUDED.reasons"
)


def _bounds(windows=WINDOWS):
    out = {}
    for w in windows:
        out[f"{LABELS[w.name]}_start"] = w.start
        out[f"{LABELS[w.name]}_end"] = w.end
    return out


def _in(day, start, end):
    return (start is None or day >= start) and day <= end


def _in_test(fact):
    return _in(fact["event_date"], TEST.start, TEST.end)


def _by_txn(row):
    return row["txn_id"]


def _only(rows, pick):
    rows = list(rows)
    assert rows, "the generated data holds no invoice for this exhibit role"
    return pick(rows, key=_by_txn)


def _cluster_of(facts):
    groups = group_by(facts, lambda r: (r["ticker"], r["vendor_id"]))

    def cluster(anchor, days=WINDOW_DAYS):
        rows = groups[(anchor["ticker"], anchor["vendor_id"])]
        near = [r for r in rows if abs((r["invoice_date"] - anchor["invoice_date"]).days) <= days]
        return sorted(near, key=lambda r: (r["invoice_date"], r["txn_id"]))

    return cluster


def _pick_roles(facts):
    """Invoices for each exhibit role; the anchor is paid in the test window, invoiced before it."""
    cluster = _cluster_of(facts)
    candidates = (
        r for r in facts if r["invoice_date"] < TEST.start and _in_test(r) and len(cluster(r)) >= 3
    )
    anchor = _only(candidates, max)
    members = {r["txn_id"] for r in cluster(anchor)}
    others = [r for r in facts if r["txn_id"] not in members]
    lower = [r for r in others if r["txn_id"] < anchor["txn_id"]]
    later = (
        r
        for r in others
        if r["txn_id"] > anchor["txn_id"] and r["invoice_date"] >= TEST.start and _in_test(r)
    )
    neighbours = [r for r in cluster(anchor) if r["txn_id"] != anchor["txn_id"]]
    return {
        "anchor": anchor,
        "tie": _only(later, min),
        "outside": _only((r for r in lower if r["event_date"] < TEST.start), max),
        "other_kind": _only((r for r in lower if _in_test(r)), max),
        "unflagged": neighbours[0],
        "unscored": neighbours[1],
        "cluster": cluster,
    }


def _role_scores(facts, roles):
    """The latest version's (score, reasons) per invoice after the roles; unscored is absent."""
    scores = {
        r["txn_id"]: (r["h"] / SCORE_MODULUS, REASON_SETS[r["txn_id"] % len(REASON_SETS)])
        for r in facts
    }
    for role in ("anchor", "tie", "outside"):
        scores[roles[role]["txn_id"]] = (TOP_SCORE, [SPLIT_REASON])
    scores[roles["other_kind"]["txn_id"]] = (TOP_SCORE, [WEEKEND_REASON])
    scores[roles["unflagged"]["txn_id"]] = (LOW_SCORE, [SPLIT_REASON])
    del scores[roles["unscored"]["txn_id"]]
    return scores


def _apply_roles(conn, roles, scores):
    for role in ("anchor", "tie", "outside", "other_kind", "unflagged"):
        txn_id = roles[role]["txn_id"]
        score, reasons = scores[txn_id]
        conn.execute(UPDATE_LATEST, (score, reasons, txn_id, LATEST))
    unscored = roles["unscored"]["txn_id"]
    conn.execute(DELETE_ONE, (unscored, LATEST))
    conn.execute(UPSERT_OLDER, (unscored, OLDER, TOP_SCORE, [SPLIT_REASON]))


@pytest.fixture(scope="module")
def seeded(built, facts):
    roles = _pick_roles(facts)
    scores = _role_scores(facts, roles)
    with psycopg.connect(built["owner"], autocommit=True) as conn:
        try:
            seed_scores(conn, facts)
            _apply_roles(conn, roles, scores)
            yield {"roles": roles, "scores": scores}
        finally:
            delete_scores(conn)


def _flagged(facts, scores, kind=None, ticker=None):
    rows = [
        r
        for r in facts
        if r["txn_id"] in scores
        and scores[r["txn_id"]][0] >= FLAG_SCORE
        and ticker in (None, r["ticker"])
        and (kind is None or kind in kinds_of(scores[r["txn_id"]][1]))
    ]
    return sorted(rows, key=lambda r: (-scores[r["txn_id"]][0], r["txn_id"]))


def _ids(rows):
    return [r["txn_id"] for r in rows]


def _summary():
    return run_query("dash_summary")[0]


def test_empty_scores_give_zero_windows_and_no_exhibit(built, reader_url):
    with psycopg.connect(built["owner"]) as conn:
        assert conn.execute("SELECT count(*) FROM anomaly_scores").fetchone()[0] == 0
    rows = run_query("dash_flag_windows", **_bounds())
    assert rows == [
        {"window": LABELS[w.name], "start": w.start, "end": w.end, "invoices": 0, "flagged": 0}
        for w in WINDOWS
    ]
    exhibit = run_query(
        "dash_exhibit", test_start=TEST.start, test_end=TEST.end, window_days=WINDOW_DAYS
    )
    assert exhibit == []
    assert run_query("dash_top_flags", limit=TOP_BY_KIND, ticker=None, kind="split_payment") == []


def _window_row(window, start, end, rows, scores):
    flagged = sum(1 for r in rows if scores[r["txn_id"]][0] >= FLAG_SCORE)
    return {"window": window, "start": start, "end": end, "invoices": len(rows), "flagged": flagged}


def _expected_windows(facts, scores, bounds):
    scored = [r for r in facts if r["txn_id"] in scores]
    out, placed = [], set()
    for label in ("train", "validation", "test"):
        start, end = bounds[f"{label}_start"], bounds[f"{label}_end"]
        inside = [r for r in scored if _in(r["event_date"], start, end)]
        placed |= set(_ids(inside))
        out.append(_window_row(label, start, end, inside, scores))
    rest = [r for r in scored if r["txn_id"] not in placed]
    if rest:
        out.append(_window_row(None, None, None, rest, scores))
    return out


def test_windows_count_scored_and_flagged_per_training_window(facts, reader_url, seeded):
    rows = run_query("dash_flag_windows", **_bounds())
    assert list(rows[0]) == WINDOW_COLUMNS
    assert rows == _expected_windows(facts, seeded["scores"], _bounds())
    assert [r["window"] for r in rows[:3]] == ["train", "validation", "test"]
    summary = _summary()
    assert sum(r["flagged"] for r in rows) == summary["flagged_count"]
    assert sum(r["invoices"] for r in rows) == summary["scored_count"]


def test_windows_report_the_invoices_outside_every_window(facts, reader_url, seeded):
    bounds = _bounds()
    bounds["train_start"] = bounds["validation_start"]
    bounds["test_end"] = bounds["test_start"]
    as_text = {k: v.isoformat() for k, v in bounds.items()}
    rows = run_query("dash_flag_windows", **as_text)
    assert rows == _expected_windows(facts, seeded["scores"], bounds)
    assert rows[0]["invoices"] == 0
    assert rows[-1]["window"] is None
    assert rows[-1]["invoices"] > 0
    summary = _summary()
    assert sum(r["flagged"] for r in rows) == summary["flagged_count"]
    assert sum(r["invoices"] for r in rows) == summary["scored_count"]


@pytest.mark.parametrize("kind", STORED_KINDS)
def test_top_flags_per_kind(facts, reader_url, seeded, kind):
    scores = seeded["scores"]
    expected = _flagged(facts, scores, kind=kind)
    rows = run_query("dash_top_flags", limit=TOP_BY_KIND, ticker=None, kind=kind)
    assert _ids(rows) == _ids(expected[:TOP_BY_KIND])
    assert {r["total_rows"] for r in rows} == {len(expected)}
    for row in rows:
        assert row["reasons"] == scores[row["txn_id"]][1]
        assert row["reason_kinds"] == kinds_of(row["reasons"])
        assert kind in row["reason_kinds"]
    counts = {r["reason_kind"]: r["invoice_count"] for r in run_query("dash_flag_reasons")}
    assert counts[kind] == len(expected)


def test_top_flags_kind_matches_raw_text_and_nothing_else(facts, reader_url, seeded):
    expected = _flagged(facts, seeded["scores"], kind=RAW_REASON)
    rows = run_query("dash_top_flags", limit=MAX_LIMIT, ticker=None, kind=RAW_REASON)
    assert _ids(rows) == _ids(expected[:MAX_LIMIT])
    assert {r["total_rows"] for r in rows} == {len(expected)}
    assert run_query("dash_top_flags", limit=5, ticker=None, kind="no_such_kind") == []


def test_top_flags_kind_and_ticker_together(facts, reader_url, seeded):
    expected = _flagged(facts, seeded["scores"], kind="weekend_payment", ticker=INTU)
    rows = run_query("dash_top_flags", limit=MAX_LIMIT, ticker=INTU, kind="weekend_payment")
    assert _ids(rows) == _ids(expected[:MAX_LIMIT])
    assert {r["total_rows"] for r in rows} == {len(expected)}
    assert {r["ticker"] for r in rows} == {INTU}


@pytest.mark.parametrize("ticker", [None, INTU])
def test_kind_none_returns_the_unfiltered_rows(facts, reader_url, seeded, ticker):
    expected = _flagged(facts, seeded["scores"], ticker=ticker)
    omitted = run_query("dash_top_flags", limit=MAX_LIMIT, ticker=ticker)
    assert run_query("dash_top_flags", limit=MAX_LIMIT, ticker=ticker, kind=None) == omitted
    assert _ids(omitted) == _ids(expected[:MAX_LIMIT])
    assert {r["total_rows"] for r in omitted} == {len(expected)}


def _exhibit_row(fact, anchor_id, scores):
    score, reasons = scores.get(fact["txn_id"], (None, None))
    return {
        "is_anchor": fact["txn_id"] == anchor_id,
        **{key: fact[key] for key in FACT_KEYS},
        "score": None if score is None else pytest.approx(score, abs=SCORE_TOLERANCE),
        "flagged": score is not None and score >= FLAG_SCORE,
        "reasons": reasons,
        "reason_kinds": kinds_of(reasons or []),
    }


def _exhibit(days=WINDOW_DAYS, start=TEST.start, end=TEST.end):
    return run_query("dash_exhibit", test_start=start, test_end=end, window_days=days)


def test_exhibit_rows_are_the_anchor_cluster(reader_url, seeded):
    roles, scores = seeded["roles"], seeded["scores"]
    anchor = roles["anchor"]
    rows = _exhibit()
    assert list(rows[0]) == EXHIBIT_COLUMNS
    expected = [_exhibit_row(f, anchor["txn_id"], scores) for f in roles["cluster"](anchor)]
    assert rows == expected
    assert [r["txn_id"] for r in rows if r["is_anchor"]] == [anchor["txn_id"]]
    by_id = {r["txn_id"]: r for r in rows}
    unscored = by_id[roles["unscored"]["txn_id"]]
    assert (unscored["score"], unscored["flagged"], unscored["reasons"]) == (None, False, None)
    assert unscored["reason_kinds"] == []
    unflagged = by_id[roles["unflagged"]["txn_id"]]
    assert (unflagged["flagged"], unflagged["reason_kinds"]) == (False, ["split_payment"])


def test_exhibit_anchor_is_the_top_split_flag_in_the_test_window(reader_url, seeded):
    roles = seeded["roles"]
    top = run_query("dash_top_flags", limit=MAX_LIMIT, ticker=None, kind="split_payment")
    assert _ids(top[:3]) == [roles[r]["txn_id"] for r in ("outside", "anchor", "tie")]
    first = next(r for r in top if _in(r["paid_on"] or r["invoice_date"], TEST.start, TEST.end))
    anchor = next(r for r in _exhibit() if r["is_anchor"])
    assert anchor["txn_id"] == first["txn_id"] == roles["anchor"]["txn_id"]


def test_exhibit_window_days_bound_the_cluster(reader_url, seeded):
    roles = seeded["roles"]
    same_day = roles["cluster"](roles["anchor"], 0)
    assert _ids(_exhibit(days=0)) == _ids(same_day)


def test_exhibit_without_a_split_flag_in_the_window_is_empty(facts, reader_url, seeded):
    before_all = min(r["event_date"] for r in facts) - timedelta(days=1)
    assert _exhibit(start=None, end=before_all) == []


TIMED = [
    ("dash_flag_windows", _bounds()),
    ("dash_exhibit", {"test_start": TEST.start, "test_end": TEST.end, "window_days": WINDOW_DAYS}),
    ("dash_top_flags", {"limit": TOP_BY_KIND, "ticker": None, "kind": "split_payment"}),
]


@pytest.mark.parametrize(("name", "params"), TIMED, ids=[t[0] for t in TIMED])
def test_each_red_flag_query_answers_within_the_limit(reader_url, seeded, name, params):
    started = time.monotonic()
    rows = run_query(name, **params)
    assert time.monotonic() - started < QUERY_LIMIT_SECONDS
    assert rows
