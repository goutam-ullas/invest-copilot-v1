# tests/test_macro_revision_pod.py
"""P6-B: revision-reactive cross-asset sleeve mechanics."""
from __future__ import annotations

import pytest

from app.evals import macro_revision_pod as mrp


def test_weights_from_z_bias_map_and_gross():
    # pure growth-up: SPY +, TLT -, DBC +, GLD 0
    w = mrp.weights_from_z({"gdp_growth": 1.0, "cpi_inflation": 0.0})
    assert w["SPY"] > 0 and w["TLT"] < 0 and w["DBC"] > 0 and "GLD" not in w
    assert sum(abs(v) for v in w.values()) == pytest.approx(1.0)
    # pure inflation-up: GLD +, DBC +, SPY -, TLT -
    w = mrp.weights_from_z({"gdp_growth": 0.0, "cpi_inflation": 1.0})
    assert w["GLD"] > 0 and w["DBC"] > 0 and w["SPY"] < 0 and w["TLT"] < 0
    # zero signal -> flat
    assert mrp.weights_from_z({}) == {}
    # stagflation shock (growth down, inflation up): TLT ambiguous->0? bias sums: TLT = +1-1 = 0
    w = mrp.weights_from_z({"gdp_growth": -1.0, "cpi_inflation": 1.0})
    assert "TLT" not in w and w["SPY"] < 0 and w["GLD"] > 0


def test_signal_at_requires_history_and_standardizes():
    events = {"gdp_growth": [(f"20{10+i:02d}-04-15", 0.1 * ((-1) ** i)) for i in range(10)]}
    # early anchor: fewer than MIN_PRIOR prior revisions -> no signal
    assert mrp.signal_at(events, "2012-06-01") == {}
    z = mrp.signal_at(events, "2019-06-01")
    assert "gdp_growth" in z and abs(z["gdp_growth"]) <= mrp.Z_CLAMP
    # stale-by-one uses the previous vintage's revision (sign flips in this alternating fixture)
    z_stale = mrp.signal_at(events, "2019-06-01", stale_by_one=True)
    assert z_stale["gdp_growth"] == pytest.approx(-z["gdp_growth"], rel=0.5)


def test_revision_events_shared_targets(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        rows = []
        for vintage, vals in (("2024-10-15", {2024: 2.0, 2025: 2.2}), ("2025-04-15", {2025: 1.8, 2026: 1.9})):
            for y, v in vals.items():
                rows.append({"tp": f"{y}-12-31", "v": vintage, "val": v})
        conn.execute(
            text(
                "INSERT INTO macro_expectations (region, source, subject, target_period, vintage_date, value) "
                "VALUES ('us','imf_weo','gdp_growth',:tp,:v,:val)"
            ),
            rows,
        )
        conn.commit()
        events = mrp.revision_events(conn, "gdp_growth")
    # shared target = 2025 only -> revision = 1.8 - 2.2 = -0.4
    assert events == [("2025-04-15", pytest.approx(-0.4))]