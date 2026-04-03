# tests/test_bond_analysis.py
"""Tests for bond ETF analysis enhancements in etf_analysis_engine.py."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_bond_etf(conn, symbol="BND", duration=6.1, avg_maturity=8.5,
                   credit_quality="AA", bond_sub_type="aggregate",
                   dividend_yield=3.4, expense_ratio=0.03):
    """Seed etf_reference with a bond ETF."""
    conn.execute(text("""
        INSERT OR REPLACE INTO etf_reference (symbol, name, asset_class,
            expense_ratio, dividend_yield, duration, avg_maturity,
            credit_quality, bond_sub_type)
        VALUES (:sym, :name, 'fixed_income', :er, :dy, :dur, :mat, :cq, :bst)
    """), {
        "sym": symbol, "name": f"{symbol} Bond ETF",
        "er": expense_ratio, "dy": dividend_yield,
        "dur": duration, "mat": avg_maturity,
        "cq": credit_quality, "bst": bond_sub_type,
    })
    conn.commit()


def _seed_yield_curve(conn):
    """Seed treasury yield curve for spread calculation."""
    from datetime import datetime, timezone
    today = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    yields = [
        ("1M", 4.30), ("3M", 4.25), ("6M", 4.15), ("1Y", 4.05),
        ("2Y", 3.95), ("5Y", 3.90), ("10Y", 4.10), ("20Y", 4.40), ("30Y", 4.35),
    ]
    for tenor, yld in yields:
        conn.execute(text("""
            INSERT OR REPLACE INTO treasury_yield_curve (date, tenor, yield_pct)
            VALUES (:dt, :tenor, :yld)
        """), {"dt": today, "tenor": tenor, "yld": yld})
    conn.commit()


# ── Bond Metrics Tests ──


def test_compute_bond_metrics_basic(db_engine, monkeypatch):
    """Bond metrics computed from seeded etf_reference data."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    from app.engines.etf_analysis_engine import _compute_bond_metrics

    with db_engine.connect() as conn:
        _seed_bond_etf(conn, "BND", duration=6.1, avg_maturity=8.5,
                       credit_quality="AA", bond_sub_type="aggregate", dividend_yield=3.4)
        metrics = _compute_bond_metrics(conn, "BND", {})

    assert metrics["effective_duration"] == 6.1
    assert metrics["avg_maturity_years"] == 8.5
    assert metrics["credit_quality"] == "AA"
    assert metrics["bond_sub_type"] == "aggregate"
    assert metrics["yield_to_maturity"] is not None
    assert 0.03 < metrics["yield_to_maturity"] < 0.04  # 3.4% → 0.034


def test_compute_bond_metrics_missing_etf(db_engine, monkeypatch):
    """Returns empty metrics when ETF not in reference."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    from app.engines.etf_analysis_engine import _compute_bond_metrics

    with db_engine.connect() as conn:
        metrics = _compute_bond_metrics(conn, "XYZNOTFOUND", {})

    assert metrics["effective_duration"] is None
    assert metrics["credit_quality"] is None


def test_credit_distribution_treasury(db_engine, monkeypatch):
    """Treasury funds get AAA-heavy credit distribution."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    from app.engines.etf_analysis_engine import _estimate_credit_distribution

    dist = _estimate_credit_distribution("AAA", "treasury")
    assert dist["AAA"] >= 60
    assert sum(dist.values()) == 100


def test_credit_distribution_high_yield(db_engine, monkeypatch):
    """HY funds get BB/B-heavy distribution."""
    from app.engines.etf_analysis_engine import _estimate_credit_distribution

    dist = _estimate_credit_distribution("BB", "corporate_hy")
    assert "BB" in dist
    assert "B" in dist
    assert dist["BB"] > 30


def test_maturity_profile_short_duration():
    """Short duration funds have most weight in 0-3Y buckets."""
    from app.engines.etf_analysis_engine import _estimate_maturity_profile

    profile = _estimate_maturity_profile(1.5, 2.0, "treasury")
    buckets = {p["bucket"]: p["weight_pct"] for p in profile}
    # Short duration: most weight should be in 0-1Y and 1-3Y
    short_weight = buckets.get("0-1Y", 0) + buckets.get("1-3Y", 0)
    assert short_weight >= 60


def test_maturity_profile_long_duration():
    """Long duration funds have most weight in 10-20Y and 20+Y buckets."""
    from app.engines.etf_analysis_engine import _estimate_maturity_profile

    profile = _estimate_maturity_profile(16.0, 25.0, "treasury")
    buckets = {p["bucket"]: p["weight_pct"] for p in profile}
    long_weight = buckets.get("10-20Y", 0) + buckets.get("20+Y", 0)
    assert long_weight >= 80


# ── Yield Spread Tests ──


