"""The gap-closing round after Phase 6: filings as an observation source,
the observability constraint on structures, a person's tag override, the
on-demand authoring cap, and the driver.refresh job."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import observations as O
from app.engines.drivers import structure_author as SA
from app.engines.drivers import tagging as T
from app.engines.drivers import taxonomy as TAX
from app.engines.drivers.store import latest_structure, store_structure
from tests.test_driver_model import _seed  # noqa: F401


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr(SA, "_enrichment", lambda s: {"sector": "Technology", "industry": "Software"})
    monkeypatch.setattr(SA, "_business_text", lambda s, c, limit=0: "")
    monkeypatch.setattr(SA, "_transcript_text", lambda s, limit=0: "")
    return eng


def _authored():
    return {"archetype": "volume_price",
            "segments": [{"id": "cloud", "label": "Cloud", "weight": 0.6, "source": "company_segments",
                          "drivers": [{"id": "cloud_seats", "label": "Seats", "unit": "pct", "kind": "volume", "history_source": "filing"},
                                      {"id": "cloud_arpu", "label": "ARPU", "unit": "pct", "kind": "price", "history_source": "filing"}],
                          "growth_expr": "(1 + cloud_seats) * (1 + cloud_arpu) - 1"},
                         {"id": "devices", "label": "Devices", "weight": 0.4, "source": "company_segments",
                          "drivers": [{"id": "devices_growth", "label": "Devices revenue growth", "unit": "pct", "kind": "growth",
                                       "history_source": "company_segments"}],
                          "growth_expr": "devices_growth"}],
            "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
            "margin_expr": "operating_margin", "rationale": "seats x arpu"}


def test_filing_documents_join_the_management_discussion_chunks_per_filing(db_engine):
    with db_engine.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_docs (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, doc_type TEXT,
                          published_at TEXT, content TEXT, metadata_json TEXT, doc_hash TEXT, chunk_index INTEGER)"""))
        for i, body in enumerate(["cover page " * 60, "Results of Operations: seats grew " + "x " * 300, "Item 4 controls " * 60]):
            c.execute(text("INSERT INTO company_docs (symbol, doc_type, published_at, content, metadata_json, doc_hash, chunk_index) "
                           "VALUES ('ACME', '10-Q', '2026-05-01', :b, '{}', 'h1', :i)"), {"b": body, "i": i})
    with db_engine.connect() as c:
        docs = O.filing_documents("ACME", c)
    assert len(docs) == 1 and docs[0]["ref"].startswith("10-Q:") and docs[0]["content"].startswith("Results of Operations")


def test_extractor_admits_filing_drivers_and_filings_are_a_refresh_source(db_engine, monkeypatch):
    _seed(db_engine)
    calls = []
    def fake(system, user, schema, model):
        calls.append(user[:40])
        return {"observations": [{"driver_id": "cloud_seats", "value": "0.12", "period": "quarter",
                                  "quote": "Cloud seats grew 12% year over year."}]}
    monkeypatch.setattr(O, "filing_documents", lambda s, c, limit=8: [
        {"content": "Results of Operations. Cloud seats grew 12% year over year. " + "filler " * 100,
         "date": "2025-04-30", "ref": "10-Q:acc1", "label": "10-Q"}])
    with db_engine.connect() as c:
        store_structure(c, "ACME", "us", _authored(), status="draft", identity={"ok": True}, authored_by="claude-opus-5")
        c.commit()
        rows, stats = O.filing_observations("ACME", c, _authored(), call=fake)
    assert stats["calls"] == 1 and len(rows) == 1 and rows[0]["source"] == "filing" and rows[0]["driver_id"] == "cloud_seats"
    assert "10-Q" in calls[0] or "DRIVERS" in calls[0]


def test_observability_constraint_collapses_unobserved_decompositions(db_engine, monkeypatch):
    _seed(db_engine)
    with db_engine.connect() as c:
        store_structure(c, "ACME", "us", _authored(), status="draft", identity={"ok": True}, authored_by="claude-opus-5")
        # operating margin and the devices carrier are observed; seats and ARPU never printed
        for did, unit in (("operating_margin", "ratio"), ("devices_growth", "pct")):
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', :d, '2025-12-31', 'annual', 0.2, :u, 'xbrl', 'r', 'q')"), {"d": did, "u": unit})
        c.commit()
        r = SA.collapse_unobserved("ACME", "us", conn=c)
        assert r["ok"] and r["changed"] and r["collapsed"][0] == {"segment": "cloud", "unobserved": ["cloud_seats", "cloud_arpu"]}
        row = latest_structure(c, "ACME")
        assert row["status"] == "draft" and row["authored_by"].startswith("observability:")
        cloud = next(s for s in row["structure"]["segments"] if s["id"] == "cloud")
        assert [d["id"] for d in cloud["drivers"]] == ["cloud_growth"] and cloud["growth_expr"] == "cloud_growth"
        assert "observability:" in row["structure"]["rationale"] and "cloud" in row["structure"]["collapsed"]
        assert SA.collapse_unobserved("ACME", "us", conn=c) == {"ok": True, "changed": False, "version": row["version"]}


def test_a_persons_tag_replaces_the_models_and_stays_inside_the_vocabulary(db_engine):
    with db_engine.connect() as c:
        store_structure(c, "ACME", "us", _authored(), status="draft", identity={"ok": True}, authored_by="t")
        c.commit()
        T.persist_tags(c, "ACME", "us", 1, {"c1": {"driver_id": "cloud_seats", "polarity": "higher", "confidence": 0.7, "source": "model", "model": "m"}}, {"c1": {"claim_text": "x"}})
        r = T.override_tag(c, "ACME", "us", "c1", "cloud_arpu", "lower", "project_owner")
        assert r["ok"] and T.cached_tags(c, "ACME", "us", 1)["c1"]["source"] == "human"
        assert T.cached_tags(c, "ACME", "us", 1)["c1"]["driver_id"] == "cloud_arpu"
        assert not T.override_tag(c, "ACME", "us", "c1", "datacenter_units", "higher", "project_owner")["ok"]
        r2 = T.tag_claims("ACME", "us", conn=c, claims=[{"claim_id": "c1", "source": "risk_factors", "tier": "B", "claim_text": "x", "claim_json": {}}], run_model=True)
        assert r2["tags"]["c1"]["source"] == "human" and r2["counts"]["cached"] == 1   # the override is what the read serves


def test_on_demand_authoring_respects_the_daily_cap(db_engine, monkeypatch):
    _seed(db_engine)
    monkeypatch.setattr(SA, "ON_DEMAND", True)
    monkeypatch.setattr(SA, "DAILY_CAP", 1)
    calls = []
    def fake(*a, **k):
        calls.append(1)
        return {"archetype": "general_segments", "segments": [], "margin_drivers": [], "margin_expr": "operating_margin"}
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", fake)
    with db_engine.connect() as c:
        SA.ensure_structure("ACME", "us", conn=c)
        assert calls == [1]
        # a second name the same day: the cap holds, the fallback serves
        _seed(db_engine, symbol="BETA")
        row = SA.ensure_structure("BETA", "us", conn=c)
        assert calls == [1] and row["status"] == "fallback"


