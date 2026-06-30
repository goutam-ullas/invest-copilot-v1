from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..integrations.openai_llm import LLMError, call_openai_json
from ..migrations import require_table
from .analyst_modules import profile_store as analyst_profile_store
from .shared_analyst_agents import (
    run_shared_analyst_refresh,
    run_shared_core_analyst_tool,
    run_shared_deep_dive_tool,
    run_shared_industry_analyst_tool,
    run_shared_ideas_tool,
    run_shared_quality_eval_tool,
)
from .shared_data_agent import (
    run_discovery_tool,
    run_docloader_tool,
    run_market_data_sync_tool,
    run_shared_data_refresh,
)
from .screener import (
    MODE_CATEGORY_WINNERS,
    MODE_MARKET_LEADERS,
    get_active_config_db,
    run_hybrid_screener_configurable,
    set_active_config_db,
)

_ALLOWED_STEPS = [
    "discovery",
    "screener",
    "market_data_sync",
    "docloader",
    "shared_data_refresh",
    "analyst",
    "industry_analyst",
    "deep_dive",
    "quality_eval",
    "ideas",
    "shared_analyst_refresh",
]
_STEP_ALIASES = {
    "market_data": "market_data_sync",
    "shared_data": "shared_data_refresh",
    "shared_analyst": "shared_analyst_refresh",
    "industry": "industry_analyst",
}
_ALLOWED_MODES = {MODE_MARKET_LEADERS, MODE_CATEGORY_WINNERS}
_DEFAULT_WEIGHTS = {
    "w_growth": 0.25,
    "w_mom": 0.15,
    "w_value": 0.2,
    "w_quality": 0.25,
    "w_risk": 0.15,
}
_ALLOWED_SCREENER_METHODOLOGIES = {
    "balanced",
    "growth",
    "value",
    "quality",
    "momentum",
    "defensive",
}
_ALLOWED_VALUATION_METHODOLOGIES = {
    "blended",
    "multiples",
    "cash_flow",
    "yield",
    "conservative",
}
_ALLOWED_METHODOLOGY_VISIBILITY = {"simple", "standard", "detailed"}
_SCREENER_METHODOLOGY_WEIGHTS = {
    "balanced": dict(_DEFAULT_WEIGHTS),
    "growth": {"w_growth": 0.36, "w_mom": 0.22, "w_value": 0.08, "w_quality": 0.22, "w_risk": 0.12},
    "value": {"w_growth": 0.12, "w_mom": 0.08, "w_value": 0.42, "w_quality": 0.23, "w_risk": 0.15},
    "quality": {"w_growth": 0.18, "w_mom": 0.08, "w_value": 0.15, "w_quality": 0.41, "w_risk": 0.18},
    "momentum": {"w_growth": 0.24, "w_mom": 0.42, "w_value": 0.07, "w_quality": 0.17, "w_risk": 0.10},
    "defensive": {"w_growth": 0.10, "w_mom": 0.08, "w_value": 0.24, "w_quality": 0.34, "w_risk": 0.24},
}
_STOP_WORD_TICKERS = {
    "US",
    "USA",
    "AI",
    "ETF",
    "GDP",
    "EPS",
    "PE",
    "YOY",
    "QOQ",
    "CEO",
    "CFO",
    "DCF",
    "SEC",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return _now_utc().isoformat()


def _loads_json(value: Any, fallback: Any) -> Any:
    if value is None:
        return fallback
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(str(value))
        return parsed
    except Exception:
        return fallback


def _dumps_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, default=str)


def _normalize_region(region: str | None) -> str:
    r = (region or "us").strip().lower()
    return "india" if r in {"in", "india"} else "us"


def _extract_symbols(text: str) -> list[str]:
    found = re.findall(r"\b[A-Z]{1,5}(?:\.[A-Z])?\b", (text or "").upper())
    out: list[str] = []
    for s in found:
        if s in _STOP_WORD_TICKERS:
            continue
        if s not in out:
            out.append(s)
    return out[:30]


def _extract_number(text: str, patterns: list[str], default: int) -> int:
    t = text or ""
    for pat in patterns:
        m = re.search(pat, t, flags=re.IGNORECASE)
        if not m:
            continue
        try:
            return int(m.group(1))
        except Exception:
            continue
    return default


def _normalize_weights(weights: dict[str, Any] | None) -> dict[str, float]:
    raw = dict(_DEFAULT_WEIGHTS)
    if isinstance(weights, dict):
        for k in raw.keys():
            if k in weights:
                try:
                    raw[k] = float(weights[k])
                except Exception:
                    pass
    clamped = {k: max(0.0, min(1.0, float(v))) for k, v in raw.items()}
    total = sum(clamped.values())
    if total <= 1e-9:
        return dict(_DEFAULT_WEIGHTS)
    return {k: round(v / total, 6) for k, v in clamped.items()}


