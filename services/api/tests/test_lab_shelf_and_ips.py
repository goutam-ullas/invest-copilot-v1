"""Tests for the shelf, the century horizon, and the policy statement.

Three properties matter most here. The shelf must make saving cheap and
reversible so the explore loop can run more than once. The century horizon
must be honest that it is a proxy and name what it cannot see. And the
policy statement must keep every version it replaced, because a policy
that changed twice says something a single current row cannot.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.lab import horizon, shelf
from app.engines.transition import ips as ips_engine, plan as plan_engine
from app.migrations.runner import run_migrations

USER = "user-1"
ACCOUNT = "acct-1"


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'shelf.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, "
            "mkt_price, mkt_value, currency) VALUES (:a,'ACME',:u,100,10,20,2000,'USD')"
        ), {"a": ACCOUNT, "u": USER})
        conn.commit()
    for module in (shelf, plan_engine, ips_engine):
        monkeypatch.setattr(module, "get_engine", lambda: eng)
    return eng


# --- The shelf ----------------------------------------------------------------

def test_a_saved_mix_comes_back(db_engine):
    result = shelf.save_mix(USER, "Heavy gold", {"global_equity": 0.6, "gold": 0.4})
    assert result["ok"] is True
    assert result["mixes"][0]["label"] == "Heavy gold"
    assert result["mixes"][0]["weights"] == {"global_equity": 0.6, "gold": 0.4}


def test_the_shelf_is_scoped_to_its_owner(db_engine):
    shelf.save_mix(USER, "Mine", {"cash": 1.0})
    assert shelf.list_mixes("someone-else")["mixes"] == []


def test_a_mix_that_is_not_an_allocation_is_refused(db_engine):
    assert shelf.save_mix(USER, "Broken", {"cash": 0.5})["error"] == "weights_do_not_sum_to_one"
    assert shelf.save_mix(USER, "Empty", {})["error"] == "no_weights"


def test_removing_archives_rather_than_deletes(db_engine):
    saved = shelf.save_mix(USER, "Temporary", {"cash": 1.0})
    mix_id = saved["mixes"][0]["id"]
    assert shelf.remove_mix(USER, mix_id)["mixes"] == []
    with db_engine.connect() as conn:
        row = conn.execute(text("SELECT archived_at FROM lab_mix WHERE id = :i"), {"i": mix_id}).first()
    assert row[0] is not None


def test_the_shelf_has_a_ceiling(db_engine, monkeypatch):
    monkeypatch.setattr(shelf, "MAX_SAVED", 2)
    shelf.save_mix(USER, "One", {"cash": 1.0})
    shelf.save_mix(USER, "Two", {"cash": 1.0})
    assert shelf.save_mix(USER, "Three", {"cash": 1.0})["error"] == "shelf_full"


# --- The century horizon ------------------------------------------------------

def test_the_proxy_collapses_every_equity_flavour_into_one_leg():
    proxy = horizon.to_century_proxy({
        "global_equity": 0.3, "us_equity": 0.2, "em_equity": 0.1, "cash": 0.4,
    })
    assert proxy["legs"] == {"equity": pytest.approx(0.6), "bill": pytest.approx(0.4)}


def test_gold_and_commodities_no_longer_hide_inside_the_bill_leg():
    """They used to, on the mistaken grounds that no series reached back.

    AQR's commodity series runs from 1877 and gold is investable from 1971, so
    folding them into bills erased two real assets — and made a mix that was a
    fifth gold read identically to one that was a fifth cash.
    """
    proxy = horizon.to_century_proxy({"global_equity": 0.5, "gold": 0.2, "commodities": 0.1, "cash": 0.2})
    assert proxy["legs"]["gold"] == pytest.approx(0.2)
    assert proxy["legs"]["commodities"] == pytest.approx(0.1)
    assert proxy["legs"]["bill"] == pytest.approx(0.2)


def test_an_unmapped_asset_stops_the_proxy_rather_than_being_dropped():
    result = horizon.century_view({"global_equity": 0.5, "tulips": 0.5})
    assert result["ok"] is False
    assert result["error"] == "unmapped_assets"


def test_the_collapse_is_named_when_it_actually_erases_something(monkeypatch, tmp_path):
    """Silently flattening the distinctions someone came to explore is the trap.

    Fewer things collapse now that gold and commodities have their own legs —
    but cash and managed futures still share bills, and that still has to say
    so.
    """
    eng = create_engine(f"sqlite:///{tmp_path / 'century.db'}")
    run_migrations(engine=eng)
    import app.engines.century.returns as century_returns
    with eng.connect() as conn:
        for year in range(1900, 1960):
            for country, cls, value in (
                ("USA", "equity", 0.07), ("USA", "bond_long", 0.03), ("USA", "bill", 0.01),
            ):
                conn.execute(text(
                    "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                    "nominal_return, real_return, source, source_vintage) "
                    "VALUES (:co, :y, :c, :v, :v, 't', 'v0')"
                ), {"co": country, "y": year, "c": cls, "v": value})
        conn.commit()
    monkeypatch.setattr(century_returns, "get_engine", lambda: eng)

    result = horizon.century_view({
        "us_equity": 0.5, "managed_futures": 0.2, "cash": 0.3,
    })
    assert result["ok"] is True
    assert {c["leg"] for c in result["collapsed"]} == {"bill"}
    collapsed = result["collapsed"][0]["collapsed"]
    assert "Managed futures" in collapsed and "Cash" in collapsed


# --- The policy statement -----------------------------------------------------

def _plan_with_lab_target(weights=None):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    plan_engine.set_target(
        USER, plan_id,
        {"weights": weights or {"global_equity": 0.6, "nominal_bonds": 0.4}, "label": "My mix"},
        "Reducing single-name exposure over three years.",
    )
    return plan_id


def test_a_lab_mix_can_be_the_target_and_is_recorded_as_the_users(db_engine):
    """A hand-built mix is not the research's, and the record must not say it is."""
    plan_id = _plan_with_lab_target()
    target = plan_engine.get_plan(USER, plan_id)["plan"]["target"]
    assert target["source"] == "lab_mix"
    assert target["vocabulary"] == "lab_assets"
    assert target["risk_point"] is None
    assert target["equity_share"] == pytest.approx(0.6)


