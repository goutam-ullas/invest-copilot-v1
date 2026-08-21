"""Read-only 91-day PIT outcome adapter for the frozen E5 custom shadow."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.fund_policy.d5_factor_satellite_f2a_us_pit_data import (
    MIN_ADV_USD, MIN_PRICE_USD, _adv_asof, _fundamentals_before,
    _next_session_prices, _prices_asof, _terminal_marks,
    quality_components, value_components,
)
from sqlalchemy import text


FORWARD_DAYS = 91


def _first_prices_on_or_after(connection, when: date, window: int = 15) -> dict[str, dict[str, Any]]:
    rows = connection.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, date, closeadj
          FROM sharadar_sep
         WHERE date >= :start AND date <= :end
           AND closeadj IS NOT NULL AND closeadj > 0
         ORDER BY ticker, date ASC
    """), {"start": when.isoformat(), "end": (when + timedelta(days=window)).isoformat()}).fetchall()
    return {str(row[0]): {"date": str(row[1]), "closeadj": float(row[2])} for row in rows}


def build_anchor(connection, anchor_text: str) -> list[dict[str, Any]]:
    anchor = date.fromisoformat(anchor_text)
    signal = _prices_asof(connection, anchor, window=5)
    entries = _next_session_prices(connection, anchor)
    entry_dates = sorted({entry["date"][:10] for entry in entries.values()})
    forward = {
        entry_date: _first_prices_on_or_after(
            connection, date.fromisoformat(entry_date) + timedelta(days=FORWARD_DAYS), window=15,
        )
        for entry_date in entry_dates
    }
    adv = _adv_asof(connection, anchor)
    filings = _fundamentals_before(connection, anchor)
    terminal = _terminal_marks(connection)
    rows = []
    for ticker, current in signal.items():
        if current["close"] < MIN_PRICE_USD or adv.get(ticker, 0) < MIN_ADV_USD:
            continue
        filing = filings.get(ticker) or {}
        entry = entries.get(ticker)
        realized = None
        status = "NO_NEXT_SESSION_FILL"
        if entry:
            status = "UNRESOLVED_AFTER_FILL_CONSERVATIVE_TOTAL_LOSS"
            entry_date = date.fromisoformat(entry["date"][:10])
            horizon = entry_date + timedelta(days=FORWARD_DAYS)
            mark = forward[entry["date"][:10]].get(ticker)
            if mark and date.fromisoformat(mark["date"][:10]) >= horizon:
                realized = mark["closeadj"] / entry["closeadj"] - 1
                status = "RESOLVED_FORWARD_MARK"
            else:
                terminal_mark = terminal.get(ticker)
                if terminal_mark and entry_date < date.fromisoformat(terminal_mark["date"][:10]) <= horizon:
                    realized = terminal_mark["closeadj"] / entry["closeadj"] - 1
                    status = "RESOLVED_DELIST_MARK"
                else:
                    realized = -1.0
        rows.append({
            "ticker": ticker,
            "value_components": value_components(filing, current["close"]),
            "quality_components": quality_components(filing),
            "execution_eligible": entry is not None, "realized": realized,
            "outcome_status": status,
        })
    return rows
