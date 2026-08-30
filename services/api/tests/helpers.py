# tests/helpers.py
"""Reusable seeding helpers for Dawo backend tests."""
from __future__ import annotations

import functools
import importlib
import json
import pathlib
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine


def ts_ago(hours: float = 0, days: float = 0) -> str:
    """Return an ISO timestamp N hours/days in the past."""
    dt = datetime.now(timezone.utc) - timedelta(hours=hours, days=days)
    return dt.isoformat()


def date_ago(days: int = 0) -> str:
    """Return a date string N days in the past."""
    dt = datetime.now(timezone.utc) - timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


def seed_analyst_ranking(
    conn,
    symbol: str = "AAPL",
    region: str = "us",
    conviction: int = 75,
    analyst_view: str = "POSITIVE",
    upside_pct: float = 15.0,
    target_range: dict | None = None,
    run_ts: str | None = None,
    checklist_json: dict | None = None,
    user_id: str = "test-user",
) -> None:
    """Insert a single analyst_rankings row."""
    if run_ts is None:
        run_ts = ts_ago(hours=2)
    if target_range is None:
        target_range = {"target_low": 140, "target_base": 160, "target_high": 180, "confidence": 0.7}
    conn.execute(
        text("""
            INSERT INTO analyst_rankings
                (symbol, region, analyst_view, conviction, upside_pct, target_range,
                 run_ts, checklist_json, user_id, rank, analyst_score)
            VALUES
                (:sym, :region, :view, :conv, :upside, :tr, :ts, :cl, :uid, 1, 70)
        """),
        {
            "sym": symbol,
            "region": region,
            "view": analyst_view,
            "conv": conviction,
            "upside": upside_pct,
            "tr": json.dumps(target_range),
            "ts": run_ts,
            "cl": json.dumps(checklist_json or {}),
            "uid": user_id,
        },
    )


