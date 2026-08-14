from __future__ import annotations

from copy import deepcopy
from datetime import date
import calendar

import pytest

from app.fund_policy import d6_forecast_ledger as d6


pytestmark = pytest.mark.unit


def _record(forecast_id: str = "D6_GROWTH_LOWER_12M") -> dict:
    series = d6.EVENT_SERIES[forecast_id]
    timing = d6.timing_for_origin(date(2026, 8, 31))
    priors = []
    for index in range(60):
        year, month = 2019 + index // 12, index % 12 + 1
        prior_origin = date(year, month, calendar.monthrange(year, month)[1])
        prior = {
            "record_id": f"{forecast_id}:{prior_origin}:v1",
            "forecast_id": forecast_id,
            "origin": prior_origin.isoformat(),
            "resolution_date": d6.timing_for_origin(prior_origin)["resolution_date"],
            "label": index % 2,
            "source_availability_passed": True,
            "staleness_passed": True,
            "outcome_lineage_sha256": "c" * 64,
        }
        prior["resolved_record_sha256"] = d6.resolved_prior_record_sha256(prior)
        priors.append(prior)
    trusted_priors = {
        item["record_id"]: item["resolved_record_sha256"] for item in priors
    }
    climatology = d6.build_climatology_evidence(
        priors, forecast_id=forecast_id, origin=date(2026, 8, 31),
        trusted_prior_hashes=trusted_priors,
    )
    return d6.seal_record({
        "schema_version": "1.0",
        "family_version": d6.FAMILY_VERSION,
        "record_id": f"{forecast_id}:2026-08-31:v1",
        "forecast_id": forecast_id,
        "forecast_type": "binary",
        "origin": "2026-08-31",
        **timing,
        "issued_at": "2026-08-31T22:00:00Z",
        "point_probability": climatology["climatology_probability"],
        "climatology_probability": climatology["climatology_probability"],
        "climatology_evidence": climatology,
        "probability_provenance": {
            "method": "matched_mask_climatology_only",
            "base_climatology_probability": climatology["climatology_probability"],
            "adjustment_probability_points": 0.0,
            "model_or_judgment_artifact_sha256": None,
        },
        "outcome_source": deepcopy(d6.OUTCOME_SOURCES[forecast_id]),
        "resolution_rule": d6.RESOLUTION_RULES[forecast_id],
        "states_or_event": {
            "event": d6.EVENT_DESCRIPTIONS[forecast_id],
            "complement": "event is false",
        },
        "climatology_rule": deepcopy(d6.CLIMATOLOGY_RULE),
        "score_rule": deepcopy(d6.SCORE_RULE),
        "evidence_lineage": [
            {
                "series_id": item,
                "published_at": "2026-08-31T20:00:00Z",
                "source_sha256": "a" * 64,
                "role": "origin_input",
            }
            for item in series
        ],
        "status": "sealed_unresolved",
        "authority": dict(d6.AUTHORITY),
    }, trusted_prior_hashes=trusted_priors)


def _trusted_priors(record: dict) -> dict[str, str]:
    return {
        item["record_id"]: item["resolved_record_sha256"]
        for item in record["climatology_evidence"]["matched_prior_records"]
    }


def _seal(record: dict) -> dict:
    return d6.seal_record(record, trusted_prior_hashes=_trusted_priors(record))


def _batch_trust(records: list[dict]) -> dict[str, str]:
    trust: dict[str, str] = {}
    for record in records:
        if record["status"] == "sealed_unresolved":
            trust.update(_trusted_priors(record))
    return trust


def test_timing_is_exact_and_month_end_only() -> None:
    assert d6.timing_for_origin(date(2026, 8, 31)) == {
        "information_cutoff": "2026-08-31T21:00:00Z",
        "horizon_start": "2026-09-01T00:00:00Z",
        "horizon_end": "2027-08-31T23:59:59Z",
        "resolution_date": "2027-11-30T23:59:59Z",
    }
    with pytest.raises(ValueError, match="month-end"):
        d6.timing_for_origin(date(2026, 8, 30))


