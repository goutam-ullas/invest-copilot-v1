# app/engines/expectations/forecast_seats.py
"""Expectations Engine Phase 3 (PR-3.3) — the price-blind grader SEATS.

THIS IS THE NOVEL CORE of the whole redesign. LLMs are demoted from
fair-value authors to bounded, PRICE-BLIND evidence graders that emit only
tier-capped NOTCHES (0.25σ shifts on named drivers) — never a dollar value.

Two load-bearing invariants (a violation of either defeats the architecture):

  1. A seat NEVER sees a price/target/rating. It consumes ONLY a BLIND pack
     (quant_briefing.build_pack(..., blind=True), guarded once more by the
     pack_leak_check Haiku backstop) + the tiered claims (claim_typer). No
     spot, no consensus PT, no prior verdict ever reaches a seat.

  2. A seat's OUTPUT has NO price-typed field. The schema below carries only
     driver notches (in 0.25σ units), per-driver probabilities, a
     RELATIVE/normalized fundamental path, and falsifier candidates. The
     `_reject_price_fields` sanitizer strips (and the validator asserts absent)
     any dollar amount / price / target / upside %. A seat that tries to return
     a valuation number has that field DROPPED.

Nine seats, each INDEPENDENT (never sees another seat's output; no debate):

  LLM seats (single SCHEMA-ENFORCED structured completion each — NO tool loop):
    - seat_sonnet_persistence  : Sonnet persona weighting DURABILITY
    - seat_sonnet_fade         : Sonnet persona weighting MEAN-REVERSION
    - seat_haiku_outsideview    : Haiku base-rate / reference-class framing
    - seat_cross_family         : cross-family (OpenAI) schema-enforced JSON

  Deterministic seats (pure, no LLM — same schema, deterministically):
    - seat_consensus_implied    : from consensus_estimates NTM growth
    - seat_options_implied      : options_implied.py (implied move + skew)
    - seat_scenario_prior       : scenario_prior.py per-symbol baseline (binding)
    - seat_factor_momentum      : screener z-scores (factor + revision momentum)
    - seat_naive                : no-change baseline (all zero notches)

The DETERMINISTIC VALIDATOR (not a retry): silently CLIP a notch whose
|delta_sigma| exceeds the cited claim's tier cap; DROP a notch that cites no
valid claim_id (or a claim_id not in THIS symbol's evidence_claims). Both are
logged; never re-prompt.

Engine contract: entry points return {"ok": bool, ...}; per-seat runs return a
seat-output dict; never raise. Reads are pure + safe-on; only the batch
persistence path is flag-gated (XE_SEATS_ENABLED, default off).
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...core.config import settings
from ...db import get_engine

log = logging.getLogger(__name__)

SEAT_VERSION = "forecast_seats:v1"

# The ONLY citable drivers. A notch on anything else is dropped.
#
# TWO VOCABULARIES, DELIBERATELY NOT MERGED. `DRIVERS` grades the Monte-Carlo
# prior that run_dcf_distribution reads. `INVERSION_DRIVERS` grades the four
# unknowns the expectations inversion solves for. They describe different
# models and a naive mapping between them is worse than none: growth_y1 -> g0
# and margin -> mstar are direct, but growth_2_5 -> lam INVERTS SIGN (more
# years-2-5 growth means a slower fade, hence a LOWER lambda) and `terminal`
# has no counterpart at all, because g_term is fixed in the projection context
# rather than solved. Written without noticing the sign flip, every durability
# judgement would be applied backwards and would look like it was working.
#
# So a seat declares which model it is grading, and its notches are validated
# against that model's vocabulary only.
DRIVERS = ("growth_y1", "growth_2_5", "margin", "terminal")
INVERSION_DRIVERS = ("g0", "lam", "mstar", "T")

_DRIVER_SETS = {"mc": DRIVERS, "inversion": INVERSION_DRIVERS}


def drivers_for(vocab: str = "mc") -> tuple:
    return _DRIVER_SETS.get(vocab, DRIVERS)
# Notch unit = 0.25σ. Tier caps (in notch units): A ≤ ±4, B ≤ ±2, C ≤ ±1.
# (Mirrors claim_typer._TIER_NOTCH_CAP — persisted per claim as notch_cap.)
_TIER_NOTCH_CAP = {"A": 4, "B": 2, "C": 1}
# Absolute hard cap regardless of tier (defence in depth).
_ABS_NOTCH_CAP = 4
# Fundamental-path length bounds (quarters).
_PATH_MIN_Q, _PATH_MAX_Q = 4, 8


# ── Flags / model ids (resolved via env — never hardcode a retired id) ───────

def _flag_enabled() -> bool:
    return os.getenv("XE_SEATS_ENABLED", "0").lower() in ("1", "true", "yes")


def _sonnet_model() -> str:
    return getattr(settings, "XE_SEAT_SONNET_MODEL", "claude-sonnet-4-6")


def _haiku_model() -> str:
    return getattr(settings, "XE_SEAT_HAIKU_MODEL", "claude-haiku-4-5-20251001")


def _cross_model() -> str:
    return getattr(settings, "XE_SEAT_CROSS_MODEL", "gpt-5.2")


def _frontier_model() -> str:
    return getattr(settings, "XE_SEAT_FRONTIER_MODEL", "claude-opus-4-8")


def _frontier_enabled() -> bool:
    return getattr(settings, "XE_SEAT_FRONTIER_ENABLED", False)


# ---------------------------------------------------------------------------
# Output schema + the price-field firewall (the second invariant)
# ---------------------------------------------------------------------------

def _empty_seat_output(seat_id: str, seat_kind: str, model_id: str | None = None) -> dict:
    """The canonical seat-output shape. Deliberately NO price/target/upside/
    fair-value key exists in this dict — the schema itself forbids a valuation
    number."""
    return {
        "ok": True,
        "seat_id": seat_id,
        "seat_kind": seat_kind,
        "model_id": model_id,
        "abstained": False,
        "abstain_reason": None,
        "notches": [],          # [{driver, delta_sigma, direction, cited_claim_ids}]
        "p_exceed": {},         # {driver: prob 0..1, 1% granularity}
        "fundamental_path": [], # [{q, p10, p50, p90}] RELATIVE/normalized
        "falsifiers": [],       # [{metric, threshold, deadline}]
        "clipped_count": 0,
        "dropped_count": 0,
        # Where the seat stands against the price-consistent set. DECLARED,
        # never inferred -- a failed declaration is not evidence of agreement,
        # so an invalid off_frontier drops to None rather than to on_frontier.
        "position": None,       # "on_frontier" | "off_frontier" | None
        "disagreement": None,   # required when position == "off_frontier"
    }


# Any key whose NAME implies a monetary/price/target/upside value is stripped
# from a seat's raw LLM output before it is trusted. The schema hint never asks
# for these, but a model can hallucinate extra keys — this is the firewall.
_PRICE_KEY_RE = re.compile(
    r"price|target|fair[_ ]?value|intrinsic|upside|downside|"
    r"\bpt\b|valuation|dollar|\busd\b|per[_ ]?share|\beps\b|"
    r"multiple|market[_ ]?cap|enterprise[_ ]?value|\bev\b",
    re.I,
)
# Fields that are LEGITIMATELY allowed even though a loose price-name regex
# might catch them (none currently — growth/margin/terminal are the drivers,
# p_exceed/fundamental_path/falsifiers/notches are the outputs). Kept explicit
# so future schema additions are a conscious choice.
_ALLOWED_TOP_KEYS = frozenset({
    "notches", "p_exceed", "fundamental_path", "falsifiers",
    "abstained", "abstain_reason", "rationale",
    # Phase 2.3. Neither name matches _PRICE_KEY_RE, but the allowlist is the
    # gate -- an un-admitted key is stripped, which is why this addition is
    # explicit rather than incidental.
    "position", "disagreement",
    # Phase 2.8. Added AFTER shipping the field and watching a perfectly good
    # response vanish: the model returned three well-cited assertions and the
    # seat reported zero, because an un-admitted key is not rejected loudly, it
    # is swept into `_extra` where nothing reads it. Exactly the failure the
    # 2.3 comment above describes, repeated on the next field added.
    "assertions",
})

# An off-frontier disagreement can only be about a driver the inversion solves
# for. Anything else is not a statement about the trajectory.
_DISAGREEMENT_DRIVERS = frozenset({"g0", "mstar"})

# Sanity bands on the value the seat says the business will actually do. These
# are a BACKSTOP, not the protection: the real protection is that the pack the
# seat reads is price-blind, so there is no spot for it to echo. The band only
# catches a gross category error (a per-share number arriving where a rate
# belongs), because a plausible-looking rate is indistinguishable from a real
# one by range alone.
_DISAGREEMENT_BANDS = {
    "g0": (-0.90, 2.00),     # revenue growth: -90% .. +200%
    "mstar": (0.0, 1.00),    # terminal margin: a fraction
}
_POSITIONS = frozenset({"on_frontier", "off_frontier"})


def _reject_price_fields(raw: dict) -> tuple[dict, list[str]]:
    """Strip any top-level key that names a price/target/valuation quantity.
    Returns (clean_dict, [stripped_key_names]). The second invariant's
    enforcement point: a seat CANNOT emit a valuation number because the field
    carrying it is removed before we read anything."""
    if not isinstance(raw, dict):
        return {}, []
    clean: dict[str, Any] = {}
    stripped: list[str] = []
    for k, v in raw.items():
        if k in _ALLOWED_TOP_KEYS:
            clean[k] = v
            continue
        if _PRICE_KEY_RE.search(str(k)):
            stripped.append(str(k))
            continue
        # An unknown, non-price key — keep it under a namespaced bucket so it
        # can't masquerade as a first-class output but isn't silently lost.
        clean.setdefault("_extra", {})[str(k)] = v
    if stripped:
        log.warning("seat output stripped price-typed field(s): %s", stripped)
    return clean, stripped


# VALUE-level price scan for FREE-TEXT fields a seat emits (abstain_reason,
# rationale). The key-name firewall (_reject_price_fields) can't catch a price
# hiding inside a permitted free-text VALUE — e.g. abstain_reason="fair value is
# 250/share, abstaining". This scanner runs on the string content itself before
# it is persisted to the audit column. Mirrors the pack-leak-check / firewall
# vocabulary: dollar/FX amounts, price-target/objective/fair-value/intrinsic
# keywords paired with a number, and "N per share".
_TEXT_PRICE_PATTERNS = [
    re.compile(r"[\$€£¥]\s?\d"),                                   # $250, €182
    re.compile(r"\bUSD\s?\d", re.I), re.compile(r"\d[\d,\.]*\s?USD\b", re.I),
    re.compile(r"\b(?:price\s+target|target\s+price|fair\s+value|"
               r"intrinsic\s+value|objective)\b[^.?!]{0,40}?\d", re.I),
    re.compile(r"\d[^.?!]{0,20}?\b(?:price\s+target|fair\s+value|objective)\b", re.I),
    re.compile(r"\bworth\b[^.?!]{0,20}?\d", re.I),
    re.compile(r"\d[\d,\.]*\s*(?:/|per|a)\s*share\b", re.I),       # 250/share, 250 per share
    re.compile(r"\bvalued\s+at\b[^.?!]{0,20}?\d", re.I),
]


def _text_has_price(s: Any) -> bool:
    """True if a free-text string carries a price/target/valuation NUMBER."""
    if not s:
        return False
    txt = str(s)
    return any(p.search(txt) for p in _TEXT_PRICE_PATTERNS)


def _sanitize_free_text(s: Any, *, field: str = "text") -> Any:
    """Return the free-text value if it is price-clean, else a safe generic
    placeholder. Closes the no-emit-price invariant for persisted free-text
    (audit) columns like abstain_reason. Never raises."""
    try:
        if _text_has_price(s):
            log.warning("seat free-text field %r contained a price — redacted: %r",
                        field, str(s)[:120])
            return "[reason redacted: contained a price]"
    except Exception:
        return "[reason redacted: contained a price]"
    return s


# ---------------------------------------------------------------------------
# Normalizers — coerce a raw seat/LLM payload into the strict schema
# ---------------------------------------------------------------------------

def _coerce_notch_units(v: Any) -> int | None:
    """A notch delta must be an INTEGER count of 0.25σ units. Accept a number
    or a numeric string; round to the nearest integer notch; None if unusable."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return int(round(f))


