"""Monte-Carlo price distribution from a checklist payload.

Computes a probability distribution over a symbol's price by sampling
from the stated scenario assumptions and driver sensitivities that the
Lead Analyst already emits. Pure function — zero LLM calls, ~50 ms per
symbol.

Inputs (all read from `checklist_json` produced by `persist_verdict`):

  per_scenario_assumptions.{bull,base,bear}.{revenue_growth_5y,
                                              ebitda_margin,
                                              wacc,
                                              exit_pe_multiple}
  per_scenario_blended_prices.{bull,base,bear}         (anchor prices)
  scenario_probabilities.{bull,base,bear}              (categorical weights)
  sensitivity_analysis  (optional — ±10% tornado for σ calibration)
  narrative_sensitivity (optional, richer signed-dollar drivers)
  stress_summary.expected_price                        (sanity check)

Algorithm
---------
  1. Sample scenario c ~ Categorical(p_bull, p_base, p_bear).
  2. Sample each driver d ~ N(μ_d, σ_d), clipped to safe bounds.
     σ_d defaults to 10% of |μ_d| (calibrated to the ±10% tornado).
  3. Linearise around the scenario's blended_price using the tornado's
     dollar-per-unit-d slope — way cheaper than re-running the full
     blend formula 10,000 times.
  4. Repeat 10k times → quantiles + KDE + probability strip.

Returns `None` when inputs are insufficient — pre-Phase-7.5 rows,
ETFs, or scenarios without any sensitivity calibration source. The
caller then falls back to the existing 3-bar ScenarioBars chart.
"""
from __future__ import annotations

import logging
import math
import random
from datetime import datetime, timezone
from typing import Any, Iterable

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config — env-tunable for ops experimentation; defaults are sensible.
# ---------------------------------------------------------------------------

_SAMPLE_COUNT = 10_000
_KDE_BINS = 80
_DEFAULT_REL_SIGMA = 0.10  # 10% relative σ on each driver
_DRIVER_CLIP_HI = 1.5      # cap sampled / mean at 1.5x
_DRIVER_CLIP_LO = 0.5      # floor at 0.5x

# Canonical drivers we model. Each canonical name carries:
#   - bounds: absolute (min, max) physical clamp
#   - mu_paths: list of dotted paths into per_scenario_assumptions[scen]
#     to try; first that yields a finite number wins. Last segment may
#     be a key into a nested dict (e.g. "forward_pe.multiple").
#   - sens_aliases: assumption names that may appear in
#     sensitivity_analysis.ranked[i].assumption referring to this driver.
_DRIVER_SPECS: dict[str, dict[str, Any]] = {
    "growth": {
        "bounds": (-0.20, 1.00),  # -20% to +100% CAGR
        "mu_paths": ("growth_cagr", "revenue_growth_5y", "revenue_growth"),
        "sens_aliases": ("base_growth", "growth_cagr", "revenue_growth_5y"),
    },
    "margin": {
        "bounds": (-0.10, 0.85),  # -10% to +85% terminal margin
        "mu_paths": ("margin_y5", "ebitda_margin", "ebitda_margin_terminal"),
        "sens_aliases": ("margin_y5", "ebitda_margin"),
    },
    "terminal_growth": {
        "bounds": (-0.02, 0.08),  # -2% to +8% perpetual growth
        "mu_paths": ("terminal_growth",),
        "sens_aliases": ("terminal_growth",),
    },
    "wacc": {
        "bounds": (0.04, 0.25),  # 4% to 25% absolute WACC
        # WACC isn't stored absolutely in the LA payload — the
        # assumption is `wacc_risk_premium_bps` (a delta in bps over
        # base WACC). For Monte Carlo purposes we treat the bps delta
        # as the variable to perturb; the σ is calibrated by the
        # sensitivity_analysis "wacc" entry's dollar slope.
        "mu_paths": ("wacc_risk_premium_bps", "wacc"),
        "sens_aliases": ("wacc", "wacc_risk_premium_bps"),
        # bps values are 0-300+ — scaling differs from %ages, handled
        # in `_build_driver_means` (bps gets divided by 10000 to live
        # in the same unit-space as the slope it pairs with).
    },
    "exit_multiple": {
        "bounds": (1.0, 80.0),  # 1x to 80x P/E or EV/EBITDA
        "mu_paths": ("forward_pe.multiple", "exit_pe_multiple", "exit_multiple"),
        "sens_aliases": ("exit_multiple", "exit_pe_multiple", "forward_pe"),
    },
}

