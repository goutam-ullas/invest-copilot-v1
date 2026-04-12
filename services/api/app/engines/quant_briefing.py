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
    insider: dict | None = None

    # ── Sector context ──────────────────────────────────────────────────
    sector_medians: dict = field(default_factory=dict)

    # ── Forward model (active_coverage only) ────────────────────────────
    forward_model: dict | None = None

    # ── Comps (if available) ────────────────────────────────────────────
    comps: dict | None = None

    # ── Quant scores (universe_scorer baseline) ─────────────────────────
    quant_baseline: dict | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_llm_context(self) -> str:
        """Compact structured text (~2500 tokens) optimized for LLM consumption."""
        lines: list[str] = []
        lines.append(f"## QUANT BRIEFING: {self.symbol}")
        if self.name:
            lines.append(f"Company: {self.name} | Sector: {self.sector or 'Unknown'}")
        if self.current_price:
            lines.append(f"Price: ${self.current_price:.2f}")
        lines.append("")

        # ── Valuation Methods ───────────────────────────────────────
        lines.append("### VALUATION (per-method targets)")
        if self.valuation_methods:
            for vm in self.valuation_methods:
                lines.append(
                    f"  {vm.get('method', '?')}: ${vm.get('target', 0):.2f} "
                    f"(weight {vm.get('weight', 0):.2f})"
                )
        tr = self.target_range
        if tr.get("available"):
            lines.append(
                f"  → Blended target: ${tr.get('target_base', 0):.2f} "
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
                lines.append(f"  Cash conversion: {f['cash_conversion_ratio']:.2f}x")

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

        # ── Sell-Side ───────────────────────────────────────────────
        if self.sell_side:
            lines.append(f"\n### SELL-SIDE RATINGS")
            ss = self.sell_side
            counts = ss.get("counts") or {}
            if counts:
                total = sum(counts.values())
                buy = counts.get("strong_buy", 0) + counts.get("buy", 0)
                lines.append(
                    f"  Ratings: {buy} Buy / {counts.get('hold', 0)} Hold / "
                    f"{counts.get('sell', 0) + counts.get('strong_sell', 0)} Sell "
                    f"({buy/total:.0%} Buy)" if total > 0 else "  No ratings"
                )
            if ss.get("target_mean"):
                lines.append(
                    f"  PT: ${ss.get('target_low', 0):.0f} - ${ss.get('target_mean', 0):.0f} - "
                    f"${ss.get('target_high', 0):.0f}"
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

        # ── Filing Sentiment ────────────────────────────────────────
        if self.filing_sentiment:
            lines.append(f"\n### FILING SENTIMENT")
            fs = self.filing_sentiment
            if fs.get("management_tone"):
                lines.append(f"  Management tone: {fs['management_tone']}")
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

        # ── Quant Baseline (universe_scorer) ────────────────────────
        if self.quant_baseline:
            lines.append(f"\n### QUANT SCORER BASELINE")
            qb = self.quant_baseline
            lines.append(f"  View: {qb.get('view', '?')} | Composite: {qb.get('score_composite', '?')}")
            if qb.get("upside_pct") is not None:
                lines.append(f"  Quant upside: {qb['upside_pct']:.1%}")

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
        insider=insider,
        sector_medians=sector_medians or {},
        forward_model=forward_model,
        comps=comps,
        quant_baseline=quant_baseline,
    )
