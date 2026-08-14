import copy
import hashlib
import json

import pytest

from app.fund_policy.outcome_fx_policy_v3 import (
    DEFAULT_PATH, EXPECTED_CANONICAL_SHA256, EXPECTED_FILE_SHA256,
    load_and_validate_outcome_fx_policy_v3, validate_outcome_fx_policy_v3,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text())


def test_exact_v3_validates_results_blind() -> None:
    assert hashlib.sha256(DEFAULT_PATH.read_bytes()).hexdigest() == EXPECTED_FILE_SHA256
    assert load_and_validate_outcome_fx_policy_v3() == {
        "valid":True,"results_blind":True,"complete_universe_required":True,
        "ambiguous_latest_revision_abstains":True,"owner_decision":"pending",
        "database_value_query_authorized":False,"content_hash":EXPECTED_CANONICAL_SHA256,
    }


@pytest.mark.parametrize("field", ["schema_version","artifact","policy_version","as_of_date","owner_profile_id","status","purpose"])
def test_identity_mutation_fails(field: str) -> None:
    payload = _payload(); payload[field] = "substitute"
    with pytest.raises(ValueError): validate_outcome_fx_policy_v3(payload)


@pytest.mark.parametrize("section", ["preserved_policy","manifest_universe_contract","revision_selection_contract","supersession","owner_decision"])
def test_contract_mutation_fails(section: str) -> None:
    payload = _payload(); payload[section]["extra"] = False
    with pytest.raises(ValueError): validate_outcome_fx_policy_v3(payload)


def test_caller_rows_or_lexical_ambiguity_resolution_fails() -> None:
    payload = _payload(); payload["manifest_universe_contract"]["caller_supplied_rows_dates_cutoff_registry_manifest_query_or_connection"] = True
    with pytest.raises(ValueError): validate_outcome_fx_policy_v3(payload)
    payload = _payload(); payload["revision_selection_contract"]["multiple_distinct_revision_ids_at_first_rank"] = "choose_lexical_max"
    with pytest.raises(ValueError): validate_outcome_fx_policy_v3(payload)


@pytest.mark.parametrize("authority", tuple(_payload()["authority"]))
def test_each_authority_opening_fails(authority: str) -> None:
    payload = copy.deepcopy(_payload()); payload["authority"][authority] = True
    with pytest.raises(ValueError): validate_outcome_fx_policy_v3(payload)
