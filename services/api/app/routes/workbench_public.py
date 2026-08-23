"""Public routes for the backtesting workbench.

The route layer enforces the one ordering the whole tool depends on: **you
cannot run a study you did not first register.** ``/run`` takes a study hash,
not an allocation, so there is no path that computes a result for an
unregistered hypothesis. Registering is cheap and returns the bar you will have
to clear, so the cost of searching is known at the moment of committing rather
than after seeing whether it worked.

Everything here computes and reports. Nothing ranks allocations, proposes one,
optimises toward a "best" portfolio, or offers a default — the moment it did,
this would stop being a calculator the user drives and start being advice, and
substance governs that question rather than labelling.
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..compliance import reviews
from ..compliance.perimeter import with_authority
from ..db import get_engine
from ..engines.workbench import (
    admitted_universe,
    family_history,
    family_key,
    preregister,
    record_run,
    run_backtest,
)

log = logging.getLogger(__name__)

router = APIRouter(tags=["workbench-public"])

WORKBENCH_ENABLED = os.getenv("WORKBENCH_ENABLED", "0").lower() in ("1", "true", "yes")

_MAX_LEGS = 12
_SESSION_MIN = 8
_SESSION_MAX = 128


def _rate_limit(limit: int, window_seconds: int = 60):
    """Fixed-window per-IP dependency.

    A closure rather than a callable class: FastAPI resolves a dependency's
    annotations through ``__globals__``, which a class instance lacks, so
    ``request: Request`` on ``__call__`` would degrade into a query parameter.
    """
    import time

    hits: dict[str, tuple[float, int]] = {}

    def dependency(request: Request) -> None:
        now = time.monotonic()
        key = request.client.host if request.client else "unknown"
        started, count = hits.get(key, (now, 0))
        if now - started >= window_seconds:
            started, count = now, 0
        count += 1
        hits[key] = (started, count)
        if count > limit:
            raise HTTPException(status_code=429, detail="Too many requests.")

    dependency.limit = limit  # type: ignore[attr-defined]
    dependency.hits = hits  # type: ignore[attr-defined]
    return dependency


_run_limit = _rate_limit(30)
_read_limit = _rate_limit(90)


def _require_enabled() -> None:
    if not WORKBENCH_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")


class PreregisterIn(BaseModel):
    session_key: str = Field(min_length=_SESSION_MIN, max_length=_SESSION_MAX)
    weights: dict[str, float] = Field(min_length=1, max_length=_MAX_LEGS)
    rebalance_every_days: int = Field(default=252, ge=0, le=2000)
    success_criterion: str = Field(min_length=3, max_length=400)


class RunIn(BaseModel):
    session_key: str = Field(min_length=_SESSION_MIN, max_length=_SESSION_MAX)
    study_hash: str = Field(min_length=64, max_length=64)


@router.get("/public/workbench/universe", dependencies=[Depends(_read_limit)])
def workbench_universe():
    """Instruments the workbench will price, and nothing else.

    An empty list is a real answer, not an error: instruments are admitted only
    after their share class has been verified, and until then the honest
    response is that there is nothing to backtest.
    """
    _require_enabled()
    # Instruments are admitted individually with a cited source; this review
    # records whether that verification process has been signed off at all.
    universe = admitted_universe() if reviews.is_cleared("share_class") else []
    return with_authority(
        {
            "instruments": universe,
            "basis": reviews.basis("share_class"),
            "count": len(universe),
            "note": (
                "Accumulating share classes only. Our price history is close-only, "
                "so a distributing fund's income would be omitted rather than "
                "estimated."
            ),
        }
    )


@router.post("/public/workbench/preregister", dependencies=[Depends(_read_limit)])
def workbench_preregister(payload: PreregisterIn = Body(...)):
    """Seal a hypothesis and return the bar it will have to clear."""
    _require_enabled()
    result = preregister(
        session_key=payload.session_key,
        weights=payload.weights,
        rebalance_every_days=payload.rebalance_every_days,
        success_criterion=payload.success_criterion,
    )
    if not result.get("ok"):
        return JSONResponse(
            status_code=422,
            content=with_authority({"ok": False, "error": result.get("error")}),
        )
    return with_authority(result)


@router.post("/public/workbench/run", dependencies=[Depends(_run_limit)])
def workbench_run(payload: RunIn = Body(...)):
    """Run a previously registered study.

    Takes a study hash rather than an allocation, which is what makes
    peek-then-register impossible: there is no route that will compute a result
    for a hypothesis nobody committed to.
    """
    _require_enabled()

    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, session_key, family_key, variant_index, hypothesis_json "
                    "FROM workbench_study WHERE study_hash = :h"
                ),
                {"h": payload.study_hash},
            ).fetchone()
    except Exception as exc:
        log.exception("workbench run lookup failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load that study.")

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="No such study. Register the hypothesis before running it.",
        )

    study_id, session_key, family, variant_index, hypothesis_json = row
    if session_key != payload.session_key:
        # Studies belong to the session that registered them; otherwise one
        # session could run another's study and inherit its variant count.
        raise HTTPException(status_code=403, detail="That study belongs to another session.")

    import json

    hypothesis = json.loads(hypothesis_json) if isinstance(hypothesis_json, str) else hypothesis_json
    result = run_backtest(
        weights=hypothesis["weights"],
        rebalance_every_days=hypothesis.get("rebalance_every_days", 252),
        variant_index=int(variant_index),
    )

    if not result.get("ok"):
        return JSONResponse(
            status_code=422,
            content=with_authority(
                {
                    "ok": False,
                    "error": result.get("error"),
                    "refusals": result.get("refusals"),
                    "hint": result.get("hint"),
                }
            ),
        )

    record_run(study_id, result)
    result["family_history"] = family_history(session_key, family)
    return with_authority(result)


@router.get("/public/workbench/family", dependencies=[Depends(_read_limit)])
def workbench_family(session_key: str, symbols: str, rebalance_every_days: int = 252):
    """How many variants of this question this session has already tried.

    Lets the interface show the cost of searching *before* anything is
    registered, so a user can see that they are on their ninth attempt while
    they still have the option not to make it.
    """
    _require_enabled()
    weights = {s.strip().upper(): 1.0 for s in symbols.split(",") if s.strip()}
    if not weights:
        raise HTTPException(status_code=422, detail="At least one symbol is required.")
    family = family_key(weights, rebalance_every_days)
    history = family_history(session_key, family)
    return with_authority(
        {"family_key": family, "variants_tried": len(history), "history": history}
    )
