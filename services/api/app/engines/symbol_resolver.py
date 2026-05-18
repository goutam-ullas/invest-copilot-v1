r"""Symbol resolver — maps any user-typed input to a canonical ticker.

Handles the long tail of user input mistakes:
  "APPLE"        -> AAPL  (company name typed as ticker)
  "alphabet"     -> GOOGL
  "tsla "        -> TSLA   (whitespace)
  "brk.b"        -> BRK-B  (separator variants)
  "Goog"         -> GOOGL  (partial)

Pipeline:
  1. Cleanup     — strip + uppercase + collapse internal whitespace.
  2. Pattern fast-path — if input matches ^[A-Z][A-Z0-9\.\-]{0,9}$ AND
     exists in our local universe (company_facts, symbol_enrichment,
     or any analyst_research row), return as-is with confidence=1.0.
  3. Alias cache — symbol_alias table. If we've resolved this exact
     raw_input before, return the cached canonical with the cached
     confidence.
  4. Polygon /v3/reference/tickers — external search. Returns top
     match with confidence 0.7 (name match) or 0.3 (fuzzy). Result is
     cached for future lookups.
  5. Unresolved — input doesn't match anything. Returns confidence=0.0
     and the caller decides whether to write it raw or surface a
     "did you mean" prompt.

Read paths never write; only `resolve_and_cache` writes. All other
helpers return without persisting so unit tests don't need DB scope.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# Confidence bands.
CONFIDENCE_EXACT = 1.0     # input matches a known ticker as-is
CONFIDENCE_NAME = 0.7      # external search returned a high-quality match
CONFIDENCE_FUZZY = 0.3     # external search returned a partial match
CONFIDENCE_UNRESOLVED = 0.0

_TICKER_PATTERN = re.compile(r"^[A-Z][A-Z0-9\.\-]{0,9}$")


def _cleanup(raw: str) -> str:
    """Strip + uppercase + collapse internal whitespace."""
    return re.sub(r"\s+", " ", (raw or "").strip()).upper()


def _looks_like_ticker(s: str) -> bool:
    return bool(_TICKER_PATTERN.match(s))


def _is_known_locally(ticker: str, conn) -> bool:
    """Check whether `ticker` already appears in our universe — meaning
    we have analyst_research, company_facts, or symbol_enrichment rows
    for it. Used to short-circuit external calls when the input is
    already a valid ticker we know about."""
    try:
        # Look at the most-likely sources in order of cheapness.
        for table, col in [
            ("symbol_enrichment", "symbol"),
            ("company_facts", "symbol"),
            ("analyst_research", "symbol"),
        ]:
            row = conn.execute(
                text(f"SELECT 1 FROM {table} WHERE {col} = :sym LIMIT 1"),
                {"sym": ticker},
            ).fetchone()
            if row:
                return True
    except Exception:
        pass
    return False


def _alias_lookup(raw_input: str, conn) -> dict | None:
    """Return cached resolution for `raw_input` or None."""
    try:
        row = conn.execute(
            text("""
                SELECT canonical_ticker, confidence, source, resolved_name
                  FROM symbol_alias
                 WHERE raw_input = :raw
            """),
            {"raw": raw_input},
        ).fetchone()
        if row:
            d = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
            return {
                "canonical_ticker": d.get("canonical_ticker"),
                "confidence": float(d.get("confidence") or 0.0),
                "source": d.get("source"),
                "resolved_name": d.get("resolved_name"),
                "cached": True,
            }
    except Exception:
        pass
    return None


def _alias_save(raw_input: str, canonical: str | None, confidence: float, source: str, resolved_name: str | None, conn) -> None:
    """Upsert the alias cache.

    Does NOT commit — caller is responsible. Logs (not swallows) on
    failure so callers can see what went wrong; the resolver itself
    is best-effort so a failed cache write doesn't break user-facing
    resolution, but the warning makes debugging surfaceable.
    """
    try:
        conn.execute(
            text("""
                INSERT INTO symbol_alias
                    (raw_input, canonical_ticker, confidence, source, resolved_name)
                VALUES (:raw, :ct, :conf, :src, :name)
                ON CONFLICT (raw_input) DO UPDATE SET
                    canonical_ticker = EXCLUDED.canonical_ticker,
                    confidence       = EXCLUDED.confidence,
                    source           = EXCLUDED.source,
                    resolved_name    = EXCLUDED.resolved_name
            """),
            {"raw": raw_input, "ct": canonical, "conf": confidence, "src": source, "name": resolved_name},
        )
    except Exception as e:
        # Promoted from debug → warning so prod alerts when the cache
        # write fails (was silently dropping writes in 0137-era code).
        log.warning("symbol_alias save failed for %r: %s: %s", raw_input, type(e).__name__, e)


def _external_search(query: str) -> dict | None:
    """Hit Polygon's reference-data search. Returns the top match or None.

    Polygon's `search` param does both name and ticker matching. We
    take the first result; downstream callers can call us again with
    different inputs if they need disambiguation UI.
    """
    try:
        from ..integrations.polygon import search_tickers
    except Exception:
        return None

    try:
        results = search_tickers(query, limit=5)
    except Exception as e:
        log.debug("polygon search failed for %r: %s", query, e)
        return None

    if not results:
        return None

    top = results[0]
    sym = (top.get("ticker") or top.get("symbol") or "").upper()
    if not sym:
        return None
    name = top.get("name") or top.get("description") or ""

    # Heuristic for confidence: if the cleaned query equals the
    # ticker, that's exact; if the query appears in the company name
    # at the start, treat as a confident name match; otherwise fuzzy.
    q_clean = _cleanup(query)
    if q_clean == sym:
        conf = CONFIDENCE_EXACT
    elif name and q_clean in name.upper()[: len(q_clean) + 5]:
        conf = CONFIDENCE_NAME
    else:
        conf = CONFIDENCE_FUZZY
    return {"canonical_ticker": sym, "confidence": conf, "resolved_name": name, "source": "polygon"}


def resolve_symbol(raw_input: str, *, conn=None) -> dict:
    """Resolve `raw_input` to a canonical ticker. Read-only — does
    NOT write to the alias cache. Use `resolve_and_cache` for the
    write-through version.

    Always returns a dict with keys:
      raw_input, canonical_ticker, confidence, source, resolved_name, cached.
    `canonical_ticker` is None when unresolved.
    """
    cleaned = _cleanup(raw_input)
    if not cleaned:
        return {
            "raw_input": raw_input,
            "canonical_ticker": None,
            "confidence": CONFIDENCE_UNRESOLVED,
            "source": "empty",
            "resolved_name": None,
            "cached": False,
        }

    own = False
    if conn is None:
        eng = get_engine()
        conn = eng.connect()
        own = True
    try:
        # Step 2: fast-path — already looks like a known ticker.
        if _looks_like_ticker(cleaned) and _is_known_locally(cleaned, conn):
            return {
                "raw_input": raw_input,
                "canonical_ticker": cleaned,
                "confidence": CONFIDENCE_EXACT,
                "source": "local_universe",
                "resolved_name": None,
                "cached": False,
            }

        # Step 3: alias cache.
        cached = _alias_lookup(cleaned, conn)
        if cached and cached.get("canonical_ticker"):
            cached["raw_input"] = raw_input
            return cached

        # Step 4: external search.
        external = _external_search(cleaned)
        if external:
            return {
                "raw_input": raw_input,
                "canonical_ticker": external["canonical_ticker"],
                "confidence": external["confidence"],
                "source": external["source"],
                "resolved_name": external["resolved_name"],
                "cached": False,
            }

        return {
            "raw_input": raw_input,
            "canonical_ticker": None,
            "confidence": CONFIDENCE_UNRESOLVED,
            "source": "unresolved",
            "resolved_name": None,
            "cached": False,
        }
    finally:
        if own:
            try:
                conn.close()
            except Exception:
                pass


def resolve_and_cache(raw_input: str) -> dict:
    """Resolve and persist the result to the alias cache. Safe to call
    in write paths (CSV upload, coverage_universe add, etc.).

    Returns the same dict shape as `resolve_symbol`. When the result
    is already cached we don't re-write."""
    eng = get_engine()
    # Step 1: read (may not need a write at all).
    with eng.connect() as conn:
        result = resolve_symbol(raw_input, conn=conn)

    # Step 2: write through to the cache when applicable. Uses
    # `eng.begin()` (a managed transaction context) so the commit is
    # explicit and the connection isn't left in an autobegin limbo
    # after the earlier read — that limbo was silently dropping
    # writes when this used `eng.connect()` + manual `conn.commit()`
    # against Neon's pooled connection.
    if (
        result.get("canonical_ticker")
        and not result.get("cached")
        and result.get("source") not in ("local_universe", "empty", "unresolved")
    ):
        cleaned = _cleanup(raw_input)
        with eng.begin() as conn:
            _alias_save(
                cleaned,
                result["canonical_ticker"],
                result["confidence"],
                result["source"],
                result.get("resolved_name"),
                conn,
            )
    return result
