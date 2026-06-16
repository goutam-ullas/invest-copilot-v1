# app/migrations/versions/v20260616_0181_superinvestor.py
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_true = "1" if is_sqlite else "TRUE"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS superinvestor_filers (
          cik             TEXT PRIMARY KEY,
          name            TEXT NOT NULL,
          slug            TEXT NOT NULL,
          style           TEXT,
          notable_for     TEXT,
          active          {bool_type} DEFAULT {bool_true},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS superinvestor_holdings (
          institution_cik TEXT NOT NULL,
          symbol          TEXT NOT NULL,
          period_date     TEXT NOT NULL,
          shares          INTEGER,
          value_usd       INTEGER,
          portfolio_pct   REAL,
          change_type     TEXT,
          change_pct      REAL,
          filing_date     TEXT,
          created_at      {ts_type} DEFAULT {now_expr},
          UNIQUE(institution_cik, symbol, period_date)
        )
    """))

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_si_hold_sym_period ON superinvestor_holdings(symbol, period_date)")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_si_hold_cik_period ON superinvestor_holdings(institution_cik, period_date)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_si_hold_sym_period ON superinvestor_holdings(symbol, period_date DESC)")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_si_hold_cik_period ON superinvestor_holdings(institution_cik, period_date DESC)")

    # Seed the curated roster of ~15 superinvestors
    _SEED = [
        ("0001067983", "Berkshire Hathaway", "berkshire", "value", "Warren Buffett — greatest investor of all time"),
        ("0001649339", "Scion Asset Management", "scion", "value", "Michael Burry — The Big Short, deep value contrarian"),
        ("0001061768", "Baupost Group", "baupost", "value", "Seth Klarman — Margin of Safety, distressed/value"),
        ("0001336528", "Pershing Square Capital", "pershing-square", "activist", "Bill Ackman — concentrated activist positions"),
        ("0001173334", "Pabrai Investment Funds", "pabrai", "value", "Mohnish Pabrai — Buffett/Munger disciple, concentrated value"),
        ("0001656456", "Appaloosa Management", "appaloosa", "macro", "David Tepper — distressed debt and macro"),
        ("0001079114", "Greenlight Capital", "greenlight", "value", "David Einhorn — long/short value, famous shorts"),
        ("0001040273", "Third Point", "third-point", "activist", "Dan Loeb — activist, event-driven"),
        ("0001279708", "ValueAct Capital", "valueact", "activist", "ValueAct — constructive activism, board seats"),
        ("0000846222", "Soros Fund Management", "soros", "macro", "George Soros — macro, reflexivity theory"),
        ("0001633917", "Two Sigma Investments", "two-sigma", "quant", "Two Sigma — systematic quant strategies"),
        ("0001056903", "Renaissance Technologies", "renaissance", "quant", "Jim Simons — Medallion Fund, quant legend"),
        ("0001423053", "Citadel Advisors", "citadel", "multi-strat", "Ken Griffin — multi-strategy market maker"),
        ("0001179392", "AQR Capital Management", "aqr", "quant", "Cliff Asness — factor investing pioneer"),
        ("0001603466", "Millennium Management", "millennium", "multi-strat", "Izzy Englander — pod-shop model"),
    ]
    for cik, name, slug, style, notable in _SEED:
        conn.execute(text("""
            INSERT OR IGNORE INTO superinvestor_filers (cik, name, slug, style, notable_for)
            VALUES (:cik, :name, :slug, :style, :notable)
        """) if is_sqlite else text("""
            INSERT INTO superinvestor_filers (cik, name, slug, style, notable_for)
            VALUES (:cik, :name, :slug, :style, :notable)
            ON CONFLICT (cik) DO NOTHING
        """), {"cik": cik, "name": name, "slug": slug, "style": style, "notable": notable})