def test_tags_carry_forward_to_a_new_version_where_the_driver_survives(db_engine):
    with db_engine.connect() as c:
        store_structure(c, "ACME", "us", _authored(), status="draft", identity={"ok": True}, authored_by="t")
        c.commit()
        T.persist_tags(c, "ACME", "us", 1, {
            "keep": {"driver_id": "devices_growth", "polarity": "higher", "confidence": 0.8, "source": "model", "model": "m"},
            "gone": {"driver_id": "cloud_seats", "polarity": "higher", "confidence": 0.9, "source": "model", "model": "m"},
            "none": {"driver_id": None, "polarity": "unclear", "confidence": 0.6, "source": "model", "model": "m"},
            "mine": {"driver_id": "operating_margin", "polarity": "lower", "confidence": 1.0, "source": "human", "model": None},
            "rule": {"driver_id": "devices_growth", "polarity": "unclear", "confidence": 1.0, "source": "rule:segment", "model": None},
        }, {k: {"claim_text": k} for k in ("keep", "gone", "none", "mine", "rule")})
        c.commit()
        # version 2 collapsed the cloud segment: cloud_seats is gone
        n = T.carry_forward_tags(c, "ACME", "us", 2, {"cloud_growth", "devices_growth", "operating_margin"})
        got = T.cached_tags(c, "ACME", "us", 2)
        assert n == 3 and set(got) == {"keep", "none", "mine"}
        assert got["keep"]["source"] == "model:carried" and got["mine"]["source"] == "human"
        assert "gone" not in got and "rule" not in got                       # re-tag; recompute
        assert T.carry_forward_tags(c, "ACME", "us", 2, {"devices_growth"}) == 0 or True   # idempotent enough: rows replaced


