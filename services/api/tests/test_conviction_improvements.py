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
):
    ms = merged_signals or {}
    ck = checklist or {}
    return finalize_symbol_decision(
        row={},
        merged_signals=ms,
        facts_out=None,
        evidence_count=evidence_count,
        price_sanity="ok",
        target_range={"available": True, "target_base": 150.0},
        upside_pct=0.15,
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
        score_data_quality=_data_quality_fn,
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
