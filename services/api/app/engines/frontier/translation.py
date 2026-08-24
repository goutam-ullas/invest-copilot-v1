"""Turning six institutional sleeves into something a person can actually hold.

The frontier was built for a fund: EUR-denominated, six sleeves, weights to
four decimal places, every authority flag set to False. The people this
product serves hold US-listed shares, employer stock and a handful of
funds, and live in the US, the UK or the Netherlands. Handing them "17.7%
EUR high-quality nominal bonds" is not evidence, it is a translation
failure wearing a spreadsheet.

So this maps each sleeve to the *kind* of thing that fills it, and to the
tax regime that governs it where the person actually lives. Three rules
shape what is and is not said here.

**Categories, never tickers.** Naming a specific fund is a personal
recommendation on a specific financial instrument in every jurisdiction
this product serves, and it is the exact line the whole design exists to
stay behind. Saying "broad commodity exposure is usually held through a
pooled vehicle, and in the US those often issue a K-1" is a fact about the
category. Saying "buy DBC" is not.

**The frictions are the point.** Which sleeve is easy to hold is not the
same question in Amsterdam and Austin, and the differences are not small:
a US person holding a European fund lands in the PFIC regime, a UK
investor holding a non-reporting fund is charged income tax instead of
capital gains, and a US-domiciled ETF generally cannot be bought
retail in the EU at all. A translation that omitted this would be tidier
and would get people into positions they cannot unwind cheaply.

**Gold is the one that surprises people.** In the US it is taxed as a
collectible, at a materially higher long-term rate than shares. It is a
5-8% sleeve in the middle of this frontier, so the difference is real
money and nobody expects it.

None of this is tax advice, and the review register says which parts have
been through professional review and which have not.
"""

from __future__ import annotations

import logging

from .spine import SLEEVES, SLEEVE_LABELS

log = logging.getLogger(__name__)

ENGINE_VERSION = "frontier_translation:v1"

SUPPORTED_RESIDENCES = ("us", "uk", "nl")

# What generically fills each sleeve, before any jurisdiction is applied.
_SLEEVE_INSTRUMENTS = {
    "global_equity": {
        "held_as": "A broad global or developed-market equity fund, or a spread of individual shares.",
        "note": "This is the sleeve most people already have too much of, usually in one name.",
    },
    "nominal_bonds": {
        "held_as": "Government and high-grade corporate bonds, held directly or through a fund.",
        "note": "The job here is ballast in a growth scare, not yield.",
    },
    "inflation_linked_bonds": {
        "held_as": "Index-linked government bonds, held directly or through a fund.",
        "note": (
            "Distinct from nominal bonds in the one scenario that matters: nominal "
            "bonds are what inflation destroys, and these are what it does not."
        ),
    },
    "gold": {
        "held_as": "A physically-backed gold vehicle, or allocated metal.",
        "note": "Held for the monetary-disorder case, which is when everything else fails together.",
    },
    "broad_commodities": {
        "held_as": "A diversified commodity index vehicle.",
        "note": (
            "Structurally awkward to hold well — the return comes from futures roll "
            "as much as spot, and the wrappers differ more than the labels suggest."
        ),
    },
    "cash": {
        "held_as": "Short-dated government bills, a money-market fund, or deposits.",
        "note": "The sleeve that lets you not sell anything else at the wrong moment.",
    },
}

