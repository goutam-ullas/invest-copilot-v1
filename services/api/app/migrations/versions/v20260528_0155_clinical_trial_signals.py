from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B / B2 — cached clinical-trial pipeline signal sourced from the
    ClinicalTrials.gov v2 public API. Refreshed weekly by
    job_clinical_trials_refresh so the Lead Analyst reads a cached row (no
    per-analysis external call) for the pharma / biotech cohort.

    For pharma/biotech names the clinical pipeline IS the valuation — Phase 3
    readouts and PDUFA dates are the largest catalysts. This signal feeds the
    scenario priors (P1→P2→P3→approval base rates) and the LA briefing's
    `### CLINICAL TRIAL PIPELINE` block. Sector-gated upstream in the engine
    (only fires for symbols where sector ILIKE %health/%pharma/%biotech)."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS clinical_trial_signals (
          id                       {pk},
          symbol                   TEXT NOT NULL,
          region                   TEXT NOT NULL DEFAULT 'us',
          sponsor_name             TEXT,           -- lead sponsor matched in CT.gov
          phase3_active_count      INTEGER,
          phase2_active_count      INTEGER,
          phase1_active_count      INTEGER,
          phase3_completions_12mo  INTEGER,        -- Phase 3 trials estimated completing
          phase2_completions_12mo  INTEGER,        -- Phase 2 trials estimated completing
          notable_trials           {json_type},    -- top 5 trials by phase + completion
          note                     TEXT,           -- LA-prompt friendly summary
          sources                  {json_type},    -- e.g. ["clinicaltrials_gov"]
          run_ts                   {ts_type} DEFAULT {now_expr},
          created_at               {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_clinical_trial_signals_sym "
            "ON clinical_trial_signals(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_clinical_trial_signals_sym "
            "ON clinical_trial_signals(symbol, region, run_ts DESC)"
        ))
