# app/routes/portfolio.py
from __future__ import annotations
import io
import json
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

from ..core.auth import require_api_key
from ..core.rate_limit import rate_limit
from ..core.user_scope import get_authenticated_user_id, require_plan
from ..core.config import settings
from ..db import get_engine
from ..migrations import has_table
from ..integrations.csv_import import import_positions_csv
from ..engines.portfolio_metrics import compute_portfolio_metrics
from ..engines.portfolio_performance import compute_portfolio_performance, portfolio_chat_response
from ..data.market_data import fetch_price_snapshot

import os

log = logging.getLogger(__name__)

POST_IMPORT_ANALYST_ENABLED = os.getenv("POST_IMPORT_ANALYST_ENABLED", "1").lower() in ("1", "true", "yes")


def _coerce_iso_date(value: Any) -> date | None:
    """Phase 7.33 — tolerant coercion for `purchase_date` in request
    bodies. Accepts date/datetime/string (YYYY-MM-DD, YYYY/MM/DD,
    MM/DD/YYYY, ISO8601). Returns None when nothing parses, letting
    callers omit the field without an explicit error."""
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(s[: len(fmt) + 4], fmt).date()
            except ValueError:
                continue
    return None


def _resolve_account_id(user_id: str, account_id: str | None) -> str:
    """Resolve effective account_id: explicit > user's first account > default.

    Demo users have DEMO-{uid[:8]} accounts, not MAIN. Without this,
    endpoints that filter by account_id return empty results.
    """
    if account_id:
        return account_id
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check portfolio_positions directly — most reliable source
            row = conn.execute(text(
                "SELECT DISTINCT account_id FROM portfolio_positions "
                "WHERE user_id = :uid LIMIT 1"
            ), {"uid": user_id}).fetchone()
            if row and row[0]:
                return str(row[0])
    except Exception:
        pass
    return settings.DEFAULT_ACCOUNT_ID
EXTENDED_HISTORY_ENABLED = os.getenv("EXTENDED_HISTORY_ENABLED", "1").lower() in ("1", "true", "yes")

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


def _invalidate_all_portfolio_caches(user_id: str) -> None:
    """Bust every portfolio-related in-memory cache for a user."""
    # The Portfolio update is user-facing and date-bound, so invalidate it in
    # its own guard. A failure in an unrelated analytics cache must never leave
    # the visible daily facts stale after a write.
    try:
        from ..engines.morning_brief import invalidate_morning_brief
        invalidate_morning_brief(user_id)
    except Exception as e:
        log.warning("morning brief cache invalidation failed for %s: %s", user_id, e)

    try:
        from ..engines.portfolio_rebalance import invalidate_enrich_cache
        from ..engines.portfolio_performance import invalidate_perf_cache
        from ..engines.portfolio_xray import invalidate_xray_cache
        from ..engines.portfolio_metrics import invalidate_metrics_cache
        from ..engines.risk_analytics import invalidate_risk_cache
        from ..engines.factor_exposure import invalidate_factor_cache
        from ..engines.portfolio_snapshot import invalidate_portfolio_snapshot
        invalidate_enrich_cache(user_id)
        invalidate_perf_cache(user_id)
        invalidate_xray_cache(user_id)
        invalidate_metrics_cache(user_id)
        invalidate_risk_cache(user_id)
        invalidate_factor_cache(user_id)
        # Fix 3 — bust the durable diagnostic snapshot too, so the chat never
        # serves a diagnostic computed against stale holdings.
        invalidate_portfolio_snapshot(user_id)
    except Exception as e:
        log.warning("cache invalidation failed for %s: %s", user_id, e)


class SyncReq(BaseModel):
    account_id: str | None = None


class LotReq(BaseModel):
    symbol: str
    action: str          # 'buy' | 'sell'
    qty: float
    price: float
    trade_date: str      # ISO date string YYYY-MM-DD
    notes: str | None = None


class PortfolioChatReq(BaseModel):
    query: str
    account_id: str | None = None
    window: str = "year"
    region: str | None = None


class WatchlistAddReq(BaseModel):
    symbol: str
    region: str = "us"
    notes: str | None = None


@router.get("/metrics", dependencies=[])
def portfolio_metrics(
    window: str = "year",
    account_id: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = _resolve_account_id(user_id, account_id)
    return compute_portfolio_metrics(window=window, account_id=acct, region=region, user_id=user_id)


@router.get("/performance", dependencies=[])
def portfolio_performance(
    window: str = "year",
    account_id: str | None = None,
    region: str | None = None,
    benchmarks: str = "SPY",
    include_summary: bool = True,
    user_id: str = Depends(get_authenticated_user_id),
):
    bench_list = [s.strip().upper() for s in benchmarks.split(",") if s.strip()][:5]
    acct = _resolve_account_id(user_id, account_id)
    return compute_portfolio_performance(
        account_id=acct,
        user_id=user_id,
        window=window,
        region=region,
        benchmarks=bench_list or None,
        include_summary=include_summary,
    )


_MAX_CSV_BYTES = 5 * 1024 * 1024  # 5 MB


@router.post("/import/csv")
async def import_csv(
    file: UploadFile = File(...),
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    content = await file.read()
    if len(content) > _MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 5 MB limit.")
    return import_positions_csv(
        content,
        filename=file.filename or "positions.csv",
        account_id=account_id,
        user_id=user_id,
    )


# ---------------------------------------------------------------------------
# Sprint 1 — POST /portfolio/import-csv
# Accepts: multipart file upload (.csv) OR JSON array body
# Returns: {imported, skipped, errors, warnings}
# Triggers: async enrich_holdings pass after import
# ---------------------------------------------------------------------------

class _CsvRow(BaseModel):
    symbol: str
    quantity: float
    avg_cost_usd: Optional[float] = None


QUICK_PROFILE_MAX_SYMBOLS = int(os.getenv("QUICK_PROFILE_MAX_SYMBOLS", "20"))


def _quick_profile_enrich(user_id: str, account_id: str | None = None) -> None:
    """Fetch FMP profiles + key-metrics for held symbols → seed screen_results.

    This bridges the gap between CSV import and the full screener/analyst
    pipeline. Without this, xray metrics (PE, ROE, div_yield, sector) are
    blank until the analyst background job completes (~30-120s).

    Processes at most QUICK_PROFILE_MAX_SYMBOLS symbols by portfolio weight.
    """
    try:
        from ..integrations.fmp import get_company_profile, get_key_metrics
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol, COALESCE(mkt_value, 0) AS mv "
                "FROM portfolio_positions "
                "WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL "
                "ORDER BY mv DESC"
            ), {"uid": user_id}).fetchall()
        symbols = [str(r[0]).upper().strip() for r in rows if r[0]][:QUICK_PROFILE_MAX_SYMBOLS]
        if not symbols:
            return

        now = datetime.now(timezone.utc)
        upserted = 0
        for sym in symbols:
            try:
                prof = get_company_profile(sym)
                if not prof:
                    continue
                # Extract profile data
                sector = prof.get("sector") or None
                industry = prof.get("industry") or None
                country = prof.get("country") or None
                mkt_cap = prof.get("mktCap") or None
                price = prof.get("price") or None
                last_div = prof.get("lastDiv")
                beta = prof.get("beta")

                # Compute div_yield as fraction (e.g., 0.013 = 1.3%)
                div_yield = None
                if last_div and price and price > 0:
                    div_yield = round(float(last_div) / float(price), 6)

                # Fetch valuation + quality fields. 2026-05-17 — FMP renamed
                # the response keys on `/key-metrics` (peRatioTTM, roeTTM,
                # priceToSalesRatioTTM, dividendYieldTTM are all returned as
                # null now); the active values live under different keys
                # in both `/key-metrics` and `/ratios`. We pull from both:
                #   /ratios       → priceToEarningsRatio, priceToSalesRatio,
                #                   ebitdaMargin, evToEBITDA-via-EV-not-ratio
                #   /key-metrics  → marketCap, returnOnEquity, evToEBITDA
                # Both endpoints are best-effort; symbols missing either
                # response still get profile data persisted.
                pe_fwd = None
                ps_fwd = None
                ev_ebitda = None
                roe = None
                ebitda_margin = None
                try:
                    km = get_key_metrics(sym, period="annual", limit=1)
                    if km and isinstance(km, list) and len(km) > 0:
                        latest = km[0]
                        roe = latest.get("returnOnEquity")
                        ev_ebitda = latest.get("evToEBITDA")
                        # earningsYield is the inverse of P/E — if /ratios
                        # didn't provide P/E below, we'll fall back to this.
                        _ey = latest.get("earningsYield")
                        if _ey and float(_ey) != 0 and pe_fwd is None:
                            try: pe_fwd = round(1.0 / float(_ey), 4)
                            except Exception: pass
                        # Backstop market cap if profile didn't return it.
                        if mkt_cap is None:
                            mkt_cap = latest.get("marketCap")
                except Exception:
                    pass  # Key metrics are optional; profile data alone is valuable
                try:
                    from ..integrations.fmp import get_ratios
                    rt = get_ratios(sym, period="annual", limit=1)
                    if rt and isinstance(rt, list) and len(rt) > 0:
                        r0 = rt[0]
                        pe_fwd = r0.get("priceToEarningsRatio") or pe_fwd
                        ps_fwd = r0.get("priceToSalesRatio") or ps_fwd
                        ebitda_margin = r0.get("ebitdaMargin")
                except Exception:
                    pass  # Ratios endpoint is optional

                # Unit conversion: FMP returns roe + ebitda_margin as
                # decimal fractions (0.15 = 15%). The frontend filters
                # `roe` with `roeRaw > 1` to discard values that look
                # like decimal fractions, so we need to store percentage
                # points (15.0 for 15%, not 0.15). Same for margin.
                if roe is not None:
                    try: roe = round(float(roe) * 100.0, 4)
                    except Exception: roe = None
                if ebitda_margin is not None:
                    try: ebitda_margin = round(float(ebitda_margin) * 100.0, 4)
                    except Exception: ebitda_margin = None

                # Upsert into screen_results
                with eng.begin() as conn:
                    # row_kind='profile' — this is a profile-only stub (no
                    # factor scores). Marking it keeps it out of factor-screen
                    # reads, which select the latest run WHERE score_total IS
                    # NOT NULL (and can also filter row_kind='factor').
                    conn.execute(text("""
                        INSERT INTO screen_results (
                            symbol, region, run_ts, sector, industry, country,
                            market_cap, price, div_yield, pe_fwd, ps_fwd,
                            ev_ebitda, roe, ebitda_margin, row_kind
                        ) VALUES (
                            :sym, 'us', :ts, :sector, :industry, :country,
                            :mkt_cap, :price, :div_yield, :pe_fwd, :ps_fwd,
                            :ev_ebitda, :roe, :ebitda_margin, 'profile'
                        )
                    """), {
                        "sym": sym, "ts": now, "sector": sector,
                        "industry": industry, "country": country,
                        "mkt_cap": mkt_cap, "price": price,
                        "div_yield": div_yield, "pe_fwd": pe_fwd,
                        "ps_fwd": ps_fwd, "ev_ebitda": ev_ebitda,
                        "roe": roe, "ebitda_margin": ebitda_margin,
                    })
                upserted += 1
            except Exception as e:
                log.debug("quick profile enrich for %s failed: %s", sym, e)

        if upserted > 0:
            log.info("quick_profile_enrich: seeded %d/%d symbols into screen_results", upserted, len(symbols))
            # Clear enrichment cache so get_enriched_symbols() picks up new data
            from ..engines.symbol_enrichment import invalidate_enrichment_cache
            invalidate_enrichment_cache()
    except Exception as e:
        log.warning("_quick_profile_enrich failed for %s: %s", user_id, e)


def _run_enrich_critical(user_id: str, account_id: str) -> None:
    """Synchronous critical enrichment: prices, profiles, lifecycle, and holdings.

    Called synchronously in the import endpoint so the frontend sees real
    data immediately on first page load. Must complete within ~30s.
    """
    try:
        _invalidate_all_portfolio_caches(user_id)
        # 1. Ensure price + consensus data for held symbols
        _ensure_held_symbols_fresh(user_id, account_id)
        # 2. Fetch FMP profiles + key-metrics → seed screen_results
        _quick_profile_enrich(user_id, account_id)
        # 3. Re-invalidate caches (fresh data now available)
        _invalidate_all_portfolio_caches(user_id)
        # 4. Enrich holdings (now with profile data in screen_results)
        from ..engines.portfolio_rebalance import enrich_holdings
        enrich_holdings(user_id=user_id, region="us", account_id=account_id)
        # 5. Sync symbol lifecycle (unified tiering)
        try:
            from ..engines.symbol_lifecycle import sync_lifecycle_from_portfolio
            from ..engines.coverage_manager import invalidate_lifecycle_check
            sync_lifecycle_from_portfolio(user_id, region="us")
            invalidate_lifecycle_check()
        except Exception as e2:
            log.debug("post-import lifecycle sync failed for %s: %s", user_id, e2)
    except Exception as e:
        log.warning("post-import critical enrich failed for %s: %s", user_id, e)


