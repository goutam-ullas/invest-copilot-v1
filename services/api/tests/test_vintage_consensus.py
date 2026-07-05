# tests/test_vintage_consensus.py
"""T1 — vintage-aware consensus provider (the 2026-07-05 leakage fix).

Covers:
  * common.consensus_vintage_ntm_growth — NTM revenue growth reconstructed
    from earnings_actuals vintages (revenue_estimated frozen at reported_at),
    matched-k quarter sums, drift accounting, sparse-data None.
  * prior_assembler._consensus_ntm_growth — PIT path falls back to the vintage
    when the anchored snapshot read is empty; kept NTM clamp applies; the LIVE
    path (as_of=None) never touches the vintage (byte-identical behavior).
  * prior_assembler._assemble leakage_report — the new "consensus" category:
    anchored:"earnings_vintage" (+drift) when reconstructed, honest move to
    the leaked list when no PIT-safe consensus exists at the anchor.

All rows are SYNTHETIC (SQLite tmp DB; the suite carries no vintage data).
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import common
from app.engines.expectations import prior_assembler


ANCHOR = "2024-06-30"


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


def _ins_ea(conn, symbol, period_end, reported_at, rev_actual=None, rev_est=None):
    conn.execute(text(
        "INSERT INTO earnings_actuals "
        "(symbol, period_end, reported_at, revenue_actual, revenue_estimated) "
        "VALUES (:s, :pe, :rat, :ra, :re)"
    ), {"s": symbol, "pe": period_end, "rat": reported_at,
        "ra": rev_actual, "re": rev_est})


def _seed_vintages(conn, symbol="TEST", forward_scale=1.0):
    """4 trailing reported quarters (actuals 100..106, reported <= anchor) +
    4 forward quarters whose estimates were frozen AFTER the anchor."""
    trailing = [
        ("2023-06-30", "2023-08-01", 100.0),
        ("2023-09-30", "2023-11-01", 102.0),
        ("2023-12-31", "2024-02-01", 104.0),
        ("2024-03-31", "2024-05-01", 106.0),
    ]
    forward = [
        ("2024-06-30", "2024-08-01", 110.0),
        ("2024-09-30", "2024-11-01", 112.0),
        ("2024-12-31", "2025-02-01", 114.0),
        ("2025-03-31", "2025-05-01", 116.0),
    ]
    for pe, rat, ra in trailing:
        _ins_ea(conn, symbol, pe, rat, rev_actual=ra,
                # the estimate that WAS frozen at that (pre-anchor) report is
                # irrelevant to the forward leg — set it to prove it's ignored
                rev_est=999.0)
    for pe, rat, re in forward:
        _ins_ea(conn, symbol, pe, rat, rev_est=re * forward_scale)


# ---------------------------------------------------------------------------
# common.consensus_vintage_ntm_growth
# ---------------------------------------------------------------------------

def test_vintage_reconstruction_basic(db_engine):
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        out = common.consensus_vintage_ntm_growth(conn, "TEST", ANCHOR)
    assert out is not None
    assert out["method"] == "earnings_vintage"
    assert out["n_vintage_points"] == 4
    # (110+112+114+116) / (100+102+104+106) - 1
    assert out["ntm_growth"] == pytest.approx(452.0 / 412.0 - 1.0, abs=1e-9)
    # forward report dates: +32, +124, +216, +305 days from 2024-06-30
    assert out["mean_drift_days"] == pytest.approx((32 + 124 + 216 + 305) / 4.0, abs=1.5)
    assert out["mean_drift_days"] > 0  # frozen AFTER the anchor, honestly


def test_vintage_sparse_trailing_returns_none(db_engine):
    with db_engine.connect() as conn:
        _ins_ea(conn, "TEST", "2023-12-31", "2024-02-01", rev_actual=104.0)
        _ins_ea(conn, "TEST", "2024-03-31", "2024-05-01", rev_actual=106.0)
        for pe, rat, re in [("2024-06-30", "2024-08-01", 110.0),
                            ("2024-09-30", "2024-11-01", 112.0),
                            ("2024-12-31", "2025-02-01", 114.0)]:
            _ins_ea(conn, "TEST", pe, rat, rev_est=re)
        assert common.consensus_vintage_ntm_growth(conn, "TEST", ANCHOR) is None


def test_vintage_sparse_forward_returns_none(db_engine):
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        conn.execute(text(
            "DELETE FROM earnings_actuals WHERE symbol='TEST' "
            "AND period_end IN ('2024-12-31', '2025-03-31')"))
        assert common.consensus_vintage_ntm_growth(conn, "TEST", ANCHOR) is None


def test_vintage_matched_k_on_asymmetric_counts(db_engine):
    """4 trailing but only 3 forward -> k=3: the MOST RECENT 3 trailing
    quarters vs the NEXT 3 forward (a 4v3 mismatch would corrupt the rate)."""
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        conn.execute(text(
            "DELETE FROM earnings_actuals WHERE symbol='TEST' "
            "AND period_end = '2025-03-31'"))
        out = common.consensus_vintage_ntm_growth(conn, "TEST", ANCHOR)
    assert out is not None
    assert out["n_vintage_points"] == 3
    # (110+112+114) / (102+104+106) - 1
    assert out["ntm_growth"] == pytest.approx(336.0 / 312.0 - 1.0, abs=1e-9)


def test_vintage_missing_symbol_returns_none(db_engine):
    with db_engine.connect() as conn:
        assert common.consensus_vintage_ntm_growth(conn, "NOPE", ANCHOR) is None


def test_vintage_bad_anchor_returns_none(db_engine):
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        assert common.consensus_vintage_ntm_growth(conn, "TEST", "not-a-date") is None


# ---------------------------------------------------------------------------
# prior_assembler._consensus_ntm_growth — PIT fallback + clamp + live path
# ---------------------------------------------------------------------------

def test_pit_path_uses_vintage_when_snapshot_era_predated(db_engine):
    with db_engine.connect() as conn:
        _seed_vintages(conn)  # NO consensus_estimates rows at/before the anchor
        meta: dict = {}
        g = prior_assembler._consensus_ntm_growth(
            conn, "TEST", rev0=412.0, as_of=ANCHOR, pit_meta=meta)
    assert g == pytest.approx(452.0 / 412.0 - 1.0, abs=1e-9)
    assert meta["consensus_source"] == "earnings_vintage"
    assert meta["consensus_vintage"]["method"] == "earnings_vintage"
    assert meta["consensus_vintage"]["mean_drift_days"] > 0


def test_pit_vintage_value_gets_kept_clamp(db_engine):
    # forward estimates 10x -> raw growth ~9.97, must clamp to the kept +0.60
    with db_engine.connect() as conn:
        _seed_vintages(conn, forward_scale=10.0)
        g = prior_assembler._consensus_ntm_growth(
            conn, "TEST", rev0=412.0, as_of=ANCHOR, pit_meta={})
    assert g == pytest.approx(prior_assembler._NTM_GROWTH_CLAMP[1])


def test_pit_path_prefers_anchored_snapshot_inside_era(db_engine):
    """When consensus_estimates HAS a row fetched at/before the anchor, the
    snapshot read wins and the vintage is never consulted."""
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at) "
            "VALUES ('TEST', 'us', '2025-06-30', 1.0, 453.2, '2024-06-01')"))
        meta: dict = {}
        g = prior_assembler._consensus_ntm_growth(
            conn, "TEST", rev0=412.0, as_of=ANCHOR, pit_meta=meta)
    assert g == pytest.approx(453.2 / 412.0 - 1.0, abs=1e-9)
    assert meta["consensus_source"] == "snapshot_pit"
    assert "consensus_vintage" not in meta


def test_live_path_snapshot_unchanged(db_engine):
    """Live (as_of=None): reads consensus_snapshot exactly as before."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at) "
            "VALUES ('TEST', 'us', '2099-12-31', 1.0, 453.2, '2026-01-01')"))
        g = prior_assembler._consensus_ntm_growth(conn, "TEST", rev0=412.0)
    assert g == pytest.approx(453.2 / 412.0 - 1.0, abs=1e-9)