def test_sealed_record_validates_and_is_tamper_evident() -> None:
    record = _record()
    d6.validate_record(record, trusted_prior_hashes=_trusted_priors(record))
    changed = deepcopy(record)
    changed["record_id"] = "tampered-but-otherwise-valid"
    with pytest.raises(ValueError, match="seal differs"):
        d6.validate_record(changed, trusted_prior_hashes=_trusted_priors(changed))


def test_late_issuance_and_late_evidence_fail_closed() -> None:
    record = _record()
    record["issued_at"] = "2026-09-01T00:00:00Z"
    with pytest.raises(ValueError, match="chronology"):
        _seal(record)
    record = _record()
    record["evidence_lineage"][0]["published_at"] = "2026-08-31T21:00:01Z"
    with pytest.raises(ValueError, match="after the information cutoff"):
        _seal(record)


def test_probability_history_and_authority_fail_closed() -> None:
    for field, value, match in (
        ("point_probability", 1.0, "point_probability"),
        ("authority", {**d6.AUTHORITY, "allocation": True}, "authority differs"),
    ):
        record = _record()
        record[field] = value
        with pytest.raises(ValueError, match=match):
            _seal(record)
    record = _record()
    record["climatology_evidence"]["matched_prior_records"] = record[
        "climatology_evidence"
    ]["matched_prior_records"][:59]
    with pytest.raises(ValueError, match="fewer than 60"):
        _seal(record)


def test_climatology_is_recomputed_from_exact_integer_prior_mask() -> None:
    record = _record()
    record["climatology_probability"] = 0.99
    with pytest.raises(ValueError, match="climatology"):
        _seal(record)


def test_prior_resolution_must_be_exact_and_externally_trusted() -> None:
    record = _record()
    prior = record["climatology_evidence"]["matched_prior_records"][0]
    prior["resolution_date"] = "2020-01-01T00:00:00Z"
    prior["resolved_record_sha256"] = d6.resolved_prior_record_sha256(prior)
    trust = _trusted_priors(record)
    with pytest.raises(ValueError, match="eligibility"):
        d6.seal_record(record, trusted_prior_hashes=trust)
    record = _record()
    with pytest.raises(ValueError, match="trust root"):
        d6.validate_record(record, trusted_prior_hashes=None)
    record = _record()
    record["climatology_evidence"]["prior_resolved_count"] = 60.9
    with pytest.raises(ValueError, match="climatology"):
        _seal(record)


def test_unadmitted_model_or_judgment_probability_cannot_be_sealed() -> None:
    record = _record()
    record["point_probability"] = 0.6
    with pytest.raises(ValueError, match="conditioning model"):
        _seal(record)
    record = _record()
    record["probability_provenance"]["method"] = "undisclosed_judgment"
    with pytest.raises(ValueError, match="provenance"):
        _seal(record)


def test_all_three_binary_resolution_rules_and_equality() -> None:
    assert d6.resolve_binary_label(
        "D6_GROWTH_LOWER_12M", {"origin_level": 100, "target_level": 99}
    ) == 1
    assert d6.resolve_binary_label(
        "D6_GROWTH_LOWER_12M", {"origin_level": 100, "target_level": 100}
    ) == 0
    assert d6.resolve_binary_label(
        "D6_INFLATION_HIGHER_12M",
        {"origin_level": 102, "origin_lag_12m": 100, "target_level": 106, "target_lag_12m": 102},
    ) == 1
    assert d6.resolve_binary_label(
        "D6_REAL_YIELD_HIGHER_12M",
        {"origin_dgs10": 4, "origin_t10yie": 2, "target_dgs10": 5, "target_t10yie": 2},
    ) == 1


