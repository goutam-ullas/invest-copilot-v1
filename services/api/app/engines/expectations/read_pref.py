"""Read-path preference switch for the Expectations-Engine cutover.

`XE_READ_PREFER_ENGINE` (default OFF) is the single, reversible master switch
that flips every ``analyst_research`` / ``analyst_rankings`` reader between two
states, at query-build time (so a Fly-secret flip cuts over — and back — with no
redeploy):

  * **OFF (ship-dark / today):** allowlist readers serve ONLY ``lead_analyst:v1``
    rows, and the two denylist readers (advisor chat ground-truth,
    ``enrich_holdings`` fallback) keep EXCLUDING ``expectations_engine:v1`` compat
    rows. Behavior is byte-identical to the pre-cutover system — so merging the
    repoint changes nothing until the switch is flipped.

  * **ON (cutover):** readers accept BOTH ``lead_analyst:v1`` and
    ``expectations_engine:v1`` and PREFER the engine row per symbol, falling back
    to the LA row when no engine row exists. Denylist readers drop the exclusion.

The helper emits SQL FRAGMENTS so each reader keeps its own query shape. The
per-symbol "prefer engine" ordering is written to work on BOTH PostgreSQL
(boolean ``DESC``: TRUE > FALSE) and SQLite (``1``/``0`` ``DESC``), so the test
suite (SQLite) and prod (Postgres) agree.

Usage patterns
--------------
Single-row reader (``... LIMIT 1``)::

    from app.engines.expectations import read_pref
    sql = (
        f"SELECT ... FROM analyst_research "
        f"WHERE symbol = :s AND {read_pref.mv_filter()} "
        f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
    )

Bulk per-symbol dedup reader (``DISTINCT ON (symbol)`` / ``ROW_NUMBER()``)::

    # PG:     ORDER BY symbol, {mv_prefer_order()}run_ts DESC
    # SQLite: PARTITION BY symbol ORDER BY {mv_prefer_order()}run_ts DESC

Denylist reader (advisor chat / enrich_holdings)::

    f"... AND {read_pref.denylist_filter()} ORDER BY {read_pref.mv_prefer_order()}run_ts DESC ..."

Everything is a pure string fragment with no bind params, so it composes into
``text(...)`` queries without changing their parameter dicts.
"""
from __future__ import annotations

import os

LA_MV = "lead_analyst:v1"
ENGINE_MV = "expectations_engine:v1"
# Hybrid: an LA-shaped RICH row (rooted on the engine's valuation) written on
# demand when a symbol is surfaced in depth. When XE_READ_PREFER_HYBRID is ON it
# outranks BOTH the thin engine row and the legacy LA row per symbol, so a
# surfaced symbol serves full depth while every other covered symbol still
# serves the thin engine row.
HYBRID_MV = "hybrid:v1"


def prefer_engine() -> bool:
    """True when the read-path cutover switch is ON. Reads the env each call so
    a Fly-secret flip takes effect without a redeploy."""
    return os.getenv("XE_READ_PREFER_ENGINE", "0").lower() in ("1", "true", "yes")


def prefer_hybrid() -> bool:
    """True when the hybrid rich-row read switch is ON (default OFF → byte-identical
    to the engine-only behavior). Read per call for a no-redeploy flip."""
    return os.getenv("XE_READ_PREFER_HYBRID", "0").lower() in ("1", "true", "yes")


def mv_filter(col: str = "model_version") -> str:
    """WHERE-clause boolean fragment for an ALLOWLIST reader.

    OFF → ``model_version = 'lead_analyst:v1'`` (unchanged).
    engine ON → ``... IN ('lead_analyst:v1', 'expectations_engine:v1')``.
    hybrid ON → adds ``'hybrid:v1'`` to the allowlist.
    """
    allow = [LA_MV]
    if prefer_engine():
        allow.append(ENGINE_MV)
    if prefer_hybrid():
        allow.append(HYBRID_MV)
    if len(allow) == 1:
        return f"{col} = '{LA_MV}'"
    return f"{col} IN ({', '.join(chr(39) + m + chr(39) for m in allow)})"


def mv_prefer_order(col: str = "model_version") -> str:
    """Ordering PREFIX that makes the preferred row win the per-symbol pick.

    Insert immediately BEFORE the reader's existing ``run_ts DESC``. Empty when
    all switches are OFF (byte-identical ship-dark). engine-ON keeps the original
    boolean prefix. hybrid-ON uses a portable CASE (hybrid > engine > else) that
    sorts a rich hybrid row ahead of the thin engine row on both PG and SQLite.
    """
    if prefer_hybrid():
        return (f"CASE {col} WHEN '{HYBRID_MV}' THEN 2 "
                f"WHEN '{ENGINE_MV}' THEN 1 ELSE 0 END DESC, ")
    if prefer_engine():
        return f"({col} = '{ENGINE_MV}') DESC, "
    return ""


def denylist_filter(col: str = "model_version") -> str:
    """WHERE-clause boolean fragment for a DENYLIST reader (advisor chat
    ground-truth, ``enrich_holdings`` fallback).

    OFF → ``(model_version IS NULL OR model_version <> 'expectations_engine:v1')``
          — keeps excluding engine compat rows (ship-dark), while still serving
          ``lead_analyst:v1`` + ``etf_verdict_*`` + demo/NULL/legacy rows.
    ON  → ``1 = 1`` — no exclusion; engine rows are included and, combined with
          ``mv_prefer_order()`` in the reader's ORDER BY, preferred per symbol.
    """
    if prefer_engine() or prefer_hybrid():
        return "1 = 1"
    return f"({col} IS NULL OR {col} <> '{ENGINE_MV}')"
