# app/evals/research_universe.py
"""The RESEARCH universe — what the expectations engine refreshes, versioned.

Why this exists, and why it is not just "the symbols users hold".

Three sets were supposed to describe the same companies and did not. Measured
2026-07-30 on prod: `active_coverage + recently_researched` held 44 names, users
held 133, and the sealed measurement universe `mu:v1` held 47 — but only 12 of the
47 measurement names carried a coverage tier, and 114 held names carried none. So
the forward ledger accrued cells for companies the product never rendered, and the
product rendered companies the ledger never scored. Nothing could transfer between
them. CORE below is deliberately a SUPERSET of `mu:v1` so that every measurement
cell also has a product row.

The second thing the data said. 590 users hold 4,776 positions, but only 29 symbols
are held by more than one user: 8 names sit at 529-580 holders (the demo portfolio,
recreated per demo session), 2 at 51, 19 at 2, and 104 at exactly 1. Product
visibility is therefore concentrated in ~10 names, not spread over 133 — and those
10 were being served valuations 22 days old. Refresh priority follows holder count,
which is why `showcase` is its own stratum rather than a slice of "held".

CORE is FROZEN here (git history is the pre-registration; a table row can be edited
quietly) and carries a hash of its own membership so a silent change is detectable.
The TAIL is deliberately NOT frozen: product coverage must stay demand-driven and
holdings change daily, so it is resolved at runtime by `tail_symbols(conn)`. Freezing
the tail would trade the demand-driven property for a reproducibility we do not need
there — nothing is scored cross-sectionally on the tail.
"""
from __future__ import annotations

import hashlib

RESEARCH_UNIVERSE_ID = "ru:v1"

# --- v1 -------------------------------------------------------------------
# Derived 2026-07-30 from prod by an explicit, reproducible rule, then FROZEN.
#
# CORE = (showcase ∪ mu:v1 ∪ active_coverage ∪ recently_researched) ∩ runnable
#        − hygiene exclusions
#
# "runnable" reuses mu:v1's coverage gates so a name cannot enter here and abstain
# there:
#   * >= 5 DISTINCT fiscal years of FY revenue in `company_facts` with a non-null
#     `filed`, counted on distinct period_end because the table stores 2-3 vintages
#     per period (see forward_model._fetch_concept)
#   * >= 500 daily price rows in `market_price_daily`
#   Revenue is matched across the concept set forward_model actually reads
#   (`Revenues`, `RevenueFromContractWithCustomer{Ex,In}cludingAssessedTax`,
#   `SalesRevenueNet`) — matching only "Revenues" reports AAPL as having zero
#   revenue history, which is how this list was nearly built wrong.
#
# Hygiene exclusions, recorded because a frozen list must state its own exceptions:
#   * APPL — a TYPO of AAPL sitting in one user's portfolio, with 0 price rows and
#     0 company_facts. Unrunnable by construction. Worth fixing at source.
#   * GOOG — duplicate share class; GOOGL retained (579 holders vs 1). Same rule
#     mu:v1 applies: one issuer must not occupy two slots.
#   * SQ — superseded by XYZ after the Block rename; both were present.
#
# KNOWN GAP, deliberately not hidden: TSM is held by 529 users and FAILS the
# revenue gate — it files 20-F as an ADR, so its fundamentals are not in the
# concepts read here. A top-10-visibility name that the engine cannot price is a
# real product hole, not a rounding error. It is excluded from CORE rather than
# admitted on degraded data, and it should be fixed by extending ADR concept
# coverage, not by relaxing the gate.
CORE_V1: tuple[str, ...] = (
    "AA", "AAPL", "ABBV", "ABT", "ADM", "AEP", "AFL", "AHR", "AMD", "AMZN",
    "ARM", "AVGO", "BABA", "BKNG", "CAH", "CAT", "CEG", "COST", "CPT", "CRH",
    "CRM", "CVX", "DIS", "EBAY", "ENOV", "ENVX", "ET", "GL", "GNRC", "GNW",
    "GOOGL", "HD", "INTC", "IRM", "ISRG", "JNJ", "JPM", "KO", "KR", "LEU",
    "LHX", "LLY", "LMT", "LULU", "META", "MMM", "MOG-A", "MSFT", "MU", "NFLX",
    "NVDA", "ORLY", "OXY", "PCG", "PEP", "PG", "POOL", "RBLX", "RGLD", "RTX",
    "SO", "SR", "SUI", "SYY", "T", "TSLA", "UBER", "UNH", "UPS", "VIAV",
    "WMT", "XOM",
)

