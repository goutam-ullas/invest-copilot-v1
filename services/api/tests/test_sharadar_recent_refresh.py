"""The equity panel refresh must be incremental, bounded, and must not corrupt backfill bookkeeping.

WHY IT EXISTS. `book_price_refresh` excludes equities on purpose (the mark layer prices them from
`sharadar_sep`, not `market_price_daily`). That was right, and it left NOTHING refreshing the equity
panel: it sat 4 days stale while the three equity arbitration tracks were anchored beyond its last
date, making every one of their marks zero by construction.

WHY NOT REUSE `ingest_sep`. It chunks by calendar YEAR, so a daily call re-downloads ~5M rows.
"""
from __future__ import annotations

import pytest


def test_never_raises_when_the_api_key_is_missing(monkeypatch):
    """The key lives on Fly, not locally. A missing key must degrade, not kill the daily job."""
    from app.evals import sharadar_ingest as si
    monkeypatch.delenv("NASDAQ_DATA_LINK_API_KEY", raising=False)
    monkeypatch.delenv("QUANDL_API_KEY", raising=False)
    monkeypatch.delenv("SHARADAR_API_KEY", raising=False)
    out = si.refresh_sep_recent(days_back=3)          # must not raise
    assert out["ok"] is False and "error" in out


def test_window_starts_before_the_panels_last_date(monkeypatch):
    """Overlap is deliberate: a vendor can revise the most recent rows."""
    from app.evals import sharadar_ingest as si
    seen = {}

    def fake_rows(table, **filters):
        seen.update(filters)
        return iter(())

    monkeypatch.setattr(si, "iter_rows", fake_rows)
    monkeypatch.setattr(si, "ensure_tables", lambda conn: None)

    class _C:
        def execute(self, *_a, **_k):
            class R:
                @staticmethod
                def scalar():
                    return "2026-07-30"
            return R()

        def __enter__(self): return self
        def __exit__(self, *a): return False

    class _E:
        def connect(self): return _C()
        def raw_connection(self):
            class RC:
                def close(self): pass
            return RC()

    monkeypatch.setattr(si, "get_engine", lambda: _E())
    out = si.refresh_sep_recent(days_back=10)
    assert out["ok"] is True
    assert seen["date.gte"] == "2026-07-20", "window must overlap the existing tail"
    assert out["previous_last"] == "2026-07-30"


def test_does_not_stamp_the_year_chunk_log():
    """`sharadar_ingest_log` is the YEAR resume marker for FULL-history backfills. Stamping a year
    as done from a 10-day pull would make a later real backfill silently skip it."""
    import inspect

    from app.evals import sharadar_ingest as si
    src = inspect.getsource(si.refresh_sep_recent)
    assert "INSERT INTO sharadar_ingest_log" not in src
    assert "sharadar_ingest_log" not in src.split('"""')[2], (
        "recent refresh must not write the year-chunk resume log")


def test_daily_job_calls_the_equity_refresh_before_marking():
    """Order matters: refreshing after marking would leave the marks a day behind forever."""
    import inspect

    import scripts.run_equity_tracks_daily as s
    src = inspect.getsource(s._run)
    assert "refresh_sep_recent" in src, "daily job does not refresh the equity panel"
    assert src.index("refresh_sep_recent") < src.index("mark_all"), (
        "equity refresh must run BEFORE mark_all")
