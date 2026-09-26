"""Register items 35, 37 and 38 (Plan tab review, 2026-09-07): the snapshot
names what it left out, the overlay speaks in the customer's voice, and the
Sharpe note says which rate it used for a non-euro book."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.lab import backtest as BT
from app.engines.lab import overlay as OV


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.transition.plan.get_engine", lambda: eng, raising=False)
    return eng


def test_snapshot_names_unpriced_holdings_instead_of_dropping_them_silently(db_engine):
    from app.engines.transition import plan as P
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_price REAL, mkt_value REAL, currency TEXT)"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency) VALUES ('u', 'a', 'NVDA', 10, 100, 230, 2300, 'USD')"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency) VALUES ('u', 'a', 'RYCEY', 50, NULL, NULL, NULL, 'USD')"))
    snap = P.build_position_snapshot("u")
    assert snap["ok"] and snap["total_value"] == 2300 and snap["holding_count"] == 1
    assert snap["unpriced"] == [{"symbol": "RYCEY", "quantity": 50.0}]


def test_overlay_headline_has_no_ledger_vocabulary():
    status = OV.describe_overlay()["status"] if hasattr(OV, "describe_overlay") else None
    src = open(OV.__file__).read()
    i = src.index('"headline": (')
    block = src[i:i + 400].lower()
    for w in ("the fund", "admitted", "dose is"):
        assert w not in block, w
    assert "optional" in block


def test_sharpe_note_names_the_rate_for_a_dollar_book():
    notes_usd = BT._notes("ok", 120, {"label": "Cash", "first_month": "2016-01"}, [], {}, book_currency="USD")
    notes_eur = BT._notes("ok", 120, {"label": "Cash", "first_month": "2016-01"}, [], {}, book_currency="EUR")
    usd = next(n for n in notes_usd if n.startswith("Sharpe"))
    eur = next(n for n in notes_eur if n.startswith("Sharpe"))
    assert "USD book" in usd and "not computed" in usd and "euro overnight" in usd
    assert "book" not in eur and "euro overnight" in eur


# --- Item 34: single names the plan can act on ---------------------------------

def test_gap_with_a_single_name_limit_reduces_the_name_first_then_measures_the_classes():
    from app.engines.transition import path as PATH
    position = {"total_value": 100_000.0, "holdings": [
        {"symbol": "NVDA", "market_value": 29_000.0},
        {"symbol": "META", "market_value": 23_000.0},
        {"symbol": "VTI", "market_value": 48_000.0},
    ]}
    classification = {"classified": {"NVDA": "global_equity", "META": "global_equity", "VTI": "global_equity"}, "unclassified": []}
    # Without a limit, a target of all-equity is "already there".
    plain = PATH.compute_gap(position, {"global_equity": 1.0}, classification)
    assert plain["ok"] and plain["reduce"] == [] and plain["name_reductions"] == []
    # With a 10% limit counting VTI's look-through of NVDA (2%), NVDA comes down to 8% direct.
    gap = PATH.compute_gap(position, {"global_equity": 1.0}, classification,
                           single_name_limit=0.10, pooled_symbols={"VTI"}, lookthrough={"NVDA": 0.02})
    names = {r["symbol"]: r for r in gap["name_reductions"]}
    assert set(names) == {"NVDA", "META"}
    assert names["NVDA"]["delta_value"] == pytest.approx(-21_000.0)      # 29% + 2% via funds -> 8% direct
    assert names["META"]["delta_value"] == pytest.approx(-13_000.0)      # 23% -> 10%
    assert names["NVDA"]["asset_class"] == "name:NVDA" and names["NVDA"]["class_of"] == "global_equity"
    # The classes are measured on the book after the names came down: equity is
    # 66% of a 100% target, so the proceeds have somewhere to go.
    equity = next(l for l in gap["legs"] if l["asset_class"] == "global_equity")
    assert equity["current_value"] == pytest.approx(66_000.0) and equity["delta_value"] == pytest.approx(34_000.0)
    assert [r["symbol"] for r in gap["reduce"]] == ["NVDA", "META"]        # names first, no class reduce


def test_exact_position_target_changes_only_the_named_holding():
    from app.engines.transition import path as PATH
    position = {"total_value": 100_000.0, "holdings": [
        {"symbol": "META", "market_value": 26_000.0},
        {"symbol": "TSM", "market_value": 18_000.0},
        {"symbol": "AAPL", "market_value": 17_000.0},
        {"symbol": "VTI", "market_value": 39_000.0},
    ]}
    classification = {"classified": {s: "global_equity" for s in ("META", "TSM", "AAPL", "VTI")}, "unclassified": []}
    gap = PATH.compute_gap(
        position,
        {"global_equity": 1.0},
        classification,
        position_targets={"META": 0.15},
        pooled_symbols={"VTI"},
    )
    assert [leg["symbol"] for leg in gap["name_reductions"]] == ["META"]
    assert gap["name_reductions"][0]["kind"] == "position_target"
    assert gap["name_reductions"][0]["delta_value"] == pytest.approx(-11_000.0)
    assert gap["position_targets"] == {"META": 0.15}


def test_a_lot_sits_in_exactly_one_pool_so_a_name_is_never_sold_twice():
    from app.engines.transition import path as PATH
    lots = [{"symbol": "NVDA", "lot_id": 1}, {"symbol": "NVDA", "lot_id": 2}, {"symbol": "META", "lot_id": 3}, {"symbol": "VTI", "lot_id": 4}]
    classified = {"NVDA": "global_equity", "META": "global_equity", "VTI": "global_equity"}
    pools = PATH.split_name_pools(lots, [{"symbol": "NVDA", "asset_class": "name:NVDA"}], classified)
    assert {l["lot_id"] for l in pools["name:NVDA"]} == {1, 2}
    assert {l["lot_id"] for l in pools["global_equity"]} == {3, 4}
    assert sum(len(v) for v in pools.values()) == len(lots)


def test_policy_stores_and_prints_the_single_name_limit(db_engine, monkeypatch):
    from app.engines.transition import ips as IPS, plan as P
    monkeypatch.setattr("app.engines.transition.ips.get_engine", lambda: db_engine, raising=False)
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_price REAL, mkt_value REAL, currency TEXT)"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency) VALUES ('u', 'a', 'NVDA', 10, 100, 230, 2300, 'USD')"))
    created = P.create_plan("u", name="p")
    assert created["ok"], created
    pid = created["plan"]["id"] if "plan" in created else created["plan_id"]
    assert P.set_target("u", pid, {"weights": {"global_equity": 1.0}}, "because it is mine")["ok"]
    out = IPS.commit_ips("u", pid, "because it is mine", drift_band_pct=5, single_name_limit_pct=10)
    assert out["ok"], out
    assert IPS.commit_ips("u", pid, "x" * 20, single_name_limit_pct=80)["error"] == "single_name_limit_out_of_range"
    current = IPS.get_ips("u", pid)["current"]
    assert current["single_name_limit_pct"] == 10
    md = IPS.render_markdown("u", pid)
    text_md = md["markdown"] if isinstance(md, dict) else md
    assert "No single company above 10% of the portfolio" in text_md


def test_seed_lists_what_each_class_is_made_of_and_names_over_the_limit(db_engine, monkeypatch):
    from app.engines.transition import position as POS, today as T
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_price REAL, mkt_value REAL, currency TEXT)"))
        c.execute(text("DELETE FROM market_price_daily WHERE symbol IN ('NVDA', 'META', 'VTI')"))
        for sym, val in (("NVDA", 29000), ("META", 23000), ("VTI", 48000)):
            c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency) VALUES ('u', 'a', :s, :v, 1, 1, :v, 'USD')"), {"s": sym, "v": val})
    monkeypatch.setattr(POS.path_engine, "classify_holdings", lambda syms: {"classified": {s: "global_equity" for s in syms}, "unclassified": []})
    monkeypatch.setattr(POS, "_pooled_lookup", lambda syms: {"VTI"})
    seed = POS.seed_weights("u")
    assert seed["ok"] and seed["weights"] == {"global_equity": 1.0}
    assert [r["symbol"] for r in seed["lines"]["global_equity"]] == ["VTI", "NVDA", "META"]
    over = T.names_over_limit("u", 10)
    assert [(n["symbol"], round(n["weight"], 2)) for n in over] == [("NVDA", 0.29), ("META", 0.23)]  # VTI is a fund
    assert T.names_over_limit("u", 30) == []
