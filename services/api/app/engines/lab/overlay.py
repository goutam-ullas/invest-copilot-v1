"""Overlays — research the fund built, offered for someone else to test.

The lab prices eleven asset classes. Quality-value is not one of them, and
the catalog says why: it is measured in the research as an *overlay on
equity* — a dose of the equity sleeve, not a sleeve of its own — so it has
no standalone series to sit beside gold and commodities. That note was
correct and it is also a description of what was missing. This module is
what closes it.

An overlay is a dial, not an asset. It replaces a stated fraction of one
sleeve with a researched construction and reports what that did.

**What is measured, and what is only arithmetic.** Three things come back
from a dose, and they are not the same kind of claim:

1. *Exposure* is exact. A 20% dose of a 67.5% equity sleeve is 13.5% of the
   portfolio. No history is involved and none is implied.
2. *The measured cells* are real backtests. The research ran seven doses at
   three risk points — R10, R12, R14 — and those twenty-one whole-portfolio
   paths carry CAGR, volatility, Sharpe, drawdown and named-event outcomes.
   They exist for those three mixes and nothing else.
3. *The translation to your mix* is arithmetic on a measured active return.
   The dose effect is linear in overlay weight — verified across all
   eighteen non-zero published cells, where the CAGR delta per unit of
   overlay NAV holds between 1.62% and 1.66% — so the same multiplication
   can be done for a mix nobody ran. It is labelled as arithmetic, and it is
   never called a backtest.

**The number this is really about is zero.** Over the full point-in-time
history the construction beat broad-cap equity by 0.80% a year, with a
sampling interval of -0.84% to +2.45%. Zero sits inside it. It lagged in 46
of 86 quarters and had a four-quarter stretch 8.86% behind. The research's
own forward view keeps the no-alpha case primary, and so does this module:
the honest headline for any dose is that its expected effect is not
distinguishable from zero, and everything else is context for that.

**Nothing here is admitted.** The fund's own catalog carries this track as
FORWARD_EVIDENCE with `capital_authority: false` and the words "no dose is
admitted". It is a complete research result under forward testing, not a
holding anyone has taken. Serving it as anything else would be a lie the
research itself refuses to tell.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ..frontier import spine as frontier_spine

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_overlay:v1"

ARTIFACT = "docs/fund/qv-r10-r14-history-forward-stress-result-v1-2026-08-22.json"

# The doses the research actually ran. Anything between them was not measured,
# and the dial offers steps rather than a continuous slider for that reason.
DOSES: tuple[float, ...] = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50)

# The sleeve the dose comes out of. The research doses the global equity
# sleeve specifically; the lab's `global_equity` asset is the same instrument
# the research used as its baseline, so the mapping is exact. A mix that has
# split its equity into US/ex-US/EM has left the measured configuration, and
# the dial says so rather than dosing something that was never studied.
BASE_ASSET = "global_equity"

MEASURED_POINTS = ("R10", "R12", "R14")

# How far a mix may sit from a published point and still be called that point.
#
# Set by the client, not by taste. The lab's sliders are whole percents, and a
# preset is rounded to them by largest remainder before it is ever sent — which
# moves an individual sleeve by up to (but never as much as) one point. R10's
# cash goes 7.73% -> 7%. A tolerance tighter than that refuses the lab's own
# Balanced preset its own measured cell, which is the single most useful thing
# on the screen; a looser one would start calling a different mix a measured
# one. Anything off by more than a point on any sleeve is a different mix.
MATCH_TOLERANCE = 0.011

_cache: dict | None = None


def _load() -> dict | None:
    """Read the research artifact, preferring the repo copy over the vendored one."""
    candidates = [
        frontier_spine._repo_root() / ARTIFACT,
        frontier_spine.VENDORED_DIR / Path(ARTIFACT).name,
    ]
    for path in candidates:
        try:
            with path.open() as fh:
                return json.load(fh)
        except FileNotFoundError:
            continue
        except Exception as exc:
            log.warning("overlay: cannot read %s: %s", path, exc)
            return None
    log.warning("overlay: %s not found in %s", ARTIFACT, [str(c) for c in candidates])
    return None


def _cell_key(point: str, dose: float) -> str:
    return f"{point}_Q{round(dose * 100):02d}"


def _historical(cell: dict) -> dict:
    """The exact-panel numbers, in the shape the lab already renders."""
    exact = cell["historical"]["exact_common_2012_2026"]
    delta = cell["historical"]["delta_vs_same_point_q00"]
    boot = cell["historical"]["exact_common_block_bootstrap_95"]["intervals"]
    return {
        "annualised_return": exact["cagr"],
        "volatility": exact["annualized_volatility"],
        "sharpe": exact["cash_sharpe"],
        "max_drawdown": exact["maximum_drawdown"],
        "worst_quarter": exact["worst_quarter"],
        "longest_underwater_quarters": exact["longest_underwater_quarters"],
        "observations": exact["observations"],
        "years": exact["years"],
        "delta_vs_no_overlay": {
            "annualised_return": delta["cagr"],
            "volatility": delta["annualized_volatility"],
            "sharpe": delta["cash_sharpe"],
            "max_drawdown": delta["maximum_drawdown"],
        },
        "return_interval_95": {
            "lower": boot["cagr"]["lower"],
            "upper": boot["cagr"]["upper"],
        },
    }


def _build() -> dict:
    doc = _load()
    if doc is None:
        return {"ok": False, "error": "artifact_unavailable", "missing": [Path(ARTIFACT).name]}

    configs = doc.get("configurations") or {}
    active = (doc.get("qv_active_evidence") or {})
    summary = active.get("summary_eur") or {}
    sanity = doc.get("content_sanity") or {}
    coverage = doc.get("coverage") or {}
    worst_run = active.get("worst_rolling_four_quarter_active_sum") or {}
    analogues = active.get("conditional_analogues") or {}

    ladder = []
    for point in MEASURED_POINTS:
        for dose in DOSES:
            cell = configs.get(_cell_key(point, dose))
            if not cell:
                continue
            ladder.append({
                "point": point,
                "name": frontier_spine.POINT_NAMES.get(point, {}).get("name", point),
                "dose": dose,
                "equity_share": cell["global_equity_weight"],
                "overlay_share_of_portfolio": cell["qv_weight_of_nav"],
                "historical": _historical(cell),
                "named_events": {
                    key: block.get("cumulative_return")
                    for key, block in (cell.get("named_events") or {}).items()
                },
                "largest_single_name_of_portfolio": (
                    (cell.get("current_candidate_concentration_translation") or {})
                    .get("maximum_single_name_weight_of_total_nav")
                ),
            })

    # The per-unit-of-overlay-weight CAGR delta, measured on the exact panel.
    # Linear across every published cell; the spread is what curvature there is.
    slopes = [
        e["historical"]["delta_vs_no_overlay"]["annualised_return"] / e["overlay_share_of_portfolio"]
        for e in ladder if e["overlay_share_of_portfolio"] > 0
    ]

    return {
        "ok": True,
        "engine_version": ENGINE_VERSION,
        "overlay_id": "quality_value",
        "label": "Quality-value",
        "base_asset": BASE_ASSET,
        "doses": list(DOSES),
        "what_it_is": (
            "A 200-stock US quality-value construction, held in place of part of "
            "the broad global equity sleeve. It is not an extra asset class — the "
            "money comes out of equity, so a dose changes what the equity is, not "
            "how much of it there is."
        ),
        "status": {
            "admitted": False,
            "dose_selected": False,
            "evidence_state": "FORWARD_EVIDENCE",
            "headline": (
                "Optional, and off by default. The research measured it and found an "
                "effect it cannot tell apart from zero, so none of the researched mixes "
                "includes it. Turn it on only for a reason of your own."
            ),
            "expectation": (
                "Over the full point-in-time history it beat broad-cap equity by "
                "0.80% a year, with a sampling interval of -0.84% to +2.45%. Zero "
                "is inside that interval, so the honest expectation for any dose is "
                "an effect not distinguishable from zero."
            ),
        },
        "active_return": {
            "annual_mean": summary.get("annualized_arithmetic_mean"),
            "interval_95": {
                "lower": summary.get("normal_95_interval_lower"),
                "upper": summary.get("normal_95_interval_upper"),
            },
            "contains_zero": (
                (summary.get("normal_95_interval_lower") or 0) < 0 <
                (summary.get("normal_95_interval_upper") or 0)
            ),
            "tracking_error": summary.get("annualized_tracking_error"),
            "information_ratio": summary.get("information_ratio"),
            "quarters_ahead": sanity.get("qv_active_positive_count"),
            "quarters_behind": sanity.get("qv_active_negative_count"),
            "best_quarter": active.get("best_quarter_active"),
            "worst_quarter": active.get("worst_quarter_active"),
            "worst_four_quarter_run": {
                "value": worst_run.get("value"),
                "started": worst_run.get("start_anchor"),
            },
            "span": coverage.get("extended_hybrid"),
            "observations": coverage.get("qv_pit_observations"),
            "in_crisis": analogues.get("crisis_annualized"),
            "in_strong_equity_markets": analogues.get("strong_equity_annualized"),
            "in_2022_inflation": analogues.get("inflation_2022_sum"),
            "basis": (
                "EUR quarterly, point-in-time, after research-model costs, measured "
                "against the broad-cap sleeve it replaces."
            ),
        },
        "measured_window": {
            "span": coverage.get("exact_common"),
            "observations": coverage.get("exact_common_quarterly_observations"),
            "per_unit_annual_return": (sum(slopes) / len(slopes)) if slopes else None,
            "per_unit_range": [min(slopes), max(slopes)] if slopes else None,
            "note": (
                "The whole-portfolio cells were measured over 2012-2026, a stretch "
                "roughly twice as kind to the construction as its full history. Read "
                "them beside the full-history figure, not instead of it."
            ),
        },
        "ladder": ladder,
        "measured_points": list(MEASURED_POINTS),
        "limitations": doc.get("limitations") or [],
    }


def get_overlay(refresh: bool = False) -> dict:
    """The overlay, its evidence and the measured dose ladder. Never raises."""
    global _cache
    try:
        if _cache is None or refresh:
            _cache = _build()
        return _cache
    except Exception as exc:
        log.exception("get_overlay failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def list_overlays() -> dict:
    """Every overlay the lab can dose. One, today."""
    try:
        loaded = get_overlay()
        if not loaded.get("ok"):
            return loaded
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "overlays": [{
                "overlay_id": loaded["overlay_id"],
                "label": loaded["label"],
                "base_asset": loaded["base_asset"],
                "what_it_is": loaded["what_it_is"],
                "status": loaded["status"],
                "doses": loaded["doses"],
            }],
        }
    except Exception as exc:
        log.exception("list_overlays failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _match_measured_point(weights: dict[str, float]) -> str | None:
    """Whether this mix *is* one of the three the research ran, to 0.5pp."""
    from . import presets as lab_presets

    for point in MEASURED_POINTS:
        preset = lab_presets.preset_weights(point)
        if not preset.get("ok"):
            continue
        target = preset["weights"]
        keys = set(target) | {k for k, v in weights.items() if v > 1e-6}
        if all(
            abs(float(weights.get(k, 0.0)) - float(target.get(k, 0.0))) <= MATCH_TOLERANCE
            for k in keys
        ):
            return point
    return None


def apply_overlay(
    weights: dict[str, float],
    dose: float,
    overlay_id: str = "quality_value",
) -> dict:
    """What a dose does to this mix. Never raises.

    Returns three separable things, each labelled with what kind of claim it
    is: the exposure (exact), the measured cell if this mix happens to be one
    the research ran (a backtest), and the arithmetic translation otherwise
    (a multiplication, and called one).
    """
    try:
        loaded = get_overlay()
        if not loaded.get("ok"):
            return loaded
        if overlay_id != loaded["overlay_id"]:
            return {"ok": False, "error": "unknown_overlay", "supported": [loaded["overlay_id"]]}
        if dose not in DOSES:
            return {"ok": False, "error": "unmeasured_dose", "supported": list(DOSES)}

        base_weight = float(weights.get(BASE_ASSET, 0.0) or 0.0)
        if base_weight <= 1e-6:
            return {
                "ok": True,
                "engine_version": ENGINE_VERSION,
                "overlay_id": overlay_id,
                "dose": dose,
                "applicable": False,
                "not_applicable_reason": (
                    "This overlay replaces part of the global equity sleeve, and "
                    "this mix has none. The research doses the broad global sleeve "
                    "specifically — dosing a US or emerging-market holding instead "
                    "would be a configuration nobody measured."
                ),
                "status": loaded["status"],
            }

        overlay_weight = dose * base_weight
        point = _match_measured_point(weights)
        cell = next(
            (e for e in loaded["ladder"] if e["point"] == point and e["dose"] == dose),
            None,
        ) if point else None

        per_unit = loaded["active_return"]["annual_mean"] or 0.0
        interval = loaded["active_return"]["interval_95"]
        measured_per_unit = loaded["measured_window"]["per_unit_annual_return"] or 0.0

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "overlay_id": overlay_id,
            "label": loaded["label"],
            "dose": dose,
            "applicable": True,
            "exposure": {
                "base_asset": BASE_ASSET,
                "base_weight": round(base_weight, 6),
                "overlay_share_of_portfolio": round(overlay_weight, 6),
                "remaining_broad_equity": round(base_weight - overlay_weight, 6),
                "basis": "Exact arithmetic. No history is involved in these three numbers.",
            },
            "expected_effect": {
                "annual_return_change": round(overlay_weight * per_unit, 6),
                "interval_95": {
                    "lower": round(overlay_weight * (interval["lower"] or 0.0), 6),
                    "upper": round(overlay_weight * (interval["upper"] or 0.0), 6),
                },
                "contains_zero": loaded["active_return"]["contains_zero"],
                "in_measured_window": round(overlay_weight * measured_per_unit, 6),
                "kind": "arithmetic_on_measured_active_return",
                "basis": (
                    "The full-history active return multiplied by this overlay's share "
                    "of the portfolio. The dose effect is linear across every published "
                    "cell, so the multiplication is the same one the research does — but "
                    "it is a multiplication, not a backtest of this mix."
                ),
            },
            "measured_cell": cell,
            "measured_cell_absence_reason": None if cell else (
                "This mix is not one of the three the research ran end to end "
                "(Balanced, Growth and Aggressive, at their published weights). The "
                "whole-portfolio return, drawdown and named-event figures exist for "
                "those and were not computed for anything else."
            ),
            "status": loaded["status"],
            "active_return": loaded["active_return"],
            "limitations": loaded["limitations"],
        }
    except Exception as exc:
        log.exception("apply_overlay failed: %s", exc)
        return {"ok": False, "error": str(exc)}
