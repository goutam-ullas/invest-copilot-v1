"""Tests for portfolio_performance.py — especially the return calculation bugs."""
from __future__ import annotations

import pytest
from app.engines.portfolio_performance import (
    _build_nav_series,
    _return_series,
    _compute_metrics,
)


# ---------------------------------------------------------------------------
# _build_nav_series tests
# ---------------------------------------------------------------------------

class TestBuildNavSeries:
    """Reproduce and verify fix for the zero-price forward-fill bug."""

    def test_zero_price_default_produces_no_spike(self):
        """
        BUG REPRO: if a symbol has no price on day 1 and gets a price on day 2,
        the old code used 0.0 as default, creating a 0 → real_price jump.
        After fix, the symbol should be skipped until it has a real price.

        With coverage-threshold NAV start (≥80% by value), AAPL alone
        ($1000 = 80% of $1250 total) is enough to start the NAV series
        from 2025-01-02. LATE joins on 2025-01-06 without a 0→50 spike
        because _build_nav_series skips symbols until their first real price.
        """
        positions = [
            {"symbol": "AAPL", "qty": 10.0},
            {"symbol": "LATE", "qty": 5.0},  # only has price from day 3
        ]
        price_series = {
            "AAPL": {"2025-01-02": 100.0, "2025-01-03": 101.0, "2025-01-06": 102.0},
            "LATE": {"2025-01-06": 50.0},  # no data on day 2 or 3
        }

        dates, nav = _build_nav_series(positions, price_series)
        # NAV starts from 2025-01-02 (AAPL ≥ 80% of value).
        # LATE is skipped on days 1-2 (no price yet), joins on day 3.
        assert len(dates) == 3
        assert nav[0] == round(10 * 100.0, 2)             # day 1: AAPL only
        assert nav[1] == round(10 * 101.0, 2)             # day 2: AAPL only
        assert nav[2] == round(10 * 102.0 + 5 * 50.0, 2)  # day 3: both

    def test_symbol_with_sparse_data_no_zero_jump(self):
        """
        If LATE joins the NAV start but has gaps, it should be skipped on
        days where it hasn't had its first price yet (forward-fill from None).
        """
        positions = [
            {"symbol": "AAPL", "qty": 10.0},
            {"symbol": "SPARSE", "qty": 5.0},
        ]
        # Both have data starting on 01-02, but SPARSE has a gap on 01-03
        price_series = {
            "AAPL": {
                "2025-01-02": 100.0,
                "2025-01-03": 101.0,
                "2025-01-06": 102.0,
            },
            "SPARSE": {
                "2025-01-02": 40.0,
                "2025-01-06": 42.0,
            },
        }
        dates, nav = _build_nav_series(positions, price_series)

        # Day 1 (01-02): AAPL=100, SPARSE=40 → NAV = 10*100 + 5*40 = 1200
        # Day 2 (01-03): AAPL=101, SPARSE forward-fill=40 → NAV = 10*101 + 5*40 = 1210
        # Day 3 (01-06): AAPL=102, SPARSE=42 → NAV = 10*102 + 5*42 = 1230
        assert len(dates) == 3
        assert nav[0] == 1200.0
        assert nav[1] == 1210.0
        assert nav[2] == 1230.0

    def test_no_price_data_returns_empty(self):
        positions = [{"symbol": "UNKNOWN", "qty": 10.0}]
        price_series = {"UNKNOWN": {}}
        dates, nav = _build_nav_series(positions, price_series)
        assert dates == []
        assert nav == []

    def test_empty_positions(self):
        dates, nav = _build_nav_series([], {"AAPL": {"2025-01-02": 100.0}})
        assert dates == []
        assert nav == []

    def test_single_symbol_normal_case(self):
        positions = [{"symbol": "AAPL", "qty": 10.0}]
        price_series = {
            "AAPL": {
                "2025-01-02": 100.0,
                "2025-01-03": 105.0,
                "2025-01-06": 103.0,
            },
        }
        dates, nav = _build_nav_series(positions, price_series)
        assert len(dates) == 3
        assert nav == [1000.0, 1050.0, 1030.0]


# ---------------------------------------------------------------------------
# _return_series tests
# ---------------------------------------------------------------------------

class TestReturnSeries:

    def test_normal_returns(self):
        nav = [1000.0, 1050.0, 1100.0]
        rets = _return_series(nav)
        assert len(rets) == 3
        assert rets[0] == 0.0
        assert abs(rets[1] - 0.05) < 1e-6
        assert abs(rets[2] - 0.10) < 1e-6

    def test_zero_base_returns_zeros(self):
        nav = [0.0, 100.0, 200.0]
        rets = _return_series(nav)
        assert all(r == 0.0 for r in rets)


