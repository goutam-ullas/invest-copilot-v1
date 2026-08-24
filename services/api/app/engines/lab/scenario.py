"""Forward scenarios, as sensitivity rather than forecast.

The division of labour is the whole design, and it is also the perimeter:

    **You supply the return level. The engine supplies the consequence.**

Nothing here predicts anything. You state what you think happens — equities
fall thirty percent, bonds gain five, gold gains twenty, inflation runs at
six — and the arithmetic says what that does to a mix. The output is a
conditional, not a claim: *if this, then that*. That makes it exactly as
reliable as arithmetic, which is to say completely, and exactly as
predictive as your assumption, which is to say not at all.

What that buys, beyond honesty: it works for scenarios that have never
happened. A model fitted to history cannot produce a regime history does
not contain, and the scenarios worth stress-testing are usually the ones
it does not.

Three things are refused, and written down so they do not creep back:

**No probabilities on scenarios.** The fund research rejected probabilistic
regime conditioning for every frontier point, and a product should not
quietly reintroduce what its own research threw out. A scenario here is a
case, never a case with a likelihood attached.

**No "chance of reaching your goal".** It is the most common output in
retail finance and the least defensible — it converts a modelling
assumption into a number people plan their lives around.

**No fitted-parameter simulation dressed as probability.** Drawing paths
from a normal with the historical mean and volatility produces a fan chart
that looks like knowledge. It assumes the future's distribution equals the
past's and misses the tails, which is precisely wrong in the scenarios
anyone actually worries about.

For comparison, the same scenario is also priced against what the mix's
holdings *actually did* in the nearest historical analogue — so a
hypothetical sits next to a fact rather than alone.
"""

from __future__ import annotations

import logging

from .backtest import list_assets, run_backtest
from .catalog import BY_ID

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_scenario:v1"

WEIGHT_TOLERANCE = 1e-6
MAX_HORIZON_YEARS = 30

# Starting points, offered so the blank form is not the only way in. Every one
# is a real episode's rough shape rather than a forecast, and the label says so.
TEMPLATES = [
    {
        "key": "equity_crash",
        "label": "Equity crash",
        "gist": "Roughly the shape of 2008: shares fall hard, bonds rally, gold holds.",
        "horizon_years": 1,
        "shocks": {
            "global_equity": -0.35, "us_equity": -0.37, "us_small_cap": -0.40,
            "em_equity": -0.45, "exus_equity": -0.35,
            "nominal_bonds": 0.08, "inflation_linked": 0.02,
            "gold": 0.05, "commodities": -0.30, "managed_futures": 0.15, "cash": 0.02,
        },
        "inflation": 0.01,
    },
    {
        "key": "inflation_shock",
        "label": "Inflation shock",
        "gist": "Roughly 2022: both legs fall together and cash stops being free.",
        "horizon_years": 1,
        "shocks": {
            "global_equity": -0.18, "us_equity": -0.19, "us_small_cap": -0.21,
            "em_equity": -0.20, "exus_equity": -0.16,
            "nominal_bonds": -0.15, "inflation_linked": -0.05,
            "gold": 0.00, "commodities": 0.20, "managed_futures": 0.20, "cash": 0.02,
        },
        "inflation": 0.08,
    },
    {
        "key": "stagflation",
        "label": "Stagflation, sustained",
        "gist": "The 1970s shape: weak real growth and persistent inflation, over five years.",
        "horizon_years": 5,
        "shocks": {
            "global_equity": 0.03, "us_equity": 0.03, "us_small_cap": 0.04,
            "em_equity": 0.02, "exus_equity": 0.03,
            "nominal_bonds": 0.02, "inflation_linked": 0.05,
            "gold": 0.15, "commodities": 0.12, "managed_futures": 0.08, "cash": 0.06,
        },
        "inflation": 0.09,
    },
    {
        "key": "grind_higher",
        "label": "Quiet years",
        "gist": "Nothing breaks: modest real growth, inflation near target.",
        "horizon_years": 5,
        "shocks": {
            "global_equity": 0.08, "us_equity": 0.08, "us_small_cap": 0.09,
            "em_equity": 0.09, "exus_equity": 0.07,
            "nominal_bonds": 0.03, "inflation_linked": 0.025,
            "gold": 0.02, "commodities": 0.03, "managed_futures": 0.04, "cash": 0.025,
        },
        "inflation": 0.02,
    },
]

REFUSALS = [
    "No probability is attached to any scenario. The fund research rejected "
    "probabilistic regime conditioning for every frontier point, and this does "
    "not quietly reintroduce it.",
    "No chance-of-reaching-your-goal number. It converts a modelling assumption "
    "into something people plan their lives around.",
    "Nothing is simulated from fitted parameters. A fan chart drawn from the "
    "historical mean and volatility assumes the future's distribution equals the "
    "past's, which is wrong in exactly the scenarios worth testing.",
]


