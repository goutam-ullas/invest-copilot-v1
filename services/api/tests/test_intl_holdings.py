"""Tests for international holdings support (Phase 2)."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text

from app.data.exchange_registry import (
    parse_symbol,
    is_international,
    get_exchange_info,
    get_currency_for_symbol,
    get_country_for_symbol,
    get_region_for_symbol,
)
from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Exchange Registry Tests
# ---------------------------------------------------------------------------


class TestExchangeRegistry:
    def test_parse_us_symbol(self):
        base, suffix = parse_symbol("AAPL")
        assert base == "AAPL"
        assert suffix is None

    def test_parse_london(self):
        base, suffix = parse_symbol("HSBA.L")
        assert base == "HSBA"
        assert suffix == ".L"

    def test_parse_tokyo(self):
        base, suffix = parse_symbol("7203.T")
        assert base == "7203"
        assert suffix == ".T"

    def test_parse_hong_kong(self):
        base, suffix = parse_symbol("0005.HK")
        assert base == "0005"
        assert suffix == ".HK"

    def test_parse_euronext_paris(self):
        base, suffix = parse_symbol("MC.PA")
        assert base == "MC"
        assert suffix == ".PA"

    def test_parse_xetra(self):
        base, suffix = parse_symbol("SAP.DE")
        assert base == "SAP"
        assert suffix == ".DE"

    def test_parse_singapore(self):
        base, suffix = parse_symbol("D05.SI")
        assert base == "D05"
        assert suffix == ".SI"

    def test_parse_amsterdam(self):
        base, suffix = parse_symbol("ASML.AS")
        assert base == "ASML"
        assert suffix == ".AS"

    def test_is_international_true(self):
        assert is_international("HSBA.L") is True
        assert is_international("7203.T") is True
        assert is_international("0005.HK") is True

    def test_is_international_false(self):
        assert is_international("AAPL") is False
        assert is_international("TSLA") is False
        assert is_international("VOO") is False

    def test_get_exchange_info(self):
        info = get_exchange_info("HSBA.L")
        assert info is not None
        assert info.currency == "GBP"
        assert info.country == "United Kingdom"
        assert info.region_code == "uk"

    def test_get_exchange_info_us_returns_none(self):
        assert get_exchange_info("AAPL") is None

    def test_get_currency_for_symbol(self):
        assert get_currency_for_symbol("HSBA.L") == "GBP"
        assert get_currency_for_symbol("7203.T") == "JPY"
        assert get_currency_for_symbol("MC.PA") == "EUR"
        assert get_currency_for_symbol("AAPL") == "USD"

    def test_get_country_for_symbol(self):
        assert get_country_for_symbol("HSBA.L") == "United Kingdom"
        assert get_country_for_symbol("7203.T") == "Japan"
        assert get_country_for_symbol("0005.HK") == "Hong Kong"
        assert get_country_for_symbol("AAPL") == "United States"

    def test_get_region_for_symbol(self):
        assert get_region_for_symbol("HSBA.L") == "uk"
        assert get_region_for_symbol("MC.PA") == "eu"
        assert get_region_for_symbol("7203.T") == "jp"
        assert get_region_for_symbol("AAPL") == "us"

    def test_case_insensitive(self):
        base, suffix = parse_symbol("hsba.l")
        assert base == "HSBA"
        assert suffix == ".L"
        assert is_international("hsba.l") is True


# ---------------------------------------------------------------------------
# Migration Tests
# ---------------------------------------------------------------------------


class TestMigration:
    @pytest.fixture
    def db_engine(self, tmp_path):
        db_path = tmp_path / "test.db"
        eng = create_engine(f"sqlite:///{db_path}")
        run_migrations(engine=eng)
        return eng

    def test_fx_rates_table_created(self, db_engine):
        with db_engine.connect() as conn:
            # Should be able to query fx_rates
            rows = conn.execute(text("SELECT * FROM fx_rates")).fetchall()
            assert rows == []

    def test_portfolio_positions_has_intl_columns(self, db_engine):
        with db_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, exchange_suffix, region, local_currency)
                VALUES ('primary', 'HSBA.L', 'u1', 100, '.L', 'uk', 'GBP')
            """))
            conn.commit()
            row = conn.execute(text(
                "SELECT exchange_suffix, region, local_currency FROM portfolio_positions WHERE symbol = 'HSBA.L'"
            )).fetchone()
            assert row is not None
            assert row[0] == ".L"
            assert row[1] == "uk"
            assert row[2] == "GBP"


# ---------------------------------------------------------------------------
# Coverage Manager Tests
# ---------------------------------------------------------------------------


class TestCoverageManager:
    def test_price_only_is_valid_tier(self):
        from app.engines.coverage_manager import _VALID_TIERS
        assert "price_only" in _VALID_TIERS


# ---------------------------------------------------------------------------
# Portfolio X-Ray International Geography Tests
# ---------------------------------------------------------------------------


class TestXrayIntlGeography:
    @pytest.fixture
    def db_engine(self, tmp_path):
        from app.engines.portfolio_xray import invalidate_xray_cache
        invalidate_xray_cache()
        db_path = tmp_path / "test.db"
        eng = create_engine(f"sqlite:///{db_path}")
        run_migrations(engine=eng)
        with eng.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS screen_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    region TEXT DEFAULT 'us',
                    sector TEXT, market_cap REAL, div_yield REAL,
                    pe_fwd REAL, ps_fwd REAL, ev_ebitda REAL,
                    roe REAL, ebitda_margin REAL, rev_cagr_3y REAL,
                    mom_12m REAL, vol_1y REAL, drawdown_1y REAL,
                    score_value REAL, score_growth REAL, score_quality REAL,
                    score_momentum REAL, score_risk REAL, score_total REAL,
                    rank INTEGER, run_ts TEXT, user_id TEXT, price REAL,
                    country TEXT, industry TEXT
                )
            """))
        return eng

    def test_intl_holdings_get_country_from_registry(self, db_engine, monkeypatch):
        """International symbols without screen_results should get country from exchange registry."""
        from app.engines.portfolio_xray import compute_portfolio_xray, invalidate_xray_cache
        monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
        invalidate_xray_cache()

        with db_engine.connect() as conn:
            # US stock with screen_results
            conn.execute(text("""
                INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, mkt_value, mkt_price)
                VALUES ('primary', 'AAPL', 'u1', 50, 8000, 160)
            """))
            conn.execute(text("""
                INSERT INTO screen_results (symbol, region, country, sector, price, market_cap, run_ts)
                VALUES ('AAPL', 'us', 'United States', 'Technology', 160, 2500000000000, datetime('now'))
            """))
            # International stock (no screen_results, no etf_reference)
            conn.execute(text("""
                INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, mkt_value, mkt_price, exchange_suffix, region, local_currency)
                VALUES ('primary', 'HSBA.L', 'u1', 200, 2000, 10, '.L', 'uk', 'GBP')
            """))
            conn.commit()

        result = compute_portfolio_xray("u1", region="us")
        assert result["ok"] is True
        xray = result["xray"]
        geo = {g["country"]: g["weight_pct"] for g in xray.get("geography_weights", [])}

        # AAPL should be US, HSBA.L should be United Kingdom (from exchange registry)
        assert geo.get("United States", 0) > 0
        assert geo.get("United Kingdom", 0) > 0
