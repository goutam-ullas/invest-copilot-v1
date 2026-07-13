# app/engines/expectations/forecast_aggregator.py
"""Expectations Engine Phase 3 (PR-3.4) — seat AGGREGATION.

Combines the price-blind grader SEATS (forecast_seats.fetch_seats) into a single
posterior per-driver distribution, then rolls that posterior through the kept
Monte-Carlo DCF kernel (forward_model.run_dcf_distribution) to produce the
`expectations_engine:v1` fair-value + return distribution.

The aggregation is deterministic and does NOT call any LLM (the seats already
ran; this is one cheap pass over their cached outputs). It has four load-bearing
mechanisms, in order:

  1. SKILL-WEIGHTED MEDIAN NOTCH (per driver).
     For each driver, collect every seat's notch (in 0.25σ units, sign-carrying).
     Weight each seat by its trailing per-cell proper-scoring SKILL
     (expectations_cell_skill). Below n=30 resolved outcomes the weight is
     SHRUNK to EQUAL (cold-start: nobody has a track record yet, so no seat is
     allowed to dominate). Each seat's weight is CAPPED at 0.35 of the total so
     even a high-skill seat can't run the table. Take the weighted MEDIAN of the
     notches → the driver's aggregated notch shift (in σ units).

  2. MAUBOUSSIN SHRINKAGE toward the prior.
     Convert the aggregated notch shift to a driver value delta (notch × 0.25 ×
     prior_sd), producing the "shifted" driver value. Then move the PRIOR mean
     toward that shifted value by the DIRECT cohort persistence r
     (base_rate_engine.get_prior → r_direct):

         posterior_mean = prior_mean + r_direct × (shifted − prior_mean)

     For growth (r≈0) the evidence barely moves the base rate; for margins/ROIC
     (r high) it moves most of the way. This is the SAME shrinkage the redesign
     rests on (bre.shrink), applied to the seat-shifted value.

  3. DISPERSION → VARIANCE WIDENING ONLY (never a mean move).
     The seats' DISAGREEMENT (spread of their notches on a driver) widens the
     posterior VARIANCE — it NEVER moves the posterior mean. Wide seat spread →
     wider prior_sd → a wider fair-value distribution (honest uncertainty). A
     tight consensus of seats does not narrow below the prior floor.

  4. VINCENTIZED QUANTILE AVERAGING of the seat fundamental paths.
     Where seats emit a RELATIVE fundamental_path (per-quarter p10/p50/p90),
     combine them by averaging the QUANTILE FUNCTIONS (Vincentization): the
     aggregate pXX at quarter q is the mean of the seats' pXX at q. This
     preserves the shape of the combined predictive distribution far better than
     averaging densities. (Diagnostic only — the DCF fair value comes from the
     posterior driver means/sds, not the fundamental path.)

Output: the posterior driver dict (means/sds mutated onto a COPY of the prior)
rolled through run_dcf_distribution → the aggregated fair-value distribution +
the Vincentized fundamental path + full provenance.

Engine contract: returns {"ok": bool, ...}; never raises. Pure read of seats +
prior; no LLM; no writes (the pipeline persists).
"""
from __future__ import annotations

import logging
import math
import os
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from . import base_rate_engine as bre

log = logging.getLogger(__name__)

# The four citable drivers (mirror forecast_seats.DRIVERS). Each maps to a
# param location in the prior object.
DRIVERS = ("growth_y1", "growth_2_5", "margin", "terminal")

# One notch = 0.25σ (mirror forecast_seats).
_NOTCH_SIGMA = 0.25

# ── Aggregation tunables (env-overridable; defaults are the spec) ───────────

def _min_skill_n() -> int:
    """Below this many resolved outcomes for a cell, its weight shrinks to EQUAL
    (cold-start: no seat has earned a differential weight yet)."""
    try:
        return max(1, int(os.getenv("XE_AGG_MIN_SKILL_N", "30")))
    except ValueError:
        return 30


def _weight_cap() -> float:
    """Max fraction of the total weight any single seat may carry (so no seat
    dominates even with high measured skill)."""
    try:
        return _clamp(float(os.getenv("XE_AGG_WEIGHT_CAP", "0.35")), 0.05, 1.0)
    except Exception:
        return 0.35


