# tests/test_eval_cohort_portfolios.py
"""Tests for eval cohort portfolio seeding and ensure_ready."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── seed_eval_portfolios tests ──


def test_seed_eval_portfolios_creates_positions(db_engine, monkeypatch):
    """Seeding creates positions for all 9 eval users."""
    monkeypatch.setattr("app.engines.eval_cohort_provision.get_engine", lambda: db_engine)

    from app.engines.eval_cohort_provision import seed_eval_portfolios
    result = seed_eval_portfolios(region="us")

    assert result["ok"] is True
    assert result["users_seeded"] == 9
    assert result["positions_total"] == 90  # 9 users × 10 positions

    # Verify rows in DB
    with db_engine.connect() as conn:
        count = conn.execute(text("SELECT count(*) FROM portfolio_positions")).fetchone()[0]
    assert count == 90


def test_seed_eval_portfolios_idempotent(db_engine, monkeypatch):
    """Running seed twice doesn't duplicate positions."""
    monkeypatch.setattr("app.engines.eval_cohort_provision.get_engine", lambda: db_engine)

    from app.engines.eval_cohort_provision import seed_eval_portfolios
    seed_eval_portfolios(region="us")
    seed_eval_portfolios(region="us")  # second run

    with db_engine.connect() as conn:
        count = conn.execute(text("SELECT count(*) FROM portfolio_positions")).fetchone()[0]
    assert count == 90  # no duplicates


def test_seed_eval_portfolios_isolated_accounts(db_engine, monkeypatch):
    """Each eval user's positions are in a separate account_id."""
    monkeypatch.setattr("app.engines.eval_cohort_provision.get_engine", lambda: db_engine)

    from app.engines.eval_cohort_provision import seed_eval_portfolios
    seed_eval_portfolios(region="us")

    with db_engine.connect() as conn:
        accounts = conn.execute(text(
            "SELECT DISTINCT account_id FROM portfolio_positions"
        )).fetchall()
    account_ids = {r[0] for r in accounts}
    assert len(account_ids) == 9  # one per eval user
    # All account_ids should start with "eval_"
    assert all(aid.startswith("eval_") for aid in account_ids)


def test_seed_eval_portfolios_correct_source(db_engine, monkeypatch):
    """All seeded positions have source='eval_seed'."""
    monkeypatch.setattr("app.engines.eval_cohort_provision.get_engine", lambda: db_engine)

    from app.engines.eval_cohort_provision import seed_eval_portfolios
    seed_eval_portfolios(region="us")

    with db_engine.connect() as conn:
        sources = conn.execute(text(
            "SELECT DISTINCT source FROM portfolio_positions"
        )).fetchall()
    assert len(sources) == 1
    assert sources[0][0] == "eval_seed"


# ── ensure_eval_cohort_ready tests ──


def test_ensure_eval_cohort_ready(db_engine, monkeypatch):
    """ensure_eval_cohort_ready provisions users AND seeds portfolios."""
    monkeypatch.setattr("app.engines.eval_cohort_provision.get_engine", lambda: db_engine)

    from app.engines.eval_cohort_provision import ensure_eval_cohort_ready
    result = ensure_eval_cohort_ready(region="us")

    assert result["ok"] is True
    assert result["provision"]["ok"] is True
    assert result["provision"]["upserted_count"] == 9
    assert result["seed"]["ok"] is True
    assert result["seed"]["positions_total"] == 90

    # Verify both tables have data
    with db_engine.connect() as conn:
        policies = conn.execute(text("SELECT count(*) FROM user_investment_policy")).fetchone()[0]
        positions = conn.execute(text("SELECT count(*) FROM portfolio_positions")).fetchone()[0]
    assert policies == 9
    assert positions == 90


def test_ensure_eval_cohort_ready_idempotent(db_engine, monkeypatch):
    """Calling ensure_ready twice is safe."""
    monkeypatch.setattr("app.engines.eval_cohort_provision.get_engine", lambda: db_engine)

    from app.engines.eval_cohort_provision import ensure_eval_cohort_ready
    ensure_eval_cohort_ready(region="us")
    result = ensure_eval_cohort_ready(region="us")

    assert result["ok"] is True
    with db_engine.connect() as conn:
        policies = conn.execute(text("SELECT count(*) FROM user_investment_policy")).fetchone()[0]
        positions = conn.execute(text("SELECT count(*) FROM portfolio_positions")).fetchone()[0]
    assert policies == 9
    assert positions == 90
