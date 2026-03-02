# app/routes/portfolio.py
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id
from ..core.config import settings
from ..db import get_engine
from ..migrations import has_table
from ..integrations.csv_import import import_positions_csv
from ..engines.portfolio_metrics import compute_portfolio_metrics
from ..engines.portfolio_performance import compute_portfolio_performance, portfolio_chat_response
from ..data.market_data import fetch_price_snapshot

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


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


@router.get("/metrics", dependencies=[Depends(require_api_key)])
def portfolio_metrics(
    window: str = "year",
    account_id: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    return compute_portfolio_metrics(window=window, account_id=account_id, region=region, user_id=user_id)


@router.get("/performance", dependencies=[Depends(require_api_key)])
def portfolio_performance(
    window: str = "year",
    account_id: str | None = None,
    region: str | None = None,
    benchmarks: str = "SPY",
    user_id: str = Depends(get_authenticated_user_id),
):
    bench_list = [s.strip().upper() for s in benchmarks.split(",") if s.strip()][:5]
    return compute_portfolio_performance(
        account_id=account_id,
        user_id=user_id,
        window=window,
        region=region,
        benchmarks=bench_list or None,
    )


_MAX_CSV_BYTES = 5 * 1024 * 1024  # 5 MB


@router.post("/import/csv", dependencies=[Depends(require_api_key)])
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


@router.get("/positions", dependencies=[Depends(require_api_key)])
def portfolio_positions(
    account_id: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    uid = user_id or "default"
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
                COALESCE(
                    NULLIF(pp.mkt_value, 0.0),
                    pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0),
                    0.0
                ) AS mkt_value,
                pp.currency,
                pp.updated_at
            FROM portfolio_positions pp
            LEFT JOIN latest_price lp
              ON UPPER(lp.symbol) = UPPER(pp.symbol)
            WHERE pp.account_id = :acct
              AND (pp.user_id = :uid OR pp.user_id IS NULL)
              AND COALESCE(pp.qty, 0) <> 0
            ORDER BY COALESCE(
              NULLIF(pp.mkt_value, 0.0),
              pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0),
              0.0
            ) DESC, pp.symbol ASC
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
                mkt_value,
                currency,
                updated_at
            FROM portfolio_positions
            WHERE account_id = :acct
              AND (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
            ORDER BY COALESCE(mkt_value, qty * COALESCE(mkt_price, 0.0)) DESC, symbol ASC
            """
        )
        params = {"acct": acct, "uid": uid}
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).mappings().all()]
    return {"ok": True, "account_id": acct, "count": len(rows), "positions": rows}


# ---------------------------------------------------------------------------
# Portfolio accounts (distinct account_ids that have positions)
# ---------------------------------------------------------------------------

@router.get("/accounts", dependencies=[Depends(require_api_key)])
def portfolio_accounts(user_id: str = Depends(get_authenticated_user_id)):
    """Return all account_ids that have at least one position for this user."""
    uid = user_id or "default"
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

    # Always include MAIN
    if "MAIN" not in accounts:
        accounts.insert(0, "MAIN")

    return {"ok": True, "accounts": accounts}


# ---------------------------------------------------------------------------
# Portfolio lots (transaction history)
# ---------------------------------------------------------------------------

@router.get("/lots", dependencies=[Depends(require_api_key)])
def list_lots(
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    uid = user_id or "default"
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


@router.post("/lots", dependencies=[Depends(require_api_key)])
def add_lot(
    req: LotReq,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    uid = user_id or "default"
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

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, notes, source, created_at)
            VALUES (:lot_id, :user_id, :account_id, :symbol, :action, :qty, :price, CAST(:trade_date AS DATE), :notes, :source, :created_at)
        """), {
            "lot_id": lot_id,
            "user_id": uid,
            "account_id": acct,
            "symbol": req.symbol.strip().upper(),
            "action": action,
            "qty": req.qty,
            "price": req.price,
            "trade_date": req.trade_date,
            "notes": req.notes,
            "source": "manual",
            "created_at": now,
        })

        # Recompute position from all lots for this symbol
        sym = req.symbol.strip().upper()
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
            ON CONFLICT (account_id, symbol) DO UPDATE SET
                user_id    = EXCLUDED.user_id,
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

    return {"ok": True, "lot_id": lot_id, "symbol": sym, "net_qty": round(net_qty, 6)}


