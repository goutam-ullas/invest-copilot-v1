"""Tests for Phase L2 — narrative_sensitivity_drivers required on finalize_report.

Covers the three orthogonal enforcement techniques:
  - shared `_validate_narrative_drivers` helper (rules)
  - finalize_report rejects missing / malformed driver payloads
  - standalone submit_narrative_sensitivity remains backward-compatible
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import (
    _handle_finalize_report,
    _handle_submit_narrative_sensitivity,
    _validate_narrative_drivers,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _good_drivers() -> list[dict]:
    """5 valid mixed-direction drivers — passes every validation rule."""
    return [
        {
            "name": "Datacenter rev growth FY27",
            "mechanism": (
                "Bull case models 45% datacenter CAGR vs base 32%; "
                "+13pp lifts FY27 rev meaningfully."
            ),
            "magnitude_dollar": 28.5,
            "direction": "up",
            "source": "scenario_delta",
        },
        {
            "name": "Blackwell ASP discount risk",
            "mechanism": (
                "Custom-silicon competition forces 8-12% Blackwell ASP "
                "cuts; compresses gross profit ~3pp."
            ),
            "magnitude_dollar": -14.2,
            "direction": "down",
            "source": "risk_factor",
        },
        {
            "name": "Gross margin (75% vs 72%)",
            "mechanism": (
                "Software/services mix lifts blended GM 300bps over plan; "
                "FCF expansion compounds in terminal."
            ),
            "magnitude_dollar": 9.8,
            "direction": "up",
            "source": "scenario_delta",
        },
        {
            "name": "AI capex deceleration FY27",
            "mechanism": (
                "Hyperscaler digestion phase cuts industry capex 15% YoY; "
                "revenue growth steps down to 18%."
            ),
            "magnitude_dollar": -11.4,
            "direction": "down",
            "source": "risk_factor",
        },
        {
            "name": "Software attach rate",
            "mechanism": (
                "CUDA + DGX Cloud attach climbs 8pp; recurring software "
                "adds 200bps to terminal margin."
            ),
            "magnitude_dollar": 6.3,
            "direction": "up",
            "source": "opportunity",
        },
    ]


def _baseline_finalize_params(drivers: list[dict] | None = None) -> dict:
    """Minimum params accepted by the legacy (LA_RECONCILE_VERDICT off) path."""
    return {
        "conviction_score": 65,
        "target_base": 110.0,
        "target_low": 80.0,
        "target_high": 140.0,
        "thesis": "Test thesis.",
        "methodology_used": ["dcf"],
        "explanation_short": "Test summary.",
        "variant_perception": "Consensus underweights datacenter durability.",
        "narrative_sensitivity_drivers": drivers if drivers is not None else _good_drivers(),
    }


# ---------------------------------------------------------------------------
# (C) finalize_report enforcement
# ---------------------------------------------------------------------------


def test_finalize_report_rejects_missing_drivers():
    """No `narrative_sensitivity_drivers` param → finalize must reject."""
    params = _baseline_finalize_params(drivers=None)
    params.pop("narrative_sensitivity_drivers")
    run_overrides: dict = {}
    result = _handle_finalize_report(params, run_overrides=run_overrides)
    assert result["ok"] is False
    assert result["finalized"] is False
    assert result["reconciliation_ok"] is False
    assert any("narrative_sensitivity_drivers" in e for e in result["errors"])
    assert "REQUIRED" in result["instruction"]
    assert run_overrides.get("narrative_sensitivity") is None


def test_finalize_report_rejects_too_few_drivers():
    """3 drivers — below the 4-minimum floor."""
    drivers = _good_drivers()[:3]
    result = _handle_finalize_report(
        _baseline_finalize_params(drivers=drivers),
        run_overrides={},
    )
    assert result["ok"] is False
    assert any("4-8" in e or "Need 4-8" in e for e in result["errors"])


def test_finalize_report_rejects_too_many_drivers():
    """9 drivers — above the 8-maximum ceiling."""
    base = _good_drivers()
    # Add 4 more uniquely-named drivers to push past 8.
    extras = [
        {**base[0], "name": f"Extra driver number {i} fy27"}
        for i in range(4)
    ]
    drivers = base + extras
    assert len(drivers) == 9
    result = _handle_finalize_report(
        _baseline_finalize_params(drivers=drivers),
        run_overrides={},
    )
    assert result["ok"] is False


def test_finalize_report_rejects_all_one_direction():
    """5 upside-only drivers — both directions are required."""
    drivers = []
    for i, src in enumerate(_good_drivers()):
        d = dict(src)
        d["direction"] = "up"
        d["magnitude_dollar"] = abs(d["magnitude_dollar"]) + 0.1
        d["name"] = f"Upside driver {i} fy27"
        drivers.append(d)
    result = _handle_finalize_report(
        _baseline_finalize_params(drivers=drivers),
        run_overrides={},
    )
    assert result["ok"] is False
    assert any("downside" in e.lower() for e in result["errors"])


def test_finalize_report_accepts_valid_drivers():
    """Happy path: 5 valid mixed-direction drivers → finalize succeeds and
    persists into run_overrides for the downstream lead_analyst path."""
    run_overrides: dict = {}
    result = _handle_finalize_report(
        _baseline_finalize_params(),
        run_overrides=run_overrides,
    )
    assert result["ok"] is True, result
    assert result["finalized"] is True
    assert result["reconciliation_ok"] is True
    persisted = run_overrides.get("narrative_sensitivity")
    assert isinstance(persisted, list)
    assert len(persisted) == 5
    # Sorted by |magnitude| desc — top driver is the largest abs value.
    assert abs(persisted[0]["magnitude_dollar"]) >= abs(
        persisted[-1]["magnitude_dollar"]
    )


# ---------------------------------------------------------------------------
# (B) backward-compat — standalone submit_narrative_sensitivity still works
# ---------------------------------------------------------------------------


def test_submit_narrative_sensitivity_still_works():
    """Chat agents can still invoke the standalone tool independently."""
    run_overrides: dict = {}
    result = _handle_submit_narrative_sensitivity(
        {"drivers": _good_drivers()},
        run_overrides=run_overrides,
    )
    assert result["ok"] is True
    assert result["drivers_recorded"] == 5
    assert result["n_upside"] == 3
    assert result["n_downside"] == 2
    assert isinstance(run_overrides["narrative_sensitivity"], list)
    assert len(run_overrides["narrative_sensitivity"]) == 5


def test_submit_narrative_sensitivity_rejects_bad_payload():
    """Standalone tool surfaces the same validation errors via {error: ...}."""
    bad = _good_drivers()[:2]  # too few
    result = _handle_submit_narrative_sensitivity(
        {"drivers": bad},
        run_overrides={},
    )
    assert "error" in result


# ---------------------------------------------------------------------------
# Direct helper tests — each rule covered explicitly
# ---------------------------------------------------------------------------


def test_validate_narrative_drivers_too_few():
    cleaned, err = _validate_narrative_drivers(_good_drivers()[:3])
    assert cleaned is None
    assert err is not None and "4-8" in err


def test_validate_narrative_drivers_rejects_generic_single_word_name():
    drivers = _good_drivers()
    drivers[0] = dict(drivers[0])
    drivers[0]["name"] = "Growth"
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert err is not None and "generic" in err.lower()


def test_validate_narrative_drivers_rejects_short_mechanism():
    drivers = _good_drivers()
    drivers[0] = dict(drivers[0])
    drivers[0]["mechanism"] = "too short"
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert err is not None and "mechanism" in err.lower()


def test_validate_narrative_drivers_rejects_tiny_magnitude():
    drivers = _good_drivers()
    drivers[0] = dict(drivers[0])
    drivers[0]["magnitude_dollar"] = 0.10
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert err is not None and "magnitude" in err.lower()


def test_validate_narrative_drivers_rejects_sign_mismatch():
    drivers = _good_drivers()
    drivers[0] = dict(drivers[0])
    drivers[0]["direction"] = "down"  # but magnitude is +28.5
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert err is not None and "contradicts" in err.lower()


def test_validate_narrative_drivers_dedupes_by_name():
    drivers = _good_drivers()
    drivers[1] = dict(drivers[1])
    drivers[1]["name"] = drivers[0]["name"]  # duplicate
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert err is not None and "duplicate" in err.lower()


def test_validate_narrative_drivers_unknown_source_defaults_to_scenario_delta():
    drivers = _good_drivers()
    drivers[0] = dict(drivers[0])
    drivers[0]["source"] = "fictional_source"
    cleaned, err = _validate_narrative_drivers(drivers)
    assert err is None
    assert cleaned is not None
    # The driver with the changed source — find it back by original name
    name = drivers[0]["name"]
    matched = next(d for d in cleaned if d["name"] == name)
    assert matched["source"] == "scenario_delta"


def test_validate_narrative_drivers_sorts_by_abs_magnitude_desc():
    cleaned, err = _validate_narrative_drivers(_good_drivers())
    assert err is None
    mags = [abs(d["magnitude_dollar"]) for d in cleaned]
    assert mags == sorted(mags, reverse=True)


def test_validate_narrative_drivers_happy_path():
    cleaned, err = _validate_narrative_drivers(_good_drivers())
    assert err is None
    assert cleaned is not None
    assert len(cleaned) == 5
    assert sum(1 for d in cleaned if d["direction"] == "up") == 3
    assert sum(1 for d in cleaned if d["direction"] == "down") == 2
