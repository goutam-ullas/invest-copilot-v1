import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_PATH = (
    REPO_ROOT / "docs" / "fund" / "strategic-policy-long-history-source-contract-v1-2026-08-09.json"
)


def _artifact() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_all_contract_bindings_match_exact_bytes() -> None:
    artifact = _artifact()
    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert _sha256(path) == binding["sha256"]


def test_exact_six_sleeves_have_one_primary_and_at_most_one_challenger() -> None:
    sleeves = _artifact()["sleeves"]
    ids = [sleeve["sleeve_id"] for sleeve in sleeves]
    assert ids == [
        "cash_EUR_overnight",
        "global_equity",
        "nominal_EUR_government_bonds",
        "EUR_inflation_linked_bonds",
        "physical_gold",
        "broad_commodities",
    ]
    assert len(ids) == len(set(ids)) == 6
    assert all(sleeve["primary_chain"]["identity"] for sleeve in sleeves)
    assert all(sleeve["challenger"] is None or isinstance(sleeve["challenger"], dict) for sleeve in sleeves)


def test_every_primary_is_values_closed_and_required_metadata_is_semantically_frozen() -> None:
    artifact = _artifact()
    required = artifact["required_metadata_fields"]
    assert len(required) == len(set(required)) == 22
    assert artifact["admissibility_states"] == [
        "UNRESOLVED_METADATA",
        "METADATA_COMPLETE_VALUES_CLOSED",
        "VALUES_SEALED_TRANSFERABILITY_PENDING",
        "TRANSFERABILITY_ACCEPTED_RESEARCH_ONLY",
        "REJECTED",
        "QUARANTINED_CHALLENGER",
    ]
    assert all(
        sleeve["primary_chain"]["admissibility_state"] == "UNRESOLVED_METADATA"
        for sleeve in artifact["sleeves"]
    )
    assert artifact["research_boundary"]["economic_values_transcribed_used_or_compared"] is False


def test_strategic_robustness_is_not_calendar_or_active_PIT_authority() -> None:
    role = _artifact()["strategic_history_role"]
    assert role["required_for_current_122_month_exact_product_execution"] is False
    assert role["required_for_current_strategic_calendar_feasibility"] is False
    assert role["calendar_extension_itself_proves_independent_regimes"] is False
    assert role["active_PIT_feature_or_timing_role"] is False


def test_transferability_rules_are_frozen_before_values_and_fail_without_replacement() -> None:
    protocol = _artifact()["splice_and_transferability_protocol"]
    assert protocol["status"] == "design_frozen_values_closed"
    assert protocol["minimum_overlap_months"] == 60
    assert protocol["confirmation_partition"].startswith("first_36")
    assert protocol["post_outcome_proxy_substitution"] is False
    assert protocol["challenger_replaces_failed_primary"] is False
    assert set(protocol["economic_equivalence_bounds"]) == {
        "cash_EUR_overnight",
        "global_equity",
        "nominal_EUR_government_bonds",
        "EUR_inflation_linked_bonds",
        "physical_gold",
        "broad_commodities",
    }
    assert protocol["failure"].startswith("reject_affected_proxy_chain")


def test_RFI_and_all_downstream_authority_stay_closed() -> None:
    artifact = _artifact()
    RFI = artifact["provider_neutral_residual_RFI"]
    assert RFI["drafting_permitted"] is True
    assert RFI["provider_contact_permitted"] is False
    assert RFI["sample_trial_or_value_request_permitted"] is False
    assert RFI["purchase_or_subscription_permitted"] is False
    assert artifact["authority"]["public_metadata_reconciliation"] is True
    assert all(
        value is False
        for key, value in artifact["authority"].items()
        if key != "public_metadata_reconciliation"
    )