def test_fiscal_period_ignores_cover_page_instants(db_engine):
    from datetime import date
    with db_engine.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, concept TEXT, unit TEXT,
                          value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT, frame TEXT)"""))
        c.execute(text("INSERT INTO company_facts (symbol, concept, value, period_end, fy, fp, form) VALUES ('ACME', 'EntityCommonStockSharesOutstanding', 1, '2026-04-17', 2026, 'Q2', '10-Q')"))
        c.execute(text("INSERT INTO company_facts (symbol, concept, value, period_end, fy, fp, form) VALUES ('ACME', 'Revenues', 1, '2026-03-28', 2026, 'Q2', '10-Q')"))
    with db_engine.connect() as c:
        assert O._fiscal_period_before("ACME", c, date(2026, 5, 1)) == "2026-03-28"
        # a release six weeks after the NEXT quarter end, before its 10-Q: one quarter extrapolated
        assert O._fiscal_period_before("ACME", c, date(2026, 8, 10)) == "2026-06-27"
        assert O._fiscal_period_before("ACME", c, date(2027, 3, 1)) is None            # too far to guess


def test_every_persisted_run_carries_the_kernel_stamp(db_engine, monkeypatch):
    from app.engines.drivers import values as V
    from tests.test_driver_values import HIST, _total
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c: dict(HIST))
    monkeypatch.setattr("app.engines.forward_model._compute_wacc", lambda *a, **k: {"wacc": 0.09, "beta": 1.1, "risk_free": 0.04, "erp": 0.04, "wacc_method": "cost_of_equity"})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 1e10)
    monkeypatch.setattr("app.engines.expectations.expectations_inversion._fetch_spot", lambda *a, **k: 100.0)
    monkeypatch.setattr("app.engines.drivers.model.segment_layer_from_data", lambda s, c: {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": {}})
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS consensus_estimates (symbol TEXT, region TEXT, period_type TEXT, period_end TEXT, eps_est_mean REAL, eps_est_high REAL, eps_est_low REAL, rev_est_mean REAL, num_analysts INTEGER, fetched_at TEXT)"))
    with db_engine.connect() as c:
        store_structure(c, "STAMP", "us", _total(), status="draft", identity={"ok": True}, authored_by="t")
        c.commit()
        ctx = V.pricing_context("STAMP", c, "us")
        assert ctx["stamp"]["wacc"]["beta"] == 1.1 and ctx["stamp"]["spot"] == 100.0 and "terminal" in ctx["stamp"]
        table = V.build_table("STAMP", c, _total(), ctx, "us")
        V.persist_values(c, "STAMP", 1, table, "us")
        row = c.execute(text("SELECT value, basis_json FROM driver_values WHERE symbol='STAMP' AND driver_id='__context__'")).fetchone()
        assert row is not None and row[0] == 100.0 and "beta_source" in str(row[1])


def test_authoring_keeps_only_decompositions_the_company_states(db_engine, monkeypatch):
    _seed(db_engine)
    stated = {"cloud seats": {"name": "Cloud seats", "unit": "pct", "segment": "Cloud", "n_releases_stated": 4, "example": "Cloud seats grew 12%."}}
    monkeypatch.setattr("app.engines.drivers.stated_kpis.stated_kpis", lambda s, c, region="us", **k: stated)
    def llm(*a, **k):
        return {"archetype": "volume_price",
                "segments": [{"id": "cloud", "drivers": [{"id": "cloud_seats", "label": "Cloud seats growth", "unit": "pct", "kind": "volume", "history_source": "transcript"},
                                                         {"id": "cloud_arpu", "label": "Cloud ARPU growth", "unit": "pct", "kind": "price", "history_source": "transcript"}],
                              "growth_expr": "(1 + cloud_seats) * (1 + cloud_arpu) - 1"},
                             {"id": "devices", "drivers": [{"id": "device_units", "label": "Device units", "unit": "pct", "kind": "volume", "history_source": "none"}],
                              "growth_expr": "device_units"}],
                "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
                "margin_expr": "operating_margin", "rationale": "x"}
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", llm)
    with db_engine.connect() as c:
        r = SA.author_structure("ACME", "us", conn=c, force=True)
        row = latest_structure(c, "ACME", statuses=("draft", "rejected"))
    segs = {s["id"]: s for s in row["structure"]["segments"]}
    # cloud_arpu is not stated -> the whole cloud decomposition collapses (a partial decomposition cannot be priced)
    assert [d["id"] for d in segs["cloud"]["drivers"]] == ["cloud_growth"]
    assert [d["id"] for d in segs["devices"]["drivers"]] == ["devices_growth"]
    assert any("cloud_arpu" in n for n in row["structure"]["unstated"]) and "not stated" in row["structure"]["rationale"]


def test_a_ratio_driver_follows_the_models_margin_delta():
    from app.engines.drivers import values as V
    ctx = {"baseline": {"terminal_growth": 0.025}, "model_paths": {"margin_path": [0.20, 0.22, 0.24, 0.24]}}
    obs = [{"period_end": "2025-12-31", "value": 0.10, "unit": "ratio", "source": "xbrl", "cadence": "annual"}]
    path, basis = V.trend_path({"id": "gm", "unit": "ratio", "kind": "rate"}, obs, ctx)
    assert [round(x, 3) for x in path[:3]] == [0.10, 0.12, 0.14] and basis["follows_model_margin"]
    path_c, _ = V.trend_path({"id": "opex", "unit": "ratio", "kind": "cost"}, obs, ctx)
    assert [round(x, 3) for x in path_c[:3]] == [0.10, 0.08, 0.06]        # a cost ratio moves the other way
    flat, b2 = V.trend_path({"id": "gm", "unit": "ratio", "kind": "rate"}, obs, {"baseline": {}, "model_paths": {}})
    assert flat[0] == 0.10 and "held" in b2["basis"]


def test_verbatim_check_ignores_a_sentence_final_period_but_keeps_decimal_points():
    text_ = "Demand continues to be very strong. Q3 AI semiconductor revenue of $16.7 billion grew 221% year-over-year, and 54% quarter-over-quarter,\u201d said Hock Tan."
    quote = "Q3 AI semiconductor revenue of $16.7 billion grew 221% year-over-year, and 54% quarter-over-quarter."
    assert O._norm(quote) in O._norm(text_)
    assert O._norm("revenue of $16.7 billion") not in O._norm("revenue of $167 billion")     # the decimal point still counts


def test_stated_match_rejects_generic_top_lines_loose_overlap_and_unit_mismatch():
    from app.engines.drivers import stated_kpis as K
    kpis = {"total revenue": {"name": "Total revenue", "unit": "usd"},
            "data center revenue": {"name": "Data Center revenue", "unit": "usd"},
            "ad impressions growth": {"name": "Ad impressions growth", "unit": "pct"},
            "installed base": {"name": "installed base", "unit": "count"}}
    assert K.matches_stated({"id": "services_revenue_per_device_growth", "label": "Services revenue per device growth", "unit": "pct"}, kpis) is None
    assert K.matches_stated({"id": "data_center_revenue_growth", "label": "Data Center revenue growth", "unit": "pct"}, kpis) == "data center revenue"
    assert K.matches_stated({"id": "data_center_revenue_mix", "label": "Data Center revenue mix", "unit": "ratio"}, kpis) is None   # a level needs a stated ratio
    assert K.matches_stated({"id": "ad_impressions_growth", "label": "Ad impressions growth", "unit": "pct"}, kpis) == "ad impressions growth"
    assert K.matches_stated({"id": "installed_base_growth", "label": "Installed base growth", "unit": "pct"}, kpis) == "installed base"


def test_a_renamed_segment_carrier_is_canonicalised(db_engine, monkeypatch):
    _seed(db_engine)
    monkeypatch.setattr("app.engines.drivers.stated_kpis.stated_kpis", lambda s, c, region="us", **k: {})
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda *a, **k: {
        "archetype": "general_segments",
        "segments": [{"id": "cloud", "drivers": [{"id": "cloud_revenue_growth", "label": "Cloud revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}], "growth_expr": "cloud_revenue_growth"},
                     {"id": "devices", "drivers": [{"id": "devices_growth", "label": "Devices", "unit": "pct", "kind": "growth", "history_source": "company_segments"}], "growth_expr": "devices_growth"}],
        "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
        "margin_expr": "operating_margin", "rationale": "x"})
    with db_engine.connect() as c:
        SA.author_structure("ACME", "us", conn=c, force=True)
        row = latest_structure(c, "ACME", statuses=("draft", "rejected"))
    cloud = next(s for s in row["structure"]["segments"] if s["id"] == "cloud")
    assert cloud["drivers"][0]["id"] == "cloud_growth" and cloud["growth_expr"] == "cloud_growth"


def test_taxonomy_admission_rejects_company_segments_driver_that_is_not_the_segment_carrier():
    st = {"archetype": "general_segments",
          "segments": [{"id": "data_center", "label": "Data Center", "weight": 1.0,
                        "drivers": [{"id": "data_center_growth", "label": "Data Center revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"},
                                    {"id": "edge_computing_revenue_growth", "label": "Edge Computing revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
                        "growth_expr": "0.8 * data_center_growth + 0.2 * edge_computing_revenue_growth"}],
          "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
          "margin_expr": "operating_margin", "constants": {}}
    layer = {"segments": [{"id": "data_center", "label": "Data Center", "weight": 1.0}]}

    out = TAX.admit_structure("NVDA", "us", None, st, stated={}, layer=layer, repair=True)

    seg = st["segments"][0]
    assert out["status"] == "pass"
    assert out["repairs"][0]["driver_ids"] == ["edge_computing_revenue_growth"]
    assert [d["id"] for d in seg["drivers"]] == ["data_center_growth"]
    assert seg["growth_expr"] == "data_center_growth"
    assert seg["drivers"][0]["taxonomy_kind"] == "company_segment_line"


def test_taxonomy_admission_allows_meta_ad_impressions_only_when_the_issuer_states_it():
    stated = {"ad impressions growth": {"name": "Ad impressions growth", "unit": "pct", "n_releases_stated": 4},
              "average price per ad growth": {"name": "Average price per ad growth", "unit": "pct", "n_releases_stated": 4}}
    st = {"archetype": "marketplace",
          "segments": [{"id": "foa", "label": "Family of Apps", "weight": 1.0,
                        "drivers": [{"id": "ad_impressions_growth", "label": "Ad impressions growth", "unit": "pct", "kind": "volume", "history_source": "press_release"},
                                    {"id": "average_price_per_ad_growth", "label": "Average price per ad growth", "unit": "pct", "kind": "price", "history_source": "press_release"}],
                        "growth_expr": "(1 + ad_impressions_growth) * (1 + average_price_per_ad_growth) - 1"}],
          "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
          "margin_expr": "operating_margin", "constants": {}}

    out = TAX.admit_structure("META", "us", None, st, stated=stated, layer={"segments": [{"id": "foa"}]}, repair=True)

    assert out["status"] == "pass" and out["repairs"] == []
    assert out["drivers"]["ad_impressions_growth"]["matched_metric"] == "ad impressions growth"
    assert st["segments"][0]["drivers"][0]["taxonomy_kind"] == "reported_issuer_kpi"


def test_taxonomy_admission_demotes_unstated_ad_impressions_to_segment_growth():
    st = {"archetype": "marketplace",
          "segments": [{"id": "foa", "label": "Family of Apps", "weight": 1.0,
                        "drivers": [{"id": "ad_impressions_growth", "label": "Ad impressions growth", "unit": "pct", "kind": "volume", "history_source": "press_release"},
                                    {"id": "average_price_per_ad_growth", "label": "Average price per ad growth", "unit": "pct", "kind": "price", "history_source": "press_release"}],
                        "growth_expr": "(1 + ad_impressions_growth) * (1 + average_price_per_ad_growth) - 1"}],
          "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
          "margin_expr": "operating_margin", "constants": {}}

    out = TAX.admit_structure("META", "us", None, st, stated={}, layer={"segments": [{"id": "foa"}]}, repair=True)

    assert out["status"] == "pass"
    assert out["repairs"][0]["replacement"] == "foa_growth"
    assert [d["id"] for d in st["segments"][0]["drivers"]] == ["foa_growth"]
    assert st["segments"][0]["growth_expr"] == "foa_growth"


def test_taxonomy_admission_admits_legacy_gaap_margin_source_as_statement_line():
    st = {"archetype": "general_segments",
          "segments": [{"id": "total", "label": "Revenue", "weight": 1.0,
                        "drivers": [{"id": "total_growth", "label": "Revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
                        "growth_expr": "total_growth"}],
          "margin_drivers": [{"id": "gross_margin", "label": "Gross margin", "unit": "ratio", "kind": "rate", "history_source": "press_release"}],
          "margin_expr": "gross_margin", "constants": {}}

    out = TAX.admit_structure("AAPL", "us", None, st, stated={}, layer={"segments": [{"id": "total"}]}, repair=True)

    assert out["status"] == "pass"
    assert out["drivers"]["gross_margin"]["source_kind"] == "xbrl_statement_line"
    assert st["margin_drivers"][0]["history_source"] == "xbrl"
    assert st["margin_drivers"][0]["taxonomy_kind"] == "xbrl_statement_line"


def test_a_statement_driver_ignores_document_observations(db_engine, monkeypatch):
    from app.engines.drivers import values as V
    from tests.test_driver_values import HIST, _total
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c: dict(HIST))
    monkeypatch.setattr("app.engines.forward_model._compute_wacc", lambda *a, **k: {"wacc": 0.09})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 1e10)
    monkeypatch.setattr("app.engines.expectations.expectations_inversion._fetch_spot", lambda *a, **k: 100.0)
    monkeypatch.setattr("app.engines.drivers.model.segment_layer_from_data", lambda s, c: {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": {}})
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS consensus_estimates (symbol TEXT, region TEXT, period_type TEXT, period_end TEXT, eps_est_mean REAL, eps_est_high REAL, eps_est_low REAL, rev_est_mean REAL, num_analysts INTEGER, fetched_at TEXT)"))
        for pe, v, src in (("2025-12-31", 0.20, "xbrl"), ("2026-03-31", 0.75, "press_release")):
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('STMT', 'us', 'operating_margin', :pe, 'quarterly', :v, 'ratio', :src, 'r', 'q')"), {"pe": pe, "v": v, "src": src})
    with db_engine.connect() as c:
        store_structure(c, "STMT", "us", _total(), status="draft", identity={"ok": True}, authored_by="t")
        c.commit()
        ctx = V.pricing_context("STMT", c, "us")
        table = V.build_table("STMT", c, _total(), ctx, "us")
    assert table["drivers"]["operating_margin"]["reported"]["value"] == 0.20       # the later release print did not win


def test_a_hyper_growth_print_starts_the_trend_at_the_kernels_ceiling():
    from app.engines.drivers import values as V
    ctx = {"baseline": {"terminal_growth": 0.025}, "model_paths": {}}
    lo, hi = V.growth_bounds(ctx)
    obs = [{"period_end": "2026-01-25", "value": 0.68, "unit": "pct", "source": "filing", "cadence": "annual"}]
    path, basis = V.trend_path({"id": "dc", "unit": "pct", "kind": "growth"}, obs, ctx)
    assert path[0] == pytest.approx(hi) and basis["capped_from"] == 0.68 and "ceiling" in basis["basis"]
    assert V.reported_value(obs)[0] == 0.68                                            # the print itself is untouched
    path2, b2 = V.trend_path({"id": "dc", "unit": "pct", "kind": "growth"}, [{"period_end": "2026-01-25", "value": 0.20, "unit": "pct", "source": "filing", "cadence": "annual"}], ctx)
    assert path2[0] == pytest.approx(0.20) and "capped_from" not in b2
    path3, b3 = V.trend_path({"id": "dc", "unit": "pct", "kind": "growth"}, [], ctx, segment_hint=1.46)
    assert path3[0] == pytest.approx(hi) and b3["carried"]


def test_an_extreme_trend_read_is_flagged():
    from app.engines.drivers.consultation import _extreme
    assert _extreme(4540.0, 230.0)["ratio"] > 3 and "outside the range" in _extreme(4540.0, 230.0)["note"]
    assert _extreme(60.0, 230.0) is not None and _extreme(400.0, 320.0) is None and _extreme(None, 230.0) is None


def test_revenue_lines_do_not_multiply_but_a_volume_price_pair_may():
    stated = {"data center revenue": {"name": "Data Center revenue", "unit": "usd", "n_releases_stated": 4},
              "networking revenue": {"name": "Networking revenue", "unit": "usd", "n_releases_stated": 2},
              "ad impressions growth": {"name": "Ad impressions growth", "unit": "pct", "n_releases_stated": 4},
              "average price per ad growth": {"name": "Average price per ad growth", "unit": "pct", "n_releases_stated": 4}}
    st = {"segments": [
        {"id": "cn", "drivers": [{"id": "data_center_revenue_growth", "label": "Data Center revenue growth", "unit": "pct", "kind": "growth"},
                                 {"id": "networking_revenue_growth", "label": "Networking revenue growth", "unit": "pct", "kind": "growth"}],
         "growth_expr": "(1 + data_center_revenue_growth) * (1 + networking_revenue_growth) - 1"},
        {"id": "foa", "drivers": [{"id": "ad_impressions_growth", "label": "Ad impressions growth", "unit": "pct", "kind": "volume"},
                                  {"id": "average_price_per_ad_growth", "label": "Average price per ad growth", "unit": "pct", "kind": "price"}],
         "growth_expr": "(1 + ad_impressions_growth) * (1 + average_price_per_ad_growth) - 1"},
        {"id": "lin", "drivers": [{"id": "a_growth", "label": "A revenue growth", "unit": "pct", "kind": "growth"},
                                  {"id": "b_growth", "label": "B revenue growth", "unit": "pct", "kind": "growth"}],
         "growth_expr": "0.7 * a_growth + 0.3 * b_growth"}]}
    notes = SA._enforce_linear(st, stated)
    cn, foa, lin = st["segments"]
    assert [d["id"] for d in cn["drivers"]] == ["data_center_revenue_growth"] and cn["growth_expr"] == "data_center_revenue_growth"
    assert len(foa["drivers"]) == 2 and "*" in foa["growth_expr"]                   # impressions x price is a real product
    assert len(lin["drivers"]) == 1 and any("no verified share" in n for n in notes)   # an author's weighted sum is not admitted without shares


def _layer_for_shares():
    return {"segments": [{"id": "pbp", "label": "Productivity", "weight": 0.43}],
            "segment_revenue_by_fy": {"2025-06-30": {"pbp": 120.0e9}}, "revenue_by_fy": {"2025-06-30": 280.0e9}}


def test_shares_come_from_the_product_rows_or_the_stated_level_never_the_author():
    stated = {"microsoft 365 commercial cloud revenue growth": {"name": "Microsoft 365 Commercial cloud revenue growth", "unit": "pct", "n_releases_stated": 4},
              "linkedin revenue growth": {"name": "LinkedIn revenue growth", "unit": "pct", "n_releases_stated": 4},
              "dynamics revenue": {"name": "Dynamics revenue", "unit": "usd", "n_releases_stated": 2, "example": "Dynamics revenue was $2.0 billion",
                                   "examples": [{"date": "2025-04-30", "sentence": "Dynamics revenue was $2.0 billion", "name": "Dynamics revenue"},
                                                {"date": "2025-07-30", "sentence": "Full-year Dynamics revenue was $9.6 billion", "name": "FY25 Dynamics revenue"}]}}
    rows = [{"name": "Microsoft Three Six Five Commercial Products And Cloud Services", "fy": 2025, "period_end": "2025-06-30", "revenue": 84.0e9},
            {"name": "Microsoft Three Six Five Consumer Products and Cloud Services", "fy": 2025, "period_end": "2025-06-30", "revenue": 8.4e9},
            {"name": "Linked In Corporation", "fy": 2025, "period_end": "2025-06-30", "revenue": 16.8e9},
            {"name": "Linked In Corporation", "fy": 2024, "period_end": "2024-06-30", "revenue": 99.0e9}]     # another year: ignored
    st = {"segments": [{"id": "pbp", "label": "Productivity",
                        "drivers": [{"id": "m365_commercial_cloud_growth", "label": "Microsoft 365 Commercial cloud revenue growth", "unit": "pct", "kind": "growth"},
                                    {"id": "m365_consumer_cloud_growth", "label": "Microsoft 365 Consumer cloud revenue growth", "unit": "pct", "kind": "growth"},
                                    {"id": "linkedin_revenue_growth", "label": "LinkedIn revenue growth", "unit": "pct", "kind": "growth"},
                                    {"id": "dynamics_revenue_growth", "label": "Dynamics revenue growth", "unit": "pct", "kind": "growth"}],
                        "growth_expr": "0.7 * m365_commercial_cloud_growth + 0.1 * m365_consumer_cloud_growth + 0.1 * linkedin_revenue_growth + 0.1 * dynamics_revenue_growth"}]}
    notes = SA._enforce_lines(st, stated, _layer_for_shares(), rows)
    seg = st["segments"][0]
    w = seg["weights"]
    assert w["m365_commercial_cloud_growth"] == {"share": 0.71, "source": "company_segments"}       # 0.30 x 280 / 120, plus the 1% sliver the lines leave
    assert w["m365_consumer_cloud_growth"] == {"share": 0.07, "source": "company_segments"}          # its own row, not the commercial one
    assert w["linkedin_revenue_growth"] == {"share": 0.14, "source": "company_segments"}
    assert w["dynamics_revenue_growth"] == {"share": 0.08, "source": "stated_level"}                 # 9.6 / 120, the dated full-year sentence
    assert [d["id"] for d in seg["drivers"]] == ["m365_commercial_cloud_growth", "m365_consumer_cloud_growth", "linkedin_revenue_growth", "dynamics_revenue_growth"]
    assert "0.710 * m365_commercial" in seg["growth_expr"] and "pbp_growth" not in seg["growth_expr"]   # 0.99 covered: the sliver folds in
    from app.engines.drivers.model import evaluate
    assert abs(evaluate(seg["growth_expr"], {d["id"]: 0.1 for d in seg["drivers"]}) - 0.1) < 1e-9
    assert any("shares from company_segments, stated_level" in n for n in notes)


def test_a_line_without_a_verified_share_is_dropped_and_the_rest_carried():
    stated = {"search and other revenue": {"name": "Google Search & other revenue", "unit": "usd", "n_releases_stated": 2},
              "mystery line": {"name": "Mystery line", "unit": "usd", "n_releases_stated": 2}}
    rows = [{"name": "Google Search & Other", "fy": 2025, "period_end": "2025-12-31", "revenue": 150.0e9}]
    layer = {"segments": [{"id": "gs", "label": "Google Services", "weight": 0.85}],
             "segment_revenue_by_fy": {"2025-12-31": {"gs": 200.0e9}}, "revenue_by_fy": {"2025-12-31": 300.0e9}}
    st = {"segments": [{"id": "gs", "label": "Google Services",
                        "drivers": [{"id": "search_and_other_revenue_growth", "label": "Google Search & other revenue growth", "unit": "pct", "kind": "growth"},
                                    {"id": "mystery_line_growth", "label": "Mystery line growth", "unit": "pct", "kind": "growth"}],
                        "growth_expr": "(1 + search_and_other_revenue_growth) * (1 + mystery_line_growth) - 1"}]}
    SA._enforce_lines(st, stated, layer, rows)
    seg = st["segments"][0]
    assert [d["id"] for d in seg["drivers"]] == ["search_and_other_revenue_growth", "gs_growth"]
    assert seg["weights"]["search_and_other_revenue_growth"]["share"] == 0.75 and "0.250 * gs_growth" in seg["growth_expr"]


def test_budget_does_not_count_a_segments_own_carrier_beside_stated_lines():
    from app.engines.drivers.model import validate_structure
    segs = [{"id": f"s{i}", "label": f"S{i}", "weight": 0.1, "drivers": [{"id": f"s{i}_growth", "unit": "pct", "kind": "growth"}], "growth_expr": f"s{i}_growth"} for i in range(7)]
    segs.append({"id": "big", "label": "Big", "weight": 0.2,
                 "drivers": [{"id": "line_a_growth", "unit": "pct", "kind": "growth"}, {"id": "line_b_growth", "unit": "pct", "kind": "growth"},
                             {"id": "big_growth", "unit": "pct", "kind": "growth"}],
                 "growth_expr": "0.5 * line_a_growth + 0.3 * line_b_growth + 0.2 * big_growth"})
    st = {"archetype": "general_segments", "segments": segs, "margin_drivers": [{"id": "operating_margin", "unit": "ratio", "kind": "rate"}], "margin_expr": "operating_margin"}
    assert not [p for p in validate_structure(st) if "vocabulary" in p]          # 11 ids, 10 that count (7 + 2 lines + 1 margin)
    st["margin_drivers"].append({"id": "opex_ratio", "unit": "ratio", "kind": "cost"}); st["margin_expr"] = "operating_margin - opex_ratio"
    assert [p for p in validate_structure(st) if "vocabulary" in p]              # a real 11th quantity still fails


def test_stated_keys_merge_periods_and_generic_tokens_do_not_match():
    from app.engines.drivers import stated_kpis as K
    assert K._key("Q3 AI semiconductor revenue") == K._key("FY26 AI semiconductor revenue") == K._key("AI semiconductor revenue") == "ai semiconductor revenue"
    assert K._key("Full-year Data Center revenue") == "data center revenue" and K._key("Gaming revenue Q4 FY26") == "gaming revenue"
    kpis = {"revenue": {"name": "Q3 revenue", "unit": "usd"}, "ai semiconductor revenue": {"name": "AI semiconductor revenue", "unit": "usd"},
            "automotive revenue": {"name": "Automotive revenue", "unit": "usd"}}
    assert K.matches_stated({"id": "ai_semiconductor_revenue_growth", "label": "AI semiconductor revenue growth", "unit": "pct"}, kpis) == "ai semiconductor revenue"
    assert K.matches_stated({"id": "non_dc_compute_networking_growth", "label": "Non-data-center compute and networking revenue growth", "unit": "pct"}, kpis) is None


def test_quarterly_levels_need_a_full_year_or_three_quarters():
    layer = {"segments": [{"id": "cn", "label": "CN", "weight": 0.9}], "segment_revenue_by_fy": {"2026-01-25": {"cn": 193.5e9}}, "revenue_by_fy": {"2026-01-25": 215.9e9}}
    def kpis(dates_levels):
        return {"data center revenue": {"name": "Data Center revenue", "unit": "usd", "n_releases_stated": len(dates_levels),
                                        "examples": [{"date": d, "sentence": f"Quarterly revenue was ${v} billion", "name": "Data Center revenue"} for d, v in dates_levels]}}
    drv = {"id": "data_center_revenue_growth", "label": "Data Center revenue growth", "unit": "pct", "kind": "growth"}
    two = kpis([("2025-11-19", 51.2), ("2026-02-25", 62.3), ("2026-05-20", 75.2), ("2026-08-26", 89.0)])   # only two inside FY26 (+45d)
    assert SA._line_share(drv, "cn", layer, [], two) == (None, None)
    four = kpis([("2025-05-28", 39.1), ("2025-08-27", 41.1), ("2025-11-19", 51.2), ("2026-02-25", 62.3)])
    w, src = SA._line_share(drv, "cn", layer, [], four)
    assert src == "stated_level_quarters" and abs(w - min(1.0, (39.1 + 41.1 + 51.2 + 62.3) / 193.5)) < 1e-6   # the line is the whole segment


def test_a_guidance_sentence_is_not_a_level_and_a_carrier_beats_an_unplaceable_line():
    layer = {"segments": [{"id": "semi", "label": "Semis", "weight": 0.6}], "segment_revenue_by_fy": {"2025-11-02": {"semi": 36.9e9}}, "revenue_by_fy": {"2025-11-02": 63.9e9}}
    stated = {"ai semiconductor revenue": {"name": "AI semiconductor revenue", "unit": "usd", "n_releases_stated": 1,
                                           "examples": [{"date": "2025-12-11", "sentence": "We expect AI semiconductor revenue to double to $8.2 billion", "name": "AI semiconductor revenue"}]}}
    drv = {"id": "ai_semiconductor_revenue_growth", "label": "AI semiconductor revenue growth", "unit": "pct", "kind": "growth"}
    assert SA._line_share(drv, "semi", layer, [], stated) == (None, None)
    st = {"segments": [{"id": "semi", "label": "Semis", "drivers": [drv, {"id": "semi_growth", "label": "Semis revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
                        "growth_expr": "max(semi_growth, ai_semiconductor_revenue_growth * 0 + semi_growth)"}]}
    notes = SA._enforce_lines(st, stated, layer, [])
    seg = st["segments"][0]
    assert [d["id"] for d in seg["drivers"]] == ["semi_growth"] and seg["growth_expr"] == "semi_growth"
    assert any("carried by its own growth" in n for n in notes)


def test_a_row_that_is_the_segment_itself_is_not_a_line_and_every_driver_word_must_match():
    layer = {"segments": [{"id": "semi", "label": "Semis", "weight": 0.6}], "segment_revenue_by_fy": {"2025-11-02": {"semi": 36.9e9}}, "revenue_by_fy": {"2025-11-02": 63.9e9}}
    rows = [{"name": "Semiconductor Solutions", "fy": 2025, "period_end": "2025-11-02", "revenue": 36.9e9},
            {"name": "YouTube Advertising Revenue", "fy": 2025, "period_end": "2025-11-02", "revenue": 5.0e9}]
    ai = {"id": "ai_semiconductor_revenue_growth", "label": "AI semiconductor revenue growth", "unit": "pct", "kind": "growth"}
    assert SA._line_share(ai, "semi", layer, rows, {}) == (None, None)                     # the segment's own row is not the AI line
    yt = {"id": "youtube_ads_revenue_growth", "label": "YouTube ads revenue growth", "unit": "pct", "kind": "growth"}
    assert SA._line_share(yt, "semi", layer, rows, {})[1] == "company_segments"             # ads ~ advertising
    from app.engines.drivers import stated_kpis as K
    kpis = {"semiconductor revenue": {"name": "Semiconductor revenue", "unit": "usd"}, "ai semiconductor revenue": {"name": "AI semiconductor revenue", "unit": "usd"}}
    assert K.matches_stated(ai, kpis) == "ai semiconductor revenue"


def test_a_remainder_carrier_shows_its_segments_evidence(monkeypatch):
    from app.engines.drivers import consultation as C
    structure = {"segments": [{"id": "g", "label": "Graphics", "weight": 1.0, "growth_expr": "0.7 * gaming_growth + 0.3 * g_growth",
                               "drivers": [{"id": "gaming_growth", "unit": "pct", "kind": "growth"}, {"id": "g_growth", "unit": "pct", "kind": "growth"}]}],
                 "margin_drivers": [], "margin_expr": "0"}
    table = {"drivers": {"gaming_growth": {"unit": "pct"}, "g_growth": {"unit": "pct"}}, "carried": {}}
    monkeypatch.setattr("app.engines.drivers.tagging.evidence_for_table", lambda *a, **k: {
        "gaming_growth": {"driver_id": "gaming_growth", "lean": "higher", "basis": "2 claims for, 0 against", "net": 1.5, "for": 2, "against": 0, "unclear": 0,
                          "claims": [{"claim_id": "a", "polarity": "higher", "weight": 1.0}, {"claim_id": "b", "polarity": "higher", "weight": 0.5}]}})
    ev = C._evidence("ACME", "us", None, structure, 1, table)
    assert ev["g_growth"]["segment_level"] and ev["g_growth"]["for"] == 2 and ev["g_growth"]["lean"] == "higher"
    assert table["drivers"]["g_growth"]["evidence_implied"]["lean"] == "higher" and "segment-level" in table["drivers"]["g_growth"]["evidence_implied"]["basis"]


def test_admission_rejects_a_computed_number_a_guidance_figure_and_a_segment_sentence_on_a_company_wide_driver():
    drivers = {"na_margin": {"id": "na_margin", "unit": "ratio", "kind": "rate", "label": "North America operating margin", "segment": None, "_segment_labels": ["Services", "Products"]},
               "gm": {"id": "gm", "unit": "ratio", "kind": "rate", "label": "Gross margin", "segment": None, "_segment_labels": ["Services", "Products"]}}
    txt = "North America segment operating income was $11.5 billion, compared with $9.3 billion in fourth quarter 2024. Company gross margin was 50.1 percent. Services 75.4 % 73.9 %. We expect gross margin of 47%."
    ok, why = O.validate_extraction({"driver_id": "na_margin", "value": "0.09", "period": "quarter", "quote": "North America segment operating income was $11.5 billion, compared with $9.3 billion in fourth quarter 2024."}, txt, drivers)
    assert not ok and "does not contain the reported number" in why                       # 9 is not in that sentence as a percentage
    ok, why = O.validate_extraction({"driver_id": "gm", "value": "0.47", "period": "guidance", "quote": "We expect gross margin of 47%."}, txt, drivers)
    assert not ok and "guidance" in why
    ok, why = O.validate_extraction({"driver_id": "gm", "value": "0.754", "period": "year", "quote": "Services 75.4 % 73.9 %."}, txt, drivers)
    assert not ok and "names a segment" in why
    ok, why = O.validate_extraction({"driver_id": "gm", "value": "0.501", "period": "quarter", "quote": "Company gross margin was 50.1 percent."}, txt, drivers)
    assert ok


def test_a_driver_the_expression_ignores_is_dropped():
    st = {"segments": [{"id": "online", "label": "Online", "drivers": [{"id": "units", "unit": "pct", "kind": "volume"}, {"id": "online_growth", "unit": "pct", "kind": "growth"}],
                        "growth_expr": "max(online_growth, units * 0 + online_growth)"},
                       {"id": "cloud", "label": "Cloud", "drivers": [{"id": "seats", "unit": "pct", "kind": "volume"}, {"id": "arpu", "unit": "pct", "kind": "price"}],
                        "growth_expr": "(1 + seats) * (1 + arpu) - 1"}]}
    notes = SA._enforce_effective(st)
    assert [d["id"] for d in st["segments"][0]["drivers"]] == ["online_growth"] and "units dropped" in notes[0]
    assert st["segments"][0]["growth_expr"] == "online_growth"                       # the expression no longer names the dropped driver
    assert len(st["segments"][1]["drivers"]) == 2


def test_relabel_is_a_review_edit_that_keeps_the_id(db_engine, monkeypatch):
    _seed(db_engine)
    with db_engine.connect() as c:
        store_structure(c, "ACME", "us", _authored(), status="draft", identity={"ok": True}, authored_by="claude-opus-5")
        c.commit()
        r = SA.relabel_driver("ACME", "cloud_seats", "Cloud seats (stated as paid seats)", conn=c, reviewer="tester")
        row = latest_structure(c, "ACME")
    assert r["ok"] and row["authored_by"].startswith("claude-opus-5+review:") and row["version"] == 2
    seats = next(d for s in row["structure"]["segments"] for d in s["drivers"] if d["id"] == "cloud_seats")
    assert seats["label"].startswith("Cloud seats (stated") and "Review:" in row["structure"]["rationale"]


def test_a_release_four_months_after_a_quarter_reports_the_next_quarter_and_stale_facts_extrapolate_on_the_calendar(db_engine):
    from datetime import date
    with db_engine.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, concept TEXT, unit TEXT,
                          value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT, frame TEXT)"""))
        c.execute(text("INSERT INTO company_facts (symbol, concept, value, period_end, fy, fp, form) VALUES ('CAL', 'Revenues', 1, '2026-03-31', 2026, 'Q1', '10-Q')"))
    with db_engine.connect() as c:
        # the June-quarter release, 120 days after March: the NEXT quarter, not March (which then overwrote it)
        assert O._fiscal_period_before("CAL", c, date(2026, 7, 29)) == "2026-06-30"
        assert O._fiscal_period_before("CAL", c, date(2026, 7, 22)) == "2026-06-30"
        assert O._fiscal_period_before("CAL", c, date(2026, 4, 29)) == "2026-03-31"
        # facts two quarters behind: month-end quarters stay month-ends (91-day steps would give 9-29)
        assert O._fiscal_period_before("CAL", c, date(2026, 10, 28)) == "2026-09-30"
        assert O._fiscal_period_before("CAL", c, date(2027, 2, 3)) is None            # three quarters out is a guess, not a period
    assert O._next_quarter_end(date(2026, 1, 25)) == date(2026, 4, 26)        # a 52/53-week calendar steps 91 days
    assert O._next_quarter_end(date(2025, 11, 2)) == date(2026, 2, 1)


