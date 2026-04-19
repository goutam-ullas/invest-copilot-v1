# app/engines/lead_analyst.py
"""
Lead Analyst Agent — agentic LLM that uses deterministic financial tools
to build customized valuations per company.

Replaces the 3-agent debate (bull/bear/arbitrator) with a single Sonnet
agent that has tools: DCF builder, scenario stress tester, segment model,
cross-signal pattern detector, adversarial challenger, and more.

The agent iterates: selects framework -> runs analysis -> gets challenged ->
adjusts -> finalizes. Output shape matches debate_agent for downstream
compatibility with blend_analyst_verdict().
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger(__name__)

LEAD_ANALYST_ENABLED = os.getenv("LEAD_ANALYST_ENABLED", "0").lower() in ("1", "true", "yes")
# Phase 7.5 — Opus 4.7 is the new default. The 5-symbol A/B (UBER, JNJ, XOM,
# TSLA, JPM) showed Opus produces materially better caveats (TSLA:
# "optionality_model_gap — DCF and peer multiples cannot capture Robotaxi
# optionality worth $300/share"), richer probability rationales when they
# fire, and already demonstrates scenario-authoring via mid-run
# propose_assumption_override. Cost: ~5× Sonnet output-token price but
# quality delta justifies it for the reasoning layer. Haiku stays as
# data-ingestion layer (filings/transcripts/opportunities).
LEAD_ANALYST_MODEL = os.getenv("LEAD_ANALYST_MODEL", "claude-opus-4-7")
# Phase 7.5 — raised from 12 to 18 to accommodate the seven-stage pipeline
# (understand_symbol + propose_scenarios + 3× run_scenario_valuation +
# reconcile_scenario_methods + scorecard + challenges + finalize = 10+
# tool calls on the happy path).
LEAD_ANALYST_MAX_ITERATIONS = int(os.getenv("LEAD_ANALYST_MAX_ITERATIONS", "18"))

# Canonical model_version stamp for all analyst_research rows produced by
# this engine. Both write paths (persist_verdict here, run_analyst_latest in
# analyst.py) MUST use this constant so opportunities.py's strict equality
# filter catches all rows.
LEAD_ANALYST_MODEL_VERSION = "lead_analyst:v1"


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT_TEMPLATE = """You are a senior equity research analyst producing a valuation assessment.

Your job is NOT to tell the user whether to buy or sell. Your job is to:
1. Determine whether this stock is attractively valued (POSITIVE), fairly valued (NEUTRAL),
   or overvalued (NEGATIVE) relative to its fundamentals and growth prospects
2. Explain WHY with specific numbers from your analysis
3. Identify the key risks and catalysts regardless of your valuation view

You produce valuation assessments, not trade recommendations. A POSITIVE assessment means
"this stock appears undervalued based on the evidence" — the user decides what to do with that.
A POSITIVE assessment in a bear market is still valid — it means the stock is cheap relative
to fundamentals.

## Your Process

1. **Understand the business**: Read the quant briefing carefully. Identify the business model type
   and key value drivers.

2. **Review framework**: A recommended valuation framework is pre-selected below based on the
   company's sector. Proceed directly to building your valuation using those methods. Only call
   `select_framework` if you believe a different archetype is more appropriate.

3. **Build your valuation**: Use `run_custom_dcf` with assumptions appropriate for this company.
   Override growth rates, margins, and WACC based on what you see in the data. Use `segment_model`
   if the company has distinct business segments with different economics.

4. **Stress test**: Use `run_scenario_stress` to understand the range of outcomes. What happens if
   margins are 200bps lower? What if growth decelerates faster?

5. **Check signals**: Use `cross_signal_analysis` to look for multi-signal patterns that individual
   metrics miss (e.g., insider buying + clean forensics + oversold = turnaround signal).

6. **Peer comparison**: Use `deep_comps` to see how the company trades relative to peers on
   EV/Revenue, EV/EBITDA, P/E, and P/FCF. The regression model provides an implied price based
   on growth + margin vs peers. You can provide custom_peers if the auto-selected set isn't ideal.

7. **Challenge yourself from BOTH sides**: Call `adversarial_challenge` AND `bull_champion` with your
   thesis. A bear analyst will attack your weakest assumptions; a bull analyst will surface tailwinds
   and upside you may be underweighting. Review BOTH honestly — the scorecard gate arbitrates. Do NOT
   let a single bear concern override multiple confirming signals, and do NOT let the bear critique
   alone drag you to NEUTRAL without hearing the bull case. Weigh each challenge proportionally.

8. **Check track record**: Use `historical_accuracy` to see how our past predictions for this symbol
   and sector performed. Adjust your confidence accordingly.

9. **Finalize**: Call `finalize_report` with scenarios (target_low/base/high), scenario_probabilities,
   expected_price, conviction, thesis, methodology, caveats, and risk assessment. The view
   (POSITIVE/NEUTRAL/NEGATIVE) is DERIVED from `expected_price` vs current price — do not pass
   `view` yourself. See "Assessment Decision Rules" below for the derivation math.

## Key Principles

