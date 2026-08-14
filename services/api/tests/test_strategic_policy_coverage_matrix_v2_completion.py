import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"


def _load(name: str) -> dict:
    return json.loads((FUND_DOCS / name).read_text(encoding="utf-8"))


def test_every_exact_product_public_metadata_field_reconstructs() -> None:
    v1 = _load("strategic-policy-existing-data-coverage-matrix-v1-2026-08-09.json")
    v2 = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")
    issuer = _load("stage2-official-issuer-history-lineage-2026-08-04.json")
    source_by_id = {series["instrument_id"]: series for series in issuer["series"]}

    assert len(v1["sleeves"]) == len(source_by_id) == 6
    for sleeve in v1["sleeves"]:
        exact = sleeve["exact_product"]
        source = source_by_id[exact["instrument_id"]]
        assert exact["first_date"] == source["first_date"]
        assert exact["last_date"] == source["last_date"]
        assert source["currency"] in exact["currency"]
        assert v2["exact_semantics"][exact["instrument_id"]] == source["series_semantics"]
        assert exact["lineage_class"] == "official_issuer_history"


def test_common_panel_metadata_reconstructs_from_governed_inventory() -> None:
    v1 = _load("strategic-policy-existing-data-coverage-matrix-v1-2026-08-09.json")
    inventory = _load("stage3-existing-market-lineage-inventory-2026-08-06.json")
    source = inventory["exact_owner_instrument_outcome_inventory"][
        "aligned_candidate_coverage"
    ]

    assert v1["exact_product_common_panel"]["first_month"] == source["first_month"]
    assert v1["exact_product_common_panel"]["last_month"] == source["last_month"]
    assert v1["exact_product_common_panel"][
        "potential_months_before_final_exclusions"
    ] == source["months"] == 182


def test_static_outcome_and_historical_PIT_input_classifications_stay_distinct() -> None:
    v2 = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")
    inventory = _load("stage3-existing-market-lineage-inventory-2026-08-06.json")

    conclusions = set(v2["effective_SP1_conclusions"])
    assert (
        "static_outcome_methodology_does_not_require_historical_PIT_input_lineage_but_does_require_frozen_source_methodology_and_no_post_outcome_substitution"
        in conclusions
    )
    assert inventory["strict_historical_market_input_assessment"][
        "strict_historical_as_known_lineage_available"
    ] is False
    assert inventory["exact_owner_instrument_outcome_inventory"][
        "new_fetch_required_before_candidate_build"
    ] is False
    assert inventory["exact_owner_instrument_outcome_inventory"][
        "outcome_admission_currently_granted"
    ] is False


def test_all_six_procurement_dispositions_remain_non_authorizing() -> None:
    v2 = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")
    dispositions = v2["procurement_disposition"]

    assert dispositions == {
        "cash_EUR_overnight": "undetermined_until_SP2",
        "global_equity": "not_needed_now_existing_candidates_first",
        "nominal_EUR_government_bonds": "undetermined_until_SP2",
        "EUR_inflation_linked_bonds": "undetermined_until_SP2",
        "physical_gold": "not_needed_now_existing_candidates_first",
        "broad_commodities": "undetermined_until_SP2",
        "provider_contact_or_purchase_authorized": False,
    }
