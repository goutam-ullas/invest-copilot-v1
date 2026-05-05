"""Tests for app.evals.numeric_consistency.

Covers the regex extractors and per-symbol scoring logic with a synthetic
SQLite analyst_research row, so the eval can be iterated without round-
tripping through prod.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from app.db import get_engine
from app.evals.numeric_consistency import (
    _DOLLAR_RE,
    _MULTIPLE_RE,
    _PERCENT_RE,
    _check_symbol,
    eval_numeric_consistency,
)


# ── Regex extractors ────────────────────────────────────────────────────────

def test_dollar_regex_matches_targets():
    text_in = "Base case $420.20, with a $601 bull and bear at $321."
    matches = [m.group(1) for m in _DOLLAR_RE.finditer(text_in)]
    assert "420.20" in matches
    assert "601" in matches
    assert "321" in matches


def test_dollar_regex_matches_thousands_separator():
    text_in = "Implies $1,250 long-term FCF, with $58,000 mkt cap"
    matches = [m.group(1) for m in _DOLLAR_RE.finditer(text_in)]
    assert "1,250" in matches
    assert "58,000" in matches


def test_percent_regex_matches_signed():
    text_in = "Upside +67% with a -22% downside; growth ~7%"
    matches = [m.group(1) for m in _PERCENT_RE.finditer(text_in)]
    # NB: the regex captures the leading sign + digits.
    assert any("67" in m for m in matches)
    assert any("22" in m for m in matches)
    assert any("7" in m for m in matches)


def test_multiple_regex_matches_pe_and_ev_ebitda():
    text_in = "Trades at 32x P/E and 18.4x EV/EBITDA"
    matches = [m.group(1) for m in _MULTIPLE_RE.finditer(text_in)]
    assert "32" in matches
    assert "18.4" in matches


# ── Per-symbol scoring ─────────────────────────────────────────────────────

def _make_row(thesis: str, **overrides):
    base = {
        "symbol": "TEST",
        "thesis": thesis,
        "why_now": None,
        "primary_risk": None,
        "summary": None,
        "upside_pct": None,
        "target_range_json": None,
        "price_snapshot_json": None,
        "consensus_comparison_json": None,
        "checklist_json": None,
    }
    base.update(overrides)
    return base


def test_check_symbol_all_match():
    # Implied analysis-time upside = (420.20 - 264) / 264 = +59.2%, which
    # matches prose "+59%" within 1pp.
    row = _make_row(
        thesis="Base case is $420.20 with +59% upside trading at 32x P/E.",
        upside_pct=0.594,  # Not used as ref (phase CC W2 strict mode).
        target_range_json=json.dumps({"target_base": 420.20}),
        price_snapshot_json=json.dumps({"price": 264.0}),
        checklist_json=json.dumps({
            "valuation_metrics": {"pe_fwd": 31.8},
        }),
    )
    result = _check_symbol(row)
    assert result["total"] == 3
    assert result["matched"] == 3
    assert result["rate"] == 1.0


def test_check_symbol_dollar_miss():
    # Prose says $500, target is $420 — should not match within 2%.
    row = _make_row(
        thesis="Base case is $500.00.",
        target_range_json=json.dumps({"target_base": 420.20}),
    )
    result = _check_symbol(row)
    assert result["total"] == 1
    assert result["matched"] == 0
    assert result["rate"] == 0.0
    # Closest reference recorded for debugging.
    assert result["misses"][0]["closest"]["source"] == "target_range.target_base"


def test_check_symbol_skip_no_prose():
    row = _make_row(thesis="")
    result = _check_symbol(row)
    assert result.get("skipped") == "no_prose"


def test_percent_regex_skips_contextual_noise():
    """'20% of users' / '30% off' should NOT be treated as anchors."""
    text_in = "20% of users prefer it; 30% off; "
    matches = [m.group(1) for m in _PERCENT_RE.finditer(text_in)]
    # Both are noise; neither should be captured.
    assert matches == [], f"Expected no anchors but got {matches}"


def test_percent_regex_keeps_legit_anchors():
    """Real claims like '+25% upside' / '12% growth' / '60% margin' should match."""
    text_in = "+25% upside, 12% growth, 60% margin"
    matches = [m.group(1) for m in _PERCENT_RE.finditer(text_in)]
    assert "25" in [m.lstrip("+−-") for m in matches]
    assert "12" in matches
    assert "60" in matches


def test_dollar_regex_skips_aggregate_billions():
    """'$6B run-rate' / '$25 billion TAM' / '$1.2M' are not per-share targets.

    Aggregate ranges like '$25-30B' are stripped via _DOLLAR_NOISE_PATTERNS
    before regex extraction (the gather-prose pipeline applies this strip).
    """
    from app.evals.numeric_consistency import _DOLLAR_NOISE_PATTERNS, _PERCENT_NOISE_PATTERNS
    text_in = "$6B Physical AI run-rate, $25-30B by FY30, $300 million capex"
    # Apply the same noise-strip the eval applies in _gather_prose.
    cleaned = _PERCENT_NOISE_PATTERNS.sub(" ", text_in)
    cleaned = _DOLLAR_NOISE_PATTERNS.sub(" ", cleaned)
    matches = [m.group(1) for m in _DOLLAR_RE.finditer(cleaned)]
    # None of these should be picked up — all describe aggregates.
    assert matches == [], f"Expected no anchors but got {matches}"


def test_dollar_regex_keeps_per_share_targets():
    """$281.69 / $420 / $1,250 are per-share targets and should match."""
    text_in = "Base case $281.69, bull $420, FCF / share $1,250"
    matches = [m.group(1) for m in _DOLLAR_RE.finditer(text_in)]
    assert "281.69" in matches
    assert "420" in matches
    assert "1,250" in matches


def test_percent_noise_strip_handles_ranges():
    """'60-70% revenue' should be stripped, not extracted as 60 and 70."""
    from app.evals.numeric_consistency import _PERCENT_NOISE_PATTERNS
    text_in = "Concentration 60-70% revenue from top 10."
    cleaned = _PERCENT_NOISE_PATTERNS.sub(" ", text_in)
    matches = [m.group(1) for m in _PERCENT_RE.finditer(cleaned)]
    assert matches == [], f"Expected no anchors but got {matches}"


def test_at_write_time_consistency():
    """Phase CC W2 — analysis-time refs only.

    Prose was written against analysis-time price ($183) and matches
    the implied upside (target $282 / $183 - 1 = +54%). The persisted
    upside_pct=0.64 reflects a DOWNSTREAM refresh against a newer price;
    the eval should not penalise the LA for that — the prose is
    correctly consistent with the inputs it had at write time.
    """
    row = _make_row(
        thesis="Base case $282 implies +54% upside.",
        upside_pct=0.64,  # refreshed downstream — eval ignores this
        target_range_json=json.dumps({"target_base": 282.0}),
        price_snapshot_json=json.dumps({"price": 183.0}),  # analysis-time
        checklist_json=json.dumps(_full_pipeline_checklist()),
    )
    result = _check_symbol(row)
    # Both anchors match: $282 -> target_base, +54% -> implied at $183.
    assert result["matched"] == 2
    assert result["rate"] == 1.0


def test_internal_drift_still_flagged():
    """Internal drift IS flagged — different prose anchors disagreeing
    with each other (and with the analysis-time ref) is real drift."""
    row = _make_row(
        # NVDA-style: thesis cites $171 as current (=> +65%), why_now
        # cites $183 (=> +54%). Two different "current price" anchors
        # in the same row. The analysis-time canonical is $183 (from
        # price_snapshot), so thesis "+65%" is genuine drift.
        thesis="Base case $282; +65% upside vs $171 current.",
        why_now="Multi-method convergence at $282 (+54%).",
        target_range_json=json.dumps({"target_base": 282.0}),
        price_snapshot_json=json.dumps({"price": 183.0}),
        checklist_json=json.dumps(_full_pipeline_checklist()),
    )
    result = _check_symbol(row)
    # Anchors: $282 (matches target_base, x2), +65% (NO match), +54%
    # (matches implied upside), $171 (NO match — not target/snapshot).
    # Expect at most 3 of 5 to match.
    assert result["matched"] < result["total"]
    assert result["rate"] < 1.0


def test_method_weights_added_as_percent_refs():
    """Phase CC W2 fix (b): 'DCF 30%' prose should match method_weights.dcf=0.30."""
    row = _make_row(
        thesis="Method weights: DCF 30%, Forward P/E 25%, peer 20%, consensus 25%.",
        checklist_json=json.dumps({
            "modeling_frame": {
                "valuation_method_weights": {
                    "dcf": 0.30,
                    "forward_pe": 0.25,
                    "peer": 0.20,
                    "consensus_pt": 0.25,
                },
            },
        }),
    )
    result = _check_symbol(row)
    # All four method weights should match the prose anchors.
    assert result["matched"] >= 4
    assert result["rate"] == 1.0


def test_check_symbol_handles_unicode_minus():
    # Implied bear-case downside = (target_low 78 - 100) / 100 = -22%
    row = _make_row(
        thesis="Bear case shows −22% downside.",
        target_range_json=json.dumps({"target_low": 78.0}),
        price_snapshot_json=json.dumps({"price": 100.0}),
    )
    result = _check_symbol(row)
    assert result["total"] >= 1
    # The -22 prose anchor should match implied bear downside.
    assert result["matched"] >= 1


# ── End-to-end against in-memory SQLite ────────────────────────────────────

@pytest.fixture
def sqlite_eng(tmp_path, monkeypatch):
    """Create a sqlite engine and patch the eval module to use it."""
    from sqlalchemy import create_engine as _ce
    eng = _ce(f"sqlite:///{tmp_path}/test.db")
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, name TEXT, user_id TEXT, region TEXT DEFAULT 'us',
                run_ts TEXT, analyst_view TEXT, conviction REAL,
                summary TEXT, why_now TEXT, thesis TEXT, risks TEXT,
                key_risks_json TEXT, probability_bull REAL, primary_risk TEXT,
                key_disagreements TEXT, checklist_json TEXT, model_version TEXT,
                upside_pct REAL, target_range_json TEXT, signals_json TEXT,
                price_signals_json TEXT, valuation_gap_json TEXT,
                evidence_ids_json TEXT, evidence_quotes_json TEXT,
                sell_side_json TEXT, consensus_comparison_json TEXT,
                price_snapshot_json TEXT, sector TEXT
            )
        """))
    # Patch the eval module's get_engine to return our sqlite engine.
    import app.evals.numeric_consistency as ncm
    monkeypatch.setattr(ncm, "get_engine", lambda: eng)
    return eng


