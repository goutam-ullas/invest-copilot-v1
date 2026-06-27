"""Level-3 tests: Assumptions Researcher (Haiku pre-flight agent).

Contract tested:
  1. Flag-off → `research_assumptions` returns `skipped` without network I/O.
  2. Pydantic validation rejects malformed packets and the function returns
     an error, never raises.
  3. 48h cache: a fresh row short-circuits the Haiku call.
  4. packet_to_run_overrides flattens the packet into the Level-2 shape.
  5. packet_to_calibration_context produces a markdown block for the prompt.
  6. Lead Analyst integration pre-populates `run_overrides` from the packet
     before the tool loop begins, and downstream `run_custom_dcf` honours it.

We never actually call Haiku — `_call_haiku` is stubbed to return a canned
packet, and `_call_claude` is never imported in test scope.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import text


# ---------------------------------------------------------------------------
# Canonical fixture packets
# ---------------------------------------------------------------------------

def _canned_packet(**overrides) -> dict:
    """A minimal valid packet shape the Pydantic model accepts."""
    base = {
        "symbol": "AAPL",
        "growth": {
            "base": 0.16,
            "bull": 0.22,
            "bear": 0.05,
            "rationale": "Consensus NTM rev 15%, peer median 18%, beat last 4 qtrs.",
            "citations": ["10-K 2025 MD&A, Services segment discussion"],
        },
        "margin": {
            "start": 0.30,
            "y5": 0.33,
            "rationale": "Services mix shift + op-leverage on R&D.",
        },
        "exit_multiple": {
            "value": 22.0,
            "peer_median": 18.0,
            "premium_discount_rationale": "22× reflects GenAI premium peers.",
        },
        "terminal_growth": 0.035,
        "wacc": {
            "risk_free": 0.042,
            "beta": 1.15,
            "cost_of_debt": 0.052,
            "erp_override": None,
            "rationale": "Large-cap rate benchmark + median beta of peer set.",
        },
        "flags": ["post-earnings-beat"],
        "generated_at": "2026-04-16T10:00:00+00:00",
        "model": "claude-haiku-4-5",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Feature-flag gate
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_research_assumptions_skipped_when_flag_off(monkeypatch):
    """Flag off → returns skipped marker without touching DB or network."""
    import app.engines.assumptions_researcher as ar
    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", False)

    result = ar.research_assumptions("AAPL")
    assert result == {"ok": True, "skipped": True, "reason": "feature_disabled"}


@pytest.mark.unit
def test_research_assumptions_rejects_empty_symbol(monkeypatch):
    import app.engines.assumptions_researcher as ar
    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", True)
    assert ar.research_assumptions("").get("error") == "empty_symbol"
    assert ar.research_assumptions("   ").get("error") == "empty_symbol"


# ---------------------------------------------------------------------------
# Pydantic schema — strict validation
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_packet_validator_accepts_canonical_shape():
    """Canonical packet passes validation and round-trips via model_dump."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ValidationError = _build_packet_validator()
    model = Packet(**_canned_packet())
    dumped = model.model_dump()
    assert dumped["growth"]["base"] == 0.16
    assert dumped["exit_multiple"]["value"] == 22.0


@pytest.mark.unit
def test_packet_validator_rejects_missing_rationale():
    """Growth without a rationale is an invalid packet."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, ValidationError = _build_packet_validator()
    bad = _canned_packet()
    bad["growth"]["rationale"] = ""
    with pytest.raises(ValidationError):
        Packet(**bad)


@pytest.mark.unit
def test_packet_validator_rejects_out_of_envelope_growth():
    """Growth outside physically reasonable envelope is rejected."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, ValidationError = _build_packet_validator()
    bad = _canned_packet()
    bad["growth"]["base"] = 5.0  # 500%
    with pytest.raises(ValidationError):
        Packet(**bad)


@pytest.mark.unit
def test_packet_validator_rejects_terminal_growth_above_envelope():
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, ValidationError = _build_packet_validator()
    bad = _canned_packet()
    bad["terminal_growth"] = 0.12  # 12% — above 0.06 envelope
    with pytest.raises(ValidationError):
        Packet(**bad)


@pytest.mark.unit
def test_packet_validator_accepts_deeply_negative_margin_start():
    """Growth names like RBLX can run ops margin ≈ −25%. Floor is −50%
    (aligned with GrowthBlock.bear) — deeply-negative but plausible
    margins must validate so the Haiku researcher can produce a packet
    for early-stage / high-growth symbols."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ = _build_packet_validator()
    ok = _canned_packet()
    ok["margin"]["start"] = -0.30
    ok["margin"]["y5"] = -0.10
    model = Packet(**ok)
    assert model.margin.start == -0.30
    assert model.margin.y5 == -0.10


@pytest.mark.unit
def test_packet_validator_rejects_margin_below_envelope():
    """Margins below −50% are outside the validation envelope."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, ValidationError = _build_packet_validator()
    bad = _canned_packet()
    bad["margin"]["start"] = -0.60  # −60%, below the −0.50 floor
    with pytest.raises(ValidationError):
        Packet(**bad)


