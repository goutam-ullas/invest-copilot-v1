"""The quality-value overlay: what it claims, and what it refuses to claim.

The risk this file exists to catch is not a crash. It is the overlay quietly
presenting a research result as an admitted holding, or presenting arithmetic
as a backtest — both of which would look completely fine in a browser.
"""

from __future__ import annotations

import hashlib
import pathlib

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.frontier import spine
from app.engines.lab import overlay, presets


@pytest.fixture(autouse=True)
def _fresh():
    overlay.get_overlay(refresh=True)


def test_the_overlay_loads_with_every_measured_cell():
    loaded = overlay.get_overlay()
    assert loaded["ok"] is True, loaded
    # Three risk points, seven doses each.
    assert len(loaded["ladder"]) == 21
    assert {e["point"] for e in loaded["ladder"]} == set(overlay.MEASURED_POINTS)
    assert {e["dose"] for e in loaded["ladder"]} == set(overlay.DOSES)


def test_it_says_it_is_not_admitted():
    """The fund's own catalog carries this as FORWARD_EVIDENCE with no dose
    admitted. Serving it as a holding anyone has taken would be a lie the
    research refuses to tell."""
    status = overlay.get_overlay()["status"]
    assert status["admitted"] is False
    assert status["dose_selected"] is False
    assert "not" in status["headline"].lower()


def test_the_expected_effect_reports_that_zero_is_plausible():
    """The interval contains zero and the payload has to say so, because a
    reader who sees only '+0.80% a year' has been told something false."""
    active = overlay.get_overlay()["active_return"]
    assert active["interval_95"]["lower"] < 0 < active["interval_95"]["upper"]
    assert active["contains_zero"] is True
    # It lagged in more quarters than it led.
    assert active["quarters_behind"] > active["quarters_ahead"]


def test_the_three_measured_points_are_the_labs_own_presets():
    """If the lab's R10/R12/R14 weights ever drift from the research's, the
    measured cells would be attached to a mix that is no longer the one that
    was measured — and nothing else would notice."""
    loaded = overlay.get_overlay()
    for point in overlay.MEASURED_POINTS:
        preset = presets.preset_weights(point)
        assert preset["ok"] is True
        cell = next(e for e in loaded["ladder"] if e["point"] == point and e["dose"] == 0.2)
        assert preset["weights"]["global_equity"] == pytest.approx(
            cell["equity_share"], abs=5e-4
        ), point


def test_a_measured_mix_gets_its_measured_cell():
    weights = presets.preset_weights("R12")["weights"]
    result = overlay.apply_overlay(weights, 0.20)
    assert result["ok"] is True
    assert result["applicable"] is True
    assert result["measured_cell"] is not None
    assert result["measured_cell"]["point"] == "R12"
    assert result["measured_cell_absence_reason"] is None


def _as_whole_percents(weights: dict[str, float]) -> dict[str, float]:
    """Exactly what the lab's sliders do to a preset before it is sent.

    Mirrors `toWholePercents` in LabStage.tsx: floor every weight, then hand
    the deficit to the largest remainders so the total is still 100.
    """
    entries = [(k, v) for k, v in weights.items() if v > 0]
    scaled = [[k, int(v * 100), v * 100 - int(v * 100)] for k, v in entries]
    deficit = 100 - sum(row[1] for row in scaled)
    scaled.sort(key=lambda row: -row[2])
    for row in scaled:
        if deficit <= 0:
            break
        row[1] += 1
        deficit -= 1
    return {k: v / 100 for k, v, _ in scaled}


def test_a_preset_still_matches_after_the_sliders_round_it():
    """The bug this pins: every test above passed on exact preset weights, and
    the lab never sends those. It rounds to whole percents first, which moved
    R10's cash from 7.73% to 7% — enough to lose the measured cell on the lab's
    own Balanced button, which is the most useful thing on the screen."""
    for point in overlay.MEASURED_POINTS:
        exact = presets.preset_weights(point)["weights"]
        rounded = _as_whole_percents(exact)
        assert overlay._match_measured_point(rounded) == point, (point, rounded)
        result = overlay.apply_overlay(rounded, 0.20)
        assert result["measured_cell"] is not None, point
        assert result["measured_cell"]["point"] == point


def test_the_tolerance_does_not_swallow_a_genuinely_different_mix():
    """A point of slack is rounding. Two points is somebody else's portfolio."""
    exact = presets.preset_weights("R12")["weights"]
    drifted = dict(exact)
    drifted["global_equity"] = exact["global_equity"] + 0.02
    drifted["cash"] = exact.get("cash", 0.0) - 0.02
    assert overlay._match_measured_point(drifted) is None


