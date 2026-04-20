# services/api/tests/test_per_method_directional.py
"""Phase 7.12d — tests for per-method directional accuracy in valuation_backtest.

Covers compute_per_method_directional_accuracy() which reads
per_scenario_method_prices.base.{dcf,forward_pe,peer,consensus,peg} from each
analyst_rankings row and scores each method's directional agreement with
realized forward returns.
"""
from __future__ import annotations

from app.evals.valuation_backtest import compute_per_method_directional_accuracy


def _rec(sym: str, entry: float, realized: float, method_prices: dict) -> dict:
    return {
        "symbol": sym,
        "entry_price": entry,
        "method_prices_base": method_prices,
        "returns": {90: realized},
    }


class TestPerMethodDirectional:
    def test_empty_records_returns_skipped(self):
        r = compute_per_method_directional_accuracy([], horizon=90)
        assert r["skipped"] is True
        assert r["total_method_samples"] == 0

    def test_no_method_prices_still_returns_shape(self):
        recs = [_rec(f"S{i}", 100.0, 0.10, {}) for i in range(5)]
        r = compute_per_method_directional_accuracy(recs, horizon=90)
        assert r["total_method_samples"] == 0
        assert "methods" in r
        for m in ("dcf", "forward_pe", "peer", "consensus", "peg"):
            assert r["methods"][m]["skipped"] is True

    def test_perfect_directional_agreement(self):
        """DCF predicts +10%, stock goes up → hit. Bulk of records should fire."""
        recs = [
            _rec("S1", 100.0, 0.10, {"dcf": 110.0}),
            _rec("S2", 100.0, 0.15, {"dcf": 120.0}),
            _rec("S3", 100.0, 0.20, {"dcf": 115.0}),
        ]
        r = compute_per_method_directional_accuracy(recs, horizon=90)
        assert r["methods"]["dcf"]["sample_size"] == 3
        assert r["methods"]["dcf"]["hit_rate"] == 1.0
        # bias = implied_upside - realized; mean(10%-10%, 20%-15%, 15%-20%) = 0
        # but we'll check magnitudes
        assert abs(r["methods"]["dcf"]["bias"]) < 0.10

    def test_wrong_direction_zero_hit_rate(self):
        """DCF says price should drop but stock rises → 0% hit rate."""
        recs = [
            _rec("S1", 100.0, 0.15, {"dcf": 90.0}),   # predicted -10%, realized +15%
            _rec("S2", 100.0, 0.20, {"dcf": 80.0}),   # predicted -20%, realized +20%
            _rec("S3", 100.0, 0.10, {"dcf": 85.0}),   # predicted -15%, realized +10%
        ]
        r = compute_per_method_directional_accuracy(recs, horizon=90)
        assert r["methods"]["dcf"]["hit_rate"] == 0.0
        # Bias is negative (method under-predicts)
        assert r["methods"]["dcf"]["bias"] < -0.10

    def test_multiple_methods_scored_independently(self):
        recs = [
            _rec("S1", 100.0, 0.10, {"dcf": 105.0, "forward_pe": 95.0, "peer": 110.0}),
            _rec("S2", 100.0, 0.20, {"dcf": 115.0, "forward_pe": 90.0, "peer": 118.0}),
            _rec("S3", 100.0, 0.05, {"dcf": 108.0, "forward_pe": 98.0, "peer": 106.0}),
        ]
        r = compute_per_method_directional_accuracy(recs, horizon=90)
        # dcf always predicts up — all 3 realized also up → 100%
        assert r["methods"]["dcf"]["hit_rate"] == 1.0
        # forward_pe always predicts down — 0/3 realized down → 0%
        assert r["methods"]["forward_pe"]["hit_rate"] == 0.0
        # peer always up — 3/3 realized up → 100%
        assert r["methods"]["peer"]["hit_rate"] == 1.0
        # consensus not populated — skipped
        assert r["methods"]["consensus"]["skipped"] is True

    def test_skip_records_without_forward_return(self):
        recs = [
            _rec("S1", 100.0, 0.10, {"dcf": 110.0}),
            {"symbol": "S2", "entry_price": 100.0, "method_prices_base": {"dcf": 120.0}, "returns": {}},
            {"symbol": "S3", "entry_price": 100.0, "method_prices_base": {"dcf": 130.0}, "returns": {30: 0.05}},
        ]
        r = compute_per_method_directional_accuracy(recs, horizon=90)
        # Only S1 has the 90-day return → 1 sample
        assert r["methods"]["dcf"]["sample_size"] == 1
        # n<3 → skipped per the scorer's sample-guard
        assert r["methods"]["dcf"]["skipped"] is True

    def test_bias_sign_interpretation(self):
        """Positive bias = method over-predicts; negative = under-predicts."""
        recs_over = [
            _rec("S1", 100.0, 0.05, {"dcf": 120.0}),   # predicted 20%, realized 5% → bias +15%
            _rec("S2", 100.0, 0.00, {"dcf": 115.0}),   # predicted 15%, realized 0% → bias +15%
            _rec("S3", 100.0, 0.10, {"dcf": 125.0}),   # predicted 25%, realized 10% → bias +15%
        ]
        r = compute_per_method_directional_accuracy(recs_over, horizon=90)
        assert r["methods"]["dcf"]["bias"] > 0.10  # method systematically over-predicts

        recs_under = [
            _rec("S1", 100.0, 0.20, {"dcf": 105.0}),   # predicted 5%, realized 20% → bias -15%
            _rec("S2", 100.0, 0.15, {"dcf": 101.0}),
            _rec("S3", 100.0, 0.25, {"dcf": 108.0}),
        ]
        r = compute_per_method_directional_accuracy(recs_under, horizon=90)
        assert r["methods"]["dcf"]["bias"] < -0.10
