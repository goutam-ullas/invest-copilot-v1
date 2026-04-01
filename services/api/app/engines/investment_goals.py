from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

INVESTMENT_GOALS_ENABLED = os.getenv("INVESTMENT_GOALS_ENABLED", "1").lower() in (
    "1",
    "true",
    "yes",
)

# Bond allocation by shortest goal timeline (years)
_BOND_RULES: list[tuple[float, float]] = [
    (3.0, 0.40),   # <3y  → 40% bonds
    (7.0, 0.25),   # 3-7y → 25% bonds
    (15.0, 0.15),  # 7-15y → 15% bonds
]
_BOND_DEFAULT = 0.05  # >15y → 5% bonds


# ── CRUD ────────────────────────────────────────────────────────────────────


def upsert_goal(user_id: str, goal_data: dict, goal_id: int | None = None) -> dict:
    """Create or update an investment goal. Returns {"ok": True, "goal": {...}}."""
    if not INVESTMENT_GOALS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if goal_id:
                # Update existing
                sets = []
                params: dict = {"gid": goal_id, "uid": user_id}
                for col in (
                    "name", "goal_type", "target_amount", "timeline_years",
                    "monthly_contribution", "current_value", "priority",
                    "risk_tolerance", "status", "notes",
                ):
                    if col in goal_data:
                        sets.append(f"{col} = :{col}")
                        params[col] = goal_data[col]
                if not sets:
                    return {"ok": False, "error": "no_fields_to_update"}
                sql = f"UPDATE user_goals SET {', '.join(sets)} WHERE id = :gid AND user_id = :uid AND (archived IS NOT true)"
                conn.execute(text(sql), params)
                conn.commit()
                row = conn.execute(
                    text("SELECT * FROM user_goals WHERE id = :gid AND user_id = :uid"),
                    {"gid": goal_id, "uid": user_id},
                ).fetchone()
            else:
                # Insert new
                conn.execute(text("""
                    INSERT INTO user_goals (user_id, name, goal_type, target_amount,
                        timeline_years, monthly_contribution, current_value, priority,
                        risk_tolerance)
                    VALUES (:user_id, :name, :goal_type, :target_amount,
                        :timeline_years, :monthly_contribution, :current_value, :priority,
                        :risk_tolerance)
                """), {
                    "user_id": user_id,
                    "name": goal_data.get("name", "My Goal"),
                    "goal_type": goal_data.get("goal_type", "custom"),
                    "target_amount": goal_data.get("target_amount", 0),
                    "timeline_years": goal_data.get("timeline_years", 10),
                    "monthly_contribution": goal_data.get("monthly_contribution", 0),
                    "current_value": goal_data.get("current_value", 0),
                    "priority": goal_data.get("priority", 1),
                    "risk_tolerance": goal_data.get("risk_tolerance", "moderate"),
                })
                conn.commit()
                row = conn.execute(
                    text("SELECT * FROM user_goals WHERE user_id = :uid ORDER BY id DESC LIMIT 1"),
                    {"uid": user_id},
                ).fetchone()

            goal = dict(row._mapping) if row else {}
            return {"ok": True, "goal": goal}
    except Exception as e:
        log.exception("upsert_goal failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_goals(user_id: str) -> list[dict]:
    """Return all non-archived goals for a user. Never raises."""
    if not INVESTMENT_GOALS_ENABLED:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT * FROM user_goals
                WHERE user_id = :uid AND (archived IS NOT true)
                ORDER BY priority ASC, id ASC
            """), {"uid": user_id}).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("fetch_goals(%s) failed: %s", user_id, e)
        return []


def delete_goal(user_id: str, goal_id: int) -> dict:
    """Soft-delete a goal. Returns {"ok": True}."""
    if not INVESTMENT_GOALS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE user_goals SET archived = true
                WHERE id = :gid AND user_id = :uid
            """), {"gid": goal_id, "uid": user_id})
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.exception("delete_goal failed: %s", e)
        return {"ok": False, "error": str(e)}


# ── Progress computation ────────────────────────────────────────────────────


def compute_goal_progress(user_id: str) -> list[dict]:
    """
    For each active goal, compute progress metrics:
    - pct_progress: current_value / target_amount * 100
    - on_track: linear projection says we'll hit target
    - monthly_needed: required monthly to reach target on time
    - shortfall_pct: how far behind the linear glide path
    Never raises.
    """
    goals = fetch_goals(user_id)
    if not goals:
        return []

    results = []
    for g in goals:
        target = float(g.get("target_amount") or 0)
        current = float(g.get("current_value") or 0)
        timeline_y = float(g.get("timeline_years") or 1)
        monthly_contrib = float(g.get("monthly_contribution") or 0)

        if target <= 0:
            results.append({**g, "pct_progress": 0, "on_track": False, "monthly_needed": 0, "shortfall_pct": 0})
            continue

        pct_progress = round(current / target * 100, 1)

        # Linear projection: current + monthly * months_remaining >= target?
        months_remaining = max(timeline_y * 12, 1)
        projected = current + monthly_contrib * months_remaining
        on_track = projected >= target

        # Monthly needed to close the gap
        gap = max(target - current, 0)
        monthly_needed = round(gap / months_remaining, 2) if months_remaining > 0 else 0

        # Shortfall: how far behind the linear glide path
        # Expected progress = (elapsed / total) * target, but we don't track elapsed
        # So shortfall is simply: (target - projected) / target * 100
        shortfall_pct = round(max(target - projected, 0) / target * 100, 1)

        results.append({
            **g,
            "pct_progress": pct_progress,
            "on_track": on_track,
            "monthly_needed": monthly_needed,
            "shortfall_pct": shortfall_pct,
        })

    return results


# ── Bond allocation adjustment ──────────────────────────────────────────────


def goal_adjusted_bond_pct(user_id: str) -> dict:
    """
    Based on the user's shortest-timeline goal, recommend a bond allocation
    percentage for new money. Returns {"bond_pct": float, "timeline_years": float}.
    Returns {"bond_pct": 0} if no goals or feature disabled.
    """
    if not INVESTMENT_GOALS_ENABLED:
        return {"bond_pct": 0}
    try:
        goals = fetch_goals(user_id)
        if not goals:
            return {"bond_pct": 0}

        shortest = min(float(g.get("timeline_years") or 999) for g in goals)

        bond_pct = _BOND_DEFAULT
        for threshold, pct in _BOND_RULES:
            if shortest < threshold:
                bond_pct = pct
                break

        return {"bond_pct": bond_pct, "timeline_years": shortest}
    except Exception as e:
        log.warning("goal_adjusted_bond_pct(%s) failed: %s", user_id, e)
        return {"bond_pct": 0}
