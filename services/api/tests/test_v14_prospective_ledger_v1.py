from copy import deepcopy

import pytest

from app.fund_policy.v14_prospective_ledger_v1 import CLAIM_LABELS, validate_entry


def valid_entry():
    return {
        "artifact": "x", "forecast_origin": "2026-08-21", "entry_type": "checkpoint",
        "claim_layers": {
            label: {"status": "x", "permitted_use": [], "prohibited_use": []}
            for label in CLAIM_LABELS
        },
        "horizon_maturities": {"12_month": "2027-08-21", "24_month": "2028-08-21", "36_month": "2029-08-21"},
        "method_dispositions": {}, "bindings": {"x": "a" * 64},
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


def test_valid_entry_passes():
    validate_entry(valid_entry())


def test_missing_claim_layer_fails_closed():
    entry = valid_entry()
    del entry["claim_layers"]["STRESS_ENVELOPE"]
    with pytest.raises(ValueError, match="complete"):
        validate_entry(entry)


def test_portfolio_authority_fails_closed():
    entry = deepcopy(valid_entry())
    entry["authority"]["allocation"] = True
    with pytest.raises(ValueError, match="authority"):
        validate_entry(entry)


def test_nonfuture_maturity_fails_closed():
    entry = valid_entry()
    entry["horizon_maturities"]["12_month"] = "2026-08-21"
    with pytest.raises(ValueError, match="follow"):
        validate_entry(entry)
