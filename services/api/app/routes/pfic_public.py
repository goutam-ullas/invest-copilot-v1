"""Public, unauthenticated routes for the PFIC calculator.

Kept in its own module rather than appended to ``routes/engines.py``: this is a
separate product surface with a different regulatory posture, and it should be
possible to read the whole thing — including every guard standing between the
computation and a person — without paging through nine thousand lines of engine
endpoints.

Three properties hold on every response here:

1. **Nothing is served unreviewed by default.** Two independent switches must
   both be on. The calculator is off unless ``PFIC_CALCULATOR_ENABLED``, and
   results are refused while the rate tables are unreviewed unless
   ``PFIC_ALLOW_UNREVIEWED`` is explicitly set for a non-production
   environment. Both default off.
2. **Nothing reaches a person unscanned.** Every payload leaves through
   ``with_authority()``, which runs the advice perimeter and attaches the
   authority block in the same call.
3. **Nothing identifying is retained.** The funnel record stores a hash of the
   inputs and the shape of the answer. Measuring conversion must not become a
   reason to keep financial details about people who have not signed up for
   anything.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..compliance import reviews
from ..compliance.perimeter import PerimeterViolation, with_authority
from ..db import get_engine
from ..engines.amfi_nav import fetch_scheme_by_slug, list_scheme_slugs, search_schemes
from ..engines.pfic_leads import capture_lead, is_plausible_email
from ..engines.pfic import Lot, compute_disposition, rates

log = logging.getLogger(__name__)

router = APIRouter(tags=["pfic-public"])


def _ip_rate_limit(limit: int, window_seconds: int = 60):
    """Fixed-window per-IP limit, returned as a FastAPI dependency.

    slowapi is the house limiter, but its decorator wraps the handler in its own
    module namespace, which stops FastAPI resolving a Pydantic body annotation
    under ``from __future__ import annotations`` — the body binds as a query
    parameter and every POST 422s. A dependency avoids that.

    It must be a closure rather than a callable class: FastAPI resolves a
    dependency's annotations through its ``__globals__``, which a class instance
    does not have, so an instance's ``request: Request`` degrades into a query
    parameter and every call 422s the same way.

    Storage is in-process, matching slowapi's default: across several machines
    the effective limit is per machine. That damps abuse; a real quota would
    need shared storage.
    """
    hits: dict[str, tuple[float, int]] = {}

    def dependency(request: Request) -> None:
        now = time.monotonic()
        key = request.client.host if request.client else "unknown"
        window_start, count = hits.get(key, (now, 0))
        if now - window_start >= window_seconds:
            window_start, count = now, 0
        count += 1
        hits[key] = (window_start, count)
        if count > limit:
            raise HTTPException(status_code=429, detail="Too many requests.")

    dependency.limit = limit          # type: ignore[attr-defined]
    dependency.hits = hits            # type: ignore[attr-defined]
    return dependency


_calculate_limit = _ip_rate_limit(limit=20)
_search_limit = _ip_rate_limit(limit=60)

PFIC_CALCULATOR_ENABLED = os.getenv("PFIC_CALCULATOR_ENABLED", "0").lower() in ("1", "true", "yes")
# Non-production only. Lets the route serve while the rate tables are still
# unreviewed, so the surface can be built and tested before sign-off.
PFIC_ALLOW_UNREVIEWED = os.getenv("PFIC_ALLOW_UNREVIEWED", "0").lower() in ("1", "true", "yes")

_MAX_LOTS = 240  # twenty years of monthly SIP instalments

# Sitemaps cap at 50,000 URLs per file; stay under with headroom. The full AMFI
# universe is ~38,000 schemes so one file suffices today, but if it ever exceeds
# this the sitemap must be split rather than silently truncated -- which is why
# the response reports whether it was capped.
_MAX_SITEMAP_SLUGS = 45_000


class LotIn(BaseModel):
    acquired: date
    units: float = Field(gt=0)
    cost: float = Field(ge=0)


class CalculateIn(BaseModel):
    lots: list[LotIn] = Field(min_length=1, max_length=_MAX_LOTS)
    units_sold: float = Field(gt=0)
    price_per_unit: float = Field(ge=0)
    disposition_date: date
    scheme_code: str | None = None
    current_year_marginal_rate: float | None = Field(default=None, ge=0, le=1)


def _serving_state() -> tuple[bool, str]:
    """Whether results may be served, and why not when they may not."""
    if not PFIC_CALCULATOR_ENABLED:
        return False, "calculator_disabled"
    # The register is the authority; the local override remains for a dev
    # environment that wants the surface without touching the register.
    if not (rates.is_reviewed() or reviews.is_cleared("pfic_tax") or PFIC_ALLOW_UNREVIEWED):
        return False, "awaiting_tax_review"
    return True, ""


def _require_serving() -> None:
    ok, reason = _serving_state()
    if ok:
        return
    if reason == "awaiting_tax_review":
        raise HTTPException(
            status_code=503,
            detail=(
                "The PFIC calculator is not yet available: its statutory rate "
                "tables and computation are awaiting review by a qualified tax "
                "professional."
            ),
        )
    raise HTTPException(status_code=404, detail="Not available.")


def _band(value: float) -> str:
    """Coarse magnitude bucket for the funnel, so no amount is retained."""
    for edge, label in ((1_000, "<1k"), (10_000, "1k-10k"), (50_000, "10k-50k"),
                        (250_000, "50k-250k")):
        if value < edge:
            return label
    return "250k+"


def _record_funnel(payload: CalculateIn, result: dict) -> None:
    """Persist an anonymous funnel row. Never raises; never blocks a response."""
    try:
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "lots": [[l.acquired.isoformat(), l.units, l.cost] for l in payload.lots],
                    "units_sold": payload.units_sold,
                    "price": payload.price_per_unit,
                    "disposed": payload.disposition_date.isoformat(),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()

        earliest = min(l.acquired for l in payload.lots)
        holding_years = (payload.disposition_date - earliest).days / 365.25

        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO pfic_calculation
                        (inputs_hash, scheme_code, corridor, holding_years,
                         gain_magnitude_band, share_of_gain_consumed, engine_version)
                    VALUES
                        (:h, :scheme, 'us', :years, :band, :share, :version)
                    """
                ),
                {
                    "h": fingerprint,
                    "scheme": payload.scheme_code,
                    "years": round(holding_years, 2),
                    "band": _band(float(result.get("total_gain") or 0.0)),
                    "share": result.get("share_of_gain_consumed"),
                    "version": result.get("engine_version"),
                },
            )
            conn.commit()
    except Exception as exc:
        log.warning("pfic funnel record failed: %s", exc)


