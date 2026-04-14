# tests/test_output_sanity.py
"""Output sanity tests: verify engine outputs make financial sense.

These tests seed realistic company archetypes and check that all engine outputs
fall within plausible financial bounds.  They catch the class of bugs where
code runs successfully but produces garbage numbers (e.g. $9 valuation for a
$70 stock, negative implied prices, conviction > 100, NaN in outputs).
"""
from __future__ import annotations

import json
import math
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forward_model import (
    build_forward_model,
    run_forward_model,
    fetch_forward_model,
    _project_scenario,
    _extract_historical,
)
from app.engines.forensic_signals import run_forensic_signals, fetch_forensic_signals
from tests.helpers import ARCHETYPES, seed_archetype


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
                symbol TEXT NOT NULL,
                concept TEXT NOT NULL,
                unit TEXT,
                value REAL,
                period_end TEXT,
                fy INTEGER,
                fp TEXT,
                form TEXT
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


def _no_nan_in_dict(d, path=""):
    """Recursively check that no numeric value is NaN or Inf."""
    issues = []
    if isinstance(d, dict):
        for k, v in d.items():
            issues.extend(_no_nan_in_dict(v, f"{path}.{k}"))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            issues.extend(_no_nan_in_dict(v, f"{path}[{i}]"))
    elif isinstance(d, float):
        if math.isnan(d):
            issues.append(f"{path} is NaN")
        elif math.isinf(d):
            issues.append(f"{path} is Inf")
    return issues


# ===========================================================================
# FORWARD MODEL SANITY — one test per archetype
# ===========================================================================