def test_a_researched_point_is_recorded_as_the_researchs(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    plan_engine.set_target(USER, plan_id, {"risk_point": "R10"}, "Balanced suits my horizon.")
    target = plan_engine.get_plan(USER, plan_id)["plan"]["target"]
    assert target["source"] == "researched_point"
    assert target["risk_point"] == "R10"
    assert target["name"] == "Balanced"


def test_a_target_with_neither_shape_is_refused(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    assert plan_engine.set_target(USER, plan_id, {}, "a reason long enough")["error"] == "no_target"


def test_an_ips_needs_a_target_first(db_engine):
    plan_id = plan_engine.create_plan(USER, ACCOUNT)["plan"]["id"]
    result = ips_engine.commit_ips(USER, plan_id, "A perfectly good reason here.")
    assert result["error"] == "target_not_set"


def test_an_ips_needs_a_reason(db_engine):
    plan_id = _plan_with_lab_target()
    assert ips_engine.commit_ips(USER, plan_id, "  ")["error"] == "rationale_required"


def test_committing_keeps_the_version_it_replaced(db_engine):
    """A policy that changed twice says something one current row cannot."""
    plan_id = _plan_with_lab_target()
    ips_engine.commit_ips(USER, plan_id, "First reason, written in March.", drift_band_pct=5)
    second = ips_engine.commit_ips(USER, plan_id, "Changed my mind in September.", drift_band_pct=8)

    assert second["current"]["version"] == 2
    assert second["current"]["rationale"].startswith("Changed my mind")
    assert second["current"]["superseded_at"] is None
    assert len(second["history"]) == 1
    assert second["history"][0]["version"] == 1
    assert second["history"][0]["superseded_at"] is not None


def test_unrelated_decisions_remain_active_and_version_independently(db_engine):
    plan_id = _plan_with_lab_target()
    growth = {"decision_scope": {"candidate_id": "cluster:high-growth", "title": "High Growth"}}
    meta = {"decision_scope": {"candidate_id": "single:META", "title": "META"}}

    first_growth = ips_engine.commit_ips(
        USER, plan_id, "Keep growth exposure intentional.",
        revisit=["Growth exposure rises above the recorded limit."], evidence=growth,
    )
    meta_saved = ips_engine.commit_ips(
        USER, plan_id, "Reduce dependence on one company.",
        revisit=["META rises above the recorded limit."], evidence=meta,
    )
    revised_growth = ips_engine.commit_ips(
        USER, plan_id, "Keep a smaller growth exposure intentional.",
        revisit=["Growth exposure rises above the new limit."], evidence=growth,
    )

    assert first_growth["current"]["decision_key"] == "cluster:high-growth"
    assert meta_saved["current"]["superseded_at"] is None
    assert ips_engine.get_ips(USER, plan_id, decision_key="single:META")["current"]["superseded_at"] is None
    assert revised_growth["current"]["decision_key"] == "cluster:high-growth"
    assert len(revised_growth["history"]) == 1


def test_status_updates_target_the_selected_decision_and_append_history(db_engine):
    plan_id = _plan_with_lab_target()
    growth = ips_engine.commit_ips(
        USER, plan_id, "Keep growth exposure intentional.",
        revisit=["Review growth exposure."],
        evidence={"decision_scope": {"candidate_id": "cluster:high-growth"}},
    )
    meta = ips_engine.commit_ips(
        USER, plan_id, "Reduce dependence on one company.",
        revisit=["Review META exposure."],
        evidence={"decision_scope": {"candidate_id": "single:META"}},
    )

    updated = ips_engine.update_decision_status(
        USER, plan_id, "quiet", note="Still holds.", decision_id=meta["current"]["id"],
    )
    untouched = ips_engine.get_ips(USER, plan_id, decision_id=growth["current"]["id"])
    assert updated["current"]["decision_key"] == "single:META"
    assert updated["current"]["status"] == "quiet"
    assert untouched["current"]["status"] == "recorded"

    with db_engine.connect() as conn:
        events = conn.execute(text(
            "SELECT event_type, note FROM transition_decision_events "
            "WHERE decision_id = :id ORDER BY id"
        ), {"id": meta["current"]["id"]}).fetchall()
    assert [row[0] for row in events] == ["recorded", "reviewed"]
    assert events[-1][1] == "Still holds."


def test_a_decision_record_can_be_revisited_and_resolved(db_engine):
    plan_id = _plan_with_lab_target()
    saved = ips_engine.commit_ips(
        USER,
        plan_id,
        "I want less dependence on one company.",
        revisit=["The position grows back above my limit."],
    )
    assert saved["current"]["status"] == "recorded"

    revisited = ips_engine.update_decision_status(USER, plan_id, "revisited")
    assert revisited["current"]["status"] == "revisited"
    assert revisited["current"]["revisited_at"] is not None

    quiet = ips_engine.update_decision_status(USER, plan_id, "quiet", note="It still holds.")
    assert quiet["current"]["status"] == "quiet"
    assert quiet["current"]["revisited_at"] is not None
    assert quiet["current"]["resolution_note"] == "It still holds."

    resolved = ips_engine.update_decision_status(
        USER,
        plan_id,
        "resolved",
        outcome="revised",
        note="The facts changed, so I wrote a new target.",
    )
    assert resolved["current"]["resolved_outcome"] == "revised"
    assert resolved["current"]["resolution_note"].startswith("The facts changed")
    assert resolved["current"]["resolved_at"] is not None


def test_a_resolved_record_needs_an_outcome(db_engine):
    plan_id = _plan_with_lab_target()
    ips_engine.commit_ips(USER, plan_id, "I want a durable decision record.")
    assert ips_engine.update_decision_status(USER, plan_id, "resolved")["error"] == "resolution_outcome_required"


def test_the_drift_band_and_cadence_are_validated(db_engine):
    plan_id = _plan_with_lab_target()
    assert ips_engine.commit_ips(USER, plan_id, "A reason here.", drift_band_pct=90)["error"] == "drift_band_out_of_range"
    assert ips_engine.commit_ips(USER, plan_id, "A reason here.", review_cadence="hourly")["error"] == "unknown_cadence"


def test_the_draft_restates_rather_than_proposes(db_engine):
    """It fills in what the user already chose and leaves the rest empty."""
    plan_id = _plan_with_lab_target()
    draft = ips_engine.draft_ips(USER, plan_id)
    assert draft["drift_band_pct"] is None
    assert draft["review_cadence"] is None
    filled = {s["key"]: s["filled"] for s in draft["sections"]}
    assert filled["holdings"] is True and filled["why"] is True
    assert filled["rebalancing"] is False and filled["revisit"] is False


def test_ips_output_passes_the_advice_perimeter(db_engine):
    plan_id = _plan_with_lab_target()
    ips_engine.commit_ips(USER, plan_id, "Because my income already depends on tech.")
    assert_no_recommendation(ips_engine.get_ips(USER, plan_id))
    assert_no_recommendation(ips_engine.draft_ips(USER, plan_id))


# --- Route wiring -------------------------------------------------------------

def test_the_lab_compare_route_uses_its_own_schema():
    """Two Pydantic models sharing a name in one module bind the wrong schema.

    `/lab/compare` and `/evidence/compare` both had a `CompareRequest`. Nothing
    failed at import; the lab route simply demanded the evidence route's
    `candidates` field and every real request came back 422. A uniqueness check
    is cheaper than finding that twice.
    """
    import inspect
    from app.routes import transition

    source = inspect.getsource(transition)
    names = [
        line.split("class ", 1)[1].split("(", 1)[0].strip()
        for line in source.splitlines()
        if line.startswith("class ")
    ]
    assert len(names) == len(set(names)), f"duplicate request models: {names}"


# --- The extended century horizon ---------------------------------------------

def test_the_limiting_leg_is_the_one_that_starts_latest(monkeypatch, tmp_path):
    """It is the late starter that truncates everything, not the early one.

    A mix holding gold ran from 1971 while reporting equity — which starts in
    1870 — as the constraint. The wrong culprit named is worse than none: it
    points at the holding you cannot drop instead of the one you can.
    """
    eng = create_engine(f"sqlite:///{tmp_path / 'legs.db'}")
    run_migrations(engine=eng)
    import app.engines.century.returns as century_returns

    with eng.connect() as conn:
        for year in range(1900, 1990):
            for country, cls in (("GLB", "equity"), ("USA", "bond_long"), ("USA", "bill")):
                conn.execute(text(
                    "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                    "nominal_return, real_return, source, source_vintage) "
                    "VALUES (:c, :y, :ac, 0.04, 0.02, 't', 'v0')"
                ), {"c": country, "y": year, "ac": cls})
        # Gold arrives late, as it does in reality.
        for year in range(1971, 1990):
            conn.execute(text(
                "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                "nominal_return, real_return, source, source_vintage) "
                "VALUES ('WLD', :y, 'gold', 0.06, 0.04, 't', 'v0')"
            ), {"y": year})
        conn.commit()
    monkeypatch.setattr(century_returns, "get_engine", lambda: eng)

    without = horizon.century_view({"global_equity": 0.6, "nominal_bonds": 0.4})
    assert without["window"]["observations"] == 90

    with_gold = horizon.century_view({"global_equity": 0.5, "gold": 0.2, "nominal_bonds": 0.3})
    assert with_gold["window"]["first_year"] == 1971
    assert with_gold["window"]["limited_by"] == "Gold"
    assert with_gold["window"]["limited_by_start"] == 1971


