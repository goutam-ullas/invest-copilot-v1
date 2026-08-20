from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_dbmfe_currency_policy_decision_memo as memo


def _payload():
    return copy.deepcopy(memo.load_currency_policy_memo())


def test_currency_policy_memo_is_valid_and_non_admitting():
    payload = _payload()
    summary = memo.summarize_currency_policy_memo()

    assert memo.validate_currency_policy_memo(payload) == ()
    assert summary["status"] == memo.STATUS
    assert summary["decision_status"] == "OWNER_DECISION_REQUIRED_NOT_RECORDED"
    assert summary["recommended_process_position"] == "CONTINUE_READ_ONLY_NONRETURN_GATES_WHILE_OWNER_DECIDES"
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_dbmfe_currency_problem_is_preserved():
    payload = _payload()
    facts = payload["currency_facts"]

    assert facts["owner_reporting_currency"] == "EUR"
    assert facts["fund_accounting_currency"] == "USD"
    assert facts["share_currency"] == "EUR"
    assert facts["issuer_currency_hedged_flag"] is False
    assert "unhedged" in facts["problem_statement"]


def test_owner_options_do_not_create_capital_authority():
    payload = _payload()
    options = {item["option_id"]: item for item in payload["decision_options"]}

    assert set(options) == {
        "A_REJECT_UNHEDGED_DBMFE",
        "B_CONTINUE_READ_ONLY_GATES_NO_SELECTION",
        "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE",
    }
    assert all(item["capital_authority_created"] is False for item in options.values())
    assert payload["owner_decision_request"]["default_until_owner_decision"] == "NO_EXACT_SELECTION_NO_ADMISSION_NO_CAPITAL"


def test_prior_fx_policy_does_not_authorize_selection():
    payload = _payload()

    assert payload["quality_controls"]["prior_fx_policy_bound"] is True
    assert payload["policy"]["prior_fx_policy_supports_eur_measurement_not_unhedged_product_acceptance"] is True
    assert payload["authority"]["exact_product_selection"] is False
    assert payload["authority"]["allocation"] is False


def test_widened_authority_or_recorded_owner_decision_is_rejected():
    payload = _payload()
    payload["authority"]["owner_decision_recording"] = True
    payload["quality_controls"]["owner_decision_recorded"] = True
    payload["interpretation"]["learning_pilot_authorized"] = True

    issues = memo.validate_currency_policy_memo(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "quality_control_owner_decision_recorded_invalid" in issues
    assert "interpretation_learning_pilot_authorized_must_be_false" in issues
