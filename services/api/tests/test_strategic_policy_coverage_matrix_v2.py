import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"


def _load(name: str) -> dict:
    return json.loads((FUND_DOCS / name).read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_v2_bindings_match_exact_bytes() -> None:
    artifact = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert _sha256(path) == binding["sha256"]


def test_exact_product_dates_and_semantics_reconstruct_from_issuer_lineage() -> None:
    v1 = _load("strategic-policy-existing-data-coverage-matrix-v1-2026-08-09.json")
    v2 = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")
    issuer = _load("stage2-official-issuer-history-lineage-2026-08-04.json")
    source_by_id = {series["instrument_id"]: series for series in issuer["series"]}

    for sleeve in v1["sleeves"]:
        exact = sleeve["exact_product"]
        source = source_by_id[exact["instrument_id"]]
        assert exact["first_date"] == source["first_date"]
        assert exact["last_date"] == source["last_date"]
        assert v2["exact_semantics"][exact["instrument_id"]] == source["series_semantics"]
        assert exact["lineage_class"] == "official_issuer_history"


def test_corrected_candidates_are_supported_without_overclaiming_symbol_dates() -> None:
    v2 = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")
    inventory = _load("stage3-existing-market-lineage-inventory-2026-08-06.json")
    candidates = inventory["database_inventory"]["other_existing_market_candidates"]

    assert v2["corrected_candidate_support"]["cash_EUR_overnight"][
        "existing_long_history_candidates"
    ] == []
    assert candidates["macro_fred_DCOILWTICO"]["first"] == "1990-01-02"
    assert candidates["continuous_futures_ES_NQ_CL"]["first"] == "2005-01-03"
    assert candidates["continuous_futures_ES_NQ_CL"]["roll_methodology_bound"] is False
    assert v2["corrected_candidate_support"]["broad_commodities"][
        "CL_specific_2005_start_claimed"
    ] is False


def test_procurement_and_all_downstream_authority_remain_closed() -> None:
    artifact = _load("strategic-policy-existing-data-coverage-matrix-v2-2026-08-09.json")

    assert artifact["procurement_disposition"]["provider_contact_or_purchase_authorized"] is False
    assert all(value is False for value in artifact["authority"].values())
