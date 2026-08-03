from __future__ import annotations

import math

import pytest

from app.fund_policy import (
    TournamentCandidate,
    TournamentConfig,
    default_candidates,
    run_tournament,
)
from app.fund_policy.tournament import _valid_return_values


def _months(count: int = 240) -> list[str]:
    result = []
    year, month = 2006, 1
    for _ in range(count):
        result.append(f"{year}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return result


def _panel(count: int = 240) -> dict[str, dict[str, float]]:
    months = _months(count)
    assets = {
        "global_equity": (0.006, 0.035),
        "short_treasury": (0.002, 0.002),
        "intermediate_treasury": (0.003, 0.012),
        "long_treasury": (0.003, 0.025),
        "aggregate_bonds": (0.0035, 0.009),
        "gold": (0.004, 0.025),
        "commodities": (0.0025, 0.03),
    }
    return {
        asset: {
            month: mean + amplitude * math.sin((index + offset) / 7.0)
            for index, month in enumerate(months)
        }
        for offset, (asset, (mean, amplitude)) in enumerate(assets.items())
    }


def test_default_candidates_are_frozen_valid_allocations():
    candidates = default_candidates()
    assert len(candidates) == 6
    assert len({candidate.candidate_id for candidate in candidates}) == 6
    for candidate in candidates:
        assert sum(candidate.weights.values()) == pytest.approx(1.0)
        assert all(weight >= 0 for weight in candidate.weights.values())


def test_tournament_ranks_but_refuses_empirical_selection_when_evidence_is_incomplete():
    months = _months()
    result = run_tournament(
        _panel(),
        inflation_returns={month: 0.002 for month in months},
        regime_labels={month: f"regime_{index // 48}" for index, month in enumerate(months)},
        evidence={
            "exact_policy_sleeves_covered": False,
            "starting_portfolio_returns_covered": False,
            "candidate_set_preregistered_before_evaluation": False,
        },
    )

    assert result["status"] == "provisional_ranking"
    assert result["selection_authorized"] is False
    assert len(result["rankings"]) == 6
    assert [row["rank"] for row in result["rankings"]] == [1, 2, 3, 4, 5, 6]
    assert "exact_policy_sleeves_not_covered" in result["evidence_gaps"]
    assert result["execution"]["orders_generated"] is False


def test_missing_asset_data_fails_closed_without_partial_candidate_comparison():
    panel = _panel()
    del panel["commodities"]
    result = run_tournament(panel)

    assert result["status"] == "blocked_insufficient_evidence"
    assert result["rankings"] == []
    assert "commodities" in result["coverage"]["missing_assets"]


def test_invalid_candidate_weights_are_rejected():
    bad = TournamentCandidate("bad", "Bad", {"global_equity": 0.9}, "Invalid")
    good = TournamentCandidate("good", "Good", {"global_equity": 1.0}, "Valid")
    with pytest.raises(ValueError, match="sum to 100%"):
        run_tournament(_panel(), candidates=(bad, good))


@pytest.mark.parametrize("weight", [float("nan"), float("inf"), True])
def test_nonfinite_or_boolean_candidate_weights_are_rejected(weight):
    bad = TournamentCandidate("bad", "Bad", {"global_equity": weight}, "Invalid", True)
    good = TournamentCandidate("good", "Good", {"global_equity": 1.0}, "Valid")

    with pytest.raises(ValueError, match="invalid weights"):
        run_tournament(_panel(), candidates=(bad, good))


def test_complete_synthetic_evidence_still_requires_a_materially_dominant_exact_winner():
    candidates = (
        TournamentCandidate("exact", "Exact", {"short_treasury": 1.0}, "Stable", True),
        TournamentCandidate("peer", "Peer", {"aggregate_bonds": 1.0}, "Peer"),
    )
    months = _months()
    result = run_tournament(
        _panel(),
        candidates=candidates,
        inflation_returns={month: 0.002 for month in months},
        regime_labels={month: f"regime_{index // 48}" for index, month in enumerate(months)},
        evidence={
            "exact_policy_sleeves_covered": True,
            "starting_portfolio_returns_covered": True,
            "candidate_set_preregistered_before_evaluation": True,
        },
        config=TournamentConfig(dominance_margin=1.0),
    )

    assert result["selection_authorized"] is False
    assert "leader_does_not_clear_predeclared_dominance_margin" in result["evidence_gaps"]


def test_boolean_hurdle_attestations_cannot_replace_return_series():
    months = _months()
    result = run_tournament(
        _panel(),
        inflation_returns={month: 0.0 for month in months},
        regime_labels={month: f"regime_{index // 48}" for index, month in enumerate(months)},
        evidence={
            "exact_policy_sleeves_covered": True,
            "starting_portfolio_returns_covered": True,
            "candidate_set_preregistered_before_evaluation": True,
            "after_tax_returns_covered": True,
            "policy_currency_returns_covered": True,
            "exact_cash_hurdle_covered": True,
            "exact_inflation_hurdle_covered": True,
        },
    )

    assert result["selection_authorized"] is False
    assert "after_tax_policy_currency_candidate_returns_unavailable" in result["evidence_gaps"]
    assert "exact_cash_hurdle_returns_unavailable" in result["evidence_gaps"]
    assert "exact_policy_inflation_returns_unavailable" in result["evidence_gaps"]
    assert "valid_complete_market_cycle_windows_unavailable" in result["evidence_gaps"]
    assert "versioned_hurdle_evidence_manifest_unavailable" in result["evidence_gaps"]


def test_actual_hurdle_series_drive_selection_qualification():
    candidates = (
        TournamentCandidate("exact", "Exact", {"short_treasury": 1.0}, "Strong", True),
        TournamentCandidate("peer", "Peer", {"aggregate_bonds": 1.0}, "Peer"),
    )
    months = _months()
    common = {
        "candidates": candidates,
        "inflation_returns": {month: 0.0 for month in months},
        "regime_labels": {month: f"regime_{index // 48}" for index, month in enumerate(months)},
        "evidence": {
            "exact_policy_sleeves_covered": True,
            "starting_portfolio_returns_covered": True,
            "candidate_set_preregistered_before_evaluation": True,
        },
        "cash_hurdle_returns": {month: 0.0 for month in months},
        "policy_inflation_returns": {month: 0.0 for month in months},
        "complete_cycle_windows": (
            {"label": "cycle_1", "start": months[0], "end": months[119], "source": "synthetic"},
            {"label": "cycle_2", "start": months[120], "end": months[-1], "source": "synthetic"},
        ),
        "hurdle_evidence_manifest": {
            "version": "synthetic-v1",
            "policy_currency": "EUR",
            "tax_method": "synthetic_after_tax",
            "cash_series": "synthetic_cash",
            "inflation_series": "synthetic_inflation",
        },
    }
    passing = run_tournament(
        _panel(),
        candidate_after_tax_policy_currency_returns={
            "exact": {month: 0.01 for month in months},
            "peer": {month: 0.003 for month in months},
        },
        **common,
    )
    failing = run_tournament(
        _panel(),
        candidate_after_tax_policy_currency_returns={
            "exact": {month: 0.0 for month in months},
            "peer": {month: -0.001 for month in months},
        },
        **common,
    )

    assert passing["candidate_clears_model_gates"] is True
    assert passing["selection_authorized"] is False
    assert passing["owner_approval_required"] is True
    assert passing["rankings"][0]["mandate_hurdles"]["passed"] is True
    assert failing["selection_authorized"] is False
    assert "leader_fails_or_lacks_mandate_hurdles" in failing["evidence_gaps"]


def test_invalid_cycles_empty_lineage_and_invalid_returns_fail_closed():
    candidates = (
        TournamentCandidate("exact", "Exact", {"short_treasury": 1.0}, "Strong", True),
        TournamentCandidate("peer", "Peer", {"aggregate_bonds": 1.0}, "Peer"),
    )
    months = _months()
    after_tax = {
        "exact": {month: 0.01 for month in months},
        "peer": {month: 0.003 for month in months},
    }
    after_tax["exact"][months[0]] = float("nan")
    cash = {month: 0.0 for month in months}
    cash[months[1]] = -1.0
    result = run_tournament(
        _panel(),
        candidates=candidates,
        inflation_returns={month: 0.0 for month in months},
        regime_labels={month: f"regime_{index // 48}" for index, month in enumerate(months)},
        evidence={
            "exact_policy_sleeves_covered": True,
            "starting_portfolio_returns_covered": True,
            "candidate_set_preregistered_before_evaluation": True,
        },
        candidate_after_tax_policy_currency_returns=after_tax,
        cash_hurdle_returns=cash,
        policy_inflation_returns={month: 0.0 for month in months},
        complete_cycle_windows=(
            {"label": "bad", "start": "1900-01", "end": "1901-01", "source": ""},
        ),
        hurdle_evidence_manifest={
            "version": "",
            "policy_currency": "EUR",
            "tax_method": "",
            "cash_series": "",
            "inflation_series": "",
        },
    )

    assert result["candidate_clears_model_gates"] is False
    assert "invalid_after_tax_policy_currency_returns" in result["evidence_gaps"]
    assert "invalid_cash_hurdle_returns" in result["evidence_gaps"]
    assert "valid_complete_market_cycle_windows_unavailable" in result["evidence_gaps"]
    assert "versioned_hurdle_evidence_manifest_unavailable" in result["evidence_gaps"]


def test_sparse_monthly_calendar_fails_closed():
    panel = _panel()
    missing_month = _months()[100]
    for series in panel.values():
        del series[missing_month]

    result = run_tournament(panel)

    assert result["candidate_clears_model_gates"] is False
    assert "common_monthly_calendar_not_contiguous" in result["evidence_gaps"]


@pytest.mark.parametrize("invalid_value", [float("nan"), float("inf"), True, "bad", -1.0])
def test_invalid_legacy_inflation_series_cannot_clear_model_gates(invalid_value):
    months = _months()
    inflation = {month: 0.0 for month in months}
    inflation[months[0]] = invalid_value

    result = run_tournament(_panel(), inflation_returns=inflation)

    assert result["candidate_clears_model_gates"] is False
    assert "invalid_point_in_time_inflation_returns" in result["evidence_gaps"]


@pytest.mark.parametrize("invalid_value", [True, "bad", None, float("nan"), float("inf"), -1.0])
def test_shared_return_validator_fails_closed_for_arbitrary_series_inputs(invalid_value):
    assert _valid_return_values([0.01, invalid_value]) is False


@pytest.mark.parametrize(
    "invalid_value",
    [True, "bad", None, float("nan"), float("inf"), -1.0, -1.1],
)
def test_invalid_asset_observations_block_before_simulation(invalid_value):
    panel = _panel()
    first_month = _months()[0]
    panel["global_equity"][first_month] = invalid_value

    result = run_tournament(panel)

    assert result["status"] == "blocked_insufficient_evidence"
    assert result["candidate_clears_model_gates"] is False
    assert result["rankings"] == []
    assert "invalid_asset_return_values" in result["evidence_gaps"]
