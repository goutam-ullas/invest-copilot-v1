"""Efficient V20 adapter that exposes filing-known market capitalization."""

from __future__ import annotations

from app.fund_policy import d5_factor_satellite_f2a_us_pit_data as base
from sqlalchemy import text


DOMESTIC_CATEGORIES = frozenset({"Domestic Common Stock", "Domestic Common Stock Primary Class"})


def build_chunk(connection, anchors: list[str]) -> dict[str, list[dict]]:
    original_value_components = base.value_components
    original_horizon = base.FORWARD_DAYS

    def with_market_cap(filing, raw_close):
        values = dict(original_value_components(filing, raw_close) or {})
        shares = filing.get("sharesbas")
        if shares is not None and shares > 0:
            values["__market_cap"] = float(raw_close) * float(shares)
        return values or None

    base.value_components = with_market_cap
    base.FORWARD_DAYS = 90
    try:
        cells = base.build_chunk(connection, anchors)
    finally:
        base.value_components = original_value_components
        base.FORWARD_DAYS = original_horizon
    for rows in cells.values():
        for row in rows:
            values = row.get("value_components") or {}
            row["market_cap"] = values.pop("__market_cap", None)
    return cells


def filter_domestic_rows(cells: dict[str, list[dict]], domestic_tickers: set[str]) -> dict[str, list[dict]]:
    return {
        anchor: [row for row in rows if str(row.get("ticker")) in domestic_tickers]
        for anchor, rows in cells.items()
    }


def build_domestic_chunk(connection, anchors: list[str]) -> dict[str, list[dict]]:
    rows = connection.execute(text("""
        SELECT ticker FROM sharadar_tickers WHERE category = ANY(:categories)
    """), {"categories": sorted(DOMESTIC_CATEGORIES)}).fetchall()
    domestic = {str(row[0]) for row in rows}
    return filter_domestic_rows(build_chunk(connection, anchors), domestic)