def test_yield_spread_with_curve(db_engine, monkeypatch):
    """Yield spread computed against treasury curve."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.treasury_yield.get_engine", lambda: db_engine)
    from app.engines.etf_analysis_engine import _compute_yield_spread

    with db_engine.connect() as conn:
        _seed_yield_curve(conn)

    # LQD: IG corporate, ~5% YTM, ~8yr duration → spread should be positive
    spread = _compute_yield_spread("corporate_ig", 0.05, 8.0)
    assert spread is not None
    assert spread > 0  # IG corporates yield more than treasuries


def test_yield_spread_fallback():
    """Falls back to typical spreads when no curve available."""
    from app.engines.etf_analysis_engine import _estimate_spread_from_sub_type

    assert _estimate_spread_from_sub_type("treasury", 0.04) == 0
    assert _estimate_spread_from_sub_type("corporate_hy", 0.07) == 350
    assert _estimate_spread_from_sub_type("corporate_ig", 0.05) == 100


# ── Risk Narrative Tests ──


def test_bond_risk_narrative_treasury():
    """Treasury risk narrative mentions low/no credit risk."""
    from app.engines.etf_analysis_engine import _classify_bond_risk

    narrative = _classify_bond_risk(6.0, "AAA", "treasury")
    assert "interest rate" in narrative.lower()
    assert "government" in narrative.lower() or "minimal credit" in narrative.lower()


def test_bond_risk_narrative_high_yield():
    """HY narrative mentions default risk."""
    from app.engines.etf_analysis_engine import _classify_bond_risk

    narrative = _classify_bond_risk(3.8, "BB", "corporate_hy")
    assert "below investment grade" in narrative.lower() or "default" in narrative.lower()
    assert "higher default risk" in narrative.lower()


def test_bond_risk_narrative_tips():
    """TIPS narrative mentions inflation protection."""
    from app.engines.etf_analysis_engine import _classify_bond_risk

    narrative = _classify_bond_risk(6.5, "AAA", "tips")
    assert "inflation" in narrative.lower()


def test_bond_risk_narrative_none():
    """Returns fallback when no data."""
    from app.engines.etf_analysis_engine import _classify_bond_risk

    narrative = _classify_bond_risk(None, None, None)
    assert "unavailable" in narrative.lower()


# ── Flags Tests ──


def test_bond_flags_high_duration():
    """High duration bond ETF gets red flag."""
    from app.engines.etf_analysis_engine import _generate_etf_flags

    flags = _generate_etf_flags(
        expense_ratio=0.0003, cat_avg_expense=0.0015,
        top10_weight=5, tracking_error=0.005,
        holdings_count=500, avg_quality=None,
        asset_class="fixed_income",
        bond_metrics={"effective_duration": 16.8, "credit_quality": "AAA"},
    )
    duration_flags = [f for f in flags if "duration" in f["message"].lower()]
    assert len(duration_flags) >= 1
    assert duration_flags[0]["level"] == "red"


def test_bond_flags_low_duration():
    """Low duration bond ETF gets green flag."""
    from app.engines.etf_analysis_engine import _generate_etf_flags

    flags = _generate_etf_flags(
        expense_ratio=0.0003, cat_avg_expense=0.0015,
        top10_weight=5, tracking_error=None,
        holdings_count=100, avg_quality=None,
        asset_class="fixed_income",
        bond_metrics={"effective_duration": 1.5, "credit_quality": "AAA"},
    )
    duration_flags = [f for f in flags if "duration" in f["message"].lower()]
    assert len(duration_flags) >= 1
    assert duration_flags[0]["level"] == "green"


def test_bond_flags_below_ig_credit():
    """Below-investment-grade ETF gets credit flag."""
    from app.engines.etf_analysis_engine import _generate_etf_flags

    flags = _generate_etf_flags(
        expense_ratio=0.004, cat_avg_expense=0.0015,
        top10_weight=10, tracking_error=None,
        holdings_count=800, avg_quality=None,
        asset_class="fixed_income",
        bond_metrics={"effective_duration": 3.8, "credit_quality": "BB",
                      "yield_spread_bps": 350},
    )
    credit_flags = [f for f in flags if "credit" in f["message"].lower() or "investment" in f["message"].lower()]
    assert len(credit_flags) >= 1


# ── Rate Sensitivity Tests ──


def test_rate_sensitivity():
    """Rate sensitivity scenarios from treasury_yield engine."""
    from app.engines.treasury_yield import compute_rate_sensitivity

    scenarios = compute_rate_sensitivity(6.0)
    assert len(scenarios) == 5
    # +100bps should cause ~-6% price impact
    plus_100 = [s for s in scenarios if s["rate_change_bps"] == 100][0]
    assert plus_100["price_impact_pct"] == pytest.approx(-6.0, abs=0.1)
    # -100bps should cause ~+6% price impact
    minus_100 = [s for s in scenarios if s["rate_change_bps"] == -100][0]
    assert minus_100["price_impact_pct"] == pytest.approx(6.0, abs=0.1)
