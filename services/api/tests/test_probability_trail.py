from __future__ import annotations

import pytest
from app.engines.scenario_prior import build_probability_trail

_PRIOR = {"bull": 0.30, "base": 0.45, "bear": 0.25}


def test_small_tilt_with_evidence_is_consistent():
    t = build_probability_trail(_PRIOR, {"bull": 0.35, "base": 0.45, "bear": 0.20}, tilt_evidence_present=True)
    assert t["status"] == "consistent"
    assert t["within_cap"] is True
    assert t["tilt"]["bull"] == 0.05
    assert not t["flags"]


def test_tilt_without_evidence_flags():
    t = build_probability_trail(_PRIOR, {"bull": 0.40, "base": 0.40, "bear": 0.20}, tilt_evidence_present=False)
    assert t["status"] == "review"
    assert any("without independent corroborating" in f for f in t["flags"])


def test_tilt_beyond_cap_flags(monkeypatch):
    monkeypatch.setenv("LA_PROB_TILT_CAP", "0.15")
    t = build_probability_trail(_PRIOR, {"bull": 0.55, "base": 0.30, "bear": 0.15}, tilt_evidence_present=True)
    assert t["within_cap"] is False
    assert any("exceeds the 15% guidance cap" in f for f in t["flags"])


def test_no_prior_status():
    t = build_probability_trail(None, {"bull": 0.3, "base": 0.5, "bear": 0.2})
    assert t["status"] == "no_prior"
    assert "tilt" not in t


def test_none_on_bad_final():
    assert build_probability_trail(_PRIOR, None) is None
    assert build_probability_trail(_PRIOR, {"bull": "x"}) is None


def test_advisory_never_clamps_final():
    # final is preserved verbatim — advisory only, no clamping.
    t = build_probability_trail(_PRIOR, {"bull": 0.60, "base": 0.25, "bear": 0.15}, tilt_evidence_present=False)
    assert t["final"] == {"bull": 0.6, "base": 0.25, "bear": 0.15}
