"""Symbol resolver routes.

Single endpoint: `GET /engines/symbols/resolve?q=<input>` — maps any
user-typed string to a canonical exchange ticker. See
`engines/symbol_resolver.py` for the resolution pipeline.

Frontend type-ahead, CSV upload validation, watchlist write paths,
and backfill scripts all share this endpoint so the resolution logic
stays in one place.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from app.core.user_scope import get_authenticated_user_id

log = logging.getLogger(__name__)

router = APIRouter(prefix="/engines/symbols", tags=["symbols"])


@router.get("/resolve")
def resolve(
    q: str = Query(..., min_length=1, max_length=64),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Resolve a user-typed input to a canonical ticker.

    Returns:
      {
        "raw_input": str,           # original input (untouched)
        "canonical_ticker": str|None,
        "confidence": float,        # 0.0 (unresolved) to 1.0 (exact)
        "source": str,              # "local_universe" | "polygon" | "unresolved"
        "resolved_name": str|None,  # e.g. "Apple Inc"
        "cached": bool              # True when served from symbol_alias
      }
    """
    from app.engines.symbol_resolver import resolve_and_cache
    try:
        return resolve_and_cache(q)
    except Exception as e:
        log.warning("symbol_resolve(%r) failed: %s", q, e)
        return {
            "raw_input": q,
            "canonical_ticker": None,
            "confidence": 0.0,
            "source": "error",
            "resolved_name": None,
            "cached": False,
        }
