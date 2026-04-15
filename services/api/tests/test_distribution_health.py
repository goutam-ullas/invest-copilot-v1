"""Tests for statistical health of analyst output distributions.

Seeds a test SQLite DB with synthetic analyst_rankings data and verifies
that evaluation functions correctly detect healthy vs unhealthy distributions.
"""
from __future__ import annotations

import math
import logging
from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations

log = logging.getLogger(__name__)

pytestmark = pytest.mark.eval


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # analyst_rankings is not created by standard migrations — create manually
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                analyst_view TEXT,
                conviction INTEGER,
                sector TEXT,
                run_ts TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.commit()
    return eng


# ---------------------------------------------------------------------------
# Reusable evaluation helpers
# ---------------------------------------------------------------------------

def _compute_view_distribution(conn, region: str) -> dict[str, float]:
    """Query view counts and return percentage distribution.

    Returns dict like {"POSITIVE": 0.25, "NEUTRAL": 0.40, "NEGATIVE": 0.35}.
    """
    rows = conn.execute(text("""
        SELECT analyst_view, COUNT(*) AS cnt
        FROM analyst_rankings
        WHERE region = :region
        GROUP BY analyst_view
    """), {"region": region}).fetchall()

    total = sum(r.cnt for r in rows)
    if total == 0:
        return {}
    return {r.analyst_view: r.cnt / total for r in rows}


def _compute_conviction_stats(conn, region: str) -> dict[str, float]:
    """Compute mean and standard deviation of conviction scores.

    Returns dict with keys 'mean' and 'std_dev'.
    """
    rows = conn.execute(text("""
        SELECT conviction
        FROM analyst_rankings
        WHERE region = :region AND conviction IS NOT NULL
    """), {"region": region}).fetchall()

    values = [r.conviction for r in rows]
    if not values:
        return {"mean": 0.0, "std_dev": 0.0}

    n = len(values)
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / n
    std_dev = math.sqrt(variance)
    return {"mean": mean, "std_dev": std_dev}


def _compute_sector_positive_rates(conn, region: str) -> dict[str, float]:
    """Compute each sector's share of all POSITIVE calls.

    Returns dict like {"Technology": 0.60, "Health Care": 0.20, ...}.
    """
    rows = conn.execute(text("""
        SELECT sector, COUNT(*) AS cnt
        FROM analyst_rankings
        WHERE region = :region AND analyst_view = 'POSITIVE'
        GROUP BY sector
    """), {"region": region}).fetchall()

    total = sum(r.cnt for r in rows)
    if total == 0:
        return {}
    return {r.sector: r.cnt / total for r in rows}


def _compute_staleness(conn, region: str, threshold_days: int = 14) -> float:
    """Return fraction of rows with run_ts older than threshold_days.

    Returns float 0.0-1.0 representing the stale fraction.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=threshold_days)).isoformat()
    row = conn.execute(text("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN run_ts < :cutoff THEN 1 ELSE 0 END) AS stale
        FROM analyst_rankings
        WHERE region = :region AND run_ts IS NOT NULL
    """), {"region": region, "cutoff": cutoff}).fetchone()

    if not row or row.total == 0:
        return 0.0
    return row.stale / row.total


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------

