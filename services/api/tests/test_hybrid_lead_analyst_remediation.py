"""Regression tests for the V14 Hybrid Lead Analyst assembly failures."""
from __future__ import annotations

from app.engines.lead_analyst import (
    _ensure_evidence_citations,
    _materialize_structured_evidence,
    _structured_completeness_errors,
    map_verdict_to_debate_format,
)
from app.engines.narrative_composer import _build_source_pool


def _blocks():
    bull = {"items": [
        {
            "title": "Copilot attach",
            "body": "Attach expansion increases recurring revenue.",
            "source_line": "10-K Item 7",
            "source_url": "https://www.sec.gov/example-bull-1",
        },
        {
            "title": "Azure AI mix",
            "body": "Premium AI compute improves workload economics.",
            "source_line": "10-K Item 7",
            "source_url": "https://www.sec.gov/example-bull-2",
        },
    ]}
    bear = {"items": [
        {
            "title": "Capex persistence",
            "body": "Depreciation can suppress free-cash-flow conversion.",
            "source_line": "10-K Item 1A",
            "source_url": "https://www.sec.gov/example-bear-1",
        },
        {
            "title": "Open-model competition",
            "body": "Free models can compress proprietary AI pricing.",
            "source_line": "10-K Item 1A",
            "source_url": "https://www.sec.gov/example-bear-2",
        },
    ]}
    return bull, bear


def test_materializes_v14_missing_fields_from_existing_evidence():
    bull, bear = _blocks()
    verdict = {
        "bull_cases": [], "bear_cases": [], "risks": [], "catalysts": [],
        "_tool_derived": {
            "bull_champion": bull,
            "adversarial_challenge": bear,
        },
    }
    upcoming = [{"type": "earnings", "date": "2026-09-17", "days_out": 30}]

    _materialize_structured_evidence(verdict, upcoming_catalysts=upcoming)

    assert len(verdict["bull_cases"]) == 2
    assert len(verdict["bear_cases"]) == 2
    assert verdict["risks"] == verdict["bear_cases"]
    assert verdict["catalysts"] == [{
        "title": "Earnings", "date": "2026-09-17", "days_out": 30,
        "source": "upcoming_catalyst_feed",
    }]
    assert verdict["_catalyst_disposition"] == "materialized_from_upcoming_feed"
    assert verdict["_case_evidence_provenance"] == {
        "bull": {
            "agent_authored_count": 0, "materialized_count": 2,
            "final_count": 2, "source": "structured_tool_evidence",
        },
        "bear": {
            "agent_authored_count": 0, "materialized_count": 2,
            "final_count": 2, "source": "structured_tool_evidence",
        },
    }


def test_legacy_citation_pool_reads_tool_derived_evidence():
    bull, bear = _blocks()
    pool = _build_source_pool({
        "_tool_derived": {
            "bull_champion": bull,
            "adversarial_challenge": bear,
        }
    }, "MSFT")
    assert len(pool) == 4
    assert {item["kind"] for item in pool} == {"filing_bull", "filing_bear"}


def test_available_sources_are_not_misrepresented_as_citations():
    bull, bear = _blocks()
    verdict = {"bull_champion": bull, "adversarial_challenge": bear}
    _ensure_evidence_citations(verdict, "MSFT")
    assert verdict.get("citations") in (None, [])
    assert len(verdict["available_sources"]) == 4
    assert verdict["_citation_disposition"] == "source_evidence_available_but_uncited"


def test_canonical_fallback_labels_available_sources_as_uncited():
    bull, bear = _blocks()
    verdict = {
        "bull_champion": bull,
        "adversarial_challenge": bear,
        "_narrative_source": "canonical_template",
    }
    _ensure_evidence_citations(verdict, "MSFT")
    assert len(verdict["available_sources"]) == 4
    assert verdict.get("citations") in (None, [])
    assert verdict["_citation_disposition"] == "canonical_internal_analysis_uncited"


def test_completeness_contract_fails_closed_and_accepts_explicit_no_catalyst():
    incomplete = {"bull_cases": [], "bear_cases": [], "risks": []}
    assert _structured_completeness_errors(incomplete)

    bull, bear = _blocks()
    complete = {
        "bull_cases": bull["items"],
        "bear_cases": bear["items"],
        "risks": bear["items"],
        "catalysts": [],
        "_catalyst_disposition": "none_identified",
        "_citation_disposition": "canonical_internal_analysis_uncited",
    }
    assert _structured_completeness_errors(complete) == []
    complete["_narrative_source"] = "agent_draft_fallback"
    assert "narrative_source_not_publishable" in _structured_completeness_errors(complete)


