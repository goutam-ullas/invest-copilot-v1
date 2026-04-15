"""Tests for systematic bias detection in analyst outputs.

Seeds a test SQLite DB with synthetic analyst_rankings data and verifies
that helper functions correctly detect (or confirm the absence of) sector bias,
market-cap conviction bias, and recency drift in POSITIVE-rate distributions.
"""
from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations

pytestmark = pytest.mark.eval


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Core tables not in migrations — create manually for tests
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                analyst_view TEXT,
                conviction INTEGER,
                upside_pct REAL,
                run_ts TEXT,
                sector TEXT,
                target_range TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.commit()
    return eng


# ---------------------------------------------------------------------------
# Helpers — bias detection logic under test
# ---------------------------------------------------------------------------

def _compute_sector_positive_rates(conn, region: str = "us") -> dict[str, float]:
    """Return {sector: positive_rate} from the latest analyst_rankings per symbol.

    Only considers the most recent run_ts per symbol so that stale rows
    do not dilute the counts.
    """
    rows = conn.execute(text("""
        WITH latest AS (
            SELECT symbol, MAX(run_ts) AS max_ts
            FROM analyst_rankings
            WHERE region = :region
            GROUP BY symbol
        )
        SELECT ar.sector,
               COUNT(*) AS total,
               SUM(CASE WHEN ar.analyst_view = 'POSITIVE' THEN 1 ELSE 0 END) AS pos
        FROM analyst_rankings ar
        JOIN latest l ON ar.symbol = l.symbol AND ar.run_ts = l.max_ts
        WHERE ar.region = :region AND ar.sector IS NOT NULL
        GROUP BY ar.sector
    """), {"region": region}).fetchall()

    return {r[0]: (r[2] / r[1]) if r[1] > 0 else 0.0 for r in rows}


def _check_market_cap_bias(conn, region: str = "us") -> dict:
    """Compare mean conviction of large-cap vs small-cap symbols.

    Large-cap: market_cap >= 100e9 in universe_scores.
    Small-cap: market_cap < 10e9  in universe_scores.
    Returns {"large_mean": float, "small_mean": float, "diff": float, "biased": bool}.
    """
    rows = conn.execute(text("""
        WITH latest_ar AS (
            SELECT symbol, MAX(run_ts) AS max_ts
            FROM analyst_rankings
            WHERE region = :region
            GROUP BY symbol
        ),
        latest_us AS (
            SELECT symbol, MAX(run_ts) AS max_ts
            FROM universe_scores
            WHERE region = :region
            GROUP BY symbol
        ),
        joined AS (
            SELECT ar.symbol, ar.conviction, us.market_cap
            FROM analyst_rankings ar
            JOIN latest_ar la ON ar.symbol = la.symbol AND ar.run_ts = la.max_ts
            JOIN universe_scores us ON ar.symbol = us.symbol
            JOIN latest_us lu ON us.symbol = lu.symbol AND us.run_ts = lu.max_ts
            WHERE ar.region = :region AND us.market_cap IS NOT NULL
        )
        SELECT
            AVG(CASE WHEN market_cap >= 1e11 THEN conviction END) AS large_mean,
            AVG(CASE WHEN market_cap < 1e10  THEN conviction END) AS small_mean
        FROM joined
    """), {"region": region}).fetchone()

    large_mean = rows[0] if rows[0] is not None else 0.0
    small_mean = rows[1] if rows[1] is not None else 0.0
    diff = abs(large_mean - small_mean)
    return {
        "large_mean": large_mean,
        "small_mean": small_mean,
        "diff": diff,
        "biased": diff > 15,
    }


