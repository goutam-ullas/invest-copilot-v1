# app/engines/expectations/scenario_cluster.py
"""Expectations Engine Phase 4 (PR-4.2) — SCENARIO CLUSTERING + TRIGGERS.

Turn the posterior Monte-Carlo fair-value distribution into three named,
falsifiable scenarios — bear / base / bull — each a quantile slice of the SAME
draws that produced the published p10/p50/p90, with:

  * fair_value      — the published p10 / p50 / p90 (so the scenario numbers are
                      byte-consistent with the interval band the user sees)
  * dominant_driver — the driver whose values in that slice deviate most from
                      the whole-distribution mean (which growth/margin/discount
                      assumption PRODUCED that tail)
  * driver_readout  — the slice-mean of the key drivers, in words
  * trigger         — {metric, comparator, threshold, unit, deadline, rationale}
                      a falsifiable watch item derived from the dominant driver.
                      This is the load-bearing object: it is wired into
                      job_event_driven_reanalysis as a falsifier-watcher AND
                      doubles as an ACC revisit condition (the same structured
                      record drives both the fundamental refresh and the
                      conviction-resolution ledger).

DETERMINISM: we re-run the seeded MC (run_dcf_distribution(..., return_draws=
True)) on the aggregator's OWN posterior prior with the SAME seed + n, so the
draws reproduce EXACTLY the distribution the aggregator published — no drift.
The extra pass is pure Python (no LLM, ~milliseconds).

Engine contract: returns {"ok": bool, "scenarios": [...]}; never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from . import common

log = logging.getLogger(__name__)

# The four MC drivers we attribute against (mirror the draw_records keys).
_DRIVER_KEYS = ("g_y1", "g25", "mstar", "wacc", "g_term")

# attribution slice masses: bear = bottom quartile of draws, bull = top quartile,
# base = the central half. (Fair values shown are the published p10/p50/p90.)
_BEAR_Q = 0.25
_BULL_Q = 0.75

_HORIZON_DAYS = 365


def _n_draws() -> int:
    try:
        return max(200, int(os.getenv("XE_PRIOR_SPINE_N_DRAWS", "2000")))
    except ValueError:
        return 2000


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _sd(xs: list[float], mu: float) -> float:
    if len(xs) < 2:
        return 0.0
    var = sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)
    return var ** 0.5


# ---------------------------------------------------------------------------
# Driver → observable-trigger mapping
# ---------------------------------------------------------------------------

# Each driver maps to an OBSERVABLE metric the reanalysis watcher can evaluate.
# Growth/margin are read at the earnings print; discount-rate / terminal
# scenarios aren't directly observable so they surface as a price move (the
# price watcher already exists).
_DRIVER_META = {
    "g_y1":    {"metric": "revenue_growth_yoy", "unit": "pct", "label": "near-term revenue growth"},
    "g25":     {"metric": "revenue_growth_yoy", "unit": "pct", "label": "medium-term revenue growth"},
    "mstar":   {"metric": "operating_margin",   "unit": "pct", "label": "operating margin"},
    "wacc":    {"metric": "price_return",       "unit": "pct", "label": "the discount rate / rerating"},
    "g_term":  {"metric": "price_return",       "unit": "pct", "label": "the terminal growth assumption"},
}


def _next_earnings_date(conn, symbol: str, region: str, run_ts):
    """Next scheduled earnings date (the natural falsifier deadline for a
    fundamental trigger). Savepoint-wrapped (earnings_calendar may be absent on a
    fresh DB → a bare missing-relation error would poison the shared PG
    transaction). Returns an ISO date string or None."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT report_date FROM earnings_calendar "
                "WHERE UPPER(symbol) = :s AND report_date >= :d0 "
                "ORDER BY report_date ASC LIMIT 1"
            ), {"s": symbol.upper(), "d0": common._day_start(run_ts)}).fetchone()
        if row and row[0]:
            return str(row[0])[:10]
    except Exception as e:
        log.debug("_next_earnings_date(%s) miss: %s", symbol, e)
    return None


