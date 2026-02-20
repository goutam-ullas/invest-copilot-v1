# app/utils/serialize.py
from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import Any


def _is_bad_float(x: float) -> bool:
    return math.isnan(x) or math.isinf(x)


def serialize_value(v: Any) -> Any:
    """
    Convert DB-returned values into JSON-safe primitives:
    - Decimal -> float (or None if NaN/Inf)
    - datetime/date -> ISO string
    - float NaN/Inf -> None
    - dict/list -> recursive
    """
    if v is None:
        return None

    if isinstance(v, bool):
        return v

    if isinstance(v, (int, str)):
        return v

    if isinstance(v, float):
        return None if _is_bad_float(v) else v

    if isinstance(v, Decimal):
        # Convert to float safely; if it can't, return as string fallback.
        try:
            f = float(v)
            return None if _is_bad_float(f) else f
        except Exception:
            return str(v)

    if isinstance(v, (datetime, date)):
        return v.isoformat()

    if isinstance(v, dict):
        return {k: serialize_value(val) for k, val in v.items()}

    if isinstance(v, (list, tuple)):
        return [serialize_value(x) for x in v]

    # Fallback
    return str(v)


def serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: serialize_value(v) for k, v in row.items()}
