"""Feasibility on both legs, and the ways a single percentile misleads.

The diagnosis: growth had a cohort prior, a percentile, a burden rule and a
falsifier; margin had a hardcoded global 2%-60% band and nothing, despite a
`margin_delta` cohort prior existing unread. Both the starved high-margin
frontier and the identical bear/base/bull falsifiers came out of that asymmetry.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import feasibility as F

# CAPTURED from build_card("AVGO") in production on 2026-08-30, not invented.
# The first version of this fixture used a `terminal_margin` key that does not
# exist on prior_point; every test passed while the margin leg went unscored for
# every symbol in prod. A fixture asserted from assumption tests the assumption.
CARD = {
    "prior_point": {
        "g0": 0.4472, "lam": 0.1426, "mstar": 0.3701, "T": 5.0026,
        "implied_5y_cagr": 0.3473, "margin_start": 0.4079,
        "growth_durability_pct": 0.95, "chosen_by": "min_mahalanobis",
    },
    "required_path": [{"year": 1, "revenue": 1.447e11,
                       "revenue_growth": 0.4472, "ebitda_margin": 0.4079}],
}


def _scores(growth_p, margin_p):
    def fake(value, cohort, metric, horizon, conn=None):
        p = growth_p if metric == "rev_cagr" else margin_p
        return None if p is None else {
            "value": value, "percentile": p, "median": -0.031, "n": 50,
            "low_confidence": False, "fell_back": False}
    return fake


def test_binding_leg_is_the_harder_one(monkeypatch):
    """AVGO's real shape: growth p95, margin p50. The price is a stretch on
    growth alone, and a single blended number could not say that."""
    monkeypatch.setattr(F, "_leg", F._leg)
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _scores(0.95, 0.50))

    r = F.assess(CARD, conn=None)
    assert r["ok"]
    assert r["binding_leg"] == "growth"
    assert r["binding_percentile"] == pytest.approx(0.95)
    assert r["growth"]["reading"] == "extreme"
    assert r["margin"]["reading"] == "ordinary"
    assert r["verdict"] == "not_supported"
    assert r["burden"] == "reachability"


def test_an_ordinary_growth_requirement_puts_the_burden_on_US(monkeypatch):
    """2.4a: when the price asks for something unremarkable, doubting it is the
    claim that needs a mechanism."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _scores(0.45, 0.40))
    r = F.assess(CARD, conn=None)
    assert r["verdict"] == "ordinary"
    assert r["burden"] == "disagreement"


def test_the_MARGIN_leg_can_bind(monkeypatch):
    """The case the old single-percentile read could not see at all: growth is
    unremarkable but the price needs margin expansion its cohort rarely
    delivers."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _scores(0.40, 0.97))
    r = F.assess(CARD, conn=None)
    assert r["binding_leg"] == "margin"
    assert r["verdict"] == "not_supported"


def test_an_unscored_leg_is_absent_not_passing(monkeypatch):
    """A leg with no cohort prior must come back None and be SAID to be absent.
    Treating it as passing would let an unmeasured margin claim ride."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _scores(0.95, None))
    r = F.assess(CARD, conn=None)
    assert r["ok"]
    assert r["margin"] is None
    assert r["both_legs_scored"] is False
    assert r["binding_leg"] == "growth"


def test_no_priors_at_all_is_not_a_silent_pass(monkeypatch):
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _scores(None, None))
    r = F.assess(CARD, conn=None)
    assert r["ok"] is False
    assert r["reason"] == "no_cohort_priors"


def test_margin_leg_is_scored_from_the_REAL_prior_point_shape(monkeypatch):
    """The regression: prior_point has `mstar`, not `terminal_margin`. Reading
    the wrong key silently unscored the margin leg for every symbol in
    production while this suite stayed green."""
    seen = []

    def fake(value, cohort, metric, horizon, conn=None):
        seen.append(metric)
        return {"value": value, "percentile": 0.5, "median": -0.031, "n": 50}

    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", fake)

    r = F.assess(CARD, conn=None)
    assert "margin_delta" in seen, "the margin leg was never scored"
    assert r["margin"] is not None
    assert r["both_legs_scored"] is True
    # mstar 0.3701 - margin_start 0.4079
    assert r["margin"]["required"] == pytest.approx(-0.0378, abs=1e-4)


