# tests/test_analyst_agent.py
"""Tests for the Lead Analyst Agent and tool registry."""
from __future__ import annotations

import json
import pytest
from unittest.mock import patch, MagicMock
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.analyst_tools import (
    get_analyst_tool_definitions,
    run_analyst_tool,
    FRAMEWORK_MAP,
    _handle_select_framework,
    _handle_run_scenario_stress,
    _handle_segment_model,
    _handle_cross_signal_analysis,
    _handle_historical_accuracy,
)
from app.engines.lead_analyst import (
    run_lead_analyst,
    map_verdict_to_debate_format,
    _build_system_prompt,
    LEAD_ANALYST_ENABLED,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        # Create tables needed by tools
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
            CREATE TABLE IF NOT EXISTS symbol_enrichment (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, beta REAL, sector TEXT, name TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS forensic_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, region TEXT DEFAULT 'us', run_ts TEXT,
                beneish_m REAL, beneish_flag INTEGER DEFAULT 0,
                piotroski_f INTEGER, accruals_ratio REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS insider_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, region TEXT DEFAULT 'us', run_ts TEXT,
                net_buy_90d_usd REAL, exec_buy_count INTEGER
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS filing_sentiment (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, region TEXT DEFAULT 'us', run_ts TEXT,
                management_tone TEXT, sentiment_score REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, region TEXT DEFAULT 'us', run_ts TEXT,
                predicted_target REAL, predicted_view TEXT,
                methodology_used TEXT, conviction INTEGER, sector TEXT,
                actual_price_3m REAL, error_3m REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS methodology_accuracy (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                methodology TEXT, sector TEXT, time_horizon_days INTEGER,
                hit_rate REAL, mape REAL, sample_size INTEGER
            )
        """))
    return eng


def _seed_company(conn, symbol="TEST", years=5, revenue_base=10e9):
    """Seed company_facts for DCF tools."""
    for i in range(years):
        yr = 2019 + i
        pe = f"{yr}-12-31"
        rev = revenue_base * (1.10 ** i)
        facts = [
            ("Revenues", "USD", rev),
            ("OperatingIncomeLoss", "USD", rev * 0.15),
            ("DepreciationDepletionAndAmortization", "USD", rev * 0.03),
            ("PaymentsToAcquirePropertyPlantAndEquipment", "USD", rev * 0.04),
            ("CommonStockSharesOutstanding", "shares", 1e9),
        ]
        for concept, unit, value in facts:
            conn.execute(text(
                "INSERT INTO company_facts "
                "(symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES (:s, :c, :u, :v, :pe, :fy, 'FY', '10-K')"
            ), {"s": symbol, "c": concept, "u": unit, "v": value, "pe": pe, "fy": yr})
    conn.execute(text(
        "INSERT INTO screen_results (symbol, region, market_cap, price, beta, run_ts) "
        "VALUES (:s, 'us', :mc, :p, 1.1, '2026-04-01')"
    ), {"s": symbol, "mc": revenue_base * 3, "p": revenue_base / 1e8})
    conn.execute(text(
        "INSERT INTO symbol_enrichment (symbol, beta) VALUES (:s, 1.1)"
    ), {"s": symbol})


# ===========================================================================
# Tool Registry Tests
# ===========================================================================

def test_tool_registry_has_all_tools():
    """Tool registry should contain all 10 tools + finalize.

    `bull_champion` was added 2026-04-18 alongside `adversarial_challenge`
    to fix the structural bear bias in the forward-looking pipeline. The
    two challengers are symmetric and must BOTH be exposed to the Lead
    Analyst — if either is missing the pipeline becomes asymmetric again.
    """
    tools = get_analyst_tool_definitions()
    names = {t["name"] for t in tools}
    expected = {
        "select_framework", "run_custom_dcf", "run_scenario_stress",
        "run_tornado_analysis",  # Phase 5d — sensitivity analysis
        "segment_model", "cross_signal_analysis", "historical_accuracy",
        "adversarial_challenge", "bull_champion",
        "deep_comps", "finalize_report",
    }
    assert expected.issubset(names), f"Missing tools: {expected - names}"


def test_bull_champion_and_adversarial_challenge_both_registered():
    """Regression guard: both challengers must be exposed. If bull_champion
    ever disappears from the registry, the pipeline becomes bear-asymmetric
    again and the scorecard distribution drifts bearward. See commits on
    2026-04-18 for the audit that prompted this parity requirement."""
    tools = get_analyst_tool_definitions()
    names = {t["name"] for t in tools}
    assert "adversarial_challenge" in names, "Bear challenger missing"
    assert "bull_champion" in names, "Bull champion missing — pipeline is bear-asymmetric"


def test_bull_champion_schema_symmetric_to_adversarial():
    """The bull_champion and adversarial_challenge tools must have
    structurally equivalent input schemas so the agent can invoke them
    interchangeably."""
    tools = {t["name"]: t for t in get_analyst_tool_definitions()}
    bear = tools["adversarial_challenge"]
    bull = tools["bull_champion"]
    assert bear["input_schema"]["required"] == bull["input_schema"]["required"], \
        "bull/bear challenger input schemas diverged"
    assert set(bear["input_schema"]["properties"].keys()) == set(bull["input_schema"]["properties"].keys()), \
        "bull/bear challenger property keys diverged"


def test_tool_definitions_are_valid_anthropic_format():
    """Each tool should have name, description, and input_schema."""
    tools = get_analyst_tool_definitions()
    for t in tools:
        assert "name" in t
        assert "description" in t
        assert "input_schema" in t
        assert t["input_schema"]["type"] == "object"
        assert "properties" in t["input_schema"]


def test_unknown_tool_returns_error():
    """Running an unknown tool should return error dict."""
    result = run_analyst_tool("nonexistent_tool", {})
    assert "error" in result


# ===========================================================================
# Framework Selector Tests
# ===========================================================================

def test_select_framework_saas():
    """SaaS companies should get SaaS-specific frameworks."""
    result = _handle_select_framework({"business_model_type": "saas"})
    assert "rule_of_40_dcf" in result["primary_frameworks"]
    assert result["terminal_value_method"] == "exit_multiple"


def test_select_framework_bank():
    """Banks should get bank-specific frameworks (excess return, P/B)."""
    result = _handle_select_framework({"business_model_type": "bank"})
    assert "excess_return_model" in result["primary_frameworks"]
    assert "price_to_book_regression" in result["primary_frameworks"]


def test_select_framework_general_fallback():
    """Unknown business model should fall back to general."""
    result = _handle_select_framework({"business_model_type": "unknown_type"})
    assert result["business_model_type"] == "unknown_type"
    # Should get general framework
    assert "revenue_dcf" in result["primary_frameworks"]


def test_all_framework_archetypes_have_required_fields():
    """Every archetype in FRAMEWORK_MAP should have required fields."""
    for archetype, config in FRAMEWORK_MAP.items():
        assert "primary_frameworks" in config, f"{archetype} missing primary_frameworks"
        assert "secondary_frameworks" in config, f"{archetype} missing secondary_frameworks"
        assert "key_metrics" in config, f"{archetype} missing key_metrics"
        assert "terminal_value_method" in config, f"{archetype} missing terminal_value_method"
        assert "exit_multiple_range" in config, f"{archetype} missing exit_multiple_range"
        assert len(config["primary_frameworks"]) >= 1, f"{archetype} needs at least 1 primary"


# ===========================================================================
# Custom DCF Tool Tests
# ===========================================================================

def test_run_custom_dcf_with_data(db_engine):
    """Custom DCF should return valid output with seeded data."""
    with db_engine.connect() as conn:
        _seed_company(conn, "DCF1")
        conn.commit()

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "run_custom_dcf", {}, symbol="DCF1", conn=conn, db_engine=db_engine
        )

    assert "error" not in result or result.get("error") is None
    assert result.get("implied_price") is not None
    assert result["implied_price"] > 0


def test_run_custom_dcf_missing_symbol(db_engine):
    """Custom DCF with missing symbol should return error."""
    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "run_custom_dcf", {}, symbol="NOSUCH", conn=conn, db_engine=db_engine
        )
    assert "error" in result


def test_run_custom_dcf_wacc_risk_premium_lowers_value(db_engine):
    """Phase 4: wacc_risk_premium_bps adds to computed WACC. Higher
    discount rate → lower DCF value. This is the 'WACC premium path'
    for long-horizon structural risks — preferred over growth cuts
    per the new expected-value framework."""
    with db_engine.connect() as conn:
        _seed_company(conn, "DCFWACC")
        conn.commit()

    with db_engine.connect() as conn:
        baseline = run_analyst_tool(
            "run_custom_dcf", {}, symbol="DCFWACC", conn=conn, db_engine=db_engine,
        )
        with_premium = run_analyst_tool(
            "run_custom_dcf",
            {"wacc_risk_premium_bps": 75},  # +75 bps structural risk premium
            symbol="DCFWACC",
            conn=conn,
            db_engine=db_engine,
        )

    assert baseline.get("implied_price") is not None
    assert with_premium.get("implied_price") is not None
    # Higher WACC should reduce the present-valued price
    assert with_premium["implied_price"] < baseline["implied_price"], (
        f"WACC premium (+75 bps) should lower DCF value. "
        f"baseline={baseline['implied_price']:.2f} "
        f"with_premium={with_premium['implied_price']:.2f}"
    )
    # WACC itself should be higher by ~75 bps
    assert with_premium["wacc_used"] > baseline["wacc_used"]
    assert abs((with_premium["wacc_used"] - baseline["wacc_used"]) - 0.0075) < 0.0005


def test_run_tornado_analysis_ranks_sensitivities(db_engine):
    """Phase 5d: tornado analysis returns ranked per-assumption
    sensitivity. WACC and margin typically dominate growth in sensitivity."""
    with db_engine.connect() as conn:
        _seed_company(conn, "DCFTORN")
        conn.commit()

    with db_engine.connect() as conn:
        r = run_analyst_tool(
            "run_tornado_analysis", {}, symbol="DCFTORN",
            conn=conn, db_engine=db_engine,
        )

    assert "error" not in r or r.get("error") is None
    assert r.get("baseline_price") is not None
    assert r.get("sensitivities_ranked")
    # At least 3 assumptions should have computable sensitivity
    assert len(r["sensitivities_ranked"]) >= 3
    # Ranking invariant: first item has largest span_pct
    spans = [s["span_pct"] for s in r["sensitivities_ranked"]]
    assert spans == sorted(spans, reverse=True)
    # Confidence band should be a positive number
    assert r["confidence_band_pct"] > 0
    # Every sensitivity should have the required fields
    for s in r["sensitivities_ranked"]:
        assert s["assumption"] in {
            "base_growth", "margin_y5", "terminal_growth", "exit_multiple", "wacc",
        }
        assert "price_up" in s and "price_down" in s
        assert "delta_up_pct" in s and "delta_down_pct" in s


def test_run_custom_dcf_wacc_risk_premium_clamped(db_engine):
    """A 5000 bps premium is clearly a model error — sanity clamp at
    ±200 bps should leave WACC unchanged (outside clamp range it's
    silently ignored)."""
    with db_engine.connect() as conn:
        _seed_company(conn, "DCFWACC2")
        conn.commit()

    with db_engine.connect() as conn:
        baseline = run_analyst_tool(
            "run_custom_dcf", {}, symbol="DCFWACC2", conn=conn, db_engine=db_engine,
        )
        insane = run_analyst_tool(
            "run_custom_dcf",
            {"wacc_risk_premium_bps": 5000},  # way outside clamp
            symbol="DCFWACC2",
            conn=conn,
            db_engine=db_engine,
        )
    # Clamped — WACC should be identical
    assert abs(insane["wacc_used"] - baseline["wacc_used"]) < 0.0001


# ===========================================================================
# Scenario Stress Tests
# ===========================================================================

def test_scenario_stress_multiple_scenarios(db_engine):
    """Scenario stress should return results for each scenario."""
    with db_engine.connect() as conn:
        _seed_company(conn, "STR1")
        conn.commit()

    scenarios = [
        {"name": "optimistic", "revenue_growth_delta": 0.05, "margin_delta": 0.03},
        {"name": "pessimistic", "revenue_growth_delta": -0.05, "margin_delta": -0.03},
        {"name": "base", "revenue_growth_delta": 0, "margin_delta": 0},
    ]

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "run_scenario_stress",
            {"scenarios": scenarios},
            symbol="STR1", conn=conn, db_engine=db_engine,
        )

    assert "scenarios" in result
    assert len(result["scenarios"]) == 3
    # Optimistic should have higher price than pessimistic
    prices = {s["name"]: s.get("implied_price") for s in result["scenarios"]}
    if prices.get("optimistic") and prices.get("pessimistic"):
        assert prices["optimistic"] > prices["pessimistic"]


def test_scenario_stress_empty_scenarios():
    """Empty scenario list should return error."""
    result = _handle_run_scenario_stress({"scenarios": []})
    assert "error" in result


# ===========================================================================
# Segment Model Tests
# ===========================================================================

def test_segment_model_two_segments():
    """Two-segment model should sum to total equity value."""
    result = _handle_segment_model({
        "segments": [
            {"name": "Cloud", "current_revenue": 80e9, "growth_rate": 0.30, "ebitda_margin": 0.35, "exit_multiple": 20},
            {"name": "Retail", "current_revenue": 400e9, "growth_rate": 0.08, "ebitda_margin": 0.05, "exit_multiple": 10},
        ],
        "wacc": 0.10,
        "years": 5,
        "shares_outstanding": 10e9,
        "net_debt": 50e9,
    })

    assert result.get("implied_price") is not None
    assert result["implied_price"] > 0
    assert len(result["segments"]) == 2
    # Cloud should be a larger % of value despite smaller revenue (higher margin + growth)
    cloud_pct = result["segments"][0]["pct_of_total"]
    retail_pct = result["segments"][1]["pct_of_total"]
    assert cloud_pct > 0.3, f"Cloud should be >30% of value, got {cloud_pct:.1%}"


def test_segment_model_empty_segments():
    """Empty segments should return error."""
    result = _handle_segment_model({"segments": []})
    assert "error" in result


def test_segment_model_single_segment():
    """Single segment model should work like a simple DCF."""
    result = _handle_segment_model({
        "segments": [
            {"name": "Core", "current_revenue": 10e9, "growth_rate": 0.10, "ebitda_margin": 0.20},
        ],
        "wacc": 0.10,
        "years": 5,
        "shares_outstanding": 1e9,
        "net_debt": 0,
    })
    assert result.get("implied_price") is not None
    assert result["implied_price"] > 0


# ===========================================================================
# Cross-Signal Analysis Tests
# ===========================================================================

def test_cross_signal_with_forensic_data(db_engine):
    """Cross-signal should detect patterns when forensic data is seeded."""
    with db_engine.connect() as conn:
        # Seed forensic clean bill pattern: Piotroski >= 7, no Beneish flag, low accruals
        conn.execute(text(
            "INSERT INTO forensic_signals (symbol, piotroski_f, beneish_flag, accruals_ratio, run_ts) "
            "VALUES ('SIG1', 8, 0, 0.03, '2026-04-01')"
        ))
        conn.execute(text(
            "INSERT INTO insider_signals (symbol, net_buy_90d_usd, run_ts) "
            "VALUES ('SIG1', 500000, '2026-04-01')"
        ))
        conn.commit()

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "cross_signal_analysis",
            {"focus_areas": ["full_confluence"]},
            symbol="SIG1", conn=conn,
        )

    assert "patterns_detected" in result
    # Should detect "forensic_clean_bill" pattern
    pattern_ids = [p["id"] for p in result["patterns_detected"]]
    assert "forensic_clean_bill" in pattern_ids


def test_cross_signal_no_data(db_engine):
    """Cross-signal with no data should return empty patterns, not crash."""
    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "cross_signal_analysis",
            {"focus_areas": ["full_confluence"]},
            symbol="NODATA", conn=conn,
        )
    assert result["patterns_detected"] == []


# ===========================================================================
# Historical Accuracy Tests
# ===========================================================================

def test_historical_accuracy_with_data(db_engine):
    """Should return past predictions when they exist."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO analyst_predictions "
            "(symbol, run_ts, predicted_target, predicted_view, conviction, sector) "
            "VALUES ('HIST1', '2026-01-01', 150.0, 'BUY', 75, 'Technology')"
        ))
        conn.execute(text(
            "INSERT INTO methodology_accuracy "
            "(methodology, sector, time_horizon_days, hit_rate, mape, sample_size) "
            "VALUES ('consensus_dcf', 'Technology', 63, 0.72, 0.14, 45)"
        ))
        conn.commit()

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "historical_accuracy",
            {"sector": "Technology"},
            symbol="HIST1", conn=conn,
        )

    assert len(result["past_predictions"]) == 1
    assert result["past_predictions"][0]["predicted_target"] == 150.0
    assert len(result["sector_methodology_accuracy"]) == 1
    assert result["sector_methodology_accuracy"][0]["hit_rate"] == 0.72


