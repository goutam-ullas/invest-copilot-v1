from __future__ import annotations

from app.engines import screener


def test_region_universe_filter_sql_us_with_country_and_symbol():
    where_sql, params = screener._region_universe_filter_sql("us", {"country", "symbol"})
    assert "UPPER(COALESCE(country, '')) <> 'INDIA'" in where_sql
    assert "UPPER(symbol) NOT LIKE :india_suffix" in where_sql
    assert params["india_suffix"] == "%.NS"


def test_region_universe_filter_sql_india_with_country_and_symbol():
    where_sql, params = screener._region_universe_filter_sql("india", {"country", "symbol"})
    assert "UPPER(COALESCE(country, '')) = 'INDIA'" in where_sql
    assert "UPPER(symbol) LIKE :india_suffix" in where_sql
    assert params["india_suffix"] == "%.NS"


def test_region_universe_filter_sql_us_symbol_only():
    where_sql, params = screener._region_universe_filter_sql("us", {"symbol"})
    assert where_sql.strip() == "WHERE UPPER(symbol) NOT LIKE :india_suffix"
    assert params == {"india_suffix": "%.NS"}


def test_region_universe_filter_sql_india_symbol_only():
    where_sql, params = screener._region_universe_filter_sql("india", {"symbol"})
    assert where_sql.strip() == "WHERE UPPER(symbol) LIKE :india_suffix"
    assert params == {"india_suffix": "%.NS"}

