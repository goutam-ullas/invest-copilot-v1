"""Chart move-attribution engine — deterministic, market-adjusted.

DB-free: we monkeypatch the two data sources (market_data.fetch_daily_history
for the stock + SPY series, and fetch_symbol_events) with synthetic data, then
assert the attribution: an earnings-day idio jump → "drove"; a flat earnings day
→ "muted"; a market-wide move (stock moves with SPY) → market_driven
move-annotation; an idiosyncratic move with no event → "no catalyst".
"""
from __future__ import annotations

from datetime import date, timedelta

import app.engines.chart_narrative as cn


def _mk_series():
    """40 calendar days, flat except engineered spikes (see test docstring)."""
    base = date(2025, 1, 1)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(40)]
    stock = [100.0] * 40
    spy = [400.0] * 40
    for i in range(10, 40):
        stock[i] = 108.0                      # day10: +8% idio jump (earnings)
    # day20 stays 108 (flat earnings → muted)
    for i in range(30, 40):
        stock[i] = round(108.0 * 1.07, 4)     # day30: +7% with the market
        spy[i] = 428.0                         # SPY +7% same day → idio ~0
    for i in range(35, 40):
        stock[i] = round(108.0 * 1.07 * 1.06, 4)  # day35: +6% idio, no event
    return dates, stock, spy


def _fake_history(dates, stock, spy):
    def _fn(symbol, lookback_days=400, region="us"):
        series = spy if symbol.upper() == "SPY" else stock
        return [{"ts": d, "close": c, "volume": 1_000_000} for d, c in zip(dates, series)]
    return _fn


def _fake_events(dates):
    def _fn(symbol, region="us", lookback_days=1850, window=None, news_max=None):
        return {"ok": True, "events": [
            {"date": dates[10], "type": "earnings", "title": "Q1 earnings beat", "impact_direction": "up"},
            {"date": dates[20], "type": "earnings", "title": "Q2 earnings", "impact_direction": "neutral"},
        ]}
    return _fn


def _build(monkeypatch):
    dates, stock, spy = _mk_series()
    monkeypatch.setattr(cn.market_data, "fetch_daily_history", _fake_history(dates, stock, spy))
    monkeypatch.setattr(cn, "fetch_symbol_events", _fake_events(dates))
    return dates, cn.build_chart_narrative("AAPL", "us", "year")


def test_earnings_jump_attributed_as_drove(monkeypatch):
    dates, r = _build(monkeypatch)
    assert r["ok"] is True
    a = r["event_annotations"].get(dates[10])
    assert a is not None and a["reaction_class"] == "drove", r["event_annotations"]
    assert a["reaction_pct"] >= 5.0


def test_flat_earnings_is_muted(monkeypatch):
    dates, r = _build(monkeypatch)
    a = r["event_annotations"].get(dates[20])
    assert a is not None and a["reaction_class"] == "muted", a


def test_market_wide_move_flagged_market_driven(monkeypatch):
    dates, r = _build(monkeypatch)
    m = next((x for x in r["move_annotations"] if x["date"] == dates[30]), None)
    assert m is not None, r["move_annotations"]
    assert m["market_driven"] is True
    assert "market" in m["explanation"].lower()


def test_idiosyncratic_move_without_event_has_no_catalyst(monkeypatch):
    dates, r = _build(monkeypatch)
    m = next((x for x in r["move_annotations"] if x["date"] == dates[35]), None)
    assert m is not None, r["move_annotations"]
    assert m["market_driven"] is False
    assert "no clear news" in m["explanation"].lower()


def test_explained_move_names_the_catalyst(monkeypatch):
    # The day-10 move is explained by the earnings event → it stays visible as a
    # move annotation, but NAMES the driver (so the catalyst survives even when
    # the event is outside the display path's news cap) rather than reading
    # "no clear news".
    dates, r = _build(monkeypatch)
    m = next((x for x in r["move_annotations"] if x["date"] == dates[10]), None)
    assert m is not None, r["move_annotations"]
    assert m.get("explained_by") == "Q1 earnings beat"
    assert m["market_driven"] is False
    assert "driven by" in m["explanation"].lower()
    assert "no clear news" not in m["explanation"].lower()


