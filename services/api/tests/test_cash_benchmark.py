from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.fund_policy.cash_benchmark import build_cash_benchmark


def test_cash_benchmark_compounds_eonia_then_estr_plus_transition_spread():
    observed = date(2007, 5, 25)
    eonia = []
    while observed < date(2019, 9, 30):
        eonia.append({"TIME_PERIOD": observed.isoformat(), "OBS_VALUE": "3.8"})
        observed += timedelta(days=1)
        while observed.weekday() >= 5:
            observed += timedelta(days=1)
    eonia.append({"TIME_PERIOD": "2019-09-30", "OBS_VALUE": "-0.4"})
    estr = [
        {"TIME_PERIOD": "2019-10-01", "OBS_VALUE": "-0.5"},
        {"TIME_PERIOD": "2019-10-02", "OBS_VALUE": "-0.5"},
    ]

    result = build_cash_benchmark(eonia, estr, as_of_date=date(2019, 10, 2))

    assert result[0] == {"date": "2007-05-25", "value": "100"}
    assert result[-1]["date"] == "2019-10-02"
    assert float(result[-1]["value"]) > 100


def test_cash_benchmark_requires_official_splice_date():
    eonia = [{"TIME_PERIOD": "2007-05-25", "OBS_VALUE": "3.8"}]
    estr = [{"TIME_PERIOD": "2019-10-02", "OBS_VALUE": "-0.5"}]

    with pytest.raises(ValueError, match="splice date"):
        build_cash_benchmark(eonia, estr, as_of_date=date(2019, 10, 2))


def test_cash_benchmark_rejects_sparse_history():
    eonia = [
        {"TIME_PERIOD": (date(2007, 5, 25) + timedelta(days=offset)).isoformat(), "OBS_VALUE": "3.8"}
        for offset in range(0, 4500, 7)
    ]
    estr = [{"TIME_PERIOD": "2019-10-01", "OBS_VALUE": "-0.5"}]

    with pytest.raises(ValueError, match="gap|coverage"):
        build_cash_benchmark(eonia, estr, as_of_date=date(2019, 10, 1))


def test_cash_benchmark_rejects_stale_history():
    start = date(2007, 5, 25)
    end = date(2019, 10, 2)
    rows = [
        {"TIME_PERIOD": (start + timedelta(days=offset)).isoformat(), "OBS_VALUE": "0.1"}
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 5
    ]

    with pytest.raises(ValueError, match="stale"):
        build_cash_benchmark(
            [row for row in rows if row["TIME_PERIOD"] < "2019-10-01"],
            [row for row in rows if row["TIME_PERIOD"] >= "2019-10-01"],
            as_of_date=date(2020, 1, 1),
        )
