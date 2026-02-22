from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import require_table
from .recommendation_gate import run_recommendation_gate
from .research_factory_store import (
    dumps_json,
    json_bind,
    loads_json,
    normalize_region,
    now_iso,
    safe_float,
    ts_bind,
)
from .shared_symbol_packet import list_latest_shared_packets
from .user_strategy_agent import get_user_strategy


def _infer_objective_tags(text_blob: str | None) -> list[str]:
    txt = str(text_blob or "").lower()
    tags: list[str] = []
    rules: list[tuple[str, tuple[str, ...]]] = [
        ("income", ("income", "dividend", "yield", "cash flow income", "monthly income")),
        ("growth", ("growth", "compound", "compounding", "outperform", "expansion", "high return")),
        ("value", ("value", "undervalued", "cheap", "margin of safety", "discount")),
        ("quality", ("quality", "durable", "moat", "profitability", "cash flow durability")),
        ("momentum", ("momentum", "trend", "breakout", "catalyst", "near term")),
        ("defensive", ("capital preservation", "downside", "low volatility", "stability", "preserve capital")),
    ]
    for tag, keys in rules:
        if any(k in txt for k in keys):
            tags.append(tag)
    if not tags:
        tags.append("balanced")
    return tags[:4]


def _policy_defaults(policy: dict[str, Any] | None) -> dict[str, Any]:
    p = dict(policy or {})
    ips = p.get("ips_json") if isinstance(p.get("ips_json"), dict) else {}
    ips_profile = ips.get("investment_policy_statement") if isinstance(ips.get("investment_policy_statement"), dict) else {}
    constraints = ips.get("portfolio_constraints") if isinstance(ips.get("portfolio_constraints"), dict) else {}
    prefs = ips.get("research_preferences") if isinstance(ips.get("research_preferences"), dict) else {}
    goals_json = p.get("goals_json") if isinstance(p.get("goals_json"), dict) else {}

    risk_profile = str(p.get("risk_profile") or ips_profile.get("risk_profile") or "moderate").lower()
    max_position = safe_float(constraints.get("max_position_size"), 0.12) or 0.12
    min_holdings = int(constraints.get("min_holdings") or 10)
    evidence_min = int((prefs.get("evidence_min_sources") if isinstance(prefs, dict) else 2) or 2)
    valuation_margin = safe_float(prefs.get("valuation_margin_of_safety"), 0.12) or 0.12
    objective = str(ips_profile.get("objective") or goals_json.get("objective") or "Risk-adjusted long-term growth")
    goals_blob = " ".join(
        [
            objective,
            str(goals_json.get("objective") or ""),
            str(goals_json.get("text") or ""),
        ]
    )
    objective_tags = [str(x).strip().lower() for x in (prefs.get("objective_tags") or []) if str(x).strip()] if isinstance(prefs, dict) else []
    if not objective_tags:
        objective_tags = _infer_objective_tags(goals_blob)
    horizon_years = int(p.get("horizon_years") or ips_profile.get("horizon_years") or 7)
    liquidity_need = str(p.get("liquidity_need") or ips_profile.get("liquidity_need") or "medium").lower()

    return {
        "risk_profile": risk_profile,
        "max_position_size": max(0.02, min(0.25, max_position)),
        "min_holdings": max(5, min(60, min_holdings)),
        "evidence_min_sources": max(1, min(6, evidence_min)),
        "objective": objective,
        "objective_tags": objective_tags,
        "horizon_years": max(1, min(40, horizon_years)),
        "liquidity_need": liquidity_need,
        "valuation_margin_of_safety": max(0.02, min(0.4, valuation_margin)),
    }