@router.get("/public/pfic/status")
def pfic_status():
    """Whether the calculator is serving, and if not, why.

    Public on purpose: "awaiting tax review" is a more honest and more
    trust-building answer than a 404, and the front end needs to say it.
    """
    ok, reason = _serving_state()
    return with_authority(
        {
            "serving": ok,
            "reason": reason or None,
            "review_status": rates.REVIEW_STATUS,
            "rates_version": rates.RATES_VERSION,
            "basis": reviews.basis("pfic_tax"),
        }
    )


@router.get("/public/pfic/schemes", dependencies=[Depends(_search_limit)])
def pfic_schemes(q: str = Query(min_length=2, max_length=120)):
    """Search the AMFI scheme universe. Available regardless of review status."""
    if not PFIC_CALCULATOR_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")
    return with_authority({"query": q, "results": search_schemes(q, limit=20)})


class SubscribeIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    consent_text: str = Field(min_length=1, max_length=500)
    source_path: str | None = Field(default=None, max_length=300)
    scheme_code: str | None = Field(default=None, max_length=32)


@router.post("/public/pfic/subscribe", dependencies=[Depends(_search_limit)])
def pfic_subscribe(payload: SubscribeIn = Body(...)):
    """Record an opt-in from the calculator.

    Never reveals whether an address is already known or previously
    unsubscribed: a public form that distinguishes those cases is an address
    oracle. Every well-formed submission gets the same answer.
    """
    if not PFIC_CALCULATOR_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")
    if not is_plausible_email(payload.email):
        return JSONResponse(
            status_code=422,
            content=with_authority({"ok": False, "error": "invalid_email"}),
        )

    result = capture_lead(
        email=payload.email,
        consent_text=payload.consent_text,
        source_path=payload.source_path,
        scheme_code=payload.scheme_code,
    )
    if not result.get("ok"):
        log.warning("pfic subscribe failed: %s", result.get("error"))
        raise HTTPException(status_code=500, detail="Could not record that just now.")
    return with_authority({"ok": True})


@router.get("/public/pfic/scheme-slugs")
def pfic_scheme_slugs():
    """Every indexable scheme slug, for the sitemap.

    Reports ``capped`` so a universe that outgrows a single sitemap file
    surfaces as a fact to act on, rather than as pages quietly missing from the
    index.
    """
    if not PFIC_CALCULATOR_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")
    slugs = list_scheme_slugs(limit=_MAX_SITEMAP_SLUGS)
    return with_authority(
        {"slugs": slugs, "count": len(slugs), "capped": len(slugs) >= _MAX_SITEMAP_SLUGS}
    )


@router.get("/public/pfic/scheme/{slug}", dependencies=[Depends(_search_limit)])
def pfic_scheme(slug: str):
    """One scheme by slug, for the per-scheme public pages.

    404 rather than a guessed name: those page titles are the acquisition
    surface, and a wrong fund name is worse than a generic one.
    """
    if not PFIC_CALCULATOR_ENABLED:
        raise HTTPException(status_code=404, detail="Not available.")
    scheme = fetch_scheme_by_slug(slug)
    if scheme is None:
        raise HTTPException(status_code=404, detail="Unknown scheme.")
    return with_authority({"scheme": scheme})


@router.post(
    "/public/pfic/calculate",
    response_class=JSONResponse,
    dependencies=[Depends(_calculate_limit)],
)
def pfic_calculate(payload: CalculateIn = Body(...)):
    """Compute the section 1291 consequences of a disposition.

    Returns the full year-by-year derivation, not just a total, so the figure
    can be checked rather than trusted.
    """
    _require_serving()

    result = compute_disposition(
        lots=[Lot(acquired=l.acquired, units=l.units, cost=l.cost) for l in payload.lots],
        units_sold=payload.units_sold,
        price_per_unit=payload.price_per_unit,
        disposition_date=payload.disposition_date,
        current_year_marginal_rate=payload.current_year_marginal_rate,
    )

    if not result.get("ok"):
        # Refusals are 422, not 500: they are answers about the inputs or about
        # what the engine can honestly cover, not server faults.
        return JSONResponse(
            status_code=422,
            content=with_authority(
                {
                    "ok": False,
                    "error": result.get("error"),
                    "missing": result.get("missing"),
                    "missing_count": result.get("missing_count"),
                    "review_status": rates.REVIEW_STATUS,
                }
            ),
        )

    _record_funnel(payload, result)
    result["basis"] = reviews.basis("pfic_tax")

    try:
        return with_authority(result)
    except PerimeterViolation:
        # Structurally impossible for a numeric derivation, which is exactly why
        # it must fail closed rather than be assumed away.
        log.exception("pfic result tripped the advice perimeter")
        raise HTTPException(status_code=500, detail="Result withheld.")
