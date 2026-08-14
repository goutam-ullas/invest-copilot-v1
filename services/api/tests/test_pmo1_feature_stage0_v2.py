from datetime import date, datetime, timezone

from app.fund_policy import pmo1_feature_stage0_v1 as v1
from app.fund_policy import pmo1_feature_stage0_v2 as v2


def _row(series: str, observed: str, available: str, value: str):
    return {
        "series_id": series, "observation_date": observed,
        "realtime_start": available,
        "realtime_end": "9999-12-31T23:59:59.999999+00:00",
        "revision_id": f"{series}-{observed}", "value": value,
    }


def test_monthly_freshness_boundary_is_inclusive_and_then_abstains():
    rows = v1.normalize_rows([
        _row("INDPRO", "2023-10-01", "2023-11-15T00:00:00+00:00", "90"),
        _row("INDPRO", "2023-11-01", "2023-12-15T00:00:00+00:00", "91"),
        _row("INDPRO", "2024-10-01", "2024-11-15T00:00:00+00:00", "100"),
        _row("INDPRO", "2024-11-01", "2024-12-15T00:00:00+00:00", "101"),
    ])
    candidate = v1._monthly_acceleration(rows, "INDPRO", date(2025, 1, 31))
    assert candidate is not None
    assert v2._monthly_is_fresh(date(2025, 1, 31), candidate[2]) is True
    assert v2._monthly_is_fresh(date(2025, 2, 28), candidate[2]) is False


def test_stale_daily_values_cannot_repeat_as_available():
    rows = v1.normalize_rows([
        _row("BAMLH0A0HYM2", "2024-01-20", "2024-01-20T00:00:00+00:00", "3.5"),
    ])
    candidate = v1._latest_daily(rows, "BAMLH0A0HYM2", date(2024, 1, 31))
    assert candidate is not None
    assert v2._daily_is_fresh(date(2024, 1, 31), candidate[2]) is False


def test_real_yield_requires_fresh_shared_date():
    rows = v1.normalize_rows([
        _row("DGS10", "2024-01-24", "2024-01-24T00:00:00+00:00", "4.2"),
        _row("T10YIE", "2024-01-24", "2024-01-24T00:00:00+00:00", "2.1"),
    ])
    candidate = v1._real_yield(rows, datetime(2024, 1, 31, tzinfo=timezone.utc).date())
    assert candidate is not None
    assert v2._daily_is_fresh(date(2024, 1, 31), candidate[2]) is True
    assert v2._daily_is_fresh(date(2024, 2, 1), candidate[2]) is False


def test_constructor_abstains_for_the_stale_history_that_invalidated_v1():
    rows = v1.normalize_rows([
        _row("INDPRO", "1942-06-01", "1942-07-15T00:00:00+00:00", "90"),
        _row("INDPRO", "1942-07-01", "1942-08-15T00:00:00+00:00", "91"),
        _row("INDPRO", "1943-06-01", "1943-07-15T00:00:00+00:00", "100"),
        _row("INDPRO", "1943-07-01", "1943-08-15T00:00:00+00:00", "101"),
    ])
    private = v2.construct_private_features(rows)
    growth = [item for item in private if item["module_id"] == "M_growth_INDPRO"]
    assert growth
    assert all(item["status"] == "ABSTAIN" for item in growth)


def test_owner_rejected_credit_is_always_abstain_even_when_fresh():
    rows = v1.normalize_rows([
        _row("BAMLH0A0HYM2", "2026-07-31", "2026-07-31T00:00:00+00:00", "3.5"),
    ])
    private = v2.construct_private_features(rows)
    credit = [item for item in private if item["module_id"] == "M_credit_HYOAS"]
    assert credit
    assert all(item == {
        "origin": item["origin"], "module_id": "M_credit_HYOAS",
        "status": "ABSTAIN", "reference_period": None,
        "value": None, "component_identity_hash": None,
    } for item in credit)
