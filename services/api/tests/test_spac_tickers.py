"""Tests for the SPAC share-ticker resolver.

THE POINT OF THIS FILE. The defect it guards against is not "a ticker fails to resolve" -- that is
loud and harmless. It is "a ticker resolves to THE WRONG COMPANY and the measurement runs anyway".
So the collision test below does not merely assert that a good case passes: it constructs a ticker
whose price history starts four years before the SPAC's own IPO -- the real ROCC failure -- and
asserts the resolver REFUSES it. A guard that cannot be made to fire is not a guard.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def conn(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with eng.connect() as c:
        c.execute(text("CREATE TABLE sharadar_tickers (ticker TEXT, name TEXT)"))
        c.execute(text("CREATE TABLE sharadar_sep (ticker TEXT, date TEXT, close REAL)"))
        yield c


def _px(c, ticker, first, last):
    for d in (first, last):
        c.execute(text("INSERT INTO sharadar_sep VALUES (:t,:d,10.0)"), {"t": ticker, "d": d})


def test_base_ticker_handles_both_listing_conventions():
    from app.evals.spac_tickers import base_ticker
    assert base_ticker("ABCDU") == "ABCD"       # NASDAQ, no separator
    assert base_ticker("FST.U") == "FST"        # NYSE dot form -- produced "FST." before the fix
    assert base_ticker("BOAC-U") == "BOAC"
    assert base_ticker("CSTA") == "CSTA"        # already a share ticker
    assert base_ticker("") == ""


def test_resolves_plain_unit_ticker(conn):
    from app.evals.spac_tickers import resolve_share_tickers
    _px(conn, "ABCD", "2021-03-01", "2022-09-01")
    out = resolve_share_tickers(conn, [{"symbol": "ABCDU", "company": "Alpha Acquisition Corp",
                                        "ipo_date": "2021-03-01"}])
    assert out["resolved"] == {"ABCDU": "ABCD"}


def test_rejects_ticker_reused_by_an_earlier_company(conn):
    """The ROCC failure. The ticker EXISTS and the naive strip reports success -- but the series
    began four years before this SPAC listed, so it is a different company's price history."""
    from app.evals.spac_tickers import resolve_share_tickers
    _px(conn, "ROCC", "2016-12-29", "2019-01-01")
    out = resolve_share_tickers(conn, [{"symbol": "ROCCU", "company": "Ranger Acquisition Corp",
                                        "ipo_date": "2020-12-14"}])
    assert out["resolved"] == {}, "resolver accepted a 4-years-early series -- collision guard dead"
    assert out["rejected"][0]["reason"] == "ticker_reused_by_earlier_company"


def test_prefers_sharadar_numeric_sibling_when_base_is_a_collision(conn):
    """VELO/VELO1: the bare ticker belongs to someone else, the SPAC is the suffixed row.
    The resolver must fall through to the sibling rather than stopping at the first hit."""
    from app.evals.spac_tickers import resolve_share_tickers
    conn.execute(text("INSERT INTO sharadar_tickers VALUES ('VELO1','VELOCITY ACQUISITION CORP')"))
    _px(conn, "VELO", "2018-01-02", "2020-01-02")      # unrelated earlier company
    _px(conn, "VELO1", "2021-02-24", "2022-06-01")     # the actual SPAC
    out = resolve_share_tickers(conn, [{"symbol": "VELOU", "company": "Velocity Acquisition Corp.",
                                        "ipo_date": "2021-02-24"}])
    assert out["resolved"] == {"VELOU": "VELO1"}


def test_recovers_post_merger_rename_by_company_name(conn):
    """AMHCU -> AMPL. No string rule reaches this; only the name index does."""
    from app.evals.spac_tickers import resolve_share_tickers
    conn.execute(text("INSERT INTO sharadar_tickers VALUES ('AMPL','AMPLITUDE HOLDINGS INC')"))
    _px(conn, "AMPL", "2019-09-20", "2023-01-01")
    out = resolve_share_tickers(conn, [{"symbol": "AMHCU", "company": "Amplitude Holdings Inc.",
                                        "ipo_date": "2019-09-13"}])
    assert out["resolved"] == {"AMHCU": "AMPL"}


def test_rejects_history_starting_long_after_the_ipo(conn):
    """The mirror of the collision: a LATER reuse of the ticker."""
    from app.evals.spac_tickers import resolve_share_tickers
    _px(conn, "ZZZZ", "2024-06-01", "2025-06-01")
    out = resolve_share_tickers(conn, [{"symbol": "ZZZZU", "company": "Zeta Acquisition Corp",
                                        "ipo_date": "2020-01-15"}])
    assert out["resolved"] == {}
    assert out["rejected"][0]["reason"] == "price_history_starts_too_late"


def test_expanding_bindparam_works_on_sqlite(conn):
    """`= ANY(:t)` is Postgres-only and once degraded SILENTLY to zero coverage in this programme.
    A large candidate set must still resolve here, on SQLite."""
    from app.evals.spac_tickers import resolve_share_tickers
    evs = []
    for i in range(120):
        t = f"S{i:03d}"
        _px(conn, t, "2021-01-04", "2022-01-04")
        evs.append({"symbol": t + "U", "company": f"Spac {i} Acquisition Corp",
                    "ipo_date": "2021-01-04"})
    out = resolve_share_tickers(conn, evs)
    assert len(out["resolved"]) == 120


def test_never_falls_back_to_the_unit_ticker(conn):
    """A unit is a share PLUS a warrant fraction, so it trades ABOVE trust by construction.

    An earlier draft added the unit as a last-resort candidate. It resolved ~240 more names and
    dropped 'share trades below trust' from 84% to 58% -- the extra names were units being priced
    as shares. Resolving to the wrong instrument is worse than not resolving at all, so when only
    the unit has prices the correct outcome is a REJECTION.
    """
    from app.evals.spac_tickers import resolve_share_tickers
    _px(conn, "ACAMU", "2019-02-22", "2021-02-22")     # unit trades; share does not
    out = resolve_share_tickers(conn, [{"symbol": "ACAMU", "company": "Acamar Partners Acquisition",
                                        "ipo_date": "2019-02-22"}])
    assert out["resolved"] == {}, "resolver fell back to the UNIT -- premium instrument"
    assert out["rejected"][0]["reason"] == "no_candidate_in_panel"