def _dispersion_widen_k() -> float:
    """How strongly seat disagreement widens the posterior variance. The
    additive variance term is (k × notch_iqr_sigma)² on top of the prior sd."""
    try:
        return _clamp(float(os.getenv("XE_AGG_DISPERSION_WIDEN_K", "0.4")), 0.0, 3.0)
    except Exception:
        return 0.4


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# Skill lookup (the weight input). Empty table → equal weights (cold-start).
# ---------------------------------------------------------------------------

def _fetch_cell_skill(conn, sector: str | None, horizon_days: int,
                      object_type: str = "price_quantiles") -> dict[str, dict]:
    """Read expectations_cell_skill for a (sector, horizon, object) → {seat_id:
    {skill, n_resolved}}. Falls back to the sector-agnostic 'ALL' rows when a
    seat has no sector-specific cell. Returns {} (→ equal weights) on any error
    or an empty/absent table. Never raises."""
    out: dict[str, dict] = {}
    sec = bre.norm_sector(sector) if sector else "ALL"
    try:
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT seat_id, skill, n_resolved, sector "
                "FROM expectations_cell_skill "
                "WHERE object_type = :ot AND horizon_days = :hz "
                "  AND sector IN (:sec, 'ALL')"
            ), {"ot": object_type, "hz": int(horizon_days), "sec": sec}).fetchall()
    except Exception as e:
        log.debug("_fetch_cell_skill failed: %s", e)
        return {}
    # sector-specific beats 'ALL'
    for r in rows:
        seat_id = r[0]
        row_sector = r[3]
        skill = r[1]
        n = int(r[2] or 0)
        if seat_id not in out or (row_sector == sec and out[seat_id].get("sector") == "ALL"):
            out[seat_id] = {"skill": skill, "n_resolved": n, "sector": row_sector}
    return out


def _seat_weight(seat_id: str, skill_by_seat: dict[str, dict], min_n: int) -> float:
    """Raw (pre-normalization, pre-cap) weight for one seat. Below min_n resolved
    outcomes (or no cell) → 1.0 (EQUAL). With a mature cell → the skill mapped to
    a positive weight (skill 0.5 = no edge → weight 1.0; higher skill → higher
    weight; a below-naive seat, skill<0.5, gets a REDUCED weight but never 0)."""
    cell = skill_by_seat.get(seat_id)
    if not cell:
        return 1.0
    n = int(cell.get("n_resolved") or 0)
    skill = cell.get("skill")
    if n < min_n or skill is None:
        return 1.0
    try:
        s = float(skill)
    except (TypeError, ValueError):
        return 1.0
    # map skill∈[0,1] (0.5 = no edge) to a positive multiplicative weight. A seat
    # beating naive (s>0.5) weighs up to 2×; a below-naive seat (s<0.5) weighs
    # down toward 0.25 but never zero (still an informative vote).
    return _clamp(0.5 + 2.0 * (s - 0.5), 0.25, 2.0)


def _cap_and_renormalize(weights: list[float], cap_frac: float) -> list[float]:
    """Enforce the "no seat > cap_frac of the FINAL total" dominance cap.

    Naively capping each weight at cap_frac × (PRE-cap total) violates the
    invariant: after capping the dominant seat, the total SHRINKS, so the capped
    seat can end up > cap_frac of the new total. Fix: iterate — cap at cap_frac ×
    current_total, recompute the total, repeat until no weight exceeds its share
    (or a fixed iteration budget). Below the point where the cap can be satisfied
    (cap_frac × n_seats < 1, i.e. too few seats for any seat to sit under the
    fraction) the weights converge to EQUAL, which is the correct floor."""
    if not weights:
        return weights
    n = len(weights)
    # If the cap fraction is unreachable given the seat count (cap_frac < 1/n),
    # equal weights is the tightest feasible distribution → return equal.
    if cap_frac * n <= 1.0 + 1e-9:
        return [1.0] * n
    w = list(weights)
    for _ in range(50):
        total = sum(w) or 1.0
        cap = cap_frac * total
        over = [i for i, x in enumerate(w) if x > cap + 1e-12]
        if not over:
            break
        for i in over:
            w[i] = cap
    return w


# ---------------------------------------------------------------------------
# Weighted median + IQR of the per-driver notches
# ---------------------------------------------------------------------------

