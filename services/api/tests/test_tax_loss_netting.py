"""Capital losses must offset capital gains before anything is taxed.

Found on a real position: a 654 short-term loss beside a 198 long-term gain —
a 456 net capital LOSS — came back owing 29.66 of tax, which is exactly the
long-term gain at 15%. Each bucket was floored at zero independently, so the
loss in one never reached the gain in the other.

This is the kind of wrong number that survives review: it is small, it is
plausible, it appears next to correct figures, and it errs towards *more* tax
— which reads as conservative rather than broken, and quietly argues against
the loss-harvesting the same engine is supposed to find.
"""

from __future__ import annotations

import pytest

from app.engines.tax_engine import _estimate_us_tax


CFG = {"stcg_rate": 0.35, "ltcg_rate": 0.15, "state_rate": 0.0, "niit_applies": False}


def test_a_net_capital_loss_owes_nothing():
    """The exact shape observed in production."""
    result = _estimate_us_tax(CFG, stcg=-654.15, ltcg=197.72)
    assert result["estimated_total_tax"] == 0.0


def test_a_short_term_loss_offsets_a_long_term_gain():
    # 1,000 long-term gain, 400 short-term loss → 600 taxable at the LT rate.
    result = _estimate_us_tax(CFG, stcg=-400.0, ltcg=1000.0)
    assert result["long_term_after_netting"] == pytest.approx(600.0)
    assert result["estimated_total_tax"] == pytest.approx(600.0 * 0.15)


def test_a_long_term_loss_offsets_a_short_term_gain():
    result = _estimate_us_tax(CFG, stcg=1000.0, ltcg=-400.0)
    assert result["short_term_after_netting"] == pytest.approx(600.0)
    assert result["estimated_total_tax"] == pytest.approx(600.0 * 0.35)


def test_gains_in_both_buckets_are_taxed_at_their_own_rates():
    """Netting must not disturb the ordinary case."""
    result = _estimate_us_tax(CFG, stcg=1000.0, ltcg=2000.0)
    assert result["estimated_total_tax"] == pytest.approx(1000 * 0.35 + 2000 * 0.15)


def test_losses_in_both_buckets_owe_nothing_and_earn_the_deduction():
    result = _estimate_us_tax(CFG, stcg=-1000.0, ltcg=-2000.0)
    assert result["estimated_total_tax"] == 0.0
    # Capped at the 3,000 the US allows against ordinary income.
    assert result["net_loss_deduction_benefit"] == pytest.approx(3000 * 0.35)


def test_the_deduction_is_capped_at_three_thousand():
    result = _estimate_us_tax(CFG, stcg=-50000.0, ltcg=0.0)
    assert result["net_loss_deduction_benefit"] == pytest.approx(3000 * 0.35)


def test_the_reported_gains_are_the_pre_netting_figures():
    """What was realised and what is taxable are different facts, and a user
    reconciling against a broker statement needs the first one unchanged."""
    result = _estimate_us_tax(CFG, stcg=-400.0, ltcg=1000.0)
    assert result["short_term_gains"] == pytest.approx(-400.0)
    assert result["long_term_gains"] == pytest.approx(1000.0)
    assert result["short_term_after_netting"] == pytest.approx(0.0)


def test_state_and_niit_still_apply_after_netting():
    cfg = {**CFG, "state_rate": 0.05, "niit_applies": True}
    result = _estimate_us_tax(cfg, stcg=-400.0, ltcg=1000.0)
    expected_rate = 0.15 + 0.05 + 0.038
    assert result["estimated_total_tax"] == pytest.approx(600.0 * expected_rate)
