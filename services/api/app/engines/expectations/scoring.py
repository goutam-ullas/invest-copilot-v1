# app/engines/expectations/scoring.py
"""Pure proper-scoring math for the forecast ledger. No DB, no I/O.

Every published forecast object maps 1:1 to a scoring rule:

  price_quantiles       → pinball loss (mean over quantiles), quantile-CRPS,
                          P10–P90 coverage hit
  rel_return_quintiles  → ranked probability score (RPS)
  event_prob            → Brier score
  fundamental_path      → pinball loss per resolved quarter
  trigger               → Brier on fired/expired

Conventions:
  - Quantile dicts use keys "p10"/"p50"/"p90" (any "pNN" key is accepted).
  - Losses on prices are normalized by a scale (spot at publish) so they are
    comparable across symbols; callers pass scale=None to skip normalization.
  - All functions return None when the inputs cannot be scored — they never
    raise.
"""
from __future__ import annotations

from bisect import bisect_right

# z-score for the 10th/90th percentile of a standard normal
Z_10_90 = 1.2815515655446004

# Default quintile breakpoints on benchmark-relative (excess) return.
# Versioned constant — changing it invalidates cross-run comparability,
# so bump the baseline model_version strings if it ever changes.
DEFAULT_QUINTILE_BREAKPOINTS = [-0.10, -0.03, 0.03, 0.10]


def parse_quantiles(quantiles: dict | None) -> list[tuple[float, float]]:
    """Parse a {"p10": x, ...} dict into sorted [(level, value)] pairs."""
    out: list[tuple[float, float]] = []
    if not isinstance(quantiles, dict):
        return out
    for k, v in quantiles.items():
        ks = str(k).strip().lower()
        if not ks.startswith("p"):
            continue
        try:
            level = float(ks[1:]) / 100.0
            val = float(v)
        except (TypeError, ValueError):
            continue
        if 0.0 < level < 1.0:
            out.append((level, val))
    out.sort()
    return out


def pinball_loss(realized: float, quantiles: dict | None, scale: float | None = None) -> float | None:
    """Mean pinball (quantile) loss over the provided quantiles.

    L_q(y, f) = max(q*(y-f), (q-1)*(y-f)). Lower is better.
    """
    pairs = parse_quantiles(quantiles)
    if not pairs or realized is None:
        return None
    try:
        y = float(realized)
    except (TypeError, ValueError):
        return None
    losses = []
    for q, f in pairs:
        diff = y - f
        losses.append(max(q * diff, (q - 1.0) * diff))
    loss = sum(losses) / len(losses)
    if scale is not None and scale > 0:
        loss = loss / float(scale)
    return loss


def crps_from_quantiles(realized: float, quantiles: dict | None, scale: float | None = None) -> float | None:
    """Quantile-approximated CRPS = 2 × mean pinball loss.

    Standard approximation when only a finite quantile set is published
    (exact in the limit of dense quantiles).
    """
    pb = pinball_loss(realized, quantiles, scale=scale)
    return None if pb is None else 2.0 * pb


def coverage_hit(realized: float, quantiles: dict | None,
                 lo_level: float = 0.10, hi_level: float = 0.90) -> float | None:
    """1.0 if realized landed inside the [lo, hi] interval, else 0.0.

    Requires both quantile levels to be present (within a small tolerance).
    """
    pairs = parse_quantiles(quantiles)
    if not pairs or realized is None:
        return None
    lo = hi = None
    for level, val in pairs:
        if abs(level - lo_level) < 1e-6:
            lo = val
        if abs(level - hi_level) < 1e-6:
            hi = val
    if lo is None or hi is None:
        return None
    try:
        y = float(realized)
    except (TypeError, ValueError):
        return None
    return 1.0 if (lo <= y <= hi) else 0.0


def quintile_index(excess_return: float, breakpoints: list[float] | None = None) -> int:
    """Bucket an excess return into 0..K using ascending breakpoints."""
    bps = breakpoints if breakpoints else DEFAULT_QUINTILE_BREAKPOINTS
    return bisect_right(sorted(bps), float(excess_return))


def rps(probs: list[float], outcome_idx: int) -> float | None:
    """Ranked probability score for an ordinal categorical forecast.

    RPS = Σ_k (CumF_k − CumO_k)² / (K−1). Lower is better; 0 is perfect.
    """
    if not probs or len(probs) < 2:
        return None
    k = len(probs)
    if not (0 <= outcome_idx < k):
        return None
    total = float(sum(probs))
    if total <= 0:
        return None
    p = [float(x) / total for x in probs]
    cum_f = 0.0
    cum_o = 0.0
    score = 0.0
    for i in range(k):
        cum_f += p[i]
        cum_o += 1.0 if i == outcome_idx else 0.0
        score += (cum_f - cum_o) ** 2
    return score / (k - 1)


def brier(p: float, outcome: bool) -> float | None:
    """Brier score for a single binary probability. Lower is better."""
    try:
        pf = float(p)
    except (TypeError, ValueError):
        return None
    if not (0.0 <= pf <= 1.0):
        return None
    return (pf - (1.0 if outcome else 0.0)) ** 2


def normal_quantiles(mu: float, sigma: float) -> dict[str, float]:
    """p10/p50/p90 of a normal(mu, sigma) — used by the analytic baselines."""
    s = max(0.0, float(sigma))
    return {
        "p10": float(mu) - Z_10_90 * s,
        "p50": float(mu),
        "p90": float(mu) + Z_10_90 * s,
    }


def event_outcome(event: dict, realized_return: float) -> bool | None:
    """Resolve a typed event definition against a realized return.

    Supported kinds (thresholds are simple returns vs spot at publish):
      return_above:  realized > threshold
      return_below:  realized < threshold
      return_within: lo <= realized <= hi
    """
    kind = str(event.get("kind") or "").strip().lower()
    try:
        if kind == "return_above":
            return float(realized_return) > float(event["threshold"])
        if kind == "return_below":
            return float(realized_return) < float(event["threshold"])
        if kind == "return_within":
            return float(event["lo"]) <= float(realized_return) <= float(event["hi"])
    except (KeyError, TypeError, ValueError):
        return None
    return None