@pytest.mark.unit
def test_packet_validator_accepts_null_exit_multiple_value():
    """Haiku returns value=null when peer comps are unavailable."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ValidationError = _build_packet_validator()
    pkt = _canned_packet()
    pkt["exit_multiple"]["value"] = None
    pkt["exit_multiple"]["peer_median"] = None
    model = Packet(**pkt)
    dumped = model.model_dump()
    assert dumped["exit_multiple"]["value"] is None
    assert dumped["exit_multiple"]["peer_median"] is None
    assert dumped["exit_multiple"]["premium_discount_rationale"]


@pytest.mark.unit
def test_packet_validator_accepts_null_terminal_growth():
    """Haiku returns terminal_growth=null for early-stage/high-growth symbols."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ValidationError = _build_packet_validator()
    pkt = _canned_packet()
    pkt["terminal_growth"] = None
    model = Packet(**pkt)
    assert model.model_dump()["terminal_growth"] is None


@pytest.mark.unit
def test_coerce_numeric_fields_string_to_float():
    """_coerce_numeric_fields converts string-typed numerics before validation."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["terminal_growth"] = "0.035"
    raw["exit_multiple"]["value"] = "22.0"
    raw["wacc"]["beta"] = "1.15"
    _coerce_numeric_fields(raw)

    assert raw["terminal_growth"] == 0.035
    assert isinstance(raw["terminal_growth"], float)
    assert raw["exit_multiple"]["value"] == 22.0
    assert isinstance(raw["exit_multiple"]["value"], float)
    assert raw["wacc"]["beta"] == 1.15
    assert isinstance(raw["wacc"]["beta"], float)


@pytest.mark.unit
def test_coerce_numeric_fields_unwraps_dict_value():
    """Haiku sometimes wraps terminal_growth in {\"value\": 0.035}."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["terminal_growth"] = {"value": 0.035}
    _coerce_numeric_fields(raw)
    assert raw["terminal_growth"] == 0.035
    assert isinstance(raw["terminal_growth"], float)


@pytest.mark.unit
def test_coerce_numeric_fields_string_null_to_none():
    """Haiku emits string 'null' instead of JSON null — coerce to None."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["terminal_growth"] = "null"
    raw["exit_multiple"] = "null"
    _coerce_numeric_fields(raw)
    assert raw["terminal_growth"] is None
    assert raw["exit_multiple"] is None


@pytest.mark.unit
def test_packet_validator_accepts_null_exit_multiple_block():
    """Entire exit_multiple block = None passes validation."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ValidationError = _build_packet_validator()
    pkt = _canned_packet()
    pkt["exit_multiple"] = None
    model = Packet(**pkt)
    assert model.model_dump()["exit_multiple"] is None


@pytest.mark.unit
def test_coerce_numeric_fields_json_string_block():
    """Haiku returns sub-blocks as JSON strings instead of dicts."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    # wacc block as a JSON string (observed on UNH)
    raw["wacc"] = '{"risk_free": 0.042, "beta": 1.15, "cost_of_debt": 0.052, "erp_override": null, "rationale": "test"}'
    _coerce_numeric_fields(raw)
    assert isinstance(raw["wacc"], dict)
    assert raw["wacc"]["risk_free"] == 0.042
    assert raw["wacc"]["beta"] == 1.15


@pytest.mark.unit
def test_coerce_terminal_growth_json_string_object():
    """Haiku wraps terminal_growth in a JSON string like '{\"value\": 0.015}'."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["terminal_growth"] = '{"value": 0.015}'
    _coerce_numeric_fields(raw)
    assert raw["terminal_growth"] == 0.015
    assert isinstance(raw["terminal_growth"], float)


@pytest.mark.unit
def test_coerce_terminal_growth_self_referencing_dict():
    """Haiku wraps terminal_growth in {\"terminal_growth\": 0.035} (single-key dict)."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["terminal_growth"] = {"terminal_growth": 0.035}
    _coerce_numeric_fields(raw)
    assert raw["terminal_growth"] == 0.035


@pytest.mark.unit
def test_coerce_flags_json_string():
    """Haiku returns flags as a JSON string instead of a list."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["flags"] = '["post-earnings-beat", "strong-guidance"]'
    _coerce_numeric_fields(raw)
    assert raw["flags"] == ["post-earnings-beat", "strong-guidance"]


@pytest.mark.unit
def test_packet_validator_accepts_low_exit_multiple():
    """Financial stocks can have sub-1× EV/EBITDA (lower bound is 0.5)."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ValidationError = _build_packet_validator()
    pkt = _canned_packet()
    pkt["exit_multiple"]["value"] = 0.72
    model = Packet(**pkt)
    assert model.model_dump()["exit_multiple"]["value"] == 0.72


@pytest.mark.unit
def test_coerce_numeric_fields_leaves_none_untouched():
    """Null values should pass through without error."""
    from app.engines.assumptions_researcher import _coerce_numeric_fields

    raw = _canned_packet()
    raw["terminal_growth"] = None
    raw["exit_multiple"]["value"] = None
    _coerce_numeric_fields(raw)
    assert raw["terminal_growth"] is None
    assert raw["exit_multiple"]["value"] is None


@pytest.mark.unit
def test_packet_to_run_overrides_skips_null_exit_multiple():
    """When exit_multiple.value is None, it should be omitted from overrides."""
    from app.engines.assumptions_researcher import packet_to_run_overrides

    pkt = _canned_packet()
    pkt["exit_multiple"]["value"] = None
    pkt["terminal_growth"] = None
    overrides = packet_to_run_overrides(pkt)
    assert "exit_multiple" not in overrides
    assert "terminal_growth" not in overrides
    # Other fields still present
    assert "growth_base" in overrides
    assert "margin_start" in overrides


# ---------------------------------------------------------------------------
# packet_to_run_overrides / packet_to_calibration_context
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_packet_to_run_overrides_flattens_every_field():
    from app.engines.assumptions_researcher import packet_to_run_overrides

    overrides = packet_to_run_overrides(_canned_packet())
    # Every Level-2 overridable field should be present
    for field in (
        "growth_base", "growth_bull", "growth_bear",
        "margin_start", "margin_y5",
        "exit_multiple", "terminal_growth",
        "wacc_risk_free", "wacc_beta", "wacc_cost_of_debt",
    ):
        assert field in overrides, f"{field} missing"
        entry = overrides[field]
        assert entry["source"] == "researcher"
        assert entry["value"] is not None
        # Every override carries a rationale — L2 handler requires it
        assert entry["rationale"]

    assert overrides["exit_multiple"]["value"] == 22.0
    assert overrides["growth_base"]["value"] == pytest.approx(0.16)


@pytest.mark.unit
def test_packet_to_run_overrides_safe_on_empty():
    from app.engines.assumptions_researcher import packet_to_run_overrides
    assert packet_to_run_overrides({}) == {}
    assert packet_to_run_overrides(None) == {}


@pytest.mark.unit
def test_packet_to_calibration_context_renders_key_fields():
    from app.engines.assumptions_researcher import packet_to_calibration_context
    md = packet_to_calibration_context(_canned_packet())
    # Headline + key numbers should appear
    assert "Pre-computed Assumption Packet" in md
    assert "0.16" in md  # growth_base
    assert "22.0" in md or "22" in md  # exit multiple
    assert "post-earnings-beat" in md  # flag
    assert "Rationale" in md


# ---------------------------------------------------------------------------
# End-to-end with stubbed Haiku: context → validation → cache persist
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_research_assumptions_full_path_with_stubbed_haiku(db_engine, monkeypatch):
    """Flag on + stubbed Haiku → packet returned, persisted, schema valid."""
    import app.engines.assumptions_researcher as ar

    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumptions_researcher.get_engine", lambda: db_engine
    )
    # Stub every context gatherer so the test doesn't touch fundamentals
    monkeypatch.setattr(ar, "_gather_context", lambda sym, region, conn: {
        "symbol": sym, "region": region, "sector": "Technology",
        "sector_gdp_outlook": 0.055,
        "baseline": None, "enrichment": None, "comps": None,
        "consensus": None, "filing_sentiment": None,
    })
    # Stub the Haiku call entirely — returns a raw dict (not yet validated)
    monkeypatch.setattr(ar, "_call_haiku",
                        lambda prompt, model: _canned_packet(symbol="AAPL"))

    with db_engine.connect() as conn:
        result = ar.research_assumptions("AAPL", region="us", conn=conn)

    assert result["ok"] is True
    assert result["cache"] == "miss"
    pkt = result["packet"]
    assert pkt["symbol"] == "AAPL"
    assert pkt["growth"]["base"] == 0.16

    # Row landed in cache
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT research_packet_json, research_packet_at "
            "FROM symbol_assumptions WHERE symbol = 'AAPL' AND region = 'us'"
        )).fetchone()
    assert row is not None
    assert row[0] is not None
    assert row[1] is not None


@pytest.mark.integration
def test_research_assumptions_48h_cache_hits(db_engine, monkeypatch):
    """Second call within 48h returns cached packet without calling Haiku."""
    import app.engines.assumptions_researcher as ar

    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumptions_researcher.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(ar, "_gather_context", lambda sym, region, conn: {
        "symbol": sym, "region": region, "sector": "Technology",
        "sector_gdp_outlook": 0.055, "baseline": None,
        "enrichment": None, "comps": None, "consensus": None,
        "filing_sentiment": None,
    })

    call_count = {"n": 0}

    def _fake_haiku(prompt, model):
        call_count["n"] += 1
        return _canned_packet()

    monkeypatch.setattr(ar, "_call_haiku", _fake_haiku)

    # First call — miss, should hit Haiku
    with db_engine.connect() as conn:
        r1 = ar.research_assumptions("AAPL", conn=conn)
    assert r1["cache"] == "miss"
    assert call_count["n"] == 1

    # Second call — hit cache, should NOT hit Haiku
    with db_engine.connect() as conn:
        r2 = ar.research_assumptions("AAPL", conn=conn)
    assert r2["cache"] == "hit"
    assert call_count["n"] == 1  # unchanged

    # force_refresh bypasses cache
    with db_engine.connect() as conn:
        r3 = ar.research_assumptions("AAPL", conn=conn, force_refresh=True)
    assert r3["cache"] == "miss"
    assert call_count["n"] == 2


@pytest.mark.integration
def test_research_assumptions_stale_cache_regenerates(db_engine, monkeypatch):
    """Cache older than TTL triggers a regenerate."""
    import app.engines.assumptions_researcher as ar

    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumptions_researcher.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(ar, "_gather_context", lambda sym, region, conn: {
        "symbol": sym, "region": region, "sector": "Technology",
        "sector_gdp_outlook": 0.055, "baseline": None,
        "enrichment": None, "comps": None, "consensus": None,
        "filing_sentiment": None,
    })
    monkeypatch.setattr(ar, "_call_haiku",
                        lambda prompt, model: _canned_packet())

    # Shrink TTL to zero so any cached row is instantly stale
    monkeypatch.setattr(ar, "_PACKET_CACHE_TTL", timedelta(seconds=0))

    with db_engine.connect() as conn:
        r1 = ar.research_assumptions("AAPL", conn=conn)
        r2 = ar.research_assumptions("AAPL", conn=conn)
    assert r1["cache"] == "miss"
    assert r2["cache"] == "miss"  # TTL=0 → always regenerate


@pytest.mark.integration
def test_research_assumptions_bad_haiku_response_returns_error(db_engine, monkeypatch):
    """Haiku returns a malformed dict → function returns error, doesn't raise."""
    import app.engines.assumptions_researcher as ar

    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumptions_researcher.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(ar, "_gather_context", lambda sym, region, conn: {
        "symbol": sym, "region": region, "sector": "Technology",
        "sector_gdp_outlook": 0.055, "baseline": None,
        "enrichment": None, "comps": None, "consensus": None,
        "filing_sentiment": None,
    })
    # Missing required blocks
    monkeypatch.setattr(ar, "_call_haiku",
                        lambda prompt, model: {"symbol": "AAPL"})

    with db_engine.connect() as conn:
        result = ar.research_assumptions("AAPL", conn=conn)

    assert result["ok"] is False
    assert "validation_failed" in result["error"]


# ---------------------------------------------------------------------------
# Lead Analyst integration: pre-populated run_overrides from packet
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_lead_analyst_preloads_run_overrides_from_packet(db_engine, monkeypatch):
    """End-to-end: Lead Analyst seeds run_overrides from the researcher
    packet BEFORE the first tool call, so downstream run_custom_dcf honours
    it from iteration 1."""
    import app.engines.assumptions_researcher as ar
    import app.engines.lead_analyst as la

    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", True)
    monkeypatch.setattr(la, "LEAD_ANALYST_ENABLED", True)
    monkeypatch.setenv("ASSUMPTION_OVERRIDE_TOOL_ENABLED", "1")
    monkeypatch.setattr(
        "app.engines.assumptions_researcher.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(ar, "_gather_context", lambda sym, region, conn: {
        "symbol": sym, "region": region, "sector": "Technology",
        "sector_gdp_outlook": 0.055, "baseline": None,
        "enrichment": None, "comps": None, "consensus": None,
        "filing_sentiment": None,
    })
    monkeypatch.setattr(ar, "_call_haiku",
                        lambda prompt, model: _canned_packet())

    captured: dict = {}

    def _fake_agentic(system, initial_message, tools, tool_executor,
                      max_iterations, terminal_tool, model):
        # Just call run_custom_dcf once to confirm the pre-seeded
        # overrides actually reach the handler. Stub what we need.
        captured["system"] = system
        result = tool_executor(
            "propose_assumption_override",
            {"field": "growth_base", "new_value": 0.20,
             "rationale": "Adversarial pushback justified a bump."},
        )
        captured["override_result"] = result
        return {"view": "POSITIVE", "conviction_score": 70,
                "thesis": "ok", "methodology_used": ["dcf"],
                "explanation_short": "ok"}

    import app.integrations.openai_llm as openai_llm
    monkeypatch.setattr(openai_llm, "call_claude_agentic", _fake_agentic)
    monkeypatch.setattr(
        "app.engines.analyst_calibration.record_prediction",
        lambda **kwargs: None,
    )

    verdict = la.run_lead_analyst(
        symbol="AAPL",
        quant_briefing_text="fake",
        evidence_context="fake",
        sector="Technology",
        price=180.0,
        market_cap=2.5e12,
    )

    # (a) researcher packet was surfaced in verdict
    assert "researcher_packet" in verdict
    assert verdict["researcher_packet"]["growth"]["base"] == 0.16

    # (b) system prompt includes the calibration context from the packet
    assert "Pre-computed Assumption Packet" in captured["system"]

    # (c) run_overrides in verdict has BOTH pre-seeded packet values AND
    #     the mid-run override the fake agent made
    overrides = verdict["run_overrides"]
    assert overrides["growth_base"]["value"] == 0.20  # agent's later override won
    # Fields the agent didn't override still carry the researcher's value
    assert overrides["exit_multiple"]["value"] == 22.0
    assert overrides["exit_multiple"]["source"] == "researcher"

    # (d) subsequent propose_assumption_override calls succeed (dict is
    #     still the same mutable instance)
    assert captured["override_result"]["status"] == "override_recorded"
    assert captured["override_result"]["prior_value"] == pytest.approx(0.16)


