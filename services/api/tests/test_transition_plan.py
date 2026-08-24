"""Tests for the plan object and the tax-aware path.

Most of these protect refusals rather than features. The plan must not
invent a target, the snapshot must not drift, the path must not compute
against an asset class it had to guess, and the routes must never acquire
an opinion about which one someone should take.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import path as path_engine, plan as plan_engine
from app.migrations.runner import run_migrations

USER = "user-1"
ACCOUNT = "acct-1"


def _seed_positions(conn, rows):
    for symbol, qty, avg_cost, price, currency in rows:
        conn.execute(
            text(
                "INSERT INTO portfolio_positions "
                "(account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency) "
                "VALUES (:a, :s, :u, :q, :c, :p, :v, :ccy)"
            ),
            {"a": ACCOUNT, "s": symbol, "u": USER, "q": qty, "c": avg_cost,
             "p": price, "v": qty * price, "ccy": currency},
        )


def _seed_lots(conn, rows):
    for lot_id, symbol, qty, price, trade_date in rows:
        conn.execute(
            text(
                "INSERT INTO portfolio_lots "
                "(lot_id, user_id, account_id, symbol, action, qty, price, "
                " trade_date, remaining_qty) "
                "VALUES (:l, :u, :a, :s, 'buy', :q, :p, :d, :q)"
            ),
            {"l": lot_id, "u": USER, "a": ACCOUNT, "s": symbol,
             "q": qty, "p": price, "d": trade_date},
        )


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'transition.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _seed_positions(conn, [
            ("EMPLOYER", 1000, 20.0, 100.0, "USD"),   # 100k, big gain
            ("VWRL", 200, 90.0, 100.0, "USD"),        #  20k
            ("AGGH", 300, 100.0, 100.0, "USD"),       #  30k, flat
        ])
        conn.commit()
    for module in (plan_engine, path_engine):
        monkeypatch.setattr(module, "get_engine", lambda: eng)
    monkeypatch.setattr(
        path_engine, "classify_holdings",
        lambda symbols: {
            "classified": {
                s: ("nominal_bonds" if s == "AGGH" else "global_equity") for s in symbols
            },
            "unclassified": [],
        },
    )
    return eng


# --- The position -------------------------------------------------------------

def test_snapshot_reports_concentration_as_a_fact(db_engine):
    snap = plan_engine.build_position_snapshot(USER)
    assert snap["ok"] is True
    assert snap["total_value"] == pytest.approx(150_000)
    assert snap["concentration"]["largest_symbol"] == "EMPLOYER"
    assert snap["concentration"]["largest_weight"] == pytest.approx(2 / 3)
    assert snap["concentration"]["band"] == "over_half"


def test_snapshot_refuses_an_empty_portfolio(db_engine):
    result = plan_engine.build_position_snapshot("nobody")
    assert result["ok"] is False
    assert result["error"] == "no_priced_positions"


# --- The plan -----------------------------------------------------------------

def test_a_new_plan_has_no_target(db_engine):
    """Nothing suggests an allocation. The field is empty until the user writes it."""
    created = plan_engine.create_plan(USER, ACCOUNT, residence="us")
    assert created["ok"] is True
    assert created["plan"]["target"] is None
    assert created["plan"]["rationale"] is None
    assert created["plan"]["stage"] == "frontier"


def test_the_snapshot_is_frozen_at_creation(db_engine):
    """A plan is authored against a position; that position is part of the plan."""
    created = plan_engine.create_plan(USER, ACCOUNT)
    plan_id = created["plan"]["id"]
    with db_engine.connect() as conn:
        conn.execute(text(
            "UPDATE portfolio_positions SET mkt_value = 1.0 WHERE symbol = 'EMPLOYER'"
        ))
        conn.commit()
    reloaded = plan_engine.get_plan(USER, plan_id)
    assert reloaded["plan"]["position"]["total_value"] == pytest.approx(150_000)


def test_a_plan_is_scoped_to_its_owner(db_engine):
    created = plan_engine.create_plan(USER, ACCOUNT)
    assert plan_engine.get_plan("someone-else", created["plan"]["id"])["ok"] is False


@pytest.mark.parametrize(
    "target,expected",
    [
        ({}, "no_risk_point"),
        ({"risk_point": "R99"}, "unknown_risk_point"),
        ({"weights": {"equity": 1.0}}, "no_risk_point"),
    ],
)
def test_a_target_must_be_a_point_on_the_frontier(db_engine, target, expected):
    """Hand-tuning six sleeves is not a decision most people can make well.

    The user picks the risk point; the composition comes from the research.
    A free-form weight vector is refused rather than accepted and evaluated,
    because accepting it would quietly turn the product into an optimiser
    with the labour outsourced to the customer.
    """
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = plan_engine.set_target(USER, plan_id, target, "because reasons here")
    assert result["error"] == expected


def test_the_sleeves_come_from_the_research_not_the_request(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = plan_engine.set_target(
        USER, plan_id,
        {"risk_point": "R10", "weights": {"global_equity": 1.0}},  # weights ignored
        "Reducing single-name exposure over time.",
    )
    assert result["ok"] is True
    weights = result["plan"]["target"]["weights"]
    assert result["plan"]["target"]["risk_point"] == "R10"
    assert weights["global_equity"] == pytest.approx(0.5409, abs=1e-3)
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-6)


def test_a_target_without_a_reason_is_refused(db_engine):
    """The reason is the thing being captured, not a nicety."""
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = plan_engine.set_target(USER, plan_id, {"risk_point": "R16"}, "  ")
    assert result["ok"] is False
    assert result["error"] == "rationale_required"


def test_an_authored_target_is_recorded_as_the_users(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = plan_engine.set_target(
        USER, plan_id, {"risk_point": "R10"},
        "I want to stop depending on one employer for both salary and savings.",
    )
    assert result["ok"] is True
    assert result["plan"]["target"]["authored_by"] == "user"
    assert result["plan"]["stage"] == "target"
    assert "one employer" in result["plan"]["rationale"]


def test_there_is_no_path_stage_without_a_target(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = plan_engine.advance_stage(USER, plan_id, "path")
    assert result["ok"] is False
    assert result["error"] == "target_not_set"


# --- The path -----------------------------------------------------------------

def _plan_with_target(risk_point="R10", rationale="Reducing single-name exposure over time."):
    created = plan_engine.create_plan(USER, ACCOUNT, residence="us")
    plan_id = created["plan"]["id"]
    plan_engine.set_target(USER, plan_id, {"risk_point": risk_point}, rationale)
    return plan_id


def test_the_gap_is_measured_against_the_authored_target(db_engine):
    plan_id = _plan_with_target()
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id)
    assert result["ok"] is True
    equity = next(l for l in result["gap"]["legs"] if l["asset_class"] == "global_equity")
    assert equity["current_weight"] == pytest.approx(120_000 / 150_000)
    # R10 holds 54.09% global equity — from the research, not from the request.
    assert equity["target_weight"] == pytest.approx(0.5409, abs=1e-3)
    assert equity["delta_value"] < 0


def test_an_unclassified_holding_stops_the_computation(db_engine, monkeypatch):
    """Guessing an asset class would compute the wrong path with full confidence."""
    plan_id = _plan_with_target()
    monkeypatch.setattr(
        path_engine, "classify_holdings",
        lambda symbols: {"classified": {}, "unclassified": sorted(symbols)},
    )
    result = path_engine.compute_path(USER, plan_id)
    assert result["ok"] is False
    assert result["error"] == "unclassified_holdings"
    assert "EMPLOYER" in result["symbols"]


def test_without_lot_history_the_gap_is_still_returned(db_engine):
    """Say what is knowable, and name what is missing, rather than failing blank."""
    plan_id = _plan_with_target()
    result = path_engine.compute_path(USER, plan_id)
    assert result["ok"] is False
    assert result["error"] == "no_lot_history"
    assert result["gap"]["ok"] is True


def test_staging_does_not_change_the_total_gain_realised(db_engine):
    """Spreading a sale over years changes *when* gain lands, never how much.

    An earlier version tracked only whether a lot was fully consumed, so a
    part-sold lot returned at full size the next year. Staged routes then kept
    re-selling the cheapest lots and reported *less* total gain than selling
    everything at once — an error in the direction that flatters the product.
    """
    plan_id = _plan_with_target(risk_point="R08")
    with db_engine.connect() as conn:
        _seed_lots(conn, [
            ("cheap", "EMPLOYER", 500, 90.0, "2015-01-05"),   # small gain
            ("dear", "EMPLOYER", 500, 10.0, "2015-01-05"),    # large gain
        ])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id, stage_options=(1, 2, 3))
    totals = [route["total_realised_gain"] for route in result["routes"]]
    assert totals[0] == pytest.approx(totals[1], rel=0.02), totals
    assert totals[0] == pytest.approx(totals[2], rel=0.02), totals


def test_a_lot_cannot_be_sold_twice(db_engine):
    """Proceeds drawn across every year cannot exceed what the lots hold."""
    pool = path_engine._make_pool([
        {"lot_id": "only", "symbol": "X", "account_id": ACCOUNT, "quantity": 100,
         "cost_per_share": 10.0, "market_price": 100.0, "market_value": 10_000.0,
         "cost_basis": 1_000.0, "unrealised_gain": 9_000.0, "acquired": "2015-01-01",
         "held_days": 3000, "term": "long", "days_to_long_term": None},
    ])
    first = path_engine._select_lots_for_reduction(pool, 6_000.0)
    second = path_engine._select_lots_for_reduction(pool, 6_000.0)
    assert first["proceeds"] == pytest.approx(6_000.0)
    assert second["proceeds"] == pytest.approx(4_000.0)
    assert second["shortfall"] == pytest.approx(2_000.0)
    assert first["realised_gain"] + second["realised_gain"] == pytest.approx(9_000.0)


def test_a_position_without_a_unit_price_still_yields_lots(db_engine):
    """CSV imports and the demo seeder carry value and quantity, not price.

    Requiring `mkt_price` silently dropped every lot for those users and then
    reported it as missing purchase history — a wrong diagnosis pointing at a
    fix that would not have helped.
    """
    with db_engine.connect() as conn:
        conn.execute(text(
            "UPDATE portfolio_positions SET mkt_price = NULL WHERE symbol = 'EMPLOYER'"
        ))
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    lots = path_engine._open_lots(USER, ACCOUNT, ["EMPLOYER"])
    assert len(lots) == 1
    # 100_000 of value over 1000 shares is exactly 100 a share.
    assert lots[0]["market_price"] == pytest.approx(100.0)
    assert lots[0]["unrealised_gain"] == pytest.approx(80_000.0)


def test_lots_are_ordered_so_each_dollar_carries_the_least_gain(db_engine):
    lots = [
        {"lot_id": "big-gain", "symbol": "X", "account_id": ACCOUNT, "quantity": 100,
         "cost_per_share": 10.0, "market_price": 100.0, "market_value": 10_000.0,
         "cost_basis": 1_000.0, "unrealised_gain": 9_000.0, "acquired": "2015-01-01",
         "held_days": 3000, "term": "long", "days_to_long_term": None},
        {"lot_id": "at-a-loss", "symbol": "X", "account_id": ACCOUNT, "quantity": 100,
         "cost_per_share": 120.0, "market_price": 100.0, "market_value": 10_000.0,
         "cost_basis": 12_000.0, "unrealised_gain": -2_000.0, "acquired": "2023-01-01",
         "held_days": 600, "term": "long", "days_to_long_term": None},
    ]
    picked = path_engine._select_lots_for_reduction(path_engine._make_pool(lots), 10_000.0)
    assert [s["lot_id"] for s in picked["selected"]] == ["at-a-loss"]
    assert picked["realised_gain"] == pytest.approx(-2_000.0)


def test_routes_are_offered_side_by_side_and_unranked(db_engine):
    plan_id = _plan_with_target()
    with db_engine.connect() as conn:
        _seed_lots(conn, [
            ("l1", "EMPLOYER", 600, 20.0, "2015-01-05"),
            ("l2", "EMPLOYER", 400, 60.0, "2024-01-05"),
        ])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id, stage_options=(1, 3))
    assert result["ok"] is True
    assert [r["years"] for r in result["routes"]] == [1, 3]
    for route in result["routes"]:
        assert "recommended" not in route
        assert "score" not in route
        assert "rank" not in route
    # The three-year route defers gain rather than avoiding it.
    assert len(result["routes"][1]["steps"]) == 3


def test_staging_leaves_the_exposure_note_honest(db_engine):
    plan_id = _plan_with_target()
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id, stage_options=(1, 3))
    assert "immediately" in result["routes"][0]["exposure_note"]
    assert "stay above your chosen target" in result["routes"][1]["exposure_note"]


def test_lots_about_to_turn_long_term_are_surfaced(db_engine):
    plan_id = _plan_with_target()
    soon = (date.today() - timedelta(days=path_engine.US_LONG_TERM_DAYS - 20)).isoformat()
    with db_engine.connect() as conn:
        _seed_lots(conn, [
            ("old", "EMPLOYER", 600, 20.0, "2015-01-05"),
            ("nearly", "EMPLOYER", 400, 30.0, soon),
        ])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id)
    crossing = result["lots_approaching_long_term"]
    assert [c["lot_id"] for c in crossing] == ["nearly"]
    assert 0 < crossing[0]["days_to_long_term"] <= 20


def test_already_at_target_says_so_rather_than_inventing_trades(tmp_path, monkeypatch):
    """A position that already matches the point needs no route.

    Six sleeves make this a narrow case — a two-asset portfolio is never at
    any point on this frontier — so the position is built to match R16 exactly
    rather than approximately.
    """
    from app.engines.frontier import spine as frontier_spine

    eng = create_engine(f"sqlite:///{tmp_path / 'at-target.db'}")
    run_migrations(engine=eng)
    sleeves = frontier_spine.get_point("R16")["point"]["sleeves"]
    holdings = {f"H_{sleeve.upper()}": (sleeve, weight)
                for sleeve, weight in sleeves.items() if weight > 0}
    with eng.connect() as conn:
        for symbol, (_, weight) in holdings.items():
            value = 100_000 * weight
            conn.execute(
                text(
                    "INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, "
                    "avg_cost, mkt_price, mkt_value, currency) "
                    "VALUES (:a, :s, :u, :q, 1.0, 1.0, :v, 'USD')"
                ),
                {"a": ACCOUNT, "s": symbol, "u": USER, "q": value, "v": value},
            )
        conn.commit()

    for module in (plan_engine, path_engine):
        monkeypatch.setattr(module, "get_engine", lambda: eng)
    monkeypatch.setattr(
        path_engine, "classify_holdings",
        lambda symbols: {
            "classified": {s: holdings[s][0] for s in symbols if s in holdings},
            "unclassified": [s for s in symbols if s not in holdings],
        },
    )

    plan_id = plan_engine.create_plan(USER, ACCOUNT, residence="us")["plan"]["id"]
    plan_engine.set_target(USER, plan_id, {"risk_point": "R16"}, "Already where I want to be.")
    result = path_engine.compute_path(USER, plan_id)

    assert result["ok"] is True
    assert result["already_at_target"] is True
    assert result["routes"] == []


# --- Cross-border and perimeter -----------------------------------------------

@pytest.mark.parametrize(
    "residence,expected",
    [("us", "pfic"), ("uk", "non_reporting_offshore_fund"), ("nl", "box_3")],
)
def test_each_residence_gets_its_own_regime_flags(residence, expected):
    flags = path_engine._cross_border_flags(residence, [{"currency": "USD"}])
    assert expected in {f["regime"] for f in flags}


def test_no_residence_asserts_no_regime(db_engine):
    assert path_engine._cross_border_flags(None, [{"currency": "USD"}]) == []


def test_mixed_currency_is_flagged(db_engine):
    flags = path_engine._cross_border_flags("us", [{"currency": "USD"}, {"currency": "EUR"}])
    assert "currency" in {f["regime"] for f in flags}


def test_path_output_passes_the_advice_perimeter(db_engine):
    plan_id = _plan_with_target()
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    assert_no_recommendation(path_engine.compute_path(USER, plan_id))
    assert_no_recommendation(plan_engine.get_plan(USER, plan_id))
