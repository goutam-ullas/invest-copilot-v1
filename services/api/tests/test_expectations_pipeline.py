# tests/test_expectations_pipeline.py
"""PR-3.5 — the pipeline orchestrator + the COMPATIBILITY ADAPTER
(expectations_pipeline).

Asserts:
  - run_symbol wires prior → seats → aggregate → calibrate → abstention →
    compat on a MOCKED pipeline (no real LLM / no real extraction);
  - the compat adapter emits a VALID analyst_research + analyst_rankings row
    under model_version='expectations_engine:v1' with the correct
    view/conviction/target_range/upside_pct mapping;
  - an abstention publishes NEUTRAL + a low conviction + the reasons;
  - the ledger + forecast_distributions rows are written for a non-abstain;
  - the batch runner is flag-gated (XE_ENGINE_ENABLED).
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import expectations_pipeline as P


# ── build the two legacy compat tables (not created by migrations) ──────────
# Match the prod column shape the readers use (see analyst_modules/persistence).

_ANALYST_RESEARCH_DDL = """
CREATE TABLE IF NOT EXISTS analyst_research (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_ts TEXT, screener_run_ts TEXT, symbol TEXT NOT NULL, region TEXT,
  user_id TEXT, sources_used TEXT, thesis TEXT, risks TEXT, view TEXT,
  conviction INTEGER, notes TEXT, thesis_json TEXT, evidence_ids TEXT,
  confidence REAL, confidence_reason TEXT, model_version TEXT, insight TEXT,
  checklist_json TEXT, price_snapshot TEXT, target_range TEXT, upside_pct REAL,
  why_now TEXT, industry TEXT, valuation_rank INTEGER,
  UNIQUE(run_ts, symbol)
)
"""

_ANALYST_RANKINGS_DDL = """
CREATE TABLE IF NOT EXISTS analyst_rankings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_ts TEXT, screener_run_ts TEXT, symbol TEXT NOT NULL, region TEXT,
  user_id TEXT, rank INTEGER, analyst_view TEXT, conviction INTEGER,
  analyst_score REAL, explanation_short TEXT, evidence_ids TEXT,
  sources_used TEXT, config_snapshot TEXT, checklist_json TEXT,
  price_snapshot TEXT, target_range TEXT, upside_pct REAL, why_now TEXT,
  probability_bull REAL, primary_risk TEXT, key_disagreements TEXT,
  UNIQUE(run_ts, symbol)
)
"""


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'pipe.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text(_ANALYST_RESEARCH_DDL))
        c.execute(text(_ANALYST_RANKINGS_DDL))
    return eng


def _prior():
    return {
        "ok": True, "invertible": True, "symbol": "NVDA", "sector": "Technology",
        "cohort_key": "Technology|d9|q5", "spot": 100.0, "wacc": 0.09,
        "ctx": {"rev0": 1000, "margin_start": 0.30, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": 0.0, "shares": 100, "wacc": 0.09,
                "g_term": 0.025, "midyear": True, "spot": 100.0},
        "params": {
            "growth_y1": {"mean": 0.20, "sd": 0.05},
            "growth_2_5": {"mean": 0.15, "sd": 0.06, "r_direct": 0.05},
            "margin": {"mstar_mean": 0.35, "mstar_sd": 0.04,
                       "op_leverage_beta": 0.2, "ramp_years": 5.0},
            "terminal": {"g_mean": 0.03, "g_sd": 0.004, "cap": 0.042,
                         "exit_multiple": 18.0, "exit_multiple_sd": 0.18,
                         "is_high_growth": True},
            "wacc": {"base": 0.09, "erp": 0.055, "beta": 1.3, "rf": 0.042,
                     "size_premium": 0.0},
        },
        "glide": {"target": 0.03},
        "rerating": {"current_multiple": 12.0, "own_through_cycle_multiple": 14.0,
                     "n_years": 6},
        "carry": {"shareholder_yield": 0.01},
        "_detail": {"growth_2_5": {"cohort_level": "sector_size", "n": 120},
                    "margin": {"persistence_r": 0.8}},
        "no_cohort": False,
    }


def _seats():
    return {
        "ok": True, "symbol": "NVDA", "region": "us", "run_ts": "2026-07-03T00:00:00+00:00",
        "pack_content_hash": "abc", "leak_check": None,
        "seats": [
            {"seat_id": "seat_sonnet_persistence", "seat_kind": "llm",
             "abstained": False,
             "notches": [{"driver": "growth_2_5", "delta_sigma": 2,
                          "direction": "up", "cited_claim_ids": ["c1"]}],
             "p_exceed": {"growth_2_5": 0.65},
             "fundamental_path": [{"q": 1, "p10": 0.10, "p50": 0.18, "p90": 0.25}]},
            {"seat_id": "seat_consensus_implied", "seat_kind": "deterministic",
             "abstained": False,
             "notches": [{"driver": "growth_y1", "delta_sigma": 1,
                          "direction": "up", "cited_claim_ids": []}],
             "p_exceed": {"growth_y1": 0.60}},
            {"seat_id": "seat_scenario_prior", "seat_kind": "deterministic",
             "abstained": False, "notches": [],
             "p_exceed": {"growth_y1": 0.55}},
            {"seat_id": "seat_naive", "seat_kind": "deterministic",
             "abstained": False, "notches": [],
             "p_exceed": {"growth_y1": 0.50, "growth_2_5": 0.50}},
        ],
        "n_seats": 4, "n_abstained": 0,
    }


# Records what the pipeline asked for, so the product path's opt-in to the
# implied-growth correction is asserted rather than assumed.
_BUILD_DIST_CALLS: list[dict] = []


def _mock_build_distribution(symbol, region="us", conn=None, n=None, seed=12345,
                             anchor_date=None, anchor_pit=False, apply_fix=False,
                             exit_mult_scale=None, spot_override=None):
    _BUILD_DIST_CALLS.append({"symbol": symbol, "apply_fix": apply_fix,
                              "exit_mult_scale": exit_mult_scale,
                              "spot_override": spot_override})
    prior = _prior()
    # a plausible prior-only fair-value (p50 ABOVE spot → variant = undervalued)
    return {"ok": True, "invertible": True, "symbol": symbol, "region": region,
            "run_ts": "2026-07-03T00:00:00+00:00", "sector": "Technology",
            "spot": 100.0, "prior": prior,
            "fair_value": {"quantiles": {"p10": 90, "p25": 105, "p50": 120,
                                         "p75": 140, "p90": 165}, "mean": 122},
            "expected_return": {"carry": 0.01, "fundamental": 0.08,
                                "rerating": 0.02, "expected_return": 0.11,
                                "fv_gap_annualized": 0.037}}


def _install_mocks(monkeypatch):
    from app.engines.expectations import prior_assembler, forecast_seats
    _BUILD_DIST_CALLS.clear()
    monkeypatch.setattr(prior_assembler, "build_distribution", _mock_build_distribution)
    monkeypatch.setattr(forecast_seats, "run_seats_for_symbol",
                        lambda *a, **k: _seats())
    # skip the real pack build / leak-check (they need company_docs etc.)
    from app.engines import quant_briefing
    monkeypatch.setattr(quant_briefing, "build_pack",
                        lambda *a, **k: {"ok": False})


# ── run_symbol end-to-end (mocked) → compat payload ─────────────────────────

def test_run_symbol_produces_compat(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
    assert res["ok"] is True
    assert res["abstain"] is False
    compat = res["compat"]
    assert compat is not None
    assert compat["model_version"] == "expectations_engine:v1"
    assert compat["view"] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
    assert 0 <= compat["conviction"] <= 100
    # target_range shape: {low: p10, base: p50, high: p90} from the CALIBRATED
    # (aggregated + widened) distribution — NOT the mock prior. Assert the
    # SHAPE + mapping (low<base<high, all positive), not hardcoded values, since
    # the aggregator re-rolls the MC from the posterior driver stats.
    tr = compat["target_range"]
    dist_q = res["distribution"]["fair_value"]["quantiles"]
    assert tr["low"] == dist_q["p10"]
    assert tr["base"] == dist_q["p50"]
    assert tr["high"] == dist_q["p90"]
    assert tr["low"] < tr["base"] < tr["high"]
    # upside_pct = p50/spot − 1, consistent with the published p50 + spot=100
    assert abs(compat["upside_pct"] - (dist_q["p50"] / 100.0 - 1.0)) < 1e-4
    # variant perception is present
    assert compat["variant_perception"]


def test_run_symbol_threads_caller_bound_spot_only_when_supplied(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        P.run_symbol("NVDA", "us", conn=conn, run_llm=False, spot_override=123.45)
    assert _BUILD_DIST_CALLS[-1]["spot_override"] == 123.45


def test_run_symbol_view_band_positive(db_engine, monkeypatch):
    """A p50 well above spot → cheap → high P(beat sector) → POSITIVE view."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
    # p50=120 vs spot=100 → clearly cheap; calibrated P should map POSITIVE-ish.
    # Cold-start shrinks toward baseline, so assert conviction is above neutral.
    assert res["compat"]["conviction"] >= 50


