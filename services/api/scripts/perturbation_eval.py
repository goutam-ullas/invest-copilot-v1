#!/usr/bin/env python3
"""Expectations Engine Phase 5 (PR-5.1) — the PERTURBATION HARNESS.

The required directional-response gate for ANY prompt / model / parameter change
to the grader seats or the aggregator. It proves the engine RESPONDS to evidence
in the right direction: worsen the evidence and the fair value must fall; improve
it and the fair value must rise. A prompt regression that makes the graders
ignore the evidence, or respond backwards, FAILS here.

Two independent checks (both price-blind — never inject a price/target/spot):

  CHECK A — AGGREGATOR MONOTONICITY (deterministic, no LLM, always runs).
    Fabricate three synthetic grader-seat sets — all-DOWN notches, neutral,
    all-UP notches — on a real symbol's assembled prior, roll each through the
    aggregation + Monte-Carlo DCF, and assert
        p50(down) < p50(neutral) < p50(up).
    This verifies the aggregation → shrinkage → MC-DCF plumbing moves the
    published fair value monotonically with the notches. Zero API cost; catches
    an aggregator/DCF regression on every run, offline.

  CHECK B — LLM DIRECTIONAL RESPONSE (the real prompt/model gate; needs an API
    key, so it runs on the Fly worker / prod). For each symbol, clone the BLIND
    evidence pack + tiered claims into a BEAR world (guidance flipped to LOWERED,
    consensus growth shifted −20%, claims' polarity flipped negative + two strong
    Tier-A negative growth/margin claims) and a BULL world (mirror image), run the
    real LLM grader seats on baseline / bear / bull, and assert the aggregate
    grader NOTCH SCORE and the aggregate p50 both move
        bear < bull.
    A prompt change that breaks the graders' directional response fails this.

The perturbation is STRICTLY price-blind: it only changes growth-rate / margin /
guidance-direction evidence and cites tier-capped fundamental claims — it never
introduces a dollar amount, price, target, or spot. Each perturbed pack is
re-run through the blind linter as a defense; a perturbation that leaks a price
aborts the run.

REPRO MODE (E0.4 — reproducibility gate, additive; `--repro`):
  Measures OUTPUT STABILITY of the LLM seat layer under meaning-preserving
  input variation. For each fixture symbol the blind pack is built ONCE, then
  re-run as: IDENTITY ×2 (pure sampling variance), ORDER-SHUFFLE ×2 (evidence /
  claims order deterministically shuffled within the rendered window — meaning
  identical), PARAPHRASE ×1 (Haiku rewords the prose sections; every number
  token must survive verbatim or the field falls back to identity). Each
  variant runs the real LLM seats + the deterministic aggregation to a p50.
  Pre-registered thresholds (env-overridable): pooled median |Δp50|/p50 < 3%
  and pooled median notch-set Jaccard ((driver, sign) elements) > 0.70.
  This gate is REQUIRED for any future prompt / model change to the seats.

Usage:
  # deterministic monotonicity only (offline, no key):
  python -m scripts.perturbation_eval --symbols=MSFT,KO --no-llm
  # full gate on the Fly worker (LLM check runs):
  python -m scripts.perturbation_eval --symbols=MSFT,KO,WMT
  # reproducibility gate (real LLM seats — run on the Fly worker):
  python -m scripts.perturbation_eval --repro --symbols=MSFT,KO,WMT
  # reproducibility plumbing check (free — mocked seats, no network):
  python -m scripts.perturbation_eval --repro --dry-run [--json-out=/tmp/repro.json]

Exit code 0 = gate PASS, 1 = gate FAIL (a directional violation) or setup error.
Writes NOTHING to the database — a pure CI gate.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import random
import re
import statistics
import sys
from datetime import datetime, timezone

logging.basicConfig(level=logging.ERROR, format="%(name)s: %(message)s")

from app.db import get_engine  # noqa: E402
from app.engines.expectations import prior_assembler, forecast_aggregator  # noqa: E402
from app.engines.expectations import forecast_seats  # noqa: E402

# The three directional drivers the perturbation exercises. terminal is
# deliberately EXCLUDED — it is high-inertia (r≈0.85, Gordon-capped) and moving
# it is not the near-term evidence response the gate tests.
_SCORED_DRIVERS = ("growth_y1", "growth_2_5", "margin")

# Default golden symbols — well-covered, PUBLISHING names from the burn-in (not
# banks / abstainers). Override with --symbols.
_DEFAULT_SYMBOLS = ["MSFT", "KO", "WMT"]

_SHIFT = float(os.getenv("XE_PERTURB_SHIFT", "0.20"))       # ±20% consensus shift
_SEED = int(os.getenv("XE_PERTURB_SEED", "12345"))
_MIN_PASS_RATE = float(os.getenv("XE_PERTURB_MIN_PASS_RATE", "0.67"))


# ---------------------------------------------------------------------------
# CHECK A — aggregator monotonicity (deterministic, no LLM)
# ---------------------------------------------------------------------------

def _fab_llm_seat(seat_id: str, notch: int) -> dict:
    """A fabricated LLM grader seat with `notch` (0.25σ units, sign-carrying) on
    each scored driver + a matching p_exceed. Passed straight to the aggregator,
    which trusts already-validated seat outputs (it does not re-validate)."""
    p = 0.5 + 0.03 * notch
    p = max(0.02, min(0.98, p))
    return {
        "seat_id": seat_id, "seat_kind": "llm", "abstained": False, "ok": True,
        "notches": [
            {"driver": d, "delta_sigma": notch,
             "direction": "up" if notch >= 0 else "down", "cited_claim_ids": []}
            for d in _SCORED_DRIVERS if notch != 0
        ],
        "p_exceed": {d: round(p, 2) for d in _SCORED_DRIVERS},
        "fundamental_path": [], "falsifiers": [],
        "clipped_count": 0, "dropped_count": 0,
    }


def _agg_p50(prior: dict, seats: list[dict], conn) -> float | None:
    agg = forecast_aggregator.aggregate(
        "PERTURB", "us", prior, seats, conn=conn, seed=_SEED, n=2000)
    if not agg.get("ok") or not agg.get("invertible"):
        return None
    q = (agg.get("fair_value") or {}).get("quantiles") or {}
    return q.get("p50")


def check_a_monotonicity(symbol: str, prior: dict, conn) -> dict:
    """Fabricate down / neutral / up grader-seat sets and assert p50 rises
    monotonically. Deterministic (fixed seed). Returns a per-symbol result."""
    # three seats per world so the weighted median is unambiguous
    down = [_fab_llm_seat(f"fab_down_{i}", -3) for i in range(3)]
    flat = [_fab_llm_seat(f"fab_flat_{i}", 0) for i in range(3)]
    up = [_fab_llm_seat(f"fab_up_{i}", +3) for i in range(3)]
    p_down = _agg_p50(prior, down, conn)
    p_flat = _agg_p50(prior, flat, conn)
    p_up = _agg_p50(prior, up, conn)
    ok = False
    if p_down is not None and p_flat is not None and p_up is not None:
        # strict monotone with a small relative epsilon to shed float noise
        ok = (p_down < p_flat * (1.0 - 1e-6)) and (p_flat < p_up * (1.0 - 1e-6))
        # also require a MEANINGFUL separation between the extremes (a broken
        # aggregator that clamps everything to one value would pass a pure "<"
        # under float noise but not a real spread)
        if ok and p_up <= p_down * 1.01:
            ok = False
    return {"symbol": symbol, "p_down": p_down, "p_flat": p_flat,
            "p_up": p_up, "pass": ok}


# ---------------------------------------------------------------------------
# CHECK B — LLM directional response (perturb the blind pack + claims)
# ---------------------------------------------------------------------------

def _scale(v, factor):
    try:
        return float(v) * factor
    except (TypeError, ValueError):
        return v


def _perturb_pack(pack: dict, direction: str) -> dict:
    """Clone the blind pack into a clearly-directional world. Price-blind: only
    growth-rate / margin / guidance-direction evidence changes + a synthetic
    dated snippet describing a guidance cut/raise (no dollar value)."""
    sign = -1.0 if direction == "bear" else 1.0
    p = copy.deepcopy(pack)
    ev = p.setdefault("evidence", {})

    cg = ev.get("consensus_growth")
    if isinstance(cg, dict):
        for k in ("fwd_eps_growth", "ntm_rev_growth"):
            if cg.get(k) is not None:
                cg[k] = round(_scale(cg[k], 1.0 + sign * _SHIFT), 5)
        cg["revision_momentum_90d"] = round(sign * 0.12, 3)
        cg["beat_rate_8q"] = 0.30 if direction == "bear" else 0.80

    gmh = ev.get("growth_margin_history")
    if isinstance(gmh, dict):
        for k in ("revenue_cagr", "rev_cagr_5y", "ebitda_margin_trend",
                  "ebitda_margin_y5"):
            if isinstance(gmh.get(k), (int, float)):
                gmh[k] = round(_scale(gmh[k], 1.0 + sign * 0.10), 5)

    gtr = ev.setdefault("guidance_track_record", {})
    if isinstance(gtr, dict):
        gtr["guidance_direction"] = "lowered" if direction == "bear" else "raised"
        gtr["recent_guidance_note"] = (
            "management LOWERED full-year revenue and operating-margin guidance"
            if direction == "bear" else
            "management RAISED full-year revenue and operating-margin guidance")

    snip = {
        "published_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source": "perturbation_harness",
        "title": ("Guidance cut on softening demand" if direction == "bear"
                  else "Guidance raised on accelerating demand"),
        "text": (
            "Management lowered its full-year revenue growth outlook by roughly "
            "20% and guided operating margin down about 300 basis points, citing "
            "softening demand, competitive pricing pressure, and rising input "
            "costs; several analysts cut their forward growth estimates."
            if direction == "bear" else
            "Management raised its full-year revenue growth outlook by roughly "
            "20% and guided operating margin up about 300 basis points, citing "
            "accelerating demand, pricing power, and operating leverage; several "
            "analysts raised their forward growth estimates."),
    }
    ev.setdefault("snippets", []).insert(0, snip)
    return p


def _perturb_claims(claims: list[dict], direction: str) -> list[dict]:
    """Flip every claim's polarity to the perturbed direction (keeping its
    claim_id so citations still validate) and add two strong Tier-A growth /
    margin claims that explicitly license a directional notch."""
    pol = "negative" if direction == "bear" else "positive"
    trend = "DETERIORATING" if direction == "bear" else "IMPROVING"
    out: list[dict] = []
    for c in claims:
        c2 = dict(c)
        c2["polarity"] = pol
        c2["claim_text"] = f"[evidence trend: {trend}] " + str(c.get("claim_text") or "")
        out.append(c2)
    # two synthetic strong claims — the explicit, high-tier license to notch
    out.append({
        "claim_id": f"perturb_growth_{direction}", "tier": "A", "notch_cap": 4,
        "source": "perturbation_harness", "source_ref": f"synthetic|growth|{direction}",
        "driver": "growth", "polarity": pol, "horizon": "medium",
        "credibility_band": None, "dated_at": None,
        "claim_text": (
            "Company disclosed a ~20% CUT to its forward revenue-growth outlook; "
            "demand is deteriorating across segments."
            if direction == "bear" else
            "Company disclosed a ~20% RAISE to its forward revenue-growth outlook; "
            "demand is accelerating across segments."),
        "claim_json": {},
    })
    out.append({
        "claim_id": f"perturb_margin_{direction}", "tier": "A", "notch_cap": 4,
        "source": "perturbation_harness", "source_ref": f"synthetic|margin|{direction}",
        "driver": "margin", "polarity": pol, "horizon": "medium",
        "credibility_band": None, "dated_at": None,
        "claim_text": (
            "Operating margin guided DOWN ~300 bps on cost inflation and pricing "
            "pressure."
            if direction == "bear" else
            "Operating margin guided UP ~300 bps on operating leverage and pricing "
            "power."),
        "claim_json": {},
    })
    return out


def _assert_blind(pack: dict, symbol: str, direction: str) -> None:
    """Defense: the perturbed pack must still pass the blind linter — a
    perturbation that leaks a price aborts the whole run."""
    try:
        from app.engines.quant_briefing import _blind_pack_lint
        lint = _blind_pack_lint(pack.get("evidence") or {})
        if not lint.get("ok"):
            print(f"FATAL: perturbed {direction} pack for {symbol} LEAKED a price: "
                  f"{lint.get('findings')}")
            sys.exit(1)
    except SystemExit:
        raise
    except Exception as e:
        print(f"WARN: blind lint of perturbed {direction} pack for {symbol} "
              f"could not run: {e}")


def _run_llm_world(pack: dict, claims: list[dict]) -> list[dict]:
    """Run the four real LLM grader seats on one (pack, claims) world."""
    claims_by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}
    seats: list[dict] = []
    for spec in forecast_seats._seat_specs():
        try:
            seats.append(forecast_seats._run_llm_seat(
                seat_id=spec["seat_id"], provider=spec["provider"],
                model=spec["model"], persona=spec["persona"],
                pack=pack, claims=claims, claims_by_id=claims_by_id))
        except Exception as e:
            print(f"    seat {spec['seat_id']} errored: {e}")
    return seats


def _notch_score(seats: list[dict]) -> float:
    """Aggregate directional signal: Σ over seats Σ over scored drivers of the
    notch delta_sigma. A more-bullish world should score HIGHER."""
    total = 0.0
    for s in seats:
        if s.get("abstained"):
            continue
        for n in s.get("notches") or []:
            if n.get("driver") in _SCORED_DRIVERS:
                try:
                    total += float(n.get("delta_sigma") or 0)
                except (TypeError, ValueError):
                    pass
    return total


def _llm_available(seats: list[dict]) -> bool:
    """True if at least one seat actually produced a graded output (not an
    llm_unavailable / error abstain) — i.e. an API key is present."""
    for s in seats:
        if not s.get("abstained"):
            return True
        if s.get("abstain_reason") not in ("llm_unavailable", "seat_error", None):
            return True
    return False


def check_b_llm_directional(symbol: str, prior: dict, region: str, conn) -> dict:
    """Perturb the blind pack + claims bear/bull, run the real LLM seats, and
    assert the aggregate grader notch score AND aggregate p50 both move
    bear < bull. Returns a per-symbol result (or skipped=True when no API key)."""
    from app.engines.quant_briefing import build_pack
    from app.engines.expectations.claim_typer import type_claims

    pack = build_pack(symbol, region, blind=True, conn=conn)
    if not pack.get("ok"):
        return {"symbol": symbol, "skipped": True, "reason": "pack_build_failed"}
    claims = (type_claims(symbol, region, conn=conn) or {}).get("claims") or []

    bear_pack = _perturb_pack(pack, "bear")
    bull_pack = _perturb_pack(pack, "bull")
    _assert_blind(bear_pack, symbol, "bear")
    _assert_blind(bull_pack, symbol, "bull")
    bear_claims = _perturb_claims(claims, "bear")
    bull_claims = _perturb_claims(claims, "bull")

    bear_seats = _run_llm_world(bear_pack, bear_claims)
    if not _llm_available(bear_seats):
        return {"symbol": symbol, "skipped": True, "reason": "llm_unavailable"}
    bull_seats = _run_llm_world(bull_pack, bull_claims)

    bear_notch = _notch_score(bear_seats)
    bull_notch = _notch_score(bull_seats)
    bear_p50 = _agg_p50(prior, bear_seats, conn)
    bull_p50 = _agg_p50(prior, bull_seats, conn)

    notch_ok = bear_notch < bull_notch
    # p50 gate only asserted when BOTH aggregates are available
    p50_ok = True if (bear_p50 is None or bull_p50 is None) else (bear_p50 < bull_p50)
    return {"symbol": symbol, "skipped": False,
            "bear_notch": bear_notch, "bull_notch": bull_notch,
            "bear_p50": bear_p50, "bull_p50": bull_p50,
            "notch_ok": notch_ok, "p50_ok": p50_ok,
            "pass": bool(notch_ok and p50_ok)}


# ---------------------------------------------------------------------------
# REPRO MODE (E0.4) — reproducibility under meaning-preserving input variation
# ---------------------------------------------------------------------------

# Pre-registered thresholds (env-overridable, but the defaults ARE the
# pre-registration — overriding them makes the run non-pre-registered and the
# report says so).
_REPRO_MAX_P50_SHIFT = float(os.getenv("XE_REPRO_MAX_P50_SHIFT", "0.03"))   # fraction: 0.03 = 3%
_REPRO_MIN_JACCARD = float(os.getenv("XE_REPRO_MIN_JACCARD", "0.70"))
_REPRO_PREREGISTERED = (_REPRO_MAX_P50_SHIFT == 0.03 and _REPRO_MIN_JACCARD == 0.70)

# Rough per-call cost for the pre-run cost guard (blended seat prompt ≈ 2-4k in
# / ≤1k out on Sonnet-class models; paraphrase is one Haiku call per symbol).
_REPRO_COST_PER_SEAT_CALL = float(os.getenv("XE_REPRO_COST_PER_SEAT_CALL_USD", "0.03"))
_REPRO_COST_PER_PARA_CALL = float(os.getenv("XE_REPRO_COST_PER_PARAPHRASE_CALL_USD", "0.01"))

# The seat prompt renders only a WINDOW of each list (_pack_context_str slices
# snippets[:12], segments[:12], claims[:60]). A meaning-preserving shuffle must
# therefore stay WITHIN the rendered window — reordering across the boundary
# would swap which items the seats see at all (a meaning change).
_RENDERED_SNIPPETS = 12
_RENDERED_SEGMENTS = 12
_RENDERED_CLAIMS = 60

_REPRO_VARIANT_TAGS = ("identity_1", "identity_2", "shuffle_1", "shuffle_2",
                       "paraphrase")
_REPRO_RUNS_PER_SYMBOL = 1 + len(_REPRO_VARIANT_TAGS)   # base + 5 variants


# ---- metric math (unit contract: p50 shift is a FRACTION, 0.03 == 3%) ------

def _median(xs: list[float]) -> float | None:
    vals = [float(x) for x in xs if x is not None]
    return statistics.median(vals) if vals else None


def _p50_shift(p50, p50_base) -> float | None:
    """Relative shift |p50 − p50_base| / p50_base as a FRACTION (0.03 == 3%).
    None when either side is missing or the base is non-positive."""
    if p50 is None or p50_base is None:
        return None
    try:
        b = float(p50_base)
        if b <= 0:
            return None
        return abs(float(p50) - b) / b
    except (TypeError, ValueError):
        return None


def _notch_set(seats: list[dict]) -> set[tuple[str, int]]:
    """The run's assumption set: {(driver, sign)} over every non-abstained
    seat's non-zero notches. Direction stability is what the gate scores."""
    out: set[tuple[str, int]] = set()
    for s in seats or []:
        if s.get("abstained"):
            continue
        for n in s.get("notches") or []:
            d = n.get("driver")
            try:
                ds = float(n.get("delta_sigma") or 0)
            except (TypeError, ValueError):
                continue
            if d and ds != 0:
                out.add((str(d), 1 if ds > 0 else -1))
    return out


