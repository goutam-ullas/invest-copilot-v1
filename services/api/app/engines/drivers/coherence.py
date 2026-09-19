"""Deterministic coherence checks for investor-facing driver reads.

The valuation table can be numerically current while stored prose still names an
older structure. This module keeps the public rationale tied to the active
segment layer and margin basis without spending model credits.
"""
from __future__ import annotations

import copy
import re
from typing import Any


MARGIN_LABELS = {
    "operating_margin": "GAAP operating margin",
    "non_gaap_operating_margin": "non-GAAP operating margin",
    "adjusted_ebitda_margin": "Adjusted EBITDA margin",
    "ebitda_margin": "EBITDA margin",
}

STALE_REPAIR_TOKENS = (
    "integrity repair:",
    "review:",
    "written for an earlier read",
)

SYMBOL_STALE_TERMS = {
    "NVDA": (
        "compute & networking",
        "compute and networking",
        "graphics revenue",
        "graphics segment",
        "gaming revenue",
        "professional visualization",
        "automotive revenue",
        "prov_viz_revenue_growth",
        "graphics_revenue",
        "gaming_revenue_growth",
    ),
}


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _driver_ids(structure: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for seg in structure.get("segments") or []:
        if isinstance(seg, dict):
            if seg.get("id"):
                ids.add(str(seg["id"]).lower())
            for d in seg.get("drivers") or []:
                if isinstance(d, dict) and d.get("id"):
                    ids.add(str(d["id"]).lower())
    for d in structure.get("margin_drivers") or []:
        if isinstance(d, dict) and d.get("id"):
            ids.add(str(d["id"]).lower())
    return ids


def _term_present_in_active_ids(term: str, active_ids: set[str]) -> bool:
    compact = term.lower().replace("&", "and")
    compact = re.sub(r"[^a-z0-9]+", "_", compact).strip("_")
    return any(compact and (compact in did or did in compact) for did in active_ids)


def _segment_labels(structure: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    for seg in structure.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        label = str(seg.get("label") or seg.get("id") or "").strip()
        if label:
            labels.append(label)
    return labels


def findings_for_structure(symbol: str, structure: dict[str, Any]) -> list[dict[str, Any]]:
    """Return deterministic coherence findings for the structure rationale."""
    rationale = str(structure.get("rationale") or "")
    text = _norm(rationale)
    findings: list[dict[str, Any]] = []
    if not text:
        return findings

    margin_basis = str(structure.get("margin_basis") or structure.get("margin_expr") or "").lower()
    if margin_basis == "adjusted_ebitda_margin":
        bad = (
            "gaap operating margin" in text
            or ("operating margin from xbrl" in text and "adjusted ebitda margin" not in text)
            or ("rather than the adjusted ebitda margin" in text)
        )
        if bad:
            findings.append({
                "code": "read_rationale_margin_basis_mismatch",
                "root_cause": "rationale_names_gaap_operating_margin_while_structure_uses_adjusted_ebitda_margin",
                "repair": "rewrite rationale to name Adjusted EBITDA margin as the active margin basis",
            })

    if any(tok in text for tok in STALE_REPAIR_TOKENS):
        findings.append({
            "code": "read_rationale_contains_repair_history",
            "root_cause": "database_repair_audit_trail_leaked_into_investor_facing_copy",
            "repair": "rewrite rationale as clean current-state investor prose",
        })

    active_ids = _driver_ids(structure)
    stale_terms = [
        term for term in SYMBOL_STALE_TERMS.get(symbol.upper(), ())
        if term in text and not _term_present_in_active_ids(term, active_ids)
    ]
    if stale_terms:
        findings.append({
            "code": "read_rationale_stale_driver_taxonomy",
            "root_cause": "rationale_names_driver_or_segment_labels_absent_from_the_active_structure",
            "repair": "rewrite rationale using only active segment and driver labels",
            "stale_terms": stale_terms,
        })

    return findings


def write_current_rationale(symbol: str, structure: dict[str, Any]) -> str:
    """Synthesize clean rationale from the active structure, with no forecasts."""
    sym = symbol.upper()
    labels = _segment_labels(structure)
    segment_text = ", ".join(labels[:4]) if labels else "the reported revenue layer"
    if len(labels) > 4:
        segment_text += ", and the remaining reported segments"
    margin_basis = str(structure.get("margin_basis") or structure.get("margin_expr") or "operating_margin")
    margin_label = MARGIN_LABELS.get(margin_basis, margin_basis.replace("_", " "))

    if sym == "NVDA":
        has_dc = any("data center" in _norm(label) for label in labels) or "data_center" in _driver_ids(structure)
        has_edge = any("edge" in _norm(label) for label in labels) or "edge_computing" in _driver_ids(structure)
        if has_dc and has_edge:
            return (
                "NVIDIA's active driver map uses the current reported structure: Data Center as the dominant revenue line "
                "and Edge Computing as the smaller growth line. Data Center carries the load-bearing price-needs bar because "
                "it holds most measured revenue sensitivity; Edge Computing is retained as its own reported growth line rather "
                f"than mixing in older product labels. Margin is priced separately through {margin_label}, so demand and cost "
                "structure remain distinct."
            )

    if sym == "UBER" and margin_basis == "adjusted_ebitda_margin":
        return (
            "Uber's active driver map keeps marketplace revenue growth and Adjusted EBITDA margin separate because the read "
            "needs both the top-line marketplace path and the profitability measure management reports and reconciles. "
            "The pricing kernel bridges that adjusted margin basis back into cash economics instead of substituting a stale "
            "GAAP operating-margin description."
        )

    return (
        f"The active driver map follows {segment_text}. Revenue growth is expressed only through drivers present in the "
        f"current structure, while margin is priced through {margin_label}; older labels and repair notes are not part of "
        "the investor-facing rationale."
    )


def repair_structure_rationale(symbol: str, structure: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a copied structure with stale rationale rewritten when needed."""
    st = copy.deepcopy(structure or {})
    findings = findings_for_structure(symbol, st)
    if findings:
        st["rationale"] = write_current_rationale(symbol, st)
    return st, findings


def repair_read_payload(read: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Clean a read payload in-place-safe form before serving/cache storage."""
    payload = copy.deepcopy(read or {})
    structure = payload.get("structure") or {}
    if isinstance(structure, dict):
        repaired, findings = repair_structure_rationale(str(payload.get("symbol") or ""), structure)
        if findings:
            payload["structure"] = {**structure, "rationale": repaired.get("rationale")}
            return payload, findings
    return payload, []