# ---------------------------------------------------------------------------
# _compute_metrics tests
# ---------------------------------------------------------------------------

class TestComputeMetrics:
    """Tests for the annualized return sanity guards and beta/alpha fixes."""

    def test_annualized_return_none_for_short_period(self):
        """
        BUG REPRO: With only 2 days, ann_factor = 365/2 = 182.5.
        A 2% total return becomes (1.02)^182.5 - 1 ≈ 3500%.
        After fix, annualized_return should be None for < 30 days.
        """
        # Simulate 5 days of data with ~2% total return
        nav = [1000.0, 1005.0, 1010.0, 1015.0, 1020.0]
        ret = _return_series(nav)
        bench = [0.0, 0.002, 0.004, 0.006, 0.008]

        metrics = _compute_metrics(nav, ret, bench, n_days=5)

        assert metrics["total_return"] is not None
        assert abs(metrics["total_return"] - 0.02) < 0.001
        # Key assertion: annualized_return must be None for short periods
        assert metrics["annualized_return"] is None

    def test_annualized_return_sane_for_long_period(self):
        """With 100 days of data and reasonable returns, annualized should work."""
        # Build a 100-day series with ~10% total return
        n = 100
        daily_growth = 1.001  # ~0.1% per day → ~10% over 100 days
        nav = [round(1000.0 * daily_growth**i, 2) for i in range(n)]
        ret = _return_series(nav)
        bench = [round(0.0005 * i, 6) for i in range(n)]

        metrics = _compute_metrics(nav, ret, bench, n_days=n)

        assert metrics["total_return"] is not None
        assert metrics["annualized_return"] is not None
        # Annualized should be reasonable — not thousands of percent
        assert abs(metrics["annualized_return"]) < 2.0  # less than 200%

    def test_annualized_return_capped_at_500pct(self):
        """If total_return over 30+ days yields extreme annualized, cap at 500%."""
        # Extreme case: 100% gain in 30 days
        nav = [1000.0] + [1000.0 + i * (1000.0 / 30) for i in range(1, 31)]
        ret = _return_series(nav)
        bench = [0.0] * 31

        metrics = _compute_metrics(nav, ret, bench, n_days=31)

        # total_return ≈ 1.0 (100%)
        assert metrics["total_return"] is not None
        assert metrics["total_return"] > 0.9
        # annualized of 100% in 31 days → (2.0)^(365/31) - 1 ≈ huge
        # Should be capped at 5.0 (500%)
        assert metrics["annualized_return"] == 5.0

    def test_beta_alpha_with_different_lengths(self):
        """
        BUG REPRO: benchmark and portfolio have different length daily returns.
        Old code required exact match, new code trims to min length.
        """
        n = 50
        nav = [round(1000.0 * (1.001 ** i), 2) for i in range(n)]
        ret = _return_series(nav)
        # Benchmark has 3 extra days of data
        bench_ret = [round(0.0003 * i, 6) for i in range(n + 3)]

        metrics = _compute_metrics(nav, ret, bench_ret, n_days=n)

        # Beta should now be computed (not None) since we trim to min length
        assert metrics["beta"] is not None

    def test_beta_alpha_still_none_for_insufficient_data(self):
        """With fewer than 20 overlapping days, beta/alpha should remain None."""
        nav = [1000.0 + i * 10 for i in range(10)]
        ret = _return_series(nav)
        bench = [0.001 * i for i in range(10)]

        metrics = _compute_metrics(nav, ret, bench, n_days=10)
        assert metrics["beta"] is None
        assert metrics["alpha"] is None

    def test_all_metrics_none_for_single_day(self):
        """Edge case: single data point should return all None metrics."""
        nav = [1000.0]
        ret = [0.0]
        bench = [0.0]
        metrics = _compute_metrics(nav, ret, bench, n_days=1)
        assert metrics["total_return"] is None

    def test_metrics_with_empty_bench(self):
        """No benchmark data should still compute portfolio metrics."""
        n = 50
        nav = [round(1000.0 * (1.001 ** i), 2) for i in range(n)]
        ret = _return_series(nav)

        metrics = _compute_metrics(nav, ret, bench_series=[], n_days=n)

        assert metrics["total_return"] is not None
        assert metrics["annualized_return"] is not None
        assert metrics["beta"] is None  # no bench → no beta
        assert metrics["alpha"] is None