def _deadline(conn, symbol, region, run_ts, metric: str) -> str:
    """Fundamental triggers resolve at the next earnings print; price triggers
    resolve over the horizon. Fall back to run_ts + horizon."""
    if metric != "price_return":
        d = _next_earnings_date(conn, symbol, region, run_ts)
        if d:
            return d
    try:
        return (common._to_dt(run_ts) + timedelta(days=_HORIZON_DAYS)).date().isoformat()
    except Exception:
        return None


# The percentile at which the REMAINING requirement stops being something the
# cohort has produced. Not a tuning knob: it is the point past which "the price
# needs this" becomes "nothing in the reference class has done this".
_PATH_FALSIFIER_PCTILE = float(os.getenv("XE_PATH_FALSIFIER_PCTILE", "0.95"))


def _path_falsifier(conn, symbol: str, region: str, run_ts, kind: str) -> dict | None:
    """A falsifier proportionate to the claim being tested.

    A five-year path is not refuted by one quarterly miss, but the level-based
    trigger treats it as if it were: "revenue growth below 11.8% confirms the
    bear case" fires on a single print against a claim about five years. The
    proportionate question is what a print does to the rate still required over
    the REMAINING horizon, and whether that rate leaves the base-rate
    distribution:

        required_forward(t) = (R_target_5y / R_realised(t)) ** (1/(5-t)) - 1
        falsified when percentile(required_forward | cohort) > _PATH_FALSIFIER_PCTILE

    So the threshold published here is the year-1 revenue growth BELOW which
    clearing the implied path would need more than the cohort's pXX -- not the
    growth the path happens to assume. A 2% miss does not fire; a miss that
    makes the remainder unreachable does.

    Returns None when the name does not invert, has no cohort prior, or the
    inversion carries no path. Never raises.
    """
    try:
        from .expectations_inversion import invert_expectations
        from . import base_rate_engine as bre

        inv = invert_expectations(symbol.upper(), region=region, conn=conn,
                                  apply_fix=True)
        if not inv.get("ok") or not inv.get("invertible"):
            return None
        path = inv.get("required_path") or []
        if len(path) < 5:
            return None
        g1 = path[0].get("revenue_growth")
        rev1 = path[0].get("revenue")
        rev5 = path[4].get("revenue")
        if not g1 or not rev1 or not rev5 or g1 <= -1.0:
            return None
        rev0 = rev1 / (1.0 + g1)
        if rev0 <= 0:
            return None

        # The SAME cohort the published percentiles were scored against --
        # re-deriving it here could assign differently and the falsifier would
        # then be measured against a reference class the brief never mentioned.
        cohort = inv.get("cohort")
        # The remaining horizon is 4 years, but cohort priors are stored at
        # 1/3/5-year horizons; 5 is the nearest and the one the published
        # percentile already uses, so the bound is read from it. Stated because
        # it is an approximation, not an identity.
        g_cap = bre.driver_at_percentile(cohort, "rev_cagr", 5,
                                         _PATH_FALSIFIER_PCTILE, conn=conn)
        if g_cap is None or g_cap <= -1.0:
            return None

        rev1_crit = rev5 / ((1.0 + g_cap) ** 4)
        g1_crit = rev1_crit / rev0 - 1.0
        thr = round(g1_crit * 100.0, 1)
        pct = int(round(_PATH_FALSIFIER_PCTILE * 100))

        # HEADROOM is the part worth reading. The threshold alone is bimodal --
        # measured: MSFT fires only below -25.5% year-1 growth (its required
        # 19.3% sits far under the cohort's p95 of 34.2%, so almost any print
        # leaves the remainder reachable), while AVGO fires below +43% (its
        # required path already sits AT the cohort's ceiling, so a normal print
        # puts the remainder out of reach). Those are not two broken thresholds;
        # they are the same true statement about fragility, and the gap between
        # what the path asks for in year 1 and what it can absorb is the honest
        # way to say it.
        headroom = (g1 - g1_crit) * 100.0

        if headroom <= 10.0:
            rationale = (
                f"This price is fragile to one print. It requires revenue at "
                f"{_usd_scale(rev5)} by year 5, and year-1 growth has only "
                f"{headroom:.1f}pp of room below the {_pct(round(g1 * 100, 1))} "
                f"it assumes before the remaining four years need more than the "
                f"cohort's p{pct} of {_pct(round(g_cap * 100, 1))} — i.e. more "
                f"than the reference class has produced.")
        else:
            rationale = (
                f"The price requires revenue to reach {_usd_scale(rev5)} by year 5, "
                f"and the path is resilient to a single miss: year-1 growth "
                f"could come in as low as {_pct(thr)} — {headroom:.0f}pp below "
                f"the {_pct(round(g1 * 100, 1))} assumed — before the remaining "
                f"four years would need more than the cohort's p{pct}. One "
                f"quarter does not refute this claim; a sustained shortfall "
                f"would.")

        return {
            "metric": "revenue_growth_yoy",
            "comparator": "below",
            "threshold": thr,
            "unit": "pct",
            "deadline": _deadline(conn, symbol, region, run_ts, "revenue_growth_yoy"),
            "dominant_driver": "required_path",
            "rationale": rationale,
            "basis": "required_path_vs_cohort",
            "required_revenue_y5": rev5,
            "required_growth_y1": g1,
            "cohort_growth_cap": g_cap,
            "headroom_pp": round(headroom, 1),
        }
    except Exception as e:
        log.debug("_path_falsifier(%s) skipped: %s", symbol, e)
        return None


