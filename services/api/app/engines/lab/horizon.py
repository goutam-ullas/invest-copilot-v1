"""The same mix, over two horizons that see different things.

The instrument window is a decade of the actual holdings — real funds,
real turnover, real trading cost, eleven asset classes. The century window
is 150 years across sixteen countries and has three legs: equity, long
bond, bill. There is no gold series reaching back to 1870, no commodity
index, and certainly no trend-following fund.

So a mix cannot simply be "toggled" between them. What can honestly be
done is what the fund research itself does: collapse the mix onto the
three-asset proxy and evaluate *that* over the century. The result is a
real measurement of a real approximation, and the approximation is stated
rather than implied:

  * gold, commodities, managed futures and cash all land in the bill leg,
    so a mix that is a third gold reads identically to one that is a third
    cash;
  * every equity flavour — global, US, small cap, emerging — becomes one
    equity leg, so tilts between them vanish entirely.

Both of those erase exactly the distinctions someone came to the lab to
explore, which is why the century view names them at the top rather than
in a footnote. It answers a different question: not "what does my mix do"
but "what has something shaped roughly like this lived through".
"""

from __future__ import annotations

import logging

from ..century import allocation as century_allocation
from .catalog import BY_ID

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_horizon:v1"

WEIGHT_TOLERANCE = 1e-6

# Lab asset → the century series that stands in for it.
#
# Each entry is (country_scope, asset_class). Most legs are per-country, but
# commodities and gold are global series stored against WLD, and the regional
# equity blends are materialised pseudo-countries. `None` means "whatever
# country the view is being run for".
PROXY_SERIES: dict[str, tuple[str | None, str]] = {
    "global_equity": ("GLB", "equity"),
    "us_equity": ("USA", "equity"),
    "exus_equity": ("EXUS", "equity"),
    # JST covers developed markets only, and has no size split. Both of these
    # are approximated rather than dropped, and the approximation is named.
    "em_equity": ("GLB", "equity"),
    "us_small_cap": ("USA", "equity"),
    "nominal_bonds": (None, "bond_long"),
    "inflation_linked": (None, "bond_long"),
    "gold": ("WLD", "gold"),
    "commodities": ("WLD", "commodities"),
    # Trend-following is reconstructible back to the 1880s from futures prices,
    # but that is a model of a strategy rather than an observed series, so it
    # stands in as bills — the thing it is most often held instead of.
    "managed_futures": (None, "bill"),
    "cash": (None, "bill"),
}

# Where the stand-in is not the thing. Surfaced next to the numbers rather than
# left for a reader to infer.
APPROXIMATIONS: dict[str, str] = {
    "em_equity": (
        "No emerging-market equity series reaches back this far — JST covers "
        "eighteen developed markets. Stands in as developed-market equity, "
        "which is calmer than emerging markets have ever been."
    ),
    "us_small_cap": (
        "No size split in the century record. Stands in as broad US equity, "
        "which understates both the return and the volatility small caps had."
    ),
    "inflation_linked": (
        "Index-linked bonds did not exist before 1981 in the UK and 1997 in "
        "the US. Stands in as nominal government bonds — which is precisely "
        "backwards in an inflation shock, the one case they exist for."
    ),
    "managed_futures": (
        "Trend-following is reconstructible from futures prices back to the "
        "1880s, but that is a model of a strategy rather than a series anyone "
        "held. Stands in as bills."
    ),
}

# Legacy name kept so existing callers and tests keep working.
PROXY_LEG = {asset: leg for asset, (_, leg) in PROXY_SERIES.items()}

LEG_LABEL = {
    "equity": "Equity",
    "bond_long": "Long government bond",
    "bill": "Bill",
    "gold": "Gold",
    "commodities": "Commodities",
}


def to_century_proxy(weights: dict[str, float]) -> dict:
    """Collapse lab weights onto the three legs the century series carries."""
    legs: dict[str, float] = {}
    unmapped: list[str] = []
    for asset, weight in (weights or {}).items():
        leg = PROXY_LEG.get(asset)
        if leg is None:
            unmapped.append(asset)
            continue
        legs[leg] = legs.get(leg, 0.0) + float(weight)
    return {"legs": {k: round(v, 10) for k, v in legs.items() if v > 1e-6}, "unmapped": unmapped}


def _collapsed_detail(weights: dict[str, float]) -> list[dict]:
    """Which distinctions this horizon cannot see, given what is actually held."""
    out = []
    by_leg: dict[str, list[str]] = {}
    for asset, weight in weights.items():
        if weight <= WEIGHT_TOLERANCE or asset not in PROXY_SERIES:
            continue
        scope, leg = PROXY_SERIES[asset]
        by_leg.setdefault(f"{scope or 'country'}:{leg}", []).append(asset)

    for key, assets in by_leg.items():
        if len(assets) < 2:
            continue
        leg = key.split(":", 1)[1]
        out.append({
            "leg": leg,
            "collapsed": [BY_ID[a]["label"] for a in assets if a in BY_ID],
            "note": (
                f"These share one {LEG_LABEL.get(leg, leg).lower()} series here. "
                "Moving weight between them changes nothing in these figures."
            ),
        })
    return out


def _load_series(conn_scope: str | None, country: str, asset_class: str) -> dict[int, float]:
    from ..century import returns as century_returns
    return century_returns.get_series(conn_scope or country, asset_class, "real")


