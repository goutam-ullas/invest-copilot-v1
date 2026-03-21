"""
User allocation targets — lets users set target sector/asset-class/geography weights.
Drift detection compares current portfolio vs targets.
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ALLOCATION_TARGETS_ENABLED = os.getenv("ALLOCATION_TARGETS_ENABLED", "1").lower() in ("1", "true", "yes")

# Valid target types
VALID_TARGET_TYPES = {"sector", "asset_class", "geography"}


def set_allocation_target(
    user_id: str,
    target_type: str,
    target_key: str,
    target_pct: float,
) -> dict:
    """Set or update a single allocation target. Returns {"ok": bool}."""
    if not ALLOCATION_TARGETS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if target_type not in VALID_TARGET_TYPES:
        return {"ok": False, "error": f"Invalid target_type: {target_type}. Must be one of {VALID_TARGET_TYPES}"}
    if not (0 <= target_pct <= 100):
        return {"ok": False, "error": "target_pct must be between 0 and 100"}
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        with eng.connect() as conn:
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO user_allocation_targets (user_id, target_type, target_key, target_pct, updated_at)
                    VALUES (:uid, :ttype, :tkey, :tpct, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, target_type, target_key) DO UPDATE SET
                        target_pct = :tpct, updated_at = CURRENT_TIMESTAMP
                """), {"uid": user_id, "ttype": target_type, "tkey": target_key, "tpct": target_pct})
            else:
                conn.execute(text("""
                    INSERT INTO user_allocation_targets (user_id, target_type, target_key, target_pct, updated_at)
                    VALUES (:uid, :ttype, :tkey, :tpct, now())
                    ON CONFLICT(user_id, target_type, target_key) DO UPDATE SET
                        target_pct = :tpct, updated_at = now()
                """), {"uid": user_id, "ttype": target_type, "tkey": target_key, "tpct": target_pct})
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.exception("set_allocation_target failed: %s", e)
        return {"ok": False, "error": str(e)}


def set_allocation_targets_bulk(user_id: str, targets: list[dict]) -> dict:
    """Set multiple targets at once. Each item: {target_type, target_key, target_pct}."""
    if not ALLOCATION_TARGETS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    errors = []
    for t in targets:
        result = set_allocation_target(
            user_id, t.get("target_type", ""), t.get("target_key", ""), t.get("target_pct", 0)
        )
        if not result.get("ok"):
            errors.append({"target": t, "error": result.get("error")})
    return {"ok": len(errors) == 0, "set_count": len(targets) - len(errors), "errors": errors}


def get_allocation_targets(user_id: str) -> list[dict]:
    """Get all allocation targets for a user. Returns list of dicts. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT target_type, target_key, target_pct, updated_at
                FROM user_allocation_targets
                WHERE user_id = :uid
                ORDER BY target_type, target_key
            """), {"uid": user_id}).mappings().all()
        return [dict(r) for r in rows]
    except Exception as e:
        log.warning("get_allocation_targets failed: %s", e)
        return []


def delete_allocation_target(user_id: str, target_type: str, target_key: str) -> dict:
    """Delete a specific target. Returns {"ok": bool}."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                DELETE FROM user_allocation_targets
                WHERE user_id = :uid AND target_type = :ttype AND target_key = :tkey
            """), {"uid": user_id, "ttype": target_type, "tkey": target_key})
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.exception("delete_allocation_target failed: %s", e)
        return {"ok": False, "error": str(e)}


def compute_drift(user_id: str, account_id: str | None = None) -> dict:
    """
    Compare current portfolio weights vs user targets.
    Returns {"ok": True, "drifts": [...]} where each drift has:
      target_type, target_key, target_pct, current_pct, drift_pp, status (on_target|drifted|significantly_drifted)
    """
    if not ALLOCATION_TARGETS_ENABLED:
        return {"ok": True, "drifts": [], "reason": "feature_disabled"}
    try:
        targets = get_allocation_targets(user_id)
        if not targets:
            return {"ok": True, "drifts": [], "reason": "no_targets"}

        # Get current portfolio weights from xray
        current_weights = _get_current_weights(user_id, account_id)

        drifts = []
        for t in targets:
            ttype = t["target_type"]
            tkey = t["target_key"]
            target_pct = float(t["target_pct"])
            current_pct = current_weights.get(ttype, {}).get(tkey, 0.0)
            drift_pp = current_pct - target_pct

            if abs(drift_pp) >= 5.0:
                status = "significantly_drifted"
            elif abs(drift_pp) >= 3.0:
                status = "drifted"
            else:
                status = "on_target"

            drifts.append({
                "target_type": ttype,
                "target_key": tkey,
                "target_pct": round(target_pct, 1),
                "current_pct": round(current_pct, 1),
                "drift_pp": round(drift_pp, 1),
                "status": status,
            })

        # Sort by absolute drift descending
        drifts.sort(key=lambda d: abs(d["drift_pp"]), reverse=True)

        return {"ok": True, "drifts": drifts}
    except Exception as e:
        log.exception("compute_drift failed: %s", e)
        return {"ok": False, "error": str(e)}


def _get_current_weights(user_id: str, account_id: str | None = None) -> dict:
    """Get current portfolio weights by sector, asset_class, geography from xray."""
    weights: dict[str, dict[str, float]] = {
        "sector": {},
        "asset_class": {},
        "geography": {},
    }
    try:
        from .portfolio_xray import compute_portfolio_xray
        result = compute_portfolio_xray(user_id=user_id, account_id=account_id)
        if not result.get("ok") or not result.get("xray"):
            return weights

        xray = result["xray"]

        for sw in xray.get("sector_weights", []):
            weights["sector"][sw.get("sector", "")] = float(sw.get("weight", 0))

        for aw in xray.get("asset_class_weights", []):
            weights["asset_class"][aw.get("asset_class", "")] = float(aw.get("weight_pct", 0))

        for gw in xray.get("geography_weights", []):
            weights["geography"][gw.get("country", "")] = float(gw.get("weight_pct", 0))

    except Exception as e:
        log.warning("_get_current_weights failed: %s", e)

    return weights
