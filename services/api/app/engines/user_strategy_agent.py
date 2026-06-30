from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..integrations.openai_llm import LLMError, call_openai_json
from ..migrations import require_table
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, parse_db_row, ts_bind


def _infer_risk_profile(text_blob: str, fallback: str | None = None) -> str:
    txt = (text_blob or "").lower()
    if any(k in txt for k in ["capital preservation", "low risk", "conservative", "income only"]):
        return "conservative"
    if any(k in txt for k in ["aggressive", "high risk", "maximum growth", "concentrated"]):
        return "aggressive"
    if any(k in txt for k in ["moderate", "balanced", "core growth"]):
        return "moderate"
    return str(fallback or "moderate")


def _infer_horizon(text_blob: str, fallback: int | None = None) -> int:
    txt = text_blob or ""
    patterns = [
        r"(\d{1,2})\s*\+?\s*years",
        r"horizon\s*(\d{1,2})",
        r"retire\s*in\s*(\d{1,2})",
    ]
    for pat in patterns:
        m = re.search(pat, txt, flags=re.IGNORECASE)
        if not m:
            continue
        try:
            return max(1, min(40, int(m.group(1))))
        except Exception:
            continue
    return max(1, min(40, int(fallback or 7)))


def _infer_objective_tags(text_blob: str) -> list[str]:
    txt = (text_blob or "").lower()
    tags: list[str] = []

    rules: list[tuple[str, tuple[str, ...]]] = [
        ("income", ("income", "dividend", "yield", "cash flow income", "monthly income")),
        ("growth", ("growth", "compound", "compounding", "outperform", "expansion", "high return")),
        ("value", ("value", "undervalued", "cheap", "margin of safety", "discount")),
        ("quality", ("quality", "durable", "moat", "cash flow durability", "profitability")),
        ("momentum", ("momentum", "trend", "breakout", "catalyst", "near term")),
        ("defensive", ("capital preservation", "downside", "low volatility", "stability", "preserve capital")),
    ]
    for tag, keys in rules:
        if any(k in txt for k in keys):
            tags.append(tag)

    if not tags:
        tags.append("balanced")
    return tags[:4]


def _deterministic_policy(
    *,
    goals_text: str | None,
    goals_json: dict[str, Any] | None,
    constraints_json: dict[str, Any] | None,
    risk_profile: str | None,
    horizon_years: int | None,
    liquidity_need: str | None,
    tax_profile: str | None,
) -> dict[str, Any]:
    goals_obj = dict(goals_json or {})
    constraints_obj = dict(constraints_json or {})
    text_blob = "\n".join(
        [
            str(goals_text or ""),
            dumps_json(goals_obj),
            dumps_json(constraints_obj),
            str(risk_profile or ""),
        ]
    )

    inferred_risk = _infer_risk_profile(text_blob, fallback=risk_profile)
    inferred_horizon = _infer_horizon(text_blob, fallback=horizon_years)
    objective_seed = goals_obj.get("objective") or goals_text or ""
    objective_tags = _infer_objective_tags(f"{objective_seed}\n{text_blob}")

    max_position = 0.08 if inferred_risk == "conservative" else (0.18 if inferred_risk == "aggressive" else 0.12)
    target_cash = 0.12 if inferred_risk == "conservative" else 0.04

    policy = {
        "investment_policy_statement": {
            "objective": goals_obj.get("objective") or (goals_text or "Long-term risk-adjusted equity growth"),
            "risk_profile": inferred_risk,
            "horizon_years": inferred_horizon,
            "liquidity_need": liquidity_need or goals_obj.get("liquidity_need") or "medium",
            "tax_profile": tax_profile or goals_obj.get("tax_profile") or "taxable",
        },
        "portfolio_constraints": {
            "max_position_size": constraints_obj.get("max_position_size") or max_position,
            "max_sector_weight": constraints_obj.get("max_sector_weight") or 0.30,
            "max_turnover_monthly": constraints_obj.get("max_turnover_monthly") or 0.20,
            "min_holdings": constraints_obj.get("min_holdings") or (15 if inferred_risk == "conservative" else 10),
            "target_cash_buffer": constraints_obj.get("target_cash_buffer") or target_cash,
            "allow_options": bool(constraints_obj.get("allow_options", False)),
        },
        "research_preferences": {
            "valuation_margin_of_safety": constraints_obj.get("valuation_margin_of_safety") or (0.2 if inferred_risk == "conservative" else 0.1),
            "evidence_min_sources": int(constraints_obj.get("evidence_min_sources") or 2),
            "rebalance_style": constraints_obj.get("rebalance_style") or "drift_and_trigger",
            "objective_tags": objective_tags,
        },
    }
    return policy


