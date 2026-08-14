from __future__ import annotations

import copy
import hashlib
import inspect
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v9 import (
    CANONICAL_FILE_SHA256,
    EXPECTED_KERNEL_SHA256,
    EXPECTED_RUNTIME_SEMANTICS_SHA256,
    EXPECTED_SCHEDULE_REGISTRY_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV9ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
    validate_runtime_closure,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document():
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_exact_v9_bundle_and_exact_v8_review_binding_validate():
    document = validate_preregistration(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / PREREGISTRATION_PATH).read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert document["bindings"]["binding_v8_independent_review"]["sha256"] == (
        "d987a551be46c471caeb19a1283edc489780737082ac6d834771e7904801c0b6"
    )
    assert document["runtime_closure"]["kernel_sha256"] == EXPECTED_KERNEL_SHA256
    validate_bound_files(document, repo_root=REPO_ROOT)


def test_runtime_manifest_binds_data_registry_and_no_scheduler_callable():
    import app.fund_policy.strategic_tournament_kernel_v9 as kernel

    document = _document()
    assert kernel.runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256
    assert kernel.SCHEDULE_REGISTRY_SECTION_SHA256 == EXPECTED_SCHEDULE_REGISTRY_SHA256
    validate_runtime_closure(document)
    source = inspect.getsource(kernel)
    assert "def _internal_strategic_schedules" not in source
    assert "generated_authenticated_schedules" not in source
    assert "verify_internal_scheduler_runtime" not in source
    assert "eval(" not in source and "exec(" not in source


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d["canonical_schedule_registry"].update(arbitrary_caller_schedule_permitted=True),
        lambda d: d["canonical_schedule_registry"].update(future_N_policy="accept_any_N"),
        lambda d: d["canonical_schedule_registry"]["entries"][0].update(n_returns=173),
        lambda d: d["canonical_schedule_registry"]["entries"][0]["schedule"]["outer"].update(
            holdout_return_cell_interval=[135, 172]
        ),
        lambda d: d["calendar_blocker"].update(current_execution_authorized=True),
        lambda d: d["unresolved_gates"].update(v9_independent_review_passed=True),
        lambda d: d["authority"].update(allocation_authorized=True),
        lambda d: d["bindings"]["binding_v8_independent_review"].update(sha256="0" * 64),
    ],
)
def test_semantic_mutations_fail_closed(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicTournamentV9ValidationError):
        validate_preregistration_semantics(document)


def test_canonical_schedule_is_exact_fold_v4_data():
    entry = _document()["canonical_schedule_registry"]["entries"][0]
    schedule = entry["schedule"]
    assert entry["schedule_sha256"] == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    assert len(schedule["outer"]["folds"]) == 5
    assert len(schedule["final"]["folds"]) == 2
    assert schedule["outer"]["folds"][0]["outer_validation_return_interval"] == [76, 88]
    assert schedule["outer"]["folds"][-1]["outer_validation_return_interval"] == [124, 136]
    assert schedule["outer"]["holdout_return_cell_interval"] == [136, 172]
