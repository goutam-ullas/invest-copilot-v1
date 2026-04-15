"""LLM eval: Calibration context impact on analyst reasoning.

Tests that calibration context is properly formatted when data exists,
returns None when absent, and that the LLM references accuracy data
when provided in its prompt.

Usage:
    PYTHONPATH=. pytest tests/llm/test_calibration_context.py -v --run-llm
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    """Create a temp SQLite DB with all migrations applied."""
    db_path = tmp_path / "test_calibration.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: eng)
    return eng


# ---------------------------------------------------------------------------
# Deterministic tests (no LLM needed, no @pytest.mark.llm)
# ---------------------------------------------------------------------------

def test_calibration_context_format(db_engine):
    """Seeded methodology_accuracy rows produce well-formatted context."""
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO methodology_accuracy
                (sector, methodology, time_horizon_days, hit_rate, mape, sample_size, updated_at)
            VALUES
                ('Technology', 'consensus_dcf', 63, 0.72, 0.12, 34, CURRENT_TIMESTAMP),
                ('Technology', 'ev_revenue_regression', 63, 0.68, 0.09, 28, CURRENT_TIMESTAMP),
                ('Technology', 'consensus_dcf', 126, 0.65, 0.15, 20, CURRENT_TIMESTAMP)
        """))
        conn.commit()

    from app.engines.analyst_calibration import fetch_calibration_context

    ctx = fetch_calibration_context("Technology")
    assert ctx is not None, "Should return context when data exists"
    assert "Technology" in ctx, "Should mention the sector name"
    assert "consensus_dcf" in ctx, "Should mention methodology name"
    assert "%" in ctx, "Should contain hit rate percentage"
    assert "N=" in ctx, "Should contain sample size"
    assert "3m" in ctx, "Should contain horizon label"


def test_calibration_context_empty_sector_returns_none():
    """fetch_calibration_context(None) should return None."""
    from app.engines.analyst_calibration import fetch_calibration_context

    result = fetch_calibration_context(None)
    assert result is None


def test_calibration_context_unknown_sector(db_engine):
    """Sector with no data should return None."""
    from app.engines.analyst_calibration import fetch_calibration_context

    result = fetch_calibration_context("Nonexistent Sector")
    assert result is None


# ---------------------------------------------------------------------------
# LLM test (requires --run-llm)
# ---------------------------------------------------------------------------

@pytest.mark.llm
def test_llm_references_calibration_when_provided(anthropic_api_key):
    """When calibration context is in the prompt, the LLM should reference it."""
    import anthropic

    calibration_text = (
        "Methodology accuracy for Technology sector:\n"
        "  3m horizon:\n"
        "    consensus_dcf: 72% hit rate, 12.0% MAPE (N=34)\n"
        "    ev_revenue_regression: 68% hit rate, 9.0% MAPE (N=28)\n"
        "  6m horizon:\n"
        "    consensus_dcf: 65% hit rate, 15.0% MAPE (N=20)"
    )

    client = anthropic.Anthropic(api_key=anthropic_api_key)
    msg = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=400,
        system=(
            "You are a senior equity analyst. You have access to historical accuracy "
            "data for your valuation methodologies. Use this data to calibrate your "
            "confidence.\n\n"
            f"## Calibration Data\n{calibration_text}"
        ),
        messages=[{
            "role": "user",
            "content": (
                "Briefly assess AAPL at 30x PE with 8% revenue growth. "
                "Mention how your methodology track record affects your confidence."
            ),
        }],
    )

    response = msg.content[0].text.lower()

    # LLM should reference the calibration data in its response
    calibration_keywords = [
        "accuracy", "historical", "track record", "hit rate",
        "consensus_dcf", "72%", "68%", "calibrat", "mape", "confidence",
    ]
    found = [kw for kw in calibration_keywords if kw in response]
    assert len(found) >= 2, \
        f"LLM should reference calibration data. Found: {found}. Response: {response[:300]}"