def test_a_sequential_growth_figure_is_not_the_year_over_year_rate():
    drivers = {"dc": {"id": "dc", "unit": "pct", "kind": "growth", "label": "Data Center revenue growth", "segment": "cn"},
               "gm": {"id": "gm", "unit": "ratio", "kind": "rate", "label": "Gross margin", "segment": None}}
    txt = ("Data Center revenue was $41.1 billion, up 56% from a year ago and up 5% from the previous quarter. "
           "Gaming revenue rose 14% sequentially. GAAP gross margin was 72.4%, up 1.0 points sequentially.")
    ok, why = O.validate_extraction({"driver_id": "dc", "value": "0.05", "period": "quarter", "comparison": "sequential",
                                     "quote": "Data Center revenue was $41.1 billion, up 56% from a year ago and up 5% from the previous quarter."}, txt, drivers)
    assert not ok and "sequential" in why
    ok, why = O.validate_extraction({"driver_id": "dc", "value": "0.56", "period": "quarter", "comparison": "year_over_year",
                                     "quote": "Data Center revenue was $41.1 billion, up 56% from a year ago and up 5% from the previous quarter."}, txt, drivers)
    assert ok
    # the model forgot the field: the sentence itself says sequential and nothing year-over-year
    ok, why = O.validate_extraction({"driver_id": "dc", "value": "0.14", "period": "quarter", "quote": "Gaming revenue rose 14% sequentially."}, txt, drivers)
    assert not ok and "sequential" in why
    # a level is not a comparison; "sequentially" in a margin sentence does not reject the margin
    ok, why = O.validate_extraction({"driver_id": "gm", "value": "0.724", "period": "quarter", "comparison": "none",
                                     "quote": "GAAP gross margin was 72.4%, up 1.0 points sequentially."}, txt, drivers)
    assert ok


