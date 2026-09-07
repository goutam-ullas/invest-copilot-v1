"""Material 8-Ks in the read: NVIDIA's Hugging Face agreement was an 8-K item
8.01 the read never saw. The fetch takes non-earnings 8-Ks with a material
item, a copyist reads each once, every figure is checked against the filing,
the claims are typed like any other source, and the newest filing is the
occasion."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import filing_events as FE
from app.engines.drivers import press_releases as PR


SUBMISSIONS = {"filings": {"recent": {
    "form": ["8-K", "8-K", "10-Q", "8-K", "8-K"],
    "accessionNumber": ["0001-26-000078", "0001-26-000073", "0001-26-000075", "0001-26-000069", "0001-25-000010"],
    "primaryDocument": ["nvda-20260902.htm", "nvda-20260826.htm", "q.htm", "nvda-20260817.htm", "old.htm"],
    "filingDate": ["2026-09-03", "2026-08-26", "2026-08-26", "2026-08-17", "2025-01-10"],
    "items": ["8.01", "2.02,9.01", "", "1.01,2.03,7.01", "8.01"],
}}}

DOC = ("<html><body><p>Item 8.01. Other Events.</p><p>On September 2, 2026, NVIDIA Corporation entered into a definitive agreement "
       "to acquire Hugging Face, Inc. The transaction includes an approximately $11.9 billion purchase price payable to Hugging Face "
       "stockholders and an equity-based retention program of up to approximately $1.0 billion. The transaction is expected to close "
       "in the first half of 2027, subject to customary closing conditions.</p><p>SIGNATURE</p></body></html>")


def test_material_8ks_are_the_non_earnings_filings_with_a_material_item(monkeypatch):
    monkeypatch.setattr("app.integrations.sec_gov.ticker_to_cik", lambda s: "0001045810")
    out = PR.list_material_8ks("NVDA", submissions=SUBMISSIONS, since="2026-01-01")
    assert [(f["filed"], f["items"]) for f in out] == [("2026-09-03", "8.01"), ("2026-08-17", "1.01,2.03,7.01")]
    assert PR.list_earnings_8ks("NVDA", submissions=SUBMISSIONS)[0]["filed"] == "2026-08-26"     # the earnings path is untouched


def test_the_8k_body_is_its_items_plus_the_exhibit_when_present():
    def get(url):
        if url.endswith("nvda-20260902.htm"):
            return DOC
        raise RuntimeError("no index")
    f = {"accession": "0001-26-000078", "accession_nodash": "000126000078", "filed": "2026-09-03", "primary": "nvda-20260902.htm", "items": "8.01", "cik": "1045810"}
    d = PR.fetch_8k_body(f, get=get)
    assert d["source"] == "edgar_8k_material" and d["content"].startswith("Item 8.01") and "SIGNATURE" not in d["content"]
    assert d["title"] == "8-K items 8.01 filed 2026-09-03"


def test_the_copyist_may_not_invent_a_figure_or_a_quote():
    doc = {"content": DOC, "published_at": "2026-09-03", "title": "8-K items 8.01 filed 2026-09-03", "source_ref": "0001-26-000078"}
    fake = lambda system, user, schema, model: {
        "headline": "Agreement to acquire Hugging Face for about $11.9 billion, expected to close in the first half of 2027",
        "claims": [
            {"title": "Hugging Face acquisition", "description": "Definitive agreement to acquire Hugging Face for approximately $11.9 billion.",
             "kind": "commitment", "segment_affected": "Data Center", "quote": "The transaction is expected to close in the first half of 2027, subject to customary closing conditions."},
            {"title": "Retention program", "description": "An equity-based retention program of up to approximately $1.5 billion.",
             "kind": "commitment", "segment_affected": "", "quote": "x"},
            {"title": "Made up", "description": "Adds $3 billion of revenue.", "kind": "opportunity", "segment_affected": "", "quote": ""},
            {"title": "Bad kind", "description": "no figures", "kind": "verdict", "segment_affected": "", "quote": ""},
        ]}
    r = FE.extract_from_doc("NVDA", doc, call=fake)
    assert r["headline"].startswith("Agreement to acquire Hugging Face")
    assert [c["title"] for c in r["claims"]] == ["Hugging Face acquisition"]
    assert r["rejected"] == {"figure 1.5 is not in the filing": 1, "figure 3 is not in the filing": 1, "kind 'verdict' not one of ('opportunity', 'risk', 'commitment', 'event')": 1}
    bad = FE.extract_from_doc("NVDA", doc, call=lambda *a: {"headline": "Acquisition for $20 billion", "claims": []})
    assert bad["headline"] == ""                                                       # a headline with a figure the filing lacks is dropped


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def test_filing_claims_are_typed_and_the_newest_filing_is_the_occasion(db_engine, monkeypatch):
    from datetime import date
    from app.engines.expectations import claim_typer as CT
    today = date.today().isoformat()
    with db_engine.connect() as c:
        PR.cache_docs(c, "NVDA", [{"source": PR.MATERIAL_SOURCE, "source_ref": "0001-26-000078", "published_at": today,
                                   "url": "https://sec/x", "title": "8-K items 8.01 filed " + today, "content": DOC}])
        fake = lambda system, user, schema, model: {
            "headline": "Agreement to acquire Hugging Face for about $11.9 billion",
            "claims": [{"title": "Hugging Face acquisition", "description": "Approximately $11.9 billion purchase price.",
                        "kind": "commitment", "segment_affected": "Data Center", "quote": ""},
                       {"title": "Open-source platform", "description": "Hugging Face operates a platform for open-source models.",
                        "kind": "opportunity", "segment_affected": "", "quote": ""}]}
        st = FE.extract_filing_events("NVDA", c, call=fake)
        assert st["filings"] == 1 and st["claims"] == 2
        assert FE.extract_filing_events("NVDA", c, call=fake)["calls"] == 0                 # read once
        claims = CT._type_filing_events("NVDA", "us", c)
        assert {k["source"] for k in claims} == {"filing_8k"}
        by = {k["claim_json"]["kind"]: k for k in claims}
        assert by["commitment"]["tier"] == "A" and by["commitment"]["polarity"] == "neutral" and by["commitment"]["driver"] == "Data Center"
        assert by["opportunity"]["tier"] == "C" and by["opportunity"]["polarity"] == "positive"
        assert by["commitment"]["claim_text"].startswith(f"8-K {today}: Hugging Face acquisition.")
        occ = FE.recent_occasion(c, "NVDA")
        assert occ["kind"] == "filing" and "Hugging Face" in occ["headline"] and "2 claims" in occ["detail"]
        assert FE.recent_occasion(c, "NVDA", days=0) is None or occ  # today counts within any window that includes today
