"""Integration-shape tests for app.integrations.sec_gov.

These guard the URL-construction contract of `fetch_recent_filings_us` and
prevent the Host-header bug (Host: data.sec.gov sent for www.sec.gov/Archives
URLs → 404) from regressing."""

from __future__ import annotations

import pytest

from app.integrations import sec_gov


@pytest.mark.unit
def test_sec_headers_have_no_host_key():
    """Regression guard. SEC_HEADERS must NOT pin Host — `requests` derives Host
    from the URL netloc, so a hard-coded Host: data.sec.gov silently 404s any
    request to www.sec.gov/Archives/..."""
    assert "Host" not in sec_gov.SEC_HEADERS


@pytest.mark.unit
def test_fetch_recent_filings_us_constructs_archives_url(monkeypatch):
    """`fetch_recent_filings_us` must build the Archives URL with the int-cast
    CIK (zeros stripped) + accession with dashes removed + primary document.
    This is the JNJ-shaped repro from the F10 follow-up."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: "0000200406")

    fake_payload = {
        "filings": {
            "recent": {
                "form":              ["10-K", "10-Q", "8-K"],
                "accessionNumber":   ["0000200406-26-000016", "0000200406-25-000099", "0000200406-25-000100"],
                "primaryDocument":   ["jnj-20251228.htm",      "jnj-q3.htm",            "jnj-8k.htm"],
                "filingDate":        ["2026-02-11",            "2025-10-30",            "2025-11-15"],
            }
        }
    }
    monkeypatch.setattr(sec_gov, "fetch_company_submissions", lambda cik: fake_payload)

    rows = sec_gov.fetch_recent_filings_us("JNJ", ["10-K"], max_n=1, sleep_seconds=0.0)
    assert len(rows) == 1
    assert rows[0]["formType"] == "10-K"
    assert rows[0]["filedAt"] == "2026-02-11"
    assert rows[0]["title"] == "JNJ 10-K"
    assert rows[0]["linkToHtml"] == (
        "https://www.sec.gov/Archives/edgar/data/200406/"
        "000020040626000016/jnj-20251228.htm"
    )


@pytest.mark.unit
def test_fetch_recent_filings_us_filters_form_types(monkeypatch):
    """Non-matching form types are skipped; max_n caps the result count."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: "0000019617")

    fake_payload = {
        "filings": {
            "recent": {
                "form":            ["10-Q", "10-K", "10-K", "8-K"],
                "accessionNumber": ["a-1",  "a-2",  "a-3",  "a-4"],
                "primaryDocument": ["q.htm", "k1.htm", "k2.htm", "8k.htm"],
                "filingDate":      ["2025-10-01", "2026-02-22", "2025-02-23", "2025-12-01"],
            }
        }
    }
    monkeypatch.setattr(sec_gov, "fetch_company_submissions", lambda cik: fake_payload)

    rows = sec_gov.fetch_recent_filings_us("JPM", ["10-K"], max_n=2, sleep_seconds=0.0)
    assert [r["filedAt"] for r in rows] == ["2026-02-22", "2025-02-23"]
    assert all("/Archives/edgar/data/19617/" in r["linkToHtml"] for r in rows)


@pytest.mark.unit
def test_fetch_recent_filings_us_returns_empty_for_unknown_ticker(monkeypatch):
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: None)

    def _should_not_call(_cik):
        raise AssertionError("submissions must not be fetched when CIK lookup fails")
    monkeypatch.setattr(sec_gov, "fetch_company_submissions", _should_not_call)

    assert sec_gov.fetch_recent_filings_us("ZZZZ", ["10-K"], sleep_seconds=0.0) == []