# ── the compat adapter writes the rows correctly ────────────────────────────

def test_compat_adapter_writes_both_rows(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    # BOTH compat writes are gated behind the cutover flag (ship-dark) — enable
    # it to test the full compat mapping into BOTH tables.
    monkeypatch.setenv("XE_ENGINE_WRITE_COMPAT", "1")
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        written = P.persist_symbol(conn, res)
        conn.commit()
    assert written["research"] is True
    assert written["rankings"] is True

    with db_engine.connect() as conn:
        r = conn.execute(text(
            "SELECT view, conviction, upside_pct, target_range, model_version, "
            "thesis_json, checklist_json FROM analyst_research WHERE symbol='NVDA'"
        )).fetchone()
        rk = conn.execute(text(
            "SELECT analyst_view, conviction, upside_pct, target_range "
            "FROM analyst_rankings WHERE symbol='NVDA'"
        )).fetchone()
    assert r is not None
    assert r[4] == "expectations_engine:v1"
    assert r[0] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
    tr = json.loads(r[3])
    # target_range = {low: p10, base: p50, high: p90} of the calibrated dist
    dist_q = res["distribution"]["fair_value"]["quantiles"]
    assert tr["low"] == dist_q["p10"]
    assert tr["base"] == dist_q["p50"]
    assert tr["high"] == dist_q["p90"]
    assert tr["low"] < tr["base"] < tr["high"]
    # thesis_json carries the checklist the frontend renders
    tj = json.loads(r[5])
    assert "checklist" in tj
    assert tj["checklist"]["engine"] == "expectations_engine:v1"
    assert "stress_summary" in tj["checklist"]
    # rankings mirrors the view/conviction
    assert rk is not None
    assert rk[0] == r[0]  # analyst_view == view
    assert rk[1] == r[1]  # conviction matches


def test_compat_row_upsert_idempotent(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_ENGINE_WRITE_COMPAT", "1")  # cutover: compat writes on
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        P.persist_symbol(conn, res)
        P.persist_symbol(conn, res)  # second write same run_ts → upsert
        conn.commit()
        n = conn.execute(text(
            "SELECT count(*) FROM analyst_research WHERE symbol='NVDA'"
        )).scalar()
    assert n == 1  # ON CONFLICT (run_ts, symbol) → one row


# ── SHIP-DARK: burn-in writes ZERO compat rows (the critical safety test) ────

def test_burnin_writes_no_compat_rows(db_engine, monkeypatch):
    """XE_ENGINE_ENABLED=1 + XE_ENGINE_WRITE_COMPAT=0 (the burn-in posture) must
    write the ledger + forecast_distributions but ZERO analyst_research + ZERO
    analyst_rankings — so the uncalibrated cold-start engine can never hijack the
    seven live surfaces that read the freshest analyst_research row unfiltered."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_ENGINE_ENABLED", "1")
    monkeypatch.delenv("XE_ENGINE_WRITE_COMPAT", raising=False)  # default OFF
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        w = P.persist_symbol(conn, res)
        conn.commit()
        n_research = conn.execute(text(
            "SELECT count(*) FROM analyst_research WHERE symbol='NVDA'")).scalar()
        n_rankings = conn.execute(text(
            "SELECT count(*) FROM analyst_rankings WHERE symbol='NVDA'")).scalar()
        n_ledger = conn.execute(text(
            "SELECT count(*) FROM forecast_ledger WHERE symbol='NVDA' "
            "AND model_version='expectations_engine:v1'")).scalar()
        n_dist = conn.execute(text(
            "SELECT count(*) FROM forecast_distributions WHERE symbol='NVDA' "
            "AND model_version='expectations_engine:v1'")).scalar()
    # burn-in scoreboard written…
    assert n_ledger == 1 and n_dist == 1
    # …but NO compat rows (the ship-dark guarantee)
    assert n_research == 0 and n_rankings == 0
    assert w["compat_skipped"] is True
    assert w["research"] is False and w["rankings"] is False


def test_batch_burnin_writes_no_compat_rows(db_engine, monkeypatch):
    """The same guarantee via the batch entry point."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_ENGINE_ENABLED", "1")
    monkeypatch.delenv("XE_ENGINE_WRITE_COMPAT", raising=False)
    res = P.run_symbol_batch(["NVDA"], "us", run_llm=False)
    assert res["ok"] is True
    assert res["compat_rows_written"] == 0
    with db_engine.connect() as conn:
        n_research = conn.execute(text(
            "SELECT count(*) FROM analyst_research")).scalar()
        n_rankings = conn.execute(text(
            "SELECT count(*) FROM analyst_rankings")).scalar()
    assert n_research == 0 and n_rankings == 0


# ── ledger + forecast_distributions written on a non-abstain ────────────────

def test_ledger_and_distribution_written(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        w = P.persist_symbol(conn, res)
        conn.commit()
        led = conn.execute(text(
            "SELECT count(*) FROM forecast_ledger "
            "WHERE symbol='NVDA' AND model_version='expectations_engine:v1'"
        )).scalar()
        dist = conn.execute(text(
            "SELECT count(*) FROM forecast_distributions "
            "WHERE symbol='NVDA' AND model_version='expectations_engine:v1'"
        )).scalar()
    assert w["ledger"] is True and w["distribution"] is True
    assert led == 1 and dist == 1


# ── abstention path ─────────────────────────────────────────────────────────

def test_run_symbol_abstains_on_not_invertible(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)

    def _not_invertible(symbol, region="us", conn=None, n=None, seed=12345,
                        anchor_date=None, anchor_pit=False, apply_fix=False,
                        exit_mult_scale=None):
        return {"ok": True, "invertible": False,
                "reason": "sector_not_fcf_invertible", "symbol": symbol,
                "sector": "Financials", "spot": 50.0,
                "prior": {"invertible": False,
                          "reason": "sector_not_fcf_invertible",
                          "sector": "Financials"}}

    from app.engines.expectations import prior_assembler
    monkeypatch.setattr(prior_assembler, "build_distribution", _not_invertible)
    with db_engine.connect() as conn:
        res = P.run_symbol("JPM", "us", conn=conn, run_llm=False)
    assert res["abstain"] is True
    assert "sector_not_fcf_invertible" in res["reason"]


def test_abstention_publishes_neutral_compat(db_engine, monkeypatch):
    """A wildly-disagreeing seat set → abstain → compat publishes NEUTRAL."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)

    def _wild_seats(*a, **k):
        s = _seats()
        # add extreme disagreement on growth_2_5 to trip the IQR gate
        s["seats"] = [
            {"seat_id": "s1", "seat_kind": "llm", "abstained": False,
             "notches": [{"driver": "growth_2_5", "delta_sigma": 4,
                          "direction": "up", "cited_claim_ids": ["c"]}],
             "p_exceed": {"growth_2_5": 0.9}},
            {"seat_id": "s2", "seat_kind": "llm", "abstained": False,
             "notches": [{"driver": "growth_2_5", "delta_sigma": -4,
                          "direction": "down", "cited_claim_ids": ["c"]}],
             "p_exceed": {"growth_2_5": 0.1}},
            {"seat_id": "seat_naive", "seat_kind": "deterministic",
             "abstained": False, "notches": [], "p_exceed": {"growth_2_5": 0.5}},
        ]
        s["n_seats"] = 3
        return s

    from app.engines.expectations import forecast_seats
    monkeypatch.setattr(forecast_seats, "run_seats_for_symbol", _wild_seats)
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
    assert res["abstain"] is True
    assert res["compat"]["view"] == "NEUTRAL"
    assert res["compat"]["conviction"] == 50


# ── falsy-zero guards (review findings) ─────────────────────────────────────

def test_p_beat_sector_preserves_zero_growth_vote():
    """A growth_y1 p_exceed of exactly 0.0 must lower the blended P(beat), not be
    dropped by a falsy-zero `or`."""
    q = {"p10": 90, "p50": 100, "p90": 110}
    with_zero = P._p_beat_sector(q, 100.0, {"growth_y1": 0.0, "growth_2_5": 0.9})
    with_high = P._p_beat_sector(q, 100.0, {"growth_y1": 0.9, "growth_2_5": 0.9})
    # the 0.0 growth_y1 vote must pull the result DOWN vs a 0.9 vote
    assert with_zero < with_high


def test_p_beat_sector_falls_back_to_g25_when_gy1_absent():
    q = {"p10": 90, "p50": 100, "p90": 110}
    r = P._p_beat_sector(q, 100.0, {"growth_2_5": 0.8})  # no growth_y1 key
    # uses growth_2_5 → tilts above the fv-only 0.5
    assert r > 0.5


def test_interp_cdf_clamps_outside_ladder():
    pts = [(90.0, 0.10), (100.0, 0.50), (110.0, 0.90)]
    # spot far below p10 → CDF clamped to 0.10 (P(fv>spot)=0.90), NOT >0.90
    assert P._interp_cdf(50.0, pts) == 0.10
    # spot far above p90 → CDF clamped to 0.90
    assert P._interp_cdf(200.0, pts) == 0.90


def test_compat_row_zero_p_beat_maps_negative(db_engine, monkeypatch):
    """A calibrated P(beat sector) of 0 must publish NEGATIVE / low conviction,
    NOT be flipped to NEUTRAL/50 by a falsy-zero `or 50.0`."""
    dist = {"symbol": "X", "fair_value": {"quantiles": {"p10": 1, "p50": 2, "p90": 3}},
            "p_beat_sector_pct": 0.0, "upside_pct": -0.9,
            "variant_perception": "rich"}
    row = P._build_compat_row("X", "us", None, 100.0, "Technology", dist,
                              {"method": "logit_shrink"}, abstained=False,
                              decision=None)
    assert row["view"] == "NEGATIVE"
    assert row["conviction"] == 0


# ── batch runner flag-gated ─────────────────────────────────────────────────

def test_batch_flag_gated_off(monkeypatch):
    monkeypatch.delenv("XE_ENGINE_ENABLED", raising=False)
    res = P.run_symbol_batch(["NVDA"], "us", run_llm=False)
    assert res["ok"] is True
    assert res.get("skipped") is True


def test_batch_flag_on_writes(db_engine, monkeypatch):
    monkeypatch.setenv("XE_ENGINE_ENABLED", "1")
    monkeypatch.setenv("XE_ENGINE_WRITE_COMPAT", "1")  # cutover: compat on
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    res = P.run_symbol_batch(["NVDA"], "us", run_llm=False)
    assert res["ok"] is True
    assert res.get("skipped") is not True
    assert res["symbols_ok"] == 1
    # the compat rows landed (Postgres-write-failure signature would be 0)
    assert res["compat_rows_written"] >= 1


def test_product_path_requests_the_implied_growth_correction(db_engine, monkeypatch):
    """The rows this pipeline writes are what a user reads, so it must ask the
    inversion for the corrected implied-growth bar. Research harnesses calling
    build_distribution directly keep the default and are unaffected."""
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        P.run_symbol("NVDA", "us", conn=conn, run_llm=False)

    assert _BUILD_DIST_CALLS, "pipeline never called build_distribution"
    assert all(c["apply_fix"] is True for c in _BUILD_DIST_CALLS), (
        f"product path must pass apply_fix=True, got {_BUILD_DIST_CALLS}"
    )


# ── `scales_off` — the exit-multiple variant as its own ledger seat ──────────
#
# The variant exists so realised prices can settle whether the ten per-sector
# exit-multiple constants should be 1.0. Two properties make it worth anything,
# and both are asserted here rather than argued: it must cost NO extra LLM call,
# and it must land as a SEPARATE scoreable row instead of overwriting the
# published one it is meant to be compared against.

def test_variant_model_version_is_distinct_and_stable():
    assert P.variant_model_version(None) == P.MODEL_VERSION
    assert P.variant_model_version(1.0) == P.SCALES_OFF_MODEL_VERSION
    assert P.SCALES_OFF_MODEL_VERSION != P.MODEL_VERSION
    assert P.variant_model_version(0.7) == "expectations_engine:exit_scale_0.7_v1"


def test_scales_off_variant_reuses_the_seats_and_spends_nothing(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        assert published["ok"] and not published["abstain"]

        # any seat call during the variant pass is a paid step that should not
        # have happened — the seats are price-blind, so the published run's are valid
        from app.engines.expectations import forecast_seats
        calls = []
        monkeypatch.setattr(forecast_seats, "run_seats_for_symbol",
                            lambda *a, **k: calls.append(1) or _seats())

        variant = P.run_scales_off_variant(published, "us", conn=conn)
    assert variant is not None and variant["ok"]
    assert calls == [], "the variant pass recomputed the seats"
    assert variant["seats_summary"]["seats_reused"] is True
    assert variant["exit_mult_scale_variant"] == 1.0
    # …and it asked the spine for the override
    assert _BUILD_DIST_CALLS[-1]["exit_mult_scale"] == 1.0


def test_scales_off_variant_is_tagged_so_it_cannot_overwrite_the_published_seat(
        db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        variant = P.run_scales_off_variant(published, "us", conn=conn)
    assert published["distribution"]["model_version"] == P.MODEL_VERSION
    assert variant["distribution"]["model_version"] == P.SCALES_OFF_MODEL_VERSION


def test_variant_writes_a_second_ledger_row_not_a_replacement(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        variant = P.run_scales_off_variant(published, "us", conn=conn)
        assert P.persist_symbol(conn, published)["ledger"] is True
        assert P.persist_variant_ledger(conn, variant) is True
        conn.commit()
        rows = conn.execute(text(
            "SELECT model_version, COUNT(*) FROM forecast_ledger "
            "WHERE symbol='NVDA' AND object_type='price_quantiles' "
            "GROUP BY model_version")).fetchall()
    got = {r[0]: r[1] for r in rows}
    assert P.MODEL_VERSION in got and P.SCALES_OFF_MODEL_VERSION in got, got
    assert got[P.MODEL_VERSION] == got[P.SCALES_OFF_MODEL_VERSION] == 1


def test_variant_never_reaches_the_product_surfaces(db_engine, monkeypatch):
    """`persist_variant_ledger` writes the ledger and NOTHING else. A second row
    per symbol competing to be the freshest in analyst_research is how an
    experiment turns into a user-visible regression."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_ENGINE_WRITE_COMPAT", "1")
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        variant = P.run_scales_off_variant(published, "us", conn=conn)
        assert P.persist_variant_ledger(conn, variant) is True
        conn.commit()
        n_ledger = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_ledger WHERE symbol='NVDA'")).scalar()
        n_research = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research WHERE symbol='NVDA'")).scalar()
        n_dist = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_distributions WHERE symbol='NVDA'")).scalar()
    # the ledger row DID land — otherwise the two zeros below are vacuous
    assert n_ledger == 1
    assert n_research == 0
    assert n_dist == 0


def test_an_untagged_variant_is_refused_rather_than_written(db_engine, monkeypatch):
    """The one corruption that would be silent: a variant whose tag was lost
    overwrites the published seat it exists to be compared against."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        variant = P.run_scales_off_variant(published, "us", conn=conn)
        variant["distribution"]["model_version"] = P.MODEL_VERSION   # lose the tag
        assert P.persist_variant_ledger(conn, variant) is False
        conn.commit()
        n = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_ledger WHERE symbol='NVDA'")).scalar()
    assert n == 0


def test_variant_refuses_abstained_runs_and_never_recurses(db_engine, monkeypatch):
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        variant = P.run_scales_off_variant(published, "us", conn=conn)
        # a variant of a variant would pair a row with itself
        assert P.run_scales_off_variant(variant, "us", conn=conn) is None
        # an abstention is not a scoreable price forecast
        assert P.run_scales_off_variant(
            {**published, "abstain": True}, "us", conn=conn) is None
        assert P.run_scales_off_variant({"ok": False}, "us", conn=conn) is None
        assert P.run_scales_off_variant({**published, "_seats": []}, "us",
                                        conn=conn) is None


def test_variant_does_not_double_count_the_seats(db_engine, monkeypatch):
    """`persist_symbol` writes seats from `_seats`; carrying them onto the variant
    would write the same seat vector twice into the calibration monitor."""
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    with db_engine.connect() as conn:
        published = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        variant = P.run_scales_off_variant(published, "us", conn=conn)
    assert "_seats" not in variant and "_seat_meta" not in variant


# ── batch wiring for the scales_off twin ────────────────────────────────────

def test_batch_does_not_accrue_the_variant_by_default(db_engine, monkeypatch):
    """OFF is the default and the default must be a true no-op — not "enabled but
    writes nothing", which reads identically in a summary."""
    monkeypatch.setenv("XE_ENGINE_ENABLED", "1")
    monkeypatch.delenv("XE_SCALES_OFF_VARIANT_ENABLED", raising=False)
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)

    called = []
    monkeypatch.setattr(P, "run_scales_off_variant",
                        lambda *a, **k: called.append(1))

    res = P.run_symbol_batch(["NVDA"], "us", run_llm=False)
    assert res["ok"] and res["symbols_ok"] == 1
    assert called == []
    assert res["scales_off_enabled"] is False
    assert res["scales_off_attempted"] == 0
    with db_engine.connect() as conn:
        n = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_ledger WHERE model_version=:mv"),
            {"mv": P.SCALES_OFF_MODEL_VERSION}).scalar()
    assert n == 0


