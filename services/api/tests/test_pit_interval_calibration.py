# tests/test_pit_interval_calibration.py
"""E0.1 — PIT-safe interval calibration in the PIT replay path.

The live interval_calibration_maps table is MUTATED in place as resolutions
accrue (isotonic refit + coverage-autopilot widen_mult), so a historical replay
reading it via load_map would consume post-anchor calibration = a width leak.
load_map_asof re-fits the map from ONLY resolutions resolved strictly before
the anchor, and run_engine_pit consumes it by default.

Covers:
  (a) empty table → as-of map == live cold-start map (paired identical
      quantiles/probabilities through the calibration stage);
  (b) mature map + resolutions AFTER the anchor → as-of ignores them
      (cold-start) while the live loader uses them (divergence — the leak
      existed and is now closed);
  (c) resolutions BEFORE the anchor → the as-of map is fit from exactly those
      (and only those), with a unit-contract guard (p_beat_sector_pct is a
      0–100 PERCENT in the ledger payload, confidence a 0–1 fraction);
  (d) run_engine_pit leakage_report no longer flags 'interval_calibration_map'
      when the as-of path is active (but still flags cell_skill_weights).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import common
from app.engines.expectations import forecast_resolver
from app.engines.expectations import interval_calibration as C
from app.evals import pit_backtest
from app.migrations.runner import run_migrations

ANCHOR = "2026-06-01"
MV = "expectations_engine:v1"


@pytest.fixture
def eng(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pit_cal.db'}")
    run_migrations(engine=engine)
    return engine


# ---------------------------------------------------------------------------
# Seeding helpers — use the REAL producers (common.insert_ledger_row writes the
# ledger row exactly like expectations_pipeline._persist_ledger; forecast_
# resolver._write_scores writes the resolution score) so the as-of loader is
# integration-tested against real-producer row shapes, not hand-rolled SQL.
# ---------------------------------------------------------------------------

def _seed_resolution(conn, symbol: str, *, resolve_day: str, resolved_day: str,
                     p_beat_pct: float, spot: float, realized_close: float) -> None:
    """One resolved engine price_quantiles forecast: ledger row (payload carries
    p_beat_sector_pct as a 0–100 PERCENT, mirroring _persist_ledger) + its
    coverage_hit resolution score + the realized market price at resolve."""
    resolve_dt = datetime.fromisoformat(resolve_day).replace(tzinfo=timezone.utc)
    run_dt = resolve_dt - timedelta(days=365)
    payload = {
        "quantiles": {"p10": spot * 0.8, "p50": spot, "p90": spot * 1.3},
        "basis": "calibrated_seat_aggregate",
        "p_beat_sector_pct": p_beat_pct,  # PERCENT — the real producer's unit
    }
    assert common.insert_ledger_row(
        conn, symbol=symbol, region="us", run_ts=run_dt,
        model_version=MV, object_type="price_quantiles", payload=payload,
        horizon_days=365, resolve_at=resolve_dt, spot_at_publish=spot)
    ledger_id = conn.execute(text(
        "SELECT id FROM forecast_ledger WHERE symbol = :s AND model_version = :mv"
    ), {"s": symbol.upper(), "mv": MV}).fetchone()[0]
    resolved_dt = datetime.fromisoformat(resolved_day).replace(tzinfo=timezone.utc)
    written = forecast_resolver._write_scores(
        conn, ledger_id, [{"metric": "coverage_hit", "value": 1.0}], resolved_dt)
    assert written == 1
    # realized price the day before resolve (on-or-before read, within
    # staleness). tz-AWARE isoformat — prod ts is TIMESTAMPTZ (aware); a bare
    # date string would round-trip naive from SQLite and break the staleness
    # subtraction inside px_on_or_before.
    px_day = (resolve_dt - timedelta(days=1)).isoformat()
    conn.execute(text(
        "INSERT INTO market_price_daily (symbol, region, ts, close) "
        "VALUES (:s, 'us', :ts, :c)"
    ), {"s": symbol.upper(), "ts": px_day, "c": realized_close})


def _seed_pre_anchor(conn, n: int = 24) -> list[dict]:
    """n resolutions resolved BEFORE the anchor. Confidence cycles 20/40/60/80
    PERCENT; outcome up iff p_beat >= 60 (a learnable, monotone pattern).
    Returns the expected (fraction-unit) fit rows."""
    expected = []
    pcts = [20.0, 40.0, 60.0, 80.0]
    for i in range(n):
        pct = pcts[i % 4]
        up = pct >= 60.0
        _seed_resolution(
            conn, f"PRE{i:02d}", resolve_day="2026-01-10",
            resolved_day="2026-01-11", p_beat_pct=pct, spot=100.0,
            realized_close=120.0 if up else 80.0)
        expected.append({"confidence": pct / 100.0, "outcome_success": up})
    return expected


def _seed_post_anchor(conn, n: int = 25) -> None:
    """n fully well-formed resolutions resolved AFTER the anchor (with an
    INVERTED outcome pattern) — usable in every way except the timestamp."""
    pcts = [20.0, 35.0, 50.0, 65.0, 80.0]
    for i in range(n):
        pct = pcts[i % 5]
        up = pct < 50.0  # inverted vs the pre-anchor pattern
        _seed_resolution(
            conn, f"POST{i:02d}", resolve_day="2026-06-20",
            resolved_day="2026-06-21", p_beat_pct=pct, spot=100.0,
            realized_close=120.0 if up else 80.0)


def _seed_mature_map(conn) -> None:
    """Mature the LIVE interval_calibration_maps row through the real seeder
    (the maturation writer the coverage autopilot then tunes)."""
    rows = []
    for i in range(40):
        conf = 0.5 + (i % 5) * 0.1
        rows.append({"confidence": conf, "outcome_success": 1 if conf > 0.6 else 0})
    res = C.seed_from_eval_calibration(rows, sector="ALL", horizon_days=365,
                                       conn=conn)
    assert res["written"] is True and res["is_cold_start"] is False


# ---------------------------------------------------------------------------
# (a) empty table → as-of == live cold-start, byte-identical calibration
# ---------------------------------------------------------------------------

def test_empty_table_asof_equals_live_cold_start(eng):
    with eng.connect() as conn:
        live = C.load_map("Technology", 365, conn=conn)
        asof = C.load_map_asof("Technology", 365, conn=conn, as_of=ANCHOR)
    assert live["is_cold_start"] is True
    assert asof == live  # identical object shape AND values

    # paired identical quantiles + probabilities through the calibration stage
    q = {"p10": 80.0, "p25": 90.0, "p50": 100.0, "p75": 115.0, "p90": 130.0}
    assert C.widen_quantiles(q, cal_map=asof) == C.widen_quantiles(q, cal_map=live)
    assert (C.calibrate_probability(0.72, baseline_p=0.5, cal_map=asof)
            == C.calibrate_probability(0.72, baseline_p=0.5, cal_map=live))


# ---------------------------------------------------------------------------
# (b) post-anchor resolutions + mature map → as-of ignores, live uses
# ---------------------------------------------------------------------------

def test_asof_ignores_post_anchor_resolutions_live_would_use_them(eng):
    with eng.begin() as conn:
        _seed_mature_map(conn)
        _seed_post_anchor(conn, n=25)

    with eng.connect() as conn:
        live = C.load_map("Technology", 365, conn=conn)
        asof = C.load_map_asof("Technology", 365, conn=conn, as_of=ANCHOR)
        # PROOF the post-anchor rows were usable (excluded ONLY by timestamp):
        # anchoring after them re-fits a mature map from exactly those 25.
        later = C.load_map_asof("Technology", 365, conn=conn, as_of="2027-01-01")

    # live loader consumes the mutated table → mature (the leak)
    assert live["is_cold_start"] is False
    assert live["widen_mult"] == pytest.approx(1.1)
    assert live["isotonic"]

    # as-of loader → cold-start (the leak is closed)
    assert asof["is_cold_start"] is True
    assert asof["widen_mult"] == pytest.approx(1.4)
    assert asof["logit_shrink"] == pytest.approx(0.65)
    assert asof["isotonic"] == []
    assert asof["n_resolved"] == 0

    assert later["is_cold_start"] is False
    assert later["n_resolved"] == 25

    # DIVERGENCE through the calibration stage — the leak was real:
    q = {"p10": 80.0, "p50": 100.0, "p90": 130.0}
    w_live = C.widen_quantiles(q, cal_map=live)
    w_asof = C.widen_quantiles(q, cal_map=asof)
    assert w_asof["p10"] < w_live["p10"]  # cold 1.4× widens more than mature 1.1×
    assert w_asof["p90"] > w_live["p90"]
    c_live = C.calibrate_probability(0.72, baseline_p=0.5, cal_map=live)
    c_asof = C.calibrate_probability(0.72, baseline_p=0.5, cal_map=asof)
    assert c_live["method"] == "isotonic"
    assert c_asof["method"] == "logit_shrink"
    assert c_live["calibrated"] != c_asof["calibrated"]


# ---------------------------------------------------------------------------
# (c) pre-anchor resolutions → the as-of map is fit from exactly those
# ---------------------------------------------------------------------------

def test_asof_uses_exactly_pre_anchor_resolutions(eng):
    with eng.begin() as conn:
        expected_rows = _seed_pre_anchor(conn, n=24)
        _seed_post_anchor(conn, n=10)  # decoys with an INVERTED pattern

    with eng.connect() as conn:
        asof = C.load_map_asof("Technology", 365, conn=conn, as_of=ANCHOR)

    # mature, and backed by exactly the 24 pre-anchor resolutions
    assert asof["is_cold_start"] is False
    assert asof["n_resolved"] == 24
    assert asof["widen_mult"] == pytest.approx(1.1)
    assert asof["logit_shrink"] == pytest.approx(1.0)
    assert asof["isotonic"]

    # the fit equals a fit of EXACTLY the expected pre-anchor pairs through the
    # same machinery — the decoys changed nothing
    expected = C._map_from_fit(C._fit_isotonic_map(expected_rows))
    assert asof == expected

    # UNIT-CONTRACT guard (percent vs fraction): confidences must have entered
    # the fitter as 0–1 fractions. If the 0–100 payload percent leaked through,
    # _clamp_conf would collapse every pair to 0.99 → a single populated bin →
    # the map would be FLAT. The seeded pattern (low conf → miss, high conf →
    # hit) must survive as a strictly monotone map.
    lo = C._apply_isotonic(0.2, asof["isotonic"])
    hi = C._apply_isotonic(0.8, asof["isotonic"])
    assert lo is not None and hi is not None
    assert hi > lo


def test_asof_below_fit_minimum_stays_cold_behavior(eng):
    """A handful of pre-anchor resolutions (< the fitter's 20 minimum) must
    yield cold-start calibration BEHAVIOR (widen/shrink/bins), like the seeder."""
    with eng.begin() as conn:
        _seed_pre_anchor(conn, n=8)
    with eng.connect() as conn:
        asof = C.load_map_asof("Technology", 365, conn=conn, as_of=ANCHOR)
    assert asof["is_cold_start"] is True
    assert asof["widen_mult"] == pytest.approx(1.4)
    assert asof["logit_shrink"] == pytest.approx(0.65)
    assert asof["isotonic"] == []


# ---------------------------------------------------------------------------
# (d) run_engine_pit wiring + leakage accounting
# ---------------------------------------------------------------------------

def _patch_engine_stages(monkeypatch, *, used_skill_weights: bool = True):
    """Canned invertible prior/seats/aggregate so run_engine_pit exercises the
    REAL calibration stage + leakage accounting against the seeded DB."""
    from app.engines.expectations import (forecast_aggregator, forecast_seats,
                                          prior_assembler)

    def fake_build(*args, **kwargs):
        return {"invertible": True, "spot": 100.0, "sector": "Technology",
                "prior": {"invertible": True, "spot": 100.0,
                          "sector": "Technology",
                          "leakage_report": {"anchored": ["price_history"],
                                             "leaked": []}}}

    def fake_seats(*args, **kwargs):
        return {"seats": []}

    def fake_agg(*args, **kwargs):
        return {"ok": True, "invertible": True,
                "fair_value": {"quantiles": {"p10": 80.0, "p50": 100.0,
                                             "p90": 130.0}},
                "p_exceed": {}, "n_seats_used": 0,
                "used_skill_weights": used_skill_weights}

    monkeypatch.setattr(prior_assembler, "build_distribution", fake_build)
    monkeypatch.setattr(forecast_seats, "run_seats_for_symbol", fake_seats)
    monkeypatch.setattr(forecast_aggregator, "aggregate", fake_agg)


def test_run_engine_pit_asof_clears_calibration_leak_flag(eng, monkeypatch):
    """Mature live map: the OLD path flags interval_calibration_map as leaked;
    the as-of path (default ON) no longer does — while cell_skill_weights stays
    flagged in BOTH modes — and the published quantiles diverge (the closed
    width leak was real)."""
    _patch_engine_stages(monkeypatch, used_skill_weights=True)
    with eng.begin() as conn:
        _seed_mature_map(conn)

    with eng.connect() as conn:
        res_asof = pit_backtest.run_engine_pit("TEST", ANCHOR, conn=conn,
                                               persist=False)
        res_live = pit_backtest.run_engine_pit("TEST", ANCHOR, conn=conn,
                                               persist=False,
                                               asof_calibration=False)

    assert res_asof["ok"] and res_asof["invertible"]
    assert res_live["ok"] and res_live["invertible"]
    assert res_asof["asof_calibration"] is True
    assert res_live["asof_calibration"] is False

    leaked_asof = res_asof["leakage_report"]["leaked"]
    leaked_live = res_live["leakage_report"]["leaked"]
    # E0.1: the calibration-map leak no longer fires on the as-of path...
    assert "interval_calibration_map" not in leaked_asof
    # ...but DID fire on the old path (the leak existed)
    assert "interval_calibration_map" in leaked_live
    # cell_skill_weights remains unanchored → still flagged in both modes
    assert "cell_skill_weights" in leaked_asof
    assert "cell_skill_weights" in leaked_live
    assert res_live["leakage_score"] > res_asof["leakage_score"]

    # width divergence: as-of ran cold (1.4×), live ran mature (1.1×)
    assert res_asof["fair_value"]["p10"] < res_live["fair_value"]["p10"]
    assert res_asof["fair_value"]["p90"] > res_live["fair_value"]["p90"]
    assert res_asof["fair_value"]["p50"] == res_live["fair_value"]["p50"]


def test_run_engine_pit_mature_asof_map_counts_as_anchored(eng, monkeypatch):
    """With ≥20 PRE-anchor resolutions the as-of map is MATURE but PIT-clean —
    it must be recorded as anchored, not leaked."""
    _patch_engine_stages(monkeypatch, used_skill_weights=False)
    with eng.begin() as conn:
        _seed_mature_map(conn)      # live table mature (would leak on old path)
        _seed_pre_anchor(conn, n=24)

    with eng.connect() as conn:
        res = pit_backtest.run_engine_pit("TEST", ANCHOR, conn=conn,
                                          persist=False)

    assert res["ok"] and res["invertible"]
    leak = res["leakage_report"]
    assert "interval_calibration_map" in leak["anchored"]
    assert "interval_calibration_map" not in leak["leaked"]
    assert "cell_skill_weights" not in leak["leaked"]


def test_run_engine_pit_env_kill_switch(eng, monkeypatch):
    """XE_PIT_ASOF_CALIBRATION=0 restores the old (leaky, detection-only)
    behavior when the parameter is not passed."""
    _patch_engine_stages(monkeypatch, used_skill_weights=False)
    with eng.begin() as conn:
        _seed_mature_map(conn)
    monkeypatch.setenv("XE_PIT_ASOF_CALIBRATION", "0")
    with eng.connect() as conn:
        res = pit_backtest.run_engine_pit("TEST", ANCHOR, conn=conn,
                                          persist=False)
    assert res["asof_calibration"] is False
    assert "interval_calibration_map" in res["leakage_report"]["leaked"]
