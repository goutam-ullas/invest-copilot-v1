"""Routes for the cross-border diagnostic.

The diagnostic is the only personalised surface in the product, so it is the one
place where the perimeter has to hold under pressure. Three things enforce that:
the engine asserts the perimeter on every report before returning it, clearance
is checked per corridor by the engine rather than assumed by the route, and the
basis of the report — which reviews it rests on, signed or merely assumed —
travels with the payload rather than living in a footnote somewhere else.

Holdings are accepted and computed on, never stored. The report is returned and
forgotten. A paid engagement will eventually need persistence, but that is a
decision with its own privacy consequences and should be made deliberately, not
inherited from a route that happened to write a row.
"""

from __future__ import annotations

import logging
import os
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..compliance import reviews
from ..compliance.perimeter import PerimeterViolation, with_authority
from ..engines.diagnostic import Holding, build_report

log = logging.getLogger(__name__)

router = APIRouter(tags=["diagnostic"])

DIAGNOSTIC_ENABLED = os.getenv("DIAGNOSTIC_ENABLED", "0").lower() in ("1", "true", "yes")

_MAX_HOLDINGS = 200


def _rate_limit(limit: int, window_seconds: int = 60):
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


_limit = _rate_limit(20)


class HoldingIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    value: float = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    country: str = Field(min_length=2, max_length=3)
    asset_class: str = Field(min_length=1, max_length=60)
    issuer: str | None = Field(default=None, max_length=120)
    is_employer_stock: bool = False
    expense_ratio: float | None = Field(default=None, ge=0, le=0.1)


class DiagnosticIn(BaseModel):
    holdings: list[HoldingIn] = Field(min_length=1, max_length=_MAX_HOLDINGS)
    residence_country: str = Field(min_length=2, max_length=3)
    spending_currency: str = Field(min_length=3, max_length=3)
    tax_year: int = Field(ge=2020, le=2100)
    foreign_account_peak_value: float = Field(default=0.0, ge=0)
    foreign_tax_paid: float = Field(default=0.0, ge=0)
    holds_pfic: bool = False
    holds_non_reporting_offshore_fund: bool = False
    recently_arrived: bool = False
    disposals_in_year: float = Field(default=0.0, ge=0)


@router.get("/diagnostic/status")
def diagnostic_status():
    """Whether the diagnostic can run, and on what basis.

    Public and deliberately candid: a prospective customer deciding whether to
    pay for this is entitled to know which parts are reviewed and which are
    proceeding on an assumption.
    """
    if not DIAGNOSTIC_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")
    return with_authority(
        {
            "corridors": {
                "us": reviews.is_cleared("us_securities"),
                "uk": reviews.is_cleared("uk_counsel"),
                "nl": reviews.is_cleared("nl_counsel"),
            },
            "basis": reviews.basis(
                "us_securities", "uk_counsel", "nl_counsel", "india_securities"
            ),
            "register": reviews.summary(),
        }
    )


@router.post("/diagnostic/report", dependencies=[Depends(_limit)])
def diagnostic_report(payload: DiagnosticIn = Body(...)):
    """Produce the cross-border diagnostic for a supplied position."""
    if not DIAGNOSTIC_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")

    holdings = [
        Holding(
            label=h.label,
            value=h.value,
            currency=h.currency.upper(),
            country=h.country.upper(),
            asset_class=h.asset_class,
            issuer=h.issuer,
            is_employer_stock=h.is_employer_stock,
        )
        for h in payload.holdings
    ]
    expense_ratios = {
        h.label: h.expense_ratio for h in payload.holdings if h.expense_ratio is not None
    }

    result = build_report(
        holdings=holdings,
        residence_country=payload.residence_country,
        spending_currency=payload.spending_currency,
        tax_year=payload.tax_year,
        foreign_account_peak_value=payload.foreign_account_peak_value,
        foreign_tax_paid=payload.foreign_tax_paid,
        expense_ratios=expense_ratios,
        holds_pfic=payload.holds_pfic,
        holds_non_reporting_offshore_fund=payload.holds_non_reporting_offshore_fund,
        recently_arrived=payload.recently_arrived,
        disposals_in_year=payload.disposals_in_year,
    )

    if not result.get("ok"):
        status = 503 if result.get("error") == "awaiting_legal_review" else 422
        return JSONResponse(
            status_code=status,
            content=with_authority(
                {
                    "ok": False,
                    "error": result.get("error"),
                    "detail": result.get("detail"),
                    "review": result.get("review"),
                    "holding": result.get("holding"),
                }
            ),
        )

    try:
        return with_authority(result)
    except PerimeterViolation:
        # The engine already asserts this; failing closed here too means a
        # regression costs a 500 rather than shipping advice to a person.
        log.exception("diagnostic report tripped the advice perimeter")
        raise HTTPException(status_code=500, detail="Report withheld.")
