"""What moved the portfolio — the whole-book answer to the per-stock one.

The decomposition is exact: a day's return is the sum of each holding's weight
yesterday times its return today. Which means the tests can be exact too, and
the one that matters most is reconciliation — a decomposition that does not add
up to the thing it decomposes is not an approximation, it is wrong.
"""

from __future__ import annotations

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines import portfolio_moves as pm


def _wire(monkeypatch, positions, prices, bench=None):
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a, **k):
            class R:
                def scalar(self_inner): return "2020-01-01"
            return R()
    class _Eng:
        dialect = type("d", (), {"name": "postgresql"})()
        def connect(self): return _Conn()
    monkeypatch.setattr(pm, "get_engine", lambda: _Eng())
    monkeypatch.setattr(pm, "_fetch_positions", lambda *a, **k: positions)
    monkeypatch.setattr(pm, "_fetch_price_series", lambda conn, syms, region, since: {
        s: prices.get(s, {}) for s in syms
    })
    monkeypatch.setattr(pm, "_benchmark_returns", lambda *a, **k: bench or {})
    monkeypatch.setattr(pm, "_window_days", lambda w: 365)


# A 2-holding book: 100 ACME at 100, 100 BEE at 100 → 20,000 on day one.
POSITIONS = [{"symbol": "ACME", "qty": 100.0}, {"symbol": "BEE", "qty": 100.0}]


def test_a_move_is_attributed_to_the_name_that_caused_it(monkeypatch):
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 80.0},   # -20%, half the book
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.0},  # flat
    }
    _wire(monkeypatch, POSITIONS, prices)
    result = pm.portfolio_moves("u1")
    assert result["ok"] is True
    move = result["moves"][0]
    assert move["change_points"] == pytest.approx(-10.0)
    top = move["top_contributors"][0]
    assert top["symbol"] == "ACME"
    assert top["contribution_points"] == pytest.approx(-10.0)


def test_the_contributions_reconcile_to_the_move(monkeypatch):
    """The property everything else rests on. A split that does not sum to the
    move it splits has attributed the difference to nobody."""
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 88.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 104.0},
    }
    _wire(monkeypatch, POSITIONS, prices)
    move = pm.portfolio_moves("u1")["moves"][0]
    summed = sum(c["contribution_points"] for c in move["top_contributors"])
    assert summed == pytest.approx(move["change_points"], abs=0.01)
    assert move["residual_points"] == pytest.approx(0.0, abs=0.01)


def test_a_thinly_priced_day_is_dropped_not_shown_with_a_caveat(monkeypatch):
    """The phantom crash, found in production. On 2026-08-24 only 3% of a book
    had a close; summing whatever was priced each day against the previous
    day's full NAV read as -78%. It was flagged as poorly covered and would
    still have rendered "-78.21%" as the headline. A caveat under a wrong
    number does not repair the number."""
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 100.0},
        "BEE":  {"2026-01-01": 100.0},          # no close on day two
    }
    _wire(monkeypatch, POSITIONS, prices)
    # Half the book has no second close, so nothing is claimed about that day.
    assert pm.portfolio_moves("u1")["moves"] == []


def test_a_move_that_speaks_for_too_little_of_the_book_is_dropped(monkeypatch):
    """The like-for-like basket makes the number *correct*; it does not make it
    *representative*. Here the two names with closes on both days fell 5% — a
    true figure for them, and they are 17% of the money. Reporting "your
    portfolio fell 5%" on that basis would speak for a book that mostly did not
    report."""
    positions = [
        {"symbol": "ACME", "qty": 100.0},
        {"symbol": "BEE", "qty": 100.0},
        {"symbol": "BIG", "qty": 1000.0},
    ]
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 95.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 95.0},
        "BIG":  {"2026-01-01": 100.0},        # 100,000 of 120,000, no day-two close
    }
    _wire(monkeypatch, positions, prices)
    assert pm.portfolio_moves("u1")["moves"] == []