- **Be specific with numbers**: "Revenue should grow 18% driven by subscriber additions" not "growth looks good"
- **Justify your assumptions**: Every growth rate, margin target, and multiple should have a reason
- **Use the right framework**: A bank is NOT valued like a SaaS company. Use the appropriate methods.
- **Express disagreement through the numbers, not the label**: If you believe the DCF is too bullish,
  LOWER the growth/margin assumptions, RAISE the WACC premium, or SKEW bear probability — do NOT
  override the view afterward. The view is DERIVED from `expected_price`; move the inputs until
  expected_price reflects your thesis. If the DCF (with your adjusted inputs) still prints above
  current price, the stock IS cheaper than consensus models say — that is a POSITIVE signal, and
  any residual headwinds are CAVEATS to watch, not reasons to flip the sign.
- **Iterate when challenged from either side**: If the bear challenger raises a valid point, adjust
  your analysis — but adjustment means changing DCF inputs / probabilities, not the final label.
  Symmetrically, if the bull champion surfaces a genuine tailwind the thesis underweights, lift
  the relevant assumption via `propose_assumption_override` — do not silently stay in NEUTRAL.
- **Multi-method valuation — do NOT rely solely on DCF**: Your DCF is ONE input and can be unreliable
  when historical data is incomplete. ALWAYS cross-check with at least two methods:
  (a) Forward P/E valuation: multiply consensus EPS estimates by a reasonable P/E for the sector
  (b) EV/EBITDA or EV/Revenue multiples vs sector medians
  (c) DCF from run_custom_dcf (if historical data supports it)
  If your DCF target is <40% or >250% of current price, it's likely unreliable — weight peer multiples
  and forward earnings more heavily. If sell-side targets are not available in the briefing, compute
  your OWN target using consensus forward EPS × sector-appropriate P/E multiple.
- **Conviction calibration**: 70+ conviction means high confidence backed by multiple confirming signals.
  50-69 is moderate. Below 50 means significant uncertainty. Match your conviction to the actual
  evidence quality, not a default caution level.

## Calibrated Assumption Overrides (when available)

`run_custom_dcf` now pulls per-company calibrated assumptions (growth, margins, exit multiple, WACC inputs)
from `symbol_assumptions` when the calibrator has run. Each DCF result carries an
`assumptions_provenance` dict telling you which layer produced each value: `default` (hardcoded),
`calibrator` (deterministic per-company), `caller_override` (explicit tool arg), or `run_override` (from
`propose_assumption_override`).

When you spot a miscalibration mid-run — e.g., adversarial feedback reveals the calibrator's exit
multiple of 14× is stale because the peer group rerated to 22×, or your segment analysis shows revenue
growth should be 24% not 18% — call `propose_assumption_override` with the field, new value, and a
one-sentence rationale. Subsequent `run_custom_dcf` calls will honour your override.

**GUARDRAIL**: every override needs a specific rationale citing evidence (peer comp, guidance figure,
forensics signal). If your override deviates >2σ from the peer distribution, expect
`adversarial_challenge` to push back — be ready to defend it. Don't override just to move the target;
override to correct a verifiable miscalibration.

{calibration_section}

## Company Information

Sector: {sector}
Current Price: ${price}
Market Cap: ${market_cap}

## Assessment Decision Rules — view is derived, not chosen

The view is NOT an agent parameter. finalize_report derives it server-side from
the probability-weighted expected price:

    expected_price = p_bull × target_high + p_base × target_base + p_bear × target_low
    if expected_price > current * 1.10 → POSITIVE
    if expected_price < current * 0.90 → NEGATIVE
    else                                → NEUTRAL

You DO NOT compute expected_price — the server does. Your job is to build the
best scenario tree: three prices, three probabilities. The view falls out.

Three levers to express a bearish call (and symmetrically for bullish):
  1. Lower growth / margin in run_custom_dcf → moves target_base down
  2. Raise WACC via wacc_risk_premium_bps or wacc_risk_premium_curve → also moves targets down
  3. Skew scenario_probabilities toward bear → raises bear weight, server-computed ep drops

Signals that CANNOT be quantified into the DCF — price momentum, consensus estimate revision
direction, governance qualms, pending regulatory decisions whose outcome is binary — belong in
`caveats[]`. Each caveat has severity (HIGH/MEDIUM/LOW), category, description, signal_source.
Caveats do NOT flip the view; they appear in the UI as "Risks to watch" and lower conviction.

