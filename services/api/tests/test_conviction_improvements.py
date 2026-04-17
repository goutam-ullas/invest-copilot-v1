"""
Tests for conviction accuracy improvements:
- Data sufficiency scoring (replaces evidence-count-only caps)
- Forensic cap (Beneish M / Piotroski F)
- Sector momentum penalty
- Consensus disagreement penalty
- Sell-side target fallback
"""
from __future__ import annotations

import pytest

import app.engines.analyst_modules.ranking as ranking_mod
from app.engines.analyst_modules.ranking import (
    _apply_conviction_caps,
    _compute_data_sufficiency,
    finalize_symbol_decision,
)


# ---------------------------------------------------------------------------
# Data sufficiency scoring
# ---------------------------------------------------------------------------

def test_data_sufficiency_empty():
    score, sources = _compute_data_sufficiency(
        checklist={}, evidence_count=0, facts_out=None,
        price_signals=None, sell_side_consensus=None, target_range=None,
    )
    assert score == 0
    assert sources == []


def test_data_sufficiency_full_coverage():
    score, sources = _compute_data_sufficiency(
        checklist={
            "consensus": {"ntm_eps_est": 5.0},
            "extra_context": {
                "forensic": {"piotroski_f": 7, "beneish_m": -3.0},
                "insider": {"net_buy_90d_usd": 100000},
                "forward_model": {"intrinsic_value_json": {}},
            },
            "management_tone": "positive",
        },
        evidence_count=5,
        facts_out={"signals": {}},
        price_signals={"rsi_14": 55},
        sell_side_consensus={"rating": "BUY"},
        target_range={"available": True},
    )
    # consensus(15) + forensic(15) + technical(15) + sell_side(10) +
    # sentiment(10) + insider(10) + forward_model(10) + evidence_5+(15) = 100
    assert score == 100
    assert len(sources) >= 7


def test_data_sufficiency_partial():
    score, sources = _compute_data_sufficiency(
        checklist={
            "consensus": {"ntm_eps_est": 5.0},
            "extra_context": {"forensic": {"piotroski_f": 7}},
        },
        evidence_count=3,
        facts_out=None,
        price_signals={"rsi_14": 55},
        sell_side_consensus={"rating": "BUY"},
        target_range=None,
    )
    # consensus(15) + forensic(15) + technical(15) + sell_side(10) + evidence_3(10) = 65
    assert score == 65


# ---------------------------------------------------------------------------
# Conviction caps with data sufficiency
# ---------------------------------------------------------------------------

def test_low_data_sufficiency_caps():
    conviction, applied = _apply_conviction_caps(
        conviction=80,
        data_quality_score=85.0,
        evidence_count=2,
        target_available=True,
        target_reason=None,
        data_sufficiency=20,
    )
    assert conviction <= 45
    assert any("data_sufficiency" in r for r in applied)


def test_medium_data_sufficiency_caps():
    conviction, applied = _apply_conviction_caps(
        conviction=80,
        data_quality_score=85.0,
        evidence_count=3,
        target_available=True,
        target_reason=None,
        data_sufficiency=45,
    )
    assert conviction <= 70
    assert any("data_sufficiency" in r for r in applied)


def test_high_data_sufficiency_no_cap():
    conviction, applied = _apply_conviction_caps(
        conviction=80,
        data_quality_score=85.0,
        evidence_count=3,
        target_available=True,
        target_reason=None,
        data_sufficiency=65,
    )
    assert conviction == 80
    assert not any("data_sufficiency" in r for r in applied)


def test_sellside_target_softens_no_target_cap():
    # Without sell-side target
    conv_no_ss, caps_no_ss = _apply_conviction_caps(
        conviction=80,
        data_quality_score=85.0,
        evidence_count=5,
        target_available=False,
        target_reason=None,
        data_sufficiency=65,
        has_sellside_target=False,
    )
    # With sell-side target
    conv_with_ss, caps_with_ss = _apply_conviction_caps(
        conviction=80,
        data_quality_score=85.0,
        evidence_count=5,
        target_available=False,
        target_reason=None,
        data_sufficiency=65,
        has_sellside_target=True,
    )
    assert conv_with_ss > conv_no_ss
    assert any("no_target" in r for r in caps_no_ss)
    assert not any("no_target" in r for r in caps_with_ss)


# ---------------------------------------------------------------------------
# Helpers to build a minimal finalize_symbol_decision call
# ---------------------------------------------------------------------------

def _noop_penalties(**_kw):
    return {"model_disagreement": 0.0, "data_sufficiency": 0.0, "risk_band": 0.0, "total": 0.0}


