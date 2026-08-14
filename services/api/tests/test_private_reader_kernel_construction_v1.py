from __future__ import annotations

import json

from app.fund_policy import private_reader_kernel_construction_v1 as construction


def test_constructed_package_is_exact_and_private_authority_remains_closed():
    assert construction.load_and_validate() == {"valid": True, "equivalence_complete": True, "private_path_access": False, "real_inference": False, "trades": False}


def test_manifest_records_complete_unmocked_equivalence_without_selection():
    payload = json.loads(construction.MANIFEST_PATH.read_text(encoding="ascii"))
    evidence = payload["unmocked_equivalence"]
    assert evidence["all_ten_candidates_eligible"] is True
    assert evidence["all_ten_122_origin_ledgers_exactly_equal"] is True
    assert evidence["all_ten_candidate_eight_metric_interval_sets_exactly_equal"] is True
    assert evidence["all_five_paired_optimizer_minus_static_eight_metric_interval_sets_exactly_equal"] is True
    assert evidence["winner_ranking_and_Pareto"] is None


def test_manifest_records_single_buffer_reader_and_no_private_access():
    payload = json.loads(construction.MANIFEST_PATH.read_text(encoding="ascii"))
    protocol = payload["reader_protocol"]
    assert protocol["authority_checked_before_first_filesystem_operation"] is True
    assert protocol["private_access_authority_constant"] is False
    assert protocol["private_file_read_count"] == "exactly_one_after_future_authority"
    assert protocol["same_verified_buffer_parsed"] is True
    assert payload["construction_evidence"]["private_path_opened_statted_or_read"] is False
    assert payload["authority"]["private_evidence_consumption_authorized"] is False