def _run_enrich_secondary(user_id: str, account_id: str) -> None:
    """Background task: slower enrichment after CSV import.

    Runs analyst rankings, extended history backfill, and other non-critical
    tasks that don't need to complete before the frontend first loads.
    """
    try:
        # Trigger analyst for holdings missing research (eliminates PENDING state)
        if POST_IMPORT_ANALYST_ENABLED:
            try:
                from ..engines.analyst import run_analyst_latest
                missing = _find_symbols_missing_research(user_id)
                if missing:
                    log.info("post-import: triggering analyst for %d unanalyzed symbols: %s",
                             len(missing), missing[:10])
                    run_analyst_latest(symbols_override=missing, user_id=user_id)
            except Exception as e3:
                log.warning("post-import analyst trigger failed for %s: %s", user_id, e3)
        # Extended history backfill for chart data
        _backfill_extended_history(user_id)
        # Final cache invalidation after all background work
        _invalidate_all_portfolio_caches(user_id)
    except Exception as e:
        log.warning("post-import secondary enrich failed for %s: %s", user_id, e)


def _run_enrich(user_id: str, account_id: str) -> None:
    """Legacy combined enrichment — used by transaction lot import path.

    For standard CSV import, prefer _run_enrich_critical (sync) +
    _run_enrich_secondary (async) for better UX.
    """
    _run_enrich_critical(user_id, account_id)
    _run_enrich_secondary(user_id, account_id)


def _ensure_held_symbols_fresh(user_id: str, account_id: str | None = None) -> None:
    """Ensure price + consensus data exists for all held symbols.

    Called after CSV import so that xray/metrics/review endpoints return
    real data on first page load instead of nulls/zeros.

    Uses sync_daily_history with 400-day lookback (not the 30-day orchestrator
    refresh) so that the HoldingDetail price chart has enough data.
    """
    try:
        from ..data.market_data import sync_daily_history
        from ..engines.pipeline_orchestrator import ensure_fresh
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM portfolio_positions "
                "WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL"
            ), {"uid": user_id}).fetchall()
        symbols = [str(r[0]).upper().strip() for r in rows if r[0]]
        if not symbols:
            return

        succeeded = 0
        failed_syms = []
        for sym in symbols:
            try:
                # Backfill 730 days (2 years) of price history for chart data
                sync_daily_history(sym, lookback_days=730, region="us")
                succeeded += 1
            except Exception as e:
                log.warning("price backfill for %s failed: %s", sym, e)
                failed_syms.append(sym)
            try:
                # Consensus data via orchestrator (freshness-aware, skips if fresh)
                ensure_fresh(sym, sources=["consensus"])
            except Exception as e:
                log.warning("consensus refresh for %s failed: %s", sym, e)

        if failed_syms:
            log.warning(
                "price backfill: %d/%d succeeded, failed: %s",
                succeeded, len(symbols), failed_syms[:10],
            )
        else:
            log.info("price backfill: all %d symbols succeeded", succeeded)
    except Exception as e:
        log.warning("_ensure_held_symbols_fresh failed for %s: %s", user_id, e)


def _find_symbols_missing_research(user_id: str) -> list[str]:
    """Return held symbols that have no analyst_rankings row (PENDING)."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT UPPER(p.symbol) "
                "FROM portfolio_positions p "
                "LEFT JOIN analyst_rankings a ON UPPER(p.symbol) = UPPER(a.symbol) "
                "WHERE (p.user_id = :uid OR p.user_id IS NULL) "
                "AND p.symbol IS NOT NULL AND a.symbol IS NULL"
            ), {"uid": user_id}).fetchall()
        return [str(r[0]) for r in rows if r[0]]
    except Exception as e:
        log.warning("_find_symbols_missing_research failed: %s", e)
        return []


def _backfill_extended_history(user_id: str) -> None:
    """Backfill 5 years of price history for symbols with sparse data.

    Runs as part of _warm_and_invalidate to ensure YTD/1Y/5Y charts
    have sufficient data. Only processes symbols with < 500 rows.
    """
    if not EXTENDED_HISTORY_ENABLED:
        return
    try:
        from ..data.market_data import sync_daily_history
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM portfolio_positions "
                "WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL"
            ), {"uid": user_id}).fetchall()
            symbols = [str(r[0]).upper().strip() for r in rows if r[0]]
            if not symbols:
                return
            # Check which symbols have sparse history
            sparse = []
            for sym in symbols:
                cnt = conn.execute(text(
                    "SELECT COUNT(*) FROM market_price_daily "
                    "WHERE symbol = :sym AND region = 'us'"
                ), {"sym": sym}).scalar() or 0
                if cnt < 500:
                    sparse.append(sym)
        if not sparse:
            return
        log.info("extended backfill: %d/%d symbols need more history", len(sparse), len(symbols))
        for sym in sparse:
            try:
                sync_daily_history(sym, lookback_days=1825, region="us")
            except Exception as e:
                log.warning("extended backfill for %s failed: %s", sym, e)
    except Exception as e:
        log.warning("_backfill_extended_history failed: %s", e)


def _warm_and_invalidate(user_id: str, account_id: str | None = None) -> None:
    """Background task: refresh stale data then bust caches so the next
    frontend request gets fresh results instead of cached degraded data."""
    _ensure_held_symbols_fresh(user_id, account_id)
    _backfill_extended_history(user_id)
    _invalidate_all_portfolio_caches(user_id)
    log.info("_warm_and_invalidate done for user %s", user_id)


@router.post("/import-csv", dependencies=[Depends(rate_limit("10/minute"))])
async def import_csv_v2(
    request: Request,
    background_tasks: BackgroundTasks,
    account_id: Optional[str] = Query(None),
    mode: Optional[str] = Query(None),
    account_type: Optional[str] = Query(None),
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    Import portfolio positions from CSV file upload or JSON array.

    File upload (multipart/form-data):
        file: <csv bytes>

    JSON body (application/json):
        [{\"symbol\": \"AAPL\", \"quantity\": 10, \"avg_cost_usd\": 150.0}, ...]

    Mode:
        merge (default) — upsert existing, add new
        replace — delete all existing positions first, then import
        append — only add symbols not already in portfolio

    Returns {imported, skipped, errors, warnings}.
    """
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")

    # Non-Advisor users always import to MAIN (unified portfolio)
    if acct != settings.DEFAULT_ACCOUNT_ID:
        from ..engines.billing import is_plan_at_least
        if not is_plan_at_least(uid, "advisor"):
            acct = settings.DEFAULT_ACCOUNT_ID

    import_mode = (mode or "merge").strip().lower()
    if import_mode not in ("merge", "replace", "append"):
        raise HTTPException(status_code=422, detail=f"Invalid mode '{import_mode}'. Use: merge, replace, append")
    content_type = request.headers.get("content-type", "")

    # --- parse rows from request --------------------------------------------
    rows: list[dict] = []
    parse_errors: list[str] = []

    if "multipart" in content_type or "text/csv" in content_type:
        # File upload path
        form = await request.form()
        uploaded = form.get("file")
        if uploaded is None or not hasattr(uploaded, "read"):
            raise HTTPException(status_code=400, detail="'file' field missing from form data")
        content = await uploaded.read()
        if len(content) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="CSV exceeds 5 MB limit")
        try:
            import pandas as pd
            buf = io.BytesIO(content)
            df = pd.read_csv(buf)
            # Normalize headers: lowercase, strip, replace spaces/special chars with underscore
            import re
            df.columns = [re.sub(r'[^a-z0-9]+', '_', c.strip().lower()).strip('_') for c in df.columns]
            # Auto-detect transaction lots format (has action + date columns)
            cols_set = set(df.columns)
            has_action = "action" in cols_set
            has_date = bool(cols_set & {"date", "trade_date", "transaction_date"})
            if has_action and has_date:
                from ..integrations.csv_import import import_positions_csv
                result = import_positions_csv(content, filename="transactions.csv", account_id=acct, user_id=uid)
                if result.get("ok"):
                    background_tasks.add_task(_run_enrich, uid, acct)
                    result["imported"] = result.get("rows_inserted", 0)
                    result["mode"] = "lots"
                return result
            # Accept: symbol + (quantity|qty) + optional avg_cost/avg_cost_usd
            col_map: dict[str, str] = {}
            for col in df.columns:
                if col in ("symbol", "ticker", "stock"):
                    col_map["symbol"] = col
                elif col in ("quantity", "qty", "shares", "units"):
                    col_map["quantity"] = col
                elif col in ("avg_cost", "avg_cost_usd", "cost", "price", "avg_price",
                             "cost_basis", "average_cost"):
                    col_map["avg_cost_usd"] = col
            if "symbol" not in col_map or "quantity" not in col_map:
                # Fallback: treat as positional columns (symbol, quantity, avg_cost)
                # This handles headerless CSV like "AAPL,10,150" where pandas
                # treats the first row as headers.
                if len(df.columns) >= 2:
                    new_cols = list(df.columns)
                    new_cols[0] = "symbol"
                    new_cols[1] = "quantity"
                    if len(new_cols) >= 3:
                        new_cols[2] = "avg_cost_usd"
                    df.columns = new_cols
                    col_map = {"symbol": "symbol", "quantity": "quantity"}
                    if len(df.columns) >= 3:
                        col_map["avg_cost_usd"] = "avg_cost_usd"
                    # Re-insert the first row (pandas consumed it as header)
                    first_row = {"symbol": str(df.columns[0]).strip().upper()}
                    # Actually, after renaming columns the original header values
                    # are lost. We need to recover from the original parse.
                    # Simpler: re-parse with header=None
                    buf.seek(0)
                    df = pd.read_csv(buf, header=None)
                    col_count = len(df.columns)
                    df.columns = (["symbol", "quantity"] +
                                  (["avg_cost_usd"] if col_count >= 3 else []) +
                                  [f"_extra_{i}" for i in range(max(0, col_count - 3))])
                    col_map = {"symbol": "symbol", "quantity": "quantity"}
                    if col_count >= 3:
                        col_map["avg_cost_usd"] = "avg_cost_usd"
                    log.info("import-csv: no header detected, using positional columns")
                else:
                    raise HTTPException(
                        status_code=422,
                        detail=f"CSV must have 'symbol' and 'quantity'/'qty' columns. Got: {list(df.columns)}",
                    )
            for i, r in df.iterrows():
                sym = str(r[col_map["symbol"]]).strip().upper()
                if not sym or sym == "NAN":
                    parse_errors.append(f"row {i+2}: missing symbol")
                    continue
                try:
                    qty = float(r[col_map["quantity"]])
                except (ValueError, TypeError):
                    parse_errors.append(f"row {i+2} ({sym}): invalid quantity")
                    continue
                avg_cost = None
                if "avg_cost_usd" in col_map:
                    try:
                        v = float(r[col_map["avg_cost_usd"]])
                        avg_cost = v if v > 0 else None
                    except (ValueError, TypeError):
                        pass
                rows.append({"symbol": sym, "quantity": qty, "avg_cost_usd": avg_cost})
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"CSV parse error: {e}")

    elif "application/json" in content_type:
        # JSON body path
        try:
            body = await request.json()
            if not isinstance(body, list):
                raise HTTPException(status_code=422, detail="JSON body must be an array of position objects")
            for i, item in enumerate(body):
                if not isinstance(item, dict):
                    parse_errors.append(f"item {i}: not an object")
                    continue
                sym = str(item.get("symbol", "")).strip().upper()
                if not sym:
                    parse_errors.append(f"item {i}: missing symbol")
                    continue
                try:
                    qty = float(item.get("quantity", item.get("qty", 0)))
                except (ValueError, TypeError):
                    parse_errors.append(f"item {i} ({sym}): invalid quantity")
                    continue
                avg_cost = None
                for k in ("avg_cost_usd", "avg_cost", "cost", "price"):
                    if k in item and item[k] is not None:
                        try:
                            v = float(item[k])
                            if v > 0:
                                avg_cost = v
                            break
                        except (ValueError, TypeError):
                            pass
                rows.append({"symbol": sym, "quantity": qty, "avg_cost_usd": avg_cost})
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"JSON parse error: {e}")
    else:
        raise HTTPException(
            status_code=415,
            detail="Content-Type must be multipart/form-data (file upload) or application/json",
        )

    if not rows and not parse_errors:
        return {"ok": True, "imported": 0, "skipped": [], "errors": [], "warnings": []}

    # --- validate + upsert --------------------------------------------------
    engine = get_engine()
    now = datetime.now(timezone.utc)

    # Load known symbols from screen_results (best-effort)
    known_symbols: set[str] = set()
    try:
        if has_table("screen_results"):
            with engine.connect() as conn:
                sym_rows = conn.execute(text("SELECT DISTINCT symbol FROM screen_results")).all()
                known_symbols = {str(r[0]).upper() for r in sym_rows}
    except Exception as e:
        log.warning("import-csv: could not load screen_results symbols: %s", e)

    imported = 0
    skipped: list[str] = []
    warnings: list[str] = []

    # Pre-load existing symbols for append mode
    existing_symbols: set[str] = set()
    if import_mode == "append":
        with engine.connect() as conn:
            existing_rows = conn.execute(text(
                "SELECT UPPER(symbol) FROM portfolio_positions "
                "WHERE account_id = :acct AND (user_id = :uid OR user_id IS NULL) "
                "AND COALESCE(qty, 0) <> 0"
            ), {"acct": acct, "uid": uid}).all()
            existing_symbols = {r[0] for r in existing_rows}

    with engine.begin() as conn:
        # Replace mode: delete all existing positions first
        if import_mode == "replace":
            conn.execute(text(
                "DELETE FROM portfolio_positions WHERE account_id = :acct "
                "AND (user_id = :uid OR user_id IS NULL)"
            ), {"acct": acct, "uid": uid})

        for row in rows:
            sym = row["symbol"]
            qty = row["quantity"]
            avg_cost = row["avg_cost_usd"] or 0.0

            if not sym:
                skipped.append(f"{sym}: empty symbol")
                continue

            if qty == 0:
                skipped.append(f"{sym}: zero quantity skipped")
                continue

            # Append mode: skip symbols that already exist
            if import_mode == "append" and sym in existing_symbols:
                skipped.append(f"{sym}: already in portfolio (append mode)")
                continue

            if known_symbols and sym not in known_symbols:
                warnings.append(f"{sym}: not in screener universe (imported with warning)")

            conn.execute(text("""
                INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, updated_at)
                VALUES (:account_id, :symbol, :user_id, :qty, :avg_cost, :updated_at)
                ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                    qty        = EXCLUDED.qty,
                    avg_cost   = CASE WHEN EXCLUDED.avg_cost > 0 THEN EXCLUDED.avg_cost
                                      ELSE portfolio_positions.avg_cost END,
                    updated_at = EXCLUDED.updated_at
            """), {
                "account_id": acct,
                "symbol": sym,
                "user_id": uid,
                "qty": round(qty, 6),
                "avg_cost": round(avg_cost, 6),
                "updated_at": now,
            })
            imported += 1

    # Critical enrichment: prices + lifecycle + holdings (synchronous, ~5-15s)
    # This ensures the frontend sees real data on first load after import.
    if imported > 0:
        try:
            from starlette.concurrency import run_in_threadpool
            await run_in_threadpool(_run_enrich_critical, uid, acct)
        except Exception as e:
            log.warning("sync enrich failed for %s, deferring to background: %s", uid, e)
        # Slower enrichment: analyst rankings, extended history (background)
        background_tasks.add_task(_run_enrich_secondary, uid, acct)

    # Auto-create client metadata for non-MAIN accounts (Advisor tier)
    if imported > 0 and acct != settings.DEFAULT_ACCOUNT_ID and has_table("client_portfolio_metadata"):
        try:
            with engine.connect() as conn:
                _ensure_client_metadata(conn, uid, acct)
                conn.commit()
        except Exception as e:
            log.warning("import-csv: failed to create client metadata for %s: %s", acct, e)

    # Persist account_type if provided (all tiers)
    if imported > 0 and account_type and has_table("client_portfolio_metadata"):
        try:
            from ..engines.account_type_utils import upsert_account_type, VALID_ACCOUNT_TYPES
            if account_type in VALID_ACCOUNT_TYPES:
                with engine.connect() as conn:
                    upsert_account_type(uid, acct, account_type, conn)
                    conn.commit()
        except Exception as e:
            log.warning("import-csv: failed to set account_type for %s: %s", acct, e)

    log.info("import-csv: user=%s mode=%s imported=%d skipped=%d warnings=%d",
             uid, import_mode, imported, len(skipped) + len(parse_errors), len(warnings))

    return {
        "ok": True,
        "imported": imported,
        "mode": import_mode,
        "skipped": skipped + parse_errors,
        "errors": [],
        "warnings": warnings,
    }


