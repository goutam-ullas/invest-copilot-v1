# app/engines/consensus_independence.py
"""Is the published view independent of sell-side consensus?

Dawo's proposition is a second opinion on a name the user already owns. That is
an empirical claim, not a stylistic one, and it fails in a specific way: if our
price target is a near-affine function of the Street's, and our cross-sectional
ordering of cheap-versus-expensive reproduces the Street's ordering, then a user
gets nothing from us they could not read off a consensus screen — however
different the write-up sounds.

Three readings, in ascending order of how much they matter:

  1. `median_abs_rel_diff` — |our target − Street target| / Street target. Level
     agreement. Cheap to move and easy to game, so it is the weakest signal.
  2. `pct_direction_disagree` — how often our implied gap points the opposite way
     to the Street's, outside a small deadband. A second opinion that never
     disagrees is not an opinion.
  3. `spearman_rho` — rank correlation between our implied value gap and the
     Street's across the covered universe. This is the load-bearing number. The
     multi-strat book admits a pod only if it is decorrelated from what is
     already in the book; the same discipline applied here asks whether our
     ranking is decorrelated from the ranking a user can get for free. rho near 1
     means we are a consensus tracker with better prose.

The gate is pre-registered and persisted alongside every reading, so the verdict
cannot be chosen after seeing the number. Deterministic: zero LLM, reads only
already-persisted rows and DB-only consensus targets. Never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MODEL_VERSION = "consensus_independence:v1"

# Pre-registered gate. Independence is REJECTED when our ordering matches the
# Street's almost exactly AND our levels sit on top of theirs — that combination
# leaves no room for information we added.
GATE_RHO_MAX = float(os.getenv("CONSENSUS_INDEP_GATE_RHO_MAX", "0.90"))
GATE_MEDIAN_DIFF_MIN = float(os.getenv("CONSENSUS_INDEP_GATE_MEDIAN_DIFF_MIN", "0.05"))
# Independence is only AFFIRMED when the ordering genuinely diverges.
GATE_RHO_INDEPENDENT = float(os.getenv("CONSENSUS_INDEP_GATE_RHO_INDEPENDENT", "0.70"))
# Gaps inside this band count as "no call" for the direction test, so a target a
# hair above spot is not scored as a disagreement with a target a hair below.
DIRECTION_DEADBAND = float(os.getenv("CONSENSUS_INDEP_DEADBAND", "0.02"))
MIN_SAMPLE = int(os.getenv("CONSENSUS_INDEP_MIN_SAMPLE", "20"))

# ETF verdicts are rule-based and have no comparable sell-side target.
_EXCLUDED_MODEL_VERSIONS = ("etf_verdict_v1", "etf_verdict_rule_v1")


# The persisted key aliases, per quantile. Lead-Analyst and hybrid rows carry
# {target_low, target_base, target_high}; expectations-engine rows carry
# {low, base, high}; some rows name the base `expected`. Declared once because
# TWO readers need it — the target extractor and the degeneracy filter — and a
# reader that knows fewer aliases than its sibling drops rows the other keeps.
_TARGET_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "p10": ("target_low", "low"),
    "p50": ("target_base", "base", "expected"),
    "p90": ("target_high", "high"),
}


def _as_dict(raw: Any) -> dict | None:
    """Parse a persisted JSON column into a dict, or None. Never raises."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return None
    return raw if isinstance(raw, dict) else None


def _quantile(target_range: Any, which: str) -> float | None:
    """One quantile out of any persisted target shape. First matching alias wins."""
    d = _as_dict(target_range)
    if d is None:
        return None
    for key in _TARGET_KEY_ALIASES.get(which, ()):
        v = d.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return float(v)
    return None


def _target_base(target_range: Any) -> float | None:
    """Pull the base target out of any persisted shape.

    Readers that assume one shape silently drop the other half of the universe.
    """
    return _quantile(target_range, "p50")


