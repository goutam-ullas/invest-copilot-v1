# app/engines/narrative_composer.py
"""Phase 7.23 — post-reconciliation narrative composer.

Background
----------
The Lead Analyst agentic loop drafts `thesis` (and related narrative
fields) during its mid-loop tool calls, using intermediate scenario
valuation outputs. But the final headline numbers — `target_base`,
`expected_price`, `view` — are only locked when `_handle_finalize_report`
runs the reconciliation pass AFTER the LA submits its verdict. Between
the agent's mid-loop prose draft and the reconciled numbers, `target_base`
can shift materially (example in prod: PYPL agent-drafted
`$104 blended target` but reconciled `target_base=$49.33`).

The `StalePrewrittenProseBanner` on the frontend was a stopgap disclosure
that caught only view-keyword collisions, missed magnitude drift, and
often false-positive'd on unrelated language. The real fix — this module —
regenerates the narrative AFTER reconciliation so that every dollar
figure, every view claim, and every variant-perception cue in the prose
is grounded in the final reconciled verdict.

Architecture
------------
`generate_final_narrative(verdict, symbol, current_price, sector)`:
  • Structured LLM call (Opus 4.7 by default; ~$0.05/symbol).
  • Input: the full reconciled verdict dict (post finalize_report).
  • Output: {thesis, explanation_short, why_now, primary_risk,
             variant_perception, _narrative_model, _narrative_ok,
             _fallback_reason?}.
  • Validator rejects prose with dollar figures that disagree with
    target_low/base/high by more than ±5%.
  • Fallback on any failure → caller uses `thesis_canonical` (the
    deterministic, always-consistent template already built by
    `_handle_finalize_report`).

The composer is strict by design: if the LLM produces drift, the
fallback template is used instead. Never silently persist drift.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from ..integrations.openai_llm import complete_json, LLMError

log = logging.getLogger(__name__)

# Runtime-toggleable: set NARRATIVE_COMPOSER_ENABLED=0 to revert to the
# pre-fix behavior (agent's draft + thesis_canonical fallback).
NARRATIVE_COMPOSER_ENABLED = os.getenv(
    "NARRATIVE_COMPOSER_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Same model family as the Lead Analyst loop — narrative quality is the
# user-facing surface and deserves the same reasoning tier. Override via
# env var if cost-tiering becomes desirable.
NARRATIVE_MODEL = os.getenv("NARRATIVE_MODEL", "claude-opus-4-8")


def _call_claude(system: str, user: str, schema_hint: dict[str, Any], model: str) -> dict[str, Any]:
    """Compatibility shim for existing tests; resolves through narrative config."""
    return complete_json("narrative_composer", system, user, schema_hint, model=model)

# Max prose-generation attempts (1 initial + N-1 retries on validation
# failure). The retry feeds the specific anchor/spot-leak error back so the
# model self-corrects instead of dropping to the deterministic template.
NARRATIVE_MAX_ATTEMPTS = int(os.getenv("NARRATIVE_MAX_ATTEMPTS", "2"))

# How far a dollar figure in the THESIS field may stray from
# target_low/base/high/expected_price/current_price/sell-side-PT before
# we reject the prose and fall back. 2% = matches eval_numeric_consistency
# threshold (Phase G4b fix); rejected prose falls through to the
# deterministic thesis_canonical template, which is by-construction
# consistent with the reconciled anchors. Only applies to `thesis` — the
# variant_perception and other fields commonly cite consensus/historical
# figures that are legitimately different.
DOLLAR_DRIFT_TOLERANCE = 0.02

# Phase HH1 — commodity-spot leak guard. Miners / energy / commodity names
# tempt the agent to anchor on the underlying spot price ($/oz gold,
# $/bbl oil) as if it were a per-share value. Prod case (CDE, 2026-05-26):
# Coeur Mining ~$17.63/share, agent thesis cited "$2,800" (gold spot/oz)
# as a per-share anchor — 159× spot. The anchor validator already rejects
# it when anchors are present, but rejects with no safe fallback, and a
# commodity name with no per-share anchors would let it through entirely.
# This guard runs INDEPENDENT of the anchor list: any bare $-figure more
# than IMPLAUSIBLE_SPOT_MULT × current_price is structurally impossible as
# a per-share target and is rejected outright. Disable via env var.
NARRATIVE_SPOT_GUARD_ENABLED = os.getenv(
    "NARRATIVE_SPOT_GUARD_ENABLED", "1"
).lower() in ("1", "true", "yes")
IMPLAUSIBLE_SPOT_MULT = float(os.getenv("NARRATIVE_IMPLAUSIBLE_SPOT_MULT", "8.0"))

# Forbidden keywords — UPPERCASE only. Real trade recommendations use
# "BUY rating" / "HOLD the stock" / "SELL-rated". Natural prose uses
# lowercase "hold the position", "buy side", etc., which are fine.
# Matching case-sensitively eliminates false positives on common verbs.
_FORBIDDEN_KEYWORDS = ("BUY", "SELL", "HOLD")

# Phase 7.26/D3 — inline-citation marker regex. Matches:
#   [^1]        → single cite
#   [^1,^2]     → two adjacent cites in one marker
#   [^1, ^3,^4] → three (spaces tolerated)
# Captures the full body between the brackets; we then split on commas to
# enumerate individual ids. Ids must be positive integers; a fabricated
# "[^99]" with no pool entry triggers validator rejection.
_CITE_MARKER_RE = re.compile(r"\[\^(\d+(?:\s*,\s*\^?\d+)*)\]")

# Hard cap on source pool size. Enough for a 6-sentence thesis with 2-3
# cites per sentence. Past this the model tends to cite everything and
# nothing — brevity keeps the bibliography readable.
_MAX_POOL_SIZE = 10


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_final_narrative(
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None,
    sector: str | None = None,
    evidence_ledger: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Regenerate publishable narrative using the reconciled verdict.

    Returns a dict with:
      • thesis: str — 4–6 sentence investment thesis
      • explanation_short: str — ≤140 chars one-liner
      • why_now: str — ≤200 chars catalyst-timing statement
      • primary_risk: str — ≤160 chars top risk
      • variant_perception: str — ≥100 chars, references ≥2 scenarios
      • _narrative_model: str — model used
      • _narrative_ok: bool — True if LLM call + validation succeeded
      • _fallback_reason: str (present only on failure)

    On any failure (composer disabled, LLM error, JSON parse error,
    validation failure) returns `_narrative_ok=False` with a
    `_fallback_reason` string. The caller is responsible for applying
    the fallback (typically `verdict["thesis_canonical"]`).
    """
    if not NARRATIVE_COMPOSER_ENABLED:
        return _fallback("composer_disabled")

    # Defensive: pull current_price from the verdict itself when the
    # caller passes None. Some batch-path callers resolve `price` from
    # `prepare_symbol_inputs` which can return None for symbols missing
    # a recent quote. Missing current_price → composer validator can't
    # recognize prose references to spot price, triggers false-positive
    # fallback (CCJ/LEU class). Check verdict.price_snapshot.price,
    # verdict.price, verdict.current_price, and derive from
    # target_base / upside_pct as a last resort.
    if not (isinstance(current_price, (int, float)) and current_price > 0):
        current_price = _derive_current_price_from_verdict(verdict)

    # Build the structured input payload. All numbers here are the
    # FINAL reconciled ones — the whole point of this module.
    # Phase 7.26/D1 — build the source pool ONCE and pass to both the
    # payload builder (so the LLM sees it as a numbered list) and the
    # validator (so [^N] markers can be cross-checked against real ids).
    try:
        # Evidence Ledger v2: when the caller passes a rich ledger (excerpts +
        # datapoints + working links), use it as the citation pool directly so
        # every claim resolves to a rich source card. Otherwise build the
        # legacy structured pool from the verdict (backward-compatible).
        if evidence_ledger:
            source_pool = evidence_ledger
        else:
            source_pool = _build_source_pool(verdict, symbol)
        payload = _build_prompt_payload(
            verdict, symbol, current_price, sector, source_pool=source_pool,
        )
    except Exception as e:
        log.warning("narrative: payload build failed for %s: %s", symbol, e)
        return _fallback(f"payload_build_failed: {e}")

    # LLM call + validate, with one retry on validation failure (2026-06-02).
    # Pre-fix: a single off-anchor figure or a leaked commodity-spot price
    # ($/bbl, $/oz mistaken for per-share) dropped the whole prose to the
    # deterministic template — the EOG/TOST/LULU narrative-drift case. Now we
    # feed the specific validation error back and let the model self-correct
    # ONCE before falling back, so we keep LLM-rich prose on the common case.
    schema_hint = _SCHEMA_HINT
    narrative = None
    last_norm = None
    last_val_err = None
    retry_note = ""
    n_attempts = 0
    for _attempt in range(NARRATIVE_MAX_ATTEMPTS):
        n_attempts = _attempt + 1
        try:
            _user = payload + retry_note
            raw = _call_claude(
                system=_SYSTEM_PROMPT, user=_user,
                schema_hint=schema_hint, model=NARRATIVE_MODEL,
            )
        except LLMError as e:
            log.warning("narrative: LLM error for %s: %s", symbol, e)
            return _fallback(f"llm_error: {e}")
        except Exception as e:
            log.warning("narrative: unexpected LLM exception for %s: %s", symbol, e)
            return _fallback(f"llm_exception: {e}")

        # Normalize + validate.
        try:
            narrative = _normalize_narrative(raw, source_pool=source_pool)
            last_norm = narrative
            _validate_narrative(
                narrative,
                verdict,
                symbol,
                current_price=current_price,
                source_pool=source_pool,
            )
            break  # passed validation
        except NarrativeValidationError as e:
            last_val_err = e
            narrative = None
            if n_attempts < NARRATIVE_MAX_ATTEMPTS:
                log.info(
                    "narrative: validation failed for %s (attempt %d/%d), "
                    "retrying with correction: %s",
                    symbol, n_attempts, NARRATIVE_MAX_ATTEMPTS, e,
                )
                retry_note = (
                    "\n\n## CORRECTION REQUIRED — your previous draft was rejected\n"
                    f"Reason: {e}\n"
                    "Fix ONLY that issue and resubmit the SAME thesis otherwise. "
                    "Rules: every $ figure must match target_low/base/high/"
                    "expected_price/current_price within ±2%; every +/-N% must "
                    "match a reconciled upside/downside anchor within ±1pp; NEVER "
                    "cite a commodity spot price ($/bbl, $/oz, $/lb) as a per-share "
                    "value — attach the unit (e.g. '$70/bbl') or omit it."
                )
                continue
            log.warning(
                "narrative: validation failed for %s after %d attempts: %s",
                symbol, n_attempts, e,
            )
            _salvaged = _salvage_variant_dollars(
                last_norm, verdict, symbol, current_price, source_pool, e,
            )
            if _salvaged is not None:
                narrative = _salvaged
                last_val_err = None
                break
            return _fallback(f"validation_failed: {e}")
        except Exception as e:
            log.warning("narrative: normalize failed for %s: %s", symbol, e)
            return _fallback(f"normalize_failed: {e}")

    if narrative is None:
        return _fallback(f"validation_failed: {last_val_err}")

    narrative["_narrative_retries"] = n_attempts - 1
    narrative["_narrative_model"] = NARRATIVE_MODEL
    narrative["_narrative_ok"] = True
    log.info(
        "narrative: sym=%s source=llm_post_reconcile model=%s thesis_chars=%d",
        symbol, NARRATIVE_MODEL, len(narrative.get("thesis") or ""),
    )
    return narrative


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class NarrativeValidationError(ValueError):
    """Raised when the LLM-generated narrative fails consistency checks."""


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are a senior equity research analyst composing the final published narrative for a valuation report.

