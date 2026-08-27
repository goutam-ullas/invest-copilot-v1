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
    """5 valid mixed-direction drivers — passes every validation rule.

    `maps_to` became required when driver magnitudes stopped being asserted
    and started being measured. The `magnitude_dollar` values below are kept
    deliberately: they exercise the path where an agent still sends one, and
    it must be set aside as `magnitude_dollar_asserted` rather than published.
    """
    return [
        {
            "name": "Datacenter rev growth FY27",
            "maps_to": "base_growth",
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
            "maps_to": "margin_y5",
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
            "maps_to": "margin_y5",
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
            "maps_to": "base_growth",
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
            "maps_to": "margin_y5",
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
        # `quality_narrative` became REQUIRED on 2026-05-16 (c7c566f7); this
        # fixture predates it (84737819, 2026-05-08), so every test through
        # this helper had been failing on a missing field rather than on the
        # driver behaviour it was written to guard. Satisfies the validator:
        # >=200 chars, >=3 numeric citations, no tone words.
        "quality_narrative": (
            "Revenue grew from $52.9B to $64.7B over three years while operating "
            "margin moved 41.2% to 44.8%. Datacenter segment capex rose to $19.4B, "
            "absorbing most of the 1.8x increase in group capital spend. Buybacks "
            "returned $12.1B against $28.6B of free cash flow. Management met or "
            "exceeded revenue guidance in 7 of the last 8 quarters."
        ),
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
    # Every driver names the model input it acts through — that is what makes
    # it measurable. No published magnitude yet: the tornado supplies it.
    assert all(d["maps_to"] for d in persisted)
    assert not any("magnitude_dollar" in d for d in persisted)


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


def test_a_tiny_asserted_magnitude_no_longer_rejects_the_driver():
    """A |magnitude| < $0.50 used to drop the driver. The figure is no longer
    the agent's to give, so its size says nothing about whether the driver
    matters — the measured move decides that."""
    drivers = _good_drivers()
    drivers[0] = dict(drivers[0])
    drivers[0]["magnitude_dollar"] = 0.10
    cleaned, err = _validate_narrative_drivers(drivers)
    assert err is None
    assert cleaned[0]["magnitude_dollar_asserted"] == 0.10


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


def test_validation_does_not_reorder_drivers():
    """Ordering moved to `rank_by_measured_impact`. Sorting here would have to
    use the agent's asserted figure — the number this change exists to stop
    trusting — and at validation time nothing has been measured yet."""
    submitted = _good_drivers()
    cleaned, err = _validate_narrative_drivers(submitted)
    assert err is None
    assert [d["name"] for d in cleaned] == [d["name"] for d in submitted]


def test_validate_narrative_drivers_happy_path():
    cleaned, err = _validate_narrative_drivers(_good_drivers())
    assert err is None
    assert cleaned is not None
    assert len(cleaned) == 5
    assert sum(1 for d in cleaned if d["direction"] == "up") == 3
    assert sum(1 for d in cleaned if d["direction"] == "down") == 2


# ---------------------------------------------------------------------------
# Bug 6 — persist_verdict salvages drivers from verdict params when the
# agentic loop's force-accept path bypasses the run_overrides bridge.
# ---------------------------------------------------------------------------
#
# Failure mode (observed in prod, NVDA refresh post-`e47ac8ca`):
# the agent submitted finalize_report missing the new required
# `narrative_sensitivity_drivers` parameter; reconciler returned
# `narrative_sensitivity_drivers invalid: Need 4-8 narrative drivers;
# got 0`. The agent retried; LA completed with view=POSITIVE,
# conviction=50; persisted `checklist_json.narrative_sensitivity` was
# null even though the retry must have succeeded.
#
# Two narrow paths can produce that gap:
#   (a) The handler writes drivers to `run_overrides[
#       "narrative_sensitivity"]` only AFTER validation passes. Under
#       the agentic loop's force-accept (retry cap exceeded), the loop
#       returns the agent's last_finalize_attempt verbatim WITHOUT
#       re-entering the handler — so even valid drivers in the last
#       attempt never reach run_overrides if they were rejected on
#       earlier reasons (e.g. unrelated reconciler failures).
#   (b) The retry that finally succeeded validation but reconciler
#       returned errors elsewhere — drivers ARE in run_overrides on the
#       happy path, but fall back to NULL when force-accept fires.
#
# Persistence-layer salvage closes both paths.


def test_persist_verdict_salvages_drivers_from_verdict_when_run_overrides_missing(
    monkeypatch,
):
    """Force-accept simulation: verdict has the agent's params (drivers
    array) but run_overrides is empty. persist_verdict must re-validate
    drivers from verdict and surface them on checklist_json."""
    captured: dict = {}

    def _fake_write_research(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        _fake_write_research,
    )
    # Stub fetch_consensus_signals — out of scope for this test, must
    # not raise.
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )

    # Mock the post-write row-existence check (uses get_engine() directly)
    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return (1,)
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    class _StubEng:
        def connect(self):
            return _StubConn()

    monkeypatch.setattr("app.db.get_engine", lambda: _StubEng())

    # Stub mark_refreshed (best-effort, must not raise in test)
    monkeypatch.setattr(
        "app.engines.symbol_priority.mark_refreshed",
        lambda *a, **k: None,
    )

    from app.engines.lead_analyst import persist_verdict

    drivers = _good_drivers()
    verdict = {
        "view": "POSITIVE",
        "conviction_score": 50,
        "thesis": "Test thesis",
        "target_base": 110.0,
        "target_low": 80.0,
        "target_high": 140.0,
        # Force-accept path: run_overrides is empty (handler write never
        # happened) but the agent's last_finalize_attempt is captured
        # verbatim on the verdict, including the drivers param.
        "run_overrides": {},
        "narrative_sensitivity_drivers": drivers,
        # Diagnostic fields the loop attaches on force-accept.
        "_reconciliation_forced": True,
        "_finalize_retries": 3,
    }

    ok = persist_verdict("NVDA", verdict, sector="Technology", price=100.0)
    assert ok is True

    persisted_checklist = captured["checklist_json"]
    persisted_drivers = persisted_checklist.get("narrative_sensitivity")
    assert isinstance(persisted_drivers, list)
    assert len(persisted_drivers) == 5
    # Validation is the same helper used everywhere else, so the salvaged
    # drivers carry a model input and no self-asserted magnitude.
    assert all(d["maps_to"] for d in persisted_drivers)
    assert not any("magnitude_dollar" in d for d in persisted_drivers)


def test_persist_verdict_prefers_run_overrides_when_both_present(monkeypatch):
    """Happy path: handler-write succeeded, drivers already in
    run_overrides. The salvage fallback must not clobber them — even if
    `verdict.narrative_sensitivity_drivers` is also populated (the agent
    echoes its inputs), `run_overrides` is the source of truth because
    it carries the cleaned + validated form."""
    captured: dict = {}
    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        lambda **kwargs: captured.update(kwargs),
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )

    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return (1,)
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(
        "app.db.get_engine",
        lambda: type("E", (), {"connect": lambda self: _StubConn()})(),
    )
    monkeypatch.setattr(
        "app.engines.symbol_priority.mark_refreshed",
        lambda *a, **k: None,
    )

    from app.engines.analyst_tools import _validate_narrative_drivers
    from app.engines.lead_analyst import persist_verdict

    cleaned, _ = _validate_narrative_drivers(_good_drivers())
    verdict = {
        "view": "POSITIVE",
        "conviction_score": 65,
        "thesis": "Test",
        "target_base": 110.0,
        "run_overrides": {"narrative_sensitivity": cleaned},
        # Same drivers also on the verdict; salvage path must NOT run.
        "narrative_sensitivity_drivers": _good_drivers(),
    }
    ok = persist_verdict("NVDA", verdict, sector="Technology", price=100.0)
    assert ok is True

    persisted_drivers = captured["checklist_json"].get("narrative_sensitivity")
    # Identity check: came from run_overrides, not re-cleaned from verdict.
    assert persisted_drivers is cleaned