def _weights_for_screener_methodology(methodology: str | None) -> dict[str, float]:
    key = str(methodology or "balanced").strip().lower()
    preset = _SCREENER_METHODOLOGY_WEIGHTS.get(key) or _SCREENER_METHODOLOGY_WEIGHTS["balanced"]
    return _normalize_weights(preset)


def _pick_last_keyword_match(text_l: str, keyword_map: dict[str, list[str]], default_value: str) -> str:
    best_value = default_value
    best_idx = -1
    for value, keywords in keyword_map.items():
        for kw in keywords:
            idx = text_l.rfind(kw)
            if idx > best_idx:
                best_idx = idx
                best_value = value
    return best_value


def _detect_screener_methodology(text_l: str) -> str:
    return _pick_last_keyword_match(
        text_l,
        {
            "growth": ["high growth", "growth", "compounder", "compounding"],
            "value": ["undervalued", "cheap", "deep value", "value"],
            "quality": ["high quality", "quality", "moat", "financial strength", "durable"],
            "momentum": ["momentum", "trend", "breakout", "relative strength"],
            "defensive": ["defensive", "capital preservation", "downside", "low volatility", "stable"],
        },
        "balanced",
    )


def _detect_valuation_methodology(text_l: str) -> str:
    return _pick_last_keyword_match(
        text_l,
        {
            "multiples": ["multiple", "multiples", "peer valuation", "comparable", "p/e", "p/s", "ev/ebitda"],
            "cash_flow": ["cash flow", "dcf", "discounted cash flow", "intrinsic value"],
            "yield": ["yield", "earnings yield", "fcf yield", "cash-flow yield"],
            "conservative": ["conservative valuation", "margin of safety", "downside protection"],
        },
        "blended",
    )


def _detect_methodology_visibility(text_l: str) -> str:
    return _pick_last_keyword_match(
        text_l,
        {
            "simple": ["keep it simple", "plain language", "brief", "simple", "short answer", "quick summary"],
            "detailed": ["detailed", "deep dive", "show your work", "step by step", "explain assumptions"],
        },
        "standard",
    )


def _screener_methodology_label(methodology: str) -> str:
    mapping = {
        "balanced": "balanced shortlist ranking",
        "growth": "growth-led shortlist ranking",
        "value": "value-led shortlist ranking",
        "quality": "quality-first shortlist ranking",
        "momentum": "momentum-led shortlist ranking",
        "defensive": "defensive shortlist ranking",
    }
    return mapping.get(methodology, "balanced shortlist ranking")


def _valuation_methodology_label(methodology: str) -> str:
    mapping = {
        "blended": "blended fair-value approach",
        "multiples": "peer-multiples fair-value approach",
        "cash_flow": "cash-flow fair-value approach",
        "yield": "yield-based fair-value approach",
        "conservative": "conservative fair-value approach",
    }
    return mapping.get(methodology, "blended fair-value approach")


def _methodology_visibility_label(visibility: str) -> str:
    mapping = {
        "simple": "simple explanations",
        "standard": "balanced explanations",
        "detailed": "detailed explanations",
    }
    return mapping.get(visibility, "balanced explanations")


def _plan_summary(plan: dict[str, Any]) -> str:
    steps = [str(s) for s in (plan.get("steps") or [])]
    if not steps:
        return "I will refresh your stock shortlist and update your analysis."
    pretty = []
    mapping = {
        "discovery": "refresh the stock universe",
        "screener": "rank the best candidates",
        "market_data_sync": "sync market-price history",
        "docloader": "pull the latest filings and financial facts",
        "shared_data_refresh": "run shared data freshness refresh",
        "analyst": "run deep company analysis",
        "industry_analyst": "run industry regime analysis",
        "deep_dive": "prepare in-depth company briefs",
        "quality_eval": "run analysis quality evaluation",
        "ideas": "refresh your best ideas list",
        "shared_analyst_refresh": "run shared analyst refresh",
    }
    for s in steps:
        pretty.append(mapping.get(s, s))
    base = "I will " + ", then ".join(pretty) + "."
    screener_method = str(plan.get("screener_methodology") or "balanced").strip().lower()
    valuation_method = str(plan.get("valuation_methodology") or "blended").strip().lower()
    visibility = str(plan.get("methodology_visibility") or "standard").strip().lower()
    return (
        f"{base} I will use a {_screener_methodology_label(screener_method)}, "
        f"a {_valuation_methodology_label(valuation_method)}, and {_methodology_visibility_label(visibility)}."
    )


