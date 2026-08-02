# app/migrations/versions/v20260802_0237_job_run_log.py
"""A durable record that a scheduled job RAN — separate from what it produced.

THE DEFECT THIS EXISTS FOR. The Fly machine `equity-tracks-daily` has `schedule: daily`, fired once,
and exited 0 having written nothing. Today's marks were written three hours EARLIER by a manual run.
So `exit_code=0` plus no new rows is indistinguishable between:

    (a) correctly idempotent — the work was already done for that date
    (b) silently no-opped on an error swallowed by a broad `except`
    (c) never reached the working code at all

An instrument that cannot separate "ran and had nothing to do" from "did not run" is not an
instrument. Fly's own logs are ephemeral and not queryable months later, and the forward ledger's
value depends on being able to say a mark was taken on a given day — or honestly that it was missed.

The row is written at START and updated at END, so a process that dies hard still leaves a `running`
row that is visibly stale. Recording only on success would reproduce the exact bug being fixed.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = ("INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite
          else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY")
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS job_run_log (
          id           {pk},
          job_name     TEXT NOT NULL,
          run_id       TEXT NOT NULL,
          host         TEXT,
          started_at   {ts},
          finished_at  {ts},
          -- running | ok | failed | crashed. `running` on a finished day means the process died
          -- without unwinding, which is itself the finding.
          status       TEXT NOT NULL DEFAULT 'running',
          exit_code    INTEGER,
          -- What the run actually DID: units attempted vs written, and refusals with reasons. This
          -- is what makes a legitimate no-op legible instead of merely silent.
          units_attempted INTEGER,
          units_written   INTEGER,
          units_refused   INTEGER,
          payload_json {json_type},
          created_at   {ts} DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_job_run_log_run ON job_run_log(job_name, run_id)"))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_job_run_log_job ON job_run_log(job_name, started_at)"))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_job_run_log_job ON job_run_log(job_name, started_at DESC)"))