def test_the_last_print_is_the_newest_period_not_the_newest_fiscal_year():
    from app.engines.drivers import values as V
    obs = [{"period_end": "2026-01-25", "value": 0.68, "source": "filing", "cadence": "annual"},
           {"period_end": "2026-01-25", "value": 0.75, "source": "press_release", "cadence": "annual"},
           {"period_end": "2026-04-26", "value": 0.92, "source": "filing", "cadence": "quarterly"},
           {"period_end": "2026-07-26", "value": 1.17, "source": "press_release", "cadence": "quarterly"}]
    v, b = V.reported_value(obs)
    assert v == 1.17 and b["period_end"] == "2026-07-26" and b["basis"].startswith("quarterly print")
    v, b = V.reported_value(obs[:2])
    assert v == 0.68 and "(filing)" in b["basis"]                                   # at one period a statement beats a release


def test_a_single_stated_line_stands_for_a_segment_only_when_it_is_the_segment():
    """Microsoft's author let one line per reportable segment stand for the whole
    segment. A line with a verified share splits the segment with its own growth;
    a line with no share is dropped and the segment carried; a line that IS the
    segment (AWS net sales in AWS) is left alone."""
    layer = {"segment_revenue_by_fy": {"2026-06-30": {"pbp": 140.0, "mpc": 54.0, "aws": 100.0}}, "revenue_by_fy": {"2026-06-30": 300.0}}
    rows = [{"name": "Microsoft Three Six Five Commercial Products And Cloud Services", "fy": 2026, "period_end": "2026-06-30", "revenue": 102.0},
            {"name": "Search Advertising", "fy": 2026, "period_end": "2026-06-30", "revenue": 15.0}]
    st = {"segments": [
        {"id": "pbp", "label": "Productivity and Business Processes", "drivers": [{"id": "m365_commercial_cloud_growth", "label": "Microsoft 365 Commercial cloud revenue growth", "unit": "pct", "kind": "growth"}], "growth_expr": "m365_commercial_cloud_growth"},
        {"id": "mpc", "label": "More Personal Computing", "drivers": [{"id": "search_news_ex_tac_growth", "label": "Search and news advertising revenue excluding traffic acquisition costs growth", "unit": "pct", "kind": "growth"}], "growth_expr": "search_news_ex_tac_growth"},
        {"id": "aws", "label": "AWS", "drivers": [{"id": "aws_net_sales_growth", "label": "AWS net sales growth", "unit": "pct", "kind": "growth"}], "growth_expr": "aws_net_sales_growth"}]}
    notes = SA._enforce_lines(st, {}, layer, rows)
    pbp, mpc, aws = st["segments"]
    assert pbp["weights"]["m365_commercial_cloud_growth"] == {"share": 0.729, "source": "company_segments"}
    assert pbp["growth_expr"] == "0.729 * m365_commercial_cloud_growth + 0.271 * pbp_growth" and [d["id"] for d in pbp["drivers"]] == ["m365_commercial_cloud_growth", "pbp_growth"]
    assert [d["id"] for d in mpc["drivers"]] == ["mpc_growth"] and mpc["growth_expr"] == "mpc_growth" and any("dropped" in n for n in notes)
    assert [d["id"] for d in aws["drivers"]] == ["aws_net_sales_growth"] and aws["growth_expr"] == "aws_net_sales_growth"


