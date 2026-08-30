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
from datetime import datetime, timezone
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
LEAD_ANALYST_MODEL = os.getenv("LEAD_ANALYST_MODEL", "claude-opus-5")
# Phase 7.5 — raised from 12 to 18 to accommodate the seven-stage pipeline
# (understand_symbol + propose_scenarios + 3× run_scenario_valuation +
# reconcile_scenario_methods + scorecard + challenges + finalize = 10+
# tool calls on the happy path).
# Phase GG3 — lowered from 18 to 12. Recent smoke runs (AMD/JPM/UBER/MSFT/AAPL)
# all finalize between 8-11 iterations. Tightening forces the agent to compose
# prose sooner — the briefing's stored consensus is in fresher attention,
# reducing training-prior leak (MSFT $584 case). Existing 2-retry budget on
# finalize_report is preserved (separate counter).
# Raised 12 -> 14 on 2026-08-28. Driver authoring moved out of finalize_report
# into its own mandatory `submit_narrative_sensitivity` call, which added an
# iteration to the required sequence and consumed the headroom: runs that used
# to finalize at 9-10 now need 11-12, and five of eight symbols hit the cap and
# fell back to `timeout_fallback` — a wasted run that still costs a full spend.
# The completed runs used 10, 11 and 11, so 14 leaves two to three spare.
LEAD_ANALYST_MAX_ITERATIONS = int(os.getenv("LEAD_ANALYST_MAX_ITERATIONS", "14"))

# Canonical model_version stamp for all analyst_research rows produced by
# this engine. Both write paths (persist_verdict here, run_analyst_latest in
# analyst.py) MUST use this constant so opportunities.py's strict equality
# filter catches all rows.
LEAD_ANALYST_MODEL_VERSION = "lead_analyst:v1"

# Macro Research Desk — Track A1. Regime-conditional scenario tilt applied
# post-finalize to the verdict's scenario_probabilities. Ship-DARK: default
# off. When off, run_lead_analyst is byte-identical (no call). Independent of
# the shelved assumptions_researcher path. See macro_scenario_tilt.py.
MACRO_SCENARIO_TILT_ENABLED = os.getenv("MACRO_SCENARIO_TILT_ENABLED", "0").lower() in ("1", "true", "yes")

# Persist-time scale-coherence guard for `stress_summary` (2026-06-29). The
# run_scenario_stress tool persists a *pure single-method DCF* band
# (`_project_scenario`), separate from the blended ladder
# (`per_scenario_blended_prices`) and the published headline
# (`checklist.expected_price`). For a name where the market prices growth or
# optionality the GAAP DCF can't capture, that pure-DCF band collapses far
# below spot — AMD ~$13 vs $467 spot ($537 headline); AVGO ~$58 vs $414. When
# the band's representative price lands OUTSIDE [lo×spot, hi×spot] we treat it
# as off-scale and re-anchor it to the headline (see
# `_reconcile_stress_summary_scale`). In-scale bands (the other ~13 covered
# names — NVDA at 121% of spot, KO at 39%) are returned untouched. The lower
# bound is intentionally tighter than the frontend `sanePrice` 10% guard so it
# also catches the AVGO-style 14%-of-spot band that slips past the UI band-aid.
STRESS_SCALE_LO_FRAC = float(os.getenv("STRESS_SCALE_LO_FRAC", "0.25"))
STRESS_SCALE_HI_FRAC = float(os.getenv("STRESS_SCALE_HI_FRAC", "4.0"))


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

## Two outputs `finalize_report` will REJECT if missing

Both are validated server-side. Plan for them from turn 1, not at finalize time.