# Where the translation actually bites. Each entry is a statement about a
# regime, not an instruction.
_JURISDICTION = {
    "us": {
        "label": "United States",
        "wrapper_note": (
            "Taxable brokerage unless it sits in an IRA or 401(k), where none of "
            "the capital-gains consequences below apply."
        ),
        "sleeves": {
            "global_equity": {
                "friction": "pfic",
                "detail": (
                    "A US person holding a non-US pooled fund — a UCITS ETF, an Indian "
                    "mutual fund — falls under the PFIC excess-distribution regime "
                    "rather than capital gains. US-domiciled funds holding foreign "
                    "shares do not."
                ),
                "computed_by": "pfic_calculator",
            },
            "gold": {
                "friction": "collectibles_rate",
                "detail": (
                    "Physically-backed gold is taxed as a collectible, at a long-term "
                    "rate above the one that applies to shares. A gold sleeve is "
                    "therefore more expensive to rebalance than its size suggests."
                ),
                "computed_by": None,
            },
            "broad_commodities": {
                "friction": "k1_partnership",
                "detail": (
                    "Futures-based commodity vehicles are often partnerships that issue "
                    "a K-1 and mark to market annually, so tax can fall due on gains "
                    "never realised. Some wrappers are structured to avoid this."
                ),
                "computed_by": None,
            },
            "inflation_linked_bonds": {
                "friction": "phantom_income",
                "detail": (
                    "Inflation adjustments on index-linked government bonds are taxable "
                    "in the year they accrue, before any cash arrives."
                ),
                "computed_by": None,
            },
        },
    },
    "uk": {
        "label": "United Kingdom",
        "wrapper_note": (
            "An ISA or SIPP removes almost everything below. Outside one, the "
            "reporting-status question governs the whole portfolio."
        ),
        "sleeves": {
            "global_equity": {
                "friction": "reporting_fund_status",
                "detail": (
                    "An offshore fund without UK reporting status is charged to income "
                    "tax on the whole gain, with no annual exempt amount — a materially "
                    "worse outcome than capital gains, on an identical holding."
                ),
                "computed_by": "uk_offshore_income_gain",
            },
            "nominal_bonds": {
                "friction": "qualifying_corporate_bond",
                "detail": (
                    "Gilts and qualifying corporate bonds are exempt from capital gains "
                    "tax; the interest is still taxable. Bond funds are treated "
                    "differently from the bonds themselves."
                ),
                "computed_by": None,
            },
            "gold": {
                "friction": "cgt_with_exemptions",
                "detail": (
                    "Gold vehicles are within capital gains tax. Certain UK legal-tender "
                    "coins are exempt, which makes the wrapper matter more than the metal."
                ),
                "computed_by": None,
            },
        },
        "portfolio_wide": {
            "friction": "section_104_pooling",
            "detail": (
                "Holdings of the same share class pool into a single averaged cost "
                "rather than identifiable lots, so choosing which tranche to sell — "
                "the mechanism the transition path relies on elsewhere — does not "
                "work the same way here."
            ),
            "computed_by": "tax_engine.compute_section_104_pools",
        },
    },
    "nl": {
        "label": "Netherlands",
        "wrapper_note": (
            "Box 3 taxes the assets themselves rather than what they earn, which "
            "changes the entire shape of a transition decision."
        ),
        "sleeves": {
            "global_equity": {
                "friction": "priips_availability",
                "detail": (
                    "US-domiciled ETFs generally cannot be bought by EU retail investors "
                    "because they do not publish a PRIIPs key information document. The "
                    "practical universe is UCITS."
                ),
                "computed_by": None,
            },
            "gold": {
                "friction": "priips_availability",
                "detail": (
                    "Same constraint: the accessible vehicles are European, and some "
                    "commodity and metal products are structured as notes rather than "
                    "funds to satisfy UCITS diversification rules."
                ),
                "computed_by": None,
            },
            "broad_commodities": {
                "friction": "ucits_structure",
                "detail": (
                    "UCITS rules prevent a fund holding commodities directly, so the "
                    "exposure is usually reached through notes or swap-based vehicles "
                    "that carry counterparty risk the label does not mention."
                ),
                "computed_by": None,
            },
        },
        "portfolio_wide": {
            "friction": "box_3",
            "detail": (
                "Tax follows the value held on the reference date, not the gain "
                "realised, so selling to rebalance does not itself create a taxable "
                "event the way it does in the US or UK. The timing question is the "
                "reference date. The move to actual returns changes this again."
            ),
            "computed_by": "box_3_reference_date",
        },
    },
}


def translate_point(point: dict, residence: str | None) -> dict:
    """Express one risk point's sleeves as things a person could hold.

    Always returns {"ok": bool, ...}; never raises. An unsupported residence
    is refused rather than served the US regime by default — quietly applying
    American capital-gains logic to a Dutch resident would be wrong in a way
    that looks right.
    """
    try:
        sleeves = (point or {}).get("sleeves") or {}
        if not sleeves:
            return {"ok": False, "error": "no_sleeves"}

        code = (residence or "").lower()
        if code == "gb":
            code = "uk"
        if code and code not in SUPPORTED_RESIDENCES:
            return {
                "ok": False, "error": "residence_not_supported",
                "supported": list(SUPPORTED_RESIDENCES),
                "detail": (
                    "The frictions that matter differ by country and guessing them "
                    "would be worse than saying nothing."
                ),
            }

        jurisdiction = _JURISDICTION.get(code) if code else None
        rows = []
        for sleeve in SLEEVES:
            weight = float(sleeves.get(sleeve, 0.0))
            if weight <= 0.0001:
                continue
            generic = _SLEEVE_INSTRUMENTS[sleeve]
            friction = ((jurisdiction or {}).get("sleeves") or {}).get(sleeve)
            rows.append({
                "sleeve": sleeve,
                "label": SLEEVE_LABELS[sleeve],
                "weight": round(weight, 6),
                "held_as": generic["held_as"],
                "note": generic["note"],
                "friction": friction,
            })

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "point": point.get("point"),
            "residence": code or None,
            "jurisdiction": (jurisdiction or {}).get("label"),
            "wrapper_note": (jurisdiction or {}).get("wrapper_note"),
            "portfolio_wide": (jurisdiction or {}).get("portfolio_wide"),
            "sleeves": rows,
            "notes": [
                "Instrument categories, not specific funds. Which fund to hold is a "
                "decision about a particular security and is yours to make.",
                "Tax treatment stated here describes the regime that applies. It is "
                "not a filing position and does not replace an accountant.",
            ] + (
                [] if code else
                ["Set your country of residence to see what governs these sleeves where you live."]
            ),
        }
    except Exception as exc:
        log.exception("translate_point failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def residence_summary(residence: str | None) -> dict:
    """The jurisdiction-level frictions, independent of any one risk point."""
    code = (residence or "").lower()
    if code == "gb":
        code = "uk"
    jurisdiction = _JURISDICTION.get(code)
    if jurisdiction is None:
        return {"ok": False, "error": "residence_not_supported", "supported": list(SUPPORTED_RESIDENCES)}
    return {
        "ok": True,
        "residence": code,
        "jurisdiction": jurisdiction["label"],
        "wrapper_note": jurisdiction["wrapper_note"],
        "portfolio_wide": jurisdiction.get("portfolio_wide"),
        "sleeve_frictions": jurisdiction.get("sleeves") or {},
    }
