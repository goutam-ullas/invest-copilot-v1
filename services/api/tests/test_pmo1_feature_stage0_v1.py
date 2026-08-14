from datetime import datetime, timezone
from decimal import Decimal, Inexact, Rounded, localcontext

import pytest

from app.fund_policy import pmo1_feature_stage0_v1 as core


def row(series, observed, available, value, revision="r1"):
    return {
        "series_id": series, "observation_date": observed,
        "realtime_start": available,
        "realtime_end": "9999-12-31T23:59:59.999999+00:00",
        "revision_id": revision, "value": value,
    }


def test_latest_known_revision_and_lagged_month_are_used_without_staleness():
    raw = []
    for month, value in (("2023-11-01", "90"), ("2023-12-01", "91"), ("2024-11-01", "100"), ("2024-12-01", "102")):
        raw.append(row("INDPRO", month, month[:8] + "15T00:00:00+00:00", value))
    raw[-1]["realtime_end"] = "2025-01-19T23:59:59.999999+00:00"
    raw.append(row("INDPRO", "2024-12-01", "2025-01-20T00:00:00+00:00", "103", "r2"))
    rows = core.normalize_rows(raw)
    result = core._monthly_acceleration(rows, "INDPRO", datetime(2025, 1, 31, tzinfo=timezone.utc).date())
    assert result is not None
    value, reference, components = result
    assert reference == "2024-12"
    assert components[0].revision_id == "r2"
    with localcontext() as context:
        context.prec = core.DECIMAL_PRECISION
        expected = Decimal(100) * ((Decimal(103) / 91 - 1) - (Decimal(100) / 90 - 1))
    assert value == expected


def test_monthly_reference_falls_back_to_latest_fully_available_period():
    raw = []
    for month, value in (("2023-10-01", "90"), ("2023-11-01", "91"), ("2024-10-01", "100"), ("2024-11-01", "101")):
        raw.append(row("CPIAUCSL", month, "2024-12-15T00:00:00+00:00", value))
    rows = core.normalize_rows(raw)
    result = core._monthly_acceleration(rows, "CPIAUCSL", datetime(2024, 12, 31, tzinfo=timezone.utc).date())
    assert result is not None and result[1] == "2024-11"


def test_real_yield_requires_shared_observation_date():
    rows = core.normalize_rows([
        row("DGS10", "2024-12-30", "2024-12-30T00:00:00+00:00", "4.2"),
        row("T10YIE", "2024-12-29", "2024-12-29T00:00:00+00:00", "2.1"),
    ])
    assert core._real_yield(rows, datetime(2024, 12, 31, tzinfo=timezone.utc).date()) is None


def test_duplicate_latest_revision_fails_closed():
    with pytest.raises(core.PMO1FeatureError, match="duplicate"):
        core.normalize_rows([
            row("INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00", "100", "same"),
            row("INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00", "101", "same"),
        ])


def test_provider_intervals_are_required_and_overlap_fails_closed():
    missing = row("INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00", "100")
    del missing["realtime_end"]
    with pytest.raises(core.PMO1FeatureError, match="schema"):
        core.normalize_rows([missing])
    first = row("INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00", "100", "r1")
    first["realtime_end"] = "2024-03-01T00:00:00+00:00"
    second = row("INDPRO", "2024-01-01", "2024-03-01T00:00:00+00:00", "101", "r2")
    with pytest.raises(core.PMO1FeatureError, match="overlap"):
        core.normalize_rows([first, second])
    reused = [
        {**first, "realtime_end": "2024-02-29T23:59:59.999999+00:00"},
        {**second, "revision_id": "r1"},
    ]
    with pytest.raises(core.PMO1FeatureError, match="reused"):
        core.normalize_rows(reused)


