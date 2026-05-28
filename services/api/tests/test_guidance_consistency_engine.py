"""Tests for the guidance_consistency_engine (B3.a).

Unit-tests:
 - _classify_pair: every (direction, surprise_pct) → (outcome, classification)
 - _next_quarter rollover
 - _quarter_label_from_period_end
 - _band_for_score thresholds
 - compute_guidance_consistency end-to-end with seeded transcripts + actuals
 - DB write/read cycle with run_guidance_consistency_refresh
 - Idempotent UPSERT on (symbol, region)
 - INSUFFICIENT band when n < min
 - Dynamic ledger token surfaces
 - Header rule detects "### GUIDANCE CONSISTENCY"
"""
from __future__ import annotations

import json
import os
from typing import Any

import pytest
from sqlalchemy import create_engine, text

os.environ["GUIDANCE_CONSISTENCY_ENABLED"] = "1"

from app.engines import guidance_consistency_engine as gce  # noqa: E402
from app.engines.evidence_provenance import (  # noqa: E402
    _DYNAMIC_PROVENANCE,
    build_briefing_ledger,
    compute_ledger,
)
from app.migrations.runner import run_migrations  # noqa: E402


# ── Pure functions ─────────────────────────────────────────────────────


def test_classify_raise_then_beat():
    assert gce._classify_pair("raised", 7.5) == ("HIT", "raise_then_beat")


def test_classify_raise_then_over_promise():
    assert gce._classify_pair("raised", -8.0) == ("MISS", "OVER_PROMISE")


def test_classify_raise_then_soft_miss():
    assert gce._classify_pair("raised", -3.0) == ("MISS", "raise_then_soft_miss")


def test_classify_raise_then_inline():
    assert gce._classify_pair("raised", 1.0) == ("HIT", "raise_then_inline")


def test_classify_lowered_then_miss():
    assert gce._classify_pair("lowered", -8.0) == ("HIT", "lower_then_miss")


def test_classify_lowered_then_sandbag():
    assert gce._classify_pair("lowered", 7.0) == ("MISS", "SANDBAG")


def test_classify_maintained_inline():
    assert gce._classify_pair("maintained", 0.5) == ("HIT", "maintain_then_inline")


def test_classify_maintained_beat_is_miss():
    assert gce._classify_pair("maintained", 6.0) == ("MISS", "maintain_then_beat")


def test_next_quarter_rolls_year():
    assert gce._next_quarter("2025Q4") == "2026Q1"
    assert gce._next_quarter("2025Q3") == "2025Q4"
    assert gce._next_quarter("2025Q1") == "2025Q2"


def test_next_quarter_invalid():
    assert gce._next_quarter("not-a-quarter") is None
    assert gce._next_quarter("") is None


def test_quarter_label_from_period_end():
    assert gce._quarter_label_from_period_end("2025-09-30") == "2025Q3"
    assert gce._quarter_label_from_period_end("2025-03") == "2025Q1"
    assert gce._quarter_label_from_period_end("2025-12-31") == "2025Q4"
    assert gce._quarter_label_from_period_end("invalid") is None
    assert gce._quarter_label_from_period_end("") is None


def test_band_thresholds():
    # n below the minimum-for-band returns INSUFFICIENT regardless of score
    assert gce._band_for_score(100.0, 2) == "INSUFFICIENT"
    # At/above minimum, score determines band
    assert gce._band_for_score(80.0, 4) == "HIGH"
    assert gce._band_for_score(60.0, 4) == "MEDIUM"
    assert gce._band_for_score(40.0, 4) == "LOW"


# ── End-to-end with seeded data ────────────────────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'gc.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(
        "app.engines.guidance_consistency_engine.get_engine", lambda: eng
    )
    return eng