def test_contradictory_direction_event_not_attributed(monkeypatch):
    """Directional gate (2026-06-02): an UP-labeled event ('Earnings beat',
    impact=up) must NOT explain a DOWN move. Pre-fix this produced the absurd
    '-11.9% driven by: Earnings beat expectations' RDDT case."""
    base = date(2025, 1, 1)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(40)]
    stock = [100.0] * 40
    spy = [400.0] * 40
    for i in range(10, 40):
        stock[i] = 92.0  # day10: -8% idiosyncratic DROP (SPY flat)
    monkeypatch.setattr(cn.market_data, "fetch_daily_history", _fake_history(dates, stock, spy))

    def _ev(symbol, region="us", lookback_days=1850, window=None, news_max=None):
        # 'beat' (impact=up) sitting on the down day — the contradiction.
        return {"ok": True, "events": [
            {"date": dates[10], "type": "earnings",
             "title": "Earnings beat expectations", "impact_direction": "up"},
        ]}
    monkeypatch.setattr(cn, "fetch_symbol_events", _ev)

    r = cn.build_chart_narrative("AAPL", "us", "year")
    m = next((x for x in r["move_annotations"] if x["date"] == dates[10]), None)
    assert m is not None, r["move_annotations"]
    assert m["move_pct"] < 0  # it is a down move
    # The UP-labeled "beat" must NOT be attributed to the DOWN move.
    assert m.get("explained_by") is None, m
    assert "earnings beat" not in m["explanation"].lower()
    assert "driven by" not in m["explanation"].lower()


def test_consecutive_days_stitched_into_one_run(monkeypatch):
    """A 3-session same-direction rally must read as ONE move spanning the run,
    not three (or one biggest-day) markers."""
    from datetime import date, timedelta
    base = date(2025, 1, 1)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(40)]
    stock = [100.0] * 40
    spy = [400.0] * 40
    # days 20,21,22: +4% each, market flat → one up-run, idio ≈ +12.5%
    for k, mult in ((20, 1.04), (21, 1.04 * 1.04), (22, 1.04 ** 3)):
        for i in range(k, 40 if k == 22 else k + 1):
            stock[i] = round(100.0 * mult, 4)
    # fix the plateau so 20/21/22 step up then hold
    for i in range(20, 40):
        if i >= 22:
            stock[i] = round(100.0 * 1.04 ** 3, 4)
        elif i >= 21:
            stock[i] = round(100.0 * 1.04 ** 2, 4)
        elif i >= 20:
            stock[i] = round(100.0 * 1.04, 4)

    monkeypatch.setattr(cn.market_data, "fetch_daily_history", _fake_history(dates, stock, spy))
    monkeypatch.setattr(cn, "fetch_symbol_events", lambda *a, **k: {"ok": True, "events": []})
    r = cn.build_chart_narrative("AAPL", "us", "year")
    runs = [m for m in r["move_annotations"] if m["n_days"] >= 2]
    assert len(runs) == 1, r["move_annotations"]
    m = runs[0]
    assert m["n_days"] == 3
    assert m["start_date"] == dates[20] and m["end_date"] == dates[22]
    assert m["move_pct"] > 11.0   # cumulative, not a single day
    assert "over 3 days" in m["explanation"].lower()


def test_disabled_flag_skips(monkeypatch):
    monkeypatch.setattr(cn, "CHART_NARRATIVE_ENABLED", False)
    r = cn.build_chart_narrative("AAPL", "us", "year")
    assert r["ok"] is True and r.get("skipped") is True


def test_no_data_graceful(monkeypatch):
    monkeypatch.setattr(cn.market_data, "fetch_daily_history", lambda *a, **k: [])
    r = cn.build_chart_narrative("ZZZZ", "us", "year")
    assert r["ok"] is True and r["event_annotations"] == {} and r["move_annotations"] == []


