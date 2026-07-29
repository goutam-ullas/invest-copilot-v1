"""
track_along.py — the PAID (Pro-gated) Track-Along replication surface (design §7.2 Gaps 2 & 5).

The public /track-record/* surface is enough to TRUST the record (methodology + sealed commitments +
forward-guarded performance). This router is what you need to REPLICATE it: the model's current target
weights per book, the monthly rebalance diffs, and the retail ETF-proxy kit.

COMPLIANCE POSTURE (design §6, publisher's-exclusion): every endpoint here serves THE MODEL's state,
identical to every subscriber — never a per-user recommendation. Framing is observational ("the model
holds X"), never directive ("you should buy X"). No content branches on the user's portfolio. Nothing
here trades or moves money. It is PAPER target weights on a model book — research, not advice.

Pro-gated via `Depends(require_plan("pro"))` (demo JWTs bypass, per user_scope). NO performance is
claimed on this surface until the forward ledger matures — positions + reasoning + the proxy only.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from ..core.user_scope import require_plan

log = logging.getLogger(__name__)

router = APIRouter(prefix="/track-along", tags=["track-along"])

_NOT_ADVICE = ("PAPER model book — observational, not advice. Dawo publishes the model's target weights "
               "identically to all subscribers and does not manage money, hold assets, or place trades. "
               "You decide and self-execute.")


@router.get("/proxy")
def get_retail_proxy(user_id: str = Depends(require_plan("pro"))):
    """The retail ETF-proxy replication kit (design §5): the fixed Version-A sleeve→ETF portfolio + its
    fidelity backtest + the disclosed fidelity gap. PAPER; the proxy is published identically to everyone."""
    try:
        from ..evals.retail_proxy import proxy_registry, proxy_fidelity_backtest
        reg = proxy_registry()
        try:
            reg["fidelity_backtest"] = proxy_fidelity_backtest()
        except Exception as e:
            log.warning("proxy fidelity backtest failed: %s", e)
            reg["fidelity_backtest"] = {"ok": False, "error": "backtest_unavailable"}
        reg["not_advice"] = _NOT_ADVICE
        return reg
    except Exception as e:
        log.exception("get_retail_proxy failed: %s", e)
        return {"ok": False, "error": "proxy_unavailable"}


@router.get("/book/{book_type}/positions")
def get_book_positions(book_type: str, user_id: str = Depends(require_plan("pro"))):
    """Current target weights per name at the latest anchor for a book (pod/fund/proxy). The rivalrous,
    Pro-only replication detail. Observational ('what the model holds'), never a buy recommendation."""
    try:
        from ..evals.forward_ledger import latest_book_positions
        out = latest_book_positions(book_type)
        out["not_advice"] = _NOT_ADVICE
        return out
    except Exception as e:
        log.exception("get_book_positions(%s) failed: %s", book_type, e)
        return {"ok": False, "error": "positions_unavailable", "book_type": book_type}


@router.get("/book/{book_type}/rebalances")
def get_book_rebalances(book_type: str, limit: int = Query(6, ge=1, le=24),
                        user_id: str = Depends(require_plan("pro"))):
    """The monthly rebalance timeline for a book: the diff between consecutive anchors (added / removed /
    increased / decreased) — the 'what changed' the paid surface is built on. Reasoning narrative (Gap 3,
    `rebalance_notes`) attaches per-name when generated; the deterministic weight diff is always available."""
    try:
        from ..evals.forward_ledger import book_rebalances
        out = book_rebalances(book_type, limit=limit)
        out["not_advice"] = _NOT_ADVICE
        return out
    except Exception as e:
        log.exception("get_book_rebalances(%s) failed: %s", book_type, e)
        return {"ok": False, "error": "rebalances_unavailable", "book_type": book_type}
