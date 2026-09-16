# app/evals/research_universe.py
"""The RESEARCH universe — what the expectations engine refreshes, versioned.

ru:v2 is REPRESENTATIVE by construction. ru:v1 was holdings-weighted and that was
built on a miscount; both are kept below so the correction is legible.

--- why v1 was wrong -------------------------------------------------------
v1 read `count(DISTINCT user_id) FROM portfolio_positions` as a user count and got
590, with AAPL/NVDA/GOOGL "held by ~579 users". They are not users. `app_users` has
582 rows of which exactly **6 carry an email**; the other 576 are demo sessions,
created per visit. `app_users.is_demo` was **False on all 582 rows**, so the column
that exists to separate them was never set and nothing in the schema distinguished a
demo session from a customer.

(FIXED 2026-07-30 — `is_demo` is now written at demo-session creation and on the
`/auth/me` touch path, and migration `v20260730_0233` backfilled the 574 historical
rows that carry structural demo evidence. `app.core.demo_users` is the shared read
side. v2's membership is unchanged: it was derived from the same cohort, just
identified by a heuristic instead of the flag.)

Real holdings are 5 email-bearing accounts, 85 positions, 68 symbols — mostly one
seeded sample portfolio. Weighting a research universe by that weights it by a
single portfolio and calls the result demand.

--- what v2 does instead ---------------------------------------------------
Stratifies over the RUNNABLE POOL on the axes that decide whether a cross-sectional
read generalises — sector, size, style — and forces in only what must be present:
  * mu:v1 (47/47) so every measurement cell also has a product row. Before this,
    only 12 of 47 measurement names carried any coverage, so the forward ledger
    scored companies the product never rendered and vice versa.
  * the demo portfolio (9 live names) because it is the product's front door:
    every demo session renders it, and it was serving stale or degraded reads.
  * holdings of the 5 real accounts (52 runnable).
Then fills to ~120 with a per-sector quota proportional to the pool's own sector
shares, picking evenly along a value-minus-growth axis inside each sector so the
selection spans styles rather than clustering on whatever the screener ranks top.

Derivation: `scratchpad/build_ru2.py`, deterministic given the pool.

CORE is FROZEN here (git history is the pre-registration; a table row can be edited
quietly) and carries a hash of its own membership so a silent change is detectable.
The TAIL is deliberately NOT frozen: product coverage must stay demand-driven and
holdings change daily, so it is resolved at runtime by `tail_symbols(conn)`. Freezing
the tail would trade the demand-driven property for a reproducibility we do not need
there — nothing is scored cross-sectionally on the tail.
"""
from __future__ import annotations

import hashlib

RESEARCH_UNIVERSE_ID = "ru:v2"

