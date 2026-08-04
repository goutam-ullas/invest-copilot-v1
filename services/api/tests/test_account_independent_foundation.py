from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine, event, text

from app.fund_policy.account_independent_foundation import (
    _contemporaneously_available,
    _translate_usd_returns_to_eur,
    build_account_independent_foundation,
    estimate_generic_implementation_cost,
    load_research_config,
)
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade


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
    reassessment = report["stage3a"]["factor_data_reassessment"]
    assert reassessment["high_yield_spreads"]["admitted"] is False
    assert reassessment["market_liquidity"]["admitted"] is False
    assert reassessment["admission_contract"]["silent_proxy_substitution_permitted"] is False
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


def test_usd_proxy_returns_are_translated_to_eur_by_calendar_month():
    translated = _translate_usd_returns_to_eur(
        {"2026-01": 0.10, "2026-02": -0.05},
        {"2026-01": 0.05},
    )
    assert set(translated) == {"2026-01"}
    assert translated["2026-01"] == (1.10 / 1.05) - 1.0


def test_scenario_candidates_have_ordered_ranges_but_never_claim_acceptance():
    engine = _database()
    with engine.connect() as conn:
        report = build_account_independent_foundation(
            conn, load_research_config(), as_of_date=date(2026, 8, 4)
        )
    for scenario in report["stage3a"]["scenario_candidates"]:
        assert scenario["complete"] is False
        assert scenario["calibration_accepted"] is False
        for shock in scenario["shocks"].values():
            if shock["point"] is not None:
                assert shock["lower"] <= shock["point"] <= shock["upper"]
            if shock["severity"] != "reference":
                assert shock["point"] is None
                assert shock["method"] == "withheld_pending_horizon_matched_joint_calibration"
        assert "horizon_matched_joint_calibration_required" in scenario["blockers"]


def test_account_independent_builder_executes_read_only_sql():
    engine = _database()
    statements: list[str] = []

    def record_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.strip().upper())

    event.listen(engine, "before_cursor_execute", record_statement)
    with engine.connect() as conn:
        build_account_independent_foundation(
            conn, load_research_config(), as_of_date=date(2026, 8, 4)
        )

    assert statements
    assert all(statement.startswith(("SELECT", "PRAGMA")) for statement in statements)


def test_builder_prefers_earliest_available_vintage_over_later_revision():
    engine = _database()
    with engine.begin() as conn:
        upgrade(conn)
        conn.execute(text("""
            INSERT INTO fund_macro_source_vintages (
              research_profile_id, source_registry_hash, source_id, series_id,
              observation_date, available_at, retrieved_at, release_id,
              revision_id, value, source_payload_hash
            ) VALUES (
              'account_independent_v1', 'registry', 'fred_alfred', 'INDPRO',
              '2025-01-01', '2025-02-01T00:00:00+00:00',
              '2026-08-04T00:00:00+00:00', 'fred_release:13', 'initial', 100, 'a'
            ), (
              'account_independent_v1', 'registry', 'fred_alfred', 'INDPRO',
              '2025-01-01', '2025-03-01T00:00:00+00:00',
              '2026-08-04T00:00:00+00:00', 'fred_release:13', 'revision', 999, 'b'
            )
        """))
    with engine.connect() as conn:
        report = build_account_independent_foundation(
            conn, load_research_config(), as_of_date=date(2026, 8, 4)
        )
    growth = report["stage3a"]["factor_calibration"]["growth"]
    assert growth["point_in_time_vintages"] is True
    assert growth["sample_count"] == 0
    assert growth["first_available_at"].startswith("2025-02-01")


def test_migrated_history_outside_publication_lag_is_not_point_in_time():
    assert _contemporaneously_available({
        "observed_at": "2025-01-01",
        "available_at": "2025-02-01T00:00:00+00:00",
    }) is True
    assert _contemporaneously_available({
        "observed_at": "2000-01-01",
        "available_at": "2025-02-01T00:00:00+00:00",
    }) is False
