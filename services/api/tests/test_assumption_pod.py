"""Assumption-value-gap (LLM) pod signal extraction — pure + SQLite. See app/evals/assumption_pod.py."""
import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import assumption_pod as ap


def test_implied_return_direct():
    assert ap._implied_return(json.dumps({"ok": True, "implied_return": 0.25})) == 0.25


def test_implied_return_from_mean_price_spot():
    assert abs(ap._implied_return({"ok": True, "mean_price": 120.0, "spot": 100.0}) - 0.20) < 1e-9


def test_implied_return_not_ok():
    assert ap._implied_return({"ok": False, "implied_return": 0.3}) is None


def test_implied_return_missing():
    assert ap._implied_return({"ok": True}) is None


@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("CREATE TABLE v4_assumption_packets (symbol TEXT, model_version TEXT, anchor_date TEXT, "
                   "priced_json TEXT)"))

    def ins(sym, mv, ad, ir):
        c.execute(text("INSERT INTO v4_assumption_packets VALUES (:s,:m,:a,:p)"),
                  {"s": sym, "m": mv, "a": ad, "p": json.dumps({"ok": True, "implied_return": ir})})
    ins("A", "src:v1", "2024-01-02", 0.30)
    ins("A", "src:v1", "2023-01-02", 0.10)   # older -> superseded by 2024
    ins("B", "src:v1", "2024-01-02", -0.15)
    ins("C", "other:v1", "2024-01-02", 0.99)  # different source -> excluded
    c.commit()
    return c


def test_assumption_scores_latest_per_symbol(conn):
    sc = ap.assumption_scores(conn, "2024-06-30", source_mv="src:v1")
    assert sc["A"] == 0.30 and sc["B"] == -0.15   # A uses the 2024 packet, not 2023
    assert "C" not in sc                           # wrong source excluded


def test_assumption_scores_pit(conn):
    # anchor before the 2024 packet -> A falls back to its 2023 packet
    sc = ap.assumption_scores(conn, "2023-06-30", source_mv="src:v1")
    assert sc["A"] == 0.10