@pytest.mark.integration
def test_lead_analyst_flag_off_no_researcher_no_preload(db_engine, monkeypatch):
    """Flag off → no packet, no pre-seeded overrides, no prompt change."""
    import app.engines.assumptions_researcher as ar
    import app.engines.lead_analyst as la

    monkeypatch.setattr(ar, "ASSUMPTIONS_RESEARCHER_ENABLED", False)
    monkeypatch.setattr(la, "LEAD_ANALYST_ENABLED", True)
    # Isolate the researcher path from the (separate, by-design) Phase 1c
    # per-symbol scenario prior, which computes directly regardless of the
    # researcher flag. Force it to no-op so this test asserts only researcher
    # behavior, deterministically (otherwise it depends on whether
    # screen_scores data exists for the symbol in the test DB).
    monkeypatch.setattr(
        "app.engines.scenario_prior.compute_per_symbol_prior",
        lambda *a, **k: None,
    )

    called = {"researcher": 0}

    def _fake_research(symbol, region="us", **kwargs):
        called["researcher"] += 1
        return {"ok": True, "packet": _canned_packet()}

    monkeypatch.setattr(ar, "research_assumptions", _fake_research)

    captured: dict = {}

    def _fake_agentic(system, initial_message, tools, tool_executor,
                      max_iterations, terminal_tool, model):
        captured["system"] = system
        return {"view": "NEUTRAL", "conviction_score": 50,
                "thesis": "ok", "methodology_used": [],
                "explanation_short": "ok"}

    import app.integrations.openai_llm as openai_llm
    monkeypatch.setattr(openai_llm, "call_claude_agentic", _fake_agentic)
    monkeypatch.setattr(
        "app.engines.analyst_calibration.record_prediction",
        lambda **kwargs: None,
    )

    verdict = la.run_lead_analyst(
        symbol="AAPL", quant_briefing_text="q", evidence_context="e",
        sector="Technology", price=100.0, market_cap=1e12,
    )

    assert called["researcher"] == 0
    assert "researcher_packet" not in verdict
    assert "run_overrides" not in verdict
    # Prompt should not contain the researcher section marker
    assert "Pre-computed Assumption Packet" not in captured["system"]


