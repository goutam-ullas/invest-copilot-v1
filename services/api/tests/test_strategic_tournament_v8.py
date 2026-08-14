from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v8 import (
    CANONICAL_FILE_SHA256,
    EXPECTED_KERNEL_SHA256,
    EXPECTED_RUNTIME_SEMANTICS_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV8ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
    validate_runtime_closure,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document() -> dict:
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_exact_v8_bundle_and_exact_v7_review_binding_validate():
    document = validate_preregistration(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / PREREGISTRATION_PATH).read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert hashlib.sha256((REPO_ROOT / document["runtime_closure"]["kernel_path"]).read_bytes()).hexdigest() == EXPECTED_KERNEL_SHA256
    assert document["bindings"]["binding_v7_independent_review"]["sha256"] == "cc199f005a8077207c4770f8c1f0e1e0e926a968af7d44e24b0e942811be5e08"
    validate_bound_files(document, repo_root=REPO_ROOT)


def test_runtime_manifest_and_internal_scheduler_validate():
    from app.fund_policy.strategic_tournament_kernel_v8 import runtime_semantics_sha256

    assert runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256
    validate_runtime_closure(_document())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(status="accepted"),
        lambda d: d["research_boundary"].update(real_outcomes_accessed=True),
        lambda d: d["internal_schedule_integrity"].update(imported_scheduler_or_helper_dependency=True),
        lambda d: d["complete_replay_digest"].update(identity_only_digest_permitted=True),
        lambda d: d["projection_certificate_integrity"].update(fabricated_zero_iterations_or_residuals_permitted=True),
        lambda d: d["full_and_compact_equivalence"].update(compact_worker_calls_full_executor=False),
        lambda d: d["benchmark_contract"].update(calibration_practicality_claim=True),
        lambda d: d["calendar_blocker"].update(current_execution_authorized=True),
        lambda d: d["runtime_closure"].update(bundle_hash_closed=False),
        lambda d: d["unresolved_gates"].update(v8_independent_review_passed=True),
        lambda d: d["authority"].update(real_source_or_outcome_access_authorized=True),
        lambda d: d["authority"].update(trades_authorized=True),
    ],
)
def test_semantic_mutations_fail_closed(mutation):
    document = copy.deepcopy(_document())
    mutation(document)
    with pytest.raises(StrategicTournamentV8ValidationError):
        validate_preregistration_semantics(document)


def test_no_outcome_inference_calibration_or_trading_surface():
    import app.fund_policy.strategic_tournament_v8 as module

    for name in ("load_outcomes", "run_backtest", "run_power", "run_inference", "allocate", "order", "trade"):
        assert not hasattr(module, name)
