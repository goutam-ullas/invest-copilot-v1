"""Scope the signal forward ledger so an exploratory run cannot burn an anchor.

THE DEFECT. `ledger_seal_commitments` is keyed (ledger, anchor, model_version,
scope) — scope is already a discriminator — but `_compute_signal_digest` hashes
EVERY row at (anchor, model_version) and ignores it. So a 3-name smoke run and the
47-name real run at the same anchor cannot be told apart: the second seal changes
the digest the first one committed to, and the first anchor permanently reports
`verified=False`. Nothing was tampered with; the digest simply could not express
"these rows" versus "those rows".

Measured 2026-07-31: exactly this happened. A smoke run sealed anchor 2026-07-31
at n=2/2/1 across three arms, which blocked the full run at the same date.

THE FIX. Give the ledger rows a `scope` and let each seal cover the row set it
actually committed to.

WHY EXISTING SEALS KEEP VERIFYING — the property that matters most here, since this
table backs a published track record:
  * every existing row defaults to scope='' ;
  * `_compute_signal_digest` defaults to scope='' ;
  * so the row set behind every historical digest is UNCHANGED, byte for byte.
`scope` is deliberately NOT added to `_DIGEST_COLUMNS` nor to the canonical string:
changing the digest recipe would make every historical seal look tampered with,
which is the exact failure this migration exists to prevent.

The unique index has to widen too. It was (symbol, region, anchor_date,
model_version), so the same symbol could not exist under two scopes — and the
writer's DELETE-then-INSERT would have silently removed the sealed smoke row for
any overlapping name.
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

    # Table may not exist yet on a fresh DB — forward_ledger._ensure_table creates
    # it lazily. Nothing to do in that case; _ensure_table builds the new shape.
    try:
        exists = conn.execute(text(
            "SELECT 1 FROM information_schema.tables WHERE table_name='signal_forward_ledger'"
            if not is_sqlite else
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='signal_forward_ledger'"
        )).fetchone()
    except Exception:
        exists = None
    if not exists:
        return

    _safe(conn, "ALTER TABLE signal_forward_ledger ADD COLUMN scope TEXT DEFAULT ''")
    # Existing rows: NULL -> '' so the default-scope digest covers exactly the rows
    # it covered before. A NULL here would drop rows out of `scope=''` and silently
    # change every historical digest.
    _safe(conn, "UPDATE signal_forward_ledger SET scope='' WHERE scope IS NULL")

    # Widen the uniqueness key. Dropped and recreated rather than left alone: with
    # the old key, writing a symbol under a second scope collides, and the writer's
    # DELETE-then-INSERT would remove the sealed row instead of coexisting with it.
    # Create the WIDER index under a new name FIRST, then drop the narrow one.
    # Dropping first would leave a window with no uniqueness constraint at all, and
    # reusing the same name would make the operation non-idempotent.
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_sfl_key_scoped ON "
                "signal_forward_ledger(symbol, region, anchor_date, model_version, scope)")
    _safe(conn, "DROP INDEX IF EXISTS ux_sfl_key")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_sfl_scope ON "
                "signal_forward_ledger(anchor_date, model_version, scope)")
