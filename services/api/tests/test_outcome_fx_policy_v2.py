from __future__ import annotations

import copy
import hashlib
import inspect
import json
import shutil
from pathlib import Path

import pytest

from app.fund_policy.outcome_fx_policy import EXPECTED_BINDINGS as V1_BINDINGS
from app.fund_policy.outcome_fx_policy_v2 import (
    DEFAULT_POLICY_PATH,
    EXPECTED_BINDINGS,
    EXPECTED_CANONICAL_SHA256,
    EXPECTED_FILE_SHA256,
    SOURCE_REGISTRY_HASH,
    load_and_validate_outcome_fx_policy_v2,
    select_revision_from_verified_manifest_rows,
    validate_outcome_fx_policy_v2,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _policy() -> dict:
    return json.loads(DEFAULT_POLICY_PATH.read_text())


def _copy_bindings(root: Path) -> None:
    paths = {path for path, _ in EXPECTED_BINDINGS.values()}
    paths.update(path for path, _ in V1_BINDINGS.values())
    for relative in paths:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, target)


def _row(**changes) -> dict:
    row = {
        "research_profile_id": "account_independent_v1",
        "source_registry_hash": SOURCE_REGISTRY_HASH,
        "source_id": "fred_alfred",
        "series_id": "DEXUSEU",
        "observation_date": "2025-12-31",
        "available_at": "2026-01-02T12:00:00+00:00",
        "retrieved_at": "2026-01-03T12:00:00+00:00",
        "release_id": "17",
        "revision_id": "DEXUSEU:2025-12-31:2026-01-02",
        "value": "1.04",
        "source_payload_hash": "1" * 64,
    }
    row.update(changes)
    return row


def test_exact_policy_file_and_repository_validate() -> None:
    assert hashlib.sha256(DEFAULT_POLICY_PATH.read_bytes()).hexdigest() == EXPECTED_FILE_SHA256
    result = load_and_validate_outcome_fx_policy_v2()
    assert result["valid"] is True
    assert result["repository_bindings_verified"] is True
    assert result["content_hash"] == EXPECTED_CANONICAL_SHA256
    assert result["outcome_value_access_authorized"] is False
    assert result["historical_PIT_input_authorized"] is False


def test_governance_entry_points_have_no_binding_bypass() -> None:
    assert "verify_repository_bindings" not in inspect.signature(validate_outcome_fx_policy_v2).parameters
    assert "verify_repository_bindings" not in inspect.signature(load_and_validate_outcome_fx_policy_v2).parameters


@pytest.mark.parametrize("binding", tuple(EXPECTED_BINDINGS))
def test_each_missing_or_mutated_repository_binding_fails(tmp_path: Path, binding: str) -> None:
    _copy_bindings(tmp_path)
    path = tmp_path / EXPECTED_BINDINGS[binding][0]
    path.unlink()
    with pytest.raises(ValueError, match="repository binding missing or changed"):
        validate_outcome_fx_policy_v2(_policy(), repo_root=tmp_path)
    _copy_bindings(tmp_path)
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="repository binding missing or changed"):
        validate_outcome_fx_policy_v2(_policy(), repo_root=tmp_path)


def test_loader_rejects_substitute_path(tmp_path: Path) -> None:
    substitute = tmp_path / DEFAULT_POLICY_PATH.name
    substitute.write_bytes(DEFAULT_POLICY_PATH.read_bytes())
    with pytest.raises(ValueError, match="exact v2 policy path"):
        load_and_validate_outcome_fx_policy_v2(substitute)


def test_quote_direction_level_and_return_formulas_are_independently_equivalent() -> None:
    policy = _policy()["preserved_v1_policy"]
    assert policy["quote_convention"] == "USD_per_EUR"
    usd_0, usd_1, fx_0, fx_1 = 100.0, 112.0, 1.25, 1.20
    eur_level_0, eur_level_1 = usd_0 / fx_0, usd_1 / fx_1
    usd_return, fx_return = usd_1 / usd_0 - 1, fx_1 / fx_0 - 1
    translated_return = (1 + usd_return) / (1 + fx_return) - 1
    assert translated_return == pytest.approx(eur_level_1 / eur_level_0 - 1)


def test_latest_available_then_revision_is_selected_with_exact_proof() -> None:
    older = _row(available_at="2025-12-31T12:00:00+00:00", revision_id="r1", value="1.01")
    latest = _row(revision_id="r2", source_payload_hash="2" * 64)
    result = select_revision_from_verified_manifest_rows(
        [latest, older], observation_date="2025-12-31"
    )
    assert result["candidate_count"] == 2
    assert result["winning_rank_count"] == 1
    assert result["selected_revision_id"] == "r2"
    assert result["selected_source_payload_hash"] == "2" * 64


def test_semantic_duplicates_choose_minimum_retrieval_time() -> None:
    later = _row(retrieved_at="2026-01-04T12:00:00+00:00")
    earlier = _row(retrieved_at="2026-01-03T12:00:00+00:00")
    result = select_revision_from_verified_manifest_rows(
        [later, earlier], observation_date="2025-12-31"
    )
    assert result["winning_rank_count"] == 2
    assert result["selected_retrieved_at"] == earlier["retrieved_at"]


def test_ambiguous_winning_revision_abstains() -> None:
    left = _row(value="1.04", source_payload_hash="1" * 64)
    right = _row(value="1.05", source_payload_hash="2" * 64)
    with pytest.raises(ValueError, match="ambiguous FX revisions"):
        select_revision_from_verified_manifest_rows(
            [left, right], observation_date="2025-12-31"
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": "substitute"},
        {"source_registry_hash": "0" * 64},
        {"series_id": "OTHER"},
        {"observation_date": "2025-12-30"},
        {"available_at": "2026-08-07T00:00:00+00:00"},
        {"retrieved_at": "2026-08-07T00:00:00+00:00"},
        {"revision_id": ""},
        {"source_payload_hash": "invalid"},
    ],
)
def test_revision_scope_and_cutoff_attacks_fail(changes: dict) -> None:
    with pytest.raises(ValueError):
        select_revision_from_verified_manifest_rows(
            [_row(**changes)], observation_date="2025-12-31"
        )


@pytest.mark.parametrize("authority", tuple(_policy()["authority"]))
def test_each_authority_opening_fails(authority: str) -> None:
    payload = copy.deepcopy(_policy())
    payload["authority"][authority] = True
    with pytest.raises(ValueError):
        validate_outcome_fx_policy_v2(payload)


def test_PIT_role_or_source_chain_substitution_fails() -> None:
    payload = copy.deepcopy(_policy())
    payload["deterministic_revision_selection"]["historically_known_PIT_feature_use"] = True
    with pytest.raises(ValueError):
        validate_outcome_fx_policy_v2(payload)
    payload = copy.deepcopy(_policy())
    payload["source_chain"]["sealed_manifest_hash"] = "0" * 64
    with pytest.raises(ValueError):
        validate_outcome_fx_policy_v2(payload)
