from __future__ import annotations

from datetime import date

import pytest

from app.fund_policy import pmo1_science_v1 as science


def row(series: str, observed: str, start: str, end: str, value: float | None) -> science.Observation:
    return science.Observation(series, date.fromisoformat(observed), date.fromisoformat(start), date.fromisoformat(end), value)


def test_point_in_time_feature_excludes_future_revision():
    rows = [
        row("INDPRO", "2019-01-01", "2019-02-01", "9999-12-31", 100),
        row("INDPRO", "2020-01-01", "2020-02-01", "2020-12-31", 110),
        row("INDPRO", "2020-01-01", "2021-01-01", "9999-12-31", 200),
    ]
    index = science.VintageIndex(rows)
    assert science.feature(index, "growth_lower", date(2020, 2, 29)) == pytest.approx(10.0)
    assert index.active("INDPRO", date(2020, 1, 1), date(2021, 1, 31)) == 200


def test_training_label_uses_refit_vintage_not_later_revision():
    rows = [
        row("INDPRO", "2020-01-01", "2020-02-01", "9999-12-31", 100),
        row("INDPRO", "2021-01-01", "2021-02-01", "2021-12-31", 90),
        row("INDPRO", "2021-01-01", "2022-01-01", "9999-12-31", 110),
    ]
    index = science.VintageIndex(rows)
    origin = date(2020, 2, 29)
    assert science.label(index, "growth_lower", origin, date(2021, 6, 30)) == 1
    assert science.label(index, "growth_lower", origin, date(2022, 6, 30)) == 0


def test_real_yield_requires_a_common_as_of_date():
    rows = [
        row("DGS10", "2020-01-30", "2020-01-30", "9999-12-31", 2.0),
        row("T10YIE", "2020-01-29", "2020-01-29", "9999-12-31", 1.0),
    ]
    assert science.feature(science.VintageIndex(rows), "real_yield_higher", date(2020, 1, 31)) is None
    rows.append(row("T10YIE", "2020-01-30", "2020-01-30", "9999-12-31", 1.25))
    assert science.feature(science.VintageIndex(rows), "real_yield_higher", date(2020, 1, 31)) == pytest.approx(0.75)


def test_logistic_fit_and_degenerate_fallback():
    values = [float(item) for item in range(60)]
    labels = [0] * 30 + [1] * 30
    model = science.fit_logistic(values, labels)
    assert model is not None and model.predict(59.0) > model.predict(0.0)
    assert science.fit_logistic([1.0] * 60, labels) is None
    assert science.fit_logistic(values, [1] * 60) is None


def test_bootstrap_is_deterministic_and_preserves_sign():
    first = science.bootstrap_interval([0.1] * 24)
    second = science.bootstrap_interval([0.1] * 24)
    assert first == second
    assert first[0] == pytest.approx(0.1)
    assert first[1] == pytest.approx(0.1)


def test_overlapping_vintages_fail_closed():
    rows = [
        row("INDPRO", "2020-01-01", "2020-01-01", "2021-01-01", 1),
        row("INDPRO", "2020-01-01", "2020-06-01", "9999-12-31", 2),
    ]
    with pytest.raises(science.PMO1ScienceError, match="overlapping"):
        science.VintageIndex(rows).active("INDPRO", date(2020, 1, 1), date(2020, 7, 1))


def test_end_to_end_walk_forward_is_research_only(monkeypatch):
    monkeypatch.setattr(science, "MINIMUM_TRAINING_ROWS", 3)
    monkeypatch.setattr(science, "BOOTSTRAP_DRAWS", 100)
    rows = []
    for year in range(2005, 2027):
        for month in range(1, 13):
            observed = date(year, month, 1)
            start = observed
            end = date(9999, 12, 31)
            trend = float((year - 2000) * 12 + month)
            rows.extend([
                science.Observation("INDPRO", observed, start, end, 100.0 + trend + (month % 3)),
                science.Observation("CPIAUCSL", observed, start, end, 200.0 + trend * (1.0 + month / 100.0)),
                science.Observation("DGS10", observed, start, end, 2.0 + month / 20.0),
                science.Observation("T10YIE", observed, start, end, 1.0 + (month % 5) / 20.0),
            ])
    origins = science.origin_sequence(date(2007, 9, 30), date(2015, 12, 31))
    result = science.evaluate(rows, origins)
    assert result["portfolio_authority"] == "none"
    assert [item["claim"] for item in result["claims"]] == list(science.CLAIMS)
    assert all(item["observation_count"] > 0 for item in result["claims"])
