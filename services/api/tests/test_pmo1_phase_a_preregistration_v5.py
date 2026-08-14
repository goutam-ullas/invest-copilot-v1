import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-phase-A-preregistration-v5-final-remediation-2026-08-11.json"


def _load():
    return json.loads(PATH.read_bytes())


def test_exact_two_pointer_replacement_and_bindings():
    item = _load()
    assert item["precedence"]["exact_replacements"] == [
        "/outcome_contract", "/bootstrap_and_multiplicity/draw",
    ]
    for binding in item["bindings"].values():
        assert hashlib.sha256((ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_origin_and_target_vintages_are_separately_frozen():
    item = _load()["replacement_outcome_contract"]
    assert "origin_cutoff" in item["origin_vintage_selection"]
    assert "resolution_cutoff" in item["target_vintage_selection"]
    assert item["target_R"] == "origin_R_plus_12_calendar_months"
    assert item["revision_after_each_cutoff"].startswith("ignored_forever")


def test_daily_origin_and_target_rules_have_separate_last_dates():
    item = _load()["replacement_outcome_contract"]
    assert "origin_cutoff" in item["daily_credit_R"]
    assert "resolution_cutoff" in item["daily_credit_target_measure"]
    assert "last_shared_eligible_date" in item["daily_real_yield_origin_measure"]
    assert "last_shared_observation_date" in item["daily_real_yield_target_measure"]


def test_credit_feature_rejection_does_not_destroy_credit_outcome():
    item = _load()["replacement_outcome_contract"]
    assert "does_not_forbid_BAMLH0A0HYM2" in item["credit_feature_outcome_separation"]
    assert "C1_credit_probability_remains_ABSTAIN" in item["credit_candidate_effect"]
    assert "C2_and_C3_credit_probabilities_may_use" in item["credit_candidate_effect"]


def test_bootstrap_loop_is_literal():
    rule = _load()["replacement_bootstrap_draw"]
    assert "block_count=(n+11)//12" in rule
    assert "compute_its_own_SHA256_start" in rule
    assert "offset_0_through_11" in rule
    assert "truncate_the_concatenated_draw_to_exactly_n" in rule


def test_next_gate_and_authority_remain_closed():
    item = _load()
    assert item["next_gate"]["outcome_or_feature_value_access"] is False
    assert item["next_gate"]["real_execution"] is False
    assert item["authority"]["design_construction"] is True
    assert all(not value for key, value in item["authority"].items() if key != "design_construction")
