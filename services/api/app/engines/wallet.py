# app/engines/wallet.py
"""
Wallet engine — pay-per-use USD wallet + monthly Pro free-run bundle.

Model (Phase 7.45):
  - Every on-demand Lead Analyst analysis costs $5 (500 cents).
  - Pro subscribers get 20 free analyses/month (non-stacking; resets on each
    Stripe invoice.paid). Free runs consumed before wallet balance.
  - Starter has no free runs — must top up.
  - Wallet balance is denominated in USD cents (integer). Any $ amount
    ≥ $5 can be topped up via Stripe Checkout with custom price_data.
  - All operations are atomic via UPDATE ... RETURNING so concurrent
    debits can't oversell.

Public API:
  get_wallet(user_id) -> dict
  get_balance_cents(user_id) -> int
  ensure_wallet_row(user_id) -> None
  debit_analysis_or_402(user_id, ref_id, metadata) -> dict  [raises HTTPException 402]
  refund_debit(user_id, ref_id, reason) -> dict
  credit_wallet(user_id, cents, reason, ref_type, ref_id, metadata) -> dict
  grant_monthly_free_runs(user_id, count) -> dict
  get_ledger(user_id, limit) -> list[dict]

Flag: WALLET_ENFORCEMENT_ENABLED=0 bypasses all debit checks. Infra still
runs (balance query, ledger writes) so we can dark-launch the feature.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Pricing: $5 per on-demand analysis.
ANALYSIS_COST_CENTS = 500

# Subscription tier → free-runs-per-month cap.
# Pro gets 20 analyses/month included. Starter gets 0. Legacy "investor" maps to pro.
# Pro Plus is parked for now (plan mentions it as future tier).
TIER_FREE_RUNS = {
    "starter": 0,
    "pro": 20,
    "investor": 20,  # legacy alias for pro
    "advisor": 20,   # current advisor tier maps to Pro allotment until Pro Plus ships
}

# Minimum / maximum wallet top-up per Stripe Checkout session.
MIN_TOPUP_CENTS = 500     # $5
MAX_TOPUP_CENTS = 50000   # $500


def _enforcement_enabled() -> bool:
    return os.getenv("WALLET_ENFORCEMENT_ENABLED", "1").lower() not in {"0", "false", "no"}


def _is_sqlite() -> bool:
    try:
        return get_engine().dialect.name == "sqlite"
    except Exception:
        return False


def _now_expr() -> str:
    return "CURRENT_TIMESTAMP" if _is_sqlite() else "now()"


def _json_dump(value: Any) -> Any:
    """Serialize metadata; Postgres JSONB and SQLite TEXT both accept a string."""
    if value is None:
        return None
    try:
        return json.dumps(value)
    except Exception:
        return None


def _parse_metadata(raw: Any) -> Optional[dict]:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return None
    return None


# ---------------------------------------------------------------------------
# Row management
# ---------------------------------------------------------------------------

def ensure_wallet_row(user_id: str) -> None:
    """Create a zero-balance wallet row if one doesn't already exist. Idempotent."""
    if not user_id:
        return
    try:
        eng = get_engine()
        now_expr = _now_expr()
        with eng.begin() as conn:
            if _is_sqlite():
                conn.execute(
                    text(f"""
                        INSERT OR IGNORE INTO user_wallet
                            (user_id, balance_cents, monthly_free_runs, updated_at)
                        VALUES (:uid, 0, 0, {now_expr})
                    """),
                    {"uid": user_id},
                )
            else:
                conn.execute(
                    text(f"""
                        INSERT INTO user_wallet
                            (user_id, balance_cents, monthly_free_runs, updated_at)
                        VALUES (:uid, 0, 0, {now_expr})
                        ON CONFLICT (user_id) DO NOTHING
                    """),
                    {"uid": user_id},
                )
    except Exception as e:
        log.warning("ensure_wallet_row(%s) failed: %s", user_id, e)


