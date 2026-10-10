"""
Copilot Analytical Tools — Registry of computations the AI copilot can invoke.

Each tool:
1. Has a name, description, and parameter schema
2. Calls one or more existing backend engines
3. Returns structured data (not just text) for inline rendering
4. Is invoked by the advisor when the copilot detects relevant user intent

This is the "Bloomberg BQL equivalent in natural language" — the user describes
the analysis, the copilot maps to tools, runs them, and presents results.
"""
from __future__ import annotations

import logging
import math
import os
import time
from typing import Any

from app.engines.expectations import read_pref

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

TOOLS: list[dict[str, Any]] = []

# ---------------------------------------------------------------------------
# Investor workflow stage mapping (7-stage professional process)
# Strategy → Idea Generation → Deep Dive → Risks → Contrarian → Sizing → Finalize
# ---------------------------------------------------------------------------

_TOOL_STAGE: dict[str, str] = {
    "portfolio_summary": "strategy",
    "factor_attribution": "strategy",
    "concentration_analysis": "strategy",
    "natural_language_screen": "idea_generation",
    "get_opportunities": "idea_generation",
    "estimate_momentum": "idea_generation",
    "etf_analysis": "idea_generation",
    "rank_symbols": "idea_generation",
    "sector_lens": "idea_generation",
    "get_la_verdict": "deep_dive",
    "valuation_deep_dive": "deep_dive",
    "peer_comparison": "deep_dive",
    "compare_symbols": "deep_dive",
    "forensic_check": "deep_dive",
    "filing_evidence": "deep_dive",
    "earnings_prediction": "deep_dive",
    "stress_test": "risks",
    "monte_carlo_simulation": "risks",
    "historical_scenario_replay": "risks",
    "position_sizing": "sizing",
    "portfolio_what_if": "sizing",
    "options_deep_dive": "deep_dive",
    "quick_dcf": "deep_dive",
    "whatif_valuation": "deep_dive",
    "compare_my_assumptions": "deep_dive",
    "run_research_plan": "idea_generation",
    "ipo_research": "deep_dive",
    "ipo_calendar": "idea_generation",
    "ipo_verdict": "deep_dive",
    "ipo_prospectus_risks": "deep_dive",
    "ipo_lockup": "risks",
}

_NEXT_STAGE: dict[str, str] = {
    "strategy": "idea_generation",
    "idea_generation": "deep_dive",
    "deep_dive": "risks",
    "risks": "contrarian",
    "contrarian": "sizing",
    "sizing": "finalize",
    "finalize": "strategy",
}

_STAGE_LABEL: dict[str, str] = {
    "strategy": "Strategy",
    "idea_generation": "Idea Generation",
    "deep_dive": "Deep Dive",
    "risks": "Risks",
    "contrarian": "Contrarian",
    "sizing": "Sizing",
    "finalize": "Finalize & Monitor",
}


def _workflow_next_actions(tool_name: str, result: dict) -> list[str]:
    """Derive 2-3 data-driven next-step suggestions based on which
    workflow stage this tool belongs to and what it found."""
    if not isinstance(result, dict):
        return []
    actions: list[str] = []

    # --- STRATEGY → guide to Idea Generation or Risks ---
    if tool_name == "concentration_analysis":
        conc = result.get("concentration", {})
        top = conc.get("top_position", {}) if isinstance(conc, dict) else {}
        w = top.get("weight", 0) or 0
        sym = top.get("symbol", "your top holding")
        if w > 0.20:
            actions.append(f"Stress-test a sharp drop in {sym} — it's {w*100:.0f}% of your portfolio")
        missing = result.get("missing_sectors", [])
        if isinstance(missing, list) and missing:
            actions.append(f"Screen for quality stocks in {missing[0]}")
        if not actions:
            actions.append("Screen for ideas that fit your portfolio's gaps")

    elif tool_name == "portfolio_summary":
        actions.append("Screen for opportunities that improve your weakest factor tilt")
        actions.append("Crash-test your portfolio across historical scenarios")

    elif tool_name == "factor_attribution":
        actions.append("Find stocks that would offset your dominant factor tilt")
        actions.append("Stress-test how your factor exposure holds up in a downturn")

    # --- IDEA GENERATION → guide to Deep Dive ---
    elif tool_name in ("natural_language_screen", "get_opportunities"):
        matches = result.get("matches", result.get("results", result.get("ideas", [])))
        if isinstance(matches, list) and matches:
            top = matches[0]
            sym = top.get("symbol", "the top pick") if isinstance(top, dict) else str(top)
            actions.append(f"Deep dive on {sym} — fundamentals, valuation, and competitive position")
            if len(matches) > 1:
                sym2 = matches[1].get("symbol", "") if isinstance(matches[1], dict) else str(matches[1])
                if sym2:
                    actions.append(f"Compare {sym} vs {sym2} head to head")
        else:
            actions.append("Broaden the screen or try different criteria")

    elif tool_name in ("compare_symbols", "peer_comparison"):
        actions.append("Deep dive on the strongest candidate — does the thesis hold up?")
        actions.append("What's the bear case the market might be pricing in?")

    elif tool_name in ("estimate_momentum", "rank_symbols", "sector_lens"):
        actions.append("Deep dive on the top-ranked name")

    # --- DEEP DIVE → guide to Risks ---
    elif tool_name == "get_la_verdict":
        sym = result.get("symbol", "this stock")
        actions.append(f"Stress-test the bear case assumptions for {sym}")
        actions.append(f"What would need to change for this view on {sym} to flip?")

    elif tool_name == "valuation_deep_dive":
        sym = result.get("symbol", "this stock")
        actions.append(f"Stress-test the downside — what if margins compress or growth slows?")
        actions.append(f"Compare {sym}'s valuation to its closest peers")

    elif tool_name == "whatif_valuation":
        sym = result.get("symbol", "this stock")
        actions.append(f"Fine-tune the {sym} assumptions in the valuation panel")
        actions.append("What if the opposite happens instead?")

    elif tool_name == "compare_my_assumptions":
        sym = result.get("symbol", "this stock")
        if result.get("matches"):
            actions.append(f"Stress-test the {sym} downside from here")
        else:
            actions.append(f"Open the {sym} valuation panel with your assumptions applied")
            actions.append("Export an updated memo with these numbers")

    elif tool_name == "run_research_plan":
        alloc = result.get("allocation") or []
        if alloc:
            top = alloc[0].get("symbol", "the top pick")
            actions.append(f"Deep dive on {top} — does the thesis hold up?")
            actions.append(f"Show me the bear case for {top}")
            actions.append("Re-run with a different amount or split")
        else:
            actions.append("Try a broader screen")

    elif tool_name == "forensic_check":
        flags = result.get("red_flags", result.get("flags", []))
        if isinstance(flags, list) and flags:
            actions.append("Compare this stock's quality metrics to peers")
            actions.append("Is the market already pricing in these quality concerns?")
        else:
            actions.append("Quality looks clean — now stress-test the downside scenarios")

    elif tool_name == "filing_evidence":
        actions.append("Stress-test the risks flagged in the filings")

    elif tool_name == "earnings_prediction":
        actions.append("Stress-test how the stock reacts if earnings miss")

    # --- RISKS → guide to Contrarian ---
    elif tool_name == "stress_test":
        impacts = result.get("position_impacts", [])
        if isinstance(impacts, list) and impacts:
            worst = impacts[0]
            sym = worst.get("symbol", "your most exposed position") if isinstance(worst, dict) else "your most exposed position"
            actions.append(f"What's the bear case for {sym}? Play devil's advocate")
        actions.append("What's the other side of this trade — what am I missing?")

    elif tool_name == "monte_carlo_simulation":
        actions.append("What would adding bonds or defensive assets change?")
        actions.append("How did a similar portfolio actually perform in past crises?")

    elif tool_name == "historical_scenario_replay":
        actions.append("What's the contrarian case — what could go right in the bear scenario?")
        actions.append("Size a defensive position based on this downside")

    # --- SIZING → guide to Finalize ---
    elif tool_name == "portfolio_what_if":
        actions.append("Stress-test the adjusted portfolio against past crashes")
        actions.append("Ready for the bottom line — summarize and set watch triggers")

    elif tool_name == "position_sizing":
        actions.append("What-if: see how this sizing changes your portfolio")
        actions.append("Stress-test the position at this size")

    elif tool_name == "ipo_research":
        symbol = result.get("symbol", "")
        if result.get("research"):
            actions.append(f"What are the lockup risks for {symbol}?")
            actions.append(f"How does {symbol}'s valuation compare to peers?")
        elif result.get("calendar"):
            actions.append(f"When should I expect {symbol} to price?")
        else:
            actions.append("What IPOs are coming up this month?")
        actions.append("Show me the full IPO calendar")

    if not actions:
        actions.append("What else should I be paying attention to?")

    return actions[:3]


def _apply_workflow_metadata(tool_name: str, result: Any) -> Any:
    """Attach workflow stage and next-action suggestions to a tool result."""
    if not isinstance(result, dict):
        return result
    if tool_name == "propose_review_action":
        return result
    result["workflow_stage"] = _TOOL_STAGE.get(tool_name)
    # The conversation owns the recommendation. Tool cards may offer one
    # directly related continuation, never a competing menu of actions.
    result["next_actions"] = _workflow_next_actions(tool_name, result)[:1]
    return result


def _register(name: str, description: str, parameters: dict, handler):
    """Register an analytical tool."""
    TOOLS.append({
        "name": name,
        "description": description,
        "parameters": parameters,
        "handler": handler,
    })


# The Expectations-Engine interrogation tools are SHIP-DARK: they must NOT be
# advertised or described to the chat agent unless the XE flags are on, otherwise
# the chat surface changes with the flags off (the agent could select an
# explain_* tool on a legacy symbol and answer "no engine read" instead of the
# LA-grounded answer). _xe_tools_enabled() is defined later in this module and
# resolved at call time — these accessors run per-request, not at import.
_XE_GATED_TOOL_NAMES = frozenset({
    "explain_priced_in", "explain_fair_value_distribution",
    "explain_driver_posterior", "explain_return_decomposition",
    "explain_scenario_drivers",
})


def get_tool_descriptions() -> list[dict[str, str]]:
    """Return tool descriptions for the LLM system prompt."""
    hide = frozenset() if _xe_tools_enabled() else _XE_GATED_TOOL_NAMES
    return [{"name": t["name"], "description": t["description"]}
            for t in TOOLS if t["name"] not in hide]


def get_anthropic_tool_definitions() -> list[dict]:
    """Return tools in Anthropic API format for native tool_use."""
    hide = frozenset() if _xe_tools_enabled() else _XE_GATED_TOOL_NAMES
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["parameters"],
        }
        for t in TOOLS if t["name"] not in hide
    ]


def run_tool(name: str, params: dict, user_id: str | None = None) -> dict:
    """Execute a tool by name with given parameters."""
    # Ship-dark defense: the XE interrogation tools are inert when the flags are
    # off, even on a direct /tools/execute call (they're already hidden from the
    # chat agent by get_anthropic_tool_definitions).
    if name in _XE_GATED_TOOL_NAMES and not _xe_tools_enabled():
        return {"ok": False, "tool": name, "error": "unknown tool"}
    for t in TOOLS:
        if t["name"] == name:
            try:
                result = t["handler"](params, user_id=user_id)
                result = _apply_workflow_metadata(name, result)
                return {"ok": True, "tool": name, "result": result}
            except Exception as e:
                log.exception("copilot tool %s failed: %s", name, e)
                return {"ok": False, "tool": name, "error": str(e)}
    return {"ok": False, "tool": name, "error": f"Unknown tool: {name}"}


# ---------------------------------------------------------------------------
# Phase 7.51b — per-symbol coverage gate for deep-research tools.
# ---------------------------------------------------------------------------
#
# Forensic, peer-comparison, and valuation-deep-dive tools drill into
# data that's part of the "deep analysis" bundle. Under the Phase 7.51
# Option A pricing model, these tools are FREE on symbols the user has
# already paid to analyze (within the 30-day coverage window) and require
# a $5 unlock on uncovered symbols.
#
# When uncovered, the helper returns a structured `unlock_required`
# response. The chat agent surfaces this as plain English (e.g.
# "I tried to look at MSFT — you'd need to spend $5 to unlock it for
# 30 days. Want me to go ahead?") and the frontend chat UI can also
# render an inline button if it's wired to the unlock_required type.

def _symbol_coverage_gate(tool_name: str, symbol: str, user_id: str | None) -> dict | None:
    """Return None when the tool may run free; return a structured
    `unlock_required` response when the user must pay to unlock the
    symbol's bundle first.

    Skips the check when:
      - user_id is missing (legacy/internal call paths)
      - WALLET_ENFORCEMENT_ENABLED is off (kill switch for the whole
        wallet system; treat as "everything free")
      - **The user is on Pro tier (or higher)**. Pro is unlimited
        per the pricing page and CLAUDE.md ("Unlimited (full depth)").
        Without this check, the chat path was paywalling Pro users
        on tools they could already access for free via the symbol
        page — a bug reported 2026-05-18.
    """
    import os
    if not user_id:
        return None
    if os.getenv("WALLET_ENFORCEMENT_ENABLED", "1").lower() in {"0", "false", "no"}:
        return None

    # Pro+ → never gate. Same tier check used by `require_plan("pro")`
    # in the REST routes (`/forensic`, `/insider`, `/comps`, etc.) so
    # the chat path now matches the per-symbol REST path.
    try:
        from .billing import is_plan_at_least
        if is_plan_at_least(user_id, "pro"):
            return None
    except Exception:
        # If billing lookup itself fails, fall through to the wallet
        # check rather than locking the user out — better to bill once
        # in error than to falsely upgrade them.
        pass

    try:
        from .wallet import is_symbol_covered, ANALYSIS_COST_CENTS
    except Exception:
        return None
    try:
        if is_symbol_covered(user_id, symbol):
            return None
    except Exception:
        return None

    cost_dollars = ANALYSIS_COST_CENTS / 100
    return {
        "type": "unlock_required",
        "tool": tool_name,
        "symbol": symbol,
        "cost_cents": ANALYSIS_COST_CENTS,
        "user_message": (
            f"To run {tool_name.replace('_', ' ')} on {symbol} I need to "
            f"unlock the symbol — that's a one-time ${cost_dollars:.0f} that "
            "covers all deep-research tools (forensic, peer comparison, "
            "valuation, re-analysis) on this symbol for 30 days. Confirm?"
        ),
    }


# ---------------------------------------------------------------------------
# Tool: concentration_analysis
# ---------------------------------------------------------------------------

def _concentration_analysis(params: dict, user_id: str | None = None) -> dict:
    """Compute portfolio concentration with correlation awareness."""
    from .portfolio_xray import compute_portfolio_xray
    from .risk_analytics import compute_portfolio_risk

    uid = user_id or "default"
    xray = compute_portfolio_xray(uid)
    x = xray.get("xray", {})

    result: dict[str, Any] = {
        "type": "concentration_analysis",
        "concentration": _prepare_concentration_for_llm(x.get("concentration", {})),
        "sector_weights": x.get("sector_weights", []),
        "missing_sectors": x.get("missing_sectors", []),
        # Tell the LLM that S&P 500 deltas in `sector_details` are
        # reference data, not a target. Without this, the model
        # defaults to recommending sector additions that fill the
        # gap vs S&P weights — index-matching by default.
        "sector_benchmark_meta": x.get("sector_benchmark_meta"),
        "risk_flags": x.get("risk_flags", []),
    }

    # Add correlation data if available
    try:
        risk = compute_portfolio_risk(uid)
        if risk.get("available"):
            result["diversification_ratio"] = risk.get("diversification_ratio")
            result["max_correlated_pair"] = risk.get("max_correlated_pair")
            result["portfolio_var_95"] = risk.get("portfolio_var_95")
            result["portfolio_cvar_95"] = risk.get("portfolio_cvar_95")
            result["effective_positions"] = risk.get("effective_positions")
    except Exception:
        pass

    return result


_register(
    name="concentration_analysis",
    description="Analyze portfolio concentration risk including HHI, sector weights, correlation-adjusted diversification, and effective number of independent bets. Use when user asks about concentration, diversification, or 'how spread out am I'.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=_concentration_analysis,
)


# ---------------------------------------------------------------------------
# Tool: peer_comparison
# ---------------------------------------------------------------------------

def _peer_comparison(params: dict, user_id: str | None = None) -> dict:
    """Build a peer comparison table for a stock."""
    symbol = params.get("symbol", "").upper()
    if not symbol:
        return {"error": "symbol required"}

    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {
            "type": "peer_comparison", "symbol": symbol, "is_etf": True,
            "message": f"{symbol} is an ETF — use etf_analysis tool instead for holdings, expenses, performance, and quality metrics.",
        }

    # Phase 7.51b — Option A bundle: tool-level access requires symbol
    # coverage. Users who haven't paid for a deep analysis on this symbol
    # in the last 30 days can't run drill-down tools on it. Returns a
    # structured `unlock_required` error the chat agent surfaces to the
    # user as: "I tried to compare {sym} to peers, but you'll need to
    # spend $5 to unlock {sym} for 30 days. Want me to do that?"
    gate = _symbol_coverage_gate("peer_comparison", symbol, user_id)
    if gate is not None:
        return gate

    from .comps_engine import fetch_comps
    from ..db import get_engine
    from sqlalchemy import text

    # Get comps (latest persisted comps row for this symbol).
    comps = fetch_comps(symbol)

    # Get consensus data for the symbol and peers
    eng = get_engine()
    peers = [symbol]
    if comps and comps.get("peer_symbols"):
        peers.extend([str(p) for p in comps["peer_symbols"] if p])

    with eng.connect() as conn:
        rows = conn.execute(
            text("SELECT symbol, eps_est_mean, rev_est_mean, period_end FROM consensus_estimates WHERE symbol = ANY(:syms) ORDER BY period_end ASC"),
            {"syms": peers[:10]}
        ).fetchall()

    estimates = {}
    for r in rows:
        sym = r[0]
        if sym not in estimates:
            estimates[sym] = {"eps_fwd": r[1], "rev_fwd": r[2]}

    return {
        "type": "peer_comparison",
        "symbol": symbol,
        "comps": comps,
        "forward_estimates": estimates,
    }


_register(
    name="peer_comparison",
    description="Build a peer comparison table for a stock — multiples, growth, margins, quality scores vs sector peers. Use when user asks to 'compare X to peers', 'how does X stack up', or 'comp table for X'.",
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Stock ticker"}},
        "required": ["symbol"],
    },
    handler=_peer_comparison,
)


# ---------------------------------------------------------------------------
# Tool: forensic_check
# ---------------------------------------------------------------------------

def _forensic_check(params: dict, user_id: str | None = None) -> dict:
    """Run forensic accounting quality checks on a stock."""
    symbol = params.get("symbol", "").upper()
    if not symbol:
        return {"error": "symbol required"}

    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {
            "type": "forensic_check", "symbol": symbol, "is_etf": True,
            "message": f"{symbol} is an ETF — use etf_analysis tool instead for holdings, expenses, performance, and quality metrics.",
        }

    # Phase 7.51b — see comment in _peer_comparison.
    gate = _symbol_coverage_gate("forensic_check", symbol, user_id)
    if gate is not None:
        return gate

    from .forensic_signals import fetch_forensic_signals

    signals = fetch_forensic_signals(symbol)
    return {
        "type": "forensic_check",
        "symbol": symbol,
        "signals": signals,
    }


_register(
    name="forensic_check",
    description="Run forensic accounting quality checks — Beneish M-score (earnings manipulation), Piotroski F-score (financial strength), accruals quality, cash conversion, receivables trends. Use when user asks about accounting quality, red flags, or 'anything sketchy about X'.",
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Stock ticker"}},
        "required": ["symbol"],
    },
    handler=_forensic_check,
)


# ---------------------------------------------------------------------------
# Tool: factor_attribution
# ---------------------------------------------------------------------------

def _factor_attribution(params: dict, user_id: str | None = None) -> dict:
    """Compute portfolio factor exposure and attribution.

    Phase 7.24/Bug 4 — there are two distinct "portfolio beta" numbers:

      1. `market_factor_loading` = weighted average of per-symbol CAPM betas.
         This is what `factor_exposure.run_factor_exposure` computes as the
         `beta` field. It's a factor-tilt decomposition view — "how much of
         my portfolio's market sensitivity comes from each holding". It can
         diverge from (2) when the portfolio has correlated holdings,
         because it ignores cross-position covariance.

      2. `nav_capm_beta` = OLS regression of the portfolio's daily NAV
         returns against SPY's daily returns. This is the number the
         Portfolio Health card shows (via `portfolio_performance.py`) and
         the industry-standard "CAPM beta" retail investors recognize.

    Previously the tool returned only (1) and labeled it "beta", which
    contradicted the Portfolio Health card. Now we return both with
    unambiguous keys so the advisor LLM can cite either one without
    the two numbers appearing to contradict each other.
    """
    uid = user_id or "default"

    from .factor_exposure import run_factor_exposure, fetch_factor_exposure
    from .portfolio_performance import compute_portfolio_performance
    from ..core.config import settings
    from ..db import get_engine
    from sqlalchemy import text as _text

    # Phase 7.24/Bug 4 hotfix — resolve the user's actual account_id. Demo
    # users live under `DEMO-<uid8>`; CSV-uploaded users often have their
    # own label. Hardcoding settings.DEFAULT_ACCOUNT_ID ("primary") meant
    # `fetch_factor_exposure` and `run_factor_exposure` were reading
    # whatever rows happened to be stored under "primary" — in the worst
    # case, another user's data. For demo we'd silently serve stale
    # cross-user results. Reproduces the "0.30× beta" contradiction users
    # keep reporting: the 0.30 is not from their portfolio at all.
    def _resolve_acct() -> str:
        # Prefer the user's own account; fall back to shared/sample positions
        # stored under user_id IS NULL (demo + CSV-sample). compute_portfolio_xray
        # matches `(user_id = :uid OR user_id IS NULL)`, so WITHOUT this fallback
        # the factor tool resolved an empty/default account while x-ray (which
        # feeds the diagnostic's concentration/sectors) saw the real holdings —
        # leaving factor_tilts blank and the LLM inferring loadings from sector
        # weights (often wrong). Match the x-ray scoping so factor sees the SAME
        # positions.
        try:
            eng = get_engine()
            with eng.connect() as conn:
                for clause in ("user_id = :uid", "user_id IS NULL"):
                    row = conn.execute(_text(
                        f"SELECT account_id FROM portfolio_positions "
                        f"WHERE {clause} AND COALESCE(qty, 0) <> 0 "
                        f"AND account_id IS NOT NULL LIMIT 1"
                    ), {"uid": uid}).fetchone()
                    if row and row[0]:
                        return str(row[0])
        except Exception:
            pass
        return settings.DEFAULT_ACCOUNT_ID
    acct_id = _resolve_acct()

    def _nav_beta() -> float | None:
        """Phase 7.24/Bug 4 hotfix #3 — bust the TTL cache before computing.
        Worker processes kept returning cached None results for this user
        (the cache was poisoned by a pre-fix call where the wrong
        account_id produced zero positions). TTL is 120s but the user was
        hitting this repeatedly within that window. Invalidate before
        each factor-attribution tool call so stale None never leaks,
        and the newly-computed correct NAV beta is what reconcile_beta
        sees."""
        try:
            from .portfolio_performance import invalidate_perf_cache
            invalidate_perf_cache(uid)
        except Exception:
            pass
        try:
            perf = compute_portfolio_performance(
                account_id=None,
                user_id=uid,
                window="year",
                include_summary=False,
            )
            m = (perf or {}).get("metrics") or {}
            b = m.get("beta")
            return float(b) if b is not None else None
        except Exception as _e:
            log.warning("factor_attribution: nav beta compute failed: %s", _e)
            return None

    def _factor_loading_beta(factor_json: dict) -> float | None:
        try:
            v = factor_json.get("beta") if isinstance(factor_json, dict) else None
            return float(v) if v is not None else None
        except Exception:
            return None

    def _reconcile_beta(factor_json: dict, tilts_json: dict, nav_beta: float | None) -> tuple[dict, dict, float | None]:
        """Phase 7.24/Bug 4 follow-up — rewrite factor_json.beta and
        tilts_json.beta.portfolio to the NAV CAPM beta. Hotfix #3: when
        `nav_beta` is None (NAV compute failed for real reasons — brand-new
        user, sparse price history), STRIP the beta fields entirely rather
        than leaking the weighted factor loading under a 'beta' label. The
        tool's beta_methodology_note tells the LLM what market_factor_loading
        means; with beta stripped, the narrative degrades to 'factor
        loading' language rather than contradicting the Health card."""
        fj = dict(factor_json) if isinstance(factor_json, dict) else {}
        tj = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (tilts_json or {}).items()}
        loading = _factor_loading_beta(fj)
        if nav_beta is not None:
            fj["beta"] = round(nav_beta, 4)
            # tilts_json.beta is a dict {portfolio, benchmark, tilt, label}
            # — update portfolio + tilt, keep benchmark, recompute label.
            beta_entry = tj.get("beta") if isinstance(tj.get("beta"), dict) else {"benchmark": 1.0}
            beta_entry = dict(beta_entry)
            beta_entry["portfolio"] = round(nav_beta, 4)
            bench = float(beta_entry.get("benchmark", 1.0) or 1.0)
            tilt = round(nav_beta - bench, 4)
            beta_entry["tilt"] = tilt
            abs_tilt = abs(tilt)
            if abs_tilt < 0.2:
                beta_entry["label"] = "neutral"
            elif abs_tilt < 0.5:
                beta_entry["label"] = "mild_overweight" if tilt > 0 else "mild_underweight"
            else:
                beta_entry["label"] = "significant_overweight" if tilt > 0 else "significant_underweight"
            tj["beta"] = beta_entry
        else:
            # No NAV beta — remove the misleading 'beta' entries so the LLM
            # can't read the weighted loading under that label.
            fj.pop("beta", None)
            tj.pop("beta", None)
        return fj, tj, loading

    base_resp = {
        "type": "factor_attribution",
        "beta_methodology_note": (
            "The `beta` value in factor_json / tilts_json / nav_capm_beta is the "
            "industry-standard CAPM beta: OLS regression of portfolio NAV returns "
            "against SPY (same number as the Portfolio Health card). "
            "`market_factor_loading` is a separate diagnostic — the weighted "
            "average of per-symbol CAPM betas, useful only when explaining which "
            "holdings drive the market-factor tilt. NEVER describe "
            "market_factor_loading as the portfolio's beta."
        ),
    }

    nav_beta = _nav_beta()

    # Try cached first
    try:
        existing = fetch_factor_exposure(acct_id)
        if existing and existing.get("tilts_json"):
            fj0 = existing.get("factor_json", {}) or {}
            tj0 = existing.get("tilts_json", {}) or {}
            fj, tj, loading = _reconcile_beta(fj0, tj0, nav_beta)
            return {
                **base_resp,
                "ok": True,
                "tilts_json": tj,
                "factor_json": fj,
                "market_factor_loading": loading,
                "nav_capm_beta": nav_beta,
                "active_risk": existing.get("active_risk"),
                "top_contributors_json": existing.get("top_contributors_json", []),
            }
    except Exception:
        pass

    # Compute fresh
    try:
        result = run_factor_exposure(account_id=acct_id, user_id=uid)
        if result and result.get("ok") and not result.get("skipped"):
            fj0 = result.get("factor_json", {}) or {}
            tj0 = result.get("tilts_json", {}) or {}
            fj, tj, loading = _reconcile_beta(fj0, tj0, nav_beta)
            return {
                **base_resp,
                "ok": True,
                "tilts_json": tj,
                "factor_json": fj,
                "market_factor_loading": loading,
                "nav_capm_beta": nav_beta,
                "active_risk": result.get("active_risk"),
                "top_contributors_json": result.get("top_contributors_json", []),
            }
    except Exception as e:
        log.warning("factor_attribution compute failed: %s", e)

    return {"type": "factor_attribution", "ok": False, "error": "Could not compute factor exposure"}


_register(
    name="factor_attribution",
    description=(
        "Decompose portfolio into factor exposures (market loading, growth, "
        "value, momentum, quality). Returns TWO beta numbers: "
        "`nav_capm_beta` (portfolio NAV regressed against SPY — same as the "
        "Portfolio Health card) and `market_factor_loading` (weighted avg of "
        "per-symbol betas — factor-decomposition view). When the user asks "
        "about 'my portfolio beta', cite `nav_capm_beta`. Use "
        "`market_factor_loading` only for factor-attribution context."
    ),
    parameters={"type": "object", "properties": {}, "required": []},
    handler=_factor_attribution,
)


# ---------------------------------------------------------------------------
# Tool: stress_test
# ---------------------------------------------------------------------------

def _stress_test(params: dict, user_id: str | None = None) -> dict:
    """Stress test portfolio against a historical or hypothetical scenario."""
    uid = user_id or "default"
    scenario = params.get("scenario", "market_crash")

    # Fetch holdings at current market value + compute realized betas.
    from ..db import get_engine
    from sqlalchemy import bindparam as _bindparam
    from sqlalchemy import text as _text
    eng = get_engine()
    with eng.connect() as conn:
        from .portfolio_holdings import current_holdings_by_symbol
        rows = current_holdings_by_symbol(conn, uid, region="us", include_null_user=True)
        symbols = [r["symbol"] for r in rows if r.get("symbol")]
        screen: dict[str, dict] = {}
        if symbols:
            try:
                stmt = _text("""
                    SELECT s.symbol, s.sector, s.vol_1y
                    FROM screen_results s
                    WHERE s.symbol IN :symbols
                      AND s.run_ts = (
                        SELECT MAX(run_ts)
                        FROM screen_results
                        WHERE symbol = s.symbol AND score_total IS NOT NULL
                      )
                """).bindparams(_bindparam("symbols", expanding=True))
                screen = {
                    str(r[0]).upper(): {"sector": r[1], "vol_1y": r[2]}
                    for r in conn.execute(stmt, {"symbols": symbols}).fetchall()
                    if r[0]
                }
            except Exception as e:
                log.warning("stress_test: screen enrichment failed: %s", e)
                conn.rollback()

        # Compute realized betas from market returns regression
        try:
            from .risk_analytics import compute_betas_for_symbols
            betas = compute_betas_for_symbols(conn, symbols)
        except Exception as beta_err:
            log.warning("stress_test: beta computation failed, using fallback: %s", beta_err)
            betas = {}

        holdings = []
        for r in rows:
            sym = r.get("symbol")
            meta = screen.get(sym or "") or {}
            vol = float(meta.get("vol_1y")) if meta.get("vol_1y") else 0.25
            # Use realized beta if available, else Blume-adjusted fallback
            beta = betas.get(sym)
            if beta is None or beta == 1.0:
                beta = min(vol / 0.18, 3.0) if vol else 1.0  # crude fallback
            mkt_val = float(r.get("mkt_value") or 0)
            holdings.append({
                "symbol": sym,
                "mkt_value": mkt_val,
                "sector": meta.get("sector") or "",
                "beta": min(max(beta, 0.0), 4.0),  # clamp to [0, 4]
            })
    total_value = sum(h.get("mkt_value", 0) for h in holdings)

    # Define scenario shocks.
    #
    # Phase 7.55-A3 — `crisis_beta_blend` parameter pulls per-position
    # betas toward 1.0 inside the stress aggregation. In a real crash
    # cross-asset correlations spike (ρ → 1) and even low-β names sell
    # off ~with the market. Without this, a portfolio of β=0.5 defensives
    # would model out at -15% in a -30% market — empirically too kind.
    # blend=0.0 keeps prior behavior; blend=1.0 forces all positions to
    # β=1.0 (full crisis collapse). Per-scenario defaults are calibrated
    # against historical drawdown profiles and can be tuned downstream.
    # Phase 7.55-B3: each scenario carries `implied_factor_moves` so
    # the factor attribution engine can decompose per-position loss
    # across (market, rates, credit). rates_bp = Δ(10y yield) in bp;
    # credit_bp = Δ(HY-IG spread) in bp. Calibrated against historical
    # episodes most representative of each scenario.
    # Phase 7.55-D2: `usd_strength_bp` adds an FX overlay for
    # international equity ETFs. Positive = USD rallies (typical in
    # safe-haven scenarios), reducing USD value of foreign holdings.
    scenarios = {
        "market_crash": {
            "label": "Market crash (-30%)",
            "market_shock": -0.30,
            "crisis_beta_blend": 0.7,
            "implied_factor_moves": {
                "rates_bp": -50.0,
                "credit_bp": 250.0,
                "usd_strength_bp": 400.0,  # USD rallies in flight to safety
            },
        },
        "rate_spike": {
            "label": "Rate spike (+200bp)",
            "market_shock": -0.15,
            "crisis_beta_blend": 0.3,
            "implied_factor_moves": {
                "rates_bp": 200.0,
                "credit_bp": 50.0,
                "usd_strength_bp": 250.0,  # rate-driven USD strength
            },
        },
        "tech_crash": {
            "label": "Tech sector crash (-40%)",
            "market_shock": -0.20,
            "sector_multiplier": {"Technology": 2.0},
            "crisis_beta_blend": 0.4,
            "implied_factor_moves": {
                "rates_bp": 0.0,
                "credit_bp": 75.0,
                "usd_strength_bp": 100.0,
            },
        },
        "recession": {
            "label": "Recession (-25%)",
            "market_shock": -0.25,
            "crisis_beta_blend": 0.5,
            "implied_factor_moves": {
                "rates_bp": -100.0,
                "credit_bp": 200.0,
                "usd_strength_bp": 300.0,  # safe-haven USD bid
            },
        },
        # Phase 7.41 — research-driven scenario: apply each holding's
        # ACTUAL bear-case return from analyst_research (simulate bear-case
        # catalysts materializing across the portfolio simultaneously).
        # This is qualitatively different from a market-beta shock:
        # idiosyncratic bear cases are symbol-specific (Cybercab delay,
        # Stelara LOE, regulatory decision, etc.), not a broad market
        # move. Falls back to -25% × beta when research is missing.
        # crisis_beta_blend and implied_factor_moves apply only to the
        # fallback path.
        "bear_case_realized": {
            "label": "Research bear-case realized",
            "market_shock": -0.25,
            "research_driven": True,
            "crisis_beta_blend": 0.5,
            "implied_factor_moves": {
                "rates_bp": 0.0,
                "credit_bp": 100.0,
                "usd_strength_bp": 150.0,
            },
        },
    }

    # Support "all" scenario — runs all 5 and returns combined results.
    if scenario == "all":
        all_results = {}
        for key, sc_data in scenarios.items():
            single_result = _stress_test({"scenario": key}, user_id=user_id)
            all_results[key] = single_result
        return {
            "type": "stress_test",
            "scenario": "All scenarios",
            "scenarios": all_results,
            "total_value": total_value,
        }

    sc = scenarios.get(scenario, scenarios["market_crash"])
    market_shock = sc["market_shock"]
    sector_mult = sc.get("sector_multiplier", {})
    research_driven = bool(sc.get("research_driven"))
    # Phase 7.55-A3: blend per-position beta toward 1.0 inside the stress
    # aggregation so cross-asset correlation collapse during real crises
    # is reflected. 0.0 = legacy behavior; 1.0 = all positions snap to β=1.
    crisis_beta_blend = float(sc.get("crisis_beta_blend") or 0.0)
    # Phase 7.55-B3: implied factor moves drive rates + credit attribution.
    factor_moves = sc.get("implied_factor_moves") or {}
    rates_bp = float(factor_moves.get("rates_bp") or 0.0)
    credit_bp = float(factor_moves.get("credit_bp") or 0.0)
    # Phase 7.55-D2: USD-strength move drives FX overlay for intl equity.
    usd_strength_bp = float(factor_moves.get("usd_strength_bp") or 0.0)

    # Phase 7.55-B3: batch-load rates + credit betas. Falls back to all
    # zeros (legacy single-shock model) if the factor reference series
    # (^TNX, HYG, LQD) aren't yet ingested in market_price_daily.
    factor_betas: dict[str, dict[str, float]] = {}
    # Phase 7.55-D1: per-holding asset-class lookup. Bonds get a
    # duration-driven shock; equities stay on the legacy beta path.
    asset_classes: dict[str, str] = {}
    try:
        from .factor_attribution import compute_factor_betas_batch
        from ..data.asset_class import classify_symbol
        from ..db import get_engine as _get_engine
        with _get_engine().connect() as _fa_conn:
            held_syms = [
                str(h.get("symbol") or "").upper()
                for h in holdings if h.get("symbol")
            ]
            factor_betas = compute_factor_betas_batch(_fa_conn, held_syms)
            for sym in held_syms:
                asset_classes[sym] = classify_symbol(sym, conn=_fa_conn)
    except Exception as fa_err:
        log.debug("stress_test: factor beta load failed (non-blocking): %s", fa_err)
        factor_betas = {}
        asset_classes = {}

    # Phase 7.41 — batch-load research signals once per stress run.
    # Used for two purposes:
    #   (1) bear_case_realized — use each holding's bear_return directly
    #   (2) other scenarios — amplify shocks on holdings with HIGH-severity
    #       caveats, LOW conviction, or already-wide bear_return. A
    #       holding the researcher flagged as risky deserves a bigger
    #       shock even in a generic market stress.
    try:
        from .portfolio_research_signals import fetch_research_signals, research_stress_amplifier
        research_sigs = fetch_research_signals([h.get("symbol") for h in holdings])
    except Exception as rs_err:
        log.warning("stress_test: research signal load failed (non-blocking): %s", rs_err)
        research_sigs = {}

        def research_stress_amplifier(_):  # type: ignore[no-redef]
            return 1.0

    position_impacts = []
    total_loss = 0.0
    research_coverage_count = 0
    for h in holdings:
        beta = h.get("beta", 1.0) or 1.0
        sector = h.get("sector", "")
        mult = sector_mult.get(sector, 1.0)
        sym = h.get("symbol") or ""
        sig = research_sigs.get(str(sym).upper())

        # Research amplifier (adverse scenarios only — never amplifies a
        # rally). Default 1.0 when research is missing.
        amp = research_stress_amplifier(sig) if sig else 1.0

        sym_class = asset_classes.get(str(sym or "").upper(), "equity")
        if research_driven and sig and sig.has_research and sig.bear_return is not None:
            # Use each holding's own bear return directly. This is the
            # symbol-specific "bear catalyst materializes" shock rather
            # than a generic market-beta shock.
            shock = max(-1.0, sig.bear_return)
            research_coverage_count += 1
        elif sym_class in ("bond_treasury", "bond_ig", "bond_hy"):
            # Phase 7.55-D1: bond ETFs get a duration-driven shock
            # rather than the equity beta × market_shock model. Pure
            # rates duration for Treasury; rates + credit duration
            # for IG/HY corp. Driver note will explain.
            try:
                from ..data.asset_class import bond_shock
                shock = max(-1.0, bond_shock(sym, rates_bp=rates_bp, credit_bp=credit_bp))
            except Exception:
                # Defensive fallback to legacy path on any failure.
                effective_beta = beta * (1.0 - crisis_beta_blend) + 1.0 * crisis_beta_blend
                shock = max(-1.0, market_shock * effective_beta * mult * amp)
        elif sym_class == "cash":
            # Cash equivalents: ~no stress impact (BIL, SHV, etc.).
            shock = 0.0
        elif sym_class == "intl_equity":
            # Phase 7.55-D2: international equity ETFs get an FX
            # overlay on top of the standard equity stress. USD
            # rallying in safe-haven scenarios reduces the USD value
            # of foreign holdings independent of local equity moves.
            try:
                from ..data.asset_class import fx_shock
                effective_beta = beta * (1.0 - crisis_beta_blend) + 1.0 * crisis_beta_blend
                equity_part = market_shock * effective_beta * mult * amp
                fx_part = fx_shock(sym, usd_strength_bp=usd_strength_bp)
                shock = max(-1.0, equity_part + fx_part)
            except Exception:
                effective_beta = beta * (1.0 - crisis_beta_blend) + 1.0 * crisis_beta_blend
                shock = max(-1.0, market_shock * effective_beta * mult * amp)
        else:
            # Phase 7.55-A3: equity path. In stress, betas regress
            # toward 1.0 as cross-asset correlations collapse.
            effective_beta = beta * (1.0 - crisis_beta_blend) + 1.0 * crisis_beta_blend
            shock = max(-1.0, market_shock * effective_beta * mult * amp)
        value = h.get("mkt_value", 0)
        loss = value * shock
        total_loss += loss

        # Driver note for interpretation
        driver = ""
        if sym_class in ("bond_treasury", "bond_ig", "bond_hy"):
            try:
                from ..data.asset_class import RATES_DURATION, CREDIT_DURATION
                rd = RATES_DURATION.get(str(sym or "").upper(), 5.0)
                cd = CREDIT_DURATION.get(str(sym or "").upper(), 0.5)
                if sym_class == "bond_treasury":
                    driver = f"Treasury bond, duration {rd:.1f}y; rates move {rates_bp:+.0f}bp"
                else:
                    driver = (
                        f"Corporate bond, rates dur {rd:.1f}y + credit dur {cd:.1f}y; "
                        f"rates {rates_bp:+.0f}bp, spread {credit_bp:+.0f}bp"
                    )
            except Exception:
                driver = "Bond ETF — duration-driven shock"
        elif sym_class == "cash":
            driver = "Cash equivalent — minimal stress impact"
        elif sym_class == "intl_equity" and abs(usd_strength_bp) > 0.1:
            try:
                from ..data.asset_class import INTL_FX_BETA
                fx_b = INTL_FX_BETA.get(str(sym or "").upper(), 0.80)
                driver = (
                    f"International equity, β_FX={fx_b:.2f}; "
                    f"USD {usd_strength_bp:+.0f}bp adds "
                    f"{-fx_b * usd_strength_bp / 100:+.1f}% FX drag"
                )
            except Exception:
                driver = "International equity — FX overlay applied"
        elif research_driven and sig and sig.has_research and sig.bear_return is not None:
            if sig.bear_catalyst:
                driver = f"Bear catalyst: {sig.bear_catalyst[:120]}"
            else:
                driver = f"Research bear case: {shock * 100:.0f}% return"
        elif amp > 1.15 and sig and sig.has_research:
            reasons = []
            if sig.caveat_high_count:
                reasons.append(f"{sig.caveat_high_count} HIGH-severity caveat(s)")
            if sig.conviction is not None and sig.conviction < 50:
                reasons.append(f"low conviction ({sig.conviction})")
            if reasons:
                driver = f"Shock amplified {amp:.2f}× — " + ", ".join(reasons)
            else:
                driver = f"Research risk amplifier {amp:.2f}×"
        elif beta > 1.5:
            driver = f"High volatility (beta {beta:.1f}×) amplifies the decline"
        elif mult > 1.0:
            driver = f"{sector} sector faces outsized impact in this scenario"
        elif abs(shock) > abs(market_shock):
            driver = f"Above-average market sensitivity (beta {beta:.1f}×)"
        else:
            driver = f"Moderate exposure (beta {beta:.1f}×)"

        weight = (value / total_value * 100) if total_value else 0

        # Phase 7.55-B3: factor attribution. Decomposes the EQUITY-path
        # shock across (market, rates, credit). Skip when:
        # - research_driven (bear_return is symbol-specific, not factor-
        #   decomposable);
        # - sym_class is not equity (bonds use duration math, cash zeros
        #   out, intl_equity uses an FX overlay — none of those went
        #   through the factor model and showing an attribution would
        #   misrepresent why the shock landed where it did);
        # - factor betas are zero (no signal to attribute).
        # Phase 7.55-F-fix: tightened the asset-class gate; previously the
        # attribution ran for bonds and produced absurd "Market 0% · Credit
        # 100%" splits because credit_beta × credit_bp ignored unit
        # mismatch (now also fixed in attribute_position_loss).
        attribution: dict[str, float] | None = None
        sym_betas = factor_betas.get(str(h.get("symbol") or "").upper(), {})
        rates_b = sym_betas.get("rates_beta", 0.0)
        credit_b = sym_betas.get("credit_beta", 0.0)
        if (
            not research_driven
            and sym_class == "equity"
            and (rates_b != 0.0 or credit_b != 0.0)
        ):
            try:
                from .factor_attribution import attribute_position_loss
                contrib = attribute_position_loss(
                    market_beta=beta,
                    rates_beta=rates_b,
                    credit_beta=credit_b,
                    market_shock=market_shock * mult * amp,
                    rates_bp=rates_bp,
                    credit_bp=credit_bp,
                    crisis_beta_blend=crisis_beta_blend,
                )
                total_factor = abs(contrib["market"]) + abs(contrib["rates"]) + abs(contrib["credit"])
                if total_factor > 0:
                    attribution = {
                        "market_pct": round(100 * abs(contrib["market"]) / total_factor, 1),
                        "rates_pct": round(100 * abs(contrib["rates"]) / total_factor, 1),
                        "credit_pct": round(100 * abs(contrib["credit"]) / total_factor, 1),
                    }
            except Exception:
                attribution = None

        position_impacts.append({
            "symbol": h.get("symbol"),
            "current_value": value,
            "weight_pct": round(weight, 1),
            "estimated_loss": loss,
            "estimated_loss_pct": round(shock * 100, 1),
            "driver_note": driver,
            "research_amplifier": round(amp, 2) if not research_driven else None,
            "factor_attribution": attribution,
        })

    position_impacts.sort(key=lambda x: x["estimated_loss"])
    benchmark_impact_pct = round(market_shock * 100, 1)
    portfolio_impact_pct = round((total_loss / total_value * 100) if total_value else 0, 1)

    # Interpretation
    if portfolio_impact_pct > benchmark_impact_pct:
        interpretation = (
            f"Your portfolio would lose ~{abs(portfolio_impact_pct):.0f}% vs the market's "
            f"{abs(benchmark_impact_pct):.0f}% — more resilient than average, likely due to "
            f"defensive or low-beta holdings."
        )
    else:
        interpretation = (
            f"Your portfolio would lose ~{abs(portfolio_impact_pct):.0f}% vs the market's "
            f"{abs(benchmark_impact_pct):.0f}% — more exposed than average, driven by "
            f"high-beta or concentrated positions."
        )

    # Phase 7.41 — adapt methodology copy based on which mode ran.
    if research_driven:
        methodology = (
            "Research-driven bear-case realization. For each holding with an analyst "
            "research row, the bear-scenario target price is applied directly as the "
            f"shock (no market-beta multiplier). {research_coverage_count} of "
            f"{len(holdings)} holdings had research coverage; the rest fell back to "
            "beta-shock with the default -25% market move."
        )
    else:
        methodology = (
            "Beta-shock model using 1-year trailing volatility, amplified by research "
            "risk signals. Position impact = value × beta × scenario shock × research "
            "amplifier, capped at -100%. The amplifier raises shocks on holdings with "
            "HIGH-severity caveats, low conviction, or already-wide bear-case returns."
        )

    return {
        "type": "stress_test",
        "scenario": sc["label"],
        "research_driven": research_driven,
        "research_coverage": (
            f"{research_coverage_count}/{len(holdings)}"
            if research_driven
            else f"{sum(1 for h in holdings if research_sigs.get(str(h.get('symbol') or '').upper()) and research_sigs[str(h.get('symbol') or '').upper()].has_research)}/{len(holdings)}"
        ),
        "total_value": total_value,
        "estimated_total_loss": total_loss,
        "estimated_total_loss_pct": portfolio_impact_pct,
        "benchmark_impact_pct": benchmark_impact_pct,
        "interpretation": interpretation,
        "methodology": methodology,
        "worst_positions": position_impacts[:5],
        "best_positions": position_impacts[-3:] if len(position_impacts) > 3 else [],
        "next_actions": [
            f"Research your most exposed holding: {position_impacts[0]['symbol']}" if position_impacts else "",
            "See your sector exposure to understand concentration",
        ],
    }


_register(
    name="stress_test",
    description=(
        "Stress test portfolio against scenarios. Use scenario='all' to run ALL 5 at once "
        "and present the worst-case across them. Individual scenarios: market_crash, "
        "rate_spike, tech_crash, recession, bear_case_realized (applies each holding's "
        "research bear-case return directly). The engine knows about asset classes — "
        "Treasury bonds use duration math (not equity beta), HY corp bonds get rates + "
        "credit-spread shocks, international equity ETFs get an FX overlay, cash "
        "equivalents stay flat. Per-position factor attribution (market / rates / credit) "
        "is included in the response so you can explain WHAT'S DRIVING the loss, not "
        "just that there is one. "
        "Use when user asks 'what if market drops', 'stress test', 'worst case', "
        "'bear case', 'is my portfolio risky', 'how much could I lose if rates jump', "
        "or 'what about a recession'. "
        "DEFAULT to scenario='all' for general 'is my portfolio risky' questions; pick a "
        "specific scenario only when the user names one explicitly."
    ),
    parameters={
        "type": "object",
        "properties": {
            "scenario": {
                "type": "string",
                "enum": ["all", "market_crash", "rate_spike", "tech_crash", "recession", "bear_case_realized"],
                "description": "Scenario type. Use 'all' for broad risk overview; specific name for targeted scenarios.",
            },
        },
        "required": [],
    },
    handler=_stress_test,
)


# ---------------------------------------------------------------------------
# Tool: estimate_momentum
# ---------------------------------------------------------------------------

def _estimate_momentum(params: dict, user_id: str | None = None) -> dict:
    """Estimate momentum + dispersion signal for portfolio holdings.

    Phase 7.41 rewrite. The previous version sorted holdings by NTM
    EPS magnitude and called that "revision momentum" — which is
    structurally wrong (magnitude ≠ momentum; the real signal is
    week-over-week delta in the mean estimate). Since
    `consensus_estimates` is upserted rather than snapshotted
    (fetched_at is overwritten on each refresh), we can't compute
    true revision delta historically today.

    Instead, this version surfaces three signals per holding that ARE
    computable from the current data:
      1. Street dispersion — (high - low) / mean on the NTM estimate.
         Wide dispersion = analysts disagree = more uncertainty.
      2. Number of analysts — coverage breadth; thin coverage (≤3) is
         itself a risk flag.
      3. Research-vs-Street gap — agent's implied base-case EPS
         (from per_scenario_assumptions.base.forward_pe.multiple ×
         scenario price) vs Street's eps_est_mean. Material gaps
         (|Δ| > 15%) flag where Dawo's view diverges from consensus,
         which is the meaningful "who's right" signal for a user
         trying to decide whether to trim or add.

    Returns the holdings ranked by |research-street gap| when available,
    else by dispersion (widest first). ETFs filtered out.
    """
    uid = user_id or "default"

    from ..db import get_engine
    from sqlalchemy import text

    eng = get_engine()
    with eng.connect() as conn:
        # Get user holdings
        holdings = conn.execute(
            text("SELECT DISTINCT symbol FROM portfolio_positions WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL"),
            {"uid": uid}
        ).fetchall()
        symbols = [r[0] for r in holdings]

        if not symbols:
            return {"type": "estimate_momentum", "holdings": []}

        # Filter out ETFs — they don't have earnings estimates
        from .etf_constituents_engine import is_etf
        stock_symbols = [s for s in symbols if not is_etf(s)]

        if not stock_symbols:
            return {
                "type": "estimate_momentum",
                "holdings": [],
                "note": "All holdings are ETFs; estimate momentum applies to individual stocks.",
            }

    # Batch-load research signals once for agent-vs-street comparison.
    try:
        from .portfolio_research_signals import fetch_research_signals
        research_sigs = fetch_research_signals(stock_symbols)
    except Exception as rs_err:
        log.warning("estimate_momentum: research signal load failed (non-blocking): %s", rs_err)
        research_sigs = {}

    results: list[dict[str, Any]] = []
    with eng.connect() as conn:
        for sym in stock_symbols[:30]:
            # Pull NTM (earliest future) + a couple of outer years.
            rows = conn.execute(
                text(
                    """
                    SELECT period_end, eps_est_mean, eps_est_high, eps_est_low,
                           rev_est_mean, num_analysts
                    FROM consensus_estimates
                    WHERE symbol = :s AND period_end >= CURRENT_DATE
                    ORDER BY period_end ASC
                    LIMIT 4
                    """
                ),
                {"s": sym},
            ).fetchall()
            if not rows:
                continue
            ntm = rows[0]
            eps_mean = _safe_float_cell(ntm[1])
            eps_high = _safe_float_cell(ntm[2])
            eps_low = _safe_float_cell(ntm[3])
            num_an = int(ntm[5]) if ntm[5] is not None else None

            # Street dispersion (coefficient of variation proxy).
            dispersion: float | None = None
            if eps_mean and eps_mean > 0 and eps_high is not None and eps_low is not None:
                dispersion = (eps_high - eps_low) / eps_mean

            # Agent-vs-street gap. Derive agent's implied base EPS from
            # research: base_price / agent_forward_pe_multiple. Compare
            # to Street's eps_est_mean.
            agent_eps: float | None = None
            agent_vs_street: float | None = None
            sig = research_sigs.get(str(sym).upper())
            if (
                sig and sig.has_research
                and sig.agent_base_eps is not None
                and eps_mean and eps_mean > 0
            ):
                agent_eps = sig.agent_base_eps
                agent_vs_street = (agent_eps - eps_mean) / eps_mean

            coverage_flag = None
            if num_an is not None and num_an <= 3:
                coverage_flag = "thin_coverage"

            dispersion_flag = None
            if dispersion is not None:
                if dispersion >= 0.40:
                    dispersion_flag = "wide_disagreement"
                elif dispersion >= 0.20:
                    dispersion_flag = "moderate_disagreement"

            gap_flag = None
            if agent_vs_street is not None:
                if agent_vs_street > 0.15:
                    gap_flag = "agent_above_street"
                elif agent_vs_street < -0.15:
                    gap_flag = "agent_below_street"

            results.append({
                "symbol": sym,
                "ntm_period": str(ntm[0]),
                "ntm_eps_mean": eps_mean,
                "ntm_eps_high": eps_high,
                "ntm_eps_low": eps_low,
                "num_analysts": num_an,
                "street_dispersion": round(dispersion, 3) if dispersion is not None else None,
                "agent_implied_eps": round(agent_eps, 3) if agent_eps is not None else None,
                "agent_vs_street_gap": round(agent_vs_street, 3) if agent_vs_street is not None else None,
                "flags": [f for f in (coverage_flag, dispersion_flag, gap_flag) if f],
                "view": sig.view if sig and sig.has_research else None,
                "conviction": sig.conviction if sig and sig.has_research else None,
            })

    # Sort: prefer by |agent_vs_street_gap| (biggest divergences first).
    # Holdings without a gap fall back to dispersion (widest first).
    def _sort_key(r: dict[str, Any]) -> tuple[int, float]:
        gap = r.get("agent_vs_street_gap")
        disp = r.get("street_dispersion")
        # Tuple: (0 when gap exists else 1, negative magnitude)
        if gap is not None:
            return (0, -abs(gap))
        if disp is not None:
            return (1, -disp)
        return (2, 0.0)

    results.sort(key=_sort_key)

    # Summary stats for advisor narrative
    total = len(results)
    n_wide = sum(1 for r in results if "wide_disagreement" in r.get("flags", []))
    n_thin = sum(1 for r in results if "thin_coverage" in r.get("flags", []))
    n_above = sum(1 for r in results if "agent_above_street" in r.get("flags", []))
    n_below = sum(1 for r in results if "agent_below_street" in r.get("flags", []))

    return {
        "type": "estimate_momentum",
        "holdings": results,
        "summary": {
            "total_stocks_with_estimates": total,
            "wide_street_disagreement": n_wide,
            "thin_coverage": n_thin,
            "agent_above_street": n_above,
            "agent_below_street": n_below,
        },
        "methodology": (
            "For each stock holding: Street dispersion = (high - low) / mean on the "
            "nearest forward EPS estimate. Agent-vs-Street gap = (agent implied "
            "base-case EPS from research scenarios − Street mean) / Street mean. "
            "Gaps > ±15% are flagged as meaningful divergence. Revision-delta "
            "(week-over-week) is not yet available because consensus_estimates is "
            "upserted rather than snapshotted; dispersion + agent-vs-street is the "
            "reliable signal today."
        ),
    }


def _safe_float_cell(v: Any) -> float | None:
    """Cell-level float coercion that returns None rather than raising."""
    if v is None:
        return None
    try:
        f = float(v)
        return f if f == f else None  # NaN check
    except (TypeError, ValueError):
        return None


_register(
    name="estimate_momentum",
    description="Forward earnings estimate signals for portfolio stock holdings. Reports three signals per holding: (1) Street dispersion — how much analysts disagree on NTM EPS; (2) thin-coverage flag when ≤3 analysts; (3) agent-vs-Street gap — where Dawo's research implies a materially different EPS from consensus. Sorted by biggest agent-vs-Street divergence first. Use when user asks about 'estimate revisions', 'earnings momentum', 'where does Dawo disagree with Street', or 'which holdings have the most uncertainty'.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=_estimate_momentum,
)


# ---------------------------------------------------------------------------
# Tool: valuation_deep_dive
# ---------------------------------------------------------------------------

def _valuation_deep_dive(params: dict, user_id: str | None = None) -> dict:
    """Deep valuation analysis for a single stock."""
    symbol = params.get("symbol", "").upper()
    if not symbol:
        return {"error": "symbol required"}

    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {
            "type": "valuation_deep_dive", "symbol": symbol, "is_etf": True,
            "message": f"{symbol} is an ETF — use etf_analysis tool instead for holdings, expenses, performance, and quality metrics.",
        }

    # Phase 7.51b — see comment in _peer_comparison.
    gate = _symbol_coverage_gate("valuation_deep_dive", symbol, user_id)
    if gate is not None:
        return gate

    from ..db import get_engine
    from sqlalchemy import text

    eng = get_engine()
    with eng.connect() as conn:
        # Get latest research
        research = conn.execute(
            text("SELECT target_range, price_snapshot, checklist_json FROM analyst_research WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"),
            {"s": symbol}
        ).fetchone()

        # Get consensus
        consensus = conn.execute(
            text("SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, period_end FROM consensus_estimates WHERE symbol = :s ORDER BY period_end ASC LIMIT 5"),
            {"s": symbol}
        ).fetchall()

        # Get screen data
        screen = conn.execute(
            text("SELECT pe_fwd, ps_fwd, ev_ebitda, price, market_cap, sector, industry FROM screen_results WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"),
            {"s": symbol}
        ).fetchone()

    result: dict[str, Any] = {
        "type": "valuation_deep_dive",
        "symbol": symbol,
    }

    if research:
        import json
        tr = research[0] if isinstance(research[0], dict) else json.loads(research[0]) if research[0] else {}
        ps = research[1] if isinstance(research[1], dict) else json.loads(research[1]) if research[1] else {}
        cl = research[2] if isinstance(research[2], dict) else json.loads(research[2]) if research[2] else {}
        result["target_range"] = tr
        result["price_snapshot"] = ps
        result["checklist"] = cl

    if consensus:
        result["consensus"] = [
            {"period": str(r[4]), "eps_mean": r[0], "eps_high": r[1], "eps_low": r[2], "rev_mean": r[3]}
            for r in consensus
        ]

    if screen:
        result["fundamentals"] = {
            "pe_fwd": screen[0], "ps_fwd": screen[1], "ev_ebitda": screen[2],
            "price": screen[3], "market_cap": screen[4],
            "sector": screen[5], "industry": screen[6],
        }

    # Macro/regime context for the sector — grounds growth/discount-rate
    # assumptions in the current rate + cycle backdrop (2026-06-02).
    try:
        _sector = screen[5] if screen else None
        from .macro_context_block import build_macro_context_block
        _macro = build_macro_context_block(symbol, _sector)
        if _macro and str(_macro).strip():
            result["macro_context"] = str(_macro).strip()[:1500]
    except Exception as e:
        log.warning("valuation_deep_dive macro_context(%s) failed: %s", symbol, e)

    return result


_register(
    name="valuation_deep_dive",
    description="Deep valuation analysis for a stock — forward multiples, consensus estimates, target range with methods used, price scenarios. Use when user asks 'is X expensive', 'valuation of X', 'what's X worth', or 'fair value of X'.",
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Stock ticker"}},
        "required": ["symbol"],
    },
    handler=_valuation_deep_dive,
)


# ---------------------------------------------------------------------------
# Concentration data restructuring for LLM consumption
# ---------------------------------------------------------------------------


def _prepare_concentration_for_llm(conc: dict) -> dict:
    """Restructure concentration for LLM consumption.

    For ETF portfolios, look-through metrics are the accurate measure of
    true concentration.  Promote them to top level so the LLM uses them
    by default instead of misleading raw ETF weights.

    When look_through is absent (stock-only portfolio), raw metrics pass
    through unchanged.
    """
    lt = conc.get("look_through")
    if not lt:
        return conc  # No ETF decomposition available — use raw metrics

    # Build the underlying holdings count — prefer total_underlying_estimate
    # (true ETF holdings from yfinance) over effective_position_count
    # (only unique symbols from top-10 constituent data, misleadingly low).
    total_est = lt.get("total_underlying_estimate")
    etf_breakdown = lt.get("etf_holdings_breakdown")

    return {
        # Primary metrics — what the LLM should reference for concentration
        "hhi": lt.get("effective_hhi"),
        "hhi_label": lt.get("effective_hhi_label"),
        "top_holdings": lt.get("effective_top_holdings", []),
        "total_underlying_securities": total_est,
        "etf_holdings_breakdown": etf_breakdown,
        "analysis_method": "look_through",
        "note": (
            "These metrics reflect look-through decomposition of ETFs into their "
            "underlying holdings. The top_holdings list shows the highest-weighted "
            "individual stocks after decomposition; total_underlying_securities is "
            "the true count of holdings across all ETFs (hundreds to thousands). "
            "Raw ETF weights (e.g., 'SCHD is 57%') represent allocation decisions, "
            "not concentration risk."
        ),
        # ETF allocation context — for discussing allocation, not concentration risk
        "etf_allocation": {
            "position_count": conc.get("position_count"),
            "max_single_etf": conc.get("max_single"),
            "top_5_weight": conc.get("top_5_weight"),
            "raw_hhi": conc.get("hhi"),
            "raw_hhi_label": conc.get("hhi_label"),
        },
    }


# ---------------------------------------------------------------------------
# ETF strategy awareness — flag covered call, leveraged, inverse strategies
# ---------------------------------------------------------------------------

_ETF_STRATEGY_NOTES: dict[str, str] = {
    "premium income": "Covered call / options income strategy — generates high income but caps upside in strong bull markets. Consider whether capped upside aligns with your growth goals.",
    "covered call": "Covered call strategy — generates high income but caps upside in strong bull markets. Consider whether capped upside aligns with your growth goals.",
    "leveraged": "Leveraged ETF — amplifies daily moves 2-3x. Designed for short-term trading, NOT long-term holding due to volatility decay.",
    "inverse": "Inverse ETF — profits when the market falls. Loses value in rising markets. Not suitable for buy-and-hold.",
    "ultra": "Ultra/leveraged ETF — amplifies daily moves. Subject to significant volatility decay over time.",
}


def _get_etf_strategy_details(user_id: str) -> list[dict]:
    """Return ETF details with strategy warnings for portfolio positions."""
    try:
        from ..db import get_engine
        from sqlalchemy import text as _text
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(_text("""
                SELECT p.symbol, p.mkt_value,
                       e.name, e.industry, e.total_holdings
                FROM portfolio_positions p
                JOIN etf_reference e ON UPPER(e.symbol) = UPPER(p.symbol)
                WHERE (p.user_id = :uid OR p.user_id IS NULL)
                  AND p.symbol IS NOT NULL
            """), {"uid": user_id}).fetchall()

        if not rows:
            return []

        details = []
        for r in rows:
            sym = str(r[0]).upper()
            name = r[2] or sym
            industry = str(r[3] or "").lower()
            total_h = r[4]

            detail: dict = {
                "symbol": sym,
                "name": name,
                "industry": r[3] or "",
            }
            if total_h is not None:
                detail["total_holdings"] = total_h

            # Match strategy notes
            for key, note in _ETF_STRATEGY_NOTES.items():
                if key in industry or key in str(name).lower():
                    detail["strategy_warning"] = note
                    break

            details.append(detail)

        return details
    except Exception as e:
        log.warning("_get_etf_strategy_details failed: %s", e)
        return []


def _compute_rebalancing_suggestions(user_id: str, xray: dict) -> dict | None:
    """Compute concrete rebalancing math for actionable advice.

    Returns suggestions like:
    - International gap: current % vs target %, months to reach via contributions
    - Based on user's monthly_contribution from investment_goals
    """
    try:
        from ..db import get_engine
        from sqlalchemy import text as _text

        # Get total portfolio value — try mkt_value first, fall back to qty*avg_cost
        conc = xray.get("concentration", {})
        total_value = 0.0
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(_text("""
                SELECT COALESCE(SUM(mkt_value), 0),
                       COALESCE(SUM(qty * avg_cost), 0)
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND symbol IS NOT NULL
            """), {"uid": user_id}).fetchone()
            if row:
                total_value = float(row[0]) if float(row[0]) > 0 else float(row[1])

            # Get monthly contribution from investment_goals
            monthly = None
            try:
                goal_row = conn.execute(_text("""
                    SELECT monthly_contribution
                    FROM investment_goals
                    WHERE (user_id = :uid OR user_id IS NULL)
                    ORDER BY created_at DESC LIMIT 1
                """), {"uid": user_id}).fetchone()
                if goal_row and goal_row[0]:
                    monthly = float(goal_row[0])
            except Exception:
                pass

        if total_value <= 0:
            return None

        result: dict = {"total_portfolio_value": round(total_value, 2)}

        # International allocation gap
        geo = xray.get("geography_weights", [])
        intl_pct = 0.0
        for g in geo:
            country = str(g.get("country") or g.get("geography") or "").lower()
            weight = float(g.get("weight_pct") or g.get("weight") or 0)
            if country and country not in ("united states", "us", "usa", "domestic"):
                intl_pct += weight

        # Also check sector_weights for "International" tagged items
        sector_wts = xray.get("sector_weights", [])
        for sw in sector_wts:
            sec = str(sw.get("sector") or "").lower()
            if "international" in sec or "foreign" in sec:
                intl_pct += float(sw.get("weight_pct") or sw.get("weight") or 0)

        # Check etf_reference for international ETFs in portfolio
        if intl_pct < 1:
            # Try inferring from asset_class_weights or etf sectors
            try:
                with eng.connect() as conn:
                    rows = conn.execute(_text("""
                        SELECT p.symbol,
                               COALESCE(p.mkt_value, p.qty * p.avg_cost) AS value,
                               e.sector
                        FROM portfolio_positions p
                        JOIN etf_reference e ON UPPER(e.symbol) = UPPER(p.symbol)
                        WHERE (p.user_id = :uid OR p.user_id IS NULL)
                          AND LOWER(e.sector) = 'international'
                    """), {"uid": user_id}).fetchall()
                    for r in rows:
                        if r[1] and total_value > 0:
                            intl_pct += float(r[1]) / total_value * 100
            except Exception:
                pass

        target_intl_pct = 15.0  # Standard recommendation: 15-20%
        if intl_pct < target_intl_pct:
            gap_pct = target_intl_pct - intl_pct
            gap_dollars = total_value * gap_pct / 100

            suggestion: dict = {
                "type": "international_allocation",
                "current_pct": round(intl_pct, 1),
                "target_pct": target_intl_pct,
                "gap_pct": round(gap_pct, 1),
                "gap_dollars": round(gap_dollars, 2),
                "recommended_etf": "VXUS",
            }

            if monthly and monthly > 0:
                months_to_target = gap_dollars / monthly
                suggestion["months_to_target_via_contributions"] = round(months_to_target, 0)
                suggestion["monthly_contribution"] = monthly
                suggestion["note"] = (
                    f"Directing ${monthly:.0f}/mo entirely to VXUS would bring international "
                    f"from {intl_pct:.0f}% to {target_intl_pct:.0f}% in roughly "
                    f"{months_to_target:.0f} months"
                )
            else:
                suggestion["note"] = (
                    f"International allocation is {intl_pct:.0f}% vs recommended {target_intl_pct:.0f}%. "
                    f"Gap is ~${gap_dollars:,.0f}. Consider directing new contributions to VXUS."
                )

            result["suggestions"] = [suggestion]

        return result if result.get("suggestions") else result

    except Exception as e:
        log.warning("_compute_rebalancing_suggestions failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Tool: portfolio_summary
# ---------------------------------------------------------------------------

def _portfolio_summary(params: dict, user_id: str | None = None) -> dict:
    """Get a comprehensive portfolio summary including performance metrics."""
    uid = user_id or "default"

    from .portfolio_xray import compute_portfolio_xray

    xray = compute_portfolio_xray(uid)
    x = xray.get("xray", {})

    # Cap sector_weights to top 8 and risk_flags to top 6 (red→yellow→green)
    # to keep tool result size manageable and avoid LLM truncation issues.
    sector_weights = x.get("sector_weights", [])[:8]
    raw_flags = x.get("risk_flags", [])
    if len(raw_flags) > 6:
        raw_flags = sorted(
            raw_flags,
            key=lambda f: {"red": 0, "yellow": 1, "green": 2}.get(f.get("level", ""), 3),
        )[:6]

    result = {
        "type": "portfolio_summary",
        "concentration": _prepare_concentration_for_llm(x.get("concentration", {})),
        "sector_weights": sector_weights,
        "missing_sectors": x.get("missing_sectors", []),
        # Reference-not-target framing for the LLM (see portfolio_xray
        # for the full meta block). Without this, the model defaults
        # to recommending sector additions that match S&P 500 weights.
        "sector_benchmark_meta": x.get("sector_benchmark_meta"),
        "risk_flags": raw_flags,
        "style": x.get("style", {}),
        "valuation": x.get("valuation", {}),
        "quality": x.get("quality", {}),
        "risk_profile": x.get("risk_profile", {}),
    }

    # Enrich with performance metrics (Sharpe, Sortino, Alpha, Max Drawdown, etc.)
    try:
        from .portfolio_performance import compute_portfolio_performance
        perf = compute_portfolio_performance(user_id=uid, window="year")
        metrics = perf.get("metrics") or {}
        result["performance"] = {
            "window": "1Y",
            "total_return": metrics.get("total_return"),
            "annualized_return": metrics.get("annualized_return"),
            "sharpe_ratio": metrics.get("sharpe_ratio"),
            "sortino_ratio": metrics.get("sortino_ratio"),
            "max_drawdown": metrics.get("max_drawdown"),
            "volatility": metrics.get("volatility"),
            "beta": metrics.get("beta"),
            "alpha": metrics.get("alpha"),
        }
        result["performance_summary"] = perf.get("plain_english", "")
    except Exception as e:
        log.warning("portfolio_summary: performance fetch failed: %s", e)

    # Enrich with risk analytics (VaR, CVaR, diversification ratio, correlations)
    try:
        from .risk_analytics import compute_portfolio_risk
        risk = compute_portfolio_risk(uid)
        if risk.get("available"):
            result["risk_analytics"] = {
                "portfolio_var_95": risk.get("portfolio_var_95"),
                "portfolio_cvar_95": risk.get("portfolio_cvar_95"),
                "diversification_ratio": risk.get("diversification_ratio"),
                "max_correlated_pair": risk.get("max_correlated_pair"),
                "correlation_matrix": risk.get("correlation_matrix"),
                "correlation_clusters": risk.get("correlation_clusters"),
                "risk_contributions": risk.get("risk_contributions"),
            }
    except Exception as e:
        log.warning("portfolio_summary: risk analytics fetch failed: %s", e)

    # Enrich with ETF/stock composition + strategy notes
    try:
        # Extract from risk flags (expense drag flag already computed by portfolio_xray)
        flags = result.get("risk_flags", [])
        etf_flags = [f for f in flags if f.get("category") == "cost"]
        # Count ETFs vs stocks from sector_look_through
        slt = x.get("sector_look_through", {})
        etfs_decomposed = slt.get("etfs_decomposed", [])
        acw = x.get("asset_class_weights", [])
        result["composition"] = {
            "etf_count": len(etfs_decomposed),
            "etfs_decomposed": etfs_decomposed,
            "asset_class_weights": acw,
        }
        if etf_flags:
            result["composition"]["expense_note"] = etf_flags[0].get("message", "")

        # Add ETF strategy awareness — flag covered call, leveraged, inverse ETFs
        result["composition"]["etf_details"] = _get_etf_strategy_details(uid)
    except Exception as e:
        log.warning("portfolio_summary: composition enrichment failed: %s", e)

    # Compute rebalancing suggestions (international gap, contribution math)
    try:
        result["rebalancing"] = _compute_rebalancing_suggestions(uid, x)
    except Exception as e:
        log.warning("portfolio_summary: rebalancing suggestions failed: %s", e)

    return result


_register(
    name="portfolio_summary",
    description="Get comprehensive portfolio overview — concentration, sectors, style, valuation, quality, risk profile, PLUS performance metrics (Sharpe, Sortino, Alpha, Beta, Max Drawdown, Volatility) and risk analytics (VaR, CVaR, diversification ratio). This is the richest single tool — use it as the foundation for any portfolio review.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=_portfolio_summary,
)


# ---------------------------------------------------------------------------
# Tool: monte_carlo_simulation
# ---------------------------------------------------------------------------

def _monte_carlo_simulation(params: dict, user_id: str | None = None) -> dict:
    """Run Monte Carlo simulation on the portfolio.

    Phase 7.41 — scenario-weighted drift is ON by default. Pass
    `use_research=false` to fall back to pure historical-mean drift
    (useful when comparing vs legacy output, or when research coverage
    is thin on the portfolio).
    """
    from .monte_carlo import run_monte_carlo

    horizon = int(params.get("horizon_days", 126))
    sims = int(params.get("num_simulations", 1000))
    use_research = bool(params.get("use_research", True))

    return run_monte_carlo(
        user_id=user_id or "default",
        horizon_days=min(horizon, 504),  # cap at 2 years
        num_simulations=min(sims, 5000),  # cap at 5000
        use_research=use_research,
    )


_register(
    name="monte_carlo_simulation",
    description=(
        "Run a Monte Carlo portfolio simulation — generate correlated random paths "
        "to show the probability distribution of outcomes. Returns median, "
        "5th/95th percentile values, probability of loss, max drawdown distribution, "
        "and the methodology models used (GARCH, Merton jumps, etc.). "
        "Use when user asks 'simulate', 'monte carlo', 'probability', 'odds of loss', "
        "'range of outcomes', 'tail risk', 'drawdown risk', 'confidence interval', "
        "or 'how much could I lose'. "
        "ALWAYS pass `horizon_days` to match the user's time horizon: 252 for '1 year', "
        "504 for '2 years', 1260 for '5 years'. Default 126 (~6 months). "
        "When the user asks a strategic question like 'should I add bonds?' or 'what if "
        "I shifted to defense?', ALSO run a second invocation with "
        "`overlay = {swap_pct: 0.30, target_symbol: 'AGG'}` and present the BEFORE / "
        "AFTER comparison so the user sees the quantitative trade-off."
    ),
    parameters={
        "type": "object",
        "properties": {
            "horizon_days": {
                "type": "integer",
                "description": "Trading days. 21≈1mo, 63≈3mo, 126≈6mo, 252≈1y, 504≈2y, 1260≈5y. Default 126.",
            },
            "num_simulations": {"type": "integer", "description": "Number of simulation paths (default 1000)"},
            "overlay": {
                "type": "object",
                "description": (
                    "Optional counterfactual rebalance. swap_pct=0.30, target_symbol='AGG' "
                    "means scale every existing position to 70% and add 30% AGG. "
                    "Common targets: AGG / SHY / TLT (bonds), VXUS (intl equity), GLD (gold), BIL (cash)."
                ),
                "properties": {
                    "swap_pct": {"type": "number", "description": "Fraction in [0, 1] to swap (e.g. 0.3 = 30%)."},
                    "target_symbol": {"type": "string", "description": "Symbol to allocate the freed weight to."},
                },
            },
        },
        "required": [],
    },
    handler=_monte_carlo_simulation,
)


# ---------------------------------------------------------------------------
# Tool: position_sizing
# ---------------------------------------------------------------------------

def _position_sizing(params: dict, user_id: str | None = None) -> dict:
    """Compute optimal position size for a stock given conviction and portfolio context."""
    symbol = params.get("symbol", "").upper()
    conviction = float(params.get("conviction", 60))
    if not symbol:
        return {"error": "symbol required"}

    uid = user_id or "default"

    from ..db import get_engine
    from sqlalchemy import text
    import math

    eng = get_engine()
    with eng.connect() as conn:
        # Get stock volatility from screen_results
        row = conn.execute(
            text("SELECT vol_1y, beta, sector, industry, price, market_cap FROM screen_results WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"),
            {"s": symbol}
        ).fetchone()

        vol = float(row[0]) if row and row[0] else 0.35
        beta = float(row[1]) if row and row[1] else 1.0
        sector = row[2] if row else ""
        price = float(row[4]) if row and row[4] else 0

        # Get portfolio total value
        total = conn.execute(
            text("SELECT SUM(mkt_value) FROM portfolio_positions WHERE (user_id = :uid OR user_id IS NULL)"),
            {"uid": uid}
        ).fetchone()
        total_value = float(total[0]) if total and total[0] else 0

        # Check existing position
        existing = conn.execute(
            text("SELECT mkt_value FROM portfolio_positions WHERE symbol = :s AND (user_id = :uid OR user_id IS NULL)"),
            {"s": symbol, "uid": uid}
        ).fetchone()
        existing_value = float(existing[0]) if existing and existing[0] else 0
        existing_weight = (existing_value / total_value * 100) if total_value else 0

    # Modified Kelly: weight = (conviction/100) × (1/vol) × scaling_factor
    # Higher conviction = more weight, higher vol = less weight
    raw_weight = (conviction / 100) * (1 / max(vol, 0.1)) * 0.08  # 8% scaling factor
    # Cap based on conviction
    max_weight = 3.0 + (conviction - 50) * 0.14  # 50 conv → 3%, 100 conv → 10%
    suggested = round(min(raw_weight * 100, max_weight), 1)
    suggested = max(suggested, 2.0)  # minimum 2%

    dollar_amount = round(total_value * suggested / 100, 0) if total_value else 0

    rationale_parts = []
    if conviction >= 75:
        rationale_parts.append(f"High conviction ({conviction}/100) supports a larger position")
    elif conviction >= 55:
        rationale_parts.append(f"Moderate conviction ({conviction}/100)")
    else:
        rationale_parts.append(f"Low conviction ({conviction}/100) suggests caution")

    if vol > 0.40:
        rationale_parts.append(f"high volatility ({vol*100:.0f}%) reduces optimal size")
    elif vol > 0.25:
        rationale_parts.append(f"moderate volatility ({vol*100:.0f}%)")
    else:
        rationale_parts.append(f"low volatility ({vol*100:.0f}%) allows larger size")

    if beta > 1.5:
        rationale_parts.append(f"beta {beta:.1f}× amplifies market risk")

    return {
        "type": "position_sizing",
        "symbol": symbol,
        "conviction": conviction,
        "volatility_annual": round(vol, 3),
        "beta": round(beta, 2),
        "sector": sector,
        "current_price": price,
        "suggested_weight_pct": suggested,
        "dollar_amount": dollar_amount,
        "existing_weight_pct": round(existing_weight, 1),
        "rationale": ". ".join(rationale_parts) + ".",
        "guardrails": {
            "min_weight": 2.0,
            "max_weight": round(max_weight, 1),
            "hard_cap": 10.0,
        },
    }


_register(
    name="position_sizing",
    description="Compute optimal position size for a stock given conviction level and portfolio context — accounts for volatility, beta, and existing position. Use when user asks 'how much should I own', 'position size', 'what weight', 'how much to allocate', or 'optimal size for X'.",
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Stock ticker"},
            "conviction": {"type": "number", "description": "Conviction level 0-100 (default 60)"},
        },
        "required": ["symbol"],
    },
    handler=_position_sizing,
)


# ---------------------------------------------------------------------------
# Tool: natural_language_screen
# ---------------------------------------------------------------------------

def _nl_screen(params: dict, user_id: str | None = None) -> dict:
    """Screen stocks using natural language criteria."""
    query = params.get("query", "")
    if not query:
        return {"error": "query required"}

    from .nl_screener import run_nl_screen
    return run_nl_screen(query, max_results=params.get("max_results", 20))


_register(
    name="natural_language_screen",
    description="Screen stocks using natural language criteria — 'Find high-growth tech stocks with PE under 25', 'Show me dividend stocks with yield above 3%', 'Large cap healthcare with strong momentum'. Translates to database query and returns matching stocks ranked by composite score.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Natural language screening criteria"},
            "max_results": {"type": "integer", "description": "Max results to return (default 20)"},
        },
        "required": ["query"],
    },
    handler=_nl_screen,
)


# ---------------------------------------------------------------------------
# Tool: earnings_prediction
# ---------------------------------------------------------------------------

def _earnings_prediction(params: dict, user_id: str | None = None) -> dict:
    """Predict earnings surprise probability for a stock."""
    symbol = params.get("symbol", "").upper()
    if not symbol:
        return {"error": "symbol required"}

    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {
            "type": "earnings_prediction", "symbol": symbol, "is_etf": True,
            "message": f"{symbol} is an ETF — ETFs don't have earnings. Use etf_analysis tool instead.",
        }

    from .earnings_predictor import predict_earnings_surprise
    return predict_earnings_surprise(symbol)


_register(
    name="earnings_prediction",
    description="Predict earnings surprise probability for a stock — combines historical beat rate, estimate revision momentum, management sentiment, and analyst dispersion. Use when user asks 'will X beat earnings', 'earnings surprise', 'next quarter for X', or 'earnings outlook'.",
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Stock ticker"}},
        "required": ["symbol"],
    },
    handler=_earnings_prediction,
)


# ---------------------------------------------------------------------------
# T1: Portfolio What-If Simulator
# ---------------------------------------------------------------------------

def _portfolio_what_if(params: dict, user_id: str | None = None) -> dict:
    """Simulate portfolio changes and show before/after impact."""
    uid = user_id or "default"
    changes = params.get("changes", [])
    # changes: [{"action": "sell", "symbol": "UBER"}, {"action": "buy", "symbol": "LLY", "amount": 50000}]

    from ..db import get_engine
    from sqlalchemy import text as _text

    eng = get_engine()
    with eng.connect() as conn:
        # Current portfolio
        rows = conn.execute(_text("""
            SELECT p.symbol, p.mkt_value, s.sector, s.vol_1y
            FROM portfolio_positions p
            LEFT JOIN screen_results s ON s.symbol = p.symbol
              AND s.run_ts = (SELECT MAX(run_ts) FROM screen_results WHERE symbol = p.symbol AND score_total IS NOT NULL)
            WHERE (p.user_id = :uid OR p.user_id IS NULL)
              AND p.symbol IS NOT NULL
        """), {"uid": uid}).fetchall()

        current = {r[0]: {"value": float(r[1]) if r[1] else 0, "sector": r[2] or "", "vol": float(r[3]) if r[3] else 0.25} for r in rows}
        total_before = sum(h["value"] for h in current.values())

        # Compute before metrics
        hhi_before = sum((h["value"] / total_before) ** 2 for h in current.values()) * 10000 if total_before > 0 else 0
        sectors_before = {}
        for h in current.values():
            sectors_before[h["sector"]] = sectors_before.get(h["sector"], 0) + h["value"]

        # Apply changes
        from .tax_engine import trim_tax_note
        modified = dict(current)
        freed_capital = 0.0
        tax_notes: list[dict] = []  # neutral tax context for sell/trim actions

        def _tax_note(sym_: str, action_: str) -> None:
            try:
                tn = trim_tax_note(uid, sym_)
                if tn and tn.get("note"):
                    tax_notes.append({"symbol": sym_, "action": action_, **tn})
            except Exception:
                pass

        for change in changes:
            action = change.get("action", "").lower()
            sym = change.get("symbol", "").upper()
            amount = change.get("amount", 0)

            if action == "sell" and sym in modified:
                freed_capital += modified[sym]["value"]
                _tax_note(sym, "sell")
                del modified[sym]
            elif action == "buy":
                buy_amount = amount or freed_capital * 0.5  # default: half of freed capital
                # Look up sector for new stock
                sec_row = conn.execute(_text(
                    "SELECT sector, vol_1y FROM screen_results WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
                ), {"s": sym}).fetchone()
                modified[sym] = {
                    "value": buy_amount,
                    "sector": sec_row[0] if sec_row else "",
                    "vol": float(sec_row[1]) if sec_row and sec_row[1] else 0.25,
                }
            elif action == "trim" and sym in modified:
                trim_pct = change.get("to_pct", 10) / 100
                new_value = total_before * trim_pct
                freed_capital += modified[sym]["value"] - new_value
                modified[sym]["value"] = new_value
                _tax_note(sym, "trim")
            elif action == "add" and sym in modified:
                add_amount = amount or 10000
                modified[sym]["value"] += add_amount

        total_after = sum(h["value"] for h in modified.values())
        hhi_after = sum((h["value"] / total_after) ** 2 for h in modified.values()) * 10000 if total_after > 0 else 0
        sectors_after = {}
        for h in modified.values():
            sectors_after[h["sector"]] = sectors_after.get(h["sector"], 0) + h["value"]

        # Count unique sectors
        sectors_before_set = {s for s, v in sectors_before.items() if v > 0 and s}
        sectors_after_set = {s for s, v in sectors_after.items() if v > 0 and s}

        return {
            "type": "portfolio_what_if",
            "changes_applied": changes,
            "before": {
                "total_value": round(total_before),
                "positions": len(current),
                "hhi": round(hhi_before),
                "sectors_covered": len(sectors_before_set),
            },
            "after": {
                "total_value": round(total_after),
                "positions": len(modified),
                "hhi": round(hhi_after),
                "sectors_covered": len(sectors_after_set),
            },
            "delta": {
                "hhi_change": round(hhi_after - hhi_before),
                "positions_change": len(modified) - len(current),
                "sectors_change": len(sectors_after_set) - len(sectors_before_set),
                "freed_capital": round(freed_capital),
            },
            # Neutral, informational tax context for any sell/trim (research,
            # not advice). Empty when the user has tax-awareness off or no lots.
            "tax_context": tax_notes,
            "interpretation": (
                f"HHI {'improves' if hhi_after < hhi_before else 'worsens'} from {hhi_before:.0f} → {hhi_after:.0f}. "
                f"{'Adds' if len(sectors_after_set) > len(sectors_before_set) else 'Maintains'} sector coverage "
                f"({len(sectors_after_set)} sectors). "
                f"${freed_capital:,.0f} freed from trims/sells."
            ),
        }


_register(
    name="portfolio_what_if",
    description="Simulate portfolio changes — sell, buy, trim, add — and show before/after impact on concentration, sectors, and risk. Use when user asks 'what if I sell X', 'what if I add Y', 'simulate selling', or 'what would happen if I trim'.",
    parameters={
        "type": "object",
        "properties": {
            "changes": {
                "type": "array",
                "description": "List of portfolio changes to simulate",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["sell", "buy", "trim", "add"]},
                        "symbol": {"type": "string"},
                        "amount": {"type": "number", "description": "Dollar amount for buy/add"},
                        "to_pct": {"type": "number", "description": "Target weight % for trim"},
                    },
                    "required": ["action", "symbol"],
                },
            },
        },
        "required": ["changes"],
    },
    handler=_portfolio_what_if,
)


# ---------------------------------------------------------------------------
# T2: Historical Scenario Replay
# ---------------------------------------------------------------------------

def _historical_scenario_replay(params: dict, user_id: str | None = None) -> dict:
    """Replay a historical crisis period using actual market returns.

    Phase 7.55-A1: thin wrapper around the historical_replay engine.
    Phase 7.55-E4: passes through optional `overlay` for counterfactual
    rebalancing — agent can request a "what if I had bonds during 2008"
    side-by-side without two separate tool calls.
    """
    from .historical_replay import replay_scenario
    from ..db import get_engine

    uid = user_id or "default"
    scenario = params.get("scenario", "2020_covid")
    overlay_in = params.get("overlay")
    overlay = None
    if isinstance(overlay_in, dict) and overlay_in.get("target_symbol"):
        overlay = {
            "swap_pct": float(overlay_in.get("swap_pct") or 0),
            "target_symbol": str(overlay_in["target_symbol"]).upper().strip(),
        }

    eng = get_engine()
    with eng.connect() as conn:
        return replay_scenario(conn, uid, scenario, overlay=overlay)


_register(
    name="historical_scenario_replay",
    description=(
        "Replay a historical market crisis using actual daily returns. "
        "Available events: 1987 Black Monday, 1997 Asian Crisis, 1998 LTCM, "
        "Dot-com Bust (2000-2002), 2008 Financial Crisis, 2011 US Debt "
        "Downgrade, 2013 Taper Tantrum, 2018 Q1 Volatility Shock, 2018 Q4 "
        "Selloff, 2020 COVID Crash, 2022 Rate Hike Cycle, 2023 SVB Regional "
        "Banking Crisis, 2024 Yen Carry Unwind. Returns daily NAV curve, "
        "max drawdown, and time-to-recover for the user's current "
        "portfolio. Use when user asks 'what would have happened in X', "
        "'how would I have done in X', 'replay X', or 'backtest my "
        "portfolio through X'. "
        "When the user asks a strategic counterfactual ('would bonds have helped?', "
        "'what if I had less tech in 2008?'), ALSO run a second invocation with "
        "`overlay = {swap_pct: 0.30, target_symbol: 'AGG'}` and present the "
        "BEFORE / AFTER side-by-side."
    ),
    parameters={
        "type": "object",
        "properties": {
            "scenario": {
                "type": "string",
                "enum": [
                    "1987_black_monday",
                    "1997_asian_crisis",
                    "1998_ltcm",
                    "2000_dotcom",
                    "2008_financial",
                    "2011_debt_downgrade",
                    "2013_taper_tantrum",
                    "2018_q1_vol_shock",
                    "2018_q4",
                    "2020_covid",
                    "2022_rate_hike",
                    "2023_svb",
                    "2024_yen_carry",
                ],
                "description": "Which historical crisis to replay",
            },
            "overlay": {
                "type": "object",
                "description": (
                    "Optional counterfactual rebalance. swap_pct=0.30, target_symbol='AGG' "
                    "scales every existing position to 70% and adds 30% AGG, then replays "
                    "the rebalanced portfolio. Common targets: AGG / TLT / SHY (bonds), "
                    "VXUS (intl equity), GLD (gold), BIL (cash)."
                ),
                "properties": {
                    "swap_pct": {"type": "number", "description": "Fraction in [0, 1] to swap (0.3 = 30%)."},
                    "target_symbol": {"type": "string", "description": "Symbol to allocate the freed weight to."},
                },
            },
        },
        "required": ["scenario"],
    },
    handler=_historical_scenario_replay,
)


# ---------------------------------------------------------------------------
# Tool: create_finding (agent creates structured findings)
# ---------------------------------------------------------------------------

def _create_finding_tool(params: dict, user_id: str | None = None) -> dict:
    """Agent creates a structured finding from its analysis."""
    uid = user_id or "default"
    from .investigation_engine import create_finding
    result = create_finding(
        user_id=uid,
        finding_type=params.get("finding_type", "info"),
        severity=params.get("severity", "info"),
        title=params.get("title", "Untitled finding"),
        description=params.get("description"),
        symbols=params.get("symbols"),
    )
    return {"type": "create_finding", "ok": result.get("ok", False), "finding_id": result.get("finding_id")}


_register(
    name="create_finding",
    description="Create a structured finding from your analysis. Use when you identify a specific risk, opportunity, or concern. Findings persist and help track investigation progress.",
    parameters={
        "type": "object",
        "properties": {
            "finding_type": {
                "type": "string",
                "enum": ["concentration_risk", "quality_flag", "risk_warning", "sector_gap", "factor_tilt", "opportunity", "valuation_signal"],
                "description": "Category of the finding",
            },
            "severity": {
                "type": "string",
                "enum": ["critical", "warning", "info", "positive"],
                "description": "How urgent this finding is",
            },
            "title": {"type": "string", "description": "Short one-line summary"},
            "description": {"type": "string", "description": "Detailed explanation"},
            "symbols": {"type": "array", "items": {"type": "string"}, "description": "Relevant ticker symbols"},
        },
        "required": ["finding_type", "severity", "title"],
    },
    handler=_create_finding_tool,
)


# ---------------------------------------------------------------------------
# Tool: propose_change (agent proposes portfolio changes)
# ---------------------------------------------------------------------------

def _propose_change_tool(params: dict, user_id: str | None = None) -> dict:
    """Agent proposes a hypothetical portfolio change and evaluates it."""
    uid = user_id or "default"
    from .investigation_engine import create_change_set, evaluate_change_set

    changes = params.get("changes", [])
    title = params.get("title", "Proposed portfolio change")

    cs = create_change_set(user_id=uid, title=title, changes=changes)
    if not cs.get("ok"):
        return {"type": "propose_change", "ok": False, "error": cs.get("error")}

    # Auto-evaluate using what-if
    eval_result = evaluate_change_set(cs["change_set_id"])
    return {
        "type": "propose_change",
        "ok": True,
        "change_set_id": cs["change_set_id"],
        "what_if": eval_result.get("what_if", {}),
    }


_register(
    name="propose_change",
    description="Propose and evaluate a hypothetical portfolio change. Creates a change set with before/after comparison. Use when suggesting trades, trims, or additions.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Short description of the change"},
            "changes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["buy", "sell", "trim", "add"]},
                        "symbol": {"type": "string"},
                        "target_weight": {"type": "number", "description": "Target portfolio weight as decimal (0.10 = 10%)"},
                    },
                    "required": ["action", "symbol"],
                },
                "description": "List of portfolio changes to simulate",
            },
        },
        "required": ["changes"],
    },
    handler=_propose_change_tool,
)


# ---------------------------------------------------------------------------
# Tool: conclude_investigation (agent wraps up)
# ---------------------------------------------------------------------------

def _conclude_investigation_tool(params: dict, user_id: str | None = None) -> dict:
    """Agent concludes the current investigation with a summary."""
    # Note: investigation_id is injected by the streaming loop, not passed here
    conclusion = params.get("conclusion", "Investigation concluded.")
    verdict = params.get("verdict", "no_action")
    return {
        "type": "conclude_investigation",
        "conclusion": conclusion,
        "verdict": verdict,
        "note": "Investigation conclusion recorded.",
    }


_register(
    name="conclude_investigation",
    description="Conclude the current investigation with a summary verdict. Use when you've gathered enough evidence to draw conclusions. Verdicts: no_action (portfolio is fine), monitor (watch but no changes needed), action_needed (changes recommended), urgent (immediate attention required).",
    parameters={
        "type": "object",
        "properties": {
            "conclusion": {"type": "string", "description": "Summary of findings and recommendation"},
            "verdict": {
                "type": "string",
                "enum": ["no_action", "monitor", "action_needed", "urgent"],
                "description": "Overall verdict for the investigation",
            },
        },
        "required": ["conclusion"],
    },
    handler=_conclude_investigation_tool,
)


# ---------------------------------------------------------------------------
# Tool: etf_analysis — ETF-native analysis
# ---------------------------------------------------------------------------

def _etf_analysis_tool(params: dict, user_id: str | None = None) -> dict:
    """Run ETF-native analysis: holdings, allocation, expense, performance, quality."""
    symbol = params.get("symbol", "").upper()
    if not symbol:
        return {"error": "symbol required"}

    from .etf_constituents_engine import is_etf
    if not is_etf(symbol):
        return {
            "type": "etf_analysis",
            "symbol": symbol,
            "is_etf": False,
            "error": f"{symbol} is not an ETF. Use valuation_deep_dive or forensic_check for stocks.",
        }

    from .etf_analysis_engine import fetch_etf_analysis, run_etf_analysis

    # Try cached first, run fresh if missing
    result = fetch_etf_analysis(symbol)
    if not result:
        run_result = run_etf_analysis(symbol)
        if run_result.get("ok"):
            result = fetch_etf_analysis(symbol)

    if not result:
        return {
            "type": "etf_analysis",
            "symbol": symbol,
            "error": "Could not compute ETF analysis — data may not be available.",
        }

    return {
        "type": "etf_analysis",
        "symbol": symbol,
        **result,
    }


_register(
    name="etf_analysis",
    description=(
        "Analyze an ETF — holdings breakdown, sector/country allocation, expense ratio "
        "context, performance vs benchmark, tracking error, constituent quality, and "
        "composite ETF score. Use for ANY ETF question: 'tell me about VOO', 'is SCHD "
        "a good ETF', 'compare VTI vs VOO', 'what's in QQQ'. Do NOT use stock tools "
        "(forensic_check, valuation_deep_dive, peer_comparison, estimate_momentum, "
        "earnings_prediction) on ETFs — they have no earnings or filings."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "ETF ticker (e.g. VOO, SCHD, QQQ)"},
        },
        "required": ["symbol"],
    },
    handler=_etf_analysis_tool,
)


# ---------------------------------------------------------------------------
# Tool: get_la_verdict
# ---------------------------------------------------------------------------
# D2 (2026-05-20) — cheap, structured read of the most recent Lead Analyst
# verdict for a symbol. Powers the routing rule: "when the user asks about
# your view / your target / your assessment for a specific symbol, your
# FIRST action is `get_la_verdict(symbol)` — web_search is for context
# BEYOND what the verdict contains, NEVER to replace it."
#
# The AAPL/PYPL/RBLX conversation diagnostic showed the chat defaulting to
# web_search for "what's our target for X?" and synthesizing inconsistent
# numbers across turns. This tool returns the canonical, persisted LA
# verdict so the chat has a stable ground truth.

def _la_reasoning_block(cl: dict) -> dict:
    """Trim the persisted Lead Analyst reasoning (checklist_json) into a compact
    block: structured bull/base/bear cases, quality narrative, methodology,
    catalysts, per-scenario assumptions, caveats. Used by get_la_verdict
    depth='full' so the chat builds a real analyst note from the actual case."""
    def _cases(key: str) -> list:
        out = []
        for c in (cl.get(key) or [])[:4]:
            if isinstance(c, dict):
                out.append({"title": (c.get("title") or "")[:120],
                            "body": (c.get("body") or c.get("description") or "")[:400]})
            elif isinstance(c, str):
                out.append({"body": c[:400]})
        return out

    caveats = []
    for cv in (cl.get("caveats") or [])[:6]:
        if isinstance(cv, dict):
            caveats.append({"severity": cv.get("severity"), "category": cv.get("category"),
                            "description": (cv.get("description") or cv.get("body") or "")[:300]})
        elif isinstance(cv, str):
            caveats.append({"description": cv[:300]})

    psa = {}
    raw_psa = cl.get("per_scenario_assumptions") or {}
    if isinstance(raw_psa, dict):
        for sc in ("bear", "base", "bull"):
            a = raw_psa.get(sc)
            if isinstance(a, dict):
                psa[sc] = {k: a.get(k) for k in
                           ("revenue_cagr", "growth", "ebitda_margin", "margin", "wacc",
                            "exit_multiple", "forward_pe", "rationale") if a.get(k) is not None}

    block = {
        "base_cases": _cases("base_cases"),
        "bull_cases": _cases("bull_cases"),
        "bear_cases": _cases("bear_cases"),
        "quality_narrative": (cl.get("quality_narrative") or "")[:900] or None,
        "methodology_used": cl.get("methodology_used"),
        "catalysts": (cl.get("catalysts") or [])[:6],
        "per_scenario_assumptions": psa or None,
        "caveats": caveats,
        "primary_risk": cl.get("primary_risk"),
    }
    return {k: v for k, v in block.items() if v}


# A3 (holistic-agentic build, 2026-06-29) — surface the LA's adversarial
# self-check (bear + bull challengers) in chat. Default off; no extra payload
# ships until flipped. Frontend renders whatever `verification` is present.
_VERIFICATION_CARD_ENABLED = os.getenv(
    "VERIFICATION_CARD_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")

_SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}


def _verification_block(cl: dict, view: str | None, conviction: Any, *, include_items: bool) -> dict | None:
    """A3 — surface the Lead Analyst's adversarial self-check.

    The LA runs `adversarial_challenge` (bear) + `bull_champion` (bull) on every
    run and persists them into checklist_json. This packs them into a compact,
    honestly-framed block the chat's VerificationCard renders. There is NO
    "survived" boolean — the framing is "Dawo stress-tested this and landed at
    conviction X", never a fabricated pass/fail. Returns None when neither
    challenge is present (e.g. legacy rows)."""
    ac = cl.get("adversarial_challenge") if isinstance(cl.get("adversarial_challenge"), dict) else {}
    bc = cl.get("bull_champion") if isinstance(cl.get("bull_champion"), dict) else {}
    if not ac and not bc:
        return None

    def _top(items: list, key_field: str, n: int = 3) -> list:
        if not isinstance(items, list):
            return []
        ranked = sorted(
            items,
            key=lambda x: _SEVERITY_RANK.get(str((x or {}).get("severity", "")).lower(), 1),
        )
        out = []
        for it in ranked[:n]:
            if not isinstance(it, dict):
                continue
            out.append({
                "assumption_targeted": it.get("assumption_targeted"),
                key_field: it.get(key_field),
                "severity": it.get("severity"),
            })
        return out

    block: dict[str, Any] = {
        "challenged": True,
        "view": view,
        "conviction_landed": conviction,
        "bear": {
            "strongest_bear_case": ac.get("strongest_bear_case"),
            "thesis_challenge": ac.get("thesis_challenge"),
            "rebuttals": _top(ac.get("rebuttals") or [], "rebuttal"),
        } if ac else None,
        "bull": {
            "strongest_bull_case": bc.get("strongest_bull_case"),
            "thesis_reinforcement": bc.get("thesis_reinforcement"),
            "reinforcements": _top(bc.get("reinforcements") or [], "reinforcement"),
        } if bc else None,
    }
    if include_items:
        block["bear_items"] = (ac.get("items") or [])[:6] if ac else []
        block["bull_items"] = (bc.get("items") or [])[:6] if bc else []
    return block


def _get_la_verdict(params: dict, user_id: str | None = None) -> dict:
    """Cheap structured read of the most recent Lead Analyst verdict.

    Returns the canonical fields the chat should cite when stating
    "our view / target / assessment" for a symbol:

      {symbol, view, conviction_score, target_low, target_base, target_high,
       expected_price, scenarios{bear/base/bull + probabilities},
       variant_perception, thesis_one_liner, risk_reward_ratio,
       time_to_catalyst_days, run_ts, verdict_age_days,
       source: "lead_analyst:v1"}

    Always-available (no Pro gate, no quota). When no recent verdict
    exists, returns {ok: False, reason: "no_recent_verdict"} so the
    chat can surface a clear "we haven't analyzed this yet" instead of
    fabricating a target.
    """
    symbol = (params or {}).get("symbol", "")
    if not isinstance(symbol, str) or not symbol.strip():
        return {"type": "get_la_verdict", "ok": False, "error": "symbol required"}
    sym = symbol.strip().upper()
    depth = str((params or {}).get("depth", "summary")).lower()

    from ..db import get_engine
    from sqlalchemy import text
    import json

    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    # SELECT * on purpose: `analyst_research` has no CREATE TABLE
                    # migration, so its column set is whatever each environment
                    # bootstrapped. Naming columns here makes this hot read fail
                    # outright anywhere a column is absent; reading by key just
                    # yields None for it.
                    "SELECT * "
                    "FROM analyst_research "
                    f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                    f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
                ),
                {"s": sym},
            ).fetchone()
    except Exception as e:
        log.warning("get_la_verdict(%s) read failed: %s", sym, e)
        return {
            "type": "get_la_verdict", "ok": False, "symbol": sym,
            "error": f"DB read failed: {e}",
        }

    if not row:
        return {
            "type": "get_la_verdict", "ok": False, "symbol": sym,
            "reason": "no_recent_verdict",
            "guidance": (
                f"No Dawo Research verdict on file for {sym}. Tell the user "
                "we haven't analyzed this symbol yet and suggest opening "
                "the symbol detail page (which triggers a fresh analysis). "
                "DO NOT fabricate a target or view."
            ),
        }

    def _load_json(v: Any) -> dict:
        if not v:
            return {}
        if isinstance(v, dict):
            return v
        try:
            return json.loads(v) if isinstance(v, str) else {}
        except Exception:
            return {}

    _r = dict(row._mapping)
    view = (_r.get("view") or "").upper() or None
    conviction = _r.get("conviction")
    tr = _load_json(_r.get("target_range"))
    cl = _load_json(_r.get("checklist_json"))
    th = _load_json(_r.get("thesis_json"))
    run_ts = _r.get("run_ts")

    # Verdict age in days vs today — drives the staleness caveat.
    from datetime import datetime as _dt, timezone as _tz
    today_dt = _dt.now(_tz.utc)
    today_str = today_dt.strftime("%Y-%m-%d")
    verdict_age_days: int | None = None
    run_ts_str: str | None = None
    if run_ts is not None:
        try:
            if hasattr(run_ts, "tzinfo"):
                rt = run_ts if run_ts.tzinfo else run_ts.replace(tzinfo=_tz.utc)
            else:
                rt = _dt.fromisoformat(str(run_ts).replace("Z", "+00:00"))
                if rt.tzinfo is None:
                    rt = rt.replace(tzinfo=_tz.utc)
            verdict_age_days = max(0, (today_dt - rt).days)
            run_ts_str = rt.strftime("%Y-%m-%d")
        except Exception:
            run_ts_str = str(run_ts)[:10] if run_ts else None

    # Pull scenarios from per_scenario_blended_prices if present (Phase 7.5),
    # else from scenario_probabilities + target_range. The chat consumes a
    # single addressable bear/base/bull triple with probabilities.
    scenarios: dict[str, Any] = {}
    blended = cl.get("per_scenario_blended_prices")
    probs = cl.get("scenario_probabilities") or {}
    if isinstance(blended, dict):
        for k in ("bear", "base", "bull"):
            v = blended.get(k)
            if v is not None:
                p = (probs.get(k) if isinstance(probs, dict) else None)
                scenarios[k] = {"price": v, "probability": p}
    if not scenarios:
        for k, v in (("bear", tr.get("target_low")),
                     ("base", tr.get("target_base")),
                     ("bull", tr.get("target_high"))):
            if v is not None:
                p = (probs.get(k) if isinstance(probs, dict) else None)
                scenarios[k] = {"price": v, "probability": p}

    # Thesis one-liner — prefer the explanation_short, fall back to first
    # sentence of thesis.
    thesis_one_liner = (
        th.get("explanation_short")
        or (th.get("thesis", "").split(". ")[0] if th.get("thesis") else None)
    )

    # Freshness label for the chat's caveat copy.
    if verdict_age_days is None:
        freshness = "unknown age"
    elif verdict_age_days <= 7:
        freshness = "fresh (within 7 days)"
    elif verdict_age_days <= 30:
        freshness = f"{verdict_age_days}d old — recent"
    elif verdict_age_days <= 90:
        freshness = f"{verdict_age_days}d old — STALE; cross-check vs latest earnings + news"
    else:
        freshness = (
            f"{verdict_age_days}d old — VERY STALE; the company has likely "
            "reported earnings since; caveat heavily or request a fresh analysis"
        )

    guidance = (
        f"Today: {today_str}. This is the canonical Dawo Research verdict for "
        f"{sym} (model_version=lead_analyst:v1, run {run_ts_str}). When "
        f"stating our view/target/assessment for {sym}, cite these numbers "
        "directly with the source tag '[Dawo Research · YYYY-MM-DD]'. Use "
        "the bear/base/bull scenarios with probabilities — not a single "
        "point estimate. If the user asks why we differ from consensus, "
        "lead with the variant_perception text. NEVER fabricate alternate "
        "numbers from web search; web_search is for events BEYOND what this "
        "verdict already contains."
    )

    # Base-scenario DCF inputs — always included (even at summary depth) so the
    # interactive valuation panel seeds its sliders from the analyst's real
    # assumptions instead of generic defaults.
    base_assumptions = None
    _psa = cl.get("per_scenario_assumptions")
    if isinstance(_psa, dict) and isinstance(_psa.get("base"), dict):
        _b = _psa["base"]
        base_assumptions = {
            k: _b.get(k) for k in (
                "revenue_cagr", "growth", "ebitda_margin", "margin",
                "wacc", "terminal_growth", "exit_multiple",
            ) if _b.get(k) is not None
        } or None

    out = {
        "type": "get_la_verdict",
        "ok": True,
        "symbol": sym,
        "view": view,
        "conviction_score": conviction,
        "target_low": tr.get("target_low"),
        "target_base": tr.get("target_base"),
        "target_high": tr.get("target_high"),
        "expected_price": cl.get("expected_price"),
        # `upside_pct` is a COLUMN — nothing ever writes it inside target_range,
        # so reading only there returned None on every call. Prefer the column
        # (stored as a fraction; see reasoning_artifact.py).
        "upside_pct": (_r.get("upside_pct") if _r.get("upside_pct") is not None
                       else tr.get("upside_pct")),
        "scenarios": scenarios,
        "base_assumptions": base_assumptions,
        "variant_perception": cl.get("variant_perception"),
        "thesis_one_liner": thesis_one_liner,
        "risk_reward_ratio": cl.get("risk_reward_ratio"),
        "time_to_catalyst_days": cl.get("time_to_catalyst_days"),
        "run_ts": run_ts_str,
        "verdict_age_days": verdict_age_days,
        "freshness": freshness,
        "today": today_str,
        "source": "lead_analyst:v1",
        "guidance": guidance,
    }
    # A3 — verification: the adversarial bear + bull self-check the LA already
    # ran, surfaced so the chat can render "Dawo stress-tested this" (honest
    # framing — where conviction landed, never a fabricated pass/fail). EDGAR
    # citation items only at full depth to keep the summary payload lean.
    if _VERIFICATION_CARD_ENABLED:
        _verif = _verification_block(cl, view, conviction, include_items=(depth in ("full", "deep", "reasoning")))
        if _verif:
            out["verification"] = _verif
    # depth="full" — attach the analyst's REASONING (already persisted in
    # checklist_json) so a deep dive cites the actual case, not just the target.
    if depth in ("full", "deep", "reasoning"):
        out["reasoning"] = _la_reasoning_block(cl)
        # Source/evidence trail — the SAME persisted data the on-screen SourceCard /
        # SourcesIndependencePanel render, passed through so the exported memo can
        # carry a real dated citation appendix ("citations intact"). Null on legacy
        # rows → memo degrades to the citations pool then the static footer.
        out["evidence_ledger_v2"] = cl.get("evidence_ledger_v2")
        out["citations"] = cl.get("citations")
        out["evidence_provenance"] = cl.get("evidence_provenance")
        out["guidance"] += (
            " DEEP DIVE: the `reasoning` block carries the analyst's structured bull/base/bear "
            "cases, quality narrative, methodology, catalysts, per-scenario assumptions, and "
            "caveats — build the analyst note from these (don't just restate the target). Present "
            "BOTH sides, name what would change the view, and flag the caveats by severity."
        )
    return out


_register(
    name="get_la_verdict",
    description=(
        "Read the canonical Dawo Research verdict for a single stock — view "
        "(POSITIVE/NEUTRAL/NEGATIVE), conviction score, bear/base/bull "
        "scenarios with probabilities, expected price, variant_perception "
        "(why we differ from consensus), risk/reward, and time-to-catalyst. "
        "ALWAYS call this FIRST when the user asks about your view, your "
        "target, your assessment, your verdict, or your scenarios for a "
        "specific symbol. Cheap (single DB read). When the verdict is >30d "
        "old, the response includes a staleness caveat — surface it to the "
        "user. NEVER use web_search to override or replace this verdict; "
        "web_search is for events BEYOND what the verdict already contains. "
        "Pass depth='full' for a DEEP DIVE — it adds a `reasoning` block with the "
        "analyst's structured bull/base/bear cases, quality narrative, methodology, "
        "catalysts, per-scenario assumptions, and caveats."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Stock ticker (e.g. AAPL, NVDA)"},
            "depth": {
                "type": "string", "enum": ["summary", "full"],
                "description": "summary (default) = the verdict card; full = also include the analyst's reasoning (cases, quality narrative, methodology, assumptions, caveats). Use 'full' for a deep dive.",
            },
        },
        "required": ["symbol"],
    },
    handler=_get_la_verdict,
)


# ---------------------------------------------------------------------------
# Tool: get_opportunities
# ---------------------------------------------------------------------------

# Session-scoped opportunities snapshot tracking. The curated list legitimately
# re-scores between calls (prices + verdicts refresh), so within one conversation
# the same get_opportunities call can return a different set across turns. Rather
# than freeze the list, we record the user's previous snapshot and compute what
# entered/left, then surface that delta in the tool `note` so the copilot frames
# changes as a data refresh ("CF dropped out of the refreshed list") instead of
# claiming an earlier pick was never there (the CHTR-conversation failure mode).
# Keyed by user_id with a short TTL that approximates a chat session window.
_OPPORTUNITIES_DELTA_ENABLED = os.getenv(
    "ADVISOR_OPPORTUNITIES_DELTA_ENABLED", "1"
).lower() in ("1", "true", "yes")
_OPPORTUNITIES_SNAPSHOT_TTL_S = int(os.getenv("ADVISOR_OPPORTUNITIES_SNAPSHOT_TTL_S", "1800"))
# user_id -> {"ts": float, "symbols": [SYM, ...]}
_opportunities_snapshots: dict[str, dict] = {}


def _track_opportunities_delta(user_id: str | None, opps: list[dict]) -> dict | None:
    """Compare the current opportunities symbol set to the user's previous snapshot
    (within TTL) and return {entered, left, previous} when it changed. Records the
    new snapshot as a side effect. Never raises."""
    if not _OPPORTUNITIES_DELTA_ENABLED or not user_id:
        return None
    try:
        now = time.time()
        cur_syms = [str(o.get("symbol") or "").upper() for o in opps if o.get("symbol")]
        prev = _opportunities_snapshots.get(user_id)
        delta: dict | None = None
        if prev and (now - float(prev.get("ts") or 0)) <= _OPPORTUNITIES_SNAPSHOT_TTL_S:
            prev_syms = prev.get("symbols") or []
            entered = [s for s in cur_syms if s not in prev_syms]
            left = [s for s in prev_syms if s not in cur_syms]
            if entered or left:
                delta = {"entered": entered, "left": left, "previous": prev_syms}
        _opportunities_snapshots[user_id] = {"ts": now, "symbols": cur_syms}
        # Opportunistic prune so the cache can't grow unbounded across users.
        if len(_opportunities_snapshots) > 500:
            cutoff = now - _OPPORTUNITIES_SNAPSHOT_TTL_S
            for k in [k for k, v in _opportunities_snapshots.items() if float(v.get("ts") or 0) < cutoff]:
                _opportunities_snapshots.pop(k, None)
        return delta
    except Exception as e:
        log.debug("opportunities delta tracking failed: %s", e)
        return None


def _get_opportunities_tool(params: dict, user_id: str | None = None) -> dict:
    """Return curated, portfolio-aware investment opportunities.

    D8 (2026-05-21) — when `refresh_stale=True` is passed, triggers a
    fresh Lead Analyst run via ensure_analysis_for_click for every
    listed symbol whose verdict_age_days > 30, then re-reads the
    refreshed verdicts. Used by the advisor when the user query
    contains "revise / latest / fresh / update / today".
    """
    from .opportunities import get_compact_opportunities_for_context

    limit = min(max(int(params.get("limit", 5)), 1), 10)
    refresh_stale = bool(params.get("refresh_stale", False))

    opps = get_compact_opportunities_for_context(
        user_id=user_id, region="us", limit=limit,
    )

    # D8 — refresh-on-revise. Triggers an LA re-run for each stale
    # symbol (verdict_age_days > 30) so the next read reflects the
    # latest data instead of returning the same stale list across turns.
    # The trigger is async (queue.submit) — actual data update lands
    # within minutes; the chat surfaces "refresh kicked off" status so
    # the user knows what's happening.
    refreshed_syms: list[str] = []
    if refresh_stale and opps and user_id:
        try:
            from .analysis_eligibility import ensure_analysis_for_click
            for opp in opps:
                age = opp.get("verdict_age_days")
                sym = opp.get("symbol")
                if not sym or age is None or age <= 30:
                    continue
                try:
                    r = ensure_analysis_for_click(
                        user_id=user_id, symbol=sym, region="us",
                    )
                    if r.get("status") == "pending":
                        refreshed_syms.append(sym)
                except Exception as e:
                    log.debug("get_opportunities refresh %s failed: %s", sym, e)
        except Exception as e:
            log.warning("get_opportunities refresh batch failed: %s", e)

    # Tally freshness summary so the chat can lead with it
    stale_count = sum(1 for o in opps if (o.get("verdict_age_days") or 0) > 30)

    # Detect what entered/left vs the user's previous snapshot this session so the
    # copilot can frame list churn as a data refresh rather than a hallucination.
    list_delta = _track_opportunities_delta(user_id, opps)

    note = (
        "These are portfolio-aware curated opportunities — scored by conviction, "
        "upside potential, and portfolio fit. Not raw screener output."
    )
    if list_delta and (list_delta.get("entered") or list_delta.get("left")):
        delta_parts: list[str] = []
        if list_delta.get("left"):
            delta_parts.append(
                f"{', '.join(list_delta['left'])} dropped out since the earlier list this session"
            )
        if list_delta.get("entered"):
            delta_parts.append(f"{', '.join(list_delta['entered'])} newly entered")
        note += (
            " LIST DELTA vs your earlier snapshot this session: "
            + "; ".join(delta_parts)
            + ". The list re-scores between calls — if you cited any dropped name "
            "earlier, frame it as the list refreshing (a data change), NOT as an "
            "earlier mistake. Treat only the items present in THIS result as current picks."
        )
    if refresh_stale and refreshed_syms:
        note += (
            f" Refresh-on-revise: kicked off fresh Dawo Research runs for "
            f"{len(refreshed_syms)} stale symbol(s): {', '.join(refreshed_syms[:8])}"
            f"{'…' if len(refreshed_syms) > 8 else ''}. Updated targets land within "
            "a few minutes — surface this to the user."
        )
    if stale_count:
        note += (
            f" NOTE: {stale_count} of {len(opps)} items are >30 days stale "
            "(verdict_age_days field) — surface the staleness caveat alongside "
            "their numbers."
        )

    return {
        "type": "opportunities",
        "opportunities": opps,
        "count": len(opps),
        "stale_count": stale_count,
        "refreshed_symbols": refreshed_syms,
        "list_delta": list_delta,
        "note": note,
    }


_register(
    name="get_opportunities",
    description=(
        "Get curated investment opportunities scored for portfolio fit, conviction, "
        "and upside. Use when user asks about ideas, what to buy, investment "
        "opportunities, or when a portfolio review reveals sector gaps. Returns "
        "portfolio-aware picks — not raw screener output. Each item carries "
        "`verdict_age_days` + `verdict_freshness` (fresh/recent/stale); surface "
        "the staleness when items are >30 days old. Pass `refresh_stale=true` "
        "when the user asks for a revised / updated / latest list — triggers "
        "fresh LA runs for stale items so the next call returns updated targets."
    ),
    parameters={
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "Max opportunities to return (default 5, max 10)",
            },
            "refresh_stale": {
                "type": "boolean",
                "description": (
                    "When true, triggers a fresh Dawo Research run for every "
                    "item in the list whose verdict is >30 days old. Use ONLY "
                    "when the user explicitly asks for revised/latest/updated "
                    "results — re-runs are not free (they consume the user's "
                    "research quota). The list returned is still the current "
                    "DB state; refreshed targets land within a few minutes."
                ),
            },
        },
        "required": [],
    },
    handler=_get_opportunities_tool,
)


# ---------------------------------------------------------------------------
# Tool: filing_evidence
# Phase 7.24/Bug 8 follow-up — SEC citations in chat
# ---------------------------------------------------------------------------

def _filing_evidence(params: dict, user_id: str | None = None) -> dict:
    """Return SEC filing-backed evidence for a single symbol — the same
    structured items the Research-card BullBearEvidence component renders.
    Lets the advisor chat cite real 10-K / 10-Q excerpts with accession
    numbers + EDGAR URLs instead of hand-waving.

    Reads the two nightly-extracted tables populated by the weekly
    risk_factors_refresh / opportunities_refresh jobs:
      - filing_risk_factors  → items framed as bear-side evidence (Item 1A)
      - filing_opportunities → items framed as bull-side evidence (Item 7 MD&A)

    Each item: {title, body, category, source_line (e.g. '10-K Item 1A —
    Accession 0000320193-26-...'), source_url (live EDGAR link)}.
    Empty payload is legitimate — many symbols aren't yet covered by the
    weekly extraction. The advisor LLM must NOT fabricate citations when
    the evidence block is empty; it should explicitly say so.
    """
    sym = (params or {}).get("symbol")
    if not sym or not isinstance(sym, str):
        return {"type": "filing_evidence", "ok": False, "error": "symbol required"}
    sym = sym.strip().upper()

    bull_items: list[dict] = []
    bear_items: list[dict] = []
    risks_as_of: str | None = None
    opps_as_of: str | None = None

    try:
        from .risk_factors_engine import get_latest_risks
        from .opportunities_engine import get_latest_opportunities
        from .analyst_tools import _items_from_risks, _items_from_opportunities

        risks = get_latest_risks(sym)
        if risks:
            bear_items = _items_from_risks(risks, sym) or []
            risks_as_of = risks.get("as_of")
        opps = get_latest_opportunities(sym)
        if opps:
            bull_items = _items_from_opportunities(opps, sym) or []
            opps_as_of = opps.get("as_of")
    except Exception as e:
        log.warning("filing_evidence(%s) lookup failed: %s", sym, e)
        return {
            "type": "filing_evidence",
            "ok": False,
            "symbol": sym,
            "error": "Lookup failed",
            "bull_items": [],
            "bear_items": [],
        }

    # D1 (2026-05-20) — surface filing freshness so the chat agent can
    # reason about staleness. Without this the LA / chat treated 18-month-
    # old 10-K risk factors as if they described the present (the
    # AAPL/tariff case). Computed against UTC "today" — same anchor the
    # LA system prompt uses.
    from datetime import datetime as _dt, timezone as _tz
    today_dt = _dt.now(_tz.utc)
    today_str = today_dt.strftime("%Y-%m-%d")

    def _age_days(iso_str: str | None) -> int | None:
        if not iso_str:
            return None
        try:
            d = _dt.fromisoformat(iso_str.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=_tz.utc)
            return max(0, (today_dt - d).days)
        except Exception:
            return None

    risks_age = _age_days(risks_as_of)
    opps_age = _age_days(opps_as_of)

    def _freshness_label(age: int | None) -> str:
        if age is None:
            return "unknown age"
        if age < 90:
            return f"{age}d ago — fresh"
        if age < 270:
            return f"{age}d ago — recent"
        if age < 540:
            return f"{age}d ago — stale; cross-check vs guidance + news"
        return f"{age}d ago — VERY STALE; likely superseded, validate every claim"

    note = (
        f"Today: {today_str}. "
        "Each item's source_line ends with the accession's filing date — use it. "
        "Cite items by source_line and render source_url as a Markdown link. "
        "If both bull_items and bear_items are empty, say no SEC extractions "
        "are on file yet — DO NOT fabricate accession numbers or URLs. "
        "When freshness is 'stale' or 'VERY STALE', explicitly caveat that "
        "the risk/opportunity may have already resolved or evolved; cross-check "
        "against recent earnings and news before letting it drive your view."
    )
    return {
        "type": "filing_evidence",
        "ok": True,
        "symbol": sym,
        "today": today_str,
        "bull_items": bull_items,
        "bear_items": bear_items,
        "bull_filing_as_of": opps_as_of,
        "bull_freshness": _freshness_label(opps_age),
        "bear_filing_as_of": risks_as_of,
        "bear_freshness": _freshness_label(risks_age),
        "citation_guidance": note,
    }


_register(
    name="filing_evidence",
    description=(
        "Return SEC-filing-backed evidence (bull + bear items from Item 7 MD&A "
        "and Item 1A Risk Factors) for a single stock symbol. Each item carries "
        "a real EDGAR accession number and a direct SEC.gov URL. Use whenever "
        "a user asks 'what does the 10-K say about X', 'why is X a risk', "
        "'cite your sources for Y', or whenever you're about to assert a "
        "fact about a specific stock and want to back it up. NEVER fabricate "
        "citations — if this tool returns empty lists, tell the user so "
        "explicitly."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Stock ticker (e.g. 'NVDA', 'AAPL').",
            },
        },
        "required": ["symbol"],
    },
    handler=_filing_evidence,
)


# ---------------------------------------------------------------------------
# Phase 8.1 (2026-05-15) — agentic structural tools.
#
# These five tools don't COMPUTE anything — they're signals from the LLM
# to the frontend that drive the agentic UX: a visible plan, step-by-step
# progress, a synthesis card, user-confirmation prompts, and (separately)
# comparison fan-out.
#
# The handlers are pure pass-throughs — whatever the LLM passes as
# parameters comes back as the tool result, which the SSE pipeline
# delivers to the frontend as a tool_complete event. The frontend
# detects these tool names and routes the result to a dedicated UI
# card (PlanCard / SynthesisCard / ConfirmationCard) instead of the
# generic tool-result fallback.
#
# Day 1 ships: propose_plan, update_plan_step, finalize_analysis.
# Day 2 adds: request_confirmation.
# Day 3 adds: compare_symbols (the only one with real backend work).
# ---------------------------------------------------------------------------


def _passthrough(params: dict, user_id: str | None = None) -> dict:
    """Echo the LLM's params back as the tool result. Used by the
    structural agentic tools whose 'work' happens entirely in the UI."""
    return dict(params)


_register(
    name="propose_plan",
    description=(
        "Emit a visible plan BEFORE running multi-step analysis. Use for "
        "queries that need 3+ tool calls or multi-angle reasoning — e.g. "
        "'walk through what's wrong with my portfolio', 'deep dive on "
        "NVDA', 'should I rebalance?', 'compare A vs B'. Do NOT call for "
        "short factual queries ('what's my Sharpe?'); answer those "
        "directly. Steps must be concrete (4-7), each one discrete piece "
        "of work named for the question it answers ('Check concentration', "
        "'Stress-test the top 3 risks'), NOT a tool name or vague intent.\n"
        "\n"
        "MANDATORY CONTRACT — calling this tool COMMITS YOU to:\n"
        "  • After EACH analytical tool you call, immediately call "
        "    `update_plan_step({index: N, status: 'done'})` with the matching "
        "    step index. If a step covers multiple tools, call update_plan_step "
        "    after the LAST tool of that step.\n"
        "  • When you skip a step (data unavailable, etc.), call "
        "    `update_plan_step({index: N, status: 'skipped', note: '<why>'})` "
        "    and proceed to the next step.\n"
        "  • After the LAST step is done/skipped, call `finalize_analysis` "
        "    with bottom_line + action_items + watch_next + (optional) "
        "    continuation_questions. This ENDS the agentic flow.\n"
        "\n"
        "Failure to follow this contract leaves the user staring at a "
        "plan card with all steps pending ('0/N done') — the UI looks "
        "broken even though the analysis ran. ALWAYS finish what you "
        "started."
    ),
    parameters={
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "Short title summarising what's being analysed (e.g. 'Portfolio review', 'NVDA deep dive', 'NVDA vs AMD vs AVGO comparison').",
            },
            "steps": {
                "type": "array",
                "description": "Ordered list of plan steps. Each step is a short imperative sentence (e.g. 'Check portfolio concentration', 'Run stress scenarios on top 3 risks').",
                "items": {"type": "string"},
                "minItems": 2,
                "maxItems": 8,
            },
        },
        "required": ["title", "steps"],
    },
    handler=_passthrough,
)


_register(
    name="update_plan_step",
    description=(
        "Advance the visible plan's progress as work is done. Call after "
        "completing one of the steps from your most recent `propose_plan`. "
        "`index` is the zero-based index into the plan's steps[]. `status` "
        "is one of: 'running' (started this step), 'done' (completed), "
        "'skipped' (decided not to run this step — note why in your "
        "subsequent prose). Only call between major step boundaries — "
        "you don't need to call it for every tool, just for transitions "
        "between named steps in your plan."
    ),
    parameters={
        "type": "object",
        "properties": {
            "index": {
                "type": "integer",
                "description": "Zero-based index of the step in propose_plan.steps[].",
                "minimum": 0,
            },
            "status": {
                "type": "string",
                "enum": ["running", "done", "skipped"],
                "description": "New status for this step.",
            },
            "note": {
                "type": "string",
                "description": "Optional 1-sentence note shown alongside the step status (e.g. why it was skipped, or a key finding).",
            },
        },
        "required": ["index", "status"],
    },
    handler=_passthrough,
)


_register(
    name="ask_user",
    description=(
        "Ask the user a question. Two flavors, controlled by whether "
        "you provide `suggested_replies`:\n"
        "\n"
        "  (1) OPEN QUESTION — omit `suggested_replies`. Use when you "
        "need information only the user has and the answer space is "
        "genuinely open. Examples: 'What's your target return for the "
        "next 3 years?', 'Are there positions you can't sell for tax "
        "reasons?', 'How much new cash are you adding?'. The user "
        "types a free-text reply in the chat input.\n"
        "\n"
        "  (2) MULTIPLE CHOICE — provide 2-4 `suggested_replies`. Use "
        "for disambiguation, expensive-operation gates, or plan-deviation "
        "check-ins where a small fixed set of answers covers the space. "
        "Examples: 'Which tech basket — MAANG or QQQ-style?' with "
        "options ['MAANG only', 'Broader QQQ-style', 'Top 5 by mkt cap']. "
        "Clicking a chip sends that text as the user's reply.\n"
        "\n"
        "After calling this tool, END your turn — the user's reply "
        "becomes the next user message and your following turn picks "
        "up from there. Do NOT use this for trivial 'are you sure?' "
        "gates or to soften delivery of bad-news analyses. Reserve for "
        "genuine information gaps or ambiguity that would otherwise "
        "force you to assume."
    ),
    parameters={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "The question to ask. 1-2 sentences. Be specific.",
            },
            "suggested_replies": {
                "type": "array",
                "description": "Optional. 2-4 short reply labels the user can tap to answer quickly. Omit when the question is genuinely open-ended. The label text becomes the natural-language reply on click.",
                "items": {"type": "string"},
                "maxItems": 4,
            },
            "rationale": {
                "type": "string",
                "description": "Optional 1-sentence explanation of why you're asking (e.g. 'Your answer changes which screener bucket to run.').",
            },
        },
        "required": ["question"],
    },
    handler=_passthrough,
)


_REVIEW_ACTIONS = {
    "add_question",
    "add_priority",
    "add_commitment",
    "add_note",
    "mark_item_discussed",
    "mark_item_deferred",
    "mark_item_done",
    "record_outcome",
}


def _propose_review_action(params: dict, user_id: str | None = None) -> dict:
    """Return a bounded proposal for explicit confirmation in the client.

    This tool never writes review data. The browser renders a confirmation card
    and uses the authenticated review API only after the user approves it.
    """
    action = str(params.get("action") or "").strip()
    review_id = str(params.get("review_id") or "").strip()[:120]
    if action not in _REVIEW_ACTIONS:
        raise ValueError("unsupported review action")
    if not review_id:
        raise ValueError("review_id is required")

    result: dict[str, Any] = {
        "type": "review_action_proposal",
        "action": action,
        "review_id": review_id,
    }
    limits = {
        "item_id": 120,
        "title": 240,
        "detail": 1200,
        "due_at": 40,
        "outcome_summary": 1200,
        "reason": 400,
    }
    for key, limit in limits.items():
        value = params.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = value.strip()[:limit]
    owner = str(params.get("owner_role") or "").strip()
    if owner in {"client", "adviser", "shared"}:
        result["owner_role"] = owner
    if action.startswith("mark_item_") and not result.get("item_id"):
        raise ValueError("item_id is required for an item status change")
    return result


_register(
    name="propose_review_action",
    description=(
        "Prepare ONE user-confirmed change to the active wealth-review workspace. "
        "Only call when ACTIVE WEALTH REVIEW CONTEXT is present and the user has "
        "asked to capture, add, save, mark, defer, or record something. This tool "
        "DOES NOT write data: it renders a confirmation card. Use the exact review_id "
        "and item_id from context. Never invent IDs. Keep the title short and useful."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": sorted(_REVIEW_ACTIONS),
            },
            "review_id": {"type": "string"},
            "item_id": {"type": "string"},
            "title": {"type": "string"},
            "detail": {"type": "string"},
            "owner_role": {"type": "string", "enum": ["client", "adviser", "shared"]},
            "due_at": {"type": "string"},
            "outcome_summary": {"type": "string"},
            "reason": {"type": "string"},
        },
        "required": ["action", "review_id"],
    },
    handler=_propose_review_action,
)


_register(
    name="compare_symbols",
    description=(
        "Compare 2-8 symbols across one or more analytical dimensions. "
        "The tool runs per-symbol research IN PARALLEL (one thread per "
        "symbol) and returns a structured matrix the frontend renders "
        "as a comparison card. Dimensions:\n"
        "  • 'quality'    — forensic_check + peer_comparison (ROIC, margins, accruals)\n"
        "  • 'valuation'  — valuation_deep_dive + peer_comparison (multiples)\n"
        "  • 'momentum'   — estimate_momentum (consensus revisions)\n"
        "  • 'risk'       — forensic_check (Altman Z, leverage)\n"
        "Call this for queries like 'compare NVDA / AMD / AVGO across "
        "quality, valuation, momentum'. Max 8 symbols per call; "
        "specify at least 1 dimension. For a quick relative RANK of many "
        "names on a single metric, prefer rank_symbols."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbols": {
                "type": "array",
                "description": "Ticker symbols to compare. Max 8. Lowercase or uppercase ok.",
                "items": {"type": "string"},
                "minItems": 2,
                "maxItems": 8,
            },
            "dimensions": {
                "type": "array",
                "description": "Analytical dimensions. Default: ['quality', 'valuation'] when omitted.",
                "items": {
                    "type": "string",
                    "enum": ["quality", "valuation", "momentum", "risk"],
                },
                "maxItems": 4,
            },
        },
        "required": ["symbols"],
    },
    handler=lambda params, user_id=None: _compare_symbols(params, user_id),
)


def _compare_symbols(params: dict, user_id: str | None = None) -> dict:
    """Fan out per-symbol research across N symbols in parallel.

    Each symbol gets its own thread that runs the relevant per-symbol
    tools for the requested dimensions, then aggregates into a single
    {symbol: {dimension: tool_results}} matrix the frontend renders
    as a comparison card.

    Hard bounds:
      - Max 4 symbols (silently truncates extras)
      - Default dimensions ['quality', 'valuation'] when none specified
      - 90s aggregate timeout — partial results returned on timeout
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    raw_symbols = params.get("symbols") or []
    if not isinstance(raw_symbols, list):
        return {"type": "compare_symbols", "error": "symbols must be a list"}
    symbols = [str(s).strip().upper() for s in raw_symbols if str(s).strip()]
    symbols = list(dict.fromkeys(symbols))[:8]  # dedupe + cap at 8
    if len(symbols) < 2:
        return {
            "type": "compare_symbols",
            "error": "Need at least 2 distinct symbols to compare.",
        }

    raw_dims = params.get("dimensions") or ["quality", "valuation"]
    if not isinstance(raw_dims, list):
        raw_dims = ["quality", "valuation"]
    valid_dims = {"quality", "valuation", "momentum", "risk"}
    dimensions = [d for d in raw_dims if d in valid_dims][:4] or ["quality", "valuation"]

    # Per-dimension tool plan. Each entry is (tool_name, params_builder).
    # The frontend CompareResultCard reads these results. Only tools the
    # card actually distills are listed — peer_comparison was dropped (the
    # card never read it and it added a slow, often-empty call per symbol),
    # and momentum now reads valuation_deep_dive's price_snapshot since
    # estimate_momentum is a portfolio-level tool (returns `holdings`, no
    # per-symbol momentum). valuation_deep_dive carries fwd P/E, EV/EBITDA,
    # the analyst target range, and the 52-week price snapshot, so it feeds
    # both the valuation and momentum cells off a single (deduped) call.
    dim_tools: dict[str, list[tuple[str, dict]]] = {
        "quality": [
            ("forensic_check", {"symbol": None}),
        ],
        "valuation": [
            ("valuation_deep_dive", {"symbol": None}),
        ],
        "momentum": [
            ("valuation_deep_dive", {"symbol": None}),
        ],
        "risk": [
            ("forensic_check", {"symbol": None}),
        ],
    }

    def _research_symbol(sym: str) -> dict:
        """Run all required tools for one symbol, dedup across dimensions
        so a tool shared by multiple dimensions (forensic_check across
        quality+risk, valuation_deep_dive across valuation+momentum) isn't
        called twice."""
        # Collect unique (tool_name, params) keys needed for this symbol.
        needed: dict[str, dict] = {}
        for dim in dimensions:
            for tool_name, _ in dim_tools.get(dim, []):
                needed[tool_name] = {"symbol": sym}
        # Execute serially within the symbol (already parallelized
        # across symbols via the outer ThreadPoolExecutor).
        results: dict[str, Any] = {}
        for tool_name, p in needed.items():
            try:
                out = run_tool(tool_name, p, user_id=user_id)
                # run_tool wraps in {ok, tool, result|error}; unwrap.
                results[tool_name] = out.get("result") if out.get("ok") else {"error": out.get("error")}
            except Exception as e:
                log.warning("compare_symbols(%s.%s) failed: %s", sym, tool_name, e)
                results[tool_name] = {"error": str(e)}
        return {"symbol": sym, "tools": results}

    # Fan out across symbols. ThreadPoolExecutor here because run_tool
    # is sync; we want parallel I/O on the per-tool DB / FMP calls.
    per_symbol: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=min(len(symbols), 4)) as pool:
        futures = {pool.submit(_research_symbol, sym): sym for sym in symbols}
        try:
            for fut in as_completed(futures, timeout=90):
                sym = futures[fut]
                try:
                    per_symbol[sym] = fut.result(timeout=30)
                except Exception as e:
                    log.warning("compare_symbols sub-agent %s failed: %s", sym, e)
                    per_symbol[sym] = {"symbol": sym, "error": str(e), "tools": {}}
        except Exception as e:
            log.warning("compare_symbols aggregate timeout/error: %s", e)

    # Fill in any symbols that didn't finish in time so the frontend
    # still renders a row for them.
    for sym in symbols:
        if sym not in per_symbol:
            per_symbol[sym] = {"symbol": sym, "error": "timed out", "tools": {}}

    return {
        "type": "compare_symbols",
        "symbols": symbols,
        "dimensions": dimensions,
        "per_symbol": per_symbol,
    }


_register(
    name="finalize_analysis",
    description=(
        "Wrap up a multi-step analysis with a structured conclusion. Call "
        "AFTER all plan steps are done (status='done' or 'skipped'). The "
        "synthesis card the frontend renders has three slots: "
        "`bottom_line` (1-2 sentences capturing the headline verdict), "
        "`action_items` (2-4 concrete steps the user can take, written "
        "as actions: 'Trim AAPL from 12% to 8%', not 'Consider trimming'), "
        "and `watch_next` (1-2 signals to monitor that would shift the "
        "view, e.g. 'Q2 guidance, mid-July'). Do NOT call this for short "
        "factual responses — only when a plan was emitted via propose_plan."
    ),
    parameters={
        "type": "object",
        "properties": {
            "bottom_line": {
                "type": "string",
                "description": "1-2 sentence headline verdict. Lead with what the user should walk away knowing.",
            },
            "action_items": {
                "type": "array",
                "description": "2-4 concrete actions the user can take. Use imperative verbs ('Trim', 'Add', 'Hold', 'Monitor', 'Hedge').",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 6,
            },
            "watch_next": {
                "type": "array",
                "description": "1-2 signals that would materially shift the view (e.g. 'Q2 guidance, mid-July', 'CPI release, May 14').",
                "items": {"type": "string"},
                "maxItems": 4,
            },
            "continuation_questions": {
                "type": "array",
                "description": "Optional. 2-4 natural follow-up questions the user might ask next. Frontend can render as clickable chips.",
                "items": {"type": "string"},
                "maxItems": 4,
            },
        },
        "required": ["bottom_line", "action_items"],
    },
    handler=_passthrough,
)


# ===========================================================================
# Research-agent upgrade (2026-06-02) — symbol_intel + recall_prior_work +
# refresh_la_verdict.
#
# symbol_intel is the single-symbol analogue of compare_symbols: ONE tool that
# fans out over a typed `signals[]` list and returns a compact, freshness-
# stamped bundle, instead of ~10 thin per-signal tools (which would push the
# registry 31→41 and degrade tool-selection). All fetchers return dict|None
# (or list) and never raise; every block carries an `as_of`/`age_days`/
# `freshness` triple and degrades to {available: false} when data is absent.
#
# Gated by COPILOT_SYMBOL_INTEL_ENABLED (default on); when off the tools never
# enter the registry, so the matching prompt section in advisor.py is the only
# other thing to toggle.
# ===========================================================================
from datetime import datetime as _dt_intel, timezone as _tz_intel

_SYMBOL_INTEL_ENABLED = os.getenv("COPILOT_SYMBOL_INTEL_ENABLED", "1").lower() in ("1", "true", "yes")


def _intel_iso(val) -> str | None:
    if val is None:
        return None
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


def _intel_age_days(val) -> int | None:
    """Whole days between an ISO/date/datetime value and UTC today. None when
    unparseable. Shared freshness convention across every intel block."""
    if val is None:
        return None
    try:
        s = val.isoformat() if hasattr(val, "isoformat") else str(val)
        s = s.strip().replace("Z", "+00:00")
        try:
            d = _dt_intel.fromisoformat(s)
        except ValueError:
            d = _dt_intel.strptime(s[:10], "%Y-%m-%d")
        if d.tzinfo is None:
            d = d.replace(tzinfo=_tz_intel.utc)
        return max(0, (_dt_intel.now(_tz_intel.utc) - d).days)
    except Exception:
        return None


def _intel_freshness(age_days: int | None) -> str:
    if age_days is None:
        return "as-of date unknown"
    if age_days <= 7:
        return f"{age_days}d old — fresh"
    if age_days <= 45:
        return f"{age_days}d old — recent"
    if age_days <= 120:
        return f"{age_days}d old — STALE; cross-check vs latest earnings/news"
    return f"{age_days}d old — VERY STALE; likely superseded"


def _dir(v) -> str:
    return "up" if isinstance(v, (int, float)) and v > 0 else "down" if isinstance(v, (int, float)) and v < 0 else "flat"


# ── per-signal compactors (trim source dict → decision-relevant fields) ──────

def _compact_consensus(raw: dict) -> dict:
    as_of = raw.get("ratings_fetched_at")
    age = _intel_age_days(as_of)
    rev = raw.get("revision_momentum_90d")
    return {
        "available": True, "as_of": _intel_iso(as_of), "age_days": age, "freshness": _intel_freshness(age),
        "rating_dist": {"buy": raw.get("buy_count") or 0, "hold": raw.get("hold_count") or 0, "sell": raw.get("sell_count") or 0},
        "num_analysts": raw.get("num_analysts"),
        "target_low": raw.get("sell_side_pt_low"), "target_mean": raw.get("sell_side_pt_mean"), "target_high": raw.get("sell_side_pt_high"),
        "target_dispersion": raw.get("sell_side_dispersion"),
        # Analyst-agreement signal (answers "do analysts agree on X" for any
        # researched ticker, not just holdings — estimate_momentum is holdings-only).
        "eps_dispersion": raw.get("eps_dispersion"),
        "dispersion_signal": raw.get("dispersion_signal"),
        "consensus_conviction": raw.get("consensus_conviction"),
        "revision_momentum_90d": rev, "revision_direction": _dir(rev),
        "rating_momentum_90d": raw.get("rating_momentum_90d"),
        "beat_rate_8q": raw.get("beat_rate_8q"), "beat_streak": raw.get("beat_streak"),
    }


def _compact_insider(raw: dict) -> dict:
    age = _intel_age_days(raw.get("run_ts"))
    return {
        "available": True, "as_of": _intel_iso(raw.get("run_ts")), "age_days": age, "freshness": _intel_freshness(age),
        "net_buy_90d_usd": raw.get("net_buy_90d_usd"), "net_buy_180d_usd": raw.get("net_buy_180d_usd"),
        "exec_buy_count": raw.get("exec_buy_count"), "exec_sell_count": raw.get("exec_sell_count"),
        "director_buy_count": raw.get("director_buy_count"),
        "cluster_buy_flag": raw.get("cluster_buy_flag"), "cluster_buy_count": raw.get("cluster_buy_count"),
        "buy_sell_ratio": raw.get("buy_sell_ratio"),
        "major_holder_entry": raw.get("major_holder_entry"), "major_holder_exit": raw.get("major_holder_exit"),
    }


def _compact_institutional(raw: dict) -> dict:
    as_of = raw.get("as_of") or raw.get("filing_date")
    age = _intel_age_days(as_of)
    holders = []
    for h in (raw.get("top_holders") or [])[:5]:
        holders.append({"name": h.get("institution_name"), "shares": h.get("shares"),
                        "pct": h.get("pct") or h.get("portfolio_pct"),
                        "qoq_change": h.get("qoq_change") or h.get("change_shares")})
    ncp = raw.get("net_change_pct")
    return {
        "available": True, "as_of": _intel_iso(as_of), "age_days": age, "freshness": _intel_freshness(age),
        "holder_count": raw.get("holder_count"), "net_change_pct": ncp,
        "net_flow_direction": "accumulating" if isinstance(ncp, (int, float)) and ncp > 0 else "distributing" if isinstance(ncp, (int, float)) and ncp < 0 else "flat",
        "top_holders": holders,
    }


def _compact_short(raw: dict) -> dict:
    as_of = raw.get("settlement_date")
    age = _intel_age_days(as_of)
    chg = raw.get("change_pct")
    return {
        "available": True, "as_of": _intel_iso(as_of), "age_days": age, "freshness": _intel_freshness(age),
        "short_pct_of_shares": raw.get("pct_of_shares_outstanding"),
        "days_to_cover": raw.get("days_to_cover"),
        "change_pct_vs_prior": chg, "trend": "rising" if isinstance(chg, (int, float)) and chg > 0 else "falling" if isinstance(chg, (int, float)) and chg < 0 else "flat",
    }


def _compact_short_seller(raw: dict) -> dict:
    age = _intel_age_days(raw.get("most_recent_at"))
    reports = []
    for r in (raw.get("reports") or [])[:3]:
        reports.append({"firm": r.get("firm"), "date": _intel_iso(r.get("published_at")),
                        "title": (r.get("title") or "")[:160], "url": r.get("url")})
    return {
        "available": True, "as_of": _intel_iso(raw.get("most_recent_at")), "age_days": age, "freshness": _intel_freshness(age),
        "report_count": raw.get("count"), "firms": raw.get("firms"), "reports": reports,
    }


def _compact_transcript(raw: dict) -> dict:
    as_of = raw.get("call_date")
    age = _intel_age_days(as_of)
    fg = raw.get("forward_guidance") or {}
    conf = raw.get("confidence_signals") or {}
    qna = []
    for q in (raw.get("qna_concerns") or [])[:3]:
        if isinstance(q, dict):
            qna.append(str(q.get("concern") or q.get("topic") or q.get("question") or q)[:140])
        else:
            qna.append(str(q)[:140])
    return {
        "available": True, "as_of": _intel_iso(as_of), "age_days": age, "freshness": _intel_freshness(age),
        "quarter": raw.get("quarter_label"),
        "guidance_direction": fg.get("direction") or fg.get("revenue_direction"),
        "guidance_magnitude": fg.get("magnitude"),
        "management_tone": conf.get("tone") or conf.get("confidence"),
        "hedging_flags": conf.get("hedging_count") or conf.get("hedging_flags"),
        "key_qa_concerns": qna,
        "summary": (raw.get("summary") or "")[:280] or None,
    }


def _compact_segments(raw) -> dict:
    segs = []
    for s in (raw or [])[:6]:
        segs.append({"name": s.get("name"), "revenue": s.get("current_revenue"),
                     "pct_of_revenue": s.get("fraction_of_revenue"),
                     "cagr_3y": s.get("cagr_3y") or s.get("cagr"), "fy": s.get("fy")})
    return {"available": True, "segments": segs} if segs else {"available": False}


def _compact_news(raw: dict) -> dict:
    windows = raw.get("windows") or {}
    w = windows.get(30) or windows.get("30") or {}
    sev_max = None
    bysev = (w.get("by_severity") if isinstance(w, dict) else {}) or {}
    for s in ("severe", "high", "medium", "low"):
        if bysev.get(s):
            sev_max = s
            break
    return {
        "available": True, "as_of": None, "freshness": "rolling 30/90d window",
        "window_days": 30, "event_count_30d": w.get("n") if isinstance(w, dict) else None,
        "severity_max": sev_max, "sentiment_trend": raw.get("trend"),
        "net_sentiment_pct": raw.get("net_sentiment_pct"),
        "notable": (raw.get("notable") or [])[:3],
    }


def _compact_guidance(raw: dict) -> dict:
    as_of = raw.get("as_of")
    age = _intel_age_days(as_of)
    return {
        "available": True, "as_of": _intel_iso(as_of), "age_days": age, "freshness": _intel_freshness(age),
        "quarters_analyzed": raw.get("n_quarters_analyzed"),
        "hits": raw.get("hits_count"), "misses": raw.get("misses_count"),
        "over_promise_count": raw.get("over_promise_count"), "sandbag_count": raw.get("sandbag_count"),
        "credibility_score": raw.get("credibility_score"), "credibility_band": raw.get("band"),
        "summary": (raw.get("summary") or "")[:240] or None,
    }


def _compact_pdufa(raw) -> dict:
    items = []
    for p in (raw or [])[:5]:
        items.append({"drug": p.get("drug_name"), "indication": p.get("indication"),
                      "pdufa_date": p.get("pdufa_date"), "drug_type": p.get("drug_type"),
                      "source_url": p.get("source_url")})
    return {"available": True, "catalysts": items} if items else {"available": False}


# ── fetch wrappers (lazy import; each returns dict|None|list, never raises) ──

def _f_consensus(sym):
    from .consensus_engine import fetch_consensus_signals
    return fetch_consensus_signals(sym)


def _f_insider(sym):
    from .insider_engine import fetch_insider_signals
    return fetch_insider_signals(sym)


def _f_institutional(sym):
    from .institutional_engine import fetch_institutional_signal
    return fetch_institutional_signal(sym)


def _f_short(sym):
    from .short_interest import fetch_short_interest_signal
    return fetch_short_interest_signal(sym)


def _f_short_seller(sym):
    from .short_seller_engine import fetch_short_seller_signal
    return fetch_short_seller_signal(sym)


def _f_transcript(sym):
    from .transcript_extraction import get_latest_transcript_signals
    return get_latest_transcript_signals(sym)


def _f_segments(sym):
    from .segment_engine import get_segment_historicals
    return get_segment_historicals(sym)


def _f_news(sym):
    from .news_momentum import get_news_momentum
    return get_news_momentum(sym)


def _f_guidance(sym):
    from .guidance_consistency_engine import fetch_guidance_consistency
    return fetch_guidance_consistency(sym)


def _f_pdufa(sym):
    from .pdufa_engine import fetch_pdufa_for_symbol
    return fetch_pdufa_for_symbol(sym)


# signal -> (fetch, compact). Module-level so compare_symbols could reuse them.
_INTEL_MAP = {
    "consensus": (_f_consensus, _compact_consensus),
    "insider": (_f_insider, _compact_insider),
    "institutional": (_f_institutional, _compact_institutional),
    "short": (_f_short, _compact_short),
    "short_seller": (_f_short_seller, _compact_short_seller),
    "transcript": (_f_transcript, _compact_transcript),
    "segments": (_f_segments, _compact_segments),
    "news": (_f_news, _compact_news),
    "guidance": (_f_guidance, _compact_guidance),
    "pdufa": (_f_pdufa, _compact_pdufa),
}
_INTEL_VALID = set(_INTEL_MAP)
_INTEL_CORE = ("consensus", "insider", "transcript", "news")


def _symbol_intel(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").strip().upper()
    if not symbol:
        return {"type": "symbol_intel", "error": "symbol required"}
    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {"type": "symbol_intel", "symbol": symbol, "is_etf": True,
                "message": f"{symbol} is an ETF — these signals are equity-only; use etf_analysis for holdings/exposure."}
    requested = params.get("signals") or list(_INTEL_CORE)
    signals = [s for s in dict.fromkeys(requested) if s in _INTEL_VALID] or list(_INTEL_CORE)

    def _one(sig: str):
        fetch, compact = _INTEL_MAP[sig]
        try:
            raw = fetch(symbol)
        except Exception as e:
            log.warning("symbol_intel %s/%s fetch failed: %s", symbol, sig, e)
            raw = None
        try:
            return sig, (compact(raw) if raw else {"available": False})
        except Exception as e:
            log.warning("symbol_intel %s/%s compact failed: %s", symbol, sig, e)
            return sig, {"available": False}

    results: dict[str, Any] = {}
    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=min(len(signals), 4)) as ex:
        futs = {ex.submit(_one, s): s for s in signals}
        try:
            for f in as_completed(futs, timeout=30):
                sig, block = f.result()
                results[sig] = block
        except Exception:
            for s in signals:
                results.setdefault(s, {"available": False, "note": "timed out"})

    return {
        "type": "symbol_intel", "symbol": symbol,
        "today": _dt_intel.now(_tz_intel.utc).strftime("%Y-%m-%d"),
        "signals": results,
        "citation_guidance": (
            "Cite each claim with its signal + as_of date (e.g. 'Vanguard added 4% QoQ "
            "[institutional · 2026-03-31]'). Blocks with available=false mean NO data on file — "
            "say so plainly, never fabricate. Caveat any block flagged STALE/VERY STALE. These are "
            "supplementary signals — for valuation/targets use valuation_deep_dive / get_la_verdict."
        ),
    }


def _recall_prior_work(params: dict, user_id: str | None = None) -> dict:
    """Surface accumulated knowledge + the user's prior living thesis for a
    symbol so the agent has continuity across conversations."""
    symbol = (params.get("symbol") or "").strip().upper()
    if not symbol:
        return {"type": "recall_prior_work", "error": "symbol required"}
    out: dict[str, Any] = {"type": "recall_prior_work", "symbol": symbol, "available": False}
    try:
        from .knowledge_base import get_knowledge_summary
        kb = get_knowledge_summary(symbol) or {}
        if (kb.get("total_active") or 0) > 0:
            out["available"] = True
            out["knowledge"] = {"count": kb.get("total_active"), "by_type": kb.get("by_type"),
                                "last_updated": _intel_iso(kb.get("last_updated"))}
    except Exception as e:
        log.warning("recall_prior_work kb(%s) failed: %s", symbol, e)
    try:
        if user_id:
            from .thesis_manager import fetch_thesis
            th = fetch_thesis(symbol, user_id)
            if th:
                out["available"] = True
                out["prior_thesis"] = {
                    "view": th.get("view"), "conviction": th.get("conviction"),
                    "as_of": _intel_iso(th.get("updated_at") or th.get("created_at")),
                    "one_liner": (th.get("thesis_one_liner") or th.get("summary") or "")[:200] or None,
                }
    except Exception as e:
        log.warning("recall_prior_work thesis(%s) failed: %s", symbol, e)
    out["guidance"] = ("Use to anchor continuity ('When we last reviewed X on <date> we flagged …'). "
                       "If available=false, we have no prior work on file — start fresh, don't invent history.")
    return out


def _refresh_la_verdict(params: dict, user_id: str | None = None) -> dict:
    """Trigger a fresh Lead Analyst run for a stale/uncovered symbol. Async —
    numbers land in minutes, NOT this turn."""
    symbol = (params.get("symbol") or "").strip().upper()
    if not symbol:
        return {"type": "refresh_la_verdict", "error": "symbol required"}
    try:
        from .analysis_eligibility import ensure_analysis_for_click
        res = ensure_analysis_for_click(user_id or "default", symbol) or {}
        status = res.get("status")
        if status == "ready":
            msg = f"{symbol} already has fresh analysis on file — read it with get_la_verdict."
        elif status == "pending":
            msg = (f"Kicked off a fresh Dawo Research run for {symbol}. Updated numbers land in a few "
                   f"minutes — NOT available this turn; tell the user to check back shortly.")
        else:
            reason = res.get("reason")
            if reason == "starter_quota":
                msg = f"Couldn't refresh {symbol}: daily research limit reached. Suggest upgrading to Pro for unlimited."
            else:
                msg = f"Couldn't refresh {symbol} ({reason or 'unavailable'})."
        return {"type": "refresh_la_verdict", "symbol": symbol, "status": status, "detail": res, "message": msg}
    except Exception as e:
        log.warning("refresh_la_verdict(%s) failed: %s", symbol, e)
        return {"type": "refresh_la_verdict", "symbol": symbol, "status": "error", "message": str(e)}


if _SYMBOL_INTEL_ENABLED:
    _register(
        name="symbol_intel",
        description=(
            "Pull supplementary signals for ONE stock and return a compact, freshness-stamped bundle. "
            "Signals: insider (Form 4 net buys/sells, clustering), institutional (13F top holders, QoQ flow), "
            "consensus (analyst ratings dist, price targets, revision trend, AND analyst agreement / EPS dispersion — "
            "use for 'do analysts agree on X'), short (FINRA short %, days-to-cover), "
            "short_seller (Hindenburg/Muddy Waters reports), transcript (guidance direction, mgmt tone/hedging, Q&A), "
            "segments (revenue by product/geo), news (event count/severity/sentiment trend), guidance (beat/miss vs own "
            "guidance, credibility), pdufa (biotech FDA catalyst dates). Omit `signals` for the CORE set "
            "[consensus, insider, transcript, news]. Request only what the question needs — 'who's buying X' → "
            "[insider, institutional]; 'is the short/bear thesis credible' → [short, short_seller]; 'guidance trend' → "
            "[transcript, guidance, consensus]. NOT for valuation/targets/forensics (use valuation_deep_dive, "
            "forensic_check, get_la_verdict). ETFs rejected (use etf_analysis). Cite each block's as_of; "
            "available=false means no data — never fabricate."
        ),
        parameters={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Stock ticker"},
                "signals": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(_INTEL_VALID)},
                    "description": "Which signal blocks to fetch. Omit for the core set [consensus, insider, transcript, news].",
                },
            },
            "required": ["symbol"],
        },
        handler=_symbol_intel,
    )
    _register(
        name="recall_prior_work",
        description=(
            "Recall what Dawo has previously concluded about a stock — accumulated knowledge-base notes and the user's "
            "prior living thesis (view/conviction/as_of). Use for continuity questions ('what did we conclude about NVDA "
            "last week', 'has our view changed'). Returns available=false when there's no prior work on file. NOT a "
            "market-data tool (use symbol_intel) and NOT the current verdict (use get_la_verdict)."
        ),
        parameters={
            "type": "object",
            "properties": {"symbol": {"type": "string", "description": "Stock ticker"}},
            "required": ["symbol"],
        },
        handler=_recall_prior_work,
    )
    _register(
        name="refresh_la_verdict",
        description=(
            "Trigger a FRESH Dawo Research run for a symbol whose verdict is stale (>30d) or missing. Async — the updated "
            "numbers land in a few minutes, NOT in this turn, so never present them as current. Returns status "
            "ready | pending | blocked. Use only after get_la_verdict shows a stale/absent verdict AND the user wants "
            "current numbers. Consumes a Starter research credit (returns blocked/starter_quota if exhausted)."
        ),
        parameters={
            "type": "object",
            "properties": {"symbol": {"type": "string", "description": "Stock ticker"}},
            "required": ["symbol"],
        },
        handler=_refresh_la_verdict,
    )


# ---------------------------------------------------------------------------
# Phase-8 capability tools — make the cross-entity signals (advanced technicals,
# supply-chain map, superinvestor 13F) directly callable by the analyst in chat.
# Read fns were previously reachable only by the LA pipeline + frontend bundle.
# ---------------------------------------------------------------------------

def _advanced_technicals(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").strip().upper()
    if not symbol:
        return {"type": "advanced_technicals", "error": "symbol required"}
    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {"type": "advanced_technicals", "symbol": symbol, "is_etf": True,
                "message": f"{symbol} is an ETF — use etf_analysis."}
    try:
        from ..data.market_data import fetch_daily_history, compute_price_signals
        hist = fetch_daily_history(symbol, lookback_days=400, region="us")
        ps = compute_price_signals(hist) if hist else {"available": False}
    except Exception as e:
        log.warning("advanced_technicals(%s) failed: %s", symbol, e)
        return {"type": "advanced_technicals", "symbol": symbol, "available": False, "error": str(e)}
    if not ps or ps.get("available") is False:
        return {"type": "advanced_technicals", "symbol": symbol, "available": False,
                "message": f"No recent price history to compute technicals for {symbol}."}
    keys = ("rsi_14", "ma50", "ma200", "ma_cross", "price_above_sma200", "macd_signal_str",
            "bb_pct_b", "bb_squeeze", "obv_trend", "obv_divergence", "stoch_k", "stoch_signal",
            "volume_climax", "pivot", "pivot_s1", "pivot_r1", "volume_ratio_20d",
            "price_momentum_1m", "price_momentum_3m", "price_momentum_6m", "price_momentum_12m",
            "high_52w", "low_52w", "drawdown_52w")
    out = {k: ps.get(k) for k in keys if ps.get(k) is not None}
    out.update({
        "type": "advanced_technicals", "symbol": symbol, "available": True,
        "interpretation_guidance": (
            "Plain-English read: RSI>70 overbought / <30 oversold; ma_cross golden=bullish / death=bearish; "
            "macd bullish_cross/bearish_cross; bb_squeeze=low-volatility coiling; stoch_signal overbought/oversold; "
            "obv_divergence=price/volume disagree (caution). Summarize the net technical setup."),
    })
    return out


def _supply_chain_map(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").strip().upper()
    if not symbol:
        return {"type": "supply_chain_map", "error": "symbol required"}
    from .etf_constituents_engine import is_etf
    if is_etf(symbol):
        return {"type": "supply_chain_map", "symbol": symbol, "is_etf": True,
                "message": f"{symbol} is an ETF — supply-chain mapping is equity-only."}
    try:
        from .supply_chain_engine import get_concentration_summary, get_latest_supply_chain
        summ = get_concentration_summary(symbol)
        edges = get_latest_supply_chain(symbol) or []
    except Exception as e:
        log.warning("supply_chain_map(%s) failed: %s", symbol, e)
        return {"type": "supply_chain_map", "symbol": symbol, "available": False, "error": str(e)}
    if not summ:
        return {"type": "supply_chain_map", "symbol": symbol, "available": False,
                "message": f"No customer/supplier disclosures extracted for {symbol} yet."}

    def _party(rel):
        return [{"name": e.get("counterparty_name"), "symbol": e.get("counterparty_symbol"),
                 "concentration_pct": e.get("concentration_pct")}
                for e in edges if e.get("relation_type") == rel][:10]

    return {
        "type": "supply_chain_map", "symbol": symbol, "available": True,
        "concentration_risk": summ.get("concentration_risk"),
        "top3_customer_pct": summ.get("top3_customer_pct"),
        "top_customer_name": summ.get("top_customer_name"),
        "customer_count": summ.get("customer_count"),
        "supplier_count": summ.get("supplier_count"),
        "single_source_count": summ.get("single_source_count"),
        "customers": _party("customer"),
        "suppliers": _party("supplier"),
        "as_of": edges[0].get("as_of") if edges else None,
        "source_note": "Extracted from the latest 10-K/20-F (Item 1 Business / 1A Risk Factors / 7 MD&A).",
    }


def _superinvestor_holdings(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").strip().upper()
    investor = (params.get("investor") or "").strip()
    from .superinvestor_engine import fetch_superinvestor_signal, fetch_investor_portfolio
    # Reverse view: what does a famous investor hold?
    if investor:
        try:
            from ..db import get_engine
            from sqlalchemy import text
            with get_engine().connect() as conn:
                row = conn.execute(text(
                    "SELECT cik, name FROM superinvestor_filers "
                    "WHERE LOWER(name) LIKE :q OR LOWER(slug) LIKE :q LIMIT 1"
                ), {"q": f"%{investor.lower()}%"}).fetchone()
            if not row:
                return {"type": "superinvestor_holdings", "investor": investor, "available": False,
                        "message": f"'{investor}' isn't in the tracked superinvestor list."}
            port = fetch_investor_portfolio(row[0])
            if not port:
                return {"type": "superinvestor_holdings", "investor": row[1], "available": False,
                        "message": f"No recent 13F holdings on file for {row[1]}."}
            return {"type": "superinvestor_holdings", "direction": "investor_portfolio",
                    "available": True, **port}
        except Exception as e:
            log.warning("superinvestor_holdings(investor=%s) failed: %s", investor, e)
            return {"type": "superinvestor_holdings", "investor": investor, "available": False, "error": str(e)}
    # Forward view: which famous investors hold this symbol?
    if symbol:
        sig = fetch_superinvestor_signal(symbol)
        if not sig:
            return {"type": "superinvestor_holdings", "symbol": symbol, "available": False,
                    "message": f"No tracked superinvestors hold {symbol} (per the latest 13Fs)."}
        return {"type": "superinvestor_holdings", "direction": "holders_of_symbol",
                "symbol": symbol, "available": True, **sig}
    return {"type": "superinvestor_holdings",
            "error": "provide a `symbol` (who famous holds it) or an `investor` (what they hold)"}


_register(
    name="advanced_technicals",
    description=(
        "Technical-analysis read on a single stock: RSI-14, 50/200-day MA + golden/death cross, MACD signal, "
        "Bollinger %B + squeeze, OBV trend/divergence, stochastic, pivot levels, and 1/3/6/12-month price momentum. "
        "Use for 'is X overbought/oversold', 'what's the technical setup / chart look like', 'RSI/MACD/Bollinger on X', "
        "'golden cross'. Equity-only (ETFs rejected). This is PRICE technicals — for consensus EPS revisions use the "
        "consensus signals, for options positioning use options_deep_dive."
    ),
    parameters={"type": "object", "properties": {"symbol": {"type": "string", "description": "Stock ticker"}}, "required": ["symbol"]},
    handler=_advanced_technicals,
)
_register(
    name="supply_chain_map",
    description=(
        "Map a company's customers and suppliers from its SEC filings, with customer-concentration risk (top-3 % of "
        "revenue, single-source supplier dependencies). Use for 'who are X's biggest customers/suppliers', 'customer "
        "concentration', 'supply-chain risk', 'who does X depend on'. Equity-only. NOTE: this is COMPANY supply-chain "
        "concentration — for PORTFOLIO concentration (HHI/diversification) use concentration_analysis."
    ),
    parameters={"type": "object", "properties": {"symbol": {"type": "string", "description": "Stock ticker"}}, "required": ["symbol"]},
    handler=_supply_chain_map,
)
_register(
    name="superinvestor_holdings",
    description=(
        "Famous ACTIVE investors' 13F positions (Buffett/Berkshire, Pershing Square, Scion, etc. — NOT passive "
        "BlackRock/Vanguard). Two directions: pass `symbol` for 'which gurus hold X / does Buffett own X', or pass "
        "`investor` (a name like 'Berkshire' or 'Pershing') for 'what does investor Y hold'. Returns who's "
        "accumulating / trimming / exiting. For broad institutional 13F flow use symbol_intel's institutional signal."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker — which famous investors hold it"},
            "investor": {"type": "string", "description": "Investor/firm name — what they hold (e.g. 'Berkshire', 'Pershing Square')"},
        },
        "required": [],
    },
    handler=_superinvestor_holdings,
)


# ===========================================================================
# Deep-analyst stage 2 (2026-06-02) — sector / market / cross-symbol tools.
# Wires existing engines (macro_regime, screen_results) the copilot couldn't
# reach: market regime, sector medians, and ranking a user-supplied list.
# Gated by COPILOT_MARKET_TOOLS_ENABLED (default on).
# ===========================================================================
_MARKET_TOOLS_ENABLED = os.getenv("COPILOT_MARKET_TOOLS_ENABLED", "1").lower() in ("1", "true", "yes")


def _market_pulse(params: dict, user_id: str | None = None) -> dict:
    """The market read in one call: macro regime (cycle, recession prob, rate
    trend, active signals) + BREADTH (how broad the move is) + sector ROTATION
    (what's leading/lagging). Breadth/rotation are computed on-demand from the
    daily screener's ~500 liquid US names. Read-only, cheap."""
    reg = breadth = rotation = None
    try:
        from ..db import get_engine
        from .macro_regime import get_latest_regime
        from .market_breadth import compute_breadth, compute_sector_rotation
        with get_engine().connect() as conn:
            reg = get_latest_regime(conn)
            breadth = compute_breadth(conn)
            rotation = compute_sector_rotation(conn)
    except Exception as e:
        log.warning("market_pulse failed: %s", e)

    have_breadth = bool(breadth and breadth.get("available"))
    have_rotation = bool(rotation and rotation.get("available"))
    if not (reg or have_breadth or have_rotation):
        return {"type": "market_pulse", "available": False,
                "message": "No market read on file."}

    out: dict[str, Any] = {"type": "market_pulse", "available": True}
    if reg:
        out.update({
            "as_of": str(reg.get("asof_date")),
            "regime": reg.get("regime"),
            "recession_prob": reg.get("recession_prob"),
            "expansion_score": reg.get("expansion_score"),
            "rate_trend": reg.get("rate_trend"),
            "active_signals": reg.get("active_signals"),
        })
    if have_breadth:
        out["breadth"] = breadth
    if have_rotation:
        out["rotation"] = rotation
    out["guidance"] = (
        "The market read: regime (cycle stage + recession prob + active macro signals), trend BREADTH "
        "(% of names in positive 12-month momentum — broad uptrend vs narrow/weak), and sector ROTATION "
        "(which sectors lead/lag by momentum). Use to frame risk-on/off and which sectors are favored. "
        "Cite the as_of date, and note breadth/rotation are a TREND read across the ~500 most liquid US "
        "names we track (not an intraday advance/decline line, not the entire market). Not a forecast."
    )
    return out


# Map common GICS / colloquial sector names → the Yahoo-style labels stored in
# screen_results ('Technology', 'Financial Services', 'Healthcare', …).
_SECTOR_ALIASES = {
    "information technology": "Technology", "tech": "Technology", "it": "Technology",
    "semiconductors": "Technology", "semis": "Technology", "software": "Technology",
    "financials": "Financial Services", "financial": "Financial Services",
    "banks": "Financial Services", "banking": "Financial Services", "insurance": "Financial Services",
    "health care": "Healthcare", "health": "Healthcare", "pharma": "Healthcare",
    "pharmaceuticals": "Healthcare", "biotech": "Healthcare", "medical": "Healthcare",
    "consumer discretionary": "Consumer Cyclical", "discretionary": "Consumer Cyclical",
    "consumer staples": "Consumer Defensive", "staples": "Consumer Defensive",
    "materials": "Basic Materials",
    "communications": "Communication Services", "communication": "Communication Services",
    "telecom": "Communication Services", "media": "Communication Services",
    "industrial": "Industrials", "utility": "Utilities",
    "reits": "Real Estate", "reit": "Real Estate",
}


def _resolve_sector(conn, user_sector: str):
    """Resolve a user/GICS sector name to the actual label in screen_results
    (alias → exact case-insensitive → substring). Returns (label|None, actual_list)."""
    from sqlalchemy import text
    s = user_sector.strip().lower()
    mapped = _SECTOR_ALIASES.get(s, user_sector).lower()
    actual = [r[0] for r in conn.execute(text(
        "SELECT DISTINCT sector FROM screen_results "
        "WHERE run_ts = (SELECT MAX(run_ts) FROM screen_results) AND sector IS NOT NULL"
    )).fetchall() if r[0] and r[0] != "Unknown"]
    low = {a.lower(): a for a in actual}
    for cand in (mapped, s):
        if cand in low:
            return low[cand], actual
    for a in actual:
        al = a.lower()
        if s in al or al in s or mapped in al:
            return a, actual
    return None, actual


def _sector_lens(params: dict, user_id: str | None = None) -> dict:
    """Median forward multiples + growth + momentum for a sector, from the
    latest screener run, plus the top names by composite score. Lets the agent
    answer 'are banks cheap' / 'analyze semiconductors'."""
    sector = (params.get("sector") or "").strip()
    if not sector:
        return {"type": "sector_lens", "error": "sector required (e.g. Technology, Financials, Energy)"}
    import statistics
    try:
        from ..db import get_engine
        from sqlalchemy import text
        with get_engine().connect() as conn:
            resolved, available_sectors = _resolve_sector(conn, sector)
            if not resolved:
                return {"type": "sector_lens", "sector": sector, "available": False,
                        "message": f"Sector '{sector}' not recognized.",
                        "available_sectors": sorted(available_sectors)}
            rows = conn.execute(text("""
                SELECT symbol, pe_fwd, ps_fwd, ev_ebitda, rev_cagr_3y, mom_12m, score_total
                FROM screen_results
                WHERE sector = :sec
                  AND run_ts = (SELECT MAX(run_ts) FROM screen_results)
            """), {"sec": resolved}).fetchall()
    except Exception as e:
        log.warning("sector_lens(%s) failed: %s", sector, e)
        return {"type": "sector_lens", "sector": sector, "available": False, "error": str(e)}
    if not rows:
        return {"type": "sector_lens", "sector": sector, "available": False,
                "message": f"No screened data for sector '{sector}'."}
    sector = resolved

    def _med(i: int):
        vals = [r[i] for r in rows if r[i] is not None]
        return round(statistics.median(vals), 2) if vals else None

    ranked = sorted([r for r in rows if r[6] is not None], key=lambda r: r[6], reverse=True)
    top = [{"symbol": r[0], "score": round(r[6], 1), "pe_fwd": r[1]} for r in ranked[:6]]
    return {
        "type": "sector_lens", "sector": sector, "available": True, "count": len(rows),
        "medians": {"pe_fwd": _med(1), "ps_fwd": _med(2), "ev_ebitda": _med(3),
                    "rev_cagr_3y": _med(4), "mom_12m": _med(5)},
        "top_by_score": top,
        "guidance": ("Sector medians (forward P/E, P/S, EV/EBITDA, 3y revenue CAGR, 12m momentum) from "
                     "the latest screener run + the highest-scoring names. Compare a stock's multiples to "
                     "these medians to call it cheap/rich vs its own sector; cite the medians."),
    }


_RANK_COLUMN = {
    "value": "score_value", "growth": "score_growth", "quality": "score_quality",
    "momentum": "score_momentum", "risk": "score_risk", "overall": "score_total",
}


def _rank_symbols(params: dict, user_id: str | None = None) -> dict:
    """Rank a USER-SUPPLIED list of symbols on one dimension (value / growth /
    quality / momentum / risk / overall) using the screener's factor scores —
    'which of these is cheapest', 'rank my watchlist by quality'."""
    syms = [str(s).strip().upper() for s in (params.get("symbols") or []) if str(s).strip()]
    syms = list(dict.fromkeys(syms))[:20]
    if len(syms) < 2:
        return {"type": "rank_symbols", "error": "provide 2-20 symbols"}
    by = (params.get("by") or "overall").lower()
    col = _RANK_COLUMN.get(by, "score_total")
    try:
        from ..db import get_engine
        from sqlalchemy import text, bindparam
        stmt = text(f"""
            SELECT symbol, {col} AS rank_score, pe_fwd, rev_cagr_3y, mom_12m,
                   score_value, score_growth, score_quality, score_momentum, score_total, run_ts
            FROM screen_results
            WHERE symbol IN :syms
            ORDER BY run_ts DESC
        """).bindparams(bindparam("syms", expanding=True))
        with get_engine().connect() as conn:
            raw = conn.execute(stmt, {"syms": syms}).fetchall()
    except Exception as e:
        log.warning("rank_symbols failed: %s", e)
        return {"type": "rank_symbols", "available": False, "error": str(e)}
    # latest row per symbol (rows are run_ts DESC)
    seen, latest = set(), []
    for r in raw:
        if r[0] in seen:
            continue
        seen.add(r[0])
        latest.append(r)
    if not latest:
        return {"type": "rank_symbols", "available": False,
                "message": "None of those symbols are in the screened universe yet."}
    ranked = sorted([r for r in latest if r[1] is not None], key=lambda r: r[1], reverse=True)
    out = []
    for i, r in enumerate(ranked, 1):
        out.append({"rank": i, "symbol": r[0], f"{by}_score": round(r[1], 1) if r[1] is not None else None,
                    "pe_fwd": r[2], "rev_cagr_3y": r[3], "mom_12m": r[4], "score_total": r[9]})
    missing = [s for s in syms if s not in seen]
    return {
        "type": "rank_symbols", "available": True, "ranked_by": by, "ranked": out,
        "missing": missing or None,
        "guidance": (f"Ranked highest→lowest on {by} (screener factor score, 0-100). Cite the score and "
                     "the supporting metric; note any 'missing' symbols not yet in the screened universe."),
    }


def _get_sector_flows(params: dict, user_id: str | None = None) -> dict:
    from .fund_flow_engine import get_sector_flows, get_sector_flow, FUND_FLOW_ENABLED
    if not FUND_FLOW_ENABLED:
        return {"type": "sector_flows", "available": False,
                "message": "Sector fund-flow tracking is not currently enabled."}
    sector = (params.get("sector") or "").strip()
    try:
        if sector:
            f = get_sector_flow(sector)
            if not f:
                return {"type": "sector_flows", "available": False,
                        "message": f"No fund-flow data for sector '{sector}'."}
            return {"type": "sector_flows", "available": True, "sector_query": sector, "flows": [f],
                    "note": "Dollar-volume fund flow (inflow/outflow). Distinct from market_pulse momentum-rotation."}
        flows = get_sector_flows("us") or []
        if not flows:
            return {"type": "sector_flows", "available": False, "message": "No sector fund-flow data yet."}
        return {"type": "sector_flows", "available": True, "flows": flows,
                "as_of": flows[0].get("asof_date") if flows else None,
                "note": ("Dollar-volume fund flow across the 11 GICS sector ETFs — inflow/outflow + rotation rank. "
                         "This is FLOW (money moving), distinct from market_pulse's MOMENTUM-based rotation.")}
    except Exception as e:
        log.warning("get_sector_flows failed: %s", e)
        return {"type": "sector_flows", "available": False, "error": str(e)}


if _MARKET_TOOLS_ENABLED:
    _register(
        name="market_pulse",
        description=(
            "The MARKET READ in one call: (1) regime — cycle stage (expansion / late_cycle / recession "
            "/ recovery), recession probability, rate trend, active macro signals; (2) trend BREADTH — "
            "how broad the uptrend is (% of names in positive 12-month momentum); (3) sector ROTATION — "
            "which sectors are leading vs lagging by momentum. Use for 'where are we in the "
            "cycle', 'what's the market telling us', 'is it risk-on or risk-off', 'how's market breadth', "
            "'what sectors are leading / rotation', or to frame the backdrop before a sector/stock call. "
            "Cheap, read-only; cite the as_of date (breadth/rotation are across the ~500 most liquid US "
            "names, not the whole market)."
        ),
        parameters={"type": "object", "properties": {}},
        handler=_market_pulse,
    )
    _register(
        name="sector_lens",
        description=(
            "Get a SECTOR's median forward multiples (P/E, P/S, EV/EBITDA), revenue CAGR, and 12m "
            "momentum from the latest screener run, plus the highest-scoring names in it. Use for "
            "'analyze the semiconductor sector', 'are banks cheap', 'what's the median P/E in energy', "
            "or to benchmark a stock against its sector. Pass a canonical GICS sector name."
        ),
        parameters={
            "type": "object",
            "properties": {"sector": {"type": "string",
                "description": "GICS sector name, e.g. 'Information Technology', 'Financials', 'Energy', 'Health Care'."}},
            "required": ["sector"],
        },
        handler=_sector_lens,
    )
    _register(
        name="get_sector_flows",
        description=(
            "Sector fund FLOW from ETF dollar-volume — which GICS sectors are seeing inflows vs outflows, with a "
            "rotation rank. Use for 'which sectors are seeing money flow in', 'where's the rotation', 'fund flows by "
            "sector'. No arg = all 11 sectors ranked; pass `sector` for one. This is DOLLAR-FLOW (money moving) — "
            "distinct from market_pulse's MOMENTUM-based rotation; cite the as_of."
        ),
        parameters={"type": "object", "properties": {"sector": {"type": "string", "description": "Optional GICS sector to focus on"}}},
        handler=_get_sector_flows,
    )
    _register(
        name="rank_symbols",
        description=(
            "Rank a USER-SUPPLIED list of 2-20 stocks on ONE dimension — value, growth, quality, "
            "momentum, risk, or overall — using the screener's factor scores. Use for 'which of these "
            "is cheapest', 'rank my watchlist by quality', 'sort these 6 by momentum'. For a richer "
            "side-by-side on multiple dimensions of 2-8 names, use compare_symbols instead."
        ),
        parameters={
            "type": "object",
            "properties": {
                "symbols": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 20,
                            "description": "The tickers to rank (2-20)."},
                "by": {"type": "string", "enum": ["value", "growth", "quality", "momentum", "risk", "overall"],
                       "description": "Dimension to rank on. Default 'overall'."},
            },
            "required": ["symbols"],
        },
        handler=_rank_symbols,
    )


# ---------------------------------------------------------------------------
# Tool: quick_dcf — live DCF with custom assumptions
# ---------------------------------------------------------------------------

def _quick_dcf(params: dict, user_id: str | None = None) -> dict:
    """Run a quick DCF valuation with custom assumptions."""
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"error": "symbol required"}

    gate = _symbol_coverage_gate("quick_dcf", symbol, user_id)
    if gate:
        return gate

    try:
        from .analyst_tools import _handle_run_custom_dcf

        # Map user-friendly params to analyst_tools format
        tool_params: dict[str, Any] = {}
        if "revenue_growth" in params:
            tool_params["revenue_growth_overrides"] = [float(params["revenue_growth"])] * 5
        if "margin_y5" in params:
            tool_params["margin_trajectory"] = [float(params["margin_y5"])]
        if "wacc" in params:
            tool_params["wacc_override"] = float(params["wacc"])
        if "terminal_growth" in params:
            tool_params["terminal_growth"] = float(params["terminal_growth"])
        if "exit_multiple" in params:
            tool_params["exit_multiple"] = float(params["exit_multiple"])

        result = _handle_run_custom_dcf(tool_params, symbol=symbol)
        result["type"] = "quick_dcf"
        result["symbol"] = symbol
        return result
    except Exception as e:
        log.exception("quick_dcf failed for %s: %s", symbol, e)
        return {"error": str(e), "symbol": symbol}


_register(
    name="quick_dcf",
    description=(
        "Run a quick DCF valuation with custom assumptions. Use when the user asks "
        "'what if growth is 8%', 'value AAPL with 10% WACC', 'what's the fair value "
        "if margins expand to 35%', or any request to tweak valuation inputs. Returns "
        "an implied fair value with the user's assumptions applied."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "revenue_growth": {"type": "number", "description": "Annual revenue growth rate as decimal (e.g. 0.12 for 12%)"},
            "margin_y5": {"type": "number", "description": "Target EBITDA margin in year 5 as decimal (e.g. 0.35 for 35%)"},
            "wacc": {"type": "number", "description": "Weighted average cost of capital as decimal (e.g. 0.09 for 9%)"},
            "terminal_growth": {"type": "number", "description": "Terminal growth rate as decimal (e.g. 0.025 for 2.5%)"},
            "exit_multiple": {"type": "number", "description": "Exit EV/EBITDA multiple (e.g. 18)"},
        },
        "required": ["symbol"],
    },
    handler=_quick_dcf,
)


# ---------------------------------------------------------------------------
# Tool: reverse_dcf — what growth does the current price imply?
# ---------------------------------------------------------------------------
def _latest_close_price(symbol: str) -> float | None:
    """Latest daily close for a symbol — used to supply a current price to tools
    whose LA handlers normally receive it from the analyst loop (not screen_results)."""
    try:
        from sqlalchemy import text as _text
        from ..db import get_engine
        with get_engine().connect() as conn:
            row = conn.execute(_text(
                "SELECT close FROM market_price_daily WHERE symbol = :s AND close > 0 "
                "ORDER BY ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
        return float(row[0]) if row and row[0] else None
    except Exception:
        return None


def _reverse_dcf_tool(params: dict, user_id: str | None = None) -> dict:
    """Back-solve the revenue growth the current price implies (reverse DCF).
    Thin copilot wrapper over the Lead Analyst's _handle_run_reverse_dcf, which
    fetches historicals / WACC / price by symbol and adds a consensus comparison."""
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"error": "symbol required"}
    gate = _symbol_coverage_gate("reverse_dcf", symbol, user_id)
    if gate:
        return gate
    try:
        from .analyst_tools import _handle_run_reverse_dcf
        # The LA handler only looks up price in screen_results (the LA loop passes
        # it in); from a copilot context that table can be empty, so supply the
        # current price from market_price_daily.
        tool_params: dict[str, Any] = {}
        cp = _latest_close_price(symbol)
        if cp:
            tool_params["current_price"] = cp
        result = _handle_run_reverse_dcf(tool_params, symbol=symbol)
        if isinstance(result, dict):
            result["type"] = "reverse_dcf"
            result["symbol"] = symbol
        return result
    except Exception as e:
        log.exception("reverse_dcf failed for %s: %s", symbol, e)
        return {"error": str(e), "symbol": symbol}


_register(
    name="reverse_dcf",
    description=(
        "Back-solve the 5-year revenue growth rate the CURRENT share price implies, and "
        "compare it to consensus. Use when the user asks 'what growth is priced into NVDA?', "
        "'is the market assuming unrealistic growth?', or 'what does today's price imply?'. "
        "Returns market-implied growth, consensus growth, the gap, and a one-line read. "
        "Single symbol; requires coverage."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_reverse_dcf_tool,
)


# ---------------------------------------------------------------------------
# Tool: sensitivity_analysis — per-assumption tornado (which inputs matter most)
# ---------------------------------------------------------------------------
def _sensitivity_analysis_tool(params: dict, user_id: str | None = None) -> dict:
    """Per-assumption DCF sensitivity (tornado): shock each input ±shock_pct and
    rank by impact on fair value. Thin copilot wrapper over the Lead Analyst's
    _handle_run_tornado_analysis (callable standalone by symbol)."""
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"error": "symbol required"}
    gate = _symbol_coverage_gate("sensitivity_analysis", symbol, user_id)
    if gate:
        return gate
    try:
        from .analyst_tools import _handle_run_tornado_analysis
        tool_params: dict[str, Any] = {}
        if params.get("shock_pct") is not None:
            try:
                tool_params["shock_pct"] = float(params["shock_pct"])
            except (TypeError, ValueError):
                pass
        result = _handle_run_tornado_analysis(tool_params, symbol=symbol)
        if isinstance(result, dict):
            result["type"] = "sensitivity_analysis"
            result["symbol"] = symbol
        return result
    except Exception as e:
        log.exception("sensitivity_analysis failed for %s: %s", symbol, e)
        return {"error": str(e), "symbol": symbol}


_register(
    name="sensitivity_analysis",
    description=(
        "Sensitivity / tornado analysis on a symbol's DCF: shock each assumption (revenue "
        "growth, margin, terminal growth, exit multiple, WACC) by ±shock_pct and rank them by "
        "impact on fair value. Use for 'which assumptions matter most for NVDA?', 'run a "
        "sensitivity on growth and WACC', or 'how sensitive is the fair value to my "
        "assumptions?'. shock_pct is a relative shock (default 0.10 = ±10%). Single symbol; "
        "requires coverage."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "shock_pct": {"type": "number", "description": "Relative shock per assumption as a decimal (default 0.10 = ±10%)"},
        },
        "required": ["symbol"],
    },
    handler=_sensitivity_analysis_tool,
)


# ---------------------------------------------------------------------------
# Tool: whatif_valuation — natural-language "what if X" → grounded reprice
# ---------------------------------------------------------------------------
# Interactive Valuation, Phase 5. A user types a QUALITATIVE / event-driven
# clause ("what if NVDA datacenter growth stalls", "what if rates stay higher
# for longer") and we:
#   1. map it → grounded DCF assumption deltas using the analyst's OWN narrative
#      drivers + per-scenario assumptions as context (so the move is realistic,
#      e.g. "growth stalls" → base growth toward the bear value);
#   2. CLAMP every delta to the slider caution bands (a hallucinated number
#      can't produce a nonsensical price);
#   3. reprice via the SAME `compute_blend` service the canvas uses;
#   4. return a one-line answer + structured `overrides` so the canvas
#      ValuationPanel can open with the change PRE-APPLIED (provenance shown).
# Numeric asks ("growth 8%", "WACC 10%") route to `quick_dcf` instead.

# Slider caution bands — MUST mirror apps/web/src/components/canvas/
# assumptionFields.ts so a mapped delta can never exceed what the sliders allow.
_WHATIF_BANDS: dict[str, tuple[float, float]] = {
    "revenue_growth_cagr": (-0.10, 0.40),
    "margin_y5": (0.05, 0.60),
    "wacc_override": (0.05, 0.18),
    "terminal_growth": (0.0, 0.05),
    "exit_multiple": (8.0, 35.0),
    # Full-numeric DCF editability — fraction bands only.
    "tax_rate": (0.0, 0.50),
    "capex_pct": (0.0, 0.40),
    "nwc_pct": (-0.10, 0.25),
}
# Override keys honored by the DCF reprice paths. Extends the banded set with
# two large-absolute inputs (net_debt, diluted_shares) that have NO clamp band —
# they get finite/positive guards in _clamp_band instead. Used by the override
# loops in _compare_my_assumptions + _whatif_valuation so these flow through too.
_OVERRIDE_KEYS: tuple[str, ...] = tuple(_WHATIF_BANDS) + ("net_debt", "diluted_shares")
_WHATIF_METHODS = ("dcf", "forward_pe", "peer", "consensus_pt", "peg")
_WHATIF_SCENS = ("bear", "base", "bull")


def _clamp_band(key: str, value: Any) -> float | None:
    """Clamp a mapped assumption value into its slider caution band. Returns
    None for non-numeric input so it's simply dropped."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    # Large absolutes have no band — only sanity guards.
    if key == "diluted_shares":
        return v if v > 0 else None
    if key == "net_debt":
        return v
    band = _WHATIF_BANDS.get(key)
    if not band:
        return v
    lo, hi = band
    return max(lo, min(hi, v))


# Map the analyst's base-scenario inputs (various key spellings) to the
# canonical override-key space used by compute_blend + the sliders + the bands
# above. Shared with memo_export so the export round-trip and the diff agree.
_ASSUMPTION_ALIASES: dict[str, tuple[str, ...]] = {
    "revenue_growth_cagr": ("revenue_growth_cagr", "revenue_cagr", "growth_cagr", "growth", "revenue_growth"),
    "margin_y5": ("margin_y5", "ebitda_margin", "margin"),
    "wacc_override": ("wacc_override", "wacc"),
    "terminal_growth": ("terminal_growth",),
    "exit_multiple": ("exit_multiple",),
    "tax_rate": ("tax_rate", "effective_tax_rate"),
    "capex_pct": ("capex_pct", "capex_pct_rev_avg", "capex_pct_rev"),
    "nwc_pct": ("nwc_pct", "nwc_delta_approx", "nwc_delta_pct"),
    "net_debt": ("net_debt",),
    "diluted_shares": ("diluted_shares", "shares_outstanding"),
}
# Per-key materiality threshold — "did the user actually change this".
_ASSUMPTION_EPS: dict[str, float] = {
    "revenue_growth_cagr": 0.0025,
    "margin_y5": 0.0025,
    "wacc_override": 0.0010,
    "terminal_growth": 0.0010,
    "exit_multiple": 0.10,
    "tax_rate": 0.0025,
    "capex_pct": 0.0025,
    "nwc_pct": 0.0025,
    "net_debt": 1.0,        # $ — any whole-dollar change is material
    "diluted_shares": 1.0,  # shares
}
_ASSUMPTION_LABEL: dict[str, str] = {
    "revenue_growth_cagr": "Revenue growth (5y CAGR)",
    "margin_y5": "Operating margin (Y5)",
    "wacc_override": "Discount rate (WACC)",
    "terminal_growth": "Terminal growth",
    "exit_multiple": "Exit multiple",
    "tax_rate": "Tax rate",
    "capex_pct": "Capex (% of revenue)",
    "nwc_pct": "ΔNWC (% of revenue)",
    "net_debt": "Net debt",
    "diluted_shares": "Diluted shares",
}
_ASSUMPTION_IS_PCT = {"revenue_growth_cagr", "margin_y5", "wacc_override", "terminal_growth",
                      "tax_rate", "capex_pct", "nwc_pct"}


def _normalize_base_assumptions(base: Any) -> dict[str, float]:
    """Map analyst base-scenario inputs to the canonical override-key space."""
    if not isinstance(base, dict):
        return {}
    out: dict[str, float] = {}
    for canon, aliases in _ASSUMPTION_ALIASES.items():
        for a in aliases:
            if base.get(a) is not None:
                try:
                    out[canon] = float(base[a])
                except (TypeError, ValueError):
                    pass
                break
    return out


def _whatif_label(clause: str) -> str:
    c = (clause or "").strip().rstrip("?.! ")
    if len(c) > 64:
        c = c[:61].rstrip() + "…"
    return f"your what-if: {c}" if c else "your what-if"


def _whatif_answer(symbol: str, clause: str, prior: Any, new: Any, interpretation: str) -> str:
    def f(v: Any) -> str:
        return f"${v:,.0f}" if isinstance(v, (int, float)) else "—"
    if isinstance(prior, (int, float)) and isinstance(new, (int, float)) and prior:
        pct = (new / prior - 1) * 100
        tail = interpretation or "based on your what-if"
        return f"Fair value moves {f(prior)}→{f(new)} ({pct:+.0f}%) — {tail}"
    if isinstance(new, (int, float)):
        return f"Estimated fair value ≈ {f(new)} under this what-if — {interpretation or clause}"
    return f"Repriced {symbol} for your what-if — {interpretation or clause}"


# XE UX Phase B2 — map the (already-grounded) LA-space what-if deltas onto the
# Expectations-Engine driver space so the same NL clause can reprice the engine's
# MC-DCF via the Phase-A bridge. Reuses `_map_whatif_clause`'s LLM mapping (no
# second call). LA key → engine driver key:
#   revenue_growth_cagr → growth_2_5   margin_y5 → margin
#   wacc_override        → wacc         terminal_growth → terminal
_LA_TO_XE_DRIVER = {
    "revenue_growth_cagr": "growth_2_5",
    "margin_y5": "margin",
    "wacc_override": "wacc",
    "terminal_growth": "terminal",
}


def _map_whatif_clause_to_engine_drivers(mapped: dict) -> dict:
    """Translate the LA-space `assumption_deltas` from `_map_whatif_clause` into
    engine `driver_overrides` (absolute target means keyed by engine driver). The
    Phase-A bridge clamps to base-rate rails, so we pass through as-is. Only the
    four drivers the engine models are carried (exit_multiple has no engine
    analog and is dropped)."""
    deltas = mapped.get("assumption_deltas")
    deltas = deltas if isinstance(deltas, dict) else {}
    out: dict[str, float] = {}
    for la_key, xe_key in _LA_TO_XE_DRIVER.items():
        v = deltas.get(la_key)
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv):
            out[xe_key] = fv
    return out


def _engine_whatif_valuation(symbol: str, clause: str, engine_ck: dict,
                             user_id: str | None = None) -> dict:
    """Engine-authored what-if: map the clause → engine driver overrides (reusing
    the LA-grounded LLM mapping) → reprice via the Phase-A bridge
    (reprice_with_driver_adjustments). Returns the whatif_valuation contract shape
    (answer + overrides) with an engine `driver_overrides` bag the frontend routes
    into the XE sliders via `apply_xe_whatif`. Ship-dark: the bridge returns
    {invertible:False, reason:'ship_dark'} when XE_REPRICE_ENABLED is off, which
    we surface as a graceful 'engine editing not enabled yet' note. Never raises."""
    # Ground the mapping on the ENGINE checklist's own scenarios + variant so the
    # clause lands realistically (a downside clause → toward the bear driver_readout).
    scenarios = engine_ck.get("scenarios") if isinstance(engine_ck.get("scenarios"), list) else []
    psa: dict = {}
    for sc in scenarios:
        if isinstance(sc, dict) and sc.get("kind") in ("bear", "base", "bull"):
            psa[sc["kind"]] = {"rationale": sc.get("driver_readout") or ""}
    context = {
        "narrative_sensitivity": None,
        "per_scenario_assumptions": psa or None,
        "scenario_probabilities": None,
        "valuation_method_weights": None,
    }
    try:
        mapped = _map_whatif_clause(clause, symbol, context) or {}
    except Exception as e:
        log.warning("engine whatif map failed for %s: %s", symbol, e)
        return {
            "type": "whatif_valuation", "ok": False, "symbol": symbol,
            "error": "mapping_failed",
            "answer": (
                f"I couldn't translate that into engine driver changes for {symbol}. "
                "Try naming a driver (growth, margins, discount rate)."
            ),
        }
    driver_overrides = _map_whatif_clause_to_engine_drivers(mapped)
    if not driver_overrides:
        return {
            "type": "whatif_valuation", "ok": False, "symbol": symbol, "clause": clause,
            "error": "no_mappable_change",
            "answer": (
                f"That what-if didn't map to an engine driver change for {symbol}. "
                "Try naming growth, margins, terminal growth, or the discount rate."
            ),
        }
    from .expectations.driver_reprice import reprice_with_driver_adjustments
    res = reprice_with_driver_adjustments(symbol, driver_overrides, units="absolute")
    interpretation = str(mapped.get("interpretation") or "").strip()
    if not res.get("ok") or not res.get("invertible"):
        reason = res.get("reason")
        if reason == "ship_dark":
            note = "Engine what-if editing isn't enabled yet — I mapped your change but couldn't reprice it live."
        elif reason in ("sector_not_fcf_invertible", "not_invertible"):
            note = f"{symbol} is a sector the engine can't invert to a DCF, so I can't reprice drivers here."
        else:
            note = f"I couldn't reprice {symbol}'s engine drivers for that what-if."
        return {
            "type": "whatif_valuation", "ok": True, "symbol": symbol, "clause": clause,
            "engine": True,
            "answer": (interpretation + " — " if interpretation else "") + note,
            "interpretation": interpretation or None,
            # still hand the sliders the mapped overrides so the panel pre-applies them
            "overrides": {"engine": True, "driver_overrides": driver_overrides,
                          "label": _whatif_label(clause)},
            "reason": reason,
        }
    u = res.get("user") or {}
    uq = u.get("quantiles") or {}
    d_p50 = ((res.get("dawo") or {}).get("quantiles") or {}).get("p50")
    u_p50 = uq.get("p50")
    answer = _whatif_answer(symbol, clause, d_p50, u_p50, interpretation)
    return {
        "type": "whatif_valuation", "ok": True, "symbol": symbol, "clause": clause,
        "engine": True,
        "answer": answer,
        "interpretation": interpretation or None,
        "rationale": (str(mapped.get("rationale") or "").strip() or None),
        "prior_expected": d_p50, "new_expected": u_p50,
        "overrides": {
            "engine": True,
            "driver_overrides": res.get("applied_overrides") or driver_overrides,
            "clamped": res.get("clamped") or None,
            "sigma_distance": res.get("sigma_distance") or None,
            "label": _whatif_label(clause),
        },
        "user_distribution": {"quantiles": uq, "expected_return": u.get("expected_return")},
        "dawo_distribution": {"quantiles": (res.get("dawo") or {}).get("quantiles")},
        "deltas": res.get("deltas") or None,
    }


def _map_whatif_clause(clause: str, symbol: str, context: dict) -> dict:
    """LLM-map a natural-language what-if clause → structured valuation deltas,
    grounded in the analyst's own narrative drivers + per-scenario assumptions.

    Factored out (and named at module scope) so tests can monkeypatch it.
    Returns the RAW, UNCLAMPED map:
      {target_scenario, assumption_deltas, method_weight_overrides,
       probability_overrides, rationale, interpretation}.
    """
    from ..integrations.openai_llm import call_openai_json

    drivers = context.get("narrative_sensitivity") or []
    psa = context.get("per_scenario_assumptions") or {}
    weights = context.get("valuation_method_weights") or {}
    probs = context.get("scenario_probabilities") or {}

    # Compact grounding so the mapping lands on realistic, analyst-anchored
    # numbers (e.g. "datacenter growth stalls" → base growth toward the bear).
    drv_lines: list[str] = []
    for d in (drivers if isinstance(drivers, list) else [])[:8]:
        if not isinstance(d, dict):
            continue
        _p = d.get("probability")
        _plabel = f", currently ~{round(float(_p) * 100)}% likely" if isinstance(_p, (int, float)) else ""
        drv_lines.append(
            f"- {d.get('name')}: {d.get('direction')} {d.get('magnitude_dollar')}/sh{_plabel} "
            f"— {d.get('mechanism')}"
        )
    scen_lines: list[str] = []
    for s in _WHATIF_SCENS:
        a = psa.get(s) if isinstance(psa, dict) else None
        if isinstance(a, dict):
            g = a.get("growth_cagr", a.get("revenue_growth"))
            m = a.get("margin_y5", a.get("ebitda_margin"))
            scen_lines.append(
                f"- {s}: growth={g}, margin_y5={m}, rationale={str(a.get('rationale', ''))[:120]}"
            )

    system = (
        "You translate a natural-language investment 'what if' into concrete, "
        "GROUNDED DCF assumption changes for one stock. Anchor on the analyst's "
        "own scenario assumptions and narrative drivers — a downside clause "
        "should move the BASE case toward the analyst's BEAR values (not an "
        "arbitrary number); an upside clause toward the BULL values. Only "
        "change assumptions the clause actually implies. Return NEW ABSOLUTE "
        "values as decimals (growth 0.08 = 8%, margin 0.22 = 22%). Leave "
        "method_weight_overrides and probability_overrides as {} unless the "
        "clause is explicitly about weighting methods or how LIKELY a scenario "
        "is. If the clause changes the LIKELIHOOD of a SPECIFIC named driver "
        "above (e.g. 'lower the odds of Saudi sovereign AI funding to 20%'), put "
        "it in driver_probability_overrides keyed by the driver's EXACT name → a "
        "0-1 probability — do NOT force it into the DCF deltas. Be conservative "
        "and realistic."
    )
    user = (
        f"Symbol: {symbol}\n"
        f"User what-if: \"{clause}\"\n\n"
        "Analyst scenario assumptions:\n" + ("\n".join(scen_lines) or "(none)") + "\n\n"
        "Analyst narrative drivers (signed $/share impacts):\n" + ("\n".join(drv_lines) or "(none)") + "\n\n"
        f"Current method weights: {weights}\n"
        f"Current scenario odds: {probs}\n\n"
        "Map the what-if to assumption_deltas now."
    )
    schema_hint = {
        "target_scenario": "string — 'bear', 'base', or 'bull'. The scenario the clause reshapes (default 'base').",
        "assumption_deltas": (
            "object — NEW absolute DCF values the clause implies. Keys (include only those that "
            "change): revenue_growth_cagr (decimal), margin_y5 (decimal), wacc_override (decimal), "
            "terminal_growth (decimal), exit_multiple (number). Use {} if no DCF assumption changes."
        ),
        "method_weight_overrides": "object — {} unless the clause is about weighting methods; else {dcf, forward_pe, peer, consensus_pt, peg} fractions.",
        "probability_overrides": "object — {} unless the clause shifts scenario LIKELIHOOD; else {bull, base, bear} fractions.",
        "driver_probability_overrides": "object — {} unless the clause changes a SPECIFIC named driver's likelihood; else {<exact driver name>: 0-1 probability}.",
        "rationale": "string — one sentence: why these deltas follow from the clause, citing the analyst grounding.",
        "interpretation": "string — plain-English restatement of the change (e.g. 'Base revenue growth cut from 14% to 8%, near the bear path').",
    }
    return call_openai_json(system, user, schema_hint, use_case="advisor_agentic")


def _whatif_valuation(params: dict, user_id: str | None = None) -> dict:
    """Natural-language what-if → grounded, clamped reprice + canvas overrides."""
    symbol = (params.get("symbol") or "").upper()
    clause = (params.get("clause") or params.get("query") or params.get("question") or "").strip()
    if not symbol:
        return {"type": "whatif_valuation", "ok": False, "error": "symbol required"}
    if not clause:
        return {"type": "whatif_valuation", "ok": False, "symbol": symbol, "error": "clause required"}

    gate = _symbol_coverage_gate("whatif_valuation", symbol, user_id)
    if gate:
        return gate

    # XE UX Phase B2 — engine-authored path (ship-dark). When the flag is on AND
    # this symbol has a freshest Expectations-Engine read, route the clause to the
    # engine driver reprice (Phase-A bridge) instead of the LA blend. The bridge
    # itself is XE_REPRICE_ENABLED-gated (returns ship_dark when off), and this
    # branch only triggers when NEXT_PUBLIC_XE_BRIEF's server twin XE_BRIEF_TOOLS
    # is on — so with all flags off the classic LA path below is byte-identical.
    if _xe_tools_enabled():
        engine_env = _load_engine_checklist(symbol)
        if engine_env:
            return _engine_whatif_valuation(symbol, clause, engine_env["checklist"], user_id=user_id)

    from ..db import get_engine
    from sqlalchemy import text
    import json as _json

    # 1. Load the analyst's persisted grounding context.
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT checklist_json FROM analyst_research "
                f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
    except Exception as e:
        log.warning("whatif_valuation(%s) read failed: %s", symbol, e)
        return {"type": "whatif_valuation", "ok": False, "symbol": symbol, "error": f"DB read failed: {e}"}

    if not row:
        return {
            "type": "whatif_valuation", "ok": False, "symbol": symbol,
            "reason": "no_recent_verdict",
            "answer": (
                f"I don't have a Dawo Research valuation on file for {symbol} yet, so I "
                "can't run a what-if on it. Open its page to analyze it first."
            ),
        }

    def _ld(v: Any) -> dict:
        if isinstance(v, dict):
            return v
        try:
            return _json.loads(v) if isinstance(v, str) else {}
        except Exception:
            return {}

    ck = _ld(row._mapping["checklist_json"])
    frame = ck.get("modeling_frame") or {}
    context = {
        "narrative_sensitivity": ck.get("narrative_sensitivity"),
        "per_scenario_assumptions": ck.get("per_scenario_assumptions"),
        "scenario_probabilities": ck.get("scenario_probabilities"),
        "valuation_method_weights": frame.get("valuation_method_weights"),
    }

    # 2. LLM-map the clause → structured deltas (monkeypatchable in tests).
    try:
        mapped = _map_whatif_clause(clause, symbol, context) or {}
    except Exception as e:
        log.warning("whatif_valuation map failed for %s: %s", symbol, e)
        return {
            "type": "whatif_valuation", "ok": False, "symbol": symbol, "error": "mapping_failed",
            "answer": (
                f"I couldn't translate that what-if into valuation inputs for {symbol}. Try "
                "phrasing it as a driver (e.g. 'what if datacenter growth stalls') or give a "
                "number (e.g. 'growth 8%')."
            ),
        }

    # 3. Resolve + CLAMP to the slider caution bands.
    target = str(mapped.get("target_scenario") or "base").lower()
    if target not in _WHATIF_SCENS:
        target = "base"

    raw_deltas = mapped.get("assumption_deltas")
    raw_deltas = raw_deltas if isinstance(raw_deltas, dict) else {}
    deltas: dict[str, float] = {}
    for k in _OVERRIDE_KEYS:
        if raw_deltas.get(k) is not None:
            cv = _clamp_band(k, raw_deltas[k])
            if cv is not None:
                deltas[k] = cv

    raw_w = mapped.get("method_weight_overrides")
    raw_w = raw_w if isinstance(raw_w, dict) else {}
    weights: dict[str, float] = {}
    for k in _WHATIF_METHODS:
        if raw_w.get(k) is not None:
            try:
                wv = float(raw_w[k])
            except (TypeError, ValueError):
                continue
            if wv >= 0:
                weights[k] = wv
    weights_out: dict | None = weights or None

    raw_p = mapped.get("probability_overrides")
    raw_p = raw_p if isinstance(raw_p, dict) else {}
    probs: dict[str, float] = {}
    for k in _WHATIF_SCENS:
        if raw_p.get(k) is not None:
            try:
                pv = float(raw_p[k])
            except (TypeError, ValueError):
                continue
            if pv >= 0:
                probs[k] = pv
    probs_out: dict | None = probs or None

    # Driver-probability overrides → EV "your view" overlay. Match the LLM's keys
    # against the analyst's actual named drivers (exact name, case-insensitive).
    raw_dp = mapped.get("driver_probability_overrides")
    raw_dp = raw_dp if isinstance(raw_dp, dict) else {}
    driver_overrides: dict[str, float] = {}
    _drivers_ctx = context.get("narrative_sensitivity") or []
    if raw_dp and isinstance(_drivers_ctx, list):
        from .driver_ev import coerce_prob
        _names = {
            str(d.get("name")).strip().lower(): str(d.get("name")).strip()
            for d in _drivers_ctx if isinstance(d, dict) and d.get("name")
        }
        for k, v in raw_dp.items():
            p = coerce_prob(v)
            canon = _names.get(k.strip().lower()) if isinstance(k, str) else None
            if p is not None and canon:
                driver_overrides[canon] = p

    if not deltas and not weights_out and not probs_out and not driver_overrides:
        return {
            "type": "whatif_valuation", "ok": False, "symbol": symbol, "clause": clause,
            "error": "no_mappable_change",
            "answer": (
                f"That what-if didn't map to a concrete valuation change for {symbol}. Try "
                "naming the driver (growth, margins, discount rate), a catalyst's odds, or a number."
            ),
        }

    # 4. Reprice. DCF/weights/odds go through the SHARED blend service; a
    # driver-likelihood change layers an EV overlay on top (disjoint inputs → no
    # double count). A driver-ONLY clause skips the blend entirely and overlays on
    # the persisted expected price.
    def _exp(r: Any) -> Any:
        if not isinstance(r, dict):
            return None
        v = r.get("display_expected_price")
        if v is None:
            ps = (r.get("per_scenario") or {})
            cell = ps.get(target) or ps.get("base") or {}
            v = cell.get("display_price")
        return v

    has_blend_change = bool(deltas or weights_out or probs_out)
    note = None
    if has_blend_change:
        from .valuation_blend import compute_blend, BlendNotFound
        if deltas:
            mode = "reassume"
            scenarios = {target: {"assumption_overrides": deltas}}
        elif probs_out and not weights_out:
            mode = "reprobability"
            scenarios = None
        else:
            mode = "reweight"
            scenarios = None
        try:
            prior = compute_blend(symbol, mode="reweight")
            new = compute_blend(
                symbol, mode=mode, method_weights=weights_out,
                probabilities=probs_out, scenarios=scenarios,
            )
        except BlendNotFound:
            return {
                "type": "whatif_valuation", "ok": False, "symbol": symbol,
                "reason": "no_recent_verdict",
                "answer": f"No valuation on file for {symbol} to reprice.",
            }
        except Exception as e:
            log.warning("whatif_valuation blend failed for %s: %s", symbol, e)
            return {"type": "whatif_valuation", "ok": False, "symbol": symbol, "error": str(e)}
        prior_exp = _exp(prior)
        new_exp = _exp(new)
        note = new.get("note") if isinstance(new, dict) else None
    else:
        # Driver-only: anchor on the persisted expected price; no blend re-run.
        # Real rows store it under stress_summary; top-level is the test/simple shape.
        prior_exp = ck.get("expected_price")
        if prior_exp is None:
            prior_exp = (ck.get("stress_summary") or {}).get("expected_price")
        new_exp = prior_exp

    # Driver-EV overlay composes on top of the post-blend expected price.
    driver_ev = None
    if driver_overrides:
        from .driver_ev import compute_driver_ev_view
        driver_ev = compute_driver_ev_view(new_exp, _drivers_ctx, driver_overrides)
        if driver_ev.get("ok") and driver_ev.get("your_view") is not None:
            new_exp = driver_ev["your_view"]

    # 5. One-line answer + structured overrides for the canvas pre-apply.
    interpretation = str(mapped.get("interpretation") or "").strip()
    rationale = str(mapped.get("rationale") or "").strip()
    answer = _whatif_answer(symbol, clause, prior_exp, new_exp, interpretation)

    # Verdict for the canvas ValuationPanel (scenarios + view + base assumptions).
    verdict = _get_la_verdict({"symbol": symbol, "depth": "summary"}, user_id=user_id)

    overrides = {
        "scenario": target,
        "deltas": deltas,
        "weights": weights_out,
        "probabilities": probs_out,
        "driver_probabilities": driver_overrides or None,
        "label": _whatif_label(clause),
    }

    return {
        "type": "whatif_valuation",
        "ok": True,
        "symbol": symbol,
        "clause": clause,
        "answer": answer,
        "interpretation": interpretation or None,
        "rationale": rationale or None,
        "target_scenario": target,
        "overrides": overrides,
        "prior_expected": prior_exp,
        "new_expected": new_exp,
        "driver_contributions": (driver_ev.get("contributions") if isinstance(driver_ev, dict) else None),
        "verdict": verdict if isinstance(verdict, dict) and verdict.get("ok") else None,
        "note": note,
    }


_register(
    name="whatif_valuation",
    description=(
        "Answer a NATURAL-LANGUAGE 'what if' question about a stock's fair value when the "
        "change is QUALITATIVE or event-driven rather than a specific number. Use for clauses "
        "like 'what if NVDA datacenter growth stalls', 'what if rates stay higher for longer', "
        "'what if the moat erodes', 'what if margins compress', 'what if the recession hits'. "
        "It maps the scenario to GROUNDED DCF assumption changes (using the analyst's own "
        "narrative drivers and scenario assumptions), reprices the blended/expected fair value, "
        "and opens an interactive valuation panel with the change pre-applied. "
        "DO NOT use when the user gives a SPECIFIC NUMERIC assumption ('growth 8%', 'WACC 10%', "
        "'margins to 35%') — use quick_dcf for those. Requires a symbol."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "clause": {
                "type": "string",
                "description": (
                    "The natural-language what-if clause, e.g. 'datacenter growth stalls' or "
                    "'rates stay higher for longer'. Pass the user's scenario phrasing."
                ),
            },
        },
        "required": ["symbol", "clause"],
    },
    handler=_whatif_valuation,
)


# ---------------------------------------------------------------------------
# Tool: batch_whatif — one what-if scenario across a SET of symbols
# ---------------------------------------------------------------------------
_BATCH_WHATIF_MAX = 8


def _batch_whatif(params: dict, user_id: str | None = None) -> dict:
    """Apply one natural-language what-if clause to MULTIPLE symbols and compare the
    repriced fair values. Each symbol is grounded in its OWN analyst scenario drivers
    (the same clause moves each name realistically). Loops _whatif_valuation — so it
    costs ~one LLM mapping call per symbol; capped at _BATCH_WHATIF_MAX."""
    syms = [str(s).strip().upper() for s in (params.get("symbols") or []) if str(s).strip()]
    syms = list(dict.fromkeys(syms))[:_BATCH_WHATIF_MAX]
    clause = (params.get("clause") or params.get("query") or params.get("question") or "").strip()
    if len(syms) < 2:
        return {"type": "batch_whatif", "error": "provide 2+ symbols"}
    if not clause:
        return {"type": "batch_whatif", "error": "clause required (the scenario to apply)"}
    rows: list[dict] = []
    for s in syms:
        try:
            r = _whatif_valuation({"symbol": s, "clause": clause}, user_id=user_id)
        except Exception as e:
            rows.append({"symbol": s, "ok": False, "answer": f"failed: {e}"})
            continue
        if not isinstance(r, dict):
            continue
        prior, new = r.get("analyst_expected"), r.get("new_expected")
        move = None
        if isinstance(prior, (int, float)) and isinstance(new, (int, float)) and prior:
            move = round((new / prior - 1) * 100, 1)
        rows.append({
            "symbol": s,
            "ok": bool(r.get("ok")),
            "analyst_expected": prior,
            "new_expected": new,
            "move_pct": move,
            "answer": r.get("answer") or r.get("error") or r.get("message"),
        })
    rows.sort(key=lambda x: x["move_pct"] if isinstance(x.get("move_pct"), (int, float)) else -9999, reverse=True)
    return {
        "type": "batch_whatif",
        "clause": clause,
        "count": len(rows),
        "results": rows,
        "guidance": ("Same scenario applied to each symbol, each grounded in its own analyst "
                     "drivers. move_pct = repriced fair value vs that name's analyst base case."),
    }


_register(
    name="batch_whatif",
    description=(
        "Apply ONE what-if scenario to MULTIPLE symbols and compare the repriced fair values. "
        "Use for 'how would the inference supercycle hit NVDA, AMD and AVGO?', 'reprice my "
        "watchlist if rates stay higher for longer', or any cross-symbol what-if. Pass `symbols` "
        "(2-8 tickers) and a natural-language `clause`. Each name is grounded in its OWN analyst "
        "scenario drivers."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbols": {"type": "array", "items": {"type": "string"}, "description": "2-8 tickers"},
            "clause": {"type": "string", "description": "The scenario, e.g. 'the inference supercycle accelerates' or 'rates stay higher for longer'"},
        },
        "required": ["symbols", "clause"],
    },
    handler=_batch_whatif,
)


# ---------------------------------------------------------------------------
# Tool: sector_whatif — fan a what-if across a sector's top covered names
# ---------------------------------------------------------------------------
def _sector_whatif(params: dict, user_id: str | None = None) -> dict:
    """Apply one what-if clause across the top covered names in a SECTOR (resolve
    sector → top names by screener score → batch_whatif)."""
    sector = (params.get("sector") or "").strip()
    clause = (params.get("clause") or params.get("query") or params.get("question") or "").strip()
    if not sector:
        return {"type": "sector_whatif", "error": "sector required (e.g. Technology, Financials, Energy)"}
    if not clause:
        return {"type": "sector_whatif", "error": "clause required (the scenario to apply)"}
    top_n = max(2, min(int(params.get("top_n") or 6), _BATCH_WHATIF_MAX))
    try:
        from ..db import get_engine
        from sqlalchemy import text
        with get_engine().connect() as conn:
            resolved, available = _resolve_sector(conn, sector)
            if not resolved:
                return {"type": "sector_whatif", "sector": sector,
                        "error": f"Sector '{sector}' not recognized.",
                        "available_sectors": sorted(available)}
            rows = conn.execute(text("""
                SELECT symbol FROM screen_results
                WHERE sector = :sec AND run_ts = (SELECT MAX(run_ts) FROM screen_results)
                  AND score_total IS NOT NULL
                ORDER BY score_total DESC LIMIT :n
            """), {"sec": resolved, "n": top_n}).fetchall()
        syms = [r[0] for r in rows]
    except Exception as e:
        log.warning("sector_whatif(%s) failed: %s", sector, e)
        return {"type": "sector_whatif", "sector": sector, "error": str(e)}
    if len(syms) < 2:
        return {"type": "sector_whatif", "sector": resolved, "error": "not enough covered names in this sector"}
    out = _batch_whatif({"symbols": syms, "clause": clause}, user_id=user_id)
    out["type"] = "sector_whatif"
    out["sector"] = resolved
    return out


_register(
    name="sector_whatif",
    description=(
        "Apply ONE what-if scenario across the top covered names in a SECTOR and compare the "
        "repriced fair values. Use for 'what if rates rise 200bp across financials?', 'how does "
        "a demand drop hit semiconductors?'. Pass `sector` (e.g. Technology, Financials, Energy) "
        "and a natural-language `clause`; optional `top_n` (default 6, max 8)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "sector": {"type": "string", "description": "Sector name, e.g. Technology, Financials, Energy"},
            "clause": {"type": "string", "description": "The scenario to apply across the sector"},
            "top_n": {"type": "integer", "description": "How many top names to reprice (default 6, max 8)"},
        },
        "required": ["sector", "clause"],
    },
    handler=_sector_whatif,
)


# ===========================================================================
# Expectations-Engine agent interrogation (XE UX Phase B — ship-dark)
# ===========================================================================
# Five engine-native tools that let the chat agent EXPLAIN the Expectations
# Engine's output in natural language — the inversion ("what's priced in"), the
# fair-value distribution, a driver's posterior, the return decomposition, and
# the bear/base/bull scenario drivers + falsifiers. All read the STORED engine
# checklist (no engine re-run, zero LLM), so the numbers are byte-faithful to
# what the Brief panel shows.
#
# ENGINE-ONLY by contract: each reads the freshest analyst_research row with
# model_version='expectations_engine:v1' via `_load_engine_checklist`. On a
# legacy row (no engine coverage) they return {ok:False, reason:'no_engine_row'}
# — a clean no-op the agent surfaces as "no engine read on file yet"; they do
# NOT fall through to the LA blend (the LA has its own tools). The read is
# independent of `_sc_load_research_row`'s denylist (which excludes engine rows
# from the GENERAL chat context — that stays dark until the Phase-6 cutover);
# these tools are the deliberate, per-tool engine window that IS callable in dev.

_XE_MODEL_VERSION = "expectations_engine:v1"
_XE_DRIVERS = ("growth_y1", "growth_2_5", "margin", "terminal", "wacc")
_XE_DRIVER_LABEL = {
    "growth_y1": "near-term revenue growth (year 1)",
    "growth_2_5": "medium-term revenue growth (years 2–5)",
    "margin": "steady-state operating margin",
    "terminal": "terminal growth",
    "wacc": "discount rate (WACC)",
}
# Driver aliases so a natural-language driver name maps to the checklist key.
_XE_DRIVER_ALIASES = {
    "growth": "growth_2_5", "revenue growth": "growth_2_5",
    "revenue_growth": "growth_2_5", "growth_2_5": "growth_2_5",
    "medium-term growth": "growth_2_5", "near-term growth": "growth_y1",
    "growth_y1": "growth_y1", "year 1 growth": "growth_y1",
    "margin": "margin", "operating margin": "margin", "margins": "margin",
    "terminal": "terminal", "terminal growth": "terminal",
    "wacc": "wacc", "discount rate": "wacc", "cost of capital": "wacc",
}


def _xe_tools_enabled() -> bool:
    """Server-side ship-dark gate for the engine chat-edit BRANCH inside
    whatif_valuation (the 5 explain_* tools are always registered — they no-op
    cleanly on non-engine rows — but the whatif REROUTE to the engine bridge only
    fires when this is on). Defaults OFF; flipped at the Phase-6 cutover alongside
    XE_REPRICE_ENABLED + NEXT_PUBLIC_XE_BRIEF. Also honors XE_REPRICE_ENABLED so a
    dev enabling the bridge implicitly enables the routing."""
    v = os.getenv("XE_BRIEF_TOOLS", "").lower()
    if v in ("1", "true", "yes"):
        return True
    if v in ("0", "false", "no"):
        return False
    # unset → follow the bridge flag (so enabling the bridge in dev routes here)
    return os.getenv("XE_REPRICE_ENABLED", "0").lower() in ("1", "true", "yes")


def _load_engine_checklist(symbol: str) -> dict | None:
    """Load the freshest Expectations-Engine checklist for one symbol.

    Reads analyst_research WHERE model_version='expectations_engine:v1', newest
    first, and returns the parsed checklist_json (+ a shallow envelope with
    view/conviction/run_ts). This is DELIBERATELY separate from advisor's
    `_sc_load_research_row` (which denylists engine rows from the general chat
    context): these Phase-B tools are the per-tool engine window. Returns None
    on miss / non-engine-only DB. Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    from ..db import get_engine
    from sqlalchemy import text
    import json as _json
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT checklist_json, view, conviction, upside_pct, run_ts "
                "FROM analyst_research "
                "WHERE UPPER(symbol) = UPPER(:s) AND model_version = :mv "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": sym, "mv": _XE_MODEL_VERSION}).fetchone()
    except Exception as e:
        log.debug("_load_engine_checklist(%s) read failed: %s", sym, e)
        return None
    if not row or not row[0]:
        return None
    ck = row[0]
    if not isinstance(ck, dict):
        try:
            ck = _json.loads(ck)
        except Exception:
            return None
    if not isinstance(ck, dict):
        return None
    return {
        "checklist": ck,
        "view": row[1],
        "conviction": row[2],
        "upside_pct": row[3],
        "run_ts": str(row[4]) if row[4] is not None else None,
    }


def _xe_no_engine(tool: str, symbol: str) -> dict:
    return {
        "type": tool, "ok": False, "symbol": symbol,
        "reason": "no_engine_row",
        "answer": (
            f"I don't have an Expectations-Engine read on file for {symbol} yet "
            "(the engine is in burn-in and coverage is throttled). Open its page "
            "to see whatever Dawo has published, or ask me for the classic verdict."
        ),
    }


def _xe_stress(ck: dict) -> dict:
    return (ck.get("stress_summary") or {}) if isinstance(ck, dict) else {}


def _xe_quantiles(ck: dict) -> tuple:
    s = _xe_stress(ck)
    return s.get("fair_value_p10"), s.get("fair_value_p50"), s.get("fair_value_p90")


def _xe_usd(x) -> str:
    if not isinstance(x, (int, float)) or not math.isfinite(x):
        return "—"
    return f"${x:,.2f}" if x < 10 else f"${x:,.0f}"


def _xe_pct(x, digits: int = 1) -> str:
    if not isinstance(x, (int, float)) or not math.isfinite(x):
        return "—"
    return f"{'+' if x >= 0 else ''}{x * 100:.{digits}f}%"


# --- Tool 1: explain_priced_in ---------------------------------------------
def _xe_explain_priced_in(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "explain_priced_in", "ok": False, "error": "symbol required"}
    env = _load_engine_checklist(symbol)
    if not env:
        return _xe_no_engine("explain_priced_in", symbol)
    ck = env["checklist"]
    stress = _xe_stress(ck)
    p10, p50, p90 = _xe_quantiles(ck)
    spot = stress.get("spot")
    variant = ck.get("variant_perception")
    narrative = ck.get("narrative") if isinstance(ck.get("narrative"), dict) else {}
    thesis = narrative.get("thesis") if narrative.get("available") else None
    gap = None
    if isinstance(spot, (int, float)) and isinstance(p50, (int, float)) and spot:
        gap = round((p50 - spot) / spot, 4)
    answer = (thesis or variant
              or f"The engine's fair value centers on {_xe_usd(p50)} vs a price of {_xe_usd(spot)}.")
    return {
        "type": "explain_priced_in", "ok": True, "symbol": symbol,
        "answer": answer,
        "variant_perception": variant,
        "spot": spot, "fair_value_p50": p50,
        "fv_vs_spot_gap": gap,
        "p_beat_sector_pct": ck.get("p_beat_sector_pct"),
        "guidance": ("The 'gap' is what the price is implicitly assuming vs the "
                     "base-rate-anchored fair value: a positive gap = the price "
                     "is cheaper than the engine's center (upside), negative = "
                     "the price already embeds more than the base rates support."),
    }


# --- Tool 2: explain_fair_value_distribution -------------------------------
def _xe_explain_fair_value_distribution(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "explain_fair_value_distribution", "ok": False, "error": "symbol required"}
    env = _load_engine_checklist(symbol)
    if not env:
        return _xe_no_engine("explain_fair_value_distribution", symbol)
    ck = env["checklist"]
    stress = _xe_stress(ck)
    p10, p50, p90 = _xe_quantiles(ck)
    spot = stress.get("spot")
    width = None
    if isinstance(p10, (int, float)) and isinstance(p90, (int, float)) and isinstance(p50, (int, float)) and p50:
        width = round((p90 - p10) / p50, 4)
    downside = None
    if isinstance(p10, (int, float)) and isinstance(spot, (int, float)) and spot:
        downside = round((p10 - spot) / spot, 4)
    upside = None
    if isinstance(p90, (int, float)) and isinstance(spot, (int, float)) and spot:
        upside = round((p90 - spot) / spot, 4)
    pbeat = ck.get("p_beat_sector_pct")
    answer = (
        f"The engine's fair value for {symbol} is a distribution, not a point: "
        f"downside {_xe_usd(p10)} · base {_xe_usd(p50)} · upside {_xe_usd(p90)}"
        + (f", a {round(width * 100)}%-of-base spread" if width is not None else "")
        + (f". From {_xe_usd(spot)} that's {_xe_pct(downside)} to {_xe_pct(upside)}"
           if downside is not None and upside is not None else "")
        + (f"; {round(pbeat)}% chance it beats its sector over the horizon."
           if isinstance(pbeat, (int, float)) else ".")
    )
    return {
        "type": "explain_fair_value_distribution", "ok": True, "symbol": symbol,
        "answer": answer,
        "quantiles": {"p10": p10, "p50": p50, "p90": p90},
        "spot": spot,
        "width_of_base": width,
        "downside_pct": downside, "upside_pct": upside,
        "p_beat_sector_pct": pbeat,
    }


# --- Tool 3: explain_driver_posterior --------------------------------------
def _xe_resolve_driver(name: str) -> str | None:
    if not name:
        return None
    n = str(name).strip().lower()
    if n in _XE_DRIVERS:
        return n
    return _XE_DRIVER_ALIASES.get(n)


def _xe_explain_driver_posterior(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "explain_driver_posterior", "ok": False, "error": "symbol required"}
    driver = _xe_resolve_driver(params.get("driver") or params.get("name") or "")
    if not driver:
        return {"type": "explain_driver_posterior", "ok": False, "symbol": symbol,
                "error": "driver required",
                "answer": "Which driver — growth, margin, terminal, or WACC?"}
    env = _load_engine_checklist(symbol)
    if not env:
        return _xe_no_engine("explain_driver_posterior", symbol)
    ck = env["checklist"]
    posteriors = ck.get("driver_posteriors") if isinstance(ck.get("driver_posteriors"), dict) else {}
    p = posteriors.get(driver) if isinstance(posteriors.get(driver), dict) else None
    mean = p.get("mean") if p else None
    sd = p.get("sd") if p else None
    p_exceed = ck.get("p_exceed") if isinstance(ck.get("p_exceed"), dict) else {}
    pe = p_exceed.get(driver)
    label = _XE_DRIVER_LABEL.get(driver, driver)
    if mean is None:
        return {"type": "explain_driver_posterior", "ok": True, "symbol": symbol,
                "driver": driver,
                "answer": f"The engine didn't publish a posterior for {label} on {symbol}."}
    # every driver here is a rate (fractions) → render as %
    mean_s = _xe_pct(mean)
    sd_s = _xe_pct(sd, 2) if sd is not None else "—"
    answer = (
        f"The engine's posterior for {label} on {symbol} centers on {mean_s}"
        + (f" ± {sd_s} (1σ)" if sd is not None else "")
        + (f", with a {round(pe * 100)}% chance of exceeding the cohort base rate."
           if isinstance(pe, (int, float)) else ".")
    )
    return {
        "type": "explain_driver_posterior", "ok": True, "symbol": symbol,
        "driver": driver, "label": label,
        "answer": answer,
        "posterior": {"mean": mean, "sd": sd},
        "p_exceed": pe,
    }


# --- Tool 4: explain_return_decomposition ----------------------------------
def _xe_explain_return_decomposition(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "explain_return_decomposition", "ok": False, "error": "symbol required"}
    env = _load_engine_checklist(symbol)
    if not env:
        return _xe_no_engine("explain_return_decomposition", symbol)
    ck = env["checklist"]
    er = ck.get("expected_return") if isinstance(ck.get("expected_return"), dict) else {}
    carry = er.get("carry")
    fund = er.get("fundamental")
    rer = er.get("rerating")
    total = er.get("expected_return")
    if total is None:
        parts = [x for x in (carry, fund, rer) if isinstance(x, (int, float))]
        total = sum(parts) if parts else None
    if not any(isinstance(x, (int, float)) for x in (carry, fund, rer)):
        return {"type": "explain_return_decomposition", "ok": True, "symbol": symbol,
                "answer": f"The engine didn't publish a return decomposition for {symbol}."}
    legs = []
    if isinstance(carry, (int, float)):
        legs.append(f"carry {_xe_pct(carry)}")
    if isinstance(fund, (int, float)):
        legs.append(f"fundamental {_xe_pct(fund)}")
    if isinstance(rer, (int, float)):
        legs.append(f"rerating {_xe_pct(rer)}")
    answer = (
        f"The engine's expected annual return for {symbol}"
        + (f" of {_xe_pct(total)}" if isinstance(total, (int, float)) else "")
        + " breaks into " + " + ".join(legs) + "."
    )
    return {
        "type": "explain_return_decomposition", "ok": True, "symbol": symbol,
        "answer": answer,
        "expected_return": {"carry": carry, "fundamental": fund,
                            "rerating": rer, "expected_return": total},
        "guidance": ("Carry = shareholder yield you're paid to hold; fundamental "
                     "= earnings-power compounding; rerating = the multiple "
                     "converging toward fair. A return leaning on rerating is more "
                     "sentiment-dependent than one carried by fundamentals."),
    }


# --- Tool 5: explain_scenario_drivers --------------------------------------
def _xe_explain_scenario_drivers(params: dict, user_id: str | None = None) -> dict:
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "explain_scenario_drivers", "ok": False, "error": "symbol required"}
    env = _load_engine_checklist(symbol)
    if not env:
        return _xe_no_engine("explain_scenario_drivers", symbol)
    ck = env["checklist"]
    scenarios = ck.get("scenarios") if isinstance(ck.get("scenarios"), list) else []
    if not scenarios:
        return {"type": "explain_scenario_drivers", "ok": True, "symbol": symbol,
                "answer": f"The engine didn't publish bear/base/bull scenarios for {symbol}."}
    want = (params.get("scenario") or "").strip().lower()
    rows = []
    lines = []
    for sc in scenarios:
        if not isinstance(sc, dict):
            continue
        kind = sc.get("kind")
        if want in ("bear", "base", "bull") and kind != want:
            continue
        trig = sc.get("trigger") if isinstance(sc.get("trigger"), dict) else {}
        rows.append({
            "kind": kind, "fair_value": sc.get("fair_value"),
            "upside_pct": sc.get("upside_pct"),
            "dominant_driver": sc.get("dominant_driver"),
            "driver_readout": sc.get("driver_readout"),
            "trigger": trig or None,
        })
        tprose = None
        if trig.get("metric") and trig.get("comparator") and trig.get("threshold") is not None:
            tprose = (f"watch: {trig.get('metric')} {trig.get('comparator')} "
                      f"{trig.get('threshold')}{(' ' + str(trig.get('unit'))) if trig.get('unit') else ''}")
        lines.append(
            f"{str(kind).capitalize()} ({_xe_usd(sc.get('fair_value'))}"
            + (f", {_xe_pct(sc.get('upside_pct'))}" if isinstance(sc.get('upside_pct'), (int, float)) else "")
            + f"): driven by {sc.get('dominant_driver') or 'mixed drivers'}"
            + (f"; {tprose}" if tprose else "") + "."
        )
    if not rows:
        return {"type": "explain_scenario_drivers", "ok": True, "symbol": symbol,
                "answer": f"No {want} scenario on file for {symbol}."}
    answer = " ".join(lines)
    return {
        "type": "explain_scenario_drivers", "ok": True, "symbol": symbol,
        "answer": answer,
        "scenarios": rows,
        "guidance": ("Each scenario's 'trigger' is a falsifiable condition — the "
                     "same one you can adopt as a revisit condition when you log a "
                     "conviction, so the record resolves itself when the fact turns."),
    }


_register(
    name="explain_priced_in",
    description=(
        "Explain what the market price is IMPLICITLY ASSUMING for a stock, per the "
        "Expectations Engine — the inversion / 'what's priced in' read. Use for "
        "'what is the price assuming for NVDA?', 'is NVDA pricing in too much?', "
        "'what does the market expect here?'. Reads the engine's stored fair-value "
        "center + variant perception (no re-run). Engine-only — returns a clean "
        "no-engine note on names without an engine read."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_xe_explain_priced_in,
)

_register(
    name="explain_fair_value_distribution",
    description=(
        "Explain the Expectations Engine's FAIR-VALUE DISTRIBUTION for a stock — its "
        "width, downside, and upside (p10/p50/p90) + the probability it beats its "
        "sector. Use for 'how wide is the fair value on NVDA?', 'what's the downside "
        "case?', 'how much conviction is in this range?'. Reads the stored engine "
        "distribution (no re-run). Engine-only."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_xe_explain_fair_value_distribution,
)

_register(
    name="explain_driver_posterior",
    description=(
        "Explain the Expectations Engine's POSTERIOR for one valuation driver "
        "(growth, margin, terminal growth, or WACC) — its mean, spread (sd), and the "
        "probability it exceeds the cohort base rate. Use for 'what growth is the "
        "engine assuming for NVDA?', 'how confident is Dawo on margins?', 'what "
        "discount rate?'. Reads the stored driver posteriors (no re-run). Engine-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "driver": {"type": "string", "description": "One of: growth, margin, terminal, wacc"},
        },
        "required": ["symbol", "driver"],
    },
    handler=_xe_explain_driver_posterior,
)

_register(
    name="explain_return_decomposition",
    description=(
        "Explain the Expectations Engine's EXPECTED-RETURN DECOMPOSITION for a stock "
        "— how much of the expected annual return is carry (yield) vs fundamental "
        "(earnings compounding) vs rerating (multiple convergence). Use for 'where "
        "does the return on NVDA come from?', 'is this a rerating story or "
        "fundamentals?'. Reads the stored decomposition (no re-run). Engine-only."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_xe_explain_return_decomposition,
)

_register(
    name="explain_scenario_drivers",
    description=(
        "Explain the Expectations Engine's BEAR/BASE/BULL scenarios for a stock — "
        "each scenario's fair value, its dominant driver, and its falsifiable "
        "trigger (the metric/threshold that would confirm it). Use for 'what's the "
        "bear case on NVDA?', 'what has to break for the downside?', 'what would "
        "confirm the bull?'. Pass an optional `scenario` (bear|base|bull) to focus "
        "one. Reads the stored scenarios (no re-run). Engine-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "scenario": {"type": "string", "description": "Optional: bear, base, or bull"},
        },
        "required": ["symbol"],
    },
    handler=_xe_explain_scenario_drivers,
)


# ---------------------------------------------------------------------------
# Tool: assumption_sweep — absolute-range sensitivity ("growth & WACC ±5pp each")
# ---------------------------------------------------------------------------
# var name -> (baseline-DCF output key for the base value, quick_dcf override key, is_pct, label)
_SWEEP_VARS = {
    "growth": ("revenue_cagr", "revenue_growth", True, "growth"),
    "revenue_growth": ("revenue_cagr", "revenue_growth", True, "growth"),
    "wacc": ("wacc_used", "wacc", True, "wacc"),
    "margin": ("ebitda_margin_y5", "margin_y5", True, "margin"),
    "terminal_growth": ("terminal_growth", "terminal_growth", True, "terminal growth"),
    "exit_multiple": ("exit_multiple_used", "exit_multiple", False, "exit multiple"),
}


def _assumption_sweep(params: dict, user_id: str | None = None) -> dict:
    """Sweep 1-2 DCF assumptions over an ABSOLUTE range (e.g. growth & WACC ±5pp
    each) and reprice the fair value at each point — a band (1 var) or a grid
    (2 vars). Distinct from sensitivity_analysis (relative ±% tornado): this is
    'show the fair value as growth goes 35/40/45% and WACC 8/13/18%'. Anchors on
    the symbol's actual baseline DCF assumptions and reprices each point via
    quick_dcf (the persisted base_assumptions blob is sparse, so we read the live
    baseline instead)."""
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "assumption_sweep", "error": "symbol required"}
    gate = _symbol_coverage_gate("assumption_sweep", symbol, user_id)
    if gate:
        return gate
    vars_in = params.get("vars") or params.get("assumptions") or []
    if isinstance(vars_in, str):
        vars_in = [vars_in]
    resolved = []
    for v in vars_in:
        key = str(v).strip().lower().replace(" ", "_")
        if key in _SWEEP_VARS:
            resolved.append(_SWEEP_VARS[key])
    resolved = resolved[:2]
    if not resolved:
        return {"type": "assumption_sweep", "symbol": symbol,
                "error": "specify 1-2 of: growth, wacc, margin, terminal_growth, exit_multiple"}
    try:
        range_pp = float(params.get("range_pp") or 5)
    except (TypeError, ValueError):
        range_pp = 5.0
    try:
        # Baseline DCF — gives the actual base growth/WACC/margin/etc. + the base price.
        baseline = _quick_dcf({"symbol": symbol}, user_id=user_id)
        if not isinstance(baseline, dict) or baseline.get("error") or baseline.get("implied_price") is None:
            return {"type": "assumption_sweep", "symbol": symbol,
                    "answer": f"No DCF baseline available for {symbol} to sweep — open its page to analyze it first."}

        def _price(ovr: dict):
            r = _quick_dcf({"symbol": symbol, **ovr}, user_id=user_id)
            v = r.get("implied_price") if isinstance(r, dict) else None
            return round(float(v), 2) if isinstance(v, (int, float)) else None

        def _points(base_key: str, is_pct: bool):
            b = baseline.get(base_key)
            if not isinstance(b, (int, float)):
                return None, None
            d = (range_pp / 100.0) if is_pct else range_pp
            lo = max(b - d, 0.0001) if is_pct else max(b - d, 0.1)
            return [round(lo, 5), round(b, 5), round(b + d, 5)], round(b, 5)

        bk1, ok1, ip1, l1 = resolved[0]
        pts1, base1 = _points(bk1, ip1)
        if pts1 is None:
            return {"type": "assumption_sweep", "symbol": symbol, "error": f"no base value for {l1}"}
        if len(resolved) == 1:
            band = [{"v1": v1, "price": _price({ok1: v1})} for v1 in pts1]
            return {"type": "assumption_sweep", "symbol": symbol, "range_pp": range_pp,
                    "axis1": l1, "is_pct1": ip1, "base_value_1": base1, "band": band}
        bk2, ok2, ip2, l2 = resolved[1]
        pts2, base2 = _points(bk2, ip2)
        grid = [[{"v1": v1, "v2": v2, "price": _price({ok1: v1, ok2: v2})} for v2 in pts2] for v1 in pts1]
        return {"type": "assumption_sweep", "symbol": symbol, "range_pp": range_pp,
                "axis1": l1, "is_pct1": ip1, "base_value_1": base1,
                "axis2": l2, "is_pct2": ip2, "base_value_2": base2, "grid": grid}
    except Exception as e:
        log.exception("assumption_sweep failed for %s: %s", symbol, e)
        return {"type": "assumption_sweep", "symbol": symbol, "error": str(e)}


_register(
    name="assumption_sweep",
    description=(
        "Sweep 1-2 DCF assumptions over an ABSOLUTE range and reprice the fair value at each "
        "point — a band (one variable) or a grid (two). Use for 'show NVDA's fair value with "
        "growth and WACC ±5pp each', 'how does fair value move as growth goes 13/18/23%?'. Pass "
        "`vars` (1-2 of: growth, wacc, margin, terminal_growth, exit_multiple) and `range_pp` "
        "(absolute ± in percentage points, default 5). Distinct from sensitivity_analysis (which "
        "ranks relative ±% shocks). Single symbol; requires a valuation on file."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "vars": {"type": "array", "items": {"type": "string"},
                     "description": "1-2 of: growth, wacc, margin, terminal_growth, exit_multiple"},
            "range_pp": {"type": "number", "description": "Absolute ± range in percentage points (default 5)"},
        },
        "required": ["symbol", "vars"],
    },
    handler=_assumption_sweep,
)


# ---------------------------------------------------------------------------
# Tool: compare_my_assumptions — diff the user's own model vs Dawo + reprice
# ---------------------------------------------------------------------------
# The IMPORT→DIFF half of the file round-trip (M2.1 import + M1c export). The
# user imports/attaches their own valuation model (or an edited Dawo memo); the
# advisor extracts their assumptions from the document and passes them here. We
# clamp to the same safe bands as whatif, diff vs the analyst's base case, and
# reprice the base scenario via the SAME compute_blend engine — so the user sees
# exactly how THEIR numbers move the fair value, anchored to our model.

def _compare_my_assumptions(params: dict, user_id: str | None = None) -> dict:
    """Diff the user's valuation assumptions vs the analyst base + reprice."""
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"type": "compare_my_assumptions", "ok": False, "error": "symbol required"}

    ua = params.get("user_assumptions") or params.get("assumptions") or {}
    if not isinstance(ua, dict) or not ua:
        return {
            "type": "compare_my_assumptions", "ok": False, "symbol": symbol,
            "error": "no_assumptions",
            "answer": (
                f"Share your model's assumptions for {symbol} (revenue growth, margin, "
                "discount rate, terminal growth, or exit multiple) and I'll compare them "
                "to ours and reprice."
            ),
        }

    gate = _symbol_coverage_gate("compare_my_assumptions", symbol, user_id)
    if gate:
        return gate

    # 1. Analyst base assumptions (authoritative, via the canonical verdict).
    verdict = _get_la_verdict({"symbol": symbol, "depth": "summary"}, user_id=user_id)
    if not (isinstance(verdict, dict) and verdict.get("ok")):
        return {
            "type": "compare_my_assumptions", "ok": False, "symbol": symbol,
            "reason": "no_recent_verdict",
            "answer": (
                f"I don't have a Dawo Research valuation on file for {symbol} yet, so I "
                "can't compare your model to ours. Open its page to analyze it first."
            ),
        }
    analyst = _normalize_base_assumptions(verdict.get("base_assumptions"))
    if not analyst:
        return {
            "type": "compare_my_assumptions", "ok": False, "symbol": symbol,
            "error": "no_base_assumptions",
            "answer": (
                f"My valuation for {symbol} doesn't expose editable DCF assumptions to "
                "compare against right now."
            ),
        }

    # 2. Clamp the user's values to the safe bands + diff vs analyst (material only).
    #    The user only sends keys they changed, so a key with no analyst baseline
    #    (e.g. tax/capex/ΔNWC/net_debt/diluted_shares — not in base_assumptions)
    #    still reprices; its diff shows analyst "—" and no direction.
    diffs: list[dict] = []
    changed: dict[str, float] = {}
    for k in _OVERRIDE_KEYS:
        if ua.get(k) is None:
            continue
        uv = _clamp_band(k, ua[k])
        if uv is None:
            continue
        av = analyst.get(k)
        if av is not None and abs(uv - av) <= _ASSUMPTION_EPS.get(k, 1e-6):
            continue  # immaterial vs a known baseline
        changed[k] = uv
        diffs.append({
            "key": k,
            "label": _ASSUMPTION_LABEL.get(k, k),
            "analyst_value": av,
            "your_value": uv,
            "is_pct": k in _ASSUMPTION_IS_PCT,
            "direction": (None if av is None else ("higher" if uv > av else "lower")),
        })

    if not changed:
        return {
            "type": "compare_my_assumptions", "ok": True, "symbol": symbol,
            "diffs": [], "matches": True,
            "analyst_expected": verdict.get("expected_price"),
            "new_expected": verdict.get("expected_price"),
            "answer": (
                f"Your assumptions for {symbol} line up with ours — no material "
                "differences, so the fair value is unchanged."
            ),
            "verdict": verdict,
        }

    # 3. Reprice the BASE scenario via the shared blend engine.
    from .valuation_blend import compute_blend, BlendNotFound
    try:
        prior = compute_blend(symbol, mode="reweight")
        new = compute_blend(symbol, mode="reassume", scenarios={"base": {"assumption_overrides": changed}})
    except BlendNotFound:
        return {
            "type": "compare_my_assumptions", "ok": False, "symbol": symbol,
            "reason": "no_recent_verdict",
            "answer": f"No valuation on file for {symbol} to reprice.",
        }
    except Exception as e:
        log.warning("compare_my_assumptions blend failed for %s: %s", symbol, e)
        return {"type": "compare_my_assumptions", "ok": False, "symbol": symbol, "error": str(e)}

    def _exp(r: Any) -> Any:
        if not isinstance(r, dict):
            return None
        v = r.get("display_expected_price")
        if v is None:
            cell = (r.get("per_scenario") or {}).get("base") or {}
            v = cell.get("display_price")
        return v

    analyst_exp = _exp(prior)
    new_exp = _exp(new)

    # 4. One-line answer + canvas overrides (pre-apply the user's deltas).
    answer = _whatif_answer(symbol, "your model", analyst_exp, new_exp, "based on your assumptions")

    return {
        "type": "compare_my_assumptions",
        "ok": True,
        "symbol": symbol,
        "diffs": diffs,
        "matches": False,
        "analyst_expected": analyst_exp,
        "new_expected": new_exp,
        "answer": answer,
        "overrides": {"scenario": "base", "deltas": changed, "label": "your model"},
        "verdict": verdict if isinstance(verdict, dict) and verdict.get("ok") else None,
        "note": (new.get("note") if isinstance(new, dict) else None),
    }


_register(
    name="compare_my_assumptions",
    description=(
        "Compare the USER'S OWN valuation assumptions — from a model, spreadsheet, or edited "
        "memo they imported/attached to the chat — against Dawo's analyst base-case assumptions, "
        "and reprice the fair value with THEIR numbers. Use when the user shares or imports a "
        "DCF/model/memo and asks how it compares, what's different, or how their assumptions "
        "change the value. Extract their assumptions from the attached document and pass them in "
        "`user_assumptions` as decimals (growth 0.08 = 8%, margin 0.22 = 22%, wacc 0.10 = 10%, "
        "terminal_growth 0.025, exit_multiple 18). Only include assumptions the document actually "
        "states. Requires a symbol."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
            "user_assumptions": {
                "type": "object",
                "description": "The user's DCF assumptions extracted from their document, as decimals.",
                "properties": {
                    "revenue_growth_cagr": {"type": "number", "description": "5y revenue growth CAGR as decimal (0.14 = 14%)"},
                    "margin_y5": {"type": "number", "description": "Year-5 operating/EBITDA margin as decimal (0.30 = 30%)"},
                    "wacc_override": {"type": "number", "description": "Discount rate / WACC as decimal (0.10 = 10%)"},
                    "terminal_growth": {"type": "number", "description": "Terminal growth rate as decimal (0.025 = 2.5%)"},
                    "exit_multiple": {"type": "number", "description": "Exit EV/EBITDA multiple (e.g. 18)"},
                },
            },
        },
        "required": ["symbol", "user_assumptions"],
    },
    handler=_compare_my_assumptions,
)


# ---------------------------------------------------------------------------
# Tool: run_research_plan — the agentic "do multi-step work" flagship
# ---------------------------------------------------------------------------
# The marquee promise: ONE request → Dawo screens, fans out PERSISTED Lead
# Analyst verdicts per candidate (fast reads — never a fresh minutes-long
# analysis), checks portfolio fit, ranks + sizes deterministically, makes ONE
# structured-LLM synthesis call (deterministic fallback), and returns a ranked
# allocation + phased entry plan with the work shown. Pro-gated, research-only,
# NEVER places a trade. Flag: RESEARCH_PLAN_ENABLED.

RESEARCH_PLAN_ENABLED = os.getenv("RESEARCH_PLAN_ENABLED", "1").lower() in ("1", "true", "yes")
RESEARCH_PLAN_MAX_N = int(os.getenv("RESEARCH_PLAN_MAX_N", "5"))
RESEARCH_PLAN_TRANCHES = int(os.getenv("RESEARCH_PLAN_TRANCHES", "3"))
RESEARCH_PLAN_MAX_POS_PCT = float(os.getenv("RESEARCH_PLAN_MAX_POS_PCT", "12"))
RESEARCH_PLAN_MAX_SECTOR_PCT = float(os.getenv("RESEARCH_PLAN_MAX_SECTOR_PCT", "30"))
RESEARCH_PLAN_CASH_BUFFER_PCT = float(os.getenv("RESEARCH_PLAN_CASH_BUFFER_PCT", "5"))
_RP_DISCLAIMER = (
    "This is research, not personalized investment advice. The allocation and phasing are "
    "illustrative — verify against your own goals, constraints, and risk tolerance before acting. "
    "Dawo does not place trades."
)
_RP_VIEW_RANK = {"POSITIVE": 0, "NEUTRAL": 1, "NEGATIVE": 2}


def _rp_num(v, default=0.0):
    try:
        f = float(v)
        return f if f == f else default  # NaN guard
    except (TypeError, ValueError):
        return default


def _rp_criteria_summary(filters) -> str | None:
    if not isinstance(filters, list) or not filters:
        return None
    parts = [f"{f.get('field')} {f.get('operator')} {f.get('value')}"
             for f in filters[:6] if isinstance(f, dict)]
    return ", ".join(parts) or None


def _rp_normalize(raw: dict, cap: float, budget: float) -> dict:
    """Normalize weights to sum to `budget`, no item above `cap` (water-filling)."""
    items = {k: max(0.0, _rp_num(v)) for k, v in (raw or {}).items()}
    if not items:
        return {}
    total = sum(items.values())
    if total <= 0:
        eq = min(cap, budget / len(items))
        return {k: eq for k in items}
    weights = {k: v / total * budget for k, v in items.items()}
    for _ in range(12):
        over = {k: w for k, w in weights.items() if w > cap + 1e-9}
        if not over:
            break
        excess = sum(w - cap for w in over.values())
        for k in over:
            weights[k] = cap
        under = {k: w for k, w in weights.items() if w < cap - 1e-9}
        und_total = sum(under.values())
        if und_total <= 0:
            break
        for k in under:
            weights[k] += excess * (weights[k] / und_total)
    return weights


def _rp_phasing(selected: list[dict]) -> list[dict]:
    n = len(selected)
    t = max(1, min(RESEARCH_PLAN_TRANCHES, n))
    offsets = [0, 14, 30, 45, 60]
    tranches: list[list[str]] = [[] for _ in range(t)]
    for i, c in enumerate(selected):
        tranches[i % t].append(c["symbol"])
    return [{"tranche": i + 1, "symbols": syms,
             "day_offset": offsets[i] if i < len(offsets) else 30 * i,
             "note": "Initial entry" if i == 0 else "Average in"}
            for i, syms in enumerate(tranches) if syms]


def _rp_synthesize(selected, seed, fit, sector_weights, objective, amount, phased):
    """ONE structured-LLM synthesis call with a deterministic fallback. Returns
    (synth_dict, source) where source is 'llm' or 'deterministic'."""
    import json as _json

    fb_ranking = [{"rank": i + 1, "symbol": c["symbol"],
                   "rationale": f"Conviction {int(_rp_num(c.get('conviction_score')))}, {(c.get('view') or '').title()} view"}
                  for i, c in enumerate(selected)]
    fb = {
        "allocation": [{"symbol": c["symbol"], "_w": seed.get(c["symbol"], 0.0)} for c in selected],
        "ranking": fb_ranking,
        "phasing": _rp_phasing(selected) if phased else None,
        "rationale_by_sym": {c["symbol"]: f"{(c.get('view') or '').title()} view; sized by conviction." for c in selected},
        "overall_rationale": (f"Allocating across {len(selected)} names ranked by our conviction and risk/reward"
                              + (f", phased over ~{RESEARCH_PLAN_TRANCHES} tranches to average in." if phased else ".")),
    }
    try:
        from ..integrations.openai_llm import call_openai_json
        cand_brief = [{
            "symbol": c["symbol"], "sector": c.get("sector"), "view": c.get("view"),
            "conviction": c.get("conviction_score"), "upside_pct": c.get("upside_pct"),
            "risk_reward": c.get("risk_reward_ratio"),
            "fills_gap": c["symbol"] in fit.get("fills_gaps", []),
            "seed_pct": round(seed.get(c["symbol"], 0) * 100, 1),
        } for c in selected]

        # Phase 4c (real-economy depth program): enrich each candidate with its
        # industry's forward demand/supply balance + variant-vs-consensus, so the
        # strategist can lean (within the existing +/-5pt guardrail) toward names
        # in demand-favored / Street-mispriced industries. Flag-gated, ship-dark.
        fd_note = ""
        if os.getenv("RESEARCH_PLAN_FORWARD_DEMAND_ENABLED", "0").lower() in ("1", "true", "yes"):
            try:
                from ..db import get_engine as _ge
                from sqlalchemy import text as _t2
                syms = [c["symbol"] for c in selected]
                with _ge().connect() as _c:
                    ph = ",".join(f":s{i}" for i in range(len(syms)))
                    prm = {f"s{i}": s for i, s in enumerate(syms)}
                    ind_rows = _c.execute(_t2(
                        f"SELECT symbol, industry FROM company_profiles WHERE symbol IN ({ph})"
                    ), prm).fetchall() if syms else []
                    sym_ind = {r[0]: r[1] for r in ind_rows if r[1]}
                    io_rows = _c.execute(_t2("""
                        SELECT io.industry, io.demand_supply_balance, io.variant_vs_consensus_json
                        FROM industry_outlook io
                        JOIN (SELECT industry, MAX(as_of_date) md FROM industry_outlook GROUP BY industry) l
                          ON l.industry = io.industry AND l.md = io.as_of_date
                        WHERE io.demand_supply_balance IS NOT NULL
                    """)).fetchall()
                io_map: dict = {}
                for r in io_rows:
                    try:
                        vc = _json.loads(r[2]) if isinstance(r[2], str) else (r[2] or None)
                    except Exception:
                        vc = None
                    io_map[str(r[0]).strip().lower()] = (
                        float(r[1]) if r[1] is not None else None,
                        (vc.get("claim") if isinstance(vc, dict) and vc.get("has_variant") else None),
                    )
                any_fd = False
                for cb in cand_brief:
                    ind = sym_ind.get(cb["symbol"])
                    bv = io_map.get(ind.strip().lower()) if ind else None
                    if bv:
                        cb["forward_demand_balance"] = bv[0]
                        if bv[1]:
                            cb["forward_demand_variant"] = bv[1]
                        any_fd = True
                if any_fd:
                    fd_note = (
                        " Each candidate may carry a forward_demand_balance (Dawo's INDEPENDENT "
                        "demand/supply read, -1..+1; + = demand outrunning supply) and a "
                        "forward_demand_variant (where it diverges from consensus). Within the "
                        "+/-5pt guardrail, lean weight toward higher forward_demand_balance names "
                        "and cite the variant in the rationale where it applies."
                    )
            except Exception:
                fd_note = ""

        system = (
            "You are Dawo's portfolio strategist. You are given screened candidates, each with our "
            "existing Dawo Research verdict, a deterministic seed allocation (%), and the user's portfolio "
            "concentration. Refine the RANKING and write the RATIONALE narrative. You may nudge weights "
            "within +/-5 absolute points of the seed but must keep positions modest and favor names that "
            "fill the user's sector gaps. This is research, not advice — never tell the user to place a trade."
            + fd_note
        )
        user = _json.dumps({
            "objective": objective or "balanced quality growth",
            "amount_usd": amount,
            "candidates": cand_brief,
            "portfolio_fit": {"sector_weights": sector_weights, "fills_gaps": fit.get("fills_gaps", []),
                              "hhi": fit.get("current_hhi")},
            "phased": phased,
        })
        schema_hint = {
            "ranking": "list of {symbol: str, rank: int, rationale: str}",
            "allocation": "list of {symbol: str, pct_of_plan: number (0-100), positioning_rationale: str}",
            "phasing": "list of {tranche: int, symbols: list of str, day_offset: int, note: str}",
            "overall_rationale": "str, 2-3 sentences tying the plan to the objective + portfolio fit",
        }
        out = call_openai_json(system, user, schema_hint, use_case="advisor_agentic")
        if not isinstance(out, dict):
            return fb, "deterministic"
        sel_syms = {c["symbol"] for c in selected}
        alloc, rationale_by_sym = [], {}
        for a in (out.get("allocation") or []):
            if not isinstance(a, dict):
                continue
            sym = str(a.get("symbol") or "").upper()
            if sym not in sel_syms:
                continue
            alloc.append({"symbol": sym, "_w": max(0.0, _rp_num(a.get("pct_of_plan")) / 100.0)})
            if a.get("positioning_rationale"):
                rationale_by_sym[sym] = str(a["positioning_rationale"])[:240]
        ranking = [{"rank": int(_rp_num(r.get("rank"), i + 1)), "symbol": str(r["symbol"]).upper(),
                    "rationale": str(r.get("rationale") or "")[:240]}
                   for i, r in enumerate(out.get("ranking") or [])
                   if isinstance(r, dict) and str(r.get("symbol") or "").upper() in sel_syms]
        phasing = None
        if phased:
            ph = out.get("phasing")
            phasing = ph if isinstance(ph, list) and ph else fb["phasing"]
        return ({
            "allocation": alloc or fb["allocation"],
            "ranking": ranking or fb_ranking,
            "phasing": phasing,
            "rationale_by_sym": rationale_by_sym or fb["rationale_by_sym"],
            "overall_rationale": str(out.get("overall_rationale") or fb["overall_rationale"])[:600],
        }, "llm")
    except Exception as e:
        log.warning("research_plan synthesis failed: %s", e)
        return fb, "deterministic"


def _run_research_plan(params: dict, user_id: str | None = None) -> dict:
    """Agentic do-the-work flow: screen → verdicts → fit → ranked allocation + phasing."""
    if not RESEARCH_PLAN_ENABLED:
        return {"type": "research_plan", "ok": False, "error": "feature_disabled"}

    query = (params.get("screen_query") or params.get("query") or "").strip()
    if not query:
        return {"type": "research_plan", "ok": False, "error": "screen_query required",
                "user_message": "Tell me what to screen for (e.g. 'quality growth tech under $50B')."}

    # STEP 0 — Pro gate (this flow is heavier than a single verdict read).
    try:
        from ..core.config import settings as _settings
        gating = getattr(_settings, "PLAN_GATING_ENABLED", True)
    except Exception:
        gating = True
    if gating and user_id:
        try:
            from .billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                return {
                    "type": "research_plan", "ok": True, "gated": True,
                    "upgrade_feature": "agentic_research_plan",
                    "user_message": ("Building a full research plan — screen, deep-dive each name, and a "
                                     "phased allocation — is a Pro feature."),
                    "disclaimer": _RP_DISCLAIMER,
                }
        except Exception:
            pass

    top_n = max(1, min(int(_rp_num(params.get("top_n"), RESEARCH_PLAN_MAX_N)), RESEARCH_PLAN_MAX_N))
    amount = _rp_num(params.get("amount_usd"), 0.0) if params.get("amount_usd") is not None else None
    objective = (params.get("objective") or "").strip()
    phased = params.get("phased", True) is not False
    steps: list[dict] = []

    # STEP 1 — Screen.
    try:
        from .nl_screener import run_nl_screen
        screen = run_nl_screen(query, max_results=max(top_n * 3, 15))
    except Exception as e:
        log.warning("research_plan screen failed: %s", e)
        screen = {"ok": False}
    pool = (screen.get("results") or []) if isinstance(screen, dict) else []
    criteria = _rp_criteria_summary(screen.get("filters_applied") if isinstance(screen, dict) else None)
    steps.append({"label": f'Screened for "{query}"', "status": "done", "note": f"{len(pool)} candidates"})

    base = {"type": "research_plan", "ok": True,
            "screen": {"query": query, "candidates_found": len(pool), "criteria_summary": criteria},
            "disclaimer": _RP_DISCLAIMER, "source": "lead_analyst:v1 (persisted verdicts)"}

    if not pool:
        return {**base, "steps": steps, "candidates": [], "ranking": [], "allocation": [],
                "overall_rationale": "I couldn't turn that into a screen with matches. Try naming a sector, a size, or a metric (e.g. 'quality growth healthcare under $50B').",
                "next_actions": ["Try a broader screen", "Name specific symbols to evaluate instead"]}

    # STEP 2 — Fan out persisted verdicts in parallel.
    pool_syms, seen = [], set()
    for r in pool:
        s = str(r.get("symbol") or "").upper().strip()
        if s and s not in seen:
            seen.add(s)
            pool_syms.append((s, r))
    sector_of = {s: (r.get("sector") or "Unknown") for s, r in pool_syms}

    def _fetch(sym):
        try:
            return sym, _get_la_verdict({"symbol": sym, "depth": "summary"}, user_id)
        except Exception as e:
            return sym, {"ok": False, "reason": "error", "error": str(e)}

    verdicts: dict[str, dict] = {}
    try:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=min(len(pool_syms), 5)) as ex:
            futs = [ex.submit(_fetch, s) for s, _ in pool_syms]
            for f in as_completed(futs, timeout=30):
                sym, v = f.result()
                verdicts[sym] = v
    except Exception as e:
        log.warning("research_plan verdict fanout: %s", e)

    candidates, skipped = [], []
    for sym, _r in pool_syms:
        v = verdicts.get(sym)
        if isinstance(v, dict) and v.get("ok"):
            candidates.append({
                "symbol": sym, "sector": sector_of.get(sym, "Unknown"), "view": v.get("view"),
                "conviction_score": v.get("conviction_score"), "upside_pct": v.get("upside_pct"),
                "expected_price": v.get("expected_price"), "target_base": v.get("target_base"),
                "risk_reward_ratio": v.get("risk_reward_ratio"), "time_to_catalyst_days": v.get("time_to_catalyst_days"),
                "freshness": v.get("freshness"), "verdict_age_days": v.get("verdict_age_days"),
                "thesis_one_liner": v.get("thesis_one_liner"), "variant_perception": v.get("variant_perception"),
                "included": True,
            })
        else:
            skipped.append({"symbol": sym, "sector": sector_of.get(sym, "Unknown"), "included": False,
                            "skip_reason": "no verdict yet — open the symbol page to analyze"})
    steps.append({"label": "Pulled our Dawo Research verdict for each", "status": "done",
                  "note": f"{len(candidates)} analyzed, {len(skipped)} not covered yet"})

    # STEP 3 — Rank + select (drop NEGATIVE from buy candidates).
    def _score(c):
        conv = _rp_num(c.get("conviction_score"))
        up = _rp_num(c.get("upside_pct"))
        up = up * 100 if abs(up) <= 1.5 else up
        rr = _rp_num(c.get("risk_reward_ratio"))
        return conv * 0.5 + max(-50, min(80, up)) * 0.3 + max(0.0, min(5.0, rr)) * 4

    screened_out = [c for c in candidates if (c.get("view") or "").upper() == "NEGATIVE"]
    for c in screened_out:
        c["included"] = False
        c["skip_reason"] = "screened out — negative view"
    buyable = [c for c in candidates if (c.get("view") or "").upper() != "NEGATIVE"]
    buyable.sort(key=lambda c: (_RP_VIEW_RANK.get((c.get("view") or "").upper(), 1), -_score(c)))
    selected = buyable[:top_n]
    steps.append({"label": "Ranked by conviction, upside, and risk/reward", "status": "done",
                  "note": f"top {len(selected)} selected" + (f", {len(screened_out)} negative dropped" if screened_out else "")})

    if not selected:
        return {**base, "steps": steps, "candidates": candidates + skipped, "ranking": [], "allocation": [],
                "overall_rationale": "None of the screened names have a current positive or neutral verdict on file to build a plan around. Open a few of them to analyze, then re-run.",
                "next_actions": ["Broaden the screen", "Analyze a specific name first"]}

    # STEP 4 — Portfolio fit (best-effort; never fails the plan).
    fit = {"current_hhi": None, "fills_gaps": [], "concentration_warnings": []}
    sector_weights: dict = {}
    missing: set = set()
    try:
        from .portfolio_xray import compute_portfolio_xray
        xr = compute_portfolio_xray(user_id) if user_id else None
        xd = (xr or {}).get("xray") if isinstance(xr, dict) else None
        if isinstance(xd, dict):
            for sw in (xd.get("sector_weights") or []):
                sector_weights[sw.get("sector")] = _rp_num(sw.get("weight"))
            missing = set(xd.get("missing_sectors") or [])
            fit["current_hhi"] = xd.get("hhi") or xd.get("effective_hhi")
    except Exception as e:
        log.warning("research_plan xray: %s", e)
    fit["fills_gaps"] = [c["symbol"] for c in selected if c.get("sector") in missing]
    for c in selected:
        if sector_weights.get(c.get("sector"), 0) > RESEARCH_PLAN_MAX_SECTOR_PCT:
            fit["concentration_warnings"].append(f"{c['symbol']} adds to an already-heavy {c.get('sector')} sleeve")
    steps.append({"label": "Checked fit against your portfolio",
                  "status": "done" if user_id else "skipped",
                  "note": (f"{len(fit['fills_gaps'])} fill gaps" if user_id else "no portfolio on file")})

    # STEP 5 — Deterministic sizing (conviction-weighted, capped, normalized).
    # Cap is per-NAME within this new-money basket — scaled to N (≈1.6× equal
    # weight) so the budget actually deploys, with the IPS %-cap as a floor.
    cash = RESEARCH_PLAN_CASH_BUFFER_PCT / 100.0
    budget = 1.0 - cash
    eff_cap = max(RESEARCH_PLAN_MAX_POS_PCT / 100.0, budget / max(1, len(selected)) * 1.6)
    raw = {}
    for c in selected:
        w = max(10.0, _rp_num(c.get("conviction_score"), 50.0))
        if c["symbol"] in fit["fills_gaps"]:
            w *= 1.15
        if sector_weights.get(c.get("sector"), 0) > RESEARCH_PLAN_MAX_SECTOR_PCT:
            w *= 0.7
        raw[c["symbol"]] = w
    seed = _rp_normalize(raw, cap=eff_cap, budget=budget)
    steps.append({"label": "Sized positions (conviction-weighted, capped)", "status": "done",
                  "note": f"≤{eff_cap * 100:.0f}%/name, {RESEARCH_PLAN_CASH_BUFFER_PCT:.0f}% cash buffer"})

    # STEP 6 — ONE synthesis call (deterministic fallback inside).
    synth, synth_source = _rp_synthesize(selected, seed, fit, sector_weights, objective, amount, phased)

    # Re-derive AUTHORITATIVE %/$ server-side (re-clamp any LLM nudge to the caps).
    final_w = _rp_normalize({a["symbol"]: a.get("_w", seed.get(a["symbol"], 0.0)) for a in synth["allocation"]},
                            cap=eff_cap, budget=budget) or seed
    allocation = []
    for c in selected:
        sym = c["symbol"]
        w = final_w.get(sym, 0.0)
        item = {"symbol": sym, "pct_of_plan": round(w * 100, 1), "conviction_score": c.get("conviction_score"),
                "view": c.get("view"), "upside_pct": c.get("upside_pct"),
                "positioning_rationale": synth["rationale_by_sym"].get(sym)
                or f"{(c.get('view') or '').title()} view, conviction {int(_rp_num(c.get('conviction_score')))}."}
        if amount:
            item["dollars"] = round(w * amount, 0)
        allocation.append(item)
    allocation.sort(key=lambda a: -a["pct_of_plan"])
    steps.append({"label": "Synthesized the allocation + entry plan", "status": "done", "note": synth_source})

    return {
        **base,
        "steps": steps,
        "candidates": selected + [c for c in candidates if not c.get("included")] + skipped,
        "ranking": synth.get("ranking"),
        "allocation": allocation,
        "cash_buffer_pct": RESEARCH_PLAN_CASH_BUFFER_PCT,
        "phasing": synth.get("phasing") if phased else None,
        "portfolio_fit": fit,
        "overall_rationale": synth.get("overall_rationale"),
        "objective": objective or None,
        "amount_usd": amount,
        "synthesis_source": synth_source,
    }


_register(
    name="run_research_plan",
    description=(
        "Do multi-step portfolio research in ONE call: screen for candidates, pull our existing Lead "
        "Analyst verdict for each (fast, no fresh analysis), check fit against the user's current "
        "portfolio, then return a RANKED allocation + optional phased entry plan with the work shown. "
        "Use when the user asks you to find AND evaluate AND allocate in a single ask — e.g. 'I have "
        "$50k for quality growth under $50B, deep-dive the top 5 and give me an entry plan', or 'screen "
        "for cheap healthcare and build me a basket'. Pro-only. Research, not advice — does NOT place trades."
    ),
    parameters={
        "type": "object",
        "properties": {
            "screen_query": {"type": "string", "description": "Natural-language screen criteria, e.g. 'quality growth tech under $50B market cap'. Required."},
            "amount_usd": {"type": "number", "description": "New cash to deploy. Optional — when present, allocation returns $ amounts; when absent, % weights only."},
            "top_n": {"type": "integer", "description": "How many names to evaluate + allocate across. Default 5, capped at 5.", "minimum": 1, "maximum": 5},
            "objective": {"type": "string", "description": "Free-text goal / risk posture, e.g. 'long-term quality growth', 'income'. Optional — shapes ranking emphasis + tone."},
            "phased": {"type": "boolean", "description": "Whether to produce a phased (tranched) entry plan. Default true."},
        },
        "required": ["screen_query"],
    },
    handler=_run_research_plan,
)


# ---------------------------------------------------------------------------
# Tool: options_deep_dive — IV surface + dealer gamma + flow + credit
# ---------------------------------------------------------------------------

def _options_deep_dive(params: dict, user_id: str | None = None) -> dict:
    """Aggregate options market signals for a symbol."""
    symbol = (params.get("symbol") or "").upper()
    if not symbol:
        return {"error": "symbol required"}

    gate = _symbol_coverage_gate("options_deep_dive", symbol, user_id)
    if gate:
        return gate

    result: dict[str, Any] = {"type": "options_deep_dive", "symbol": symbol}

    # IV surface (already exists)
    try:
        from .iv_surface import fetch_iv_signal
        iv = fetch_iv_signal(symbol)
        if iv:
            result["iv_surface"] = iv
    except Exception as e:
        log.warning("options_deep_dive: iv_surface failed for %s: %s", symbol, e)

    # Dealer gamma (new)
    try:
        from .dealer_gamma import fetch_dealer_gamma
        gamma = fetch_dealer_gamma(symbol)
        if gamma:
            result["dealer_gamma"] = gamma
    except Exception as e:
        log.warning("options_deep_dive: dealer_gamma failed for %s: %s", symbol, e)

    # Options flow (already exists)
    try:
        from .market_data import fetch_options_flow_signal
        flow = fetch_options_flow_signal(symbol)
        if flow:
            result["options_flow"] = flow
    except Exception as e:
        log.warning("options_deep_dive: options_flow failed for %s: %s", symbol, e)

    # Credit quality for the symbol
    try:
        from .credit_spreads import assess_symbol_credit_quality
        credit = assess_symbol_credit_quality(symbol)
        if credit:
            result["credit_quality"] = credit
    except Exception as e:
        log.warning("options_deep_dive: credit_quality failed for %s: %s", symbol, e)

    # Market-wide credit regime
    try:
        from .credit_spreads import fetch_credit_regime
        regime = fetch_credit_regime()
        if regime:
            result["credit_regime"] = regime
    except Exception as e:
        log.warning("options_deep_dive: credit_regime failed for %s: %s", symbol, e)

    result["ok"] = True
    return result


_register(
    name="options_deep_dive",
    description=(
        "What are options saying about a stock? Returns IV surface (ATM vol, term "
        "structure, put/call skew), dealer gamma positioning (net gamma, flip point, "
        "gamma ladder), unusual options flow (call/put premium, put/call ratio), and "
        "credit quality assessment. Use when the user asks about options, volatility, "
        "'what is smart money doing', dealer positioning, or credit risk."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "Ticker symbol"},
        },
        "required": ["symbol"],
    },
    handler=_options_deep_dive,
)


# ---------------------------------------------------------------------------
# IPO Research — unified IPO intelligence for a symbol or general calendar
# ---------------------------------------------------------------------------

def _ipo_research(params: dict, user_id: str | None = None) -> dict:
    """Return IPO research, calendar info, watchlist data, and prospectus for a symbol.

    When no symbol is provided, returns the upcoming IPO calendar and watchlist.
    """
    symbol = str(params.get("symbol") or "").upper().strip()
    result: dict[str, Any] = {"ok": True, "symbol": symbol}

    try:
        from .ipo_calendar_engine import get_upcoming_ipos, get_recent_ipos, get_ipo_info
        from .ipo_watchlist_engine import get_active_watchlist

        if symbol:
            ipo_info = get_ipo_info(symbol)
            if ipo_info:
                result["calendar"] = ipo_info

            try:
                from .ipo_analyst import get_latest_ipo_research
                research = get_latest_ipo_research(symbol)
                if research:
                    result["research"] = research
            except Exception as e:
                log.debug("ipo_research: analyst lookup failed for %s: %s", symbol, e)

            try:
                from .ipo_prospectus_engine import get_latest_prospectus
                prospectus = get_latest_prospectus(symbol)
                if prospectus:
                    for k in ("business_description", "use_of_proceeds", "competitive_landscape"):
                        v = prospectus.get(k)
                        if isinstance(v, str) and len(v) > 500:
                            prospectus[k] = v[:500] + "..."
                    result["prospectus"] = prospectus
            except Exception as e:
                log.debug("ipo_research: prospectus lookup failed for %s: %s", symbol, e)

            try:
                from .ipo_calendar_engine import get_peer_ipo_comps
                peers = get_peer_ipo_comps(symbol)
                if peers:
                    result["peer_comps"] = peers[:5]
            except Exception as e:
                log.debug("ipo_research: peer comps failed for %s: %s", symbol, e)

            # Check watchlist for pre-IPO info
            try:
                watchlist = get_active_watchlist()
                for entry in watchlist:
                    if str(entry.get("symbol") or "").upper() == symbol or str(entry.get("company_name") or "").upper() == symbol:
                        result["watchlist_entry"] = entry
                        break
            except Exception:
                pass
        else:
            upcoming = get_upcoming_ipos(days_ahead=90)
            recent = get_recent_ipos(days_back=30)
            watchlist = get_active_watchlist()
            result["upcoming"] = upcoming[:10]
            result["recent"] = recent[:10]
            result["watchlist"] = watchlist[:10]
            result["summary"] = (
                f"{len(upcoming)} upcoming IPOs in next 90 days, "
                f"{len(recent)} recently IPO'd in last 30 days, "
                f"{len(watchlist)} on pre-IPO radar"
            )

    except Exception as e:
        log.warning("ipo_research tool failed: %s", e)
        result["ok"] = False
        result["error"] = str(e)

    return result


_register(
    name="ipo_research",
    description=(
        "IPO intelligence — research, calendar, and prospectus data for upcoming "
        "and recent IPOs. Pass a symbol to get detailed IPO research (pricing "
        "assessment, first-trade range, lockup analysis, peer comps, S-1 highlights). "
        "Call without a symbol for the full IPO calendar and pre-IPO watchlist. "
        "Use when the user asks about IPOs, upcoming offerings, S-1 filings, "
        "lockup expirations, or any pre-IPO company."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Ticker symbol (optional — omit for general IPO calendar)",
            },
        },
        "required": [],
    },
    handler=_ipo_research,
)


# ---------------------------------------------------------------------------
# Granular IPO tools — decompose the catch-all ipo_research so the IPO tab's
# chips + /-commands route to focused answers. All read-only, ungated (matching
# ipo_research), each wrapping a verified engine function.
# ---------------------------------------------------------------------------
def _ipo_trunc(v: Any, n: int = 500) -> Any:
    return (v[:n] + "...") if isinstance(v, str) and len(v) > n else v


def _ipo_calendar(params: dict, user_id: str | None = None) -> dict:
    """Upcoming or recently-priced IPOs from the calendar (no symbol needed)."""
    mode = str(params.get("mode") or "upcoming").lower().strip()
    try:
        days = int(params.get("days") or 90)
    except (TypeError, ValueError):
        days = 90
    try:
        from .ipo_calendar_engine import get_upcoming_ipos, get_recent_ipos
        if mode == "recent":
            ipos = get_recent_ipos(days_back=days) or []
        else:
            mode = "upcoming"
            ipos = get_upcoming_ipos(days_ahead=days) or []
        return {"ok": True, "type": "ipo_calendar", "mode": mode, "days": days,
                "count": len(ipos), "ipos": ipos[:25]}
    except Exception as e:
        log.warning("ipo_calendar failed: %s", e)
        return {"ok": False, "type": "ipo_calendar", "error": str(e)}


_register(
    name="ipo_calendar",
    description=(
        "List upcoming or recently-priced IPOs from the calendar — pricing range, expected "
        "proceeds, exchange, sector, status. Use for 'what IPOs are coming up?', 'IPO calendar "
        "this month', 'recent IPO performance'. No symbol needed. mode: 'upcoming' (default) or "
        "'recent'; days: the look-ahead/look-back window (default 90)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["upcoming", "recent"], "description": "upcoming (default) or recent"},
            "days": {"type": "number", "description": "Look-ahead (upcoming) or look-back (recent) window in days, default 90"},
        },
        "required": [],
    },
    handler=_ipo_calendar,
)


def _ipo_verdict(params: dict, user_id: str | None = None) -> dict:
    """Dawo's IPO analyst verdict for a symbol (pricing / first-trade / post-lockup)."""
    symbol = str(params.get("symbol") or "").upper().strip()
    if not symbol:
        return {"ok": False, "type": "ipo_verdict", "error": "symbol required"}
    try:
        from .ipo_analyst import get_latest_ipo_research
        research = get_latest_ipo_research(symbol)
        if not research:
            return {"ok": True, "type": "ipo_verdict", "symbol": symbol,
                    "answer": f"No IPO analyst verdict on file for {symbol} yet."}
        research["ok"] = True
        research["type"] = "ipo_verdict"
        research["symbol"] = symbol
        return research
    except Exception as e:
        log.warning("ipo_verdict(%s) failed: %s", symbol, e)
        return {"ok": False, "type": "ipo_verdict", "symbol": symbol, "error": str(e)}


_register(
    name="ipo_verdict",
    description=(
        "Dawo's IPO analyst verdict for a symbol — pricing / first-trade / post-lockup views, "
        "conviction, thesis, target range, valuation vs peers (implied P/S vs peer median), "
        "bull/bear cases, risk-reward. Use for 'what's your IPO verdict on X', 'is X's IPO fairly "
        "priced/overpriced', 'should I buy the X IPO'. Single symbol."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_ipo_verdict,
)


def _ipo_prospectus_risks(params: dict, user_id: str | None = None) -> dict:
    """Extracted S-1 prospectus for a symbol — top risk factors, business, use of proceeds."""
    symbol = str(params.get("symbol") or "").upper().strip()
    if not symbol:
        return {"ok": False, "type": "ipo_prospectus_risks", "error": "symbol required"}
    try:
        from .ipo_prospectus_engine import get_latest_prospectus
        p = get_latest_prospectus(symbol)
        if not p:
            return {"ok": True, "type": "ipo_prospectus_risks", "symbol": symbol,
                    "answer": f"No extracted S-1 prospectus on file for {symbol} yet."}
        risks = p.get("risk_factors")
        if isinstance(risks, list):
            risks = risks[:8]
        return {
            "ok": True, "type": "ipo_prospectus_risks", "symbol": symbol,
            "risk_factors": risks,
            "business_description": _ipo_trunc(p.get("business_description")),
            "use_of_proceeds": _ipo_trunc(p.get("use_of_proceeds")),
            "financials_summary": p.get("financials_summary"),
            "cap_table_summary": p.get("cap_table_summary"),
        }
    except Exception as e:
        log.warning("ipo_prospectus_risks(%s) failed: %s", symbol, e)
        return {"ok": False, "type": "ipo_prospectus_risks", "symbol": symbol, "error": str(e)}


_register(
    name="ipo_prospectus_risks",
    description=(
        "Pull the extracted S-1 prospectus for a symbol — the top risk factors (concentration, "
        "dilution, governance, cash runway), business description, use of proceeds, financials, and "
        "cap table. Use for 'scan the S-1 risks for X', 'what does X's prospectus say', 'why is the "
        "X IPO risky'. Single symbol."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_ipo_prospectus_risks,
)


def _ipo_lockup(params: dict, user_id: str | None = None) -> dict:
    """IPO lockup expiry + float-expansion / selling-pressure risk (from persisted research)."""
    symbol = str(params.get("symbol") or "").upper().strip()
    if not symbol:
        return {"ok": False, "type": "ipo_lockup", "error": "symbol required"}
    try:
        from .ipo_analyst import get_latest_ipo_research
        from .ipo_calendar_engine import get_ipo_info
        research = get_latest_ipo_research(symbol)
        lockup = (research or {}).get("lockup_analysis")
        if not lockup:
            return {"ok": True, "type": "ipo_lockup", "symbol": symbol,
                    "answer": f"No lockup analysis on file for {symbol} — run the IPO analyst on it first."}
        info = get_ipo_info(symbol) or {}
        return {"ok": True, "type": "ipo_lockup", "symbol": symbol,
                "lockup": lockup, "ipo_date": info.get("ipo_date")}
    except Exception as e:
        log.warning("ipo_lockup(%s) failed: %s", symbol, e)
        return {"ok": False, "type": "ipo_lockup", "symbol": symbol, "error": str(e)}


_register(
    name="ipo_lockup",
    description=(
        "Analyze an IPO's lockup for a symbol — expiry date, float expansion, and selling-pressure "
        "risk (HIGH/MEDIUM/LOW) — from the persisted IPO research. Use for 'when does X's lockup "
        "expire', 'lockup risk on X', 'how much float unlocks for X'. Single symbol."
    ),
    parameters={
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "Ticker symbol"}},
        "required": ["symbol"],
    },
    handler=_ipo_lockup,
)


# ===========================================================================
# Portfolio Review Agent — Part-C tools exposed to chat (2026-06-29).
# Thin adapters over portfolio_review_agent (whose handlers take (user_id,
# params)); copilot handlers take (params, user_id). Lazy-imported to avoid an
# import cycle. Registered only when the agent feature is on so they don't
# bloat tool-selection while shipped dark.
# ===========================================================================
_PORTFOLIO_REVIEW_AGENT_ENABLED = os.getenv(
    "PORTFOLIO_REVIEW_AGENT_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")


def _pf_stress_ranking(params: dict, user_id: str | None = None) -> dict:
    from .portfolio_review_agent import _h_portfolio_stress_ranking
    out = _h_portfolio_stress_ranking(user_id or "", params or {})
    out.setdefault("type", "portfolio_stress_ranking")
    return out


def _pf_thesis_coherence(params: dict, user_id: str | None = None) -> dict:
    from .portfolio_review_agent import _h_portfolio_thesis_coherence
    out = _h_portfolio_thesis_coherence(user_id or "", params or {})
    out.setdefault("type", "portfolio_thesis_coherence")
    return out


def _pf_get_review(params: dict, user_id: str | None = None) -> dict:
    from .portfolio_review_agent import fetch_latest_portfolio_review
    r = fetch_latest_portfolio_review(user_id or "")
    if not r:
        return {"type": "portfolio_review", "ok": False, "reason": "no_review_yet",
                "guidance": "No holistic portfolio review on file yet. Tell the user the "
                            "nightly review hasn't run for them, or to open the Portfolio page."}
    return {"type": "portfolio_review", "ok": True, **r}


if _PORTFOLIO_REVIEW_AGENT_ENABLED:
    _register(
        name="portfolio_stress_ranking",
        description=(
            "Rank the user's holdings by how much each could hurt the WHOLE portfolio "
            "(weight × beta) and name the single biggest risk contributor. Use when the "
            "user asks 'what's my biggest risk', 'what should I worry about', or 'what "
            "hurts most if the market drops'."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=_pf_stress_ranking,
    )
    _register(
        name="portfolio_thesis_coherence",
        description=(
            "Check the user's holdings for thesis coherence: how much portfolio value sits "
            "in 'threatened' or unexamined theses, and flag conflicts. Use when the user "
            "asks whether their portfolio 'hangs together' or whether their bets conflict."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=_pf_thesis_coherence,
    )
    _register(
        name="get_portfolio_review",
        description=(
            "Read Dawo's holistic Portfolio Review verdict (KEEP/REBALANCE/PIVOT + the "
            "single highest-leverage fix + cross-holding conflicts + portfolio bear case). "
            "Call this when the user asks 'how's my portfolio doing', 'what's the one thing "
            "to fix', or 'should I rebalance'. Research, not advice."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=_pf_get_review,
    )

# Stage labels for the new portfolio tools (cosmetic workflow metadata).
_TOOL_STAGE.setdefault("portfolio_stress_ranking", "risks")
_TOOL_STAGE.setdefault("portfolio_thesis_coherence", "strategy")
_TOOL_STAGE.setdefault("get_portfolio_review", "strategy")


# ===========================================================================
# Top-Down Orchestrator — Part-C tools exposed to chat (2026-06-29).
# Thin adapters over top_down_orchestrator (handlers take (params)). Registered
# only when the agent feature is on. Let the conversational agent reason
# regime → sectors → names directly ("what does this market favor?").
# ===========================================================================
_TOP_DOWN_AGENT_ENABLED = os.getenv(
    "TOP_DOWN_AGENT_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")


def _td_regime_sectors(params: dict, user_id: str | None = None) -> dict:
    from .top_down_orchestrator import _h_get_regime_sector_opportunities
    out = _h_get_regime_sector_opportunities(params or {})
    out.setdefault("type", "regime_sector_opportunities")
    return out


def _td_sector_valuation(params: dict, user_id: str | None = None) -> dict:
    from .top_down_orchestrator import _h_get_sector_valuation_regime
    out = _h_get_sector_valuation_regime(params or {})
    out.setdefault("type", "sector_valuation_regime")
    return out


def _td_get_market_read(params: dict, user_id: str | None = None) -> dict:
    from .top_down_orchestrator import fetch_latest_market_read
    r = fetch_latest_market_read((params or {}).get("region", "us"))
    if not r:
        return {"type": "market_read", "ok": False, "reason": "no_read_yet",
                "guidance": "No market read on file yet — tell the user the weekly top-down "
                            "read hasn't run, or answer from market_pulse + sector_lens instead."}
    return {"type": "market_read", "ok": True, **r}


if _TOP_DOWN_AGENT_ENABLED:
    _register(
        name="get_regime_sector_opportunities",
        description=(
            "Read the current market regime and rank sectors by regime-conditional "
            "12-month forward return, cross-referenced with Dawo's house view. Use when "
            "the user asks 'what sectors does this market favor', 'where are we in the "
            "cycle', or 'what should I lean into / avoid right now'."
        ),
        parameters={"type": "object", "properties": {"region": {"type": "string"}}, "required": []},
        handler=_td_regime_sectors,
    )
    _register(
        name="get_market_read",
        description=(
            "Read Dawo's holistic top-down market read (regime + favored/avoided sectors "
            "+ a name shortlist + the variant-vs-consensus view + a market bear case). "
            "Call this for 'what's your read on the market', 'how are you positioned', or "
            "'where are the opportunities'. Research, not advice."
        ),
        parameters={"type": "object", "properties": {"region": {"type": "string"}}, "required": []},
        handler=_td_get_market_read,
    )
    _register(
        name="get_sector_valuation_regime",
        description=(
            "For ONE sector: its regime-conditional expected return/vol plus current "
            "valuation label and recommendation. Use to judge whether a sector is "
            "attractive in THIS regime (favorable regime + cheap = the sweet spot)."
        ),
        parameters={"type": "object", "properties": {"sector": {"type": "string", "description": "GICS sector name, e.g. Technology"}}, "required": ["sector"]},
        handler=_td_sector_valuation,
    )

_TOOL_STAGE.setdefault("get_regime_sector_opportunities", "strategy")
_TOOL_STAGE.setdefault("get_market_read", "strategy")
_TOOL_STAGE.setdefault("get_sector_valuation_regime", "idea_generation")


# ===========================================================================
# Deploy Verification — Part-C tool exposed to chat (2026-06-29).
# verify_deploy_plan builds a research plan from a screen query, then runs the
# Deploy Verification agent over it ("what could go wrong with this plan?")
# BEFORE the user captures conviction. Gated on DEPLOY_VERIFY_AGENT_ENABLED.
# ===========================================================================
_DEPLOY_VERIFY_AGENT_ENABLED = os.getenv(
    "DEPLOY_VERIFY_AGENT_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")


def _verify_deploy_plan(params: dict, user_id: str | None = None) -> dict:
    """Build a plan (run_research_plan) then adversarially verify it. Returns the
    plan + the verification verdict. Research, not advice; never executes."""
    p = params or {}
    # 1) build (or accept) the plan
    plan_result = _run_research_plan(p, user_id=user_id)
    if not isinstance(plan_result, dict) or not plan_result.get("ok"):
        return {"type": "deploy_verification", "ok": False, "reason": "plan_failed", "plan": plan_result}
    if plan_result.get("gated"):
        return {"type": "deploy_verification", "ok": False, "gated": True,
                "upgrade_feature": plan_result.get("upgrade_feature")}
    # 2) verify it
    try:
        from .deploy_verification import run_deploy_verification
        vr = run_deploy_verification(user_id or "", plan_result)
    except Exception as e:
        log.warning("verify_deploy_plan failed: %s", e)
        vr = {"ok": False, "error": str(e)}
    return {
        "type": "deploy_verification",
        "ok": True,
        "plan": plan_result,
        "verification": (vr or {}).get("verdict") if vr.get("ok") else None,
        "verification_status": "ok" if vr.get("ok") else (vr.get("reason") or vr.get("error")),
    }


if _DEPLOY_VERIFY_AGENT_ENABLED:
    _register(
        name="verify_deploy_plan",
        description=(
            "Build an allocation plan for a screen query AND adversarially stress-test it "
            "('what could go wrong with this plan?') before the user deploys capital — "
            "applies the plan, stresses the result, and surfaces concentration/sizing/regime "
            "risks with a PROCEED/ADJUST/RECONSIDER verdict. Use when the user is about to "
            "put money to work. Research, not advice — Dawo never executes."
        ),
        parameters={
            "type": "object",
            "properties": {
                "screen_query": {"type": "string", "description": "What to screen for, e.g. 'quality healthcare under $50B'"},
                "amount_usd": {"type": "number"},
                "objective": {"type": "string"},
            },
            "required": ["screen_query"],
        },
        handler=_verify_deploy_plan,
    )

_TOOL_STAGE.setdefault("verify_deploy_plan", "sizing")


# ===========================================================================
# Idea-generation Part-C tools (2026-06-29) — sharpen the Opportunities surface:
#   explain_idea_rank  — decompose WHY a name ranks where it does
#   refine_screen      — iterate a screen, auto-loosen when 0 results (pivot)
#   challenge_idea     — the bear case for a surfaced idea (LA adversarial)
#   backtest_screen    — trailing performance of a screen's current matches
# All deterministic + cheap. Gated by IDEA_GEN_TOOLS_ENABLED (default off).
# ===========================================================================
_IDEA_GEN_TOOLS_ENABLED = os.getenv(
    "IDEA_GEN_TOOLS_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")

_CONSTRAINT_STRIP_PATTERNS = [
    (r"p/?e\s*(?:under|below|<|less than|over|above|>|greater than)\s*\d+(?:\.\d+)?", "P/E filter"),
    (r"(?:market\s*cap|mkt\s*cap|mcap|cap)\s*(?:of\s*)?(?:over|above|>|greater than|under|below|<|less than|at least|min(?:imum)?)?\s*\$?\s*\d+(?:\.\d+)?\s*(?:t|tn|trillion|bn?|billion|mm?|million)?\b", "market-cap filter"),
    (r"(?:under|below|over|above)\s*\$\s*\d+(?:\.\d+)?\s*(?:b|bn|billion|m|mm|million)?", "price/size threshold"),
    (r"\b(?:large|mega|mid|small|micro)[-\s]?cap\b", "size bucket"),
    (r"\bdividend\b|\bhigh[-\s]?yield\b", "dividend constraint"),
]


def _explain_idea_rank(params: dict, user_id: str | None = None) -> dict:
    """Decompose a name's opportunity score into its weighted factors so the user
    can see WHY it ranks where it does (conviction is the dominant 50% term)."""
    symbol = (params or {}).get("symbol", "")
    if not isinstance(symbol, str) or not symbol.strip():
        return {"type": "explain_idea_rank", "ok": False, "error": "symbol required"}
    sym = symbol.strip().upper()
    verdict = _get_la_verdict({"symbol": sym, "depth": "summary"}, user_id=user_id)
    if not verdict.get("ok"):
        return {"type": "explain_idea_rank", "ok": False, "symbol": sym,
                "reason": verdict.get("reason") or "no_verdict",
                "guidance": f"No Dawo verdict for {sym} yet — can't decompose a rank. Suggest opening the symbol page to analyze."}
    try:
        from .opportunities import (W_CONVICTION, W_EXPECTED_RETURN, W_FIT,
                                     W_RECENCY, W_DEPTH, _clamp)
    except Exception:
        W_CONVICTION, W_EXPECTED_RETURN, W_FIT, W_RECENCY, W_DEPTH = 0.5, 0.2, 0.15, 0.1, 0.05
        _clamp = lambda v, lo, hi: max(lo, min(hi, v))

    conviction = float(verdict.get("conviction_score") or 50)
    upside = verdict.get("upside_pct")
    upside_frac = 0.0
    if isinstance(upside, (int, float)):
        upside_frac = float(upside) / 100.0 if abs(float(upside)) > 1.5 else float(upside)
    age = verdict.get("verdict_age_days")
    recency_norm = _clamp(1.0 - (float(age) / 14.0), 0.0, 1.0) if isinstance(age, (int, float)) else 0.5

    conviction_norm = _clamp(conviction / 100.0, 0.0, 1.0)
    expected_return_norm = _clamp(upside_frac * 2.0, 0.0, 1.0)
    depth_norm = 1.0  # LA-covered rows are deep

    factors = [
        {"factor": "conviction", "weight": W_CONVICTION, "normalized": round(conviction_norm, 3),
         "points": round(W_CONVICTION * conviction_norm * 100, 1), "raw": f"{conviction:.0f}/100"},
        {"factor": "expected_return", "weight": W_EXPECTED_RETURN, "normalized": round(expected_return_norm, 3),
         "points": round(W_EXPECTED_RETURN * expected_return_norm * 100, 1), "raw": f"{upside_frac*100:.0f}% upside"},
        {"factor": "recency", "weight": W_RECENCY, "normalized": round(recency_norm, 3),
         "points": round(W_RECENCY * recency_norm * 100, 1), "raw": (f"{age}d old" if age is not None else "age unknown")},
        {"factor": "narrative_depth", "weight": W_DEPTH, "normalized": depth_norm,
         "points": round(W_DEPTH * depth_norm * 100, 1), "raw": "deep coverage"},
    ]
    factors.sort(key=lambda f: f["points"], reverse=True)
    score_excl_fit = round(sum(f["points"] for f in factors), 1)
    dominant = factors[0]["factor"]
    return {
        "type": "explain_idea_rank", "ok": True, "symbol": sym,
        "score_excl_fit": score_excl_fit,
        "fit_note": f"+ up to {W_FIT*100:.0f} more from portfolio fit (your sector gaps) — personalized, not shown here",
        "factors": factors,
        "dominant_factor": dominant,
        "guidance": (f"{sym} ranks mostly on {dominant}. Explain the decomposition: conviction is the "
                     f"heaviest term (50%), then expected return (20%). Cite the points per factor."),
    }


def _refine_screen(params: dict, user_id: str | None = None) -> dict:
    """Run an NL screen and, when it returns nothing, auto-loosen (strip the most
    restrictive constraints) and retry — closing the one-shot 'no pivot on zero
    results' gap. Reports what was relaxed."""
    import re
    query = (params or {}).get("query", "")
    if not isinstance(query, str) or not query.strip():
        return {"type": "refine_screen", "ok": False, "error": "query required"}
    try:
        from .nl_screener import run_nl_screen
    except Exception as e:
        return {"type": "refine_screen", "ok": False, "error": str(e)}

    res = run_nl_screen(query)
    results = (res or {}).get("results") or []
    if results or not res.get("ok", True):
        return {"type": "refine_screen", "ok": True, "query_used": query, "relaxed": False,
                "results": results[:15], "total_matches": res.get("total_matches", len(results))}

    # Zero results → loosen: strip constraint phrases and retry once.
    loosened = query
    removed: list[str] = []
    for pat, label in _CONSTRAINT_STRIP_PATTERNS:
        if re.search(pat, loosened, flags=re.IGNORECASE):
            loosened = re.sub(pat, "", loosened, flags=re.IGNORECASE)
            removed.append(label)
    loosened = re.sub(r"\s{2,}", " ", loosened).strip(" ,") or query
    if loosened == query or not removed:
        return {"type": "refine_screen", "ok": True, "query_used": query, "relaxed": False,
                "results": [], "total_matches": 0,
                "guidance": f"No matches for '{query}' and no relaxable constraints found — suggest a broader query."}
    res2 = run_nl_screen(loosened)
    r2 = (res2 or {}).get("results") or []
    return {
        "type": "refine_screen", "ok": True,
        "original_query": query, "query_used": loosened, "relaxed": True,
        "removed_constraints": removed,
        "results": r2[:15], "total_matches": res2.get("total_matches", len(r2)),
        "guidance": (f"'{query}' returned nothing, so I relaxed: {', '.join(removed)}. "
                     f"Tell the user what was loosened and show the broader matches."),
    }


def _fetch_la_adversarial(sym: str) -> tuple[dict, str | None, Any] | None:
    """Read the persisted LA adversarial/bull checklist for a symbol. Returns
    (checklist, view, conviction) or None. Never raises."""
    from ..db import get_engine
    from sqlalchemy import text
    import json as _json
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT view, conviction, checklist_json FROM analyst_research "
                     f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                     f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"),
                {"s": sym},
            ).fetchone()
        if not row:
            return None
        cl = row[2]
        if isinstance(cl, str):
            try:
                cl = _json.loads(cl)
            except Exception:
                cl = {}
        return (cl if isinstance(cl, dict) else {}), row[0], row[1]
    except Exception as e:
        log.warning("_fetch_la_adversarial(%s) failed: %s", sym, e)
        return None


def _challenge_idea(params: dict, user_id: str | None = None) -> dict:
    """The bear case for a surfaced idea — reuses the LA's persisted adversarial
    challenge (strongest bear case + rebuttals + secular shifts)."""
    symbol = (params or {}).get("symbol", "")
    if not isinstance(symbol, str) or not symbol.strip():
        return {"type": "challenge_idea", "ok": False, "error": "symbol required"}
    sym = symbol.strip().upper()
    fetched = _fetch_la_adversarial(sym)
    if fetched is None:
        return {"type": "challenge_idea", "ok": False, "symbol": sym, "reason": "no_verdict",
                "guidance": f"No Dawo analysis for {sym} yet — open the symbol page to generate the bear case."}
    cl, view, conviction = fetched
    block = _verification_block(cl, view, conviction, include_items=True)
    if not block or not block.get("bear"):
        return {"type": "challenge_idea", "ok": False, "symbol": sym, "reason": "no_bear_case",
                "guidance": f"{sym}'s analysis predates the symmetric bear/bull challenge — no structured bear case on file."}
    bear = block["bear"]
    return {
        "type": "challenge_idea", "ok": True, "symbol": sym, "view": view, "conviction": conviction,
        "strongest_bear_case": bear.get("strongest_bear_case"),
        "thesis_challenge": bear.get("thesis_challenge"),
        "rebuttals": bear.get("rebuttals"),
        "edgar_items": block.get("bear_items"),
        "guidance": (f"Present the bear case for {sym} honestly. Note that Dawo's view is {view} at "
                     f"conviction {conviction}/100 AFTER weighing these — surface the tension, don't bury it."),
    }


def _backtest_screen(params: dict, user_id: str | None = None) -> dict:
    """Trailing performance of a screen's CURRENT matches. Honestly labeled — it's
    survivorship-/look-ahead-biased (today's matches, run backwards), NOT a true
    point-in-time backtest."""
    query = (params or {}).get("query", "")
    if not isinstance(query, str) or not query.strip():
        return {"type": "backtest_screen", "ok": False, "error": "query required"}
    lookback_days = int((params or {}).get("lookback_days", 252))
    lookback_days = max(60, min(lookback_days, 756))
    try:
        from .nl_screener import run_nl_screen
        from .risk_analytics import _fetch_returns
        from ..db import get_engine
    except Exception as e:
        return {"type": "backtest_screen", "ok": False, "error": str(e)}

    res = run_nl_screen(query, max_results=20)
    syms = [r.get("symbol") for r in (res.get("results") or []) if r.get("symbol")]
    if not syms:
        return {"type": "backtest_screen", "ok": True, "query": query, "n_names": 0,
                "reason": "no_matches"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rets_by_sym = _fetch_returns(conn, syms, lookback_days=lookback_days)
    except Exception as e:
        return {"type": "backtest_screen", "ok": False, "error": str(e)}

    per_name = []
    for sym in syms:
        rets = rets_by_sym.get(sym)
        if not rets:
            continue
        total = 1.0
        for r in rets:
            total *= (1.0 + r)
        per_name.append({"symbol": sym, "trailing_return_pct": round((total - 1.0) * 100, 1)})
    if not per_name:
        return {"type": "backtest_screen", "ok": True, "query": query, "n_names": len(syms),
                "reason": "no_price_history"}
    rets_pct = sorted(p["trailing_return_pct"] for p in per_name)
    n = len(rets_pct)
    mean = round(sum(rets_pct) / n, 1)
    median = round(rets_pct[n // 2], 1)
    hit = round(100.0 * sum(1 for r in rets_pct if r > 0) / n, 0)
    per_name.sort(key=lambda p: p["trailing_return_pct"], reverse=True)
    return {
        "type": "backtest_screen", "ok": True, "query": query,
        "n_names": len(per_name), "lookback_days": lookback_days,
        "basket_mean_return_pct": mean, "basket_median_return_pct": median,
        "hit_rate_pct": hit,
        "best": per_name[0], "worst": per_name[-1],
        "per_name": per_name[:15],
        "caveat": ("Trailing return of the names that match this screen TODAY, run backwards — "
                   "survivorship- and look-ahead-biased. NOT a point-in-time backtest; treat as a "
                   "rough 'how have these names done' read, not a strategy result."),
    }


if _IDEA_GEN_TOOLS_ENABLED:
    _register(
        name="explain_idea_rank",
        description=(
            "Explain WHY a stock ranks where it does in Dawo's opportunities feed — decompose its "
            "score into conviction (50%), expected return (20%), recency, and depth. Use when the "
            "user asks 'why is X ranked so high/low' or 'what's driving this idea'."
        ),
        parameters={"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]},
        handler=_explain_idea_rank,
    )
    _register(
        name="refine_screen",
        description=(
            "Run a stock screen and, if it returns nothing, automatically loosen the most restrictive "
            "constraints and retry — then report what was relaxed. Use to iterate a screen ('tighten "
            "this', 'why no results', 'broaden it')."
        ),
        parameters={"type": "object", "properties": {"query": {"type": "string", "description": "Natural-language screen query"}}, "required": ["query"]},
        handler=_refine_screen,
    )
    _register(
        name="challenge_idea",
        description=(
            "Give the BEAR case for a stock — the strongest argument against it, the rebuttals to its "
            "bull thesis, and what would break it (from Dawo's adversarial analysis). Use for 'what's "
            "the bear case for X', 'why might this be wrong', 'argue the other side'."
        ),
        parameters={"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]},
        handler=_challenge_idea,
    )
    _register(
        name="backtest_screen",
        description=(
            "Show how the stocks matching a screen have performed over a trailing window (default 12m). "
            "Honestly caveated as the trailing return of TODAY's matches (survivorship-biased), not a "
            "true backtest. Use for 'how would this screen have done' / 'have these names worked'."
        ),
        parameters={"type": "object", "properties": {
            "query": {"type": "string"},
            "lookback_days": {"type": "integer", "description": "Trailing window, 60-756 days (default 252)"},
        }, "required": ["query"]},
        handler=_backtest_screen,
    )

_TOOL_STAGE.setdefault("explain_idea_rank", "idea_generation")
_TOOL_STAGE.setdefault("refine_screen", "idea_generation")
_TOOL_STAGE.setdefault("challenge_idea", "contrarian")
_TOOL_STAGE.setdefault("backtest_screen", "idea_generation")


# ===========================================================================
# Fix 2 (2026-06-29) — one-shot portfolio diagnostic. Replaces the LLM
# free-forming 3 separate tool calls (portfolio_summary + factor_attribution +
# stress_test) with ONE structured payload covering every diagnostic dimension
# (concentration, factor tilts, missing sectors, risk-adjusted return, stress,
# prioritized attention items). The LLM then spends its whole budget on
# synthesis — it can't skip a dimension (they're all present) and the single
# round-trip is far less truncation-prone. Curated/compact so the assembled
# payload stays well under the agentic loop's ~20K per-tool-result cap.
# Gated by DIAGNOSE_PORTFOLIO_ENABLED (default off until verified).
# ===========================================================================
_DIAGNOSE_PORTFOLIO_ENABLED = os.getenv(
    "DIAGNOSE_PORTFOLIO_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")


def _diagnose_portfolio(params: dict, user_id: str | None = None) -> dict:
    """Assemble a compact, complete portfolio diagnostic in ONE call. Reuses the
    existing (cached) analytics handlers + the deterministic review engine, then
    extracts a curated set of fields. Never raises; each block degrades to None.

    Fix 3 — read-through the durable shared snapshot (cross-worker, beyond the
    120s process caches): return a fresh persisted blob if present, else assemble
    and persist. Invalidated on portfolio mutation."""
    account_id = (params or {}).get("account_id")
    region = (params or {}).get("region", "us")
    try:
        from .portfolio_snapshot import fetch_portfolio_snapshot
        cached = fetch_portfolio_snapshot(user_id or "", account_id, region)
        if cached:
            return cached
    except Exception as e:
        log.debug("diagnose_portfolio: snapshot read failed (non-blocking): %s", e)

    out: dict[str, Any] = {"type": "portfolio_diagnostic", "ok": True}

    # 1. Core snapshot (concentration, sectors, missing sectors, risk-adjusted).
    try:
        s = _portfolio_summary({}, user_id=user_id) or {}
        out["concentration"] = s.get("concentration")
        out["sector_weights"] = s.get("sector_weights")
        out["missing_sectors"] = s.get("missing_sectors")
        out["risk_adjusted_return"] = s.get("performance")  # sharpe/sortino/beta/alpha/return/vol/mdd
        ra = s.get("risk_analytics") or {}
        out["risk_analytics"] = {
            "portfolio_var_95": ra.get("portfolio_var_95"),
            "portfolio_cvar_95": ra.get("portfolio_cvar_95"),
            "diversification_ratio": ra.get("diversification_ratio"),
            "max_correlated_pair": ra.get("max_correlated_pair"),
        }
    except Exception as e:
        log.warning("diagnose_portfolio: summary block failed: %s", e)

    # 2. Factor tilts — ALWAYS present (with an `available` flag) so the model
    # never silently falls back to inferring loadings from sector weights when
    # the factor tool comes back empty.
    try:
        f = _factor_attribution({}, user_id=user_id) or {}
        tj = f.get("tilts_json") if f.get("ok") else None
        if tj:
            # top_contributors_json is sometimes a dict (not a list) — guard the
            # slice, or the whole factor block crashes and gets dropped (which is
            # what blanked factor tilts and made the model infer them).
            _tc = f.get("top_contributors_json")
            out["factor_tilts"] = {
                "available": True,
                # tilts = {factor: {portfolio, benchmark, tilt (z-score), label}}
                "tilts": tj,
                "market_factor_loading": f.get("market_factor_loading"),
                "nav_capm_beta": f.get("nav_capm_beta"),
                "top_contributors": _tc[:5] if isinstance(_tc, list) else [],
            }
        else:
            out["factor_tilts"] = {
                "available": False,
                "reason": f.get("error") or f.get("message") or "factor exposure unavailable for this portfolio",
            }
    except Exception as e:
        log.warning("diagnose_portfolio: factor block failed: %s", e)
        out["factor_tilts"] = {"available": False, "reason": "factor computation error"}

    # 3. Stress scenarios (compact — label + loss% + vs benchmark per scenario).
    try:
        st = _stress_test({"scenario": "all"}, user_id=user_id) or {}
        # stress_test('all') returns `scenarios` as a DICT keyed by scenario name
        # (not a list) — normalize so iteration sees the per-scenario dicts, not
        # the string keys (which silently yielded 0 scenarios in the diagnostic).
        _scen_raw = st.get("scenarios") or []
        scen = list(_scen_raw.values()) if isinstance(_scen_raw, dict) else _scen_raw
        compact = [
            {"scenario": sc.get("scenario") or sc.get("scenario_label"),
             "loss_pct": sc.get("estimated_total_loss_pct") or sc.get("estimated_loss_pct"),
             "vs_benchmark_pct": sc.get("benchmark_impact_pct"),
             "worst_positions": [
                 {"symbol": w.get("symbol"), "loss_pct": w.get("estimated_loss_pct")}
                 for w in (sc.get("worst_positions") or [])[:3]
             ]}
            for sc in scen if isinstance(sc, dict)
        ]
        # Losses are negative — worst case = largest magnitude (abs), sign-agnostic.
        worst = max(compact, key=lambda c: abs(c.get("loss_pct") or 0), default=None) if compact else None
        out["stress"] = {"scenarios": compact, "worst_case": worst}
    except Exception as e:
        log.warning("diagnose_portfolio: stress block failed: %s", e)

    # 4. Prioritized attention items + ranked actions (deterministic review engine).
    try:
        from .portfolio_review import generate_portfolio_review
        rv = generate_portfolio_review(user_id) or {}
        review = rv.get("review") or {}
        out["attention_items"] = (review.get("attention_items") or [])[:8]
        out["actions"] = (review.get("actions") or [])[:5]
        out["overall_status"] = review.get("overall_status")
    except Exception as e:
        log.warning("diagnose_portfolio: review block failed: %s", e)

    out["guidance"] = (
        "This is a COMPLETE portfolio diagnostic — every dimension the user asked about is "
        "present above (concentration, factor_tilts, missing_sectors, risk_adjusted_return, "
        "stress). Synthesize one clear narrative: lead with the single most important finding, "
        "then cover EACH dimension; if the user asked for N observations, produce exactly N, "
        "each with its tradeoff. Do not stop after the first finding. "
        "FACTOR TILTS: use ONLY `factor_tilts.tilts` (each factor carries a numeric `tilt` "
        "z-score + a `label` like 'significant_overweight'); cite them verbatim, e.g. 'quality "
        "+0.66 (significant overweight), momentum -0.24 (underweight)'. If "
        "`factor_tilts.available` is false, state plainly that factor-tilt data isn't available "
        "for this portfolio — do NOT infer or estimate factor loadings from sector weights or "
        "beta. Research, not advice."
    )
    # Fix 3 — persist for cross-worker reuse (read-through cache; no-op when off).
    try:
        from .portfolio_snapshot import persist_portfolio_snapshot
        persist_portfolio_snapshot(user_id or "", out, account_id, region)
    except Exception as e:
        log.debug("diagnose_portfolio: snapshot persist failed (non-blocking): %s", e)
    return out


if _DIAGNOSE_PORTFOLIO_ENABLED:
    _register(
        name="diagnose_portfolio",
        description=(
            "Run a COMPLETE one-shot portfolio diagnostic — concentration, factor tilts, "
            "missing sectors, risk-adjusted return (Sharpe/Sortino/beta), stress scenarios, and "
            "prioritized attention items + ranked actions — in a single call. Use this as the "
            "FOUNDATION for any 'diagnose / review / how's my portfolio' request instead of "
            "calling portfolio_summary + factor_attribution + stress_test separately; then "
            "synthesize from its fields. Research, not advice."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=_diagnose_portfolio,
    )

_TOOL_STAGE.setdefault("diagnose_portfolio", "strategy")


# ── Strategy lab ─────────────────────────────────────────────────────────────
# Registered last so the lab surface can be removed as a block. The copilot
# needs both halves: without a read it answers about a mix it cannot see, and
# without a write every instruction ends in "here is what you should click".

def _register_lab_tools() -> None:
    from . import lab_tools

    _MIX = {
        "type": "object",
        "description": "Asset id to weight. Percentages or fractions both work.",
        "additionalProperties": {"type": "number"},
    }

    _register(
        name="lab_asset_catalog",
        description=(
            "List every asset class the strategy lab can price, with how many months "
            "of history each has and what caveat it carries. Call this FIRST when the "
            "user asks what they can hold or why something is missing — several "
            "series are far shorter than people assume."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=lab_tools.lab_asset_catalog,
    )

    _register(
        name="lab_backtest_mix",
        description=(
            "Measure a mix of asset classes: compound return, volatility, Sharpe, "
            "deepest fall and recovery, over the window its own holdings cover. "
            "Optionally narrow the window. Research, not advice — it reports what a "
            "mix did and never says whether to hold it."
        ),
        parameters={
            "type": "object",
            "properties": {
                "weights": _MIX,
                "label": {"type": "string"},
                "first_month": {"type": "string", "description": "YYYY-MM"},
                "last_month": {"type": "string", "description": "YYYY-MM"},
                "trailing_months": {"type": "integer"},
            },
            "required": ["weights"],
        },
        handler=lab_tools.lab_backtest_mix,
    )

    _register(
        name="lab_century_mix",
        description=(
            "The same mix measured over the century record instead of the last "
            "decade, using the legs that reach that far back. Answers 'what has "
            "something shaped like this lived through' rather than 'what does this "
            "mix do'. Says which distinctions the older data cannot see."
        ),
        parameters={
            "type": "object",
            "properties": {
                "weights": _MIX,
                "first_year": {"type": "integer"},
                "last_year": {"type": "integer"},
            },
            "required": ["weights"],
        },
        handler=lab_tools.lab_century_mix,
    )

    _register(
        name="lab_stress_mix",
        description=(
            "What a mix did through each named stretch — the Covid crash, the 2022 "
            "inflation shock, the hiking cycle, banking stress, the AI rally. Dated "
            "windows that really happened, not a regime model."
        ),
        parameters={
            "type": "object",
            "properties": {"weights": _MIX},
            "required": ["weights"],
        },
        handler=lab_tools.lab_stress_mix,
    )

    _register(
        name="lab_adjust_mix",
        description=(
            "Apply a relative change to a mix — 'more gold', 'less US equity' — in "
            "percentage points, and re-measure. The difference is taken from a named "
            "holding, or from the largest one not being changed, and the answer says "
            "which. ALWAYS report where the weight came from: silently rebalancing "
            "changes a decision the user thought they were making."
        ),
        parameters={
            "type": "object",
            "properties": {
                "weights": _MIX,
                "changes": {
                    "type": "object",
                    "description": "Asset id to change in percentage points, e.g. {\"gold\": 5}.",
                    "additionalProperties": {"type": "number"},
                },
                "fund_from": {
                    "type": "string",
                    "description": "Asset to take the difference from. Defaults to the largest untouched holding.",
                },
            },
            "required": ["weights", "changes"],
        },
        handler=lab_tools.lab_adjust_mix,
    )

    _register(
        name="lab_explain_window",
        description=(
            "Explain why a mix's measurement window is as short as it is, which "
            "holding is truncating it, and what the window and figures become "
            "without that holding. Use whenever a user asks why the numbers cover "
            "so little time, or why adding something changed everything."
        ),
        parameters={
            "type": "object",
            "properties": {"weights": _MIX},
            "required": ["weights"],
        },
        handler=lab_tools.lab_explain_window,
    )

    _register(
        name="lab_save_mix",
        description=(
            "Save a mix to the user's shelf so they can come back to it or compare "
            "it later. Saving is cheap and reversible and commits them to nothing."
        ),
        parameters={
            "type": "object",
            "properties": {"label": {"type": "string"}, "weights": _MIX},
            "required": ["label", "weights"],
        },
        handler=lab_tools.lab_save,
    )

    _register(
        name="lab_list_shelf",
        description="List the mixes the user has saved in the strategy lab.",
        parameters={"type": "object", "properties": {}, "required": []},
        handler=lab_tools.lab_list_shelf,
    )

    _register(
        name="lab_compare_mixes",
        description=(
            "Measure several mixes side by side. Returns them in the order given "
            "with no score and no winner, and flags when they cover different "
            "windows — which makes the figures incomparable until narrowed."
        ),
        parameters={
            "type": "object",
            "properties": {
                "mixes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"label": {"type": "string"}, "weights": _MIX},
                        "required": ["weights"],
                    },
                },
            },
            "required": ["mixes"],
        },
        handler=lab_tools.lab_compare,
    )

    _register(
        name="lab_run_scenario",
        description=(
            "Compute what a mix does IF stated returns happen — 'equities fall 30%, "
            "bonds gain 5%, inflation runs at 6%'. This is arithmetic on numbers the "
            "user supplies, not a prediction: it never estimates how likely a "
            "scenario is and never attaches a probability to one. Always present the "
            "result as a conditional, and mention the historical analogue it returns "
            "so a hypothetical sits beside what these holdings actually did."
        ),
        parameters={
            "type": "object",
            "properties": {
                "weights": _MIX,
                "shocks": {
                    "type": "object",
                    "description": "Asset id to return over the horizon, as a fraction (-0.3 = fall of 30%). Assets left out are held flat and reported as such.",
                    "additionalProperties": {"type": "number"},
                },
                "horizon_years": {"type": "number"},
                "inflation": {"type": "number", "description": "Annual inflation, as a fraction, to produce a real return."},
                "rates_are_annualised": {"type": "boolean"},
                "label": {"type": "string"},
            },
            "required": ["weights", "shocks"],
        },
        handler=lab_tools.lab_run_scenario,
    )

    _register(
        name="lab_scenario_templates",
        description=(
            "List starting shapes for a forward scenario — equity crash, inflation "
            "shock, sustained stagflation, quiet years. Each is roughly a real "
            "episode's shape, offered to edit. None is a forecast and none carries a "
            "probability."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=lab_tools.lab_scenario_templates,
    )

    _register(
        name="lab_dispersion_range",
        description=(
            "Show how WIDE the range of outcomes is around a return level the user "
            "assumes — not where the middle lands. Requires the user's own assumed "
            "annual return: the engine removes the historical level before "
            "resampling and has no view on it. Percentiles here describe the "
            "resampled distribution, NOT the likelihood of anything happening, and "
            "must never be presented as a probability or a chance of success."
        ),
        parameters={
            "type": "object",
            "properties": {
                "weights": _MIX,
                "assumed_annual_return": {"type": "number", "description": "The user's assumption, as a fraction."},
                "horizon_years": {"type": "integer"},
            },
            "required": ["weights", "assumed_annual_return"],
        },
        handler=lab_tools.lab_dispersion_range,
    )

    _register(
        name="lab_find_analogues",
        description=(
            "Find every stretch in the century record that met a condition — 'ten-year "
            "periods where inflation averaged above 5%' — and report what a mix did "
            "across each. Measurement, not modelling. ALWAYS mention the distinct "
            "episode count alongside the window count: overlapping windows are not "
            "independent observations, and ten views of the 1970s is one decade."
        ),
        parameters={
            "type": "object",
            "properties": {
                "weights": _MIX,
                "field": {"type": "string", "enum": ["inflation", "equity"]},
                "operator": {"type": "string", "enum": [">=", "<="]},
                "threshold": {"type": "number"},
                "window_years": {"type": "integer"},
            },
            "required": ["weights"],
        },
        handler=lab_tools.lab_find_analogues,
    )

    for name in (
        "lab_asset_catalog", "lab_backtest_mix", "lab_century_mix", "lab_stress_mix",
        "lab_adjust_mix", "lab_explain_window", "lab_save_mix", "lab_list_shelf",
        "lab_compare_mixes", "lab_run_scenario", "lab_scenario_templates",
        "lab_dispersion_range", "lab_find_analogues",
    ):
        _TOOL_STAGE.setdefault(name, "strategy")


_register_lab_tools()