def _normalize_notches(raw_notches: Any, vocab: str = "mc") -> list[dict]:
    """Coerce raw notches into [{driver, delta_sigma:int, direction, cited_claim_ids:[str]}].
    Drops anything without a valid driver or a zero delta. Price fields inside a
    notch object are ignored (a notch has no price slot)."""
    out: list[dict] = []
    if not isinstance(raw_notches, list):
        return out
    for n in raw_notches:
        if not isinstance(n, dict):
            continue
        driver = str(n.get("driver") or "").strip()
        if driver not in drivers_for(vocab):
            continue
        delta = _coerce_notch_units(n.get("delta_sigma"))
        if delta is None or delta == 0:
            continue
        cids = n.get("cited_claim_ids")
        if isinstance(cids, str):
            cids = [cids]
        cited = [str(c).strip() for c in (cids or []) if str(c).strip()]
        direction = str(n.get("direction") or "").strip().lower()
        if direction not in ("up", "down"):
            direction = "up" if delta > 0 else "down"
        # keep sign consistent with direction
        mag = abs(delta)
        delta = mag if direction == "up" else -mag
        out.append({
            "driver": driver,
            "delta_sigma": delta,
            "direction": direction,
            "cited_claim_ids": cited[:8],
        })
    return out


def _normalize_p_exceed(raw: Any, vocab: str = "mc") -> dict:
    """Per-driver probability the driver beats its prior, ∈ [0,1] at 1%
    granularity. Ignores non-driver keys and out-of-range values."""
    out: dict[str, float] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        driver = str(k).strip()
        if driver not in drivers_for(vocab):
            continue
        try:
            p = float(v)
        except (TypeError, ValueError):
            continue
        if p != p:
            continue
        # Accept a 0-1 fraction OR a 0-100 percentage. Disambiguate: a value
        # clearly above the probability range (>= 2) is a percentage → /100;
        # a slight overshoot in (1, 2) is float noise / an over-eager fraction
        # → clamp to 1.0. This avoids mis-reading 1.5 as "1.5%".
        if p >= 2.0:
            p = p / 100.0
        p = max(0.0, min(1.0, p))
        out[driver] = round(p, 2)
    return out


def _normalize_fundamental_path(raw: Any) -> list[dict]:
    """4-8 quarter path of RELATIVE/normalized quantiles. Each entry is
    {q:int, p10,p50,p90:float} where the values are growth-relative (e.g.
    y/y growth, or a normalized index), NEVER a dollar. Any absolute-looking
    value is still accepted as a NUMBER (it is dimensionless here by contract),
    but the field NAMES can never be a price — there is no price slot."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for i, e in enumerate(raw[:_PATH_MAX_Q]):
        if not isinstance(e, dict):
            continue
        # `q` is a quarter INDEX (1..8). A source (an LLM seat, or a consensus
        # period) may hand back a period LABEL ("Q1 FY2027 (May 2026)") instead
        # of an int — coerce safely, falling back to the position index rather
        # than crashing the whole run on int("Q1 FY2027 …").
        try:
            q = int(e.get("q"))
        except (TypeError, ValueError):
            q = i + 1
        entry: dict[str, Any] = {"q": q}
        got = False
        for key in ("p10", "p50", "p90"):
            v = e.get(key)
            try:
                if v is not None:
                    entry[key] = round(float(v), 4)
                    got = True
            except (TypeError, ValueError):
                continue
        if got:
            out.append(entry)
    return out[:_PATH_MAX_Q]


def _normalize_falsifiers(raw: Any) -> list[dict]:
    """Candidate falsifiers {metric, threshold, deadline}. metric is a label,
    threshold a number-or-string, deadline a date-ish string. No price slot."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for f in raw[:8]:
        if not isinstance(f, dict):
            continue
        metric = str(f.get("metric") or "").strip()
        if not metric:
            continue
        out.append({
            "metric": metric[:80],
            "threshold": f.get("threshold"),
            "deadline": (str(f.get("deadline"))[:40] if f.get("deadline") else None),
        })
    return out


