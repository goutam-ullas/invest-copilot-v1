"""
Symbol Lifecycle — unified tiering for all asset types.

Replaces coverage_manager.py + coverage_slots.py + symbol_priority.py
with a single lifecycle model:

    INDEXED → TRACKED → COVERED → DEEP_COVERED

Each symbol gets classified by asset type (us_stock, equity_etf, bond_etf,
cash_etf, alternative, intl_stock) which determines the analysis pipeline.

Lifecycle stage determines both data freshness cadence AND analysis depth.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants & tunables
# ---------------------------------------------------------------------------

VALID_STAGES = {"indexed", "tracked", "covered", "deep_covered"}
VALID_ASSET_TYPES = {
    "us_stock", "equity_etf", "bond_etf", "cash_etf",
    "alternative", "intl_stock",
}

# Stage ordering for promotion/demotion logic
_STAGE_ORDER = {"indexed": 0, "tracked": 1, "covered": 2, "deep_covered": 3}

# Plan limits for DEEP_COVERED stage
DEEP_COVERED_LIMITS: dict[str, int] = {
    "starter": int(os.getenv("DEEP_COVERED_STARTER", "1")),
    "investor": 9999,   # legacy compat → same as pro
    "pro": 9999,        # Pro: all holdings ≥ 2% (no hard cap, weight-gated)
    "advisor": 9999,    # Advisor: all holdings
}

# Plan limits for COVERED stage (LLM verdict)
COVERED_LIMITS: dict[str, int] = {
    "starter": int(os.getenv("COVERED_STARTER", "5")),
    "investor": 9999,
    "pro": 9999,
    "advisor": 9999,
}

# Plan limits for pinned symbols (manual DEEP_COVERED promotion)
PIN_LIMITS: dict[str, int] = {
    "starter": 0,
    "investor": 75,
    "pro": int(os.getenv("PIN_LIMIT_PRO", "75")),
    "advisor": int(os.getenv("PIN_LIMIT_ADVISOR", "200")),
}

# TRACKED idea slots per plan
TRACKED_LIMITS: dict[str, int] = {
    "starter": int(os.getenv("TRACKED_STARTER", "10")),
    "investor": 30,
    "pro": int(os.getenv("TRACKED_PRO", "30")),
    "advisor": 9999,
}

# Weight threshold for auto-promotion to DEEP_COVERED
DEEP_COVERED_WEIGHT_THRESHOLD = float(
    os.getenv("DEEP_COVERED_WEIGHT_PCT", "0.02")
)

# Refresh cadences: {stage: {source: max_age_hours}}
REFRESH_CONFIG: dict[str, dict[str, int]] = {
    "indexed": {
        "price": 168,       # weekly
    },
    "tracked": {
        "price": 72,        # 3 days
        "consensus": 72,
        "technical": 72,
        "forensic": 168,
        "etf_analysis": 72,
        "etf_constituents": 168,
    },
    "covered": {
        "price": 2,
        "consensus": 24,
        "technical": 4,
        "ratings": 24,
        "forensic": 168,
        "sentiment": 168,
        "etf_analysis": 24,
        "etf_constituents": 168,
    },
    "deep_covered": {
        "price": 2,
        "consensus": 24,
        "technical": 4,
        "ratings": 24,
        "forensic": 72,
        "sentiment": 72,
        "institutional": 168,
        "insider": 168,
        "comps": 168,
        "forward_model": 168,
        "etf_analysis": 24,
        "etf_constituents": 168,
    },
}

# Asset types that max out at INDEXED (no analysis pipeline)
_MAX_INDEXED_TYPES = {"cash_etf", "intl_stock"}


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Asset type classification
# ---------------------------------------------------------------------------

def classify_asset_type(symbol: str, region: str = "us") -> str:
    """
    Determine asset type for a symbol.  Priority:
    1. etf_reference → equity_etf / bond_etf / cash_etf / alternative
    2. exchange_registry → intl_stock
    3. default → us_stock

    Never raises.
    """
    sym = symbol.upper().strip()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT asset_class FROM etf_reference "
                "WHERE UPPER(symbol) = :sym LIMIT 1"
            ), {"sym": sym}).fetchone()
            if row:
                ac = str(row[0] or "").lower().strip()
                _map = {
                    "equity": "equity_etf",
                    "equities": "equity_etf",
                    "fixed_income": "bond_etf",
                    "cash": "cash_etf",
                    "alternatives": "alternative",
                }
                return _map.get(ac, "equity_etf")
    except Exception as e:
        log.debug("classify_asset_type etf_reference check failed for %s: %s", sym, e)

    # Check if international
    try:
        from ..data.exchange_registry import is_international
        if is_international(sym):
            return "intl_stock"
    except Exception:
        pass

    return "us_stock"


def classify_asset_types_batch(
    symbols: list[str], region: str = "us",
) -> dict[str, str]:
    """Batch classify multiple symbols.  Returns {symbol: asset_type}."""
    result: dict[str, str] = {}
    if not symbols:
        return result

    syms = [s.upper().strip() for s in symbols if s]

    # Batch check etf_reference
    etf_map: dict[str, str] = {}
    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        with eng.connect() as conn:
            if is_pg:
                rows = conn.execute(text(
                    "SELECT UPPER(symbol) as sym, asset_class "
                    "FROM etf_reference WHERE UPPER(symbol) = ANY(:syms)"
                ), {"syms": syms}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(syms)))
                params = {f"s{i}": s for i, s in enumerate(syms)}
                rows = conn.execute(text(
                    f"SELECT UPPER(symbol) as sym, asset_class "
                    f"FROM etf_reference WHERE UPPER(symbol) IN ({ph})"
                ), params).fetchall()
            _ac_map = {
                "equity": "equity_etf", "equities": "equity_etf",
                "fixed_income": "bond_etf", "cash": "cash_etf",
                "alternatives": "alternative",
            }
            for r in rows:
                s = str(r[0]).upper()
                ac = str(r[1] or "").lower().strip()
                etf_map[s] = _ac_map.get(ac, "equity_etf")
    except Exception as e:
        log.debug("classify_asset_types_batch etf_reference failed: %s", e)

    # Check international
    try:
        from ..data.exchange_registry import is_international
        for sym in syms:
            if sym in etf_map:
                result[sym] = etf_map[sym]
            elif is_international(sym):
                result[sym] = "intl_stock"
            else:
                result[sym] = "us_stock"
    except Exception:
        for sym in syms:
            result[sym] = etf_map.get(sym, "us_stock")

    return result


# ---------------------------------------------------------------------------
# Core lifecycle queries
# ---------------------------------------------------------------------------

def get_symbol_stage(
    user_id: str, symbol: str, region: str = "us",
) -> str | None:
    """Return lifecycle stage for a symbol, or None if not in lifecycle."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT stage FROM symbol_lifecycle
                WHERE user_id = :uid AND UPPER(symbol) = :sym AND region = :reg
            """), {"uid": user_id, "sym": symbol.upper().strip(), "reg": region}).fetchone()
        return str(row[0]) if row else None
    except Exception as e:
        log.warning("get_symbol_stage(%s, %s) failed: %s", user_id, symbol, e)
        return None


def get_symbol_stages_batch(
    user_id: str, symbols: list[str], region: str = "us",
) -> dict[str, str | None]:
    """Batch lookup: {symbol: stage_or_None}."""
    if not symbols:
        return {}
    try:
        eng = get_engine()
        syms = [s.upper().strip() for s in symbols]
        is_pg = eng.dialect.name != "sqlite"
        with eng.connect() as conn:
            if is_pg:
                rows = conn.execute(text("""
                    SELECT UPPER(symbol) as sym, stage FROM symbol_lifecycle
                    WHERE user_id = :uid AND UPPER(symbol) = ANY(:syms) AND region = :reg
                """), {"uid": user_id, "syms": syms, "reg": region}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(syms)))
                params = {f"s{i}": s for i, s in enumerate(syms)}
                params["uid"] = user_id
                params["reg"] = region
                rows = conn.execute(text(
                    f"SELECT UPPER(symbol) as sym, stage FROM symbol_lifecycle "
                    f"WHERE user_id = :uid AND UPPER(symbol) IN ({ph}) AND region = :reg"
                ), params).fetchall()
        stage_map = {str(r[0]): str(r[1]) for r in rows}
        return {s: stage_map.get(s) for s in syms}
    except Exception as e:
        log.warning("get_symbol_stages_batch failed: %s", e)
        return {s.upper().strip(): None for s in symbols}


def get_symbols_for_stage(
    stage: str,
    user_id: str | None = None,
    region: str = "us",
) -> list[str]:
    """
    Return symbols at a given stage.  If user_id is None, returns cross-user
    (used by scheduler for global refresh batches).
    """
    if stage not in VALID_STAGES:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if user_id:
                rows = conn.execute(text("""
                    SELECT DISTINCT symbol FROM symbol_lifecycle
                    WHERE user_id = :uid AND stage = :stage AND region = :reg
                """), {"uid": user_id, "stage": stage, "reg": region}).fetchall()
            else:
                rows = conn.execute(text("""
                    SELECT DISTINCT symbol FROM symbol_lifecycle
                    WHERE stage = :stage AND region = :reg
                """), {"stage": stage, "reg": region}).fetchall()
        return [str(r[0]).upper() for r in rows]
    except Exception as e:
        log.warning("get_symbols_for_stage(%s) failed: %s", stage, e)
        return []


def get_lifecycle_summary(
    user_id: str, region: str = "us",
) -> dict:
    """Return summary of user's lifecycle: {stage: count, symbols: [...]}."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, stage, asset_type, portfolio_weight, is_pinned
                FROM symbol_lifecycle
                WHERE user_id = :uid AND region = :reg
                ORDER BY portfolio_weight DESC NULLS LAST
            """), {"uid": user_id, "reg": region}).mappings().all()
        by_stage: dict[str, list[dict]] = {}
        for r in rows:
            stage = str(r["stage"])
            by_stage.setdefault(stage, []).append(dict(r))
        return {
            "ok": True,
            "stages": {s: len(items) for s, items in by_stage.items()},
            "symbols": by_stage,
            "total": len(rows),
        }
    except Exception as e:
        log.warning("get_lifecycle_summary(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Refresh config
# ---------------------------------------------------------------------------

def get_refresh_sources(
    stage: str, asset_type: str = "us_stock",
) -> dict[str, int]:
    """
    Return {source: max_age_hours} for a given stage and asset type.
    Filters out irrelevant sources (e.g., etf_analysis for stocks,
    consensus for ETFs).
    """
    base = dict(REFRESH_CONFIG.get(stage, {}))

    # ETFs don't need stock-specific sources
    if asset_type in ("equity_etf", "bond_etf", "cash_etf", "alternative"):
        for s in ("consensus", "forensic", "sentiment", "institutional",
                   "insider", "comps", "forward_model"):
            base.pop(s, None)

    # Stocks don't need ETF sources
    if asset_type in ("us_stock", "intl_stock"):
        for s in ("etf_analysis", "etf_constituents"):
            base.pop(s, None)

    # International stocks only get price
    if asset_type == "intl_stock":
        return {"price": base.get("price", 168)}

    # Cash ETFs only get price
    if asset_type == "cash_etf":
        return {"price": base.get("price", 168)}

    return base


# ---------------------------------------------------------------------------
# Plan-aware helpers
# ---------------------------------------------------------------------------

def _get_user_plan(user_id: str) -> str:
    """Get user's billing plan tier string.  Returns 'starter' on failure."""
    try:
        from .billing import get_user_plan
        info = get_user_plan(user_id)
        if isinstance(info, dict):
            return str(info.get("tier", "starter")).lower()
        return str(info or "starter").lower()
    except Exception:
        return "starter"


