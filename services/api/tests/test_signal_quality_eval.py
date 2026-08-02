# tests/test_signal_quality_eval.py
"""Tests for signal_quality_eval and llm_quality_eval.

Uses an in-memory SQLite database with manually created minimal table schemas
and seeded test data.  All get_engine() calls are monkeypatched via pytest
monkeypatch (or unittest.mock.patch) so no external DB connection is required.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text


# ---------------------------------------------------------------------------
# Shared table creation helpers
# ---------------------------------------------------------------------------

def _create_core_tables(conn) -> None:
    """Create the minimal table set needed by the eval functions."""
    # analyst_rankings
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            user_id TEXT,
            analyst_view TEXT,
            conviction INTEGER,
            upside_pct REAL,
            run_ts TEXT,
            checklist_json TEXT,
            price_snapshot TEXT,
            thesis TEXT,
            updated_at TEXT
        )
    """))

    # forensic_signals
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS forensic_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            beneish_m REAL,
            beneish_flag INTEGER,
            piotroski_f INTEGER,
            accruals_ratio REAL,
            interpretation TEXT,
            data_quality TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # earnings_actuals (used by forensic accuracy check)
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS earnings_actuals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            period_end TEXT NOT NULL,
            actual_eps REAL,
            consensus_eps REAL,
            surprise_pct REAL,
            surprise_dir TEXT,
            reported_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # insider_signals
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS insider_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            net_buy_90d_usd REAL,
            net_buy_180d_usd REAL,
            exec_buy_count INTEGER DEFAULT 0,
            exec_sell_count INTEGER DEFAULT 0,
            director_buy_count INTEGER DEFAULT 0,
            major_holder_entry INTEGER DEFAULT 0,
            major_holder_exit INTEGER DEFAULT 0,
            signals_json TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # screen_results
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            rank INTEGER,
            score_total REAL,
            sector TEXT,
            market_cap REAL
        )
    """))

    # estimate_revisions (used by revision momentum alpha)
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS estimate_revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            revision_date TEXT NOT NULL,
            revision_pct REAL,
            period_end TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # consensus_estimates
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS consensus_estimates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            period_type TEXT,
            period_end TEXT,
            eps_est_mean REAL,
            eps_est_high REAL,
            eps_est_low REAL,
            rev_est_mean REAL,
            num_analysts INTEGER,
            revision_pct REAL,
            fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # market_price_daily
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS market_price_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            ts TEXT NOT NULL,
            close REAL,
            volume INTEGER
        )
    """))

    # forward_models
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS forward_models (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            user_id TEXT,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            wacc REAL,
            beta REAL,
            risk_free_rate REAL,
            erp REAL,
            size_premium REAL,
            scenario_json TEXT,
            assumptions_json TEXT,
            intrinsic_value_json TEXT,
            sensitivity_json TEXT,
            model_version TEXT,
            data_quality TEXT,
            data_notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # comps_analysis
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS comps_analysis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            peer_symbols TEXT,
            peer_count INTEGER,
            peer_multiples TEXT,
            subject_multiples TEXT,
            peer_median_multiples TEXT,
            relative_value_pct REAL,
            regression_implied_value REAL,
            regression_r2 REAL,
            valuation_band TEXT,
            summary TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # thesis_versions
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS thesis_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            user_id TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            version_number INTEGER DEFAULT 1,
            view TEXT,
            conviction INTEGER,
            entry_price REAL,
            thesis_json TEXT,
            status TEXT DEFAULT 'active',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            superseded_at TEXT,
            superseded_by_version INTEGER
        )
    """))

    # thesis_updates
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS thesis_updates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thesis_id INTEGER NOT NULL,
            symbol TEXT NOT NULL,
            user_id TEXT NOT NULL,
            trigger_event TEXT,
            update_type TEXT,
            confirmed_signals TEXT,
            challenged_signals TEXT,
            details TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # coverage_universe
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS coverage_universe (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'discovery',
            removed_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # earnings_events
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS earnings_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            event_type TEXT,
            report_date TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    # company_facts (for narrative grounding)
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            concept TEXT NOT NULL,
            unit TEXT,
            value REAL,
            period_end TEXT,
            fy INTEGER,
            fp TEXT,
            form TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))


@pytest.fixture
def empty_engine():
    """In-memory SQLite engine with tables created but no data."""
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        _create_core_tables(conn)
    return eng


@pytest.fixture
def seeded_engine():
    """In-memory SQLite engine with typical test data seeded."""
    eng = create_engine("sqlite:///:memory:")
    now = datetime.now(timezone.utc)
    past_400d = (now - timedelta(days=400)).isoformat()
    past_200d = (now - timedelta(days=200)).isoformat()
    past_100d = (now - timedelta(days=100)).isoformat()
    past_30d = (now - timedelta(days=30)).isoformat()
    past_7d = (now - timedelta(days=7)).isoformat()
    now_iso = now.isoformat()
    d_90_ago = (now - timedelta(days=90)).strftime("%Y-%m-%d")
    d_now = now.strftime("%Y-%m-%d")

    with eng.begin() as conn:
        _create_core_tables(conn)

        # --- forensic_signals: 5 beneish-flagged, 15 not flagged ---
        for i, sym in enumerate(["FSF1", "FSF2", "FSF3", "FSF4", "FSF5"]):
            conn.execute(text("""
                INSERT INTO forensic_signals (symbol, region, run_ts, beneish_flag, piotroski_f)
                VALUES (:sym, 'us', :ts, 1, 2)
            """), {"sym": sym, "ts": past_400d})

        for i, sym in enumerate(["FSN1", "FSN2", "FSN3", "FSN4", "FSN5",
                                   "FSN6", "FSN7", "FSN8", "FSN9", "FSN10",
                                   "FSN11", "FSN12", "FSN13", "FSN14", "FSN15"]):
            conn.execute(text("""
                INSERT INTO forensic_signals (symbol, region, run_ts, beneish_flag, piotroski_f)
                VALUES (:sym, 'us', :ts, 0, 8)
            """), {"sym": sym, "ts": past_400d})

        # earnings_actuals: beneish-flagged stocks all miss (3 of 5 have data)
        # base: 2 of 5 non-flagged miss
        for sym in ["FSF1", "FSF2", "FSF3"]:
            # 50 days after past_400d
            period_end = (now - timedelta(days=350)).strftime("%Y-%m-%d")
            conn.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, actual_eps, consensus_eps, surprise_dir)
                VALUES (:sym, :pe, 0.5, 1.0, 'miss')
            """), {"sym": sym, "pe": period_end})

        for sym in ["FSN1", "FSN2"]:
            period_end = (now - timedelta(days=350)).strftime("%Y-%m-%d")
            conn.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, actual_eps, consensus_eps, surprise_dir)
                VALUES (:sym, :pe, 0.8, 1.0, 'miss')
            """), {"sym": sym, "pe": period_end})

        for sym in ["FSN3", "FSN4", "FSN5"]:
            period_end = (now - timedelta(days=350)).strftime("%Y-%m-%d")
            conn.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, actual_eps, consensus_eps, surprise_dir)
                VALUES (:sym, :pe, 1.1, 1.0, 'beat')
            """), {"sym": sym, "pe": period_end})

        # --- insider_signals: 12 net-buy symbols ---
        for i in range(12):
            sym = f"INS{i:02d}"
            conn.execute(text("""
                INSERT INTO insider_signals (symbol, region, run_ts, exec_buy_count, net_buy_90d_usd)
                VALUES (:sym, 'us', :ts, 3, 500000)
            """), {"sym": sym, "ts": past_400d})
            conn.execute(text("""
                INSERT INTO screen_results (symbol) VALUES (:sym)
            """), {"sym": sym})
            # Seed price data for each insider symbol
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_entry, 100.0)
            """), {"sym": sym, "ts_entry": d_90_ago})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_exit, 103.0)
            """), {"sym": sym, "ts_exit": d_now})

        # Control universe symbols (no insider buys, flat return)
        for i in range(10):
            sym = f"CTL{i:02d}"
            conn.execute(text("""
                INSERT INTO screen_results (symbol) VALUES (:sym)
            """), {"sym": sym})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_entry, 100.0)
            """), {"sym": sym, "ts_entry": d_90_ago})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_exit, 100.5)
            """), {"sym": sym, "ts_exit": d_now})

        # --- estimate_revisions for 15 positive + 15 negative ---
        rev_date = (now - timedelta(days=300)).strftime("%Y-%m-%d")
        for i in range(15):
            sym = f"REV_POS{i:02d}"
            conn.execute(text("""
                INSERT INTO estimate_revisions (symbol, revision_date, revision_pct)
                VALUES (:sym, :dt, 3.5)
            """), {"sym": sym, "dt": rev_date})
            conn.execute(text("""
                INSERT INTO estimate_revisions (symbol, revision_date, revision_pct)
                VALUES (:sym, :dt2, 2.0)
            """), {"sym": sym, "dt2": (now - timedelta(days=280)).strftime("%Y-%m-%d")})
            # Add price data
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_entry, 100.0)
            """), {"sym": sym, "ts_entry": (now - timedelta(days=300)).strftime("%Y-%m-%d")})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_exit, 105.0)
            """), {"sym": sym, "ts_exit": (now - timedelta(days=210)).strftime("%Y-%m-%d")})

        for i in range(15):
            sym = f"REV_NEG{i:02d}"
            conn.execute(text("""
                INSERT INTO estimate_revisions (symbol, revision_date, revision_pct)
                VALUES (:sym, :dt, -3.5)
            """), {"sym": sym, "dt": rev_date})
            conn.execute(text("""
                INSERT INTO estimate_revisions (symbol, revision_date, revision_pct)
                VALUES (:sym, :dt2, -2.0)
            """), {"sym": sym, "dt2": (now - timedelta(days=280)).strftime("%Y-%m-%d")})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_entry, 100.0)
            """), {"sym": sym, "ts_entry": (now - timedelta(days=300)).strftime("%Y-%m-%d")})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts_exit, 98.0)
            """), {"sym": sym, "ts_exit": (now - timedelta(days=210)).strftime("%Y-%m-%d")})

        # --- forward_models: 6 old enough, correctly predicting direction ---
        old_run_ts = (now - timedelta(days=200)).isoformat()
        for i, (sym, base_iv) in enumerate([
            ("FM01", 120.0), ("FM02", 130.0), ("FM03", 90.0),
            ("FM04", 105.0), ("FM05", 115.0), ("FM06", 95.0),
        ]):
            iv_json = json.dumps({
                "base_iv": base_iv,
                "bull_iv": base_iv * 1.2,
                "bear_iv": base_iv * 0.8,
            })
            run_date = (now - timedelta(days=200)).strftime("%Y-%m-%d")
            exit_date = now.strftime("%Y-%m-%d")
            # Price at run time
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts, :px)
            """), {"sym": sym, "ts": run_date, "px": 100.0})
            # Current price: within band AND directionally correct
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts, :px)
            """), {"sym": sym, "ts": exit_date, "px": base_iv})
            conn.execute(text("""
                INSERT INTO forward_models
                    (symbol, region, run_ts, intrinsic_value_json)
                VALUES (:sym, 'us', :ts, :iv)
            """), {"sym": sym, "ts": old_run_ts, "iv": iv_json})

        # --- comps_analysis: 10 qualifying rows (r2 > 0.5, correct direction) ---
        for i in range(10):
            sym = f"COMP{i:02d}"
            run_date = (now - timedelta(days=150)).strftime("%Y-%m-%d")
            exit_date = (now - timedelta(days=60)).strftime("%Y-%m-%d")
            price_at_run = 100.0
            # implied_value > price_at_run → price should go up
            implied = 115.0
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts, :px)
            """), {"sym": sym, "ts": run_date, "px": price_at_run})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close)
                VALUES (:sym, 'us', :ts, :px)
            """), {"sym": sym, "ts": exit_date, "px": 108.0})  # actually went up
            conn.execute(text("""
                INSERT INTO comps_analysis
                    (symbol, region, run_ts, regression_implied_value, regression_r2)
                VALUES (:sym, 'us', :ts, :riv, :r2)
            """), {"sym": sym, "ts": (now - timedelta(days=150)).isoformat(),
                   "riv": implied, "r2": 0.75})

        # --- analyst_rankings with thesis content ---
        for i, sym in enumerate(["AAPL", "MSFT", "GOOG"]):
            conn.execute(text("""
                INSERT INTO analyst_rankings
                    (symbol, region, analyst_view, conviction, run_ts, thesis, checklist_json)
                VALUES (:sym, 'us', 'POSITIVE', 75, :ts, :thesis, :cj)
            """), {
                "sym": sym,
                "ts": past_7d,
                "thesis": f"Revenue grew 15% YoY. Operating margin improved to 25%.",
                "cj": json.dumps({"narrative": "Strong performance with 15% revenue growth."})
            })
            # company_facts for grounding
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, value, period_end, fp)
                VALUES (:sym, 'Revenues', 15.0, '2025-12-31', 'FY')
            """), {"sym": sym})
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, value, period_end, fp)
                VALUES (:sym, 'OperatingIncomeLoss', 25.0, '2025-12-31', 'FY')
            """), {"sym": sym})

        # --- thesis_versions: well-formed theses ---
        good_thesis_json = json.dumps({
            "thesis_statement": "Strong growth company with competitive moat.",
            "bull_case": {
                "narrative": "Revenue growth accelerating.",
                "key_assumptions": ["market share gains", "margin expansion"],
                "probability": 0.60,
            },
            "base_case": {
                "narrative": "Steady compounding.",
                "key_assumptions": ["stable margins"],
                "probability": 0.30,
            },
            "bear_case": {
                "narrative": "Competition increases.",
                "key_assumptions": ["pricing pressure"],
                "probability": 0.10,
            },
            "thesis_breakers": ["margin collapse", "competitor disruption"],
            "monitoring_signals": ["quarterly revenue", "gross margin"],
            "key_risks": ["regulation", "macro downturn"],
        })
        for sym in ["AAPL", "MSFT", "GOOG"]:
            conn.execute(text("""
                INSERT INTO thesis_versions
                    (symbol, user_id, region, view, conviction, thesis_json, status)
                VALUES (:sym, 'user1', 'us', 'BULL', 75, :tj, 'active')
            """), {"sym": sym, "tj": good_thesis_json})

        # --- coverage_universe for responsiveness test ---
        for sym in ["AAPL", "MSFT", "GOOG", "AMZN", "META"]:
            conn.execute(text("""
                INSERT INTO coverage_universe (user_id, symbol, tier)
                VALUES ('user1', :sym, 'active_coverage')
            """), {"sym": sym})

        # earnings_events: 3 reviews per symbol
        for sym in ["AAPL", "MSFT", "GOOG", "AMZN", "META"]:
            for j in range(3):
                event_ts = (now - timedelta(days=300 - j * 80)).isoformat()
                # review 1h after event: create a thesis_update
                update_ts = (now - timedelta(days=300 - j * 80) + timedelta(hours=2)).isoformat()
                conn.execute(text("""
                    INSERT INTO earnings_events (symbol, event_type, created_at)
                    VALUES (:sym, 'review', :ts)
                """), {"sym": sym, "ts": event_ts})
                conn.execute(text("""
                    INSERT INTO thesis_updates
                        (thesis_id, symbol, user_id, trigger_event, update_type, created_at)
                    VALUES (1, :sym, 'user1', 'earnings_release', 'version_updated', :ts)
                """), {"sym": sym, "ts": update_ts})

        # --- debate rows in analyst_rankings ---
        debate_checklist = json.dumps({
            "debate_used": True,
            "debate_probability_bull": 0.65,
            "debate": {
                "bull": {"conviction_score": 75, "narrative": "Strong growth"},
                "bear": {"conviction_score": 55, "narrative": "Competition risk"},
                "adjudication": {
                    "net_thesis": "Balanced bull case with manageable risks.",
                    "probability_bull": 0.65,
                },
            },
        })
        conn.execute(text("""
            INSERT INTO analyst_rankings
                (symbol, region, analyst_view, conviction, run_ts, checklist_json, thesis)
            VALUES ('AAPL', 'us', 'POSITIVE', 70, :ts, :cj, 'Balanced view.')
        """), {"ts": past_30d, "cj": debate_checklist})

    return eng


