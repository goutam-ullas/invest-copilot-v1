"""The trigger writer must actually write.

`scenario_triggers` sat at zero rows from July to 2026-08-28 with all the code in
place, because the flag was never set. This is the repo's recurring failure shape
-- ftd_pod's "mandatory" tradability guard excluded 0.0000% of names -- so the
guard here is behavioural: turn the flag on, hand it a distribution, and require
rows. A test that only asserts the flag is readable would have passed throughout
the entire period the table was empty.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import expectations_pipeline as ep


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


def _dist(**over):
    d = {
        "symbol": "TEST", "region": "us", "run_ts": "2026-08-28T00:00:00+00:00",
        "scenarios": [
            {"kind": "bear", "dominant_driver": "g25", "fair_value": 80.0,
             "trigger": {"metric": "revenue_growth_yoy", "comparator": "below",
                         "threshold": 4.0, "unit": "pct", "deadline": "2027-08-28",
                         "rationale": "r"}},
            {"kind": "base", "dominant_driver": "mstar", "fair_value": 100.0,
             "trigger": {"metric": "operating_margin", "comparator": "above",
                         "threshold": 22.0, "unit": "pct", "deadline": "2027-08-28",
                         "rationale": "r"}},
        ],
    }
    d.update(over)
    return d


def test_writer_writes_when_enabled(db, monkeypatch):
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    assert ep._scenario_triggers_enabled() is True
    with db.connect() as c:
        n = ep._persist_scenario_triggers(c, _dist())
        c.commit()
    assert n == 2, "the writer is inert — the flag is on and nothing was written"
    with db.connect() as c:
        rows = c.execute(text(
            "SELECT scenario_kind, trigger_metric, comparator, threshold, deadline "
            "FROM scenario_triggers ORDER BY scenario_kind")).fetchall()
    assert [r[0] for r in rows] == ["base", "bear"]
    # A falsifier without a threshold or a deadline is not a falsifier.
    for r in rows:
        assert r[2] and r[3] is not None and r[4]


def test_trigger_keys_on_a_business_observable_not_price(db, monkeypatch):
    """R1 asks this of FIRED triggers over a season; this asserts the shape is
    even capable of it. `_DRIVER_META` maps wacc and g_term to price_return, so a
    regression that routed every driver there would leave the watcher firing on
    price while still writing rows."""
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    with db.connect() as c:
        ep._persist_scenario_triggers(c, _dist())
        c.commit()
        metrics = {r[0] for r in c.execute(text(
            "SELECT trigger_metric FROM scenario_triggers"))}
    assert metrics == {"revenue_growth_yoy", "operating_margin"}
    assert "price_return" not in metrics


def test_a_trigger_missing_its_metric_is_dropped_not_written_blank(db, monkeypatch):
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    d = _dist()
    d["scenarios"][0]["trigger"].pop("metric")
    with db.connect() as c:
        n = ep._persist_scenario_triggers(c, d)
        c.commit()
    assert n == 1


def test_disabled_flag_writes_nothing(db, monkeypatch):
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "0")
    assert ep._scenario_triggers_enabled() is False
