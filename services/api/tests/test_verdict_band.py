"""Tests for the volatility-scaled NEUTRAL band."""
from __future__ import annotations

import math

import pytest

from app.engines.verdict_band import (
    BAND_ID, NEUTRAL_BAND_K, describe, horizon_sigma, is_neutral_hit, neutral_band,
)

ANN = 252 ** 0.5
def daily(annual_vol): return annual_vol / ANN


def test_unknown_volatility_returns_none_not_a_default():
    """A band that cannot be computed must be ABSENT. Silently defaulting would
    score an unknown-vol name against a number nobody chose."""
    assert neutral_band(None, 63) is None
    assert neutral_band(0.0, 63) is None
    assert neutral_band(-0.1, 63) is None
    assert horizon_sigma(None, 63) is None


def test_unscoreable_prediction_is_none_not_a_miss():
    assert is_neutral_hit(0.02, None, 63) is None


def test_band_scales_with_sqrt_of_horizon():
    dv = daily(0.35)
    b3, b12 = neutral_band(dv, 63), neutral_band(dv, 252)
    assert b12 / b3 == pytest.approx(2.0, rel=0.02)      # sqrt(252/63) = 2


def test_band_scales_with_the_NAME_which_is_the_whole_point():
    """The measured defect: per-name mean |excess 3m move| runs p10 2.4% to p90
    34.8%, a 14.4x spread, against ONE fixed 5% band. Two names 6x apart in vol
    must get bands 6x apart."""
    calm, wild = neutral_band(daily(0.12), 63), neutral_band(daily(0.72), 63)
    assert wild / calm == pytest.approx(6.0, rel=0.05)
    assert calm < 0.05 < wild                            # the old fixed band sat between them


def test_floor_and_cap_bound_a_degenerate_sigma():
    assert neutral_band(daily(0.0001), 63) == 0.02
    assert neutral_band(daily(50.0), 63) == 0.60


def test_smaller_k_demands_a_stronger_claim():
    dv = daily(0.35)
    assert neutral_band(dv, 63, k=0.4) < neutral_band(dv, 63, k=0.8)


def test_default_k_puts_the_band_at_the_names_median_absolute_move():
    """k=0.8 is chosen so the band sits at E|X| = sigma*sqrt(2/pi) = 0.798*sigma,
    i.e. a NEUTRAL that is right half the time by chance. Declared, not tuned."""
    assert NEUTRAL_BAND_K == pytest.approx(math.sqrt(2 / math.pi), abs=0.01)


def test_hit_predicate_uses_the_scaled_band():
    dv = daily(0.35)                                     # 3m band ~14%
    assert is_neutral_hit(0.08, dv, 63) is True          # would MISS the old 5% band
    assert is_neutral_hit(0.20, dv, 63) is False


def test_describe_carries_the_band_id_and_the_comparability_warning():
    """A scored row without a band id cannot be compared to anything, and widening
    a band raises the NEUTRAL hit rate mechanically -- that must travel with the
    number, not live in a commit message."""
    d = describe()
    assert d["band_id"] == BAND_ID
    assert "NOT" in d["comparability_warning"]
    assert d["k_sigma"] == NEUTRAL_BAND_K


# ---------------------------------------------------------------------------
# la_view_derivation — the prompt must describe the behaviour that runs
# ---------------------------------------------------------------------------

def test_prompt_view_section_tracks_the_live_flag(monkeypatch):
    """The prompt asserted server-side view derivation unconditionally while
    LA_RECONCILE_VERDICT defaulted OFF, so the model was told its view would be
    overridden and it was accepted instead. The section is now SELECTED from the
    flag, so the two cannot diverge whichever way it goes."""
    import app.engines.analyst_tools as at
    import app.engines.lead_analyst as la

    monkeypatch.setattr(at, "_reconcile_enabled", lambda: True)
    assert "view is derived, not chosen" in la._view_derivation_section()

    monkeypatch.setattr(at, "_reconcile_enabled", lambda: False)
    off = la._view_derivation_section()
    assert "view is derived, not chosen" not in off
    assert "you choose the view, and it is kept" in off


def test_effective_config_check_is_coherent_in_BOTH_flag_states(monkeypatch):
    """SABOTAGE both ways. The check previously string-searched the module source;
    with both variants now living there it would have reported the claim asserted
    forever and failed permanently — a false alarm is worse than the hole."""
    import app.engines.analyst_tools as at
    from app.evals.effective_config import _check_la_view_derivation

    for enabled in (True, False):
        monkeypatch.setattr(at, "_reconcile_enabled", lambda e=enabled: e)
        r = _check_la_view_derivation()
        assert r["ok"] is True, f"incoherent with flag={enabled}: {r['detail']}"
        assert r["claim_asserted_in_prompt"] is enabled


def test_effective_config_check_still_CATCHES_a_real_divergence(monkeypatch):
    """And it must still fail when the prompt really does assert derivation with
    the flag off — the original defect."""
    import app.engines.analyst_tools as at
    import app.engines.lead_analyst as la
    from app.evals.effective_config import _check_la_view_derivation

    monkeypatch.setattr(at, "_reconcile_enabled", lambda: False)
    monkeypatch.setattr(la, "_view_derivation_section", lambda: la._VIEW_DERIVED_SECTION)
    r = _check_la_view_derivation()
    assert r["ok"] is False
    assert "DERIVED server-side" in r["detail"]


# ---------------------------------------------------------------------------
# view derivation uses the same band as the scorer
# ---------------------------------------------------------------------------

def test_derive_view_without_vol_is_byte_identical_to_legacy():
    """Callers that supply neither vol nor horizon must be unchanged. The flag is
    off and this must not alter a single live verdict."""
    from app.engines.analyst_tools import _VIEW_BAND_PCT, _derive_view, view_band
    assert view_band() == (_VIEW_BAND_PCT, "fixed_legacy")
    assert _derive_view(111, 100) == "POSITIVE"
    assert _derive_view(105, 100) == "NEUTRAL"
    assert _derive_view(89, 100) == "NEGATIVE"


def test_derive_view_band_scales_with_the_name():
    from app.engines.analyst_tools import view_band
    ann = 252 ** 0.5
    calm, _ = view_band(0.12 / ann, 63)
    wild, _ = view_band(0.70 / ann, 63)
    assert wild / calm == pytest.approx(70 / 12, rel=0.05)


def test_same_move_gives_DIFFERENT_verdicts_at_different_volatility():
    """The point of the change. An +8% expected move is ~1.7 sigma for a 12%-vol
    name and ~0.3 sigma for a 70%-vol name. The fixed band called both NEUTRAL,
    discarding a real signal on the calm name."""
    from app.engines.analyst_tools import _derive_view
    ann = 252 ** 0.5
    assert _derive_view(108, 100, 0.12 / ann, 63) == "POSITIVE"
    assert _derive_view(108, 100, 0.70 / ann, 63) == "NEUTRAL"
    assert _derive_view(108, 100) == "NEUTRAL"          # legacy: signal lost


def test_basis_is_recorded_so_rows_are_comparable():
    """A hit rate is meaningless without knowing which band produced it, and rows
    scored under different bands are not comparable."""
    from app.engines.analyst_tools import view_band
    ann = 252 ** 0.5
    assert view_band(0.35 / ann, 63)[1] == "vol_scaled"
    assert view_band(None, 63)[1] == "fixed_legacy"
    assert view_band(0.35 / ann, None)[1] == "fixed_legacy"   # no horizon -> not invented


def test_missing_horizon_falls_back_rather_than_inventing_one():
    """Targets are undated blends of a 5y DCF, NTM multiples and 12m street PTs, so
    a horizon is often absent. Fall back and LABEL it; do not invent a horizon."""
    from app.engines.analyst_tools import _VIEW_BAND_PCT, view_band
    ann = 252 ** 0.5
    assert view_band(0.70 / ann, None) == (_VIEW_BAND_PCT, "fixed_legacy")


# ---------------------------------------------------------------------------
# XE verdicts must record the horizon their claim is made over
# ---------------------------------------------------------------------------

def test_xe_publishes_its_claim_horizon_and_it_matches_the_engine_constant():
    """XE's view is P(beat sector) banded, computed from a distribution built at
    _LEDGER_HORIZON_DAYS. The claim was always dated; the horizon was just never
    written down, so all 449 stored rows looked unscoreable. This pins the two
    together so they cannot drift."""
    import app.engines.expectations.expectations_pipeline as xp
    import inspect
    src = inspect.getsource(xp)
    assert '"claim_horizon_days": _LEDGER_HORIZON_DAYS' in src, \
        "the published horizon must be the constant the aggregator actually uses"
    assert xp._LEDGER_HORIZON_DAYS == 365


def test_xe_claim_horizon_is_not_overloaded_onto_time_to_catalyst():
    """time_to_catalyst_days is the LA's per-name judgement about WHEN a catalyst
    lands. claim_horizon_days is the period the claim is EVALUATED over. Fusing
    them would make two engines answering different questions look comparable."""
    import inspect
    import app.engines.expectations.expectations_pipeline as xp
    src = inspect.getsource(xp)
    # Search for the KEY ASSIGNMENT, not the bare name -- the first version of this
    # test searched the raw source and failed on the explanatory comment directly
    # above the code it was checking. A test that cannot tell code from prose is
    # testing prose.
    assert '"time_to_catalyst_days":' not in src
    assert '"claim_horizon_days":' in src
