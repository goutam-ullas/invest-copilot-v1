# app/evals/measurement_universe.py
"""The FIXED measurement universe — pre-registered, versioned, self-verifying.

Why this exists. The forward ledger's universe was recomputed at every anchor by
`easy_games_universe.cohort`: a $1B-15B market-cap band intersected with whatever
`company_docs` coverage existed that day, sorted by market cap and truncated at
`max_names`. That drifts four ways at once — names cross the cap band, doc coverage
grows as the backfill runs, the truncation point moves with the whole
cross-section's caps, and per-name filters drop ~50% of candidates. Worse, the band
churn is *return-correlated*: in a rising tape winners exit out of the top and
losers enter from above.

`score_forward` then pools residuals across anchors into a single Spearman. Pooling
across a drifting, attention-correlated membership confounds every cross-sectional
statistic it produces, and no amount of accrual time fixes it. `public_record`
states "the universe is fixed at the anchor date", which is true WITHIN an anchor
and was being read as if it licensed cross-anchor comparison.

So: one list, frozen in code (git history is the pre-registration — a table row can
be edited quietly), carrying a hash of its own membership so a silent change is
detectable, and sealed alongside every commitment.

Deliberately NOT the product's coverage. Product coverage follows what users hold
and must stay demand-driven; this list exists to make a measurement defensible and
is expected to include names nobody holds.
"""
from __future__ import annotations

import hashlib

# --- v1 -------------------------------------------------------------------
# Derived 2026-07-30 from prod by an explicit, reproducible rule
# (`scratchpad/probe_universe.py`), then FROZEN. 131 symbols passed the coverage
# gates; stratification and the exclusions below cut that to the list here.
#
# Inclusion rule:
#   * >= 5 DISTINCT fiscal years of FY revenue in `company_facts` with a non-null
#     `filed` — checked on distinct period_end, not row count, because the table
#     stores 2-3 vintages per period (see forward_model._fetch_concept)
#   * >= 500 daily price rows and price data within 10 days of derivation, so
#     outcomes are actually scoreable
#   * an FCF-invertible sector — banks / insurers / REITs / mortgage finance
#     abstain by design (`sector_not_fcf_invertible`), so a DCF-derived reading
#     has no defined output for them
#   * sector-stratified, at most 6 per sector, so the universe is not a
#     single-sector proxy
#
# Explicit exclusions, recorded because a pre-registration must state its own
# exceptions rather than discover them later:
#   * ETFs — SLV (iShares Silver Trust), USO (US Oil Fund). Rule-based verdicts,
#     no company fundamentals to forecast.
#   * Duplicate share classes — GOOG dropped, GOOGL retained. One issuer must not
#     occupy two cross-sectional slots.
#   * Sector "Unknown" — cannot participate in a sector-stratified design.
#
# Known and accepted composition biases, disclosed rather than hidden:
#   * survivorship — every member is listed and covered TODAY; the list cannot
#     speak to names that delisted before derivation
#   * large-cap tilt — the coverage gates favour long-established filers
#   * ADRs (BABA, CRH) file 20-F/6-K rather than 10-K/10-Q, so their evidence
#     cadence differs from domestic filers
MEASUREMENT_UNIVERSE_ID = "mu:v1"
MEASUREMENT_UNIVERSE_DERIVED_ON = "2026-07-30"

MEASUREMENT_UNIVERSE: tuple[str, ...] = (
    "AA", "AAPL", "ABBV", "ABT", "AEP", "AMD", "AMZN", "AVGO", "BABA", "BKNG",
    "CAT", "CEG", "COST", "CRH", "CVX", "DIS", "ET", "GOOGL", "HD", "ISRG",
    "JNJ", "KO", "KR", "LEU", "LLY", "LMT", "META", "MMM", "MSFT", "MU",
    "NFLX", "NVDA", "OXY", "PCG", "PEP", "PG", "RGLD", "RTX", "SO", "SYY",
    "T", "TSLA", "UBER", "UNH", "UPS", "WMT", "XOM",
)

# --- the primary readout, pre-registered ---------------------------------
# The ledger deliberately never bakes lambda, so "any blend can be scored forward
# as the regime evolves". That flexibility is also an unfixed estimator: with nine
# seat ICs reported and no correction, whichever readout looks best after the fact
# can be presented as the result. Sealing the PRIMARY readout does not remove the
# flexibility — secondary readouts stay computable — it removes the ability to
# swap the primary silently.
#
# Equal-weight 1/N across the five seats is already frozen in `ensemble_scores`
# ("it beat IC/confidence weighting out-of-sample"); this records that choice, the
# orthogonalisation, the statistic and the horizon as ONE identifier.
READOUT_RULE = "ensemble:equal_weight_5seat|orth:qv|stat:spearman|h:365d|lambda:none"


def members() -> tuple[str, ...]:
    """The frozen membership, sorted."""
    return tuple(sorted(MEASUREMENT_UNIVERSE))


def universe_sha(symbols: tuple[str, ...] | None = None) -> str:
    """SHA-256 over the sorted membership.

    Sealed with each commitment so that editing the list later is detectable:
    the id can stay "mu:v1" while the hash moves, and the mismatch is the tell.
    A new list means a new id, not a quiet edit to this one.
    """
    syms = tuple(sorted(symbols)) if symbols is not None else members()
    return hashlib.sha256("|".join(syms).encode("utf-8")).hexdigest()


def describe() -> dict:
    """Everything a reader needs to check the universe without trusting us."""
    syms = members()
    return {
        "universe_id": MEASUREMENT_UNIVERSE_ID,
        "derived_on": MEASUREMENT_UNIVERSE_DERIVED_ON,
        "n": len(syms),
        "universe_sha": universe_sha(syms),
        "readout_rule": READOUT_RULE,
        "members": list(syms),
        "excluded": {
            "etfs": ["SLV", "USO"],
            "duplicate_share_class": ["GOOG"],
            "unknown_sector": True,
            "non_fcf_invertible_sectors": ["banks", "insurance", "reits", "mortgage_finance"],
        },
        "disclosed_biases": ["survivorship", "large_cap_tilt", "adr_filing_cadence"],
    }


def is_member(symbol: str) -> bool:
    return (symbol or "").upper() in set(members())
