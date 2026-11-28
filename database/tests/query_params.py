"""Valid parameters per named query, shared by the unit tests of parameter validation."""

from datetime import date

WIDE = {"ticker": "AAPL", "start_date": None, "end_date": None, "limit": 5}
NO_PARAM_DASH = (
    "dash_summary",
    "dash_flag_heatmap",
    "dash_flag_reasons",
    "dash_spend_sector_month",
    "dash_top_vendors",
    "dash_late_rate",
    "dash_days_to_pay",
)
WINDOW_STARTS = ("train_start", "validation_start", "test_start")
WINDOW_ENDS = ("train_end", "validation_end", "test_end")
DAY = date(2023, 10, 1)
WINDOW_BOUNDS = {key: DAY for key in WINDOW_STARTS + WINDOW_ENDS}
EXHIBIT = {"test_start": DAY, "test_end": DAY, "window_days": 3}
VALID = {
    "company_overview": {"ticker": "AAPL"},
    "vendor_payments": WIDE,
    "late_payments": {**WIDE, "min_days_late": 0},
    "top_transactions": WIDE,
    "anomaly_summary": {"ticker": "AAPL", "min_score": 0.5},
    "dash_top_flags": {"limit": 5, "ticker": "AAPL"},
    "dash_company": {"ticker": "AAPL"},
    "dash_flag_windows": WINDOW_BOUNDS,
    "dash_exhibit": EXHIBIT,
    **{name: {} for name in NO_PARAM_DASH},
}


def params_for(name, **override):
    """A new dict of valid parameters for the named query, with the given keys replaced."""
    return {**VALID[name], **override}