def test_batch_accrues_the_variant_when_enabled(db_engine, monkeypatch):
    monkeypatch.setenv("XE_ENGINE_ENABLED", "1")
    monkeypatch.setenv("XE_SCALES_OFF_VARIANT_ENABLED", "1")
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)

    res = P.run_symbol_batch(["NVDA"], "us", run_llm=False)
    assert res["ok"] and res["symbols_ok"] == 1
    assert res["scales_off_enabled"] is True
    # attempted AND written — a silent 0 written with attempted>0 is the
    # write-failure signature this batch's docstring warns about
    assert res["scales_off_attempted"] == 1
    assert res["scales_off_written"] == 1
    assert res["scales_off_errored"] == 0

    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT model_version, COUNT(*) FROM forecast_ledger "
            "WHERE symbol='NVDA' AND object_type='price_quantiles' "
            "GROUP BY model_version")).fetchall()
    got = {r[0]: r[1] for r in rows}
    # the published seat AND its twin, one each — the twin must not replace it
    assert got.get(P.MODEL_VERSION) == 1, got
    assert got.get(P.SCALES_OFF_MODEL_VERSION) == 1, got


def test_a_failing_variant_cannot_break_the_published_row(db_engine, monkeypatch):
    """The whole point of running it last and in its own savepoint. An experiment
    that can fail the row a user reads is not worth running."""
    monkeypatch.setenv("XE_ENGINE_ENABLED", "1")
    monkeypatch.setenv("XE_ENGINE_WRITE_COMPAT", "1")
    monkeypatch.setenv("XE_SCALES_OFF_VARIANT_ENABLED", "1")
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)

    def _boom(*a, **k):
        raise RuntimeError("variant exploded")
    monkeypatch.setattr(P, "run_scales_off_variant", _boom)

    res = P.run_symbol_batch(["NVDA"], "us", run_llm=False)
    assert res["ok"] is True
    assert res["symbols_ok"] == 1          # the published row still landed
    assert res["errored"] == 0             # …and was not counted as an error
    assert res["scales_off_errored"] == 1  # the failure IS reported, not swallowed
    assert res["scales_off_written"] == 0
    with db_engine.connect() as conn:
        assert conn.execute(text(
            "SELECT COUNT(*) FROM forecast_ledger WHERE symbol='NVDA' "
            "AND model_version=:mv"), {"mv": P.MODEL_VERSION}).scalar() == 1
        assert conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research WHERE symbol='NVDA'"
        )).scalar() >= 1
