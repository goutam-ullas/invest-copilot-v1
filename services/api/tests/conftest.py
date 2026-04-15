# tests/conftest.py
"""Shared test fixtures for the Dawo backend test suite.

Test Layer Taxonomy (markers):
  @pytest.mark.unit         — Pure function tests, no DB or network. <30s total.
  @pytest.mark.integration  — Tests with SQLite DB fixtures. <2min total.
  @pytest.mark.benchmark    — Financial formulas vs published academic values.
  @pytest.mark.eval         — Output quality / statistical checks (nightly).
  @pytest.mark.llm          — LLM-calling tests (expensive, needs --run-llm).
  @pytest.mark.predictive   — Forward-looking accuracy metrics (weekly).

CI runs: pytest -m "not llm and not predictive"
Nightly: pytest -m "eval"
Weekly:  pytest -m "llm" --run-llm
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Marker registration
# ---------------------------------------------------------------------------

def pytest_configure(config):
    config.addinivalue_line("markers", "unit: Pure function tests, no DB or network")
    config.addinivalue_line("markers", "integration: Tests with DB fixtures")
    config.addinivalue_line("markers", "benchmark: Computational accuracy against published values")
    config.addinivalue_line("markers", "eval: Output quality and statistical checks (nightly)")
    config.addinivalue_line("markers", "llm: LLM-calling tests (expensive, needs API key)")
    config.addinivalue_line("markers", "predictive: Forward-looking accuracy metrics (weekly)")


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

# Note: LLM test gating (--run-llm flag, @pytest.mark.llm skipping, and
# anthropic_api_key fixture) is handled by tests/llm/conftest.py for
# the tests/llm/ subdirectory.


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    """Create a fresh SQLite DB with all migrations applied.

    Also patches app.db.get_engine and app.migrations.runner.get_engine
    so that has_table() / require_table() use the test DB.
    """
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Patch the central get_engine so has_table / require_table use the test DB
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: eng)
    return eng
