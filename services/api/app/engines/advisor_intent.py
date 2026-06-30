from __future__ import annotations

import re
from typing import Any

from ..core.config import settings
from ..integrations.openai_llm import LLMError, call_openai_json

_RECO_ACTION_PRIORITY = {"BUY": 2, "HOLD": 1, "SELL": 0}


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except Exception:
        return None


def _extract_symbols(question: str | None) -> list[str]:
    found = re.findall(r"\b[A-Z]{1,5}(?:\.[A-Z]{1,3})?\b", str(question or "").upper())
    out: list[str] = []
    for sym in found:
        if sym in {"BUY", "SELL", "HOLD", "ETF", "USD", "USA"}:
            continue
        if sym not in out:
            out.append(sym)
    return out[:8]


def _deterministic_intent(question: str | None) -> dict[str, Any]:
    q = str(question or "").strip().lower()
    syms = _extract_symbols(question)
    if not q:
        return {
            "intent": "clarify",
            "sub_intent": "empty_question",
            "entities": {"symbols": syms},
            "confidence": 0.99,
            "rationale": "Empty input.",
            "clarification_question": "What do you want me to do: run pipeline, compare symbols, or recommend picks?",
            "source": "deterministic",
        }

    orchestration = any(v in q for v in ["run", "start", "refresh", "rerun", "re-run", "update", "recompute"])
    orchestration_target = any(
        t in q
        for t in [
            "analyst",
            "pipeline",
            "doc loader",
            "screener",
            "discovery",
            "market data",
            "quality eval",
            "deep dive",
            "ideas",
        ]
    )
    if orchestration and orchestration_target:
        return {
            "intent": "orchestrate_pipeline",
            "sub_intent": "run_or_refresh",
            "entities": {"symbols": syms},
            "confidence": 0.92,
            "rationale": "Explicit run/refresh command with pipeline target.",
            "clarification_question": None,
            "source": "deterministic",
        }

    if any(k in q for k in ["status", "progress", "running", "run id", "heartbeat", "stuck"]):
        return {
            "intent": "status_check",
            "sub_intent": "run_status",
            "entities": {"symbols": syms},
            "confidence": 0.9,
            "rationale": "Status/progress request detected.",
            "clarification_question": None,
            "source": "deterministic",
        }

    if (("compare" in q or "vs" in q) and len(syms) >= 2) or any(k in q for k in ["better buy", "which is better"]):
        return {
            "intent": "symbol_comparison",
            "sub_intent": "head_to_head",
            "entities": {"symbols": syms[:2]},
            "confidence": 0.86,
            "rationale": "Comparison language + multiple symbols.",
            "clarification_question": None,
            "source": "deterministic",
        }

    if any(k in q for k in ["buy", "sell", "hold", "recommend", "top picks", "what should i buy", "stock recommendation"]):
        return {
            "intent": "recommendation_request",
            "sub_intent": "portfolio_actionable",
            "entities": {"symbols": syms},
            "confidence": 0.84,
            "rationale": "Action/recommendation language detected.",
            "clarification_question": None,
            "source": "deterministic",
        }

    if any(k in q for k in ["weights", "strategy", "risk profile", "methodology", "tune"]):
        return {
            "intent": "strategy_tuning",
            "sub_intent": "config_update",
            "entities": {"symbols": syms},
            "confidence": 0.81,
            "rationale": "Strategy/config tuning request detected.",
            "clarification_question": None,
            "source": "deterministic",
        }

    return {
        "intent": "general_qna",
        "sub_intent": "analysis_question",
        "entities": {"symbols": syms},
        "confidence": 0.62,
        "rationale": "Default analytical question.",
        "clarification_question": None,
        "source": "deterministic",
    }


