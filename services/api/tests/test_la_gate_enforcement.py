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
    """No composer marker at all — the agent's draft shipped untouched."""
    a = la.summarize_authorship({
        "caveats": [{"description": "x", "signal_source": "agent"}],
    })
    assert a["fully_agent_authored"] is True
    assert a["n_machine_authored"] == 0


def test_the_composer_path_is_machine_authored_not_agent_authored():
    """The mapping this whole field turns on, and it runs the opposite way to how
    the marker names read.

    `llm_post_reconcile` is the NORMAL production path: a separate composer LLM
    regenerates thesis / why_now / variant_perception wholesale after finalize,
    replacing the agent's draft. Calling that "agent" reported essentially every
    healthy row as fully agent-authored — which is precisely the claim F11 exists
    to stop the artifact making, so the field would have shipped vacuous."""
    a = la.summarize_authorship({"_narrative_source": "llm_post_reconcile"})
    assert a["fields"]["thesis"] == "machine:llm_composer"
    assert a["fully_agent_authored"] is False


def test_the_fallback_paths_are_the_ones_that_keep_the_agents_own_words():
    """The counterpart, and the reason the first cut got this backwards.
    `agent_draft_fallback` and `error_fallback` mean the composer failed, so the
    agent's OWN prose survived to publication. They read like degradations; for
    authorship they are the only genuinely agent-authored outcomes."""
    for src in ("agent_draft_fallback", "error_fallback"):
        a = la.summarize_authorship({"_narrative_source": src})
        assert a["fields"]["thesis"] == "agent", src
        assert a["fully_agent_authored"] is True, src


def test_a_template_thesis_is_named_not_hidden():
    """The most machine-authored outcome: the composer failed validation and a
    deterministic template shipped in the agent's voice."""
    a = la.summarize_authorship({"_narrative_source": "canonical_template"})
    assert a["fields"]["thesis"] == "machine:canonical_template"
    assert "thesis" in a["machine_authored_fields"]
    assert a["fully_agent_authored"] is False


def test_an_unrecognised_narrative_source_defaults_to_machine():
    """Fail closed: a marker this map has not been taught is not evidence of agent
    authorship, and silently crediting the agent is the failure mode that matters."""
    a = la.summarize_authorship({"_narrative_source": "some_future_path"})
    assert a["fields"]["thesis"] == "machine:some_future_path"


def test_a_synthesized_falsifier_is_recorded():
    """The one synthesized field that previously left no trace anywhere."""
    a = la.summarize_authorship({
        "_falsifier_source": "synthesized_from_bear_case",
    })
    assert a["fields"]["falsifier"].startswith("machine:")
    assert a["n_machine_authored"] == 1


def test_synthesized_caveats_are_counted_against_the_total():
    a = la.summarize_authorship({
        "caveats": [
            {"signal_source": "adversarial_synthesis"},
            {"signal_source": "adversarial_synthesis"},
            {"signal_source": "agent"},
        ],
    })
    assert a["fields"]["caveats"] == "machine:2_of_3_synthesized"


def test_any_substituted_driver_set_is_flagged():
    """Both fallback sources mean the agent's own drivers were empty or invalid and
    finalize adopted a substitute. `filing_seed` is pre-extracted by the pipeline,
    not authored by the agent, so it is machine authorship too."""
    for src in ("frame_synth", "filing_seed"):
        a = la.summarize_authorship({"_driver_source": src})
        assert a["fields"]["narrative_drivers"] == f"machine:{src}", src
        assert a["fully_agent_authored"] is False, src


def test_the_driver_marker_is_actually_written_by_finalize():
    """Regression pin. `_driver_source` was read here but never written — the
    adoption source lived in a local that only reached a log line, so
    frame-synthesized drivers always reported as agent-authored. Asserting on the
    write site because the fallback needs a full finalize run to reach."""
    import inspect
    from app.engines import analyst_tools as _at
    src = inspect.getsource(_at)
    assert 'params["_driver_source"] = _adopted_src' in src


def test_authorship_never_raises_and_never_blocks():
    """An observability field must not be able to fail a verdict. Synthesis is a
    legitimate degradation path — the fix is labelling it, not suppressing the row."""
    for junk in (None, "x", 42, {"caveats": "not-a-list"}, {}):
        assert isinstance(la.summarize_authorship(junk), dict)


def test_authorship_is_actually_persisted():
    import inspect
    src = inspect.getsource(la)
    assert '"authorship": summarize_authorship(verdict)' in src
