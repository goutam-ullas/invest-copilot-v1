from decimal import Decimal

from scripts.calculate_stage1_deployable_capital import calculate_deployable_capital


def test_deployable_capital_subtracts_each_governed_reserve_once():
    result = calculate_deployable_capital(
        Decimal("100000"), Decimal("3000"), Decimal("1000"), Decimal("500")
    )

    assert result == Decimal("95500.00")