CRITICAL RULES:
1. All numbers, view, probabilities, and catalysts in the input are FINAL and AUTHORITATIVE. You must not contradict them or imply different valuations than those given.
2. NUMERIC CONSISTENCY — every quantitative anchor in your prose must trace back to a specific number in the inputs. This is non-negotiable.
   2a. Dollar figures ($NN): match target_low / target_base / target_high / expected_price / current_price within ±2%. Do NOT introduce dollar figures not in the input. Do NOT cite a "current price" other than the one given.
   2b. Percentages (+N% / -N%): every cited upside / downside / growth / margin / probability must match a specific input number within ±1 percentage point absolute. Allowed sources:
        - upside_base / upside_bull / downside_bear / upside_expected (computed from target_X vs current_price; given to you in the payload as "Upside vs current")
        - any per-method price in `### VALUATION BY METHOD`, and its stated "base vs current" percentage
        - scenario_probabilities.bull / base / bear (×100)
        - per_scenario_assumptions.{growth_cagr, terminal_growth, wacc, margin_y5, margin_expansion_bps} (×100 where applicable)
        - method weights (DCF / Forward P/E / peer / consensus_pt) when describing the modeling frame
       Do NOT compute upside against any price OTHER than the current_price given. If you cite "+54% upside" in why_now and "+64% upside" in thesis you have made an error — both must match the same upside_base value.
   2c. Multiples (Nx): every cited P/E / EV/EBITDA / PEG must match a value in valuation_metrics or per_scenario_method.{forward_pe, peer_multiples} within ±5% relative. DO NOT cite per-scenario multiples ("bear at 11x", "bull on 18x") unless that exact multiple is present in per_scenario_assumptions.{scen}.forward_pe.multiple or per_scenario_assumptions.{scen}.peer_multiples.ev_ebitda_multiple. If only the BASE multiple is given (typical), you may cite it once for the base case ONLY.
   2d. variant_perception SCOPE: this field is for "what consensus is missing" qualitatively — NOT a place for sub-scenario what-if calculations. Do NOT introduce intermediate prices ("fair value if multiple compresses to 12x is $266"), what-if dollar amounts, or alternate scenarios with new percentages. The numeric anchors allowed here are exactly the same set as in thesis (Rules 2a/2b/2c). Talk about consensus mispricing in qualitative terms (which catalysts are underweighted, which methodology gaps consensus has missed); leave the numbers to thesis. The composer validator now enforces dollar-anchor matching on variant_perception just like thesis — fabricated $-amounts will be rejected.
2e. COMMODITY SPOT PRICES ARE NOT PER-SHARE VALUES. For miners, energy, and commodity names, the underlying spot price ($/oz gold, $/bbl oil, $/lb copper) is an INPUT to the model, never a per-share anchor. NEVER write a bare "$NNNN" that is the spot price — if you must reference it, always attach the unit ("$2,800/oz gold"). A per-share target that is many times the current share price is an error.
3. The view (POSITIVE / NEUTRAL / NEGATIVE) is a valuation assessment, NOT a trade recommendation. Never use the words BUY, SELL, or HOLD.
3a. PLAIN ENGLISH ONLY — write for a smart non-technical investor. NEVER leak internal system vocabulary or naming conventions: do NOT write "Lead Analyst", "modeling_frame", "triad_source", "scenario_dcf", "blended_multi_method", "model_version", "evidence ledger", "checklist", or a raw ledger id like "E007". Refer to the analysis as "our analysis" / "we". Cite sources by their `[^N]` superscript only — never write the internal id text. When a SOURCES entry gives you a verbatim `excerpt` or a concrete `datapoint`, ground the relevant claim in that exact wording/number and cite it.
4. HEADLINE THE METHODS, NOT A BLEND. When a `### VALUATION BY METHOD` block is present, the thesis must open on what our own methods say and what separates them — e.g. "our DCF puts it at $379, roughly 24% below the $496 price, while a normal forward multiple on next year's earnings puts it at $486." A weighted average of these measured roughly three times the error of its own components and hid the disagreement, which is the part a reader cannot get anywhere else. Do NOT present a blended or probability-weighted figure as THE valuation. Where the methods disagree materially, say which assumption drives the gap. When no per-method block is present, fall back to citing target_base.
5. Style: crisp, declarative, sell-side analyst voice. No filler ("It's worth noting...", "I believe..."). No hedging adverbs unless the probabilities themselves warrant it.
6. Length discipline is strict — respect the per-field char/sentence limits.

CROSS-CHECK PASS (mandatory before submission):
After drafting all five fields, walk through every $ / % / Nx anchor in your prose and verify each one comes from a specific input field listed above. If an anchor doesn't trace, REPLACE it with the correct value or remove the claim. The same metric must be cited consistently across fields. Where you cite a method's valuation, name the method — an unattributed number reads as a single house view, and that is exactly what this report is not.

YOUR JOB:
Regenerate the entire narrative set from scratch using the reconciled inputs. The agent's original draft is provided as context only — if it contradicts the reconciled numbers (e.g., cites a blended target that no longer matches target_base), IGNORE it. Your output will replace it verbatim.

FIELDS TO PRODUCE:
• thesis: 4–6 sentences. Open with what our methods say and where they disagree (see Rule 4); cite at least one method's own base valuation and its % vs the current price. Name the primary catalyst per scenario. Close with the key risk. Do not lead with a single blended number.
• explanation_short: ≤140 characters. One-liner summary fit for a list view.
• why_now: ≤200 characters. What makes this assessment timely — the specific catalyst + time horizon.
• primary_risk: ≤160 characters. The single risk that would most damage the thesis if it played out.
• variant_perception: ≥100 characters. What YOU (Dawo) see that the Street consensus misses. Reference at least 2 scenarios by catalyst name.