@router.get("/positions", dependencies=[])
def portfolio_positions(
    account_id: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    reg = str(region or "us").strip().lower() or "us"
    engine = get_engine()
    if has_table("market_price_daily"):
        sql = text(
            """
            WITH latest_price AS (
                SELECT p.symbol, p.close
                FROM market_price_daily p
                JOIN (
                  SELECT symbol, MAX(ts) AS max_ts
                  FROM market_price_daily
                  WHERE region = :region
                  GROUP BY symbol
                ) latest
                  ON latest.symbol = p.symbol AND latest.max_ts = p.ts
                WHERE p.region = :region
            )
            SELECT
                pp.symbol,
                pp.qty,
                pp.avg_cost,
                CASE WHEN COALESCE(pp.avg_cost, 0.0) > 0 THEN TRUE ELSE FALSE END AS cost_basis_known,
                COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0) AS mkt_price,
                pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0) AS mkt_value,
                pp.currency,
                pp.updated_at
            FROM portfolio_positions pp
            LEFT JOIN latest_price lp
              ON UPPER(lp.symbol) = UPPER(pp.symbol)
            WHERE pp.account_id = :acct
              AND (pp.user_id = :uid OR pp.user_id IS NULL)
              AND COALESCE(pp.qty, 0) <> 0
            ORDER BY pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0) DESC, pp.symbol ASC
            """
        )
        params = {"acct": acct, "uid": uid, "region": reg}
    else:
        sql = text(
            """
            SELECT
                symbol,
                qty,
                avg_cost,
                CASE WHEN COALESCE(avg_cost, 0.0) > 0 THEN TRUE ELSE FALSE END AS cost_basis_known,
                mkt_price,
                qty * COALESCE(mkt_price, 0.0) AS mkt_value,
                currency,
                updated_at
            FROM portfolio_positions
            WHERE account_id = :acct
              AND (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
            ORDER BY qty * COALESCE(mkt_price, 0.0) DESC, symbol ASC
            """
        )
        params = {"acct": acct, "uid": uid}
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).mappings().all()]
    # Synthetic demo repair: early demo sessions seeded NVDA with a pre-split
    # $850 cost basis while holding post-split shares. Keep those existing
    # sessions honest without touching real user-entered cost basis.
    if str(acct or "").startswith("DEMO-"):
        for r in rows:
            if str(r.get("symbol") or "").upper() == "NVDA" and float(r.get("avg_cost") or 0) >= 500:
                r["avg_cost"] = round(float(r["avg_cost"]) / 10.0, 4)
    return {"ok": True, "account_id": acct, "count": len(rows), "positions": rows}


# ---------------------------------------------------------------------------
# Screenshot portfolio extraction (Claude Vision)
# ---------------------------------------------------------------------------

@router.post("/extract-screenshot", dependencies=[Depends(rate_limit("5/minute"))])
async def extract_screenshot(
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Extract portfolio positions or transactions from a screenshot using Claude Vision."""
    if not settings.SCREENSHOT_EXTRACT_ENABLED:
        raise HTTPException(status_code=503, detail="Screenshot extraction not enabled")

    form = await request.form()
    file = form.get("file")
    if file is None or not hasattr(file, "read"):
        raise HTTPException(status_code=400, detail="No file uploaded")

    image_bytes = await file.read()
    if len(image_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image too large (max 10 MB)")

    content_type = getattr(file, "content_type", "image/png") or "image/png"
    if not content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail=f"Invalid file type: {content_type}. Please upload an image.")

    from ..engines.screenshot_extract import extract_portfolio_from_screenshot

    result = extract_portfolio_from_screenshot(image_bytes, content_type)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("error", "Extraction failed"))

    return result


# ---------------------------------------------------------------------------
# Position management — add, edit, delete individual positions
# ---------------------------------------------------------------------------

@router.post("/positions")
def add_position(
    body: dict,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Add a single position. Upserts if symbol already exists.

    Phase 7.33 — accepts optional `purchase_date` (ISO YYYY-MM-DD).
    When present, the enrichment layer can split-adjust the cost basis
    for any splits that occurred after that date. Nullable for
    backwards-compat; legacy and aggregate-only imports still work.
    """
    sym = str(body.get("symbol", "")).strip().upper()
    if not sym:
        raise HTTPException(status_code=422, detail="symbol is required")
    qty = float(body.get("qty", body.get("quantity", 0)))
    avg_cost = float(body.get("avg_cost", body.get("avg_cost_usd", 0)))
    acct = _resolve_account_id(user_id, account_id or body.get("account_id"))
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")

    purchase_date_raw = body.get("purchase_date") or body.get("acquired_at") or body.get("trade_date")
    purchase_date = _coerce_iso_date(purchase_date_raw) if purchase_date_raw else None

    now = datetime.now(timezone.utc)
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, purchase_date, updated_at)
            VALUES (:acct, :sym, :uid, :qty, :cost, :pd, :ts)
            ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                qty = EXCLUDED.qty,
                avg_cost = EXCLUDED.avg_cost,
                purchase_date = COALESCE(EXCLUDED.purchase_date, portfolio_positions.purchase_date),
                updated_at = EXCLUDED.updated_at
        """), {
            "acct": acct, "sym": sym, "uid": uid, "qty": qty, "cost": avg_cost,
            "pd": purchase_date, "ts": now,
        })
    _invalidate_all_portfolio_caches(uid)
    return {
        "ok": True, "symbol": sym, "qty": qty, "avg_cost": avg_cost,
        "purchase_date": purchase_date.isoformat() if purchase_date else None,
    }


@router.patch("/positions/{symbol}")
def update_position(
    symbol: str,
    body: dict,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Update qty and/or avg_cost for a single position."""
    sym = symbol.strip().upper()
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    now = datetime.now(timezone.utc)

    updates = []
    params: dict = {"acct": acct, "sym": sym, "uid": uid, "ts": now}
    if "qty" in body:
        updates.append("qty = :qty")
        params["qty"] = float(body["qty"])
    if "avg_cost" in body:
        updates.append("avg_cost = :cost")
        params["cost"] = float(body["avg_cost"])
    # Phase 7.33 — accept purchase_date PATCH so the pre-split adjust
    # UX can backfill a date without touching qty / cost. Explicit null
    # ("purchase_date": null) clears the date; omitting the key leaves
    # it unchanged.
    if "purchase_date" in body:
        pd_raw = body["purchase_date"]
        pd = _coerce_iso_date(pd_raw) if pd_raw else None
        updates.append("purchase_date = :pd")
        params["pd"] = pd
    if not updates:
        raise HTTPException(status_code=422, detail="nothing to update (provide qty, avg_cost, and/or purchase_date)")
    updates.append("updated_at = :ts")

    engine = get_engine()
    with engine.begin() as conn:
        result = conn.execute(text(f"""
            UPDATE portfolio_positions SET {', '.join(updates)}
            WHERE account_id = :acct AND UPPER(symbol) = :sym
              AND (user_id = :uid OR user_id IS NULL)
        """), params)
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail=f"Position {sym} not found")
    _invalidate_all_portfolio_caches(uid)
    # Sync lifecycle after position update
    try:
        from ..engines.symbol_lifecycle import sync_lifecycle_from_portfolio
        from ..engines.coverage_manager import invalidate_lifecycle_check
        sync_lifecycle_from_portfolio(uid, region="us")
        invalidate_lifecycle_check()
    except Exception:
        pass
    return {"ok": True, "symbol": sym, "updated": list(body.keys())}


@router.delete("/positions/{symbol}")
def delete_position(
    symbol: str,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Delete a single position (and its lots)."""
    sym = symbol.strip().upper()
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    engine = get_engine()
    with engine.begin() as conn:
        result = conn.execute(text("""
            DELETE FROM portfolio_positions
            WHERE account_id = :acct AND UPPER(symbol) = :sym
              AND (user_id = :uid OR user_id IS NULL)
        """), {"acct": acct, "sym": sym, "uid": uid})
        # Also delete lots
        if has_table("portfolio_lots"):
            conn.execute(text("""
                DELETE FROM portfolio_lots
                WHERE UPPER(symbol) = :sym AND (user_id = :uid OR user_id IS NULL)
            """), {"sym": sym, "uid": uid})
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"Position {sym} not found")
    _invalidate_all_portfolio_caches(uid)
    # Sync lifecycle after position delete
    try:
        from ..engines.symbol_lifecycle import sync_lifecycle_from_portfolio
        from ..engines.coverage_manager import invalidate_lifecycle_check
        sync_lifecycle_from_portfolio(uid, region="us")
        invalidate_lifecycle_check()
    except Exception:
        pass
    return {"ok": True, "deleted": sym}


@router.get("/export-csv")
def export_csv(
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Export portfolio positions as a CSV download — enriched with market value,
    cost basis, P&L and sector/valuation metrics (was bare symbol,qty,avg_cost,
    and hand-concatenated which broke on any comma in a field)."""
    import io as _io
    import csv as _csv
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT symbol, qty, avg_cost, mkt_value
            FROM portfolio_positions
            WHERE account_id = :acct AND (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
            ORDER BY symbol ASC
        """), {"acct": acct, "uid": uid}).mappings().all()

    symbols = [str(r["symbol"]).upper() for r in rows if r.get("symbol")]
    # Batch enrichment (sector + key valuation metrics). Never breaks the export.
    enr: dict = {}
    try:
        from ..engines.symbol_enrichment import get_enriched_symbols
        enr = get_enriched_symbols(symbols) or {}
    except Exception:
        enr = {}

    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(["symbol", "qty", "avg_cost", "market_value", "cost_basis",
                "pnl", "pnl_pct", "sector", "fwd_pe", "div_yield", "beta"])
    for r in rows:
        sym = str(r["symbol"]).upper()
        try:
            qty = float(r.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0.0
        try:
            avg = float(r.get("avg_cost") or 0)
        except (TypeError, ValueError):
            avg = 0.0
        mv = r.get("mkt_value")
        try:
            mv = float(mv) if mv is not None else None
        except (TypeError, ValueError):
            mv = None
        cost_basis = qty * avg if (qty and avg) else None
        pnl = (mv - cost_basis) if (mv is not None and cost_basis is not None) else None
        pnl_pct = (pnl / cost_basis) if (pnl is not None and cost_basis) else None
        e = enr.get(sym, {}) if isinstance(enr, dict) else {}

        def _g(key):
            v = e.get(key) if isinstance(e, dict) else None
            return v if v is not None else ""

        w.writerow([
            sym, qty, round(avg, 4) if avg else "",
            round(mv, 2) if mv is not None else "",
            round(cost_basis, 2) if cost_basis is not None else "",
            round(pnl, 2) if pnl is not None else "",
            f"{pnl_pct * 100:.1f}%" if pnl_pct is not None else "",
            _g("sector"), _g("pe_fwd"), _g("div_yield"), _g("beta"),
        ])

    from starlette.responses import StreamingResponse
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=portfolio.csv"},
    )


# ---------------------------------------------------------------------------
# Portfolio accounts (distinct account_ids that have positions)
# ---------------------------------------------------------------------------

@router.get("/accounts", dependencies=[])
def portfolio_accounts(user_id: str = Depends(get_authenticated_user_id)):
    """Return all account_ids that have at least one position for this user."""
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    engine = get_engine()
    accounts = []
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT DISTINCT account_id
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND COALESCE(qty, 0) <> 0
                ORDER BY account_id
            """),
            {"uid": uid},
        ).all()
        accounts = [r[0] for r in rows]

    # Also include broker connections so accounts appear even before first sync
    if has_table("broker_connections"):
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT DISTINCT account_id
                    FROM broker_connections
                    WHERE user_id = :uid AND status NOT IN ('disconnected', 'pending')
                """),
                {"uid": uid},
            ).all()
            for (acct_id,) in rows:
                if acct_id not in accounts:
                    accounts.append(acct_id)

    # Always include the default account
    if settings.DEFAULT_ACCOUNT_ID not in accounts:
        accounts.insert(0, settings.DEFAULT_ACCOUNT_ID)

    # Also include metadata-only accounts (created but no positions yet)
    if has_table("client_portfolio_metadata"):
        with engine.connect() as conn:
            meta_acct_rows = conn.execute(
                text("SELECT DISTINCT account_id FROM client_portfolio_metadata WHERE user_id = :uid"),
                {"uid": uid},
            ).all()
            for (acct_id,) in meta_acct_rows:
                if acct_id not in accounts:
                    accounts.append(acct_id)

    # Enrich with client metadata (if table exists)
    metadata_map: dict[str, dict] = {}
    if has_table("client_portfolio_metadata"):
        with engine.connect() as conn:
            meta_rows = conn.execute(
                text("""
                    SELECT account_id, client_name, portfolio_type, status, notes, created_at, account_type
                    FROM client_portfolio_metadata
                    WHERE user_id = :uid
                """),
                {"uid": uid},
            ).all()
            for r in meta_rows:
                metadata_map[r[0]] = {
                    "client_name": r[1],
                    "portfolio_type": r[2],
                    "status": r[3],
                    "notes": r[4],
                    "created_at": str(r[5]) if r[5] else None,
                    "account_type": r[6] or "taxable",
                }

    # Add tax_classification to each account
    from ..engines.tax_engine import get_tax_config
    from ..engines.account_type_utils import get_tax_classification
    tax_cfg = get_tax_config(uid)
    user_citizenship = tax_cfg.get("citizenship", "US")
    user_tax_residence = tax_cfg.get("tax_residence", "US")

    enriched = []
    for acct_id in accounts:
        entry: dict = {"account_id": acct_id}
        if acct_id in metadata_map:
            entry.update(metadata_map[acct_id])
        acct_type = entry.get("account_type", "taxable")
        entry["tax_classification"] = get_tax_classification(acct_type, user_tax_residence, user_citizenship)
        enriched.append(entry)

    return {"ok": True, "accounts": enriched}


# ---------------------------------------------------------------------------
# Create / update portfolio accounts (multi-account support)
# ---------------------------------------------------------------------------

import re
import secrets


def _slugify_account_name(name: str) -> str:
    """Convert a human-friendly account name to a URL-safe account_id."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower())
    slug = slug.strip("-")[:32]
    return slug or "account"


