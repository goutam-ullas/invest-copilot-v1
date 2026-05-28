from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B3.a — guidance consistency / over-promise track record.

    For each (symbol), compares the forward_guidance.revenue_direction issued
    on past earnings calls against the actual outturn (surprise_pct vs
    consensus) on the SUBSEQUENT quarter. Captures whether management is
    chronically over-promising, chronically sandbagging, or directionally
    credible. The LA reads this row in the briefing to weight management
    statements appropriately.

    Schema choices:
      - One row per (symbol, region) — overwritten each refresh.
      - Numeric scalars (hits_count / misses_count / over_promise_count /
        sandbag_count / credibility_score / n_quarters_analyzed) for the
        briefing's at-a-glance summary.
      - JSONB `per_quarter_records` so the LA can cite the specific
        misses ("Q3 FY25: guidance raised, EPS missed by -8%").
      - `band` = HIGH | MEDIUM | LOW | INSUFFICIENT — same labelling vocab
        as guidance_credibility_band from quant_briefing for downstream
        consistency.
    """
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
        CREATE TABLE IF NOT EXISTS guidance_consistency (
          id                       {pk},
          symbol                   TEXT NOT NULL,
          region                   TEXT NOT NULL DEFAULT 'us',
          n_quarters_analyzed      INTEGER,
          hits_count               INTEGER,                  -- guided direction matched outturn within tolerance
          misses_count             INTEGER,                  -- guided direction contradicted outturn
          over_promise_count       INTEGER,                  -- guided "raised" but quarter missed by > -5%
          sandbag_count            INTEGER,                  -- guided "lowered" but quarter beat by > +5%
          credibility_score        REAL,                     -- 0..100 hits / total (within tolerance)
          band                     TEXT,                     -- HIGH | MEDIUM | LOW | INSUFFICIENT
          per_quarter_records      {json_type},              -- list of per-quarter records (quarter_label + guidance_direction + surprise_pct + classification)
          summary                  TEXT,
          model_version            TEXT,
          run_ts                   {ts_type} DEFAULT {now_expr},
          created_at               {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, region)
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_guidance_consistency_sym "
            "ON guidance_consistency(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_guidance_consistency_sym "
            "ON guidance_consistency(symbol, region, run_ts DESC)"
        ))
