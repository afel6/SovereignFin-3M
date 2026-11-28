"""Unit tests of the parameters of the red-flag dashboard queries (kind, window bounds, days)."""

from datetime import date

import pytest

from database import queries

WINDOW_STARTS = ("train_start", "validation_start", "test_start")
WINDOW_ENDS = ("train_end", "validation_end", "test_end")
DAY = date(2023, 10, 1)
BASE = {
    "dash_top_flags": {"limit": 5, "ticker": "AAPL"},
    "dash_flag_windows": {key: DAY for key in WINDOW_STARTS + WINDOW_ENDS},
    "dash_exhibit": {"test_start": DAY, "test_end": DAY, "window_days": 3},
}


def _params(name, **override):
    return {**BASE[name], **override}


def test_dash_top_flags_kind_may_be_omitted():
    params = _params("dash_top_flags")
    out = queries.validate_params("dash_top_flags", params)
    assert out == {**params, "kind": None}
    assert "kind" not in params


@pytest.mark.parametrize("value", [None, "split_payment", "A reason in another wording", ""])
def test_dash_top_flags_kind_accepted(value):
    out = queries.validate_params("dash_top_flags", _params("dash_top_flags", kind=value))
    assert out["kind"] == value


@pytest.mark.parametrize("value", [5, True, b"split_payment", ["split_payment"]])
def test_dash_top_flags_kind_rejected(value):
    with pytest.raises(queries.QueryParamsError, match="kind"):
        queries.validate_params("dash_top_flags", _params("dash_top_flags", kind=value))


def test_kind_is_optional_only_for_dash_top_flags():
    with pytest.raises(queries.QueryParamsError, match="kind"):
        queries.validate_params("dash_company", {"ticker": "AAPL", "kind": None})


@pytest.mark.parametrize("key", WINDOW_STARTS + WINDOW_ENDS)
def test_window_bounds_accept_dates_and_iso_text(key):
    out = queries.validate_params(
        "dash_flag_windows", _params("dash_flag_windows", **{key: "2023-07-01"})
    )
    assert out[key] == date(2023, 7, 1)
    out = queries.validate_params("dash_flag_windows", _params("dash_flag_windows"))
    assert out[key] == DAY


@pytest.mark.parametrize("key", WINDOW_STARTS + WINDOW_ENDS)
@pytest.mark.parametrize("value", ["2023-1-31", "2023-02-30", 20230131, True])
def test_window_bounds_rejected(key, value):
    with pytest.raises(queries.QueryParamsError, match=key):
        queries.validate_params("dash_flag_windows", _params("dash_flag_windows", **{key: value}))


@pytest.mark.parametrize("key", WINDOW_STARTS)
def test_window_start_may_be_open(key):
    out = queries.validate_params("dash_flag_windows", _params("dash_flag_windows", **{key: None}))
    assert out[key] is None


@pytest.mark.parametrize("key", WINDOW_ENDS)
def test_window_end_is_required(key):
    with pytest.raises(queries.QueryParamsError, match=key):
        queries.validate_params("dash_flag_windows", _params("dash_flag_windows", **{key: None}))


def test_window_bounds_missing_key_is_named():
    params = _params("dash_flag_windows")
    del params["validation_end"]
    with pytest.raises(queries.QueryParamsError, match="validation_end"):
        queries.validate_params("dash_flag_windows", params)


@pytest.mark.parametrize("value", [0, 3, 400])
def test_exhibit_window_days_accepted(value):
    out = queries.validate_params("dash_exhibit", _params("dash_exhibit", window_days=value))
    assert out["window_days"] == value


@pytest.mark.parametrize("value", [-1, True, 1.5, "3", None])
def test_exhibit_window_days_rejected(value):
    with pytest.raises(queries.QueryParamsError, match="window_days"):
        queries.validate_params("dash_exhibit", _params("dash_exhibit", window_days=value))


def test_exhibit_test_window_bounds():
    out = queries.validate_params("dash_exhibit", _params("dash_exhibit", test_start=None))
    assert out["test_start"] is None
    assert queries.validate_params("dash_exhibit", _params("dash_exhibit", test_end="2023-12-31"))[
        "test_end"
    ] == date(2023, 12, 31)
    with pytest.raises(queries.QueryParamsError, match="test_end"):
        queries.validate_params("dash_exhibit", _params("dash_exhibit", test_end=None))