def test_resolution_rejects_missing_nonfinite_and_nonpositive_inputs() -> None:
    with pytest.raises(ValueError, match="schema differs"):
        d6.resolve_binary_label("D6_GROWTH_LOWER_12M", {"origin_level": 100})
    with pytest.raises(ValueError, match="finite"):
        d6.resolve_binary_label(
            "D6_GROWTH_LOWER_12M", {"origin_level": 100, "target_level": float("nan")}
        )
    with pytest.raises(ValueError, match="positive"):
        d6.resolve_binary_label(
            "D6_INFLATION_HIGHER_12M",
            {"origin_level": 1, "origin_lag_12m": 0, "target_level": 1, "target_lag_12m": 1},
        )


def test_scoring_uses_identical_mask_and_has_no_portfolio_route() -> None:
    record = _record()
    result = d6.score_binary(record, 1, trusted_prior_hashes=_trusted_priors(record))
    assert result["candidate"]["brier"] == pytest.approx(0.25)
    assert result["climatology"]["brier"] == pytest.approx(0.25)
    assert len(result["matched_mask_sha256"]) == 64
    assert result["portfolio_authority"] is False


def test_abstention_is_not_a_probability_or_score() -> None:
    result = d6.abstention_record(
        forecast_id="D6_GROWTH_LOWER_12M",
        origin=date(2026, 8, 31),
        code="MISSED_ORIGIN_ISSUANCE",
    )
    assert result["point_probability"] is None
    assert result["score"] is None
    assert result["authority"]["allocation"] is False
    d6.validate_abstention(result)


def test_batch_requires_complete_ordered_family_and_explicit_abstentions() -> None:
    records = [
        _record("D6_GROWTH_LOWER_12M"),
        d6.abstention_record(
            forecast_id="D6_INFLATION_HIGHER_12M",
            origin=date(2026, 8, 31),
            code="INSUFFICIENT_60_MATCHED",
        ),
        _record("D6_REAL_YIELD_HIGHER_12M"),
    ]
    result = d6.validate_forecast_batch(records, trusted_prior_hashes=_batch_trust(records))
    assert result["record_count"] == 3
    assert result["statuses"][1] == "abstained"
    assert result["portfolio_authority"] is False
    with pytest.raises(ValueError, match="complete"):
        d6.validate_forecast_batch(records[:2], trusted_prior_hashes=_batch_trust(records[:2]))
    with pytest.raises(ValueError, match="order"):
        d6.validate_forecast_batch(
            [records[1], records[0], records[2]], trusted_prior_hashes=_batch_trust(records)
        )


def _growth_outcome_lineage(
    record: dict,
    *, realtime_start: str = "2027-11-01", realtime_end: str = "2027-12-15"
) -> list[dict]:
    rows = [
        {
            "series_id": "INDPRO",
            "role": role,
            "observation_date": observation_date,
            "realtime_start": realtime_start,
            "realtime_end": realtime_end,
            "value": value,
            "source_sha256": "b" * 64,
            "selection_rule": "latest_eligible_on_or_before_endpoint",
            "forecast_record_id": record["record_id"],
            "forecast_origin": record["origin"],
        }
        for role, observation_date, value in (
            ("origin_level", "2026-07-01", 100.0),
            ("target_level", "2027-07-01", 99.0),
        )
    ]
    for row in rows:
        row["selected_row_sha256"] = d6.selected_outcome_row_sha256(row)
    return rows


def _outcome_row_trust(record: dict, rows: list[dict]) -> dict[str, str]:
    return {
        f"{record['record_id']}|{row['role']}": row["selected_row_sha256"] for row in rows
    }


def _rehash_rows(rows: list[dict]) -> None:
    for row in rows:
        row["selected_row_sha256"] = d6.selected_outcome_row_sha256(row)