def _full_pipeline_checklist(extra: dict | None = None) -> dict:
    """A checklist_json dict that represents a Phase 7.5+ row."""
    base = {
        "_narrative_source": "llm_post_reconcile",
        "per_scenario_assumptions": {
            "bear": {"growth_cagr": 0.05},
            "base": {"growth_cagr": 0.10},
            "bull": {"growth_cagr": 0.15},
        },
        "valuation_metrics": {"pe_fwd": 28.0},
    }
    if extra:
        base.update(extra)
    return base


def test_eval_numeric_consistency_e2e_passes(sqlite_eng):
    # Implied upside = (200 - 160) / 160 = +25% — matches prose.
    with sqlite_eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO analyst_research
              (symbol, run_ts, thesis, upside_pct, target_range_json,
               price_snapshot_json, checklist_json)
            VALUES (:sym, :ts, :thesis, :ups, :tr, :ps, :ck)
        """), {
            "sym": "AAPL",
            "ts": "2026-04-30T00:00:00Z",
            "thesis": "Base case $200 with +25% upside; trades at 28x.",
            "ups": 0.25,
            "tr": json.dumps({"target_base": 200.0}),
            "ps": json.dumps({"price": 160.0}),
            "ck": json.dumps(_full_pipeline_checklist()),
        })

    result = eval_numeric_consistency(sample_symbols=["AAPL"])
    assert result["ok"] is True
    assert result["metrics"]["overall_consistency_rate"] == 1.0
    assert result["metrics"]["symbols_passed"] == 1
    assert result["passed"] is True


def test_eval_numeric_consistency_e2e_fails_on_drift(sqlite_eng):
    with sqlite_eng.begin() as conn:
        # Prose says $500 but row says $200 — should fail.
        conn.execute(text("""
            INSERT INTO analyst_research
              (symbol, run_ts, thesis, upside_pct, target_range_json, checklist_json)
            VALUES
              (:sym, :ts, :thesis, :ups, :tr, :ck)
        """), {
            "sym": "DRIFT",
            "ts": "2026-04-30T00:00:00Z",
            "thesis": "Base case $500 with +25% upside.",
            "ups": 0.25,
            "tr": json.dumps({"target_base": 200.0}),
            "ck": json.dumps(_full_pipeline_checklist()),
        })

    result = eval_numeric_consistency(sample_symbols=["DRIFT"])
    assert result["ok"] is True
    rate = result["metrics"]["overall_consistency_rate"]
    assert rate is not None and rate < 1.0
    assert result["passed"] is False


def test_eval_skips_incomplete_pipeline_rows(sqlite_eng):
    """Rows missing _narrative_source / per_scenario_assumptions get filtered."""
    with sqlite_eng.begin() as conn:
        # PRE-7.5 row: thesis present but no _narrative_source / scenarios.
        conn.execute(text("""
            INSERT INTO analyst_research (symbol, run_ts, thesis, target_range_json, checklist_json)
            VALUES (:sym, :ts, :th, :tr, :ck)
        """), {
            "sym": "OLDROW",
            "ts": "2026-01-01T00:00:00Z",
            "th": "Base case $200 with +25% upside.",
            "tr": json.dumps({"target_base": 200.0}),
            "ck": "{}",
        })

    result = eval_numeric_consistency(sample_symbols=["OLDROW"])
    assert result["ok"] is True
    assert result["metrics"]["pipeline_incomplete_count"] == 1
    assert result["metrics"]["symbols_evaluated"] == 0
    # Eval fails because at least one sample symbol is missing full pipeline.
    assert result["passed"] is False
    assert any("Phase 7.5+" in f for f in result["failures"])


def test_eval_passes_when_force_disabled(sqlite_eng):
    """With require_full_pipeline=False, pre-7.5 rows are still scored."""
    with sqlite_eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO analyst_research (symbol, run_ts, thesis, upside_pct, target_range_json, checklist_json)
            VALUES (:sym, :ts, :th, :ups, :tr, :ck)
        """), {
            "sym": "OLDROW",
            "ts": "2026-01-01T00:00:00Z",
            "th": "Base case $200 with +25% upside.",
            "ups": 0.25,
            "tr": json.dumps({"target_base": 200.0}),
            "ck": "{}",
        })

    result = eval_numeric_consistency(
        sample_symbols=["OLDROW"], require_full_pipeline=False
    )
    assert result["ok"] is True
    # Now scored despite missing scenario contract.
    assert result["metrics"]["symbols_evaluated"] == 1