def _spot(price_snapshot: Any) -> float | None:
    if isinstance(price_snapshot, str):
        try:
            price_snapshot = json.loads(price_snapshot)
        except Exception:
            return None
    if not isinstance(price_snapshot, dict):
        return None
    v = price_snapshot.get("price")
    return float(v) if isinstance(v, (int, float)) and v > 0 else None


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    """Rank correlation. Ranks are averaged over ties, then Pearson on the ranks."""
    if len(xs) < 3:
        return None
    try:
        import numpy as np
    except Exception:
        return None

    def ranks(vals: list[float]):
        order = sorted(range(len(vals)), key=lambda i: vals[i])
        r = [0.0] * len(vals)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return np.asarray(r, dtype=float)

    with np.errstate(all="ignore"):
        rx, ry = ranks(xs), ranks(ys)
        if float(np.std(rx)) == 0.0 or float(np.std(ry)) == 0.0:
            return None
        rho = float(np.corrcoef(rx, ry)[0, 1])
    return rho if rho == rho else None  # NaN check


def _verdict(rho: float | None, median_diff: float | None, n: int) -> str:
    if n < MIN_SAMPLE or rho is None or median_diff is None:
        return "inconclusive"
    if rho >= GATE_RHO_MAX and median_diff <= GATE_MEDIAN_DIFF_MIN:
        return "not_independent"
    if rho < GATE_RHO_INDEPENDENT:
        return "independent"
    return "inconclusive"


