# app/engines/expectations/abstention.py
"""Expectations Engine Phase 3 (PR-3.4) — the first-class abstention gate.

Abstention is a VALID outcome, not a failure. A calibrated engine that knows
when it does NOT know is more valuable than one that always answers. The gate
below decides, from the aggregated seats + prior + calibration state, whether to
PUBLISH a distribution or ABSTAIN — and records the trigger so abstention can be
regret-tracked later (did the names we abstained on move in a way we'd have
scored well/badly on?).

Triggers (ANY fires → abstain):

  1. SPARSE COHORT (n < 30). The base-rate cohort backing the driver priors is
     too thin to trust — the prior itself is low-confidence (fell back to a
     coarse parent with widened sd). We don't publish a confident distribution
     off a cohort we can't populate.

  2. SEAT IQR > THRESHOLD (seats disagree wildly). When the grader seats'
     notches on the same driver span a wide inter-quartile range, the evidence
     is genuinely contested — a single published distribution would paper over a
     real disagreement. Abstain rather than average away the conflict.

  3. SECTOR NOT FCF-INVERTIBLE WITHOUT COMPS DEPTH. Banks / REITs / insurance
     (the inversion's not-invertible set) need a residual-income / comps model we
     haven't built for the distribution path — the FCF DCF is invalid, so we
     abstain rather than publish garbage.

  4. TRAILING PER-CELL SKILL < THE NAIVE SEAT. If, on this (sector, horizon)
     cell, our aggregated forecast has historically scored WORSE than the naive
     no-change baseline, we have negative edge here — publish the naive baseline
     view (abstain from the "engine has an edge" claim).

  5. INTEGRITY FLAG. A leak-check abstain recommendation, a degenerate/floored
     distribution (entropy collapse), or a pipeline integrity flag fired
     upstream — abstain rather than publish a compromised number.

Returns a structured decision {abstain: bool, reasons: [...], ...} — never
raises. The pipeline persists the decision (a valid ledger outcome).
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)


# ── Thresholds (env-overridable) ────────────────────────────────────────────

def _min_cohort_n() -> int:
    try:
        return max(1, int(os.getenv("XE_ABSTAIN_MIN_COHORT_N", "30")))
    except ValueError:
        return 30


def _abstain_on_low_confidence() -> bool:
    """Whether a base-rate cohort merely FLAGGED low_confidence (it fell back to a
    coarser parent but still has n >= the floor) should trigger abstention.

    OFF by default. A single fallback to e.g. sector×size with 50-70 observations
    is a VALID — if wider — base rate: the prior already widens the sd to reflect
    the lower confidence, so the honest response is to publish a wider interval,
    NOT to abstain. The genuine-thinness gates (no_cohort / global / n<floor) still
    fire regardless. Abstaining on every fallback abstained on ~100% of names
    (every mega-cap's full sector×size×growth cell is thin → universal fallback),
    which starves the burn-in ledger of any scoreable forecast. Kept as a tunable
    for a future calibration posture."""
    return os.getenv("XE_ABSTAIN_ON_LOW_CONFIDENCE", "0").lower() in ("1", "true", "yes")


def _max_seat_iqr() -> float:
    """Onset of seat disagreement (in notch units). At or below this the seats
    agree enough to publish a normal distribution. 3 notches = 0.75σ of spread.
    Between this and _max_seat_iqr_hard() the name is CONTESTED (soft) — see below."""
    try:
        return max(0.5, float(os.getenv("XE_ABSTAIN_MAX_SEAT_IQR", "3.0")))
    except ValueError:
        return 3.0


def _max_seat_iqr_hard() -> float:
    """Above this notch IQR the seats disagree so wildly we HARD-abstain. BETWEEN
    _max_seat_iqr() and this, the name is CONTESTED: rather than a blank abstention
    we publish a WIDENED, explicitly low-conviction 'the evidence is genuinely
    split' distribution (never a blank card). Only truly extreme disagreement
    (> this) abstains outright. 5 notches ≈ 1.25σ. Floored at the soft threshold so
    a misconfiguration can never make hard < soft."""
    try:
        return max(_max_seat_iqr(),
                   float(os.getenv("XE_ABSTAIN_MAX_SEAT_IQR_HARD", "5.0")))
    except ValueError:
        return max(_max_seat_iqr(), 5.0)


def _skill_below_naive_threshold() -> float:
    """A cell's skill below this (0.5 = parity with naive) with a MATURE n counts
    as 'below the naive seat' → abstain from the edge claim."""
    try:
        return float(os.getenv("XE_ABSTAIN_SKILL_FLOOR", "0.5"))
    except ValueError:
        return 0.5


def _degenerate_target_guard_enabled() -> bool:
    """Kill-switch shared with expectations_pipeline: XE_DEGENERATE_TARGET_GUARD=0
    reverts the gate to its pre-fix behaviour (collapsed_band only)."""
    return os.getenv("XE_DEGENERATE_TARGET_GUARD", "1").lower() not in ("0", "false", "no")


def _degenerate_reason(quantiles: dict, spot: Any) -> str | None:
    """Shared degeneracy detector, or the legacy collapsed-band-only check when
    the guard is switched off. Never raises."""
    try:
        from . import common
        if _degenerate_target_guard_enabled():
            return common.degenerate_target_reason(quantiles, spot)
        p10, p90 = quantiles.get("p10"), quantiles.get("p90")
        if p10 is not None and p90 is not None and float(p90) <= float(p10) * 1.001:
            return "collapsed_band"
        return None
    except Exception:
        return None


def _min_used_seats() -> int:
    """Below this many non-abstaining seats, there isn't enough independent
    evidence to publish (a lone seat is not an ensemble)."""
    try:
        return max(1, int(os.getenv("XE_ABSTAIN_MIN_USED_SEATS", "2")))
    except ValueError:
        return 2


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------

def evaluate(*, symbol: str, region: str, prior: dict, aggregate_result: dict,
             seats: list[dict] | None = None, cal_map: dict | None = None,
             cell_skill: dict[str, dict] | None = None,
             leak_check: dict | None = None,
             integrity_flags: list[str] | None = None) -> dict:
    """Decide whether to abstain for one symbol. Returns:

      {abstain: bool, reasons: [str], triggers: {name: detail}, regret_key: str}

    `abstain=True` means the pipeline should record an abstention outcome instead
    of publishing the distribution. Multiple triggers can fire; all are recorded.
    Never raises."""
    reasons: list[str] = []
    soft_flags: list[str] = []   # non-abstaining "contested" markers (publish, widened)
    triggers: dict[str, Any] = {}
    sym = (symbol or "").strip().upper()

    try:
        # --- 3. sector not FCF-invertible (also covers prior abstentions) ---
        if not isinstance(prior, dict) or not prior.get("invertible"):
            reason = (prior or {}).get("reason", "prior_not_invertible")
            reasons.append(f"prior_not_invertible:{reason}")
            triggers["sector_not_invertible"] = reason
            # a not-invertible prior is a HARD abstain — nothing else matters
            return _decision(sym, region, True, reasons, triggers, prior)

        if not isinstance(aggregate_result, dict) or not aggregate_result.get("invertible"):
            reasons.append("aggregate_not_invertible")
            triggers["aggregate_not_invertible"] = (aggregate_result or {}).get("reason")
            return _decision(sym, region, True, reasons, triggers, prior)

        # --- 5. integrity flags (leak-check, degenerate distribution, upstream) ---
        if leak_check and leak_check.get("abstain_recommended"):
            reasons.append("integrity:pack_leak_abstain")
            triggers["pack_leak_abstain"] = True
        for flag in (integrity_flags or []):
            reasons.append(f"integrity:{flag}")
            triggers.setdefault("integrity_flags", []).append(flag)
        # degenerate distribution: p90 collapsed to the floor / p10==p90, the
        # MEDIAN pinned onto p10 (the spot-relative published clamp bound both
        # p10 and p50 — the "base == low, upside exactly -65%" shape), or the
        # median landing exactly on a clamp bound. All are clamp artifacts, not
        # valuations. common.degenerate_target_reason is the shared detector the
        # pipeline's persistence guard uses too, so the gate and the write path
        # can never disagree about what counts as degenerate.
        q = (aggregate_result.get("fair_value") or {}).get("quantiles") or {}
        p10, p50, p90 = q.get("p10"), q.get("p50"), q.get("p90")
        if p50 is None or p50 <= 0:
            reasons.append("integrity:degenerate_p50")
            triggers["degenerate_p50"] = p50
        else:
            degen = _degenerate_reason(q, (prior or {}).get("spot"))
            if degen:
                reasons.append(f"integrity:{degen}")
                triggers[degen] = {"p10": p10, "p50": p50, "p90": p90,
                                   "spot": (prior or {}).get("spot")}

        # --- 1. sparse cohort (thin base rates behind the driver priors) ---
        sparse = _cohort_is_sparse(prior)
        if sparse:
            reasons.append("sparse_cohort")
            triggers["sparse_cohort"] = sparse

        # --- 2. seats disagree (any driver's notch IQR over the onset) ---
        #   soft band (soft < IQR <= hard): CONTESTED — publish a widened,
        #     explicitly low-conviction distribution (never a blank card).
        #   hard band (IQR > hard): genuine wild disagreement — HARD abstain.
        max_iqr, iqr_driver = _max_driver_iqr(aggregate_result)
        if max_iqr is not None and max_iqr > _max_seat_iqr():
            _detail = {"driver": iqr_driver, "iqr": max_iqr,
                       "soft_threshold": _max_seat_iqr(),
                       "hard_threshold": _max_seat_iqr_hard()}
            if max_iqr > _max_seat_iqr_hard():
                reasons.append("seats_disagree")
                triggers["seats_disagree"] = _detail
            else:
                soft_flags.append("seats_contested")
                triggers["seats_contested"] = _detail

        # not enough independent seats to form an ensemble
        n_used = int(aggregate_result.get("n_seats_used") or 0)
        if n_used < _min_used_seats():
            reasons.append("too_few_seats")
            triggers["too_few_seats"] = {"n_used": n_used,
                                         "min": _min_used_seats()}

        # --- 4. trailing per-cell skill below the naive seat (mature n only) ---
        below = _skill_below_naive(cell_skill)
        if below:
            reasons.append("below_naive_skill")
            triggers["below_naive_skill"] = below

        abstain = len(reasons) > 0
        return _decision(sym, region, abstain, reasons, triggers, prior,
                         soft_flags=soft_flags)
    except Exception as e:
        log.warning("abstention.evaluate(%s) failed: %s", sym, e)
        # fail-open-to-publish would be wrong for a safety gate; fail to ABSTAIN.
        # But an evaluate_error is a CODE BUG, not a calibrated "we don't know" —
        # flag it distinctly (gate_error=True) so a systematic gate malfunction
        # can't hide as a legitimate abstention on dashboards/alerts.
        d = _decision(sym, region, True, ["evaluate_error"],
                      {"error": str(e)}, prior)
        d["gate_error"] = True
        log.error("abstention.evaluate(%s) gate_error: %s", sym, e)
        return d


def _decision(symbol: str, region: str, abstain: bool, reasons: list[str],
              triggers: dict, prior: dict, soft_flags: list[str] | None = None) -> dict:
    """Assemble the decision + a regret-tracking key (so a later job can join the
    abstention to the eventual realized outcome and measure whether abstaining
    was the right call).

    `contested` is a NON-abstaining soft flag: the pipeline still PUBLISHES the
    name, but widens the interval + badges it low-conviction. A hard abstain always
    wins over contested (contested is only meaningful when abstain is False)."""
    soft_flags = soft_flags or []
    return {
        "abstain": bool(abstain),
        "contested": bool(soft_flags) and not abstain,
        "soft_flags": soft_flags,
        "reasons": reasons,
        "triggers": triggers,
        "gate_error": False,
        # the regret key ties this abstention to a scoreable cell — a later job
        # can ask "did names we abstained on in this cell move in a way we'd have
        # scored well on?" (abstention regret).
        "regret_key": f"{symbol}|{region}|{(prior or {}).get('sector') or 'ALL'}",
        "sector": (prior or {}).get("sector"),
        "cohort_key": (prior or {}).get("cohort_key"),
    }


# ---------------------------------------------------------------------------
# Trigger helpers
# ---------------------------------------------------------------------------

def _cohort_is_sparse(prior: dict) -> dict | None:
    """True (with detail) when the cohort backing the medium-term growth prior is
    below the min-n floor, flagged low_confidence, or fell back to a coarse
    parent. Reads the prior's captured provenance (prior_assembler now threads
    n / low_confidence / fell_back / cohort_level from base_rate_engine.get_prior
    into _detail.growth_2_5). Falls back to no-cohort when the prior couldn't
    assign one."""
    if prior.get("no_cohort"):
        return {"reason": "no_cohort"}
    detail = prior.get("_detail") or {}
    g25 = detail.get("growth_2_5") or {}
    # cohort_level == 'global' means we fell all the way back — sparse
    lvl = g25.get("cohort_level")
    if lvl == "global":
        return {"reason": "global_fallback_cohort", "cohort_level": lvl}
    # explicit n below the floor → sparse (now actually populated by the prior).
    n = g25.get("n")
    if n is not None:
        try:
            if int(n) < _min_cohort_n():
                return {"reason": "cohort_n_below_floor", "n": int(n),
                        "floor": _min_cohort_n()}
        except (TypeError, ValueError):
            pass
    # base_rate_engine flags low_confidence + fell_back when it had to widen the
    # sd off a coarse parent cohort. That is NOT by itself a reason to abstain: a
    # fallback cohort that still clears the n floor (checked above) is a valid,
    # wider base rate the prior already reflects via a widened sd. This trigger is
    # OFF by default (see _abstain_on_low_confidence) — enabling it abstained on
    # ~100% of names since every mega-cap falls back at least one level.
    if g25.get("low_confidence") and _abstain_on_low_confidence():
        return {"reason": "cohort_low_confidence", "cohort_level": lvl,
                "fell_back": bool(g25.get("fell_back"))}
    return None


def _max_driver_iqr(aggregate_result: dict) -> tuple[float | None, str | None]:
    """Largest per-driver notch IQR across the aggregated drivers + which driver.
    The aggregator records notch_iqr per driver in `posteriors`."""
    posteriors = aggregate_result.get("posteriors") or {}
    best_iqr = None
    best_driver = None
    for drv, stat in posteriors.items():
        iqr = stat.get("notch_iqr")
        if iqr is None:
            continue
        try:
            iqr = float(iqr)
        except (TypeError, ValueError):
            continue
        # only meaningful when >=2 seats actually voted on this driver
        if int(stat.get("n_seats") or 0) < 2:
            continue
        if best_iqr is None or iqr > best_iqr:
            best_iqr = iqr
            best_driver = drv
    return best_iqr, best_driver


def _skill_below_naive(cell_skill: dict[str, dict] | None) -> dict | None:
    """True (with detail) when the AGGREGATE cell (the 'engine' seat, if present)
    has a MATURE resolved-outcome count and a skill below the naive floor. We
    look for the aggregate/engine cell first; absent → no negative-edge signal
    (cold-start: don't abstain on skill we haven't measured)."""
    if not cell_skill:
        return None
    floor = _skill_below_naive_threshold()
    min_n = _min_cohort_n()
    # the engine's own cell may be recorded under 'expectations_engine' or
    # 'aggregate'; if not present, look for any seat that is BOTH mature AND below
    # naive — but only the engine's own below-naive is an abstain trigger. Prefer
    # the engine cell.
    for key in ("expectations_engine:v1", "expectations_engine", "aggregate"):
        cell = cell_skill.get(key)
        if not cell:
            continue
        n = int(cell.get("n_resolved") or 0)
        skill = cell.get("skill")
        if n >= min_n and skill is not None:
            try:
                if float(skill) < floor:
                    return {"cell": key, "skill": float(skill), "n": n,
                            "floor": floor}
            except (TypeError, ValueError):
                pass
    return None
