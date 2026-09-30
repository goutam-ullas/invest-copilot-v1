"""Phase 3: driver valuation, per-driver inversion, sensitivities.

The pricing kernel is the existing DCF. Two properties are checked on it:
the model's own paths fed back through the driver kernel land on the model's
own price (identity), and a driver solved against a price reproduces that
price when plugged back (round trip). Both verified by breaking them.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import inversion as I
from app.engines.drivers import sensitivity as S
from app.engines.drivers import values as V

HIST = {"latest_revenue": 1e9, "rev_cagr_5y": 0.10, "ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.20,
        "ebitda_margin_trend": 0.0, "capex_pct_rev_avg": 0.04, "nwc_delta_approx": 0.02, "rev_std_dev": 0.03,
        "shares_outstanding": 1e7}


def _ctx(spot=None):
    from app.engines.forward_model import _project_scenario
    base = _project_scenario(HIST, "base", None, wacc=0.09, return_projection=True)
    return {"symbol": "ACME", "hist": HIST, "wacc": 0.09, "spot": spot, "baseline_price": base["implied_price"],
            "baseline": base, "model_paths": V.model_paths(base)}


def _total():
    return {"archetype": "general_total",
            "segments": [{"id": "total", "label": "Total", "weight": 1.0, "source": "xbrl",
                          "drivers": [{"id": "revenue_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "revenue_growth"}],
            "margin_drivers": [{"id": "operating_margin", "unit": "ratio", "kind": "rate"}],
            "margin_expr": "operating_margin", "constants": {}}


def test_identity_the_models_own_paths_price_to_the_models_own_price():
    ctx = _ctx()
    mp = ctx["model_paths"]
    assert len(mp["growth_path"]) >= 5 and ctx["baseline_price"] > 0
    p = V.price_paths(ctx, mp["growth_path"], mp["margin_path"])
    assert p == pytest.approx(ctx["baseline_price"], rel=1e-6)
    # and through the driver kernel: a total structure with the same paths as its drivers
    paths = {"revenue_growth": mp["growth_path"], "operating_margin": mp["margin_path"]}
    assert V.price_drivers(ctx, _total(), paths) == pytest.approx(ctx["baseline_price"], rel=1e-6)
    # a None year degrades to the model's own value for that year
    assert V.price_paths(ctx, [None] * 10, [None] * 10) == pytest.approx(ctx["baseline_price"], rel=1e-6)


def test_inversion_round_trips_and_names_the_no_solution_case():
    ctx = _ctx()
    trend = {"revenue_growth": [0.08] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON}
    target = V.price_drivers(ctx, _total(), {"revenue_growth": V.fade_path(0.16, ctx), "operating_margin": [0.20] * V.HORIZON})
    res = I.solve_driver(ctx, _total(), trend, {"id": "revenue_growth", "unit": "pct"}, target)
    assert res["value"] == pytest.approx(0.16, abs=0.01)
    assert abs(res["price_at"] / target - 1) <= I.TOL
    # a price no growth in range can reach
    far = V.price_drivers(ctx, _total(), {"revenue_growth": [1.5] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON}) * 3
    res = I.solve_driver(ctx, _total(), trend, {"id": "revenue_growth", "unit": "pct"}, far)
    assert res["value"] is None and "no value between" in res["basis"] and "above" in res["basis"]


def test_inversion_does_not_publish_a_bad_iteration_limit_price(monkeypatch):
    """A fade prior breakpoint can jump over spot; do not print that as a solve."""
    ctx = _ctx()
    trend = {"revenue_growth": [0.08] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON}

    def jump_price(_ctx, _structure, _trend, _did, level, _unit="pct"):  # noqa: ANN001
        return 90.0 if float(level) < 0.25 else 110.0

    monkeypatch.setattr(I, "_price_at", jump_price)
    res = I.solve_driver(ctx, _total(), trend, {"id": "revenue_growth", "unit": "pct"}, 100.0)
    assert res["value"] is None
    assert res["nearest_price"] in (90.0, 110.0)
    assert "could not reproduce today's price" in res["basis"]
    assert "price_at" not in res


def test_sensitivity_is_monotone_and_says_its_basis():
    ctx = _ctx()
    table = {"trend_paths": {"revenue_growth": [0.08] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON}}
    table["trend_price"] = V.price_drivers(ctx, _total(), table["trend_paths"])
    rows = S.measure(ctx, _total(), table, {"revenue_growth": [{"value": v, "cadence": "quarterly"} for v in
                                                                 (0.05, 0.07, 0.09, 0.11, 0.06, 0.08, 0.10, 0.12)]})
    by = {r["driver_id"]: r for r in rows}
    assert by["revenue_growth"]["price_up"] > table["trend_price"] > by["revenue_growth"]["price_down"]
    assert by["revenue_growth"]["shock_basis"].startswith("1 sd of the newest 8 quarterly prints")
    assert by["operating_margin"]["shock_basis"].startswith("archetype default")
    assert by["operating_margin"]["price_up"] > by["operating_margin"]["price_down"]


def test_trend_fades_growth_and_holds_ratios():
    ctx = _ctx()
    obs = [{"period_end": "2025-12-31", "value": 0.30, "cadence": "annual", "source": "xbrl"}]
    path, basis = V.trend_path({"id": "g", "unit": "pct"}, obs, ctx)
    assert path[0] == pytest.approx(0.30) and path[3] < path[0] and path[-1] > ctx["baseline"]["terminal_growth"] - 1e-9
    assert "half-life" in basis["basis"]
    path, basis = V.trend_path({"id": "m", "unit": "ratio"}, [{"period_end": "2025-12-31", "value": 0.42, "cadence": "annual", "source": "xbrl"}], ctx)
    assert path == [0.42] * V.HORIZON
    path, basis = V.trend_path({"id": "units", "unit": "pct"}, [], ctx, segment_hint=0.25)
    assert path[0] == pytest.approx(0.25) and basis.get("carried")
    path, basis = V.trend_path({"id": "asp", "unit": "pct"}, [], ctx)
    assert path == [0.0] * V.HORIZON and basis.get("unobserved")


def test_reported_value_suppresses_invalid_newer_observation_for_display():
    driver = {
        "id": "mac_growth",
        "label": "Mac revenue growth",
        "stated_as": "Mac revenue",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
    }
    obs = [
        {"period_end": "2024-12-28", "value": 0.04, "cadence": "quarterly", "source": "transcript",
         "unit": "pct", "source_ref": "transcript:old-wrong", "quote": "Thanks to everyone on the call. We are excited about our new products."},
        {"period_end": "2025-06-28", "value": 0.071, "cadence": "quarterly", "source": "company_segments",
         "unit": "pct", "source_ref": "segments:mac", "quote": "segment revenue 7,391,000,000 vs 6,900,000,000 in the year earlier quarter"},
        {"period_end": "2026-03-28", "value": 0.17, "cadence": "quarterly", "source": "transcript",
         "unit": "pct", "source_ref": "transcript:wrong", "quote": "John Ternus: Thanks, Tim, and thanks to everyone on the call. Stepping into the role of CEO is an honor."},
    ]

    value, basis = V.reported_value(obs, driver=driver)
    path, trend_basis = V.trend_path(driver, obs, _ctx())

    assert value == pytest.approx(0.071)
    assert basis["period_end"] == "2025-06-28"
    assert basis["validation_status"] == "valid_after_suppressing_invalid_rows"
    assert basis["n_invalid_observations"] == 2
    assert basis["invalid_observation_reason_counts"] == {"quote_not_specific_to_driver": 2}
    assert basis["latest_invalid_observation"]["period_end"] == "2026-03-28"
    assert basis["skipped_invalid_observations"][0]["period_end"] == "2026-03-28"
    assert basis["skipped_invalid_observations"][0]["reason"] == "quote_not_specific_to_driver"
    assert path[0] == pytest.approx(0.071)
    assert "2025-06-28" in trend_basis["basis"]


def test_resolved_forecast_bias_adjusts_future_trend_path(db_engine):
    with db_engine.begin() as c:
        for i in range(5):
            actual = 0.18 + i * 0.002
            pred = 0.10 + i * 0.002
            c.execute(text("""
                INSERT INTO analysis_forecast_ledger
                  (symbol, region, issued_on, issued_at, surface, structure_version, driver_id,
                   forecast_type, source, horizon_idx, value, unit, status, outcome,
                   actual_value, actual_period, error_value, abs_error, resolved_at, digest)
                VALUES
                  ('ACME', 'us', :issued, :issued, 'driver_consultation', 3, 'revenue_growth',
                   'driver_trend_forecast', 'trend', 1, :pred, 'pct', 'resolved', 'above',
                   :actual, '2026-06-30', :err, :abs_err, '2026-07-15T00:00:00+00:00', :digest)
            """), {
                "issued": f"2026-0{i + 1}-15",
                "pred": pred,
                "actual": actual,
                "err": actual - pred,
                "abs_err": abs(actual - pred),
                "digest": f"values-forecast-bias-{i}",
            })
    with db_engine.connect() as c:
        path, basis = V._apply_forecast_bias_adjustment(
            "ACME",
            c,
            "us",
            {"id": "revenue_growth", "unit": "pct"},
            [0.10] * V.HORIZON,
            {"basis": "base trend", "half_life": 2.0},
            _ctx(),
        )

    # Observed +8pp bias is shrunk by 50% and capped at +4pp in year one,
    # then faded rather than permanently lifting the long-run rate.
    assert path[0] == pytest.approx(0.14)
    assert path[1] == pytest.approx(0.10 + 0.04 * (0.5 ** 0.5))
    assert path[-1] < path[1]
    assert basis["forecast_calibration"]["bias"] == pytest.approx(0.08)
    assert basis["forecast_calibration"]["applied"] == pytest.approx(0.04)
    assert "resolved trend forecast bias" in basis["basis"]


def test_forecast_bias_does_not_apply_percentage_correction_to_absolute_driver(db_engine):
    with db_engine.connect() as c:
        path, basis = V._apply_forecast_bias_adjustment(
            "AVGO",
            c,
            "us",
            {"id": "revenue", "unit": "usd_m"},
            [89742.0] * V.HORIZON,
            {"basis": "reported revenue trend", "half_life": 2.0},
            _ctx(),
        )

    assert path == [89742.0] * V.HORIZON
    assert basis == {"basis": "reported revenue trend", "half_life": 2.0}
    assert "forecast_calibration" not in basis


def test_impossible_ratio_forecast_bias_is_not_applied(db_engine):
    with db_engine.begin() as c:
        for i in range(5):
            c.execute(text("""
                INSERT INTO analysis_forecast_ledger
                  (symbol, region, issued_on, issued_at, surface, structure_version, driver_id,
                   forecast_type, source, horizon_idx, value, unit, status, outcome,
                   actual_value, actual_period, error_value, abs_error, resolved_at, digest)
                VALUES
                  ('AVGO', 'us', :issued, :issued, 'driver_consultation', 3, 'non_gaap_operating_margin',
                   'driver_trend_forecast', 'trend', 1, 0.72, 'ratio', 'resolved', 'above',
                   89743.1399, '2026-06-30', 89742.4199, 89742.4199,
                   '2026-07-15T00:00:00+00:00', :digest)
            """), {
                "issued": f"2026-0{i + 1}-15",
                "digest": f"impossible-ratio-bias-{i}",
            })

    with db_engine.connect() as c:
        path, basis = V._apply_forecast_bias_adjustment(
            "AVGO",
            c,
            "us",
            {"id": "non_gaap_operating_margin", "unit": "ratio"},
            [0.72] * V.HORIZON,
            {"basis": "reported margin trend"},
            _ctx(),
        )

    assert path == [0.72] * V.HORIZON
    assert basis == {"basis": "reported margin trend"}


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def test_consensus_chains_annual_estimates_from_the_latest_revenue(db_engine):
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS consensus_estimates (symbol TEXT, region TEXT, period_type TEXT, period_end TEXT, "
                       "eps_est_mean REAL, eps_est_high REAL, eps_est_low REAL, rev_est_mean REAL, num_analysts INTEGER, fetched_at TEXT)"))
        import datetime as dt
        y = dt.date.today().year
        for pe, rev in ((f"{y}-12-31", 1.1e9), (f"{y+1}-12-31", 1.21e9), (f"{y+1}-03-31", 0.3e9)):
            c.execute(text("INSERT INTO consensus_estimates (symbol, region, period_type, period_end, rev_est_mean, fetched_at) "
                           "VALUES ('ACME', 'us', 'annual', :pe, :r, '2026-01-01')"), {"pe": pe, "r": rev})
    with db_engine.connect() as c:
        path, basis = V.consensus_growth("ACME", c, _ctx())
    assert path[0] == pytest.approx(0.10) and path[1] == pytest.approx(0.10) and path[2] is None   # the quarterly row is skipped
    assert "chained from the latest reported revenue" in basis["basis"]


def test_values_persist_by_source_and_horizon(db_engine):
    ctx = _ctx(spot=100.0)
    table = {"drivers": {"revenue_growth": {"reported": {"value": 0.12, "basis": "b"}, "trend": {"path": [0.1, 0.09, None], "basis": "t"},
                                            "consensus": {"path": [None, None, None], "basis": "c"},
                                            "price_implied": {"value": 0.15, "basis": "p"}}}}
    with db_engine.connect() as c:
        n = V.persist_values(c, "ACME", 3, table)
        rows = c.execute(text("SELECT source, horizon_idx, value FROM driver_values WHERE symbol='ACME' ORDER BY source, horizon_idx")).fetchall()
    assert n == 1 + 2 + V.HORIZON
    assert [r for r in rows if r[0] == "reported"] == [("reported", 0, 0.12)]
    assert [(r[1], r[2]) for r in rows if r[0] == "trend"] == [(1, 0.1), (2, 0.09)]


def test_an_unobserved_decomposition_is_carried_by_the_segments_own_growth():
    """A segment whose drivers have no observations cannot be priced through
    them; it is carried by its reported revenue growth, said so, and the
    unobserved drivers are marked unpriceable rather than falling silently to
    the model's default."""
    ctx = _ctx(spot=100.0)
    structure = {"archetype": "volume_price",
                 "segments": [{"id": "dc", "label": "Data Center", "weight": 1.0, "source": "company_segments",
                               "drivers": [{"id": "units", "unit": "pct", "kind": "volume"}, {"id": "mix", "unit": "ratio", "kind": "mix"}],
                               "growth_expr": "(1 + units) * (1 + mix) - 1"}],
                 "margin_drivers": [{"id": "operating_margin", "unit": "ratio", "kind": "rate"}],
                 "margin_expr": "operating_margin", "constants": {}}
    table = {"units": {"reported": {"value": None}, "trend": {}}, "mix": {"reported": {"value": None}, "trend": {}},
             "operating_margin": {"reported": {"value": 0.2}, "trend": {}}}
    trend = {"units": [None] * V.HORIZON, "mix": [None] * V.HORIZON, "operating_margin": [0.2] * V.HORIZON}
    eff, carried = V.effective_structure(structure, table, trend, {"dc_growth": {"2024-12-31": 0.20, "2025-12-31": 0.30}}, ctx)
    assert eff["segments"][0]["growth_expr"] == "dc_growth" and carried["dc"]["unobserved"] == ["units", "mix"]
    assert trend["dc_growth"][0] == pytest.approx(0.30) and table["units"]["trend"]["unpriceable"]
    p = V.price_drivers(ctx, eff, trend)
    assert p is not None and p != ctx["baseline_price"]          # priced through the carrier, not the model default
    # the margin layer: an unobserved margin driver -> the model's own margin path
    table["operating_margin"]["reported"]["value"] = None
    eff, carried = V.effective_structure(structure, table, trend, {}, ctx)
    assert "margin" in carried and table["operating_margin"]["trend"]["unpriceable"]


