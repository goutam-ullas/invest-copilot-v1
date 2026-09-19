"""What the Price Needs, release 2: the frontier reproduces the read's own
anchors, and the bar in dollars is plain compounding on a level with a source."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import frontier as F
from app.engines.drivers import values as V
from app.engines.drivers import inversion as I
from app.engines.drivers import sensitivity as S
from app.engines.drivers.store import store_structure
from tests.test_driver_values import HIST, _total


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c: dict(HIST))
    monkeypatch.setattr("app.engines.forward_model._compute_wacc", lambda *a, **k: {"wacc": 0.09})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 1e10)
    monkeypatch.setattr("app.engines.expectations.expectations_inversion._fetch_spot", lambda *a, **k: 100.0)
    monkeypatch.setattr("app.engines.drivers.model.segment_layer_from_data",
                        lambda s, c: {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": {"2025": 1.0e9, "2024": 0.9e9}})
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")
    with eng.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT, frame TEXT, accn TEXT)"""))
        c.execute(text("CREATE TABLE IF NOT EXISTS consensus_estimates (symbol TEXT, region TEXT, period_type TEXT, period_end TEXT, "
                       "eps_est_mean REAL, eps_est_high REAL, eps_est_low REAL, rev_est_mean REAL, num_analysts INTEGER, fetched_at TEXT)"))
    with eng.connect() as c:
        store_structure(c, "ACME", "us", _total(), status="active", identity={"ok": True}, authored_by="t")
        for pe, v in (("2025-03-31", 0.10), ("2025-06-30", 0.11), ("2025-09-30", 0.12), ("2025-12-31", 0.12)):
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'revenue_growth', :pe, 'quarterly', :v, 'pct', 'xbrl', 'r', 'q')"), {"pe": pe, "v": v})
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'operating_margin', :pe, 'quarterly', 0.2, 'ratio', 'xbrl', 'r', 'q')"), {"pe": pe})
        c.commit()
    return eng


def _built(conn):
    ctx = V.pricing_context("ACME", conn)
    table = V.build_table("ACME", conn, _total(), ctx)
    I.solve_all(ctx, _total(), table)
    sens = S.measure(ctx, _total(), table, V.observations("ACME", conn))
    return ctx, table, sens


def test_axis_levels_widen_to_include_bar_trend_and_last_print():
    levels = F._levels(-0.21, 0.02, "pct", anchors=[0.17, 0.17])
    assert len(levels) == 7
    assert -0.21 in levels
    assert 0.17 in levels
    assert min(levels) <= -0.21 <= max(levels)
    assert min(levels) <= 0.17 <= max(levels)
    assert max(levels) - min(levels) > 0.30


def test_the_frontier_reproduces_the_reads_own_anchors_to_the_cent(db_engine):
    with db_engine.connect() as c:
        ctx, table, sens = _built(c)
        fr = F.frontier_from(ctx, table, sens)
    assert fr["ok"]
    a, b = fr["axes"]["a"], fr["axes"]["b"]
    assert a["driver_id"] == "revenue_growth" and b["driver_id"] == "operating_margin"
    assert len(a["levels"]) == 7 and len(b["levels"]) == 7 and len(fr["cells"]) == 7 and len(fr["cells"][0]) == 7
    # (trend, trend) is the read's at-trend price exactly; (bar, trend) is spot within the inversion's tolerance.
    assert fr["anchors"]["at_trend"] == pytest.approx(table["trend_price"], abs=0.005)
    if a["bar"] is not None:
        assert fr["anchors"]["at_bar"] == pytest.approx(ctx["spot"], rel=I.TOL * 2)
        assert a["center"] == a["bar"]
    # More growth prices higher along a row; a higher margin prices higher down a column.
    for row in fr["cells"]:
        assert all(row[i] <= row[i + 1] for i in range(6))
    for j in range(7):
        col = [fr["cells"][i][j] for i in range(7)]
        assert all(col[i] <= col[i + 1] for i in range(6))
    for row in fr["states"]:
        assert set(row) <= {"on", "above", "below"}
    assert "never" not in fr["basis"] and "cheap" not in fr["basis"]


