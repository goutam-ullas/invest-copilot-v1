"""Carry/curve pod signal — pure, no DB. See app/evals/carry_pod.py."""
from app.evals import carry_pod as cp


def test_carry_weight_steep_long():
    assert cp.carry_weight(1.5) == 1.0          # steep -> full long duration
    assert cp.carry_weight(3.0) == 1.0          # clipped
    assert abs(cp.carry_weight(0.75) - 0.5) < 1e-9


def test_carry_weight_inverted_short():
    assert cp.carry_weight(-1.5) == -1.0        # inverted -> full short duration
    assert cp.carry_weight(-3.0) == -1.0
    assert abs(cp.carry_weight(-0.75) - (-0.5)) < 1e-9


def test_carry_weight_flat_zero():
    assert cp.carry_weight(0.0) == 0.0
