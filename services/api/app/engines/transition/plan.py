"""The plan — created from a position, advanced by the user, never proposed.

The complaint that started this fork was that the existing product is a set
of tools behind tabs. The fix is this row: a plan has a stage, every screen
renders the plan at its stage, and a user re-enters where they left off
because there is somewhere to leave off from.

Two properties are load-bearing and are enforced here rather than trusted.

**The snapshot is frozen.** A plan is authored against a particular
position. If the snapshot tracked the live portfolio then a plan made in
March would silently re-interpret itself in June, and the record of what
the user was looking at when they decided would be gone. That record is
the product.

**The target has no default.** There is no suggested allocation, no
starting point pre-filled, no optimiser behind a button. `set_target`
refuses a target without a stated reason, because the reason is the thing
being captured — an allocation with no rationale is a number the user will
not recognise as theirs in a year.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ...db import get_engine
from ..century import returns as century_returns
from ..frontier import spine as frontier_spine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_plan:v1"

# There is one place to see where you are, and it is the Portfolio tab —
# which now carries the holdings too, since Positions was folded into it. A
# "position" stage here would be a third copy of the same view inside a flow
# that is about deciding where to go next, so the plan starts at the lab and
# the diagnosis stays where it belongs.
#
# `position` remains a valid stored stage so plans written while it existed
# still load; nothing advances to it.
STAGES = ("lab", "target", "path", "tracking")

# Concentration bands. Descriptive only: a band is a fact about the
# portfolio, not a verdict on it, and none of them carries an instruction.
CONCENTRATION_BANDS = (
    (0.50, "over_half", "One holding is more than half of this portfolio."),
    (0.25, "quarter_to_half", "One holding is between a quarter and a half."),
    (0.10, "tenth_to_quarter", "The largest holding is between a tenth and a quarter."),
    (0.0, "under_tenth", "No holding exceeds a tenth."),
)

MIN_RATIONALE_CHARS = 12

# Lab assets that are equity, so a hand-built mix can report the one number
# that puts it on the same scale as a researched point.
_EQUITY_ASSETS = frozenset({
    "global_equity", "us_equity", "us_small_cap", "em_equity", "exus_equity",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def _dumps(value) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True)


# --- The position -------------------------------------------------------------

def build_position_snapshot(user_id: str, account_id: str | None = None) -> dict:
    """What the user holds, right now, with the concentration made plain.

    Returns {"ok": bool, ...}; never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            from ..portfolio_holdings import current_holdings_by_symbol
            rows = current_holdings_by_symbol(conn, user_id, account_id=account_id, region="us")

        holdings = []
        unpriced: list[dict] = []
        for row in rows:
            m = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
            value = float(m.get("mkt_value") or 0.0)
            if value <= 0:
                # Held but not valued: the header may still show it at a stale
                # or manual price, so the difference is named, never silent
                # (register item 35: two portfolio totals on one screen).
                if float(m.get("qty") or 0.0) > 0:
                    unpriced.append({"symbol": m["symbol"], "quantity": float(m.get("qty") or 0.0)})
                continue
            cost = float(m.get("avg_cost") or 0.0) * float(m.get("qty") or 0.0)
            if not cost:
                cost = float(m.get("cost") or 0.0)
            holdings.append({
                "symbol": m["symbol"],
                "account_id": account_id,
                "quantity": float(m.get("qty") or 0.0),
                "average_cost": float(m.get("avg_cost") or 0.0),
                "market_price": float(m.get("mkt_price") or 0.0),
                "market_value": value,
                "cost_basis": cost,
                "unrealised_gain": value - cost if cost else None,
                "currency": m.get("local_currency") or m.get("currency") or "USD",
            })

        total = sum(h["market_value"] for h in holdings)
        if total <= 0:
            return {
                "ok": False, "error": "no_priced_positions",
                "detail": "No holdings with a market value. Import or connect a portfolio first.",
            }

        for holding in holdings:
            holding["weight"] = holding["market_value"] / total

        largest = holdings[0] if holdings else None
        band_key, band_note = "under_tenth", CONCENTRATION_BANDS[-1][2]
        if largest:
            for threshold, key, note in CONCENTRATION_BANDS:
                if largest["weight"] >= threshold:
                    band_key, band_note = key, note
                    break

        by_currency: dict[str, float] = {}
        for holding in holdings:
            by_currency[holding["currency"]] = (
                by_currency.get(holding["currency"], 0.0) + holding["market_value"]
            )

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "captured_at": _now(),
            "total_value": total,
            "holding_count": len(holdings),
            "holdings": holdings,
            "unpriced": unpriced,
            "concentration": {
                "largest_symbol": largest["symbol"] if largest else None,
                "largest_weight": largest["weight"] if largest else None,
                "top_three_weight": sum(h["weight"] for h in holdings[:3]),
                "band": band_key,
                "note": band_note,
            },
            "by_currency": {
                code: {"value": value, "weight": value / total}
                for code, value in sorted(by_currency.items(), key=lambda kv: -kv[1])
            },
        }
    except Exception as exc:
        log.exception("build_position_snapshot failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# --- The plan -----------------------------------------------------------------

def create_plan(
    user_id: str,
    account_id: str | None = None,
    residence: str | None = None,
    base_currency: str = "USD",
    name: str = "My strategy",
) -> dict:
    """Freeze the current position into a new plan."""
    try:
        snapshot = build_position_snapshot(user_id, account_id)
        if not snapshot.get("ok"):
            return snapshot

        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO transition_plan "
                    "(user_id, account_id, name, stage, residence, base_currency, "
                    " snapshot_json, created_at, updated_at) "
                    "VALUES (:uid, :acct, :name, 'lab', :res, :ccy, :snap, :now, :now)"
                ),
                {
                    "uid": user_id, "acct": account_id, "name": name,
                    "res": (residence or "").lower() or None,
                    "ccy": base_currency.upper(), "snap": _dumps(snapshot),
                    "now": _now(),
                },
            )
            conn.commit()
            row = conn.execute(
                text(
                    "SELECT id FROM transition_plan WHERE user_id = :uid "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"uid": user_id},
            ).first()
        return get_plan(user_id, int(row._mapping["id"]))
    except Exception as exc:
        log.exception("create_plan failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def get_plan(user_id: str, plan_id: int) -> dict:
    """One plan, scoped to its owner. Returns ok:False when absent."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, user_id, account_id, name, stage, residence, "
                    "base_currency, snapshot_json, target_json, rationale, "
                    "created_at, updated_at "
                    "FROM transition_plan WHERE id = :pid AND user_id = :uid "
                    "AND archived_at IS NULL"
                ),
                {"pid": plan_id, "uid": user_id},
            ).first()
        if row is None:
            return {"ok": False, "error": "plan_not_found"}
        m = dict(row._mapping)
        return {
            "ok": True,
            "plan": {
                "id": m["id"],
                "name": m["name"],
                "stage": m["stage"],
                "account_id": m["account_id"],
                "residence": m["residence"],
                "base_currency": m["base_currency"],
                "position": _loads(m["snapshot_json"]),
                "target": _loads(m["target_json"]),
                "rationale": m["rationale"],
                "created_at": str(m["created_at"]),
                "updated_at": str(m["updated_at"]),
            },
        }
    except Exception as exc:
        log.exception("get_plan failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def list_plans(user_id: str) -> dict:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, name, stage, created_at, updated_at "
                    "FROM transition_plan WHERE user_id = :uid AND archived_at IS NULL "
                    "ORDER BY updated_at DESC"
                ),
                {"uid": user_id},
            ).fetchall()
        return {
            "ok": True,
            "plans": [
                {
                    "id": r._mapping["id"], "name": r._mapping["name"],
                    "stage": r._mapping["stage"],
                    "created_at": str(r._mapping["created_at"]),
                    "updated_at": str(r._mapping["updated_at"]),
                }
                for r in rows
            ],
        }
    except Exception as exc:
        log.exception("list_plans failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def set_target(user_id: str, plan_id: int, target: dict, rationale: str) -> dict:
    """Record the mix the *user* chose, and why.

    Two shapes are accepted, and the difference matters enough to record.

    A **researched point** — ``{"risk_point": "R10"}`` — takes its weights from
    the frontier artifacts. The user picked a point; the composition is the
    research's.

    A **lab mix** — ``{"weights": {...}}`` — is theirs entirely, assembled from
    whatever asset classes they chose. That is the whole purpose of the lab,
    and pretending it came from the research would misattribute the decision.

    Either way the rationale is required. This is the conviction capture, and
    a target without one is a number the user will not recognise as theirs.
    """
    try:
        target = target or {}
        point_code = str(target.get("risk_point") or "").upper()
        raw_weights = target.get("weights") or {}
        raw_position_targets = target.get("position_targets") or {}

        position_targets: dict[str, float] = {}
        for raw_symbol, raw_weight in raw_position_targets.items():
            symbol = str(raw_symbol or "").strip().upper()
            try:
                weight = float(raw_weight)
            except (TypeError, ValueError):
                return {"ok": False, "error": "bad_position_target", "symbol": symbol or None}
            if not symbol or len(symbol) > 16 or weight < 0 or weight >= 1:
                return {"ok": False, "error": "bad_position_target", "symbol": symbol or None}
            position_targets[symbol] = weight

        if point_code:
            loaded_point = frontier_spine.get_point(point_code)
            if not loaded_point.get("ok"):
                return loaded_point
            weights = loaded_point["point"]["sleeves"]
            source = "researched_point"
            equity_share = loaded_point["point"]["equity_share"]
            vocabulary = "sleeves"
            display_name = loaded_point["point"].get("name")
        elif raw_weights:
            # Check for negatives *before* dropping non-positive entries. The
            # other order silently discards a negative weight and then fails on
            # the sum, which reports the wrong problem and hides a short
            # position someone may have typed deliberately.
            if any(float(v) < 0 for v in raw_weights.values()):
                return {"ok": False, "error": "negative_weight"}
            weights = {k: float(v) for k, v in raw_weights.items() if float(v) > 0}
            if not weights:
                return {"ok": False, "error": "all_weights_zero"}
            total = sum(weights.values())
            if abs(total - 1.0) > 1e-3:
                return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}
            source = "lab_mix"
            # Equity share is a property of the mix worth keeping alongside it,
            # since it is the one number that orders mixes on the same scale as
            # the researched points.
            equity_share = round(sum(
                w for a, w in weights.items()
                if a in _EQUITY_ASSETS or a == "global_equity"
            ), 6)
            vocabulary = "lab_assets"
            display_name = str(target.get("label") or "").strip()[:80] or None
        else:
            return {
                "ok": False, "error": "no_target",
                "detail": "Give either a researched point or a mix of your own.",
                "supported_points": list(frontier_spine.RISK_POINTS),
            }

        cleaned = (rationale or "").strip()
        if len(cleaned) < MIN_RATIONALE_CHARS:
            return {
                "ok": False, "error": "rationale_required",
                "detail": (
                    "A target allocation is recorded with the reason you chose it. "
                    "This is your record, not ours — say what you are trying to achieve."
                ),
            }

        existing = get_plan(user_id, plan_id)
        if not existing.get("ok"):
            return existing

        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "UPDATE transition_plan SET target_json = :tgt, rationale = :why, "
                    "stage = 'target', updated_at = :now "
                    "WHERE id = :pid AND user_id = :uid"
                ),
                {
                    "tgt": _dumps({
                        "risk_point": point_code or None,
                        "name": display_name,
                        "weights": {k: float(v) for k, v in weights.items()},
                        "position_targets": position_targets,
                        "equity_share": equity_share,
                        "vocabulary": vocabulary,
                        "source": source,
                        "authored_by": "user",
                        "authored_at": _now(),
                    }),
                    "why": cleaned, "now": _now(), "pid": plan_id, "uid": user_id,
                },
            )
            conn.commit()
        return get_plan(user_id, plan_id)
    except Exception as exc:
        log.exception("set_target failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def advance_stage(user_id: str, plan_id: int, stage: str) -> dict:
    """Move the plan forward. The stage is where the user is, not a permission."""
    try:
        if stage not in STAGES:
            return {"ok": False, "error": "unknown_stage", "supported": list(STAGES)}
        existing = get_plan(user_id, plan_id)
        if not existing.get("ok"):
            return existing
        # The path can only be computed against a target the user authored.
        if stage in ("path", "tracking") and not existing["plan"].get("target"):
            return {
                "ok": False, "error": "target_not_set",
                "detail": "There is no path until you have chosen where you are going.",
            }
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "UPDATE transition_plan SET stage = :stage, updated_at = :now "
                    "WHERE id = :pid AND user_id = :uid"
                ),
                {"stage": stage, "now": _now(), "pid": plan_id, "uid": user_id},
            )
            conn.commit()
        return get_plan(user_id, plan_id)
    except Exception as exc:
        log.exception("advance_stage failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def archive_plan(user_id: str, plan_id: int) -> dict:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "UPDATE transition_plan SET archived_at = :now, updated_at = :now "
                    "WHERE id = :pid AND user_id = :uid"
                ),
                {"now": _now(), "pid": plan_id, "uid": user_id},
            )
            conn.commit()
        return {"ok": True, "archived": plan_id}
    except Exception as exc:
        log.exception("archive_plan failed: %s", exc)
        return {"ok": False, "error": str(exc)}