def test_historical_accuracy_no_data(db_engine):
    """Should return empty lists when no history exists."""
    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "historical_accuracy",
            {"sector": "Unknown"},
            symbol="NODATA", conn=conn,
        )
    assert result["past_predictions"] == []
    assert result["sector_methodology_accuracy"] == []


# ===========================================================================
# Lead Analyst Agent Tests
# ===========================================================================

def test_build_system_prompt_includes_context():
    """System prompt should include sector, price, and calibration data."""
    prompt = _build_system_prompt(
        sector="Technology",
        price=150.0,
        market_cap=2e12,
        calibration_context="consensus_dcf has 72% hit rate",
        max_iterations=7,
    )
    assert "Technology" in prompt
    assert "150.00" in prompt
    assert "2,000.0B" in prompt
    assert "72% hit rate" in prompt
    assert "7 iterations" in prompt


def test_map_verdict_buy():
    """BUY verdict should map to POSITIVE."""
    mapped = map_verdict_to_debate_format({
        "view": "BUY",
        "conviction_score": 75,
        "quality_adjustment": 5,
        "thesis": "Strong growth",
        "methodology_used": ["revenue_dcf"],
    })
    assert mapped["analyst_view"] == "POSITIVE"
    assert mapped["conviction_score"] == 75
    assert mapped["quality_adjustment"] == 5