def _weighted_median(values: list[float], weights: list[float]) -> float | None:
    """Weighted median: the value where cumulative weight crosses half the total.
    Deterministic; ties resolve to the lower-index value at the 0.5 crossing."""
    if not values:
        return None
    pairs = sorted(zip(values, weights), key=lambda p: p[0])
    total = sum(w for _, w in pairs)
    if total <= 0:
        # degenerate weights → plain median
        vs = sorted(values)
        m = len(vs) // 2
        return vs[m] if len(vs) % 2 else (vs[m - 1] + vs[m]) / 2.0
    acc = 0.0
    half = total / 2.0
    for i, (v, w) in enumerate(pairs):
        acc += w
        if acc >= half:
            # at an exact half-crossing between two points, average them
            if abs(acc - half) < 1e-12 and i + 1 < len(pairs):
                return (v + pairs[i + 1][0]) / 2.0
            return v
    return pairs[-1][0]


def _weighted_iqr(values: list[float], weights: list[float]) -> float:
    """Weighted inter-quartile range (p75 − p25) of the notch values — the
    dispersion metric that widens the posterior variance. 0 for a single value."""
    if len(values) < 2:
        return 0.0
    pairs = sorted(zip(values, weights), key=lambda p: p[0])
    total = sum(w for _, w in pairs)
    if total <= 0:
        return abs(pairs[-1][0] - pairs[0][0])

    def _wq(q: float) -> float:
        acc = 0.0
        thresh = q * total
        for v, w in pairs:
            acc += w
            if acc >= thresh:
                return v
        return pairs[-1][0]

    return abs(_wq(0.75) - _wq(0.25))


# ---------------------------------------------------------------------------
# Per-driver combine
# ---------------------------------------------------------------------------

def _collect_driver_notches(seats: list[dict]) -> dict[str, list[tuple[str, float]]]:
    """{driver: [(seat_id, delta_sigma_notches), ...]} from all non-abstaining
    seats. A seat with no notch on a driver contributes NOTHING for that driver
    (it has no view), except we DON'T synthesize a 0 — absence is not a vote."""
    out: dict[str, list[tuple[str, float]]] = {d: [] for d in DRIVERS}
    for s in seats:
        if s.get("abstained"):
            continue
        seat_id = s.get("seat_id") or "?"
        for n in s.get("notches") or []:
            drv = n.get("driver")
            if drv in DRIVERS:
                try:
                    delta = float(n.get("delta_sigma") or 0)
                except (TypeError, ValueError):
                    continue
                if delta != 0:
                    out[drv].append((seat_id, delta))
    return out


def _prior_driver_stats(prior: dict) -> dict[str, dict]:
    """Extract {driver: {mean, sd, r_direct}} from the assembled prior object.
    Maps the four aggregation drivers onto the prior's param locations:
      growth_y1  → params.growth_y1 {mean, sd}
      growth_2_5 → params.growth_2_5 {mean, sd, r_direct}
      margin     → params.margin {mstar_mean, mstar_sd}
      terminal   → params.terminal {g_mean, g_sd}
    r_direct is read from the cohort where the shrinkage needs it (growth_2_5 and
    margin carry it; growth_y1 uses ~0.35 near-term persistence; terminal is
    high-inertia r≈0.8)."""
    params = prior.get("params") or {}
    gy1 = params.get("growth_y1") or {}
    g25 = params.get("growth_2_5") or {}
    mp = params.get("margin") or {}
    tp = params.get("terminal") or {}
    detail = prior.get("_detail") or {}
    margin_r = (detail.get("margin") or {}).get("persistence_r")
    return {
        "growth_y1": {
            "mean": float(gy1.get("mean", 0.05)),
            "sd": max(1e-4, float(gy1.get("sd", 0.06))),
            # near-term growth persists modestly quarter-to-quarter
            "r_direct": 0.35,
        },
        "growth_2_5": {
            "mean": float(g25.get("mean", 0.05)),
            "sd": max(1e-4, float(g25.get("sd", 0.06))),
            # DIRECT cohort persistence (≈0 for growth) — the asymmetry
            "r_direct": float(g25.get("r_direct", 0.0) or 0.0),
        },
        "margin": {
            "mean": float(mp.get("mstar_mean", 0.15)),
            "sd": max(1e-4, float(mp.get("mstar_sd", 0.05))),
            # margins are high-persistence
            "r_direct": float(margin_r) if margin_r is not None else 0.6,
        },
        "terminal": {
            "mean": float(tp.get("g_mean", 0.025)),
            "sd": max(1e-4, float(tp.get("g_sd", 0.005))),
            # terminal growth is a long-run anchor → very high inertia
            "r_direct": 0.85,
        },
    }