Return ONLY the structured JSON result via the json_result tool."""


_SCHEMA_HINT = {
    "thesis": (
        "str: 4-6 sentence investment thesis; open with view + expected_price; "
        "cite target_base + upside vs current; name primary catalysts; close with "
        "key risk. No BUY/SELL/HOLD keywords. EVERY factual claim about the "
        "real world (company disclosures, competitive positioning, regulatory "
        "exposure, management track record, guidance, consensus) MUST carry a "
        "`[^N]` citation where N is a source id from the SOURCES block. Pure "
        "inference from the reconciled numbers (expected price, upside, "
        "probabilities) does not need a citation. You MAY cite multiple "
        "sources in one marker: `[^1,^3]`. You MAY NOT invent source "
        "numbers that aren't in the pool."
    ),
    "explanation_short": "str: <=140 characters, one-liner summary. NO citations here (too short to be useful).",
    "why_now": "str: <=200 characters, catalyst timing statement. Carry a [^N] citation when you reference a specific filing, call, or dated event.",
    "primary_risk": "str: <=160 characters, single highest-impact risk. Carry a [^N] citation to the risk-factor / filing source it comes from whenever the pool has one.",
    "variant_perception": (
        "str: >=100 characters, what the Street misses, references >=2 scenarios "
        "by catalyst name. EVERY claim about consensus blind-spots or competitive "
        "mispricing MUST carry a `[^N]` citation. For 'consensus assumes X but we "
        "see Y' claims, cite BOTH the consensus figure AND our differing datapoint. "
        "Label your interpretation explicitly — lead the inference with 'Our view:' "
        "(uncited opinion) AFTER you've cited the facts it rests on. Do NOT present "
        "a judgment like 'the Street is mispriced' as if it were a sourced fact."
    ),
    "citations": (
        "list[dict]: the SUBSET of the SOURCES block actually referenced in the "
        "thesis or variant_perception. Each entry: {id: int, kind: str}. "
        "id MUST be one of the source ids emitted by the SOURCES block. Only "
        "include entries that appear as `[^N]` markers above."
    ),
}


def _build_source_pool(verdict: dict[str, Any], symbol: str) -> list[dict[str, Any]]:
    """Phase 7.26/D1 — build a numbered citation pool from persisted
    verdict data. Each entry is {id, kind, label, source_line, source_url}.

    Priority order (most specific first, capped at _MAX_POOL_SIZE):
    1. bull_champion.items[] — filing-backed Item 7 MD&A bullets
    2. adversarial_challenge.items[] — filing-backed Item 1A bullets
    3. transcript_meta — exact earnings-call date
    4. sell_side_meta — analyst_count + fetched_at + provider
    5. segment_model — FY/FP from the filing segment table
    6. Per-scenario catalysts (LA-authored, no external URL)

    Every entry carries enough context for the composer to reference it
    specifically (e.g. "regulatory_risk" vs "filing_excerpt") and enough
    for the UI bibliography (Phase 7.26/D5) to render a clickable pill."""
    pool: list[dict[str, Any]] = []
    tool_derived = (
        verdict.get("_tool_derived")
        if isinstance(verdict.get("_tool_derived"), dict)
        else {}
    )

    def _get(key: str) -> Any:
        value = verdict.get(key)
        return value if value is not None else tool_derived.get(key)

    def _append(entry: dict[str, Any]) -> None:
        if len(pool) >= _MAX_POOL_SIZE:
            return
        entry["id"] = len(pool) + 1
        pool.append(entry)

    # 1 + 2: bull_champion + adversarial_challenge items. These already
    # carry source_line + source_url + category from `_items_from_risks` /
    # `_items_from_opportunities` (analyst_tools.py:73-157).
    for side_key, side_label, side_section in (
        ("bull_champion", "bull", "10-K Item 7 MD&A"),
        ("adversarial_challenge", "bear", "10-K Item 1A Risk Factors"),
    ):
        block = _get(side_key)
        if not isinstance(block, dict):
            continue
        items = block.get("items") or []
        if not isinstance(items, list):
            continue
        for item in items[:3]:  # top 3 per side → up to 6 filing pills
            if not isinstance(item, dict):
                continue
            category = item.get("category") or "filing_excerpt"
            title = item.get("title") or ""
            source_line = item.get("source_line") or side_section
            _append({
                "kind": f"filing_{side_label}",
                "label": str(category).replace("_", " ").title()
                    + (f" — {title[:60]}" if title else ""),
                "source_line": source_line,
                "source_url": item.get("source_url") or None,
            })

    # 3. Transcript — exact earnings-call date when persisted.
    tm = verdict.get("transcript_meta") or {}
    if isinstance(tm, dict):
        call_date = tm.get("call_date") or tm.get("event_date")
        quarter = tm.get("quarter_label")
        if call_date or quarter:
            call_short = str(call_date)[:10] if call_date else None
            label_bits = []
            if quarter:
                label_bits.append(f"{quarter} earnings call")
            elif call_short:
                label_bits.append(f"Earnings call {call_short}")
            _append({
                "kind": "earnings_call",
                "label": " · ".join(label_bits) if label_bits else "Earnings call",
                "source_line": (
                    f"{quarter or 'Earnings'} call transcript"
                    + (f", {call_short}" if call_short else "")
                ),
                "source_url": tm.get("url") or None,
            })

    # 4. Sell-side consensus meta.
    sm = verdict.get("sell_side_meta") or verdict.get("sell_side") or {}
    if isinstance(sm, dict):
        ac = sm.get("analyst_count")
        fa = sm.get("fetched_at") or sm.get("as_of")
        provider = sm.get("provider") or "FMP"
        if ac or fa:
            bits = []
            if isinstance(ac, (int, float)) and ac:
                bits.append(f"{int(ac)} analysts")
            if fa:
                bits.append(f"as of {str(fa)[:10]}")
            if provider:
                bits.append(str(provider))
            _append({
                "kind": "sell_side_consensus",
                "label": "Sell-side consensus · " + (" · ".join(bits[:2]) if bits else "Street"),
                "source_line": "Sell-side consensus " + (" · ".join(bits) if bits else ""),
                "source_url": None,
            })

    # 5. Segment data vintage.
    seg = verdict.get("segment_model") or {}
    if isinstance(seg, dict):
        fy = seg.get("fy") or seg.get("fiscal_year")
        fp = seg.get("fp") or seg.get("period")
        if fy:
            _append({
                "kind": "segment_filing",
                "label": f"Segments · {fp or 'FY'} {fy}",
                "source_line": f"Revenue segmentation from the {fp or 'FY'} {fy} 10-K",
                "source_url": None,
            })

    # 6. Per-scenario catalysts — LA-authored, non-external but citeable.
    # These let the composer ground claims like "the base case depends on
    # [^7]" where [^7] is the base-scenario catalyst.
    per_scen = verdict.get("per_scenario_assumptions") or {}
    if isinstance(per_scen, dict):
        for name in ("base", "bull", "bear"):
            bundle = per_scen.get(name)
            if not isinstance(bundle, dict):
                continue
            catalyst = bundle.get("catalyst")
            if not catalyst:
                continue
            # Phase 7.34/Bug 3c — strip internal jargon ("Lead Analyst") so
            # the public-facing source_line reads like a real evidence
            # citation. The kind enum is also remapped to a public label
            # by the frontend kindLabel() helper.
            _append({
                "kind": f"scenario_{name}",
                "label": f"{name.capitalize()} catalyst",
                "source_line": f"{name.capitalize()}-case scenario catalyst (internal valuation analysis): {str(catalyst)[:120]}",
                "source_url": None,
            })

    return pool


def _format_source_pool_block(pool: list[dict[str, Any]]) -> str:
    """Render the SOURCES block that goes into the composer prompt.

    For Evidence Ledger v2 entries (which carry `source_name` + `excerpt` /
    `datapoint` + `as_of`), render the verbatim excerpt or the concrete
    datapoint so the model can anchor each claim to a real source. Legacy
    pool entries (just source_line) render as before.
    """
    if not pool:
        return "(no structured sources attached to this verdict — cite sparingly)"
    lines: list[str] = []
    for src in pool:
        name = src.get("source_name") or src.get("source_line") or src.get("kind") or "Source"
        head = f"  [^{src['id']}] {name}"
        as_of = src.get("as_of")
        if as_of:
            head += f" (as of {as_of})"
        lines.append(head)
        excerpt = src.get("excerpt")
        dp = src.get("datapoint")
        if excerpt:
            lines.append(f'        excerpt: "{str(excerpt)[:300]}"')
        elif isinstance(dp, dict) and dp.get("label") is not None:
            val = dp.get("value")
            unit = dp.get("unit") or ""
            lines.append(f"        datapoint: {dp.get('label')} = {val}{unit}".rstrip())
        elif src.get("source_line") and src.get("source_line") != name:
            lines.append(f"        detail: {src['source_line']}")
        if src.get("source_url"):
            lines.append(f"        link: {src['source_url']}")
    return "\n".join(lines)


def _citable_figures(verdict: dict[str, Any], current_price: float | None) -> list[tuple[str, str]]:
    """Every figure the prose is allowed to cite, already formatted.

    The rules told the model WHERE its numbers could come from and left it to
    find and combine them across a long payload. It rounded instead: the four
    narratives that failed validation cited +20.0%, +25.0%, +46.0% and +28.0% —
    every one a round number, none within 1pp of anything computed. So stop
    describing the sources and hand over the values.
    """
    out: list[tuple[str, str]] = []
    cp = current_price if isinstance(current_price, (int, float)) and current_price > 0 else None

    def _pct(v):
        return None if cp is None or not isinstance(v, (int, float)) else (v - cp) / cp * 100.0

    if cp:
        out.append(("current price", f"${cp:.2f}"))
    for key, label in (("target_low", "bear case"), ("target_base", "base case"),
                       ("target_high", "bull case"), ("expected_price", "probability-weighted")):
        v = verdict.get(key)
        if isinstance(v, (int, float)) and v > 0:
            pc = _pct(v)
            out.append((label, f"${v:.2f}" + (f"  ({pc:+.1f}% vs current)" if pc is not None else "")))

    labels = {"dcf": "DCF", "forward_pe": "forward P/E", "peer": "peer multiples",
              "segment_sotp": "sum of the parts", "consensus_pt": "street target"}
    psmp = verdict.get("per_scenario_method_prices")
    if isinstance(psmp, dict):
        for fam, v in (psmp.get("base") or {}).items():
            if isinstance(v, (int, float)) and v > 0:
                pc = _pct(v)
                out.append((f"{labels.get(fam, fam)} base",
                            f"${v:.2f}" + (f"  ({pc:+.1f}% vs current)" if pc is not None else "")))

    # Scenario odds are deliberately NOT rendered as "46%". Every other figure
    # in this block is a price or a price return, so a bare percent here reads
    # as one: AMZN opened a thesis on "+46.0% upside" that was its own base
    # probability 0.46, and AAPL on "+28.0%" that was its bull probability.
    # "46 in 100" cannot be lifted into a return, which is the whole point.
    probs = verdict.get("scenario_probabilities") or {}
    for k in ("bull", "base", "bear"):
        v = probs.get(k)
        if isinstance(v, (int, float)):
            out.append((f"odds of {k} case", f"{v * 100:.0f} in 100 (NOT a percent return)"))
    return out


# Figures the FIRST LINE may lead with. The headline check is deliberately
# stricter than the general one: bull and bear are legal anywhere else, but a
# thesis that opens on the bull case reads as a recommendation. Splitting the
# list is the point — advertising every figure as citable without saying which
# may headline is what let the prose open on the wrong one.
_HEADLINE_ELIGIBLE = ("base case", "probability-weighted")


def _may_headline(label: str) -> bool:
    return label in _HEADLINE_ELIGIBLE or label.endswith(" base")


def _citable_block(verdict: dict[str, Any], current_price: float | None) -> str:
    rows = _citable_figures(verdict, current_price)
    if not rows:
        return ""
    head = [r for r in rows if _may_headline(r[0])]
    rest = [r for r in rows if not _may_headline(r[0])]
    width = max(len(r[0]) for r in rows)
    lines = ["", "### CITABLE FIGURES (the complete list — copy verbatim, do NOT round)"]
    if head:
        lines.append("  -- may open the thesis --")
        lines += [f"  {lab.ljust(width)} : {val}" for lab, val in head]
    if rest:
        lines.append("  -- citable later, but must NOT open the thesis --")
        lines += [f"  {lab.ljust(width)} : {val}" for lab, val in rest]
    lines.append("  Any $ or % not in this list is wrong by definition. Reproduce to one")
    lines.append("  decimal exactly as written — never round to a whole number or to the")
    lines.append("  nearest five. Opening on the bull case is rejected even though the")
    lines.append("  bull figure itself is legal later in the prose. Percentages describing")
    lines.append("  the BUSINESS (revenue growth, margins, market share) are not price")
    lines.append("  returns and are exempt. Scenario odds are counts out of 100, never a")
    lines.append("  return: writing an odds figure as \"+46% upside\" is the single most")
    lines.append("  common way this prose has gone wrong. A growth or margin rate is")
    lines.append("  likewise never a price return — say what it measures next to it.")
    return "\n".join(lines)


def _method_block(verdict: dict[str, Any], current_price: float | None) -> str:
    """Each method's own base valuation, for the narrative to cite by name.

    The payload used to carry only the blended targets and the
    probability-weighted expected price, so the only headline the model could
    write was the blend — and the blend measured roughly three times the error
    of its own components while hiding the disagreement. A narrative that can
    say "our DCF says $379 and the forward multiple says $486" needs those two
    numbers in front of it.
    """
    prices = verdict.get("per_scenario_method_prices")
    if not isinstance(prices, dict) or not prices:
        return ""
    labels = {
        "dcf": "Discounted cash flow (what it is worth today)",
        "forward_pe": "Forward P/E (price in a year on a normal multiple)",
        "peer": "Peer multiples (what comparable companies trade at)",
        "consensus_pt": "Street price target (comparison only — not ours)",
    }
    fams: list[str] = []
    for scen in ("bear", "base", "bull"):
        for f in (prices.get(scen) or {}):
            if f not in fams:
                fams.append(f)
    rows, bases = [], {}
    for f in fams:
        cells = []
        for scen in ("bear", "base", "bull"):
            v = (prices.get(scen) or {}).get(f)
            if isinstance(v, (int, float)):
                cells.append(f"{scen}=${float(v):.2f}")
                if scen == "base":
                    bases[f] = float(v)
        if not cells:
            continue
        line = f"  - {labels.get(f, f)}: " + ", ".join(cells)
        b = bases.get(f)
        if b is not None and isinstance(current_price, (int, float)) and current_price > 0:
            line += f"  (base vs current: {(b / current_price - 1.0) * 100:+.1f}%)"
        rows.append(line)
    if not rows:
        return ""
    out = ["", "### VALUATION BY METHOD (each on its own terms — deliberately NOT averaged)"]
    out += rows
    ours = {k: v for k, v in bases.items() if k != "consensus_pt"}
    if len(ours) >= 2:
        lo_f, lo = min(ours.items(), key=lambda kv: kv[1])
        hi_f, hi = max(ours.items(), key=lambda kv: kv[1])
        out.append(
            f"  DISAGREEMENT: {labels.get(lo_f, lo_f).split(' (')[0]} ${lo:.2f} vs "
            f"{labels.get(hi_f, hi_f).split(' (')[0]} ${hi:.2f} "
            f"({(hi / lo - 1.0) * 100:.1f}% apart). This gap is the live question "
            f"on this name — say what separates them."
        )
    return "\n".join(out)


def _build_prompt_payload(
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None,
    sector: str | None,
    source_pool: list[dict[str, Any]] | None = None,
) -> str:
    """Compose the user-message payload with every final reconciled field."""
    view = (verdict.get("view") or "NEUTRAL").upper()
    conviction = verdict.get("conviction_score") or verdict.get("conviction")
    target_low = verdict.get("target_low")
    target_base = verdict.get("target_base")
    target_high = verdict.get("target_high")
    expected_price = verdict.get("expected_price")
    probs = verdict.get("scenario_probabilities") or {}
    per_scen = verdict.get("per_scenario_assumptions") or {}
    per_scen_prices = verdict.get("per_scenario_blended_prices") or {}
    catalysts = verdict.get("catalysts") or []
    caveats = verdict.get("caveats") or []
    bull_cases = verdict.get("bull_cases") or []
    bear_cases = verdict.get("bear_cases") or []
    methodology = verdict.get("methodology_used") or []
    reverse_dcf = verdict.get("reverse_dcf") or {}
    sensitivity = verdict.get("sensitivity_analysis") or {}
    risk_reward = verdict.get("risk_reward_ratio")
    ttc_days = verdict.get("time_to_catalyst_days")
    agent_draft_thesis = verdict.get("thesis") or verdict.get("_thesis_finalize_draft") or ""
    method_block = _method_block(verdict, current_price)
    citable_block = _citable_block(verdict, current_price)

    # Upside / downside percentages against current price.
    def _pct(x):
        if not (isinstance(x, (int, float)) and isinstance(current_price, (int, float)) and current_price > 0):
            return None
        return (x - current_price) / current_price

    upside_base = _pct(target_base)
    upside_bull = _pct(target_high)
    downside_bear = _pct(target_low)
    upside_expected = _pct(expected_price)

    # Pretty per-scenario block.
    scen_lines: list[str] = []
    for name in ("bull", "base", "bear"):
        bundle = per_scen.get(name) if isinstance(per_scen, dict) else None
        price = per_scen_prices.get(name) if isinstance(per_scen_prices, dict) else None
        prob = probs.get(name) if isinstance(probs, dict) else None
        parts = [f"{name.upper()}:"]
        if price is not None:
            parts.append(f"price=${price:.2f}")
        if prob is not None:
            parts.append(f"probability={prob:.2f}")
        if isinstance(bundle, dict):
            cat = bundle.get("catalyst")
            if cat:
                parts.append(f"catalyst={cat!r}")
            growth = bundle.get("growth_cagr")
            if growth is not None:
                parts.append(f"growth_cagr={growth}")
            margin = bundle.get("margin_y5")
            if margin is not None:
                parts.append(f"margin_y5={margin}")
        scen_lines.append("  " + "  ".join(parts))
    scen_block = "\n".join(scen_lines) if scen_lines else "  (no per-scenario assumptions captured)"

    def _fmt_pct(p):
        if p is None:
            return "n/a"
        return f"{p*100:+.1f}%"

    def _fmt_dollar(x):
        if not isinstance(x, (int, float)):
            return "n/a"
        return f"${x:.2f}"

    catalysts_str = "; ".join(str(c) for c in catalysts[:6]) if catalysts else "(none provided)"
    caveats_str = "; ".join(str(c) for c in caveats[:6]) if caveats else "(none)"
    methodology_str = ", ".join(str(m) for m in methodology[:6]) if methodology else "(none)"
    rev_dcf_str = ""
    if isinstance(reverse_dcf, dict) and reverse_dcf.get("implied_growth") is not None:
        rev_dcf_str = (
            f"\nReverse DCF — market-implied growth: "
            f"{reverse_dcf.get('implied_growth')} "
            f"vs consensus {reverse_dcf.get('consensus_growth', 'n/a')}"
        )
    sens_str = ""
    if isinstance(sensitivity, dict) and sensitivity.get("top_sensitivity"):
        sens_str = (
            f"\nTop sensitivity: {sensitivity.get('top_sensitivity')} "
            f"(±{sensitivity.get('confidence_band_pct', 'n/a')}%)"
        )

    bull_str = "; ".join(str(b) for b in bull_cases[:4]) if bull_cases else "(none)"
    bear_str = "; ".join(str(b) for b in bear_cases[:4]) if bear_cases else "(none)"

    # Phase 7.26/D1 — numbered source pool for inline citations. Empty on
    # legacy rows where neither bull_champion items nor transcript_meta
    # are persisted; the prompt degrades to "cite sparingly" in that case.
    if source_pool is None:
        source_pool = _build_source_pool(verdict, symbol)
    sources_block = _format_source_pool_block(source_pool)

    payload = f"""## {symbol} — Final reconciled verdict
