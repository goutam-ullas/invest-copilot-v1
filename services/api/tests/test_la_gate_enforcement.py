"""Phase 2 of the LA remediation plan — enforce gates the code already describes.

F12: every scenario check validated the agent's OWN ECHO of the tool outputs
(`per_scenario_method_prices` / `per_scenario_blended_prices`), while the
authoritative deterministic result recorded at
`run_overrides["scenario_valuation_<name>"]` was written and never read. So an
internally consistent fabrication passed monotonicity, separation and ordering
alike. These tests pin the external comparison.
"""
from __future__ import annotations

import pytest

from app.engines import analyst_tools as at


def _recorded(scen, dcf=100.0, fwd=110.0, peer=105.0, cpt=115.0, blended=107.0):
    return {
        "scenario": scen, "dcf_price": dcf, "forward_pe_price": fwd,
        "peer_price": peer, "consensus_pt_price": cpt, "blended_price": blended,
    }


def test_a_consistent_fabrication_is_now_caught():
    """The motivating case. The agent echoes a clean, monotonic, well-separated
    triad — every pre-existing gate passes — but the numbers are not the ones
    run_scenario_valuation produced."""
    params = {
        "per_scenario_blended_prices": {"bear": 80.0, "base": 100.0, "bull": 130.0},
    }
    run_overrides = {
        "scenario_valuation_bear": _recorded("bear", blended=150.0),   # real bear was 150
        "scenario_valuation_base": _recorded("base", blended=100.0),
        "scenario_valuation_bull": _recorded("bull", blended=130.0),
    }
    errs = at._echo_vs_recorded_errors(params, run_overrides)
    assert len(errs) == 1
    assert "per_scenario_blended_prices.bear" in errs[0]
    assert "150.00" in errs[0]


def test_a_faithful_echo_passes():
    params = {
        "per_scenario_blended_prices": {"bear": 90.0, "base": 107.0, "bull": 120.0},
        "per_scenario_method_prices": {"base": {"dcf": 100.0, "forward_pe": 110.0}},
    }
    run_overrides = {
        "scenario_valuation_bear": _recorded("bear", blended=90.0),
        "scenario_valuation_base": _recorded("base", blended=107.0),
        "scenario_valuation_bull": _recorded("bull", blended=120.0),
    }
    assert at._echo_vs_recorded_errors(params, run_overrides) == []


def test_rounding_drift_is_tolerated_but_invention_is_not():
    """The agent retypes rounded figures, so small drift is transcription. The
    tolerance has to be loose enough not to punish that and tight enough to catch a
    number that was not computed."""
    ro = {"scenario_valuation_base": _recorded("base", blended=107.0)}
    ok = at._echo_vs_recorded_errors(
        {"per_scenario_blended_prices": {"base": 107.9}}, ro)      # 0.8% — rounding
    assert ok == []
    bad = at._echo_vs_recorded_errors(
        {"per_scenario_blended_prices": {"base": 118.0}}, ro)      # 10% — invention
    assert len(bad) == 1


def test_per_method_drift_is_caught_not_just_the_blend():
    """A blend can land right while a leg inside it was misreported."""
    ro = {"scenario_valuation_base": _recorded("base", dcf=100.0, blended=107.0)}
    errs = at._echo_vs_recorded_errors(
        {"per_scenario_blended_prices": {"base": 107.0},
         "per_scenario_method_prices": {"base": {"dcf": 140.0}}}, ro)
    assert len(errs) == 1 and "base.dcf" in errs[0] and "dcf_price" in errs[0]


def test_a_missing_recording_is_silent_here():
    """`run_scenario_valuation` may legitimately not have run for a scenario, and a
    MISSING recording is already caught by the pipeline-stage checks. Firing here
    too would double-report the same defect and punish a legitimate path."""
    params = {"per_scenario_blended_prices": {"bear": 80.0, "base": 100.0}}
    assert at._echo_vs_recorded_errors(params, {}) == []


def test_no_echo_at_all_is_silent_here():
    ro = {"scenario_valuation_base": _recorded("base")}
    assert at._echo_vs_recorded_errors({}, ro) == []


