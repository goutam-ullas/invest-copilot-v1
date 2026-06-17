"""Superinvestor Signal Engine — tracks famous investors' 13F holdings.

Reuses the SEC 13F parsing helpers from `institutional_engine.py`. Cost is
O(filers) not O(symbols) — one API call per filer covers all holdings.

Env: SUPERINVESTOR_ENABLED (default 1). No LLM calls — fully deterministic.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .institutional_engine import (
    _latest_13f_filings,
    _find_info_table_url,
    _parse_info_table,
    CUSIP_SYMBOL,
    _fetch_text,
)

log = logging.getLogger(__name__)

SUPERINVESTOR_ENABLED = os.getenv("SUPERINVESTOR_ENABLED", "1").lower() in ("1", "true", "yes")


def _get_active_filers(conn) -> list[dict]:
    # Bare boolean predicate — valid on both Postgres (BOOLEAN column) and SQLite
    # (stores BOOLEAN as 0/1, truthy-evaluated). `active = 1` raised
    # "operator does not exist: boolean = integer" on Neon, silently no-opping
    # the whole refresh (same bug class as the 0181 DEFAULT 1→TRUE fix).
    rows = conn.execute(text(
        "SELECT cik, name, slug, style FROM superinvestor_filers WHERE active"
    )).fetchall()
    return [{"cik": r[0], "name": r[1], "slug": r[2], "style": r[3]} for r in rows]


def _resolve_symbol(cusip: str, name: str | None, cache: dict[str, str | None]) -> str | None:
    """Resolve a 13F holding to a ticker.

    Tier 1: the hardcoded CUSIP→ticker map (mega-caps, exact). Tier 2: fuzzy
    company-name match against the full company_profiles index (reuses
    company_name_index, the same resolver the chat/extraction paths use), so
    holdings beyond the ~44 hardcoded names resolve. Requires a UNIQUE match to
    avoid mis-mapping. Per-run cache keyed by cusip keeps it cheap across the
    thousands of holdings a quant filer reports.
    """
    sym = CUSIP_SYMBOL.get(cusip)
    if sym:
        return sym
    if cusip in cache:
        return cache[cusip]
    resolved: str | None = None
    if name:
        try:
            from .company_name_index import match_companies_in_text
            hits = match_companies_in_text(name, fuzzy=True)
            if len(hits) == 1:
                resolved = next(iter(hits))
        except Exception as e:
            log.debug("superinvestor name-resolve(%s) failed: %s", name, e)
    cache[cusip] = resolved
    return resolved


def _compute_change(cur_shares: float | None, prior_shares: float | None) -> tuple[str, float | None]:
    if cur_shares is None:
        return ("unknown", None)
    if prior_shares is None or prior_shares == 0:
        return ("new", None)
    diff = cur_shares - prior_shares
    pct = diff / prior_shares if prior_shares > 0 else None
    if abs(diff) < 1:
        return ("held", pct)
    if diff > 0:
        return ("added", pct)
    return ("trimmed", pct)


def run_superinvestor_refresh(region: str = "us") -> dict:
    """Batch refresh: pull latest 13F for each active superinvestor filer.

    For each filer, fetches the two most recent 13Fs, diffs holdings,
    and upserts rows into superinvestor_holdings.
    """
    if not SUPERINVESTOR_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            filers = _get_active_filers(conn)
            if not filers:
                return {"ok": True, "count": 0, "reason": "no_active_filers"}

            total_rows = 0
            filer_errors = 0

            for filer in filers:
                try:
                    rows_written = _refresh_single_filer(conn, filer)
                    total_rows += rows_written
                except Exception as e:
                    log.warning("superinvestor: filer %s failed: %s", filer["name"], e)
                    filer_errors += 1

            conn.commit()
            return {"ok": True, "count": total_rows, "filers": len(filers), "errors": filer_errors}
    except Exception as e:
        log.exception("run_superinvestor_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def _refresh_single_filer(conn, filer: dict) -> int:
    cik = filer["cik"]
    filings = _latest_13f_filings(cik, 2)
    if not filings:
        return 0

    latest = filings[0]
    prior = filings[1] if len(filings) > 1 else None

    current_holdings = _fetch_holdings_for_filing(cik, latest)
    prior_holdings = _fetch_holdings_for_filing(cik, prior) if prior else {}

    if not current_holdings:
        return 0

    # Compute total portfolio value for portfolio_pct
    total_value = sum(h.get("value_usd") or 0 for h in current_holdings.values())

    period_date = latest.get("period_date", "")
    filing_date = latest.get("filing_date", "")
    now = datetime.now(timezone.utc).isoformat()
    rows_written = 0
    resolve_cache: dict[str, str | None] = {}

    for cusip, cur in current_holdings.items():
        symbol = _resolve_symbol(cusip, cur.get("name"), resolve_cache)
        if not symbol:
            continue

        cur_shares = cur.get("shares")
        prior_entry = prior_holdings.get(cusip)
        prior_shares = prior_entry.get("shares") if prior_entry else None

        change_type, change_pct = _compute_change(cur_shares, prior_shares)
        value = cur.get("value_usd")
        portfolio_pct = (value / total_value * 100) if total_value and value else None

        if conn.engine.dialect.name == "sqlite":
            res = conn.execute(text("""
                UPDATE superinvestor_holdings
                SET shares = :shares, value_usd = :value, portfolio_pct = :pct,
                    change_type = :ct, change_pct = :cp, filing_date = :fd
                WHERE institution_cik = :cik AND symbol = :sym AND period_date = :pd
            """), {
                "cik": cik, "sym": symbol, "pd": period_date,
                "shares": int(cur_shares) if cur_shares else None,
                "value": int(value) if value else None,
                "pct": round(portfolio_pct, 2) if portfolio_pct else None,
                "ct": change_type, "cp": round(change_pct, 4) if change_pct is not None else None,
                "fd": filing_date,
            })
            if getattr(res, "rowcount", 0) == 0:
                conn.execute(text("""
                    INSERT INTO superinvestor_holdings
                      (institution_cik, symbol, period_date, shares, value_usd,
                       portfolio_pct, change_type, change_pct, filing_date)
                    VALUES (:cik, :sym, :pd, :shares, :value, :pct, :ct, :cp, :fd)
                """), {
                    "cik": cik, "sym": symbol, "pd": period_date,
                    "shares": int(cur_shares) if cur_shares else None,
                    "value": int(value) if value else None,
                    "pct": round(portfolio_pct, 2) if portfolio_pct else None,
                    "ct": change_type, "cp": round(change_pct, 4) if change_pct is not None else None,
                    "fd": filing_date,
                })
        else:
            conn.execute(text("""
                INSERT INTO superinvestor_holdings
                  (institution_cik, symbol, period_date, shares, value_usd,
                   portfolio_pct, change_type, change_pct, filing_date)
                VALUES (:cik, :sym, :pd, :shares, :value, :pct, :ct, :cp, :fd)
                ON CONFLICT (institution_cik, symbol, period_date) DO UPDATE
                SET shares = :shares, value_usd = :value, portfolio_pct = :pct,
                    change_type = :ct, change_pct = :cp, filing_date = :fd
            """), {
                "cik": cik, "sym": symbol, "pd": period_date,
                "shares": int(cur_shares) if cur_shares else None,
                "value": int(value) if value else None,
                "pct": round(portfolio_pct, 2) if portfolio_pct else None,
                "ct": change_type, "cp": round(change_pct, 4) if change_pct is not None else None,
                "fd": filing_date,
            })
        rows_written += 1

    # Mark exited positions (in prior but not in current)
    if prior_holdings:
        for cusip in prior_holdings:
            if cusip not in current_holdings:
                symbol = _resolve_symbol(cusip, prior_holdings[cusip].get("name"), resolve_cache)
                if not symbol:
                    continue
                if conn.engine.dialect.name == "sqlite":
                    res = conn.execute(text("""
                        UPDATE superinvestor_holdings
                        SET change_type = 'exited', shares = 0, value_usd = 0,
                            portfolio_pct = 0, change_pct = -1.0, filing_date = :fd
                        WHERE institution_cik = :cik AND symbol = :sym AND period_date = :pd
                    """), {"cik": cik, "sym": symbol, "pd": period_date, "fd": filing_date})
                    if getattr(res, "rowcount", 0) == 0:
                        conn.execute(text("""
                            INSERT INTO superinvestor_holdings
                              (institution_cik, symbol, period_date, shares, value_usd,
                               portfolio_pct, change_type, change_pct, filing_date)
                            VALUES (:cik, :sym, :pd, 0, 0, 0, 'exited', -1.0, :fd)
                        """), {"cik": cik, "sym": symbol, "pd": period_date, "fd": filing_date})
                else:
                    conn.execute(text("""
                        INSERT INTO superinvestor_holdings
                          (institution_cik, symbol, period_date, shares, value_usd,
                           portfolio_pct, change_type, change_pct, filing_date)
                        VALUES (:cik, :sym, :pd, 0, 0, 0, 'exited', -1.0, :fd)
                        ON CONFLICT (institution_cik, symbol, period_date) DO UPDATE
                        SET change_type = 'exited', shares = 0, value_usd = 0,
                            portfolio_pct = 0, change_pct = -1.0, filing_date = :fd
                    """), {"cik": cik, "sym": symbol, "pd": period_date, "fd": filing_date})
                rows_written += 1

    return rows_written


def _fetch_holdings_for_filing(cik: str, filing: dict | None) -> dict[str, dict]:
    if not filing:
        return {}
    acc = filing.get("accession", "")
    if not acc:
        return {}
    url = _find_info_table_url(cik, acc)
    if not url:
        return {}
    try:
        xml_text = _fetch_text(url)
        if not xml_text:
            return {}
        all_holdings = _parse_info_table(xml_text)
        out: dict[str, dict] = {}
        for h in all_holdings:
            cusip = h.get("cusip", "")
            if not cusip or h.get("put_call"):
                continue
            if (h.get("shares_type") or "SH") != "SH":
                continue
            if cusip not in out:
                out[cusip] = {"cusip": cusip, "shares": 0.0, "value_usd": 0.0, "name": h.get("name_of_issuer", "")}
            out[cusip]["shares"] += (h.get("shares") or 0.0)
            out[cusip]["value_usd"] += (h.get("value_usd") or 0.0)
        return out
    except Exception as e:
        log.debug("_fetch_holdings_for_filing(%s/%s) failed: %s", cik, acc, e)
        return {}


def fetch_superinvestor_signal(symbol: str) -> dict | None:
    """Per-symbol aggregation: which superinvestors hold this symbol?

    Returns: {has_known_holders, investor_count, names, recent_change, added_count, exited_count, as_of}
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT h.institution_cik, f.name, f.style, h.shares, h.value_usd,
                       h.portfolio_pct, h.change_type, h.change_pct, h.period_date
                FROM superinvestor_holdings h
                JOIN superinvestor_filers f ON f.cik = h.institution_cik
                WHERE h.symbol = :sym
                  AND h.period_date = (
                    SELECT MAX(period_date) FROM superinvestor_holdings WHERE symbol = :sym
                  )
                  AND h.change_type != 'exited'
            """), {"sym": symbol.upper()}).fetchall()

            if not rows:
                return None

            names = []
            added_count = 0
            exited_count = 0
            for r in rows:
                names.append(r[1])
                if r[6] == "added" or r[6] == "new":
                    added_count += 1

            # Count exits separately
            exit_rows = conn.execute(text("""
                SELECT COUNT(*) FROM superinvestor_holdings
                WHERE symbol = :sym AND change_type = 'exited'
                  AND period_date = (
                    SELECT MAX(period_date) FROM superinvestor_holdings WHERE symbol = :sym
                  )
            """), {"sym": symbol.upper()}).fetchone()
            exited_count = exit_rows[0] if exit_rows else 0

            total_active = len(rows)
            if added_count > exited_count:
                recent_change = "added"
            elif exited_count > added_count:
                recent_change = "sold"
            elif added_count == 0 and exited_count == 0:
                recent_change = "held"
            else:
                recent_change = "mixed"

            return {
                "has_known_holders": True,
                "investor_count": total_active,
                "names": names[:5],
                "recent_change": recent_change,
                "added_count": added_count,
                "exited_count": exited_count,
                "as_of": rows[0][8] if rows else None,
            }
    except Exception as e:
        log.warning("fetch_superinvestor_signal(%s) failed: %s", symbol, e)
        return None


def fetch_investor_portfolio(cik: str, period_date: str | None = None) -> dict | None:
    """Reverse view: what does a specific superinvestor hold?"""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if period_date is None:
                pd_row = conn.execute(text("""
                    SELECT MAX(period_date) FROM superinvestor_holdings
                    WHERE institution_cik = :cik
                """), {"cik": cik}).fetchone()
                if not pd_row or not pd_row[0]:
                    return None
                period_date = pd_row[0]

            filer = conn.execute(text(
                "SELECT name, slug, style, notable_for FROM superinvestor_filers WHERE cik = :cik"
            ), {"cik": cik}).fetchone()

            holdings = conn.execute(text("""
                SELECT symbol, shares, value_usd, portfolio_pct, change_type, change_pct
                FROM superinvestor_holdings
                WHERE institution_cik = :cik AND period_date = :pd
                  AND change_type != 'exited'
                ORDER BY value_usd DESC
            """), {"cik": cik, "pd": period_date}).fetchall()

            return {
                "cik": cik,
                "name": filer[0] if filer else cik,
                "style": filer[2] if filer else None,
                "period_date": period_date,
                "holdings_count": len(holdings),
                "holdings": [
                    {
                        "symbol": r[0], "shares": r[1], "value_usd": r[2],
                        "portfolio_pct": r[3], "change_type": r[4], "change_pct": r[5],
                    }
                    for r in holdings
                ],
            }
    except Exception as e:
        log.warning("fetch_investor_portfolio(%s) failed: %s", cik, e)
        return None
