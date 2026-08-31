"""The merged triage surface.

Two engines were checking the same question at different altitudes, unaware of
each other. The tests that matter are the ones that would let that mistake
happen again in a new form: a cap applied per-source, ranking that only works
within an altitude, and — the one the older engine got right and the newer one
did not — an all-clear that examined nothing.
"""
from __future__ import annotations

import pytest

from app.engines import triage as T


def _wire(monkeypatch, holdings=None, policy=None, policy_ok=True,
          holdings_ok=True):
    def _occ(conn, user_id, limit=None):
        if not holdings_ok:
            raise RuntimeError("holdings engine down")
        return holdings or []
    monkeypatch.setattr("app.engines.occasions.open_for_user", _occ)

    def _daily(user_id, region="us"):
        if not policy_ok:
            return {"ok": False, "error": "policy engine down"}
        return {"ok": True, "headline": "h",
                "checked": [{"name": "policy_drift", "ran": True, "detail": "d"}],
                "breaches": policy or []}
    monkeypatch.setattr("app.engines.transition.today.daily_check", _daily)


def test_the_cap_is_across_BOTH_sources(monkeypatch):
    # Three per source is six, which is a feed.
    _wire(monkeypatch,
          holdings=[{"id": i, "symbol": f"S{i}", "kind": "price_move",
                     "headline": "h", "exposure_pct": 5.0, "materiality": 1.0}
                    for i in range(3)],
          policy=[{"name": "tech", "symbol": "tech", "detail": "78% tech",
                   "current_weight": 6.0}])
    out = T.surface(None, "u1")
    assert len(out["cards"]) == 3
    assert out["held_over"] == 1


def test_ranking_is_ACROSS_altitudes(monkeypatch):
    """A band breach on 30% of the book outranks an earnings date on 2%.

    Ranking within each source and interleaving would put a rounding error
    above a structural problem half the time.
    """
    _wire(monkeypatch,
          holdings=[{"id": 1, "symbol": "TINY", "kind": "earnings", "headline": "h",
                     "exposure_pct": 2.0, "materiality": 2.0}],
          policy=[{"name": "concentration", "symbol": "tech", "detail": "78% tech",
                   "current_weight": 30.0}])
    out = T.surface(None, "u1")
    assert out["cards"][0]["altitude"] == "portfolio"
    assert out["cards"][1]["symbol"] == "TINY"


def test_an_all_clear_that_examined_NOTHING_is_not_an_all_clear(monkeypatch):
    """The property the older engine had and the newer one lacked.

    A screen saying "nothing needs you" because it looked at nothing is
    indistinguishable, to the reader, from one that checked everything.
    """
    _wire(monkeypatch, holdings_ok=False, policy_ok=False)
    out = T.surface(None, "u1")
    assert out["cards"] == []
    assert out["all_clear"] is False
    assert out["nothing_examined"] is True


def test_a_real_all_clear_names_what_it_checked(monkeypatch):
    _wire(monkeypatch, holdings=[], policy=[])
    out = T.surface(None, "u1")
    assert out["all_clear"] is True
    names = {c["name"] for c in out["checked"]}
    assert "holdings" in names and "policy_drift" in names


def test_one_source_failing_does_not_take_the_surface_down(monkeypatch):
    # Half an answer, honestly labelled, beats no answer.
    _wire(monkeypatch, holdings_ok=False,
          policy=[{"name": "tech", "symbol": "tech", "detail": "78%", "current_weight": 30.0}])
    out = T.surface(None, "u1")
    assert out["ok"] is True
    assert len(out["cards"]) == 1
    failed = [c for c in out["checked"] if not c.get("ran")]
    assert any(c["name"] == "holdings" for c in failed)


def test_the_policy_engines_own_audit_is_carried_VERBATIM(monkeypatch):
    # It already declares which checks ran and which were skipped. Summarising
    # that would be a second, less accurate account of the same thing.
    _wire(monkeypatch, holdings=[], policy=[])
    out = T.surface(None, "u1")
    pol = [c for c in out["checked"] if c["name"] == "policy_drift"][0]
    assert pol == {"name": "policy_drift", "ran": True, "detail": "d"}


def test_an_unknown_size_is_not_ranked_as_zero(monkeypatch):
    """A check that could not measure itself must not be buried beneath every
    rounding error that could."""
    _wire(monkeypatch,
          holdings=[{"id": 1, "symbol": "TINY", "kind": "price_move", "headline": "h",
                     "exposure_pct": 1.0, "materiality": 1.0}],
          policy=[{"name": "drift", "symbol": None, "detail": "d",
                   "current_weight": None}])
    out = T.surface(None, "u1")
    assert out["cards"][0]["altitude"] == "portfolio"
