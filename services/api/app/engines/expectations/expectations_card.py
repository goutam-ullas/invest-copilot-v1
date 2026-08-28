# app/engines/expectations/expectations_card.py
"""The Expectations Card — the fixed object the judgment layer is handed.

The inversion is underdetermined: four unknowns, one equation. The price
identifies a MANIFOLD of driver vectors; the cohort prior identifies one point
on it. That is the epistemic structure of the whole product, and it fixes the
layer boundary — anything that is a function of the price is deterministic and
universe-wide, anything that SELECTS among price-consistent alternatives is
judgment.

So this card carries everything the price determines, and nothing that a
judgment could vary. It is the replicate key for the variance eval (section 3.3
of analytical-core-architecture-v1): run the judgment layer K times against one
frozen `card_id` and the dispersion of the answers is the layer's noise floor.
If that dispersion approaches the width of the frontier, the layer is not adding
judgment, it is adding noise, and the deterministic read should ship alone.

Two things are deliberately stamped on every card:

  * `kernel_id` — measured, the implied 5y CAGR for MSFT is 31.2% with every
    inversion channel off and 19.3% under production configuration, roughly 70x
    the sensitivity to price. A card without its kernel is not interpretable,
    and two runs can both report `apply_fix=True` and price completely
    differently.
  * `cohort_snapshot_id` — percentiles are only comparable across symbols while
    cohort assignment is uniform. A card records which base-rate build it read
    so a later comparison cannot silently mix two.

`frontier.frozen` is equally deliberate. `implied_frontier` holds the fade and
the ramp at the point solution and varies only (g0, m*), so the published range
is a ONE-DIMENSIONAL slice of a three-dimensional solution set. The measured
17.1pp median span is therefore a LOWER bound on the underdetermination, and the
card says so rather than presenting a slice as the whole.

Engine contract: `build_card` returns {"ok": bool, ...} and never raises.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from ...db import get_engine

log = logging.getLogger(__name__)

EXPECTATIONS_CARD_ENABLED = os.getenv(
    "XE_EXPECTATIONS_CARD_ENABLED", "1").lower() in ("1", "true", "yes")

# Fields excluded from the card digest because they vary run-to-run without
# changing what the price says. `run_ts` is the obvious one -- including it
# would give every replicate a different card_id and make the variance eval
# impossible to run.
_DIGEST_EXCLUDE = ("as_of", "card_id")


def _digest(payload: dict) -> str:
    body = {k: v for k, v in payload.items() if k not in _DIGEST_EXCLUDE}
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _prior_block(cohort: dict | None, conn) -> dict:
    """Cohort mean/sd per driver, with the sample size and the low-confidence
    flag carried through. The flag matters more than it looks: every cohort
    measured so far is n=38-90 and flagged low_confidence, which means a notch
    denominated in prior sigma moves the point FURTHEST where the evidence is
    thinnest. Anything bounding a judgment against this has to see it."""
    if cohort is None:
        return {}
    out: dict[str, Any] = {}
    try:
        from . import base_rate_engine as bre
        for name, metric, horizon in (("growth_5y", "rev_cagr", 5),
                                      ("g0", "rev_cagr", 1),
                                      ("margin_delta_5y", "margin_delta", 5)):
            p = bre.get_prior(cohort, metric, horizon, conn=conn)
            if not p:
                continue
            out[name] = {
                "mean": p.get("mean"), "median": p.get("median"),
                "sd": p.get("sd"), "n": p.get("n"),
                "cohort_level": p.get("cohort_level"),
                "low_confidence": p.get("low_confidence", False),
                "fell_back": p.get("fell_back", False),
            }
    except Exception as e:
        log.debug("_prior_block failed: %s", e)
    return out


def build_card(symbol: str, region: str = "us", *, conn: Any = None,
               anchor_date: str | None = None) -> dict:
    """Assemble the read-only card for one symbol. Never raises."""
    if not EXPECTATIONS_CARD_ENABLED:
        return {"ok": False, "reason": "feature_disabled"}

    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True

        from .expectations_inversion import invert_expectations, kernel_config, kernel_id
        from . import base_rate_engine as bre

        inv = invert_expectations(symbol.upper(), region=region, conn=conn,
                                  anchor_date=anchor_date, apply_fix=True)
        if not inv.get("ok"):
            return {"ok": False, "symbol": symbol.upper(),
                    "reason": inv.get("error") or "inversion_failed"}

        sector = inv.get("sector")
        card: dict[str, Any] = {
            "ok": True,
            "as_of": datetime.now(timezone.utc).isoformat(),
            "symbol": symbol.upper(),
            "region": region,
            "kernel_id": kernel_id(sector),
            "kernel_config": kernel_config(sector),
            "cohort_snapshot_id": bre.resolve_vintage_tag(
                conn, anchor_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")),
            "spot": inv.get("spot"),
            "spot_source": inv.get("spot_source"),
            "wacc": inv.get("wacc"),
            "sector": sector,
            "invertible": bool(inv.get("invertible")),
        }

        # A name that does not invert gets an honest absence, not a fallback
        # number. `abstention` already treats this as a first-class publishable
        # outcome; the card mirrors it rather than inventing a second policy.
        if not inv.get("invertible"):
            card["not_invertible_reason"] = inv.get("reason")
            card["sector_methods"] = inv.get("sector_methods")
            card["card_id"] = _digest(card)
            return card

        implied = inv.get("implied") or {}
        fr = inv.get("frontier") or {}
        card["prior_point"] = {
            "g0": implied.get("g0"),
            "lam": implied.get("fade_lambda"),
            "mstar": implied.get("terminal_margin"),
            "T": implied.get("fade_horizon"),
            "implied_5y_cagr": implied.get("implied_5y_cagr"),
            "margin_start": implied.get("margin_start"),
            # Named, because it is the single most misread thing here: this
            # point is not what the price says, it is the least unusual member
            # of what the price allows.
            "chosen_by": "min_mahalanobis_to_cohort_prior",
            "percentiles": {
                k: (v or {}).get("percentile")
                for k, v in (inv.get("per_driver_percentiles") or {}).items()
            },
            "growth_durability_pct": inv.get("growth_durability_pct"),
        }
        card["frontier"] = {
            "points": fr.get("points"),
            "cagr_range": fr.get("cagr_range"),
            "at_flat_margin_cagr": fr.get("at_flat_margin_cagr"),
            "point_solution_cagr": fr.get("point_solution_cagr"),
            # STATED: lam and T are held at the point solution, so this is a
            # 1-D slice of a 3-D solution set and the span is a LOWER bound.
            "frozen": {"lam": implied.get("fade_lambda"),
                       "T": implied.get("fade_horizon")},
            "is_slice_not_manifold": True,
        }
        card["required_path"] = inv.get("required_path")
        card["prior"] = _prior_block(inv.get("cohort"), conn)
        card["cohort_key"] = inv.get("cohort_key")
        card["dual"] = inv.get("dual")
        card["solve"] = inv.get("solve")

        try:
            from .implied_decomposition import decompose_implied_growth
            card["decomposition"] = decompose_implied_growth(
                symbol.upper(), implied.get("implied_5y_cagr"), conn=conn)
        except Exception as e:
            log.debug("card decomposition(%s) skipped: %s", symbol, e)
            card["decomposition"] = {"ok": False, "reason": "unavailable"}

        try:
            from .claim_typer import fetch_claims
            card["claims"] = fetch_claims(symbol.upper(), region, conn=conn)
        except Exception as e:
            log.debug("card claims(%s) skipped: %s", symbol, e)
            card["claims"] = []

        card["card_id"] = _digest(card)
        return card
    except Exception as e:
        log.warning("build_card(%s) failed: %s", symbol, e)
        return {"ok": False, "symbol": symbol.upper(), "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
