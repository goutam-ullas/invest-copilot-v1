from __future__ import annotations
import os
import re
import json
import difflib
from decimal import Decimal
from typing import Dict, Any, List, Tuple, Optional
from statistics import median
import logging
from functools import lru_cache

from .advisor_modules import session_store

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..data import market_data
from ..integrations.openai_llm import call_openai_json, LLMError
from ..db import get_engine
from .expectations import read_pref
from sqlalchemy import text, bindparam
from ..workers.durable_jobs import queue

from .analyst_agent import (
    create_agent_session,
    generate_agent_artifact,
    run_agent_artifact,
)
from .advisor_intent import (
    build_definitive_recommendations,
    build_execution_plan,
    evaluate_recommendation_policy,
    parse_intent_packet,
    verify_execution,
)
from .industry_analyst import list_latest_industry_insights

from .screener import (
    set_active_config_db,
    get_active_config_db,
    normalize_mode,
    MODE_MARKET_LEADERS,
    MODE_CATEGORY_WINNERS,
    MODE_LABELS,
)

logger = logging.getLogger(__name__)

ADVISOR_STRICT_GROUNDING_ENABLED = os.getenv("ADVISOR_STRICT_GROUNDING_ENABLED", "1").lower() in ("1", "true", "yes")


def _audit_advisor_numerics(text: str, context: dict) -> str:
    """Strip numeric claims not traceable to grounded context."""
    if not ADVISOR_STRICT_GROUNDING_ENABLED or not text:
        return text
    # Flatten context values to a set of numbers for matching
    _known_numbers: set[str] = set()
    def _extract_nums(obj, depth=0):
        if depth > 3:
            return
        if isinstance(obj, (int, float)):
            _known_numbers.add(f"{obj:.1f}")
            _known_numbers.add(f"{obj:.2f}")
            _known_numbers.add(str(int(obj)) if obj == int(obj) else "")
            # Also add percentage form
            if 0 < obj < 1:
                _known_numbers.add(f"{obj * 100:.1f}")
        elif isinstance(obj, dict):
            for v in obj.values():
                _extract_nums(v, depth + 1)
        elif isinstance(obj, (list, tuple)):
            for v in obj:
                _extract_nums(v, depth + 1)
    _extract_nums(context)
    _known_numbers.discard("")

    # Find percentage claims like "11% yield" or "$500 upside"
    pattern = r'(\d+\.?\d*)\s*%\s*(yield|dividend|income|growth)'
    flagged = []
    for match in re.finditer(pattern, text, re.IGNORECASE):
        num_str = match.group(1)
        if num_str not in _known_numbers and f"{float(num_str):.1f}" not in _known_numbers:
            flagged.append(match.group(0))

    # Replace flagged claims with cautious language
    result = text
    for claim in flagged:
        result = result.replace(claim, "[data not available for this metric]")
        logger.warning("advisor_audit: stripped ungrounded claim '%s'", claim)

    return result


def _universe_table_for_region(region: str | None) -> str:
    r = (region or "us").strip().lower()
    if r in {"india", "in"}:
        return settings.UNIVERSE_INDIA_TABLE
    return settings.UNIVERSE_US_TABLE


def _discovery_region_filter_sql(region: str | None) -> str:
    """
    Region filter for shared screen_universe reads.
    Keeps advisor discovery-status checks aligned with discovery/screener semantics.
    """
    has_country = _table_has_column("screen_universe", "country")
    r = (region or "us").strip().lower()
    if r in {"india", "in"}:
        if has_country:
            return "AND (UPPER(COALESCE(country, '')) = 'INDIA' OR UPPER(symbol) LIKE '%.NS')"
        return "AND UPPER(symbol) LIKE '%.NS'"
    if has_country:
        return (
            "AND (UPPER(COALESCE(country, '')) = 'UNITED STATES' "
            "OR ((country IS NULL OR country = '') AND UPPER(symbol) NOT LIKE '%.NS'))"
        )
    return "AND UPPER(symbol) NOT LIKE '%.NS'"


def _advisor_response_style(question: str | None) -> str:
    """
    Product policy: advisor should always sound conversational.
    We still keep factual grounding and concise bullets, but avoid rigid templates.
    """
    return "conversational"


def _ensure_advisor_session_table() -> None:
    session_store.ensure_advisor_session_table()


def _load_advisor_session(session_id: str | None, user_id: str | None = None) -> tuple[str, dict[str, Any]]:
    try:
        return session_store.load_advisor_session(session_id, user_id=user_id)
    except TypeError:
        # Backward-compatible shim for tests/legacy monkeypatches that only accept (session_id).
        return session_store.load_advisor_session(session_id)  # type: ignore[misc]


def _save_advisor_session(session_id: str, state: dict[str, Any], user_id: str | None = None) -> None:
    try:
        session_store.save_advisor_session(session_id, state, user_id=user_id)
    except TypeError:
        # Backward-compatible shim for tests/legacy monkeypatches that only accept (session_id, state).
        session_store.save_advisor_session(session_id, state)  # type: ignore[misc]


def _is_followup_question(question: str | None) -> bool:
    return session_store.is_followup_question(question)


def _attach_router_metadata(
    response: dict[str, Any],
    *,
    intent_packet: dict[str, Any],
    execution_plan: dict[str, Any],
    policy_gate: dict[str, Any] | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    no_recommendation_reason: str | None = None,
) -> dict[str, Any]:
    out = dict(response or {})
    out["intent_packet"] = intent_packet
    out["execution_plan"] = execution_plan
    if policy_gate is not None:
        out["policy_gate"] = policy_gate
    if recommendations is not None:
        out["recommendations"] = recommendations
    if no_recommendation_reason is not None:
        out["no_recommendation_reason"] = no_recommendation_reason
    out["execution_verified"] = verify_execution(execution_plan, out)
    return out


def _extract_analyst_rows_from_grounded(grounded: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    ctx = grounded.get("context") if isinstance(grounded.get("context"), dict) else {}
    symbol_specific = ctx.get("symbol_specific") if isinstance(ctx.get("symbol_specific"), list) else []
    for r in symbol_specific:
        if not isinstance(r, dict):
            continue
        if r.get("symbol"):
            out.append(dict(r))
    if out:
        return out
    enriched = ctx.get("candidates") if isinstance(ctx.get("candidates"), list) else []
    for r in enriched:
        if not isinstance(r, dict) or not r.get("symbol"):
            continue
        if not r.get("analyst_view"):
            continue
        out.append(
            {
                "symbol": r.get("symbol"),
                "analyst_view": r.get("analyst_view"),
                "conviction": r.get("analyst_conviction"),
                "explanation_short": r.get("analyst_note"),
                "upside_pct": None,
                "target_range": None,
                "price_snapshot": {
                    "price": r.get("price"),
                    "asof_ts": r.get("price_asof_ts"),
                    "source": r.get("price_source"),
                },
                "checklist_json": {"evidence_count": 1, "evidence_ids": []},
            }
        )
    return out


def _load_latest_screen_sector_industry_by_symbol(
    *,
    symbols: list[str],
    region: str | None,
    user_id: str | None,
) -> dict[str, dict[str, Any]]:
    if not symbols:
        return {}
    has_screen_user = _table_has_column("screen_results", "user_id")
    scope_user_id = normalize_user_id(user_id)
    params: dict[str, Any] = {
        "region": region,
        "syms": [str(s or "").upper().strip() for s in symbols if str(s or "").strip()],
        "user_id": scope_user_id,
    }
    if not params["syms"]:
        return {}
    with get_engine().connect() as conn:
        rt_sql = (
            """
            SELECT MAX(run_ts) AS run_ts
            FROM screen_results
            WHERE (:region IS NULL OR region = :region)
            {user_clause}
            """
        ).format(user_clause="AND user_id = :user_id" if has_screen_user else "")
        rt_row = conn.execute(text(rt_sql), {"region": region, "user_id": scope_user_id}).mappings().first()
        run_ts = (rt_row or {}).get("run_ts")
        if not run_ts:
            return {}
        rows_sql = (
            """
            SELECT symbol, sector, industry
            FROM screen_results
            WHERE run_ts = :run_ts
              AND symbol IN :syms
              AND (:region IS NULL OR region = :region)
              {user_clause}
            """
        ).format(user_clause="AND user_id = :user_id" if has_screen_user else "")
        rows = conn.execute(
            text(rows_sql).bindparams(bindparam("syms", expanding=True)),
            {
                "run_ts": run_ts,
                "region": region,
                "user_id": scope_user_id,
                "syms": params["syms"],
            },
        ).mappings().all()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r.get("symbol") or "").upper().strip()
        if not sym:
            continue
        out[sym] = {
            "sector": str(r.get("sector") or "").strip() or None,
            "industry": str(r.get("industry") or "").strip() or None,
        }
    return out


def _attach_industry_context(
    analyst_rows: list[dict[str, Any]] | None,
    *,
    region: str | None,
    user_id: str | None,
) -> list[dict[str, Any]]:
    rows = [dict(r) for r in (analyst_rows or []) if isinstance(r, dict) and r.get("symbol")]
    if not rows:
        return []
    try:
        insights = list_latest_industry_insights(region=region, user_id=user_id, limit=400)
    except Exception:
        insights = []

    by_industry: dict[str, dict[str, Any]] = {}
    by_sector: dict[str, dict[str, Any]] = {}
    for rec in insights:
        if not isinstance(rec, dict):
            continue
        industry = str(rec.get("industry") or "").strip().lower()
        sector = str(rec.get("sector") or "").strip().lower()
        if industry:
            by_industry[industry] = rec
        if sector:
            by_sector[sector] = rec

    symbols = [str(r.get("symbol") or "").upper().strip() for r in rows if r.get("symbol")]
    screen_map = _load_latest_screen_sector_industry_by_symbol(symbols=symbols, region=region, user_id=user_id)

    # Phase 4c (real-economy depth program): forward demand/supply + variant per
    # industry, batched into a dict for per-row attach. Flag-gated (ship-dark);
    # degrades to {} on any failure so the existing context is unaffected.
    re_by_industry: dict[str, dict[str, Any]] = {}
    if os.getenv("ADVISOR_REAL_ECONOMY_ENABLED", "0").lower() in ("1", "true", "yes"):
        try:
            import json as _json
            from ..db import get_engine as _get_engine
            from sqlalchemy import text as _text
            with _get_engine().connect() as _c:
                _rows = _c.execute(_text("""
                    SELECT io.industry, io.demand_supply_balance, io.pricing_power,
                           io.margin_direction, io.variant_vs_consensus_json,
                           io.demand_composition_json
                    FROM industry_outlook io
                    JOIN (SELECT industry, MAX(as_of_date) md FROM industry_outlook GROUP BY industry) l
                      ON l.industry = io.industry AND l.md = io.as_of_date
                    WHERE io.demand_supply_balance IS NOT NULL
                """)).fetchall()
            for _r in _rows:
                try:
                    _vc = _json.loads(_r[4]) if isinstance(_r[4], str) else (_r[4] or None)
                except Exception:
                    _vc = None
                try:
                    _dc = _json.loads(_r[5]) if isinstance(_r[5], str) else (_r[5] or None)
                except Exception:
                    _dc = None
                _entry = {
                    "demand_supply_balance": float(_r[1]) if _r[1] is not None else None,
                    "pricing_power": _r[2],
                    "margin_direction": _r[3],
                    "variant": (_vc.get("claim") if isinstance(_vc, dict) and _vc.get("has_variant") else None),
                }
                # Phase 6: the headline demand decomposed into named end-markets,
                # so chat can answer "who's exposed / which part is driving it".
                if isinstance(_dc, dict) and isinstance(_dc.get("components"), list) and _dc["components"]:
                    _entry["composition"] = [
                        {k: comp.get(k) for k in ("name", "share_pct", "growth", "trend") if comp.get(k) is not None}
                        for comp in _dc["components"][:4] if isinstance(comp, dict) and comp.get("name")
                    ]
                    if _dc.get("swing_factor"):
                        _entry["swing_factor"] = _dc["swing_factor"]
                re_by_industry[str(_r[0]).strip().lower()] = _entry
        except Exception:
            re_by_industry = {}

    out: list[dict[str, Any]] = []
    for r in rows:
        sym = str(r.get("symbol") or "").upper().strip()
        row = dict(r)
        fallback_meta = screen_map.get(sym) or {}
        sector = str(row.get("sector") or fallback_meta.get("sector") or "").strip() or None
        industry = str(row.get("industry") or fallback_meta.get("industry") or "").strip() or None
        if sector:
            row["sector"] = sector
        if industry:
            row["industry"] = industry

        insight = None
        if industry:
            insight = by_industry.get(industry.lower())
        if insight is None and sector:
            insight = by_sector.get(sector.lower())
        if insight is not None:
            row["industry_context"] = {
                "sector": insight.get("sector") or sector,
                "industry": insight.get("industry") or industry,
                "stance": insight.get("stance"),
                "summary": insight.get("summary"),
                "symbols_count": insight.get("symbols_count"),
                "top_symbols": insight.get("top_symbols_json") if isinstance(insight.get("top_symbols_json"), list) else [],
            }
        if re_by_industry and industry:
            rec_re = re_by_industry.get(industry.lower())
            if rec_re:
                row["real_economy_context"] = rec_re
        out.append(row)
    return out


def _delegate_to_consumer_analyst_agent(
    *,
    question: str,
    user_id: str,
    region: str | None,
) -> dict[str, Any]:
    session = create_agent_session(
        objective=question,
        strategy_note="Delegated by consumer advisor agent.",
        risk_profile=None,
        region=region,
        user_id=user_id,
    )
    sid = str(session.get("session_id") or "").strip()
    if not sid:
        raise RuntimeError("advisor_delegation_session_failed")
    artifact = generate_agent_artifact(
        session_id=sid,
        user_id=user_id,
        force_new_version=True,
        use_llm=True,
    )
    aid = str(artifact.get("artifact_id") or "").strip() or None
    state = queue.submit(
        job_name="analyst.agent.pipeline",
        payload={
            "session_id": sid,
            "artifact_id": aid,
            "region": region,
            "user_id": user_id,
            "delegated_by": "consumer_advisor_agent",
        },
        max_attempts=1,
        fn=lambda: run_agent_artifact(
            session_id=sid,
            artifact_id=aid,
            region_override=region,
            user_id=user_id,
        ),
    )
    return {
        "session_id": sid,
        "artifact_id": aid,
        "artifact_version": artifact.get("version"),
        "run_id": state.run_id,
        "run_status": state.status,
    }

