"""Tests for the activist_engine (B2.a — Schedule 13D / 13D-A monitor)."""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

os.environ["ACTIVIST_ENGINE_ENABLED"] = "1"

from app.engines import activist_engine as ae  # noqa: E402
from app.engines.evidence_provenance import _DYNAMIC_PROVENANCE, compute_ledger  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'act.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.activist_engine.get_engine", lambda: eng)
    return eng


# ── Run refresh + persist ──────────────────────────────────────────────


def test_run_refresh_persists_matched_filings(db_engine, monkeypatch):
    fake_filings = [
        {
            "accession_no": "0001045969-26-000012",
            "form_type": "SC 13D",
            "filer_cik": "0001234567",
            "filer_name": "Elliott Investment Management L.P.",
            "subject_cik": "0000320193",
            "subject_name": "Apple Inc.",
            "filing_date": "2026-05-20",
        },
        {
            "accession_no": "0001045969-26-000013",
            "form_type": "SC 13D/A",
            "filer_cik": "0001234567",
            "filer_name": "Elliott Investment Management L.P.",
            "subject_cik": "0000320193",
            "subject_name": "Apple Inc.",
            "filing_date": "2026-05-25",
        },
        {
            # Subject CIK with no ticker match → must be skipped
            "accession_no": "0001045969-26-000014",
            "form_type": "SC 13D",
            "filer_cik": "0001234567",
            "filer_name": "Acme Activists",
            "subject_cik": "9999999999",
            "subject_name": "Private Co.",
            "filing_date": "2026-05-26",
        },
    ]
    monkeypatch.setattr(
        "app.integrations.edgar_13d.fetch_recent_13d_filings",
        lambda days=14, page_size=100: fake_filings,
    )

    def _cik_to_ticker(cik):
        return "AAPL" if str(cik or "").lstrip("0") == "320193" else None

    monkeypatch.setattr(
        "app.integrations.edgar_13d.cik_to_ticker", _cik_to_ticker
    )

    result = ae.run_activist_refresh()
    assert result["ok"] is True
    assert result["fetched"] == 3
    assert result["written_attempts"] == 2  # AAPL × 2
    assert result["skipped_no_ticker"] == 1

    sig = ae.fetch_activist_signal("AAPL")
    assert sig is not None
    assert sig["count"] == 2
    # filers should dedupe
    assert sig["filers"] == ["Elliott Investment Management L.P."]


def test_run_refresh_idempotent(db_engine, monkeypatch):
    fake = [{
        "accession_no": "0001-26-000001",
        "form_type": "SC 13D",
        "filer_cik": "0001",
        "filer_name": "Foo",
        "subject_cik": "320193",
        "subject_name": "Apple Inc.",
        "filing_date": "2026-05-01",
    }]
    monkeypatch.setattr(
        "app.integrations.edgar_13d.fetch_recent_13d_filings",
        lambda days=14, page_size=100: fake,
    )
    monkeypatch.setattr(
        "app.integrations.edgar_13d.cik_to_ticker",
        lambda cik: "AAPL" if cik else None,
    )
    ae.run_activist_refresh()
    ae.run_activist_refresh()
    sig = ae.fetch_activist_signal("AAPL")
    assert sig["count"] == 1


def test_run_refresh_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(ae, "ACTIVIST_ENGINE_ENABLED", False)
    result = ae.run_activist_refresh()
    assert result["ok"] is True and result.get("skipped") is True


def test_run_refresh_handles_None_filings(db_engine, monkeypatch):
    monkeypatch.setattr(
        "app.integrations.edgar_13d.fetch_recent_13d_filings",
        lambda days=14, page_size=100: None,
    )
    result = ae.run_activist_refresh()
    assert result["ok"] is False
    assert result["reason"] == "search_failed"


# ── S1 — recognized-activist whitelist ─────────────────────────────────


def test_is_recognized_activist_matches_curated_list():
    from app.engines.activist_engine import _is_recognized_activist
    assert _is_recognized_activist("Elliott Investment Management L.P.") is True
    assert _is_recognized_activist("STARBOARD VALUE LP") is True
    assert _is_recognized_activist("Trian Fund Management, L.P.") is True
    assert _is_recognized_activist("Icahn Capital LP") is True
    assert _is_recognized_activist("Pershing Square Capital Management") is True
    # Admin/fund filings should NOT match
    assert _is_recognized_activist("Franklin BSP Real Estate Debt BDC") is False
    assert _is_recognized_activist("Nuveen Municipal Credit Opportunities Fund") is False
    assert _is_recognized_activist("BlackRock New York Municipal Income Trust") is False
    # Empty/None safe
    assert _is_recognized_activist(None) is False
    assert _is_recognized_activist("") is False