Sector: {sector or 'n/a'}
Current price: {_fmt_dollar(current_price)}

### RECONCILED NUMBERS (authoritative — do not contradict)
View: {view}
Conviction: {conviction}
Expected price (probability-weighted): {_fmt_dollar(expected_price)} ({_fmt_pct(upside_expected)} vs current)
Target base:  {_fmt_dollar(target_base)} ({_fmt_pct(upside_base)})
Target bull:  {_fmt_dollar(target_high)} ({_fmt_pct(upside_bull)})
Target bear:  {_fmt_dollar(target_low)} ({_fmt_pct(downside_bear)})
Risk/reward: {risk_reward}
Time to next catalyst: {ttc_days} days

### SCENARIOS (blended prices + probabilities + catalysts)
{scen_block}

### CATALYSTS
{catalysts_str}

### BULL CASES
{bull_str}

### BEAR CASES
{bear_str}

### CAVEATS (methodology-level risks to the verdict itself)
{caveats_str}

### METHODOLOGY
{methodology_str}
{rev_dcf_str}{sens_str}
{method_block}
{citable_block}

### AGENT'S ORIGINAL DRAFT (reference only — may contradict reconciled numbers; IGNORE if it does)
{agent_draft_thesis[:1200]}

### SOURCES (cite with [^N] inline; N must match an id below)
{sources_block}

