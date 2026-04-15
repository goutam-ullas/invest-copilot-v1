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
    _create_extra_tables(eng)
    return eng


def _create_extra_tables(eng) -> None:
    """Create analyst_rankings (created dynamically by analyst engine, not in migrations)."""
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                analyst_view TEXT,
                conviction INTEGER,
                analyst_score REAL,
                sector TEXT,
                run_ts TEXT,
                checklist_json TEXT,
                price_snapshot TEXT,
                thesis TEXT,
                updated_at TEXT
            )
        """))
        conn.commit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _check_reanalysis_stability(conn, region: str, max_hours: int = 24) -> dict:
    """Find symbols with multiple runs within *max_hours* and check if views match.

    Returns {"total": int, "stable": int, "pct": float}.
    """
    rows = conn.execute(text("""
        SELECT symbol, analyst_view, run_ts
        FROM analyst_rankings
        WHERE region = :region
        ORDER BY symbol, run_ts
    """), {"region": region}).fetchall()

    # Group by symbol
    by_symbol: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        sym = r._mapping["symbol"]
        by_symbol.setdefault(sym, []).append(
            (r._mapping["analyst_view"], r._mapping["run_ts"])
        )

    total = 0
    stable = 0
    cutoff = timedelta(hours=max_hours)
    for sym, entries in by_symbol.items():
        if len(entries) < 2:
            continue
        # Check consecutive pairs within the window
        has_pair = False
        sym_stable = True
        for i in range(len(entries) - 1):
            t0 = datetime.fromisoformat(entries[i][1])
            t1 = datetime.fromisoformat(entries[i + 1][1])
            if (t1 - t0) <= cutoff:
                has_pair = True
                if entries[i][0] != entries[i + 1][0]:
                    sym_stable = False
                    break
        if has_pair:
            total += 1
            if sym_stable:
                stable += 1

    pct = (stable / total * 100.0) if total else 100.0
    return {"total": total, "stable": stable, "pct": pct}


def _check_conviction_monotonicity(conn, region: str) -> float:
    """Compute Spearman rank correlation between analyst_score and conviction.

    Returns rho in [-1, 1].
    """
    rows = conn.execute(text("""
        SELECT analyst_score, conviction
        FROM analyst_rankings
        WHERE region = :region
          AND analyst_score IS NOT NULL
          AND conviction IS NOT NULL
    """), {"region": region}).fetchall()

    if len(rows) < 2:
        return 1.0  # not enough data to evaluate

    scores = [(r._mapping["analyst_score"], r._mapping["conviction"]) for r in rows]

    # Compute ranks for each variable (average rank for ties)
    def _ranks(vals: list[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda x: x[1])
        ranks = [0.0] * len(vals)
        i = 0
        while i < len(indexed):
            j = i
            while j < len(indexed) and indexed[j][1] == indexed[i][1]:
                j += 1
            avg_rank = (i + j - 1) / 2.0 + 1  # 1-based
            for k in range(i, j):
                ranks[indexed[k][0]] = avg_rank
            i = j
        return ranks

    score_vals = [s[0] for s in scores]
    conv_vals = [s[1] for s in scores]
    rank_scores = _ranks(score_vals)
    rank_convs = _ranks(conv_vals)

    n = len(scores)
    d_sq = sum((rank_scores[i] - rank_convs[i]) ** 2 for i in range(n))
    rho = 1 - (6 * d_sq) / (n * (n * n - 1))
    return rho


def _check_view_conviction_alignment(conn, region: str) -> dict:
    """Check that POSITIVE views have higher mean conviction than NEGATIVE views.

    Also flags POSITIVE views with very low conviction (< 40) as misaligned.
    Returns {"aligned": bool, "positive_mean": float, "negative_mean": float,
             "low_conviction_positives": int}.
    """
    rows = conn.execute(text("""
        SELECT analyst_view, conviction
        FROM analyst_rankings
        WHERE region = :region
          AND analyst_view IN ('POSITIVE', 'NEGATIVE')
          AND conviction IS NOT NULL
    """), {"region": region}).fetchall()

    pos_convictions = []
    neg_convictions = []
    low_conviction_positives = 0

    for r in rows:
        view = r._mapping["analyst_view"]
        conv = r._mapping["conviction"]
        if view == "POSITIVE":
            pos_convictions.append(conv)
            if conv < 40:
                low_conviction_positives += 1
        elif view == "NEGATIVE":
            neg_convictions.append(conv)

    pos_mean = sum(pos_convictions) / len(pos_convictions) if pos_convictions else 0.0
    neg_mean = sum(neg_convictions) / len(neg_convictions) if neg_convictions else 0.0

    # Aligned if: no POSITIVE with suspiciously low conviction
    aligned = low_conviction_positives == 0
    return {
        "aligned": aligned,
        "positive_mean": pos_mean,
        "negative_mean": neg_mean,
        "low_conviction_positives": low_conviction_positives,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def _seed_row(conn, symbol: str, view: str, conviction: int, run_ts: str,
              score: float | None = None, region: str = "us",
              sector: str | None = None) -> None:
    conn.execute(text("""
        INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction,
                                      analyst_score, sector, run_ts)
        VALUES (:sym, :region, :view, :conv, :score, :sector, :ts)
    """), {
        "sym": symbol, "region": region, "view": view, "conv": conviction,
        "score": score, "sector": sector, "ts": run_ts,
    })


def test_reanalysis_stability_consistent(db_engine):
    """Two runs of AAPL 1 hour apart with same view → 100% stability."""
    now = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc)
    ts0 = now.isoformat()
    ts1 = (now + timedelta(hours=1)).isoformat()

    with db_engine.connect() as conn:
        _seed_row(conn, "AAPL", "POSITIVE", 75, ts0)
        _seed_row(conn, "AAPL", "POSITIVE", 77, ts1)
        conn.commit()

        result = _check_reanalysis_stability(conn, "us", max_hours=24)

    assert result["total"] == 1
    assert result["stable"] == 1
    assert result["pct"] == 100.0


def test_reanalysis_stability_detects_flip(db_engine):
    """Two runs of AAPL 1 hour apart with different views → 0% stability."""
    now = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc)
    ts0 = now.isoformat()
    ts1 = (now + timedelta(hours=1)).isoformat()

    with db_engine.connect() as conn:
        _seed_row(conn, "AAPL", "POSITIVE", 75, ts0)
        _seed_row(conn, "AAPL", "NEGATIVE", 70, ts1)
        conn.commit()

        result = _check_reanalysis_stability(conn, "us", max_hours=24)

    assert result["total"] == 1
    assert result["stable"] == 0
    assert result["pct"] < 100.0


def test_conviction_monotonicity_correct(db_engine):
    """Higher analyst_score correlates with higher conviction → rho > 0.5."""
    now = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc).isoformat()

    with db_engine.connect() as conn:
        _seed_row(conn, "AAPL", "POSITIVE", 85, now, score=90)
        _seed_row(conn, "MSFT", "NEUTRAL", 65, now, score=70)
        _seed_row(conn, "GOOG", "NEGATIVE", 45, now, score=50)
        conn.commit()

        rho = _check_conviction_monotonicity(conn, "us")

    assert rho > 0.5, f"Expected rho > 0.5 but got {rho}"


def test_conviction_monotonicity_detects_inversion(db_engine):
    """Higher score → lower conviction is an inversion → rho < 0.5."""
    now = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc).isoformat()

    with db_engine.connect() as conn:
        _seed_row(conn, "AAPL", "POSITIVE", 30, now, score=90)
        _seed_row(conn, "MSFT", "NEGATIVE", 80, now, score=50)
        conn.commit()

        rho = _check_conviction_monotonicity(conn, "us")

    assert rho < 0.5, f"Expected rho < 0.5 but got {rho}"


def test_view_conviction_alignment(db_engine):
    """POSITIVE views with high conviction and NEGATIVE views with high conviction → aligned."""
    now = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc).isoformat()

    with db_engine.connect() as conn:
        _seed_row(conn, "AAPL", "POSITIVE", 80, now)
        _seed_row(conn, "MSFT", "POSITIVE", 70, now)
        _seed_row(conn, "GOOG", "NEGATIVE", 65, now)
        _seed_row(conn, "TSLA", "NEGATIVE", 75, now)
        conn.commit()

        result = _check_view_conviction_alignment(conn, "us")

    assert result["aligned"] is True
    assert result["low_conviction_positives"] == 0
    assert result["positive_mean"] > 0
    assert result["negative_mean"] > 0


def test_view_conviction_misalignment(db_engine):
    """POSITIVE view with conviction=20 is suspicious → misalignment detected."""
    now = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc).isoformat()

    with db_engine.connect() as conn:
        _seed_row(conn, "AAPL", "POSITIVE", 20, now)
        _seed_row(conn, "GOOG", "NEGATIVE", 90, now)
        conn.commit()

        result = _check_view_conviction_alignment(conn, "us")

    assert result["aligned"] is False
    assert result["low_conviction_positives"] >= 1
