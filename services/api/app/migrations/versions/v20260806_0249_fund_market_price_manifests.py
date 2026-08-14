"""Immutable normalized market-price snapshots and manifests."""

from __future__ import annotations

from sqlalchemy import text


def dialect_types(dialect_name: str) -> dict[str, str]:
    return {
        "timestamp": "TEXT" if dialect_name == "sqlite" else "TIMESTAMPTZ",
        "date": "TEXT" if dialect_name == "sqlite" else "DATE",
        "json": "TEXT" if dialect_name == "sqlite" else "JSONB",
        "boolean": "INTEGER" if dialect_name == "sqlite" else "BOOLEAN",
        "false": "0" if dialect_name == "sqlite" else "FALSE",
        "now": "CURRENT_TIMESTAMP" if dialect_name == "sqlite" else "now()",
    }


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    types = dialect_types(conn.engine.dialect.name)
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_market_price_manifests (
          manifest_hash                           TEXT PRIMARY KEY,
          research_profile_id                     TEXT NOT NULL,
          provider_id                             TEXT NOT NULL,
          retrieval_batch_id                      TEXT NOT NULL,
          as_of_date                              {types['date']} NOT NULL,
          symbols_json                            {types['json']} NOT NULL,
          request_contract_json                   {types['json']} NOT NULL,
          provider_package_version                TEXT NOT NULL,
          extractor_code_hash                     TEXT NOT NULL,
          normalized_provider_extract_hash        TEXT NOT NULL,
          dataset_hash                            TEXT NOT NULL,
          row_count                               INTEGER NOT NULL,
          archive_class                           TEXT NOT NULL,
          raw_provider_response_payloads_retained {types['boolean']} NOT NULL DEFAULT {types['false']},
          historical_pit_authority                 {types['boolean']} NOT NULL DEFAULT {types['false']},
          manifest_json                           {types['json']} NOT NULL,
          status                                  TEXT NOT NULL,
          created_at                              {types['timestamp']} NOT NULL DEFAULT {types['now']},
          UNIQUE (research_profile_id, retrieval_batch_id),
          CHECK (length(manifest_hash) = 64),
          CHECK (length(extractor_code_hash) = 64),
          CHECK (length(normalized_provider_extract_hash) = 64),
          CHECK (length(dataset_hash) = 64),
          CHECK (provider_id = 'yfinance'),
          CHECK (row_count > 0),
          CHECK (archive_class = 'normalized_provider_extract'),
          CHECK (raw_provider_response_payloads_retained = {types['false']}),
          CHECK (historical_pit_authority = {types['false']}),
          CHECK (status = 'sealed_research_proxy_zero_authority')
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_market_price_snapshot_rows (
          manifest_hash             TEXT NOT NULL,
          row_hash                  TEXT NOT NULL,
          symbol                    TEXT NOT NULL,
          provider_symbol           TEXT NOT NULL,
          provider_id               TEXT NOT NULL,
          region                    TEXT NOT NULL,
          observation_date          {types['date']} NOT NULL,
          archive_retrieved_at       {types['timestamp']} NOT NULL,
          currency                  TEXT NOT NULL,
          close_tr                  TEXT NOT NULL,
          adjustment_basis          TEXT NOT NULL,
          normalized_extract_hash   TEXT NOT NULL,
          PRIMARY KEY (manifest_hash, symbol, observation_date),
          UNIQUE (manifest_hash, row_hash),
          FOREIGN KEY (manifest_hash) REFERENCES fund_market_price_manifests(manifest_hash),
          CHECK (length(row_hash) = 64),
          CHECK (length(normalized_extract_hash) = 64),
          CHECK (provider_id = 'yfinance'),
          CHECK (region = 'us'),
          CHECK (currency = 'USD'),
          CHECK (adjustment_basis = 'split_and_dividend_adjusted_total_return_proxy')
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_fund_market_price_snapshot_scope "
        "ON fund_market_price_snapshot_rows(manifest_hash,symbol,observation_date)"
    ))
    if is_sqlite:
        for table_name, message in (
            ("fund_market_price_manifests", "sealed market-price manifests are immutable"),
            ("fund_market_price_snapshot_rows", "market-price snapshot rows are append-only"),
        ):
            for operation in ("UPDATE", "DELETE"):
                conn.execute(text(f"""
                    CREATE TRIGGER IF NOT EXISTS trg_{table_name}_no_{operation.lower()}
                    BEFORE {operation} ON {table_name}
                    BEGIN
                      SELECT RAISE(ABORT, '{message}');
                    END
                """))
    else:
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION reject_fund_market_price_mutation()
            RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION 'sealed market-price evidence is immutable';
            END;
            $$ LANGUAGE plpgsql
        """))
        for table_name in ("fund_market_price_manifests", "fund_market_price_snapshot_rows"):
            trigger_name = f"trg_{table_name}_immutable"
            conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger_name} ON {table_name}"))
            conn.execute(text(f"""
                CREATE TRIGGER {trigger_name}
                BEFORE UPDATE OR DELETE ON {table_name}
                FOR EACH ROW EXECUTE FUNCTION reject_fund_market_price_mutation()
            """))


def downgrade(conn) -> None:
    return None
