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
