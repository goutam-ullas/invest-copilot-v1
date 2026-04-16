"""Tests for the Level-4 calibration feedback loop.

Covers three surfaces:
  1. Pure regression helper (`_aggregate_bias`) — unit tests with synthetic pairs.
  2. Engine round-trip (`run_calibration_feedback`) against an in-memory DB
     seeded with synthetic `symbol_assumptions_history` + `earnings_actuals`.
  3. Calibrator integration — verify that `_compute_assumptions` subtracts the
     sector bias when `CALIBRATION_FEEDBACK_ENABLED` is on AND the caller
     passes corrections, and that `source_provenance` reflects it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import text


# ---------------------------------------------------------------------------
# Pure helpers — no DB
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_aggregate_bias_computes_median_per_sector(monkeypatch):
    """_aggregate_bias groups by sector and takes the median signed error."""
    from app.engines import assumption_calibration_feedback as fb

    # Stub _symbol_sector so we don't hit the enrichment engine
    sector_map = {
        "AAPL": "Technology",
        "MSFT": "Technology",
        "NVDA": "Technology",
        "KO": "Consumer Staples",
        "PEP": "Consumer Staples",
        "WMT": "Consumer Staples",
    }
    monkeypatch.setattr(
        fb, "_symbol_sector", lambda sym, conn: sector_map.get(sym.upper())
    )

    # Tech: predicted 0.25, realized 0.15 → error +0.10 for all three
    # Staples: predicted 0.08, realized 0.04 → error +0.04 for all three
    pairs = [
        ("AAPL", 0.25, 0.15),
        ("MSFT", 0.25, 0.15),
        ("NVDA", 0.25, 0.15),
        ("KO", 0.08, 0.04),
        ("PEP", 0.08, 0.04),
        ("WMT", 0.08, 0.04),
    ]
    result = fb._aggregate_bias(pairs, conn=None)

    assert "Technology" in result
    tech_bias, tech_n = result["Technology"]
    assert tech_bias == 0.10
    assert tech_n == 3

    assert "Consumer Staples" in result
    staples_bias, staples_n = result["Consumer Staples"]
    assert staples_bias == 0.04
    assert staples_n == 3


@pytest.mark.unit
def test_aggregate_bias_respects_min_sample(monkeypatch):
    """Fewer than _MIN_SAMPLE observations per sector → the sector is dropped."""
    from app.engines import assumption_calibration_feedback as fb

    monkeypatch.setattr(
        fb, "_symbol_sector", lambda sym, conn: {"AAPL": "Technology"}.get(sym.upper())
    )
    pairs = [("AAPL", 0.25, 0.15)]  # one sample
    result = fb._aggregate_bias(pairs, conn=None)
    assert result == {}


@pytest.mark.unit
def test_aggregate_bias_clips_extreme_errors(monkeypatch):
    """A single 200pp outlier shouldn't drag the median."""
    from app.engines import assumption_calibration_feedback as fb

    monkeypatch.setattr(fb, "_symbol_sector", lambda sym, conn: "Technology")
    pairs = [
        ("A", 0.10, 0.05),   # err +0.05
        ("B", 0.10, 0.05),   # err +0.05
        ("C", 2.50, -0.10),  # err +2.60 → clipped to +0.50
    ]
    result = fb._aggregate_bias(pairs, conn=None)
    assert "Technology" in result
    bias, n = result["Technology"]
    # Median of [+0.05, +0.05, +0.50] = +0.05 — median is outlier-resistant
    assert bias == 0.05
    assert n == 3


@pytest.mark.unit
def test_aggregate_bias_clips_final_bias(monkeypatch):
    """Even if every observation is huge, the final bias caps at ±_BIAS_CLIP."""
    from app.engines import assumption_calibration_feedback as fb

    monkeypatch.setattr(fb, "_symbol_sector", lambda sym, conn: "Technology")
    # Every symbol has error = +0.80 → median is +0.80 → clipped down to +0.10
    pairs = [("A", 0.90, 0.10), ("B", 0.90, 0.10), ("C", 0.90, 0.10)]
    result = fb._aggregate_bias(pairs, conn=None)
    bias, _ = result["Technology"]
    # _ERROR_CLIP=0.50 → per-error clipped to +0.50 → median is +0.50 →
    # _BIAS_CLIP=0.10 → final bias is +0.10.
    assert bias == 0.10


@pytest.mark.unit
def test_aggregate_bias_skips_unknown_sector(monkeypatch):
    """Symbols with no sector mapping are dropped, not blamed as 'None'."""
    from app.engines import assumption_calibration_feedback as fb

    monkeypatch.setattr(fb, "_symbol_sector", lambda sym, conn: None)
    pairs = [("A", 0.10, 0.05), ("B", 0.10, 0.05), ("C", 0.10, 0.05)]
    result = fb._aggregate_bias(pairs, conn=None)
    assert result == {}


