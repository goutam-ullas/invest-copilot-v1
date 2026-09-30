"""Driver values from six sources, side by side (driver-model plan, Phase 3).

  reported          the last observation (Phase 2), horizon 0
  trend             the driver's own history faded toward the model's long run
  consensus         where the street publishes it (total revenue growth only)
  price_implied     each driver solved alone, the others at trend, so the DCF
                    equals spot (inversion.py)
  evidence_implied  direction from tagged claims (Seam B); filled by the consultation read
  user              authored at capture (Phase 4) -- null now

The pricing kernel is the existing DCF: driver paths -> growth_path and
margin_path -> `_project_scenario`. The engine owns every number here; no
model is called in this module.
"""
from __future__ import annotations

import logging
import statistics as st
from datetime import date
from typing import Any

from sqlalchemy import text

from . import model as M
from .labels import humanize_label

log = logging.getLogger(__name__)

HORIZON = 10          # paths carry their last value, so 10 covers the DCF's 5- or 10-year projection
TREND_HALF_LIFE = 3.0  # years for a growth driver to fade halfway to the long-run rate
DEFAULTS = {"pct": 0.04, "ratio": None}   # long-run growth when a driver has no history; ratios hold
FORECAST_CALIBRATION_MIN_SAMPLE = 5
FORECAST_CALIBRATION_SHRINKAGE = 0.50
FORECAST_CALIBRATION_GROWTH_THRESHOLD = 0.04
FORECAST_CALIBRATION_RATIO_THRESHOLD = 0.02
FORECAST_CALIBRATION_GROWTH_CAP = 0.04
FORECAST_CALIBRATION_RATIO_CAP = 0.02
_REVENUE_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "Revenue",
)

_MARGIN_DEFS = {
    "operating_margin": "GAAP operating income divided by revenue; this is the default filed margin basis.",
    "non_gaap_operating_margin": "Non-GAAP operating income divided by revenue, bridged to the cash margin the kernel prices.",
    "adjusted_ebitda_margin": "Adjusted EBITDA divided by revenue for Dawo's pricing model, bridged to the cash margin the kernel prices.",
    "ebitda_margin": "EBITDA divided by revenue, bridged to the cash margin the kernel prices.",
}


def _definition_for_driver(driver: dict, structure: dict) -> dict[str, str] | None:
    did = str(driver.get("id") or "")
    unit = driver.get("unit") or "pct"
    label = humanize_label(driver.get("label"), did)
    kind = str(driver.get("kind") or "").lower()
    history_source = str(driver.get("history_source") or "")
    if unit == "ratio":
        basis = str(structure.get("margin_basis") or "")
        text = _MARGIN_DEFS.get(did)
        if not text and did == basis:
            text = _MARGIN_DEFS.get(basis)
        if not text:
            l = str(driver.get("label") or did).lower()
            if "expense" in l or "cost" in l:
                text = "Cost or expense divided by revenue; higher values reduce the priced margin."
            elif "margin" in l or "rate" in l:
                text = "Ratio divided by revenue in Dawo's pricing model; the source basis is shown in the observation basis."
        if text:
            return {"text": text, "denominator": "revenue", "basis": basis or did}
        return {
            "text": f"{label} as a ratio. The denominator and source basis must be confirmed in the observation basis before comparing it across sources.",
            "denominator": "source-stated denominator",
            "basis": basis or did,
        }
    if unit != "pct":
        return None
    if did == "revenue_growth":
        return {
            "text": "Year-over-year total revenue growth from the company's reported revenue base.",
            "denominator": "prior-period total revenue",
            "basis": history_source or "company_facts",
        }
    if kind == "growth" or did.endswith("_growth"):
        denominator = "prior-period segment revenue" if history_source == "company_segments" else "prior-period company-reported KPI level"
        return {
            "text": f"Year-over-year growth in {label}; expressed as a decimal rate and tied to the source named in the observation basis.",
            "denominator": denominator,
            "basis": history_source or did,
        }
    if kind in {"volume", "mix"}:
        return {
            "text": f"Year-over-year change in {label}; used as the volume or mix component of the segment growth expression.",
            "denominator": "prior-period reported volume or mix base",
            "basis": history_source or did,
        }
    if kind in {"price", "rate"}:
        return {
            "text": f"Year-over-year change in {label}; used as the price, yield, or take-rate component of the segment growth expression.",
            "denominator": "prior-period reported price, yield, or rate base",
            "basis": history_source or did,
        }
    if kind == "cost":
        return {
            "text": f"Year-over-year change in {label}; higher values reduce the priced margin when used as a cost driver.",
            "denominator": "prior-period reported cost base",
            "basis": history_source or did,
        }
    if "margin" in label.lower():
        return {
            "text": f"Change in {label}; the denominator must be confirmed in the observation basis before comparing it across sources.",
            "denominator": "source-stated denominator",
            "basis": history_source or did,
        }
    return {
        "text": f"Change in {label}; expressed as a decimal rate and tied to the source named in the observation basis.",
        "denominator": "prior-period reported base",
        "basis": history_source or did,
    }


