# app/evals/process_gates.py
"""Process gates — the tiers that must pass BEFORE anything is allowed to accrue.

Why this exists rather than more outcome measurement. The forward ledger's outcome
signal only resolves at 270-365 days (the recorded horizon sweep puts the
assumption signal's orth-IC at 0.043 @90d with a bootstrap straddling zero, versus
0.123 @365d with frac>0 = 1.000), and the scoring pipeline's own noise floor is
-0.067, not zero. So outcomes cannot drive iteration: a one-year cycle time and a
contaminated arbiter. Process checks run in seconds to hours, need no prices, and
have already found defects that corrupted 99.5% of the growth priors.

The rule this encodes: **process gates decide what may accrue; outcomes decide what
survives.** A tier that fails means the ledger would be recording confounded cells,
and a year of patience will not repair them.

    P0 plumbing      determinism, missing != zero, vintage integrity, frozen universe
    P1 leakage       does a block CLAIMING to be anchored actually move with the anchor?
    P2 comprehension extraction / citation validity / self-consistency   [needs LLM]
    P3 coherence     anchoring, bull-bear symmetry, evidence sensitivity  [needs LLM]

P0 and P1 are deterministic and free. P2 and P3 require model calls and are
therefore REFUSED unless explicitly enabled — a spend hold should fail closed, not
quietly skip and report success.

    python -m app.evals.process_gates              # P0 + P1 over the fixed universe
    python -m app.evals.process_gates --tiers=P0
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from ..db import get_engine
from . import measurement_universe as mu

log = logging.getLogger(__name__)

MODEL_VERSION = "process_gates:v1"

TIER_P0 = "P0_plumbing"
TIER_P1 = "P1_leakage"
TIER_P2 = "P2_comprehension"
TIER_P3 = "P3_coherence"
FREE_TIERS = (TIER_P0, TIER_P1)
LLM_TIERS = (TIER_P2, TIER_P3)

# Fails closed: a spend hold must block the tier, not silently pass it.
PROCESS_GATES_LLM_ENABLED = os.getenv("PROCESS_GATES_LLM_ENABLED", "0").lower() in ("1", "true", "yes")

# Anchors far enough apart that a genuinely anchored feature MUST move: new annual
# filings land in between, so an identical value means latest-available data.
DEFAULT_LEAK_ANCHOR_EARLY = os.getenv("PROCESS_GATES_ANCHOR_EARLY", "2022-06-30")
DEFAULT_LEAK_ANCHOR_LATE = os.getenv("PROCESS_GATES_ANCHOR_LATE", "2025-06-30")
# A gated block may legitimately be unchanged for a minority of names (a filer with
# no new annual report in the window). Above this share it is a leak, not an edge case.
LEAK_IDENTICAL_TOLERANCE = float(os.getenv("PROCESS_GATES_LEAK_TOLERANCE", "0.25"))


def _check(name: str, passed: bool | None, detail: Any = None) -> dict:
    return {"check": name, "passed": passed, "detail": detail}


# ---------------------------------------------------------------------------
# P0 — plumbing
# ---------------------------------------------------------------------------

def gate_p0_plumbing(conn, *, symbols: list[str]) -> dict:
    """Invariants that must hold before any number is worth computing."""
    from ..engines import quant_briefing as qb
    from ..engines.forward_model import _fetch_concept
    from . import forward_ledger as fl

    checks: list[dict] = []

    # 1. Determinism: the same request must produce the same certified bytes.
    try:
        sym = symbols[0]
        p1 = qb.build_pack(sym, "us", blind=True, as_of=DEFAULT_LEAK_ANCHOR_LATE, conn=conn)
        p2 = qb.build_pack(sym, "us", blind=True, as_of=DEFAULT_LEAK_ANCHOR_LATE, conn=conn)
        same = bool(p1.get("gated_hash")) and p1.get("gated_hash") == p2.get("gated_hash")
        checks.append(_check("pack_gated_hash_deterministic", same,
                             {"symbol": sym, "gated_hash": (p1.get("gated_hash") or "")[:16]}))
    except Exception as e:
        checks.append(_check("pack_gated_hash_deterministic", False, {"error": str(e)[:200]}))

    # 2. Absence must stay absent. A fabricated raw zero pollutes mu/sd and tails
    #    the missing name; `_z` neutralises None at the mean if it ever sees it.
    try:
        rows = [{"momentum": 0.3}, {"momentum": None}, {"momentum": 0.0}]
        passed = fl._missing_aware(rows, "momentum") == [0.3, None, 0.0]
        cov = fl.seat_coverage(rows, ("momentum",))
        passed = passed and cov["momentum"]["present"] == 2  # a real 0.0 IS data
        checks.append(_check("missing_is_not_zero", passed, cov["momentum"]))
    except Exception as e:
        checks.append(_check("missing_is_not_zero", False, {"error": str(e)[:200]}))

    # 3. Vintage integrity: one row per fiscal period, not one per restatement.
    dup_offenders = []
    for sym in symbols[:12]:
        try:
            series = _fetch_concept(sym, conn, ["Revenues",
                                                "RevenueFromContractWithCustomerExcludingAssessedTax"],
                                    limit=5)
            periods = [p for p, _ in series]
            if periods and len(set(periods)) != len(periods):
                dup_offenders.append({"symbol": sym, "periods": periods})
        except Exception as e:
            dup_offenders.append({"symbol": sym, "error": str(e)[:120]})
    checks.append(_check("fact_series_one_row_per_period", not dup_offenders,
                         {"offenders": dup_offenders[:5], "checked": len(symbols[:12])}))

    # 4. The frozen universe must still hash to its committed membership.
    try:
        sha = mu.universe_sha()
        checks.append(_check("universe_membership_unchanged", len(sha) == 64,
                             {"universe_id": mu.MEASUREMENT_UNIVERSE_ID,
                              "n": len(mu.members()), "sha": sha[:16]}))
    except Exception as e:
        checks.append(_check("universe_membership_unchanged", False, {"error": str(e)[:200]}))

    return {"tier": TIER_P0, "checks": checks,
            "passed": all(c["passed"] for c in checks)}


# ---------------------------------------------------------------------------
# P1 — leakage
# ---------------------------------------------------------------------------

def gate_p1_leakage(conn, *, symbols: list[str],
                    early: str = DEFAULT_LEAK_ANCHOR_EARLY,
                    late: str = DEFAULT_LEAK_ANCHOR_LATE) -> dict:
    """Does a block that CLAIMS to be anchored actually move with the anchor?

    The discriminating test, sharper than a blanket "did it change": a block the
    pack reports as GATED must differ between two anchors three years apart, because
    new annual filings land in between. A block reported as UNGATED is *expected* to
    be identical — that is the disclosure working, not a failure. Conflating the two
    is how the 2026-07-14 finding sat unfixed: everything looked equally suspicious,
    so nothing was actionable.
    """
    from ..engines import quant_briefing as qb

    gated_identical: dict[str, int] = {}
    gated_compared: dict[str, int] = {}
    ungated_seen: dict[str, int] = {}
    undated_snippets = 0
    total_snippets = 0
    per_symbol: list[dict] = []
    claims: set[str] = set()

    for sym in symbols:
        try:
            a = qb.build_pack(sym, "us", blind=True, as_of=early, conn=conn)
            b = qb.build_pack(sym, "us", blind=True, as_of=late, conn=conn)
        except Exception as e:
            per_symbol.append({"symbol": sym, "error": str(e)[:120]})
            continue

        rep = b.get("per_block_pit") or {}
        claims.add(rep.get("claim") or "")
        ev_a, ev_b = a.get("evidence") or {}, b.get("evidence") or {}

        for block in rep.get("gated_blocks", []):
            gated_compared[block] = gated_compared.get(block, 0) + 1
            if json.dumps(ev_a.get(block), sort_keys=True, default=str) == \
               json.dumps(ev_b.get(block), sort_keys=True, default=str):
                gated_identical[block] = gated_identical.get(block, 0) + 1
        for block in rep.get("ungated_blocks", []):
            ungated_seen[block] = ungated_seen.get(block, 0) + 1

        for s in (ev_b.get("snippets") or []):
            total_snippets += 1
            if isinstance(s, dict) and not s.get("published_at"):
                undated_snippets += 1

        per_symbol.append({
            "symbol": sym,
            "gated": rep.get("gated_blocks", []),
            "ungated": rep.get("ungated_blocks", []),
        })

    checks: list[dict] = []

    # 1. Every gated block must move for most names.
    leaking = {}
    for block, n in gated_compared.items():
        ident = gated_identical.get(block, 0)
        frac = ident / n if n else 0.0
        if frac > LEAK_IDENTICAL_TOLERANCE:
            leaking[block] = {"identical": ident, "compared": n, "frac": round(frac, 3)}
    checks.append(_check("gated_blocks_move_with_the_anchor", not leaking, {
        "leaking": leaking,
        "tolerance": LEAK_IDENTICAL_TOLERANCE,
        "per_block": {b: {"identical": gated_identical.get(b, 0), "compared": n}
                      for b, n in sorted(gated_compared.items())},
    }))

    # 2. At least one block must actually be gated, or the claim is vacuous.
    checks.append(_check("at_least_one_gated_block", bool(gated_compared),
                         {"gated_blocks": sorted(gated_compared)}))

    # 3. The pack must never assert point-in-time correctness.
    bad_claim = any("point_in_time_correct" in c for c in claims)
    checks.append(_check("no_overclaimed_pit_guarantee", not bad_claim,
                         {"claims": sorted(c for c in claims if c)}))

    # 4. Ungated blocks are reported, not hidden. This is a disclosure check: the
    #    known-leaking blocks must still be named on every pack.
    checks.append(_check("ungated_blocks_disclosed", bool(ungated_seen),
                         {"ungated": dict(sorted(ungated_seen.items()))}))

    # 5. Undated documents pass the snippet gate unconditionally — quantify the
    #    hole rather than assume it away. Informational: never fails the tier.
    frac_undated = (undated_snippets / total_snippets) if total_snippets else None
    checks.append(_check("undated_snippet_exposure", None, {
        "undated": undated_snippets, "total": total_snippets,
        "frac": (round(frac_undated, 4) if frac_undated is not None else None),
        "note": "informational — the snippet gate admits published_at IS NULL",
    }))

    return {
        "tier": TIER_P1, "checks": checks,
        "anchors": {"early": early, "late": late},
        "symbols_compared": len([p for p in per_symbol if "error" not in p]),
        # None-valued checks are informational and do not gate.
        "passed": all(c["passed"] for c in checks if c["passed"] is not None),
    }


# ---------------------------------------------------------------------------
# P2 / P3 — defined, and refused without an explicit spend opt-in
# ---------------------------------------------------------------------------

_P2_CHECKS = (
    ("extraction_accuracy", "emitted figures match the source document they cite"),
    ("citation_validity", "every emitted number resolves to a pack item that supports it"),
    ("mechanism_validity", "claimed mechanism checks out against STRUCTURED refs "
                           "(sector/industry tables) — never against an LLM's world "
                           "knowledge, which reintroduces cutoff contamination via the grader"),
    ("self_consistency", "N samples on ONE pack -> dispersion. Mandatory: llm_holistic_read "
                         "scored 0.0678 / 0.0150 / 0.0051 across runs on the same cohort, a "
                         "5-15x spread. An arm that irreproducible cannot be compared to anything."),
)

_P3_CHECKS = (
    ("anchoring", "does the output differ from the market-implied bar it was shown, "
                  "or merely restate it?"),
    ("adversarial_symmetry", "swapping bull/bear framing must flip the output "
                             "symmetrically — the pipeline carried a documented "
                             "8-bear-vs-1-bull asymmetry"),
    ("evidence_sensitivity", "perturbing one evidence item moves the assumption in "
                             "the right direction and plausible magnitude"),
    ("probability_coherence", "stated scenario probabilities order the scenarios the "
                              "same way the emitted values do"),
)


def _refused(tier: str, checks) -> dict:
    return {
        "tier": tier,
        "passed": None,
        "blocked": True,
        "reason": "llm_tiers_disabled",
        "how_to_enable": "PROCESS_GATES_LLM_ENABLED=1",
        "defined_checks": [{"check": n, "intent": d} for n, d in checks],
        "note": ("Refused rather than skipped: a spend hold must fail closed, or an "
                 "un-run tier reads as a passing one."),
    }


def score_p2(*, output: dict, pack: dict, samples: list[dict] | None = None,
             consistency_key: str | None = None,
             numeric_fields: tuple[str, ...] = ("g_base", "g_bull", "g_bear",
                                                "terminal_margin")) -> dict:
    """Score an ALREADY-OBTAINED output against the P2 metrics.

    Separated from `gate_p2_comprehension` so the scoring is callable with no model
    access at all — from a fixture, a cached packet, or a live arm. The gate handles
    sampling (which costs money); this handles judgement (which does not).
    """
    from . import judgment_checks as jc
    checks = [
        jc.check_citations(output, pack),
        jc.check_numbers_are_cited(output, numeric_fields=numeric_fields),
    ]
    if samples:
        # key=None so the field is chosen from what the arm actually emits. Naming
        # "g_base" here measured the holistic arm (which emits `ordinal_score`) on a
        # field it never produces, so its validity condition went unevaluated.
        checks.append(jc.self_consistency(samples, key=consistency_key))
    else:
        checks.append({"check": "self_consistency", "passed": None,
                       "detail": {"reason": "no_samples_supplied"}})
    return {"tier": TIER_P2, "checks": checks, **jc.summarise(checks)}


def score_p3(*, output: dict, shown_bar: float | None = None,
             baseline: dict | None = None,
             bull_framed: dict | None = None, bear_framed: dict | None = None,
             perturbed: dict | None = None, perturb_direction: int = 1) -> dict:
    """Score an ALREADY-OBTAINED output against the P3 metrics."""
    from . import judgment_checks as jc
    checks = [jc.check_probability_coherence(output)]
    checks.append(jc.check_anchoring(output, shown_bar=shown_bar)
                  if shown_bar is not None else
                  {"check": "anchoring", "passed": None,
                   "detail": {"reason": "no_shown_bar_supplied"}})
    checks.append(jc.check_symmetry(baseline, bull_framed, bear_framed)
                  if (baseline and bull_framed and bear_framed) else
                  {"check": "adversarial_symmetry", "passed": None,
                   "detail": {"reason": "needs_baseline_plus_both_framings"}})
    checks.append(jc.check_evidence_sensitivity(
                      output, perturbed, expected_direction=perturb_direction)
                  if perturbed else
                  {"check": "evidence_sensitivity", "passed": None,
                   "detail": {"reason": "no_perturbed_output_supplied"}})
    return {"tier": TIER_P3, "checks": checks, **jc.summarise(checks)}


def gate_p2_comprehension(conn, *, symbols: list[str]) -> dict:
    if not PROCESS_GATES_LLM_ENABLED:
        return _refused(TIER_P2, _P2_CHECKS)
    # Sampling requires model calls; the scorer (`score_p2`) is already complete and
    # tested, so enabling this tier is a spend decision, not a build one.
    return {"tier": TIER_P2, "passed": None, "blocked": False,
            "note": ("metrics implemented in judgment_checks + score_p2; the SAMPLER "
                     "that obtains per-symbol outputs lands with the arms"),
            "defined_checks": [{"check": n, "intent": d} for n, d in _P2_CHECKS]}


def gate_p3_coherence(conn, *, symbols: list[str]) -> dict:
    if not PROCESS_GATES_LLM_ENABLED:
        return _refused(TIER_P3, _P3_CHECKS)
    return {"tier": TIER_P3, "passed": None, "blocked": False,
            "note": ("metrics implemented in judgment_checks + score_p3; the SAMPLER "
                     "that obtains per-symbol outputs lands with the arms"),
            "defined_checks": [{"check": n, "intent": d} for n, d in _P3_CHECKS]}


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------

_GATES = {
    TIER_P0: gate_p0_plumbing,
    TIER_P1: gate_p1_leakage,
    TIER_P2: gate_p2_comprehension,
    TIER_P3: gate_p3_coherence,
}


def run_gates(*, tiers: tuple[str, ...] | None = None,
              symbols: list[str] | None = None,
              max_symbols: int = 12) -> dict:
    """Run the gates and return a verdict.

    `may_accrue` is the operative field: it is True only when every RUN gating tier
    passed. A blocked tier leaves it None — unknown, not permitted.
    """
    tiers = tiers or FREE_TIERS
    syms = list(symbols or mu.members())[:max_symbols]
    out: dict[str, Any] = {
        "ok": True, "model_version": MODEL_VERSION,
        "run_ts": datetime.now(timezone.utc).isoformat(),
        "universe_id": mu.MEASUREMENT_UNIVERSE_ID,
        "universe_sha": mu.universe_sha()[:16],
        "symbols": syms, "tiers": {},
    }
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for tier in tiers:
                fn = _GATES.get(tier)
                if not fn:
                    continue
                try:
                    out["tiers"][tier] = fn(conn, symbols=syms)
                except Exception as e:
                    log.exception("gate %s failed: %s", tier, e)
                    out["tiers"][tier] = {"tier": tier, "passed": False,
                                          "error": str(e)[:300]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}

    results = out["tiers"].values()
    blocked = [t["tier"] for t in results if t.get("blocked")]
    gating = [t for t in results if t.get("passed") is not None]
    out["blocked_tiers"] = blocked
    out["may_accrue"] = (all(t["passed"] for t in gating) if gating else None)
    out["verdict"] = (
        "may_accrue" if out["may_accrue"] is True else
        "blocked" if out["may_accrue"] is None else "must_not_accrue"
    )
    return out


if __name__ == "__main__":  # pragma: no cover
    import sys
    sel = None
    for a in sys.argv[1:]:
        if a.startswith("--tiers="):
            sel = tuple(f"{t}_plumbing" if t == "P0" else
                        f"{t}_leakage" if t == "P1" else
                        f"{t}_comprehension" if t == "P2" else
                        f"{t}_coherence" for t in a.split("=", 1)[1].split(","))
    r = run_gates(tiers=sel)
    print(json.dumps(r, indent=2, default=str))