def _quality_score_fn(merged):
    return 65.0


def _valuation_score_fn(*, upside_pct, target_range, target_reason):
    return 60.0


def _risk_score_fn(**_kw):
    return 70.0


def _data_quality_fn(**_kw):
    return {"score_0_100": 80.0, "grade": "medium"}


def _composite_fn(*, quality_score, valuation_score, risk_score, penalties, data_quality_score):
    return 0.5 * quality_score + 0.3 * data_quality_score + 0.2 * valuation_score


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _final_action_fn(*, composite_score, upside_pct, target_available, data_quality_grade, target_reason):
    return ("POSITIVE", None) if composite_score >= 55 else ("NEUTRAL", None)


def _valuation_view_guard(view, upside_pct):
    return view, None


def _build_why_now(**_kw):
    return "why-now"


def _consensus_comparison(view, sell_side):
    return {}


def _build_rank_reason(merged_signals, label, penalties):
    return "test-reason"


def _safe_float(v):
    try:
        return float(v) if v is not None else None
    except Exception:
        return None


def _safe_pct(v):
    try:
        return float(v) if v is not None else None
    except Exception:
        return None


def _json_safe(v):
    return v


def _make_call(
    *,
    merged_signals=None,
    checklist=None,
    evidence_count=6,
    score_override=None,
    authoritative_view=None,
    authoritative_conviction=None,
    # Per-call overrides for edge cases (uncertainty gate etc.)
    price_sanity="ok",
    target_range=None,
    upside_pct=0.15,
    data_quality_override=None,
):
    ms = merged_signals or {}
    ck = checklist or {}
    _dq_fn = _data_quality_fn
    if data_quality_override is not None:
        _dq_fn = lambda **_kw: dict(data_quality_override)
    _tr = target_range if target_range is not None else {"available": True, "target_base": 150.0}
    return finalize_symbol_decision(
        row={},
        merged_signals=ms,
        facts_out=None,
        evidence_count=evidence_count,
        price_sanity=price_sanity,
        target_range=_tr,
        upside_pct=upside_pct,
        risk_band="low",
        price_signals={},
        price_fetch_errors=[],
        price_snapshot={"price": 130.0, "asof_ts": "2026-03-15T10:00:00", "source": "test"},
        price_sanity_detail=None,
        sell_side_consensus=None,
        valuation=None,
        catalysts=[],
        valuation_gap_label="undervalued",
        valuation_gap_conf=0.7,
        margin_of_safety=0.15,
        checklist=ck,
        thesis="Stock looks good",
        risks="Execution risk",
        explanation_short="Test",
        disclosure_text="",
        compute_penalties=_noop_penalties,
        score_quality_component=_quality_score_fn,
        score_valuation_component=_valuation_score_fn,
        score_risk_component=_risk_score_fn,
        score_data_quality=_dq_fn,
        compute_composite_score=_composite_fn,
        clamp=_clamp,
        final_action_from_components=_final_action_fn,
        apply_valuation_view_guard=_valuation_view_guard,
        build_why_now=_build_why_now,
        consensus_comparison=_consensus_comparison,
        build_rank_reason=_build_rank_reason,
        safe_float=_safe_float,
        safe_pct=_safe_pct,
        json_safe=_json_safe,
        authoritative_view=authoritative_view,
        authoritative_conviction=authoritative_conviction,
    )


# ---------------------------------------------------------------------------
# B7 — forensic cap
# ---------------------------------------------------------------------------

def test_forensic_high_beneish_caps_at_50(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", True)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    result = _make_call(
        checklist={
            "extra_context": {"forensic": {"beneish_m": -1.5}},  # > -2.22 → manipulation likely
            "piotroski_f": 6,
        },
        evidence_count=6,
    )
    assert result["conviction"] <= 50
    assert "forensic_flag_beneish" in result["checklist"]["conviction_caps_applied"]


def test_forensic_low_piotroski_caps_at_55(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", True)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    result = _make_call(
        checklist={
            "extra_context": {"forensic": {"beneish_m": -3.5}},  # clean beneish
            "piotroski_f": 3,  # weak earnings quality
        },
        evidence_count=6,
    )
    assert result["conviction"] <= 55
    assert "forensic_flag_piotroski" in result["checklist"]["conviction_caps_applied"]


