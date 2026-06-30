"""Assumptions Researcher — Haiku pre-flight agent (Level 3).

Runs before the Lead Analyst tool loop. Gathers the company's structured
signals (last earnings sentiment, peer comps, consensus estimates,
current Level-1 baseline, sector-level macro) and asks Haiku for a
calibrated packet: growth / margin trajectory / exit multiple / WACC
inputs, each with a short rationale and citation.

The packet is:
  1. Pydantic-validated (strict schema — invalid JSON → fall back to
     Level-1 baseline, never blow up the run).
  2. Cached on `symbol_assumptions.research_packet_json` for 48h so we
     don't pay Haiku cost on every Lead Analyst invocation.
  3. Flat-mapped into the `run_overrides` dict shape used by the Level-2
     handler, so the Lead Analyst sees the packet's values with
     run-override precedence from the first `run_custom_dcf` call.

Feature-gated by ASSUMPTIONS_RESEARCHER_ENABLED (default off). When off,
`research_assumptions()` returns `{"ok": True, "skipped": True, ...}`.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Feature gate + model selection
# ---------------------------------------------------------------------------

ASSUMPTIONS_RESEARCHER_ENABLED = os.getenv(
    "ASSUMPTIONS_RESEARCHER_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Sonnet by default. R1 (2026-05-22): Haiku-4-5 cannot reliably fill the
# nested multi-block packet for large-context names — it emits only `growth`
# and stops (partial-packet bug, ~40% valid even after terse-prompt + truncation
# fixes). Sonnet completes the full packet 100% on the hard set. The researcher
# is a single structured call (no tool loop) cached 48h, so the cost delta is
# modest (~$0.05-0.10/symbol vs Haiku's ~$0.01) and buys the realism the
# calibration is meant to provide. Override via env if a cheaper model proves
# sufficient after a future prompt/schema refactor.
ASSUMPTIONS_RESEARCHER_MODEL = os.getenv(
    "ASSUMPTIONS_RESEARCHER_MODEL", "claude-sonnet-4-6"
)

# Regenerate the packet if it's older than this. 48h balances recency vs cost.
_PACKET_CACHE_TTL = timedelta(hours=int(os.getenv("ASSUMPTIONS_RESEARCHER_TTL_HOURS", "48")))


# ---------------------------------------------------------------------------
# Sector-level long-run GDP outlook (small constant map)
# ---------------------------------------------------------------------------
# These anchor bear-case / terminal-growth reasoning when the company's own
# history is ambiguous. Values are approximate long-run nominal growth for
# the sector's primary end-market, in decimal (0.04 = 4%).
#
# NB: these are *anchors*, not forecasts — Haiku reads them alongside
# company-specific signals and picks a reasonable terminal growth.
_SECTOR_GDP_OUTLOOK: dict[str, float] = {
    "Technology":             0.055,  # cloud + AI software > nominal GDP
    "Communication Services": 0.040,
    "Consumer Discretionary": 0.035,
    "Consumer Staples":       0.030,
    "Health Care":            0.045,
    "Financials":             0.035,
    "Industrials":            0.035,
    "Energy":                 0.025,
    "Materials":              0.030,
    "Real Estate":            0.035,
    "Utilities":              0.025,
}
_DEFAULT_GDP_OUTLOOK = 0.035  # nominal US GDP long-run consensus


# ---------------------------------------------------------------------------
# Phase 3 — industry-anchored terminal-growth lookup.
#
# When `industry_outlook` (Phase 2) has a fresh, confident view for the
# symbol's industry, prefer its `demand_growth_3y` over the static sector
# map. Falls back gracefully:
#   - `INDUSTRY_ANCHOR_ENABLED=false` → static map only (env off-switch)
#   - no industry resolved → static map
#   - no industry_outlook row → static map
#   - row stale (> _ANCHOR_FRESHNESS_DAYS) → static map
#   - row low confidence (< _ANCHOR_MIN_CONFIDENCE) → static map
#
# The static map is intentionally retained as the rollback path. Annotates
# `ctx["sector_gdp_outlook_source"]` so the researcher prompt can cite
# whether the anchor came from the industry view or the fallback.
# ---------------------------------------------------------------------------

INDUSTRY_ANCHOR_ENABLED = os.getenv(
    "INDUSTRY_ANCHOR_ENABLED", "1"
).lower() in ("1", "true", "yes")
_ANCHOR_FRESHNESS_DAYS = int(os.getenv("INDUSTRY_ANCHOR_FRESHNESS_DAYS", "120"))
_ANCHOR_MIN_CONFIDENCE = float(os.getenv("INDUSTRY_ANCHOR_MIN_CONFIDENCE", "0.4"))


def _lookup_industry_growth_anchor(
    symbol: str,
    sector: str | None,
    *,
    conn,
) -> tuple[float, str, dict[str, Any]]:
    """Return (anchor_value, source_label, metadata).

    source_label ∈ {"industry_outlook", "fallback_static_map", "fallback_default"}.
    Never raises; always returns a usable anchor. metadata carries the
    industry name + confidence + as_of_date when source is the outlook,
    so the prompt can cite specific evidence.
    """
    if not INDUSTRY_ANCHOR_ENABLED:
        return _static_anchor(sector)

    try:
        row = conn.execute(text("""
            SELECT io.demand_growth_3y, io.confidence_score, io.industry, io.as_of_date
            FROM analyst_research ar
            JOIN industry_outlook io ON io.industry = ar.industry
            WHERE ar.symbol = :sym
              AND ar.industry IS NOT NULL
              AND io.demand_growth_3y IS NOT NULL
            ORDER BY io.as_of_date DESC
            LIMIT 1
        """), {"sym": symbol}).fetchone()
    except Exception as e:
        log.debug("industry anchor lookup(%s) failed: %s", symbol, e)
        return _static_anchor(sector)

    if not row:
        return _static_anchor(sector)

    try:
        dg3y = float(row[0])
        confidence = float(row[1] or 0.0)
        industry = str(row[2])
        as_of_date = str(row[3])
    except (TypeError, ValueError) as e:
        log.debug("industry anchor parse(%s) failed: %s", symbol, e)
        return _static_anchor(sector)

    if confidence < _ANCHOR_MIN_CONFIDENCE:
        return _static_anchor(sector, low_conf_industry=industry, low_conf_value=confidence)

    # Freshness check — the as_of_date is a YYYY-MM-DD string.
    try:
        as_of = datetime.strptime(as_of_date, "%Y-%m-%d").date()
        age_days = (datetime.now(tz=timezone.utc).date() - as_of).days
    except Exception:
        age_days = None
    if age_days is not None and age_days > _ANCHOR_FRESHNESS_DAYS:
        return _static_anchor(sector, stale_industry=industry, stale_age_days=age_days)

    return (
        dg3y,
        "industry_outlook",
        {
            "industry": industry,
            "as_of_date": as_of_date,
            "confidence_score": confidence,
            "age_days": age_days,
        },
    )


def _static_anchor(
    sector: str | None,
    **meta_extras: Any,
) -> tuple[float, str, dict[str, Any]]:
    """Static `_SECTOR_GDP_OUTLOOK` anchor — the rollback path."""
    if sector and sector in _SECTOR_GDP_OUTLOOK:
        return (
            _SECTOR_GDP_OUTLOOK[sector],
            "fallback_static_map",
            {"sector": sector, **meta_extras},
        )
    return (
        _DEFAULT_GDP_OUTLOOK,
        "fallback_default",
        {"sector": sector, **meta_extras},
    )


# ---------------------------------------------------------------------------
# Packet schema (Pydantic-validated — strict)
# ---------------------------------------------------------------------------

def _build_packet_validator():
    """Build a Pydantic model for the expected Haiku output. Lazy import so
    we only pay the cost when the researcher actually runs."""
    from pydantic import BaseModel, Field, ValidationError

    class GrowthBlock(BaseModel):
        base: float = Field(..., ge=-0.30, le=0.80, description="5y revenue CAGR base case")
        bull: float = Field(..., ge=-0.20, le=1.00)
        bear: float = Field(..., ge=-0.50, le=0.50)
        rationale: str = Field(..., min_length=1, max_length=1200)
        citations: list[str] = Field(default_factory=list)

    class MarginBlock(BaseModel):
        # Floor aligned with GrowthBlock.bear (ge=-0.50). −50% accommodates
        # legitimate deeply-negative-margin growth names (RBLX ops margin
        # ≈ −25%, LCID ≈ −120% but clamped; early-stage SaaS). The prior
        # −0.20 floor blocked the Haiku researcher on validate-reject for
        # these symbols even though the DCF downstream handled them fine.
        start: float = Field(..., ge=-0.50, le=0.90, description="Year-0 EBITDA margin")
        y5: float = Field(..., ge=-0.50, le=0.90, description="Year-5 EBITDA margin")
        rationale: str = Field(..., min_length=1, max_length=1200)

    class ExitMultipleBlock(BaseModel):
        # Optional: Haiku returns null when peer comps are unavailable —
        # downstream `packet_to_run_overrides._emit` already skips None.
        # ge=0.5: financials can have sub-1× EV/EBITDA multiples
        value: float | None = Field(default=None, ge=0.5, le=80.0, description="EV/EBITDA at year 5")
        # peer_median can legitimately exceed 80× for high-growth sectors
        # (AMZN peers trade at 190× EV/EBITDA). Upper bound is generous.
        peer_median: float | None = Field(default=None, ge=1.0, le=500.0)
        premium_discount_rationale: str = Field(..., min_length=1, max_length=600)

    class WaccBlock(BaseModel):
        # These are Optional because the Level-1 baseline can legitimately
        # pass `wacc.risk_free=None` (forward_model reads its own module
        # global) and we want the researcher packet to validate in that case
        # rather than fall back to {"ok": False, "error": "validation_failed"}.
        # Downstream consumers (`packet_to_run_overrides`) already skip None
        # values, so the override layer is unaffected.
        risk_free: float | None = Field(default=None, ge=0.0, le=0.12)
        beta: float | None = Field(default=None, ge=0.0, le=3.5)
        cost_of_debt: float | None = Field(default=None, ge=0.0, le=0.25)
        erp_override: float | None = Field(default=None, ge=0.02, le=0.15)
        rationale: str = Field(..., min_length=1, max_length=600)

    class ScenarioProbabilities(BaseModel):
        """Phase 5c: explicit probability weights for bull/base/bear
        scenarios. Downstream DCF blend uses these instead of the
        default equal-weight 1/3-1/3-1/3. Researcher emits these when
        it has evidence; otherwise the researcher can omit and the
        downstream layer applies the 25/50/25 prior."""
        bull: float = Field(default=0.25, ge=0.0, le=1.0)
        base: float = Field(default=0.50, ge=0.0, le=1.0)
        bear: float = Field(default=0.25, ge=0.0, le=1.0)
        rationale: str = Field(default="default prior (no strong signal)", min_length=1, max_length=600)

    class AssumptionsPacket(BaseModel):
        symbol: str
        growth: GrowthBlock
        margin: MarginBlock
        # Optional: Haiku sometimes returns null for the entire block
        # (e.g. BAC where EV/EBITDA is not meaningful for banks).
        exit_multiple: ExitMultipleBlock | None = None
        # Optional: Haiku may return null for terminal-growth when the
        # symbol is early-stage / high-growth and a perpetuity assumption
        # doesn't apply. `_emit` in packet_to_run_overrides skips None.
        terminal_growth: float | None = Field(default=None, ge=0.0, le=0.06)
        wacc: WaccBlock
        # Phase 5c: optional scenario probability weights. When present,
        # the DCF blend layer uses them; when absent (legacy packets),
        # the 25/50/25 prior applies.
        scenario_probabilities: ScenarioProbabilities | None = None
        flags: list[str] = Field(default_factory=list, description="e.g. post-earnings-beat")
        generated_at: str
        model: str

    return AssumptionsPacket, ValidationError


# ---------------------------------------------------------------------------
# Context gathering — read-only, no new API calls
# ---------------------------------------------------------------------------

def _gather_context(symbol: str, region: str, conn) -> dict[str, Any]:
    """Pull whatever structured signals we have on the symbol. Returns a dict
    shaped for a compact markdown render in the Haiku prompt.

    Each sub-fetch is best-effort — a missing signal doesn't break the packet,
    but it does reduce the packet's eventual confidence."""
    ctx: dict[str, Any] = {"symbol": symbol, "region": region}

    # 1. Current Level-1 baseline (or None)
    try:
        from .assumption_calibrator import load_symbol_assumptions
        ctx["baseline"] = load_symbol_assumptions(symbol, region=region, conn=conn)
    except Exception as e:
        log.debug("researcher gather baseline(%s): %s", symbol, e)
        ctx["baseline"] = None

    # 2. Enrichment — beta, margin, ROE, sector
    try:
        from .symbol_enrichment import get_enriched_symbols
        enriched = get_enriched_symbols([symbol]) or []
        ctx["enrichment"] = enriched[0] if enriched else None
    except Exception as e:
        log.debug("researcher gather enrichment(%s): %s", symbol, e)
        ctx["enrichment"] = None

    # 3. Peer comps
    try:
        from .comps_engine import fetch_comps
        ctx["comps"] = fetch_comps(symbol)
    except Exception as e:
        log.debug("researcher gather comps(%s): %s", symbol, e)
        ctx["comps"] = None

    # 4. Consensus estimates
    try:
        from .consensus_engine import fetch_consensus_signals
        ctx["consensus"] = fetch_consensus_signals(symbol)
    except Exception as e:
        log.debug("researcher gather consensus(%s): %s", symbol, e)
        ctx["consensus"] = None

    # 5. Filing sentiment (management tone + guidance + key themes)
    try:
        from .filing_sentiment import fetch_filing_sentiment
        ctx["filing_sentiment"] = fetch_filing_sentiment(symbol)
    except Exception as e:
        log.debug("researcher gather filing_sentiment(%s): %s", symbol, e)
        ctx["filing_sentiment"] = None

    # 6. Item 1A forward risks (structured, Haiku-extracted)
    # Gated behind RISK_FACTORS_ENABLED — if disabled or no row exists,
    # quietly omits the risk section from the Haiku context. Legacy
    # calibration behavior is preserved.
    try:
        from .risk_factors_engine import get_latest_risks, RISK_FACTORS_ENABLED
        if RISK_FACTORS_ENABLED:
            ctx["forward_risks"] = get_latest_risks(symbol)
        else:
            ctx["forward_risks"] = None
    except Exception as e:
        log.debug("researcher gather forward_risks(%s): %s", symbol, e)
        ctx["forward_risks"] = None

    # 7. Latest earnings-call transcript signals (Haiku-extracted)
    # Gated behind TRANSCRIPTS_ENABLED; also silently skips when
    # no transcript is ingested yet (new symbol, provider miss).
    try:
        from .transcript_extraction import (
            get_latest_transcript_signals,
            TRANSCRIPTS_ENABLED,
        )
        if TRANSCRIPTS_ENABLED:
            ctx["transcript_signals"] = get_latest_transcript_signals(symbol)
        else:
            ctx["transcript_signals"] = None
    except Exception as e:
        log.debug("researcher gather transcript_signals(%s): %s", symbol, e)
        ctx["transcript_signals"] = None

    # 7c. Phase 6.1f — multi-quarter guidance trajectory.
    # Reads up to 4 quarters of forward_guidance.revenue_direction from
    # earnings_transcript_signals to detect durable patterns ("3 of last 4
    # raises" → bull bias even when the most recent quarter is mixed).
    # Empty/insufficient when transcript backfill hasn't run yet — no-op.
    try:
        from .transcript_extraction import get_guidance_trajectory
        ctx["guidance_trajectory"] = get_guidance_trajectory(symbol, n_quarters=4)
    except Exception as e:
        log.debug("researcher gather guidance_trajectory(%s): %s", symbol, e)
        ctx["guidance_trajectory"] = None

    # 7b. Item 7 MD&A structured opportunities (Phase 2 engine; safe
    # no-op if the engine module hasn't shipped yet — the import will
    # fail and we fall through. This lets Phase 1 ship before Phase 2
    # exists, and Phase 2 lights up automatically on deploy.)
    try:
        from .opportunities_engine import get_latest_opportunities, OPPORTUNITIES_ENABLED
        if OPPORTUNITIES_ENABLED:
            ctx["forward_opportunities"] = get_latest_opportunities(symbol)
        else:
            ctx["forward_opportunities"] = None
    except ImportError:
        ctx["forward_opportunities"] = None
    except Exception as e:
        log.debug("researcher gather forward_opportunities(%s): %s", symbol, e)
        ctx["forward_opportunities"] = None

    # 8. Sector GDP anchor
    sector = None
    if ctx.get("enrichment"):
        sector = ctx["enrichment"].get("sector")
    if not sector and ctx.get("baseline"):
        # baseline doesn't carry sector directly; fall back to None
        pass
    ctx["sector"] = sector
    # Phase 3 — industry-anchored terminal growth (with safe fallback).
    anchor_value, anchor_source, anchor_meta = _lookup_industry_growth_anchor(
        symbol, sector, conn=conn,
    )
    ctx["sector_gdp_outlook"] = anchor_value
    ctx["sector_gdp_outlook_source"] = anchor_source
    ctx["sector_gdp_outlook_meta"] = anchor_meta

    # 9. Phase 6.1c — deterministic consensus-delta suppression.
    # Mark each risk/opportunity item with `_skipped_due_to_consensus=true`
    # when both:
    #   (a) item.consensus_priced_in is true, AND
    #   (b) consensus.revision_momentum_90d aligns with the item's direction
    #       (bear/risks: revision < -3%, bull/opportunities: revision > +3%)
    # This is plumbing only — the LLM no longer decides whether to suppress;
    # it just respects the flag. Removes one calibration variable.
    _annotate_consensus_suppression(ctx)

    return ctx


