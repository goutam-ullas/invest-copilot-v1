"""Bounded adapter for the V19 size/QV point-in-time cells."""

from __future__ import annotations

from datetime import date

from app.fund_policy import d5_factor_satellite_f2a_us_pit_data as base


def build_chunk(connection, anchors: list[str]) -> dict[str, list[dict]]:
    prior = base.FORWARD_DAYS
    base.FORWARD_DAYS = 90
    try:
        cells = base.build_chunk(connection, anchors)
    finally:
        base.FORWARD_DAYS = prior
    for anchor_text in anchors:
        anchor = date.fromisoformat(anchor_text)
        prices = base._prices_asof(connection, anchor, window=5)
        filings = base._fundamentals_before(connection, anchor)
        caps = {}
        for ticker, price in prices.items():
            shares = (filings.get(ticker) or {}).get("sharesbas")
            if shares is not None and shares > 0:
                caps[ticker] = float(price["close"]) * float(shares)
        for row in cells[anchor_text]:
            row["market_cap"] = caps.get(str(row["ticker"]))
    return cells