_DRIVER_NAMES = tuple(_DRIVER_SPECS.keys())

_SCENARIOS = ("bull", "base", "bear")


def compute_price_distribution(
    checklist: dict[str, Any] | None,
    current_price: float | None,
    *,
    seed: int | None = None,
) -> dict[str, Any] | None:
    """Top-level entry point. See module docstring.

    Returns `None` when inputs are insufficient; never raises.
    """
    if not isinstance(checklist, dict):
        return None

    psa = checklist.get("per_scenario_assumptions")
    psb = checklist.get("per_scenario_blended_prices")
    probs = checklist.get("scenario_probabilities")

    if not _has_required_inputs(psa, psb, probs):
        return None

    # Normalize probabilities. LA emits floats summing ≈ 1.0; defend
    # against rounding drift or stray non-numeric values.
    weights = _normalize_weights(probs)
    if weights is None:
        return None

    # Anchor prices per scenario — convert to floats, drop scenarios
    # with missing anchors so they don't poison the sample.
    anchors: dict[str, float] = {}
    for s in _SCENARIOS:
        v = (psb or {}).get(s)
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv) and fv > 0:
            anchors[s] = fv

    if not anchors:
        return None

    # Driver μ values per scenario — extract first (slope-builder uses
    # base-scenario μ to convert sensitivity ΔP into per-unit slope).
    mus = _build_driver_means(psa)
    if not mus:
        # Without assumptions there's nowhere to centre noise; fall
        # through to a pure scenario-mixture (no within-scenario driver
        # noise). Still a valid coarse distribution.
        mus = {s: {} for s in _SCENARIOS}

    # Driver-slope map — $/share change per unit change in each driver,
    # per scenario. Built from sensitivity_analysis.ranked[].assumption
    # entries (preferred) or narrative_sensitivity magnitudes (fallback).
    slopes = _build_driver_slopes(checklist, anchors, psa, mus=mus)

    rng = random.Random(seed) if seed is not None else random.Random()

    samples: list[float] = []
    # Pre-build a CDF over scenarios for fast inverse sampling.
    scen_keys = list(weights.keys())
    scen_cdf: list[float] = []
    acc = 0.0
    for k in scen_keys:
        acc += weights[k]
        scen_cdf.append(acc)

    for _ in range(_SAMPLE_COUNT):
        scenario = _sample_scenario(rng, scen_keys, scen_cdf)
        if scenario not in anchors:
            # Picked a scenario without an anchor — collapse to base anchor
            # if available, else the first available anchor.
            scenario = "base" if "base" in anchors else next(iter(anchors))
        price = anchors[scenario]
        s_mus = mus.get(scenario) or {}
        s_slopes = slopes.get(scenario) or {}
        for d in _DRIVER_NAMES:
            mu = s_mus.get(d)
            slope = s_slopes.get(d)
            if mu is None or slope is None:
                continue
            sigma = abs(mu) * _DEFAULT_REL_SIGMA
            if sigma <= 0:
                continue
            delta = rng.gauss(0.0, sigma)
            # Apply relative clip (mu * 0.5 to mu * 1.5) — always meaningful.
            sampled_mu = max(min(mu + delta, mu * _DRIVER_CLIP_HI), mu * _DRIVER_CLIP_LO)
            # Apply absolute physical clamp ONLY if μ already lies inside
            # it — otherwise the clamp is calibrated for a different
            # unit-system than the stored μ (e.g. WACC bounds (0.04, 0.25)
            # assume absolute % WACC, but real LA payloads store a bps
            # delta where μ ≈ 0.001-0.01). Applying it would deterministically
            # bump every sample to the clamp edge, blowing up the slope.
            bounds = _DRIVER_SPECS.get(d, {}).get("bounds", (-math.inf, math.inf))
            if bounds[0] <= mu <= bounds[1]:
                sampled_mu = max(min(sampled_mu, bounds[1]), bounds[0])
            price += slope * (sampled_mu - mu)
        # Guard: extreme negative prices are nonsensical. Floor at 0.01.
        if not math.isfinite(price) or price <= 0:
            continue
        samples.append(price)

    if len(samples) < 100:
        log.debug("price_distribution: only %d valid samples — bailing", len(samples))
        return None

    samples.sort()
    quantiles = _quantiles(samples, [0.10, 0.25, 0.50, 0.75, 0.90])
    p10, p25, p50, p75, p90 = quantiles

    # Probability strip — relative to current price.
    cp = current_price if (current_price and current_price > 0) else None
    prob_above_current = (
        _fraction_above(samples, cp) if cp else None
    )
    prob_return_above_10 = (
        _fraction_above(samples, cp * 1.10) if cp else None
    )
    prob_return_below_minus10 = (
        _fraction_below(samples, cp * 0.90) if cp else None
    )

    mean_price = sum(samples) / len(samples)

    kde = _kde(samples, bins=_KDE_BINS)

    return {
        "samples_count": len(samples),
        "p10": round(p10, 4),
        "p25": round(p25, 4),
        "p50": round(p50, 4),
        "p75": round(p75, 4),
        "p90": round(p90, 4),
        "mean": round(mean_price, 4),
        "prob_above_current": (
            round(prob_above_current, 4) if prob_above_current is not None else None
        ),
        "prob_return_above_10pct": (
            round(prob_return_above_10, 4) if prob_return_above_10 is not None else None
        ),
        "prob_return_below_minus10pct": (
            round(prob_return_below_minus10, 4)
            if prob_return_below_minus10 is not None
            else None
        ),
        "kde": kde,
        "scenario_anchors": {k: round(v, 4) for k, v in anchors.items()},
        "scenario_weights": {k: round(v, 4) for k, v in weights.items()},
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "source": "monte_carlo_v1",
    }


