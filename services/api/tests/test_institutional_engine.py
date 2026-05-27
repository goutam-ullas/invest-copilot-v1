# tests/test_institutional_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import institutional_engine as ie
from app.engines.institutional_engine import (
    _find_info_table_url,
    _index_holdings_by_cusip,
    _latest_13f_filings,
    _parse_info_table,
    fetch_institutional_signal,
    run_institutional_refresh,
)

AAPL_CUSIP = "037833100"
NVDA_CUSIP = "67066G104"

# ---------------------------------------------------------------------------
# 13F information-table XML fixtures (namespaced, as SEC emits them)
# ---------------------------------------------------------------------------

_INFO_TABLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ns1:informationTable xmlns:ns1="http://www.sec.gov/edgar/document/thirteenf/informationtable">
  <ns1:infoTable>
    <ns1:nameOfIssuer>APPLE INC</ns1:nameOfIssuer>
    <ns1:titleOfClass>COM</ns1:titleOfClass>
    <ns1:cusip>037833100</ns1:cusip>
    <ns1:value>123456789</ns1:value>
    <ns1:shrsOrPrnAmt>
      <ns1:sshPrnamt>1000000</ns1:sshPrnamt>
      <ns1:sshPrnamtType>SH</ns1:sshPrnamtType>
    </ns1:shrsOrPrnAmt>
    <ns1:investmentDiscretion>SOLE</ns1:investmentDiscretion>
  </ns1:infoTable>
  <ns1:infoTable>
    <ns1:nameOfIssuer>APPLE INC</ns1:nameOfIssuer>
    <ns1:titleOfClass>COM</ns1:titleOfClass>
    <ns1:cusip>037833100</ns1:cusip>
    <ns1:value>5000000</ns1:value>
    <ns1:shrsOrPrnAmt>
      <ns1:sshPrnamt>200000</ns1:sshPrnamt>
      <ns1:sshPrnamtType>SH</ns1:sshPrnamtType>
    </ns1:shrsOrPrnAmt>
    <ns1:putCall>Put</ns1:putCall>
    <ns1:investmentDiscretion>SOLE</ns1:investmentDiscretion>
  </ns1:infoTable>
  <ns1:infoTable>
    <ns1:nameOfIssuer>SOME OTHER CO</ns1:nameOfIssuer>
    <ns1:titleOfClass>COM</ns1:titleOfClass>
    <ns1:cusip>999999999</ns1:cusip>
    <ns1:value>42</ns1:value>
    <ns1:shrsOrPrnAmt>
      <ns1:sshPrnamt>123</ns1:sshPrnamt>
      <ns1:sshPrnamtType>SH</ns1:sshPrnamtType>
    </ns1:shrsOrPrnAmt>
  </ns1:infoTable>
</ns1:informationTable>
"""


# ---------------------------------------------------------------------------
# DB fixture — only the institutional_ownership table
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS institutional_ownership (
              id               INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol           TEXT NOT NULL,
              period_date      TEXT NOT NULL,
              institution_name TEXT,
              institution_cik  TEXT,
              shares           REAL,
              pct_outstanding  REAL,
              change_shares    REAL,
              change_pct       REAL,
              filing_date      TEXT,
              created_at       TEXT DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(symbol, period_date, institution_cik)
            )
        """))
    return eng


# ---------------------------------------------------------------------------
# 1. Pure parser: namespace stripping, option exclusion
# ---------------------------------------------------------------------------

def test_parse_info_table_basic():
    holdings = _parse_info_table(_INFO_TABLE_XML)
    # 3 infoTable rows parsed (option included at parse stage; filtered later).
    assert len(holdings) == 3
    aapl = [h for h in holdings if h["cusip"] == AAPL_CUSIP]
    assert len(aapl) == 2
    long_pos = [h for h in aapl if not h["put_call"]][0]
    assert long_pos["shares"] == 1000000.0
    assert long_pos["value_usd"] == 123456789.0
    assert long_pos["name_of_issuer"] == "APPLE INC"
    put_pos = [h for h in aapl if h["put_call"]][0]
    assert put_pos["put_call"] == "Put"


def test_parse_info_table_malformed_returns_empty():
    assert _parse_info_table("<not valid xml") == []
    assert _parse_info_table("") == []


