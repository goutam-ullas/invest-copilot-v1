from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v6 import (
    CANONICAL_FILE_SHA256,
    EXPECTED_KERNEL_SHA256,
    EXPECTED_RUNTIME_SEMANTICS_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV6ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
    validate_runtime_closure,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document() -> dict:
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_exact_canonical_bundle_and_v5_review_binding_validate():
    document = validate_preregistration(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / PREREGISTRATION_PATH).read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert hashlib.sha256((REPO_ROOT / document["runtime_closure"]["kernel_path"]).read_bytes()).hexdigest() == EXPECTED_KERNEL_SHA256
    binding = document["bindings"]["binding_v5_independent_review"]
    assert binding["sha256"] == "f616c38b549282010faa6d060dd0e82e80c5ea7cb0243a53fadd4b7b0ab9195b"
    validate_bound_files(document, repo_root=REPO_ROOT)


def test_runtime_manifest_is_hash_closed_and_semantically_cross_checked():
    from app.fund_policy.strategic_tournament_kernel_v6 import runtime_semantics_sha256

    assert runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256
    validate_runtime_closure(_document())


def test_runtime_constant_mutation_fails_even_without_editing_json(monkeypatch):
    import app.fund_policy.strategic_tournament_kernel_v6 as kernel

    monkeypatch.setattr(kernel, "ONE_WAY_COST_RATE", 0.0)
    with pytest.raises(StrategicTournamentV6ValidationError, match="runtime semantic manifest drifted"):
        validate_runtime_closure(_document())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(status="accepted"),
        lambda d: d["research_boundary"].update(real_outcomes_accessed=True),
        lambda d: d["calendar_contract"].update(arbitrary_or_manual_schedules_permitted=True),
        lambda d: d["calendar_contract"].update(current_snapshot_executable=True),
        lambda d: d["universe_and_registry"].update(total_configurations=44),
        lambda d: d["projection_and_gates"].update(projection_tolerance=1e-3),
        lambda d: d["path_accounting"].update(one_way_cost_rate=0.0),
        lambda d: d["selection_and_failure_semantics"].update(family_freeze="all_families"),
        lambda d: d["ledger_contract"].update(retain_all_inner_candidates=False),
        lambda d: d["batch_api"].update(calibration_feasibility_claim=True),
        lambda d: d["unresolved_gates"].update(v6_independent_review_passed=True),
        lambda d: d["authority"].update(inference_or_power_authorized=True),
        lambda d: d["authority"].update(allocation_authorized=True),
        lambda d: d["authority"].update(trades_authorized=True),
    ],
)
def test_semantic_mutations_fail_closed(mutation):
    document = copy.deepcopy(_document())
    mutation(document)
    with pytest.raises(StrategicTournamentV6ValidationError):
        validate_preregistration_semantics(document)


def test_no_outcome_inference_allocation_or_trading_surface():
    import app.fund_policy.strategic_tournament_v6 as module

    for name in ("load_outcomes", "run_backtest", "run_power", "run_inference", "allocate", "order", "trade"):
        assert not hasattr(module, name)
