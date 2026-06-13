"""Phase 4B — blend re-weighting toward the now-institutional DCF."""
import pytest

import app.engines.analyst_tools as at


def test_flag_off_keeps_original_weights(monkeypatch):
    monkeypatch.setattr(at, "_BLEND_REWEIGHT_V2_ENABLED", False)
    w = at._normalize_method_weights(None)
    assert abs(w["dcf"] - 0.30) < 1e-6
    assert abs(sum(w.values()) - 1.0) < 1e-6


def test_flag_on_upweights_dcf(monkeypatch):
    monkeypatch.setattr(at, "_BLEND_REWEIGHT_V2_ENABLED", True)
    w = at._normalize_method_weights(None)
    assert abs(w["dcf"] - 0.40) < 1e-6
    assert w["dcf"] > 0.30  # up-weighted vs legacy
    assert abs(sum(w.values()) - 1.0) < 1e-6


def test_agent_partial_weights_still_override(monkeypatch):
    """An explicit agent weight still wins over the V2 base, then renormalizes."""
    monkeypatch.setattr(at, "_BLEND_REWEIGHT_V2_ENABLED", True)
    w = at._normalize_method_weights({"dcf": 0.10})
    assert w["dcf"] < w["consensus_pt"]  # agent's low dcf respected
    assert abs(sum(w.values()) - 1.0) < 1e-6
