from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable

log = logging.getLogger(__name__)

# Legacy Phase 7A debate path retired 2026-05-17 along with debate_agent.py.
# Constant kept at False so the dead code block below is bypassed and any
# external caller importing this name still resolves.
ANALYST_USE_DEBATE = False


def _normalize_excerpt_sentence_chunks(text: str) -> list[str]:
    if not text:
        return []
    flat = re.sub(r"\s+", " ", str(text)).strip()
    if not flat:
        return []
    chunks = re.split(r"(?<=[.!?])\s+", flat)
    out: list[str] = []
    for raw in chunks:
        s = raw.strip(" \t\r\n-")
        if not s:
            continue
        words = s.split()
        if len(words) < 8:
            continue
        if len(words) > 25:
            s = " ".join(words[:25]).rstrip(",;:") + "..."
        out.append(s)
        if len(out) >= 12:
            break
    return out


def _build_structured_thesis(
    symbol: str,
    view: str,
    conviction: int,
    merged_signals: dict,
    valuation_gap_label: str,
    checklist: dict,
) -> str:
    """
    Generate a readable multi-sentence thesis from quantitative signals when the LLM
    returns thin or no output. Always produces a real paragraph — never a one-liner.
    """
    parts: list[str] = []

    # Sentence 1: Opening view statement
    view_label = {"POSITIVE": "Buy", "NEGATIVE": "Sell", "NEUTRAL": "Hold"}.get(view, view.title())
    parts.append(f"{view_label} — {symbol}.")

    # Sentence 2: Valuation context
    val = checklist.get("valuation") or {}
    pe = val.get("pe_fwd")
    ev = val.get("ev_ebitda")
    mos = val.get("margin_of_safety_pct") or checklist.get("margin_of_safety")
    target = checklist.get("target_range") or {}
    upside = checklist.get("upside_pct")

    val_parts: list[str] = []
    if pe and float(pe) > 0:
        val_parts.append(f"{float(pe):.1f}x forward earnings")
    if ev and float(ev) > 0:
        val_parts.append(f"{float(ev):.1f}x EV/EBITDA")

    if val_parts:
        if view == "POSITIVE" and mos and float(mos) > 0:
            parts.append(
                f"Trades at {' and '.join(val_parts)}, roughly {float(mos):.0f}% below our estimated intrinsic value."
            )
        else:
            parts.append(f"Trades at {' and '.join(val_parts)}.")
    elif valuation_gap_label and valuation_gap_label not in ("unknown", ""):
        parts.append(f"Valuation appears {valuation_gap_label}.")

    # Sentence 3: Fundamental signals from structured data
    rev = (merged_signals.get("revenue_trend") or {}).get("label", "unknown")
    prof = (merged_signals.get("profitability_fcf") or {}).get("label", "unknown")
    bs = (merged_signals.get("balance_sheet") or {}).get("label", "unknown")
    guidance = (merged_signals.get("guidance_outlook") or {}).get("label", "unknown")

    fund_parts: list[str] = []
    if rev != "unknown":
        fund_parts.append(f"revenue trend is {rev}")
    if prof != "unknown":
        fund_parts.append(f"cash generation is {prof}")
    if bs not in ("unknown", "ok", ""):
        fund_parts.append(f"balance sheet looks {bs}")
    if guidance not in ("unknown", "mixed", ""):
        fund_parts.append(f"management guidance is {guidance}")

    if fund_parts:
        parts.append(f"Fundamentals: {'; '.join(fund_parts)}.")
    elif len(parts) < 3:
        parts.append("Fundamental data is limited — signals based on available filings and market data.")

    # Sentence 4: Price target / upside
    tlow = target.get("target_low")
    thigh = target.get("target_high") or target.get("target_base")
    if tlow and thigh and upside is not None:
        sign = "+" if float(upside) >= 0 else ""
        parts.append(
            f"Price target ${float(tlow):.0f}–${float(thigh):.0f} implies "
            f"{sign}{float(upside):.1f}% to base case."
        )
    elif upside is not None:
        sign = "+" if float(upside) >= 0 else ""
        parts.append(f"Base-case upside: {sign}{float(upside):.1f}%.")

    # Sentence 5: Conviction context
    if conviction >= 70:
        parts.append(f"Conviction is high ({conviction}) — multiple data points converge.")
    elif conviction >= 45:
        parts.append(f"Conviction is moderate ({conviction}) — some signals are mixed or data is thin.")
    else:
        parts.append(f"Conviction is low ({conviction}) — limited data available, treat as preliminary.")

    return " ".join(parts)


