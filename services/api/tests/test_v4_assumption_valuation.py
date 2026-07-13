import pytest

from app.evals import v4_assumption_valuation as v4


def _packet():
    return {
        "symbol": "nvda",
        "anchor": "2024-01-02",
        "horizon_days": 365,
        "drivers": {
            "revenue_cagr": {"base": 0.24, "bear": 0.12, "bull": 0.34},
            "ebit_margin": {"base": 0.56},
            "wacc": {"base": 0.10},
        },
        "method_weights": {"dcf": 0.5, "comps": 0.3, "sotp": 0.2, "ignored": 99},
        "scenarios": [
            {
                "name": "bear",
                "probability": 0.20,
                "price_by_method": {"dcf": 70.0, "comps": 90.0, "sotp": 80.0},
            },
            {
                "name": "base",
                "probability": 0.50,
                "price_by_method": {"dcf": 110.0, "comps": 120.0, "sotp": 115.0},
            },
            {
                "name": "bull",
                "probability": 0.30,
                "price_by_method": {"dcf": 150.0, "comps": 170.0, "sotp": 160.0},
            },
        ],
        "substrate_vintages": {
            "macro": "macro:2024-01-02:v1",
            "industry": "semiconductors:2024-01-02:v1",
            "value_chain": "ai_accelerators:2024-01-02:v1",
        },
        "evidence_refs": ["filing:2023-10q", "earnings_call:2023-q3"],
    }


def test_validate_assumption_packet_requires_core_contract():
    got = v4.validate_assumption_packet({"symbol": "A"})

    assert got["ok"] is False
    assert "missing_drivers" in got["errors"]
    assert "missing_substrate_vintages" in got["errors"]
    assert "no_supported_method_weights" in got["errors"]


def test_normalize_method_weights_drops_unknown_and_renormalizes():
    got = v4.normalize_method_weights({"dcf": 2, "comps": 1, "unknown": 100, "sotp": 0})

    assert got == pytest.approx({"dcf": 2 / 3, "comps": 1 / 3})


def test_price_assumption_packet_prices_scenario_mixture():
    got = v4.price_assumption_packet(_packet(), spot=100.0, street_target=130.0)

    assert got["ok"] is True
    assert got["symbol"] == "NVDA"
    assert got["method_weights"] == pytest.approx({"dcf": 0.5, "comps": 0.3, "sotp": 0.2})
    assert got["quantiles"]["p10"] == pytest.approx(78.0)
    assert got["quantiles"]["p50"] == pytest.approx(114.0)
    assert got["quantiles"]["p90"] == pytest.approx(158.0)
    assert got["mean_price"] == pytest.approx(120.0)
    assert got["implied_return"] == pytest.approx(0.14)
    assert got["street_implied_return"] == pytest.approx(0.30)


def test_street_implied_return_scales_annual_target_to_short_horizon():
    got = v4.street_implied_return_from_target(100.0, 130.0, 180)

    assert got == pytest.approx(0.30 * 180 / 365)


def test_direct_scenario_prices_do_not_require_method_prices():
    packet = _packet()
    packet["scenarios"] = [
        {"name": "low", "probability": 1, "price": 95},
        {"name": "high", "probability": 1, "price": 125},
    ]

    got = v4.price_assumption_packet(packet, spot=100.0)

    assert got["ok"] is True
    assert got["quantiles"]["p50"] == pytest.approx(95.0)
    assert got["mean_price"] == pytest.approx(110.0)