def _llm_policy(
    *,
    goals_text: str | None,
    goals_json: dict[str, Any] | None,
    constraints_json: dict[str, Any] | None,
    risk_profile: str | None,
    horizon_years: int | None,
    liquidity_need: str | None,
    tax_profile: str | None,
) -> dict[str, Any] | None:
    user_blob = {
        "goals_text": goals_text,
        "goals_json": goals_json or {},
        "constraints_json": constraints_json or {},
        "risk_profile": risk_profile,
        "horizon_years": horizon_years,
        "liquidity_need": liquidity_need,
        "tax_profile": tax_profile,
    }

    schema_hint = {
        "investment_policy_statement": {
            "objective": "string",
            "risk_profile": "conservative|moderate|aggressive",
            "horizon_years": "integer",
            "liquidity_need": "low|medium|high",
            "tax_profile": "string",
        },
        "portfolio_constraints": {
            "max_position_size": "number",
            "max_sector_weight": "number",
            "max_turnover_monthly": "number",
            "min_holdings": "integer",
            "target_cash_buffer": "number",
            "allow_options": "boolean",
        },
        "research_preferences": {
            "valuation_margin_of_safety": "number",
            "evidence_min_sources": "integer",
            "rebalance_style": "string",
        },
        "assumptions": ["string"],
        "uncertainties": ["string"],
    }

    system_prompt = (
        "You are User Strategy Agent in an equity research factory. "
        "Produce a strict JSON policy object for portfolio rules. "
        "Be explicit, conservative, and avoid hallucinated personal facts. "
        "If data is missing, make minimal assumptions and list them in assumptions/uncertainties."
    )

    try:
        out = call_openai_json(
            system=system_prompt,
            user=f"Convert this user profile into policy JSON: {dumps_json(user_blob)}",
            schema_hint=schema_hint,
            use_case="generic_json",
        )
    except (LLMError, Exception):
        return None

    if not isinstance(out, dict):
        return None
    ips = out.get("investment_policy_statement")
    constraints = out.get("portfolio_constraints")
    prefs = out.get("research_preferences")
    if not isinstance(ips, dict) or not isinstance(constraints, dict) or not isinstance(prefs, dict):
        return None
    return out


