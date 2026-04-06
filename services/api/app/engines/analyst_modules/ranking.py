from __future__ import annotations

import re
from typing import Any, Callable


def _split_bullets(text: str | None, *, limit: int = 3) -> list[str]:
    if not text:
        return []
    out: list[str] = []
    for raw in str(text).splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("-"):
            s = s.lstrip("-").strip()
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _build_monitoring_triggers(
    *,
    merged_signals: dict[str, Any] | None,
    catalysts: list[str] | None,
    target_range: dict[str, Any] | None,
    upside_pct: float | None,
) -> list[str]:
    triggers: list[str] = []
    sig = merged_signals if isinstance(merged_signals, dict) else {}

    def _label(k: str) -> str:
        v = sig.get(k) if isinstance(sig.get(k), dict) else {}
        return str(v.get("label") or "").strip().lower()

    if _label("revenue_trend") == "deteriorating":
        triggers.append("Watch next revenue update for another decline versus the prior reported period.")
    if _label("profitability_fcf") == "deteriorating":
        triggers.append("Watch operating margin and cash generation; further deterioration weakens the thesis.")
    if _label("balance_sheet") == "risky":
        triggers.append("Watch leverage and liquidity metrics for signs of balance-sheet stress.")
    if _label("guidance_outlook") == "negative":
        triggers.append("Watch company guidance and estimate revisions for further downgrades.")

    if not (target_range or {}).get("available"):
        triggers.append("Wait for cleaner valuation inputs before taking a high-conviction action.")
    elif upside_pct is not None:
        try:
            if float(upside_pct) < 0:
                triggers.append("If valuation upside remains negative, avoid adding risk and reassess.")
        except Exception:
            pass

    for c in (catalysts or []):
        if isinstance(c, str) and c.strip():
            txt = c.strip()
            if txt.endswith("."):
                triggers.append(f"Track catalyst timing: {txt}")
            else:
                triggers.append(f"Track catalyst timing: {txt}.")
        if len(triggers) >= 5:
            break

    deduped: list[str] = []
    seen: set[str] = set()
    for t in triggers:
        key = t.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(t.strip())
    return deduped[:5]


def _derive_falsifier(thesis: str | None, risks: str | None) -> str | None:
    risk_lines = _split_bullets(risks, limit=3)
    if risk_lines:
        return risk_lines[0]
    thesis_lines = _split_bullets(thesis, limit=2)
    if thesis_lines:
        # Basic fallback: invert the main thesis condition.
        first = thesis_lines[0]
        return f"If this no longer holds: {re.sub(r'\\s+', ' ', first)}"
    return None


def _apply_conviction_caps(
    *,
    conviction: int,
    data_quality_score: float,
    evidence_count: int,
    target_available: bool,
    target_reason: str | None,
) -> tuple[int, list[str]]:
    capped = int(conviction)
    applied: list[str] = []

    if data_quality_score < 50.0:
        capped = min(capped, 45)
        applied.append("dq_lt_50_cap_45")
    elif data_quality_score < 60.0:
        capped = min(capped, 55)
        applied.append("dq_lt_60_cap_55")
    elif data_quality_score < 70.0:
        capped = min(capped, 65)
        applied.append("dq_lt_70_cap_65")

    if evidence_count < 2:
        capped = min(capped, 40)
        applied.append("evidence_lt_2_cap_40")
    elif evidence_count < 3:
        capped = min(capped, 50)
        applied.append("evidence_lt_3_cap_50")
    elif evidence_count < 5:
        # Graduated cap: 3 docs → 58, 4 docs → 66 (differentiates symbols)
        soft_cap = 34 + evidence_count * 8
        if capped > soft_cap:
            capped = soft_cap
            applied.append(f"evidence_lt_5_soft_cap_{soft_cap}")

    if not target_available:
        capped = min(capped, 70)
        applied.append("no_target_cap_70")
        if str(target_reason or "").strip() in {"high_anchor_disagreement", "insufficient_anchors"}:
            capped = min(capped, 60)
            applied.append("uncertain_target_cap_60")

    return int(capped), applied


