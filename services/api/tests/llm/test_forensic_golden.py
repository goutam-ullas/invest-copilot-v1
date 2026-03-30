"""Forensic signals: Beneish M-score and Piotroski F-score against golden data.

Tests the pure numeric computation engines (no LLM needed) against known
fraud/clean companies. The golden data encodes expected flags.

Usage:
    PYTHONPATH=. pytest tests/llm/test_forensic_golden.py -v
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forensic_signals import (
    compute_beneish,
    compute_piotroski,
    compute_accruals,
    fetch_forensic_signals,
)

GOLDEN_PATH = Path(__file__).parent.parent / "golden" / "fraud_companies.json"


def _load_golden():
    with open(GOLDEN_PATH) as f:
        return json.load(f)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: eng)
    return eng


# ---------- Beneish M-score threshold tests ----------

def test_beneish_flags_manipulator():
    """M > -1.78 should flag as potential manipulator."""
    # Simulate Enron-like financials: inflated receivables, rapid asset growth
    facts = {
        "revenue_t": 100_000, "revenue_t1": 60_000,
        "receivables_t": 25_000, "receivables_t1": 10_000,
        "cogs_t": 70_000, "cogs_t1": 40_000,
        "ca_t": 50_000, "ca_t1": 30_000,
        "ppe_t": 80_000, "ppe_t1": 50_000,
        "assets_t": 200_000, "assets_t1": 120_000,
        "dep_t": 5_000, "dep_t1": 4_000,
        "sga_t": 15_000, "sga_t1": 12_000,
        "ltd_t": 80_000, "ltd_t1": 40_000,
        "cl_t": 30_000, "cl_t1": 20_000,
        "ni_t": 10_000, "cfo_t": 3_000,
    }
    result = compute_beneish(facts)
    assert result is not None
    # With inflated receivables and rapid asset growth, M should be high (flagged)
    assert result["beneish_flag"] is True, f"M={result['beneish_m']} should flag fraud-like financials"


def test_beneish_clean_company():
    """A clean company with stable ratios should not be flagged."""
    facts = {
        "revenue_t": 100_000, "revenue_t1": 95_000,
        "receivables_t": 15_000, "receivables_t1": 14_500,
        "cogs_t": 60_000, "cogs_t1": 57_000,
        "ca_t": 45_000, "ca_t1": 43_000,
        "ppe_t": 50_000, "ppe_t1": 48_000,
        "assets_t": 150_000, "assets_t1": 145_000,
        "dep_t": 8_000, "dep_t1": 7_500,
        "sga_t": 18_000, "sga_t1": 17_500,
        "ltd_t": 30_000, "ltd_t1": 31_000,
        "cl_t": 25_000, "cl_t1": 24_000,
        "ni_t": 12_000, "cfo_t": 15_000,
    }
    result = compute_beneish(facts)
    assert result is not None
    assert result["beneish_flag"] is False, f"M={result['beneish_m']} clean company should not be flagged"


def test_beneish_missing_data_returns_none():
    """Missing required fields should return None, not crash."""
    result = compute_beneish({"revenue_t": 100})
    assert result is None


# ---------- Piotroski F-score tests ----------

def test_piotroski_healthy_company():
    """A healthy company should score >= 7."""
    facts = {
        "ni_t": 20_000, "ni_t1": 15_000,
        "cfo_t": 25_000,
        "assets_t": 200_000, "assets_t1": 190_000,
        "ltd_t": 30_000, "ltd_t1": 35_000,
        "ca_t": 60_000, "ca_t1": 55_000,
        "cl_t": 30_000, "cl_t1": 30_000,
        "shares_t": 10_000, "shares_t1": 10_000,
        "revenue_t": 100_000, "revenue_t1": 90_000,
        "gross_profit_t": 45_000, "gross_profit_t1": 38_000,
    }
    result = compute_piotroski(facts)
    assert result is not None
    assert result["piotroski_f"] >= 7, f"Healthy company should score >= 7, got {result['piotroski_f']}"


def test_piotroski_weak_company():
    """A weak company should score <= 3."""
    facts = {
        "ni_t": -5_000, "ni_t1": 2_000,  # Turned unprofitable
        "cfo_t": -3_000,  # Negative cash flow
        "assets_t": 200_000, "assets_t1": 180_000,
        "ltd_t": 80_000, "ltd_t1": 60_000,  # Leverage increasing
        "ca_t": 30_000, "ca_t1": 35_000,
        "cl_t": 40_000, "cl_t1": 35_000,  # Current ratio worsening
        "shares_t": 15_000, "shares_t1": 10_000,  # Diluted
        "revenue_t": 80_000, "revenue_t1": 90_000,  # Revenue declining
        "gross_profit_t": 20_000, "gross_profit_t1": 25_000,
    }
    result = compute_piotroski(facts)
    assert result is not None
    assert result["piotroski_f"] <= 3, f"Weak company should score <= 3, got {result['piotroski_f']}"


def test_piotroski_insufficient_data():
    """Returns None when fewer than 6 signals are computable."""
    result = compute_piotroski({"ni_t": 100})
    assert result is None


# ---------- Accruals tests ----------

def test_accruals_positive_is_bad():
    """High positive accruals ratio signals low earnings quality."""
    facts = {
        "ni_t": 20_000,
        "cfo_t": 5_000,  # Big gap between NI and CFO
        "assets_t": 200_000, "assets_t1": 190_000,
    }
    result = compute_accruals(facts)
    assert result is not None
    # Accruals = (NI - CFO) / avg_assets → positive = bad
    assert result["accruals_ratio"] > 0


def test_accruals_negative_is_good():
    """Negative accruals ratio (CFO > NI) signals quality."""
    facts = {
        "ni_t": 10_000,
        "cfo_t": 20_000,  # Cash flow well above earnings
        "assets_t": 200_000, "assets_t1": 190_000,
    }
    result = compute_accruals(facts)
    assert result is not None
    assert result["accruals_ratio"] < 0


# ---------- DB round-trip test ----------

def test_fetch_forensic_signals_missing(db_engine):
    """fetch_forensic_signals returns None for unknown symbols."""
    assert fetch_forensic_signals("ZZZZ") is None


def test_fetch_forensic_signals_seeded(db_engine):
    """fetch_forensic_signals returns data for seeded symbols."""
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO forensic_signals (symbol, region, run_ts, beneish_m, beneish_flag, piotroski_f, accruals_ratio)
            VALUES ('ENRN', 'us', datetime('now'), -0.5, 1, 3, 0.12)
        """))
        conn.commit()

    result = fetch_forensic_signals("ENRN")
    assert result is not None
    assert result["beneish_m"] == -0.5
    assert result["piotroski_f"] == 3


# ---------- Golden dataset validation ----------

def test_golden_dataset_integrity():
    """Validate that the golden fraud companies dataset is well-formed."""
    cases = _load_golden()
    assert len(cases) >= 10

    fraud_cases = [c for c in cases if c["expected_beneish_flag"]]
    clean_cases = [c for c in cases if not c["expected_beneish_flag"]]

    assert len(fraud_cases) >= 8, "Should have at least 8 fraud cases"
    assert len(clean_cases) >= 1, "Should have at least 1 clean control case"

    for case in cases:
        assert "symbol" in case
        assert "name" in case
        assert "expected_beneish_flag" in case
        if case["expected_beneish_flag"]:
            assert case["fraud_year"] is not None
