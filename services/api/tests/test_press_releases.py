"""Earnings releases from EDGAR (8-K item 2.02, exhibit 99.1) as a KPI source."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import observations as O
from app.engines.drivers import press_releases as P

SUBMISSIONS = {"filings": {"recent": {
    "form": ["10-Q", "8-K", "8-K", "8-K"],
    "accessionNumber": ["0000320193-25-000001", "0000320193-25-000002", "0000320193-25-000003", "0000320193-25-000004"],
    "primaryDocument": ["q.htm", "a.htm", "b.htm", "c.htm"],
    "filingDate": ["2025-08-01", "2025-07-31", "2025-06-10", "2025-05-01"],
    "items": ["", "2.02,9.01", "5.02", "2.02"],
}}}

INDEX = {"directory": {"item": [{"name": "a.htm", "type": "text.gif"}, {"name": "a8-kex991.htm", "type": "text.gif"},
                                {"name": "ex99-2.htm", "type": "text.gif"}, {"name": "0000320193-25-000002-index.htm"}]}}
RELEASE_HTML = ("<html><body><h1>Results</h1><p>iPhone units grew 22% year over year.</p>"
                "<table><tr><td>Gross margin</td><td>46.9%</td></tr></table><script>x()</script>"
                "<p>We now have 1.2 million paid subscribers.</p>" + "<p>filler sentence for length.</p>" * 40 + "</body></html>")


def test_lists_only_8ks_with_results_of_operations(monkeypatch):
    monkeypatch.setattr("app.integrations.sec_gov.ticker_to_cik", lambda t: "0000320193")
    f = P.list_earnings_8ks("AAPL", submissions=SUBMISSIONS)
    assert [x["accession"] for x in f] == ["0000320193-25-000002", "0000320193-25-000004"]
    assert f[0]["cik"] == "320193" and f[0]["accession_nodash"] == "000032019325000002"


def test_fetches_exhibit_99_1_and_strips_it_to_text():
    calls = []
    def get(url):
        calls.append(url)
        if url.endswith("index.json"):
            return json.dumps(INDEX)
        if url.endswith("-index.html"):
            return "<table><tr><td>1</td><td>8-K</td><td><a href=\"/Archives/x/a.htm\">a.htm</a></td><td>8-K</td></tr>" \
                   "<tr><td>2</td><td>PRESS RELEASE</td><td><a href=\"/Archives/x/q2fy27pr.htm\">q2fy27pr.htm</a></td><td>EX-99.1</td></tr></table>"
        return RELEASE_HTML
    d = P.fetch_exhibit_99({"cik": "320193", "accession": "0000320193-25-000002", "accession_nodash": "000032019325000002",
                            "filed": "2025-07-31"}, get=get)
    assert calls[2].endswith("/q2fy27pr.htm")                      # the EX-99.1 by TYPE, whatever its filename
    assert "iPhone units grew 22% year over year." in d["content"] and "x()" not in d["content"]
    assert "Gross margin | 46.9% |" in d["content"]
    assert d["source"] == "edgar_8k_ex99" and d["published_at"] == "2025-07-31"


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: eng)
    with eng.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT, frame TEXT, accn TEXT)"""))
        for pe, fp in (("2025-03-29", "Q2"), ("2025-06-28", "Q3")):
            c.execute(text("INSERT INTO company_facts (symbol, concept, value, period_end, fy, fp, form) VALUES ('AAPL', 'Revenues', 1, :pe, 2025, :fp, '10-Q')"),
                      {"pe": pe, "fp": fp})
    return eng