@pytest.mark.parametrize("archetype", list(ARCHETYPES.keys()))
def test_forward_model_sanity(db_engine, monkeypatch, archetype):
    """Forward model output is financially reasonable for each archetype."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    cfg = ARCHETYPES[archetype]
    symbol = f"SAN_{archetype[:4].upper()}"

    with db_engine.connect() as conn:
        seed_archetype(conn, archetype, symbol)
        conn.commit()

    result = run_forward_model([symbol])
    assert result["ok"] is True, f"run_forward_model failed for {archetype}: {result}"
    assert result["count"] == 1, f"Expected 1 model, got {result['count']} for {archetype}"

    model = fetch_forward_model(symbol)
    assert model is not None, f"fetch_forward_model returned None for {archetype}"

    # --- WACC bounds ---
    assert 0.07 <= model["wacc"] <= 0.15, \
        f"WACC {model['wacc']:.4f} out of [0.07, 0.15] for {archetype}"

    # --- Scenario JSON ---
    scenarios = model["scenario_json"]
    assert isinstance(scenarios, dict)
    for sc_name in ("bull", "base", "bear"):
        sc = scenarios[sc_name]
        assert isinstance(sc, dict), f"{sc_name} scenario missing for {archetype}"
        # Implied price must be positive
        ip = sc.get("implied_price")
        assert ip is not None and ip > 0, \
            f"{sc_name} implied_price={ip} for {archetype}"
        # Margins within plausible range
        m1 = sc.get("ebitda_margin_y1", 0)
        m5 = sc.get("ebitda_margin_y5", 0)
        assert -0.30 <= m1 <= 0.60, f"{sc_name} margin_y1={m1} out of range for {archetype}"
        assert -0.30 <= m5 <= 0.60, f"{sc_name} margin_y5={m5} out of range for {archetype}"

    # --- Bull > Base > Bear ordering ---
    bull_p = scenarios["bull"]["implied_price"]
    base_p = scenarios["base"]["implied_price"]
    bear_p = scenarios["bear"]["implied_price"]
    assert bull_p >= base_p >= bear_p, \
        f"Ordering violated: bull={bull_p}, base={base_p}, bear={bear_p} for {archetype}"

    # --- Base price within 0.1x–10x of market price ---
    mkt_price = cfg["price"]
    assert base_p > mkt_price * 0.1, \
        f"Base IV ${base_p:.2f} implausibly low vs ${mkt_price} for {archetype}"
    assert base_p < mkt_price * 10, \
        f"Base IV ${base_p:.2f} implausibly high vs ${mkt_price} for {archetype}"

    # --- Intrinsic value JSON ---
    iv = model["intrinsic_value_json"]
    assert iv["base_iv"] is not None and iv["base_iv"] > 0
    assert iv["bull_iv"] is not None and iv["bull_iv"] > 0
    assert iv["bear_iv"] is not None and iv["bear_iv"] > 0
    assert iv["bull_iv"] >= iv["base_iv"] >= iv["bear_iv"]

    # --- No NaN/Inf anywhere ---
    issues = _no_nan_in_dict(model)
    assert not issues, f"NaN/Inf found in model for {archetype}: {issues}"


# ===========================================================================
# FORENSIC SIGNALS SANITY
# ===========================================================================

def _seed_forensic_facts(conn, symbol: str, healthy: bool = True):
    """Seed 2 years of balance-sheet data for forensic signal computation."""
    for i in range(2):
        yr = 2022 + i
        pe = f"{yr}-12-31"
        rev = 10e9 * (1.05 ** i)
        # Revenue, receivables, COGS, total assets, current assets/liabs
        facts = [
            ("Revenues", "USD", rev),
            ("AccountsReceivableNetCurrent", "USD", rev * 0.12),
            ("CostOfGoodsAndServicesSold", "USD", rev * 0.60 if healthy else rev * 0.90),
            ("Assets", "USD", rev * 2.0),
            ("AssetsCurrent", "USD", rev * 0.5),
            ("LiabilitiesCurrent", "USD", rev * 0.3),
            ("OperatingIncomeLoss", "USD", rev * 0.20 if healthy else rev * 0.02),
            ("DepreciationDepletionAndAmortization", "USD", rev * 0.04),
            ("NetCashProvidedByUsedInOperatingActivities", "USD", rev * 0.25 if healthy else rev * 0.05),
            ("NetIncomeLoss", "USD", rev * 0.15 if healthy else rev * 0.01),
            ("LongTermDebt", "USD", rev * 0.3),
            ("Inventory", "USD", rev * 0.08),
            ("GrossProfit", "USD", rev * 0.40 if healthy else rev * 0.10),
            ("PropertyPlantAndEquipmentNet", "USD", rev * 0.5),
            ("CommonStockSharesOutstanding", "shares", 1e9),
        ]
        for concept, unit, value in facts:
            conn.execute(text(
                "INSERT INTO company_facts "
                "(symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES (:s, :c, :u, :v, :pe, :fy, 'FY', '10-K')"
            ), {"s": symbol, "c": concept, "u": unit, "v": value, "pe": pe, "fy": yr})


def test_forensic_sanity_bounds(db_engine, monkeypatch):
    """Forensic signal values are within defined ranges."""
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_forensic_facts(conn, "FSNB", healthy=True)
        conn.commit()

    result = run_forensic_signals(["FSNB"])
    assert result["ok"] is True

    signals = fetch_forensic_signals("FSNB")
    if signals is not None:
        # Piotroski F-score: [0, 9]
        pf = signals.get("piotroski_f")
        if pf is not None:
            assert 0 <= pf <= 9, f"Piotroski F={pf} outside [0,9]"

        # Beneish M-score: typically between -5 and +2
        bm = signals.get("beneish_m")
        if bm is not None:
            assert -10 <= bm <= 5, f"Beneish M={bm} outside [-10,5]"

        # Accruals ratio: typically [-1, 1]
        ar = signals.get("accruals_ratio")
        if ar is not None:
            assert -2 <= ar <= 2, f"Accruals ratio={ar} outside [-2,2]"

        # No NaN/Inf
        issues = _no_nan_in_dict(signals)
        assert not issues, f"NaN/Inf in forensic signals: {issues}"


# ===========================================================================
# CROSS-ENGINE: No NaN/Inf in any output
# ===========================================================================

def test_no_nan_in_forward_model_output(db_engine, monkeypatch):
    """No NaN or Inf values anywhere in forward model output for a well-seeded symbol."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        seed_archetype(conn, "megacap_stable", "NANCK")
        conn.commit()

    run_forward_model(["NANCK"])
    model = fetch_forward_model("NANCK")
    assert model is not None

    # Check all JSON fields
    for field in ("scenario_json", "assumptions_json", "intrinsic_value_json",
                  "sensitivity_json", "reverse_dcf_json"):
        val = model.get(field)
        if val is not None:
            issues = _no_nan_in_dict(val)
            assert not issues, f"NaN/Inf in {field}: {issues}"

    # Check top-level numeric fields
    for field in ("wacc", "beta", "risk_free_rate", "erp", "size_premium"):
        v = model.get(field)
        if v is not None:
            assert not math.isnan(v), f"{field} is NaN"
            assert not math.isinf(v), f"{field} is Inf"