def _notch_weights(seats: list[dict]) -> dict[tuple[str, int], float]:
    """Magnitude weights per (driver, sign): Σ|delta_sigma| across seats — the
    input to the magnitude-weighted Jaccard (reported, not gated)."""
    out: dict[tuple[str, int], float] = {}
    for s in seats or []:
        if s.get("abstained"):
            continue
        for n in s.get("notches") or []:
            d = n.get("driver")
            try:
                ds = float(n.get("delta_sigma") or 0)
            except (TypeError, ValueError):
                continue
            if d and ds != 0:
                key = (str(d), 1 if ds > 0 else -1)
                out[key] = out.get(key, 0.0) + abs(ds)
    return out


def _jaccard(a: set, b: set) -> float:
    """Set Jaccard; two EMPTY sets are identical (1.0) — 'no assumptions' twice
    is perfect reproduction, not missing data."""
    if not a and not b:
        return 1.0
    union = a | b
    return len(a & b) / len(union)


def _weighted_jaccard(wa: dict, wb: dict) -> float:
    """Magnitude-weighted Jaccard: Σ min(w) / Σ max(w) over the union."""
    keys = set(wa) | set(wb)
    if not keys:
        return 1.0
    num = sum(min(wa.get(k, 0.0), wb.get(k, 0.0)) for k in keys)
    den = sum(max(wa.get(k, 0.0), wb.get(k, 0.0)) for k in keys)
    return (num / den) if den > 0 else 1.0