def _get_deep_covered_limit(plan: str) -> int:
    return DEEP_COVERED_LIMITS.get(plan, DEEP_COVERED_LIMITS["starter"])


def _get_covered_limit(plan: str) -> int:
    return COVERED_LIMITS.get(plan, COVERED_LIMITS["starter"])


def _get_pin_limit(plan: str) -> int:
    return PIN_LIMITS.get(plan, 0)


# ---------------------------------------------------------------------------
# Lifecycle sync — THE key function
# ---------------------------------------------------------------------------

def sync_lifecycle_from_portfolio(
    user_id: str,
    region: str = "us",
) -> dict:
    """
    Synchronize symbol_lifecycle with current portfolio_positions.

    Called after: CSV import, broker sync, position delete/update.

    Logic:
    1. Load all held symbols (qty > 0) sorted by weight descending
    2. Classify asset types (batch)
    3. Upsert into symbol_lifecycle:
       - Top-N by weight → DEEP_COVERED (respecting plan limits)
       - Next-M → COVERED (respecting plan limits)
       - Remaining holdings → TRACKED
    4. Demote sold symbols (held before, not held now) → TRACKED
    5. Never demote pinned symbols

    Returns {"ok": bool, "promoted": int, "demoted": int, ...}
    """
    uid = (user_id or "").strip()
    if not uid:
        return {"ok": False, "error": "no_user_id"}

    try:
        eng = get_engine()
        plan = _get_user_plan(uid)
        deep_limit = _get_deep_covered_limit(plan)
        covered_limit = _get_covered_limit(plan)

        with eng.connect() as conn:
            # 1. Load held symbols by weight
            pos_rows = conn.execute(text("""
                SELECT symbol,
                       COALESCE(mkt_value, 0) as mkt_value,
                       COALESCE(qty, 0) as qty
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND COALESCE(qty, 0) <> 0
                ORDER BY COALESCE(mkt_value, 0) DESC
            """), {"uid": uid}).mappings().all()

            total_value = sum(float(r.get("mkt_value") or 0) for r in pos_rows)
            held_syms: list[dict] = []
            for r in pos_rows:
                sym = str(r["symbol"]).upper().strip()
                mv = float(r.get("mkt_value") or 0)
                weight = (mv / total_value) if total_value > 0 else 0
                held_syms.append({"symbol": sym, "weight": weight})

            # Dedup
            seen: set[str] = set()
            unique_held: list[dict] = []
            for h in held_syms:
                if h["symbol"] not in seen:
                    seen.add(h["symbol"])
                    unique_held.append(h)

            # 2. Classify asset types (batch)
            all_syms = [h["symbol"] for h in unique_held]
            type_map = classify_asset_types_batch(all_syms, region)

            # 3. Assign stages based on weight + plan limits
            deep_count = 0
            covered_count = 0
            assignments: list[dict] = []

            for h in unique_held:
                sym = h["symbol"]
                weight = h["weight"]
                at = type_map.get(sym, "us_stock")

                # Cash ETFs and intl stocks max out at INDEXED
                if at in _MAX_INDEXED_TYPES:
                    assignments.append({
                        "symbol": sym, "asset_type": at,
                        "stage": "indexed", "weight": weight,
                        "reason": "portfolio_holding",
                    })
                    continue

                # DEEP_COVERED: weight >= threshold AND within plan limit
                if (weight >= DEEP_COVERED_WEIGHT_THRESHOLD
                        and deep_count < deep_limit):
                    assignments.append({
                        "symbol": sym, "asset_type": at,
                        "stage": "deep_covered", "weight": weight,
                        "reason": "portfolio_holding",
                    })
                    deep_count += 1
                # COVERED: within plan limit
                elif covered_count < covered_limit:
                    assignments.append({
                        "symbol": sym, "asset_type": at,
                        "stage": "covered", "weight": weight,
                        "reason": "portfolio_holding",
                    })
                    covered_count += 1
                # Beyond limits → TRACKED
                else:
                    assignments.append({
                        "symbol": sym, "asset_type": at,
                        "stage": "tracked", "weight": weight,
                        "reason": "portfolio_holding",
                    })

            # 4. Upsert all held symbols
            now = _now_utc()
            promoted = 0
            demoted = 0
            is_pg = eng.dialect.name != "sqlite"

            for a in assignments:
                if is_pg:
                    # PostgreSQL: INSERT ON CONFLICT UPDATE
                    conn.execute(text("""
                        INSERT INTO symbol_lifecycle
                            (user_id, symbol, region, asset_type, stage,
                             entry_reason, portfolio_weight, promoted_at, created_at)
                        VALUES (:uid, :sym, :reg, :at, :stage,
                                :reason, :weight, :now, :now)
                        ON CONFLICT (user_id, symbol, region)
                        DO UPDATE SET
                            asset_type = EXCLUDED.asset_type,
                            stage = CASE
                                WHEN symbol_lifecycle.is_pinned
                                     AND EXCLUDED.stage < symbol_lifecycle.stage
                                THEN symbol_lifecycle.stage
                                ELSE EXCLUDED.stage
                            END,
                            portfolio_weight = EXCLUDED.portfolio_weight,
                            entry_reason = EXCLUDED.entry_reason,
                            promoted_at = CASE
                                WHEN EXCLUDED.stage > symbol_lifecycle.stage
                                THEN :now ELSE symbol_lifecycle.promoted_at
                            END
                    """), {
                        "uid": uid, "sym": a["symbol"], "reg": region,
                        "at": a["asset_type"], "stage": a["stage"],
                        "reason": a["reason"], "weight": a["weight"],
                        "now": now,
                    })
                else:
                    # SQLite: check existing, then INSERT OR REPLACE
                    existing = conn.execute(text("""
                        SELECT stage, is_pinned FROM symbol_lifecycle
                        WHERE user_id = :uid AND symbol = :sym AND region = :reg
                    """), {"uid": uid, "sym": a["symbol"], "reg": region}).fetchone()

                    new_stage = a["stage"]
                    if existing:
                        old_stage = str(existing[0])
                        is_pinned = bool(existing[1])
                        # Don't demote pinned symbols
                        if is_pinned and _STAGE_ORDER.get(new_stage, 0) < _STAGE_ORDER.get(old_stage, 0):
                            new_stage = old_stage
                        if _STAGE_ORDER.get(new_stage, 0) > _STAGE_ORDER.get(old_stage, 0):
                            promoted += 1
                        elif _STAGE_ORDER.get(new_stage, 0) < _STAGE_ORDER.get(old_stage, 0):
                            demoted += 1

                    conn.execute(text("""
                        INSERT OR REPLACE INTO symbol_lifecycle
                            (user_id, symbol, region, asset_type, stage,
                             entry_reason, portfolio_weight, promoted_at, created_at)
                        VALUES (:uid, :sym, :reg, :at, :stage,
                                :reason, :weight, :now, :now)
                    """), {
                        "uid": uid, "sym": a["symbol"], "reg": region,
                        "at": a["asset_type"], "stage": new_stage,
                        "reason": a["reason"], "weight": a["weight"],
                        "now": now,
                    })

            # 5. Demote sold symbols (in lifecycle but not held) → TRACKED
            #    Skip pinned symbols
            held_set = {a["symbol"] for a in assignments}
            existing_rows = conn.execute(text("""
                SELECT symbol, stage, is_pinned FROM symbol_lifecycle
                WHERE user_id = :uid AND region = :reg
                  AND stage IN ('covered', 'deep_covered')
            """), {"uid": uid, "reg": region}).fetchall()

            for r in existing_rows:
                sym = str(r[0]).upper()
                is_pinned = bool(r[2])
                if sym not in held_set and not is_pinned:
                    conn.execute(text("""
                        UPDATE symbol_lifecycle
                        SET stage = 'tracked',
                            portfolio_weight = NULL,
                            entry_reason = 'sold'
                        WHERE user_id = :uid AND symbol = :sym AND region = :reg
                    """), {"uid": uid, "sym": sym, "reg": region})
                    demoted += 1

            conn.commit()

        log.info(
            "sync_lifecycle: user=%s held=%d deep=%d covered=%d "
            "promoted=%d demoted=%d plan=%s",
            uid, len(unique_held), deep_count, covered_count,
            promoted, demoted, plan,
        )
        return {
            "ok": True,
            "held": len(unique_held),
            "deep_covered": deep_count,
            "covered": covered_count,
            "promoted": promoted,
            "demoted": demoted,
            "plan": plan,
        }

    except Exception as e:
        log.exception("sync_lifecycle_from_portfolio(%s) failed: %s", uid, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Pin / unpin (Pro+ manual promotion)
# ---------------------------------------------------------------------------

def pin_symbol(
    user_id: str, symbol: str, region: str = "us",
) -> dict:
    """Pin a symbol to DEEP_COVERED.  Respects plan pin limits."""
    uid = (user_id or "").strip()
    sym = symbol.upper().strip()
    if not uid or not sym:
        return {"ok": False, "error": "missing_user_or_symbol"}

    plan = _get_user_plan(uid)
    pin_limit = _get_pin_limit(plan)
    if pin_limit <= 0:
        return {"ok": False, "error": "plan_does_not_allow_pins", "plan": plan}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Count existing pins
            row = conn.execute(text("""
                SELECT COUNT(*) FROM symbol_lifecycle
                WHERE user_id = :uid AND region = :reg AND is_pinned = TRUE
            """), {"uid": uid, "reg": region}).fetchone()
            current_pins = int(row[0]) if row else 0

            if current_pins >= pin_limit:
                return {"ok": False, "error": "pin_limit_reached",
                        "limit": pin_limit, "current": current_pins}

            # Upsert with pin
            at = classify_asset_type(sym, region)
            now = _now_utc()
            is_pg = eng.dialect.name != "sqlite"

            if is_pg:
                conn.execute(text("""
                    INSERT INTO symbol_lifecycle
                        (user_id, symbol, region, asset_type, stage,
                         is_pinned, entry_reason, promoted_at, created_at)
                    VALUES (:uid, :sym, :reg, :at, 'deep_covered',
                            TRUE, 'user_pin', :now, :now)
                    ON CONFLICT (user_id, symbol, region)
                    DO UPDATE SET
                        stage = 'deep_covered',
                        is_pinned = TRUE,
                        promoted_at = :now
                """), {"uid": uid, "sym": sym, "reg": region, "at": at, "now": now})
            else:
                conn.execute(text("""
                    INSERT OR REPLACE INTO symbol_lifecycle
                        (user_id, symbol, region, asset_type, stage,
                         is_pinned, entry_reason, promoted_at, created_at)
                    VALUES (:uid, :sym, :reg, :at, 'deep_covered',
                            1, 'user_pin', :now, :now)
                """), {"uid": uid, "sym": sym, "reg": region, "at": at, "now": now})

            conn.commit()
        return {"ok": True, "symbol": sym, "stage": "deep_covered", "pinned": True}
    except Exception as e:
        log.warning("pin_symbol(%s, %s) failed: %s", uid, sym, e)
        return {"ok": False, "error": str(e)}


def unpin_symbol(
    user_id: str, symbol: str, region: str = "us",
) -> dict:
    """Unpin a symbol.  It will be re-evaluated on next sync."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE symbol_lifecycle
                SET is_pinned = FALSE
                WHERE user_id = :uid AND UPPER(symbol) = :sym AND region = :reg
            """), {"uid": user_id, "sym": symbol.upper().strip(), "reg": region})
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.warning("unpin_symbol failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Add tracked symbols (watchlist, screener ideas, gap-fill)
# ---------------------------------------------------------------------------

def add_tracked_symbols(
    user_id: str,
    symbols: list[str],
    region: str = "us",
    reason: str = "watchlist",
) -> dict:
    """
    Add symbols to TRACKED stage (watchlist, screener ideas, gap-fill).
    Respects plan limits.  Won't demote already-held symbols.
    """
    uid = (user_id or "").strip()
    if not uid or not symbols:
        return {"ok": True, "added": 0}

    plan = _get_user_plan(uid)
    tracked_limit = TRACKED_LIMITS.get(plan, 10)

    try:
        eng = get_engine()
        type_map = classify_asset_types_batch(symbols, region)
        now = _now_utc()
        is_pg = eng.dialect.name != "sqlite"
        added = 0

        with eng.connect() as conn:
            # Count existing tracked (non-held) symbols
            row = conn.execute(text("""
                SELECT COUNT(*) FROM symbol_lifecycle
                WHERE user_id = :uid AND region = :reg
                  AND stage = 'tracked'
                  AND entry_reason NOT IN ('portfolio_holding', 'sold')
            """), {"uid": uid, "reg": region}).fetchone()
            current_tracked = int(row[0]) if row else 0

            for sym_raw in symbols:
                sym = sym_raw.upper().strip()
                if not sym:
                    continue
                if current_tracked + added >= tracked_limit:
                    break

                at = type_map.get(sym, "us_stock")

                # Don't overwrite higher stages
                existing = conn.execute(text("""
                    SELECT stage FROM symbol_lifecycle
                    WHERE user_id = :uid AND symbol = :sym AND region = :reg
                """), {"uid": uid, "sym": sym, "reg": region}).fetchone()

                if existing:
                    old_stage = str(existing[0])
                    if _STAGE_ORDER.get(old_stage, 0) >= _STAGE_ORDER["tracked"]:
                        continue  # already at tracked or higher

                if is_pg:
                    conn.execute(text("""
                        INSERT INTO symbol_lifecycle
                            (user_id, symbol, region, asset_type, stage,
                             entry_reason, created_at)
                        VALUES (:uid, :sym, :reg, :at, 'tracked', :reason, :now)
                        ON CONFLICT (user_id, symbol, region) DO NOTHING
                    """), {"uid": uid, "sym": sym, "reg": region,
                           "at": at, "reason": reason, "now": now})
                else:
                    conn.execute(text("""
                        INSERT OR IGNORE INTO symbol_lifecycle
                            (user_id, symbol, region, asset_type, stage,
                             entry_reason, created_at)
                        VALUES (:uid, :sym, :reg, :at, 'tracked', :reason, :now)
                    """), {"uid": uid, "sym": sym, "reg": region,
                           "at": at, "reason": reason, "now": now})
                added += 1

            conn.commit()
        return {"ok": True, "added": added, "limit": tracked_limit}
    except Exception as e:
        log.warning("add_tracked_symbols failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Backward-compat helpers (used by redirected old modules)
# ---------------------------------------------------------------------------

def get_coverage_tier_compat(
    user_id: str, symbol: str, region: str = "us",
) -> str | None:
    """
    Backward-compatible mapping from lifecycle stage to old coverage tier.
    Used by coverage_manager.py redirect.
    """
    stage = get_symbol_stage(user_id, symbol, region)
    if stage is None:
        return None
    return {
        "deep_covered": "active_coverage",
        "covered": "watching",
        "tracked": "discovery",
        "indexed": None,
    }.get(stage)


def get_hot_symbols_compat(region: str = "us") -> list[str]:
    """Backward-compatible: deep_covered + covered = Hot."""
    return (
        get_symbols_for_stage("deep_covered", region=region)
        + get_symbols_for_stage("covered", region=region)
    )


def get_warm_symbols_compat(region: str = "us") -> list[str]:
    """Backward-compatible: tracked = Warm."""
    return get_symbols_for_stage("tracked", region=region)


def get_cold_symbols_compat(
    top_n: int = 50, region: str = "us",
) -> list[str]:
    """Backward-compatible: indexed = Cold (capped at top_n)."""
    syms = get_symbols_for_stage("indexed", region=region)
    return syms[:top_n]


# ---------------------------------------------------------------------------
# Invalidate cache (for tests)
# ---------------------------------------------------------------------------

def invalidate_lifecycle_cache() -> None:
    """Placeholder for future caching."""
    pass
