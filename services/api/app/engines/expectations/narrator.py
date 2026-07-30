# app/engines/expectations/narrator.py
"""Expectations Engine Phase 4 (PR-4.1) — the NARRATOR.

ONE Sonnet call over the LOCKED distribution object (the return of
`expectations_pipeline.run_symbol`) → a short prose brief:

  thesis              — the core expectations read (2-4 sentences)
  variant_perception  — the single sharpest way the read differs from the
                        market's implied expectations (the graded expectations
                        gap, in words)
  pre_mortem          — the most likely way the read is WRONG (the driver whose
                        adverse move breaks the base case), as a falsifiable
                        watch item

RICH MODE (XE_NARRATOR_RICH, default 0 — ship-dark). When ON, narrate() adds
four further sections, each an EXPLANATION of a computed object (never an author
of one), gated by the SAME number-validator as the base fields:

  whats_priced_in     — the inversion / implied-expectations read (what the
                        current price assumes about the forward drivers)
  bull_case           — grounded in the computed BULL scenario (its fair value,
                        dominant driver, trigger)
  bear_case           — grounded in the computed BEAR scenario
  key_risks           — the dominant bear driver(s) + contested/abstain state

When OFF, narrate() returns the EXACT legacy 3-field output (byte-compatible).

THE LOAD-BEARING INVARIANT — numbers NEVER regenerate from the LLM.

The engine's numbers (fair-value quantiles, upside, P(beat sector), the
carry/fundamental/rerating decomposition, driver posteriors) are AUTHORITATIVE
and computed deterministically upstream. The narrator only writes PROSE around
them. To guarantee the prose can never contradict the locked object we run a
deterministic PROSE-NUMBER VALIDATOR after the LLM returns:

  * we build the set of numbers the locked object actually contains (in both $
    and % scales, plus a small curated set of structural integers — horizon
    years, quarter indices, seat counts);
  * we split each prose field into sentences and extract every numeric token;
  * ANY sentence containing a number that does NOT match an allowed value
    (within a rounding tolerance) is DROPPED and recorded in `dropped`.

So a hallucinated "$250 fair value" (when the locked p50 is $180) is removed
sentence-and-all — the number is never surfaced. The frontend renders the
numbers from the locked checklist, NOT from this prose; the narrative is a
prose LAYER on top, and its absence is a fully-valid state.

NO TEMPLATE AUTO-SYNTHESIS. If the LLM call fails, or every sentence of a field
is dropped, that field is None and the brief renders NUMBERS-ONLY, explicitly
labeled `narrative_available=False`. We never fabricate prose from a template —
a numbers-only brief is honest; a fake narrative is not.

Ship-dark behind XE_NARRATOR_ENABLED (default 0). `narrate()` is pure + safe-on
and returns {available: False} without calling the LLM when run_llm=False.
Engine contract: returns a dict; never raises.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

# Prose-number validator tolerances. Kept DELIBERATELY TIGHT: the allowed set
# already carries each locked value rounded to 0/1/2 decimals, so the only slack
# a legitimate prose number needs is sub-dollar / sub-point rounding. Loose
# tolerances (or matching the PROSE value against a fractional band) let a
# fabricated number "launder" past by colliding with an unrelated allowed value.
_PCT_TOL = 0.75          # percentage points — "8%" vs a locked 8.2% (rounded → 8)
_DOLLAR_TOL_FRAC = 0.01  # 1% of the ALLOWED value …
_DOLLAR_TOL_ABS = 0.5    # … or $0.50, whichever is larger (rounding slack only)

# Structural integers the narrator may legitimately mention that are NOT
# valuation claims (horizon years, forward quarters, N-explicit years, seat
# counts are added dynamically). These are honored ONLY inside a sentence that
# ALSO carries a structural KEYWORD (year/quarter/seat/…): a bare "3" with no
# structural context is treated as a candidate valuation number and must match a
# real allowed $/% value, so "the stock is only worth 3" cannot ride the int set.
_STRUCTURAL_INTS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}
_STRUCTURAL_KEYWORD_RE = re.compile(
    r"\b(year|yr|quarter|q[1-4]|month|week|day|seat|driver|source|leg|"
    r"scenario|horizon|next|first|second|third|fourth|fifth|over the)\b",
    re.I)


def _model() -> str:
    # Falls through to settings rather than re-declaring a default here: a local
    # literal shadows config.py silently, so the config default can be upgraded
    # while this call site stays a generation behind and nothing reports it.
    from ...core.config import settings
    return os.getenv("XE_NARRATOR_MODEL") or settings.XE_NARRATOR_MODEL


def _enabled() -> bool:
    return os.getenv("XE_NARRATOR_ENABLED", "0").lower() in ("1", "true", "yes")


def _rich() -> bool:
    """Ship-dark gate for the four richer prose sections (whats_priced_in /
    bull_case / bear_case / key_risks). Default OFF → narrate() is byte-compatible
    with the legacy 3-field output. Read via env only (no config.py touch)."""
    return os.getenv("XE_NARRATOR_RICH", "0").lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Allowed-number set from the locked distribution object
# ---------------------------------------------------------------------------

def _round_set(x: float, places=(0, 1, 2)) -> set[float]:
    out: set[float] = set()
    for p in places:
        try:
            out.add(round(float(x), p))
        except (TypeError, ValueError):
            continue
    return out


def build_allowed_numbers(distribution: dict) -> dict[str, set[float]]:
    """Extract every number the LOCKED object legitimately contains, in BOTH the
    dollar and percent scales, plus curated structural integers. The validator
    matches prose tokens against these. Never raises."""
    dollars: set[float] = set()
    percents: set[float] = set()
    ints: set[float] = set(float(i) for i in _STRUCTURAL_INTS)

    d = distribution or {}
    spot = d.get("spot")
    if isinstance(spot, (int, float)) and spot > 0:
        dollars |= _round_set(spot)

    fv = (d.get("fair_value") or {}).get("quantiles") or {}
    for k in ("p10", "p25", "p50", "p75", "p90"):
        v = fv.get(k)
        if isinstance(v, (int, float)):
            dollars |= _round_set(v)

    # scenarios carry their own representative fair values + trigger thresholds
    for sc in (d.get("scenarios") or []):
        v = sc.get("fair_value")
        if isinstance(v, (int, float)):
            dollars |= _round_set(v)
        prob = sc.get("probability")
        if isinstance(prob, (int, float)):
            percents |= _round_set(prob * 100.0)
        trig = sc.get("trigger") or {}
        thr = trig.get("threshold")
        unit = (trig.get("unit") or "").lower()
        if isinstance(thr, (int, float)):
            if unit in ("pct", "percent", "%"):
                percents |= _round_set(thr)
            elif unit in ("usd", "price", "$"):
                dollars |= _round_set(thr)
            else:
                percents |= _round_set(thr)
                dollars |= _round_set(thr)

    # percent-scale quantities
    up = d.get("upside_pct")
    if isinstance(up, (int, float)):
        percents |= _round_set(up * 100.0)
    pbs = d.get("p_beat_sector_pct")
    if isinstance(pbs, (int, float)):
        percents |= _round_set(pbs)

    er = d.get("expected_return") or {}
    for k in ("carry", "fundamental", "rerating", "expected_return",
              "fv_gap_total", "fv_gap_annualized"):
        v = er.get(k)
        if isinstance(v, (int, float)):
            percents |= _round_set(v * 100.0)

    posts = d.get("posteriors") or {}
    for drv, pd in posts.items():
        if not isinstance(pd, dict):
            continue
        for k in ("mean", "prior_mean", "posterior_mean"):
            v = pd.get(k)
            if isinstance(v, (int, float)):
                percents |= _round_set(v * 100.0)

    pex = d.get("p_exceed") or {}
    for drv, v in pex.items():
        if isinstance(v, (int, float)):
            percents |= _round_set(v * 100.0)

    # variant_perception already contains a rounded whole-% gap — allow it too
    vp = d.get("variant_perception")
    if isinstance(vp, str):
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", vp):
            try:
                percents |= _round_set(float(m.group(1)))
            except ValueError:
                pass

    # seat counts are legitimate structural integers
    for k in ("n_seats_used", "n_seats_abstained"):
        v = d.get(k)
        if isinstance(v, (int, float)):
            ints.add(float(int(v)))

    return {"dollars": dollars, "percents": percents, "ints": ints}


# ---------------------------------------------------------------------------
# Numeric-token extraction + matching
# ---------------------------------------------------------------------------

# ordered so the widest patterns win: $-prefixed, %-suffixed, then bare number.
_TOK_RE = re.compile(
    # A leading minus is captured so a NEGATIVE quantity (e.g. a -3.6% rerating
    # drag) is matched against the allowed negative value — without the sign it
    # was checked as +3.6 and always dropped, so the narrator could never state
    # any negative number. Safety is unchanged: an unmatched -x is still flagged.
    r"(?P<dollar>-?\$\s?\d[\d,]*(?:\.\d+)?)"
    r"|(?P<pct>-?\d+(?:\.\d+)?\s?%)"
    r"|(?P<bare>(?<![\w.])-?\d+(?:\.\d+)?(?![\w%]))"
)


def _to_float(s: str) -> float | None:
    s = s.replace("$", "").replace("%", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _match_dollar(v: float, allowed: set[float]) -> bool:
    # tolerance anchored to the ALLOWED value (not the prose value) + tight, so a
    # fabricated $226 can't ride a fractional band around a real $220.
    return any(abs(v - a) <= max(_DOLLAR_TOL_ABS, _DOLLAR_TOL_FRAC * abs(a))
               for a in allowed)


def _match_pct(v: float, allowed: set[float]) -> bool:
    return any(abs(v - a) <= _PCT_TOL for a in allowed)


def _match_int(v: float, allowed: set[float]) -> bool:
    return any(abs(v - a) <= 0.001 for a in allowed)


def _numbers_ok(sentence: str, allowed: dict[str, set[float]]) -> tuple[bool, list[str]]:
    """Return (all_numbers_matched, [offending_tokens]). A sentence with NO
    numeric tokens is trivially OK.

    A $-typed token must match an allowed DOLLAR; a %-typed token an allowed
    PERCENT. A BARE token (no $/%) is inherently scale-ambiguous, so it passes
    only if it TIGHTLY matches an allowed dollar or percent — OR it is a small
    structural integer (1-10 / seat counts) AND the sentence carries a structural
    KEYWORD (year/quarter/seat/…). Without that context a bare "3" is treated as
    a candidate VALUATION number and must match a real $/% value, so "the stock
    is worth 3" cannot launder past via the structural-int set (the 3 confirmed
    review findings)."""
    bad: list[str] = []
    has_struct_kw = bool(_STRUCTURAL_KEYWORD_RE.search(sentence))
    for m in _TOK_RE.finditer(sentence):
        raw = m.group(0)
        v = _to_float(raw)
        if v is None:
            continue
        if m.lastgroup == "dollar":
            if not _match_dollar(v, allowed["dollars"]):
                bad.append(raw)
        elif m.lastgroup == "pct":
            if not _match_pct(v, allowed["percents"]):
                bad.append(raw)
        else:  # bare — scale-ambiguous: tight $/% match, or structural-int-in-context
            if _match_dollar(v, allowed["dollars"]) or _match_pct(v, allowed["percents"]):
                continue
            if has_struct_kw and float(v).is_integer() and _match_int(v, allowed["ints"]):
                continue
            bad.append(raw)
    return (len(bad) == 0, bad)


_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def validate_prose(text: str, allowed: dict[str, set[float]]) -> tuple[str | None, list[str]]:
    """Split prose into sentences; DROP any sentence containing an unmatched
    number. Returns (kept_prose_or_None, dropped_sentences). None when every
    sentence was dropped (or the input was empty)."""
    if not text or not isinstance(text, str):
        return None, []
    sentences = [s.strip() for s in _SENT_SPLIT_RE.split(text.strip()) if s.strip()]
    kept: list[str] = []
    dropped: list[str] = []
    for s in sentences:
        ok, bad = _numbers_ok(s, allowed)
        if ok:
            kept.append(s)
        else:
            dropped.append(s)
            log.debug("narrator dropped sentence (unmatched %s): %s", bad, s)
    joined = " ".join(kept).strip()
    return (joined or None), dropped


# ---------------------------------------------------------------------------
# Context builder (the user prompt) — gives the LLM the EXACT locked numbers
# ---------------------------------------------------------------------------

def _fmt_pct(x, digits=0) -> str:
    try:
        return f"{float(x) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "n/a"


def _fmt_usd(x) -> str:
    try:
        return f"${float(x):,.0f}"
    except (TypeError, ValueError):
        return "n/a"


# Internal driver codes (scenario dominant_driver uses short codes; posteriors use
# long ones) → readable labels, so a code like 'mstar'/'g25' never surfaces in prose.
_DRIVER_LABEL = {
    # Labels carry NO embedded digits — a "years 2-5" would inject a bare "5" that
    # the prose-number validator then flags and drops the sentence over.
    "g1": "near-term growth", "growth_y1": "near-term growth",
    "g25": "medium-term growth", "growth_2_5": "medium-term growth",
    "mstar": "operating margin", "margin": "operating margin",
    "terminal": "terminal growth", "wacc": "the discount rate",
}


def _driver_label(code) -> str:
    if not code:
        return "the model driver"
    return _DRIVER_LABEL.get(str(code).strip().lower(), str(code).replace("_", " "))


def build_context(distribution: dict) -> str:
    d = distribution or {}
    spot = d.get("spot")
    fv = (d.get("fair_value") or {}).get("quantiles") or {}
    er = d.get("expected_return") or {}
    posts = d.get("posteriors") or {}
    pex = d.get("p_exceed") or {}
    lines: list[str] = []
    lines.append(f"SYMBOL: {d.get('symbol')}  (sector: {d.get('sector') or 'n/a'})")
    lines.append(f"Current price (spot): {_fmt_usd(spot)}")
    lines.append("Base-rate-anchored fair-value distribution (p10/p50/p90): "
                 f"{_fmt_usd(fv.get('p10'))} / {_fmt_usd(fv.get('p50'))} / {_fmt_usd(fv.get('p90'))}")
    up = d.get("upside_pct")
    if up is not None:
        lines.append(f"Implied upside to fair value (p50 vs spot): {_fmt_pct(up)}")
    pbs = d.get("p_beat_sector_pct")
    if pbs is not None:
        lines.append(f"Probability the name beats its sector over the horizon: {pbs:.0f}%")
    if er:
        lines.append("Expected-return decomposition (annual): "
                     f"carry {_fmt_pct(er.get('carry'), 1)}, "
                     f"fundamental {_fmt_pct(er.get('fundamental'), 1)}, "
                     f"rerating {_fmt_pct(er.get('rerating'), 1)} "
                     f"→ total {_fmt_pct(er.get('expected_return'), 1)}")
    if posts:
        drv_bits = []
        for drv in ("growth_y1", "growth_2_5", "margin", "terminal"):
            pd = posts.get(drv)
            if isinstance(pd, dict) and pd.get("mean") is not None:
                drv_bits.append(f"{_driver_label(drv)} mean {_fmt_pct(pd.get('mean'), 1)}")
        if drv_bits:
            lines.append("Posterior driver means: " + "; ".join(drv_bits))
    if pex:
        pex_bits = [f"{k} {_fmt_pct(v)}" for k, v in pex.items() if v is not None]
        if pex_bits:
            lines.append("P(driver beats its prior): " + "; ".join(pex_bits))
    vp = d.get("variant_perception")
    if vp:
        lines.append(f"Deterministic variant read: {vp}")
    for sc in (d.get("scenarios") or []):
        trig = sc.get("trigger") or {}
        thr = trig.get("threshold")
        unit = (trig.get("unit") or "").lower()
        if isinstance(thr, (int, float)):
            if unit in ("pct", "percent", "%"):
                thr_str = f", trigger threshold {thr:g}%"
            elif unit in ("usd", "price", "$"):
                thr_str = f", trigger threshold {_fmt_usd(thr)}"
            else:
                thr_str = f", trigger threshold {thr:g}"
        else:
            thr_str = ""
        prob = sc.get("probability")
        prob_str = f", probability {_fmt_pct(prob)}" if isinstance(prob, (int, float)) else ""
        kind = (sc.get("kind") or "").lower()
        klabel = {
            "bull": "BULL SCENARIO (the upside path)",
            "bear": "BEAR SCENARIO (the downside path)",
            "base": "BASE SCENARIO (the central path)",
        }.get(kind, f"Scenario {sc.get('kind')}")
        lines.append(
            f"{klabel}: fair value {_fmt_usd(sc.get('fair_value'))}"
            f"{prob_str}, dominant driver = {_driver_label(sc.get('dominant_driver'))}{thr_str}; "
            f"watch: {trig.get('rationale') or 'n/a'}")
    return "\n".join(lines)


_SYSTEM = (
    "You are Dawo's lead analyst writing a terse, non-promotional expectations "
    "brief for a serious self-directed investor. You reason about what the "
    "market's price IMPLIES about a company's forward drivers versus what base "
    "rates make plausible.\n\n"
    "ABSOLUTE RULE — NUMBERS: every number you write MUST be copied verbatim "
    "from the figures provided in the user message. Do NOT compute, infer, "
    "annualize, or invent ANY number. Round percentages to whole numbers only "
    "if the provided figure is already whole. If you are unsure whether a number "
    "is allowed, do not use it — describe the direction in words instead. Any "
    "sentence containing a number not in the provided figures will be deleted.\n\n"
    "STYLE: plain English, no hype, no buy/sell advice, no price targets you "
    "invent. This is a valuation ASSESSMENT, not a recommendation. Name the "
    "specific driver behind each claim."
)

# Appended to the system prompt ONLY in rich mode. Reinforces that each of the
# four extra sections EXPLAINS a computed object and cites only its figures — it
# never authors a scenario or a quantity.
_SYSTEM_RICH = (
    "\n\nSECTION GROUNDING (rich mode): You will also write four extra sections. "
    "Each one EXPLAINS a computed object and may cite ONLY the figures tied to "
    "that object:\n"
    "  - whats_priced_in → the inversion / implied-expectations read (what the "
    "current price assumes). Cite only the implied-expectations / expected-return "
    "figures.\n"
    "  - bull_case → the BULL scenario object ONLY (its fair value, dominant "
    "driver, trigger). Do not use the bear or base figures here.\n"
    "  - bear_case → the BEAR scenario object ONLY (its fair value, dominant "
    "driver, trigger). Do not use the bull or base figures here.\n"
    "  - key_risks → the dominant bear driver(s) + the contested/abstain state if "
    "present. Cite only the provided driver / probability figures.\n"
    "You are EXPLAINING the computed scenarios, never authoring them. Invent NO "
    "new quantity in any section — every number must be copied verbatim from the "
    "figures provided.\n\n"
    "WRITE ALL FOUR sections — bull_case and bear_case are REQUIRED, not optional. "
    "They are DISTINCT from each other and from key_risks: bull_case narrates the "
    "specific UPSIDE path to the BULL SCENARIO's fair value; bear_case narrates the "
    "specific DOWNSIDE path to the BEAR SCENARIO's fair value; key_risks names the "
    "single driver most worth MONITORING. Do not skip bull_case or bear_case even "
    "if they feel adjacent to the thesis — the reader wants both paths spelled out."
)

# Base schema — the legacy 3-field brief. Present in EVERY output.
_SCHEMA: dict[str, Any] = {
    "thesis": "string — 2 to 4 sentences: the core expectations read. State "
              "whether the market appears to be over- or under-pricing this "
              "name's forward path and WHICH driver explains it. Use only the "
              "provided figures.",
    "variant_perception": "string — 1 to 2 sentences: the single sharpest way "
              "your read differs from the market's implied expectations (the "
              "expectations gap). Name the driver and the direction. Use only "
              "the provided figures.",
    "pre_mortem": "string — 1 to 2 sentences: the most likely way this read is "
              "WRONG — the driver whose adverse move would break the base case — "
              "phrased as a concrete, falsifiable watch item. Use only the "
              "provided figures.",
}

# Rich extension — four extra sections, added ONLY when XE_NARRATOR_RICH is on.
# Each section EXPLAINS a computed object (the inversion read, the bull/bear
# scenario, the dominant bear driver) — it never authors a new quantity.
_SCHEMA_RICH: dict[str, Any] = {
    "whats_priced_in": "string — 1 to 3 sentences: read the market's implied "
              "expectations off the INVERSION (implied-expectations) figures — "
              "i.e. what the current price assumes about the forward drivers "
              "(growth/margin/rerating) relative to base rates. Explain the "
              "implied read; cite ONLY the implied-expectations / expected-return "
              "figures provided. Invent no number.",
    "bull_case": "string — 1 to 3 sentences GROUNDED IN the BULL scenario object "
              "provided (its fair value, dominant driver, and trigger). Explain "
              "what has to go right for that computed bull fair value to obtain. "
              "Cite ONLY the bull scenario's figures; do not author a new target.",
    "bear_case": "string — 1 to 3 sentences GROUNDED IN the BEAR scenario object "
              "provided (its fair value, dominant driver, and trigger). Explain "
              "what breaks the base case toward that computed bear fair value. "
              "Cite ONLY the bear scenario's figures; do not author a new target.",
    "key_risks": "string — 1 to 3 sentences on the dominant BEAR driver(s) — the "
              "posterior driver(s) most likely to disappoint — and, if the read "
              "is contested or abstained, say so plainly. Name the driver(s); "
              "cite ONLY the provided driver / probability figures.",
}

# Base prose fields. The number-validator gates each of these identically.
_PROSE_FIELDS_BASE = ("thesis", "variant_perception", "pre_mortem")
# The four rich fields — gated by the SAME number-validator (the load-bearing
# safety property: any sentence whose number isn't in the locked object is
# dropped, exactly like the base fields).
_PROSE_FIELDS_RICH = ("whats_priced_in", "bull_case", "bear_case", "key_risks")
# Full set when rich mode is on. `_PROSE_FIELDS` kept as the legacy 3-field name
# for back-compat with any external reader.
_PROSE_FIELDS = _PROSE_FIELDS_BASE + _PROSE_FIELDS_RICH


def _schema() -> dict[str, Any]:
    """The LLM output schema for the current mode — base 3 fields always, plus
    the four rich sections when XE_NARRATOR_RICH is on."""
    if _rich():
        return {**_SCHEMA, **_SCHEMA_RICH}
    return dict(_SCHEMA)


def _prose_fields() -> tuple[str, ...]:
    """The prose fields to validate + emit for the current mode."""
    return _PROSE_FIELDS if _rich() else _PROSE_FIELDS_BASE


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def narrate(distribution: dict, *, run_llm: bool = True,
            model: str | None = None) -> dict:
    """Narrate one LOCKED distribution object. Returns:

      {ok, available, symbol, model, thesis, variant_perception, pre_mortem,
       dropped, numbers_only_reason}

    When XE_NARRATOR_RICH is on, the output ALSO carries the four rich sections
    (whats_priced_in, bull_case, bear_case, key_risks); each is gated by the same
    number-validator and is None when its numbers fail validation (never a
    fabricated value). When off, the output is byte-compatible with the legacy
    3-field shape.

    `available` is True only when at least one prose field survived the
    validator. On any failure (disabled, no LLM, LLM error, all-dropped) it
    returns available=False with a `numbers_only_reason` — the caller renders a
    numbers-only brief. Never raises."""
    d = distribution or {}
    sym = d.get("symbol")
    rich = _rich()
    prose_fields = _prose_fields()
    out: dict[str, Any] = {
        "ok": True, "available": False, "symbol": sym,
        "thesis": None, "variant_perception": None, "pre_mortem": None,
        "dropped": [], "model": None, "numbers_only_reason": None,
    }
    # Rich sections are ADDED to the schema only when enabled → the default
    # (off) output stays byte-compatible with the legacy 3-field contract.
    if rich:
        for f in _PROSE_FIELDS_RICH:
            out[f] = None
    # a narrative only makes sense on a published (non-abstained) fair value
    fv = (d.get("fair_value") or {}).get("quantiles") or {}
    if not (fv.get("p50") and d.get("spot")):
        out["numbers_only_reason"] = "no_published_fair_value"
        return out
    if not run_llm:
        out["numbers_only_reason"] = "run_llm_false"
        return out

    allowed = build_allowed_numbers(d)
    context = build_context(d)
    mdl = model or _model()
    try:
        from ...integrations.openai_llm import complete_json
        raw = complete_json(
            "expectations_narrator",
            system=(_SYSTEM + _SYSTEM_RICH) if rich else _SYSTEM,
            user=context + "\n\nWrite the brief. Copy every number verbatim from "
                           "the figures above; describe anything else in words.",
            schema_hint=_schema(),
            model=mdl,
        )
    except Exception as e:
        log.warning("narrate(%s) LLM failed: %s", sym, e)
        out["numbers_only_reason"] = "llm_error"
        return out

    if not isinstance(raw, dict):
        out["numbers_only_reason"] = "bad_llm_output"
        return out

    out["model"] = mdl
    dropped_all: list[str] = []
    any_kept = False
    for f in prose_fields:
        kept, dropped = validate_prose(raw.get(f), allowed)
        out[f] = kept
        if kept:
            any_kept = True
        if dropped:
            dropped_all.extend(f"[{f}] {s}" for s in dropped)
    out["dropped"] = dropped_all
    out["available"] = any_kept
    if not any_kept:
        out["numbers_only_reason"] = "all_sentences_dropped"
    return out