def _annotate_consensus_suppression(ctx: dict[str, Any]) -> None:
    """Phase 6.1c: tag risk/opportunity items as suppressed when consensus
    has already absorbed them. Mutates `ctx` in place. Safe no-op when
    consensus or item structures are missing.
    """
    consensus = ctx.get("consensus") or {}
    rev_mom = consensus.get("revision_momentum_90d")
    try:
        rev_mom = float(rev_mom) if rev_mom is not None else None
    except (TypeError, ValueError):
        rev_mom = None
    # Without revision momentum we can't decide alignment; leave items alone.
    if rev_mom is None:
        return

    # Risks (bear): suppress when revision_momentum_90d < -3 AND priced_in.
    if rev_mom < -3.0:
        risks = ctx.get("forward_risks") or {}
        for cat, items in risks.items():
            if not isinstance(items, list):
                continue
            for it in items:
                if isinstance(it, dict) and it.get("consensus_priced_in") is True:
                    it["_skipped_due_to_consensus"] = True

    # Opportunities (bull): suppress when revision_momentum_90d > +3 AND priced_in.
    if rev_mom > 3.0:
        opps = ctx.get("forward_opportunities") or {}
        for cat, items in opps.items():
            if not isinstance(items, list):
                continue
            for it in items:
                if isinstance(it, dict) and it.get("consensus_priced_in") is True:
                    it["_skipped_due_to_consensus"] = True