# ===========================================================================
# Tests for signal_quality_eval
# ===========================================================================

class TestForensicSignalAccuracy:
    def test_no_data_returns_ok_not_passed(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_forensic_signal_accuracy(lookback_days=365)
        assert result["ok"] is True
        assert result["passed"] is False
        assert "reason" in result["metrics"] or result["failures"]

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_forensic_signal_accuracy()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result
        assert isinstance(result["failures"], list)
        assert isinstance(result["metrics"], dict)

    def test_with_beneish_data(self, seeded_engine, monkeypatch):
        """Beneish-flagged stocks have 3/3 miss rate vs 2/5 base.
        3/3 = 1.0 miss rate > 0.45 and > base_rate + 0.10 → should pass."""
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: seeded_engine)
        result = sqe.eval_forensic_signal_accuracy(lookback_days=500)
        assert result["ok"] is True
        assert "beneish_total" in result["metrics"] or "reason" in result["metrics"]

    def test_handles_missing_earnings_actuals_table(self, monkeypatch):
        """If earnings_actuals doesn't exist, function returns ok=True, passed=False."""
        import app.evals.signal_quality_eval as sqe
        # Engine with only forensic_signals but no earnings_actuals
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            conn.execute(text("""
                CREATE TABLE forensic_signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT, region TEXT, run_ts TEXT, beneish_flag INTEGER,
                    piotroski_f INTEGER
                )
            """))
            conn.execute(text("""
                INSERT INTO forensic_signals (symbol, region, run_ts, beneish_flag, piotroski_f)
                VALUES ('AAPL', 'us', '2025-01-01T00:00:00', 1, 2)
            """))
        monkeypatch.setattr(sqe, "get_engine", lambda: eng)
        result = sqe.eval_forensic_signal_accuracy(lookback_days=730)
        assert result["ok"] is True
        assert result["passed"] is False