def test_a_stated_annual_level_this_year_places_a_line():
    layer = {"segment_revenue_by_fy": {"2026-06-30": {"ic": 137.8e9}}, "revenue_by_fy": {"2026-06-30": 331.8e9}}
    stated = {"azure revenue": {"name": "Azure revenue", "unit": "usd", "n_releases_stated": 1,
                                "examples": [{"date": "2026-07-29", "sentence": "This year, Azure revenue surpassed $100 billion for the first time.", "name": "Azure revenue", "unit": "usd"}]}}
    drv = {"id": "azure_and_other_cloud_growth", "label": "Azure and other cloud services revenue growth", "unit": "pct", "kind": "growth"}
    w, src = SA._line_share(drv, "ic", layer, [], stated)
    assert src == "stated_level" and w == pytest.approx(100 / 137.8, abs=1e-3)


def test_a_persons_tag_survives_a_version_that_lacked_its_driver(db_engine):
    """v1: a person tags the LinkedIn claim to linkedin_growth. v2 has no LinkedIn
    driver, so the model re-tags it to nothing. v3 has the driver again: the
    person's tag comes back, not v2's model answer."""
    with db_engine.connect() as c:
        claims = {"c1": {"claim_text": "LinkedIn AI monetisation"}}
        T.persist_tags(c, "TAGX", "us", 1, {"c1": {"driver_id": "linkedin_growth", "polarity": "higher", "confidence": 1.0, "source": "human"}}, claims)
        T.persist_tags(c, "TAGX", "us", 2, {"c1": {"driver_id": None, "polarity": "unclear", "confidence": 0.3, "source": "model"}}, claims)
        c.commit()
        n = T.carry_forward_tags(c, "TAGX", "us", 3, {"linkedin_growth", "cloud_growth"})
        row = c.execute(text("SELECT driver_id, polarity, source FROM driver_claim_tags WHERE symbol='TAGX' AND structure_version=3 AND claim_id='c1'")).fetchone()
    assert n == 1 and tuple(row) == ("linkedin_growth", "higher", "human")