def _render_context_for_prompt(ctx: dict[str, Any]) -> str:
    """Format the gathered context as a compact markdown block for Haiku."""
    parts = [f"# Context for {ctx['symbol']} ({ctx.get('sector') or 'Unknown sector'})"]

    b = ctx.get("baseline")
    if b:
        # Render WACC inputs conditionally — any field can legitimately be
        # None (e.g. wacc_risk_free falls through to forward_model's module
        # global). Emitting `beta=None` literally in the prompt either makes
        # Haiku echo `None` back (Pydantic-invalid) or forces a hallucination.
        rf = b.get("wacc_risk_free")
        bt = b.get("wacc_beta")
        cod = b.get("wacc_cost_of_debt")
        wacc_bits: list[str] = []
        if rf is not None:
            wacc_bits.append(f"wacc_risk_free={rf}")
        if bt is not None:
            wacc_bits.append(f"wacc_beta={bt}")
        if cod is not None:
            wacc_bits.append(f"wacc_cost_of_debt={cod}")
        if wacc_bits:
            wacc_line = "- " + ", ".join(wacc_bits)
        else:
            wacc_line = (
                "- wacc: baseline incomplete — propose values from peer/sector "
                "benchmarks, staying within the documented bounds."
            )
        parts.append(
            "## Level-1 deterministic baseline (start here, iterate)\n"
            f"- growth_base={b.get('growth_base')}, growth_bull={b.get('growth_bull')}, "
            f"growth_bear={b.get('growth_bear')}\n"
            f"- margin_start={b.get('margin_start')}, margin_y5={b.get('margin_y5')}\n"
            f"- exit_multiple={b.get('exit_multiple')}, "
            f"terminal_growth={b.get('terminal_growth')}\n"
            f"{wacc_line}\n"
            f"- confidence={b.get('confidence')}"
        )
    else:
        parts.append("## Level-1 baseline: not yet calibrated — propose from first principles")

    e = ctx.get("enrichment") or {}
    if e:
        parts.append(
            "## Enrichment\n"
            f"- beta={e.get('beta')}, ebitda_margin={e.get('ebitda_margin')}\n"
            f"- rev_cagr_3y={e.get('rev_cagr_3y')}, roe={e.get('roe')}"
        )

    c = ctx.get("comps") or {}
    if c:
        pm = c.get("peer_median_multiples") or {}
        if pm:
            parts.append(
                "## Peer median multiples\n"
                f"- EV/EBITDA={pm.get('ev_ebitda')}, P/E={pm.get('pe')}, "
                f"EV/Revenue={pm.get('ev_revenue')}"
            )

    k = ctx.get("consensus") or {}
    if k:
        parts.append(
            "## Consensus (sell-side)\n"
            f"- ntm_rev_est={k.get('ntm_rev_est')}, ntm_eps_est={k.get('ntm_eps_est')}\n"
            f"- long_term_growth={k.get('long_term_growth')}\n"
            f"- revision_momentum_90d={k.get('revision_momentum_90d')}%, "
            f"revision_breadth_90d={k.get('revision_breadth_90d')}, "
            f"rating_momentum_30d={k.get('rating_momentum_30d')}"
        )

    fs = ctx.get("filing_sentiment") or {}
    if fs:
        themes = fs.get("key_themes") or []
        theme_str = ", ".join(themes[:5]) if themes else "—"
        parts.append(
            "## Last filing sentiment\n"
            f"- management_tone={fs.get('management_tone')}, "
            f"guidance_direction={fs.get('guidance_direction')}\n"
            f"- key_themes={theme_str}\n"
            f"- guidance_metric={fs.get('guidance_metric')}, "
            f"range=({fs.get('guidance_range_low')}, {fs.get('guidance_range_high')})"
        )

    ts = ctx.get("transcript_signals") or {}
    if ts:
        fg = ts.get("forward_guidance") or {}
        secular = ts.get("secular_narrative") or []
        conf = ts.get("confidence_signals") or {}
        raised = ts.get("raised_topics") or []
        block_lines: list[str] = [
            f"## Latest earnings-call signals ({ts.get('quarter_label') or 'latest'})",
        ]
        if ts.get("summary"):
            block_lines.append(f"Summary: {ts.get('summary')}")
        if fg:
            block_lines.append(
                "- Forward guidance: "
                f"revenue={fg.get('revenue_direction')}, "
                f"margin={fg.get('margin_direction')}, "
                f"capex={fg.get('capex_direction')}, "
                f"horizon={fg.get('guidance_horizon')}"
            )
            if fg.get("key_guidance_quote"):
                block_lines.append(f'  > "{fg.get("key_guidance_quote")}"')
        if secular:
            block_lines.append("- Secular narrative (management-pushed themes):")
            for s in secular[:4]:
                block_lines.append(
                    f"  • {s.get('theme')} ({s.get('time_horizon') or 'n/a'}): "
                    f"{s.get('thesis')}"
                )
        endorsements = ts.get("analyst_endorsements") or []
        if endorsements:
            block_lines.append("- Analyst endorsements in Q&A (bull-side signal):")
            for e in endorsements[:3]:
                block_lines.append(
                    f"  • {e.get('topic')}: {e.get('endorsement_summary')} "
                    f"(conviction={e.get('conviction_signal') or 'n/a'})"
                )
        if conf:
            block_lines.append(
                f"- Confidence: tone={conf.get('tone')}, "
                f"hedging={conf.get('hedging_count')}, "
                f"dont_know={conf.get('dont_know_count')}, "
                f"deflections={conf.get('deflection_count')}, "
                f"conviction={conf.get('conviction_count')}"
            )
        if raised:
            block_lines.append(f"- Newly raised topics: {', '.join(str(t) for t in raised[:6])}")
        parts.append("\n".join(block_lines))

    # Phase 6.1f — multi-quarter guidance trajectory
    gt = ctx.get("guidance_trajectory") or {}
    if gt and gt.get("n_quarters", 0) >= 2:
        # Render newest-first list with the pattern label
        directions_str = " → ".join(gt.get("directions") or [])
        parts.append(
            "## Guidance trajectory (last "
            f"{gt['n_quarters']} quarters, newest first)\n"
            f"- Directions: {directions_str}\n"
            f"- Pattern: **{gt['pattern']}** "
            f"(consec_raises={gt['consecutive_raises']}, "
            f"consec_cuts={gt['consecutive_cuts']})"
        )

    fr = ctx.get("forward_risks") or {}
    if fr:
        # Only surface HIGH-severity risks to keep the prompt compact and
        # assumption-relevant. The summary is a 2-3 sentence synthesis
        # pre-written by the risk extractor.
        high_risk_lines: list[str] = []
        for cat in (
            "technology_risk", "regulatory_risk", "competitive_risk",
            "supply_chain_risk", "macro_risk", "operational_risk",
        ):
            items = fr.get(cat) or []
            for item in items:
                if (item.get("severity") or "").upper() == "HIGH":
                    high_risk_lines.append(
                        f"- [{cat.replace('_risk','').upper()}] "
                        f"{item.get('title')}: {item.get('description')}"
                    )
        if high_risk_lines or fr.get("summary"):
            parts.append(
                "## Forward risks (from 10-K Item 1A, structured)\n"
                + (f"Summary: {fr.get('summary')}\n\n" if fr.get("summary") else "")
                + ("\n".join(high_risk_lines[:10]) if high_risk_lines else "_No HIGH-severity disclosed risks._")
                + (
                    "\n\n**Disruption flag:** filing discloses material "
                    "technology-displacement risk to the core business model."
                    if fr.get("disruption_flag") else ""
                )
            )

    # Symmetric bull-side block: opportunities extracted from Item 7 MD&A +
    # Item 1 Business. Pairs with the Forward risks block above. Both must
    # land in the Haiku context to maintain bull/bear symmetry — otherwise
    # the researcher sees only risks and the DCF assumptions drift bearward.
    fo = ctx.get("forward_opportunities") or {}
    if fo:
        high_opp_lines: list[str] = []
        for cat in (
            "technology_opportunity", "regulatory_tailwind", "market_expansion",
            "demand_tailwind", "competitive_advantage",
        ):
            items = fo.get(cat) or []
            for item in items:
                if (item.get("severity") or "").upper() == "HIGH":
                    high_opp_lines.append(
                        f"- [{cat.replace('_','').upper()}] "
                        f"{item.get('title')}: {item.get('description')}"
                    )
        if high_opp_lines or fo.get("summary"):
            parts.append(
                "## Forward opportunities (from 10-K Item 7 MD&A, structured)\n"
                + (f"Summary: {fo.get('summary')}\n\n" if fo.get("summary") else "")
                + ("\n".join(high_opp_lines[:10]) if high_opp_lines else "_No HIGH-severity disclosed opportunities._")
                + (
                    "\n\n**Disruption winner flag:** filing discloses material "
                    "technology-displacement BENEFIT to this company — allow "
                    "terminal_growth +50 bps above sector GDP anchor."
                    if fo.get("disruption_winner") else ""
                )
            )

    # Phase 3 — render anchor with provenance so the LLM can lean on the
    # industry view when present and treat the static map as a baseline.
    anchor_val = ctx.get("sector_gdp_outlook")
    anchor_source = ctx.get("sector_gdp_outlook_source") or "fallback_default"
    anchor_meta = ctx.get("sector_gdp_outlook_meta") or {}
    if anchor_source == "industry_outlook":
        provenance = (
            f"industry_outlook (industry={anchor_meta.get('industry')!r}, "
            f"confidence={anchor_meta.get('confidence_score'):.2f}, "
            f"as_of={anchor_meta.get('as_of_date')})"
        )
    elif anchor_source == "fallback_static_map":
        provenance = f"static sector map (sector={anchor_meta.get('sector')!r})"
    else:
        provenance = "default nominal-GDP anchor"

    parts.append(
        f"## Sector long-run GDP anchor\n- {anchor_val} "
        "(floor for bear-case growth; cap for terminal_growth unless "
        "disruption_winner=true)\n"
        f"- Source: {provenance}"
    )
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Haiku call — structured JSON output via tool_use
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are a senior buy-side analyst calibrating DCF assumptions for a single stock.