def test_date_estimated_earnings_not_used_for_attribution(monkeypatch):
    """Quarter-end-dated earnings (_date_estimated, reported_at missing) must NOT
    explain a move even when direction-consistent — its date is unreliable; the
    correctly-dated 10-Q filing carries the real attribution."""
    base = date(2025, 1, 1)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(40)]
    stock = [100.0] * 40
    spy = [400.0] * 40
    for i in range(10, 40):
        stock[i] = 108.0  # +8% UP move on day10
    monkeypatch.setattr(cn.market_data, "fetch_daily_history", _fake_history(dates, stock, spy))

    def _ev_est(symbol, region="us", lookback_days=1850, window=None, news_max=None):
        return {"ok": True, "events": [
            {"date": dates[10], "type": "earnings", "title": "Earnings beat expectations",
             "impact_direction": "up", "_date_estimated": True},
        ]}
    monkeypatch.setattr(cn, "fetch_symbol_events", _ev_est)
    r = cn.build_chart_narrative("AAPL", "us", "year")
    m = next((x for x in r["move_annotations"] if x["date"] == dates[10]), None)
    assert m is not None, r["move_annotations"]
    assert m.get("explained_by") is None  # date-estimated earnings barred from attribution

    # Control: the SAME event without the flag DOES explain the (consistent) up move.
    def _ev_ok(symbol, region="us", lookback_days=1850, window=None, news_max=None):
        return {"ok": True, "events": [
            {"date": dates[10], "type": "earnings", "title": "Earnings beat expectations",
             "impact_direction": "up"},
        ]}
    monkeypatch.setattr(cn, "fetch_symbol_events", _ev_ok)
    r2 = cn.build_chart_narrative("AAPL", "us", "year")
    m2 = next((x for x in r2["move_annotations"] if x["date"] == dates[10]), None)
    assert m2 is not None and m2.get("explained_by") == "Earnings beat expectations"


def test_price_recap_news_not_used_for_attribution(monkeypatch):
    """A price-recap news headline ('Shares Rally…') narrates the move; it must
    NOT explain it — attributing '+8% to [the stock rallied]' is circular. The
    marker still renders, but the move reads as having no clear catalyst."""
    base = date(2025, 1, 1)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(40)]
    stock = [100.0] * 40
    spy = [400.0] * 40
    for i in range(10, 40):
        stock[i] = 108.0  # +8% UP move on day10
    monkeypatch.setattr(cn.market_data, "fetch_daily_history", _fake_history(dates, stock, spy))

    def _ev_recap(symbol, region="us", lookback_days=1850, window=None, news_max=None):
        return {"ok": True, "events": [
            {"date": dates[10], "type": "news",
             "title": "Lululemon Shares Rally After Hours as CEO Plans Exit",
             "impact_direction": "up", "_price_recap": True},
        ]}
    monkeypatch.setattr(cn, "fetch_symbol_events", _ev_recap)
    r = cn.build_chart_narrative("AAPL", "us", "year")
    m = next((x for x in r["move_annotations"] if x["date"] == dates[10]), None)
    assert m is not None, r["move_annotations"]
    assert m.get("explained_by") is None  # recap headline barred from attribution

    # Control: a real catalyst (not a recap) on the same up day DOES explain it.
    def _ev_cat(symbol, region="us", lookback_days=1850, window=None, news_max=None):
        return {"ok": True, "events": [
            {"date": dates[10], "type": "news",
             "title": "Lululemon raises full-year guidance",
             "impact_direction": "up", "_price_recap": False},
        ]}
    monkeypatch.setattr(cn, "fetch_symbol_events", _ev_cat)
    r2 = cn.build_chart_narrative("AAPL", "us", "year")
    m2 = next((x for x in r2["move_annotations"] if x["date"] == dates[10]), None)
    assert m2 is not None and m2.get("explained_by") == "Lululemon raises full-year guidance"