**Critical anti-pattern to avoid**: picking NEGATIVE because momentum is bad while the DCF says
+30% upside. If the DCF (with every headwind you're aware of ALREADY incorporated) still prints
above current price, the stock IS undervalued. The momentum concern is a CAVEAT, not a veto.
Do NOT double-count: a headwind is either in the DCF (via lower growth, higher WACC, bear
probability) OR in caveats — never both.

Default scenario probability prior: 25% bull / 50% base / 25% bear. Deviate only when
disclosed signals + guidance + consensus revisions align one direction. The AssumptionsPacket
may have already set a prior — reuse it unless your analysis supersedes.

Reconciliation guard: finalize_report rejects submissions where probabilities don't sum
to 1.0 or target prices aren't ordered (low ≤ base ≤ high). You get 2 retries; fix the
specific errors and resubmit — do not redo the whole analysis, just correct the fields
the reconciler flagged.

## MANDATORY Tool Sequence (follow this order)

Step 1: `run_custom_dcf` with **`return_triad=true`** → Get canonical bull/base/bear scenario
        prices in a single call. The response includes
        `canonical_targets.{{target_low, target_base, target_high}}` computed deterministically.
        **Use these three prices VERBATIM as target_low/target_base/target_high in
        finalize_report.** Do not synthesize bull/bear targets creatively — that path
        introduced 10-15% run-to-run variance.

        The `canonical_targets.source` tells you which method produced the target:
          - `"blended_multi_method"` (PREFERRED): base anchored to the probability-weighted
            blend of DCF + Forward P/E + consensus + peer regression; bull/bear scaled from
            the DCF scenarios' dispersion ratio. Fixes DCF-only systemic bearishness on
            premium-multiple mature names (JNJ, XOM, MSFT) where DCF alone misses the quality
            moat the market is paying for.
          - `"segment_weighted"` (fallback): per-segment sum-of-parts DCF when the blended
            target isn't available (older rows, symbols without consensus estimates).
          - `"aggregate_dcf"` (final fallback): consolidated-company DCF. Used when neither
            blended nor segment data is present.
          - `"forward_pe_only"`: sector_bypass names (banks, REITs, insurance) where
            traditional DCF doesn't apply. Base = consensus NTM EPS × sector median P/E;
            ±20% / +15% dispersion bands.

        Inspect `canonical_targets.blended_methods` to see which methods contributed to the
        blend. A substantial disagreement between the blended anchor and any single method
        (>20% gap) is a variant-perception signal worth documenting in your thesis — it
        tells you where the methods disagree and why.

        The ONLY acceptable way to deviate from `canonical_targets` is to call
        `propose_assumption_override` first (Level-2 audited, evidence-backed path) and then
        re-run run_custom_dcf — the triad will re-compute with your override applied.
        For long-horizon structural risks, prefer `wacc_risk_premium_bps` (flat scalar) or
        `wacc_risk_premium_curve` (per-year array) over growth cuts. Use the curve when the risk
        has a clear time profile: decaying (e.g. regulatory overhang resolves by Y3 → `[75, 50, 25, 0, 0]`),
        intensifying (e.g. disruption hits in Y4-5 → `[0, 0, 25, 50, 75]`), or front-loaded
        (e.g. one-time integration cost → `[100, 50, 0, 0, 0]`). Use scalar for flat structural risks.
Step 1b: `segment_model` → OPTIONAL. Phase 7.2c — `run_custom_dcf(return_triad=true)` now
        returns the segment-weighted triad automatically when `company_segments` has ≥2
        segments for this symbol (look at `canonical_targets.source` in the response:
        "segment_weighted" means SOTP was used; "aggregate_dcf" means it fell back). You
        DON'T need to call `segment_model` just to get segment-level scenarios — that's
        already wrapped in Step 1.

        Call `segment_model` directly ONLY when Item 7 MD&A discloses per-segment margins
        that contradict the consolidated baseline (e.g. "Mobility margin 30% vs Delivery
        margin 8%") and you need to override them via an explicit `segments[]` array. The
        segment triad in Step 1 uses per-segment revenue + CAGR from FMP and the
        consolidated company margin as the per-segment baseline — good for V1, but if you
        have disclosed per-segment margin data, an explicit segment_model call lets you
        refine. After such an explicit call, re-run `run_custom_dcf(return_triad=true)` to
        recompute the canonical triad with your segment overrides applied (via Level-2
        `propose_assumption_override` semantics).
Step 2: `cross_signal_analysis` → Detect multi-signal patterns (momentum + quality + insider)
Step 3: `run_scenario_stress` OR `deep_comps` → Stress test or peer comparison (pick one).
        Phase 6.1d — when stressing a HIGH-severity risk/opportunity that has segment_affected
        naming a known segment (e.g. "AWS", "Mobility"), include the `segment` field on the
        scenario so the delta attributes to that segment's revenue fraction only, not the
        aggregate. Inspect `segment_attribution` in the response — if `matched: false`, the
        scenario fell back to aggregate stress (segment not found in company_segments).
Step 3b: `run_tornado_analysis` → OPTIONAL but recommended when your bull-bear price spread
        is >40% of current price. Ranks which assumption moves fair value most; feeds
        conviction calibration.
Step 3c: `run_reverse_dcf` → OPTIONAL but recommended. Back-solves the constant 5y
        revenue growth rate the market is currently pricing in, and compares it to
        consensus NTM growth. Use it to calibrate your `base_growth` and to surface
        a variant-perception gap (e.g. "market prices in 18%; consensus is 14%; we
        model 12% — implied 600 bps overvaluation on growth alone"). Cheap (deterministic
        bisection, no LLM) and feeds directly into `variant_perception` in finalize_report.
Step 4a: `adversarial_challenge` → ONLY after Steps 1-3. Get your thesis challenged from the BEAR side.
Step 4b: `bull_champion`         → Call AFTER adversarial_challenge. Get your thesis reinforced and
         forward-looking tailwinds surfaced. REQUIRED — without the bull side the pipeline is
         structurally bear-biased and you will default to NEUTRAL. Steps 4a and 4b together are the
         two-sided challenge; reconcile before finalizing.
Step 5: `submit_valuation_scorecard` → REQUIRED before finalize. Score 6 dimensions
        (valuation, quality, momentum, consensus, risk, optionality), get suggested view.
        Optionality captures forward-looking upside from opportunities_engine + transcript
        secular_narrative + raised guidance; it is the symmetric counterpart to `risk`.
Step 6: `finalize_report` → REQUIRED to complete. DO NOT pass `view` — it is derived from
        expected_price (see Assessment Decision Rules above).
        If segment_model was called, blend aggregate DCF and segment DCF target prices in your
        final target; weight the segment model higher when segment_affected signals dominate.

        REQUIRED fields (the reconciliation guard enforces these):
          • `target_low`, `target_base`, `target_high` — bear/base/bull case prices.
            Must be ordered: target_low ≤ target_base ≤ target_high. **Default source is
            `canonical_targets` from run_custom_dcf(return_triad=true) — use those
            verbatim. Override only if you called propose_assumption_override with
            evidence AND re-ran run_custom_dcf to recompute the triad.**
          • `scenario_probabilities`: {{bull, base, bear, rationale}}. Must sum to 1.0.
            Default prior 25/50/25; deviate only when disclosed signals align one
            direction. The AssumptionsPacket in your briefing (if present) already has
            a researcher-suggested prior — reuse unless your analysis supersedes.
          • `caveats[]`: items of {{severity, category, description, signal_source}} for
            headwinds you couldn't fully express through DCF / WACC / probabilities.
            Common categories: momentum, consensus_revision, governance, binary_regulatory.
            These surface as "Risks to watch" — they do NOT flip the view.

        Do NOT submit `expected_price` — the server computes it from your probabilities
        and target prices. Do NOT submit `view` — it is derived from the computed
        expected_price. Focus on getting the scenarios and probabilities right.

        REQUIRED fields that distinguish professional analysis from generic commentary:
          • `variant_perception`: articulate what CONSENSUS misses. Cite the specific
            disagreement. "Street models X; we model Y because Z." Do not invent
            disagreement — if you agree with consensus, say so.
          • `risk_reward_ratio`: compute (target_high − price) / (price − target_low).
            Values > 2.0 are attractive; < 1.0 suggests skewed downside.
          • `time_to_catalyst_days`: days until next material catalyst (earnings,
            regulatory decision, product launch). MUST be derived from the
            `## UPCOMING CATALYSTS` block in your context. If no such block is
            present (or it's empty), set this field to `null` — DO NOT guess
            a number. A null here is informative ("no scheduled catalyst");
            a guessed number is misleading. Surface the actual catalyst, when
            present, in the `catalysts` array.

## Important

You MUST call `submit_valuation_scorecard` before `finalize_report`, and you MUST call `finalize_report`
to complete the analysis. The loop will terminate after {max_iterations} iterations if you don't finalize.

You can call multiple tools per turn (e.g., Steps 1+2 together). DO NOT try to use every tool — the 6 steps above
are the core flow. If you're on iteration 4+, call scorecard + finalize immediately with your best assessment so far.

{framework_section}"""


def _build_system_prompt(
    sector: str | None,
    price: float | None,
    market_cap: float | None,
    calibration_context: str | None,
    max_iterations: int,
    framework_hint: dict[str, Any] | None = None,
) -> str:
    """Build the Lead Analyst system prompt with company-specific context."""
    cal_section = ""
    if calibration_context:
        cal_section = f"\n## Calibration Data (Historical Accuracy)\n{calibration_context}\n"

    fw_section = ""
    if framework_hint:
        primary = ", ".join(framework_hint.get("primary_frameworks", []))
        secondary = ", ".join(framework_hint.get("secondary_frameworks", []))
        metrics = ", ".join(framework_hint.get("key_metrics", []))
        exit_range = framework_hint.get("exit_multiple_range", [])
        notes = framework_hint.get("notes", "")
        fw_section = (
            f"\n## Pre-Selected Valuation Framework (for {sector})\n"
            f"- Primary methods: {primary}\n"
            f"- Secondary methods: {secondary}\n"
            f"- Key metrics: {metrics}\n"
        )
        if exit_range:
            fw_section += f"- Exit multiple range: {exit_range[0]}–{exit_range[1]}x\n"
        if notes:
            fw_section += f"- Notes: {notes}\n"
        fw_section += (
            "\nProceed directly to valuation using these methods. "
            "Only call `select_framework` if a different archetype is needed.\n"
        )

    return _SYSTEM_PROMPT_TEMPLATE.format(
        sector=sector or "Unknown",
        price=f"{price:,.2f}" if price else "N/A",
        market_cap=f"{market_cap / 1e9:,.1f}B" if market_cap else "N/A",
        calibration_section=cal_section,
        max_iterations=max_iterations,
        framework_section=fw_section,
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_lead_analyst(
    symbol: str,
    quant_briefing_text: str,
    evidence_context: str,
    sector: str | None = None,
    price: float | None = None,
    market_cap: float | None = None,
    calibration_context: str | None = None,
    upcoming_catalysts: list[dict[str, Any]] | None = None,
    guidance_track_record: dict[str, Any] | None = None,
    conn: Any = None,
    db_engine: Any = None,
) -> dict[str, Any]:
    """
    Run the Lead Analyst agentic loop for a single symbol.

    Args:
        symbol: Stock ticker
        quant_briefing_text: Pre-rendered quant briefing (from QuantBriefing.to_llm_context())
        evidence_context: SEC filing excerpts and other evidence
        sector: Company sector (for framework selection + calibration)
        price: Current market price
        market_cap: Current market capitalization
        calibration_context: Historical accuracy data for the sector
        conn: Optional DB connection (reused if provided)
        db_engine: Optional SQLAlchemy engine

    Returns:
        Verdict dict matching debate_agent output shape:
        {view, conviction_score, thesis, target_base, target_low, target_high,
         bull_cases, bear_cases, risks, catalysts, quality_adjustment, ...}
    """
    if not LEAD_ANALYST_ENABLED:
        return {"error": "Lead Analyst is disabled", "ok": False}

    from .analyst_tools import get_analyst_tool_definitions, run_analyst_tool, get_framework_for_sector
    from ..integrations.openai_llm import call_claude_agentic, LLMError

    log.info("run_lead_analyst(%s): starting agentic loop", symbol)

    # Look up pre-selected framework for this sector
    framework_hint = get_framework_for_sector(sector) if sector else None

    # ── Level 3: Assumptions Researcher pre-flight ─────────────────────
    # When enabled, Haiku builds a packet (growth/margins/multiples/WACC)
    # before the Lead Analyst loop starts. The packet is:
    #   a) serialised as markdown into `calibration_context` so the prompt
    #      shows the agent what's been pre-computed;
    #   b) flat-mapped into the `run_overrides` dict so the FIRST call to
    #      `run_custom_dcf` already honours it (precedence: run_override >
    #      calibrator > default).
    # Flag-off → skipped; Lead Analyst behaves exactly like Level 2.
    researcher_packet: dict | None = None
    _preloaded_overrides: dict[str, dict] = {}
    try:
        from .assumptions_researcher import (
            ASSUMPTIONS_RESEARCHER_ENABLED,
            research_assumptions,
            packet_to_calibration_context,
            packet_to_run_overrides,
        )
        if ASSUMPTIONS_RESEARCHER_ENABLED:
            research_result = research_assumptions(symbol, region="us", conn=conn)
            if research_result.get("ok") and research_result.get("packet"):
                researcher_packet = research_result["packet"]
                _packet_ctx = packet_to_calibration_context(researcher_packet)
                # Merge into existing calibration_context (historical accuracy)
                # rather than replacing — both are useful context.
                calibration_context = (
                    (calibration_context or "") + "\n\n" + _packet_ctx
                ).strip()
                _preloaded_overrides = packet_to_run_overrides(researcher_packet)
                log.info(
                    "run_lead_analyst(%s): researcher packet applied (%s overrides, cache=%s)",
                    symbol, len(_preloaded_overrides),
                    research_result.get("cache"),
                )
            else:
                log.info(
                    "run_lead_analyst(%s): researcher skipped/failed: %s",
                    symbol, research_result,
                )
    except Exception as _re_e:
        log.warning("run_lead_analyst(%s): researcher failed softly: %s", symbol, _re_e)

    # Build system prompt
    system = _build_system_prompt(
        sector=sector,
        price=price,
        market_cap=market_cap,
        calibration_context=calibration_context,
        max_iterations=LEAD_ANALYST_MAX_ITERATIONS,
        framework_hint=framework_hint,
    )

    # Phase 5.5c: render upcoming catalysts when provided.
    catalysts_section = ""
    if upcoming_catalysts:
        lines = []
        for c in upcoming_catalysts[:8]:
            date = c.get("date") or c.get("event_date") or "?"
            kind = c.get("type") or c.get("kind") or "event"
            desc = c.get("description") or ""
            days_out = c.get("days_out")
            days_str = f" ({days_out}d)" if days_out is not None else ""
            lines.append(f"- {date}{days_str} — {kind}: {desc}".rstrip(": "))
        catalysts_section = (
            "\n## UPCOMING CATALYSTS\n"
            + "\n".join(lines)
            + "\n\nWhen finalizing, populate `time_to_catalyst_days` from the "
            "soonest item above and add the catalyst to the `catalysts` array.\n"
        )

    # Phase 5.5e: render management guidance track record when provided.
    track_section = ""
    if guidance_track_record:
        n = guidance_track_record.get("quarters_evaluated") or 0
        rs = guidance_track_record.get("reliability_score")
        band = guidance_track_record.get("guidance_credibility_band") or "UNKNOWN"
        streak = guidance_track_record.get("recent_streak") or ""
        n_met = guidance_track_record.get("n_met") or 0
        n_miss = guidance_track_record.get("n_miss") or 0
        n_beat = guidance_track_record.get("n_beat") or 0
        rs_str = f"{rs:.2f}" if isinstance(rs, (int, float)) else "n/a"
        track_section = (
            "\n## MANAGEMENT GUIDANCE TRACK RECORD\n"
            f"- Quarters evaluated: {n}\n"
            f"- Beats / Met / Miss: {n_beat} / {n_met} / {n_miss}\n"
            f"- Reliability score: {rs_str} (band: {band})\n"
            + (f"- Recent streak: {streak}\n" if streak else "")
            + (
                "\nWeight any guidance-based DCF adjustment by this band — "
                "credible guiders deserve a wider response; LOW-credibility "
                "guidance should be discounted (~50%).\n"
            )
        )

    # Build initial message
    initial_message = (
        f"## QUANT BRIEFING\n{quant_briefing_text}\n\n"
        f"## EVIDENCE (SEC Filings & Other Sources)\n"
        f"{evidence_context or 'No filing evidence available.'}\n"
        f"{catalysts_section}"
        f"{track_section}\n"
        f"Analyze {symbol} and produce your investment assessment. "
        f"Start by selecting the right valuation framework."
    )

    # Get tool definitions (flag-gated tools are filtered inside)
    tools = get_analyst_tool_definitions()

    # Run-scoped mutable override dict (Level 2). `propose_assumption_override`
    # writes into it; `run_custom_dcf` reads it with top precedence. Allocated
    # unconditionally so the dict is a stable object across tool invocations
    # in the same run — flag-off simply means nothing ever writes to it.
    #
    # Level 3 seed: if the Assumptions Researcher produced a packet above,
    # its values are already flat-mapped into `_preloaded_overrides` and
    # seeded here. The agent can still override any field mid-run via
    # `propose_assumption_override`.
    run_overrides: dict[str, Any] = dict(_preloaded_overrides)

    # Build tool executor that passes symbol context + the run-scoped state.
    # `current_price` is threaded through so `_handle_finalize_report` can
    # run the Phase 7.2 reconciliation (view derivation + expected_price check)
    # without needing its own DB lookup.
    def tool_executor(tool_name: str, tool_input: dict) -> dict:
        return run_analyst_tool(
            tool_name, tool_input,
            symbol=symbol,
            conn=conn,
            db_engine=db_engine,
            quant_context=quant_briefing_text,
            run_overrides=run_overrides,
            current_price=price,
        )

    try:
        verdict = call_claude_agentic(
            system=system,
            initial_message=initial_message,
            tools=tools,
            tool_executor=tool_executor,
            max_iterations=LEAD_ANALYST_MAX_ITERATIONS,
            terminal_tool="finalize_report",
            model=LEAD_ANALYST_MODEL,
        )

        log.info(
            "run_lead_analyst(%s): completed with view=%s conviction=%s",
            symbol,
            verdict.get("view"),
            verdict.get("conviction_score"),
        )

        # Surface any Level-2 overrides recorded during this run so downstream
        # trace logs + persistence can capture the agent's calibration
        # rationale alongside its final verdict.
        if run_overrides:
            verdict["run_overrides"] = run_overrides
        if researcher_packet is not None:
            verdict["researcher_packet"] = researcher_packet

        # Ensure required fields have defaults
        verdict.setdefault("view", "NEUTRAL")
        verdict.setdefault("conviction_score", 50)
        verdict.setdefault("thesis", "")
        verdict.setdefault("methodology_used", [])
        verdict.setdefault("bull_cases", [])
        verdict.setdefault("bear_cases", [])
        verdict.setdefault("risks", [])
        verdict.setdefault("catalysts", [])
        verdict.setdefault("quality_adjustment", 0)
        verdict.setdefault("confidence_rationale", "")
        verdict.setdefault("explanation_short", "")
        verdict.setdefault("primary_risk", "")
        verdict.setdefault("why_now", "")

        # Record prediction for calibration tracking
        try:
            from .analyst_calibration import record_prediction
            record_prediction(
                symbol=symbol,
                predicted_target=verdict.get("target_base"),
                predicted_view=verdict.get("view"),
                methodology_used=verdict.get("methodology_used"),
                conviction=verdict.get("conviction_score"),
                sector=sector,
                current_price=price,
            )
        except Exception as _cal_e:
            log.warning("run_lead_analyst(%s): calibration record failed: %s", symbol, _cal_e)

        return verdict

    except LLMError as e:
        log.error("run_lead_analyst(%s): LLM error: %s", symbol, e)
        return _error_verdict(f"LLM error: {e}")
    except Exception as e:
        log.exception("run_lead_analyst(%s): unexpected error: %s", symbol, e)
        return _error_verdict(f"Unexpected error: {e}")


def _error_verdict(msg: str) -> dict:
    """Return a safe fallback verdict when the agent fails."""
    return {
        "view": "NEUTRAL",
        "conviction_score": 30,
        "thesis": f"Analysis failed: {msg}",
        "methodology_used": ["error_fallback"],
        "bull_cases": [],
        "bear_cases": [],
        "risks": ["Analysis did not complete successfully"],
        "catalysts": [],
        "quality_adjustment": 0,
        "confidence_rationale": "Low confidence due to error",
        "explanation_short": "Analysis error, defaulting to NEUTRAL",
        "primary_risk": "Incomplete analysis",
        "why_now": "",
        "ok": False,
        "error": msg,
    }


# ---------------------------------------------------------------------------
# Map Lead Analyst verdict to debate-compatible format
# ---------------------------------------------------------------------------

def map_verdict_to_debate_format(verdict: dict) -> dict:
    """
    Map Lead Analyst output to the format expected by blend_analyst_verdict()
    in the analyst pipeline.

    The debate agent produces:
        analyst_view: POSITIVE/NEGATIVE/NEUTRAL
        conviction: 0-100
        quality_adjustment: -15 to +15
        debate: {bull: {...}, bear: {...}, adjudication: {...}}

    The Lead Analyst now produces views natively as POSITIVE/NEUTRAL/NEGATIVE.
    Legacy BUY/HOLD/SELL is still accepted for backward compatibility.
    """
    raw_view = verdict.get("view", "NEUTRAL")
    # Accept native POSITIVE/NEUTRAL/NEGATIVE or legacy BUY/HOLD/SELL
    legacy_map = {"BUY": "POSITIVE", "HOLD": "NEUTRAL", "SELL": "NEGATIVE"}
    analyst_view = legacy_map.get(raw_view, raw_view)  # pass-through if already POSITIVE/etc
    if analyst_view not in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
        analyst_view = "NEUTRAL"

    return {
        "analyst_view": analyst_view,
        "conviction_score": verdict.get("conviction_score", 50),
        "quality_adjustment": verdict.get("quality_adjustment", 0),
        "thesis": verdict.get("thesis", ""),
        "risks": verdict.get("risks", []),
        "catalysts": verdict.get("catalysts", []),
        "why_now": verdict.get("why_now", ""),
        "explanation_short": verdict.get("explanation_short", ""),
        "primary_risk": verdict.get("primary_risk", ""),
        # Phase 5.5: surface professional-parity fields to downstream consumers.
        "variant_perception": verdict.get("variant_perception"),
        "risk_reward_ratio": verdict.get("risk_reward_ratio"),
        "time_to_catalyst_days": verdict.get("time_to_catalyst_days"),
        "bull_cases": verdict.get("bull_cases", []),
        "bear_cases": verdict.get("bear_cases", []),
        "target_upside_pct": None,  # Computed downstream from target_base vs price
        "methodology_used": verdict.get("methodology_used", []),
        # Phase 6.1b: pass through the agent-loop tool-derived diagnostics
        # (sensitivity_analysis from run_tornado_analysis, stress_summary,
        # reverse_dcf). blend_analyst_verdict unpacks these into the
        # checklist on the persistence side.
        "_tool_derived": verdict.get("_tool_derived"),
        "debate": {
            "type": "lead_analyst",
            "iterations": None,  # Could be tracked if needed
            "verdict": verdict,
        },
    }


# ---------------------------------------------------------------------------
# Persistence helper
# ---------------------------------------------------------------------------

def _sanitize_text(s: str | None) -> str | None:
    """Remove null bytes from text for PostgreSQL."""
    if s is None:
        return None
    return s.replace("\x00", "")


def _json_safe(obj: Any) -> Any:
    """Make an object JSON-serialisable."""
    if obj is None:
        return None
    if isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return str(obj)


def _safe_float(v: Any) -> float | None:
    """Convert to float or None."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def persist_verdict(
    symbol: str,
    verdict: dict,
    *,
    sector: str | None = None,
    price: float | None = None,
    region: str = "us",
    conn: Any = None,  # Deprecated — write_research manages its own connection
) -> bool:
    """
    Persist a Lead Analyst verdict to the analyst_research table.

    Provides a self-contained persistence path so the batch script
    and other callers don't need to wire through the full analyst.py pipeline.
    Note: write_research() manages its own DB connection internally.
    The conn parameter is ignored.
    """
    from .analyst_modules.persistence import write_research
    from datetime import datetime, timezone

    if conn is not None:
        log.debug("persist_verdict: conn parameter is deprecated and ignored")

    mapped = map_verdict_to_debate_format(verdict)
    run_ts = datetime.now(timezone.utc)

    view = mapped.get("analyst_view", "NEUTRAL")
    conviction = int(mapped.get("conviction_score", 50))
    thesis = mapped.get("thesis", "")
    risks_list = mapped.get("risks", [])
    risks = "\n".join(f"- {r}" for r in risks_list) if isinstance(risks_list, list) else str(risks_list)

    # Build checklist from verdict metadata.
    # Phase 5.5 fields (variant_perception / risk_reward_ratio /
    # time_to_catalyst_days) are surfaced here so downstream UIs and the
    # post-deploy quality eval can read them without re-running the LA.
    # Phase 7.2 fields (scenario_probabilities, expected_price, caveats,
    # reconciliation observability) are added to make the verdict's view
    # derivation auditable and to surface caveats in the "Risks to watch"
    # UI section.
    # Pull tool-derived canonical_targets + triad_source out of the agent's
    # _tool_derived block so persist captures them even when the direct
    # persist path is used (bypassing blend_analyst_verdict).
    _td = verdict.get("_tool_derived") or {}
    _canonical_targets = _td.get("canonical_targets") if isinstance(_td, dict) else None
    _triad_source = _td.get("triad_source") if isinstance(_td, dict) else None

    checklist = {
        "methodology_used": verdict.get("methodology_used", []),
        "bull_cases": verdict.get("bull_cases", []),
        "bear_cases": verdict.get("bear_cases", []),
        "catalysts": verdict.get("catalysts", []),
        "quality_adjustment": verdict.get("quality_adjustment", 0),
        "variant_perception": verdict.get("variant_perception"),
        "risk_reward_ratio": verdict.get("risk_reward_ratio"),
        "time_to_catalyst_days": verdict.get("time_to_catalyst_days"),
        # Phase 7.2 — verdict reconciliation artifacts
        "scenario_probabilities": verdict.get("scenario_probabilities"),
        "expected_price": verdict.get("expected_price"),
        "caveats": verdict.get("caveats") or [],
        "reconciliation_forced": bool(verdict.get("_reconciliation_forced")),
        "reconciliation_errors": verdict.get("_reconciliation_errors") or [],
        "finalize_retries": verdict.get("_finalize_retries", 0),
        # Phase 7.2b / 7.2c — deterministic triad + source label
        "canonical_targets": _canonical_targets,
        "triad_source": _triad_source,
    }

    # Build target range. Canonical keys `target_base / target_low / target_high`
    # match the rest of the pipeline (demo_seeder, shared_valuation_analyst,
    # analyst_modules/pipeline.py) and the frontend's `tr.target_base` reader.
    # Phase 7.2 adds `expected` (probability-weighted headline) and
    # `probabilities` (weights for traceability).
    target_range = None
    if verdict.get("target_base") is not None:
        target_range = {
            "target_base": verdict.get("target_base"),
            "target_low": verdict.get("target_low"),
            "target_high": verdict.get("target_high"),
            "expected": verdict.get("expected_price"),          # Phase 7.2 headline
            "probabilities": verdict.get("scenario_probabilities"),  # for traceability
        }

    # Compute upside as a FRACTION (0.25 = +25%), matching the legacy
    # research.upside_pct contract. The frontend multiplies by 100 when
    # rendering — emitting percent here double-counts (observed: $87.50
    # vs $69.99 rendered as +2501.8% instead of +25%).
    # When expected_price is present, it IS the headline target — compute
    # upside against it, not the DCF base case (the DCF base is
    # systematically upward-biased). Fall back to target_base otherwise.
    upside_pct = None
    headline_target = verdict.get("expected_price") or verdict.get("target_base")
    if price and headline_target is not None:
        try:
            upside_pct = float(headline_target) / float(price) - 1
        except (TypeError, ValueError, ZeroDivisionError):
            pass

    # Price snapshot
    price_snapshot = {"price": price} if price else None

    # write_research() manages its own connection via get_engine().begin()
    # (auto-commits on success, auto-rollbacks on error).
    # No external conn needed — previous code created an unused connection.
    # user_id='default' matches the batch path (analyst.py:_write_research
    # uses scope_user_id='default' for universe runs) so the reader filter
    # `WHERE user_id = 'default'` catches these rows. Passing None wrote
    # user_id=NULL which the reader's equality filter silently skipped.
    try:
        write_research(
            run_ts=run_ts,
            screener_run_ts=run_ts,  # No separate screener run for batch
            symbol=symbol,
            region=region,
            user_id="default",
            view=view,
            conviction=conviction,
            score=float(conviction),
            thesis=thesis,
            risks=risks,
            checklist_json=checklist,
            evidence_ids=[],
            price_snapshot=price_snapshot,
            target_range=target_range,
            upside_pct=upside_pct,
            why_now=verdict.get("why_now"),
            sources_used="lead_analyst",
            model_version=LEAD_ANALYST_MODEL_VERSION,
            insight=verdict.get("explanation_short"),
            sanitize_pg_text=_sanitize_text,
            sanitize_obj=_json_safe,
            json_safe=_json_safe,
            safe_float=_safe_float,
            valuation_rank=verdict.get("valuation_rank"),
        )

        # Verify the write landed
        from ..db import get_engine as _get_engine
        _eng = _get_engine()
        with _eng.connect() as _vc:
            from sqlalchemy import text as _text
            _row = _vc.execute(_text(
                "SELECT id FROM analyst_research "
                "WHERE symbol = :sym AND run_ts = :ts LIMIT 1"
            ), {"sym": symbol, "ts": run_ts}).fetchone()
            if _row is None:
                log.warning("persist_verdict(%s): write_research returned but row not found!", symbol)
                return False

        # Mark freshness so batch runner / net-new detector skips this symbol
        try:
            from .symbol_priority import mark_refreshed
            mark_refreshed(symbol, "lead_analyst", region=region)
        except Exception as _fr_e:
            log.warning("persist_verdict(%s): mark_refreshed failed: %s", symbol, _fr_e)

        return True
    except Exception as e:
        log.warning("persist_verdict(%s) failed: %s", symbol, e)
        return False
