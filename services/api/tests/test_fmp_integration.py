# tests/test_fmp_integration.py
"""Tests for FMP integration and consensus engine FMP path."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.integrations.fmp import (
    get_analyst_estimates,
    get_price_target_consensus,
    get_analyst_recommendations,
    get_upgrades_downgrades_consensus,
)
from app.engines.consensus_engine import (
    _fetch_and_store_fmp,
    fetch_consensus_signals,
    compute_revision_momentum,
    compute_beat_streak,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# --- FMP integration module ---


class TestFMPIntegration:
    def test_get_analyst_estimates_no_key(self, monkeypatch):
        monkeypatch.setattr("app.integrations.fmp.settings", type("S", (), {"FMP_API_KEY": ""})())
        result = get_analyst_estimates("AAPL")
        assert result is None

    def test_get_price_target_consensus_no_key(self, monkeypatch):
        monkeypatch.setattr("app.integrations.fmp.settings", type("S", (), {"FMP_API_KEY": ""})())
        result = get_price_target_consensus("AAPL")
        assert result is None

    def test_get_analyst_recommendations_no_key(self, monkeypatch):
        monkeypatch.setattr("app.integrations.fmp.settings", type("S", (), {"FMP_API_KEY": ""})())
        result = get_analyst_recommendations("AAPL")
        assert result is None


# --- FMP → consensus engine path ---


class TestConsensusFMP:
    def test_fetch_and_store_fmp_mock(self, db_engine, monkeypatch):
        """Test FMP estimate data flows into consensus_estimates table."""
        mock_estimates = [
            {
                "symbol": "AAPL",
                "date": "2026-09-27",
                "epsAvg": 8.48,
                "epsHigh": 8.91,
                "epsLow": 7.83,
                "revenueAvg": 464_000_000_000,
                "numAnalystsEps": 32,
                "numAnalystsRevenue": 32,
            },
            {
                "symbol": "AAPL",
                "date": "2027-09-27",
                "epsAvg": 9.31,
                "epsHigh": 9.92,
                "epsLow": 8.41,
                "revenueAvg": 495_000_000_000,
                "numAnalystsEps": 31,
                "numAnalystsRevenue": 31,
            },
        ]
        monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_analyst_estimates", lambda *a, **kw: mock_estimates)
        monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_earnings_surprises", lambda *a, **kw: [])
        monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)

        with db_engine.connect() as conn:
            ok = _fetch_and_store_fmp("AAPL", conn)
            conn.commit()

        assert ok is True

        # Verify data persisted
        with db_engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT eps_est_mean, rev_est_mean, num_analysts FROM consensus_estimates WHERE symbol = 'AAPL' ORDER BY period_end ASC"
            )).fetchall()
        assert len(rows) == 2
        assert rows[0][0] == pytest.approx(8.48)
        assert rows[0][1] == pytest.approx(464_000_000_000)
        assert rows[0][2] == 32

    def test_fetch_and_store_fmp_empty(self, db_engine, monkeypatch):
        """Returns False when FMP returns no data."""
        monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_analyst_estimates", lambda *a, **kw: None)
        monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_earnings_surprises", lambda *a, **kw: [])
        monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)

        with db_engine.connect() as conn:
            ok = _fetch_and_store_fmp("AAPL", conn)
        assert ok is False

    def test_fetch_consensus_signals_with_fmp_data(self, db_engine, monkeypatch):
        """fetch_consensus_signals returns FMP-populated data."""
        monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: {
            "targetConsensus": 250.0, "targetHigh": 300.0, "targetLow": 200.0
        })
        monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda sym: None)

        # Seed consensus_estimates
        with db_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO consensus_estimates (symbol, region, period_type, period_end, eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                VALUES ('AAPL', 'us', 'annual', '2027-09-27', 9.31, 9.92, 8.41, 495000000000, 31, '2026-03-22T00:00:00')
            """))
            conn.commit()

        result = fetch_consensus_signals("AAPL")
        assert result is not None
        assert result["ntm_eps_est"] == pytest.approx(9.31)
        assert result["ntm_rev_est"] == pytest.approx(495_000_000_000)
        assert result["sell_side_pt_mean"] == pytest.approx(250.0)
        assert result["sell_side_pt_high"] == pytest.approx(300.0)
        assert result["sell_side_pt_low"] == pytest.approx(200.0)
        assert result["sell_side_dispersion"] == pytest.approx(0.4, rel=0.01)

    def test_sell_side_dispersion_none_when_missing(self, db_engine, monkeypatch):
        """Dispersion is None when price target data is missing."""
        monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: None)
        monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda sym: None)

        with db_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO consensus_estimates (symbol, region, period_type, period_end, eps_est_mean, num_analysts, fetched_at)
                VALUES ('MSFT', 'us', 'annual', '2027-06-30', 14.50, 40, '2026-03-22T00:00:00')
            """))
            conn.commit()

        result = fetch_consensus_signals("MSFT")
        assert result is not None
        assert result["sell_side_pt_mean"] is None
        assert result["sell_side_dispersion"] is None

    def test_revision_tracking(self, db_engine, monkeypatch):
        """Test that revision momentum works after FMP data refresh."""
        monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
        today = datetime.now(tz=timezone.utc).date()
        fetched_at = (today - timedelta(days=20)).isoformat() + "T00:00:00"
        first_revision = (today - timedelta(days=10)).isoformat()
        second_revision = (today - timedelta(days=5)).isoformat()

        # Seed initial estimate
        with db_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO consensus_estimates (symbol, region, period_type, period_end, eps_est_mean, num_analysts, fetched_at)
                VALUES ('AAPL', 'us', 'annual', '2027-09-27', 9.00, 30, :fetched_at)
            """), {"fetched_at": fetched_at})
            # Seed 2 revisions (minimum required for momentum)
            conn.execute(text("""
                INSERT INTO estimate_revisions (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
                VALUES ('AAPL', '2027-09-27', :revision_date, 8.80, 9.00, 2.27, 'up')
            """), {"revision_date": first_revision})
            conn.execute(text("""
                INSERT INTO estimate_revisions (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
                VALUES ('AAPL', '2027-09-27', :revision_date, 9.00, 9.31, 3.44, 'up')
            """), {"revision_date": second_revision})
            conn.commit()

        with db_engine.connect() as conn:
            rev = compute_revision_momentum("AAPL", conn)
        assert rev is not None
        assert rev > 0  # positive revision momentum (2.27 + 3.44 = 5.71)