# ---------------------------------------------------------------------------
# Null-safe WACC rendering + relaxed Pydantic schema
# Regression coverage for the Level-3 bug where baseline rows with
# `wacc_risk_free=None` / `wacc_beta=None` were echoed literally into the
# Haiku prompt and either poisoned the output or forced hallucinations.
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_packet_validator_accepts_empty_wacc_block():
    """A packet whose WACC block has all-None inputs should still validate.

    Previously, `WaccBlock.risk_free/beta/cost_of_debt` were required
    non-optional floats, so a baseline with nothing to say about WACC would
    force the researcher path into `{ok: False}`. Relaxing to Optional[float]
    lets downstream `packet_to_run_overrides` simply skip those fields."""
    from app.engines.assumptions_researcher import _build_packet_validator

    Packet, _ValidationError = _build_packet_validator()
    base = _canned_packet()
    base["wacc"] = {
        "risk_free": None,
        "beta": None,
        "cost_of_debt": None,
        "erp_override": None,
        "rationale": "Baseline WACC incomplete; propose from peer benchmarks.",
    }
    model = Packet(**base)
    dumped = model.model_dump()
    assert dumped["wacc"]["risk_free"] is None
    assert dumped["wacc"]["beta"] is None


@pytest.mark.unit
def test_packet_to_run_overrides_drops_none_wacc_fields():
    """With None WACC fields, overrides should simply omit them — the L2
    handler only applies what's present, so this keeps the baseline's
    defaults in charge for those dimensions."""
    from app.engines.assumptions_researcher import packet_to_run_overrides

    pkt = _canned_packet()
    pkt["wacc"] = {
        "risk_free": None,
        "beta": None,
        "cost_of_debt": None,
        "erp_override": None,
        "rationale": "n/a",
    }
    overrides = packet_to_run_overrides(pkt)
    assert "wacc_risk_free" not in overrides
    assert "wacc_beta" not in overrides
    assert "wacc_cost_of_debt" not in overrides
    # Other fields still present
    assert "growth_base" in overrides


