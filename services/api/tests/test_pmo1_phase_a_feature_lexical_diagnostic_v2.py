from __future__ import annotations

import copy

import pytest

from app.fund_policy import pmo1_phase_a_feature_lexical_diagnostic_v2 as diagnostic


def _row(**changes):
    value = {
        "component_identity_hash": None,
        "module_id": "M_growth_INDPRO",
        "origin": "2020-01-31",
        "reference_period": None,
        "status": "ABSTAIN",
        "value": None,
    }
    value.update(changes)
    return value


def test_canonical_bytes_are_stable_ascii():
    assert diagnostic.canonical_bytes({"b": 2, "a": 1}) == b'{"a":1,"b":2}\n'


def test_exact_object_matches_every_current_predicate():
    result = diagnostic.diagnose(diagnostic.canonical_bytes([_row()]))
    diagnostic.validate_aggregate(result)
    assert result["objects_matching_current_contract"] == 1
    assert all(item["pass"] == 1 for item in result["per_invariant_pass_and_fail_counts"].values())


def test_optional_whitespace_is_only_aggregated():
    raw = b'[ { "component_identity_hash" : null, "module_id" : "M_growth_INDPRO", "origin" : "2020-01-31", "reference_period" : null, "status" : "ABSTAIN", "value" : null } ]\n'
    result = diagnostic.diagnose(raw)
    assert result["punctuation_class_counts"] == {"CURRENT_EXACT": 0, "OTHER": 0, "VALID_JSON_WITH_OPTIONAL_ASCII_WHITESPACE": 1}
    assert result["per_invariant_pass_and_fail_counts"]["intertoken_whitespace_absent"]["fail"] == 1


def test_string_reference_period_isolated_without_scalar_output():
    result = diagnostic.diagnose(diagnostic.canonical_bytes([_row(reference_period=["2019-12-01", "2019-12-31"])]))
    predicates = result["per_invariant_pass_and_fail_counts"]
    assert predicates["reference_period_is_null_or_two_ISO_date_string_lexemes"]["pass"] == 1
    assert predicates["current_full_object_regex_matches"]["fail"] == 1
    assert "2020-01-31" not in str(result)


def test_field_order_difference_is_aggregate_only():
    raw = b'[{"module_id":"M_growth_INDPRO","component_identity_hash":null,"origin":"2020-01-31","reference_period":null,"status":"ABSTAIN","value":null}]\n'
    result = diagnostic.diagnose(raw)
    assert result["per_invariant_pass_and_fail_counts"]["exact_field_set"]["pass"] == 1
    assert result["per_invariant_pass_and_fail_counts"]["exact_current_field_order"]["fail"] == 1


def test_duplicate_allowlisted_field_is_counted_not_emitted():
    raw = b'[{"component_identity_hash":null,"module_id":"M_growth_INDPRO","module_id":"M_growth_INDPRO","origin":"2020-01-31","reference_period":null,"status":"ABSTAIN","value":null}]\n'
    result = diagnostic.diagnose(raw)
    assert result["per_invariant_pass_and_fail_counts"]["duplicate_field_names_absent"]["fail"] == 1


@pytest.mark.parametrize(
    ("token", "expected"),
    [(b'"x"', "STRING"), (b"1", "NUMBER"), (b"null", "NULL"), (b"true", "TRUE"), (b"false", "FALSE"), (b"[]", "ARRAY"), (b"{}", "OBJECT")],
)
def test_token_type_vocabulary_is_closed(token, expected):
    assert diagnostic._token_type(token) == expected


@pytest.mark.parametrize("raw", [b"", b"{}\n", b"[1]\n", b'[{"value":wat}]\n', b'[{"value":null},]\n', b'[{"value":"\\q"}]\n'])
def test_malformed_top_level_inputs_fail_closed(raw):
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError):
        diagnostic.diagnose(raw)


def test_validate_aggregate_rejects_partition_drift():
    result = diagnostic.diagnose(diagnostic.canonical_bytes([_row()]))
    changed = copy.deepcopy(result)
    changed["objects_not_matching_current_contract"] = 2
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="partition"):
        diagnostic.validate_aggregate(changed)