def test_fetch_signal_ranks_recognized_activists_first(db_engine, monkeypatch):
    """Two filings on AAPL — one from Elliott (recognized), one from an
    admin BDC. Briefing fetch MUST put Elliott on top regardless of date."""
    fake = [
        {
            "accession_no": "0001-26-100002",
            "form_type": "SC 13D",
            "filer_cik": "0001",
            "filer_name": "Some BDC Trust",
            "subject_cik": "320193",
            "subject_name": "Apple Inc.",
            "filing_date": "2026-05-26",  # newer
        },
        {
            "accession_no": "0001-26-100001",
            "form_type": "SC 13D",
            "filer_cik": "0002",
            "filer_name": "Elliott Investment Management L.P.",
            "subject_cik": "320193",
            "subject_name": "Apple Inc.",
            "filing_date": "2026-05-20",  # older but RECOGNIZED
        },
    ]
    monkeypatch.setattr(
        "app.integrations.edgar_13d.fetch_recent_13d_filings",
        lambda days=14, page_size=100: fake,
    )
    monkeypatch.setattr(
        "app.integrations.edgar_13d.cik_to_ticker",
        lambda cik: "AAPL" if cik else None,
    )
    ae.run_activist_refresh()
    sig = ae.fetch_activist_signal("AAPL")
    assert sig is not None
    assert sig["count"] == 2
    assert sig["known_activist_count"] == 1
    assert sig["known_activist_filers"] == ["Elliott Investment Management L.P."]
    # Elliott on top despite being older
    assert sig["filings"][0]["filer_name"] == "Elliott Investment Management L.P."
    assert sig["filings"][0]["is_known_activist"] is True
    assert sig["filings"][1]["is_known_activist"] is False


def test_fetch_signal_handles_all_unrecognized_filers(db_engine, monkeypatch):
    """Admin-only filings: known_activist_count=0 + known list empty,
    but signal still surfaces (the LA decides how much to weigh it)."""
    fake = [{
        "accession_no": "0001-26-200001",
        "form_type": "SC 13D",
        "filer_cik": "0001",
        "filer_name": "Random BDC",
        "subject_cik": "320193",
        "subject_name": "Apple Inc.",
        "filing_date": "2026-05-20",
    }]
    monkeypatch.setattr(
        "app.integrations.edgar_13d.fetch_recent_13d_filings",
        lambda days=14, page_size=100: fake,
    )
    monkeypatch.setattr(
        "app.integrations.edgar_13d.cik_to_ticker",
        lambda cik: "AAPL" if cik else None,
    )
    ae.run_activist_refresh()
    sig = ae.fetch_activist_signal("AAPL")
    assert sig["count"] == 1
    assert sig["known_activist_count"] == 0
    assert sig["known_activist_filers"] == []
    assert sig["filings"][0]["is_known_activist"] is False


def test_extra_firms_env_var(monkeypatch):
    """`ACTIVIST_EXTRA_FIRMS` env extension adds matchable substrings."""
    from app.engines import activist_engine as _ae
    monkeypatch.setenv("ACTIVIST_EXTRA_FIRMS", "acme activism, beta engaged")
    assert _ae._is_recognized_activist("ACME Activism LLC") is True
    assert _ae._is_recognized_activist("BETA ENGAGED CAPITAL") is True


# ── Briefing fetch ────────────────────────────────────────────────────


def test_fetch_signal_returns_none_when_no_filings(db_engine):
    assert ae.fetch_activist_signal("NVDA") is None


def test_fetch_signal_skips_filings_outside_lookback(db_engine, monkeypatch):
    """Filings older than ACTIVIST_BRIEFING_LOOKBACK_DAYS must not surface."""
    fake = [{
        "accession_no": "0001-22-000001",
        "form_type": "SC 13D",
        "filer_cik": "0001",
        "filer_name": "Old Filer",
        "subject_cik": "320193",
        "subject_name": "Apple Inc.",
        # Way outside 180-day window
        "filing_date": (date.today() - timedelta(days=400)).isoformat(),
    }]
    monkeypatch.setattr(
        "app.integrations.edgar_13d.fetch_recent_13d_filings",
        lambda days=14, page_size=100: fake,
    )
    monkeypatch.setattr(
        "app.integrations.edgar_13d.cik_to_ticker",
        lambda cik: "AAPL" if cik else None,
    )
    ae.run_activist_refresh()
    assert ae.fetch_activist_signal("AAPL") is None


# ── Ledger token ─────────────────────────────────────────────────────


def test_activist_token_in_dynamic_provenance():
    assert "activist" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["activist"]
    assert "Activist" in label
    assert prov == "independent"


def test_compute_ledger_surfaces_activist_block():
    class _Stub:
        symbol = "AAPL"
        valuation_methods = None; dispersion = None
        forensic = None; fundamentals = None
        consensus = None; sell_side = None
        technicals = None; filing_sentiment = None
        insider = None; forward_model = None
        comps = None; quant_baseline = None
    led = compute_ledger(_Stub(), dynamic_present={"activist": True})
    labels = {b["block"] for b in led["blocks"]}
    assert any("Activist" in lbl for lbl in labels)
    assert led["counts"]["independent"] == 1
