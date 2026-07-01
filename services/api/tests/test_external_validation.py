"""Tests for external validation eval — 6 metrics cross-referencing
Dawo's Undervalued/Overvalued/Fair assessments against sell-side consensus."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    with eng.connect() as conn:
        # analyst_rankings may not be in all migration sets
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                analyst_view TEXT,
                conviction INTEGER,
                upside_pct REAL,
                run_ts TEXT,
                price_snapshot TEXT,
                target_range TEXT,
                checklist_json TEXT,
                updated_at TEXT
            )
        """))
        # rating_snapshots for revision lead metric
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS rating_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                snapshot_date TEXT NOT NULL,
                buy_count INTEGER,
                hold_count INTEGER,
                sell_count INTEGER,
                strong_buy INTEGER,
                strong_sell INTEGER,
                source TEXT DEFAULT 'finnhub',
                fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        # sell_side_ratings for consensus agreement fallback
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS sell_side_ratings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                buy_count INTEGER,
                hold_count INTEGER,
                sell_count INTEGER,
                strong_buy_count INTEGER,
                strong_sell_count INTEGER,
                consensus_rating TEXT,
                run_ts TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        # consensus_estimates for implied multiple fallback
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS consensus_estimates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                period_type TEXT DEFAULT 'annual',
                period_end TEXT,
                eps_est_mean REAL,
                rev_est_mean REAL,
                num_analysts INTEGER,
                fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.commit()

    return eng


def _insert_ranking(conn, symbol, view, conviction, upside, checklist=None, target_range=None, run_ts=None):
    """Helper to insert a test analyst_rankings row."""
    if run_ts is None:
        run_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    price_snap = json.dumps({"price": 100.0, "currency": "USD"})
    checklist_json = json.dumps(checklist or {})
    target_json = json.dumps(target_range or {})

    conn.execute(text("""
        INSERT INTO analyst_rankings
            (symbol, region, analyst_view, conviction, upside_pct,
             run_ts, price_snapshot, checklist_json, target_range)
        VALUES
            (:sym, 'us', :view, :conv, :upside,
             :run_ts, :ps, :cl, :tr)
    """), {
        "sym": symbol, "view": view, "conv": conviction, "upside": upside,
        "run_ts": run_ts, "ps": price_snap, "cl": checklist_json, "tr": target_json,
    })


def _insert_snapshot(conn, symbol, date_str, buy, hold, sell, strong_buy=0, strong_sell=0):
    conn.execute(text("""
        INSERT INTO rating_snapshots
            (symbol, snapshot_date, buy_count, hold_count, sell_count, strong_buy, strong_sell)
        VALUES (:sym, :dt, :b, :h, :s, :sb, :ss)
    """), {"sym": symbol, "dt": date_str, "b": buy, "h": hold, "s": sell, "sb": strong_buy, "ss": strong_sell})


# ── Metric 1: Consensus Agreement ────────────────────────────────────────────