# Minimum upside required for high conviction (margin-of-safety floor)
_MIN_MARGIN_OF_SAFETY_PCT = float(
    __import__("os").getenv("ANALYST_MIN_MOS_PCT", "8.0") or "8.0"
)

# Sprint 2 — conviction accuracy improvements
_FORENSIC_CAP_ENABLED = __import__("os").getenv("ANALYST_FORENSIC_CAP_ENABLED", "1").lower() in ("1", "true", "yes")
_SECTOR_MOMENTUM_PENALTY_ENABLED = __import__("os").getenv("ANALYST_SECTOR_MOMENTUM_PENALTY_ENABLED", "1").lower() in ("1", "true", "yes")
_CONSENSUS_DISAGREEMENT_ENABLED = __import__("os").getenv("ANALYST_CONSENSUS_DISAGREEMENT_ENABLED", "1").lower() in ("1", "true", "yes")


def apply_margin_of_safety_cap(
    conviction: int,
    upside_pct: float | None,
    target_available: bool,
) -> tuple[int, list[str]]:
    """Cap conviction when margin of safety is below the configured floor.

    A POSITIVE view on a stock with < 8% upside-to-target is overconfident;
    the margin-of-safety floor prevents high-conviction signals on thin-upside ideas.
    Only applied when target is available (otherwise no_target_cap_70 already applies).
    """
    if not target_available or upside_pct is None:
        return int(conviction), []
    applied: list[str] = []
    up = float(upside_pct)
    if up < _MIN_MARGIN_OF_SAFETY_PCT / 100.0:
        # Gradual ramp: cap scales from 50 (0% upside) → 65 (≥8% upside)
        cap = int(50 + 15.0 * min(max(up, 0.0) / (_MIN_MARGIN_OF_SAFETY_PCT / 100.0), 1.0))
        if int(conviction) > cap:
            applied.append(f"mos_gradual_cap_{cap}")
        conviction = min(int(conviction), cap)
    return int(conviction), applied