def test_persist_verdict_no_drivers_anywhere_writes_null(monkeypatch):
    """Worst case: agent never produced valid drivers AND run_overrides
    is empty. Persistence proceeds — checklist.narrative_sensitivity is
    null and the frontend's NarrativeSensitivityChart degrades to its
    existing "no data yet" state. We do NOT want to fail the LA run for
    this — it's an observability gap, not a correctness gap."""
    captured: dict = {}
    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        lambda **kwargs: captured.update(kwargs),
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )

    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return (1,)
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(
        "app.db.get_engine",
        lambda: type("E", (), {"connect": lambda self: _StubConn()})(),
    )
    monkeypatch.setattr(
        "app.engines.symbol_priority.mark_refreshed",
        lambda *a, **k: None,
    )

    from app.engines.lead_analyst import persist_verdict

    verdict = {
        "view": "NEUTRAL",
        "conviction_score": 40,
        "thesis": "Test",
        "target_base": 100.0,
        "run_overrides": {},
        # Last-attempt drivers were INVALID (only 2 — below 4-minimum).
        "narrative_sensitivity_drivers": _good_drivers()[:2],
    }
    ok = persist_verdict("XYZ", verdict, sector="Technology", price=95.0)
    assert ok is True

    persisted_drivers = captured["checklist_json"].get("narrative_sensitivity")
    assert persisted_drivers is None