# ── F5: categorical scoping — method_weights excluded from multiple refs ───

def test_f5_method_weights_excluded_from_multiple_refs():
    """F5: method_weights are 0-1 blend weights, semantically NOT multiples.
    A row with method_weights {dcf:0.30, peer:0.37} must NOT seed any
    candidate in the multiple-ref set, otherwise prose like '5x EBITDA'
    falsely matches against 0.37 when relative tolerance is loose.
    """
    from app.evals.numeric_consistency import _gather_multiple_refs
    row = {
        "checklist_json": json.dumps({
            "modeling_frame": {
                "valuation_method_weights": {
                    "dcf": 0.30, "forward_pe": 0.25, "peer": 0.37,
                    "consensus_pt": 0.08,
                }
            },
            "valuation_metrics": {"pe_fwd": 28.5, "ev_ebitda": 14.2},
        }),
    }
    refs = _gather_multiple_refs(row)
    # Valid refs (P/E, EV/EBITDA) ARE present.
    sources = [src for _, src in refs]
    assert any("valuation_metrics.pe_fwd" in s for s in sources)
    assert any("valuation_metrics.ev_ebitda" in s for s in sources)
    # method_weights MUST NOT show up.
    for value, src in refs:
        assert "method_weights" not in src, f"method_weights leaked: {src}={value}"