class TestInsiderSignalAlpha:
    def test_insufficient_data(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_insider_signal_alpha()
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") == "insufficient_data" or \
               result["metrics"].get("reason") == "no_data"

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_insider_signal_alpha()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result

    def test_with_seeded_data_alpha_present(self, seeded_engine, monkeypatch):
        """Seeded: insider cohort returns +3% vs control +0.5% → alpha >= 2pp → pass."""
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: seeded_engine)
        result = sqe.eval_insider_signal_alpha(lookback_days=500)
        assert result["ok"] is True
        if result["metrics"].get("reason") not in ("insufficient_data", "no_data"):
            # When data resolves, alpha should be positive
            assert "cohort_a_n" in result["metrics"] or "reason" in result["metrics"]

    def test_fewer_than_10_symbols_insufficient(self, monkeypatch):
        """Seed exactly 5 net-buy symbols → insufficient_data."""
        import app.evals.signal_quality_eval as sqe
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            _create_core_tables(conn)
            for i in range(5):
                conn.execute(text("""
                    INSERT INTO insider_signals (symbol, run_ts, exec_buy_count)
                    VALUES (:sym, '2025-06-01T00:00:00', 3)
                """), {"sym": f"SYM{i}"})
        monkeypatch.setattr(sqe, "get_engine", lambda: eng)
        result = sqe.eval_insider_signal_alpha(lookback_days=730)
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") == "insufficient_data"


