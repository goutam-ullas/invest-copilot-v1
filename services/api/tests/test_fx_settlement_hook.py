"""FX carry settlement hook — forward_ledger._fx_fwd_return / _fwd_return_any routing for FX_<CCY> pseudo-symbols.

The fx_carry pod seals FX_<CCY> symbols that have no market_price_daily rows; settlement computes their forward
total return (spot + carry) from the FRED DEX spot series + the fx_short_rates panel. See app/evals/fx_carry_pod.py.
"""
import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl


@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    with eng.connect() as c:
        c.execute(text("CREATE TABLE macro_fred_series (series_id TEXT, date TEXT, value REAL)"))
        c.execute(text("CREATE TABLE fx_short_rates (currency TEXT, date TEXT, rate_pct REAL, tenor TEXT)"))
        # AUD = DEXUSAL (USD per AUD): 0.80 -> 0.72 over the year (spot -10%)
        c.execute(text("INSERT INTO macro_fred_series VALUES ('DEXUSAL','2015-01-30',0.80),('DEXUSAL','2016-01-30',0.72)"))
        # rates known at the anchor: AUD 2.5%, USD 0.25% -> carry +2.25% for the full year
        c.execute(text("INSERT INTO fx_short_rates VALUES ('AUD','2015-01-30',2.5,'3M'),('USD','2015-01-30',0.25,'3M')"))
        c.commit()
        yield c


def test_fx_fwd_return_spot_plus_carry(conn):
    r = fl._fx_fwd_return(conn, "AUD", "2015-01-30", 365)
    # spot_ret = 0.72/0.80 - 1 = -0.10 ; carry = (2.5-0.25)/100 * 1.0 = +0.0225 -> -0.0775
    assert r == pytest.approx(-0.10 + 0.0225, abs=1e-6)


def test_fwd_return_any_routes_fx_symbols(conn):
    assert fl._fwd_return_any(conn, "FX_AUD", "2015-01-30", 365) == pytest.approx(
        fl._fx_fwd_return(conn, "AUD", "2015-01-30", 365))


def test_foreign_per_usd_inverted(conn):
    # DEXJPUS is JPY per USD (is_usd_per_ccy=False) -> must invert; flat spot -> only carry shows
    conn.execute(text("INSERT INTO macro_fred_series VALUES ('DEXJPUS','2015-01-30',100.0),('DEXJPUS','2016-01-30',100.0)"))
    conn.execute(text("INSERT INTO fx_short_rates VALUES ('JPY','2015-01-30',0.1,'3M')"))
    conn.commit()
    r = fl._fx_fwd_return(conn, "JPY", "2015-01-30", 365)
    assert r == pytest.approx((0.1 - 0.25) / 100.0, abs=1e-6)   # flat spot, negative carry vs USD


def test_missing_data_defers_not_crashes(conn):
    assert fl._fx_fwd_return(conn, "NOK", "2015-01-30", 365) is None   # no NOK spot seeded
    assert fl._fx_fwd_return(conn, "XXX", "2015-01-30", 365) is None   # unknown currency
