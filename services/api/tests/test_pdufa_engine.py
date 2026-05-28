"""Tests for the pdufa_engine (B1.c).

The BioPharmCatalyst HTML scraper is heavily site-dependent so we don't
unit-test the live integration; we test the engine layer that calls it
(with the integration mocked) and the sponsor-matching logic.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

os.environ["PDUFA_ENGINE_ENABLED"] = "1"
os.environ["PDUFA_NEWS_EXTRACTION_ENABLED"] = "1"

from app.engines import pdufa_engine as pe  # noqa: E402
from app.engines.evidence_provenance import _DYNAMIC_PROVENANCE, compute_ledger  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


# ── Sponsor normalization ──────────────────────────────────────────────


def test_normalize_strips_corporate_suffixes():
    assert pe._normalize_sponsor("Pfizer, Inc.") == "pfizer"
    assert pe._normalize_sponsor("Eli Lilly and Company") == "eli lilly and"
    assert pe._normalize_sponsor("Bristol-Myers Squibb Co.") == "bristol myers squibb"
    assert pe._normalize_sponsor("Moderna Therapeutics") == "moderna"
    assert pe._normalize_sponsor("Novo Nordisk A/S") == "novo nordisk"


def test_normalize_handles_parenthetical_tickers():
    assert pe._normalize_sponsor("Pfizer (NASDAQ: PFE)") == "pfizer"


def test_normalize_empty_safe():
    assert pe._normalize_sponsor("") == ""
    assert pe._normalize_sponsor(None) == ""


# ── DB cycle (mocked scraper) ─────────────────────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'pdufa.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.pdufa_engine.get_engine", lambda: eng)
    return eng


def test_run_refresh_persists_calendar(db_engine, monkeypatch):
    """Scraper returns rows; engine writes them."""
    fake_rows = [
        {
            "drug_name": "Tucatinib for breast cancer",
            "sponsor_name": "Pfizer, Inc.",
            "indication": "HER2-positive metastatic breast cancer",
            "drug_type": "sNDA",
            "pdufa_date": "2026-09-15",
            "source_url": "https://www.biopharmcatalyst.com/drug/tucatinib",
        },
        {
            "drug_name": "Elranatamab for multiple myeloma",
            "sponsor_name": "Pfizer Inc",
            "indication": "Multiple myeloma",
            "drug_type": "BLA",
            "pdufa_date": "2026-12-01",
            "source_url": "https://www.biopharmcatalyst.com/drug/elranatamab",
        },
    ]
    monkeypatch.setattr(
        "app.integrations.biopharmcatalyst.fetch_pdufa_calendar",
        lambda: fake_rows,
    )
    result = pe.run_pdufa_refresh(region="us")
    assert result["ok"] is True
    assert result["written_attempts"] == 2


def test_run_refresh_idempotent(db_engine, monkeypatch):
    fake_rows = [
        {
            "drug_name": "Same Drug",
            "sponsor_name": "Foo",
            "indication": None,
            "drug_type": "NDA",
            "pdufa_date": "2026-09-15",
            "source_url": None,
        }
    ]
    monkeypatch.setattr(
        "app.integrations.biopharmcatalyst.fetch_pdufa_calendar",
        lambda: fake_rows,
    )
    pe.run_pdufa_refresh()
    pe.run_pdufa_refresh()
    with db_engine.connect() as c:
        r = c.execute(text("SELECT COUNT(*) FROM pdufa_calendar")).fetchone()
    assert r[0] == 1


def test_run_refresh_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(pe, "PDUFA_ENGINE_ENABLED", False)
    result = pe.run_pdufa_refresh()
    assert result["ok"] is True and result.get("skipped") is True


def test_run_refresh_handles_scraper_None(db_engine, monkeypatch):
    monkeypatch.setattr(
        "app.integrations.biopharmcatalyst.fetch_pdufa_calendar",
        lambda: None,
    )
    result = pe.run_pdufa_refresh()
    assert result["ok"] is False
    assert result["reason"] == "scrape_failed"


# ── Symbol matching via sponsor name ──────────────────────────────────


def _seed_pdufa(db_engine, drug, sponsor, pdufa_date):
    with db_engine.begin() as c:
        c.execute(text("""
            INSERT INTO pdufa_calendar
              (region, drug_name, sponsor_name, pdufa_date, source_site)
            VALUES ('us', :drug, :sponsor, :pdate, 'BioPharmCatalyst')
        """), {"drug": drug, "sponsor": sponsor, "pdate": pdufa_date})


def test_fetch_pdufa_for_symbol_matches_sponsor(db_engine, monkeypatch):
    """A symbol whose entity_resolution returns 'Pfizer' as an FDA sponsor
    name MUST match a persisted PDUFA row where sponsor_name = 'Pfizer Inc'."""
    future = (date.today() + timedelta(days=120)).isoformat()
    _seed_pdufa(db_engine, "Tucatinib", "Pfizer, Inc.", future)
    monkeypatch.setattr(
        "app.engines.entity_resolution.resolve",
        lambda sym, company_name=None: {"fda_sponsor_names": ["Pfizer"]},
    )
    pdufas = pe.fetch_pdufa_for_symbol("PFE", company_name="Pfizer")
    assert pdufas
    assert pdufas[0]["drug_name"] == "Tucatinib"


def test_fetch_pdufa_skips_far_future(db_engine, monkeypatch):
    """PDUFA dates outside the lookahead window MUST NOT surface."""
    far_future = (date.today() + timedelta(days=999)).isoformat()
    _seed_pdufa(db_engine, "FarOut", "Pfizer", far_future)
    monkeypatch.setattr(
        "app.engines.entity_resolution.resolve",
        lambda sym, company_name=None: {"fda_sponsor_names": ["Pfizer"]},
    )
    pdufas = pe.fetch_pdufa_for_symbol("PFE", company_name="Pfizer")
    assert pdufas == []


def test_fetch_pdufa_returns_empty_for_non_pharma(db_engine, monkeypatch):
    """Non-pharma symbol → no entity_resolution sponsor names → empty."""
    future = (date.today() + timedelta(days=60)).isoformat()
    _seed_pdufa(db_engine, "Anything", "Random Pharma", future)
    monkeypatch.setattr(
        "app.engines.entity_resolution.resolve",
        lambda sym, company_name=None: {"fda_sponsor_names": []},
    )
    assert pe.fetch_pdufa_for_symbol("NVDA", company_name="NVIDIA") == []


# ── S3 — news-event extraction ────────────────────────────────────────


@pytest.fixture
def db_with_news_events(tmp_path, monkeypatch):
    """Set up sqlite DB with pdufa_calendar + news_events + news_articles_raw
    so we can test the news-extraction flow end-to-end."""
    eng = create_engine(f"sqlite:///{tmp_path/'pdufa_news.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.pdufa_engine.get_engine", lambda: eng)
    return eng


def _seed_news(eng, *, event_id: int, event_type: str, headline: str,
               body: str, affected_symbols: str = "PFE",
               classified_at: str | None = None):
    if classified_at is None:
        classified_at = datetime.now(timezone.utc).isoformat()
    with eng.begin() as c:
        c.execute(text("""
            INSERT INTO news_articles_raw (id, url_hash, url, source, headline,
              body_excerpt, published_at, classification_status)
            VALUES (:id, :uh, :u, 'wire', :h, :b, :pa, 'classified')
        """), {
            "id": event_id, "uh": f"hash{event_id}", "u": f"https://x.com/{event_id}",
            "h": headline, "b": body, "pa": classified_at,
        })
        c.execute(text("""
            INSERT INTO news_events (article_id, is_material, event_type,
              severity, affected_symbols, rationale, classified_at)
            VALUES (:aid, 1, :et, 'high', :as, 'r', :ts)
        """), {
            "aid": event_id, "et": event_type,
            "as": affected_symbols, "ts": classified_at,
        })


def test_news_extraction_skips_articles_without_pdufa(db_with_news_events, monkeypatch):
    """Articles not classified as PDUFA AND without 'PDUFA' in title/body
    must NOT be scanned (the SQL filter excludes them)."""
    _seed_news(db_with_news_events, event_id=1, event_type="m_and_a",
               headline="Pfizer announces merger", body="A merger.")

    extract_calls: list = []
    monkeypatch.setattr(
        "app.engines.pdufa_engine._extract_pdufa_from_article",
        lambda **kw: extract_calls.append(kw) or None,
    )

    result = pe.run_pdufa_news_extraction()
    assert result["ok"] is True
    assert result["scanned"] == 0
    assert extract_calls == []


def test_news_extraction_scans_pdufa_event_type(db_with_news_events, monkeypatch):
    """Articles classified as pdufa_target_date_assigned must be scanned."""
    _seed_news(
        db_with_news_events, event_id=2,
        event_type="pdufa_target_date_assigned",
        headline="FDA accepts Pfizer's BLA for tucatinib",
        body="Pfizer announced today FDA accepted ... PDUFA target date August 15, 2026.",
    )
    monkeypatch.setattr(
        "app.engines.pdufa_engine._extract_pdufa_from_article",
        lambda **kw: {
            "drug_name": "Tucatinib for HER2 breast cancer",
            "sponsor_name": "Pfizer",
            "indication": "HER2+ breast cancer",
            "drug_type": None,
            "pdufa_date": "2026-08-15",
            "confidence": "high",
        },
    )
    result = pe.run_pdufa_news_extraction()
    assert result["ok"] is True
    assert result["scanned"] == 1
    assert result["extracted"] == 1
    assert result["upserted"] == 1


def test_news_extraction_keyword_filter_on_regulatory_action(db_with_news_events, monkeypatch):
    """regulatory_action events that mention PDUFA in body/headline must
    ALSO be scanned (historical-event catch-up before the classifier learned
    the new event_type)."""
    _seed_news(
        db_with_news_events, event_id=3,
        event_type="regulatory_action",
        headline="FDA accepts BLA from Merck",
        body="Merck announced FDA acceptance with PDUFA target action date.",
    )
    monkeypatch.setattr(
        "app.engines.pdufa_engine._extract_pdufa_from_article",
        lambda **kw: {
            "drug_name": "Pembrolizumab indication X",
            "sponsor_name": "Merck",
            "indication": None,
            "drug_type": None,
            "pdufa_date": "2026-10-01",
            "confidence": "high",
        },
    )
    result = pe.run_pdufa_news_extraction()
    assert result["scanned"] == 1
    assert result["extracted"] == 1


def test_news_extraction_skips_when_haiku_returns_none(db_with_news_events, monkeypatch):
    _seed_news(
        db_with_news_events, event_id=4,
        event_type="pdufa_target_date_assigned",
        headline="Ambiguous PDUFA reference",
        body="Some article mentioning PDUFA but not a real new date.",
    )
    monkeypatch.setattr(
        "app.engines.pdufa_engine._extract_pdufa_from_article",
        lambda **kw: None,
    )
    result = pe.run_pdufa_news_extraction()
    assert result["scanned"] == 1
    assert result["extracted"] == 0
    assert result["skipped_no_pdufa"] == 1


def test_news_extraction_idempotent_on_repeat(db_with_news_events, monkeypatch):
    _seed_news(
        db_with_news_events, event_id=5,
        event_type="pdufa_target_date_assigned",
        headline="x",
        body="y",
    )
    payload = {
        "drug_name": "Drug X",
        "sponsor_name": "Pfizer",
        "indication": None,
        "drug_type": None,
        "pdufa_date": "2026-09-15",
        "confidence": "high",
    }
    monkeypatch.setattr(
        "app.engines.pdufa_engine._extract_pdufa_from_article",
        lambda **kw: payload,
    )
    pe.run_pdufa_news_extraction()
    pe.run_pdufa_news_extraction()
    with db_with_news_events.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM pdufa_calendar")).fetchone()[0]
    assert n == 1  # UNIQUE(drug_name, pdufa_date) prevents double-insert


def test_news_extraction_noop_when_flag_disabled(db_with_news_events, monkeypatch):
    monkeypatch.setattr(pe, "PDUFA_NEWS_EXTRACTION_ENABLED", False)
    result = pe.run_pdufa_news_extraction()
    assert result["ok"] is True
    assert result.get("skipped") is True


# ── Classifier integration: PDUFA event type recognized ──────────────


def test_classifier_validates_pdufa_event_type():
    """news_classifier._VALID_EVENT_TYPES must include the new value so
    that Haiku-returned classifications don't get rejected as invalid."""
    from app.engines.news_classifier import _VALID_EVENT_TYPES
    assert "pdufa_target_date_assigned" in _VALID_EVENT_TYPES


# ── Ledger token ─────────────────────────────────────────────────────


def test_pdufa_token_in_dynamic_provenance():
    assert "pdufa" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["pdufa"]
    assert "PDUFA" in label
    assert prov == "independent"


def test_compute_ledger_surfaces_pdufa_block():
    class _Stub:
        symbol = "PFE"
        valuation_methods = None; dispersion = None
        forensic = None; fundamentals = None
        consensus = None; sell_side = None
        technicals = None; filing_sentiment = None
        insider = None; forward_model = None
        comps = None; quant_baseline = None
    led = compute_ledger(_Stub(), dynamic_present={"pdufa": True})
    labels = {b["block"] for b in led["blocks"]}
    assert any("PDUFA" in lbl for lbl in labels)
