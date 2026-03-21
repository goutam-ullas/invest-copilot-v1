"""Action Loop Engine — closes the recommendation → action → confirmation loop.

Converts portfolio review actions into persistent, trackable action items.
Users confirm actions via UI (Done/Skip buttons) or auto-detect via broker sync.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ACTION_LOOP_ENABLED = os.getenv("ACTION_LOOP_ENABLED", "1").lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _action_hash(user_id: str, action_type: str, symbol: str | None, severity: str | None) -> str:
    """Stable dedup key for an action item."""
    raw = f"{user_id}:{action_type}:{symbol or ''}:{severity or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Create action items from a portfolio review result
# ---------------------------------------------------------------------------

def create_action_items_from_review(user_id: str, review_result: dict) -> dict:
    """
    Takes the output of generate_portfolio_review() and persists unique
    action items. Deduplicates by source_hash so re-running review
    doesn't create duplicates.

    Returns {"ok": bool, "created": int, "skipped_duplicates": int}.
    """
    if not ACTION_LOOP_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    actions = review_result.get("actions") or []
    if not actions:
        return {"ok": True, "created": 0, "skipped_duplicates": 0}

    try:
        eng = get_engine()
        created = 0
        skipped = 0

        with eng.connect() as conn:
            for a in actions:
                action_type = a.get("action_category") or a.get("action_type") or "review"
                symbol = a.get("symbol")
                severity = a.get("severity")
                urgency = a.get("urgency") or "when_convenient"
                description = a.get("description") or a.get("action") or ""
                sh = _action_hash(user_id, action_type, symbol, severity)

                # Check for existing (dedup)
                existing = conn.execute(text(
                    "SELECT action_id FROM action_items "
                    "WHERE user_id = :uid AND source_hash = :sh AND status = 'pending'"
                ), {"uid": user_id, "sh": sh}).fetchone()

                if existing:
                    skipped += 1
                    continue

                action_data = {
                    k: a.get(k)
                    for k in (
                        "current_weight_pct", "target_weight_pct",
                        "trim_value", "trim_pct", "buy_value",
                        "explanation", "tradeoff",
                    )
                    if a.get(k) is not None
                }

                conn.execute(text("""
                    INSERT INTO action_items
                      (action_id, user_id, source, source_hash, action_type,
                       symbol, description, action_data_json, urgency, status,
                       price_at_creation, created_at)
                    VALUES
                      (:aid, :uid, 'portfolio_review', :sh, :atype,
                       :sym, :desc, :adata, :urg, 'pending',
                       :price, :now)
                """), {
                    "aid": str(uuid.uuid4()),
                    "uid": user_id,
                    "sh": sh,
                    "atype": action_type,
                    "sym": symbol,
                    "desc": description,
                    "adata": json.dumps(action_data),
                    "urg": urgency,
                    "price": a.get("price_at_creation"),
                    "now": _now_iso(),
                })
                created += 1

            conn.commit()

        return {"ok": True, "created": created, "skipped_duplicates": skipped}
    except Exception as e:
        log.exception("create_action_items_from_review failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# List action items
# ---------------------------------------------------------------------------

def list_actions(user_id: str, status: str | None = None, limit: int = 20) -> dict:
    """Returns {"ok": bool, "items": [...]}."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if status:
                rows = conn.execute(text(
                    "SELECT * FROM action_items "
                    "WHERE user_id = :uid AND status = :st "
                    "ORDER BY created_at DESC LIMIT :lim"
                ), {"uid": user_id, "st": status, "lim": limit}).fetchall()
            else:
                rows = conn.execute(text(
                    "SELECT * FROM action_items "
                    "WHERE user_id = :uid "
                    "ORDER BY CASE status "
                    "  WHEN 'pending' THEN 0 "
                    "  WHEN 'completed' THEN 1 "
                    "  WHEN 'auto_detected' THEN 1 "
                    "  WHEN 'skipped' THEN 2 "
                    "  WHEN 'expired' THEN 3 "
                    "  ELSE 4 END, created_at DESC "
                    "LIMIT :lim"
                ), {"uid": user_id, "lim": limit}).fetchall()

            items = []
            for row in rows:
                d = dict(row._mapping)
                # Parse JSON field
                if d.get("action_data_json") and isinstance(d["action_data_json"], str):
                    try:
                        d["action_data"] = json.loads(d["action_data_json"])
                    except Exception:
                        d["action_data"] = {}
                else:
                    d["action_data"] = d.get("action_data_json") or {}
                items.append(d)

        return {"ok": True, "items": items}
    except Exception as e:
        log.exception("list_actions failed: %s", e)
        return {"ok": False, "error": str(e), "items": []}


