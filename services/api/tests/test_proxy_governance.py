"""Tests for B2.b — DEF 14A proxy governance engine."""
from __future__ import annotations

import os
from datetime import date

import pytest
from sqlalchemy import create_engine, text

os.environ["PROXY_GOVERNANCE_ENABLED"] = "1"

from app.engines import proxy_governance_engine as pge  # noqa: E402
from app.engines.evidence_provenance import _DYNAMIC_PROVENANCE, compute_ledger  # noqa: E402
from app.integrations import edgar_def14a as ed14  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


# ── _strip_html ─────────────────────────────────────────────────────────


def test_strip_html_handles_block_tags():
    raw = (
        "<p>Board has 11 directors.</p>"
        "<p>9 are independent.</p>"
        "<div>CEO is also chair.</div>"
    )
    out = ed14._strip_html(raw)
    assert "Board has 11 directors." in out
    assert "9 are independent." in out
    assert "<p>" not in out
    # Block tags should produce newline separation
    assert "directors.\n" in out or "directors. \n" in out


def test_strip_html_decodes_entities():
    out = ed14._strip_html("Tom &amp; Jerry &mdash; an old story")
    assert "Tom & Jerry" in out
    assert "—" in out


def test_strip_html_empty_safe():
    assert ed14._strip_html("") == ""
    assert ed14._strip_html(None) == ""  # type: ignore[arg-type]


# ── find_latest_def14a (mocked HTTP) ────────────────────────────────────


def _fake_submissions_response(forms_dates: list[tuple[str, str, str, str]]):
    """forms_dates: list of (form, accession_no, filing_date, primary_doc)."""
    return {
        "filings": {
            "recent": {
                "form": [f for f, *_ in forms_dates],
                "accessionNumber": [a for _, a, *_ in forms_dates],
                "filingDate": [d for _, _, d, _ in forms_dates],
                "primaryDocument": [p for *_, p in forms_dates],
            }
        }
    }


class _MockResp:
    def __init__(self, status_code=200, json_body=None, text_body=""):
        self.status_code = status_code
        self._json = json_body
        self.text = text_body

    def json(self):
        if self._json is None:
            raise ValueError("not json")
        return self._json


def test_find_latest_def14a_returns_most_recent(monkeypatch):
    monkeypatch.setattr(
        ed14.requests, "get",
        lambda url, **kw: _MockResp(
            200,
            _fake_submissions_response([
                ("10-K",     "0001-25-000050", "2025-02-15", "10k.htm"),
                ("DEF 14A",  "0001-25-000060", "2025-04-15", "proxy2025.htm"),
                ("DEF 14A",  "0001-24-000060", "2024-04-15", "proxy2024.htm"),
            ])
        ),
    )
    out = ed14.find_latest_def14a("320193")
    assert out is not None
    assert out["accession_no"] == "0001-25-000060"
    assert out["filing_date"] == "2025-04-15"
    assert out["primary_doc"] == "proxy2025.htm"
    assert "/Archives/edgar/data/320193/" in out["primary_url"]


def test_find_latest_def14a_returns_none_when_no_proxy(monkeypatch):
    monkeypatch.setattr(
        ed14.requests, "get",
        lambda url, **kw: _MockResp(
            200,
            _fake_submissions_response([
                ("10-K", "0001-25-000050", "2025-02-15", "10k.htm"),
            ])
        ),
    )
    assert ed14.find_latest_def14a("320193") is None


def test_find_latest_def14a_handles_network_error(monkeypatch):
    import requests as _r
    def _raise(*a, **kw):
        raise _r.ConnectionError("dead")
    monkeypatch.setattr(ed14.requests, "get", _raise)
    assert ed14.find_latest_def14a("320193") is None


def test_fetch_def14a_text_truncates_long_body(monkeypatch):
    long_body = "Board composition note. " * 20000  # ~480K chars
    monkeypatch.setattr(
        ed14.requests, "get",
        lambda url, **kw: _MockResp(200, text_body=long_body),
    )
    out = ed14.fetch_def14a_text("https://www.sec.gov/Archives/edgar/data/x")
    assert out is not None
    assert len(out) <= ed14._BODY_MAX_CHARS
    assert out.startswith("Board composition note.")