def test_provider_interval_boundary_selects_exactly_one_revision():
    first = row("CPIAUCSL", "2024-01-01", "2024-02-01T00:00:00+00:00", "100", "r1")
    first["realtime_end"] = "2024-02-29T23:59:59.999999+00:00"
    second = row("CPIAUCSL", "2024-01-01", "2024-03-01T00:00:00+00:00", "101", "r2")
    rows = core.normalize_rows([first, second])
    february = core._known_values(rows, "CPIAUCSL", datetime(2024, 2, 29, tzinfo=timezone.utc).date())
    march = core._known_values(rows, "CPIAUCSL", datetime(2024, 3, 31, tzinfo=timezone.utc).date())
    assert february[datetime(2024, 1, 1, tzinfo=timezone.utc).date()].revision_id == "r1"
    assert march[datetime(2024, 1, 1, tzinfo=timezone.utc).date()].revision_id == "r2"


def test_date_grammar_timezone_and_same_month_conflicts_fail_closed():
    with pytest.raises(core.PMO1FeatureError, match="date"):
        core.normalize_rows([row("INDPRO", "2024-01-01_NOT_A_DATE", "2024-02-01T00:00:00+00:00", "100")])
    rows = core.normalize_rows([
        row("DGS10", "2024-01-01", "2024-01-31T18:00:00+00:00", "4"),
        row("DGS10", "2024-01-02", "2024-02-01T06:00:00+00:00", "5"),
    ])
    selected = core._known_values(rows, "DGS10", datetime(2024, 1, 31, tzinfo=timezone.utc).date())
    assert datetime(2024, 1, 1, tzinfo=timezone.utc).date() in selected
    assert datetime(2024, 1, 2, tzinfo=timezone.utc).date() not in selected
    conflict = core.normalize_rows([
        row("INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00", "100"),
        row("INDPRO", "2024-01-15", "2024-02-01T00:00:00+00:00", "101"),
    ])
    with pytest.raises(core.PMO1FeatureError, match="monthly period"):
        core._monthly_acceleration(conflict, "INDPRO", datetime(2024, 2, 29, tzinfo=timezone.utc).date())


def test_invalid_latest_month_does_not_search_backward_by_value():
    raw = []
    for month, value in (
        ("2022-11-01", "90"), ("2022-12-01", "91"),
        ("2023-11-01", "100"), ("2023-12-01", "101"),
        ("2024-11-01", "110"), ("2024-12-01", "0"),
    ):
        raw.append(row("INDPRO", month, "2024-12-15T00:00:00+00:00", value))
    assert core._monthly_acceleration(
        core.normalize_rows(raw), "INDPRO",
        datetime(2024, 12, 31, tzinfo=timezone.utc).date(),
    ) is None


def test_public_receipt_never_emits_values_and_never_claims_stage0_pass_without_folds():
    private = []
    for origin in core.forecast_origins():
        for module in core.MODULES:
            private.append({
                "origin": origin.isoformat(), "module_id": module,
                "status": "AVAILABLE", "reference_period": "2024-01",
                "value": "1.25", "component_identity_hash": "a" * 64,
            })
    receipt = core.public_stage0_receipt(private)
    assert "1.25" not in core.canonical_bytes(receipt).decode()
    assert all(item["stage_0_pass"] is False for item in receipt["modules"].values())
    assert receipt["forecast_labels_accessed"] is False
    assert receipt["portfolio_outcomes_accessed"] is False
    assert receipt["active_weight"] == 0


def test_public_receipt_rejects_duplicate_missing_extra_and_is_order_canonical():
    private = []
    for origin in core.forecast_origins():
        for module in core.MODULES:
            private.append({
                "origin": origin.isoformat(), "module_id": module,
                "status": "AVAILABLE", "reference_period": "2024-01",
                "value": "1.00", "component_identity_hash": "a" * 64,
            })
    forward = core.public_stage0_receipt(private)
    reverse = core.public_stage0_receipt(list(reversed(private)))
    assert forward["private_feature_panel_sha256"] == reverse["private_feature_panel_sha256"]
    altered = [dict(item) for item in private]
    altered[0]["value"] = "1.0"
    assert core.public_stage0_receipt(altered)["private_feature_panel_sha256"] == forward["private_feature_panel_sha256"]
    duplicate = list(private)
    duplicate[-1] = dict(duplicate[0])
    with pytest.raises(core.PMO1FeatureError, match="identity"):
        core.public_stage0_receipt(duplicate)
    extra = [dict(item) for item in private]
    extra[0]["forecast_label"] = 1
    with pytest.raises(core.PMO1FeatureError, match="schema"):
        core.public_stage0_receipt(extra)


