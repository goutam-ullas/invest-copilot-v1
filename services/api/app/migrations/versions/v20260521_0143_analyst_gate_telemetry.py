"""analyst_gate_telemetry — records every LA finalize_report gate fire.

D4 + gate-rollout (2026-05-21). Captures the empirical distribution of:
  - which symbols trigger the consensus-delta gate
  - delta_pct + conviction at the trigger
  - how many quantified anchors the agent supplied
  - what the agent did on retry (recalibrated target_base / added
    anchors / hit max retries)

Lets us measure gate fire rate, recovery rate, and decide whether to
flip the universe-wide flag on/off based on real LA behavior.

`gate_name` is generalized so this table can also capture future
gates (narrative-direction lint, segment-coverage check, etc.).
"""

from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk_inline = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analyst_gate_telemetry (
            id                       {pk_inline},
            symbol                   TEXT NOT NULL,
            run_id                   TEXT,
            gate_name                TEXT NOT NULL,
            fired_at                 {ts_type} DEFAULT {now_expr},
            -- Gate-specific context
            delta_pct                REAL,
            consensus_mean           REAL,
            target_base              REAL,
            conviction               INTEGER,
            quant_anchor_count       INTEGER,
            required_anchor_count    INTEGER,
            retry_attempt            INTEGER,
            -- Outcome on retry / final resolution
            resolution               TEXT,
            final_target_base        REAL,
            final_anchor_count       INTEGER,
            -- Mode: 'enforced' fires + rejects; 'dry_run' fires + logs only
            mode                     TEXT NOT NULL DEFAULT 'enforced'
        )
    """))

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_gate_telemetry_symbol "
        "ON analyst_gate_telemetry(symbol, fired_at DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_gate_telemetry_gate "
        "ON analyst_gate_telemetry(gate_name, fired_at DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_gate_telemetry_run "
        "ON analyst_gate_telemetry(run_id)"
    )