# ---------------------------------------------------------------------------
# Pricing context and kernel
# ---------------------------------------------------------------------------
def pricing_context(symbol: str, conn, region: str = "us") -> dict[str, Any] | None:
    """Historicals, WACC, spot and the model's own baseline price and paths."""
    try:
        from ..forward_model import _extract_historical, _compute_wacc, _project_scenario
        from ..analyst_tools import _fetch_market_cap
        from ..expectations.expectations_inversion import _fetch_spot
        sym = symbol.upper()
        hist = _extract_historical(sym, conn)
        if not hist:
            return None
        mcap = _fetch_market_cap(sym, conn)
        wacc_d = _compute_wacc(sym, conn, mcap, historical=hist) or {}
        wacc = wacc_d.get("wacc")
        if not wacc:
            return None
        # ONE KERNEL. The forward-model DCF and the published spine choose the
        # same sector multiple; the spine then applies the per-sector scale
        # committed in Phase 0 and the forward model did not. Read the multiple
        # the projection chose for itself, scale it the same way, and price
        # everything here with that terminal, so "what the price needs" is
        # measured against the fair value the product publishes.
        from ..forward_model import _exit_mult_scale_for_sector, _clamp
        probe = _project_scenario(hist, "base", None, wacc=wacc) or {}
        used = probe.get("exit_multiple_used")
        scale = _exit_mult_scale_for_sector(hist.get("sector"))
        assumptions = None
        terminal = {"sector": hist.get("sector"), "multiple": used, "scale": scale}
        if used and scale and abs(scale - 1.0) > 1e-9:
            assumptions = {"exit_multiple": _clamp(float(used) * float(scale), 5.0, 30.0)}
            terminal["effective"] = assumptions["exit_multiple"]
        base = _project_scenario(hist, "base", None, wacc=wacc, assumptions=assumptions, return_projection=True) or {}
        spot = _fetch_spot(conn, sym, region)
        stamp = kernel_stamp(sym, conn, region, hist, mcap, wacc_d, base, terminal, spot)
        return {"symbol": sym, "hist": hist, "wacc": float(wacc), "spot": float(spot) if spot else None,
                "baseline_price": base.get("implied_price"), "baseline": base, "assumptions": assumptions,
                "terminal": terminal, "model_paths": model_paths(base), "stamp": stamp}
    except Exception as e:
        log.warning("pricing_context(%s): %s", symbol, e)
        return None


def enrich_pricing_context(symbol: str, conn, structure: dict, ctx: dict[str, Any] | None,
                           region: str = "us") -> dict[str, Any] | None:
    """Attach every driver-layer kernel input shared by reads, frontiers, and reprices.

    The base DCF context owns the price spine. The driver layer adds the fitted
    growth fade priors and the source-margin-to-cash-margin bridge. If one path
    has these extras and another does not, the same driver value can price
    differently, which makes the read and frontier contradict each other.
    """
    if not ctx:
        return ctx
    meta: dict[str, Any] = {}
    try:
        from .fade import load_priors
        priors = load_priors(conn)
        ctx["fade_priors"] = priors
        fitted = sorted({str(p.get("fitted_at")) for p in priors if isinstance(p, dict) and p.get("fitted_at")})
        meta["fade_priors"] = {"count": len(priors), "fitted_at": fitted[-1] if fitted else None}
    except Exception as e:
        log.debug("enrich_pricing_context(%s): fade priors: %s", symbol, e)
        meta["fade_priors"] = {"error": str(e)[:120]}
    try:
        from . import margin_basis as MB
        basis = MB.basis_of(structure)
        ratios = MB.bridge_ratios(symbol.upper(), conn)
        ctx["margin_bridge"] = {"basis": basis, "ratios": ratios}
        meta["margin_bridge"] = {"basis": basis, "ratios": ratios}
    except Exception as e:
        log.debug("enrich_pricing_context(%s): margin bridge: %s", symbol, e)
        meta["margin_bridge"] = {"error": str(e)[:120]}
    ctx["driver_kernel_context"] = meta
    return ctx


def kernel_stamp(symbol: str, conn, region: str, hist: dict, mcap, wacc_d: dict, base: dict, terminal: dict,
                 spot) -> dict[str, Any]:
    """Every input the kernel priced with, in one record, so a move in the
    numbers is attributable in one query. The gap round found the common
    growth deltas had moved ~10 points within a day with the code proven
    stable and no stored input to blame; this is what was missing."""
    from datetime import datetime, timezone
    st: dict[str, Any] = {"computed_at": datetime.now(timezone.utc).isoformat(), "code": _code_version()}
    try:
        row = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol = :s AND region = :r ORDER BY ts DESC LIMIT 1"),
                           {"s": symbol, "r": region}).fetchone()
        st["spot"] = float(spot) if spot else None
        st["spot_date"] = str(row[0])[:10] if row else None
    except Exception:
        conn.rollback()
        st["spot"] = float(spot) if spot else None
    st["market_cap"] = mcap
    st["wacc"] = {k: wacc_d.get(k) for k in ("wacc", "cost_of_equity", "wacc_method", "beta", "risk_free", "erp",
                                              "size_premium", "cost_of_debt_used", "debt_weight")}
    try:
        from ..symbol_beta import latest_levered_beta
        st["wacc"]["beta_source"] = "levered_beta_table" if latest_levered_beta(symbol, region=region, max_age_days=45) is not None else "volatility_proxy_fallback"
    except Exception:
        st["wacc"]["beta_source"] = "unknown"
    st["terminal"] = dict(terminal or {})
    st["terminal"]["growth"] = base.get("terminal_growth")
    st["terminal"]["growth_capped_at_rf"] = base.get("terminal_growth_capped_at_rf")
    st["baseline"] = {k: base.get(k) for k in ("implied_price", "capex_pct_revenue", "effective_tax_rate", "nwc_delta_pct_revenue",
                                                "share_dilution_annual", "ebitda_margin_y1", "ebitda_margin_y5", "revenue_cagr", "margin_ceiling")}
    st["hist"] = {k: hist.get(k) for k in ("years_available", "data_quality", "latest_revenue", "shares_outstanding", "hist_roic",
                                            "rev_cagr_5y", "ebitda_margin_latest", "ebitda_margin_max", "sector", "oi_source_concept",
                                            "book_tax_rate", "cash_tax_rate", "filed_share_drift")}
    return st