def _component_weights(policy: dict[str, Any]) -> dict[str, float]:
    rp = str(policy.get("risk_profile") or "moderate").lower()
    tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
    if not tags:
        tags = {"balanced"}

    # Base weights before normalization.
    w = {
        "quality": 0.30,
        "freshness": 0.12,
        "management": 0.16,
        "event": 0.08,
        "upside": 0.24,
        "risk": 0.10,
    }

    if "growth" in tags:
        w["upside"] += 0.12
        w["event"] += 0.06
        w["risk"] -= 0.06
    if "value" in tags:
        w["upside"] += 0.10
        w["quality"] -= 0.04
    if "quality" in tags:
        w["quality"] += 0.10
        w["management"] += 0.05
    if "defensive" in tags:
        w["risk"] += 0.14
        w["quality"] += 0.04
        w["upside"] -= 0.10
        w["event"] -= 0.04
    if "momentum" in tags:
        w["event"] += 0.16
        w["freshness"] += 0.08
        w["upside"] += 0.04
        w["quality"] -= 0.06
    if "income" in tags:
        w["risk"] += 0.08
        w["management"] += 0.04
        w["event"] -= 0.04

    if rp == "conservative":
        w["risk"] += 0.12
        w["quality"] += 0.06
        w["upside"] -= 0.10
        w["event"] -= 0.04
    elif rp == "aggressive":
        w["upside"] += 0.12
        w["event"] += 0.06
        w["risk"] -= 0.08

    # Clamp and normalize.
    for k in w:
        w[k] = max(0.02, min(0.55, float(w[k])))
    total = sum(w.values()) or 1.0
    return {k: float(v) / total for k, v in w.items()}


