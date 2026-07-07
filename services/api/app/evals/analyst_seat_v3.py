# app/evals/analyst_seat_v3.py
"""Sprint-1 E1.1 PROTOTYPE — the inversion-informed ANALYST POD (harness-side).

HARNESS-ONLY. Zero production-engine changes. This module is imported LAZILY by
pit_backtest.run_engine_pit only when seat_impl="analyst_v3"; the default notch
path never touches it.

The screen: does an ANALYST POD — LLM analysts who SEE what the market implies in
fundamental terms (the price-blind inversion: cohort percentiles + growth/margin
rates, NO dollars) and AUTHOR a reasoned assumption set as driver notches —
beat the current price-blind persona NOTCH-GRADER seats on cross-sectional
rank-IC, paired, through the SAME downstream aggregator + kernel?

Composition of the pod == the SAME deterministic seats as the notch path (reused
verbatim from forecast_seats) + 2 cross-family inversion-informed ANALYST LLM
seats (rung (i)):
  - seat_analyst_a1 : anthropic (XE_ANALYST_A1_MODEL, default _sonnet_model())
  - seat_analyst_a2 : openai    (XE_ANALYST_A2_MODEL, default _cross_model())

So the ONLY variable vs the notch path is the LLM seat layer — everything
downstream (aggregator, calibration, kernel) is byte-identical.

Invariants preserved:
  - Price-blindness: the analyst seats obey the SAME _BLIND_CONTRACT price
    firewall as the persona seats. The inversion-context block is fundamentals
    only (percentiles + growth/margin rates) and is scrubbed for any price token
    before it reaches the model.
  - Aggregator-shape compatibility: analyst seats emit the EXISTING _SEAT_SCHEMA
    and run through the EXISTING _finalize_seat_output, so
    forecast_aggregator.aggregate consumes them IDENTICALLY to the notch seats.

Never raises; every seat failure → abstain with a reason.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from ..engines.expectations import forecast_seats as fs

log = logging.getLogger(__name__)

ANALYST_POD_VERSION = "analyst_seat_v3:v1"

# The two cross-family analyst seats (rung (i)). Model ids resolve via env, never
# hardcode a retired id. A1 defaults to the seat Sonnet id, A2 to the cross-family
# (OpenAI) id forecast_seats uses.


def _a1_model() -> str:
    return os.getenv("XE_ANALYST_A1_MODEL", fs._sonnet_model())


def _a2_model() -> str:
    return os.getenv("XE_ANALYST_A2_MODEL", fs._cross_model())


# ---------------------------------------------------------------------------
# The ANALYST contract — still price-blind, but the framing is AUTHORSHIP (an
# A++ analyst who sees the market-implied fundamentals and decides their own
# assumption set), not isolated persona grading.
# ---------------------------------------------------------------------------

_ANALYST_CONTRACT = fs._BLIND_CONTRACT + """

YOUR ROLE — THE A++ EQUITY ANALYST (INVERSION-INFORMED AUTHORSHIP).
Beyond the citable evidence, you have been shown WHAT THE MARKET IMPLIES in
FUNDAMENTAL terms only — the cohort PERCENTILE and the growth/margin RATE the
current price is discounting for each driver (never a price, target, or dollar
figure). Use it as your reference point, not your answer.

Your job is to AUTHOR an assumption set, not to grade drivers in isolation:
  1. Decide your valuation FRAMEWORK for this kind of company.
  2. For EACH driver, AGREE or DISAGREE with the market-implied path, WITH
     reasoning grounded in the documented evidence — is the implied percentile
     too hot, too cold, or right?
  3. RESOLVE THE TENSIONS ACROSS DRIVERS — near-term growth without a durability
     mechanism should not license a terminal notch; a margin edge only survives
     if the cost/pricing structure behind it survives. Reason across drivers, not
     driver-by-driver.
  4. Express your authored view as tier-capped NOTCHES vs the BASE-RATE prior
     (positive = you think the driver beats its base rate; negative = below),
     each LICENSED by citing claim_ids.