@router.delete("/lots/{lot_id}", dependencies=[Depends(require_api_key)])
def delete_lot(
    lot_id: str,
    account_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    uid = user_id or "default"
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
            ON CONFLICT (account_id, symbol) DO UPDATE SET
                user_id    = EXCLUDED.user_id,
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

    return {"ok": True, "lot_id": lot_id, "deleted": True}


# ---------------------------------------------------------------------------
# Portfolio analytics chat
# ---------------------------------------------------------------------------

@router.post("/chat", dependencies=[Depends(require_api_key)])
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

@router.get("/watchlist/symbols", dependencies=[Depends(require_api_key)])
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


@router.get("/watchlist", dependencies=[Depends(require_api_key)])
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


@router.post("/watchlist", dependencies=[Depends(require_api_key)])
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


@router.delete("/watchlist/{symbol}", dependencies=[Depends(require_api_key)])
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

@router.get("/factor-exposure", dependencies=[Depends(require_api_key)])
def get_factor_exposure(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.factor_exposure import run_factor_exposure, fetch_factor_exposure
    from ..migrations import has_table
    if not has_table("portfolio_factor_exposure"):
        raise HTTPException(status_code=503, detail="Factor exposure not available — run migrations first")
    acct_id = account_id or settings.DEFAULT_ACCOUNT_ID
    existing = fetch_factor_exposure(acct_id)
    if existing is None:
        result = run_factor_exposure(account_id=acct_id, user_id=user_id, region=region)
        return result
    return existing


# ---------------------------------------------------------------------------
# Legacy: IBKR sync
# ---------------------------------------------------------------------------

@router.post("/sync/ibkr", dependencies=[Depends(require_api_key)])
def sync_ibkr(req: SyncReq, _user_id: str = Depends(get_authenticated_user_id)):
    from ..integrations.ibkr.sync import sync_ibkr_positions
    return sync_ibkr_positions(account_id=req.account_id)


# ---------------------------------------------------------------------------
# Portfolio intelligence (Phase 6D)
# ---------------------------------------------------------------------------

@router.get("/debug-holdings", dependencies=[Depends(require_api_key)])
def debug_holdings(user_id: str = Depends(get_authenticated_user_id)):
    """Diagnostic endpoint: show what portfolio_positions rows exist for auth user."""
    uid = user_id or "default"
    engine = get_engine()
    try:
        with engine.connect() as conn:
            # Total rows in table
            total = conn.execute(text("SELECT COUNT(*) FROM portfolio_positions")).scalar()
            # Rows matching this exact user_id
            exact = conn.execute(
                text("SELECT COUNT(*) FROM portfolio_positions WHERE user_id = :uid"),
                {"uid": uid},
            ).scalar()
            # Rows with NULL or default
            null_default = conn.execute(
                text("SELECT COUNT(*) FROM portfolio_positions WHERE user_id IS NULL OR user_id = 'default'")
            ).scalar()
            # Distinct user_ids (first 10)
            uid_rows = conn.execute(
                text("SELECT DISTINCT user_id FROM portfolio_positions LIMIT 10")
            ).all()
            sample_uids = [str(r[0]) for r in uid_rows]
            # Rows matching broad filter
            broad = conn.execute(
                text("SELECT COUNT(*) FROM portfolio_positions WHERE user_id = :uid OR user_id IS NULL OR user_id = 'default'"),
                {"uid": uid},
            ).scalar()
            # Check qty filter impact
            with_qty = conn.execute(
                text("SELECT COUNT(*) FROM portfolio_positions WHERE (user_id = :uid OR user_id IS NULL OR user_id = 'default') AND COALESCE(qty, 0) > 0"),
                {"uid": uid},
            ).scalar()
            # Accounts for this user
            accts = conn.execute(
                text("SELECT DISTINCT account_id FROM portfolio_positions WHERE user_id = :uid OR user_id IS NULL OR user_id = 'default'"),
                {"uid": uid},
            ).all()
        return {
            "auth_user_id": uid,
            "table_total_rows": total,
            "rows_exact_user_id": exact,
            "rows_null_or_default_user_id": null_default,
            "rows_broad_filter": broad,
            "rows_broad_with_qty_gt_0": with_qty,
            "distinct_user_ids_in_table": sample_uids,
            "accounts_for_user": [r[0] for r in accts],
        }
    except Exception as e:
        return {"error": str(e), "auth_user_id": uid}


@router.get("/enriched-holdings", dependencies=[Depends(require_api_key)])
def portfolio_enriched_holdings(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Holdings enriched with analyst views, forensic signals, and thesis."""
    from ..engines.portfolio_rebalance import enrich_holdings
    return {"ok": True, "holdings": enrich_holdings(user_id, region, account_id)}


@router.get("/rebalance-plan", dependencies=[Depends(require_api_key)])
def portfolio_rebalance_plan(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Prioritized trade plan: for each holding, compute delta vs analyst target weight."""
    from ..engines.portfolio_rebalance import compute_rebalance_plan
    return compute_rebalance_plan(user_id, region, account_id)


@router.get("/health", dependencies=[Depends(require_api_key)])
def portfolio_health(
    account_id: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Lightweight portfolio alignment summary."""
    from ..engines.portfolio_rebalance import compute_portfolio_alignment
    return compute_portfolio_alignment(user_id, region, account_id)
