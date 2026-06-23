"""Catalyst-probability "your view" — an expected-value OVERLAY on the published
expected price.

Dawo's Lead Analyst authors named `narrative_sensitivity` drivers, each with a
signed `magnitude_dollar` (the full per-share swing if the driver plays out vs the
base case's implicit expectation) and a numeric `probability` (0–1, backfilled
from the categorical band). A user can re-set a driver's likelihood; the overlay
reprices:

    your_view = published + Σ_over_edited (user_prob − baseline_prob) × magnitude_dollar

Anchored: with no edits, your_view == published. `magnitude_dollar` is ALREADY
signed (validator enforces sign == direction), so it is used directly.

DOUBLE-COUNTING RULE: this overlay is standalone and incremental — the magnitude
is the swing relative to the base case's *implicit* expectation, so multiplying by
the probability delta is the clean marginal effect. Never express the same lever
as BOTH a DCF assumption edit (which reprices the DCF leg via compute_blend) and a
driver-probability edit. The compose step layers this overlay on top of the
post-DCF expected price; the two use disjoint inputs.

Pure module — no DB, no network. Returns dicts shaped for the ModelDiffCard
contract so the frontend reuses the existing renderer.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# Categorical band → numeric baseline probability. Shared by the driver validator
# (backfill on author) and the overlay (backfill for legacy persisted drivers) so
# the two never drift.
_BAND_PROB = {"low": 0.2, "medium": 0.5, "high": 0.8}
_DEFAULT_PROB = 0.5


def band_to_prob(band: str | None) -> float:
    """Map a low/medium/high band to a numeric probability; default 0.5."""
    return _BAND_PROB.get((band or "").lower(), _DEFAULT_PROB)


def coerce_prob(v) -> float | None:
    """Coerce to a probability in [0,1]; None if missing/garbage/out-of-range."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    if 0.0 <= f <= 1.0:
        return f
    # Accept percent-style inputs (e.g. 20 → 0.20) defensively.
    if 1.0 < f <= 100.0:
        return f / 100.0
    return None


def _driver_baseline_prob(driver: dict) -> float:
    """Numeric baseline probability for a driver — its `probability`, else the
    band, else default."""
    p = coerce_prob(driver.get("probability"))
    if p is not None:
        return p
    return band_to_prob(driver.get("probability_band"))


def compute_driver_ev_view(
    published_expected_price: float | None,
    drivers: list[dict] | None,
    user_prob_overrides: dict | None,
) -> dict:
    """Reprice the published expected price under the user's catalyst likelihoods.

    `user_prob_overrides` maps a driver name (case-insensitive) → likelihood. Only
    named drivers contribute; unknown names are ignored. Returns:
        {ok, published, your_view, total_delta, contributions[], diffs[], matches}
    `diffs` is the ModelDiffCard contract (name · Dawo prob · your prob · $).
    """
    out_err = {
        "type": "driver_compare", "ok": False,
        "published": published_expected_price, "your_view": published_expected_price,
        "total_delta": 0.0, "contributions": [], "diffs": [], "matches": True,
    }
    try:
        base = float(published_expected_price)
    except (TypeError, ValueError):
        return {**out_err, "reason": "no_published_price"}

    drivers = drivers if isinstance(drivers, list) else []
    overrides = user_prob_overrides if isinstance(user_prob_overrides, dict) else {}
    # Case-insensitive name → user prob.
    norm_over = {}
    for k, v in overrides.items():
        p = coerce_prob(v)
        if p is not None and isinstance(k, str):
            norm_over[k.strip().lower()] = p

    contributions: list[dict] = []
    diffs: list[dict] = []
    total_delta = 0.0
    for d in drivers:
        if not isinstance(d, dict):
            continue
        name = (d.get("name") or "").strip()
        if not name:
            continue
        up = norm_over.get(name.lower())
        if up is None:
            continue  # not edited
        baseline_prob = _driver_baseline_prob(d)
        try:
            mag = float(d.get("magnitude_dollar"))
        except (TypeError, ValueError):
            continue
        contribution = (up - baseline_prob) * mag  # signed
        total_delta += contribution
        contributions.append({
            "name": name,
            "baseline_prob": round(baseline_prob, 3),
            "your_prob": round(up, 3),
            "magnitude_dollar": round(mag, 2),
            "contribution": round(contribution, 2),
        })
        diffs.append({
            "key": name,
            "label": name,
            "analyst_value": round(baseline_prob, 3),
            "your_value": round(up, 3),
            "is_pct": True,
            "direction": (None if abs(up - baseline_prob) < 1e-9
                          else ("higher" if up > baseline_prob else "lower")),
            "contribution": round(contribution, 2),
        })

    your_view = base + total_delta
    matches = abs(total_delta) < 0.005
    return {
        "type": "driver_compare",
        "ok": True,
        "published": round(base, 2),
        "your_view": round(your_view, 2),
        "total_delta": round(total_delta, 2),
        "contributions": contributions,
        "diffs": diffs,
        "matches": matches,
    }
