from __future__ import annotations

import logging
import os
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import require_table
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, safe_float, ts_bind
from .user_strategy_agent import get_user_strategy

log = logging.getLogger(__name__)

PORTFOLIO_USE_RISK_BUDGET = os.getenv("PORTFOLIO_USE_RISK_BUDGET", "1").lower() in ("1", "true", "yes")


def _load_recommendations(*, user_id: str, region: str, run_id: str | None) -> tuple[str | None, list[dict[str, Any]]]:
    where = ["user_id=:user_id", "region=:region", "status='approved'"]
    params: dict[str, Any] = {"user_id": user_id, "region": region}
    if run_id:
        where.append("run_id=:run_id")
        params["run_id"] = run_id

    with get_engine().connect() as conn:
        if run_id:
            latest_run = run_id
        else:
            row = conn.execute(
                text(
                    "SELECT run_id FROM user_recommendations WHERE " + " AND ".join(where) + " ORDER BY updated_at DESC LIMIT 1"
                ),
                params,
            ).mappings().first()
            latest_run = str((row or {}).get("run_id") or "") or None

        if not latest_run:
            return None, []

        rows = conn.execute(
            text(
                """
                SELECT *
                FROM user_recommendations
                WHERE user_id=:user_id AND region=:region AND run_id=:run_id
                  AND status='approved'
                ORDER BY confidence DESC NULLS LAST, symbol ASC
                """
            ),
            {"user_id": user_id, "region": region, "run_id": latest_run},
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        rec = dict(r)
        rec["industry_context_json"] = loads_json(rec.get("industry_context_json"), default={})
        rec["risk_json"] = loads_json(rec.get("risk_json"), default={})
        out.append(rec)
    return latest_run, out


def construct_portfolio(
    *,
    user_id: str | None,
    region: str | None = None,
    run_id: str | None = None,
    max_positions: int | None = None,
) -> dict[str, Any]:
    require_table("user_recommendations")
    require_table("user_portfolio_proposals")

    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    latest_run, recs = _load_recommendations(user_id=uid, region=reg, run_id=run_id)
    if not recs:
        return {
            "ok": False,
            "error": "no_approved_recommendations",
            "run_id": run_id,
            "user_id": uid,
            "region": reg,
        }

    policy = get_user_strategy(user_id=uid, region=reg)
    ips = (policy or {}).get("ips_json") if isinstance((policy or {}).get("ips_json"), dict) else {}
    constraints = ips.get("portfolio_constraints") if isinstance(ips.get("portfolio_constraints"), dict) else {}

    max_pos = max(5, min(40, int(max_positions or constraints.get("min_holdings") or 12)))
    max_position_size = max(0.02, min(0.25, safe_float(constraints.get("max_position_size"), 0.12) or 0.12))
    max_sector_weight = max(0.10, min(0.50, safe_float(constraints.get("max_sector_weight"), 0.30) or 0.30))
    target_cash = max(0.0, min(0.25, safe_float(constraints.get("target_cash_buffer"), 0.05) or 0.05))

    selected = [r for r in recs if str(r.get("action") or "").upper() == "BUY"][:max_pos]
    if not selected:
        selected = recs[:max_pos]

    if PORTFOLIO_USE_RISK_BUDGET:
        try:
            from .risk_budget import size_all_recommendations
            with get_engine().connect() as rb_conn:
                selected = size_all_recommendations(
                    recommendations=selected,
                    account_id=uid,
                    conn=rb_conn,
                    total_risk_budget=float(os.getenv("RISK_BUDGET_TOTAL", "0.15")),
                )
        except Exception as e:
            log.warning("risk_budget sizing failed: %s — falling back to heuristic", e)

    raw_total = sum(max(0.0, safe_float(r.get("position_size_pct"), 0.0) or 0.0) for r in selected)
    alloc_budget = max(0.0, 1.0 - target_cash)

    weights: list[float] = []
    for r in selected:
        raw = max(0.0, safe_float(r.get("position_size_pct"), 0.0) or 0.0)
        weight = (raw / raw_total * alloc_budget) if raw_total > 0 else (alloc_budget / max(1, len(selected)))
        weights.append(min(max_position_size, weight))

    # second normalization after per-position cap
    capped_total = sum(weights)
    if capped_total > 0:
        weights = [w / capped_total * alloc_budget for w in weights]

    # sector cap enforcement
    sector_totals: dict[str, float] = defaultdict(float)
    final_rows: list[dict[str, Any]] = []
    for rec, w in sorted(zip(selected, weights), key=lambda x: x[1], reverse=True):
        sector = str((rec.get("industry_context_json") or {}).get("sector") or "Unknown")
        remaining_sector = max(0.0, max_sector_weight - sector_totals[sector])
        adj = min(w, remaining_sector)
        if adj <= 0:
            continue
        sector_totals[sector] += adj
        final_rows.append(
            {
                "symbol": rec.get("symbol"),
                "action": rec.get("action"),
                "target_weight": round(adj, 4),
                "confidence": rec.get("confidence"),
                "sector": sector,
                "risk": rec.get("risk_json"),
                "thesis": rec.get("thesis"),
            }
        )

    final_total = sum(r["target_weight"] for r in final_rows)
    if final_total > 0:
        scale = alloc_budget / final_total
        for r in final_rows:
            r["target_weight"] = round(float(r["target_weight"]) * scale, 4)

    proposal = {
        "run_id": latest_run,
        "target_cash": round(target_cash, 4),
        "holdings": final_rows,
        "portfolio_weight_total": round(sum(r["target_weight"] for r in final_rows), 4),
    }

    constraints_check = {
        "max_position_size": max_position_size,
        "max_sector_weight": max_sector_weight,
        "min_holdings_target": max_pos,
        "actual_holdings": len(final_rows),
        "within_position_cap": all(r["target_weight"] <= max_position_size + 1e-6 for r in final_rows),
        "within_sector_cap": all(v <= max_sector_weight + 1e-6 for v in sector_totals.values()),
    }

    risk_budget = {
        "risk_budget_style": "conviction_weighted" if PORTFOLIO_USE_RISK_BUDGET else "equal_risk_approx",
        "position_count": len(final_rows),
        "concentration_top3": round(sum(sorted([r["target_weight"] for r in final_rows], reverse=True)[:3]), 4),
    }

    now = now_iso()
    proposal_id = uuid.uuid4().hex
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO user_portfolio_proposals (
                  proposal_id, run_id, user_id, region,
                  proposal_json, constraints_check_json, risk_budget_json,
                  status, created_at, updated_at
                ) VALUES (
                  :proposal_id, :run_id, :user_id, :region,
                  {json_bind('proposal_json')}, {json_bind('constraints_check_json')}, {json_bind('risk_budget_json')},
                  'proposed', {ts_bind('created_at')}, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "proposal_id": proposal_id,
                "run_id": latest_run,
                "user_id": uid,
                "region": reg,
                "proposal_json": dumps_json(proposal),
                "constraints_check_json": dumps_json(constraints_check),
                "risk_budget_json": dumps_json(risk_budget),
                "created_at": now,
                "updated_at": now,
            },
        )

    return {
        "ok": True,
        "proposal_id": proposal_id,
        "run_id": latest_run,
        "user_id": uid,
        "region": reg,
        "proposal": proposal,
        "constraints_check": constraints_check,
        "risk_budget": risk_budget,
    }


def get_latest_portfolio_proposal(*, user_id: str | None, region: str | None = None) -> dict[str, Any] | None:
    require_table("user_portfolio_proposals")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM user_portfolio_proposals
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
    out["proposal_json"] = loads_json(out.get("proposal_json"), default={})
    out["constraints_check_json"] = loads_json(out.get("constraints_check_json"), default={})
    out["risk_budget_json"] = loads_json(out.get("risk_budget_json"), default={})
    return out
