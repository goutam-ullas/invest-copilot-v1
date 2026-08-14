"""Pure authenticated-ALFRED adapter and mask-only PMO1 Stage 0 fold logic."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Mapping, Sequence

from app.fund_policy import pmo1_feature_stage0_v1 as features


FOLDS = (
    ("F1", date(2017, 9, 30), date(2019, 8, 31)),
    ("F2", date(2019, 9, 30), date(2021, 8, 31)),
    ("F3", date(2021, 9, 30), date(2023, 8, 31)),
)


def adapt_alfred_rows(
    source_states: Mapping[str, str], observations: Mapping[str, Sequence[object]],
) -> tuple[features.VintageRow, ...]:
    if set(source_states) != set(features.SERIES) or set(observations) != set(features.SERIES):
        raise features.PMO1FeatureError("ALFRED series universe differs")
    if any(source_states[item] != "ADMITTED_PIT_SOURCE" for item in features.SERIES):
        raise features.PMO1FeatureError("ALFRED source is not admitted")
    rows = []
    for series_id in features.SERIES:
        parsed = []
        for item in observations[series_id]:
            try:
                observed = item.observation_date
                start = item.realtime_start
                end = item.realtime_end
                raw_value = item.raw_value
            except AttributeError as exc:
                raise features.PMO1FeatureError("ALFRED observation schema differs") from exc
            if not all(type(value) is date for value in (observed, start, end)) or not isinstance(raw_value, str):
                raise features.PMO1FeatureError("ALFRED observation type differs")
            if start > end:
                raise features.PMO1FeatureError("ALFRED interval is inverted")
            parsed.append((observed, start, end, raw_value))
        grouped = {}
        for item in parsed:
            grouped.setdefault(item[0], []).append(item)
        coalesced = []
        for chain in grouped.values():
            chain.sort(key=lambda item: (item[1], item[2], item[3]))
            merged = []
            for item in chain:
                if merged and merged[-1][2] == item[1] and merged[-1][3] == item[3]:
                    merged[-1] = (item[0], merged[-1][1], max(merged[-1][2], item[2]), item[3])
                    continue
                if merged and merged[-1][2] >= item[1]:
                    raise features.PMO1FeatureError("ALFRED revision intervals overlap or touch")
                merged.append(item)
            coalesced.extend(merged)
        for observed, start, end, raw_value in sorted(coalesced):
            if raw_value == ".":
                continue
            start_at = datetime.combine(start, time.min, tzinfo=timezone.utc)
            end_at = datetime.combine(end, time.max, tzinfo=timezone.utc)
            identity = {
                "series_id": series_id,
                "observation_date": observed.isoformat(),
                "realtime_start": start.isoformat(),
                "realtime_end": end.isoformat(),
                "raw_value": raw_value,
            }
            rows.append({
                "series_id": series_id,
                "observation_date": observed.isoformat(),
                "realtime_start": start_at.isoformat(),
                "realtime_end": end_at.isoformat(),
                "revision_id": features.sha256(features.canonical_bytes(identity)),
                "value": raw_value,
            })
    return features.normalize_rows(rows)


def stage0_receipt(private_rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    receipt = features.public_stage0_receipt(private_rows)
    by_pair = {(item["origin"], item["module_id"]): item["status"] for item in private_rows}
    for module_id in features.MODULES:
        fold_counts = {}
        for fold_id, first, last in FOLDS:
            count = sum(
                by_pair[(origin.isoformat(), module_id)] == "AVAILABLE"
                for origin in features.forecast_origins() if first <= origin <= last
            )
            fold_counts[fold_id] = count
        effective = sum(fold_counts.values())
        evaluable = sum(count >= 5 for count in fold_counts.values())
        module = receipt["modules"][module_id]
        module.update({
            "outer_fold_available_origins": fold_counts,
            "effective_oos_origins": effective,
            "evaluable_outer_folds": evaluable,
            "outer_fold_floor_pending_exact_fold_assignment": False,
            "stage_0_pass": effective >= features.MIN_EFFECTIVE_ORIGINS and evaluable >= features.MIN_OUTER_FOLDS,
        })
    receipt["stage0_fold_contract"] = {
        "initial_training_origins": 120,
        "outer_test_fold_months": 24,
        "outer_test_folds": [item[0] for item in FOLDS],
        "incomplete_pre_holdout_origins_used_in_stage0_pass": 0,
        "final_holdout_origins_used_in_stage0_pass": 0,
        "final_holdout_feature_masks_constructed": True,
    }
    receipt["module_admission"] = False
    return receipt


__all__ = ["FOLDS", "adapt_alfred_rows", "stage0_receipt"]