def _seed_rows(conn, rows: list[dict]) -> None:
    """Insert analyst_rankings rows from a list of dicts."""
    for r in rows:
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, sector, run_ts)
            VALUES (:symbol, :region, :analyst_view, :conviction, :sector, :run_ts)
        """), r)
    conn.commit()


def _make_symbol(i: int) -> str:
    """Generate a unique symbol name for synthetic data."""
    return f"SYM{i:04d}"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestViewDistribution:
    """Verify view distribution evaluation detects healthy and unhealthy splits."""

    def test_view_distribution_healthy(self, db_engine):
        """Seed 25% POSITIVE, 40% NEUTRAL, 35% NEGATIVE — should pass health check."""
        now = datetime.now(timezone.utc).isoformat()
        rows = []
        # 25 POSITIVE, 40 NEUTRAL, 35 NEGATIVE = 100 total
        for i in range(25):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "POSITIVE", "conviction": 70,
                         "sector": "Technology", "run_ts": now})
        for i in range(25, 65):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEUTRAL", "conviction": 55,
                         "sector": "Technology", "run_ts": now})
        for i in range(65, 100):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEGATIVE", "conviction": 60,
                         "sector": "Technology", "run_ts": now})

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            dist = _compute_view_distribution(conn, "us")

        assert 0.15 <= dist["POSITIVE"] <= 0.35, f"POSITIVE {dist['POSITIVE']:.0%} out of range"
        assert 0.30 <= dist["NEUTRAL"] <= 0.50, f"NEUTRAL {dist['NEUTRAL']:.0%} out of range"
        assert 0.25 <= dist["NEGATIVE"] <= 0.45, f"NEGATIVE {dist['NEGATIVE']:.0%} out of range"

    def test_view_distribution_detects_neutral_pileup(self, db_engine):
        """Seed 85% NEUTRAL — should be flagged as unhealthy pileup."""
        now = datetime.now(timezone.utc).isoformat()
        rows = []
        for i in range(10):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "POSITIVE", "conviction": 65,
                         "sector": "Technology", "run_ts": now})
        for i in range(10, 95):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEUTRAL", "conviction": 50,
                         "sector": "Technology", "run_ts": now})
        for i in range(95, 100):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEGATIVE", "conviction": 55,
                         "sector": "Technology", "run_ts": now})

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            dist = _compute_view_distribution(conn, "us")

        # NEUTRAL pileup: >50% means the system is hedging too much
        assert dist["NEUTRAL"] > 0.50, f"Expected NEUTRAL pileup but got {dist['NEUTRAL']:.0%}"


class TestConvictionSpread:
    """Verify conviction spread evaluation detects healthy variance vs clustering."""

    def test_conviction_spread_healthy(self, db_engine):
        """Seed convictions spread from 40 to 95 — std_dev should be >10."""
        now = datetime.now(timezone.utc).isoformat()
        rows = []
        for i in range(50):
            conviction = 40 + int((95 - 40) * i / 49)  # linear spread 40..95
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEUTRAL", "conviction": conviction,
                         "sector": "Technology", "run_ts": now})

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            stats = _compute_conviction_stats(conn, "us")

        assert stats["std_dev"] > 10, f"Expected healthy spread but std_dev={stats['std_dev']:.1f}"

    def test_conviction_spread_detects_clustering(self, db_engine):
        """Seed all convictions at 50 — std_dev should be <5."""
        now = datetime.now(timezone.utc).isoformat()
        rows = []
        for i in range(50):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEUTRAL", "conviction": 50,
                         "sector": "Technology", "run_ts": now})

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            stats = _compute_conviction_stats(conn, "us")

        assert stats["std_dev"] < 5, f"Expected clustering but std_dev={stats['std_dev']:.1f}"


class TestSectorBalance:
    """Verify sector balance evaluation detects even distribution vs bias."""

    def test_sector_balance_no_single_sector_dominates(self, db_engine):
        """Seed POSITIVE views evenly across 5 sectors — no sector >50%."""
        now = datetime.now(timezone.utc).isoformat()
        sectors = ["Technology", "Health Care", "Financials", "Energy", "Consumer Discretionary"]
        rows = []
        idx = 0
        for sector in sectors:
            for _ in range(4):  # 4 POSITIVE per sector = 20 total
                rows.append({"symbol": _make_symbol(idx), "region": "us",
                             "analyst_view": "POSITIVE", "conviction": 75,
                             "sector": sector, "run_ts": now})
                idx += 1

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            rates = _compute_sector_positive_rates(conn, "us")

        for sector, share in rates.items():
            assert share <= 0.50, f"{sector} has {share:.0%} of POSITIVE calls — exceeds 50% cap"

    def test_sector_balance_detects_sector_bias(self, db_engine):
        """Seed 20 POSITIVE in Technology, 5 spread across others — Technology >50%."""
        now = datetime.now(timezone.utc).isoformat()
        rows = []
        idx = 0
        # 20 POSITIVE in Technology
        for _ in range(20):
            rows.append({"symbol": _make_symbol(idx), "region": "us",
                         "analyst_view": "POSITIVE", "conviction": 80,
                         "sector": "Technology", "run_ts": now})
            idx += 1
        # 5 POSITIVE spread across other sectors
        other_sectors = ["Health Care", "Financials", "Energy", "Consumer Discretionary", "Utilities"]
        for sector in other_sectors:
            rows.append({"symbol": _make_symbol(idx), "region": "us",
                         "analyst_view": "POSITIVE", "conviction": 70,
                         "sector": sector, "run_ts": now})
            idx += 1

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            rates = _compute_sector_positive_rates(conn, "us")

        assert rates["Technology"] > 0.50, (
            f"Expected Technology bias but share is {rates['Technology']:.0%}"
        )


class TestStaleness:
    """Verify staleness evaluation detects fresh vs outdated data."""

    def test_staleness_check_fresh_data(self, db_engine):
        """Seed rows with run_ts within 24 hours — 0% stale."""
        recent = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()
        rows = []
        for i in range(10):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEUTRAL", "conviction": 60,
                         "sector": "Technology", "run_ts": recent})

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            stale_frac = _compute_staleness(conn, "us", threshold_days=14)

        assert stale_frac == 0.0, f"Expected 0% stale but got {stale_frac:.0%}"

    def test_staleness_check_detects_stale(self, db_engine):
        """Seed rows with run_ts 30 days ago — 100% stale."""
        old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        rows = []
        for i in range(10):
            rows.append({"symbol": _make_symbol(i), "region": "us",
                         "analyst_view": "NEUTRAL", "conviction": 60,
                         "sector": "Technology", "run_ts": old})

        with db_engine.connect() as conn:
            _seed_rows(conn, rows)
            stale_frac = _compute_staleness(conn, "us", threshold_days=14)

        assert stale_frac == 1.0, f"Expected 100% stale but got {stale_frac:.0%}"