# ---------------------------------------------------------------------------
# F2 — resolve_market_cap resolver chain
# ---------------------------------------------------------------------------

def test_f2_resolve_market_cap_uses_primary_when_present():
    """When upstream extraction (FMP profile) returned a positive value,
    the resolver returns it unchanged — no extra API call."""
    from app.engines.screener import resolve_market_cap
    out = resolve_market_cap("AAPL", primary=3_500_000_000_000)
    assert out == 3_500_000_000_000


def test_f2_resolve_market_cap_falls_back_to_key_metrics(monkeypatch):
    """Primary is None → resolver hits FMP key-metrics. This is the MSFT
    case: profile mktCap was null but key-metrics carries the value."""
    from app.engines import screener as screener_mod
    # Monkeypatch the FMP integration's get_market_cap_from_key_metrics.
    import app.integrations.fmp as fmp_mod
    monkeypatch.setattr(fmp_mod, "get_market_cap_from_key_metrics", lambda sym: 3_100_000_000_000.0)
    out = screener_mod.resolve_market_cap("MSFT", primary=None)
    assert out == 3_100_000_000_000.0


def test_f2_resolve_market_cap_computes_from_price_x_shares(monkeypatch):
    """Both FMP paths fail → fall through to price × shares_outstanding."""
    from app.engines import screener as screener_mod
    import app.integrations.fmp as fmp_mod
    monkeypatch.setattr(fmp_mod, "get_market_cap_from_key_metrics", lambda sym: None)
    out = screener_mod.resolve_market_cap(
        "ZZZ", primary=None, price=100.0, shares_outstanding=1_000_000_000
    )
    assert out == 100_000_000_000


def test_f2_resolve_market_cap_returns_none_when_all_paths_fail(monkeypatch):
    """All resolvers exhausted → None (caller writes NULL with a warning)."""
    from app.engines import screener as screener_mod
    import app.integrations.fmp as fmp_mod
    monkeypatch.setattr(fmp_mod, "get_market_cap_from_key_metrics", lambda sym: None)
    out = screener_mod.resolve_market_cap("UNKNOWN", primary=None)
    assert out is None
