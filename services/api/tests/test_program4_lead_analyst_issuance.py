import pytest

from app.fund_policy.program4_lead_analyst_issuance import event_candidates, issuance_decision, validate_policy


def _policy(**overrides):
    value = {
        "schema_version": "1.0", "enabled": True,
        "enforce_server_derived_view": True,
        "fixed_symbol_universe": ["AAPL", "MSFT"],
        "maximum_total_attempts": 2,
        "maximum_attempts_per_calendar_month": 2,
        "monthly_cost_ceiling_usd": 10.0,
        "pre_call_cost_reserve_usd": 2.0,
    }
    value.update(overrides)
    return value


def test_issuance_requires_both_switches_and_both_limits():
    args = {"external_authority": True, "attempts_this_month": 0, "total_attempts": 0, "measured_program_cost_this_month_usd": 0}
    assert issuance_decision(_policy(enabled=False), **args)[1] == "POLICY_DISABLED"
    assert issuance_decision(_policy(), **{**args, "external_authority": False})[1] == "EXTERNAL_AUTHORITY_MISSING"
    assert issuance_decision(_policy(), **{**args, "total_attempts": 2})[1] == "TOTAL_ATTEMPT_LIMIT_REACHED"
    assert issuance_decision(_policy(), **{**args, "attempts_this_month": 2})[1] == "MONTHLY_ATTEMPT_LIMIT_REACHED"
    assert issuance_decision(_policy(), **{**args, "measured_program_cost_this_month_usd": 9})[1] == "MONTHLY_COST_CEILING_REACHED"
    assert issuance_decision(_policy(), **{**args, "attempts_this_month": 1, "total_attempts": 1, "measured_program_cost_this_month_usd": 2}) == (True, "AUTHORIZED_BOUNDED_ATTEMPT")


def test_event_selection_requires_complete_new_unattempted_evidence():
    states = [
        {"symbol": "AAPL", "latest_doc_ingested_at": "2026-08-01", "latest_fact_ingested_at": "2026-08-02", "latest_lead_analyst_run_ts": "2026-08-03"},
        {"symbol": "MSFT", "latest_doc_ingested_at": "2026-08-04", "latest_fact_ingested_at": "2026-08-05", "latest_lead_analyst_run_ts": None},
    ]
    eligible, rejected = event_candidates(_policy(), states, set())
    assert [row["symbol"] for row in eligible] == ["MSFT"]
    assert rejected == [{"symbol": "AAPL", "reason": "NO_NEW_EVIDENCE_SINCE_LAST_ANALYSIS"}]
    eligible_again, rejected_again = event_candidates(_policy(), states, {eligible[0]["evidence_event_key"]})
    assert eligible_again == []
    assert rejected_again[-1] == {"symbol": "MSFT", "reason": "EVIDENCE_EVENT_ALREADY_ATTEMPTED"}


def test_policy_validation():
    with pytest.raises(ValueError, match="duplicates"):
        validate_policy(_policy(fixed_symbol_universe=["AAPL", "aapl"]))
    with pytest.raises(ValueError, match="server-derived"):
        validate_policy(_policy(enforce_server_derived_view=False))


def test_server_reconciliation_derives_view_from_scenarios(monkeypatch):
    from app.engines.analyst_tools import _reconcile_verdict

    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    msft = _reconcile_verdict({
        "scenario_probabilities": {"bull": 0.30, "base": 0.44, "bear": 0.26},
        "target_low": 303.06, "target_base": 583.25, "target_high": 768.05,
    }, 418.57)
    jpm = _reconcile_verdict({
        "scenario_probabilities": {"bull": 0.29, "base": 0.46, "bear": 0.25},
        "target_low": 252.0, "target_base": 322.0, "target_high": 385.0,
    }, 306.38)
    assert msft["derived_view"] == "POSITIVE"
    assert msft["expected_price_computed"] == pytest.approx(565.8406)
    assert jpm["derived_view"] == "NEUTRAL"
    assert jpm["expected_price_computed"] == pytest.approx(322.77)