def _llm_intent(question: str | None) -> dict[str, Any] | None:
    if not settings.OPENAI_API_KEY or not settings.ADVISOR_USE_LLM:
        return None
    schema = {
        "intent": "orchestrate_pipeline|status_check|symbol_comparison|recommendation_request|strategy_tuning|general_qna|clarify",
        "sub_intent": "short tag",
        "entities": {
            "symbols": ["AAPL", "MSFT"],
            "horizon_years": 5,
            "risk_tolerance": "low|medium|high|unknown",
        },
        "confidence": 0.0,
        "rationale": "one sentence",
        "clarification_question": "optional one question",
    }
    system = (
        "Classify user intent for an equity-research advisor router. "
        "Return JSON only, no prose. Prefer high precision over recall."
    )
    try:
        out = call_openai_json(system, str(question or ""), schema, use_case="research_planner")
    except LLMError:
        return None
    except Exception:
        return None
    if not isinstance(out, dict):
        return None
    try:
        conf = float(out.get("confidence") or 0.0)
    except Exception:
        conf = 0.0
    out["confidence"] = max(0.0, min(1.0, conf))
    out["source"] = "llm"
    return out


def parse_intent_packet(question: str | None) -> dict[str, Any]:
    det = _deterministic_intent(question)
    llm = _llm_intent(question)
    if not llm:
        return det
    if float(llm.get("confidence") or 0.0) >= float(det.get("confidence") or 0.0) + 0.12:
        return llm
    return det


def build_execution_plan(intent_packet: dict[str, Any], *, region: str | None, top_n: int | None) -> dict[str, Any]:
    intent = str(intent_packet.get("intent") or "general_qna")
    symbols = (intent_packet.get("entities") or {}).get("symbols") if isinstance(intent_packet.get("entities"), dict) else []
    if not isinstance(symbols, list):
        symbols = []
    if intent == "orchestrate_pipeline":
        return {
            "plan_type": "delegate_consumer_analyst",
            "region": region or "us",
            "steps": ["shared_data_refresh", "shared_analyst_refresh", "ideas"],
            "top_n": int(top_n or 50),
            "process_limit": int(top_n or 50),
            "symbols_focus": symbols[:8],
        }
    if intent == "status_check":
        return {
            "plan_type": "direct_status_answer",
            "region": region or "us",
            "steps": ["read_latest_meta"],
            "symbols_focus": symbols[:8],
        }
    if intent in {"recommendation_request", "symbol_comparison"}:
        return {
            "plan_type": "direct_recommendation_with_policy_gate",
            "region": region or "us",
            "steps": ["read_grounded_context", "policy_gate", "recommend_or_block"],
            "top_n": int(top_n or 5),
            "symbols_focus": symbols[:8],
        }
    return {
        "plan_type": "direct_answer",
        "region": region or "us",
        "steps": ["read_grounded_context", "answer"],
        "top_n": int(top_n or 5),
        "symbols_focus": symbols[:8],
    }


def evaluate_recommendation_policy(
    *,
    intent_packet: dict[str, Any],
    analyst_rows: list[dict[str, Any]] | None,
    min_rows: int = 1,
    min_conviction: int = 35,
    min_evidence_docs: int = 1,
) -> dict[str, Any]:
    rows = [r for r in (analyst_rows or []) if isinstance(r, dict) and r.get("symbol")]
    reasons: list[str] = []
    if len(rows) < int(min_rows):
        reasons.append("no_analyst_candidates")
    ready_rows: list[dict[str, Any]] = []
    for r in rows:
        view = str(r.get("analyst_view") or "").upper()
        if view not in {"POSITIVE", "NEUTRAL", "NEGATIVE"}:
            continue
        conviction = _to_float(r.get("conviction")) or 0.0
        checklist = r.get("checklist_json") if isinstance(r.get("checklist_json"), dict) else {}
        evidence_count = int((checklist or {}).get("evidence_count") or 0)
        if conviction < float(min_conviction):
            continue
        if evidence_count < int(min_evidence_docs):
            continue
        ready_rows.append(r)

    if not ready_rows:
        reasons.append("insufficient_ready_evidence")

    ready = len(ready_rows) > 0 and not reasons
    remediation = []
    if not ready:
        remediation = [
            "Run shared-data refresh for missing filings/facts.",
            "Run shared-analyst refresh on the target universe.",
            "Re-run recommendation once readiness gate passes.",
        ]
    return {
        "ready": bool(ready),
        "intent": str(intent_packet.get("intent") or ""),
        "checked_rows": len(rows),
        "ready_rows": len(ready_rows),
        "reasons": reasons,
        "remediation": remediation,
        "thresholds": {
            "min_rows": int(min_rows),
            "min_conviction": int(min_conviction),
            "min_evidence_docs": int(min_evidence_docs),
        },
    }


