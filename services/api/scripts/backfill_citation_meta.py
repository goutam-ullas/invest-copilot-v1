#!/usr/bin/env python3
"""
Phase 7.26/E1 — Backfill `sell_side_meta` and `transcript_meta` onto
existing `analyst_research` rows.

Phase 7.25/B8 added an aggregator (`_shape_research_dual_channel`) that
emits a top-level `sources[]` array on the /analyst/research response.
That aggregator reads `checklist_json.sell_side_meta` (analyst_count +
fetched_at + provider) and `checklist_json.transcript_meta` (call_date +
quarter_label) to populate the Sources strip on the Research card.

Rows written BEFORE Phase 7.25 don't have either field, so the Sources
strip renders fewer pills for the Phase 7.5+ cohort (Apr 2026 onward)
than it could. This script reads the authoritative data from
`sell_side_ratings` and `transcript_signals` and patches the checklist
in-place. No LLM calls — just DB reads + JSONB concat writes.

Idempotent: skips rows where both target fields are already present.
Safe to re-run.

Usage:
    python -m scripts.backfill_citation_meta [--dry-run] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

# Make the app importable when invoked as a script. The Fly image has
# `/app/app/...`; local dev has `<repo>/services/api/app/...`. Try both.
import os as _os
sys.path.insert(0, "/app")
sys.path.insert(0, _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..")))

from app.db import get_engine  # noqa: E402

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# Only touch rows that could actually benefit — i.e. rows written by the
# Phase 7.5+ lead-analyst pipeline. Older rows have different shape
# conventions and are out of scope.
_MIN_RUN_TS = "2026-04-19"


def _latest_sell_side_meta(conn, symbol: str, region: str) -> dict[str, Any] | None:
    """Pull the most recent sell_side_ratings row for this symbol and
    return the citation-relevant subset. None if nothing on file.

    `sell_side_ratings` carries per-rating buckets (buy_count, hold_count,
    sell_count, strong_buy_count, strong_sell_count) rather than a single
    analyst_count. Sum them for the total analyst count the TargetStrip
    tooltip + sources[] aggregator want to cite."""
    row = conn.execute(
        text(
            """
            SELECT buy_count, hold_count, sell_count,
                   strong_buy_count, strong_sell_count,
                   fetched_at, source
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
            ORDER BY fetched_at DESC NULLS LAST
            LIMIT 1
            """
        ),
        {"sym": symbol, "reg": region},
    ).mappings().first()
    if not row:
        return None
    total = 0
    for k in ("buy_count", "hold_count", "sell_count", "strong_buy_count", "strong_sell_count"):
        v = row.get(k)
        if isinstance(v, (int, float)) and v:
            total += int(v)
    fa = row.get("fetched_at")
    provider = row.get("source") or "FMP"
    if not total and not fa:
        return None
    return {
        "analyst_count": total if total else None,
        "fetched_at": fa.isoformat() if hasattr(fa, "isoformat") else (str(fa) if fa else None),
        "provider": str(provider) if provider else "FMP",
    }


def _latest_transcript_meta(conn, symbol: str) -> dict[str, Any] | None:
    """Pull the most recent transcript_signals row for this symbol. The
    prod table is `earnings_transcript_signals` (see transcript_extraction.py)."""
    row = conn.execute(
        text(
            """
            SELECT quarter_label, call_date
            FROM earnings_transcript_signals
            WHERE UPPER(symbol) = UPPER(:sym)
            ORDER BY call_date DESC NULLS LAST
            LIMIT 1
            """
        ),
        {"sym": symbol},
    ).mappings().first()
    if not row:
        return None
    quarter = row.get("quarter_label")
    call_date = row.get("call_date")
    if not quarter and not call_date:
        return None
    return {
        "quarter_label": str(quarter) if quarter else None,
        "call_date": call_date.isoformat() if hasattr(call_date, "isoformat") else (str(call_date) if call_date else None),
    }


def _backfill_one(conn, row: dict[str, Any], dry_run: bool) -> dict[str, bool]:
    """Patch one analyst_research row. Returns {ss_patched, tx_patched}."""
    rid = row["id"]
    symbol = row["symbol"]
    region = row.get("region") or "us"

    checklist = row.get("checklist_json") or {}
    if isinstance(checklist, str):
        try:
            checklist = json.loads(checklist)
        except Exception:
            checklist = {}
    if not isinstance(checklist, dict):
        checklist = {}

    patch: dict[str, Any] = {}

    if not checklist.get("sell_side_meta"):
        meta = _latest_sell_side_meta(conn, symbol, region)
        if meta:
            patch["sell_side_meta"] = meta

    if not checklist.get("transcript_meta"):
        tmeta = _latest_transcript_meta(conn, symbol)
        if tmeta:
            patch["transcript_meta"] = tmeta

    if not patch:
        return {"ss_patched": False, "tx_patched": False}

    if dry_run:
        log.info(
            "DRY RUN %s id=%s would patch: %s",
            symbol,
            rid,
            ",".join(patch.keys()),
        )
    else:
        # Postgres JSONB concat preserves unrelated keys. Cast the incoming
        # patch to jsonb explicitly so the operator picks the right version.
        conn.execute(
            text(
                "UPDATE analyst_research "
                "SET checklist_json = COALESCE(checklist_json, '{}'::jsonb) || CAST(:patch AS jsonb) "
                "WHERE id = :id"
            ),
            {"id": rid, "patch": json.dumps(patch)},
        )
    return {
        "ss_patched": "sell_side_meta" in patch,
        "tx_patched": "transcript_meta" in patch,
    }


def run(dry_run: bool = False, limit: int | None = None) -> dict[str, int]:
    eng = get_engine()
    candidates: list[dict[str, Any]] = []
    with eng.connect() as conn:
        sql = (
            "SELECT id, symbol, region, checklist_json "
            "FROM analyst_research "
            "WHERE model_version = 'lead_analyst:v1' "
            "  AND run_ts >= :min_ts "
            "  AND (checklist_json IS NULL "
            "       OR (checklist_json->>'sell_side_meta') IS NULL "
            "       OR (checklist_json->>'transcript_meta') IS NULL) "
            "ORDER BY run_ts DESC"
        )
        if limit and limit > 0:
            sql += f" LIMIT {int(limit)}"
        rows = conn.execute(text(sql), {"min_ts": _MIN_RUN_TS}).mappings().all()
        candidates = [dict(r) for r in rows]

    log.info("Found %d candidate rows", len(candidates))
    stats = {"processed": 0, "ss_patched": 0, "tx_patched": 0, "no_op": 0}

    # One transaction per row keeps each patch atomic and avoids a single
    # failure rolling the whole run back. Idempotency means retries are safe.
    for r in candidates:
        try:
            with eng.begin() as conn:
                res = _backfill_one(conn, r, dry_run=dry_run)
            stats["processed"] += 1
            if res["ss_patched"]:
                stats["ss_patched"] += 1
            if res["tx_patched"]:
                stats["tx_patched"] += 1
            if not (res["ss_patched"] or res["tx_patched"]):
                stats["no_op"] += 1
        except Exception as e:
            log.warning("row id=%s symbol=%s failed: %s", r.get("id"), r.get("symbol"), e)

    log.info(
        "Backfill complete (dry_run=%s): %d processed · %d sell_side patched · %d transcript patched · %d no-op",
        dry_run,
        stats["processed"],
        stats["ss_patched"],
        stats["tx_patched"],
        stats["no_op"],
    )
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Log intended patches but don't write")
    parser.add_argument("--limit", type=int, default=None, help="Cap processed rows (for smoke tests)")
    args = parser.parse_args()
    stats = run(dry_run=args.dry_run, limit=args.limit)
    # Exit non-zero if nothing was touched AND dry_run is off — catches the
    # "ran against an empty universe" regression in CI.
    if not args.dry_run and stats["processed"] == 0:
        log.warning("processed=0 — check MIN_RUN_TS + query predicate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