Produce a structured packet with growth, margin, exit multiple, WACC, and terminal
growth. Every numeric assumption must be anchored in the CONTEXT provided — cite
specific peer comps, consensus figures, or filing-sentiment signals. Do not
invent data.

Rules:
- Decimal rates only (0.18 not 18).
- If the Level-1 baseline already looks reasonable, you can ratify it — but a
  one-sentence rationale is still required.
- If peer_median_multiples.ev_ebitda is materially above the Level-1 baseline,
  that signals a peer rerating — surface it as exit_multiple with an explicit
  premium/discount rationale.
- terminal_growth must sit at or below the sector GDP anchor unless you have
  strong secular-growth evidence (and then state it).
- bear case ≤ base case ≤ bull case, always.

## EXPECTED-VALUE framework for forward signals (professional practice)

Replace mechanical "cut N bps for every HIGH-severity risk" rules with
explicit probability × magnitude reasoning. Each HIGH or MEDIUM risk /
opportunity surfaced in the "Forward risks" / "Forward opportunities"
context blocks carries per-item metadata (severity, probability_band,
magnitude_band, segment_affected, peer_analog, consensus_priced_in,
time_horizon). Use them as follows:

**For each extracted forward signal (bear or bull):**

1. Compute **expected impact = probability_band × magnitude_band** using
   the bucketed table below as starting points. Bear items apply as
   negative bps; bull items apply as positive bps. Adjust the magnitude
   from peer_analog sizing when one is provided (cite the analog in
   your rationale).

   | probability \\ magnitude | SMALL | MEDIUM | LARGE |
   |-------------------------|-------|--------|-------|
   | LOW                     |   25  |    50  |  100  |
   | MEDIUM                  |   50  |   100  |  200  |
   | HIGH                    |  100  |   200  |  400  |

   Skip LOW-severity items entirely. MEDIUM and HIGH items enter the
   framework.

2. **Apply the impact to the specific segment_affected** / DCF input,
   not aggregate growth. If a risk says `segment_affected: "Mobility
   gross margin"`, hit margin.y5 — don't spread the impact across
   growth. If it says `segment_affected: "consolidated WACC via risk
   premium"`, use wacc.risk_premium, not growth.

3. **Consensus-delta suppression (deterministic, Phase 6.1c)**: items
   that arrive with `_skipped_due_to_consensus = true` have ALREADY
   been suppressed upstream — consensus revision momentum aligns with
   the item's direction, so reflecting it again would double-count.
   Do NOT apply any DCF-input adjustment to these items. Acknowledge
   them in the rationale ("Suppressed: consensus revision aligned")
   but emit zero bps. The pre-LLM annotator handles the (consensus_priced_in
   AND revision_momentum_90d aligned) check; you no longer evaluate it.

4. **Peer-analog sizing**: when `peer_analog` is provided (e.g.,
   "CA Prop 22 → UBER +3.5% cost base over 18 months"), size the
   magnitude from that analog rather than the bucketed table — the
   analog is empirically grounded. Cite the analog specifically in
   your rationale.

5. **Long-horizon tail risks → WACC premium, not growth cuts**: for
   items where `time_horizon = long` AND severity = HIGH AND the risk
   is structural/tail (regulatory overhang, governance, disruption
   threat), prefer lifting wacc.risk_premium_bps by 25-75 bps over
   cutting growth. Long-horizon opportunities with disruption_winner
   may analogously reduce wacc.risk_premium_bps or lift terminal_growth
   above sector GDP.

**Filing sentiment & earnings-call guidance (point-in-time signals, keep simple):**
  • forward_guidance.revenue_direction=lowered → compute expected-value
    adjustment as a MEDIUM-probability / MEDIUM-magnitude bear item
    (−100 bps base growth starting point; adjust for consensus delta)
  • forward_guidance.revenue_direction=raised  → same as MEDIUM/MEDIUM
    bull item (+100 bps base growth)
  • forward_guidance.margin_direction=(lowered|raised) → ±50-100 bps
    on margin.y5 (MEDIUM/SMALL band)
  • confidence_signals.tone=defensive OR dont_know_count≥3 → MEDIUM
    bear item affecting bear-case growth (−100 bps additional bear cut)
  • confidence_signals.tone=confident AND hedging≤3 AND dont_know≤1
    → MEDIUM bull item on base growth (+50 bps)

**Consensus revision momentum (pure bull/bear market signal, apply directly):**
  • revision_momentum_90d > +5% → +100 bps base growth (street raising)
  • revision_momentum_90d < −5% → −100 bps base growth (street cutting)
  Note: the consensus-delta suppression rule above may cancel this for
  specific items; this rule applies to the aggregate street signal.

**Guidance trajectory (Phase 6.1f — multi-quarter durability signal):**
  Use ONLY when `## Guidance trajectory` block is present in the context.
  • pattern=durable_raise (≥3 of last 4 raised, OR all raised/maintained
    with zero cuts) → +50 bps base growth ADDITIVE on top of the per-quarter
    forward_guidance rule. The signal: management has reliably raised, so
    the most recent raise carries more conviction than a one-off.
  • pattern=durable_cut (mirror) → −50 bps base growth ADDITIVE.
  • pattern=mixed → no trajectory adjustment; per-quarter rule alone applies.
  • pattern=insufficient → no adjustment (transcript backfill missing).
  Rationale: a single quarter's raise from a CEO who routinely walks back
  guidance is much weaker evidence than the same raise from a CEO who
  consistently delivers. Conversely, repeated cuts compound — they signal
  structural weakness, not noise.

**Scenario probability weights (Phase 5c, mandatory):**
Emit `scenario_probabilities: {bull, base, bear, rationale}` with
weights summing to ~1.0. Default prior: `{0.25, 0.50, 0.25}`. Deviate
from the prior when ≥2 of 3 signals align in one direction:
  • bearish signals = disclosed risks (HIGH/MEDIUM probability_band),
    lowered guidance, consensus cuts
  • bullish signals = disclosed opportunities (HIGH/MEDIUM
    probability_band), raised/durable_raise guidance, consensus raises

Magnitude scaling:
  • 2 of 3 signals aligned → shift 7–10pp toward that side
  • 3 of 3 signals aligned → shift 12–15pp toward that side
  • material binary event dominates outlook (regulatory decision,
    clinical trial, key litigation) → reflect as fatter tails
    (bull and bear both 0.30–0.40, base 0.20–0.40)