### YOUR TASK
Compose the FINAL narrative set (thesis, explanation_short, why_now, primary_risk, variant_perception, citations) grounded in the RECONCILED NUMBERS section above.

Rules:
1. NUMERIC CONSISTENCY (system-prompt Rule 2 — repeated for emphasis):
   - Every $ figure must match target_low / base / high / expected_price / current_price, or a price in `### VALUATION BY METHOD`, within ±2%.
   - Every +N% / -N% must match upside_expected ({_fmt_pct(upside_expected)}), upside_base ({_fmt_pct(upside_base)}), upside_bull ({_fmt_pct(upside_bull)}), or downside_bear ({_fmt_pct(downside_bear)}), or a "base vs current" figure in `### VALUATION BY METHOD`, within ±1pp absolute. ANY OTHER UPSIDE % is wrong by definition. If two prose fields cite the SAME method's upside, they MUST cite the same number.
   - Every Nx multiple must match a value in valuation_metrics (when given) or in per_scenario forward_pe.multiple / peer.ev_ebitda.
2. Never mention BUY/SELL/HOLD.
3. Respect the per-field length limits in the schema.
4. **Every factual claim about the real world** (filings, competitive positioning, regulatory exposure, management track record, guidance direction, consensus) in the `thesis` and `variant_perception` fields MUST carry a `[^N]` citation marker where N is a source id from the SOURCES block above. Pure inference from the reconciled numbers (expected price, upside percentages, probabilities) does NOT need a citation.
   - FACT vs OPINION: cite the FACTS; then state your interpretation with an explicit "Our view:" lead-in and leave THAT uncited. Never dress a judgment ("the Street is mispriced", "consensus underweights X") as a sourced fact.
   - BOTH SIDES: for any "consensus assumes X but we see Y" claim, cite the consensus figure (its source) AND our differing datapoint (its source) — the reader must be able to check both.
   - primary_risk: carry a `[^N]` to the risk-factor/filing source whenever the SOURCES block has one.
5. You MAY cite multiple sources in one marker: `[^1,^3]`.
6. You MAY NOT invent source numbers that aren't in the SOURCES block. A fabricated `[^99]` when the pool has ids 1-5 triggers validation rejection.

Final cross-check — before returning, mentally walk every $ / % / Nx in your draft and verify each one matches one of the numbers above. If you cited "+54%" and the only valid upside is +64%, fix it. If you wrote "$171.45 current" and the current price input is $182.81, fix it.
7. Return a `citations` array listing exactly the ids you cited, with their `kind`. The validator cross-checks this against your `[^N]` markers and the pool.
"""
    return payload


# ---------------------------------------------------------------------------
# Output normalization + validation
# ---------------------------------------------------------------------------


def _normalize_narrative(
    raw: dict[str, Any],
    source_pool: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Coerce LLM output to str fields + strip whitespace.

    Phase 7.26/D4 — also pass through a normalized `citations` list: each
    entry is {id, kind, label, source_line, source_url}. The LLM returns
    just {id, kind}; we enrich with the label + source_line + source_url
    by looking up the pool so the frontend bibliography has everything
    it needs to render a clickable pill without a second backend hop."""
    out = {}
    for key in ("thesis", "explanation_short", "why_now", "primary_risk", "variant_perception"):
        val = raw.get(key) or ""
        if not isinstance(val, str):
            val = str(val)
        out[key] = val.strip()

    # Enrich citations with pool metadata the LLM doesn't need to repeat.
    citations_raw = raw.get("citations") if isinstance(raw.get("citations"), list) else []
    pool_by_id: dict[int, dict[str, Any]] = {}
    if source_pool:
        for src in source_pool:
            if isinstance(src, dict) and isinstance(src.get("id"), int):
                pool_by_id[src["id"]] = src
    enriched: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    def _enrich_one(cid: int, src: dict[str, Any], fallback_kind: str | None = None) -> dict[str, Any]:
        # Carry the rich Evidence Ledger v2 fields through to the frontend
        # (excerpt / datapoint / source_name / as_of / provenance_class /
        # trust_tier / source_type) so each citation resolves to a full
        # source card. Legacy pool entries simply lack these keys → None.
        return {
            "id": cid,
            "kind": src.get("kind") or fallback_kind or "source",
            "label": src.get("label"),
            "source_line": src.get("source_line"),
            "source_url": src.get("source_url"),
            "source_name": src.get("source_name"),
            "source_type": src.get("source_type"),
            "provenance_class": src.get("provenance_class"),
            "as_of": src.get("as_of"),
            "excerpt": src.get("excerpt"),
            "datapoint": src.get("datapoint"),
            "trust_tier": src.get("trust_tier"),
        }

    # First: the LLM's declared citations[] (preferred — it's explicit intent).
    for c in citations_raw:
        if not isinstance(c, dict):
            continue
        try:
            cid = int(c.get("id"))
        except (TypeError, ValueError):
            continue
        if cid in seen_ids:
            continue
        src = pool_by_id.get(cid)
        if not src:
            # LLM cited an id that wasn't in the pool — skip silently; the
            # validator below will catch any [^N] marker referencing it.
            continue
        seen_ids.add(cid)
        enriched.append(_enrich_one(cid, src, c.get("kind")))
    # Second: backfill any [^N] inline markers the LLM used but forgot to
    # include in the declared citations[]. Lenient — the validator logs
    # but doesn't reject on this drift. Ensures the frontend bibliography
    # always carries an entry for every visible superscript.
    inline_ids: list[int] = []
    for field in ("thesis", "variant_perception", "why_now", "primary_risk"):
        inline_ids.extend(_extract_citation_ids(out.get(field, "")))
    for cid in inline_ids:
        if cid in seen_ids:
            continue
        src = pool_by_id.get(cid)
        if not src:
            continue
        seen_ids.add(cid)
        enriched.append(_enrich_one(cid, src))
    enriched.sort(key=lambda e: e.get("id") or 0)
    out["citations"] = enriched
    return out


# Number-like pattern: captures $12, $12.34, $1,234, $1.2K, $5M, etc.
# Accepts optional thousand-separators and decimals; strips trailing
# suffix letters so we can coerce to float.
# `$NN` — per-share dollar figures only. Negative lookaheads exclude:
#   - aggregate suffixes ("$25B", "$1.2 billion", "$300M", "$56.25-57.75B")
#   - commodity per-unit prices ("$70/bbl", "$85/oz", "$1500/oz", "$5/MWh")
#   - consumer/ASP unit references ("$600 phone", "$200 MSRP")
# Bug observed (2026-05-07): UBER thesis "$56.25-57.75B booking guidance"
# was extracted as $56.25 and flagged inconsistent vs target_high=$108.93.
# Same anchor-extraction blind spot that the numeric_consistency eval has;
# both validators now mirror the same exclusion set.
_DOLLAR_PATTERN = re.compile(
    r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
    # Block backtracking into a partial number — `$4.5 billion` must not
    # match as `$4` once `$4.5` is rejected by the suffix lookahead, and
    # `$1,500/oz` must not match as `$1` once `$1,500` is rejected by the
    # commodity-unit lookahead. Reject any continuation that looks like
    # part of the same number (decimal point + digit, or comma + digit).
    r"(?![.,]?\d)"
    r"(?!\s*(?:B|M|m|k|K|bn|billion|million|trillion|thousand|"
    r"[Bb]illion|[Mm]illion))"
    r"(?!\s*[-–—]\s*\d+(?:\.\d+)?\s*"
    r"(?:B|M|m|k|K|bn|billion|million|trillion|thousand))"
    r"(?!\s*/\s*(?:bbl|oz|MWh|kg|ton|sqft|share|sh|kWh|barrel|gallon))"
)


def _extract_dollar_figures(text: str) -> list[float]:
    """Extract all per-share `$N` figures from prose; return list of floats.

    Excludes aggregate ($N B/M), range-aggregate ($N-N B), commodity
    per-unit ($N/bbl), and consumer-price contexts so the composer's
    anchor validator doesn't flag legitimate citations of revenue,
    booking guidance, oil prices, or product MSRPs as inconsistent
    with per-share targets.
    """
    figs: list[float] = []
    for m in _DOLLAR_PATTERN.finditer(text or ""):
        num_s = m.group(1).replace(",", "")
        try:
            figs.append(float(num_s))
        except ValueError:
            continue
    return figs


# Phase CC W2 fix (c) — UPSIDE-CONTEXT-ONLY percent extractor.
#
# We deliberately don't try to validate every prose %: legitimate prose
# cites FCF yields, ROE/ROIC, margins, dividend yields, growth rates,
# concentration ratios — none of which need to match the scenario-upside
# refs. Enumerating valid sources is brittle.
#
# Instead we extract ONLY percentages that read as upside / downside /
# return claims based on surrounding context. These are the ones the
# composer can actually drift on (NVDA's "+54% / +64%" pattern). Other
# % mentions (FCF yield, ROE, etc.) pass through unchecked.
#
# Pattern: percent immediately followed by upside-language OR preceded
# by "implies"/"to"/"of"-style upside framing. Cap at 60 chars context
# window — any further out and the binding is too loose to enforce.
# Business metrics that legitimately follow the same verbs as a return claim.
# "guidance implying 15% revenue growth" is a fact about the company, not a
# price target, and validating it against price anchors rejected four
# consecutive narratives on figures that were never wrong.
_BUSINESS_PCT_SUFFIX = (
    r"(?!\s*(?:"
    r"revenue|sales|growth|cagr|margin(?:s)?|yield|roe|roic|roa|"
    r"share|attach|churn|conversion|penetration|utilis|utiliz|"
    r"of\s+(?:revenue|sales|total|the\s+market|group)|"
    r"tax|payout|capex|opex|fcf|ebitda|ebit|eps\s+growth"
    r")\b)"
)