def test_partial_agent_case_is_merged_with_tool_evidence():
    bull, bear = _blocks()
    verdict = {
        "bull_cases": [{"title": "Agent insight", "body": "Unique agent-authored upside."}],
        "bear_cases": [{"title": "Agent risk", "body": "Unique agent-authored downside."}],
        "risks": [], "catalysts": [],
        "_tool_derived": {"bull_champion": bull, "adversarial_challenge": bear},
    }
    _materialize_structured_evidence(verdict)
    assert verdict["bull_cases"][0]["title"] == "Agent insight"
    assert verdict["bear_cases"][0]["title"] == "Agent risk"
    assert len(verdict["bull_cases"]) >= 2
    assert len(verdict["bear_cases"]) >= 2
    assert verdict["_bull_cases_source"] == "agent_authored_plus_structured_tool_evidence"
    assert verdict["_bear_cases_source"] == "agent_authored_plus_structured_tool_evidence"
    assert verdict["_case_evidence_provenance"]["bull"]["agent_authored_count"] == 1
    assert verdict["_case_evidence_provenance"]["bull"]["materialized_count"] == 2


def test_direct_terminal_cases_are_not_mislabeled_as_materialized():
    bull, bear = _blocks()
    verdict = {
        "bull_cases": bull["items"],
        "bear_cases": bear["items"],
        "risks": bear["items"],
    }
    _materialize_structured_evidence(verdict)
    assert verdict["_bull_cases_source"] == "agent_authored_terminal_response"
    assert verdict["_bear_cases_source"] == "agent_authored_terminal_response"
    assert verdict["_case_evidence_provenance"]["bull"]["materialized_count"] == 0


def test_genuinely_absent_cases_remain_absent_and_fail_completeness():
    verdict = {"bull_cases": [], "bear_cases": [], "risks": []}
    _materialize_structured_evidence(verdict)
    assert verdict["_bull_cases_source"] == "absent"
    assert verdict["_bear_cases_source"] == "absent"
    assert verdict["_case_evidence_provenance"]["bull"]["final_count"] == 0
    assert "bull_cases_require_two_usable_entries" in _structured_completeness_errors(verdict)


def test_materialization_provenance_is_idempotent():
    bull, bear = _blocks()
    verdict = {
        "bull_cases": [], "bear_cases": [], "risks": [],
        "_tool_derived": {"bull_champion": bull, "adversarial_challenge": bear},
    }
    _materialize_structured_evidence(verdict)
    first = verdict["_case_evidence_provenance"]
    _materialize_structured_evidence(verdict)
    assert verdict["_case_evidence_provenance"] == first
    assert verdict["_bull_cases_source"] == "structured_tool_evidence"


def test_inconsistent_case_provenance_fails_completeness():
    bull, bear = _blocks()
    verdict = {
        "bull_cases": bull["items"], "bear_cases": bear["items"],
        "risks": bear["items"], "catalysts": [],
        "_catalyst_disposition": "none_identified",
        "_citation_disposition": "canonical_internal_analysis_uncited",
        "_case_evidence_provenance": {
            "bull": {"agent_authored_count": 0, "materialized_count": 1, "final_count": 2},
            "bear": {"agent_authored_count": 2, "materialized_count": 0, "final_count": 2},
        },
    }
    assert "bull_case_provenance_invalid" in _structured_completeness_errors(verdict)
    _materialize_structured_evidence(verdict)
    assert "case_evidence_provenance_invalid_prior" in _structured_completeness_errors(verdict)


def test_mapping_preserves_run_context_and_materialized_evidence():
    bull, bear = _blocks()
    verdict = {
        "view": "NEUTRAL",
        "bull_cases": bull["items"],
        "bear_cases": bear["items"],
        "risks": bear["items"],
        "catalysts": [{"title": "Earnings"}],
        "bull_champion": bull,
        "adversarial_challenge": bear,
        "_run_price_context": {
            "price": 480.35, "source": "FMP_STABLE_QUOTE",
            "asof_ts": "2026-08-17T20:00:00Z", "currency": "USD",
        },
        "_catalyst_disposition": "agent_authored",
        "_citation_disposition": "narrative_cited_subset",
        "_case_evidence_provenance": {
            "bull": {"agent_authored_count": 2, "materialized_count": 0, "final_count": 2, "source": "agent_authored_terminal_response"},
            "bear": {"agent_authored_count": 2, "materialized_count": 0, "final_count": 2, "source": "agent_authored_terminal_response"},
        },
    }
    mapped = map_verdict_to_debate_format(verdict)
    assert mapped["_run_price_context"]["price"] == 480.35
    assert mapped["bull_champion"] == bull
    assert mapped["adversarial_challenge"] == bear
    assert mapped["risks"] == bear["items"]
    assert mapped["_case_evidence_provenance"] == verdict["_case_evidence_provenance"]


