from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_forward_ledger_preregistration as prereg


def _payload():
    return copy.deepcopy(prereg.load_forward_ledger_preregistration())


def test_forward_ledger_preregistration_is_valid_and_non_admitting():
    payload = _payload()
    summary = prereg.summarize_forward_ledger_preregistration()

    assert prereg.validate_forward_ledger_preregistration(payload) == ()
    assert summary["status"] == prereg.STATUS
    assert summary["forward_ledger_rules_sealed"] is True
    assert summary["ledger_activated"] is False
    assert summary["exact_product_selected"] is False
    assert summary["capital_authority_present"] is False


def test_activation_requires_tax_execution_owner_pilot_and_capital_decision():
    payload = _payload()
    state = payload["activation_requirements"]["current_state"]
    required = set(payload["activation_requirements"]["required_before_ledger_start"])
    forbidden = set(payload["activation_requirements"]["forbidden_before_activation"])

    assert state == {
        "exact_product_selected": False,
        "owner_learning_pilot_authorized": False,
        "capital_amount_or_risk_point_approved": False,
        "tax_gate_confirmed": False,
        "execution_gate_satisfied": False,
        "forward_ledger_rules_sealed": True,
    }
    assert {
        "exact_product_selection",
        "explicit_owner_learning_pilot_authorization",
        "owner_capital_amount_or_risk_point",
        "authenticated_vehicle_specific_tax_review",
        "execution_nav_deviation_gate_review",
    } <= required
    assert {"allocation", "deployment", "orders", "trades"} <= forbidden


def test_benchmark_funding_cost_and_course_correction_rules_are_bound():
    payload = _payload()

    assert "owner-selected V22 base frontier point" in payload["benchmark_protocol"]["primary_benchmark_rule"]
    assert payload["funding_and_sizing_protocol"]["initial_weight_rule"].startswith("Weight is exactly zero")
    assert "bid-ask half spread" in payload["cost_and_tax_protocol"]["cost_fields"]
    assert "Dutch tax and withholding treatment once authenticated" in payload["cost_and_tax_protocol"]["cost_fields"]
    assert len(payload["course_correction_protocol"]["objective_review_triggers"]) >= 5
    assert "panic reaction to a short-term price move" in payload["course_correction_protocol"]["forbidden_triggers"]
    assert payload["quality_controls"]["benchmark_rule_bound"] is True
    assert payload["quality_controls"]["funding_rule_bound"] is True
    assert payload["quality_controls"]["cost_tax_rule_bound"] is True
    assert payload["quality_controls"]["course_correction_rule_bound"] is True


def test_forward_evidence_is_not_a_multi_year_admission_gate():
    payload = _payload()
    labels = {item["label"]: item for item in payload["measurement_schedule"]["maturity_labels"]}

    assert labels["early_pilot_monitoring"]["admission_effect"] == "none"
    assert labels["provisional_operating_evidence"]["admission_effect"] == "none"
    assert labels["annual_context"]["admission_effect"] == "none"
    assert "not required to accumulate for years" in payload["measurement_schedule"]["forward_evidence_use"]


def test_authority_widening_or_ledger_activation_is_rejected():
    payload = _payload()
    payload["authority"]["orders"] = True
    payload["activation_requirements"]["current_state"]["owner_learning_pilot_authorized"] = True
    payload["interpretation"]["ledger_activated"] = True
    payload["quality_controls"]["capital_authority_absent"] = False

    issues = prereg.validate_forward_ledger_preregistration(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "activation_current_state_owner_learning_pilot_authorized_must_be_false" in issues
    assert "interpretation_ledger_activated_must_be_false" in issues
    assert "quality_control_capital_authority_absent_should_be_true" in issues