# ── Engine flow (CIK + DEF 14A + Haiku all mocked) ────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'pg.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.proxy_governance_engine.get_engine", lambda: eng)
    return eng


def _stub_haiku(payload):
    """Replace `_call_haiku_extraction` with a function returning `payload`."""
    return lambda body: payload


def _stub_def14a_chain(monkeypatch, *, cik="0000320193", proxy_meta=None, body="x" * 6000):
    """Stub the chain CIK resolution → DEF 14A find → text fetch."""
    monkeypatch.setattr(pge, "_resolve_cik", lambda sym: cik)
    monkeypatch.setattr(
        "app.integrations.edgar_def14a.find_latest_def14a",
        lambda c: proxy_meta,
    )
    monkeypatch.setattr(
        "app.integrations.edgar_def14a.fetch_def14a_text",
        lambda url: body,
    )


def test_extract_governance_full_flow(monkeypatch, db_engine):
    proxy_meta = {
        "accession_no": "0001045969-25-000060",
        "filing_date": "2025-04-15",
        "primary_doc": "proxy2025.htm",
        "primary_url": "https://www.sec.gov/Archives/edgar/data/320193/000104596925000060/proxy2025.htm",
        "filing_url": "https://www.sec.gov/Archives/edgar/data/320193/000104596925000060/0001045969-25-000060-index.htm",
    }
    _stub_def14a_chain(monkeypatch, proxy_meta=proxy_meta)
    haiku_out = {
        "board_size": 11,
        "board_independence_pct": 82.0,
        "avg_director_tenure_years": 6.5,
        "ceo_chair_combined": True,
        "lead_independent_director_present": True,
        "ceo_pay_total_usd": 27_000_000,
        "ceo_pay_ratio": 311,
        "say_on_pay_opposition_pct": 12.5,
        "auditor_ratification_opposition_pct": 1.8,
        "related_party_transactions_count": 2,
        "shareholder_proposals": [
            {"topic": "Lobbying disclosure", "sponsor": "AFSCME",
             "board_recommendation": "AGAINST", "outcome": "FAILED"},
        ],
        "anti_takeover_provisions": ["advance_notice_bylaws", "exclusive_forum"],
        "red_flags": [
            {"category": "excessive_pay", "severity": "MEDIUM",
             "note": "311x CEO pay ratio above S&P 500 median 269x"}
        ],
        "summary": "Apple's governance is strong (82% indep board) but CEO/Chair combined with 311x pay ratio.",
    }
    monkeypatch.setattr(pge, "_call_haiku_extraction", _stub_haiku(haiku_out))
    payload = pge.extract_governance("AAPL", company_name="Apple Inc.")
    assert payload is not None
    assert payload["symbol"] == "AAPL"
    assert payload["accession_no"] == proxy_meta["accession_no"]
    assert payload["fiscal_year"] == 2025
    assert payload["board_independence_pct"] == 82.0
    assert payload["summary"].startswith("Apple's governance")


def test_extract_governance_returns_none_when_cik_missing(monkeypatch, db_engine):
    monkeypatch.setattr(pge, "_resolve_cik", lambda sym: None)
    assert pge.extract_governance("XYZ") is None


def test_extract_governance_returns_none_when_no_proxy(monkeypatch, db_engine):
    _stub_def14a_chain(monkeypatch, proxy_meta=None)
    assert pge.extract_governance("AAPL") is None


def test_extract_governance_returns_none_when_body_too_short(monkeypatch, db_engine):
    proxy_meta = {
        "accession_no": "x", "filing_date": "2025-04-15", "primary_doc": "x.htm",
        "primary_url": "u", "filing_url": "u",
    }
    _stub_def14a_chain(monkeypatch, proxy_meta=proxy_meta, body="too short")
    assert pge.extract_governance("AAPL") is None