def get_user_strategy(*, user_id: str | None, region: str | None = None) -> dict[str, Any] | None:
    require_table("user_investment_policy")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM user_investment_policy
                WHERE user_id=:user_id AND region=:region
                LIMIT 1
                """
            ),
            {"user_id": uid, "region": reg},
        ).mappings().first()
    if not row:
        return None
    rec = parse_db_row(dict(row))
    rec["goals_json"] = loads_json(rec.get("goals_json"), default={})
    rec["constraints_json"] = loads_json(rec.get("constraints_json"), default={})
    rec["ips_json"] = loads_json(rec.get("ips_json"), default={})
    return rec


def plan_user_strategy(
    *,
    user_id: str | None,
    region: str | None = None,
    goals_text: str | None = None,
    goals_json: dict[str, Any] | None = None,
    constraints_json: dict[str, Any] | None = None,
    risk_profile: str | None = None,
    horizon_years: int | None = None,
    liquidity_need: str | None = None,
    tax_profile: str | None = None,
    use_llm: bool = True,
    source: str | None = None,
) -> dict[str, Any]:
    require_table("user_investment_policy")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    llm_obj = None
    if use_llm:
        llm_obj = _llm_policy(
            goals_text=goals_text,
            goals_json=goals_json,
            constraints_json=constraints_json,
            risk_profile=risk_profile,
            horizon_years=horizon_years,
            liquidity_need=liquidity_need,
            tax_profile=tax_profile,
        )

    deterministic = _deterministic_policy(
        goals_text=goals_text,
        goals_json=goals_json,
        constraints_json=constraints_json,
        risk_profile=risk_profile,
        horizon_years=horizon_years,
        liquidity_need=liquidity_need,
        tax_profile=tax_profile,
    )

    ips_obj = llm_obj if llm_obj is not None else deterministic
    if not isinstance(ips_obj, dict):
        ips_obj = deterministic

    # Keep the user-declared objective as source of truth even when LLM output is used.
    explicit_objective = str((goals_json or {}).get("objective") or goals_text or "").strip()
    if explicit_objective:
        ips_stmt = ips_obj.get("investment_policy_statement")
        if not isinstance(ips_stmt, dict):
            ips_stmt = {}
            ips_obj["investment_policy_statement"] = ips_stmt
        ips_stmt["objective"] = explicit_objective

    # Persist deterministic objective tags for downstream scoring overlays.
    prefs = ips_obj.get("research_preferences")
    if not isinstance(prefs, dict):
        prefs = {}
        ips_obj["research_preferences"] = prefs
    if not isinstance(prefs.get("objective_tags"), list) or not prefs.get("objective_tags"):
        seed = "\n".join(
            [
                str((ips_obj.get("investment_policy_statement") or {}).get("objective") or ""),
                str((goals_json or {}).get("objective") or ""),
                str(goals_text or ""),
            ]
        )
        prefs["objective_tags"] = _infer_objective_tags(seed)

    now = now_iso()

    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO user_investment_policy (
                  user_id, region, goals_json, constraints_json,
                  risk_profile, horizon_years, liquidity_need, tax_profile,
                  ips_json, source, version, created_at, updated_at
                ) VALUES (
                  :user_id, :region, {json_bind('goals_json')}, {json_bind('constraints_json')},
                  :risk_profile, :horizon_years, :liquidity_need, :tax_profile,
                  {json_bind('ips_json')}, :source, 1, {ts_bind('created_at')}, {ts_bind('updated_at')}
                )
                ON CONFLICT (user_id, region) DO UPDATE SET
                  goals_json = EXCLUDED.goals_json,
                  constraints_json = EXCLUDED.constraints_json,
                  risk_profile = EXCLUDED.risk_profile,
                  horizon_years = EXCLUDED.horizon_years,
                  liquidity_need = EXCLUDED.liquidity_need,
                  tax_profile = EXCLUDED.tax_profile,
                  ips_json = EXCLUDED.ips_json,
                  source = EXCLUDED.source,
                  version = user_investment_policy.version + 1,
                  updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "user_id": uid,
                "region": reg,
                "goals_json": dumps_json(goals_json or ({"text": goals_text} if goals_text else {})),
                "constraints_json": dumps_json(constraints_json or {}),
                "risk_profile": str(
                    risk_profile
                    or ((ips_obj.get("investment_policy_statement") or {}).get("risk_profile") if isinstance(ips_obj, dict) else "moderate")
                    or "moderate"
                ),
                "horizon_years": int(
                    horizon_years
                    or ((ips_obj.get("investment_policy_statement") or {}).get("horizon_years") if isinstance(ips_obj, dict) else 7)
                    or 7
                ),
                "liquidity_need": str(
                    liquidity_need
                    or ((ips_obj.get("investment_policy_statement") or {}).get("liquidity_need") if isinstance(ips_obj, dict) else "medium")
                    or "medium"
                ),
                "tax_profile": str(
                    tax_profile
                    or ((ips_obj.get("investment_policy_statement") or {}).get("tax_profile") if isinstance(ips_obj, dict) else "taxable")
                    or "taxable"
                ),
                "ips_json": dumps_json(ips_obj),
                "source": str(source or ("llm" if llm_obj else "deterministic")),
                "created_at": now,
                "updated_at": now,
            },
        )

    out = get_user_strategy(user_id=uid, region=reg)
    if not out:
        raise RuntimeError("failed_to_store_user_strategy")
    out["policy_ready"] = bool(out.get("ips_json"))
    out["llm_used"] = llm_obj is not None
    return out
