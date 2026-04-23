#!/usr/bin/env python3
"""
Phase 7.29 — rewrite stale EDGAR URLs on existing analyst_research rows.

Prior `_sec_search_url` implementation pointed at
`https://efts.sec.gov/LATEST/search-index?q=%22<acc>%22`, which is
EDGAR's internal JSON API — users clicking citation pills saw raw JSON.
Fixed helper now returns browsable Archives URLs. This script rewrites
every persisted `source_url` in `bull_champion.items[]` + `adversarial_challenge.items[]`
that still points at the old pattern.

Idempotent: skips items where source_url is already a browsable URL.

Usage:
    python -m scripts.backfill_edgar_urls [--dry-run] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from typing import Any

from sqlalchemy import text

sys.path.insert(0, "/app")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.db import get_engine  # noqa: E402
from app.engines.analyst_tools import _sec_search_url  # noqa: E402

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_STALE_PREFIX = "https://efts.sec.gov/"


def _rewrite_items(items: list[Any], symbol: str) -> tuple[list[Any], int]:
    """Return (rewritten_items, count_changed). Each item's source_url is
    regenerated from the accession embedded in source_line when the current
    value is the stale JSON-API URL. Unchanged items pass through."""
    if not isinstance(items, list):
        return items, 0
    changed = 0
    out: list[Any] = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
            continue
        url = it.get("source_url")
        if not (isinstance(url, str) and url.startswith(_STALE_PREFIX)):
            out.append(it)
            continue
        # Pull accession from source_line "10-K Item 1A · Accession 0000796343-26-000003"
        src_line = it.get("source_line") or ""
        import re as _re
        m = _re.search(r"Accession\s+([\w-]+)", str(src_line))
        if not m:
            # No accession to parse — clear the bad URL rather than keep
            # pointing at the JSON API.
            new_item = dict(it)
            new_item["source_url"] = None
            out.append(new_item)
            changed += 1
            continue
        accession = m.group(1)
        new_url = _sec_search_url(accession, symbol)
        new_item = dict(it)
        new_item["source_url"] = new_url
        out.append(new_item)
        changed += 1
    return out, changed


def _rewrite_row(checklist: dict[str, Any], symbol: str) -> tuple[dict[str, Any], int]:
    """Rewrite bull/bear item arrays in a checklist_json dict. Also
    traverses `debate.verdict._tool_derived.{bull_champion,
    adversarial_challenge}.items` because the batch-path persistence
    duplicates the items there (legacy shape preserved for
    back-compat)."""
    if not isinstance(checklist, dict):
        return checklist, 0
    total = 0

    def _rewrite_block(container: dict[str, Any]) -> int:
        local = 0
        for key in ("bull_champion", "adversarial_challenge"):
            block = container.get(key)
            if not isinstance(block, dict):
                continue
            items = block.get("items")
            new_items, n = _rewrite_items(items, symbol)
            if n > 0:
                new_block = dict(block)
                new_block["items"] = new_items
                container[key] = new_block
                local += n
        return local

    out = dict(checklist)
    total += _rewrite_block(out)

    # Also touch the nested debate.verdict._tool_derived copy when present.
    debate = out.get("debate")
    if isinstance(debate, dict):
        verdict = debate.get("verdict")
        if isinstance(verdict, dict):
            td = verdict.get("_tool_derived")
            if isinstance(td, dict):
                td_copy = dict(td)
                total += _rewrite_block(td_copy)
                if td_copy != td:
                    verdict_copy = dict(verdict)
                    verdict_copy["_tool_derived"] = td_copy
                    debate_copy = dict(debate)
                    debate_copy["verdict"] = verdict_copy
                    out["debate"] = debate_copy

    return out, total


def run(dry_run: bool = False, limit: int | None = None) -> dict[str, int]:
    eng = get_engine()
    stats = {"scanned": 0, "rows_touched": 0, "items_rewritten": 0}
    with eng.connect() as conn:
        sql = (
            "SELECT id, symbol, checklist_json FROM analyst_research "
            "WHERE checklist_json::text LIKE '%efts.sec.gov%' "
            "ORDER BY run_ts DESC"
        )
        if limit and limit > 0:
            sql += f" LIMIT {int(limit)}"
        rows = conn.execute(text(sql)).mappings().all()
    log.info("found %d candidate rows with efts.sec.gov URLs", len(rows))

    for r in rows:
        stats["scanned"] += 1
        rid = r["id"]
        symbol = r.get("symbol") or ""
        ck = r.get("checklist_json")
        if isinstance(ck, str):
            try:
                ck = json.loads(ck)
            except Exception:
                continue
        if not isinstance(ck, dict):
            continue
        new_ck, n_changed = _rewrite_row(ck, symbol)
        if n_changed == 0:
            continue
        stats["rows_touched"] += 1
        stats["items_rewritten"] += n_changed
        if dry_run:
            log.info("DRY RUN %s id=%s would rewrite %d items", symbol, rid, n_changed)
            continue
        with eng.begin() as wconn:
            wconn.execute(
                text("UPDATE analyst_research SET checklist_json = CAST(:ck AS jsonb) WHERE id = :id"),
                {"id": rid, "ck": json.dumps(new_ck)},
            )

    log.info(
        "backfill complete (dry_run=%s): scanned=%d rows_touched=%d items_rewritten=%d",
        dry_run, stats["scanned"], stats["rows_touched"], stats["items_rewritten"],
    )
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    run(dry_run=args.dry_run, limit=args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
