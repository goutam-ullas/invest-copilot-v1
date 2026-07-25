"""Insider pod signal — net purchase ratio + PIT, via a minimal SQLite insider_transactions.
See app/evals/insider_pod.py."""
import pytest
from sqlalchemy import create_engine, text

from app.evals import insider_pod as ip


@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("CREATE TABLE insider_transactions (symbol TEXT, transaction_type TEXT, value_usd REAL, "
                   "transaction_date TEXT, filed_at TEXT)"))

    def ins(sym, tt, val, td, filed):
        c.execute(text("INSERT INTO insider_transactions VALUES (:s,:t,:v,:d,:f)"),
                  {"s": sym, "t": tt, "v": val, "d": td, "f": filed})
    # BUYER: mostly buying
    ins("BUYER", "P", 500000, "2024-03-01", "2024-03-03")
    ins("BUYER", "P", 300000, "2024-04-01", "2024-04-02")
    ins("BUYER", "S", 100000, "2024-04-15", "2024-04-16")
    # SELLER: mostly selling
    ins("SELLER", "S", 900000, "2024-03-10", "2024-03-11")
    ins("SELLER", "P", 100000, "2024-03-20", "2024-03-21")
    c.commit()
    return c


def test_net_purchase_ratio(conn):
    b = ip.insider_score(conn, "BUYER", "2024-06-30")
    s = ip.insider_score(conn, "SELLER", "2024-06-30")
    # BUYER: (800k - 100k)/900k = 0.777... ; SELLER: (100k - 900k)/1000k = -0.8
    assert abs(b - (700000 / 900000)) < 1e-9
    assert abs(s - (-0.8)) < 1e-9
    assert b > 0 > s


def test_pit_excludes_unfiled(conn):
    # anchor before the filings -> nothing public yet
    assert ip.insider_score(conn, "BUYER", "2024-02-01") is None


def test_window_excludes_old(conn):
    # window is 180d; an anchor far after the trades -> trades fall out of the trailing window
    assert ip.insider_score(conn, "BUYER", "2025-06-30") is None


def test_no_activity_none(conn):
    assert ip.insider_score(conn, "UNKNOWN", "2024-06-30") is None


def test_insider_scores_cross_section(conn):
    sc = ip.insider_scores(conn, "2024-06-30", ["BUYER", "SELLER", "MISSING"])
    assert set(sc) == {"BUYER", "SELLER"}
