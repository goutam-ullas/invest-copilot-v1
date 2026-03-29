"""
Finding Extractor — converts raw tool outputs into structured findings.

This is the bridge between the analytics engine (L2) and the reasoning layer (L4).
Each extractor inspects a tool result and produces 0..N findings with type, severity,
drivers, evidence, and suggested next investigations.

All functions return lists of finding dicts. Never raise.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

FINDING_EXTRACTION_ENABLED = os.getenv("FINDING_EXTRACTION_ENABLED", "0").lower() in ("1", "true", "yes")


def extract_findings(
    tool_name: str,
    result: dict,
    user_id: str,
    investigation_id: str | None = None,
    run_id: str | None = None,
    persist: bool = True,
) -> list[dict]:
    """
    Extract structured findings from a tool result.
    Returns list of finding dicts (already persisted if persist=True).
    """
    if not FINDING_EXTRACTION_ENABLED:
        return []

    extractor = _EXTRACTORS.get(tool_name)
    if not extractor:
        return []

    try:
        raw_findings = extractor(result, run_id=run_id)
    except Exception as e:
        log.warning("extract_findings(%s) failed: %s", tool_name, e)
        return []

    if not raw_findings:
        return []

    if persist:
        from .investigation_engine import create_finding, update_run_findings_count, supersede_old_findings
        # B4: Supersede old findings of same type before creating new ones
        if investigation_id:
            seen_types: set[str] = set()
            for f in raw_findings:
                ft = f["finding_type"]
                if ft not in seen_types:
                    supersede_old_findings(investigation_id, ft)
                    seen_types.add(ft)
        for f in raw_findings:
            create_finding(
                user_id=user_id,
                finding_type=f["finding_type"],
                severity=f["severity"],
                title=f["title"],
                description=f.get("description"),
                symbols=f.get("symbols"),
                drivers=f.get("drivers"),
                evidence=f.get("evidence"),
                next_investigations=f.get("next_investigations"),
                investigation_id=investigation_id,
            )
        if run_id:
            update_run_findings_count(run_id, len(raw_findings))

    return raw_findings


# ---------------------------------------------------------------------------
# Per-tool extractors
# ---------------------------------------------------------------------------

def _extract_concentration(result: dict, run_id: str | None = None) -> list[dict]:
    """Extract findings from concentration_analysis tool output."""
    findings: list[dict] = []
    evidence_base = [{"source": "analysis_run", "run_id": run_id, "tool": "concentration_analysis"}] if run_id else []

    conc = result.get("concentration", {})
    hhi = conc.get("hhi", 0)
    position_count = conc.get("position_count", 0)

    # HHI concentration
    if hhi > 2500:
        findings.append({
            "finding_type": "concentration_risk",
            "severity": "critical",
            "title": f"Very concentrated portfolio (HHI {hhi:,.0f})",
            "description": f"Your portfolio HHI of {hhi:,.0f} indicates very high concentration. "
                          f"Diversified portfolios typically have HHI below 1000.",
            "drivers": [{"driver": "hhi", "value": hhi, "threshold": 2500}],
            "evidence": evidence_base,
            "next_investigations": [
                {"question": "What sectors am I missing for diversification?", "type": "sector_gap"},
                {"question": "Stress test my portfolio in a market crash", "type": "risk_exposure"},
            ],
        })
    elif hhi > 1500:
        findings.append({
            "finding_type": "concentration_risk",
            "severity": "warning",
            "title": f"Concentrated portfolio (HHI {hhi:,.0f})",
            "description": f"HHI of {hhi:,.0f} suggests moderate concentration risk.",
            "drivers": [{"driver": "hhi", "value": hhi, "threshold": 1500}],
            "evidence": evidence_base,
            "next_investigations": [
                {"question": "Which positions should I trim to reduce concentration?", "type": "what_if"},
            ],
        })

    # Single position dominance
    max_single = conc.get("max_single", {})
    max_weight = max_single.get("weight", 0) if isinstance(max_single, dict) else 0
    max_symbol = max_single.get("symbol", "?") if isinstance(max_single, dict) else "?"
    if max_weight > 0.20:
        findings.append({
            "finding_type": "concentration_risk",
            "severity": "critical",
            "title": f"{max_symbol} is {max_weight*100:.0f}% of portfolio",
            "description": f"A single position at {max_weight*100:.0f}% creates outsized risk. "
                          f"Consider whether this concentration is intentional.",
            "symbols": [max_symbol],
            "drivers": [{"driver": "position_weight", "value": max_weight, "threshold": 0.20, "symbol": max_symbol}],
            "evidence": evidence_base,
            "next_investigations": [
                {"question": f"What if I trim {max_symbol} to 10%?", "type": "what_if"},
                {"question": f"Run forensic check on {max_symbol}", "type": "quality_concern"},
            ],
        })
    elif max_weight > 0.15:
        findings.append({
            "finding_type": "concentration_risk",
            "severity": "warning",
            "title": f"{max_symbol} is {max_weight*100:.0f}% of portfolio",
            "symbols": [max_symbol],
            "drivers": [{"driver": "position_weight", "value": max_weight, "threshold": 0.15, "symbol": max_symbol}],
            "evidence": evidence_base,
        })

    # Missing sectors
    missing = result.get("missing_sectors", [])
    if len(missing) > 3:
        findings.append({
            "finding_type": "sector_gap",
            "severity": "warning",
            "title": f"Missing {len(missing)} sectors",
            "description": f"Your portfolio has no exposure to: {', '.join(missing[:5])}",
            "drivers": [{"driver": "missing_sectors", "value": len(missing), "threshold": 3, "sectors": missing}],
            "evidence": evidence_base,
            "next_investigations": [
                {"question": "Screen for quality stocks in the missing sectors", "type": "opportunity"},
            ],
        })

    return findings


def _extract_stress_test(result: dict, run_id: str | None = None) -> list[dict]:
    """Extract findings from stress_test tool output."""
    findings: list[dict] = []
    evidence_base = [{"source": "analysis_run", "run_id": run_id, "tool": "stress_test"}] if run_id else []

    # Handle both single-scenario and all-scenarios format
    scenarios = result.get("scenarios", {})
    if not scenarios and result.get("scenario"):
        # Single scenario result
        scenarios = {result["scenario"]: result}

    for scenario_name, data in scenarios.items():
        if isinstance(data, dict):
            raw = data.get("estimated_total_loss_pct", 0)
            loss_pct = abs(raw)
            # Normalize: if value looks like a fraction (< 1), convert to percentage
            if loss_pct < 1:
                loss_pct *= 100
        else:
            continue

        if loss_pct > 40:
            findings.append({
                "finding_type": "risk_warning",
                "severity": "critical",
                "title": f"{scenario_name}: {loss_pct:.0f}% portfolio loss",
                "description": f"In a {scenario_name} scenario, your portfolio could lose {loss_pct:.0f}%, "
                              f"significantly more than the market benchmark.",
                "drivers": [{"driver": "scenario_loss", "value": loss_pct, "threshold": 40, "scenario": scenario_name}],
                "evidence": evidence_base,
                "next_investigations": [
                    {"question": "Which positions drive the most downside risk?", "type": "risk_exposure"},
                    {"question": "How can I hedge against this scenario?", "type": "what_if"},
                ],
            })
        elif loss_pct > 25:
            findings.append({
                "finding_type": "risk_warning",
                "severity": "warning",
                "title": f"{scenario_name}: {loss_pct:.0f}% portfolio loss",
                "description": f"Notable downside risk in {scenario_name} scenario.",
                "drivers": [{"driver": "scenario_loss", "value": loss_pct, "threshold": 25, "scenario": scenario_name}],
                "evidence": evidence_base,
            })

    # Check worst positions
    worst = result.get("worst_positions", [])
    for pos in worst[:3]:
        sym = pos.get("symbol", "")
        pos_loss = abs(pos.get("loss_pct", 0))
        if pos_loss < 1:
            pos_loss *= 100
        if pos_loss > 50:
            findings.append({
                "finding_type": "risk_warning",
                "severity": "warning",
                "title": f"{sym} could lose {pos_loss:.0f}% in stress scenario",
                "symbols": [sym],
                "drivers": [{"driver": "position_stress_loss", "value": pos_loss, "symbol": sym}],
                "evidence": evidence_base,
                "next_investigations": [
                    {"question": f"Run forensic check on {sym}", "type": "quality_concern"},
                ],
            })

    return findings


def _extract_forensic(result: dict, run_id: str | None = None) -> list[dict]:
    """Extract findings from forensic_check tool output."""
    findings: list[dict] = []
    evidence_base = [{"source": "analysis_run", "run_id": run_id, "tool": "forensic_check"}] if run_id else []
    symbol = result.get("symbol", "?")
    signals = result.get("signals") or result

    beneish_m = signals.get("beneish_m")
    beneish_flag = signals.get("beneish_flag", "")
    piotroski_f = signals.get("piotroski_f")

    if beneish_m is not None and beneish_m > -1.46:
        findings.append({
            "finding_type": "quality_flag",
            "severity": "critical",
            "title": f"{symbol}: Earnings manipulation risk (Beneish M={beneish_m:.2f})",
            "description": f"Beneish M-score of {beneish_m:.2f} exceeds the -1.46 threshold, "
                          f"suggesting potential earnings manipulation.",
            "symbols": [symbol],
            "drivers": [{"driver": "beneish_m", "value": beneish_m, "threshold": -1.46}],
            "evidence": evidence_base,
            "next_investigations": [
                {"question": f"Deep dive on {symbol} valuation and accounting quality", "type": "quality_concern"},
                {"question": f"Compare {symbol} with industry peers", "type": "opportunity"},
            ],
        })

    if piotroski_f is not None and piotroski_f < 4:
        findings.append({
            "finding_type": "quality_flag",
            "severity": "warning",
            "title": f"{symbol}: Weak fundamentals (Piotroski F={piotroski_f})",
            "description": f"Piotroski F-score of {piotroski_f}/9 suggests weak financial strength.",
            "symbols": [symbol],
            "drivers": [{"driver": "piotroski_f", "value": piotroski_f, "threshold": 4}],
            "evidence": evidence_base,
        })
    elif piotroski_f is not None and piotroski_f >= 7:
        findings.append({
            "finding_type": "opportunity",
            "severity": "positive",
            "title": f"{symbol}: Strong fundamentals (Piotroski F={piotroski_f})",
            "symbols": [symbol],
            "drivers": [{"driver": "piotroski_f", "value": piotroski_f, "threshold": 7}],
            "evidence": evidence_base,
        })

    return findings


def _extract_factor_attribution(result: dict, run_id: str | None = None) -> list[dict]:
    """Extract findings from factor_attribution tool output."""
    findings: list[dict] = []
    evidence_base = [{"source": "analysis_run", "run_id": run_id, "tool": "factor_attribution"}] if run_id else []

    tilts = result.get("tilts_json", {})
    if not isinstance(tilts, dict):
        return []

    for factor, value in tilts.items():
        if isinstance(value, dict):
            value = value.get("tilt", value.get("portfolio", 0))
        if not isinstance(value, (int, float)):
            continue

        # Beta is special — measured against 1.0, not 0
        if factor == "beta":
            if value > 1.3:
                findings.append({
                    "finding_type": "factor_tilt",
                    "severity": "info",
                    "title": f"High beta tilt ({value:.2f}×)",
                    "description": "Your portfolio amplifies market moves — higher upside but also higher downside.",
                    "drivers": [{"driver": "beta", "value": value, "threshold": 1.3}],
                    "evidence": evidence_base,
                })
            elif value < 0.7:
                findings.append({
                    "finding_type": "factor_tilt",
                    "severity": "info",
                    "title": f"Low beta ({value:.2f}×) — defensive positioning",
                    "drivers": [{"driver": "beta", "value": value, "threshold": 0.7}],
                    "evidence": evidence_base,
                })
        elif abs(value) > 0.3:
            direction = "overweight" if value > 0 else "underweight"
            findings.append({
                "finding_type": "factor_tilt",
                "severity": "info",
                "title": f"{factor.capitalize()} factor {direction} ({value:+.2f})",
                "drivers": [{"driver": f"factor_{factor}", "value": value, "threshold": 0.3}],
                "evidence": evidence_base,
            })

    return findings


def _extract_monte_carlo(result: dict, run_id: str | None = None) -> list[dict]:
    """Extract findings from monte_carlo_simulation tool output."""
    findings: list[dict] = []
    evidence_base = [{"source": "analysis_run", "run_id": run_id, "tool": "monte_carlo_simulation"}] if run_id else []

    prob_loss = result.get("prob_loss", 0)
    p5_return = result.get("p5_return_pct", result.get("p5_value", 0))
    max_dd = result.get("max_drawdown_median", 0)

    if prob_loss > 0.5:
        findings.append({
            "finding_type": "risk_warning",
            "severity": "critical",
            "title": f"{prob_loss*100:.0f}% probability of loss over simulation horizon",
            "description": "Monte Carlo simulation shows more than a coin-flip chance of losing money.",
            "drivers": [{"driver": "prob_loss", "value": prob_loss, "threshold": 0.5}],
            "evidence": evidence_base,
            "next_investigations": [
                {"question": "What's driving the high loss probability?", "type": "risk_exposure"},
            ],
        })
    elif prob_loss > 0.3:
        findings.append({
            "finding_type": "risk_warning",
            "severity": "warning",
            "title": f"{prob_loss*100:.0f}% probability of loss",
            "drivers": [{"driver": "prob_loss", "value": prob_loss, "threshold": 0.3}],
            "evidence": evidence_base,
        })

    if isinstance(max_dd, (int, float)) and abs(max_dd) > 0.30:
        findings.append({
            "finding_type": "risk_warning",
            "severity": "warning",
            "title": f"Expected max drawdown: {abs(max_dd)*100:.0f}%",
            "description": "Simulations suggest significant drawdown potential.",
            "drivers": [{"driver": "max_drawdown", "value": abs(max_dd), "threshold": 0.30}],
            "evidence": evidence_base,
        })

    return findings


def _extract_portfolio_summary(result: dict, run_id: str | None = None) -> list[dict]:
    """Extract findings from portfolio_summary (delegates to concentration + other checks)."""
    findings: list[dict] = []

    # Reuse concentration extractor for the concentration/sector parts
    findings.extend(_extract_concentration(result, run_id=run_id))

    # Check valuation extremes
    val = result.get("valuation", {})
    pe_fwd = val.get("pe_fwd")
    if pe_fwd and pe_fwd > 35:
        findings.append({
            "finding_type": "valuation_signal",
            "severity": "info",
            "title": f"High portfolio valuation (Fwd P/E {pe_fwd:.1f}×)",
            "description": "Your portfolio trades at a premium valuation.",
            "drivers": [{"driver": "pe_fwd", "value": pe_fwd, "threshold": 35}],
        })

    return findings


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

_EXTRACTORS: dict[str, Any] = {
    "concentration_analysis": _extract_concentration,
    "stress_test": _extract_stress_test,
    "forensic_check": _extract_forensic,
    "factor_attribution": _extract_factor_attribution,
    "monte_carlo_simulation": _extract_monte_carlo,
    "portfolio_summary": _extract_portfolio_summary,
}