# Century stretches worth one click. Each is a real episode rather than a round
# number, because the round numbers are where cherry-picking hides.
CENTURY_PRESETS = [
    {"key": "full", "label": "Everything available", "first": None, "last": None},
    {"key": "interwar", "label": "The interwar years", "first": 1919, "last": 1939},
    {"key": "depression", "label": "Depression and recovery", "first": 1929, "last": 1939},
    {"key": "postwar", "label": "Post-war inflation", "first": 1946, "last": 1951},
    {"key": "bretton_woods", "label": "Bretton Woods", "first": 1946, "last": 1971},
    {"key": "stagflation", "label": "The 1970s", "first": 1970, "last": 1982},
    {"key": "great_moderation", "label": "The great moderation", "first": 1983, "last": 2007},
    {"key": "modern", "label": "Since 1990", "first": 1990, "last": None},
]

# Stretches a chosen century window can leave out. The same counterweight the
# instrument horizon carries: a range picked to miss the bad decades is how a
# long-run backtest is made to lie, and it is easier to do here because there
# are more decades to pick from.
_CENTURY_EXCLUDABLE = [
    ("the Depression", 1929, 1939),
    ("the post-war inflation", 1946, 1951),
    ("the 1970s stagflation", 1970, 1982),
    ("the global financial crisis", 2007, 2009),
]


def _century_excludes(first: int, last: int) -> list[str]:
    return [
        name for name, start, end in _CENTURY_EXCLUDABLE
        if end < first or start > last
    ]


def century_view(
    weights: dict[str, float],
    country: str = "USA",
    basis: str = "real",
    first_year: int | None = None,
    last_year: int | None = None,
) -> dict:
    """The mix's century stand-in, over the years every leg it uses covers.

    Always returns {"ok": bool, ...}; never raises.
    """
    try:
        from ..century import returns as century_returns

        if not weights:
            return {"ok": False, "error": "no_weights"}
        unmapped = [a for a in weights if a not in PROXY_SERIES]
        if unmapped:
            return {
                "ok": False, "error": "unmapped_assets", "unmapped": unmapped,
                "detail": "These have no century equivalent, so the proxy would be wrong.",
            }

        held = {a: float(w) for a, w in weights.items() if float(w) > WEIGHT_TOLERANCE}
        if not held:
            return {"ok": False, "error": "all_weights_zero"}
        total = sum(held.values())
        if abs(total - 1.0) > 1e-3:
            return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}

        # Load each distinct series once, then intersect. Legs start at wildly
        # different dates — equity 1870, commodities 1877, gold 1971 — and the
        # window has to be the overlap or the figures describe no portfolio.
        series: dict[tuple[str, str], dict[int, float]] = {}
        for asset in held:
            scope, leg = PROXY_SERIES[asset]
            key = (scope or country.upper(), leg)
            if key not in series:
                series[key] = century_returns.get_series(key[0], key[1], basis)

        missing = [f"{k[1]} ({k[0]})" for k, v in series.items() if not v]
        if missing:
            return {"ok": False, "error": "series_unavailable", "missing": missing}

        common: set[int] | None = None
        for values in series.values():
            common = set(values) if common is None else common & set(values)
        years = sorted(common or [])
        available_first = years[0] if years else None
        available_last = years[-1] if years else None
        # Narrowing only, for the same reason as the instrument horizon: a
        # requested window outside the data cannot conjure history.
        if first_year:
            years = [y for y in years if y >= first_year]
        if last_year:
            years = [y for y in years if y <= last_year]
        if len(years) < 2:
            return {"ok": False, "error": "no_overlapping_years", "observations": len(years)}

        # The limiter is the leg that starts *latest* — it is the one truncating
        # everything else. Picking the earliest start named the wrong culprit:
        # a mix with gold reported equity as the constraint when equity ran from
        # 1870 and gold from 1971.
        limiting_key = max(series, key=lambda k: min(series[k]) if series[k] else 0)
        limiting_start = min(series[limiting_key]) if series[limiting_key] else None

        annual = [
            (y, sum(
                held[a] * series[(PROXY_SERIES[a][0] or country.upper(), PROXY_SERIES[a][1])][y]
                for a in held
            ))
            for y in years
        ]

        evaluated = century_allocation.evaluate_from_path(annual, basis=basis)
        if not evaluated.get("ok"):
            return evaluated

        legs: dict[str, float] = {}
        for asset, weight in held.items():
            leg = PROXY_SERIES[asset][1]
            legs[leg] = legs.get(leg, 0.0) + weight

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "country": country.upper(),
            "basis": basis,
            "proxy": {LEG_LABEL.get(k, k): round(v, 6) for k, v in legs.items()},
            "window": {
                "first_year": years[0],
                "last_year": years[-1],
                "observations": len(years),
                "limited_by": LEG_LABEL.get(limiting_key[1], limiting_key[1]),
                "limited_by_start": limiting_start,
                "is_narrowed": bool(
                    available_first
                    and (years[0] > available_first or years[-1] < available_last)
                ),
                "available_first_year": available_first,
                "available_last_year": available_last,
                "excludes": _century_excludes(years[0], years[-1]),
            },
            "collapsed": _collapsed_detail(held),
            "approximations": [
                {"asset": a, "note": APPROXIMATIONS[a]}
                for a in held if a in APPROXIMATIONS
            ],
            "result": evaluated,
            "what_this_answers": (
                "Not what your mix does — what something shaped roughly like it has "
                "lived through, across monetary regimes nobody trading today has seen."
            ),
        }
    except Exception as exc:
        log.exception("century_view failed: %s", exc)
        return {"ok": False, "error": str(exc)}