def finalize_symbol_decision(
    *,
    row: dict[str, Any],
    merged_signals: dict[str, Any],
    facts_out: dict[str, Any] | None,
    evidence_count: int,
    price_sanity: str | None,
    target_range: dict[str, Any] | None,
    upside_pct: float | None,
    risk_band: str | None,
    price_signals: dict[str, Any] | None,
    price_fetch_errors: list[Any] | None,
    price_snapshot: dict[str, Any] | None,
    price_sanity_detail: str | None,
    sell_side_consensus: dict[str, Any] | None,
    valuation: dict[str, Any] | None,
    catalysts: list[str] | None,
    valuation_gap_label: str,
    valuation_gap_conf: float,
    margin_of_safety: float | None,
    checklist: dict[str, Any],
    thesis: str | None,
    risks: str | None,
    explanation_short: str,
    disclosure_text: str,
    compute_penalties: Callable[..., dict[str, Any]],
    score_quality_component: Callable[[dict[str, Any]], float],
    score_valuation_component: Callable[..., float],
    score_risk_component: Callable[..., float],
    score_data_quality: Callable[..., dict[str, Any]],
    compute_composite_score: Callable[..., float],
    clamp: Callable[[float, float, float], float],
    final_action_from_components: Callable[..., tuple[str, str | None]],
    apply_valuation_view_guard: Callable[[str, float | None], tuple[str, str | None]],
    build_why_now: Callable[..., str | None],
    consensus_comparison: Callable[[str, dict[str, Any] | None], dict[str, Any] | None],
    build_rank_reason: Callable[..., str],
    safe_float: Callable[[Any], float | None],
    safe_pct: Callable[[Any], float | None],
    json_safe: Callable[[Any], Any],
) -> dict[str, Any]:
    penalties = compute_penalties(
        merged_signals=merged_signals,
        evidence_count=evidence_count,
        facts_out=facts_out,
        price_sanity=price_sanity or "missing",
        risk_band=risk_band,
        net_debt_ebitda=safe_float(row.get("net_debt_ebitda")),
    )
    quality_score = score_quality_component(merged_signals)
    valuation_score = score_valuation_component(
        upside_pct=safe_pct(upside_pct),
        target_range=target_range,
        target_reason=(target_range or {}).get("reason"),
    )
    risk_score = score_risk_component(
        risk_band=risk_band,
        net_debt_ebitda=safe_float(row.get("net_debt_ebitda")),
        price_signals=price_signals if isinstance(price_signals, dict) else None,
        merged_signals=merged_signals if isinstance(merged_signals, dict) else None,
    )
    data_quality = score_data_quality(
        evidence_count=evidence_count,
        evidence_quote_count=len((checklist.get("quotes") or [])) if isinstance(checklist.get("quotes"), list) else 0,
        facts_out=facts_out,
        price_sanity=price_sanity,
        target_range=target_range,
        fetch_errors=price_fetch_errors if isinstance(price_fetch_errors, list) else None,
    )

    score = compute_composite_score(
        quality_score=quality_score,
        valuation_score=valuation_score,
        risk_score=risk_score,
        penalties=penalties,
        data_quality_score=float(data_quality.get("score_0_100") or 0.0),
    )
    conviction = int(round(clamp(
        0.50 * quality_score
        + 0.30 * float(data_quality.get("score_0_100") or 0.0)
        + 0.20 * valuation_score,
        0.0, 100.0,
    )))

    # Signal diversity bonus — reward breadth of agreement across distinct signal categories
    _ms = merged_signals or {}
    def _lbl(key: str) -> str:
        return str((_ms.get(key) or {}).get("label") or "").strip().lower()

    _pos_checks = [
        _lbl("revenue_trend") == "improving",
        _lbl("profitability_fcf") == "improving",
        _lbl("balance_sheet") == "strong",
        _lbl("guidance_outlook") == "positive",
        _lbl("competitive_growth") == "outperforming",
        _lbl("forward_estimate_signal") in ("strong_growth", "moderate_growth"),
        _lbl("earnings_accrual_signal") == "high_quality",
        _lbl("analyst_revision_signal") in ("strong_positive", "positive"),
        _lbl("price_momentum_signal") in ("strong", "positive"),
        _lbl("insider_sentiment_signal") == "buying",
        _lbl("short_interest_signal") == "bullish",
        _lbl("sector_momentum_signal") == "outperforming",
        _lbl("sell_side_consensus_signal") in ("strong_buy", "buy"),
        _lbl("beat_acceleration_signal") in ("accelerating", "mild_acceleration"),
    ]
    _neg_checks = [
        _lbl("revenue_trend") == "deteriorating",
        _lbl("profitability_fcf") == "deteriorating",
        _lbl("balance_sheet") == "risky",
        _lbl("guidance_outlook") == "negative",
        _lbl("competitive_growth") == "lagging",
        _lbl("forward_estimate_signal") == "declining",
        _lbl("interest_coverage_signal") in ("tight", "negative"),
        _lbl("analyst_revision_signal") in ("negative", "strong_negative"),
        _lbl("price_momentum_signal") in ("weak", "negative"),
        _lbl("working_capital_signal") == "deteriorating",
        _lbl("short_interest_signal") == "bearish",
        _lbl("sector_momentum_signal") == "underperforming",
        _lbl("sell_side_consensus_signal") in ("sell", "strong_sell"),
        _lbl("beat_acceleration_signal") in ("decelerating", "mild_deceleration"),
    ]
    pos_count = sum(_pos_checks)
    neg_count = sum(_neg_checks)
    diversity_bonus = (8 if pos_count >= 7 else 4 if pos_count >= 5 else
                       -8 if neg_count >= 7 else -4 if neg_count >= 5 else 0)
    conviction = int(clamp(conviction + diversity_bonus, 0, 100))

    conviction, conviction_caps = _apply_conviction_caps(
        conviction=conviction,
        data_quality_score=float(data_quality.get("score_0_100") or 0.0),
        evidence_count=evidence_count,
        target_available=bool((target_range or {}).get("available")),
        target_reason=(target_range or {}).get("reason"),
    )
    # Margin-of-safety floor: thin upside → cap conviction even when target is available
    conviction, mos_caps = apply_margin_of_safety_cap(
        conviction=conviction,
        upside_pct=safe_pct(upside_pct),
        target_available=bool((target_range or {}).get("available")),
    )
    conviction_caps = conviction_caps + mos_caps

    # B7: Forensic signal conviction caps — Beneish M / Piotroski F
    if _FORENSIC_CAP_ENABLED:
        _extra_ctx = checklist.get("extra_context") or {}
        _forensic_ctx = (_extra_ctx.get("forensic") or {}) if isinstance(_extra_ctx, dict) else {}
        _beneish_m = _forensic_ctx.get("beneish_m") if isinstance(_forensic_ctx, dict) else None
        _piotroski_f_val = checklist.get("piotroski_f")
        if _beneish_m is not None and float(_beneish_m) > -2.22:
            conviction = min(conviction, 50)
            conviction_caps.append("forensic_flag_beneish")
        if _piotroski_f_val is not None and int(_piotroski_f_val) < 4:
            conviction = min(conviction, 55)
            conviction_caps.append("forensic_flag_piotroski")
        if (_beneish_m is not None and float(_beneish_m) < -3.0
                and _piotroski_f_val is not None and int(_piotroski_f_val) >= 7):
            conviction = int(clamp(conviction + 8, 0, 100))
            conviction_caps.append("forensic_quality_bonus")

    # B9: Sector momentum penalty — headwind or tailwind adjustment
    if _SECTOR_MOMENTUM_PENALTY_ENABLED:
        _sector_lbl = _lbl("sector_momentum_signal")
        if _sector_lbl == "underperforming" and score > 55:
            conviction = int(clamp(conviction - 15, 0, 100))
            conviction_caps.append("sector_headwind_penalty")
        elif _sector_lbl == "outperforming":
            conviction = int(clamp(conviction + 8, 0, 100))
            conviction_caps.append("sector_tailwind_bonus")

    view, action_gate_reason = final_action_from_components(
        composite_score=score,
        upside_pct=safe_pct(upside_pct),
        target_available=bool((target_range or {}).get("available")),
        data_quality_grade=str(data_quality.get("grade") or "low"),
        target_reason=(target_range or {}).get("reason"),
    )
    view, valuation_view_reason = apply_valuation_view_guard(view, safe_pct(upside_pct))

    # B10: Consensus disagreement penalty — model diverges from street consensus
    if _CONSENSUS_DISAGREEMENT_ENABLED:
        _sell_side_lbl = _lbl("sell_side_consensus_signal")
        if view == "POSITIVE" and _sell_side_lbl in ("sell", "strong_sell"):
            conviction = int(clamp(conviction - 20, 0, 100))
            conviction_caps.append("consensus_disagreement_bearish")
        elif view == "NEGATIVE" and _sell_side_lbl in ("strong_buy", "buy"):
            conviction = int(clamp(conviction - 15, 0, 100))
            conviction_caps.append("consensus_disagreement_bullish")

    uncertainty_flags: list[str] = []
    if str(data_quality.get("grade") or "").lower() == "low":
        uncertainty_flags.append("data_quality_low")
    if (price_sanity or "unknown") != "ok":
        uncertainty_flags.append("price_context_not_fresh")
    if not bool((target_range or {}).get("available")):
        uncertainty_flags.append("valuation_not_actionable")
    if evidence_count < 3:
        uncertainty_flags.append("evidence_depth_limited")
    conflicts = (merged_signals or {}).get("_conflicts") if isinstance(merged_signals, dict) else None
    if isinstance(conflicts, dict) and len(conflicts) >= 2:
        uncertainty_flags.append("signal_conflicts")

    # Fail-closed uncertainty gate for decision-grade outputs.
    if len(uncertainty_flags) >= 3:
        view = "NEUTRAL"
        conviction = min(conviction, 35)
        action_gate_reason = action_gate_reason or "uncertainty_gate"

    why_now = build_why_now(
        price_snapshot=price_snapshot,
        target_range=target_range,
        catalysts=catalysts if isinstance(catalysts, list) else [],
    )
    monitoring_triggers = _build_monitoring_triggers(
        merged_signals=merged_signals,
        catalysts=catalysts if isinstance(catalysts, list) else [],
        target_range=target_range,
        upside_pct=safe_pct(upside_pct),
    )
    falsifier = _derive_falsifier(thesis, risks)
    consensus_compare = consensus_comparison(view, sell_side_consensus)
    rank_reason = build_rank_reason(merged_signals, valuation_gap_label, penalties)

    if explanation_short:
        explanation_short = f"{explanation_short} | {rank_reason}"
    else:
        explanation_short = rank_reason
    if len(explanation_short) > 380:
        explanation_short = explanation_short[:380] + "…"

    checklist.update(
        {
            "screener_momentum": {
                "mom_12m": safe_float(row.get("mom_12m")),
                "score_momentum": safe_float(row.get("score_momentum")),
                "score_sector_neutral_mom": safe_float(row.get("score_sector_neutral_mom")),
                "role": "screener_only",
            },
            "price_snapshot": json_safe(price_snapshot),
            "price_signals": json_safe(price_signals),
            "price_sanity": price_sanity,
            "price_sanity_detail": price_sanity_detail,
            "sell_side_consensus": json_safe(sell_side_consensus),
            "consensus_comparison": json_safe(consensus_compare),
            "valuation": json_safe(valuation),
            "target_range": json_safe(target_range),
            "uncertainty_controls": json_safe((target_range or {}).get("uncertainty_controls")),
            "upside_pct": safe_pct(upside_pct),
            "margin_of_safety": safe_pct(margin_of_safety),
            "valuation_gap": {
                "label": valuation_gap_label,
                "confidence": valuation_gap_conf,
            },
            "scores": {
                "quality": clamp(quality_score, 0.0, 100.0),
                "valuation": clamp(valuation_score, 0.0, 100.0),
                "risk": clamp(risk_score, 0.0, 100.0),
                "composite": clamp(score, 0.0, 100.0),
            },
            "data_quality": json_safe(data_quality),
            "valuation_view_guard": valuation_view_reason,
            "action_gate": action_gate_reason,
            "conviction_caps_applied": conviction_caps,
            "uncertainty_flags": uncertainty_flags,
            "penalties": json_safe(penalties),
            "why_now": why_now,
            "falsifier": falsifier,
            "monitoring_triggers": monitoring_triggers,
            "decision_card": {
                "view": view,
                "conviction": conviction,
                "why_now": why_now,
                "falsifier": falsifier,
                "monitoring_triggers": monitoring_triggers,
                "uncertainty_flags": uncertainty_flags,
            },
            "rank_reason": rank_reason,
            "disclosure": disclosure_text,
            "source_map": {
                "price_snapshot": (price_snapshot or {}).get("source") if price_snapshot else None,
                "price_signals": (price_snapshot or {}).get("source") if price_snapshot else None,
                "sell_side_consensus": (sell_side_consensus or {}).get("source") if sell_side_consensus else None,
                "valuation": (valuation or {}).get("source"),
                "target_range": "derived_from_valuation",
                "why_now": "price+valuation+catalysts",
            },
            "provider_errors": json_safe(price_fetch_errors),
        }
    )

    return {
        "score": score,
        "conviction": conviction,
        "view": view,
        "why_now": why_now,
        "monitoring_triggers": monitoring_triggers,
        "falsifier": falsifier,
        "rank_reason": rank_reason,
        "explanation_short": explanation_short,
        "penalties": penalties,
        "checklist": checklist,
    }
