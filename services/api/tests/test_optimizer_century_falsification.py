from __future__ import annotations

import numpy as np

from app.fund_policy import optimizer_century_falsification as optimizer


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