_UPSIDE_PCT_PATTERN = re.compile(
    r"(?:"
    r"(?:imply(?:ing|ies)?|implies|implying|reach(?:ing|es)?|"
    r"to\s+the\s+(?:bull|bear|base)|"
    r"(?:bull|bear|base)\s+case\s+(?:of|at|to)?|"
    r"return(?:ing)?\s+(?:of)?|"
    # `\b` alone never held at the position before a leading "-": between a
    # space and a minus there is no word boundary, so the match started at the
    # digit and the sign was dropped. "implying -8.9% to target" came back as
    # +8.9, turning a correctly stated downside into an upside of the same
    # size. Allow the boundary OR the position immediately before a sign.
    r"to\s+target)\s*[^.;%]{0,40}?(?:\b|(?=[+\u2212-]\d))"
    r"([+−-]?\d+(?:\.\d+)?)\s*%" + _BUSINESS_PCT_SUFFIX +
    r"|"
    r"([+−-]?\d+(?:\.\d+)?)\s*%\s+"
    r"(?:upside|downside|return|gain|loss|delta|premium|discount)\b"
    r")",
    re.IGNORECASE,
)


def _extract_upside_percent_figures(text: str) -> list[float]:
    """Extract percentages that read as upside/downside/return claims.

    Skips contextually-bound percentages like FCF yield, ROE, margin —
    those are valid data citations and may not match scenario-upside
    refs. Returns floats: "+54%" → 54.0, "-22% downside" → -22.0.
    """
    if not text:
        return []
    figs: list[float] = []
    for m in _UPSIDE_PCT_PATTERN.finditer(text):
        s = m.group(1) or m.group(2)
        if s is None:
            continue
        s = s.replace("−", "-")
        try:
            figs.append(float(s))
        except ValueError:
            continue
    return figs


def _extract_citation_ids(text: str) -> list[int]:
    """Phase 7.26/D3 — pull every `[^N]` id out of a prose string.
    Returns an ordered list including duplicates (so a claim citing
    [^1] twice reports both occurrences)."""
    ids: list[int] = []
    for m in _CITE_MARKER_RE.finditer(text or ""):
        body = m.group(1)
        for part in body.split(","):
            part = part.strip().lstrip("^").strip()
            if not part:
                continue
            try:
                ids.append(int(part))
            except ValueError:
                continue
    return ids


def _thesis_first_line(thesis: str | None) -> str:
    """Return the first non-empty line of the thesis.

    Mirrors `analyst._summary_from_thesis()` exactly — that function surfaces
    this same line verbatim as the card summary, so the headline upside it
    states is one of the three numbers the user sees (alongside the computed
    `expected` upside and `target_base`). Validating it against the same
    `expected` anchor the card displays keeps all three consistent.
    """
    if not thesis:
        return ""
    for ln in thesis.strip().splitlines():
        s = ln.strip().lstrip("-").strip()
        if s:
            return s
    return ""


# Phase II1 (2026-06-02) — headline parenthetical-upside extractor.
# The canonical template and most LLM theses state the headline upside as a
# SIGNED parenthetical right after the headline price: "$72 (+14%)" /
# "$95.40 (+37.7% vs $69.30)". The general `_extract_upside_percent_figures`
# extractor only fires on explicit upside-LANGUAGE ("implies", "+N% upside")
# and would miss this terse form. The leading sign is REQUIRED so we never
# pick up an unsigned margin/growth figure ("(30% margin)") as an upside.
_PAREN_UPSIDE_RE = re.compile(
    r"\$\s?\d{1,3}(?:,\d{3})*(?:\.\d+)?\s*\(\s*([+−\-]\d+(?:\.\d+)?)\s*%"
)


def _extract_parenthetical_upside(text: str) -> list[float]:
    """Capture the signed upside in a "$NN (+Y%)" headline construct.

    Returns floats: "$72 (+14%)" → 14.0, "$60 (-8%)" → -8.0. Only signed
    parentheticals are matched, so unsigned figures (margins, growth rates,
    yields written as "(30%)") are deliberately ignored.
    """
    if not text:
        return []
    out: list[float] = []
    for m in _PAREN_UPSIDE_RE.finditer(text):
        s = (m.group(1) or "").replace("−", "-")
        try:
            out.append(float(s))
        except ValueError:
            continue
    return out


def _salvage_variant_dollars(
    narrative: dict[str, Any] | None,
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None,
    source_pool: list[dict[str, Any]] | None,
    err: Exception,
) -> dict[str, Any] | None:
    """Last-resort salvage for the dominant composer failure mode: a
    variant_perception that cites an off-anchor $-figure. Rule 2d says variant
    should be QUALITATIVE, so rather than drop the whole rich narrative to the
    deterministic canonical template (which loses primary_risk / why_now and
    blanks the Opportunities "Watch out for" tile), strip the $-figures from
    variant and re-validate ONCE. Returns the salvaged narrative (rich thesis +
    real primary_risk/why_now kept) or None to fall back. Only triggers on
    variant_perception failures — thesis / per-share spot-leak failures still
    fall back to the template (their tile is covered by the read-path bear
    scenario)."""
    import re as _re
    if not isinstance(narrative, dict) or "variant_perception" not in str(err):
        return None
    v = narrative.get("variant_perception") or ""
    v2 = _re.sub(r"\$\s?\d[\d,]*(?:\.\d+)?", "", v)
    v2 = _re.sub(r"\s{2,}", " ", v2).replace(" ,", ",").replace(" .", ".").strip()
    if len(v2) < 100:  # would fail the min-length check → no clean salvage
        return None
    cand = dict(narrative)
    cand["variant_perception"] = v2
    try:
        _validate_narrative(cand, verdict, symbol, current_price=current_price, source_pool=source_pool)
    except NarrativeValidationError:
        return None
    cand["_narrative_salvaged"] = "variant_dollars_stripped"
    log.info("narrative: salvaged %s by stripping off-anchor $-figures from variant", symbol)
    return cand