# ----------------------------
# Existing entry point (keep as-is if you already have it)
# ----------------------------
def answer_question(
    question: str,
    top_n: int = 5,
    session_id: str | None = None,
    user_id: str | None = None,
) -> Dict[str, Any]:
    """
    Placeholder: keep your existing logic.
    This function should return:
      { "insight": "...", "candidates": [...], "key_points": [...] }
    """
    scope_user_id = normalize_user_id(user_id)
    region = _get_advisor_region(user_id=scope_user_id)
    sid, session_state = _load_advisor_session(session_id, user_id=scope_user_id)
    style = _advisor_response_style(question)
    intent_packet = parse_intent_packet(question)
    execution_plan = build_execution_plan(intent_packet, region=region, top_n=top_n)

    # Demand-driven data freshness: ensure symbols mentioned in the question
    # have fresh data before analysis. This prevents stale valuation/consensus.
    try:
        from .pipeline_orchestrator import ensure_fresh
        symbols_in_question = [
            s.upper() for s in (intent_packet.get("symbols") or [])
            if isinstance(s, str) and len(s) <= 6
        ]
        for sym in symbols_in_question[:5]:  # cap at 5 to avoid latency
            ensure_fresh(sym, sources=["consensus", "price", "technical"], region=region)
    except Exception as _ef_err:
        logger.debug("ensure_fresh in advisor failed (non-blocking): %s", _ef_err)
    is_reco_plan = str(execution_plan.get("plan_type") or "") == "direct_recommendation_with_policy_gate"

    if str(execution_plan.get("plan_type") or "") == "delegate_consumer_analyst":
        try:
            handoff = _delegate_to_consumer_analyst_agent(
                question=question,
                user_id=scope_user_id,
                region=region,
            )
            session_state["last_question"] = str(question or "")
            session_state["last_handoff"] = handoff
            _save_advisor_session(sid, session_state, user_id=scope_user_id)
            resp = {
                "insight": "I delegated this to your consumer analyst agent and started the analysis pipeline.",
                "candidates": [],
                "key_points": [
                    "The advisor triggered a per-user analyst-agent run.",
                    "Use the returned run_id to track progress in /engines/runs/{run_id}.",
                ],
                "mode": "delegated",
                "style": style,
                "session_id": sid,
                "delegated": True,
                "handoff": handoff,
            }
            return _attach_router_metadata(
                resp,
                intent_packet=intent_packet,
                execution_plan=execution_plan,
            )
        except Exception:
            logger.exception("advisor delegation failed")

    asked_symbols = _extract_question_symbols(question, user_id=scope_user_id)
    prior_symbols = session_state.get("last_symbols") if isinstance(session_state.get("last_symbols"), list) else []
    prior_pair = session_state.get("last_comparison_pair") if isinstance(session_state.get("last_comparison_pair"), list) else []
    if not asked_symbols and _is_followup_question(question) and prior_symbols:
        asked_symbols = [str(s).upper() for s in prior_symbols if str(s).strip()][:2]
    # If this looks like a "why score differs" follow-up with only one symbol, include previous pair mate.
    ql = (question or "").lower()
    asks_score_why = any(k in ql for k in ["why", "composite", "score", "rank", "higher", "lower"])
    if asks_score_why and len(asked_symbols) == 1 and len(prior_pair) == 2:
        mate = prior_pair[1] if asked_symbols[0] == prior_pair[0] else prior_pair[0]
        if mate and mate not in asked_symbols:
            asked_symbols.append(str(mate).upper())

    direct_symbol_rows = _lookup_latest_analyst_symbols(asked_symbols, region=region, user_id=scope_user_id)
    direct_symbol_rows = _attach_industry_context(direct_symbol_rows, region=region, user_id=scope_user_id)
    if direct_symbol_rows:
        deterministic_direct = _build_symbol_comparison_response(
            question,
            direct_symbol_rows,
            user_id=scope_user_id,
            style=style,
        )
        if deterministic_direct:
            syms = [str(c.get("symbol") or "").upper() for c in deterministic_direct.get("candidates", []) if c.get("symbol")]
            session_state["last_symbols"] = syms[:3]
            if len(syms) >= 2:
                session_state["last_comparison_pair"] = syms[:2]
            session_state["last_question"] = str(question or "")
            _save_advisor_session(sid, session_state, user_id=scope_user_id)
            deterministic_direct["session_id"] = sid
            gate = evaluate_recommendation_policy(intent_packet=intent_packet, analyst_rows=direct_symbol_rows) if is_reco_plan else None
            if is_reco_plan:
                if gate.get("ready"):
                    recs = build_definitive_recommendations(direct_symbol_rows, max_items=3)
                    deterministic_direct["recommendations"] = recs
                else:
                    deterministic_direct["no_recommendation_reason"] = "; ".join(gate.get("reasons") or []) or "policy_gate_blocked"
            return _attach_router_metadata(
                deterministic_direct,
                intent_packet=intent_packet,
                execution_plan=execution_plan,
                policy_gate=gate,
                recommendations=(deterministic_direct.get("recommendations") if is_reco_plan else None),
                no_recommendation_reason=(deterministic_direct.get("no_recommendation_reason") if is_reco_plan else None),
            )
    try:
        grounded = _get_grounded_context(
            limit=_sanitize_limit(top_n),
            region=region,
            question=question,
            user_id=scope_user_id,
        )
    except Exception:
        logger.exception("advisor grounded context failed")
        grounded = {
            "context": {},
            "candidates": [],
            "key_points": [
                "Grounded context is temporarily unavailable.",
                "Retry in a few seconds.",
            ],
            "insight": "Grounded context unavailable. Please retry shortly.",
        }
    fallback_insight = (
        grounded.get("insight")
        or "I can answer research questions or adjust strategy weights when you ask."
    )
    symbol_specific = (
        grounded.get("context", {}).get("symbol_specific", [])
        if isinstance(grounded.get("context"), dict)
        else []
    )
    symbol_specific = _attach_industry_context(symbol_specific, region=region, user_id=scope_user_id)
    symbol_specific_screener = (
        grounded.get("context", {}).get("symbol_specific_screener", [])
        if isinstance(grounded.get("context"), dict)
        else []
    )
    symbol_status = (
        grounded.get("context", {}).get("asked_symbol_status", {})
        if isinstance(grounded.get("context"), dict)
        else {}
    )
    if isinstance(symbol_specific, list) and symbol_specific:
        deterministic = _build_symbol_comparison_response(
            question,
            symbol_specific,
            user_id=scope_user_id,
            style=style,
        )
        if deterministic:
            syms = [str(c.get("symbol") or "").upper() for c in deterministic.get("candidates", []) if c.get("symbol")]
            session_state["last_symbols"] = syms[:3]
            if len(syms) >= 2:
                session_state["last_comparison_pair"] = syms[:2]
            session_state["last_question"] = str(question or "")
            _save_advisor_session(sid, session_state, user_id=scope_user_id)
            deterministic["session_id"] = sid
            gate = evaluate_recommendation_policy(intent_packet=intent_packet, analyst_rows=symbol_specific) if is_reco_plan else None
            recs = build_definitive_recommendations(symbol_specific, max_items=3) if (gate and gate.get("ready")) else None
            no_reason = None
            if gate and not gate.get("ready"):
                no_reason = "; ".join(gate.get("reasons") or []) or "policy_gate_blocked"
            return _attach_router_metadata(
                deterministic,
                intent_packet=intent_packet,
                execution_plan=execution_plan,
                policy_gate=gate,
                recommendations=recs,
                no_recommendation_reason=no_reason,
            )
    if asked_symbols and (
        (isinstance(symbol_specific_screener, list) and symbol_specific_screener)
        or isinstance(symbol_status, dict)
    ):
        deterministic_status = _build_symbol_status_response(
            question=question,
            asked_symbols=asked_symbols,
            symbol_status=symbol_status if isinstance(symbol_status, dict) else {},
            symbol_specific_screener=symbol_specific_screener if isinstance(symbol_specific_screener, list) else [],
            style=style,
        )
        if deterministic_status:
            syms = [str(c.get("symbol") or "").upper() for c in deterministic_status.get("candidates", []) if c.get("symbol")]
            if syms:
                session_state["last_symbols"] = syms[:3]
            session_state["last_question"] = str(question or "")
            _save_advisor_session(sid, session_state, user_id=scope_user_id)
            deterministic_status["session_id"] = sid
            return _attach_router_metadata(
                deterministic_status,
                intent_packet=intent_packet,
                execution_plan=execution_plan,
            )

    if is_reco_plan:
        analyst_rows = _extract_analyst_rows_from_grounded(grounded)
        analyst_rows = _attach_industry_context(analyst_rows, region=region, user_id=scope_user_id)
        gate = evaluate_recommendation_policy(intent_packet=intent_packet, analyst_rows=analyst_rows)
        if gate.get("ready"):
            recs = build_definitive_recommendations(analyst_rows, max_items=3)
            insight = "Here are my current actionable recommendations from the latest grounded analyst evidence."
            if recs:
                top = recs[0]
                insight = (
                    f"Top current action: {top.get('action')} {top.get('symbol')} "
                    f"(confidence {round(float(top.get('confidence') or 0.0) * 100.0, 1)}%)."
                )
            resp = {
                "insight": insight,
                "candidates": grounded.get("candidates", []),
                "key_points": grounded.get("key_points", [])[:3],
                "mode": "rules",
                "style": style,
                "session_id": sid,
                "recommendations": recs,
            }
            session_state["last_symbols"] = [str(r.get("symbol") or "").upper() for r in recs if r.get("symbol")][:3]
            session_state["last_question"] = str(question or "")
            _save_advisor_session(sid, session_state, user_id=scope_user_id)
            return _attach_router_metadata(
                resp,
                intent_packet=intent_packet,
                execution_plan=execution_plan,
                policy_gate=gate,
                recommendations=recs,
            )
        resp = {
            "insight": "I can’t issue a definitive stock recommendation yet because the readiness gate failed.",
            "candidates": grounded.get("candidates", []),
            "key_points": (gate.get("remediation") or [])[:3] or [
                "Run shared-data refresh.",
                "Run shared-analyst refresh.",
                "Retry recommendation after readiness improves.",
            ],
            "mode": "rules",
            "style": style,
            "session_id": sid,
            "no_recommendation_reason": "; ".join(gate.get("reasons") or []) or "policy_gate_blocked",
        }
        session_state["last_question"] = str(question or "")
        _save_advisor_session(sid, session_state, user_id=scope_user_id)
        return _attach_router_metadata(
            resp,
            intent_packet=intent_packet,
            execution_plan=execution_plan,
            policy_gate=gate,
            no_recommendation_reason=resp.get("no_recommendation_reason"),
        )

    if settings.ADVISOR_USE_LLM and settings.OPENAI_API_KEY:
        system = (
            "You are a world-class investment research assistant. "
            "Be concise, natural, and grounded strictly in provided data. "
            "Do not invent facts. Do not fabricate numeric metrics. "
            "CRITICAL: Only reference metrics that appear in the 'Known data' section below. "
            "If a metric (yield, dividend income, income, earnings growth, etc.) is NOT in the data, "
            "say 'that data is not currently available' — NEVER estimate or invent a number. "
            "If forecasts are requested, use historical trends only as a proxy and state that explicitly."
        )
        schema = {
            "insight": "short answer in natural language",
            "key_points": ["optional concise bullets with evidence/caveats"],
            "candidates": [
                {"symbol": "optional ticker", "rationale": "short rationale grounded in data"}
            ],
            "style": "conversational or structured",
        }
        try:
            context = json.dumps(grounded.get("context", {}), indent=2)
            style_rules = (
                "Use conversational style. Write like a credible analyst speaking directly to a client. "
                "Avoid rigid templates and avoid repeating obvious fields unless they support a decision."
                if style == "conversational"
                else
                "Use light structure for clarity: one thesis sentence, then concise supporting bullets. "
                "For comparisons/decisions, include a direct recommendation and the key deciding factors."
            )
            # Compute unavailable metrics for strict grounding
            _ctx_keys = set()
            if isinstance(grounded.get("context"), dict):
                _ctx_keys = set(str(k).lower() for k in grounded["context"].keys())
                # Recursively collect nested keys
                for v in grounded["context"].values():
                    if isinstance(v, dict):
                        _ctx_keys.update(str(k).lower() for k in v.keys())
            _common_metrics = ["yield", "dividend_income", "income", "dividend_growth",
                               "earnings_growth", "revenue_growth", "free_cash_flow",
                               "book_value", "debt_ratio", "interest_coverage"]
            _unavailable = [m for m in _common_metrics if not any(m in k for k in _ctx_keys)]
            negative_context = ""
            if ADVISOR_STRICT_GROUNDING_ENABLED and _unavailable:
                negative_context = (
                    f"\n\nNOT AVAILABLE in data (do NOT mention or estimate these): "
                    f"{', '.join(_unavailable)}. "
                    "If the user asks about any of these, say the data is not currently available."
                )

            prompt = (
                f"{question}\n\nKnown data (use only if relevant):\n{context}{negative_context}\n\n"
                "Output rules:\n"
                f"- {style_rules}\n"
                "- If the question implies forecasts, explicitly say you are using historical trends as a proxy.\n"
                "- If data is insufficient, ask for a screener/analyst run or clarify inputs.\n"
                "- IMPORTANT: if asked_symbol_status indicates a symbol is in universe/discovery but not shortlisted, explain it was screened out by current strategy/weights.\n"
                "- Do not imply the user failed to provide data when pipeline status already explains availability.\n"
                "- Provide a clear BUY/HOLD/SELL recommendation when asked for a decision.\n"
                "- Include valuation vs peers using multiples if price targets are not available.\n"
                "- Include a brief comparison vs other analysts (use internal quant/analyst view and sell-side consensus if provided).\n"
            )
            out = call_openai_json(system, prompt, schema, use_case="advisor_chat")
            # Audit numeric claims against grounded context
            if ADVISOR_STRICT_GROUNDING_ENABLED:
                ctx_data = grounded.get("context", {})
                if isinstance(out.get("insight"), str):
                    out["insight"] = _audit_advisor_numerics(out["insight"], ctx_data)
                if isinstance(out.get("key_points"), list):
                    out["key_points"] = [
                        _audit_advisor_numerics(str(p), ctx_data) if isinstance(p, str) else p
                        for p in out["key_points"]
                    ]
            llm_points = out.get("key_points") if isinstance(out.get("key_points"), list) else grounded.get("key_points", [])
            if style == "conversational" and isinstance(llm_points, list):
                llm_points = [str(x).strip() for x in llm_points if str(x).strip()][:3]
            return _attach_router_metadata(
                {
                "insight": str(out.get("insight") or "").strip() or fallback_insight,
                "candidates": out.get("candidates") if isinstance(out.get("candidates"), list) else grounded.get("candidates", []),
                "key_points": llm_points,
                "mode": "llm",
                "style": style,
                "session_id": sid,
                },
                intent_packet=intent_packet,
                execution_plan=execution_plan,
            )
        except LLMError:
            pass
        except Exception:
            pass

    resp = {
        "insight": fallback_insight,
        "candidates": grounded.get("candidates", []),
        "key_points": grounded.get("key_points", []) or [
            "I can use historical trends as a proxy when forecasts are unavailable.",
            "Ask me to refine a thesis or narrow the universe by sector, region, or risk.",
        ],
        "mode": "rules",
        "style": style,
        "session_id": sid,
    }
    cands = resp.get("candidates") if isinstance(resp.get("candidates"), list) else []
    syms = [str(c.get("symbol") or "").upper() for c in cands if isinstance(c, dict) and c.get("symbol")]
    session_state["last_symbols"] = syms[:3]
    if len(syms) >= 2:
        session_state["last_comparison_pair"] = syms[:2]
    session_state["last_question"] = str(question or "")
    _save_advisor_session(sid, session_state, user_id=scope_user_id)
    return _attach_router_metadata(
        resp,
        intent_packet=intent_packet,
        execution_plan=execution_plan,
    )