Emit ONLY the structured fields. No price, target, multiple-implied price,
valuation, or upside number anywhere."""


# A defensive price scanner for the inversion-context block (should be clean —
# it is fundamentals — but guard anyway per the no-emit-price invariant).
_PRICE_TOKEN_RE = re.compile(r"[\$€£¥]|\bUSD\b|\bprice target\b|\bfair value\b",
                             re.I)


def _pct(v: Any) -> str:
    try:
        return f"{float(v) * 100:.1f}%"
    except (TypeError, ValueError):
        return "n/a"


def _p(v: Any) -> str:
    """Render a percentile (0-100 or 0-1) as pXX prose."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "n/a"
    if f <= 1.0:
        f = f * 100.0
    return f"p{int(round(f))}"


def _inversion_context_str(inv: dict) -> str:
    """Render the price-blind inversion into an analyst-facing reference block:
    per-driver cohort percentiles + implied 5y CAGR + growth-durability +
    interpretation. Fundamentals only — NO dollars/prices. Scrubbed defensively.

    Returns a placeholder line when the inversion is not invertible/absent."""
    if not isinstance(inv, dict) or not inv.get("invertible"):
        return ("MARKET-IMPLIED FUNDAMENTALS: (not invertible for this name — "
                "reason from the base-rate prior + evidence only).")
    implied = inv.get("implied") or {}
    pdp = inv.get("per_driver_percentiles") or {}
    gd = inv.get("growth_durability_pct")
    interp = inv.get("interpretation") or ""

    lines = ["MARKET-IMPLIED FUNDAMENTALS (percentiles + growth/margin RATES — "
             "no prices):"]
    # per-driver percentiles: keys are driver labels → percentile
    if pdp:
        parts = []
        for k, v in pdp.items():
            parts.append(f"{k}={_p(v)}")
        lines.append("  Implied cohort percentile by driver: " + ", ".join(parts))
    c5 = implied.get("implied_5y_cagr")
    if c5 is not None:
        lines.append(f"  Implied 5y revenue CAGR: {_pct(c5)}"
                     + (f" (cohort {_p(pdp.get('implied_5y_cagr'))})"
                        if pdp.get("implied_5y_cagr") is not None else ""))
    tm = implied.get("terminal_margin")
    if tm is not None:
        lines.append(f"  Implied terminal operating margin: {_pct(tm)}")
    ms = implied.get("margin_start")
    if ms is not None:
        lines.append(f"  Current operating margin: {_pct(ms)}")
    if gd is not None:
        lines.append(f"  Growth-durability the price demands: {_p(gd)} of the "
                     "model's persistence range.")
    if interp:
        lines.append(f"  Interpretation (price-blind): {str(interp)[:400]}")

    text_out = "\n".join(lines)
    # Defensive scrub — should be a no-op (fundamentals), but the invariant is
    # that NO price token reaches the model. If one slipped through the
    # inversion's prose, redact the whole block to a safe placeholder.
    if _PRICE_TOKEN_RE.search(text_out) or fs._text_has_price(interp):
        log.warning("inversion-context contained a price token — redacted")
        return ("MARKET-IMPLIED FUNDAMENTALS: [redacted: contained a price] — "
                "reason from the base-rate prior + evidence only.")
    return text_out


# ---------------------------------------------------------------------------
# The analyst LLM seat runner — mirrors fs._run_llm_seat, adds the inversion
# block to the user prompt and swaps in the analyst contract.
# ---------------------------------------------------------------------------

