# app/routes/portfolio.py
from fastapi import APIRouter, UploadFile, File, Depends
from pydantic import BaseModel
from sqlalchemy import text

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id
from ..core.config import settings
from ..db import get_engine
from ..integrations.csv_import import import_positions_csv
from ..engines.portfolio_metrics import compute_portfolio_metrics

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


class SyncReq(BaseModel):
    account_id: str | None = None


@router.get("/metrics", dependencies=[Depends(require_api_key)])
def portfolio_metrics(
    window: str = "year",
    account_id: str | None = None,
    _user_id: str = Depends(get_authenticated_user_id),
):
    # window is validated inside compute_portfolio_metrics (or keep it permissive for v1)
    return compute_portfolio_metrics(window=window, account_id=account_id)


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
    _user_id: str = Depends(get_authenticated_user_id),
):
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    engine = get_engine()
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
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql, {"acct": acct}).mappings().all()]
    return {"ok": True, "account_id": acct, "count": len(rows), "positions": rows}


@router.post("/sync/ibkr", dependencies=[Depends(require_api_key)])
def sync_ibkr(req: SyncReq, _user_id: str = Depends(get_authenticated_user_id)):
    # Lazy import to avoid ib_insync/event-loop import-time crashes on Python 3.14+
    from ..integrations.ibkr.sync import sync_ibkr_positions

    return sync_ibkr_positions(account_id=req.account_id)
