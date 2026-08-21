from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_gate_state_refresh as refresh


def _payload():
    return copy.deepcopy(refresh.load_gate_state_refresh())


def test_gate_state_refresh_is_valid_and_non_admitting():
    payload = _payload()
    summary = refresh.summarize_gate_state_refresh()

    assert refresh.validate_gate_state_refresh(payload) == ()
    assert summary["status"] == refresh.STATUS
    assert summary["next_workstream_priority"] == "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED"
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_owner_decisions_are_integrated_without_selection():
    payload = _payload()
    applications = {item["subject_id"]: item for item in payload["applications"]}
    dbmfe = applications["managed-futures-imgp-r-eur"]
    mfeh = applications["managed-futures-imgp-mfeh"]
    dbmfe_gates = {item["gate_id"]: item for item in dbmfe["gate_results"]}
    mfeh_gates = {item["gate_id"]: item for item in mfeh["gate_results"]}

    assert dbmfe_gates["currency_hedge_fit"]["status"] == "PASS"
    assert dbmfe_gates["cost_tax_fit"]["status"] == "DEFER_BLOCKING"
    assert "Owner deferred specialist tax review" in dbmfe_gates["cost_tax_fit"]["evidence_basis"]
    assert mfeh_gates["document_availability"]["status"] == "PASS_FOR_RESEARCH_ONLY"
    assert mfeh_gates["identity_reconciliation"]["status"] == "PASS"
    assert mfeh_gates["execution_liquidity_fit"]["status"] == "DEFER_BLOCKING"
    assert dbmfe_gates["forward_ledger_readiness"]["status"] == "PASS_FOR_RESEARCH_ONLY"
    assert mfeh_gates["forward_ledger_readiness"]["status"] == "PASS_FOR_RESEARCH_ONLY"
    assert "identity_reconciliation" not in mfeh["blocking_open_gates"]
    assert "execution_liquidity_fit" in mfeh["blocking_open_gates"]
    assert "forward_ledger_readiness" not in dbmfe["blocking_open_gates"]
    assert "forward_ledger_readiness" not in mfeh["blocking_open_gates"]
    assert dbmfe["exact_product_selected"] is False
    assert mfeh["exact_product_selected"] is False
    assert payload["quality_controls"]["dbmfe_currency_gate_cleared"] is True
    assert payload["quality_controls"]["mfeh_document_hard_block_reduced_for_research"] is True
    assert payload["quality_controls"]["mfeh_identity_gate_cleared"] is True
    assert payload["quality_controls"]["mfeh_execution_nav_plan_bound"] is True
    assert payload["quality_controls"]["mfeh_schedule_activation_approved"] is True
    assert payload["quality_controls"]["mfeh_registry_preflight_passed"] is True
    assert payload["quality_controls"]["forward_ledger_rules_sealed"] is True
    assert payload["quality_controls"]["tax_specialist_review_deferred_by_owner"] is True


def test_tax_and_execution_remain_blocking():
    payload = _payload()
    applications = {item["subject_id"]: item for item in payload["applications"]}

    for app in applications.values():
        assert "cost_tax_fit" in app["blocking_open_gates"]
        assert "execution_liquidity_fit" in app["blocking_open_gates"]
        assert "forward_ledger_readiness" not in app["blocking_open_gates"]
    assert payload["quality_controls"]["tax_gate_still_blocked"] is True
    assert payload["quality_controls"]["execution_gate_still_blocked"] is True
    assert any(
        "tax review" in item.lower() and "deferred" in item.lower()
        for item in payload["next_actions"]
    )
    assert all(
        "registry preflight" not in item.lower()
        for item in payload["interpretation"]["remaining_blockers"]
    )


def test_widened_authority_or_selection_is_rejected():
    payload = _payload()
    payload["authority"]["orders"] = True
    payload["applications"][0]["exact_product_selected"] = True
    payload["interpretation"]["capital_authority_present"] = True

    issues = refresh.validate_gate_state_refresh(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "application_0_exact_product_selected_forbidden" in issues
    assert "interpretation_capital_authority_present_must_be_false" in issues