def _combine_driver(driver: str, notches: list[tuple[str, int]],
                    prior_stat: dict, skill_by_seat: dict[str, dict],
                    min_n: int) -> dict:
    """The full per-driver combine: skill-weighted median notch → shifted value →
    Mauboussin shrinkage → dispersion-widened variance. Returns the posterior
    {mean, sd, ...provenance}. When no seat has a view, the posterior == the
    prior (no movement)."""
    prior_mean = prior_stat["mean"]
    prior_sd = prior_stat["sd"]
    r = _clamp(float(prior_stat.get("r_direct", 0.0)), -1.0, 1.0)

    if not notches:
        return {
            "mean": prior_mean, "sd": prior_sd, "posterior_mean": prior_mean,
            "prior_mean": prior_mean, "prior_sd": prior_sd, "r_direct": r,
            "n_seats": 0, "median_notch": 0.0, "shifted": prior_mean,
            "notch_iqr": 0.0, "widened": False,
        }

    seat_ids = [sid for sid, _ in notches]
    vals = [float(d) for _, d in notches]
    weights = [_seat_weight(sid, skill_by_seat, min_n) for sid in seat_ids]
    # enforce the dominance cap against the FINAL total (cap → renormalize →
    # repeat) so no seat's final weight exceeds weight_cap of the final total.
    weights = _cap_and_renormalize(weights, _weight_cap())

    # 1. skill-weighted MEDIAN notch (in 0.25σ units)
    median_notch = _weighted_median(vals, weights) or 0.0

    # convert notch → driver value delta → the "shifted" driver value
    shift = median_notch * _NOTCH_SIGMA * prior_sd
    shifted = prior_mean + shift

    # 2. MAUBOUSSIN SHRINKAGE: move the prior toward the shifted value by r_direct
    posterior_mean = prior_mean + r * (shifted - prior_mean)

    # 3. DISPERSION → VARIANCE WIDENING (never a mean move). The IQR of the
    # notches (in σ units × 0.25 × prior_sd) is an additive std term, combined in
    # quadrature so wide seat disagreement → a wider posterior sd. A tight
    # consensus leaves the sd at the prior floor.
    notch_iqr = _weighted_iqr(vals, weights)  # in notch units
    disp_sd = _dispersion_widen_k() * notch_iqr * _NOTCH_SIGMA * prior_sd
    posterior_sd = math.sqrt(prior_sd ** 2 + disp_sd ** 2)
    widened = disp_sd > 1e-9

    return {
        "mean": posterior_mean,
        "sd": posterior_sd,
        "posterior_mean": posterior_mean,
        "prior_mean": prior_mean,
        "prior_sd": prior_sd,
        "r_direct": r,
        "n_seats": len(notches),
        "median_notch": round(median_notch, 4),
        "shifted": round(shifted, 6),
        "notch_iqr": round(notch_iqr, 4),
        "disp_sd": round(disp_sd, 6),
        "widened": widened,
    }


# ---------------------------------------------------------------------------
# Vincentized fundamental-path combine
# ---------------------------------------------------------------------------

def vincentize_fundamental_paths(seats: list[dict]) -> list[dict]:
    """Combine the seats' RELATIVE fundamental_path quantiles by Vincentized
    quantile averaging: for each forward quarter q, the aggregate pXX is the mean
    of the seats' pXX at q. Preserves the predictive-distribution shape far
    better than averaging densities. Returns [{q, p10, p50, p90, n}] ascending by
    q; [] when no seat emitted a path."""
    # gather per-quarter, per-quantile values across seats
    by_q: dict[int, dict[str, list[float]]] = {}
    for s in seats:
        if s.get("abstained"):
            continue
        for entry in s.get("fundamental_path") or []:
            try:
                q = int(entry.get("q"))
            except (TypeError, ValueError):
                continue
            bucket = by_q.setdefault(q, {"p10": [], "p50": [], "p90": []})
            for k in ("p10", "p50", "p90"):
                v = entry.get(k)
                if v is not None:
                    try:
                        bucket[k].append(float(v))
                    except (TypeError, ValueError):
                        continue
    out: list[dict] = []
    for q in sorted(by_q.keys()):
        bucket = by_q[q]
        # need at least a p50 to emit a point
        if not bucket["p50"]:
            continue
        entry: dict[str, Any] = {"q": q, "n": len(bucket["p50"])}
        for k in ("p10", "p50", "p90"):
            xs = bucket[k]
            if xs:
                entry[k] = round(sum(xs) / len(xs), 4)
        # enforce monotone p10 <= p50 <= p90 (Vincentization can't guarantee it
        # cross-quarter but within a quarter the means should be ordered; clamp
        # any inversion defensively)
        if "p10" in entry and "p50" in entry and entry["p10"] > entry["p50"]:
            entry["p10"] = entry["p50"]
        if "p90" in entry and "p50" in entry and entry["p90"] < entry["p50"]:
            entry["p90"] = entry["p50"]
        out.append(entry)
    return out[:8]


