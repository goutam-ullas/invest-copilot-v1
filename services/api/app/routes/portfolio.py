# app/routes/portfolio.py
from fastapi import APIRouter, UploadFile, File, Depends
from pydantic import BaseModel
from sqlalchemy import text

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id
from ..core.config import settings
from ..db import get_engine
from ..migrations import has_table
from ..integrations.csv_import import import_positions_csv
from ..engines.portfolio_metrics import compute_portfolio_metrics

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


class SyncReq(BaseModel):
    account_id: str | None = None


@router.get("/metrics", dependencies=[Depends(require_api_key)])
def portfolio_metrics(
    window: str = "year",
    account_id: str | None = None,
    region: str | None = None,
    _user_id: str = Depends(get_authenticated_user_id),
):
    # window is validated inside compute_portfolio_metrics (or keep it permissive for v1)
    return compute_portfolio_metrics(window=window, account_id=account_id, region=region)


@router.post("/import/csv", dependencies=[Depends(require_api_key)])
async def import_csv(
    file: UploadFile = File(...),
    account_id: str | None = None,
    _user_id: str = Depends(get_authenticated_user_id),
):
    content = await file.read()
    return import_positions_csv(content, filename=file.filename or "positions.csv", account_id=account_id)


@router.get("/positions", dependencies=[Depends(require_api_key)])
def portfolio_positions(
    account_id: str | None = None,
    region: str | None = None,
    _user_id: str = Depends(get_authenticated_user_id),
):
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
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
              AND COALESCE(pp.qty, 0) <> 0
            ORDER BY COALESCE(
              NULLIF(pp.mkt_value, 0.0),
              pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0),
              0.0
            ) DESC, pp.symbol ASC
            """
        )
        params = {"acct": acct, "region": reg}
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
              AND COALESCE(qty, 0) <> 0
            ORDER BY COALESCE(mkt_value, qty * COALESCE(mkt_price, 0.0)) DESC, symbol ASC
            """
        )
        params = {"acct": acct}
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).mappings().all()]
    return {"ok": True, "account_id": acct, "count": len(rows), "positions": rows}


@router.post("/sync/ibkr", dependencies=[Depends(require_api_key)])
def sync_ibkr(req: SyncReq, _user_id: str = Depends(get_authenticated_user_id)):
    # Lazy import to avoid ib_insync/event-loop import-time crashes on Python 3.14+
    from ..integrations.ibkr.sync import sync_ibkr_positions

    return sync_ibkr_positions(account_id=req.account_id)