def _render_code(plan: dict[str, Any]) -> str:
    compact = {
        "region": plan.get("region"),
        "mode": plan.get("mode"),
        "screener_methodology": plan.get("screener_methodology"),
        "valuation_methodology": plan.get("valuation_methodology"),
        "methodology_visibility": plan.get("methodology_visibility"),
        "steps": plan.get("steps"),
        "top_n": plan.get("top_n"),
        "process_limit": plan.get("process_limit"),
        "doc_limit": plan.get("doc_limit"),
        "ideas_limit": plan.get("ideas_limit"),
        "industry_min_symbols": plan.get("industry_min_symbols"),
        "weights": plan.get("weights"),
    }
    return (
        "# Analyst Agent generated plan\n"
        "plan = "
        + json.dumps(compact, ensure_ascii=True, indent=2)
        + "\n"
        "# Orchestrator executes each step in order using existing engines.\n"
        "result = orchestrator.run(plan)\n"
    )


def _build_deterministic_plan(*, objective: str, strategy_note: str | None, risk_profile: str | None, region: str, conversation: list[dict[str, Any]]) -> dict[str, Any]:
    text_parts = [objective or "", strategy_note or "", risk_profile or ""]
    text_parts.extend([str(m.get("content") or "") for m in conversation[-8:]])
    blob = "\n".join(text_parts)
    blob_l = blob.lower()

    mode = MODE_CATEGORY_WINNERS if any(k in blob_l for k in ["sector", "industry", "peer", "category"]) else MODE_MARKET_LEADERS
    screener_methodology = _detect_screener_methodology(blob_l)
    valuation_methodology = _detect_valuation_methodology(blob_l)
    methodology_visibility = _detect_methodology_visibility(blob_l)

    deep = any(k in blob_l for k in ["deep", "diligence", "10-k", "10-q", "filing", "facts", "narrative", "fundamental"])
    wants_industry = any(k in blob_l for k in ["industry", "sector", "peer", "peer group", "thematic", "theme"])
    refresh_discovery = any(k in blob_l for k in ["refresh universe", "discovery", "new universe", "rescan universe"])
    wants_ideas = any(k in blob_l for k in ["idea", "thesis", "why now", "best picks", "top picks"])
    wants_quality_eval = any(k in blob_l for k in ["quality eval", "quality evaluation", "scorecard", "analysis quality"])

    top_n = _extract_number(blob, [r"top\s*n\s*(\d+)", r"top\s*(\d+)"], 100)
    process_limit = _extract_number(blob, [r"process\s*limit\s*(\d+)", r"analy[sz]e\s*(\d+)"], top_n)
    doc_limit = _extract_number(blob, [r"doc\s*limit\s*(\d+)", r"filings\s*(\d+)"], 300 if deep else 0)
    ideas_limit = _extract_number(blob, [r"ideas?\s*limit\s*(\d+)", r"ideas?\s*(\d+)"], 10)

    weights = dict(_weights_for_screener_methodology(screener_methodology))
    if any(k in blob_l for k in ["conservative", "low risk", "defensive", "stable"]):
        weights["w_risk"] += 0.10
        weights["w_mom"] -= 0.05
        if valuation_methodology == "blended":
            valuation_methodology = "conservative"
    if any(k in blob_l for k in ["aggressive", "high growth", "risk-on", "momentum"]):
        weights["w_growth"] += 0.05
        weights["w_mom"] += 0.10
        weights["w_risk"] -= 0.05
        weights["w_value"] -= 0.05
    if any(k in blob_l for k in ["value", "undervalued", "cheap"]):
        weights["w_value"] += 0.10
        weights["w_growth"] -= 0.05
    if any(k in blob_l for k in ["quality", "moat", "balance sheet", "financial strength"]):
        weights["w_quality"] += 0.10
        weights["w_mom"] -= 0.05

    steps: list[str] = []
    if refresh_discovery:
        steps.append("discovery")
    steps.append("screener")
    if deep:
        steps.append("shared_data_refresh")
    steps.append("analyst")
    if wants_industry:
        steps.append("industry_analyst")
    if deep:
        steps.append("deep_dive")
    if wants_quality_eval:
        steps.append("quality_eval")
    if wants_ideas:
        steps.append("ideas")

    symbols = _extract_symbols(blob)

    return {
        "region": _normalize_region(region),
        "mode": mode,
        "screener_methodology": screener_methodology,
        "valuation_methodology": valuation_methodology,
        "methodology_visibility": methodology_visibility,
        "top_n": top_n,
        "process_limit": process_limit,
        "doc_limit": (doc_limit if doc_limit > 0 else None),
        "ideas_limit": ideas_limit,
        "industry_min_symbols": 3,
        "target_run_ts": None,
        "steps": steps,
        "weights": _normalize_weights(weights),
        "symbols_focus": symbols,
        "reasoning": [
            "Generated from objective + recent conversation.",
            "Uses existing discovery/screener/docloader/analyst engines.",
            "Plan is validated before execution.",
            f"Screener methodology: {screener_methodology}.",
            f"Valuation methodology: {valuation_methodology}.",
        ],
    }