# ---------------------------------------------------------------------------
# Complete an action item
# ---------------------------------------------------------------------------

def complete_action(user_id: str, action_id: str, lot_data: dict | None = None) -> dict:
    """
    Marks an action item as completed. Optionally creates a portfolio lot.

    lot_data: {"symbol": "AAPL", "action": "sell", "qty": 10, "price": 195.0, "trade_date": "2026-03-21"}
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Verify ownership
            row = conn.execute(text(
                "SELECT action_id, status, symbol FROM action_items "
                "WHERE action_id = :aid AND user_id = :uid"
            ), {"aid": action_id, "uid": user_id}).fetchone()

            if not row:
                return {"ok": False, "error": "action_not_found"}
            if row.status not in ("pending",):
                return {"ok": False, "error": f"action_already_{row.status}"}

            lot_id = None
            price_at_action = lot_data.get("price") if lot_data else None

            # Create lot if lot_data provided
            if lot_data and lot_data.get("symbol") and lot_data.get("qty"):
                lot_id = str(uuid.uuid4())
                conn.execute(text("""
                    INSERT INTO portfolio_lots
                      (lot_id, user_id, account_id, symbol, action, qty, price,
                       trade_date, notes, source, created_at)
                    VALUES
                      (:lid, :uid, :aid, :sym, :act, :qty, :price,
                       :td, :notes, 'manual', :now)
                """), {
                    "lid": lot_id,
                    "uid": user_id,
                    "aid": lot_data.get("account_id", "default"),
                    "sym": lot_data["symbol"],
                    "act": lot_data.get("action", "sell"),
                    "qty": lot_data["qty"],
                    "price": lot_data.get("price", 0),
                    "td": lot_data.get("trade_date", _now_iso()[:10]),
                    "notes": f"Recorded via action item {action_id}",
                    "now": _now_iso(),
                })

            # Mark complete
            conn.execute(text("""
                UPDATE action_items
                SET status = 'completed',
                    completed_at = :now,
                    lot_id = :lid,
                    price_at_action = :price
                WHERE action_id = :aid AND user_id = :uid
            """), {
                "now": _now_iso(),
                "lid": lot_id,
                "price": price_at_action,
                "aid": action_id,
                "uid": user_id,
            })

            conn.commit()

        return {"ok": True, "action_id": action_id, "lot_id": lot_id}
    except Exception as e:
        log.exception("complete_action failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Skip an action item
# ---------------------------------------------------------------------------

def skip_action(user_id: str, action_id: str, reason: str | None = None) -> dict:
    """Marks an action item as skipped."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT action_id, status FROM action_items "
                "WHERE action_id = :aid AND user_id = :uid"
            ), {"aid": action_id, "uid": user_id}).fetchone()

            if not row:
                return {"ok": False, "error": "action_not_found"}
            if row.status not in ("pending",):
                return {"ok": False, "error": f"action_already_{row.status}"}

            conn.execute(text("""
                UPDATE action_items
                SET status = 'skipped',
                    skipped_at = :now,
                    skip_reason = :reason
                WHERE action_id = :aid AND user_id = :uid
            """), {
                "now": _now_iso(),
                "reason": reason,
                "aid": action_id,
                "uid": user_id,
            })
            conn.commit()

        return {"ok": True, "action_id": action_id}
    except Exception as e:
        log.exception("skip_action failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Expire stale actions (scheduler job)
# ---------------------------------------------------------------------------

def expire_stale_actions(days: int = 30) -> dict:
    """Expire pending action items older than `days`."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            result = conn.execute(text("""
                UPDATE action_items
                SET status = 'expired'
                WHERE status = 'pending'
                  AND created_at < datetime('now', :offset)
            """), {"offset": f"-{days} days"})
            conn.commit()
            return {"ok": True, "expired": result.rowcount}
    except Exception as e:
        log.exception("expire_stale_actions failed: %s", e)
        return {"ok": False, "error": str(e)}