# --- v2 (ACTIVE) ----------------------------------------------------------
# Derived 2026-07-30 from prod, deterministic given the pool, then FROZEN.
#
# CORE_V2 = forced ∪ stratified_fill, over the RUNNABLE pool (476 names)
#   forced         = (mu:v1 ∪ demo_portfolio ∪ real_account_holdings) ∩ runnable
#   stratified_fill= per-sector quota ∝ the pool's own sector shares; within a
#                    sector, candidates sorted on (score_value − score_growth) and
#                    sampled at even intervals, so the selection spans the style
#                    spectrum instead of clustering on the screener's top ranks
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
#   revenue history, which is how this list was nearly built inside out.
#
#   Two ways this gate differs from what the engine actually gets, recorded
#   2026-07-30 so the difference is not rediscovered:
#     * the gate ORs the concept set; `forward_model._fetch_concept` is
#       FIRST-MATCH-WINS on one concept, so the gate can overcount. AEM counts 10
#       FY years across the set while the engine returns 3 from the first matching
#       tag alone. No CORE member is affected (all match on a single tag), but a
#       future addition must be checked against `_fetch_concept`, not the OR.
#     * `_fetch_concept` filters `unit IN ('USD','shares','pure')`. A gate query
#       without the unit filter overstates coverage for foreign filers reporting in
#       local currency (BABA tags `Revenues` for 14 FY years in CNY, 12 in USD).
#
# MEASURED representativeness vs the pool (the claim, checked rather than asserted):
#   sector shares    within 0-2pp on all 11 sectors
#   value  z-score   pool p25/med/p75 −0.54/−0.17/+0.36  vs  sel −0.53/−0.20/+0.30
#   growth z-score   pool −0.68/−0.02/+0.64              vs  sel −0.56/+0.10/+0.81
#   quality z-score  pool −0.58/+0.00/+0.39              vs  sel −0.69/−0.03/+0.58
#   cap tier         DEVIATES: mega 29% of the selection vs 12% of the pool. The
#                    forced inclusions are mega-heavy and were not going to be
#                    dropped, so this skew is accepted and disclosed, not hidden.
#
# Hygiene exclusions, recorded because a frozen list must state its own exceptions:
#   * APPL — a TYPO of AAPL, 0 price rows and 0 company_facts. Unrunnable.
#   * GOOG — duplicate share class; GOOGL retained. One issuer, one slot (mu:v1's
#     rule). GOOG appears in exactly one portfolio, GOOGL in the demo portfolio.
#   * SQ — superseded by XYZ after the Block rename; both were present.
#
# Former TSM gap, deliberately kept in the provenance: TSM sits in the demo
# portfolio and historically failed the revenue gate because `company_facts` was
# truncated, not a concept-mapping gap. The DCF extractor now falls back to FMP
# Ultimate's standardized statements when a symbol has partial facts but no
# usable revenue series, so TSM is part of the live showcase again.
#
# The CAUSE was mis-stated here until 2026-07-30. This note used to read "its
# fundamentals are not in the concepts read here … fix by extending ADR concept
# coverage". That is wrong and it cost an investigation. Measured on prod:
#   * `company_facts` holds 45 rows for TSM under exactly TWO concepts, `Assets`
#     and `Cash`. There is NO revenue row under any concept name, us-gaap or
#     ifrs-full. There is nothing to alias to.
#   * SEC's companyfacts payload for CIK 0001046179 holds 334 `ifrs-full`
#     concepts, including `Revenue` in both TWD and USD.
#   * Re-running the CURRENT deployed extractor against that live payload yields
#     3,346 rows across 379 (concept, unit) pairs. The code is not the limitation;
#     the stored rows are a truncated ingest.
# So the blocker is an INGEST gap. The unblock is a facts re-ingest, not a mapping
# change. (The IFRS tier-3 concepts added to `forward_model._CONCEPT_MAP` on the
# same day are a real fix for 15 OTHER symbols — none of them in CORE — but they
# do nothing for TSM.)
#
# Settle this BEFORE admitting TSM on a re-ingest, so it is not decided by
# accident: the re-ingest would land exactly 5 distinct USD FY revenue years
# (2020-2024), the bare minimum, and those USD values are per-filing convenience
# translations, each 20-F translating at its own spot rate. A series assembled
# across those vintages mixes FX rates and conflates currency moves with revenue
# growth. Passing the gate is NOT the same as being priceable. The clean answer is
# TWD revenue plus an explicit FX conversion, which `_fetch_concept`'s deliberate
# USD-only filter does not currently allow.
CORE_V2: tuple[str, ...] = (
    "AA", "AAL", "AAPL", "ABBNY", "ABBV", "ABNB", "ABT", "ACA", "ADBE", "AEP",
    "ALNY", "AMAT", "AMD", "AMZN", "APP", "APTV", "ARES", "ARM", "ASML", "AVGO",
    "AXP", "BABA", "BIIB", "BKNG", "BRK-B", "BSX", "BWXT", "CAT", "CDE", "CEG",
    "CF", "CLSK", "CMI", "COST", "CPT", "CRH", "CRM", "CTSH", "CVX", "DASH",
    "DIS", "EBAY", "EMR", "ENVX", "EOG", "EQIX", "ET", "EW", "FRSH", "FSLR",
    "FTAI", "FUTU", "GCT", "GE", "GOOGL", "GWW", "HD", "HUT", "INTC", "ISRG",
    "JNJ", "JOBY", "JPM", "KO", "KR", "LAMR", "LEU", "LHX", "LI", "LIN",
    "LLY", "LMT", "MCO", "MDT", "MET", "META", "MMM", "MSCI", "MSFT", "MU",
    "NFLX", "NKE", "NOC", "NOW", "NVDA", "NVR", "OKTA", "OXY", "PANW", "PCG",
    "PEP", "PG", "PGR", "PRCT", "QCOM", "RBLX", "RGLD", "RIOT", "RTX", "RUN",
    "SE", "SHOP", "SMR", "SO", "SONO", "SPG", "SPGI", "SYY", "T", "TOST",
    "TRV", "TSLA", "UBER", "UNH", "UPS", "VEEV", "WELL", "WMT", "XOM", "XPEV",
    "XYZ", "YUM",
)

