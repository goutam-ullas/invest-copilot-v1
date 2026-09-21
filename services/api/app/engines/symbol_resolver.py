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
    we have market_price_daily, company_facts, or analyst_research
    rows for it. Used to short-circuit external calls when the input
    is already a valid ticker we know about.

    Each table check runs in its own savepoint so a missing-table
    error (which Postgres marks the whole transaction as aborted)
    doesn't poison the next table check. `market_price_daily` covers
    the broadest universe (~8.5k symbols in prod).
    """
    # Largest → smallest so we hit on the cheapest lookup most of the time.
    for table, col in [
        ("market_price_daily", "symbol"),
        ("company_facts", "symbol"),
        ("analyst_research", "symbol"),
    ]:
        try:
            with conn.begin_nested():
                row = conn.execute(
                    text(f"SELECT 1 FROM {table} WHERE {col} = :sym LIMIT 1"),
                    {"sym": ticker},
                ).fetchone()
            if row:
                return True
        except Exception:
            # Missing table or other schema drift — silently fall
            # through to the next candidate. Won't break the outer
            # transaction because savepoint scoped the rollback.
            continue
    return False


def _local_symbol_name(ticker: str, conn) -> str | None:
    """Best-effort company name lookup for an already-known local ticker."""
    for table, col in [
        ("universe_us", "name"),
        ("company_profiles", "name"),
        ("company_facts", "company_name"),
        ("symbol_enrichment", "name"),
        ("analyst_research", "company_name"),
    ]:
        try:
            with conn.begin_nested():
                row = conn.execute(
                    text(f"SELECT {col} FROM {table} WHERE symbol = :sym AND {col} IS NOT NULL LIMIT 1"),
                    {"sym": ticker},
                ).fetchone()
            if row and row[0]:
                return str(row[0])
        except Exception:
            continue
    return None


def _local_exact_candidate(ticker: str) -> dict | None:
    """Return a tier-1 candidate when the typed token is already in our universe.

    Polygon can omit a common stock from a small autocomplete page when there
    are many related funds or wrappers. The UI should still put a clean known
    ticker like JPM or MSFT first.
    """
    if not _looks_like_ticker(ticker):
        return None
    try:
        with get_engine().connect() as conn:
            if not _is_known_locally(ticker, conn):
                return None
            return {
                "ticker": ticker,
                "name": _local_symbol_name(ticker, conn) or ticker,
                "exchange": None,
                "match_tier": 1,
                "confidence": CONFIDENCE_EXACT,
                "source": "local_universe",
            }
    except Exception:
        return None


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
    """Hit Polygon's reference-data search and pick the BEST match.

    Polygon returns results sorted by ticker alphabetically, which
    means for input "MSFT" the leveraged Direxion bear ETF "MSFD"
    sorts before "MSFT" itself — naive `results[0]` would mis-resolve
    a clean ticker to its derivative. We scan all results and prefer
    in order:
      1. exact ticker match (query == result.ticker)
      2. company-name prefix match
      3. fuzzy fallback (the alphabetical first)

    Confidence reflects which tier we matched on so callers can gate
    writes on quality (back-fill requires ≥0.7).
    """
    try:
        from ..integrations.polygon import search_tickers
    except Exception:
        return None

    try:
        # Pull a wider net so the exact-match scan has good coverage.
        results = search_tickers(query, limit=15)
    except Exception as e:
        log.debug("polygon search failed for %r: %s", query, e)
        return None

    if not results:
        return None

    q_clean = _cleanup(query)

    def _ticker_of(row: dict) -> str:
        return (row.get("ticker") or row.get("symbol") or "").upper()

    def _name_of(row: dict) -> str:
        return (row.get("name") or row.get("description") or "")

    # Tier 1: any result whose ticker EQUALS the cleaned query.
    for r in results:
        sym = _ticker_of(r)
        if sym and sym == q_clean:
            return {
                "canonical_ticker": sym,
                "confidence": CONFIDENCE_EXACT,
                "resolved_name": _name_of(r),
                "source": "polygon",
            }

    # Tier 2: any result whose company name STARTS with the cleaned
    # query (length-bounded to avoid matching "Apple" inside "Application").
    for r in results:
        name = _name_of(r).upper()
        if name and (name.startswith(q_clean + " ") or name == q_clean or name.startswith(q_clean + ",")):
            sym = _ticker_of(r)
            if sym:
                return {
                    "canonical_ticker": sym,
                    "confidence": CONFIDENCE_NAME,
                    "resolved_name": _name_of(r),
                    "source": "polygon",
                }

    # Tier 3: fall back to a substring-in-name match (the old
    # "first-alphabetical" behavior would mis-route here).
    for r in results:
        name = _name_of(r).upper()
        if q_clean in name:
            sym = _ticker_of(r)
            if sym:
                return {
                    "canonical_ticker": sym,
                    "confidence": CONFIDENCE_NAME,
                    "resolved_name": _name_of(r),
                    "source": "polygon",
                }

    # Tier 4: nothing matched well — return the alphabetical-first
    # as a low-confidence fuzzy fallback.
    top = results[0]
    sym = _ticker_of(top)
    if not sym:
        return None
    return {
        "canonical_ticker": sym,
        "confidence": CONFIDENCE_FUZZY,
        "resolved_name": _name_of(top),
        "source": "polygon",
    }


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


def search_candidates(query: str, *, limit: int = 8) -> list[dict]:
    """Return ranked candidate symbols for an autocomplete dropdown.

    Used by the frontend type-ahead — gives the user a chance to pick
    the right ticker before anything is persisted. Differs from
    `resolve_and_cache` in that it returns multiple options instead
    of forcing a single choice.

    Ranking mirrors `_external_search`:
      tier 1: exact ticker match (input == result.ticker)
      tier 2: name starts with the input
      tier 3: input is substring of the name
      tier 4: everything else (the alphabetical leftovers)

    Each candidate carries the same fields as the single-result
    resolver plus a `match_tier` integer (1-4) so the UI can render
    the strongest match distinctly.
    """
    cleaned = _cleanup(query)
    if not cleaned:
        return []

    local_exact = _local_exact_candidate(cleaned)

    try:
        from ..integrations.polygon import search_tickers
        results = search_tickers(cleaned, limit=max(limit * 2, 15))
    except Exception as e:
        log.debug("polygon search failed for %r: %s", cleaned, e)
        return [local_exact] if local_exact else []
    if not results:
        return [local_exact] if local_exact else []

    def _ticker_of(row: dict) -> str:
        return (row.get("ticker") or row.get("symbol") or "").upper()

    def _name_of(row: dict) -> str:
        return (row.get("name") or row.get("description") or "")

    def _tier(row: dict) -> int:
        sym = _ticker_of(row)
        name = _name_of(row).upper()
        if not sym:
            return 5
        if sym == cleaned:
            return 1
        if name and (name.startswith(cleaned + " ") or name == cleaned or name.startswith(cleaned + ",")):
            return 2
        if cleaned in name:
            return 3
        return 4

    tiered = sorted(
        (r for r in results if _ticker_of(r)),
        key=lambda r: (_tier(r), _ticker_of(r)),
    )

    out: list[dict] = []
    seen: set[str] = set()
    if local_exact:
        out.append(local_exact)
        seen.add(str(local_exact.get("ticker") or "").upper())
    for r in tiered:
        sym = _ticker_of(r)
        if sym in seen:
            if local_exact and local_exact.get("ticker") == sym and local_exact.get("name") == sym:
                local_exact["name"] = _name_of(r) or sym
            continue
        tier = _tier(r)
        confidence = {
            1: CONFIDENCE_EXACT,
            2: CONFIDENCE_NAME,
            3: CONFIDENCE_NAME,
            4: CONFIDENCE_FUZZY,
        }.get(tier, CONFIDENCE_FUZZY)
        out.append({
            "ticker": sym,
            "name": _name_of(r),
            "exchange": r.get("exchange") or r.get("primary_exchange"),
            "match_tier": tier,
            "confidence": confidence,
        })
        seen.add(sym)
        if len(out) >= limit:
            break
    return out[:limit]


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