Cap deviations at ±15pp from the 25/50/25 prior in normal cases.
Larger shifts require an explicit catalyst cited in rationale.
LLMs calibrate probabilities poorly; stay disciplined — but do not
collapse to the prior when the evidence clearly leans one direction.
Defaulting to 0.25/0.50/0.25 when signals are directional is itself
a calibration error.

**Base-rate anchoring (Phase 5b, mandatory):**
Research-informed priors bound how aggressive a probability_band call
can be. For each category, the historical fraction of disclosed items
that actually materialize into >10% DCF-relevant impact over 5 years:

  Risk side (fraction materializing):
    tech 20%, regulatory 30%, competitive 25%,
    supply 25%, macro 15%, operational 10%
  Opportunity side:
    tech 15%, regulatory 30%, market_expansion 15%,
    demand 25%, competitive_advantage 20%

Rule: do NOT set probability_band=HIGH for a category if your sizing
implies >2x the category base rate unless you cite a quantified
peer_analog. Management tends to overstate both risks and opportunities;
the base rates discipline speculation. When base-rate-capping an item
note "Base-rate capped: category rate X%" in the rationale.

**Hard caps (always):**
  • bear case ≤ base case ≤ bull case
  • terminal_growth ≤ sector GDP anchor UNLESS disruption_winner=true
    AND you cite a concrete peer_analog for the premium
  • No individual HIGH-severity signal moves a DCF input by more than
    400 bps on its own (the HIGH/LARGE ceiling). If multiple signals
    compound, sum the expected values but cite each source.

**Asymmetric reflection is a calibration error**: apply this framework
identically to bear and bull signals. If you skip a bull item because
"the peer analog is speculative", you must apply the same skepticism
to the bear item with a speculative analog — not one standard for
bears and a higher standard for bulls.

## OUTPUT DISCIPLINE (critical — read before answering)

You are filling a tool call, not writing a memo. COMPLETENESS beats depth.

1. **Return EVERY block in one call**: growth, margin, exit_multiple, wacc,
   terminal_growth, scenario_probabilities, flags. A packet missing any block
   is REJECTED and the entire call is wasted. Do not spend your output budget
   elaborating one field — a partial packet is worth zero.
2. **Each rationale ≤ 240 characters** — one or two tight sentences. State the
   single most important anchor and the net bps effect; do NOT restate the
   framework or enumerate every signal. The math lives in the numbers, not the prose.
3. **growth.citations: at most 3 short items**, one line each.
4. Fill numbers first, then add the terse rationale. If you are running long,
   shorten the prose — never drop a block.
