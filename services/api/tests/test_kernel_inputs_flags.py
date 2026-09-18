"""Register 73: the kernel inputs the filings can check, each behind its own flag."""
from __future__ import annotations

import pytest

from app.engines import forward_model as FM


def test_filing_checked_kernel_inputs_default_on_with_explicit_opt_out(monkeypatch):
    monkeypatch.delenv("DCF_CASH_TAX_RATE", raising=False)
    monkeypatch.delenv("DCF_FILED_DILUTION", raising=False)
    assert FM._own_flag("DCF_CASH_TAX_RATE", default=True) is True
    assert FM._own_flag("DCF_FILED_DILUTION", default=True) is True
    monkeypatch.setenv("DCF_CASH_TAX_RATE", "0")
    monkeypatch.setenv("DCF_FILED_DILUTION", "false")
    assert FM._own_flag("DCF_CASH_TAX_RATE", default=True) is False
    assert FM._own_flag("DCF_FILED_DILUTION", default=True) is False


def test_cash_tax_rate_is_the_median_of_the_last_three_paid_years_with_loss_years_skipped():
    paid = [("2025-12-31", 350.0), ("2024-12-31", 400.0), ("2023-12-31", 300.0), ("2022-12-31", 900.0)]
    ebt = [("2025-12-31", 7000.0), ("2024-12-31", 6000.0), ("2023-12-31", 5000.0), ("2022-12-31", 1000.0)]
    assert FM._cash_tax_rate(paid, ebt) == pytest.approx(0.06)                    # 5.0%, 6.0%, 6.7% -> 6.0%; 2022 outside the window
    assert FM._cash_tax_rate(paid, [("2025-12-31", -100.0), ("2024-12-31", 6000.0)]) is None   # one usable year is not a rate
    assert FM._cash_tax_rate([("2025-12-31", 5000.0), ("2024-12-31", 5000.0)], ebt) == pytest.approx(0.45)   # bounded


def test_filed_share_drift_skips_a_split_step():
    ser = [("2026-01-25", 24.5e9), ("2025-01-26", 24.8e9), ("2024-01-28", 24.9e9), ("2023-01-29", 2.5e9)]   # NVDA: the 2024 10:1 never restated
    d = FM._filed_share_drift(ser)
    assert d == pytest.approx(0.5 * ((24.5 / 24.8 - 1) + (24.8 / 24.9 - 1)), abs=1e-6)
    assert FM._filed_share_drift([("2025-12-31", 10.0)]) is None


def test_the_margin_ceiling_follows_the_filers_best_year_only_under_the_flag(monkeypatch):
    hist = {"ebitda_margin_max": 0.68}
    monkeypatch.setattr(FM, "DCF_MARGIN_CEILING_FROM_HISTORY_ENABLED", False)
    assert FM._margin_ceiling(hist) == 0.60
    monkeypatch.setattr(FM, "DCF_MARGIN_CEILING_FROM_HISTORY_ENABLED", True)
    assert FM._margin_ceiling(hist) == pytest.approx(0.73)
    assert FM._margin_ceiling({"ebitda_margin_max": 0.40}) == 0.60                  # never below the old rule
    assert FM._margin_ceiling({"ebitda_margin_max": 0.95}) == 0.85                  # never above 85%
    assert FM._margin_ceiling({}) == 0.60


def test_a_projection_above_sixty_percent_is_no_longer_pinned(monkeypatch):
    from tests.test_driver_values import HIST
    hist = dict(HIST, ebitda_margin_max=0.70)
    monkeypatch.setattr(FM, "DCF_MARGIN_CEILING_FROM_HISTORY_ENABLED", False)
    pinned = FM._project_scenario(hist, "base", None, wacc=0.09, margin_path=[0.72] * 10)
    monkeypatch.setattr(FM, "DCF_MARGIN_CEILING_FROM_HISTORY_ENABLED", True)
    free = FM._project_scenario(hist, "base", None, wacc=0.09, margin_path=[0.72] * 10)
    assert pinned["margin_ceiling"] == 0.60 and free["margin_ceiling"] == pytest.approx(0.75)
    assert free["implied_price"] > pinned["implied_price"]
