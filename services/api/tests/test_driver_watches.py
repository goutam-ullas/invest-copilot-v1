"""Watch series and driver watches: prints with sources, rules over series
and over cross-entity claims, the seeded overcapacity watch."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import watches as W
from app.engines.drivers import press_releases as PR
from app.engines.drivers import cross_entity as XE


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def test_prints_need_a_source_and_rules_read_year_on_year(db_engine):
    with db_engine.connect() as c:
        assert W.seed(c) == {"series": len(W.SERIES), "watches": len(W.DEFAULT_WATCHES)}
        assert W.seed(c)["series"] == len(W.SERIES)                                        # idempotent
        assert W.record_print(c, "gpu_rental_h100_hourly", "2025-09", 3.20, source_ref=None, recorded_by="t") is False
        for period, v in (("2025-09", 3.20), ("2026-08", 2.00), ("2026-09", 1.90)):
            assert W.record_print(c, "gpu_rental_h100_hourly", period, v, source_ref="https://index/x", recorded_by="t")
        cond = {"id": "rental_rates_fall", "kind": "series", "series_id": "gpu_rental_h100_hourly", "rule": {"metric": "yoy", "op": "<", "threshold": -0.30}}
        r = W._series_condition(c, cond)
        assert r["fired"] is True and r["value"] == pytest.approx(1.90 / 3.20 - 1) and r["last_print"]["period"] == "2026-09"
        assert W._series_condition(c, {"id": "x", "kind": "series", "series_id": "dram_contract_price", "rule": {"metric": "yoy", "op": "<", "threshold": 0}})["status"] == "unsourced"


def test_a_fred_series_is_pulled_through_an_injectable_getter(db_engine):
    fake = lambda params: {"observations": [{"date": "2025-07-01", "value": "100.0"}, {"date": "2026-07-01", "value": "97.0"}, {"date": "2026-08-01", "value": "."}]}
    with db_engine.connect() as c:
        W.seed(c)
        r = W.refresh_fred(c, "us_computer_electronics_new_orders", get=fake)
        assert r == {"ok": True, "series_id": "us_computer_electronics_new_orders", "prints": 2}
        cond = {"id": "compute_orders_fall", "kind": "series", "series_id": "us_computer_electronics_new_orders", "rule": {"metric": "yoy", "op": "<", "threshold": 0.0}}
        r = W._series_condition(c, cond)
        assert r["fired"] is True and r["value"] == pytest.approx(-0.03)


def test_the_overcapacity_watch_reads_the_counterparties_claims(db_engine):
    from datetime import date
    today = date.today().isoformat()
    with db_engine.connect() as c:
        W.seed(c)
        for cp, direction in (("MSFT", "down"), ("GOOGL", "down"), ("META", "up")):
            c.execute(text("""INSERT INTO driver_cross_entity_claims (counterparty, region, source, source_ref, filed, kind, title, description, quote, direction, quantified, is_guidance)
                              VALUES (:cp, 'us', 'press_release', :ref, :f, 'capex', 'Capex outlook', 'd', 'q', :dir, 1, 1)"""),
                      {"cp": cp, "ref": f"r-{cp}", "f": today, "dir": direction})
        c.commit()
        ws = W.watches_for(c, "NVDA")
        assert len(ws) == 1 and ws[0]["label"] == "Data-center overcapacity"
        by = {x["id"]: x for x in ws[0]["conditions"]}
        assert by["capex_guidance_down"]["fired"] is True and "2 of 3 counterparties" in by["capex_guidance_down"]["detail"]
        assert by["backlog_stalls"]["fired"] is None and by["backlog_stalls"]["status"] == "no claims yet"
        assert by["rental_rates_fall"]["status"] == "no prints" and by["dc_construction_falls"]["status"] == "unsourced"
        assert ws[0]["fired"] == 1 and ws[0]["answered"] == 1
        assert W.watches_for(c, "AAPL") == []


def test_a_supplier_with_customers_gets_the_template_watch(db_engine, monkeypatch):
    monkeypatch.setattr(W, "counterparties_of", lambda s, conn=None: {"MSFT": {"role": "customer"}, "GOOGL": {"role": "customer"}, "TSM": {"role": "supplier"}}, raising=False)
    import app.engines.drivers.cross_entity as XE2
    monkeypatch.setattr(XE2, "counterparties_of", lambda s, conn=None: {"MSFT": {"role": "customer"}, "GOOGL": {"role": "customer"}})
    st = {"segments": [{"id": "semi", "label": "Semiconductors", "drivers": [{"id": "semi_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "semi_growth"}],
          "margin_drivers": [{"id": "om", "unit": "ratio", "kind": "rate"}], "margin_expr": "om"}
    with db_engine.connect() as c:
        W.seed(c)
        assert W.ensure_template(c, "ACME", structure=st, sector="Technology", industry="Semiconductors") is True
        assert W.ensure_template(c, "ACME", structure=st, sector="Technology", industry="Semiconductors") is False    # idempotent
        ws = W.watches_for(c, "ACME")
    assert len(ws) == 1 and ws[0]["label"] == "Customer spending turns" and ws[0]["driver_id"] == "semi_growth"
    assert [k["id"] for k in ws[0]["conditions"]] == ["capex_guidance_down", "backlog_stalls", "sector_series_falls"]


def test_an_ornn_series_is_stored_as_monthly_means_of_daily_settles(db_engine):
    """Register item 46: the H100 rental watch reads Ornn's daily settles, one print per month."""
    calls = []
    def fake(url, params, headers):
        calls.append((url, params, headers))
        return {"success": True, "gpu_type": "H100 SXM", "access": "public-3mo", "data": [
            {"timestamp": "2026-07-30T00:00:00.000Z", "index_value": 3.0}, {"timestamp": "2026-07-31T00:00:00.000Z", "index_value": 3.2},
            {"timestamp": "2026-08-01T00:00:00.000Z", "index_value": 2.9}, {"timestamp": "2026-08-02T00:00:00.000Z", "index_value": "bad"},
            {"timestamp": "2026-09-09T00:00:00.000Z", "index_value": 2.96}]}
    with db_engine.connect() as c:
        W.seed(c)
        r = W.refresh_ornn(c, "gpu_rental_h100_hourly", get=fake)
        assert r["ok"] and r["prints"] == 3 and r["months"] == ["2026-07", "2026-08", "2026-09"] and r["access"] == "public-3mo"
        assert calls[0][0] == "https://api.ornnai.com/api/gpu/H100 SXM/index-history" and "startDate" in calls[0][1]
        ps = {p["period"]: p for p in W.prints(c, "gpu_rental_h100_hourly")}
        assert ps["2026-07"]["value"] == pytest.approx(3.1) and ps["2026-08"]["value"] == pytest.approx(2.9) and ps["2026-09"]["value"] == pytest.approx(2.96)
        assert ps["2026-07"]["source_ref"] == "ornn:H100 SXM:2 settles"
        cond = {"id": "rental_rates_fall", "kind": "series", "series_id": "gpu_rental_h100_hourly", "rule": {"metric": "yoy", "op": "<", "threshold": -0.30}}
        r = W._series_condition(c, cond)
        assert r["status"] == "too short" and r["last_print"]["period"] == "2026-09"      # a year of prints is needed before the rule reads
        assert W.refresh_ornn(c, "dram_contract_price", get=fake)["ok"] is False
        assert W.refresh_all(c, get=lambda p: {"observations": []}, get_ornn=fake)["gpu_rental_h100_hourly"]["ok"] is True