def _run_analyst_seat(*, seat_id: str, provider: str, model: str,
                      pack: dict, claims: list[dict],
                      claims_by_id: dict[str, dict], inv: dict) -> dict:
    """One inversion-informed analyst seat: a SINGLE schema-enforced structured
    completion over the blind pack + claims + the inversion-context block. No
    tool loop, no retries. Returns a validated seat-output dict. Never raises."""
    seat_kind = "llm"
    out = fs._empty_seat_output(seat_id, seat_kind, model_id=model)
    system = _ANALYST_CONTRACT
    user = (
        fs._pack_context_str(pack, claims)
        + "\n\n" + _inversion_context_str(inv)
        + "\n\nAuthor your assumption set. Return ONLY the structured fields — "
          "notches (each citing claim_ids), p_exceed, fundamental_path, "
          "falsifiers. Emit no price, target, or valuation number anywhere."
    )
    try:
        if provider == "anthropic":
            from ..integrations.openai_llm import _call_claude
            raw = _call_claude(system, user, fs._SEAT_SCHEMA, model)
        elif provider == "openai":
            from ..integrations.openai_llm import _call_openai
            raw = _call_openai(system, user, fs._SEAT_SCHEMA, model)
        else:
            return {**out, "abstained": True,
                    "abstain_reason": f"unknown_provider:{provider}"}
    except Exception as e:
        log.warning("_run_analyst_seat(%s) LLM call failed: %s", seat_id, e)
        return {**out, "abstained": True, "abstain_reason": "llm_unavailable"}

    if not isinstance(raw, dict):
        return {**out, "abstained": True, "abstain_reason": "no_structured_output"}

    # FIREWALL: strip any price-typed key BEFORE reading anything (same as notch).
    clean, _stripped = fs._reject_price_fields(raw)
    out["notches"] = fs._normalize_notches(clean.get("notches"))
    out["p_exceed"] = fs._normalize_p_exceed(clean.get("p_exceed"))
    out["fundamental_path"] = fs._normalize_fundamental_path(
        clean.get("fundamental_path"))
    out["falsifiers"] = fs._normalize_falsifiers(clean.get("falsifiers"))
    if clean.get("abstained"):
        out["abstained"] = True
        out["abstain_reason"] = fs._sanitize_free_text(
            str(clean.get("abstain_reason") or "seat_abstained")[:120],
            field="abstain_reason")
    return fs._finalize_seat_output(out, claims_by_id)


# The analyst seat roster (rung (i) — 2 cross-family seats).
def _analyst_seat_specs() -> list[dict]:
    return [
        {"seat_id": "seat_analyst_a1", "provider": "anthropic", "model": _a1_model()},
        {"seat_id": "seat_analyst_a2", "provider": "openai", "model": _a2_model()},
    ]


# ---------------------------------------------------------------------------
# The pod orchestrator — mirrors fs.run_seats_for_symbol's structure/return,
# reusing its deterministic seats verbatim so ONLY the LLM layer differs.
# ---------------------------------------------------------------------------