def test_junk_values_never_raise():
    ro = {"scenario_valuation_base": _recorded("base", blended="abc"),
          "scenario_valuation_bear": "not-a-dict"}
    out = at._echo_vs_recorded_errors(
        {"per_scenario_blended_prices": {"base": None, "bear": float("nan")},
         "per_scenario_method_prices": {"base": {"dcf": -5}}}, ro)
    assert out == []


def test_the_check_is_wired_into_the_reconciler_not_just_defined():
    """A gate that exists but is never called is the exact failure this fixes."""
    import inspect
    src = inspect.getsource(at._reconcile_scenario_pipeline_checks)
    assert "_echo_vs_recorded_errors" in src


def test_the_gate_can_be_disabled_but_defaults_on(monkeypatch):
    monkeypatch.setattr(at, "_RECONCILE_ECHO_VS_RECORDED", False)
    ro = {"scenario_valuation_base": _recorded("base", blended=107.0)}
    assert at._echo_vs_recorded_errors(
        {"per_scenario_blended_prices": {"base": 999.0}}, ro) == []
    assert at._RECONCILE_ECHO_VS_RECORDED is False  # restored by monkeypatch


def test_every_blend_method_has_a_recorded_key_to_compare_against():
    """If a weighted method had no recording key, its echo would be unverifiable
    and silently skipped — the same blind spot in miniature."""
    for name, w in at._DEFAULT_METHOD_WEIGHTS.items():
        if w > 0 and name != "peg":
            assert name in at._ECHO_METHOD_KEYS, f"{name} echo is unverifiable"


# ---------------------------------------------------------------------------
# F11 — machine-authored fields must be legible, not implied
# ---------------------------------------------------------------------------

from app.engines import lead_analyst as la  # noqa: E402


def test_a_fully_agent_authored_verdict_reports_as_such():
    a = la.summarize_authorship({
        "_narrative_source": "llm_post_reconcile",
        "caveats": [{"description": "x", "signal_source": "agent"}],
    })
    assert a["fully_agent_authored"] is True
    assert a["n_machine_authored"] == 0


def test_a_template_thesis_is_named_not_hidden():
    """The composer runs AFTER finalize and replaces the agent's draft, so a
    canonical-template thesis is not the agent's words even though it ships in the
    agent's voice."""
    a = la.summarize_authorship({"_narrative_source": "canonical_template"})
    assert a["fields"]["thesis"] == "machine:canonical_template"
    assert "thesis" in a["machine_authored_fields"]
    assert a["fully_agent_authored"] is False


def test_a_synthesized_falsifier_is_recorded():
    """The one synthesized field that previously left no trace anywhere."""
    a = la.summarize_authorship({
        "_narrative_source": "llm_post_reconcile",
        "_falsifier_source": "synthesized_from_bear_case",
    })
    assert a["fields"]["falsifier"].startswith("machine:")
    assert a["n_machine_authored"] == 1


def test_synthesized_caveats_are_counted_against_the_total():
    a = la.summarize_authorship({
        "_narrative_source": "llm_post_reconcile",
        "caveats": [
            {"signal_source": "adversarial_synthesis"},
            {"signal_source": "adversarial_synthesis"},
            {"signal_source": "agent"},
        ],
    })
    assert a["fields"]["caveats"] == "machine:2_of_3_synthesized"


def test_frame_synthesized_drivers_are_flagged():
    a = la.summarize_authorship({
        "_narrative_source": "llm_post_reconcile", "_driver_source": "frame_synth"})
    assert a["fields"]["narrative_drivers"] == "machine:frame_synth"
    # a real filing seed is NOT synthesis
    b = la.summarize_authorship({
        "_narrative_source": "llm_post_reconcile", "_driver_source": "filing_seed"})
    assert b["fields"]["narrative_drivers"] == "agent"


def test_authorship_never_raises_and_never_blocks():
    """An observability field must not be able to fail a verdict. Synthesis is a
    legitimate degradation path — the fix is labelling it, not suppressing the row."""
    for junk in (None, "x", 42, {"caveats": "not-a-list"}, {}):
        assert isinstance(la.summarize_authorship(junk), dict)


def test_authorship_is_actually_persisted():
    import inspect
    src = inspect.getsource(la)
    assert '"authorship": summarize_authorship(verdict)' in src