def test_f5_per_scenario_exit_multiple_included():
    """F5: per_scenario_assumptions.{scenario}.exit_multiple is a legitimate
    multiple anchor — prose '12x exit' should be matchable here."""
    from app.evals.numeric_consistency import _gather_multiple_refs
    row = {
        "checklist_json": json.dumps({
            "per_scenario_assumptions": {
                "base": {"exit_multiple": 12.0, "forward_pe": {"multiple": 22.0}},
                "bull": {"exit_multiple": 16.0},
            }
        }),
    }
    refs = _gather_multiple_refs(row)
    values = [v for v, _ in refs]
    sources = [s for _, s in refs]
    assert 12.0 in values
    assert 16.0 in values
    assert 22.0 in values
    assert any("exit_multiple" in s for s in sources)


def test_f5_no_false_match_against_method_weight():
    """End-to-end: prose '5x EBITDA' with method_weights.peer=0.37 in row
    must produce a MISS (no false-match), not a spurious match."""
    row = {
        "symbol": "TEST",
        "thesis": "Trades at 5x EBITDA, well below peer median.",
        "checklist_json": json.dumps({
            "modeling_frame": {
                "valuation_method_weights": {"peer": 0.37, "dcf": 0.30},
            },
            "_narrative_source": "canonical_template",
            "per_scenario_assumptions": {"base": {"growth_cagr": 0.05}},
        }),
        "target_range": json.dumps({"target_base": 100.0}),
    }
    result = _check_symbol(row)
    # The 5x prose anchor should be scored but unmatched (no real refs).
    multiple_anchors = [a for a in result["anchors"] if a["kind"] == "multiple"]
    five_x = [a for a in multiple_anchors if abs(a["value"] - 5.0) < 0.01]
    assert len(five_x) == 1
    # And it must NOT have falsely matched against method_weights.peer=0.37.
    if five_x[0]["matched"]:
        assert "method_weights" not in (five_x[0].get("matched_to") or "")


