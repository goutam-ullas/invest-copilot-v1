"""Phase 7.21 — shared scope helpers for launch-readiness evals.

Most quality evals (narrative grounding, thesis consistency, scenario
coherence, extreme-claim safety) should grade theses for symbols that
are currently in the canonical covered universe. Grading a thesis on a
retired NSE ticker from January doesn't reflect what users see today.

Usage:
    from app.evals._scope import eligible_symbols
    scope = eligible_symbols()
    # scope["all"] — held ∪ opportunities ∪ recently_researched
    # scope["held"] — Pro-user held symbols only
    # scope["opportunities"] — top-N from universe_scores
    # scope["recently_researched"] — Pro on-demand TTL-filtered
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


def eligible_symbols(region: str = "us", opportunities_top_n: int | None = None) -> dict[str, set[str]]:
    """Return the canonical eligible universe split into buckets.

    Phase 7.21c: default opportunities_top_n changed from 200 → None so
    the call passes through to `get_covered_universe`'s env-var default
    (`COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N`, 100). A hardcoded
    default here was overriding the env var.

    Returns empty sets on any error so evals can degrade gracefully to
    "no scope filter" rather than crashing.
    """
    try:
        from ..engines.covered_universe import get_covered_universe
        cu = get_covered_universe(region=region, opportunities_top_n=opportunities_top_n)
        return {
            "held": set(cu.get("held") or []),
            "opportunities": set(cu.get("opportunities") or []),
            "recently_researched": set(cu.get("recently_researched") or []),
            "all": set(cu.get("all") or []),
        }
    except Exception as e:
        log.warning("_scope.eligible_symbols failed: %s", e)
        return {"held": set(), "opportunities": set(), "recently_researched": set(), "all": set()}


def scope_describe(scope: dict[str, set[str]]) -> dict[str, Any]:
    """Small summary for eval `metrics` output — surfaces the denominator."""
    return {
        "n_held": len(scope.get("held") or set()),
        "n_opportunities": len(scope.get("opportunities") or set()),
        "n_recently_researched": len(scope.get("recently_researched") or set()),
        "n_all": len(scope.get("all") or set()),
    }
