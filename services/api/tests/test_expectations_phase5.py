# tests/test_expectations_phase5.py
"""Expectations Engine Phase 5 (PR-5.1/5.2/5.3) — integrity guards.

Covers the deterministic + DB-backed logic of the three PRs (the LLM directional
leg of the perturbation harness + the full anchored engine replay are validated
on real prod PG, not here — SQLite hides Postgres bugs):

  PR-5.1 perturbation: the perturbations are STRICTLY price-blind (pass the blind
    linter) and directionally shaped (bear ≠ bull); the notch scorer + fabricated
    seat helper behave.
  PR-5.2 PIT: assemble_prior(anchor_pit=True) no longer fails closed; the safety
    fail-close still fires WITHOUT the opt-in; leakage scoring + cutoff logic;
    the pit_engine_runs persistence round-trips.
  PR-5.3 monitors: anchor alarm fires on a systematic bias; entropy floor fires
    on collapsed widths; coverage autopilot computes coverage + adjusts widen_mult
    (write gated); snapshots persist.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import expectations_monitors as mon
from app.engines.expectations import prior_assembler
from app.evals import pit_backtest as pit


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'p5.db'}")
    run_migrations(engine=eng)
    return eng


_MV = "expectations_engine:v1"
_NOW = datetime.now(timezone.utc).isoformat()


def _ins_dist(conn, sym, spot, p10, p50, p90, *, sector="Technology",
              payload=None, prior=None, run_ts=None):
    # Mirrors the pipeline writer: p_beat_sector_pct etc. → payload_json;
    # p_exceed / posteriors → prior_json.
    conn.execute(text("""
        INSERT INTO forecast_distributions
          (symbol, region, run_ts, model_version, spot, sector, invertible,
           fv_p10, fv_p50, fv_p90, payload_json, prior_json)
        VALUES (:s, 'us', :rts, :mv, :spot, :sec, :inv, :p10, :p50, :p90, :pj, :prj)
    """), {"s": sym, "rts": run_ts or _NOW, "mv": _MV, "spot": spot,
           "sec": sector, "inv": True, "p10": p10, "p50": p50, "p90": p90,
           "pj": json.dumps(payload or {}), "prj": json.dumps(prior or {})})


# ═══════════════════ PR-5.3 — anchor alarm ═══════════════════════════════════

def test_anchor_alarm_fires_on_systematic_bias(db_engine):
    with db_engine.connect() as conn:
        # 8 names ALL priced 30% below spot → a systematic under-pricing bias
        for i in range(8):
            _ins_dist(conn, f"SYM{i}", 100.0, 55.0, 70.0, 90.0)
        conn.commit()
        rep = mon.run_anchor_alarm(conn, lookback_days=30)
    assert rep["ok"] and rep["n"] == 8
    assert rep["mean_signed_gap"] < -0.20
    assert rep["alert"] is True
    assert any("systematic_bias" in r for r in rep["alert_reasons"])


def test_anchor_alarm_quiet_when_centered(db_engine):
    with db_engine.connect() as conn:
        # small mixed gaps → mean ≈ 0, small abs → no alert
        gaps = [1.03, 0.98, 1.05, 0.96, 1.02, 0.99, 1.04, 0.97]
        for i, g in enumerate(gaps):
            _ins_dist(conn, f"OK{i}", 100.0, 100 * g * 0.9, 100 * g, 100 * g * 1.1)
        conn.commit()
        rep = mon.run_anchor_alarm(conn, lookback_days=30)
    assert rep["ok"] and rep["n"] == 8
    assert rep["alert"] is False


def test_anchor_alarm_insufficient(db_engine):
    with db_engine.connect() as conn:
        rep = mon.run_anchor_alarm(conn, lookback_days=30)
    assert rep["ok"] and rep["alert"] is False
    assert rep["reason"] == "insufficient_published"


# ═══════════════════ PR-5.3 — entropy floor ═════════════════════════════════

def test_entropy_floor_fires_on_collapsed_widths(db_engine):
    with db_engine.connect() as conn:
        # 8 names, 6 with a collapsed p90/p10 ≈ 1.03 (< 1.10 floor) → alert
        for i in range(6):
            _ins_dist(conn, f"COL{i}", 100.0, 99.0, 100.0, 102.0,
                      payload={"p_beat_sector_pct": 50 + i})
        for i in range(2):
            _ins_dist(conn, f"WIDE{i}", 100.0, 60.0, 100.0, 180.0,
                      payload={"p_beat_sector_pct": 55 + i})
        conn.commit()
        rep = mon.run_entropy_floor(conn, lookback_days=30)
    assert rep["ok"] and rep["n"] == 8
    assert rep["frac_collapsed_width"] >= 0.75
    assert rep["alert"] is True
    assert any("collapsed_fv_band" in r for r in rep["alert_reasons"])


def test_entropy_floor_quiet_on_healthy_dists(db_engine):
    with db_engine.connect() as conn:
        for i in range(8):
            _ins_dist(conn, f"H{i}", 100.0, 70.0, 100.0, 150.0,
                      payload={"p_beat_sector_pct": 40 + 3 * i},
                      prior={"p_exceed": {"growth_y1": 0.55, "margin": 0.48}})
        conn.commit()
        rep = mon.run_entropy_floor(conn, lookback_days=30)
    assert rep["ok"] and rep["alert"] is False


def test_entropy_floor_fires_on_pinned_pexceed(db_engine):
    # p_exceed written to prior_json (where the pipeline actually writes it) and
    # pinned to 0/1 → the over-confident cold-start guard must fire (regression
    # for review finding #1: the check previously read the wrong JSON column).
    with db_engine.connect() as conn:
        for i in range(8):
            _ins_dist(conn, f"PIN{i}", 100.0, 70.0, 100.0, 150.0,
                      payload={"p_beat_sector_pct": 40 + 3 * i},
                      prior={"p_exceed": {"growth_y1": 0.99, "growth_2_5": 0.01,
                                          "margin": 0.98}})
        conn.commit()
        rep = mon.run_entropy_floor(conn, lookback_days=30)
    assert rep["frac_pinned_pexceed"] >= 0.75
    assert rep["alert"] is True
    assert any("pinned_pexceed" in r for r in rep["alert_reasons"])


def test_entropy_floor_fires_on_pbeat_collapse(db_engine):
    with db_engine.connect() as conn:
        # healthy widths but every name has the SAME p_beat → undifferentiated
        for i in range(10):
            _ins_dist(conn, f"PB{i}", 100.0, 70.0, 100.0, 150.0,
                      payload={"p_beat_sector_pct": 50.0})
        conn.commit()
        rep = mon.run_entropy_floor(conn, lookback_days=30)
    assert rep["alert"] is True
    assert any("pbeat_collapsed" in r for r in rep["alert_reasons"])


# ═══════════════════ PR-5.3 — coverage autopilot ════════════════════════════

def _ins_coverage(conn, n, coverage_frac):
    """Insert n forecast_ledger price_quantiles rows + coverage_hit scores whose
    mean is ~coverage_frac."""
    n_hit = int(round(n * coverage_frac))
    for i in range(n):
        res = conn.execute(text("""
            INSERT INTO forecast_ledger
              (symbol, region, run_ts, model_version, object_type, payload_json,
               horizon_days, resolve_at)
            VALUES (:s, 'us', :rts, :mv, 'price_quantiles', '{}', 365, :ra)
        """), {"s": f"C{i}", "rts": _NOW, "mv": _MV, "ra": _NOW})
        lid = res.lastrowid
        conn.execute(text("""
            INSERT INTO forecast_scores (ledger_id, metric, value)
            VALUES (:lid, 'coverage_hit', :v)
        """), {"lid": lid, "v": 1.0 if i < n_hit else 0.0})


def test_coverage_autopilot_insufficient(db_engine):
    with db_engine.connect() as conn:
        rep = mon.run_coverage_autopilot(conn, write=False)
    assert rep["ok"] and rep["reason"] == "insufficient_resolved"
    assert rep["wrote"] is False


def test_coverage_autopilot_recommends_widen_but_no_write(db_engine):
    with db_engine.connect() as conn:
        _ins_coverage(conn, 40, 0.50)  # 50% coverage < 75% target
        conn.commit()
        rep = mon.run_coverage_autopilot(conn, write=False)
    assert rep["n_resolved"] == 40
    assert abs(rep["realized_coverage"] - 0.50) < 0.03
    assert rep["action"] == "widen"
    assert rep["recommended_widen_mult"] > rep["current_widen_mult"]
    assert rep["alert"] is True and rep["wrote"] is False


def test_coverage_autopilot_writes_when_enabled(db_engine):
    with db_engine.connect() as conn:
        _ins_coverage(conn, 40, 0.50)
        conn.commit()
        rep = mon.run_coverage_autopilot(conn, write=True)
        assert rep["wrote"] is True
        row = conn.execute(text(
            "SELECT widen_mult FROM interval_calibration_maps "
            "WHERE object_type='price_quantiles' AND sector='ALL' AND horizon_days=365"
        )).fetchone()
    assert row is not None and float(row[0]) > 1.4  # widened from cold-start


def test_coverage_autopilot_narrows_when_too_wide(db_engine):
    with db_engine.connect() as conn:
        _ins_coverage(conn, 40, 0.98)  # 98% coverage > 85% target → narrow
        conn.commit()
        rep = mon.run_coverage_autopilot(conn, write=False)
    assert rep["action"] == "narrow"
    assert rep["recommended_widen_mult"] < rep["current_widen_mult"]
    assert rep["recommended_widen_mult"] >= 1.0  # never below 1.0


def test_run_all_monitors_no_persist(db_engine, monkeypatch):
    monkeypatch.setattr(mon, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for i in range(6):
            _ins_dist(conn, f"A{i}", 100.0, 70.0, 100.0, 150.0,
                      payload={"p_beat_sector_pct": 40 + 3 * i})
        conn.commit()
    res = mon.run_all_monitors(persist=False)
    assert res["ok"] is True
    # `seat_calibration` joined the default set in 405aba66 (Phase 2 — frontier
    # shadow seat + per-seat calibration). It is not env-gated, so the code is
    # intentional and this assertion was simply left behind. Asserting the exact
    # set (rather than a subset) is deliberate: a monitor silently dropping out of
    # the default run is exactly the regression worth catching here.
    assert set(res["monitors"].keys()) == {"anchor_alarm", "entropy_floor",
                                           "coverage_autopilot", "seat_calibration"}
    assert res["snapshots_written"] == 0


def test_persist_monitor_run(db_engine):
    with db_engine.connect() as conn:
        ok = mon._persist_monitor_run(conn, {"monitor": "anchor_alarm", "n": 5,
                                             "alert": True, "region": "us"})
        conn.commit()
        cnt = conn.execute(text("SELECT COUNT(*) FROM expectations_monitor_runs")).scalar()
    assert ok is True and cnt == 1


# ═══════════════════ PR-5.2 — PIT engine ════════════════════════════════════

def test_assemble_prior_anchor_pit_does_not_failclose(db_engine, monkeypatch):
    monkeypatch.setattr(prior_assembler, "get_engine", lambda: db_engine)
    # opt-in PIT path: must NOT return the safety fail-close reason (it proceeds
    # to the real reads, which return insufficient_history on the empty fixture).
    r = prior_assembler.assemble_prior("ZZZZ", "us", anchor_date="2026-04-01",
                                       anchor_pit=True)
    assert r.get("reason") != "anchor_pit_not_wired"


def test_assemble_prior_anchor_without_optin_still_failcloses(db_engine, monkeypatch):
    monkeypatch.setattr(prior_assembler, "get_engine", lambda: db_engine)
    # safety preserved: an anchor WITHOUT the opt-in still fails closed.
    r = prior_assembler.assemble_prior("ZZZZ", "us", anchor_date="2026-04-01")
    assert r.get("reason") == "anchor_pit_not_wired"
    assert r.get("invertible") is False


def test_assemble_prior_live_path_unchanged(db_engine, monkeypatch):
    monkeypatch.setattr(prior_assembler, "get_engine", lambda: db_engine)
    r = prior_assembler.assemble_prior("ZZZZ", "us")  # no anchor
    # live path never sees the PIT machinery
    assert "anchor_pit" not in r
    assert r.get("reason") != "anchor_pit_not_wired"


def test_pit_leakage_score_deterministic():
    leak = {"anchored": ["a", "b", "c", "d"],
            "leaked": ["x", "y", "z", "w", "v"]}
    s = pit._pit_leakage_score(leak, [], run_llm=False, llm_cutoff_ok=True)
    assert abs(s - 5 / 9) < 1e-3  # scorer rounds to 3 decimals


def test_pit_leakage_score_llm_floor():
    leak = {"anchored": ["a"] * 9, "leaked": ["x"]}  # base = 0.1
    s = pit._pit_leakage_score(leak, [], run_llm=True, llm_cutoff_ok=False)
    assert s >= 0.75  # LLM contamination dominates when cutoff not respected


def test_pit_leakage_score_counts_current_only_seats():
    leak = {"anchored": ["a", "b"], "leaked": []}
    seats = [{"seat_id": "seat_scenario_prior", "abstained": False},
             {"seat_id": "options_implied", "abstained": True}]  # abstained → not counted
    s = pit._pit_leakage_score(leak, seats, run_llm=False, llm_cutoff_ok=True)
    # one current-only seat leaked → 1 / (2 anchored + 1 leaked)
    assert abs(s - 1 / 3) < 1e-3  # scorer rounds to 3 decimals


def test_pit_llm_cutoff(monkeypatch):
    monkeypatch.delenv("XE_PIT_LLM_CUTOFF", raising=False)
    assert pit._pit_llm_cutoff_ok("2026-04-01") is False  # unknown → contaminated
    monkeypatch.setenv("XE_PIT_LLM_CUTOFF", "2025-01-01")
    # CLEAN when the model's cutoff predates the anchor (blind to the forward window):
    assert pit._pit_llm_cutoff_ok("2026-04-01") is True   # cutoff 2025-01 < anchor 2026-04 → clean
    # CONTAMINATED when the anchor is before the cutoff (model knows post-anchor facts):
    assert pit._pit_llm_cutoff_ok("2024-06-01") is False  # cutoff 2025-01 > anchor 2024-06 → leaked
    # boundary: anchor exactly AT the cutoff is clean (nothing strictly after is known):
    assert pit._pit_llm_cutoff_ok("2025-01-01") is True    # cutoff == anchor → clean


def test_pit_persist_roundtrip(db_engine):
    result = {
        "anchor_date": "2026-04-01", "symbol": "NVDA", "region": "us",
        "seed": 12345, "run_llm": False, "invertible": True, "abstained": False,
        "reason": None, "spot_at_anchor": 100.0,
        "fair_value": {"p10": 70.0, "p50": 105.0, "p90": 160.0},
        "upside_pct": 0.05, "p_beat_sector_pct": 58.0, "leakage_score": 0.55,
        "llm_cutoff_ok": True, "leakage_report": {"anchored": ["spot"], "leaked": ["wacc"]},
        "realized_90d_return": None, "realized_180d_return": None,
        "realized_365d_return": None,
    }
    with db_engine.connect() as conn:
        pit._maybe_persist_pit(conn, result, persist=True)
        row = conn.execute(text(
            "SELECT symbol, fv_p50, leakage_score, invertible, run_llm "
            "FROM pit_engine_runs WHERE symbol='NVDA' AND anchor_date='2026-04-01'"
        )).fetchone()
    assert row is not None
    assert row[0] == "NVDA" and abs(float(row[1]) - 105.0) < 1e-6
    assert abs(float(row[2]) - 0.55) < 1e-6
    assert bool(row[3]) is True and bool(row[4]) is False


def test_pit_persist_gated_off_by_default(db_engine, monkeypatch):
    monkeypatch.delenv("XE_PIT_ENGINE_ENABLED", raising=False)
    result = {"anchor_date": "2026-04-01", "symbol": "KO", "region": "us",
              "seed": 1, "run_llm": False, "invertible": False, "abstained": True,
              "reason": "x", "spot_at_anchor": None, "fair_value": None,
              "upside_pct": None, "p_beat_sector_pct": None, "leakage_score": 1.0,
              "llm_cutoff_ok": True, "leakage_report": {}}
    with db_engine.connect() as conn:
        pit._maybe_persist_pit(conn, result, persist=None)  # gated by flag (off)
        cnt = conn.execute(text("SELECT COUNT(*) FROM pit_engine_runs")).scalar()
    assert cnt == 0


# ═══════════════════ PR-5.1 — perturbation harness (price-blind) ═════════════

def _import_perturb():
    import importlib
    return importlib.import_module("scripts.perturbation_eval")


def test_perturbations_are_price_blind():
    pe = _import_perturb()
    from app.engines.quant_briefing import _blind_pack_lint
    pack = {"symbol": "TEST", "evidence": {
        "sector": "Technology", "name": "Test Co",
        "consensus_growth": {"fwd_eps_growth": 0.12, "ntm_rev_growth": 0.10,
                             "revision_momentum_90d": 0.02, "beat_rate_8q": 0.6},
        "growth_margin_history": {"revenue_cagr": 0.14, "rev_cagr_5y": 0.13,
                                  "ebitda_margin_trend": 0.02},
        "guidance_track_record": {"guidance_credibility_band": "MODERATE"},
        "snippets": [],
    }}
    for direction in ("bear", "bull"):
        pp = pe._perturb_pack(pack, direction)
        lint = _blind_pack_lint(pp["evidence"])
        assert lint["ok"], f"{direction} perturbation leaked a price: {lint['findings']}"


def test_perturb_claims_flip_and_augment():
    pe = _import_perturb()
    claims = [{"claim_id": "abc", "tier": "B", "notch_cap": 2, "polarity": "positive",
               "claim_text": "Demand strong", "driver": "growth"}]
    bear = pe._perturb_claims(claims, "bear")
    ids = {c["claim_id"] for c in bear}
    assert "abc" in ids  # original id preserved (citation stays valid)
    assert "perturb_growth_bear" in ids and "perturb_margin_bear" in ids
    orig = next(c for c in bear if c["claim_id"] == "abc")
    assert orig["polarity"] == "negative"  # flipped


def test_notch_score_and_fab_seat():
    pe = _import_perturb()
    up = pe._fab_llm_seat("u", +3)
    down = pe._fab_llm_seat("d", -3)
    assert pe._notch_score([up]) > 0 > pe._notch_score([down])
    assert pe._notch_score([up]) == 3 * len(pe._SCORED_DRIVERS)


# ═══════════════════ PR-5.2 — layer-aware PFE regression assertion ═══════════

def test_declining_pharma_assertion_is_claim_gated():
    from app.evals.engine_pit_regression import _assert_fixture
    fix = {"kind": "declining_pharma"}
    # base-rate spine reads PFE cheap (+48.8%), LLM correction INERT (no claims):
    # bounded publish → PASS (the gap is the expected variant signal).
    inert = {"ok": True, "invertible": True, "abstained": False,
             "upside_pct": 0.488, "spot_at_anchor": 28.32, "n_llm_notches": 0,
             "fair_value": {"p10": 25.0, "p50": 42.15, "p90": 70.0}}
    assert _assert_fixture(fix, inert, None)["pass"] is True
    # LLM layer ENGAGED but still euphoric → FAIL (gate auto-tightens with coverage)
    engaged = {**inert, "n_llm_notches": 5}
    assert _assert_fixture(fix, engaged, None)["pass"] is False
    # unbounded blow-up → FAIL regardless of the correction layer
    blow = {**inert, "fair_value": {"p10": 2.0, "p50": 42.15, "p90": 400.0}}
    assert _assert_fixture(fix, blow, None)["pass"] is False
    # abstain is acceptable
    assert _assert_fixture(fix, {"ok": True, "abstained": True,
                                 "reason": "x", "fair_value": None}, None)["pass"] is True