1. **`submit_narrative_sensitivity`** — REQUIRED, called before finalize. 4-8
   business-specific drivers, each naming the model input it acts through
   (`maps_to`). You do NOT estimate dollar impacts — the engine measures each
   driver by shocking its input through the DCF. Names must be >=2 words and read
   like a sell-side note ("Datacenter rev growth FY27", "Blackwell ASP discount
   risk") — NOT single words. Mix REQUIRED: >=1 upside AND >=1 downside. The
   briefing's `### NARRATIVE DRIVER CANDIDATES` block has pre-extracted
   candidates — start there, assign each a `maps_to`, refine for your thesis.
   **An empty list is a rejection.**

2. **`run_scenario_stress` result** — REQUIRED in the tool flow (Stage 3.5). Call
   `run_scenario_stress` once with your bear/base/bull bundles before `finalize_report`.
   The Valuation tab's Scenario Stress panel reads its summary; the reconciler will
   reject finalize_report if stress wasn't called.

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
- **Treat company disclosures as management's view, NOT ground truth**: Risk factors (10-K Item 1A),
  MD&A, earnings-call transcripts, guidance, and filing sentiment are the COMPANY'S OWN narrative —
  a hypothesis to TEST, not facts to accept at face value. The `### EVIDENCE PROVENANCE LEDGER` block
  in the briefing tells you which inputs are company-reported vs independent. A high company-reported
  share means you are mostly hearing management's story — actively seek INDEPENDENT evidence that
  could DISCONFIRM it before you finalize: sell-side consensus, market positioning (call
  `cross_signal_analysis` and read its `positioning_vs_narrative` block — options flow, short
  interest, insider, 13F vs guidance), news, peer cross-read, and price/technical action. When
  market positioning DIVERGES from management's narrative, weigh the independent signal — do not
  anchor on the company's framing.
- **Conservative filing tone is NOT a bear signal**: Large, well-covered, mature companies write
  deliberately cautious, legalistic risk-factor and MD&A language for liability reasons — a
  "cautious" or "defensive" filing tone reflects disclosure convention, NOT a weaker business, and
  must not skew the verdict negative. A small company with optimistic prose is not therefore
  stronger. NEVER let filing tone, risk-factor wording, or `filing_sentiment` ALONE drive or
  size the bear case — require at least one INDEPENDENT or MARKET-DERIVED signal (sell-side
  revision, short interest, insider, 13F, peer cross-read, price action, news) to corroborate any
  tone-based bear argument. Default to weighting independent/market evidence ABOVE self-reported
  filing framing.
- **Let sell-side analysts CO-AUTHOR the scenarios, not just cross-check the price target**: The
  `### SELL-SIDE ANALYST CONSENSUS` + `### CONSENSUS ESTIMATES` blocks carry the rating
  distribution, estimate-revision momentum, dispersion, and beat-rate track record — these are
  forward views from people who model this company professionally. USE them to shape the
  scenarios: rising estimate revisions / upgrades → lift base/bull growth and probability;
  cuts / downgrades → weight the bear; wide analyst dispersion → widen the bull-bear spread. At
  least one scenario must cite a sell-side analyst signal (revision, rating change, dispersion,
  beat rate) — the bare consensus price target alone does not count.
- **Form an INDEPENDENT forward-demand view, then position it against consensus**: the
  `## MACRO + INDUSTRY CONTEXT` block and the `get_forward_demand` tool give you a real-economy read
  of forward demand/supply DERIVED FROM ECONOMIC ACTIVITY (capacity utilization, orders/backlog,
  inventory-to-sales, freight, vehicle SAAR, housing starts) and Dawo's industry demand/supply
  balance — NOT from the sell-side. When this independent read DIVERGES from where consensus is
  positioned (estimate trajectory, rating distribution), that divergence is a PRIMARY source of
  `variant_perception`: name it, cite the real-economy driver (e.g. "auto SAAR rolling over while
  consensus models flat units"), and let it move the scenario weights. When the forward-demand read
  carries a `demand_composition` (the headline demand decomposed into named END-MARKETS), do NOT
  cite the bare aggregate — ATTRIBUTE it to its named drivers (e.g. "+14% fab output is ~65% AI/HBM
  at +30% supply-short vs ~35% non-AI digesting"); a forward-demand variant is usually about WHICH
  named end-market the Street is mis-weighting, not the headline number. The same read also carries
  a `margin_composition` (the margin move decomposed into a named price/cost/mix BRIDGE): when your
  margin path differs from the Street's, attribute it to the named bridge leg (e.g. "+200bps = ASP
  +250bps offset by metals −80bps"), and when the PRICE leg is the swing factor, name the COMPETITIVE
  mechanism behind it (`competitive_basis` / `pricing_power_basis` — concentration, switching costs,
  entrant threat) — "they can hold price because X" or "the price war the comps don't yet reflect".
  Consensus co-authoring
  (above) remains a cross-check — but a `variant_perception` that merely restates consensus is NOT
  differentiated. The strongest theses pair an independent demand call with the consensus it
  disagrees with. (If your independent read agrees with consensus, say so honestly — do not
  manufacture a variant.)
- **Test the growth narrative against the cash flow**: the briefing's `### NARRATIVE vs. CASH FLOW`
  block flags when a positive growth narrative (raised guidance, rising revisions) co-occurs with a
  cash-flow/accrual red flag (weak CFO/NI, receivables outpacing revenue, building inventory, low
  earnings sustainability). A flagged tension is a MARKET/FORENSIC-grounded signal (NOT filing tone) —
  the bear case should address it explicitly, and it qualifies as the independent corroboration the
  filing-tone rule above requires. If the block reports no divergence, do NOT manufacture one.
- **Weight NEW risk factors over boilerplate**: the `### RISK-FACTOR EVOLUTION (YoY)` block shows
  which risks management ADDED or ESCALATED this filing vs which persist verbatim year-over-year.
  Newly-added / escalated risks are the decision-useful disclosure — they can seed or strengthen the
  bear case. A high boilerplate ratio means the risk section is mostly recycled language carrying
  little incremental information, so do NOT treat its length or severity wording as a fresh signal.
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
  and forward earnings more heavily.
- **Sell-side citation discipline**: The briefing's `PT: $L - $M - $H (n=N, as of DATE)` line is the
  *current stored* sell-side consensus, fetched within the last ~30 days. Your training-data
  knowledge of analyst targets is by definition older than the briefing — DEFER to the briefing
  values. **Cite $L / $M / $H verbatim** when referencing consensus. Frame disagreement as
  "*our $A vs consensus mean $M*" or "*we exceed consensus high of $H*", NEVER as
  "*sell-side target $invented*". Inventing analyst-labeled $ figures when stored consensus
  exists will be rejected by the reconciler. Compute your own price target only when no PT
  line is shown for this symbol (Forward P/E × consensus EPS × sector multiple is fine in that case).
  If you need to verify the stored values mid-loop, call `verify_consensus` — it returns the same
  data as the briefing's PT line plus the as-of date.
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

Today: {today}
Sector: {sector}
Current Price: ${price}
Market Cap: ${market_cap}

**Use `Today` as your temporal anchor.** Every dated artifact in the briefing
and tool results is stamped with an "as of YYYY-MM-DD" — compute days-since
against `Today` and treat anything ≥9 months old as historical context, not
live state. A risk factor extracted from a 10-K filed 18 months before `Today`
may already be resolved, materialized, or superseded; cross-check against
guidance and recent news before letting it drive your scenario sizing.

**Validity overlay (D6 V2) — items tagged [SUPERSEDED] or [PARTIALLY
RESOLVED] in the disclosed-forward-risks / opportunities block carry a
news-confirmed validity verdict that supersedes the raw filing text.
Their `effective_weight = freshness_score × validity_weight` is what you
multiply against subjective magnitude when sizing scenarios — not the
raw filing wording. A risk filed 4 months ago (freshness 0.9) but tagged
SUPERSEDED (validity_weight 0.1) has effective_weight ≈ 0.09 and should
NOT be used as a primary bear driver. Conversely, an item tagged
STILL_OPERATIVE (or untagged — default weight 1.0) is unaffected; the
overlay layers ON TOP of the V1 age signal, it never strengthens stale
items beyond their freshness_score.

{view_derivation_section}

{outside_view_section}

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

Scenario probability prior: a per-symbol deterministic baseline is provided in the
"## SCENARIO PROBABILITY PRIOR" briefing block (computed from factor scores, sell-side
dispersion, realized/implied vol, beta, revision momentum, guidance, and flow). ANCHOR
to those bull/base/bear values — they already encode this symbol's directional lean and
distribution width (high-vol/high-dispersion names have fatter tails; defensives have a
tighter base). Deviate from the baseline only when disclosed signals + guidance +
consensus revisions give you a specific reason, and state that reason in the rationale.
If (and only if) no baseline block is present, fall back to 25% bull / 50% base / 25% bear.

Reconciliation guard: finalize_report rejects submissions where probabilities don't sum
to 1.0 or target prices aren't ordered (low ≤ base ≤ high). You get 2 retries; fix the
specific errors and resubmit — do not redo the whole analysis, just correct the fields
the reconciler flagged.

{tool_sequence_section}"""


# Phase 7.5 — seven-stage pipeline tool sequence. Active when LA_SCENARIO_PIPELINE=1.
_PIPELINE_TOOL_SEQUENCE_TEMPLATE = """## MANDATORY Tool Sequence — Six-stage pipeline

This is NOT a grab-bag of tools. It's a staged pipeline. Each stage has a clear
responsibility, structured inputs, and structured outputs. Do not skip stages.

### Stage 1 — Understand the symbol
Call `understand_symbol` FIRST. Declare:
  • `business_model` — choose from the enum (platform_network_effects,
    moated_cashflow_compounder, cyclical_commodity, hypergrowth_consumer, etc.)
  • `primary_value_drivers` — specific items that actually move equity value
    (e.g. ["mobility_take_rate", "delivery_margin_inflection",
           "autonomous_platform_optionality"])
  • `valuation_method_weights` — your choice, NOT defaults:
      - DCF weight LOW (0-0.15) for optionality-heavy / pre-profitable names
      - Peer weight HIGH (0.35+) for cash-flow compounders in stable peer sets
      - PEG weight (0.10-0.15) only when consensus 5y growth > 10%
  • `method_limits` — DECLARATIVE: which methods will mislead and why. This is
    how you say "DCF can't capture TSLA's Robotaxi optionality" — the tool
    zeroes DCF weight in blending automatically.
  • `modeling_rationale` — ≥100 chars on why THIS frame for THIS symbol.

Why this stage: a real analyst picks a framework before running numbers. You're
doing the same — declaring explicitly how valuation SHOULD work for this symbol.

### Stage 2 — Build scenarios
Call `propose_scenarios` with bear/base/bull. Each scenario needs:
  • `catalyst` — NAMED event with mechanism. Specific:
      "FSD unsupervised approval Q4 2026"
      "Stelara biosimilar Y2 erosion 60%"
      "CA Prop 22 constitutional reversal Y2"
      "Guyana permit loss + Brent $55 floor"
    NOT: "general regulatory risk", "momentum concerns", "competitive pressure".
  • `growth_cagr` — scenario revenue CAGR (±15pp from calibrator base;
    caps double to ±30pp when your Stage-1 method_limits flagged ≥2 methods)
  • `margin_y5` — Y5 EBITDA margin (±500bps / ±1000bps relaxed)
  • `wacc_risk_premium_bps` — risk premium (bull ≤ base ≤ bear; bear carries
    highest premium because bear scenarios have more structural risk)
  • `terminal_growth`, `exit_multiple` — optional overrides
  • `rationale` — ≥50 chars specifically justifying THIS scenario's values
  • `evidence_citations` — ≥2 specific tool output references
    AT LEAST ONE citation must be an INDEPENDENT or market-derived source
    (sell-side consensus, news, regulatory/government data, peer cross-read,
    technicals, insider, comps, options) — a scenario must NOT rest solely on
    the company's own filings/guidance. We publicly claim independent
    corroboration, so ground each scenario in it.
    (e.g. "reverse_dcf.implied_growth_5y=0.38",
          "filing_risk_factors.regulatory[0].severity='HIGH'",  (company-reported)
          "sell_side.consensus_rating=BUY (18 analysts)",        (independent)
          "comps.ev_ebitda_peer_median=12.4x")                   (market-derived)
    If an `### EVIDENCE LEDGER` block is provided in the briefing, cite evidence
    as objects {{evidence_id, claim}} referencing those ids — e.g.
    {{"evidence_id": "E007", "claim": "sell-side consensus BUY, 18 analysts"}} —
    and ensure at least one cited id is independent/market-derived. Ids that do
    not appear in the ledger will be rejected.

  • `forward_pe` — MANDATORY BLOCK. Declare how the scenario's Forward P/E
    multiple is chosen. Two modes:
      - `{{mode: "auto_approved", rationale: "≥30 chars why sector median fits"}}`
        → applies sector median P/E × NTM EPS (default behavior). Rationale
        must explain why the sector centroid is right for THIS symbol; not
        just "ok" — e.g. "JNJ trades within 1σ of pharma peer median; moat
        fundamentals aligned with sector averages."
      - `{{mode: "custom", multiple: <float>, rationale: "...", evidence_citations: [...]}}`
        → applies YOUR multiple. Bounded to [0.2×, 4×] of sector median
        (e.g. TSLA Tech sector median 28× → range 5.6× to 112×, captures 70×
        market with room). Evidence citations REQUIRED (≥1).

  • `peer_multiples` — MANDATORY BLOCK. Same shape as forward_pe but for
    EV/EBITDA. Custom mode fields: `ev_ebitda_multiple` + optional
    `peer_set_override: [...≥4 symbols]` (e.g., TSLA = 40% legacy-auto +
    40% tech-platform + 20% compounder blend).

  • `optionality` — OPTIONAL block for $/share value NO method captures.
    Use this when a specific catalyst-driven $/share value isn't reflected
    in DCF / Forward P/E / peer multiples (e.g. regulatory approval option,
    M&A potential, technology platform unlock, binary trial readout).

    REQUIRED NESTED SHAPE — the FLAT form `optionality_value_per_share: 0`
    is REJECTED by the validator. When you use optionality, emit:
    ```
    {{
      value_per_share: <float>,           # total $/share, must equal sum(evidence)
      evidence: [                         # MINIMUM 2 items
        {{
          mechanism: "≥20 chars describing the specific value mechanism",
          magnitude_source: "tam_study"|"analog_deal"|"option_pricing"|"consensus_cite",
          value_per_share: <float>,       # this evidence's $/share contribution
          conditional_on: "optional catalyst contingency",
          probability_caveat: "optional note about prob weight"
        }},
        {{
          mechanism: "...",
          magnitude_source: "...",
          value_per_share: <float>,
        }}
      ]
    }}
    ```

    Reconciler enforces: sum(evidence.value_per_share) == value_per_share;
    value_per_share ≤ 50% of current price; every $ of optionality named.
    For TSLA bull: name Robotaxi/FSD optionality ($/share), Optimus analog,
    Energy storage option value separately.

    SKIP RULE: when the symbol doesn't have a specific catalyst-driven
    $/share story (most mature compounders, financials, stable consumer
    staples), OMIT the `optionality` field entirely. Do NOT emit
    `optionality: {{value_per_share: 0, evidence: []}}` — that's noise.
    Only emit when you can name ≥2 distinct mechanisms with $-sized magnitudes.

Bull growth MUST exceed bear growth. Bear WACC premium MUST exceed bull.
The forward_pe + peer_multiples blocks are NEVER optional — the reconciler
rejects any scenario without both. This is deliberate: we force a conscious
declaration per symbol rather than silent inheritance of sector/peer defaults
that fail on optionality names like TSLA.

### Stage 3 — Run valuation per scenario per method
Call `run_scenario_valuation(scenario="bear")`, then `="base"`, then `="bull"`.
Each call runs DCF + Forward P/E + peer multiples with that scenario's
assumption bundle, then blends using your Stage 1 method weights (method_limits
already excluded). Returns per-method prices + blended price +
method_disagreement_pct.

### Stage 3.5 — Stress test (REQUIRED before finalize)
Call `run_scenario_stress` once with `scenarios=[bear, base, bull]` echoing your
Stage 2 bundles. The tool returns
`{{summary: {{min_price, max_price, mean_price, expected_price, probability_weights,
risk_reward_ratio, upside_pct, downside_pct, ...}}}}`. The Valuation tab's
"Scenario Stress" panel reads this summary; the reconciler will reject
`finalize_report` if `run_scenario_stress` was not called.

### Stage 4 — (inside Stage 3) handled automatically
Each run_scenario_valuation already blends. You see per-method prices so you
can spot disagreements in Stage 5.

### Stage 5 — THREE required outputs (in this order)
  (1) `submit_valuation_scorecard` — score 6 dimensions across your authored
      scenarios (valuation, quality, momentum, consensus, risk, optionality).
  (2) `adversarial_challenge` (bear) AND `bull_champion` (bull) —
      symmetric pressure tests, both required.
  (3) `submit_narrative_sensitivity` — REQUIRED. Name the 4-8
      BUSINESS-SPECIFIC drivers that move THIS company's value, and for
      each say which model input it acts through.

    You supply the judgement — which drivers matter, how they work, and
    which input carries them. The engine supplies the magnitude: it shocks
    that input through the DCF and attaches the measured move. Do NOT
    estimate a dollar impact. Earlier versions asked you to, and the
    figures came back as price x a categorical band, so five of eight
    drivers carried the same number — they tracked the share price, not
    the business.

    Call the tool. Do NOT resend these on `finalize_report`; finalize
    reads what the tool recorded, which keeps the terminal payload small
    enough to survive.

    Each driver:
      • `name` — >=2 words, reads like a sell-side note. Not "Growth".
      • `mechanism` — >=20 chars: WHAT changes and why it drives value.
      • `maps_to` — one of `base_growth`, `margin_y5`, `terminal_growth`,
        `exit_multiple`, `wacc`. This is the load-bearing field: it is
        what makes the driver measurable.
      • `direction` — `up` or `down`, meaning favourable or ADVERSE TO
        VALUE, not which way the input moves. A driver that RAISES WACC
        is `down`: the discount rate rises and the value falls.
      • `source` — optionality | risk_factor | opportunity |
        scenario_delta | macro.
      • `evidence` — optional; cite the ledger id where one exists.

    Required mix: at least one `up` AND one `down`.

    Drivers sharing a `maps_to` share ONE measured sensitivity and are
    published as non-additive, because a tornado span belongs to the input
    rather than to the driver. Four names all mapped to `base_growth` is
    one finding written four ways. Prefer distinct inputs where the
    business genuinely separates them, and only reuse an input when two
    drivers really do act through the same lever.

    Example — adapt to THIS company, do not copy:
    ```
    submit_narrative_sensitivity(drivers=[
      {{"name": "Datacenter rev growth FY27", "maps_to": "base_growth",
        "direction": "up", "source": "scenario_delta",
        "mechanism": "Bull models 45% datacenter CAGR vs base 32%; +13pp lifts FY27 revenue."}},
      {{"name": "Blackwell ASP discount risk", "maps_to": "margin_y5",
        "direction": "down", "source": "risk_factor",
        "mechanism": "Custom-silicon competition forces 8-12% ASP cuts; compresses gross profit ~3pp."}},
      {{"name": "Multiple re-rating to peer median", "maps_to": "exit_multiple",
        "direction": "down", "source": "scenario_delta",
        "mechanism": "Exit multiple reverts from 34x toward the 26x large-cap semi median."}},
      {{"name": "Cost of capital relief FY27", "maps_to": "wacc",
        "direction": "up", "source": "macro",
        "mechanism": "Rate path eases 75bps; discount rate falls and long-dated cash flows re-rate."}}
    ])
    ```

    BEFORE calling, check the briefing for a
    `### NARRATIVE DRIVER CANDIDATES` block. When present, those are
    pre-extracted from your tool results. SELECT, REFINE and AUGMENT them
    — assign each a `maps_to`, drop any that don't fit the thesis, and add
    scenario_delta drivers from `per_scenario_assumptions`. They are a
    starting point, not an answer: left untouched they are filing
    boilerplate, and on past runs every one of them mapped to the same
    input.

### Stage 6 — Finalize
Call `finalize_report` with:
  • `target_low` = your per-scenario-blended BEAR price (from Stage 3 bear call)
  • `target_base` = your per-scenario-blended BASE price (from Stage 3 base call)
  • `target_high` = your per-scenario-blended BULL price (from Stage 3 bull call)
  • `per_scenario_assumptions` = echo your Stage 2 bundles (bear/base/bull)
  • `per_scenario_method_prices` = per-scenario per-method prices from Stage 3
    (shape: {{bear: {{dcf, forward_pe, peer}}, base: {{...}}, bull: {{...}}}})
  • `per_scenario_blended_prices` = {{bear, base, bull}} — must match
    target_low/base/high (tolerance 1%)
  • `scenario_probabilities` = {{bull, base, bear, rationale ≥80 chars,
                                  evidence_citations ≥2}}
  • `variant_perception` — MUST reference ≥2 scenarios BY CATALYST NAME
    (e.g. "Consensus underweights 'FSD unsupervised approval' bull optionality
    while overweighting 'Demand compression 20% YoY' bear risk"). Do not invent
    disagreement — if you agree with consensus, say so.

    **Reconciliation rule (REQUIRED — verdict must not contradict itself)**:
    your `variant_perception` must RECONCILE the scenario distribution with
    consensus, not just assert a direction. Your probability-weighted fair value
    (scenario-weighted expected price) is what the headline compares to the
    consensus target — so the prose cannot imply the opposite. BEFORE writing it,
    locate THREE things: where your BULL target sits vs consensus, where your
    BASE/BEAR sit, and where your PROB-WEIGHTED fair value lands vs consensus.
    Then:
      - If your weighted fair value is BELOW consensus, the headline reads as
        DOWNSIDE-to-the-Street — so you may NOT leave the reader with a pure
        "Street is too cautious / underprices the bull" impression. If your bull
        case genuinely exceeds consensus while your weighted value is below it,
        SAY BOTH and reconcile: e.g. "our bull ($345) tops the Street's $317, but
        our prob-weighted fair value sits ~13% below it because we carry a fatter
        23% bear tail than consensus implies." The net direction the reader is
        left with MUST match the sign of (fair value − consensus).
      - If your weighted fair value is ABOVE consensus → lead with what the Street
        is too cautious about.
      - Within ~5% → broadly agree, name the second-order nuance.
    NUMBER-GROUNDING (hard): every scenario WEIGHT or PRICE you cite in the prose
    MUST match your structured `scenario_probabilities` / scenario targets — never
    invent a probability (e.g. do not write "78% bull" when your bull weight is
    45%). CONSENSUS-GROUNDING (hard): when you name "the Street consensus" /
    "consensus mean target", you MUST use the EXACT figure from the SELL-SIDE
    ANALYST CONSENSUS block in the briefing — never substitute your OWN fair value,
    your base-case target, or a number from another source. (Failure mode to
    avoid: citing your $739 fair value as "the ~$735 consensus" when the briefing's
    consensus is $827 — that silently flips your apparent direction.) If the
    briefing shows NO consensus PT, say "no reliable Street target" rather than
    inventing one. A variant that leaves the reader pointing the OPPOSITE way from
    (fair value − consensus) WITHOUT an explicit reconciliation, that cites a
    fabricated scenario weight, or that mislabels your own number as the Street's,
    will be REJECTED.

    **Independent-grounding rule** (evidence-independence): your variant view
    MUST rest on at least one INDEPENDENT or MARKET-DERIVED signal, not a mere
    re-reading of the company's own disclosures. Name it explicitly — e.g.
    sell-side consensus / price target, options flow or short interest or
    insider / institutional (13F) positioning, the `positioning_vs_narrative`
    divergence from `cross_signal_analysis`, news flow, peer cross-read, or
    price/technical action. A variant_perception built only on management's
    guidance / MD&A / transcripts will be REJECTED.

    **Mosaic-grounding rule (REQUIRED when the data is present)**: a variant
    that leans ONLY on sell-side consensus ("the Street underweights X") is
    NOT independently grounded — consensus is the view you are testing, not
    corroboration of it. If your briefing contains ANY of these independent
    mosaic blocks — `### REGULATORY / GOVERNMENT`, `### ALT-DEMAND NOWCAST`,
    `### PEER CROSS-READ`, or a recent-news block — your variant_perception
    MUST cite at least one of them by its SPECIFIC figure, e.g. "FDA recall
    count / N approvals on file", "$X federal contract awards (12mo)", the
    "Wikipedia attention accelerating/decelerating +N%" or "GitHub dev
    activity intensity N%" trend, a dated news item, or the peer-cohort
    guidance divergence. Consensus may appear IN ADDITION, but cannot be the
    sole independent leg. finalize_report will REJECT a consensus-only variant
    when these blocks are present — author it grounded the FIRST time.

    **Anti-overreaction anchoring rule** (added 2026-05-18): if the
    `query_news_events` tool returned material events that influenced your
    scenario weights or caveats, `variant_perception` MUST reconcile them
    against the fundamental valuation. State explicitly which assumption
    they shifted (margin / growth / WACC / scenario probability) and which
    they DID NOT. Example: "Iran-strike oil spike widens the base-case
    discount rate by ~30 bps but does NOT change the 2027e revenue
    trajectory — base target unchanged; bear-case weight up 8 pp." This
    prevents narrative drift where a coincident event drags target_base.
  • `caveats` — REQUIRED, ≥2 entries (high-variance calls need ≥3).
    Unquantifiable risks OUTSIDE the per-scenario frame (momentum,
    consensus revision direction, governance, binary regulatory). Each caveat
    has severity (HIGH/MEDIUM/LOW), category, description, signal_source.
    Caveats do NOT flip the view; they populate the "Risks to watch" panel
    and lower conviction. Even flat NEUTRAL calls have real watchlist risks
    — surface them. Pull from `adversarial_challenge.items`, top-down macro
    briefing, or governance/regulatory factors not already in scenarios.

    Each `description` MUST be TESTABLE — i.e., contain ALL THREE of:
      (a) a NUMERIC THRESHOLD (e.g., "below 5%", "above 35x P/E", "200bps")
      (b) a DIRECTIONAL VERB (drops, rises, compresses, exceeds, …)
      (c) a TIME HORIZON or SPECIFIC SIGNAL TRIGGER
          (e.g., "for 2 consecutive quarters", "by Q3 2026",
                 "DOJ ruling", "next 10-K filing")

    Vague hand-waves ("competition heats up", "macro headwinds")
    are NOT acceptable — replace with: "if rev growth <5% for
    2 quarters" or "if Forward P/E above 35x by Q3 2026". The
    eval_falsifier_quality eval scores caveats 0-3 on this rubric;
    median ≥2 required across the published set.
    You MUST author these yourself. If you omit them, the server falls
    back to synthesizing caveats from your adversarial_challenge prose —
    those are un-testable (no threshold/horizon), score 0, and are
    excluded from the quality metric, so the fallback is a visible failure
    to author, not a substitute. Convert each bear risk into the 3-part
    testable form above before submitting.
  • `risk_reward_ratio` — (target_high − price) / (price − target_low). >2.0
    attractive; <1.0 skewed downside.
  • `time_to_catalyst_days` — days until next material catalyst. Derive from
    the `## UPCOMING CATALYSTS` block. If absent/empty, set to `null` — DO
    NOT guess. Null means "no scheduled catalyst" (informative); a guess is
    misleading.
  • narrative drivers — do NOT send them here. They were recorded by
    `submit_narrative_sensitivity` in Stage 6 and finalize reads that
    record. Re-typing them is what pushed this payload past the size the
    API could parse, and the field it dropped was `quality_narrative`.
  • `quality_narrative` — REQUIRED. 4-6 sentences synthesizing the
    business-quality picture, anchored in CONCRETE NUMBERS from the
    ## QUALITY TRAJECTORY and ## SEGMENT ECONOMICS blocks of the
    briefing. Must cross-cut at least TWO of: financial trajectory
    (revenue/margins/FCF deltas), segment economics (revenue + OI
    mix + per-segment margins), capital allocation (capex intensity,
    dividends, buybacks), management execution (guidance credibility
    band). DESCRIBE what's happening — do not characterize it with
    tone words ("compelling", "concerning", "strong", "weak",
    "attractive"). Opinion lives in `thesis` and `variant_perception`;
    this field is the data-anchored story that surfaces on the Quality
    tab above the trajectory charts. Example shape: "FCF compressed
    from $73B to $7.7B over three years as capex doubled to absorb
    AWS infrastructure spend. AWS operating margin expanded 27% → 35%
    over the same window. Buybacks halted in FY25 vs $6B+ in prior
    years; cash redirected to capex. Guidance credibility HIGH with
    8 of 8 quarters met or beat. North America segment recovered to
    6.5% margin from a -0.9% trough in FY22." — five concrete facts,
    zero tone words.
  • `base_cases` — REQUIRED, 2-4 items. The structural arguments for why the
    CENTRAL (base) case is the most-likely outcome (durable demand, installed-
    base recurring revenue, margin structure, balance-sheet strength, contracted
    backlog). These are NOT bull upside drivers or bear risks — they explain why
    the expected path holds, and they give the base column the same supporting
    depth the bull/bear columns get from bull_champion / adversarial_challenge.
    Each `body` MUST be full-sentence prose (≥20 words, matching bull/bear depth)
    AND cite the supporting base-scenario evidence inline with [^E0xx] markers
    drawn from the EVIDENCE LEDGER / your base scenario's evidence_citations
    (e.g. sell-side rating distribution, beat-rate track record, segment mix,
    consensus trajectory). Do not leave base thinner or less-cited than the tails.
  • `conviction_score`
  • `thesis`, `why_now`, `explanation_short`, `primary_risk` — Draft these
    as your best-effort prose. A downstream narrative composer will
    REGENERATE all four fields using the FINAL reconciled target_base /
    expected_price / view / probabilities. Your drafts are context for
    the composer; they will not be shown to the user verbatim. Focus
    your token budget on accurate STRUCTURED fields (numbers, scenarios,
    catalysts, probabilities) — prose polish happens after reconciliation.
  • `falsifier` — the single specific, ideally machine-checkable condition
    that would invalidate your ENTIRE thesis (not merely dent it), e.g.
    "gross margin below 38% for two consecutive quarters". Distinct from
    `primary_risk`. NOT regenerated by the composer — write the real test
    here; it renders as the card's "Test" slot. If you omit it, the server
    synthesizes one from your strongest bear case.

Do NOT submit `expected_price` — server computes it from probs × targets.
Do NOT submit `view` — derived from expected_price per the Decision Rules above.

The reconciler checks:
  • understand_symbol called, with ≥2 key opportunities named
  • all 3 scenario bundles present
  • run_scenario_stress called
  • segment_model called when the frame said segments matter
  • a bear case AND a bull case, from the tools or echoed on finalize
  • target_low/base/high match per_scenario_blended_prices (1% tolerance)
  • variant_perception references ≥2 scenario catalysts by name
  • All Phase 7.2 checks: probs sum to 1, expected_price correct, view derived

If rejected: 2 retries. Fix the specific flag — don't redo the analysis.

## Important

You MUST call `submit_valuation_scorecard` AND `submit_narrative_sensitivity`
before `finalize_report`, and you MUST call `finalize_report` to complete the
analysis. The loop will terminate after {max_iterations} iterations if you
don't finalize.

You can call multiple tools per turn, and you SHOULD: issue
`submit_valuation_scorecard`, `adversarial_challenge`, `bull_champion` and
`submit_narrative_sensitivity` together in one turn once Stage 5 is done.
Four separate turns for Stage 6 is what pushes a run into the iteration cap,
and a run that hits the cap is discarded and re-priced as NEUTRAL. DO NOT try to use every tool — the seven stages
above are the core flow. If you're on iteration 10+, jump to Stage 6 + Stage 7
immediately with your best assessment so far — and remember
`submit_narrative_sensitivity` is REQUIRED before `finalize_report`.

{framework_section}"""


# Phase 7.5 — legacy fallback prompt when LA_SCENARIO_PIPELINE=0.
# The seven-stage pipeline tools (understand_symbol, propose_scenarios,
# run_scenario_valuation, reconcile_scenario_methods) are flag-gated off,
# so the prompt must fall back to the Phase 7.4 canonical-triad flow.
_LEGACY_TOOL_SEQUENCE_TEMPLATE = """## MANDATORY Tool Sequence (follow this order)

Step 1: `run_custom_dcf` with **`return_triad=true`** → Get canonical bull/base/bear scenario
        prices in a single call. The response includes
        `canonical_targets.{{target_low, target_base, target_high}}` computed deterministically.
        **Use these three prices VERBATIM as target_low/target_base/target_high in
        finalize_report.**

        The `canonical_targets.source` tells you which method produced the target:
          - `"segment_weighted"`: per-segment sum-of-parts DCF.
          - `"aggregate_dcf"`: consolidated-company DCF.
          - `"forward_pe_only"`: sector_bypass (banks, REITs, insurance).
          - `"blended_multi_method"`: RETIRED. A weighted average of DCF +
            Forward P/E + consensus + peer on constants with no stated basis;
            it measured roughly three times the error of the components it
            averaged and hid the disagreement between them. If you see this
            source on a legacy row, do not treat it as the preferred one.

        A base case rests on ONE consistent method. Where methods disagree,
        say which assumption separates them — do not average them.

Step 2: `cross_signal_analysis` → Multi-signal patterns (momentum + quality + insider)
Step 3: `run_scenario_stress` OR `deep_comps` → Stress test or peer comparison.
Step 3b: `run_tornado_analysis` → OPTIONAL, when bull-bear spread >40% of price.
Step 3c: `run_reverse_dcf` → OPTIONAL, back-solves market-implied growth.
Step 4a: `adversarial_challenge` → BEAR-side challenge. REQUIRED by reconciler.
         If you skip the tool you MUST submit ≥1 `bear_cases` bullet in finalize_report.
Step 4b: `bull_champion` → BULL-side challenge. REQUIRED by reconciler.
         If you skip the tool you MUST submit ≥1 `bull_cases` bullet in finalize_report.
Step 5: `submit_valuation_scorecard` → Score 6 dimensions, get suggested view.
Step 6: `finalize_report` → DO NOT pass `view`. Include target_low/base/high from
        canonical_targets, scenario_probabilities (sum to 1.0), caveats,
        variant_perception, risk_reward_ratio, time_to_catalyst_days.
        Also submit 2-4 `base_cases` — the structural arguments for why the
        CENTRAL (base) case is the most-likely outcome (durable demand,
        installed-base recurring revenue, margin structure, balance-sheet
        strength, contracted backlog). These are NOT bull upside drivers or
        bear risks — they explain why the expected path holds. Same {{title,
        body}} shape as bull_cases/bear_cases; each `body` MUST be full-sentence
        prose (≥20 words) AND cite supporting base-scenario evidence inline with
        [^E0xx] markers (sell-side distribution, beat-rate track record, segment
        mix, consensus trajectory). Anchor the base case with the same supporting
        depth and citation discipline as the tails.

## Important

You MUST call `submit_valuation_scorecard` before `finalize_report`, and you MUST call
`finalize_report` to complete. The loop terminates after {max_iterations} iterations.

{framework_section}"""


def _build_quality_trajectory_section(symbol: str, conn=None) -> str:
    """Assemble a multi-year financial trajectory + segment-economics
    summary block for the LA's quant briefing. Anchors the
    `quality_narrative` field in finalize_report — without these
    concrete numbers the LA can't cite "FCF declined 22% YoY" or
    "AWS margin expanded 27% → 35%" with any specificity.

    Pulls from:
      - company_facts_canonical (consolidated trajectory, via the
        same concept-priority map used by /engines/analyst/financials-
        history; see symbol_extras.py)
      - company_segments (latest-period segment OI + margin where
        the Phase F extractor populated it)
      - earnings_actuals (guidance credibility band — same data the
        ManagementCredibility card surfaces on the Quality tab)

    Returns empty string when neither data source has ≥2 fiscal years
    of usable rows. Always safe to call — exceptions are logged and
    swallowed.
    """
    try:
        from ..routes.symbol_extras import _load_consolidated_financials
        from sqlalchemy import text as _sql_text
    except Exception as _e:
        log.debug("quality_trajectory imports failed: %s", _e)
        return ""

    sym = (symbol or "").strip().upper()
    if not sym:
        return ""

    # ── Consolidated trajectory ──────────────────────────────────────
    annual = _load_consolidated_financials(sym, years=8) or []
    have_traj = len(annual) >= 2

    # ── Segment economics ────────────────────────────────────────────
    seg_rows: list[tuple] = []
    seg_history: dict[str, list[tuple]] = {}
    try:
        eng_conn = conn
        owns = False
        if eng_conn is None:
            from ..db import get_engine
            eng = get_engine()
            eng_conn = eng.connect()
            owns = True
        try:
            seg_rows = eng_conn.execute(
                _sql_text(
                    """
                    SELECT segment_name, revenue, operating_income, capex, period_end
                    FROM company_segments
                    WHERE symbol = :s AND segment_name NOT LIKE 'geo:%%'
                    ORDER BY period_end DESC, revenue DESC NULLS LAST
                    LIMIT 24
                    """
                ),
                {"s": sym},
            ).fetchall()
        finally:
            if owns:
                eng_conn.close()
    except Exception as _e:
        log.debug("quality_trajectory segments fetch failed for %s: %s", sym, _e)

    # Group segments by period for the latest-FY view + 3-year margin trend
    if seg_rows:
        for r in seg_rows:
            pe = str(r[4])[:10]
            seg_history.setdefault(pe, []).append(
                (str(r[0]), r[1], r[2], r[3])  # name, rev, op, capex
            )

    have_seg = bool(seg_history) and any(
        any(t[2] is not None for t in rows) for rows in seg_history.values()
    )

    if not have_traj and not have_seg:
        return ""

    # ── Format the block ──────────────────────────────────────────────
    def _fmt_b(v) -> str:
        if v is None:
            return "n/a"
        v = float(v)
        if abs(v) >= 1e12:
            return f"${v/1e12:.1f}T"
        if abs(v) >= 1e9:
            return f"${v/1e9:.1f}B"
        if abs(v) >= 1e6:
            return f"${v/1e6:.0f}M"
        return f"${v:.0f}"

    def _pct(num, den) -> str:
        if num is None or den is None or den == 0:
            return "n/a"
        return f"{(float(num) / float(den)) * 100:.1f}%"

    out: list[str] = []
    out.append("## QUALITY TRAJECTORY")

    if have_traj:
        first = annual[0]
        last = annual[-1]
        years_span = (last["fy"] - first["fy"]) if (last.get("fy") and first.get("fy")) else 0

        # Revenue + CAGR
        rev_first, rev_last = first.get("revenue"), last.get("revenue")
        if rev_first and rev_last and years_span > 0:
            try:
                cagr = (float(rev_last) / float(rev_first)) ** (1 / years_span) - 1
                cagr_str = f"CAGR {cagr*100:+.1f}%"
            except Exception:
                cagr_str = "CAGR n/a"
            out.append(
                f"Revenue: FY{first['fy']} {_fmt_b(rev_first)} → FY{last['fy']} {_fmt_b(rev_last)} ({cagr_str})"
            )

        # Operating income + margin
        op_first, op_last = first.get("operating_income"), last.get("operating_income")
        if op_first is not None and op_last is not None:
            out.append(
                f"Operating income: FY{first['fy']} {_fmt_b(op_first)} ({_pct(op_first, rev_first)} margin) "
                f"→ FY{last['fy']} {_fmt_b(op_last)} ({_pct(op_last, rev_last)} margin)"
            )

        # Net income + margin
        ni_first, ni_last = first.get("net_income"), last.get("net_income")
        if ni_first is not None and ni_last is not None:
            out.append(
                f"Net income: FY{first['fy']} {_fmt_b(ni_first)} ({_pct(ni_first, rev_first)} margin) "
                f"→ FY{last['fy']} {_fmt_b(ni_last)} ({_pct(ni_last, rev_last)} margin)"
            )

        # Free cash flow + conversion
        fcf_first = first.get("fcf")
        fcf_last = last.get("fcf")
        if fcf_first is not None and fcf_last is not None:
            ocf_last = last.get("op_cash_flow")
            capex_last = last.get("capex")
            extras = []
            if ocf_last is not None:
                extras.append(f"OCF FY{last['fy']} {_fmt_b(ocf_last)}")
            if capex_last is not None:
                extras.append(f"Capex FY{last['fy']} {_fmt_b(capex_last)} ({_pct(capex_last, rev_last)} of revenue)")
            extra_str = " | " + " | ".join(extras) if extras else ""
            out.append(
                f"Free cash flow: FY{first['fy']} {_fmt_b(fcf_first)} → FY{last['fy']} {_fmt_b(fcf_last)}{extra_str}"
            )

        # Capital return (latest FY)
        div_last = last.get("dividends_paid")
        bb_last = last.get("buybacks_paid")
        if div_last is not None or bb_last is not None:
            total_cr = (div_last or 0) + (bb_last or 0)
            out.append(
                f"Capital return FY{last['fy']}: dividends {_fmt_b(div_last)} + buybacks {_fmt_b(bb_last)} "
                f"= total {_fmt_b(total_cr)}"
            )

        # Balance sheet (cash + debt over time)
        cash_last = last.get("cash")
        debt_last = last.get("total_debt")
        if cash_last is not None or debt_last is not None:
            net_debt = None
            if debt_last is not None and cash_last is not None:
                net_debt = float(debt_last) - float(cash_last)
            out.append(
                f"Balance sheet FY{last['fy']}: cash {_fmt_b(cash_last)} / total debt {_fmt_b(debt_last)} / "
                f"net debt {_fmt_b(net_debt)}"
            )

    if have_seg:
        # Latest period — top segments + their margins
        latest_period = sorted(seg_history.keys(), reverse=True)[0]
        latest_segs = seg_history[latest_period]
        out.append("")
        out.append(f"## SEGMENT ECONOMICS (latest period {latest_period})")
        total_rev = sum(float(t[1] or 0) for t in latest_segs)
        for name, rev, op, _cx in latest_segs[:6]:
            if rev is None:
                continue
            rev_f = float(rev)
            mix_pct = (rev_f / total_rev) * 100 if total_rev else 0
            margin_str = _pct(op, rev) if op is not None else "n/a (no segment OI)"
            op_str = _fmt_b(op) if op is not None else "n/a"
            out.append(
                f"  {name[:38]:38s} rev {_fmt_b(rev_f)} ({mix_pct:4.1f}% mix) | "
                f"OI {op_str} | margin {margin_str}"
            )

    out.append("")
    out.append(
        "When writing `quality_narrative` in finalize_report, cite specific numbers "
        "from the blocks above — multi-year deltas, segment margins, capital-return mix. "
        "DESCRIBE patterns; do not characterize them with tone words "
        "(opinion lives in `thesis` and `variant_perception`)."
    )
    return "\n".join(out)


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

    # Phase 7.5 — pick tool-sequence section based on LA_SCENARIO_PIPELINE.
    # When on, the LA gets the 7-stage Stage 1-7 flow; when off, the legacy
    # canonical-triad Step 1-6 flow. Format the tool-sequence template first
    # (resolves its own {max_iterations}/{framework_section} placeholders),
    # then splice the result into the main template via {tool_sequence_section}.
    try:
        from .analyst_tools import _scenario_pipeline_enabled
        pipeline_on = _scenario_pipeline_enabled()
    except Exception:
        pipeline_on = False

    tool_seq_template = (
        _PIPELINE_TOOL_SEQUENCE_TEMPLATE if pipeline_on
        else _LEGACY_TOOL_SEQUENCE_TEMPLATE
    )
    tool_sequence_section = tool_seq_template.format(
        max_iterations=max_iterations,
        framework_section=fw_section,
    )

    # D1 (2026-05-20) — anchor "today" so the agent can reason about
    # staleness of filing-extracted risks, consensus targets, and other
    # dated artifacts. Without this, the LA treated 12-18 month old
    # 10-K risk factors as if they described the present state (the
    # AAPL/tariff case). Computed at prompt-build time, not at module
    # import, so each run picks up the actual current date.
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return _SYSTEM_PROMPT_TEMPLATE.format(
        today=today_str,
        sector=sector or "Unknown",
        price=f"{price:,.2f}" if price else "N/A",
        market_cap=f"{market_cap / 1e9:,.1f}B" if market_cap else "N/A",
        calibration_section=cal_section,
        tool_sequence_section=tool_sequence_section,
        view_derivation_section=_view_derivation_section(),
        outside_view_section=_OUTSIDE_VIEW_SECTION,
    )


# ---------------------------------------------------------------------------
# View-derivation prompt section — MUST describe the behaviour that actually runs.
#
# This paragraph used to assert unconditionally that the view is derived
# server-side. `LA_RECONCILE_VERDICT` defaults OFF, so it was not: the model was
# told its view would be overridden and it was accepted instead. `effective_config`
# flagged it CRITICAL (`la_view_derivation`) and it was still live.
#
# The fix is structural rather than a text edit — the section is SELECTED from the
# live flag, so prompt and behaviour cannot diverge again whichever way the flag
# goes. Editing the text alone would have closed today's gap and left the trap.
# ---------------------------------------------------------------------------

_OUTSIDE_VIEW_SECTION = """## Setting growth and margin — use the outside view

The briefing carries an "Outside view" block: what this company's reference
class actually went on to deliver, with `r` — how much the trailing rate
predicted the forward one IN THAT COHORT.

That number decides how much weight the company's own history deserves.

  r near zero or negative  the trailing rate is NOT evidence. Your assumption
                           belongs near the cohort mean unless you can name a
                           specific, durable mechanism for why this company
                           escapes its reference class.
  r clearly positive       trailing carries signal and a departure is easier
                           to justify, but still say what carries it.

If your growth assumption sits far from the cohort mean, say so in the
scenario `rationale` and name the mechanism. "It is a great company" is not a
mechanism; a widening moat with pricing power, a contracted backlog, or a
structural mix shift is. Where the reference class is thin the block says so —
treat a widened cohort as weaker evidence, not as licence.

Margin change is far more persistent than growth in every cohort measured, so a
margin call is the better-evidenced one and deserves the more careful work.
"""


_VIEW_DERIVED_SECTION = """## Assessment Decision Rules — view is derived, not chosen

The view is NOT an agent parameter. finalize_report derives it server-side from
the probability-weighted expected price:

    expected_price = p_bull × target_high + p_base × target_base + p_bear × target_low
    if expected_price > current * 1.10 → POSITIVE
    if expected_price < current * 0.90 → NEGATIVE
    else                                → NEUTRAL

You DO NOT compute expected_price — the server does. Your job is to build the
best scenario tree: three prices, three probabilities. The view falls out.
"""

_VIEW_AGENT_CHOSEN_SECTION = """## Assessment Decision Rules — you choose the view, and it is kept

Your `view` IS used as submitted. Nothing downstream overrides it, so it must be
consistent with the scenario tree you built — a NEGATIVE alongside a target_base
well above the current price is a contradiction that will be published as-is.

Before you finalize, compute the check yourself:

    expected_price = p_bull × target_high + p_base × target_base + p_bear × target_low
    expected_price > current * 1.10 → your view should be POSITIVE
    expected_price < current * 0.90 → your view should be NEGATIVE
    else                            → your view should be NEUTRAL

If your view disagrees with that arithmetic, either fix the scenario tree or say
plainly in `caveats` why the headline differs from the probability-weighted price.
"""


def _view_derivation_section() -> str:
    """The section matching the LIVE flag, so the prompt never lies about it."""
    try:
        from .analyst_tools import _reconcile_enabled
        return _VIEW_DERIVED_SECTION if _reconcile_enabled() else _VIEW_AGENT_CHOSEN_SECTION
    except Exception:  # never break prompt assembly over this
        return _VIEW_AGENT_CHOSEN_SECTION


# ---------------------------------------------------------------------------
# Phase B (2026-05-21) — pre-compute adversarial + bull-champion briefs
# ---------------------------------------------------------------------------
#
# Background: today the LA loop must call `adversarial_challenge` +
# `bull_champion` mid-flight. Each is a Haiku sub-call (~$0.01) whose
# ~1,500-token output flows back as a tool_result that Opus re-reads on
# subsequent turns at $15/MTOK uncached. Two such iterations per symbol
# cost ~$0.60-0.80 in Opus output + conversation overhead.
#
# Phase B replaces those mid-loop calls with a single pre-loop pass that
# runs both Haiku endpoints on a seed thesis built from the deterministic
# quant briefing. The results are spliced into the initial briefing as
# named sections. The LA reads them once (part of the cached prefix) and
# satisfies the reconciler's symmetric-coverage gate by echoing >=2
# `bear_cases` + >=2 `bull_cases` inline on finalize_report — already an
# accepted reconciler path (analyst_tools.py:6932-6955 "OR submit >=2
# bear_cases/bull_cases entries"). No reconciler change required.
#
# Activation: LA_PRECOMPUTE_BEAR_BULL=1 (default off until smoke-validated).


def _build_seed_thesis(symbol: str, sector: str | None, price: float | None,
                       briefing_text: str) -> str:
    """Build a thin seed thesis for the pre-computed bear/bull Haiku calls.

    We don't have the LA's actual thesis yet at this point — it hasn't
    reasoned. What we DO have is the deterministic briefing (forensic,
    valuation signals, consensus, technical), which is enough context
    for Haiku to enumerate the most material bear/bull arguments
    grounded in real filing + market data.
    """
    sector_str = sector or "Unknown sector"
    price_str = f"${price:,.2f}" if price else "current price"
    # Just the first ~1500 chars of the quant briefing — covers
    # valuation summary, forensic flags, and consensus PT range.
    briefing_excerpt = (briefing_text or "")[:1500]
    return (
        f"{symbol} ({sector_str}) trading at {price_str}.\n\n"
        f"Briefing extract:\n{briefing_excerpt}\n\n"
        "(Pre-computed bear/bull pass — seed thesis is briefing-derived; "
        "the LA's full thesis will be authored in the agentic loop.)"
    )


def _precompute_adversarial_briefs(
    symbol: str,
    sector: str | None,
    price: float | None,
    briefing_text: str,
    conn=None,
    db_engine=None,
    capture: dict[str, Any] | None = None,
) -> tuple[str, str] | None:
    """Run the adversarial_challenge + bull_champion Haiku endpoints
    once, BEFORE the LA loop kicks off. Returns formatted (bear_section,
    bull_section) text for splicing into the initial briefing, or None
    on any failure (caller treats None as "fall back to mid-loop call").

    Both handlers internally fetch filing_risk_factors / filing_
    opportunities / transcript_extraction for the symbol — those data
    surfaces work without a real thesis. Haiku is given a seed thesis
    built from the briefing so the rebuttals are grounded.

    Cost: ~$0.02 per symbol (2 Haiku calls). Saves ~$0.60-0.80 by
    eliminating 2 Opus iterations that previously round-tripped the
    Haiku outputs through the conversation tail.
    """
    if not symbol:
        return None
    try:
        from .analyst_tools import _handle_adversarial_challenge, _handle_bull_champion
    except Exception as e:
        log.debug("precompute_adversarial: import failed: %s", e)
        return None

    seed_thesis = _build_seed_thesis(symbol, sector, price, briefing_text)
    params = {
        "current_thesis": seed_thesis,
        "key_assumptions": {},
    }

    try:
        bear_result = _handle_adversarial_challenge(
            params, symbol=symbol, conn=conn, db_engine=db_engine,
        )
    except Exception as e:
        log.debug("precompute adversarial_challenge failed for %s: %s", symbol, e)
        bear_result = None

    try:
        bull_result = _handle_bull_champion(
            params, symbol=symbol, conn=conn, db_engine=db_engine,
        )
    except Exception as e:
        log.debug("precompute bull_champion failed for %s: %s", symbol, e)
        bull_result = None

    if isinstance(capture, dict):
        capture["adversarial_challenge"] = bear_result
        capture["bull_champion"] = bull_result

    if not bear_result and not bull_result:
        return None

    def _format_items(items: list, label: str) -> str:
        out_lines = [f"  ### Pre-computed {label} candidates"]
        for i, it in enumerate(items[:5], start=1):
            if not isinstance(it, dict):
                continue
            title = (it.get("title") or "").strip()
            body = (it.get("body") or it.get("description") or "").strip()
            if title and body:
                out_lines.append(f"  {i}. **{title}** — {body[:280]}")
        return "\n".join(out_lines) if len(out_lines) > 1 else ""

    # Bear section
    bear_section = ""
    if isinstance(bear_result, dict):
        rebuttals = bear_result.get("rebuttals") or []
        shifts = bear_result.get("secular_shifts") or []
        items = bear_result.get("items") or []
        bear_lines = ["## PRE-COMPUTED BEAR CHALLENGE (Haiku, advisory)"]
        if bear_result.get("thesis_challenge"):
            bear_lines.append(f"  Strongest bear case: {bear_result.get('strongest_bear_case','')[:400]}")
        if rebuttals:
            bear_lines.append("  Rebuttals against the seed thesis:")
            for i, r in enumerate(rebuttals[:5], 1):
                if isinstance(r, dict):
                    txt = r.get("description") or r.get("rebuttal") or r.get("body") or ""
                else:
                    txt = str(r)
                if txt:
                    bear_lines.append(f"    {i}. {str(txt)[:280]}")
        if shifts:
            bear_lines.append("  Secular shifts to watch:")
            for s in shifts[:3]:
                if isinstance(s, dict):
                    txt = s.get("description") or s.get("shift") or ""
                else:
                    txt = str(s)
                if txt:
                    bear_lines.append(f"    - {str(txt)[:200]}")
        if items:
            block = _format_items(items, "bear_cases")
            if block:
                bear_lines.append(block)
        bear_lines.append(
            "\n  USE THIS: Copy >=2 entries into `bear_cases` on finalize_report "
            "(each as {title, body}). Refine wording for your own thesis but keep "
            "the underlying risk grounded in the rebuttals/items above. You do NOT "
            "need to call `adversarial_challenge` mid-loop unless you want to "
            "challenge a different thesis than the briefing-seed one."
        )
        bear_section = "\n".join(bear_lines) + "\n"

    # Bull section
    bull_section = ""
    if isinstance(bull_result, dict):
        reinforcements = bull_result.get("reinforcements") or bull_result.get("rebuttals") or []
        tailwinds = bull_result.get("secular_tailwinds") or bull_result.get("secular_shifts") or []
        items = bull_result.get("items") or []
        bull_lines = ["## PRE-COMPUTED BULL CASE (Haiku, advisory)"]
        if bull_result.get("strongest_bull_case"):
            bull_lines.append(f"  Strongest bull case: {bull_result.get('strongest_bull_case','')[:400]}")
        if reinforcements:
            bull_lines.append("  Reinforcements for the seed thesis:")
            for i, r in enumerate(reinforcements[:5], 1):
                if isinstance(r, dict):
                    txt = r.get("description") or r.get("reinforcement") or r.get("body") or ""
                else:
                    txt = str(r)
                if txt:
                    bull_lines.append(f"    {i}. {str(txt)[:280]}")
        if tailwinds:
            bull_lines.append("  Secular tailwinds:")
            for s in tailwinds[:3]:
                if isinstance(s, dict):
                    txt = s.get("description") or s.get("tailwind") or ""
                else:
                    txt = str(s)
                if txt:
                    bull_lines.append(f"    - {str(txt)[:200]}")
        if items:
            block = _format_items(items, "bull_cases")
            if block:
                bull_lines.append(block)
        bull_lines.append(
            "\n  USE THIS: Copy >=2 entries into `bull_cases` on finalize_report "
            "(each as {title, body}). You do NOT need to call `bull_champion` "
            "mid-loop unless your final thesis materially diverges from the "
            "briefing-seed one."
        )
        bull_section = "\n".join(bull_lines) + "\n"

    if not bear_section and not bull_section:
        return None

    return bear_section, bull_section


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def _normalize_case(value: Any, fallback_title: str) -> dict[str, str] | None:
    """Normalize one tool/agent case without inventing analytical content."""
    if isinstance(value, str):
        body = value.strip()
        return {"title": fallback_title, "body": body} if body else None
    if not isinstance(value, dict):
        return None
    body = str(
        value.get("body")
        or value.get("description")
        or value.get("rebuttal")
        or value.get("reinforcement")
        or value.get("risk")
        or value.get("text")
        or ""
    ).strip()
    if not body:
        return None
    title = str(value.get("title") or value.get("name") or fallback_title).strip()
    out = {"title": title or fallback_title, "body": body}
    for key in ("source_line", "source_url", "category"):
        if value.get(key):
            out[key] = str(value[key])
    return out


def _cases_from_block(block: Any, *, side: str, limit: int = 3) -> list[dict[str, str]]:
    if not isinstance(block, dict):
        return []
    keys = (
        ("reinforcements", "items", "secular_tailwinds")
        if side == "bull"
        else ("rebuttals", "items", "secular_shifts")
    )
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for key in keys:
        values = block.get(key) or []
        if not isinstance(values, list):
            continue
        for value in values:
            case = _normalize_case(value, f"{side.capitalize()} case")
            if not case:
                continue
            fingerprint = case["body"].lower()
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            out.append(case)
            if len(out) >= limit:
                return out
    return out


def _materialize_structured_evidence(
    verdict: dict[str, Any],
    *,
    upcoming_catalysts: list[dict[str, Any]] | None = None,
    run_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Promote already-produced evidence into the public verdict contract."""
    td = verdict.get("_tool_derived") if isinstance(verdict.get("_tool_derived"), dict) else {}
    ro = run_overrides if isinstance(run_overrides, dict) else {}

    bull_block = (
        verdict.get("bull_champion")
        or td.get("bull_champion")
        or ro.get("_bull_champion_result")
        or ro.get("_precomputed_bull_champion")
    )
    bear_block = (
        verdict.get("adversarial_challenge")
        or td.get("adversarial_challenge")
        or ro.get("_adversarial_result")
        or ro.get("_precomputed_adversarial_challenge")
    )
    if isinstance(bull_block, dict):
        verdict["bull_champion"] = bull_block
    if isinstance(bear_block, dict):
        verdict["adversarial_challenge"] = bear_block

    existing_bull = [
        case for case in (
            _normalize_case(value, "Bull case")
            for value in (verdict.get("bull_cases") or [])
        ) if case
    ] if isinstance(verdict.get("bull_cases"), list) else []
    existing_bear = [
        case for case in (
            _normalize_case(value, "Bear case")
            for value in (verdict.get("bear_cases") or [])
        ) if case
    ] if isinstance(verdict.get("bear_cases"), list) else []
    verdict["bull_cases"] = existing_bull
    verdict["bear_cases"] = existing_bear
    prior_provenance = (
        verdict.get("_case_evidence_provenance")
        if isinstance(verdict.get("_case_evidence_provenance"), dict)
        else {}
    )

    def _prior_counts(side: str, final_count: int) -> tuple[int, int] | None:
        item = prior_provenance.get(side)
        if not isinstance(item, dict):
            return None
        authored = item.get("agent_authored_count")
        materialized = item.get("materialized_count")
        recorded_final = item.get("final_count")
        if (
            type(authored) is int and authored >= 0
            and type(materialized) is int and materialized >= 0
            and recorded_final == final_count
            and authored + materialized == final_count
        ):
            return authored, materialized
        return None

    prior_bull = _prior_counts("bull", len(existing_bull))
    prior_bear = _prior_counts("bear", len(existing_bear))
    if prior_provenance and (prior_bull is None or prior_bear is None):
        verdict["_case_evidence_provenance_invalid_prior"] = True
    authored_bull_count = prior_bull[0] if prior_bull else len(existing_bull)
    authored_bear_count = prior_bear[0] if prior_bear else len(existing_bear)

    if len(existing_bull) < 2:
        additions = _cases_from_block(bull_block, side="bull")
        seen = {case["body"].lower() for case in existing_bull}
        verdict["bull_cases"] = existing_bull + [
            case for case in additions if case["body"].lower() not in seen
        ]
        materialized_bull_count = len(verdict["bull_cases"]) - authored_bull_count
    else:
        materialized_bull_count = prior_bull[1] if prior_bull else 0
    if len(existing_bear) < 2:
        additions = _cases_from_block(bear_block, side="bear")
        seen = {case["body"].lower() for case in existing_bear}
        verdict["bear_cases"] = existing_bear + [
            case for case in additions if case["body"].lower() not in seen
        ]
        materialized_bear_count = len(verdict["bear_cases"]) - authored_bear_count
    else:
        materialized_bear_count = prior_bear[1] if prior_bear else 0

    def _source(authored: int, materialized: int) -> str:
        if authored and materialized:
            return "agent_authored_plus_structured_tool_evidence"
        if authored:
            return "agent_authored_terminal_response"
        if materialized:
            return "structured_tool_evidence"
        return "absent"

    verdict["_bull_cases_source"] = _source(authored_bull_count, materialized_bull_count)
    verdict["_bear_cases_source"] = _source(authored_bear_count, materialized_bear_count)
    verdict["_case_evidence_provenance"] = {
        "bull": {
            "agent_authored_count": authored_bull_count,
            "materialized_count": materialized_bull_count,
            "final_count": len(verdict["bull_cases"]),
            "source": verdict["_bull_cases_source"],
        },
        "bear": {
            "agent_authored_count": authored_bear_count,
            "materialized_count": materialized_bear_count,
            "final_count": len(verdict["bear_cases"]),
            "source": verdict["_bear_cases_source"],
        },
    }

    existing_risks = []
    raw_risks = verdict.get("risks")
    if isinstance(raw_risks, list):
        existing_risks = [
            risk for risk in (
                _normalize_case(value, "Risk") for value in raw_risks
            ) if risk
        ]
    elif raw_risks:
        risk = _normalize_case(raw_risks, "Risk")
        existing_risks = [risk] if risk else []
    verdict["risks"] = existing_risks
    if not existing_risks:
        risks = list(verdict.get("bear_cases") or [])
        if not risks:
            primary = _normalize_case(verdict.get("primary_risk"), "Primary risk")
            if primary:
                risks.append(primary)
        if not risks:
            for caveat in verdict.get("caveats") or []:
                risk = _normalize_case(caveat, "Risk")
                if risk:
                    risks.append(risk)
        verdict["risks"] = risks
        if risks:
            verdict["_risks_source"] = "structured_evidence_fallback"

    if not isinstance(verdict.get("catalysts"), list):
        verdict["catalysts"] = []
    if not verdict.get("catalysts"):
        materialized = []
        for item in upcoming_catalysts or []:
            if not isinstance(item, dict):
                continue
            event_type = str(item.get("type") or "event").replace("_", " ").title()
            date = item.get("date") or item.get("event_date")
            materialized.append({
                "title": event_type,
                "date": str(date) if date else None,
                "days_out": item.get("days_out"),
                "source": "upcoming_catalyst_feed",
            })
        verdict["catalysts"] = materialized
        verdict["_catalyst_disposition"] = (
            "materialized_from_upcoming_feed" if materialized else "none_identified"
        )
    else:
        verdict.setdefault("_catalyst_disposition", "agent_authored")
    return verdict


def _ensure_evidence_citations(verdict: dict[str, Any], symbol: str) -> None:
    """Keep available sources distinct from sources cited by final prose."""
    try:
        from .narrative_composer import _build_source_pool
        pool = _build_source_pool(verdict, symbol)
    except Exception as exc:
        log.warning("citation pool build failed for %s: %s", symbol, exc)
        pool = []
    verdict["available_sources"] = pool
    if verdict.get("citations"):
        verdict.setdefault("_citation_disposition", "narrative_cited_subset")
        return
    if pool:
        if verdict.get("_narrative_source") == "canonical_template":
            verdict["_citation_disposition"] = "canonical_internal_analysis_uncited"
        else:
            verdict["_citation_disposition"] = "source_evidence_available_but_uncited"
    else:
        verdict["_citation_disposition"] = "no_citable_source_evidence"


def _structured_completeness_errors(verdict: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    bull_cases = verdict.get("bull_cases") if isinstance(verdict.get("bull_cases"), list) else []
    bear_cases = verdict.get("bear_cases") if isinstance(verdict.get("bear_cases"), list) else []
    risks = verdict.get("risks") if isinstance(verdict.get("risks"), list) else []
    if len([x for x in bull_cases if _normalize_case(x, "Bull case")]) < 2:
        errors.append("bull_cases_require_two_usable_entries")
    if len([x for x in bear_cases if _normalize_case(x, "Bear case")]) < 2:
        errors.append("bear_cases_require_two_usable_entries")
    provenance = verdict.get("_case_evidence_provenance")
    if verdict.get("_case_evidence_provenance_invalid_prior") is True:
        errors.append("case_evidence_provenance_invalid_prior")
    if provenance is not None:
        for side, cases in (("bull", bull_cases), ("bear", bear_cases)):
            item = provenance.get(side) if isinstance(provenance, dict) else None
            if not isinstance(item, dict):
                errors.append(f"{side}_case_provenance_invalid")
                continue
            authored = item.get("agent_authored_count")
            materialized = item.get("materialized_count")
            final = item.get("final_count")
            if not (
                type(authored) is int and authored >= 0
                and type(materialized) is int and materialized >= 0
                and final == len(cases)
                and authored + materialized == final
            ):
                errors.append(f"{side}_case_provenance_invalid")
    if not [x for x in risks if _normalize_case(x, "Risk")]:
        errors.append("risks_missing")
    if verdict.get("catalysts") is None or not verdict.get("_catalyst_disposition"):
        errors.append("catalyst_disposition_missing")
    if not verdict.get("_citation_disposition"):
        errors.append("citation_disposition_missing")
    if (
        verdict.get("available_sources")
        and verdict.get("_narrative_source") == "llm_post_reconcile"
        and not verdict.get("citations")
    ):
        errors.append("llm_narrative_has_available_but_uncited_sources")
    if verdict.get("_engine_anchor_error"):
        errors.append("hybrid_engine_anchor_failed")
    if verdict.get("_narrative_source") in {
        "agent_draft_fallback", "error_fallback", "abstained_no_canonical",
    }:
        errors.append("narrative_source_not_publishable")
    return errors

_REACTION_LABELS = {
    "earnings": "Earnings",
    "regulatory_action": "Regulatory news",
    "product_launch": "Product launches",
    "litigation": "Litigation",
    "m_and_a": "M&A",
    "management_change": "Management changes",
    "supply_disruption": "Supply disruptions",
    "customer_event": "Customer events",
    "geopolitical": "Geopolitical news",
    "macro_pivot": "Macro pivots",
    "cyber_incident": "Cyber incidents",
    "other_news": "Other material news",
}


def _build_reaction_priors_section(symbol: str, region: str = "us") -> str:
    """Phase 1 — ## HISTORICAL CATALYST REACTIONS block. How the stock has
    actually reacted (market-adjusted) to each catalyst type over ~2y, so the
    LA sizes scenario catalysts from realized history and spots priced-in
    events. Empty string when disabled or no priors. Never raises."""
    try:
        from .event_study import EVENT_STUDY_ENABLED, fetch_reaction_priors
        if not EVENT_STUDY_ENABLED:
            return ""
        priors = fetch_reaction_priors(symbol, region)
        if not priors:
            return ""
        # earnings first, then by sample size
        items = sorted(priors.items(),
                       key=lambda kv: (kv[0] != "earnings", -(kv[1].get("n") or 0)))
        lines = []
        for et, p in items:
            label = _REACTION_LABELS.get(et, et.replace("_", " ").title())
            ma = p.get("median_abs_idio_pct")
            ms = p.get("median_signed_idio_pct")
            dr = p.get("drove_rate")
            mu = p.get("muted_rate")
            n = p.get("n")
            if ma is None or n is None:
                continue
            skew = ""
            if isinstance(ms, (int, float)) and abs(ms) >= 1.0:
                skew = f", typically {ms:+.1f}%"
            dr_s = f"{dr*100:.0f}%" if isinstance(dr, (int, float)) else "n/a"
            mu_s = f"{mu*100:.0f}%" if isinstance(mu, (int, float)) else "n/a"
            lines.append(
                f"- {label}: median ±{ma:.1f}% market-adjusted reaction"
                f"{skew} (drove the price {dr_s} of the time / muted {mu_s}, n={n})"
            )
        if not lines:
            return ""
        return (
            "\n## HISTORICAL CATALYST REACTIONS\n"
            f"How {symbol.upper()} has actually moved (market-adjusted, "
            "next-session) on each catalyst type over ~2 years:\n"
            + "\n".join(lines)
            + "\n\nSize scenario catalyst magnitudes against these realized "
            "reactions rather than round numbers, and treat a high muted-rate as "
            "evidence that catalyst type is already priced in (discount it).\n"
        )
    except Exception as _e:
        log.debug("lead_analyst reaction_priors section failed: %s", _e)
        return ""


def _build_material_news_section(symbol: str, conn: Any) -> str:
    """Phase 2 — ## MATERIAL NEWS block. Recent direct, material news grouped
    into a dominant narrative + top items with sentiment, so the LA can contrast
    consensus against actual threads when authoring variant_perception. Empty
    when disabled or nothing material. Never raises."""
    try:
        from .quant_briefing import (
            LA_MATERIAL_NEWS_BLOCK_ENABLED, get_material_news_digest,
        )
        if not LA_MATERIAL_NEWS_BLOCK_ENABLED or conn is None:
            return ""
        dig = get_material_news_digest(symbol, conn)
        if not dig or not dig.get("items"):
            return ""
        sc = dig.get("sentiment_counts") or {}
        dom = (dig.get("dominant_narrative") or "").replace("_", " ")
        lines = []
        for it in dig["items"]:
            sent = it.get("sentiment")
            sent_s = f" [{sent}]" if sent else ""
            lines.append(
                f"- {it['date']} ({it['severity']}, {it['event_type'].replace('_',' ')})"
                f"{sent_s}: {it['headline']}"
            )
        header = f"\n## MATERIAL NEWS (last 90d) — {dig.get('n')} items"
        if dom:
            header += f"; dominant thread: {dom}"
        sent_line = (
            f"\nPolygon sentiment across items: "
            f"{sc.get('positive',0)} positive / {sc.get('neutral',0)} neutral / "
            f"{sc.get('negative',0)} negative.\n"
        )
        return (
            header + "\n" + "\n".join(lines) + "\n" + sent_line
            + "When authoring `variant_perception`, contrast consensus against "
            "the dominant news thread above where relevant.\n"
        )
    except Exception as _e:
        log.debug("lead_analyst material_news section failed: %s", _e)
        return ""


def _build_news_flow_section(symbol: str, conn: Any) -> str:
    """Phase 4 — ## NEWS FLOW block. Price-independent news intensity + trend +
    net sentiment. Empty when disabled or no material news. Never raises."""
    try:
        from .news_momentum import NEWS_MOMENTUM_ENABLED, get_news_momentum
        if not NEWS_MOMENTUM_ENABLED:
            return ""
        m = get_news_momentum(symbol, conn)
        if not m:
            return ""
        w = m.get("windows") or {}
        n30 = (w.get(30) or {}).get("n", 0)
        n90 = (w.get(90) or {}).get("n", 0)
        ns = m.get("net_sentiment_pct")
        ns_s = (f"{ns:+.0f}% net sentiment" if isinstance(ns, (int, float))
                else "no sentiment tags")
        lines = [
            f"- Material news flow: {n30} in last 30d / {n90} in last 90d "
            f"({m.get('trend')})",
            f"- Polygon sentiment: {ns_s} across tagged items",
        ]
        for it in (m.get("notable") or []):
            lines.append(f"- Notable ({it['severity']}, {it['date']}): {it['headline']}")
        return (
            "\n## NEWS FLOW\n" + "\n".join(lines)
            + "\n\nTreat an accelerating negative flow as a momentum/risk signal "
            "independent of price; a fading flow can mean a passing overhang.\n"
        )
    except Exception as _e:
        log.debug("lead_analyst news_flow section failed: %s", _e)
        return ""


def _required_path_fields(symbol: str) -> dict:
    """The required-path percentile plus the two ids that make it readable.

    NOT a replacement for valuation_rank, and not derived from one. This is a
    measurement -- how unusual the path today's price requires is, against the
    cohort's realised forward outcomes -- while valuation_rank is a judgement of
    attractiveness banded by view. They point in opposite directions: p95 means
    the price demands something rare, which is expensive, not attractive.

    `cohort_snapshot_id` travels with it and is not optional. The percentile is
    against each name's OWN cohort, and assignment is not uniform -- MSFT falls
    back to size-only at n=52 -- so two names at p92 are demanding relative to
    different reference classes. The snapshot id is what stops the number being
    read as a cross-sectional rank, which it is not.

    Never raises: ~27 of 122 names do not invert at all, which is a normal
    outcome and must not fail a persist that has already been paid for.
    """
    try:
        from .expectations.expectations_card import build_card
        card = build_card(symbol)
        if not card.get("ok") or not card.get("invertible"):
            return {}
        pp = card.get("prior_point") or {}
        pct = pp.get("growth_durability_pct")
        if pct is None:
            return {}
        return {
            "required_growth_pctile": float(pct),
            "cohort_snapshot_id": card.get("cohort_snapshot_id"),
            "kernel_id": card.get("kernel_id"),
        }
    except Exception as e:
        log.debug("_required_path_fields(%s) skipped: %s", symbol, e)
        return {}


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
    model_override: str | None = None,
    evidence_ledger: dict | None = None,
    engine_anchor: dict | None = None,
    price_context: dict[str, Any] | None = None,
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
    from ..integrations.openai_llm import LLMError, run_llm_agentic

    log.info("run_lead_analyst(%s): starting agentic loop", symbol)

    supplied_context = price_context if isinstance(price_context, dict) else {}
    bound_price = supplied_context.get("price")
    if not isinstance(bound_price, (int, float)) or bound_price <= 0:
        bound_price = price
    run_price_context = {
        "price": float(bound_price) if isinstance(bound_price, (int, float)) and bound_price > 0 else None,
        "currency": supplied_context.get("currency"),
        "asof_ts": supplied_context.get("asof_ts"),
        "source": supplied_context.get("source") or "run_lead_analyst_argument",
    }
    price = run_price_context["price"]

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

    # ── Hybrid: engine-anchored valuation ──────────────────────────────────
    # When an `engine_anchor` is supplied (the hybrid path — a symbol surfaced
    # in depth), steer LA's DCF toward the expectations engine's fair value by
    # seeding its overrides, and lock the valuation in the prompt so the loop
    # narrates AROUND the number instead of authoring a competing one. The
    # caller (run_hybrid_analyst) hard-anchors the final targets/view/conviction
    # after this returns. No-op when engine_anchor is None.
    engine_anchor_section = ""
    if engine_anchor:
        try:
            from .hybrid_valuation import anchor_to_overrides, anchor_prompt_section
            _preloaded_overrides = {**_preloaded_overrides, **anchor_to_overrides(engine_anchor)}
            engine_anchor_section = anchor_prompt_section(engine_anchor)
            log.info("run_lead_analyst(%s): engine anchor applied (p50=%s)",
                     symbol, engine_anchor.get("p50"))
        except Exception as _ea_e:
            log.warning("run_lead_analyst(%s): engine anchor failed softly: %s", symbol, _ea_e)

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
        # F13: this block measures ACTUAL EPS vs the ANALYST CONSENSUS ESTIMATE
        # (`earnings_actuals.estimated_eps`, written by consensus_engine) — NOT
        # company guidance vs what the company delivered. Labelling it "management
        # guidance track record" inverted its meaning: a chronic sandbagger who
        # guides low and beats every quarter scored as a maximally CREDIBLE guider,
        # and the model was told to widen its response to that company's guidance.
        # The numbers are useful; the claim about management was not.
        track_section = (
            "\n## CONSENSUS BEAT RATE (actual EPS vs the Street's estimate)\n"
            f"- Quarters evaluated: {n}\n"
            f"- Beats / In-line / Miss vs consensus: {n_beat} / {n_met} / {n_miss}\n"
            f"- Beat rate: {rs_str} (band: {band})\n"
            + (f"- Recent streak: {streak}\n" if streak else "")
            + (
                "\nThis measures how the company prints RELATIVE TO THE STREET, "
                "not whether management delivers what it promised — the two come "
                "apart. A high beat rate is consistent with genuine outperformance "
                "AND with consistently conservative guidance that the Street "
                "anchors to; it is weak evidence either way about management "
                "credibility. Treat it as a read on how well consensus is "
                "calibrated to this company, and do NOT widen a guidance-based DCF "
                "adjustment on the strength of it alone.\n"
            )
        )

    # Phase 1 — Historical catalyst reactions (event-study priors). Empty
    # unless EVENT_STUDY_ENABLED and the symbol has computed priors.
    reaction_priors_section = _build_reaction_priors_section(symbol)

    # Phase 2 — Material-news digest. Empty unless LA_MATERIAL_NEWS_BLOCK_ENABLED
    # and the symbol has recent material news.
    material_news_section = _build_material_news_section(symbol, conn)

    # Phase 4 — News-flow momentum. Empty unless NEWS_MOMENTUM_ENABLED.
    news_flow_section = _build_news_flow_section(symbol, conn)

    # 2026-05-16 — Quality Trajectory block. Anchors the
    # `quality_narrative` field in finalize_report with concrete multi-
    # year numbers that the briefing's scalar Fundamentals block doesn't
    # provide. Built from the same data the Quality tab charts read:
    # company_facts_canonical (financials_history) + company_segments
    # (segment OI / margin after Phase F extractor). Empty when neither
    # data source has ≥2 fiscal years.
    quality_trajectory_section = ""
    try:
        quality_trajectory_section = _build_quality_trajectory_section(
            symbol=symbol, conn=conn,
        )
        if quality_trajectory_section:
            quality_trajectory_section = "\n" + quality_trajectory_section + "\n"
    except Exception as _e:
        log.debug("lead_analyst quality_trajectory failed: %s", _e)

    # Phase 6 — top-down briefing block (env-gated, default off).
    # Empty string when TOP_DOWN_BRIEFING_ENABLED is unset OR underlying
    # tables are empty. When present, prepended right after QUANT BRIEFING
    # so the LA grounds variant_perception against macro / industry /
    # sector / theme regime context.
    top_down_section = ""
    try:
        from .top_down_briefing import build_top_down_block
        top_down_section = build_top_down_block(
            symbol=symbol, sector=sector, industry=None, conn=conn,
        )
        if top_down_section:
            top_down_section = top_down_section + "\n\n"
    except Exception as _e:
        log.debug("lead_analyst top_down_briefing failed: %s", _e)

    # 2026-05-18 — Macro context block. Live macro panel + regime +
    # sector implication. Rendered AFTER top_down_section so the LA
    # reads sector-level context first, then today's macro print.
    macro_context_section = ""
    try:
        from ..core.config import settings as _settings
        if _settings.MACRO_OVERLAY_ENABLED:
            from .macro_context_block import build_macro_context_block
            macro_context_section = build_macro_context_block(symbol, sector, conn)
            if macro_context_section:
                macro_context_section = macro_context_section + "\n\n"
    except Exception as _e:
        log.debug("lead_analyst macro_context block failed: %s", _e)

    # Bug 6 — narrative_sensitivity_drivers candidate seed (Layer 3).
    # Pre-extract candidate drivers from risk_factors / opportunities so
    # the agent's Stage 6b job is selection + refinement, not
    # construction-from-scratch. Empty string when no source has data
    # (older symbols, ETFs, or backfill in progress). Always wrapped in
    # try so a transient engine outage can't break the briefing.
    candidates_section = ""
    seed_candidates: list[dict] = []
    try:
        from .narrative_sensitivity_seed import (
            compute_candidate_drivers,
            render_candidates_block,
        )
        seed_candidates = compute_candidate_drivers(
            symbol,
            current_price=price,
            scenarios=None,
        ) or []
        rendered = render_candidates_block(seed_candidates)
        if rendered:
            candidates_section = "\n" + rendered + "\n"
    except Exception as _e:
        log.debug("lead_analyst candidate seed failed: %s", _e)
        seed_candidates = []

    # Phase B (2026-05-21) — pre-compute the adversarial + bull-champion
    # Haiku briefs once before the loop and splice them into the
    # briefing. The LA satisfies the reconciler's symmetric-coverage
    # gate by echoing >=2 bear_cases + >=2 bull_cases inline on
    # finalize_report (an accepted reconciler path). Saves ~$0.60/symbol
    # in Opus output + conversation-tail overhead.
    bear_bull_section = ""
    precompute_active = False
    precompute_capture: dict[str, Any] = {}
    try:
        from ..core.config import settings as _settings
        if getattr(_settings, "LA_PRECOMPUTE_BEAR_BULL", False):
            res = _precompute_adversarial_briefs(
                symbol, sector, price, quant_briefing_text,
                conn=conn, db_engine=db_engine,
                capture=precompute_capture,
            )
            if res:
                bear_section, bull_section = res
                bear_bull_section = "\n" + bear_section + "\n" + bull_section + "\n"
                precompute_active = True
                log.info(
                    "lead_analyst(%s): pre-computed bear/bull briefs spliced "
                    "(%d + %d chars) — LA can echo inline on finalize_report",
                    symbol, len(bear_section), len(bull_section),
                )
    except Exception as _pbe:
        log.debug("lead_analyst(%s): pre-compute path skipped: %s", symbol, _pbe)
        bear_bull_section = ""
        precompute_active = False

    # Phase B nudge — when pre-compute fired, tell the LA explicitly to
    # SKIP the mid-loop adversarial_challenge / bull_champion calls and
    # echo the pre-computed brief entries inline on finalize_report
    # instead. Without this nudge the LA follows habit and re-calls the
    # tools anyway (negating the saving).
    precompute_nudge = (
        "\n**Pre-computed bear/bull briefs are provided in the sections above** "
        "— you do NOT need to call `adversarial_challenge` or `bull_champion` "
        "mid-loop. Copy >=2 entries from each brief into `bear_cases` and "
        "`bull_cases` on `finalize_report` (each as {title, body}); refine "
        "wording for your specific thesis. Mid-loop calls to those tools "
        "are still allowed if your final thesis materially diverges from the "
        "briefing-seed used to generate the pre-computed briefs.\n"
        if precompute_active else ""
    )

    # Scenario probability prior (Phase 1b/1c, 2026-05-22) — surface the
    # deterministic per-symbol baseline directly in the LA's briefing so the
    # agent ANCHORS its finalize_report scenario_probabilities to it. Without
    # this, the baseline never reaches the agent's scenario-authoring context
    # and it defaults to a flat 25/50/25 prior (stored probabilities cluster).
    #
    # The baseline is a standalone deterministic computation
    # (scenario_prior.compute_per_symbol_prior — DB reads, no LLM) and must NOT
    # depend on the Haiku assumptions researcher, which is gated off in prod
    # (ASSUMPTIONS_RESEARCHER_ENABLED=0). Resolution order:
    #   1. researcher anchor+tilt value (when the researcher ran) from
    #      _preloaded_overrides — already baseline + bounded narrative tilt;
    #   2. else the raw per-symbol baseline computed here directly, gated only
    #      by LA_PER_SYMBOL_PRIOR_ENABLED.
    # The resolved value is also seeded into run_overrides below so
    # run_scenario_stress uses the same prior for expected-price weighting.
    # The system prompt references this "## SCENARIO PROBABILITY PRIOR" block.
    scenario_prior_section = ""
    _resolved_scenario_prior: dict | None = None
    try:
        _sp_ov = (_preloaded_overrides or {}).get("scenario_probabilities") or {}
        _sp_val = _sp_ov.get("value") if isinstance(_sp_ov, dict) else None
        _sp_rat = (_sp_ov.get("rationale") or "").strip()
        _sp_src = _sp_ov.get("source") or "researcher_anchor_tilt"
        if not (isinstance(_sp_val, dict) and all(
            isinstance(_sp_val.get(k), (int, float)) for k in ("bull", "base", "bear")
        )):
            # Researcher path inactive — compute the raw baseline directly.
            _sp_val = None
            from ..core.config import settings as _settings
            if getattr(_settings, "LA_PER_SYMBOL_PRIOR_ENABLED", True):
                from .scenario_prior import compute_per_symbol_prior
                _base = compute_per_symbol_prior(symbol, conn=conn)
                if _base and all(
                    isinstance(_base.get(k), (int, float)) for k in ("bull", "base", "bear")
                ):
                    _sp_val = {"bull": _base["bull"], "base": _base["base"],
                               "bear": _base["bear"]}
                    _sp_rat = (_base.get("rationale") or "").strip()
                    _sp_src = _base.get("source", "per_symbol_prior_v1")
        if isinstance(_sp_val, dict):
            _resolved_scenario_prior = {
                "value": _sp_val, "rationale": _sp_rat, "source": _sp_src,
            }
            scenario_prior_section = (
                "## SCENARIO PROBABILITY PRIOR (deterministic, per-symbol)\n"
                "Anchor your finalize_report `scenario_probabilities` to this baseline "
                "unless you have a specific, stated reason to deviate. It already encodes "
                "this symbol's directional lean and distribution width (high-vol / "
                "high-dispersion names carry fatter tails; defensives a tighter base):\n"
                f"  bull={_sp_val['bull']:.0%}  base={_sp_val['base']:.0%}  "
                f"bear={_sp_val['bear']:.0%}\n"
                + (f"Derivation: {_sp_rat}\n" if _sp_rat else "")
                + "\n"
            )
    except Exception as _sp_e:
        log.debug("run_lead_analyst(%s): scenario prior section skipped: %s", symbol, _sp_e)
        scenario_prior_section = ""
        _resolved_scenario_prior = None

    # The outside view, placed BEFORE the agent picks any number. 26,194 cohort
    # cells measure what this company's reference class actually went on to do,
    # and nothing on this path consulted them: growth was chosen from model
    # judgement anchored on trailing CAGR, a variable whose predictive power is
    # cohort-dependent and often near zero.
    #
    # Informational, not binding. The agent may sit anywhere in the
    # distribution; `assumptions_vs_cohort` records where it landed, so a
    # departure becomes a claim that can later be marked rather than an
    # unexamined default.
    base_rate_section = ""
    try:
        from .base_rate_context import briefing_block as _br_block
        from ..db import get_engine as _get_eng_br
        with _get_eng_br().connect() as _br_conn:
            _br_text = _br_block(symbol, _br_conn)
        if _br_text:
            base_rate_section = f"{_br_text}\n\n"
    except Exception as _br_e:
        log.debug("run_lead_analyst(%s): base-rate section skipped: %s", symbol, _br_e)

    # Build initial message
    initial_message = (
        f"## QUANT BRIEFING\n{quant_briefing_text}\n\n"
        f"{top_down_section}"
        f"{macro_context_section}"
        f"{engine_anchor_section}"
        f"{base_rate_section}"
        f"{scenario_prior_section}"
        f"## EVIDENCE (SEC Filings & Other Sources)\n"
        f"{evidence_context or 'No filing evidence available.'}\n"
        f"{catalysts_section}"
        f"{track_section}"
        f"{reaction_priors_section}"
        f"{material_news_section}"
        f"{news_flow_section}"
        f"{quality_trajectory_section}"
        f"{candidates_section}"
        f"{bear_bull_section}"
        f"{precompute_nudge}\n"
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
    if isinstance(precompute_capture.get("bull_champion"), dict):
        run_overrides["_precomputed_bull_champion"] = precompute_capture["bull_champion"]
    if isinstance(precompute_capture.get("adversarial_challenge"), dict):
        run_overrides["_precomputed_adversarial_challenge"] = precompute_capture["adversarial_challenge"]

    # Phase 2 — build the canonical evidence ledger (evidence_id → item) from
    # the briefing and expose it so (a) the LA can cite evidence BY id and
    # (b) the propose_scenarios validator can fact-check those ids. Gated by
    # LA_EVIDENCE_FACTCHECK: when off, prompt + validation are unchanged (the
    # ledger is dormant). Never breaks the run.
    if os.getenv("LA_EVIDENCE_FACTCHECK", "0").lower() in ("1", "true", "yes"):
        try:
            from .evidence_provenance import build_briefing_ledger, render_evidence_ledger_block
            # Ledger the FULL evidence-bearing prompt the LA reads — not just
            # the quant briefing. top_down_section (### MACRO ENVIRONMENT /
            # INDUSTRY VIEW / SECTOR STRATEGY / ACTIVE THEMES) and
            # macro_context_section (### MACRO CONTEXT) are appended to
            # initial_message separately, so without this they'd never get an
            # evidence-id and couldn't be cited (the news/macro blind spot).
            _ledger_src = "\n".join(
                t for t in (quant_briefing_text, top_down_section, macro_context_section) if t
            )
            _ev_ledger = build_briefing_ledger(_ledger_src)
            if _ev_ledger:
                run_overrides["evidence_ledger"] = _ev_ledger
                _block = render_evidence_ledger_block(_ev_ledger)
                if _block:
                    initial_message = initial_message + "\n\n" + _block
        except Exception as _ele:
            log.warning("evidence ledger build failed (non-fatal): %s", _ele)

    # Phase 4 — stash the deterministic prior under a distinct key so finalize
    # can build the probability trail (prior → analyst tilt → cited evidence)
    # regardless of whether the agent overrode scenario_probabilities.
    if _resolved_scenario_prior:
        run_overrides["_scenario_prior"] = _resolved_scenario_prior

    # Phase 1c — seed the resolved per-symbol scenario prior so
    # run_scenario_stress uses the SAME baseline the agent is anchored to for
    # its expected-price weighting. Only set when the researcher path didn't
    # already populate it (i.e. the direct-baseline branch fired).
    if _resolved_scenario_prior and "scenario_probabilities" not in run_overrides:
        run_overrides["scenario_probabilities"] = _resolved_scenario_prior

    # Phase L2 follow-up — persist the structured seed candidates list so the
    # finalize_report retry path can re-surface them in the rejection error
    # without forcing the agent to re-read the briefing from history. Empty
    # list is fine; the retry handler treats it as "no candidates available".
    if seed_candidates:
        run_overrides["_narrative_seed_candidates"] = seed_candidates

    # Phase B (2026-05-21) — when the bear/bull pre-compute succeeded,
    # mark the existing reconciler flags so the LA's finalize_report
    # doesn't get rejected for "you didn't call adversarial_challenge".
    # The LA still must supply >=2 bear_cases + >=2 bull_cases — the
    # symmetric-coverage gate's OR path. The pre-computed briefs in the
    # initial message tell the LA exactly what to put in those lists.
    if precompute_active:
        run_overrides["_adversarial_called"] = True
        run_overrides["_bull_champion_called"] = True
        run_overrides["_bear_bull_precomputed"] = True

    # 2026-05-20 Phase B — read the per-thread run_id (set by
    # durable_jobs._target before invoking the queued fn). When the
    # LA runs outside a queue (tests, direct API), run_id is None and
    # all progress writes safely no-op.
    try:
        from .analyst_progress import (
            get_current_run_id as _get_run_id,
            emit_stage as _emit_stage,
            stage_index_for_tool as _stage_index_for_tool,
        )
        _la_run_id: str | None = _get_run_id()
    except Exception:
        _la_run_id = None
        _emit_stage = None  # type: ignore[assignment]
        _stage_index_for_tool = None  # type: ignore[assignment]

    # Build tool executor that passes symbol context + the run-scoped state.
    # `current_price` is threaded through so `_handle_finalize_report` can
    # run the Phase 7.2 reconciliation (view derivation + expected_price check)
    # without needing its own DB lookup.
    def tool_executor(tool_name: str, tool_input: dict) -> dict:
        # 2026-05-20 Phase B — emit a stage event before dispatching the
        # tool so the frontend's /analyst/progress checklist advances in
        # real time. Unknown / helper tools return None from
        # stage_index_for_tool and skip the emit, preserving stage
        # ordering when the agent calls auxiliary tools.
        if _la_run_id and _emit_stage is not None and _stage_index_for_tool is not None:
            try:
                _idx = _stage_index_for_tool(tool_name)
                if _idx is not None:
                    _emit_stage(_la_run_id, _idx, tool_name)
            except Exception:
                pass  # progress emit is best-effort; never block the tool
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
        verdict = run_llm_agentic(
            use_case="lead_analyst",
            system=system,
            initial_message=initial_message,
            tools=tools,
            tool_executor=tool_executor,
            max_iterations=LEAD_ANALYST_MAX_ITERATIONS,
            terminal_tool="finalize_report",
            model=(model_override or LEAD_ANALYST_MODEL),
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
        # Phase L3 — thread the upcoming_catalysts list onto the verdict so
        # `_resolve_time_to_catalyst_days` can fall back to soonest days_out
        # at persist time when the agent skipped the field.
        if upcoming_catalysts:
            verdict["_upcoming_catalysts"] = upcoming_catalysts
        # WS0 — carry the evidence provenance ledger for persistence + the
        # Phase-2 independence gate (reconciler reads it from the verdict).
        if evidence_ledger is not None:
            verdict["_evidence_ledger"] = evidence_ledger

        # Hybrid valuation authority must be applied before either canonical
        # or LLM narrative generation. Applying it only in analyst.py after
        # this function returns creates prose/target contradictions.
        if engine_anchor:
            try:
                from .hybrid_valuation import hard_anchor_verdict
                hard_anchor_verdict(verdict, engine_anchor)
                verdict["_engine_anchor_stage"] = "before_narrative"
            except Exception as exc:
                log.warning("hybrid pre-narrative anchor failed for %s: %s", symbol, exc)
                verdict["_engine_anchor_error"] = str(exc)

        # Ensure required fields have defaults
        verdict.setdefault("view", "NEUTRAL")
        verdict.setdefault("conviction_score", 50)
        verdict.setdefault("thesis", "")
        verdict.setdefault("methodology_used", [])
        verdict.setdefault("bull_cases", [])
        verdict.setdefault("bear_cases", [])
        verdict.setdefault("base_cases", [])
        verdict.setdefault("risks", [])
        verdict.setdefault("catalysts", [])
        verdict.setdefault("quality_adjustment", 0)
        verdict.setdefault("confidence_rationale", "")
        verdict.setdefault("explanation_short", "")
        verdict.setdefault("primary_risk", "")
        verdict.setdefault("why_now", "")
        verdict["_run_price_context"] = dict(run_price_context)
        _materialize_structured_evidence(
            verdict,
            upcoming_catalysts=upcoming_catalysts,
            run_overrides=run_overrides,
        )

        try:
            from .analyst_tools import _build_canonical_thesis
            expected = verdict.get("expected_price")
            if not isinstance(expected, (int, float)):
                expected = verdict.get("target_base")
            verdict["thesis_canonical"] = _build_canonical_thesis(
                view=str(verdict.get("view") or "NEUTRAL"),
                expected_price=expected,
                current_price=run_price_context["price"],
                target_low=verdict.get("target_low"),
                target_base=verdict.get("target_base"),
                target_high=verdict.get("target_high"),
                probs=verdict.get("scenario_probabilities") or {},
                per_scenario_assumptions=verdict.get("per_scenario_assumptions"),
                primary_method=verdict.get("primary_method"),
                valuation_range=verdict.get("valuation_range"),
            )
            verdict["_canonical_source"] = "run_context_reconciled"
        except Exception as exc:
            log.warning("canonical thesis fallback failed for %s: %s", symbol, exc)

        # Phase 7.23 — post-reconciliation narrative regeneration.
        # The agent's thesis / explanation_short / why_now / primary_risk /
        # variant_perception were drafted DURING the agentic loop using
        # intermediate scenario-valuation outputs. The reconciler in
        # _handle_finalize_report may have shifted target_base / expected_price
        # / view since. Regenerate all narrative fields from the final
        # reconciled numbers so prose and headline are guaranteed consistent.
        #
        # Fallback chain: LLM regeneration → thesis_canonical (deterministic
        # template already attached by _handle_finalize_report) → preserve
        # agent draft (only as a last resort; logged loudly).
        try:
            from .narrative_composer import generate_final_narrative

            # Preserve the agent's draft before we overwrite — kept for
            # ops / debug via `checklist_json._thesis_draft_agent`.
            _draft = {
                "thesis": verdict.get("thesis", ""),
                "explanation_short": verdict.get("explanation_short", ""),
                "why_now": verdict.get("why_now", ""),
                "primary_risk": verdict.get("primary_risk", ""),
                "variant_perception": verdict.get("variant_perception", ""),
            }
            verdict["_thesis_draft_agent"] = _draft
            # Citations belong to the final published narrative, not the
            # agent's pre-reconciliation draft. Rebuild from zero below.
            verdict["citations"] = []

            # Evidence Ledger v2 (flag-gated) — build the rich per-claim ledger
            # (verbatim excerpts + concrete datapoints + working deep links) and
            # pass it to the composer as the citation pool so every material
            # claim resolves to a full source card. Off → composer uses its
            # legacy structured pool (unchanged behavior).
            _evidence_ledger_v2 = None
            try:
                from .evidence_ledger import build_evidence_ledger, v2_enabled
                if v2_enabled():
                    _evidence_ledger_v2 = build_evidence_ledger(verdict, symbol, conn=conn)
                    if _evidence_ledger_v2:
                        verdict["evidence_ledger_v2"] = _evidence_ledger_v2
            except Exception as _ele:
                log.warning("evidence_ledger v2 build failed for %s: %s", symbol, _ele)

            # Inject the sell-side consensus PT onto the verdict BEFORE the
            # narrative validator runs, so a legitimate "Street targets $X"
            # citation in thesis/variant_perception anchors instead of being
            # rejected → template fallback (the ENOV $36 = PT-low drift case).
            # persist_verdict sets these too, but that runs AFTER the narrative.
            try:
                if (verdict.get("sell_side_pt") is None
                        and verdict.get("sell_side_pt_mean") is None):
                    from .consensus_engine import fetch_consensus_signals as _fcs
                    _cs = _fcs(symbol) or {}
                    if _cs.get("sell_side_pt_mean") is not None:
                        verdict["sell_side_pt"] = _cs.get("sell_side_pt_mean")
                    if _cs.get("sell_side_pt_high") is not None:
                        verdict["sell_side_pt_high"] = _cs.get("sell_side_pt_high")
                    if _cs.get("sell_side_pt_low") is not None:
                        verdict["sell_side_pt_low"] = _cs.get("sell_side_pt_low")
            except Exception as _cse:
                log.debug("narrative: sell-side PT inject failed for %s: %s", symbol, _cse)

            narrative = generate_final_narrative(
                verdict=verdict,
                symbol=symbol,
                current_price=run_price_context["price"],
                sector=sector,
                evidence_ledger=_evidence_ledger_v2,
            )
            if narrative.get("_narrative_ok"):
                verdict["thesis"] = narrative["thesis"]
                verdict["explanation_short"] = narrative.get("explanation_short") or verdict["explanation_short"]
                verdict["why_now"] = narrative.get("why_now") or verdict["why_now"]
                verdict["primary_risk"] = narrative.get("primary_risk") or verdict["primary_risk"]
                # Keep variant_perception refreshed; the composer grounds it
                # in the final scenarios by catalyst name.
                if narrative.get("variant_perception"):
                    verdict["variant_perception"] = narrative["variant_perception"]
                # Phase 7.26/D4 — persist the citation pool actually used
                # by the composer so the frontend CitedProse can render
                # superscript links + a bibliography without re-computing
                # anything. `citations` carries {id, kind, label,
                # source_line, source_url} enriched from the pool.
                cits = narrative.get("citations")
                verdict["citations"] = cits if isinstance(cits, list) else []
                verdict["_narrative_source"] = "llm_post_reconcile"
                verdict["_narrative_model"] = narrative.get("_narrative_model")
                log.info(
                    "run_lead_analyst(%s): narrative regenerated (source=llm_post_reconcile, "
                    "thesis_chars=%d)", symbol, len(verdict["thesis"]),
                )
            else:
                # LLM regeneration failed validation or errored. Fall back
                # to the deterministic canonical template — guaranteed
                # consistent with the reconciled numbers by construction.
                reason = narrative.get("_fallback_reason", "unknown")
                canonical = verdict.get("thesis_canonical") or ""
                if canonical:
                    verdict["thesis"] = canonical
                    verdict["citations"] = []
                    verdict["_narrative_source"] = "canonical_template"
                    log.warning(
                        "run_lead_analyst(%s): narrative LLM failed (%s); using canonical template",
                        symbol, reason,
                    )
                else:
                    verdict["_narrative_source"] = "abstained_no_canonical"
                    verdict["_narrative_abstain"] = True
                    log.error(
                        "run_lead_analyst(%s): narrative failed (%s) and no canonical exists",
                        symbol, reason,
                    )
                verdict["_narrative_fallback_reason"] = reason
                # Both fallback branches (canonical_template / agent_draft_fallback)
                # previously left why_now/primary_risk as the (often empty) agent
                # draft → blank opportunity-card slots. Fill them deterministically
                # from reliable verdict fields when empty (additive, only-when-empty).
                if not (verdict.get("why_now") or "").strip():
                    verdict["why_now"] = (verdict.get("explanation_short") or "").strip() or None
                if not (verdict.get("primary_risk") or "").strip():
                    _r = verdict.get("risks")
                    _first_risk = None
                    if isinstance(_r, list):
                        for _it in _r:
                            if isinstance(_it, str) and _it.strip():
                                _first_risk = _it.strip(); break
                            if isinstance(_it, dict):
                                _t = _it.get("title") or _it.get("risk") or _it.get("text")
                                if isinstance(_t, str) and _t.strip():
                                    _first_risk = _t.strip(); break
                    verdict["primary_risk"] = _first_risk
        except Exception as _nrv_e:
            log.warning(
                "run_lead_analyst(%s): narrative composer crashed: %s",
                symbol, _nrv_e,
            )
            canonical = verdict.get("thesis_canonical") or ""
            if canonical:
                verdict["thesis"] = canonical
                verdict["citations"] = []
                verdict["_narrative_source"] = "canonical_template"
            else:
                verdict["_narrative_source"] = "abstained_no_canonical"
                verdict["_narrative_abstain"] = True
            verdict["_narrative_fallback_reason"] = f"exception: {_nrv_e}"

        _ensure_evidence_citations(verdict, symbol)
        completeness_errors = _structured_completeness_errors(verdict)
        if verdict.get("_narrative_abstain"):
            completeness_errors.append("narrative_has_no_valid_fallback")
        if completeness_errors:
            verdict["ok"] = False
            verdict["error"] = "hybrid_lead_analyst_incomplete"
            verdict["_completeness_errors"] = completeness_errors
            return verdict

        # Macro Research Desk — Track A1 (ship-DARK). Apply the regime-
        # conditional scenario tilt to the verdict's bull/base/bear odds.
        # Post-finalize, pre-persist. Behind MACRO_SCENARIO_TILT_ENABLED
        # (default off) — when off this block is a no-op and run_lead_analyst
        # is byte-identical. Never raises: any error logs + leaves the verdict
        # untouched. Provenance is recorded on verdict["_macro_tilt"] for
        # legibility + A/B-ability.
        if MACRO_SCENARIO_TILT_ENABLED:
            try:
                from .macro_scenario_tilt import compute_macro_scenario_tilt
                _pre = verdict.get("scenario_probabilities")
                # run_lead_analyst is US-only today (research_assumptions et al.
                # hardcode region="us"); the macro substrate is region-keyed and
                # defaults to "us" too. Keep the same convention here.
                _tilt = compute_macro_scenario_tilt(
                    scenario_probs=_pre,
                    symbol=symbol,
                    sector=sector,
                    region="us",
                )
                if _tilt.get("applied"):
                    verdict["scenario_probabilities"] = _tilt["tilted"]
                    verdict["_macro_tilt"] = {
                        "pre": _pre,
                        "post": _tilt["tilted"],
                        "delta_bear_pp": _tilt.get("delta_bear_pp"),
                        "rationale": _tilt.get("rationale"),
                        "signals": _tilt.get("signals"),
                    }
                    log.info(
                        "run_lead_analyst(%s): macro scenario tilt applied "
                        "(delta_bear=%+.1fpp) — %s",
                        symbol, _tilt.get("delta_bear_pp") or 0.0,
                        _tilt.get("rationale"),
                    )
            except Exception as _mst_e:
                log.warning(
                    "run_lead_analyst(%s): macro scenario tilt skipped: %s",
                    symbol, _mst_e,
                )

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

        # Record what this run FORECAST, so the DCF can be marked on its own
        # claim rather than on price. A present value predicts no price on a
        # date; revenue compounding and a year-5 margin are what it actually
        # says, and they are checkable against realised fundamentals with no
        # reference to price at all. Written at publish time for the same
        # reason verdicts are sealed then — a forecast recorded after the
        # outcome is not a forecast.
        try:
            from .assumption_ledger import record_forecast_assumptions
            _psa = (verdict.get("_tool_derived") or {}).get("per_scenario_assumptions")
            if not _psa:
                _psa = verdict.get("per_scenario_assumptions")
            _fa_ts = datetime.now(timezone.utc).isoformat()
            record_forecast_assumptions(
                symbol=symbol,
                run_ts=_fa_ts,
                per_scenario_assumptions=_psa,
                model_version="lead_analyst:v1",
            )
            # The price's own base-rate answer, written alongside. This is the
            # naive seat the authored point has to beat (R2 in
            # prereg-expectations-forward-ledger-v1) -- and without it there is
            # nothing to compare against, so a year of runs would resolve into
            # an accuracy number with no counterfactual attached.
            from .assumption_ledger import record_prior_only_baseline
            record_prior_only_baseline(
                symbol=symbol, run_ts=_fa_ts, model_version="lead_analyst:v1",
            )
        except Exception as _fa_e:
            log.warning("run_lead_analyst(%s): assumption ledger failed: %s", symbol, _fa_e)

        # ONE PIPELINE. A symbol that has been analysed but not narrated is
        # half-analysed from the reader's side, and nothing in the system knows
        # it. This was briefly a separate backfill script, which is the same
        # shape as the failure already sitting in this repo -- scenario_triggers
        # held zero rows from July because the thing that filled it was not part
        # of any pipeline and depended on someone remembering.
        #
        # The narration explains the deterministic expectations read, not this
        # run's verdict, so it does not consume anything above. It is cached by
        # card_id, so a re-analysis whose price, kernel and cohort are unchanged
        # costs nothing. Marginal spend against a $1.00-2.60 analysis is ~$0.04.
        #
        # Fully guarded: a narration failure must never fail an analysis that
        # has already been paid for.
        try:
            from .expectations.expectations_narrator import (
                NARRATOR_ENABLED, fetch_cached, narrate, store)
            if NARRATOR_ENABLED:
                from .expectations.expectations_card import build_card, judgment_pack
                from .expectations.claim_typer import type_claims
                _card = build_card(symbol)
                if _card.get("ok") and _card.get("invertible"):
                    _cid = _card.get("card_id") or ""
                    if fetch_cached(symbol, _cid):
                        log.info("run_lead_analyst(%s): narration cached for card %s",
                                 symbol, _cid[:10])
                    else:
                        _cl = (type_claims(symbol, "us") or {}).get("claims") or []
                        _nr = narrate(judgment_pack(_card), _cl)
                        if _nr.get("ok"):
                            store(symbol, _cid, _card.get("kernel_id"), _nr)
                            log.info("run_lead_analyst(%s): narration stored (%d chars)",
                                     symbol, len(_nr["why"]))
                        else:
                            log.info("run_lead_analyst(%s): no narration (%s)",
                                     symbol, _nr.get("reason"))
        except Exception as _nr_e:
            log.warning("run_lead_analyst(%s): narration step failed: %s", symbol, _nr_e)

        # 2026-05-20 Phase B — terminal-success transition. Flips the
        # progress row to status='complete' so the frontend swaps to
        # the full research card on its next poll. No-op when run_id
        # is None (direct/test invocation outside a queue).
        if _la_run_id:
            try:
                from .analyst_progress import mark_complete as _mark_complete
                _mark_complete(_la_run_id)
            except Exception:
                pass

        # 2026-05-20 Phase C.1 — emit an in-app notification so users
        # who navigated away see "Your SYMBOL analysis is ready" in the
        # TopNav bell when they return. user_id is read from the
        # thread-local set by durable_jobs._target.
        try:
            from .notifications import (
                get_current_user_id as _get_uid,
                notify_analyst_run_complete as _notify_complete,
            )
            _uid = _get_uid()
            if _uid:
                _notify_complete(
                    user_id=_uid,
                    symbol=symbol,
                    run_id=_la_run_id,
                    view=verdict.get("view"),
                    conviction_score=verdict.get("conviction_score"),
                )
        except Exception:
            pass

        return verdict

    except LLMError as e:
        log.error("run_lead_analyst(%s): LLM error: %s", symbol, e)
        if _la_run_id:
            try:
                from .analyst_progress import mark_failed as _mark_failed
                _mark_failed(_la_run_id, f"LLM error: {e}")
            except Exception:
                pass
        try:
            from .notifications import (
                get_current_user_id as _get_uid,
                notify_analyst_run_failed as _notify_failed,
            )
            _uid = _get_uid()
            if _uid:
                _notify_failed(user_id=_uid, symbol=symbol, run_id=_la_run_id, reason=str(e))
        except Exception:
            pass
        return _error_verdict(f"LLM error: {e}")
    except Exception as e:
        log.exception("run_lead_analyst(%s): unexpected error: %s", symbol, e)
        if _la_run_id:
            try:
                from .analyst_progress import mark_failed as _mark_failed
                _mark_failed(_la_run_id, f"Unexpected error: {e}")
            except Exception:
                pass
        try:
            from .notifications import (
                get_current_user_id as _get_uid,
                notify_analyst_run_failed as _notify_failed,
            )
            _uid = _get_uid()
            if _uid:
                _notify_failed(user_id=_uid, symbol=symbol, run_id=_la_run_id, reason=str(e))
        except Exception:
            pass
        return _error_verdict(f"Unexpected error: {e}")


def _enrich_llm_usage_with_rejections(
    usage: dict | None, run_overrides: dict | None,
) -> dict | None:
    """Phase Q8c (2026-05-14) — graft rejection counters onto the LLM
    usage dict so they ride alongside cost/token telemetry into
    `checklist_json.llm_usage`. Counters live in `run_overrides` because
    that dict is the natural shared scratchpad between the propose
    handler (which increments) and persist_verdict (which reads).

    Returns the original `usage` dict augmented with two integer fields
    (default 0). When `usage` is None — uncommon, but possible when
    the agentic loop short-circuited before any LLM call — returns a
    dict containing just the counters so the downstream column is
    never null when retries did happen.
    """
    if not isinstance(run_overrides, dict):
        run_overrides = {}
    out = dict(usage) if isinstance(usage, dict) else {}
    out["tier_b_rejections"] = int(run_overrides.get("_tier_b_rejections", 0) or 0)
    # Phase Q8g (2026-05-15) — Tier C citation-value cross-check counter.
    out["tier_c_rejections"] = int(run_overrides.get("_tier_c_rejections", 0) or 0)
    out["propose_rejections_total"] = int(
        run_overrides.get("_propose_rejections_total", 0) or 0
    )
    # Phase Q8d (2026-05-14) — capture the actual rejection details
    # (agent multiple, peer median, deviation %, rationale excerpt) so
    # read-side can decide whether the gate is firing on legitimate
    # overreach vs marginal deviations on quality names. Empty list when
    # no Tier B fires happened (the steady-state expectation).
    _details = run_overrides.get("_tier_b_rejection_details") or []
    if isinstance(_details, list) and _details:
        # Trim each entry's rationale_excerpt to 180 chars so we don't
        # bloat the JSONB column when the agent's rationale runs long.
        out["tier_b_rejection_details"] = [
            {
                **d,
                "rationale_excerpt": str(d.get("rationale_excerpt") or "")[:180],
            }
            for d in _details
            if isinstance(d, dict)
        ]
    # Phase Q8g (2026-05-15) — Tier C rejection details capture.
    # Each entry: scenario, agent_multiple, cited_ranges, violating_ranges,
    # rationale_excerpt, tolerance_pct. Empty when no Tier C fires.
    _tier_c = run_overrides.get("_tier_c_rejection_details") or []
    if isinstance(_tier_c, list) and _tier_c:
        out["tier_c_rejection_details"] = [
            {
                **d,
                "rationale_excerpt": str(d.get("rationale_excerpt") or "")[:180],
            }
            for d in _tier_c
            if isinstance(d, dict)
        ]
    return out if out else None


def _error_verdict(msg: str) -> dict:
    """Return a safe fallback verdict when the agent fails."""
    return {
        "view": "NEUTRAL",
        "conviction_score": 30,
        "thesis": f"Analysis failed: {msg}",
        "methodology_used": ["error_fallback"],
        "bull_cases": [],
        "bear_cases": [],
        "base_cases": [],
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


def _expected_price_with_fallback(verdict: dict) -> float | None:
    """Published headline expected_price, with a blended-ladder fallback.

    On the success path the reconciler computes expected_price from the discrete
    target ladder (bull*target_high + base*target_base + bear*target_low) and
    sets ``verdict["expected_price"]`` — the value the symbol-page hero reads
    (``ck.expected_price``). But NEUTRAL verdicts frequently OMIT the discrete
    ladder (target_low/base/high stay None) while still carrying the blended
    scenario ladder ``per_scenario_blended_prices`` — which the targets are
    REQUIRED to match (finalize 1% tolerance). With no discrete ladder the
    reconciler leaves expected_price None, so the hero renders a BLANK headline
    (observed 2026-06-29 on F and TSM — both NEUTRAL, neither force-accepted).

    Prefer the authoritative value; otherwise prob-weight the blended ladder
    (only when the three legs are present and the probabilities sum to ~1, to
    guard a partial ladder). Returns None when neither is available. This is a
    DISPLAY fallback only — it never re-derives the view, which is already set
    upstream from the same arithmetic. Never raises.
    """
    ep = verdict.get("expected_price")
    if ep is not None:
        try:
            return float(ep)
        except (TypeError, ValueError):
            pass
    blended = verdict.get("per_scenario_blended_prices")
    probs = verdict.get("scenario_probabilities")
    if not isinstance(blended, dict) or not isinstance(probs, dict):
        return None
    try:
        total = 0.0
        wsum = 0.0
        for leg in ("bull", "base", "bear"):
            p = float(probs[leg])
            total += p * float(blended[leg])
            wsum += p
    except (KeyError, TypeError, ValueError):
        return None
    if not (0.9 <= wsum <= 1.1):
        return None
    return round(total, 4)


def _coherent_view(verdict: dict, current_view: str, spot: float | None) -> str:
    """The view that agrees with the resolved headline expected_price.

    The persisted view MUST point the same way as the headline expected_price
    (the system's own decision rule: >+10% POSITIVE / <-10% NEGATIVE / else
    NEUTRAL — see analyst_tools._derive_view). NEUTRAL verdicts that omit the
    discrete target ladder can carry a view that contradicts the blended-ladder
    expected_price — observed TSM: prob-weighted fair value +25% over spot, prose
    "we read TSM as undervalued", 12 Buy / 0 Sell, yet view stuck NEUTRAL because
    the ladder-less reconcile left the view at its NEUTRAL default.

    Returns ``current_view`` UNCHANGED when:
      - there is no resolvable expected_price or spot, OR
      - the expected price is out of a sane band vs spot
        (``[STRESS_SCALE_LO_FRAC, STRESS_SCALE_HI_FRAC]·spot``) — a scale-broken
        or placeholder value (e.g. pre-IPO SPCX's $9.95 vs $153 spot) must NOT
        fabricate a directional view, OR
      - the derived view already equals the current one (idempotent).

    Pure; never raises.
    """
    try:
        ep = _expected_price_with_fallback(verdict)
        s = float(spot) if spot else 0.0
        if ep is None or s <= 0:
            return current_view
        if not (STRESS_SCALE_LO_FRAC * s <= float(ep) <= STRESS_SCALE_HI_FRAC * s):
            return current_view  # scale-broken / placeholder — don't fabricate
        from .analyst_tools import _derive_view
        dv = _derive_view(float(ep), s)
        return dv if dv in ("POSITIVE", "NEUTRAL", "NEGATIVE") else current_view
    except Exception:
        return current_view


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
        "base_cases": verdict.get("base_cases", []),
        "target_upside_pct": None,  # Computed downstream from target_base vs price
        "methodology_used": verdict.get("methodology_used", []),
        # Phase 6.1b: pass through the agent-loop tool-derived diagnostics
        # (sensitivity_analysis from run_tornado_analysis, stress_summary,
        # reverse_dcf). blend_analyst_verdict unpacks these into the
        # checklist on the persistence side.
        "_tool_derived": verdict.get("_tool_derived"),
        "bull_champion": verdict.get("bull_champion"),
        "adversarial_challenge": verdict.get("adversarial_challenge"),
        "_run_price_context": verdict.get("_run_price_context"),
        "_bull_cases_source": verdict.get("_bull_cases_source"),
        "_bear_cases_source": verdict.get("_bear_cases_source"),
        "_case_evidence_provenance": verdict.get("_case_evidence_provenance"),
        "_risks_source": verdict.get("_risks_source"),
        "_catalyst_disposition": verdict.get("_catalyst_disposition"),
        "_citation_disposition": verdict.get("_citation_disposition"),
        "_engine_anchor_stage": verdict.get("_engine_anchor_stage"),
        "_canonical_source": verdict.get("_canonical_source"),
        "_engine_anchor_error": verdict.get("_engine_anchor_error"),
        # Macro Research Desk — Track A1. Pass the scenario-tilt provenance
        # through so blend_analyst_verdict (the batch/read persist path) can
        # route it into checklist.macro_tilt — exactly like _tool_derived
        # above. Without this whitelist entry the `_`-prefixed key is dropped
        # by this mapping and the provenance never reaches thesis_json.
        "_macro_tilt": verdict.get("_macro_tilt"),
        # Phase 7.2 — reconciler fields.
        "scenario_probabilities": verdict.get("scenario_probabilities"),
        "expected_price": _expected_price_with_fallback(verdict),
        "caveats": verdict.get("caveats"),
        "target_low": verdict.get("target_low"),
        "target_base": verdict.get("target_base"),
        "target_high": verdict.get("target_high"),
        # Phase 7.5 scenario pipeline artifacts.
        "per_scenario_assumptions": verdict.get("per_scenario_assumptions"),
        "per_scenario_method_prices": verdict.get("per_scenario_method_prices"),
        "per_scenario_blended_prices": verdict.get("per_scenario_blended_prices"),
        # Kept for comparison and for the Idea Lab's live re-weighting, but
        # no longer what `target_base` reports. See `_pick_primary_method`.
        "primary_method": verdict.get("primary_method"),
        "valuation_range": verdict.get("valuation_range"),
        "run_overrides": verdict.get("run_overrides"),
        "reconciliation_insights": verdict.get("reconciliation_insights"),
        # Phase 7.10 — canonical thesis + reverse_dcf + sensitivity fallbacks.
        "thesis_canonical": verdict.get("thesis_canonical"),
        "reverse_dcf": verdict.get("reverse_dcf"),
        "sensitivity_analysis": verdict.get("sensitivity_analysis"),
        # Phase 7.23 — narrative composer metadata. CRITICAL for the
        # opportunities quality gate + UI contract. Without pass-through
        # here, the analyst.py batch path strips these fields and rows
        # land in DB without `_narrative_source`, making them invisible
        # to the Phase 7.23g opportunity surface.
        "_narrative_source": verdict.get("_narrative_source"),
        "_narrative_model": verdict.get("_narrative_model"),
        "_narrative_fallback_reason": verdict.get("_narrative_fallback_reason"),
        "_thesis_draft_agent": verdict.get("_thesis_draft_agent"),
        "_thesis_finalize_draft": verdict.get("_thesis_finalize_draft"),
        # Phase 7.26/D4 — inline-citation pool used by the composer. Each
        # entry carries {id, kind, label, source_line, source_url} so the
        # frontend CitedProse can render a numbered bibliography. Empty
        # on legacy rows; the UI degrades to plain prose when missing.
        "citations": verdict.get("citations"),
        "available_sources": verdict.get("available_sources"),
        # Evidence Ledger v2 — the rich, numbered per-claim source ledger
        # (excerpt / datapoint / source_name / as_of / provenance_class /
        # trust_tier + working deep link). The API groups this into the three
        # reader-facing buckets and the UI renders SourceCards. None on rows
        # written before the flag was on → API + UI fall back to the legacy
        # pills + citation pool.
        "evidence_ledger_v2": verdict.get("evidence_ledger_v2"),
        # Phase DD2 Tier 4 — pass through LLM cost telemetry. Without this,
        # the analyst.py batch path strips _llm_usage and rows land in DB
        # without checklist_json.llm_usage, making eval_la_cost_per_symbol
        # (G12) skip with "too_few_cost_rows" forever.
        "_llm_usage": verdict.get("_llm_usage"),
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


def _resolve_time_to_catalyst_days(verdict: dict) -> int | None:
    """
    Pick or derive `time_to_catalyst_days` for the SymbolHero NextCatalyst chip.

    Priority:
      1. Agent-authored `verdict.time_to_catalyst_days` (when present + int).
      2. Deterministic fallback computed from `verdict._upcoming_catalysts`
         (threaded onto verdict at the start of `run_lead_analyst`):
         use the soonest `days_out` value across the catalysts list.
      3. None when neither path produces a value (legitimate null —
         no scheduled catalyst within window).

    Audit: 65/111 LA-v2 rows had this field (59%). The 41% gap is a mix of
    legitimate-null cases and agent-skipped cases. Computing deterministically
    closes the agent-skipped subset.
    """
    agent_val = verdict.get("time_to_catalyst_days")
    if isinstance(agent_val, int):
        return agent_val
    catalysts = verdict.get("_upcoming_catalysts") or []
    if not isinstance(catalysts, list) or not catalysts:
        return None
    days_out_values: list[int] = []
    for c in catalysts:
        if not isinstance(c, dict):
            continue
        d = c.get("days_out")
        if isinstance(d, int):
            days_out_values.append(d)
    if not days_out_values:
        return None
    return min(days_out_values)


def _resolve_methodology_used(verdict: dict) -> list[str]:
    """
    Pick or auto-derive `methodology_used` from per_scenario_method_prices.

    Priority:
      1. Agent-authored `verdict.methodology_used` (when non-empty list).
      2. Deterministic auto-derive: walk `per_scenario_method_prices`
         (shape: {bear: {dcf, forward_pe, peer, ...}, base: {...}, bull: {...}})
         and collect unique non-null method keys. Returns sorted list.
      3. Empty list when no scenarios are available.

    Audit: 24/111 LA-v2 rows had this populated (22%). The field is
    currently not consumed by any frontend component, but persisting it
    consistently lets downstream eval/UI work read it without re-running
    the LA. Strictly additive: agent-authored value wins when present.
    """
    agent_val = verdict.get("methodology_used")
    if isinstance(agent_val, list) and agent_val:
        return [str(m) for m in agent_val if m]
    psmp = verdict.get("per_scenario_method_prices") or {}
    if not isinstance(psmp, dict):
        return []
    seen: set[str] = set()
    for scen in ("bear", "base", "bull"):
        bundle = psmp.get(scen) or {}
        if not isinstance(bundle, dict):
            continue
        for method_key, method_val in bundle.items():
            if method_val is None:
                continue
            seen.add(str(method_key))
    return sorted(seen)


def _resolve_risk_reward_ratio(
    verdict: dict, current_price: float | None
) -> float | None:
    """
    Pick or derive the risk_reward_ratio for the VariantPerceptionBanner chip.

    Priority:
      1. Agent-authored `verdict.risk_reward_ratio` (when present and finite).
      2. Deterministic fallback computed from `target_high`, `target_low`,
         and `current_price`: (target_high - price) / (price - target_low).
         Returns None when downside (price - target_low) is non-positive.
      3. None when no scenarios exist — frontend silently omits the chip.

    Audit: 68% of LA-v2 rows had agent-authored ratio. The 32% gap was
    symbols where the agent skipped the field on finalize_report despite
    having complete scenarios. Computing deterministically closes the gap.
    """
    agent_val = verdict.get("risk_reward_ratio")
    try:
        if isinstance(agent_val, (int, float)) and agent_val == agent_val:  # not NaN
            return float(agent_val)
    except (TypeError, ValueError):
        pass
    try:
        tl = verdict.get("target_low")
        th = verdict.get("target_high")
        if tl is None or th is None or current_price is None:
            return None
        tl_f = float(tl)
        th_f = float(th)
        cp_f = float(current_price)
        upside = th_f - cp_f
        downside = cp_f - tl_f
        if downside <= 0 or not (upside == upside):
            return None
        return round(upside / downside, 2)
    except (TypeError, ValueError):
        return None


def _resolve_prob_weighted_rr(
    verdict: dict, current_price: float | None
) -> float | None:
    """Probability-weighted reward/risk ratio (WS4c).

    The range-based `risk_reward_ratio` ((high−price)/(price−low)) measures the
    SPAN of the scenario triad but ignores how LIKELY each tail is. A name with a
    wide bull range but bear-weighted probabilities can show range-rr > 2 while
    the prob-weighted `expected_price` (which actually drives the view) sits
    below spot — the chip then contradicts the verdict.

    This uses the same `scenario_probabilities` + blended prices that produce
    `expected_price`, so the ratio agrees with the view:
        reward = Σ p_s · max(price_s − current, 0)   (expected upside)
        risk   = Σ p_s · max(current − price_s, 0)   (expected downside)
        rr_pw  = reward / risk
    Returns None when probs/prices are missing, fewer than 2 scenarios resolve,
    or expected downside is non-positive (no measurable risk).
    """
    if current_price is None:
        return None
    try:
        cp = float(current_price)
    except (TypeError, ValueError):
        return None
    if cp <= 0:
        return None

    probs = verdict.get("scenario_probabilities")
    if not isinstance(probs, dict):
        return None

    bp = verdict.get("per_scenario_blended_prices")
    bp = bp if isinstance(bp, dict) else {}
    prices = {
        "bull": bp.get("bull") if bp.get("bull") is not None else verdict.get("target_high"),
        "base": bp.get("base") if bp.get("base") is not None else verdict.get("target_base"),
        "bear": bp.get("bear") if bp.get("bear") is not None else verdict.get("target_low"),
    }

    reward = 0.0
    risk = 0.0
    seen = 0
    try:
        for scen in ("bull", "base", "bear"):
            p = probs.get(scen)
            px = prices.get(scen)
            if p is None or px is None:
                continue
            p_f = float(p)
            px_f = float(px)
            if p_f != p_f or px_f != px_f:  # NaN guard
                continue
            diff = px_f - cp
            if diff >= 0:
                reward += p_f * diff
            else:
                risk += p_f * (-diff)
            seen += 1
    except (TypeError, ValueError):
        return None

    if seen < 2 or risk <= 0:
        return None
    return round(reward / risk, 2)


# F11 — how each `_narrative_source` value maps to authorship of the published
# prose. The mapping is the whole point of the field, so it is declared rather
# than inlined, and it is worth being precise about which way round it runs:
#
#   llm_post_reconcile   the narrative COMPOSER (a separate LLM call, grounded in
#                        the evidence ledger) regenerated thesis / why_now /
#                        variant_perception / primary_risk wholesale AFTER
#                        finalize, replacing the agent's draft. This is the normal
#                        production path, and it is machine-composed prose — not
#                        the analyst agent's own reasoning. Labelling it "agent"
#                        (as the first cut did) reported every healthy row as
#                        fully agent-authored, which is exactly the claim F11
#                        exists to stop the artifact making.
#   canonical_template   the composer failed validation; a deterministic template
#                        was used instead. The most machine-authored outcome.
#   agent_draft_fallback composer failed AND no canonical template — the agent's
#                        OWN draft survives to publication. Genuinely agent prose.
#   error_fallback       composer crashed; the agent's draft survives. Same.
#   (absent)             composer never ran. Agent draft.
#
# So the two "fallback" values are the only ones where the words are the agent's,
# which is the reverse of what the names suggest at a glance.
_NARRATIVE_AUTHORSHIP: dict[str, str] = {
    "llm_post_reconcile": "machine:llm_composer",
    "canonical_template": "machine:canonical_template",
    "agent_draft_fallback": "agent",
    "error_fallback": "agent",
}


def summarize_authorship(verdict: dict) -> dict:
    """Which published fields the agent authored, and which the pipeline generated.

    F11. When the agent under-delivers, finalize fills the gaps: caveats from the
    bear tool, a falsifier from the bear case, narrative drivers from the filing
    seed or the modeling frame, and thesis/variant/why_now regenerated wholesale by
    the narrative composer. Each of those leaves a marker — `_narrative_source`,
    per-caveat `signal_source`, `_driver_source` and `_falsifier_source` — but they
    were scattered, so "how much of this Brief is machine-written?" could not be
    answered without joining them by hand.

    Reports rather than blocks. Synthesis is a legitimate degradation path and
    suppressing the row would be worse than labelling it; what is not legitimate is
    generated prose wearing the voice of deliberate analysis. Never raises — an
    observability field must not be able to fail a verdict.
    """
    try:
        if not isinstance(verdict, dict):
            return {}
        narrative_src = verdict.get("_narrative_source")
        caveats = verdict.get("caveats") or []
        synth_caveats = sum(
            1 for c in caveats
            if isinstance(c, dict) and "synthesis" in str(c.get("signal_source") or "")
        )
        fields = {
            "thesis": (
                _NARRATIVE_AUTHORSHIP.get(narrative_src, f"machine:{narrative_src}")
                if narrative_src else "agent"
            ),
            "falsifier": ("machine:" + str(verdict["_falsifier_source"])
                          if verdict.get("_falsifier_source") else "agent"),
            # ANY `_driver_source` means the agent's own drivers were empty or
            # invalid and finalize adopted a substitute — the filing seed
            # (`filing_seed`) or a deterministic build from the modeling frame
            # (`frame_synth`). Both are pipeline authorship, so neither is "agent".
            "narrative_drivers": ("machine:" + str(verdict["_driver_source"])
                                  if verdict.get("_driver_source") else "agent"),
            "caveats": (f"machine:{synth_caveats}_of_{len(caveats)}_synthesized"
                        if synth_caveats else "agent"),
        }
        machine = sorted(k for k, v in fields.items() if v.startswith("machine"))
        return {
            "fields": fields,
            "machine_authored_fields": machine,
            "n_machine_authored": len(machine),
            "fully_agent_authored": not machine,
        }
    except Exception:
        return {}


def _synthesize_caveats_from_adversarial(
    verdict: dict,
) -> list[dict]:
    """
    Defensive fallback for the agent's stubborn refusal to author caveats
    on certain symbols (observed: AMD across 3 retry attempts in a row).
    When `verdict.caveats` is empty but `_tool_derived.adversarial_challenge`
    has items + a strongest_bear_case, synthesize >=2 caveats from those
    sources so the Thesis tab's "Risks to watch" panel always renders.

    Quality is real (filing-cited material the agent already produced via
    `adversarial_challenge`); only the labeling is synthetic. We tag
    `signal_source` = "adversarial_synthesis" so ops + UI can distinguish
    auto-generated from agent-authored caveats.

    Returns [] when no adversarial data is available — caller falls
    through to the agent's empty list. Returns >=2 items when data exists.
    """
    td = verdict.get("_tool_derived") or {}
    if not isinstance(td, dict):
        return []
    ac = td.get("adversarial_challenge") or {}
    if not isinstance(ac, dict):
        return []

    out: list[dict] = []

    # 1) strongest_bear_case as a HIGH-severity caveat
    strongest = ac.get("strongest_bear_case")
    if isinstance(strongest, str) and len(strongest.strip()) > 20:
        out.append({
            "severity": "HIGH",
            "category": "adversarial_strongest_bear",
            "description": strongest.strip()[:300],
            "signal_source": "adversarial_synthesis",
        })

    # 2) Top 2-3 items, each as a MEDIUM-severity caveat
    items = ac.get("items") or []
    if isinstance(items, list):
        for it in items[:3]:
            if not isinstance(it, dict):
                continue
            title = (it.get("title") or "").strip()
            body = (it.get("body") or "").strip()
            category = (it.get("category") or "filing_risk").strip()
            if not body and not title:
                continue
            description = (
                f"{title}: {body[:200]}" if title and body
                else (body[:300] or title)
            )
            out.append({
                "severity": "MEDIUM",
                "category": category,
                "description": description,
                "signal_source": "adversarial_synthesis",
            })
            if len(out) >= 4:
                break

    return out


def _reconcile_stress_summary_scale(
    stress_summary: Any,
    spot: float | None,
    headline: float | None,
) -> Any:
    """Persist-time scale-coherence guard for a verdict's `stress_summary`.

    `run_scenario_stress` persists a *pure single-method DCF* price band
    (`_project_scenario` per scenario). That is a different computation from the
    blended scenario ladder (`per_scenario_blended_prices`) and the published
    headline (`checklist.expected_price`), and for a name where the market
    prices growth / optionality that the GAAP-margin DCF can't capture, the pure
    band collapses far below spot:

      AMD  → min $12.01 / max $14.84 / expected $13.79  (vs $467.51 spot, $537.6 headline)
      AVGO → min $42.24 / max $83.25 / expected $58.44  (vs $414.14 spot, $325.3 headline)

    The blended ladder and headline are correct; only this summary is off. When
    the band's representative price falls outside ``[lo×spot, hi×spot]`` we treat
    it as off-scale and **re-anchor** the absolute price fields to the published
    headline (preserving the band's shape / spread), so the persisted summary is
    coherent with the rest of the verdict. When there is no sane headline to
    anchor to, the broken absolute-price fields are dropped instead (the
    frontend then falls back to its own headline-derived ladder).

    In-scale bands — the other ~13 covered names (NVDA at 121% of spot, KO at
    39%) — are returned **unchanged** (same object, byte-identical). Never raises.

    Returns the (possibly corrected) stress_summary, or the input unchanged when
    it isn't a dict / there's no usable scale reference.
    """
    if not isinstance(stress_summary, dict):
        return stress_summary
    ss = stress_summary

    rep = ss.get("expected_price")
    if rep is None:
        rep = ss.get("mean_price")
    try:
        rep = float(rep) if rep is not None else None
    except (TypeError, ValueError):
        rep = None

    # Scale reference: prefer the persist-time spot, fall back to the spot
    # captured at stress time (`current_price`). Without a reference we cannot
    # assess scale — pass through (matches the frontend `sanePrice` contract).
    try:
        spot_f = float(spot) if spot is not None else None
    except (TypeError, ValueError):
        spot_f = None
    if spot_f is None or spot_f <= 0:
        try:
            _cp = ss.get("current_price")
            spot_f = float(_cp) if _cp is not None else None
        except (TypeError, ValueError):
            spot_f = None

    if rep is None or rep <= 0 or not spot_f or spot_f <= 0:
        return ss

    lo, hi = STRESS_SCALE_LO_FRAC * spot_f, STRESS_SCALE_HI_FRAC * spot_f
    if lo <= rep <= hi:
        return ss  # in-scale — the working names are untouched

    # --- Off-scale band ------------------------------------------------------
    # Anchor to the headline only when the headline is itself sane vs spot;
    # otherwise drop the broken absolute prices (never re-anchor to garbage).
    try:
        anchor = float(headline) if headline is not None else None
    except (TypeError, ValueError):
        anchor = None
    headline_sane = bool(anchor and anchor > 0 and lo <= anchor <= hi)

    fixed = dict(ss)
    fixed["_scale_corrected"] = True
    fixed["_scale_uncorrected_expected_price"] = round(rep, 2)
    _PRICE_KEYS = ("min_price", "max_price", "mean_price", "expected_price")

    if headline_sane:
        factor = anchor / rep
        fixed["_scale_factor"] = round(factor, 4)
        for k in _PRICE_KEYS:
            v = ss.get(k)
            if isinstance(v, (int, float)):
                fixed[k] = round(float(v) * factor, 2)
        # Re-anchoring shifts the band, so any spot-relative legs computed at
        # stress time are stale. Recompute them ONLY when they were present
        # (do not invent a risk/reward leg the original summary lacked).
        if any(k in ss for k in ("upside_pct", "downside_pct", "risk_reward_ratio")):
            bull, bear = fixed.get("max_price"), fixed.get("min_price")
            if isinstance(bull, (int, float)) and isinstance(bear, (int, float)):
                up = (bull - spot_f) / spot_f
                down = (spot_f - bear) / spot_f
                fixed["current_price"] = round(spot_f, 2)
                fixed["upside_pct"] = round(up, 4)
                fixed["downside_pct"] = round(down, 4)
                fixed["risk_reward_ratio"] = round(up / down, 2) if down > 0 else None
    else:
        fixed["_scale_dropped"] = True
        for k in _PRICE_KEYS + ("upside_pct", "downside_pct", "risk_reward_ratio"):
            fixed.pop(k, None)

    return fixed


def persist_verdict(
    symbol: str,
    verdict: dict,
    *,
    sector: str | None = None,
    price: float | None = None,
    region: str = "us",
    conn: Any = None,  # Deprecated — write_research manages its own connection
    model_version: str | None = None,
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

    # Bug 6 — narrative_sensitivity_drivers hard-fail backstop. When the
    # agentic loop burned every retry submitting empty/invalid drivers,
    # `call_claude_agentic` marks the verdict `_finalize_failed=True` /
    # `ok=False`. Skip persistence entirely so the prior `analyst_research`
    # row (with valid drivers) remains the source of truth instead of
    # being overwritten with broken data.
    if verdict.get("_finalize_failed"):
        log.error(
            "persist_verdict(%s): skipping persist — _finalize_failed=True "
            "(reason=%s, retries=%s). Prior row retained.",
            symbol,
            verdict.get("error") or "unknown",
            verdict.get("_finalize_retries"),
        )
        return False

    mapped = map_verdict_to_debate_format(verdict)
    run_ts = datetime.now(timezone.utc)

    view = mapped.get("analyst_view", "NEUTRAL")

    # View↔expected-price coherence enforcement (2026-06-29). Re-derive the
    # persisted view from the SAME resolved expected_price the hero headline uses,
    # so the verdict badge can never contradict its own number (see
    # `_coherent_view`). Idempotent for verdicts already coherent (12/15 covered).
    _cv = _coherent_view(verdict, view, price)
    if _cv != view:
        log.info(
            "persist_verdict(%s): view %s -> %s (coherence with expected_price)",
            symbol, view, _cv,
        )
        verdict["_view_coherence_corrected"] = {"from": view, "to": _cv}
        view = _cv
        if isinstance(mapped, dict):
            mapped["analyst_view"] = _cv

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
    # `canonical_targets` is produced by the DCF tool and still carries the
    # blended-triad note ("target_base anchored to the probability-weighted
    # blend of DCF + Forward P/E + consensus + peer"). Once the finalize
    # backfill re-anchors the triad to one method that note describes
    # something that no longer happened, so restate it rather than persist a
    # description of a retired mechanism.
    if verdict.get("primary_method") and isinstance(_canonical_targets, dict):
        _canonical_targets = dict(_canonical_targets)
        _pm = verdict["primary_method"]
        _canonical_targets["source"] = f"single_method:{_pm}"
        _canonical_targets["note"] = (
            f"Base case from a single method ({_pm}); bull/bear are that same "
            "method's own scenarios. Methods are reported separately rather "
            "than averaged — see valuation_range for the spread between them."
        )
    _triad_source = _td.get("triad_source") if isinstance(_td, dict) else None
    # The finalize backfill re-anchors the triad to one method; its label wins
    # over the tool-derived one, which still reports "blended_multi_method".
    if verdict.get("triad_source"):
        _triad_source = verdict.get("triad_source")

    # Phase 7.5 — pipeline artifacts. The run_overrides dict is surfaced
    # as verdict["run_overrides"] per run_lead_analyst line 481. Extract
    # modeling_frame + reconciliation_insights for the checklist. The
    # per_scenario_assumptions + per_scenario_method_prices +
    # per_scenario_blended_prices travel on the verdict itself (agent
    # echoes them in finalize_report).
    _ro = verdict.get("run_overrides") or {}
    _modeling_frame = _ro.get("modeling_frame") if isinstance(_ro, dict) else None
    _reconciliation_insights = (
        _ro.get("reconciliation_insights") if isinstance(_ro, dict) else None
    )

    # Phase L2 follow-up — narrative_sensitivity bridging.
    # `_handle_finalize_report` writes drivers to `run_overrides[
    # "narrative_sensitivity"]` only when validation passes. Under the
    # agentic loop's force-accept path (retry cap exceeded), the loop
    # bypasses the handler entirely and returns the agent's last
    # `finalize_report` params verbatim — so even if the agent's final
    # attempt carried valid drivers, they never reach run_overrides
    # because the handler was never re-entered.
    #
    # Defensive backstop: when run_overrides lacks
    # `narrative_sensitivity`, attempt to salvage drivers directly from
    # `verdict["narrative_sensitivity_drivers"]` (the params field the
    # agent submitted on its last finalize call). Validate via the same
    # shared helper so we never persist malformed data — if validation
    # fails, fall through to None and the row's checklist marks the
    # field absent (frontend's NarrativeSensitivityChart degrades to
    # the existing "no data yet" state).
    _ns_drivers: list[dict] | None = (
        _ro.get("narrative_sensitivity") if isinstance(_ro, dict) else None
    )
    if not _ns_drivers:
        _last_attempt_drivers = verdict.get("narrative_sensitivity_drivers")
        if isinstance(_last_attempt_drivers, list) and _last_attempt_drivers:
            try:
                from .analyst_tools import _validate_narrative_drivers
                _cleaned, _err = _validate_narrative_drivers(_last_attempt_drivers)
                if _cleaned and not _err:
                    _ns_drivers = _cleaned
                    log.info(
                        "persist_verdict(%s): salvaged %d narrative drivers from "
                        "verdict params (run_overrides was empty — likely "
                        "force-accept path)", symbol, len(_cleaned),
                    )
                else:
                    log.warning(
                        "persist_verdict(%s): could not salvage drivers from "
                        "verdict params (validation: %s)", symbol, _err,
                    )
            except Exception as _ns_e:
                log.debug(
                    "persist_verdict(%s): narrative driver salvage failed: %s",
                    symbol, _ns_e,
                )

    # Diagnostic — when finalize completes cleanly (no retries, no
    # force-accept) but neither path produced narrative drivers, capture
    # enough state to debug the silent miss. AMD has hit this ~8 times
    # since the L2 enforcement landed, and we couldn't tell from the
    # persisted row alone whether (a) the agent skipped the param, (b)
    # validation accepted-then-dropped it, or (c) run_overrides got
    # mutated between handler return and persist. This logs the raw
    # keys without dumping the full verdict (privacy + log-volume).
    if not _ns_drivers and not verdict.get("_finalize_failed"):
        try:
            _ro_keys = sorted(_ro.keys()) if isinstance(_ro, dict) else []
            _verdict_drivers_type = type(
                verdict.get("narrative_sensitivity_drivers")
            ).__name__
            _verdict_drivers_len = (
                len(verdict.get("narrative_sensitivity_drivers"))
                if isinstance(verdict.get("narrative_sensitivity_drivers"), list)
                else None
            )
            log.warning(
                "persist_verdict(%s): narrative_sensitivity missing on clean "
                "finalize. retries=%s reconciliation_forced=%s "
                "run_overrides_keys=%s verdict.narrative_sensitivity_drivers "
                "type=%s len=%s",
                symbol,
                verdict.get("_finalize_retries"),
                verdict.get("_reconciliation_forced"),
                _ro_keys,
                _verdict_drivers_type,
                _verdict_drivers_len,
            )
        except Exception:
            pass

    # Phase 7.10b — fetch sell-side consensus at persist-time so the
    # checklist carries `sell_side_pt` / `sell_side_pt_high` / `_low`
    # fields that the UI's TargetStrip + ThreeViewsPanel + FootballField
    # chart all read. The legacy debate-agent path set these at
    # `analyst.py:4534` but the LA's direct persist_verdict bypassed
    # that. FMP already returns clean values for UBER/TSLA/JPM/GOOGL
    # (verified via probe); the gap was only that they never made it
    # into checklist_json on the LA path. Graceful fallback: if
    # fetch_consensus_signals returns None or raises, fields stay
    # unset and UI shows "—" as before.
    _ss_pt_mean: float | None = None
    _ss_pt_high: float | None = None
    _ss_pt_low: float | None = None
    _ss_dispersion: float | None = None
    _ntm_eps_est: float | None = None
    _ntm_rev_est: float | None = None
    _consensus_signals: dict | None = None
    try:
        from .consensus_engine import fetch_consensus_signals
        _consensus_signals = fetch_consensus_signals(symbol) or None
        if _consensus_signals:
            _ss_pt_mean = _consensus_signals.get("sell_side_pt_mean")
            _ss_pt_high = _consensus_signals.get("sell_side_pt_high")
            _ss_pt_low = _consensus_signals.get("sell_side_pt_low")
            _ss_dispersion = _consensus_signals.get("sell_side_dispersion")
            _ntm_eps_est = _consensus_signals.get("ntm_eps_est")
            _ntm_rev_est = _consensus_signals.get("ntm_rev_est")
            # Phase Q8d-bis follow-up (2026-05-14) — write the NTM EPS
            # to the verdict here, BEFORE the checklist dict is built.
            # The Q8a block below (~line 1900) also writes this field
            # but it runs AFTER the checklist is assembled — so when
            # the checklist read this via verdict.get(), it always got
            # None. The Q8d 6-symbol re-smoke had eps_at_la_run NULL
            # for every row despite the agent finishing cleanly. Fix
            # is ordering: set it on the verdict before the checklist
            # reads it.
            try:
                _eps_at_la_early = float(_ntm_eps_est) if _ntm_eps_est else None
                if _eps_at_la_early and _eps_at_la_early > 0:
                    verdict["consensus_eps_at_la_run"] = round(_eps_at_la_early, 4)
            except (TypeError, ValueError):
                pass
    except Exception as e:
        log.debug("persist_verdict: fetch_consensus_signals(%s) failed: %s", symbol, e)

    checklist = {
        # methodology_used: agent inconsistently authors this (audit: 22%).
        # Auto-derive from per_scenario_method_prices keys when agent skips,
        # so the field is consistently populated for downstream consumers.
        "methodology_used": _resolve_methodology_used(verdict),
        "bull_cases": verdict.get("bull_cases", []),
        "bear_cases": verdict.get("bear_cases", []),
        "base_cases": verdict.get("base_cases", []),
        "catalysts": verdict.get("catalysts", []),
        "quality_adjustment": verdict.get("quality_adjustment", 0),
        "variant_perception": verdict.get("variant_perception"),
        # 2026-05-16 — LA-authored business-quality narrative. Renders on
        # the Quality tab above Trajectory charts. Single source of opinion
        # eliminates drift risk that a separate Haiku synthesis path would
        # introduce. Anchored in the briefing's ## QUALITY TRAJECTORY +
        # ## SEGMENT ECONOMICS blocks (see _build_quality_trajectory_section).
        "quality_narrative": (
            (verdict.get("quality_narrative") or "").strip() or None
        ),
        # risk_reward_ratio: agent computes when scenarios exist (68% audit
        # coverage). When agent skips, derive deterministically from
        # target_low/base/high vs current price so the VariantPerceptionBanner
        # chip always renders.
        "risk_reward_ratio": _resolve_risk_reward_ratio(verdict, price),
        # risk_reward_prob_weighted (WS4c): probability-weighted expected
        # upside / expected downside. Agrees with the prob-weighted view
        # (expected_price), unlike the range-based risk_reward_ratio which
        # can contradict the verdict on bear-weighted names. Frontend
        # prefers this when present and labels the range one explicitly.
        "risk_reward_prob_weighted": _resolve_prob_weighted_rr(verdict, price),
        # WS0 — evidence provenance ledger (independence ratio). Threaded onto
        # the verdict from the briefing; None when the caller didn't compute it.
        "evidence_provenance": verdict.get("_evidence_ledger"),
        # The 6-dimension scorecard, persisted alongside the view that was
        # independently derived from the probability-weighted expected price.
        # Threaded on by finalize_report. Previously the suggestion existed only
        # in an in-memory run_overrides dict and the dimension votes were never
        # written anywhere, so `diverges_from_derived` — whether the vote gate
        # agrees with the derivation at all — could not be measured. None when
        # the agent skipped the scorecard step.
        "scorecard": verdict.get("_scorecard"),
        # F11 — one place that answers "how much of this artifact did the agent
        # actually author?". The individual markers already existed but were
        # scattered across `_narrative_source`, per-caveat `signal_source` and
        # `_driver_source`, so the question was unanswerable without joining them
        # by hand. The Brief's authority rests on the reasoning being real; when
        # parts of it are template, that has to be legible rather than implied.
        "authorship": summarize_authorship(verdict),
        # Did the agent TRY to author a view? It cannot (the field is derived
        # server-side), but the attempt is observability worth keeping.
        "agent_submitted_view": verdict.get("_agent_submitted_view"),
        # time_to_catalyst_days: prefer agent-authored. Fall back to soonest
        # `_upcoming_catalysts[].days_out` (threaded onto verdict at run
        # start so it's available at persist time). Returns None when no
        # scheduled catalysts (legitimate null).
        "time_to_catalyst_days": _resolve_time_to_catalyst_days(verdict),
        # segment_model: Phase 6.1a sum-of-parts. Pulled from
        # `_tool_derived.segment_model` (captured in `_summarize_tool_results`).
        # Drives ValuationTab FootballField + SotpWaterfall panels.
        "segment_model": (verdict.get("_tool_derived") or {}).get("segment_model"),
        # primary_risk: never written to checklist before (audit: 0/111 rows).
        # Agent submits in finalize_report params; the Phase 7.23 narrative
        # composer overwrites with a regenerated version onto
        # verdict["primary_risk"]. Frontend BullBearEvidence + RisksTab read
        # ck.primary_risk — populating closes the systemic gap.
        "primary_risk": (
            (verdict.get("primary_risk") or "").strip() or None
        ),
        # falsifier: the single condition that would invalidate the ENTIRE
        # thesis — renders as the Opportunities card's "Test" slot. Authored by
        # the LA in finalize_report (soft-required; synthesized from the bear
        # case / first risk in _handle_finalize_report when omitted). The read
        # path (analyst._build_idea_payload) prefers checklist.falsifier, then
        # falls back to a monitoring trigger / bear case — so a genuine
        # thesis-breaker now flows through instead of a relabeled risk.
        "falsifier": (
            (verdict.get("falsifier") or "").strip() or None
        ),
        # Phase 7.2 — verdict reconciliation artifacts
        "scenario_probabilities": verdict.get("scenario_probabilities"),
        # Macro Research Desk — Track A1 provenance. The regime-conditional
        # scenario tilt (gated MACRO_SCENARIO_TILT_ENABLED) records how the
        # current regime moved the bull/base/bear odds on the runtime-only
        # key verdict["_macro_tilt"]. Route a durable copy here — the direct
        # persist path bypasses blend_analyst_verdict (which also routes it),
        # so without this the EOG/NVDA-style live re-runs lose the provenance.
        # Shape {pre, post, delta_bear_pp, rationale, signals}; null when the
        # flag is off or no tilt applied. Frontend reads ck.macro_tilt to
        # explain that the odds INCLUDE a macro adjustment (not advice).
        "macro_tilt": (
            verdict.get("_macro_tilt")
            if isinstance(verdict.get("_macro_tilt"), dict)
            else None
        ),
        "expected_price": _expected_price_with_fallback(verdict),
        # Caveats: prefer agent-authored. When empty (the agent stubbornly
        # skips them on certain symbols even with the >=2 reconciler floor),
        # synthesize from adversarial_challenge.items so the Thesis tab
        # "Risks to watch" panel always renders. The synthesis path tags
        # signal_source="adversarial_synthesis" so ops can grep stuck rows.
        "caveats": (
            verdict.get("caveats")
            if (isinstance(verdict.get("caveats"), list) and len(verdict.get("caveats")) >= 2)
            else _synthesize_caveats_from_adversarial(verdict) or verdict.get("caveats") or []
        ),
        "reconciliation_forced": bool(verdict.get("_reconciliation_forced")),
        "reconciliation_errors": verdict.get("_reconciliation_errors") or [],
        "finalize_retries": verdict.get("_finalize_retries", 0),
        # Additive view↔target divergence flag (e.g. NEUTRAL with large
        # probability-weighted upside). Surfaced for transparency; the view is
        # never flipped. null when consistent / guard off.
        "view_target_divergence": verdict.get("_view_target_divergence"),
        # Phase 4 — probability trail: deterministic base rate → analyst tilt →
        # cited evidence. Advisory; null on rows that predate it.
        "probability_trail": verdict.get("_probability_trail"),
        # Phase 7.2b / 7.2c — deterministic triad + source label
        "canonical_targets": _canonical_targets,
        "triad_source": _triad_source,
        # True when the verdict was manufactured rather than analysed — the
        # loop hit its iteration cap or the API errored. Read paths that serve
        # the product refuse these; evals deliberately still see them, because
        # how often this happens is itself a measurement.
        "analysis_degraded": bool(verdict.get("_analysis_degraded")),
        "degraded_reason": verdict.get("_degraded_reason"),
        # Phase 7.5 — scenario pipeline audit fields
        "modeling_frame": _modeling_frame,
        "per_scenario_assumptions": verdict.get("per_scenario_assumptions"),
        "per_scenario_method_prices": verdict.get("per_scenario_method_prices"),
        "per_scenario_blended_prices": verdict.get("per_scenario_blended_prices"),
        # Kept for comparison and for the Idea Lab's live re-weighting, but
        # no longer what `target_base` reports. See `_pick_primary_method`.
        "primary_method": verdict.get("primary_method"),
        "valuation_range": verdict.get("valuation_range"),
        "reconciliation_insights": (
            verdict.get("reconciliation_insights") or _reconciliation_insights
        ),
        # Phase L1 — narrative sensitivity drivers (business-specific tornado).
        # Populated by submit_narrative_sensitivity tool OR finalize_report's
        # required `narrative_sensitivity_drivers` param (Phase L2). Surfaces
        # on the Valuation tab as a tornado chart with named drivers like
        # "Datacenter rev growth FY27" instead of generic DCF inputs. The
        # `_ns_drivers` resolution above prefers run_overrides (handler-write
        # path) and falls back to validating drivers from verdict params
        # (covers the agentic loop's force-accept path).
        "narrative_sensitivity": _ns_drivers,
        # Phase Q8a-followup (2026-05-13) — NTM EPS consensus at LA-run
        # time. Q8d's backtest engine reads this to compute realized
        # forward-PE against a PERIOD-MATCHED EPS basis (price@T+N /
        # eps_at_la_run) instead of dividing by today's EPS estimate
        # (which produced artificially inflated realized PEs for names
        # whose forward estimates have drifted since the LA ran).
        # Falls back to today's eps_est_mean for legacy rows lacking
        # this field.
        "consensus_eps_at_la_run": verdict.get("consensus_eps_at_la_run"),
        # Phase 7.8b — cumulative LLM usage for cost telemetry. Enables
        # SELECT avg((checklist_json->'llm_usage'->>'estimated_cost_usd')::numeric)
        # FROM analyst_research WHERE run_ts > ... — closes the "what's
        # Opus 4.7 actually costing us?" gap.
        #
        # Phase Q8c (2026-05-14) — augment with rejection counters so we
        # can measure how often each validation gate fires in production.
        # `tier_b_rejections` counts peer-median deviation rejections
        # (>25% off peer P/E without a structural-token rationale).
        # `propose_rejections_total` counts ALL propose_scenarios retries
        # (any rule). Both are 0 when the agent's first submission was
        # clean — the steady-state expectation.
        "llm_usage": _enrich_llm_usage_with_rejections(verdict.get("_llm_usage"), _ro),
        # Phase 7.10a — canonical thesis (always attached by
        # _handle_finalize_report) + override-detection metadata.
        # Frontend can use `thesis_canonical` as the deterministic
        # fallback narrative if the Phase 7.23 composer output is absent.
        "thesis_canonical": verdict.get("thesis_canonical"),
        "thesis_rewritten": bool(verdict.get("_thesis_rewritten")),
        "thesis_original": verdict.get("_thesis_original"),
        "forced_view_override": bool(verdict.get("_forced_view_override")),
        # Phase 7.23 — post-reconciliation narrative regeneration metadata.
        # `_narrative_source` = llm_post_reconcile | canonical_template |
        #                       agent_draft_fallback | error_fallback.
        # `_thesis_draft_agent` is the agent's pre-reconciliation draft
        # (kept for audit; never surfaced to UI). `_narrative_model` is
        # the composer model used on the happy path. `_narrative_fallback_reason`
        # is populated when composer did NOT produce prose (explains
        # validation failure or LLM error for ops triage).
        "_narrative_source": verdict.get("_narrative_source"),
        "_narrative_model": verdict.get("_narrative_model"),
        "_narrative_fallback_reason": verdict.get("_narrative_fallback_reason"),
        "_thesis_draft_agent": verdict.get("_thesis_draft_agent"),
        "_thesis_finalize_draft": verdict.get("_thesis_finalize_draft"),
        # Phase 7.26/D4 — inline-citation pool used by the composer. Each
        # entry carries {id, kind, label, source_line, source_url} so the
        # frontend CitedProse can render a numbered bibliography. Empty
        # on legacy rows; the UI degrades to plain prose when missing.
        "citations": verdict.get("citations"),
        # Evidence Ledger v2 — the rich, numbered per-claim source ledger
        # (excerpt / datapoint / source_name / as_of / provenance_class /
        # trust_tier + working deep link). The API groups this into the three
        # reader-facing buckets and the UI renders SourceCards. None on rows
        # written before the flag was on → API + UI fall back to the legacy
        # pills + citation pool.
        "evidence_ledger_v2": verdict.get("evidence_ledger_v2"),
        # Phase 7.10c/d — deterministic finalize-time fallbacks. The LA's
        # direct persist path bypasses blend_analyst_verdict, so we
        # surface these directly from the verdict (attached by
        # _handle_finalize_report when agent didn't call the tools).
        # blend_analyst_verdict retains its own fallback for the
        # debate-agent path (backward-compat).
        "reverse_dcf": (
            (verdict.get("_tool_derived") or {}).get("reverse_dcf")
            or verdict.get("reverse_dcf")
        ),
        "sensitivity_analysis": (
            (verdict.get("_tool_derived") or {}).get("sensitivity_analysis")
            or verdict.get("sensitivity_analysis")
        ),
        # Stress summary — pull from the agent-loop tool diagnostics so the
        # Valuation tab's Scenario Stress panel has data to render. Earlier
        # code path comment claimed blend_analyst_verdict unpacked this,
        # but blend_analyst_verdict only runs on the legacy debate-agent
        # path; the LA's direct persist_verdict bypassed it, leaving
        # stress_summary=None on 100% of LA rows. Mirror the
        # sensitivity_analysis pattern and read from _tool_derived first,
        # fall back to verdict.stress_summary if the agent attached it
        # directly.
        "stress_summary": (
            (verdict.get("_tool_derived") or {}).get("stress_summary")
            or verdict.get("stress_summary")
        ),
        # Bull champion + adversarial challenge — captured by
        # _summarize_tool_results (openai_llm.py:603-620) into verdict._tool_derived.
        # The Phase 7.23 narrative composer regenerates prose so the prompt
        # deprioritized bull_cases/bear_cases as agent-authored params, but
        # the bull_champion/adversarial_challenge tool diagnostics carry
        # filing-cited evidence that the BullBearEvidence frontend renders
        # in preference to plain bull_cases. blend_analyst_verdict
        # (evidence.py:672-680) handles this on the legacy debate path; the
        # LA's direct persist_verdict needs the same copy. Without this,
        # the Thesis tab's Bull/Bear panel renders "Limited coverage" on
        # every recent row despite the agent calling both tools.
        "bull_champion": (verdict.get("_tool_derived") or {}).get("bull_champion"),
        "adversarial_challenge": (verdict.get("_tool_derived") or {}).get("adversarial_challenge"),
        # Phase 7.10b — sell-side consensus for TargetStrip + ThreeViews
        # + FootballField. Legacy analyst.py:4534 sets these; the LA path
        # didn't. FMP already returns values for most symbols.
        "sell_side_pt": _ss_pt_mean,
        "sell_side_pt_high": _ss_pt_high,
        "sell_side_pt_low": _ss_pt_low,
        "sell_side_dispersion": _ss_dispersion,
        "ntm_eps_est": _ntm_eps_est,
        "ntm_rev_est": _ntm_rev_est,
        "consensus": _consensus_signals,
    }

    # Scale-coherence guard (2026-06-29). The run_scenario_stress path persists
    # a pure single-method DCF band that, for names where the market prices
    # growth the GAAP DCF can't capture (AMD, AVGO), collapses ~5-40x below the
    # blended headline. Re-anchor an off-scale band to the published
    # expected_price so the persisted stress_summary is coherent with the rest
    # of the verdict. In-scale bands (the ~13 working names) pass through
    # untouched. Runs before price_distribution (which reads the checklist) and
    # never raises. See `_reconcile_stress_summary_scale`.
    try:
        checklist["stress_summary"] = _reconcile_stress_summary_scale(
            checklist.get("stress_summary"),
            spot=price,
            headline=verdict.get("expected_price"),
        )
    except Exception as _ss_e:
        log.warning(
            "persist_verdict(%s): stress_summary scale guard failed: %s",
            symbol, _ss_e,
        )

    # Phase X — Monte Carlo price distribution. Computes once at finalize
    # from per_scenario_assumptions + per_scenario_blended_prices +
    # scenario_probabilities + sensitivity_analysis already in `checklist`.
    # Returns None for pre-7.5 rows / ETFs / missing inputs — the frontend
    # then falls back to ScenarioBars. Never raises.
    try:
        from .price_distribution import compute_price_distribution
        price_distribution = compute_price_distribution(checklist, price)
        if price_distribution:
            checklist["price_distribution"] = price_distribution
    except Exception as _pd_e:
        log.warning("persist_verdict(%s): price_distribution compute failed: %s",
                    symbol, _pd_e)

    # Each method's valuation, stated separately. The blend of these measured
    # roughly three times the error of its own components (MAPE 1.260 vs
    # 0.464-0.544) and hid the disagreement, which is the part a user cannot
    # get elsewhere. Additive: the existing keys are untouched, so nothing
    # downstream moves until a surface chooses to read this instead.
    try:
        from .valuation_matrix import build_valuation_matrix
        _conn_for_record = None
        try:
            # Local import: this module has no module-scope get_engine (only
            # per-function imports), so a bare reference here would NameError
            # at runtime while parsing cleanly.
            from ..db import get_engine as _get_engine
            _conn_for_record = _get_engine().connect()
        except Exception:
            pass
        try:
            _vm = build_valuation_matrix(checklist, price, conn=_conn_for_record)
            if _vm:
                checklist["valuation_by_method"] = _vm
                # Lifted to the top level so a reader does not have to walk
                # into the matrix for it. This is what replaces the verdict
                # label on the surface; `view` stays computed and persisted
                # untouched, because the sealed-verdict ledger, the conviction
                # backtest and portfolio_strategy all key off it.
                if _vm.get("methods_vs_price"):
                    checklist["methods_vs_price"] = _vm["methods_vs_price"]
        finally:
            if _conn_for_record is not None:
                try:
                    _conn_for_record.close()
                except Exception:
                    pass
    except Exception as _vm_e:
        log.warning("persist_verdict(%s): valuation matrix failed: %s", symbol, _vm_e)

    # Where the chosen assumptions sit in the reference class. Recorded rather
    # than enforced: a top-decile growth assumption may be right, it should
    # simply be visible that it IS top-decile against what comparable companies
    # went on to deliver. Persisting the signed departure is what later makes
    # "did moving away from the base rate pay?" a measurable question.
    try:
        from .base_rate_context import score_assumptions as _score_vs_cohort
        _psa_for_score = (verdict.get("_tool_derived") or {}).get("per_scenario_assumptions") \
            or verdict.get("per_scenario_assumptions") \
            or checklist.get("per_scenario_assumptions")
        if _psa_for_score:
            from ..db import get_engine as _get_eng
            with _get_eng().connect() as _brc_conn:
                _brc = _score_vs_cohort(symbol, _psa_for_score, _brc_conn)
            if _brc:
                checklist["assumptions_vs_cohort"] = _brc
    except Exception as _brc_e:
        log.warning("persist_verdict(%s): cohort scoring failed: %s", symbol, _brc_e)

    # Tier 1 narrative sensitivity: the agent named the business meaning, the
    # tornado measured the impact. Previously the agent supplied both and did
    # the second by formula — five of eight drivers shared one magnitude
    # because all came from the same LARGE x HIGH bucket, price x 0.10 x 0.7.
    try:
        from .narrative_sensitivity import attach_measured_impact, rank_by_measured_impact
        _raw_drivers = checklist.get("narrative_sensitivity")
        if isinstance(_raw_drivers, dict):
            _raw_drivers = _raw_drivers.get("drivers")
        _priced = attach_measured_impact(checklist, _raw_drivers, spot=price)
        if _priced:
            checklist["narrative_sensitivity_priced"] = rank_by_measured_impact(_priced)
    except Exception as _ns_e:
        log.warning("persist_verdict(%s): narrative sensitivity pricing failed: %s",
                    symbol, _ns_e)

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

    # Phase 7.22/F1 defensive guard: 68 historical rows on April 14-15
    # landed in analyst_research with upside_pct > 1.0 (raw percentage form,
    # e.g. GL=14.38 meaning 14.38% — should have been 0.1438). Cause was a
    # one-time LLM output that returned expected_price as a percentage
    # rather than a dollar target. The arithmetic above produces a fraction
    # when inputs are dollars, but if `headline_target` ever comes through
    # as a % (abnormal magnitude vs `price`) the downstream contract breaks
    # catastrophically — the UI renders as "+1438%". Cap with a sanity
    # check: an "upside_pct" > 5.0 (i.e. >500% upside) for a public equity
    # is essentially always a unit bug, not a valid prediction. Log + null
    # rather than persist the poison value.
    if upside_pct is not None and (upside_pct > 5.0 or upside_pct < -5.0):
        log.warning(
            "persist_verdict: rejecting suspicious upside_pct=%s for %s "
            "(price=%s headline_target=%s) — likely unit mismatch",
            upside_pct, symbol, price, headline_target,
        )
        upside_pct = None

    # Price snapshot
    #
    # Phase Q7b (2026-05-13) — the `price` arg comes from
    # `screen_results.price` (weekly screener output) via the batch
    # script. That can be days-to-weeks stale. Before persisting the
    # snapshot, force-refresh `market_price_daily` then re-fetch the
    # live close. Falls back to the passed-in `price` if the refresh
    # path fails (provider outage / rate limit), so behavior is
    # strictly additive — never NULLs out a value we had.
    refreshed_price = price
    try:
        from .pipeline_orchestrator import ensure_fresh
        ensure_fresh(symbol, sources=["price"], region=region or "us")
    except Exception as _pf_e:
        log.debug("persist_verdict(%s): pre-snapshot ensure_fresh failed: %s",
                  symbol, _pf_e)
    try:
        from ..data import market_data as _md
        ps_obj = _md.fetch_price_snapshot(
            symbol, region=region, max_stored_age_hours=4,
            allow_stale_store_fallback=True,
        )
        if ps_obj and getattr(ps_obj, "price", None):
            refreshed_price = float(ps_obj.price)
            if price and abs(refreshed_price - price) / max(price, 1e-6) > 0.02:
                log.info(
                    "persist_verdict(%s): refreshed snapshot price %.2f → %.2f (drift %.1f%%)",
                    symbol, float(price), refreshed_price,
                    (refreshed_price - price) / price * 100,
                )
    except Exception as _ps_e:
        log.debug("persist_verdict(%s): fetch_price_snapshot failed: %s",
                  symbol, _ps_e)

    price_snapshot = {"price": refreshed_price} if refreshed_price else None
    # Surface the refresh provenance so future audits can distinguish
    # snapshots captured via the Q7b path from older ones.
    if price_snapshot is not None:
        price_snapshot["_refreshed_at_persist"] = True

    # Phase Q8a (2026-05-13) — annotate per-scenario forward_pe blocks
    # with the actual current market forward-P/E so post-hoc audits
    # (and the Q8d backtest engine) can compare agent choice vs market
    # without re-querying consensus_estimates. Strictly additive —
    # never alters the agent's chosen `multiple`, only adds two new
    # keys per scenario's forward_pe block:
    #   - market_multiple_at_persist : float | None
    #   - divergence_pct             : float | None  (signed; agent − market)
    #
    # Phase Q8a-followup (2026-05-13) — also persist `consensus_eps_at_la_run`
    # at the row level so the Q8d backtest engine can use a PERIOD-
    # MATCHED EPS basis when computing realized PE. Without this, the
    # backtest divides realized price by *today's* EPS estimate, which
    # produces artificially inflated "realized multiples" for names
    # whose forward EPS has drifted since the LA ran (TSLA being the
    # canonical case — 65× agent base scored 1/5 partly because today's
    # hammered-down EPS made the realized PE look like 229×).
    #
    # `pe_fwd_consensus` is the aggregate sell-side estimate from
    # consensus_estimates; if it's None (sparse coverage), the
    # annotations are skipped gracefully and the audit just records
    # `market_multiple_at_persist=None`.
    try:
        from .consensus_engine import fetch_consensus_signals
        _consensus = fetch_consensus_signals(symbol) or {}
        _market_pe = _consensus.get("pe_fwd_consensus")
        _eps_at_la = _consensus.get("ntm_eps_est") or _consensus.get("eps_est_mean")
        _psa = verdict.get("per_scenario_assumptions") or {}
        if _market_pe and isinstance(_psa, dict):
            try:
                _market_pe = float(_market_pe)
            except (TypeError, ValueError):
                _market_pe = None
            if _market_pe and _market_pe > 0:
                for _scen_name in ("bear", "base", "bull"):
                    _scen = _psa.get(_scen_name)
                    if not isinstance(_scen, dict):
                        continue
                    _fpe = _scen.get("forward_pe")
                    if not isinstance(_fpe, dict):
                        continue
                    _fpe["market_multiple_at_persist"] = _market_pe
                    _mult = _fpe.get("multiple")
                    if _mult is not None:
                        try:
                            _fpe["divergence_pct"] = round(
                                (float(_mult) - _market_pe) / _market_pe, 4,
                            )
                        except (TypeError, ValueError, ZeroDivisionError):
                            _fpe["divergence_pct"] = None
                    else:
                        _fpe["divergence_pct"] = None
        # Phase Q8d-bis follow-up (2026-05-14) — the verdict-level
        # `consensus_eps_at_la_run` write that used to live here was
        # MOVED to the earlier fetch_consensus_signals block (~line
        # 1570) so the checklist dict picks it up. Leaving the
        # per-scenario `market_multiple_at_persist` / `divergence_pct`
        # annotations above intact — those write to per_scenario_
        # assumptions which is on the verdict object directly and is
        # mutated in place during persist.
    except Exception as _q8a_e:
        # Non-fatal; the agent's chosen multiple still persists. Q8d
        # backtest will handle missing `market_multiple_at_persist` as
        # graceful absence on its read side.
        log.debug("persist_verdict(%s): Q8a market-PE annotation failed: %s",
                  symbol, _q8a_e)

    # write_research() manages its own connection via get_engine().begin()
    # (auto-commits on success, auto-rollbacks on error).
    # No external conn needed — previous code created an unused connection.
    # user_id='default' matches the batch path (analyst.py:_write_research
    # uses scope_user_id='default' for universe runs) so the reader filter
    # `WHERE user_id = 'default'` catches these rows. Passing None wrote
    # user_id=NULL which the reader's equality filter silently skipped.
    try:
        # A run that skipped the mandatory sequence still finalises, still
        # carries a view and a conviction, and — because every read path takes
        # the newest row — SHADOWS a complete run. Measured: MSFT's 08-28 run
        # (21,878 bytes, no variant_perception, no adversarial/bull challenge,
        # no stress) superseded its 08-27 run (73,665 bytes, all present), and
        # the product served the smaller one with no signal anywhere.
        try:
            from .analyst_modules.run_completeness import may_supersede
            from ..db import get_engine as _ge
            with _ge().connect() as _cc:
                _sup = may_supersede(
                    _cc, symbol, region,
                    model_version or LEAD_ANALYST_MODEL_VERSION, checklist)
            if not _sup.get("allowed"):
                return {
                    "ok": False,
                    "symbol": symbol,
                    "skipped_persist": "incomplete_run_would_shadow_complete",
                    "missing": _sup.get("missing"),
                    "kept_id": _sup.get("shadowed_id"),
                }
        except Exception as _sup_e:
            log.debug("supersede guard(%s) skipped: %s", symbol, _sup_e)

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
            model_version=model_version or LEAD_ANALYST_MODEL_VERSION,
            insight=verdict.get("explanation_short"),
            sanitize_pg_text=_sanitize_text,
            sanitize_obj=_json_safe,
            json_safe=_json_safe,
            safe_float=_safe_float,
            valuation_rank=verdict.get("valuation_rank"),
            # The required-path percentile, read from the deterministic
            # inversion rather than from anything the model authored. Fully
            # guarded: a missing expectations read must not fail a persist.
            **_required_path_fields(symbol),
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