def test_the_return_is_computed_on_the_same_basket_at_both_ends(monkeypatch):
    """Three holdings; the third has no close on day two. The move is the
    return of the two that CAN be compared — not a 33% collapse invented by
    dropping a name out of the numerator."""
    positions = POSITIONS + [{"symbol": "CEE", "qty": 1.0}]   # tiny, keeps coverage high
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 90.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.0},
        "CEE":  {"2026-01-01": 100.0},                        # 100 of 20,100 = 0.5%
    }
    _wire(monkeypatch, positions, prices)
    move = pm.portfolio_moves("u1")["moves"][0]
    assert move["change_points"] == pytest.approx(-5.0, abs=0.01)
    assert move["coverage"] > 0.99
    assert move["residual_points"] == pytest.approx(0.0, abs=0.01)


def test_small_days_are_not_reported(monkeypatch):
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 100.5},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.2},
    }
    _wire(monkeypatch, POSITIONS, prices)
    assert pm.portfolio_moves("u1")["moves"] == []


def test_a_market_wide_fall_is_labelled_as_the_market(monkeypatch):
    """The single most common reason somebody does something they regret is
    reacting to a fall that was not theirs."""
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 96.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 96.0},
    }
    _wire(monkeypatch, POSITIONS, prices, bench={"2026-01-02": -0.041})
    move = pm.portfolio_moves("u1")["moves"][0]
    assert move["benchmark"]["market_driven"] is True
    assert move["benchmark"]["excess_points"] == pytest.approx(0.1, abs=0.05)


def test_an_idiosyncratic_fall_is_not_labelled_as_the_market(monkeypatch):
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 60.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.0},
    }
    _wire(monkeypatch, POSITIONS, prices, bench={"2026-01-02": 0.001})
    move = pm.portfolio_moves("u1")["moves"][0]
    assert move["benchmark"]["market_driven"] is False


def test_no_benchmark_means_null_not_zero(monkeypatch):
    """"This was not the market" is a claim, and it needs a market."""
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 80.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.0},
    }
    _wire(monkeypatch, POSITIONS, prices, bench={})
    b = pm.portfolio_moves("u1")["moves"][0]["benchmark"]
    assert b["available"] is False
    assert b["change"] is None
    assert b["market_driven"] is None
    assert b["excess_points"] is None


def test_breadth_separates_one_name_from_everything(monkeypatch):
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 60.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 101.0},
    }
    _wire(monkeypatch, POSITIONS, prices)
    move = pm.portfolio_moves("u1")["moves"][0]
    assert move["breadth"]["moved_with"] == 1
    assert move["breadth"]["broad"] is False


def test_moves_are_ordered_newest_first(monkeypatch):
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 70.0, "2026-01-03": 72.8},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.0, "2026-01-03": 100.0},
    }
    _wire(monkeypatch, POSITIONS, prices)
    moves = pm.portfolio_moves("u1")["moves"]
    assert [move["date"] for move in moves] == ["2026-01-03", "2026-01-02"]
    assert abs(moves[0]["change"]) < abs(moves[1]["change"])


def test_no_positions_is_refused(monkeypatch):
    _wire(monkeypatch, [], {})
    assert pm.portfolio_moves("u1")["error"] == "no_positions"


def test_no_price_history_is_refused_rather_than_reported_as_flat(monkeypatch):
    _wire(monkeypatch, POSITIONS, {})
    assert pm.portfolio_moves("u1")["error"] == "no_price_history"


def test_it_never_raises(monkeypatch):
    monkeypatch.setattr(pm, "get_engine",
                        lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert pm.portfolio_moves("u1")["ok"] is False


def test_it_does_not_read_as_a_recommendation(monkeypatch):
    prices = {
        "ACME": {"2026-01-01": 100.0, "2026-01-02": 80.0},
        "BEE":  {"2026-01-01": 100.0, "2026-01-02": 100.0},
    }
    _wire(monkeypatch, POSITIONS, prices, bench={"2026-01-02": -0.01})
    assert_no_recommendation(pm.portfolio_moves("u1"))
