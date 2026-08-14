from __future__ import annotations

import pytest

from app.fund_policy.extended_outcome_panel import (
    assemble_extended_rows,
    bond_proxy_returns,
    market_proxy_returns,
    validate_constructed_rows,
    variant_definitions,
)


def test_variant_grid_is_full_cartesian_product() -> None:
    variants = variant_definitions()
    assert len(variants) == 135
    assert len({item["variant_id"] for item in variants}) == 135


def test_market_proxy_uses_exact_common_date_and_eur_translation() -> None:
    rows = []
    for symbol, levels in {"SPY": (100, 110), "EFA": (100, 100), "EEM": (100, 90), "GLD": (100, 120)}.items():
        rows.extend([
            {"symbol": symbol, "ts": "2007-08-30", "close_tr": levels[0]},
            {"symbol": symbol, "ts": "2007-09-28", "close_tr": levels[1]},
        ])
    fx = [{"date": "2007-08-30", "value": 1}, {"date": "2007-09-28", "value": 1.1}]
    returns, dates = market_proxy_returns(rows, fx)
    assert returns["2007-09"]["SPY"] == pytest.approx(0.0)
    assert returns["2007-09"]["GLD"] == pytest.approx(1.2 / 1.1 - 1)
    assert dates["equity:2007-09"] == "2007-09-28"


def test_bond_formula_uses_decimal_yields_and_duration_grid() -> None:
    rows = []
    for series in (
        "IRS.M.DE.L.L40.CI.0000.EUR.N.Z",
        "IRS.M.IT.L.L40.CI.0000.EUR.N.Z",
        "IRS.M.NL.L.L40.CI.0000.EUR.N.Z",
    ):
        rows.extend([
            {"series_id": series, "observation_date": "2007-08-01", "available_at": "1", "retrieved_at": "1", "revision_id": "1", "value": 4},
            {"series_id": series, "observation_date": "2007-09-01", "available_at": "2", "retrieved_at": "2", "revision_id": "2", "value": 3},
        ])
    returns, _ = bond_proxy_returns(rows)
    assert returns[(7, "DE_NL_IT_equal")]["2007-09"] == pytest.approx(0.04 / 12 + 0.07)
    rows.append(dict(rows[-1]))
    with pytest.raises(ValueError, match="tiebreak"):
        bond_proxy_returns(rows)


def test_final_validation_rejects_changed_exact_cell_and_invalid_return() -> None:
    variant = {"variant_id": "v"}
    accepted = {
        "return_cash": "0.01", "source_date_cash": "2011-06-30",
        "return_broad_commodities": "0.02", "source_date_broad_commodities": "2011-06-30",
        "return_global_equity": "0.03", "source_date_global_equity": "2011-06-30",
        "return_gold": "0.04", "source_date_gold": "2011-06-30",
        "return_inflation_linked_bonds": "0.05", "source_date_inflation_linked_bonds": "2011-06-30",
        "return_nominal_government_bonds": "0.06", "source_date_nominal_government_bonds": "2011-06-30",
    }
    row = {"variant_id": "v", "month": "2011-06", **accepted}
    validate_constructed_rows([row], [variant], {"2011-06": accepted}, expected_months=["2011-06"])
    with pytest.raises(ValueError, match="exact-v2"):
        validate_constructed_rows([{**row, "return_gold": "0.041"}], [variant], {"2011-06": accepted}, expected_months=["2011-06"])
    with pytest.raises(ValueError, match="positive gross"):
        validate_constructed_rows([{**row, "return_gold": "-1"}], [variant], {"2011-06": accepted}, expected_months=["2011-06"])