# ===========================================================================
# CROSS-ENGINE: Bull > Base > Bear ordering everywhere
# ===========================================================================

def test_bull_base_bear_ordering_all_archetypes(db_engine, monkeypatch):
    """Bull > base > bear ordering holds across all company archetypes."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    for archetype in ARCHETYPES:
        symbol = f"ORD_{archetype[:4].upper()}"
        with db_engine.connect() as conn:
            seed_archetype(conn, archetype, symbol)
            conn.commit()

        run_forward_model([symbol])
        model = fetch_forward_model(symbol)
        assert model is not None, f"No model for {archetype}"

        iv = model["intrinsic_value_json"]
        bull = iv["bull_iv"]
        base = iv["base_iv"]
        bear = iv["bear_iv"]
        assert bull is not None and base is not None and bear is not None, \
            f"None IV for {archetype}: bull={bull}, base={base}, bear={bear}"
        assert bull >= base >= bear, \
            f"Ordering failed for {archetype}: bull={bull}, base={base}, bear={bear}"


# ===========================================================================
# HISTORICAL EXTRACTION: margin computation sanity
# ===========================================================================

@pytest.mark.parametrize("archetype", list(ARCHETYPES.keys()))
def test_historical_extraction_sanity(db_engine, archetype):
    """Historical extraction produces reasonable values for each archetype."""
    symbol = f"HIST_{archetype[:4].upper()}"

    with db_engine.connect() as conn:
        seed_archetype(conn, archetype, symbol)
        conn.commit()

    with db_engine.connect() as conn:
        hist = _extract_historical(symbol, conn)

    assert hist is not None, f"_extract_historical returned None for {archetype}"
    assert hist["latest_revenue"] > 0
    assert hist["years_available"] >= 3

    # EBITDA margin should be finite and within [-50%, 60%]
    margin = hist["ebitda_margin_avg"]
    assert -0.50 <= margin <= 0.60, \
        f"EBITDA margin {margin:.4f} out of range for {archetype}"

    # Revenue CAGR should be finite
    cagr = hist["rev_cagr_5y"]
    assert cagr is not None
    assert -0.50 <= cagr <= 1.0, f"Revenue CAGR {cagr:.4f} out of range for {archetype}"

    # No NaN/Inf
    issues = _no_nan_in_dict(hist)
    assert not issues, f"NaN/Inf in historical for {archetype}: {issues}"


# ===========================================================================
# SCENARIO PROJECTION: edge cases
# ===========================================================================

def test_extreme_high_growth_capped():
    """Very high growth (40%) is capped per scenario: bull 45%, base 30%, bear 20%."""
    historical = {
        "latest_revenue": 1e9, "rev_cagr_5y": 0.40,
        "ebitda_margin_avg": 0.15, "ebitda_margin_latest": 0.15,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.04, "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.10, "shares_outstanding": 1e7,
    }
    # Scenario-dependent caps: bull ≤ 45%, base ≤ 30%, bear ≤ 20%
    caps = {"bull": 0.45, "base": 0.30, "bear": 0.20}
    for sc, cap in caps.items():
        result = _project_scenario(historical, sc, None, wacc=0.10)
        assert result["revenue_cagr"] <= cap, \
            f"{sc} CAGR {result['revenue_cagr']} exceeds {cap:.0%} cap"
        assert result["implied_price"] is not None
        assert result["implied_price"] > 0


def test_negative_growth_bear_still_positive_price():
    """Bear scenario with declining revenue still produces positive price."""
    historical = {
        "latest_revenue": 5e9, "rev_cagr_5y": -0.02,
        "ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.18,
        "ebitda_margin_trend": -0.01,
        "capex_pct_rev_avg": 0.03, "nwc_delta_approx": 0.01,
        "rev_std_dev": 0.05, "shares_outstanding": 5e8,
    }
    bear = _project_scenario(historical, "bear", None, wacc=0.10)
    assert bear["implied_price"] is not None
    assert bear["implied_price"] > 0
    assert bear["year5_revenue"] < 5e9, "Bear should show revenue decline"
    assert bear["year5_fcf"] > 0, "Bear FCF should stay positive due to margin floor"