# ---------------------------------------------------------------------------
# Realized-growth derivation
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_realized_growth_from_earnings_actuals(db_engine):
    """Sum of recent 4 EPS / sum of prior 4 EPS - 1 == realized growth."""
    from app.engines.assumption_calibration_feedback import _realized_growth_for

    with db_engine.connect() as conn:
        # 8 quarters, most recent first: 4q sum = 4.0, prior 4q sum = 2.0 → 100% growth
        for i, (period, eps) in enumerate([
            ("2025-12-31", 1.0), ("2025-09-30", 1.0),
            ("2025-06-30", 1.0), ("2025-03-31", 1.0),
            ("2024-12-31", 0.5), ("2024-09-30", 0.5),
            ("2024-06-30", 0.5), ("2024-03-31", 0.5),
        ]):
            conn.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, actual_eps)
                VALUES (:s, :p, :e)
            """), {"s": "AAPL", "p": period, "e": eps})
        conn.commit()

        realized = _realized_growth_for("AAPL", "us", conn)

    assert realized == pytest.approx(1.0)


@pytest.mark.integration
def test_realized_growth_returns_none_with_insufficient_history(db_engine):
    """Fewer than 8 quarters → None (can't derive a YoY growth)."""
    from app.engines.assumption_calibration_feedback import _realized_growth_for

    with db_engine.connect() as conn:
        for i in range(4):  # only 4 quarters
            conn.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, actual_eps)
                VALUES (:s, :p, :e)
            """), {"s": "FOO", "p": f"2025-0{i+1}-01", "e": 1.0})
        conn.commit()

        realized = _realized_growth_for("FOO", "us", conn)
    assert realized is None


@pytest.mark.integration
def test_realized_growth_skips_negative_base(db_engine):
    """Prior-period EPS sum ≤ 0 → return None (growth on a negative base is
    mathematically ambiguous and would pollute the regression)."""
    from app.engines.assumption_calibration_feedback import _realized_growth_for

    with db_engine.connect() as conn:
        # 4 recent positive, 4 prior negative → company turned profitable
        for i, (period, eps) in enumerate([
            ("2025-12-31", 1.0), ("2025-09-30", 1.0),
            ("2025-06-30", 1.0), ("2025-03-31", 1.0),
            ("2024-12-31", -0.5), ("2024-09-30", -0.5),
            ("2024-06-30", -0.5), ("2024-03-31", -0.5),
        ]):
            conn.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, actual_eps)
                VALUES (:s, :p, :e)
            """), {"s": "TRN", "p": period, "e": eps})
        conn.commit()

        realized = _realized_growth_for("TRN", "us", conn)
    assert realized is None


# ---------------------------------------------------------------------------
# End-to-end: run_calibration_feedback against a seeded DB
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_run_calibration_feedback_flag_off_skips():
    """Flag off → {ok, skipped: True} without touching the DB."""
    from app.engines import assumption_calibration_feedback as fb
    with patch.object(fb, "CALIBRATION_FEEDBACK_ENABLED", False):
        result = fb.run_calibration_feedback()
    assert result == {"ok": True, "skipped": True, "reason": "feature_disabled"}


