"""Absent seat values must not be fabricated as zeros.

`pa._z` is already correct about missing data: it computes mu/sd over the PRESENT
values and returns 0.0 — the cross-sectional mean in z-space — for the rest, which
neutralises an absent observation. The ledger's call sites defeated that by writing
`g.get(key) or 0.0`, converting None into a RAW-space zero before standardisation.
That fabricated zero enters mu/sd, and unless the raw distribution is centred on
zero the missing name lands in a tail instead of the middle. On `macro_regime_tilt`,
where ~20% of values were absent, that pushed a fifth of the cross-section one way.

A parse failure also has to stay distinguishable from a real reading: 0.0 is a
meaningful value for bull-minus-bear dispersion (the advocates agreed).
"""
from __future__ import annotations

import pytest

from app.evals import forward_ledger as fl
from app.evals import alpha_phase_a as pa


# ---------------------------------------------------------------------------
# the helper _z contract this all rests on
# ---------------------------------------------------------------------------

def test_z_neutralises_none_at_the_mean():
    """Baseline: _z already does the right thing, which is why the fix is just to
    stop pre-filling zeros."""
    zs = pa._z([100.0, 102.0, 104.0, None])
    assert zs[3] == 0.0, "absent value should sit at the mean in z-space"
    # and the present values are standardised about their own mean, not about 0
    assert zs[0] < 0 < zs[2]


def test_raw_zero_fill_would_distort_the_cross_section():
    """Demonstrates the defect the fix removes: on a distribution far from zero,
    a fabricated raw 0.0 becomes an extreme z AND drags mu/sd."""
    present = [100.0, 102.0, 104.0]
    honest = pa._z(present + [None])
    fabricated = pa._z(present + [0.0])          # what `or 0.0` used to produce

    assert honest[3] == 0.0
    assert fabricated[3] < -1.0, "a fake zero lands in the tail"
    # the fabrication also moves the OTHER names' scores
    assert honest[:3] != fabricated[:3]


# ---------------------------------------------------------------------------
# _seat_dispersion: parse failure vs genuine agreement
# ---------------------------------------------------------------------------

def test_dispersion_none_when_an_advocate_failed():
    assert fl._seat_dispersion({"bull_case_gap": 0.4, "bear_case_gap": None}) is None
    assert fl._seat_dispersion({"bull_case_gap": None, "bear_case_gap": -0.2}) is None
    assert fl._seat_dispersion({}) is None


def test_dispersion_zero_is_preserved_as_a_real_reading():
    """Both advocates parsed and agreed — that is 0.0, not missing."""
    got = fl._seat_dispersion({"bull_case_gap": 0.25, "bear_case_gap": 0.25})
    assert got == 0.0 and got is not None


def test_dispersion_computes_the_spread():
    assert fl._seat_dispersion({"bull_case_gap": 0.4, "bear_case_gap": -0.1}) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# _missing_aware at the call sites
# ---------------------------------------------------------------------------

def test_missing_aware_preserves_none_and_real_zeros():
    rows = [{"momentum": 0.3}, {"momentum": None}, {"momentum": 0.0}, {}]
    assert fl._missing_aware(rows, "momentum") == [0.3, None, 0.0, None]


def test_ensemble_scores_does_not_tail_a_name_for_one_absent_seat():
    """A name missing ONE seat should be neutral on that seat, not penalised into a
    tail — which is what the raw zero-fill did when the seat's scale was offset."""
    rows = [
        {"symbol": "A", "value": 1.0, "quality": 1.0, "momentum": 100.0,
         "assumption_value_gap": 0.1, "beat_logodds": 0.1,
         "bull_case_gap": 0.2, "bear_case_gap": 0.0,
         "dcf_sensitivity_span": 0.3, "sellside_revision_momentum": 0.1},
        {"symbol": "B", "value": 1.1, "quality": 0.9, "momentum": 102.0,
         "assumption_value_gap": 0.2, "beat_logodds": 0.2,
         "bull_case_gap": 0.3, "bear_case_gap": 0.1,
         "dcf_sensitivity_span": 0.4, "sellside_revision_momentum": 0.2},
        {"symbol": "C", "value": 0.9, "quality": 1.1, "momentum": 104.0,
         "assumption_value_gap": 0.15, "beat_logodds": 0.15,
         "bull_case_gap": 0.25, "bear_case_gap": 0.05,
         "dcf_sensitivity_span": 0.35, "sellside_revision_momentum": 0.15},
        # D is missing momentum entirely; momentum's scale is ~100, so a raw 0.0
        # would have been a ~-1.5 sigma outlier on that seat.
        {"symbol": "D", "value": 1.0, "quality": 1.0, "momentum": None,
         "assumption_value_gap": 0.15, "beat_logodds": 0.15,
         "bull_case_gap": 0.25, "bear_case_gap": 0.05,
         "dcf_sensitivity_span": 0.35, "sellside_revision_momentum": 0.15},
    ]
    fl.ensemble_scores(rows)
    d = next(r for r in rows if r["symbol"] == "D")

    assert d["_seat_mom"] == 0.0, "absent momentum must be neutral, not a tail"
    # D's other seats are mid-pack, so its ensemble should be near the middle too
    scores = sorted(r["_ensemble"] for r in rows)
    assert scores[0] < d["_ensemble"] < scores[-1]


def test_seat_coverage_reports_imputation():
    rows = [
        {"momentum": 0.1, "beat_logodds": 0.2, "bull_case_gap": 0.3, "bear_case_gap": 0.1},
        {"momentum": None, "beat_logodds": 0.2, "bull_case_gap": 0.3, "bear_case_gap": None},
        {"momentum": 0.3, "beat_logodds": None, "bull_case_gap": None, "bear_case_gap": None},
        {"momentum": 0.0, "beat_logodds": 0.0, "bull_case_gap": 0.0, "bear_case_gap": 0.0},
    ]
    cov = fl.seat_coverage(rows, ("momentum", "beat_logodds"))

    assert cov["momentum"] == {"present": 3, "n": 4, "frac": 0.75}
    assert cov["beat_logodds"] == {"present": 3, "n": 4, "frac": 0.75}
    # dispersion needs BOTH advocates
    assert cov["_dispersion"]["present"] == 2
    assert cov["_dispersion"]["frac"] == 0.5


def test_seat_coverage_counts_real_zeros_as_present():
    """A genuine 0.0 is data. Only absence is absence."""
    cov = fl.seat_coverage([{"momentum": 0.0}, {"momentum": None}], ("momentum",))
    assert cov["momentum"]["present"] == 1
