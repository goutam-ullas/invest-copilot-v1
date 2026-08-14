import copy
import json

import pytest

from app.fund_policy import cross_country_coverage as coverage
from app.fund_policy.cross_country_coverage import (
    DEFAULT_PATH,
    load_and_validate_cross_country_coverage,
    validate_cross_country_coverage,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(coverage, "CANONICAL_SHA256", coverage.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_cross_country_coverage(payload)


def test_repository_coverage_matrix_validates():
    assert load_and_validate_cross_country_coverage() == {
        "valid": True,
        "status": "metadata_only",
        "sources": 12,
        "vintage_capable_sources": 5,
        "execution_phases": 2,
        "clustering_checks": 15,
        "value_fetch_authorized": False,
    }


def test_rejects_canonical_mutation():
    payload = _payload()
    payload["sources"][0]["indicative_start"] = "1900"
    with pytest.raises(ValueError, match="frozen content"):
        validate_cross_country_coverage(payload)


@pytest.mark.parametrize(("mutate", "message"), [
    (lambda p: p.update(status="approved_for_values"), "identity differs"),
    (lambda p: p["research_boundary"].update(series_values_fetched=True), "research boundary differs"),
    (lambda p: p["research_boundary"].update(private_databases_queried=0), "research boundary differs"),
    (lambda p: p["authority_classes"].update(current_or_reconstructed_history_only="PIT"), "authority classes differs"),
    (lambda p: p["sources"].reverse(), "source order differs"),
    (lambda p: p["sources"][0].update(value_fetch_authorization=True), "source contract differs for alfred"),
    (lambda p: p["sources"][3].update(real_time_vintage_authority="true_real_time_vintage"), "source contract differs for ecb_rtd"),
    (lambda p: p["sources"][4].update(roles=["predictor"]), "source contract differs for bis_long_current_history"),
    (lambda p: p["sources"][0]["exact_questions_before_procurement"].pop(), "source contract differs for alfred"),
    (lambda p: p["sources"][10]["documentation_urls"].append(p["sources"][10]["documentation_urls"][0]), "source contract differs for msci_targeted_indices"),
    (lambda p: p["sources"][9].update(indicative_start="1900"), "source contract differs for finaeon"),
    (lambda p: p["ranked_execution"].reverse(), "ranked execution differs"),
    (lambda p: p["ranked_execution"][0]["source_ids"].append("lseg_datastream"), "ranked execution differs"),
    (lambda p: p["country_time_clustering_feasibility_checklist"][0].update(required_before_value_fetch=False), "clustering contract differs for local_information_set"),
    (lambda p: p["country_time_clustering_feasibility_checklist"][1].update(requirement="optional"), "clustering contract differs for local_outcome"),
    (lambda p: p["country_time_clustering_feasibility_checklist"].pop(), "clustering checklist differs"),
    (lambda p: p["next_gate"].update(value_fetch_authorization=True), "next gate differs"),
    (lambda p: p["authority"].update(vendor_trial_authorized=True), "authority differs"),
    (lambda p: p["authority"].update(series_value_fetch_authorized=0), "authority differs"),
])
def test_semantic_rebinding_remains_fail_closed(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_every_source_is_metadata_only_and_has_procurement_questions():
    payload = _payload()
    assert all(source["value_fetch_authorization"] is False for source in payload["sources"])
    assert all(len(source["exact_questions_before_procurement"]) >= 4 for source in payload["sources"])
    assert payload["authority"]["private_database_access_authorized"] is False
    assert payload["authority"]["calibration_authorized"] is False


def test_long_history_sources_are_not_mislabeled_as_true_vintages():
    payload = _payload()
    by_id = {source["source_id"]: source for source in payload["sources"]}
    for source_id in (
        "bis_long_current_history", "jst_macrohistory", "ubs_dms",
        "aqr_long_run_datasets", "finaeon", "msci_targeted_indices", "sp_targeted_indices",
    ):
        assert by_id[source_id]["real_time_vintage_authority"] == "current_or_reconstructed_history_only"
    assert by_id["lseg_datastream"]["real_time_vintage_authority"] == "mixed_separate_contracts_required"


def test_ranked_execution_keeps_free_validation_before_vendor_trial():
    payload = _payload()
    assert [phase["rank"] for phase in payload["ranked_execution"]] == [1, 2]
    assert payload["ranked_execution"][0]["phase"] == "free_metadata_and_coverage_validation"
    assert payload["ranked_execution"][1]["phase"] == "vendor_metadata_trial_and_license_validation"
