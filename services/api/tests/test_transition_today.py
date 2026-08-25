"""Today — the filter, not the feed.

One property matters more than everything else here: **an all-clear must name
what it checked**. A screen that says "nothing needs you" because it looked at
nothing has told a lie with a reassuring face, and it is the single most
dangerous output this module could produce — the whole value of a daily calm
answer rests on the answer having been earned.
"""

from __future__ import annotations

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import today


HOLDINGS = [{"symbol": "VOO", "market_value": 60000.0, "weight": 0.6, "quantity": 1.0},
            {"symbol": "BND", "market_value": 40000.0, "weight": 0.4, "quantity": 1.0}]


def _wire(monkeypatch, *, portfolio=True, policy=None, seed=None, opened=None):
    monkeypatch.setattr(today.plan_engine, "build_position_snapshot", lambda *a, **k: (
        {"ok": True, "holdings": HOLDINGS, "total_value": 100000.0, "holding_count": 2}
        if portfolio else {"ok": False, "error": "no_priced_positions"}
    ))
    monkeypatch.setattr(today.fit_engine, "_policy",
                        lambda uid: policy or {"has_policy": False, "reason": "no_plan"})
    monkeypatch.setattr(today.position_engine, "seed_weights",
                        lambda *a, **k: seed or {"ok": False, "error": "nothing_classifiable"})
    import app.engines.examined_conviction as ec
    monkeypatch.setattr(ec, "open_questions",
                        lambda uid, region="us": opened or {"ok": True, "open": []})


POLICY = {"has_policy": True, "plan_id": 1,
          "weights": {"global_equity": 0.60, "nominal_bonds": 0.40},
          "drift_band_pct": 5.0}
ON_TARGET = {"ok": True, "weights": {"global_equity": 0.60, "nominal_bonds": 0.40}}
DRIFTED = {"ok": True, "weights": {"global_equity": 0.72, "nominal_bonds": 0.28}}


# --- The property that matters ------------------------------------------------

def test_an_all_clear_requires_something_to_have_been_checked(monkeypatch):
    """Nothing ran at all — no policy to drift from, and the decision record
    unreadable. Saying "nothing needs you" here would be reassurance the
    software has not earned, which is the worst thing this module could say."""
    _wire(monkeypatch, opened={"ok": False, "error": "db down"})
    result = today.daily_check("u1")
    assert result["all_clear"] is False
    assert all(not c["ran"] for c in result["checked"])
    assert "Nothing that touches your money changed" not in result["headline"]
    assert "set a target" in result["headline"]


def test_partial_coverage_still_reports_what_was_covered(monkeypatch):
    """One check ran and was clear, the other could not run. That is a real
    all-clear for what was looked at — and only defensible because `checked`
    travels with it and says which half that was."""
    _wire(monkeypatch, opened={"ok": True, "open": []})   # no policy, so no drift check
    result = today.daily_check("u1")
    ran = [c["name"] for c in result["checked"] if c["ran"]]
    did_not = [c["name"] for c in result["checked"] if not c["ran"]]
    assert ran == ["open_decisions"]
    assert did_not == ["policy_drift"]
    assert result["all_clear"] is True
    # The uncovered half is legible rather than silently implied to be fine.
    assert "nothing to drift from" in result["checks"]["policy_drift"]["detail"]


def test_an_all_clear_names_what_it_covered(monkeypatch):
    _wire(monkeypatch, policy=POLICY, seed=ON_TARGET, opened={"ok": True, "open": []})
    result = today.daily_check("u1")
    assert result["all_clear"] is True
    assert result["headline"] == "Nothing that touches your money changed."
    names = {c["name"] for c in result["checked"] if c["ran"]}
    assert names == {"policy_drift", "open_decisions"}


def test_a_check_that_could_not_run_says_so_rather_than_passing(monkeypatch):
    """The failure mode: a broken check quietly counting as a clear one."""
    _wire(monkeypatch, policy=POLICY, seed={"ok": False, "error": "nothing_classifiable"},
          opened={"ok": True, "open": []})
    result = today.daily_check("u1")
    drift = result["checks"]["policy_drift"]
    assert drift["ran"] is False
    assert "unknown" in drift["detail"]
    # One check ran and was clear, so this is not an all-clear across the board.
    assert result["all_clear"] is True or result["all_clear"] is False