# ---------------------------------------------------------------------------
def normalize_position(raw: Any, claims_by_id: dict[str, dict]) -> tuple[Any, Any]:
    """Validate a declared position and its disagreement block.

    Returns (position, disagreement). Deterministic: an invalid declaration is
    DROPPED, never repaired and never re-prompted -- the same contract the notch
    validator follows.

    The asymmetry is deliberate. `on_frontier` is a claim that the trajectory is
    reachable, and needs nothing beyond the notches that place the point.
    `off_frontier` is a claim that it is NOT, which is the more consequential
    statement and the one the product publishes as a headline, so it carries the
    burden: a driver the inversion solves for, a value in the right units, a
    reason citing the base rate, and at least one licensed claim behind it.

    An off_frontier that fails any of those returns (None, None) -- NOT
    ("on_frontier", None). A declaration that failed to justify itself is not
    evidence that the seat agreed with the price.
    """
    if not isinstance(raw, dict):
        return None, None
    pos = raw.get("position")
    pos = pos.strip().lower() if isinstance(pos, str) else None
    if pos not in _POSITIONS:
        return None, None
    if pos == "on_frontier":
        return pos, None

    d = raw.get("disagreement")
    if not isinstance(d, dict):
        log.info("seat declared off_frontier with no disagreement block — dropped")
        return None, None

    driver = d.get("driver")
    if driver not in _DISAGREEMENT_DRIVERS:
        log.info("off_frontier driver %r not solvable — dropped", driver)
        return None, None

    try:
        val = float(d.get("our_value"))
    except (TypeError, ValueError):
        return None, None
    lo, hi = _DISAGREEMENT_BANDS[driver]
    if not (lo <= val <= hi):
        log.warning("off_frontier our_value %r outside the %s band %s — dropped "
                    "(a per-share number in a rate field is the usual cause)",
                    val, driver, (lo, hi))
        return None, None

    raw_why = d.get("why_unreachable")
    why = _sanitize_free_text(raw_why, field="why_unreachable")
    if not why or not str(why).strip():
        return None, None
    # Redaction is not a justification. `_sanitize_free_text` returns a
    # placeholder rather than dropping, which is right for an audit column like
    # abstain_reason but wrong here: this text IS the reason the trajectory is
    # unreachable, and if it carried a price the seat was reasoning about a
    # number the price-blind pack never gave it. Publishing an off-frontier
    # headline backed by "[reason redacted]" would be worse than publishing
    # nothing, so the position goes.
    if why != raw_why:
        log.warning("off_frontier reason was redacted (contained a price) — "
                    "position dropped rather than published unjustified")
        return None, None

    cited = [c for c in (d.get("cited_claim_ids") or []) if c in claims_by_id]
    if not cited:
        log.info("off_frontier cited no licensed claim — dropped")
        return None, None

    return pos, {
        "driver": driver,
        "our_value": val,
        "why_unreachable": why,
        "cited_claim_ids": cited[:8],
    }


# THE DETERMINISTIC VALIDATOR — clip over-cap, drop uncited (not a retry)
# ---------------------------------------------------------------------------

def validate_notches(notches: list[dict], claims_by_id: dict[str, dict]) -> tuple[list[dict], int, int]:
    """The load-bearing tier-cap enforcement.

      - CLIP a notch whose |delta_sigma| exceeds the tier cap of its
        HIGHEST-tier cited claim (A=4 > B=2 > C=1). Clipping preserves sign +
        direction, just bounds magnitude. Also clip to the absolute cap.
      - DROP a notch that cites NO valid claim_id, or whose every cited id is
        not in THIS symbol's evidence_claims (`claims_by_id`).

    Deterministic. Logged. NEVER re-prompts. Returns
    (validated_notches, clipped_count, dropped_count).
    """
    validated: list[dict] = []
    clipped = dropped = 0
    for n in notches:
        cited = [c for c in (n.get("cited_claim_ids") or []) if c in claims_by_id]
        if not cited:
            # No valid citation → the claim vocabulary is the ONLY licence to
            # move a driver. Uncited notch is dropped.
            dropped += 1
            log.warning(
                "seat notch DROPPED (no valid claim_id): driver=%s delta=%s cited=%s",
                n.get("driver"), n.get("delta_sigma"), n.get("cited_claim_ids"))
            continue
        # The cap is the MAX cap among cited claims (best evidence wins), but
        # never above the absolute cap.
        caps = []
        for cid in cited:
            claim = claims_by_id.get(cid) or {}
            tier = str(claim.get("tier") or "C")
            caps.append(int(claim.get("notch_cap") or _TIER_NOTCH_CAP.get(tier, 1)))
        cap = min(_ABS_NOTCH_CAP, max(caps) if caps else 1)
        delta = int(n.get("delta_sigma") or 0)
        mag = abs(delta)
        if mag > cap:
            clipped += 1
            log.warning(
                "seat notch CLIPPED: driver=%s |delta|=%d > cap=%d (tiers via %s)",
                n.get("driver"), mag, cap, cited)
            mag = cap
        if mag == 0:
            dropped += 1
            continue
        direction = n.get("direction") or ("up" if delta >= 0 else "down")
        validated.append({
            "driver": n["driver"],
            "delta_sigma": mag if direction == "up" else -mag,
            "direction": direction,
            "cited_claim_ids": cited[:8],
        })
    return validated, clipped, dropped


def _finalize_seat_output(out: dict, claims_by_id: dict[str, dict]) -> dict:
    """Run the deterministic validator over a normalized seat output + the
    price-field assertion. Idempotent + safe to call on deterministic seats
    (they cite no claims, so their notches survive ONLY if uncited-notches are
    allowed — see below)."""
    # Deterministic seats cite no claim (they don't reference the evidence
    # vocabulary) — their notches are anchored in market data, not filings, so
    # they are exempt from the citation requirement. We mark them so the
    # validator doesn't drop them.
    if out.get("seat_kind") == "deterministic":
        # deterministic notches: only enforce the ABSOLUTE cap; no citation
        # requirement (they don't cite the claim vocabulary).
        clipped = 0
        val: list[dict] = []
        for n in out.get("notches") or []:
            delta = int(n.get("delta_sigma") or 0)
            mag = abs(delta)
            if mag > _ABS_NOTCH_CAP:
                clipped += 1
                mag = _ABS_NOTCH_CAP
            if mag == 0:
                continue
            direction = n.get("direction") or ("up" if delta >= 0 else "down")
            val.append({
                "driver": n["driver"],
                "delta_sigma": mag if direction == "up" else -mag,
                "direction": direction,
                "cited_claim_ids": [],
            })
        out["notches"] = val
        out["clipped_count"] = clipped
        out["dropped_count"] = 0
    else:
        val, clipped, dropped = validate_notches(out.get("notches") or [], claims_by_id)
        out["notches"] = val
        out["clipped_count"] = clipped
        out["dropped_count"] = dropped
    # Final price-field firewall — DEFENSIVELY STRIP (never raise) any residual
    # price-typed key so the invariant holds even under `python -O` (which drops
    # asserts) and the engine contract (never raise) is honoured. This should be
    # a no-op — _reject_price_fields already ran on the LLM path — but it is the
    # last line of the "no seat can emit a price" guarantee.
    for k in _price_keys(out):
        out.pop(k, None)
        log.error("seat output STRIPPED residual price-typed key %r from %s",
                  k, out.get("seat_id"))
    return out


def _price_keys(out: dict) -> list[str]:
    """The residual top-level price-named keys in a finalized output (should be
    empty). Excludes the known-good schema keys."""
    if not isinstance(out, dict):
        return []
    known = {
        "ok", "seat_id", "seat_kind", "model_id", "abstained", "abstain_reason",
        "notches", "p_exceed", "fundamental_path", "falsifiers",
        "clipped_count", "dropped_count", "_diag", "_extra", "rationale",
    }
    return [k for k in out.keys()
            if k not in known and _PRICE_KEY_RE.search(str(k))]


def _has_price_field(out: dict) -> bool:
    """True if any TOP-LEVEL key in the finalized output names a price/target/
    valuation quantity — the testable invariant. The known-good schema keys are
    never price-named, so this only fires if a price key slipped past
    _reject_price_fields (and _finalize_seat_output would then strip it)."""
    return bool(_price_keys(out))


# ---------------------------------------------------------------------------
# Blind-pack context → prompt (LLM seats). The pack + claims are the ONLY input.
# ---------------------------------------------------------------------------

