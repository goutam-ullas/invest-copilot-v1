"""A demo session must arrive with something on Today.

Each demo mints a fresh ephemeral user, so nothing scheduled can ever have
produced occasions for it. Without seeding them the surface greets every
visitor with "nothing needs you" — true of an account thirty seconds old, and a
poor advertisement for the thing it exists to demonstrate.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import demo_seeder as DS
from app.engines import occasions as OC


@pytest.fixture
def eng(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path}/t.db")
    run_migrations(engine=e)
    return e


def test_the_demo_seeds_occasions_on_its_own_holdings(eng, monkeypatch):
    monkeypatch.setattr(DS, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(DS, "get_engine", lambda: eng)
    monkeypatch.setattr(OC, "get_engine", lambda: eng, raising=False)
    # A real 9% drawdown on the biggest holding.
    monkeypatch.setattr(OC, "_recent_move",
                        lambda conn, sym, region, days=7:
                        {"pct": -9.2, "window": "7d"} if sym == "NVDA" else None)

    res = DS.seed_demo_portfolio("demo-user-1")
    assert res["ok"] is True
    with eng.connect() as c:
        items = OC.open_for_user(c, "demo-user-1")
    assert any(i["symbol"] == "NVDA" for i in items), \
        "the demo must arrive with something on Today"


def test_exposure_comes_from_the_SEEDED_positions_not_the_template(eng, monkeypatch):
    """The template has qty and avg_cost and no market value.

    Composing occasions from it gives every holding zero exposure — and since
    occasions are ranked by exposure, the build silently produces nothing. This
    passed review and failed in fact.
    """
    monkeypatch.setattr(DS, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(DS, "get_engine", lambda: eng)
    monkeypatch.setattr(OC, "_recent_move",
                        lambda conn, sym, region, days=7: {"pct": -9.2, "window": "7d"})

    DS.seed_demo_portfolio("demo-user-2")
    with eng.connect() as c:
        items = OC.open_for_user(c, "demo-user-2")
    assert items, "no occasions built — exposure was probably zero"
    assert all((i["exposure_pct"] or 0) > 0 for i in items)


def test_a_failure_to_seed_occasions_never_breaks_the_demo(eng, monkeypatch):
    # A demo without occasions is worse than one with them, and far better than
    # a demo that fails to seed at all.
    monkeypatch.setattr(DS, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(DS, "get_engine", lambda: eng)

    def _boom(*a, **k):
        raise RuntimeError("occasions engine down")

    monkeypatch.setattr(OC, "build_for_user", _boom)
    res = DS.seed_demo_portfolio("demo-user-3")
    assert res["ok"] is True
    with eng.connect() as c:
        n = c.execute(text("SELECT count(*) FROM portfolio_positions "
                           "WHERE user_id='demo-user-3'")).scalar()
    assert n > 0