def test_live_path_never_uses_vintage(db_engine):
    """Live (as_of=None) with vintage rows but no consensus_estimates: must
    return None (today's behavior), NOT a vintage reconstruction."""
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        assert prior_assembler._consensus_ntm_growth(conn, "TEST", rev0=412.0) is None


def test_year1_prior_live_output_shape_unchanged(db_engine):
    """The live-path p_y1 dict (persisted into prior_json) must not grow the
    PIT provenance keys."""
    with db_engine.connect() as conn:
        p = prior_assembler._year1_growth_prior(
            conn, "TEST", {"rev_cagr_5y": 0.08, "rev_std_dev": 0.05},
            None, rev0=412.0)
    assert "consensus_vintage" not in p
    assert "consensus_source" not in p


# ---------------------------------------------------------------------------
# _assemble leakage_report — the "consensus" category
# ---------------------------------------------------------------------------

_HISTORICAL = {
    "sector": "Technology", "latest_revenue": 412.0, "rev_cagr_5y": 0.08,
    "rev_std_dev": 0.05, "ebitda_margin_avg": 0.25, "shares_outstanding": 10.0,
    "total_debt": 0.0, "cash_and_equivalents": 0.0, "capex_pct_rev_avg": 0.04,
    "nwc_delta_approx": 0.02, "effective_tax_rate": 0.21, "roic": 0.15,
}


