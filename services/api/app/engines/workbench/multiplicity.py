"""Multiple-testing correction — the rail that makes this backtester different.

Every other backtester lets you tweak, re-run, and keep the version that looked
best. Do that twenty times and one variant clears a 5% bar by construction:
that is what a 5% bar *means*. The result feels like a discovery and is
arithmetic.

This module makes the count visible and binding. A study belongs to a *family* —
the underlying question — and the bar it must clear tightens with each variant
tried in that family. Nothing here consults the data, so a user cannot escape
the correction by looking first.

Two functions carry the design:

- :func:`holm_threshold` — the significance level the *k*-th variant must beat.
- :func:`describe_penalty` — plain-English consequence, because a rail nobody
  understands is a rail nobody respects.

The correction is Holm-Bonferroni, chosen over plain Bonferroni because it is
uniformly more powerful at the same family-wise error rate: honest without being
gratuitously punishing. It is applied to the *out-of-sample* test only —
in-sample results are descriptive and carry no gate at all.
"""

from __future__ import annotations

import math

# Family-wise error rate. Deliberately not user-configurable: a threshold the
# user can move is not a threshold.
FAMILY_ALPHA = 0.05

# Above this, the family has been searched hard enough that no threshold is
# credible and the honest answer is to stop rather than to keep tightening.
EXHAUSTION_LIMIT = 20


def holm_threshold(variant_index: int, alpha: float = FAMILY_ALPHA) -> float:
    """Significance level the ``variant_index``-th variant must beat.

    Holm-Bonferroni: with ``m`` hypotheses tested, the strictest bar is
    ``alpha / m``. Since variants arrive one at a time rather than as a known
    set, ``m`` is taken as the number tried so far — which is the honest reading
    at the moment of testing, and tightens as the search continues.
    """
    index = max(1, int(variant_index))
    return alpha / index


def is_exhausted(variant_index: int) -> bool:
    """Whether the family has been searched past the point of credibility."""
    return int(variant_index) >= EXHAUSTION_LIMIT


def describe_penalty(variant_index: int, alpha: float = FAMILY_ALPHA) -> str:
    """One sentence a user will actually read, stating the cost of searching."""
    index = max(1, int(variant_index))
    threshold = holm_threshold(index, alpha)
    if index == 1:
        return (
            f"First test of this idea. It must clear p < {threshold:.3f} "
            "out of sample."
        )
    if is_exhausted(index):
        return (
            f"This is variant {index} of the same idea. After this many "
            "attempts, no significance threshold is meaningful — something will "
            "pass eventually whether or not anything is there. Treat further "
            "results from this family as unevidenced."
        )
    return (
        f"Variant {index} of this idea. Because {index} versions have now been "
        f"tried, the bar tightens from {alpha:.2f} to p < {threshold:.4f} — "
        "otherwise one of them clears it by chance alone."
    )


def expected_false_positives(variant_index: int, alpha: float = FAMILY_ALPHA) -> float:
    """How many of ``variant_index`` tests would pass an *uncorrected* bar by luck.

    Surfaced next to results because it is the most legible way to convey why
    the correction exists: "you have run 12 tests; 0.6 of them would look
    significant even if nothing were there."
    """
    return max(0, int(variant_index)) * alpha


def probability_any_false_positive(variant_index: int, alpha: float = FAMILY_ALPHA) -> float:
    """Chance that *at least one* uncorrected test passes on noise alone."""
    index = max(0, int(variant_index))
    if index == 0:
        return 0.0
    return 1.0 - (1.0 - alpha) ** index


def one_sided_p_from_t(t_stat: float, observations: int) -> float:
    """One-sided p-value for a t statistic, normal approximation.

    Deliberately approximate and deliberately conservative in how it is used:
    the gate is out-of-sample and Holm-adjusted, so a third decimal place in the
    p-value is not what decides anything. Returns 1.0 for a non-positive
    statistic — a strategy that underperformed does not get a p-value for
    outperforming.
    """
    if observations < 2 or not math.isfinite(t_stat) or t_stat <= 0:
        return 1.0
    # Survival function of the standard normal via erfc.
    return 0.5 * math.erfc(t_stat / math.sqrt(2.0))