def _seed_transcript(conn, symbol: str, quarter_label: str, direction: str):
    """Seed an earnings_transcript_signals row with the given guidance
    direction. Only inserts into columns guaranteed by the base migration
    (0103); analyst_endorsements is added by 0104 via ALTER TABLE which
    SQLite silently no-ops, so we don't reference it here."""
    fg = json.dumps({
        "revenue_direction": direction,
        "margin_direction": "not_given",
        "capex_direction": "not_given",
        "revenue_range": None,
        "margin_range": None,
        "guidance_horizon": "Q",
        "key_guidance_quote": "stub",
    })
    conn.execute(text("""
        INSERT INTO earnings_transcript_signals
          (symbol, quarter_label, call_date,
           forward_guidance, qna_concerns,
           secular_narrative, confidence_signals, raised_topics,
           summary, raw_transcript_hash, model_version)
        VALUES
          (:symbol, :ql, NULL,
           :fg, '[]',
           '[]', '{}', '[]',
           'stub', :hh, 'test_v1')
    """), {"symbol": symbol, "ql": quarter_label, "fg": fg, "hh": f"hash-{quarter_label}"})


def _seed_actual(conn, symbol: str, period_end: str, surprise_pct: float):
    conn.execute(text("""
        INSERT INTO earnings_actuals
          (symbol, period_end, actual_eps, estimated_eps,
           surprise_pct, surprise_dir, reported_at, source)
        VALUES
          (:s, :p, 1.0, 1.0, :sp, 'beat', NULL, 'test')
    """), {"s": symbol, "p": period_end, "sp": surprise_pct})


def test_compute_credibility_signal_full_path(db_engine):
    """Seed 6 paired quarters where management raised 4× and lowered 2×;
    1 raise turned into an over-promise miss; 1 lowered turned into a
    sandbag beat. Expect hits=4, misses=2, over_promise=1, sandbag=1."""
    with db_engine.connect() as conn:
        # Quarter Q3 2024: raised → Q4 2024 beat by +6%  → HIT (raise_then_beat)
        _seed_transcript(conn, "TEST", "2024Q3", "raised")
        _seed_actual(conn, "TEST", "2024-12-31", 6.0)
        # Q4 2024: raised → Q1 2025 missed -8% → MISS (OVER_PROMISE)
        _seed_transcript(conn, "TEST", "2024Q4", "raised")
        _seed_actual(conn, "TEST", "2025-03-31", -8.0)
        # Q1 2025: raised → Q2 2025 beat +4% → HIT
        _seed_transcript(conn, "TEST", "2025Q1", "raised")
        _seed_actual(conn, "TEST", "2025-06-30", 4.0)
        # Q2 2025: raised → Q3 2025 in-line +1.5% → HIT
        _seed_transcript(conn, "TEST", "2025Q2", "raised")
        _seed_actual(conn, "TEST", "2025-09-30", 1.5)
        # Q3 2025: lowered → Q4 2025 missed -10% → HIT (lower_then_miss)
        _seed_transcript(conn, "TEST", "2025Q3", "lowered")
        _seed_actual(conn, "TEST", "2025-12-31", -10.0)
        # Q4 2025: lowered → Q1 2026 SANDBAG beat +9% → MISS (SANDBAG)
        _seed_transcript(conn, "TEST", "2025Q4", "lowered")
        _seed_actual(conn, "TEST", "2026-03-31", 9.0)
        conn.commit()

    sig = gce.compute_guidance_consistency("TEST")
    assert sig is not None
    assert sig["n_quarters_analyzed"] == 6
    assert sig["hits_count"] == 4
    assert sig["misses_count"] == 2
    assert sig["over_promise_count"] == 1
    assert sig["sandbag_count"] == 1
    assert sig["credibility_score"] == pytest.approx(66.7, abs=0.1)
    assert sig["band"] == "MEDIUM"  # 66.7% → MEDIUM (50..<75)
    assert len(sig["per_quarter_records"]) == 6


def test_compute_returns_none_when_no_history(db_engine):
    assert gce.compute_guidance_consistency("NOSUCH") is None


def test_compute_insufficient_band_when_few_quarters(db_engine):
    with db_engine.connect() as conn:
        _seed_transcript(conn, "FOO", "2025Q1", "raised")
        _seed_actual(conn, "FOO", "2025-06-30", 6.0)
        _seed_transcript(conn, "FOO", "2025Q2", "raised")
        _seed_actual(conn, "FOO", "2025-09-30", 6.0)
        conn.commit()
    sig = gce.compute_guidance_consistency("FOO")
    assert sig is not None
    assert sig["n_quarters_analyzed"] == 2
    # 2 < _MIN_QUARTERS_FOR_BAND (4)
    assert sig["band"] == "INSUFFICIENT"


