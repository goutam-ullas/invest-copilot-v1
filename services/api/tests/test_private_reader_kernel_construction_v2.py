from __future__ import annotations

import json

from app.fund_policy import private_reader_kernel_construction_v2 as construction


def test_v2_package_is_exact_and_all_private_authority_remains_closed():
    assert construction.load_and_validate() == {"valid": True, "v1_findings_closed": True, "private_access": False, "real_execution": False, "trades": False}


def test_v2_manifest_closes_bypass_and_descriptor_race():
    payload = json.loads(construction.MANIFEST_PATH.read_text(encoding="ascii"))
    remediation = payload["v1_finding_remediation"]
    assert "accepts_only_public_synthetic" in remediation["public_private_provenance_mint"]
    assert remediation["forged_private_matrix_execution"] == "rejected_before_attestation_or_candidate_execution"
    assert remediation["reader_to_kernel_route"] == "parsed_private_panel_is_non_executable_and_private_kernel_capability_remains_false"
    assert remediation["check_use_race"].startswith("O_NOFOLLOW_open_then_fstat")
    assert payload["reader_boundary"]["private_access_authority"] is False
    assert payload["reader_boundary"]["private_kernel_capability_authority"] is False
