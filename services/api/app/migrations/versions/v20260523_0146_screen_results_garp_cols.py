"""screen_results: row_kind separator + literal GARP metric columns.

Two related screener fixes (2026-05-23):

A2 — `row_kind` (default 'factor'). screen_results was overloaded: the nightly
factor screener writes ~499 rows with full factor scores, while
`_quick_profile_enrich` (portfolio import) writes per-symbol profile stubs with
NULL factor scores but a FRESH run_ts — which could win MAX(run_ts) and starve
factor consumers. Consumers are now guarded with `score_total IS NOT NULL`;
this column makes the distinction explicit and self-documenting. Backfills
existing stub rows (score_total IS NULL) to 'profile'.

B — `peg`, `roic`, `eps_growth` (REAL). The NL screener previously mapped
GARP / "PEG < 1.5" / "ROIC >= 12%" / "EPS growth >= 15%" to growth/value factor
proxies because the literal ratios weren't stored. These columns let the
factor run persist them (from FMP ratios / key-metrics) so the screener can
filter on the real numbers. `roe` already exists.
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
    # A2 — explicit row-kind separator.
    _safe(conn, "ALTER TABLE screen_results ADD COLUMN row_kind TEXT DEFAULT 'factor'")
    # Mark existing profile-enrich stubs (no factor scores) as 'profile'.
    _safe(conn, "UPDATE screen_results SET row_kind = 'profile' WHERE score_total IS NULL")

    # B — literal GARP metric columns (NULL on legacy rows; the factor run
    # populates them going forward).
    _safe(conn, "ALTER TABLE screen_results ADD COLUMN peg REAL")
    _safe(conn, "ALTER TABLE screen_results ADD COLUMN roic REAL")
    _safe(conn, "ALTER TABLE screen_results ADD COLUMN eps_growth REAL")