def _validate_narrative(
    narrative: dict[str, Any],
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None = None,
    source_pool: list[dict[str, Any]] | None = None,
) -> None:
    """Raise NarrativeValidationError if prose contradicts reconciled numbers."""
    thesis = narrative.get("thesis") or ""
    explanation = narrative.get("explanation_short") or ""
    why_now = narrative.get("why_now") or ""
    primary_risk = narrative.get("primary_risk") or ""
    variant = narrative.get("variant_perception") or ""

    # Required non-empty.
    if len(thesis) < 80:
        raise NarrativeValidationError(f"thesis too short: {len(thesis)} chars")
    if len(variant) < 80:
        raise NarrativeValidationError(f"variant_perception too short: {len(variant)} chars")

    # Length caps (soft-enforced).
    if len(explanation) > 200:  # was 140, allow small slack
        raise NarrativeValidationError(
            f"explanation_short exceeds 200 chars ({len(explanation)})"
        )
    if len(why_now) > 260:
        raise NarrativeValidationError(f"why_now exceeds 260 chars ({len(why_now)})")
    if len(primary_risk) > 220:
        raise NarrativeValidationError(
            f"primary_risk exceeds 220 chars ({len(primary_risk)})"
        )

    # Forbidden trade-recommendation keywords — UPPERCASE only (case-sensitive
    # whole-word). Natural prose uses "holds margin", "buy side", etc.;
    # real trade recommendations are styled as uppercase tags ("BUY
    # rating", "HOLD position"). Case-sensitive matching eliminates the
    # false-positive class without losing enforcement.
    combined = " ".join([thesis, explanation, why_now])
    for kw in _FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{kw}\b", combined):
            # Exception: "SELL-SIDE" (all-caps jargon). Strip and re-check.
            if kw == "SELL" and re.search(r"\bSELL-SIDE\b", combined):
                cleaned = re.sub(r"\bSELL-SIDE\b", "", combined)
                if re.search(r"\bSELL\b", cleaned):
                    raise NarrativeValidationError(
                        f"forbidden keyword {kw!r} in narrative"
                    )
                continue
            raise NarrativeValidationError(f"forbidden keyword {kw!r} in narrative")

    # Internal-jargon ban — no naming-convention leakage in any user-facing
    # field. The reader must never see "modeling_frame", "lead_analyst", a raw
    # "E007" ledger id, etc. Reject + fall back to the canonical template, which
    # is written in plain English by construction.
    try:
        from .friendly_labels import contains_jargon
        for fname, ftext in (
            ("thesis", thesis),
            ("variant_perception", variant),
            ("why_now", why_now),
            ("primary_risk", primary_risk),
            ("explanation_short", explanation),
        ):
            hits = contains_jargon(ftext)
            if hits:
                raise NarrativeValidationError(
                    f"{fname} leaks internal jargon {hits} — rewrite in plain English"
                )
    except NarrativeValidationError:
        raise
    except Exception:
        pass

    # Dollar-figure consistency — enforced on `thesis` ONLY.
    #
    # Rationale: the PYPL-class drift bug specifically manifests in the
    # core thesis narrative ("$72 intrinsic / $104 blended / 79-158% upside"
    # on a row where target_base is actually $49.33). The `variant_perception`
    # field is designed to cite consensus numbers, peer multiples, and
    # historical comparables — legitimate references that differ from the
    # reconciled target triad. The short `why_now` / `primary_risk` /
    # `explanation_short` fields rarely carry dollar figures worth
    # validating and constraining them risks rejecting good prose.
    #
    # Anchors: target_low/base/high + expected_price + current_price +
    # sell-side PT mean/high/low (if present in the verdict/checklist).
    # Tolerance: ±10% (DOLLAR_DRIFT_TOLERANCE).
    #
    # Every dollar figure in the thesis that doesn't match any anchor
    # triggers rejection + fallback to canonical template.
    # Phase HH1 — commodity-spot leak guard (runs BEFORE the anchor block so
    # it catches names with no per-share anchors). Any bare $-figure that is
    # >IMPLAUSIBLE_SPOT_MULT× the current price cannot be a per-share target
    # — it is almost certainly a commodity spot price ($/oz, $/bbl) the agent
    # mistook for a per-share value. Reject so the caller falls back to the
    # deterministic templated narrative. Per-share ratios (EPS/dividend) are
    # tiny, never large multiples of price, so they are unaffected.
    if (
        NARRATIVE_SPOT_GUARD_ENABLED
        and isinstance(current_price, (int, float))
        and current_price > 0
    ):
        spot_ceiling = current_price * IMPLAUSIBLE_SPOT_MULT
        for fname, ftext in (
            ("thesis", thesis),
            ("variant_perception", variant),
            ("why_now", why_now),
            ("primary_risk", primary_risk),
            ("explanation_short", explanation),
        ):
            for f in _extract_dollar_figures(ftext):
                if f > spot_ceiling:
                    raise NarrativeValidationError(
                        f"{fname} cites ${f:.2f} which is {f / current_price:.0f}× the "
                        f"current price ${current_price:.2f} — implausible as a per-share "
                        f"value (likely a commodity spot price); ceiling "
                        f"${spot_ceiling:.2f}"
                    )

    anchors: list[float] = []
    for k in ("target_low", "target_base", "target_high", "expected_price"):
        v = verdict.get(k)
        if isinstance(v, (int, float)) and v > 0:
            anchors.append(float(v))
    if isinstance(current_price, (int, float)) and current_price > 0:
        anchors.append(float(current_price))

    # Each method's own price. The thesis is now asked to name a method and
    # quote its valuation, so those figures have to be citeable — the blended
    # targets alone were the whole anchor set, which is the shape being retired.
    psmp_anchor = verdict.get("per_scenario_method_prices")
    if isinstance(psmp_anchor, dict):
        for _row in psmp_anchor.values():
            if isinstance(_row, dict):
                for _price in _row.values():
                    if isinstance(_price, (int, float)) and _price > 0:
                        anchors.append(float(_price))

    # Per-scenario blended prices (may duplicate target_low/base/high; cheap).
    psbp = verdict.get("per_scenario_blended_prices") or {}
    if isinstance(psbp, dict):
        for v in psbp.values():
            if isinstance(v, (int, float)) and v > 0:
                anchors.append(float(v))

    # Sell-side consensus targets — legitimately citeable in the thesis /
    # variant_perception (e.g., "our $49 target vs street low of $36"). These
    # live on the verdict directly or in a checklist/consensus payload.
    # NOTE: the LA persists the MEAN under the key `sell_side_pt` (not
    # `sell_side_pt_mean`), so we accept BOTH — the prior omission rejected
    # legitimate Street-PT citations (the ENOV $36 = PT-low drift case).
    _pt_keys = ("sell_side_pt_mean", "sell_side_pt", "sell_side_pt_high", "sell_side_pt_low")
    for k in _pt_keys:
        v = verdict.get(k)
        if isinstance(v, (int, float)) and v > 0:
            anchors.append(float(v))
    cons = verdict.get("consensus") or {}
    if isinstance(cons, dict):
        for k in _pt_keys:
            v = cons.get(k)
            if isinstance(v, (int, float)) and v > 0:
                anchors.append(float(v))

    if not anchors:
        return

    # Phase GG1 — dollar-anchor validation. Originally only `thesis` was
    # validated; Phase GG1 added `variant_perception`; Phase GG2 (this
    # change) adds `why_now`. Why include why_now: agents legitimately
    # cite per-share ratios (EPS, FCF/share, dividend, book value) here,
    # but they ALSO cite target prices ("sell-side targets $584") that
    # should match anchors. The per-share-ratio carve-out below
    # (RATIO_CEILING) lets ratios pass freely while catching target-range
    # citations. Observed MSFT case (2026-05-07): why_now cited "$584
    # sell-side targets" while stored consensus mean was $551.75. The
    # exemption was too broad.
    #
    # primary_risk / explanation_short stay exempt — those fields are
    # short-form prose and rarely carry per-share figures at all.
    min_anchor = min(anchors) if anchors else 0.0
    per_share_floor = max(1.0, min_anchor * 0.5)
    # Per-share-ratio carve-out: figures < 10% of min anchor are likely
    # EPS / FCF/share / dividend / book value. Floor at $20 absolute so
    # we don't accidentally validate $5 EPS on a $400 stock.
    ratio_ceiling = max(20.0, min_anchor * 0.10) if min_anchor > 0 else 20.0
    for fname, ftext in (
        ("thesis", thesis),
        ("variant_perception", variant),
        ("why_now", why_now),
    ):
        figs = _extract_dollar_figures(ftext)
        # For thesis/variant: tight floor (X/2) — these MUST cite target prices.
        # For why_now: looser floor (ratio_ceiling) — exempt small per-share
        # ratios so EPS/dividend/FCF citations pass freely.
        floor = ratio_ceiling if fname == "why_now" else per_share_floor
        figs = [f for f in figs if floor <= f <= 10000.0]
        for f in figs:
            if not _within_tolerance(f, anchors, DOLLAR_DRIFT_TOLERANCE):
                raise NarrativeValidationError(
                    f"{fname} cites ${f:.2f} which is not within ±{DOLLAR_DRIFT_TOLERANCE*100:.0f}% "
                    f"of any reconciled anchor {anchors}"
                )

    # Phase CC W2 fix (c) — percent consistency. Cross-check every prose
    # +/-N% against the upside/downside numbers and scenario probabilities
    # the composer was given. Apply to thesis + why_now + variant_perception
    # + primary_risk so that drift like "+54%" in why_now while thesis says
    # "+64%" gets caught at compose time and the composer can self-correct
    # (or fall back to canonical_template).
    pct_anchors: list[float] = []
    if isinstance(current_price, (int, float)) and current_price > 0:
        for k in ("target_low", "target_base", "target_high", "expected_price"):
            tgt = verdict.get(k)
            if isinstance(tgt, (int, float)) and tgt > 0:
                pct_anchors.append((tgt - current_price) / current_price * 100.0)
    # Persisted upside_pct (computed elsewhere, may be against the same
    # current_price the composer used). Best-effort tolerant.
    up = verdict.get("upside_pct")
    if isinstance(up, (int, float)):
        pct_anchors.append(float(up) * 100.0)
    # Scenario probabilities × 100.
    probs_v = verdict.get("scenario_probabilities") or {}
    if isinstance(probs_v, dict):
        for k in ("bear", "base", "bull"):
            v = probs_v.get(k)
            if isinstance(v, (int, float)):
                pct_anchors.append(float(v) * 100.0)
    # Per-scenario assumptions: growth_cagr, margin_y5, terminal_growth, wacc.
    psa = verdict.get("per_scenario_assumptions") or {}
    if isinstance(psa, dict):
        for scen, blob in psa.items():
            if not isinstance(blob, dict):
                continue
            for k in ("growth_cagr", "terminal_growth", "wacc", "margin_y5"):
                v = blob.get(k)
                if isinstance(v, (int, float)):
                    pct_anchors.append(float(v) * 100.0)
    # Each method's own valuation vs the current price. The narrative is now
    # asked to headline the methods rather than a blend, so these have to be
    # anchors — otherwise the prose is instructed to cite a number the
    # validator then rejects, which is what sent AAPL, AMZN and TSM to the
    # canonical template.
    psmp = verdict.get("per_scenario_method_prices")
    if isinstance(psmp, dict) and isinstance(current_price, (int, float)) and current_price > 0:
        for _scen, _row in psmp.items():
            if not isinstance(_row, dict):
                continue
            for _fam, _price in _row.items():
                if isinstance(_price, (int, float)) and _price > 0:
                    pct_anchors.append((_price / current_price - 1.0) * 100.0)

    # Risk reward / downside / probability_bull.
    for k in ("risk_reward_ratio_pct", "downside_pct"):
        v = verdict.get(k)
        if isinstance(v, (int, float)):
            pct_anchors.append(float(v))
    pb = verdict.get("probability_bull")
    if isinstance(pb, (int, float)):
        pct_anchors.append(float(pb) * 100.0)

    # F3 — sign-paired anchors. Reconciled rows often expose both a bull
    # upside (+10.9%) and a bear downside (-10.9%) but the validator only
    # sees whichever sign happens to be in the persisted columns. Prose
    # legitimately cites the same magnitude with the opposite sign ("10.9%
    # downside" framed as the bear case). Pair every anchor with its negation
    # so the validator accepts the legitimate sign-flipped framing without
    # widening the magnitude tolerance — drift detection is unchanged.
    if pct_anchors:
        pct_anchors = pct_anchors + [-a for a in pct_anchors if a != 0]

    if pct_anchors:
        # Restrict checks to UPSIDE-context percentages (see
        # _extract_upside_percent_figures). FCF yields, ROE, margins,
        # growth rates, etc. pass through unchecked.
        for fname, ftext in (
            ("thesis", thesis),
            ("why_now", why_now),
            ("variant_perception", variant),
            ("primary_risk", primary_risk),
        ):
            for pct in _extract_upside_percent_figures(ftext):
                if abs(pct) < 0.5:
                    continue
                # Match if within 1pp absolute OR 2% relative — matches
                # eval_numeric_consistency tolerance (Phase G4b fix).
                ok = False
                for a in pct_anchors:
                    if abs(pct - a) <= 1.0:
                        ok = True
                        break
                    if a != 0 and abs(pct - a) / abs(a) <= 0.02:
                        ok = True
                        break
                if not ok:
                    raise NarrativeValidationError(
                        f"{fname} cites upside/return {pct:+.1f}% which "
                        f"is not within 1pp of any reconciled percent "
                        f"anchor {[round(a, 1) for a in pct_anchors]}"
                    )

    # Phase II1 (2026-06-02) — THESIS FIRST-LINE headline-upside anchor.
    #
    # Follow-up to the CHTR chat-review P0 fix (commit 973337c1). The
    # displayed/refreshed card upside now anchors on the probability-weighted
    # `expected_price` (see analyst._la_target_range_from_verdict: headline =
    # expected when present, else target_base). But the thesis FIRST LINE is
    # authored in prose by the LLM and surfaced verbatim by
    # analyst._summary_from_thesis() as the card summary. The general percent
    # check above accepts a match against ANY reconciled anchor — including
    # target_low/base/high upside — so a first line that leads with the
    # target_base upside (prod case: BSX prose "~+14%") passes validation
    # while the card header shows the expected upside (+37.7%). The three
    # numbers (#1 prose first line, #2 expected, #3 target_base) diverge.
    #
    # This narrower check enforces that the FIRST LINE's headline upside
    # agrees with the SAME number the card anchors on — `expected` when
    # present, else `target_base`. It does NOT constrain upside figures
    # elsewhere in the thesis (bull/bear framing stays free, validated by the
    # general block above). Only fires when the first line actually states a
    # signed upside ("$72 (+14%)") or an upside-language figure ("implies
    # +14%"); a qualitative opener is left to the system-prompt requirement,
    # not hard-rejected (avoids false positives).
    if isinstance(current_price, (int, float)) and current_price > 0:
        # Each method's own base valuation is a legitimate headline. The rule
        # used to admit only the probability-weighted blend, which forced the
        # prose to lead with the one number we no longer publish as THE
        # valuation — and rejected openers that correctly cited a method. It
        # still rejects a figure that traces to nothing the model computed,
        # which is the part worth keeping.
        method_upsides: list[float] = []
        _psmp = verdict.get("per_scenario_method_prices")
        if isinstance(_psmp, dict):
            for _fam, _p in (_psmp.get("base") or {}).items():
                if isinstance(_p, (int, float)) and _p > 0:
                    method_upsides.append((_p - current_price) / current_price * 100.0)

        headline_price = verdict.get("expected_price")
        anchored_on_expected = (
            isinstance(headline_price, (int, float)) and headline_price > 0
        )
        if not anchored_on_expected:
            headline_price = verdict.get("target_base")
        if isinstance(headline_price, (int, float)) and headline_price > 0:
            upside_headline = (headline_price - current_price) / current_price * 100.0
            first_line = _thesis_first_line(thesis)
            first_line_upsides = list(_extract_upside_percent_figures(first_line))
            first_line_upsides.extend(_extract_parenthetical_upside(first_line))
            material = [p for p in first_line_upsides if abs(p) >= 0.5]
            if material:
                def _near(p: float, target: float) -> bool:
                    if abs(p - target) <= 1.0:
                        return True
                    return target != 0 and abs(p - target) / abs(target) <= 0.02

                def _matches_headline(p: float) -> bool:
                    if _near(p, upside_headline):
                        return True
                    return any(_near(p, m) for m in method_upsides)

                if not any(_matches_headline(p) for p in material):
                    anchor_label = (
                        "expected (probability-weighted)"
                        if anchored_on_expected
                        else "target_base"
                    )
                    _allowed = ", ".join(
                        f"{m:+.1f}%" for m in sorted(set(round(x, 1) for x in method_upsides))
                    )
                    raise NarrativeValidationError(
                        f"thesis first line cites headline upside "
                        f"{material[0]:+.1f}% which matches neither the card's "
                        f"{anchor_label} upside {upside_headline:+.1f}% nor any "
                        f"per-method base valuation"
                        + (f" ({_allowed})" if _allowed else "")
                        + " (within 1pp / 2%) — lead with a number the model "
                        "actually produced, and name the method it came from"
                    )

    # Phase 7.26/D3 — citation validation. Every [^N] marker in thesis or
    # variant_perception MUST point to a real source in the pool. A
    # fabricated [^8] when the pool has ids 1-5 means the LLM is
    # inventing references — exactly the credibility hole this phase is
    # closing. Reject + fall through to canonical template on any miss.
    if source_pool:
        pool_ids = {
            int(s["id"]) for s in source_pool
            if isinstance(s, dict) and isinstance(s.get("id"), int)
        }
        # Only enforce on fields where citations are required by the schema
        # (thesis + variant_perception). Other fields optionally carry
        # them — we still validate if present.
        for fname, ftext in (
            ("thesis", thesis),
            ("variant_perception", variant),
            ("why_now", why_now),
            ("primary_risk", primary_risk),
        ):
            cited = _extract_citation_ids(ftext)
            for cid in cited:
                if cid not in pool_ids:
                    raise NarrativeValidationError(
                        f"{fname} cites [^{cid}] which is not in the source pool "
                        f"(valid ids: {sorted(pool_ids)})"
                    )

        # Coverage: the headline "where we differ from consensus" claim must
        # be backed by ≥1 cited fact (it asserts the Street is mispriced —
        # don't make the reader take that on faith). Reject when a non-trivial
        # variant_perception carries no [^N] marker at all.
        if len(variant.strip()) >= 80 and not _extract_citation_ids(variant):
            raise NarrativeValidationError(
                "variant_perception makes claims with no [^N] citation — cite the "
                f"facts each claim rests on (valid ids: {sorted(pool_ids)})."
            )

        # Also validate that the returned `citations[]` array is a subset
        # of the pool — guards against the LLM emitting [^1,^2] inline
        # but returning [{id: 1}, {id: 7}] in the citations block.
        declared = narrative.get("citations") if isinstance(narrative.get("citations"), list) else []
        declared_ids = {
            int(c["id"]) for c in declared
            if isinstance(c, dict) and isinstance(c.get("id"), int)
        }
        bogus = declared_ids - pool_ids
        if bogus:
            raise NarrativeValidationError(
                f"citations[] declares ids {sorted(bogus)} not present in source pool "
                f"(valid: {sorted(pool_ids)})"
            )

        # Finally, every inline [^N] should appear in citations[]. This
        # catches the opposite drift — LLM cites [^3] but forgets to
        # return it in the declared list. Lenient: we only warn here
        # rather than fall back, since the enriched citations in
        # _normalize_narrative already looked up pool metadata for any
        # id the LLM emitted. The declared list is a sanity check, not
        # a hard gate.
        inline_all = set(
            _extract_citation_ids(thesis)
            + _extract_citation_ids(variant)
            + _extract_citation_ids(why_now)
            + _extract_citation_ids(primary_risk)
        )
        missing_declaration = inline_all - declared_ids
        if missing_declaration:
            log.info(
                "narrative(%s): inline cites %s missing from citations[] — "
                "pool enrichment will backfill",
                symbol, sorted(missing_declaration),
            )
        declared_but_unused = declared_ids - inline_all
        if declared_but_unused:
            raise NarrativeValidationError(
                f"citations[] declares ids {sorted(declared_but_unused)} that are "
                "not referenced by any [^N] marker in the published prose"
            )