def test_run_refresh_persists_and_fetch(db_engine):
    with db_engine.connect() as conn:
        for qi, (ql, pe, sp) in enumerate([
            ("2024Q3", "2024-12-31", 6.0),
            ("2024Q4", "2025-03-31", 4.0),
            ("2025Q1", "2025-06-30", 5.5),
            ("2025Q2", "2025-09-30", 3.0),
        ]):
            _seed_transcript(conn, "BAR", ql, "raised")
            _seed_actual(conn, "BAR", pe, sp)
        conn.commit()
    result = gce.run_guidance_consistency_refresh(symbols=["BAR"])
    assert result["ok"] is True
    assert result["written"] == 1
    sig = gce.fetch_guidance_consistency("BAR")
    assert sig is not None
    assert sig["hits_count"] == 4
    assert sig["misses_count"] == 0
    assert sig["band"] == "HIGH"


def test_run_refresh_upsert_idempotent(db_engine):
    with db_engine.connect() as conn:
        for ql, pe, sp in [
            ("2024Q3", "2024-12-31", 6.0),
            ("2024Q4", "2025-03-31", 4.0),
            ("2025Q1", "2025-06-30", 5.5),
            ("2025Q2", "2025-09-30", 3.0),
        ]:
            _seed_transcript(conn, "BAZ", ql, "raised")
            _seed_actual(conn, "BAZ", pe, sp)
        conn.commit()
    gce.run_guidance_consistency_refresh(symbols=["BAZ"])
    gce.run_guidance_consistency_refresh(symbols=["BAZ"])  # second call → upsert
    # Only one row per (symbol, region) — UNIQUE constraint
    with db_engine.connect() as conn:
        n = conn.execute(text(
            "SELECT COUNT(*) FROM guidance_consistency WHERE symbol = 'BAZ'"
        )).scalar()
    assert n == 1


def test_run_refresh_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(gce, "GUIDANCE_CONSISTENCY_ENABLED", False)
    result = gce.run_guidance_consistency_refresh(symbols=["AAA"])
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_refresh_sweeps_all_symbols_when_none_passed(db_engine):
    with db_engine.connect() as conn:
        _seed_transcript(conn, "ALICE", "2024Q3", "raised")
        _seed_actual(conn, "ALICE", "2024-12-31", 6.0)
        _seed_transcript(conn, "BOB", "2024Q3", "lowered")
        _seed_actual(conn, "BOB", "2024-12-31", -6.0)
        conn.commit()
    result = gce.run_guidance_consistency_refresh()  # no symbols arg
    assert result["ok"] is True
    # Both symbols seen — at least 1 INSUFFICIENT each → may still write
    # If we have INSUFFICIENT rows persisted; otherwise no_data.
    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT symbol FROM guidance_consistency ORDER BY symbol"
        )).fetchall()
    syms = {r[0] for r in rows}
    assert syms == {"ALICE", "BOB"}


# ── Provenance / ledger ───────────────────────────────────────────────


def test_dynamic_provenance_carries_guidance_consistency_token():
    assert "guidance_consistency" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["guidance_consistency"]
    assert "Guidance consistency" in label
    assert prov == "self_reported"


def test_compute_ledger_counts_guidance_consistency_as_self_reported():
    class _FakeBriefing:
        symbol = "AAPL"
        valuation_methods = None
        dispersion = None
        forensic = None
        fundamentals = None
        consensus = None
        sell_side = None
        technicals = None
        filing_sentiment = None
        insider = None
        forward_model = None
        comps = None
        quant_baseline = None
    led = compute_ledger(_FakeBriefing(), dynamic_present={"guidance_consistency": True})
    labels = {b["block"] for b in led["blocks"]}
    assert "Guidance consistency (track record of guide vs outturn)" in labels
    assert led["counts"]["self_reported"] == 1


def test_header_rule_detects_guidance_consistency_block():
    txt = (
        "### GUIDANCE CONSISTENCY (8Q track record, band HIGH)\n"
        "  Management guided correctly 7/8 of last 8 quarters.\n"
    )
    led = build_briefing_ledger(txt)
    labels = [b["block"] for b in led]
    assert "Guidance consistency (track record of guide vs outturn)" in labels
