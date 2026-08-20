from __future__ import annotations

import json
import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy.reconciliation_governance import (
    _require_role_binding,
    validate_managed_futures_refresh_proposal,
    validate_reconciliation_protocol_proposal,
)
from app.fund_policy.market_data_rebind import (
    validate_market_data_rebind_authorization,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
OWNER_ID = "pilot_project_owner_personal_fund"
MANAGED_PROPOSAL = (
    REPO_ROOT / "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-proposal-2026-08-05.json"
)
REBIND_AUTHORIZATION = REPO_ROOT / (
    "docs/fund/"
    "v22-layer1-rank3-market-data-recovery-rebind-owner-authorization-v1-2026-08-20.json"
)
PROTOCOL_PROPOSAL = (
    REPO_ROOT / "docs/fund/stage2-reconciliation-forward-validation-proposal-2026-08-05.json"
)


def _rebind_authorization():
    return validate_market_data_rebind_authorization(
        REBIND_AUTHORIZATION, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
    )


def test_current_governance_proposals_are_hash_bound_and_nonoperative():
    managed = validate_managed_futures_refresh_proposal(
        MANAGED_PROPOSAL, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
        market_data_rebind_authorization=_rebind_authorization(),
    )
    protocol = validate_reconciliation_protocol_proposal(
        PROTOCOL_PROPOSAL, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
    )
    assert all(item["deployable_weight"] == 0 for item in managed["candidate_disposition"])
    assert len(managed["current_evidence"]) == 12
    assert protocol["temporal_state_model"]["methodology_development_window"][
        "minimum_common_return_intervals"
    ] == 252
    assert protocol["quantitative_gate_status"]["thresholds_defined"] is False
    assert protocol["controls"]["threshold_protocol_accepted"] is False


def test_managed_refresh_rejects_weight_or_evidence_tampering(tmp_path):
    payload = json.loads(MANAGED_PROPOSAL.read_text())
    payload["candidate_disposition"][0]["deployable_weight"] = 0.01
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="zero-weight"):
        validate_managed_futures_refresh_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )
    payload = json.loads(MANAGED_PROPOSAL.read_text())
    payload["current_evidence"][0]["sha256"] = "0" * 64
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="hash mismatch"):
        validate_managed_futures_refresh_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )
    payload = json.loads(MANAGED_PROPOSAL.read_text())
    payload["current_evidence"].pop()
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="complete and unique"):
        validate_managed_futures_refresh_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )
    payload = json.loads(MANAGED_PROPOSAL.read_text())
    payload["candidate_disposition"][0]["instrument_id"] = "fake-managed-futures"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="exactly and uniquely"):
        validate_managed_futures_refresh_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )
    payload = json.loads(MANAGED_PROPOSAL.read_text())
    listing = next(
        item for item in payload["current_evidence"] if item["role"] == "listing_proposal"
    )
    listing["reference"] = "package.json"
    listing["sha256"] = hashlib.sha256((REPO_ROOT / "package.json").read_bytes()).hexdigest()
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="owner mismatch|artifact mismatch"):
        validate_managed_futures_refresh_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )
    payload = json.loads(MANAGED_PROPOSAL.read_text())
    payload["proposed_decision"] = "admit_and_deploy"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="controls are unsafe"):
        validate_managed_futures_refresh_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )


def test_protocol_rejects_retrospective_pass_or_weaker_windows(tmp_path):
    base = json.loads(PROTOCOL_PROPOSAL.read_text())
    mutations = (
        (("controls", "historical_calibration_classified_as_pass"), True, "controls"),
        (("temporal_state_model", "methodology_development_window", "minimum_common_return_intervals"), 20, "windows"),
        (("temporal_state_model", "validation_window", "reuses_methodology_development_observations"), True, "windows"),
        (("temporal_state_model", "methodology_development_window", "closing_boundary_rule"), "unbounded", "windows"),
        (("quantitative_gate_status", "thresholds_defined"), True, "quantitative"),
        (("return_measurement_definition", "residual_bps"), "signed_difference", "measurement"),
        (("deterministic_identity_and_event_workstream", "required_event_fields"), [], "event"),
        (("cash_mechanical_workstream", "required_bridge"), [], "cash"),
        (("fx_alignment_workstream", "required_specification"), [], "FX"),
        (("execution_evidence_collection_design", "historical_bid_ask_bar_closes_eligible"), True, "execution"),
        (("execution_evidence_collection_design", "order_book_depth_required_for_planned_tranche"), False, "execution"),
        (("execution_evidence_collection_design", "maximum_bid_ask_timestamp_skew_seconds"), float("nan"), "execution"),
        (("execution_evidence_collection_design", "month_end_or_index_rebalance_sessions_reported_separately"), False, "execution"),
    )
    for keys, value, message in mutations:
        payload = deepcopy(base)
        target = payload
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = value
        path = tmp_path / f"{keys[-1]}.json"
        path.write_text(json.dumps(payload))
        with pytest.raises(ValueError, match=message):
            validate_reconciliation_protocol_proposal(
                path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
            )


def test_protocol_requires_every_methodology_output(tmp_path):
    payload = json.loads(PROTOCOL_PROPOSAL.read_text())
    payload["required_methodology_outputs_before_threshold_proposal"].pop()
    path = tmp_path / "missing-output.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="output requirements"):
        validate_reconciliation_protocol_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )


def test_protocol_rejects_contradictory_authority_and_calibration_permissions(tmp_path):
    base = json.loads(PROTOCOL_PROPOSAL.read_text())
    payload = deepcopy(base)
    payload["purpose"] = "authorize_thresholds_and_admission"
    path = tmp_path / "authority.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="authority"):
        validate_reconciliation_protocol_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )
    payload = deepcopy(base)
    payload["calibration_lock"]["permitted_uses"].append("threshold_pass")
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="calibration lock"):
        validate_reconciliation_protocol_proposal(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )


def test_cross_role_binding_rejects_structurally_valid_substitution():
    proposal_item = {
        "reference": "services/api/config/fund_execution/owner.json",
        "sha256": "a" * 64,
    }
    embedded = [{
        "role": "execution_registry",
        "reference": "services/api/config/fund_execution/alternate-owner.json",
        "sha256": "b" * 64,
    }]
    with pytest.raises(ValueError, match="cross-role"):
        _require_role_binding(embedded, "execution_registry", proposal_item)
