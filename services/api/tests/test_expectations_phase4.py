# tests/test_expectations_phase4.py
"""Expectations Engine Phase 4 — narrator, scenario clustering + triggers,
scoped belief updates, the falsifier watcher + ACC bridge.

Covers:
  - PR-4.1 narrator: the prose-number VALIDATOR (drops hallucinated numbers,
    keeps matching + number-free sentences), run_llm=False → numbers-only,
    all-dropped → numbers-only.
  - PR-4.2 run_dcf_distribution return_draws (determinism + fv/driver pairing);
    scenario clustering (bear/base/bull + triggers, fair values == published
    quantiles, determinism); scenario-trigger persistence + the watcher firing +
    the ACC bridge resolving a matching conviction.
  - PR-4.3 belief updates: classify_event, disabled→skip, price_move
    deterministic re-anchor logs a belief_updates row.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import narrator
from app.engines.expectations import scenario_cluster
from app.engines.expectations import belief_update as BU
from app.engines.expectations import scenario_watcher as SW
from app.engines.forward_model import run_dcf_distribution


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'p4.db'}")
    run_migrations(engine=eng)
    return eng


def _prior():
    return {
        "ok": True, "invertible": True, "symbol": "TST", "sector": "Technology",
        "cohort_key": "Technology|d9|q5", "spot": 100.0, "wacc": 0.09,
        "ctx": {"rev0": 1000, "margin_start": 0.30, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": 0.0, "shares": 100, "wacc": 0.09,
                "g_term": 0.025, "midyear": True, "spot": 100.0},
        "params": {
            "growth_y1": {"mean": 0.20, "sd": 0.05},
            "growth_2_5": {"mean": 0.15, "sd": 0.06, "r_direct": 0.05},
            "margin": {"mstar_mean": 0.35, "mstar_sd": 0.04,
                       "op_leverage_beta": 0.2, "ramp_years": 5.0},
            "terminal": {"g_mean": 0.03, "g_sd": 0.004, "cap": 0.042,
                         "exit_multiple": 18.0, "exit_multiple_sd": 0.18,
                         "is_high_growth": True},
            "wacc": {"base": 0.09, "erp": 0.055, "beta": 1.3, "rf": 0.042,
                     "size_premium": 0.0},
        },
        "glide": {"target": 0.03},
        "rerating": {"current_multiple": 12.0, "own_through_cycle_multiple": 14.0},
        "carry": {"shareholder_yield": 0.02},
    }


def _distribution():
    return {
        "symbol": "TST", "region": "us", "run_ts": "2026-07-04T00:00:00+00:00",
        "sector": "Technology", "spot": 100.0,
        "fair_value": {"quantiles": {"p10": 80.0, "p50": 120.0, "p90": 160.0}},
        "upside_pct": 0.20, "p_beat_sector_pct": 58.0,
        "expected_return": {"carry": 0.02, "fundamental": 0.08, "rerating": 0.01,
                            "expected_return": 0.11},
        "posteriors": {"growth_2_5": {"mean": 0.15}, "margin": {"mean": 0.35}},
        "p_exceed": {"growth_y1": 0.6, "margin": 0.55},
        "variant_perception": "Base-rate-plausible drivers imply a fair value "
                              "~20% ABOVE the current price.",
    }


# ---------------------------------------------------------------------------
# PR-4.1 — narrator validator
# ---------------------------------------------------------------------------

def test_allowed_numbers_covers_both_scales():
    allowed = narrator.build_allowed_numbers(_distribution())
    assert 100.0 in allowed["dollars"]      # spot
    assert 120.0 in allowed["dollars"]      # p50
    assert 20.0 in allowed["percents"]      # upside_pct * 100
    assert 58.0 in allowed["percents"]      # p_beat_sector_pct
    assert 8.0 in allowed["percents"]       # fundamental * 100


def test_validate_prose_drops_hallucinated_number_keeps_matching():
    allowed = narrator.build_allowed_numbers(_distribution())
    good = "Fair value sits near $120, about 20% above the $100 price."
    bad = "We see a clear path to $250 as the cycle extends."
    free = "The market appears too cautious on this name."
    text_in = f"{good} {bad} {free}"
    kept, dropped = narrator.validate_prose(text_in, allowed)
    assert kept is not None
    assert "$120" in kept and "$250" not in kept
    assert "too cautious" in kept          # number-free sentence survives
    assert len(dropped) == 1 and "$250" in dropped[0]


def test_validator_rejects_laundered_numbers():
    # Regression for the 3 confirmed review findings: a hallucinated number must
    # NOT survive by (a) cross-scale collision, (b) a loose dollar band, or (c)
    # the structural-int set without structural context.
    allowed = narrator.build_allowed_numbers(_distribution())  # p50 120, spot 100, upside 20%
    # (c-cross-scale) bare 21 must NOT match percent 20
    kept, dropped = narrator.validate_prose("A fair value of 21 per share.", allowed)
    assert kept is None and len(dropped) == 1
    # (b) a fabricated $ target near an allowed quantile must be dropped
    kept, dropped = narrator.validate_prose("A stretch target of $150.", allowed)
    assert kept is None
    # (a) a bare small int with NO structural keyword must be dropped
    kept, _ = narrator.validate_prose("The stock is only worth 3.", allowed)
    assert kept is None
    # but a structural int WITH context survives
    kept, _ = narrator.validate_prose("Growth is the swing factor over the next 5 years.", allowed)
    assert kept is not None
    # and true numbers still pass
    kept, _ = narrator.validate_prose("Fair value near $120, ~20% above the $100 price.", allowed)
    assert kept is not None


def test_validate_prose_all_dropped_returns_none():
    allowed = narrator.build_allowed_numbers(_distribution())
    kept, dropped = narrator.validate_prose(
        "Worth $999 easily. A $777 floor is obvious.", allowed)
    assert kept is None
    assert len(dropped) == 2


def test_narrate_run_llm_false_is_numbers_only():
    out = narrator.narrate(_distribution(), run_llm=False)
    assert out["ok"] is True
    assert out["available"] is False
    assert out["numbers_only_reason"] == "run_llm_false"


def test_narrate_no_published_fair_value_is_numbers_only():
    d = _distribution()
    d["fair_value"] = {"quantiles": {}}
    out = narrator.narrate(d, run_llm=True)
    assert out["available"] is False
    assert out["numbers_only_reason"] == "no_published_fair_value"


def test_narrate_validates_llm_output(monkeypatch):
    def _fake_complete_json(use_case, system, user, schema_hint, *, model=None):
        return {
            "thesis": "The market under-prices the forward path; fair value ~$120 "
                      "vs $100 today. But secretly it is worth $500.",
            "variant_perception": "Growth durability is the gap.",
            "pre_mortem": "If margin breaks below plan, the base case fails.",
        }
    monkeypatch.setattr("app.integrations.openai_llm.complete_json",
                        _fake_complete_json)
    out = narrator.narrate(_distribution(), run_llm=True)
    assert out["available"] is True
    # the $500 sentence is dropped; the $120/$100 sentence survives
    assert out["thesis"] is not None
    assert "$500" not in out["thesis"]
    assert any("$500" in s for s in out["dropped"])
    assert out["variant_perception"] == "Growth durability is the gap."


def test_narrate_llm_error_is_numbers_only(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("no key")
    monkeypatch.setattr("app.integrations.openai_llm.complete_json", _boom)
    out = narrator.narrate(_distribution(), run_llm=True)
    assert out["available"] is False
    assert out["numbers_only_reason"] == "llm_error"


# ---------------------------------------------------------------------------
# PR-4.2 — return_draws + scenario clustering
# ---------------------------------------------------------------------------

def test_run_dcf_distribution_return_draws():
    prior = _prior()
    base = run_dcf_distribution(prior, n=500, seed=7)
    with_draws = run_dcf_distribution(prior, n=500, seed=7, return_draws=True)
    # existing contract byte-identical (quantiles/samples unchanged)
    assert base["quantiles"] == with_draws["quantiles"]
    assert "draw_records" not in base
    recs = with_draws["draw_records"]
    assert len(recs) == 500
    r0 = recs[0]
    assert set(r0) >= {"fv", "g_y1", "g25", "mstar", "wacc", "g_term"}
    # determinism
    again = run_dcf_distribution(prior, n=500, seed=7, return_draws=True)
    assert again["draw_records"][0]["fv"] == r0["fv"]
    assert again["draw_records"][10]["g25"] == recs[10]["g25"]


def _built_distribution(prior, seed=12345, n=1000):
    dist = run_dcf_distribution(prior, n=n, seed=seed)
    return {
        "symbol": "TST", "region": "us", "run_ts": "2026-07-04T00:00:00+00:00",
        "spot": prior["spot"],
        "fair_value": {"quantiles": dist["quantiles"], "mean": dist["mean"]},
    }, prior


def test_cluster_scenarios_shape_and_triggers():
    prior = _prior()
    dist, pp = _built_distribution(prior)
    out = scenario_cluster.cluster_scenarios(dist, pp, conn=None, seed=12345, n=1000)
    assert out["ok"] is True
    scen = out["scenarios"]
    assert [s["kind"] for s in scen] == ["bear", "base", "bull"]
    q = dist["fair_value"]["quantiles"]
    # fair values are byte-consistent with the published band
    assert scen[0]["fair_value"] == q["p10"]
    assert scen[1]["fair_value"] == q["p50"]
    assert scen[2]["fair_value"] == q["p90"]
    for s in scen:
        t = s["trigger"]
        assert t["metric"] in ("revenue_growth_yoy", "operating_margin", "price_return")
        assert t["comparator"] in ("below", "above")
        assert "rationale" in t and t["rationale"]
    # bear is a downside falsifier, bull an upside one
    assert scen[0]["trigger"]["comparator"] == "below"
    assert scen[2]["trigger"]["comparator"] == "above"


def test_cluster_scenarios_deterministic():
    prior = _prior()
    dist, pp = _built_distribution(prior)
    a = scenario_cluster.cluster_scenarios(dist, pp, conn=None, seed=12345, n=1000)
    b = scenario_cluster.cluster_scenarios(dist, pp, conn=None, seed=12345, n=1000)
    assert a["scenarios"][0]["dominant_driver"] == b["scenarios"][0]["dominant_driver"]
    assert a["scenarios"][0]["trigger"]["threshold"] == b["scenarios"][0]["trigger"]["threshold"]


def test_cluster_scenarios_missing_inputs():
    assert scenario_cluster.cluster_scenarios({}, None, conn=None)["ok"] is False


# ---------------------------------------------------------------------------
# PR-4.2 — persistence + watcher + ACC bridge
# ---------------------------------------------------------------------------

def _seed_price(conn, sym, close, region="us"):
    conn.execute(text(
        "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
        "VALUES (:s, :r, :ts, :c, 1000)"),
        {"s": sym, "r": region, "ts": "2026-07-04T00:00:00+00:00", "c": close})


def test_persist_and_watch_price_trigger_fires(db_engine, monkeypatch):
    from app.engines.expectations import expectations_pipeline as P
    # persist a bear price_return trigger at fair_value 90 (below-comparator)
    dist = {
        "symbol": "TST", "region": "us", "run_ts": "2026-07-04T00:00:00+00:00",
        "scenarios": [{
            "kind": "bear", "fair_value": 90.0, "dominant_driver": "wacc",
            "trigger": {"metric": "price_return", "comparator": "below",
                        "threshold": -10.0, "unit": "pct", "deadline": None,
                        "rationale": "watch price below 90"},
        }],
    }
    with db_engine.connect() as conn:
        n = P._persist_scenario_triggers(conn, dist)
        assert n == 1
        _seed_price(conn, "TST", 85.0)   # price crossed below 90 → should fire
        conn.commit()

    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    monkeypatch.setattr(SW, "get_engine", lambda: db_engine)
    res = SW.run_scenario_watch(region="us", fire=True)
    assert res["ok"] is True
    assert "TST" in res["fired_symbols"]
    assert res["n_fired"] == 1
    # fired_at is now set → a second scan does not re-fire
    res2 = SW.run_scenario_watch(region="us", fire=True)
    assert res2["n_fired"] == 0


def test_watch_resolves_acc_conviction(db_engine, monkeypatch):
    from app.engines.expectations import expectations_pipeline as P
    dist = {
        "symbol": "TST", "region": "us", "run_ts": "2026-07-04T00:00:00+00:00",
        "scenarios": [{
            "kind": "bear", "fair_value": 90.0, "dominant_driver": "wacc",
            "trigger": {"metric": "price_return", "comparator": "below",
                        "threshold": -10.0, "unit": "pct", "deadline": None,
                        "rationale": "watch price below 90"},
        }],
    }
    with db_engine.connect() as conn:
        P._persist_scenario_triggers(conn, dist)
        _seed_price(conn, "TST", 85.0)
        # a user conviction that ADOPTED this falsifier (price_return)
        conn.execute(text(
            "INSERT INTO examined_conviction "
            "(user_id, symbol, region, stance_action, reason, revisit_kind, "
            " revisit_metric) "
            "VALUES ('u1','TST','us','hold','because moat', 'falsifier', 'price_return')"))
        conn.commit()

    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    monkeypatch.setattr(SW, "get_engine", lambda: db_engine)
    res = SW.run_scenario_watch(region="us", fire=True)
    assert res["n_acc_resolved"] == 1
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT resolved_outcome FROM examined_conviction "
            "WHERE symbol='TST'")).fetchone()
        assert row[0] == "condition_fired"


def _insert_trigger(conn, sym, kind, run_ts, fair_value, *, metric="price_return",
                    comparator="below", deadline=None, region="us"):
    conn.execute(text(
        "INSERT INTO scenario_triggers "
        "(symbol, region, run_ts, model_version, scenario_kind, trigger_metric, "
        " comparator, threshold, unit, deadline, fair_value) "
        "VALUES (:s,:r,:rts,'expectations_engine:v1',:k,:m,:c,:thr,'pct',:dl,:fv)"),
        {"s": sym, "r": region, "rts": run_ts, "k": kind, "m": metric,
         "c": comparator, "thr": -10.0, "dl": deadline, "fv": fair_value})


def test_watch_freshest_only_ignores_superseded_trigger(db_engine, monkeypatch):
    # a STALE prior-run bear trigger (fair_value 90) that WOULD fire at price 80
    # must NOT fire because a FRESHER run authored a tighter trigger (fair_value
    # 70) that does not fire at 80. (Confirmed review finding #4.)
    with db_engine.connect() as conn:
        _insert_trigger(conn, "TST", "bear", "2026-07-01T00:00:00+00:00", 90.0)  # stale
        _insert_trigger(conn, "TST", "bear", "2026-07-03T00:00:00+00:00", 70.0)  # fresh
        _seed_price(conn, "TST", 80.0)
        conn.commit()
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    monkeypatch.setattr(SW, "get_engine", lambda: db_engine)
    res = SW.run_scenario_watch(region="us", fire=True)
    assert res["n_scanned"] == 2
    assert res["n_fired"] == 0          # stale $90 skipped; fresh $70 doesn't fire


def test_watch_expires_past_deadline_trigger(db_engine, monkeypatch):
    with db_engine.connect() as conn:
        _insert_trigger(conn, "TST", "bear", "2020-01-01T00:00:00+00:00", 90.0,
                        deadline="2020-06-01")   # long past deadline
        _seed_price(conn, "TST", 80.0)           # would otherwise fire
        conn.commit()
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "1")
    monkeypatch.setattr(SW, "get_engine", lambda: db_engine)
    res = SW.run_scenario_watch(region="us", fire=True)
    assert res["n_fired"] == 0
    assert res["n_expired"] == 1
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT resolved_at FROM scenario_triggers WHERE symbol='TST'")).fetchone()
        assert row[0] is not None                # retired, not left to re-fire


def test_persist_supersedes_prior_unfired_triggers(db_engine, monkeypatch):
    from app.engines.expectations import expectations_pipeline as P
    def dist(run_ts, fv):
        return {"symbol": "TST", "region": "us", "run_ts": run_ts, "scenarios": [{
            "kind": "bear", "fair_value": fv, "dominant_driver": "wacc",
            "trigger": {"metric": "price_return", "comparator": "below",
                        "threshold": -10.0, "unit": "pct", "deadline": None,
                        "rationale": "x"}}]}
    with db_engine.connect() as conn:
        P._persist_scenario_triggers(conn, dist("2026-07-01T00:00:00+00:00", 90.0))
        P._persist_scenario_triggers(conn, dist("2026-07-03T00:00:00+00:00", 70.0))
        conn.commit()
        rows = conn.execute(text(
            "SELECT fair_value FROM scenario_triggers WHERE symbol='TST' "
            "AND fired_at IS NULL")).fetchall()
    # the prior un-fired bear trigger was superseded — only the fresh one remains
    assert len(rows) == 1 and rows[0][0] == 70.0


def test_watch_disabled_is_noop(db_engine, monkeypatch):
    monkeypatch.setenv("XE_SCENARIO_TRIGGERS_ENABLED", "0")
    monkeypatch.setattr(SW, "get_engine", lambda: db_engine)
    res = SW.run_scenario_watch(region="us", fire=True)
    assert res.get("skipped") is True


# ---------------------------------------------------------------------------
# PR-4.3 — belief updates
# ---------------------------------------------------------------------------

def test_classify_event():
    assert BU.classify_event("earnings") == "major"
    assert BU.classify_event("trigger_fired") == "major"
    assert BU.classify_event("news") == "minor"
    assert BU.classify_event("price_move", magnitude=0.03) == "minor"
    assert BU.classify_event("price_move", magnitude=0.25) == "major"   # big gap → major
    assert BU.classify_event("unknown_thing") == "minor"                # default minor


def test_handle_event_disabled(monkeypatch):
    monkeypatch.setenv("XE_BELIEF_UPDATE_ENABLED", "0")
    out = BU.handle_event("TST", {"type": "news", "text": "x"})
    assert out.get("skipped") is True


def test_handle_event_price_move_reanchors_and_logs(db_engine, monkeypatch):
    monkeypatch.setenv("XE_BELIEF_UPDATE_ENABLED", "1")
    monkeypatch.setattr(BU, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO forecast_distributions "
            "(symbol, region, run_ts, model_version, spot, fv_p10, fv_p50, fv_p90) "
            "VALUES ('TST','us','2026-07-01T00:00:00+00:00','expectations_engine:v1',"
            " 100.0, 80.0, 120.0, 160.0)"))
        _seed_price(conn, "TST", 90.0)   # spot fell to 90
        conn.commit()
    out = BU.handle_event("TST", {"type": "price_move", "magnitude": 0.10},
                          run_llm=False)
    assert out["action"] == "scoped_delta"
    assert out["new_p50"] == 120.0                 # fair value UNCHANGED
    assert out["spot"] == 90.0
    # upside recomputed vs the new spot (120/90 - 1), rounded to 4dp by the engine
    assert abs(out["upside_pct"] - (120.0 / 90.0 - 1.0)) < 1e-3
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT action, event_type FROM belief_updates WHERE symbol='TST'"
        )).fetchone()
        assert row[0] == "scoped_delta" and row[1] == "price_move"


def test_handle_event_major_signals_full_rerun(db_engine, monkeypatch):
    monkeypatch.setenv("XE_BELIEF_UPDATE_ENABLED", "1")
    monkeypatch.setattr(BU, "get_engine", lambda: db_engine)
    out = BU.handle_event("TST", {"type": "earnings"}, run_llm=False)
    assert out["action"] == "full_rerun"
    assert out["should_rerun"] is True
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT action FROM belief_updates WHERE symbol='TST'")).fetchone()
        assert row[0] == "full_rerun"
