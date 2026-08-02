"""The run-log must record that a job ran on EVERY exit path.

WHY THIS FILE EXISTS. The `equity-tracks-daily` machine has `schedule: daily`, fired, and exited 0
having written nothing — because the marks for that date already existed. That is correct behaviour
and it is indistinguishable from never running. The bug being fixed is unfalsifiability, so the tests
that matter are the ones covering the paths nobody exercises: the no-op and the crash.

A run-log that only records on success would reproduce the exact defect it replaces.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path, monkeypatch):
    e = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=e)
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda *a, **k: e)
    return e


def _rows(e):
    with e.connect() as c:
        return [dict(r._mapping) for r in c.execute(text(
            "SELECT * FROM job_run_log ORDER BY id")).fetchall()]


def test_successful_run_is_recorded(eng):
    from app.evals.job_run_log import JobRun
    with JobRun("t") as r:
        r.record(attempted=3, written=3, refused=0, payload={"anchor": "2026-08-02"})
    row = _rows(eng)[0]
    assert row["status"] == "ok"
    assert (row["units_attempted"], row["units_written"]) == (3, 3)
    assert row["finished_at"] is not None


def test_a_NO_OP_run_still_leaves_a_row(eng):
    """THE ACTUAL DEFECT. Nothing was written, and that must still be visible as a run."""
    from app.evals.job_run_log import JobRun
    with JobRun("t") as r:
        r.record(attempted=3, written=0, refused=0, payload={"note": "already marked for date"})
    row = _rows(eng)[0]
    assert row["status"] == "ok", "a legitimate no-op must not look like a failure"
    assert row["units_written"] == 0
    assert row["started_at"] and row["finished_at"], "a no-op run left no evidence it ran"


def test_a_crash_is_recorded_and_the_exception_still_propagates(eng):
    from app.evals.job_run_log import JobRun
    with pytest.raises(ValueError):
        with JobRun("t") as r:
            r.record(attempted=3)
            raise ValueError("boom")
    row = _rows(eng)[0]
    assert row["status"] == "crashed"
    assert "boom" in str(row["payload_json"])


def test_nonzero_exit_code_records_failed(eng):
    from app.evals.job_run_log import JobRun
    with JobRun("t") as r:
        r.exit_code = 1
        r.record(attempted=3, written=1, refused=2)
    assert _rows(eng)[0]["status"] == "failed"


def test_logging_failure_never_breaks_the_job(eng, monkeypatch):
    """A marking run must not die because its diary is unavailable."""
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
    from app.evals.job_run_log import JobRun
    with JobRun("t") as r:          # must not raise
        r.record(attempted=1, written=1)


def test_last_runs_answers_did_it_fire(eng):
    from app.evals.job_run_log import JobRun, last_runs
    for _ in range(3):
        with JobRun("equity_tracks_daily") as r:
            r.record(attempted=1, written=1)
    got = last_runs("equity_tracks_daily", limit=5)
    assert len(got) == 3
    assert all(g["status"] == "ok" for g in got)
    assert last_runs("never_ran") == [], "a job that never ran must report nothing, not fabricate"


def _drive_daily(monkeypatch, work):
    """Run the real `main()` with only the WORK stubbed, so JobRun wiring is genuinely exercised."""
    import scripts.run_equity_tracks_daily as s
    monkeypatch.setattr(s, "_run", work)
    monkeypatch.setattr("sys.argv", ["run_equity_tracks_daily.py", "--anchor", "2026-08-02"])
    return s.main()


def test_daily_script_records_a_failed_run(eng, monkeypatch):
    """Every track refusing is the shape a broken deploy takes — it must still leave evidence."""
    def work(anchor, out, qp, fl):
        out["tracks"] = [{"track": "x", "ok": False}]
        out["marks"] = {"attempted": 5, "marked": 0, "refused": 5}
        return 1

    assert _drive_daily(monkeypatch, work) == 1
    row = _rows(eng)[0]
    assert row["status"] == "failed"
    assert row["units_written"] == 0
    assert row["units_refused"] == 6           # 1 refused track + 5 refused marks


def test_daily_script_records_the_idempotent_no_op(eng, monkeypatch):
    """THE EXACT PRODUCTION CASE: all three tracks succeed, zero marks written because the date was
    already marked. Previously this produced exit 0 and no trace whatsoever."""
    def work(anchor, out, qp, fl):
        out["tracks"] = [{"track": t, "ok": True, "first_seal": False}
                         for t in ("qv_active_lo", "qv_calib_lo", "qv_excl_lo")]
        out["marks"] = {"attempted": 12, "marked": 0, "refused": 0}
        return 0

    assert _drive_daily(monkeypatch, work) == 0
    row = _rows(eng)[0]
    assert row["status"] == "ok"
    assert row["units_written"] == 3          # 3 tracks sealed, 0 marks — legibly a no-op
    assert row["started_at"] and row["finished_at"]


def test_daily_script_records_a_crash(eng, monkeypatch):
    def work(anchor, out, qp, fl):
        raise RuntimeError("kaboom")

    with pytest.raises(RuntimeError):
        _drive_daily(monkeypatch, work)
    row = _rows(eng)[0]
    assert row["status"] == "crashed"
    assert "kaboom" in str(row["payload_json"])
