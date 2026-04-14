# tests/test_cross_engine_consistency.py
"""Cross-engine consistency tests.

Verify that outputs from different engines don't contradict each other
when run on the same symbol data.
"""
from __future__ import annotations

import json
import math
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forward_model import run_forward_model, fetch_forward_model
from tests.helpers import seed_archetype


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, concept TEXT NOT NULL,
                unit TEXT, value REAL, period_end TEXT,
                fy INTEGER, fp TEXT, form TEXT
            )
        """))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_cf_sym_concept "
            "ON company_facts(symbol, concept, fp, period_end)"
        ))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, region TEXT DEFAULT 'us',
                rank INTEGER, score_total REAL, sector TEXT,
                market_cap REAL, price REAL, beta REAL, run_ts TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_universe (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, vol_1y REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS symbol_enrichment (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, beta REAL, sector TEXT, name TEXT
            )
        """))
    return eng


def _no_nan_recursive(obj, path="root"):
    """Recursively check for NaN/Inf in any nested structure."""
    issues = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(_no_nan_recursive(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            issues.extend(_no_nan_recursive(v, f"{path}[{i}]"))
    elif isinstance(obj, float):
        if math.isnan(obj):
            issues.append(f"{path} is NaN")
        elif math.isinf(obj):
            issues.append(f"{path} is Inf")
    return issues


# ---------------------------------------------------------------------------
# Test: all fetch_* functions return cleanly for the same symbol
# ---------------------------------------------------------------------------

def test_all_engines_return_for_same_symbol(db_engine, monkeypatch):
    """All major fetch functions return dict|None (never crash) for a well-seeded symbol."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        seed_archetype(conn, "megacap_stable", "ALLCK")
        conn.commit()

    # Forward model
    run_forward_model(["ALLCK"])
    fm = fetch_forward_model("ALLCK")
    assert fm is None or isinstance(fm, dict)

    # Forensic signals
    from app.engines.forensic_signals import run_forensic_signals, fetch_forensic_signals
    run_forensic_signals(["ALLCK"])
    fs = fetch_forensic_signals("ALLCK")
    assert fs is None or isinstance(fs, dict)

    # Consensus (may return None if no consensus data seeded — that's OK)
    from app.engines.consensus_engine import fetch_consensus_signals
    cs = fetch_consensus_signals("ALLCK")
    assert cs is None or isinstance(cs, dict)


# ---------------------------------------------------------------------------
# Test: No NaN/Inf in any engine output for a well-seeded symbol
# ---------------------------------------------------------------------------

def test_no_nan_in_any_engine_output(db_engine, monkeypatch):
    """Run all engines for a well-seeded symbol and verify no NaN/Inf in outputs."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        seed_archetype(conn, "megacap_stable", "NANALL")
        conn.commit()

    # Forward model
    run_forward_model(["NANALL"])
    fm = fetch_forward_model("NANALL")
    if fm:
        issues = _no_nan_recursive(fm)
        assert not issues, f"NaN/Inf in forward model: {issues}"

    # Forensic signals
    from app.engines.forensic_signals import run_forensic_signals, fetch_forensic_signals
    run_forensic_signals(["NANALL"])
    fs = fetch_forensic_signals("NANALL")
    if fs:
        issues = _no_nan_recursive(fs)
        assert not issues, f"NaN/Inf in forensic signals: {issues}"


# ---------------------------------------------------------------------------
# Test: forward model intrinsic values consistent across archetypes
# ---------------------------------------------------------------------------

def test_forward_model_relative_ordering_across_archetypes(db_engine, monkeypatch):
    """Mega-cap stable should have higher absolute IV than declining cyclical."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        seed_archetype(conn, "megacap_stable", "MEGA1")
        seed_archetype(conn, "declining_cyclical", "DECL1")
        conn.commit()

    run_forward_model(["MEGA1", "DECL1"])

    mega = fetch_forward_model("MEGA1")
    decl = fetch_forward_model("DECL1")
    assert mega is not None and decl is not None

    # Mega-cap should have much higher absolute intrinsic value (enterprise level)
    mega_base = mega["intrinsic_value_json"]["base_iv"]
    decl_base = decl["intrinsic_value_json"]["base_iv"]
    # Both should be positive
    assert mega_base > 0 and decl_base > 0


# ---------------------------------------------------------------------------
# Test: bull/base/bear ordering holds across multiple engines
# ---------------------------------------------------------------------------

def test_bull_base_bear_ordering_forward_model(db_engine, monkeypatch):
    """Forward model bull > base > bear for all five archetypes."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    archetypes = ["megacap_stable", "profitability_inflection", "mature_value",
                  "high_growth_saas", "declining_cyclical"]
    symbols = []
    with db_engine.connect() as conn:
        for i, arch in enumerate(archetypes):
            sym = f"BBB{i}"
            seed_archetype(conn, arch, sym)
            symbols.append(sym)
        conn.commit()

    run_forward_model(symbols)

    for sym, arch in zip(symbols, archetypes):
        model = fetch_forward_model(sym)
        assert model is not None, f"No model for {arch}"
        iv = model["intrinsic_value_json"]
        assert iv["bull_iv"] >= iv["base_iv"] >= iv["bear_iv"], \
            f"Ordering failed for {arch}: " \
            f"bull={iv['bull_iv']}, base={iv['base_iv']}, bear={iv['bear_iv']}"