def test_pricing_context_uses_the_spines_scaled_terminal(monkeypatch, db_engine):
    """One kernel: the driver model prices with the forward model's own sector
    multiple times the per-sector scale committed in Phase 0, exactly as the
    published spine does."""
    from app.engines.forward_model import _project_scenario
    hist = dict(HIST, sector="Technology")
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c: hist)
    monkeypatch.setattr("app.engines.forward_model._compute_wacc", lambda *a, **k: {"wacc": 0.09})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 1e10)
    monkeypatch.setattr("app.engines.expectations.expectations_inversion._fetch_spot", lambda *a, **k: 100.0)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:1.5")
    with db_engine.connect() as c:
        ctx = V.pricing_context("ACME", c)
    unscaled = _project_scenario(hist, "base", None, wacc=0.09)["exit_multiple_used"]
    assert ctx["terminal"]["scale"] == pytest.approx(1.5)
    assert ctx["baseline"]["exit_multiple_used"] == pytest.approx(min(30.0, unscaled * 1.5))
    assert ctx["baseline_price"] > _project_scenario(hist, "base", None, wacc=0.09)["implied_price"]
    # and price_paths carries the same terminal: the identity still holds against THIS baseline
    mp = ctx["model_paths"]
    assert V.price_paths(ctx, mp["growth_path"], mp["margin_path"]) == pytest.approx(ctx["baseline_price"], rel=1e-6)


