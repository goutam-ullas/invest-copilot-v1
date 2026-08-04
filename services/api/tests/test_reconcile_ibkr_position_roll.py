from scripts.reconcile_ibkr_position_roll import _annual_positions, _roll_metrics


def test_position_roll_combines_start_activity_and_end():
    result = _roll_metrics({"a": 10}, {"a": -3, "b": 4}, {"a": 7, "b": 4})

    assert result["mismatch_count"] == 0
    assert result["max_abs_quantity_residual"] == 0


def test_annual_positions_exclude_forex_activity():
    data = b"""Open Positions,Header,Asset Category,Symbol,Quantity\nOpen Positions,Data,Stocks,A,10\nOpen Positions,Data,Forex,EUR,100\n"""

    assert _annual_positions(data) == {"A": 10.0}