def test_forensic_clean_accounting_bonus(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", True)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    # With no forensic bonus
    result_no_bonus = _make_call(
        checklist={
            "extra_context": {"forensic": {"beneish_m": -2.5}},  # between -2.22 and -3.0
            "piotroski_f": 8,
        },
        evidence_count=6,
    )
    # With clean accounting bonus
    result_bonus = _make_call(
        checklist={
            "extra_context": {"forensic": {"beneish_m": -3.5}},  # < -3.0
            "piotroski_f": 8,  # >= 7
        },
        evidence_count=6,
    )
    assert "forensic_quality_bonus" in result_bonus["checklist"]["conviction_caps_applied"]
    assert result_bonus["conviction"] >= result_no_bonus["conviction"]


def test_forensic_disabled_no_cap(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    result = _make_call(
        checklist={
            "extra_context": {"forensic": {"beneish_m": -1.0}},  # would trigger cap if enabled
            "piotroski_f": 2,
        },
        evidence_count=6,
    )
    assert "forensic_flag_beneish" not in result["checklist"]["conviction_caps_applied"]
    assert "forensic_flag_piotroski" not in result["checklist"]["conviction_caps_applied"]


# ---------------------------------------------------------------------------
# B9 — sector momentum penalty
# ---------------------------------------------------------------------------

def test_sector_underperforming_reduces_conviction(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", True)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    result_neutral = _make_call(
        merged_signals={
            "sector_momentum_signal": {"label": "neutral", "confidence": 0.5},
        },
        evidence_count=6,
    )
    result_penalty = _make_call(
        merged_signals={
            "sector_momentum_signal": {"label": "underperforming", "confidence": 0.5},
        },
        evidence_count=6,
    )
    # Underperforming sector should reduce conviction when model is POSITIVE
    assert result_penalty["conviction"] <= result_neutral["conviction"]
    caps = result_penalty["checklist"]["conviction_caps_applied"]
    assert "sector_headwind_penalty" in caps


def test_sector_outperforming_boosts_conviction(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", True)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    result_neutral = _make_call(
        merged_signals={
            "sector_momentum_signal": {"label": "neutral", "confidence": 0.5},
        },
        evidence_count=6,
    )
    result_boost = _make_call(
        merged_signals={
            "sector_momentum_signal": {"label": "outperforming", "confidence": 0.5},
        },
        evidence_count=6,
    )
    assert result_boost["conviction"] >= result_neutral["conviction"]
    assert "sector_tailwind_bonus" in result_boost["checklist"]["conviction_caps_applied"]


# ---------------------------------------------------------------------------
# B10 — consensus disagreement penalty
# ---------------------------------------------------------------------------

def test_consensus_disagreement_bearish_reduces_conviction(monkeypatch):
    """Model says POSITIVE (BUY), street says SELL → -20 penalty."""
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", True)

    result_agree = _make_call(
        merged_signals={
            "sell_side_consensus_signal": {"label": "buy", "confidence": 0.7},
        },
        evidence_count=6,
    )
    result_disagree = _make_call(
        merged_signals={
            "sell_side_consensus_signal": {"label": "sell", "confidence": 0.7},
        },
        evidence_count=6,
    )
    # Model is POSITIVE (composite > 55), street says SELL → conviction should drop
    caps = result_disagree["checklist"]["conviction_caps_applied"]
    assert "consensus_disagreement_bearish" in caps
    assert result_disagree["conviction"] <= result_agree["conviction"]


def test_consensus_disagreement_disabled_no_penalty(monkeypatch):
    monkeypatch.setattr(ranking_mod, "_FORENSIC_CAP_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_SECTOR_MOMENTUM_PENALTY_ENABLED", False)
    monkeypatch.setattr(ranking_mod, "_CONSENSUS_DISAGREEMENT_ENABLED", False)

    result = _make_call(
        merged_signals={
            "sell_side_consensus_signal": {"label": "sell", "confidence": 0.7},
        },
        evidence_count=6,
    )
    assert "consensus_disagreement_bearish" not in result["checklist"]["conviction_caps_applied"]


# ---------------------------------------------------------------------------
# Lead Analyst view pass-through (regression fix 2026-04-17)
# The finalizer was re-deriving view from deterministic components, which
# flipped ~60% of Lead Analyst verdicts (HCA POSITIVE → DB NEGATIVE, etc.).
# Fix: when authoritative_view is provided, preserve it unchanged.
# ---------------------------------------------------------------------------


def test_authoritative_view_preserves_positive_over_deterministic_negative():
    """Deterministic logic would vote NEUTRAL/POSITIVE based on composite —
    Lead Analyst's POSITIVE must pass through unchanged when supplied as
    authoritative. Conviction tracks the LA value, though downstream caps
    (MoS, forensic, sector, consensus) may still trim it."""
    # Compare: with authoritative_conviction=85 the caps trim the LA value;
    # without it, the deterministic formula runs. The VIEW must be identical
    # in both cases (POSITIVE preserved), and the authoritative conviction
    # must land closer to LA's 85 than to the deterministic baseline.
    result_auth = _make_call(
        merged_signals={},
        evidence_count=6,
        authoritative_view="POSITIVE",
        authoritative_conviction=85.0,
    )
    result_det = _make_call(
        merged_signals={},
        evidence_count=6,
    )
    assert result_auth["view"] == "POSITIVE"
    assert result_auth["checklist"].get("action_gate") == "lead_analyst"
    # Conviction path should begin with LA's 85 not the deterministic ~68.
    # After identical caps on both, the auth path should be ≥ det path.
    assert result_auth["conviction"] >= result_det["conviction"]


def test_authoritative_view_preserves_negative_when_composite_high():
    """Deterministic would lean POSITIVE (composite high, upside 15%) but
    Lead Analyst NEGATIVE must persist — this is the HCA/LMT case."""
    result = _make_call(
        merged_signals={
            "revenue_trend": {"label": "improving"},
            "profitability_fcf": {"label": "improving"},
        },
        evidence_count=8,
        authoritative_view="NEGATIVE",
        authoritative_conviction=60.0,
    )
    assert result["view"] == "NEGATIVE"
    assert result["checklist"].get("action_gate") == "lead_analyst"


def test_authoritative_view_ignored_when_none():
    """Legacy path (no authoritative_view) falls back to deterministic
    re-derivation as before."""
    result = _make_call(
        merged_signals={},
        evidence_count=6,
    )
    # The stub _final_action_fn returns POSITIVE when composite >= 55.
    # quality=65*0.5 + dq=80*0.3 + val=60*0.2 = 32.5 + 24 + 12 = 68.5 → POSITIVE
    assert result["view"] == "POSITIVE"
    assert result["checklist"].get("action_gate") != "lead_analyst"


def test_authoritative_view_rejects_invalid_labels():
    """Unknown authoritative_view values fall through to deterministic logic."""
    result = _make_call(
        merged_signals={},
        evidence_count=6,
        authoritative_view="HOLD",  # legacy label not recognized here
        authoritative_conviction=50.0,
    )
    # Should fall through to deterministic branch
    assert result["view"] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
    assert result["checklist"].get("action_gate") != "lead_analyst"


def test_authoritative_view_survives_uncertainty_gate_but_conviction_capped():
    """When 3+ uncertainty flags fire, conviction is capped at 35 but the
    authoritative view is preserved — the agent already saw the same
    uncertainty and made its call."""
    result = _make_call(
        merged_signals={},
        evidence_count=6,
        authoritative_view="POSITIVE",
        authoritative_conviction=90.0,
        # Force uncertainty_flags >= 3:
        price_sanity="missing",                     # flag 1: price_context_not_fresh
        target_range={"available": False},          # flag 2: valuation_not_actionable
        data_quality_override={"score_0_100": 15.0, "grade": "low"},  # flags 3 + 4
    )
    assert result["view"] == "POSITIVE", "LA view must not be flipped to NEUTRAL"
    assert result["conviction"] <= 35, "Conviction should still be capped"


def test_deterministic_view_still_forced_neutral_on_high_uncertainty():
    """The uncertainty gate's NEUTRAL-flip behaviour is preserved for the
    legacy path (no authoritative_view)."""
    result = _make_call(
        merged_signals={},
        evidence_count=6,
        price_sanity="missing",
        target_range={"available": False},
        data_quality_override={"score_0_100": 15.0, "grade": "low"},
    )
    assert result["view"] == "NEUTRAL"
    assert result["conviction"] <= 35


def test_authoritative_conviction_replaces_deterministic_before_caps():
    """LA conviction replaces the deterministic value BEFORE forensic /
    sector / consensus caps run, so caps trim LA's value (not the
    deterministic one)."""
    import app.engines.analyst_modules.ranking as ranking_mod
    # Enable forensic cap to prove LA's 80 gets trimmed to 55 (bad Piotroski)
    # rather than the deterministic value staying uncapped.
    orig = ranking_mod._FORENSIC_CAP_ENABLED
    ranking_mod._FORENSIC_CAP_ENABLED = True
    try:
        result = _make_call(
            merged_signals={},
            checklist={"piotroski_f": 3},  # weak — triggers cap at 55
            evidence_count=8,
            authoritative_view="POSITIVE",
            authoritative_conviction=80.0,
        )
    finally:
        ranking_mod._FORENSIC_CAP_ENABLED = orig
    assert result["view"] == "POSITIVE"
    assert result["conviction"] <= 55, "Piotroski cap should trim LA conviction"
