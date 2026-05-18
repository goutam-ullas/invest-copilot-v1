from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Guard: lifecycle redirects only active when lifecycle table has been populated.
# Cached per-process to avoid repeated queries.
_lifecycle_checked: bool = False
_lifecycle_active: bool = False


def _is_lifecycle_active() -> bool:
    """Check if symbol_lifecycle table has any data (cached after first check)."""
    global _lifecycle_checked, _lifecycle_active
    if _lifecycle_checked:
        return _lifecycle_active
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT 1 FROM symbol_lifecycle LIMIT 1"
            )).fetchone()
        _lifecycle_active = row is not None
    except Exception:
        _lifecycle_active = False
    _lifecycle_checked = True
    return _lifecycle_active


def invalidate_lifecycle_check() -> None:
    """Reset lifecycle guard (for tests and after sync)."""
    global _lifecycle_checked, _lifecycle_active
    _lifecycle_checked = False
    _lifecycle_active = False


# Tunables
MAX_ACTIVE_COVERAGE = int(os.getenv("MAX_ACTIVE_COVERAGE", "75"))
COVERAGE_AUTO_PROMOTE_N = int(os.getenv("COVERAGE_AUTO_PROMOTE_N", "20"))
COVERAGE_PLAN_ENFORCEMENT = os.getenv("COVERAGE_PLAN_ENFORCEMENT", "1").lower() in ("1", "true", "yes")

_VALID_TIERS = {"discovery", "watching", "active_coverage", "price_only", "recently_researched"}

# Phase 7.16f — TTL for the `recently_researched` tier (populated by Pro
# on-demand analysis clicks, expires out of the refresh loop after 7 days
# of no re-request).
RECENTLY_RESEARCHED_TTL_DAYS = int(os.getenv("RECENTLY_RESEARCHED_TTL_DAYS", "7"))

# Plan-tier → max active_coverage slots
PLAN_COVERAGE_LIMITS: dict[str, int] = {
    "starter": 0,
    "investor": 75,  # legacy compat → same as pro
    "pro": 75,
    "advisor": int(os.getenv("COVERAGE_CAP_ADVISOR", "200")),
}


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_coverage(
    user_id: str,
    region: str = "us",
    tier: str | None = None,
) -> list[dict]:
    """
    Return active coverage entries for a user. Optional tier filter.
    Returns list of {symbol, tier, added_at, coverage_notes} dicts.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if tier:
                rows = conn.execute(
                    text("""
                        SELECT symbol, tier, added_at, coverage_notes
                        FROM coverage_universe
                        WHERE user_id = :uid
                          AND region  = :region
                          AND tier    = :tier
                          AND removed_at IS NULL
                        ORDER BY added_at DESC
                    """),
                    {"uid": user_id, "region": region, "tier": tier},
                ).fetchall()
            else:
                rows = conn.execute(
                    text("""
                        SELECT symbol, tier, added_at, coverage_notes
                        FROM coverage_universe
                        WHERE user_id   = :uid
                          AND region    = :region
                          AND removed_at IS NULL
                        ORDER BY tier, symbol
                    """),
                    {"uid": user_id, "region": region},
                ).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("get_coverage(%s) failed: %s", user_id, e)
        return []


def get_symbols(
    user_id: str,
    region: str = "us",
    tier: str | None = None,
) -> list[str]:
    """Return just the symbol strings for a user's active coverage."""
    rows = get_coverage(user_id=user_id, region=region, tier=tier)
    return [r["symbol"] for r in rows]