def get_wallet(user_id: str) -> dict:
    """Return a wallet snapshot. Creates a zero-balance row on first read."""
    ensure_wallet_row(user_id)
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT balance_cents, monthly_free_runs, last_refill_ts,
                           lifetime_topped_up_cents, lifetime_spent_cents
                    FROM user_wallet
                    WHERE user_id = :uid
                    LIMIT 1
                """),
                {"uid": user_id},
            ).fetchone()
        if row is None:
            return _empty_wallet()
        d = dict(row._mapping)
        balance = int(d.get("balance_cents") or 0)
        free_runs = int(d.get("monthly_free_runs") or 0)
        return {
            "balance_cents": balance,
            "balance_usd": round(balance / 100.0, 2),
            "monthly_free_runs": free_runs,
            "last_refill_ts": str(d["last_refill_ts"]) if d.get("last_refill_ts") else None,
            "lifetime_topped_up_cents": int(d.get("lifetime_topped_up_cents") or 0),
            "lifetime_spent_cents": int(d.get("lifetime_spent_cents") or 0),
            "analysis_cost_cents": ANALYSIS_COST_CENTS,
            "enforcement_enabled": _enforcement_enabled(),
        }
    except Exception as e:
        log.warning("get_wallet(%s) failed: %s", user_id, e)
        return _empty_wallet()


def get_balance_cents(user_id: str) -> int:
    wallet = get_wallet(user_id)
    return int(wallet.get("balance_cents") or 0)


def _empty_wallet() -> dict:
    return {
        "balance_cents": 0,
        "balance_usd": 0.0,
        "monthly_free_runs": 0,
        "last_refill_ts": None,
        "lifetime_topped_up_cents": 0,
        "lifetime_spent_cents": 0,
        "analysis_cost_cents": ANALYSIS_COST_CENTS,
        "enforcement_enabled": _enforcement_enabled(),
    }


# ---------------------------------------------------------------------------
# Ledger write helper
# ---------------------------------------------------------------------------

def _write_ledger(
    conn,
    user_id: str,
    delta_cents: int,
    free_runs_delta: int,
    balance_after: int,
    free_runs_after: int,
    reason: str,
    ref_type: Optional[str],
    ref_id: Optional[str],
    metadata: Optional[dict],
) -> None:
    now_expr = _now_expr()
    conn.execute(
        text(f"""
            INSERT INTO wallet_ledger
                (user_id, ts, delta_cents, free_runs_delta, balance_cents_after,
                 free_runs_after, reason, ref_type, ref_id, metadata)
            VALUES (:uid, {now_expr}, :delta, :frd, :bal, :fra, :reason, :rtype, :rid, :meta)
        """),
        {
            "uid": user_id,
            "delta": int(delta_cents),
            "frd": int(free_runs_delta),
            "bal": int(balance_after),
            "fra": int(free_runs_after),
            "reason": reason,
            "rtype": ref_type,
            "rid": ref_id,
            "meta": _json_dump(metadata),
        },
    )


# ---------------------------------------------------------------------------
# Debit on analysis (with 402 on insufficient balance + free runs)
# ---------------------------------------------------------------------------

def debit_analysis_or_402(
    user_id: str,
    ref_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> dict:
    """
    Consume one analysis' worth of cost from the user's wallet.

    Order of precedence:
      1. If user has monthly_free_runs > 0 → decrement by 1, no wallet touch.
      2. Else if balance_cents >= ANALYSIS_COST_CENTS → decrement balance.
      3. Else → raise HTTPException(402) with shortfall + top-up URL.

    Returns a dict describing what was consumed:
      {"charged": "free_run"|"wallet", "balance_cents": int, "free_runs_remaining": int, ...}

    When WALLET_ENFORCEMENT_ENABLED=0, this function returns a no-op dict
    without touching the wallet.
    """
    ensure_wallet_row(user_id)

    if not _enforcement_enabled():
        wallet = get_wallet(user_id)
        return {
            "charged": "disabled",
            "balance_cents": wallet["balance_cents"],
            "free_runs_remaining": wallet["monthly_free_runs"],
        }

    eng = get_engine()
    now_expr = _now_expr()
    with eng.begin() as conn:
        # Step 1: try to consume a free run atomically.
        row = conn.execute(
            text(f"""
                UPDATE user_wallet
                SET monthly_free_runs = monthly_free_runs - 1,
                    updated_at = {now_expr}
                WHERE user_id = :uid AND monthly_free_runs > 0
                RETURNING balance_cents, monthly_free_runs
            """),
            {"uid": user_id},
        ).fetchone()
        if row is not None:
            d = dict(row._mapping)
            balance = int(d["balance_cents"])
            free_runs = int(d["monthly_free_runs"])
            _write_ledger(
                conn, user_id,
                delta_cents=0, free_runs_delta=-1,
                balance_after=balance, free_runs_after=free_runs,
                reason="debit_analysis_free",
                ref_type="analysis", ref_id=ref_id, metadata=metadata,
            )
            log.info("wallet debit free_run user=%s ref=%s free_runs_after=%d", user_id, ref_id, free_runs)
            return {
                "charged": "free_run",
                "cost_cents": 0,
                "balance_cents": balance,
                "free_runs_remaining": free_runs,
            }

        # Step 2: try wallet debit atomically.
        row = conn.execute(
            text(f"""
                UPDATE user_wallet
                SET balance_cents = balance_cents - :cost,
                    lifetime_spent_cents = lifetime_spent_cents + :cost,
                    updated_at = {now_expr}
                WHERE user_id = :uid AND balance_cents >= :cost
                RETURNING balance_cents, monthly_free_runs
            """),
            {"uid": user_id, "cost": ANALYSIS_COST_CENTS},
        ).fetchone()
        if row is not None:
            d = dict(row._mapping)
            balance = int(d["balance_cents"])
            free_runs = int(d["monthly_free_runs"])
            _write_ledger(
                conn, user_id,
                delta_cents=-ANALYSIS_COST_CENTS, free_runs_delta=0,
                balance_after=balance, free_runs_after=free_runs,
                reason="debit_analysis",
                ref_type="analysis", ref_id=ref_id, metadata=metadata,
            )
            log.info(
                "wallet debit analysis user=%s ref=%s cost=%d balance_after=%d",
                user_id, ref_id, ANALYSIS_COST_CENTS, balance,
            )
            return {
                "charged": "wallet",
                "cost_cents": ANALYSIS_COST_CENTS,
                "balance_cents": balance,
                "free_runs_remaining": free_runs,
            }

    # Step 3: insufficient on both counters → 402.
    snapshot = get_wallet(user_id)
    raise HTTPException(
        status_code=402,
        detail={
            "code": "insufficient_balance",
            "message": f"${ANALYSIS_COST_CENTS / 100:.0f} required for this analysis.",
            "required_cents": ANALYSIS_COST_CENTS,
            "balance_cents": snapshot["balance_cents"],
            "free_runs_remaining": snapshot["monthly_free_runs"],
            "topup_url": "/wallet/topup",
        },
    )


# ---------------------------------------------------------------------------
# Phase 7.51 — per-symbol coverage (Option A bundle)
# ---------------------------------------------------------------------------
#
# Once a user has paid for analysis on a symbol (debit_analysis or
# debit_analysis_free), they get *coverage* on that symbol for COVERAGE_DAYS.
# During the coverage window:
#   - Re-running deep-analysis on the symbol is FREE (no second debit)
#   - Tools that drill into the symbol (forensic, peer, valuation) are FREE
#   - Chat about the symbol is FREE (chat is unmetered today anyway)
#
# A debit that was subsequently REFUNDED does NOT count as coverage —
# the user never received the analysis they paid for.
#
# This is the "$5 buys 30 days of NVDA" bundle model. It avoids the trap
# of nickel-and-diming users for tool drill-downs after they've already
# paid for the symbol.

COVERAGE_DAYS_DEFAULT = 30


def is_symbol_covered(user_id: str, symbol: str, days: int = COVERAGE_DAYS_DEFAULT) -> bool:
    """True if the user has an active (un-refunded) analysis debit on this
    symbol within the last `days` days.

    Used by:
      - /analyst/deep-dive/run to skip per-symbol debit on re-analyses
      - copilot_tools.py forensic/peer/valuation to skip the tool gate
    """
    sym = (symbol or "").upper().strip()
    uid = (user_id or "").strip()
    if not sym or not uid:
        return False

    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(max(1, days)))
        with eng.connect() as conn:
            if is_pg:
                row = conn.execute(text("""
                    SELECT 1 FROM wallet_ledger d
                    WHERE d.user_id = :uid
                      AND d.reason IN ('debit_analysis', 'debit_analysis_free')
                      AND d.ts >= :cutoff
                      AND d.metadata->>'symbol' = :sym
                      AND NOT EXISTS (
                        SELECT 1 FROM wallet_ledger r
                        WHERE r.user_id = d.user_id
                          AND r.ref_id = d.ref_id
                          AND r.reason LIKE 'refund_%'
                      )
                    LIMIT 1
                """), {"uid": uid, "cutoff": cutoff, "sym": sym}).fetchone()
            else:
                row = conn.execute(text("""
                    SELECT 1 FROM wallet_ledger d
                    WHERE d.user_id = :uid
                      AND d.reason IN ('debit_analysis', 'debit_analysis_free')
                      AND d.ts >= :cutoff
                      AND json_extract(d.metadata, '$.symbol') = :sym
                      AND NOT EXISTS (
                        SELECT 1 FROM wallet_ledger r
                        WHERE r.user_id = d.user_id
                          AND r.ref_id = d.ref_id
                          AND r.reason LIKE 'refund_%'
                      )
                    LIMIT 1
                """), {"uid": uid, "cutoff": cutoff.isoformat(), "sym": sym}).fetchone()
        return row is not None
    except Exception as e:
        log.warning("is_symbol_covered(%s, %s) failed: %s", uid, sym, e)
        # Fail-closed: when the coverage check itself errors, treat as uncovered.
        # Better to over-bill once than to over-debit ten times due to a stale
        # ledger query. The user can dispute.
        return False


def mark_covered_reanalysis(
    user_id: str,
    symbol: str,
    ref_id: str,
    metadata: dict | None = None,
) -> dict:
    """Write a $0 ledger row marking a free re-analysis under the symbol's
    active coverage window. Used for telemetry / wallet-history transparency
    so the user can see in /settings/wallet that NVDA re-ran for free."""
    ensure_wallet_row(user_id)
    eng = get_engine()
    try:
        with eng.begin() as conn:
            row = conn.execute(
                text("SELECT balance_cents, monthly_free_runs FROM user_wallet WHERE user_id = :uid"),
                {"uid": user_id},
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "wallet row missing"}
            d = dict(row._mapping)
            balance = int(d["balance_cents"])
            free_runs = int(d["monthly_free_runs"])
            _write_ledger(
                conn, user_id,
                delta_cents=0, free_runs_delta=0,
                balance_after=balance, free_runs_after=free_runs,
                reason="covered_reanalysis",
                ref_type="analysis",
                ref_id=ref_id,
                metadata={**(metadata or {}), "symbol": (symbol or "").upper()},
            )
        return {"ok": True}
    except Exception as e:
        log.warning("mark_covered_reanalysis(%s, %s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Refunds (on analysis failure)
# ---------------------------------------------------------------------------

def refund_debit(
    user_id: str,
    ref_id: str,
    reason: str = "refund_error",
    metadata: Optional[dict] = None,
) -> dict:
    """
    Refund the most recent analysis debit for the given ref_id.
    Finds the matching ledger row, reverses its effect on balance + free_runs,
    and writes a compensating ledger entry.

    Idempotent: if no matching open debit exists (or has already been refunded),
    this is a no-op that returns {"ok": True, "refunded": False}.
    """
    if not ref_id:
        return {"ok": False, "error": "ref_id required"}

    ensure_wallet_row(user_id)
    eng = get_engine()
    try:
        with eng.begin() as conn:
            # Find the debit ledger entry matching this ref_id.
            row = conn.execute(
                text("""
                    SELECT id, delta_cents, free_runs_delta, reason
                    FROM wallet_ledger
                    WHERE user_id = :uid AND ref_id = :rid
                      AND reason IN ('debit_analysis', 'debit_analysis_free')
                    ORDER BY ts DESC
                    LIMIT 1
                """),
                {"uid": user_id, "rid": ref_id},
            ).fetchone()
            if row is None:
                return {"ok": True, "refunded": False, "note": "no debit to refund"}
            d = dict(row._mapping)

            # Check idempotency: has this ref_id already been refunded?
            already = conn.execute(
                text("""
                    SELECT 1 FROM wallet_ledger
                    WHERE user_id = :uid AND ref_id = :rid AND reason = :reason
                    LIMIT 1
                """),
                {"uid": user_id, "rid": ref_id, "reason": reason},
            ).fetchone()
            if already is not None:
                return {"ok": True, "refunded": False, "note": "already refunded"}

            # Reverse the debit. delta_cents was negative → add back. free_runs_delta was -1 → add back.
            reverse_cents = -int(d["delta_cents"])       # e.g. -(-500) = +500
            reverse_free  = -int(d["free_runs_delta"])    # e.g. -(-1)   = +1
            if reverse_cents == 0 and reverse_free == 0:
                return {"ok": True, "refunded": False, "note": "zero-value debit"}

            now_expr = _now_expr()
            upd = conn.execute(
                text(f"""
                    UPDATE user_wallet
                    SET balance_cents = balance_cents + :c,
                        monthly_free_runs = monthly_free_runs + :f,
                        lifetime_spent_cents = CASE
                            WHEN lifetime_spent_cents - :c_abs < 0 THEN 0
                            ELSE lifetime_spent_cents - :c_abs
                        END,
                        updated_at = {now_expr}
                    WHERE user_id = :uid
                    RETURNING balance_cents, monthly_free_runs
                """),
                {"uid": user_id, "c": reverse_cents, "f": reverse_free,
                 "c_abs": abs(reverse_cents)},
            ).fetchone()
            if upd is None:
                return {"ok": False, "error": "wallet row missing"}
            updd = dict(upd._mapping)
            bal = int(updd["balance_cents"])
            fra = int(updd["monthly_free_runs"])
            _write_ledger(
                conn, user_id,
                delta_cents=reverse_cents,
                free_runs_delta=reverse_free,
                balance_after=bal,
                free_runs_after=fra,
                reason=reason,
                ref_type="analysis",
                ref_id=ref_id,
                metadata=metadata,
            )
            log.info("wallet refund user=%s ref=%s reverse_cents=%d reverse_free=%d",
                     user_id, ref_id, reverse_cents, reverse_free)
            return {
                "ok": True,
                "refunded": True,
                "reversed_cents": reverse_cents,
                "reversed_free_runs": reverse_free,
                "balance_cents": bal,
            }
    except Exception as e:
        log.exception("refund_debit(%s, %s) failed: %s", user_id, ref_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Credits (top-up via Stripe, admin grant)
# ---------------------------------------------------------------------------

def credit_wallet(
    user_id: str,
    cents: int,
    reason: str,
    ref_type: Optional[str] = None,
    ref_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> dict:
    """
    Credit cents to user's wallet. Used on Stripe top-up webhook + admin grants.
    Idempotent via ref_id: if a ledger row with the same (ref_type, ref_id)
    and reason already exists, returns {"ok": True, "duplicate": True}.
    """
    if cents <= 0:
        return {"ok": False, "error": f"cents must be positive (got {cents})"}

    ensure_wallet_row(user_id)
    eng = get_engine()
    try:
        with eng.begin() as conn:
            # Idempotency check: same ref already credited?
            if ref_id:
                already = conn.execute(
                    text("""
                        SELECT balance_cents_after
                        FROM wallet_ledger
                        WHERE user_id = :uid AND reason = :reason
                          AND ref_type = :rtype AND ref_id = :rid
                        LIMIT 1
                    """),
                    {"uid": user_id, "reason": reason, "rtype": ref_type, "rid": ref_id},
                ).fetchone()
                if already is not None:
                    bal = int(dict(already._mapping)["balance_cents_after"])
                    log.info("credit_wallet idempotent skip user=%s ref=%s/%s", user_id, ref_type, ref_id)
                    return {"ok": True, "duplicate": True, "balance_cents": bal}

            now_expr = _now_expr()
            upd = conn.execute(
                text(f"""
                    UPDATE user_wallet
                    SET balance_cents = balance_cents + :c,
                        lifetime_topped_up_cents = lifetime_topped_up_cents + :c,
                        updated_at = {now_expr}
                    WHERE user_id = :uid
                    RETURNING balance_cents, monthly_free_runs
                """),
                {"uid": user_id, "c": int(cents)},
            ).fetchone()
            if upd is None:
                return {"ok": False, "error": "wallet row missing"}
            d = dict(upd._mapping)
            bal = int(d["balance_cents"])
            fra = int(d["monthly_free_runs"])
            _write_ledger(
                conn, user_id,
                delta_cents=int(cents),
                free_runs_delta=0,
                balance_after=bal,
                free_runs_after=fra,
                reason=reason,
                ref_type=ref_type,
                ref_id=ref_id,
                metadata=metadata,
            )
            log.info("wallet credit user=%s cents=%d reason=%s ref=%s balance_after=%d",
                     user_id, cents, reason, ref_id, bal)
            return {"ok": True, "credited_cents": cents, "balance_cents": bal}
    except Exception as e:
        log.exception("credit_wallet(%s, %d) failed: %s", user_id, cents, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Monthly Pro free-run grant (called on Stripe invoice.paid)
# ---------------------------------------------------------------------------

def grant_monthly_free_runs(
    user_id: str,
    count: int,
    ref_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> dict:
    """
    Refill a user's monthly_free_runs up to `count`. Non-stacking: if they
    already have ≥ count remaining, this is a no-op.

    Called from Stripe webhook `invoice.paid` based on the subscription tier.
    Idempotent — multiple invoices in the same billing cycle won't exceed the cap.
    """
    if count <= 0:
        return {"ok": False, "error": "count must be positive"}

    ensure_wallet_row(user_id)
    eng = get_engine()
    try:
        with eng.begin() as conn:
            # Read current state to compute delta.
            row = conn.execute(
                text("SELECT balance_cents, monthly_free_runs FROM user_wallet WHERE user_id = :uid"),
                {"uid": user_id},
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "wallet row missing"}
            d = dict(row._mapping)
            current = int(d["monthly_free_runs"])
            balance = int(d["balance_cents"])
            if current >= count:
                # No-op; already at or above cap. Still write an audit entry for traceability.
                _write_ledger(
                    conn, user_id,
                    delta_cents=0, free_runs_delta=0,
                    balance_after=balance, free_runs_after=current,
                    reason="refill_monthly_noop",
                    ref_type="stripe_invoice", ref_id=ref_id, metadata=metadata,
                )
                return {"ok": True, "granted": 0, "free_runs": current, "noop": True}

            delta = count - current
            now_expr = _now_expr()
            upd = conn.execute(
                text(f"""
                    UPDATE user_wallet
                    SET monthly_free_runs = :cap,
                        last_refill_ts = {now_expr},
                        updated_at = {now_expr}
                    WHERE user_id = :uid
                    RETURNING balance_cents, monthly_free_runs
                """),
                {"uid": user_id, "cap": count},
            ).fetchone()
            d2 = dict(upd._mapping)
            bal2 = int(d2["balance_cents"])
            fra2 = int(d2["monthly_free_runs"])
            _write_ledger(
                conn, user_id,
                delta_cents=0,
                free_runs_delta=delta,
                balance_after=bal2,
                free_runs_after=fra2,
                reason="refill_monthly",
                ref_type="stripe_invoice",
                ref_id=ref_id,
                metadata=metadata,
            )
            log.info("wallet refill user=%s cap=%d delta=%d", user_id, count, delta)
            return {"ok": True, "granted": delta, "free_runs": fra2}
    except Exception as e:
        log.exception("grant_monthly_free_runs(%s, %d) failed: %s", user_id, count, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Ledger history
# ---------------------------------------------------------------------------

def get_ledger(user_id: str, limit: int = 50) -> list[dict]:
    """Return most recent ledger rows for a user (newest first)."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, ts, delta_cents, free_runs_delta, balance_cents_after,
                           free_runs_after, reason, ref_type, ref_id, metadata
                    FROM wallet_ledger
                    WHERE user_id = :uid
                    ORDER BY ts DESC, id DESC
                    LIMIT :lim
                """),
                {"uid": user_id, "lim": int(max(1, min(limit, 500)))},
            ).fetchall()
        out: list[dict] = []
        for r in rows:
            d = dict(r._mapping)
            out.append({
                "id": int(d["id"]),
                "ts": str(d["ts"]),
                "delta_cents": int(d["delta_cents"]),
                "free_runs_delta": int(d["free_runs_delta"]),
                "balance_cents_after": int(d["balance_cents_after"]),
                "free_runs_after": int(d["free_runs_after"]),
                "reason": d["reason"],
                "ref_type": d.get("ref_type"),
                "ref_id": d.get("ref_id"),
                "metadata": _parse_metadata(d.get("metadata")),
            })
        return out
    except Exception as e:
        log.warning("get_ledger(%s) failed: %s", user_id, e)
        return []