# ---------------------------------------------------------------------------
# 2. _index_holdings_by_cusip — filter + sum + option exclusion
# ---------------------------------------------------------------------------

def test_index_holdings_filters_and_sums():
    holdings = _parse_info_table(_INFO_TABLE_XML)
    idx = _index_holdings_by_cusip(holdings, {AAPL_CUSIP})
    # Only AAPL retained; the put option excluded; non-target dropped.
    assert set(idx.keys()) == {AAPL_CUSIP}
    assert idx[AAPL_CUSIP]["shares"] == 1000000.0  # option's 200k excluded


def test_index_holdings_sums_duplicate_long_rows():
    # Two long SH rows for the same CUSIP should sum.
    holdings = [
        {"cusip": AAPL_CUSIP, "name_of_issuer": "APPLE INC", "shares": 100.0,
         "value_usd": 10.0, "shares_type": "SH", "put_call": ""},
        {"cusip": AAPL_CUSIP, "name_of_issuer": "APPLE INC", "shares": 50.0,
         "value_usd": 5.0, "shares_type": "SH", "put_call": ""},
    ]
    idx = _index_holdings_by_cusip(holdings, {AAPL_CUSIP})
    assert idx[AAPL_CUSIP]["shares"] == 150.0


# ---------------------------------------------------------------------------
# 3. EDGAR navigation via monkeypatched HTTP
# ---------------------------------------------------------------------------

def test_latest_13f_filings(monkeypatch):
    fake = {
        "filings": {"recent": {
            "form": ["10-K", "13F-HR", "13F-HR", "4"],
            "accessionNumber": ["0000-00-0", "0001-22-1", "0001-22-2", "0001-22-3"],
            "filingDate": ["2026-02-01", "2026-02-14", "2025-11-14", "2026-01-01"],
            "reportDate": ["2025-12-31", "2025-12-31", "2025-09-30", ""],
        }}
    }
    monkeypatch.setattr(ie, "_fetch_json", lambda url: fake)
    out = _latest_13f_filings("0000102909", n=2)
    assert len(out) == 2
    assert out[0]["accession"] == "0001221"
    assert out[0]["period_date"] == "2025-12-31"
    assert out[1]["period_date"] == "2025-09-30"


def test_find_info_table_url_picks_non_cover_xml(monkeypatch):
    fake_index = {"directory": {"item": [
        {"name": "primary_doc.xml"},
        {"name": "0001234567-form13fInfoTable.xml"},
        {"name": "primary_doc.html"},
    ]}}
    monkeypatch.setattr(ie, "_fetch_json", lambda url: fake_index)
    url = _find_info_table_url("0000102909", "0001221")
    assert url is not None
    assert url.endswith("0001234567-form13fInfoTable.xml")


def test_find_info_table_url_none_when_only_cover(monkeypatch):
    fake_index = {"directory": {"item": [{"name": "primary_doc.xml"}]}}
    monkeypatch.setattr(ie, "_fetch_json", lambda url: fake_index)
    assert _find_info_table_url("0000102909", "0001221") is None


# ---------------------------------------------------------------------------
# 4. run_institutional_refresh end-to-end (canned filer holdings)
# ---------------------------------------------------------------------------