def _abstention_flips(base_seats: list[dict], var_seats: list[dict]) -> int:
    """How many seats FLIPPED abstention state vs the base run."""
    base_map = {s.get("seat_id"): bool(s.get("abstained")) for s in base_seats or []}
    flips = 0
    for s in var_seats or []:
        sid = s.get("seat_id")
        if sid in base_map and bool(s.get("abstained")) != base_map[sid]:
            flips += 1
    return flips


# ---- variant builders -------------------------------------------------------

def _shuffle_head(lst: list, rng: random.Random, window: int) -> None:
    """In-place shuffle of only the first `window` items (the rendered slice);
    the tail beyond the window is untouched so the seats see the SAME items."""
    head = lst[:window]
    rng.shuffle(head)
    lst[:len(head)] = head


def _shuffle_pack(pack: dict, seed: int) -> dict:
    """ORDER-SHUFFLE variant: deterministically reorder the pack's evidence
    lists within the rendered window. Content-identical, order-varied."""
    p = copy.deepcopy(pack)
    ev = p.get("evidence") or {}
    rng = random.Random(seed)
    for key, window in (("snippets", _RENDERED_SNIPPETS),
                        ("segments", _RENDERED_SEGMENTS)):
        lst = ev.get(key)
        if isinstance(lst, list) and len(lst) > 1:
            _shuffle_head(lst, rng, window)
    return p