def _pack_context_str(pack: dict, claims: list[dict]) -> str:
    """Render the BLIND pack + tiered claims into the seat prompt body. This is
    the ONLY thing an LLM seat sees — no spot, no PT, no rating, no verdict.
    Claims are listed with their claim_id + tier + notch_cap so the seat can
    cite them; a notch on a driver is ONLY licensed by citing a claim."""
    ev = (pack or {}).get("evidence") or {}
    lines: list[str] = []
    lines.append(f"COMPANY: {pack.get('symbol', '?')}"
                 + (f" — {ev.get('sector')}" if ev.get("sector") else ""))
    if ev.get("name"):
        lines.append(f"NAME: {ev['name']}")

    # Blind-safe structured fundamentals (ratios / growth / margins only).
    fnd = ev.get("fundamentals") or {}
    gmh = ev.get("growth_margin_history") or {}
    cg = ev.get("consensus_growth") or {}
    if fnd:
        lines.append("FUNDAMENTAL QUALITY (ratios/scores, no prices): "
                     + json.dumps(fnd, default=str))
    if gmh:
        lines.append("GROWTH / MARGIN HISTORY (rates/ratios): "
                     + json.dumps(gmh, default=str))
    if cg:
        lines.append("CONSENSUS GROWTH / REVISION SIGNALS (no dollar estimates): "
                     + json.dumps(cg, default=str))
    segs = ev.get("segments") or []
    if segs:
        lines.append("SEGMENT MIX (revenue fractions + margins): "
                     + json.dumps(segs[:12], default=str))
    gtr = ev.get("guidance_track_record") or {}
    if gtr:
        lines.append("GUIDANCE TRACK RECORD (beat/met/miss credibility): "
                     + json.dumps(gtr, default=str))

    # Dated evidence snippets (already price-scrubbed + leak-checked).
    snippets = ev.get("snippets") or []
    if snippets:
        lines.append("\nDATED EVIDENCE SNIPPETS:")
        for s in snippets[:12]:
            if not isinstance(s, dict):
                continue
            dt = s.get("published_at") or "undated"
            src = s.get("source") or ""
            title = s.get("title") or ""
            body = (s.get("text") or "")[:500]
            lines.append(f"  [{dt} · {src}] {title}\n    {body}")

    # The citable claim vocabulary.
    lines.append("\nCITABLE EVIDENCE CLAIMS (cite claim_id to license a notch; "
                 "the claim's tier CAPS the notch magnitude — A≤4, B≤2, C≤1 in "
                 "0.25σ units):")
    if not claims:
        lines.append("  (none — you may not move any driver; return no notches)")
    for c in claims[:60]:
        cid = c.get("claim_id")
        tier = c.get("tier")
        cap = c.get("notch_cap")
        drv = c.get("driver") or "—"
        pol = c.get("polarity") or ""
        txt = (c.get("claim_text") or "")[:180]
        lines.append(f"  · id={cid} tier={tier} cap=±{cap} driver={drv} "
                     f"polarity={pol} :: {txt}")

    return "\n".join(lines)


_SEAT_SCHEMA = {
    "notches": ("list of {driver, delta_sigma, direction, cited_claim_ids} — "
                "driver ∈ (growth_y1|growth_2_5|margin|terminal); delta_sigma is "
                "an INTEGER count of 0.25σ notches (tier-capped: A≤4,B≤2,C≤1); "
                "direction ∈ (up|down); cited_claim_ids is a list of claim_id "
                "strings that license this notch. NO price/dollar/target field."),
    "p_exceed": ("object {growth_y1, growth_2_5, margin, terminal} of probabilities "
                 "(0-1) that each driver BEATS its base-rate prior. Omit a driver "
                 "you have no view on. NO prices."),
    "fundamental_path": ("list of {q, p10, p50, p90} for 4-8 forward QUARTERS — "
                         "RELATIVE/normalized values (e.g. y/y revenue growth %), "
                         "NEVER a dollar amount or price."),
    "falsifiers": ("list of {metric, threshold, deadline} — observable checks that "
                   "would DISPROVE your view. metric is a label, threshold a number "
                   "or level, deadline a date. NO price targets."),
}


# The shared price-blind CONTRACT prepended to every LLM seat's system prompt.
_BLIND_CONTRACT = """You are a PRICE-BLIND evidence grader. You have been given
ONLY forward-looking fundamental evidence about a company — deliberately NO
stock price, NO analyst price target, NO rating, NO prior verdict, NO market
cap. You must NOT ask for, infer, guess, or state any such value. If you
mention or imply a price, target, fair value, or upside, you have FAILED.

Your job is narrow: express how the EVIDENCE should shift four fundamental
drivers relative to their base-rate priors, as small tier-capped NOTCHES
(0.25σ units), and how confident you are that each driver beats its prior.

The four drivers:
  growth_y1    — next-twelve-months revenue growth
  growth_2_5   — years 2-5 revenue growth (durability of the growth rate)
  margin       — steady-state operating margin
  terminal     — terminal (steady-state) growth

RULES:
  - A notch on a driver is LICENSED ONLY by citing one or more claim_ids from
    the CITABLE EVIDENCE CLAIMS list. An uncited notch is discarded.
  - The cited claim's TIER caps the notch magnitude: A ≤ ±4, B ≤ ±2, C ≤ ±1
    (in 0.25σ units). Do not exceed the cap of your best cited claim.
  - Terminal growth is high-inertia — move it rarely and only on strong,
    durable evidence.
  - Falsifier thresholds must be FUNDAMENTAL (a revenue/margin/unit-economics
    magnitude or a %), NEVER a stock price, price target, or per-share value.
  - Output ONLY the structured fields. Emit NO dollar amount, price, target,
    multiple-implied price, or upside percentage anywhere."""

_PERSONA_PERSISTENCE = """
YOUR LENS — DURABILITY. You weight PERSISTENCE: moats, recurring revenue,
pricing power, secular demand, structural cost advantage, high switching costs.
When the evidence shows a durable driver, you are willing to let a strong growth
or margin edge PERSIST into years 2-5 and terminal (within the tier caps). You
are skeptical of mean-reversion when a real structural advantage is documented.
You still obey every rule above — durability is a WEIGHTING, not a licence to
exceed a cap or move an uncited driver."""

_PERSONA_FADE = """
YOUR LENS — MEAN-REVERSION. You weight FADE: competition arrives, high growth
decays toward the sector base rate, excess margins attract entrants, ROIC
reverts. You are skeptical that a current edge persists; absent hard evidence of
a durable moat you push years 2-5 growth and terminal toward the cohort prior
(smaller or negative notches on the medium/long-term drivers). You still obey
every rule above — fade is a WEIGHTING, not a licence to exceed a cap or move an
uncited driver."""

_PERSONA_OUTSIDE = """
YOUR LENS — THE OUTSIDE VIEW (reference class). You reason from BASE RATES and
reference classes, not the company's own story. Ask: for a company in this
sector, this size, this trailing-growth cohort, what is the typical forward
path? Anchor on the class; let the specific evidence move you only as far as its
tier licenses. You are deliberately CONSERVATIVE — most companies are ordinary;
extraordinary notches need extraordinary (Tier-A) evidence. You still obey every
rule above."""

_PERSONA_CROSS = """
YOUR LENS — INDEPENDENT SCRUTINY. Read the evidence fresh, from first
principles, without deferring to any narrative. Weigh the documented claims on
their merits, cite them explicitly, and size each notch to the strength and tier
of its evidence. You still obey every rule above — no prices, cite to license a
notch, respect the tier caps."""

_PERSONA_FRONTIER = """
YOUR LENS — THE INTEGRATIVE SENIOR GENERALIST. You are the seasoned reviewer who
weighs the FULL evidence set holistically rather than through any single frame.
The other graders each carry one bias — durability, mean-reversion, the outside
view, first-principles scrutiny. Your job is to hold all of those in view at
once and RESOLVE THE TENSIONS BETWEEN THE DRIVERS: when a persistence signal and
a fade signal both cite real evidence, decide which the weight of the record
actually supports rather than splitting the difference reflexively; when the
company story and the base rate disagree, judge which the documented claims make
more credible here. Reason across drivers, not driver-by-driver in isolation —
strong near-term growth that lacks a durability mechanism should not license a
terminal notch, and a margin edge only survives if the cost or pricing structure
behind it survives. Anchor extraordinary notches to Tier-A evidence and stay
deliberately calibrated: most companies are ordinary, and your edge is judgment,
not conviction. Do NOT anchor on any one persona's default — synthesize. You
still obey every rule above — no prices, cite to license a notch, respect the
tier caps, and move terminal only on strong durable evidence."""