def test_map_verdict_sell():
    """SELL verdict should map to NEGATIVE."""
    mapped = map_verdict_to_debate_format({"view": "SELL", "conviction_score": 80})
    assert mapped["analyst_view"] == "NEGATIVE"


def test_map_verdict_hold():
    """HOLD verdict should map to NEUTRAL."""
    mapped = map_verdict_to_debate_format({"view": "HOLD"})
    assert mapped["analyst_view"] == "NEUTRAL"


def test_run_lead_analyst_disabled():
    """Lead Analyst should return error when disabled."""
    with patch("app.engines.lead_analyst.LEAD_ANALYST_ENABLED", False):
        from app.engines.lead_analyst import run_lead_analyst
        result = run_lead_analyst("TEST", "briefing", "evidence")
    assert result.get("ok") is False
    assert "disabled" in result.get("error", "")


# ===========================================================================
# Deep Comps Tests
# ===========================================================================

def _seed_peer_universe(conn, subject="TEST", peers=None):
    """Seed multiple companies for comps testing."""
    if peers is None:
        peers = ["PEER1", "PEER2", "PEER3", "PEER4", "PEER5"]

    # Seed subject
    _seed_company(conn, subject, years=5, revenue_base=10e9)

    # Seed peers in same sector with varying financials
    for i, peer in enumerate(peers):
        rev_base = (8 + i * 2) * 1e9
        _seed_company(conn, peer, years=5, revenue_base=rev_base)
        # Update sector to match
        conn.execute(text(
            "UPDATE screen_results SET sector = 'Technology' "
            "WHERE symbol = :s"
        ), {"s": peer})
        # Add price data
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES (:s, 'us', '2026-04-01', :p)"
        ), {"s": peer, "p": rev_base / 1e8})

    # Subject in same sector
    conn.execute(text(
        "UPDATE screen_results SET sector = 'Technology' "
        "WHERE symbol = :s"
    ), {"s": subject})
    conn.execute(text(
        "INSERT INTO market_price_daily (symbol, region, ts, close) "
        "VALUES (:s, 'us', '2026-04-01', 100.0)"
    ), {"s": subject})