def test_run_refresh_persists_and_aggregates(db_engine, monkeypatch):
    monkeypatch.setattr(ie, "get_engine", lambda: db_engine)
    # Shrink the filer universe to two known filers.
    monkeypatch.setattr(ie, "LARGE_13F_FILERS", {
        "0000102909": "Vanguard Group Inc",
        "0001364742": "BlackRock Inc",
    })

    def fake_collect(cik, target_cusips):
        if cik == "0000102909":
            return {
                "period_date": "2025-12-31",
                "filing_date": "2026-02-14",
                "current": {AAPL_CUSIP: {"cusip": AAPL_CUSIP, "name_of_issuer": "APPLE INC",
                                         "shares": 1_300_000_000.0, "value_usd": 0.0}},
                "prior": {AAPL_CUSIP: {"cusip": AAPL_CUSIP, "name_of_issuer": "APPLE INC",
                                       "shares": 1_250_000_000.0, "value_usd": 0.0}},
            }
        if cik == "0001364742":
            return {
                "period_date": "2025-12-31",
                "filing_date": "2026-02-13",
                "current": {AAPL_CUSIP: {"cusip": AAPL_CUSIP, "name_of_issuer": "APPLE INC",
                                         "shares": 1_050_000_000.0, "value_usd": 0.0}},
                "prior": {},  # no prior parsed → change None
            }
        return {}

    monkeypatch.setattr(ie, "_collect_filer_holdings", fake_collect)

    result = run_institutional_refresh(["AAPL"], region="us")
    assert result["ok"] is True
    assert result["count"] == 2
    assert result["filers_with_data"] == 2

    sig = fetch_institutional_signal("AAPL")
    assert sig is not None
    assert sig["as_of"] == "2025-12-31"
    assert sig["holder_count"] == 2
    assert sig["total_shares"] == pytest.approx(2_350_000_000.0)
    # Top holder = Vanguard (largest position).
    assert sig["top_holders"][0]["institution_name"] == "Vanguard Group Inc"
    assert sig["top_holders"][0]["shares"] == pytest.approx(1_300_000_000.0)
    # Net flow only counts holders with a change: Vanguard +50M.
    assert sig["net_change_shares"] == pytest.approx(50_000_000.0)


def test_run_refresh_upsert_idempotent(db_engine, monkeypatch):
    monkeypatch.setattr(ie, "get_engine", lambda: db_engine)
    monkeypatch.setattr(ie, "LARGE_13F_FILERS", {"0000102909": "Vanguard Group Inc"})
    monkeypatch.setattr(ie, "_collect_filer_holdings", lambda cik, t: {
        "period_date": "2025-12-31", "filing_date": "2026-02-14",
        "current": {AAPL_CUSIP: {"cusip": AAPL_CUSIP, "name_of_issuer": "APPLE INC",
                                 "shares": 100.0, "value_usd": 0.0}},
        "prior": {},
    })
    run_institutional_refresh(["AAPL"], region="us")
    run_institutional_refresh(["AAPL"], region="us")
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM institutional_ownership")).fetchone()[0]
    assert n == 1  # UNIQUE(symbol, period_date, institution_cik) → upsert, not dup


def test_fetch_signal_latest_per_institution_across_periods(db_engine, monkeypatch):
    """Filers file on different lags; the signal must include each
    institution's most-recent row, not just the single freshest period."""
    monkeypatch.setattr(ie, "get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO institutional_ownership
                (symbol, period_date, institution_name, institution_cik, shares, filing_date)
            VALUES
                ('AAPL', '2025-12-31', 'Vanguard', '0000102909', 1400000000, '2026-01-29'),
                ('AAPL', '2024-06-30', 'BlackRock', '0001364742', 1050000000, '2024-08-13'),
                ('AAPL', '2026-03-31', 'State Street', '0000093751', 600000000, '2026-05-15')
        """))
    sig = fetch_institutional_signal("AAPL")
    assert sig is not None
    # All three institutions present despite differing periods.
    assert sig["holder_count"] == 3
    names = {h["institution_name"] for h in sig["top_holders"]}
    assert names == {"Vanguard", "BlackRock", "State Street"}
    # as_of is the freshest period across holders.
    assert sig["as_of"] == "2026-03-31"
    assert sig["total_shares"] == pytest.approx(3_050_000_000.0)


# ---------------------------------------------------------------------------
# 5. Edge cases
# ---------------------------------------------------------------------------

def test_fetch_signal_empty_returns_none(db_engine, monkeypatch):
    monkeypatch.setattr(ie, "get_engine", lambda: db_engine)
    assert fetch_institutional_signal("AAPL") is None


def test_refresh_no_mapped_cusips(db_engine, monkeypatch):
    monkeypatch.setattr(ie, "get_engine", lambda: db_engine)
    result = run_institutional_refresh(["ZZZZ_NOT_A_SYMBOL"], region="us")
    assert result["ok"] is True
    assert result["count"] == 0
    assert result["reason"] == "no_mapped_cusips"


def test_refresh_disabled(monkeypatch):
    monkeypatch.setattr(ie, "INSTITUTIONAL_ENGINE_ENABLED", False)
    result = run_institutional_refresh(["AAPL"], region="us")
    assert result["ok"] is True
    assert result["skipped"] is True
