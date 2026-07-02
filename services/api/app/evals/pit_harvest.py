"""Matured-verdict harvest — thin read of verdict_outcomes (PR-0.4).

History: Phase 7.14a built this as a 60d workaround (no verdict had matured
90d yet, April 2026) that re-derived forward returns from analyst_rankings +
market_price_daily with its own dedup/liveness filters. That condition has
expired and the price-joining code duplicated valuation_backtest with
divergent filters — the Expectations Engine audit flagged the five-scorer
drift. The dedup/liveness rules survive, ported into
`_verdict_reads.fetch_matured_outcomes`; the price-joining is gone.

Output shape is unchanged (`information_coefficient`, `hit_rate_<N>d`,
`quintile_spread_pct`, keyed by the REQUESTED horizon) so the
predictive_accuracy orchestrator and dashboard tiles keep working. The
requested horizon is snapped to the nearest ledger horizon (60 → 63);
`effective_horizon_days` reports what was actually measured.
"""
from __future__ import annotations

import logging
from typing import Any

from ..db import get_engine
from ._verdict_reads import fetch_matured_outcomes, nearest_horizon
from .valuation_backtest import _spearman

log = logging.getLogger(__name__)

_MIN_SAMPLES = 10
_LIMIT = 500


def harvest_matured_verdicts(
    horizon_days: int = 60,
    region: str = "us",
) -> dict[str, Any]:
    """Entry point — IC + hit rate + quintile spread from matured
    verdict_outcomes rows at the ledger horizon nearest `horizon_days`."""
    try:
        eng = get_engine()
    except Exception as e:
        return {
            "ok": False, "passed": False, "skipped": True,
            "reason": f"db_unavailable: {e}",
            "metrics": {}, "failures": [],
        }

    effective = nearest_horizon(horizon_days)
    try:
        records = fetch_matured_outcomes(
            eng, horizon_days=effective, region=region,
            views=("POSITIVE", "NEGATIVE", "NEUTRAL"),
            join_research=True, limit=_LIMIT,
        )
    except Exception as e:
        log.warning("harvest_matured_verdicts fetch failed: %s", e)
        return {
            "ok": False, "passed": False, "skipped": True,
            "reason": f"fetch_failed: {e}",
            "metrics": {}, "failures": [],
        }

    # IC needs the numeric prediction — require upside_pct from the join.
    records = [r for r in records if r.get("upside_pct") is not None]

    if len(records) < _MIN_SAMPLES:
        return {
            "ok": True, "passed": None, "skipped": True,
            "reason": f"only_{len(records)}_records_need_{_MIN_SAMPLES}",
            "metrics": {
                "horizon_days": horizon_days,
                "effective_horizon_days": effective,
                "sample_size": len(records),
            },
            "failures": [],
        }

    # ── Metrics ──────────────────────────────────────────────────────────────
    xs = [r["upside_pct"] for r in records]
    ys = [r["realized_return"] for r in records]
    ic = _spearman(xs, ys)

    # Hit rate vs benchmark (directional agreement with excess return)
    n = len(records)
    hits = 0
    hits_denom = 0
    for r in records:
        excess = r.get("alpha")
        if excess is None:
            continue
        predicted_up = r["upside_pct"] > 0
        realized_up = excess > 0
        hits_denom += 1
        if predicted_up == realized_up:
            hits += 1
    hit_rate = (hits / hits_denom) if hits_denom > 0 else None

    # Quintile spread — top upside vs bottom upside realized returns
    sorted_records = sorted(records, key=lambda r: r["upside_pct"])
    q_size = max(1, n // 5)
    q1 = sorted_records[:q_size]
    q5 = sorted_records[-q_size:]
    q1_median = sorted([r["realized_return"] for r in q1])[len(q1) // 2] if q1 else None
    q5_median = sorted([r["realized_return"] for r in q5])[len(q5) // 2] if q5 else None
    quintile_spread = (
        q5_median - q1_median
        if (q1_median is not None and q5_median is not None)
        else None
    )

    metrics = {
        "horizon_days": horizon_days,
        "effective_horizon_days": effective,
        "sample_size": n,
        "information_coefficient": round(ic, 4) if ic is not None else None,
        f"hit_rate_{horizon_days}d": round(hit_rate, 4) if hit_rate is not None else None,
        f"sample_size_{horizon_days}d": hits_denom,
        "quintile_spread_pct": round(quintile_spread, 4) if quintile_spread is not None else None,
        "q1_median_return": round(q1_median, 4) if q1_median is not None else None,
        "q5_median_return": round(q5_median, 4) if q5_median is not None else None,
    }

    failures: list[str] = []
    if ic is not None and ic < 0.02:
        failures.append(f"IC={ic:.4f} < 0.02 threshold")
    if hit_rate is not None and hit_rate < 0.50:
        failures.append(f"hit_rate_{horizon_days}d={hit_rate:.3f} < 0.50")

    return {
        "ok": True,
        "passed": len(failures) == 0,
        "skipped": False,
        "metrics": metrics,
        "failures": failures,
    }
