"""The analyst is now told what the price is already assuming.

`expectations_inversion` solves multi-driver — initial growth, fade rate,
steady-state margin, margin-ramp horizon — for the driver set that reproduces
spot, regularised toward the cohort base-rate prior. Price enters once, as the
question. It was built, deployed, and never handed to the Lead Analyst,
because `XE_IMPLIED_BRIEF` was off: the analyst valued each company from
scratch and only met the price at the end.
"""
from __future__ import annotations

import os

import pytest

from app.engines.quant_briefing import _implied_brief_enabled, _render_implied_expectations


# The live MSFT inversion on 2026-08-27.
MSFT = {
    "ok": True, "invertible": True, "spot": 505.43,
    "implied": {"g0": 0.4066, "implied_5y_cagr": 0.3121,
                "terminal_margin": 0.4867, "margin_start": 0.5343},
    "growth_durability_pct": 0.9437,
    "solve": {"multi_driver": True, "converged": True, "bound_side": None},
    "dual": {"consensus_growth": 0.3801, "implied_wacc": 0.0923,
             "implied_erp": 0.0356},
    "interpretation": ("Market prices a p94 growth-durability path (implied 5y "
                       "rev CAGR 31.2%) — a demanding, rarely-achieved "
                       "expectation vs the cohort."),
}


def test_the_block_is_on_by_default():
    """It shipped dark for months. The whole point is that the analyst sees it."""
    os.environ.pop("XE_IMPLIED_BRIEF", None)
    assert _implied_brief_enabled() is True


def test_it_can_still_be_shipped_dark(monkeypatch):
    monkeypatch.setenv("XE_IMPLIED_BRIEF", "0")
    assert _implied_brief_enabled() is False


def test_the_block_frames_the_price_as_the_question():
    out = _render_implied_expectations(MSFT)
    assert "what the current price is pricing in" in out
    assert "31.2%" in out                      # the implied path
    assert "p94" in out                        # how often that has happened
    assert "not a target" in out               # it is context, never an anchor


def test_the_dual_read_is_shown():
    """If consensus growth is right instead, what risk premium is the market
    demanding? That is the other half of the expectations question."""
    out = _render_implied_expectations(MSFT)
    assert "3.6%" in out and "risk premium" in out


def test_a_non_invertible_name_says_so_instead_of_inventing_a_number():
    """Banks, REITs and insurers are not FCF-invertible — the JPM +229%
    garbage-DCF case. Returning a number there would be worse than silence."""
    out = _render_implied_expectations({
        "ok": True, "invertible": False, "reason": "sector_not_fcf_invertible",
        "sector_methods": ["P/TBV", "residual income"],
    })
    assert "Not FCF-invertible" in out
    assert "P/TBV" in out


def test_nothing_renders_without_a_successful_inversion():
    assert _render_implied_expectations(None) is None
    assert _render_implied_expectations({"ok": False}) is None
