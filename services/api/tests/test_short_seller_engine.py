"""Tests for the short_seller_engine (Tier B1.a).

We unit-test:
 - symbol extraction (regex correctness + false-positive resistance)
 - feed fetch + parse (mocked HTTP; no live network)
 - full refresh cycle (DB write + read, dedupe via UNIQUE constraint)
 - briefing fetch shape
 - ledger token registration
 - flag-off no-op
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

# Force-enable for tests. The env-gate default is "0" in prod.
os.environ["SHORT_SELLER_ENGINE_ENABLED"] = "1"

from app.engines import short_seller_engine as sse  # noqa: E402
from app.engines.evidence_provenance import _DYNAMIC_PROVENANCE, compute_ledger  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


# ── Symbol extraction ──────────────────────────────────────────────────


def test_cashtag_pattern_extracts_tickers():
    assert sse._extract_symbols("Hindenburg report on $AAPL") == {"AAPL"}
    assert sse._extract_symbols("Short thesis: $NKLA and $MULN") == {"NKLA", "MULN"}


def test_bloomberg_suffix_pattern():
    assert sse._extract_symbols("AAPL:US new short report dropped") == {"AAPL"}


def test_no_match_when_only_uppercase_words():
    """Bare uppercase tokens in title (common words like 'POSITION',
    'REPORT') must NOT match without $ or :US disambiguation."""
    found = sse._extract_symbols("NEW REPORT ON COMPANY POSITION")
    assert found == set()


def test_strip_html_handles_paragraph_tags():
    html = "<p>Short on <a href='x'>$ABC</a></p>"
    assert "ABC" in sse._extract_symbols(html)


# ── Feed fetch (mocked) ───────────────────────────────────────────────


def test_fetch_feed_returns_normalized_entries(monkeypatch):
    """The integration mocks `requests.get` + delegates to `feedparser.parse`.
    We mock both layers and verify the integration's output shape."""
    from app.integrations import short_seller_feeds as ssf

    class _R:
        status_code = 200
        content = b"<rss></rss>"  # parsed by mocked feedparser

    class _Entry:
        title = "Bear Cave: New Short on $XYZ"
        link = "https://thebearcave.substack.com/p/xyz"
        summary = "Allegations of accounting irregularities at $XYZ"
        published_parsed = (2026, 5, 15, 12, 0, 0, 0, 0, 0)

    class _Feed:
        entries = [_Entry()]

    monkeypatch.setattr(ssf.requests, "get", lambda *a, **kw: _R())

    import sys as _sys
    fake_mod = type(_sys.modules["app"])("feedparser")
    fake_mod.parse = lambda content: _Feed()
    monkeypatch.setitem(_sys.modules, "feedparser", fake_mod)

    out = ssf.fetch_feed("Bear Cave", "https://thebearcave.substack.com/feed")
    assert out is not None
    assert len(out) == 1
    e = out[0]
    assert e["firm"] == "Bear Cave"
    assert e["title"] == "Bear Cave: New Short on $XYZ"
    assert e["url"].endswith("/p/xyz")
    assert e["published_at"] is not None


def test_fetch_feed_returns_none_on_network_error(monkeypatch):
    from app.integrations import short_seller_feeds as ssf
    import requests

    def _raise(*a, **kw):
        raise requests.ConnectionError("dead")

    monkeypatch.setattr(ssf.requests, "get", _raise)
    assert ssf.fetch_feed("Anything", "https://example.invalid/feed") is None


# ── Full refresh cycle ────────────────────────────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'ss.db'}")
    run_migrations(engine=eng)
    # Seed coverage so the engine's known-symbols filter accepts our entries.
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO coverage_universe (user_id, symbol, tier) "
            "VALUES ('test', 'XYZ', 'active_coverage'), ('test', 'NKLA', 'watching')"
        ))
    monkeypatch.setattr("app.engines.short_seller_engine.get_engine", lambda: eng)
    return eng


def test_run_refresh_persists_matched_symbols(db_engine, monkeypatch):
    fake_entries = [
        {
            "firm": "Bear Cave",
            "title": "$XYZ Allegations of accounting fraud",
            "url": "https://thebearcave.substack.com/p/xyz-thesis",
            "published_at": datetime(2026, 5, 15, tzinfo=timezone.utc),
            "summary": "Detailed thesis on accounting irregularities at $XYZ",
        },
        {
            "firm": "Hindenburg Research",
            "title": "Short report: $NKLA fraud allegations",
            "url": "https://hindenburgresearch.com/nkla-fraud-2",
            "published_at": datetime(2026, 4, 1, tzinfo=timezone.utc),
            "summary": "Multiple sources allege fabricated revenue at $NKLA",
        },
        {
            # Unknown / non-coverage symbol → must be skipped
            "firm": "Bear Cave",
            "title": "$ZZZZ thesis",
            "url": "https://thebearcave.substack.com/p/zzz",
            "published_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            "summary": "x",
        },
    ]
    monkeypatch.setattr(
        "app.integrations.short_seller_feeds.fetch_all_feeds",
        lambda: fake_entries,
    )
    result = sse.run_short_seller_refresh(region="us")
    assert result["ok"] is True
    assert result["fetched"] == 3
    assert result["skipped_no_match"] == 1  # ZZZZ filtered

    # Per-symbol read
    xyz = sse.fetch_short_seller_signal("XYZ")
    assert xyz is not None
    assert xyz["count"] == 1
    assert xyz["reports"][0]["firm"] == "Bear Cave"

    nkla = sse.fetch_short_seller_signal("NKLA")
    assert nkla is not None
    assert nkla["count"] == 1
    assert nkla["reports"][0]["firm"] == "Hindenburg Research"


def test_run_refresh_idempotent_on_repeat(db_engine, monkeypatch):
    """Running the refresh twice must NOT double-count thanks to UNIQUE
    constraint."""
    fake_entries = [
        {
            "firm": "Bear Cave",
            "title": "$XYZ thesis",
            "url": "https://thebearcave.substack.com/p/xyz-thesis",
            "published_at": datetime(2026, 5, 15, tzinfo=timezone.utc),
            "summary": "x",
        },
    ]
    monkeypatch.setattr(
        "app.integrations.short_seller_feeds.fetch_all_feeds",
        lambda: fake_entries,
    )
    sse.run_short_seller_refresh(region="us")
    sse.run_short_seller_refresh(region="us")
    sig = sse.fetch_short_seller_signal("XYZ")
    assert sig["count"] == 1


def test_run_refresh_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(sse, "SHORT_SELLER_ENGINE_ENABLED", False)
    result = sse.run_short_seller_refresh(region="us")
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_fetch_signal_returns_none_when_no_reports(db_engine):
    assert sse.fetch_short_seller_signal("AAPL") is None


# ── Ledger surfaces the new dynamic token ─────────────────────────────


def test_short_seller_token_in_dynamic_provenance():
    assert "short_seller" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["short_seller"]
    assert "Short-seller" in label
    assert prov == "independent"


def test_compute_ledger_surfaces_short_seller_block():
    class _Stub:
        symbol = "XYZ"
        valuation_methods = None; dispersion = None
        forensic = None; fundamentals = None
        consensus = None; sell_side = None
        technicals = None; filing_sentiment = None
        insider = None; forward_model = None
        comps = None; quant_baseline = None
    led = compute_ledger(_Stub(), dynamic_present={"short_seller": True})
    labels = {b["block"] for b in led["blocks"]}
    assert any("Short-seller" in lbl for lbl in labels)
    assert led["counts"]["independent"] == 1
