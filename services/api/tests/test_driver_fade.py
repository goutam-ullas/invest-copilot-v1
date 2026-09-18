"""The growth fade as a base rate, and the duration the price needs (register 74, 2026-09-13)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import fade as F
from app.engines.drivers import values as V
from app.engines.drivers import inversion as I


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS company_facts (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT)"))
        # two hundred synthetic names: forty fast starters fade with a 2-year half-life, forty slow starters with a
        # 6-year one, both toward 5%, and a hundred and twenty steady names near 5% so the panel median is the long run
        for i in range(200):
            g0 = 0.60 if i < 40 else (0.15 if i < 80 else 0.05 + 0.0002 * (i % 7))
            h = 2.0 if i < 40 else 6.0
            rev = 100.0
            for y in range(2016, 2026):
                t = y - 2016
                g = g0 * (0.5 ** (t / h)) + 0.05 * (1 - 0.5 ** (t / h))
                rev *= (1 + g) if t > 0 else 1.0
                c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) VALUES (:s, 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"),
                          {"s": f"S{i:02d}", "v": rev, "pe": f"{y}-12-31", "fy": y})
    return eng


def test_the_fit_recovers_a_faster_fade_for_faster_starters(db_engine):
    with db_engine.connect() as c:
        fit = F.fit_priors(c)
        assert fit["names"] == 200 and fit["company_years"] > 1000 and abs(fit["long_run"] - 0.05) < 0.02
        by = {b["name"]: b for b in fit["bins"]}
        fast, slow = by["40% and above"], by["10% to 25%"]
        assert fast["n"] >= 30 and slow["n"] >= 30
        assert fast["half_life"] is not None and slow["half_life"] is not None and fast["half_life"] < slow["half_life"]
        assert F.persist_priors(c, fit) == 5
        F._cache["priors"] = None
        priors = F.load_priors(c)
        h, basis = F.half_life_for(0.6, priors)
        assert h == fast["half_life"] and "40% and above" in basis and "company-years" in basis
        assert F.half_life_for(0.6, [])[0] == F.FALLBACK_HALF_LIFE                       # no priors: the default, said so
        assert F.half_life_for(None, priors)[0] == F.FALLBACK_HALF_LIFE


def test_the_trend_and_the_bar_fade_on_the_base_rate_for_their_start():
    priors = [{"bin_lo": 0.40, "bin_hi": 9.0, "name": "40% and above", "n": 100, "half_life": 1.5},
              {"bin_lo": 0.10, "bin_hi": 0.25, "name": "10% to 25%", "n": 100, "half_life": 6.0}]
    ctx = {"baseline": {"terminal_growth": 0.04}, "fade_priors": priors}
    fast = V.fade_path(0.40, ctx, "pct")
    slow = V.fade_path(0.15, ctx, "pct")
    assert fast[0] == pytest.approx(0.40) and fast[3] == pytest.approx(0.40 * 0.5 ** 2 + 0.04 * (1 - 0.5 ** 2))
    assert slow[6] == pytest.approx(0.15 * 0.5 + 0.04 * 0.5)                               # six years is one half-life on the slow bin
    path, basis = V.trend_path({"id": "x", "unit": "pct"}, [{"period_end": "2025-12-31", "value": 0.15, "cadence": "annual", "source": "company_segments"}], ctx)
    assert basis["half_life"] == 6.0 and "base rate for lines starting 10% to 25%" in basis["basis"]
    held = V.hold_then_fade(0.60, 2.0, ctx)
    assert held[0] == held[1] == pytest.approx(0.60) and held[2] == pytest.approx(0.60 * 0.5 ** (1 / 1.5) + 0.04 * (1 - 0.5 ** (1 / 1.5)))   # year three is one year into the fade


def test_the_duration_the_price_needs_is_solved_by_bisection(monkeypatch):
    ctx = {"spot": 100.0, "baseline": {"terminal_growth": 0.04}, "fade_priors": []}
    # a toy kernel: the price is 60 plus 20 times the sum of the driver's first five years of growth
    monkeypatch.setattr(I, "price_drivers", lambda c, s, paths: 60.0 + 20.0 * sum(paths["g"][:5]))
    d = {"id": "g", "unit": "pct"}
    res = I.solve_duration(ctx, {}, {"g": [0.2] * 10}, d, 108.0, 0.60)                 # fading from now prices ~101; held ten years, 120
    assert res["years"] is not None and 0.5 < res["years"] < 5.0 and abs(res["price_at"] - 108.0) / 108.0 <= I.TOL
    assert "held for" in res["basis"]
    assert I.solve_duration(ctx, {}, {"g": [0.2] * 10}, d, 108.0, None)["years"] is None
    now = I.solve_duration(ctx, {}, {"g": [0.2] * 10}, d, 90.0, 0.60)                  # fading from now already prices ~93.5
    assert now["years"] == 0.0 and "already prices" in now["basis"]
    far = I.solve_duration(ctx, {}, {"g": [0.2] * 10}, d, 400.0, 0.60)
    assert far["years"] is None and "below today's" in far["basis"]


def test_the_sentence_says_how_long_the_print_must_hold():
    from app.engines.drivers import expectations as X
    read = {"symbol": "NVDA", "sensitivities": [{"driver_id": "dc", "price_up": 260, "price_down": 200}],
            "price": {"spot": 218.0, "at_trend": 360.0},
            "drivers": {"dc": {"label": "Data Center Revenue", "unit": "pct", "reported": {"value": 1.17, "period_end": "2026-07-26"},
                               "trend": {"path": [0.40, 0.3, 0.2, 0.15, 0.1, 0.08, 0.06, 0.05, 0.05, 0.05]},
                               "price_implied": {"value": 0.23, "duration": {"years": 2.3, "basis": "x"}}, "consensus": {"path": [None] * 10}}}}
    s = X.sentence(read)
    assert "Or the last print of +117% held for 2.3 years before it fades." in s["text"]
    assert s["parts"]["duration_years"] == 2.3
    read["drivers"]["dc"]["price_implied"]["duration"] = {"years": 0.0, "basis": "already prices above"}
    s0 = X.sentence(read)
    assert "Fading from now, the last print of +117% would already carry the model above today's price." in s0["text"]


def test_the_sentence_names_sensitivity_moves_without_good_bad_labels():
    from app.engines.drivers import expectations as X
    read = {"symbol": "MSFT", "sensitivities": [{"driver_id": "cloud", "shock_size": 0.05, "price_up": 401, "price_down": 337}],
            "price": {"spot": 360.0, "at_trend": 390.0},
            "drivers": {"cloud": {"label": "Server products and cloud services revenue", "unit": "pct",
                                  "reported": {"value": 0.17, "period_end": "2026-06-30"},
                                  "trend": {"path": [0.17, 0.14, 0.12]},
                                  "price_implied": {"value": -0.21}, "consensus": {"path": [None] * 3}}}}
    s = X.sentence(read)
    assert "5-point move lower" in s["sub"]
    assert "miss" not in s["sub"] and "beat" not in s["sub"]