class _CreateAccountBody(BaseModel):
    name: str
    account_type: str = "taxable"


@router.post("/accounts", dependencies=[])
async def create_portfolio_account(
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Create a new portfolio account. Starter: 1 account. Pro: unlimited."""
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        raw = await request.json()
        body = _CreateAccountBody(**raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body (need name, optional account_type)")

    name = body.name.strip()
    account_type = body.account_type.strip()

    if not name:
        raise HTTPException(status_code=400, detail="Account name is required")

    from ..engines.account_type_utils import VALID_ACCOUNT_TYPES
    if account_type not in VALID_ACCOUNT_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid account_type: {account_type}")

    # Check tier limits
    from ..engines.billing import get_user_plan
    plan = get_user_plan(uid)
    tier = plan.get("tier", "starter") if plan else "starter"
    is_pro = tier in ("pro", "investor", "advisor")

    engine = get_engine()

    if not is_pro:
        # Starter: only 1 account allowed (the primary account)
        with engine.connect() as conn:
            count = 0
            # Count from positions
            row = conn.execute(text(
                "SELECT COUNT(DISTINCT account_id) FROM portfolio_positions "
                "WHERE (user_id = :uid OR user_id IS NULL) AND COALESCE(qty, 0) <> 0"
            ), {"uid": uid}).fetchone()
            count = row[0] if row else 0
            # Also count from metadata
            if has_table("client_portfolio_metadata"):
                row2 = conn.execute(text(
                    "SELECT COUNT(DISTINCT account_id) FROM client_portfolio_metadata WHERE user_id = :uid"
                ), {"uid": uid}).fetchone()
                count = max(count, row2[0] if row2 else 0)

        if count >= settings.STARTER_MAX_ACCOUNTS:
            raise HTTPException(
                status_code=403,
                detail="upgrade_required",
                headers={"X-Upgrade-Reason": "multi-account"},
            )

    # Generate account_id from name
    account_id = _slugify_account_name(name)
    if account_id == settings.DEFAULT_ACCOUNT_ID:
        account_id = f"{account_id}-{secrets.token_hex(2)}"

    # Check collision
    with engine.connect() as conn:
        if has_table("client_portfolio_metadata"):
            existing = conn.execute(text(
                "SELECT 1 FROM client_portfolio_metadata WHERE user_id = :uid AND account_id = :acct"
            ), {"uid": uid, "acct": account_id}).fetchone()
            if existing:
                account_id = f"{account_id}-{secrets.token_hex(2)}"

        # Create metadata row
        from ..engines.account_type_utils import upsert_account_type
        if has_table("client_portfolio_metadata"):
            is_sqlite = conn.engine.dialect.name == "sqlite"
            now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
            conn.execute(text(f"""
                INSERT INTO client_portfolio_metadata (user_id, account_id, client_name, account_type, created_at, updated_at)
                VALUES (:uid, :acct, :name, :atype, {now_expr}, {now_expr})
            """), {"uid": uid, "acct": account_id, "name": name, "atype": account_type})
            conn.commit()

    return {"ok": True, "account_id": account_id, "name": name, "account_type": account_type}


class _UpdateAccountBody(BaseModel):
    name: Optional[str] = None
    account_type: Optional[str] = None


@router.patch("/accounts/{account_id}", dependencies=[])
async def update_portfolio_account(
    account_id: str,
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Update account name and/or account_type."""
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        raw = await request.json()
        body = _UpdateAccountBody(**raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    name = body.name
    account_type = body.account_type

    if account_type:
        from ..engines.account_type_utils import VALID_ACCOUNT_TYPES
        if account_type not in VALID_ACCOUNT_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid account_type: {account_type}")

    if not name and not account_type:
        raise HTTPException(status_code=400, detail="Nothing to update (provide name and/or account_type)")

    engine = get_engine()
    if not has_table("client_portfolio_metadata"):
        raise HTTPException(status_code=404, detail="Account metadata not available")

    with engine.connect() as conn:
        existing = conn.execute(text(
            "SELECT 1 FROM client_portfolio_metadata WHERE user_id = :uid AND account_id = :acct"
        ), {"uid": uid, "acct": account_id}).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")

        updates = []
        params: dict = {"uid": uid, "acct": account_id}
        if name:
            updates.append("client_name = :name")
            params["name"] = name.strip()
        if account_type:
            updates.append("account_type = :atype")
            params["atype"] = account_type

        is_sqlite = conn.engine.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        updates.append(f"updated_at = {now_expr}")

        conn.execute(text(f"""
            UPDATE client_portfolio_metadata SET {', '.join(updates)}
            WHERE user_id = :uid AND account_id = :acct
        """), params)
        conn.commit()

    return {"ok": True, "account_id": account_id}


@router.delete("/accounts/{account_id}", dependencies=[])
def delete_portfolio_account(
    account_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Delete all positions and lots for a given account_id."""
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    if account_id == settings.DEFAULT_ACCOUNT_ID:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="Cannot delete the primary account. Delete individual lots instead.")
    engine = get_engine()
    with engine.connect() as conn:
        pos_result = conn.execute(
            text("DELETE FROM portfolio_positions WHERE account_id = :acct AND (user_id = :uid OR user_id IS NULL)"),
            {"acct": account_id, "uid": uid},
        )
        lots_result = conn.execute(
            text("DELETE FROM portfolio_lots WHERE account_id = :acct AND (user_id = :uid OR user_id IS NULL)"),
            {"acct": account_id, "uid": uid},
        )
        # Also remove metadata
        if has_table("client_portfolio_metadata"):
            conn.execute(
                text("DELETE FROM client_portfolio_metadata WHERE account_id = :acct AND user_id = :uid"),
                {"acct": account_id, "uid": uid},
            )
        conn.commit()
    _invalidate_all_portfolio_caches(uid)
    return {
        "ok": True,
        "account_id": account_id,
        "positions_deleted": pos_result.rowcount,
        "lots_deleted": lots_result.rowcount,
    }


# ---------------------------------------------------------------------------
# Client portfolio metadata (Advisor tier)
# ---------------------------------------------------------------------------


@router.put("/accounts/{account_id}/metadata", dependencies=[])
def upsert_account_metadata(
    account_id: str,
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Create or update client metadata for an account. Advisor tier only."""
    import json
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    from ..engines.billing import is_plan_at_least
    if not is_plan_at_least(uid, "advisor"):
        raise HTTPException(status_code=403, detail="Client metadata requires Advisor plan")

    import asyncio
    body = asyncio.get_event_loop().run_until_complete(request.json()) if hasattr(request, "json") else {}
    client_name = body.get("client_name", "")
    portfolio_type = body.get("portfolio_type", "client")
    notes = body.get("notes", "")
    status = body.get("status", "active")

    engine = get_engine()
    is_sqlite = engine.dialect.name == "sqlite"
    with engine.connect() as conn:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO client_portfolio_metadata (user_id, account_id, client_name, portfolio_type, status, notes, updated_at)
                VALUES (:uid, :acct, :name, :ptype, :status, :notes, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id, account_id) DO UPDATE SET
                    client_name = :name, portfolio_type = :ptype, status = :status,
                    notes = :notes, updated_at = CURRENT_TIMESTAMP
            """), {"uid": uid, "acct": account_id, "name": client_name, "ptype": portfolio_type, "status": status, "notes": notes})
        else:
            conn.execute(text("""
                INSERT INTO client_portfolio_metadata (user_id, account_id, client_name, portfolio_type, status, notes, updated_at)
                VALUES (:uid, :acct, :name, :ptype, :status, :notes, now())
                ON CONFLICT(user_id, account_id) DO UPDATE SET
                    client_name = :name, portfolio_type = :ptype, status = :status,
                    notes = :notes, updated_at = now()
            """), {"uid": uid, "acct": account_id, "name": client_name, "ptype": portfolio_type, "status": status, "notes": notes})
        conn.commit()

    return {"ok": True, "account_id": account_id, "client_name": client_name}


def _ensure_client_metadata(conn, user_id: str, account_id: str, client_name: str | None = None) -> None:
    """Auto-create metadata row for a new client account (called on CSV import / broker connect)."""
    if account_id == settings.DEFAULT_ACCOUNT_ID:
        return
    is_sqlite = conn.engine.dialect.name == "sqlite"
    existing = conn.execute(
        text("SELECT 1 FROM client_portfolio_metadata WHERE user_id = :uid AND account_id = :acct"),
        {"uid": user_id, "acct": account_id},
    ).fetchone()
    if existing:
        return
    display_name = client_name or account_id.replace("_", " ").title()
    if is_sqlite:
        conn.execute(text("""
            INSERT OR IGNORE INTO client_portfolio_metadata (user_id, account_id, client_name, portfolio_type, status)
            VALUES (:uid, :acct, :name, 'client', 'active')
        """), {"uid": user_id, "acct": account_id, "name": display_name})
    else:
        conn.execute(text("""
            INSERT INTO client_portfolio_metadata (user_id, account_id, client_name, portfolio_type, status)
            VALUES (:uid, :acct, :name, 'client', 'active')
            ON CONFLICT DO NOTHING
        """), {"uid": user_id, "acct": account_id, "name": display_name})


# ---------------------------------------------------------------------------
# Portfolio lots (transaction history)
# ---------------------------------------------------------------------------

@router.get("/lots", dependencies=[])
def list_lots(
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    engine = get_engine()
    if not has_table("portfolio_lots"):
        return {"ok": True, "account_id": acct, "count": 0, "lots": []}
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT lot_id, user_id, account_id, symbol, action, qty, price,
                   trade_date::TEXT AS trade_date, notes, source, created_at
            FROM portfolio_lots
            WHERE account_id = :acct AND user_id = :uid
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 500
        """), {"acct": acct, "uid": uid}).mappings().all()
    return {"ok": True, "account_id": acct, "count": len(rows), "lots": [dict(r) for r in rows]}


@router.post("/lots", dependencies=[])
def add_lot(
    req: LotReq,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    action = req.action.strip().lower()
    if action not in ("buy", "sell"):
        raise HTTPException(status_code=400, detail="action must be 'buy' or 'sell'")
    if req.qty <= 0:
        raise HTTPException(status_code=400, detail="qty must be > 0")
    if req.price <= 0:
        raise HTTPException(status_code=400, detail="price must be > 0")

    engine = get_engine()
    lot_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    sym = req.symbol.strip().upper()

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, notes, source, created_at, remaining_qty)
            VALUES (:lot_id, :user_id, :account_id, :symbol, :action, :qty, :price, CAST(:trade_date AS DATE), :notes, :source, :created_at, :rem_qty)
        """), {
            "lot_id": lot_id,
            "user_id": uid,
            "account_id": acct,
            "symbol": sym,
            "action": action,
            "qty": req.qty,
            "price": req.price,
            "trade_date": req.trade_date,
            "notes": req.notes,
            "source": "manual",
            "created_at": now,
            "rem_qty": req.qty if action == "buy" else 0,
        })

        # If sell, trigger lot matching for realized gains tracking
        if action == "sell":
            try:
                from ..engines.tax_engine import match_lots_on_sell
                match_lots_on_sell(
                    user_id=uid, account_id=acct, symbol=sym,
                    sell_lot_id=lot_id, sell_qty=req.qty,
                    sell_price=req.price, sell_date=req.trade_date,
                    conn=conn,
                )
            except Exception as e:
                log.warning("lot matching on sell failed (non-fatal): %s", e)

        # Recompute position from all lots for this symbol
        agg = conn.execute(text("""
            SELECT
              SUM(CASE WHEN action='buy' THEN qty ELSE 0 END)        AS buy_qty,
              SUM(CASE WHEN action='sell' THEN qty ELSE 0 END)       AS sell_qty,
              SUM(CASE WHEN action='buy' THEN qty * price ELSE 0 END) AS buy_cost
            FROM portfolio_lots
            WHERE user_id = :uid AND account_id = :acct AND symbol = :sym
        """), {"uid": uid, "acct": acct, "sym": sym}).mappings().first()

        buy_qty = float(agg["buy_qty"] or 0.0)
        sell_qty = float(agg["sell_qty"] or 0.0)
        net_qty = buy_qty - sell_qty
        buy_cost = float(agg["buy_cost"] or 0.0)
        avg_cost = (buy_cost / buy_qty) if buy_qty > 0 else 0.0

        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, updated_at)
            VALUES (:account_id, :symbol, :user_id, :qty, :avg_cost, :updated_at)
            ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                qty        = EXCLUDED.qty,
                avg_cost   = EXCLUDED.avg_cost,
                updated_at = EXCLUDED.updated_at
        """), {
            "account_id": acct,
            "symbol": sym,
            "user_id": uid,
            "qty": round(net_qty, 6),
            "avg_cost": round(avg_cost, 6),
            "updated_at": now,
        })

    _invalidate_all_portfolio_caches(uid)
    return {"ok": True, "lot_id": lot_id, "symbol": sym, "net_qty": round(net_qty, 6)}