@pytest.mark.integration
def test_run_calibration_feedback_end_to_end(db_engine, monkeypatch):
    """Seed history + earnings_actuals → bias corrections land in the table."""
    from app.engines import assumption_calibration_feedback as fb

    monkeypatch.setattr(fb, "CALIBRATION_FEEDBACK_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumption_calibration_feedback.get_engine",
        lambda: db_engine,
    )
    # Bypass the enrichment lookup — return a canned sector per symbol.
    sector_map = {"AAPL": "Technology", "MSFT": "Technology", "NVDA": "Technology"}
    monkeypatch.setattr(
        fb, "_symbol_sector", lambda sym, conn: sector_map.get(sym.upper())
    )

    # Seed history: snapshot ~400 days ago with predicted growth 0.25
    old_ts = (datetime.now(tz=timezone.utc) - timedelta(days=400)).isoformat()
    with db_engine.connect() as conn:
        for sym in ("AAPL", "MSFT", "NVDA"):
            conn.execute(text("""
                INSERT INTO symbol_assumptions_history
                  (symbol, region, snapshot_ts, growth_base, growth_bull, growth_bear,
                   margin_start, margin_y5, exit_multiple, terminal_growth,
                   wacc_risk_free, wacc_beta, wacc_cost_of_debt,
                   confidence, source_provenance)
                VALUES (:s, 'us', :ts, 0.25, 0.35, 0.075,
                        0.28, 0.30, 20.0, 0.045,
                        NULL, 1.2, 0.058,
                        0.9, '{}')
            """), {"s": sym, "ts": old_ts})

        # 8 quarters of earnings_actuals per symbol: recent 4 = 1.0, prior 4 = 0.9
        # → realized growth = (4.0 / 3.6) - 1 ≈ 0.111
        for sym in ("AAPL", "MSFT", "NVDA"):
            for i, (period, eps) in enumerate([
                ("2025-12-31", 1.0), ("2025-09-30", 1.0),
                ("2025-06-30", 1.0), ("2025-03-31", 1.0),
                ("2024-12-31", 0.9), ("2024-09-30", 0.9),
                ("2024-06-30", 0.9), ("2024-03-31", 0.9),
            ]):
                conn.execute(text("""
                    INSERT INTO earnings_actuals (symbol, period_end, actual_eps)
                    VALUES (:s, :p, :e)
                """), {"s": sym, "p": period, "e": eps})
        conn.commit()

    result = fb.run_calibration_feedback(lookback_quarters=4)
    assert result["ok"] is True
    # One sector (Technology) × one dimension (growth_base) → 1 correction
    assert result["sectors_adjusted"] == 1
    assert result["dimensions_adjusted"] == 1
    assert result.get("errors", 0) == 0

    # Bias row exists and is positive (calibrator was overestimating)
    with db_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT sector, dimension, bias, sample_size
            FROM assumption_bias_corrections
            WHERE sector = 'Technology' AND dimension = 'growth_base'
        """)).fetchone()
    assert row is not None
    sector, dim, bias, n = row
    assert sector == "Technology"
    assert dim == "growth_base"
    # Expected err = 0.25 - 0.111 ≈ 0.139 → clipped to _BIAS_CLIP=0.10
    assert bias == pytest.approx(0.10)
    assert n == 3


@pytest.mark.integration
def test_run_calibration_feedback_no_history_returns_ok_note(db_engine, monkeypatch):
    """Empty tables → ok but sectors_adjusted=0 with an explanatory note."""
    from app.engines import assumption_calibration_feedback as fb

    monkeypatch.setattr(fb, "CALIBRATION_FEEDBACK_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumption_calibration_feedback.get_engine",
        lambda: db_engine,
    )

    result = fb.run_calibration_feedback(lookback_quarters=4)
    assert result["ok"] is True
    assert result["sectors_adjusted"] == 0
    assert "note" in result


# ---------------------------------------------------------------------------
# Calibrator integration — bias correction actually shifts growth_base
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_compute_assumptions_applies_bias_correction_when_given():
    """Pass a positive bias → raw growth gets subtracted → provenance says
    bias_adjusted."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Technology",
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
        "beta_enrich": 1.2,
        "ebitda_margin": 0.28,
        "peer_ev_ebitda": 20.0,
    }
    # Without bias
    v_noop, prov_noop, _ = _compute_assumptions(inputs)
    # With +5pp bias
    v_bias, prov_bias, _ = _compute_assumptions(
        inputs, bias_corrections={("Technology", "growth_base"): 0.05}
    )

    assert prov_noop["growth_base"] == "calibrator"
    assert prov_bias["growth_base"] == "bias_adjusted"
    # Bias-adjusted growth is strictly lower (within floor)
    assert v_bias["growth_base"] < v_noop["growth_base"]
    # Specifically: shifted by 0.05 (before re-clamping)
    assert v_bias["growth_base"] == pytest.approx(
        v_noop["growth_base"] - 0.05, abs=1e-4
    )


