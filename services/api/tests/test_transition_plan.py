"""Tests for the plan object and the tax-cost map.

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
    from app.data import fx_history
    for module in (plan_engine, path_engine, fx_history):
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


def test_snapshot_uses_current_market_prices_not_stale_position_values(db_engine):
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close)
            VALUES ('EMPLOYER', 'us', '2026-09-15T00:00:00+00:00', 120.0)
        """))
        conn.commit()

    snap = plan_engine.build_position_snapshot(USER)
    assert snap["ok"] is True
    assert snap["total_value"] == pytest.approx(170_000)
    employer = next(h for h in snap["holdings"] if h["symbol"] == "EMPLOYER")
    assert employer["market_value"] == pytest.approx(120_000)
    assert employer["weight"] == pytest.approx(120_000 / 170_000)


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
    assert created["plan"]["stage"] == "lab"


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
        ({}, "no_target"),
        ({"risk_point": "R99"}, "unknown_risk_point"),
        ({"weights": {"global_equity": 0.5}}, "weights_do_not_sum_to_one"),
        ({"weights": {"global_equity": 1.2, "cash": -0.2}}, "negative_weight"),
    ],
)
def test_a_target_must_be_a_real_allocation(db_engine, target, expected):
    """Either shape is accepted; neither is normalised into working.

    A researched point takes its weights from the frontier. A lab mix is the
    user's own. What is refused is a target that is neither, or one that is
    not an allocation at all.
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


def test_a_named_position_target_is_persisted_separately_from_portfolio_policy(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = plan_engine.set_target(
        USER,
        plan_id,
        {"weights": {"global_equity": 0.8, "nominal_bonds": 0.2}, "position_targets": {"EMPLOYER": 0.15}},
        "Keep the overall mix while reducing employer dependence.",
    )
    assert result["ok"] is True
    assert result["plan"]["target"]["position_targets"] == {"EMPLOYER": 0.15}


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
    lots = path_engine._open_lots(USER, ACCOUNT, ["EMPLOYER"])["lots"]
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
    soon = (path_engine._today() - timedelta(days=path_engine.US_LONG_TERM_DAYS - 20)).isoformat()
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


def test_lots_about_to_turn_long_term_stay_scoped_to_the_selected_route(db_engine):
    created = plan_engine.create_plan(USER, ACCOUNT, residence="us")
    plan_id = created["plan"]["id"]
    plan_engine.set_target(
        USER,
        plan_id,
        {
            "weights": {"global_equity": 0.8, "nominal_bonds": 0.2},
            "position_targets": {"EMPLOYER": 0.5},
        },
        "Reduce employer dependence while keeping the overall asset mix.",
    )
    soon = (path_engine._today() - timedelta(days=path_engine.US_LONG_TERM_DAYS - 20)).isoformat()
    with db_engine.connect() as conn:
        _seed_lots(conn, [
            ("employer-nearly", "EMPLOYER", 1000, 30.0, soon),
            ("unrelated-nearly", "VWRL", 200, 80.0, soon),
        ])
        conn.commit()

    result = path_engine.compute_path(USER, plan_id)

    assert result["ok"] is True
    assert [lot["lot_id"] for lot in result["lots_approaching_long_term"]] == ["employer-nearly"]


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

    from app.data import fx_history
    for module in (plan_engine, path_engine, fx_history):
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


# --- Wash sales, Section 104, costs, currency ---------------------------------
#
# Four things the path used to know about and not do. Each test below asserts
# the doing, and — where the fix has a limit — that the limit is stated rather
# than papered over.

def _plan_in(residence, risk_point="R10", currency=None):
    # A resident is taxed in their own currency. Seeding the holdings that way
    # keeps these tests on pooling and repurchase rules rather than on FX.
    if currency:
        with path_engine.get_engine().connect() as conn:
            conn.execute(
                text("UPDATE portfolio_positions SET currency = :c, local_currency = :c"),
                {"c": currency},
            )
            conn.commit()
    created = plan_engine.create_plan(USER, ACCOUNT, residence=residence)
    plan_id = created["plan"]["id"]
    plan_engine.set_target(
        USER, plan_id, {"risk_point": risk_point}, "Reducing single-name exposure."
    )
    return plan_id


def test_a_loss_sale_after_a_recent_buy_is_reported_as_disallowed(db_engine):
    """The rule the old code could detect in history and not in a proposal."""
    plan_id = _plan_in("us")
    recent = (path_engine._today() - timedelta(days=5)).isoformat()
    with db_engine.connect() as conn:
        # A losing lot, plus a purchase of the same symbol five days ago.
        _seed_lots(conn, [
            ("l1", "EMPLOYER", 900, 20.0, "2015-01-05"),
            ("l2", "EMPLOYER", 100, 150.0, recent),
        ])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id)
    assert result["ok"] is True

    wash = result["wash_sales"]
    assert wash["applies"] is True
    assert wash["regime"] == "wash_sale"
    flagged = {entry["symbol"] for entry in wash["already_disallowed"]}
    assert "EMPLOYER" in flagged, wash
    entry = next(e for e in wash["already_disallowed"] if e["symbol"] == "EMPLOYER")
    assert entry["purchases_in_window"], "the triggering purchase must be shown"
    assert entry["earliest_clean_sale_date"] == recent


def test_wash_sale_names_what_it_cannot_see(db_engine):
    """A guard that only reports what it checked is worth less than one that
    also reports what it did not."""
    plan_id = _plan_in("us")
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    wash = path_engine.compute_path(USER, plan_id)["wash_sales"]
    assert "dividend" in wash["not_checked"].lower()
    assert "outside this plan" in wash["not_checked"]


def test_no_repurchase_rule_is_invented_for_an_unmodelled_residence(db_engine):
    plan_id = _plan_in("nl", currency="EUR")
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    wash = path_engine.compute_path(USER, plan_id)["wash_sales"]
    assert wash["applies"] is False
    assert "does not model one" in wash["reason"]


def test_uk_pools_every_lot_of_a_security_to_one_cost(db_engine):
    """Section 104: two lots at different prices, one averaged gain."""
    lots = [
        {"symbol": "X", "lot_id": "a", "account_id": ACCOUNT, "quantity": 100,
         "cost_basis": 1000.0, "market_value": 3000.0, "unrealised_gain": 2000.0,
         "cost_per_share": 10.0, "market_price": 30.0, "term": "long",
         "acquired": "2015-01-01", "days_to_long_term": None, "held_days": 3000},
        {"symbol": "X", "lot_id": "b", "account_id": ACCOUNT, "quantity": 100,
         "cost_basis": 5000.0, "market_value": 3000.0, "unrealised_gain": -2000.0,
         "cost_per_share": 50.0, "market_price": 30.0, "term": "short",
         "acquired": "2026-01-01", "days_to_long_term": 100, "held_days": 200},
    ]
    pooled = path_engine._pool_section_104(lots)
    assert len(pooled) == 1
    entry = pooled[0]
    assert entry["quantity"] == 200
    assert entry["cost_basis"] == 6000.0
    assert entry["market_value"] == 6000.0
    assert entry["unrealised_gain"] == 0.0
    assert entry["cost_per_share"] == 30.0
    # No lot identity and no term survive the pool, because neither exists.
    assert entry["lot_id"] is None
    assert entry["term"] is None
    assert entry["pooled"] is True


def test_uk_route_cannot_cherry_pick_lots_of_one_security(db_engine):
    """The behavioural consequence: the cheap lot cannot be sold on its own."""
    plan_id = _plan_in("uk", currency="GBP")
    with db_engine.connect() as conn:
        _seed_lots(conn, [
            ("l1", "EMPLOYER", 500, 5.0, "2015-01-05"),    # huge gain
            ("l2", "EMPLOYER", 500, 95.0, "2015-06-05"),   # small gain
        ])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id)
    assert result["ok"] is True
    route = result["routes"][0]
    assert route["cost_basis_method"] == "section_104_pool"
    sold = [s for step in route["steps"] for s in step["sales"]
            if s["symbol"] == "EMPLOYER"]
    assert sold, "the concentrated holding must be part of the route"
    # Pooled cost is (500*5 + 500*95)/1000 = 50. Every pound of proceeds
    # therefore carries the same 50% gain, whatever is sold.
    for sale in sold:
        assert sale["realised_gain"] == pytest.approx(sale["proceeds"] * 0.5, rel=1e-6)
        assert sale["lot_id"] is None


def test_uk_route_reports_a_real_tax_number(db_engine):
    """The UK estimator answers under a different key; reading only the US one
    reported zero tax and called it fully estimated."""
    plan_id = _plan_in("uk", currency="GBP")
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id)
    route = next(r for r in result["routes"] if r["years"] == 1)
    assert route["tax_fully_estimated"] is True

    # Asserting "> 0" would pass on the US brackets too. The number has to be
    # the UK one: gains less the £3,000 annual exempt amount, at 20%.
    gains = route["total_realised_gain"]
    assert route["total_estimated_tax"] == pytest.approx(
        max(0.0, gains - 3000) * 0.20, abs=0.01
    ), "a UK plan must be taxed under UK rules, not defaulted US brackets"


def test_uk_states_the_matching_rules_it_does_not_apply(db_engine):
    flags = path_engine._cross_border_flags("uk", [{"currency": "GBP"}])
    s104 = next(f for f in flags if f["regime"] == "section_104_pooling")
    assert s104["applied"] is True
    assert "30-day matching" in s104["not_applied"] or "30 days" in s104["not_applied"]


def test_costs_come_off_the_proceeds_and_recur_per_step(db_engine):
    plan_id = _plan_in("us")
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    result = path_engine.compute_path(USER, plan_id, cost_bps=25.0)
    assert result["ok"] is True
    one_year = next(r for r in result["routes"] if r["years"] == 1)
    three_year = next(r for r in result["routes"] if r["years"] == 3)

    assert one_year["total_transaction_cost"] == pytest.approx(
        one_year["total_proceeds"] * 0.0025, abs=0.01
    )
    assert one_year["total_net_proceeds"] < one_year["total_proceeds"]
    # Staging does not make trading free: the same exposure sold over three
    # years is sold three times.
    assert three_year["steps"][0]["transaction_cost"] > 0
    assert len([s for s in three_year["steps"] if s["transaction_cost"] > 0]) == 3
    assert result["cost_assumption"]["bps"] == 25.0
    assert "assumption" in result["cost_assumption"]["note"]
    assert "stamp duty" in result["cost_assumption"]["excluded"]


def test_a_route_reports_tax_and_trading_together(db_engine):
    plan_id = _plan_in("us")
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    route = path_engine.compute_path(USER, plan_id)["routes"][0]
    assert route["total_cost_of_route"] == pytest.approx(
        route["total_estimated_tax"] + route["total_transaction_cost"], abs=0.01
    )


def test_a_foreign_lot_converts_at_both_ends(db_engine, monkeypatch):
    """Bought at 1.20, worth 1.50 today: the currency move is inside the gain."""
    rates = {date(2015, 1, 5): 1.20}

    from app.data import fx_history
    monkeypatch.setattr(fx_history, "ensure_pair", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(
        fx_history, "rate_on", lambda base, quote, on: rates.get(on, 1.50)
    )
    with db_engine.connect() as conn:
        conn.execute(text(
            "UPDATE portfolio_positions SET currency = 'GBP', local_currency = 'GBP' "
            "WHERE symbol = 'EMPLOYER'"
        ))
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()

    opened = path_engine._open_lots(USER, ACCOUNT, ["EMPLOYER"], "USD")
    assert opened["unconvertible"] == []
    lot = opened["lots"][0]
    assert lot["fx_converted"] is True
    assert lot["cost_basis"] == pytest.approx(1000 * 20.0 * 1.20)
    assert lot["market_value"] == pytest.approx(1000 * 100.0 * 1.50)
    # The native gain is 80k; the dollar gain is larger because sterling rose.
    assert lot["native_unrealised_gain"] == pytest.approx(80_000.0)
    assert lot["unrealised_gain"] == pytest.approx(150_000.0 - 24_000.0)


def test_a_lot_without_a_purchase_date_rate_is_excluded_not_guessed(db_engine, monkeypatch):
    """The failure that matters: a half-converted gain looks right and is not."""
    from app.data import fx_history
    monkeypatch.setattr(fx_history, "ensure_pair", lambda *a, **k: {"ok": False})
    monkeypatch.setattr(
        fx_history,
        "rate_on",
        lambda base, quote, on: None if on < date(2020, 1, 1) else 1.50,
    )
    with db_engine.connect() as conn:
        conn.execute(text(
            "UPDATE portfolio_positions SET currency = 'GBP', local_currency = 'GBP' "
            "WHERE symbol = 'EMPLOYER'"
        ))
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()

    opened = path_engine._open_lots(USER, ACCOUNT, ["EMPLOYER"], "USD")
    assert opened["lots"] == []
    excluded = opened["unconvertible"][0]
    assert excluded["symbol"] == "EMPLOYER"
    assert excluded["native_currency"] == "GBP"
    assert excluded["reason"] == "no_fx_rate_for_acquisition_date"


def test_a_same_currency_lot_is_untouched(db_engine):
    with db_engine.connect() as conn:
        _seed_lots(conn, [("l1", "EMPLOYER", 1000, 20.0, "2015-01-05")])
        conn.commit()
    lot = path_engine._open_lots(USER, ACCOUNT, ["EMPLOYER"], "USD")["lots"][0]
    assert lot["fx_converted"] is False
    assert lot["unrealised_gain"] == pytest.approx(80_000.0)


def test_residence_picks_the_tax_currency():
    assert path_engine._tax_currency("uk") == "GBP"
    assert path_engine._tax_currency("nl") == "EUR"
    assert path_engine._tax_currency("us") == "USD"
    # An unmapped residence falls back rather than crashing, and the fallback
    # is stated in the response so it is not silent.
    assert path_engine._tax_currency("zz") == "USD"
    assert path_engine._tax_currency(None) == "USD"