@pytest.mark.unit
def test_render_context_skips_null_wacc_fields():
    """Context renderer must not emit `wacc_beta=None` literally — that's
    the exact substring that poisoned the Haiku prompt. When the entire
    WACC block is null, it should emit the fallback guidance instead."""
    from app.engines.assumptions_researcher import _render_context_for_prompt

    ctx_all_null = {
        "symbol": "NVDA",
        "sector": "Technology",
        "baseline": {
            "growth_base": 0.30, "growth_bull": 0.40, "growth_bear": 0.10,
            "margin_start": 0.40, "margin_y5": 0.45,
            "exit_multiple": 22.0, "terminal_growth": 0.045,
            "wacc_risk_free": None, "wacc_beta": None,
            "wacc_cost_of_debt": None,
            "confidence": 0.5,
        },
        "enrichment": None,
        "comps": None,
        "consensus": None,
        "filing_sentiment": None,
        "sector_gdp_outlook": 0.055,
    }
    prompt = _render_context_for_prompt(ctx_all_null)
    # The literal `None` sigil must not appear next to a wacc_ key
    assert "wacc_beta=None" not in prompt
    assert "wacc_risk_free=None" not in prompt
    assert "wacc_cost_of_debt=None" not in prompt
    # And the fallback guidance should appear instead
    assert "baseline incomplete" in prompt