@router.delete("/lots/{lot_id}", dependencies=[])
def delete_lot(
    lot_id: str,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = _resolve_account_id(user_id, account_id)
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    engine = get_engine()

    with engine.begin() as conn:
        # Verify ownership before deleting
        existing = conn.execute(text("""
            SELECT symbol FROM portfolio_lots
            WHERE lot_id = :lot_id AND user_id = :uid AND account_id = :acct
        """), {"lot_id": lot_id, "uid": uid, "acct": acct}).first()

        if not existing:
            raise HTTPException(status_code=404, detail="Lot not found")

        sym = str(existing[0]).upper().strip()
        conn.execute(text("DELETE FROM portfolio_lots WHERE lot_id = :lot_id"), {"lot_id": lot_id})

        # Recompute position for this symbol
        agg = conn.execute(text("""
            SELECT
              SUM(CASE WHEN action='buy' THEN qty ELSE 0 END)        AS buy_qty,
              SUM(CASE WHEN action='sell' THEN qty ELSE 0 END)       AS sell_qty,
              SUM(CASE WHEN action='buy' THEN qty * price ELSE 0 END) AS buy_cost
            FROM portfolio_lots
            WHERE user_id = :uid AND account_id = :acct AND symbol = :sym
        """), {"uid": uid, "acct": acct, "sym": sym}).mappings().first()

        buy_qty = float(agg["buy_qty"] or 0.0) if agg else 0.0
        sell_qty = float(agg["sell_qty"] or 0.0) if agg else 0.0
        net_qty = buy_qty - sell_qty
        buy_cost = float(agg["buy_cost"] or 0.0) if agg else 0.0
        avg_cost = (buy_cost / buy_qty) if buy_qty > 0 else 0.0

        now = datetime.now(timezone.utc)
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, updated_at)
            VALUES (:account_id, :symbol, :user_id, :qty, :avg_cost, :updated_at)
            ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                qty        = EXCLUDED.qty,
                avg_cost   = EXCLUDED.avg_cost,
                updated_at = EXCLUDED.updated_at
        """), {
            "account_id": acct,
            "symbol": sym,
            "user_id": uid,
            "qty": round(net_qty, 6),
            "avg_cost": round(avg_cost, 6),
            "updated_at": now,
        })

    _invalidate_all_portfolio_caches(uid)
    return {"ok": True, "lot_id": lot_id, "deleted": True}


# ---------------------------------------------------------------------------
# Equity grants (RSU / option / ESPP) — unvested-concentration awareness
# ---------------------------------------------------------------------------

class GrantReq(BaseModel):
    id: int | None = None
    symbol: str
    grant_type: str = "rsu"           # 'rsu' | 'option' | 'espp'
    total_shares: float
    vested_shares: float = 0.0
    grant_date: str | None = None     # ISO YYYY-MM-DD
    vest_end_date: str | None = None
    strike_price: float | None = None
    account_id: str | None = None
    notes: str | None = None


@router.get("/grants", dependencies=[])
def list_equity_grants(
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    from ..engines.equity_grants import list_grants
    grants = list_grants(user_id, account_id)
    return {"ok": True, "count": len(grants), "grants": grants}


@router.post("/grants", dependencies=[])
def upsert_equity_grant(
    req: GrantReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    from ..engines.equity_grants import upsert_grant
    saved = upsert_grant(user_id, {
        "id": req.id, "symbol": req.symbol, "grant_type": req.grant_type,
        "total_shares": req.total_shares, "vested_shares": req.vested_shares,
        "grant_date": req.grant_date, "vest_end_date": req.vest_end_date,
        "strike_price": req.strike_price, "account_id": req.account_id,
        "notes": req.notes,
    })
    if not saved:
        raise HTTPException(status_code=400, detail="Invalid grant (need symbol + total_shares > 0)")
    return {"ok": True, "grant": saved}


@router.delete("/grants/{grant_id}", dependencies=[])
def delete_equity_grant(
    grant_id: int,
    user_id: str = Depends(get_authenticated_user_id),
):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    from ..engines.equity_grants import delete_grant
    return {"ok": delete_grant(user_id, grant_id)}


# ---------------------------------------------------------------------------
# Portfolio analytics chat
# ---------------------------------------------------------------------------

@router.post("/chat", dependencies=[])
def portfolio_chat(
    req: PortfolioChatReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    return portfolio_chat_response(
        query=req.query,
        account_id=req.account_id,
        user_id=user_id,
        window=req.window,
        region=req.region,
    )


# ---------------------------------------------------------------------------
# Watchlist
# ---------------------------------------------------------------------------

@router.get("/watchlist/symbols", dependencies=[])
def watchlist_symbols(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Fast symbol-only set — used to render ☆/★ buttons without full price data."""
    reg = str(region or "us").strip().lower() or "us"
    engine = get_engine()
    if not has_table("watchlist_items"):
        return {"ok": True, "symbols": []}
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT symbol FROM watchlist_items WHERE user_id = :uid AND region = :reg"),
            {"uid": user_id, "reg": reg},
        ).all()
    return {"ok": True, "symbols": [r[0] for r in rows]}


@router.get("/watchlist", dependencies=[])
def watchlist_get(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return watchlist items enriched with live price, day change %, and analyst view."""
    reg = str(region or "us").strip().lower() or "us"
    engine = get_engine()
    if not has_table("watchlist_items"):
        return {"ok": True, "count": 0, "items": []}

    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT watchlist_id, symbol, region, notes, created_at
                FROM watchlist_items
                WHERE user_id = :uid AND region = :reg
                ORDER BY created_at DESC
            """),
            {"uid": user_id, "reg": reg},
        ).mappings().all()

    items = [dict(r) for r in rows]
    if not items:
        return {"ok": True, "count": 0, "items": []}

    symbols = [item["symbol"] for item in items]

    # Fetch previous-day close for day-change calculation
    prev_close_map: dict[str, float | None] = {}
    if has_table("market_price_daily"):
        with engine.connect() as conn:
            pc_rows = conn.execute(
                text("""
                    SELECT DISTINCT ON (symbol) symbol, close
                    FROM market_price_daily
                    WHERE symbol = ANY(:syms)
                      AND region = :reg
                      AND DATE(ts) < CURRENT_DATE
                    ORDER BY symbol, ts DESC
                """),
                {"syms": symbols, "reg": reg},
            ).all()
        prev_close_map = {r[0]: float(r[1]) for r in pc_rows if r[1] is not None}

    # Fetch analyst data for all symbols in one query
    analyst_map: dict[str, dict] = {}
    if has_table("analyst_rankings"):
        with engine.connect() as conn:
            an_rows = conn.execute(
                text("""
                    SELECT symbol, analyst_view, analyst_score, conviction
                    FROM analyst_rankings
                    WHERE symbol = ANY(:syms)
                      AND region = :reg
                      AND user_id IN (:uid, 'default')
                      AND run_ts = (
                          SELECT MAX(run_ts) FROM analyst_rankings WHERE region = :reg
                      )
                    ORDER BY CASE WHEN user_id = :uid THEN 0 ELSE 1 END
                """),
                {"syms": symbols, "reg": reg, "uid": user_id},
            ).mappings().all()
        for row in an_rows:
            sym = row["symbol"]
            if sym not in analyst_map:
                analyst_map[sym] = dict(row)

    # Enrich items with price and analyst data
    for item in items:
        sym = item["symbol"]
        # Live price
        price = None
        try:
            snap = fetch_price_snapshot(sym, region=reg)
            if snap is not None:
                price = snap.price
        except Exception:
            pass
        item["price"] = price

        # Day change %
        prev = prev_close_map.get(sym)
        if price is not None and prev is not None and prev > 0:
            item["day_change_pct"] = round((price - prev) / prev * 100, 2)
        else:
            item["day_change_pct"] = None

        # Analyst data
        an = analyst_map.get(sym, {})
        item["analyst_view"] = an.get("analyst_view")
        item["analyst_score"] = an.get("analyst_score")
        item["conviction"] = an.get("conviction")

        # Serialize datetime
        if item.get("created_at") and hasattr(item["created_at"], "isoformat"):
            item["created_at"] = item["created_at"].isoformat()

    return {"ok": True, "count": len(items), "items": items}


