"""Bull / base / bear composed from NAMED drivers, sized by the engine.

Four deterministic sources for a scenario price were tried and measured on live
kernels, and each failed:

  frontier positions   no spread BY CONSTRUCTION — every point reproduces spot,
                       and pricing them on growth alone inverted the order
                       (NVDA bear $368 above bull $184).
  cohort percentiles   far too low. The cohort's p50 five-year CAGR is 0.4%, so
                       NVDA priced at -69% and AVGO at -88%.
  own dispersion       fine for a stable name (AAPL -19%/+25%), absurd for a
                       volatile one — NVDA's own sigma is 49pp and the DCF is
                       convex, giving +912%.
  own, cohort-clamped  collapses. Cohort p90 is 10.5%, below every mega-cap's
                       required path, so all three scenarios land on one number.

So a scenario price cannot come from the price, the cohort, or the company's own
volatility. It has to come from the BUSINESS, which is the half the model can do
— and it already does: `narrative_sensitivity` has the agent name a driver, its
mechanism, its direction and the model input it acts through, then attaches the
TORNADO'S MEASURED span for that input. The model never supplies a magnitude.

That module's own history is the argument for this design: when the agent WAS
asked for magnitudes, five of eight drivers on the audited MSFT runs carried an
identical figure because all came from one LARGE x HIGH bucket, and the dollar
values tracked the share price rather than the business.

So: bull is the price with every favourable driver landing, bear with every
adverse one, and base is the probability-weighted expectation between them.
Every number is the engine's; every name and direction is the model's.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# A driver with no measured span carries no number — never an invented one.
# Composition is multiplicative: two independent +10% drivers give +21%, not
# +20%, and a -50% driver cannot take the price below zero.
COMPOUND = os.getenv("XE_SCENARIO_COMPOUND", "1").lower() in ("1", "true", "yes")


def _move(d: dict) -> float | None:
    imp = d.get("impact") if isinstance(d, dict) else None
    if not isinstance(imp, dict):
        return None
    v = imp.get("move_pct")
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _apply(base: float, moves: list[float]) -> float:
    if not moves:
        return base
    if COMPOUND:
        out = base
        for m in moves:
            out *= (1.0 + m / 100.0)
        return out
    return base * (1.0 + sum(moves) / 100.0)


def compose(checklist: Any, base_price: float | None) -> dict:
    """Scenario prices from the named drivers. Never raises.

    Returns `{"ok": bool, scenarios: [...], drivers_used, drivers_unpriced}`.
    A scenario with no drivers on its side returns the base price and says so,
    rather than manufacturing a spread.
    """
    try:
        if not isinstance(checklist, dict) or not base_price or base_price <= 0:
            return {"ok": False, "reason": "no_base_price"}
        # `narrative_sensitivity` is the RAW agent submission and carries no
        # magnitudes by design. `narrative_sensitivity_priced` is the same list
        # after the tornado's measured spans are attached, which is the only
        # version that can be composed. Reading the raw key returns a spread of
        # exactly zero and looks like a working composer.
        drivers = checklist.get("narrative_sensitivity_priced")
        if not isinstance(drivers, list) or not drivers:
            return {"ok": False, "reason": "no_priced_drivers"}

        up, down, unpriced = [], [], []
        for d in drivers:
            m = _move(d)
            if m is None:
                unpriced.append(d.get("name"))
                continue
            (up if m > 0 else down).append((d, m))

        # A non-empty driver list where NOTHING carries a measured span would
        # otherwise return bull == base == bear == spot: three identical numbers
        # presented as a scenario analysis. Refuse instead. Caught by test, not
        # by inspection — the zero spread is indistinguishable from a working
        # composer until you compare the three.
        if not up and not down:
            return {"ok": False, "reason": "no_priced_drivers",
                    "drivers_unpriced": unpriced}

        bull = _apply(base_price, [m for _, m in up])
        bear = _apply(base_price, [m for _, m in down])

        # Base is the probability-weighted expectation, not the midpoint: a
        # 20%-likely upside and an 80%-likely downside should not average out.
        weighted = []
        for d, m in up + down:
            p = d.get("probability")
            try:
                p = float(p) if p is not None else None
            except (TypeError, ValueError):
                p = None
            if p is None:
                p = {"high": 0.75, "medium": 0.5, "low": 0.25}.get(
                    str(d.get("probability_band") or "").lower(), 0.5)
            weighted.append(m * max(0.0, min(1.0, p)))
        base = _apply(base_price, weighted)

        def _side(kind, price, items):
            return {
                "kind": kind,
                "price": round(price, 2),
                "vs_base_price_pct": round((price / base_price - 1.0) * 100.0, 1),
                "drivers": [
                    {"name": d.get("name"), "mechanism": d.get("mechanism"),
                     "maps_to": d.get("maps_to"), "move_pct": m,
                     "probability_band": d.get("probability_band")}
                    for d, m in items
                ],
            }

        return {
            "ok": True,
            "base_price": round(base_price, 2),
            "scenarios": [
                _side("bear", bear, down),
                _side("base", base, up + down),
                _side("bull", bull, up),
            ],
            "drivers_used": len(up) + len(down),
            "drivers_unpriced": unpriced,
            "basis": ("bull = every favourable driver lands; bear = every adverse "
                      "one; base = probability-weighted. Spans measured by the "
                      "tornado, never authored by the model."),
        }
    except Exception as e:
        log.warning("scenario_composer.compose failed: %s", e)
        return {"ok": False, "reason": str(e)}
