from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.fund_policy import d5_evidence_pack_manifests as d5


pytestmark = pytest.mark.unit
REPO_ROOT = Path(__file__).resolve().parents[3]


def test_repository_d5_manifests_and_program4_import_validate() -> None:
    assert d5.validate_repository_artifacts(REPO_ROOT) == {
        "evidence_packs": 4,
        "successor_candidates": 4,
        "rejection_entries": 10,
    }


def test_every_pack_denies_inherited_performance_and_investment_authority() -> None:
    for relative in d5.PACK_PATHS:
        pack = json.loads((REPO_ROOT / relative).read_text())
        assert pack["new_candidate_rule"]["inherits_historical_performance"] is False
        for key in d5.FALSE_AUTHORITY:
            assert pack["authority"][key] is False
        assert pack["authority"]["manifest_validation"] is True


def test_private_row_fields_are_rejected_from_public_artifacts() -> None:
    pack = json.loads((REPO_ROOT / d5.PACK_PATHS[0]).read_text())
    leaked = copy.deepcopy(pack)
    leaked["private_extract_bindings"][0]["weight"] = 0.5
    receipt = json.loads((
        REPO_ROOT / "docs/fund/d5-claude-sealed-evidence-v1-public-receipt-2026-08-14.json"
    ).read_text())
    with pytest.raises(ValueError, match="private row fields"):
        d5._validate_pack(REPO_ROOT, leaked, receipt)


def test_selector_count_or_source_hash_drift_fails_closed() -> None:
    pack = json.loads((REPO_ROOT / d5.PACK_PATHS[1]).read_text())
    receipt = json.loads((
        REPO_ROOT / "docs/fund/d5-claude-sealed-evidence-v1-public-receipt-2026-08-14.json"
    ).read_text())
    wrong_count = copy.deepcopy(pack)
    wrong_count["private_extract_bindings"][0]["expected_row_count"] += 1
    with pytest.raises(ValueError, match="selector count differs"):
        d5._validate_pack(REPO_ROOT, wrong_count, receipt)
    wrong_hash = copy.deepcopy(pack)
    wrong_hash["public_source_bindings"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="source binding differs"):
        d5._validate_pack(REPO_ROOT, wrong_hash, receipt)


def _pack(index: int) -> dict:
    return json.loads((REPO_ROOT / d5.PACK_PATHS[index]).read_text())


def _receipt() -> dict:
    return json.loads((
        REPO_ROOT / "docs/fund/d5-claude-sealed-evidence-v1-public-receipt-2026-08-14.json"
    ).read_text())


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            lambda pack: pack["private_extract_bindings"][0]["selector"].update(
                model_version="macro_revision:v2"
            ),
            "private selector differs",
        ),
        (
            lambda pack: pack["private_extract_bindings"][0]["selector"].update(
                book_type="macro_rotation"
            ),
            "private selector differs",
        ),
        (
            lambda pack: pack["private_extract_bindings"][1]["selector"].update(
                scope="macro_rotation"
            ),
            "private selector differs",
        ),
        (
            lambda pack: pack["private_extract_bindings"][0].update(
                private_filename="other-positions.jsonl"
            ),
            "private filename differs",
        ),
        (
            lambda pack: pack["private_extract_bindings"][0].update(
                logical_extract="other_positions"
            ),
            "logical extract set differs",
        ),
    ],
)
def test_wrong_model_book_scope_filename_or_logical_extract_fails(
    mutation, message: str
) -> None:
    pack = _pack(0)
    mutation(pack)
    with pytest.raises(ValueError, match=message):
        d5._validate_pack(REPO_ROOT, pack, _receipt())


def test_wrong_qv_model_version_list_fails() -> None:
    pack = _pack(3)
    qv_binding = next(
        binding for binding in pack["private_extract_bindings"]
        if binding["logical_extract"] == "qv_factor_series"
    )
    qv_binding["selector"]["model_versions"].pop()
    with pytest.raises(ValueError, match="private selector differs"):
        d5._validate_pack(REPO_ROOT, pack, _receipt())


def test_wrong_subject_model_book_or_scope_fails() -> None:
    for field, value in (
        ("model_version", "macro_revision:v2"),
        ("book_type", "macro_rotation"),
        ("scope", "macro_rotation"),
    ):
        pack = _pack(0)
        pack["subject"][field] = value
        with pytest.raises(ValueError, match="pack subject differs"):
            d5._validate_pack(REPO_ROOT, pack, _receipt())


def test_public_receipt_group_keys_and_counts_are_exact() -> None:
    wrong_key = _receipt()
    count = wrong_key["extracts"]["daily_marks"]["group_counts"].pop(
        "macro_revision:v1|macro_revision"
    )
    wrong_key["extracts"]["daily_marks"]["group_counts"][
        "macro_revision:v1|macro_rotation"
    ] = count
    with pytest.raises(ValueError, match="public receipt group counts differ"):
        d5._validate_receipt_semantics(wrong_key)

    wrong_count = _receipt()
    wrong_count["extracts"]["seal_commitments"]["group_counts"][
        "qv_factor:v1|qv_factor"
    ] += 1
    with pytest.raises(ValueError, match="public receipt group counts differ"):
        d5._validate_receipt_semantics(wrong_count)