def _code_version() -> str:
    import os as _os
    v = _os.getenv("GIT_SHA") or _os.getenv("FLY_IMAGE_REF") or _os.getenv("VERCEL_GIT_COMMIT_SHA")
    if v:
        return str(v)[-40:]
    try:
        import subprocess
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def model_paths(projection: dict) -> dict[str, list[float]]:
    """The DCF's own per-year growth and margin, read back from its projection."""
    def find(node):
        if isinstance(node, list) and node and isinstance(node[0], dict) and "growth" in node[0] and "margin" in node[0]:
            return node
        if isinstance(node, dict):
            for v in node.values():
                hit = find(v)
                if hit:
                    return hit
        return None
    years = find(projection) or []
    return {"growth_path": [float(y["growth"]) for y in years], "margin_path": [float(y["margin"]) for y in years]}


def price_paths(ctx: dict, growth_path: list[float | None], margin_path: list[float | None], *,
                wacc: float | None = None, assumptions: dict | None = None) -> float | None:
    """The DCF price for explicit paths. A None year falls back to the model's
    own value for that year, so partial knowledge degrades to today's model.
    `wacc` and `assumptions` override the context's for the non-operating
    levers (the discount rate, the exit multiple; register 78)."""
    from ..forward_model import _project_scenario
    mp = ctx.get("model_paths") or {}
    g = [x if x is not None else (mp["growth_path"][i] if i < len(mp.get("growth_path", [])) else None)
         for i, x in enumerate(growth_path)]
    m = [x if x is not None else (mp["margin_path"][i] if i < len(mp.get("margin_path", [])) else None)
         for i, x in enumerate(margin_path)]
    a = dict(ctx.get("assumptions") or {})
    if assumptions:
        a.update(assumptions)
    try:
        out = _project_scenario(ctx["hist"], "base", None, wacc=(ctx["wacc"] if wacc is None else float(wacc)), assumptions=a or None,
                                growth_path=[x for x in g] if any(x is not None for x in g) else None,
                                margin_path=m if any(x is not None for x in m) else None) or {}
        p = out.get("implied_price")
        return float(p) if p else None
    except Exception as e:
        log.warning("price_paths: %s", e)
        return None


def kernel_margin_path(ctx: dict, structure: dict, margin_path: list) -> list:
    """The structure's stated margin -> the cash EBITDA margin the kernel prices
    (register 76). Without a bridge in the context the path passes as it is."""
    br = ctx.get("margin_bridge")
    if not br:
        return margin_path
    from . import margin_basis as MB
    return MB.bridge_path(margin_path, br.get("basis") or MB.basis_of(structure), br.get("ratios") or {})


def price_drivers(ctx: dict, structure: dict, driver_paths: dict[str, list[float | None]], *,
                  wacc: float | None = None, assumptions: dict | None = None) -> float | None:
    paths = M.project_paths(structure, driver_paths, horizon=HORIZON)
    overrides: dict[str, Any] = {}
    if wacc is not None:
        overrides["wacc"] = wacc
    if assumptions is not None:
        overrides["assumptions"] = assumptions
    return price_paths(ctx, paths["growth_path"], kernel_margin_path(ctx, structure, paths["margin_path"]), **overrides)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------
def observations(symbol: str, conn, region: str = "us") -> dict[str, list[dict]]:
    """{driver_id: [{period_end, value, cadence, source, unit, quote}, ...]} newest last."""
    rows = conn.execute(text("""
        SELECT driver_id, period_end, value, cadence, source, unit, source_ref, quote, dated_at FROM driver_kpi_observations
        WHERE symbol = :s AND region = :r ORDER BY driver_id, period_end"""), {"s": symbol.upper(), "r": region}).fetchall()
    out: dict[str, list[dict]] = {}
    for did, pe, v, cad, src, unit, ref, quote, dated_at in rows:
        out.setdefault(did, []).append({
            "period_end": str(pe)[:10],
            "value": float(v),
            "cadence": cad,
            "source": src,
            "unit": unit,
            "source_ref": ref,
            "quote": quote,
            "dated_at": str(dated_at)[:10] if dated_at else None,
        })
    return out


_SOURCE_RANK = {"xbrl": 0, "fmp_statement": 1, "company_segments": 2, "filing": 3, "press_release": 4, "transcript": 5, "derived": 6}


def _display_observation_issue(driver: dict | None, observation: dict) -> str | None:
    if not driver:
        return None
    try:
        from .repair import _bad_observation_reason

        return _bad_observation_reason(
            driver,
            observation.get("value"),
            observation.get("unit") or driver.get("unit"),
            observation.get("source"),
            observation.get("quote"),
        )
    except Exception as e:
        log.debug("display observation validation skipped for %s: %s", driver.get("id"), e)
        return None