# ---------------------------------------------------------------------------
# LLM seat runner — ONE schema-enforced structured completion, NO tool loop
# ---------------------------------------------------------------------------

def _run_llm_seat(*, seat_id: str, provider: str, model: str, persona: str,
                  pack: dict, claims: list[dict],
                  claims_by_id: dict[str, dict]) -> dict:
    """Run one LLM grader seat: a SINGLE schema-enforced structured completion
    over the blind pack + claims. No tool loop, no retries. Returns the
    validated seat-output dict. Never raises."""
    seat_kind = "llm"
    out = _empty_seat_output(seat_id, seat_kind, model_id=model)
    system = _BLIND_CONTRACT + "\n" + persona
    user = (
        _pack_context_str(pack, claims)
        + "\n\nGrade the evidence. Return ONLY the structured fields — notches "
          "(each citing claim_ids), p_exceed, fundamental_path, falsifiers. "
          "Emit no price, target, or valuation number anywhere."
    )
    try:
        if provider == "anthropic":
            from ...integrations.openai_llm import _call_claude
            raw = _call_claude(system, user, _SEAT_SCHEMA, model)
        elif provider == "openai":
            from ...integrations.openai_llm import _call_openai
            raw = _call_openai(system, user, _SEAT_SCHEMA, model)
        else:
            return {**out, "abstained": True, "abstain_reason": f"unknown_provider:{provider}"}
    except Exception as e:
        log.warning("_run_llm_seat(%s) LLM call failed: %s", seat_id, e)
        return {**out, "abstained": True, "abstain_reason": "llm_unavailable"}

    if not isinstance(raw, dict):
        return {**out, "abstained": True, "abstain_reason": "no_structured_output"}

    # FIREWALL: strip any price-typed key BEFORE reading anything.
    clean, _stripped = _reject_price_fields(raw)
    out["notches"] = _normalize_notches(clean.get("notches"))
    out["p_exceed"] = _normalize_p_exceed(clean.get("p_exceed"))
    out["fundamental_path"] = _normalize_fundamental_path(clean.get("fundamental_path"))
    out["falsifiers"] = _normalize_falsifiers(clean.get("falsifiers"))
    if clean.get("abstained"):
        out["abstained"] = True
        # Sanitize the model-authored reason at the emit point (value-level price
        # scan) so the in-memory output — not just the persisted row — is clean.
        out["abstain_reason"] = _sanitize_free_text(
            str(clean.get("abstain_reason") or "seat_abstained")[:120],
            field="abstain_reason")
    return _finalize_seat_output(out, claims_by_id)


# ---------------------------------------------------------------------------
# Deterministic seats
# ---------------------------------------------------------------------------

def _seat_as_of(as_of: Any) -> datetime:
    """Resolve a deterministic seat's read timestamp. `as_of` is the PR-5.2 PIT
    anchor (a date/ISO string) or None → now. Always returns a real datetime so
    consensus_snapshot's `period_end > _day_start(as_of)` filter has a valid
    bound (a None sentinel would lexically drop every forward period)."""
    if as_of is None:
        return datetime.now(timezone.utc)
    try:
        from . import common as xcommon
        dt = xcommon._to_dt(as_of)
        return dt if dt is not None else datetime.now(timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)


def _notch(driver: str, delta: int, *, cited: list[str] | None = None) -> dict:
    d = int(delta)
    direction = "up" if d >= 0 else "down"
    return {"driver": driver, "delta_sigma": d, "direction": direction,
            "cited_claim_ids": list(cited or [])}


def _seat_naive() -> dict:
    """No-change baseline: no notches, p_exceed = 0.50 on every driver. The
    honest 'the base rate is my forecast' seat — a scoreable floor."""
    out = _empty_seat_output("seat_naive", "deterministic")
    out["p_exceed"] = {d: 0.50 for d in DRIVERS}
    return out


def _consensus_growth_ref(basis: str | None) -> tuple[float, float]:
    """The (reference, half-band) for the consensus-seat's decisive growth notch,
    BASIS-AWARE. A YoY revenue-growth read needs a higher reference + wider band
    than an EPS read so typical large-cap growth casts the neutral 0.50 vote
    rather than a permanent +1. Env-overridable.

    revenue: ref 0.10, band 0.07 → decisive only if YoY rev growth >17% or <3%.
    eps:     ref 0.10, band 0.08 (EPS is noisier → a wider dead-band)."""
    if basis == "revenue":
        try:
            ref = float(os.getenv("XE_CONSENSUS_REV_REF", "0.10"))
            band = float(os.getenv("XE_CONSENSUS_REV_BAND", "0.07"))
        except ValueError:
            ref, band = 0.10, 0.07
    else:
        try:
            ref = float(os.getenv("XE_CONSENSUS_EPS_REF", "0.10"))
            band = float(os.getenv("XE_CONSENSUS_EPS_BAND", "0.08"))
        except ValueError:
            ref, band = 0.10, 0.08
    return ref, band


def _fwd_growth_rate(periods: list[dict], key: str) -> float | None:
    """A blind-safe forward growth rate (a %) from the consensus forward periods.

    `periods` is period_end-ASC. FMP forward estimates are QUARTERLY, so the
    growth of interest is YEAR-over-year: the ~4-quarters-out estimate vs the
    front. To stay robust to a missing/None estimate mid-series (which would
    compress the list and mis-date a positional index-4 lookup), we anchor the
    'year ahead' by the number of REAL periods carrying this key: with >=5 such
    periods we compare the 5th to the 1st (a ~1-year span at quarterly cadence);
    with 2-4 we anchor first→last. The value is a growth RATE (dimensionless) —
    never the dollar estimate itself, so it stays price-blind.

    Non-contiguity note: consensus_snapshot only guarantees eps_est_mean is
    non-null, so a revenue call can see fewer real revenue periods than eps ones.
    We build the value list from ONLY the periods that carry THIS key, so the
    index is always relative to real data for this metric (never a positional
    4 into a list padded by the other metric's periods)."""
    vals: list[float] = []
    for p in periods:
        v = p.get(key)
        if v is not None:
            try:
                vals.append(float(v))
            except (TypeError, ValueError):
                continue
    if len(vals) < 2 or vals[0] == 0:
        return None
    # year-ahead index: the 5th real period (idx 4) ≈ 1 year out at quarterly
    # cadence, else the last available period. Because `vals` is built only from
    # periods carrying THIS key, idx 4 is the 5th real observation of THIS metric.
    idx = 4 if len(vals) >= 5 else (len(vals) - 1)
    denom = abs(vals[0])
    if denom == 0:
        return None
    return (vals[idx] - vals[0]) / denom


