"""Tests for real_economy_map — the deterministic forward-demand driver map
(Phase 1 of the real-economy depth program). Pure-lookup helpers need no DB;
the value/render helpers read a seeded macro_panel via the existing
get_trend() helper. Every helper must be defensive (no raises)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import real_economy_map as rem


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_macro_panel(conn, rows):
    """rows: list of (indicator, asof_date, value)."""
    for ind, asof, val in rows:
        conn.execute(
            text(
                "INSERT INTO macro_panel (asof_date, indicator, value, source, category, region) "
                "VALUES (:d, :i, :v, 'TEST', 'real_demand', 'US')"
            ),
            {"d": asof, "i": ind, "v": val},
        )
    conn.commit()


# ── Pure lookups (no DB) ──────────────────────────────────────────────

def test_drivers_for_industry_reverse_lookup():
    inds = {d["indicator"] for d in rem.drivers_for_industry("Auto - Manufacturers")}
    assert "auto_saar" in inds


def test_drivers_for_industry_fuzzy_match():
    # exact FMP names + substring variants both resolve
    assert any(d["indicator"] == "semi_production_yoy"
               for d in rem.drivers_for_industry("Semiconductors"))
    assert any(d["indicator"] == "auto_saar"
               for d in rem.drivers_for_industry("Auto - Parts"))


def test_drivers_for_industry_unknown_or_empty():
    assert rem.drivers_for_industry("Banks") == []
    assert rem.drivers_for_industry("") == []
    assert rem.drivers_for_industry(None) == []


def test_drivers_for_sector_union_and_dedup():
    inds = {d["indicator"] for d in rem.drivers_for_sector("Industrials")}
    assert "core_capex_orders_yoy" in inds
    # de-duped by indicator
    all_inds = [d["indicator"] for d in rem.drivers_for_sector("Industrials")]
    assert len(all_inds) == len(set(all_inds))


def test_drivers_for_sector_unmapped_or_none():
    assert rem.drivers_for_sector("Utilities") == []
    assert rem.drivers_for_sector(None) == []


def test_driver_shape_and_direction():
    d = rem.drivers_for_industry("Specialty Retail")[0]
    assert set(d) >= {"indicator", "direction", "lag_months", "mechanism"}
    assert d["direction"] in ("+", "-")
    # retail inv-to-sales is an INVERSE driver
    inv = [x for x in rem.drivers_for_industry("Specialty Retail")
           if x["indicator"] == "retail_inv_to_sales"]
    assert inv and inv[0]["direction"] == "-"


# ── Value helpers (need a seeded macro_panel) ─────────────────────────

def test_drivers_with_values_empty_when_no_panel(db_engine):
    with db_engine.connect() as conn:
        assert rem.drivers_with_values("Auto - Manufacturers", conn=conn) == []


def test_drivers_with_values_with_data(db_engine):
    with db_engine.connect() as conn:
        _seed_macro_panel(conn, [
            ("auto_saar", "2026-01-01", 15.0),
            ("auto_saar", "2026-06-01", 15.6),
        ])
        ds = rem.drivers_with_values("Auto - Manufacturers", conn=conn)
        match = [d for d in ds if d["indicator"] == "auto_saar"]
        assert match and match[0]["value"] == 15.6
        assert "mechanism" in match[0]


def test_drivers_with_values_single_row_fallback(db_engine):
    # One reading only → get_trend returns None, but get_signal fallback keeps it.
    with db_engine.connect() as conn:
        _seed_macro_panel(conn, [("auto_saar", "2026-06-01", 16.5)])
        ds = rem.drivers_with_values("Auto - Manufacturers", conn=conn)
        match = [d for d in ds if d["indicator"] == "auto_saar"]
        assert match and match[0]["value"] == 16.5
        assert match[0]["change_pct"] is None  # no trend with one row


def test_render_demand_context_empty_when_no_data(db_engine):
    with db_engine.connect() as conn:
        assert rem.render_demand_context("Auto - Manufacturers", conn=conn) == ""


def test_render_demand_context_renders_block(db_engine):
    with db_engine.connect() as conn:
        _seed_macro_panel(conn, [
            ("auto_saar", "2026-01-01", 15.0),
            ("auto_saar", "2026-06-01", 15.6),
        ])
        block = rem.render_demand_context("Auto - Manufacturers", conn=conn)
        assert "FORWARD-DEMAND SUBSTRATE" in block
        assert "auto_saar" in block


def test_render_demand_context_never_raises_on_unknown():
    # no conn, unknown industry — must not raise, returns ""
    assert rem.render_demand_context("Nonexistent Industry XYZ") == ""
    assert rem.render_demand_context(None) == ""


def test_cost_drivers_reverse_lookup():
    inds = {d["indicator"] for d in rem.cost_drivers_for_industry("Steel")}
    assert "iron_ore_monthly" in inds or "ppi_metals_yoy" in inds


def test_cost_drivers_direction_is_margin_headwind():
    ds = rem.cost_drivers_for_industry("Steel")
    assert ds
    metals = [d for d in ds if d["indicator"] in ("ppi_metals_yoy", "iron_ore_monthly")]
    assert metals and metals[0]["direction"] == "-"  # rising input = margin headwind


def test_cost_drivers_unknown_or_empty():
    assert rem.cost_drivers_for_industry("Banks") == []
    assert rem.cost_drivers_for_industry(None) == []


def test_cost_drivers_with_values(db_engine):
    with db_engine.connect() as conn:
        _seed_macro_panel(conn, [
            ("ppi_metals_yoy", "2026-01-01", 8.0),
            ("ppi_metals_yoy", "2026-06-01", 11.0),
        ])
        ds = rem.cost_drivers_with_values("Steel", conn=conn)
        match = [d for d in ds if d["indicator"] == "ppi_metals_yoy"]
        assert match and match[0]["value"] == 11.0
        assert "mechanism" in match[0]


def test_render_demand_context_disabled(monkeypatch, db_engine):
    monkeypatch.setattr(rem, "REAL_ECONOMY_MAP_ENABLED", False)
    with db_engine.connect() as conn:
        _seed_macro_panel(conn, [
            ("auto_saar", "2026-01-01", 15.0),
            ("auto_saar", "2026-06-01", 15.6),
        ])
        assert rem.render_demand_context("Auto - Manufacturers", conn=conn) == ""