def _apply_profile_defaults_to_plan(plan: dict[str, Any], profile: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(plan or {})
    prof = profile if isinstance(profile, dict) else {}
    if not out.get("screener_methodology") and prof.get("screener_methodology"):
        out["screener_methodology"] = prof.get("screener_methodology")
    if not out.get("valuation_methodology") and prof.get("valuation_methodology"):
        out["valuation_methodology"] = prof.get("valuation_methodology")
    if not out.get("methodology_visibility") and prof.get("methodology_visibility"):
        out["methodology_visibility"] = prof.get("methodology_visibility")
    if not out.get("region") and prof.get("region"):
        out["region"] = prof.get("region")
    return out


def _llm_plan(*, objective: str, strategy_note: str | None, risk_profile: str | None, region: str, conversation: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not settings.OPENAI_API_KEY:
        return None

    schema_hint = {
        "summary": "short summary",
        "plan": {
            "region": "us|india",
            "mode": "market_leaders|category_winners",
            "screener_methodology": "balanced|growth|value|quality|momentum|defensive",
            "valuation_methodology": "blended|multiples|cash_flow|yield|conservative",
            "methodology_visibility": "simple|standard|detailed",
            "top_n": 100,
            "process_limit": 100,
            "doc_limit": 300,
            "ideas_limit": 10,
            "industry_min_symbols": 3,
            "target_run_ts": None,
            "steps": ["screener", "docloader", "analyst", "industry_analyst", "deep_dive"],
            "weights": {
                "w_growth": 0.25,
                "w_mom": 0.15,
                "w_value": 0.2,
                "w_quality": 0.25,
                "w_risk": 0.15,
            },
            "symbols_focus": ["AAPL", "MSFT"],
            "reasoning": ["one", "two"],
        },
    }
    conversation_excerpt = [
        {"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")[:500]}
        for m in conversation[-8:]
    ]
    user_prompt = (
        f"Objective: {objective}\n"
        f"Strategy note: {strategy_note or ''}\n"
        f"Risk profile: {risk_profile or ''}\n"
        f"Region: {region}\n"
        f"Recent conversation: {json.dumps(conversation_excerpt, ensure_ascii=True)}\n"
        "Build an execution plan for a financial research assistant orchestrator."
    )
    system_prompt = (
        "You are an orchestration planner for an investing copilot. "
        "Return only valid JSON and keep the plan safe, bounded, and deterministic. "
        "The summary must be plain-English and easy to understand for a finance-literate non-professional investor. "
        "Do not use internal codenames or technical version labels."
    )
    try:
        out = call_openai_json(system_prompt, user_prompt, schema_hint, use_case="research_planner")
    except LLMError:
        return None
    except Exception:
        return None
    if not isinstance(out, dict):
        return None
    plan = out.get("plan")
    if not isinstance(plan, dict):
        return None
    summary = str(out.get("summary") or "").strip() or _plan_summary(plan)
    return {"summary": summary, "plan": plan}


def validate_plan(plan: dict[str, Any] | None, *, region_fallback: str | None = None) -> dict[str, Any]:
    p = dict(plan or {})
    issues: list[str] = []

    region = _normalize_region(str(p.get("region") or region_fallback or "us"))

    mode = str(p.get("mode") or MODE_MARKET_LEADERS).strip().lower()
    if mode not in _ALLOWED_MODES:
        issues.append(f"unsupported_mode:{mode}")
        mode = MODE_MARKET_LEADERS

    screener_methodology = str(p.get("screener_methodology") or "balanced").strip().lower()
    if screener_methodology not in _ALLOWED_SCREENER_METHODOLOGIES:
        issues.append(f"unsupported_screener_methodology:{screener_methodology}")
        screener_methodology = "balanced"

    valuation_methodology = str(p.get("valuation_methodology") or "blended").strip().lower()
    if valuation_methodology not in _ALLOWED_VALUATION_METHODOLOGIES:
        issues.append(f"unsupported_valuation_methodology:{valuation_methodology}")
        valuation_methodology = "blended"

    methodology_visibility = str(p.get("methodology_visibility") or "standard").strip().lower()
    if methodology_visibility not in _ALLOWED_METHODOLOGY_VISIBILITY:
        issues.append(f"unsupported_methodology_visibility:{methodology_visibility}")
        methodology_visibility = "standard"

    try:
        top_n = int(p.get("top_n") or 100)
    except Exception:
        top_n = 100
        issues.append("invalid_top_n")
    top_n = max(5, min(top_n, 5000))

    try:
        process_limit = int(p.get("process_limit") or top_n)
    except Exception:
        process_limit = top_n
        issues.append("invalid_process_limit")
    process_limit = max(top_n, min(process_limit, 5000))

    doc_limit_raw = p.get("doc_limit")
    if doc_limit_raw in (None, "", 0):
        doc_limit = None
    else:
        try:
            doc_limit = max(1, min(int(doc_limit_raw), 5000))
        except Exception:
            doc_limit = None
            issues.append("invalid_doc_limit")

    try:
        ideas_limit = int(p.get("ideas_limit") or 10)
    except Exception:
        ideas_limit = 10
        issues.append("invalid_ideas_limit")
    ideas_limit = max(1, min(ideas_limit, 25))

    try:
        industry_min_symbols = int(p.get("industry_min_symbols") or 3)
    except Exception:
        industry_min_symbols = 3
        issues.append("invalid_industry_min_symbols")
    industry_min_symbols = max(2, min(industry_min_symbols, 20))

    steps_raw = p.get("steps") if isinstance(p.get("steps"), list) else []
    seen: set[str] = set()
    steps: list[str] = []
    for s in steps_raw:
        step = str(s or "").strip().lower()
        step = _STEP_ALIASES.get(step, step)
        if step not in _ALLOWED_STEPS:
            issues.append(f"unsupported_step:{step}")
            continue
        if step in seen:
            continue
        seen.add(step)
        steps.append(step)

    if not steps:
        steps = ["screener", "analyst"]

    # Enforce strict stage ordering.
    step_rank = {name: idx for idx, name in enumerate(_ALLOWED_STEPS)}
    steps = sorted(steps, key=lambda x: step_rank[x])

    raw_weights = p.get("weights") if isinstance(p.get("weights"), dict) else None
    if raw_weights is None:
        weights = _weights_for_screener_methodology(screener_methodology)
    else:
        weights = _normalize_weights(raw_weights)

    symbols_focus = []
    if isinstance(p.get("symbols_focus"), list):
        for s in p.get("symbols_focus"):
            sym = str(s or "").strip().upper()
            if not sym:
                continue
            if sym in symbols_focus:
                continue
            symbols_focus.append(sym)
    symbols_focus = symbols_focus[:30]

    target_run_ts = p.get("target_run_ts")
    if target_run_ts is not None:
        target_run_ts = str(target_run_ts).strip() or None

    normalized = {
        "region": region,
        "mode": mode,
        "screener_methodology": screener_methodology,
        "valuation_methodology": valuation_methodology,
        "methodology_visibility": methodology_visibility,
        "top_n": top_n,
        "process_limit": process_limit,
        "doc_limit": doc_limit,
        "ideas_limit": ideas_limit,
        "industry_min_symbols": industry_min_symbols,
        "target_run_ts": target_run_ts,
        "steps": steps,
        "weights": weights,
        "symbols_focus": symbols_focus,
        "reasoning": [str(x) for x in (p.get("reasoning") or [])][:8] if isinstance(p.get("reasoning"), list) else [],
    }

    return {
        "valid": len([i for i in issues if i.startswith("unsupported_")]) == 0,
        "issues": issues,
        "normalized_plan": normalized,
    }


def _compact_result(value: Any, max_len: int = 1200) -> Any:
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, str):
        return value if len(value) <= max_len else value[:max_len] + "..."
    if isinstance(value, list):
        return [_compact_result(v, max_len=max_len) for v in value[:20]]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 40:
                out["_truncated"] = True
                break
            out[str(k)] = _compact_result(v, max_len=max_len)
        return out
    return str(value)