def _patch_assemble_deps(monkeypatch):
    """Stub the heavy non-consensus reads so _assemble runs on a bare SQLite
    fixture — the consensus path stays REAL."""
    from app.engines import forward_model as fm
    monkeypatch.setattr(fm, "_extract_historical",
                        lambda sym, conn, anchor_date=None: dict(_HISTORICAL))
    monkeypatch.setattr(fm, "_compute_wacc",
                        lambda sym, conn, mc, historical=None, assumptions=None,
                        **_k:
                        {"wacc": 0.09, "risk_free": 0.04, "erp": 0.055,
                         "beta": 1.0, "size_premium": 0.0})
    monkeypatch.setattr(fm, "_sector_exit_multiple", lambda s, r, hg: 12.0)
    monkeypatch.setattr(prior_assembler.inv, "_fetch_spot",
                        lambda conn, sym, region, anchor_date=None: 100.0)
    monkeypatch.setattr(prior_assembler.inv, "invert_expectations",
                        lambda *a, **k: {"invertible": False})
    # vintage=None kwargs: the T3 cohorts-as-of threading passes vintage=... —
    # stubs must accept it or _assemble swallows a TypeError and returns ok:False.
    monkeypatch.setattr(prior_assembler.bre, "load_breakpoints",
                        lambda conn, vintage=None: None)
    monkeypatch.setattr(prior_assembler.bre, "assign_cohort", lambda h, b: None)
    monkeypatch.setattr(prior_assembler.bre, "get_prior",
                        lambda cohort, param, h, conn=None, vintage=None: None)
    monkeypatch.setattr(prior_assembler.bre, "build_symbol_series",
                        lambda conn, sym, region: None)


def test_leakage_report_consensus_anchored_via_vintage(db_engine, monkeypatch):
    _patch_assemble_deps(monkeypatch)
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        prior = prior_assembler.assemble_prior(
            "TEST", conn=conn, anchor_date=ANCHOR, anchor_pit=True)
    assert prior["ok"] and prior["invertible"]
    rep = prior["leakage_report"]
    assert rep["consensus_available"] is True
    assert "consensus" in rep["anchored"]
    assert "consensus" not in rep["leaked"]
    det = rep["consensus"]
    assert det["anchored"] == "earnings_vintage"
    assert det["mean_drift_days"] > 0
    assert det["n_vintage_points"] == 4
    # provenance also lands in the prior detail (PIT path only)
    assert prior["_detail"]["growth_y1"]["consensus_source"] == "earnings_vintage"


def test_leakage_report_consensus_honestly_leaked_without_vintage(db_engine, monkeypatch):
    _patch_assemble_deps(monkeypatch)
    with db_engine.connect() as conn:  # no consensus rows, no vintage rows
        prior = prior_assembler.assemble_prior(
            "TEST", conn=conn, anchor_date=ANCHOR, anchor_pit=True)
    assert prior["ok"] and prior["invertible"]
    rep = prior["leakage_report"]
    assert rep["consensus_available"] is False
    assert "consensus" not in rep["anchored"]
    assert "consensus" in rep["leaked"]
    assert rep["consensus"] == {"anchored": None, "reason": "no_vintage_no_snapshot"}


def test_leakage_report_consensus_snapshot_pit_inside_era(db_engine, monkeypatch):
    _patch_assemble_deps(monkeypatch)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at) "
            "VALUES ('TEST', 'us', '2025-06-30', 1.0, 453.2, '2024-06-01')"))
        prior = prior_assembler.assemble_prior(
            "TEST", conn=conn, anchor_date=ANCHOR, anchor_pit=True)
    rep = prior["leakage_report"]
    assert "consensus" in rep["anchored"]
    assert rep["consensus"]["anchored"] == "snapshot_pit"


def test_live_assemble_has_no_leakage_report_or_pit_keys(db_engine, monkeypatch):
    _patch_assemble_deps(monkeypatch)
    with db_engine.connect() as conn:
        _seed_vintages(conn)
        prior = prior_assembler.assemble_prior("TEST", conn=conn)
    assert prior["ok"] and prior["invertible"]
    assert "leakage_report" not in prior
    assert "anchor_pit" not in prior
    assert "consensus_vintage" not in prior["_detail"]["growth_y1"]
    assert "consensus_source" not in prior["_detail"]["growth_y1"]