# ----------------------------
# NEW: rules-first mapping prompt -> screener config
# ----------------------------

def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))

def _normalize_weights(w: Dict[str, float]) -> Dict[str, float]:
    # clamp and normalize to sum=1; if sum==0 fallback to equal weights
    keys = ["w_growth", "w_mom", "w_value", "w_quality", "w_risk"]
    w2 = {k: _clamp01(w.get(k, 0.0)) for k in keys}
    s = sum(w2.values())
    if s <= 1e-12:
        return {k: 0.2 for k in keys}
    return {k: (v / s) for k, v in w2.items()}

def _tokenize(prompt: str) -> str:
    return re.sub(r"\s+", " ", (prompt or "").strip().lower())

def _choose_mode(p: str) -> str:
    # "within each industry", "relative to peers", "sector winners"
    sectorish = any(kw in p for kw in [
        "within each sector", "within each industry", "relative to peers", "peer group",
        "sector", "industry", "category winners", "within categories", "per sector"
    ])
    return MODE_CATEGORY_WINNERS if sectorish else MODE_MARKET_LEADERS

def _base_weights() -> Dict[str, float]:
    # balanced base
    return {
        "w_growth": 0.20,
        "w_mom": 0.20,
        "w_value": 0.20,
        "w_quality": 0.20,
        "w_risk": 0.20,
    }

def _apply_intent_shifts(p: str, w: Dict[str, float]) -> Tuple[Dict[str, float], List[str]]:
    """
    Returns (weights, reasons).
    Simple, explainable, and safe for state changes.
    """
    reasons: List[str] = []

    def bump(k: str, delta: float, reason: str):
        w[k] = w.get(k, 0.0) + delta
        reasons.append(reason)

    # Value / cheap / undervalued
    if any(kw in p for kw in ["undervalued", "cheap", "value", "discount", "bargain", "below intrinsic"]):
        bump("w_value", +0.20, "You asked for undervalued/value ideas → increased **Undervalued**.")

    # Fundamentals / quality
    if any(kw in p for kw in ["fundamental", "fundamentals", "quality", "strong balance sheet",
                              "profitability", "moat", "financial strength", "solid"]):
        bump("w_quality", +0.20, "You asked for solid fundamentals/quality → increased **Financial strength**.")

    # Growth potential
    if any(kw in p for kw in ["growth", "growing", "future potential", "long term", "long-term", "expanding"]):
        bump("w_growth", +0.20, "You asked for growth potential → increased **Growth potential**.")

    # Momentum / trend
    if any(kw in p for kw in ["momentum", "trending", "recent winners", "breakout", "hot", "strength"]):
        bump("w_mom", +0.20, "You asked for recent winners/momentum → increased **Recent winners**.")

    # Lower risk / stability
    if any(kw in p for kw in ["low risk", "lower risk", "stable", "stability", "defensive", "safer", "conservative"]):
        bump("w_risk", +0.25, "You asked for stability/lower risk → increased **Stability** (risk penalty).")
        # when user wants stability, damp momentum a bit
        bump("w_mom", -0.10, "Stability preference → slightly reduced **Recent winners** (often more volatile).")

    # If user explicitly wants riskier/aggressive
    if any(kw in p for kw in ["aggressive", "high risk", "risk-on", "speculative"]):
        bump("w_risk", -0.15, "Aggressive/risk-on preference → reduced **Stability** (risk penalty).")
        bump("w_mom", +0.10, "Aggressive preference → slightly increased **Recent winners**.")

    # Risk-adjusted / long-horizon bias (default to stability + quality)
    if any(kw in p for kw in ["risk-adjusted", "sharpe", "sortino", "downside", "low volatility"]):
        bump("w_risk", +0.20, "Risk-adjusted focus → increased **Stability** (risk penalty).")
        bump("w_quality", +0.15, "Risk-adjusted focus → increased **Financial strength**.")
        bump("w_mom", -0.10, "Risk-adjusted focus → reduced **Recent winners**.")

    if any(kw in p for kw in ["5 year", "5-year", "five year", "long horizon", "long-term", "multi-year"]):
        bump("w_quality", +0.10, "Long horizon → increased **Financial strength**.")
        bump("w_value", +0.10, "Long horizon → increased **Undervalued**.")
        bump("w_mom", -0.05, "Long horizon → slightly reduced **Recent winners**.")

    return w, reasons

def _make_rationale(prompt: str, mode: str, w: Dict[str, float]) -> str:
    mode_label = MODE_LABELS.get(mode, "Market Leaders")
    # short human string
    parts = []
    # pick top 2 weights to describe intent
    ordered = sorted(w.items(), key=lambda kv: kv[1], reverse=True)
    top = [k for k, _ in ordered[:2]]
    pretty = {
        "w_growth": "growth potential",
        "w_mom": "recent winners",
        "w_value": "undervalued",
        "w_quality": "financial strength",
        "w_risk": "stability",
    }
    parts = [pretty.get(k, k) for k in top]
    return f"{mode_label}: emphasizing {parts[0]} and {parts[1]}. (From: “{prompt.strip()}”)"


def _llm_parse_intent(prompt: str) -> Optional[dict[str, Any]]:
    system = (
        "Extract portfolio screening intent. Return JSON only. "
        "Use bias values in [-1, 1] where positive increases weight."
    )
    schema = {
        "objective": "e.g. risk_adjusted_return | growth | value | income | momentum | capital_preservation",
        "horizon_years": 5,
        "risk_tolerance": "low | medium | high",
        "biases": {
            "value": 0.0,
            "growth": 0.0,
            "quality": 0.0,
            "momentum": 0.0,
            "stability": 0.0
        },
        "constraints": ["optional constraints or exclusions"],
        "ask_followup": "optional question if ambiguous",
        "confidence": 0.0
    }
    try:
        return call_openai_json(system, prompt, schema, use_case="advisor_chat")
    except LLMError:
        return None


def _apply_llm_biases(w: Dict[str, float], llm: dict[str, Any]) -> Tuple[Dict[str, float], List[str]]:
    reasons: List[str] = []
    biases = llm.get("biases") if isinstance(llm.get("biases"), dict) else {}

    def bump(k: str, delta: float, reason: str):
        w[k] = w.get(k, 0.0) + delta
        reasons.append(reason)

    def bias_delta(x: Any) -> float:
        try:
            v = float(x)
        except Exception:
            return 0.0
        return max(-1.0, min(1.0, v)) * 0.2

    bias_map = {
        "value": ("w_value", "LLM bias toward value → increased **Undervalued**."),
        "growth": ("w_growth", "LLM bias toward growth → increased **Growth potential**."),
        "quality": ("w_quality", "LLM bias toward quality → increased **Financial strength**."),
        "momentum": ("w_mom", "LLM bias toward momentum → increased **Recent winners**."),
        "stability": ("w_risk", "LLM bias toward stability → increased **Stability** (risk penalty)."),
    }

    for key, (weight_key, reason) in bias_map.items():
        if key in biases:
            delta = bias_delta(biases.get(key))
            if abs(delta) > 1e-6:
                bump(weight_key, delta, reason)

    objective = str(llm.get("objective") or "").lower()
    if "risk" in objective and "adjust" in objective:
        bump("w_risk", +0.15, "LLM objective risk-adjusted → increased **Stability**.")
        bump("w_quality", +0.10, "LLM objective risk-adjusted → increased **Financial strength**.")
        bump("w_mom", -0.08, "LLM objective risk-adjusted → reduced **Recent winners**.")

    horizon = llm.get("horizon_years")
    try:
        horizon = float(horizon) if horizon is not None else None
    except Exception:
        horizon = None
    if horizon and horizon >= 5:
        bump("w_quality", +0.08, "LLM horizon >=5y → increased **Financial strength**.")
        bump("w_value", +0.06, "LLM horizon >=5y → increased **Undervalued**.")
        bump("w_mom", -0.05, "LLM horizon >=5y → reduced **Recent winners**.")

    risk_tol = str(llm.get("risk_tolerance") or "").lower()
    if risk_tol == "low":
        bump("w_risk", +0.12, "LLM risk tolerance low → increased **Stability**.")
    elif risk_tol == "high":
        bump("w_risk", -0.08, "LLM risk tolerance high → reduced **Stability**.")
        bump("w_mom", +0.05, "LLM risk tolerance high → slightly increased **Recent winners**.")

    return w, reasons

def set_screener_from_prompt(prompt: str, user_id: str | None = None) -> Dict[str, Any]:
    """
    Stateful: maps natural language prompt to config and saves to DB.
    Returns:
      { ok, config, explanation, next_step }
    """
    p = _tokenize(prompt)
    mode = normalize_mode(_choose_mode(p))

    w = _base_weights()
    reasons: List[str] = []

    llm = None
    llm_conf = 0.0
    if settings.ADVISOR_USE_LLM and settings.OPENAI_API_KEY:
        llm = _llm_parse_intent(prompt)
        llm_conf = float(llm.get("confidence") or 0) if llm else 0.0
        if llm and llm_conf >= 0.4:
            w, llm_reasons = _apply_llm_biases(w, llm)
            reasons.extend(llm_reasons)

    w, rule_reasons = _apply_intent_shifts(p, w)
    if not llm or llm_conf < 0.65:
        reasons.extend(rule_reasons)
    w = _normalize_weights(w)

    config = {
        "mode": mode,
        "w_growth": round(w["w_growth"], 4),
        "w_mom": round(w["w_mom"], 4),
        "w_value": round(w["w_value"], 4),
        "w_quality": round(w["w_quality"], 4),
        "w_risk": round(w["w_risk"], 4),
        "rationale": _make_rationale(prompt, mode, w),
    }

    ask_followup = str(llm.get("ask_followup") or "").strip() if llm else ""
    should_save = True
    if llm and llm_conf < 0.5 and ask_followup:
        should_save = False
    if llm_conf < 0.3 and not reasons:
        should_save = False

    if should_save:
        set_active_config_db(config, user_id=normalize_user_id(user_id))
        cfg_live = get_active_config_db(user_id=normalize_user_id(user_id))
        next_step = "Config saved. Run Screener to apply."
    else:
        cfg_live = get_active_config_db(user_id=normalize_user_id(user_id))
        next_step = "No changes saved. Please clarify your intent."

    def _dedupe_reasons(items: List[str], max_items: int = 5) -> List[str]:
        seen: set[str] = set()
        out: List[str] = []
        for r in items:
            key = re.sub(r"\*\*.*?\*\*", "", r).lower()
            key = re.sub(r"[^a-z0-9]+", " ", key).strip()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(r)
            if len(out) >= max_items:
                break
        return out

    clean_reasons = _dedupe_reasons(reasons, max_items=5)
    explanation = " ".join(clean_reasons) if clean_reasons else (
        "Strategy updated with a balanced baseline."
    )
    if ask_followup:
        explanation += f" Clarify: {ask_followup}"
    explanation += f" Mode: **{cfg_live.get('mode_label','Market Leaders')}**."

    return {
        "ok": True,
        "config": cfg_live,
        "explanation": explanation,
        "next_step": next_step,
        "saved": should_save,
        "confidence": llm_conf,
        "followup": ask_followup or None,
    }


def _get_advisor_region(user_id: str | None = None) -> str | None:
    try:
        cfg = get_active_config_db(user_id=normalize_user_id(user_id))
        return str(cfg.get("region") or "").strip().lower() or None
    except Exception:
        return None


def _sanitize_limit(limit: Any, default: int = 5, minimum: int = 1, maximum: int = 50) -> int:
    try:
        val = int(limit)
    except Exception:
        val = default
    return max(minimum, min(maximum, val))


def _table_has_column(table: str, column: str) -> bool:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:t
                  AND column_name=:c
                LIMIT 1
                """
            ),
            {"t": table, "c": column},
        ).first()
    return bool(row)


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def _normalize_db_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize DB row payloads (mainly Decimal -> float) for safe math downstream."""

    def _norm(v: Any) -> Any:
        if isinstance(v, Decimal):
            return float(v)
        if isinstance(v, dict):
            return {k: _norm(val) for k, val in v.items()}
        if isinstance(v, list):
            return [_norm(x) for x in v]
        return v

    return {k: _norm(v) for k, v in row.items()}


@lru_cache(maxsize=64)
def _known_symbols(region: str | None = None, user_id: str | None = None) -> set[str]:
    out: set[str] = set()
    scope_user_id = normalize_user_id(user_id)
    try:
        engine = get_engine()
        with engine.connect() as conn:
            # Build a union from latest analyst + latest screener universes.
            # Do not short-circuit after analyst symbols; advisor must answer
            # ticker questions for names that were screened but not shortlisted.
            sql_rt = "SELECT MAX(run_ts) AS rt FROM analyst_rankings"
            params: dict[str, Any] = {"region": region, "user_id": scope_user_id}
            has_analyst_user = _table_has_column("analyst_rankings", "user_id")
            if region:
                sql_rt += " WHERE region = :region"
                if has_analyst_user:
                    sql_rt += " AND user_id = :user_id"
                    params["user_id"] = scope_user_id
            elif has_analyst_user:
                sql_rt += " WHERE user_id = :user_id"
                params["user_id"] = scope_user_id
            rt_row = conn.execute(text(sql_rt), params).mappings().first()
            rt = rt_row.get("rt") if rt_row else None
            if rt is not None:
                analyst_user_clause = "AND user_id = :user_id" if has_analyst_user else ""
                sym_sql = """
                    SELECT DISTINCT symbol
                    FROM analyst_rankings
                    WHERE run_ts = :rt
                      AND symbol IS NOT NULL
                      AND symbol <> ''
                      AND (:region IS NULL OR region = :region)
                      {analyst_user_clause}
                """
                rows = conn.execute(
                    text(sym_sql.format(analyst_user_clause=analyst_user_clause)),
                    {"rt": rt, "region": region, "user_id": scope_user_id},
                ).mappings().all()
                out.update(str(r.get("symbol") or "").upper().strip() for r in rows if r.get("symbol"))
            # Add latest screener universe as well.
            srt_sql = "SELECT MAX(run_ts) AS rt FROM screen_results"
            has_screen_user = _table_has_column("screen_results", "user_id")
            if region:
                srt_sql += " WHERE region = :region"
                if has_screen_user:
                    srt_sql += " AND user_id = :user_id"
            elif has_screen_user:
                srt_sql += " WHERE user_id = :user_id"
            srt_row = conn.execute(text(srt_sql), params).mappings().first()
            srt = srt_row.get("rt") if srt_row else None
            if srt is not None:
                screen_user_clause = "AND user_id = :user_id" if has_screen_user else ""
                srows = conn.execute(
                    text(
                        """
                        SELECT DISTINCT symbol
                        FROM screen_results
                        WHERE run_ts = :rt
                          AND symbol IS NOT NULL
                          AND symbol <> ''
                          AND (:region IS NULL OR region = :region)
                          {screen_user_clause}
                        """
                        .format(screen_user_clause=screen_user_clause)
                    ),
                    {"rt": srt, "region": region, "user_id": scope_user_id},
                ).mappings().all()
                out.update(str(r.get("symbol") or "").upper().strip() for r in srows if r.get("symbol"))
            # Add broader screener-ranked universe if available.
            try:
                ssrt_sql = "SELECT MAX(run_ts) AS rt FROM screen_scores"
                has_scores_user = _table_has_column("screen_scores", "user_id")
                if region:
                    ssrt_sql += " WHERE region = :region"
                    if has_scores_user:
                        ssrt_sql += " AND user_id = :user_id"
                elif has_scores_user:
                    ssrt_sql += " WHERE user_id = :user_id"
                ssrt_row = conn.execute(text(ssrt_sql), params).mappings().first()
                ssrt = ssrt_row.get("rt") if ssrt_row else None
                if ssrt is not None:
                    scores_user_clause = "AND user_id = :user_id" if has_scores_user else ""
                    ssrows = conn.execute(
                        text(
                            """
                            SELECT DISTINCT symbol
                            FROM screen_scores
                            WHERE run_ts = :rt
                              AND symbol IS NOT NULL
                              AND symbol <> ''
                              AND (:region IS NULL OR region = :region)
                              {scores_user_clause}
                            """
                            .format(scores_user_clause=scores_user_clause)
                        ),
                        {"rt": ssrt, "region": region, "user_id": scope_user_id},
                    ).mappings().all()
                    out.update(str(r.get("symbol") or "").upper().strip() for r in ssrows if r.get("symbol"))
            except Exception:
                # Backward-compatible when table is not deployed yet.
                pass
    except Exception:
        logger.exception("advisor known-symbol lookup failed")
    return {s for s in out if s}


