# app/migrations/versions/v20260703_0215_forecast_seat_outputs.py
"""Expectations Engine Phase 3 (PR-3.3) — the per-seat grader-output store.

One table:

  forecast_seat_outputs — one row per (symbol, region, run_ts, seat_id, pack
                    content_hash). Each row is a single grader seat's PRICE-BLIND
                    verdict on one blind evidence pack: driver `notches` (tier-
                    capped 0.25σ shifts, each citing claim_ids), per-driver
                    `p_exceed` probabilities, a 4-8Q `fundamental_path`
                    (RELATIVE/normalized quantiles — never a dollar), and
                    `falsifiers` (candidate {metric, threshold, deadline}).

CRITICAL INVARIANTS (the novel core of the redesign):
  1. A seat NEVER sees a price/target/rating — it consumes only a BLIND pack.
  2. A seat's output has NO price-typed column. There is deliberately no
     price/target/upside/fair-value column in this table — the schema itself
     enforces that a seat cannot persist a valuation number. Notches +
     probabilities + relative paths only.

The row is keyed so PR-3.4's aggregator can read ALL seats for one (symbol,
run_ts) and combine their notches → posterior driver distributions. The pack
`content_hash` ties every seat in a run to the exact immutable evidence they
graded (reproducibility / replay). `clipped`/`dropped` counts record the
deterministic validator's work (over-cap notches clipped, uncited notches
dropped) so the aggregator can weight/audit seats. `seat_kind`
(llm|deterministic), `model_id`, `ok`, `abstained` describe provenance.

Written by app/engines/expectations/forecast_seats.py. Ship-dark behind
XE_SEATS_ENABLED (default off) — the per-seat functions are pure + safe-on;
the flag only gates the batch persistence path.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    # Dialect-aware boolean defaults: Postgres rejects an INTEGER default on a
    # BOOLEAN column (aborts the release_command migration); SQLite maps
    # BOOLEAN→INTEGER so `true`/`false` literals are fine there too.
    bool_true = "1" if is_sqlite else "true"
    bool_false = "0" if is_sqlite else "false"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS forecast_seat_outputs (
          id                  {pk},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          run_ts              {ts_type} NOT NULL,
          seat_id             TEXT NOT NULL,
          seat_kind           TEXT NOT NULL DEFAULT 'deterministic',
          model_id            TEXT,
          pack_content_hash   TEXT,
          -- PRICE-BLIND OUTPUTS ONLY. No price/target/upside/fair-value column
          -- exists by design: a seat cannot persist a valuation number.
          notches_json        {json_type},
          p_exceed_json       {json_type},
          fundamental_path_json {json_type},
          falsifiers_json     {json_type},
          -- validator bookkeeping
          clipped_count       INTEGER NOT NULL DEFAULT 0,
          dropped_count       INTEGER NOT NULL DEFAULT 0,
          -- provenance / status
          ok                  {bool_type} NOT NULL DEFAULT {bool_true},
          abstained           {bool_type} NOT NULL DEFAULT {bool_false},
          abstain_reason      TEXT,
          seat_version        TEXT NOT NULL DEFAULT 'forecast_seats:v1',
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))

    # (symbol, region, run_ts, seat_id) is the idempotent upsert key — a re-run
    # of the same seat within the same run overwrites its row.
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_forecast_seat_outputs_key "
        "ON forecast_seat_outputs(symbol, region, run_ts, seat_id)"
    )
    # The aggregator (PR-3.4) reads ALL seats for a (symbol, region, run_ts):
    # index that access pattern.
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forecast_seat_outputs_run "
            "ON forecast_seat_outputs(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forecast_seat_outputs_run "
            "ON forecast_seat_outputs(symbol, region, run_ts DESC)"
        )
    # Replay / audit by the exact pack that was graded.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_forecast_seat_outputs_pack "
        "ON forecast_seat_outputs(pack_content_hash)"
    )

    # ── Stage-B retrieval-determinism support: cached evidence-retrieval
    # queries. evidence_retrieval._gen_queries calls Haiku, which is
    # non-deterministic → different snippets per call → a different pack
    # content_hash each run, which breaks the immutable pack store's dedup and
    # any replay/perturbation reproducibility. This table caches the resolved
    # queries keyed by a DETERMINISTIC hash of (symbol, as_of, sector,
    # surfaces): the first call persists them, every later call for the same
    # inputs reuses them → identical snippets → identical content_hash. Pure
    # cache — safe to truncate; a miss just re-generates.
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS evidence_query_cache (
          input_hash   TEXT PRIMARY KEY,
          symbol       TEXT NOT NULL,
          as_of_key    TEXT NOT NULL DEFAULT 'now',
          queries_json {json_type} NOT NULL,
          created_at   {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_evidence_query_cache_sym "
        "ON evidence_query_cache(symbol)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS evidence_query_cache")
    _safe(conn, "DROP TABLE IF EXISTS forecast_seat_outputs")