def run_analyst_pod(
    symbol: str, region: str = "us", *,
    conn: Any = None, as_of: Any = None, run_llm: bool = True,
    seed: int = 12345,
) -> dict:
    """Run the analyst POD for one symbol on ONE blind pack. SAME return shape as
    forecast_seats.run_seats_for_symbol.

    Steps mirror run_seats_for_symbol, except the LLM layer is the 2
    inversion-informed analyst seats instead of the 4-5 persona notch seats. The
    deterministic seats are the SAME list, reused verbatim.

    When run_llm is False, the analyst seats abstain (like the persona seats do)
    → the pod degrades to deterministic-only, matching the notch path's
    clean-replay behavior. Never raises.
    """
    sym = (symbol or "").strip().upper()
    run_ts = datetime.now(timezone.utc).isoformat()
    result: dict[str, Any] = {
        "ok": True, "symbol": sym, "region": region, "run_ts": run_ts,
        "pack_content_hash": None, "leak_check": None,
        "seats": [], "n_seats": 0, "n_abstained": 0}
    if not sym:
        return {**result, "ok": False}

    owns_conn = conn is None
    try:
        if owns_conn:
            conn = fs.get_engine().connect()
    except Exception as e:
        log.debug("run_analyst_pod(%s) connect failed: %s", sym, e)
        return {**result, "ok": False}

    try:
        # 1. blind pack (identical to the notch path)
        from ..engines.quant_briefing import build_pack
        pack = build_pack(sym, region, blind=True, as_of=as_of, conn=conn)
        if not pack.get("ok"):
            return {**result, "ok": False, "reason": "pack_build_failed"}
        result["pack_content_hash"] = pack.get("content_hash")

        # 2. leak-check backstop (identical to the notch path)
        guarded_pack = pack
        leak_check = None
        abstain_llm = False
        if run_llm:
            try:
                from ..engines.expectations.pack_leak_check import guard_pack_for_seats
                g = guard_pack_for_seats(pack)
                guarded_pack = g.get("pack") or pack
                leak_check = g.get("leak_check")
                abstain_llm = bool(g.get("abstain_recommended"))
            except Exception as e:
                log.warning("run_analyst_pod(%s) leak-check failed: %s", sym, e)
        result["leak_check"] = leak_check

        # 3. claims (the citable vocabulary — identical to the notch path)
        claims: list[dict] = []
        claims_by_id: dict[str, dict] = {}
        try:
            from ..engines.expectations.claim_typer import type_claims
            ct = type_claims(sym, region, conn=conn)
            claims = ct.get("claims") or []
            claims_by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}
        except Exception as e:
            log.debug("run_analyst_pod(%s) claims failed: %s", sym, e)

        # 3b. the inversion context (the ONE new input for the analyst seats).
        # The prior_assembler computes the inversion internally but does NOT
        # surface the full result on the prior dict, so we re-call it directly
        # (price-blind; reads only sym/region/conn/as_of). Only needed when the
        # analyst LLM seats will actually run.
        inv: dict = {}
        if run_llm and not abstain_llm:
            try:
                from ..engines.expectations import expectations_inversion as xinv
                inv = xinv.invert_expectations(
                    sym, region, conn, anchor_date=as_of) or {}
            except Exception as e:
                log.debug("run_analyst_pod(%s) inversion failed: %s", sym, e)
                inv = {}

        seats: list[dict] = []

        # 4a. the 2 inversion-informed ANALYST LLM seats (rung (i)). Each is
        # individually contained — one seat raising abstains only itself.
        if run_llm:
            for spec in _analyst_seat_specs():
                if abstain_llm:
                    o = fs._empty_seat_output(spec["seat_id"], "llm",
                                              model_id=spec["model"])
                    seats.append({**o, "abstained": True,
                                  "abstain_reason": "pack_leak_abstain"})
                    continue
                try:
                    seats.append(_run_analyst_seat(
                        seat_id=spec["seat_id"], provider=spec["provider"],
                        model=spec["model"], pack=guarded_pack, claims=claims,
                        claims_by_id=claims_by_id, inv=inv))
                except Exception as e:
                    log.warning("run_analyst_pod(%s) analyst seat %s failed: %s",
                                sym, spec["seat_id"], e)
                    o = fs._empty_seat_output(spec["seat_id"], "llm",
                                              model_id=spec["model"])
                    seats.append({**o, "ok": False, "abstained": True,
                                  "abstain_reason": "seat_error"})

        # 4b. deterministic seats — REUSED VERBATIM from forecast_seats so the
        # ONLY variable vs the notch path is the LLM layer above. Same list, same
        # as_of threading, same containment.
        det_specs = [
            ("seat_consensus_implied",
             lambda: fs._seat_consensus_implied(conn, sym, region, as_of=as_of)),
            ("options_implied", lambda: fs._seat_options_implied(sym, region)),
            ("seat_scenario_prior", lambda: fs._seat_scenario_prior(conn, sym)),
            ("seat_factor_momentum",
             lambda: fs._seat_factor_momentum(conn, sym, as_of=as_of)),
            ("seat_naive", lambda: fs._seat_naive()),
        ]
        for sid, fn in det_specs:
            try:
                o = fn()
            except Exception as e:
                log.warning("run_analyst_pod(%s) det seat %s failed: %s",
                            sym, sid, e)
                o = {**fs._empty_seat_output(sid, "deterministic"), "ok": False,
                     "abstained": True, "abstain_reason": "seat_error"}
            seats.append(fs._finalize_seat_output(o, claims_by_id))

        result["seats"] = seats
        result["n_seats"] = len(seats)
        result["n_abstained"] = sum(1 for s in seats if s.get("abstained"))
        return result
    except Exception as e:
        log.warning("run_analyst_pod(%s) failed: %s", sym, e)
        return {**result, "ok": False, "error": str(e)}
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