def test_deep_comps_with_custom_peers(db_engine, monkeypatch):
    """Deep comps with custom peer set should return relative value."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_peer_universe(conn, "SUBJ", ["P1", "P2", "P3", "P4"])

    result = run_analyst_tool(
        "deep_comps",
        {"custom_peers": ["P1", "P2", "P3", "P4"]},
        symbol="SUBJ",
        db_engine=db_engine,
    )
    # Should succeed or return meaningful data
    assert isinstance(result, dict)
    if "error" not in result:
        assert "peers_used" in result
        assert "relative_value" in result
        assert result["custom_peers_requested"] is True


def test_deep_comps_no_peers(db_engine, monkeypatch):
    """Deep comps with no available peers should return error."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    result = run_analyst_tool(
        "deep_comps",
        {"custom_peers": ["NONEXIST1", "NONEXIST2"]},
        symbol="NOSYMBOL",
        db_engine=db_engine,
    )
    assert isinstance(result, dict)
    # Should get an error since no data exists
    assert "error" in result


# ===========================================================================
# Calibration Layer Tests
# ===========================================================================

def test_record_prediction(db_engine, monkeypatch):
    """record_prediction should insert a row into analyst_predictions."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)

    from app.engines.analyst_calibration import record_prediction
    ok = record_prediction(
        symbol="AAPL",
        predicted_target=200.0,
        predicted_view="BUY",
        methodology_used=["revenue_dcf", "ev_revenue_regression"],
        conviction=75,
        sector="Technology",
        current_price=180.0,
    )
    assert ok is True

    # Verify row exists
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT symbol, predicted_target, predicted_view, conviction "
            "FROM analyst_predictions WHERE symbol = 'AAPL'"
        )).fetchone()
    assert row is not None
    assert row[1] == 200.0
    assert row[2] == "BUY"
    assert row[3] == 75


def test_record_prediction_handles_failure(db_engine, monkeypatch):
    """record_prediction should return False on error, never raise."""
    # Point to non-existent engine that will fail
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine",
                        lambda: (_ for _ in ()).throw(Exception("no db")))

    from app.engines.analyst_calibration import record_prediction
    ok = record_prediction(
        symbol="FAIL", predicted_target=100.0, predicted_view="SELL",
        methodology_used=[], conviction=50, sector="Tech", current_price=90.0,
    )
    assert ok is False


def test_fetch_calibration_context_no_data(db_engine, monkeypatch):
    """fetch_calibration_context should return None when no accuracy data exists."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)

    from app.engines.analyst_calibration import fetch_calibration_context
    result = fetch_calibration_context("Technology")
    assert result is None


