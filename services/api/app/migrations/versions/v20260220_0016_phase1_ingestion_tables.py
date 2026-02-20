from __future__ import annotations

from sqlalchemy import text


def _create_finra_short_interest(conn, *, ts_type: str, now_expr: str, json_type: str) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS finra_short_interest (
              row_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              settlement_date {ts_type} NOT NULL,
              symbol TEXT NOT NULL,
              current_short_interest DOUBLE PRECISION NULL,
              previous_short_interest DOUBLE PRECISION NULL,
              average_daily_volume DOUBLE PRECISION NULL,
              days_to_cover DOUBLE PRECISION NULL,
              payload_json {json_type} NULL,
              source_ref TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_finra_short_interest_scope
            ON finra_short_interest (region, settlement_date, symbol)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_finra_short_interest_symbol_time
            ON finra_short_interest (symbol, settlement_date DESC)
            """
        )
    )


def _create_finra_daily_short_volume(conn, *, ts_type: str, now_expr: str, json_type: str) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS finra_daily_short_volume (
              row_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              date {ts_type} NOT NULL,
              symbol TEXT NOT NULL,
              short_volume DOUBLE PRECISION NULL,
              short_exempt_volume DOUBLE PRECISION NULL,
              total_volume DOUBLE PRECISION NULL,
              market TEXT NULL,
              reporting_facility TEXT NULL,
              payload_json {json_type} NULL,
              source_ref TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_finra_daily_short_volume_scope
            ON finra_daily_short_volume (region, date, symbol, COALESCE(market, ''), COALESCE(reporting_facility, ''))
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_finra_daily_short_volume_symbol_time
            ON finra_daily_short_volume (symbol, date DESC)
            """
        )
    )


def _create_finra_ats_transparency(conn, *, ts_type: str, now_expr: str, json_type: str) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS finra_ats_transparency (
              row_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              date {ts_type} NOT NULL,
              symbol TEXT NOT NULL,
              ats_volume DOUBLE PRECISION NULL,
              total_volume DOUBLE PRECISION NULL,
              mpid TEXT NULL,
              summary_type TEXT NULL,
              payload_json {json_type} NULL,
              source_ref TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_finra_ats_transparency_scope
            ON finra_ats_transparency (region, date, symbol, COALESCE(mpid, ''), COALESCE(summary_type, ''))
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_finra_ats_transparency_symbol_time
            ON finra_ats_transparency (symbol, date DESC)
            """
        )
    )


def _create_sec_ftd(conn, *, ts_type: str, now_expr: str, json_type: str) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS sec_fails_to_deliver (
              row_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              settlement_date {ts_type} NOT NULL,
              cusip TEXT NULL,
              symbol TEXT NULL,
              quantity DOUBLE PRECISION NULL,
              price DOUBLE PRECISION NULL,
              description TEXT NULL,
              source_file TEXT NULL,
              payload_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_sec_fails_to_deliver_scope
            ON sec_fails_to_deliver (region, settlement_date, COALESCE(cusip, ''), COALESCE(symbol, ''))
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_sec_fails_to_deliver_symbol_time
            ON sec_fails_to_deliver (symbol, settlement_date DESC)
            """
        )
    )


def _create_macro_table(conn, *, table_name: str, ts_type: str, now_expr: str, json_type: str) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {table_name} (
              row_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              series_id TEXT NOT NULL,
              date {ts_type} NOT NULL,
              value DOUBLE PRECISION NULL,
              payload_json {json_type} NULL,
              source_ref TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            f"""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_{table_name}_scope
            ON {table_name} (region, series_id, date)
            """
        )
    )
    conn.execute(
        text(
            f"""
            CREATE INDEX IF NOT EXISTS idx_{table_name}_date
            ON {table_name} (date DESC)
            """
        )
    )


def _create_cftc_table(conn, *, ts_type: str, now_expr: str, json_type: str) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS macro_cftc_cot (
              row_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              market_code TEXT NULL,
              market_name TEXT NOT NULL,
              report_date {ts_type} NOT NULL,
              open_interest DOUBLE PRECISION NULL,
              payload_json {json_type} NULL,
              source_ref TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_cftc_cot_scope
            ON macro_cftc_cot (region, report_date, market_name, COALESCE(market_code, ''))
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_macro_cftc_cot_date
            ON macro_cftc_cot (report_date DESC)
            """
        )
    )


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"

    _create_finra_short_interest(conn, ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_finra_daily_short_volume(conn, ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_finra_ats_transparency(conn, ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_sec_ftd(conn, ts_type=ts_type, now_expr=now_expr, json_type=json_type)

    _create_macro_table(conn, table_name="macro_fred_series", ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_macro_table(conn, table_name="macro_bls_series", ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_macro_table(conn, table_name="macro_bea_series", ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_macro_table(conn, table_name="macro_treasury_series", ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_macro_table(conn, table_name="macro_fed_h15", ts_type=ts_type, now_expr=now_expr, json_type=json_type)
    _create_cftc_table(conn, ts_type=ts_type, now_expr=now_expr, json_type=json_type)