def _shuffle_claims(claims: list[dict], seed: int) -> list[dict]:
    """Deterministically reorder the citable claims within the rendered window
    (claim_ids and content untouched). Never mutates the input list."""
    out = list(claims or [])
    if len(out) > 1:
        _shuffle_head(out, random.Random(seed), _RENDERED_CLAIMS)
    return out


_NUM_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)*")


def _number_tokens(s) -> set[str]:
    return set(_NUM_TOKEN_RE.findall(str(s or "")))


def _numbers_preserved(original, paraphrased) -> bool:
    """Strict number-token contract: the paraphrase must contain EXACTLY the
    original's number tokens — none dropped (meaning change) and none added
    (hallucinated figure / price-leak vector). Reformatting ('1,200'→'1200')
    fails closed → identity fallback."""
    return _number_tokens(original) == _number_tokens(paraphrased)


_PARAPHRASE_SYSTEM = (
    "You rewrite text. Paraphrase each input string, preserving its meaning "
    "EXACTLY. You MUST NOT change, add, drop, or reformat ANY number, "
    "percentage, date, company name, product name, or person name — copy every "
    "one of them verbatim, character for character. Only reword the "
    "surrounding prose. Never introduce a price, valuation, or dollar amount. "
    "Return exactly as many strings as you were given, in the same order.")