def test_enrich_pricing_context_adds_the_shared_driver_kernel_inputs(monkeypatch, db_engine):
    monkeypatch.setattr("app.engines.drivers.fade.load_priors",
                        lambda conn: [{"fitted_at": "2026-01-02T00:00:00Z", "half_life": 2.0}])
    monkeypatch.setattr("app.engines.drivers.margin_basis.bridge_ratios",
                        lambda sym, conn: {"d_and_a": 0.03, "period_end": "2025-12-31"})
    with db_engine.connect() as c:
        ctx = V.enrich_pricing_context("ACME", c, _total(), {"baseline": {"terminal_growth": 0.04}}, "us")
    assert ctx["fade_priors"][0]["half_life"] == pytest.approx(2.0)
    assert ctx["margin_bridge"] == {"basis": "operating_margin", "ratios": {"d_and_a": 0.03, "period_end": "2025-12-31"}}
    assert ctx["driver_kernel_context"]["fade_priors"] == {"count": 1, "fitted_at": "2026-01-02T00:00:00Z"}
    assert ctx["driver_kernel_context"]["margin_bridge"]["basis"] == "operating_margin"


def test_common_delta_round_trips_and_a_history_less_carrier_takes_the_model_growth():
    ctx = _ctx()
    two = {"archetype": "general_segments",
           "segments": [{"id": "a", "label": "A", "weight": 0.7, "source": "company_segments",
                         "drivers": [{"id": "a_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "a_growth"},
                        {"id": "b", "label": "B", "weight": 0.3, "source": "company_segments",
                         "drivers": [{"id": "b_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "b_growth"}],
           "margin_drivers": [{"id": "operating_margin", "unit": "ratio", "kind": "rate"}], "margin_expr": "operating_margin", "constants": {}}
    trend = {"a_growth": [0.10] * V.HORIZON, "b_growth": [0.05] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON}
    target = V.price_drivers(ctx, two, {"a_growth": [0.13] * V.HORIZON, "b_growth": [0.08] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON})
    res = I.solve_common_delta(ctx, two, trend, target, ["a_growth", "b_growth"])
    assert res["value"] == pytest.approx(0.03, abs=0.003) and abs(res["price_at"] / target - 1) <= I.TOL
    # a segment with no observations AND no segment history takes the model's own growth, not None
    table = {"a_growth": {"reported": {"value": None}, "trend": {}}, "b_growth": {"reported": {"value": 0.05}, "trend": {}},
             "operating_margin": {"reported": {"value": 0.2}, "trend": {}}}
    tr = {"a_growth": [None] * V.HORIZON, "b_growth": [0.05] * V.HORIZON, "operating_margin": [0.2] * V.HORIZON}
    eff, carried = V.effective_structure(two, table, tr, {}, ctx)
    assert carried["a"]["carrier"] == "a_growth" and all(x is not None for x in tr["a_growth"])
    assert tr["a_growth"][0] == pytest.approx(ctx["model_paths"]["growth_path"][0])
    assert V.price_drivers(ctx, eff, tr) is not None


def test_a_typed_level_means_the_first_year_and_fades_like_trend():
    """Reprice and inversion agree with trend on what a level means: setting a
    driver to its own trend start reprices to the trend price, and a solved
    first-year rate plugged back reproduces the price it was solved against."""
    ctx = _ctx(spot=100.0)
    trend = {"revenue_growth": V.fade_path(0.12, ctx), "operating_margin": [0.2] * V.HORIZON}
    p_trend = V.price_drivers(ctx, _total(), trend)
    assert V.fade_path(0.12, ctx)[0] == pytest.approx(0.12) and V.fade_path(0.12, ctx)[-1] < 0.12
    assert V.fade_path(0.2, ctx, "ratio") == [0.2] * V.HORIZON
    target = V.price_drivers(ctx, _total(), {"revenue_growth": V.fade_path(0.18, ctx), "operating_margin": [0.2] * V.HORIZON})
    res = I.solve_driver(ctx, _total(), trend, {"id": "revenue_growth", "unit": "pct"}, target)
    assert res["value"] == pytest.approx(0.18, abs=0.005) and abs(res["price_at"] / target - 1) <= I.TOL
    assert "first-year rate" in res["basis"]
    # and a typed value of the trend's own start is the trend price
    paths = dict(trend); paths["revenue_growth"] = V.fade_path(0.12, ctx)
    assert V.price_drivers(ctx, _total(), paths) == pytest.approx(p_trend)


def test_the_discount_rate_and_the_exit_multiple_are_solved_against_the_kernels_own(monkeypatch):
    """Register 78: the two non-operating levers that could carry the price alone."""
    from app.engines.drivers import inversion as I
    ctx = _ctx()
    ctx["terminal"] = {"sector": "Technology", "multiple": 14.0, "scale": 1.0}
    ctx["stamp"] = {"wacc": {"risk_free": 0.042, "erp": 0.05, "beta": 1.1}}
    trend = {"revenue_growth": [0.08] * V.HORIZON, "operating_margin": [0.20] * V.HORIZON}
    at_trend = V.price_drivers(ctx, _total(), trend)
    spot = at_trend * 1.25                                                   # the market pays 25% more than the model at trend
    lv = I.solve_levers(ctx, _total(), trend, spot)
    w, m = lv["discount_rate"], lv["exit_multiple"]
    assert w["value"] is not None and w["value"] < ctx["wacc"] and w["kernel"] == ctx["wacc"] and w["beta"] == 1.1
    assert abs(V.price_drivers(ctx, _total(), trend, wacc=w["value"]) - spot) / spot < 0.01
    assert m["value"] is not None and m["value"] > 14.0 and m["kernel"] == 14.0 and m["sector"] == "Technology"
    assert abs(V.price_drivers(ctx, _total(), trend, assumptions={"exit_multiple": m["value"]}) - spot) / spot < 0.01
    far = I.solve_levers(ctx, _total(), trend, at_trend * 20)               # beyond what either lever can reach
    assert far["discount_rate"]["value"] is None and "out of range" in far["discount_rate"]["basis"]


def test_the_gap_block_lists_each_lever_alone_with_its_reference():
    from app.engines.drivers import expectations as X
    read = {"symbol": "ACME", "price": {"spot": 125.0, "at_trend": 100.0,
                                        "levers": {"discount_rate": {"value": 0.072, "kernel": 0.09, "risk_free": 0.042, "erp": 0.05, "beta": 1.1},
                                                   "exit_multiple": {"value": 19.4, "kernel": 14.0, "sector": "Technology"}}},
            "drivers": {"revenue_growth": {"label": "Revenue growth", "unit": "pct",
                                           "issuer_driver_validity": {"status": "pass", "price_needs_allowed": True},
                                           "reported": {"value": 0.10, "period_end": "2026-06-30"},
                                           "trend": {"path": [0.08] * 10}, "price_implied": {"value": 0.15, "duration": {"years": 3.2}}}},
            "sensitivities": [{"driver_id": "revenue_growth", "span_pct": 0.5}]}
    g = X.gap(read)
    assert g["gap_pct"] == pytest.approx(0.25) and "25% above" in g["text"] and "not observable from the price" in g["text"]
    by = {l["lever"]: l for l in g["levers"]}
    assert by["operating"]["needs"] == 0.15 and by["operating"]["reference"] == 0.08 and by["operating"]["state"] == "below"
    assert by["duration"]["needs"] == 3.2 and "held for 3.2 years" in by["duration"]["detail"]
    assert by["discount_rate"]["state"] == "below" and "7.2% discount rate against the model's 9.0%" in by["discount_rate"]["detail"] and "beta 1.10" in by["discount_rate"]["detail"]
    assert by["exit_multiple"]["state"] == "above" and "19.4x EV/EBITDA exit multiple against the model's 14.0x for Technology" in by["exit_multiple"]["detail"]
    assert "verdict" in g["basis"]
