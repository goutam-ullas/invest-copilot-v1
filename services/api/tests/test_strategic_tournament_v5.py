from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v5 import (
    CANONICAL_FILE_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV5ValidationError,
    generated_schedules,
    load_canonical_preregistration,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document() -> dict:
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_canonical_contract_and_bindings_validate():
    path = REPO_ROOT / PREREGISTRATION_PATH
    assert hashlib.sha256(path.read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert validate_preregistration(repo_root=REPO_ROOT) == json.loads(path.read_text())
    validate_bound_files(_document(), repo_root=REPO_ROOT)


def test_exact_registry_and_fixed_weights():
    registry = _document()["seven_family_registry"]
    assert registry["configuration_counts"] == [2, 2, 4, 4, 1, 16, 16]
    assert registry["total_configurations"] == 45
    assert registry["fixed_policy_weights_in_sleeve_order"]["diversified_growth"] == [0.1, 0.05, 0.4, 0.1, 0.15, 0.2]


def test_outer_and_final_schedules_are_generated_only_by_fold_v4():
    outer, final = generated_schedules(_document())
    assert [fold["outer_validation_return_interval"] for fold in outer["folds"]] == [[76, 88], [88, 100], [100, 112], [112, 124], [124, 136]]
    assert [fold["outer_validation_return_interval"] for fold in final["folds"]] == [[134, 140], [140, 146]]
    assert outer["champion_freeze_boundary"] == final["champion_freeze_boundary"] == 146
    assert outer["holdout_return_cell_interval"] == final["holdout_return_cell_interval"] == [146, 182]


def test_holdout_anchors_and_maturity_are_exact():
    holdout = _document()["holdout_policy"]
    assert holdout["quarterly_anchor_indices"] == list(range(146, 182, 3))
    assert holdout["quarterly_anchor_month_ends"][0] == "2023-08-31"
    assert holdout["quarterly_anchor_month_ends"][-1] == "2026-05-31"
    assert holdout["unmatured_current_or_future_returns_permitted"] is False
    assert holdout["real_holdout_access_authorized"] is False


def test_inference_and_every_real_or_operational_authority_remain_closed():
    document = _document()
    assert document["inference"]["RC_or_SPA_executable_in_this_bundle"] is False
    assert document["inference"]["p_value_or_power_claim_authorized"] is False
    assert document["authority"]["synthetic_kernel_testing_authorized"] is True
    assert all(value is False for key, value in document["authority"].items() if key != "synthetic_kernel_testing_authorized")
    assert all(value is False for value in document["unresolved_gates"].values())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(status="accepted"),
        lambda d: d.update(purpose="trade"),
        lambda d: d["seven_family_registry"].update(total_configurations=44),
        lambda d: d["seven_family_registry"]["fixed_policy_weights_in_sleeve_order"].update(diversified_growth=[0, 0, 1, 0, 0, 0]),
        lambda d: d["mathematical_programs"].update(no_solver_substitution=False),
        lambda d: d["deterministic_numerics"].update(failure="manual_fallback"),
        lambda d: d["path_accounting"].update(one_way_cost_rate=0.0),
        lambda d: d["generated_calendars"].update(manual_fold_or_final_schedule_permitted=True),
        lambda d: d["selection_and_executor"].update(bootstrap_requirement="resample_precomputed_paths"),
        lambda d: d["stress_application"].update(when="never"),
        lambda d: d["holdout_policy"].update(unmatured_current_or_future_returns_permitted=True),
        lambda d: d["inference"].update(p_value_or_power_claim_authorized=True),
        lambda d: d["unresolved_gates"].update(power_passed=True),
        lambda d: d["authority"].update(real_source_or_outcome_access_authorized=True),
        lambda d: d["authority"].update(allocation_authorized=True),
        lambda d: d["authority"].update(trades_authorized=True),
    ],
)
def test_semantic_mutations_fail_even_after_file_hash_rebind(mutation):
    document = copy.deepcopy(_document())
    mutation(document)
    with pytest.raises(StrategicTournamentV5ValidationError):
        validate_preregistration_semantics(document)


def test_no_real_execution_or_inference_surface_in_validator():
    import app.fund_policy.strategic_tournament_v5 as module

    for name in ("load_outcomes", "run_backtest", "run_power", "reality_check", "select_winner", "allocate", "trade"):
        assert not hasattr(module, name)
