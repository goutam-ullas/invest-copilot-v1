# tests/test_supply_chain_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.supply_chain_engine import (
    run_supply_chain_refresh,
    extract_supply_chain,
    get_latest_supply_chain,
    get_concentration_summary,
    _normalize_response,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# run_supply_chain_refresh
# ---------------------------------------------------------------------------

def test_run_supply_chain_refresh_disabled(db_engine, monkeypatch):
    """SUPPLY_CHAIN_ENABLED=False → skipped."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.supply_chain_engine.SUPPLY_CHAIN_ENABLED", False)
    result = run_supply_chain_refresh(symbols=["AAPL"])
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_extract_supply_chain_disabled(db_engine, monkeypatch):
    """SUPPLY_CHAIN_ENABLED=False → flag_off reason."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.supply_chain_engine.SUPPLY_CHAIN_ENABLED", False)
    result = extract_supply_chain("AAPL")
    assert result["ok"] is False
    assert result["reason"] == "flag_off"


def test_extract_supply_chain_no_filing(db_engine, monkeypatch):
    """No filing text → no_filing_text reason."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.supply_chain_engine.SUPPLY_CHAIN_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.supply_chain_engine._get_filing_text",
        lambda conn, sym: (None, None, None),
    )
    result = extract_supply_chain("AAPL")
    assert result["ok"] is False
    assert result["reason"] == "no_filing_text"


# ---------------------------------------------------------------------------
# _normalize_response
# ---------------------------------------------------------------------------

def test_normalize_response_dict():
    result = _normalize_response({"counterparties": [{"counterparty_name": "Apple"}]})
    assert len(result) == 1
    assert result[0]["counterparty_name"] == "Apple"


def test_normalize_response_string():
    import json
    result = _normalize_response(json.dumps({"counterparties": [{"counterparty_name": "Google"}]}))
    assert len(result) == 1


def test_normalize_response_empty():
    assert _normalize_response("not json") == []
    assert _normalize_response(None) == []


# ---------------------------------------------------------------------------
# get_latest_supply_chain + get_concentration_summary
# ---------------------------------------------------------------------------

def test_get_latest_supply_chain_missing(db_engine, monkeypatch):
    """No edges → None."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    assert get_latest_supply_chain("AAPL") is None


def test_get_latest_supply_chain_found(db_engine, monkeypatch):
    """Seeded edges → returns list."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('AAPL', '2026-01-01', 'Foxconn', 'supplier', 35.0, 0.9),
              ('AAPL', '2026-01-01', 'US Government', 'customer', 15.0, 0.8),
              ('AAPL', '2026-01-01', 'Samsung', 'supplier', 20.0, 0.85)
        """))
        conn.commit()

    result = get_latest_supply_chain("AAPL")
    assert result is not None
    assert len(result) == 3
    # Sorted by concentration_pct DESC
    assert result[0]["counterparty_name"] == "Foxconn"


def test_get_concentration_summary(db_engine, monkeypatch):
    """Concentration summary aggregates correctly."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('MSFT', '2026-01-01', 'Amazon Web Services', 'customer', 30.0, 0.9),
              ('MSFT', '2026-01-01', 'Dell', 'customer', 15.0, 0.8),
              ('MSFT', '2026-01-01', 'HP Inc', 'customer', 10.0, 0.7),
              ('MSFT', '2026-01-01', 'TSMC', 'supplier', 60.0, 0.95),
              ('MSFT', '2026-01-01', 'Samsung', 'supplier', 20.0, 0.8)
        """))
        conn.commit()

    summary = get_concentration_summary("MSFT")
    assert summary is not None
    assert summary["top3_customer_pct"] == pytest.approx(55.0)
    assert summary["concentration_risk"] == "HIGH"
    assert summary["customer_count"] == 3
    assert summary["supplier_count"] == 2
    assert summary["single_source_count"] == 1  # TSMC at 60%


def test_get_concentration_summary_low_risk(db_engine, monkeypatch):
    """Low concentration → LOW risk."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('JNJ', '2026-01-01', 'CVS', 'customer', 8.0, 0.85),
              ('JNJ', '2026-01-01', 'Walgreens', 'customer', 6.0, 0.8),
              ('JNJ', '2026-01-01', 'McKesson', 'customer', 5.0, 0.75)
        """))
        conn.commit()

    summary = get_concentration_summary("JNJ")
    assert summary is not None
    assert summary["top3_customer_pct"] == pytest.approx(19.0)
    assert summary["concentration_risk"] == "LOW"


# ---------------------------------------------------------------------------
# _normalize_response — must unwrap the JSON-schema envelope _call_claude can
# echo ({"type":"object","properties":{"counterparties":[...]}}). Before this,
# every extraction silently parsed to 0 counterparties (table stayed empty).
# ---------------------------------------------------------------------------

def test_normalize_response_top_level():
    raw = {"counterparties": [{"counterparty_name": "TSMC", "relation_type": "supplier", "confidence": 0.9}]}
    out = _normalize_response(raw)
    assert len(out) == 1 and out[0]["counterparty_name"] == "TSMC"


def test_normalize_response_schema_envelope():
    raw = {"type": "object", "properties": {"counterparties": [
        {"counterparty_name": "Coca-Cola FEMSA", "relation_type": "customer", "confidence": 0.95}]}}
    out = _normalize_response(raw)
    assert len(out) == 1 and out[0]["counterparty_name"] == "Coca-Cola FEMSA"


def test_normalize_response_json_string():
    out = _normalize_response('{"counterparties": [{"counterparty_name": "Foxconn", "relation_type": "supplier", "confidence": 0.8}]}')
    assert len(out) == 1 and out[0]["counterparty_name"] == "Foxconn"


def test_normalize_response_garbage():
    assert _normalize_response("not json") == []
    assert _normalize_response({"foo": "bar"}) == []
    assert _normalize_response(None) == []
