from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B3.b — energy macro signals (Baker Hughes rig count + EIA weekly
    petroleum status + OPEC stance).

    Single global row per (region, run_ts) — the upstream data is not
    per-symbol; the LA briefing for energy-sector names pulls the most-recent
    row by region. Persists deterministically (no LLM); refreshed weekly by
    job_energy_macro_refresh so the Lead Analyst reads a cached row (no
    per-analysis external call).

    Schema choices:
      - region scopes the rig count: 'us' is the only one we populate in v1
        but EIA / OPEC datapoints are global; we duplicate them per-region for
        denormalized read simplicity.
      - JSONB `eia_series` so additional weekly series can be added without
        a migration (crude stocks / gasoline / distillates / production /
        imports). Each series is {value, prev_value, delta, units, as_of}.
      - JSONB `opec_release` captures latest press-release headline + date +
        kind (production_decision / market_report / general); the LA reads
        the structured fields without parsing free text.
      - `summary` is a short one-line LA-prompt summary built by the engine
        ("Rigs 612 (+3 wow); crude stocks -2.4M bbl; OPEC+ holds production
        targets").
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    date_type = "TEXT" if is_sqlite else "DATE"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS energy_macro_signals (
          id                       {pk},
          region                   TEXT NOT NULL DEFAULT 'us',
          as_of                    {date_type},          -- reference week / month boundary
          rig_count_na             INTEGER,              -- Baker Hughes North America rig count
          rig_count_na_prev        INTEGER,              -- previous week
          rig_count_na_delta       INTEGER,              -- weekly change (wow)
          rig_count_as_of          {date_type},
          rig_count_source_url     TEXT,
          eia_series               {json_type},          -- weekly EIA petroleum series record (crude stocks, gasoline stocks, production, imports)
          eia_as_of                {date_type},
          eia_source_url           TEXT,
          opec_release             {json_type},          -- latest OPEC release record (headline + date + url + classified kind)
          opec_as_of               {date_type},
          opec_source_url          TEXT,
          summary                  TEXT,                  -- LA-prompt one-liner
          sources                  {json_type},          -- e.g. ["baker_hughes","eia","opec"]
          model_version            TEXT,
          run_ts                   {ts_type} DEFAULT {now_expr},
          created_at               {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_energy_macro_signals_region "
            "ON energy_macro_signals(region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_energy_macro_signals_region "
            "ON energy_macro_signals(region, run_ts DESC)"
        ))
