# tests/test_ledger_multihorizon_fundamental.py
"""E0.3 (Sprint 0 harness hardening) — multi-horizon price journaling +
fundamental-path ledger journaling + the revenue resolver branch.

Asserts:
  (a) DEFAULT FLAGS → byte-identical regression: exactly ONE price_quantiles
      row @365d, correct resolve_at, NO fundamental rows, idempotent;
  (b) XE_LEDGER_HORIZONS="90,180,365" → three price rows with per-horizon
      resolve_at, identical payloads, idempotent on re-run;
  (c) XE_LEDGER_FUNDAMENTAL_PATH=1 → eps + revenue fundamental_path rows in
      the EXACT resolver payload shape; fed through _score_fundamental_path
      (and the full run_forecast_resolution) against synthetic
      earnings_actuals → both metrics produce a pinball score + a consensus
      baseline;
  (d) the relative→absolute unit contract: the journaled absolute quarters
      recompute EXACTLY from the real producer output (the persisted posterior
      growth tilt × the publish-time consensus vintage) — with magnitudes
      valid in only ONE candidate unit (the 100x-class guard);
  (e) resolver revenue-branch isolation: snapshot-vintage baseline preferred,
      earnings_actuals.revenue_estimated fallback, non-eps/revenue metrics
      still resolve scoreless.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import common, forecast_resolver
from app.engines.expectations import expectations_pipeline as P

NOW = datetime.now(timezone.utc)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'e03.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(P, "get_engine", lambda: eng)
    monkeypatch.setattr(common, "get_engine", lambda: eng)
    # make sure ambient env can't leak the new flags into the default tests
    monkeypatch.delenv("XE_LEDGER_HORIZONS", raising=False)
    monkeypatch.delenv("XE_LEDGER_FUNDAMENTAL_PATH", raising=False)
    return eng


# ── the mocked pipeline (mirrors tests/test_expectations_pipeline.py) ────────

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
        "ok": True, "symbol": "NVDA", "region": "us",
        "run_ts": "2026-07-03T00:00:00+00:00",
        "pack_content_hash": "abc", "leak_check": None,
        "seats": [
            # the LLM seat's relative path is deliberately UNIT-AMBIGUOUS
            # (y/y-growth-ish floats) — the writer must NOT consume it
            # numerically (audit-only attachment)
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


def _mock_build_distribution(symbol, region="us", conn=None, n=None, seed=12345,
                             anchor_date=None, anchor_pit=False, apply_fix=False,
                             exit_mult_scale=None):
    # Signature must track prior_assembler.build_distribution. `anchor_pit` and
    # `apply_fix` (cd441410) were added to the real function and this mock was
    # missed — its sibling in test_expectations_pipeline.py was updated, this one
    # was not. The resulting TypeError is swallowed by run_symbol's never-raises
    # contract and resurfaces as `assert (False is True)`, which points nowhere
    # near the cause. `exit_mult_scale` (the scales_off variant) is the third
    # parameter to arrive this way; both branches found the same trap
    # independently, which is the argument for keeping this comment.
    prior = _prior()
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
    monkeypatch.setattr(prior_assembler, "build_distribution", _mock_build_distribution)
    monkeypatch.setattr(forecast_seats, "run_seats_for_symbol",
                        lambda *a, **k: _seats())
    from app.engines import quant_briefing
    monkeypatch.setattr(quant_briefing, "build_pack", lambda *a, **k: {"ok": False})


# ── seeds + readers ──────────────────────────────────────────────────────────

# two forward fiscal periods; values valid in only ONE candidate unit each:
# EPS in dollars-per-share (~2.5 — a percent/fraction confusion lands at
# ~250 or ~0.025), revenue in absolute dollars (~5e9)
PE1 = (NOW + timedelta(days=30)).strftime("%Y-%m-%d")
PE2 = (NOW + timedelta(days=120)).strftime("%Y-%m-%d")
EPS1, EPS2 = 2.50, 2.60
REV1, REV2 = 5.0e9, 5.2e9


def _seed_consensus(conn, symbol="NVDA"):
    for pe, eps, rev in ((PE1, EPS1, REV1), (PE2, EPS2, REV2)):
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "  (symbol, region, period_type, period_end, eps_est_mean, "
            "   rev_est_mean, num_analysts, fetched_at) "
            "VALUES (:s, 'us', 'quarter', :pe, :eps, :rev, 12, :fa)"
        ), {"s": symbol, "pe": pe, "eps": eps, "rev": rev,
            "fa": (NOW - timedelta(days=1)).isoformat()})


def _ledger_rows(conn, symbol="NVDA"):
    rows = conn.execute(text(
        "SELECT object_type, horizon_days, run_ts, resolve_at, payload_json "
        "FROM forecast_ledger WHERE symbol = :s AND model_version = :mv "
        "ORDER BY object_type, horizon_days"
    ), {"s": symbol, "mv": "expectations_engine:v1"}).fetchall()
    return [{"object_type": r[0], "horizon_days": int(r[1]), "run_ts": r[2],
             "resolve_at": r[3], "payload": json.loads(r[4])} for r in rows]


def _run_and_persist(db_engine):
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        assert res["ok"] is True and res["abstain"] is False
        w = P.persist_symbol(conn, res)
        conn.commit()
    return res, w


# ── (a) default flags → byte-identical regression ────────────────────────────

def test_default_flags_single_365_price_row_no_fundamental(db_engine, monkeypatch):
    _install_mocks(monkeypatch)
    with db_engine.begin() as conn:
        _seed_consensus(conn)  # present — but must NOT trigger fundamental rows
    res, w = _run_and_persist(db_engine)
    assert w["ledger"] is True
    assert w["fundamental_ledger"] == 0

    with db_engine.connect() as conn:
        rows = _ledger_rows(conn)
    assert len(rows) == 1  # EXACTLY today's rows: one 365d price row
    row = rows[0]
    assert row["object_type"] == "price_quantiles"
    assert row["horizon_days"] == 365
    run_dt = common._to_dt(row["run_ts"])
    res_dt = common._to_dt(row["resolve_at"])
    assert (res_dt - run_dt).days == 365
    assert set(row["payload"]["quantiles"]) == {"p10", "p50", "p90"}
    assert row["payload"]["basis"] == "calibrated_seat_aggregate"

    # idempotent: same-day re-persist (same result AND a fresh run) adds nothing
    with db_engine.connect() as conn:
        P.persist_symbol(conn, res)
        res2 = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
        P.persist_symbol(conn, res2)
        conn.commit()
        rows = _ledger_rows(conn)
    assert len(rows) == 1


# ── (b) multi-horizon ────────────────────────────────────────────────────────

def test_multi_horizon_three_price_rows_idempotent(db_engine, monkeypatch):
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_LEDGER_HORIZONS", "90,180,365")
    res, w = _run_and_persist(db_engine)
    assert w["ledger"] is True

    with db_engine.connect() as conn:
        rows = _ledger_rows(conn)
    assert [r["horizon_days"] for r in rows] == [90, 180, 365]
    payloads = []
    for r in rows:
        assert r["object_type"] == "price_quantiles"
        run_dt = common._to_dt(r["run_ts"])
        res_dt = common._to_dt(r["resolve_at"])
        assert (res_dt - run_dt).days == r["horizon_days"]
        payloads.append(r["payload"])
    # the same published distribution journaled at every horizon
    assert payloads[0] == payloads[1] == payloads[2]

    # idempotent on re-run (same day)
    with db_engine.connect() as conn:
        P.persist_symbol(conn, res)
        conn.commit()
        rows = _ledger_rows(conn)
    assert len(rows) == 3


def test_horizons_env_garbage_falls_back_to_365(monkeypatch):
    monkeypatch.setenv("XE_LEDGER_HORIZONS", "banana,-30,0,")
    assert P._ledger_horizons() == [365]
    monkeypatch.setenv("XE_LEDGER_HORIZONS", "180, 90,180,365")
    assert P._ledger_horizons() == [90, 180, 365]


# ── (c) fundamental-path journaling → resolver round-trip ────────────────────

def test_fundamental_rows_written_and_scored(db_engine, monkeypatch):
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_LEDGER_FUNDAMENTAL_PATH", "1")
    with db_engine.begin() as conn:
        _seed_consensus(conn)
    res, w = _run_and_persist(db_engine)
    assert w["fundamental_ledger"] == 2  # eps + revenue

    with db_engine.connect() as conn:
        rows = _ledger_rows(conn)
    fund = [r for r in rows if r["object_type"] == "fundamental_path"]
    price = [r for r in rows if r["object_type"] == "price_quantiles"]
    assert len(price) == 1 and len(fund) == 2

    by_metric = {r["payload"]["metric"]: r for r in fund}
    assert set(by_metric) == {"eps", "revenue"}
    for metric, row in by_metric.items():
        quarters = row["payload"]["quarters"]
        assert [q["period_end"] for q in quarters] == [PE1, PE2]
        for q in quarters:
            assert set(q) == {"period_end", "p10", "p50", "p90"}
            assert q["p10"] < q["p50"] < q["p90"]
        # resolve_at = last forecast period_end + 45d report lag
        res_dt = common._to_dt(row["resolve_at"])
        assert res_dt.date() == (common._to_dt(PE2) + timedelta(days=45)).date()
        # audit block present; the unit-ambiguous relative path attached only
        norm = row["payload"]["normalization"]
        assert norm["base_source"].startswith("consensus_snapshot.eps_forward_periods.")
        assert row["payload"]["relative_path_vincentized"]
    # magnitudes valid in only ONE unit family (the 100x-class guard)
    for q in by_metric["eps"]["payload"]["quarters"]:
        assert 1.5 < q["p50"] < 4.0
    for q in by_metric["revenue"]["payload"]["quarters"]:
        assert 4.0e9 < q["p50"] < 7.0e9
    # eps and revenue rows must carry DISTINCT horizon_days (the unique-key
    # disambiguation — otherwise the second insert is silently dropped)
    assert by_metric["eps"]["horizon_days"] != by_metric["revenue"]["horizon_days"]

    # idempotent: re-persist adds nothing
    with db_engine.connect() as conn:
        P.persist_symbol(conn, res)
        conn.commit()
        fund2 = [r for r in _ledger_rows(conn)
                 if r["object_type"] == "fundamental_path"]
    assert len(fund2) == 2

    # ---- resolver round-trip: seed prints and score both metrics ----
    with db_engine.begin() as conn:
        for pe, a_eps, a_rev, e_rev in ((PE1, 2.60, 5.1e9, 5.05e9),
                                        (PE2, 2.70, 5.3e9, 5.25e9)):
            conn.execute(text(
                "INSERT INTO earnings_actuals "
                "  (symbol, period_end, actual_eps, revenue_actual, "
                "   revenue_estimated) "
                "VALUES ('NVDA', :pe, :ae, :ra, :re)"
            ), {"pe": pe, "ae": a_eps, "ra": a_rev, "re": e_rev})

    # direct feed through _score_fundamental_path (the spec's shape contract)
    with db_engine.connect() as conn:
        db_rows = conn.execute(text(
            "SELECT id, symbol, region, run_ts, model_version, object_type, "
            "       payload_json, horizon_days, resolve_at, "
            "       consensus_snapshot_json, spot_at_publish, "
            "       idio_vol_at_publish "
            "FROM forecast_ledger WHERE object_type = 'fundamental_path'"
        )).mappings().all()
        assert len(db_rows) == 2
        for db_row in db_rows:
            scores = forecast_resolver._score_fundamental_path(
                conn, dict(db_row), datetime.now(timezone.utc))
            assert scores is not None and len(scores) == 1
            s = scores[0]
            assert s["metric"] == "pinball"
            assert s["value"] is not None and s["value"] >= 0.0
            # |actual|-normalized → a scale/unit bug would blow this up
            assert s["value"] < 0.5
            # the publish-time consensus vintage baseline was found + used
            assert s.get("baseline_consensus") is not None

    # and the full nightly entry point resolves + writes forecast_scores
    monkeypatch.setenv("XE_FORECAST_RESOLUTION_ENABLED", "1")
    out = forecast_resolver.run_forecast_resolution()
    assert out["ok"] is True and out["resolved"] >= 2
    with db_engine.connect() as conn:
        n_scores = conn.execute(text(
            "SELECT count(*) FROM forecast_scores fs "
            "JOIN forecast_ledger fl ON fl.id = fs.ledger_id "
            "WHERE fl.object_type = 'fundamental_path'"
        )).scalar()
        n_resolved = conn.execute(text(
            "SELECT count(*) FROM forecast_ledger "
            "WHERE object_type = 'fundamental_path' AND resolved_at IS NOT NULL"
        )).scalar()
    assert n_scores == 2 and n_resolved == 2


# ── (d) the relative→absolute unit contract (real producer output) ──────────

def test_unit_contract_recomputes_from_producer_output(db_engine, monkeypatch):
    _install_mocks(monkeypatch)
    monkeypatch.setenv("XE_LEDGER_FUNDAMENTAL_PATH", "1")
    with db_engine.begin() as conn:
        _seed_consensus(conn)
    res, _ = _run_and_persist(db_engine)

    # the REAL aggregator output that fed the writer (not a hand-mock)
    g = res["distribution"]["posteriors"]["growth_y1"]
    g_mean, g_prior, g_sd = g["mean"], g["prior_mean"], g["sd"]
    # the mocked seats moved the posterior off its prior — the journaled path
    # must encode that tilt, not restate consensus
    assert g_mean != pytest.approx(g_prior)

    with db_engine.connect() as conn:
        fund = {r["payload"]["metric"]: r for r in _ledger_rows(conn)
                if r["object_type"] == "fundamental_path"}
    z = 1.2815515655446004  # scoring.Z_10_90

    # tilt exponent = actual year-fraction from the row's OWN run_dt to each
    # period_end (correct for both quarterly- and annual-spaced consensus
    # periods; run_dt is the real run_symbol timestamp, not a fixed date)
    def _t(run_ts, pe_str):
        run_dt = common._to_dt(run_ts)
        pe = common._to_dt(pe_str)
        return max(0.0, (pe.date() - run_dt.date()).days / 365.0)

    def _expect(base, g_q, run_ts, pe_str):
        return round(base * ((max(0.02, 1.0 + g_q) / (1.0 + g_prior))
                             ** _t(run_ts, pe_str)), 6)

    for metric, bases in (("eps", (EPS1, EPS2)), ("revenue", (REV1, REV2))):
        row = fund[metric]
        quarters = row["payload"]["quarters"]
        rts = row["run_ts"]
        for q, base in zip(quarters, bases):
            pe = q["period_end"]
            assert q["p50"] == pytest.approx(_expect(base, g_mean, rts, pe), rel=1e-9)
            assert q["p10"] == pytest.approx(_expect(base, g_mean - z * g_sd, rts, pe), rel=1e-9)
            assert q["p90"] == pytest.approx(_expect(base, g_mean + z * g_sd, rts, pe), rel=1e-9)
        # audit trail carries the exact conversion inputs
        norm = fund[metric]["payload"]["normalization"]
        assert norm["growth_posterior"]["mean"] == pytest.approx(g_mean)
        assert norm["growth_posterior"]["prior_mean"] == pytest.approx(g_prior)
        assert norm["tilt_ratio_ntm"] == pytest.approx(
            (1.0 + g_mean) / (1.0 + g_prior), abs=1e-6)


# ── (e) resolver revenue branch in isolation ─────────────────────────────────

def _seed_synthetic_fundamental(conn, *, symbol, payload, consensus,
                                days_ago=200, horizon=252):
    run_ts = NOW - timedelta(days=days_ago)
    conn.execute(text("""
        INSERT INTO forecast_ledger
          (symbol, region, run_ts, model_version, object_type, payload_json,
           horizon_days, resolve_at, consensus_snapshot_json, spot_at_publish)
        VALUES (:s, 'us', :rts, 'expectations_engine:v1', 'fundamental_path',
                :pj, :hz, :ra, :cs, 100.0)
    """), {"s": symbol, "rts": run_ts.isoformat(), "pj": json.dumps(payload),
           "hz": horizon, "ra": (run_ts + timedelta(days=horizon)).isoformat(),
           "cs": json.dumps(consensus) if consensus else None})
    return int(conn.execute(text("SELECT MAX(id) FROM forecast_ledger")).scalar())


def _fetch_row(conn, lid):
    return dict(conn.execute(text(
        "SELECT id, symbol, region, run_ts, model_version, object_type, "
        "       payload_json, horizon_days, resolve_at, "
        "       consensus_snapshot_json, spot_at_publish, idio_vol_at_publish "
        "FROM forecast_ledger WHERE id = :i"), {"i": lid}).mappings().one())


def test_revenue_branch_snapshot_baseline_preferred(db_engine):
    pe = (NOW - timedelta(days=30)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO earnings_actuals "
            "(symbol, period_end, revenue_actual, revenue_estimated) "
            "VALUES ('AMZN', :pe, 5.2e9, 5.1e9)"), {"pe": pe})
        lid = _seed_synthetic_fundamental(
            conn, symbol="AMZN",
            payload={"metric": "revenue",
                     "quarters": [{"period_end": pe, "p10": 4.8e9,
                                   "p50": 5.05e9, "p90": 5.4e9}]},
            consensus={"eps_forward_periods": [
                {"period_end": pe, "eps_est_mean": 1.0, "rev_est_mean": 5.0e9}]})
    with db_engine.connect() as conn:
        scores = forecast_resolver._score_fundamental_path(
            conn, _fetch_row(conn, lid), datetime.now(timezone.utc))
    assert scores and scores[0]["metric"] == "pinball"
    actual, scale = 5.2e9, 5.2e9
    # engine loss: mean pinball over p10/p50/p90 vs actual, |actual|-scaled
    def _leg(level, f):
        return max(level * (actual - f), (level - 1.0) * (actual - f))
    exp_engine = (_leg(0.1, 4.8e9) + _leg(0.5, 5.05e9) + _leg(0.9, 5.4e9)) / 3.0 / scale
    assert scores[0]["value"] == pytest.approx(exp_engine)
    # baseline = SNAPSHOT rev_est_mean (5.0e9), NOT the report-date vintage
    exp_base = max(0.5 * (actual - 5.0e9), -0.5 * (actual - 5.0e9)) / scale
    assert scores[0]["baseline_consensus"] == pytest.approx(exp_base)


def test_revenue_branch_vintage_fallback_when_snapshot_lacks_rev(db_engine):
    pe = (NOW - timedelta(days=30)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO earnings_actuals "
            "(symbol, period_end, revenue_actual, revenue_estimated) "
            "VALUES ('GOOG', :pe, 5.2e9, 5.1e9)"), {"pe": pe})
        lid = _seed_synthetic_fundamental(
            conn, symbol="GOOG",
            payload={"metric": "revenue",
                     "quarters": [{"period_end": pe, "p10": 4.8e9,
                                   "p50": 5.05e9, "p90": 5.4e9}]},
            # snapshot has the period but NO rev_est_mean → fallback to the
            # report-date-frozen earnings_actuals.revenue_estimated vintage
            consensus={"eps_forward_periods": [
                {"period_end": pe, "eps_est_mean": 1.0}]})
    with db_engine.connect() as conn:
        scores = forecast_resolver._score_fundamental_path(
            conn, _fetch_row(conn, lid), datetime.now(timezone.utc))
    assert scores and scores[0]["value"] is not None
    exp_base = max(0.5 * (5.2e9 - 5.1e9), -0.5 * (5.2e9 - 5.1e9)) / 5.2e9
    assert scores[0]["baseline_consensus"] == pytest.approx(exp_base)


def test_revenue_branch_no_print_stays_pending(db_engine):
    pe = (NOW - timedelta(days=30)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        # actual_eps printed but revenue_actual missing → the revenue row must
        # NOT score off the eps column (unit families must never cross)
        conn.execute(text(
            "INSERT INTO earnings_actuals (symbol, period_end, actual_eps) "
            "VALUES ('MSFT', :pe, 2.5)"), {"pe": pe})
        lid = _seed_synthetic_fundamental(
            conn, symbol="MSFT",
            payload={"metric": "revenue",
                     "quarters": [{"period_end": pe, "p10": 4.8e9,
                                   "p50": 5.05e9, "p90": 5.4e9}]},
            consensus=None)
    with db_engine.connect() as conn:
        scores = forecast_resolver._score_fundamental_path(
            conn, _fetch_row(conn, lid), datetime.now(timezone.utc))
    # resolve_at not elapsed + quarter pending → leave unresolved
    assert scores is None


def test_unknown_metric_still_resolves_scoreless(db_engine):
    pe = (NOW - timedelta(days=30)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        lid = _seed_synthetic_fundamental(
            conn, symbol="TSLA",
            payload={"metric": "margin",
                     "quarters": [{"period_end": pe, "p10": 0.1,
                                   "p50": 0.2, "p90": 0.3}]},
            consensus=None)
    with db_engine.connect() as conn:
        scores = forecast_resolver._score_fundamental_path(
            conn, _fetch_row(conn, lid), datetime.now(timezone.utc))
    assert scores == []
