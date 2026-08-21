# app/evals/driver_map.py
"""Driver and layer dimensions for the book registry — the coverage instrument.

`pod_admission` answers *does this add to what we already have* (correlation,
incremental IC, deflated Sharpe). It cannot answer *what are we missing*, and the
cost of that shows up as repeated rediscovery of the same crowding: Sprint 1 built
and rejected credit-spread, breakeven-inflation and curvature books at corr_book
0.35-0.47 before recording that the rates complex was already crowded by existing
pods. A coverage readout would have predicted that before the work was done.

This module adds two dimensions, additively. It does NOT touch
`POD_ADMISSION_EVIDENCE`, whose records are frozen with provenance and must stay
byte-stable.

DESIGN NOTE — why `fit` exists
    The diagnosis in `architecture-v2-driver-layers.md` is that the stack had only
    two slots, so every idea was forced into one of them. A seven-tier taxonomy that
    every book MUST fit is the same failure in new clothes. So an assignment carries
    a `fit`: "clean" when the book harvests that driver directly, "partial" when the
    mapping is arguable, and books that genuinely sit outside the price-formation
    taxonomy are recorded as UNCLASSIFIED with a reason rather than force-fitted.
    Readouts report partial and unclassified separately; they are not failures.

See `docs/forecasting/architecture-v2-driver-layers.md` and
`track-driver-coverage-review-v1.md`.
"""
from __future__ import annotations

from typing import Any

DRIVER_TAXONOMY_VERSION = "driver-map:v1"
DRIVER_TAXONOMY_COMMITTED = "2026-08-20"

# --------------------------------------------------------------------------
# The tiers. Ordered by where they dominate, not by importance.
# --------------------------------------------------------------------------
DRIVERS: dict[str, str] = {
    "T1": "discount rate — real yields, term premium, credit spreads, ERP",
    "T2": "cash flows — nominal growth, margins, revisions",
    "T3": "liquidity and flows — central-bank balance sheet, fiscal impulse, buybacks, systematic",
    "T4": "positioning — what is already priced; sets the asymmetry of response",
    "T5": "policy — monetary, fiscal, tax, trade, institutional credibility",
    "T6": "shocks and risk premia — geopolitics, energy, credit events",
    "T7": "structural — productivity, demographics, market structure",
}

# --------------------------------------------------------------------------
# The layers. Defined by WHERE in the pipeline a driver acts.
# A thing that scales total exposure and a thing that ranks names are different
# machines and must not share a slot — that is the whole point of the split.
# --------------------------------------------------------------------------
LAYERS: dict[int, str] = {
    1: "exposure — how much risk to hold; sizing and hedging, no cross-sectional content",
    2: "composition — what to hold relative to what; cross-sectional",
    3: "claim — what is published, at which horizon, and when it is scored",
}

UNCLASSIFIED = "UNCLASSIFIED"
_FITS = ("clean", "partial")


def _a(driver: str, layer: int, fit: str, rationale: str) -> dict[str, Any]:
    return {"driver": driver, "layer": layer, "fit": fit, "rationale": rationale,
            "taxonomy_version": DRIVER_TAXONOMY_VERSION}


def _unclassified(reason: str, layer: int | None = None) -> dict[str, Any]:
    return {"driver": UNCLASSIFIED, "layer": layer, "fit": None, "rationale": reason,
            "taxonomy_version": DRIVER_TAXONOMY_VERSION}


# --------------------------------------------------------------------------
# Assignments. Every registered book gets one; unknown books fail closed.
# --------------------------------------------------------------------------
BOOK_DRIVERS: dict[str, dict[str, Any]] = {
    # --- T1: five books, which IS the finding -----------------------------
    "carry_curve": _a("T1", 1, "clean", "harvests the government term structure directly"),
    "credit_carry": _a("T1", 1, "clean", "harvests the credit spread — the T1 credit component"),
    "fx_carry": _a("T1", 1, "clean", "cross-currency short-rate differentials"),
    "macro_rotation": _a("T1", 1, "partial",
                         "rotates on macro state that is mostly rates and growth; the "
                         "expression is equity sectors, so the mapping is arguable"),
    "country_rotation": _a("T1", 1, "partial",
                           "cross-country macro/rate differentials expressed in country ETFs"),

    # --- T4 -----------------------------------------------------------------
    "cot_positioning": _a("T4", 1, "clean",
                          "fades crowded speculative extremes — a direct positioning read, "
                          "and the only clean T4 occupant in the book"),
    "futures_trend": _a("T4", 1, "partial",
                        "trend persistence is usually attributed to under-reaction and flow, "
                        "which is T3/T4 — but it is a price-derived signal, so the fit is "
                        "inferred rather than measured. Do not treat as evidence of T4 coverage"),

    # --- T6 -----------------------------------------------------------------
    "long_vol_tail_mt": _a("T6", 1, "clean",
                           "explicit convexity against shocks; hedge role, no Sharpe bar"),

    # --- T2 -----------------------------------------------------------------
    "qv_factor": _a("T2", 2, "clean",
                    "cross-sectional fundamentals. Demoted from return engine to prior and "
                    "control: alpha 0.29%/yr at t 0.30 after full cost correction"),
    "neutral_ls": _a("T2", 2, "clean", "cross-sectional equity long/short"),

    # --- outside the taxonomy ----------------------------------------------
    "merger_arb": _unclassified(
        "deal-completion risk premium. Not a price-formation driver in this taxonomy — "
        "the payoff is legal/regulatory event resolution. Recorded as unclassified rather "
        "than force-fitted; it also carries measured equity beta (hml 0.584, mkt 0.440)",
        layer=1),
}


