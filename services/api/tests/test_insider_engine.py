# tests/test_insider_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.insider_engine import (
    _parse_form4_xml,
    compute_insider_signal,
    fetch_insider_signals,
    run_insider_refresh,
)

# ---------------------------------------------------------------------------
# Minimal Form 4 XML fixtures
# ---------------------------------------------------------------------------

_FORM4_BUY_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer>
    <issuerName>Test Corp</issuerName>
    <issuerCik>0001234567</issuerCik>
    <issuerTradingSymbol>TEST</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerName>Jane Smith</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isOfficer>1</isOfficer>
      <isDirector>0</isDirector>
      <isTenPercentOwner>0</isTenPercentOwner>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-01-15</value></transactionDate>
      <transactionAmounts>
        <transactionShares><value>1000</value></transactionShares>
        <transactionPricePerShare><value>50.00</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
"""

_FORM4_SELL_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer>
    <issuerName>Test Corp</issuerName>
    <issuerCik>0001234567</issuerCik>
    <issuerTradingSymbol>TEST</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerName>Bob Jones</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isOfficer>1</isOfficer>
      <isDirector>0</isDirector>
      <isTenPercentOwner>0</isTenPercentOwner>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-01-20</value></transactionDate>
      <transactionAmounts>
        <transactionShares><value>500</value></transactionShares>
        <transactionPricePerShare><value>55.00</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
"""

_FORM4_DIRECTOR_BUY_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer>
    <issuerName>Test Corp</issuerName>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerName>Alice Board</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isOfficer>0</isOfficer>
      <isDirector>1</isDirector>
      <isTenPercentOwner>0</isTenPercentOwner>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-01-10</value></transactionDate>
      <transactionAmounts>
        <transactionShares><value>200</value></transactionShares>
        <transactionPricePerShare><value>48.00</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
"""


# ---------------------------------------------------------------------------
# DB fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    """Create a minimal SQLite DB with only the insider-related tables."""
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS insider_transactions (
              id               INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol           TEXT NOT NULL,
              cik              TEXT,
              filer_name       TEXT,
              filer_role       TEXT,
              transaction_date TEXT,
              transaction_type TEXT,
              shares           REAL,
              price_per_share  REAL,
              value_usd        REAL,
              form_type        TEXT DEFAULT '4',
              filed_at         TEXT,
              accession_number TEXT,
              created_at       TEXT DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(symbol, accession_number, filer_name, transaction_date)
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS insider_signals (
              id                  INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol              TEXT NOT NULL,
              region              TEXT NOT NULL DEFAULT 'us',
              run_ts              TEXT,
              net_buy_90d_usd     REAL,
              net_buy_180d_usd    REAL,
              exec_buy_count      INTEGER,
              exec_sell_count     INTEGER,
              director_buy_count  INTEGER,
              major_holder_entry  INTEGER DEFAULT 0,
              major_holder_exit   INTEGER DEFAULT 0,
              signals_json        TEXT,
              cluster_buy_flag    INTEGER,
              cluster_buy_count   INTEGER,
              cluster_buy_window_days INTEGER,
              avg_buy_value_usd   REAL,
              max_buy_value_usd   REAL,
              buy_sell_ratio      REAL,
              short_interest_pct  REAL,
              short_interest_trend TEXT,
              created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(symbol, run_ts)
            )
        """))
    return eng


# ---------------------------------------------------------------------------
# 1. _parse_form4_xml — buy transaction
# ---------------------------------------------------------------------------

def test_parse_form4_xml_basic_buy():
    """Parse officer purchase: type=P, filer_role=officer, value_usd=50000."""
    txns = _parse_form4_xml(_FORM4_BUY_XML)
    assert len(txns) == 1
    t = txns[0]
    assert t["transaction_type"] == "P"
    assert t["filer_role"] == "officer"
    assert t["filer_name"] == "Jane Smith"
    assert t["shares"] == 1000.0
    assert t["price_per_share"] == 50.0
    assert t["value_usd"] == pytest.approx(50_000.0)
    assert t["transaction_date"] == "2026-01-15"


def test_parse_form4_xml_basic_sell():
    """Parse officer sale: type=S, filer_role=officer."""
    txns = _parse_form4_xml(_FORM4_SELL_XML)
    assert len(txns) == 1
    t = txns[0]
    assert t["transaction_type"] == "S"
    assert t["filer_role"] == "officer"
    assert t["value_usd"] == pytest.approx(27_500.0)


def test_parse_form4_xml_director():
    """Parse director purchase: filer_role=director."""
    txns = _parse_form4_xml(_FORM4_DIRECTOR_BUY_XML)
    assert len(txns) == 1
    assert txns[0]["filer_role"] == "director"
    assert txns[0]["transaction_type"] == "P"


def test_parse_form4_xml_empty():
    """Empty / invalid XML returns empty list without raising."""
    assert _parse_form4_xml("") == []
    assert _parse_form4_xml("<bad xml>") == []


# ---------------------------------------------------------------------------
# 2. compute_insider_signal — net buy > 0
# ---------------------------------------------------------------------------

def _seed_transactions(conn, rows: list[dict]) -> None:
    for r in rows:
        conn.execute(
            text("""
                INSERT INTO insider_transactions
                    (symbol, cik, filer_name, filer_role, transaction_date,
                     transaction_type, shares, price_per_share, value_usd,
                     form_type, filed_at, accession_number)
                VALUES
                    (:symbol, :cik, :filer_name, :filer_role, :transaction_date,
                     :transaction_type, :shares, :price_per_share, :value_usd,
                     :form_type, :filed_at, :accession_number)
            """),
            r,
        )
    conn.commit()


