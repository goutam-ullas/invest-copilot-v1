"""Copilot tools for the strategy lab.

Nine tools, registered into the same registry the other sixty-nine use. What
makes them worth having is that the copilot can both *read* the mix on
screen and *change* it — without the read it answers about a portfolio it
cannot see, and without the write every instruction ends in "here is what
you should click".

Two rules shape the write path.

**An adjustment must name its funding source.** "More gold" is
underspecified: from what? Either the caller says, or the tool says what it
did — and it takes from the largest holding, which is the least surprising
default and the one most likely to be what someone meant. Silently
rebalancing everything to keep the total at 100 changes a decision the user
thought they were making, and they would have no way to notice.

**Nothing here proposes a mix.** The tools execute instructions and report
consequences. "What should I hold" has to come back as options with their
records attached, which is a job for the answer rather than the tool.
"""

from __future__ import annotations

import logging

from .lab import backtest as lab_backtest
from .lab import horizon as lab_horizon
from .lab import analogue as lab_analogue
from .lab import dispersion as lab_dispersion
from .lab import scenario as lab_scenario
from .lab import shelf as lab_shelf
from .lab import stress as lab_stress
from .lab.catalog import NOT_PRICED

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_tools:v1"

WEIGHT_TOLERANCE = 1e-6


def _normalise(weights: dict[str, float]) -> dict[str, float]:
    """Percent or fraction in, fraction out."""
    cleaned = {k: float(v) for k, v in (weights or {}).items() if float(v) > 0}
    total = sum(cleaned.values())
    if total > 1.5:  # given as percentages
        cleaned = {k: v / 100.0 for k, v in cleaned.items()}
    return cleaned


def lab_asset_catalog(params: dict | None = None, user_id: str | None = None) -> dict:
    """Everything the lab can price, with the span each series has."""
    assets = lab_backtest.list_assets()
    if not assets:
        return {"ok": False, "error": "no_assets_ingested"}
    return {
        "ok": True,
        "assets": [
            {
                "asset_id": a["asset_id"], "label": a["label"], "family": a["family"],
                "months_of_history": a["observations"],
                "span": f"{a['first_month']} to {a['last_month']}",
                "caveat": a["caveat"],
            }
            for a in assets
        ],
        "not_priced": NOT_PRICED,
    }


def lab_backtest_mix(params: dict | None = None, user_id: str | None = None) -> dict:
    """Measure a mix over the window its own holdings cover."""
    p = params or {}
    return lab_backtest.run_backtest(
        _normalise(p.get("weights") or {}),
        label=p.get("label") or "Your mix",
        first_month=p.get("first_month"),
        last_month=p.get("last_month"),
        trailing_months=p.get("trailing_months"),
    )


def lab_century_mix(params: dict | None = None, user_id: str | None = None) -> dict:
    """The same mix's century stand-in, 1870 onward."""
    p = params or {}
    return lab_horizon.century_view(
        _normalise(p.get("weights") or {}),
        first_year=p.get("first_year"), last_year=p.get("last_year"),
    )


def lab_stress_mix(params: dict | None = None, user_id: str | None = None) -> dict:
    """What the mix did through each named stretch."""
    run = lab_backtest.run_backtest(_normalise((params or {}).get("weights") or {}))
    if not run.get("ok"):
        return run
    return lab_stress.run_stress(run.get("monthly_path") or [])


