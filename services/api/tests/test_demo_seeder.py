from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.demo_seeder import TEMPLATES, seed_demo_portfolio


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_seed_disabled_by_default(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.demo_seeder.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.demo_seeder.DEMO_MODE_ENABLED", False)
    result = seed_demo_portfolio("demo-test-user")
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_seed_creates_positions(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.demo_seeder.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.demo_seeder.DEMO_MODE_ENABLED", True)
    result = seed_demo_portfolio("demo-test-user")
    assert result["ok"] is True
    assert result["positions"] == 9

    with db_engine.connect() as conn:
        rows = conn.execute(
            text("SELECT symbol, qty, avg_cost FROM portfolio_positions WHERE user_id = :uid"),
            {"uid": "demo-test-user"},
        ).fetchall()
    assert len(rows) == 9
    symbols = {r[0] for r in rows}
    # Default template is "tech_heavy" — assert symbols that actually
    # belong to that template (see TEMPLATES in app/engines/demo_seeder.py).
    assert "AAPL" in symbols
    assert "NVDA" in symbols
    assert "TSM" in symbols
    assert "UBER" in symbols                                   # 2026-09-13: the marketplace name beside the chip names


def test_seed_creates_insight(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.demo_seeder.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.demo_seeder.DEMO_MODE_ENABLED", True)
    seed_demo_portfolio("demo-test-user")

    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT headline, type, urgency FROM user_advisor_insights WHERE user_id = :uid"),
            {"uid": "demo-test-user"},
        ).fetchone()
    assert row is not None
    assert "Welcome" in row[0]
    assert row[1] == "portfolio_pulse"
    assert row[2] == "normal"


def test_seed_creates_recorded_views_for_demo_holdings(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.demo_seeder.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.demo_seeder.DEMO_MODE_ENABLED", True)
    seed_demo_portfolio("demo-test-user")

    with db_engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT symbol, stance_action, source_artifact
                FROM examined_conviction
                WHERE user_id = :uid
            """),
            {"uid": "demo-test-user"},
        ).fetchall()
    symbols = {r[0] for r in rows}
    assert symbols == {h["symbol"] for h in TEMPLATES["tech_heavy"]}
    assert {r[1] for r in rows} == {"hold"}
    assert {r[2] for r in rows} == {"demo_seed"}


def test_seed_unknown_template(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.demo_seeder.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.demo_seeder.DEMO_MODE_ENABLED", True)
    result = seed_demo_portfolio("demo-test-user", template="nonexistent")
    assert result["ok"] is False
    assert "unknown template" in result["error"]


def test_migration_adds_is_demo_column(db_engine):
    """Verify the is_demo column exists on app_users after migration."""
    with db_engine.connect() as conn:
        cols = conn.execute(text("PRAGMA table_info(app_users)")).fetchall()
    col_names = [c[1] for c in cols]
    assert "is_demo" in col_names


def test_demo_nvda_cost_basis_is_post_split():
    tech = {row["symbol"]: row for row in TEMPLATES["tech_heavy"]}
    assert tech["NVDA"]["avg_cost"] < 200