@pytest.mark.unit
def test_render_context_renders_partial_wacc_fields():
    """With SOME wacc fields populated, render only those — don't emit the
    fallback guidance (we have real numbers to share) but don't echo None
    either."""
    from app.engines.assumptions_researcher import _render_context_for_prompt

    ctx_partial = {
        "symbol": "NVDA",
        "sector": "Technology",
        "baseline": {
            "growth_base": 0.30, "growth_bull": 0.40, "growth_bear": 0.10,
            "margin_start": 0.40, "margin_y5": 0.45,
            "exit_multiple": 22.0, "terminal_growth": 0.045,
            "wacc_risk_free": None,  # falls through to module global
            "wacc_beta": 1.25,
            "wacc_cost_of_debt": 0.052,
            "confidence": 0.5,
        },
        "enrichment": None,
        "comps": None,
        "consensus": None,
        "filing_sentiment": None,
        "sector_gdp_outlook": 0.055,
    }
    prompt = _render_context_for_prompt(ctx_partial)
    assert "wacc_beta=1.25" in prompt
    assert "wacc_cost_of_debt=0.052" in prompt
    assert "wacc_risk_free=None" not in prompt
    # Partial data — no fallback guidance
    assert "baseline incomplete" not in prompt


# ---------------------------------------------------------------------------
# Phase 4: expected-value framework replaces mechanical bps rules
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_researcher_prompt_has_expected_value_framework():
    """The Phase 4 rewrite replaces mechanical per-severity bps rules
    with an explicit probability × magnitude bucketed table. This
    regression guard asserts the EV framework appears and the old
    mechanical rules are gone. If this fails, either the rewrite
    didn't land or someone reverted the prompt to per-severity
    hardcoded bps."""
    from app.engines import assumptions_researcher as ar

    prompt = ar._SYSTEM_PROMPT
    # New framework markers
    assert "EXPECTED-VALUE" in prompt
    assert "probability_band" in prompt
    assert "magnitude_band" in prompt
    assert "segment_affected" in prompt
    assert "peer_analog" in prompt
    assert "consensus_priced_in" in prompt
    # Bucket table present (check two anchor cells)
    assert "LARGE" in prompt and "SMALL" in prompt
    # WACC premium path for long-horizon tails
    assert "wacc.risk_premium" in prompt or "risk_premium" in prompt
    # Hard cap: terminal_growth ≤ GDP unless disruption_winner
    assert "terminal_growth" in prompt.lower() or "sector GDP" in prompt


