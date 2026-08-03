from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine, text

from app.fund_policy.account_independent_foundation import (
    build_account_independent_foundation,
    estimate_generic_implementation_cost,
    load_research_config,
)


def _database():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE market_price_daily (symbol TEXT, region TEXT, ts TEXT, close_tr REAL)"))
        conn.execute(text("CREATE TABLE macro_fred_series (series_id TEXT, date TEXT, value REAL)"))
        for symbol in ("SPY", "XLK", "EFA", "RSP", "VNQ", "USO", "DBC", "GLD", "IEF", "SHY"):
            rows = [
                {"s": symbol, "d": f"{2010 + index // 12:04d}-{index % 12 + 1:02d}-28", "v": 100.0 + index}
                for index in range(180)
            ]
            conn.execute(text("INSERT INTO market_price_daily VALUES (:s,'us',:d,:v)"), rows)
        for series in ("INDPRO", "CPIAUCSL", "FEDFUNDS", "DGS10", "T10Y2Y", "T10YIE", "BAA10Y", "VIXCLS", "DEXUSEU"):
            rows = [
                {"s": series, "d": f"{2010 + index // 12:04d}-{index % 12 + 1:02d}-01", "v": 100.0 + index * 0.1}
                for index in range(180)
            ]
            conn.execute(text("INSERT INTO macro_fred_series VALUES (:s,:d,:v)"), rows)
    return engine


def test_account_independent_builder_is_empirical_but_fail_closed():
    engine = _database()
    with engine.connect() as conn:
        report = build_account_independent_foundation(
            conn, load_research_config(), as_of_date=date(2026, 8, 4)
        )
    assert report["stage2a"]["implementation_complete"] is True
    assert report["stage2a"]["acceptance_complete"] is False
    assert report["stage3a"]["implementation_complete"] is True
    assert report["stage3a"]["acceptance_complete"] is False
    assert report["stage3a"]["factor_calibration"]["global_equity"]["sample_count"] >= 120
    assert report["stage3a"]["factor_calibration"]["global_equity"]["proxy"] is True
    assert report["stage3a"]["factor_calibration"]["growth"]["point_in_time_vintages"] is False
    assert report["controls"]["account_data_used"] is False
    assert report["controls"]["capital_deployment_authorized"] is False


def test_unavailable_factors_remain_explicit_scenario_blockers():
    engine = _database()
    with engine.connect() as conn:
        report = build_account_independent_foundation(
            conn, load_research_config(), as_of_date=date(2026, 8, 4)
        )
    blockers = report["stage3a"]["blockers"]
    assert "factor_not_empirically_calibratable:market_liquidity" in blockers
    assert "factor_not_empirically_calibratable:high_yield_spreads" in blockers
    assert report["controls"]["candidate_selection_authorized"] is False


def test_generic_cost_engine_is_transparent():
    result = estimate_generic_implementation_cost(
        notional=10_000,
        commission_rate=0.0005,
        minimum_commission=1.25,
        spread_bps=2.0,
        impact_coefficient_bps=4.0,
        participation_rate=0.25,
        fx_bps=1.0,
    )
    assert result["commission"] == 5.0
    assert result["spread"] == 2.0
    assert result["market_impact"] == 2.0
    assert result["fx_conversion"] == 1.0
    assert result["total"] == 10.0