def test_an_unmeasured_mix_is_refused_a_measured_cell_and_told_why():
    """The whole-portfolio figures exist for three mixes. Interpolating one
    for a fourth would put a number with no measurement behind it beside
    numbers that have one."""
    weights = {"global_equity": 0.5, "gold": 0.2, "cash": 0.3}
    result = overlay.apply_overlay(weights, 0.20)
    assert result["ok"] is True
    assert result["applicable"] is True
    assert result["measured_cell"] is None
    assert "not one of the three" in result["measured_cell_absence_reason"]
    # But the exposure arithmetic still serves — it needs no history.
    assert result["exposure"]["overlay_share_of_portfolio"] == pytest.approx(0.10)


def test_the_arithmetic_reproduces_the_measured_delta():
    """The dose effect is linear, which is what licenses translating it to a
    mix nobody ran. If that stops holding, the translation stops being
    honest — so this pins it against the published cells themselves."""
    for point in overlay.MEASURED_POINTS:
        weights = presets.preset_weights(point)["weights"]
        for dose in (0.05, 0.20, 0.50):
            result = overlay.apply_overlay(weights, dose)
            measured = result["measured_cell"]["historical"]["delta_vs_no_overlay"]["annualised_return"]
            translated = result["expected_effect"]["in_measured_window"]
            assert translated == pytest.approx(measured, abs=2e-4), (point, dose)


def test_the_arithmetic_is_labelled_as_arithmetic():
    weights = presets.preset_weights("R12")["weights"]
    effect = overlay.apply_overlay(weights, 0.20)["expected_effect"]
    assert effect["kind"] == "arithmetic_on_measured_active_return"
    assert "not a backtest" in effect["basis"]


def test_the_full_history_expectation_is_smaller_than_the_measured_window():
    """2012-2026 was roughly twice as kind to the construction as its full
    history. Quoting the kinder window as the expectation is the single
    easiest way to mislead with this data, so the two are kept apart."""
    weights = presets.preset_weights("R14")["weights"]
    effect = overlay.apply_overlay(weights, 0.50)["expected_effect"]
    assert effect["annual_return_change"] < effect["in_measured_window"]
    assert effect["interval_95"]["lower"] < 0


def test_a_mix_with_no_global_equity_is_refused_rather_than_dosed():
    result = overlay.apply_overlay({"gold": 0.5, "cash": 0.5}, 0.20)
    assert result["ok"] is True
    assert result["applicable"] is False
    assert "global equity" in result["not_applicable_reason"]


def test_an_unmeasured_dose_is_refused():
    weights = presets.preset_weights("R12")["weights"]
    result = overlay.apply_overlay(weights, 0.37)
    assert result["ok"] is False
    assert result["error"] == "unmeasured_dose"


def test_a_zero_dose_is_zero_exposure():
    weights = presets.preset_weights("R12")["weights"]
    result = overlay.apply_overlay(weights, 0.0)
    assert result["exposure"]["overlay_share_of_portfolio"] == 0.0
    assert result["expected_effect"]["annual_return_change"] == 0.0


def test_unknown_overlay_is_refused():
    result = overlay.apply_overlay({"global_equity": 1.0}, 0.20, overlay_id="momentum")
    assert result["ok"] is False
    assert result["error"] == "unknown_overlay"


# --- The perimeter ------------------------------------------------------------

def test_no_payload_reads_as_a_recommendation():
    assert_no_recommendation(overlay.get_overlay())
    assert_no_recommendation(overlay.list_overlays())
    weights = presets.preset_weights("R12")["weights"]
    for dose in overlay.DOSES:
        assert_no_recommendation(overlay.apply_overlay(weights, dose))


# --- Deployability ------------------------------------------------------------

def test_the_artifact_is_vendored_and_matches_the_original():
    """The image is built from services/api/, so docs/fund never ships. Without
    the copy the overlay is dead in production; with a stale copy it serves
    figures that no longer match the artifact they cite."""
    original = spine._repo_root() / overlay.ARTIFACT
    vendored = spine.VENDORED_DIR / pathlib.Path(overlay.ARTIFACT).name
    assert vendored.exists(), f"not vendored: {vendored.name}"
    if original.exists():
        assert hashlib.sha256(original.read_bytes()).hexdigest() == \
               hashlib.sha256(vendored.read_bytes()).hexdigest()


def test_the_overlay_loads_without_the_repository_root(monkeypatch, tmp_path):
    """What production actually does: no docs/fund, only the vendored copy."""
    monkeypatch.setattr(spine, "_repo_root", lambda: tmp_path)
    result = overlay.get_overlay(refresh=True)
    assert result["ok"] is True, result
    assert len(result["ladder"]) == 21


def test_a_missing_artifact_refuses_rather_than_serving_a_partial_overlay(monkeypatch, tmp_path):
    monkeypatch.setattr(spine, "_repo_root", lambda: tmp_path)
    monkeypatch.setattr(overlay.frontier_spine, "VENDORED_DIR", tmp_path)
    result = overlay.get_overlay(refresh=True)
    assert result["ok"] is False
    assert result["error"] == "artifact_unavailable"