def _build_trigger(conn, symbol, region, run_ts, *, kind: str, dominant: str,
                   slice_means: dict, spot: float, fair_value: float) -> dict:
    """Derive a falsifiable {metric, comparator, threshold, unit, deadline,
    rationale} from the dominant driver of a scenario slice."""
    meta = _DRIVER_META.get(dominant, _DRIVER_META["g_y1"])
    metric = meta["metric"]
    unit = meta["unit"]
    # bear = a downside falsifier (metric prints BELOW threshold); bull = upside.
    comparator = "below" if kind == "bear" else "above"

    if metric == "price_return":
        # a rerating / discount-rate scenario is observed as price moving to the
        # scenario fair value — express the threshold as the % move from spot.
        thr = None
        if spot and spot > 0 and fair_value:
            thr = round((fair_value / spot - 1.0) * 100.0, 1)
        threshold = thr
        rationale = (
            f"This {kind} case is driven by {meta['label']}; it shows up as price "
            f"moving toward {_usd(fair_value)}. Watch for a price move {comparator} "
            f"{_signed_pct(thr)} vs today.")
    else:
        # growth / margin: the slice-mean level the scenario assumes (%)
        raw = slice_means.get(dominant)
        threshold = round(float(raw) * 100.0, 1) if raw is not None else None
        rationale = (
            f"This {kind} case assumes {meta['label']} around {_pct(threshold)}. "
            f"A print {comparator} {_pct(threshold)} would confirm it (fair value "
            f"~{_usd(fair_value)}).")

    return {
        "metric": metric,
        "comparator": comparator,
        "threshold": threshold,
        "unit": unit,
        "deadline": _deadline(conn, symbol, region, run_ts, metric),
        "dominant_driver": dominant,
        "rationale": rationale,
    }


def _usd(x) -> str:
    try:
        return f"${float(x):,.0f}"
    except (TypeError, ValueError):
        return "n/a"