def measure_consensus_independence(region: str = "us", persist: bool = True) -> dict:
    """Measure how much the published view diverges from sell-side consensus.

    Uses the freshest row per symbol, whatever engine wrote it — the question is
    about what a user is shown, not about one code path.
    """
    try:
        from .consensus_engine import get_guarded_consensus_target
    except Exception as e:
        return {"ok": False, "error": f"consensus_engine unavailable: {e}"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol)
                           symbol, model_version, target_range, price_snapshot, view, run_ts
                    FROM analyst_research
                    WHERE region = :reg AND target_range IS NOT NULL
                    ORDER BY symbol, run_ts DESC
                """), {"reg": region}).fetchall()
            except Exception:
                # SQLite has no DISTINCT ON — take the max run_ts per symbol.
                rows = conn.execute(text("""
                    SELECT a.symbol, a.model_version, a.target_range, a.price_snapshot,
                           a.view, a.run_ts
                    FROM analyst_research a
                    JOIN (SELECT symbol, MAX(run_ts) mx FROM analyst_research
                          WHERE region = :reg AND target_range IS NOT NULL
                          GROUP BY symbol) m
                      ON m.symbol = a.symbol AND m.mx = a.run_ts
                    WHERE a.region = :reg AND a.target_range IS NOT NULL
                """), {"reg": region}).fetchall()

            per_symbol = []
            n_degenerate = 0
            degenerate_reasons: dict[str, int] = {}
            for symbol, mv, tr, ps, view, run_ts in rows:
                if mv in _EXCLUDED_MODEL_VERSIONS:
                    continue
                our_target = _target_base(tr)
                spot = _spot(ps)
                if our_target is None or spot is None:
                    continue

                # The first read of this telemetry came back INCONCLUSIVE because
                # it ingested clamp artifacts: rows whose published triple had
                # collapsed onto a spot-relative bound (TSLA's range was a single
                # point). Those are not a published VIEW, so correlating them
                # against the Street measures the clamp, not our independence.
                # Reuse the same detector the pipeline abstains on, so "what R6
                # scores" and "what the product publishes" cannot drift apart.
                #
                # Read through `_quantile`, the SAME alias table `_target_base`
                # uses. Reading a narrower key set here dropped rows silently in a
                # way the try/except below cannot catch: a row whose base is under
                # `expected` yields p50=None, the detector returns "no_fair_value"
                # (truthy), and a perfectly good target is excluded and counted as
                # a clamp artifact — the exact failure this exclusion exists to
                # prevent, pointed the other way.
                try:
                    from .expectations import common as _xe_common
                    _reason = _xe_common.degenerate_target_reason(
                        {"p10": _quantile(tr, "p10"),
                         "p50": _quantile(tr, "p50"),
                         "p90": _quantile(tr, "p90")},
                        spot,
                    )
                except Exception:
                    _reason = None  # detector unavailable -> do not silently drop rows
                if _reason:
                    n_degenerate += 1
                    degenerate_reasons[_reason] = degenerate_reasons.get(_reason, 0) + 1
                    continue
                street = None
                try:
                    ct = get_guarded_consensus_target(symbol, conn, prefer_live=False)
                    if isinstance(ct, dict):
                        m = ct.get("mean")
                        street = float(m) if isinstance(m, (int, float)) and m > 0 else None
                except Exception:
                    street = None
                if street is None:
                    continue

                our_gap = (our_target / spot) - 1.0
                street_gap = (street / spot) - 1.0
                per_symbol.append({
                    "symbol": symbol, "model_version": mv, "view": view,
                    "our_target": round(our_target, 2), "street_target": round(street, 2),
                    "spot": round(spot, 2),
                    "our_gap": round(our_gap, 4), "street_gap": round(street_gap, 4),
                    "abs_rel_diff": round(abs(our_target - street) / street, 4),
                })

            n = len(per_symbol)
            if n == 0:
                return {"ok": True, "n_symbols": 0, "reason": "no_comparable_rows"}

            diffs = sorted(p["abs_rel_diff"] for p in per_symbol)
            median_diff = diffs[n // 2] if n % 2 else (diffs[n // 2 - 1] + diffs[n // 2]) / 2
            within10 = sum(1 for d in diffs if d <= 0.10) / n
            disagree = sum(
                1 for p in per_symbol
                if abs(p["our_gap"]) > DIRECTION_DEADBAND
                and abs(p["street_gap"]) > DIRECTION_DEADBAND
                and (p["our_gap"] > 0) != (p["street_gap"] > 0)
            ) / n
            rho = _spearman([p["our_gap"] for p in per_symbol],
                            [p["street_gap"] for p in per_symbol])
            verdict = _verdict(rho, median_diff, n)

            result = {
                "ok": True,
                "region": region,
                "n_symbols": n,
                # Recorded, not silent: a reader has to be able to see how much of
                # the cross-section this measurement dropped and why. A high count
                # here means the sample is thin for a reason worth knowing about,
                # not that independence improved.
                "n_excluded_degenerate": n_degenerate,
                "excluded_reasons": degenerate_reasons,
                "median_abs_rel_diff": round(median_diff, 4),
                "pct_within_10pct": round(within10, 4),
                "pct_direction_disagree": round(disagree, 4),
                "spearman_rho": round(rho, 4) if rho is not None else None,
                "mean_our_gap": round(sum(p["our_gap"] for p in per_symbol) / n, 4),
                "mean_street_gap": round(sum(p["street_gap"] for p in per_symbol) / n, 4),
                "gate": {
                    "rho_max": GATE_RHO_MAX,
                    "median_diff_min": GATE_MEDIAN_DIFF_MIN,
                    "rho_independent": GATE_RHO_INDEPENDENT,
                    "min_sample": MIN_SAMPLE,
                    "verdict": verdict,
                },
                "by_model_version": {},
            }
            for p in per_symbol:
                result["by_model_version"].setdefault(p["model_version"], 0)
                result["by_model_version"][p["model_version"]] += 1

            if persist:
                now_ts = datetime.now(timezone.utc).isoformat()
                conn.execute(text("""
                    INSERT INTO consensus_independence
                        (run_ts, region, n_symbols, median_abs_rel_diff, pct_within_10pct,
                         pct_direction_disagree, spearman_rho, mean_our_gap, mean_street_gap,
                         gate_rho_max, gate_median_diff_min, gate_verdict, detail_json, created_at)
                    VALUES (:ts, :reg, :n, :md, :w10, :dis, :rho, :og, :sg,
                            :grho, :gmd, :verdict, :detail, :ts)
                """), {
                    "ts": now_ts, "reg": region, "n": n,
                    "md": result["median_abs_rel_diff"],
                    "w10": result["pct_within_10pct"],
                    "dis": result["pct_direction_disagree"],
                    "rho": result["spearman_rho"],
                    "og": result["mean_our_gap"], "sg": result["mean_street_gap"],
                    "grho": GATE_RHO_MAX, "gmd": GATE_MEDIAN_DIFF_MIN,
                    "verdict": verdict,
                    "detail": json.dumps({"per_symbol": per_symbol[:200]}),
                })
                conn.commit()

            result["per_symbol"] = per_symbol
            return result
    except Exception as e:
        log.exception("measure_consensus_independence failed: %s", e)
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":  # pragma: no cover
    r = measure_consensus_independence()
    r.pop("per_symbol", None)
    print(json.dumps(r, indent=2))
