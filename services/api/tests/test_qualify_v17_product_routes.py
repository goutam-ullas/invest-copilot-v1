from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.unit
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "qualify_v17_product_routes.py"
SPEC = importlib.util.spec_from_file_location("qualify_v17_product_routes", SCRIPT)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class FakeClient:
    def __init__(self, response):
        self.response = response

    def qualifyContracts(self, _contract):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _resolved(
    product: dict,
    *,
    isin: str | None = None,
    con_id: int | None = None,
    exchange: str | None = None,
    primary_exchange: str | None = None,
    valid_exchanges: str | None = None,
):
    return SimpleNamespace(
        verifiedIsin=isin or product["isin"],
        conId=con_id or product["con_id"],
        symbol="EXACT",
        localSymbol="EXACT EUR",
        secType=product["security_type"],
        exchange=exchange if exchange is not None else product["expected_returned_exchange"],
        primaryExchange=(
            primary_exchange
            if primary_exchange is not None
            else product["expected_primary_exchange"]
        ),
        currency=product["currency"],
        executionEvidenceDetails=SimpleNamespace(
            longName=product["candidate"],
            validExchanges=(
                valid_exchanges
                if valid_exchanges is not None
                else ",".join(product["expected_valid_exchanges"])
            ),
            orderTypes="LMT,MKT,WHATIF",
            marketRuleIds="26",
            timeZoneId="Europe/Paris",
            tradingHours="20260818:0900-1730",
            liquidHours="20260818:0900-1730",
            minTick=0.001,
            minSize=0.01,
            sizeIncrement=0.01,
            suggestedSizeIncrement=1.0,
        ),
    )


def test_exact_identity_is_route_metadata_not_account_eligibility():
    product = runner.PRODUCTS[2]
    result = runner._qualify_product(FakeClient([_resolved(product)]), product)

    assert result["status"] == (
        "EXACT_PRODUCT_ROUTE_METADATA_VERIFIED_ACCOUNT_ELIGIBILITY_UNRESOLVED"
    )
    assert result["matches"][0]["verified_isin"] == product["isin"]
    assert result["matches"][0]["order_types_metadata"] == "LMT,MKT,WHATIF"
    assert result["matches"][0]["minimum_size_metadata"] == 0.01


@pytest.mark.parametrize(
    "kwargs",
    [
        {"exchange": "SBF"},
        {"primary_exchange": ""},
        {"valid_exchanges": "SMART,SBF"},
    ],
    ids=["exchange", "primary", "valid_exchanges"],
)
def test_exact_route_requires_returned_exchange_primary_and_full_valid_set(
    kwargs: dict,
):
    product = runner.PRODUCTS[1]
    result = runner._qualify_product(FakeClient([_resolved(product, **kwargs)]), product)

    assert result["status"] == (
        "EXACT_PRODUCT_METADATA_NOT_UNIQUELY_VERIFIED_ACCOUNT_ELIGIBILITY_UNRESOLVED"
    )


@pytest.mark.parametrize("mutation", ["isin", "con_id", "duplicate"])
def test_identity_mismatch_or_multiplicity_fails_closed(mutation: str):
    product = runner.PRODUCTS[0]
    if mutation == "isin":
        response = [_resolved(product, isin="LU0000000000")]
    elif mutation == "con_id":
        response = [_resolved(product, con_id=product["con_id"] + 1)]
    else:
        response = [_resolved(product), _resolved(product)]

    result = runner._qualify_product(FakeClient(response), product)

    assert result["status"] == (
        "EXACT_PRODUCT_METADATA_NOT_UNIQUELY_VERIFIED_ACCOUNT_ELIGIBILITY_UNRESOLVED"
    )


def test_contract_error_does_not_imply_absence_or_ineligibility():
    product = runner.PRODUCTS[1]
    result = runner._qualify_product(FakeClient(TimeoutError("synthetic")), product)

    assert result["status"] == "CONTRACT_DETAILS_ERROR_ACCOUNT_ELIGIBILITY_UNRESOLVED"
    assert result["matches"] == []