def test_resolution_binds_fixed_vintage_and_cannot_run_early() -> None:
    record = _record()
    lineage = _growth_outcome_lineage(record)
    result = d6.resolve_and_score(
        record,
        outcome_lineage=lineage,
        resolved_at="2027-11-30T23:59:59Z",
        trusted_prior_hashes=_trusted_priors(record),
        trusted_outcome_source_hashes={"b" * 64},
        trusted_outcome_row_hashes=_outcome_row_trust(record, lineage),
    )
    assert result["label"] == 1
    assert len(result["outcome_input_sha256"]) == 64
    with pytest.raises(ValueError, match="before"):
        d6.resolve_and_score(
            record,
            outcome_lineage=lineage,
            resolved_at="2027-11-29T23:59:59Z",
            trusted_prior_hashes=_trusted_priors(record),
            trusted_outcome_source_hashes={"b" * 64},
            trusted_outcome_row_hashes=_outcome_row_trust(record, lineage),
        )


def test_resolution_rejects_wrong_or_late_outcome_lineage() -> None:
    record = _record()
    wrong_series = _growth_outcome_lineage(record)
    wrong_series[0]["series_id"] = "CPIAUCSL"
    for lineage, match in (
        (wrong_series, "roles"),
        (_growth_outcome_lineage(record, realtime_start="2026-01-01", realtime_end="2026-12-31"), "cutoff"),
    ):
        with pytest.raises(ValueError, match=match):
            d6.resolve_and_score(
                record,
                outcome_lineage=lineage,
                resolved_at="2027-12-01T00:00:00Z",
                trusted_prior_hashes=_trusted_priors(record),
                trusted_outcome_source_hashes={"b" * 64},
                trusted_outcome_row_hashes=_outcome_row_trust(record, lineage),
            )


def test_resolution_rejects_wrong_observation_horizon() -> None:
    record = _record()
    lineage = _growth_outcome_lineage(record)
    lineage[1]["observation_date"] = "2027-06-01"
    _rehash_rows(lineage)
    with pytest.raises(ValueError, match="observation date"):
        d6.resolve_and_score(
            record,
            outcome_lineage=lineage,
            resolved_at="2027-12-01T00:00:00Z",
            trusted_prior_hashes=_trusted_priors(record),
            trusted_outcome_source_hashes={"b" * 64},
            trusted_outcome_row_hashes=_outcome_row_trust(record, lineage),
        )


def test_resolution_rejects_stale_origin_and_untrusted_source() -> None:
    record = _record()
    stale = _growth_outcome_lineage(record)
    stale[0]["observation_date"] = "2020-01-01"
    stale[1]["observation_date"] = "2021-01-01"
    _rehash_rows(stale)
    with pytest.raises(ValueError, match="stale"):
        d6.resolve_and_score(
            record,
            outcome_lineage=stale,
            resolved_at="2027-12-01T00:00:00Z",
            trusted_prior_hashes=_trusted_priors(record),
            trusted_outcome_source_hashes={"b" * 64},
            trusted_outcome_row_hashes=_outcome_row_trust(record, stale),
        )
    with pytest.raises(ValueError, match="trusted exact-hash"):
        d6.resolve_and_score(
            record,
            outcome_lineage=_growth_outcome_lineage(record),
            resolved_at="2027-12-01T00:00:00Z",
            trusted_prior_hashes=_trusted_priors(record),
            trusted_outcome_source_hashes=set(),
            trusted_outcome_row_hashes=_outcome_row_trust(
                record, _growth_outcome_lineage(record)
            ),
        )


def test_changed_outcome_value_cannot_reuse_trusted_selected_row_hash() -> None:
    record = _record()
    rows = _growth_outcome_lineage(record)
    trusted_rows = _outcome_row_trust(record, rows)
    rows[1]["value"] = 101.0
    with pytest.raises(ValueError, match="trusted exact hash"):
        d6.resolve_and_score(
            record,
            outcome_lineage=rows,
            resolved_at="2027-12-01T00:00:00Z",
            trusted_prior_hashes=_trusted_priors(record),
            trusted_outcome_source_hashes={"b" * 64},
            trusted_outcome_row_hashes=trusted_rows,
        )


