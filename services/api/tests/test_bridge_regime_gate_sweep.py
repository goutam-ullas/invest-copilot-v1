from app.evals import bridge_regime_gate_sweep as gate
from app.engines.expectations import llm_rank_overlay as overlay


def test_gate_shrinks_positive_duration_signal():
    params = {"haircut": 0.5, "rescue": 0.25, "tilt": 0.0}
    adj = overlay.apply_regime_gate(8.0, "Technology", 1.0, params)
    assert adj == 4.0


def test_gate_rescues_negative_inflation_beneficiary():
    params = {"haircut": 0.5, "rescue": 0.5, "tilt": 0.0}
    adj = overlay.apply_regime_gate(-6.0, "Energy", 1.0, params)
    assert adj == -3.0


def test_gate_is_neutral_when_off():
    params = {"haircut": 1.0, "rescue": 1.0, "tilt": 3.0}
    assert overlay.apply_regime_gate(5.0, "Technology", 0.0, params) == 5.0
    assert overlay.apply_regime_gate(-5.0, "Energy", 0.0, params) == -5.0


def test_rank_overlay_payload_is_ship_dark_and_journalable():
    payload = overlay.rank_overlay(8.0, "Technology")

    assert payload["ok"] is True
    assert payload["ship_dark"] is True
    assert payload["model_version"] == "llm_rank_overlay:regime_gate:v1"
    assert payload["adjusted_proxy"] == 8.0
    assert payload["regime_gate"]["source"] == "no_connection_neutral"


def test_eval_wrapper_uses_public_overlay_formula():
    params = {"haircut": 0.5, "rescue": 0.25, "tilt": 1.0}
    assert gate._apply_gate(6.0, "Technology", 0.8, params) == (
        overlay.apply_regime_gate(6.0, "Technology", 0.8, params)
    )
