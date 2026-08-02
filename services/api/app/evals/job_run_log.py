# app/evals/job_run_log.py
"""Durable evidence that a scheduled job ran, independent of what it produced.

USE IT AS A CONTEXT MANAGER, which is the whole point — the END row is written by `__exit__`, so it
happens on the success path, the no-op path AND the exception path. A helper that required the caller
to remember a `finish()` call would fail exactly when it matters most, because the crash path is the
one nobody tests:

    with JobRun("equity_tracks_daily") as run:
        ...
        run.record(attempted=10, written=10, refused=0, payload={"anchor": anchor})

An unhandled exception leaves `status='crashed'` with the traceback summary; a hard kill (OOM,
machine stop) leaves `status='running'`, which is itself the finding — a `running` row from
yesterday means the process died without unwinding.

NEVER RAISES. Logging that a job ran must not be able to break the job. Every DB failure here is
swallowed and logged, because the alternative — a marking run that dies because its diary is
unavailable — is strictly worse than a missing diary entry.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import traceback
import uuid
from datetime import datetime, timezone

log = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobRun:
    def __init__(self, job_name: str, *, run_id: str | None = None):
        self.job_name = job_name
        self.run_id = run_id or uuid.uuid4().hex[:16]
        self.host = os.getenv("FLY_MACHINE_ID") or socket.gethostname()[:60]
        self.attempted: int | None = None
        self.written: int | None = None
        self.refused: int | None = None
        self.payload: dict = {}
        self.exit_code: int | None = None

    # ---- recording ------------------------------------------------------------------------
    def record(self, *, attempted=None, written=None, refused=None, payload=None) -> None:
        """What the run DID. Call before the block exits; safe to call repeatedly."""
        if attempted is not None:
            self.attempted = int(attempted)
        if written is not None:
            self.written = int(written)
        if refused is not None:
            self.refused = int(refused)
        if payload:
            self.payload.update(payload)

    # ---- lifecycle ------------------------------------------------------------------------
    def __enter__(self) -> "JobRun":
        self._write_start()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None:
            self.payload["exception"] = "".join(
                traceback.format_exception_only(exc_type, exc))[:300].strip()
            self._write_end("crashed")
        else:
            self._write_end("failed" if self.exit_code else "ok")
        return False        # never swallow the caller's exception

    # ---- persistence ----------------------------------------------------------------------
    def _write_start(self) -> None:
        try:
            from sqlalchemy import text

            from ..db import get_engine
            with get_engine().connect() as c:
                c.execute(text(
                    "INSERT INTO job_run_log(job_name, run_id, host, started_at, status) "
                    "VALUES(:j,:r,:h,:s,'running')"),
                    {"j": self.job_name, "r": self.run_id, "h": self.host, "s": _now()})
                c.commit()
        except Exception as e:  # noqa: BLE001
            log.warning("job_run_log start failed for %s: %s", self.job_name, e)

    def _write_end(self, status: str) -> None:
        try:
            from sqlalchemy import text

            from ..db import get_engine
            with get_engine().connect() as c:
                c.execute(text(
                    "UPDATE job_run_log SET finished_at=:f, status=:st, exit_code=:x, "
                    "units_attempted=:a, units_written=:w, units_refused=:rf, payload_json=:p "
                    "WHERE job_name=:j AND run_id=:r"),
                    {"f": _now(), "st": status, "x": self.exit_code,
                     "a": self.attempted, "w": self.written, "rf": self.refused,
                     "p": json.dumps(self.payload, default=str)[:20000],
                     "j": self.job_name, "r": self.run_id})
                c.commit()
        except Exception as e:  # noqa: BLE001
            log.warning("job_run_log end failed for %s: %s", self.job_name, e)


def last_runs(job_name: str, limit: int = 10) -> list[dict]:
    """Recent runs, newest first. For answering 'did it actually fire yesterday?'."""
    try:
        from sqlalchemy import text

        from ..db import get_engine
        with get_engine().connect() as c:
            rows = c.execute(text(
                "SELECT job_name, run_id, host, started_at, finished_at, status, exit_code, "
                "units_attempted, units_written, units_refused FROM job_run_log "
                "WHERE job_name=:j ORDER BY started_at DESC LIMIT :n"),
                {"j": job_name, "n": int(limit)}).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:  # noqa: BLE001
        log.warning("job_run_log read failed: %s", e)
        return []
