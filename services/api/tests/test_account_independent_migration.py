from sqlalchemy import create_engine, inspect

from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade


def test_account_independent_foundation_migration_creates_canonical_stores():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        upgrade(conn)
    tables = set(inspect(engine).get_table_names())
    assert {
        "fund_measurement_series",
        "fund_inflation_vintages",
        "fund_cost_assumptions",
        "fund_macro_source_vintages",
        "fund_scenario_calibrations",
        "fund_account_independent_runs",
    }.issubset(tables)
