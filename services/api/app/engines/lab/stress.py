"""Named stretches, and how a mix went through them.

Not a model of regimes — a list of dated windows that actually happened
inside the covered period, and what the mix did across each. The
distinction matters: a regime classifier assigns probabilities to states
and can be wrong about them, while "1 February 2020 to 31 March 2020" is
a fact, and what a mix returned across it is arithmetic.

The windows are short and there are not many, because the instrument
history is a decade. That is stated rather than padded out with
plausible-sounding additions: this period contains one crash, one
inflation shock and one rate cycle, and it does not contain a lost decade,
a banking system failure, or a war on the home market.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_stress:v1"

# Inclusive month windows. Every one of these is a dated fact.
EPISODES = [
    {
        "key": "covid_crash",
        "label": "Covid crash",
        "first": "2020-02", "last": "2020-03",
        "what": "Global equity fell about a third in five weeks.",
    },
    {
        "key": "covid_rebound",
        "label": "Covid rebound",
        "first": "2020-04", "last": "2020-12",
        "what": "The fastest recovery on record, on unprecedented stimulus.",
    },
    {
        "key": "inflation_2022",
        "label": "Inflation and rate shock",
        "first": "2022-01", "last": "2022-10",
        "what": "The year bonds failed as ballast — both legs fell together.",
    },
    {
        "key": "rate_cycle",
        "label": "The hiking cycle",
        "first": "2022-03", "last": "2023-07",
        "what": "Policy rates from near zero to above four percent.",
    },
    {
        "key": "banking_stress_2023",
        "label": "Banking stress",
        "first": "2023-03", "last": "2023-05",
        "what": "Silicon Valley Bank and Credit Suisse.",
    },
    {
        "key": "ai_rally",
        "label": "The AI rally",
        "first": "2023-01", "last": "2024-12",
        "what": "Concentrated gains in a handful of very large companies.",
    },
]

# What a decade of instrument history cannot contain, named so its absence is
# not mistaken for evidence that these do not happen.
NOT_IN_WINDOW = (
    "A decade of history contains one crash, one inflation shock and one rate "
    "cycle. It does not contain a lost decade, a banking system failure, a "
    "sovereign default, or a war on the home market — all of which are in the "
    "century record and none of which these instruments lived through."
)


def run_stress(monthly_path: list[dict]) -> dict:
    """Compound the mix across each named window. Always returns ok/False."""
    try:
        if not monthly_path:
            return {"ok": False, "error": "no_path"}
        by_month = {row["month"]: float(row["return"]) for row in monthly_path}
        covered_first, covered_last = min(by_month), max(by_month)

        results = []
        for episode in EPISODES:
            months = sorted(m for m in by_month if episode["first"] <= m <= episode["last"])
            expected = _month_span(episode["first"], episode["last"])
            if not months:
                results.append({**episode, "covered": False, "return": None, "months": 0})
                continue
            growth = 1.0
            trough = 1.0
            wealth = 1.0
            for m in months:
                wealth *= (1.0 + by_month[m])
                trough = min(trough, wealth)
                growth = wealth
            results.append({
                **episode,
                "covered": len(months) == expected,
                "months": len(months),
                "expected_months": expected,
                "return": round(growth - 1.0, 6),
                "worst_point": round(trough - 1.0, 6),
                "partial_note": (
                    None if len(months) == expected
                    else f"Only {len(months)} of {expected} months of this window are inside the mix's history."
                ),
            })

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "covered": {"first_month": covered_first, "last_month": covered_last},
            "episodes": results,
            "absent_from_window": NOT_IN_WINDOW,
        }
    except Exception as exc:
        log.exception("run_stress failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _month_span(first: str, last: str) -> int:
    return (int(last[:4]) - int(first[:4])) * 12 + (int(last[5:]) - int(first[5:])) + 1