def test_refresh_caches_once_and_extraction_reads_the_cache(db_engine, monkeypatch):
    monkeypatch.setattr("app.integrations.sec_gov.ticker_to_cik", lambda t: "0000320193")
    monkeypatch.setattr(P, "_SLEEP", 0.0)
    get = lambda url: json.dumps(INDEX) if url.endswith("index.json") else RELEASE_HTML
    with db_engine.connect() as c:
        r1 = P.refresh_press_releases("AAPL", c, submissions=SUBMISSIONS, get=get)
        r2 = P.refresh_press_releases("AAPL", c, submissions=SUBMISSIONS, get=get)
        assert r1["fetched"] == 2 and r1["cached"] == 2 and r2["fetched"] == 0 and r2["already_cached"] == 2
        docs = P.cached_docs(c, "AAPL")
        assert [d["source_ref"] for d in docs] == ["0000320193-25-000002", "0000320193-25-000004"]
        structure = {"archetype": "volume_price",
                     "segments": [{"id": "iphone", "weight": 1.0, "drivers": [{"id": "iphone_units_growth", "unit": "pct", "history_source": "press_release"}],
                                   "growth_expr": "iphone_units_growth"}],
                     "margin_drivers": [{"id": "gross_margin", "unit": "ratio", "history_source": "press_release"}], "margin_expr": "gross_margin"}
        def call(system, user, schema, model):
            return {"observations": [{"driver_id": "iphone_units_growth", "value": 0.22, "period": "quarter", "quote": "iPhone units grew 22% year over year."},
                                     {"driver_id": "gross_margin", "value": 0.469, "period": "quarter", "quote": "Gross margin | 46.9% |"},
                                     {"driver_id": "gross_margin", "value": 0.50, "period": "quarter", "quote": "Gross margin was 50%."}]}
        rows, stats = O.press_release_observations("AAPL", c, structure, call=call, model="m")
    assert stats["calls"] == 2 and stats["admitted"] == 4 and stats["rejected"] == {"quote is not verbatim in the transcript": 2}
    assert {(r["driver_id"], r["period_end"], r["source"]) for r in rows} == {
        ("iphone_units_growth", "2025-06-28", "press_release"), ("gross_margin", "2025-06-28", "press_release"),
        ("iphone_units_growth", "2025-03-29", "press_release"), ("gross_margin", "2025-03-29", "press_release")}


def test_refresh_replaces_model_read_rows_rather_than_accumulating(db_engine, monkeypatch):
    from app.engines.drivers.store import store_structure
    monkeypatch.setattr("app.integrations.sec_gov.ticker_to_cik", lambda t: "0000320193")
    monkeypatch.setattr(P, "_SLEEP", 0.0)
    monkeypatch.setattr("app.engines.drivers.press_releases.fetch_company_submissions", lambda cik: SUBMISSIONS, raising=False)
    monkeypatch.setattr("app.integrations.sec_gov.fetch_company_submissions", lambda cik: SUBMISSIONS)
    monkeypatch.setattr("app.integrations.sec_gov.download_filing_html",
                        lambda url: json.dumps(INDEX) if url.endswith("index.json") else RELEASE_HTML)
    structure = {"archetype": "volume_price",
                 "segments": [{"id": "iphone", "weight": 1.0, "drivers": [{"id": "iphone_units_growth", "unit": "pct", "kind": "volume",
                                                                           "label": "iPhone units growth", "history_source": "press_release"}],
                               "growth_expr": "iphone_units_growth"}],
                 "margin_drivers": [{"id": "gross_margin", "unit": "ratio", "kind": "rate", "label": "Gross margin", "history_source": "press_release"}],
                 "margin_expr": "gross_margin", "constants": {}}
    answers = [{"observations": [{"driver_id": "iphone_units_growth", "value": 0.22, "period": "quarter", "quote": "iPhone units grew 22% year over year."},
                                 {"driver_id": "gross_margin", "value": 0.469, "period": "quarter", "quote": "Gross margin | 46.9% |"}]},
               {"observations": [{"driver_id": "gross_margin", "value": 0.469, "period": "quarter", "quote": "Gross margin | 46.9% |"}]}]
    state = {"i": 0}
    def call(*a, **k):
        return answers[min(state["i"], 1)]
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", call)
    monkeypatch.setattr(O, "transcript_observations", lambda *a, **k: ([], {"calls": 0}))
    with db_engine.connect() as c:
        store_structure(c, "AAPL", "us", structure, status="draft", identity={"ok": True}, authored_by="t")
        r1 = O.refresh_driver_kpis("AAPL", "us", conn=c)
        state["i"] = 1
        r2 = O.refresh_driver_kpis("AAPL", "us", conn=c)
        kinds = c.execute(text("SELECT DISTINCT driver_id FROM driver_kpi_observations WHERE symbol='AAPL' AND source='press_release'")).fetchall()
    assert r1["press_release"] == 4 and r2["press_release"] == 2
    assert {k[0] for k in kinds} == {"gross_margin"}          # the units rows from run 1 did not survive run 2


def test_exhibit_by_type_falls_back_to_the_filename_when_the_index_page_is_silent():
    calls = []
    def get(url):
        calls.append(url)
        if url.endswith("index.json"):
            return json.dumps(INDEX)
        if url.endswith("-index.html"):
            return "<table><tr><td>no types here</td></tr></table>"
        return RELEASE_HTML
    d = P.fetch_exhibit_99({"cik": "320193", "accession": "0000320193-25-000002", "accession_nodash": "000032019325000002",
                            "filed": "2025-07-31"}, get=get)
    assert calls[-1].endswith("/a8-kex991.htm") and d["content"]
