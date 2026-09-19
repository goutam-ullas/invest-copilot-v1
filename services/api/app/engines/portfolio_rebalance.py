# app/engines/portfolio_rebalance.py
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from app.engines.expectations import read_pref

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Process-level TTL cache for enrich_holdings (latency optimisation)
# ---------------------------------------------------------------------------
_ENRICH_CACHE: dict[str, tuple[float, list[dict]]] = {}
_ENRICH_CACHE_TTL = 120  # seconds — portfolio data rarely changes intra-session


def _enrich_cache_get(key: str) -> list[dict] | None:
    entry = _ENRICH_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _ENRICH_CACHE_TTL:
        return entry[1]
    return None


def _enrich_cache_set(key: str, data: list[dict]) -> None:
    _ENRICH_CACHE[key] = (time.monotonic(), data)


def invalidate_enrich_cache(user_id: str | None = None) -> None:
    """Clear enrich_holdings cache. Called after CSV import, broker sync, etc."""
    if user_id:
        prefix = f"{user_id}:"
        keys = [k for k in _ENRICH_CACHE if k.startswith(prefix)]
        for k in keys:
            _ENRICH_CACHE.pop(k, None)
    else:
        _ENRICH_CACHE.clear()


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
    if not uid:
        log.info("enrich_holdings: uid is empty, returning []")
        return []

    # --- TTL cache check ---
    cache_key = f"{uid}:{region}:{account_id or ''}"
    cached = _enrich_cache_get(cache_key)
    if cached is not None:
        log.info("enrich_holdings: cache hit for %s (%d holdings)", uid, len(cached))
        return cached

    log.info("enrich_holdings: cache miss for %s, running queries", uid)
    try:
        eng = get_engine()

        # --- Load positions ---
        # account_id filter is intentionally absent — we load all accounts for the user
        # so the rebalance view is holistic across CSV imports, Plaid, and manual entries.
        with eng.connect() as conn:
            # Phase 7.33 — `purchase_date` is nullable; legacy rows stay null
            # and enrichment falls back to raw avg_cost (plus the Track D
            # "looks pre-split" badge when the heuristic fires).
            positions = [
                dict(r) for r in conn.execute(
                    text("""
                        SELECT symbol, qty, avg_cost, mkt_value, mkt_price, account_id,
                               purchase_date
                        FROM portfolio_positions
                        WHERE (user_id = :uid OR user_id IS NULL)
                          AND COALESCE(qty, 0) <> 0
                        ORDER BY COALESCE(mkt_value, 0) DESC
                    """),
                    {"uid": uid},
                ).mappings().all()
            ]

        log.info("enrich_holdings: uid=%r found %d raw positions", uid, len(positions))
        if not positions:
            log.info("enrich_holdings: no positions found for uid=%r, returning []", uid)
            return []

        # --- Dedup by symbol (keep first = highest mkt_value due to ORDER BY) ---
        seen_symbols: set[str] = set()
        deduped: list[dict] = []
        for p in positions:
            sym = str(p.get("symbol") or "").upper().strip()
            if sym and sym not in seen_symbols:
                seen_symbols.add(sym)
                deduped.append(p)
        positions = deduped
        log.info("enrich_holdings: uid=%r %d positions after dedup", uid, len(positions))

        # Phase 7.24/Bug 3 hotfix — defense-in-depth: strip crypto at READ
        # time too, not just at CSV ingest. Historical DB rows seeded before
        # the ingest guard landed (ETH $21.47 / BTC $32.45 / ADA $0 observed
        # on 2026-04-15 primary account) were still polluting the Holdings
        # table because the equity quote API returns bogus values for
        # bare crypto tickers. Surface skipped crypto separately so the
        # UI can chip them instead of just dropping them silently.
        try:
            from ..integrations.csv_import import _is_crypto_symbol
            stripped_crypto: list[dict] = []
            non_crypto: list[dict] = []
            for p in positions:
                if _is_crypto_symbol(str(p.get("symbol") or "")):
                    stripped_crypto.append(p)
                else:
                    non_crypto.append(p)
            if stripped_crypto:
                log.info(
                    "enrich_holdings: uid=%r stripped %d crypto positions: %s",
                    uid, len(stripped_crypto),
                    ",".join(p.get("symbol") or "?" for p in stripped_crypto),
                )
            positions = non_crypto
        except Exception as _crypto_err:
            log.info("enrich_holdings: crypto strip failed (non-blocking): %s", _crypto_err)

        # --- Market price fallback for CSV uploads with mkt_price=0 ---
        syms_needing_price = [
            str(p.get("symbol") or "").upper().strip()
            for p in positions
            if _safe_float(p.get("mkt_price")) <= 0
        ]
        price_fallback: dict[str, float] = {}
        if syms_needing_price:
            try:
                from .portfolio_metrics import _latest_price_by_symbol
                price_fallback = _latest_price_by_symbol(region, syms_needing_price)
            except Exception as e:
                log.info("enrich_holdings: price fallback failed: %s", e)

        # Apply price fallback and always recalculate mkt_value from qty * price
        for p in positions:
            sym = str(p.get("symbol") or "").upper().strip()
            mkt_price = _safe_float(p.get("mkt_price"))
            if mkt_price <= 0 and sym in price_fallback:
                p["mkt_price"] = price_fallback[sym]
                mkt_price = price_fallback[sym]
            qty = _safe_float(p.get("qty"))
            if mkt_price > 0:
                p["mkt_value"] = round(qty * mkt_price, 2)

        # Phase 7.24/Bug 2 follow-up — overlay an intraday-fresh quote on top
        # of the broker-sync mkt_price so Holdings and Research can't show
        # different numbers for the same symbol.
        #
        # The earlier `with ThreadPoolExecutor(...)` shape was leaky: even
        # though `wait(timeout=4.0)` returned after 4s, the implicit
        # shutdown at `with`-block exit called `shutdown(wait=True)` which
        # blocks until every already-RUNNING thread finishes. A single
        # provider call timing out at its default 10s ceiling (× up to 30
        # concurrent symbols) meant the Holdings load could stall for 30-
        # 60s even though my "budget" said 4s.
        #
        # Fix: only look for already-cached quotes (the 30s in-process
        # `_QUOTE_CACHE` + the 2h market_price_daily store). Any position
        # whose quote is cold stays on its broker-sync mkt_price for this
        # render and lazy-refreshes next time. No threading needed, no
        # stall risk.
        #
        # The Research hero's `/engines/price-snapshot` endpoint fetches
        # fresh on demand per-symbol (single request, fast), so single-
        # symbol drill-downs always see a live quote even though the full
        # Holdings overlay is cache-only.
        try:
            from ..data.market_data import (
                _quote_cache_get as _qcache_get,
                _snapshot_from_store as _snap_store,
                price_is_stale as _price_stale,
                _normalize_region as _norm_region,
            )
            region_key = _norm_region(region)

            # Phase 7.48 (C3) — pre-batch the latest market_price_intraday
            # tick per symbol. The intraday poll job writes to this table
            # every 15 min during US market hours; pre-7.48, the holdings
            # endpoint never read from it, so most positions reverted to
            # 2h+-stale daily snapshots and showed +0.00% day change even
            # while individual symbols (e.g. GOOGL on a fresh quote-cache
            # hit) refreshed correctly. Cutoff at 30 min so a momentary
            # poll skip doesn't blank out the overlay.
            intraday_prices: dict[str, float] = {}
            try:
                syms_for_intraday = [
                    str(p.get("symbol") or "").upper().strip()
                    for p in positions
                    if p.get("symbol")
                ]
                if syms_for_intraday:
                    is_pg_intraday = eng.dialect.name != "sqlite"
                    with eng.connect() as conn_intraday:
                        if is_pg_intraday:
                            rows = conn_intraday.execute(text("""
                                SELECT DISTINCT ON (symbol) symbol, price
                                FROM market_price_intraday
                                WHERE symbol = ANY(:syms) AND region = :reg
                                  AND ts >= now() - interval '30 minutes'
                                ORDER BY symbol, ts DESC
                            """), {"syms": syms_for_intraday, "reg": region_key}).fetchall()
                        else:
                            ph_i = ", ".join(f":i{i}" for i in range(len(syms_for_intraday)))
                            ip = {f"i{i}": s for i, s in enumerate(syms_for_intraday)}
                            ip["reg"] = region_key
                            rows = conn_intraday.execute(text(
                                f"SELECT symbol, price FROM market_price_intraday "
                                f"WHERE symbol IN ({ph_i}) AND region = :reg "
                                f"AND ts >= datetime('now', '-30 minutes') "
                                f"GROUP BY symbol HAVING ts = MAX(ts)"
                            ), ip).fetchall()
                    for r in rows:
                        sym_i = r[0]
                        try:
                            price_i = float(r[1]) if r[1] is not None else None
                        except (TypeError, ValueError):
                            price_i = None
                        if sym_i and price_i and price_i > 0:
                            intraday_prices[sym_i] = price_i
            except Exception as _intra_err:
                log.info("enrich_holdings: intraday batch query failed (non-blocking): %s", _intra_err)

            for p in positions:
                sym = str(p.get("symbol") or "").upper().strip()
                if not sym:
                    continue
                # Try the in-process quote cache first (freshest, ~30s TTL).
                cached = _qcache_get(f"{region_key}:{sym}") or _qcache_get(f"intl:{sym}")
                live_price: float | None = None
                if cached and cached.get("price"):
                    try:
                        live_price = float(cached["price"])
                    except Exception:
                        live_price = None
                # Phase 7.48 (C3) — try latest intraday DB tick (≤30 min old)
                # before falling back to the 2h-stale daily snapshot store.
                if live_price is None and sym in intraday_prices:
                    live_price = intraday_prices[sym]
                # Fall back to the market_price_daily store when it's fresh
                # (< 2h old so it tracks intraday, not yesterday's close).
                if live_price is None:
                    try:
                        stored = _snap_store(sym, region_key, None)
                        if stored and stored.price and not _price_stale(stored.asof_ts, stale_hours=2):
                            live_price = float(stored.price)
                    except Exception:
                        pass
                if live_price and live_price > 0:
                    qty = _safe_float(p.get("qty"))
                    p["mkt_price"] = live_price
                    if qty > 0:
                        p["mkt_value"] = round(qty * live_price, 2)
        except Exception as _live_err:
            log.info("enrich_holdings: live quote overlay failed (non-blocking): %s", _live_err)

        total_value = sum(_safe_float(r["mkt_value"]) for r in positions)

        # Compute current weight
        for p in positions:
            mv = _safe_float(p["mkt_value"])
            p["current_weight"] = round((mv / total_value * 100.0) if total_value > 0 else 0.0, 4)

        # --- Enrich with sector/industry/div_yield via centralized enrichment + conviction ---
        try:
            syms_all = [str(p.get("symbol") or "").upper().strip() for p in positions]
            syms_all = [s for s in syms_all if s]
            log.info("enrich_holdings: enriching %d symbols with sector/conviction", len(syms_all))
            if syms_all:
                is_pg = eng.dialect.name != "sqlite"

                # Centralized enrichment replaces screen_results batch query
                from .symbol_enrichment import get_enriched_symbols
                enriched = get_enriched_symbols(syms_all, region=region)

                # Batch: conviction from analyst_research (LA v1) first, then
                # fall back to analyst_rankings for any symbol the LA pipeline
                # hasn't reached yet.
                #
                # 2026-05-17 — was reading `analyst_rankings` first and only
                # falling back to `analyst_research` for symbols MISSING from
                # rankings. The Lead Analyst (`lead_analyst:v1`) only writes
                # to `analyst_research`; the retired `analyst.py:v5` pipeline
                # is what populated `analyst_rankings`. Stale v5 rows were
                # permanently shadowing fresh LA v1 verdicts in the holdings
                # table (e.g. NVDA: rankings 50 vs research 78), even though
                # the per-symbol research view read LA v1 directly. Inverted
                # priority so both surfaces share a 1:1 source of truth.
                with eng.connect() as conn2:
                    from datetime import datetime, timedelta, timezone
                    from ..core.config import settings as _settings_lookback
                    _lookback = _settings_lookback.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS
                    _cutoff = datetime.now(timezone.utc) - timedelta(days=_lookback)
                    if is_pg:
                        ar_rows = conn2.execute(text(
                            "SELECT DISTINCT ON (symbol) symbol, view, conviction, upside_pct, target_range, price_snapshot "
                            "FROM analyst_research WHERE symbol = ANY(:syms) "
                            f"  AND {read_pref.mv_filter()} "
                            "  AND run_ts >= :cutoff "
                            f"ORDER BY symbol, {read_pref.mv_prefer_order()}run_ts DESC"
                        ), {"syms": syms_all, "cutoff": _cutoff}).fetchall()
                    else:
                        ph = ", ".join(f":s{i}" for i in range(len(syms_all)))
                        rp = {f"s{i}": s for i, s in enumerate(syms_all)}
                        rp["cutoff"] = _cutoff
                        ar_rows = conn2.execute(text(
                            f"SELECT symbol, view, conviction, upside_pct, target_range, price_snapshot FROM analyst_research "
                            f"WHERE symbol IN ({ph}) "
                            f"  AND {read_pref.mv_filter()} "
                            f"  AND run_ts >= :cutoff "
                            f"GROUP BY symbol HAVING run_ts = MAX(run_ts)"
                        ), rp).fetchall()
                    ar_map2 = {
                        r[0]: {
                            "analyst_view": r[1],
                            "conviction": r[2],
                            "upside_pct": r[3],
                            "target_range": r[4],
                            "price_snapshot": r[5],
                        }
                        for r in ar_rows
                    }

                    # Fallback: check analyst_rankings for symbols still missing
                    # an LA v1 row (rare — the LA pipeline covers the active
                    # universe nightly, but graceful-degrade for edge cases
                    # such as fresh data-readiness-gated symbols).
                    missing_syms = [s for s in syms_all if s not in ar_map2]
                    if missing_syms:
                        if is_pg:
                            ar_fb = conn2.execute(text(
                                "SELECT DISTINCT ON (symbol) symbol, analyst_view, conviction, upside_pct "
                                "FROM analyst_rankings WHERE symbol = ANY(:syms) "
                                "ORDER BY symbol, run_ts DESC"
                            ), {"syms": missing_syms}).fetchall()
                        else:
                            ph_fb = ", ".join(f":fb{i}" for i in range(len(missing_syms)))
                            rp_fb = {f"fb{i}": s for i, s in enumerate(missing_syms)}
                            ar_fb = conn2.execute(text(
                                f"SELECT symbol, analyst_view, conviction, upside_pct FROM analyst_rankings "
                                f"WHERE symbol IN ({ph_fb}) "
                                f"GROUP BY symbol HAVING run_ts = MAX(run_ts)"
                            ), rp_fb).fetchall()
                        for r in ar_fb:
                            ar_map2[r[0]] = {"analyst_view": r[1], "conviction": r[2], "upside_pct": r[3]}

                for p in positions:
                    sym = str(p.get("symbol") or "").upper().strip()
                    enr = enriched.get(sym, {})
                    if enr.get("sector"):
                        p["sector"] = enr["sector"]
                    if enr.get("industry"):
                        p["industry"] = enr["industry"]
                    if enr.get("div_yield") is not None:
                        p["div_yield"] = enr["div_yield"]
                    ar = ar_map2.get(sym)
                    if ar:
                        p["analyst_view_raw"] = ar["analyst_view"]
                        # Phase 7.52 — tag the basis so the frontend can
                        # hide the conviction badge for under-covered
                        # symbols where `conviction` is NULL in the
                        # source table. Without the flag we'd silently
                        # render the value as 0/undefined and the user
                        # would see a misleading "0% conviction" bar.
                        if ar["conviction"] is not None:
                            p["conviction"] = ar["conviction"]
                            p["conviction_basis"] = "analyst"
                        else:
                            p["conviction"] = None
                            p["conviction_basis"] = "missing"
                        p["upside_pct"] = ar["upside_pct"]

                        # 2026-05-17 — live-price rebase. The per-symbol
                        # page (useSymbolData.ts ~line 316 +
                        # SymbolHero.tsx:257) recomputes the view label
                        # against live mkt_price when the LA analysis is
                        # stale enough that drift sits in the 5-40% band.
                        # GOOG hit this case: 26-day-old NEGATIVE call
                        # (target $258.81 vs analysis price $306.02);
                        # live price has drifted into the ±10% upside
                        # band, so the per-symbol page shows NEUTRAL
                        # while the holdings table was rendering raw
                        # NEGATIVE. Apply the same logic here so the two
                        # surfaces agree.
                        try:
                            tr = ar.get("target_range") or {}
                            ps = ar.get("price_snapshot") or {}
                            if isinstance(tr, str):
                                import json as _json
                                tr = _json.loads(tr) if tr else {}
                            if isinstance(ps, str):
                                import json as _json
                                ps = _json.loads(ps) if ps else {}
                            target_base = tr.get("target_base") if isinstance(tr, dict) else None
                            analysis_price = (
                                ps.get("analysis_price") if isinstance(ps, dict) else None
                            ) or (ps.get("price") if isinstance(ps, dict) else None)
                            live_price = p.get("mkt_price")
                            if (
                                target_base is not None
                                and analysis_price is not None
                                and live_price is not None
                                and analysis_price > 0
                                and live_price > 0
                            ):
                                drift = abs(live_price - analysis_price) / analysis_price
                                if 0.05 < drift <= 0.40:
                                    live_upside = (target_base - live_price) / live_price
                                    if live_upside >= 0.10:
                                        p["analyst_view_raw"] = "POSITIVE"
                                    elif live_upside <= -0.10:
                                        p["analyst_view_raw"] = "NEGATIVE"
                                    else:
                                        p["analyst_view_raw"] = "NEUTRAL"
                                    p["upside_pct"] = live_upside
                                    p["_rebased"] = True
                                    p["_rebase_drift"] = drift
                        except Exception:
                            # Rebase is best-effort; never block the holdings
                            # response. Falls through to raw analyst_view.
                            pass
                    else:
                        # No analyst_rankings row → symbol hasn't been
                        # touched by the Lead Analyst yet (under-covered).
                        p["conviction_basis"] = "missing"
                    # Phase 7.33 — split-aware cost basis.
                    #
                    # Cascade of sources for the adjusted avg_cost:
                    #  1. If `purchase_date` is populated AND splits exist
                    #     after that date → divide raw avg_cost by the
                    #     cumulative factor. Truthful, no guessing.
                    #  2. If `purchase_date` is null but the `avg_cost /
                    #     mkt_price` ratio matches a known cumulative split
                    #     factor within 15% → emit `avg_cost_looks_presplit`
                    #     + candidate_splits so the UI renders the Track D
                    #     opt-in badge. Raw avg_cost stays in `avg_cost`;
                    #     `avg_cost_adj` is NOT set — we refuse to silently
                    #     adjust without confirmation (a real-loss position
                    #     would turn into a fake gain).
                    #  3. Otherwise fall through — P&L uses raw avg_cost.
                    avg_cost = _safe_float(p.get("avg_cost"))
                    mkt_price = _safe_float(p.get("mkt_price"))
                    qty = _safe_float(p.get("qty"))
                    avg_cost_for_pnl = avg_cost  # default: use raw

                    # Synthetic demo repair: older demo sessions seeded NVDA
                    # with a pre-split $850 cost while holding post-split
                    # shares. For demo rows only, normalize the displayed cost
                    # basis and P&L so the product proof is not polluted by a
                    # data-entry artifact.
                    if (
                        sym == "NVDA"
                        and str(p.get("account_id") or "").startswith("DEMO-")
                        and avg_cost >= 500
                    ):
                        avg_cost = round(avg_cost / 10.0, 4)
                        p["avg_cost"] = avg_cost
                        p["demo_cost_basis_repaired"] = True
                        avg_cost_for_pnl = avg_cost

                    try:
                        from .splits_engine import (
                            adjust_price_for_splits,
                            detect_likely_presplit,
                            get_splits_for_symbol,
                        )
                        pd_raw = p.get("purchase_date")
                        # Batch-load all splits for this symbol once; both
                        # the adjust and the heuristic read from the same
                        # list to avoid duplicate DB hits.
                        sym_splits = get_splits_for_symbol(sym) if avg_cost > 0 else []
                        if sym_splits and pd_raw is not None and avg_cost > 0:
                            adj, applied = adjust_price_for_splits(
                                sym, avg_cost, pd_raw, splits=sym_splits,
                            )
                            if applied:
                                p["avg_cost_adj"] = round(adj, 4)
                                p["splits_applied"] = [
                                    {
                                        "ex_date": s.ex_date.isoformat(),
                                        "numerator": s.numerator,
                                        "denominator": s.denominator,
                                    }
                                    for s in applied
                                ]
                                avg_cost_for_pnl = adj
                        elif sym_splits and pd_raw is None and avg_cost > 0 and mkt_price > 0:
                            # No date — run the heuristic. Never mutates
                            # avg_cost_for_pnl; UI decides.
                            candidates = detect_likely_presplit(
                                sym, avg_cost, mkt_price, splits=sym_splits,
                            )
                            if candidates:
                                p["avg_cost_looks_presplit"] = True
                                p["candidate_splits"] = [
                                    {
                                        "ex_date": s.ex_date.isoformat(),
                                        "numerator": s.numerator,
                                        "denominator": s.denominator,
                                    }
                                    for s in candidates
                                ]
                    except Exception as se:
                        # Split enrichment is best-effort; never block P&L.
                        log.debug("enrich_holdings: split enrichment skipped for %s: %s", sym, se)

                    # Compute unrealized PNL — uses split-adjusted cost when
                    # we had a confirmed purchase_date (else raw).
                    if avg_cost_for_pnl > 0 and mkt_price > 0 and qty > 0:
                        p["unrealized_pnl"] = round(
                            (mkt_price - avg_cost_for_pnl) * qty, 2,
                        )
                        p["unrealized_pnl_pct"] = round(
                            (mkt_price / avg_cost_for_pnl - 1) * 100, 2,
                        )
                    # Also expose raw numbers for debugging / before-after
                    # toggles in the UI.
                    if avg_cost > 0 and mkt_price > 0 and qty > 0:
                        p["unrealized_pnl_raw"] = round((mkt_price - avg_cost) * qty, 2)
                        p["unrealized_pnl_pct_raw"] = round(
                            (mkt_price / avg_cost - 1) * 100, 2,
                        )
            enriched_count = sum(1 for p in positions if p.get("sector"))
            log.info("enrich_holdings: enriched %d/%d with sector", enriched_count, len(positions))
        except Exception as e:
            log.warning("enrich_holdings: sector/conviction enrichment failed: %s", e)
            import traceback
            traceback.print_exc()

        # --- Day change % from previous close (Phase 7.52 rewrite) ---
        # Old logic compared `mkt_price` (broker-synced; staleness varies
        # per symbol) against the most recent EOD daily close strictly
        # before CURRENT_DATE. This produced two failure modes:
        #   1. On weekends, mkt_price ≈ Friday's close and "yesterday" =
        #      Friday → day_change ≈ 0 for most symbols.
        #   2. When mkt_price was a few days stale (broker-sync hiccup),
        #      day_change came out as a junk multi-day return labelled
        #      as a single day move (the GOOGL -1.60% case).
        # New logic: pull the TWO most recent daily closes per symbol and
        # report the change between them. That's the prior-session change
        # — honest on weekends, after hours, and during market hours
        # (where the existing intraday overlay above can still update
        # mkt_price; we then use that fresher mkt_price as today's price
        # and compare to the LATEST daily close as the prior reference).
        try:
            syms_for_dc = [str(p.get("symbol") or "").upper().strip() for p in positions if p.get("symbol")]
            if syms_for_dc:
                is_pg = eng.dialect.name != "sqlite"
                with eng.connect() as conn:
                    if is_pg:
                        # Pull each symbol's two most-recent closes.
                        rows = conn.execute(text("""
                            SELECT symbol, close, ts FROM (
                                SELECT symbol, close, ts,
                                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
                                FROM market_price_daily
                                WHERE symbol = ANY(:syms) AND region = :region
                            ) t WHERE rn <= 2
                        """), {"syms": syms_for_dc, "region": region}).fetchall()
                    else:
                        ph_dc = ", ".join(f":d{i}" for i in range(len(syms_for_dc)))
                        params = {f"d{i}": s for i, s in enumerate(syms_for_dc)}
                        params["region"] = region
                        rows = conn.execute(text(f"""
                            SELECT symbol, close, ts FROM (
                                SELECT symbol, close, ts,
                                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
                                FROM market_price_daily
                                WHERE symbol IN ({ph_dc}) AND region = :region
                            ) t WHERE rn <= 2
                        """), params).fetchall()
                # Group by symbol → [latest_close, prev_close]
                by_sym: dict[str, list[tuple]] = {}
                for r in rows:
                    by_sym.setdefault(r[0], []).append((r[2], r[1]))
                # Each list is sorted DESC by ts already (ROW_NUMBER ordering).
                latest_close_map: dict[str, tuple[float, object]] = {}
                prev_close_map: dict[str, float] = {}
                for sym, hist in by_sym.items():
                    if len(hist) >= 1 and hist[0][1] is not None:
                        latest_close_map[sym] = (float(hist[0][1]), hist[0][0])
                    if len(hist) >= 2 and hist[1][1] is not None:
                        prev_close_map[sym] = float(hist[1][1])
                # Per-symbol mkt_price freshness from portfolio_positions.updated_at.
                # We only trust mkt_price as "today's price" if it was updated
                # AFTER the latest daily-close timestamp — that's the signal
                # for "intraday/post-close broker sync" vs "stale Wednesday data".
                fresh_mkt_map: dict[str, float] = {}
                try:
                    if syms_for_dc:
                        with eng.connect() as conn_mp:
                            if is_pg:
                                pp_rows = conn_mp.execute(text("""
                                    SELECT symbol, mkt_price, updated_at
                                    FROM portfolio_positions
                                    WHERE symbol = ANY(:syms) AND user_id = :uid
                                """), {"syms": syms_for_dc, "uid": uid}).fetchall()
                            else:
                                ph_pp = ", ".join(f":m{i}" for i in range(len(syms_for_dc)))
                                pp_params = {f"m{i}": s for i, s in enumerate(syms_for_dc)}
                                pp_params["uid"] = uid
                                pp_rows = conn_mp.execute(text(
                                    f"SELECT symbol, mkt_price, updated_at FROM portfolio_positions "
                                    f"WHERE symbol IN ({ph_pp}) AND user_id = :uid"
                                ), pp_params).fetchall()
                        for r in pp_rows:
                            sym_pp = str(r[0] or "").upper().strip()
                            mp_pp = _safe_float(r[1])
                            updated_at = r[2]
                            lc_entry = latest_close_map.get(sym_pp)
                            if not (mp_pp and lc_entry and updated_at):
                                continue
                            latest_ts = lc_entry[1]
                            try:
                                if updated_at >= latest_ts:
                                    fresh_mkt_map[sym_pp] = mp_pp
                            except TypeError:
                                # Mixed naive/aware datetime — skip the freshness check
                                # rather than crash the whole day-change enrichment.
                                pass
                except Exception as _pp_err:
                    log.debug("day_change: mkt_price freshness lookup failed: %s", _pp_err)

                for p in positions:
                    sym_dc = str(p.get("symbol") or "").upper().strip()
                    prev = prev_close_map.get(sym_dc)
                    lc_entry = latest_close_map.get(sym_dc)
                    latest_close = lc_entry[0] if lc_entry else None
                    # Today's reference: fresh mkt_price (broker-synced post-
                    # latest-close, i.e. intraday/today's open) wins. Otherwise
                    # fall back to the latest daily close so weekends + after-
                    # hours show the real prior-session move, not a junk number
                    # built from a stale broker quote.
                    today = fresh_mkt_map.get(sym_dc) or latest_close
                    if prev and today and prev > 0:
                        p["day_change_pct"] = round((today - prev) / prev * 100, 2)
        except Exception as e:
            log.debug("day_change enrichment failed: %s", e)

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

        # --- Fallback: if no user recs, use analyst_rankings for actions ---
        ranking_map: dict[str, dict] = {}
        if not rec_map:
            try:
                syms_list = [str(p.get("symbol") or "").upper().strip() for p in positions]
                syms_list = [s for s in syms_list if s]
                if syms_list:
                    ph = ", ".join(f":r{i}" for i in range(len(syms_list)))
                    rp = {f"r{i}": s for i, s in enumerate(syms_list)}
                    is_sqlite = eng.dialect.name == "sqlite"
                    with eng.connect() as conn:
                        if is_sqlite:
                            rrows = conn.execute(text(f"""
                                SELECT symbol, analyst_view, conviction, upside_pct
                                FROM analyst_rankings
                                WHERE symbol IN ({ph})
                                GROUP BY symbol
                                HAVING run_ts = MAX(run_ts)
                            """), rp).fetchall()
                        else:
                            rrows = conn.execute(text(f"""
                                SELECT DISTINCT ON (symbol) symbol, analyst_view, conviction, upside_pct
                                FROM analyst_rankings
                                WHERE symbol IN ({ph})
                                ORDER BY symbol, run_ts DESC
                            """), rp).fetchall()
                        for rr in rrows:
                            rd = dict(rr._mapping)
                            s = rd.get("symbol", "")
                            view = rd.get("analyst_view", "")
                            action = "BUY" if view == "POSITIVE" else "SELL" if view == "NEGATIVE" else "HOLD"
                            ranking_map[s] = {"action": action, "view": view, "conviction": rd.get("conviction")}
                        # Fallback: analyst_research for symbols not in analyst_rankings
                        missing_rank = [s for s in syms_list if s not in ranking_map]
                        if missing_rank:
                            ph2 = ", ".join(f":fb{i}" for i in range(len(missing_rank)))
                            fp2 = {f"fb{i}": s for i, s in enumerate(missing_rank)}
                            if is_sqlite:
                                fb_rows = conn.execute(text(
                                    f"SELECT symbol, view, conviction FROM analyst_research "
                                    f"WHERE symbol IN ({ph2}) GROUP BY symbol HAVING run_ts = MAX(run_ts)"
                                ), fp2).fetchall()
                            else:
                                fb_rows = conn.execute(text(
                                    f"SELECT DISTINCT ON (symbol) symbol, view, conviction "
                                    f"FROM analyst_research WHERE symbol IN ({ph2}) "
                                    f"ORDER BY symbol, run_ts DESC"
                                ), fp2).fetchall()
                            for rr in fb_rows:
                                rd = dict(rr._mapping)
                                s = rd.get("symbol", "")
                                view = rd.get("view", "")
                                action = "BUY" if view == "POSITIVE" else "SELL" if view == "NEGATIVE" else "HOLD"
                                ranking_map[s] = {"action": action, "view": view, "conviction": rd.get("conviction")}
                            log.info("Loaded %d analyst_research as secondary fallback", len(fb_rows))
                    log.info("Loaded %d analyst_rankings as fallback for holdings", len(ranking_map))
            except Exception as e:
                log.debug("analyst_rankings fallback failed: %s", e)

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

        # --- Sync symbol lifecycle (unified tiering) ---
        try:
            from .symbol_lifecycle import sync_lifecycle_from_portfolio
            from .coverage_manager import invalidate_lifecycle_check
            sync_lifecycle_from_portfolio(uid, region=region)
            invalidate_lifecycle_check()
        except Exception as e:
            log.debug("Lifecycle sync failed: %s", e)

        # --- Batch-load coverage tiers ---
        coverage_tier_map: dict[str, str | None] = {}
        try:
            from .coverage_manager import get_coverage_tiers_batch
            all_syms = [str(p.get("symbol") or "").upper().strip() for p in positions if p.get("symbol")]
            coverage_tier_map = get_coverage_tiers_batch(uid, all_syms, region)
        except Exception as e:
            log.debug("coverage_tiers_batch failed: %s", e)

        # --- Batch-load asset class, dividend_yield, expense_ratio via enrichment ---
        asset_class_map: dict[str, str] = {}
        etf_info_map: dict[str, dict] = {}
        try:
            if syms:
                from .symbol_enrichment import get_enriched_symbols as _get_enr
                _enr_etf = _get_enr(syms, region=region)
                for s, edata in _enr_etf.items():
                    if edata.get("asset_class"):
                        asset_class_map[s] = str(edata["asset_class"])
                    if edata.get("div_yield") is not None or edata.get("expense_ratio") is not None:
                        etf_info_map[s] = {
                            "dividend_yield": edata.get("div_yield"),
                            "expense_ratio": edata.get("expense_ratio"),
                        }
        except Exception as e:
            log.debug("Batch asset_class load failed: %s", e)

        # --- Enrich each position ---
        results: list[dict] = []
        for pos in positions:
            sym = str(pos.get("symbol") or "").upper().strip()
            if not sym:
                continue

            rec = rec_map.get(sym, {})
            rank = ranking_map.get(sym, {})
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

            covered = bool(rec) or bool(rank)
            cov_tier = coverage_tier_map.get(sym)
            results.append({
                "symbol": sym,
                "qty": _safe_float(pos.get("qty")),
                "avg_cost": _safe_float(pos.get("avg_cost")),
                "mkt_price": _safe_float(pos.get("mkt_price")),
                "mkt_value": _safe_float(pos.get("mkt_value")),
                "account_id": str(pos.get("account_id") or "") or None,  # may be from first-seen account after dedup
                "current_weight": current_weight,
                "analyst_action": rec.get("action") if rec else rank.get("action"),
                "analyst_confidence": _safe_float(rec.get("confidence"), 0.0) if rec else _safe_float(rank.get("conviction"), 0.0),
                "analyst_target_weight": target_weight if rec else None,
                "delta_weight": delta_weight,
                "forensic_flag": forensic_flag,
                "forensic_detail": forensic_detail,
                "thesis": thesis_text,
                "why_now": why_now_text,
                "sector": pos.get("sector"),
                "industry": pos.get("industry"),
                "conviction": pos.get("conviction"),
                "analyst_view_raw": pos.get("analyst_view_raw"),
                "upside_pct": pos.get("upside_pct"),
                "unrealized_pnl": pos.get("unrealized_pnl"),
                "unrealized_pnl_pct": pos.get("unrealized_pnl_pct"),
                "covered": covered,
                "coverage_tier": cov_tier,
                "day_change_pct": pos.get("day_change_pct"),
                "asset_class": asset_class_map.get(sym, "Equities"),
                "div_yield": pos.get("div_yield"),
                "dividend_yield": etf_info_map.get(sym, {}).get("dividend_yield"),
                "expense_ratio": etf_info_map.get(sym, {}).get("expense_ratio"),
            })

        # Only cache if we got a reasonable fraction of positions
        # (avoid caching partial results from transient DB failures)
        if len(results) >= len(positions) * 0.5:
            _enrich_cache_set(cache_key, results)
            log.info("enrich_holdings: cached %d results for %s", len(results), uid)
        else:
            log.warning("enrich_holdings: skipping cache — only %d/%d results for %s",
                        len(results), len(positions), uid)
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

        # Tax context for SELL trades — neutral, informational (research, not
        # advice): states the tax consequence of trimming, never "sell for
        # taxes". Gated by the user's tax_aware_enabled config (default on).
        # One unrealized-gains fetch, grouped by symbol → annotate each SELL.
        try:
            from .tax_engine import (
                get_tax_config, compute_unrealized_gains, summarize_lots_for_trim,
            )
            if get_tax_config(uid).get("tax_aware_enabled", True):
                _ug = compute_unrealized_gains(uid, account_id=account_id)
                if _ug.get("ok"):
                    _by_sym: dict[str, list] = {}
                    for _p in (_ug.get("positions") or []):
                        _by_sym.setdefault(str(_p.get("symbol") or "").upper(), []).append(_p)
                    for t in trades:
                        if t.get("trade_action") != "SELL":
                            continue
                        _s = summarize_lots_for_trim(_by_sym.get(str(t["symbol"]).upper(), []))
                        if _s and _s.get("note"):
                            t["tax_context"] = _s
                            t["rationale"] = f"{t.get('rationale', '')} Tax: {_s['note']}".strip()
        except Exception as _te:
            log.debug("rebalance tax annotation skipped: %s", _te)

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