def test_selected_rows_cannot_replay_across_forecast_origins() -> None:
    august = _record()
    rows = _growth_outcome_lineage(august)
    trusted_rows = _outcome_row_trust(august, rows)
    september = deepcopy(august)
    september["record_id"] = "D6_GROWTH_LOWER_12M:2026-09-30:v1"
    september["origin"] = "2026-09-30"
    september.update(d6.timing_for_origin(date(2026, 9, 30)))
    september["issued_at"] = "2026-09-30T22:00:00Z"
    september = d6.seal_record(
        september, trusted_prior_hashes=_trusted_priors(september)
    )
    with pytest.raises(ValueError, match="forecast identity"):
        d6.resolve_and_score(
            september,
            outcome_lineage=rows,
            resolved_at="2028-01-01T00:00:00Z",
            trusted_prior_hashes=_trusted_priors(september),
            trusted_outcome_source_hashes={"b" * 64},
            trusted_outcome_row_hashes=trusted_rows,
        )


def _rows_for_roles(record: dict, specs: list[tuple[str, str, str, float]]) -> list[dict]:
    rows = []
    for series_id, role, observation_date, value in specs:
        row = {
            "series_id": series_id,
            "role": role,
            "observation_date": observation_date,
            "realtime_start": "2027-11-01",
            "realtime_end": "2027-12-15",
            "value": value,
            "source_sha256": "b" * 64,
            "selection_rule": "latest_eligible_on_or_before_endpoint",
            "forecast_record_id": record["record_id"],
            "forecast_origin": record["origin"],
        }
        row["selected_row_sha256"] = d6.selected_outcome_row_sha256(row)
        rows.append(row)
    return rows


def test_inflation_fixed_vintage_lineage_resolves_end_to_end() -> None:
    record = _record("D6_INFLATION_HIGHER_12M")
    rows = _rows_for_roles(record, [
        ("CPIAUCSL", "origin_level", "2026-07-01", 102.0),
        ("CPIAUCSL", "origin_lag_12m", "2025-07-01", 100.0),
        ("CPIAUCSL", "target_level", "2027-07-01", 106.0),
        ("CPIAUCSL", "target_lag_12m", "2026-07-01", 102.0),
    ])
    result = d6.resolve_and_score(
        record,
        outcome_lineage=rows,
        resolved_at="2027-12-01T00:00:00Z",
        trusted_prior_hashes=_trusted_priors(record),
        trusted_outcome_source_hashes={"b" * 64},
        trusted_outcome_row_hashes=_outcome_row_trust(record, rows),
    )
    assert result["label"] == 1


def test_real_yield_common_dates_and_seven_day_boundaries() -> None:
    record = _record("D6_REAL_YIELD_HIGHER_12M")
    rows = _rows_for_roles(record, [
        ("DGS10", "origin_dgs10", "2026-08-24", 4.0),
        ("T10YIE", "origin_t10yie", "2026-08-24", 2.0),
        ("DGS10", "target_dgs10", "2027-08-24", 5.0),
        ("T10YIE", "target_t10yie", "2027-08-24", 2.0),
    ])
    result = d6.resolve_and_score(
        record,
        outcome_lineage=rows,
        resolved_at="2027-12-01T00:00:00Z",
        trusted_prior_hashes=_trusted_priors(record),
        trusted_outcome_source_hashes={"b" * 64},
        trusted_outcome_row_hashes=_outcome_row_trust(record, rows),
    )
    assert result["label"] == 1
    rows[0]["observation_date"] = "2026-08-23"
    rows[0]["selected_row_sha256"] = d6.selected_outcome_row_sha256(rows[0])
    rows[1]["observation_date"] = "2026-08-23"
    rows[1]["selected_row_sha256"] = d6.selected_outcome_row_sha256(rows[1])
    with pytest.raises(ValueError, match="common observation dates"):
        d6.resolve_and_score(
            record,
            outcome_lineage=rows,
            resolved_at="2027-12-01T00:00:00Z",
            trusted_prior_hashes=_trusted_priors(record),
            trusted_outcome_source_hashes={"b" * 64},
            trusted_outcome_row_hashes=_outcome_row_trust(record, rows),
        )