def _validate(weights: dict[str, float], shocks: dict[str, float], horizon_years: float) -> dict:
    if not weights:
        return {"ok": False, "error": "no_weights"}
    known = {a["asset_id"] for a in list_assets()} or set(BY_ID)
    unknown = [k for k in weights if k not in known]
    if unknown:
        return {"ok": False, "error": "unknown_asset", "unknown": unknown}
    if any(w < 0 for w in weights.values()):
        return {"ok": False, "error": "negative_weight"}
    total = sum(weights.values())
    if abs(total - 1.0) > 1e-3:
        return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}

    unknown_shocks = [k for k in shocks if k not in known]
    if unknown_shocks:
        return {"ok": False, "error": "unknown_shock_asset", "unknown": unknown_shocks}

    if not (0 < horizon_years <= MAX_HORIZON_YEARS):
        return {"ok": False, "error": "horizon_out_of_range", "supported": f"0 to {MAX_HORIZON_YEARS} years"}

    held_without_shock = [
        a for a, w in weights.items() if w > WEIGHT_TOLERANCE and a not in shocks
    ]
    return {"ok": True, "unshocked": held_without_shock}


def run_scenario(
    weights: dict[str, float],
    shocks: dict[str, float],
    horizon_years: float = 1.0,
    inflation: float | None = None,
    label: str = "Your scenario",
    rates_are_annualised: bool = True,
) -> dict:
    """What a mix does if the stated returns happen. Never raises.

    ``shocks`` are per-asset returns over the horizon. With
    ``rates_are_annualised`` they are annual rates compounded over the
    horizon; otherwise they are the whole-period move.
    """
    try:
        shocks = {k: float(v) for k, v in (shocks or {}).items()}
        check = _validate(weights or {}, shocks, horizon_years)
        if not check["ok"]:
            return check

        held = {a: float(w) for a, w in weights.items() if float(w) > WEIGHT_TOLERANCE}
        catalogue = {a["asset_id"]: a for a in list_assets()}

        legs = []
        for asset, weight in sorted(held.items(), key=lambda kv: -kv[1]):
            rate = shocks.get(asset)
            # An asset with no stated shock is held flat and *named*. Assuming
            # zero silently is a scenario the user did not describe.
            assumed_flat = rate is None
            rate = 0.0 if assumed_flat else rate
            period = ((1.0 + rate) ** horizon_years - 1.0) if rates_are_annualised else rate
            legs.append({
                "asset_id": asset,
                "label": catalogue.get(asset, {}).get("label", asset),
                "weight": round(weight, 6),
                "stated_rate": round(rate, 6),
                "period_return": round(period, 6),
                "contribution": round(weight * period, 6),
                "assumed_flat": assumed_flat,
            })

        nominal = sum(leg["contribution"] for leg in legs)
        real = None
        if inflation is not None:
            inflation_period = (1.0 + float(inflation)) ** horizon_years - 1.0
            real = (1.0 + nominal) / (1.0 + inflation_period) - 1.0

        annualised = (1.0 + nominal) ** (1.0 / horizon_years) - 1.0 if nominal > -1 else -1.0

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "label": label,
            "horizon_years": horizon_years,
            "weights": {k: round(v, 6) for k, v in held.items()},
            "legs": legs,
            "assumed_flat": [leg["asset_id"] for leg in legs if leg["assumed_flat"]],
            "nominal_return": round(nominal, 6),
            "annualised_nominal": round(annualised, 6),
            "inflation": inflation,
            "real_return": round(real, 6) if real is not None else None,
            "is_forecast": False,
            "what_this_is": (
                "Arithmetic on numbers you supplied. If those returns happen, this is "
                "what the mix does. It is not a prediction that they will, and nothing "
                "here estimates how likely they are."
            ),
            "refusals": REFUSALS,
        }
    except Exception as exc:
        log.exception("run_scenario failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def historical_analogue(weights: dict[str, float], months: int = 12) -> dict:
    """The worst stretch of that length the mix's own holdings actually had.

    Offered beside a scenario so a hypothetical sits next to a fact. A user who
    assumes a 35% fall can see whether anything close has happened to these
    holdings in the period they have been measurable.
    """
    try:
        run = run_backtest(weights)
        if not run.get("ok"):
            return run
        path = run.get("monthly_path") or []
        if len(path) < months:
            return {
                "ok": False, "error": "window_shorter_than_horizon",
                "detail": (
                    f"The mix has {len(path)} months of history and the scenario runs "
                    f"{months}. There is no stretch of that length to compare against."
                ),
                "months_available": len(path),
            }

        worst = None
        best = None
        for start in range(len(path) - months + 1):
            chunk = path[start:start + months]
            growth = 1.0
            for row in chunk:
                growth *= (1.0 + row["return"])
            entry = {
                "first_month": chunk[0]["month"], "last_month": chunk[-1]["month"],
                "return": round(growth - 1.0, 6),
            }
            if worst is None or entry["return"] < worst["return"]:
                worst = entry
            if best is None or entry["return"] > best["return"]:
                best = entry

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "months": months,
            "windows": len(path) - months + 1,
            "worst": worst,
            "best": best,
            "covered": {"first_month": path[0]["month"], "last_month": path[-1]["month"]},
            "note": (
                "Measured, not modelled. This is the range these holdings actually "
                "produced over stretches of this length — which is a short record, "
                "and contains no episode worse than what is in it."
            ),
        }
    except Exception as exc:
        log.exception("historical_analogue failed: %s", exc)
        return {"ok": False, "error": str(exc)}