def add_to_coverage(
    user_id: str,
    symbol: str,
    region: str = "us",
    tier: str = "discovery",
    notes: str | None = None,
    added_by: str = "user",
) -> dict:
    """
    Upsert coverage entry.
    - If active (removed_at IS NULL): update tier and notes in-place.
    - If removed (removed_at IS NOT NULL): re-insert as new row.
    Validates tier and active_coverage cap.

    The `symbol` parameter is run through `symbol_resolver.resolve_and_cache`
    so a user typing "APPLE" or "alphabet inc" lands as AAPL / GOOGL in
    coverage_universe. Low-confidence resolves are still accepted (we
    write whatever the resolver returned), but the original typed input
    is preserved in `coverage_notes` for audit.
    """
    if tier not in _VALID_TIERS:
        return {"ok": False, "error": f"Invalid tier '{tier}'. Must be one of: {sorted(_VALID_TIERS)}"}

    # Symbol canonicalization. Falls back to raw input on resolver
    # failure so we never reject a user write because of an external
    # API hiccup. The resolver dedupe cache makes this near-free on
    # repeat lookups.
    original_input = symbol
    try:
        from .symbol_resolver import resolve_and_cache
        resolved = resolve_and_cache(symbol)
        canonical = resolved.get("canonical_ticker")
        confidence = float(resolved.get("confidence") or 0.0)
        if canonical and confidence >= 0.3:
            symbol = canonical
            if symbol != original_input:
                # Annotate the audit note so we can find auto-corrections.
                note_suffix = f" [resolved from {original_input!r}]"
                notes = (notes + note_suffix) if notes else note_suffix.strip()
    except Exception as e:
        log.debug("add_to_coverage symbol resolve skipped for %r: %s", original_input, e)

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check if already active
            existing = conn.execute(
                text("""
                    SELECT id, tier FROM coverage_universe
                    WHERE user_id = :uid AND symbol = :sym AND region = :region
                      AND removed_at IS NULL
                    LIMIT 1
                """),
                {"uid": user_id, "sym": symbol, "region": region},
            ).fetchone()

            if existing:
                existing_map = dict(existing._mapping)
                # Update tier and notes
                if tier == "active_coverage" and existing_map["tier"] != "active_coverage":
                    cap_check = _check_active_coverage_cap(conn, user_id, region)
                    if cap_check:
                        return cap_check
                conn.execute(
                    text("""
                        UPDATE coverage_universe
                        SET tier = :tier, coverage_notes = :notes
                        WHERE id = :id
                    """),
                    {"tier": tier, "notes": notes, "id": existing_map["id"]},
                )
                conn.commit()
                slots_used = _count_active_coverage(conn, user_id, region)
                slots_max = get_plan_coverage_limit(user_id)
                return {"ok": True, "action": "updated", "tier": tier,
                        "slots_used": slots_used, "slots_max": slots_max}

            # No active entry — check cap before inserting
            if tier == "active_coverage":
                cap_check = _check_active_coverage_cap(conn, user_id, region)
                if cap_check:
                    return cap_check

            conn.execute(
                text("""
                    INSERT INTO coverage_universe
                        (user_id, symbol, region, tier, added_at, added_by, coverage_notes)
                    VALUES
                        (:uid, :sym, :region, :tier, :now, :added_by, :notes)
                """),
                {
                    "uid": user_id,
                    "sym": symbol,
                    "region": region,
                    "tier": tier,
                    "now": _now_utc(),
                    "added_by": added_by,
                    "notes": notes,
                },
            )
            conn.commit()
            slots_used = _count_active_coverage(conn, user_id, region)
            slots_max = get_plan_coverage_limit(user_id)
            return {"ok": True, "action": "added", "tier": tier,
                    "slots_used": slots_used, "slots_max": slots_max}

    except Exception as e:
        log.exception("add_to_coverage(%s, %s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


def set_tier(
    user_id: str,
    symbol: str,
    region: str = "us",
    new_tier: str = "discovery",
) -> dict:
    """
    Update tier for an active coverage entry.
    Validates tier and active_coverage cap when promoting.
    """
    if new_tier not in _VALID_TIERS:
        return {"ok": False, "error": f"Invalid tier '{new_tier}'. Must be one of: {sorted(_VALID_TIERS)}"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            existing = conn.execute(
                text("""
                    SELECT id, tier FROM coverage_universe
                    WHERE user_id = :uid AND symbol = :sym AND region = :region
                      AND removed_at IS NULL
                    LIMIT 1
                """),
                {"uid": user_id, "sym": symbol, "region": region},
            ).fetchone()

            if not existing:
                return {"ok": False, "error": f"{symbol} not in coverage"}

            existing_map = dict(existing._mapping)
            prev_tier = existing_map["tier"]
            if new_tier == "active_coverage" and prev_tier != "active_coverage":
                cap_check = _check_active_coverage_cap(conn, user_id, region)
                if cap_check:
                    return cap_check

            conn.execute(
                text("UPDATE coverage_universe SET tier = :tier WHERE id = :id"),
                {"tier": new_tier, "id": existing_map["id"]},
            )
            conn.commit()
            slots_used = _count_active_coverage(conn, user_id, region)
            slots_max = get_plan_coverage_limit(user_id)
            return {"ok": True, "previous_tier": prev_tier, "new_tier": new_tier,
                    "slots_used": slots_used, "slots_max": slots_max}

    except Exception as e:
        log.exception("set_tier(%s, %s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


def remove_from_coverage(
    user_id: str,
    symbol: str,
    region: str = "us",
) -> dict:
    """Soft-delete: set removed_at = now() for the active entry."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            result = conn.execute(
                text("""
                    UPDATE coverage_universe
                    SET removed_at = :now
                    WHERE user_id = :uid AND symbol = :sym AND region = :region
                      AND removed_at IS NULL
                """),
                {"now": _now_utc(), "uid": user_id, "sym": symbol, "region": region},
            )
            conn.commit()
            if result.rowcount == 0:
                return {"ok": False, "error": f"{symbol} not found in active coverage"}
            return {"ok": True}
    except Exception as e:
        log.exception("remove_from_coverage(%s, %s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


def auto_promote_from_screener(
    user_id: str,
    region: str = "us",
    top_n: int = COVERAGE_AUTO_PROMOTE_N,
) -> dict:
    """
    Query top_n symbols from screen_results by rank.
    Add any not already in active coverage as 'discovery' tier.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT symbol FROM screen_results
                    WHERE region = :region OR region IS NULL
                    ORDER BY rank ASC
                    LIMIT :n
                """),
                {"region": region, "n": top_n},
            ).fetchall()
            screener_symbols = [str(r[0]) for r in rows if r[0]]

            # Get symbols already in active coverage for this user
            existing = conn.execute(
                text("""
                    SELECT symbol FROM coverage_universe
                    WHERE user_id = :uid AND region = :region AND removed_at IS NULL
                """),
                {"uid": user_id, "region": region},
            ).fetchall()
            already_covered = {str(r[0]) for r in existing}

        added = 0
        for sym in screener_symbols:
            if sym not in already_covered:
                result = add_to_coverage(
                    user_id=user_id,
                    symbol=sym,
                    region=region,
                    tier="discovery",
                    added_by="auto_screener",
                )
                if result.get("ok"):
                    added += 1

        return {"ok": True, "added": added}

    except Exception as e:
        log.exception("auto_promote_from_screener(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def upsert_recently_researched(
    conn,
    *,
    symbol: str,
    region: str = "us",
    user_id: str | None = None,
    ttl_days: int | None = None,
) -> bool:
    """Phase 7.16f — record a Pro on-demand analysis click.

    Upserts a `coverage_universe` row with tier='recently_researched' and
    expires_at=now+ttl_days. If a row already exists for this (user_id,
    symbol, region), the expires_at gets extended (sliding window — every
    click refreshes the countdown).

    Called after `persist_verdict` for Pro-tier users only. Starter clicks
    are NOT persisted here (see Phase 7.16 plan).

    Returns True on success; False + logged warning on failure. Never raises.
    """
    from datetime import datetime, timedelta, timezone

    sym = (symbol or "").strip().upper()
    if not sym:
        return False

    ttl = ttl_days if ttl_days is not None else RECENTLY_RESEARCHED_TTL_DAYS
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=ttl)

    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_expires = expires.isoformat() if is_sqlite else expires

    try:
        # Upsert pattern: try UPDATE first, fall back to INSERT if no row.
        # Portable across SQLite + Postgres; user_id may be null (system-driven
        # refresh), so we match on (symbol, region, tier) without user_id in
        # that case.
        match_user = user_id is not None
        uid = user_id or ""
        where = (
            "symbol=:sym AND region=:region AND tier='recently_researched' "
            + ("AND user_id=:uid" if match_user else "AND (user_id IS NULL OR user_id='')")
        )
        params = {"sym": sym, "region": region, "expires": ts_expires}
        if match_user:
            params["uid"] = uid

        res = conn.execute(
            text(f"UPDATE coverage_universe SET expires_at=:expires, removed_at=NULL WHERE {where}"),
            params,
        )
        if getattr(res, "rowcount", 0) and res.rowcount > 0:
            return True

        # No existing row → insert
        conn.execute(
            text("""
                INSERT INTO coverage_universe
                  (user_id, symbol, region, tier, expires_at, added_by)
                VALUES (:uid, :sym, :region, 'recently_researched', :expires,
                        'pro_on_demand')
            """),
            {
                "uid": uid or None,
                "sym": sym, "region": region,
                "expires": ts_expires,
            },
        )
        return True
    except Exception as e:
        log.warning("upsert_recently_researched(%s/%s) failed: %s", user_id, sym, e)
        return False


def cleanup_expired_recently_researched(conn) -> int:
    """Phase 7.16f — delete expired `recently_researched` rows.

    Called by the weekly `job_reconcile_data_freshness_weekly` cron. Safe
    to call from any connection — never raises, returns count of deleted
    rows (0 on error).
    """
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        now_clause = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        res = conn.execute(text(f"""
            DELETE FROM coverage_universe
            WHERE tier = 'recently_researched'
              AND expires_at IS NOT NULL
              AND expires_at < {now_clause}
        """))
        n = int(getattr(res, "rowcount", 0) or 0)
        if n > 0:
            log.info("cleanup_expired_recently_researched: deleted %d rows", n)
        return n
    except Exception as e:
        log.warning("cleanup_expired_recently_researched failed: %s", e)
        return 0


def get_all_active_coverage_symbols(region: str = "us") -> list[str]:
    """
    Cross-user query: all DISTINCT symbols in active_coverage tier.
    Used by scheduler to run deep analysis across all users.

    Delegates to symbol_lifecycle: deep_covered = active_coverage.
    """
    if _is_lifecycle_active():
        try:
            from .symbol_lifecycle import get_symbols_for_stage
            return get_symbols_for_stage("deep_covered", region=region)
        except Exception:
            pass
    # Fallback to original query
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE region = :region
                      AND tier   = 'active_coverage'
                      AND removed_at IS NULL
                    ORDER BY symbol
                """),
                {"region": region},
            ).fetchall()
        return [str(r[0]) for r in rows]
    except Exception as e:
        log.warning("get_all_active_coverage_symbols() failed: %s", e)
        return []


def is_active_coverage(user_id: str, symbol: str, region: str = "us") -> bool:
    """Fast path: True if symbol is in active_coverage tier for the given user."""
    return get_coverage_tier(user_id=user_id, symbol=symbol, region=region) == "active_coverage"


def get_coverage_tier(user_id: str, symbol: str, region: str = "us") -> str | None:
    """Return tier string or None if symbol not in active coverage for the user.

    Delegates to symbol_lifecycle (unified tiering) when lifecycle is populated.
    """
    if _is_lifecycle_active():
        try:
            from .symbol_lifecycle import get_coverage_tier_compat
            return get_coverage_tier_compat(user_id, symbol, region)
        except Exception:
            pass
    # Fallback to original query
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT tier FROM coverage_universe
                    WHERE user_id = :uid AND symbol = :sym AND region = :region
                      AND removed_at IS NULL
                    LIMIT 1
                """),
                {"uid": user_id, "sym": symbol, "region": region},
            ).fetchone()
        return str(row[0]) if row else None
    except Exception as e:
        log.warning("get_coverage_tier(%s, %s) failed: %s", user_id, symbol, e)
        return None


# ---------------------------------------------------------------------------
# Coverage summary & batch helpers
# ---------------------------------------------------------------------------

def get_plan_coverage_limit(user_id: str) -> int:
    """Return the max active_coverage slots for a user based on their plan."""
    if not COVERAGE_PLAN_ENFORCEMENT:
        return MAX_ACTIVE_COVERAGE
    try:
        from .billing import get_user_plan
        plan = get_user_plan(user_id)
        tier = plan.get("tier", "starter")
        status = plan.get("status", "active")
        # Cancelled/past_due treated as starter
        if status in ("cancelled", "past_due"):
            tier = "starter"
        return PLAN_COVERAGE_LIMITS.get(tier, 0)
    except Exception as e:
        log.warning("get_plan_coverage_limit(%s) failed, using global cap: %s", user_id, e)
        return MAX_ACTIVE_COVERAGE


def _count_active_coverage(conn, user_id: str, region: str) -> int:
    """Count current active_coverage entries for a user."""
    count_row = conn.execute(
        text("""
            SELECT COUNT(*) FROM coverage_universe
            WHERE user_id = :uid AND region = :region
              AND tier = 'active_coverage'
              AND removed_at IS NULL
        """),
        {"uid": user_id, "region": region},
    ).fetchone()
    return int(count_row[0]) if count_row else 0


def get_coverage_summary(user_id: str, region: str = "us") -> dict:
    """
    Return coverage list with slot usage info.
    {"ok": True, "coverage": [...], "slots_used": N, "slots_max": M, "plan_tier": "..."}
    """
    try:
        coverage = get_coverage(user_id=user_id, region=region)
        slots_max = get_plan_coverage_limit(user_id)
        slots_used = sum(1 for c in coverage if c.get("tier") == "active_coverage")

        # Get plan tier for display
        plan_tier = "starter"
        try:
            from .billing import get_user_plan
            plan = get_user_plan(user_id)
            plan_tier = plan.get("tier", "starter")
            if plan.get("status") in ("cancelled", "past_due"):
                plan_tier = "starter"
        except Exception:
            pass

        return {
            "ok": True,
            "coverage": coverage,
            "slots_used": slots_used,
            "slots_max": slots_max,
            "plan_tier": plan_tier,
        }
    except Exception as e:
        log.exception("get_coverage_summary(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def get_coverage_tiers_batch(
    user_id: str,
    symbols: list[str],
    region: str = "us",
) -> dict[str, str | None]:
    """
    Batch lookup: {symbol: tier_or_None} for a list of symbols.

    Delegates to symbol_lifecycle and maps stages to old tier names.
    """
    if not symbols:
        return {s: None for s in symbols}
    if _is_lifecycle_active():
        try:
            from .symbol_lifecycle import get_symbol_stages_batch
            _stage_to_tier = {
                "deep_covered": "active_coverage",
                "covered": "watching",
                "tracked": "discovery",
                "indexed": None,
            }
            stages = get_symbol_stages_batch(user_id, symbols, region)
            return {s: _stage_to_tier.get(stage) for s, stage in stages.items()}
        except Exception:
            pass
    # Fallback to original query
    result: dict[str, str | None] = {s: None for s in symbols}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
            params: dict = {"uid": user_id, "region": region}
            for i, s in enumerate(symbols):
                params[f"s{i}"] = s.upper()
            rows = conn.execute(
                text(f"""
                    SELECT UPPER(symbol), tier FROM coverage_universe
                    WHERE user_id = :uid AND region = :region
                      AND UPPER(symbol) IN ({placeholders})
                      AND removed_at IS NULL
                """),
                params,
            ).fetchall()
        for row in rows:
            result[str(row[0])] = str(row[1])
    except Exception as e:
        log.warning("get_coverage_tiers_batch(%s) failed: %s", user_id, e)
    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _check_active_coverage_cap(conn, user_id: str, region: str) -> dict | None:
    """
    Returns an error dict if the user is at or above their plan's active_coverage limit.
    Returns None if under the cap (i.e., the action is allowed).
    """
    current_count = _count_active_coverage(conn, user_id, region)
    max_slots = get_plan_coverage_limit(user_id)

    if current_count >= max_slots:
        # Get plan tier for the error message
        plan_tier = "starter"
        try:
            from .billing import get_user_plan
            plan = get_user_plan(user_id)
            plan_tier = plan.get("tier", "starter")
        except Exception:
            pass

        return {
            "ok": False,
            "error": (
                f"Deep coverage full ({current_count}/{max_slots} slots). "
                "Remove a stock or upgrade your plan."
            ),
            "slots_used": current_count,
            "slots_max": max_slots,
            "plan_tier": plan_tier,
        }
    return None
