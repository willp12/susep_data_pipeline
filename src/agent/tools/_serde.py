"""Coerce BigQuery row values into JSON-serialisable Python.

Rows are written as JSON next to the deck they back, so date, datetime, Decimal
and bytes values (common in the SES tables) have to be flattened to primitives,
also inside the arrays and structs that a query may build.
"""

from __future__ import annotations

import datetime
import decimal
from typing import Any


def _jsonable_value(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float):
        return value
    if isinstance(value, datetime.date | datetime.time):
        # datetime.datetime is a subclass of datetime.date, so it's covered here.
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, list):
        return [_jsonable_value(item) for item in value]
    if isinstance(value, dict):
        return jsonable_row(value)
    return str(value)  # INTERVAL and RANGE come in classes of their own


def jsonable_row(row: Any) -> dict[str, Any]:
    """Turn a BigQuery ``Row`` (anything with ``.items()``) into a plain dict."""
    return {key: _jsonable_value(value) for key, value in row.items()}
