"""Advised-wealth review workspace.

The existing transition tables remain the durable investment-decision record.
These tables add the client-owned context around that record: the human
relationship, a review cycle, its agenda, adviser proposals, commitments, and
an append-only activity trail.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wealth_relationships (
          id                TEXT PRIMARY KEY,
          user_id           TEXT NOT NULL UNIQUE,
          management_style  TEXT NOT NULL DEFAULT 'advised',
          adviser_name      TEXT,
          firm_name         TEXT,
          adviser_email     TEXT,
          base_currency     TEXT NOT NULL DEFAULT 'USD',
          review_cadence    TEXT NOT NULL DEFAULT 'quarterly',
          next_review_at    {ts},
          status            TEXT NOT NULL DEFAULT 'active',
          created_at        {ts} NOT NULL DEFAULT {now},
          updated_at        {ts} NOT NULL DEFAULT {now}
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wealth_reviews (
          id                TEXT PRIMARY KEY,
          user_id           TEXT NOT NULL,
          relationship_id   TEXT,
          title             TEXT NOT NULL,
          scheduled_for     {ts},
          status            TEXT NOT NULL DEFAULT 'preparing',
          meeting_notes     TEXT,
          outcome_summary   TEXT,
          completed_at      {ts},
          created_at        {ts} NOT NULL DEFAULT {now},
          updated_at        {ts} NOT NULL DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_wealth_reviews_user_status "
        "ON wealth_reviews(user_id, status, updated_at)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wealth_review_items (
          id                TEXT PRIMARY KEY,
          review_id         TEXT NOT NULL,
          user_id           TEXT NOT NULL,
          item_type         TEXT NOT NULL,
          title             TEXT NOT NULL,
          detail            TEXT,
          source_ref        TEXT,
          owner_role        TEXT NOT NULL DEFAULT 'client',
          status            TEXT NOT NULL DEFAULT 'open',
          sort_order        INTEGER NOT NULL DEFAULT 0,
          due_at            {ts},
          created_at        {ts} NOT NULL DEFAULT {now},
          updated_at        {ts} NOT NULL DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_wealth_review_items_review "
        "ON wealth_review_items(user_id, review_id, item_type, status, sort_order)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wealth_proposals (
          id                TEXT PRIMARY KEY,
          review_id         TEXT NOT NULL,
          user_id           TEXT NOT NULL,
          title             TEXT NOT NULL,
          source_filename   TEXT,
          source_format     TEXT,
          source_text       TEXT,
          extraction_status TEXT NOT NULL DEFAULT 'review_required',
          unresolved_notes  TEXT,
          status            TEXT NOT NULL DEFAULT 'draft',
          created_at        {ts} NOT NULL DEFAULT {now},
          updated_at        {ts} NOT NULL DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_wealth_proposals_review "
        "ON wealth_proposals(user_id, review_id, updated_at)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wealth_access_grants (
          id                TEXT PRIMARY KEY,
          user_id           TEXT NOT NULL,
          relationship_id   TEXT,
          invite_email      TEXT NOT NULL,
          role              TEXT NOT NULL DEFAULT 'adviser',
          status            TEXT NOT NULL DEFAULT 'pending',
          token_hash        TEXT,
          expires_at        {ts},
          accepted_at       {ts},
          revoked_at        {ts},
          created_at        {ts} NOT NULL DEFAULT {now},
          updated_at        {ts} NOT NULL DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_wealth_access_grants_user "
        "ON wealth_access_grants(user_id, status, created_at)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wealth_review_events (
          id                TEXT PRIMARY KEY,
          user_id           TEXT NOT NULL,
          review_id         TEXT,
          event_type        TEXT NOT NULL,
          actor_role        TEXT NOT NULL DEFAULT 'client',
          entity_type       TEXT,
          entity_id         TEXT,
          metadata_json     TEXT,
          created_at        {ts} NOT NULL DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_wealth_review_events_user "
        "ON wealth_review_events(user_id, review_id, created_at)"
    ))
