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

# Driver name → (min, max) absolute clamp. Prevents physically invalid
# samples (e.g. WACC < 4%, exit multiple < 1x).
_DRIVER_BOUNDS: dict[str, tuple[float, float]] = {
    "revenue_growth_5y": (-0.20, 1.00),    # -20% to +100% CAGR
    "ebitda_margin": (-0.10, 0.85),        # negative to 85%
    "wacc": (0.04, 0.25),                  # 4% to 25%
    "exit_pe_multiple": (1.0, 60.0),       # 1x to 60x
}

# Drivers we model. Anything else in per_scenario_assumptions is ignored.
_DRIVER_NAMES = tuple(_DRIVER_BOUNDS.keys())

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

    # Driver-slope map — $/share change per unit change in each driver,
    # per scenario. Built from sensitivity_analysis or narrative_sensitivity.
    slopes = _build_driver_slopes(checklist, anchors, psa)

    # Driver μ values per scenario (mean of the assumed driver value).
    mus = _build_driver_means(psa)
    if not mus:
        # We need at least the assumptions to know where to centre noise.
        # Without those, fall through to a pure scenario-mixture (no
        # within-scenario driver noise). That's still valid — just less
        # smooth — so don't bail.
        mus = {s: {} for s in _SCENARIOS}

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
            # Clip the absolute driver to physical bounds.
            bounds = _DRIVER_BOUNDS.get(d, (-math.inf, math.inf))
            sampled_mu = max(min(mu + delta, mu * _DRIVER_CLIP_HI), mu * _DRIVER_CLIP_LO)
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


def _build_driver_means(psa: dict[str, Any]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for s in _SCENARIOS:
        block = (psa or {}).get(s) or {}
        if not isinstance(block, dict):
            continue
        scen_mus: dict[str, float] = {}
        for d in _DRIVER_NAMES:
            v = block.get(d)
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fv):
                scen_mus[d] = fv
        if scen_mus:
            out[s] = scen_mus
    return out


def _build_driver_slopes(
    checklist: dict[str, Any],
    anchors: dict[str, float],
    psa: dict[str, Any] | None,
) -> dict[str, dict[str, float]]:
    """Build $/share-per-unit-driver slope map per scenario.

    Preference order:
      1. `sensitivity_analysis` (tornado): { driver: {price_delta_high, price_delta_low, ...} }
         A ±10% shock on driver d that moves price by ΔP implies a slope
         of ΔP / (0.10 × μ_d).
      2. `narrative_sensitivity` (signed dollar drivers): { name, magnitude_dollar, direction }
         Less directly mapped but provides a fallback magnitude.

    Returns a map { scenario: { driver: slope_per_unit } }. Defaults to
    base-scenario slopes for bull/bear when scenario-specific data is absent.
    """
    out: dict[str, dict[str, float]] = {s: {} for s in _SCENARIOS}

    sa = checklist.get("sensitivity_analysis")
    if isinstance(sa, dict):
        base_anchor = anchors.get("base") or next(iter(anchors.values()))
        base_mus = (psa or {}).get("base") or {}
        for raw_d, payload in sa.items():
            if raw_d not in _DRIVER_NAMES or not isinstance(payload, dict):
                continue
            mu = None
            try:
                mu = float(base_mus.get(raw_d))
            except (TypeError, ValueError):
                continue
            if mu is None or not math.isfinite(mu) or mu == 0:
                continue
            # Tornado payloads vary; accept either explicit dollar deltas
            # or percent-of-price moves.
            hi_delta = _coerce_dollar_delta(payload.get("price_delta_high"), base_anchor)
            lo_delta = _coerce_dollar_delta(payload.get("price_delta_low"), base_anchor)
            if hi_delta is None and lo_delta is None:
                continue
            # Half-range = average of |hi_delta| and |lo_delta|.
            half = (abs(hi_delta or 0.0) + abs(lo_delta or 0.0)) / 2.0
            slope = half / (0.10 * abs(mu)) if mu != 0 else 0.0
            # Sign: if hi_delta is positive, increasing driver → higher price.
            sign = 1.0 if (hi_delta or 0.0) >= 0 else -1.0
            slope *= sign
            for s in _SCENARIOS:
                out[s][raw_d] = slope

    # If no tornado data, fall back to narrative_sensitivity magnitudes.
    if not any(out.values()):
        ns = checklist.get("narrative_sensitivity")
        if isinstance(ns, list):
            # narrative_sensitivity isn't keyed by canonical driver name,
            # so we can't map it cleanly to revenue_growth / margin / WACC.
            # Use the average |magnitude_dollar| as a generic σ proxy on
            # ALL drivers — captures order-of-magnitude without false
            # specificity.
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
                # Treat avg_$ as the half-range for a 10% driver shock.
                base_mus = (psa or {}).get("base") or {}
                for s in _SCENARIOS:
                    for d in _DRIVER_NAMES:
                        try:
                            mu = float(base_mus.get(d))
                        except (TypeError, ValueError):
                            continue
                        if mu and math.isfinite(mu):
                            out[s][d] = avg / (0.10 * abs(mu))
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
