"""Bounded Sharadar adapter for F2A; reads exactly SEP, SF1, and ticker delist dates."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text


ALLOWED_TABLES = frozenset({"sharadar_sep", "sharadar_sf1", "sharadar_tickers"})
MIN_PRICE_USD = 1.0
MIN_ADV_USD = 1_000_000.0
ADV_DAYS = 90
MOMENTUM_LOOKBACK_DAYS = 365
MOMENTUM_SKIP_DAYS = 21
FORWARD_DAYS = 30


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _prices_asof(conn, when: date, window: int = 12) -> dict[str, dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, date, close, closeadj
          FROM sharadar_sep
         WHERE date <= :end AND date >= :start
           AND close IS NOT NULL AND close > 0
           AND closeadj IS NOT NULL AND closeadj > 0
         ORDER BY ticker, date DESC
    """), {"end": when.isoformat(), "start": (when - timedelta(days=window)).isoformat()}).fetchall()
    return {str(r[0]): {"date": str(r[1]), "close": float(r[2]), "closeadj": float(r[3])} for r in rows}


def _next_session_prices(conn, after: date) -> dict[str, dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, date, closeadj
          FROM sharadar_sep
         WHERE date > :after AND date <= :end
           AND closeadj IS NOT NULL AND closeadj > 0
         ORDER BY ticker, date ASC
    """), {"after": after.isoformat(), "end": (after + timedelta(days=7)).isoformat()}).fetchall()
    return {str(r[0]): {"date": str(r[1]), "closeadj": float(r[2])} for r in rows}


def _adv_asof(conn, anchor: date) -> dict[str, float]:
    rows = conn.execute(text("""
        SELECT ticker, close, volume
          FROM sharadar_sep
         WHERE date <= :end AND date >= :start
           AND close IS NOT NULL AND close > 0 AND volume IS NOT NULL
           AND EXTRACT(DOW FROM date) = 3
    """), {"end": anchor.isoformat(), "start": (anchor - timedelta(days=ADV_DAYS)).isoformat()}).fetchall()
    values: dict[str, list[float]] = defaultdict(list)
    for ticker, close, volume in rows:
        values[str(ticker)].append(float(close) * float(volume))
    return {ticker: sum(sample) / len(sample) for ticker, sample in values.items() if sample}


def _fundamentals_before(conn, anchor: date) -> dict[str, dict[str, float | None]]:
    fields = ("gp", "assets", "roe", "roic", "ebitda", "ev", "fcf", "marketcap",
              "ps", "pe", "revenue", "sharesbas", "netdebt")
    rows = conn.execute(text(f"""
        SELECT DISTINCT ON (ticker) ticker, {", ".join(fields)}
          FROM sharadar_sf1
         WHERE dimension = 'ART' AND datekey <= :cutoff
         ORDER BY ticker, datekey DESC
    """), {"cutoff": anchor.isoformat()}).fetchall()
    result = {}
    for row in rows:
        values = row._mapping
        result[str(values["ticker"])] = {
            field: (float(values[field]) if values[field] is not None else None) for field in fields
        }
    return result


def _terminal_marks(conn) -> dict[str, dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT t.ticker, t.lastpricedate, p.closeadj
          FROM sharadar_tickers t
          JOIN sharadar_sep p ON p.ticker = t.ticker AND p.date = t.lastpricedate
         WHERE t.isdelisted IS TRUE AND t.lastpricedate IS NOT NULL
           AND p.closeadj IS NOT NULL AND p.closeadj > 0
    """)).fetchall()
    return {str(r[0]): {"date": str(r[1]), "closeadj": float(r[2])} for r in rows}


def value_components(filing: dict[str, Any], raw_close: float) -> dict[str, float] | None:
    shares = filing.get("sharesbas")
    market_cap = raw_close * shares if shares and shares > 0 else None
    values: dict[str, float] = {}
    if market_cap and market_cap > 0:
        enterprise_value = market_cap + filing["netdebt"] if filing.get("netdebt") is not None else None
        if filing.get("ebitda") is not None and enterprise_value and enterprise_value > 0:
            values["ebitda_ev"] = filing["ebitda"] / enterprise_value
        if filing.get("fcf") is not None:
            values["fcf_mc"] = filing["fcf"] / market_cap
        if filing.get("revenue") is not None and filing["revenue"] > 0:
            values["sales_yield"] = filing["revenue"] / market_cap
    return values or None


def quality_components(filing: dict[str, Any]) -> dict[str, float] | None:
    values: dict[str, float] = {}
    if filing.get("gp") is not None and filing.get("assets") and filing["assets"] > 0:
        values["gp_assets"] = filing["gp"] / filing["assets"]
    if _finite(filing.get("roe")):
        values["roe"] = filing["roe"]
    if _finite(filing.get("roic")):
        values["roic"] = filing["roic"]
    return values or None


def build_chunk(conn, anchors: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Return features known at each anchor and next-session-to-30d outcomes."""
    terminal = _terminal_marks(conn)
    cells: dict[str, list[dict[str, Any]]] = {}
    for anchor_text in anchors:
        anchor = date.fromisoformat(anchor_text)
        signal = _prices_asof(conn, anchor, window=5)
        back = _prices_asof(conn, anchor - timedelta(days=MOMENTUM_LOOKBACK_DAYS))
        skip = _prices_asof(conn, anchor - timedelta(days=MOMENTUM_SKIP_DAYS))
        entries = _next_session_prices(conn, anchor)
        forward_by_entry_date = {
            entry_date: _prices_asof(
                conn, date.fromisoformat(entry_date) + timedelta(days=FORWARD_DAYS), window=15,
            )
            for entry_date in sorted({entry["date"][:10] for entry in entries.values()})
        }
        adv = _adv_asof(conn, anchor)
        filings = _fundamentals_before(conn, anchor)
        rows = []
        for ticker, current in signal.items():
            if current["close"] < MIN_PRICE_USD or adv.get(ticker, 0.0) < MIN_ADV_USD:
                continue
            prior, recent = back.get(ticker), skip.get(ticker)
            momentum = (recent["closeadj"] / prior["closeadj"] - 1.0) if prior and recent else None
            entry = entries.get(ticker)
            realized = None
            outcome_status = "NO_NEXT_SESSION_FILL"
            if entry:
                outcome_status = "UNRESOLVED_AFTER_FILL_CONSERVATIVE_TOTAL_LOSS"
                entry_date = date.fromisoformat(entry["date"][:10])
                horizon = entry_date + timedelta(days=FORWARD_DAYS)
                forward = forward_by_entry_date[entry["date"][:10]].get(ticker)
                if forward and date.fromisoformat(forward["date"][:10]) >= entry_date:
                    realized = forward["closeadj"] / entry["closeadj"] - 1.0
                    outcome_status = "RESOLVED_FORWARD_MARK"
                else:
                    mark = terminal.get(ticker)
                    if mark and entry_date < date.fromisoformat(mark["date"][:10]) <= horizon:
                        realized = mark["closeadj"] / entry["closeadj"] - 1.0
                        outcome_status = "RESOLVED_DELIST_MARK"
                    else:
                        realized = -1.0
            filing = filings.get(ticker) or {}
            rows.append({
                "ticker": ticker,
                "value_components": value_components(filing, current["close"]),
                "quality_components": quality_components(filing),
                "momentum": momentum,
                "realized": realized,
                "execution_eligible": entry is not None,
                "outcome_status": outcome_status,
            })
        cells[anchor_text] = rows
    return cells
