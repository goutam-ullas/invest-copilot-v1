"""What the Price Needs, release 3: the bar over time, the bar-moved card, the book."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import book as B
from app.engines.drivers.store import store_structure
from tests.test_driver_values import _total


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.examined_conviction.get_engine", lambda: eng)
    with eng.connect() as c:
        store_structure(c, "ACME", "us", _total(), status="active", identity={"ok": True}, authored_by="t")
        # Seven days of bars, then a jump; three prints.
        for day, bar in (("2026-09-01", 0.20), ("2026-09-02", 0.21), ("2026-09-03", 0.20), ("2026-09-08", 0.19), ("2026-09-12", 0.30)):
            c.execute(text("INSERT INTO driver_read_ledger (symbol, region, read_at, driver_id, driver_label, unit, price_needs, trend, spot, digest, outcome) "
                           "VALUES ('ACME', 'us', :d, 'revenue_growth', 'Revenue growth', 'pct', :p, 0.10, 100, :dg, 'pending')"), {"d": day, "p": bar, "dg": f"d{day}"})
        for pe, v in (("2025-09-30", 0.10), ("2025-12-31", 0.12), ("2026-03-31", 0.11)):
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'revenue_growth', :pe, 'quarterly', :v, 'pct', 'xbrl', 'r', 'q')"), {"pe": pe, "v": v})
        # Persisted values and sensitivities, as a consult leaves them.
        for src, h, v in (("reported", 0, 0.11), ("trend", 1, 0.10), ("price_implied", 1, 0.30)):
            c.execute(text("INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of) "
                           "VALUES ('ACME', 'us', 1, 'revenue_growth', :src, :h, :v, '{}', '2026-09-12')"), {"src": src, "h": h, "v": v})
        c.execute(text("INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of) "
                       "VALUES ('ACME', 'us', 1, 'operating_margin', 'trend', 1, 0.2, '{}', '2026-09-12')"))
        c.execute(text("INSERT INTO driver_sensitivities (symbol, region, model_version, driver_id, shock_size, shock_basis, price_up, price_down) "
                       "VALUES ('ACME', 'us', 1, 'revenue_growth', 0.05, 'x', 130, 80), ('ACME', 'us', 1, 'operating_margin', 0.05, 'x', 110, 95)"))
        c.execute(text("INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_value) VALUES ('a', 'ACME', 'u1', 10, 1, 1000)"))
        c.commit()
    return eng


def test_history_carries_the_bars_the_prints_and_the_move(db_engine):
    with db_engine.connect() as c:
        h = B.history("ACME", "revenue_growth", c)
    assert h["ok"] and [b["read_at"] for b in h["bars"]] == ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-08", "2026-09-12"]
    assert [p["value"] for p in h["prints"]] == [0.10, 0.12, 0.11] and h["first_read"] == "2026-09-01" and h["n_days"] == 5
    m = h["moved"]
    # From the last row at or before a week earlier (2026-09-03, 20%) to today (30%): +10 points, against half the prints' sd (~0.4 points).
    assert m["since"] == "2026-09-03" and m["from"] == 0.20 and m["to"] == 0.30 and m["material"] is True
    assert "never edited" in h["basis"]


def test_a_small_move_is_not_material_and_two_points_use_the_fixed_band():
    bars = [{"read_at": "2026-09-01", "price_needs": 0.20}, {"read_at": "2026-09-12", "price_needs": 0.21}]
    prints = [{"value": 0.10}, {"value": 0.12}, {"value": 0.11}]
    m = B._moved(bars, prints)
    assert m["material"] is False and m["threshold"] == pytest.approx(0.5 * 0.008165, rel=1e-2) or m["threshold"] >= 0.005
    m2 = B._moved(bars, [])
    assert m2["threshold"] == B.MIN_MOVE_ABS and m2["material"] is False
    assert B._moved(bars[:1], prints) is None


def test_the_bar_moved_card_fires_once_per_real_move_on_a_held_name(db_engine):
    with db_engine.connect() as c:
        cards, check = B.bar_moved(c, "u1")
    assert check["ran"] and len(cards) == 1
    card = cards[0]
    assert card["kind"] == "bar_moved" and card["symbol"] == "ACME"
    assert card["headline"] == "What the price needs from Revenue moved from +20.0% to +30.0% since 2026-09-03"
    assert card["detail"]["driver_id"] == "revenue_growth" and card["detail"]["spot"] == 100.0
    with db_engine.connect() as c:
        cards2, _ = B.bar_moved(c, "nobody")
    assert cards2 == []


def test_the_book_line_reads_from_persisted_values_and_the_users_own_bar(db_engine):
    from app.engines.examined_conviction import record_examined_conviction
    record_examined_conviction("u1", "ACME", stance_action="hold", reason="r", user_driver_values={"revenue_growth": 0.35})
    with db_engine.connect() as c:
        ro = B.rests_on(c, "ACME", user_id="u1")
    assert ro["driver_id"] == "revenue_growth" and ro["bar"] == 0.30 and ro["trend"] == 0.10 and ro["last_print"] == 0.11
    assert ro["state"] == "below" and ro["your_bar"] == 0.35 and ro["your_state"] == "above"
    with db_engine.connect() as c:
        anon = B.rests_on(c, "ACME")
    assert anon["your_bar"] is None and anon["your_state"] is None


def test_shared_dependencies_name_the_counterparty_two_holdings_rest_on(monkeypatch):
    monkeypatch.setattr("app.engines.drivers.cross_entity.counterparties_of",
                        lambda sym, conn=None: {"NVDA": {"MSFT": {"role": "customer"}, "META": {"role": "customer"}},
                                                "AVGO": {"META": {"role": "customer"}, "AAPL": {"role": "customer"}},
                                                "KO": {}}.get(sym, {}))
    holdings = [{"symbol": "NVDA", "weight_pct": 29.0, "structure": {"version": 1}},
                {"symbol": "AVGO", "weight_pct": 9.0, "structure": {"version": 1}},
                {"symbol": "KO", "weight_pct": 5.0, "structure": {"version": 1}},
                {"symbol": "XYZ", "weight_pct": 5.0, "structure": None}]
    out = B.shared_dependencies(None, holdings)
    assert out == [{"counterparty": "META", "symbols": ["NVDA", "AVGO"], "weight_pct": 38.0,
                    "basis": "these holdings' drivers carry claims from the same counterparty (the cross-entity table)"}]


def test_coverage_carries_the_book_and_triage_carries_the_card(db_engine, monkeypatch):
    from app.engines.drivers.coverage import conviction_coverage
    from app.engines.triage import surface
    monkeypatch.setattr("app.engines.drivers.cross_entity.counterparties_of", lambda sym, conn=None: {})
    with db_engine.connect() as c:
        cov = conviction_coverage("u1", conn=c)
        assert cov["ok"] and cov["holdings"][0]["rests_on"]["bar"] == 0.30 and cov["shared_dependencies"] == []
        today = surface(c, "u1")
    assert any(card["kind"] == "bar_moved" for card in today["cards"])
    assert any(ch["name"] == "bar_moved" and ch["ran"] for ch in today["checked"])


def test_coverage_prefers_the_current_read_over_persisted_driver_values(db_engine, monkeypatch):
    from app.engines.drivers import coverage as C
    monkeypatch.setattr("app.engines.drivers.cross_entity.counterparties_of", lambda sym, conn=None: {})
    monkeypatch.setattr(C, "_read_from_kernel", lambda conn, symbol, region, user_id: {
        "rests_on": {
            "driver_id": "fresh_driver",
            "label": "Fresh driver",
            "bar": 0.12,
            "trend": 0.10,
            "last_print": 0.11,
            "alone_unreachable": False,
            "state": "below",
            "your_bar": None,
            "your_state": None,
        },
        "read": {"as_of": "2026-09-15", "spot": 100, "trend_price": 90, "common_growth_delta": 0.02},
    })
    with db_engine.connect() as c:
        cov = C.conviction_coverage("u1", conn=c)
    assert cov["ok"]
    assert cov["holdings"][0]["rests_on"]["driver_id"] == "fresh_driver"
    assert cov["holdings"][0]["read"]["trend_price"] == 90


def test_a_move_is_measured_within_a_structure_version_and_a_rederivation_is_its_own_card(db_engine):
    with db_engine.connect() as c:
        # The jump on 2026-09-12 came with a new structure version: not a move, a re-derivation.
        c.execute(text("UPDATE driver_read_ledger SET structure_version = 1 WHERE read_at < '2026-09-12'"))
        c.execute(text("UPDATE driver_read_ledger SET structure_version = 2 WHERE read_at = '2026-09-12'"))
        c.commit()
        h = B.history("ACME", "revenue_growth", c)
        m = h["moved"]
        assert m["material"] is False and m["rederived"]["from_version"] == 1 and m["rederived"]["to_version"] == 2
        assert m["rederived"]["bar_before"] == 0.19 and m["rederived"]["bar_after"] == 0.30
        cards, _ = B.bar_moved(c, "u1")
        assert len(cards) == 1 and cards[0]["kind"] == "bar_rederived"
        assert "re-derived (v1 → v2)" in cards[0]["headline"] and "+30.0% against +19.0% on the old" in cards[0]["headline"]
        # A second day on the new version, still at 30%: no card at all.
        c.execute(text("INSERT INTO driver_read_ledger (symbol, region, read_at, driver_id, driver_label, unit, price_needs, trend, spot, digest, outcome, structure_version) "
                       "VALUES ('ACME', 'us', '2026-09-14', 'revenue_growth', 'Revenue growth', 'pct', 0.30, 0.10, 100, 'd14', 'pending', 2)"))
        c.commit()
        cards, _ = B.bar_moved(c, "u1")
        assert cards == []