def _build_fallback_risks(
    symbol: str,
    merged_signals: dict,
    checklist: dict,
) -> str:
    """
    Generate user-facing risk text when the LLM returns no risk_bullets.
    Uses available signal data to produce sector-appropriate generic risks.
    """
    risks: list[str] = []

    bs = (merged_signals.get("balance_sheet") or {}).get("label", "unknown")
    if bs in ("risky", "deteriorating"):
        risks.append("Balance sheet shows elevated leverage or deteriorating quality")

    rev = (merged_signals.get("revenue_trend") or {}).get("label", "unknown")
    if rev in ("deteriorating",):
        risks.append("Revenue trajectory is declining, which may pressure margins")

    prof = (merged_signals.get("profitability_fcf") or {}).get("label", "unknown")
    if prof in ("deteriorating",):
        risks.append("Cash generation is weakening")

    # Forensic flags
    forensic = checklist.get("forensic_signals") or {}
    if forensic.get("beneish_flag") in ("flag", True, "true"):
        risks.append("Forensic screens flag potential earnings-quality concerns (Beneish M-score)")

    # If no specific risks identified, produce a generic but honest statement
    if not risks:
        risks.append("Limited filing data available — risk analysis will improve with additional SEC filings")
        risks.append("Standard equity risks apply: market volatility, sector rotation, macro uncertainty")

    return "\n".join(f"- {r}" for r in risks[:3])


def _fallback_quotes_from_evidence(
    evidence: list[dict[str, Any]],
    *,
    max_quotes: int = 2,
) -> list[dict[str, Any]]:
    quotes: list[dict[str, Any]] = []
    for doc in evidence:
        doc_id = doc.get("id")
        excerpt = str(doc.get("content") or "")
        doc_type = str(doc.get("doc_type") or "").strip() or "filing"
        for sentence in _normalize_excerpt_sentence_chunks(excerpt):
            quotes.append(
                {
                    "doc_id": doc_id,
                    "quote": sentence,
                    "why_it_matters": f"Direct excerpt from {doc_type} supporting the current thesis/risk framing.",
                }
            )
            break
        if len(quotes) >= max_quotes:
            break
    return quotes