def seed_market_prices(
    conn,
    symbol: str = "AAPL",
    region: str = "us",
    num_days: int = 100,
    start_price: float = 150.0,
    daily_return: float = 0.001,
) -> None:
    """Insert synthetic daily price data for a symbol."""
    price = start_price
    for i in range(num_days):
        dt = datetime.now(timezone.utc) - timedelta(days=num_days - i)
        conn.execute(
            text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES (:sym, :region, :ts, :c, :vol)
            """),
            {
                "sym": symbol,
                "region": region,
                "ts": dt.strftime("%Y-%m-%d"),
                "c": price,
                "vol": 1_000_000,
            },
        )
        price *= (1 + daily_return)


def seed_portfolio_position(
    conn,
    user_id: str = "test-user",
    account_id: str = "primary",
    symbol: str = "AAPL",
    qty: float = 100,
    avg_cost: float = 120.0,
    mkt_value: float | None = None,
) -> None:
    """Insert a portfolio position."""
    conn.execute(
        text("""
            INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value)
            VALUES (:uid, :aid, :sym, :qty, :cost, :mv)
        """),
        {
            "uid": user_id,
            "aid": account_id,
            "sym": symbol,
            "qty": qty,
            "cost": avg_cost,
            "mv": mkt_value or qty * avg_cost * 1.2,
        },
    )


# ---------------------------------------------------------------------------
# Company archetypes for output sanity tests
# ---------------------------------------------------------------------------

ARCHETYPES = {
    "megacap_stable": {
        "revenue_base": 400e9, "oi_margin": 0.20, "da_pct": 0.03,
        "growth": 0.05, "capex_pct": 0.03, "shares": 15e9,
        "market_cap": 3e12, "price": 200.0, "beta": 1.1,
    },
    "profitability_inflection": {
        "revenue_base": 15e9, "growth": 0.30,
        "oi_margins": [-0.20, -0.15, -0.05, 0.10, 0.15],
        "da_pct": 0.02, "capex_pct": 0.05, "shares": 2e9,
        "market_cap": 150e9, "price": 75.0, "beta": 1.4,
    },
    "mature_value": {
        "revenue_base": 90e9, "oi_margin": 0.25, "da_pct": 0.04,
        "growth": 0.02, "capex_pct": 0.03, "shares": 2.4e9,
        "market_cap": 400e9, "price": 165.0, "beta": 0.7,
    },
    "high_growth_saas": {
        "revenue_base": 3e9, "growth": 0.35,
        "oi_margins": [-0.05, 0.00, 0.05, 0.10, 0.15],
        "da_pct": 0.02, "capex_pct": 0.06, "shares": 350e6,
        "market_cap": 60e9, "price": 170.0, "beta": 1.6,
    },
    "declining_cyclical": {
        "revenue_base": 20e9, "oi_margin": 0.08, "da_pct": 0.05,
        "growth": -0.03, "capex_pct": 0.04, "shares": 500e6,
        "market_cap": 8e9, "price": 16.0, "beta": 1.3,
    },
}


def seed_archetype(conn, archetype: str, symbol: str) -> None:
    """Seed company_facts + screen_results for a company archetype.

    Supported archetypes: megacap_stable, profitability_inflection,
    mature_value, high_growth_saas, declining_cyclical.
    """
    cfg = ARCHETYPES[archetype]
    rev_base = cfg["revenue_base"]
    growth = cfg["growth"]
    da_pct = cfg["da_pct"]
    capex_pct = cfg["capex_pct"]
    shares = cfg["shares"]

    # Per-year OI margins: either constant or a list
    margins = cfg.get("oi_margins")
    if margins is None:
        margins = [cfg["oi_margin"]] * 5

    for i in range(5):
        yr = 2019 + i
        pe = f"{yr}-12-31"
        rev = rev_base * ((1 + growth) ** i)
        oi = rev * margins[i]
        facts = [
            ("Revenues", "USD", rev),
            ("OperatingIncomeLoss", "USD", oi),
            ("DepreciationDepletionAndAmortization", "USD", rev * da_pct),
            ("PaymentsToAcquirePropertyPlantAndEquipment", "USD", rev * capex_pct),
            ("CommonStockSharesOutstanding", "shares", shares),
        ]
        for concept, unit, value in facts:
            conn.execute(
                text(
                    "INSERT INTO company_facts "
                    "(symbol, concept, unit, value, period_end, fy, fp, form) "
                    "VALUES (:s, :c, :u, :v, :pe, :fy, 'FY', '10-K')"
                ),
                {"s": symbol, "c": concept, "u": unit, "v": value, "pe": pe, "fy": yr},
            )

    # screen_results
    conn.execute(
        text(
            "INSERT INTO screen_results "
            "(symbol, region, market_cap, price, beta, run_ts) "
            "VALUES (:s, 'us', :mc, :p, :b, '2026-04-01')"
        ),
        {"s": symbol, "mc": cfg["market_cap"], "p": cfg["price"], "b": cfg.get("beta")},
    )

    # symbol_enrichment for beta
    if cfg.get("beta"):
        conn.execute(
            text(
                "INSERT INTO symbol_enrichment (symbol, beta) VALUES (:s, :b)"
            ),
            {"s": symbol, "b": cfg["beta"]},
        )


def seed_analysis_packet(
    conn,
    symbol: str = "AAPL",
    region: str = "us",
    user_id: str = "test-user",
    checklist_json: dict | None = None,
    run_ts: str | None = None,
    packet_id: str | None = None,
) -> None:
    """Insert an analyst_analysis_packets row (used by shared_fundamentals_analyst)."""
    if run_ts is None:
        run_ts = ts_ago(hours=1)
    if packet_id is None:
        packet_id = f"pkt-{symbol}-{run_ts}"
    if checklist_json is None:
        checklist_json = {
            "signals_merged": {"pe_ratio": 25.5, "revenue_growth": 0.12},
            "facts_availability": {"has_10k": True, "has_10q": True},
            "data_quality": {"score_0_100": 78},
            "red_flags": ["high_accruals_ratio"],
        }
    conn.execute(
        text("""
            INSERT INTO analyst_analysis_packets
                (packet_id, symbol, region, user_id, run_ts, checklist_json, thesis, risks)
            VALUES
                (:pid, :sym, :region, :uid, :ts, :cl, :thesis, :risks)
        """),
        {
            "pid": packet_id,
            "sym": symbol,
            "region": region,
            "uid": user_id,
            "ts": run_ts,
            "cl": json.dumps(checklist_json),
            "thesis": "Strong fundamentals with growth potential.",
            "risks": "Valuation premium relative to sector.",
        },
    )


# ---------------------------------------------------------------------------
# Canonical `analyst_research` DDL for SQLite fixtures
# ---------------------------------------------------------------------------
#
# `analyst_research` is created by a Postgres-ONLY migration
# (app/migrations/versions/v20260724_0228_analyst_tables_ddl.py) — that
# migration deliberately no-ops on SQLite, so `run_migrations()` leaves the
# table absent in tests and every fixture that needs it has to create its own.
# That used to mean ~37 hand-written, independently drifting copies: when a
# column was added to the real table, whichever fixture happened to exercise
# the real write path (app/engines/analyst_modules/persistence.py) failed with
# "table analyst_research has no column named X" while the other ~36 passed,
# so the breakage looked unrelated to the change that caused it.
#
# `create_analyst_research_table()` is the single definition. It DERIVES its
# column list from the migration itself (see `_canonical_analyst_research_ddl`),
# so the fixture shape cannot drift from the Postgres shape — adding a column
# to the migration adds it here on the next test run, with no fixture edits.

_ANALYST_RESEARCH_MIGRATION = "app.migrations.versions.v20260724_0228_analyst_tables_ddl"

# Postgres type/spelling -> SQLite equivalent. Applied to whole tokens only.
_PG_TO_SQLITE = (
    ("BIGINT GENERATED ALWAYS AS IDENTITY", "INTEGER"),
    ("TIMESTAMPTZ", "TEXT"),
    ("TIMESTAMP WITH TIME ZONE", "TEXT"),
    ("JSONB", "TEXT"),
    ("DOUBLE PRECISION", "REAL"),
    ("now()", "CURRENT_TIMESTAMP"),
)


class _SqlRecorder:
    """A stand-in `conn` that records SQL instead of running it.

    Reports the Postgres dialect so the migration takes its real branch (it
    returns early on SQLite) and we capture the canonical column list.
    """

    class _Engine:
        class _Dialect:
            name = "postgresql"

        dialect = _Dialect()

    engine = _Engine()

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement, *args, **kwargs):
        self.statements.append(str(statement))
        return None

    def begin_nested(self):
        """Migrations wrap each statement in a savepoint via `_safe()`."""
        class _Savepoint:
            def __enter__(self_inner): return self_inner
            def __exit__(self_inner, *exc): return False
        return _Savepoint()


def _split_top_level(body: str) -> list[str]:
    """Split a CREATE TABLE body on commas that are not inside parentheses."""
    parts, depth, cur = [], 0, ""
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _pg_column_to_sqlite(column_def: str) -> str:
    """Translate one Postgres column definition into its SQLite equivalent.

    NOT NULL is dropped on purpose: the fixture exists to guarantee the set of
    COLUMNS matches production, not to re-enforce production's constraints.
    Fixtures historically inserted partial rows and must keep working.
    """
    out = " ".join(column_def.split())
    for pg, lite in _PG_TO_SQLITE:
        out = re.sub(re.escape(pg), lite, out, flags=re.IGNORECASE)
    out = re.sub(r"\bNOT\s+NULL\b", "", out, flags=re.IGNORECASE)
    # SQLite only allows AUTOINCREMENT on `INTEGER PRIMARY KEY`.
    out = re.sub(
        r"\bINTEGER\s+PRIMARY\s+KEY\b",
        "INTEGER PRIMARY KEY AUTOINCREMENT",
        out,
        flags=re.IGNORECASE,
    )
    return " ".join(out.split())


@functools.lru_cache(maxsize=None)
def _canonical_analyst_research_ddl() -> tuple[str, ...]:
    """Return the canonical `analyst_research` column definitions, SQLite-typed.

    Derived from the real migration rather than hand-maintained:

      1. Run the migration's `upgrade()` against a recorder that claims the
         Postgres dialect, and pull the `CREATE TABLE analyst_research` body.
      2. Scan every migration for `ALTER TABLE analyst_research ADD COLUMN`
         and append any column the CREATE does not already define — that is
         how columns added AFTER the adoption migration land here for free.
      3. Translate Postgres types to their SQLite equivalents.
    """
    recorder = _SqlRecorder()
    importlib.import_module(_ANALYST_RESEARCH_MIGRATION).upgrade(recorder)

    body = None
    for statement in recorder.statements:
        match = re.search(
            r"CREATE TABLE IF NOT EXISTS analyst_research\s*\(", statement, re.I
        )
        if not match:
            continue
        start = match.end() - 1
        depth = 0
        for i in range(start, len(statement)):
            if statement[i] == "(":
                depth += 1
            elif statement[i] == ")":
                depth -= 1
                if depth == 0:
                    body = statement[start + 1 : i]
                    break
        break
    if body is None:  # pragma: no cover - only if the migration is gutted
        raise RuntimeError(
            f"{_ANALYST_RESEARCH_MIGRATION} no longer emits a CREATE TABLE for "
            "analyst_research; tests/helpers.py can no longer derive its shape."
        )

    columns = [_pg_column_to_sqlite(part) for part in _split_top_level(body)]
    seen = {c.split()[0].lower() for c in columns}

    versions_dir = pathlib.Path(__file__).resolve().parents[1] / "app" / "migrations" / "versions"
    alter_re = re.compile(
        r"ALTER\s+TABLE\s+analyst_research\s+ADD\s+COLUMN\s+"
        r"(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)\s+([^\"']+)",
        re.I,
    )

    def _add(name: str, coltype: str) -> None:
        if name.lower() in seen:
            return
        # An UNRESOLVED f-string placeholder. Pass 1 reads source text, so
        # `ADD COLUMN required_growth_pctile {real}` captures the literal
        # "{real}" and emits DDL SQLite rejects with `unrecognized token: "{"`.
        # Drop it here and let pass 2, which executes the migration and
        # resolves the type, supply the real definition.
        if "{" in coltype or "{" in name:
            return
        seen.add(name.lower())
        columns.append(_pg_column_to_sqlite(f"{name} {coltype}"))

    for path in sorted(versions_dir.glob("*.py")):
        text_src = path.read_text()

        # PASS 1 -- literal SQL in the source. Cheap and safe.
        for name, coltype in alter_re.findall(text_src):
            _add(name, coltype)

        # PASS 2 -- EXECUTE the migration against the recorder, so statements
        # built at runtime resolve. v20260829_0264 writes
        # `ALTER TABLE {table} ADD COLUMN view_basis TEXT` in a loop over
        # ("analyst_research", "verdict_outcomes"); the literal scan cannot see
        # a table name that only exists at runtime, and silently missed the
        # column -- which is the exact drift this helper exists to prevent.
        # Best-effort: a migration that reads query results (the recorder
        # returns None) raises, and pass 1 still covers it.
        if "analyst_research" not in text_src or "ADD COLUMN" not in text_src:
            continue
        try:
            module = importlib.import_module(
                f"app.migrations.versions.{path.stem}")
            rec = _SqlRecorder()
            module.upgrade(rec)
        except Exception:
            continue
        for statement in rec.statements:
            for name, coltype in alter_re.findall(statement):
                _add(name, coltype)

    return tuple(columns)


def _execute_ddl(conn_or_engine, statements: list[str]) -> None:
    """Run DDL against either a Connection or an Engine."""
    if isinstance(conn_or_engine, Engine):
        with conn_or_engine.begin() as conn:
            for sql in statements:
                conn.execute(text(sql))
        return
    for sql in statements:
        conn_or_engine.execute(text(sql))


def create_analyst_research_table(
    conn,
    *,
    extra_columns: dict[str, str] | None = None,
    unique_run_symbol: bool = True,
) -> None:
    """Create the canonical SQLite `analyst_research` table for a test fixture.

    `analyst_research` is Postgres-only in the migration runner, so SQLite
    fixtures must create it themselves — use this instead of hand-writing a
    CREATE TABLE, so the shape stays tied to the real one.

    Accepts a Connection or an Engine; the caller keeps its own transaction
    handling. Idempotent (`IF NOT EXISTS`).

    Args:
        extra_columns: additional `{name: sqlite_type}` columns for fixtures
            that pin a non-production shape. Prefer not to use this.
        unique_run_symbol: emit the UNIQUE (run_ts, symbol) index that
            production has and that the writer's `ON CONFLICT (run_ts, symbol)`
            in analyst_modules/persistence.py depends on.
    """
    columns = list(_canonical_analyst_research_ddl())
    if extra_columns:
        defined = {c.split()[0].lower() for c in columns}
        for name, coltype in extra_columns.items():
            if name.lower() not in defined:
                columns.append(f"{name} {coltype}")

    statements = [
        "CREATE TABLE IF NOT EXISTS analyst_research (\n  "
        + ",\n  ".join(columns)
        + "\n)"
    ]
    if unique_run_symbol:
        statements.append(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_analyst_run_symbol "
            "ON analyst_research (run_ts, symbol)"
        )
    _execute_ddl(conn, statements)


# The pre-canonical `_json`-suffixed shape. Two eval fixtures pin it on
# purpose: app/evals/numeric_consistency.py probes for `target_range` FIRST and
# falls back to `target_range_json`, so those tests only exercise the fallback
# branch if the canonical names are ABSENT. Kept here (rather than duplicated
# in each file) so the variant is at least defined once, and visibly labelled
# as not matching production.
_LEGACY_JSON_ANALYST_RESEARCH_COLUMNS = (
    "id INTEGER PRIMARY KEY AUTOINCREMENT",
    "symbol TEXT",
    "name TEXT",
    "user_id TEXT",
    "region TEXT DEFAULT 'us'",
    "run_ts TEXT",
    "analyst_view TEXT",
    "conviction REAL",
    "summary TEXT",
    "why_now TEXT",
    "thesis TEXT",
    "risks TEXT",
    "key_risks_json TEXT",
    "probability_bull REAL",
    "primary_risk TEXT",
    "key_disagreements TEXT",
    "checklist_json TEXT",
    "model_version TEXT",
    "upside_pct REAL",
    "target_range_json TEXT",
    "signals_json TEXT",
    "price_signals_json TEXT",
    "valuation_gap_json TEXT",
    "evidence_ids_json TEXT",
    "evidence_quotes_json TEXT",
    "sell_side_json TEXT",
    "consensus_comparison_json TEXT",
    "price_snapshot_json TEXT",
    "sector TEXT",
)


def create_legacy_json_analyst_research_table(conn) -> None:
    """Create the legacy `_json`-suffixed `analyst_research` shape.

    NOT the production shape — see `_LEGACY_JSON_ANALYST_RESEARCH_COLUMNS`.
    Only for fixtures that deliberately exercise the `_json` fallback branch
    of app/evals/numeric_consistency.py. New fixtures want
    `create_analyst_research_table()`.
    """
    _execute_ddl(
        conn,
        [
            "CREATE TABLE IF NOT EXISTS analyst_research (\n  "
            + ",\n  ".join(_LEGACY_JSON_ANALYST_RESEARCH_COLUMNS)
            + "\n)"
        ],
    )