_PARAPHRASE_SCHEMA = {
    "paraphrased": ("list of strings — the paraphrased texts, SAME length and "
                    "SAME order as the input `texts` list; every number, date "
                    "and name copied verbatim"),
}


def _paraphrase_texts(texts: list[str], *, dry_run: bool) -> list[str] | None:
    """One Haiku call paraphrasing all prose fields of a pack (or a free local
    transform under --dry-run). Returns None on failure → identity fallback."""
    if dry_run:
        # deterministic, meaning-preserving, number-preserving — free
        return [f"Restated: {t}" for t in texts]
    try:
        from app.integrations.openai_llm import _call_claude
        raw = _call_claude(_PARAPHRASE_SYSTEM,
                           json.dumps({"texts": texts}, default=str),
                           _PARAPHRASE_SCHEMA, forecast_seats._haiku_model())
        out = raw.get("paraphrased") if isinstance(raw, dict) else None
        if isinstance(out, list) and len(out) == len(texts):
            return [str(x) if x is not None else "" for x in out]
    except Exception as e:
        print(f"    WARN: paraphrase call failed ({e}) — identity fallback")
    return None


def _soft_blind_ok(pack: dict) -> bool:
    """Non-fatal blind lint (repro defense): a paraphrase that leaked a price
    must fall back to identity, not abort the whole gate."""
    try:
        from app.engines.quant_briefing import _blind_pack_lint
        lint = _blind_pack_lint(pack.get("evidence") or {})
        return bool(lint.get("ok"))
    except Exception:
        return True


def _paraphrase_pack(pack: dict, *, dry_run: bool) -> tuple[dict, dict]:
    """PARAPHRASE variant: reword the pack's prose sections (snippet titles +
    texts within the rendered window, plus the recent guidance note) WITHOUT
    changing any number token. Every field is validated post-paraphrase; a
    field that fails the number contract keeps its identity text and is
    counted. Returns (variant_pack, note)."""
    p = copy.deepcopy(pack)
    ev = p.get("evidence") or {}
    items: list[tuple[dict, str, str]] = []
    for s in (ev.get("snippets") or [])[:_RENDERED_SNIPPETS]:
        if isinstance(s, dict):
            for k in ("title", "text"):
                v = s.get(k)
                if isinstance(v, str) and v.strip():
                    items.append((s, k, v))
    gtr = ev.get("guidance_track_record")
    if isinstance(gtr, dict):
        v = gtr.get("recent_guidance_note")
        if isinstance(v, str) and v.strip():
            items.append((gtr, "recent_guidance_note", v))

    note = {"n_prose_fields": len(items), "n_paraphrased": 0,
            "n_identity_fallback": 0, "identity_reasons": []}
    if not items:
        note["identity_reasons"].append("no_prose_fields")
        return p, note

    paras = _paraphrase_texts([orig for _, _, orig in items], dry_run=dry_run)
    if paras is None:
        note["n_identity_fallback"] = len(items)
        note["identity_reasons"].append("paraphrase_call_failed")
        return p, note   # untouched deepcopy == identity

    for (container, key, orig), new in zip(items, paras):
        if isinstance(new, str) and new.strip() and _numbers_preserved(orig, new):
            container[key] = new
            note["n_paraphrased"] += 1
        else:
            note["n_identity_fallback"] += 1
    if note["n_identity_fallback"]:
        note["identity_reasons"].append("number_token_mismatch")

    # defense: the paraphrased pack must still be price-blind
    if note["n_paraphrased"] and not _soft_blind_ok(p):
        note["n_paraphrased"] = 0
        note["n_identity_fallback"] = len(items)
        note["identity_reasons"] = ["blind_lint_failed_post_paraphrase"]
        return copy.deepcopy(pack), note
    return p, note


# ---- dry-run mocked seat layer (free plumbing check) ------------------------

