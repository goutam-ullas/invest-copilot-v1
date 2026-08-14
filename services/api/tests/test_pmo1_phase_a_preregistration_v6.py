import copy
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
V4 = ROOT / "docs/fund/PMO1-phase-A-preregistration-v4-standalone-2026-08-11.json"
V6 = ROOT / "docs/fund/PMO1-phase-A-preregistration-v6-json-patch-closure-2026-08-11.json"


def _load(path):
    return json.loads(path.read_bytes())


def _apply():
    base, patch_doc = _load(V4), _load(V6)
    result = copy.deepcopy(base)
    assert patch_doc["application"]["standard"] == "RFC_6902_semantics_for_the_two_replace_operations_below"
    for operation in patch_doc["patch"]:
        assert operation["op"] == "replace"
        tokens = operation["path"].lstrip("/").split("/")
        target = result
        for token in tokens[:-1]:
            assert token in target
            target = target[token]
        assert tokens[-1] in target
        target[tokens[-1]] = copy.deepcopy(operation["value"])
    return base, result, patch_doc


def test_bindings_and_machine_patch_are_exact():
    base, result, item = _apply()
    assert len(item["patch"]) == 2
    for binding in item["bindings"].values():
        assert hashlib.sha256((ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]
    assert set(result) == set(base)


def test_only_two_exact_locations_change():
    base, result, _item = _apply()
    expected = copy.deepcopy(base)
    expected["outcome_contract"] = result["outcome_contract"]
    expected["bootstrap_and_multiplicity"]["draw"] = result["bootstrap_and_multiplicity"]["draw"]
    assert result == expected
    for key in base["bootstrap_and_multiplicity"]:
        if key != "draw":
            assert result["bootstrap_and_multiplicity"][key] == base["bootstrap_and_multiplicity"][key]


def test_merged_outcome_contract_is_complete():
    _base, result, item = _apply()
    outcome = result["outcome_contract"]
    assert set(item["composite_validation"]["complete_outcome_required_keys"]) <= set(outcome)
    assert outcome["series_by_claim"] == {
        "growth_lower": ["INDPRO"], "inflation_higher": ["CPIAUCSL"],
        "credit_wider": ["BAMLH0A0HYM2"], "real_yield_higher": ["DGS10", "T10YIE"],
    }
    assert "INDPRO_R/INDPRO_R_minus_12" in outcome["growth_origin_measure"]
    assert "CPIAUCSL_target_R/CPIAUCSL_target_R_minus_12" in outcome["inflation_target_measure"]
    assert len(outcome["UNRESOLVED_LABEL_conditions"]) == 7


def test_origin_target_and_credit_feature_outcome_separation_survive_merge():
    _base, result, _item = _apply()
    outcome = result["outcome_contract"]
    assert "origin_cutoff" in outcome["origin_vintage_selection"]
    assert "resolution_cutoff" in outcome["target_vintage_selection"]
    assert outcome["freeze_origin"].endswith("before_target_selection")
    assert "label_construction_does_not_read_feature_panel" in outcome["feature_independence"]
    assert "C1_credit_always_ABSTAIN" in outcome["credit_candidate_effect"]
    assert "C2_C3_credit_may_be_PROBABILITY" in outcome["credit_candidate_effect"]


def test_bootstrap_draw_is_literal_after_merge():
    _base, result, _item = _apply()
    draw = result["bootstrap_and_multiplicity"]["draw"]
    assert "block_count=(n+11)//12" in draw
    assert "blocks_own_SHA256_start" in draw
    assert "offset_0_through_11" in draw
    assert draw.endswith("exactly_n_values")


def test_v6_authority_and_next_gate_remain_closed():
    item = _load(V6)
    assert item["next_gate"]["feature_or_outcome_value_access"] is False
    assert item["next_gate"]["historical_execution"] is False
    assert item["authority"]["design_construction"] is True
    assert all(not value for key, value in item["authority"].items() if key != "design_construction")
