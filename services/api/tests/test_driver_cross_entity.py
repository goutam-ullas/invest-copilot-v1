"""Cross-entity claims: what a customer states in its own filing, read once,
guarded like the 8-K read, and typed for the supplier's drivers."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import cross_entity as XE
from app.engines.drivers import press_releases as PR

DOC = ("Capital expenditures, including finance leases, were $24.2 billion in the quarter, up 58% year over year, driven by "
       "investments in cloud and AI infrastructure. We expect capital expenditures to increase sequentially in the next quarter. "
       "Commercial remaining performance obligation increased 37% to $368 billion.")


def test_the_copyist_keeps_only_what_the_document_states():
    doc = {"content": DOC, "published_at": "2026-07-29", "title": "8-K exhibit 99.1 filed 2026-07-29", "source": "press_release", "source_ref": "0001-26-1"}
    fake = lambda system, user, schema, model: {"items": [
        {"kind": "capex", "title": "Quarterly capex", "description": "Capital expenditures were $24.2 billion, up 58% year over year.", "direction": "up", "is_guidance": "false",
         "quote": "Capital expenditures, including finance leases, were $24.2 billion in the quarter, up 58% year over year, driven by investments in cloud and AI infrastructure."},
        {"kind": "capex", "title": "Capex outlook", "description": "Capital expenditures expected to increase sequentially.", "direction": "up", "is_guidance": "false",
         "quote": "We expect capital expenditures to increase sequentially in the next quarter."},
        {"kind": "backlog", "title": "Commercial RPO", "description": "Commercial RPO increased 37% to $368 billion.", "direction": "up", "is_guidance": "false",
         "quote": "Commercial remaining performance obligation increased 37% to $368 billion."},
        {"kind": "capex", "title": "Made up", "description": "Capex of $30 billion.", "direction": "up", "is_guidance": "false", "quote": "x"},
        {"kind": "verdict", "title": "Bad kind", "description": "", "direction": "none", "is_guidance": "false", "quote": "Commercial remaining performance obligation increased 37% to $368 billion."},
    ]}
    r = XE.extract_from_doc("MSFT", doc, call=fake)
    assert [i["title"] for i in r["items"]] == ["Quarterly capex", "Capex outlook", "Commercial RPO"]
    assert r["items"][0]["quantified"] and not r["items"][0]["is_guidance"]
    assert r["items"][1]["is_guidance"]                                        # "We expect" in the quote overrides the model's flag
    assert r["rejected"] == {"figure 30 is not in the document": 1, "kind 'verdict' not one of ('capex', 'commitment', 'backlog', 'capacity', 'demand')": 1}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def test_claims_are_read_once_and_typed_for_the_supplier(db_engine, monkeypatch):
    from app.engines.expectations import claim_typer as CT
    with db_engine.connect() as c:
        PR.cache_docs(c, "MSFT", [{"source": PR.SOURCE, "source_ref": "0001-26-1", "published_at": "2026-07-29", "url": "https://sec/x",
                                   "title": "8-K exhibit 99.1 filed 2026-07-29", "content": DOC}])
        fake = lambda system, user, schema, model: {"items": [
            {"kind": "capex", "title": "Quarterly capex", "description": "Capital expenditures were $24.2 billion, up 58% year over year.", "direction": "up", "is_guidance": "false",
             "quote": "Capital expenditures, including finance leases, were $24.2 billion in the quarter, up 58% year over year, driven by investments in cloud and AI infrastructure."},
            {"kind": "capex", "title": "Capex outlook", "description": "Capital expenditures expected to increase sequentially.", "direction": "up", "is_guidance": "true",
             "quote": "We expect capital expenditures to increase sequentially in the next quarter."}]}
        st = XE.extract_counterparty("MSFT", c, call=fake)
        assert st["documents"] == 1 and st["claims"] == 2
        assert XE.extract_counterparty("MSFT", c, call=fake)["calls"] == 0            # read once
        nvda = CT._type_cross_entity("NVDA", "us", c)
        avgo = CT._type_cross_entity("AVGO", "us", c)
        none = CT._type_cross_entity("AAPL", "us", c)
    assert none == []                                                               # AAPL lists no counterparties
    assert {k["source"] for k in nvda} == {"cross_entity"} and len(nvda) == 2 and len(avgo) == 2
    by = {k["claim_json"]["kind"] + ":" + str(k["claim_json"]["is_guidance"]): k for k in nvda}
    assert by["capex:False"]["tier"] == "A" and by["capex:False"]["polarity"] == "positive" and by["capex:False"]["driver"] == "Data Center"
    assert by["capex:True"]["tier"] == "B"
    assert by["capex:False"]["claim_text"].startswith("MSFT release 2026-07-29: Quarterly capex.")
    assert avgo[0]["driver"] == "Semiconductor Solutions"


def test_cross_entity_claims_count_once_per_counterparty_and_kind_in_the_lean():
    from app.engines.drivers import tagging as T
    st = {"segments": [{"id": "dc", "label": "Data Center", "drivers": [{"id": "dc_growth", "label": "Data Center revenue growth", "unit": "pct", "kind": "growth"}], "growth_expr": "dc_growth"}],
          "margin_drivers": [], "margin_expr": "0.5"}
    claims, tags = [], {}
    for i, (cp, kind, d) in enumerate((("MSFT", "capex", "2026-07-29"), ("MSFT", "capex", "2026-04-29"), ("MSFT", "capex", "2026-01-29"),
                                       ("MSFT", "backlog", "2026-07-29"), ("GOOGL", "capex", "2026-07-22"), ("GOOGL", "capex", "2026-04-24"))):
        cid = f"c{i}"
        claims.append({"claim_id": cid, "source": "cross_entity", "tier": "A", "dated_at": d, "claim_text": f"{cp} {kind} {d}", "claim_json": {"counterparty": cp, "kind": kind}})
        tags[cid] = {"driver_id": "dc_growth", "polarity": "higher", "confidence": 0.8, "source": "model"}
    claims.append({"claim_id": "r1", "source": "risk_factors", "tier": "C", "dated_at": "2026-02-01", "claim_text": "a risk", "claim_json": {}})
    tags["r1"] = {"driver_id": "dc_growth", "polarity": "lower", "confidence": 0.8, "source": "model"}
    ev = T.evidence_by_driver(st, claims, tags)["dc_growth"]
    assert ev["for"] == 3 and ev["against"] == 1                                        # MSFT capex once, MSFT backlog once, GOOGL capex once
    assert {k["claim_id"] for k in ev["claims"]} == {"c0", "c3", "c4", "r1"}


def test_pairs_come_from_the_filings_with_the_seed_as_override(db_engine):
    with db_engine.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS supply_chain_edges (symbol TEXT, as_of TEXT, accession_no TEXT, counterparty_name TEXT, counterparty_symbol TEXT,
                          relation_type TEXT, concentration_pct REAL, revenue_pct REAL, peer_analog TEXT, confidence REAL, source_doc_ref TEXT, extracted_json TEXT, model_version TEXT, created_at TEXT)"""))
        c.execute(text("CREATE TABLE IF NOT EXISTS company_profiles (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, region TEXT, name TEXT, sector TEXT, industry TEXT)"))
        for sym, name in (("MU", "Micron Technology, Inc."), ("DELL", "Dell Technologies Inc."), ("ACME", "Acme Chips Corp")):
            c.execute(text("INSERT INTO company_profiles (symbol, region, name) VALUES (:s, 'us', :n)"), {"s": sym, "n": name})
        for sym, cp, rel in (("ACME", "Hyperscalers", "customer"), ("ACME", "Micron", "supplier"), ("ACME", "Unnamed distributors", "customer"),
                             ("ACME", "Dell", "strategic partner"), ("DELL", "Acme Chips", "supplier")):
            c.execute(text("""INSERT INTO supply_chain_edges (symbol, as_of, accession_no, counterparty_name, relation_type, confidence, model_version)
                              VALUES (:s, '2026-06-17', 'acc', :c, :r, 0.9, 'test')"""), {"s": sym, "c": cp, "r": rel})
    with db_engine.connect() as c:
        pairs = XE.counterparties_of("ACME", c)
    assert {k for k, v in pairs.items() if v["role"] == "customer"} == {"MSFT", "GOOGL", "AMZN", "META", "ORCL"}
    assert pairs["MU"]["role"] == "supplier" and pairs["MU"]["via"].startswith("edge")
    assert pairs["DELL"]["role"] == "partner"                           # a partner is not silently relabelled as a supplier
    assert XE.counterparties_of("NVDA", c if False else None)["MSFT"]["via"] == "seeded"                             # without a connection, the seed alone


def test_unfamiliar_relationships_stay_neutral():
    assert XE._canonical_role("licensing relationship") == "related_company"
    assert XE._canonical_role("supplier", reverse=True) == "customer"
    assert XE._canonical_role("platform partner", reverse=True) == "platform"