@pytest.mark.unit
def test_researcher_prompt_no_mechanical_severity_bps_rules():
    """The old format `HIGH technology_risk → reduce bull growth by 200 bps`
    is a calibration error we explicitly replaced in Phase 4. The new
    prompt describes the bucketed table and peer-analog sizing instead.
    If this fails, someone may have re-added the old mechanical rules."""
    from app.engines import assumptions_researcher as ar

    prompt = ar._SYSTEM_PROMPT
    # Specific old mechanical strings that shouldn't be present anymore
    # (the previous per-severity bps rules).
    assert "reduce bull growth by 200 bps" not in prompt
    assert "reduce base margin by 100-200 bps" not in prompt
    assert "reduce exit_multiple by 10-15% from peer" not in prompt
    assert "lift bull growth by 200 bps" not in prompt
    assert "lift exit_multiple by 10-15% above" not in prompt


@pytest.mark.unit
def _patch_overlays_identity(monkeypatch):
    """Neutralize the macro + event overlays so probability-propagation tests
    are deterministic (the overlays read live macro_indicators and otherwise
    nudge base→bear by a couple pp in the test env)."""
    import app.engines.assumptions_researcher as _ar
    monkeypatch.setattr(_ar, "_apply_macro_tilt",
                        lambda b, ba, be, sec: (b, ba, be, []))
    monkeypatch.setattr(_ar, "_apply_event_overlay",
                        lambda b, ba, be, *, symbol=None, sector=None: (b, ba, be, []))


def test_packet_to_run_overrides_emits_scenario_probabilities(monkeypatch):
    """Phase 5c: when the packet carries scenario_probabilities, the
    flattener must propagate them into run_overrides (where the
    run_scenario_stress handler reads them to compute an expected price).

    Anchor+tilt (2026-05-22): with no symbol the baseline is None → anchor is
    flat 25/50/25, and the researcher's 0.35/0.50/0.15 applies as a bounded
    tilt (Δbull +0.10, Δbear −0.10), reproducing 0.35/0.50/0.15."""
    from app.engines.assumptions_researcher import packet_to_run_overrides
    _patch_overlays_identity(monkeypatch)

    packet = {
        "growth": {"base": 0.10, "bull": 0.20, "bear": 0.02, "rationale": "x"},
        "margin": {"start": 0.15, "y5": 0.20, "rationale": "x"},
        "wacc": {"risk_free": 0.04, "beta": 1.0, "cost_of_debt": 0.05, "rationale": "x"},
        "scenario_probabilities": {
            "bull": 0.35, "base": 0.50, "bear": 0.15,
            "rationale": "transcripts + consensus revisions lean bull",
        },
    }
    overrides = packet_to_run_overrides(packet)
    assert "scenario_probabilities" in overrides
    entry = overrides["scenario_probabilities"]
    assert entry["value"]["bull"] == pytest.approx(0.35)
    assert entry["value"]["base"] == pytest.approx(0.50)
    assert entry["value"]["bear"] == pytest.approx(0.15)
    # Sums to 1 after normalization
    assert sum(entry["value"].values()) == pytest.approx(1.0, abs=0.01)


@pytest.mark.unit
def test_packet_to_run_overrides_normalizes_scenario_probabilities(monkeypatch):
    """Probabilities that don't sum to 1 get normalized (defensive)."""
    from app.engines.assumptions_researcher import packet_to_run_overrides
    _patch_overlays_identity(monkeypatch)

    packet = {
        "growth": {"base": 0.10, "bull": 0.20, "bear": 0.02, "rationale": "x"},
        "margin": {"start": 0.15, "y5": 0.20, "rationale": "x"},
        "wacc": {"rationale": "x"},
        "scenario_probabilities": {"bull": 0.2, "base": 0.4, "bear": 0.2},  # sums to 0.8
    }
    overrides = packet_to_run_overrides(packet)
    v = overrides["scenario_probabilities"]["value"]
    assert sum(v.values()) == pytest.approx(1.0, abs=0.01)
    # Relative weights preserved
    assert v["bull"] == pytest.approx(0.25)
    assert v["base"] == pytest.approx(0.50)
    assert v["bear"] == pytest.approx(0.25)


