from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import v22_selected_research_artifacts as selected


pytestmark = pytest.mark.unit


def _payload():
    with selected.DEFAULT_RECEIPT_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_tmp(tmp_path, payload):
    path = tmp_path / "selected-research-artifacts.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_selected_research_artifacts_receipt_is_valid_for_ranks_2_to_4():
    payload = _payload()
    summary = selected.summarize_selected_research_artifacts()

    assert selected.validate_selected_research_artifacts() == []
    assert summary["installed_artifact_count"] == 3
    assert summary["covered_queue_ranks"] == [2, 3, 4]
    assert summary["rank_1_excluded_by_owner_direction"] is True
    assert summary["capital_authority_present"] is False
    assert payload["authority"] == selected.AUTHORITY
    assert payload["scope"]["excluded_rank_1_handled_elsewhere"] is True


def test_required_selected_artifacts_are_hash_bound():
    payload = _payload()
    by_id = {
        item["candidate_id"]: item for item in payload["selected_artifacts"]
    }

    assert set(by_id) == selected.REQUIRED_ARTIFACTS
    assert by_id["slate-v1-equity-architecture-exact-ucits"][
        "current_decision"
    ] == "PREREGISTERED_FOR_DATA_FITNESS_ONLY_NO_OUTCOME_ACCESS"
    assert by_id["slate-v1-avwc-spyi-qv-fidelity"][
        "current_decision"
    ] == "CONTINUE_FORWARD_AND_FIDELITY_RESEARCH_ONLY"
    assert by_id["slate-v1-bnp-managed-futures-direct-evidence"][
        "current_decision"
    ] == "CONTINUE_DIRECT_EVIDENCE_COLLECTION_ONLY"
    for item in by_id.values():
        assert len(item["sha256"]) == 64
        assert item["capital_authority"] is False


def test_selected_artifacts_reject_widened_authority_and_capital(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["authority"]["allocation"] = True
    payload["selected_artifacts"][0]["capital_authority"] = True
    payload["aggregate_results"]["capital_authority_present"] = True
    path = _write_tmp(tmp_path, payload)

    issues = selected.validate_selected_research_artifacts(path)

    assert "authority must exactly match selected-artifact authority" in issues
    assert "slate-v1-equity-architecture-exact-ucits capital_authority must be false" in issues
    assert "aggregate_results.capital_authority_present must be false" in issues


def test_input_and_artifact_hashes_are_enforced(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["input_references"]["candidate_origination_slate_v1"][
        "sha256"
    ] = "0" * 64
    payload["selected_artifacts"][1]["sha256"] = "1" * 64
    path = _write_tmp(tmp_path, payload)

    issues = selected.validate_selected_research_artifacts(path)

    assert "input reference candidate_origination_slate_v1 sha256 mismatch" in issues
    assert "slate-v1-avwc-spyi-qv-fidelity artifact sha256 mismatch" in issues