# Common English / investing-prose words that uppercase into something that
# *looks* like a ticker but is almost never meant as one. Some of these are also
# real tickers (e.g. ALL=Allstate, PLAY=Dave & Buster's, LONG, PLAN), so we do
# NOT drop them outright — that would break legitimate lookups. Instead they are
# only treated as a ticker when the user clearly ticker-cased the token (typed it
# in all-caps) AND it is a recognized symbol in our universe. This keeps
# "review all my holdings" from injecting Allstate (ALL) and a spurious Sources
# panel, while "how is ALL doing" still resolves. Genuine ticker tokens that
# carry '.', '-', or a digit bypass this set entirely.
_COMMON_WORD_STOPWORDS: frozenset[str] = frozenset({
    # function words / connectives (also covers the old _resolve stop set)
    "IS", "A", "AN", "THE", "AND", "OR", "OF", "TO", "IN", "FOR", "ON", "AT",
    "WITH", "FROM", "INTO", "OVER", "THAN", "ABOUT", "ALSO", "JUST", "EVEN",
    "THIS", "THAT", "THESE", "THOSE", "THEM", "THEY", "HERE", "THERE",
    "WHY", "WHAT", "HOW", "WHO", "WHEN", "WHICH", "SO", "GIVEN",
    # intent / prose verbs + qualifiers common in investing questions
    "BUY", "SELL", "HOLD", "INVEST", "SHOULD", "COMPARE", "VS", "VERSUS",
    "I", "ME", "MY", "WE", "YOU", "BETTER", "WORSE", "NOW", "TODAY",
    "CURRENT", "PRICE", "DEEP", "DIVE", "TERM", "PLAY", "ALL", "LONG",
    "SHORT", "PLAN", "GAIN", "LOSS", "RISK", "RISKY", "SAFE", "CASH", "DEBT",
    "FUND", "BULL", "BEAR", "HIGH", "LOW", "MORE", "LESS", "MUCH", "MANY",
    "SOME", "FEW", "NEW", "OLD", "TOP", "BIG", "DIP", "NEAR", "GOOD", "BAD",
    "BEST", "WORST", "YEAR", "TIME", "WEEK", "DAYS", "NEED", "WANT", "LIKE",
    "WILL", "MAY", "GET", "PUT", "SEE",
})


def _ticker_cased_tokens(question: str | None) -> set[str]:
    """Tokens the user typed in all-caps (>=2 letters) — a deliberate ticker signal.

    "ALL" in "how is ALL doing" is clearly ticker-cased; "all" in
    "review all my holdings" is not. Single letters (e.g. "I") are ignored.
    """
    if not question:
        return set()
    out: set[str] = set()
    for tok in re.findall(r"\b[A-Za-z][A-Za-z0-9.\-]{0,7}\b", question):
        if len(tok) >= 2 and tok.isupper():
            out.add(tok.upper())
    return out


def _extract_symbol_candidates(question: str | None) -> list[str]:
    if not question:
        return []
    raw_tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9.\-]{0,7}\b", question)
    tokens: list[str] = []
    for t in raw_tokens:
        u = t.upper()
        if "." in u or "-" in u:
            if 2 <= len(u) <= 8:
                tokens.append(u)
        else:
            if 1 <= len(u) <= 5:
                tokens.append(u)
    stop = {
        "BUY", "SELL", "HOLD", "WHY", "IS", "A", "AN", "THE", "AND", "OR",
        "OF", "TO", "IN", "FOR", "ON", "AT", "WITH", "BETTER", "WORSE",
        "SHOULD", "I", "ME", "MY", "WE", "YOU", "INVEST", "INVESTING",
        "STOCK", "STOCKS", "COMPANY", "COMPARE", "VERSUS", "VS", "THAN",
        "WHICH", "WHAT", "HOW", "NOW", "TODAY", "CURRENT", "PRICE",
        "BEST", "GOOD", "BAD", "DO", "DOES", "ARE", "WAS", "WERE",
        "HAS", "HAVE", "HIGHER", "LOWER", "SCORE", "COMPOSITE", "BEING",
        "SO", "GIVEN",
    }
    out: list[str] = []
    for t in tokens:
        if t in stop:
            continue
        if t not in out:
            out.append(t)
    return out[:8]


def _extract_question_symbols(question: str | None, user_id: str | None = None) -> list[str]:
    candidates = _extract_symbol_candidates(question)
    region = _get_advisor_region(user_id=user_id)
    known = _known_symbols(region, user_id=user_id)
    resolved = _resolve_company_names_to_symbols(question, region=region, user_id=user_id) if question else []
    ticker_cased = _ticker_cased_tokens(question)

    def _is_prose(sym: str) -> bool:
        """A common English word that should NOT be treated as a ticker.

        Common words are only kept when they are a recognized ticker in our
        universe AND the user clearly ticker-cased them (typed all-caps) — e.g.
        "review all my holdings" must not surface Allstate (ALL), but
        "how is ALL doing" still resolves. Tokens carrying '.', '-', or a digit
        are genuine tickers and are never treated as prose.
        """
        if "." in sym or "-" in sym or any(ch.isdigit() for ch in sym):
            return False
        if sym not in _COMMON_WORD_STOPWORDS:
            return False
        return not (sym in known and sym in ticker_cased)

    out: list[str] = []
    # First prefer symbols present in our known universe.
    out.extend([s for s in candidates if s in known and s not in out and not _is_prose(s)])
    # Then include resolved company names (e.g., "netflix" -> "NFLX").
    out.extend([s for s in resolved if s not in out])
    # Finally include explicit ticker-like tokens from user input.
    # Keep short unknown tokens (e.g. "NLC"), but avoid unresolved 5-letter plain words like "TESLA".
    for s in candidates:
        if s in out:
            continue
        if _is_prose(s):
            continue
        if s in known:
            out.append(s)
            continue
        if "." in s or "-" in s or any(ch.isdigit() for ch in s):
            out.append(s)
            continue
        if len(s) <= 4:
            out.append(s)
    return out[:8]


def _resolve_company_names_to_symbols(
    question: str,
    region: str | None = None,
    user_id: str | None = None,
) -> list[str]:
    q = str(question or "").strip()
    if not q:
        return []
    known = _known_symbols(region, user_id=user_id)
    # Split simple comparisons into fragments so each side can resolve.
    parts = re.split(r"\b(?:vs|versus|and|or)\b", q, flags=re.IGNORECASE)
    # Minimal function-word stoplist for company-name search. Intentionally NOT
    # the broad _COMMON_WORD_STOPWORDS set used for ticker extraction: descriptive
    # words like "fund", "bond", "long", "short", "term", "best" are load-bearing
    # in fund/ETF names ("Vanguard Long-Term Bond Fund"), so stripping them here
    # would weaken legitimate company-name resolution.
    stop = {
        "is", "a", "an", "the", "buy", "sell", "hold", "invest", "in", "should",
        "i", "me", "my", "we", "you", "compare", "which", "better", "worse",
        "on", "at", "for", "to", "of", "with", "now", "today", "current", "price",
    }
    resolved: list[str] = []
    for part in parts[:3]:
        words = re.findall(r"[A-Za-z]{3,}", part.lower())
        words = [w for w in words if w not in stop]
        if not words:
            continue
        query = " ".join(words[:4]).strip()
        if not query:
            continue
        try:
            hits = market_data.search_symbols(query, limit=8, region=region)
        except Exception:
            hits = []
        if not hits:
            continue
        # Prefer known-universe exact symbol first; then reasonable US-style common stock symbol.
        pick = None
        for h in hits:
            sym = str(h.get("symbol") or "").upper().strip()
            if sym and sym in known:
                pick = sym
                break
        if not pick:
            for h in hits:
                sym = str(h.get("symbol") or "").upper().strip()
                typ = str(h.get("type") or "").lower()
                if not sym:
                    continue
                if len(sym) <= 5 and ("common stock" in typ or typ in {"", "equity", "stock"}):
                    pick = sym
                    break
        if not pick:
            sym = str(hits[0].get("symbol") or "").upper().strip()
            pick = sym or None
        if pick and pick not in resolved:
            resolved.append(pick)
    return resolved[:3]


def _lookup_latest_analyst_symbols(
    symbols: list[str],
    region: str | None = None,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    if not symbols:
        return []
    engine = get_engine()
    scope_user_id = normalize_user_id(user_id)
    # Prefer user-specific recommendation packets when available.
    try:
        if _table_has_column("user_recommendations", "recommendation_id"):
            with engine.connect() as conn:
                run_row = conn.execute(
                    text(
                        """
                        SELECT run_id
                        FROM user_recommendations
                        WHERE user_id = :user_id
                          AND (:region IS NULL OR region = :region)
                        ORDER BY created_at DESC
                        LIMIT 1
                        """
                    ),
                    {"user_id": scope_user_id, "region": region},
                ).mappings().first()
                latest_run_id = str((run_row or {}).get("run_id") or "").strip()
                if latest_run_id:
                    rec_rows = conn.execute(
                        text(
                            """
                            SELECT symbol, action, confidence, thesis, why_now,
                                   target_json, risk_json, evidence_refs_json,
                                   data_quality_score, freshness_score, run_id, region
                            FROM user_recommendations
                            WHERE run_id = :run_id
                              AND symbol IN :syms
                              AND user_id = :user_id
                              AND (:region IS NULL OR region = :region)
                            ORDER BY confidence DESC NULLS LAST, symbol ASC
                            """
                        ).bindparams(bindparam("syms", expanding=True)),
                        {
                            "run_id": latest_run_id,
                            "syms": symbols,
                            "user_id": scope_user_id,
                            "region": region,
                        },
                    ).mappings().all()
                    if rec_rows:
                        mapped: list[dict[str, Any]] = []
                        for rr in rec_rows:
                            action = str(rr.get("action") or "").upper()
                            if action == "BUY":
                                view = "POSITIVE"
                            elif action == "SELL":
                                view = "NEGATIVE"
                            else:
                                view = "NEUTRAL"
                            conf = _safe_float(rr.get("confidence")) or 0.5
                            checklist = {
                                "data_quality": {"score_0_100": _safe_float(rr.get("data_quality_score"))},
                                "freshness_score": _safe_float(rr.get("freshness_score")),
                            }
                            mapped.append(
                                _normalize_db_row(
                                    {
                                        "symbol": rr.get("symbol"),
                                        "analyst_view": view,
                                        "conviction": int(max(0, min(100, round(conf * 100.0)))),
                                        "explanation_short": rr.get("why_now") or rr.get("thesis"),
                                        "upside_pct": None,
                                        "target_range": rr.get("target_json"),
                                        "price_snapshot": None,
                                        "rank": None,
                                        "run_ts": rr.get("run_id"),
                                        "region": rr.get("region"),
                                        "analyst_score": _safe_float(rr.get("data_quality_score")),
                                        "checklist_json": checklist,
                                    }
                                )
                            )
                        return mapped
    except Exception:
        logger.exception("advisor user recommendation symbol lookup failed")

    has_user = _table_has_column("analyst_rankings", "user_id")
    with engine.connect() as conn:
        # Prefer active region first.
        if region:
            try:
                stmt_region = text(
                    """
                    SELECT DISTINCT ON (symbol)
                           symbol, analyst_view, conviction, explanation_short,
                           upside_pct, target_range, price_snapshot, rank, run_ts, region,
                           analyst_score, checklist_json
                    FROM analyst_rankings
                    WHERE symbol IN :syms
                      AND region = :region
                      {user_clause}
                    ORDER BY symbol, run_ts DESC, rank ASC
                    """
                    .format(user_clause="AND user_id = :user_id" if has_user else "")
                ).bindparams(bindparam("syms", expanding=True))
                rows_region = conn.execute(
                    stmt_region,
                    {"syms": symbols, "region": region, "user_id": scope_user_id},
                ).mappings().all()
                if rows_region:
                    return [_normalize_db_row(dict(r)) for r in rows_region]
            except Exception:
                logger.exception("advisor direct region symbol lookup failed")
        # Fallback to latest across all regions.
        try:
            stmt_global = text(
                """
                SELECT DISTINCT ON (symbol)
                       symbol, analyst_view, conviction, explanation_short,
                       upside_pct, target_range, price_snapshot, rank, run_ts, region,
                       analyst_score, checklist_json
                FROM analyst_rankings
                WHERE symbol IN :syms
                  {user_clause}
                ORDER BY symbol, run_ts DESC, rank ASC
                """
                .format(user_clause="AND user_id = :user_id" if has_user else "")
            ).bindparams(bindparam("syms", expanding=True))
            rows_global = conn.execute(stmt_global, {"syms": symbols, "user_id": scope_user_id}).mappings().all()
            return [_normalize_db_row(dict(r)) for r in rows_global]
        except Exception:
            logger.exception("advisor direct global symbol lookup failed")
            return []


def _view_rank(view: str | None) -> int:
    v = str(view or "").upper()
    if v == "POSITIVE":
        return 2
    if v == "NEUTRAL":
        return 1
    if v == "NEGATIVE":
        return 0
    return -1


def _view_label(view: str | None) -> str:
    v = str(view or "").upper()
    if v == "POSITIVE":
        return "Buy"
    if v == "NEUTRAL":
        return "Hold"
    if v == "NEGATIVE":
        return "Sell"
    return "Unrated"


def _suggest_symbol_for_missing(
    missing_symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> str | None:
    sym = str(missing_symbol or "").upper().strip()
    if not sym:
        return None
    try:
        engine = get_engine()
        scope_user_id = normalize_user_id(user_id)
        has_user = _table_has_column("analyst_rankings", "user_id")
        with engine.connect() as conn:
            sql = """
                SELECT DISTINCT symbol
                FROM analyst_rankings
                WHERE symbol IS NOT NULL
                  AND symbol <> ''
                  AND (:region IS NULL OR region = :region)
                  {user_clause}
                ORDER BY symbol
                LIMIT 1500
            """
            rows = conn.execute(
                text(sql.format(user_clause="AND user_id = :user_id" if has_user else "")),
                {"region": region, "user_id": scope_user_id},
            ).mappings().all()
        universe = [str(r.get("symbol") or "").upper().strip() for r in rows if r.get("symbol")]
        if not universe:
            return None
        matches = difflib.get_close_matches(sym, universe, n=1, cutoff=0.6)
        return matches[0] if matches else None
    except Exception:
        logger.exception("advisor missing-symbol suggestion failed")
        return None


def _build_symbol_status_response(
    question: str,
    asked_symbols: list[str],
    symbol_status: dict[str, dict[str, Any]],
    symbol_specific_screener: list[dict[str, Any]],
    style: str = "conversational",
) -> dict[str, Any] | None:
    syms: list[str] = []
    for s in asked_symbols:
        u = str(s or "").upper().strip()
        if u and u not in syms:
            syms.append(u)
    if not syms:
        return None
    rows = [r for r in symbol_specific_screener if isinstance(r, dict) and r.get("symbol")]
    if rows:
        ranked = sorted(
            rows,
            key=lambda r: (_safe_float(r.get("score_total")) or -9999.0, -int(r.get("rank") or 10**9)),
            reverse=True,
        )
        best = ranked[0]
        best_sym = str(best.get("symbol") or "")
        best_score = _safe_float(best.get("score_total"))
        best_rank = best.get("rank")
        if len(ranked) >= 2:
            second = ranked[1]
            second_sym = str(second.get("symbol") or "")
            second_score = _safe_float(second.get("score_total"))
            insight = (
                f"I can compare these from the latest screener snapshot: {best_sym} currently ranks ahead of "
                f"{second_sym} on screening score ({round(best_score, 2) if best_score is not None else 'N/A'} vs "
                f"{round(second_score, 2) if second_score is not None else 'N/A'}). "
                "For a full buy/hold/sell call, they still need a fresh analyst write-up."
            )
        else:
            insight = (
                f"I found {best_sym} in the latest screener snapshot (rank #{best_rank}). "
                "It is not in the current analyst shortlist yet, so this is a screener-level read only."
            )
        key_points = [
            "This is based on the latest screener snapshot, not analyst-ranked records.",
            "If you want a full thesis, run Analyze with a wider top_n.",
        ]
        cands = []
        for r in ranked[:2]:
            sym = str(r.get("symbol") or "")
            score = _safe_float(r.get("score_total"))
            rank = r.get("rank")
            rationale = f"screen rank #{rank}" if rank is not None else "in latest screener snapshot"
            if score is not None:
                rationale += f"; score {round(score, 2)}"
            cands.append({"symbol": sym, "rationale": rationale})
        return {
            "insight": insight,
            "candidates": cands,
            "key_points": key_points[:3] if style == "conversational" else key_points,
            "mode": "rules",
            "style": style,
        }

    # No screener/analyst row for asked symbols: explain pipeline state explicitly.
    lines: list[str] = []
    candidates: list[dict[str, Any]] = []
    for sym in syms[:3]:
        st = symbol_status.get(sym) or {}
        if st.get("in_latest_analyst"):
            lines.append(f"{sym} is in the latest analyst run.")
            candidates.append({"symbol": sym, "rationale": "present in latest analyst snapshot"})
            continue
        if st.get("in_latest_screen_scores"):
            lines.append(f"{sym} is in the screened shortlist, but not in the latest analyst output.")
            candidates.append({"symbol": sym, "rationale": "screened shortlist only; analyst not refreshed for this name"})
            continue
        if st.get("in_discovery_universe") or st.get("in_region_universe"):
            lines.append(
                f"{sym} is in the investable universe, but it was screened out by the current strategy/weights "
                "before shortlist generation."
            )
            candidates.append({"symbol": sym, "rationale": "screened out under current strategy weights"})
            continue
        lines.append(f"{sym} is not present in the current universe tables for this region.")
        candidates.append({"symbol": sym, "rationale": "not found in current region universe"})

    if not lines:
        return None
    insight = "I can’t give a grounded buy/hold/sell call yet for those names from the latest pipeline snapshot."
    key_points = lines + [
        "This is a pipeline-state issue (screening outcome), not missing user input.",
        "If needed, adjust strategy and rerun Screen/Analyze to include these symbols.",
    ]
    return {
        "insight": insight,
        "candidates": candidates[:2] if style == "conversational" else candidates,
        "key_points": key_points[:3] if style == "conversational" else key_points,
        "mode": "rules",
        "style": style,
    }


def _build_symbol_comparison_response(
    question: str,
    symbol_specific: list[dict[str, Any]],
    user_id: str | None = None,
    style: str = "structured",
) -> dict[str, Any] | None:
    rows = [r for r in symbol_specific if isinstance(r, dict) and r.get("symbol")]
    if not rows:
        return None
    region = _get_advisor_region(user_id=user_id)
    asked_symbols = _extract_question_symbols(question, user_id=user_id)
    found_symbols = {str(r.get("symbol")).upper() for r in rows if r.get("symbol")}
    missing_symbols = [s for s in asked_symbols if s not in found_symbols]
    q = str(question or "").lower()
    asks_score_why = any(k in q for k in ["why", "composite", "score", "rank", "higher", "lower"])

    def _composite_score(r: dict[str, Any]) -> float | None:
        c = r.get("checklist_json") if isinstance(r.get("checklist_json"), dict) else {}
        s = c.get("scores") if isinstance(c, dict) else {}
        v = _safe_float((s or {}).get("composite")) or _safe_float(r.get("analyst_score"))
        return v

    def _valuation_score(r: dict[str, Any]) -> float | None:
        c = r.get("checklist_json") if isinstance(r.get("checklist_json"), dict) else {}
        s = c.get("scores") if isinstance(c, dict) else {}
        return _safe_float((s or {}).get("valuation"))

    def _quality_score(r: dict[str, Any]) -> float | None:
        c = r.get("checklist_json") if isinstance(r.get("checklist_json"), dict) else {}
        s = c.get("scores") if isinstance(c, dict) else {}
        return _safe_float((s or {}).get("quality"))

    rows_sorted = sorted(
        rows,
        key=lambda r: (
            _view_rank(r.get("analyst_view")),
            _safe_float(r.get("conviction")) or 0.0,
            _safe_float(r.get("upside_pct")) or -9999.0,
        ),
        reverse=True,
    )
    best = rows_sorted[0]
    best_sym = str(best.get("symbol"))
    best_view = str(best.get("analyst_view") or "UNKNOWN")
    best_view_label = _view_label(best_view)
    best_conv = int(_safe_float(best.get("conviction")) or 0)
    best_up = _safe_float(best.get("upside_pct"))

    if len(rows_sorted) >= 2:
        second = rows_sorted[1]
        second_sym = str(second.get("symbol"))
        second_view_label = _view_label(second.get("analyst_view"))
        second_conv = int(_safe_float(second.get("conviction")) or 0)
        second_up = _safe_float(second.get("upside_pct"))
        best_up_txt = f"{round(best_up * 100.0, 1)}%" if best_up is not None else "N/A"
        second_up_txt = f"{round(second_up * 100.0, 1)}%" if second_up is not None else "N/A"
        if asks_score_why:
            insight = (
                f"Good question. {best_sym} can still rank as the better current idea even when {second_sym} "
                "has a stronger composite score, because the final action leans more on current valuation gap "
                "and near-term upside than on long-horizon quality alone."
            )
        elif best_view_label == "Buy":
            insight = (
                f"Between {best_sym} and {second_sym}, {best_sym} is currently the stronger Buy call "
                f"(conviction {best_conv}/100 vs {second_conv}/100; implied upside {best_up_txt} vs {second_up_txt})."
            )
        elif best_view_label == "Hold" and second_view_label == "Hold":
            insight = (
                f"Both {best_sym} and {second_sym} are currently Hold. The model does not show a clear "
                "risk-adjusted edge for a fresh Buy right now."
            )
        else:
            insight = (
                f"{best_sym} still ranks ahead of {second_sym} in the latest run, but the model does not classify "
                "either as a high-conviction Buy at current price."
            )
    else:
        if asks_score_why:
            insight = (
                f"{best_sym} can still be a Buy even with a stronger composite in another name because "
                "the action call is driven more by current price attractiveness (upside/valuation gap) "
                "and conviction than by composite score alone."
            )
        else:
            insight = f"Current analyst stance for {best_sym}: {best_view_label} (conviction {best_conv}/100)."

    key_points: list[str] = []
    if best_up is not None:
        key_points.append(f"{best_sym} implied upside: {round(best_up * 100.0, 1)}% from current price.")
    else:
        key_points.append(f"{best_sym} upside is unavailable because target inputs are incomplete.")
    best_comp = _composite_score(best)
    if best_comp is not None:
        key_points.append(f"{best_sym} composite quality score: {round(best_comp)}.")
    for r in rows_sorted[1:3]:
        sym = str(r.get("symbol"))
        view = _view_label(r.get("analyst_view"))
        conv = int(_safe_float(r.get("conviction")) or 0)
        up = _safe_float(r.get("upside_pct"))
        line = f"{sym}: {view} with conviction {conv}/100."
        if up is not None:
            line += f" Implied upside {round(up * 100.0, 1)}%."
        else:
            line += " Upside unavailable."
        comp = _composite_score(r)
        if comp is not None:
            line += f" Composite {round(comp)}."
        key_points.append(line)
    if len(rows_sorted) >= 2:
        key_points.append(
            "This comparison is grounded in latest analyst view, conviction, upside, and composite score."
        )
    elif asks_score_why:
        key_points.append(
            "Composite is a broad quality score; Buy/Hold/Sell action is primarily tied to current valuation and upside."
        )
    if asks_score_why and len(rows_sorted) >= 2:
        b = rows_sorted[0]
        s2 = rows_sorted[1]
        bq = _quality_score(b)
        sq = _quality_score(s2)
        bv = _valuation_score(b)
        sv = _valuation_score(s2)
        if bq is not None and sq is not None and bv is not None and sv is not None:
            key_points.append(
                f"Driver split: {best_sym} quality {round(bq)} vs {second_sym} {round(sq)}; "
                f"valuation {round(bv)} vs {round(sv)}."
            )
        key_points.append("A higher composite can still map to Hold if current price attractiveness is weaker.")
    for ms in missing_symbols:
        suggested = _suggest_symbol_for_missing(ms, region=region, user_id=user_id)
        if suggested:
            key_points.append(f"I could not find {ms} in the latest run. Did you mean {suggested}?")
        else:
            key_points.append(f"I could not find {ms} in the latest run.")

    candidates = []
    for r in rows_sorted[: min(5, len(rows_sorted))]:
        sym = str(r.get("symbol"))
        view = _view_label(r.get("analyst_view"))
        conv = int(_safe_float(r.get("conviction")) or 0)
        up = _safe_float(r.get("upside_pct"))
        comp = _composite_score(r)
        rationale = f"{view}; conviction {conv}/100"
        if up is not None:
            rationale += f"; upside {round(up * 100.0, 1)}%"
        else:
            rationale += "; upside unavailable"
        if comp is not None:
            rationale += f"; composite {round(comp)}"
        candidates.append({"symbol": sym, "rationale": rationale})

    # Keep conversational mode lighter.
    if style == "conversational":
        key_points = key_points[:3]
        candidates = candidates[:2]

    return {
        "insight": insight,
        "candidates": candidates,
        "key_points": key_points,
        "mode": "rules",
        "style": style,
    }


def _median(values: list[float]) -> float | None:
    v = [float(x) for x in values if x is not None]
    if not v:
        return None
    try:
        return float(median(v))
    except Exception:
        return None


def _get_grounded_context(
    limit: int = 5,
    region: str | None = None,
    question: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    safe_limit = _sanitize_limit(limit)
    # Use canonicalized symbol extraction for symbol-specific lookups.
    scope_user_id = normalize_user_id(user_id)
    asked_symbols = _extract_question_symbols(question, user_id=scope_user_id)
    engine = get_engine()
    context: dict[str, Any] = {}
    candidates: list[dict[str, Any]] = []
    key_points: list[str] = []
    insight = None
    has_screener_runs_user = _table_has_column("screener_runs", "user_id")
    has_screen_results_user = _table_has_column("screen_results", "user_id")
    has_analyst_user = _table_has_column("analyst_rankings", "user_id")
    has_screen_scores_user = _table_has_column("screen_scores", "user_id")

    with engine.connect() as conn:
        meta_sql = """
            SELECT run_ts
            FROM screener_runs
            WHERE status='complete'
        """
        params: dict[str, Any] = {}
        if region:
            meta_sql += " AND region = :region"
            params["region"] = region
        if has_screener_runs_user:
            meta_sql += " AND user_id = :user_id"
            params["user_id"] = scope_user_id
        meta_sql += " ORDER BY started_at DESC LIMIT 1"

        meta = conn.execute(text(meta_sql), params).mappings().first()
        screener_run_ts = meta["run_ts"] if meta and meta.get("run_ts") else None
        if not screener_run_ts:
            fallback_sql = "SELECT MAX(run_ts) AS run_ts FROM screen_results"
            where: list[str] = []
            if region:
                where.append("region = :region")
            if has_screen_results_user:
                where.append("user_id = :user_id")
            if where:
                fallback_sql += " WHERE " + " AND ".join(where)
            fallback = conn.execute(text(fallback_sql), params).mappings().first()
            screener_run_ts = fallback["run_ts"] if fallback and fallback.get("run_ts") else None

        analyst_sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
        where: list[str] = []
        if region:
            where.append("region = :region")
        if has_analyst_user:
            where.append("user_id = :user_id")
        if where:
            analyst_sql += " WHERE " + " AND ".join(where)
        analyst_run = conn.execute(text(analyst_sql), params).mappings().first()
        analyst_run_ts = analyst_run["run_ts"] if analyst_run and analyst_run.get("run_ts") else None

        context["screener_run_ts"] = str(screener_run_ts) if screener_run_ts else None
        context["analyst_run_ts"] = str(analyst_run_ts) if analyst_run_ts else None
        context["region"] = region or None
        market_cfg = market_data.active_source_config(region=region)
        if market_cfg.get("consensus"):
            context["comparison_basis"] = (
                "Internal quant screener + analyst_rankings with external sell-side consensus (best-effort)."
            )
        else:
            context["comparison_basis"] = (
                "Internal quant screener + analyst_rankings; external sell-side consensus is disabled."
            )
        context["asked_symbols"] = asked_symbols
        asked_status: dict[str, dict[str, Any]] = {s: {} for s in asked_symbols}
        if asked_symbols:
            try:
                # Latest analyst presence for asked symbols.
                ar_sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
                where = []
                if region:
                    where.append("region = :region")
                if has_analyst_user:
                    where.append("user_id = :user_id")
                if where:
                    ar_sql += " WHERE " + " AND ".join(where)
                ar = conn.execute(text(ar_sql), {"region": region, "user_id": scope_user_id}).mappings().first()
                ar_rt = ar.get("run_ts") if ar else None
                if ar_rt:
                    stmt = text(
                        """
                        SELECT DISTINCT symbol
                        FROM analyst_rankings
                        WHERE run_ts = :rt
                          AND symbol IN :syms
                          AND (:region IS NULL OR region = :region)
                          {user_clause}
                        """
                        .format(user_clause="AND user_id = :user_id" if has_analyst_user else "")
                    ).bindparams(bindparam("syms", expanding=True))
                    rows = conn.execute(
                        stmt,
                        {"rt": ar_rt, "syms": asked_symbols, "region": region, "user_id": scope_user_id},
                    ).mappings().all()
                    for r in rows:
                        s = str(r.get("symbol") or "").upper().strip()
                        if s:
                            asked_status.setdefault(s, {})["in_latest_analyst"] = True
            except Exception:
                logger.exception("advisor asked-symbol analyst status lookup failed")
            try:
                # Latest screener shortlist presence.
                ss_sql = "SELECT MAX(run_ts) AS run_ts FROM screen_scores"
                where = []
                if region:
                    where.append("region = :region")
                if has_screen_scores_user:
                    where.append("user_id = :user_id")
                if where:
                    ss_sql += " WHERE " + " AND ".join(where)
                ss = conn.execute(text(ss_sql), {"region": region, "user_id": scope_user_id}).mappings().first()
                ss_rt = ss.get("run_ts") if ss else None
                if ss_rt:
                    stmt = text(
                        """
                        SELECT DISTINCT symbol
                        FROM screen_scores
                        WHERE run_ts = :rt
                          AND symbol IN :syms
                          AND (:region IS NULL OR region = :region)
                          {user_clause}
                        """
                        .format(user_clause="AND user_id = :user_id" if has_screen_scores_user else "")
                    ).bindparams(bindparam("syms", expanding=True))
                    rows = conn.execute(
                        stmt,
                        {"rt": ss_rt, "syms": asked_symbols, "region": region, "user_id": scope_user_id},
                    ).mappings().all()
                    for r in rows:
                        s = str(r.get("symbol") or "").upper().strip()
                        if s:
                            asked_status.setdefault(s, {})["in_latest_screen_scores"] = True
            except Exception:
                logger.exception("advisor asked-symbol screener status lookup failed")
            try:
                # Discovery universe presence (broad candidate set).
                region_filter = _discovery_region_filter_sql(region)
                stmt = text(
                    f"""
                    SELECT DISTINCT symbol
                    FROM screen_universe
                    WHERE UPPER(TRIM(symbol)) IN :syms
                    {region_filter}
                    """
                ).bindparams(bindparam("syms", expanding=True))
                rows = conn.execute(stmt, {"syms": [s.upper() for s in asked_symbols]}).mappings().all()
                for r in rows:
                    s = str(r.get("symbol") or "").upper().strip()
                    if s:
                        asked_status.setdefault(s, {})["in_discovery_universe"] = True
            except Exception:
                logger.exception("advisor asked-symbol discovery status lookup failed")
            try:
                # Region universe table presence.
                table = _universe_table_for_region(region)
                symbol_col = (settings.UNIVERSE_SYMBOL_COL or "symbol").strip() or "symbol"
                stmt = text(
                    f"""
                    SELECT DISTINCT {symbol_col} AS symbol
                    FROM {table}
                    WHERE UPPER(TRIM({symbol_col})) IN :syms
                    """
                ).bindparams(bindparam("syms", expanding=True))
                rows = conn.execute(stmt, {"syms": [s.upper() for s in asked_symbols]}).mappings().all()
                for r in rows:
                    s = str(r.get("symbol") or "").upper().strip()
                    if s:
                        asked_status.setdefault(s, {})["in_region_universe"] = True
            except Exception:
                logger.exception("advisor asked-symbol region-universe status lookup failed")
            # Extra fallback: if region table is stale/misconfigured, still detect symbol in base universe.
            try:
                missing_after_region = [
                    s for s in asked_symbols
                    if not (asked_status.get(s, {}).get("in_region_universe") or asked_status.get(s, {}).get("in_discovery_universe"))
                ]
                if missing_after_region:
                    region_filter = _discovery_region_filter_sql(region)
                    stmt = text(
                        f"""
                        SELECT DISTINCT symbol
                        FROM screen_universe
                        WHERE UPPER(TRIM(symbol)) IN :syms
                        {region_filter}
                        """
                    ).bindparams(bindparam("syms", expanding=True))
                    rows = conn.execute(
                        stmt,
                        {"syms": [s.upper() for s in missing_after_region]},
                    ).mappings().all()
                    for r in rows:
                        s = str(r.get("symbol") or "").upper().strip()
                        if s:
                            asked_status.setdefault(s, {})["in_discovery_universe"] = True
            except Exception:
                logger.exception("advisor asked-symbol fallback universe status lookup failed")
        context["asked_symbol_status"] = asked_status

        symbol_specific: list[dict[str, Any]] = []
        symbol_specific_screener: list[dict[str, Any]] = []
        if asked_symbols and analyst_run_ts:
            try:
                stmt = text(
                    """
                    SELECT symbol, analyst_view, conviction, explanation_short,
                           upside_pct, target_range, price_snapshot, rank,
                           analyst_score, checklist_json
                    FROM analyst_rankings
                    WHERE run_ts = :rt
                      AND symbol IN :syms
                      AND (:region IS NULL OR region = :region)
                      {user_clause}
                    ORDER BY rank ASC
                    """
                    .format(user_clause="AND user_id = :user_id" if has_analyst_user else "")
                ).bindparams(bindparam("syms", expanding=True))
                rows = conn.execute(
                    stmt,
                    {"rt": analyst_run_ts, "syms": asked_symbols, "region": region, "user_id": scope_user_id},
                ).mappings().all()
                for r in rows:
                    symbol_specific.append(
                        {
                            "symbol": r.get("symbol"),
                            "analyst_view": r.get("analyst_view"),
                            "conviction": r.get("conviction"),
                            "rank": r.get("rank"),
                            "upside_pct": r.get("upside_pct"),
                            "target_range": r.get("target_range"),
                            "price_snapshot": r.get("price_snapshot"),
                            "analyst_score": r.get("analyst_score"),
                            "checklist_json": r.get("checklist_json"),
                            "rationale": r.get("explanation_short"),
                        }
                    )
            except Exception:
                logger.exception("advisor symbol-specific analyst lookup failed")
        # Region-agnostic fallback for explicitly asked symbols.
        if asked_symbols and not symbol_specific:
            try:
                stmt = text(
                    """
                    SELECT DISTINCT ON (symbol)
                           symbol, analyst_view, conviction, explanation_short,
                           upside_pct, target_range, price_snapshot, rank, run_ts,
                           analyst_score, checklist_json
                    FROM analyst_rankings
                    WHERE symbol IN :syms
                      {user_clause}
                    ORDER BY symbol, run_ts DESC, rank ASC
                    """
                    .format(user_clause="AND user_id = :user_id" if has_analyst_user else "")
                ).bindparams(bindparam("syms", expanding=True))
                rows = conn.execute(stmt, {"syms": asked_symbols, "user_id": scope_user_id}).mappings().all()
                for r in rows:
                    symbol_specific.append(
                        {
                            "symbol": r.get("symbol"),
                            "analyst_view": r.get("analyst_view"),
                            "conviction": r.get("conviction"),
                            "rank": r.get("rank"),
                            "run_ts": _json_safe(r.get("run_ts")),
                            "upside_pct": r.get("upside_pct"),
                            "target_range": r.get("target_range"),
                            "price_snapshot": r.get("price_snapshot"),
                            "analyst_score": r.get("analyst_score"),
                            "checklist_json": r.get("checklist_json"),
                            "rationale": r.get("explanation_short"),
                        }
                    )
            except Exception:
                logger.exception("advisor symbol-specific global fallback failed")
        # If still missing from analyst runs, fallback to broader screener scores.
        if asked_symbols and not symbol_specific:
            try:
                ss_rt_sql = "SELECT MAX(run_ts) AS run_ts FROM screen_scores"
                where = []
                if region:
                    where.append("region = :region")
                if has_screen_scores_user:
                    where.append("user_id = :user_id")
                if where:
                    ss_rt_sql += " WHERE " + " AND ".join(where)
                ss_rt = conn.execute(text(ss_rt_sql), {"region": region, "user_id": scope_user_id}).mappings().first()
                ss_run_ts = ss_rt.get("run_ts") if ss_rt else None
                if ss_run_ts:
                    stmt = text(
                        """
                        SELECT symbol, rank, score_total, risk_band,
                               pe_fwd, ps_fwd, ev_ebitda,
                               rev_cagr_3y, eps_cagr_3y, roe, ebitda_margin,
                               net_debt_ebitda, mom_12m
                        FROM screen_scores
                        WHERE run_ts = :rt
                          AND symbol IN :syms
                          AND (:region IS NULL OR region = :region)
                          {user_clause}
                        ORDER BY rank ASC
                        """
                        .format(user_clause="AND user_id = :user_id" if has_screen_scores_user else "")
                    ).bindparams(bindparam("syms", expanding=True))
                    rows = conn.execute(
                        stmt,
                        {"rt": ss_run_ts, "syms": asked_symbols, "region": region, "user_id": scope_user_id},
                    ).mappings().all()
                    symbol_specific_screener = [_normalize_db_row(dict(r)) for r in rows]
                    context["screen_scores_run_ts"] = str(ss_run_ts)
            except Exception:
                logger.exception("advisor symbol-specific screener fallback failed")
        context["symbol_specific"] = symbol_specific
        context["symbol_specific_screener"] = symbol_specific_screener

        if symbol_specific_screener and not symbol_specific:
            candidates = []
            for r in symbol_specific_screener[: max(2, safe_limit)]:
                sym = str(r.get("symbol") or "")
                score = _safe_float(r.get("score_total"))
                rank = r.get("rank")
                mom = _safe_float(r.get("mom_12m"))
                rg = r.get("risk_band")
                rationale = []
                if rank is not None:
                    rationale.append(f"screen rank #{rank}")
                if score is not None:
                    rationale.append(f"composite score {round(score, 2)}")
                if mom is not None:
                    rationale.append(f"12m momentum {round(mom * 100.0, 1)}%")
                if rg:
                    rationale.append(f"risk band {rg}")
                candidates.append({"symbol": sym, "rationale": "; ".join(rationale) if rationale else "available in latest screener"})
            if len(symbol_specific_screener) >= 2:
                a = symbol_specific_screener[0]
                b = symbol_specific_screener[1]
                insight = (
                    f"I can compare {a.get('symbol')} vs {b.get('symbol')} from the latest screener snapshot, "
                    "but I don’t have fresh analyst write-ups for them in the latest analyst run."
                )
            else:
                s0 = symbol_specific_screener[0]
                insight = (
                    f"I found {s0.get('symbol')} in the latest screener snapshot, but it is not in the latest analyst shortlist yet."
                )
            key_points.append("Using screener-level fallback context because analyst-ranked records are unavailable for one or more requested symbols.")
            key_points.append("For a full buy/hold/sell thesis, run Analyst with a wider top_n or include those symbols in the analyzed set.")

        if analyst_run_ts:
            rows = conn.execute(
                text(
                    """
                    SELECT symbol, analyst_view, conviction, explanation_short
                    FROM analyst_rankings
                    WHERE run_ts = :rt
                      AND (:region IS NULL OR region = :region)
                      {user_clause}
                    ORDER BY rank ASC
                    LIMIT :lim
                    """
                    .format(user_clause="AND user_id = :user_id" if has_analyst_user else "")
                ),
                {"rt": analyst_run_ts, "lim": safe_limit, "region": region, "user_id": scope_user_id},
            ).mappings().all()
            for r in rows:
                candidates.append(
                    {
                        "symbol": r.get("symbol"),
                        "rationale": r.get("explanation_short") or f"View: {r.get('analyst_view')}",
                    }
                )
            key_points.append("Top candidates are drawn from latest analyst rankings.")
        elif screener_run_ts:
            rows = conn.execute(
                text(
                    """
                    SELECT symbol, score_total, risk_band
                    FROM screen_results
                    WHERE run_ts = :rt
                      AND (:region IS NULL OR region = :region)
                      {user_clause}
                    ORDER BY score_total DESC
                    LIMIT :lim
                    """
                    .format(user_clause="AND user_id = :user_id" if has_screen_results_user else "")
                ),
                {"rt": screener_run_ts, "lim": safe_limit, "region": region, "user_id": scope_user_id},
            ).mappings().all()
            for r in rows:
                candidates.append(
                    {
                        "symbol": r.get("symbol"),
                        "rationale": f"Score {r.get('score_total')}; risk {r.get('risk_band')}",
                    }
                )
            key_points.append("Top candidates are drawn from latest screener results.")

        if symbol_specific:
            sym_map = {str(c.get("symbol")): c for c in candidates if c.get("symbol")}
            prioritized: list[dict[str, Any]] = []
            for s in symbol_specific:
                sym = s.get("symbol")
                if not sym:
                    continue
                rationale = s.get("rationale") or f"View: {s.get('analyst_view')}"
                prioritized.append({"symbol": sym, "rationale": rationale})
                sym_map.pop(sym, None)
            candidates = prioritized + [c for c in candidates if c.get("symbol") in sym_map]
            key_points.append("Included symbol-specific analyst records for tickers mentioned in your question.")

        if screener_run_ts:
            dist_rows = conn.execute(
                text(
                    """
                    SELECT risk_band, COUNT(*) AS n
                    FROM screen_results
                    WHERE run_ts = :rt
                      AND (:region IS NULL OR region = :region)
                      {user_clause}
                    GROUP BY risk_band
                    """
                    .format(user_clause="AND user_id = :user_id" if has_screen_results_user else "")
                ),
                {"rt": screener_run_ts, "region": region, "user_id": scope_user_id},
            ).mappings().all()
            risk_dist = {str(r["risk_band"] or "unknown"): int(r["n"]) for r in dist_rows}
            context["risk_distribution"] = risk_dist
            if risk_dist:
                key_points.append(f"Risk distribution (screener): {risk_dist}.")

        if screener_run_ts:
            fact_rows = conn.execute(
                text(
                    """
                    SELECT symbol, sector, industry, score_total, rank, risk_band,
                           pe_fwd, ps_fwd, ev_ebitda, eps_cagr_3y, rev_cagr_3y,
                           roe, ebitda_margin, net_debt_ebitda, mom_12m
                    FROM screen_results
                    WHERE run_ts = :rt
                      AND (:region IS NULL OR region = :region)
                      {user_clause}
                    ORDER BY score_total DESC
                    LIMIT 300
                    """
                    .format(user_clause="AND user_id = :user_id" if has_screen_results_user else "")
                ),
                {"rt": screener_run_ts, "region": region, "user_id": scope_user_id},
            ).mappings().all()

            rows_all = [_normalize_db_row(dict(r)) for r in fact_rows]
            context["market_medians"] = {
                "pe_fwd": _median([r.get("pe_fwd") for r in rows_all if r.get("pe_fwd")]),
                "ps_fwd": _median([r.get("ps_fwd") for r in rows_all if r.get("ps_fwd")]),
                "ev_ebitda": _median([r.get("ev_ebitda") for r in rows_all if r.get("ev_ebitda")]),
                "eps_cagr_3y": _median([r.get("eps_cagr_3y") for r in rows_all if r.get("eps_cagr_3y")]),
                "rev_cagr_3y": _median([r.get("rev_cagr_3y") for r in rows_all if r.get("rev_cagr_3y")]),
                "mom_12m": _median([r.get("mom_12m") for r in rows_all if r.get("mom_12m")]),
            }

            by_sector: dict[str, list[dict[str, Any]]] = {}
            for r in rows_all:
                sector = (r.get("sector") or "Unknown").strip()
                by_sector.setdefault(sector, []).append(r)

            sector_medians: dict[str, dict[str, Any]] = {}
            for sector, rows_s in by_sector.items():
                sector_medians[sector] = {
                    "pe_fwd": _median([r.get("pe_fwd") for r in rows_s if r.get("pe_fwd")]),
                    "ps_fwd": _median([r.get("ps_fwd") for r in rows_s if r.get("ps_fwd")]),
                    "ev_ebitda": _median([r.get("ev_ebitda") for r in rows_s if r.get("ev_ebitda")]),
                    "eps_cagr_3y": _median([r.get("eps_cagr_3y") for r in rows_s if r.get("eps_cagr_3y")]),
                    "rev_cagr_3y": _median([r.get("rev_cagr_3y") for r in rows_s if r.get("rev_cagr_3y")]),
                    "mom_12m": _median([r.get("mom_12m") for r in rows_s if r.get("mom_12m")]),
                }

            context["sector_medians"] = sector_medians

            top_rows = rows_all[: max(5, safe_limit)]
            enriched_candidates: list[dict[str, Any]] = []
            for r in top_rows:
                sector = (r.get("sector") or "Unknown").strip()
                pe = _safe_float(r.get("pe_fwd"))
                sec_pe = _safe_float(sector_medians.get(sector, {}).get("pe_fwd"))
                pe_gap = None
                if pe and sec_pe and pe > 0 and sec_pe > 0:
                    pe_gap = round((sec_pe / pe - 1.0) * 100.0, 2)

                enriched_candidates.append(
                    {
                        "symbol": r.get("symbol"),
                        "sector": sector,
                        "industry": r.get("industry"),
                        "rank": r.get("rank"),
                        "score_total": r.get("score_total"),
                        "risk_band": r.get("risk_band"),
                        "pe_fwd": pe,
                        "ps_fwd": r.get("ps_fwd"),
                        "ev_ebitda": r.get("ev_ebitda"),
                        "eps_cagr_3y": r.get("eps_cagr_3y"),
                        "rev_cagr_3y": r.get("rev_cagr_3y"),
                        "roe": r.get("roe"),
                        "ebitda_margin": r.get("ebitda_margin"),
                        "net_debt_ebitda": r.get("net_debt_ebitda"),
                        "mom_12m": r.get("mom_12m"),
                        "sector_pe_gap_pct": pe_gap,
                        "sector_median_pe_fwd": sec_pe,
                        "sector_median_mom_12m": sector_medians.get(sector, {}).get("mom_12m"),
                    }
                )

            if analyst_run_ts and enriched_candidates:
                sym_list = [c["symbol"] for c in enriched_candidates if c.get("symbol")]
                if sym_list:
                    try:
                        stmt = text(
                            """
                            SELECT symbol, analyst_view, conviction, explanation_short
                            FROM analyst_rankings
                            WHERE run_ts = :rt
                              AND symbol IN :syms
                              AND (:region IS NULL OR region = :region)
                              {user_clause}
                            """
                            .format(user_clause="AND user_id = :user_id" if has_analyst_user else "")
                        ).bindparams(bindparam("syms", expanding=True))
                        analyst_rows = conn.execute(
                            stmt,
                            {"rt": analyst_run_ts, "syms": sym_list, "region": region, "user_id": scope_user_id},
                        ).mappings().all()
                        analyst_map = {r["symbol"]: r for r in analyst_rows}
                        for c in enriched_candidates:
                            ar = analyst_map.get(c.get("symbol"))
                            if ar:
                                c["analyst_view"] = ar.get("analyst_view")
                                c["analyst_conviction"] = ar.get("conviction")
                                c["analyst_note"] = ar.get("explanation_short")
                    except Exception:
                        logger.exception("advisor analyst enrichment failed")

            context["candidates"] = enriched_candidates

            # External consensus + targets via unified market-data policy (best-effort).
            for c in enriched_candidates[: max(5, safe_limit)]:
                sym = c.get("symbol")
                if not sym:
                    continue
                try:
                    snapshot = market_data.fetch_price_snapshot(sym, region=region)
                    consensus_row = market_data.fetch_sell_side_consensus(sym, region=region) or {}
                except Exception:
                    snapshot, consensus_row = None, {}

                price = snapshot.price if snapshot else None
                target_mean = consensus_row.get("target_mean")
                target_high = consensus_row.get("target_high")
                target_low = consensus_row.get("target_low")
                consensus = consensus_row.get("rating")

                c["price"] = price
                c["price_source"] = snapshot.source if snapshot else None
                c["price_asof_ts"] = snapshot.asof_ts if snapshot else None
                c["target_mean"] = target_mean
                c["target_high"] = target_high
                c["target_low"] = target_low
                c["analyst_consensus"] = consensus
                c["consensus_source"] = consensus_row.get("source")

                consensus_upside = None
                if price and target_mean and price > 0:
                    consensus_upside = round((target_mean / price - 1.0) * 100.0, 2)
                c["consensus_upside_pct"] = consensus_upside

                # Valuation proxy: prefer consensus targets, fallback to sector multiple re-rating.
                proxy_method = None
                proxy_upside = None
                if consensus_upside is not None:
                    proxy_method = "consensus_target"
                    proxy_upside = consensus_upside
                else:
                    pe = _safe_float(c.get("pe_fwd"))
                    sec_pe = _safe_float(c.get("sector_median_pe_fwd"))
                    if pe and sec_pe and pe > 0 and sec_pe > 0:
                        proxy_method = "sector_pe_reversion"
                        proxy_upside = round((sec_pe / pe - 1.0) * 100.0, 2)

                c["valuation_proxy_method"] = proxy_method
                c["valuation_proxy_upside_pct"] = proxy_upside

    if not candidates:
        insight = "No recent screener/analyst runs found. Run Screener to generate candidates."
    else:
        insight = "Here are grounded candidates from your latest runs. Tell me your objective to tune weights."

    return {
        "context": context,
        "candidates": candidates,
        "key_points": key_points,
        "insight": insight,
    }


# ---------------------------------------------------------------------------
# Phase 7.40 — per-symbol research context for chat
# ---------------------------------------------------------------------------

_SYMBOL_CONTEXT_MAX_BULLETS = 3  # top N bull/bear bullets to include
_SYMBOL_CONTEXT_BODY_CHARS = 260  # truncate bullet body text at this length
_SYMBOL_CONTEXT_MAX_CAVEATS = 4


def _sc_fmt_money(v: Any) -> str:
    """Format a dollar value; falls through to '—' on non-numeric."""
    try:
        f = float(v)
        if not (f == f):  # NaN check
            return "—"
        if abs(f) >= 1000:
            return f"${f:,.0f}"
        return f"${f:.2f}"
    except (TypeError, ValueError):
        return "—"


def _sc_fmt_pct(v: Any, decimals: int = 1) -> str:
    try:
        f = float(v)
        sign = "+" if f >= 0 else ""
        return f"{sign}{f * 100:.{decimals}f}%" if abs(f) < 1 else f"{sign}{f:.{decimals}f}%"
    except (TypeError, ValueError):
        return "—"


def _sc_short(s: Any, n: int = _SYMBOL_CONTEXT_BODY_CHARS) -> str:
    if not isinstance(s, str):
        return ""
    s = s.strip()
    if len(s) <= n:
        return s
    return s[: n - 1].rstrip() + "…"


def _sc_load_research_row(symbol: str) -> dict[str, Any] | None:
    """Fetch the freshest analyst_research row for one symbol.

    Reuses the existing analyst_research shape (the same row that
    powers the research card). Returns None when nothing published yet.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Real analyst_research schema uses `view` (not analyst_view)
            # and `thesis` (not explanation_short). The helper normalizes
            # to analyst_view/explanation_short downstream so callers
            # don't have to care.
            row = conn.execute(
                text(
                    f"""
                    SELECT symbol, view, conviction, upside_pct,
                           target_range, price_snapshot, checklist_json,
                           thesis, run_ts
                    FROM analyst_research
                    WHERE UPPER(symbol) = UPPER(:sym)
                      -- Ship-dark guard: exclude ONLY the ship-dark
                      -- expectations_engine:v1 compat rows from this "ground truth"
                      -- advisor context (closes the leak if a compat row ever lands
                      -- before the deliberate cutover). A DENYLIST, not an allowlist:
                      -- keep lead_analyst:v1 + etf_verdict_* + demo/NULL/legacy rows
                      -- (an allowlist would hide live ETF verdicts + demo research
                      -- that this reader serves today).
                      -- Reversible cutover: OFF → byte-identical denylist; ON →
                      -- accept + prefer engine rows per symbol (see read_pref).
                      AND {read_pref.denylist_filter()}
                    ORDER BY {read_pref.mv_prefer_order()}run_ts DESC
                    LIMIT 1
                    """
                ),
                {"sym": symbol},
            ).mappings().first()
    except Exception as exc:
        logger = logging.getLogger(__name__)
        logger.debug("_sc_load_research_row(%s) failed: %s", symbol, exc)
        return None
    if not row:
        return None
    d = dict(row)
    # Normalize `view` → `analyst_view` and `thesis` → `explanation_short`
    # so the builder reads a consistent shape regardless of column naming.
    if "view" in d and "analyst_view" not in d:
        d["analyst_view"] = d.get("view")
    if "thesis" in d and "explanation_short" not in d:
        d["explanation_short"] = d.get("thesis")
    # checklist_json may arrive as text on some dialects.
    ck = d.get("checklist_json")
    if isinstance(ck, str):
        try:
            d["checklist_json"] = json.loads(ck)
        except Exception:
            d["checklist_json"] = {}
    for field in ("target_range", "price_snapshot"):
        v = d.get(field)
        if isinstance(v, str):
            try:
                d[field] = json.loads(v)
            except Exception:
                d[field] = {}
    return d


def _build_ipo_context_block(symbol: str) -> str | None:
    """Fallback context block when symbol is in ipo_research but not analyst_research."""
    try:
        from .ipo_analyst import get_latest_ipo_research
        from .ipo_calendar_engine import get_ipo_info
        from .ipo_watchlist_engine import get_active_watchlist
    except Exception:
        return None

    research = None
    try:
        research = get_latest_ipo_research(symbol)
    except Exception:
        pass

    cal = None
    try:
        cal = get_ipo_info(symbol)
    except Exception:
        pass

    wl_entry = None
    try:
        for e in get_active_watchlist():
            if str(e.get("symbol") or "").upper() == symbol or str(e.get("company_name") or "").upper() == symbol:
                wl_entry = e
                break
    except Exception:
        pass

    if not research and not cal and not wl_entry:
        return None

    parts: list[str] = [f"## IPO CONTEXT — {symbol}"]

    if research:
        view = str(research.get("view") or "").upper()
        pricing = str(research.get("pricing_view") or "").upper()
        ftr = research.get("first_trade_view")
        plv = research.get("post_lockup_view")
        conv = research.get("conviction")
        parts.append(f"IPO Analyst verdict: {view} (conviction {conv})" if conv else f"IPO Analyst verdict: {view}")
        if pricing:
            parts.append(f"Pricing assessment: {pricing}")
        if ftr:
            parts.append(f"First-trade outlook: {ftr}")
        if plv:
            parts.append(f"Post-lockup thesis: {plv}")
        thesis = research.get("thesis")
        if thesis:
            parts.append(f"Thesis: {thesis[:300]}")
        ftr_range = research.get("first_trade_range")
        if isinstance(ftr_range, dict):
            lo = ftr_range.get("low_pct")
            mid = ftr_range.get("mid_pct")
            hi = ftr_range.get("high_pct")
            if mid is not None:
                parts.append(f"Expected first-trade range: +{lo}% / +{mid}% / +{hi}% above offer")
        lockup = research.get("lockup_analysis")
        if isinstance(lockup, dict) and lockup.get("expiry_date"):
            parts.append(f"Lockup expiry: {lockup['expiry_date']} ({lockup.get('shares_pct', '?')}% float expansion, {lockup.get('risk_level', '?')} risk)")
        valuation = research.get("valuation_vs_peers")
        if isinstance(valuation, dict) and valuation.get("implied_ps") is not None:
            parts.append(f"Implied P/S at offer: {valuation['implied_ps']:.1f}x (peers: {valuation.get('peer_median_ps', '?')}x, premium: {valuation.get('premium_pct', '?')}%)")
        for case_key, label in [("bull_cases", "Bull"), ("bear_cases", "Bear")]:
            cases = research.get(case_key)
            if isinstance(cases, list) and cases:
                bullets = [str(c.get("title") or c) if isinstance(c, dict) else str(c) for c in cases[:3]]
                parts.append(f"{label} cases: " + "; ".join(bullets))

    if cal:
        bits = []
        if cal.get("ipo_date"):
            bits.append(f"IPO date: {cal['ipo_date']}")
        if cal.get("offer_price"):
            bits.append(f"offer price: ${cal['offer_price']}")
        elif cal.get("price_range_low") and cal.get("price_range_high"):
            bits.append(f"range: ${cal['price_range_low']}-${cal['price_range_high']}")
        if cal.get("market_cap_at_ipo"):
            bits.append(f"mkt cap: ${cal['market_cap_at_ipo']/1e9:.1f}B" if cal['market_cap_at_ipo'] >= 1e9 else f"mkt cap: ${cal['market_cap_at_ipo']/1e6:.0f}M")
        if cal.get("exchange"):
            bits.append(f"exchange: {cal['exchange']}")
        if cal.get("status"):
            bits.append(f"status: {cal['status']}")
        if bits:
            parts.append("Calendar: " + ", ".join(bits))

    if wl_entry:
        bits = [f"stage: {wl_entry.get('stage', '?')}"]
        if wl_entry.get("last_private_valuation"):
            val = wl_entry["last_private_valuation"]
            bits.append(f"last private valuation: ${val/1e9:.1f}B" if val >= 1e9 else f"last private valuation: ${val/1e6:.0f}M")
        if wl_entry.get("estimated_timeline"):
            bits.append(f"timeline: {wl_entry['estimated_timeline']}")
        if wl_entry.get("notes"):
            bits.append(wl_entry["notes"][:200])
        parts.append("Pre-IPO radar: " + ", ".join(bits))

    return "\n".join(parts) if len(parts) > 1 else None


def build_symbol_context_block(symbol: str, is_pro: bool = True) -> str | None:
    """Phase 7.40 — build a rich per-symbol research digest for the chat
    system prompt. Covers every Phase 7.5+ field that the research card
    surfaces (scenarios, view-holds-while conditions, variant perception,
    bull/bear bullets, caveats, consensus) so the advisor has ground
    truth when the user asks any stock-level question — not only when
    they happen to trigger a specific keyword tool.

    Returns None when no research row exists for the symbol (the caller
    omits the block rather than rendering an empty section).

    is_pro gates forensic-score disclosure (Starter plans see the rest
    of the block but no Piotroski / Beneish / Altman Z lines).
    """
    sym = str(symbol or "").strip().upper()
    if not sym:
        return None
    row = _sc_load_research_row(sym)
    if not row:
        return _build_ipo_context_block(sym)

    ck = row.get("checklist_json") or {}
    if not isinstance(ck, dict):
        ck = {}
    tr = row.get("target_range") or {}
    if not isinstance(tr, dict):
        tr = {}
    ps = row.get("price_snapshot") or {}
    if not isinstance(ps, dict):
        ps = {}

    parts: list[str] = []

    # ── Header ───────────────────────────────────────────────────────
    view = str(row.get("analyst_view") or ck.get("view") or "NEUTRAL").upper()
    conviction = row.get("conviction") or ck.get("conviction")
    run_ts = row.get("run_ts")
    run_ts_str = ""
    if run_ts:
        try:
            run_ts_str = str(run_ts)[:10]
        except Exception:
            run_ts_str = ""
    header = f"## SYMBOL CONTEXT — {sym}"
    meta_bits: list[str] = []
    if run_ts_str:
        meta_bits.append(f"as of {run_ts_str}")
    if isinstance(conviction, (int, float)):
        meta_bits.append(f"conviction {int(conviction)}")
    if meta_bits:
        header += f" ({', '.join(meta_bits)})"
    parts.append(header)

    # ── View + expected price + methodology ─────────────────────────
    expected = tr.get("expected") or ck.get("expected_price") or tr.get("target_base")
    live_price = ps.get("price")
    upside = row.get("upside_pct") or ck.get("upside_pct")
    view_line_parts = [f"Research view: {view}"]
    if expected is not None:
        piece = f"expected price {_sc_fmt_money(expected)}"
        if live_price is not None:
            piece += f" vs live {_sc_fmt_money(live_price)}"
        if upside is not None:
            try:
                upv = float(upside)
                piece += f" ({_sc_fmt_pct(upv, 1)})"
            except (TypeError, ValueError):
                pass
        view_line_parts.append(piece)
    parts.append(" — ".join(view_line_parts))

    # `triad_source` is an internal identifier ("single_method:dcf",
    # "blended_multi_method") and was being printed raw into advisor prose.
    # Say which method the base case rests on, and where our methods land.
    triad_source = ck.get("triad_source")
    # Hoisted: the valuation-range block below also reads this, and defining it
    # inside the `if` would NameError on any row without a triad_source.
    _method_names = {
        "dcf": "discounted cash flow", "forward_pe": "forward P/E",
        "peer": "peer multiples", "peg": "growth-adjusted P/E",
        "reverse_dcf": "reverse DCF",
    }
    if triad_source:
        if str(triad_source).startswith("single_method:"):
            fam = str(triad_source).split(":", 1)[1]
            parts.append(
                f"Base case method: {_method_names.get(fam, fam)} "
                "(methods are reported separately, not averaged)"
            )
        elif triad_source == "blended_multi_method":
            parts.append(
                "Base case method: legacy weighted blend of several methods "
                "(superseded — newer runs report each method separately)"
            )
        else:
            parts.append(f"Base case method: {triad_source}")
    vr = ck.get("valuation_range") or {}
    if isinstance(vr, dict) and vr.get("low") and vr.get("high"):
        lo_m = _method_names.get(vr.get("low_method"), vr.get("low_method"))
        hi_m = _method_names.get(vr.get("high_method"), vr.get("high_method"))
        parts.append(
            f"Our methods span ${vr['low']:.2f} ({lo_m}) to "
            f"${vr['high']:.2f} ({hi_m}) — the gap is the live question"
        )

    # ── Scenario triad (bear / base / bull) ─────────────────────────
    scenarios = ck.get("scenarios") or {}
    per_scen = ck.get("per_scenario_assumptions") or {}
    blended = (ck.get("scenario_detail") or {}).get("per_scenario_blended_prices") or {}
    probs = ck.get("scenario_probabilities") or {}
    scenario_lines: list[str] = []
    for name in ("bear", "base", "bull"):
        s = scenarios.get(name) if isinstance(scenarios, dict) else None
        a = per_scen.get(name) if isinstance(per_scen, dict) else None
        b = blended.get(name) if isinstance(blended, dict) else None
        price = None
        if isinstance(s, dict):
            price = s.get("price")
        if price is None and b is not None:
            price = b
        if price is None and isinstance(a, dict):
            price = a.get("price")
        if price is None:
            continue
        prob = None
        if isinstance(probs, dict):
            prob = probs.get(name) or probs.get(f"p_{name}")
        catalyst = None
        if isinstance(a, dict):
            catalyst = a.get("catalyst")
        line = f"  {name.capitalize():4s} ({_sc_fmt_money(price)})"
        if prob is not None:
            try:
                line += f"  p={float(prob) * 100:.0f}%"
            except (TypeError, ValueError):
                pass
        if catalyst:
            line += f"  · catalyst: {_sc_short(str(catalyst), 140)}"
        scenario_lines.append(line)
    if scenario_lines:
        parts.append("Scenarios (probability-weighted):")
        parts.extend(scenario_lines)

    # ── View holds / would shift — reuse the Phase 7.36 composition ──
    # Base catalyst + variant_perception anchor the current view;
    # bear catalyst + primary_risk describe what would flip it.
    base_catalyst = None
    bull_catalyst = None
    bear_catalyst = None
    if isinstance(per_scen, dict):
        for k, dest in (("base", "base_catalyst"), ("bull", "bull_catalyst"), ("bear", "bear_catalyst")):
            bundle = per_scen.get(k)
            if isinstance(bundle, dict) and bundle.get("catalyst"):
                locals()[dest] = str(bundle["catalyst"])
        # locals() trick doesn't set outside; do explicit assignment:
        base_catalyst = (per_scen.get("base") or {}).get("catalyst") if isinstance(per_scen.get("base"), dict) else None
        bull_catalyst = (per_scen.get("bull") or {}).get("catalyst") if isinstance(per_scen.get("bull"), dict) else None
        bear_catalyst = (per_scen.get("bear") or {}).get("catalyst") if isinstance(per_scen.get("bear"), dict) else None
    variant = ck.get("variant_perception")
    primary_risk = (
        ck.get("primary_risk")
        or ((ck.get("debate") or {}).get("adjudication") or {}).get("primary_risk")
    )

    holds_items: list[str] = []
    if base_catalyst:
        holds_items.append(_sc_short(str(base_catalyst)))
    if variant and isinstance(variant, str):
        holds_items.append(_sc_short(variant, 320))
    if holds_items:
        parts.append("View holds while:")
        for item in holds_items:
            parts.append(f"  - {item}")

    bull_items: list[str] = []
    if bull_catalyst:
        bull_items.append(_sc_short(str(bull_catalyst)))
    if bull_items:
        parts.append("Would shift more constructive if:")
        for item in bull_items:
            parts.append(f"  - {item}")

    bear_items: list[str] = []
    if bear_catalyst:
        bear_items.append(_sc_short(str(bear_catalyst)))
    if primary_risk:
        bear_items.append(_sc_short(str(primary_risk)))
    if bear_items:
        parts.append("Would shift cautious if:")
        for item in bear_items:
            parts.append(f"  - {item}")

    # ── Bull / bear filing-backed bullets ────────────────────────────
    def _fmt_bullet(item: dict[str, Any]) -> str | None:
        if not isinstance(item, dict):
            return None
        title = str(item.get("title") or "").strip()
        body = str(item.get("body") or item.get("description") or "").strip()
        if not title and not body:
            return None
        src_line = str(item.get("source_line") or "").strip()
        head = title or _sc_short(body, 80)
        tail = _sc_short(body, _SYMBOL_CONTEXT_BODY_CHARS) if title else ""
        out = f"  - {head}"
        if tail and tail != head:
            out += f": {tail}"
        if src_line:
            out += f" [{_sc_short(src_line, 120)}]"
        return out

    bull_champ = (ck.get("bull_champion") or {}).get("items") or []
    bear_champ = (ck.get("adversarial_challenge") or {}).get("items") or []
    if isinstance(bull_champ, list) and bull_champ:
        lines = [_fmt_bullet(it) for it in bull_champ[:_SYMBOL_CONTEXT_MAX_BULLETS]]
        lines = [l for l in lines if l]
        if lines:
            parts.append("Bull bullets (filing-backed):")
            parts.extend(lines)
    if isinstance(bear_champ, list) and bear_champ:
        lines = [_fmt_bullet(it) for it in bear_champ[:_SYMBOL_CONTEXT_MAX_BULLETS]]
        lines = [l for l in lines if l]
        if lines:
            parts.append("Bear bullets (filing-backed):")
            parts.extend(lines)

    # Fallback when champion/challenger items aren't there — use the
    # plain bull_cases / bear_cases the old row always persists.
    if not bull_champ and isinstance(ck.get("bull_cases"), list):
        lines = []
        for b in ck["bull_cases"][:_SYMBOL_CONTEXT_MAX_BULLETS]:
            if isinstance(b, dict) and (b.get("title") or b.get("body")):
                lines.append(_fmt_bullet(b))
            elif isinstance(b, str):
                lines.append(f"  - {_sc_short(b, _SYMBOL_CONTEXT_BODY_CHARS)}")
        lines = [l for l in lines if l]
        if lines:
            parts.append("Bull cases:")
            parts.extend(lines)
    if not bear_champ and isinstance(ck.get("bear_cases"), list):
        lines = []
        for b in ck["bear_cases"][:_SYMBOL_CONTEXT_MAX_BULLETS]:
            if isinstance(b, dict) and (b.get("title") or b.get("body")):
                lines.append(_fmt_bullet(b))
            elif isinstance(b, str):
                lines.append(f"  - {_sc_short(b, _SYMBOL_CONTEXT_BODY_CHARS)}")
        lines = [l for l in lines if l]
        if lines:
            parts.append("Bear cases:")
            parts.extend(lines)

    # ── Caveats the model didn't price in ───────────────────────────
    caveats = ck.get("caveats")
    if isinstance(caveats, list) and caveats:
        lines: list[str] = []
        for c in caveats[:_SYMBOL_CONTEXT_MAX_CAVEATS]:
            if isinstance(c, dict):
                txt = c.get("description") or c.get("note") or c.get("text") or c.get("body")
                if isinstance(txt, str) and txt.strip():
                    sev = c.get("severity")
                    sev_prefix = f"[{sev}] " if isinstance(sev, str) and sev else ""
                    lines.append(f"  - {sev_prefix}{_sc_short(txt)}")
            elif isinstance(c, str) and c.strip():
                lines.append(f"  - {_sc_short(c)}")
        if lines:
            parts.append("Caveats not priced into DCF:")
            parts.extend(lines)

    # ── Sell-side consensus ─────────────────────────────────────────
    sell_meta = ck.get("sell_side_meta") or ck.get("sell_side") or {}
    if isinstance(sell_meta, dict):
        ac = sell_meta.get("analyst_count")
        pt = ck.get("sell_side_pt")
        buy = sell_meta.get("buy_count")
        hold = sell_meta.get("hold_count")
        sell = sell_meta.get("sell_count")
        bits: list[str] = []
        if isinstance(ac, (int, float)) and ac > 0:
            bits.append(f"{int(ac)} analysts")
        if pt is not None:
            bits.append(f"median {_sc_fmt_money(pt)}")
        if isinstance(buy, (int, float)) or isinstance(hold, (int, float)) or isinstance(sell, (int, float)):
            b = int(buy or 0)
            h = int(hold or 0)
            s = int(sell or 0)
            if b + h + s > 0:
                bits.append(f"buy/hold/sell {b}/{h}/{s}")
        fetched = sell_meta.get("fetched_at") or sell_meta.get("as_of")
        if isinstance(fetched, str) and fetched:
            bits.append(f"as of {fetched[:10]}")
        if bits:
            parts.append("Sell-side consensus: " + " · ".join(bits))

    # ── Transcript signal ───────────────────────────────────────────
    tsig = ck.get("transcript_meta") or ck.get("transcript_signals")
    if isinstance(tsig, dict):
        q = tsig.get("quarter_label") or tsig.get("quarter")
        d = tsig.get("call_date") or tsig.get("event_date") or tsig.get("date")
        direction = tsig.get("guidance_direction") or tsig.get("direction")
        bits = []
        if q:
            bits.append(str(q))
        if d:
            bits.append(f"call {str(d)[:10]}")
        if direction:
            bits.append(f"guidance direction: {direction}")
        if bits:
            parts.append("Latest earnings signal: " + " · ".join(bits))

    # ── Forensic scores (Pro-gated) ─────────────────────────────────
    forensic = ck.get("forensic_scores") or ck.get("forensic") or {}
    if isinstance(forensic, dict) and forensic:
        if is_pro:
            bits = []
            for key, label in (("piotroski", "Piotroski"), ("beneish", "Beneish"),
                               ("altman_z", "Altman Z"), ("altman", "Altman Z"),
                               ("m_score", "Beneish M"), ("f_score", "Piotroski F")):
                v = forensic.get(key)
                if v is None:
                    continue
                try:
                    if isinstance(v, bool):
                        bits.append(f"{label} {'pass' if v else 'fail'}")
                    elif isinstance(v, (int, float)):
                        bits.append(f"{label} {v}")
                    elif isinstance(v, str):
                        bits.append(f"{label} {v}")
                except Exception:
                    continue
            if bits:
                parts.append("Forensic: " + ", ".join(bits))
        else:
            parts.append("Forensic scores: available on Pro (Piotroski, Beneish, Altman Z).")

    # ── Narrative thesis snippet (composed post-reconciliation) ─────
    # Keep this last so it doesn't crowd the structured fields above.
    thesis = None
    if isinstance(ck.get("narrative"), dict):
        thesis = ck["narrative"].get("thesis")
    if not thesis:
        thesis = row.get("explanation_short")
    if isinstance(thesis, str) and thesis.strip():
        parts.append(f"Thesis summary: {_sc_short(thesis, 420)}")

    # Phase 7.30 drift marker — warn the advisor when the research row
    # has been rebased to a new live price (so it knows to lean on the
    # rebased upside rather than the stored scenarios).
    rebased_flag = ck.get("_rebased") or row.get("_rebased")
    if rebased_flag:
        parts.append("Note: research was rebased to live price (price drifted since analysis). "
                     "Upside and view label were recomputed client-side.")

    # Need more than just the header to be useful.
    if len(parts) <= 2:
        return None
    return "\n".join(parts)
