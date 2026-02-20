from __future__ import annotations

from typing import Any, Callable


def prepare_symbol_inputs(
    *,
    symbol: str,
    row: dict[str, Any],
    region: str | None,
    screener_run_ts: str,
    sector: str | None,
    sector_medians: dict[str, Any],
    facts_enabled: bool,
    compute_price_bundle: Callable[..., dict[str, Any]],
    fetch_evidence: Callable[[str, str], list[dict[str, Any]]],
    facts_signals: Callable[[str, str], dict[str, Any]],
    compute_valuation_signals: Callable[..., dict[str, Any]],
    compute_target_range: Callable[..., dict[str, Any]],
    valuation_gap_label: Callable[[float | None], tuple[str, float]],
    make_checklist_base: Callable[..., dict[str, Any]],
    safe_float: Callable[[Any], float | None],
    safe_pct: Callable[[Any], float | None],
) -> dict[str, Any]:
    currency = row.get("currency")
    try:
        price_bundle = compute_price_bundle(symbol=symbol, currency=currency, region=region)
    except Exception as e:
        price_bundle = {
            "price_snapshot": None,
            "price_signals": {"available": False},
            "price_sanity": "unknown",
            "price_sanity_detail": "provider_error",
            "sell_side_consensus": None,
            "history_points": 0,
            "fetch_errors": [f"price_bundle:{e}"],
        }

    price_snapshot = price_bundle.get("price_snapshot")
    price_sanity = price_bundle.get("price_sanity")
    price_for_targets = price_snapshot if price_sanity == "ok" else None

    # Narrative docs are keyed by docloader target/universe run timestamp, not screener run timestamp.
    evidence_ref_ts = row.get("universe_run_ts") or screener_run_ts
    evidence = fetch_evidence(symbol, evidence_ref_ts)
    evidence_ids = [int(e["id"]) for e in evidence if e.get("id") is not None]

    # Facts should align to the same discovery/docloader target run as evidence when available.
    facts_ref_ts = row.get("universe_run_ts") or screener_run_ts
    facts_out = facts_signals(symbol, facts_ref_ts) if facts_enabled else {"enabled": False}
    facts_meta = {
        "enabled": facts_out.get("enabled"),
        "availability": facts_out.get("availability"),
    }

    valuation = compute_valuation_signals(
        screen_row=row,
        facts_out=facts_out if isinstance(facts_out, dict) else {},
        price_snapshot=price_for_targets,
    )
    sector_key = (sector or "Unknown").strip() or "Unknown"
    target_range = compute_target_range(
        price_snapshot=price_for_targets,
        valuation=valuation,
        sector_medians=sector_medians.get(sector_key, {}),
        facts_out=facts_out if isinstance(facts_out, dict) else None,
        sector=sector_key,
    )

    upside_pct = None
    margin_of_safety = None
    if target_range and target_range.get("available") and price_for_targets:
        price_val = safe_float(price_for_targets.get("price"))
        base_val = safe_float(target_range.get("target_base"))
        low_val = safe_float(target_range.get("target_low"))
        if price_val and base_val:
            upside_pct = (base_val / price_val) - 1.0
        if price_val and low_val:
            margin_of_safety = (low_val / price_val) - 1.0

    v_label, v_conf = valuation_gap_label(safe_pct(upside_pct))
    checklist = make_checklist_base(evidence, facts_meta=facts_meta)

    return {
        "price_snapshot": price_snapshot,
        "price_signals": price_bundle.get("price_signals"),
        "price_sanity": price_bundle.get("price_sanity"),
        "price_sanity_detail": price_bundle.get("price_sanity_detail"),
        "sell_side_consensus": price_bundle.get("sell_side_consensus"),
        "history_points": int(price_bundle.get("history_points") or 0),
        "price_fetch_errors": price_bundle.get("fetch_errors") or [],
        "valuation": valuation,
        "price_for_targets": price_for_targets,
        "evidence": evidence,
        "evidence_ids": evidence_ids,
        "facts_out": facts_out,
        "facts_meta": facts_meta,
        "target_range": target_range,
        "upside_pct": upside_pct,
        "margin_of_safety": margin_of_safety,
        "valuation_gap_label": v_label,
        "valuation_gap_conf": v_conf,
        "checklist": checklist,
    }
