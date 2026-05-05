"""F12 — get_research must surface the freshest LA-v2 row across
(scope_user, 'default'), not stick on a user's stale personal row when
'default' has a fresher one.

Repro of the prod bug observed on NVDA 2026-05-05: user c0d67cb5 had
3 personal NVDA rows from May 3 (canonical_template), 'default' had a
fresh May 5 row (llm_post_reconcile, post-F8 + F9 contract). The old
`user_id = :user_id` filter meant the user's UI was stuck on the May 3
row indefinitely.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # analyst_research isn't created by the migration runner in test
    # fixtures (other tests create it manually). Minimal shape needed
    # by get_research().
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                screener_run_ts TEXT,
                user_id TEXT,
                sources_used TEXT,
                thesis TEXT,
                risks TEXT,
                view TEXT,
                conviction INTEGER,
                notes TEXT,
                thesis_json TEXT,
                evidence_ids TEXT,
                confidence REAL,
                confidence_reason TEXT,
                model_version TEXT,
                insight TEXT,
                checklist_json TEXT,
                price_snapshot TEXT,
                target_range TEXT,
                upside_pct REAL,
                why_now TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    # _table_has_column queries information_schema (Postgres-only) so
    # mock it for the sqlite test fixture. We claim every column exists
    # so the user_id + model_version branches in get_research are taken.
    from app.engines import analyst as analyst_mod
    monkeypatch.setattr(analyst_mod, "_table_has_column",
                        lambda table, column: True)
    return eng


def _seed_research_row(conn, *, symbol, run_ts, user_id, view="POSITIVE",
                      conviction=60, thesis="…",
                      model_version="lead_analyst:v1"):
    conn.execute(text("""
        INSERT INTO analyst_research
            (symbol, region, run_ts, user_id, view, conviction,
             thesis, risks, model_version, sources_used, thesis_json,
             evidence_ids, checklist_json, price_snapshot,
             target_range, upside_pct, why_now)
        VALUES (:s, 'us', :rt, :uid, :v, :c,
                :th, '', :mv, 'test', '{}', '[]', '{}', '{}', '{}', 0, '')
    """), {
        "s": symbol, "rt": run_ts, "uid": user_id,
        "v": view, "c": conviction, "th": thesis, "mv": model_version,
    })


def test_f12_freshest_default_wins_over_stale_user_row(db_engine, monkeypatch):
    """User has a stale May 3 row; 'default' has a fresh May 5 row. The
    user's get_research call should surface 'default's fresher row, not
    the user's stale one."""
    from app.engines.analyst import get_research

    user_id = "c0d67cb5-5ec5-4eea-9dc0-60ba59eaa286"
    now = datetime.now(timezone.utc)
    user_ts = now - timedelta(days=2)
    default_ts = now - timedelta(hours=4)

    with db_engine.begin() as conn:
        _seed_research_row(conn, symbol="NVDA", run_ts=user_ts.isoformat(),
                          user_id=user_id, view="POSITIVE", conviction=50,
                          thesis="USER STALE — May 3 personal row")
        _seed_research_row(conn, symbol="NVDA", run_ts=default_ts.isoformat(),
                          user_id="default", view="POSITIVE", conviction=68,
                          thesis="DEFAULT FRESH — May 5 system-wide row")

    row = get_research(symbol="NVDA", region="us", user_id=user_id)
    assert row is not None
    assert row["thesis"].startswith("DEFAULT FRESH"), (
        f"Expected freshest row across (user, default); got: {row['thesis']!r}"
    )
    assert row["conviction"] == 68


def test_f12_user_row_still_wins_when_fresher_than_default(db_engine, monkeypatch):
    """When the user's personal row IS fresher than 'default', the user's
    row should still be served (no regression on the freshness ordering)."""
    from app.engines.analyst import get_research

    user_id = "user-abc"
    now = datetime.now(timezone.utc)
    default_ts = now - timedelta(hours=12)
    user_ts = now - timedelta(hours=2)  # user is fresher

    with db_engine.begin() as conn:
        _seed_research_row(conn, symbol="MSFT", run_ts=default_ts.isoformat(),
                          user_id="default", view="NEUTRAL", conviction=55,
                          thesis="DEFAULT — older")
        _seed_research_row(conn, symbol="MSFT", run_ts=user_ts.isoformat(),
                          user_id=user_id, view="POSITIVE", conviction=72,
                          thesis="USER — newer")

    row = get_research(symbol="MSFT", region="us", user_id=user_id)
    assert row is not None
    assert row["thesis"].startswith("USER —"), (
        f"User's fresher row should win; got: {row['thesis']!r}"
    )


def test_f12_no_default_row_falls_through_user_only(db_engine, monkeypatch):
    """When 'default' has no rows, the user's own row is served."""
    from app.engines.analyst import get_research

    user_id = "user-only"
    now = datetime.now(timezone.utc)
    with db_engine.begin() as conn:
        _seed_research_row(conn, symbol="JPM", run_ts=(now - timedelta(hours=3)).isoformat(),
                          user_id=user_id, view="NEUTRAL", conviction=50,
                          thesis="USER ONLY — no default exists")

    row = get_research(symbol="JPM", region="us", user_id=user_id)
    assert row is not None
    assert row["thesis"].startswith("USER ONLY")


def test_f12_no_user_row_falls_through_to_default(db_engine, monkeypatch):
    """User has no personal row; 'default' has one — should be served."""
    from app.engines.analyst import get_research

    user_id = "unknown-user"
    now = datetime.now(timezone.utc)
    with db_engine.begin() as conn:
        _seed_research_row(conn, symbol="AAPL", run_ts=(now - timedelta(hours=5)).isoformat(),
                          user_id="default", view="POSITIVE", conviction=62,
                          thesis="DEFAULT — surfaced when user has no row")

    row = get_research(symbol="AAPL", region="us", user_id=user_id)
    assert row is not None
    assert row["thesis"].startswith("DEFAULT —")
