"""Unit tests for the merger-arbitrage pod (app/evals/merger_pod.py).

Deterministic, SQLite-only: synthetic merger_arb_deals + synthetic sharadar_sep / sharadar_tickers, so the whole
signal/book/outcome/return core is exercised WITHOUT the EDGAR crawl, prod Neon, or an LLM. Covers: PIT active-deal
selection, winsorized-spread sizing + per-name cap + degenerate-spread drops, deterministic outcome classification
(completed / withdrawn / pending), convergence-gain and break-loss capture in the monthly return, and graceful
empty-universe behaviour.
"""
import pytest
from sqlalchemy import create_engine, text

from app.evals import merger_pod as mp


@pytest.fixture
def eng(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path/'ma.db'}")
    with e.connect() as conn:
        mp.ensure_deals_table(conn)
        # minimal sharadar shapes the pod reads
        conn.execute(text("CREATE TABLE sharadar_sep (ticker TEXT, date TEXT, closeadj REAL, closeunadj REAL)"))
        conn.execute(text("CREATE TABLE sharadar_tickers (ticker TEXT, isdelisted INTEGER, lastpricedate TEXT, "
                          "sector TEXT)"))
        conn.commit()
    return e


def _add_deal(conn, sym, announce, offer, dtype="cash", acquirer="ACQ"):
    conn.execute(text(
        "INSERT INTO merger_arb_deals (target_symbol, acquirer, announce_date, offer_price, deal_type, region) "
        "VALUES (:s,:q,:a,:o,:t,'us')"), {"s": sym, "q": acquirer, "a": announce, "o": offer, "t": dtype})


def _px(conn, sym, d, adj, unadj=None):
    conn.execute(text("INSERT INTO sharadar_sep (ticker, date, closeadj, closeunadj) VALUES (:t,:d,:a,:u)"),
                 {"t": sym, "d": d, "a": adj, "u": unadj if unadj is not None else adj})


def _tick(conn, sym, delisted=False, lastpricedate=None):
    conn.execute(text("INSERT INTO sharadar_tickers (ticker, isdelisted, lastpricedate, sector) "
                      "VALUES (:t,:d,:l,'Industrials')"),
                 {"t": sym, "d": 1 if delisted else 0, "l": lastpricedate})


# ---------------------------------------------------------------------------
# schema + loading
# ---------------------------------------------------------------------------

def test_ensure_table_idempotent(eng):
    with eng.connect() as conn:
        mp.ensure_deals_table(conn)  # second call must not raise
        n = conn.execute(text("SELECT count(*) FROM merger_arb_deals")).scalar()
    assert n == 0


def test_only_cash_deals_loaded(eng):
    with eng.connect() as conn:
        _add_deal(conn, "CASHCO", "2020-01-10", 100.0, "cash")
        _add_deal(conn, "STOCKCO", "2020-01-10", 50.0, "stock")
        conn.commit()
        cash = mp._load_deals(conn, deal_types=("cash",))
        alld = mp._load_deals(conn, deal_types=None)
    assert {d["target_symbol"] for d in cash} == {"CASHCO"}
    assert {d["target_symbol"] for d in alld} == {"CASHCO", "STOCKCO"}


# ---------------------------------------------------------------------------
# spread sizing: winsor + cap + normalization + degenerate drops
# ---------------------------------------------------------------------------

def test_spread_weights_sizing_and_cap(eng):
    anchor = "2020-03-31"
    with eng.connect() as conn:
        # NARROW spread ~11.1% (offer 100 / price 90), WIDE spread 40% (offer 140 / price 100 -> winsor 0.25 -> cap 0.20)
        _add_deal(conn, "NARROW", "2020-01-10", 100.0)
        _add_deal(conn, "WIDE", "2020-01-10", 140.0)
        _tick(conn, "NARROW"); _tick(conn, "WIDE")
        _px(conn, "NARROW", anchor, 90.0, 90.0)
        _px(conn, "WIDE", anchor, 100.0, 100.0)
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["NARROW", "WIDE"])
        w, diag = mp.spread_weights(conn, deals, meta, anchor)
    assert set(w) == {"NARROW", "WIDE"}
    assert abs(sum(w.values()) - 1.0) < 1e-9              # long-only book normalized to 1
    # WIDE's raw weight is winsorized to SPREAD_CAP (0.25) then capped to NAME_CAP (0.20); NARROW is min(0.111)=0.111.
    # after cap: WIDE=0.20, NARROW=0.111 -> WIDE share = 0.20/0.311 ~ 0.643
    assert w["WIDE"] > w["NARROW"]
    assert w["WIDE"] == pytest.approx(0.20 / 0.311, abs=0.01)
    assert diag["n_positions"] == 2