# ---------------------------------------------------------------------------
# p_exceed combine (per driver) — weighted mean of the seats' probabilities
# ---------------------------------------------------------------------------

def _combine_p_exceed(seats: list[dict], skill_by_seat: dict[str, dict],
                      min_n: int) -> dict[str, float]:
    """Per-driver aggregate P(driver beats its prior): the skill-weighted mean of
    the seats' p_exceed votes. A seat with no p_exceed on a driver does not vote.
    Absent → the driver is omitted (the aggregator treats it as 0.50 downstream)."""
    votes: dict[str, list[tuple[float, float]]] = {d: [] for d in DRIVERS}
    for s in seats:
        if s.get("abstained"):
            continue
        w = _seat_weight(s.get("seat_id") or "?", skill_by_seat, min_n)
        for drv, p in (s.get("p_exceed") or {}).items():
            if drv in DRIVERS:
                try:
                    pf = float(p)
                except (TypeError, ValueError):
                    continue
                votes[drv].append((_clamp(pf, 0.0, 1.0), w))
    out: dict[str, float] = {}
    for drv, vs in votes.items():
        if not vs:
            continue
        # apply the SAME per-driver dominance cap _combine_driver uses, so a
        # high-skill seat can't run the p_exceed either (consistency).
        capped = _cap_and_renormalize([w for _, w in vs], _weight_cap())
        tw = sum(capped) or 1.0
        out[drv] = round(sum(p * w for (p, _), w in zip(vs, capped)) / tw, 3)
    return out


# ---------------------------------------------------------------------------
# Apply the posterior driver stats onto a copy of the prior
# ---------------------------------------------------------------------------

def _apply_posterior_to_prior(prior: dict, posteriors: dict[str, dict]) -> dict:
    """Return a DEEP-ISH COPY of the prior with the posterior means/sds written
    into the param locations run_dcf_distribution reads. Only means + sds are
    mutated — every other field (ctx, wacc, glide, r_direct, exit_multiple) is
    preserved so the MC kernel behaves identically except for the shifted
    driver centers/widths."""
    import copy
    p = copy.deepcopy(prior)
    params = p.setdefault("params", {})
    if "growth_y1" in posteriors:
        gy = params.setdefault("growth_y1", {})
        gy["mean"] = round(posteriors["growth_y1"]["mean"], 6)
        gy["sd"] = round(posteriors["growth_y1"]["sd"], 6)
    if "growth_2_5" in posteriors:
        g25 = params.setdefault("growth_2_5", {})
        g25["mean"] = round(posteriors["growth_2_5"]["mean"], 6)
        g25["sd"] = round(posteriors["growth_2_5"]["sd"], 6)
        # r_direct (the fade shape) stays as the prior's — the shrinkage already
        # consumed it; the MC path uses it for the fade, unchanged.
    if "margin" in posteriors:
        mp = params.setdefault("margin", {})
        mp["mstar_mean"] = round(posteriors["margin"]["mean"], 6)
        mp["mstar_sd"] = round(posteriors["margin"]["sd"], 6)
    if "terminal" in posteriors:
        tp = params.setdefault("terminal", {})
        # terminal growth stays Gordon-capped at rf — clamp the posterior mean to
        # the prior's cap so shrinkage can never push it above rf.
        cap = tp.get("cap")
        tmean = posteriors["terminal"]["mean"]
        if cap is not None:
            tmean = min(tmean, float(cap))
        tp["g_mean"] = round(tmean, 6)
        tp["g_sd"] = round(max(1e-4, posteriors["terminal"]["sd"]), 6)
        # keep glide target consistent with the posterior terminal
        p.setdefault("glide", {})["target"] = tp["g_mean"]
    return p