def _require_agent_tables() -> None:
    require_table("analyst_agent_sessions")
    require_table("analyst_agent_artifacts")


def get_agent_session(session_id: str, user_id: str | None) -> dict[str, Any] | None:
    _require_agent_tables()
    uid = normalize_user_id(user_id)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_agent_sessions
                WHERE session_id = :sid AND user_id = :uid
                """
            ),
            {"sid": session_id, "uid": uid},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["conversation"] = _loads_json(out.get("conversation_json"), [])
    return out


def create_agent_session(
    *,
    objective: str,
    strategy_note: str | None,
    risk_profile: str | None,
    region: str | None,
    user_id: str | None,
) -> dict[str, Any]:
    _require_agent_tables()
    uid = normalize_user_id(user_id)
    sid = uuid.uuid4().hex
    reg = _normalize_region(region)
    now_iso = _iso_now()

    objective_clean = str(objective or "").strip()
    if not objective_clean:
        raise ValueError("objective is required")

    conversation = [
        {
            "role": "user",
            "content": objective_clean,
            "ts": now_iso,
        }
    ]

    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO analyst_agent_sessions (
                  session_id, user_id, region, status, objective, strategy_note, risk_profile,
                  conversation_json, latest_artifact_id, created_at, updated_at
                )
                VALUES (
                  :sid, :uid, :region, 'active', :objective, :strategy_note, :risk_profile,
                  :conversation_json, NULL, :created_at, :updated_at
                )
                """
            ),
            {
                "sid": sid,
                "uid": uid,
                "region": reg,
                "objective": objective_clean,
                "strategy_note": (strategy_note or None),
                "risk_profile": (risk_profile or None),
                "conversation_json": _dumps_json(conversation),
                "created_at": now_iso,
                "updated_at": now_iso,
            },
        )

    session = get_agent_session(sid, uid)
    if not session:
        raise RuntimeError("failed to create analyst agent session")
    return session