def test_spread_weights_drops_closed_and_degenerate(eng):
    anchor = "2020-03-31"
    with eng.connect() as conn:
        _add_deal(conn, "CLOSED", "2020-01-10", 100.0)   # trades AT offer -> spread 0 -> drop
        _add_deal(conn, "DISTRESS", "2020-01-10", 100.0)  # trades at 50 -> spread 100% > MAX_SPREAD_ENTRY -> drop
        _add_deal(conn, "GOOD", "2020-01-10", 100.0)      # trades at 92 -> spread ~8.7% -> keep
        for s in ("CLOSED", "DISTRESS", "GOOD"):
            _tick(conn, s)
        _px(conn, "CLOSED", anchor, 100.0, 100.0)
        _px(conn, "DISTRESS", anchor, 50.0, 50.0)
        _px(conn, "GOOD", anchor, 92.0, 92.0)
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["CLOSED", "DISTRESS", "GOOD"])
        w, diag = mp.spread_weights(conn, deals, meta, anchor)
    assert set(w) == {"GOOD"}
    assert w["GOOD"] == pytest.approx(1.0)


def test_empty_universe_graceful(eng):
    with eng.connect() as conn:
        deals = mp._load_deals(conn)
        w, diag = mp.spread_weights(conn, deals, {}, "2020-03-31")
    assert w == {}
    assert diag["n_active"] == 0


# ---------------------------------------------------------------------------
# PIT active-deal selection
# ---------------------------------------------------------------------------

def test_active_deals_pit_window(eng):
    with eng.connect() as conn:
        _add_deal(conn, "COMPLETED", "2020-01-10", 100.0)   # delists 2020-05-20 -> resolved after that
        _tick(conn, "COMPLETED", delisted=True, lastpricedate="2020-05-20")
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["COMPLETED"])
        # before announce -> not active
        assert mp.active_deals(conn, deals, meta, "2020-01-05") == []
        # mid-life -> active
        assert [d["target_symbol"] for d in mp.active_deals(conn, deals, meta, "2020-03-31")] == ["COMPLETED"]
        # after delisting/resolution -> not active
        assert mp.active_deals(conn, deals, meta, "2020-06-30") == []


# ---------------------------------------------------------------------------
# deterministic outcome classification
# ---------------------------------------------------------------------------

def test_classify_completed(eng):
    with eng.connect() as conn:
        _add_deal(conn, "COMP", "2020-01-10", 100.0)
        _tick(conn, "COMP", delisted=True, lastpricedate="2020-05-20")
        _px(conn, "COMP", "2020-05-20", 99.5, 99.5)         # final ~= offer -> completed
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["COMP"])
        status, cbd = mp.classify_outcome(conn, deals[0], meta)
    assert status == "completed"
    assert cbd == "2020-05-20"


def test_classify_withdrawn_delisted_below_offer(eng):
    with eng.connect() as conn:
        _add_deal(conn, "UNDER", "2020-01-10", 100.0)
        _tick(conn, "UNDER", delisted=True, lastpricedate="2020-05-20")
        _px(conn, "UNDER", "2020-05-20", 60.0, 60.0)        # delisted well below offer -> withdrawn/taken-under
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["UNDER"])
        status, cbd = mp.classify_outcome(conn, deals[0], meta)
    assert status == "withdrawn"
    assert cbd == "2020-05-20"


def test_classify_withdrawn_never_delisted_old_deal(eng):
    with eng.connect() as conn:
        _add_deal(conn, "STILLTRADES", "2015-01-10", 100.0)  # old, never delisted -> capped -> withdrawn
        _tick(conn, "STILLTRADES", delisted=False, lastpricedate="2026-01-01")
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["STILLTRADES"])
        status, cbd = mp.classify_outcome(conn, deals[0], meta)
    assert status == "withdrawn"
    assert cbd is not None      # the pendency cap date


