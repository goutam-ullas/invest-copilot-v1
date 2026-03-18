# app/engines/portfolio_rebalance.py
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Public: get held symbols for orchestrator symbol union
# ---------------------------------------------------------------------------

def get_user_portfolio_symbols(user_id: str, region: str = "us") -> list[str]:
    """
    Return distinct ticker symbols from portfolio_positions where qty > 0.
    Used by the orchestrator to ensure held stocks are always analyzed.
    Never raises; returns [] on any error.
    """
    uid = (user_id or "").strip()
    if not uid:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT DISTINCT symbol
                    FROM portfolio_positions
                    WHERE (user_id = :uid OR user_id IS NULL)
                      AND COALESCE(qty, 0) <> 0
                """),
                {"uid": uid},
            ).all()
        return [str(r[0]).upper().strip() for r in rows if r[0]]
    except Exception as e:
        log.warning("get_user_portfolio_symbols(%s) failed: %s", uid, e)
        return []


# ---------------------------------------------------------------------------
# Public: annotate recommendations with current portfolio weights
# ---------------------------------------------------------------------------

def annotate_with_portfolio_weights(
    recs: list[dict],
    user_id: str,
    region: str = "us",
) -> None:
    """
    In-place: adds current_weight_pct and delta_weight_pct to each rec dict.
    current_weight_pct = held market value / total portfolio market value * 100
    delta_weight_pct   = (position_size_pct or 0) - current_weight_pct
    Never raises.
    """
    uid = (user_id or "").strip()
    if not uid or not recs:
        return
    try:
        eng = get_engine()
        with eng.connect() as conn:
            pos_rows = [
                dict(r) for r in conn.execute(
                    text("""
                        SELECT symbol, mkt_value
                        FROM portfolio_positions
                        WHERE (user_id = :uid OR user_id IS NULL)
                          AND COALESCE(qty, 0) <> 0
                    """),
                    {"uid": uid},
                ).mappings().all()
            ]

        total_mkt_value = sum(_safe_float(r["mkt_value"]) for r in pos_rows)
        pos_map: dict[str, float] = {}
        for r in pos_rows:
            sym = str(r["symbol"] or "").upper().strip()
            if sym:
                pos_map[sym] = _safe_float(r["mkt_value"])

        for rec in recs:
            sym = str(rec.get("symbol") or "").upper().strip()
            mkt_val = pos_map.get(sym, 0.0)
            current_w = (mkt_val / total_mkt_value * 100.0) if total_mkt_value > 0 else 0.0
            target_w = _safe_float(rec.get("position_size_pct"), 0.0)
            rec["current_weight_pct"] = round(current_w, 4)
            rec["delta_weight_pct"] = round(target_w - current_w, 4)
    except Exception as e:
        log.warning("annotate_with_portfolio_weights failed: %s", e)


# ---------------------------------------------------------------------------
# Public: enrich holdings with analyst views, forensic signals, thesis
# ---------------------------------------------------------------------------

def enrich_holdings(
    user_id: str,
    region: str = "us",
    account_id: str | None = None,
) -> list[dict]:
    """
    Load portfolio_positions and enrich each holding with:
    - analyst action, confidence, target_weight, delta_weight (from user_recommendations)
    - forensic_flag + detail (from forensic_signals)
    - thesis + why_now (from thesis_versions)
    Returns list of enriched holding dicts. Never raises; returns [] on error.
    """
    uid = (user_id or "").strip()
    log.warning("enrich_holdings: called with uid=%r", uid)
    if not uid:
        log.warning("enrich_holdings: uid is empty, returning []")
        return []

    try:
        eng = get_engine()

        # --- Load positions ---
        # account_id filter is intentionally absent — we load all accounts for the user
        # so the rebalance view is holistic across CSV imports, Plaid, and manual entries.
        with eng.connect() as conn:
            positions = [
                dict(r) for r in conn.execute(
                    text("""
                        SELECT symbol, qty, avg_cost, mkt_value, mkt_price, account_id
                        FROM portfolio_positions
                        WHERE (user_id = :uid OR user_id IS NULL)
                          AND COALESCE(qty, 0) <> 0
                        ORDER BY COALESCE(mkt_value, 0) DESC
                    """),
                    {"uid": uid},
                ).mappings().all()
            ]

        log.warning("enrich_holdings: uid=%r found %d positions", uid, len(positions))
        if not positions:
            log.warning("enrich_holdings: no positions found for uid=%r, returning []", uid)
            return []

        # --- Deduplicate positions by symbol (aggregate across accounts) ---
        dedup: dict[str, dict] = {}
        for pos in positions:
            sym = str(pos.get("symbol") or "").upper().strip()
            if not sym:
                continue
            if sym in dedup:
                dedup[sym]["qty"] = _safe_float(dedup[sym]["qty"]) + _safe_float(pos.get("qty"))
                dedup[sym]["mkt_value"] = _safe_float(dedup[sym]["mkt_value"]) + _safe_float(pos.get("mkt_value"))
                # Keep avg_cost from whichever row has one; if both, weighted average
                existing_cost = _safe_float(dedup[sym]["avg_cost"])
                new_cost = _safe_float(pos.get("avg_cost"))
                if new_cost > 0 and existing_cost <= 0:
                    dedup[sym]["avg_cost"] = new_cost
                # Keep highest mkt_price
                if _safe_float(pos.get("mkt_price")) > _safe_float(dedup[sym]["mkt_price"]):
                    dedup[sym]["mkt_price"] = pos.get("mkt_price")
            else:
                dedup[sym] = dict(pos)
        positions = list(dedup.values())

        # --- Apply market-price fallback from market_price_daily ---
        try:
            from .portfolio_metrics import _latest_price_by_symbol
            all_syms = [str(p.get("symbol") or "").upper().strip() for p in positions]
            price_fb = _latest_price_by_symbol(region, all_syms)
            for p in positions:
                sym = str(p.get("symbol") or "").upper().strip()
                mkt_px = _safe_float(p.get("mkt_price"))
                qty = _safe_float(p.get("qty"))
                if mkt_px <= 0 and sym in price_fb:
                    p["mkt_price"] = price_fb[sym]
                    p["mkt_value"] = qty * price_fb[sym]
        except Exception as e:
            log.debug("Price fallback in enrich_holdings failed: %s", e)

        total_value = sum(_safe_float(r["mkt_value"]) for r in positions)

        # Compute current weight
        for p in positions:
            mv = _safe_float(p["mkt_value"])
            p["current_weight"] = round((mv / total_value * 100.0) if total_value > 0 else 0.0, 4)

        # --- Load latest analyst recommendations ---
        rec_map: dict[str, dict] = {}
        try:
            from .user_analyst_orchestrator import get_latest_user_recommendations
            recs_resp = get_latest_user_recommendations(user_id=uid, region=region, limit=200)
            for r in (recs_resp.get("results") or []):
                sym = str(r.get("symbol") or "").upper().strip()
                if sym:
                    rec_map[sym] = r
        except Exception as e:
            log.debug("Failed to load recommendations for enrichment: %s", e)

        # --- Batch load forensic signals (1 query for all symbols) ---
        forensic_map: dict[str, dict] = {}
        syms = [str(pos.get("symbol") or "").upper().strip() for pos in positions]
        syms = [s for s in syms if s]
        if syms:
            try:
                ph = ", ".join(f":s{i}" for i in range(len(syms)))
                fp = {f"s{i}": s for i, s in enumerate(syms)}
                with eng.connect() as conn:
                    frows = conn.execute(
                        text(f"""
                            SELECT symbol, beneish_flag, piotroski_f, interpretation
                            FROM forensic_signals
                            WHERE symbol IN ({ph})
                            ORDER BY symbol, run_ts DESC NULLS LAST
                        """),
                        fp,
                    ).mappings().all()
                for r in frows:
                    s = str(r["symbol"] or "").upper()
                    if s and s not in forensic_map:
                        forensic_map[s] = dict(r)
            except Exception as e:
                log.debug("Batch forensic load failed: %s", e)

        # --- Batch load thesis (1 query for all symbols) ---
        thesis_map: dict[str, dict] = {}
        if syms:
            try:
                ph = ", ".join(f":s{i}" for i in range(len(syms)))
                tp = {f"s{i}": s for i, s in enumerate(syms)}
                tp["uid"] = uid
                with eng.connect() as conn:
                    trows = conn.execute(
                        text(f"""
                            SELECT symbol, thesis_json
                            FROM thesis_versions
                            WHERE symbol IN ({ph})
                              AND user_id = :uid
                              AND status = 'active'
                            ORDER BY symbol, version_number DESC
                        """),
                        tp,
                    ).mappings().all()
                for r in trows:
                    s = str(r["symbol"] or "").upper()
                    if s and s not in thesis_map:
                        thesis_map[s] = dict(r)
            except Exception as e:
                log.debug("Batch thesis load failed: %s", e)

        # --- Auto-promote significant uncovered positions to 'watching' ---
        auto_promote_threshold = settings.REBALANCE_AUTO_PROMOTE_PCT * 100.0  # pct
        to_promote = [
            str(pos.get("symbol") or "").upper().strip()
            for pos in positions
            if (
                str(pos.get("symbol") or "").upper().strip()
                and str(pos.get("symbol") or "").upper().strip() not in rec_map
                and pos.get("current_weight", 0.0) >= auto_promote_threshold
            )
        ]
        if to_promote:
            try:
                # Batch check which symbols are already in coverage_universe
                ph_p = ", ".join(f":p{i}" for i in range(len(to_promote)))
                pp = {f"p{i}": s for i, s in enumerate(to_promote)}
                pp["uid"] = uid
                pp["region"] = region
                with eng.connect() as conn:
                    covered_syms = {
                        str(r[0]).upper()
                        for r in conn.execute(
                            text(f"""
                                SELECT symbol FROM coverage_universe
                                WHERE user_id = :uid AND region = :region
                                  AND symbol IN ({ph_p})
                                  AND removed_at IS NULL
                            """),
                            pp,
                        ).all()
                    }
                from .coverage_manager import add_to_coverage
                for sym_p in to_promote:
                    if sym_p not in covered_syms:
                        add_to_coverage(
                            uid, sym_p, region, tier="watching",
                            added_by="portfolio_auto",
                            notes="Auto-promoted: significant uncovered holding",
                        )
                        log.warning("enrich_holdings: auto-promoted %s to watching (weight >= %.1f%%)", sym_p, auto_promote_threshold)
            except Exception as e:
                log.debug("Auto-promote failed: %s", e)

        # --- Enrich each position ---
        results: list[dict] = []
        for pos in positions:
            sym = str(pos.get("symbol") or "").upper().strip()
            if not sym:
                continue

            rec = rec_map.get(sym, {})
            target_weight = _safe_float(rec.get("position_size_pct"), 0.0)
            current_weight = pos["current_weight"]
            delta_weight = round(target_weight - current_weight, 4) if rec else None

            # Forensic signals (from batch-loaded map)
            forensic_flag = False
            forensic_detail: str | None = None
            fs = forensic_map.get(sym)
            if fs:
                forensic_flag = bool(fs.get("beneish_flag") or (
                    isinstance(fs.get("piotroski_f"), (int, float)) and
                    _safe_float(fs.get("piotroski_f")) <= 2
                ))
                forensic_detail = fs.get("interpretation") or None

            # Thesis (from batch-loaded map)
            thesis_text: str | None = None
            why_now_text: str | None = None
            th = thesis_map.get(sym)
            if th:
                tj = th.get("thesis_json") or {}
                if isinstance(tj, str):
                    try:
                        tj = json.loads(tj)
                    except Exception:
                        tj = {}
                thesis_text = (tj.get("thesis") or tj.get("summary") or "")[:200] or None
                why_now_text = (tj.get("why_now") or "")[:200] or None

            covered = bool(rec)
            results.append({
                "symbol": sym,
                "qty": _safe_float(pos.get("qty")),
                "avg_cost": _safe_float(pos.get("avg_cost")),
                "mkt_price": _safe_float(pos.get("mkt_price")),
                "mkt_value": _safe_float(pos.get("mkt_value")),
                "account_id": str(pos.get("account_id") or "") or None,  # may be from first-seen account after dedup
                "current_weight": current_weight,
                "analyst_action": rec.get("action") if rec else None,
                "analyst_confidence": _safe_float(rec.get("confidence"), 0.0) if rec else None,
                "analyst_target_weight": target_weight if rec else None,
                "delta_weight": delta_weight,
                "forensic_flag": forensic_flag,
                "forensic_detail": forensic_detail,
                "thesis": thesis_text,
                "why_now": why_now_text,
                "covered": covered,
            })

        return results

    except Exception as e:
        log.exception("enrich_holdings(%s) failed: %s", uid, e)
        return []


# ---------------------------------------------------------------------------
# Public: compute full rebalance plan
# ---------------------------------------------------------------------------

def compute_rebalance_plan(
    user_id: str,
    region: str = "us",
    account_id: str | None = None,
) -> dict:
    """
    Compute prioritized trade plan for the user's holdings.
    Returns {"ok", "portfolio_value", "alignment_pct", "coverage_pct", "trades",
             "forensic_flags", "top_priority_count"}.
    """
    uid = (user_id or "").strip()
    try:
        holdings = enrich_holdings(uid, region, account_id)
        if not holdings:
            return {
                "ok": True,
                "portfolio_value": 0.0,
                "alignment_pct": None,
                "coverage_pct": 0.0,
                "trades": [],
                "forensic_flags": [],
                "top_priority_count": 0,
            }

        min_delta = settings.REBALANCE_MIN_DELTA_PCT

        # Build trade list from holdings
        trades: list[dict] = []
        aligned = 0
        covered_count = 0
        forensic_flags: list[dict] = []

        for h in holdings:
            sym = h["symbol"]
            action = str(h.get("analyst_action") or "").upper()
            delta = h.get("delta_weight")

            if h.get("forensic_flag") and h.get("forensic_detail"):
                forensic_flags.append({"symbol": sym, "detail": h["forensic_detail"]})

            if not h["covered"]:
                trade_action = "REVIEW"
                rationale = "No analyst coverage — review manually"
            elif action == "SELL":
                trade_action = "SELL"
            elif delta is not None and delta > min_delta * 100 and action in ("BUY", "HOLD"):
                trade_action = "BUY"
            elif delta is not None and delta < -min_delta * 100:
                trade_action = "SELL"
            else:
                trade_action = "HOLD"

            # Alignment check (for covered holdings)
            if h["covered"]:
                covered_count += 1
                if trade_action in ("HOLD", "BUY") and action in ("BUY", "HOLD"):
                    aligned += 1
                elif trade_action == "SELL" and action == "SELL":
                    aligned += 1

            portfolio_value = sum(_safe_float(x.get("mkt_value")) for x in holdings)
            est_dollars: float | None = None
            if delta is not None and portfolio_value > 0:
                est_dollars = round(delta / 100.0 * portfolio_value, 2)

            rationale = _build_rationale(h, trade_action)

            trades.append({
                "symbol": sym,
                "trade_action": trade_action,
                "analyst_action": h.get("analyst_action"),
                "current_weight": h.get("current_weight"),
                "target_weight": h.get("analyst_target_weight"),
                "delta_weight": delta,
                "est_dollars": est_dollars,
                "rationale": rationale,
                "forensic_flag": h.get("forensic_flag", False),
                "priority": 0,  # assigned below
            })

        # Add BUY recommendations for unowned symbols
        owned_syms = {h["symbol"] for h in holdings}
        portfolio_value = sum(_safe_float(h.get("mkt_value")) for h in holdings)
        try:
            from .user_analyst_orchestrator import get_latest_user_recommendations
            _recs_resp = get_latest_user_recommendations(user_id=uid, region=region, limit=200)
            all_recs = _recs_resp.get("results") or []
            for r in all_recs:
                sym = str(r.get("symbol") or "").upper().strip()
                if not sym or sym in owned_syms:
                    continue
                action = str(r.get("action") or "").upper()
                if action != "BUY":
                    continue
                target_w = _safe_float(r.get("position_size_pct"), 0.0)
                est_dollars = round(target_w / 100.0 * portfolio_value, 2) if portfolio_value > 0 else None
                trades.append({
                    "symbol": sym,
                    "trade_action": "BUY",
                    "analyst_action": action,
                    "current_weight": 0.0,
                    "target_weight": target_w,
                    "delta_weight": target_w,
                    "est_dollars": est_dollars,
                    "rationale": r.get("why_now") or "New position recommended",
                    "forensic_flag": False,
                    "priority": 0,
                })
        except Exception as e:
            log.debug("Failed to load new buy recs: %s", e)

        # Sort by abs(delta) DESC and assign priority
        trades.sort(key=lambda t: abs(_safe_float(t.get("delta_weight"), 0.0)), reverse=True)
        for i, t in enumerate(trades):
            t["priority"] = i + 1

        top_priority_count = sum(1 for t in trades if abs(_safe_float(t.get("delta_weight"), 0.0)) > 1.0)

        alignment_pct = round(aligned / covered_count * 100.0, 1) if covered_count > 0 else None
        coverage_pct = round(covered_count / len(holdings) * 100.0, 1) if holdings else 0.0

        return {
            "ok": True,
            "portfolio_value": round(portfolio_value, 2),
            "alignment_pct": alignment_pct,
            "coverage_pct": coverage_pct,
            "trades": trades,
            "forensic_flags": forensic_flags,
            "top_priority_count": top_priority_count,
        }

    except Exception as e:
        log.exception("compute_rebalance_plan(%s) failed: %s", uid, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Public: lightweight portfolio alignment summary
# ---------------------------------------------------------------------------

def compute_portfolio_alignment(
    user_id: str,
    region: str = "us",
    account_id: str | None = None,
) -> dict:
    """
    Lightweight summary — calls enrich_holdings() internally.
    Returns {"ok", "alignment_pct", "aligned_count", "misaligned_count",
             "uncovered_count", "forensic_flags", "portfolio_value", "holdings_count"}.
    """
    uid = (user_id or "").strip()
    try:
        holdings = enrich_holdings(uid, region, account_id)
        if not holdings:
            return {
                "ok": True,
                "alignment_pct": None,
                "aligned_count": 0,
                "misaligned_count": 0,
                "uncovered_count": 0,
                "forensic_flags": 0,
                "portfolio_value": 0.0,
                "holdings_count": 0,
            }

        min_delta = settings.REBALANCE_MIN_DELTA_PCT
        aligned = misaligned = uncovered = forensic_count = 0
        portfolio_value = sum(_safe_float(h.get("mkt_value")) for h in holdings)

        for h in holdings:
            if h.get("forensic_flag"):
                forensic_count += 1
            if not h["covered"]:
                uncovered += 1
                continue
            action = str(h.get("analyst_action") or "").upper()
            delta = h.get("delta_weight") or 0.0
            if action == "SELL" or delta < -(min_delta * 100):
                misaligned += 1
            else:
                aligned += 1

        covered_count = aligned + misaligned
        alignment_pct = round(aligned / covered_count * 100.0, 1) if covered_count > 0 else None

        return {
            "ok": True,
            "alignment_pct": alignment_pct,
            "aligned_count": aligned,
            "misaligned_count": misaligned,
            "uncovered_count": uncovered,
            "forensic_flags": forensic_count,
            "portfolio_value": round(portfolio_value, 2),
            "holdings_count": len(holdings),
        }

    except Exception as e:
        log.exception("compute_portfolio_alignment(%s) failed: %s", uid, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Private helper
# ---------------------------------------------------------------------------

def _build_rationale(holding: dict, trade_action: str) -> str:
    action = str(holding.get("analyst_action") or "").upper()
    delta = holding.get("delta_weight")
    conf = holding.get("analyst_confidence")
    why = holding.get("why_now") or ""

    parts: list[str] = []
    if trade_action == "SELL":
        parts.append(f"Analyst: {action}" if action else "Reduce/exit position")
    elif trade_action == "BUY":
        if delta is not None:
            parts.append(f"Add {abs(delta):.1f}% to reach target")
        if conf:
            parts.append(f"{int(conf)}% conviction")
    elif trade_action == "HOLD":
        parts.append("On target")
    elif trade_action == "REVIEW":
        parts.append("No analyst coverage")

    if why:
        parts.append(why[:120])

    return "; ".join(parts) if parts else trade_action.lower()
