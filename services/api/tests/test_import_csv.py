# tests/test_import_csv.py
"""
Tests for POST /portfolio/import-csv endpoint.
Uses SQLite temp DB + dependency overrides for auth.
"""
from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app
from app.core.user_scope import get_authenticated_user_id
from app.core.config import settings
from app.migrations.runner import run_migrations
import app.routes.portfolio as portfolio_routes

TEST_USER = "test_user_csv"
API_HEADERS = {"X-API-Key": settings.SERVICE_API_KEY}


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # screen_results not in migrations — created by screener dynamically
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                score_total REAL
            )
        """))
    return eng


@pytest.fixture
def client(db_engine, monkeypatch):
    """TestClient with SQLite DB, auth bypassed, enrich stubbed out."""
    monkeypatch.setattr(portfolio_routes, "get_engine", lambda: db_engine)
    monkeypatch.setattr(portfolio_routes, "_run_enrich", lambda uid, acct: None)
    # Ensure has_table() / require_table() in migrations.runner also use the test DB
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)

    app.dependency_overrides[get_authenticated_user_id] = lambda: TEST_USER
    yield TestClient(app)
    app.dependency_overrides.pop(get_authenticated_user_id, None)


def _seed_screen_results(db_engine, symbols):
    with db_engine.begin() as conn:
        for sym in symbols:
            conn.execute(text("""
                INSERT OR IGNORE INTO screen_results (symbol, region, score_total)
                VALUES (:sym, 'us', 50.0)
            """), {"sym": sym})


# ---------------------------------------------------------------------------
# CSV file upload tests
# ---------------------------------------------------------------------------

def test_csv_happy_path_file_upload(client, db_engine):
    """Valid CSV with known symbols → all imported."""
    _seed_screen_results(db_engine, ["AAPL", "MSFT"])
    csv_bytes = b"symbol,quantity,avg_cost_usd\nAAPL,10,150.00\nMSFT,5,280.00\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("positions.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["imported"] == 2
    assert body["skipped"] == []
    assert body["errors"] == []

    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT symbol, qty, avg_cost FROM portfolio_positions WHERE user_id = :uid"
        ), {"uid": TEST_USER}).mappings().all()
    syms = {r["symbol"] for r in rows}
    assert "AAPL" in syms
    assert "MSFT" in syms


def test_csv_qty_column_alias(client, db_engine):
    """'qty' column header is accepted as alias for 'quantity'."""
    csv_bytes = b"symbol,qty\nAAPL,10\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    assert res.status_code == 200
    assert res.json()["imported"] == 1


def test_csv_zero_qty_skipped(client, db_engine):
    """Rows with qty=0 are skipped; valid rows still import."""
    csv_bytes = b"symbol,quantity\nAAPL,0\nMSFT,5\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    body = res.json()
    assert body["imported"] == 1
    assert len(body["skipped"]) == 1
    assert "AAPL" in body["skipped"][0]


def test_csv_malformed_row_continues(client, db_engine):
    """Non-numeric quantity is reported in skipped; valid rows still import."""
    csv_bytes = b"symbol,quantity\nAAPL,bad\nMSFT,5\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    body = res.json()
    assert body["imported"] == 1
    assert len(body["skipped"]) == 1
    assert "AAPL" in body["skipped"][0]


def test_csv_unknown_symbol_warns_but_imports(client, db_engine):
    """Symbol not in screen_results issues a warning but still imports."""
    _seed_screen_results(db_engine, ["AAPL"])  # ZZZZ intentionally absent
    csv_bytes = b"symbol,quantity\nAAPL,5\nZZZZ,3\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    body = res.json()
    assert body["imported"] == 2
    assert any("ZZZZ" in w for w in body["warnings"])
    assert body["errors"] == []


def test_csv_duplicate_symbol_upserts(client, db_engine):
    """Importing same symbol twice merges (upsert), not duplicate row."""
    csv_bytes = b"symbol,quantity,avg_cost_usd\nAAPL,10,150\n"
    client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    csv_bytes2 = b"symbol,quantity,avg_cost_usd\nAAPL,20,155\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes2), "text/csv")},
        headers=API_HEADERS,
    )
    assert res.json()["imported"] == 1

    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT symbol, qty FROM portfolio_positions WHERE user_id = :uid AND symbol='AAPL'"
        ), {"uid": TEST_USER}).mappings().all()
    assert len(rows) == 1
    assert float(rows[0]["qty"]) == 20.0


def test_csv_missing_columns_returns_422(client, db_engine):
    """CSV with only 1 column (no quantity possible) returns 422."""
    # Note: 2-column CSVs with unrecognized headers fall back to positional
    # parsing (symbol, quantity), so they succeed. Only single-column CSVs
    # are truly unparseable.
    csv_bytes = b"foo\nAAPL\n"
    res = client.post(
        "/portfolio/import-csv",
        files={"file": ("pos.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=API_HEADERS,
    )
    assert res.status_code == 422


# ---------------------------------------------------------------------------
# JSON body tests
# ---------------------------------------------------------------------------

def test_json_happy_path(client, db_engine):
    """JSON body array → all positions imported."""
    payload = [
        {"symbol": "AAPL", "quantity": 10, "avg_cost_usd": 150.0},
        {"symbol": "MSFT", "quantity": 5, "avg_cost_usd": 280.0},
    ]
    res = client.post(
        "/portfolio/import-csv",
        content=json.dumps(payload),
        headers={**API_HEADERS, "Content-Type": "application/json"},
    )
    body = res.json()
    assert body["ok"] is True
    assert body["imported"] == 2


def test_json_qty_alias(client, db_engine):
    """JSON body accepts 'qty' as alias for 'quantity'."""
    payload = [{"symbol": "AAPL", "qty": 7}]
    res = client.post(
        "/portfolio/import-csv",
        content=json.dumps(payload),
        headers={**API_HEADERS, "Content-Type": "application/json"},
    )
    assert res.json()["imported"] == 1


def test_json_not_array_returns_422(client, db_engine):
    """JSON object (not array) returns 422."""
    res = client.post(
        "/portfolio/import-csv",
        content=json.dumps({"symbol": "AAPL", "quantity": 10}),
        headers={**API_HEADERS, "Content-Type": "application/json"},
    )
    assert res.status_code == 422


def test_json_empty_array_returns_zero(client, db_engine):
    """Empty JSON array → imported=0, no errors."""
    res = client.post(
        "/portfolio/import-csv",
        content=json.dumps([]),
        headers={**API_HEADERS, "Content-Type": "application/json"},
    )
    body = res.json()
    assert body["ok"] is True
    assert body["imported"] == 0


def test_unsupported_content_type_returns_415(client, db_engine):
    """Unrecognised Content-Type → 415."""
    res = client.post(
        "/portfolio/import-csv",
        content=b"some data",
        headers={**API_HEADERS, "Content-Type": "text/plain"},
    )
    assert res.status_code == 415