def _seat_consensus_implied(conn, symbol: str, region: str,
                            as_of: Any = None) -> dict:
    """From consensus_estimates forward growth vs a neutral reference: a small
    notch on growth_y1 in the direction consensus leans, plus a p_exceed. Blind:
    uses GROWTH (a %), never the dollar EPS/revenue estimate.

    Prefers REVENUE growth (less noisy than EPS; unaffected by buyback-driven
    per-share effects), falling back to EPS growth. Reads the PIT snapshot at
    `as_of` (the PR-5.2 anchor) or now — passing an explicit real timestamp is
    required (a None sentinel would lexically drop every forward period), so the
    anchor path passes anchor_date, the live path passes now."""
    out = _empty_seat_output("seat_consensus_implied", "deterministic")
    at = _seat_as_of(as_of)
    try:
        from . import common as xcommon
        snap = xcommon.consensus_snapshot(conn, symbol, region, as_of=at)
    except Exception as e:
        log.debug("seat_consensus_implied(%s) snapshot failed: %s", symbol, e)
        snap = {}
    periods = (snap or {}).get("eps_forward_periods") or []
    # Prefer revenue growth (blind %), fall back to EPS growth.
    rev_growth = _fwd_growth_rate(periods, "rev_est_mean")
    eps_growth = _fwd_growth_rate(periods, "eps_est_mean")
    ntm_growth = rev_growth if rev_growth is not None else eps_growth
    growth_basis = "revenue" if rev_growth is not None else (
        "eps" if eps_growth is not None else None)
    # Revision momentum: a directional tilt on growth_y1 (also needs a real as_of).
    rev = None
    try:
        from . import common as xcommon
        rev = xcommon.revision_momentum_90d(conn, symbol, region, as_of=at)
    except Exception:
        rev = None

    notches: list[dict] = []
    # Collect each signal's p_exceed vote for growth_y1, then COMBINE them
    # (don't let the later signal overwrite the earlier one — two corroborating
    # bullish signals should raise conviction, not discard the first).
    p_votes: list[float] = []
    p_exceed: dict[str, float] = {}
    # Growth vs a BASIS-AWARE neutral reference (blind, no cohort dollar):
    # decisive only. The growth figure is a YEAR-over-year rate; a fixed 0.08
    # ±0.05 band (tuned for the old quarter-over-quarter delta) would trip the
    # bull branch for nearly every covered name on YoY revenue (most large caps
    # grow >13% YoY), collapsing the seat to a permanent +1 vote. Use a higher
    # reference + a WIDER decisive band so only genuinely high/low growth moves a
    # notch and typical growth casts the informative 0.50 "no edge" vote.
    if ntm_growth is not None:
        ref, band = _consensus_growth_ref(growth_basis)
        if ntm_growth >= ref + band:
            notches.append(_notch("growth_y1", 1))
            p_votes.append(0.58)
        elif ntm_growth <= ref - band:
            notches.append(_notch("growth_y1", -1))
            p_votes.append(0.42)
        else:
            # covered name, growth near the neutral reference → an informative
            # "no directional edge" vote (0.50), NOT an abstain. This keeps the
            # seat present in the ensemble for factor-neutral mega-caps.
            p_votes.append(0.50)
    # Revision momentum reinforces direction (max ±1 more notch).
    if rev is not None and abs(rev) >= 0.03:
        add = 1 if rev > 0 else -1
        notches.append(_notch("growth_y1", add))
        p_votes.append(0.60 if add > 0 else 0.40)
    # Deterministic combine of the votes: additive around 0.50 so two
    # corroborating signals push p_exceed MORE extreme than either alone
    # (e.g. 0.58 + 0.60 → 0.5 + 0.08 + 0.10 = 0.68), then clamp to (0.02, 0.98).
    if p_votes:
        combined = 0.50 + sum(v - 0.50 for v in p_votes)
        p_exceed["growth_y1"] = round(max(0.02, min(0.98, combined)), 2)
    if not notches and not p_exceed:
        # Truly no forward estimates for this name — a genuine no-data abstain.
        return {**out, "abstained": True, "abstain_reason": "no_consensus"}
    out["notches"] = notches
    out["p_exceed"] = p_exceed
    out["_diag"] = {"fwd_growth": ntm_growth, "growth_basis": growth_basis,
                    "rev_growth": rev_growth, "eps_growth": eps_growth,
                    "revision_momentum_90d": rev, "n_periods": len(periods)}
    return out


def _seat_options_implied(symbol: str, region: str) -> dict:
    """Delegates to options_implied.compute_options_implied_seat (implied move +
    skew). Abstains cleanly with no chain."""
    try:
        from .options_implied import compute_options_implied_seat
        return compute_options_implied_seat(symbol, region)
    except Exception as e:
        log.debug("seat_options_implied(%s) failed: %s", symbol, e)
        out = _empty_seat_output("options_implied", "deterministic")
        return {**out, "abstained": True, "abstain_reason": "options_error"}


def _seat_scenario_prior(conn, symbol: str) -> dict:
    """The scenario_prior per-symbol baseline as a BINDING seat: its
    center_score → a growth_y1 tilt, its bull/base/bear → a p_exceed on
    growth_y1. Deterministic. Abstains when the prior can't be computed."""
    out = _empty_seat_output("seat_scenario_prior", "deterministic")
    try:
        from ..scenario_prior import compute_per_symbol_prior
        prior = compute_per_symbol_prior(symbol, conn=conn)
    except Exception as e:
        log.debug("seat_scenario_prior(%s) failed: %s", symbol, e)
        prior = None
    if not isinstance(prior, dict):
        return {**out, "abstained": True, "abstain_reason": "no_scenario_prior"}
    center = prior.get("center_score")
    bull = prior.get("bull")
    bear = prior.get("bear")
    notches: list[dict] = []
    p_exceed: dict[str, float] = {}
    if center is not None:
        try:
            c = float(center)
            if c >= 0.15:
                notches.append(_notch("growth_y1", 1))
            elif c <= -0.15:
                notches.append(_notch("growth_y1", -1))
        except (TypeError, ValueError):
            pass
    # bull vs bear → directional probability on growth_y1
    if bull is not None and bear is not None:
        try:
            b, be = float(bull), float(bear)
            denom = b + be
            if denom > 0:
                p_exceed["growth_y1"] = round(max(0.0, min(1.0, b / denom)), 2)
        except (TypeError, ValueError):
            pass
    if not notches and not p_exceed:
        return {**out, "abstained": True, "abstain_reason": "flat_scenario_prior"}
    out["notches"] = notches
    out["p_exceed"] = p_exceed
    out["_diag"] = {"center_score": center, "bull": bull, "bear": bear}
    return out


def _seat_factor_momentum(conn, symbol: str, as_of: Any = None) -> dict:
    """From the screener z-scores (score_growth, score_momentum, score_quality —
    sector-neutral z-scores, NOT 0-1): a growth_y1 + margin tilt. A z ≥ +1 →
    +1 notch, z ≤ -1 → -1 notch. Deterministic, blind (z-scores carry no price).

    `as_of` (the PR-5.2 PIT anchor) filters to the latest screener row ON OR
    BEFORE the anchor; None = latest (live, unchanged)."""
    out = _empty_seat_output("seat_factor_momentum", "deterministic")
    scores: dict[str, float] = {}
    have_row = False
    # Savepoint-wrap the leaf read: screen_results is a legacy runtime-created
    # table (no migration) so it may be absent on a fresh DB; on Postgres a bare
    # missing-relation error would poison the shared transaction.
    pit_clause = ""
    params: dict[str, Any] = {"s": symbol.upper()}
    if as_of is not None:
        from . import common as xcommon
        pit_clause = " AND run_ts <= :aof"
        params["aof"] = xcommon._day_end(as_of)
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT score_growth, score_momentum, score_quality "
                "FROM screen_results WHERE symbol = :s" + pit_clause + " "
                "ORDER BY run_ts DESC LIMIT 1"
            ), params).fetchone()
        if row:
            have_row = True
            for i, k in enumerate(("score_growth", "score_momentum", "score_quality")):
                if row[i] is not None:
                    try:
                        scores[k] = float(row[i])
                    except (TypeError, ValueError):
                        pass
    except Exception as e:
        log.debug("seat_factor_momentum(%s) read failed: %s", symbol, e)

    if not have_row:
        # No screener row at all → genuine no-data abstain.
        return {**out, "abstained": True, "abstain_reason": "no_screen_scores"}

    notches: list[dict] = []
    p_exceed: dict[str, float] = {}

    def _z_notch(z: float) -> int:
        if z >= 1.0:
            return 1
        if z <= -1.0:
            return -1
        return 0

    g = scores.get("score_growth")
    m = scores.get("score_momentum")
    q = scores.get("score_quality")
    if g is not None:
        n = _z_notch(g)
        if n:
            notches.append(_notch("growth_y1", n))
            p_exceed["growth_y1"] = 0.58 if n > 0 else 0.42
    # momentum reinforces growth_y1 (near-dated)
    if m is not None:
        n = _z_notch(m)
        if n:
            notches.append(_notch("growth_y1", n))
    if q is not None:
        n = _z_notch(q)
        if n:
            notches.append(_notch("margin", n))
            p_exceed["margin"] = 0.57 if n > 0 else 0.43
    if not notches and not p_exceed:
        # We HAVE screener scores but the name is factor-neutral (near the sector
        # mean) — an informative "no factor edge" read, NOT missing data. Emit a
        # neutral p_exceed so the seat stays in the ensemble for mega-caps, but
        # ONLY on a driver we actually have a factor for: growth_y1 requires a
        # growth/momentum score; margin requires a quality score. Don't cast a
        # growth_y1 vote off a quality-only row (a no-data vote on the wrong
        # driver would dilute other seats' growth conviction).
        neutral: dict[str, float] = {}
        if g is not None or m is not None:
            neutral["growth_y1"] = 0.50
        if q is not None:
            neutral["margin"] = 0.50
        if neutral:
            out["p_exceed"] = neutral
            out["_diag"] = {**scores, "note": "factor_neutral_no_edge"}
            return out
        return {**out, "abstained": True, "abstain_reason": "flat_factors"}
    out["notches"] = notches
    out["p_exceed"] = p_exceed
    out["_diag"] = scores
    return out