def _within_tolerance(value: float, anchors: list[float], tol: float) -> bool:
    """True if `value` is within ±tol of at least one anchor."""
    for a in anchors:
        if a <= 0:
            continue
        if abs(value - a) / a <= tol:
            return True
    return False


# ---------------------------------------------------------------------------
# Fallback helper
# ---------------------------------------------------------------------------


def _derive_current_price_from_verdict(verdict: dict[str, Any]) -> float | None:
    """Best-effort current-price lookup from verdict fields.

    Fallback order:
      1. verdict.price_snapshot.price
      2. verdict.current_price
      3. verdict.price
      4. derived: target_base / (1 + upside_pct)

    Returns None when nothing resolves; the caller handles missing
    current_price gracefully (just doesn't include it as a validator
    anchor).
    """
    ps = verdict.get("price_snapshot")
    if isinstance(ps, dict):
        v = ps.get("price")
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    for k in ("current_price", "price"):
        v = verdict.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    # Derive from target_base / (1 + upside_pct). Approximate but good
    # enough for validator anchoring (±10% tolerance absorbs rounding).
    upside = verdict.get("upside_pct")
    target_base = verdict.get("target_base")
    if (isinstance(upside, (int, float))
            and isinstance(target_base, (int, float))
            and (1 + upside) > 0
            and target_base > 0):
        return target_base / (1 + upside)
    return None


def _latest_live_price(symbol: str, region: str = "us") -> float | None:
    """Freshest market close for the symbol — used to anchor every upside %
    in the thesis prose to the LIVE price rather than the analysis-time
    snapshot (which can be stale). Mixing a stale anchor with the live price
    shown elsewhere made the prose read as internally contradictory (e.g.
    "+39.3% vs $63.17" while the live price was $47.15). Mirrors
    opportunities._refresh_live_prices_and_upside. Never raises."""
    sym = str(symbol or "").upper().strip()
    if not sym:
        return None
    try:
        from ..db import get_engine
        from sqlalchemy import text
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT close FROM market_price_daily "
                    "WHERE symbol = :sym AND region = :reg "
                    "ORDER BY ts DESC LIMIT 1"
                ),
                {"sym": sym, "reg": region},
            ).fetchone()
        if row and row[0] is not None:
            v = float(row[0])
            return v if v > 0 else None
    except Exception as e:  # pragma: no cover - defensive
        log.warning("narrative_composer: live-price lookup failed for %s: %s", symbol, e)
    return None


def _fallback(reason: str) -> dict[str, Any]:
    """Return a failure envelope the caller will interpret as 'use canonical'."""
    return {
        "thesis": "",
        "explanation_short": "",
        "why_now": "",
        "primary_risk": "",
        "variant_perception": "",
        "_narrative_model": NARRATIVE_MODEL,
        "_narrative_ok": False,
        "_fallback_reason": reason,
    }