def test_program4_import_is_complete_and_keeps_exclusions_explicit() -> None:
    log = json.loads((REPO_ROOT / d5.REJECTION_LOG_PATH).read_text())
    by_id = {entry["rejection_id"]: entry for entry in log["entries"]}
    assert set(by_id) == d5.EXPECTED_REJECTIONS
    assert by_id["program4.merger_arb.incumbent"]["disposition"].startswith("EXCLUDED")
    assert by_id["program4.qv.long_short"]["disposition"] == "EXCLUDED_LONG_SHORT"
    assert log["authority"]["candidate_admission"] is False


def _successor(index: int) -> dict:
    return json.loads((REPO_ROOT / d5.SUCCESSOR_PATHS[index]).read_text())


def test_successors_are_new_unadmitted_identities_bound_to_distinct_packs() -> None:
    declarations = [_successor(index) for index in range(4)]
    assert {item["candidate_id"] for item in declarations} == set(d5.EXPECTED_SUCCESSORS)
    assert len({item["source_pack"]["path"] for item in declarations}) == 4
    predecessor_ids = {
        expected["subject"]["model_version"] for expected in d5.EXPECTED_PACKS.values()
    }
    assert not predecessor_ids.intersection(item["candidate_id"] for item in declarations)
    for declaration in declarations:
        assert declaration["new_identity"] is True
        assert declaration["standing"] == "declared_research_candidate_not_admitted"
        assert declaration["inheritance"] == d5.SUCCESSOR_INHERITANCE
        assert declaration["instrument_class_constraints"]["exact_product_selected"] is False
        assert declaration["forward_ledger_requirements"]["automatic_admission"] is False


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            lambda item: item["authority"].update(candidate_admission=True),
            "authority is too broad",
        ),
        (
            lambda item: item["inheritance"].update(historical_performance=True),
            "inheritance differs",
        ),
        (
            lambda item: item["instrument_class_constraints"].update(
                exact_product_selected=True
            ),
            "frozen semantic field differs",
        ),
        (
            lambda item: item["source_pack"].update(sha256="0" * 64),
            "source-pack binding differs",
        ),
        (
            lambda item: item.update(hypothesis="Outcome-selected replacement hypothesis"),
            "frozen semantic field differs: hypothesis",
        ),
        (
            lambda item: item["forward_ledger_requirements"]["required_fields"].pop(),
            "frozen semantic field differs: forward_ledger_requirements",
        ),
    ],
)
def test_successor_authority_inheritance_product_semantics_and_ledger_drift_fail(
    mutation, message: str
) -> None:
    declaration = _successor(0)
    mutation(declaration)
    with pytest.raises(ValueError, match=message):
        d5._validate_successor(REPO_ROOT, declaration)


def test_successor_identity_role_and_pack_mapping_fail_closed() -> None:
    wrong_identity = _successor(0)
    wrong_identity["candidate_id"] = "macro_revision:v1"
    with pytest.raises(ValueError, match="unexpected D5 successor candidate identity"):
        d5._validate_successor(REPO_ROOT, wrong_identity)

    wrong_role = _successor(2)
    wrong_role["role"] = "alpha"
    with pytest.raises(ValueError, match="successor role differs"):
        d5._validate_successor(REPO_ROOT, wrong_role)

    wrong_pack = _successor(3)
    wrong_pack["source_pack"] = copy.deepcopy(_successor(0)["source_pack"])
    with pytest.raises(ValueError, match="source-pack binding differs"):
        d5._validate_successor(REPO_ROOT, wrong_pack)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda item: item.update(recommended_allocation=0.25),
        lambda item: item.update(admission_status="approved"),
        lambda item: item.pop("null_hypothesis"),
    ],
)
def test_successor_top_level_schema_rejects_extra_or_missing_claims(mutation) -> None:
    declaration = _successor(0)
    mutation(declaration)
    with pytest.raises(ValueError, match="top-level schema differs"):
        d5._validate_successor(REPO_ROOT, declaration)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("schema_version", "2.0", "schema version differs"),
        ("as_of_date", "2026-08-15", "as-of date differs"),
    ],
)
def test_successor_schema_version_and_date_are_frozen(field, value, message) -> None:
    declaration = _successor(0)
    declaration[field] = value
    with pytest.raises(ValueError, match=message):
        d5._validate_successor(REPO_ROOT, declaration)


def test_artifact_loader_rejects_duplicate_keys_at_any_depth(tmp_path: Path) -> None:
    top_level = tmp_path / "top-level.json"
    top_level.write_text('{"authority":false,"authority":true}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key: authority"):
        d5._load(top_level)

    nested = tmp_path / "nested.json"
    nested.write_text(
        '{"authority":{"candidate_admission":false,"candidate_admission":true}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate JSON key: candidate_admission"):
        d5._load(nested)
