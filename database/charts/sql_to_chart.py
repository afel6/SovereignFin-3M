"""Convert query results into the shared chart response model."""

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from math import isfinite
from numbers import Integral, Real

import numpy as np
import pandas as pd
from pandas.api.types import (
    is_bool_dtype,
    is_datetime64_any_dtype,
    is_float_dtype,
    is_integer_dtype,
)

from orchestrator.api_contract import MAX_CHART_ROWS, ChartSpec


def _value(value):
    if value is None or (pd.api.types.is_scalar(value) and pd.isna(value)):
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, Integral):
        return int(value)
    if isinstance(value, (Real, Decimal)):
        number = float(value)
        return number if isfinite(number) else None
    return str(value)


def _cells_all(series: pd.Series, predicate: Callable[[object], bool]) -> bool:
    """True when the column has at least one non-null cell and `predicate` holds for each."""
    cells = series.dropna()
    return not cells.empty and cells.map(predicate).all()


def _is_number(value) -> bool:
    return isinstance(value, (Decimal, int, float)) and not isinstance(value, bool)


def _is_numeric(series: pd.Series) -> bool:
    if is_integer_dtype(series.dtype) or is_float_dtype(series.dtype):
        return True
    return series.dtype == object and _cells_all(series, _is_number)


def _is_bool(series: pd.Series) -> bool:
    return is_bool_dtype(series.dtype) or (
        series.dtype == object
        and _cells_all(series, lambda value: isinstance(value, (bool, np.bool_)))
    )


def _has_nested_cells(df: pd.DataFrame) -> bool:
    objects = [df[column] for column in df.columns if df[column].dtype == object]
    return any(isinstance(value, (list, dict)) for series in objects for value in series)


def _is_dates(series: pd.Series) -> bool:
    return is_datetime64_any_dtype(series) or _cells_all(
        series, lambda value: isinstance(value, (date, datetime))
    )


def _infer_type(
    df: pd.DataFrame,
    numeric: list[str],
    nonnumeric: list[str],
    chosen_y: list[str],
    candidate: str | None,
) -> str:
    if _has_nested_cells(df):
        return "table"
    if candidate is not None and _is_dates(df[candidate]):
        if any(column in numeric for column in chosen_y):
            return "line"
    texts = [
        column
        for column in nonnumeric
        if _cells_all(df[column], lambda value: isinstance(value, str))
    ]
    return "bar" if len(texts) == 1 and numeric else "table"


def _check_selection(
    df: pd.DataFrame, chart_type: str | None, x: str | None, y: list[str] | None
) -> None:
    if not df.columns.is_unique:
        raise ValueError("Duplicate column names are not supported")
    if chart_type is not None and chart_type not in {"bar", "line", "pie", "table"}:
        raise ValueError("Unknown chart type")
    if x is not None and x not in df.columns:
        raise ValueError("Unknown x column")
    if y is not None and not y:
        raise ValueError("y must contain at least one column when provided")
    if y is not None and any(column not in df.columns for column in y):
        raise ValueError("Unknown y column")
    if y is not None and any(_is_bool(df[column]) for column in y):
        raise ValueError("A bool column cannot be a y column")


def dataframe_to_chart(
    df: pd.DataFrame,
    chart_type: str | None = None,
    x: str | None = None,
    y: list[str] | None = None,
    title: str = "",
) -> ChartSpec:
    _check_selection(df, chart_type, x, y)
    numeric = [column for column in df.columns if _is_numeric(df[column])]
    chosen_y = numeric if y is None else y
    nonnumeric = [column for column in df.columns if column not in numeric]
    candidate = x if x is not None else (nonnumeric[0] if nonnumeric else None)
    if chart_type is None:
        chart_type = _infer_type(df, numeric, nonnumeric, chosen_y, candidate)
    if chart_type == "pie" and len(chosen_y) != 1:
        raise ValueError("Pie charts require exactly one y column")
    chosen_x = x if x is not None else (None if chart_type == "table" else candidate)
    data = [
        {column: _value(value) for column, value in row.items()}
        for row in df.head(MAX_CHART_ROWS).to_dict(orient="records")
    ]
    return ChartSpec(
        chart_type=chart_type, title=title, x_field=chosen_x, y_fields=chosen_y, data=data
    )