def test_persist_verdict_skips_salvage_when_verdict_field_invalid_type(
    monkeypatch,
):
    """Defensive: agent passes a string or dict (wrong type) instead of
    a list. Salvage must skip cleanly and not raise."""
    captured: dict = {}
    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        lambda **kwargs: captured.update(kwargs),
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )

    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return (1,)
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(
        "app.db.get_engine",
        lambda: type("E", (), {"connect": lambda self: _StubConn()})(),
    )
    monkeypatch.setattr(
        "app.engines.symbol_priority.mark_refreshed",
        lambda *a, **k: None,
    )

    from app.engines.lead_analyst import persist_verdict

    for bad in ("not a list", {"oops": True}, 42):
        verdict = {
            "view": "NEUTRAL",
            "conviction_score": 50,
            "thesis": "Test",
            "target_base": 100.0,
            "run_overrides": {},
            "narrative_sensitivity_drivers": bad,
        }
        ok = persist_verdict("XYZ", verdict, sector="Technology", price=95.0)
        assert ok is True
        assert captured["checklist_json"].get("narrative_sensitivity") is None


# ---------------------------------------------------------------------------
# End-to-end finalize → persistence bridging
# ---------------------------------------------------------------------------


def test_finalize_writes_run_overrides_then_persist_reads_them(monkeypatch):
    """Integration: invoke `_handle_finalize_report` with valid drivers,
    then call `persist_verdict` passing the same `run_overrides` dict on
    the verdict. The persisted checklist must contain the cleaned drivers
    end-to-end, exercising the production happy path one closure-step at
    a time."""
    captured: dict = {}
    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        lambda **kwargs: captured.update(kwargs),
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )

    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return (1,)
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(
        "app.db.get_engine",
        lambda: type("E", (), {"connect": lambda self: _StubConn()})(),
    )
    monkeypatch.setattr(
        "app.engines.symbol_priority.mark_refreshed",
        lambda *a, **k: None,
    )

    run_overrides: dict = {}
    finalize_result = _handle_finalize_report(
        _baseline_finalize_params(), run_overrides=run_overrides,
    )
    assert finalize_result["ok"] is True
    # Phase L2 contract — cleaned drivers landed in run_overrides.
    assert isinstance(run_overrides.get("narrative_sensitivity"), list)

    from app.engines.lead_analyst import persist_verdict

    verdict = dict(finalize_result.get("verdict") or {})
    verdict["run_overrides"] = run_overrides

    ok = persist_verdict("NVDA", verdict, sector="Technology", price=100.0)
    assert ok is True

    persisted_drivers = captured["checklist_json"].get("narrative_sensitivity")
    assert isinstance(persisted_drivers, list)
    assert len(persisted_drivers) == 5
    # Same identity as run_overrides (no re-validation needed on happy path).
    assert persisted_drivers is run_overrides["narrative_sensitivity"]


# ---------------------------------------------------------------------------
# Phase L2 follow-up — seed candidates surface in retry error response so the
# agent has them in its current turn's context without re-reading the briefing.
# ---------------------------------------------------------------------------