def test_run_refresh_persists_and_is_idempotent(monkeypatch, db_engine):
    proxy_meta = {
        "accession_no": "0001-25-000060",
        "filing_date": "2025-04-15",
        "primary_doc": "p.htm",
        "primary_url": "https://x/p.htm",
        "filing_url": "https://x/index.htm",
    }
    _stub_def14a_chain(monkeypatch, proxy_meta=proxy_meta)
    monkeypatch.setattr(
        pge, "_call_haiku_extraction",
        _stub_haiku({
            "board_size": 11, "summary": "ok",
            "anti_takeover_provisions": ["staggered_board"],
            "red_flags": [],
        }),
    )
    profiles = [{"symbol": "AAPL", "company_name": "Apple"}]
    r1 = pge.run_proxy_governance_refresh(profiles)
    assert r1["ok"] is True
    assert r1["written"] == 1
    # Re-run: existing row → skipped_dupe, no extra Haiku spend.
    r2 = pge.run_proxy_governance_refresh(profiles)
    assert r2["ok"] is True
    assert r2["written"] == 0
    assert r2["skipped_dupe"] == 1


def test_run_refresh_noop_when_flag_disabled(monkeypatch, db_engine):
    monkeypatch.setattr(pge, "PROXY_GOVERNANCE_ENABLED", False)
    r = pge.run_proxy_governance_refresh([{"symbol": "AAPL"}])
    assert r["ok"] is True
    assert r.get("skipped") is True


def test_fetch_governance_signal_reads_persisted_row(monkeypatch, db_engine):
    proxy_meta = {
        "accession_no": "0001-25-000099",
        "filing_date": date.today().isoformat(),
        "primary_doc": "p.htm",
        "primary_url": "https://x/p.htm",
        "filing_url": "https://x/index.htm",
    }
    _stub_def14a_chain(monkeypatch, proxy_meta=proxy_meta)
    monkeypatch.setattr(
        pge, "_call_haiku_extraction",
        _stub_haiku({
            "board_size": 9, "board_independence_pct": 90.0,
            "ceo_chair_combined": False, "summary": "Strong governance",
            "anti_takeover_provisions": [],
            "red_flags": [{"category": "excessive_pay", "severity": "LOW", "note": "n"}],
        }),
    )
    pge.run_proxy_governance_refresh([{"symbol": "MSFT"}])
    sig = pge.fetch_governance_signal("MSFT")
    assert sig is not None
    assert sig["board_size"] == 9
    assert sig["board_independence_pct"] == 90.0
    assert sig["summary"] == "Strong governance"
    # Red flags decoded as list of dicts (JSON parsing in fetch)
    assert sig["red_flags"][0]["category"] == "excessive_pay"


def test_fetch_governance_signal_filters_stale_rows(monkeypatch, db_engine):
    """A proxy filed long before the briefing window MUST NOT surface."""
    monkeypatch.setattr(pge, "PROXY_GOVERNANCE_BRIEFING_MAX_AGE_DAYS", 30)
    proxy_meta = {
        "accession_no": "0001-22-000060",
        "filing_date": "2022-04-15",
        "primary_doc": "p.htm",
        "primary_url": "https://x/p.htm",
        "filing_url": "https://x/index.htm",
    }
    _stub_def14a_chain(monkeypatch, proxy_meta=proxy_meta)
    monkeypatch.setattr(
        pge, "_call_haiku_extraction",
        _stub_haiku({"board_size": 9, "summary": "ok",
                     "anti_takeover_provisions": [], "red_flags": []}),
    )
    pge.run_proxy_governance_refresh([{"symbol": "OLDCO"}])
    assert pge.fetch_governance_signal("OLDCO") is None


# ── Ledger token surfaces ──────────────────────────────────────────────


def test_proxy_governance_token_in_dynamic_provenance():
    assert "proxy_governance" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["proxy_governance"]
    assert "DEF 14A" in label or "Governance" in label
    assert prov == "self_reported"


def test_compute_ledger_surfaces_governance_block():
    class _Stub:
        symbol = "AAPL"
        valuation_methods = None; dispersion = None
        forensic = None; fundamentals = None
        consensus = None; sell_side = None
        technicals = None; filing_sentiment = None
        insider = None; forward_model = None
        comps = None; quant_baseline = None
    led = compute_ledger(_Stub(), dynamic_present={"proxy_governance": True})
    labels = {b["block"] for b in led["blocks"]}
    assert any("Governance" in lbl or "DEF 14A" in lbl for lbl in labels)
    assert led["counts"]["self_reported"] == 1