def analyze_narrative_and_facts(
    *,
    llm_out: dict[str, Any] | Any,
    screener_score: float | None,
    evidence: list[dict[str, Any]],
    facts_out: dict[str, Any] | Any,
    sources_used_base: str,
    valuation_gap_label: str,
    checklist: dict[str, Any],
    heuristic_fallback: Callable[[float, int], tuple[float, int, str, str]],
    merge_signals: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
    score_from_signals: Callable[..., tuple[float, float, str]],
    build_rank_reason: Callable[..., str],
    filter_quotes: Callable[[list[Any]], list[Any]],
    json_safe: Callable[[Any], Any],
    symbol: str = "",
) -> dict[str, Any]:
    merged_signals: dict[str, Any] = {}
    catalysts: list[str] = []

    if not isinstance(llm_out, dict) or llm_out.get("_disabled") or llm_out.get("_error"):
        base = screener_score or 0.0
        score, conviction, view, explanation_short = heuristic_fallback(base, len(evidence))
        fallback_quotes = _fallback_quotes_from_evidence(evidence, max_quotes=2)
        checklist.update(
            {
                "llm_used": False,
                "llm_error": llm_out.get("_error") if isinstance(llm_out, dict) else None,
                "facts": json_safe(facts_out.get("facts")) if isinstance(facts_out, dict) else None,
                "facts_availability": json_safe(facts_out.get("availability")) if isinstance(facts_out, dict) else None,
                "quotes": json_safe(filter_quotes(fallback_quotes)),
            }
        )

        f_signals = (facts_out.get("signals") or {}) if isinstance(facts_out, dict) else {}
        merged = merge_signals({}, f_signals)
        # Inject deterministic signals for frontend display
        if checklist.get("price_momentum_signal"):
            merged["price_momentum_signal"] = checklist["price_momentum_signal"]
        merged_signals = merged
        if isinstance(merged.get("revenue_trend"), dict) or isinstance(merged.get("profitability_fcf"), dict):
            score2, conviction2_f, view2 = score_from_signals(merged, red_flags=None)
            score = score2
            conviction = int(round(max(float(conviction), float(conviction2_f))))
            view = view2
            explanation_short = f"{view}: deterministic signals from company_facts (LLM unavailable)."

        thesis = _build_structured_thesis(
            symbol, view, conviction, merged_signals, valuation_gap_label, checklist
        )
        risks = _build_fallback_risks(symbol, merged_signals, checklist)
        sources_used = sources_used_base
    else:
        llm_signals = llm_out.get("signals") or {}
        red_flags = llm_out.get("red_flags") or []
        quotes = filter_quotes(llm_out.get("quotes") or [])
        if not quotes:
            quotes = filter_quotes(_fallback_quotes_from_evidence(evidence, max_quotes=3))

        facts_signals = (facts_out.get("signals") or {}) if isinstance(facts_out, dict) else {}
        merged_signals = merge_signals(llm_signals, facts_signals)

        score, conviction_f, view = score_from_signals(merged_signals, red_flags)
        conviction = int(round(conviction_f))

        summary = (llm_out.get("summary") or "").strip()
        why_now = (llm_out.get("why_now") or "").strip()

        # New structured bull/bear cases from LLM
        bull_cases = llm_out.get("bull_cases") or []
        bear_cases = llm_out.get("bear_cases") or []

        # Scenario triggers from LLM
        scenario_triggers = llm_out.get("scenario_triggers") or {}

        # Monitoring from LLM
        monitoring = llm_out.get("monitoring") or {}

        # Legacy fallback: if LLM returned old-format thesis_bullets/risk_bullets, use them
        thesis_bullets = llm_out.get("thesis_bullets") or []
        risk_bullets = llm_out.get("risk_bullets") or []

        # Build thesis text: prefer summary paragraph, fall back to bullets
        thesis_lines = []
        if summary:
            thesis_lines.append(summary)
        # If we got structured bull_cases but no thesis_bullets, don't add bullets
        if isinstance(thesis_bullets, list) and not bull_cases:
            for b in thesis_bullets[:4]:
                if isinstance(b, str) and b.strip():
                    thesis_lines.append(f"- {b.strip()}")

        # Build risks text from bear_cases or legacy risk_bullets
        risks_lines = []
        if bear_cases and isinstance(bear_cases, list):
            for bc in bear_cases[:4]:
                if isinstance(bc, dict):
                    title = (bc.get("title") or "").strip()
                    body = (bc.get("body") or "").strip()
                    if title and body:
                        risks_lines.append(f"- **{title}**: {body}")
                    elif body:
                        risks_lines.append(f"- {body}")
                elif isinstance(bc, str) and bc.strip():
                    risks_lines.append(f"- {bc.strip()}")
        elif isinstance(risk_bullets, list):
            for b in risk_bullets[:4]:
                if isinstance(b, str) and b.strip():
                    risks_lines.append(f"- {b.strip()}")
        if isinstance(red_flags, list) and red_flags:
            rf_clean = []
            for x in red_flags:
                if isinstance(x, str) and x.strip():
                    rf_clean.append(x.strip())
            rf_clean = list(dict.fromkeys(rf_clean))[:3]
            if rf_clean:
                risks_lines.append("- Red flags: " + "; ".join(rf_clean))

        if not summary:
            summary = f"{view}: {build_rank_reason(merged_signals, valuation_gap_label, None)}."

        raw_thesis = "\n".join(thesis_lines).strip()
        # Treat thesis as thin if it's just one short line (the single-sentence fallback)
        is_thin = not raw_thesis or (
            "\n" not in raw_thesis and len(raw_thesis.lstrip("- ")) < 120
        )
        if is_thin:
            thesis = _build_structured_thesis(
                symbol, view, conviction, merged_signals, valuation_gap_label, checklist
            )
            # Append LLM summary as a bullet if it adds real content
            if summary and len(summary) > 30 and summary not in thesis:
                thesis = thesis + f"\n- {summary}"
        else:
            thesis = raw_thesis
        risks = "\n".join(risks_lines).strip()
        if not risks:
            risks = _build_fallback_risks(symbol, merged_signals, checklist)

        # Inject deterministic signals into merged_signals for frontend display
        if checklist.get("price_momentum_signal"):
            merged_signals["price_momentum_signal"] = checklist["price_momentum_signal"]

        checklist.update(
            {
                "llm_used": True,
                "signals_llm": json_safe(llm_signals),
                "signals_facts": json_safe(facts_signals),
                "signals_merged": json_safe(merged_signals),
                "facts": json_safe(facts_out.get("facts")) if isinstance(facts_out, dict) else None,
                "facts_availability": json_safe(facts_out.get("availability")) if isinstance(facts_out, dict) else None,
                "red_flags": json_safe(red_flags),
                "catalysts": json_safe(llm_out.get("catalysts") or []),
                "quotes": json_safe(quotes),
                "bull_cases": json_safe(bull_cases),
                "bear_cases": json_safe(bear_cases),
                "why_now": why_now,
                "scenario_triggers": json_safe(scenario_triggers),
                "monitoring": json_safe(monitoring),
            }
        )

        catalysts = llm_out.get("catalysts") or []

        explanation_short = (summary or f"{view} based on narrative evidence + facts.").strip()
        if len(explanation_short) > 380:
            explanation_short = explanation_short[:380] + "…"

        sources_used = sources_used_base + "+llm"

    result: dict[str, Any] = {
        "merged_signals": merged_signals,
        "catalysts": catalysts,
        "thesis": thesis,
        "risks": risks,
        "sources_used": sources_used,
        "explanation_short": explanation_short,
    }

    # Attach structured fields from LLM (only present on LLM path)
    if isinstance(llm_out, dict) and not llm_out.get("_disabled") and not llm_out.get("_error"):
        result["why_now"] = (llm_out.get("why_now") or "").strip()
        result["bull_cases"] = llm_out.get("bull_cases") or []
        result["bear_cases"] = llm_out.get("bear_cases") or []
        result["scenario_triggers"] = llm_out.get("scenario_triggers") or {}
        result["monitoring"] = llm_out.get("monitoring") or {}

    # Phase 7A legacy debate path retired 2026-05-17. The Lead Analyst
    # agent (see lead_analyst.py) is the sole modern path and runs
    # separately in analyst.py; nothing else lives here.
    return result