def test_finalize_retry_error_includes_seed_candidates_when_present():
    """When `run_overrides["_narrative_seed_candidates"]` is populated and
    the agent submits empty drivers, the rejection response must echo the
    candidates so the retry has them inline."""
    seed = [
        {
            "name": "Datacenter rev growth FY27",
            "direction": "up",
            "magnitude_dollar": 28.5,
            "source": "scenario_delta",
            "mechanism": "Bull case models 45% datacenter CAGR vs base 32%; +13pp lifts FY27 rev.",
        },
        {
            "name": "Blackwell ASP discount risk",
            "direction": "down",
            "magnitude_dollar": -14.2,
            "source": "risk_factor",
            "mechanism": "Custom-silicon competition forces 8-12% Blackwell ASP cuts.",
        },
        {
            "name": "AI capex deceleration FY27",
            "direction": "down",
            "magnitude_dollar": -11.4,
            "source": "risk_factor",
            "mechanism": "Hyperscaler digestion phase cuts industry capex 15% YoY.",
        },
    ]
    params = _baseline_finalize_params(drivers=[])  # empty → reject
    run_overrides: dict = {"_narrative_seed_candidates": seed}

    result = _handle_finalize_report(params, run_overrides=run_overrides)

    assert result["ok"] is False
    assert "seed_candidates" in result
    assert result["seed_candidates"] == seed
    # Instruction now references the seed_candidates field.
    assert "seed_candidates" in result["instruction"].lower() or "VERBATIM" in result["instruction"]


def test_finalize_retry_error_omits_seed_candidates_when_absent():
    """When run_overrides has no seed candidates, the response carries no
    seed_candidates field — graceful degradation."""
    params = _baseline_finalize_params(drivers=[])
    run_overrides: dict = {}  # no seed list

    result = _handle_finalize_report(params, run_overrides=run_overrides)

    assert result["ok"] is False
    assert "seed_candidates" not in result
    # Points the agent at the tool that records drivers, not at a finalize param.
    assert "submit_narrative_sensitivity" in result["instruction"]
    assert "maps_to" in result["instruction"]


# ---------------------------------------------------------------------------
# Phase GG4 — agent-stubbornness auto-fallback. When the agent submits empty
# drivers AND the seed has 4+ valid mixed-direction items, accept the seed
# verbatim instead of rejecting. Mirrors the caveats synthesis fallback
# (commit 37e40e05) for symbols where the LLM keeps refusing on retries.
# ---------------------------------------------------------------------------


def _good_seed():
    """A 5-driver seed (4 up + 1 down) — meets validator requirements."""
    return [
        {"name": "Datacenter rev growth FY27", "direction": "up",
         "magnitude_dollar": 28.5, "source": "scenario_delta",
         "mechanism": "Bull case models 45% datacenter CAGR vs base 32%; +13pp lifts FY27 rev."},
        {"name": "Cloud capex returns risk", "direction": "down",
         "magnitude_dollar": -16.0, "source": "risk_factor",
         "mechanism": "Investing massive AI infrastructure spend; if AI demand growth diverges from CAPEX assumptions, returns may disappoint."},
        {"name": "Microsoft 365 Copilot expansion", "direction": "up",
         "magnitude_dollar": 28.5, "source": "opportunity",
         "mechanism": "Filing emphasizes Copilot as key driver of substantive productivity gains; growth depends on AI-enabled tools across user base."},
        {"name": "Open source AI commoditization", "direction": "down",
         "magnitude_dollar": -14.0, "source": "risk_factor",
         "mechanism": "Competitors develop open-source AI models, leveraging integrated revenue to fund development without bearing full R&D costs."},
        {"name": "OpenAI exclusive partnership moat", "direction": "up",
         "magnitude_dollar": 28.5, "source": "opportunity",
         "mechanism": "Microsoft holds exclusive rights to OpenAI IP including models and infrastructure; right of first refusal on new capacity."},
    ]


def test_finalize_auto_fallback_fires_when_agent_empty_and_seed_valid():
    """Agent submits nsd=[]; seed has 5 valid drivers — auto-accept seed."""
    params = _baseline_finalize_params(drivers=[])
    run_overrides: dict = {"_narrative_seed_candidates": _good_seed()}

    result = _handle_finalize_report(params, run_overrides=run_overrides)

    # Did NOT reject. Drivers came from seed.
    assert result.get("ok") is not False  # may be True or unset; not False
    # Verified persistence path:
    assert isinstance(run_overrides.get("narrative_sensitivity"), list)
    assert len(run_overrides["narrative_sensitivity"]) >= 4
    assert run_overrides.get("_narrative_seed_used_as_fallback") is True