def test_compute_insider_signal_net_buy(db_engine):
    """Buys > sells → positive net_buy_90d_usd, exec_buy_count > 0."""
    with db_engine.connect() as conn:
        _seed_transactions(conn, [
            {
                "symbol": "TEST", "cik": "0001", "filer_name": "Jane Smith",
                "filer_role": "officer", "transaction_date": "2026-02-01",
                "transaction_type": "P", "shares": 1000, "price_per_share": 50,
                "value_usd": 50_000, "form_type": "4", "filed_at": "2026-02-02",
                "accession_number": "0001-01",
            },
            {
                "symbol": "TEST", "cik": "0001", "filer_name": "Jane Smith",
                "filer_role": "officer", "transaction_date": "2026-02-05",
                "transaction_type": "S", "shares": 100, "price_per_share": 52,
                "value_usd": 5_200, "form_type": "4", "filed_at": "2026-02-06",
                "accession_number": "0001-02",
            },
        ])
        sig = compute_insider_signal("TEST", conn)

    assert sig["net_buy_90d_usd"] == pytest.approx(44_800.0)
    assert sig["exec_buy_count"] == 1
    assert sig["exec_sell_count"] == 1


# ---------------------------------------------------------------------------
# 3. compute_insider_signal — exec sells counted
# ---------------------------------------------------------------------------

def test_compute_insider_signal_exec_sell(db_engine):
    """Multiple officer sells → exec_sell_count > 0."""
    with db_engine.connect() as conn:
        rows = [
            {
                "symbol": "SELL", "cik": "0002", "filer_name": f"Exec{i}",
                "filer_role": "officer", "transaction_date": "2026-02-10",
                "transaction_type": "S", "shares": 200, "price_per_share": 40,
                "value_usd": 8_000, "form_type": "4", "filed_at": "2026-02-11",
                "accession_number": f"0002-0{i}",
            }
            for i in range(1, 4)
        ]
        _seed_transactions(conn, rows)
        sig = compute_insider_signal("SELL", conn)

    assert sig["exec_sell_count"] == 3
    assert sig["exec_buy_count"] == 0
    assert sig["net_buy_90d_usd"] < 0


# ---------------------------------------------------------------------------
# 4. fetch_insider_signals — missing → None
# ---------------------------------------------------------------------------

def test_fetch_insider_signals_missing(db_engine, monkeypatch):
    """No data in DB → fetch_insider_signals returns None."""
    monkeypatch.setattr("app.engines.insider_engine.get_engine", lambda: db_engine)
    result = fetch_insider_signals("AAPL")
    assert result is None


# ---------------------------------------------------------------------------
# 5. run_insider_refresh — symbol with no CIK → graceful skip
# ---------------------------------------------------------------------------

def test_run_insider_refresh_no_cik(db_engine, monkeypatch):
    """Symbol with no CIK is skipped; result ok=True, no crash."""
    monkeypatch.setattr("app.engines.insider_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.insider_engine._get_cik", lambda sym: None)

    result = run_insider_refresh(["UNKNOWN"], region="us")
    assert result["ok"] is True
    # symbol with no CIK is skipped (count stays 0 since no CIK)
    assert result.get("errors", 0) == 0


# ---------------------------------------------------------------------------
# 6. run_insider_refresh — INSIDER_ENGINE_ENABLED=False → skipped
# ---------------------------------------------------------------------------

def test_insider_disabled_skips(db_engine, monkeypatch):
    """INSIDER_ENGINE_ENABLED=False returns skipped=True without SEC calls."""
    monkeypatch.setattr("app.engines.insider_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.insider_engine.INSIDER_ENGINE_ENABLED", False)

    result = run_insider_refresh(["AAPL"])
    assert result["ok"] is True
    assert result.get("skipped") is True


# ---------------------------------------------------------------------------
# 7. run_insider_refresh — with mocked Form 4 data, signals persisted
# ---------------------------------------------------------------------------

def test_run_insider_refresh_basic(db_engine, monkeypatch):
    """run_insider_refresh with mocked SEC calls persists signals for symbol."""
    monkeypatch.setattr("app.engines.insider_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.insider_engine._get_cik", lambda sym: "0001234567")

    # Mock fetch_form4_filings to return two buy transactions
    def _mock_form4(symbol, cik, lookback_days=180):
        return [
            {
                "symbol": symbol, "cik": cik, "filer_name": "CEO Person",
                "filer_role": "officer", "transaction_date": "2026-02-20",
                "transaction_type": "P", "shares": 500, "price_per_share": 100,
                "value_usd": 50_000, "form_type": "4", "filed_at": "2026-02-21",
                "accession_number": "9999-01",
            },
            {
                "symbol": symbol, "cik": cik, "filer_name": "CFO Person",
                "filer_role": "officer", "transaction_date": "2026-02-22",
                "transaction_type": "P", "shares": 250, "price_per_share": 102,
                "value_usd": 25_500, "form_type": "4", "filed_at": "2026-02-23",
                "accession_number": "9999-02",
            },
        ]

    monkeypatch.setattr("app.engines.insider_engine.fetch_form4_filings", _mock_form4)

    result = run_insider_refresh(["AAPL"], region="us")
    assert result["ok"] is True
    assert result["count"] == 1
    assert result["errors"] == 0

    # Verify signals persisted
    sig = fetch_insider_signals("AAPL")
    assert sig is not None
    assert sig["exec_buy_count"] == 2
    assert sig["net_buy_90d_usd"] == pytest.approx(75_500.0)
    assert sig["exec_sell_count"] == 0