def _invalid_observation_detail(observation: dict, reason: str) -> dict[str, Any]:
    return {k: v for k, v in {
        "period_end": observation.get("period_end"),
        "cadence": observation.get("cadence"),
        "source": observation.get("source"),
        "source_ref": observation.get("source_ref"),
        "value": observation.get("value"),
        "reason": reason,
    }.items() if v is not None}


def _valid_display_observations(obs: list[dict], driver: dict | None) -> tuple[list[dict], list[dict[str, Any]]]:
    if not driver:
        return obs, []
    valid: list[dict] = []
    invalid: list[dict[str, Any]] = []
    for o in obs:
        reason = _display_observation_issue(driver, o)
        if reason:
            invalid.append(_invalid_observation_detail(o, reason))
        else:
            valid.append(o)
    return valid, invalid


def _invalid_observation_summary(invalid: list[dict[str, Any]], reported_period: str | None = None) -> dict[str, Any]:
    if not invalid:
        return {"rows": [], "reason_counts": {}}
    rp = str(reported_period or "")[:10]

    def _rank(item: dict[str, Any]) -> tuple[int, str, int]:
        pe = str(item.get("period_end") or "")[:10]
        newer = 1 if rp and pe > rp else 0
        return (newer, pe, -_SOURCE_RANK.get(item.get("source"), 9))

    rows = sorted(invalid, key=_rank, reverse=True)
    counts: dict[str, int] = {}
    for item in invalid:
        reason = str(item.get("reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return {
        "rows": rows[:5],
        "reason_counts": dict(sorted(counts.items())),
        "latest": rows[0] if rows else None,
        "n": len(invalid),
    }


def reported_value(obs: list[dict], driver: dict | None = None) -> tuple[float | None, dict]:
    """The last print: the observation for the NEWEST period. At that period a
    full-year figure beats a quarterly one and a statement beats a document.
    (The first rule preferred any annual figure within fifteen months, so a
    January fiscal year hid the July quarter's print.)"""
    if not obs:
        return None, {"basis": "no observations"}
    usable, invalid = _valid_display_observations(obs, driver)
    if not usable:
        summary = _invalid_observation_summary(invalid)
        return None, {
            "basis": "no valid observations; invalid source rows were suppressed",
            "validation_status": "no_valid_observations",
            "skipped_invalid_observations": summary["rows"],
            "invalid_observation_reason_counts": summary["reason_counts"],
            "latest_invalid_observation": summary["latest"],
            "n_invalid_observations": summary["n"],
        }
    latest = max(o["period_end"] for o in usable)
    at = [o for o in usable if o["period_end"] == latest]
    a = min(at, key=lambda o: (0 if o.get("cadence") == "annual" else 1, _SOURCE_RANK.get(o.get("source"), 9)))
    what = "annual observation" if a.get("cadence") == "annual" else "quarterly print"
    meta = {"basis": f"{what} for {a['period_end']} ({a['source']})", "period_end": a["period_end"],
            "cadence": a.get("cadence"), "source": a.get("source"), "source_ref": a.get("source_ref")}
    if invalid:
        summary = _invalid_observation_summary(invalid, a.get("period_end"))
        meta["skipped_invalid_observations"] = summary["rows"]
        meta["invalid_observation_reason_counts"] = summary["reason_counts"]
        meta["latest_invalid_observation"] = summary["latest"]
        meta["n_invalid_observations"] = summary["n"]
        meta["validation_status"] = "valid_after_suppressing_invalid_rows"
    return a["value"], {k: v for k, v in meta.items() if v is not None}


def growth_bounds(ctx: dict | None = None) -> tuple[float, float]:
    """The kernel's own base-growth floor and ceiling (forward_model.GROWTH_CAPS),
    the same bounds the spine applies to its prior. One kernel: a driver's
    neutral trend may not start outside the range the model itself will
    project. DRIVER_TREND_GROWTH_CAP overrides the ceiling."""
    import os as _os
    try:
        from ..forward_model import GROWTH_CAPS
        lo, hi = GROWTH_CAPS.get("base", (-0.10, 0.40))
    except Exception:
        lo, hi = -0.10, 0.40
    env = _os.getenv("DRIVER_TREND_GROWTH_CAP")
    if env:
        try:
            hi = float(env)
        except ValueError:
            pass
    return float(lo), float(hi)


def _bounded_start(level: float, ctx: dict) -> tuple[float, str | None]:
    lo, hi = growth_bounds(ctx)
    if level > hi:
        return hi, f"the last print ({level:+.1%}) is above the model's {hi:+.0%} growth ceiling; the trend starts at the ceiling"
    if level < lo:
        return lo, f"the last print ({level:+.1%}) is below the model's {lo:+.0%} growth floor; the trend starts at the floor"
    return level, None


def trend_path(driver: dict, obs: list[dict], ctx: dict, segment_hint: float | None = None) -> tuple[list[float | None], dict]:
    """The neutral path. Growth drivers fade from the last reported level toward
    the model's long-run rate with a three-year half-life; ratio drivers hold
    at the last reported level. A driver with no history takes the segment's
    growth when it is the segment's first driver (the decomposition is then
    'carried' by it, said so in the basis), else zero change."""
    unit = driver.get("unit") or "pct"
    last, basis = reported_value(obs, driver=driver)
    long_run = float((ctx.get("baseline") or {}).get("terminal_growth") or DEFAULTS["pct"])
    if unit == "ratio":
        if last is None:
            return [None] * HORIZON, {"basis": "no observations; the model's own margin path applies"}
        # A ratio held flat at the last print is a stronger claim than the spine
        # makes: its own margin path expands or contracts from the same start.
        # Carry the spine's year-on-year margin DELTA onto the last print, so a
        # gross margin or a cost ratio moves the way the model's operating
        # margin moves (fix plan, step 3; AMZN's delta swung 25 points on this).
        mp = (ctx.get("model_paths") or {}).get("margin_path") or []
        if len(mp) >= 2 and mp[0] is not None:
            sign = -1.0 if (driver.get("kind") == "cost") else 1.0
            path = [max(0.0, min(1.0, last + sign * (float(mp[min(t, len(mp) - 1)]) - float(mp[0])))) for t in range(HORIZON)]
            return path, {"basis": f"{basis['basis']}, then moving by the model's own margin path "
                                   f"({mp[0]:.1%} -> {mp[min(HORIZON - 1, len(mp) - 1)]:.1%})", "level": last, "follows_model_margin": True}
        return [last] * HORIZON, {"basis": f"held at the last reported level; {basis['basis']}", "level": last}
    if last is None:
        if segment_hint is not None:
            start, note = _bounded_start(float(segment_hint), ctx)
            h, hb = _half_life(start, ctx)
            return [start * (0.5 ** (t / h)) + long_run * (1 - 0.5 ** (t / h))
                    for t in range(HORIZON)], {"basis": "no observations; carries the segment's own revenue growth "
                                                       f"({segment_hint:+.1%}) fading to {long_run:.1%} with {hb}" + (f"; {note}" if note else ""),
                                               "carried": True, "start": start, "half_life": h, **({"capped_from": segment_hint} if note else {})}
        return [0.0] * HORIZON, {"basis": "no observations; held at zero change (unobserved decomposition)", "unobserved": True}
    # A neutral trend does not extrapolate a hyper-growth print: the start is
    # bounded by the kernel's own growth ceiling (NVIDIA's Data Center line
    # printed +68% and, fading over three years, priced the name at 20x spot).
    # The print stays in the reported column; the cap is said here.
    start, note = _bounded_start(float(last), ctx)
    h, hb = _half_life(start, ctx)
    path = [start * (0.5 ** (t / h)) + long_run * (1 - 0.5 ** (t / h)) for t in range(HORIZON)]
    return path, {"basis": f"{basis['basis']}, fading to the model's long-run {long_run:.1%} with {hb}" + (f"; {note}" if note else ""),
                  "start": start, "long_run": long_run, "half_life": h, **({"capped_from": last} if note else {})}


def _half_life(start: float | None, ctx: dict) -> tuple[float, str]:
    """The fade's half-life for a path starting at `start`: the fitted base rate
    for that starting bin when priors are on the context (register 74), else
    the model's default. The bar and the trend share this rule, so a solved
    level and a typed level still mean the same thing."""
    from .fade import half_life_for
    return half_life_for(start, ctx.get("fade_priors"))


def fade_path(level: float, ctx: dict, unit: str = "pct") -> list[float]:
    """A level the way trend treats it: a growth rate is the FIRST year's
    rate, fading to the model's long run with the trend half-life; a ratio
    holds. This is what a person means by 'units grow 40%' -- 40% now, not
    40% for ten years -- and it is the path the inversion solves for, so a
    solved level and a typed level mean the same thing."""
    if unit == "ratio":
        return [float(level)] * HORIZON
    long_run = float((ctx.get("baseline") or {}).get("terminal_growth") or DEFAULTS["pct"])
    h, _ = _half_life(float(level), ctx)
    return [float(level) * (0.5 ** (t / h)) + long_run * (1 - 0.5 ** (t / h)) for t in range(HORIZON)]


def hold_then_fade(level: float, years: float, ctx: dict) -> list[float]:
    """The duration question's path: the level held for `years` (a fraction of a
    year blends), then fading from it on the base rate (register 74)."""
    long_run = float((ctx.get("baseline") or {}).get("terminal_growth") or DEFAULTS["pct"])
    h, _ = _half_life(float(level), ctx)
    out: list[float] = []
    for t in range(HORIZON):
        if t + 1 <= years:
            out.append(float(level))
        else:
            elapsed = max(0.0, (t + 1) - years)      # years into the fade at year t+1 (may be fractional)
            out.append(float(level) * (0.5 ** (elapsed / h)) + long_run * (1 - 0.5 ** (elapsed / h)))
    return out


def _forecast_bias_threshold(driver: dict) -> float:
    return FORECAST_CALIBRATION_RATIO_THRESHOLD if (driver.get("unit") or "") == "ratio" else FORECAST_CALIBRATION_GROWTH_THRESHOLD


def _forecast_bias_cap(driver: dict) -> float:
    return FORECAST_CALIBRATION_RATIO_CAP if (driver.get("unit") or "") == "ratio" else FORECAST_CALIBRATION_GROWTH_CAP


def _apply_forecast_bias_adjustment(
    symbol: str,
    conn,
    region: str,
    driver: dict,
    path: list[float | None],
    basis: dict,
    ctx: dict,
) -> tuple[list[float | None], dict]:
    """Conservatively feed resolved trend-forecast errors into the next trend.

    This is deliberately smaller than the observed error: apply half the bias,
    cap it, and fade growth adjustments back toward zero. The gate still
    reports the full bias; the model only consumes a bounded correction.
    """
    unit = str(driver.get("unit") or "").lower()
    # Calibration deltas are additive rates. Applying them to revenue, users,
    # dollars, or any other absolute unit silently turns an absolute error into
    # a percentage-point adjustment. That produced nonsensical million-percent
    # bias claims and could distort the trend even though the correction was
    # capped. Absolute drivers need a unit-specific calibration model.
    if unit not in {"pct", "ratio"}:
        return path, basis
    did = str(driver.get("id") or "")
    if not did or not path or all(v is None for v in path):
        return path, basis
    try:
        from . import forecast_ledger as FL

        cal = FL.trend_calibration_for_driver(
            conn,
            symbol,
            region,
            did,
            min_sample=FORECAST_CALIBRATION_MIN_SAMPLE,
            unit=unit,
        )
    except Exception as e:
        log.debug("trend calibration adjustment %s/%s: %s", symbol, did, e)
        return path, basis
    if not cal or not FL.calibration_is_plausible(cal, unit):
        return path, basis
    bias = float(cal.get("bias") or 0.0)
    threshold = _forecast_bias_threshold(driver)
    if abs(bias) < threshold:
        return path, basis
    cap = _forecast_bias_cap(driver)
    applied = max(-cap, min(cap, bias * FORECAST_CALIBRATION_SHRINKAGE))
    if abs(applied) < 1e-9:
        return path, basis

    adjusted: list[float | None] = []
    if unit == "ratio":
        adjusted = [None if v is None else max(0.0, min(1.0, float(v) + applied)) for v in path]
        decay_word = "applied across the ratio path"
    else:
        start = next((float(v) for v in path if v is not None), None)
        if start is None:
            return path, basis
        half_life = float(basis.get("half_life") or _half_life(start, ctx)[0] or TREND_HALF_LIFE)
        lo, hi = growth_bounds(ctx)
        adjusted = [
            None if v is None else max(lo, min(hi, float(v) + applied * (0.5 ** (i / half_life))))
            for i, v in enumerate(path)
        ]
        decay_word = f"fading on a {half_life:.1f}-year half-life"

    out_basis = dict(basis)
    out_basis["basis"] = (
        f"{basis.get('basis') or 'trend path'}; adjusted {applied:+.1%} at year one "
        f"for resolved trend forecast bias ({bias:+.1%} average error over {cal['n']} resolved observations), {decay_word}"
    )
    out_basis["forecast_calibration"] = {
        "scope": cal.get("scope"),
        "n": cal.get("n"),
        "bias": cal.get("bias"),
        "mae": cal.get("mae"),
        "applied": round(applied, 4),
        "shrinkage": FORECAST_CALIBRATION_SHRINKAGE,
        "cap": cap,
        "threshold": threshold,
    }
    return adjusted, out_basis


def consensus_growth(symbol: str, conn, ctx: dict) -> tuple[list[float | None], dict]:
    """Total revenue growth from the street's annual revenue estimates, chained
    from the latest reported revenue. Only the total structure can use it."""
    try:
        rows = conn.execute(text("""
            SELECT period_end, rev_est_mean FROM consensus_estimates
            WHERE symbol = :s AND rev_est_mean IS NOT NULL AND rev_est_mean > 0
            ORDER BY period_end, fetched_at DESC"""), {"s": symbol.upper()}).fetchall()
    except Exception:
        conn.rollback()
        return [None] * HORIZON, {"basis": "no consensus table"}
    est: dict[str, float] = {}
    for pe, v in rows:
        est.setdefault(str(pe)[:10], float(v))
    rev0 = float((ctx.get("hist") or {}).get("latest_revenue") or 0)
    if not est or not rev0:
        return [None] * HORIZON, {"basis": "no revenue estimates"}
    est, scale_basis = _scale_consensus_revenue_to_model_currency(symbol, conn, est, rev0)
    # annual estimates: keep one per fiscal year ahead (12-month spacing)
    fys = sorted(pe for pe in est if date.fromisoformat(pe) > date.today() - __import__("datetime").timedelta(days=200))
    chain, prev, used = [], rev0, []
    last_pe = None
    for pe in fys:
        if last_pe and (date.fromisoformat(pe) - date.fromisoformat(last_pe)).days < 300:
            continue
        chain.append(est[pe] / prev - 1.0); prev = est[pe]; used.append(pe); last_pe = pe
        if len(chain) >= 3:
            break
    if not chain:
        return [None] * HORIZON, {"basis": "no forward annual estimates"}
    basis = f"street revenue estimates for {', '.join(used)} chained from the latest reported revenue"
    if scale_basis:
        basis += f"; {scale_basis}"
    return chain + [None] * (HORIZON - len(chain)), {"basis": basis, "periods": used,
                                                     **({"revenue_scale_basis": scale_basis} if scale_basis else {})}


def _scale_consensus_revenue_to_model_currency(symbol: str, conn, est: dict[str, float],
                                               rev0: float) -> tuple[dict[str, float], str | None]:
    """Convert local-currency consensus revenue to the model's revenue unit.

    `consensus_estimates` has no currency column. For ADRs and non-US filers,
    FMP commonly stores revenue estimates in the reporting currency while the
    valuation kernel uses USD facts. Only scale when the mismatch is obvious
    and the company facts contain same-period USD and local-currency revenue.
    """
    if not est or rev0 <= 0:
        return est, None
    first_est = est[sorted(est)[0]]
    if first_est <= rev0 * 5.0:
        return est, None
    try:
        rows = conn.execute(text("""
            SELECT period_end, unit, value
            FROM company_facts
            WHERE symbol = :s
              AND concept IN ({})
              AND unit IS NOT NULL
              AND value IS NOT NULL
              AND value > 0
            ORDER BY period_end DESC
        """.format(", ".join(f"'{c}'" for c in _REVENUE_CONCEPTS))), {"s": symbol.upper()}).fetchall()
    except Exception:
        conn.rollback()
        return est, None
    by_period: dict[str, dict[str, float]] = {}
    for pe, unit, value in rows:
        key = str(pe)[:10]
        by_period.setdefault(key, {})
        u = str(unit or "").upper()
        if u not in by_period[key]:
            by_period[key][u] = float(value)
    for pe in sorted(by_period, reverse=True):
        units = by_period[pe]
        usd = units.get("USD")
        locals_ = [(u, v) for u, v in units.items() if u != "USD" and v > 0]
        if not usd or not locals_:
            continue
        unit, local = max(locals_, key=lambda kv: kv[1])
        ratio = usd / local
        if not (0.001 <= ratio <= 1.0):
            continue
        scaled_first = first_est * ratio
        if not (rev0 * 0.2 <= scaled_first <= rev0 * 5.0):
            continue
        return {k: v * ratio for k, v in est.items()}, (
            f"consensus revenue converted from {unit} to USD using {pe} company-reported revenue bridge"
        )
    return est, None


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------
def build_table(symbol: str, conn, structure: dict, ctx: dict, region: str = "us") -> dict[str, Any]:
    """Every driver x source, with the basis that produced each value."""
    obs = observations(symbol, conn, region)
    layer = M.segment_layer_from_data(symbol, conn)
    seg_growth = M.reported_segment_growth(layer)
    drivers = M.all_drivers(structure)
    table: dict[str, dict[str, Any]] = {}
    trend: dict[str, list[float | None]] = {}
    for d in drivers:
        did = d["id"]
        seg = d.get("segment")
        hint = None
        first_in_segment = False
        if seg:
            segd = next((s for s in structure.get("segments") or [] if s.get("id") == seg), None)
            first_in_segment = bool(segd and (segd.get("drivers") or [{}])[0].get("id") == did)
            g = seg_growth.get(f"{seg}_growth") or {}
            if g and first_in_segment and (d.get("unit") or "pct") == "pct":
                hint = g[max(g)]
        # A driver whose history is the financial statements takes only statement
        # observations: a release sentence about a SEGMENT's gross margin (Apple's
        # Services at 75%) must not stand in for the consolidated line.
        # A segment's own growth line is the exception (register 75): a release
        # quarterly print naming that segment is the segment's growth, three
        # quarters newer than the 10-K's annual figure, and the copyist's
        # segment guard already keeps company-wide sentences off it.
        d_obs = obs.get(did, [])
        seg_growth_line = bool(seg) and (d.get("unit") or "pct") == "pct" and d.get("history_source") == "company_segments"
        if (d.get("unit") or "pct") == "ratio" or (d.get("history_source") in ("xbrl", "company_segments") and not seg_growth_line):
            stmt = [o for o in d_obs if o.get("source") in ("xbrl", "fmp_statement", "company_segments")]
            d_obs = stmt or d_obs
        rep_v, rep_b = reported_value(d_obs, driver=d)
        tp, tb = trend_path(d, d_obs, ctx, segment_hint=hint)
        tp, tb = _apply_forecast_bias_adjustment(symbol, conn, region, d, tp, tb, ctx)
        trend[did] = tp
        definition = _definition_for_driver(d, structure)
        table[did] = {"label": humanize_label(d.get("label"), did), "unit": d.get("unit") or "pct", "kind": d.get("kind"),
                      "segment": seg, "history_source": d.get("history_source"),
                      **({"definition": definition} if definition else {}),
                      "reported": {"value": rep_v, **rep_b, "n_observations": len(obs.get(did, []))},
                      "trend": {"path": tp, **tb},
                      "consensus": {"path": [None] * HORIZON, "basis": "the street does not publish this driver"},
                      "price_implied": {"value": None, "basis": "not solved"},
                      "evidence_implied": {"lean": None, "basis": "no tagged claims"},
                      "user": {"value": None, "basis": "authored at capture (Phase 4)"}}
    # The street's total revenue growth is carried on every read (2026-09-13):
    # a segment driver has no street path of its own, but the reader still
    # wants the model's path beside the street's, named as the total.
    cp, cb = consensus_growth(symbol, conn, ctx)
    street_total = {"path": cp, **cb}
    if "revenue_growth" in table:
        table["revenue_growth"]["consensus"] = {"path": cp, **cb}
    effective, carried = effective_structure(structure, table, trend, seg_growth, ctx)
    trend_price = price_drivers(ctx, effective, trend)
    return {"symbol": symbol.upper(), "drivers": table, "trend_paths": trend, "trend_price": trend_price,
            "effective_structure": effective, "carried": carried, "stamp": ctx.get("stamp"),
            "spot": ctx.get("spot"), "baseline_price": ctx.get("baseline_price"), "street_total": street_total}


def effective_structure(structure: dict, table: dict, trend: dict[str, list[float | None]],
                        seg_growth: dict[str, dict[str, float]], ctx: dict) -> tuple[dict, dict[str, dict]]:
    """A decomposition you have not observed cannot be priced. A segment with
    any unobserved driver is CARRIED by its own reported revenue growth: its
    growth expression becomes that single quantity, the unobserved drivers'
    trend is marked unpriceable, and the carry is recorded. The margin
    expression is treated the same way: any unobserved margin driver and the
    model's own margin path applies. Nothing falls silently to a default."""
    import copy
    eff = copy.deepcopy(structure)
    carried: dict[str, dict] = {}
    long_run = float((ctx.get("baseline") or {}).get("terminal_growth") or DEFAULTS["pct"])
    for seg in eff.get("segments") or []:
        dids = [d["id"] for d in seg.get("drivers") or []]
        unobserved = [d for d in dids if table[d]["reported"].get("value") is None]
        if not unobserved:
            continue
        g = seg_growth.get(f"{seg['id']}_growth") or {}
        carrier = f"{seg['id']}_growth"
        if g:
            last = g[max(g)]
            start, note = _bounded_start(float(last), ctx)
            path = [start * (0.5 ** (t / TREND_HALF_LIFE)) + long_run * (1 - 0.5 ** (t / TREND_HALF_LIFE)) for t in range(HORIZON)]
            basis = f"segment revenue growth {last:+.1%} (latest fiscal year) fading to {long_run:.1%}" + (f"; {note}" if note else "")
        else:
            mg = (ctx.get("model_paths") or {}).get("growth_path") or []
            path = [(mg[t] if t < len(mg) else (mg[-1] if mg else None)) for t in range(HORIZON)]
            basis = "no segment history either; this segment takes the model's own growth path"
        seg["drivers"] = [{"id": carrier, "label": f"{seg.get('label') or seg['id']} revenue growth", "unit": "pct",
                           "kind": "growth", "history_source": "company_segments", "carrier": True}]
        seg["growth_expr"] = carrier
        trend[carrier] = path
        for d in dids:
            if d == carrier:
                table[d]["trend"] = {"path": path, "basis": basis, "carried": True}
                continue
            table[d]["trend"] = {"path": [None] * HORIZON, "basis": f"unobserved; this segment is carried by its reported "
                                                                    f"revenue growth until {', '.join(unobserved)} are observed",
                                 "unpriceable": True}
            trend[d] = [None] * HORIZON
        carried[seg["id"]] = {"carrier": carrier, "unobserved": unobserved, "basis": basis}
    mids = [d["id"] for d in eff.get("margin_drivers") or []]
    if any(table[m]["reported"].get("value") is None for m in mids):
        unobserved = [m for m in mids if table[m]["reported"].get("value") is None]
        eff["margin_drivers"] = []
        eff["margin_expr"] = "0 * 0 + margin_placeholder"     # never evaluable -> None -> the model's own margin path
        for m in mids:
            table[m]["trend"] = {"path": [None] * HORIZON, "basis": f"unobserved margin driver ({', '.join(unobserved)}); "
                                                                    f"the model's own margin path applies", "unpriceable": True}
            trend[m] = [None] * HORIZON
        carried["margin"] = {"unobserved": unobserved, "basis": "the model's own margin path applies"}
    return eff, carried


def persist_values(conn, symbol: str, model_version: int, table: dict, region: str = "us") -> int:
    """driver_values rows: reported (horizon 0), trend, consensus, price_implied
    per year where a value exists. Replaces the previous run for this version."""
    import json
    sym = symbol.upper()
    conn.execute(text("DELETE FROM driver_values WHERE symbol = :s AND region = :r AND model_version = :v"),
                 {"s": sym, "r": region, "v": model_version})
    js = (lambda n: f":{n}") if conn.engine.dialect.name == "sqlite" else (lambda n: f"CAST(:{n} AS JSONB)")
    n = 0
    for did, row in table["drivers"].items():
        items: list[tuple[str, int, float | None, dict]] = []
        if row["reported"].get("value") is not None:
            items.append(("reported", 0, row["reported"]["value"], {k: v for k, v in row["reported"].items() if k != "value"}))
        for src in ("trend", "consensus"):
            for i, v in enumerate(row[src].get("path") or []):
                if v is not None:
                    items.append((src, i + 1, v, {k: v2 for k, v2 in row[src].items() if k != "path"}))
        pi = row["price_implied"]
        if pi.get("value") is not None:
            for i in range(HORIZON):
                items.append(("price_implied", i + 1, pi["value"], {k: v for k, v in pi.items() if k != "value"}))
        for src, h, v, basis in items:
            conn.execute(text(f"""INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of)
                                   VALUES (:s, :r, :v, :d, :src, :h, :val, {js('b')}, :asof)"""),
                         {"s": sym, "r": region, "v": model_version, "d": did, "src": src, "h": h, "val": float(v),
                          "b": json.dumps(basis, default=str), "asof": date.today().isoformat()})
            n += 1
    # The kernel stamp rides along as one row, so the inputs behind every
    # persisted number are queryable beside it.
    stamp = table.get("stamp")
    if stamp:
        # The read's two headline figures ride with the stamp, so a portfolio
        # view can show them per name without re-running the kernel.
        stamp = dict(stamp, common_growth_delta=(table.get("common_growth_delta") or {}).get("value"),
                     trend_price=table.get("trend_price"), model_version=model_version)
        conn.execute(text(f"""INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of)
                               VALUES (:s, :r, :v, '__context__', 'context', 0, :val, {js('b')}, :asof)"""),
                     {"s": sym, "r": region, "v": model_version, "val": float(stamp.get("spot") or 0.0),
                      "b": json.dumps(stamp, default=str), "asof": date.today().isoformat()})
        n += 1
    conn.commit()
    return n