@pytest.mark.unit
def test_researcher_prompt_includes_consensus_delta_suppression():
    """Consensus-delta check (skip adjustment when street already
    priced in the risk/opportunity) must appear in the prompt."""
    from app.engines import assumptions_researcher as ar

    prompt = ar._SYSTEM_PROMPT.lower()
    # Phrase patterns that indicate the consensus-priced-in suppression rule
    assert "consensus_priced_in" in prompt or "consensus-delta" in prompt
    assert ("double-count" in prompt or "suppressed" in prompt
            or "already absorbed" in prompt)


# ---------------------------------------------------------------------------
# EPU relabel + recalibration in _apply_macro_tilt
#
# The legacy `gpr_index` panel key is FRED USEPUINDXD (Baker-Bloom-Davis
# Economic Policy Uncertainty / EPU), NOT Caldara-Iacoviello geopolitical-risk
# GPR — the panel switched the underlying series on 2026-05-18 but kept the key
# name. These mirror the shipped macro_scenario_tilt fix: the old flat `>150`
# floor is gone (EPU routinely sits 100–300), the weight is cut, and the note
# is labelled "policy uncertainty (EPU)", never "GPR"/"geopolitical".
# ---------------------------------------------------------------------------

def _quiet_panel(**over):
    """A macro panel with NO bear triggers except whatever the test sets, so
    the EPU signal can be isolated."""
    p = {"recproba": None, "lei_yoy": 1.0, "t10y2y": 0.5, "vixcls": 14}
    p.update(over)
    return p


def _patch_macro_env(monkeypatch, panel, *, trend=None, regime=None):
    import app.engines.macro_panel as mp
    import app.engines.macro_regime as mr
    monkeypatch.setattr(mp, "get_latest_panel", lambda: panel)
    monkeypatch.setattr(mp, "get_trend", lambda indicator, lookback_days=90: trend)
    monkeypatch.setattr(mr, "get_latest_regime", lambda: regime or {})
    monkeypatch.setattr(mr, "sector_elasticity", lambda sec: 1.0)


@pytest.mark.unit
def test_macro_tilt_epu_normal_level_does_not_fire(monkeypatch):
    """EPU ~150 (the old `>150` flat floor) must NOT contribute now. No trailing
    history → absolute fallback (~300), so 150 stays quiet."""
    from app.engines import assumptions_researcher as ar
    _patch_macro_env(monkeypatch, _quiet_panel(gpr_index=150), trend=None)
    bull, base, bear, notes = ar._apply_macro_tilt(0.25, 0.50, 0.25, "Technology")
    assert (bull, base, bear) == (0.25, 0.50, 0.25)
    assert notes == []


@pytest.mark.unit
def test_macro_tilt_epu_elevated_relative_to_trailing_fires_small(monkeypatch):
    """EPU well above its 90d trailing baseline → small bear tilt, labelled
    'policy uncertainty (EPU)', never 'GPR'/'geopolitical'."""
    from app.engines import assumptions_researcher as ar
    _patch_macro_env(
        monkeypatch, _quiet_panel(gpr_index=480),
        trend={"value": 480, "prior": 200},
    )
    bull, base, bear, notes = ar._apply_macro_tilt(0.25, 0.50, 0.25, "Technology")
    # Bear got a small bump (weight cut to 0.01 → < 3pp before renormalisation).
    assert bear > 0.25
    assert bear - 0.25 < 0.03
    joined = " ".join(notes).lower()
    assert "policy uncertainty" in joined and "epu" in joined
    assert "gpr" not in joined and "geopolit" not in joined


@pytest.mark.unit
def test_macro_tilt_epu_absolute_fallback_when_no_trailing_history(monkeypatch):
    """No trailing baseline → high absolute cutoff (~300), not the old 150:
    250 stays quiet, 320 fires."""
    from app.engines import assumptions_researcher as ar
    _patch_macro_env(monkeypatch, _quiet_panel(gpr_index=250), trend=None)
    assert ar._apply_macro_tilt(0.25, 0.50, 0.25, "Technology")[3] == []

    _patch_macro_env(monkeypatch, _quiet_panel(gpr_index=320), trend=None)
    notes = ar._apply_macro_tilt(0.25, 0.50, 0.25, "Technology")[3]
    assert notes != []
    assert "policy uncertainty (epu)" in " ".join(notes).lower()


@pytest.mark.unit
def test_macro_tilt_epu_high_absolute_but_not_above_trailing_does_not_fire(monkeypatch):
    """When EPU is high in absolute terms but flat vs its own trailing baseline
    (e.g. 250 with a 250 prior), it must NOT fire — the rule is relative."""
    from app.engines import assumptions_researcher as ar
    _patch_macro_env(
        monkeypatch, _quiet_panel(gpr_index=250),
        trend={"value": 250, "prior": 250},
    )
    assert ar._apply_macro_tilt(0.25, 0.50, 0.25, "Technology")[3] == []