def build_user_distribution(
    checklist: dict[str, Any] | None,
    current_price: float | None,
    *,
    per_scenario_prices: dict[str, Any] | None = None,
    probabilities: dict[str, Any] | None = None,
    seed: int | None = 7,
) -> dict[str, Any] | None:
    """Real Monte-Carlo price distribution over the USER's edited assumptions.

    The Idea Lab shows an instant client-side *estimate* of "your" distribution
    while sliders move; this is the on-demand REAL version. It overlays the
    user's repriced per-scenario anchors (`per_scenario_prices` — the same
    `display_price`s the cards show, authoritatively produced by
    `valuation_blend.compute_blend`) and the user's scenario odds onto Dawo's
    persisted checklist, then re-runs the same deterministic scenario Monte
    Carlo (`compute_price_distribution`). Dawo's `per_scenario_assumptions` +
    `sensitivity_analysis` are kept for the within-scenario noise structure, so
    the curve's dispersion is grounded in the model while its centre/odds are
    the user's. Pure compute, no model/LLM run. Returns None on insufficient
    inputs; never raises.

    A fixed `seed` makes repeat runs of identical assumptions reproducible (no
    jarring re-shuffle of the curve when the user clicks "Run" twice).
    """
    if not isinstance(checklist, dict):
        return None
    try:
        synth = dict(checklist)

        # Override the per-scenario anchors with the user's repriced prices
        # (drop non-positive / non-numeric so a partial edit can't poison the mix).
        if isinstance(per_scenario_prices, dict):
            overrides: dict[str, float] = {}
            for s in _SCENARIOS:
                v = per_scenario_prices.get(s)
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(fv) and fv > 0:
                    overrides[s] = fv
            if overrides:
                synth["per_scenario_blended_prices"] = {
                    **(checklist.get("per_scenario_blended_prices") or {}),
                    **overrides,
                }

        # User odds if provided + valid, else Dawo's persisted probabilities.
        norm = _normalize_weights(probabilities) if probabilities else None
        if norm:
            synth["scenario_probabilities"] = norm

        dist = compute_price_distribution(synth, current_price, seed=seed)
        if dist:
            dist = dict(dist)
            dist["source"] = "monte_carlo_user_v1"
        return dist
    except Exception:
        log.warning("build_user_distribution failed", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _has_required_inputs(psa: Any, psb: Any, probs: Any) -> bool:
    if not isinstance(psa, dict) or not isinstance(psb, dict) or not isinstance(probs, dict):
        return False
    # At least one scenario must have a usable anchor.
    return any(
        isinstance((psb or {}).get(s), (int, float)) and (psb or {}).get(s, 0) > 0
        for s in _SCENARIOS
    )


def _normalize_weights(probs: Any) -> dict[str, float] | None:
    raw: dict[str, float] = {}
    for s in _SCENARIOS:
        v = (probs or {}).get(s)
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv) and fv > 0:
            raw[s] = fv
    if not raw:
        return None
    total = sum(raw.values())
    if total <= 0:
        return None
    return {k: v / total for k, v in raw.items()}