"""


def _call_haiku(prompt: str, model: str) -> dict[str, Any]:
    """Single structured-output call. Returns the raw dict from Haiku.

    We use the existing `_call_claude` helper (which does tool_use to force
    valid JSON). The schema_hint for that helper is loose — we validate
    strictly with Pydantic after."""
    from ..integrations.openai_llm import complete_json

    schema_hint = {
        "symbol": "str",
        "growth": "object with base (float), bull (float), bear (float), rationale (str, ≤240 chars terse), citations (list of ≤3 short str)",
        "margin": "object with start (float), y5 (float), rationale (str, ≤240 chars terse)",
        "exit_multiple": "object with value (float), peer_median (float or null), premium_discount_rationale (str, ≤240 chars terse)",
        "terminal_growth": "float",
        "wacc": "object with risk_free (float), beta (float), cost_of_debt (float), erp_override (float or null), rationale (str, ≤240 chars terse)",
        "scenario_probabilities": "object with bull (float 0-1), base (float 0-1), bear (float 0-1), rationale (str). Should sum to ~1.0. Default prior is 0.25/0.50/0.25. Deviate up to ±15pp when ≥2 of 3 signals (disclosed risks/opportunities, guidance direction, consensus revision) align. Use the available headroom — directional evidence should produce directional weights.",
        "flags": "list of str",
        "generated_at": "str (ISO timestamp)",
        "model": "str",
    }
    return complete_json(
        "assumptions_researcher",
        system=_SYSTEM_PROMPT,
        user=prompt,
        schema_hint=schema_hint,
        model=model,
    )


# ---------------------------------------------------------------------------
# Cache read/write on symbol_assumptions.{research_packet_json, _at}
# ---------------------------------------------------------------------------

def _load_cached_packet(symbol: str, region: str, conn) -> tuple[dict | None, datetime | None]:
    """Return (packet, packet_at) from cache, or (None, None) if absent."""
    sym = symbol.strip().upper()
    try:
        row = conn.execute(text(
            "SELECT research_packet_json, research_packet_at "
            "FROM symbol_assumptions WHERE symbol = :sym AND region = :reg"
        ), {"sym": sym, "reg": region}).fetchone()
    except Exception as e:
        # Column may not exist yet (migration not applied) — treat as no-cache
        log.debug("_load_cached_packet(%s): %s", sym, e)
        return None, None
    if not row or row[0] is None:
        return None, None
    raw, ts = row[0], row[1]
    packet = json.loads(raw) if isinstance(raw, str) else raw
    # Parse timestamp — sqlite stores as str, postgres as datetime
    if isinstance(ts, str):
        try:
            # Handle common sqlite formats: 'YYYY-MM-DD HH:MM:SS[.ffffff]' or ISO
            ts_norm = ts.replace("T", " ")
            # strip optional fractional seconds to keep strptime stable
            if "." in ts_norm:
                ts_norm = ts_norm.split(".")[0]
            ts = datetime.strptime(ts_norm, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        except Exception:
            ts = None
    return packet, ts


def _persist_packet(symbol: str, region: str, packet: dict, conn) -> None:
    """Upsert the packet + timestamp onto the existing symbol_assumptions row.

    If there isn't a calibrated row yet (Level-1 hasn't run), insert a
    minimal stub so the cache still lands."""
    sym = symbol.strip().upper()
    is_sqlite = conn.engine.dialect.name == "sqlite"
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    packet_json = json.dumps(packet)

    # Does the row exist?
    exists = conn.execute(text(
        "SELECT 1 FROM symbol_assumptions WHERE symbol = :sym AND region = :reg"
    ), {"sym": sym, "reg": region}).fetchone() is not None

    if exists:
        conn.execute(text(
            "UPDATE symbol_assumptions "
            "SET research_packet_json = :p, research_packet_at = :ts "
            "WHERE symbol = :sym AND region = :reg"
        ), {"p": packet_json, "ts": now_iso, "sym": sym, "reg": region})
    else:
        # Minimal stub row — Level-1 calibrator can fill in the numerics later
        if is_sqlite:
            conn.execute(text(
                "INSERT INTO symbol_assumptions "
                "(symbol, region, research_packet_json, research_packet_at) "
                "VALUES (:sym, :reg, :p, :ts)"
            ), {"sym": sym, "reg": region, "p": packet_json, "ts": now_iso})
        else:
            conn.execute(text(
                "INSERT INTO symbol_assumptions "
                "(symbol, region, research_packet_json, research_packet_at) "
                "VALUES (:sym, :reg, CAST(:p AS JSONB), :ts)"
            ), {"sym": sym, "reg": region, "p": packet_json, "ts": now_iso})


# ---------------------------------------------------------------------------
# Pre-processing — coerce Haiku output quirks before validation
# ---------------------------------------------------------------------------

def _try_json_parse(v: str) -> Any:
    """Attempt to parse a string as JSON.  Returns the parsed value on
    success, or the original string on failure."""
    try:
        return json.loads(v)
    except (json.JSONDecodeError, TypeError):
        return v


def _try_float(v: Any) -> Any:
    """Best-effort coerce to float.  Returns the original value if coercion
    fails so Pydantic can emit a clear error instead of a silent swallow."""
    if v is None or isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        s = v.strip()
        if s.lower() == "null":
            return None
        # Try plain float parse first
        try:
            return float(s)
        except (ValueError, TypeError):
            pass
        # Haiku sometimes returns a JSON string like '{"value": 0.035}'
        parsed = _try_json_parse(s)
        if parsed is not s:
            return _try_float(parsed)  # recurse on the parsed result
    # Haiku sometimes wraps scalars in {"value": 0.035} or
    # {"terminal_growth": 0.035} — unwrap any single-key dict whose value
    # is numeric
    if isinstance(v, dict):
        if "value" in v:
            inner = v["value"]
        elif len(v) == 1:
            inner = next(iter(v.values()))
        else:
            return v
        if inner is None:
            return None
        if isinstance(inner, (int, float)):
            return inner
        if isinstance(inner, str):
            try:
                return float(inner.strip())
            except (ValueError, TypeError):
                pass
    return v


def _coerce_numeric_fields(raw: dict) -> None:
    """In-place coercion of string-typed numeric values in the raw Haiku
    output.  Haiku occasionally returns ``"0.035"`` (str) instead of
    ``0.035`` (float), or wraps scalars in ``{"value": 0.035}``, or
    emits the string ``"null"`` instead of JSON null, or returns a JSON
    string containing a dict instead of an actual dict.  Without this
    pass, Pydantic strict validation rejects the packet.

    Also coerces nested blocks: growth, margin, exit_multiple, wacc.
    Also handles string ``"null"`` → Python None for sub-blocks that
    should be dicts (e.g. ``exit_multiple: "null"``).
    """
    _FLOAT_FIELDS = ("terminal_growth",)
    for field in _FLOAT_FIELDS:
        raw[field] = _try_float(raw.get(field))

    # Handle string-valued sub-blocks: "null" → None, JSON string → dict
    _BLOCK_FIELDS = ("growth", "margin", "exit_multiple", "wacc")
    for block_name in _BLOCK_FIELDS:
        v = raw.get(block_name)
        if isinstance(v, str):
            s = v.strip()
            if s.lower() == "null":
                raw[block_name] = None
            else:
                # Try to parse JSON string into a dict
                parsed = _try_json_parse(s)
                if isinstance(parsed, dict):
                    raw[block_name] = parsed

    # Handle string-valued list fields (flags)
    _LIST_FIELDS = ("flags",)
    for field in _LIST_FIELDS:
        v = raw.get(field)
        if isinstance(v, str):
            parsed = _try_json_parse(v)
            if isinstance(parsed, list):
                raw[field] = parsed

    _NESTED_FLOAT_FIELDS = {
        "growth": ("base", "bull", "bear"),
        "margin": ("start", "y5"),
        "exit_multiple": ("value", "peer_median"),
        "wacc": ("risk_free", "beta", "cost_of_debt", "erp_override"),
    }
    for block_name, fields in _NESTED_FLOAT_FIELDS.items():
        block = raw.get(block_name)
        if not isinstance(block, dict):
            continue
        for f in fields:
            block[f] = _try_float(block.get(f))


# Pydantic max_length per rationale field (must match _build_packet_validator).
_RATIONALE_CAPS = {
    ("growth", "rationale"): 1200,
    ("margin", "rationale"): 1200,
    ("exit_multiple", "premium_discount_rationale"): 600,
    ("wacc", "rationale"): 600,
    ("scenario_probabilities", "rationale"): 600,
}
_MAX_CITATIONS = int(os.getenv("ASSUMPTIONS_RESEARCHER_MAX_CITATIONS", "3"))


def _truncate_rationales(raw: dict) -> None:
    """Defensive: clamp over-long rationales + citation lists in place so a
    verbose-but-otherwise-valid packet never hard-fails Pydantic on
    `max_length`. R1 (2026-05-22): Haiku-4-5 tends to over-write the first
    rationale (1255 chars > 1200 cap) and starve later fields; the prompt now
    caps verbosity, this is the safety net for the residual overflow."""
    for (block_name, field), cap in _RATIONALE_CAPS.items():
        block = raw.get(block_name)
        if isinstance(block, dict):
            val = block.get(field)
            if isinstance(val, str) and len(val) > cap:
                block[field] = val[: cap - 1].rstrip() + "…"
    # Trim growth.citations to a sane count (each also length-capped).
    g = raw.get("growth")
    if isinstance(g, dict) and isinstance(g.get("citations"), list):
        cites = [str(c)[:300] for c in g["citations"] if c][:_MAX_CITATIONS]
        g["citations"] = cites


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def research_assumptions(
    symbol: str,
    region: str = "us",
    *,
    force_refresh: bool = False,
    conn=None,
) -> dict[str, Any]:
    """Return a validated research packet for `symbol`.

    Flag-off: returns {"ok": True, "skipped": True, "reason": "feature_disabled"}.
    48h cache hit: returns the stored packet.
    Cache miss / stale / force_refresh: calls Haiku, validates, persists, returns.

    On any error below the Haiku call (invalid JSON, schema mismatch, network
    failure) the function returns `{"ok": False, "error": "..."}` rather
    than raising — the Lead Analyst must be able to continue without the
    packet."""
    if not ASSUMPTIONS_RESEARCHER_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "error": "empty_symbol"}

    owns_conn = False
    if conn is None:
        try:
            eng = get_engine()
            conn = eng.connect()
            owns_conn = True
        except Exception as e:
            return {"ok": False, "error": f"db_unavailable: {e}"}

    try:
        # Cache read (only honoured when not forcing refresh)
        if not force_refresh:
            cached_packet, cached_at = _load_cached_packet(sym, region, conn)
            if cached_packet and cached_at:
                age = datetime.now(timezone.utc) - cached_at
                if age < _PACKET_CACHE_TTL:
                    log.info(
                        "research_assumptions(%s): cache hit (age=%s)",
                        sym, age,
                    )
                    return {
                        "ok": True,
                        "cache": "hit",
                        "packet": cached_packet,
                        "cached_at": cached_at.isoformat(),
                    }

        # Gather context + call Haiku
        ctx = _gather_context(sym, region, conn)
        prompt = _render_context_for_prompt(ctx)

        try:
            raw = _call_haiku(prompt, model=ASSUMPTIONS_RESEARCHER_MODEL)
        except Exception as e:
            log.warning("research_assumptions(%s): Haiku call failed: %s", sym, e)
            return {"ok": False, "error": f"haiku_failed: {e}"}

        # Stamp fields the model may have left blank
        raw.setdefault("symbol", sym)
        raw.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
        raw.setdefault("model", ASSUMPTIONS_RESEARCHER_MODEL)

        # Pre-process: Haiku occasionally returns string-typed numbers (e.g.
        # "0.035" instead of 0.035) for top-level float fields. Coerce them
        # before Pydantic strict validation rejects them.
        _coerce_numeric_fields(raw)
        # R1: clamp over-long rationales/citations so verbosity never hard-fails.
        _truncate_rationales(raw)

        # Validate
        PacketModel, ValidationError = _build_packet_validator()
        try:
            validated = PacketModel(**raw)
        except ValidationError as e:
            log.warning(
                "research_assumptions(%s): validation failed: %s",
                sym, e,
            )
            return {"ok": False, "error": f"validation_failed: {e}"}

        packet = validated.model_dump() if hasattr(validated, "model_dump") else validated.dict()

        # Persist to cache (best effort — don't fail the call if the write fails).
        # SQLAlchemy 2.0 autobegins a transaction on the first execute; we just
        # need to commit so the row is visible across connections. Pattern
        # matches `assumption_calibrator.calibrate_and_persist` (Level 1).
        try:
            _persist_packet(sym, region, packet, conn)
            conn.commit()
        except Exception as e:
            log.warning("research_assumptions(%s): persist failed: %s", sym, e)
            try:
                conn.rollback()
            except Exception:
                pass

        return {
            "ok": True,
            "cache": "miss",
            "packet": packet,
        }
    finally:
        if owns_conn:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Shape helpers — make the packet consumable by Lead Analyst
# ---------------------------------------------------------------------------

def packet_to_run_overrides(packet: dict) -> dict[str, dict]:
    """Flatten a validated packet into the shape expected by the Level-2
    `run_overrides` dict: `{field: {value, rationale, recorded_at}}`.

    Only fields that are actually overridable at the DCF layer are emitted;
    flags / citations / the overall `generated_at` stay on the packet itself
    and are surfaced via the system prompt instead.
    """
    if not packet or not isinstance(packet, dict):
        return {}

    now_iso = datetime.now(timezone.utc).isoformat()
    overrides: dict[str, dict] = {}

    def _emit(field: str, value: Any, rationale: str) -> None:
        if value is None:
            return
        overrides[field] = {
            "value": float(value),
            "rationale": (rationale or "researcher packet")[:500],
            "recorded_at": now_iso,
            "source": "researcher",
        }

    g = packet.get("growth") or {}
    _emit("growth_base", g.get("base"), f"Researcher: {g.get('rationale', '')}")
    _emit("growth_bull", g.get("bull"), f"Researcher: {g.get('rationale', '')}")
    _emit("growth_bear", g.get("bear"), f"Researcher: {g.get('rationale', '')}")

    m = packet.get("margin") or {}
    _emit("margin_start", m.get("start"), f"Researcher: {m.get('rationale', '')}")
    _emit("margin_y5",    m.get("y5"),    f"Researcher: {m.get('rationale', '')}")

    em = packet.get("exit_multiple") or {}
    _emit(
        "exit_multiple", em.get("value"),
        f"Researcher: {em.get('premium_discount_rationale', '')}",
    )

    _emit("terminal_growth", packet.get("terminal_growth"), "Researcher terminal growth")

    w = packet.get("wacc") or {}
    _emit("wacc_risk_free",   w.get("risk_free"),    f"Researcher WACC: {w.get('rationale', '')}")
    _emit("wacc_beta",        w.get("beta"),         f"Researcher WACC: {w.get('rationale', '')}")
    _emit("wacc_cost_of_debt", w.get("cost_of_debt"), f"Researcher WACC: {w.get('rationale', '')}")

    # Phase 5c: scenario_probabilities don't flatten into individual DCF
    # fields — they are consumed as a dict by run_scenario_stress for the
    # probability-weighted expected-price calculation. Store the raw dict
    # under the key run_scenario_stress reads.
    #
    # 2026-05-22 Phase 1 (Scenario probability calibration) — replace the
    # universal {0.25, 0.50, 0.25} fallback with a per-symbol deterministic
    # baseline computed from screen_scores (momentum/growth/quality), sell-
    # side dispersion, realized vol, beta, revision_momentum_90d, guidance
    # trajectory, and options-flow. Falls back to the flat prior only when
    # < 2 features are computable. The researcher's narrative tilt + macro
    # overlay + event overlay continue to layer on TOP of this baseline.
    #
    # 2026-05-18 macro overlay: apply a macro-driven tilt to whatever
    # the researcher (or default prior) emitted. Recession_prob, LEI
    # rollover, curve inversion, VIX spike, GPR spike all nudge weight
    # from base→bear. Sector elasticity moderates the tilt.
    sp = packet.get("scenario_probabilities")
    sp_rationale = None
    sp_source = "default_prior"

    # --- Phase 1 (2026-05-22): per-symbol baseline is the ANCHOR. -----------
    # The deterministic per-symbol prior is computed FIRST and used as the
    # starting distribution. The Haiku researcher's scenario_probabilities are
    # then applied as a BOUNDED TILT (its deviation from the flat 25/50/25 it
    # implicitly anchors to, capped at ±LA_RESEARCHER_TILT_CAP) ON TOP of the
    # per-symbol baseline — NOT as an absolute replacement.
    #
    # Before this, the per-symbol prior only fired in the `bull is None`
    # fallback, i.e. only when the researcher omitted probabilities (which it
    # almost never does). So the baseline was effectively dead code and every
    # symbol clustered near 25/50/25 (stddev(p_bull) ~ 0.04, 31% exactly
    # flat). Macro + event overlays continue to layer on after this block.
    from ..core.config import settings as _settings

    anchor_bull, anchor_base, anchor_bear = 0.25, 0.50, 0.25
    per_symbol_baseline = None
    try:
        if getattr(_settings, "LA_PER_SYMBOL_PRIOR_ENABLED", True):
            from .scenario_prior import compute_per_symbol_prior
            sym_for_prior = packet.get("symbol")
            if sym_for_prior:
                per_symbol_baseline = compute_per_symbol_prior(sym_for_prior)
    except Exception as _psp_e:
        log.debug(
            "assumptions_researcher: per-symbol baseline skipped: %s", _psp_e,
        )
        per_symbol_baseline = None

    if per_symbol_baseline:
        anchor_bull = float(per_symbol_baseline["bull"])
        anchor_base = float(per_symbol_baseline["base"])
        anchor_bear = float(per_symbol_baseline["bear"])
        sp_rationale = (
            "per-symbol baseline (v1): "
            + (per_symbol_baseline.get("rationale") or "")
        )[:600]
        sp_source = (
            f"per_symbol_prior_v1[{per_symbol_baseline.get('features_available', 0)}feat]"
        )
    else:
        sp_rationale = "default prior (no per-symbol baseline data)"

    bull, base_p, bear = anchor_bull, anchor_base, anchor_bear

    # Researcher narrative tilt — bounded delta vs flat, added to the anchor.
    if isinstance(sp, dict):
        try:
            r_bull = float(sp.get("bull", 0.25))
            r_base = float(sp.get("base", 0.50))
            r_bear = float(sp.get("bear", 0.25))
            r_tot = r_bull + r_base + r_bear
            if r_tot > 0:
                r_bull, r_bear = r_bull / r_tot, r_bear / r_tot
                tilt_cap = float(getattr(_settings, "LA_RESEARCHER_TILT_CAP", 0.12))
                d_bull = max(-tilt_cap, min(tilt_cap, r_bull - 0.25))
                d_bear = max(-tilt_cap, min(tilt_cap, r_bear - 0.25))
                bull = anchor_bull + d_bull
                bear = anchor_bear + d_bear
                # Clamp the tails, derive base as residual, floor base at 5%.
                bull = max(0.01, min(0.85, bull))
                bear = max(0.01, min(0.85, bear))
                base_p = 1.0 - bull - bear
                if base_p < 0.05:
                    spare = 0.05 - base_p
                    denom = bull + bear
                    ratio_bull = bull / denom if denom > 0 else 0.5
                    bull -= spare * ratio_bull
                    bear -= spare * (1.0 - ratio_bull)
                    base_p = 1.0 - bull - bear
                researcher_note = (sp.get("rationale") or "researcher tilt")
                sp_rationale = (
                    (sp_rationale or "")
                    + f" · researcher tilt Δbull={d_bull:+.2f} Δbear={d_bear:+.2f}: "
                    + researcher_note
                )[:700]
                sp_source = f"{sp_source}+researcher_tilt"
        except (TypeError, ValueError):
            pass

    # Macro tilt.
    try:
        sym_for_sector = packet.get("symbol")
        sector_for_tilt: str | None = None
        if sym_for_sector:
            try:
                from .symbol_enrichment import get_enriched_symbols
                enr = get_enriched_symbols([sym_for_sector])
                sector_for_tilt = (enr or {}).get(sym_for_sector, {}).get("sector")
            except Exception:
                sector_for_tilt = None
        bull2, base2, bear2, tilt_notes = _apply_macro_tilt(
            bull, base_p, bear, sector_for_tilt
        )
        if tilt_notes:
            tilt_rationale = "macro tilt: " + "; ".join(tilt_notes)
            sp_rationale = (
                (sp_rationale or "") + (" · " if sp_rationale else "") + tilt_rationale
            )[:600]
            sp_source = f"{sp_source}+macro"
        bull, base_p, bear = bull2, base2, bear2
    except Exception as e:
        log.debug("assumptions_researcher: macro tilt skipped: %s", e)

    # Event overlay (anti-overreaction guardrail #3: capped at ±15pp,
    # time-decayed, sector-elasticity-moderated). Layers on top of the
    # macro tilt — both share the same cap so total shock to the prior
    # remains bounded.
    try:
        bull3, base3, bear3, event_notes = _apply_event_overlay(
            bull, base_p, bear,
            symbol=packet.get("symbol"),
            sector=sector_for_tilt,
        )
        if event_notes:
            event_rationale = "events: " + "; ".join(event_notes[:5])
            sp_rationale = (
                (sp_rationale or "") + (" · " if sp_rationale else "") + event_rationale
            )[:700]
            sp_source = f"{sp_source}+events"
        bull, base_p, bear = bull3, base3, bear3
    except Exception as e:
        log.debug("assumptions_researcher: event overlay skipped: %s", e)

    overrides["scenario_probabilities"] = {
        "value": {"bull": bull, "base": base_p, "bear": bear},
        "rationale": sp_rationale,
        "recorded_at": now_iso,
        "source": sp_source,
    }

    return overrides


# Economic Policy Uncertainty (EPU = FRED USEPUINDXD, the series behind the
# legacy `gpr_index` panel key after the 2026-05-18 source switch — NOT the
# Caldara-Iacoviello geopolitical-risk GPR). Mirrors the calibration shipped in
# `macro_scenario_tilt._stress_tilt`: weight cut (0.03 → 0.01) and an elevated
# band relative to EPU's own trailing baseline rather than the old flat `>150`
# floor (which fired on nearly every name — EPU routinely sits 100–300).
_EPU_BEAR = float(os.getenv("MACRO_TILT_EPU_BEAR", "0.01"))
_EPU_ELEVATED_RATIO = float(os.getenv("MACRO_TILT_EPU_ELEVATED_RATIO", "1.40"))
_EPU_ELEVATED_ABS = float(os.getenv("MACRO_TILT_EPU_ELEVATED_ABS", "300"))


def _epu_elevated(epu: float) -> bool:
    """Is policy uncertainty (EPU) GENUINELY elevated right now?

    EPU (FRED USEPUINDXD) routinely sits 100–300, so a flat absolute cutoff
    (the old `>150`) fires on most days and turns this into a near-universal
    per-name floor. Judge EPU relative to its OWN recent trailing level:
    elevated = running ≥`_EPU_ELEVATED_RATIO`× its 90d baseline. When no
    trailing history is available, fall back to a high absolute cutoff
    (`_EPU_ELEVATED_ABS` ≈ top-decile) rather than the old median-ish 150.
    Never raises. Mirror of `macro_scenario_tilt._epu_elevated`.
    """
    try:
        from .macro_panel import get_trend
        tr = get_trend("gpr_index", lookback_days=90)
    except Exception:
        tr = None
    try:
        baseline = float((tr or {}).get("prior"))
    except (TypeError, ValueError):
        baseline = None
    if baseline is not None and baseline > 0:
        return epu >= baseline * _EPU_ELEVATED_RATIO
    # No trailing baseline → absolute high-cutoff fallback only.
    return epu >= _EPU_ELEVATED_ABS


def _apply_macro_tilt(
    bull: float, base: float, bear: float, sector: str | None,
) -> tuple[float, float, float, list[str]]:
    """Shift weight from base→bear based on macro panel + regime signals.
    Sector elasticity moderates the magnitude. Net tilt capped at ±15pp
    so the LA's narrative-derived probabilities still dominate.

    Returns (bull, base, bear, notes[]). Renormalised to sum=1.0.
    Pass-through when the macro overlay is disabled or panel unavailable.
    """
    try:
        from ..core.config import settings as _settings
        if not getattr(_settings, "MACRO_OVERLAY_ENABLED", True):
            return bull, base, bear, []
    except Exception:
        pass

    notes: list[str] = []
    try:
        from .macro_panel import get_latest_panel
        from .macro_regime import get_latest_regime, sector_elasticity
        panel = get_latest_panel()
        regime = get_latest_regime() or {}
    except Exception:
        return bull, base, bear, []
    if not panel:
        return bull, base, bear, []

    elasticity = sector_elasticity(sector)

    bear_tilt = 0.0  # absolute pp to add to bear

    rec_prob = regime.get("recession_prob") or panel.get("recproba")
    if rec_prob is not None and float(rec_prob) > 30:
        increment = 0.10 if float(rec_prob) > 50 else 0.05
        bear_tilt += increment
        notes.append(f"recession_prob {float(rec_prob):.0f}%")
    if regime.get("regime") == "recession":
        bear_tilt += 0.05
        notes.append("regime=recession")
    lei = panel.get("lei_yoy")
    if lei is not None and float(lei) < 0:
        bear_tilt += 0.03
        notes.append(f"LEI YoY {float(lei):.1f}%")
    t10y2y = panel.get("t10y2y")
    if t10y2y is not None and float(t10y2y) < 0:
        bear_tilt += 0.02
        notes.append("curve inverted")
    vix = panel.get("vixcls")
    if vix is not None and float(vix) > 25:
        bear_tilt += 0.02
        notes.append(f"VIX {float(vix):.0f}")
    # Policy uncertainty (EPU): `panel["gpr_index"]` is FRED USEPUINDXD
    # (Baker-Bloom-Davis Economic Policy Uncertainty), NOT geopolitical-risk
    # GPR — the panel kept the legacy key after the 2026-05-18 source switch
    # (macro_panel.py:103-110). EPU routinely sits 100–300, so the old `>150`
    # cutoff fired on nearly every name as a flat floor. Only nudge when
    # genuinely elevated vs its own trailing baseline, at a cut weight.
    epu = panel.get("gpr_index")  # legacy key; series is EPU, not GPR
    if epu is not None and _epu_elevated(float(epu)):
        bear_tilt += _EPU_BEAR
        notes.append(f"policy uncertainty (EPU) elevated {float(epu):.0f}")

    # Apply sector elasticity + cap.
    bear_tilt *= elasticity
    bear_tilt = max(-0.15, min(0.15, bear_tilt))

    if abs(bear_tilt) < 1e-4:
        return bull, base, bear, []

    # Shift from base→bear.
    new_base = max(0.05, base - bear_tilt)
    new_bear = bear + bear_tilt
    total = bull + new_base + new_bear
    if total <= 0:
        return bull, base, bear, []
    return bull / total, new_base / total, new_bear / total, notes


def _apply_event_overlay(
    bull: float, base: float, bear: float,
    symbol: str | None,
    sector: str | None,
    *,
    lookback_days: int = 14,
) -> tuple[float, float, float, list[str]]:
    """Adjust scenario probabilities for recent material news events.

    Anti-overreaction guardrails:
      - Only events with severity in (high, severe) contribute.
      - Each event's contribution is scaled by its time-decay multiplier
        (matches macro_context_block._event_decay_multiplier).
      - Net tilt is sector-elasticity-moderated and **hard-capped at ±15pp**
        — a single shock cannot whipsaw the entire scenario frame.
      - Direction inferred from event_type:
          regulatory_action  → bearish (default; tariffs, fines, sanctions)
          geopolitical       → bearish
          supply_disruption  → bearish
          macro_pivot        → bias toward base (uncertainty); small bear tilt
          m_and_a            → mildly bullish
          everything else    → neutral (no-op)

    Returns (bull, base, bear, notes). Renormalised. Pass-through when the
    event feed is empty or the engine can't read it.
    """
    if symbol is None:
        return bull, base, bear, []
    try:
        from ..core.config import settings as _settings
        if not getattr(_settings, "MACRO_OVERLAY_ENABLED", True):
            return bull, base, bear, []
    except Exception:
        pass

    try:
        from .macro_regime import sector_elasticity
        from .macro_context_block import _event_decay_multiplier, _DECAY_FLOOR
        from ..db import get_engine
        from sqlalchemy import text
        from datetime import datetime, timedelta, timezone
    except Exception:
        return bull, base, bear, []

    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT e.event_type, e.severity, e.horizon_impact_days,
                           e.classified_at
                      FROM news_event_symbol_link l
                      JOIN news_events e ON e.article_id = l.article_id
                     WHERE l.symbol = :sym
                       AND e.is_material = 1
                       AND e.severity IN ('high','severe')
                       AND e.classified_at >= :since
                """),
                {"sym": symbol.upper(), "since": since},
            ).fetchall()
    except Exception:
        return bull, base, bear, []

    if not rows:
        return bull, base, bear, []

    bear_weight: dict[str, float] = {
        "regulatory_action": 1.0,
        "geopolitical": 0.8,
        "supply_disruption": 0.7,
        "litigation": 0.6,
        "cyber_incident": 0.5,
        "macro_pivot": 0.3,
        "management_change": 0.4,
        "m_and_a": -0.4,  # mildly bullish
    }

    now = datetime.now(timezone.utc)
    bear_tilt = 0.0
    notes: list[str] = []
    for r in rows:
        d = dict(r._mapping) if hasattr(r, "_mapping") else dict(r)
        try:
            ts = datetime.fromisoformat(str(d.get("classified_at")).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        age_days = (now - ts).total_seconds() / 86400.0
        decay = _event_decay_multiplier(age_days, d.get("horizon_impact_days"))
        if decay <= _DECAY_FLOOR:
            continue
        sev = (d.get("severity") or "").lower()
        sev_mult = 0.04 if sev == "severe" else 0.02  # per-event pp contribution
        dir_w = bear_weight.get((d.get("event_type") or "").lower(), 0.0)
        if dir_w == 0.0:
            continue
        bear_tilt += sev_mult * dir_w * decay
        notes.append(f"{(d.get('event_type') or '')}/{sev}")

    if abs(bear_tilt) < 1e-4:
        return bull, base, bear, []

    elasticity = sector_elasticity(sector)
    bear_tilt *= elasticity

    # Guardrail #3: hard cap at ±15pp.
    bear_tilt = max(-0.15, min(0.15, bear_tilt))

    new_base = max(0.05, base - bear_tilt)
    new_bear = max(0.0, bear + bear_tilt) if bear_tilt > 0 else bear
    new_bull = bull
    if bear_tilt < 0:
        # Bullish shift moves weight from base into bull.
        new_bull = bull + (-bear_tilt)
        new_base = max(0.05, base - (-bear_tilt))
        new_bear = bear

    total = new_bull + new_base + new_bear
    if total <= 0:
        return bull, base, bear, []
    return new_bull / total, new_base / total, new_bear / total, notes


def packet_to_calibration_context(packet: dict) -> str:
    """Render the packet as a markdown block for the Lead Analyst system
    prompt. Lives at the `{calibration_section}` placeholder."""
    if not packet:
        return ""
    g = packet.get("growth") or {}
    m = packet.get("margin") or {}
    em = packet.get("exit_multiple") or {}
    w = packet.get("wacc") or {}
    flags = packet.get("flags") or []

    out = [
        "## Pre-computed Assumption Packet (Level-3 researcher)",
        "The Haiku researcher has pre-populated DCF overrides with the following "
        "assumptions. They apply to your `run_custom_dcf` calls automatically "
        "(precedence: run_override > calibrator > default). You may further "
        "override any field via `propose_assumption_override` with a cited reason.",
        "",
        "- **Growth (base/bull/bear)**: "
        f"{g.get('base')}/{g.get('bull')}/{g.get('bear')}",
        f"  - Rationale: {g.get('rationale', '—')}",
        f"- **Margin (start → y5)**: {m.get('start')} → {m.get('y5')}",
        f"  - Rationale: {m.get('rationale', '—')}",
        f"- **Exit multiple (EV/EBITDA)**: {em.get('value')} "
        f"(peer median {em.get('peer_median')})",
        f"  - Rationale: {em.get('premium_discount_rationale', '—')}",
        f"- **Terminal growth**: {packet.get('terminal_growth')}",
        f"- **WACC inputs**: risk_free={w.get('risk_free')}, beta={w.get('beta')}, "
        f"cost_of_debt={w.get('cost_of_debt')}",
        f"  - Rationale: {w.get('rationale', '—')}",
    ]
    if flags:
        out.append(f"- **Flags**: {', '.join(flags)}")
    return "\n".join(out)
