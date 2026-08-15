from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from app.fund_policy import optimizer_century_falsification as optimizer
from scripts import run_optimizer_century_falsification as runner


def test_grid_is_long_only_and_fully_invested():
    grid = optimizer.grid_weights()
    assert len(grid) == 5151
    assert all(min(weights) >= 0 and abs(sum(weights) - 1) < 1e-12 for weights in grid)


def test_choice_respects_risk_band_and_is_deterministic():
    rng = np.random.default_rng(7)
    training = rng.normal([0.06, 0.025, 0.01], [0.18, 0.08, 0.02], size=(60, 3))
    first = optimizer.choose_weights(training, 0.10, (0.5, 0.3, 0.2))
    second = optimizer.choose_weights(training, 0.10, (0.5, 0.3, 0.2))
    assert first == second
    assert first is not None and abs(sum(first) - 1) < 1e-12


def test_full_run_is_terminal_and_has_no_portfolio_authority():
    rng = np.random.default_rng(17)
    rows = []
    for year in range(1881, 2021):
        values = rng.normal([0.055, 0.022, 0.008], [0.18, 0.08, 0.02])
        rows.append({"year": year, "real_assets": tuple(values)})
    result = optimizer.run_falsification(rows)
    assert result["status"] == "TERMINAL_QUESTION_RETIRED"
    assert len(result["folds"]) == 11
    assert all(row["training_year_count"] == 29 + 10 * index for index, row in enumerate(result["folds"]))
    complete = next(value for value in result["folds"][0]["points"].values() if value["status"] == "complete")
    assert set(complete["static_ladder"]) == set(optimizer.TARGETS)
    assert complete["optimized_terminal_real_wealth"] > 0
    assert complete["boundary_turnover"] >= 0
    assert result["authority"]["allocation"] is False
    assert result["authority"]["trades"] is False


def test_infeasible_point_never_receives_eleven_fold_power(monkeypatch):
    monkeypatch.setattr(optimizer, "choose_weights", lambda *_args, **_kwargs: None)
    rows = [{"year": year, "real_assets": (0.05, 0.02, 0.01)} for year in range(1881, 2021)]
    result = optimizer.run_falsification(rows)
    assert result["conclusion"] == "FALSIFIED_FEASIBILITY"
    assert set(result["point_decisions"].values()) == {"INCONCLUSIVE_INFEASIBLE"}


def test_runner_binds_every_direct_outcome_semantic_dependency():
    assert {
        "services/api/app/fund_policy/d4g_global_composite.py",
        "services/api/app/fund_policy/d4_v6_deep_history.py",
        "services/api/app/fund_policy/d4g_global_feasibility.py",
    } <= set(runner.BOUND_FILES)


def test_git_binding_rejects_dirty_research_bundle(monkeypatch):
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout=" M reviewed-file.py\n"),
    )
    with pytest.raises(RuntimeError, match="not committed"):
        runner._git_bound_hashes()


def test_publish_once_is_exclusive(tmp_path):
    path = tmp_path / "artifact.json"
    runner._publish_once(path, {"status": "first"})
    with pytest.raises(FileExistsError):
        runner._publish_once(path, {"status": "second"})
    assert json.loads(path.read_text())["status"] == "first"


def test_consumed_attempt_is_rejected_before_source_access(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text("{}\n")
    monkeypatch.setattr(runner, "STATE", state)
    monkeypatch.setattr(runner, "OUTPUT", tmp_path / "result.json")
    monkeypatch.setattr(runner, "_git_bound_hashes", lambda: {"reviewed": "a" * 64})
    with pytest.raises(RuntimeError, match="already consumed"):
        runner.main()
    assert not runner.OUTPUT.exists()


def test_failed_attempt_consumes_marker_and_publishes_sanitized_terminal_result(tmp_path, monkeypatch):
    source = tmp_path / "source.dta"
    source.write_bytes(b"wrong source bytes")
    monkeypatch.setattr(runner, "SOURCE", source)
    monkeypatch.setattr(runner, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(runner, "OUTPUT", tmp_path / "result.json")
    monkeypatch.setattr(runner, "_git_bound_hashes", lambda: {"reviewed": "a" * 64})
    runner.main()
    state = json.loads(runner.STATE.read_text())
    result = json.loads(runner.OUTPUT.read_text())
    assert state["status"] == "STARTED_ATTEMPT_CONSUMED"
    assert result["status"] == "TERMINAL_FAILED_QUESTION_RETIRED"
    assert result["reason_code"] == "RuntimeError"
    assert "wrong source bytes" not in runner.OUTPUT.read_text()