def test_constructed_private_values_are_canonical():
    raw = []
    for month, value in (
        ("2023-11-01", "90.00"), ("2023-12-01", "91.0"),
        ("2024-11-01", "100.000"), ("2024-12-01", "102.00"),
    ):
        raw.append(row("INDPRO", month, "2024-12-15T00:00:00+00:00", value))
    private = core.construct_private_features(core.normalize_rows(raw))
    available = next(
        item for item in private
        if item["module_id"] == "M_growth_INDPRO" and item["status"] == "AVAILABLE"
    )
    assert available["value"] == core._decimal_text(Decimal(available["value"]))


def test_decimal_results_ignore_ambient_context_and_exact_renderer_never_rounds():
    raw = []
    for month, value in (
        ("2023-11-01", "89"), ("2023-12-01", "91"),
        ("2024-11-01", "100"), ("2024-12-01", "103"),
    ):
        raw.append(row("INDPRO", month, "2024-12-15T00:00:00+00:00", value))
    normalized = core.normalize_rows(raw)
    with localcontext() as context:
        context.prec = 10
        low = core.construct_private_features(normalized)
    with localcontext() as context:
        context.prec = 28
        default = core.construct_private_features(normalized)
    with localcontext() as context:
        context.prec = 7
        context.Emin = -7
        context.Emax = 7
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        hostile = core.construct_private_features(normalized)
    assert low == default == hostile
    assert core._decimal_text(Decimal("12345678901234567890123456789")) == "12345678901234567890123456789"
    with pytest.raises(core.PMO1FeatureError, match="representation"):
        core._decimal_text(Decimal("1E-100000"))


def test_malformed_rows_fail_through_module_error():
    with pytest.raises(core.PMO1FeatureError):
        core.normalize_rows([object()])
    extreme = row(
        "INDPRO", "2024-01-01",
        "9999-12-31T23:59:59.999999-14:00", "100",
    )
    with pytest.raises(core.PMO1FeatureError):
        core.normalize_rows([extreme])
    private = []
    for origin in core.forecast_origins():
        for module in core.MODULES:
            private.append({
                "origin": origin.isoformat(), "module_id": module,
                "status": "ABSTAIN", "reference_period": None,
                "value": None, "component_identity_hash": None,
            })
    private[0] = object()
    with pytest.raises(core.PMO1FeatureError):
        core.public_stage0_receipt(private)
    malformed = []
    for origin in core.forecast_origins():
        for module in core.MODULES:
            malformed.append({
                "origin": origin.isoformat(), "module_id": module,
                "status": "ABSTAIN", "reference_period": None,
                "value": None, "component_identity_hash": None,
            })
    malformed[0]["origin"] = []
    with pytest.raises(core.PMO1FeatureError, match="identity type"):
        core.public_stage0_receipt(malformed)


def test_source_decimal_exponent_is_bounded_before_rendering():
    tiny = row("INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00", "1E-100000")
    with pytest.raises(core.PMO1FeatureError, match="value or date"):
        core.normalize_rows([tiny])
    huge_lexical = row(
        "INDPRO", "2024-01-01", "2024-02-01T00:00:00+00:00",
        "1" * 100_000,
    )
    with pytest.raises(core.PMO1FeatureError):
        core.normalize_rows([huge_lexical])


def test_constructor_and_receipt_share_the_derived_value_domain():
    assert core._feature_text(core.MAX_ABS_FEATURE_VALUE) == str(core.MAX_ABS_FEATURE_VALUE)
    with pytest.raises(core.PMO1FeatureError, match="derived"):
        core._feature_text(core.MAX_ABS_FEATURE_VALUE + 1)
