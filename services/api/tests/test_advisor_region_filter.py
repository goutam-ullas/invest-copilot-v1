from __future__ import annotations

from app.engines import advisor


def test_discovery_region_filter_sql_us_with_country(monkeypatch):
    monkeypatch.setattr(advisor, "_table_has_column", lambda table, column: True)
    sql = advisor._discovery_region_filter_sql("us")
    assert "UPPER(COALESCE(country, '')) = 'UNITED STATES'" in sql
    assert "UPPER(symbol) NOT LIKE '%.NS'" in sql


def test_discovery_region_filter_sql_india_with_country(monkeypatch):
    monkeypatch.setattr(advisor, "_table_has_column", lambda table, column: True)
    sql = advisor._discovery_region_filter_sql("india")
    assert "UPPER(COALESCE(country, '')) = 'INDIA'" in sql
    assert "UPPER(symbol) LIKE '%.NS'" in sql


def test_discovery_region_filter_sql_us_without_country(monkeypatch):
    monkeypatch.setattr(advisor, "_table_has_column", lambda table, column: False)
    sql = advisor._discovery_region_filter_sql("us")
    assert sql.strip() == "AND UPPER(symbol) NOT LIKE '%.NS'"


def test_discovery_region_filter_sql_india_without_country(monkeypatch):
    monkeypatch.setattr(advisor, "_table_has_column", lambda table, column: False)
    sql = advisor._discovery_region_filter_sql("india")
    assert sql.strip() == "AND UPPER(symbol) LIKE '%.NS'"

