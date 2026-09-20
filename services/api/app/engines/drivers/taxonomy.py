"""Authoring-time issuer-driver taxonomy admission.

The read-level validity gate keeps bad drivers out of published analysis. This
module moves the same idea upstream: a structure author may not turn a business
theme into a valuation driver unless it maps to an issuer-reported line, a
stated operating KPI, a verified product-line share, or an internal kernel-only
quantity that never leaves the kernel.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any


SOURCE_ISSUER_KPI = {"press_release", "transcript", "filing"}
SOURCE_SEGMENT = {"company_segments"}
SOURCE_STATEMENT = {"xbrl", "fmp_statement"}
WEIGHT_SOURCES = {"company_segments", "stated_level", "stated_level_quarters", "stated_level_annualised"}
STANDARD_STATEMENT_RATIO_IDS = {
    "operating_margin",
    "gaap_operating_margin",
    "gross_margin",
    "gaap_gross_margin",
    "opex_ratio",
    "operating_expense_ratio",
    "r_and_d_ratio",
    "rd_ratio",
    "sga_ratio",
    "d_and_a_ratio",
    "sbc_ratio",
    "tax_rate",
    "effective_tax_rate",
}


def _norm_source(driver: dict[str, Any]) -> str:
    return str(driver.get("history_source") or driver.get("source") or "").strip().lower()


def _segment_ids(layer: dict[str, Any] | None, structure: dict[str, Any]) -> set[str]:
    ids = {str(s.get("id")) for s in (layer or {}).get("segments") or [] if isinstance(s, dict) and s.get("id")}
    if ids:
        return ids
    return {str(s.get("id")) for s in structure.get("segments") or [] if isinstance(s, dict) and s.get("id")}


def _issue(driver_id: str, status: str, role: str, *, root_cause: str | None = None,
           repair: str | None = None, source_kind: str | None = None, matched_metric: str | None = None) -> dict[str, Any]:
    return {
        k: v for k, v in {
            "driver_id": driver_id,
            "status": status,
            "role": role,
            "source_kind": source_kind,
            "matched_metric": matched_metric,
            "root_cause": root_cause,
            "repair": repair,
        }.items() if v is not None
    }


def _weight_source(seg: dict[str, Any], driver_id: str) -> str | None:
    w = ((seg.get("weights") or {}).get(driver_id) or {}).get("source")
    if not w:
        return None
    return str(w).split(",", 1)[0]


def _is_statement_margin(driver: dict[str, Any], role: str) -> bool:
    if role == "margin":
        return True
    kind = str(driver.get("kind") or "").lower()
    label = str(driver.get("label") or driver.get("id") or "").lower()
    return kind in {"rate", "cost"} or any(t in label for t in ("margin", "rate", "expense", "cost"))


def _admit_driver(driver: dict[str, Any], *, role: str, seg: dict[str, Any] | None,
                  stated: dict[str, dict[str, Any]]) -> dict[str, Any]:
    from .stated_kpis import matches_stated

    did = str(driver.get("id") or "")
    src = _norm_source(driver)
    match = matches_stated(driver, stated)
    if match:
        unit = str((stated.get(match) or {}).get("unit") or "").lower()
        kind = "issuer_derived_metric" if unit in {"usd", "count"} and str(driver.get("unit") or "") == "pct" else "reported_issuer_kpi"
        driver["taxonomy_kind"] = kind
        driver["stated_as"] = match
        if src not in SOURCE_STATEMENT:
            driver["history_source"] = "press_release"
        return _issue(did, "admitted", role, source_kind=kind, matched_metric=match)

    if src in SOURCE_STATEMENT:
        kind = "xbrl_statement_line"
        driver["taxonomy_kind"] = kind
        return _issue(did, "admitted", role, source_kind=kind)

    if role == "margin" and did in STANDARD_STATEMENT_RATIO_IDS and str(driver.get("unit") or "") == "ratio":
        kind = "xbrl_statement_line"
        driver["history_source"] = "xbrl"
        driver["taxonomy_kind"] = kind
        return _issue(did, "admitted", role, source_kind=kind)

    if seg is not None:
        carrier = f"{seg.get('id')}_growth"
        if did == carrier:
            driver["history_source"] = "company_segments"
            driver["taxonomy_kind"] = "company_segment_line"
            return _issue(did, "admitted", role, source_kind="company_segment_line")
        ws = _weight_source(seg, did)
        if ws in WEIGHT_SOURCES:
            driver["taxonomy_kind"] = "issuer_derived_metric"
            return _issue(did, "admitted", role, source_kind=f"verified_line_share:{ws}")
        if src in SOURCE_SEGMENT:
            return _issue(
                did,
                "rejected",
                role,
                source_kind="rejected_taxonomy_candidate",
                root_cause="company_segments_source_claim_without_segment_carrier_or_verified_line_share",
                repair=f"collapse {seg.get('id')} to {carrier} or attach a verified product-line share for {did}",
            )

    if src in SOURCE_ISSUER_KPI:
        return _issue(
            did,
            "rejected",
            role,
            source_kind="rejected_taxonomy_candidate",
            root_cause="issuer_kpi_source_without_stated_metric_match",
            repair="map the driver to a stated issuer KPI or demote it to an evidence theme",
        )

    if role == "margin" and _is_statement_margin(driver, role):
        return _issue(
            did,
            "rejected",
            role,
            source_kind="rejected_taxonomy_candidate",
            root_cause="margin_driver_without_xbrl_or_stated_ratio_source",
            repair="use operating_margin from XBRL or a stated issuer margin ratio",
        )

    return _issue(
        did,
        "rejected",
        role,
        source_kind="rejected_taxonomy_candidate",
        root_cause="driver_not_born_from_issuer_source",
        repair="demote this business theme to evidence, or replace it with the segment's own revenue growth",
    )


def _scan(structure: dict[str, Any], *, layer: dict[str, Any] | None,
          stated: dict[str, dict[str, Any]]) -> dict[str, Any]:
    allowed_segments = _segment_ids(layer, structure)
    drivers: dict[str, dict[str, Any]] = {}
    blockers: list[dict[str, Any]] = []
    for seg in structure.get("segments") or []:
        sid = str(seg.get("id") or "")
        if allowed_segments and sid not in allowed_segments:
            item = {
                "segment": sid,
                "status": "rejected",
                "root_cause": "segment_not_in_reported_issuer_partition",
                "repair": "remove the segment and map any themes to evidence on reported segments",
            }
            blockers.append(item)
            continue
        for d in seg.get("drivers") or []:
            item = _admit_driver(d, role="segment", seg=seg, stated=stated)
            drivers[item["driver_id"]] = item
            if item.get("status") == "rejected":
                blockers.append(item)
    for d in structure.get("margin_drivers") or []:
        item = _admit_driver(d, role="margin", seg=None, stated=stated)
        drivers[item["driver_id"]] = item
        if item.get("status") == "rejected":
            blockers.append(item)
    return {"drivers": drivers, "blockers": blockers}


def _collapse_segment(seg: dict[str, Any], reason_ids: list[str]) -> dict[str, Any]:
    sid = str(seg.get("id") or "")
    carrier = f"{sid}_growth"
    seg["drivers"] = [{
        "id": carrier,
        "label": f"{seg.get('label') or sid} revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
        "taxonomy_kind": "company_segment_line",
    }]
    seg["growth_expr"] = carrier
    seg.pop("weights", None)
    return {"segment": sid, "action": "collapse_to_segment_growth", "driver_ids": reason_ids, "replacement": carrier}


def _repair(structure: dict[str, Any], scan: dict[str, Any]) -> list[dict[str, Any]]:
    margin_rejected = False
    for item in scan.get("blockers") or []:
        did = item.get("driver_id")
        if not did:
            continue
        if item.get("role") == "margin":
            margin_rejected = True
    repairs: list[dict[str, Any]] = []
    for seg in structure.get("segments") or []:
        bad = []
        for d in seg.get("drivers") or []:
            did = str(d.get("id") or "")
            item = (scan.get("drivers") or {}).get(did) or {}
            if item.get("status") == "rejected":
                bad.append(did)
        if bad:
            repairs.append(_collapse_segment(seg, bad))
            structure["collapsed"] = sorted(set((structure.get("collapsed") or []) + [str(seg.get("id") or "")]))
    if margin_rejected:
        bad = [str(d.get("id") or "") for d in structure.get("margin_drivers") or []
               if ((scan.get("drivers") or {}).get(str(d.get("id") or "")) or {}).get("status") == "rejected"]
        structure["margin_drivers"] = [{
            "id": "operating_margin",
            "label": "Operating margin",
            "unit": "ratio",
            "kind": "rate",
            "history_source": "xbrl",
            "taxonomy_kind": "xbrl_statement_line",
        }]
        structure["margin_expr"] = "operating_margin"
        repairs.append({"action": "replace_margin_with_operating_margin", "driver_ids": bad, "replacement": "operating_margin"})
    return repairs


def admit_structure(symbol: str, region: str, conn, structure: dict[str, Any], *,
                    stated: dict[str, dict[str, Any]] | None = None,
                    layer: dict[str, Any] | None = None,
                    repair: bool = True) -> dict[str, Any]:
    """Annotate and optionally repair a structure's driver taxonomy.

    Returns a compact admission report. When `repair=True`, repairable segment
    driver failures collapse to the segment's own growth and bad margin drivers
    fall back to operating_margin. Unrepairable failures, such as a segment not
    in the reported issuer partition, remain blockers.
    """
    sym = symbol.upper()
    if stated is None:
        try:
            from .stated_kpis import cached as stated_cached
            stated = stated_cached(conn, sym, region) or {}
        except Exception:
            stated = {}
    if layer is None:
        try:
            from .model import segment_layer_from_data
            layer = segment_layer_from_data(sym, conn)
        except Exception:
            layer = {}
    first = _scan(structure, layer=layer, stated=stated or {})
    repairs: list[dict[str, Any]] = []
    if repair and first.get("blockers"):
        repairs = _repair(structure, first)
    final = _scan(structure, layer=layer, stated=stated or {})
    status = "pass" if not final.get("blockers") else "blocked"
    report = {
        "status": status,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "drivers": final.get("drivers") or {},
        "blockers": final.get("blockers") or [],
        "repairs": repairs,
    }
    structure["taxonomy_admission"] = report
    return copy.deepcopy(report)
