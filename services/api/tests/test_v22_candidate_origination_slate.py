from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import v22_candidate_origination_slate as slate


pytestmark = pytest.mark.unit


def _payload():
    with slate.DEFAULT_SLATE_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_tmp(tmp_path, payload):
    path = tmp_path / "candidate-slate.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_candidate_origination_slate_is_valid_research_queue_only():
    payload = _payload()
    summary = slate.summarize_candidate_origination_slate()

    assert slate.validate_candidate_origination_slate() == []
    assert summary["candidate_count"] == 7
    assert summary["selected_for_research_count"] == 4
    assert summary["rejected_or_deferred_count"] == 3
    assert summary["capital_authority_present"] is False
    assert summary["current_decision"] == "RESEARCH_QUEUE_ONLY_NO_CANDIDATE_ADMISSION"
    assert summary["top_candidate"] == "slate-v1-baseline-frontier-decision-kit"
    assert payload["authority"] == slate.SLATE_AUTHORITY
    assert payload["policy"] == slate.SLATE_POLICY


def test_slate_includes_required_process_lanes_and_ranked_scores():
    payload = _payload()
    candidates = payload["candidates"]
    lanes = {candidate["lane"] for candidate in candidates}
    totals = [candidate["total_score"] for candidate in candidates]

    assert lanes >= slate.REQUIRED_COMPOSITION
    assert [candidate["rank"] for candidate in candidates] == list(range(1, 8))
    assert totals == sorted(totals, reverse=True)
    assert payload["aggregate_results"]["disposition_counts"] == {
        "DEFER_AT_ORIGINATION": 2,
        "REJECT_AT_ORIGINATION": 1,
        "SELECT_FOR_RESEARCH": 4,
    }
    for candidate in candidates:
        assert set(candidate["score_breakdown"]) == set(slate.SCORE_DIMENSIONS)
        assert candidate["total_score"] == sum(candidate["score_breakdown"].values())
        assert candidate["capital_authority"] is False


def test_selected_and_rejected_entries_capture_process_decisions():
    payload = _payload()
    selected_ids = {
        selected["candidate_id"] for selected in payload["selected_research_entries"]
    }
    deferred_ids = {
        item["candidate_id"] for item in payload["rejected_or_deferred_at_origination"]
    }

    assert selected_ids == {
        "slate-v1-baseline-frontier-decision-kit",
        "slate-v1-equity-architecture-exact-ucits",
        "slate-v1-avwc-spyi-qv-fidelity",
        "slate-v1-bnp-managed-futures-direct-evidence",
    }
    assert "slate-v1-concentrated-qv-rescue-reject" in deferred_ids
    assert not selected_ids & deferred_ids


def test_slate_rejects_widened_authority_and_capital(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["authority"]["orders"] = True
    payload["candidates"][0]["capital_authority"] = True
    payload["aggregate_results"]["capital_authority_present"] = True
    path = _write_tmp(tmp_path, payload)

    issues = slate.validate_candidate_origination_slate(path)

    assert "authority must exactly match V22 slate authority" in issues
    assert "slate-v1-baseline-frontier-decision-kit capital_authority must be false" in issues
    assert "aggregate_results.capital_authority_present must be false" in issues


def test_slate_input_hashes_bind_source_artifacts(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["input_references"]["mechanism_tests_v1"]["sha256"] = "0" * 64
    path = _write_tmp(tmp_path, payload)

    issues = slate.validate_candidate_origination_slate(path)

    assert "input reference mechanism_tests_v1 sha256 mismatch" in issues