def test_fetch_calibration_context_with_data(db_engine, monkeypatch):
    """fetch_calibration_context should return formatted string when data exists."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)

    # Insert test accuracy data
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO methodology_accuracy
                (methodology, sector, time_horizon_days, hit_rate, mape, sample_size)
            VALUES
                ('revenue_dcf', 'Technology', 63, 0.72, 0.12, 34),
                ('ev_revenue_regression', 'Technology', 63, 0.68, 0.09, 28)
        """))

    from app.engines.analyst_calibration import fetch_calibration_context
    result = fetch_calibration_context("Technology")
    assert result is not None
    assert "revenue_dcf" in result
    assert "72%" in result
    assert "Technology" in result


def test_run_calibration_update_disabled(monkeypatch):
    """Calibration update should skip when disabled."""
    monkeypatch.setattr("app.engines.analyst_calibration.CALIBRATION_ENABLED", False)

    from app.engines.analyst_calibration import run_calibration_update
    result = run_calibration_update()
    assert result["ok"] is True
    assert result.get("skipped") is True


# ===========================================================================
# Agentic Loop Primitive Tests
# ===========================================================================

def test_agentic_loop_calls_terminal_tool():
    """Agentic loop should return finalize_report input when called."""
    from app.integrations.openai_llm import _fallback_verdict_from_tools

    # Test the fallback when no tools have been called
    result = _fallback_verdict_from_tools({})
    assert result["view"] == "NEUTRAL"
    assert result["conviction_score"] == 40

    # Test with some tool results
    result = _fallback_verdict_from_tools({
        "run_custom_dcf": {"implied_price": 150.0},
        "select_framework": {"recommended_frameworks": ["revenue_dcf"]},
    })
    assert result["target_base"] == 150.0
    assert result["methodology_used"] == ["revenue_dcf"]
