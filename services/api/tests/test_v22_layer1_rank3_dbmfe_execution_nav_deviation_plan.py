from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_dbmfe_execution_nav_deviation_plan as plan


def _payload():
    return copy.deepcopy(plan.load_execution_nav_deviation_plan())


def test_execution_nav_deviation_plan_is_valid_and_non_admitting():
    payload = _payload()
    summary = plan.summarize_execution_nav_deviation_plan()

    assert plan.validate_execution_nav_deviation_plan(payload) == ()
    assert summary["status"] == plan.STATUS
    assert summary["execution_gate_status"] in {
        "NOT_SATISFIED",
        "PROVISIONAL_RESEARCH_SUFFICIENCY_SATISFIED_ONLY",
        "FULL_GATE_SATISFIED",
    }
    assert summary["daily_nav_collector_sealed"] is True
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_dbmfe_primary_roster_and_schedule_are_bound():
    payload = _payload()
    roster = payload["dbmfe_roster_binding"]
    quote_depth = payload["measurement_protocol"]["quote_depth_evidence"]

    assert roster["instrument_id"] == "managed-futures-imgp-r-eur"
    assert roster["isin"] == "LU2951555403"
    assert roster["con_id"] == 772758995
    assert roster["venue_scope"] == "PRIMARY"
    assert roster["exchange"] == "SBF"
    assert roster["primary_exchange"] == "SBF"
    assert roster["depth_rows"] == 5
    assert quote_depth["sample_labels"] == ["session_25", "session_50", "session_75"]
    assert quote_depth["no_backfill"] is True


def test_nav_probe_is_not_treated_as_gate_evidence():
    payload = _payload()
    nav = payload["nav_source_probe"]

    assert nav["source_status"] == "ISSUER_SNAPSHOT_CONTAINS_NAV_FIELD"
    assert nav["source_document_id"] == "dbmfe_product_page_issuer_html"
    assert nav["nav_currency"] == "EUR"
    assert nav["nav_value"] > 0
    assert nav["sealed_daily_nav_collector_exists"] is True
    assert nav["use_status"] == "HASH_BOUND_NAV_FACT_AVAILABLE_NOT_NAV_DEVIATION_GATE_EVIDENCE"
    assert payload["quality_controls"]["daily_nav_collector_sealed"] is True


def test_invalid_reason_counts_reconcile_without_private_rows():
    payload = _payload()
    status = payload["current_evidence_status"]
    reason_counts = status["invalid_reason_counts_public"]

    assert sum(reason_counts.values()) == status["invalid_observations"]
    assert all("/" not in reason and ".json" not in reason for reason in reason_counts)
    assert set(reason_counts).issubset({
        "private_execution_observation_schema_invalid",
        "private_execution_observation_external_lineage_mismatch",
        "private_execution_observation_derived_fields_do_not_reproduce",
        "invalid_retained_observation_schema_or_lineage",
    })


def test_measurement_protocol_keeps_review_bands_non_selective():
    payload = _payload()
    protocol = payload["measurement_protocol"]
    bands = protocol["review_bands"]
    window = protocol["minimum_evidence_window"]

    assert window == {
        "provisional_regular_sessions": 5,
        "provisional_calendar_days": 7,
        "full_regular_sessions": 20,
        "full_calendar_days": 30,
    }
    assert bands["median_half_spread_bps_review_limit"] == 15.0
    assert bands["p95_abs_nav_deviation_bps_review_limit"] == 150.0
    assert bands["review_band_status"] == "PRE_REGISTERED_REVIEW_BANDS_NOT_SELECTION_THRESHOLDS"
    assert "orders" in payload["guardrails"]["forbidden_requests"]
    assert "trades" in payload["guardrails"]["forbidden_requests"]


def test_authority_widening_or_nav_collector_regression_is_rejected():
    payload = _payload()
    payload["authority"]["orders"] = True
    payload["nav_source_probe"]["sealed_daily_nav_collector_exists"] = False
    payload["quality_controls"]["daily_nav_collector_sealed"] = False
    payload["interpretation"]["capital_authority_present"] = True

    issues = plan.validate_execution_nav_deviation_plan(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "sealed_daily_nav_collector_should_be_true" in issues
    assert "quality_control_daily_nav_collector_sealed_should_be_true" in issues
    assert "interpretation_capital_authority_present_must_be_false" in issues