# ---------------------------------------------------------------------------
# Public API: aggregate the seats for one (symbol, run) into a distribution
# ---------------------------------------------------------------------------

def aggregate(symbol: str, region: str, prior: dict, seats: list[dict], *,
              conn=None, horizon_days: int = 365, n: int | None = None,
              seed: int = 12345) -> dict:
    """Aggregate the seats for one symbol into the posterior fair-value
    distribution.

    Args:
      prior : the assembled prior object (prior_assembler.assemble_prior /
              build_distribution['prior']). Must be invertible.
      seats : the list of seat-output dicts (forecast_seats.fetch_seats /
              run_seats_for_symbol['seats']).

    Returns:
      {ok, invertible, symbol, region,
       posteriors: {driver: {...}},         # the per-driver combine provenance
       p_exceed: {driver: prob},            # aggregated driver probabilities
       fundamental_path: [...],             # Vincentized relative path
       fair_value: {quantiles, mean},       # from run_dcf_distribution
       n_seats_used, n_seats_abstained, ...}
    Never raises. Returns invertible=False (passthrough) when the prior is not
    invertible or the DCF roll fails.
    """
    from ..forward_model import run_dcf_distribution

    sym = (symbol or "").strip().upper()
    base = {"ok": True, "symbol": sym, "region": region}

    if not isinstance(prior, dict) or not prior.get("invertible"):
        return {**base, "invertible": False,
                "reason": (prior or {}).get("reason", "prior_not_invertible")}

    own_conn = conn is None
    if own_conn:
        try:
            conn = get_engine().connect()
        except Exception as e:
            log.debug("aggregate(%s) connect failed: %s", sym, e)
            conn = None

    try:
        sector = prior.get("sector")
        skill_by_seat = _fetch_cell_skill(conn, sector, horizon_days) if conn is not None else {}
        min_n = _min_skill_n()

        usable = [s for s in seats if not s.get("abstained")]
        n_abstained = sum(1 for s in seats if s.get("abstained"))

        driver_notches = _collect_driver_notches(seats)
        prior_stats = _prior_driver_stats(prior)

        posteriors: dict[str, dict] = {}
        for drv in DRIVERS:
            posteriors[drv] = _combine_driver(
                drv, driver_notches.get(drv, []), prior_stats[drv],
                skill_by_seat, min_n)

        p_exceed = _combine_p_exceed(seats, skill_by_seat, min_n)
        fpath = vincentize_fundamental_paths(seats)

        # roll the posterior driver stats through the MC DCF kernel
        posterior_prior = _apply_posterior_to_prior(prior, posteriors)
        n_draws = n or _n_draws()
        dist = run_dcf_distribution(posterior_prior, n=n_draws, seed=seed)
        if not dist.get("ok") or not dist.get("invertible", False):
            return {**base, "invertible": False,
                    "reason": dist.get("reason", "distribution_failed"),
                    "posteriors": posteriors, "p_exceed": p_exceed,
                    "fundamental_path": fpath}

        return {
            **base,
            "invertible": True,
            "sector": sector,
            "cohort_key": prior.get("cohort_key"),
            "spot": prior.get("spot"),
            "wacc": prior.get("wacc"),
            "posteriors": posteriors,
            "p_exceed": p_exceed,
            "fundamental_path": fpath,
            "fair_value": {"quantiles": dist.get("quantiles"), "mean": dist.get("mean")},
            "samples": dist.get("samples"),
            "n_draws": dist.get("n_draws"),
            "seed": seed,
            "n_seats": len(seats),
            "n_seats_used": len(usable),
            "n_seats_abstained": n_abstained,
            "used_skill_weights": bool(skill_by_seat),
            "posterior_prior": posterior_prior,
        }
    except Exception as e:
        log.warning("aggregate(%s) failed: %s", sym, e)
        return {**base, "invertible": False, "error": str(e)}
    finally:
        if own_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _n_draws() -> int:
    try:
        return max(200, int(os.getenv("XE_PRIOR_SPINE_N_DRAWS", "2000")))
    except ValueError:
        return 2000