def test_classify_pending_recent(eng):
    from datetime import date, timedelta
    recent = (date.today() - timedelta(days=20)).isoformat()
    with eng.connect() as conn:
        _add_deal(conn, "PEND", recent, 20.0)
        _tick(conn, "PEND", delisted=False, lastpricedate=None)
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["PEND"])
        status, cbd = mp.classify_outcome(conn, deals[0], meta)
    assert status == "pending"
    assert cbd is None


# ---------------------------------------------------------------------------
# monthly return: convergence gain (completion) + break loss capture
# ---------------------------------------------------------------------------

def test_monthly_return_convergence_gain(eng):
    """A target bought below offer that rises toward the offer over the month yields a positive book return."""
    t_end, nxt_end = "2020-03-31", "2020-04-30"
    with eng.connect() as conn:
        _add_deal(conn, "CONV", "2020-01-10", 100.0)
        _tick(conn, "CONV", delisted=True, lastpricedate="2020-06-20")
        _px(conn, "CONV", t_end, 90.0, 90.0)                # spread ~11% at entry
        _px(conn, "CONV", nxt_end, 97.0, 97.0)              # converged part-way -> +7.8%
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["CONV"])
        r, used, w = mp._monthly_return(conn, deals, meta, t_end, nxt_end)
    assert w == {"CONV": pytest.approx(1.0)}
    assert r == pytest.approx(97.0 / 90.0 - 1.0, abs=1e-6)
    assert r > 0


def test_monthly_return_break_loss(eng):
    """A deal that breaks mid-hold shows the realized gap-down as a book loss (the crash-tail is captured)."""
    t_end, nxt_end = "2020-02-28", "2020-03-31"
    with eng.connect() as conn:
        _add_deal(conn, "BREAK", "2020-01-10", 50.0)
        _tick(conn, "BREAK", delisted=False, lastpricedate="2021-01-01")
        _px(conn, "BREAK", t_end, 44.0, 44.0)               # spread ~13.6% at entry
        _px(conn, "BREAK", nxt_end, 30.0, 30.0)             # deal breaks -> crash
        conn.commit()
        deals = mp._load_deals(conn)
        meta = mp._ticker_meta(conn, ["BREAK"])
        r, used, w = mp._monthly_return(conn, deals, meta, t_end, nxt_end)
    assert r == pytest.approx(30.0 / 44.0 - 1.0, abs=1e-6)
    assert r < -0.3


def test_ym_end():
    assert mp._ym_end("2020-02") == "2020-02-29"    # leap
    assert mp._ym_end("2021-02") == "2021-02-28"
    assert mp._ym_end("2020-12") == "2020-12-31"


# ---------------------------------------------------------------------------
# net_return_series integration (monkeypatched engine, no _ensure_env / prod)
# ---------------------------------------------------------------------------

def test_net_return_series_end_to_end(eng, monkeypatch):
    monkeypatch.setattr("app.evals.book_backtest._ensure_env", lambda: None)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    with eng.connect() as conn:
        _add_deal(conn, "CONV", "2020-01-10", 100.0)
        _tick(conn, "CONV", delisted=True, lastpricedate="2020-06-20")
        # need >= 20 cash deals to clear the min-deals guard; clone tiny satellite deals with prices
        for i in range(25):
            s = f"D{i}"
            _add_deal(conn, s, "2020-01-10", 100.0, acquirer=f"ACQ{i}")
            _tick(conn, s, delisted=True, lastpricedate="2020-06-20")
            for d, adj in (("2020-01-31", 90.0), ("2020-02-29", 92.0), ("2020-03-31", 94.0),
                           ("2020-04-30", 96.0), ("2020-05-29", 98.0)):
                _px(conn, s, d, adj, adj)
        conn.commit()
    series = mp.net_return_series()
    assert isinstance(series, dict)
    assert len(series) >= 2                          # produced a multi-month series
    # rising-toward-offer prices -> the book earns positive convergence months
    assert any(v > 0 for v in series.values())
