"""A diagnosis of a portfolio someone can type from memory.

The Portfolio tab already diagnoses a book properly — health, exposure, risk,
findings. It needs the book first, which means a broker connection or a CSV,
which is the highest-friction thing we ask anyone to do and we ask it before
we have shown them anything.

Most of what makes someone uneasy does not need that much precision. "Roughly
a third of this is one chip company, and nearly all of it is American" is
visible from five tickers and rough weights, typed in twenty seconds, by
someone who is not sure they trust us yet.

So this computes the part a sketch can support and is explicit about the part
it cannot. It is deterministic — classification data already in the warehouse,
no model calls — which is what lets it be served to a stranger.

**Descriptive, never advisory.** Every string this module produces is a fact
about arithmetic ("NVDA is 29% of this") or a question ("would you buy it at
this weight today?"). Nothing ranks, proposes, or tells anyone what to do; the
perimeter scanner enforces that at the route, and the phrasing here is built to
pass it honestly rather than to sneak past it.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

ENGINE_VERSION = "sketch_diagnosis:v1"

MIN_HOLDINGS = 2
MAX_HOLDINGS = 12

# Thresholds at which a share of the book is worth naming. These are
# descriptive bands, not limits — nothing here says a number is wrong, only
# that it is large enough that someone probably meant to choose it.
NAMEABLE = {
    "position": 0.20,     # one holding
    "sector": 0.40,       # one sector
    "country": 0.80,      # one country
    "asset_class": 0.90,  # one asset class
}

# Bands, borrowed from the plan engine so a sketch and a real book describe
# concentration the same way.
BANDS = (
    (0.50, "over_half", "One holding is more than half of this."),
    (0.25, "quarter_to_half", "One holding is between a quarter and a half."),
    (0.10, "tenth_to_quarter", "The largest holding is between a tenth and a quarter."),
    (0.0, "under_tenth", "No holding is more than a tenth."),
)

# What five rows genuinely cannot tell you. Stated up front rather than
# discovered later, because a sketch that quietly poses as a full diagnosis is
# worse than no diagnosis.
CANNOT_SAY = [
    "Volatility, drawdown and correlation need price history for the actual "
    "weights you hold, not rounded ones.",
    "Anything tax-aware needs purchase dates and prices.",
    "A number you typed from memory is a number you typed from memory.",
]


def _normalise(rows: list[dict]) -> tuple[list[dict], float]:
    """Clean the input and rescale to 1.0. Returns (rows, raw_total)."""
    cleaned = []
    for row in rows or []:
        symbol = str(row.get("symbol") or "").strip().upper()
        try:
            weight = float(row.get("weight") or 0.0)
        except (TypeError, ValueError):
            continue
        if not symbol or weight <= 0:
            continue
        cleaned.append({"symbol": symbol, "weight": weight})

    # Fold duplicates rather than reporting the same ticker twice.
    folded: dict[str, float] = {}
    for row in cleaned:
        folded[row["symbol"]] = folded.get(row["symbol"], 0.0) + row["weight"]

    raw_total = sum(folded.values())
    if raw_total <= 0:
        return [], 0.0
    # Percentages or fractions both work — people type either.
    return (
        [{"symbol": s, "weight": w / raw_total} for s, w in
         sorted(folded.items(), key=lambda kv: -kv[1])],
        raw_total,
    )


def _band(largest_weight: float) -> tuple[str, str]:
    for floor, key, note in BANDS:
        if largest_weight >= floor:
            return key, note
    return BANDS[-1][1], BANDS[-1][2]


def _group(rows: list[dict], attr: dict, key: str) -> dict:
    """Sum weights by an enrichment attribute, skipping unknowns."""
    out: dict[str, float] = {}
    for row in rows:
        value = (attr.get(row["symbol"]) or {}).get(key)
        if not value or str(value).lower() in ("unknown", "none"):
            continue
        out[str(value)] = out.get(str(value), 0.0) + row["weight"]
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _standouts(rows: list[dict], by_sector: dict, by_country: dict,
               by_class: dict, placed_share: float = 1.0) -> list[dict]:
    """The two or three things a person would actually want pointed out.

    Ordered by how much of the book each concerns, so the largest fact leads
    rather than whichever check happened to run first.
    """
    found: list[dict] = []

    top = rows[0] if rows else None
    if top and top["weight"] >= NAMEABLE["position"]:
        found.append({
            "kind": "position",
            "share": top["weight"],
            "subject": top["symbol"],
            "fact": f"{top['symbol']} is {top['weight'] * 100:.0f}% of this.",
        })

    for label, share in list(by_sector.items())[:1]:
        if share >= NAMEABLE["sector"]:
            found.append({
                "kind": "sector", "share": share, "subject": label,
                "fact": f"{share * 100:.0f}% of this sits in {label}.",
            })

    for label, share in list(by_country.items())[:1]:
        if share >= NAMEABLE["country"]:
            found.append({
                "kind": "country", "share": share, "subject": label,
                "fact": f"{share * 100:.0f}% of this is in one country — {label}.",
            })

    for label, share in list(by_class.items())[:1]:
        # Only claim "there is nothing else in here" when everything was
        # actually placed. With part of the book unclassified we do not know
        # what it is, and saying otherwise asserts data we do not have — which
        # is how a 90%-equity sketch reported 100%.
        if (share >= NAMEABLE["asset_class"] and label == "global_equity"
                and placed_share >= 0.999):
            found.append({
                "kind": "asset_class", "share": share, "subject": label,
                "fact": f"{share * 100:.0f}% of this is equity. There is nothing "
                        "here that behaves differently when equity falls.",
            })

    # Rank by how specific the fact is, not by how big the number is. A single
    # position is the most actionable thing on the list; "all of this is equity"
    # is the least, because it is true of almost every retail portfolio and
    # points at no particular decision. Sorting on share alone buried the useful
    # fact under the obvious one.
    specificity = {"position": 0, "sector": 1, "country": 2, "asset_class": 3}
    found.sort(key=lambda f: (specificity.get(f["kind"], 9), -f["share"]))
    return found[:3]


def _first_question(standouts: list[dict]) -> dict | None:
    """One question, not a list.

    A list of eight findings is a homework assignment and gets closed. One
    question about the largest fact is answerable in a minute, which is the
    only thing that turns a visitor into someone who has decided something.

    Every branch is phrased as a question the reader answers. None of them
    contains a preference about what the answer should be.
    """
    if not standouts:
        return None
    lead = standouts[0]

    if lead["kind"] == "position":
        return {
            "about": lead["subject"],
            "question": (
                f"Would you buy {lead['subject']} at this weight today?"
            ),
            "why_this_one": (
                "It is a different question from whether you would hold it, and "
                "it is the one a position this size actually turns on. Holding "
                "is a decision you make again every day, whether or not you "
                "notice making it."
            ),
        }
    if lead["kind"] == "sector":
        return {
            "about": lead["subject"],
            "question": (
                f"If {lead['subject']} had a bad two years, how much of this "
                "would you still want to be holding?"
            ),
            "why_this_one": (
                "Names in one sector tend to fall together, so this is closer "
                "to one position than to several."
            ),
        }
    if lead["kind"] == "country":
        return {
            "about": lead["subject"],
            "question": (
                f"Was being {lead['share'] * 100:.0f}% in {lead['subject']} "
                "something you chose, or something that happened?"
            ),
            "why_this_one": (
                "Either answer is fine. The difference is whether it is a "
                "position or an accident, and only you can say which."
            ),
        }
    return {
        "about": "the shape",
        "question": (
            "What in here is supposed to hold up when equities do not?"
        ),
        "why_this_one": (
            "Worth being able to answer before it is tested rather than during."
        ),
    }


def diagnose_sketch(holdings: list[dict]) -> dict:
    """Diagnose a hand-typed sketch of a portfolio.

    `holdings` is [{"symbol": "NVDA", "weight": 30}, ...]; weights may be
    percentages or fractions and are rescaled either way.

    Always returns {"ok": bool, ...} and never raises.
    """
    try:
        rows, raw_total = _normalise(holdings)
        if len(rows) < MIN_HOLDINGS:
            return {
                "ok": False, "error": "too_few_holdings",
                "detail": (
                    f"Give at least {MIN_HOLDINGS} holdings with rough weights. "
                    "Nothing about a single position needs this screen."
                ),
            }
        if len(rows) > MAX_HOLDINGS:
            return {
                "ok": False, "error": "too_many_holdings",
                "detail": (
                    f"This takes up to {MAX_HOLDINGS} rows. Past that, import "
                    "the real thing rather than typing it — the answer gets "
                    "better, not just longer."
                ),
            }

        symbols = [row["symbol"] for row in rows]

        attr: dict = {}
        try:
            from .symbol_enrichment import get_enriched_symbols
            attr = get_enriched_symbols(symbols) or {}
        except Exception as exc:
            log.warning("diagnose_sketch: enrichment unavailable: %s", exc)

        classified: dict[str, str] = {}
        unclassified: list[str] = []
        try:
            from .transition.path import classify_holdings
            result = classify_holdings(symbols)
            classified = result.get("classified") or {}
            unclassified = result.get("unclassified") or []
        except Exception as exc:
            log.warning("diagnose_sketch: classification unavailable: %s", exc)
            unclassified = list(symbols)

        by_class: dict[str, float] = {}
        for row in rows:
            asset_class = classified.get(row["symbol"])
            if asset_class:
                by_class[asset_class] = by_class.get(asset_class, 0.0) + row["weight"]
        # Shares are of the whole book, never of the classified subset.
        by_class = dict(sorted(by_class.items(), key=lambda kv: -kv[1]))

        by_sector = _group(rows, attr, "sector")
        by_country = _group(rows, attr, "country")

        largest = rows[0]
        band_key, band_note = _band(largest["weight"])
        placed_share = sum(by_class.values())
        standouts = _standouts(rows, by_sector, by_country, by_class, placed_share)

        # Symbols we could not place at all. Named rather than dropped: a
        # diagnosis that silently ignores a fifth of the book is wrong in the
        # direction that flatters it.
        unknown_share = sum(
            row["weight"] for row in rows if row["symbol"] in set(unclassified)
        )

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "holdings": [
                {
                    "symbol": row["symbol"],
                    "weight": row["weight"],
                    "sector": (attr.get(row["symbol"]) or {}).get("sector"),
                    "country": (attr.get(row["symbol"]) or {}).get("country"),
                    "asset_class": classified.get(row["symbol"]),
                }
                for row in rows
            ],
            "count": len(rows),
            "weights_were_rescaled": abs(raw_total - 100.0) > 0.5 and abs(raw_total - 1.0) > 0.005,
            "concentration": {
                "largest_symbol": largest["symbol"],
                "largest_weight": largest["weight"],
                "band": band_key,
                "note": band_note,
                "top_three_share": sum(row["weight"] for row in rows[:3]),
            },
            "by_asset_class": by_class,
            "by_sector": by_sector,
            "by_country": by_country,
            "unplaced": {
                "symbols": unclassified,
                "share": unknown_share,
                "note": (
                    "These could not be placed into an asset class, so they are "
                    "missing from that breakdown and counted nowhere. They are "
                    "still in the weights."
                ) if unclassified else None,
            },
            "standouts": standouts,
            "first_question": _first_question(standouts),
            "cannot_say": CANNOT_SAY,
            "notes": [
                "Weights are rescaled to 100%, so rough numbers are fine.",
                "This is a sketch. Importing the real holdings gives the same "
                "picture with the parts a sketch cannot reach.",
            ],
        }
    except Exception as exc:
        log.exception("diagnose_sketch failed: %s", exc)
        return {"ok": False, "error": str(exc)}