# ---------------------------------------------------------------------------
# Per-symbol orchestration: build pack → guard → run all seats
# ---------------------------------------------------------------------------

def _seat_specs() -> list[dict]:
    """The LLM seat roster (persona + provider + model). Deterministic seats are
    dispatched separately (they need conn / symbol, not the pack)."""
    specs = [
        {"seat_id": "seat_sonnet_persistence", "provider": "anthropic",
         "model": _sonnet_model(), "persona": _PERSONA_PERSISTENCE},
        {"seat_id": "seat_sonnet_fade", "provider": "anthropic",
         "model": _sonnet_model(), "persona": _PERSONA_FADE},
        {"seat_id": "seat_haiku_outsideview", "provider": "anthropic",
         "model": _haiku_model(), "persona": _PERSONA_OUTSIDE},
        {"seat_id": "seat_cross_family", "provider": "openai",
         "model": _cross_model(), "persona": _PERSONA_CROSS},
    ]
    # ADDITIVE, SHADOWING 5th seat — appended ONLY when the flag is on. The
    # frontier seat never replaces one of the base 4; the roster is the 4 base
    # seats by default and becomes 5 when XE_SEAT_FRONTIER_ENABLED is set.
    if _frontier_enabled():
        specs.append(
            {"seat_id": "seat_frontier_integrative", "provider": "anthropic",
             "model": _frontier_model(), "persona": _PERSONA_FRONTIER}
        )
    return specs


def run_seats_for_symbol(
    symbol: str, region: str = "us", *,
    conn: Any = None, as_of: Any = None, run_llm: bool = True,
) -> dict:
    """Run ALL seats (LLM + deterministic) for one symbol on ONE blind pack.

    Steps:
      1. build_pack(symbol, blind=True)  — the price-blind evidence
      2. pack_leak_check.guard_pack_for_seats — the Haiku backstop redacts any
         residual price BEFORE any LLM seat consumes the pack
      3. type_claims(symbol) — the tiered citable claim vocabulary
      4. run each LLM seat (single completion) + each deterministic seat
      5. the deterministic validator clips/drops notches per seat

    Returns:
      {
        "ok": bool, "symbol", "region", "run_ts",
        "pack_content_hash": str | None,
        "leak_check": {...},
        "seats": [ seat_output, ... ],
        "n_seats": int, "n_abstained": int,
      }
    Never raises. When run_llm is False, only the deterministic seats run
    (cheap; used by tests + a no-LLM smoke path).
    """
    sym = (symbol or "").strip().upper()
    run_ts = datetime.now(timezone.utc).isoformat()
    result = {"ok": True, "symbol": sym, "region": region, "run_ts": run_ts,
              "pack_content_hash": None, "leak_check": None,
              "seats": [], "n_seats": 0, "n_abstained": 0}
    if not sym:
        return {**result, "ok": False}

    owns_conn = conn is None
    try:
        if owns_conn:
            conn = get_engine().connect()
    except Exception as e:
        log.debug("run_seats_for_symbol(%s) connect failed: %s", sym, e)
        return {**result, "ok": False}

    try:
        # 1. blind pack
        from ..quant_briefing import build_pack
        pack = build_pack(sym, region, blind=True, as_of=as_of, conn=conn)
        if not pack.get("ok"):
            return {**result, "ok": False, "reason": "pack_build_failed"}
        result["pack_content_hash"] = pack.get("content_hash")

        # 2. leak-check backstop → guarded (possibly redacted) pack
        guarded_pack = pack
        leak_check = None
        abstain_llm = False
        if run_llm:
            try:
                from .pack_leak_check import guard_pack_for_seats
                g = guard_pack_for_seats(pack)
                guarded_pack = g.get("pack") or pack
                leak_check = g.get("leak_check")
                abstain_llm = bool(g.get("abstain_recommended"))
            except Exception as e:
                log.warning("run_seats_for_symbol(%s) leak-check failed: %s", sym, e)
        result["leak_check"] = leak_check

        # 3. claims (the citable vocabulary)
        claims: list[dict] = []
        claims_by_id: dict[str, dict] = {}
        try:
            from .claim_typer import type_claims
            ct = type_claims(sym, region, conn=conn)
            claims = ct.get("claims") or []
            claims_by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}
        except Exception as e:
            log.debug("run_seats_for_symbol(%s) claims failed: %s", sym, e)

        seats: list[dict] = []

        # 4a. LLM seats (single completion each; no tool loop; independent)
        # Each seat is INDIVIDUALLY contained — one seat raising must abstain
        # only itself, never kill the whole run (the seats are independent).
        if run_llm:
            for spec in _seat_specs():
                if abstain_llm:
                    o = _empty_seat_output(spec["seat_id"], "llm", model_id=spec["model"])
                    seats.append({**o, "abstained": True,
                                  "abstain_reason": "pack_leak_abstain"})
                    continue
                try:
                    seats.append(_run_llm_seat(
                        seat_id=spec["seat_id"], provider=spec["provider"],
                        model=spec["model"], persona=spec["persona"],
                        pack=guarded_pack, claims=claims, claims_by_id=claims_by_id))
                except Exception as e:
                    log.warning("run_seats(%s) LLM seat %s failed: %s", sym, spec["seat_id"], e)
                    o = _empty_seat_output(spec["seat_id"], "llm", model_id=spec["model"])
                    seats.append({**o, "ok": False, "abstained": True,
                                  "abstain_reason": "seat_error"})

        # 4b. deterministic seats (pure; always run) — each contained so e.g. a
        # single bad consensus period label can't abort the batch.
        # `as_of` (the PR-5.2 PIT anchor) threads into the two seats that read a
        # dated table (consensus estimates, screener z-scores) so a point-in-time
        # run sees only data ≤ anchor. options_implied / scenario_prior read
        # current-only sources and are omitted from the PIT-clean read set (the
        # harness records them under the leakage report). None = now (live).
        det_specs = [
            ("seat_consensus_implied", lambda: _seat_consensus_implied(conn, sym, region, as_of=as_of)),
            ("options_implied", lambda: _seat_options_implied(sym, region)),
            ("seat_scenario_prior", lambda: _seat_scenario_prior(conn, sym)),
            ("seat_factor_momentum", lambda: _seat_factor_momentum(conn, sym, as_of=as_of)),
            ("seat_naive", lambda: _seat_naive()),
        ]
        for sid, fn in det_specs:
            try:
                o = fn()
            except Exception as e:
                log.warning("run_seats(%s) det seat %s failed: %s", sym, sid, e)
                o = {**_empty_seat_output(sid, "deterministic"), "ok": False,
                     "abstained": True, "abstain_reason": "seat_error"}
            seats.append(_finalize_seat_output(o, claims_by_id))

        result["seats"] = seats
        result["n_seats"] = len(seats)
        result["n_abstained"] = sum(1 for s in seats if s.get("abstained"))
        return result
    except Exception as e:
        log.warning("run_seats_for_symbol(%s) failed: %s", sym, e)
        return {**result, "ok": False, "error": str(e)}
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Persistence — one row per (symbol, region, run_ts, seat_id)
# ---------------------------------------------------------------------------

