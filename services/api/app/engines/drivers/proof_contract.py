"""Proof classification for driver-read backtests.

A historical run is publishable as proof only when every material input is
known to have been available at the anchor date. If a source lacks availability
metadata, or if it is a current snapshot replayed over history, the result may
still be useful engineering evidence, but it is not a point-in-time backtest.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _parse_ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def classify_sources(anchor_date: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify the honesty boundary for a historical proof run.

    Source rows should include:
      source_id        stable name, e.g. price, filing, transcript, consensus
      available_at     timestamp when the engine could have known it
      point_in_time    true only if the provider/table is PIT-safe
      current_snapshot true when the value is today's snapshot replayed backward

    Returns one of:
      point_in_time_backtest
      retrospective_replay
      insufficient_metadata
    """
    anchor = _parse_ts(anchor_date)
    if anchor is None:
        return {
            "status": "insufficient_metadata",
            "publishable_as_backtest": False,
            "blockers": [{"source_id": "anchor_date", "reason": "bad_anchor_date"}],
            "warnings": [],
        }

    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not sources:
        blockers.append({"source_id": "sources", "reason": "no_sources_declared"})

    for idx, src in enumerate(sources):
        source_id = str(src.get("source_id") or f"source_{idx}")
        available_at = _parse_ts(src.get("available_at"))
        if available_at is None:
            blockers.append({"source_id": source_id, "reason": "missing_available_at"})
            continue
        if available_at > anchor:
            blockers.append({
                "source_id": source_id,
                "reason": "available_after_anchor",
                "available_at": available_at.isoformat(),
                "anchor_date": anchor.isoformat(),
            })
        if src.get("current_snapshot"):
            blockers.append({"source_id": source_id, "reason": "current_snapshot_replay"})
        if src.get("point_in_time") is not True:
            warnings.append({"source_id": source_id, "reason": "not_marked_point_in_time"})

    if blockers:
        status = "retrospective_replay" if any(b.get("reason") in {"available_after_anchor", "current_snapshot_replay"} for b in blockers) else "insufficient_metadata"
    elif warnings:
        status = "insufficient_metadata"
    else:
        status = "point_in_time_backtest"

    return {
        "status": status,
        "publishable_as_backtest": status == "point_in_time_backtest",
        "blockers": blockers,
        "warnings": warnings,
        "source_count": len(sources),
        "anchor_date": anchor.isoformat(),
    }


def proof_label(result: dict[str, Any]) -> str:
    status = str((result or {}).get("status") or "")
    if status == "point_in_time_backtest":
        return "Point-in-time backtest"
    if status == "retrospective_replay":
        return "Retrospective replay"
    return "Insufficient point-in-time metadata"
