from scripts.check_ibkr_external_marks import compare_mark


def test_external_mark_is_converted_through_base_currency_rates():
    result = compare_mark(
        broker_mark=100,
        broker_currency="USD",
        external_price=145,
        external_currency="CAD",
        rates_to_eur={"USD": 0.85, "CAD": 0.59},
    )

    assert result["within_tolerance"] is True
    assert abs(result["external_price_in_broker_currency"] - 100.6470588) < 1e-6


def test_external_mark_outside_tolerance_is_rejected():
    result = compare_mark(100, "EUR", 110, "EUR", {"EUR": 1.0})

    assert result["within_tolerance"] is False
