from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.fund_policy.measurement_config import REQUIRED_SLEEVES


REGISTRY = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "fund"
    / "stage2-instrument-due-diligence-register-2026-08-04.json"
)
REPO_ROOT = Path(__file__).resolve().parents[3]


def test_registry_is_complete_but_admits_no_instrument_or_allocation():
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))

    assert payload["owner_profile_id"] == "pilot_project_owner_personal_fund"
    assert {item["sleeve"] for item in payload["candidates"]} == REQUIRED_SLEEVES
    assert len(payload["candidates"]) == len(REQUIRED_SLEEVES)
    assert payload["instruments"] == []
    assert payload["admission_rule"]["candidate_is_not_benchmark"] is True
    assert payload["admission_rule"]["candidate_is_not_allocation"] is True
    assert payload["controls"]["orders_created"] is False
    assert payload["controls"]["capital_deployment_authorized"] is False


def test_unresolved_sleeves_are_explicit_and_every_candidate_has_blockers():
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    unresolved = {
        item["sleeve"]
        for item in payload["candidates"]
        if item["decision_status"] == "unresolved"
    }

    assert unresolved == {"nominal_government_bonds", "managed_futures"}
    assert all(item["open_blockers"] for item in payload["candidates"])


def test_registry_and_measurement_contract_bind_exact_owner_acceptance_bytes():
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    measurement = json.loads(
        (
            REPO_ROOT
            / "services"
            / "api"
            / "config"
            / "fund_measurement"
            / "pilot_project_owner_personal_fund.json"
        ).read_text(encoding="utf-8")
    )
    acceptance = REPO_ROOT / measurement["measurement_architecture"]["owner_acceptance_reference"]
    digest = hashlib.sha256(acceptance.read_bytes()).hexdigest()
    audit = REPO_ROOT / measurement["measurement_architecture"]["existing_market_data_audit_reference"]
    audit_digest = hashlib.sha256(audit.read_bytes()).hexdigest()
    issuer_history = REPO_ROOT / measurement["measurement_architecture"]["official_issuer_history_reference"]
    issuer_history_digest = hashlib.sha256(issuer_history.read_bytes()).hexdigest()
    acceptance_payload = json.loads(acceptance.read_text(encoding="utf-8"))

    assert digest == measurement["measurement_architecture"]["owner_acceptance_sha256"]
    assert digest == registry["owner_acceptance_sha256"]
    assert audit_digest == measurement["measurement_architecture"]["existing_market_data_audit_sha256"]
    assert audit_digest == registry["existing_market_data_audit_sha256"]
    assert audit_digest == acceptance_payload["evidence"]["existing_market_data_audit_sha256"]
    assert issuer_history_digest == measurement["measurement_architecture"]["official_issuer_history_sha256"]
    assert issuer_history_digest == registry["official_issuer_history_sha256"]
    assert acceptance_payload["controls"]["subscription_purchase_approved"] is False