def build_definitive_recommendations(
    analyst_rows: list[dict[str, Any]],
    *,
    max_items: int = 3,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in analyst_rows:
        sym = str(r.get("symbol") or "").upper().strip()
        if not sym:
            continue
        view = str(r.get("analyst_view") or "").upper()
        action = {"POSITIVE": "BUY", "NEUTRAL": "HOLD", "NEGATIVE": "SELL"}.get(view, "HOLD")
        conviction = max(0.0, min(100.0, _to_float(r.get("conviction")) or 0.0))
        confidence = round(conviction / 100.0, 3)
        upside = _to_float(r.get("upside_pct"))
        price_snapshot = r.get("price_snapshot") if isinstance(r.get("price_snapshot"), dict) else {}
        target_range = r.get("target_range") if isinstance(r.get("target_range"), dict) else {}
        industry_context = r.get("industry_context") if isinstance(r.get("industry_context"), dict) else None
        price = _to_float(price_snapshot.get("price"))
        target_base = _to_float(target_range.get("target_base"))
        target_low = _to_float(target_range.get("target_low"))
        target_12m = target_base if target_base is not None else (price * (1.0 + upside) if price and upside is not None else None)
        downside_12m = ((target_low / price) - 1.0) if (price and target_low is not None and price > 0) else None
        if action == "BUY":
            position_size = round(max(1.0, min(8.0, conviction / 15.0)), 2)
        elif action == "HOLD":
            position_size = 0.0
        else:
            position_size = round(max(0.0, min(6.0, conviction / 20.0)), 2)

        checklist = r.get("checklist_json") if isinstance(r.get("checklist_json"), dict) else {}
        evidence_ids = (checklist or {}).get("evidence_ids") if isinstance((checklist or {}).get("evidence_ids"), list) else []
        evidence_refs = [f"evidence:{int(e)}" for e in evidence_ids[:5] if str(e).isdigit()]
        thesis = str(r.get("explanation_short") or f"{sym} rated {action} by current analyst model.").strip()
        if industry_context and str(industry_context.get("summary") or "").strip():
            thesis = f"{thesis} Industry context: {str(industry_context.get('summary')).strip()}"

        out.append(
            {
                "symbol": sym,
                "action": action,
                "confidence": confidence,
                "position_size_pct": position_size,
                "target_12m": target_12m,
                "downside_12m": downside_12m,
                "thesis": thesis,
                "falsifier": "Thesis invalidates if new filings/facts materially contradict core assumptions.",
                "monitoring_triggers": [
                    "Quarterly filing update with material guidance change.",
                    "Price-action divergence vs target range.",
                ],
                "evidence_refs": evidence_refs,
                "industry_context": industry_context,
            }
        )

    out.sort(
        key=lambda x: (
            _RECO_ACTION_PRIORITY.get(str(x.get("action") or "HOLD").upper(), 0),
            float(x.get("confidence") or 0.0),
        ),
        reverse=True,
    )
    return out[: max(1, int(max_items))]


def verify_execution(plan: dict[str, Any], response: dict[str, Any]) -> dict[str, Any]:
    checks_failed: list[str] = []
    plan_type = str(plan.get("plan_type") or "")
    if not response.get("session_id"):
        checks_failed.append("missing_session_id")
    if plan_type == "delegate_consumer_analyst":
        handoff = response.get("handoff")
        if not isinstance(handoff, dict) or not handoff.get("run_id"):
            checks_failed.append("missing_handoff_run")
    if plan_type == "direct_recommendation_with_policy_gate":
        if "policy_gate" not in response:
            checks_failed.append("missing_policy_gate")
        gate = response.get("policy_gate")
        if isinstance(gate, dict) and bool(gate.get("ready")) and not response.get("recommendations"):
            checks_failed.append("ready_gate_without_recommendations")
    return {"ok": len(checks_failed) == 0, "checks_failed": checks_failed}