def test_finalize_auto_fallback_does_not_fire_when_agent_provides_drivers():
    """Agent submitted valid drivers — fallback should NOT activate."""
    params = _baseline_finalize_params()  # default = 4 good drivers
    run_overrides: dict = {"_narrative_seed_candidates": _good_seed()}

    result = _handle_finalize_report(params, run_overrides=run_overrides)
    assert result.get("ok") is not False
    # Agent's drivers persisted, NOT seed.
    assert run_overrides.get("_narrative_seed_used_as_fallback") is None


def test_finalize_auto_fallback_does_not_fire_when_seed_invalid():
    """Seed exists but only has 2 items (<4 floor) — fallback skipped, normal rejection."""
    params = _baseline_finalize_params(drivers=[])
    run_overrides: dict = {
        "_narrative_seed_candidates": _good_seed()[:2],  # only 2 items
    }

    result = _handle_finalize_report(params, run_overrides=run_overrides)
    assert result.get("ok") is False
    assert any("narrative_sensitivity_drivers" in e for e in result["errors"])
    assert run_overrides.get("_narrative_seed_used_as_fallback") is None


def test_finalize_auto_fallback_does_not_fire_when_seed_one_direction():
    """Seed has 5 items but all 'up' — fails mix check, falls through to rejection."""
    params = _baseline_finalize_params(drivers=[])
    one_direction_seed = [d for d in _good_seed() if d["direction"] == "up"]
    # 3 up items; pad with 2 more up
    one_direction_seed.extend([
        dict(one_direction_seed[0], name=f"Extra up driver number {i}")
        for i in range(2)
    ])
    run_overrides: dict = {"_narrative_seed_candidates": one_direction_seed}

    result = _handle_finalize_report(params, run_overrides=run_overrides)
    assert result.get("ok") is False
    assert run_overrides.get("_narrative_seed_used_as_fallback") is None


# ---------------------------------------------------------------------------
# (E) The agent authors drivers; the engine measures them
#
# On every audited run `authorship.narrative_drivers` read "machine:filing_seed"
# — the agent never authored a driver list on any of eleven symbols. It was not
# refusing: the prompt taught a shape the schema no longer accepted (an invented
# `magnitude_dollar`, no `maps_to`), so an authored list could not validate.
# ---------------------------------------------------------------------------

from app.engines.analyst_tools import (          # noqa: E402
    _validate_narrative_drivers, _attach_inferred_maps_to,
    _handle_submit_narrative_sensitivity,
)


def _authored(**over) -> list[dict]:
    base = [
        {"name": "Datacenter rev growth FY27", "maps_to": "base_growth",
         "direction": "up", "source": "scenario_delta",
         "mechanism": "Bull models 45% datacenter CAGR vs base 32%; lifts FY27 revenue."},
        {"name": "Blackwell ASP discount risk", "maps_to": "margin_y5",
         "direction": "down", "source": "risk_factor",
         "mechanism": "Competitive discounting forces ASP cuts; compresses gross profit."},
        {"name": "Multiple re-rating to peer median", "maps_to": "exit_multiple",
         "direction": "down", "source": "scenario_delta",
         "mechanism": "Exit multiple reverts from 34x toward the 26x peer median."},
        {"name": "Cost of capital relief FY27", "maps_to": "wacc",
         "direction": "up", "source": "macro",
         "mechanism": "Rate path eases 75bps; long-dated cash flows re-rate upward."},
    ]
    for d in base:
        d.update(over)
    return base


def test_a_driver_without_a_model_input_is_rejected():
    """`maps_to` is the load-bearing field — it is what makes a driver
    measurable instead of asserted."""
    drivers = _authored()
    drivers[0].pop("maps_to")
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert "maps_to" in err


def test_a_typed_dollar_impact_is_kept_aside_not_published():
    """It used to be REQUIRED and the agent computed it as price x a
    categorical band, which is why five of eight drivers arrived with the
    same figure. It is now optional and never authoritative."""
    drivers = _authored()
    drivers[0]["magnitude_dollar"] = 28.5
    cleaned, err = _validate_narrative_drivers(drivers)
    assert err is None
    assert cleaned[0]["magnitude_dollar_asserted"] == 28.5
    assert "magnitude_dollar" not in cleaned[0], "the engine fills this, measured"


