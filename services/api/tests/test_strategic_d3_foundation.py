from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy.execution_evidence_schedule import load_execution_evidence_schedule


OWNER = "pilot_project_owner_personal_fund"
EXPECTED = {
    "global-equity-spdr-acwi-imi-acc": ("IE00B3YLTY66", 89384965, "SPYI", "IBIS2"),
    "cash-xtrackers-eur-overnight-1c": ("LU0290358497", 46041702, "XEON", "IBIS2"),
    "inflation-bonds-ishares-eur-linked": ("IE00B0M62X26", 37036668, "IBCI", "AEB"),
    "nominal-government-bonds-ishares-core-eur": ("IE00B4WXJJ64", 68490077, "EUNH", "IBIS2"),
    "gold-ishares-physical-gold-etc": ("IE00B4ND3602", 257200855, "EGLN", "LSEETF"),
    "commodities-ishares-diversified-swap-de": ("DE000A0H0728", 49954111, "EXXY", "IBIS"),
}


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def _path() -> Path:
    return _root() / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_d3.json"


def test_d3_roster_freezes_six_exact_eur_primary_listings():
    config = load_execution_evidence_schedule(
        _path(), owner_profile_id=OWNER, repo_root=_root(),
    )
    observed = {
        entry.instrument_id: (
            entry.isin, entry.con_id, entry.symbol, entry.primary_exchange,
        )
        for entry in config.roster
    }
    assert observed == EXPECTED
    assert all(entry.enabled and entry.venue_scope == "PRIMARY" for entry in config.roster)
    assert all(entry.exchange == entry.primary_exchange for entry in config.roster)


@pytest.mark.parametrize("field,value", (
    ("con_id", 1),
    ("isin", "IE0000000000"),
    ("symbol", "OTHER"),
    ("primary_exchange", "SMART"),
))
def test_d3_roster_rejects_identity_or_venue_drift(tmp_path, field, value):
    payload = json.loads(_path().read_text(encoding="utf-8"))
    bad = deepcopy(payload)
    bad["roster"][0][field] = value
    path = tmp_path / "d3.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError):
        load_execution_evidence_schedule(
            path, owner_profile_id=OWNER, repo_root=_root(),
        )


def test_d3_authority_remains_research_only():
    payload = json.loads(_path().read_text(encoding="utf-8"))
    assert payload["controls"] == {
        "dry_run_default": True,
        "private_storage_only": True,
        "account_requests_permitted": False,
        "portfolio_requests_permitted": False,
        "order_requests_permitted": False,
        "execution_requests_permitted": False,
        "candidate_admission_granted": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }
