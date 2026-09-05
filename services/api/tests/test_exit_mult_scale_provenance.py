"""The reader of the per-sector exit-multiple scales records their derivation.

Rewritten 2026-09-05 (driver-model plan, Phase 0): the values now live in the
repo with the fit that produced them. These tests pin the FACTS the docstring
must keep stating, so a later edit cannot quietly turn a measured constant back
into an unexplained one.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.engines import forward_model as fm


def _doc() -> str:
    return fm._exit_mult_scale_for_sector.__doc__ or ""


def test_the_values_live_in_the_repo_with_their_fit():
    d = _doc()
    assert "exit_mult_scales.json" in d and "fit_exit_mult_scales.py" in d
    data = json.loads(Path(fm._COMMITTED_SCALES_PATH).read_text())
    assert data["fitted_at"].startswith("2026-09-05")
    assert data["fitted_scales"]["Technology"] == 1.5
    assert data["fitted_scales"]["Energy"] == 0.35
    assert data["median_gap_after"] == -0.0162


def test_it_records_that_the_mechanism_was_fixed_before_the_constants():
    d = _doc()
    assert "XE_WACC_ERP" in d and "Mechanism first" in d
    assert "-18.2%" in d and "-1.6%" in d


def test_it_records_the_guard_and_its_reading():
    d = _doc()
    assert "rho" in d and "-0.200" in d and "-0.180" in d


def test_it_states_the_ceiling_caveat_not_just_the_win():
    d = _doc()
    assert "1.5 ceiling" in d
    assert "residual, not a mechanism" in d
    assert "Single snapshot" in d


def test_it_records_how_the_old_fit_went_stale():
    d = _doc()
    assert "+50pp" in d and "2026-07-06" in d
    assert "compounding" in d
