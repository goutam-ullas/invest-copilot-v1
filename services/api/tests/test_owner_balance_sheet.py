from copy import deepcopy

import pytest

from app.fund_policy.owner_balance_sheet import (
    qualitative_exposure_map,
    validate_owner_balance_sheet,
)


def _payload():
    return {
        "schema_version": 1,
        "owner_profile_id": "owner_one",
        "as_of": "2026-08-24",
        "reporting_currency": "EUR",
        "status": "confirmed_material_exposures",
        "exposures": [{
            "exposure_id": "home_nl",
            "category": "real_estate",
            "country_code": "NL",
            "currency": "EUR",
            "gross_value": 500000.0,
            "linked_debt": 200000.0,
            "debt_rate_type": "fixed",
            "use": "owner_occupied",
            "net_income_annual": 0.0,
            "liquidity": "illiquid",
            "notes": "",
        }],
        "controls": {
            "external_assets_are_not_fund_holdings": True,
            "precise_monthly_returns_fabricated": False,
            "allocation_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def test_real_estate_maps_to_qualitative_drivers_without_becoming_a_holding():
    result = qualitative_exposure_map(_payload())
    assert result["exposures"][0]["linked_debt_ratio"] == pytest.approx(0.4)
    assert "inflation" in result["exposures"][0]["economic_drivers"]
    assert "no trade" in result["boundary"]


def test_not_supplied_is_distinct_from_confirmed_none():
    payload = _payload()
    payload["status"] = "not_supplied"
    payload["exposures"] = []
    assert validate_owner_balance_sheet(payload) == ()
    assert qualitative_exposure_map(payload)["status"] == "not_supplied"


def test_invalid_or_authorizing_overlay_fails_closed():
    payload = deepcopy(_payload())
    payload["controls"]["trades_authorized"] = True
    assert "controls_invalid" in validate_owner_balance_sheet(payload)