def append_agent_message(session_id: str, *, message: str, user_id: str | None, role: str = "user") -> dict[str, Any]:
    session = get_agent_session(session_id, user_id)
    if not session:
        raise ValueError("session_not_found")

    content = str(message or "").strip()
    if not content:
        raise ValueError("message is required")

    conversation = session.get("conversation") if isinstance(session.get("conversation"), list) else []
    conversation.append(
        {
            "role": role,
            "content": content,
            "ts": _iso_now(),
        }
    )

    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                UPDATE analyst_agent_sessions
                SET conversation_json=:conversation_json,
                    updated_at=:updated_at
                WHERE session_id=:sid AND user_id=:uid
                """
            ),
            {
                "sid": session_id,
                "uid": normalize_user_id(user_id),
                "conversation_json": _dumps_json(conversation),
                "updated_at": _iso_now(),
            },
        )

    updated = get_agent_session(session_id, user_id)
    if not updated:
        raise RuntimeError("failed to update session")
    return updated


def get_agent_artifact(artifact_id: str, user_id: str | None) -> dict[str, Any] | None:
    _require_agent_tables()
    uid = normalize_user_id(user_id)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_agent_artifacts
                WHERE artifact_id = :aid AND user_id = :uid
                """
            ),
            {"aid": artifact_id, "uid": uid},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["plan"] = _loads_json(out.get("plan_json"), {})
    out["validation"] = _loads_json(out.get("validation_json"), {})
    return out


def list_agent_artifacts(session_id: str, user_id: str | None, *, limit: int = 20) -> list[dict[str, Any]]:
    _require_agent_tables()
    uid = normalize_user_id(user_id)
    lim = max(1, min(int(limit), 100))
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_agent_artifacts
                WHERE session_id = :sid AND user_id = :uid
                ORDER BY version DESC, updated_at DESC
                LIMIT :lim
                """
            ),
            {"sid": session_id, "uid": uid, "lim": lim},
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for row in rows:
        d = dict(row)
        d["plan"] = _loads_json(d.get("plan_json"), {})
        d["validation"] = _loads_json(d.get("validation_json"), {})
        out.append(d)
    return out


def get_latest_active_artifact(session_id: str, user_id: str | None) -> dict[str, Any] | None:
    _require_agent_tables()
    uid = normalize_user_id(user_id)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_agent_artifacts
                WHERE session_id = :sid AND user_id = :uid AND status = 'active'
                ORDER BY version DESC, updated_at DESC
                LIMIT 1
                """
            ),
            {"sid": session_id, "uid": uid},
        ).mappings().first()
    if row:
        out = dict(row)
        out["plan"] = _loads_json(out.get("plan_json"), {})
        out["validation"] = _loads_json(out.get("validation_json"), {})
        return out
    artifacts = list_agent_artifacts(session_id, uid, limit=1)
    return artifacts[0] if artifacts else None


