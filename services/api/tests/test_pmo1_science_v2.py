from __future__ import annotations

from datetime import date

from app.fund_policy import pmo1_science_v1 as v1
from app.fund_policy import pmo1_science_v2 as v2


def row(series: str, observed: str, start: str, end: str, value: float) -> v1.Observation:
    return v1.Observation(series, date.fromisoformat(observed), date.fromisoformat(start), date.fromisoformat(end), value)


def test_terminal_cutoff_is_series_specific_and_capped():
    rows = [
        row("INDPRO", "2020-01-01", "2020-01-01", "2026-07-17", 1),
        row("CPIAUCSL", "2020-01-01", "2020-01-01", "2026-07-14", 1),
        row("DGS10", "2020-01-01", "2020-01-01", "2026-08-07", 1),
        row("T10YIE", "2020-01-01", "2020-01-01", "2026-08-07", 1),
        row("BAMLH0A0HYM2", "2020-01-01", "2020-01-01", "9999-12-31", 1),
    ]
    cutoffs = v2.terminal_cutoffs(rows)
    assert cutoffs["INDPRO"] == date(2026, 7, 17)
    assert cutoffs["CPIAUCSL"] == date(2026, 7, 14)
    assert cutoffs["BAMLH0A0HYM2"] == v1.ACQUISITION_CUTOFF


def test_terminal_snapshot_resolves_label_that_global_cutoff_cannot():
    rows = [
        row("INDPRO", "2019-01-01", "2019-02-01", "2026-07-17", 90),
        row("INDPRO", "2020-01-01", "2020-02-01", "2026-07-17", 100),
        row("INDPRO", "2021-01-01", "2021-02-01", "2026-07-17", 80),
    ]
    index = v1.VintageIndex(rows)
    origin = date(2020, 2, 29)
    assert v1.label(index, "growth_lower", origin, v1.ACQUISITION_CUTOFF) is None
    cutoffs = {series: date(2026, 7, 17) for series in v1.SERIES}
    assert v2.final_label(index, "growth_lower", origin, cutoffs) == 1


def test_v2_changes_no_training_or_scoring_constants():
    assert v2.v1.CLAIMS == ("growth_lower", "inflation_higher", "real_yield_higher")
    assert v2.v1.MINIMUM_TRAINING_ROWS == 60
    assert v2.v1.RIDGE_PENALTY == 1.0
    assert v2.v1.BOOTSTRAP_DRAWS == 10_000
    assert v2.v1.FAMILY_ALPHA == 0.05