def _resolve_path(block: dict[str, Any], path: str) -> Any:
    """Look up a dotted path inside a nested dict. Returns None if any
    segment is missing or non-dict."""
    cur: Any = block
    for seg in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(seg)
    return cur


def _build_driver_means(psa: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Extract per-scenario driver μ values using the alias paths in
    `_DRIVER_SPECS`. Tries paths in order; first numeric value wins."""
    out: dict[str, dict[str, float]] = {}
    for s in _SCENARIOS:
        block = (psa or {}).get(s) or {}
        if not isinstance(block, dict):
            continue
        scen_mus: dict[str, float] = {}
        for d, spec in _DRIVER_SPECS.items():
            for path in spec["mu_paths"]:
                raw = _resolve_path(block, path)
                try:
                    fv = float(raw)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(fv):
                    continue
                # wacc is stored in bps as a delta; convert to decimal so
                # σ-scaling vs other unit-percent drivers stays consistent
                # (and the linear slope is dollars per unit-decimal-WACC,
                # not per bps).
                if d == "wacc" and path.endswith("_bps"):
                    fv = fv / 10_000.0
                scen_mus[d] = fv
                break
        if scen_mus:
            out[s] = scen_mus
    return out


def _canonical_driver_for_alias(alias: str) -> str | None:
    """Reverse-lookup: which canonical driver does a sensitivity_analysis
    assumption name refer to?"""
    al = (alias or "").lower()
    for d, spec in _DRIVER_SPECS.items():
        if al in [a.lower() for a in spec["sens_aliases"]]:
            return d
    return None


def _build_driver_slopes(
    checklist: dict[str, Any],
    anchors: dict[str, float],
    psa: dict[str, Any] | None,
    mus: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """Build $/share-per-unit-driver slope map per scenario.

    Real LA payload shape (verified on NVDA):
        sensitivity_analysis = {
          "shock_pct": 0.1,
          "baseline_price": 355.23,
          "ranked": [
            {"assumption": "base_growth", "price_up": 420.39,
             "price_down": 299.29, "delta_up_pct": 0.1834, ...},
            ...
          ]
        }

    The slope (dollars-per-unit-driver) is computed as:
        slope = (price_up - price_down) / (2 × shock_pct × μ_d)

    where μ_d is the base-scenario driver value. The slope is signed:
    positive means "increasing the driver raises the price."

    Fallback to narrative_sensitivity magnitudes when sensitivity_analysis
    is absent. Returns {scenario: {canonical_driver_name: slope}}.
    """
    out: dict[str, dict[str, float]] = {s: {} for s in _SCENARIOS}

    sa = checklist.get("sensitivity_analysis")
    if isinstance(sa, dict):
        ranked = sa.get("ranked")
        shock_pct = sa.get("shock_pct") or 0.10
        try:
            shock_pct = float(shock_pct)
        except (TypeError, ValueError):
            shock_pct = 0.10
        base_mus = (mus or {}).get("base") or {}
        if isinstance(ranked, list):
            for entry in ranked:
                if not isinstance(entry, dict):
                    continue
                alias = entry.get("assumption")
                canonical = _canonical_driver_for_alias(alias) if alias else None
                if not canonical:
                    continue
                price_up = entry.get("price_up")
                price_down = entry.get("price_down")
                try:
                    pu = float(price_up); pd = float(price_down)
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(pu) and math.isfinite(pd)):
                    continue
                mu = base_mus.get(canonical)
                if mu is None or not math.isfinite(mu) or mu == 0:
                    continue
                # Slope = ΔP / ΔD where ΔD = 2 × shock_pct × |μ|.
                # Use signed (price_up - price_down) so a driver that
                # raises price on positive shock yields a positive slope.
                delta_d = 2.0 * shock_pct * abs(mu)
                if delta_d == 0:
                    continue
                slope = (pu - pd) / delta_d
                for s in _SCENARIOS:
                    out[s][canonical] = slope

    # Fallback: narrative_sensitivity gives us per-driver dollar magnitudes
    # without specific driver mapping. Treat average |magnitude_dollar| as
    # a half-range under a 10% driver shock and spread across all canonical
    # drivers — coarse but better than zero noise.
    if not any(out.values()):
        ns = checklist.get("narrative_sensitivity")
        if isinstance(ns, list):
            mags = []
            for d in ns:
                if not isinstance(d, dict):
                    continue
                v = d.get("magnitude_dollar")
                try:
                    fv = abs(float(v))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(fv) and fv > 0:
                    mags.append(fv)
            if mags:
                avg = sum(mags) / len(mags)
                base_mus = (mus or {}).get("base") or {}
                for s in _SCENARIOS:
                    for canonical, mu in base_mus.items():
                        if mu and math.isfinite(mu):
                            out[s][canonical] = avg / (0.10 * abs(mu))
    return out


def _coerce_dollar_delta(v: Any, anchor: float) -> float | None:
    """Accept a value that may be a dollar delta or a fraction-of-price
    move. Returns absolute dollar delta against `anchor` ($/share)."""
    if v is None:
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fv):
        return None
    # Heuristic: if |fv| < 1 we assume it's a fractional move (e.g. 0.12
    # = +12% of price). Otherwise treat as dollars.
    if abs(fv) < 1.0 and anchor > 0:
        return fv * anchor
    return fv


def _sample_scenario(
    rng: random.Random,
    keys: list[str],
    cdf: list[float],
) -> str:
    u = rng.random()
    for i, c in enumerate(cdf):
        if u <= c:
            return keys[i]
    return keys[-1]


def _quantiles(sorted_samples: list[float], qs: Iterable[float]) -> list[float]:
    n = len(sorted_samples)
    out: list[float] = []
    for q in qs:
        if n == 0:
            out.append(0.0)
            continue
        idx = q * (n - 1)
        lo = int(math.floor(idx))
        hi = int(math.ceil(idx))
        if lo == hi:
            out.append(sorted_samples[lo])
        else:
            frac = idx - lo
            out.append(sorted_samples[lo] * (1 - frac) + sorted_samples[hi] * frac)
    return out


def _fraction_above(sorted_samples: list[float], threshold: float) -> float:
    # Binary search for threshold; fraction above = (n - idx) / n.
    n = len(sorted_samples)
    if n == 0:
        return 0.0
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_samples[mid] < threshold:
            lo = mid + 1
        else:
            hi = mid
    return (n - lo) / n


def _fraction_below(sorted_samples: list[float], threshold: float) -> float:
    n = len(sorted_samples)
    if n == 0:
        return 0.0
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_samples[mid] <= threshold:
            lo = mid + 1
        else:
            hi = mid
    return lo / n


def _kde(sorted_samples: list[float], *, bins: int) -> dict[str, list[float]]:
    """Lightweight Gaussian KDE over a fixed-bin grid.

    Silverman's rule for bandwidth: h = 0.9 * min(σ, IQR/1.34) * n^(-1/5)
    """
    n = len(sorted_samples)
    if n < 2:
        return {"x": [], "y": []}

    lo = sorted_samples[0]
    hi = sorted_samples[-1]
    if hi <= lo:
        return {"x": [], "y": []}

    # Add a small pad so the curve doesn't clip at the extremes.
    pad = (hi - lo) * 0.05
    lo -= pad
    hi += pad

    # Stats for Silverman.
    mean = sum(sorted_samples) / n
    var = sum((s - mean) ** 2 for s in sorted_samples) / max(1, n - 1)
    sd = math.sqrt(var) if var > 0 else (hi - lo) / 6.0
    q1 = sorted_samples[max(0, int(n * 0.25) - 1)]
    q3 = sorted_samples[min(n - 1, int(n * 0.75))]
    iqr = max(q3 - q1, 1e-6)
    h = 0.9 * min(sd, iqr / 1.34) * (n ** (-1 / 5))
    if h <= 0:
        h = (hi - lo) / 50.0

    inv_h_sqrt_2pi = 1.0 / (h * math.sqrt(2 * math.pi))

    step = (hi - lo) / max(1, bins - 1)
    xs: list[float] = [lo + i * step for i in range(bins)]
    ys: list[float] = []
    inv_n = 1.0 / n
    for x in xs:
        # Sum Gaussian kernels centred at each sample.
        acc = 0.0
        for s in sorted_samples:
            z = (x - s) / h
            acc += math.exp(-0.5 * z * z)
        ys.append(acc * inv_h_sqrt_2pi * inv_n)

    return {
        "x": [round(x, 4) for x in xs],
        "y": [round(y, 8) for y in ys],
    }
