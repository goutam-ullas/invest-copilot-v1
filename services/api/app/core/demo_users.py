"""Demo-account identity — the one place that answers "is this a customer?".

Background (2026-07-30). `POST /auth/demo-session` mints an ephemeral UUID per
"Try demo" click. Those UUIDs then acquire an `app_users` row through the normal
`/auth/me` touch path, so on prod 576 of 582 `app_users` rows were demo sessions
while `app_users.is_demo` was `False` on **every** row — the column existed but
was never written. Anything counting `DISTINCT user_id` therefore overstated real
usage by roughly 100x, which is how a research universe came to be built on a
false "579 users hold AAPL" signal (see `app/evals/research_universe.py`, ru:v2).

The write side is fixed in `app/routes/auth.py` (the JWT's `is_demo` claim is now
persisted) and backfilled by migration `v20260730_0233`. This module is the read
side: a cached lookup plus SQL fragments so counting paths, email batches and
per-user fan-out loops can exclude demo sessions consistently instead of each
re-inventing an `email IS NULL` heuristic.

Everything here degrades to "nothing is demo" on error, so a DB hiccup can never
make a real user invisible to a job that iterates users.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Iterable

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Master gate. Default ON: including demo sessions in user counts is a
# measurement bug, not a feature. Set to 0 to restore the pre-fix behaviour
# (every demo session counts as a user) without a deploy.
DEMO_USER_EXCLUSION_ENABLED = os.getenv(
    "DEMO_USER_EXCLUSION_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Per-user answers are cached with a TTL so a fan-out loop doesn't issue one
# query per user. Deliberately NOT a cache of the whole demo cohort: that set
# grows by one entry per "Try demo" click forever, and the hot caller
# (`usage_tracker.check_limit`) only ever asks about one id.
DEMO_USER_CACHE_TTL_SECONDS = int(os.getenv("DEMO_USER_CACHE_TTL_SECONDS", "300"))
DEMO_USER_CACHE_MAX_ENTRIES = int(os.getenv("DEMO_USER_CACHE_MAX_ENTRIES", "10000"))

_lock = threading.Lock()
_cache: dict[str, tuple[bool, float]] = {}


# ---------------------------------------------------------------------------
# SQL fragments — for queries that already join or can subquery `app_users`
# ---------------------------------------------------------------------------

def not_demo_clause(alias: str = "au") -> str:
    """Predicate for a query that already has `app_users` joined as `alias`.

    Returns `"1=1"` when exclusion is disabled so callers can interpolate it
    unconditionally. `COALESCE` keeps rows whose flag predates the column.
    """
    if not DEMO_USER_EXCLUSION_ENABLED:
        return "1=1"
    return f"COALESCE({alias}.is_demo, FALSE) = FALSE"


def not_demo_subquery(user_col: str) -> str:
    """Predicate for a table with its own `user_id`-ish column and no join.

    `app_users.id` is `uuid` on prod while every other table stores the user as
    text, so both sides are cast — an uncast comparison raises
    `operator does not exist: uuid = text` and silently zeroes the batch.
    """
    if not DEMO_USER_EXCLUSION_ENABLED:
        return "1=1"
    return (
        "NOT EXISTS (SELECT 1 FROM app_users _du "
        f"WHERE CAST(_du.id AS TEXT) = CAST({user_col} AS TEXT) "
        "AND COALESCE(_du.is_demo, FALSE) = TRUE)"
    )


# ---------------------------------------------------------------------------
# Python-side lookup — for loops that already hold a list of user ids
# ---------------------------------------------------------------------------

def _cached(user_id: str) -> bool | None:
    with _lock:
        hit = _cache.get(user_id)
    if hit is None:
        return None
    value, ts = hit
    return value if (time.time() - ts) < DEMO_USER_CACHE_TTL_SECONDS else None


def _store(user_id: str, value: bool) -> None:
    with _lock:
        # Crude bound: demo ids accumulate forever, so drop the whole map on
        # overflow rather than let it grow without limit. Losing warm entries
        # costs one query each; leaking does not bound at all.
        if len(_cache) >= DEMO_USER_CACHE_MAX_ENTRIES:
            _cache.clear()
        _cache[user_id] = (value, time.time())


def is_demo_user(user_id: str | None) -> bool:
    """True when `user_id` belongs to a demo session.

    Never raises, and answers False on any DB error — the fail-open direction,
    so a broken read can never hide a real user from a job that iterates users.
    """
    if not user_id or not DEMO_USER_EXCLUSION_ENABLED:
        return False
    uid = str(user_id)
    hit = _cached(uid)
    if hit is not None:
        return hit
    try:
        with get_engine().connect() as conn:
            row = conn.execute(
                text(
                    "SELECT COALESCE(is_demo, FALSE) FROM app_users "
                    "WHERE CAST(id AS TEXT) = CAST(:uid AS TEXT)"
                ),
                {"uid": uid},
            ).fetchone()
        value = bool(row[0]) if row else False
    except Exception as e:
        log.warning("is_demo_user(%s) failed: %s", user_id, e)
        return False
    _store(uid, value)
    return value


def filter_out_demo_users(user_ids: Iterable[str]) -> list[str]:
    """Drop demo sessions from a user-id list, preserving order."""
    if not DEMO_USER_EXCLUSION_ENABLED:
        return [str(u) for u in user_ids if u]
    return [str(u) for u in user_ids if u and not is_demo_user(u)]


def mark_demo(user_id: str | None) -> None:
    """Record a just-created demo session so the next read sees it at once.

    Without this a brand-new demo would read as a non-customer for up to a TTL,
    and `usage_tracker.check_limit` would apply the 3-messages/day Starter cap
    to the first minutes of the demo.
    """
    if user_id:
        _store(str(user_id), True)


def reset_cache() -> None:
    """Drop cached answers — used by tests and after a backfill."""
    with _lock:
        _cache.clear()
