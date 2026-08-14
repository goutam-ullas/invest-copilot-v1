from dataclasses import dataclass
from datetime import date, datetime, timezone

import pytest

from app.fund_policy import pmo1_feature_stage0_v1 as features
from app.fund_policy import pmo1_stage0_execution_v1 as execution


@dataclass(frozen=True)
class Raw:
    realtime_start: date
    realtime_end: date
    observation_date: date
    raw_value: str


def test_adapter_requires_exact_admitted_universe_and_preserves_intervals():
    states = {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES}
    rows = {item: [] for item in features.SERIES}
    rows["INDPRO"] = [Raw(date(2024, 2, 1), date.max, date(2024, 1, 1), "100")]
    normalized = execution.adapt_alfred_rows(states, rows)
    assert len(normalized) == 1
    assert normalized[0].realtime_start.isoformat() == "2024-02-01T00:00:00+00:00"
    assert normalized[0].realtime_end.isoformat() == "9999-12-31T23:59:59.999999+00:00"
    states["INDPRO"] = "REJECTED_SOURCE"
    with pytest.raises(features.PMO1FeatureError, match="not admitted"):
        execution.adapt_alfred_rows(states, rows)


def test_adapter_validates_missing_intervals_and_requires_exact_dates():
    states = {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES}
    rows = {item: [] for item in features.SERIES}
    rows["INDPRO"] = [
        Raw(date(2024, 2, 1), date(2024, 3, 31), date(2024, 1, 1), "100"),
        Raw(date(2024, 3, 1), date(2024, 4, 30), date(2024, 1, 1), "."),
    ]
    with pytest.raises(features.PMO1FeatureError, match="overlap"):
        execution.adapt_alfred_rows(states, rows)
    rows["INDPRO"] = [Raw(
        datetime(2024, 2, 1, 18, tzinfo=timezone.utc), date.max,
        date(2024, 1, 1), "100",
    )]
    with pytest.raises(features.PMO1FeatureError, match="type"):
        execution.adapt_alfred_rows(states, rows)


def test_adapter_coalesces_only_identical_touching_chunk_intervals():
    states = {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES}
    rows = {item: [] for item in features.SERIES}
    rows["DGS10"] = [
        Raw(date(2005, 1, 1), date(2013, 1, 1), date(2000, 1, 1), "4.0"),
        Raw(date(2013, 1, 1), date.max, date(2000, 1, 1), "4.0"),
    ]
    normalized = execution.adapt_alfred_rows(states, rows)
    assert len(normalized) == 1
    assert normalized[0].realtime_start.date() == date(2005, 1, 1)
    assert normalized[0].realtime_end.date() == date.max
    rows["DGS10"][1] = Raw(date(2013, 1, 1), date.max, date(2000, 1, 1), "4.1")
    with pytest.raises(features.PMO1FeatureError, match="overlap"):
        execution.adapt_alfred_rows(states, rows)


def private_panel(status_for):
    return [{
        "origin": origin.isoformat(), "module_id": module,
        "status": status_for(origin, module),
        "reference_period": "2024-01" if status_for(origin, module) == "AVAILABLE" else None,
        "value": "1" if status_for(origin, module) == "AVAILABLE" else None,
        "component_identity_hash": "a" * 64 if status_for(origin, module) == "AVAILABLE" else None,
    } for origin in features.forecast_origins() for module in features.MODULES]


def test_stage0_uses_only_three_frozen_outer_folds_and_never_admits():
    panel = private_panel(lambda origin, _module: "AVAILABLE" if date(2017, 9, 30) <= origin <= date(2023, 8, 31) else "ABSTAIN")
    receipt = execution.stage0_receipt(panel)
    assert all(item["stage_0_pass"] for item in receipt["modules"].values())
    assert all(item["effective_oos_origins"] == 72 for item in receipt["modules"].values())
    assert receipt["module_admission"] is False
    assert receipt["active_weight"] == 0
    assert receipt["stage0_fold_contract"]["final_holdout_origins_used_in_stage0_pass"] == 0


def test_twenty_origins_must_span_all_three_folds():
    panel = private_panel(lambda origin, _module: "AVAILABLE" if date(2017, 9, 30) <= origin <= date(2019, 4, 30) else "ABSTAIN")
    receipt = execution.stage0_receipt(panel)
    assert all(item["effective_oos_origins"] == 20 for item in receipt["modules"].values())
    assert all(item["evaluable_outer_folds"] == 1 for item in receipt["modules"].values())
    assert not any(item["stage_0_pass"] for item in receipt["modules"].values())


def test_eighteen_one_one_distribution_is_not_three_evaluable_folds():
    selected = set()
    for _fold_id, first, last in execution.FOLDS:
        inside = [origin for origin in features.forecast_origins() if first <= origin <= last]
        selected.update(inside[:18] if not selected else inside[:1])
    panel = private_panel(lambda origin, _module: "AVAILABLE" if origin in selected else "ABSTAIN")
    receipt = execution.stage0_receipt(panel)
    assert all(item["effective_oos_origins"] == 20 for item in receipt["modules"].values())
    assert all(item["evaluable_outer_folds"] == 1 for item in receipt["modules"].values())
    assert not any(item["stage_0_pass"] for item in receipt["modules"].values())