def assignment_for(book_type: str) -> dict[str, Any] | None:
    """Assignment for one book, or None if it has never been assigned."""
    a = BOOK_DRIVERS.get(book_type)
    return dict(a) if a else None


def unassigned(book_types) -> list[str]:
    """Books with no assignment. Callers should FAIL CLOSED on a non-empty result:
    an unassigned book is invisible to the coverage readout, which would make the
    readout quietly wrong in exactly the direction that matters."""
    return sorted(b for b in book_types if b not in BOOK_DRIVERS)


def coverage(book_types, corr_matrix: dict | None = None) -> dict[str, Any]:
    """Coverage of the driver tiers by a set of books.

    `corr_matrix` is the optional pairwise pod correlation matrix as returned by
    `combined_book.analyze()["pod_corr_matrix"]`. When supplied, each occupied tier
    reports the mean |pairwise corr| among its own members — the BLOCK-STRUCTURE
    test. A tier with several members at high mutual correlation is one bet wearing
    several hats, which is the failure mode that rejected three Sprint-1 candidates.
    """
    books = sorted(set(book_types))
    miss = unassigned(books)
    known = [b for b in books if b in BOOK_DRIVERS]

    tiers: dict[str, dict[str, Any]] = {}
    for t in DRIVERS:
        members = [b for b in known if BOOK_DRIVERS[b]["driver"] == t]
        clean = [b for b in members if BOOK_DRIVERS[b]["fit"] == "clean"]
        entry: dict[str, Any] = {
            "n": len(members), "books": members,
            "n_clean": len(clean), "clean_books": clean,
            "n_partial": len(members) - len(clean),
            "occupied": bool(members),
            "occupied_cleanly": bool(clean),
        }
        entry["within_tier_mean_abs_corr"] = _within_tier_corr(members, corr_matrix)
        entry["block_structure_risk"] = (
            entry["within_tier_mean_abs_corr"] is not None
            and len(members) >= 2
            and entry["within_tier_mean_abs_corr"] >= 0.30
        )
        tiers[t] = entry

    uncl = [b for b in known if BOOK_DRIVERS[b]["driver"] == UNCLASSIFIED]
    empty = [t for t, e in tiers.items() if not e["occupied"]]
    empty_clean = [t for t, e in tiers.items() if not e["occupied_cleanly"]]
    return {
        "taxonomy_version": DRIVER_TAXONOMY_VERSION,
        "n_books": len(books),
        "unassigned": miss,
        "ok": not miss,
        "tiers": tiers,
        "empty_tiers": empty,
        "tiers_without_a_clean_occupant": empty_clean,
        "unclassified_books": uncl,
        "layers": {
            str(l): sorted(b for b in known if BOOK_DRIVERS[b]["layer"] == l)
            for l in LAYERS
        },
    }


def _within_tier_corr(members: list[str], corr_matrix: dict | None) -> float | None:
    if not corr_matrix or len(members) < 2:
        return None
    vals: list[float] = []
    for i, a in enumerate(members):
        row = corr_matrix.get(a) or {}
        for b in members[i + 1:]:
            v = row.get(b)
            if v is None:
                v = (corr_matrix.get(b) or {}).get(a)
            if v is not None:
                vals.append(abs(float(v)))
    return round(sum(vals) / len(vals), 4) if vals else None


def format_coverage(cov: dict[str, Any]) -> str:
    """Human-readable readout."""
    L = [f"driver coverage ({cov['taxonomy_version']}) — {cov['n_books']} books"]
    if cov["unassigned"]:
        L.append(f"  !! UNASSIGNED (readout is incomplete): {', '.join(cov['unassigned'])}")
    for t, d in cov["tiers"].items():
        mark = "  " if d["occupied_cleanly"] else ("~ " if d["occupied"] else "EMPTY")
        corr = d["within_tier_mean_abs_corr"]
        c = f"  within-tier |corr| {corr:.2f}" if corr is not None else ""
        flag = "  <-- BLOCK STRUCTURE: one bet, several hats" if d["block_structure_risk"] else ""
        L.append(f"  {mark} {t}  n={d['n']} (clean {d['n_clean']}){c}{flag}")
        if d["books"]:
            L.append(f"        {', '.join(d['books'])}")
        L.append(f"        {DRIVERS[t]}")
    if cov["unclassified_books"]:
        L.append(f"  UNCLASSIFIED: {', '.join(cov['unclassified_books'])}")
    L.append(f"  empty tiers: {', '.join(cov['empty_tiers']) or 'none'}")
    L.append(f"  no CLEAN occupant: {', '.join(cov['tiers_without_a_clean_occupant']) or 'none'}")
    return "\n".join(L)


def describe() -> dict[str, Any]:
    return {
        "taxonomy_version": DRIVER_TAXONOMY_VERSION,
        "committed": DRIVER_TAXONOMY_COMMITTED,
        "drivers": DRIVERS,
        "layers": LAYERS,
        "n_assigned": len(BOOK_DRIVERS),
        "fits": {f: sorted(b for b, a in BOOK_DRIVERS.items() if a["fit"] == f) for f in _FITS},
        "unclassified": sorted(b for b, a in BOOK_DRIVERS.items()
                               if a["driver"] == UNCLASSIFIED),
    }
