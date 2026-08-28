"""
Quant Briefing Builder — packages all deterministic quant outputs
into a structured document for LLM analyst consumption.

The briefing is the single input to the adversarial debate (bull/bear/arbitrator).
It replaces the raw filing excerpts + minimal context the LLM used to receive,
giving it rich, pre-computed quantitative data to reason about.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, asdict
from typing import Any

log = logging.getLogger(__name__)

QUANT_BRIEFING_ENABLED = os.getenv("QUANT_BRIEFING_ENABLED", "1").lower() in ("1", "true", "yes")
# Phase 3 — surface forward-dated material news events (PDUFA targets, launches,
# regulatory decisions) as catalysts alongside earnings. Default off.
CATALYSTS_FROM_NEWS_ENABLED = os.getenv("CATALYSTS_FROM_NEWS_ENABLED", "0").lower() in ("1", "true", "yes")
# news event_types whose horizon implies a forward, datable catalyst
_FORWARD_NEWS_TYPES = (
    "pdufa_target_date_assigned", "product_launch", "regulatory_action",
    "m_and_a", "litigation", "customer_event",
)


# ── Phase A2: narrative ↔ cash-flow contradiction tunables ──────────────────
def _narrative_cashflow_enabled() -> bool:
    return os.getenv("FQ_NARRATIVE_CASHFLOW_ENABLED", "1").lower() in ("1", "true", "yes")


def _implied_brief_enabled() -> bool:
    # Read-only implied-expectations block in the briefing. DEFAULT ON as of
    # 2026-08-27 — see the note on Settings.XE_IMPLIED_BRIEF. Set the env var
    # to "0" to ship-dark it again.
    return os.getenv("XE_IMPLIED_BRIEF", "1").lower() in ("1", "true", "yes")


def _render_implied_expectations(imp: dict | None) -> str | None:
    """Render the persisted/inline implied-expectations dict as a read-only
    briefing block. Frames the price as the QUESTION ("the market is pricing a
    pXX growth path") rather than an anchor. Returns None when unavailable or
    not invertible (sector routing)."""
    if not isinstance(imp, dict) or not imp.get("ok"):
        return None
    lines = ["### IMPLIED EXPECTATIONS (what the current price is pricing in)"]
    if not imp.get("invertible"):
        reason = imp.get("reason") or "not_invertible"
        methods = imp.get("sector_methods")
        lines.append(f"  Not FCF-invertible for this name ({reason}).")
        if methods:
            lines.append(f"  Use instead: {', '.join(methods)}.")
        return "\n".join(lines)
    implied = imp.get("implied") or {}
    g0 = implied.get("g0")
    c5 = implied.get("implied_5y_cagr")
    mstar = implied.get("terminal_margin")
    gd = imp.get("growth_durability_pct")
    # Only the growth path is jointly solved in both solve methods; margin/fade
    # are market-implied only when the multi-driver Newton-KKT solve converged
    # (else they're the frozen cohort prior — don't mislabel them as implied).
    solve = imp.get("solve") or {}
    multi = bool(solve.get("multi_driver"))
    bound_side = solve.get("bound_side")
    if bound_side in ("ceiling", "floor") and c5 is not None:
        # Spot lies beyond the reachable driver range — a one-sided bound, not a
        # precise percentile (finding #1: never assert a precise pXX read from a
        # non-reproducing vector).
        rel = "at least" if bound_side == "ceiling" else "at most"
        edge = "ceiling" if bound_side == "ceiling" else "floor"
        lines.append(
            f"  Market prices {rel} a top-of-model growth path (implied 5y "
            f"revenue CAGR {'≥' if bound_side == 'ceiling' else '≤'} {c5*100:.1f}%; "
            f"growth pinned at the model {edge})."
        )
    elif c5 is not None and gd is not None:
        lines.append(
            f"  Market prices a p{int(round(gd*100))} growth-durability path "
            f"(implied 5y revenue CAGR {c5*100:.1f}%; year-1 {g0*100:.1f}%)."
        )
    elif c5 is not None:
        lines.append(f"  Implied 5y revenue CAGR {c5*100:.1f}% (year-1 {g0*100:.1f}%).")
    if mstar is not None and multi:
        lines.append(f"  Implied steady-state EBITDA margin: {mstar*100:.1f}%.")
    # The path, not just the rate. A rate cannot be checked against a printed
    # quarter and cannot be decomposed onto a segment; a path can do both, and
    # it is what makes the falsifier proportionate -- one miss updates the rate
    # still required over the REMAINING horizon rather than refuting the whole
    # five-year claim.
    path = imp.get("required_path") or []
    if path:
        lines.append("  For that price to be right, revenue and margin have to reach:")
        for r in path[:5]:
            rev = r.get("revenue")
            m = r.get("ebitda_margin")
            g = r.get("revenue_growth")
            if rev is None or m is None:
                continue
            rev_s = (f"${rev/1e9:,.1f}bn" if abs(rev) >= 1e9 else f"${rev/1e6:,.0f}mn")
            lines.append(
                f"    FY+{r.get('year')}   {rev_s:>12s}  "
                f"({g*100:+.1f}% growth)   {m*100:.1f}% EBITDA margin"
            )
        lines.append("    (explicit horizon continues past FY+5; first five shown)")
    dual = imp.get("dual") or {}
    if dual.get("implied_erp") is not None:
        lines.append(
            f"  Dual check — if consensus growth is right, the price implies a "
            f"{dual['implied_erp']*100:.1f}% equity risk premium."
        )
    pdp = imp.get("per_driver_percentiles") or {}
    md = pdp.get("margin_delta_5y") or {}
    if multi and md.get("percentile") is not None:
        lines.append(
            f"  Implied 5y margin change sits at p{int(round(md['percentile']*100))} "
            f"of the cohort's realized margin moves."
        )
    if imp.get("interpretation"):
        lines.append(f"  → {imp['interpretation']}")
    # The frontier, when the solve produced one. Without it this block states a
    # single implied growth rate as though the model knew it, when the price is
    # equally consistent with lower growth and expanding margins. Measured
    # across ru:v2 on the production kernel: median span 17.1pp, 97% of names
    # above 5pp, none below 2pp.
    fr = imp.get("frontier") if isinstance(imp.get("frontier"), dict) else None
    if fr and fr.get("ok"):
        if fr.get("interpretation"):
            lines.append(f"  {fr['interpretation']}")
        rng = fr.get("cagr_range") or []
        if len(rng) == 2:
            lines.append(
                f"  The growth figure above is ONE point on that range "
                f"({rng[0] * 100:.1f}%-{rng[1] * 100:.1f}%), picked because it is "
                f"the least unusual against base rates — not because the price "
                f"identifies it."
            )

    # Per-segment requirement. The group figure is not a claim anyone can hold
    # a view on; "iPhone has to go from 8.8% to 11%" is.
    dec = imp.get("decomposition") if isinstance(imp.get("decomposition"), dict) else None
    if dec and dec.get("ok") and dec.get("segments"):
        lines.append(f"  For that group rate, holding every other segment at its own history:")
        for seg in dec["segments"][:4]:
            req, own = seg.get("required_cagr"), seg.get("own_trailing_cagr")
            if req is None:
                lines.append(f"    - {seg['name'][:38]}: not the constraint "
                             f"(the rest already exceeds the implied total)")
                continue
            own_s = f"{own * 100:.1f}%" if own is not None else "n/a"
            gap = seg.get("gap_vs_own_history_pp")
            gap_s = f", {gap:+.1f}pp vs its own history" if gap is not None else ""
            lines.append(f"    - {seg['name'][:38]} ({seg['share_of_revenue'] * 100:.0f}% of "
                         f"revenue): needs {req * 100:.1f}% vs {own_s}{gap_s}")
    elif dec and dec.get("reason") == "segments_do_not_reconcile":
        lines.append(f"  No segment decomposition: the filer's segment rows sum to "
                     f"{dec.get('ratio')}x company revenue, so their shares are not "
                     f"a partition of the business.")

    lines.append("  (Read-only expectations context — not a target. Ask: is each "
                 "implied driver too high or too low vs base rates + evidence?)")
    return "\n".join(lines)


def _f(env: str, default: float) -> float:
    try:
        return float(os.getenv(env, str(default)))
    except (TypeError, ValueError):
        return default


def _growth_narrative_is_positive(filing_sentiment: dict | None,
                                   consensus: dict | None) -> str | None:
    """Return a short description of the positive growth narrative if one is
    present (guidance raised, or estimate-revision momentum positive), else None.
    Used to gate the cash-flow contradiction check — a divergence only matters
    when management/Street are framing growth UP."""
    fs = filing_sentiment or {}
    c = consensus or {}
    gd = str(fs.get("guidance_direction") or "").lower()
    if gd in ("raised", "raise", "up", "positive", "increased"):
        return "management guidance raised"
    rev = str(c.get("revision_momentum_90d") or "").lower()
    if any(k in rev for k in ("positive", "up", "rising", "upward")):
        return "estimate revisions trending up"
    return None


def _narrative_cashflow_tension(forensic: dict | None,
                                filing_sentiment: dict | None,
                                consensus: dict | None) -> list[str]:
    """Deterministic narrative-vs-cash-flow contradiction detector.

    Emits a human-readable tension string for each cash-flow / accrual red flag
    that co-occurs with a positive growth narrative. Pure function; returns []
    when there is no data or no divergence. Never raises.
    """
    out: list[str] = []
    f = forensic or {}
    narrative = _growth_narrative_is_positive(filing_sentiment, consensus)
    if not narrative:
        return out

    cfo_ni = f.get("cash_conversion_ratio")
    if isinstance(cfo_ni, (int, float)) and cfo_ni < _f("FQ_CFO_NI_MIN", 0.80):
        out.append(
            f"{narrative}, but cash conversion is weak (CFO/NI {cfo_ni:.2f}x) — "
            f"earnings are not converting to cash."
        )

    arg = f.get("receivables_vs_revenue_growth")
    if isinstance(arg, (int, float)) and arg > _f("FQ_AR_REV_GAP_BPS", 0.08):
        out.append(
            f"{narrative}, but receivables are growing {arg*100:+.1f}pp faster than "
            f"revenue — possible channel stuffing / pull-forward."
        )

    if str(f.get("inventory_trend") or "").lower() == "building":
        out.append(
            f"{narrative}, but inventory is building — at odds with an efficiency / "
            f"demand-strength framing."
        )

    es = f.get("earnings_sustainability")
    if isinstance(es, (int, float)) and es < _f("FQ_EARN_SUST_MIN", 0.50):
        out.append(
            f"{narrative}, but earnings sustainability is low ({es:.2f}) — the "
            f"earnings base is accrual-reliant."
        )
    return out


@dataclass
class QuantBriefing:
    """Structured quant data package for LLM analyst consumption."""

    symbol: str
    name: str | None = None
    sector: str | None = None
    current_price: float | None = None

    # ── Valuation (per-method detail + dispersion) ──────────────────────
    valuation_methods: list[dict] = field(default_factory=list)
    target_range: dict = field(default_factory=dict)
    dispersion: dict = field(default_factory=dict)
    upside_to_base: float | None = None

    # ── Quality & Forensic ──────────────────────────────────────────────
    forensic: dict | None = None

    # ── Fundamentals (from company_facts) ───────────────────────────────
    fundamentals: dict = field(default_factory=dict)

    # ── Consensus & Sell-Side ───────────────────────────────────────────
    consensus: dict | None = None
    sell_side: dict | None = None

    # ── Technical ───────────────────────────────────────────────────────
    technicals: dict = field(default_factory=dict)

    # ── Sentiment & Insider ─────────────────────────────────────────────
    filing_sentiment: dict | None = None
    risk_factor_diff: dict | None = None
    insider: dict | None = None

    # ── Sector context ──────────────────────────────────────────────────
    sector_medians: dict = field(default_factory=dict)

    # ── Forward model (active_coverage only) ────────────────────────────
    forward_model: dict | None = None

    # ── Implied expectations (Expectations Engine Phase 1, read-only) ────
    #    What the market price implies vs base rates — gated XE_IMPLIED_BRIEF.
    implied_expectations: dict | None = None

    # ── Comps (if available) ────────────────────────────────────────────
    comps: dict | None = None

    # ── Quant scores (universe_scorer baseline) ─────────────────────────
    quant_baseline: dict | None = None

    # ── Evidence provenance ledger (WS0) — populated by to_llm_context;
    #    read by analyst.py to persist checklist_json.evidence_provenance. ──
    _evidence_ledger: dict | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_llm_context(self) -> str:
        """Compact structured text (~2500 tokens) optimized for LLM consumption."""
        # D1 (2026-05-20) — stamp the briefing with today's date so the
        # agent has a temporal anchor when reading dated artifacts later
        # in this text (filed_at, as_of, run_ts, etc.). Without this the
        # LA had no way to evaluate "is this 18-month-old risk factor
        # still operative?" — the AAPL/tariff failure case.
        from datetime import datetime as _dt, timezone as _tz
        today_str = _dt.now(_tz.utc).strftime("%Y-%m-%d")

        # WS0 — track which env-gated dynamic blocks actually render so the
        # provenance ledger reflects them.
        _dyn_present = {"top_down": False, "news": False, "recent_quarter": False,
                        "peer_crossread": False, "regulatory": False, "alt_demand": False}

        lines: list[str] = []
        lines.append(f"## QUANT BRIEFING: {self.symbol}")
        lines.append(f"Briefing assembled: {today_str} (UTC)")
        if self.name:
            lines.append(f"Company: {self.name} | Sector: {self.sector or 'Unknown'}")
        if self.current_price:
            lines.append(f"Price: ${self.current_price:.2f}")
        lines.append("")

        # ── Valuation Methods ───────────────────────────────────────
        # IMPORTANT: these targets come from the firm's own internal
        # quant model — DCF, forward P/E × consensus EPS, peer regression.
        # They are NOT analyst consensus PT. The only "consensus PT" the
        # agent should cite in narrative output is in the SELL-SIDE block
        # below.
        lines.append("### INTERNAL MODEL VALUATION (NOT analyst consensus)")
        if self.valuation_methods:
            for vm in self.valuation_methods:
                lines.append(
                    f"  [internal] {vm.get('method', '?')}: ${vm.get('target', 0):.2f} "
                    f"(weight {vm.get('weight', 0):.2f})"
                )
        tr = self.target_range
        if tr.get("available"):
            lines.append(
                f"  → Blended internal target: ${tr.get('target_base', 0):.2f} "
                f"[${tr.get('target_low', 0):.2f} - ${tr.get('target_high', 0):.2f}]"
            )
            lines.append(f"  → Confidence: {tr.get('confidence', 0):.0%}")
        elif tr.get("reason"):
            lines.append(f"  → Target UNAVAILABLE: {tr.get('reason')}")
        if self.upside_to_base is not None:
            lines.append(f"  → Implied upside: {self.upside_to_base:.1%}")

        # ── Dispersion ──────────────────────────────────────────────
        disp = self.dispersion
        if disp.get("spread_pct") is not None:
            lines.append(f"\n### VALUATION DISPERSION")
            lines.append(f"  Spread: {disp['spread_pct']:.1%} across {disp.get('anchor_count', 0)} methods")
            if disp.get("min_method") and disp.get("max_method"):
                lines.append(
                    f"  Most bearish: {disp['min_method']} (${disp.get('min_target', 0):.2f})"
                )
                lines.append(
                    f"  Most bullish: {disp['max_method']} (${disp.get('max_target', 0):.2f})"
                )
            if disp.get("interpretation"):
                lines.append(f"  Note: {disp['interpretation']}")

        # ── Top-down macro / industry / sector / theme block ────────
        # Phase 6 — env-gated single-block injection. Empty when
        # TOP_DOWN_BRIEFING_ENABLED=false or underlying tables empty.
        try:
            from .top_down_briefing import build_top_down_block
            top_down = build_top_down_block(
                symbol=self.symbol, sector=self.sector, industry=None,
            )
            if top_down:
                lines.append("")
                lines.append(top_down)
                _dyn_present["top_down"] = True
        except Exception as _e:
            log.debug("quant_briefing top_down injection failed: %s", _e)

        # ── Forensic / Quality ──────────────────────────────────────
        if self.forensic:
            lines.append(f"\n### FORENSIC QUALITY")
            f = self.forensic
            if f.get("piotroski_f") is not None:
                lines.append(f"  Piotroski F-score: {f['piotroski_f']}/9")
            if f.get("beneish_m") is not None:
                flag = " ⚠ MANIPULATION RISK" if f.get("beneish_flag") else ""
                lines.append(f"  Beneish M-score: {f['beneish_m']:.2f}{flag}")
            if f.get("accruals_ratio") is not None:
                lines.append(f"  Accruals ratio: {f['accruals_ratio']:.3f}")
            if f.get("cash_conversion_ratio") is not None:
                lines.append(
                    f"  Cash conversion (CFO/NI): {f['cash_conversion_ratio']:.2f}x"
                    + ("  ⚠ earnings not fully backed by cash"
                       if f["cash_conversion_ratio"] < 0.8 else "")
                )
            # Phase A1 — surface the extended earnings-quality / working-capital
            # metrics that fetch_forensic_signals already returns but the briefing
            # previously dropped. These are the cash-flow-vs-narrative tells a
            # professional analyst reads.
            arg = f.get("receivables_vs_revenue_growth")
            if arg is not None:
                lines.append(
                    f"  Receivables vs revenue growth: {arg*100:+.1f}pp"
                    + ("  ⚠ AR outpacing sales (revenue-quality risk)"
                       if arg > 0.08 else "")
                )
            if f.get("inventory_trend"):
                days = f.get("inventory_days")
                days_str = f" ({days:.0f}d)" if isinstance(days, (int, float)) else ""
                lines.append(f"  Inventory trend: {f['inventory_trend']}{days_str}")
            if f.get("cash_conversion_cycle") is not None:
                lines.append(f"  Cash conversion cycle: {f['cash_conversion_cycle']:.0f} days")
            if f.get("earnings_sustainability") is not None:
                lines.append(
                    f"  Earnings sustainability: {f['earnings_sustainability']:.2f}"
                    f"  [0–1; lower = more accrual-reliant]"
                )

        # ── Narrative vs. cash flow (Phase A2) ──────────────────────
        # Deterministic cross-check: does the company's growth NARRATIVE
        # (guidance direction, estimate-revision momentum) match the cash-flow
        # REALITY (CFO/NI, receivables vs revenue, inventory build)? A confirmed
        # divergence is a market/forensic-grounded bear signal — NOT filing tone.
        if _narrative_cashflow_enabled():
            tensions = _narrative_cashflow_tension(
                self.forensic, self.filing_sentiment, self.consensus
            )
            lines.append("\n### NARRATIVE vs. CASH FLOW")
            if tensions:
                for t in tensions:
                    lines.append(f"  ⚠ {t}")
            else:
                lines.append(
                    "  No narrative/cash-flow divergence detected "
                    "(growth framing and cash-flow quality are consistent, "
                    "or insufficient data)."
                )

        # ── Risk-factor evolution YoY (Phase B) ─────────────────────
        # Newly-added / escalated risk factors are higher-signal than risks that
        # persist verbatim filing-to-filing (boilerplate). A high boilerplate
        # ratio means the risk section carries little incremental information.
        rfd = self.risk_factor_diff
        if rfd and rfd.get("ok") and rfd.get("has_prior"):
            lines.append("\n### RISK-FACTOR EVOLUTION (YoY)")
            lines.append(
                f"  vs prior filing ({rfd.get('prior_as_of','?')[:10]}): "
                f"{rfd.get('n_new',0)} new, {rfd.get('n_escalated',0)} escalated, "
                f"{rfd.get('n_dropped',0)} dropped; "
                f"boilerplate ratio {rfd.get('boilerplate_ratio',0)*100:.0f}% "
                f"(share of risks unchanged year-over-year — high = low new disclosure value)."
            )
            for nr in (rfd.get("new_risks") or [])[:6]:
                lines.append(
                    f"  NEW risk [{nr.get('category')}/{nr.get('severity')}]: {nr.get('title')}"
                )
            for es in (rfd.get("escalated") or [])[:4]:
                lines.append(
                    f"  ESCALATED [{es.get('category')}]: {es.get('title')} "
                    f"({es.get('from')} → {es.get('to')})"
                )

        # ── Fundamentals ────────────────────────────────────────────
        if self.fundamentals:
            lines.append(f"\n### FUNDAMENTALS")
            fun = self.fundamentals
            for key in ("revenue_3y_cagr", "ebitda_margin", "roe", "fcf_yield",
                        "pe_fwd", "ps_fwd", "ev_ebitda", "debt_to_equity"):
                v = fun.get(key)
                if v is not None:
                    label = key.replace("_", " ").title()
                    suffix = ""
                    if key == "ebitda_margin":
                        label = "Operating Margin (EBIT proxy)"
                        suffix = " [Note: not true EBITDA — excludes D&A]"
                    if isinstance(v, float) and abs(v) < 10:
                        lines.append(f"  {label}: {v:.2f}{suffix}")
                    else:
                        lines.append(f"  {label}: {v}{suffix}")

        # ── Consensus ───────────────────────────────────────────────
        if self.consensus:
            lines.append(f"\n### CONSENSUS ESTIMATES")
            c = self.consensus
            if c.get("ntm_eps_est"):
                lines.append(f"  NTM EPS: ${c['ntm_eps_est']:.2f}")
            if c.get("num_analysts"):
                lines.append(f"  Analyst coverage: {c['num_analysts']} analysts")
            if c.get("revision_momentum_90d"):
                lines.append(f"  Revision momentum (90d): {c['revision_momentum_90d']}")
            if c.get("beat_streak") is not None:
                lines.append(f"  Beat streak: {c['beat_streak']} quarters")
            if c.get("beat_rate_8q") is not None:
                lines.append(f"  Beat rate (8Q): {c['beat_rate_8q']:.0%}")
            # Consensus conviction block
            if c.get("eps_dispersion") is not None:
                lines.append(f"\n### CONSENSUS CONVICTION")
                lines.append(f"  EPS estimate range: ${c.get('eps_est_low', 0):.2f} - ${c.get('eps_est_high', 0):.2f}")
                lines.append(f"  EPS dispersion: {c['eps_dispersion']:.1%} ({c.get('dispersion_signal', 'unknown')})")
                if c.get("sell_side_dispersion") is not None:
                    lines.append(f"  PT dispersion: {c['sell_side_dispersion']:.1%}")
                if c.get("num_analysts"):
                    lines.append(f"  Coverage depth: {c['num_analysts']} analysts")
                if c.get("consensus_conviction"):
                    lines.append(f"  Conviction composite: {c['consensus_conviction']}")

        # ── Sell-Side ───────────────────────────────────────────────
        # Backfill an empty sell-side consensus from the authoritative ranged
        # source. fetch_sell_side_consensus returns {} for some names (e.g. META)
        # that DO have a real consensus via fetch_consensus_signals; with an
        # empty block the LA has no Street PT to anchor on and editorializes the
        # consensus (observed 2026-06-29: META variant said "Street near today's
        # price" while the real consensus was $827.50). No-op when the prepared
        # block already carries a target_mean.
        ss = dict(self.sell_side) if isinstance(self.sell_side, dict) else {}
        if not ss.get("target_mean"):
            try:
                from .consensus_engine import get_guarded_consensus_target
                _gt = get_guarded_consensus_target(self.symbol) or {}
                _am = _gt.get("mean")
                if _am:
                    ss.setdefault("target_mean", _am)
                    ss.setdefault("target_high", _gt.get("high") or _am)
                    ss.setdefault("target_low", _gt.get("low") or _am)
            except Exception:
                pass
        if ss:
            lines.append(f"\n### SELL-SIDE ANALYST CONSENSUS (the only valid \"consensus PT\")")
            counts = ss.get("counts") or {}
            if counts:
                total = sum(counts.values())
                buy = counts.get("strong_buy", 0) + counts.get("buy", 0)
                lines.append(
                    f"  Ratings: {buy} Buy / {counts.get('hold', 0)} Hold / "
                    f"{counts.get('sell', 0) + counts.get('strong_sell', 0)} Sell "
                    f"({buy/total:.0%} Buy)" if total > 0 else "  No ratings"
                )
            # Degenerate-target guard (2026-06-29): the FMP price-target
            # endpoint intermittently persists a zero-dispersion triad
            # (mean == high == low, e.g. META $735/$735/$735) into
            # sell_side_ratings. Surfacing it here as "the canonical consensus"
            # makes the LA cite a corrupt number and author a variant that
            # contradicts the authoritative ranged consensus (META $827.50,
            # $700-$910) — an observed verdict-incoherence. Replace a degenerate
            # triad with the ranged value from fetch_consensus_signals (which
            # already skips degenerate rows); if none is trustworthy, suppress
            # the PT line so the LA never anchors on a corrupt consensus.
            # No-op for normal names (the guard returns False → output is
            # byte-identical).
            t_low = ss.get("target_low")
            t_mean = ss.get("target_mean")
            t_high = ss.get("target_high")
            n_analysts = ss.get("num_analysts")
            try:
                from .consensus_engine import (
                    _consensus_target_degenerate,
                    fetch_consensus_signals,
                )
                if t_mean and _consensus_target_degenerate(
                    t_mean, t_high, t_low, n_analysts or None
                ):
                    sig = fetch_consensus_signals(self.symbol) or {}
                    a_mean = sig.get("sell_side_pt_mean")
                    a_high = sig.get("sell_side_pt_high")
                    a_low = sig.get("sell_side_pt_low")
                    if a_mean and not _consensus_target_degenerate(
                        a_mean, a_high, a_low, None
                    ):
                        t_low, t_mean, t_high = a_low or a_mean, a_mean, a_high or a_mean
                    else:
                        t_mean = None  # no trustworthy consensus → suppress
            except Exception as _e:
                log.debug(
                    "quant_briefing degenerate-consensus guard failed for %s: %s",
                    self.symbol, _e,
                )
            if t_mean:
                # Surface freshness so the LLM can recognize the briefing
                # is post-its-training-cutoff and defer to it over its
                # prior. Format: "PT: $L - $M - $H (n=N, as of YYYY-MM-DD)".
                # Without the (as of) annotation the agent often pulls from
                # training-data prior on a symbol's analyst targets and
                # editorializes — observed MSFT case (2026-05-07) where
                # agent cited "$584" while stored mean was $551.75 from
                # 2026-04-09.
                meta_parts: list[str] = []
                if n_analysts:
                    meta_parts.append(f"n={n_analysts}")
                last_updated = ss.get("last_updated") or ss.get("ratings_fetched_at")
                if last_updated:
                    # Truncate to YYYY-MM-DD for readability.
                    date_str = str(last_updated)[:10]
                    if date_str:
                        meta_parts.append(f"as of {date_str}")
                meta_suffix = f" ({', '.join(meta_parts)})" if meta_parts else ""
                lines.append(
                    f"  PT: ${(t_low or 0):.0f} - ${(t_mean or 0):.0f} - "
                    f"${(t_high or 0):.0f}{meta_suffix}"
                )
                lines.append(
                    f"  # ↑ This $L - $M - $H is the canonical analyst "
                    f"consensus. Cite verbatim or omit; never paraphrase or "
                    f"substitute internal model targets here."
                )
            # Analyst signals that should SHAPE scenarios (not just the PT).
            # Co-locate the forward analyst views — revision momentum, beat
            # track record, rating skew — so the LA cites them in the matching
            # bull/base/bear scenario (WS2 requires ≥1 such citation).
            c = self.consensus or {}
            ss_signals: list[str] = []
            if c.get("revision_momentum_90d"):
                ss_signals.append(f"estimate revisions (90d): {c['revision_momentum_90d']}")
            if c.get("beat_rate_8q") is not None:
                ss_signals.append(f"beat rate (8Q): {c['beat_rate_8q']:.0%}")
            if counts:
                _tot = sum(counts.values())
                _buy = counts.get("strong_buy", 0) + counts.get("buy", 0)
                _sell = counts.get("sell", 0) + counts.get("strong_sell", 0)
                if _tot:
                    ss_signals.append(f"rating skew: {_buy} buy / {_sell} sell of {_tot}")
            if ss_signals:
                lines.append(
                    "  Analyst signals to weigh INTO the scenarios "
                    "(rising revisions/upgrades → lift base/bull; cuts/downgrades → "
                    f"weight bear): {'; '.join(ss_signals)}."
                )

        # ── Technical ───────────────────────────────────────────────
        if self.technicals:
            lines.append(f"\n### TECHNICAL SIGNALS")
            t = self.technicals
            if t.get("rsi_14") is not None:
                lines.append(f"  RSI-14: {t['rsi_14']:.1f} ({t.get('rsi_signal', 'neutral')})")
            if t.get("ma_cross"):
                lines.append(f"  MA cross: {t['ma_cross']}")
            for period in ("1m", "3m", "6m", "12m"):
                key = f"price_momentum_{period}"
                v = t.get(key)
                if v is not None:
                    lines.append(f"  Momentum {period}: {v:+.1%}")
            if t.get("ann_vol") is not None:
                lines.append(f"  Annualized vol: {t['ann_vol']:.1%}")
            if t.get("var_95_1d") is not None:
                lines.append(f"  VaR (95%, 1d): {t['var_95_1d']:.2%}")

            # Extended technicals (Phase 3A)
            _has_ext = any(t.get(k) is not None for k in (
                "macd_signal_str", "bb_pct_b", "obv_trend", "stoch_signal", "pivot",
            ))
            if _has_ext:
                lines.append(f"\n### TECHNICAL SIGNALS (EXTENDED)")
                if t.get("macd_signal_str"):
                    lines.append(
                        f"  MACD(12,26,9): {t['macd_signal_str']}"
                        f" (histogram {t.get('macd_histogram', 0):+.4f})"
                    )
                if t.get("bb_pct_b") is not None:
                    squeeze_tag = " [SQUEEZE]" if t.get("bb_squeeze") else ""
                    lines.append(f"  Bollinger %B: {t['bb_pct_b']:.2f}{squeeze_tag}")
                if t.get("obv_trend"):
                    div_tag = " [DIVERGENCE]" if t.get("obv_divergence") else ""
                    lines.append(f"  OBV trend: {t['obv_trend']}{div_tag}")
                if t.get("volume_climax"):
                    lines.append(f"  Volume climax: {t['volume_climax']}")
                if t.get("stoch_k") is not None:
                    lines.append(
                        f"  Stochastic(14,3): %K={t['stoch_k']:.0f} %D={t.get('stoch_d', 0):.0f}"
                        f" ({t.get('stoch_signal', 'neutral')})"
                    )
                if t.get("pivot") is not None:
                    lines.append(
                        f"  Pivot levels: S1=${t.get('pivot_s1', 0):.2f}"
                        f" / P=${t['pivot']:.2f}"
                        f" / R1=${t.get('pivot_r1', 0):.2f}"
                    )

        # ── Filing Sentiment ────────────────────────────────────────
        if self.filing_sentiment:
            lines.append(f"\n### FILING SENTIMENT (company's own framing — cross-check vs independent signals)")
            fs = self.filing_sentiment
            if fs.get("management_tone"):
                lines.append(
                    f"  Management tone (company framing, NOT a verdict input on its own): "
                    f"{fs['management_tone']}"
                )
            if fs.get("guidance_direction"):
                lines.append(f"  Guidance: {fs['guidance_direction']}")
            if fs.get("key_themes"):
                lines.append(f"  Key themes: {', '.join(fs['key_themes'][:5])}")
            flags = []
            if fs.get("legal_proceedings_flag"):
                flags.append("⚠ Legal proceedings")
            if fs.get("material_weakness_flag"):
                flags.append("⚠ Material weakness")
            if fs.get("management_change_flag"):
                flags.append("⚠ Management change")
            if flags:
                lines.append(f"  Flags: {', '.join(flags)}")

        # ── Insider Activity ────────────────────────────────────────
        if self.insider:
            lines.append(f"\n### INSIDER ACTIVITY")
            ins = self.insider
            if ins.get("net_buy_90d_usd") is not None:
                lines.append(f"  Net buy (90d): ${ins['net_buy_90d_usd']:,.0f}")
            if ins.get("cluster_buy_flag"):
                lines.append(
                    f"  ⚡ Cluster buy: {ins.get('cluster_buy_count', '?')} insiders "
                    f"within {ins.get('cluster_buy_window_days', '?')} days"
                )
            if ins.get("short_interest_pct") is not None:
                trend = f" ({ins['short_interest_trend']})" if ins.get("short_interest_trend") else ""
                lines.append(f"  Short interest: {ins['short_interest_pct']:.1f}%{trend}")

        # ── Forward Model (if available) ────────────────────────────
        if self.forward_model:
            lines.append(f"\n### FORWARD MODEL (DCF)")
            fm = self.forward_model
            iv = fm.get("intrinsic_value_json") or {}
            if iv:
                for scenario in ("bull", "base", "bear"):
                    v = iv.get(scenario)
                    if v is not None:
                        lines.append(f"  {scenario.title()} case IV: ${v:.2f}")
            if fm.get("wacc"):
                lines.append(f"  WACC: {fm['wacc']:.1%}")
            rdcf = fm.get("reverse_dcf_json") or {}
            if rdcf.get("implied_growth"):
                lines.append(f"  Reverse DCF implied growth: {rdcf['implied_growth']:.1%}")

        # ── Comps (if available) ────────────────────────────────────
        if self.comps:
            lines.append(f"\n### COMPARABLE COMPANIES")
            comp = self.comps
            if comp.get("valuation_band"):
                lines.append(f"  Valuation band: {comp['valuation_band']}")
            if comp.get("relative_value_pct") is not None:
                lines.append(f"  Relative value: {comp['relative_value_pct']:+.1f}% vs peers")
            if comp.get("regression_implied_value"):
                lines.append(f"  Regression-implied value: ${comp['regression_implied_value']:.2f}")
            if comp.get("peer_symbols"):
                lines.append(f"  Peers: {', '.join(comp['peer_symbols'][:8])}")

        # ── Peer cross-read (Phase 3 — INDEPENDENT triangulation) ───
        # Triangulates the company's OWN growth/guidance narrative against
        # what peers independently report. A guidance divergence (company
        # raising while the cohort lowers) is an independent flag to scrutinise
        # the company's story rather than take it at face value.
        try:
            from .peer_crossread import fetch_peer_crossread
            xr = fetch_peer_crossread(self.symbol)
            if xr:
                lines.append("\n### PEER CROSS-READ (independent triangulation)")
                if xr.get("growth_vs_peers"):
                    lines.append(
                        f"  Growth vs peers: {xr['growth_vs_peers']} "
                        f"(subject {xr.get('subject_growth_5y')} vs peer median "
                        f"{xr.get('peer_median_growth_5y')}, n={xr.get('peer_count')})"
                    )
                if xr.get("subject_guidance"):
                    mix = xr.get("peer_guidance_mix") or {}
                    lines.append(
                        f"  Guidance: company {xr['subject_guidance']}; peer cohort "
                        f"{xr.get('peer_guidance_direction')} "
                        f"(raised {mix.get('raised',0)} / lowered {mix.get('lowered',0)} / "
                        f"maintained {mix.get('maintained',0)})"
                    )
                if xr.get("guidance_divergence"):
                    lines.append(
                        "  ⚠ DIVERGENCE: company guidance runs OPPOSITE its peers — "
                        "weigh this independent signal against management's framing."
                    )
                _dyn_present["peer_crossread"] = True
        except Exception as _e:
            log.debug("quant_briefing peer_crossread failed for %s: %s", self.symbol, _e)

        # ── Regulatory / government (Phase 3 — INDEPENDENT, cached) ─
        try:
            from .regulatory_engine import fetch_regulatory_signal
            reg = fetch_regulatory_signal(self.symbol)
            if reg and reg.get("note"):
                lines.append("\n### REGULATORY / GOVERNMENT (independent)")
                lines.append(f"  {reg['note']}")
                _dyn_present["regulatory"] = True
        except Exception as _e:
            log.debug("quant_briefing regulatory failed for %s: %s", self.symbol, _e)

        # ── DEF 14A proxy governance (B2.b — SELF_REPORTED but distinct
        # category from Item 1A; the proxy reveals governance / comp /
        # voting-record signals that financials don't carry). Renders only
        # when there's a fresh row + a meaningful summary.
        try:
            from .proxy_governance_engine import fetch_governance_signal
            gov = fetch_governance_signal(self.symbol)
            if gov and (gov.get("summary") or gov.get("red_flags") or gov.get("anti_takeover_provisions")):
                fy = gov.get("fiscal_year")
                fy_str = f"FY{fy}" if fy else "most recent"
                lines.append(
                    f"\n### GOVERNANCE (DEF 14A, {fy_str}, filed {gov.get('filing_date') or 'n/a'})"
                )
                if gov.get("summary"):
                    lines.append(f"  {gov['summary']}")
                # Quick-glance numerics
                bits: list[str] = []
                if gov.get("board_size"):
                    indep = gov.get("board_independence_pct")
                    if indep is not None:
                        bits.append(f"Board: {gov['board_size']} ({indep:.0f}% independent)")
                    else:
                        bits.append(f"Board: {gov['board_size']}")
                if gov.get("ceo_chair_combined") is True:
                    if gov.get("lead_independent_director_present"):
                        bits.append("CEO/Chair combined (LID present)")
                    else:
                        bits.append("CEO/Chair combined (NO LID)")
                pay_ratio = gov.get("ceo_pay_ratio")
                if pay_ratio is not None:
                    bits.append(f"CEO pay ratio {int(pay_ratio):,}x")
                sop = gov.get("say_on_pay_opposition_pct")
                if sop is not None and sop > 10:
                    bits.append(f"Say-on-pay opposition {sop:.0f}%")
                if bits:
                    lines.append("  " + " | ".join(bits))
                atps = gov.get("anti_takeover_provisions") or []
                if atps:
                    lines.append(
                        f"  Anti-takeover provisions: {', '.join(str(x) for x in atps[:5])}"
                    )
                red = gov.get("red_flags") or []
                if red:
                    lines.append("  Governance red flags:")
                    for rf in red[:5]:
                        if isinstance(rf, dict):
                            cat = rf.get("category") or "?"
                            sev = rf.get("severity") or ""
                            note = (rf.get("note") or "")[:180]
                            lines.append(f"    - [{sev}] {cat}: {note}")
                        else:
                            lines.append(f"    - {rf}")
                url = gov.get("source_url")
                if url:
                    lines.append(f"  (Source: {url})")
                _dyn_present["proxy_governance"] = True
        except Exception as _e:
            log.debug("quant_briefing proxy_governance failed for %s: %s", self.symbol, _e)

        # ── Schedule 13D / 13D-A activist filings (B2.a — INDEPENDENT) ──
        # Activist 5%+ stakes WITH intent-to-influence (13D, not the passive
        # 13G). Knowing an Elliott / Starboard / ValueAct letter dropped TODAY
        # is alpha vs reading about it in tomorrow's WSJ. Block renders only
        # for symbols with cached filings in the lookback window.
        try:
            from .activist_engine import fetch_activist_signal
            act = fetch_activist_signal(self.symbol)
            if act and act.get("count"):
                known_n = act.get("known_activist_count") or 0
                header = (
                    f"\n### ACTIVIST FILINGS (Schedule 13D / 13D-A, last 180 days, "
                    f"{act['count']} filing(s)"
                )
                if known_n:
                    header += f", {known_n} from recognized activist firms"
                else:
                    header += ", none from recognized activists — likely admin filings"
                header += ")"
                lines.append(header)
                known_filers = act.get("known_activist_filers") or []
                if known_filers:
                    lines.append(
                        f"  Recognized activists filing on this name: "
                        f"{', '.join(known_filers)}"
                    )
                most_recent = act.get("most_recent_at")
                if most_recent:
                    lines.append(f"  Most recent: {most_recent[:10]}")
                lines.append(
                    "  Filings (recognized activists first, then most recent; "
                    "LA can pull full text via SEC):"
                )
                for f in (act.get("filings") or [])[:5]:
                    if not isinstance(f, dict):
                        continue
                    fd = (f.get("filing_date") or "")[:10] or "n/a"
                    filer = f.get("filer_name") or "?"
                    form = f.get("form_type") or "?"
                    url = f.get("url") or ""
                    tag = "[ACTIVIST] " if f.get("is_known_activist") else ""
                    lines.append(f"    - {tag}[{fd}] {filer} ({form})  ({url})")
                _dyn_present["activist"] = True
        except Exception as _e:
            log.debug("quant_briefing activist failed for %s: %s", self.symbol, _e)

        # ── Short-seller report tracker (B1.a — INDEPENDENT, cached) ──
        # Hindenburg, Muddy Waters, Kerrisdale, Bear Cave et al. are
        # highly market-moving (20%+ single-session drops on report drop)
        # and their reports are frequently the catalyst the news pipeline
        # doesn't catch until downstream coverage. Surface ANY active
        # short-seller report in the 365-day window. Renders nothing when
        # the cached signal is empty (the LA should know the absence
        # too — no short reports is GOOD news, not noise).
        try:
            from .short_seller_engine import fetch_short_seller_signal
            ss = fetch_short_seller_signal(self.symbol)
            if ss and ss.get("count"):
                lines.append(
                    f"\n### SHORT-SELLER REPORTS (last 365 days, "
                    f"{ss['count']} report(s))"
                )
                firms = ss.get("firms") or []
                if firms:
                    lines.append(f"  Firms publishing: {', '.join(firms)}")
                most_recent = ss.get("most_recent_at")
                if most_recent:
                    lines.append(f"  Most recent: {most_recent[:10]}")
                lines.append("  Reports (most recent first):")
                for r in (ss.get("reports") or [])[:5]:
                    if not isinstance(r, dict):
                        continue
                    pub = (r.get("published_at") or "")[:10] or "n/a"
                    firm = r.get("firm") or "?"
                    title = (r.get("title") or "")[:140]
                    url = r.get("url") or ""
                    lines.append(f"    - [{pub}] {firm}: {title}  ({url})")
                _dyn_present["short_seller"] = True
        except Exception as _e:
            log.debug("quant_briefing short_seller failed for %s: %s", self.symbol, _e)

        # ── Clinical-trial pipeline (B2 — INDEPENDENT, cached) ──────
        # For pharma/biotech the clinical pipeline IS the valuation: Phase 3
        # readouts and PDUFA dates are the largest catalysts. The engine is
        # sector-gated so this block silently degrades to nothing for
        # non-pharma names (the fetch returns None). When data is present we
        # surface phase counts + the next 3 most catalyst-relevant trials.
        try:
            from .clinical_trials_engine import fetch_clinical_signal
            ct = fetch_clinical_signal(self.symbol)
            if ct and ct.get("note") and ct.get("note") != "no active clinical-trial signal":
                asof = ct.get("as_of") or "n/a"
                lines.append(
                    f"\n### CLINICAL TRIAL PIPELINE "
                    f"(ClinicalTrials.gov, as of {asof[:10]})"
                )
                lines.append(f"  {ct['note']}")
                notable = ct.get("notable_trials") or []
                if notable:
                    lines.append(
                        "  Most catalyst-relevant trials (sorted Phase 3 first, "
                        "then nearest primary completion):"
                    )
                    for tr in notable[:3]:
                        if not isinstance(tr, dict):
                            continue
                        phase = tr.get("phase") or "?"
                        nct = tr.get("nct_id") or ""
                        title = (tr.get("title") or "")[:120]
                        comp = (tr.get("primary_completion")
                                or tr.get("overall_completion") or "n/a")
                        conds = ", ".join(
                            (tr.get("conditions") or [])[:2]
                        )
                        cond_suffix = f" — {conds}" if conds else ""
                        lines.append(
                            f"    - [{phase}] {title} (primary completion {comp}, "
                            f"NCT={nct}){cond_suffix}"
                        )
                _dyn_present["clinical_trials"] = True
        except Exception as _e:
            log.debug("quant_briefing clinical_trials failed for %s: %s", self.symbol, _e)

        # ── PDUFA upcoming decisions (B1.c — INDEPENDENT, cached) ───
        # Pairs with the clinical-trial pipeline block above. CT.gov tells
        # the LA about ACTIVE studies; PDUFA tells it about pending FDA
        # rulings on already-filed NDAs/BLAs (which are the most material
        # binary catalysts for pharma). Surfaces as its own sub-block.
        try:
            from .pdufa_engine import fetch_pdufa_for_symbol
            pdufas = fetch_pdufa_for_symbol(self.symbol, company_name=self.name)
            if pdufas:
                lines.append(
                    f"\n### PDUFA UPCOMING DECISIONS "
                    f"(BioPharmCatalyst, next 12mo, {len(pdufas)} decision(s))"
                )
                lines.append(
                    "  FDA Prescription Drug User Fee Act target action dates "
                    "for filed NDAs/BLAs. Binary catalyst events for pharma."
                )
                for p in pdufas[:5]:
                    if not isinstance(p, dict):
                        continue
                    drug = (p.get("drug_name") or "?")[:80]
                    dtype = p.get("drug_type") or "?"
                    pdate = p.get("pdufa_date") or "n/a"
                    indic = (p.get("indication") or "")[:80]
                    url = p.get("source_url") or ""
                    indic_suffix = f" — {indic}" if indic else ""
                    lines.append(
                        f"    - [{pdate}] {drug} ({dtype}){indic_suffix}  ({url})"
                    )
                _dyn_present["pdufa"] = True
        except Exception as _e:
            log.debug("quant_briefing pdufa failed for %s: %s", self.symbol, _e)

        # ── Alt-demand nowcast (Phase 3 — INDEPENDENT, cached) ──────
        try:
            from .alt_demand_engine import fetch_alt_demand_signal
            ad = fetch_alt_demand_signal(self.symbol)
            if ad and ad.get("note"):
                lines.append("\n### ALT-DEMAND NOWCAST (independent)")
                lines.append(f"  {ad['note']}")
                lines.append("  (Triangulate against management's revenue guidance.)")
                _dyn_present["alt_demand"] = True
        except Exception as _e:
            log.debug("quant_briefing alt_demand failed for %s: %s", self.symbol, _e)

        # ── Guidance consistency / track record (B3.a — SELF_REPORTED)
        # Surfaces management's credibility (hits / over-promises / sandbags)
        # across the last N quarters where forward_guidance + a subsequent
        # earnings actual both exist. The LA reads this to weight management
        # statements appropriately — chronic over-promisers get discounted,
        # high-credibility names get more trust on forward guidance.
        try:
            from .guidance_consistency_engine import fetch_guidance_consistency
            gc = fetch_guidance_consistency(self.symbol)
            if gc and (gc.get("n_quarters_analyzed") or 0) > 0 and gc.get("band") != "INSUFFICIENT":
                n = gc["n_quarters_analyzed"]
                lines.append(
                    f"\n### GUIDANCE CONSISTENCY ({n}Q track record, "
                    f"band {gc.get('band') or 'n/a'})"
                )
                lines.append(f"  {gc.get('summary') or ''}")
                bits = []
                if gc.get("hits_count") is not None:
                    bits.append(f"hits {gc['hits_count']}")
                if gc.get("misses_count") is not None:
                    bits.append(f"misses {gc['misses_count']}")
                if gc.get("over_promise_count"):
                    bits.append(f"over-promise {gc['over_promise_count']}")
                if gc.get("sandbag_count"):
                    bits.append(f"sandbag {gc['sandbag_count']}")
                if gc.get("credibility_score") is not None:
                    bits.append(f"credibility {gc['credibility_score']:.0f}/100")
                if bits:
                    lines.append("  " + " | ".join(bits))
                # Surface up to 4 most-recent records so the LA can cite
                # specific quarters in variant_perception.
                records = gc.get("per_quarter_records") or []
                if records:
                    lines.append("  Recent quarters:")
                    for rec in records[-4:]:
                        if not isinstance(rec, dict):
                            continue
                        gq = rec.get("guidance_quarter") or "?"
                        oq = rec.get("outturn_quarter") or "?"
                        gd = rec.get("guidance_direction") or "?"
                        sp = rec.get("surprise_pct")
                        cl = rec.get("classification") or rec.get("outcome") or "?"
                        sp_str = f"{sp:+.1f}%" if isinstance(sp, (int, float)) else "n/a"
                        lines.append(
                            f"    - {gq} guided {gd} → {oq} EPS surprise {sp_str} ({cl})"
                        )
                _dyn_present["guidance_consistency"] = True
        except Exception as _e:
            log.debug("quant_briefing guidance_consistency failed for %s: %s", self.symbol, _e)

        # ── Energy market conditions (B3.b — INDEPENDENT, cached, sector-gated)
        # Surfaces the latest Baker Hughes rig count + EIA weekly petroleum
        # status + most-recent OPEC press release for energy-sector names
        # (XOM/CVX/OXY/COP/EOG/SLB/HAL/etc.). For these names, the macro
        # panel IS the largest catalyst path (EIA crude draws / OPEC+ decisions
        # move the whole cohort same-session); surfacing deterministic prints
        # removes a class of "agent invents a number" failure.
        try:
            from .energy_macro_engine import (
                fetch_energy_macro_signal, is_energy_sector,
            )
            if is_energy_sector(self.sector):
                em = fetch_energy_macro_signal(region="us")
                if em and (em.get("summary") or em.get("rig") or em.get("eia") or em.get("opec")):
                    asof = (em.get("as_of") or "")[:10] or "n/a"
                    lines.append(
                        f"\n### ENERGY MARKET CONDITIONS "
                        f"(Baker Hughes + EIA + OPEC, as of {asof})"
                    )
                    if em.get("summary"):
                        lines.append(f"  {em['summary']}")
                    rig = em.get("rig") or {}
                    if rig.get("rig_count") is not None:
                        rc = rig["rig_count"]
                        d = rig.get("delta")
                        delta_str = (
                            f" ({'+' if (d or 0) >= 0 else ''}{d} wow)"
                            if d is not None else ""
                        )
                        asof_r = rig.get("as_of") or "n/a"
                        lines.append(
                            f"  - Baker Hughes NA rig count: {rc}{delta_str} "
                            f"(week ending {asof_r})"
                        )
                    eia = em.get("eia") or {}
                    if isinstance(eia, dict):
                        cs = eia.get("crude_stocks") or {}
                        if cs.get("value") is not None:
                            val_mb = cs["value"] / 1000.0
                            d = cs.get("delta")
                            d_mb = (d / 1000.0) if d is not None else None
                            delta_str = (
                                f" ({'+' if (d_mb or 0) >= 0 else ''}{d_mb:.1f}M bbl wow)"
                                if d_mb is not None else ""
                            )
                            lines.append(
                                f"  - EIA U.S. crude stocks: {val_mb:.1f}M bbl{delta_str}"
                            )
                        prod = eia.get("crude_production") or {}
                        if prod.get("value") is not None:
                            lines.append(
                                f"  - EIA U.S. field production: {prod['value']:,.0f} Mb/d"
                            )
                    opec = em.get("opec") or {}
                    if isinstance(opec, dict) and opec.get("headline"):
                        kind = opec.get("kind") or "general"
                        date_str = opec.get("date") or "n/a"
                        lines.append(
                            f"  - OPEC latest [{kind}, {date_str}]: "
                            f"{opec['headline'][:160]}"
                        )
                    _dyn_present["energy_macro"] = True
        except Exception as _e:
            log.debug("quant_briefing energy_macro failed for %s: %s", self.symbol, _e)

        # ── Quant Baseline (universe_scorer) ────────────────────────
        if self.quant_baseline:
            lines.append(f"\n### QUANT SCORER BASELINE")
            qb = self.quant_baseline
            lines.append(f"  View: {qb.get('view', '?')} | Composite: {qb.get('score_composite', '?')}")
            if qb.get("upside_pct") is not None:
                lines.append(f"  Quant upside: {qb['upside_pct']:.1%}")

        # Phase X3 — Key opportunities to model (from filing_opportunities,
        # the Item 7 MD&A + Item 1 Business extraction). Pre-Phase-X3 the
        # Stage-1 gate at `_reconcile_scenario_pipeline_checks` required
        # >=2 `modeling_frame.key_opportunities_to_model` items but no
        # briefing block surfaced this data — the agent had to invent
        # opportunities from filing text at Stage 1 (before any tools could
        # query the engines). AAPL declared 0 and ate the first
        # reconciliation retry. Surfacing the engine's structured output
        # here gives the agent a copy-ready list. Block is gated on data;
        # symbols without filing_opportunities rows render nothing.
        try:
            from .opportunities_engine import get_latest_opportunities
            opps = get_latest_opportunities(self.symbol)
            if opps:
                ranked = _rank_opportunities_for_briefing(opps)
                if ranked:
                    asof = opps.get("as_of") or "n/a"
                    lines.append(
                        f"\n### KEY OPPORTUNITIES TO MODEL "
                        f"(from filing_opportunities, as of {asof})"
                    )
                    lines.append(
                        "  Use these as your `modeling_frame.key_opportunities_to_model` "
                        "declarations (Stage 1 requires >=2). Each item below already "
                        "has the {name, mechanism, magnitude_hint} shape the field needs."
                    )
                    for item in ranked[:5]:
                        lines.append(
                            f"  - {item['name']}: {item['mechanism']} "
                            f"Magnitude hint: {item['magnitude_hint']}."
                        )
        except Exception as _e:
            log.debug("quant_briefing opportunities block failed for %s: %s", self.symbol, _e)

        # D5 (2026-05-21) — Recent-quarter actuals anchor. Forces the LA
        # to reconcile its starting-year DCF growth against the most
        # recent reported quarter's actual EPS. Closes the gap where
        # the LA was free to model 4% growth_cagr while the company
        # just printed +17% YoY (the AAPL Q2 FY26 case). The block is
        # data-only — no opinion — so the LA has the numbers to
        # cross-check its own assumptions.
        try:
            anchor = _build_recent_quarter_anchor(self.symbol)
            if anchor:
                lines.append("")
                lines.append(anchor)
                _dyn_present["recent_quarter"] = True
        except Exception as _e:
            import logging as _lg
            _lg.getLogger(__name__).debug(
                "quant_briefing recent_quarter_anchor failed for %s: %s",
                self.symbol, _e,
            )

        # D7.d (2026-05-20) — Recent news block. Closes the news-blindness
        # gap that drove the AAPL/tariff failure (10-K-extracted risks
        # treated as live while news flow had already resolved them).
        # Renders only when the symbol has news on file. PR-wire sources
        # are excluded by default; remaining articles are sorted by
        # credibility tier × recency. Polygon `insights` (per-ticker
        # sentiment + reasoning) included where present.
        try:
            from .news_summarizer import render_news_block
            news_block = render_news_block(self.symbol)
            if news_block:
                lines.append("")
                lines.append(news_block)
                _dyn_present["news"] = True
        except Exception as e:
            # Pure context augmentation — failure must never break the
            # briefing. Log and continue.
            import logging as _lg
            _lg.getLogger(__name__).debug(
                "quant_briefing news_block render failed for %s: %s",
                self.symbol, e,
            )

        # Phase L (2026-05-27) — regulatory & policy lens from classified news
        # events (export controls / antitrust / tariffs / litigation). The
        # FDA/gov-award/patent regulatory engine misses these for tech names;
        # this surfaces them with real article links so the LA can cite the
        # regulatory risk that actually moves NVDA/AAPL.
        try:
            from .news_summarizer import render_regulatory_news_block
            reg_block = render_regulatory_news_block(self.symbol)
            if reg_block:
                lines.append("")
                lines.append(reg_block)
                _dyn_present["regulatory_news"] = True
        except Exception as e:
            import logging as _lg
            _lg.getLogger(__name__).debug(
                "quant_briefing regulatory_news_block render failed for %s: %s",
                self.symbol, e,
            )

        # ── 13F Institutional Flow (SEC EDGAR — MARKET_DERIVED) ─────
        # `###` header is REQUIRED so build_briefing_ledger tags it citable.
        # Top institutional holders + aggregate QoQ flow from parsed 13F-HR
        # info tables. Gated on data — renders nothing when no holdings on file.
        try:
            from .institutional_engine import fetch_institutional_signal
            inst = fetch_institutional_signal(self.symbol)
            if inst and inst.get("top_holders"):
                asof = inst.get("as_of") or "n/a"
                lines.append(f"\n### 13F INSTITUTIONAL FLOW (SEC EDGAR, as of {asof})")
                lines.append(f"  Reporting institutions: {inst.get('holder_count', 0)}")
                if inst.get("total_shares"):
                    lines.append(f"  Aggregate shares held (reporting filers): {inst['total_shares']:,.0f}")
                ncp = inst.get("net_change_pct")
                if ncp is not None:
                    direction = "↑" if ncp > 0 else ("↓" if ncp < 0 else "→")
                    lines.append(f"  Net QoQ change (reporting filers): {ncp:+.1f}% {direction}")
                lines.append("  Top holders:")
                for h in (inst.get("top_holders") or [])[:5]:
                    chg = h.get("change_pct")
                    chg_str = f" ({chg:+.1f}% QoQ)" if chg is not None else ""
                    lines.append(f"    - {h.get('institution_name', '?')}: {h.get('shares', 0):,.0f} sh{chg_str}")
                _dyn_present["institutional"] = True
        except Exception as _e:
            log.debug("quant_briefing 13F block failed for %s: %s", self.symbol, _e)

        # ── Superinvestor Ownership (SEC 13F — MARKET_DERIVED) ─────
        try:
            from .superinvestor_engine import fetch_superinvestor_signal
            si_sig = fetch_superinvestor_signal(self.symbol)
            if si_sig and si_sig.get("has_known_holders"):
                asof = si_sig.get("as_of") or "n/a"
                lines.append(f"\n### TRACKED INVESTOR OWNERSHIP (13F, as of {asof})")
                lines.append(f"  Known superinvestor holders: {si_sig.get('investor_count', 0)}")
                if si_sig.get("names"):
                    lines.append(f"  Top names: {', '.join(si_sig['names'][:5])}")
                if si_sig.get("added_count"):
                    lines.append(f"  Recently added: {si_sig['added_count']} investors")
                if si_sig.get("exited_count"):
                    lines.append(f"  Recently exited: {si_sig['exited_count']} investors")
                lines.append(f"  Net sentiment: {si_sig.get('recent_change', 'unknown')}")
        except Exception as _e:
            log.debug("quant_briefing superinvestor block failed for %s: %s", self.symbol, _e)

        # ── Supply Chain / Customer Concentration (COMPANY-REPORTED) ──
        try:
            from .supply_chain_engine import get_concentration_summary, get_latest_supply_chain, SUPPLY_CHAIN_ENABLED
            if SUPPLY_CHAIN_ENABLED:
                sc_summary = get_concentration_summary(self.symbol)
                if sc_summary:
                    lines.append(f"\n### KEY CUSTOMERS / SUPPLIERS (COMPANY-REPORTED)")
                    lines.append(f"  Concentration risk: {sc_summary['concentration_risk']}")
                    lines.append(f"  Top 3 customers: {sc_summary['top3_customer_pct']:.0f}% of revenue")
                    if sc_summary.get("top_customer_name"):
                        lines.append(f"  Largest customer: {sc_summary['top_customer_name']}")
                    lines.append(f"  Customers: {sc_summary['customer_count']} | Suppliers: {sc_summary['supplier_count']}")
                    if sc_summary.get("single_source_count"):
                        lines.append(f"  Single-source supplier dependencies: {sc_summary['single_source_count']}")
        except Exception as _e:
            log.debug("quant_briefing supply-chain block failed for %s: %s", self.symbol, _e)

        # ── Sector Fund Flows (Phase 4B — MARKET_DERIVED) ─────────
        try:
            from .fund_flow_engine import get_sector_flow, FUND_FLOW_ENABLED
            if FUND_FLOW_ENABLED and self.symbol:
                _sector = None
                if hasattr(self, '_sector'):
                    _sector = self._sector
                if not _sector:
                    try:
                        from ..db import get_engine as _ge
                        with _ge().connect() as _fc:
                            _sr = _fc.execute(
                                text("SELECT sector FROM company_profiles WHERE symbol = :s LIMIT 1"),
                                {"s": self.symbol},
                            ).fetchone()
                            if _sr:
                                _sector = _sr[0]
                    except Exception:
                        pass
                if _sector:
                    _sf = get_sector_flow(_sector)
                    if _sf:
                        lines.append(f"\n### SECTOR FUND FLOWS ({_sector})")
                        lines.append(f"  Flow direction: {_sf['flow_direction']} (score {_sf['flow_score']:+.1f})")
                        if _sf.get("sector_rotation_rank"):
                            lines.append(f"  Sector rotation rank: #{_sf['sector_rotation_rank']} of 11")
                        if _sf.get("flow_acceleration"):
                            lines.append(f"  Flow acceleration: {_sf['flow_acceleration']:+.1f}%")
        except Exception as _e:
            log.debug("quant_briefing fund_flow block failed for %s: %s", self.symbol, _e)

        # ── Short Interest (FINRA bi-monthly — MARKET_DERIVED) ──────
        # `###` header is REQUIRED so build_briefing_ledger tags it citable.
        # FINRA consolidated outstanding short interest + days-to-cover with an
        # explicit settlement (as-of) date. Gated on data.
        try:
            from .short_interest import fetch_short_interest_signal as _fsi
            si = _fsi(self.symbol)
            if si and si.get("short_interest_shares") is not None:
                asof = si.get("settlement_date") or "n/a"
                lines.append(f"\n### SHORT INTEREST (FINRA consolidated, as of {asof})")
                lines.append(f"  Shares short: {si['short_interest_shares']:,.0f}")
                if si.get("pct_of_shares_outstanding") is not None:
                    lines.append(f"  % of shares outstanding: {si['pct_of_shares_outstanding']:.2f}%")
                if si.get("days_to_cover") is not None:
                    lines.append(f"  Days to cover: {si['days_to_cover']:.2f}")
                if si.get("change_pct") is not None:
                    direction = "↑" if si["change_pct"] > 0 else ("↓" if si["change_pct"] < 0 else "→")
                    lines.append(f"  Change vs prior settlement: {si['change_pct']:+.1f}% {direction}")
                _dyn_present["short_interest"] = True
        except Exception as _e:
            log.debug("quant_briefing short_interest failed for %s: %s", self.symbol, _e)

        # ── Implied expectations (Expectations Engine Phase 1) ──────────
        # Read-only context: what the price is pricing in vs base rates.
        # Gated by XE_IMPLIED_BRIEF (default ON since 2026-08-27) — populated in
        # build_quant_briefing only when the flag is on.
        try:
            block = _render_implied_expectations(self.implied_expectations)
            if block:
                lines.append("")
                lines.append(block)
        except Exception as _e:
            log.debug("quant_briefing implied_expectations render failed for %s: %s",
                      self.symbol, _e)

        # WS0 — evidence provenance ledger. Compute over the blocks actually
        # present (static dataclass fields + the dynamic blocks tracked
        # above), stash it on the object for persistence (analyst.py reads
        # self._evidence_ledger), and render it so the LA sees its own
        # independent-vs-company-reported evidence mix.
        try:
            from .evidence_provenance import compute_ledger, render_ledger_block
            ledger = compute_ledger(self, dynamic_present=_dyn_present)
            self._evidence_ledger = ledger
            block = render_ledger_block(ledger)
            if block:
                lines.append("")
                lines.append(block)
        except Exception as _e:
            log.debug("quant_briefing evidence ledger failed for %s: %s", self.symbol, _e)

        return "\n".join(lines)


_OPPORTUNITY_CATEGORIES = (
    "technology_opportunity",
    "regulatory_tailwind",
    "market_expansion",
    "demand_tailwind",
    "competitive_advantage",
)

# Severity / probability / magnitude bands ranked numerically so we can
# sort across categories. HIGH > MEDIUM > LOW; LARGE > MEDIUM > SMALL.
_OPP_BAND_SCORE = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "LARGE": 3, "SMALL": 1}


def _rank_opportunities_for_briefing(opps: dict) -> list[dict]:
    """Flatten the multi-category opportunities payload from
    `opportunities_engine.get_latest_opportunities` into a ranked list
    suitable for the briefing's `### KEY OPPORTUNITIES TO MODEL` block.

    Each output item is shaped exactly like the agent must produce for
    `modeling_frame.key_opportunities_to_model`: `{name, mechanism,
    magnitude_hint}`. Ranking score = severity + probability + magnitude
    (each 1-3); ties broken by `consensus_priced_in=False` (i.e. items
    the Street has NOT priced in are surfaced first — they're the
    differentiated calls the agent should model). Returns up to 8 items
    so the caller can slice top-N. Empty list when the payload has
    nothing actionable.
    """
    flat: list[tuple[int, int, dict]] = []
    for cat in _OPPORTUNITY_CATEGORIES:
        items = opps.get(cat)
        if not isinstance(items, list):
            continue
        for raw in items:
            if not isinstance(raw, dict):
                continue
            title = (raw.get("title") or "").strip()
            desc = (raw.get("description") or "").strip()
            if not (title and desc):
                continue
            sev = _OPP_BAND_SCORE.get(str(raw.get("severity") or "").upper(), 2)
            prob = _OPP_BAND_SCORE.get(str(raw.get("probability_band") or "").upper(), 2)
            mag = _OPP_BAND_SCORE.get(str(raw.get("magnitude_band") or "").upper(), 2)
            score = sev + prob + mag
            # Tie-break: not-priced-in (= differentiated upside) ranks higher
            priced = bool(raw.get("consensus_priced_in"))
            tie = 0 if priced else 1
            magnitude_hint = (
                f"{str(raw.get('severity') or 'MEDIUM').upper()} severity / "
                f"{str(raw.get('magnitude_band') or 'MEDIUM').upper()} magnitude, "
                f"{str(raw.get('probability_band') or 'MEDIUM').upper()} probability, "
                f"{str(raw.get('time_horizon') or 'mid-term')} horizon, "
                f"{'NOT priced in' if not priced else 'consensus priced-in'}; "
                f"category: {cat.replace('_', ' ')}"
            )
            flat.append((score, tie, {
                "name": title[:120],
                "mechanism": desc[:300] + ("." if not desc.endswith(".") else ""),
                "magnitude_hint": magnitude_hint,
            }))
    flat.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [item for _s, _t, item in flat[:8]]


def _build_recent_quarter_anchor(symbol: str) -> str | None:
    """D5 (2026-05-21) — Pull the latest quarter's reported EPS + surprise
    from earnings_actuals and compute YoY growth (when prior-year same
    quarter is on file). Returns a formatted briefing block or None.

    Schema: earnings_actuals(symbol, period_end, actual_eps, estimated_eps,
                              surprise_pct, surprise_dir, reported_at)

    The LA prompt rule: "Your Year-1 EPS / revenue growth must be within
    ±300 bps of `recent_quarter_anchor.yoy_growth_pct` unless you name a
    specific quantified reason next year diverges." Without this anchor,
    the LA could model arbitrary FY+1 growth while the most recent
    actuals contradicted it.
    """
    from datetime import datetime as _dt, timezone as _tz
    from sqlalchemy import text as _text
    from ..db import get_engine as _get_engine

    try:
        eng = _get_engine()
        with eng.connect() as conn:
            rows = conn.execute(_text(
                "SELECT period_end, actual_eps, estimated_eps, surprise_pct, "
                "surprise_dir, reported_at "
                "FROM earnings_actuals "
                "WHERE symbol = :s AND actual_eps IS NOT NULL "
                "ORDER BY period_end DESC LIMIT 6"
            ), {"s": symbol}).fetchall()
    except Exception:
        return None
    if not rows:
        return None

    latest = rows[0]
    period_end = str(latest[0])[:10] if latest[0] else None
    actual_eps = latest[1]
    estimated_eps = latest[2]
    surprise_pct = latest[3]
    surprise_dir = latest[4]
    reported_at = str(latest[5])[:10] if latest[5] else None

    # YoY = compare against same-quarter prior year. Match on period_end
    # being ~365 days before the latest (within a 30-day window).
    yoy_growth_pct: float | None = None
    yoy_period: str | None = None
    if period_end and actual_eps and len(rows) > 1:
        try:
            latest_dt = _dt.fromisoformat(period_end)
            target_dt = latest_dt.replace(year=latest_dt.year - 1)
            for r in rows[1:]:
                rd = str(r[0])[:10] if r[0] else None
                if not rd:
                    continue
                try:
                    rd_dt = _dt.fromisoformat(rd)
                except Exception:
                    continue
                # Within 35 days of the year-prior period_end
                if abs((rd_dt - target_dt).days) <= 35 and r[1]:
                    prior_eps = float(r[1])
                    cur_eps = float(actual_eps)
                    if prior_eps != 0:
                        yoy_growth_pct = (cur_eps - prior_eps) / abs(prior_eps) * 100
                        yoy_period = rd
                    break
        except Exception:
            yoy_growth_pct = None

    today = _dt.now(_tz.utc).strftime("%Y-%m-%d")
    lines: list[str] = []
    lines.append(
        f"### RECENT QUARTER ANCHOR  (today {today})"
    )
    lines.append(
        f"  Period ending {period_end} (reported {reported_at or 'n/a'})"
    )
    lines.append(
        f"  Actual EPS: ${actual_eps:.2f}" if actual_eps is not None else "  Actual EPS: n/a"
    )
    if estimated_eps is not None:
        lines.append(
            f"  Consensus EPS estimate at print: ${estimated_eps:.2f}  "
            f"(surprise: {surprise_pct:+.1f}% {surprise_dir or ''})"
            if surprise_pct is not None else
            f"  Consensus EPS estimate at print: ${estimated_eps:.2f}"
        )
    if yoy_growth_pct is not None:
        lines.append(
            f"  YoY EPS growth: {yoy_growth_pct:+.1f}% "
            f"(vs same quarter prior year, period {yoy_period})"
        )
    lines.append("")
    lines.append(
        "Reconciliation rule: your Year-1 EPS / revenue growth in the DCF "
        "MUST be within ±300 bps of this YoY anchor unless you name a "
        "specific quantified reason next year diverges (e.g. comp-base "
        "effect, one-time charge, segment divestiture). If your model "
        "implies a starting-year growth materially different from the "
        "most recent reported quarter, the model is wrong — recalibrate "
        "the growth assumption before producing scenarios."
    )
    return "\n".join(lines)


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def build_quant_briefing(
    *,
    symbol: str,
    name: str | None = None,
    sector: str | None = None,
    prepared: dict[str, Any],
    checklist: dict[str, Any],
    target_range: dict[str, Any] | None,
    facts_out: dict[str, Any] | None,
    sector_medians: dict[str, Any] | None = None,
    quant_baseline: dict[str, Any] | None = None,
    coverage_tier: str | None = None,
) -> QuantBriefing:
    """Build a quant briefing from already-computed data in the analyst pipeline.

    All inputs come from existing computation in run_analyst_latest() — this
    function organizes them, it does NOT make new API calls.
    """
    # ── Price ───────────────────────────────────────────────────────
    price_snapshot = prepared.get("price_snapshot") or {}
    price = _safe_float(price_snapshot.get("price"))

    # ── Valuation methods + dispersion from target_range ────────────
    tr = target_range or {}
    anchors_detail = tr.get("anchors_detail") or []
    dispersion_pct = _safe_float(tr.get("dispersion_pct"))
    calibration = tr.get("calibration") or {}

    # Build dispersion analysis
    dispersion_info: dict[str, Any] = {
        "spread_pct": dispersion_pct,
        "anchor_count": calibration.get("anchor_count", len(anchors_detail)),
    }
    if anchors_detail:
        sorted_anchors = sorted(anchors_detail, key=lambda a: a.get("target", 0))
        if sorted_anchors:
            dispersion_info["min_method"] = sorted_anchors[0].get("method")
            dispersion_info["min_target"] = sorted_anchors[0].get("target")
            dispersion_info["max_method"] = sorted_anchors[-1].get("method")
            dispersion_info["max_target"] = sorted_anchors[-1].get("target")
        # Add interpretation hint for high dispersion
        if dispersion_pct and dispersion_pct > 0.6:
            dispersion_info["interpretation"] = (
                "High dispersion — valuation methods disagree significantly. "
                "Investigate which assumptions drive the gap."
            )

    # Upside
    upside = _safe_float(prepared.get("upside_pct"))
    if upside is None and tr.get("available") and tr.get("target_base") and price:
        upside = (tr["target_base"] / price) - 1.0

    # ── Forensic ────────────────────────────────────────────────────
    forensic = None
    try:
        from .forensic_signals import fetch_forensic_signals
        forensic = fetch_forensic_signals(symbol)
    except Exception as e:
        log.debug("quant_briefing: forensic fetch failed for %s: %s", symbol, e)

    # ── Consensus ───────────────────────────────────────────────────
    consensus = None
    try:
        from .consensus_engine import fetch_consensus_signals
        consensus = fetch_consensus_signals(symbol)
    except Exception as e:
        log.debug("quant_briefing: consensus fetch failed for %s: %s", symbol, e)

    # ── Sell-side (already in prepared) ─────────────────────────────
    sell_side = prepared.get("sell_side_consensus")

    # ── Technicals (already in prepared) ────────────────────────────
    technicals = prepared.get("price_signals") or {}

    # ── Filing sentiment ────────────────────────────────────────────
    filing_sent = None
    try:
        from .filing_sentiment import fetch_filing_sentiment
        filing_sent = fetch_filing_sentiment(symbol)
    except Exception as e:
        log.debug("quant_briefing: filing_sentiment fetch failed for %s: %s", symbol, e)

    # ── Risk-factor YoY diff (Phase B) ──────────────────────────────
    risk_diff = None
    try:
        from .risk_factor_diff import fetch_risk_factor_diff
        risk_diff = fetch_risk_factor_diff(symbol)
    except Exception as e:
        log.debug("quant_briefing: risk_factor_diff fetch failed for %s: %s", symbol, e)

    # ── Insider ─────────────────────────────────────────────────────
    insider = None
    try:
        from .insider_engine import fetch_insider_signals
        insider = fetch_insider_signals(symbol)
    except Exception as e:
        log.debug("quant_briefing: insider fetch failed for %s: %s", symbol, e)

    # ── Forward model (active_coverage only) ────────────────────────
    forward_model = None
    if coverage_tier == "active_coverage":
        try:
            from .forward_model import fetch_forward_model
            forward_model = fetch_forward_model(symbol)
        except Exception as e:
            log.debug("quant_briefing: forward_model fetch failed for %s: %s", symbol, e)

    # ── Implied expectations (Expectations Engine Phase 1, read-only) ─
    # Gated by XE_IMPLIED_BRIEF (default ON since 2026-08-27). Prefer the persisted row;
    # compute inline (pure Python, no LLM) only when none exists. Never
    # affects any number the LA produces — it is context, not an input.
    implied_expectations = None
    if _implied_brief_enabled():
        try:
            from .expectations.expectations_inversion import (
                fetch_latest_implied, invert_expectations,
            )
            implied_expectations = fetch_latest_implied(symbol)
            if implied_expectations is None:
                # Read/Brief path → opt in to the implied-growth-inflation fix
                # (apply_fix default OFF everywhere else keeps the sealed R1
                # forward-ledger seat + eval callers byte-identical). WHICH
                # channels fire is still governed by the XE_INVERSION_* env flags.
                implied_expectations = invert_expectations(symbol, persist=True, apply_fix=True)
            # What each segment must do for that implied growth to happen.
            # Refused, with the ratio stated, when the filer's segment rows do
            # not reconcile to company revenue — only 46 of 122 names in ru:v2
            # do, because `company_segments` mixes operating segments with
            # product lines and normalises the shares to 1.000 regardless.
            try:
                if isinstance(implied_expectations, dict) and implied_expectations.get("invertible"):
                    from .expectations.implied_decomposition import decompose_implied_growth
                    _g = (implied_expectations.get("implied") or {}).get("implied_5y_cagr")
                    implied_expectations["decomposition"] = decompose_implied_growth(symbol, _g)
            except Exception as _de:
                log.debug("quant_briefing: decomposition failed for %s: %s", symbol, _de)
        except Exception as e:
            log.debug("quant_briefing: implied_expectations failed for %s: %s", symbol, e)

    # ── Comps ───────────────────────────────────────────────────────
    comps = None
    try:
        from .comps_engine import fetch_comps
        comps = fetch_comps(symbol)
    except Exception as e:
        log.debug("quant_briefing: comps fetch failed for %s: %s", symbol, e)

    # ── Fundamentals from valuation + facts ─────────────────────────
    valuation = prepared.get("valuation") or {}
    fundamentals: dict[str, Any] = {}
    for key in ("pe_fwd", "ps_fwd", "ev_ebitda", "rev_cagr_3y", "fwd_eps_growth",
                "earnings_yield", "fcf_yield", "vol_1y", "beta"):
        v = _safe_float(valuation.get(key))
        if v is not None:
            fundamentals[key] = round(v, 4)
    # Add ROE, margin from checklist valuation_metrics
    vm = checklist.get("valuation_metrics") or {}
    for key in ("roe", "ebitda_margin", "debt_to_equity"):
        v = _safe_float(vm.get(key))
        if v is not None:
            fundamentals[key] = round(v, 4)
    # Revenue/margin trend from facts
    if isinstance(facts_out, dict):
        facts_signals = facts_out.get("signals") or {}
        for key in ("revenue_trend", "margin_trend", "fcf_trend"):
            v = facts_signals.get(key)
            if v:
                fundamentals[key] = v

    return QuantBriefing(
        symbol=symbol,
        name=name,
        sector=sector,
        current_price=price,
        valuation_methods=anchors_detail,
        target_range={
            "available": tr.get("available", False),
            "target_low": tr.get("target_low"),
            "target_base": tr.get("target_base"),
            "target_high": tr.get("target_high"),
            "confidence": tr.get("confidence"),
            "methods": tr.get("methods", []),
            "reason": tr.get("reason"),
        },
        dispersion=dispersion_info,
        upside_to_base=upside,
        forensic=forensic,
        fundamentals=fundamentals,
        consensus=consensus,
        sell_side=sell_side if isinstance(sell_side, dict) else None,
        technicals=technicals if isinstance(technicals, dict) else {},
        filing_sentiment=filing_sent,
        risk_factor_diff=risk_diff,
        insider=insider,
        sector_medians=sector_medians or {},
        forward_model=forward_model,
        implied_expectations=implied_expectations,
        comps=comps,
        quant_baseline=quant_baseline,
    )


# ---------------------------------------------------------------------------
# Phase 5.5c — Upcoming catalysts helper
# ---------------------------------------------------------------------------

def get_upcoming_catalysts(
    symbol: str,
    conn: Any,
    *,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Return up to `limit` upcoming earnings dates for `symbol`, sorted asc.

    Reads from the `earnings_calendar` table populated by the daily
    earnings_engine refresh. Each row is shaped:
        {date: "2026-04-22", type: "earnings", description: "Q1 2026 report",
         days_out: 5}

    Returns an empty list on any DB error so the LA prompt can degrade
    gracefully (the catalysts section simply isn't rendered).
    """
    from datetime import date as _date
    from sqlalchemy import text

    try:
        rows = conn.execute(text(
            "SELECT report_date, period_type, period_end "
            "FROM earnings_calendar "
            "WHERE symbol = :s AND report_date >= :today "
            "ORDER BY report_date ASC "
            "LIMIT :lim"
        ), {"s": symbol, "today": _date.today().isoformat(), "lim": int(limit)}).fetchall()
    except Exception as e:
        log.debug("get_upcoming_catalysts(%s) failed: %s", symbol, e)
        return []

    out: list[dict[str, Any]] = []
    today = _date.today()
    for r in rows:
        rd = r[0]
        pt = r[1] or "Q?"
        pe = r[2]
        try:
            days_out = (_date.fromisoformat(str(rd)) - today).days
        except Exception:
            days_out = None
        desc = f"{pt} earnings"
        if pe:
            desc += f" (period ending {pe})"
        out.append({
            "date": rd,
            "type": "earnings",
            "description": desc,
            "days_out": days_out,
        })

    # Phase 3 — merge in forward-dated material news events (non-earnings
    # catalysts the earnings_calendar can't know about). implied_date =
    # published_at + horizon_impact_days; keep only future ones. Flag-gated.
    if CATALYSTS_FROM_NEWS_ENABLED:
        try:
            out.extend(_news_forward_catalysts(symbol, conn, today=today))
        except Exception as e:
            log.debug("get_upcoming_catalysts news(%s) failed: %s", symbol, e)

    # sort by soonest (None days_out last); dedup same date+type; cap to limit
    out.sort(key=lambda c: (c.get("days_out") is None, c.get("days_out") or 0))
    seen: set[tuple] = set()
    deduped: list[dict[str, Any]] = []
    for c in out:
        key = (str(c.get("date")), c.get("type"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(c)
    return deduped[:int(limit)]


def _news_forward_catalysts(symbol: str, conn: Any, *, today: Any) -> list[dict[str, Any]]:
    """Forward-dated material, direct news events as catalysts. Computes
    implied_date = published_at + horizon_impact_days in Python (dialect-safe)
    and keeps only future dates. Recency-bounds source articles to the last
    180 days so stale horizons don't resurface. Never raises."""
    from datetime import date as _date, timedelta as _td
    from sqlalchemy import text, bindparam

    cutoff = (today - _td(days=180)).isoformat()
    stmt = text("""
        SELECT a.published_at, e.horizon_impact_days, e.event_type, e.rationale
        FROM news_event_symbol_link l
        JOIN news_events e ON e.article_id = l.article_id
        JOIN news_articles_raw a ON a.id = l.article_id
        WHERE l.symbol = :s
          AND l.relevance = 'direct'
          AND e.is_material = 1
          AND e.horizon_impact_days IS NOT NULL
          AND e.horizon_impact_days > 0
          AND e.event_type IN :types
          AND a.published_at >= :cutoff
    """).bindparams(bindparam("types", expanding=True))
    rows = conn.execute(stmt, {"s": symbol, "cutoff": cutoff,
                               "types": list(_FORWARD_NEWS_TYPES)}).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        pub, horizon, et, rationale = r[0], r[1], r[2], r[3]
        try:
            pub_d = _date.fromisoformat(str(pub)[:10])
            implied = pub_d + _td(days=int(horizon))
        except Exception:
            continue
        days_out = (implied - today).days
        if days_out <= 0:
            continue
        desc = (rationale or et or "material news event").strip()
        out.append({
            "date": implied.isoformat(),
            "type": (et or "news").replace("_", " "),
            "description": desc[:160],
            "days_out": days_out,
            "source": "news",
        })
    return out


# ---------------------------------------------------------------------------
# Phase 2 — material-news digest (variant-perception evidence)
# ---------------------------------------------------------------------------

LA_MATERIAL_NEWS_BLOCK_ENABLED = os.getenv("LA_MATERIAL_NEWS_BLOCK_ENABLED", "0").lower() in ("1", "true", "yes")
_MATERIAL_SEV = {"medium": 1, "high": 2, "severe": 3}


def get_material_news_digest(
    symbol: str,
    conn: Any,
    *,
    lookback_days: int = 90,
    top_n: int = 6,
) -> dict[str, Any] | None:
    """Recent direct, material (severity ≥ medium) news events for `symbol`,
    grouped into a dominant narrative + top items with Polygon sentiment — so
    the LA can contrast consensus against actual recent threads when authoring
    `variant_perception`. Returns None when there's nothing material. Never
    raises."""
    import json as _json
    from datetime import date as _date, timedelta as _td
    from sqlalchemy import text
    from .news_sources._textutil import strip_html

    cutoff = (_date.today() - _td(days=int(lookback_days))).isoformat()
    try:
        rows = conn.execute(text("""
            SELECT a.published_at, a.headline, a.polygon_metadata,
                   e.event_type, e.severity, e.rationale
            FROM news_event_symbol_link l
            JOIN news_events e ON e.article_id = l.article_id
            JOIN news_articles_raw a ON a.id = l.article_id
            WHERE l.symbol = :s
              AND l.relevance = 'direct'
              AND e.is_material = 1
              AND e.severity IN ('medium','high','severe')
              AND a.published_at >= :cutoff
            ORDER BY a.published_at DESC
        """), {"s": symbol, "cutoff": cutoff}).fetchall()
    except Exception as e:
        log.debug("get_material_news_digest(%s) failed: %s", symbol, e)
        return None
    if not rows:
        return None

    type_counts: dict[str, int] = {}
    sent_counts = {"positive": 0, "negative": 0, "neutral": 0}
    items: list[dict[str, Any]] = []
    for r in rows:
        pub, headline, meta, et, sev, rationale = r[0], r[1], r[2], r[3], r[4], r[5]
        et = (et or "news").strip().lower()
        type_counts[et] = type_counts.get(et, 0) + 1
        sentiment = None
        try:
            md = _json.loads(meta) if isinstance(meta, str) else (meta or {})
            for ins in (md.get("insights") or []):
                if isinstance(ins, dict) and (ins.get("ticker") or "").upper() == symbol.upper():
                    sentiment = (ins.get("sentiment") or "").lower() or None
                    break
        except Exception:
            sentiment = None
        if sentiment in sent_counts:
            sent_counts[sentiment] += 1
        items.append({
            "date": str(pub)[:10],
            "severity": sev,
            "event_type": et,
            "headline": strip_html(headline)[:160],
            "sentiment": sentiment,
        })

    # rank items by severity (desc) then recency (desc); cap to top_n
    items.sort(key=lambda it: (_MATERIAL_SEV.get(it["severity"], 0), it["date"]), reverse=True)
    dominant = max(type_counts.items(), key=lambda kv: kv[1])[0] if type_counts else None
    return {
        "n": len(rows),
        "dominant_narrative": dominant,
        "sentiment_counts": sent_counts,
        "items": items[:int(top_n)],
    }


# ---------------------------------------------------------------------------
# Phase 5.5e — Management guidance delivery track record
# ---------------------------------------------------------------------------

def get_guidance_track_record(
    symbol: str,
    conn: Any,
    *,
    lookback_quarters: int = 8,
    as_of: Any = None,
) -> dict[str, Any]:
    """Score management's history of meeting / missing / beating guidance.

    Phase 6.0b: reads from the **`earnings_actuals`** table (populated
    by consensus_engine on every refresh) — `surprise_dir` carries the
    beat / miss / in_line classification and `surprise_pct` the magnitude.
    Falls back to legacy `earnings_events.actual_json` / `thesis_impact`
    parsing for symbols not yet covered by earnings_actuals.

    T2 (2026-07-05 PIT leakage fix): `as_of` restricts the beat/miss prints
    to rows with `reported_at <= as_of` (the report date IS the knowable
    date, so pre-anchor prints are genuinely point-in-time). The legacy
    `earnings_events` fallback is SKIPPED on the anchored path — its
    review_json classification can be written well after the report date,
    so its vintage cannot be proven. Live path (as_of=None) is unchanged.

    Output:
        {
          "quarters_evaluated": <int>,        # quarters with usable data
          "n_met": <int>, "n_miss": <int>, "n_beat": <int>,
          "reliability_score": <float|None>,  # (beat+met)/total, [0,1]
          "recent_streak": "<str|None>",
          "guidance_credibility_band": "HIGH"|"MEDIUM"|"LOW"|"INSUFFICIENT",
          "data_source": "earnings_actuals" | "earnings_events" | "none",
        }
    """
    import json as _json
    from sqlalchemy import text

    n_beat = n_met = n_miss = 0
    classified_recent: list[str] = []  # most recent first
    data_source = "none"

    # ---- Primary: earnings_actuals (richer, already populated by
    # consensus_engine on every refresh; ~1440 rows / 182 symbols in prod) ----
    try:
        if as_of is not None:
            # PIT path (T2): only prints REPORTED on/before the anchor count.
            # Day-end padding matches the expectations common._day_end
            # convention; savepoint-wrapped so a failed read can't poison a
            # shared Postgres transaction.
            with conn.begin_nested():
                rows = conn.execute(text(
                    "SELECT period_end, surprise_dir, surprise_pct "
                    "FROM earnings_actuals "
                    "WHERE symbol = :s AND surprise_dir IS NOT NULL "
                    "  AND surprise_dir <> 'unknown' "
                    "  AND reported_at IS NOT NULL AND reported_at <= :asof "
                    "ORDER BY period_end DESC "
                    "LIMIT :lim"
                ), {"s": symbol, "lim": int(lookback_quarters),
                    "asof": str(as_of)[:10] + "T23:59:59+00:00"}).fetchall()
        else:
            rows = conn.execute(text(
                "SELECT period_end, surprise_dir, surprise_pct "
                "FROM earnings_actuals "
                "WHERE symbol = :s AND surprise_dir IS NOT NULL "
                "  AND surprise_dir <> 'unknown' "
                "ORDER BY period_end DESC "
                "LIMIT :lim"
            ), {"s": symbol, "lim": int(lookback_quarters)}).fetchall()
    except Exception as e:
        log.debug("get_guidance_track_record earnings_actuals(%s): %s", symbol, e)
        rows = []

    if rows:
        data_source = "earnings_actuals"
        for r in rows:
            sd = (r[1] or "").lower()
            if sd in ("beat", "above", "exceeded"):
                n_beat += 1; classified_recent.append("beat")
            elif sd in ("met", "in_line", "inline"):
                n_met += 1; classified_recent.append("met")
            elif sd in ("miss", "below", "missed"):
                n_miss += 1; classified_recent.append("miss")

    # ---- Fallback: legacy earnings_events.actual_json + thesis_impact ----
    # Skipped on the PIT path (as_of set): the legacy rows' classification
    # vintage cannot be proven, so an anchored read must not consume them.
    if not classified_recent and as_of is None:
        def _coerce(j: Any) -> dict | None:
            if j is None:
                return None
            if isinstance(j, dict):
                return j
            if isinstance(j, str):
                try:
                    return _json.loads(j)
                except Exception:
                    return None
            return None

        try:
            rows = conn.execute(text(
                "SELECT report_date, actual_json, review_json, thesis_impact "
                "FROM earnings_events "
                "WHERE symbol = :s AND actual_json IS NOT NULL "
                "ORDER BY report_date DESC "
                "LIMIT :lim"
            ), {"s": symbol, "lim": int(lookback_quarters)}).fetchall()
        except Exception as e:
            log.debug("get_guidance_track_record earnings_events(%s): %s", symbol, e)
            rows = []

        if rows:
            data_source = "earnings_events"
        for r in rows:
            actual = _coerce(r[1]) or {}
            review = _coerce(r[2]) or {}
            thesis_impact = (r[3] or "").lower()

            # Phase 6.0b: review_json.eps_beat_miss is the actual schema
            # written by process_earnings_actuals (earnings_engine.py:571).
            # Read it first; fall back to thesis_impact column with the
            # full set of values that function emits.
            verdict: str | None = None
            if review.get("eps_beat_miss"):
                v = str(review["eps_beat_miss"]).lower()
                if v in ("beat", "above", "exceeded"):
                    verdict = "beat"
                elif v in ("met", "in_line", "inline"):
                    verdict = "met"
                elif v in ("miss", "below", "missed"):
                    verdict = "miss"
            elif "beat_consensus" in actual:
                verdict = "beat" if bool(actual["beat_consensus"]) else "miss"
            elif review.get("beat_consensus") is not None:
                verdict = "beat" if bool(review["beat_consensus"]) else "miss"
            elif thesis_impact in (
                "strongly_confirms", "confirms", "strengthened", "validated", "beat",
            ):
                verdict = "beat"
            elif thesis_impact in ("neutral", "maintained", "met"):
                verdict = "met"
            elif thesis_impact in (
                "thesis_broken", "challenges", "weakened", "missed", "miss",
            ):
                verdict = "miss"

            if verdict == "beat":
                n_beat += 1; classified_recent.append("beat")
            elif verdict == "met":
                n_met += 1; classified_recent.append("met")
            elif verdict == "miss":
                n_miss += 1; classified_recent.append("miss")

    n_eval = n_beat + n_met + n_miss
    if n_eval == 0:
        return {
            "quarters_evaluated": 0,
            "n_met": 0, "n_miss": 0, "n_beat": 0,
            "reliability_score": None,
            "recent_streak": None,
            "guidance_credibility_band": "INSUFFICIENT",
            "data_source": data_source,
        }

    reliability = (n_beat + n_met) / n_eval
    # Bands: ≥0.80 HIGH, 0.50-0.79 MEDIUM, <0.50 LOW.
    if reliability >= 0.80:
        band = "HIGH"
    elif reliability >= 0.50:
        band = "MEDIUM"
    else:
        band = "LOW"

    # Streak: longest run of identical recent verdicts at the head of
    # classified_recent (most recent first).
    streak: str | None = None
    if classified_recent:
        head = classified_recent[0]
        run = 1
        for v in classified_recent[1:]:
            if v == head:
                run += 1
            else:
                break
        if run >= 2:
            streak = f"{run} consecutive {head}{'s' if run > 1 else ''}"

    return {
        "quarters_evaluated": n_eval,
        "n_met": n_met,
        "n_miss": n_miss,
        "n_beat": n_beat,
        "reliability_score": round(reliability, 3),
        "recent_streak": streak,
        "guidance_credibility_band": band,
        "data_source": data_source,
        # F13 — states what the numbers above ACTUALLY compare, because the key
        # names say "guidance credibility" and the comparison is against the
        # analyst consensus estimate (`earnings_actuals.estimated_eps`), not
        # against company guidance. Keys are kept for compatibility (6 test files
        # and several engines read them); this field prevents a consumer from
        # inferring management provenance that the data does not carry. A chronic
        # sandbagger beats every quarter and scores maximally "credible" here.
        "measures": "actual_eps_vs_analyst_consensus_estimate",
        "not_measured": "management_guidance_vs_delivery",
    }


# ===========================================================================
# Expectations Engine Phase 3 (PR-3.1) — BLIND EVIDENCE PACKS
# ===========================================================================
# A blind evidence pack is a structured, content-hashable snapshot of the
# PRICE-BLIND evidence about a symbol — fundamentals, growth/margin history,
# segment mix, dated filing/news snippets, sector/cohort context — with EVERY
# price-anchoring block stripped (spot, price targets, sell-side ratings, prior
# analyst verdict/conviction, upside %, any dollar-valued target). It is the
# ONLY surface the later LLM grader seats may consume, and PRICE LEAKAGE into
# it is the #1 integrity risk in the whole grader layer.
#
# Two guarantees:
#   1. Structural — build_pack(blind=True) NEVER assembles a price-anchoring
#      field into the pack (the assembler only reads the blind-safe surfaces).
#   2. Deterministic linter — _blind_pack_lint() is a conservative regex
#      firewall over the SERIALIZED pack that HARD-FAILS on any price-like
#      token that slipped through (a snippet, a stray field). It is
#      false-positive-safe: better to flag/strip a borderline line than leak.
#
# Both must pass. A pack whose linter fails is returned with linter_ok=False +
# the findings, and (in blind mode) its leaky strings are scrubbed out so the
# returned pack is safe even when a source leaked.
import hashlib as _hashlib
import json as _json
import re as _re
import unicodedata as _unicodedata
from datetime import datetime as _dt2, timezone as _tz2

from sqlalchemy import text  # module-scope import for the Phase-3 DB helpers
                             # below (quant_briefing imports `text` locally
                             # elsewhere; the pack builders need it at scope).

BLIND_PACK_VERSION = "evidence_pack:v1"


def _blind_packs_enabled() -> bool:
    return os.getenv("XE_BLIND_PACKS_ENABLED", "0").lower() in ("1", "true", "yes")


def _pack_spot_band() -> float:
    """Fractional ±band for the spot-proximity redactor. Default 0.30. A bad
    env value degrades to the default, never crashes."""
    try:
        v = float(os.getenv("XE_PACK_SPOT_BAND", "0.30"))
        return v if v > 0 else 0.30
    except (TypeError, ValueError):
        return 0.30


# ── Unicode normalization (defeats fullwidth ＄, ZWSP, and other homoglyph /
#    zero-width evasions BEFORE the ASCII-anchored linter/scrubber runs) ──────
# Zero-width + BOM chars a leaker could splice into a number to break a regex
# (e.g. "$​300"). Stripped so "$​300" collapses to "$300".
_ZERO_WIDTH_CHARS = "".join(("​", "‌", "‍", "﻿"))
_ZERO_WIDTH_RE = _re.compile("[" + _ZERO_WIDTH_CHARS + "]")


def _normalize_text_nfkc(s: object) -> str:
    """NFKC-normalize + strip zero-width chars. NFKC folds fullwidth digits and
    the fullwidth dollar sign (＄ U+FF04 → $), so an evasion written in
    fullwidth/compatibility forms is normalized to the ASCII the firewall
    patterns anchor on. Non-strings pass through untouched (returned as-is via
    str()). Never raises."""
    if not isinstance(s, str):
        return s  # type: ignore[return-value]
    try:
        n = _unicodedata.normalize("NFKC", s)
        return _ZERO_WIDTH_RE.sub("", n)
    except Exception:
        return s


# ── The anti-leakage firewall — leak-token regex set ────────────────────────
# Each pattern targets a distinct way a PRICE could reach a grader. Kept
# deliberately broad/conservative (false-positive-safe): a matched line is
# treated as a leak and stripped in blind mode. Tuple = (name, compiled_regex)
# so findings are legible in the linter report.
_LEAK_PATTERNS: list[tuple[str, "_re.Pattern[str]"]] = [
    # Any dollar amount: "$12", "$ 12", "$1,234.56", "US$3".
    ("dollar_amount", _re.compile(r"(?:US)?\$\s?\d[\d,]*(?:\.\d+)?")),
    # Non-USD currency amounts: "€182.50", "£300", "¥1,208".
    ("fx_currency_amount", _re.compile(r"[€£¥]\s?\d[\d,]*(?:\.\d+)?")),
    # "USD 300" / "300 USD" (worded currency, no symbol).
    ("usd_worded", _re.compile(r"\bUSD\s?\d[\d,]*(?:\.\d+)?", _re.I)),
    ("usd_worded_suffix", _re.compile(r"\d[\d,]*(?:\.\d+)?\s?USD\b", _re.I)),
    # Explicit price-target language.
    ("price_target", _re.compile(r"\bprice\s+targets?\b", _re.I)),
    ("target_price", _re.compile(r"\btarget\s+price\b", _re.I)),
    ("target_of", _re.compile(r"\btarget\s+of\b\s*[\$€£¥]?\s*\d", _re.I)),
    ("objective_of_to", _re.compile(r"\bobjective\b\s*(?:of|to)\s*[\$€£¥]?\s*\d", _re.I)),
    ("objective_word", _re.compile(r"\bobjective\b", _re.I)),
    ("pt_abbrev", _re.compile(r"\bPT\b\s*[:=]?\s*\$?\d")),
    ("fair_value", _re.compile(r"\bfair\s+value\b", _re.I)),
    ("intrinsic_value", _re.compile(r"\bintrinsic\s+value\b", _re.I)),
    ("valued_at", _re.compile(r"\b(?:worth|valued\s+at)\b\s*[\$€£¥]?\s*\d", _re.I)),
    # Sell-side rating vocabulary.
    ("rating_word", _re.compile(r"\b(?:overweight|underweight|equal[\s-]?weight|market[\s-]?perform|sector[\s-]?perform|outperform|underperform)\b", _re.I)),
    ("buy_sell_hold_rating", _re.compile(r"\b(?:strong\s+)?(?:buy|sell|hold)\b\s*(?:rating|recommendation)?", _re.I)),
    ("rating_colon", _re.compile(r"\brating(?:s)?\s*[:=]", _re.I)),
    ("consensus_rating", _re.compile(r"\bconsensus\s+rating\b", _re.I)),
    ("upgrade_downgrade", _re.compile(r"\b(?:up|down)grade[ds]?\b", _re.I)),
    ("reiterate", _re.compile(r"\breiterat(?:e|es|ed|ing)\b", _re.I)),
    ("cut_raised_to_rating", _re.compile(r"\b(?:cut|raised|lowered|moved)\s+to\s+(?:neutral|buy|sell|hold|overweight|underweight|outperform|underperform)\b", _re.I)),
    ("turned_positive_negative", _re.compile(r"\bturned\s+(?:positive|negative|bullish|bearish)\b", _re.I)),
    # Analyst verdict / conviction leakage. The ALL-CAPS enum token
    # (POSITIVE/NEGATIVE/NEUTRAL) is a bare match — those uppercase forms are
    # the analyst verdict, never a blind-safe field value. A LOWERCASE stance
    # (positive/negative/neutral) is ambiguous — it's also a legit blind-safe
    # momentum label (`revision_momentum_90d: "positive"`), so the lowercase
    # form is only flagged in an analyst-STANCE CONTEXT (a stance verb / "desk"
    # / "verdict" / "rated" nearby), which is what an actual leak looks like
    # ("the desk stays neutral", "prior verdict was positive"). This honors the
    # re.I intent (catch lowercase verdict leaks) without over-flagging the
    # blind-safe momentum labels the assembler legitimately writes.
    ("verdict_word", _re.compile(r"\b(?:POSITIVE|NEGATIVE|NEUTRAL)\b")),
    ("verdict_stance_ctx", _re.compile(
        r"\b(?:verdict|stance|rated|desk|analysts?|remains?|stays?|stayed|"
        r"turned|reiterat\w*|call)\b[^.?!]{0,40}?\b(?:positive|negative|neutral|bullish|bearish)\b",
        _re.I)),
    ("stance_verdict_ctx", _re.compile(
        r"\b(?:positive|negative|neutral|bullish|bearish)\b[^.?!]{0,30}?\b(?:stance|verdict|rating|call|view)\b",
        _re.I)),
    ("conviction_word", _re.compile(r"\bconviction\b", _re.I)),
    # Upside / downside percentages (reveal the gap to a target).
    ("upside_downside", _re.compile(r"\b(?:up|down)side\b", _re.I)),
    # "42% higher / lower / upside / gain / return" — a pct move implies a price
    # relative to spot even with no dollar sign.
    ("pct_move", _re.compile(r"\d[\d,\.]*\s*%\s*(?:higher|lower|upside|downside|appreciation|gain|return)\b", _re.I)),
    # Valuation-multiple-implied price phrasing.
    ("trades_at", _re.compile(r"\btrades?\s+at\b", _re.I)),
    ("priced_at", _re.compile(r"\bpriced\s+at\b\s*[\$€£¥]?\s*\d", _re.I)),
    ("changed_hands", _re.compile(r"\bchanged\s+hands\b", _re.I)),
    # "closes/closed at 1,208" / "closed at €182.50" / "closes at record 1,208"
    # — a close is a price. Allows a couple of intervening words (record/around/
    # a fresh) before the number.
    ("closes_at", _re.compile(r"\bclos(?:e|es|ed|ing)\b\s+(?:at|around|near)\b(?:\s+\w+){0,3}?\s*[\$€£¥]?\s*\d", _re.I)),
    # "Apple hits 250" / "lifts to 400" — a price objective verb + number.
    ("hits_lifts_to", _re.compile(r"\b(?:hits?|lifts?|climbs?\s+to|rises?\s+to|falls?\s+to)\b\s*[\$€£¥]?\s*\d", _re.I)),
    ("multiple_of", _re.compile(r"\b\d+(?:\.\d+)?\s*x\s*(?:earnings|ebitda|sales|revenue|fcf|book)\b", _re.I)),
    # "18x FY26 EPS of 12.40" — a multiple × an EPS figure implies a price.
    ("multiple_x_eps", _re.compile(r"\b\d+(?:\.\d+)?\s*x\b.{0,40}\beps\b", _re.I)),
    ("eps_of_number", _re.compile(r"\beps\s+of\b\s*[\$€£¥]?\s*\d", _re.I)),
    ("per_share_price", _re.compile(r"\bper[\s-]?share\b.*\$", _re.I)),
    ("share_price", _re.compile(r"\bshare\s+price\b", _re.I)),
    ("spot_price", _re.compile(r"\bspot\s+price\b", _re.I)),
    ("last_close", _re.compile(r"\b(?:last|closing|current)\s+(?:price|close)\b", _re.I)),
    ("market_cap", _re.compile(r"\bmarket\s+cap(?:italization)?\b", _re.I)),
    ("stock_moved", _re.compile(r"\b(?:stock|shares?)\s+(?:rose|fell|jumped|dropped|gained|slid|surged|plunged|climbed|sank|rallied|tumbled|soared|dipped)\b", _re.I)),
]

# Field KEYS that must never appear anywhere in a blind pack payload (belt-and-
# suspenders against a future assembler bug adding a leaky key). Matched
# case-insensitively as whole keys during the recursive scan.
_FORBIDDEN_KEYS = {
    "current_price", "price", "spot", "spot_at_publish", "target_range",
    "target_low", "target_base", "target_high", "target_mean", "valuation_methods",
    "dispersion", "upside_to_base", "upside_pct", "sell_side", "sell_side_consensus",
    "price_targets", "pt", "consensus_rating", "conviction", "conviction_score",
    "view", "verdict", "analyst_view", "intrinsic_value_json", "regression_implied_value",
    "relative_value_pct", "risk_reward_ratio", "quant_baseline",
}


# ── Co-occurrence leak detection (keyword + a price number, NOT adjacent) ─────
# The adjacency-anchored patterns above miss a price target when the keyword and
# the number have words between them ("PT bumped to 450", "target set at 512",
# "worth roughly 88 a share"). For the UNAMBIGUOUS price-specific keywords we
# instead flag on CO-OCCURRENCE: the keyword AND a plain price-like number in
# the SAME sentence/window. The number must NOT be a bare percentage (45%) or a
# lone 4-digit year (2026) — so "targets 20% margin by 2026" stays clean.
_COOCCUR_KEYWORDS: list[tuple[str, "_re.Pattern[str]"]] = [
    ("cooc_price_target", _re.compile(r"\bprice\s+targets?\b", _re.I)),
    ("cooc_pt", _re.compile(r"\bPT\b")),
    ("cooc_objective", _re.compile(r"\bobjective\b", _re.I)),
    ("cooc_fair_value", _re.compile(r"\bfair\s+value\b", _re.I)),
    ("cooc_intrinsic_value", _re.compile(r"\bintrinsic\s+value\b", _re.I)),
    ("cooc_worth_share", _re.compile(r"\bworth\b.{0,30}?\b(?:a|per)\s+share\b", _re.I)),
    ("cooc_per_share", _re.compile(r"\bper\s+share\b|\ba\s+share\b|\bapiece\b", _re.I)),
    ("cooc_changed_hands", _re.compile(r"\bchanged\s+hands\b", _re.I)),
    ("cooc_price_verb", _re.compile(
        r"\b(?:closes?|closed|settled|quoted|fetch(?:es)?|reaching|reaches)\b", _re.I)),
    ("cooc_target_verb", _re.compile(
        r"\btargets?\b.{0,20}?\b(?:at|to|of|set|raised|bumped|lifted|cut)\b"
        r"|\b(?:set|raised|bumped|lifted|cut)\b.{0,20}?\btargets?\b", _re.I)),
]

# A candidate number: integer/decimal, optional comma grouping. We then filter
# out bare percentages and lone 4-digit years.
_PRICE_NUM_CANDIDATE = _re.compile(r"\d[\d,]*(?:\.\d+)?")
_YEAR_RE = _re.compile(r"(?:19|20)\d{2}")


def _has_price_number(s: str) -> bool:
    """True if `s` carries a plain price-like number (int/decimal, optional
    comma grouping) that is NOT a bare percentage and NOT a lone 4-digit year.
    ("88", "1,208", "12.40" → True; "45%", "2026", "20%" → excluded)."""
    for m in _PRICE_NUM_CANDIDATE.finditer(s):
        tok = m.group(0)
        # exclude a value immediately followed by % (a percentage)
        if s[m.end():m.end() + 1] == "%":
            continue
        # exclude a lone 4-digit year with no comma/decimal grouping
        if _YEAR_RE.fullmatch(tok):
            continue
        return True
    return False


def _price_cooccurrence_leak(s: str) -> str | None:
    """Return the co-occurrence keyword name if `s` pairs an unambiguous
    price-specific keyword with a price-like number; else None. Conservative:
    fires only when BOTH are present (keyword + a non-%/non-year number)."""
    if not _has_price_number(s):
        return None
    for name, pat in _COOCCUR_KEYWORDS:
        if pat.search(s):
            return name
    return None


def _blind_pack_lint(pack: dict) -> dict:
    """Deterministic anti-leakage firewall over a (candidate blind) pack.

    Recursively scans every string VALUE and every dict KEY of `pack` for a
    price-like token or a forbidden key. Returns:
        {"ok": bool, "findings": [ {"kind": "value"|"key", "pattern": str,
                                    "path": str, "sample": str}, ... ]}
    `ok=False` means a leak was detected. Conservative by design — never
    raises; on an internal error it FAILS CLOSED (ok=False) rather than
    passing a pack it couldn't fully scan.
    """
    findings: list[dict] = []
    try:
        def _scan(node: object, path: str) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    ks = str(k)
                    if ks.lower() in _FORBIDDEN_KEYS:
                        findings.append({
                            "kind": "key", "pattern": ks,
                            "path": f"{path}.{ks}", "sample": ks,
                        })
                    _scan(v, f"{path}.{ks}")
            elif isinstance(node, (list, tuple)):
                for i, v in enumerate(node):
                    _scan(v, f"{path}[{i}]")
            elif isinstance(node, str):
                # NFKC-normalize + strip zero-width chars FIRST so a fullwidth
                # ＄ / ZWSP-spliced number can't slip past the ASCII patterns.
                norm = _normalize_text_nfkc(node)
                for name, pat in _LEAK_PATTERNS:
                    m = pat.search(norm)
                    if m:
                        findings.append({
                            "kind": "value", "pattern": name,
                            "path": path,
                            "sample": norm[max(m.start() - 20, 0):m.end() + 20][:120],
                        })
                # Co-occurrence check, per sentence — catches a price keyword +
                # a bare number with words between them ("PT bumped to 450")
                # that the adjacency patterns above miss.
                for sent in _re.split(r"(?<=[.!?])\s+|\n+", norm):
                    cname = _price_cooccurrence_leak(sent)
                    if cname:
                        findings.append({
                            "kind": "value", "pattern": cname,
                            "path": path, "sample": sent.strip()[:120],
                        })
            # ints/floats/bools/None are not scanned as text — numeric
            # fundamentals (ratios, fractions, counts) are blind-safe. Absolute
            # dollar values must be excluded at the ASSEMBLER, not represented
            # as bare numbers (the assembler only writes ratios/fractions).
        _scan(pack, "$")
        return {"ok": len(findings) == 0, "findings": findings[:50]}
    except Exception as e:  # fail closed
        log.warning("_blind_pack_lint internal error (failing closed): %s", e)
        return {"ok": False, "findings": [{"kind": "error", "pattern": str(e),
                                           "path": "$", "sample": ""}]}


def _scrub_leaky_strings(node: object) -> object:
    """Recursively rewrite any leaky STRING value to a scrubbed form (drop the
    leaky line/clause), so a pack stays safe even when a source leaked. Used in
    blind mode after the linter flags leaks. Pure — returns a new structure."""
    if isinstance(node, dict):
        return {k: _scrub_leaky_strings(v) for k, v in node.items()
                if str(k).lower() not in _FORBIDDEN_KEYS}
    if isinstance(node, list):
        return [_scrub_leaky_strings(v) for v in node]
    if isinstance(node, str):
        # Normalize FIRST (fold fullwidth ＄, strip zero-width) so scrubbing
        # sees + removes the same tokens the linter flags, and the RETURNED
        # text is the normalized (ASCII-safe) form — never the raw original
        # that could still smuggle a homoglyph past a downstream reader.
        norm = _normalize_text_nfkc(node)
        # Drop any sentence/line that trips a leak pattern.
        chunks = _re.split(r"(?<=[.!?])\s+|\n+", norm)
        kept = []
        for c in chunks:
            cs = c.strip()
            if not cs:
                continue
            if any(pat.search(cs) for _n, pat in _LEAK_PATTERNS):
                continue
            # Also drop a sentence that pairs a price keyword with a number.
            if _price_cooccurrence_leak(cs):
                continue
            kept.append(cs)
        return " ".join(kept).strip()
    return node


# ── Spot-proximity redaction — the robust catch-all ─────────────────────────
# A blind pack's #1 leak risk is a bare price the pattern set never anticipated
# ("247.83", "1,208", "€182.50", a multiple-implied number). They all resolve
# to a NUMBER NEAR THE SPOT. So: fetch the symbol's spot once, then redact any
# numeric token in a snippet whose parsed value lands within ±band of spot.
# This is deliberately aggressive — over-redaction is safe (better strip a
# legitimate figure that happens to sit near the spot than leak the price).
# Numbers FAR from spot (a 45% margin when spot is $250, a share count, a
# revenue in millions) are untouched.
#
# A number token = an optional leading currency symbol/comma-grouped/decimal
# run. We parse it by stripping currency + grouping separators.
_NUMBER_TOKEN_RE = _re.compile(r"[\$€£¥]?\s?\d[\d,]*(?:\.\d+)?")


def _parse_number(tok: str) -> float | None:
    """Parse a matched number token → float (strip $ € £ ¥ USD, commas, spaces).
    Returns None if it doesn't parse."""
    if not tok:
        return None
    cleaned = _re.sub(r"[\$€£¥,\s]", "", tok)
    cleaned = _re.sub(r"(?i)usd", "", cleaned)
    if not cleaned or cleaned in (".", "-"):
        return None
    try:
        return float(cleaned)
    except (TypeError, ValueError):
        return None


def _redact_near_spot(text_in: str, spot: float | None, band: float) -> str:
    """Redact any numeric token within ±band of `spot`. `[redacted]` replaces
    the number. No-op when spot is unavailable/non-positive. Never raises."""
    if not text_in or not spot or spot <= 0:
        return text_in or ""
    try:
        norm = _normalize_text_nfkc(text_in)
        lo = spot * (1.0 - band)
        hi = spot * (1.0 + band)

        def _sub(m: "_re.Match[str]") -> str:
            val = _parse_number(m.group(0))
            if val is not None and lo <= val <= hi:
                return "[redacted]"
            return m.group(0)

        return _NUMBER_TOKEN_RE.sub(_sub, norm)
    except Exception:
        return text_in


def _fetch_spot_for_pack(conn, symbol: str, region: str) -> float | None:
    """Best-effort spot for the proximity redactor. Reuses the inversion
    engine's _fetch_spot (market_price_daily latest close → screen_results
    price); degrades to None on any failure. Never raises."""
    try:
        from .expectations.expectations_inversion import _fetch_spot
        return _fetch_spot(conn, symbol, region)
    except Exception as e:
        log.debug("_fetch_spot_for_pack(%s): %s", symbol, e)
        return None


def _canonical_hash(payload: dict) -> str:
    """Stable content hash over the canonical (sort-keyed) JSON of `payload`,
    EXCLUDING volatile fields (run_ts) so identical evidence dedups to one row
    regardless of when it was assembled."""
    volatile = {"run_ts", "assembled_at", "content_hash"}
    stable = {k: v for k, v in payload.items() if k not in volatile}
    blob = _json.dumps(stable, sort_keys=True, separators=(",", ":"), default=str)
    return _hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ── Blind-safe evidence assemblers (each returns price-blind structures) ─────

def _pit_anchor_str(as_of: Any) -> str | None:
    """Normalise an as-of value (date / datetime / ISO string) to YYYY-MM-DD."""
    if as_of is None:
        return None
    try:
        s = as_of.strftime("%Y-%m-%d") if hasattr(as_of, "strftime") else str(as_of)[:10]
        return s if len(s) == 10 else None
    except Exception:
        return None


# Which evidence blocks can honour an anchor, and why the rest cannot.
#
# The temporal guarantee here is deliberately narrow: "no naive lookahead on the
# gated blocks", NOT "point-in-time correct". A `published_at <= anchor` rule is
# structurally inapplicable to most of this pack — `piotroski_f`, `rev_cagr_5y`,
# `revision_momentum_90d` are bare floats carrying no date, so there is nothing to
# compare an anchor against. Gating them requires an as-of capable READER, which
# three of the six sources do not have. Recording that per block is the honest
# alternative to a blanket claim: a consumer can see exactly which evidence it is
# allowed to trust at an anchor.
_BLOCK_PIT_STATUS: dict[str, dict[str, Any]] = {
    "snippets": {"gated": True, "via": "retrieve_evidence(as_of=)",
                 "note": "published_at <= anchor; UNDATED docs are admitted by the "
                         "retrieval query, so this is not a hard gate"},
    "growth_margin_history": {"gated": True, "via": "_extract_historical(anchor_date=)",
                              "note": "company_facts filed <= anchor, latest-filed vintage"},
    "guidance_track_record": {"gated": True, "via": "get_guidance_track_record(as_of=)",
                              "note": "earnings_actuals reported_at <= anchor"},
    "fundamentals": {"gated": False, "via": "fetch_forensic_signals(symbol)",
                     "note": "no as_of parameter; forensic_signals is current-value"},
    "segments": {"gated": False, "via": "get_segment_historicals(symbol)",
                 "note": "no as_of parameter"},
    "consensus_growth": {"gated": False, "via": "fetch_consensus_signals(symbol)",
                         "note": "hardcodes now(); consensus_estimates has no "
                                 "vintage history before ~2026-03"},
}


def _per_block_pit(evidence: dict, as_of: Any) -> dict:
    """Per-block temporal provenance for an assembled pack.

    `anchored` is only meaningful when an anchor was requested; on the live path
    every block is trivially 'current' and the report says so rather than implying
    a guarantee that was never asked for.
    """
    anchor = _pit_anchor_str(as_of)
    blocks = {}
    for name, status in _BLOCK_PIT_STATUS.items():
        present = bool(evidence.get(name))
        blocks[name] = {
            "present": present,
            "gated": bool(status["gated"]) if anchor else None,
            "via": status["via"],
            "note": status["note"],
        }
    gated = [b for b, s in blocks.items() if s["gated"] and s["present"]]
    ungated = [b for b, s in blocks.items() if s["gated"] is False and s["present"]]
    return {
        "anchor": anchor,
        "mode": "anchored" if anchor else "live",
        "blocks": blocks,
        "gated_blocks": sorted(gated),
        "ungated_blocks": sorted(ungated),
        # The claim a caller may make about this pack. Never "point-in-time correct".
        "claim": ("no_naive_lookahead_on_gated_blocks" if anchor else "current_data"),
    }


def _pack_fundamentals(symbol: str, conn) -> dict:
    """Ratio/growth fundamentals — blind-safe (no absolute dollar prices).
    Pulls forensic quality scores + revenue/margin trend labels + valuation
    RATIOS (PE/PS/EV-EBITDA are multiples, not prices) + growth."""
    out: dict[str, Any] = {}
    # Forensic quality (scores, ratios — no prices).
    try:
        from .forensic_signals import fetch_forensic_signals
        f = fetch_forensic_signals(symbol) or {}
        for k in ("piotroski_f", "beneish_m", "beneish_flag", "accruals_ratio",
                  "cash_conversion_ratio", "receivables_vs_revenue_growth",
                  "inventory_trend", "cash_conversion_cycle",
                  "earnings_sustainability"):
            if f.get(k) is not None:
                out[k] = f[k]
    except Exception as e:
        log.debug("_pack_fundamentals forensic(%s): %s", symbol, e)
    return out


def _pack_growth_margin_history(symbol: str, conn, as_of: Any = None) -> dict:
    """Revenue / margin / FCF trend labels + multi-year CAGR from the forward
    model's historical extractor — all growth-rate / margin-level based, no
    absolute price. Never raises.

    `as_of` is forwarded to `_extract_historical(anchor_date=...)`, which restricts
    `company_facts` to filings visible at the anchor. This wrapper previously
    dropped the anchor, so the block was byte-identical across anchors and leaked
    the future — verified 2026-07-14 and routed around in the eval layer
    (`app/evals/pit_fundamentals.py`) rather than fixed here.
    """
    out: dict[str, Any] = {}
    try:
        from .forward_model import _extract_historical
        anchor = _pit_anchor_str(as_of)
        hist = _extract_historical(symbol, conn, anchor_date=anchor) if conn is not None else None
        if isinstance(hist, dict):
            # BLIND-SAFE keys ONLY — growth RATES + margin RATIOS + trend
            # labels. Deliberately EXCLUDES every absolute-dollar key the
            # extractor also returns (current_price, implied_price, fcf,
            # pv_fcf, year5_fcf, intrinsic_equity, ...) — copying the whole
            # dict would leak. This whitelist is the assembler-level firewall.
            for k in ("revenue_cagr", "rev_cagr_5y", "rev_std_dev",
                      "ebitda_margin_avg", "ebitda_margin_latest",
                      "ebitda_margin_trend", "ebitda_margin_y1", "ebitda_margin_y5",
                      "hist_roic", "share_growth_annual"):
                if hist.get(k) is not None:
                    out[k] = hist[k]
    except Exception as e:
        log.debug("_pack_growth_margin_history(%s): %s", symbol, e)
    return out


def _pack_segments(symbol: str, conn) -> list[dict]:
    """Segment MIX as revenue FRACTIONS (blind-safe — a fraction reveals no
    price). Drops absolute revenue dollar values, keeps names + fractions +
    per-segment margin ratios."""
    try:
        from .segment_engine import get_segment_historicals
        segs = get_segment_historicals(symbol, conn=conn, axis="product") or []
    except Exception as e:
        log.debug("_pack_segments(%s): %s", symbol, e)
        return []
    out: list[dict] = []
    for s in segs:
        entry = {
            "name": str(s.get("name", ""))[:80],
            "fraction_of_revenue": s.get("fraction_of_revenue"),
        }
        # per-segment margins are ratios → blind-safe
        if s.get("operating_margin") is not None:
            entry["operating_margin"] = s["operating_margin"]
        if s.get("ebitda_margin") is not None:
            entry["ebitda_margin"] = s["ebitda_margin"]
        out.append(entry)
    return out


def _pack_consensus_growth(symbol: str, conn) -> dict:
    """Consensus GROWTH/REVISION signals — blind-safe. Keeps revision
    momentum, beat rate, dispersion SIGNAL labels, coverage depth, forward EPS
    GROWTH; deliberately DROPS absolute EPS dollar estimates + all PT fields."""
    out: dict[str, Any] = {}
    try:
        from .consensus_engine import fetch_consensus_signals
        c = fetch_consensus_signals(symbol) or {}
        for k in ("revision_momentum_90d", "beat_streak", "beat_rate_8q",
                  "num_analysts", "eps_dispersion", "dispersion_signal",
                  "fwd_eps_growth", "ntm_rev_growth"):
            if c.get(k) is not None:
                out[k] = c[k]
    except Exception as e:
        log.debug("_pack_consensus_growth(%s): %s", symbol, e)
    return out


def _pack_guidance_track_record(symbol: str, conn, as_of: Any = None) -> dict:
    """Management beat/met/miss credibility band — blind-safe (no prices).
    Reused by claim_typer for Tier-B weighting.

    `as_of` is forwarded so the beat/miss prints are limited to
    `reported_at <= as_of` (the report date IS the knowable date). The anchored
    read already existed in `get_guidance_track_record`; this wrapper discarded
    the parameter, which is why the block leaked.
    """
    try:
        return get_guidance_track_record(symbol, conn, as_of=_pit_anchor_str(as_of))
    except Exception as e:
        log.debug("_pack_guidance_track_record(%s): %s", symbol, e)
        return {}


def build_pack(
    symbol: str,
    region: str = "us",
    *,
    blind: bool = False,
    as_of: Any = None,
    top_n_snippets: int = 10,
    conn: Any = None,
) -> dict:
    """Build a structured, content-hashable EVIDENCE PACK for `symbol`.

    `blind=False` (default): a full pack (fundamentals + growth/margin +
    segments + consensus-growth + guidance track record + dated snippets). This
    is additive — no existing caller of quant_briefing is affected.

    `blind=True`: the SAME assembly PLUS a hard anti-leakage guarantee. Every
    field the assembler reads is already price-blind (it never touches spot,
    price targets, ratings, prior verdict, upside, or dollar targets). The
    resulting pack is then run through the deterministic linter
    (`_blind_pack_lint`); if any leak slipped through a snippet, the leaky
    strings are SCRUBBED and the linter re-run, and the pack records
    `linter_ok` + `linter_findings`. The returned pack is ALWAYS safe to hand a
    grader (leaky content is scrubbed), and `linter_ok=False` flags that a
    source leaked and was cleaned.

    Anchor-aware: `as_of` (a date/datetime) filters snippets to
    `published_at <= as_of` (PIT-safe). `as_of=None` = "now".

    Returns:
        {
          "ok": bool, "symbol": str, "region": str, "blind": bool,
          "pack_version": str, "run_ts": iso, "as_of": iso|None,
          "content_hash": str,
          "linter_ok": bool, "linter_findings": [...],
          "n_snippets": int,
          "evidence": { fundamentals, growth_margin_history, segments,
                        consensus_growth, guidance_track_record,
                        snippets: [...], sector, name },
        }
    Never raises. On a fatal failure returns {"ok": False, ...} with an empty
    evidence block.
    """
    sym = (symbol or "").strip().upper()
    run_ts = _dt2.now(_tz2.utc).isoformat()
    as_of_dt = None
    if as_of is not None:
        try:
            from .expectations.common import _to_dt as _pit_to_dt
            as_of_dt = _pit_to_dt(as_of)
        except Exception:
            as_of_dt = None
    as_of_iso = as_of_dt.isoformat() if as_of_dt is not None else None

    base = {
        "ok": True, "symbol": sym, "region": region, "blind": bool(blind),
        "pack_version": BLIND_PACK_VERSION, "run_ts": run_ts, "as_of": as_of_iso,
        "content_hash": None, "linter_ok": True, "linter_findings": [],
        "n_snippets": 0, "evidence": {},
    }
    if not sym:
        return {**base, "ok": False}

    owns_conn = conn is None
    try:
        if owns_conn:
            from ..db import get_engine as _ge
            conn = _ge().connect()
    except Exception as e:
        log.debug("build_pack(%s) connect failed: %s", sym, e)
        return {**base, "ok": False}

    try:
        # Sector / name — blind-safe metadata. The `company_profiles` name
        # column differs across schemas (prod = `company_name`, migration =
        # `name`); try both so the lookup works on either. Each attempt is
        # savepoint-isolated on Postgres so a missing-column error can't poison
        # the pack transaction (SQLite/PG both safe).
        sector = None
        name = None
        for name_col in ("company_name", "name"):
            try:
                with conn.begin_nested():
                    row = conn.execute(
                        text(f"SELECT sector, {name_col} FROM company_profiles "
                             f"WHERE symbol = :s LIMIT 1"),
                        {"s": sym},
                    ).fetchone()
                if row:
                    sector, name = row[0], row[1]
                    break
            except Exception:
                continue

        # Spot for the proximity redactor (blind mode) — a savepoint-isolated
        # best-effort read so a missing price table can't poison the txn.
        spot = None
        band = _pack_spot_band()
        if blind:
            try:
                with conn.begin_nested():
                    spot = _fetch_spot_for_pack(conn, sym, region)
            except Exception as e:
                log.debug("build_pack(%s) spot fetch failed: %s", sym, e)
                spot = None

        # Each leaf read below runs on the SHARED build_pack connection. On
        # Postgres the FIRST read that raises (e.g. company_docs absent on a
        # fresh PG, or a missing helper relation) POISONS the transaction and
        # every later read fails — yet the pack would still persist with an
        # empty evidence block + ok:True + a valid content_hash. Wrapping each
        # read in a savepoint contains one failing read so the others still run.
        def _safe_read(fn, default):
            try:
                with conn.begin_nested():
                    return fn()
            except Exception as e:
                log.debug("build_pack(%s) leaf read failed: %s", sym, e)
                return default

        # Dated evidence snippets (anchor-aware, price-scrubbed by retrieval).
        # The import + call are savepoint-isolated together so a leaf failure
        # (import OR the read) can't poison the shared txn on Postgres.
        def _retrieve():
            from .expectations.evidence_retrieval import retrieve_evidence
            return retrieve_evidence(sym, region, as_of=as_of,
                                     top_n=top_n_snippets, conn=conn)

        ev = _safe_read(_retrieve, {})
        snippets = (ev or {}).get("snippets") or []

        # Blind mode: spot-proximity redaction over EVERY snippet's title + text
        # as a robust catch-all behind retrieval's own scrubber — any number
        # near spot (bare decimal, comma number, FX price, multiple-implied
        # price) is redacted here even if the pattern set never named it.
        if blind and spot:
            for s in snippets:
                if isinstance(s, dict):
                    if s.get("text"):
                        s["text"] = _redact_near_spot(s["text"], spot, band)
                    if s.get("title"):
                        s["title"] = _redact_near_spot(s["title"], spot, band)

        evidence = {
            "name": (str(name)[:120] if name else None),
            "sector": (str(sector) if sector else None),
            "fundamentals": _safe_read(lambda: _pack_fundamentals(sym, conn), {}),
            "growth_margin_history": _safe_read(
                lambda: _pack_growth_margin_history(sym, conn, as_of=as_of), {}),
            "segments": _safe_read(lambda: _pack_segments(sym, conn), []),
            "consensus_growth": _safe_read(
                lambda: _pack_consensus_growth(sym, conn), {}),
            "guidance_track_record": _safe_read(
                lambda: _pack_guidance_track_record(sym, conn, as_of=as_of), {}),
            "snippets": snippets,
        }

        pack = {**base, "evidence": evidence, "n_snippets": len(snippets)}
        # Temporal provenance, per block. Deliberately not a single boolean: only
        # half these blocks can honour an anchor at all, and a consumer needs to
        # know WHICH evidence it may trust at an anchor rather than a claim that
        # averages over the leaking ones.
        pack["per_block_pit"] = _per_block_pit(evidence, as_of)

        # ── Anti-leakage firewall (blind mode) ──────────────────────────────
        # Semantics:
        #   linter_ok  = is the RETURNED pack clean (safe to hand a grader)?
        #                True after a successful scrub; False only if a leak
        #                SURVIVED scrubbing (residual) — a hard integrity fail.
        #   leaked     = did ANY source leak (before scrub)? A source-quality
        #                signal even when the pack was cleaned.
        #   linter_findings = what leaked (original) + any residual leaks.
        if blind:
            lint = _blind_pack_lint(pack["evidence"])
            if not lint["ok"]:
                # A source leaked → scrub the leaky strings, drop forbidden
                # keys, re-lint. The returned pack is safe once scrub succeeds.
                pack["leaked"] = True
                pack["evidence"] = _scrub_leaky_strings(pack["evidence"])
                relint = _blind_pack_lint(pack["evidence"])
                pack["linter_ok"] = relint["ok"]
                pack["linter_findings"] = (lint["findings"] +
                                           [{**f, "residual": True} for f in relint["findings"]])[:50]
            else:
                pack["leaked"] = False
                pack["linter_ok"] = True
                pack["linter_findings"] = []

        pack["content_hash"] = _canonical_hash(pack)
        # `content_hash` is a BYTES identity (it drives persist_pack dedup) and it
        # includes `as_of`, so it changes between anchors even when the leaking
        # blocks are byte-identical — i.e. it cannot witness knowability, and read
        # as one it masks the very leak it appears to certify.
        #
        # `gated_hash` is the separate, narrower witness: a digest over ONLY the
        # blocks that actually honoured the anchor, with `as_of` excluded. Two
        # anchors that legitimately see the same gated evidence hash the same; a
        # change in gated evidence changes it. Additive — `content_hash` keeps its
        # existing recipe so dedup is unaffected.
        pack["gated_hash"] = _canonical_hash({
            "symbol": sym,
            "region": region,
            "gated": {b: evidence.get(b) for b in pack["per_block_pit"]["gated_blocks"]},
        })
        return pack
    except Exception as e:
        log.warning("build_pack(%s) failed: %s", sym, e)
        return {**base, "ok": False}
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def persist_pack(pack: dict, *, conn: Any = None) -> bool:
    """Persist an evidence pack as an IMMUTABLE, content-hashed row. INSERT ...
    ON CONFLICT (content_hash) DO NOTHING — same content dedups, never
    rewrites. Gated by XE_BLIND_PACKS_ENABLED (batch persistence). Returns True
    on a fresh write, False on dedup / disabled / failure. Never raises."""
    if not _blind_packs_enabled():
        return False
    if not isinstance(pack, dict) or not pack.get("ok") or not pack.get("content_hash"):
        return False
    owns_conn = conn is None
    try:
        if owns_conn:
            from ..db import get_engine as _ge
            eng = _ge()
            conn = eng.connect()
    except Exception as e:
        log.debug("persist_pack connect failed: %s", e)
        return False
    try:
        # JSONB binds (linter_findings, pack_json): a bare `:x` placeholder is
        # a plain text bind. On Postgres a `json.dumps` string bound bare into a
        # JSONB column relies on implicit text→jsonb coercion; match the
        # codebase convention (claim_typer._persist_claims) and CAST explicitly.
        # A plain `CAST(... AS jsonb)` would break SQLite (no jsonb type), so it
        # MUST be a dialect branch, never unconditional.
        is_sqlite = conn.engine.dialect.name == "sqlite"
        lf_ph = ":lf" if is_sqlite else "CAST(:lf AS jsonb)"
        pj_ph = ":pj" if is_sqlite else "CAST(:pj AS jsonb)"
        with conn.begin_nested() if not owns_conn else conn.begin():
            res = conn.execute(text(f"""
                INSERT INTO evidence_packs
                  (content_hash, symbol, region, run_ts, as_of, blind,
                   pack_version, linter_ok, linter_findings, n_snippets, pack_json)
                VALUES
                  (:ch, :sym, :reg, :rts, :aof, :blind,
                   :pv, :lok, {lf_ph}, :ns, {pj_ph})
                ON CONFLICT (content_hash) DO NOTHING
            """), {
                "ch": pack["content_hash"],
                "sym": pack["symbol"],
                "reg": pack.get("region", "us"),
                "rts": pack.get("run_ts"),
                "aof": pack.get("as_of"),
                # bind Python bool → PG boolean / SQLite 0-1 (never int literal)
                "blind": bool(pack.get("blind")),
                "pv": pack.get("pack_version", BLIND_PACK_VERSION),
                "lok": bool(pack.get("linter_ok", True)),
                "lf": _json.dumps(pack.get("linter_findings") or [], default=str),
                "ns": int(pack.get("n_snippets") or 0),
                "pj": _json.dumps(pack, default=str),
            })
        return int(getattr(res, "rowcount", 0) or 0) > 0
    except Exception as e:
        log.warning("persist_pack(%s) failed: %s", pack.get("symbol"), e)
        return False
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