def generate_agent_artifact(
    session_id: str,
    *,
    user_id: str | None,
    force_new_version: bool = False,
    use_llm: bool = True,
) -> dict[str, Any]:
    session = get_agent_session(session_id, user_id)
    if not session:
        raise ValueError("session_not_found")

    uid = normalize_user_id(user_id)
    objective = str(session.get("objective") or "")
    strategy_note = session.get("strategy_note")
    risk_profile = session.get("risk_profile")
    region = _normalize_region(str(session.get("region") or "us"))
    conversation = session.get("conversation") if isinstance(session.get("conversation"), list) else []
    profile = analyst_profile_store.get_profile(user_id=uid, region=region)

    candidate: dict[str, Any] | None = None
    if use_llm:
        candidate = _llm_plan(
            objective=objective,
            strategy_note=strategy_note,
            risk_profile=risk_profile,
            region=region,
            conversation=conversation,
        )

    if not candidate:
        deterministic_plan = _build_deterministic_plan(
            objective=objective,
            strategy_note=strategy_note,
            risk_profile=risk_profile,
            region=region,
            conversation=conversation,
        )
        deterministic_plan = _apply_profile_defaults_to_plan(deterministic_plan, profile)
        candidate = {
            "summary": _plan_summary(deterministic_plan),
            "plan": deterministic_plan,
        }
    else:
        candidate["plan"] = _apply_profile_defaults_to_plan(candidate.get("plan") or {}, profile)

    validation = validate_plan(candidate.get("plan"), region_fallback=region)
    normalized_plan = validation.get("normalized_plan") if isinstance(validation.get("normalized_plan"), dict) else {}
    summary = str(candidate.get("summary") or "").strip() or _plan_summary(normalized_plan)
    code_text = _render_code(normalized_plan)

    now_iso = _iso_now()
    active = get_latest_active_artifact(session_id, uid)

    with get_engine().begin() as conn:
        if force_new_version or not active:
            next_version = int((active or {}).get("version") or 0) + 1
            artifact_id = uuid.uuid4().hex
            conn.execute(
                text(
                    """
                    UPDATE analyst_agent_artifacts
                    SET status='archived', updated_at=:updated_at
                    WHERE session_id=:sid AND user_id=:uid AND status='active'
                    """
                ),
                {"sid": session_id, "uid": uid, "updated_at": now_iso},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO analyst_agent_artifacts (
                      artifact_id, session_id, user_id, region, version, status,
                      summary, plan_json, code_text, validation_json,
                      created_at, updated_at
                    )
                    VALUES (
                      :artifact_id, :sid, :uid, :region, :version, 'active',
                      :summary, :plan_json, :code_text, :validation_json,
                      :created_at, :updated_at
                    )
                    """
                ),
                {
                    "artifact_id": artifact_id,
                    "sid": session_id,
                    "uid": uid,
                    "region": region,
                    "version": next_version,
                    "summary": summary,
                    "plan_json": _dumps_json(normalized_plan),
                    "code_text": code_text,
                    "validation_json": _dumps_json(validation),
                    "created_at": now_iso,
                    "updated_at": now_iso,
                },
            )
        else:
            artifact_id = str(active.get("artifact_id"))
            conn.execute(
                text(
                    """
                    UPDATE analyst_agent_artifacts
                    SET region=:region,
                        summary=:summary,
                        plan_json=:plan_json,
                        code_text=:code_text,
                        validation_json=:validation_json,
                        updated_at=:updated_at
                    WHERE artifact_id=:artifact_id AND user_id=:uid
                    """
                ),
                {
                    "artifact_id": artifact_id,
                    "uid": uid,
                    "region": region,
                    "summary": summary,
                    "plan_json": _dumps_json(normalized_plan),
                    "code_text": code_text,
                    "validation_json": _dumps_json(validation),
                    "updated_at": now_iso,
                },
            )

        conn.execute(
            text(
                """
                UPDATE analyst_agent_sessions
                SET latest_artifact_id=:artifact_id,
                    updated_at=:updated_at
                WHERE session_id=:sid AND user_id=:uid
                """
            ),
            {
                "sid": session_id,
                "uid": uid,
                "artifact_id": artifact_id,
                "updated_at": now_iso,
            },
        )

    artifact = get_agent_artifact(artifact_id, uid)
    if not artifact:
        raise RuntimeError("failed to generate artifact")
    return artifact


def _apply_plan_to_screener_config(user_id: str, plan: dict[str, Any]) -> dict[str, Any]:
    region = _normalize_region(plan.get("region"))
    current = get_active_config_db(user_id=user_id, region=region)
    current = dict(current)
    current["region"] = region
    current["mode"] = str(plan.get("mode") or current.get("mode") or MODE_MARKET_LEADERS)
    weights = plan.get("weights") if isinstance(plan.get("weights"), dict) else {}
    for k in ["w_growth", "w_mom", "w_value", "w_quality", "w_risk"]:
        if k in weights:
            try:
                current[k] = float(weights[k])
            except Exception:
                pass
    current["rationale"] = (
        "Analyst-agent plan applied at "
        f"{_iso_now()} | methodology={plan.get('screener_methodology') or 'balanced'}"
    )
    return set_active_config_db(current, user_id=user_id)


def run_agent_artifact(
    session_id: str,
    *,
    user_id: str | None,
    artifact_id: str | None = None,
    region_override: str | None = None,
) -> dict[str, Any]:
    session = get_agent_session(session_id, user_id)
    if not session:
        raise ValueError("session_not_found")

    uid = normalize_user_id(user_id)
    artifact: dict[str, Any] | None = None
    if artifact_id:
        artifact = get_agent_artifact(artifact_id, uid)
    else:
        latest_id = str(session.get("latest_artifact_id") or "").strip()
        if latest_id:
            artifact = get_agent_artifact(latest_id, uid)
        if not artifact:
            artifact = get_latest_active_artifact(session_id, uid)

    if not artifact:
        raise ValueError("artifact_not_found")

    validation = validate_plan(artifact.get("plan"), region_fallback=session.get("region"))
    plan = validation.get("normalized_plan") if isinstance(validation.get("normalized_plan"), dict) else {}
    if not validation.get("valid"):
        raise ValueError(f"invalid_plan:{','.join(validation.get('issues') or [])}")

    try:
        analyst_profile_store.upsert_profile(
            user_id=uid,
            region=plan.get("region"),
            screener_methodology=str(plan.get("screener_methodology") or "balanced"),
            valuation_methodology=str(plan.get("valuation_methodology") or "blended"),
            methodology_visibility=str(plan.get("methodology_visibility") or "standard"),
            risk_profile=str(session.get("risk_profile") or "") or None,
            source="agent_run",
        )
    except Exception:
        # Profile persistence should not block pipeline execution.
        pass

    if region_override:
        plan["region"] = _normalize_region(region_override)

    # Apply dynamic mode/weights into screener config before running stages.
    _apply_plan_to_screener_config(uid, plan)

    steps = [str(s) for s in (plan.get("steps") or [])]
    out_steps: list[dict[str, Any]] = []
    analyst_run_ref: str | None = None

    for step in steps:
        started_at = _iso_now()
        if step == "discovery":
            result = run_discovery_tool(region=plan.get("region"))
        elif step == "screener":
            cfg = get_active_config_db(user_id=uid, region=plan.get("region"))
            cfg = dict(cfg)
            cfg["region"] = plan.get("region")
            df = run_hybrid_screener_configurable(config=cfg, mode=plan.get("mode"), user_id=uid)
            result = {
                "ok": bool(df is not None and not getattr(df, "empty", True)),
                "rows": int(len(df)) if df is not None else 0,
                "mode": plan.get("mode"),
                "region": plan.get("region"),
            }
        elif step == "market_data_sync":
            result = run_market_data_sync_tool(
                region=plan.get("region"),
                limit_symbols=min(int(plan.get("top_n") or 500), 2000),
                batch_size=25,
                lookback_days=252,
                force_refresh=False,
            )
        elif step == "docloader":
            result = run_docloader_tool(
                region=plan.get("region"),
                limit=plan.get("doc_limit"),
                target_run_ts=plan.get("target_run_ts"),
                mode="missing_only",
            )
        elif step == "shared_data_refresh":
            result = run_shared_data_refresh(
                region=plan.get("region"),
                discovery=True,
                docloader=True,
                market_data_sync=True,
                doc_limit=plan.get("doc_limit"),
                target_run_ts=plan.get("target_run_ts"),
                doc_mode="missing_only",
                market_limit_symbols=min(int(plan.get("top_n") or 500), 2000),
                market_batch_size=25,
                market_lookback_days=252,
                market_force_refresh=False,
            )
        elif step == "analyst":
            result = run_shared_core_analyst_tool(
                top_n=int(plan.get("top_n") or 100),
                process_limit=int(plan.get("process_limit") or int(plan.get("top_n") or 100)),
                region=plan.get("region"),
                user_id=uid,
                valuation_methodology=str(plan.get("valuation_methodology") or "blended"),
            )
            analyst_run_ref = str((((result or {}).get("result") or {}).get("run_ts") or "").strip()) or None
        elif step == "industry_analyst":
            result = run_shared_industry_analyst_tool(
                top_n=int(plan.get("top_n") or 500),
                min_symbols_per_industry=max(2, int(plan.get("industry_min_symbols") or 3)),
                region=plan.get("region"),
                user_id=uid,
            )
        elif step == "deep_dive":
            symbols_focus_raw = plan.get("symbols_focus")
            symbols_focus = symbols_focus_raw if isinstance(symbols_focus_raw, list) and symbols_focus_raw else None
            result = run_shared_deep_dive_tool(
                user_id=uid,
                region=plan.get("region"),
                symbols=symbols_focus,
                top_n=min(int(plan.get("top_n") or 100), 30),
                run_ref=analyst_run_ref,
            )
        elif step == "quality_eval":
            result = run_shared_quality_eval_tool(
                user_id=uid,
                region=plan.get("region"),
                sample_size=max(5, min(int(plan.get("ideas_limit") or 25), 200)),
                data_ready_only=True,
            )
        elif step == "ideas":
            result = run_shared_ideas_tool(
                limit=int(plan.get("ideas_limit") or 10),
                region=plan.get("region"),
                user_id=uid,
            )
        elif step == "shared_analyst_refresh":
            result = run_shared_analyst_refresh(
                region=plan.get("region"),
                user_id=uid,
                top_n=int(plan.get("top_n") or 100),
                process_limit=int(plan.get("process_limit") or int(plan.get("top_n") or 100)),
                ideas_limit=int(plan.get("ideas_limit") or 10),
                valuation_methodology=str(plan.get("valuation_methodology") or "blended"),
                run_industry_step=bool(plan.get("run_industry_step", True)),
                industry_top_n=int(plan.get("top_n") or 500),
                industry_min_symbols=max(2, int(plan.get("industry_min_symbols") or 3)),
                run_quality_eval_step=bool(plan.get("run_quality_eval_step")),
                quality_eval_sample_size=max(5, min(int(plan.get("ideas_limit") or 25), 200)),
                quality_eval_data_ready_only=True,
            )
        else:
            raise ValueError(f"unsupported_step:{step}")

        out_steps.append(
            {
                "step": step,
                "started_at": started_at,
                "finished_at": _iso_now(),
                "result": _compact_result(result),
            }
        )

    return {
        "ok": True,
        "session_id": session_id,
        "artifact_id": artifact.get("artifact_id"),
        "version": artifact.get("version"),
        "region": plan.get("region"),
        "plan": plan,
        "steps": out_steps,
        "finished_at": _iso_now(),
    }