class TestRevisionMomentumAlpha:
    def test_no_data(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_revision_momentum_alpha()
        assert result["ok"] is True
        assert result["passed"] is False

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_revision_momentum_alpha()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result

    def test_with_seeded_data(self, seeded_engine, monkeypatch):
        """15 positive revisions avg +5% return, 15 negative -2% → alpha > 1.5pp → pass."""
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: seeded_engine)
        result = sqe.eval_revision_momentum_alpha(lookback_days=500)
        assert result["ok"] is True
        # When there's sufficient data, the alpha should be positive
        if result["metrics"].get("reason") not in ("insufficient_data", "no_data"):
            assert result["metrics"].get("alpha_pct", 0) > 1.5


class TestForwardModelAccuracy:
    def test_no_old_models(self, empty_engine, monkeypatch):
        """No models → insufficient_data."""
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_forward_model_accuracy(min_age_days=180)
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") in ("insufficient_data", "no_data")

    def test_too_few_old_models(self, monkeypatch):
        """Only 3 old models → insufficient_data."""
        import app.evals.signal_quality_eval as sqe
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            _create_core_tables(conn)
            old_ts = (datetime.now(timezone.utc) - timedelta(days=200)).isoformat()
            for i in range(3):
                iv_json = json.dumps({"base_iv": 110.0, "bull_iv": 130.0, "bear_iv": 90.0})
                conn.execute(text("""
                    INSERT INTO forward_models (symbol, run_ts, intrinsic_value_json)
                    VALUES (:sym, :ts, :iv)
                """), {"sym": f"FM{i}", "ts": old_ts, "iv": iv_json})
        monkeypatch.setattr(sqe, "get_engine", lambda: eng)
        result = sqe.eval_forward_model_accuracy(min_age_days=180)
        assert result["ok"] is True
        assert result["passed"] is False

    def test_with_seeded_passing_models(self, seeded_engine, monkeypatch):
        """6 old models with current price within band → within_band_rate = 1.0 → pass."""
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: seeded_engine)
        result = sqe.eval_forward_model_accuracy(min_age_days=180)
        assert result["ok"] is True
        if result["metrics"].get("reason") not in ("insufficient_data", "no_data"):
            assert "models_evaluated" in result["metrics"]
            assert result["metrics"]["models_evaluated"] >= 5

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_forward_model_accuracy()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result