def lab_adjust_mix(params: dict | None = None, user_id: str | None = None) -> dict:
    """Apply relative changes, taking the difference from a named holding.

    ``changes`` is asset id to delta in percentage points — ``{"gold": 5}``
    adds five points of gold. The difference comes out of ``fund_from`` if
    given, otherwise the largest holding, and the answer says which.
    """
    try:
        p = params or {}
        changes, fund_from = p.get("changes") or {}, p.get("fund_from")
        current = _normalise(p.get("weights") or {})
        if not current:
            return {"ok": False, "error": "no_current_mix"}
        deltas = {k: float(v) / 100.0 for k, v in changes.items() if v}
        if not deltas:
            return {"ok": False, "error": "no_changes"}

        known = {a["asset_id"] for a in lab_backtest.list_assets()}
        unknown = [k for k in list(deltas) + ([fund_from] if fund_from else []) if k not in known]
        if unknown:
            return {"ok": False, "error": "unknown_asset", "unknown": unknown, "supported": sorted(known)}

        updated = dict(current)
        for asset, delta in deltas.items():
            updated[asset] = max(0.0, updated.get(asset, 0.0) + delta)

        net = sum(updated.values()) - 1.0
        source = fund_from
        if abs(net) > WEIGHT_TOLERANCE:
            candidates = {
                a: w for a, w in updated.items()
                if a not in deltas and w > WEIGHT_TOLERANCE
            }
            if not candidates:
                return {
                    "ok": False, "error": "nothing_to_fund_from",
                    "detail": "Every holding is being changed, so there is nothing left to take the difference from.",
                }
            source = source or max(candidates, key=lambda a: candidates[a])
            if updated.get(source, 0.0) < net:
                return {
                    "ok": False, "error": "funding_source_too_small",
                    "detail": (
                        f"{source} holds {updated.get(source, 0.0) * 100:.0f}% and the "
                        f"change needs {net * 100:.0f}%. Name a different source or a smaller change."
                    ),
                }
            updated[source] = updated.get(source, 0.0) - net

        final = {k: round(v, 6) for k, v in updated.items() if v > WEIGHT_TOLERANCE}
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "weights": final,
            "weights_pct": {k: round(v * 100, 1) for k, v in final.items()},
            "funded_from": source,
            "funded_note": (
                None if source is None else
                f"Took {abs(net) * 100:.1f} points from {source}"
                + ("" if fund_from else ", the largest holding not being changed.")
            ),
            "result": lab_backtest.run_backtest(final),
        }
    except Exception as exc:
        log.exception("lab_adjust_mix failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def lab_explain_window(params: dict | None = None, user_id: str | None = None) -> dict:
    """Why the window is what it is, and what dropping the limiter would give."""
    try:
        current = _normalise((params or {}).get("weights") or {})
        run = lab_backtest.run_backtest(current)
        if not run.get("ok"):
            return run
        limiting = run["window"]["limited_by"]

        without = None
        remainder = {k: v for k, v in current.items() if k != limiting}
        if remainder:
            scale = sum(remainder.values())
            rescaled = {k: v / scale for k, v in remainder.items()}
            trial = lab_backtest.run_backtest(rescaled)
            if trial.get("ok"):
                without = {
                    "months": trial["window"]["months"],
                    "first_month": trial["window"]["first_month"],
                    "annualised_return": trial["annualised_return"],
                    "sharpe": trial["sharpe"],
                    "weights": rescaled,
                }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "window": run["window"],
            "limited_by": limiting,
            "limited_by_label": run["window"]["limited_by_label"],
            "without_the_limiter": without,
            "note": (
                "The window is the overlap of the holdings' histories. One short "
                "series truncates every other holding to its own length, however "
                "much history they have."
            ),
        }
    except Exception as exc:
        log.exception("lab_explain_window failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def lab_save(params: dict | None = None, user_id: str | None = None) -> dict:
    if not user_id:
        return {"ok": False, "error": "not_signed_in"}
    p = params or {}
    return lab_shelf.save_mix(
        user_id, p.get("label") or "Untitled mix", _normalise(p.get("weights") or {})
    )


def lab_list_shelf(params: dict | None = None, user_id: str | None = None) -> dict:
    if not user_id:
        return {"ok": False, "error": "not_signed_in"}
    return lab_shelf.list_mixes(user_id)


def lab_compare(params: dict | None = None, user_id: str | None = None) -> dict:
    """Several mixes side by side, in the order given, never ranked."""
    entries = (params or {}).get("mixes") or []
    if len(entries) < 2:
        return {"ok": False, "error": "need_two_mixes"}
    results = []
    for index, entry in enumerate(entries[:6]):
        weights = _normalise((entry or {}).get("weights") or {})
        results.append({
            "label": (entry or {}).get("label") or f"Mix {index + 1}",
            "position": index,
            "result": lab_backtest.run_backtest(weights),
        })
    windows = {
        (r["result"]["window"]["first_month"], r["result"]["window"]["last_month"])
        for r in results if r["result"].get("ok")
    }
    return {
        "ok": True,
        "comparisons": results,
        "common_window": len(windows) <= 1,
        "windows_differ_note": (
            None if len(windows) <= 1 else
            "These are measured over different windows because they hold series "
            "with different histories, so the figures are not comparable yet."
        ),
        "ranking": None,
    }


def lab_run_scenario(params: dict | None = None, user_id: str | None = None) -> dict:
    """What a mix does if stated returns happen. Arithmetic, not forecast."""
    p = params or {}
    result = lab_scenario.run_scenario(
        _normalise(p.get("weights") or {}),
        {k: float(v) for k, v in (p.get("shocks") or {}).items()},
        horizon_years=float(p.get("horizon_years") or 1.0),
        inflation=p.get("inflation"),
        label=p.get("label") or "Your scenario",
        rates_are_annualised=bool(p.get("rates_are_annualised", True)),
    )
    if result.get("ok"):
        result["historical_analogue"] = lab_scenario.historical_analogue(
            _normalise(p.get("weights") or {}),
            months=max(1, round(float(p.get("horizon_years") or 1.0) * 12)),
        )
    return result


def lab_scenario_templates(params: dict | None = None, user_id: str | None = None) -> dict:
    """Starting shapes for a scenario. None is a forecast."""
    return {"ok": True, "templates": lab_scenario.TEMPLATES, "refusals": lab_scenario.REFUSALS}


def lab_dispersion_range(params: dict | None = None, user_id: str | None = None) -> dict:
    """Spread of outcomes around a return the user assumed."""
    p = params or {}
    assumed = p.get("assumed_annual_return")
    if assumed is None:
        return {
            "ok": False, "error": "assumed_return_required",
            "detail": (
                "This engine supplies the shape, not the level. Ask the user what "
                "annual return they are assuming before running it."
            ),
        }
    return lab_dispersion.run_dispersion(
        _normalise(p.get("weights") or {}), float(assumed),
        horizon_years=int(p.get("horizon_years") or 10),
        paths=int(p.get("paths") or 2000),
    )


def lab_find_analogues(params: dict | None = None, user_id: str | None = None) -> dict:
    """Periods in the record that met a stated condition."""
    p = params or {}
    return lab_analogue.find_analogues(
        _normalise(p.get("weights") or {}),
        field=p.get("field") or "inflation",
        operator=p.get("operator") or ">=",
        threshold=float(p.get("threshold", 0.05)),
        window_years=int(p.get("window_years") or 10),
        country=p.get("country") or "USA",
    )
