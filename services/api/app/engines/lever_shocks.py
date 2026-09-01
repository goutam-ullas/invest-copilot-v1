"""How far to move each model input, and why that far.

The tornado shocks every input by the same ±10% relative. That is tidy and
arbitrary: on NVDA it means 6.8 percentage points of revenue growth beside 116
basis points of WACC — quantities of completely different natural scale, ranked
against each other as if the comparison meant something.

So each lever gets a shock sized to something defensible about that lever, and
carries the reason with it. The reason travels to the surface: a reader should
see "one standard deviation of its own growth", not an unexplained percentage.

    base_growth       +/- 1 sd of the company's own year-on-year growth
    margin_y5         +/- 1 sd of its own margin history
    wacc              +/- 100 bps, a declared convention
    terminal_growth   +/- 50 bps  (the input is already clamped to 0-5%)
    exit_multiple     +/- 10% relative, the honest fallback

Two of those are the company's own measured dispersion; two are conventions
stated as conventions; one is unchanged and says so. That is not precision, and
it is not pretending to be. It is the difference between a number with a reason
and a number with a default.

ABSOLUTE, NOT RELATIVE, wherever the input has a natural unit. A margin moving
"10% of itself" is a different event at 60% than at 6%; a margin moving one
standard deviation is the same kind of event at both.

Never raises: an input with no defensible shock falls back to the uniform
profile rather than inventing a dispersion.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

UNIFORM_RELATIVE = 0.10

# Conventions, declared rather than derived. A round number a reader can argue
# with beats a derived one they cannot see.
WACC_SHOCK_BPS = 100.0
TERMINAL_GROWTH_SHOCK_BPS = 50.0


def shock_for(lever: str, historical: dict | None) -> dict:
    """The shock for one lever: how much, in what unit, and on what basis.

    Returns {"size", "unit", "basis", "profile"} where `unit` is "absolute"
    (a change in the input's own units) or "relative" (a fraction of it).
    """
    h = historical or {}

    if lever == "base_growth":
        sd = h.get("rev_std_dev")
        if isinstance(sd, (int, float)) and sd > 0:
            return {"size": float(sd), "unit": "absolute", "profile": "calibrated",
                    "basis": f"one standard deviation of its own revenue growth "
                             f"({sd * 100:.1f} points)"}
    elif lever == "margin_y5":
        sd = h.get("ebitda_margin_std_dev")
        if isinstance(sd, (int, float)) and sd > 0:
            return {"size": float(sd), "unit": "absolute", "profile": "calibrated",
                    "basis": f"one standard deviation of its own margin "
                             f"({sd * 100:.1f} points)"}
    elif lever == "wacc":
        return {"size": WACC_SHOCK_BPS / 10000.0, "unit": "absolute",
                "profile": "calibrated",
                "basis": f"{WACC_SHOCK_BPS:.0f} basis points, a stated convention"}
    elif lever == "terminal_growth":
        return {"size": TERMINAL_GROWTH_SHOCK_BPS / 10000.0, "unit": "absolute",
                "profile": "calibrated",
                "basis": f"{TERMINAL_GROWTH_SHOCK_BPS:.0f} basis points, "
                         f"against an input already capped at 5%"}

    # exit_multiple, and anything whose dispersion we do not hold. Unchanged,
    # and it says so rather than borrowing the word "calibrated".
    return {"size": UNIFORM_RELATIVE, "unit": "relative", "profile": "uniform",
            "basis": "10% of its current value — no dispersion measured for this input"}


def apply_shock(current: float, shock: dict, sign: int) -> float:
    """The shocked value. `sign` is +1 or -1."""
    size = float(shock.get("size") or 0.0)
    if shock.get("unit") == "absolute":
        return float(current) + sign * size
    return float(current) * (1.0 + sign * size)


def describe(lever: str, historical: dict | None) -> str:
    """One phrase for the surface, e.g. 'one standard deviation of its own
    revenue growth (49.5 points)'."""
    return str(shock_for(lever, historical).get("basis") or "")
