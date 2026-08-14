from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v7 import (
    CANONICAL_FILE_SHA256,
    EXPECTED_KERNEL_SHA256,
    EXPECTED_RUNTIME_SEMANTICS_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV7ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
    validate_runtime_closure,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document() -> dict:
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_exact_v7_bundle_and_exact_v6_review_binding_validate():
    document = validate_preregistration(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / PREREGISTRATION_PATH).read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert hashlib.sha256((REPO_ROOT / document["runtime_closure"]["kernel_path"]).read_bytes()).hexdigest() == EXPECTED_KERNEL_SHA256
    assert document["bindings"]["binding_v6_independent_review"]["sha256"] == "9f0afbc554cbd20f6360ff96cc5aa37e5c7bca6f6ddc8f898a1e5c2e382c1340"
    validate_bound_files(document, repo_root=REPO_ROOT)


def test_runtime_manifest_and_imported_fold_scheduler_are_closed():
    from app.fund_policy.strategic_tournament_kernel_v7 import runtime_semantics_sha256

    assert runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256
    validate_runtime_closure(_document())


def test_runtime_constant_mutation_fails(monkeypatch):
    import app.fund_policy.strategic_tournament_kernel_v7 as kernel

    monkeypatch.setattr(kernel, "PROJECTION_CORRECTION_TOLERANCE", 1e-3)
    with pytest.raises(StrategicTournamentV7ValidationError, match="runtime semantic manifest drifted"):
        validate_runtime_closure(_document())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(status="accepted"),
        lambda d: d["research_boundary"].update(real_outcomes_accessed=True),
        lambda d: d["calendar_and_runtime_authentication"].update(in_memory_callable_substitution_permitted=True),
        lambda d: d["calendar_feasibility"].update(blocker_preserved=False),
        lambda d: d["projection_contract"].update(premature_primal_only_or_iterate_only_stopping_permitted=True),
        lambda d: d["selection_and_ledger_correction"].update(failed_nonselected_candidate_marked_valid=True),
        lambda d: d["batch_failure_contract"].update(string_or_nonconvertible_matrix_escapes_non_fail_fast=True),
        lambda d: d["calibration_oriented_path"].update(full_calibration_feasibility_claim=True),
        lambda d: d["runtime_closure"].update(fold_v4_module_and_callable_hashes_bound=False),
        lambda d: d["unresolved_gates"].update(v7_independent_review_passed=True),
        lambda d: d["authority"].update(real_source_or_outcome_access_authorized=True),
        lambda d: d["authority"].update(trades_authorized=True),
    ],
)
def test_semantic_mutations_fail_closed(mutation):
    document = copy.deepcopy(_document())
    mutation(document)
    with pytest.raises(StrategicTournamentV7ValidationError):
        validate_preregistration_semantics(document)


def test_no_outcome_inference_allocation_or_trading_surface():
    import app.fund_policy.strategic_tournament_v7 as module

    for name in ("load_outcomes", "run_backtest", "run_power", "run_inference", "allocate", "order", "trade"):
        assert not hasattr(module, name)
