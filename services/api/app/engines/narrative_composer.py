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

from ..core.config import settings
from ..integrations.openai_llm import _call_claude, _call_openai, LLMError

log = logging.getLogger(__name__)

# Runtime-toggleable: set NARRATIVE_COMPOSER_ENABLED=0 to revert to the
# pre-fix behavior (agent's draft + thesis_canonical fallback).
NARRATIVE_COMPOSER_ENABLED = os.getenv(
    "NARRATIVE_COMPOSER_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Same model family as the Lead Analyst loop — narrative quality is the
# user-facing surface and deserves the same reasoning tier. Override via
# env var if cost-tiering becomes desirable.
NARRATIVE_MODEL = os.getenv("NARRATIVE_MODEL", "claude-opus-4-7")

# How far a dollar figure in the THESIS field may stray from
# target_low/base/high/expected_price/current_price/sell-side-PT before
# we reject the prose and fall back. 10% = loose enough to not reject
# legitimate near-target rounding like "$49 target" when target_base is
# $49.33; tight enough to catch the PYPL-class "$104 target" drift when
# target_base is $49.33. Only applies to `thesis` — the variant_perception
# and other fields commonly cite consensus/historical figures that are
# legitimately different.
DOLLAR_DRIFT_TOLERANCE = 0.10

# Forbidden keywords — UPPERCASE only. Real trade recommendations use
# "BUY rating" / "HOLD the stock" / "SELL-rated". Natural prose uses
# lowercase "hold the position", "buy side", etc., which are fine.
# Matching case-sensitively eliminates false positives on common verbs.
_FORBIDDEN_KEYWORDS = ("BUY", "SELL", "HOLD")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_final_narrative(
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None,
    sector: str | None = None,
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
    try:
        payload = _build_prompt_payload(verdict, symbol, current_price, sector)
    except Exception as e:
        log.warning("narrative: payload build failed for %s: %s", symbol, e)
        return _fallback(f"payload_build_failed: {e}")

    # LLM call.
    try:
        schema_hint = _SCHEMA_HINT
        if NARRATIVE_MODEL.startswith("claude-") and settings.ANTHROPIC_API_KEY:
            raw = _call_claude(
                system=_SYSTEM_PROMPT,
                user=payload,
                schema_hint=schema_hint,
                model=NARRATIVE_MODEL,
            )
        elif settings.OPENAI_API_KEY:
            fallback_model = getattr(
                settings, "OPENAI_FALLBACK_MODEL", "gpt-4o"
            )
            raw = _call_openai(
                system=_SYSTEM_PROMPT,
                user=payload,
                schema_hint=schema_hint,
                model=fallback_model,
            )
        else:
            return _fallback("no_llm_api_key")
    except LLMError as e:
        log.warning("narrative: LLM error for %s: %s", symbol, e)
        return _fallback(f"llm_error: {e}")
    except Exception as e:
        log.warning("narrative: unexpected LLM exception for %s: %s", symbol, e)
        return _fallback(f"llm_exception: {e}")

    # Normalize + validate.
    try:
        narrative = _normalize_narrative(raw)
        _validate_narrative(narrative, verdict, symbol, current_price=current_price)
    except NarrativeValidationError as e:
        log.warning("narrative: validation failed for %s: %s", symbol, e)
        return _fallback(f"validation_failed: {e}")
    except Exception as e:
        log.warning("narrative: normalize failed for %s: %s", symbol, e)
        return _fallback(f"normalize_failed: {e}")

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
2. Every dollar figure you mention in prose MUST match target_low, target_base, or target_high within ±2%. Do NOT introduce any dollar figures not present in the input.
3. The view (POSITIVE / NEUTRAL / NEGATIVE) is a valuation assessment, NOT a trade recommendation. Never use the words BUY, SELL, or HOLD.
4. Probability-weighted expected_price is the single most important headline number. Cite it at least once in the thesis.
5. Style: crisp, declarative, sell-side analyst voice. No filler ("It's worth noting...", "I believe..."). No hedging adverbs unless the probabilities themselves warrant it.
6. Length discipline is strict — respect the per-field char/sentence limits.

YOUR JOB:
Regenerate the entire narrative set from scratch using the reconciled inputs. The agent's original draft is provided as context only — if it contradicts the reconciled numbers (e.g., cites a blended target that no longer matches target_base), IGNORE it. Your output will replace it verbatim.

FIELDS TO PRODUCE:
• thesis: 4–6 sentences. Open with the view + expected_price. Cite target_base + upside_pct vs current. Name the primary catalyst per scenario. Close with the key risk.
• explanation_short: ≤140 characters. One-liner summary fit for a list view.
• why_now: ≤200 characters. What makes this assessment timely — the specific catalyst + time horizon.
• primary_risk: ≤160 characters. The single risk that would most damage the thesis if it played out.
• variant_perception: ≥100 characters. What YOU (Dawo) see that the Street consensus misses. Reference at least 2 scenarios by catalyst name.

Return ONLY the structured JSON result via the json_result tool."""


_SCHEMA_HINT = {
    "thesis": "str: 4-6 sentence investment thesis; open with view + expected_price; cite target_base + upside vs current; name primary catalysts; close with key risk. No BUY/SELL/HOLD keywords.",
    "explanation_short": "str: <=140 characters, one-liner summary",
    "why_now": "str: <=200 characters, catalyst timing statement",
    "primary_risk": "str: <=160 characters, single highest-impact risk",
    "variant_perception": "str: >=100 characters, what the Street misses, references >=2 scenarios by catalyst name",
}


def _build_prompt_payload(
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None,
    sector: str | None,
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

### AGENT'S ORIGINAL DRAFT (reference only — may contradict reconciled numbers; IGNORE if it does)
{agent_draft_thesis[:1200]}

### YOUR TASK
Compose the FINAL narrative set (thesis, explanation_short, why_now, primary_risk, variant_perception) grounded in the RECONCILED NUMBERS section above. Every dollar figure you write must match one of target_low/base/high/expected_price within ±2%. Never mention BUY/SELL/HOLD. Respect the per-field length limits in the schema.
"""
    return payload


# ---------------------------------------------------------------------------
# Output normalization + validation
# ---------------------------------------------------------------------------


def _normalize_narrative(raw: dict[str, Any]) -> dict[str, Any]:
    """Coerce LLM output to str fields + strip whitespace."""
    out = {}
    for key in ("thesis", "explanation_short", "why_now", "primary_risk", "variant_perception"):
        val = raw.get(key) or ""
        if not isinstance(val, str):
            val = str(val)
        out[key] = val.strip()
    return out


# Number-like pattern: captures $12, $12.34, $1,234, $1.2K, $5M, etc.
# Accepts optional thousand-separators and decimals; strips trailing
# suffix letters so we can coerce to float.
_DOLLAR_PATTERN = re.compile(
    r"\$\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)(?:\s*(?:K|M|B|k|m|b))?"
)


def _extract_dollar_figures(text: str) -> list[float]:
    """Extract all `$N` figures from prose; return list of floats."""
    figs: list[float] = []
    for m in _DOLLAR_PATTERN.finditer(text or ""):
        num_s = m.group(1).replace(",", "")
        try:
            figs.append(float(num_s))
        except ValueError:
            continue
    return figs


def _validate_narrative(
    narrative: dict[str, Any],
    verdict: dict[str, Any],
    symbol: str,
    current_price: float | None = None,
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
    anchors: list[float] = []
    for k in ("target_low", "target_base", "target_high", "expected_price"):
        v = verdict.get(k)
        if isinstance(v, (int, float)) and v > 0:
            anchors.append(float(v))
    if isinstance(current_price, (int, float)) and current_price > 0:
        anchors.append(float(current_price))

    # Per-scenario blended prices (may duplicate target_low/base/high; cheap).
    psbp = verdict.get("per_scenario_blended_prices") or {}
    if isinstance(psbp, dict):
        for v in psbp.values():
            if isinstance(v, (int, float)) and v > 0:
                anchors.append(float(v))

    # Sell-side consensus targets — legitimately citeable in the thesis
    # (e.g., "our $49 target vs street high of $58"). These live either
    # on the verdict directly or in checklist/consensus payload.
    for k in ("sell_side_pt_mean", "sell_side_pt_high", "sell_side_pt_low"):
        v = verdict.get(k)
        if isinstance(v, (int, float)) and v > 0:
            anchors.append(float(v))
    cons = verdict.get("consensus") or {}
    if isinstance(cons, dict):
        for k in ("sell_side_pt_mean", "sell_side_pt_high", "sell_side_pt_low"):
            v = cons.get(k)
            if isinstance(v, (int, float)) and v > 0:
                anchors.append(float(v))

    if not anchors:
        return

    # Only validate `thesis` — variant_perception / why_now / primary_risk /
    # explanation_short may cite consensus/peer figures outside the target
    # triad.
    figs = _extract_dollar_figures(thesis)
    # Skip figures that are implausibly small or large to be a per-share
    # price target. For a stock whose bear case is $X, a mention of a
    # dollar figure less than X/2 is almost certainly a per-share ratio
    # (EPS, dividend, book value, FCF/share) — legitimate to cite without
    # matching target anchors. Similarly figures >$10k are company-scale
    # ($5B buyback, $40B revenue), not per-share targets.
    min_anchor = min(anchors) if anchors else 0.0
    per_share_floor = max(1.0, min_anchor * 0.5)
    figs = [f for f in figs if per_share_floor <= f <= 10000.0]
    for f in figs:
        if not _within_tolerance(f, anchors, DOLLAR_DRIFT_TOLERANCE):
            raise NarrativeValidationError(
                f"thesis cites ${f:.2f} which is not within ±{DOLLAR_DRIFT_TOLERANCE*100:.0f}% "
                f"of any reconciled anchor {anchors}"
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
