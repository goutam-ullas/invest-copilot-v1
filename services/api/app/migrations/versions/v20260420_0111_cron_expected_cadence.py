"""Phase 7.15d — `cron_expected_cadence` table.

Seeds expected max-age-hours per critical cron job. `/engines/ops/stale-jobs`
reads this joined against `engine_run_state` to surface jobs whose last
successful run is older than their expected cadence — fuel for the
dashboard's staleness pill.

Zero-risk additive migration; composite PK on job_name + region for
future multi-region support.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    _safe(conn, """
        CREATE TABLE IF NOT EXISTS cron_expected_cadence (
            job_name TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'us',
            max_age_hours INTEGER NOT NULL,
            is_critical BOOLEAN NOT NULL DEFAULT FALSE,
            description TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (job_name, region)
        )
    """)

    # Seed — critical jobs with expected cadence (2× the true cadence so
    # a single missed run doesn't fire a false alarm).
    seeds = [
        # job_name                                max_h  critical  description
        ("analyst.batched",                        48, True,  "Nightly analyst pipeline (03:00 UTC)"),
        ("docloader.scheduled",                    72, True,  "SEC filings ingestion (daily 02:00 UTC, 2h budget)"),
        ("phase1.sources.refresh",                 48, True,  "Phase 1 consensus + ratings refresh"),
        ("eval.recommendation.offline",            48, False, "Nightly recommendation backtest"),
        ("eval.calibration.offline",               48, False, "Nightly calibration backtest"),
        ("eval.calibration.run",                   48, False, "Nightly calibration live run"),
        ("eval.recommendation.backtest",           48, False, "Recommendation backtest"),
        ("eval.outcomes.materialize",              48, False, "Outcomes materialization"),
        ("validation.production.run",              48, False, "Production validation"),
        ("user.recommendations.backfill",          48, False, "User recommendations backfill"),
        ("pit_backtest_weekly",                   192, True,  "Phase 7.14c PIT backtest (weekly Mon 05:00 UTC)"),
        ("reconcile_data_freshness_weekly",       192, False, "Phase 7.15a data_freshness cleanup (weekly Sun 02:00 UTC)"),
    ]
    for job_name, max_h, crit, desc in seeds:
        _safe(conn, f"""
            INSERT INTO cron_expected_cadence
              (job_name, region, max_age_hours, is_critical, description)
            VALUES
              ('{job_name}', 'us', {max_h}, {'TRUE' if crit else 'FALSE'}, '{desc.replace("'", "''")}')
            ON CONFLICT (job_name, region) DO UPDATE SET
              max_age_hours = EXCLUDED.max_age_hours,
              is_critical = EXCLUDED.is_critical,
              description = EXCLUDED.description,
              updated_at = CURRENT_TIMESTAMP
        """ if conn.engine.dialect.name != "sqlite" else f"""
            INSERT OR REPLACE INTO cron_expected_cadence
              (job_name, region, max_age_hours, is_critical, description)
            VALUES
              ('{job_name}', 'us', {max_h}, {1 if crit else 0}, '{desc.replace("'", "''")}')
        """)


def downgrade(conn) -> None:
    return