# SUPERSEDED by CORE_V2 — kept because a frozen list that is quietly rewritten was
# never frozen. v1 was holdings-weighted on a user count that was really a count of
# demo sessions (see module docstring). Not used by any accessor; retained for
# provenance and so a run sealed against ru:v1 stays interpretable.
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

# The demo portfolio: what EVERY demo session renders, so it is the product's front
# door regardless of how few real accounts exist. Named `SHOWCASE` rather than
# "most held" because the holder count behind it is demo sessions, not demand.
SHOWCASE: frozenset[str] = frozenset({
    "AAPL", "AMZN", "AVGO", "GOOGL", "META", "MSFT", "NVDA", "TSM", "UBER",
})

EXCLUSIONS: dict[str, str] = {
    "APPL": "typo of AAPL; 0 price rows, 0 company_facts, unrunnable",
    "GOOG": "duplicate share class of GOOGL; one issuer must not occupy two slots",
    "SQ": "superseded by XYZ after the Block ticker rename",
}

# Symbols whose `company_facts` copy is truncated the same way TSM's is: a handful
# of concepts where SEC's payload carries hundreds. Recorded so the next coverage
# audit reads this instead of re-deriving it, and so a re-ingest can be scoped in
# one pass. None are in CORE — they are listed because the ingest gap is the shared
# cause, and because "22 of 2,172 symbols" is the size of the problem.
# CORE names the expectations engine can NEVER price, measured 2026-07-31 by
# running `expectations_inversion._sector_not_invertible` over every CORE member.
#
# This is a gap in THIS module's stated rule, not in the engine. The v2 header
# claims "runnable" reuses mu:v1's coverage gates "so a name cannot enter here and
# abstain there" — but mu:v1's rule has THREE clauses and only two were implemented
# here: revenue-years and price-rows. The third, "an FCF-invertible sector — banks /
# insurers / REITs / mortgage finance abstain by design", was quoted in the docstring
# and never applied. A refresh over CORE therefore spends on 19 names that abstain
# every time, which is how it was found.
#
# They are deliberately KEPT in CORE. A representative universe should not drop
# Financial Services and Real Estate entirely because one engine cannot price them —
# the Lead Analyst path serves these names via forward-P/E + peer + consensus, so
# they are covered, just not by the XE inversion. What was wrong was leaving the
# fact unstated, so an XE coverage count of 103/122 would read as a failure rather
# than as the ceiling.
XE_NOT_INVERTIBLE: tuple[str, ...] = (
    "ARES", "AXP", "BRK-B", "CLSK", "CPT", "EQIX", "FUTU", "HUT", "JPM",
    "LAMR", "MCO", "MET", "MSCI", "PGR", "RIOT", "SPG", "SPGI", "TRV", "WELL",
)


def xe_coverable() -> tuple[str, ...]:
    """CORE minus the names the FCF inversion structurally cannot price.

    The denominator for any XE coverage or refresh figure. Using CORE itself
    understates coverage by 15.6% and budgets ~$1.90 per sweep for guaranteed
    abstentions.
    """
    skip = set(XE_NOT_INVERTIBLE)
    return tuple(s for s in CORE_V2 if s not in skip)


