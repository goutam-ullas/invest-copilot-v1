from __future__ import annotations

"""WS2 — options/13F positioning + positioning-vs-narrative divergence in
cross_signal_analysis."""

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.data.market_data as market_data
from app.engines.analyst_tools import _handle_cross_signal_analysis


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path}/cs.db")
    run_migrations(engine=eng)
    return eng


def _seed(conn, *, short_pct, insider_net, mgmt_tone, guidance, inst_change):
    conn.execute(text(
        "INSERT INTO insider_signals (symbol, region, net_buy_90d_usd, short_interest_pct, run_ts) "
        "VALUES ('TST','us', :nb, :si, '2026-05-01')"
    ), {"nb": insider_net, "si": short_pct})
    conn.execute(text(
        "INSERT INTO filing_sentiment (symbol, region, management_tone, sentiment_score, guidance_direction, run_ts) "
        "VALUES ('TST','us', :mt, 0.1, :gd, '2026-05-01')"
    ), {"mt": mgmt_tone, "gd": guidance})
    conn.execute(text(
        "INSERT INTO institutional_ownership (symbol, period_date, institution_cik, change_shares) "
        "VALUES ('TST','2026-03-31','0001', :cs)"
    ), {"cs": inst_change})
    conn.commit()


def test_divergence_flagged(db, monkeypatch):
    # Bearish positioning (bearish flow, high short, insider selling, distribution)
    # vs bullish narrative (confident tone, raised guidance) → divergence.
    monkeypatch.setattr(
        market_data, "fetch_options_flow_signal",
        lambda sym, **k: {"label": "bearish_flow", "put_call_volume_ratio": 1.8},
    )
    with db.connect() as conn:
        _seed(conn, short_pct=22.0, insider_net=-500000, mgmt_tone="confident",
              guidance="raised", inst_change=-100000)
        res = _handle_cross_signal_analysis({}, symbol="TST", conn=conn)

    pvn = res["positioning_vs_narrative"]
    assert pvn["market_positioning"] == "bearish"
    assert pvn["management_narrative"] == "bullish"
    assert pvn["diverges_from_narrative"] is True
    assert pvn["note"] is not None
    # signals surfaced
    assert "options_flow_label" in res["signals_available"]
    assert "institutional_direction" in res["signals_available"]


def test_no_divergence_when_aligned(db, monkeypatch):
    # Bullish positioning + bullish narrative → no divergence.
    monkeypatch.setattr(
        market_data, "fetch_options_flow_signal",
        lambda sym, **k: {"label": "bullish_flow", "put_call_volume_ratio": 0.6},
    )
    with db.connect() as conn:
        _seed(conn, short_pct=2.0, insider_net=400000, mgmt_tone="confident",
              guidance="raised", inst_change=250000)
        res = _handle_cross_signal_analysis({}, symbol="TST", conn=conn)

    pvn = res["positioning_vs_narrative"]
    assert pvn["market_positioning"] == "bullish"
    assert pvn["management_narrative"] == "bullish"
    assert pvn["diverges_from_narrative"] is False
    assert pvn["note"] is None


def test_estimate_revision_feeds_positioning(db, monkeypatch):
    # Sell-side estimates being CUT (negative revision momentum) while
    # management guides up → independent divergence. Uses the reliable
    # fetch_consensus_signals().revision_momentum_90d source.
    import app.engines.consensus_engine as consensus_engine
    monkeypatch.setattr(market_data, "fetch_options_flow_signal", lambda sym, **k: None)
    monkeypatch.setattr(
        consensus_engine, "fetch_consensus_signals",
        lambda sym: {"revision_momentum_90d": -0.05},
    )
    with db.connect() as conn:
        _seed(conn, short_pct=8.0, insider_net=0, mgmt_tone="confident",
              guidance="raised", inst_change=0.0)
        res = _handle_cross_signal_analysis({}, symbol="TST", conn=conn)
    pvn = res["positioning_vs_narrative"]
    assert any("estimates falling" in s for s in pvn["positioning_signals"])
    # bearish estimate revision vs bullish (confident/raised) narrative → divergence
    assert pvn["market_positioning"] == "bearish"
    assert pvn["management_narrative"] == "bullish"
    assert pvn["diverges_from_narrative"] is True


def test_options_flow_absent_is_graceful(db, monkeypatch):
    monkeypatch.setattr(market_data, "fetch_options_flow_signal", lambda sym, **k: None)
    with db.connect() as conn:
        _seed(conn, short_pct=8.0, insider_net=0, mgmt_tone="neutral",
              guidance="maintained", inst_change=0.0)
        res = _handle_cross_signal_analysis({}, symbol="TST", conn=conn)
    pvn = res["positioning_vs_narrative"]
    # neutral positioning + neutral narrative → no divergence, no crash
    assert pvn["diverges_from_narrative"] is False
    assert "options_flow_label" not in res["signals_available"]
