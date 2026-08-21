import pytest

from app.fund_policy.program4_lead_analyst_derived_view import derive_shadow_view


def _row(symbol, spot, low, base, high, bear, base_probability, bull):
    return {
        "id": 1, "symbol": symbol, "view": "NEUTRAL",
        "price_snapshot": {"price": spot},
        "target_range": {
            "target_low": low, "target_base": base, "target_high": high,
            "probabilities": {"bear": bear, "base": base_probability, "bull": bull},
        },
    }


def test_msft_shadow_is_positive_and_jpm_remains_neutral():
    msft = derive_shadow_view(_row("MSFT", 418.57, 303.06, 583.25, 768.05, 0.26, 0.44, 0.30))
    jpm = derive_shadow_view(_row("JPM", 306.38, 252, 322, 385, 0.25, 0.46, 0.29))
    assert msft["expected_price"] == pytest.approx(565.8406)
    assert msft["derived_view"] == "POSITIVE"
    assert msft["view_disagreement"] is True
    assert jpm["expected_price"] == pytest.approx(322.77)
    assert jpm["derived_view"] == "NEUTRAL"
    assert jpm["view_disagreement"] is False


def test_shadow_fails_closed_on_bad_probability_or_target_contract():
    with pytest.raises(ValueError, match="probability"):
        derive_shadow_view(_row("X", 100, 80, 100, 120, 0.2, 0.2, 0.2))
    with pytest.raises(ValueError, match="order"):
        derive_shadow_view(_row("X", 100, 110, 100, 120, 0.2, 0.5, 0.3))
