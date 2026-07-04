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

Usage:
  # deterministic monotonicity only (offline, no key):
  python -m scripts.perturbation_eval --symbols=MSFT,KO --no-llm
  # full gate on the Fly worker (LLM check runs):
  python -m scripts.perturbation_eval --symbols=MSFT,KO,WMT

Exit code 0 = gate PASS, 1 = gate FAIL (a directional violation) or setup error.
Writes NOTHING to the database — a pure CI gate.
"""
from __future__ import annotations

import copy
import logging
import os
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
# Driver
# ---------------------------------------------------------------------------

def main() -> int:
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
    raise SystemExit(main())
