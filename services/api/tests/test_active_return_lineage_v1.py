from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta, timezone
import json

import pytest

from app.fund_policy import active_overlay_executor_v2 as executor
from app.fund_policy import active_return_lineage_v1 as policy


def _month_ends(count: int) -> list[date]:
    values = []
    year, month = 2014, 1
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
    return values


def _fixture() -> tuple[list[executor.MonthlyInput], list[policy.AdjustmentInput]]:
    observations = []
    months = _month_ends(132)
    for index, month_end in enumerate(months):
        alternating = 0.012 if index % 2 == 0 else -0.009
        returns = {
            "global_public_equity": alternating + 0.002,
            "eur_high_quality_nominal_bonds": -alternating * 0.30 + 0.001,
            "global_inflation_linked_bonds_eur_hedged": alternating * 0.40,
            "gold": -alternating * 0.65,
            "broad_commodities": alternating * 0.80,
            "eur_cash_and_short_sovereigns": 0.0005,
        }
        completed = datetime(month_end.year, month_end.month, month_end.day, 20, tzinfo=timezone.utc)
        observations.append(executor.MonthlyInput(month_end, completed, completed + timedelta(hours=1), returns))
    adjustments = [
        policy.AdjustmentInput(
            month_end,
            0.20,
            0.001,
            policy.FOLD_IDS[min(4, (5 * index) // 120)],
            policy.REGIME_IDS[index % 4],
        )
        for index, month_end in enumerate(months[12:])
    ]
    return observations, adjustments


def test_protocol_freezes_exact_five_way_identity_and_no_real_or_capital_authority():
    assert policy.load_and_validate() == {
        "valid": True,
        "trial_count": 5,
        "minimum_months": 120,
        "real_outcome_access_authorized": False,
        "capital_authority": False,
    }
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert [row["anchor_id"] for row in payload["trial_identity_ledger"]["ordered_one_to_one_map"]] == [row[0] for row in policy.TRIAL_BINDINGS]
    assert [row["trial_id"] for row in payload["trial_identity_ledger"]["ordered_one_to_one_map"]] == list(policy.TRIAL_IDS)
    assert all(value is False for key, value in policy.AUTHORITY.items() if key != "synthetic_lineage_adapter_execution_authorized")


def test_adapter_derives_following_month_both_arms_with_exact_cost_tax_and_inflation():
    observations, adjustments = _fixture()
    artifact = policy.build_sealed_trial(observations, adjustments, anchor_id=policy.TRIAL_BINDINGS[1][0])
    assert artifact.trial_id == policy.TRIAL_BINDINGS[1][1]
    assert len(artifact.rows) == 120
    first = artifact.rows[0]
    assert first.signal_month_end == observations[11].month_end.isoformat()
    assert first.return_month_end == observations[12].month_end.isoformat()
    assert first.active_entry_cost > 0.0 and first.reference_entry_cost > 0.0
    expected_post_cost = executor.net_return_after_cost(first.active_gross_return, first.active_entry_cost)
    expected_post_tax = expected_post_cost - max(expected_post_cost, 0.0) * first.provisional_tax_rate
    assert first.active_post_cost_nominal_return == pytest.approx(expected_post_cost)
    assert first.active_tax_adjustment == pytest.approx(max(expected_post_cost, 0.0) * first.provisional_tax_rate)
    assert first.active_return == pytest.approx((1.0 + expected_post_tax) / (1.0 + first.inflation_return) - 1.0)
    assert len(first.event_sha256) == len(first.return_source_content_sha256) == len(first.adjustment_content_sha256) == 64
    policy.validate_sealed_trial(artifact)


def test_family_is_exact_complete_synchronized_and_deterministically_sealed():
    observations, adjustments = _fixture()
    first = policy.build_sealed_family(observations, adjustments)
    second = policy.build_sealed_family(observations, adjustments)
    assert tuple(item.trial_id for item in first) == policy.TRIAL_IDS
    assert tuple(item.lineage_sha256 for item in first) == tuple(item.lineage_sha256 for item in second)
    assert len(set(item.anchor_weight_sha256 for item in first)) == 5
    assert all(item.authority == tuple(policy.AUTHORITY.items()) for item in first)


@pytest.mark.parametrize(
    "source",
    [
        dataclasses.replace(executor.SOURCE_IDENTITY, dataset_kind="real_outcome"),
        dataclasses.replace(executor.SOURCE_IDENTITY, dataset_kind="unlabelled"),
        dataclasses.replace(executor.SOURCE_IDENTITY, source_lineage_sha256="0" * 64),
    ],
)
def test_real_unlabelled_or_substituted_return_source_is_rejected(source):
    observations, adjustments = _fixture()
    with pytest.raises(policy.ActiveReturnLineageError, match="exact synthetic executor source identity"):
        policy.build_sealed_trial(observations, adjustments, anchor_id=policy.TRIAL_BINDINGS[0][0], source_identity=source)


def test_missing_labels_adjustments_and_tampered_content_seals_fail_closed():
    observations, adjustments = _fixture()
    with pytest.raises(policy.ActiveReturnLineageError, match="missing following-month"):
        policy.build_sealed_trial(observations, adjustments[:-1], anchor_id=policy.TRIAL_BINDINGS[0][0])
    bad = list(adjustments)
    bad[0] = dataclasses.replace(bad[0], fold_id="fold_99")
    with pytest.raises(policy.ActiveReturnLineageError, match="fold or regime"):
        policy.build_sealed_trial(observations, bad, anchor_id=policy.TRIAL_BINDINGS[0][0])
    artifact = policy.build_sealed_trial(observations, adjustments, anchor_id=policy.TRIAL_BINDINGS[0][0])
    object.__setattr__(artifact.rows[0], "active_return", artifact.rows[0].active_return + 0.01)
    with pytest.raises(policy.ActiveReturnLineageError, match="row lineage seal"):
        policy.validate_sealed_trial(artifact)


def test_adapter_rejects_extra_adjustment_month_and_authority_is_immutable():
    observations, adjustments = _fixture()
    extra = policy.AdjustmentInput(observations[0].month_end, 0.20, 0.001, "fold_01", "growth")
    with pytest.raises(policy.ActiveReturnLineageError, match="extra or non-event"):
        policy.build_sealed_trial(observations, [extra, *adjustments], anchor_id=policy.TRIAL_BINDINGS[0][0])
    assert policy.AUTHORITY["real_outcome_access_authorized"] is False
    assert policy.AUTHORITY["capital_authority"] is False