def test_run_binds_price_and_applies_hybrid_anchor_before_narrative(monkeypatch):
    import app.engines.lead_analyst as la
    import app.engines.narrative_composer as nc

    monkeypatch.setattr(la, "LEAD_ANALYST_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.scenario_prior.compute_per_symbol_prior",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.engines.analyst_calibration.record_prediction",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda symbol: {},
    )
    monkeypatch.setattr(nc, "_latest_live_price", lambda symbol: 390.54)

    def fake_agentic(**kwargs):
        return {
            "view": "NEUTRAL",
            "conviction_score": 50,
            "thesis": "Agent draft.",
            "target_low": 300.0,
            "target_base": 400.0,
            "target_high": 500.0,
            "expected_price": 400.0,
            "scenario_probabilities": {"bear": 0.25, "base": 0.5, "bull": 0.25},
            "bull_cases": ["Attach expands.", "Premium mix improves."],
            "bear_cases": ["Capex persists.", "Competition intensifies."],
            "risks": ["Capex persists."],
            "catalysts": [{"title": "Earnings"}],
        }

    monkeypatch.setattr(
        "app.integrations.openai_llm.run_llm_agentic", fake_agentic,
    )

    def fake_anchor(verdict, anchor):
        verdict.update({
            "target_low": 500.0,
            "target_base": 595.0,
            "target_high": 700.0,
            "expected_price": 595.0,
        })
        return verdict

    monkeypatch.setattr("app.engines.hybrid_valuation.hard_anchor_verdict", fake_anchor)
    captured = {}

    def fake_narrative(**kwargs):
        captured["price"] = kwargs["current_price"]
        captured["target_base"] = kwargs["verdict"]["target_base"]
        return {
            "_narrative_ok": True,
            "thesis": "Reconciled narrative.",
            "explanation_short": "Reconciled.",
            "why_now": "Earnings ahead.",
            "primary_risk": "Capex persists.",
            "variant_perception": "Consensus differs.",
            "citations": [],
        }

    monkeypatch.setattr(nc, "generate_final_narrative", fake_narrative)

    verdict = la.run_lead_analyst(
        symbol="MSFT",
        quant_briefing_text="briefing",
        evidence_context="evidence",
        sector="Technology",
        price=480.35,
        price_context={
            "price": 480.35,
            "source": "FMP_STABLE_QUOTE",
            "asof_ts": "2026-08-17T20:00:00Z",
            "currency": "USD",
        },
        engine_anchor={"p50": 595.0},
    )

    assert verdict.get("ok") is not False
    assert captured == {"price": 480.35, "target_base": 595.0}
    assert verdict["_run_price_context"]["source"] == "FMP_STABLE_QUOTE"
    assert verdict["_engine_anchor_stage"] == "before_narrative"


def test_anchor_exception_rejects_hybrid_result(monkeypatch):
    import app.engines.lead_analyst as la
    import app.engines.narrative_composer as nc

    monkeypatch.setattr(la, "LEAD_ANALYST_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.scenario_prior.compute_per_symbol_prior", lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.engines.analyst_calibration.record_prediction", lambda **kwargs: None,
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", lambda symbol: {},
    )
    monkeypatch.setattr(
        "app.integrations.openai_llm.run_llm_agentic",
        lambda **kwargs: {
            "view": "NEUTRAL", "target_base": 100.0,
            "bull_cases": ["Bull one", "Bull two"],
            "bear_cases": ["Bear one", "Bear two"],
            "risks": ["Bear one"], "catalysts": [{"title": "Earnings"}],
        },
    )
    monkeypatch.setattr(
        "app.engines.hybrid_valuation.hard_anchor_verdict",
        lambda verdict, anchor: (_ for _ in ()).throw(RuntimeError("anchor exploded")),
    )
    monkeypatch.setattr(
        nc,
        "generate_final_narrative",
        lambda **kwargs: {"_narrative_ok": False, "_fallback_reason": "test"},
    )

    verdict = la.run_lead_analyst(
        symbol="MSFT", quant_briefing_text="briefing", evidence_context="evidence",
        price=480.35, engine_anchor={"p50": 595.0},
    )
    assert verdict["ok"] is False
    assert "hybrid_engine_anchor_failed" in verdict["_completeness_errors"]
