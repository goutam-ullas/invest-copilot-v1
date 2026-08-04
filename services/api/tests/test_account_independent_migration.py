from sqlalchemy import create_engine, inspect

from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade
from app.migrations.versions.v20260804_0240_fund_scenario_results import (
    upgrade as upgrade_scenario_results,
)


def test_account_independent_foundation_migration_creates_canonical_stores():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        upgrade(conn)
        upgrade_scenario_results(conn)
        upgrade_scenario_results(conn)
    tables = set(inspect(engine).get_table_names())
    assert {
        "fund_measurement_series",
        "fund_inflation_vintages",
        "fund_cost_assumptions",
        "fund_macro_source_vintages",
        "fund_scenario_calibrations",
        "fund_account_independent_runs",
        "fund_scenario_results",
    }.issubset(tables)
    primary_key = set(inspect(engine).get_pk_constraint("fund_scenario_results")["constrained_columns"])
    assert {
        "user_id", "owner_profile_id", "account_scope_hash", "asof_date",
        "scenario_id", "position_snapshot_id", "position_snapshot_hash",
        "model_version", "model_content_hash",
    } == primary_key