def test_the_scale_compounds_a_sourced_level_and_never_divides(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.drivers.cross_entity.counterparties_of", lambda sym, conn=None: {"BIGCO": {"relation": "customer"}})
    monkeypatch.setattr("app.engines.drivers.cross_entity.claims_of", lambda conn, cp, region="us", limit=60: [
        {"source": "10-K", "source_ref": "x", "filed": "2026-07-30", "url": "https://sec.gov/x", "kind": "capex", "title": "Capex guided to $120bn",
         "description": "Capital expenditure for FY26 is expected to be above $120 billion.", "quote": "above $120 billion", "direction": "up", "quantified": True, "is_guidance": True},
        {"source": "call", "source_ref": "y", "filed": "2026-04-30", "url": None, "kind": "demand", "title": "Demand strong",
         "description": "Demand remains strong.", "quote": None, "direction": "up", "quantified": False, "is_guidance": False}])
    with db_engine.connect() as c:
        ctx, table, sens = _built(c)
        sc = F.scale_from("ACME", c, _total(), table, ctx, "revenue_growth")
    assert sc["ok"] and sc["line"] == "revenue" and sc["fy"] == "2025" and sc["level"] == 1.0e9
    tp = table["drivers"]["revenue_growth"]["trend"]["path"]
    expect = 1.0e9
    for t in range(5):
        expect *= 1 + tp[t]
    assert sc["at_trend"][-1] == pytest.approx(expect, rel=1e-9) and len(sc["at_trend"]) == 5
    if table["drivers"]["revenue_growth"]["price_implied"]["value"] is not None:
        assert sc["at_bar"][0] == pytest.approx(1.0e9 * (1 + table["drivers"]["revenue_growth"]["price_implied"]["value"]), rel=1e-9)
    assert [f["counterparty"] for f in sc["stated_figures"]] == ["BIGCO"]           # only the quantified claim
    stated = F._stated_figures("ACME", None)
    assert [f["kind"] for f in stated] == ["capex"]
    assert sc["stated_figures"][0]["is_guidance"] and "does not divide" in sc["basis"]
    margin = F.scale_from("ACME", c if False else db_engine.connect(), _total(), table, ctx, "operating_margin")
    assert not margin["ok"] and "depends on the revenue path" in margin["reason"]


def test_compute_is_cached_and_refuses_a_draft_without_a_bearer(db_engine):
    F._CACHE.clear()
    out = F.compute("ACME")
    assert out["ok"] and out["frontier"]["ok"] and out["scale"]["ok"] and "not advice" in out["note"]
    assert len(F._CACHE) == 1
    with db_engine.connect() as c:
        c.execute(text("UPDATE company_driver_models SET status = 'draft'")); c.commit()
    F._CACHE.clear()
    assert F.compute("ACME", require_active=True) == {"ok": False, "symbol": "ACME", "reason": "no active structure"}
    assert F.compute("ACME", require_active=False)["ok"]


def test_compute_builds_the_frontier_from_the_enriched_read_kernel_context(db_engine, monkeypatch):
    F._CACHE.clear()
    seen = {}
    real_enrich = V.enrich_pricing_context
    real_build = V.build_table

    def enrich(symbol, conn, structure, ctx, region="us"):
        out = real_enrich(symbol, conn, structure, ctx, region)
        out["same_kernel_as_read"] = True
        return out

    def build(symbol, conn, structure, ctx, region="us"):
        seen["same_kernel_as_read"] = ctx.get("same_kernel_as_read")
        seen["has_driver_kernel_context"] = "driver_kernel_context" in ctx
        return real_build(symbol, conn, structure, ctx, region)

    monkeypatch.setattr(V, "enrich_pricing_context", enrich)
    monkeypatch.setattr(V, "build_table", build)
    out = F.compute("ACME")
    assert out["ok"]
    assert seen == {"same_kernel_as_read": True, "has_driver_kernel_context": True}


def test_stated_figures_prefer_spend_kinds_and_spread_counterparties(monkeypatch):
    monkeypatch.setattr("app.engines.drivers.cross_entity.counterparties_of", lambda sym, conn=None: {"A": {}, "B": {}})
    def claims(conn, cp, region="us", limit=60):
        base = {"source": "x", "source_ref": "r", "url": None, "direction": "up", "quantified": True, "is_guidance": False, "description": "d", "title": "t"}
        if cp == "A":
            return [dict(base, kind="commitment", filed="2026-08-01"), dict(base, kind="capex", filed="2026-05-01"),
                    dict(base, kind="demand", filed="2026-07-01"), dict(base, kind="capacity", filed="2026-06-01")]
        return [dict(base, kind="capex", filed="2026-07-15"), dict(base, kind="commitment", filed="2026-08-20")]
    monkeypatch.setattr("app.engines.drivers.cross_entity.claims_of", claims)
    got = F._stated_figures("ACME", None, limit=6)
    assert [(g["counterparty"], g["kind"]) for g in got] == [("B", "capex"), ("A", "capex"), ("A", "capacity"), ("B", "commitment")]


def test_a_second_axis_that_barely_moves_the_price_yields_one_row(db_engine):
    with db_engine.connect() as c:
        ctx, table, sens = _built(c)
    # Make the margin's span a twentieth of the growth line's.
    a = next(x for x in sens if x["driver_id"] == "revenue_growth")
    for x in sens:
        if x["driver_id"] == "operating_margin":
            x["span_pct"] = 0.05 * float(a["span_pct"])
    fr = F.frontier_from(ctx, table, sens)
    assert fr["ok"] and fr["one_row"] is True and fr["axes"]["b"] is None
    assert len(fr["cells"]) == 1 and len(fr["cells"][0]) == 7
    assert "operating_margin" in fr["why_one_row"] or "Operating margin" in fr["why_one_row"] or "moves the price by less than a fifth" in fr["why_one_row"]
    assert fr["anchors"]["at_trend"] == pytest.approx(table["trend_price"], abs=0.005)


def test_ratio_axis_trend_tick_uses_the_reads_nonflat_trend_path(monkeypatch):
    """A margin trend can follow the kernel's own margin path, so the trend tick
    is not necessarily the same as holding the first-year ratio flat."""
    trend_paths = {
        "revenue_growth": [0.10] * V.HORIZON,
        "operating_margin": [0.20, 0.25, 0.27, 0.28, 0.29, 0.30, 0.30, 0.30, 0.30, 0.30],
    }

    def fake_price(_ctx, _structure, paths):
        growth = paths["revenue_growth"]
        margin = paths["operating_margin"]
        # Sensitive to the second margin year: flat 20% is not the trend path.
        return 100.0 + 100.0 * (growth[0] - 0.10) + 1000.0 * ((margin[0] + margin[1]) - 0.45)

    monkeypatch.setattr(V, "price_drivers", fake_price)
    ctx = {"spot": 100.0, "baseline": {"terminal_growth": 0.03}}
    table = {
        "effective_structure": {},
        "trend_paths": trend_paths,
        "trend_price": fake_price(ctx, {}, trend_paths),
        "drivers": {
            "revenue_growth": {
                "label": "Revenue growth",
                "unit": "pct",
                "trend": {"path": trend_paths["revenue_growth"]},
                "reported": {"value": 0.11},
                "price_implied": {"value": 0.10},
            },
            "operating_margin": {
                "label": "Operating margin",
                "unit": "ratio",
                "trend": {"path": trend_paths["operating_margin"]},
                "reported": {"value": 0.20},
                "price_implied": {"value": 0.20},
            },
        },
    }
    sens = [
        {"driver_id": "revenue_growth", "span_pct": 1.0, "shock_size": 0.05},
        {"driver_id": "operating_margin", "span_pct": 0.8, "shock_size": 0.025},
    ]

    fr = F.frontier_from(ctx, table, sens)

    assert fr["ok"]
    assert fr["anchors"]["at_trend"] == pytest.approx(table["trend_price"], abs=1e-9)