def _usd_scale(x) -> str:
    """Revenue, at the magnitude a reader can hold. `_usd` is for per-share
    prices; using it on a revenue line prints "$296,196,063,117", which nobody
    reads as $296bn."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    a = abs(v)
    if a >= 1e12:
        return f"${v/1e12:,.2f}tn"
    if a >= 1e9:
        return f"${v/1e9:,.0f}bn"
    if a >= 1e6:
        return f"${v/1e6:,.0f}mn"
    return f"${v:,.0f}"


def _pct(x) -> str:
    try:
        return f"{float(x):.1f}%"
    except (TypeError, ValueError):
        return "n/a"


def _signed_pct(x) -> str:
    try:
        v = float(x)
        return f"{v:+.1f}%"
    except (TypeError, ValueError):
        return "n/a"


# ---------------------------------------------------------------------------
# Attribution: which driver most explains a fair-value slice
# ---------------------------------------------------------------------------

def _dominant_driver(slice_records: list[dict], overall_mean: dict,
                     overall_sd: dict) -> tuple[str, dict]:
    """The driver whose slice-mean deviates most (in sd units) from the whole-
    distribution mean → the assumption that produced this tail. Returns
    (driver_key, slice_means)."""
    slice_means = {k: _mean([r[k] for r in slice_records if k in r])
                   for k in _DRIVER_KEYS}
    best_key, best_z = "g_y1", -1.0
    for k in _DRIVER_KEYS:
        sd = overall_sd.get(k, 0.0)
        if sd <= 1e-9:
            continue
        z = abs(slice_means[k] - overall_mean.get(k, 0.0)) / sd
        if z > best_z:
            best_z, best_key = z, k
    return best_key, slice_means


def _driver_readout(slice_means: dict) -> str:
    """One-line human readout of the slice's key driver levels."""
    g25 = slice_means.get("g25")
    m = slice_means.get("mstar")
    bits = []
    if g25 is not None:
        bits.append(f"revenue growth ~{_pct(g25 * 100.0)}")
    if m is not None:
        bits.append(f"margin ~{_pct(m * 100.0)}")
    return ", ".join(bits) if bits else "n/a"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def cluster_scenarios(distribution: dict, posterior_prior: dict, *,
                      conn=None, seed: int = 12345, n: int | None = None) -> dict:
    """Cluster bear/base/bull scenarios (+ triggers) from the posterior MC.

    Args:
      distribution : the LOCKED distribution object (for spot + PUBLISHED
                     quantiles + symbol/region/run_ts).
      posterior_prior : agg['posterior_prior'] — the driver prior the aggregator
                     rolled through the MC. Re-running with the same seed + n
                     reproduces the exact published draws.

    Returns {"ok": True, "scenarios": [bear, base, bull]}; never raises. Returns
    ok=False on missing inputs (caller just omits scenarios)."""
    from ..forward_model import run_dcf_distribution

    d = distribution or {}
    spot = d.get("spot")
    q = (d.get("fair_value") or {}).get("quantiles") or {}
    if not posterior_prior or not spot or spot <= 0:
        return {"ok": False, "reason": "missing_inputs"}
    if not (q.get("p10") and q.get("p50") and q.get("p90")):
        return {"ok": False, "reason": "no_published_quantiles"}

    n_draws = n or _n_draws()
    try:
        dist = run_dcf_distribution(posterior_prior, n=n_draws, seed=seed,
                                    return_draws=True)
    except Exception as e:
        log.warning("cluster_scenarios(%s) MC re-run failed: %s", d.get("symbol"), e)
        return {"ok": False, "reason": "mc_failed"}
    records = (dist or {}).get("draw_records") or []
    if len(records) < 20:
        return {"ok": False, "reason": "too_few_draws"}

    records = sorted(records, key=lambda r: r.get("fv", 0.0))
    m = len(records)
    lo_hi = int(m * _BEAR_Q)
    hi_lo = int(m * _BULL_Q)
    bear_slice = records[:max(1, lo_hi)]
    bull_slice = records[hi_lo:] or records[-max(1, m // 4):]
    base_slice = records[lo_hi:hi_lo] or records

    overall_mean = {k: _mean([r[k] for r in records if k in r]) for k in _DRIVER_KEYS}
    overall_sd = {k: _sd([r[k] for r in records if k in r], overall_mean[k])
                  for k in _DRIVER_KEYS}

    symbol = d.get("symbol")
    region = d.get("region", "us")
    run_ts = d.get("run_ts")

    scenarios: list[dict] = []
    for kind, sl, fair_key, prob in (
        ("bear", bear_slice, "p10", 0.25),
        ("base", base_slice, "p50", 0.50),
        ("bull", bull_slice, "p90", 0.25),
    ):
        fair_value = q.get(fair_key)
        dominant, slice_means = _dominant_driver(sl, overall_mean, overall_sd)
        trigger = _build_trigger(
            conn, symbol, region, run_ts, kind=kind, dominant=dominant,
            slice_means=slice_means, spot=spot, fair_value=fair_value)
        upside = round(fair_value / spot - 1.0, 4) if fair_value else None
        scenarios.append({
            "kind": kind,
            "band": fair_key,
            "probability": prob,
            "fair_value": fair_value,
            "upside_pct": upside,
            "dominant_driver": dominant,
            "driver_readout": _driver_readout(slice_means),
            "trigger": trigger,
        })

    return {"ok": True, "scenarios": scenarios}