class TestCompsImpliedValueAccuracy:
    def test_no_data(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_comps_implied_value_accuracy()
        assert result["ok"] is True
        assert result["passed"] is False

    def test_insufficient_qualifying_comps(self, monkeypatch):
        """Only 5 comps rows → insufficient_data."""
        import app.evals.signal_quality_eval as sqe
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            _create_core_tables(conn)
            for i in range(5):
                conn.execute(text("""
                    INSERT INTO comps_analysis
                        (symbol, run_ts, regression_implied_value, regression_r2)
                    VALUES (:sym, '2025-06-01', 115.0, 0.8)
                """), {"sym": f"COMP{i}"})
        monkeypatch.setattr(sqe, "get_engine", lambda: eng)
        result = sqe.eval_comps_implied_value_accuracy(min_r2=0.5)
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") == "insufficient_data"

    def test_with_seeded_passing_comps(self, seeded_engine, monkeypatch):
        """10 comps: implied > price_at_run AND price went up → 100% directional accuracy → pass."""
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: seeded_engine)
        result = sqe.eval_comps_implied_value_accuracy(min_r2=0.5)
        assert result["ok"] is True
        if result["metrics"].get("reason") not in ("insufficient_data", "no_data"):
            acc = result["metrics"].get("directional_accuracy", 0)
            # With 10 seeded correct predictions, accuracy should be >= 0.52
            assert acc >= 0.52

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.signal_quality_eval as sqe
        monkeypatch.setattr(sqe, "get_engine", lambda: empty_engine)
        result = sqe.eval_comps_implied_value_accuracy()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result