def _score_packet(packet: dict[str, Any], policy: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    valuation = packet.get("valuation_json") if isinstance(packet.get("valuation_json"), dict) else {}
    risk = packet.get("risk_json") if isinstance(packet.get("risk_json"), dict) else {}
    industry = packet.get("industry_json") if isinstance(packet.get("industry_json"), dict) else {}
    management = packet.get("management_json") if isinstance(packet.get("management_json"), dict) else {}
    news = packet.get("news_json") if isinstance(packet.get("news_json"), dict) else {}

    quality = safe_float(packet.get("quality_score"), 50.0) or 50.0
    freshness = safe_float(packet.get("freshness_score"), 40.0) or 40.0
    upside = safe_float(valuation.get("upside_pct"), 0.0) or 0.0
    fragility = str(risk.get("fragility") or "medium").lower()
    risk_score = safe_float(risk.get("risk_score"), 50.0) or 50.0
    liquidity_bucket = str(risk.get("liquidity_bucket") or "unknown").lower()
    mgmt = safe_float(management.get("management_score"), 50.0) or 50.0
    event_score = safe_float(news.get("event_score"), 45.0) or 45.0

    upside_score = max(0.0, min(100.0, 50.0 + max(-40.0, min(40.0, upside * 100.0))))
    risk_safety_score = max(0.0, min(100.0, 100.0 - risk_score))
    w = _component_weights(policy)

    fit = 0.0
    fit += quality * w["quality"]
    fit += freshness * w["freshness"]
    fit += mgmt * w["management"]
    fit += event_score * w["event"]
    fit += upside_score * w["upside"]
    fit += risk_safety_score * w["risk"]

    if fragility == "low":
        fit += 8.0
    elif fragility == "high":
        fit -= 10.0

    stance = str(industry.get("stance") or "mixed").lower()
    if stance == "positive":
        fit += 4.0
    elif stance == "negative":
        fit -= 4.0

    # Risk-profile overlays
    rp = str(policy.get("risk_profile") or "moderate")
    if rp == "conservative":
        if fragility == "high":
            fit -= 12.0
        fit += min(7.0, (100.0 - (safe_float(risk.get("risk_score"), 50.0) or 50.0)) * 0.12)
    elif rp == "aggressive":
        fit += max(0.0, upside * 100.0 * 0.12)

    reasons: list[str] = []
    excludes: list[str] = []
    if upside > 0.15:
        reasons.append("attractive_upside")
    if quality >= 65:
        reasons.append("strong_packet_quality")
    if freshness >= 70:
        reasons.append("fresh_research")
    if mgmt >= 65:
        reasons.append("strong_management_signal")
    if fragility == "low":
        reasons.append("low_fragility")

    if fragility == "high" and rp == "conservative":
        excludes.append("fragility_above_policy")
    if freshness < 35:
        excludes.append("stale_research_packet")
    if quality < 40:
        excludes.append("low_packet_quality")

    # Objective overlays
    objective_tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
    if not objective_tags:
        objective_tags = {"balanced"}
    margin = float(policy.get("valuation_margin_of_safety") or 0.12)

    if "growth" in objective_tags:
        growth_bonus = max(0.0, min(14.0, upside * 100.0 * 0.30))
        fit += growth_bonus
        fit += max(0.0, event_score - 50.0) * 0.14
        if growth_bonus >= 2.0:
            reasons.append("goal_growth_alignment")

    if "value" in objective_tags:
        valuation_gap = (upside - margin) * 100.0
        fit += max(-12.0, min(16.0, valuation_gap * 0.35))
        if upside >= margin:
            reasons.append("goal_value_alignment")
        elif upside < 0:
            excludes.append("insufficient_margin_of_safety")

    if "quality" in objective_tags:
        fit += max(-6.0, min(10.0, (quality - 55.0) * 0.14))
        fit += max(-4.0, min(8.0, (mgmt - 55.0) * 0.10))
        if quality >= 70 and mgmt >= 65:
            reasons.append("goal_quality_alignment")

    if "momentum" in objective_tags:
        fit += max(-6.0, min(14.0, (event_score - 50.0) * 0.22))
        if freshness < 50:
            fit -= 3.0
            excludes.append("momentum_signal_not_fresh")
        elif event_score >= 60:
            reasons.append("goal_momentum_alignment")

    if "defensive" in objective_tags or rp == "conservative":
        fit += max(-10.0, min(14.0, (60.0 - risk_score) * 0.24))
        if fragility == "high":
            fit -= 10.0
        if risk_score <= 45:
            reasons.append("goal_capital_preservation_alignment")

    if "income" in objective_tags:
        fit += max(-6.0, min(8.0, (58.0 - risk_score) * 0.14))
        if fragility == "low":
            reasons.append("goal_income_stability_alignment")
        elif fragility == "high":
            excludes.append("income_stability_risk")

    horizon_years = int(policy.get("horizon_years") or 7)
    if horizon_years <= 3:
        fit += max(-5.0, min(7.0, (event_score - 48.0) * 0.14))
        if freshness < 45:
            excludes.append("short_horizon_requires_fresher_signals")
    elif horizon_years >= 10:
        fit += max(-5.0, min(7.0, (quality - 55.0) * 0.10))
        fit += max(-4.0, min(6.0, (mgmt - 55.0) * 0.08))

    liquidity_need = str(policy.get("liquidity_need") or "medium").lower()
    if liquidity_need == "high" and liquidity_bucket == "low":
        fit -= 12.0
        excludes.append("liquidity_below_goal")
    elif liquidity_need in {"high", "medium"} and liquidity_bucket == "high":
        reasons.append("liquidity_matches_goal")

    # De-duplicate while preserving order.
    reasons = list(dict.fromkeys([r for r in reasons if r]))
    excludes = list(dict.fromkeys([r for r in excludes if r]))
    fit = max(0.0, min(100.0, fit))

    return fit, reasons, excludes


def _build_action(fit: float, upside_pct: float, fragility: str) -> str:
    frag = (fragility or "medium").lower()
    if fit >= 74 and upside_pct >= 0.10 and frag != "high":
        return "BUY"
    if fit <= 38 or frag == "high":
        return "SELL"
    return "HOLD"


def run_user_analyst(
    *,
    user_id: str | None,
    region: str | None = None,
    candidate_limit: int = 120,
    recommendation_limit: int = 12,
    run_gate: bool = True,
) -> dict[str, Any]:
    require_table("user_candidate_sets")
    require_table("user_recommendations")

    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    run_id = uuid.uuid4().hex
    now = now_iso()

    policy_row = get_user_strategy(user_id=uid, region=reg)
    policy = _policy_defaults(policy_row)

    # Load a broader packet universe than the final candidate list so policy changes
    # can materially reshape rankings for the same user.
    candidate_target = max(20, int(candidate_limit))
    packet_limit = max(600, min(5000, candidate_target * 10))
    packets = list_latest_shared_packets(region=reg, limit=packet_limit)
    if not packets:
        return {
            "ok": False,
            "error": "no_shared_symbol_packets",
            "run_id": run_id,
            "user_id": uid,
            "region": reg,
        }

    scored: list[dict[str, Any]] = []
    for packet in packets:
        sym = str(packet.get("symbol") or "").upper().strip()
        if not sym:
            continue

        fit, reasons, excludes = _score_packet(packet, policy)
        valuation = packet.get("valuation_json") if isinstance(packet.get("valuation_json"), dict) else {}
        risk = packet.get("risk_json") if isinstance(packet.get("risk_json"), dict) else {}
        industry = packet.get("industry_json") if isinstance(packet.get("industry_json"), dict) else {}
        management = packet.get("management_json") if isinstance(packet.get("management_json"), dict) else {}
        news = packet.get("news_json") if isinstance(packet.get("news_json"), dict) else {}

        upside = safe_float(valuation.get("upside_pct"), 0.0) or 0.0
        fragility = str(risk.get("fragility") or "medium")
        action = _build_action(fit, upside, fragility)

        quality = safe_float(packet.get("quality_score"), 50.0) or 50.0
        freshness = safe_float(packet.get("freshness_score"), 40.0) or 40.0
        confidence = max(0.05, min(0.95, (fit / 100.0) * 0.55 + (quality / 100.0) * 0.25 + (freshness / 100.0) * 0.20))

        scored.append(
            {
                "symbol": sym,
                "fit_score": fit,
                "fit_reasons": reasons,
                "excluded_reasons": excludes,
                "action": action,
                "confidence": confidence,
                "position_size_pct": min(
                    float(policy.get("max_position_size") or 0.12),
                    max(0.01, round(((fit / 100.0) * float(policy.get("max_position_size") or 0.12)), 4)),
                ),
                "target_json": valuation.get("target_range") if isinstance(valuation.get("target_range"), dict) else valuation,
                "risk_json": {
                    "fragility": fragility,
                    "risk_score": risk.get("risk_score"),
                    "max_drawdown": risk.get("max_drawdown"),
                    "liquidity_bucket": risk.get("liquidity_bucket"),
                },
                "thesis": str((packet.get("fundamentals_json") or {}).get("summary") or "")[:1200],
                "why_now": str(news.get("why_now") or "")[:700] or None,
                "industry_context_json": {
                    "sector": industry.get("sector"),
                    "industry": industry.get("industry"),
                    "stance": industry.get("stance"),
                    "summary": industry.get("summary"),
                },
                "management_context_json": {
                    "management_score": management.get("management_score"),
                    "governance_risks": management.get("governance_risks"),
                    "capital_allocation_notes": management.get("capital_allocation_notes"),
                },
                "key_risks_json": risk.get("red_flags") if isinstance(risk.get("red_flags"), list) else [],
                "falsifiers_json": (
                    [{"type": "price_break", "condition": "thesis_invalidated_if_drawdown_gt_25pct"}]
                    if str(action) == "BUY"
                    else []
                ),
                "triggers_json": news.get("triggers") if isinstance(news.get("triggers"), list) else [],
                "evidence_refs_json": packet.get("source_refs_json") if isinstance(packet.get("source_refs_json"), list) else [],
                "data_quality_score": quality,
                "freshness_score": freshness,
                "status": "draft",
                "blocked": any(
                    x in {"fragility_above_policy", "liquidity_below_goal", "insufficient_margin_of_safety"}
                    for x in excludes
                ),
            }
        )

    scored.sort(key=lambda x: (float(x.get("fit_score") or 0.0), float(x.get("confidence") or 0.0)), reverse=True)

    # Keep candidate set bounded while preserving policy-ranked ordering.
    scored = scored[:candidate_target]

    eligible = [row for row in scored if not bool(row.get("blocked"))]
    rec_pool = eligible if eligible else scored
    rec_limit = max(1, min(int(recommendation_limit), len(rec_pool)))
    selected = rec_pool[:rec_limit]

    with get_engine().begin() as conn:
        for row in scored:
            conn.execute(
                text(
                    f"""
                    INSERT INTO user_candidate_sets (
                      candidate_id, run_id, user_id, region, symbol,
                      fit_score, fit_reasons_json, excluded_reasons_json, created_at
                    ) VALUES (
                      :candidate_id, :run_id, :user_id, :region, :symbol,
                      :fit_score, {json_bind('fit_reasons_json')}, {json_bind('excluded_reasons_json')}, {ts_bind('created_at')}
                    )
                    ON CONFLICT (run_id, user_id, region, symbol) DO UPDATE SET
                      fit_score = EXCLUDED.fit_score,
                      fit_reasons_json = EXCLUDED.fit_reasons_json,
                      excluded_reasons_json = EXCLUDED.excluded_reasons_json,
                      created_at = EXCLUDED.created_at
                    """
                ),
                {
                    "candidate_id": uuid.uuid4().hex,
                    "run_id": run_id,
                    "user_id": uid,
                    "region": reg,
                    "symbol": row["symbol"],
                    "fit_score": row["fit_score"],
                    "fit_reasons_json": dumps_json(row["fit_reasons"]),
                    "excluded_reasons_json": dumps_json(row["excluded_reasons"]),
                    "created_at": now,
                },
            )

        for row in selected:
            conn.execute(
                text(
                    f"""
                    INSERT INTO user_recommendations (
                      recommendation_id, run_id, user_id, region, symbol, action,
                      confidence, position_size_pct, target_json, risk_json,
                      thesis, why_now, industry_context_json, management_context_json,
                      key_risks_json, falsifiers_json, triggers_json, evidence_refs_json,
                      data_quality_score, freshness_score, status, created_at, updated_at
                    ) VALUES (
                      :recommendation_id, :run_id, :user_id, :region, :symbol, :action,
                      :confidence, :position_size_pct, {json_bind('target_json')}, {json_bind('risk_json')},
                      :thesis, :why_now, {json_bind('industry_context_json')}, {json_bind('management_context_json')},
                      {json_bind('key_risks_json')}, {json_bind('falsifiers_json')}, {json_bind('triggers_json')}, {json_bind('evidence_refs_json')},
                      :data_quality_score, :freshness_score, :status, {ts_bind('created_at')}, {ts_bind('updated_at')}
                    )
                    ON CONFLICT (run_id, user_id, region, symbol) DO UPDATE SET
                      action = EXCLUDED.action,
                      confidence = EXCLUDED.confidence,
                      position_size_pct = EXCLUDED.position_size_pct,
                      target_json = EXCLUDED.target_json,
                      risk_json = EXCLUDED.risk_json,
                      thesis = EXCLUDED.thesis,
                      why_now = EXCLUDED.why_now,
                      industry_context_json = EXCLUDED.industry_context_json,
                      management_context_json = EXCLUDED.management_context_json,
                      key_risks_json = EXCLUDED.key_risks_json,
                      falsifiers_json = EXCLUDED.falsifiers_json,
                      triggers_json = EXCLUDED.triggers_json,
                      evidence_refs_json = EXCLUDED.evidence_refs_json,
                      data_quality_score = EXCLUDED.data_quality_score,
                      freshness_score = EXCLUDED.freshness_score,
                      status = EXCLUDED.status,
                      updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "recommendation_id": uuid.uuid4().hex,
                    "run_id": run_id,
                    "user_id": uid,
                    "region": reg,
                    "symbol": row["symbol"],
                    "action": row["action"],
                    "confidence": row["confidence"],
                    "position_size_pct": row["position_size_pct"],
                    "target_json": dumps_json(row["target_json"]),
                    "risk_json": dumps_json(row["risk_json"]),
                    "thesis": row["thesis"],
                    "why_now": row["why_now"],
                    "industry_context_json": dumps_json(row["industry_context_json"]),
                    "management_context_json": dumps_json(row["management_context_json"]),
                    "key_risks_json": dumps_json(row["key_risks_json"]),
                    "falsifiers_json": dumps_json(row["falsifiers_json"]),
                    "triggers_json": dumps_json(row["triggers_json"]),
                    "evidence_refs_json": dumps_json(row["evidence_refs_json"]),
                    "data_quality_score": row["data_quality_score"],
                    "freshness_score": row["freshness_score"],
                    "status": row["status"],
                    "created_at": now,
                    "updated_at": now,
                },
            )

    gate_out = None
    if run_gate:
        gate_out = run_recommendation_gate(
            run_id=run_id,
            user_id=uid,
            region=reg,
            min_evidence_refs=int(policy.get("evidence_min_sources") or 2),
        )

    return {
        "ok": True,
        "run_id": run_id,
        "user_id": uid,
        "region": reg,
        "policy": policy,
        "candidate_count": len(scored),
        "recommendation_count": len(selected),
        "gate": gate_out,
    }


def get_latest_user_analyst_meta(*, user_id: str | None, region: str | None = None) -> dict[str, Any] | None:
    require_table("user_recommendations")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_id, user_id, region,
                       MAX(created_at) AS created_at,
                       COUNT(*) AS recommendation_count,
                       AVG(confidence) AS avg_confidence,
                       AVG(freshness_score) AS avg_freshness
                FROM user_recommendations
                WHERE user_id=:user_id AND region=:region
                GROUP BY run_id, user_id, region
                ORDER BY MAX(created_at) DESC
                LIMIT 1
                """
            ),
            {"user_id": uid, "region": reg},
        ).mappings().first()
    return dict(row) if row else None


def get_latest_user_recommendations(
    *,
    user_id: str | None,
    region: str | None = None,
    limit: int = 20,
    status: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    require_table("user_recommendations")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    lim = max(1, min(int(limit), 100))

    where = ["user_id=:user_id", "region=:region"]
    params: dict[str, Any] = {"user_id": uid, "region": reg, "lim": lim}
    if status:
        where.append("status=:status")
        params["status"] = str(status)

    requested_run_id = str(run_id or "").strip()
    latest_run_sql = "SELECT run_id FROM user_recommendations WHERE " + " AND ".join(where) + " ORDER BY created_at DESC LIMIT 1"
    with get_engine().connect() as conn:
        resolved_run_id = requested_run_id
        if not resolved_run_id:
            latest = conn.execute(text(latest_run_sql), params).mappings().first()
            if latest:
                resolved_run_id = str(latest.get("run_id") or "")
        if not resolved_run_id:
            return {"count": 0, "run_id": None, "results": [], "user_id": uid, "region": reg}

        rows = conn.execute(
            text(
                """
                SELECT *
                FROM user_recommendations
                WHERE user_id=:user_id AND region=:region AND run_id=:run_id
                ORDER BY confidence DESC NULLS LAST, symbol ASC
                LIMIT :lim
                """
            ),
            {"user_id": uid, "region": reg, "run_id": resolved_run_id, "lim": lim},
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        rec = dict(r)
        for key, default in (
            ("target_json", {}),
            ("risk_json", {}),
            ("industry_context_json", {}),
            ("management_context_json", {}),
            ("key_risks_json", []),
            ("falsifiers_json", []),
            ("triggers_json", []),
            ("evidence_refs_json", []),
        ):
            rec[key] = loads_json(rec.get(key), default=default)
        out.append(rec)

    return {
        "count": len(out),
        "run_id": resolved_run_id,
        "requested_run_id": requested_run_id or None,
        "results": out,
        "user_id": uid,
        "region": reg,
    }


def get_latest_user_candidates(
    *,
    user_id: str | None,
    region: str | None = None,
    run_id: str | None = None,
    limit: int = 60,
) -> dict[str, Any]:
    require_table("user_candidate_sets")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    lim = max(1, min(int(limit), 200))
    req_run = str(run_id or "").strip()

    with get_engine().connect() as conn:
        resolved_run_id = req_run
        if not resolved_run_id:
            latest = conn.execute(
                text(
                    """
                    SELECT run_id
                    FROM user_candidate_sets
                    WHERE user_id=:user_id AND region=:region
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"user_id": uid, "region": reg},
            ).mappings().first()
            if not latest:
                return {"count": 0, "run_id": None, "results": [], "user_id": uid, "region": reg}
            resolved_run_id = str(latest.get("run_id") or "")

        rows = conn.execute(
            text(
                """
                SELECT *
                FROM user_candidate_sets
                WHERE user_id=:user_id AND region=:region AND run_id=:run_id
                ORDER BY fit_score DESC NULLS LAST, symbol ASC
                LIMIT :lim
                """
            ),
            {"user_id": uid, "region": reg, "run_id": resolved_run_id, "lim": lim},
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        rec = dict(r)
        rec["fit_reasons_json"] = loads_json(rec.get("fit_reasons_json"), default=[])
        rec["excluded_reasons_json"] = loads_json(rec.get("excluded_reasons_json"), default=[])
        out.append(rec)
    return {
        "count": len(out),
        "run_id": resolved_run_id,
        "results": out,
        "user_id": uid,
        "region": reg,
    }
