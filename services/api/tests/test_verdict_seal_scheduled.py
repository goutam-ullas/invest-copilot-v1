"""The verdict sealer must have a caller.

`seal_published_verdicts` worked from the day it shipped and nothing invoked
it — not the scheduler, not any route, nothing outside a `__main__` dry-run. So
the ledger stopped at the 48 verdicts sealed by hand on 2026-07-30 and every
call published afterwards was unsealed.

This is the one job where a missed run cannot be repaired later: a verdict is
only sealable BEFORE its outcome exists. A working function with no caller is
indistinguishable from a broken one, so the test is that it is wired, not that
it runs.
"""
from __future__ import annotations

import inspect


def test_the_job_exists():
    from app.workers import scheduler
    assert hasattr(scheduler, "job_seal_published_verdicts"), \
        "no scheduler job wraps seal_published_verdicts"


def test_the_job_actually_calls_the_sealer():
    from app.workers.scheduler import job_seal_published_verdicts
    src = inspect.getsource(job_seal_published_verdicts)
    assert "seal_published_verdicts" in src
    assert "region=" in src, "should seal a named region rather than relying on a default"


def test_the_job_is_registered_on_a_schedule():
    """Defining the function is not the fix — it has to be added to the scheduler."""
    from app.workers import scheduler
    src = inspect.getsource(scheduler.start_scheduler)
    assert "job_seal_published_verdicts" in src, \
        "job defined but never added to the scheduler — same failure as before, one level up"
    assert 'id="seal_published_verdicts"' in src


def test_drift_is_escalated_not_just_counted():
    """A drift means a sealed verdict's content changed after commitment — the
    tamper signal the ledger exists to produce. It must not pass as an info log."""
    from app.workers.scheduler import job_seal_published_verdicts
    src = inspect.getsource(job_seal_published_verdicts)
    assert "n_drifted" in src
    assert "log.error" in src, "drift must escalate above info level"


def test_the_job_never_raises():
    """Engine convention: a scheduled job logs and returns, it does not take the
    worker down."""
    from app.workers.scheduler import job_seal_published_verdicts
    src = inspect.getsource(job_seal_published_verdicts)
    assert "except Exception" in src
