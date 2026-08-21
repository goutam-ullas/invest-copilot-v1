"""Tests for the excess-return sigma source."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    with eng.connect() as c:
        c.execute(text("""CREATE TABLE market_price_daily (
            symbol TEXT, region TEXT, ts TEXT, close REAL)"""))
        c.commit()
        yield c


def _seed(c, sym, closes, start=1):
    for i, px in enumerate(closes):
        c.execute(text("INSERT INTO market_price_daily (symbol,region,ts,close) "
                       "VALUES (:s,'us',:t,:p)"),
                  {"s": sym, "t": f"2026-01-{start+i:02d}", "p": px})
    c.commit()


def test_insufficient_history_returns_none_not_a_default(conn):
    from app.engines.excess_vol import excess_daily_sigma
    _seed(conn, "AAA", [100, 101, 102])
    _seed(conn, "SPY", [400, 401, 402])
    assert excess_daily_sigma(conn, "AAA") is None


def test_missing_benchmark_returns_none(conn):
    from app.engines.excess_vol import excess_daily_sigma
    _seed(conn, "AAA", [100 + i for i in range(90)])
    assert excess_daily_sigma(conn, "AAA") is None      # no SPY seeded


def test_a_name_that_tracks_the_benchmark_exactly_has_zero_excess_sigma(conn):
    """The property that makes this the right source: a name moving exactly with
    the market has no EXCESS volatility, however volatile it is in total."""
    from app.engines.excess_vol import excess_daily_sigma
    import math
    px = [100 * (1.02 if i % 2 else 0.98) ** 1 for i in range(90)]
    moves = [100.0]
    for i in range(1, 90):
        moves.append(moves[-1] * (1.03 if i % 3 else 0.97))
    _seed(conn, "AAA", moves)
    _seed(conn, "SPY", [m * 4 for m in moves])          # identical returns, 4x level
    s = excess_daily_sigma(conn, "AAA")
    assert s is not None and s == pytest.approx(0.0, abs=1e-9)


def test_a_volatile_name_gets_a_larger_sigma_than_a_calm_one(conn):
    from app.engines.excess_vol import excess_daily_sigma
    bench = [400.0]
    for i in range(1, 90):
        bench.append(bench[-1] * 1.001)
    calm = [100.0]
    wild = [100.0]
    for i in range(1, 90):
        calm.append(calm[-1] * (1.002 if i % 2 else 0.999))
        wild.append(wild[-1] * (1.05 if i % 2 else 0.95))
    _seed(conn, "SPY", bench); _seed(conn, "CALM", calm); _seed(conn, "WILD", wild)
    sc = excess_daily_sigma(conn, "CALM")
    sw = excess_daily_sigma(conn, "WILD")
    assert sc is not None and sw is not None and sw > sc * 5


def test_bad_query_returns_none_rather_than_raising(conn):
    from app.engines.excess_vol import excess_daily_sigma
    conn.execute(text("DROP TABLE market_price_daily")); conn.commit()
    assert excess_daily_sigma(conn, "AAA") is None


def test_it_feeds_verdict_band_end_to_end(conn):
    """The sigma source and the band must compose: sigma -> band -> verdict."""
    from app.engines.excess_vol import excess_daily_sigma
    from app.engines.verdict_band import neutral_band
    bench = [400.0]; name = [100.0]
    for i in range(1, 120):
        bench.append(bench[-1] * 1.0005)
        name.append(name[-1] * (1.02 if i % 2 else 0.98))
    _seed(conn, "SPY", bench); _seed(conn, "NN", name)
    s = excess_daily_sigma(conn, "NN")
    assert s is not None
    b = neutral_band(s, 63)
    assert b is not None and 0.02 <= b <= 0.60
