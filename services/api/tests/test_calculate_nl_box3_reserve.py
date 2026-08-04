from decimal import Decimal

from scripts.calculate_nl_box3_reserve import calculate_reserve


def test_box3_reserve_applies_partner_exemption_and_taxable_share():
    result = calculate_reserve(
        Decimal("250000"),
        {
            "fiscal_partner": True,
            "outside_bank_deposits_eur": 0,
            "outside_investments_and_other_assets_eur": 0,
            "deductible_debts_eur": 0,
        },
        {
            "debt_threshold_per_person": 3800,
            "exemption_per_person": 59357,
            "deemed_return_rates": {
                "bank_deposits": 0.0128,
                "investments_and_other_assets": 0.06,
                "deductible_debts": 0.027,
            },
            "tax_rate": 0.36,
        },
    )

    assert result["exemption"] == Decimal("118714")
    assert result["taxable_base"] == Decimal("131286")
    assert result["reserve"] == Decimal("2835.78")