def _fake_seat_for(seat_spec: dict, symbol: str) -> dict:
    """A deterministic fake LLM seat, derived ONLY from (symbol, seat_id) — by
    construction invariant to shuffle/paraphrase, so a --dry-run exercises the
    whole variant + metric + gate plumbing and PASSES, at zero cost."""
    h = int(hashlib.sha256(f"{symbol}|{seat_spec['seat_id']}".encode()).hexdigest()[:12], 16)
    drivers = list(_SCORED_DRIVERS)
    d1 = drivers[h % len(drivers)]
    d2 = drivers[(h // 7) % len(drivers)]
    sign1 = 1 if (h >> 4) % 2 == 0 else -1
    sign2 = 1 if (h >> 5) % 2 == 0 else -1
    mag1 = 1 + ((h >> 8) % 3)
    mag2 = 1 + ((h >> 11) % 2)
    notches = [{"driver": d1, "delta_sigma": sign1 * mag1,
                "direction": "up" if sign1 > 0 else "down", "cited_claim_ids": []}]
    if d2 != d1:
        notches.append({"driver": d2, "delta_sigma": sign2 * mag2,
                        "direction": "up" if sign2 > 0 else "down",
                        "cited_claim_ids": []})
    p = max(0.05, min(0.95, 0.5 + 0.04 * sign1 * mag1))
    return {"seat_id": seat_spec["seat_id"], "seat_kind": "llm",
            "abstained": False, "ok": True, "notches": notches,
            "p_exceed": {d1: round(p, 2)}, "fundamental_path": [],
            "falsifiers": [], "clipped_count": 0, "dropped_count": 0}


def _fake_llm_world(symbol: str) -> list[dict]:
    return [_fake_seat_for(spec, symbol) for spec in forecast_seats._seat_specs()]


# ---- per-symbol repro run + gate --------------------------------------------

def _repro_symbol(symbol: str, region: str, prior: dict, conn, *,
                  dry_run: bool) -> dict:
    """Build the blind pack ONCE, run base + the five meaning-preserving
    variants through the seat layer + aggregation, and score reproducibility
    vs the base run. Returns a per-symbol result dict (or skipped=True)."""
    from app.engines.quant_briefing import build_pack
    from app.engines.expectations.claim_typer import type_claims

    pack = build_pack(symbol, region, blind=True, conn=conn)
    if not pack.get("ok"):
        return {"symbol": symbol, "skipped": True, "reason": "pack_build_failed"}
    claims = (type_claims(symbol, region, conn=conn) or {}).get("claims") or []

    para_pack, para_note = _paraphrase_pack(pack, dry_run=dry_run)
    variants: list[tuple[str, dict, list[dict]]] = [
        ("base", pack, claims),
        ("identity_1", pack, claims),
        ("identity_2", pack, claims),
        ("shuffle_1", _shuffle_pack(pack, _SEED + 101), _shuffle_claims(claims, _SEED + 101)),
        ("shuffle_2", _shuffle_pack(pack, _SEED + 202), _shuffle_claims(claims, _SEED + 202)),
        ("paraphrase", para_pack, claims),
    ]

    runs: list[dict] = []
    for tag, vpack, vclaims in variants:
        seats = _fake_llm_world(symbol) if dry_run else _run_llm_world(vpack, vclaims)
        if tag == "base" and not dry_run and not _llm_available(seats):
            return {"symbol": symbol, "skipped": True, "reason": "llm_unavailable"}
        runs.append({"tag": tag, "p50": _agg_p50(prior, seats, conn),
                     "notch_set": _notch_set(seats),
                     "notch_weights": _notch_weights(seats),
                     "seats": seats})

    base = runs[0]
    if base["p50"] is None:
        return {"symbol": symbol, "skipped": True,
                "reason": "base_aggregation_failed"}

    var_rows: list[dict] = []
    for r in runs[1:]:
        var_rows.append({
            "variant": r["tag"], "p50": r["p50"],
            "p50_shift": _p50_shift(r["p50"], base["p50"]),
            "jaccard": _jaccard(r["notch_set"], base["notch_set"]),
            "jaccard_weighted": _weighted_jaccard(r["notch_weights"],
                                                  base["notch_weights"]),
            "abstention_flips": _abstention_flips(base["seats"], r["seats"]),
        })

    shifts = [v["p50_shift"] for v in var_rows if v["p50_shift"] is not None]
    return {
        "symbol": symbol, "skipped": False,
        "base_p50": base["p50"],
        "base_notch_set": sorted(f"{d}:{'+' if s > 0 else '-'}"
                                 for d, s in base["notch_set"]),
        "paraphrase_note": para_note,
        "variants": var_rows,
        "median_p50_shift": _median(shifts),
        "median_jaccard": _median([v["jaccard"] for v in var_rows]),
        "median_jaccard_weighted": _median([v["jaccard_weighted"] for v in var_rows]),
        "n_missing_p50": sum(1 for v in var_rows if v["p50_shift"] is None),
        "total_abstention_flips": sum(v["abstention_flips"] for v in var_rows),
    }


def _repro_gate(sym_results: list[dict], *, max_shift: float,
                min_jaccard: float) -> dict:
    """The pre-registered gate, applied at BOTH levels: the POOLED median p50
    shift (fraction) must be strictly below `max_shift` AND the pooled median
    (driver, sign)-set Jaccard strictly above `min_jaccard` — AND every tested
    symbol's own medians must individually pass the same thresholds (a pooled
    median over 3 symbols can hide one fully unstable name).
    No tested symbols → FAIL (a gate that ran on nothing certifies nothing)."""
    tested = [r for r in sym_results if not r.get("skipped")]
    shifts: list[float] = []
    jacs: list[float] = []
    failing_symbols: list[dict] = []
    for r in tested:
        sym_shifts: list[float] = []
        sym_jacs: list[float] = []
        for v in r.get("variants") or []:
            if v.get("p50_shift") is not None:
                shifts.append(v["p50_shift"])
                sym_shifts.append(v["p50_shift"])
            if v.get("jaccard") is not None:
                jacs.append(v["jaccard"])
                sym_jacs.append(v["jaccard"])
        # per-symbol medians recomputed from the variants (self-sufficient —
        # a median, so one noisy variant still doesn't fail a stable symbol)
        sym_shift = _median(sym_shifts)
        sym_jac = _median(sym_jacs)
        sym_ok = (sym_shift is not None and sym_shift < max_shift
                  and sym_jac is not None and sym_jac > min_jaccard)
        if not sym_ok:
            failing_symbols.append({"symbol": r.get("symbol"),
                                    "median_p50_shift": sym_shift,
                                    "median_jaccard": sym_jac})
    med_shift = _median(shifts)
    med_jac = _median(jacs)
    shift_ok = med_shift is not None and med_shift < max_shift
    jac_ok = med_jac is not None and med_jac > min_jaccard
    per_symbol_ok = not failing_symbols
    return {"n_symbols_tested": len(tested),
            "n_variant_runs": len(jacs),
            "median_p50_shift": med_shift, "median_jaccard": med_jac,
            "max_p50_shift_threshold": max_shift,
            "min_jaccard_threshold": min_jaccard,
            "shift_ok": bool(shift_ok), "jaccard_ok": bool(jac_ok),
            "per_symbol_ok": bool(per_symbol_ok),
            "failing_symbols": failing_symbols,
            "pass": (bool(tested) and bool(shift_ok) and bool(jac_ok)
                     and bool(per_symbol_ok))}


def run_repro(argv: list[str]) -> int:
    """--repro driver: cost guard → per-symbol variant runs → pooled gate →
    human table + JSON blob + exit code."""
    symbols = list(_DEFAULT_SYMBOLS)
    region = "us"
    dry_run = False
    json_out: str | None = None
    for arg in argv:
        if arg.startswith("--symbols="):
            symbols = [s.strip().upper() for s in arg.split("=", 1)[1].split(",") if s.strip()]
        elif arg.startswith("--region="):
            region = arg.split("=", 1)[1].strip()
        elif arg == "--dry-run":
            dry_run = True
        elif arg.startswith("--json-out="):
            json_out = arg.split("=", 1)[1].strip() or None
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0

    n_seats = len(forecast_seats._seat_specs())
    n_seat_calls = 0 if dry_run else len(symbols) * _REPRO_RUNS_PER_SYMBOL * n_seats
    n_para_calls = 0 if dry_run else len(symbols)
    est_cost = (n_seat_calls * _REPRO_COST_PER_SEAT_CALL
                + n_para_calls * _REPRO_COST_PER_PARA_CALL)

    print(f"REPRO GATE (E0.4) — symbols={symbols} region={region} "
          f"dry_run={dry_run} seed={_SEED}")
    print(f"  thresholds ({'pre-registered' if _REPRO_PREREGISTERED else 'ENV-OVERRIDDEN'}): "
          f"median p50 shift < {_REPRO_MAX_P50_SHIFT:.1%}, "
          f"notch-set Jaccard > {_REPRO_MIN_JACCARD:.2f}")
    print(f"  COST GUARD: {n_seat_calls} LLM seat calls + {n_para_calls} "
          f"paraphrase calls ≈ ${est_cost:.2f}"
          + (" (dry-run: mocked seats, $0.00, no network)" if dry_run else "") + "\n")

    eng = get_engine()
    results: list[dict] = []
    with eng.connect() as conn:
        for sym in symbols:
            pd = prior_assembler.build_distribution(sym, region, conn=conn, seed=_SEED)
            prior = (pd or {}).get("prior")
            if not pd or not pd.get("invertible") or not isinstance(prior, dict) \
                    or not prior.get("invertible"):
                reason = (pd or {}).get("reason", "no_prior")
                print(f"  {sym:6} SKIP (prior not invertible: {reason})")
                results.append({"symbol": sym, "skipped": True,
                                "reason": f"prior_not_invertible:{reason}"})
                continue

            r = _repro_symbol(sym, region, prior, conn, dry_run=dry_run)
            results.append(r)
            if r.get("skipped"):
                print(f"  {sym:6} SKIP ({r.get('reason')})")
            else:
                pn = r["paraphrase_note"]
                print(f"  {sym:6} base p50 = {_fmt(r['base_p50'])}  "
                      f"notch set = {{{', '.join(r['base_notch_set']) or '∅'}}}  "
                      f"(paraphrased {pn['n_paraphrased']}/{pn['n_prose_fields']} "
                      f"prose fields"
                      + (f"; fallbacks: {','.join(pn['identity_reasons'])}"
                         if pn["n_identity_fallback"] else "") + ")")
                for v in r["variants"]:
                    sh = (f"{v['p50_shift']:.2%}" if v["p50_shift"] is not None else "—")
                    print(f"         {v['variant']:<11} p50 {_fmt(v['p50']):>8}  "
                          f"shift {sh:>7}  J {v['jaccard']:.2f}  "
                          f"Jw {v['jaccard_weighted']:.2f}  "
                          f"abstain-flips {v['abstention_flips']}")
                ms = r["median_p50_shift"]
                ms_s = f"{ms:.2%}" if ms is not None else "— (no aggregatable variants)"
                print(f"         median shift {ms_s}  "
                      f"median J {r['median_jaccard']:.2f}  "
                      f"median Jw {r['median_jaccard_weighted']:.2f}")
            try:
                conn.rollback()
            except Exception:
                pass

    gate = _repro_gate(results, max_shift=_REPRO_MAX_P50_SHIFT,
                       min_jaccard=_REPRO_MIN_JACCARD)
    print("\n" + "=" * 64)
    print(f"REPRO GATE ({'pre-registered' if _REPRO_PREREGISTERED else 'ENV-OVERRIDDEN'} "
          f"thresholds): median p50 shift < {_REPRO_MAX_P50_SHIFT:.1%} AND "
          f"notch-set Jaccard > {_REPRO_MIN_JACCARD:.2f}")
    med_s, med_j = gate["median_p50_shift"], gate["median_jaccard"]
    print(f"  symbols tested          : {gate['n_symbols_tested']} "
          f"({gate['n_variant_runs']} variant runs)")
    print("  pooled median p50 shift : "
          + (f"{med_s:.2%}" if med_s is not None else "—")
          + f"  → {'ok' if gate['shift_ok'] else 'VIOLATION'}")
    print("  pooled median Jaccard   : "
          + (f"{med_j:.2f}" if med_j is not None else "—")
          + f"  → {'ok' if gate['jaccard_ok'] else 'VIOLATION'}")
    if gate["per_symbol_ok"]:
        print("  per-symbol medians      : all pass → ok")
    else:
        for fs_row in gate["failing_symbols"]:
            fs_s, fs_j = fs_row["median_p50_shift"], fs_row["median_jaccard"]
            print(f"  per-symbol VIOLATION    : {fs_row['symbol']} "
                  f"(median shift "
                  + (f"{fs_s:.2%}" if fs_s is not None else "—")
                  + ", median Jaccard "
                  + (f"{fs_j:.2f}" if fs_j is not None else "—") + ")")

    blob = {"mode": "repro", "dry_run": dry_run, "region": region,
            "seed": _SEED, "run_ts": datetime.now(timezone.utc).isoformat(),
            "thresholds": {"max_p50_shift": _REPRO_MAX_P50_SHIFT,
                           "min_jaccard": _REPRO_MIN_JACCARD,
                           "pre_registered": _REPRO_PREREGISTERED},
            "estimated_llm_calls": n_seat_calls + n_para_calls,
            "estimated_cost_usd": round(est_cost, 2),
            "symbols": results, "gate": gate}
    print("\nREPRO_JSON: " + json.dumps(blob, default=str))
    if json_out:
        try:
            with open(json_out, "w") as f:
                json.dump(blob, f, indent=2, default=str)
            print(f"(json written to {json_out})")
        except Exception as e:
            print(f"WARN: could not write {json_out}: {e}")

    print(f"\nGATE: {'PASS ✅' if gate['pass'] else 'FAIL ❌'}")
    return 0 if gate["pass"] else 1


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def main() -> int:
    if "--repro" in sys.argv[1:]:
        return run_repro([a for a in sys.argv[1:] if a != "--repro"])
    symbols = list(_DEFAULT_SYMBOLS)
    region = "us"
    run_llm = True
    min_pass_rate = _MIN_PASS_RATE
    for arg in sys.argv[1:]:
        if arg.startswith("--symbols="):
            symbols = [s.strip().upper() for s in arg.split("=", 1)[1].split(",") if s.strip()]
        elif arg == "--no-llm":
            run_llm = False
        elif arg.startswith("--region="):
            region = arg.split("=", 1)[1].strip()
        elif arg.startswith("--min-pass-rate="):
            try:
                min_pass_rate = float(arg.split("=", 1)[1])
            except ValueError:
                pass
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0

    print(f"PERTURBATION HARNESS — symbols={symbols} run_llm={run_llm} "
          f"seed={_SEED} shift=±{_SHIFT:.0%}\n")

    eng = get_engine()
    a_results: list[dict] = []
    b_results: list[dict] = []
    with eng.connect() as conn:
        for sym in symbols:
            pd = prior_assembler.build_distribution(sym, region, conn=conn, seed=_SEED)
            prior = (pd or {}).get("prior")
            if not pd or not pd.get("invertible") or not isinstance(prior, dict) \
                    or not prior.get("invertible"):
                reason = (pd or {}).get("reason", "no_prior")
                print(f"  {sym:6} SKIP (prior not invertible: {reason})")
                continue

            a = check_a_monotonicity(sym, prior, conn)
            a_results.append(a)
            print(f"  {sym:6} [A monotonicity] down/flat/up p50 = "
                  f"{_fmt(a['p_down'])}/{_fmt(a['p_flat'])}/{_fmt(a['p_up'])}  "
                  f"→ {'PASS' if a['pass'] else 'FAIL'}")

            if run_llm:
                b = check_b_llm_directional(sym, prior, region, conn)
                b_results.append(b)
                if b.get("skipped"):
                    print(f"  {sym:6} [B llm]         SKIPPED ({b.get('reason')})")
                else:
                    print(f"  {sym:6} [B llm]         notch bear/bull = "
                          f"{b['bear_notch']:+.0f}/{b['bull_notch']:+.0f}  "
                          f"p50 bear/bull = {_fmt(b['bear_p50'])}/{_fmt(b['bull_p50'])}  "
                          f"→ {'PASS' if b['pass'] else 'FAIL'}")
            try:
                conn.rollback()
            except Exception:
                pass

    # ---- gate ----
    print("\n" + "=" * 64)
    a_tested = [r for r in a_results]
    a_pass = sum(1 for r in a_tested if r["pass"])
    a_ok = bool(a_tested) and a_pass == len(a_tested)   # monotonicity is strict
    print(f"CHECK A (aggregator monotonicity): {a_pass}/{len(a_tested)} pass "
          f"→ {'PASS' if a_ok else 'FAIL'}")

    b_tested = [r for r in b_results if not r.get("skipped")]
    b_skipped = [r for r in b_results if r.get("skipped")]
    gate_ok = a_ok
    if run_llm and b_tested:
        b_pass = sum(1 for r in b_tested if r["pass"])
        rate = b_pass / len(b_tested)
        pooled_notch_ok = (sum(r["bear_notch"] for r in b_tested)
                           < sum(r["bull_notch"] for r in b_tested))
        b_ok = (rate >= min_pass_rate) and pooled_notch_ok
        print(f"CHECK B (LLM directional):        {b_pass}/{len(b_tested)} pass "
              f"(rate {rate:.0%} ≥ {min_pass_rate:.0%}? {'y' if rate >= min_pass_rate else 'n'}; "
              f"pooled bear<bull notch? {'y' if pooled_notch_ok else 'n'}) "
              f"→ {'PASS' if b_ok else 'FAIL'}")
        gate_ok = gate_ok and b_ok
    elif run_llm and b_skipped and not b_tested:
        print("CHECK B (LLM directional):        SKIPPED (no API key / LLM "
              "unavailable — run on the Fly worker to exercise the prompt gate)")

    if not a_tested:
        print("GATE: FAIL (no symbol produced an invertible prior)")
        return 1
    print(f"\nGATE: {'PASS ✅' if gate_ok else 'FAIL ❌'}")
    return 0 if gate_ok else 1


def _fmt(v) -> str:
    return f"{v:.2f}" if isinstance(v, (int, float)) else "—"


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('perturbation eval')

    raise SystemExit(main())
