# tests/test_expectations_scoring.py
"""PR-0.2 — pure proper-scoring math."""
from __future__ import annotations

import pytest

from app.engines.expectations import scoring


class TestPinball:
    def test_perfect_median(self):
        # realized == every quantile → loss 0
        assert scoring.pinball_loss(100.0, {"p50": 100.0}) == 0.0

    def test_hand_computed(self):
        # y=110, quantiles p10=90, p50=100, p90=120
        # L_.1 = .1*(110-90) = 2.0 ; L_.5 = .5*(110-100) = 5.0
        # L_.9 = .9*(110-120) vs -.1*(110-120): max(-9, 1) = 1.0
        val = scoring.pinball_loss(110.0, {"p10": 90, "p50": 100, "p90": 120})
        assert val == pytest.approx((2.0 + 5.0 + 1.0) / 3)

    def test_scale_normalization(self):
        raw = scoring.pinball_loss(110.0, {"p50": 100.0})
        scaled = scoring.pinball_loss(110.0, {"p50": 100.0}, scale=100.0)
        assert scaled == pytest.approx(raw / 100.0)

    def test_empty_quantiles(self):
        assert scoring.pinball_loss(110.0, {}) is None
        assert scoring.pinball_loss(110.0, None) is None

    def test_crps_is_twice_pinball(self):
        q = {"p10": 90, "p50": 100, "p90": 120}
        assert scoring.crps_from_quantiles(110.0, q) == pytest.approx(
            2 * scoring.pinball_loss(110.0, q))


class TestCoverage:
    def test_inside(self):
        assert scoring.coverage_hit(100, {"p10": 90, "p50": 105, "p90": 120}) == 1.0

    def test_outside(self):
        assert scoring.coverage_hit(200, {"p10": 90, "p90": 120}) == 0.0

    def test_missing_levels(self):
        assert scoring.coverage_hit(100, {"p50": 105}) is None


class TestRps:
    def test_perfect_forecast(self):
        assert scoring.rps([0, 0, 1, 0, 0], 2) == pytest.approx(0.0)

    def test_uniform_known_value(self):
        # uniform over 5, outcome in bucket 0:
        # cumF = .2,.4,.6,.8,1.0; cumO = 1 everywhere
        # sum (cumF-1)^2 = .64+.36+.16+.04+0 = 1.2 → /4 = 0.30
        assert scoring.rps([0.2] * 5, 0) == pytest.approx(0.30)

    def test_normalizes_probs(self):
        assert scoring.rps([2, 2, 2, 2, 2], 0) == pytest.approx(0.30)

    def test_worst_forecast_beats_nothing(self):
        # all mass in the wrong extreme bucket is the worst RPS
        worst = scoring.rps([1, 0, 0, 0, 0], 4)
        assert worst == pytest.approx(1.0)

    def test_invalid_outcome(self):
        assert scoring.rps([0.2] * 5, 9) is None


class TestBrier:
    def test_basics(self):
        assert scoring.brier(1.0, True) == 0.0
        assert scoring.brier(0.0, True) == 1.0
        assert scoring.brier(0.7, True) == pytest.approx(0.09)
        assert scoring.brier(0.7, False) == pytest.approx(0.49)

    def test_out_of_range(self):
        assert scoring.brier(1.5, True) is None


class TestQuintileIndex:
    def test_buckets(self):
        bps = [-0.10, -0.03, 0.03, 0.10]
        assert scoring.quintile_index(-0.20, bps) == 0
        assert scoring.quintile_index(-0.05, bps) == 1
        assert scoring.quintile_index(0.0, bps) == 2
        assert scoring.quintile_index(0.05, bps) == 3
        assert scoring.quintile_index(0.50, bps) == 4


class TestNormalQuantiles:
    def test_symmetric(self):
        q = scoring.normal_quantiles(100.0, 10.0)
        assert q["p50"] == 100.0
        assert q["p90"] - 100.0 == pytest.approx(100.0 - q["p10"])
        assert q["p90"] == pytest.approx(100.0 + 12.8155, abs=0.01)


class TestEventOutcome:
    def test_kinds(self):
        assert scoring.event_outcome({"kind": "return_above", "threshold": 0.1}, 0.2) is True
        assert scoring.event_outcome({"kind": "return_above", "threshold": 0.1}, 0.05) is False
        assert scoring.event_outcome({"kind": "return_below", "threshold": -0.1}, -0.2) is True
        assert scoring.event_outcome({"kind": "return_within", "lo": -0.1, "hi": 0.1}, 0.0) is True
        assert scoring.event_outcome({"kind": "return_within", "lo": -0.1, "hi": 0.1}, 0.2) is False
        assert scoring.event_outcome({"kind": "unknown"}, 0.0) is None
        assert scoring.event_outcome({"kind": "return_above"}, 0.0) is None