def _persist_seats(conn, symbol: str, region: str, run_ts: str,
                   pack_content_hash: str | None, seats: list[dict]) -> int:
    """Upsert seat outputs into forecast_seat_outputs. Each write is
    savepoint-wrapped so one bad row can't poison the batch on Postgres.
    NO price column exists — the schema itself forbids a valuation number.
    Returns the count written. Never raises past the caller."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    n = 0
    for s in seats:
        params = {
            "sym": symbol.upper(), "reg": region, "rts": run_ts,
            "sid": s.get("seat_id"),
            "sk": s.get("seat_kind", "deterministic"),
            "mid": s.get("model_id"),
            "pch": pack_content_hash,
            "nj": json.dumps(s.get("notches") or [], default=str),
            "pj": json.dumps(s.get("p_exceed") or {}, default=str),
            "fpj": json.dumps(s.get("fundamental_path") or [], default=str),
            "flj": json.dumps(s.get("falsifiers") or [], default=str),
            "cc": int(s.get("clipped_count") or 0),
            "dc": int(s.get("dropped_count") or 0),
            # bind Python bool → PG boolean / SQLite 0-1 (never an int literal)
            "ok": bool(s.get("ok", True)),
            "ab": bool(s.get("abstained", False)),
            # VALUE-level price scan on the free-text audit column: an LLM seat
            # that abstains with a price in its reason ("fair value 250/share")
            # would otherwise persist a price verbatim — sanitize it here.
            "ar": (_sanitize_free_text(str(s.get("abstain_reason"))[:120],
                                       field="abstain_reason")
                   if s.get("abstain_reason") else None),
            "sv": SEAT_VERSION,
        }
        nj_ph = ":nj" if is_sqlite else "CAST(:nj AS jsonb)"
        pj_ph = ":pj" if is_sqlite else "CAST(:pj AS jsonb)"
        fpj_ph = ":fpj" if is_sqlite else "CAST(:fpj AS jsonb)"
        flj_ph = ":flj" if is_sqlite else "CAST(:flj AS jsonb)"
        try:
            with conn.begin_nested():
                if is_sqlite:
                    conn.execute(text(f"""
                        INSERT INTO forecast_seat_outputs
                          (symbol, region, run_ts, seat_id, seat_kind, model_id,
                           pack_content_hash, notches_json, p_exceed_json,
                           fundamental_path_json, falsifiers_json,
                           clipped_count, dropped_count, ok, abstained,
                           abstain_reason, seat_version)
                        VALUES
                          (:sym, :reg, :rts, :sid, :sk, :mid,
                           :pch, {nj_ph}, {pj_ph}, {fpj_ph}, {flj_ph},
                           :cc, :dc, :ok, :ab, :ar, :sv)
                        ON CONFLICT(symbol, region, run_ts, seat_id) DO UPDATE SET
                          seat_kind = excluded.seat_kind,
                          model_id = excluded.model_id,
                          pack_content_hash = excluded.pack_content_hash,
                          notches_json = excluded.notches_json,
                          p_exceed_json = excluded.p_exceed_json,
                          fundamental_path_json = excluded.fundamental_path_json,
                          falsifiers_json = excluded.falsifiers_json,
                          clipped_count = excluded.clipped_count,
                          dropped_count = excluded.dropped_count,
                          ok = excluded.ok,
                          abstained = excluded.abstained,
                          abstain_reason = excluded.abstain_reason,
                          seat_version = excluded.seat_version
                    """), params)
                else:
                    conn.execute(text(f"""
                        INSERT INTO forecast_seat_outputs
                          (symbol, region, run_ts, seat_id, seat_kind, model_id,
                           pack_content_hash, notches_json, p_exceed_json,
                           fundamental_path_json, falsifiers_json,
                           clipped_count, dropped_count, ok, abstained,
                           abstain_reason, seat_version)
                        VALUES
                          (:sym, :reg, :rts, :sid, :sk, :mid,
                           :pch, {nj_ph}, {pj_ph}, {fpj_ph}, {flj_ph},
                           :cc, :dc, :ok, :ab, :ar, :sv)
                        ON CONFLICT (symbol, region, run_ts, seat_id) DO UPDATE SET
                          seat_kind = EXCLUDED.seat_kind,
                          model_id = EXCLUDED.model_id,
                          pack_content_hash = EXCLUDED.pack_content_hash,
                          notches_json = EXCLUDED.notches_json,
                          p_exceed_json = EXCLUDED.p_exceed_json,
                          fundamental_path_json = EXCLUDED.fundamental_path_json,
                          falsifiers_json = EXCLUDED.falsifiers_json,
                          clipped_count = EXCLUDED.clipped_count,
                          dropped_count = EXCLUDED.dropped_count,
                          ok = EXCLUDED.ok,
                          abstained = EXCLUDED.abstained,
                          abstain_reason = EXCLUDED.abstain_reason,
                          seat_version = EXCLUDED.seat_version
                    """), params)
            n += 1
        except Exception as e:
            log.debug("_persist_seats(%s/%s) skip: %s", symbol, s.get("seat_id"), e)
    return n


def run_seats_batch(symbols: list[str], region: str = "us", *,
                    run_llm: bool = True) -> dict:
    """Batch entry point (script / nightly job): run + persist all seats for
    each symbol. Flag-gated (XE_SEATS_ENABLED). Returns {"ok": bool, ...};
    never raises. Watch `seats_written` vs `total_seats` — a silent 0 with
    total>0 is the Postgres write-failure signature."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    total_seats = seats_written = symbols_ok = errored = 0
    try:
        eng = get_engine()
        # Separate read/write connections: the seat READS (pack build, claims,
        # scenario prior, options) can poison their own transaction on Postgres
        # (missing table, bad cast); keeping the WRITE transaction distinct means
        # a poisoned read can never abort the write savepoint — the Phase-1
        # transaction-poison lesson.
        with eng.connect() as read_conn, eng.connect() as write_conn:
            for raw in symbols:
                sym = (raw or "").strip().upper()
                if not sym:
                    continue
                res = run_seats_for_symbol(sym, region, conn=read_conn, run_llm=run_llm)
                # Release the read connection's transaction/locks between
                # symbols. On SQLite a lingering read transaction blocks the
                # write connection's commit ("database is locked"); on Postgres
                # it also clears any state before the next symbol's reads. All
                # read data is already captured in `res`.
                try:
                    read_conn.rollback()
                except Exception:
                    pass
                if not res.get("ok"):
                    errored += 1
                    continue
                seats = res.get("seats") or []
                total_seats += len(seats)
                try:
                    with write_conn.begin_nested():
                        seats_written += _persist_seats(
                            write_conn, sym, region, res["run_ts"],
                            res.get("pack_content_hash"), seats)
                    symbols_ok += 1
                except Exception as e:
                    errored += 1
                    log.warning("run_seats_batch(%s) write rolled back: %s", sym, e)
            write_conn.commit()
        return {"ok": True, "symbols": len(symbols), "symbols_ok": symbols_ok,
                "errored": errored, "total_seats": total_seats,
                "seats_written": seats_written}
    except Exception as e:
        log.exception("run_seats_batch failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_seats(symbol: str, region: str = "us", *,
                run_ts: str | None = None) -> list[dict]:
    """Read persisted seat outputs for a symbol (PR-3.4 aggregator read path).
    Without run_ts → the latest run. Returns [] on any failure. Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if run_ts is None:
                r = conn.execute(text(
                    "SELECT run_ts FROM forecast_seat_outputs "
                    "WHERE symbol = :s AND region = :r "
                    "ORDER BY run_ts DESC LIMIT 1"
                ), {"s": sym, "r": region}).fetchone()
                if not r:
                    return []
                run_ts = r[0]
            rows = conn.execute(text(
                "SELECT seat_id, seat_kind, model_id, pack_content_hash, "
                "notches_json, p_exceed_json, fundamental_path_json, "
                "falsifiers_json, clipped_count, dropped_count, ok, abstained, "
                "abstain_reason FROM forecast_seat_outputs "
                "WHERE symbol = :s AND region = :r AND run_ts = :t "
                "ORDER BY seat_id ASC"
            ), {"s": sym, "r": region, "t": run_ts}).fetchall()
    except Exception as e:
        log.debug("fetch_seats(%s) failed: %s", sym, e)
        return []

    def _j(v: Any, default: Any):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except json.JSONDecodeError:
                return default
        return v if v is not None else default

    out: list[dict] = []
    for r in rows:
        out.append({
            "seat_id": r[0], "seat_kind": r[1], "model_id": r[2],
            "pack_content_hash": r[3],
            "notches": _j(r[4], []), "p_exceed": _j(r[5], {}),
            "fundamental_path": _j(r[6], []), "falsifiers": _j(r[7], []),
            "clipped_count": r[8], "dropped_count": r[9],
            "ok": bool(r[10]), "abstained": bool(r[11]),
            "abstain_reason": r[12], "run_ts": run_ts,
        })
    return out