INGEST_STARVED_ADRS: tuple[str, ...] = (
    "ARGX", "AZ", "BHP", "BP", "BTI", "CCJ", "CNQ", "CVE", "DEO", "GRAB",
    "GSK", "KGC", "NOK", "NU", "NVS", "PAAS", "RIO", "SAP", "SHEL", "SPOT",
    "TSM", "WPM",
)

# Refresh cadence by stratum, in days. Showcase is the demo portfolio — the surface
# every demo session renders — so it carries the tightest budget; the rest exists to
# keep measurement and product describing the same companies, on a slower clock.
CADENCE_DAYS: dict[str, int] = {"showcase": 7, "core": 30, "tail": 90}


def members() -> tuple[str, ...]:
    """The frozen CORE list (v2)."""
    return CORE_V2


def showcase() -> tuple[str, ...]:
    """The demo portfolio, in CORE order so runs are reproducible."""
    core = [s for s in CORE_V2 if s in SHOWCASE]
    extras = sorted(s for s in SHOWCASE if s not in set(core))
    return tuple([*core, *extras])


def measurement_overlap() -> tuple[str, ...]:
    """CORE ∩ mu:v1 — the names where a product row and a ledger cell coexist.

    Imported lazily so this module stays importable if the measurement universe is
    ever versioned separately.
    """
    from .measurement_universe import members as mu_members
    mu = set(mu_members())
    return tuple(s for s in CORE_V2 if s in mu)


def universe_sha() -> str:
    """Hash of membership, so a silent edit to the list is detectable.

    Covers the sorted CORE only. Tags and cadence are metadata about how the list is
    USED; membership is what a cross-sectional statistic depends on.
    """
    return hashlib.sha256("|".join(sorted(CORE_V2)).encode()).hexdigest()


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
    core = set(CORE_V2)
    return tuple(sorted(
        r[0] for r in rows if r[0] and r[0] not in core and r[0] not in EXCLUSIONS
    ))


def describe() -> dict:
    """Self-describing record, sealed alongside a run so the list is auditable."""
    return {
        "universe_id": RESEARCH_UNIVERSE_ID,
        "n_core": len(CORE_V2),
        "sha": universe_sha(),
        "derived": "2026-07-30",
        "strata": {
            "showcase": len(SHOWCASE),
            "core": len(CORE_V2),
            "measurement_overlap": len(measurement_overlap()),
        },
        "cadence_days": dict(CADENCE_DAYS),
        "exclusions": dict(EXCLUSIONS),
        "inclusion_rule": (
            "forced((mu:v1 ∪ demo_portfolio ∪ real_account_holdings) ∩ runnable) "
            "∪ stratified_fill(per-sector quota ∝ pool sector shares, sampled "
            "evenly along score_value−score_growth) ; runnable = >=5 distinct FY "
            "revenue years with filed AND >=500 daily price rows ; − hygiene exclusions"
        ),
        "disclosed_biases": [
            "mega-cap skew — 29% of the selection vs 12% of the pool, because the "
            "forced inclusions (mu:v1, demo portfolio) are mega-heavy",
            "small-caps barely present — the runnable pool itself holds only 8 "
            "names under $2B, so this universe cannot speak to small caps",
            "survivorship — every member is listed and covered TODAY",
            "coverage-pool inheritance — representative OF THE 476 RUNNABLE NAMES, "
            "not of the investable market; the pool's own gaps are inherited",
            "US-heavy frozen core — CORE was derived from a historical US-priced "
            "runnable pool; international symbols can enter live/demo reads through "
            "FMP-backed coverage, but CORE itself is not a global benchmark",
            "ADR ingest gap — TSM remains outside frozen CORE because stored "
            "company_facts are truncated; the live showcase path is repaired by "
            "FMP statements, and other truncated ADRs need the same fallback or "
            "re-ingest treatment before promotion",
            "style axis is screener-derived — stratification uses score_value and "
            "score_growth, so it inherits whatever those definitions encode",
        ],
    }
