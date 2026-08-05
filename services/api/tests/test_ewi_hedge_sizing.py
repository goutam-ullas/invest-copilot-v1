# tests/test_ewi_hedge_sizing.py
"""ewi_hedge:v1 eval mechanics + the LTDC forward-monitor field."""
from __future__ import annotations

import pytest

from app.evals import ewi_hedge_sizing as ehs


def test_band_multiplier_declared_bands():
    assert ehs.band_multiplier(-2.0) == 0.5
    assert ehs.band_multiplier(-0.51) == 0.5
    assert ehs.band_multiplier(-0.5) == 1.0
    assert ehs.band_multiplier(0.0) == 1.0
    assert ehs.band_multiplier(0.5) == 1.0
    assert ehs.band_multiplier(0.51) == 1.5
    assert ehs.band_multiplier(None) == 1.0


def test_expanding_z():
    hist = [0.0] * 19 + [1.0]
    assert ehs._expanding_z(hist[:19], 1.0) is None  # below min_n
    z = ehs._expanding_z(hist, 2.0)
    assert z is not None and z > 3.0
    assert ehs._expanding_z([1.0] * 25, 1.0) is None  # zero variance


def test_ltdc_monitor_field(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from app.migrations.runner import run_migrations
    from app.engines import macro_cycle_state as mcs

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(mcs, "get_engine", lambda: eng)

    with eng.connect() as conn:
        rows = []
        for i in range(60):
            y, q = 2010 + i // 4, (i % 4) * 3 + 3
            d = f"{y:04d}-{q:02d}-28"
            rows.append({"d": d, "v": 130.0 + i * 0.2 + (8.0 if i == 59 else 0.0)})
        conn.execute(
            text(
                "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
                "VALUES ('us','bis','tc_private_pgdp',:d,:v,:d)"
            ),
            rows,
        )
        conn.execute(
            text(
                "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
                "VALUES ('us','bis','dsr_private',:d,:v,:d)"
            ),
            [{"d": r["d"], "v": 12.0 + (3.0 if r is rows[-1] else 0.0)} for r in rows],
        )
        conn.commit()
        out = mcs.compute_ltdc(conn, "us", "2024-12-31")

    assert out["ewi_hedge_pressure_monitor"] > 0.5  # engineered end-spike
    assert out["ewi_hedge_multiplier_monitor"] == 1.5
    assert "monitor_only" in out["ewi_hedge_monitor_status"]