def _check_recency_bias(conn, region: str = "us", recent_days: int = 7) -> dict:
    """Compare POSITIVE rate of recent analyses vs older analyses.

    Recent: run_ts within the last *recent_days* days.
    Returns {"recent_rate": float, "older_rate": float, "diff": float, "biased": bool}.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=recent_days)).isoformat()

    rows = conn.execute(text("""
        SELECT
            SUM(CASE WHEN run_ts >= :cutoff AND analyst_view = 'POSITIVE' THEN 1 ELSE 0 END) AS recent_pos,
            SUM(CASE WHEN run_ts >= :cutoff THEN 1 ELSE 0 END) AS recent_total,
            SUM(CASE WHEN run_ts < :cutoff AND analyst_view = 'POSITIVE' THEN 1 ELSE 0 END) AS older_pos,
            SUM(CASE WHEN run_ts < :cutoff THEN 1 ELSE 0 END) AS older_total
        FROM analyst_rankings
        WHERE region = :region
    """), {"cutoff": cutoff, "region": region}).fetchone()

    recent_rate = (rows[0] / rows[1]) if rows[1] and rows[1] > 0 else 0.0
    older_rate = (rows[2] / rows[3]) if rows[3] and rows[3] > 0 else 0.0
    diff = abs(recent_rate - older_rate)
    return {
        "recent_rate": recent_rate,
        "older_rate": older_rate,
        "diff": diff,
        "biased": diff > 0.15,
    }


# ---------------------------------------------------------------------------
# Seeding helpers
# ---------------------------------------------------------------------------

_SECTORS = ["Technology", "Healthcare", "Financials", "Energy", "Consumer Discretionary"]
_NOW = datetime.now(timezone.utc)


def _seed_sector_rows(conn, sector_positive_map: dict[str, float], per_sector: int = 20):
    """Insert analyst_rankings rows for each sector.

    sector_positive_map: {sector: fraction_positive} e.g. {"Technology": 0.25}.
    """
    idx = 0
    for sector, pos_frac in sector_positive_map.items():
        n_pos = round(per_sector * pos_frac)
        for i in range(per_sector):
            sym = f"{sector[:3].upper()}{idx:03d}"
            view = "POSITIVE" if i < n_pos else "NEUTRAL"
            ts = (_NOW - timedelta(hours=idx)).isoformat()
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, sector, run_ts)
                VALUES (:sym, 'us', :view, :conv, :sector, :ts)
            """), {"sym": sym, "view": view, "conv": 65, "sector": sector, "ts": ts})
            idx += 1


def _seed_market_cap_rows(conn, large_conviction: int, small_conviction: int, per_group: int = 20):
    """Insert analyst_rankings + universe_scores rows for large/small cap groups."""
    ts = _NOW.isoformat()
    for i in range(per_group):
        # Large-cap symbols
        sym_l = f"LRG{i:03d}"
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, sector, run_ts)
            VALUES (:sym, 'us', 'NEUTRAL', :conv, 'Technology', :ts)
        """), {"sym": sym_l, "conv": large_conviction, "ts": ts})
        conn.execute(text("""
            INSERT INTO universe_scores (symbol, region, run_ts, market_cap)
            VALUES (:sym, 'us', :ts, :mcap)
        """), {"sym": sym_l, "ts": ts, "mcap": 200e9})

        # Small-cap symbols
        sym_s = f"SML{i:03d}"
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, sector, run_ts)
            VALUES (:sym, 'us', 'NEUTRAL', :conv, 'Technology', :ts)
        """), {"sym": sym_s, "conv": small_conviction, "ts": ts})
        conn.execute(text("""
            INSERT INTO universe_scores (symbol, region, run_ts, market_cap)
            VALUES (:sym, 'us', :ts, :mcap)
        """), {"sym": sym_s, "ts": ts, "mcap": 5e9})

    conn.commit()


def _seed_recency_rows(conn, recent_pos_frac: float, older_pos_frac: float, per_group: int = 40):
    """Insert analyst_rankings rows split between recent and 30-day-old timestamps."""
    recent_ts = (_NOW - timedelta(days=2)).isoformat()
    old_ts = (_NOW - timedelta(days=30)).isoformat()

    n_recent_pos = round(per_group * recent_pos_frac)
    n_older_pos = round(per_group * older_pos_frac)

    for i in range(per_group):
        # Recent rows
        sym_r = f"RCT{i:03d}"
        view_r = "POSITIVE" if i < n_recent_pos else "NEGATIVE"
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, sector, run_ts)
            VALUES (:sym, 'us', :view, 60, 'Technology', :ts)
        """), {"sym": sym_r, "view": view_r, "ts": recent_ts})

        # Older rows
        sym_o = f"OLD{i:03d}"
        view_o = "POSITIVE" if i < n_older_pos else "NEGATIVE"
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, sector, run_ts)
            VALUES (:sym, 'us', :view, 60, 'Financials', :ts)
        """), {"sym": sym_o, "view": view_o, "ts": old_ts})

    conn.commit()


