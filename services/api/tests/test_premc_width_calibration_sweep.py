import pytest

from app.engines.expectations import forecast_aggregator as agg
from app.evals import pit_backtest
from app.evals import premc_width_calibration_sweep as sweep


def _prior():
    return {
        "invertible": True,
        "params": {
            "growth_y1": {"mean": 0.10, "sd": 0.04},
            "growth_2_5": {"mean": 0.08, "sd": 0.05},
            "margin": {"mstar_mean": 0.25, "mstar_sd": 0.03},
            "terminal": {
                "g_mean": 0.025,
                "g_sd": 0.004,
                "exit_multiple_sd": 0.20,
            },
        },
    }


def test_premc_prior_width_override_scales_driver_inputs_only():
    prior = _prior()

    out, prov = pit_backtest._apply_premc_prior_width_overrides(
        prior,
        {"driver_sigma_mult": 0.5, "terminal_exit_multiple_sd_mult": 0.25},
    )

    assert out["params"]["growth_y1"]["mean"] == 0.10
    assert out["params"]["growth_y1"]["sd"] == pytest.approx(0.02)
    assert out["params"]["growth_2_5"]["sd"] == pytest.approx(0.025)
    assert out["params"]["margin"]["mstar_sd"] == pytest.approx(0.015)
    assert out["params"]["terminal"]["g_sd"] == pytest.approx(0.002)
    assert out["params"]["terminal"]["exit_multiple_sd"] == pytest.approx(0.05)
    assert prior["params"]["growth_y1"]["sd"] == 0.04
    assert prov["applied"]["driver_sigma_mult"]["mult"] == 0.5


def test_premc_seat_delta_override_keeps_fractional_notches():
    seats_res = {
        "ok": True,
        "seats": [
            {"seat_id": "a", "notches": [{"driver": "growth_y1", "delta_sigma": 1}]},
            {"seat_id": "b", "notches": [{"driver": "growth_y1", "delta_sigma": -2}]},
        ],
    }

    out, prov = pit_backtest._apply_premc_seat_width_overrides(
        seats_res, {"seat_delta_mult": 0.75})

    values = agg._collect_driver_notches(out["seats"])["growth_y1"]
    assert values == [("a", 0.75), ("b", -1.5)]
    assert seats_res["seats"][0]["notches"][0]["delta_sigma"] == 1
    assert prov["applied"]["n_notches_scaled"] == 2


def test_variant_specs_include_baseline_and_combo():
    specs = sweep._variant_specs(
        driver_mults=(0.75,),
        seat_mults=(0.5,),
        combo_mults=(0.65,),
        include_exit_mult=True,
    )

    assert specs["notch"] is None
    assert specs["premc_driver_0.75"] == {
        "driver_sigma_mult": 0.75,
        "terminal_exit_multiple_sd_mult": 0.75,
    }
    assert specs["premc_seat_0.50"] == {"seat_delta_mult": 0.5}
    assert specs["premc_driver_seat_0.65"] == {
        "driver_sigma_mult": 0.65,
        "seat_delta_mult": 0.65,
        "terminal_exit_multiple_sd_mult": 0.65,
    }
