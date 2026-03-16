from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable

log = logging.getLogger(__name__)

ANALYST_USE_DEBATE = os.getenv("ANALYST_USE_DEBATE", "1").lower() in ("1", "true", "yes")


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
    Generate a readable 2-3 sentence thesis from quantitative signals when the LLM
    returns thin or no output. Always produces a real paragraph — never a one-liner.
    """
    parts: list[str] = []

    # Sentence 1: Valuation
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
        if view == "POSITIVE":
            mos_str = (
                f" — a discount the base-case model puts at {float(mos):.0f}% below intrinsic value"
                if mos and float(mos) > 0
                else ""
            )
            parts.append(
                f"{symbol} trades at {' and '.join(val_parts)}{mos_str}."
            )
        else:
            parts.append(f"{symbol} trades at {' and '.join(val_parts)}.")
    elif valuation_gap_label and valuation_gap_label not in ("unknown", ""):
        parts.append(f"{symbol} valuation is {valuation_gap_label}.")

    # Sentence 2: Fundamental signals from structured data
    rev = (merged_signals.get("revenue_trend") or {}).get("label", "unknown")
    prof = (merged_signals.get("profitability_fcf") or {}).get("label", "unknown")
    bs = (merged_signals.get("balance_sheet") or {}).get("label", "unknown")

    fund_parts: list[str] = []
    if rev != "unknown":
        fund_parts.append(f"revenue is {rev}")
    if prof != "unknown":
        fund_parts.append(f"cash generation is {prof}")
    if bs not in ("unknown", "ok", ""):
        fund_parts.append(f"balance sheet is {bs}")

    if fund_parts:
        parts.append(f"Fundamentals: {'; '.join(fund_parts)}.")

    # Sentence 3: Price target / upside
    tlow = target.get("target_low")
    thigh = target.get("target_high") or target.get("target_base")
    if tlow and thigh and upside is not None:
        sign = "+" if float(upside) >= 0 else ""
        parts.append(
            f"Price target ${float(tlow):.0f}–${float(thigh):.0f} implies "
            f"{sign}{float(upside):.1f}% to base case (conviction {conviction})."
        )
    elif upside is not None:
        sign = "+" if float(upside) >= 0 else ""
        parts.append(
            f"Base-case upside: {sign}{float(upside):.1f}% (conviction {conviction})."
        )

    if parts:
        return " ".join(parts)

    return f"{view.title()} on {symbol} — valuation: {valuation_gap_label or 'assessed'}. Conviction: {conviction}."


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
        risks = ""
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
        sources_used = sources_used_base
    else:
        llm_signals = llm_out.get("signals") or {}
        red_flags = llm_out.get("red_flags") or []
        quotes = filter_quotes(llm_out.get("quotes") or [])
        if not quotes:
            quotes = filter_quotes(_fallback_quotes_from_evidence(evidence, max_quotes=2))

        facts_signals = (facts_out.get("signals") or {}) if isinstance(facts_out, dict) else {}
        merged_signals = merge_signals(llm_signals, facts_signals)

        score, conviction_f, view = score_from_signals(merged_signals, red_flags)
        conviction = int(round(conviction_f))

        summary = (llm_out.get("summary") or "").strip()
        thesis_bullets = llm_out.get("thesis_bullets") or []
        risk_bullets = llm_out.get("risk_bullets") or []

        thesis_lines = []
        if summary:
            thesis_lines.append(summary)
        if isinstance(thesis_bullets, list):
            for b in thesis_bullets[:3]:
                if isinstance(b, str) and b.strip():
                    thesis_lines.append(f"- {b.strip()}")

        risks_lines = []
        if isinstance(risk_bullets, list):
            for b in risk_bullets[:3]:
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

    # Phase 7A: Debate agent — 3-role LLM pipeline for active_coverage symbols
    if ANALYST_USE_DEBATE and symbol:
        try:
            from ..debate_agent import run_debate, is_debate_eligible
            coverage_tier = checklist.get("coverage_tier")
            if is_debate_eligible(symbol, coverage_tier):
                evidence_context = "\n\n".join(
                    f"[{doc.get('doc_type', 'filing')}] {str(doc.get('content', ''))[:2000]}"
                    for doc in (evidence or [])[:5]
                )
                facts_context = ""
                if isinstance(facts_out, dict):
                    facts_context = (
                        f"Facts: {json.dumps(facts_out.get('facts') or {}, default=str)[:1000]}\n"
                        f"Signals: {json.dumps(facts_out.get('signals') or {}, default=str)[:500]}"
                    )
                debate_result = run_debate(
                    symbol=symbol,
                    evidence_context=evidence_context,
                    facts_context=facts_context,
                )
                if debate_result.get("debate"):
                    result["debate"] = debate_result["debate"]
                    if debate_result.get("net_thesis"):
                        result["net_thesis"] = debate_result["net_thesis"]
                        result["thesis"] = debate_result["net_thesis"]
                    if debate_result.get("conviction"):
                        result["conviction"] = debate_result["conviction"]
                    if debate_result.get("analyst_view"):
                        result["analyst_view"] = debate_result["analyst_view"]
                    checklist["debate_used"] = True
                    checklist["debate_probability_bull"] = debate_result["debate"].get("probability_bull")
                    log.info(
                        "debate_agent: used for %s (prob_bull=%.2f)",
                        symbol,
                        debate_result["debate"].get("probability_bull", 0.5),
                    )
        except Exception as e:
            log.warning("debate_agent failed for %s: %s — using single-pass", symbol, e)

    return result