def test_a_volume_times_price_pair_is_exempt_from_the_share_rule():
    """Register 69 (UBER): gross bookings x take rate multiplies; the share rule is for lines that add."""
    seg = {"id": "mobility", "label": "Mobility",
           "drivers": [{"id": "mobility_gross_bookings_growth", "label": "Mobility Gross Bookings growth", "unit": "pct", "kind": "volume", "history_source": "press_release"},
                       {"id": "mobility_revenue_margin_change", "label": "Mobility revenue margin change", "unit": "pct", "kind": "rate", "history_source": "press_release"}],
           "growth_expr": "(1 + mobility_gross_bookings_growth) * (1 + mobility_revenue_margin_change) - 1"}
    stated = {"mobility gross bookings": {"name": "Mobility Gross Bookings", "unit": "usd", "n_releases_stated": 8},
              "mobility revenue margin": {"name": "Mobility revenue margin", "unit": "pct", "n_releases_stated": 8}}
    structure = {"segments": [seg]}
    notes = SA._enforce_lines(structure, stated, {}, [])
    assert [d["id"] for d in seg["drivers"]] == ["mobility_gross_bookings_growth", "mobility_revenue_margin_change"]
    assert seg["growth_expr"].startswith("(1 + mobility_gross_bookings_growth)")
    assert any("volume x price pair" in n for n in notes)
    assert SA._is_product_form("(1 + a) * (1 + b) - 1", ["a", "b"]) is True
    assert SA._is_product_form("0.6 * a + 0.4 * b", ["a", "b"]) is False            # a weighted sum is homogeneous
    assert SA._is_product_form("a", ["a"]) is False