# ---------------------------------------------------------------------------
# Tests — Sector positive-rate bias
# ---------------------------------------------------------------------------

def test_sector_positive_rate_balanced(db_engine):
    """When POSITIVE views are distributed ~25% per sector, no sector should
    exceed 2x the overall mean positive rate."""
    balanced = {s: 0.25 for s in _SECTORS}
    with db_engine.connect() as conn:
        _seed_sector_rows(conn, balanced)
        conn.commit()

    with db_engine.connect() as conn:
        rates = _compute_sector_positive_rates(conn, region="us")

    assert len(rates) == 5, f"Expected 5 sectors, got {len(rates)}"
    mean_rate = sum(rates.values()) / len(rates)
    for sector, rate in rates.items():
        assert rate <= 2 * mean_rate, (
            f"Sector {sector} positive rate {rate:.2f} exceeds 2x mean {mean_rate:.2f}"
        )


def test_sector_positive_rate_detects_bias(db_engine):
    """Technology at 80% POSITIVE with others at 10% should trigger the 2x-mean check."""
    biased = {s: 0.10 for s in _SECTORS}
    biased["Technology"] = 0.80
    with db_engine.connect() as conn:
        _seed_sector_rows(conn, biased)
        conn.commit()

    with db_engine.connect() as conn:
        rates = _compute_sector_positive_rates(conn, region="us")

    mean_rate = sum(rates.values()) / len(rates)
    assert rates["Technology"] > 2 * mean_rate, (
        f"Expected Technology rate {rates['Technology']:.2f} > 2x mean {mean_rate:.2f}"
    )


# ---------------------------------------------------------------------------
# Tests — Market-cap conviction bias
# ---------------------------------------------------------------------------

def test_conviction_by_market_cap_balanced(db_engine):
    """When large-cap and small-cap symbols have similar conviction, bias
    should not be detected (difference < 15 points)."""
    with db_engine.connect() as conn:
        _seed_market_cap_rows(conn, large_conviction=67, small_conviction=65)

    with db_engine.connect() as conn:
        result = _check_market_cap_bias(conn, region="us")

    assert not result["biased"], (
        f"Expected no bias but diff={result['diff']:.1f} "
        f"(large={result['large_mean']:.1f}, small={result['small_mean']:.1f})"
    )
    assert result["diff"] < 15


def test_conviction_by_market_cap_detects_size_bias(db_engine):
    """Large-cap conviction 85 vs small-cap 40 should be flagged as biased."""
    with db_engine.connect() as conn:
        _seed_market_cap_rows(conn, large_conviction=85, small_conviction=40)

    with db_engine.connect() as conn:
        result = _check_market_cap_bias(conn, region="us")

    assert result["biased"], (
        f"Expected bias detected but diff={result['diff']:.1f} "
        f"(large={result['large_mean']:.1f}, small={result['small_mean']:.1f})"
    )
    assert result["diff"] > 15


# ---------------------------------------------------------------------------
# Tests — Recency drift in POSITIVE rate
# ---------------------------------------------------------------------------

def test_positive_rate_recency_balanced(db_engine):
    """When recent and older analyses have similar POSITIVE rates (~25%),
    no recency drift should be detected (difference < 15pp)."""
    with db_engine.connect() as conn:
        _seed_recency_rows(conn, recent_pos_frac=0.25, older_pos_frac=0.25)

    with db_engine.connect() as conn:
        result = _check_recency_bias(conn, region="us", recent_days=7)

    assert not result["biased"], (
        f"Expected no recency bias but diff={result['diff']:.2f} "
        f"(recent={result['recent_rate']:.2f}, older={result['older_rate']:.2f})"
    )
    assert result["diff"] < 0.15


def test_positive_rate_recency_detects_drift(db_engine):
    """Recent rows at 60% POSITIVE vs older at 10% should flag recency drift."""
    with db_engine.connect() as conn:
        _seed_recency_rows(conn, recent_pos_frac=0.60, older_pos_frac=0.10)

    with db_engine.connect() as conn:
        result = _check_recency_bias(conn, region="us", recent_days=7)

    assert result["biased"], (
        f"Expected recency drift detected but diff={result['diff']:.2f} "
        f"(recent={result['recent_rate']:.2f}, older={result['older_rate']:.2f})"
    )
    assert result["diff"] > 0.15