# ═══════════════════════════════════════════════════════════════════════
# NEW: Adversarial debate verdict blending
# ═══════════════════════════════════════════════════════════════════════

ANALYST_LLM_BLEND_WEIGHT = float(os.getenv("ANALYST_LLM_BLEND_WEIGHT", "0.50"))
ANALYST_QUALITY_ADJ_CAP = int(os.getenv("ANALYST_QUALITY_ADJ_CAP", "15"))


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def blend_analyst_verdict(
    *,
    verdict: dict[str, Any],
    quant_briefing: Any,
    facts_out: dict[str, Any] | None,
    checklist: dict[str, Any],
    merged_signals: dict[str, Any],
    score_from_signals: Callable[..., tuple[float, str]],
    heuristic_fallback: Callable[..., dict[str, Any]],
    filter_quotes: Callable[..., list[dict[str, Any]]],
    json_safe: Callable[[Any], Any],
    symbol: str | None = None,
) -> dict[str, Any]:
    """Blend adversarial debate verdict with quant signals.

    Produces the same output shape as analyze_narrative_and_facts() so
    finalize_symbol_decision() works unchanged.

    Lead Analyst path: conviction and view pass through directly because
    the agent already consumed all quant signals through its tools (DCF,
    cross_signal_analysis, comps, etc.). Blending would double-count.

    Traditional debate path: conviction is blended 50/50 with quant score
    because the debate agents received a text briefing but couldn't
    interrogate the raw data.
    """
    # ── Detect Lead Analyst verdict ─────────────────────────────────────
    _debate_meta = verdict.get("debate") or {}
    _is_lead_analyst = _debate_meta.get("type") == "lead_analyst"

    # ── Quant conviction from merged_signals (existing deterministic path) ──
    try:
        quant_score, quant_view = score_from_signals(merged_signals)
    except Exception:
        quant_score, quant_view = 50.0, "NEUTRAL"

    # ── LLM conviction from verdict ─────────────────────────────────────
    _conviction_raw = verdict.get("conviction_score")
    llm_conviction = float(50 if _conviction_raw is None else _conviction_raw)
    llm_view = str(verdict.get("analyst_view") or "NEUTRAL")
    quality_adj = _clamp(float(verdict.get("quality_adjustment") or 0),
                         -ANALYST_QUALITY_ADJ_CAP, ANALYST_QUALITY_ADJ_CAP)

    if _is_lead_analyst:
        # ── Lead Analyst: pass through directly ────────────────────────
        # The agent already consumed quant signals via its tools (DCF,
        # cross_signal_analysis, comps, stress tests). Its conviction
        # IS the blended assessment — no further dilution needed.
        final_conviction = llm_conviction
        final_view = llm_view
    else:
        # ── Traditional debate: blend with quant score ─────────────────
        w = _clamp(ANALYST_LLM_BLEND_WEIGHT, 0.0, 1.0)
        final_conviction = (1.0 - w) * quant_score + w * llm_conviction

        # View: LLM view if conviction aligns, else quant view
        if llm_conviction >= 65 and llm_view == "POSITIVE":
            final_view = "POSITIVE"
        elif llm_conviction >= 65 and llm_view == "NEGATIVE":
            final_view = "NEGATIVE"
        elif final_conviction >= 60:
            final_view = "POSITIVE"
        elif final_conviction <= 35:
            final_view = "NEGATIVE"
        else:
            final_view = "NEUTRAL"

    # ── Build result in same shape as analyze_narrative_and_facts ───────
    thesis = verdict.get("thesis", "")
    risks_text = ""
    risks_list = verdict.get("risks") or verdict.get("bear_cases") or []
    if isinstance(risks_list, list):
        for r in risks_list:
            if isinstance(r, dict):
                risks_text += f"- {r.get('title', '')}: {r.get('body', '')}\n"
            elif isinstance(r, str):
                risks_text += f"- {r}\n"

    catalysts = verdict.get("catalysts") or []
    explanation_short = verdict.get("explanation_short", "")
    why_now = verdict.get("why_now")

    # Debate metadata
    debate = verdict.get("debate")

    result = {
        "merged_signals": merged_signals,
        "catalysts": catalysts if isinstance(catalysts, list) else [],
        "thesis": thesis,
        "risks": risks_text.strip(),
        "sources_used": ["quant_briefing", "lead_analyst"] if _is_lead_analyst else ["quant_briefing", "adversarial_debate"],
        "explanation_short": explanation_short,
        "score": final_conviction,
        "view": final_view,
        "quality_adjustment": quality_adj,
    }

    # Optional fields that downstream code checks for
    if debate:
        result["debate"] = debate
    if verdict.get("bull_cases") is not None:
        result["bull_cases"] = json_safe(verdict["bull_cases"])
    if verdict.get("bear_cases") is not None:
        result["bear_cases"] = json_safe(verdict["bear_cases"])
    if why_now:
        result["why_now"] = why_now
    if verdict.get("monitoring"):
        result["monitoring"] = json_safe(verdict["monitoring"])
    if verdict.get("scenario_triggers"):
        result["scenario_triggers"] = json_safe(verdict["scenario_triggers"])
    if verdict.get("probability_bull") is not None:
        result["probability_bull"] = verdict["probability_bull"]
    if verdict.get("dispersion_interpretation"):
        result["dispersion_interpretation"] = verdict["dispersion_interpretation"]
    if verdict.get("preferred_valuation_method"):
        result["preferred_valuation_method"] = verdict["preferred_valuation_method"]

    # Store metadata in checklist
    checklist["adversarial_debate_used"] = True
    checklist["lead_analyst_used"] = _is_lead_analyst
    checklist["llm_conviction"] = llm_conviction
    checklist["quant_conviction"] = quant_score
    checklist["final_conviction"] = final_conviction
    checklist["quality_adjustment"] = quality_adj
    if _is_lead_analyst:
        checklist["blend_mode"] = "passthrough"
    else:
        checklist["blend_mode"] = "blended"
        checklist["blended_conviction"] = final_conviction
        checklist["llm_blend_weight"] = _clamp(ANALYST_LLM_BLEND_WEIGHT, 0.0, 1.0)
    if debate:
        checklist["debate"] = debate
        checklist["debate_probability_bull"] = verdict.get("probability_bull", 0.5)
    # Persist bull/bear cases directly into checklist (not just result)
    if verdict.get("bull_cases") is not None:
        checklist["bull_cases"] = json_safe(verdict["bull_cases"])
    if verdict.get("bear_cases") is not None:
        checklist["bear_cases"] = json_safe(verdict["bear_cases"])

    # Phase 5.5: surface professional-parity fields in checklist so the
    # frontend Research card and post-deploy quality eval can read them.
    # Set unconditionally (None is fine) so the keys are stable across rows.
    checklist["variant_perception"] = verdict.get("variant_perception")
    checklist["risk_reward_ratio"] = verdict.get("risk_reward_ratio")
    # WS4c — probability-weighted reward/risk (None on the legacy debate path,
    # which doesn't author scenario_probabilities; populated on the LA path
    # via lead_analyst.persist_verdict). Key kept for schema stability.
    checklist["risk_reward_prob_weighted"] = verdict.get("risk_reward_prob_weighted")
    checklist["time_to_catalyst_days"] = verdict.get("time_to_catalyst_days")
    # WS0 — evidence provenance ledger (independence ratio + per-block tags).
    # Prefer the structured ledger computed on the QuantBriefing; fall back to
    # the verdict stash (LA path) when the briefing object isn't available.
    checklist["evidence_provenance"] = (
        getattr(quant_briefing, "_evidence_ledger", None)
        or verdict.get("_evidence_ledger")
    )
    # 2026-05-16 — LA-authored business-quality narrative. Sits on the
    # Quality tab above the Trajectory charts. Single source of opinion
    # (LA) means zero drift risk vs Thesis tab's variant_perception.
    checklist["quality_narrative"] = verdict.get("quality_narrative")
    if verdict.get("catalysts") is not None:
        checklist["catalysts"] = json_safe(verdict["catalysts"])
    for _field in (
        "bull_champion", "adversarial_challenge", "_run_price_context",
        "_bull_cases_source", "_bear_cases_source", "_risks_source",
        "_catalyst_disposition", "_citation_disposition",
        "_engine_anchor_stage", "_canonical_source",
        "_engine_anchor_error",
        "available_sources",
    ):
        if verdict.get(_field) is not None:
            checklist[_field] = json_safe(verdict[_field])

    # Phase 7.2: verdict reconciliation artifacts. `expected_price` is the
    # probability-weighted headline target (preferred over `target_base` in
    # the frontend), `scenario_probabilities` gives the weights, and `caveats`
    # is the list of headwinds that couldn't be priced into the DCF — rendered
    # as "Risks to watch" in the Thesis tab. `reconciliation_forced` +
    # `finalize_retries` are observability signals so we can audit how often
    # the agent fought the reconciler.
    if verdict.get("expected_price") is not None:
        checklist["expected_price"] = verdict["expected_price"]
    if verdict.get("scenario_probabilities") is not None:
        checklist["scenario_probabilities"] = json_safe(verdict["scenario_probabilities"])
    # Macro Research Desk — Track A1. The regime-conditional scenario tilt
    # (lead_analyst.py, gated MACRO_SCENARIO_TILT_ENABLED) records its
    # provenance on the runtime-only key verdict["_macro_tilt"]. Like
    # _tool_derived, this `_`-prefixed key does NOT auto-persist — route a
    # durable copy into the checklist next to the odds it explains so the
    # read path (get_research / /analyst/research / the bundle, which all
    # return thesis_json) can surface "how the regime moved the odds".
    # Shape: {pre, post, delta_bear_pp, rationale, signals}. Absent when the
    # tilt flag is off or no tilt was applied. Never raises.
    _macro_tilt = verdict.get("_macro_tilt")
    if isinstance(_macro_tilt, dict) and _macro_tilt:
        checklist["macro_tilt"] = json_safe(_macro_tilt)
    if verdict.get("caveats") is not None:
        checklist["caveats"] = json_safe(verdict["caveats"])
    if verdict.get("_reconciliation_forced"):
        checklist["reconciliation_forced"] = True
    if verdict.get("_reconciliation_errors"):
        checklist["reconciliation_errors"] = list(verdict["_reconciliation_errors"])
    if verdict.get("_finalize_retries"):
        checklist["finalize_retries"] = int(verdict["_finalize_retries"])

    # Phase 7.5 scenario pipeline — persist the authored bundles + per-method
    # prices + blended prices so the Scenario Analysis UI panel has data.
    # These live on the verdict (finalize_report echoes them) and on
    # run_overrides (the agent loop's per-stage captures).
    if verdict.get("per_scenario_assumptions") is not None:
        checklist["per_scenario_assumptions"] = json_safe(verdict["per_scenario_assumptions"])
    if verdict.get("per_scenario_method_prices") is not None:
        checklist["per_scenario_method_prices"] = json_safe(verdict["per_scenario_method_prices"])
    if verdict.get("per_scenario_blended_prices") is not None:
        checklist["per_scenario_blended_prices"] = json_safe(verdict["per_scenario_blended_prices"])
    _run_ov = verdict.get("run_overrides") or {}
    if isinstance(_run_ov, dict):
        if _run_ov.get("modeling_frame") is not None:
            checklist["modeling_frame"] = json_safe(_run_ov["modeling_frame"])
        if _run_ov.get("reconciliation_insights") is not None:
            checklist["reconciliation_insights"] = json_safe(_run_ov["reconciliation_insights"])
    # Reconciliation insights may also live directly on verdict (echo path).
    if (verdict.get("reconciliation_insights") is not None
            and "reconciliation_insights" not in checklist):
        checklist["reconciliation_insights"] = json_safe(verdict["reconciliation_insights"])

    # Full per-scenario method breakdown (deterministic, captured by
    # run_scenario_valuation into run_overrides). Every method's price +
    # weight + contribution, for ALL methods (dcf/forward_pe/peer/
    # consensus_pt/optionality) — not just the subset the LLM echoes into
    # per_scenario_method_prices. Enables post-hoc valuation-drift RCA.
    if isinstance(_run_ov, dict):
        _scv = {
            _sc: _run_ov[f"scenario_valuation_{_sc}"]
            for _sc in ("bear", "base", "bull")
            if _run_ov.get(f"scenario_valuation_{_sc}") is not None
        }
        if _scv:
            checklist["per_scenario_method_prices_full"] = json_safe(_scv)

    # Phase 7.10a — canonical thesis (deterministic template fallback)
    # travels on the verdict. Persist so the narrative composer fallback
    # path has something to fall back to downstream.
    if verdict.get("thesis_canonical") is not None:
        checklist["thesis_canonical"] = verdict["thesis_canonical"]

    # Phase 7.23 — narrative composer metadata. CRITICAL: the analyst.py
    # batch path (run_analyst_latest → map_verdict_to_debate_format →
    # blend_analyst_verdict → _write_research) bypasses lead_analyst.
    # persist_verdict where these fields are also surfaced. Without the
    # copy here, batch-path rows land in DB without `_narrative_source`
    # and fail the Phase 7.23g opportunity quality gate.
    for _fld in (
        "_narrative_source", "_narrative_model", "_narrative_fallback_reason",
        "_thesis_draft_agent", "_thesis_finalize_draft",
        # Phase 7.26/D4 — citation pool used by the narrative composer.
        # Shaped as a list of {id, kind, label, source_line, source_url}.
        # The frontend CitedProse component reads it directly; on legacy
        # rows where the composer didn't produce citations the field is
        # absent and prose renders without superscripts (no regression).
        "citations",
        "available_sources",
    ):
        _val = verdict.get(_fld)
        if _val is not None:
            checklist[_fld] = json_safe(_val) if isinstance(_val, (dict, list)) else _val

    # Phase DD2 Tier 4 — LLM cost telemetry. Mirrors lead_analyst.persist_verdict
    # which writes _llm_usage -> checklist_json.llm_usage (without underscore).
    # Without this on the batch path, eval_la_cost_per_symbol skips with
    # "too_few_cost_rows" forever because run_analyst_latest goes through
    # map_verdict_to_debate_format -> blend_analyst_verdict, NOT through
    # persist_verdict. We use the no-underscore key on the checklist so
    # G12 picks it up the same way it picks up the direct-LA-path rows.
    _llm_usage = verdict.get("_llm_usage")
    if _llm_usage is not None:
        checklist["llm_usage"] = json_safe(_llm_usage)

    # Phase 6.1b: persist tool-derived diagnostics. The agent's tool loop
    # records these in verdict["_tool_derived"] (see openai_llm.py:262 +
    # _summarize_tool_results). Copy them into checklist so the frontend
    # can render and historical comparison works without re-running.
    td = verdict.get("_tool_derived") or {}
    if isinstance(td, dict):
        if td.get("sensitivity_analysis") is not None:
            checklist["sensitivity_analysis"] = json_safe(td["sensitivity_analysis"])
        if td.get("stress_summary") is not None:
            checklist["stress_summary"] = json_safe(td["stress_summary"])
        if td.get("reverse_dcf") is not None:
            checklist["reverse_dcf"] = json_safe(td["reverse_dcf"])
        # Phase 7.24/Bug 8 follow-up — surface filing-citation evidence to
        # the Research-card BullBearEvidence component. These blocks now
        # include `items: [{title, body, source_line, source_url, category}]`
        # constructed from `filing_risk_factors` / `filing_opportunities`
        # (real SEC accession numbers + category labels). The frontend
        # renders clickable EDGAR pills when items are present; falls
        # through to placeholder when the tool was skipped or no filings
        # have been extracted for the symbol yet.
        if td.get("bull_champion") is not None:
            checklist["bull_champion"] = json_safe(td["bull_champion"])
        if td.get("adversarial_challenge") is not None:
            checklist["adversarial_challenge"] = json_safe(td["adversarial_challenge"])

    # Phase 7.24/Bug 8 follow-up — post-step fallback. When the LA agent
    # didn't invoke bull_champion / adversarial_challenge at all (they're
    # recommended but not strictly mandatory), still populate the
    # items[] directly from the filing tables so the UI can render
    # SEC-cited evidence. Skips when the tool-path already wrote richer
    # content (LLM prose + items).
    if symbol:
        try:
            if not (checklist.get("bull_champion") or {}).get("items"):
                from ..opportunities_engine import get_latest_opportunities
                from ..analyst_tools import _items_from_opportunities
                _opps = get_latest_opportunities(symbol)
                _bc_items = _items_from_opportunities(_opps, symbol)
                if _bc_items:
                    existing = checklist.get("bull_champion") or {}
                    if not isinstance(existing, dict):
                        existing = {}
                    existing["items"] = _bc_items
                    checklist["bull_champion"] = json_safe(existing)
            if not (checklist.get("adversarial_challenge") or {}).get("items"):
                from ..risk_factors_engine import get_latest_risks
                from ..analyst_tools import _items_from_risks
                _risks = get_latest_risks(symbol)
                _ac_items = _items_from_risks(_risks, symbol)
                if _ac_items:
                    existing = checklist.get("adversarial_challenge") or {}
                    if not isinstance(existing, dict):
                        existing = {}
                    existing["items"] = _ac_items
                    checklist["adversarial_challenge"] = json_safe(existing)
        except Exception as _ev_err:
            log.debug("bull/bear items fallback failed for %s: %s", symbol, _ev_err)

    # Phase 7.10c — reverse_dcf fallback attached directly on verdict by
    # `_handle_finalize_report` when the agent skipped the optional tool.
    # Only use if `_tool_derived.reverse_dcf` wasn't already populated.
    if "reverse_dcf" not in checklist or checklist.get("reverse_dcf") is None:
        _rdcf_fallback = verdict.get("reverse_dcf") if isinstance(verdict, dict) else None
        if _rdcf_fallback:
            checklist["reverse_dcf"] = json_safe(_rdcf_fallback)

    if isinstance(td, dict):
        # Phase 7.2b/7.2c — canonical targets + triad source label. Frontend
        # reads `triad_source` to label the headline ViewPanel target as
        # "segment SOTP" vs "aggregate DCF".
        if td.get("canonical_targets") is not None:
            checklist["canonical_targets"] = json_safe(td["canonical_targets"])
        if td.get("triad_source") is not None:
            checklist["triad_source"] = td["triad_source"]

    # Phase 7 prereq — deterministic tornado fallback.
    # `run_tornado_analysis` is Step 3b in the LA prompt and marked optional;
    # in practice the LA skips it on most symbols so `sensitivity_analysis`
    # ends up missing across the universe. The tornado handler itself is
    # pure Python (no LLM — just ±10% shocking through `_project_scenario`).
    # Compute it here as a post-step when the LA didn't call it so the
    # frontend Valuation tab's tornado chart always has data. Cost: ~1
    # extra `_project_scenario` call per shocked variable (5-6 total),
    # adds ~50ms per symbol. Frontend depends on this populating.
    if symbol and (not checklist.get("sensitivity_analysis")):
        # Phase 7.24/Bug 6 follow-up — plumb the modeling frame through to
        # the tornado handler so the handler can suppress itself when DCF
        # is zeroed or flagged (the tornado is a DCF tornado; running it
        # on a symbol where DCF is disabled produces divide-by-near-zero
        # garbage like TSLA ±6600%).
        mf = verdict.get("modeling_frame") if isinstance(verdict, dict) else None
        if not isinstance(mf, dict):
            mf = checklist.get("modeling_frame") or {}
        _method_weights = (
            mf.get("valuation_method_weights")
            or mf.get("method_weights")
            or {}
        )
        _method_limits = mf.get("method_limits") or []
        try:
            from ..analyst_tools import _handle_run_tornado_analysis
            _tornado = _handle_run_tornado_analysis(
                {},
                symbol=symbol,
                method_weights=_method_weights,
                method_limits=_method_limits,
            )
            if isinstance(_tornado, dict) and _tornado.get("tornado_suppressed"):
                # Tornado deliberately skipped (DCF not applicable for this
                # symbol) — leave `sensitivity_analysis` absent so the UI
                # renders its DataGapBand placeholder instead of garbage.
                pass
            elif isinstance(_tornado, dict) and not _tornado.get("error"):
                # Match the LA-tool-path shape stored in checklist (the
                # _summarize_tool_results helper flattens the same way).
                checklist["sensitivity_analysis"] = json_safe({
                    "top_sensitivity": _tornado.get("top_sensitivity"),
                    "confidence_band_pct": _tornado.get("confidence_band_pct"),
                    "ranked": _tornado.get("sensitivities_ranked"),
                    "interpretation": _tornado.get("interpretation"),
                    "shock_pct": _tornado.get("shock_pct"),
                    "baseline_price": _tornado.get("baseline_price"),
                    "source": "deterministic_fallback",
                })
        except Exception as _e:
            # Deterministic tornado relies on the forward_model pipeline;
            # if that fails (e.g., no historical fundamentals), we leave
            # sensitivity_analysis absent and the frontend renders an
            # "insufficient data" empty state.
            pass

    return result
