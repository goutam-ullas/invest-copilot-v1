from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Callable


def _augment_facts_availability_with_proxies(
    *,
    facts_out: dict[str, Any],
    row: dict[str, Any],
    valuation: dict[str, Any],
    safe_float: Callable[[Any], float | None],
) -> dict[str, Any]:
    out = dict(facts_out or {})
    availability = dict((out.get("availability") or {})) if isinstance(out, dict) else {}
    facts_payload = dict((out.get("facts") or {})) if isinstance(out, dict) else {}
    latest = dict((facts_payload.get("latest") or {}))

    market_cap = safe_float(row.get("market_cap")) or safe_float(valuation.get("market_cap"))
    pe_fwd = safe_float(row.get("pe_fwd")) or safe_float(valuation.get("pe_fwd"))
    ps_fwd = safe_float(row.get("ps_fwd")) or safe_float(valuation.get("ps_fwd"))

    revenue_proxy = safe_float(latest.get("revenue"))
    if revenue_proxy is None and market_cap and ps_fwd and ps_fwd > 0:
        revenue_proxy = market_cap / ps_fwd

    profit_proxy = safe_float(latest.get("profit"))
    if profit_proxy is None and market_cap and pe_fwd and pe_fwd > 0:
        profit_proxy = market_cap / pe_fwd

    fcf_proxy = safe_float(latest.get("fcf"))
    if fcf_proxy is None:
        fcf_proxy = safe_float(valuation.get("normalized_fcf"))
    if fcf_proxy is None and profit_proxy is not None:
        fcf_proxy = 0.8 * float(profit_proxy)

    rev_points = int(availability.get("revenue_points") or 0)
    prof_points = int(availability.get("profit_points") or 0)
    fcf_points = int(availability.get("fcf_points") or 0)

    if rev_points <= 0 and revenue_proxy is not None:
        rev_points = 1
        latest["revenue"] = revenue_proxy
    if prof_points <= 0 and profit_proxy is not None:
        prof_points = 1
        latest["profit"] = profit_proxy
    if fcf_points <= 0 and fcf_proxy is not None:
        fcf_points = 1
        latest["fcf"] = fcf_proxy

    availability["revenue_points"] = rev_points
    availability["profit_points"] = prof_points
    availability["fcf_points"] = fcf_points
    out["availability"] = availability

    facts_payload["latest"] = latest
    facts_payload["proxy_estimated"] = {
        "revenue": revenue_proxy is not None,
        "profit": profit_proxy is not None,
        "fcf": fcf_proxy is not None,
    }
    out["facts"] = facts_payload
    return out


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
    fast_price_mode = os.getenv("ANALYST_FAST_PRICE_MODE", "1").lower() in {"1", "true", "yes"}
    row_price = safe_float(row.get("price"))
    row_vol = safe_float(row.get("vol_1y"))
    row_drawdown = safe_float(row.get("drawdown_1y"))
    row_mom = safe_float(row.get("mom_12m"))
    if fast_price_mode and row_price is not None:
        ps = {
            "price": row_price,
            "currency": currency or "USD",
            "asof_ts": datetime.now(timezone.utc),
            "source": "screen_results_cached",
            "market_cap": safe_float(row.get("market_cap")),
        }
        # Enrich with FMP profile for beta, 52w range, div yield
        try:
            from ...integrations.fmp import get_company_profile
            prof = get_company_profile(symbol)
            if prof:
                ps["beta"] = safe_float(prof.get("beta"))
                rng = prof.get("range", "")
                if rng and "-" in rng:
                    parts = rng.split("-")
                    ps["52w_low"] = safe_float(parts[0].strip())
                    ps["52w_high"] = safe_float(parts[1].strip())
                ps["div_yield"] = safe_float(prof.get("lastDiv"))
                mktcap = safe_float(prof.get("mktCap"))
                if mktcap:
                    ps["market_cap"] = mktcap
        except Exception:
            pass
        # Compute real momentum from market_price_daily if available
        mom_3m = None
        mom_6m = None
        try:
            from ...db import get_engine as _get_engine
            from sqlalchemy import text as _text
            _eng = _get_engine()
            with _eng.connect() as _conn:
                _rows = _conn.execute(_text(
                    "SELECT ts, close FROM market_price_daily "
                    "WHERE symbol = :sym AND close IS NOT NULL "
                    "ORDER BY ts DESC LIMIT 180"
                ), {"sym": symbol}).fetchall()
                if len(_rows) >= 63:
                    latest_close = float(_rows[0][1])
                    close_3m = float(_rows[min(62, len(_rows)-1)][1])
                    if latest_close and close_3m > 0:
                        mom_3m = (latest_close / close_3m) - 1.0
                if len(_rows) >= 126:
                    close_6m = float(_rows[min(125, len(_rows)-1)][1])
                    if latest_close and close_6m > 0:
                        mom_6m = (latest_close / close_6m) - 1.0
        except Exception:
            pass
        price_bundle = {
            "price_snapshot": ps,
            "price_signals": {
                "available": True,
                "vol_1y": row_vol,
                "drawdown_1y": row_drawdown,
                "mom_12m": row_mom,
                "price_momentum_3m": mom_3m,
                "price_momentum_6m": mom_6m,
                "price_momentum_12m": row_mom,
            },
            "price_sanity": "ok",
            "price_sanity_detail": "cached_screen_price",
            "sell_side_consensus": None,
            "history_points": int(row.get("history_points") or 252),
            "fetch_errors": [],
        }
    else:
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
    if isinstance(facts_out, dict):
        facts_out = _augment_facts_availability_with_proxies(
            facts_out=facts_out,
            row=row,
            valuation=valuation,
            safe_float=safe_float,
        )
        facts_meta = {
            "enabled": facts_out.get("enabled"),
            "availability": facts_out.get("availability"),
        }
    sector_key = (sector or "Unknown").strip() or "Unknown"
    industry_key = (row.get("industry") or "").strip()
    # Prefer industry-level medians (more accurate comps), fall back to sector
    peer_medians = sector_medians.get(industry_key, {}) if industry_key else {}
    if not peer_medians.get("pe_fwd"):
        peer_medians = sector_medians.get(sector_key, {})
    target_range = compute_target_range(
        price_snapshot=price_for_targets,
        valuation=valuation,
        sector_medians=peer_medians,
        facts_out=facts_out if isinstance(facts_out, dict) else None,
        sector=sector_key,
        ticker=str(row.get("symbol") or "").upper() or None,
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
