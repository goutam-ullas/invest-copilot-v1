"""The starting-portfolio audit is explicit about concentration and evidence gaps."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scripts.audit_starting_portfolio import build_evidence_gaps, concentration_metrics

pytestmark = pytest.mark.unit


def test_concentration_metrics_use_absolute_marked_exposure():
    result = concentration_metrics([
        {"symbol": "AAA", "marked_value": 60.0},
        {"symbol": "BBB", "marked_value": 30.0},
        {"symbol": "CCC", "marked_value": -10.0},
    ])

    assert result["gross_marked_value"] == 100.0
    assert result["top_5_weight"] == 1.0
    assert result["top_10_weight"] == 1.0
    assert result["effective_names"] == pytest.approx(2.17, abs=0.01)


def test_evidence_gaps_do_not_infer_cash_or_fixed_income_are_zero():
    gaps = build_evidence_gaps(
        positions=[
            {"symbol": "AAA", "avg_cost": 10.0, "purchase_date": None, "stored_mark": False},
        ],
        price_marks={},
        tables={
            "broker_connections": True,
            "portfolio_lots": True,
            "realized_gains": True,
        },
        lots_count=1,
        realized_gains_count=1,
        transaction_tables=["portfolio_transactions"],
        sector_coverage={"available": True, "missing_value": 0},
        now=datetime(2026, 8, 3, tzinfo=timezone.utc),
    )

    assert "cash_bonds_liabilities_and_tax_reserves_not_observable_from_position_snapshot" in gaps
    assert "market_price_missing_for_one_or_more_positions" in gaps