# Why each name is in CORE. A name can carry several tags; refresh cadence is keyed
# off the strongest one. Tags exist so a run can be scoped cheaply ("just showcase",
# "just the measurement overlap") instead of always paying for the whole list.
SHOWCASE: frozenset[str] = frozenset({          # >= 50 holders; drives what users see
    "AAPL", "AMZN", "AVGO", "GOOGL", "JPM", "META", "MSFT", "NVDA", "TSLA",
})

EXCLUSIONS: dict[str, str] = {
    "APPL": "typo of AAPL; 0 price rows, 0 company_facts, unrunnable",
    "GOOG": "duplicate share class of GOOGL (1 holder vs 579)",
    "SQ": "superseded by XYZ after the Block ticker rename",
    "TSM": "20-F ADR filer; revenue absent from the concepts read (KNOWN GAP, 529 holders)",
}

# Refresh cadence by stratum, in days. Showcase is what 500+ demo sessions land on,
# so it carries the tightest budget; the rest exists to keep measurement and product
# describing the same companies and moves on the slower clock.
CADENCE_DAYS: dict[str, int] = {"showcase": 7, "core": 30, "tail": 90}


def members() -> tuple[str, ...]:
    """The frozen CORE list."""
    return CORE_V1


def showcase() -> tuple[str, ...]:
    """The highest-visibility subset, in CORE order so runs are reproducible."""
    return tuple(s for s in CORE_V1 if s in SHOWCASE)


def measurement_overlap() -> tuple[str, ...]:
    """CORE ∩ mu:v1 — the names where a product row and a ledger cell coexist.

    Imported lazily so this module stays importable if the measurement universe is
    ever versioned separately.
    """
    from .measurement_universe import members as mu_members
    mu = set(mu_members())
    return tuple(s for s in CORE_V1 if s in mu)


def universe_sha() -> str:
    """Hash of membership, so a silent edit to the list is detectable.

    Covers the sorted CORE only. Tags and cadence are metadata about how the list is
    USED; membership is what a cross-sectional statistic depends on.
    """
    return hashlib.sha256("|".join(sorted(CORE_V1)).encode()).hexdigest()


def tail_symbols(conn) -> tuple[str, ...]:
    """Held names outside CORE, resolved at RUNTIME — deliberately not frozen.

    Product coverage follows what users actually hold, and holdings change daily.
    Returns () rather than raising if the query fails: a refresh run must degrade to
    "core only" rather than abort, since the core is the part with a freshness SLA.
    """
    from sqlalchemy import text
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM portfolio_positions "
            "WHERE symbol IS NOT NULL"
        )).fetchall()
    except Exception:
        return ()
    core = set(CORE_V1)
    return tuple(sorted(
        r[0] for r in rows if r[0] and r[0] not in core and r[0] not in EXCLUSIONS
    ))


def describe() -> dict:
    """Self-describing record, sealed alongside a run so the list is auditable."""
    return {
        "universe_id": RESEARCH_UNIVERSE_ID,
        "n_core": len(CORE_V1),
        "sha": universe_sha(),
        "derived": "2026-07-30",
        "strata": {
            "showcase": len(SHOWCASE),
            "core": len(CORE_V1),
            "measurement_overlap": len(measurement_overlap()),
        },
        "cadence_days": dict(CADENCE_DAYS),
        "exclusions": dict(EXCLUSIONS),
        "inclusion_rule": (
            "(showcase>=50 holders ∪ mu:v1 ∪ active_coverage ∪ recently_researched) "
            "∩ (>=5 distinct FY revenue years with filed, >=500 daily price rows) "
            "− hygiene exclusions"
        ),
        "disclosed_biases": [
            "survivorship — every member is listed and covered TODAY",
            "large-cap tilt — the coverage gates favour long-established filers",
            "demo-portfolio weighting — showcase reflects the sample portfolio "
            "recreated per demo session, not organic user demand",
            "US-listed only — HSBA.L and other non-US lines cannot be priced by a "
            "region='us' pipeline",
            "ADR gap — 20-F filers (TSM) fail the revenue gate and are absent",
        ],
    }
