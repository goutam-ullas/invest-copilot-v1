from __future__ import annotations

import dataclasses
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app.fund_policy import active_overlay_executor_v2 as policy


ANCHOR_ID = "F2_balanced_45_equity"


def _month_ends(count: int, start_year: int = 2024, start_month: int = 1) -> list[date]:
    values = []
    year, month = start_year, start_month
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
    return values


def _observations(equity_returns: list[float]) -> list[policy.MonthlyInput]:
    rows = []
    for index, month_end in enumerate(_month_ends(len(equity_returns))):
        alternating = 0.006 if index % 2 == 0 else -0.004
        returns = {
            "global_public_equity": equity_returns[index],
            "eur_high_quality_nominal_bonds": alternating,
            "global_inflation_linked_bonds_eur_hedged": alternating * 0.8,
            "gold": -alternating * 0.7,
            "broad_commodities": alternating * 1.2,
            "eur_cash_and_short_sovereigns": 0.001,
        }
        complete = datetime(month_end.year, month_end.month, month_end.day, 20, tzinfo=timezone.utc)
        rows.append(policy.MonthlyInput(month_end, complete, complete + timedelta(hours=1), returns))
    return rows


def _execute(rows: list[policy.MonthlyInput], source: policy.SourceIdentity = policy.SOURCE_IDENTITY, anchor_id: str = ANCHOR_ID) -> policy.ExecutionResult:
    return policy.execute(rows, anchor_id=anchor_id, source_identity=source)


def test_repository_prereg_is_exact_synthetic_only_and_has_no_real_or_capital_authority():
    assert policy.load_and_validate() == {
        "valid": True,
        "synthetic_only": True,
        "anchor_count": 5,
        "real_outcome_access_authorized": False,
        "capital_authority": False,
    }
    assert all(value is False for value in dataclasses.asdict(policy.AUTHORITY_IDENTITY).values())


@pytest.mark.parametrize(
    "source",
    [
        dataclasses.replace(policy.SOURCE_IDENTITY, dataset_kind="real_outcome"),
        dataclasses.replace(policy.SOURCE_IDENTITY, dataset_kind="unlabelled"),
        dataclasses.replace(policy.SOURCE_IDENTITY, dataset_id="caller_fixture"),
        dataclasses.replace(policy.SOURCE_IDENTITY, source_lineage_id="caller_lineage"),
        dataclasses.replace(policy.SOURCE_IDENTITY, source_lineage_sha256="0" * 64),
    ],
)
def test_real_unlabelled_or_wrong_lineage_source_fails_before_computation(monkeypatch, source):
    monkeypatch.setattr(policy, "trend_score", lambda _values: pytest.fail("rule computation reached"))
    result = _execute(_observations([0.01] * 14), source=source)
    assert not result.valid
    assert result.events == ()
    assert {failure.code for failure in result.failures} == {"source_identity_mismatch"}


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda row: dataclasses.replace(row, published_at=row.observation_completed_at - timedelta(seconds=1)), "publication_not_after_observation_completion"),
        (lambda row: dataclasses.replace(row, published_at=datetime(2024, 4, 1, tzinfo=timezone.utc)), "publication_not_on_month_end"),
        (lambda row: dataclasses.replace(row, observation_completed_at=row.observation_completed_at - timedelta(days=1)), "observation_completion_not_on_month_end"),
        (lambda row: dataclasses.replace(row, published_at=row.published_at.replace(tzinfo=None)), "publication_timestamp_missing_or_naive"),
    ],
)
def test_early_cross_date_and_naive_timestamps_fail_before_computation(monkeypatch, mutate, code):
    rows = _observations([0.01] * 14)
    rows[2] = mutate(rows[2])
    monkeypatch.setattr(policy, "trend_score", lambda _values: pytest.fail("rule computation reached"))
    result = _execute(rows)
    assert not result.valid
    assert result.events == ()
    assert code in {failure.code for failure in result.failures}


def test_exact_static_anchor_is_bound_and_unknown_or_caller_weights_cannot_enter():
    result = _execute(_observations([0.01, -0.01] * 8))
    assert result.anchor_identity == policy.AnchorIdentity(
        "stage4_static_risk_budget_frontier_prereg_v1",
        "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
        ANCHOR_ID,
        policy.SLEEVES,
        (0.45, 0.20, 0.10, 0.10, 0.05, 0.10),
    )
    rejected = _execute(_observations([0.01] * 14), anchor_id="F2_balanced_45_equity_modified")
    assert not rejected.valid
    assert {failure.code for failure in rejected.failures} == {"anchor_id_mismatch"}


def test_timing_is_month_end_publication_after_completion_then_later_target2_execution():
    result = _execute(_observations([0.01, -0.01] * 8))
    assert result.valid
    first = result.events[0]
    assert first.signal_month_end == date(2024, 12, 31)
    assert first.observation_completed_at < first.published_at
    assert first.published_at.date() == first.signal_month_end
    assert first.execution_date == date(2025, 1, 2)
    assert first.execution_date > first.signal_month_end
    assert first.execution_date > first.published_at.date()


def test_exact_trend_hysteresis_cost_and_matched_risk_rules_are_retained():
    result = _execute(_observations([0.02] * 6 + [-0.08] * 10))
    assert result.valid
    assert len(result.events) == 5
    assert dict(result.events[0].active_states)["global_public_equity"] == "full"
    assert dict(result.events[1].active_states)["global_public_equity"] == "half"
    for event in result.events:
        active_target = dict(event.active_target)
        comparator_target = dict(event.comparator_target)
        assert sum(active_target.values()) == pytest.approx(1.0)
        assert sum(comparator_target.values()) == pytest.approx(1.0)
        assert min(active_target.values()) >= 0.0
        assert min(comparator_target.values()) >= 0.0
        assert event.active_scale * event.active_estimated_volatility == pytest.approx(event.common_target_volatility, abs=1e-12)
        assert event.comparator_scale * event.comparator_estimated_volatility == pytest.approx(event.common_target_volatility, abs=1e-12)
        assert event.active_cost == pytest.approx(event.active_turnover * 0.003)
        assert event.comparator_cost == pytest.approx(event.comparator_turnover * 0.003)


def test_lineage_identities_are_immutable_and_adapter_ready():
    result = _execute(_observations([0.01] * 14))
    assert result.candidate_identities == policy.CANDIDATE_IDENTITIES
    assert result.rule_identity == policy.RULE_IDENTITY
    assert result.source_identity == policy.SOURCE_IDENTITY
    assert result.authority_identity == policy.AUTHORITY_IDENTITY
    assert isinstance(result.anchor_identity.weights, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.source_identity.dataset_kind = "real_outcome"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.anchor_identity.anchor_id = "replacement"


def test_prereg_authority_mutation_fails_exact_byte_gate():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority"]["capital_authority"] = True
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))