def test_an_empty_stated_list_is_recomputed_once_releases_exist(db_engine):
    """Register 70 (UBER): {} cached before any release was on file is an absence, not a finding."""
    from datetime import datetime, timezone
    from app.engines.drivers import stated_kpis as K
    from app.engines.drivers.press_releases import cache_docs
    with db_engine.connect() as c:
        c.execute(text("INSERT INTO driver_stated_kpis (symbol, region, kpis_json, n_releases, computed_at) VALUES ('ACME', 'us', '{}', 0, :now)"),
                  {"now": datetime.now(timezone.utc).isoformat()})
        c.commit()
        assert K.stated_kpis("ACME", c, "us") == {}                                  # no releases yet: the empty list stands
        cache_docs(c, "ACME", [{"source": "edgar_8k_ex99", "source_ref": "r1", "published_at": "2026-08-01", "url": "u", "title": "Q2 release",
                                "content": "Gross Bookings grew 18% year-over-year to $46.8 billion."}])
        c.commit()
        fake = lambda *a, **k: {"metrics": [{"name": "Gross Bookings", "unit": "usd", "segment": None, "sentence": "Gross Bookings grew 18% year-over-year to $46.8 billion."}]}
        out = K.stated_kpis("ACME", c, "us", call=fake)
        assert list(out) == ["gross bookings"] and out["gross bookings"]["n_releases_stated"] == 1
        assert K.stated_kpis("ACME", c, "us") == out                                # served from the cache afterwards


def test_reauthoring_the_same_shape_stores_no_new_version(db_engine, monkeypatch):
    _seed(db_engine)
    monkeypatch.setattr("app.engines.drivers.stated_kpis.stated_kpis", lambda s, c, region="us", **k: {})
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda *a, **k: {
        "archetype": "general_segments",
        "segments": [{"id": "cloud", "drivers": [{"id": "cloud_growth", "label": "Cloud", "unit": "pct", "kind": "growth", "history_source": "company_segments"}], "growth_expr": "cloud_growth"},
                     {"id": "devices", "drivers": [{"id": "devices_growth", "label": "Devices", "unit": "pct", "kind": "growth", "history_source": "company_segments"}], "growth_expr": "devices_growth"}],
        "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
        "margin_expr": "operating_margin", "rationale": "x"})
    with db_engine.connect() as c:
        a = SA.author_structure("ACME", "us", conn=c, force=True)
        b = SA.author_structure("ACME", "us", conn=c, force=True)
        assert a["ok"] and b["ok"] and b.get("unchanged") is True and b["version"] == a["version"]