class TestConsensusAgreement:

    def test_perfect_agreement(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["consensus_agreement"]
        assert not m["skipped"]
        assert m["value"] == 1.0
        assert m["passed"] is True

    def test_no_agreement(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={"sell_side_consensus": {"rating": "SELL"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["consensus_agreement"]
        assert not m["skipped"]
        assert m["value"] == 0.0
        assert m["passed"] is False

    def test_partial_agreement(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            # 8 agree, 4 disagree
            for i in range(8):
                _insert_ranking(conn, f"AGR{i}", "POSITIVE", 65, 0.10,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            for i in range(4):
                _insert_ranking(conn, f"DIS{i}", "POSITIVE", 55, 0.05,
                                checklist={"sell_side_consensus": {"rating": "SELL"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["consensus_agreement"]
        assert not m["skipped"]
        assert 0.6 < m["value"] < 0.7

    def test_skipped_no_consensus(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={})  # No sell_side_consensus
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["consensus_agreement"]
        assert m["skipped"]


# ── Metric 2: Price Target Alignment ─────────────────────────────────────────

class TestPriceTargetAlignment:

    def test_aligned_targets(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                target = 110 + i
                street = 112 + i  # close to Dawo's target
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.10,
                                target_range={"available": True, "target_base": target},
                                checklist={"sell_side_pt": street, "sell_side_pt_low": street - 10, "sell_side_pt_high": street + 10,
                                           "sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["price_target_alignment"]
        assert not m["skipped"]
        assert m["normalized_mae"] < 0.05  # Very close targets
        assert m["passed"] is True

    def test_misaligned_targets(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.30,
                                target_range={"available": True, "target_base": 150.0},
                                checklist={"sell_side_pt": 100.0, "sell_side_pt_low": 90.0, "sell_side_pt_high": 110.0,
                                           "sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["price_target_alignment"]
        assert not m["skipped"]
        assert m["normalized_mae"] > 0.20  # 50% deviation
        assert m["range_overlap"] == 0.0  # None within range


# ── Metric 3: Implied Multiple Reasonableness ────────────────────────────────

class TestImpliedMultipleReasonableness:

    def test_reasonable_multiples(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                # target_base=120, forward_eps=6 → implied PE=20, all same sector
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 65, 0.10,
                                target_range={"available": True, "target_base": 120.0,
                                              "assumptions": {"forward_eps": 6.0},
                                              "sector_policy": {"sector": "Technology"}},
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["implied_multiple_reasonableness"]
        assert not m["skipped"]
        assert m["outlier_rate"] == 0.0
        assert m["passed"] is True

    def test_skipped_no_forward_eps(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 65, 0.10,
                                target_range={"available": True, "target_base": 120.0},
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["implied_multiple_reasonableness"]
        assert m["skipped"]


# ── Metric 4: Internal Signal Consistency ─────────────────────────────────────

class TestInternalConsistency:

    def test_all_consistent(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={"scores": {"composite": 72.0, "quality": 70, "valuation": 75, "risk": 65},
                                           "sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["internal_consistency"]
        assert not m["skipped"]
        assert m["value"] == 1.0
        assert m["passed"] is True

    def test_inconsistent_positive_low_composite(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                # POSITIVE view but composite < 50 = inconsistent
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={"scores": {"composite": 35.0},
                                           "sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["internal_consistency"]
        assert not m["skipped"]
        assert m["value"] == 0.0
        assert m["passed"] is False

    def test_mixed_consistency(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            # 10 consistent POSITIVE
            for i in range(10):
                _insert_ranking(conn, f"CON{i}", "POSITIVE", 65, 0.10,
                                checklist={"scores": {"composite": 68.0},
                                           "sell_side_consensus": {"rating": "BUY"}})
            # 2 inconsistent POSITIVE (low composite)
            for i in range(2):
                _insert_ranking(conn, f"INC{i}", "POSITIVE", 55, 0.05,
                                checklist={"scores": {"composite": 38.0},
                                           "sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["internal_consistency"]
        assert not m["skipped"]
        assert 0.8 < m["value"] < 0.9  # 10/12 ≈ 0.833


# ── Metric 5: Conviction-Spread Calibration ───────────────────────────────────

class TestConvictionSpread:

    def test_monotonic_spread(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            # Low conviction → small upside, high conviction → large upside
            for i in range(4):
                _insert_ranking(conn, f"LO{i}", "POSITIVE", 20, 0.03,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            for i in range(4):
                _insert_ranking(conn, f"MD{i}", "POSITIVE", 55, 0.12,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            for i in range(4):
                _insert_ranking(conn, f"HI{i}", "POSITIVE", 80, 0.25,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["conviction_spread"]
        assert not m["skipped"]
        assert m["monotonic"] is True
        assert m["passed"] is True

    def test_inverse_spread_fails(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            # High conviction → small upside (inverted)
            for i in range(6):
                _insert_ranking(conn, f"HI{i}", "POSITIVE", 85, 0.02,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            for i in range(6):
                _insert_ranking(conn, f"LO{i}", "POSITIVE", 15, 0.30,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["conviction_spread"]
        assert not m["skipped"]
        assert m["rank_correlation"] is not None
        assert m["rank_correlation"] < 0  # Negative correlation


# ── Metric 6: Revision Lead ──────────────────────────────────────────────────

class TestRevisionLead:

    def test_dawo_leads_upgrades(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        base_dt = datetime.now(timezone.utc) - timedelta(days=90)

        with db_engine.connect() as conn:
            for i in range(12):
                run_ts = (base_dt + timedelta(days=i)).isoformat()
                sym = f"LEAD{i}"
                _insert_ranking(conn, sym, "POSITIVE", 70, 0.15,
                                run_ts=run_ts,
                                checklist={"sell_side_consensus": {"rating": "HOLD"}})

                # Snapshot before Dawo's call: low buy count
                before_dt = (base_dt + timedelta(days=i - 5)).strftime("%Y-%m-%d")
                _insert_snapshot(conn, sym, before_dt, buy=5, hold=10, sell=3)

                # Snapshot after: buy count increased (upgrade)
                after_dt = (base_dt + timedelta(days=i + 30)).strftime("%Y-%m-%d")
                _insert_snapshot(conn, sym, after_dt, buy=8, hold=8, sell=2)
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["revision_lead"]
        assert not m["skipped"]
        assert m["value"] == 1.0  # All led upgrades
        assert m["passed"] is True

    def test_skipped_no_snapshots(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["revision_lead"]
        assert m["skipped"]


# ── Orchestrator tests ────────────────────────────────────────────────────────

class TestOrchestrator:

    def test_empty_db_skips(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        assert result["ok"] is True
        assert result["skipped"] is True

    def test_disabled_skips(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.evals.eval_external_validation.EVAL_EXTERNAL_VALIDATION_ENABLED", False)
        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        assert result["ok"] is True
        assert result["skipped"] is True

    def test_full_run_all_metrics(self, db_engine, monkeypatch):
        """End-to-end: all 6 metrics computed with sufficient data."""
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        base_dt = datetime.now(timezone.utc) - timedelta(days=60)

        with db_engine.connect() as conn:
            for i in range(15):
                sym = f"FULL{i}"
                run_ts = (base_dt + timedelta(days=i)).isoformat()
                _insert_ranking(conn, sym, "POSITIVE", 50 + i * 3, 0.05 + i * 0.02,
                                run_ts=run_ts,
                                target_range={"available": True, "target_base": 115.0 + i,
                                              "assumptions": {"forward_eps": 6.0},
                                              "sector_policy": {"sector": "Technology"}},
                                checklist={
                                    "sell_side_consensus": {"rating": "BUY"},
                                    "sell_side_pt": 113.0 + i,
                                    "sell_side_pt_low": 100.0,
                                    "sell_side_pt_high": 130.0,
                                    "scores": {"composite": 65.0 + i, "quality": 60, "valuation": 70, "risk": 55},
                                })

                before_dt = (base_dt + timedelta(days=i - 3)).strftime("%Y-%m-%d")
                after_dt = (base_dt + timedelta(days=i + 30)).strftime("%Y-%m-%d")
                _insert_snapshot(conn, sym, before_dt, buy=6, hold=8, sell=3)
                _insert_snapshot(conn, sym, after_dt, buy=9, hold=7, sell=2)
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()

        assert result["ok"] is True
        assert not result["skipped"]
        assert "consensus_agreement" in result["metrics"]
        assert "price_target_alignment" in result["metrics"]
        assert "internal_consistency" in result["metrics"]
        assert "conviction_spread" in result["metrics"]
        assert "revision_lead" in result["metrics"]
        assert result["metrics"]["universe_size"] == 15


# ── Fallback path tests ──────────────────────────────────────────────────────

class TestConsensusAgreementFallbacks:

    def test_consensus_comparison_fallback(self, db_engine, monkeypatch):
        """Use consensus_comparison.street_view when sell_side_consensus is missing."""
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                _insert_ranking(conn, f"SYM{i}", "POSITIVE", 70, 0.15,
                                checklist={"consensus_comparison": {"street_view": "BUY", "agreement": "agree"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["consensus_agreement"]
        assert not m["skipped"]
        assert m["value"] == 1.0  # All agree (POSITIVE → undervalued, BUY → undervalued)

    def test_sell_side_ratings_table_fallback(self, db_engine, monkeypatch):
        """Fall back to sell_side_ratings table when checklist has no consensus."""
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                sym = f"SYM{i}"
                _insert_ranking(conn, sym, "POSITIVE", 70, 0.15, checklist={})
                conn.execute(text("""
                    INSERT INTO sell_side_ratings (symbol, buy_count, hold_count, sell_count)
                    VALUES (:sym, 15, 5, 2)
                """), {"sym": sym})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["consensus_agreement"]
        assert not m["skipped"]
        assert m["value"] == 1.0  # All agree (POSITIVE → undervalued, buy majority → undervalued)


class TestImpliedMultipleFallback:

    def test_consensus_estimates_fallback(self, db_engine, monkeypatch):
        """Use consensus_estimates table when target_range has no forward_eps."""
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            for i in range(12):
                sym = f"SYM{i}"
                _insert_ranking(conn, sym, "POSITIVE", 65, 0.10,
                                target_range={"available": True, "target_base": 120.0,
                                              "sector_policy": {"sector": "Technology"}},
                                checklist={"sell_side_consensus": {"rating": "BUY"}})
                conn.execute(text("""
                    INSERT INTO consensus_estimates (symbol, period_end, eps_est_mean)
                    VALUES (:sym, '2027-12-31', 6.0)
                """), {"sym": sym})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()
        m = result["metrics"]["implied_multiple_reasonableness"]
        assert not m["skipped"]
        assert m["outlier_rate"] == 0.0
        assert m["passed"] is True


# ── De-gate: consensus divergence is directional, not a failure ────────────────

class TestConsensusDivergenceDirectional:
    """Phase 1/follow-up: variant perception is the product, so low agreement
    with the sell-side must NOT count as a defect. consensus_agreement +
    price_target_alignment are computed + reported but excluded from failures."""

    def test_divergence_not_counted_as_failure(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            # Dawo POSITIVE while the street says SELL — maximal disagreement,
            # but internally consistent (POSITIVE view + high composite).
            for i in range(12):
                _insert_ranking(conn, f"DIV{i}", "POSITIVE", 70, 0.15,
                                checklist={"scores": {"composite": 72.0},
                                           "sell_side_consensus": {"rating": "SELL"}})
            conn.commit()

        from app.evals.eval_external_validation import eval_external_validation
        result = eval_external_validation()

        # consensus_agreement sub-metric itself fails (Dawo disagrees)...
        ca = result["metrics"]["consensus_agreement"]
        assert ca["passed"] is False
        # ...but it's flagged directional and never enters the failures list.
        assert "Consensus agreement" in result["metrics"]["directional_only"]
        assert not any("Consensus agreement" in f for f in result["failures"])
        assert not any("Price target alignment" in f for f in result["failures"])