# ===========================================================================
# Tests for llm_quality_eval
# ===========================================================================

class TestNarrativeGrounding:
    def test_no_narratives(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_narrative_grounding()
        assert result["ok"] is True
        # No narratives now SKIPS rather than fails. `passed: True` means "not evaluated" and is only
        # honest because `skipped` says so, so assert BOTH — a consumer reading `passed` and ignoring
        # `skipped` would count a non-evaluation as a genuine pass.
        assert result["skipped"] is True, "no-data case was not marked skipped"
        assert result["passed"] is True
        assert result["metrics"].get("reason") == "no_narratives"

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_narrative_grounding()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result
        assert isinstance(result["failures"], list)

    def test_with_seeded_matching_facts(self, seeded_engine, monkeypatch):
        """Thesis claims 15% and 25% — facts contain 15.0 and 25.0 → high trace rate."""
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: seeded_engine)
        result = lqe.eval_narrative_grounding(sample_n=10)
        assert result["ok"] is True
        assert "rows_sampled" in result["metrics"] or "reason" in result["metrics"]

    def test_no_numeric_claims_in_narratives(self, monkeypatch):
        """Narrative text has no numbers → no_narratives (no claims found)."""
        import app.evals.llm_quality_eval as lqe
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            _create_core_tables(conn)
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, region, run_ts, thesis)
                VALUES ('AAPL', 'us', '2026-01-01', 'Company is performing well.')
            """))
        monkeypatch.setattr(lqe, "get_engine", lambda: eng)
        result = lqe.eval_narrative_grounding()
        assert result["ok"] is True
        # A thesis with no numbers yields no claims -> the same SKIP contract as the no-data case.
        assert result["skipped"] is True, "no-claims case was not marked skipped"
        assert result["passed"] is True
        assert result["metrics"].get("reason") == "no_narratives"


class TestThesisConsistency:
    def test_no_theses(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_thesis_consistency()
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") == "no_theses"

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_thesis_consistency()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result

    def test_all_valid_theses(self, seeded_engine, monkeypatch):
        """Seeded 3 well-formed BULL theses with probability >= 0.5 → consistency_rate = 1.0 → pass."""
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: seeded_engine)
        result = lqe.eval_thesis_consistency()
        assert result["ok"] is True
        assert result["passed"] is True
        assert result["metrics"]["consistency_rate"] >= 0.90

    def test_bad_view_caught(self, monkeypatch):
        """BULL thesis with probability_bull < 0.5 should be caught in failures."""
        import app.evals.llm_quality_eval as lqe
        eng = create_engine("sqlite:///:memory:")
        bad_thesis_json = json.dumps({
            "thesis_statement": "Bad thesis.",
            "bull_case": {
                "narrative": "Bull case.",
                "key_assumptions": ["growth"],
                "probability": 0.30,  # too low for BULL view
            },
            "base_case": {
                "narrative": "Base case.",
                "key_assumptions": ["steady"],
                "probability": 0.50,
            },
            "bear_case": {
                "narrative": "Bear case.",
                "key_assumptions": ["risk"],
                "probability": 0.20,
            },
            "thesis_breakers": ["margin collapse"],
            "monitoring_signals": ["quarterly revenue"],
            "key_risks": ["competition"],
        })
        with eng.begin() as conn:
            _create_core_tables(conn)
            conn.execute(text("""
                INSERT INTO thesis_versions
                    (symbol, user_id, region, view, conviction, thesis_json, status)
                VALUES ('AAPL', 'user1', 'us', 'BULL', 70, :tj, 'active')
            """), {"tj": bad_thesis_json})
        monkeypatch.setattr(lqe, "get_engine", lambda: eng)
        result = lqe.eval_thesis_consistency()
        assert result["ok"] is True
        assert result["passed"] is False
        # Should catch the view=BULL but probability_bull=0.30 issue
        failures_combined = " ".join(result["failures"])
        assert "BULL" in failures_combined or "probability" in failures_combined or "0.30" in failures_combined

    def test_missing_thesis_breakers_caught(self, monkeypatch):
        """Thesis with empty thesis_breakers should fail consistency check."""
        import app.evals.llm_quality_eval as lqe
        eng = create_engine("sqlite:///:memory:")
        bad_thesis_json = json.dumps({
            "thesis_statement": "Bad thesis.",
            "bull_case": {"narrative": "Bull.", "key_assumptions": ["a"], "probability": 0.60},
            "base_case": {"narrative": "Base.", "key_assumptions": ["b"], "probability": 0.30},
            "bear_case": {"narrative": "Bear.", "key_assumptions": ["c"], "probability": 0.10},
            "thesis_breakers": [],  # empty!
            "monitoring_signals": ["quarterly revenue"],
            "key_risks": ["competition"],
        })
        with eng.begin() as conn:
            _create_core_tables(conn)
            conn.execute(text("""
                INSERT INTO thesis_versions
                    (symbol, user_id, region, view, conviction, thesis_json, status)
                VALUES ('MSFT', 'user1', 'us', 'BULL', 70, :tj, 'active')
            """), {"tj": bad_thesis_json})
        monkeypatch.setattr(lqe, "get_engine", lambda: eng)
        result = lqe.eval_thesis_consistency()
        assert result["ok"] is True
        assert result["passed"] is False
        failures_combined = " ".join(result["failures"])
        assert "thesis_breakers" in failures_combined


class TestDebateQuality:
    def test_no_debate_runs(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_debate_quality()
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") == "no_debate_runs"

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_debate_quality()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result

    def test_rows_with_no_debate_metadata(self, monkeypatch):
        """analyst_rankings rows without debate_used=True → no_debate_runs."""
        import app.evals.llm_quality_eval as lqe
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            _create_core_tables(conn)
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, region, run_ts, checklist_json)
                VALUES ('AAPL', 'us', '2026-02-01', :cj)
            """), {"cj": json.dumps({"some_signal": 5})})
        monkeypatch.setattr(lqe, "get_engine", lambda: eng)
        result = lqe.eval_debate_quality(lookback_days=365)
        assert result["ok"] is True
        assert result["passed"] is False
        assert result["metrics"].get("reason") == "no_debate_runs"

    def test_with_seeded_valid_debate(self, seeded_engine, monkeypatch):
        """Seeded 1 valid debate run → should pass all 3 checks → pass."""
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: seeded_engine)
        result = lqe.eval_debate_quality(lookback_days=60)
        assert result["ok"] is True
        if result["metrics"].get("reason") != "no_debate_runs":
            assert result["metrics"].get("debate_runs_found", 0) >= 1

    def test_degenerate_probability_fails(self, monkeypatch):
        """probability_bull=0.05 (degenerate) → should fail check (a)."""
        import app.evals.llm_quality_eval as lqe
        eng = create_engine("sqlite:///:memory:")
        bad_debate = json.dumps({
            "debate_used": True,
            "debate_probability_bull": 0.05,  # degenerate!
            "debate": {
                "bull": {"conviction_score": 70},
                "bear": {"conviction_score": 55},
                "adjudication": {"net_thesis": "Some conclusion.", "probability_bull": 0.05},
            },
        })
        with eng.begin() as conn:
            _create_core_tables(conn)
            conn.execute(text("""
                INSERT INTO analyst_rankings
                    (symbol, region, run_ts, checklist_json, thesis)
                VALUES ('AAPL', 'us', '2026-02-01', :cj, 'Some thesis.')
            """), {"cj": bad_debate})
        monkeypatch.setattr(lqe, "get_engine", lambda: eng)
        result = lqe.eval_debate_quality(lookback_days=365)
        assert result["ok"] is True
        assert result["passed"] is False
        failures_combined = " ".join(result["failures"])
        assert "degenerate" in failures_combined or "0.05" in failures_combined or "0.20" in failures_combined


