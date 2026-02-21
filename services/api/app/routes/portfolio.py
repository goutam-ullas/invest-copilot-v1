# app/routes/portfolio.py
from fastapi import APIRouter, UploadFile, File, Depends
from pydantic import BaseModel

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id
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
async def import_csv(file: UploadFile = File(...), _user_id: str = Depends(get_authenticated_user_id)):
    content = await file.read()
    return import_positions_csv(content, filename=file.filename or "positions.csv")


@router.post("/sync/ibkr", dependencies=[Depends(require_api_key)])
def sync_ibkr(req: SyncReq, _user_id: str = Depends(get_authenticated_user_id)):
    # Lazy import to avoid ib_insync/event-loop import-time crashes on Python 3.14+
    from ..integrations.ibkr.sync import sync_ibkr_positions

    return sync_ibkr_positions(account_id=req.account_id)