def test_an_approximated_leg_says_what_it_is_standing_in_for():
    """Silently folding emerging markets into developed equity is the trap."""
    for asset in ("em_equity", "us_small_cap", "inflation_linked", "managed_futures"):
        assert asset in horizon.APPROXIMATIONS
        assert len(horizon.APPROXIMATIONS[asset]) > 40


def test_regional_equity_maps_to_its_own_series():
    """US, ex-US and global are separate century series, not one leg."""
    assert horizon.PROXY_SERIES["us_equity"][0] == "USA"
    assert horizon.PROXY_SERIES["exus_equity"][0] == "EXUS"
    assert horizon.PROXY_SERIES["global_equity"][0] == "GLB"


def test_gold_and_commodities_are_their_own_legs_now():
    """They used to be folded into bills, which erased them entirely."""
    assert horizon.PROXY_SERIES["gold"] == ("WLD", "gold")
    assert horizon.PROXY_SERIES["commodities"] == ("WLD", "commodities")


def test_the_century_window_narrows_and_names_what_it_excludes(monkeypatch, tmp_path):
    """Same guard as the instrument horizon, and more necessary here.

    There are more decades to pick from, so a range chosen to miss the bad ones
    is both easier to construct and more flattering.
    """
    eng = create_engine(f"sqlite:///{tmp_path / 'cwin.db'}")
    run_migrations(engine=eng)
    import app.engines.century.returns as century_returns

    with eng.connect() as conn:
        for year in range(1900, 2021):
            for country, cls in (("GLB", "equity"), ("USA", "bond_long")):
                conn.execute(text(
                    "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                    "nominal_return, real_return, source, source_vintage) "
                    "VALUES (:c, :y, :ac, 0.05, 0.03, 't', 'v0')"
                ), {"c": country, "y": year, "ac": cls})
        conn.commit()
    monkeypatch.setattr(century_returns, "get_engine", lambda: eng)

    mix = {"global_equity": 0.6, "nominal_bonds": 0.4}
    full = horizon.century_view(mix)
    assert full["window"]["is_narrowed"] is False
    assert full["window"]["excludes"] == []

    narrowed = horizon.century_view(mix, first_year=1983, last_year=2007)
    assert narrowed["window"]["is_narrowed"] is True
    assert narrowed["window"]["observations"] == 25
    assert "the Depression" in narrowed["window"]["excludes"]
    assert "the 1970s stagflation" in narrowed["window"]["excludes"]