@pytest.mark.unit
def test_compute_assumptions_ignores_bias_for_other_sectors():
    """A bias for sector A shouldn't affect sector B."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Consumer Staples",
        "rev_cagr_3y": 0.05,
        "consensus_rev_growth": 0.04,
    }
    v_no, prov_no, _ = _compute_assumptions(inputs)
    v_bias, prov_bias, _ = _compute_assumptions(
        inputs, bias_corrections={("Technology", "growth_base"): 0.05}
    )

    assert prov_no["growth_base"] == "calibrator"
    assert prov_bias["growth_base"] == "calibrator"  # not bias_adjusted
    assert v_no["growth_base"] == v_bias["growth_base"]


@pytest.mark.integration
def test_run_assumption_calibration_uses_bias_when_enabled(db_engine, monkeypatch):
    """Level-1 batch path: with CALIBRATION_FEEDBACK_ENABLED=True and a seeded
    bias row, the calibrator subtracts the bias and records provenance."""
    from app.engines import assumption_calibrator

    monkeypatch.setattr(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True)
    monkeypatch.setattr(assumption_calibrator, "CALIBRATION_FEEDBACK_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )
    # The batch runner calls load_bias_corrections() which has its OWN
    # get_engine reference — patch it too so the test DB is used.
    monkeypatch.setattr(
        "app.engines.assumption_calibration_feedback.get_engine",
        lambda: db_engine,
    )

    # Seed a bias row — +0.05 for Technology growth_base
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO assumption_bias_corrections
              (sector, dimension, bias, sample_size)
            VALUES ('Technology', 'growth_base', 0.05, 10)
        """))
        conn.commit()

    canned = {
        "sector": "Technology",
        "beta_enrich": 1.2,
        "ebitda_margin": 0.28,
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
        "peer_ev_ebitda": 20.0,
        "margin_trend": 0.01,
    }
    monkeypatch.setattr(
        assumption_calibrator, "_gather_inputs",
        lambda sym, region, conn: canned,
    )

    result = assumption_calibrator.run_assumption_calibration(["AAPL"])
    assert result == {"ok": True, "count": 1, "errors": 0}

    with db_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT growth_base, source_provenance
            FROM symbol_assumptions WHERE symbol = 'AAPL'
        """)).fetchone()
    assert row is not None
    growth_base, prov_raw = row
    # Without bias, growth_base ≈ 0.5*0.25 + 0.3*0.20 + 0.2*(0.7*0.25+0.3*0.12)
    # = 0.125 + 0.060 + 0.044 ≈ 0.229. With +5pp bias subtracted ≈ 0.179.
    assert growth_base == pytest.approx(0.179, abs=0.01)
    # Provenance reflects the bias adjustment
    import json
    prov = json.loads(prov_raw) if isinstance(prov_raw, str) else (prov_raw or {})
    assert prov.get("growth_base") == "bias_adjusted"


@pytest.mark.integration
def test_run_assumption_calibration_no_bias_when_flag_off(db_engine, monkeypatch):
    """Flag off → bias table is ignored, growth_base stays on calibrator path."""
    from app.engines import assumption_calibrator

    monkeypatch.setattr(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True)
    monkeypatch.setattr(assumption_calibrator, "CALIBRATION_FEEDBACK_ENABLED", False)
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )

    # Seed a bias row — but flag is off so calibrator should ignore it.
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO assumption_bias_corrections
              (sector, dimension, bias, sample_size)
            VALUES ('Technology', 'growth_base', 0.05, 10)
        """))
        conn.commit()

    canned = {
        "sector": "Technology",
        "beta_enrich": 1.2,
        "ebitda_margin": 0.28,
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
        "peer_ev_ebitda": 20.0,
        "margin_trend": 0.01,
    }
    monkeypatch.setattr(
        assumption_calibrator, "_gather_inputs",
        lambda sym, region, conn: canned,
    )

    result = assumption_calibrator.run_assumption_calibration(["MSFT"])
    assert result == {"ok": True, "count": 1, "errors": 0}

    with db_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT growth_base, source_provenance
            FROM symbol_assumptions WHERE symbol = 'MSFT'
        """)).fetchone()
    assert row is not None
    growth_base, prov_raw = row
    # Raw calibrator path — ~0.229
    assert growth_base == pytest.approx(0.229, abs=0.01)
    import json
    prov = json.loads(prov_raw) if isinstance(prov_raw, str) else (prov_raw or {})
    assert prov.get("growth_base") == "calibrator"


# ---------------------------------------------------------------------------
# load_bias_corrections — safe when table empty / missing
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_load_bias_corrections_empty_returns_empty_dict(db_engine, monkeypatch):
    monkeypatch.setattr(
        "app.engines.assumption_calibration_feedback.get_engine",
        lambda: db_engine,
    )
    from app.engines.assumption_calibration_feedback import load_bias_corrections
    assert load_bias_corrections() == {}


@pytest.mark.integration
def test_load_bias_corrections_round_trip(db_engine, monkeypatch):
    monkeypatch.setattr(
        "app.engines.assumption_calibration_feedback.get_engine",
        lambda: db_engine,
    )
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO assumption_bias_corrections
              (sector, dimension, bias, sample_size)
            VALUES ('Technology', 'growth_base', 0.03, 5),
                   ('Energy', 'growth_base', -0.02, 7)
        """))
        conn.commit()
    from app.engines.assumption_calibration_feedback import load_bias_corrections
    out = load_bias_corrections()
    assert out[("Technology", "growth_base")] == pytest.approx(0.03)
    assert out[("Energy", "growth_base")] == pytest.approx(-0.02)