def test_prior_point_without_mstar_leaves_margin_UNSCORED(monkeypatch):
    """And when the value genuinely is not there, say so rather than defaulting."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver",
                        lambda v, c, m, h, conn=None: {"value": v, "percentile": 0.5, "n": 50})
    card = {"prior_point": {k: v for k, v in CARD["prior_point"].items() if k != "mstar"},
            "required_path": CARD["required_path"]}
    r = F.assess(card, conn=None)
    assert r["margin"] is None
    assert r["both_legs_scored"] is False


# --- whole-curve robustness -------------------------------------------------

CARD_CURVE = {
    **CARD,
    "frontier": {"points": [
        {"terminal_margin": 0.3579, "margin_delta_pp": -5.0, "implied_5y_cagr": 0.3541},
        {"terminal_margin": 0.4079, "margin_delta_pp": 0.0, "implied_5y_cagr": 0.3297},
        {"terminal_margin": 0.4579, "margin_delta_pp": 5.0, "implied_5y_cagr": 0.3084},
    ]},
}


# The PRIOR POINT is scored before the curve is, so its values must be in the
# table too. Omitting them made `_leg` raise KeyError, which `_leg` swallows,
# which made `assess` bail with "no_cohort_priors" before it ever reached the
# curve -- and the test read as a missing feature rather than a broken fixture.
_PRIOR_ENTRIES = {("rev_cagr", 0.3473): 0.95, ("margin_delta", -0.0378): 0.46}


def _curve_scores(table):
    """table: {(metric, rounded_value): percentile}"""
    full = {**_PRIOR_ENTRIES, **table}
    def fake(value, cohort, metric, horizon, conn=None):
        return {"value": value, "percentile": full[(metric, round(value, 4))],
                "median": 0.0, "n": 50}
    return fake


def test_best_on_curve_picks_the_min_of_the_MAX_leg(monkeypatch):
    """Not the min of either leg — the least demanding WORST leg. A point that
    is p60/p95 is worse than one that is p80/p80."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _curve_scores({
        ("rev_cagr", 0.3541): 0.95, ("margin_delta", -0.05): 0.60,   # max .95
        ("rev_cagr", 0.3297): 0.80, ("margin_delta", 0.0): 0.80,     # max .80  <- best
        ("rev_cagr", 0.3084): 0.60, ("margin_delta", 0.05): 0.97,    # max .97
    }))
    b = F.best_on_curve(CARD_CURVE, None, None)
    assert b["percentile"] == pytest.approx(0.80)
    assert b["margin_delta_pp"] == 0.0


def test_no_escape_by_trading_is_the_default_reading(monkeypatch):
    """AVGO's real shape: the best point is barely better than the chosen one,
    so the curve must NOT be reported as offering a way out."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _curve_scores({
        ("rev_cagr", 0.3541): 0.96, ("margin_delta", -0.05): 0.39,
        ("rev_cagr", 0.3297): 0.95, ("margin_delta", 0.0): 0.46,
        ("rev_cagr", 0.3084): 0.94, ("margin_delta", 0.05): 0.91,
    }))
    r = F.assess(CARD_CURVE, conn=None, cohort=None)
    b = r["best_on_curve"]
    assert b["percentile"] == pytest.approx(0.94)
    assert b["materially_easier"] is False, (
        "a 1pp improvement must not be reported as a way out")


def test_a_genuinely_easier_curve_IS_reported(monkeypatch):
    """The guard must not be inert: when the curve really does offer a much
    easier combination, say so."""
    import app.engines.expectations.base_rate_engine as bre
    monkeypatch.setattr(bre, "score_driver", _curve_scores({
        ("rev_cagr", 0.3541): 0.96, ("margin_delta", -0.05): 0.39,
        ("rev_cagr", 0.3297): 0.95, ("margin_delta", 0.0): 0.46,
        ("rev_cagr", 0.3084): 0.55, ("margin_delta", 0.05): 0.50,
    }))
    r = F.assess(CARD_CURVE, conn=None, cohort=None)
    assert r["best_on_curve"]["percentile"] == pytest.approx(0.55)
    assert r["best_on_curve"]["materially_easier"] is True


def test_absent_frontier_yields_no_curve_claim():
    assert F.best_on_curve(CARD, None, None) is None