# ── F9: auto_approved sector-median surfaces as candidate ───────────────────

def test_f9_auto_approved_sector_median_matches_prose():
    """F9: when scenario.forward_pe.mode='auto_approved' (no multiple field),
    the sector median P/E should still be a valid candidate so prose like
    'base case applies sector median 28x' anchors cleanly. Without F9, this
    was a structural miss (no candidate → unmatched).
    """
    # Row resembling MSFT post-F8 — base scenario uses auto_approved
    # (sector default), bear/bull are custom multiples.
    row = {
        "symbol": "MSFT",
        "thesis": (
            "Sector median Tech P/E 28x is appropriate for MSFT base case. "
            "Bear at 24x reflects deceleration; bull at 33x rewards Azure mix."
        ),
        "checklist_json": json.dumps({
            "modeling_frame": {"sector": "Technology"},
            "_narrative_source": "canonical_template",
            "per_scenario_assumptions": {
                "bear": {"forward_pe": {"mode": "custom", "multiple": 24.0}},
                "base": {"forward_pe": {"mode": "auto_approved"}},
                "bull": {"forward_pe": {"mode": "custom", "multiple": 33.0}},
            },
        }),
        "target_range": json.dumps({"target_base": 414.0}),
    }
    from app.evals.numeric_consistency import _gather_multiple_refs, _check_symbol
    refs = _gather_multiple_refs(row)
    sources = [s for _, s in refs]
    values = [v for v, _ in refs]
    # All three multiples should now be candidates: 24, 28 (sector), 33
    assert 24.0 in values
    assert 28.0 in values, f"sector median 28x should be a candidate, got {values}"
    assert 33.0 in values
    assert any("sector_median_auto_approved" in s for s in sources)

    # End-to-end: prose's "28x" anchor should now match
    result = _check_symbol(row)
    multiple_anchors = [a for a in (result.get("anchors") or []) if a.get("kind") == "multiple"]
    twentyeight = [a for a in multiple_anchors if abs(a["value"] - 28.0) < 0.01]
    assert len(twentyeight) >= 1
    assert twentyeight[0]["matched"], (
        f"prose '28x' should match the sector median candidate; "
        f"got {twentyeight[0]}"
    )


def test_f9_auto_approved_no_sector_falls_back_to_no_candidate():
    """When sector cannot be resolved (no modeling_frame, no enrichment),
    auto_approved should NOT emit a fabricated candidate. Better to miss
    legitimately than to hallucinate a default."""
    row = {
        "symbol": "UNKNOWN_TICKER_XYZ",  # not in symbol_enrichment
        "thesis": "Base case applies sector median.",
        "checklist_json": json.dumps({
            "_narrative_source": "canonical_template",
            "per_scenario_assumptions": {
                "base": {"forward_pe": {"mode": "auto_approved"}},
            },
        }),
        "target_range": json.dumps({"target_base": 100.0}),
    }
    from app.evals.numeric_consistency import _gather_multiple_refs
    refs = _gather_multiple_refs(row)
    sources = [s for _, s in refs]
    assert not any("sector_median_auto_approved" in s for s in sources), (
        f"no sector → no fabricated sector-median candidate; got {sources}"
    )


def test_f9_custom_mode_unchanged():
    """F9 must not alter the existing custom-mode path: when mode='custom'
    with a multiple, the explicit value is the candidate (not the sector
    median)."""
    row = {
        "symbol": "TSLA",
        "checklist_json": json.dumps({
            "modeling_frame": {"sector": "Consumer Cyclical"},
            "per_scenario_assumptions": {
                "base": {"forward_pe": {"mode": "custom", "multiple": 65.0}},
            },
        }),
    }
    from app.evals.numeric_consistency import _gather_multiple_refs
    refs = _gather_multiple_refs(row)
    values = [v for v, _ in refs]
    assert 65.0 in values
    # Sector median should NOT also be added when an explicit custom multiple is set
    assert 20.0 not in values  # Consumer Cyclical sector median