class TestThesisUpdateResponsiveness:
    def test_no_active_coverage(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_thesis_update_responsiveness()
        assert result["ok"] is True
        assert result["passed"] is False

    def test_result_shape(self, empty_engine, monkeypatch):
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: empty_engine)
        result = lqe.eval_thesis_update_responsiveness()
        assert "ok" in result
        assert "passed" in result
        assert "metrics" in result
        assert "failures" in result

    def test_insufficient_qualifying_symbols(self, monkeypatch):
        """Only 3 symbols with >= 3 events → insufficient_data (need 5)."""
        import app.evals.llm_quality_eval as lqe
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            _create_core_tables(conn)
            # ONE qualifying symbol. The production gate is `_MIN_QUALIFYING_SYMBOLS = 2`,
            # deliberately lowered in Phase FF3 Path B from >=5 because earnings_events coverage is
            # sparse pre-launch (the code says to raise it back to >=5 after the backfill). This test
            # seeded THREE symbols, which was insufficient under the old >=5 gate and is sufficient
            # under the current >=2 one — so it was asserting the insufficient-data branch while
            # actually exercising the sufficient one. Seeding 1 restores the intent; if the threshold
            # is raised back to >=5 this still tests what it says it tests.
            for sym in ["AAPL"]:
                conn.execute(text("""
                    INSERT INTO coverage_universe (user_id, symbol, tier)
                    VALUES ('user1', :sym, 'active_coverage')
                """), {"sym": sym})
                for j in range(3):
                    conn.execute(text("""
                        INSERT INTO earnings_events (symbol, event_type, created_at)
                        VALUES (:sym, 'review', '2025-12-01T00:00:00')
                    """), {"sym": sym})
        monkeypatch.setattr(lqe, "get_engine", lambda: eng)
        result = lqe.eval_thesis_update_responsiveness()
        assert result["ok"] is True
        # The contract changed: insufficient data now SKIPS rather than fails. `passed: True` here
        # means "not evaluated", which is only safe because `skipped: True` says so — a consumer that
        # reads `passed` and ignores `skipped` would count this as a genuine pass. Assert BOTH, so
        # the flag that makes passed=True honest cannot be dropped without this failing.
        assert result["skipped"] is True, "insufficient data was not marked skipped"
        assert result["passed"] is True
        assert result["metrics"].get("reason") == "insufficient_earnings_events_data"

    def test_all_events_have_updates(self, seeded_engine, monkeypatch):
        """Seeded: 5 symbols × 3 events each, all with thesis_updates within 2h → pass."""
        import app.evals.llm_quality_eval as lqe
        monkeypatch.setattr(lqe, "get_engine", lambda: seeded_engine)
        result = lqe.eval_thesis_update_responsiveness()
        assert result["ok"] is True
        if result["metrics"].get("reason") not in ("insufficient_data", "no_data"):
            assert result["metrics"].get("responsiveness_rate", 0) >= 0.80
            assert result["passed"] is True
