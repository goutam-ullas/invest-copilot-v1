from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.unit
SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "qualify_v17_g2_ibkr_contracts.py"
)
SPEC = importlib.util.spec_from_file_location("qualify_v17_g2_ibkr_contracts", SCRIPT)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)

    def qualifyContracts(self, _contract):
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def _resolved(isin: str, con_id: int = 807651120):
    return SimpleNamespace(
        verifiedIsin=isin,
        conId=con_id,
        symbol="FUND",
        localSymbol="FUND EUR",
        secType="FUND",
        exchange="ALLFUNDS",
        primaryExchange="",
        currency="EUR",
        executionEvidenceDetails=SimpleNamespace(
            longName="Fulcrum Diversified Absolute Return Fund",
            fundFamily="Fulcrum",
            fundType="Open-End Fund",
            validExchanges="ALLFUNDS",
            orderTypes="LMT,MKT",
            minSize=1.0,
        ),
    )


def test_candidate_requires_exact_verified_isin_before_resolution():
    requested = "LU1561565588"
    responses = [
        [_resolved("LU0000000000")],
        [],
        [_resolved(requested)],
        [_resolved(requested)],
        [],
    ]
    result = runner._candidate(FakeClient(responses), "role", "candidate", requested)

    assert result["status"] == "CONTRACT_RESOLVED_ELIGIBILITY_NOT_VERIFIED"
    assert len(result["matches"]) == 1
    assert result["matches"][0]["verified_isin"] == requested
    assert result["matches"][0]["con_id"] == 807651120
    assert result["matches"][0]["minimum_size"] == 1.0
    assert result["matches"][0]["order_types"] == "LMT,MKT"
    assert len(result["attempts"]) == len(runner.ROUTES)


def test_candidate_errors_and_empty_routes_do_not_imply_eligibility():
    responses = [RuntimeError("synthetic unavailable"), [], [], [], []]
    result = runner._candidate(
        FakeClient(responses), "role", "candidate", "LU2164659117"
    )

    assert result["status"] == "NOT_RESOLVED_UNDER_TESTED_IBKR_ROUTES"
    assert result["matches"] == []
    assert result["attempts"][0] == {
        "route": "FUND:SMART:EUR",
        "status": "ERROR",
        "detail": "synthetic unavailable",
    }