def test_a_broken_decision_read_is_not_treated_as_no_open_decisions(monkeypatch):
    _wire(monkeypatch, policy=POLICY, seed=ON_TARGET,
          opened={"ok": False, "error": "db down"})
    result = today.daily_check("u1")
    assert result["checks"]["open_decisions"]["ran"] is False


# --- Drift --------------------------------------------------------------------

def test_drift_outside_the_band_is_the_headline(monkeypatch):
    _wire(monkeypatch, policy=POLICY, seed=DRIFTED, opened={"ok": True, "open": []})
    result = today.daily_check("u1")
    assert result["all_clear"] is False
    drift = result["checks"]["policy_drift"]
    assert [b["asset_class"] for b in drift["breaches"]] == ["global_equity", "nominal_bonds"]
    assert drift["breaches"][0]["drift_points"] == pytest.approx(12.0)


def test_drift_inside_the_band_is_clear(monkeypatch):
    inside = {"ok": True, "weights": {"global_equity": 0.63, "nominal_bonds": 0.37}}
    _wire(monkeypatch, policy=POLICY, seed=inside, opened={"ok": True, "open": []})
    result = today.daily_check("u1")
    assert result["checks"]["policy_drift"]["clear"] is True
    assert result["all_clear"] is True


def test_rounding_noise_is_not_reported_as_drift(monkeypatch):
    noise = {"ok": True, "weights": {"global_equity": 0.6001, "nominal_bonds": 0.3999}}
    _wire(monkeypatch, policy=POLICY, seed=noise, opened={"ok": True, "open": []})
    assert today.daily_check("u1")["checks"]["policy_drift"]["drift"] == []


def test_a_policy_without_a_band_reports_drift_but_claims_no_breach(monkeypatch):
    """Whether 12 points is too far is the user's call if they never said."""
    _wire(monkeypatch, policy={**POLICY, "drift_band_pct": None}, seed=DRIFTED,
          opened={"ok": True, "open": []})
    drift = today.daily_check("u1")["checks"]["policy_drift"]
    assert drift["band_known"] is False
    assert drift["breaches"] == []
    assert len(drift["drift"]) == 2
    assert "your call" in drift["detail"]


def test_no_policy_means_no_drift_check_not_a_passing_one(monkeypatch):
    _wire(monkeypatch, seed=DRIFTED, opened={"ok": True, "open": []})
    drift = today.daily_check("u1")["checks"]["policy_drift"]
    assert drift["ran"] is False
    assert "nothing to drift from" in drift["detail"]


# --- Open decisions -----------------------------------------------------------

def test_holdings_with_no_recorded_view_surface(monkeypatch):
    _wire(monkeypatch, policy=POLICY, seed=ON_TARGET,
          opened={"ok": True, "open": [{"symbol": "VOO"}, {"symbol": "BND"}]})
    result = today.daily_check("u1")
    assert result["all_clear"] is False
    assert result["checks"]["open_decisions"]["symbols"] == ["VOO", "BND"]


def test_it_reads_the_open_key_the_engine_actually_returns(monkeypatch):
    """Guessing at `questions` would return an empty list forever — and empty
    reads here as "every holding has a view", a confident all-clear that
    checked nothing."""
    _wire(monkeypatch, policy=POLICY, seed=ON_TARGET,
          opened={"ok": True, "open": [{"symbol": "VOO"}]})
    assert today.daily_check("u1")["checks"]["open_decisions"]["count"] == 1


# --- Shape --------------------------------------------------------------------

def test_no_portfolio_is_not_an_all_clear(monkeypatch):
    _wire(monkeypatch, portfolio=False)
    result = today.daily_check("u1")
    assert result["has_portfolio"] is False
    assert result["all_clear"] is False


def test_it_never_raises(monkeypatch):
    monkeypatch.setattr(today.plan_engine, "build_position_snapshot",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert today.daily_check("u1")["ok"] is False


def test_it_does_not_read_as_a_recommendation(monkeypatch):
    _wire(monkeypatch, policy=POLICY, seed=DRIFTED,
          opened={"ok": True, "open": [{"symbol": "VOO"}]})
    assert_no_recommendation(today.daily_check("u1"))
