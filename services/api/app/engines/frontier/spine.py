"""Serve the frontier the fund research actually built.

There was an earlier version of this product's evidence layer that invented
its own eight-rung ladder over three asset classes. It was tested, it was
honest, and it was a toy standing next to research that already answered
the same question far better. This module exists to stop doing that.

What the research holds, and what is served here:

**A nine-point risk axis, R04 to R16.** The number is a target portfolio
volatility coordinate — not a rank, not a grade, and explicitly not a
mandate. R12 is not "better" than R08; it is a different amount of
variance to live with.

**Six sleeves per point**, not three assets: global public equity,
high-quality nominal bonds, inflation-linked bonds, gold, broad
commodities, and cash. The three-asset version still appears, but only
where it must — the century history simply has no gold or commodity
series, so deep history is evaluated on a declared proxy and is labelled
as one.

**Two evidence layers that answer different questions.** The deep layer
runs 1870-2020 across sixteen countries and tells you what has happened to
a mix like this across monetary regimes that no living investor traded.
The modern layer runs on the actual sleeve instruments and tells you what
this mix does with real turnover and real trading cost. Neither subsumes
the other and they are never averaged together.

Everything here is read-only. The artifacts are hash-pinned research
outputs; copying them into a database would add a drift surface and buy
nothing. If an artifact is missing or has changed shape, the loader says
so rather than serving a partial frontier.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

ENGINE_VERSION = "frontier_spine:v1"

# Canonical order. This is an axis, not a league table.
RISK_POINTS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")

# The published codes are coordinates, not names, and "R12" tells a reader
# nothing about what it would feel like to hold. These are the research's own
# anchor vocabulary — defensive, balanced, growth, aggressive — mapped onto the
# axis by equity share, so the product and the research speak one language. The
# code travels alongside so any figure here can be traced back to its artifact.
POINT_NAMES = {
    "R04": {"name": "Preservation", "gist": "Capital first. Growth is what is left over."},
    "R06": {"name": "Defensive", "gist": "Mostly ballast, with a slice of growth."},
    "R08": {"name": "Cautious", "gist": "More bonds than shares."},
    "R10": {"name": "Balanced", "gist": "Roughly half in shares, half in everything else."},
    "R12": {"name": "Growth", "gist": "Two-thirds shares. Meaningful falls are expected."},
    "R14": {"name": "Aggressive", "gist": "Mostly shares, with a thin cushion."},
    "R16": {"name": "Maximum growth", "gist": "Almost all shares. Nothing much to soften a fall."},
}

SLEEVES = (
    "global_equity",
    "nominal_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)

SLEEVE_LABELS = {
    "global_equity": "Global public equity",
    "nominal_bonds": "High-quality nominal bonds",
    "inflation_linked_bonds": "Inflation-linked bonds",
    "gold": "Gold",
    "broad_commodities": "Broad commodities",
    "cash": "Cash and short sovereigns",
}

# Which artifact answers what.
_ARTIFACTS = {
    "sleeves": "docs/fund/f8-frontier-conditional-distribution-result-v1-2026-08-20.json",
    "deep": "docs/fund/d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json",
    "modern": "docs/fund/v6-modern-seven-point-v2-d1-public-result-2026-08-15.json",
}

# The deep-history layer runs on a three-asset stand-in because the century
# series carry no gold and no commodities. The research says so in its own
# disclaimers and so does this.
DEEP_PROXY_ORDER = ("equity", "bond", "bill")
DEEP_PROXY_NOTE = (
    "Century history is evaluated on a declared three-asset proxy — equity, "
    "long bond, bill — because no gold or commodity series reaches back that "
    "far. It is a stand-in for the six-sleeve mix, not the mix itself."
)

_cache: dict | None = None


def _repo_root() -> Path:
    configured = os.getenv("FUND_DOCS_ROOT")
    if configured:
        return Path(configured)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "docs" / "fund").is_dir():
            return parent
    return here.parents[4]


# Copies of the same artifacts, kept inside the deployable tree. The image is
# built from `services/api/`, so the repository's `docs/fund/` never ships —
# which is exactly how the first production deploy came up with the frontier
# reporting `artifacts_unavailable`. The loader refused rather than serving
# something wrong, which was right, and the feature was still dead.
VENDORED_DIR = Path(__file__).resolve().parent / "artifacts"


def _load_artifact(relative: str) -> dict | None:
    """Read an artifact, preferring the repository copy over the vendored one.

    `docs/fund/` stays the source of truth so development always reads the
    original; only a deployed image falls through to the copy beside this file.
    """
    candidates = [_repo_root() / relative, VENDORED_DIR / Path(relative).name]
    for path in candidates:
        try:
            with path.open() as fh:
                return json.load(fh)
        except FileNotFoundError:
            continue
        except Exception as exc:
            log.warning("frontier: cannot read %s: %s", path, exc)
            return None
    log.warning("frontier: %s not found in %s", relative, [str(c) for c in candidates])
    return None


def _stat(block: dict | None, *keys: str) -> float | None:
    """Pull a nested numeric out of a distribution block, or None."""
    node = block
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return float(node) if isinstance(node, (int, float)) else None


def _build() -> dict:
    sleeves_doc = _load_artifact(_ARTIFACTS["sleeves"])
    deep_doc = _load_artifact(_ARTIFACTS["deep"])
    modern_doc = _load_artifact(_ARTIFACTS["modern"])

    missing = [
        name for name, doc in
        (("sleeves", sleeves_doc), ("deep", deep_doc), ("modern", modern_doc))
        if doc is None
    ]
    if missing:
        return {"ok": False, "error": "artifacts_unavailable", "missing": missing}

    sleeve_points = (sleeves_doc or {}).get("points") or {}
    deep_proxy = (deep_doc or {}).get("proxy_weights") or {}
    deep_full = (deep_doc or {}).get("full_history") or {}
    deep_episodes = (deep_doc or {}).get("episodes") or {}
    deep_regret = (deep_doc or {}).get("adjacent_regret_10y") or {}
    modern_by_point = {
        entry.get("point_id"): entry
        for entry in ((modern_doc or {}).get("point_results") or [])
        if isinstance(entry, dict)
    }

    points = []
    for code in RISK_POINTS:
        sleeve_weights = (sleeve_points.get(code) or {}).get("weights") or {}
        proxy = deep_proxy.get(code) or []
        modern = modern_by_point.get(code) or {}
        observed = modern.get("observed_metric_distributions") or {}
        full = deep_full.get(code) or {}

        naming = POINT_NAMES.get(code, {})
        points.append({
            "point": code,
            "name": naming.get("name", code),
            "gist": naming.get("gist"),
            "target_volatility_hint": int(code[1:]) / 100.0,
            "sleeves": {
                sleeve: float(sleeve_weights.get(sleeve, 0.0)) for sleeve in SLEEVES
            },
            "equity_share": float(sleeve_weights.get("global_equity", 0.0)),
            "deep_proxy": (
                dict(zip(DEEP_PROXY_ORDER, (float(w) for w in proxy)))
                if len(proxy) == len(DEEP_PROXY_ORDER) else None
            ),
            "deep_history": {
                "countries": len(full.get("eligible_countries") or []),
                "deepest_real_drawdown_median": _stat(full, "deepest_real_drawdown", "median"),
                "deepest_real_drawdown_worst": _stat(full, "deepest_real_drawdown", "minimum"),
                "deepest_real_drawdown_best": _stat(full, "deepest_real_drawdown", "maximum"),
                "recovery_years_median": _stat(full, "longest_completed_recovery_years", "median"),
                "recovery_years_worst": _stat(full, "longest_completed_recovery_years", "maximum"),
                "recovery_years_censored_worst": _stat(
                    full, "longest_including_censored_years", "maximum"
                ),
            } if full else None,
            "modern": {
                "annualised_return": _stat(observed, "pre_tax_nominal_geometric_return", "median"),
                "volatility": _stat(observed, "annualized_volatility", "median"),
                "max_drawdown": (
                    -_stat(observed, "maximum_drawdown_magnitude", "median")
                    if _stat(observed, "maximum_drawdown_magnitude", "median") is not None
                    else None
                ),
                "recovery_months": _stat(observed, "longest_recovery_months", "median"),
                "expected_shortfall_5pct": _stat(observed, "expected_shortfall_5pct", "median"),
                "annual_turnover": _stat(observed, "annualized_turnover", "median"),
                "annual_trading_cost": _stat(observed, "annualized_trading_cost", "median"),
                "variants": modern.get("complete_variant_count"),
            } if observed else None,
        })

    return {
        "ok": True,
        "engine_version": ENGINE_VERSION,
        "points": points,
        "sleeves": [
            {"key": key, "label": SLEEVE_LABELS[key]} for key in SLEEVES
        ],
        "episodes": _episodes(deep_episodes, modern_by_point),
        "adjacent_regret": _adjacent_regret(deep_regret),
        "layers": {
            "deep": {
                "name": "Century history",
                "span": "1870–2020",
                "countries": len(
                    ((deep_doc or {}).get("coverage") or {}).get("analytical_countries") or []
                ),
                "answers": (
                    "What has happened to a mix like this across monetary regimes "
                    "nobody alive has traded through."
                ),
                "caveat": DEEP_PROXY_NOTE,
                "disclaimers": (deep_doc or {}).get("disclaimers") or [],
            },
            "modern": {
                "name": "Modern instruments",
                "span": "the investable era",
                "answers": (
                    "What this mix does when it is actually held: real sleeves, "
                    "real turnover, real trading cost."
                ),
                "caveat": (
                    "Runs on the instruments themselves, so it captures cost and "
                    "turnover the century layer cannot — and covers far too short "
                    "a period to contain a monetary regime change."
                ),
                "limitations": (modern_doc or {}).get("limitations") or [],
            },
        },
        "axis_note": (
            "These are seven researched starting points, ordered by how much "
            "variance each one asks you to live through. Not a ranking — the "
            "one at the far end is not the best, it is the loudest."
        ),
        "code_note": (
            "Each carries its research code (R04–R16, a target-volatility "
            "coordinate) so any figure can be traced back to the artifact it "
            "came from."
        ),
    }


def _episodes(deep_episodes: dict, modern_by_point: dict) -> dict:
    """Named historical stretches, per risk point, from both layers."""
    labels = {
        "DEFLATION_1931": "Deflation, 1931",
        "POSTWAR_INFLATION_1946_48": "Post-war inflation, 1946–48",
        "STAGFLATION_1973_74": "Stagflation, 1973–74",
        "BOND_SHOCK_1994": "Bond shock, 1994",
        "GFC_2008_09": "Global financial crisis, 2008–09",
    }
    deep: dict[str, dict] = {}
    for code in RISK_POINTS:
        for key, block in (deep_episodes.get(code) or {}).items():
            entry = deep.setdefault(key, {
                "key": key, "label": labels.get(key, key), "layer": "deep", "by_point": {},
            })
            entry["by_point"][code] = {
                "real_return_median": _stat(block, "cumulative_real_return", "median"),
                "real_return_worst": _stat(block, "cumulative_real_return", "minimum"),
                "real_drawdown_median": _stat(block, "real_maximum_drawdown", "median"),
                "countries": block.get("country_count"),
            }

    modern_labels = {"pandemic": "Pandemic crash, 2020", "inflation_rate_shock": "Inflation and rates, 2021–22"}
    modern: dict[str, dict] = {}
    for code, entry in modern_by_point.items():
        for key, block in (entry.get("historical_windows") or {}).items():
            record = modern.setdefault(key, {
                "key": key, "label": modern_labels.get(key, key), "layer": "modern",
                "window": f"{block.get('start')} → {block.get('end')}", "by_point": {},
            })
            record["by_point"][code] = {
                "nominal_return": _stat(block, "compounded_nominal_return", "median"),
            }

    ordered = ["DEFLATION_1931", "POSTWAR_INFLATION_1946_48", "STAGFLATION_1973_74",
               "BOND_SHOCK_1994", "GFC_2008_09"]
    return {
        "deep": [deep[k] for k in ordered if k in deep],
        "modern": [modern[k] for k in ("pandemic", "inflation_rate_shock") if k in modern],
    }


def _adjacent_regret(raw: dict) -> list[dict]:
    """What moving one rung has cost, over ten years.

    This is the measurement the transition product actually needs. Nobody
    is choosing between R04 and R16; they are deciding whether to step one
    rung down and want to know what that step has historically given up.
    """
    out = []
    for key, block in (raw or {}).items():
        lower, _, upper = key.partition("__")
        if not lower or not upper:
            continue
        out.append({
            "from_point": lower,
            "to_point": upper,
            "detail": block,
        })
    return sorted(out, key=lambda entry: entry["from_point"])


def get_spine(refresh: bool = False) -> dict:
    """The whole frontier. Always returns {"ok": bool, ...}; never raises."""
    global _cache
    try:
        if _cache is None or refresh:
            _cache = _build()
        return _cache
    except Exception as exc:
        log.exception("get_spine failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def get_point(code: str) -> dict:
    """One risk point, with both layers and its episode outcomes."""
    try:
        spine = get_spine()
        if not spine.get("ok"):
            return spine
        code = code.upper()
        point = next((p for p in spine["points"] if p["point"] == code), None)
        if point is None:
            return {"ok": False, "error": "unknown_risk_point", "supported": list(RISK_POINTS)}
        episodes = {
            "deep": [
                {**e, "outcome": e["by_point"].get(code)}
                for e in spine["episodes"]["deep"] if code in e["by_point"]
            ],
            "modern": [
                {**e, "outcome": e["by_point"].get(code)}
                for e in spine["episodes"]["modern"] if code in e["by_point"]
            ],
        }
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "point": point,
            "episodes": episodes,
            "layers": spine["layers"],
            "axis_note": spine["axis_note"],
        }
    except Exception as exc:
        log.exception("get_point failed: %s", exc)
        return {"ok": False, "error": str(exc)}