@router.post("/watchlist", dependencies=[])
def watchlist_add(
    req: WatchlistAddReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = req.symbol.strip().upper()
    reg = str(req.region or "us").strip().lower() or "us"
    if not sym:
        raise HTTPException(status_code=400, detail="symbol is required")

    engine = get_engine()
    if not has_table("watchlist_items"):
        raise HTTPException(status_code=503, detail="Watchlist not available — run migrations first")

    now = datetime.now(timezone.utc)
    watchlist_id = str(uuid.uuid4())

    with engine.begin() as conn:
        existing = conn.execute(
            text("""
                SELECT watchlist_id FROM watchlist_items
                WHERE user_id = :uid AND symbol = :sym AND region = :reg
            """),
            {"uid": user_id, "sym": sym, "reg": reg},
        ).first()
        if existing:
            return {"ok": True, "symbol": sym, "already_exists": True}

        conn.execute(
            text("""
                INSERT INTO watchlist_items (watchlist_id, user_id, symbol, region, notes, created_at, updated_at)
                VALUES (:wid, :uid, :sym, :reg, :notes, :now, :now)
            """),
            {"wid": watchlist_id, "uid": user_id, "sym": sym, "reg": reg, "notes": req.notes, "now": now},
        )

    return {"ok": True, "symbol": sym, "already_exists": False}


@router.delete("/watchlist/{symbol}", dependencies=[])
def watchlist_remove(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = symbol.strip().upper()
    reg = str(region or "us").strip().lower() or "us"
    engine = get_engine()
    if not has_table("watchlist_items"):
        return {"ok": True, "deleted": False}

    with engine.begin() as conn:
        result = conn.execute(
            text("""
                DELETE FROM watchlist_items
                WHERE user_id = :uid AND symbol = :sym AND region = :reg
            """),
            {"uid": user_id, "sym": sym, "reg": reg},
        )
    return {"ok": True, "deleted": result.rowcount > 0}


# ---------------------------------------------------------------------------
# Factor exposure (Phase 6A)
# ---------------------------------------------------------------------------

@router.get("/factor-exposure", dependencies=[])
def get_factor_exposure(
    account_id: str | None = None,
    region: str = "us",
    force: bool = False,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    from datetime import datetime, timezone
    from ..engines.factor_exposure import run_factor_exposure, fetch_factor_exposure
    from ..migrations import has_table
    if not has_table("portfolio_factor_exposure"):
        raise HTTPException(status_code=503, detail="Factor exposure not available — run migrations first")
    acct_id = _resolve_account_id(user_id, account_id)
    existing = fetch_factor_exposure(acct_id)
    if existing is not None and existing.get("tilts_json") and not force:
        # Auto-refresh if older than 24h
        run_ts = existing.get("run_ts")
        if run_ts:
            if isinstance(run_ts, str):
                try:
                    run_ts = datetime.fromisoformat(run_ts.replace("Z", "+00:00"))
                except Exception:
                    run_ts = None
            if run_ts and hasattr(run_ts, "tzinfo"):
                if run_ts.tzinfo is None:
                    run_ts = run_ts.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - run_ts).total_seconds()
                if age < 86400:
                    return existing
    result = run_factor_exposure(account_id=acct_id, user_id=user_id, region=region)
    return result


# ---------------------------------------------------------------------------
# Portfolio X-Ray (instant portfolio intelligence)
# ---------------------------------------------------------------------------

@router.get("/xray", dependencies=[])
def get_portfolio_xray(
    background_tasks: BackgroundTasks,
    account_id: str | None = None,
    region: str = "us",
    display_currency: str = "USD",
    no_cache: bool = False,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    from ..engines.portfolio_xray import compute_portfolio_xray
    result = compute_portfolio_xray(user_id=user_id, account_id=account_id, region=region, display_currency=display_currency, skip_cache=no_cache)
    # Engine convention is `{"ok": bool, ...}` but some failure modes
    # have returned None historically (e.g. an unhandled exception
    # masked behind a try/except). Surface as a clean 500 instead of
    # AttributeError: 'NoneType' object has no attribute 'get' (was the
    # #1 NoneType.get error in Sentry, 54 events / 14d).
    if not isinstance(result, dict):
        raise HTTPException(status_code=500, detail="X-Ray computation returned no result")
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "X-Ray computation failed"))
    # If xray has mostly empty sectors, trigger background data refresh
    # so the next request returns real data
    xray = result.get("xray") or {}
    sector_weights = xray.get("sector_weights") or []
    if not sector_weights or all((s or {}).get("sector") == "Unknown" for s in sector_weights):
        result["data_warming"] = True
        background_tasks.add_task(_warm_and_invalidate, user_id, account_id)
    return result


# ---------------------------------------------------------------------------
# Legacy: IBKR sync
# ---------------------------------------------------------------------------

@router.post("/sync/ibkr", dependencies=[])
def sync_ibkr(req: SyncReq, _user_id: str = Depends(get_authenticated_user_id)):
    from ..integrations.ibkr.sync import sync_ibkr_positions
    return sync_ibkr_positions(account_id=req.account_id)


# ---------------------------------------------------------------------------
# Portfolio intelligence (Phase 6D)
# ---------------------------------------------------------------------------

@router.get("/enriched-holdings", dependencies=[])
def portfolio_enriched_holdings(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Holdings enriched with analyst views, forensic signals, and thesis."""
    from ..engines.portfolio_rebalance import enrich_holdings
    return {"ok": True, "holdings": enrich_holdings(user_id, region, account_id)}


@router.get("/rebalance-plan", dependencies=[])
def portfolio_rebalance_plan(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Prioritized trade plan: for each holding, compute delta vs analyst target weight."""
    from ..engines.portfolio_rebalance import compute_rebalance_plan
    return compute_rebalance_plan(user_id, region, account_id)


@router.get("/review", dependencies=[])
def get_portfolio_review(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Structured portfolio review with attention items and action recommendations."""
    from ..engines.portfolio_review import generate_portfolio_review
    result = generate_portfolio_review(user_id=user_id, account_id=account_id, region=region)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Portfolio review failed"))
    return result


@router.get("/agent-review", dependencies=[])
def get_portfolio_agent_review(
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """The holistic Portfolio Review Agent verdict (KEEP/REBALANCE/PIVOT +
    the_one_thing + cross-holding conflicts + portfolio bear case), read from the
    persisted `portfolio_reviews` row. Distinct from /review (the rule-based live
    compute). Pro-gated; returns {ok:False, reason:'no_review_yet'} when the agent
    hasn't run for this user (the nightly job / on-demand trigger populates it)."""
    from ..engines.portfolio_review_agent import fetch_latest_portfolio_review
    review = fetch_latest_portfolio_review(user_id, region=region)
    if review is None:
        return {"ok": False, "reason": "no_review_yet"}
    return {"ok": True, "review": review}


@router.post("/agent-review/run", dependencies=[])
async def run_portfolio_agent_review_stream(
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """On-demand trigger for the Portfolio Review Agent (B1 has no other live
    trigger when the nightly cron is held). Runs the agentic loop in a worker
    thread and streams its stages live, then the verdict. SSE events:
    {type:run_id} · {type:stage,...} · {type:verdict|error} · {type:done}."""
    import asyncio as _asyncio
    import json as _json
    import uuid as _uuid
    from starlette.responses import StreamingResponse
    from ..engines.portfolio_review_agent import run_portfolio_review, PORTFOLIO_REVIEW_AGENT_ENABLED
    from ..engines.agent_progress import get_progress

    run_id = f"prv-{_uuid.uuid4().hex[:12]}"

    def _sse(obj: dict) -> str:
        return f"data: {_json.dumps(obj)}\n\n"

    async def _gen():
        if not PORTFOLIO_REVIEW_AGENT_ENABLED:
            yield _sse({"type": "error", "reason": "feature_disabled"})
            yield _sse({"type": "done"})
            return
        yield _sse({"type": "run_id", "id": run_id})
        loop = _asyncio.get_event_loop()
        fut = loop.run_in_executor(
            None, lambda: run_portfolio_review(user_id, region=region, run_id=run_id)
        )
        last_idx = -1
        for _ in range(240):  # bound the stage-polling phase
            if fut.done():
                break
            await _asyncio.sleep(1.0)
            try:
                prog = get_progress(run_id)
            except Exception:
                prog = None
            if not prog:
                continue
            idx = prog.get("current_stage_index")
            if idx is not None and idx != last_idx:
                last_idx = idx
                label = None
                for s in (prog.get("stages") or []):
                    if s.get("index") == idx:
                        label = s.get("label")
                        break
                yield _sse({"type": "stage", "index": idx, "label": label,
                            "name": prog.get("current_stage_name"), "total": prog.get("total_stages")})
        try:
            # Enforce a real ceiling: if the worker is still running after the
            # poll phase, end the SSE with a timeout (the thread can't be
            # cancelled, but its result persists on its own — the user can refetch).
            res = await _asyncio.wait_for(fut, timeout=20)
        except _asyncio.TimeoutError:
            yield _sse({"type": "error", "reason": "timeout"})
            yield _sse({"type": "done"})
            return
        except Exception as e:
            yield _sse({"type": "error", "reason": str(e)})
            yield _sse({"type": "done"})
            return
        if res.get("ok") and res.get("verdict"):
            yield _sse({"type": "verdict", "verdict": res.get("verdict")})
        else:
            yield _sse({"type": "error", "reason": res.get("error") or res.get("reason") or "unavailable"})
        yield _sse({"type": "done"})

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/health", dependencies=[])
def portfolio_health(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Lightweight portfolio alignment summary."""
    from ..engines.portfolio_rebalance import compute_portfolio_alignment
    return compute_portfolio_alignment(user_id, region, account_id)


@router.get("/new-money", dependencies=[])
def get_new_money_allocation(
    amount: float = Query(..., gt=0, description="Amount of new money to allocate"),
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Recommend where new contributions should go to improve portfolio."""
    from ..engines.portfolio_new_money import compute_new_money_allocation
    result = compute_new_money_allocation(
        user_id=user_id, amount=amount, account_id=account_id, region=region,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "New money allocation failed"))
    return result


# ---------------------------------------------------------------------------
# Investment Goals
# ---------------------------------------------------------------------------


class GoalCreateReq(BaseModel):
    name: str
    goal_type: str = "custom"
    target_amount: float
    timeline_years: float
    monthly_contribution: float = 0
    current_value: float = 0
    priority: int = 1
    risk_tolerance: str = "moderate"


class GoalUpdateReq(BaseModel):
    name: str | None = None
    goal_type: str | None = None
    target_amount: float | None = None
    timeline_years: float | None = None
    monthly_contribution: float | None = None
    current_value: float | None = None
    priority: int | None = None
    risk_tolerance: str | None = None


@router.post("/goals", dependencies=[])
async def create_goal(
    body: GoalCreateReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Create a new investment goal."""
    from ..engines.investment_goals import upsert_goal
    result = upsert_goal(user_id, body.model_dump())
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to create goal"))
    return result


@router.get("/goals", dependencies=[])
async def list_goals(
    user_id: str = Depends(get_authenticated_user_id),
):
    """List all investment goals with progress."""
    from ..engines.investment_goals import compute_goal_progress
    progress = compute_goal_progress(user_id)
    return {"ok": True, "goals": progress, "count": len(progress)}


@router.patch("/goals/{goal_id}", dependencies=[])
async def update_goal(
    goal_id: int,
    body: GoalUpdateReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Update an existing investment goal."""
    from ..engines.investment_goals import upsert_goal
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    result = upsert_goal(user_id, updates, goal_id=goal_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to update goal"))
    return result


@router.get("/strategy")
def get_strategy(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Professional portfolio strategy: diagnose → size → source → construct → monitor."""
    from ..engines.portfolio_strategy import generate_portfolio_strategy
    result = generate_portfolio_strategy(user_id, region=region)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Strategy generation failed"))
    return result


@router.get("/coverage")
def get_coverage(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return the user's coverage universe: holdings + opportunity slots."""
    from ..engines.coverage_slots import compute_user_coverage
    return compute_user_coverage(user_id, region=region)


@router.delete("/goals/{goal_id}", dependencies=[])
async def remove_goal(
    goal_id: int,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Soft-delete an investment goal."""
    from ..engines.investment_goals import delete_goal
    result = delete_goal(user_id, goal_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to delete goal"))
    return result


# ── Action Items ──────────────────────────────────────────────────────────────


@router.post("/actions/sync")
async def sync_action_items(
    user_id: str = Depends(get_authenticated_user_id),
):
    """Generate action items from the latest portfolio review."""
    from ..engines.portfolio_review import generate_portfolio_review
    from ..engines.action_loop import create_action_items_from_review

    review = generate_portfolio_review(user_id=user_id)
    if not review.get("ok"):
        raise HTTPException(status_code=500, detail="Portfolio review failed")
    result = create_action_items_from_review(user_id, review)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to create action items"))
    return result


@router.get("/actions")
async def get_action_items(
    status: str | None = None,
    limit: int = 20,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """List action items, optionally filtered by status."""
    from ..engines.action_loop import list_actions
    result = list_actions(user_id, status=status, limit=limit)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to list actions"))
    return result


@router.post("/actions/{action_id}/complete")
async def complete_action_item(
    action_id: str,
    body: dict | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Mark an action item as completed, optionally recording a lot."""
    from ..engines.action_loop import complete_action
    lot_data = None
    if body:
        lot_data = {
            "symbol": body.get("symbol"),
            "action": body.get("action", "sell"),
            "qty": body.get("qty"),
            "price": body.get("price"),
            "trade_date": body.get("trade_date"),
            "account_id": body.get("account_id", "default"),
        }
    result = complete_action(user_id, action_id, lot_data=lot_data)
    if not result.get("ok"):
        raise HTTPException(
            status_code=404 if result.get("error") == "action_not_found" else 400,
            detail=result.get("error", "Failed to complete action"),
        )
    return result


@router.post("/actions/{action_id}/skip")
async def skip_action_item(
    action_id: str,
    body: dict | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Mark an action item as skipped."""
    from ..engines.action_loop import skip_action
    reason = body.get("reason") if body else None
    result = skip_action(user_id, action_id, reason=reason)
    if not result.get("ok"):
        raise HTTPException(
            status_code=404 if result.get("error") == "action_not_found" else 400,
            detail=result.get("error", "Failed to skip action"),
        )
    return result


# ---------------------------------------------------------------------------
# Allocation Targets
# ---------------------------------------------------------------------------

@router.get("/allocation-targets")
async def get_allocation_targets_route(
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.allocation_targets import get_allocation_targets
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    return {"ok": True, "targets": get_allocation_targets(uid)}


@router.post("/allocation-targets")
async def set_allocation_target_route(
    body: dict,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.allocation_targets import set_allocation_target
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    return set_allocation_target(
        uid,
        body.get("target_type", ""),
        body.get("target_key", ""),
        body.get("target_pct", 0),
    )


@router.post("/allocation-targets/bulk")
async def set_allocation_targets_bulk_route(
    body: dict,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.allocation_targets import set_allocation_targets_bulk
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    return set_allocation_targets_bulk(uid, body.get("targets", []))


@router.delete("/allocation-targets/{target_type}/{target_key}")
async def delete_allocation_target_route(
    target_type: str,
    target_key: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.allocation_targets import delete_allocation_target
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    return delete_allocation_target(uid, target_type, target_key)


@router.get("/allocation-drift")
async def get_allocation_drift_route(
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.allocation_targets import compute_drift
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    return compute_drift(uid, account_id)


@router.get("/risk-analytics")
async def get_portfolio_risk_analytics(
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.risk_analytics import compute_portfolio_risk
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    return compute_portfolio_risk(uid, account_id)


@router.get("/action-plan")
async def get_portfolio_action_plan(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.action_plan import generate_action_plan
    return generate_action_plan(user_id, account_id=account_id, region=region)


@router.get("/ideas")
async def get_portfolio_ideas(
    limit: int = 5,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.portfolio_ideas import generate_portfolio_ideas
    return generate_portfolio_ideas(user_id, region=region, limit=limit)


@router.get("/risk-budget")
async def get_risk_budget(
    account_id: str | None = None,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Return per-symbol risk budget allocation for the user's portfolio."""
    from ..engines.risk_budget import allocate_risk_budget
    from ..db import get_engine
    from sqlalchemy import text
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    aid = account_id or "default"
    try:
        eng = get_engine()
        with eng.connect() as conn:
            result = allocate_risk_budget(aid, conn)
        return {"ok": True, "account_id": aid, **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Analysis Workbench Endpoints ─────────────────────────────────────────────

@router.get("/stress-test")
async def get_portfolio_stress_test(
    scenario: str = "market_crash",
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Run stress test scenarios on the user's portfolio."""
    try:
        from ..engines.copilot_tools import _stress_test
        result = _stress_test(params={"scenario": scenario}, user_id=user_id)
        return result
    except Exception as e:
        log.warning("stress-test failed: %s", e)
        log.exception("portfolio endpoint error: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


@router.get("/stress-test/all")
async def get_portfolio_stress_test_all(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Run all stress test scenarios and return combined results."""
    try:
        from ..engines.copilot_tools import _stress_test
        scenarios = ["market_crash", "rate_spike", "tech_crash", "recession"]
        results = {}
        for s in scenarios:
            results[s] = _stress_test(params={"scenario": s}, user_id=user_id)
        return {"ok": True, "scenarios": results}
    except Exception as e:
        log.warning("stress-test-all failed: %s", e)
        log.exception("portfolio endpoint error: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


@router.get("/monte-carlo")
async def get_portfolio_monte_carlo(
    horizon_days: int = 126,
    simulations: int = 1000,
    region: str = "us",
    drift_mode: str = "blended",
    swap_pct: float | None = None,
    target_symbol: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Run Monte Carlo simulation on the user's portfolio.

    Phase 7.55 self-serve: `drift_mode` accepts:
    - "blended"    — research-weighted drift (production default,
                     70/30 research/historical via MC_RESEARCH_WEIGHT)
    - "historical" — pure historical mean drift (use_research=False)

    Phase 7.55-E4: when both `swap_pct` (0..1) AND `target_symbol` are
    supplied, applies a counterfactual rebalance — each existing
    position is scaled to (1 - swap_pct), the freed weight goes to
    `target_symbol`. Same shape as the historical-replay overlay.
    """
    try:
        from ..engines.monte_carlo import run_monte_carlo
        use_research = drift_mode != "historical"
        overlay = None
        if swap_pct is not None and target_symbol:
            overlay = {"swap_pct": float(swap_pct), "target_symbol": target_symbol}
        result = run_monte_carlo(
            user_id=user_id,
            horizon_days=horizon_days,
            num_simulations=min(simulations, 5000),
            use_research=use_research,
            overlay=overlay,
        )
        return result
    except Exception as e:
        log.warning("monte-carlo failed: %s", e)
        log.exception("portfolio endpoint error: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


# Phase 7.55-B1: self-serve historical replay routes.
@router.get("/historical-replay/scenarios")
async def list_historical_replay_scenarios(
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return the catalog of named historical events available to replay."""
    try:
        from ..engines.historical_replay import list_scenarios
        return {"ok": True, "scenarios": list_scenarios()}
    except Exception as e:
        log.exception("historical-replay/scenarios failed: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


@router.get("/historical-replay")
async def get_portfolio_historical_replay(
    scenario: str = "2020_covid",
    start: str | None = None,
    end: str | None = None,
    label: str | None = None,
    swap_pct: float | None = None,
    target_symbol: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Replay a named historical event (or a custom date range) against
    the user's current portfolio.

    When `start` AND `end` are both supplied, the named `scenario` is
    ignored and the engine runs a custom-window replay using the SPY
    series for the supplied dates. `label` is optional display text.

    Phase 7.55-B2: when `swap_pct` (0..1) AND `target_symbol` are both
    supplied, the engine applies a counterfactual rebalance: each
    existing position is scaled to (1 - swap_pct), the freed weight
    moves into a new synthetic position in `target_symbol`. Useful
    for "what if I had shifted 30% to bonds" questions.
    """
    try:
        from ..engines.historical_replay import replay_scenario
        from ..db import get_engine
        eng = get_engine()
        custom_window = (
            {"start": start, "end": end, "label": label}
            if start and end else None
        )
        overlay = None
        if swap_pct is not None and target_symbol:
            overlay = {"swap_pct": float(swap_pct), "target_symbol": target_symbol}
        with eng.connect() as conn:
            return replay_scenario(
                conn,
                user_id,
                scenario,
                custom_window=custom_window,
                overlay=overlay,
            )
    except Exception as e:
        log.warning("historical-replay failed: %s", e)
        log.exception("portfolio endpoint error: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


@router.get("/risk-overview")
async def get_portfolio_risk_overview(
    horizon_days: int = 126,
    historical_scenario: str = "2020_covid",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Phase 7.55-E2: orchestrated risk overview combining stress test +
    Monte Carlo + historical replay into a single synthesized payload.

    Each lens runs in parallel (best-effort — partial results returned
    if any single engine fails). Output:
        {
          "ok": true,
          "stress":   { worst_scenario_label, worst_loss_pct, ... },
          "mc":       { prob_loss, p5_return_pct, max_drawdown_p5, ... },
          "replay":   { scenario, period, portfolio_return_pct, max_drawdown_pct, time_to_recover_days },
          "summary":  { headline, narrative_three_lines },
        }
    """
    import asyncio

    async def _run_stress() -> dict | None:
        try:
            from ..engines.copilot_tools import run_tool
            return run_tool("stress_test", {"scenario": "all"}, user_id=user_id)
        except Exception as e:
            log.debug("risk-overview: stress lens failed: %s", e)
            return None

    async def _run_mc() -> dict | None:
        try:
            from ..engines.monte_carlo import run_monte_carlo
            return run_monte_carlo(
                user_id=user_id,
                horizon_days=horizon_days,
                num_simulations=1000,
            )
        except Exception as e:
            log.debug("risk-overview: mc lens failed: %s", e)
            return None

    async def _run_replay() -> dict | None:
        try:
            from ..engines.historical_replay import replay_scenario
            from ..db import get_engine
            with get_engine().connect() as conn:
                return replay_scenario(conn, user_id, historical_scenario)
        except Exception as e:
            log.debug("risk-overview: replay lens failed: %s", e)
            return None

    try:
        stress, mc, replay = await asyncio.gather(
            _run_stress(), _run_mc(), _run_replay(), return_exceptions=False,
        )
    except Exception as e:
        log.exception("risk-overview gather failed: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}

    # Synthesize the three lenses into a single overview payload.
    out: dict = {"ok": True}

    # Stress lens — worst single scenario across the "all" run.
    stress_lens: dict = {}
    if isinstance(stress, dict) and stress.get("scenarios"):
        worst_pct = 0.0
        worst_key = None
        worst_label = None
        for k, sc in stress["scenarios"].items():
            if not isinstance(sc, dict):
                continue
            pct = sc.get("estimated_total_loss_pct") or 0.0
            if pct < worst_pct:
                worst_pct = pct
                worst_key = k
                worst_label = sc.get("scenario") or k
        stress_lens = {
            "worst_scenario_id": worst_key,
            "worst_scenario_label": worst_label,
            "worst_loss_pct": round(worst_pct, 1),
            "all_scenarios": stress.get("scenarios"),
        }
    out["stress"] = stress_lens or None

    # Monte Carlo lens — headline tail-risk numbers.
    mc_lens: dict = {}
    if isinstance(mc, dict) and mc.get("ok"):
        mc_lens = {
            "horizon_days": mc.get("horizon_days"),
            "prob_loss": mc.get("prob_loss"),
            "p5_return_pct": mc.get("p5_return_pct"),
            "p95_return_pct": mc.get("p95_return_pct"),
            "median_return_pct": mc.get("median_return_pct"),
            "max_drawdown_p5": mc.get("max_drawdown_p5"),
            "models": mc.get("models"),
        }
    out["mc"] = mc_lens or None

    # Replay lens — what your CURRENT portfolio would have done in the
    # picked historical scenario.
    replay_lens: dict = {}
    if isinstance(replay, dict) and not replay.get("error"):
        replay_lens = {
            "scenario": replay.get("scenario"),
            "scenario_id": replay.get("scenario_id"),
            "period": replay.get("period"),
            "portfolio_return_pct": replay.get("portfolio_return_pct"),
            "benchmark_return_pct": replay.get("benchmark_return_pct"),
            "max_drawdown_pct": replay.get("max_drawdown_pct"),
            "time_to_recover_days": replay.get("time_to_recover_days"),
            "recovery_status": replay.get("recovery_status"),
            "coverage": replay.get("coverage"),
        }
    out["replay"] = replay_lens or None

    # Summary narrative — three plain-English sentences keyed off the
    # three lenses. Hardcoded synthesis is intentional: deterministic,
    # cheap, doesn't add an LLM call to the hot path.
    parts: list[str] = []
    if stress_lens.get("worst_loss_pct") is not None:
        parts.append(
            f"Worst stress scenario ({stress_lens.get('worst_scenario_label', 'market_crash')}) "
            f"would cost ~{abs(stress_lens['worst_loss_pct']):.0f}% of portfolio value."
        )
    if mc_lens.get("prob_loss") is not None:
        months = max(1, round((mc_lens.get("horizon_days") or 126) / 21))
        parts.append(
            f"Over {months} months, ~{int(round((mc_lens['prob_loss'] or 0) * 100))} of 100 simulated "
            f"paths end with a loss; the worst 5% drop ~{abs(mc_lens.get('p5_return_pct') or 0):.0f}%."
        )
    if replay_lens.get("portfolio_return_pct") is not None:
        ttr = replay_lens.get("time_to_recover_days")
        ttr_str = (
            f", recovered in ~{round(ttr / 21)} months"
            if ttr else (", did not recover within window" if replay_lens.get("recovery_status") == "still_underwater" else "")
        )
        parts.append(
            f"In {replay_lens.get('scenario', 'COVID')}, your current holdings would have "
            f"{'gained' if (replay_lens['portfolio_return_pct'] or 0) > 0 else 'lost'} "
            f"~{abs(replay_lens['portfolio_return_pct'] or 0):.0f}%"
            f"{ttr_str}."
        )

    headline = "Risk overview"
    if stress_lens.get("worst_loss_pct") and abs(stress_lens["worst_loss_pct"]) >= 30:
        headline = "Material downside risk in stress scenarios"
    elif mc_lens.get("prob_loss") and (mc_lens["prob_loss"] or 0) > 0.4:
        headline = "Elevated probability of near-term losses"
    elif stress_lens.get("worst_loss_pct") and abs(stress_lens["worst_loss_pct"]) < 15:
        headline = "Resilient across mainstream stress scenarios"

    out["summary"] = {
        "headline": headline,
        "narrative": " ".join(parts) if parts else "Risk overview unavailable.",
        "narrative_lines": parts,
    }

    return out


@router.get("/earnings-outlook")
async def get_portfolio_earnings_outlook(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Get earnings predictions for user's holdings."""
    try:
        from ..engines.earnings_predictor import predict_earnings_batch
        from ..db import get_engine
        from sqlalchemy import text
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM portfolio_positions "
                "WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL"
            ), {"uid": user_id}).fetchall()
            symbols = [r[0] for r in rows]
        result = predict_earnings_batch(symbols[:100])  # raised from 30 for large portfolios
        return {"ok": True, "predictions": result}
    except Exception as e:
        log.warning("earnings-outlook failed: %s", e)
        log.exception("portfolio endpoint error: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


@router.post("/nl-screen")
async def post_nl_screen(
    body: dict,
    region: str = "us",
):
    """Natural language stock screener.

    Open to all (no auth) — reads only the global screen_results table and
    carries no user-scoped data. `region` is accepted for forward-compat but
    the engine currently screens the US universe.
    """
    query = (body or {}).get("query", "")
    if not query:
        return {"ok": False, "error": "Missing query"}
    try:
        from ..engines.nl_screener import run_nl_screen
        # NOTE: run_nl_screen(query, max_results) — it does NOT take region/
        # limit kwargs. The old call passed region=/limit= and TypeError'd on
        # every request (swallowed by the except below → silent dead route).
        return run_nl_screen(query=query, max_results=20)
    except Exception as e:
        log.warning("nl-screen failed: %s", e)
        log.exception("portfolio endpoint error: %s", e)
        return {"ok": False, "error": "Internal error. Please try again."}


# ---------------------------------------------------------------------------
# ETF Strategy Details
# ---------------------------------------------------------------------------

@router.get("/etf-strategy", dependencies=[])
def get_etf_strategy(
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return ETF strategy details + warnings for portfolio holdings."""
    try:
        from ..engines.copilot_tools import _get_etf_strategy_details
        details = _get_etf_strategy_details(user_id)
        return {"ok": True, "etf_details": details}
    except Exception as e:
        log.warning("etf-strategy failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Rebalancing Suggestions
# ---------------------------------------------------------------------------

@router.get("/rebalancing", dependencies=[])
def get_rebalancing(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Compute rebalancing suggestions (international gap, contribution math)."""
    try:
        from ..engines.portfolio_xray import compute_portfolio_xray
        from ..engines.copilot_tools import _compute_rebalancing_suggestions
        xray_result = compute_portfolio_xray(user_id, account_id=account_id, region=region)
        xray = xray_result.get("xray", {}) if xray_result.get("ok") else {}
        suggestions = _compute_rebalancing_suggestions(user_id, xray)
        return {"ok": True, "rebalancing": suggestions}
    except Exception as e:
        log.warning("rebalancing failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Tax Intelligence routes (Pro-gated)
# ---------------------------------------------------------------------------

@router.get("/tax/config")
async def get_tax_config_route(
    user_id: str = Depends(require_plan("pro")),
):
    """Return user's tax configuration."""
    from ..engines.tax_engine import get_tax_config
    return get_tax_config(user_id)


@router.put("/tax/config")
async def update_tax_config_route(
    body: dict,
    user_id: str = Depends(require_plan("pro")),
):
    """Save user's tax configuration."""
    from ..engines.tax_engine import save_tax_config
    result = save_tax_config(user_id, body)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "save failed"))
    from ..engines.tax_engine import get_tax_config
    return get_tax_config(user_id)


@router.put("/tax/profile")
async def update_tax_profile(
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Save citizenship + tax_residence + state — available to ALL tiers (free)."""
    body = await request.json()
    citizenship = body.get("citizenship", "US")
    tax_residence = body.get("tax_residence", "US")
    state = body.get("state")  # US state code, optional

    from ..engines.tax_engine import get_tax_config, save_tax_config
    # Merge with existing config so we don't wipe rate settings
    existing = get_tax_config(user_id)
    existing["citizenship"] = citizenship
    existing["tax_residence"] = tax_residence
    if state is not None:
        existing["state"] = state
    result = save_tax_config(user_id, existing)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "save failed"))
    return {"ok": True, "citizenship": citizenship, "tax_residence": tax_residence, "state": state}


@router.get("/tax/profile")
async def get_tax_profile(
    user_id: str = Depends(get_authenticated_user_id),
):
    """Get citizenship + tax_residence + state — available to ALL tiers (free)."""
    from ..engines.tax_engine import get_tax_config
    cfg = get_tax_config(user_id)
    return {
        "ok": True,
        "citizenship": cfg.get("citizenship", "US"),
        "tax_residence": cfg.get("tax_residence", "US"),
        "state": cfg.get("state"),
    }


@router.get("/tax/derived-rates")
async def get_derived_tax_rates(
    tax_residence: str = "US",
    state: str = "",
    filing_status: str = "single",
    income_bracket: str = "medium",
    _user_id: str = Depends(get_authenticated_user_id),
):
    """Auto-derive tax rates from user profile. Free for all tiers (read-only preview)."""
    from ..data.tax_rates import derive_rates
    return derive_rates(
        tax_residence=tax_residence,
        state=state,
        filing_status=filing_status,
        income_bracket=income_bracket,
    )


@router.get("/tax/unrealized")
async def get_unrealized_gains(
    account_id: str | None = None,
    method: str = "fifo",
    user_id: str = Depends(require_plan("pro")),
):
    """Unrealized gains/losses with per-lot detail and short/long term split."""
    from ..engines.tax_engine import compute_unrealized_gains
    result = compute_unrealized_gains(user_id, account_id=account_id, method=method)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


@router.get("/tax/realized")
async def get_realized_gains(
    year: int | None = None,
    account_id: str | None = None,
    user_id: str = Depends(require_plan("pro")),
):
    """Realized gains/losses for a tax year (default: current year)."""
    from ..engines.tax_engine import compute_realized_gains
    result = compute_realized_gains(user_id, year=year, account_id=account_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


@router.get("/tax/liability")
async def get_tax_liability(
    user_id: str = Depends(require_plan("pro")),
):
    """Estimated tax liability for current year based on realized gains and user's rates."""
    from ..engines.tax_engine import estimate_tax_liability
    result = estimate_tax_liability(user_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


@router.get("/tax/harvest-candidates")
async def get_harvest_candidates(
    account_id: str | None = None,
    user_id: str = Depends(require_plan("pro")),
):
    """Tax-loss harvesting candidates ranked by loss magnitude."""
    from ..engines.tax_engine import find_harvest_candidates
    result = find_harvest_candidates(user_id, account_id=account_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


@router.get("/tax/wash-sales")
async def get_wash_sales(
    account_id: str | None = None,
    user_id: str = Depends(require_plan("pro")),
):
    """Detect and return wash sale violations."""
    from ..engines.tax_engine import detect_wash_sales
    result = detect_wash_sales(user_id, account_id=account_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


@router.get("/tax/uk-cgt")
async def get_uk_cgt(
    account_id: str | None = None,
    tax_year: int | None = None,
    user_id: str = Depends(require_plan("pro")),
):
    """Compute UK Capital Gains Tax with Section 104 pooling."""
    from ..engines.tax_engine import compute_uk_cgt
    result = compute_uk_cgt(user_id, account_id=account_id, tax_year=tax_year)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


@router.get("/tax/section-104-pools")
async def get_section_104_pools(
    account_id: str | None = None,
    user_id: str = Depends(require_plan("pro")),
):
    """Get UK Section 104 pooled cost basis for all holdings."""
    from ..engines.tax_engine import compute_section_104_pools
    result = compute_section_104_pools(user_id, account_id=account_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


# ---------------------------------------------------------------------------
# Income Projections (Pro-gated)
# ---------------------------------------------------------------------------

@router.get("/income")
async def get_income_projections(
    account_id: str | None = None,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Projected annual income from dividends and bond ETF yields."""
    from ..engines.income_projections import compute_income_projections
    result = compute_income_projections(user_id, account_id=account_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "failed"))
    return result


# ---------------------------------------------------------------------------
# Account Type (all tiers)
# ---------------------------------------------------------------------------

@router.put("/account-type", dependencies=[])
async def set_account_type(
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Set the account type (taxable, 401k, roth_ira, etc.) on an account.
    All tiers can set type on their MAIN account. Advisor tier can set on any account."""
    uid = user_id
    if not uid:
        raise HTTPException(status_code=401, detail="Authentication required")
    body = await request.json()
    acct = body.get("account_id", settings.DEFAULT_ACCOUNT_ID) or settings.DEFAULT_ACCOUNT_ID
    atype = body.get("account_type", "").strip().lower()

    from ..engines.account_type_utils import VALID_ACCOUNT_TYPES, upsert_account_type
    if atype not in VALID_ACCOUNT_TYPES:
        raise HTTPException(status_code=422, detail=f"Invalid account_type '{atype}'. Valid: {sorted(VALID_ACCOUNT_TYPES)}")

    # Non-Advisor users can only set type on their MAIN account
    if acct != settings.DEFAULT_ACCOUNT_ID:
        from ..engines.billing import is_plan_at_least
        if not is_plan_at_least(uid, "advisor"):
            raise HTTPException(status_code=403, detail="Only Advisor tier can set account type on non-MAIN accounts")

    engine = get_engine()
    with engine.connect() as conn:
        upsert_account_type(uid, acct, atype, conn)
        conn.commit()

    return {"ok": True, "account_id": acct, "account_type": atype}


# ── /portfolio/macro-exposure ──────────────────────────────────────


@router.get("/macro-exposure", dependencies=[])
def portfolio_macro_exposure(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Per-user portfolio macro exposure.

    Multiplies sector weights × SECTOR_ELASTICITY → weighted elasticity.
    Compares against S&P 500's weighted elasticity (static reference
    snapshot, refreshed quarterly).

    Returns {has_holdings: false} when the user has no positions —
    the front-end renders a CTA instead of an empty card.
    """
    from ..engines.portfolio_rebalance import enrich_holdings
    from ..engines.macro_regime import (
        SECTOR_ELASTICITY,
        get_latest_regime,
        get_implication,
    )
    from ..data.sp500_sector_weights import benchmark_weighted_elasticity

    try:
        holdings = enrich_holdings(user_id, region=region) or []
    except Exception as e:
        log.warning("macro_exposure enrich_holdings(%s) failed: %s", user_id, e)
        holdings = []

    if not holdings:
        return {
            "has_holdings": False,
            "weighted_elasticity": None,
            "benchmark_elasticity": benchmark_weighted_elasticity(),
            "delta_pct": None,
            "sector_breakdown": [],
            "top_sensitive_holdings": [],
            "regime_implication": None,
        }

    # Aggregate sector weights from holdings.
    total_value = sum(float(h.get("mkt_value") or 0) for h in holdings)
    if total_value <= 0:
        return {
            "has_holdings": False,
            "weighted_elasticity": None,
            "benchmark_elasticity": benchmark_weighted_elasticity(),
            "delta_pct": None,
            "sector_breakdown": [],
            "top_sensitive_holdings": [],
            "regime_implication": None,
        }

    sector_groups: dict[str, dict] = {}
    holding_records: list[dict] = []
    for h in holdings:
        sector = h.get("sector") or "Unknown"
        mkt_value = float(h.get("mkt_value") or 0)
        if mkt_value <= 0:
            continue
        weight_pct = (mkt_value / total_value) * 100
        elasticity = SECTOR_ELASTICITY.get(sector, 0.7)
        g = sector_groups.setdefault(
            sector,
            {"sector": sector, "weight_pct": 0.0, "elasticity": elasticity, "holdings": []},
        )
        g["weight_pct"] += weight_pct
        g["holdings"].append({"symbol": h.get("symbol"), "weight_pct": round(weight_pct, 2)})
        holding_records.append({
            "symbol": h.get("symbol"),
            "weight_pct": weight_pct,
            "elasticity": elasticity,
            "sector": sector,
        })

    # Weighted elasticity = sum(weight × elasticity) / sum(weights).
    user_weighted = 0.0
    total_weight = 0.0
    for g in sector_groups.values():
        user_weighted += g["weight_pct"] * g["elasticity"]
        total_weight += g["weight_pct"]
    weighted_elasticity = user_weighted / total_weight if total_weight > 0 else 0.7

    bench = benchmark_weighted_elasticity()
    delta_pct = ((weighted_elasticity - bench) / bench * 100) if bench > 0 else 0.0

    # Sort sector breakdown by weight desc.
    sector_breakdown = sorted(
        sector_groups.values(), key=lambda x: -x["weight_pct"]
    )
    for g in sector_breakdown:
        g["weight_pct"] = round(g["weight_pct"], 2)
        # Sort holdings inside each sector by weight desc.
        g["holdings"].sort(key=lambda h: -h["weight_pct"])

    # Top sensitive holdings = top 5 by weight × elasticity.
    holding_records.sort(key=lambda h: -(h["weight_pct"] * h["elasticity"]))
    top_sensitive = [
        {**h, "weight_pct": round(h["weight_pct"], 2)} for h in holding_records[:5]
    ]

    # Regime implication — short prose explaining what this means.
    regime_row = get_latest_regime()
    regime_label = (regime_row or {}).get("regime") or "expansion"
    regime_implication = _build_regime_implication(
        weighted_elasticity, bench, delta_pct, regime_label
    )

    return {
        "has_holdings": True,
        "weighted_elasticity": round(weighted_elasticity, 3),
        "benchmark_elasticity": round(bench, 3),
        "delta_pct": round(delta_pct, 1),
        "regime": regime_label,
        "regime_implication": regime_implication,
        "sector_breakdown": sector_breakdown,
        "top_sensitive_holdings": top_sensitive,
    }


def _build_regime_implication(
    user_e: float, bench_e: float, delta_pct: float, regime: str,
) -> str:
    """One-line interpretation of the user's macro exposure in the
    current regime."""
    direction = "more" if delta_pct > 5 else "less" if delta_pct < -5 else "similarly"
    magnitude = ""
    if abs(delta_pct) > 5:
        magnitude = f" (~{abs(delta_pct):.0f}% {direction})"
    regime_phrases = {
        "expansion":
            f"Your book is {direction} macro-sensitive than the S&P{magnitude}. "
            f"In expansions, cyclical tilt typically helps but watch margin pressure.",
        "late_cycle":
            f"Your book is {direction} macro-sensitive than the S&P{magnitude}. "
            f"Late-cycle regimes historically derate cyclicals 2 quarters before earnings revisions.",
        "recession":
            f"Your book is {direction} macro-sensitive than the S&P{magnitude}. "
            f"Recessions hit cyclical earnings hardest; defensive tilts outperform.",
        "recovery":
            f"Your book is {direction} macro-sensitive than the S&P{magnitude}. "
            f"Recoveries reward cyclical operating leverage; defensives typically lag.",
    }
    return regime_phrases.get(regime, regime_phrases["expansion"])


# ── Saved Analyses CRUD ──────────────────────────────────────────────

@router.get("/saved-analyses")
async def list_saved_analyses(
    user_id: str = Depends(get_authenticated_user_id),
    limit: int = Query(default=50, le=200),
):
    """List user's saved analyses, most recent first."""
    from ..db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, symbol, title, source, created_at FROM saved_analyses "
            "WHERE user_id = :uid ORDER BY created_at DESC LIMIT :lim"
        ), {"uid": user_id, "lim": limit}).fetchall()
    return [dict(r._mapping) for r in rows]


@router.post("/saved-analyses")
async def save_analysis(
    request: Request,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Save an analysis to the Book."""
    import json as _json
    body = await request.json()
    symbol = body.get("symbol")
    title = body.get("title", f"Analysis — {symbol or 'Portfolio'}")
    data_json = body.get("data")
    source = body.get("source", "terminal")

    from ..db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO saved_analyses (user_id, symbol, title, data_json, source) "
            "VALUES (:uid, :sym, :title, :data, :src)"
        ), {
            "uid": user_id,
            "sym": symbol,
            "title": title,
            "data": _json.dumps(data_json) if data_json else None,
            "src": source,
        })
        conn.commit()
    return {"ok": True}


@router.delete("/saved-analyses/{analysis_id}")
async def delete_saved_analysis(
    analysis_id: int,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Remove a saved analysis."""
    from ..db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        conn.execute(text(
            "DELETE FROM saved_analyses WHERE id = :aid AND user_id = :uid"
        ), {"aid": analysis_id, "uid": user_id})
        conn.commit()
    return {"ok": True}
