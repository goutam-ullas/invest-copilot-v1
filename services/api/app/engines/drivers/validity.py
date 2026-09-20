"""Issuer-driver validity for investor-facing driver reads.

The valuation kernel may contain residual or unobserved variables. The public
read has a stricter contract: a driver can carry price-needs, frontier, case,
ledger, or headline text only when it is grounded in a dated issuer print.
"""
from __future__ import annotations

from typing import Any

SOURCE_KINDS = {
    "xbrl",
    "fmp_statement",
    "company_segments",
    "filing",
    "press_release",
    "transcript",
    "derived",
}


def _num(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if out == out else None
    except (TypeError, ValueError):
        return None


def _positive_int(value: Any) -> int:
    try:
        out = int(value)
        return out if out > 0 else 0
    except (TypeError, ValueError):
        return 0


def _source_kind(row: dict[str, Any]) -> str:
    rep = row.get("reported") or {}
    source = str(rep.get("source") or "").strip()
    if source in SOURCE_KINDS:
        return source
    history_source = str(row.get("history_source") or "").strip()
    if history_source in SOURCE_KINDS:
        return history_source
    if source:
        return source
    if history_source:
        return history_source
    if bool((row.get("trend") or {}).get("unobserved")) or bool((row.get("trend") or {}).get("unpriceable")):
        return "model_only"
    return "unknown"


def _source_refs(row: dict[str, Any]) -> list[dict[str, Any]]:
    rep = row.get("reported") or {}
    ref = str(rep.get("source_ref") or "").strip()
    source = str(rep.get("source") or "").strip()
    period = str(rep.get("period_end") or "").strip()[:10]
    if not (ref or source or period):
        return []
    return [{
        k: v for k, v in {
            "source": source or None,
            "period_end": period or None,
            "source_ref": ref or None,
            "cadence": rep.get("cadence"),
        }.items() if v is not None
    }]


def _has_dated_print(row: dict[str, Any]) -> bool:
    rep = row.get("reported") or {}
    return (
        _num(rep.get("value")) is not None
        and bool(str(rep.get("period_end") or "").strip())
        and _positive_int(rep.get("n_observations")) > 0
    )


def _has_source_lineage(row: dict[str, Any]) -> bool:
    source_kind = _source_kind(row)
    return source_kind not in {"unknown", "model_only"}


def _root_cause(row: dict[str, Any]) -> tuple[str | None, str | None]:
    rep = row.get("reported") or {}
    if _num(rep.get("value")) is None:
        return "driver_missing_issuer_source", "find a company-reported observation for this driver or keep it out of price-needs surfaces"
    if not str(rep.get("period_end") or "").strip():
        return "driver_missing_dated_print", "rekey the driver to a dated issuer print or remove the standalone solve"
    if _positive_int(rep.get("n_observations")) <= 0:
        return "driver_missing_issuer_source", "refresh observations so the reported value has issuer-specific source lineage"
    if not _has_source_lineage(row):
        return "driver_missing_issuer_source", "attach the issuer source kind or source reference behind the reported driver print"
    return None, None


def driver_validity(driver_id: str, row: dict[str, Any]) -> dict[str, Any]:
    """Validity metadata for one driver row.

    `display_allowed` means the driver has a valid issuer print and may appear
    as a company driver. `price_needs_allowed` is stricter: the row also has a
    solved price-needed value and is not structurally unpriceable.
    """
    source_kind = _source_kind(row)
    root, repair = _root_cause(row)
    has_print = root is None
    has_solve = _num((row.get("price_implied") or {}).get("value")) is not None
    structurally_unpriceable = bool((row.get("trend") or {}).get("unpriceable"))
    source_refs = _source_refs(row)
    status = "pass" if has_print else ("repairable" if has_solve else "blocked")
    price_allowed = bool(has_print and has_solve and not structurally_unpriceable)
    return {
        "status": status,
        "source_kind": source_kind,
        "display_allowed": bool(has_print),
        "price_needs_allowed": price_allowed,
        "headline_allowed": price_allowed,
        "case_allowed": bool(has_print),
        "source_refs": source_refs,
        **({"root_cause": root} if root else {}),
        **({"repair": repair} if repair else {}),
        "driver_id": driver_id,
    }


def annotate_drivers(drivers: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    for did, row in (drivers or {}).items():
        if str(did).startswith("__") or not isinstance(row, dict):
            continue
        row["issuer_driver_validity"] = driver_validity(str(did), row)
    return drivers


def annotate_read(read: dict[str, Any]) -> dict[str, Any]:
    annotate_drivers(read.get("drivers") or {})
    return read


def price_needs_allowed(driver_id: str, row: dict[str, Any]) -> bool:
    meta = row.get("issuer_driver_validity") or driver_validity(driver_id, row)
    return bool(meta.get("price_needs_allowed"))


def display_allowed(driver_id: str, row: dict[str, Any]) -> bool:
    meta = row.get("issuer_driver_validity") or driver_validity(driver_id, row)
    return bool(meta.get("display_allowed"))