def test_a_sign_that_contradicts_direction_is_still_caught():
    drivers = _authored()
    drivers[0]["magnitude_dollar"] = -28.5      # direction is "up"
    cleaned, err = _validate_narrative_drivers(drivers)
    assert cleaned is None
    assert "contradicts" in err


def test_machine_built_drivers_get_inferred_inputs_and_keep_the_unmappable():
    """Seeds are extracted from filings and frame synthesis is deterministic,
    so neither can state a `maps_to`. What cannot be mapped is KEPT without
    one and publishes as unmeasured — the name is real, it came out of the
    filing, and deleting it would hide a driver rather than decline to price
    it. On the real NVDA seed list exactly one of eight ("CUDA Ecosystem
    Moat") maps to nothing; the other seven measure fine."""
    seed = [
        {"name": "Enterprise AI adoption wave", "direction": "up", "source": "opportunity",
         "mechanism": "Adoption broadens demand across the installed base."},
        {"name": "Discount rate pressure", "direction": "down", "source": "macro",
         "mechanism": "Cost of capital rises with the rate path over the period."},
        # Verbatim from the NVDA run. "moat" points at exit_multiple and
        # "long-term" at terminal_growth; neither wins by enough, so the
        # inference abstains rather than guessing.
        {"name": "CUDA Ecosystem Moat \u2013 6,000 Applications and Developer Lock-In (long-term)",
         "direction": "up", "source": "opportunity",
         "mechanism": "Filing explicitly states CUDA development platform runs on all "
                      "NVIDIA GPUs with hundreds of domain-specific software libraries, "
                      "frameworks, SDKs, and APIs and supports 6,000 applications."},
    ]
    out = _attach_inferred_maps_to(seed)
    names = [d["name"] for d in out]
    assert any(n.startswith("CUDA Ecosystem Moat") for n in names), \
        "unmappable driver is kept, not deleted"
    cuda = next(d for d in out if d["name"].startswith("CUDA"))
    assert "maps_to" not in cuda, "kept, but not given an invented mapping"
    assert {d.get("maps_to") for d in out} == {"base_growth", "wacc", None}
    # and one unmappable entry must not reject the batch on the machine path
    padded = out + [
        {"name": "Membership fee increase", "direction": "up", "source": "opportunity",
         "maps_to": "base_growth",
         "mechanism": "Annual fee rises, lifting subscription revenue per member."}]
    cleaned, err = _validate_narrative_drivers(padded, allow_unmapped=True)
    assert err is None and len(cleaned) == 4
    assert sum(1 for d in cleaned if d["maps_to"] is None) == 1


def test_an_agents_own_mapping_is_never_overwritten_by_inference():
    drivers = _authored()
    drivers[0]["maps_to"] = "wacc"          # deliberately unlike the name
    out = _attach_inferred_maps_to(drivers)
    assert out[0]["maps_to"] == "wacc"


def test_finalize_reads_the_recorded_drivers_instead_of_the_payload():
    """The agent authors drivers in its own tool call. Re-typing them onto the
    terminal payload is what pushed it past the size the API could parse — and
    the field that got dropped was `quality_narrative`."""
    run_overrides: dict = {}
    rec = _handle_submit_narrative_sensitivity(
        {"drivers": _authored()}, run_overrides=run_overrides)
    assert rec["ok"] is True
    assert len(run_overrides["narrative_sensitivity"]) == 4

    params = _baseline_finalize_params()
    params.pop("narrative_sensitivity_drivers")      # NOT resent, as instructed
    result = _handle_finalize_report(params, run_overrides=run_overrides)
    assert result["ok"] is True, result
    assert result["verdict"]["_driver_source"] == "agent_tool"


def test_the_tool_reports_which_inputs_were_claimed():
    """Four names on one input is one finding written four ways."""
    drivers = _authored()
    for d in drivers:
        d["maps_to"] = "base_growth"
        d["direction"] = "up"
    drivers[1]["direction"] = "down"
    out = _handle_submit_narrative_sensitivity({"drivers": drivers}, run_overrides={})
    assert out["inputs_claimed"] == {"base_growth": 4}
    assert out["shared_inputs"] == {"base_growth": 4}
    assert "non-additive" in out["instruction"]
