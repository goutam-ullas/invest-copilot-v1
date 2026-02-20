from __future__ import annotations

from typing import Any

from .backfill import run_market_price_sync
from .docloader import (
    get_doc_ingestion_enabled,
    run_doc_loader_latest,
    run_doc_loader_bulk_facts_baseline,
)
from .screener import discovery_task


def run_discovery_tool(*, region: str | None) -> dict[str, Any]:
    """
    Deterministic discovery tool wrapper for shared data freshness.
    """
    out = discovery_task(region=region)
    return {
        "ok": bool(out.get("ok")),
        "tool": "discovery",
        "region": region or "us",
        "result": out,
    }


def run_docloader_tool(
    *,
    region: str | None,
    limit: int | None = None,
    target_run_ts: str | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    """
    Deterministic filings/facts ingestion wrapper for shared data freshness.
    """
    if not get_doc_ingestion_enabled():
        return {
            "ok": False,
            "tool": "docloader",
            "region": region or "us",
            "result": {
                "ok": False,
                "skipped": True,
                "reason": "doc_ingestion_disabled",
            },
        }
    out = run_doc_loader_latest(limit=limit, target_run_ts=target_run_ts, region=region, mode=mode)
    return {
        "ok": bool(out.get("ok")),
        "tool": "docloader",
        "region": region or "us",
        "result": out,
    }


def run_docloader_bulk_facts_tool(
    *,
    region: str | None,
    limit_symbols: int | None = None,
    target_run_ts: str | None = None,
) -> dict[str, Any]:
    """
    Deterministic SEC bulk baseline facts wrapper.
    """
    if not get_doc_ingestion_enabled():
        return {
            "ok": False,
            "tool": "docloader_bulk_facts",
            "region": region or "us",
            "result": {
                "ok": False,
                "skipped": True,
                "reason": "doc_ingestion_disabled",
            },
        }
    out = run_doc_loader_bulk_facts_baseline(
        region=region,
        limit_symbols=limit_symbols,
        target_run_ts=target_run_ts,
    )
    return {
        "ok": bool(out.get("ok")),
        "tool": "docloader_bulk_facts",
        "region": region or "us",
        "result": out,
    }


def run_market_data_sync_tool(
    *,
    region: str | None,
    limit_symbols: int | None = None,
    batch_size: int = 100,
    lookback_days: int = 400,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """
    Deterministic market-data sync wrapper for shared data freshness.
    """
    out = run_market_price_sync(
        region=region,
        limit_symbols=limit_symbols,
        batch_size=batch_size,
        lookback_days=lookback_days,
        force_refresh=force_refresh,
    )
    return {
        "ok": bool(out.get("status") in {"complete", "running"} or out.get("ok")),
        "tool": "market_data_sync",
        "region": region or "us",
        "result": out,
    }


def run_shared_data_refresh(
    *,
    region: str | None,
    discovery: bool = True,
    docloader_bulk_facts: bool = False,
    docloader: bool = True,
    market_data_sync: bool = False,
    doc_limit: int | None = None,
    target_run_ts: str | None = None,
    doc_mode: str | None = None,
    bulk_limit_symbols: int | None = None,
    market_limit_symbols: int | None = None,
    market_batch_size: int = 100,
    market_lookback_days: int = 400,
    market_force_refresh: bool = False,
) -> dict[str, Any]:
    """
    Shared Data Agent orchestrator for deterministic freshness operations.
    """
    steps: list[dict[str, Any]] = []
    if discovery:
        steps.append(run_discovery_tool(region=region))
    if docloader_bulk_facts:
        steps.append(
            run_docloader_bulk_facts_tool(
                region=region,
                limit_symbols=bulk_limit_symbols,
                target_run_ts=target_run_ts,
            )
        )
    if docloader:
        steps.append(
            run_docloader_tool(
                region=region,
                limit=doc_limit,
                target_run_ts=target_run_ts,
                mode=doc_mode,
            )
        )
    if market_data_sync:
        steps.append(
            run_market_data_sync_tool(
                region=region,
                limit_symbols=market_limit_symbols,
                batch_size=market_batch_size,
                lookback_days=market_lookback_days,
                force_refresh=market_force_refresh,
            )
        )
    return {
        "ok": all(bool(s.get("ok")) for s in steps) if steps else True,
        "agent": "shared_data_agent",
        "region": region or "us",
        "steps": steps,
    }
