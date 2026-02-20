from __future__ import annotations

import uuid
import re
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table, require_table
from .portfolio_constructor import get_latest_portfolio_proposal
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, safe_float, table_has_column, ts_bind


def _load_current_weights(*, user_id: str, region: str) -> dict[str, float]:
    if not has_table("portfolio_positions"):
        return {}

    has_user = table_has_column("portfolio_positions", "user_id")
    has_region = table_has_column("portfolio_positions", "region")
    has_weight = table_has_column("portfolio_positions", "weight")
    has_mkt_value = table_has_column("portfolio_positions", "market_value")
    has_qty = table_has_column("portfolio_positions", "qty")
    has_price = table_has_column("portfolio_positions", "mkt_price")

    where = ["symbol IS NOT NULL", "symbol <> ''"]
    params: dict[str, Any] = {}
    if has_user:
        # `portfolio_positions.user_id` can be UUID while older flows use string scopes like "default".
        if re.fullmatch(r"[0-9a-fA-F-]{36}", str(user_id or "").strip()):
            where.append("(user_id = CAST(:user_id AS uuid) OR user_id IS NULL)")
            params["user_id"] = str(user_id)
        else:
            where.append("user_id IS NULL")
    if has_region:
        where.append("region=:region")
        params["region"] = region

    value_expr = "market_value" if has_mkt_value else ("(qty * mkt_price)" if has_qty and has_price else "NULL")
    weight_expr = "weight" if has_weight else "NULL"

    sql = (
        "SELECT symbol, "
        + weight_expr
        + " AS weight, "
        + value_expr
        + " AS market_value FROM portfolio_positions WHERE "
        + " AND ".join(where)
    )

    with get_engine().connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    by_symbol: dict[str, float] = {}
    if has_weight:
        for r in rows:
            sym = str(r.get("symbol") or "").upper().strip()
            if not sym:
                continue
            w = safe_float(r.get("weight"), 0.0) or 0.0
            by_symbol[sym] = max(0.0, w)
        if by_symbol and sum(by_symbol.values()) > 0:
            total = sum(by_symbol.values())
            return {k: (v / total) for k, v in by_symbol.items()}

    values = {str(r.get("symbol") or "").upper().strip(): safe_float(r.get("market_value"), 0.0) or 0.0 for r in rows if str(r.get("symbol") or "").strip()}
    total_value = sum(max(0.0, v) for v in values.values())
    if total_value <= 0:
        return {}
    return {k: max(0.0, v) / total_value for k, v in values.items() if k}


def plan_rebalance(
    *,
    user_id: str | None,
    region: str | None = None,
    trigger_type: str = "scheduled",
    drift_threshold: float = 0.03,
) -> dict[str, Any]:
    require_table("user_rebalance_plans")

    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    proposal_row = get_latest_portfolio_proposal(user_id=uid, region=reg)
    if not proposal_row:
        return {
            "ok": False,
            "error": "no_portfolio_proposal",
            "user_id": uid,
            "region": reg,
        }

    proposal = proposal_row.get("proposal_json") if isinstance(proposal_row.get("proposal_json"), dict) else {}
    target_holdings = proposal.get("holdings") if isinstance(proposal.get("holdings"), list) else []

    current_weights = _load_current_weights(user_id=uid, region=reg)
    target_weights = {str(h.get("symbol") or "").upper().strip(): safe_float(h.get("target_weight"), 0.0) or 0.0 for h in target_holdings if str(h.get("symbol") or "").strip()}

    symbols = sorted(set(current_weights.keys()) | set(target_weights.keys()))
    orders: list[dict[str, Any]] = []
    turnover = 0.0

    for sym in symbols:
        cur = current_weights.get(sym, 0.0)
        tgt = target_weights.get(sym, 0.0)
        delta = tgt - cur
        if abs(delta) < float(drift_threshold) and trigger_type == "drift":
            continue
        if abs(delta) < 0.005 and trigger_type != "event":
            continue
        turnover += abs(delta)
        orders.append(
            {
                "symbol": sym,
                "current_weight": round(cur, 4),
                "target_weight": round(tgt, 4),
                "delta_weight": round(delta, 4),
                "action": "BUY" if delta > 0 else "SELL",
                "reason": "drift_rebalance" if trigger_type == "drift" else "policy_rebalance",
            }
        )

    impact = {
        "estimated_turnover": round(turnover, 4),
        "symbols_changed": len(orders),
        "max_abs_delta": round(max((abs(o["delta_weight"]) for o in orders), default=0.0), 4),
    }

    plan = {
        "proposal_id": proposal_row.get("proposal_id"),
        "trigger_type": trigger_type,
        "drift_threshold": drift_threshold,
        "orders": orders,
    }

    plan_id = uuid.uuid4().hex
    now = now_iso()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO user_rebalance_plans (
                  plan_id, run_id, user_id, region, trigger_type,
                  plan_json, impact_json, created_at, updated_at
                ) VALUES (
                  :plan_id, :run_id, :user_id, :region, :trigger_type,
                  {json_bind('plan_json')}, {json_bind('impact_json')}, {ts_bind('created_at')}, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "plan_id": plan_id,
                "run_id": str(proposal_row.get("run_id") or ""),
                "user_id": uid,
                "region": reg,
                "trigger_type": str(trigger_type),
                "plan_json": dumps_json(plan),
                "impact_json": dumps_json(impact),
                "created_at": now,
                "updated_at": now,
            },
        )

    return {
        "ok": True,
        "plan_id": plan_id,
        "run_id": proposal_row.get("run_id"),
        "user_id": uid,
        "region": reg,
        "plan": plan,
        "impact": impact,
    }


def get_latest_rebalance_plan(*, user_id: str | None, region: str | None = None) -> dict[str, Any] | None:
    require_table("user_rebalance_plans")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM user_rebalance_plans
                WHERE user_id=:user_id AND region=:region
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ),
            {"user_id": uid, "region": reg},
        ).mappings().first()

    if not row:
        return None
    out = dict(row)
    out["plan_json"] = loads_json(out.get("plan_json"), default={})
    out["impact_json"] = loads_json(out.get("impact_json"), default={})
    return out
