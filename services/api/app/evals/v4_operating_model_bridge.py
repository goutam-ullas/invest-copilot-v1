# app/evals/v4_operating_model_bridge.py
"""Validate a deterministic operating-model bridge for V4 SOTA packets.

This is a zero-LLM replay. It reads already-cached SOTA assumption packets,
loads point-in-time fundamentals, projects revenue/EPS/FCF/EBITDA from the
packet's structured drivers, prices each scenario through simple Street-style
valuation methods, then scores candidate bridges against the current calibrated
V4 and Street baselines.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from ..engines.segment_engine import _dedupe_segment_rollups
from . import model_scorecard as scorecard
from . import v4_assumption_valuation as v4
from . import v4_fundamental_anchor_validation as fa
from . import v4_method_bridge_validation as mb
from . import v4_sota_hybrid_validation as hybrid

# Leak-proof PIT filing lag for annual segment disclosures: a FY 10-K is not
# on file until ~2 months after period end, so an anchor may only rely on
# segment periods that ended at least this many days earlier.
SEGMENT_PIT_LAG_DAYS = int(os.getenv("V4_SEGMENT_PIT_LAG_DAYS", "90"))


DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
VALIDATION_PREFIX = "v4_operating_bridge_validation"
DEFAULT_WRITE_MODEL = "assumption_priced_targets_v4_operating_bridge:v1"

NET_INCOME_CONCEPTS = (
    "NetIncomeLoss",
    "ProfitLoss",
    "NetIncomeLossAvailableToCommonStockholdersBasic",
)
CFO_CONCEPTS = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
CAPEX_CONCEPTS = (
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
)

METHOD_POLICIES: dict[str, dict[str, float] | None] = {
    "sector_rules": None,
    "native_methods": None,
    "dcf_only": {"dcf": 1.0},
    "staged_dcf_only": {"dcf_staged": 1.0},
    "eps_only": {"eps": 1.0},
    "ev_ebitda_only": {"ev_ebitda": 1.0},
    "ev_sales_only": {"ev_sales": 1.0},
    "repaired_ev_sales_only": {"ev_sales_repaired": 1.0},
    "dcf_comps": {"dcf": 0.45, "ev_ebitda": 0.35, "eps": 0.20},
    "balanced": {"dcf": 0.30, "ev_ebitda": 0.30, "eps": 0.25, "ev_sales": 0.15},
    "repaired_dcf_comps": {"dcf_staged": 0.45, "ev_ebitda": 0.35, "eps": 0.20},
    "repaired_balanced": {
        "dcf_staged": 0.30,
        "ev_ebitda": 0.35,
        "eps": 0.25,
        "ev_sales_repaired": 0.10,
    },
    # Schema v2 (2026-07-14): path-driven policies. dcf_pathed uses the analyst's
    # explicit 5-year revenue/margin/FCF trajectory when present and falls back
    # to the staged-DCF fade otherwise, so these are byte-identical to their
    # dcf_staged siblings on the current pathless cached packets and only
    # diverge once schema-v2 packets are collected.
    "pathed_dcf_only": {"dcf_pathed": 1.0},
    "pathed_dcf_comps": {"dcf_pathed": 0.45, "ev_ebitda": 0.35, "eps": 0.20},
    "pathed_balanced": {
        "dcf_pathed": 0.30,
        "ev_ebitda": 0.35,
        "eps": 0.25,
        "ev_sales_repaired": 0.10,
    },
    # native_exit is resolved per-scenario from the analyst's authored
    # exit_method; the entry here is a placeholder so it enumerates in sweeps.
    "native_exit": None,
    # Schema v3 (2026-07-14): segment sum-of-parts. `sotp` prices each PIT
    # segment on its own operating model and sums; on single-segment names it
    # is absent and these policies renormalise onto the consolidated methods.
    "sotp_only": {"sotp": 1.0},
    "sotp_dcf_comps": {"sotp": 0.45, "ev_ebitda": 0.35, "eps": 0.20},
    "sotp_balanced": {"sotp": 0.50, "ev_ebitda": 0.30, "eps": 0.20},
    "sotp_pathed_blend": {"sotp": 0.40, "dcf_pathed": 0.30, "ev_ebitda": 0.30},
}

SECTOR_EV_EBITDA = {
    "technology": 18.0,
    "information technology": 18.0,
    "communication services": 13.0,
    "health care": 15.0,
    "healthcare": 15.0,
    "consumer discretionary": 12.0,
    "consumer cyclical": 12.0,
    "consumer staples": 13.0,
    "consumer defensive": 13.0,
    "industrials": 11.0,
    "materials": 9.0,
    "basic materials": 9.0,
    "energy": 6.5,
    "financial services": 10.0,
    "financials": 10.0,
    "utilities": 11.0,
    "real estate": 16.0,
}
SECTOR_PE = {
    "technology": 24.0,
    "information technology": 24.0,
    "communication services": 18.0,
    "health care": 20.0,
    "healthcare": 20.0,
    "consumer discretionary": 18.0,
    "consumer cyclical": 18.0,
    "consumer staples": 19.0,
    "consumer defensive": 19.0,
    "industrials": 17.0,
    "materials": 13.0,
    "basic materials": 13.0,
    "energy": 9.0,
    "financial services": 11.0,
    "financials": 11.0,
    "utilities": 15.0,
    "real estate": 18.0,
}
SECTOR_EV_SALES = {
    "technology": 5.0,
    "information technology": 5.0,
    "communication services": 3.0,
    "health care": 4.0,
    "healthcare": 4.0,
    "consumer discretionary": 1.5,
    "consumer cyclical": 1.5,
    "consumer staples": 2.0,
    "consumer defensive": 2.0,
    "industrials": 1.8,
    "materials": 1.4,
    "basic materials": 1.4,
    "energy": 1.2,
    "financial services": 2.0,
    "financials": 2.0,
    "utilities": 2.5,
    "real estate": 6.0,
}


@dataclass(frozen=True)
class OperatingBridgeCandidate:
    name: str
    source: str
    policy: str
    center_weight_180: float
    width_source_180: str
    width_mult_180: float
    center_weight_365: float
    width_source_365: str
    width_mult_365: float

    def center_weight(self, horizon: int) -> float:
        return self.center_weight_180 if int(horizon) <= 180 else self.center_weight_365

    def width_source(self, horizon: int) -> str:
        return self.width_source_180 if int(horizon) <= 180 else self.width_source_365

    def width_mult(self, horizon: int) -> float:
        return self.width_mult_180 if int(horizon) <= 180 else self.width_mult_365


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _int_csv(value: str | None, default: tuple[int, ...]) -> list[int]:
    return [int(x) for x in _csv(value)] if value else list(default)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _json_load(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return None


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _sector_key(sector: str | None) -> str:
    return str(sector or "").strip().lower()


def _sector_default(table: dict[str, float], sector: str | None, default: float) -> float:
    return table.get(_sector_key(sector), default)


def _median(values: list[float]) -> float | None:
    vals = [v for v in values if math.isfinite(v) and v > 0]
    return statistics.median(vals) if vals else None


def _weighted_quantile(points: list[tuple[float, float]], q: float) -> float | None:
    if not points:
        return None
    threshold = _clamp(float(q), 0.0, 1.0)
    cumulative = 0.0
    for price, probability in sorted(points, key=lambda x: x[0]):
        cumulative += probability
        if cumulative >= threshold:
            return price
    return sorted(points, key=lambda x: x[0])[-1][0]


def _as_rate(value: Any, *, default: float, lo: float = -0.60,
             hi: float = 1.00) -> float:
    v = _safe_float(value)
    if v is None:
        return default
    if abs(v) > 1.5:
        v /= 100.0
    return _clamp(v, lo, hi)


def _as_margin(value: Any, *, default: float, lo: float = -0.30,
               hi: float = 0.80) -> float:
    v = _safe_float(value)
    if v is None:
        return default
    if abs(v) > 1.5:
        v /= 100.0
    return _clamp(v, lo, hi)


def _as_multiple(value: Any, *, default: float, lo: float = 3.0,
                 hi: float = 60.0) -> float:
    v = _safe_float(value)
    if v is None:
        return default
    return _clamp(v, lo, hi)


def _as_growth_path(value: Any, *, max_years: int = 5) -> list[float] | None:
    """Explicit YoY revenue-growth path, clamped for sane projection."""
    path = v4.coerce_path(value, kind="growth", max_years=max_years,
                          lo=-0.60, hi=1.00)
    return path or None


def _as_level_path(value: Any, *, lo: float, hi: float,
                   max_years: int = 5) -> list[float] | None:
    """Explicit per-year margin level path."""
    path = v4.coerce_path(value, kind="level", max_years=max_years,
                          lo=lo, hi=hi)
    return path or None


def _project_along_growth_path(base: float, growth_path: list[float],
                               years: float) -> float:
    """Compound ``base`` along an explicit YoY growth path to fractional ``years``.

    The final partial year is applied fractionally; if ``years`` runs past the
    authored path the last authored growth rate is carried forward.
    """
    level = float(base)
    remaining = float(years)
    for growth in growth_path:
        if remaining <= 0:
            break
        step = min(1.0, remaining)
        level *= (1.0 + growth) ** step
        remaining -= step
    if remaining > 0 and growth_path:
        level *= (1.0 + growth_path[-1]) ** remaining
    return level


def _level_at_year(level_path: list[float] | None, years: float,
                   fallback: float) -> float:
    """Read the authored margin level applicable at fractional ``years``."""
    if not level_path:
        return fallback
    idx = int(math.ceil(max(years, 1.0))) - 1
    idx = max(0, min(len(level_path) - 1, idx))
    return level_path[idx]


def _scenario_names(scenario: dict[str, Any]) -> list[str]:
    name = str(scenario.get("name") or "").strip().lower()
    keys = [name] if name else []
    if any(x in name for x in ("bear", "down", "recession", "low", "bad")):
        keys += ["bear", "downside", "low"]
    elif any(x in name for x in ("bull", "up", "high", "good")):
        keys += ["bull", "upside", "high"]
    else:
        keys += ["base", "mid", "median", "p50", "mean"]
    keys += ["base", "value", "p50", "mean"]
    out: list[str] = []
    for key in keys:
        if key and key not in out:
            out.append(key)
    return out


def _pick_driver_value(value: Any, scenario: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        for key in _scenario_names(scenario):
            if key in value:
                return value[key]
        for key in ("base", "value", "p50", "mean"):
            if key in value:
                return value[key]
        numeric = [_safe_float(v) for v in value.values()]
        numeric = [v for v in numeric if v is not None]
        if len(numeric) == 1:
            return numeric[0]
        return None
    return value


def _driver(packet: dict[str, Any], scenario: dict[str, Any], key: str) -> Any:
    scenario_drivers = scenario.get("drivers")
    if isinstance(scenario_drivers, dict) and key in scenario_drivers:
        return _pick_driver_value(scenario_drivers.get(key), scenario)
    if key in scenario:
        return _pick_driver_value(scenario.get(key), scenario)
    drivers = packet.get("drivers")
    if isinstance(drivers, dict) and key in drivers:
        return _pick_driver_value(drivers.get(key), scenario)
    return None


def _latest_value(conn, *, symbol: str, concepts: tuple[str, ...], anchor: str) -> float | None:
    try:
        return fa._latest_value(conn, symbol=symbol, concepts=concepts, anchor=anchor)
    except Exception:
        return None


def _extended_snapshot(conn, *, symbol: str, anchor: str,
                       sector: str | None) -> dict[str, Any] | None:
    snap = fa._fundamental_snapshot(conn, symbol=symbol, anchor=anchor, sector=sector)
    if not snap:
        return None
    net_income = _latest_value(
        conn, symbol=symbol, concepts=NET_INCOME_CONCEPTS, anchor=anchor)
    cfo = _latest_value(conn, symbol=symbol, concepts=CFO_CONCEPTS, anchor=anchor)
    capex = _latest_value(conn, symbol=symbol, concepts=CAPEX_CONCEPTS, anchor=anchor)
    revenue = float(snap["revenue"])
    shares = float(snap["shares"])
    ebitda = _safe_float(snap.get("ebitda"))
    ebitda_margin = (
        _clamp(float(ebitda) / revenue, -0.10, 0.70)
        if ebitda is not None and revenue > 0 else 0.18
    )
    if net_income is not None and shares > 0:
        eps = float(net_income) / shares
    else:
        eps = (revenue * ebitda_margin * 0.72) / shares
    if cfo is not None and capex is not None:
        fcf = float(cfo) - abs(float(capex))
        fcf_margin = _clamp(fcf / revenue, -0.20, 0.60)
    else:
        fcf_margin = _clamp(ebitda_margin * 0.55, -0.10, 0.45)
    # FCF conversion ratio (FCF margin / EBIT-proxy margin) so each SOTP segment
    # can translate its operating margin into a segment FCF margin.
    fcf_conversion = _clamp(fcf_margin / max(0.02, ebitda_margin), 0.10, 1.20)
    segments = _segment_pit_snapshot(
        conn,
        symbol=symbol,
        anchor=anchor,
        total_revenue=revenue,
        default_ebit_margin=ebitda_margin,
    )
    return {
        **snap,
        "net_income": float(net_income) if net_income is not None else None,
        "eps": float(eps),
        "fcf_margin": float(fcf_margin),
        "ebitda_margin": float(ebitda_margin),
        "fcf_conversion": float(fcf_conversion),
        "segments": segments,
    }


def _segment_pit_snapshot(
    conn,
    *,
    symbol: str,
    anchor: str,
    total_revenue: float,
    default_ebit_margin: float,
    lag_days: int = SEGMENT_PIT_LAG_DAYS,
) -> list[dict[str, Any]]:
    """Leak-proof PIT product-segment mix for a symbol as of ``anchor``.

    Uses ``company_segments`` but only periods whose 10-K would already be on
    file (``period_end <= anchor - lag_days``), de-duplicates FMP parent
    roll-ups against the consolidated PIT revenue, and returns each segment's
    revenue fraction + operating (EBIT-proxy) margin. Returns [] for
    single-segment names so the bridge falls back to the consolidated model.
    """
    try:
        anchor_d = date.fromisoformat(str(anchor)[:10])
    except Exception:
        return []
    # Prefer the clean reportable-segment financials (SEC R-files: correct axis
    # + real per-segment operating income). These are already leak-proof by the
    # filing's `filed` date, so no lag is applied. Fall back to the FMP-fed
    # `company_segments` (revenue-only, blended margin) when unavailable.
    try:
        from ..engines.segment_financials_engine import get_segment_financials_asof

        clean = get_segment_financials_asof(
            conn, symbol=symbol, anchor=str(anchor)[:10], region="us")
        if clean and len(clean) >= 2:
            total = sum(float(s["revenue"]) for s in clean)
            if total > 0:
                return [{
                    "name": s["name"],
                    "fraction": float(s["revenue"]) / total,
                    "ebit_margin": float(
                        s.get("operating_margin", default_ebit_margin)),
                } for s in clean]
    except Exception:
        pass
    cut = (anchor_d - timedelta(days=int(lag_days))).isoformat()
    try:
        period = conn.execute(text("""
            SELECT period_end
              FROM company_segments
             WHERE symbol = :s
               AND revenue IS NOT NULL
               AND segment_name NOT LIKE 'geo:%'
               AND segment_name NOT LIKE 'info:%'
               AND period_end <= :cut
             GROUP BY period_end
            HAVING COUNT(*) >= 2
             ORDER BY period_end DESC
             LIMIT 1
        """), {"s": symbol.upper(), "cut": cut}).fetchone()
        if not period:
            return []
        rows = conn.execute(text("""
            SELECT segment_name, revenue, operating_income
              FROM company_segments
             WHERE symbol = :s
               AND period_end = :pe
               AND revenue IS NOT NULL
               AND segment_name NOT LIKE 'geo:%'
               AND segment_name NOT LIKE 'info:%'
             ORDER BY revenue DESC
        """), {"s": symbol.upper(), "pe": period[0]}).fetchall()
    except Exception:
        return []
    entries: list[dict[str, Any]] = []
    for name, rev, oi in rows:
        r = _safe_float(rev)
        if r is None or r <= 0:
            continue
        entry: dict[str, Any] = {"name": str(name), "current_revenue": r}
        margin = _safe_float(oi)
        if margin is not None and r > 0:
            entry["operating_margin"] = _clamp(float(margin) / r, -0.40, 0.80)
        entries.append(entry)
    if len(entries) < 2:
        return []
    entries = _dedupe_segment_rollups(entries, float(total_revenue), symbol.upper())
    total = sum(e["current_revenue"] for e in entries)
    if total <= 0:
        return []
    out: list[dict[str, Any]] = []
    for e in entries:
        out.append({
            "name": e["name"],
            "fraction": e["current_revenue"] / total,
            "ebit_margin": float(e.get("operating_margin", default_ebit_margin)),
        })
    return out


def _peer_median(
    snapshots: list[dict[str, Any]],
    *,
    subject: str,
    sector: str | None,
    key: str,
    hi: float,
) -> tuple[float | None, str, int]:
    sector_vals = [
        float(row[key]) for row in snapshots
        if (
            row.get("symbol") != subject
            and row.get("sector") == sector
            and _safe_float(row.get(key)) is not None
            and 0 < float(row[key]) < hi
        )
    ]
    if len(sector_vals) >= 3:
        return _median(sector_vals), "sector", len(sector_vals)
    global_vals = [
        float(row[key]) for row in snapshots
        if (
            row.get("symbol") != subject
            and _safe_float(row.get(key)) is not None
            and 0 < float(row[key]) < hi
        )
    ]
    return _median(global_vals), "global", len(global_vals)


def _build_operating_snapshots(
    conn,
    *,
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    context: dict[tuple[str, str], dict[str, Any]],
    anchors: list[str],
) -> dict[tuple[str, str], dict[str, Any]]:
    keys = sorted({(key[0], key[1]) for rows in sources.values() for key in rows})
    snapshots: dict[tuple[str, str], dict[str, Any]] = {}
    by_anchor: dict[str, list[dict[str, Any]]] = {anchor: [] for anchor in anchors}
    for symbol, anchor in keys:
        sector = (context.get((symbol, anchor)) or {}).get("sector")
        snap = _extended_snapshot(conn, symbol=symbol, anchor=anchor, sector=sector)
        if not snap:
            continue
        eps = _safe_float(snap.get("eps"))
        spot = _safe_float(snap.get("spot"))
        if eps is not None and eps > 0 and spot is not None:
            snap["pe"] = spot / eps
        snapshots[(symbol, anchor)] = snap
        by_anchor.setdefault(anchor, []).append(snap)

    out: dict[tuple[str, str], dict[str, Any]] = {}
    for key, snap in snapshots.items():
        symbol, anchor = key
        peers = by_anchor.get(anchor) or []
        sector = str(snap.get("sector") or "Unknown")
        ev_sales, ev_sales_scope, ev_sales_n = _peer_median(
            peers, subject=symbol, sector=sector, key="ev_sales", hi=40.0)
        ev_ebitda, ev_ebitda_scope, ev_ebitda_n = _peer_median(
            peers, subject=symbol, sector=sector, key="ev_ebitda", hi=80.0)
        pe, pe_scope, pe_n = _peer_median(
            peers, subject=symbol, sector=sector, key="pe", hi=80.0)
        out[key] = {
            **snap,
            "peer_medians": {
                "ev_sales": ev_sales,
                "ev_sales_scope": ev_sales_scope,
                "ev_sales_n": ev_sales_n,
                "ev_ebitda": ev_ebitda,
                "ev_ebitda_scope": ev_ebitda_scope,
                "ev_ebitda_n": ev_ebitda_n,
                "pe": pe,
                "pe_scope": pe_scope,
                "pe_n": pe_n,
            },
        }
    return out


def _sector_policy_weights(sector: str | None) -> dict[str, float]:
    key = _sector_key(sector)
    if key in {"technology", "information technology"}:
        return {"dcf": 0.30, "ev_sales": 0.25, "ev_ebitda": 0.25, "eps": 0.20}
    if key in {"energy", "materials", "basic materials"}:
        return {"ev_ebitda": 0.45, "dcf": 0.30, "eps": 0.20, "ev_sales": 0.05}
    if key in {"health care", "healthcare"}:
        return {"dcf": 0.35, "eps": 0.35, "ev_ebitda": 0.20, "ev_sales": 0.10}
    if key in {"industrials"}:
        return {"ev_ebitda": 0.40, "eps": 0.25, "dcf": 0.25, "ev_sales": 0.10}
    if key in {"consumer discretionary", "consumer cyclical", "consumer staples", "consumer defensive"}:
        return {"eps": 0.35, "ev_ebitda": 0.30, "dcf": 0.25, "ev_sales": 0.10}
    if key in {"financials", "financial services"}:
        return {"eps": 0.65, "dcf": 0.35}
    return {"dcf": 0.30, "ev_ebitda": 0.30, "eps": 0.25, "ev_sales": 0.15}


def _repaired_sector_policy_weights(sector: str | None) -> dict[str, float]:
    key = _sector_key(sector)
    if key in {"technology", "information technology"}:
        return {"dcf_staged": 0.30, "ev_sales_repaired": 0.10, "ev_ebitda": 0.35, "eps": 0.25}
    if key in {"communication services"}:
        return {"dcf_staged": 0.35, "ev_sales_repaired": 0.05, "ev_ebitda": 0.35, "eps": 0.25}
    if key in {"energy", "materials", "basic materials"}:
        return {"ev_ebitda": 0.55, "dcf_staged": 0.25, "eps": 0.20}
    if key in {"health care", "healthcare"}:
        return {"dcf_staged": 0.35, "eps": 0.35, "ev_ebitda": 0.25, "ev_sales_repaired": 0.05}
    if key in {"industrials"}:
        return {"ev_ebitda": 0.45, "eps": 0.25, "dcf_staged": 0.25, "ev_sales_repaired": 0.05}
    if key in {"consumer discretionary", "consumer cyclical", "consumer staples", "consumer defensive"}:
        return {"eps": 0.35, "ev_ebitda": 0.30, "dcf_staged": 0.30, "ev_sales_repaired": 0.05}
    if key in {"financials", "financial services"}:
        return {"eps": 0.70, "dcf_staged": 0.30}
    return {"dcf_staged": 0.30, "ev_ebitda": 0.35, "eps": 0.25, "ev_sales_repaired": 0.10}


def _native_operating_weights(packet: dict[str, Any], sector: str | None) -> dict[str, float]:
    raw = v4.normalize_method_weights(packet.get("method_weights"))
    if not raw:
        return _sector_policy_weights(sector)
    mapped: dict[str, float] = {}
    for method, weight in raw.items():
        if method == "dcf":
            mapped["dcf"] = mapped.get("dcf", 0.0) + weight
        elif method == "residual_income":
            mapped["eps"] = mapped.get("eps", 0.0) + weight
        elif method == "comps":
            mapped["ev_ebitda"] = mapped.get("ev_ebitda", 0.0) + weight * 0.65
            mapped["eps"] = mapped.get("eps", 0.0) + weight * 0.25
            mapped["ev_sales"] = mapped.get("ev_sales", 0.0) + weight * 0.10
        elif method == "sotp":
            mapped["ev_ebitda"] = mapped.get("ev_ebitda", 0.0) + weight * 0.50
            mapped["ev_sales"] = mapped.get("ev_sales", 0.0) + weight * 0.50
    total = sum(v for v in mapped.values() if v > 0)
    if total <= 0:
        return _sector_policy_weights(sector)
    return {k: v / total for k, v in mapped.items() if v > 0}


_PATHED_NATIVE_FALLBACK = {
    "dcf_pathed": 0.30,
    "ev_ebitda": 0.35,
    "eps": 0.25,
    "ev_sales_repaired": 0.10,
}

# Analyst-authored exit_method → deterministic method weights. Every choice
# keeps a path-DCF anchor so a single mis-tagged exit_method can't hand the
# whole scenario to one noisy multiple.
_EXIT_METHOD_WEIGHTS = {
    "dcf": {"dcf_pathed": 1.0},
    "dcf_pathed": {"dcf_pathed": 1.0},
    "ev_ebitda": {"dcf_pathed": 0.40, "ev_ebitda": 0.60},
    "comps": {"dcf_pathed": 0.40, "ev_ebitda": 0.60},
    "ev_sales": {"dcf_pathed": 0.40, "ev_sales_repaired": 0.60},
    "eps": {"dcf_pathed": 0.40, "eps": 0.60},
    "pe": {"dcf_pathed": 0.40, "eps": 0.60},
}


def _policy_weights(packet: dict[str, Any], snapshot: dict[str, Any],
                    policy: str) -> dict[str, float]:
    if policy == "sector_rules":
        return _sector_policy_weights(snapshot.get("sector"))
    if policy == "repaired_sector_rules":
        return _repaired_sector_policy_weights(snapshot.get("sector"))
    if policy == "native_methods":
        return _native_operating_weights(packet, snapshot.get("sector"))
    if policy == "native_exit":
        return dict(_PATHED_NATIVE_FALLBACK)
    return dict(METHOD_POLICIES.get(policy) or _sector_policy_weights(snapshot.get("sector")))


def _scenario_policy_weights(packet: dict[str, Any], scenario: dict[str, Any],
                             snapshot: dict[str, Any], policy: str) -> dict[str, float]:
    """Resolve method weights for a single scenario.

    Only ``native_exit`` is scenario-dependent (it honours the analyst's
    authored ``exit_method``); every other policy is packet-level and delegates
    to ``_policy_weights``.
    """
    if policy == "native_exit":
        method = v4.normalize_exit_method(scenario.get("exit_method"))
        weights = _EXIT_METHOD_WEIGHTS.get(method)
        return dict(weights) if weights else dict(_PATHED_NATIVE_FALLBACK)
    return _policy_weights(packet, snapshot, policy)


def _return_capped_price(
    spot: float,
    price: float | None,
    *,
    max_upside: float,
    max_downside: float = -0.70,
) -> float | None:
    p = fa._sane_anchor_price(spot, price)
    if p is None:
        return None
    lo = max(0.05 * spot, spot * (1.0 + max_downside))
    hi = spot * (1.0 + max_upside)
    return _clamp(p, lo, hi)


def _ev_sales_max_upside(sector: str | None) -> float:
    key = _sector_key(sector)
    if key in {"technology", "information technology"}:
        return 1.25
    if key == "communication services":
        return 0.75
    if key in {"health care", "healthcare"}:
        return 0.90
    if key in {"consumer discretionary", "consumer cyclical"}:
        return 0.60
    if key in {"consumer staples", "consumer defensive", "energy", "materials", "basic materials"}:
        return 0.45
    return 0.75


def _ev_sales_multiple_cap(sector: str | None) -> float:
    key = _sector_key(sector)
    if key in {"technology", "information technology"}:
        return 8.0
    if key == "communication services":
        return 4.0
    if key in {"health care", "healthcare"}:
        return 6.0
    if key in {"consumer staples", "consumer defensive"}:
        return 3.0
    if key in {"energy", "materials", "basic materials"}:
        return 2.0
    return 4.0


def _ev_sales_repaired_price(
    *,
    spot: float,
    revenue_t: float,
    revenue_cagr: float,
    fcf_margin: float,
    shares_t: float,
    net_debt: float,
    sector: str | None,
    ev_sales_mult: float,
    flags: dict[str, bool] | None = None,
) -> float | None:
    if revenue_t <= 0 or shares_t <= 0:
        return None
    flags = flags or {}
    key = _sector_key(sector)
    if key in {"financials", "financial services", "utilities", "real estate"}:
        return None
    # A genuine high-growth subscription name (analyst-flagged) legitimately
    # trades on sales, so we don't suppress the method the way we do for a
    # generic Communication Services conglomerate. Absent the flag, keep the
    # diagnostic-driven suppression that stopped the NFLX-style blowups.
    high_growth_sub = bool(flags.get("high_growth_subscription"))
    if (
        key == "communication services"
        and not high_growth_sub
        and (revenue_cagr < 0.08 or fcf_margin < 0.05)
    ):
        return None
    repaired_mult = min(float(ev_sales_mult), _ev_sales_multiple_cap(sector))
    max_upside = _ev_sales_max_upside(sector)
    # Cyclical peak → the current sales multiple is likely to compress; tighten
    # the allowed upside so the method can't extrapolate a top-of-cycle print.
    if flags.get("cyclical_peak"):
        max_upside = min(max_upside, 0.35)
    equity = revenue_t * repaired_mult - net_debt
    if equity <= 0:
        return None
    return _return_capped_price(
        spot,
        equity / shares_t,
        max_upside=max_upside,
    )


def _staged_dcf_price(
    *,
    spot: float,
    revenue: float,
    current_fcf_margin: float,
    target_fcf_margin: float,
    revenue_cagr: float,
    terminal_growth: float,
    wacc: float,
    shares: float,
    share_change: float,
    net_debt: float,
    ebit_margin: float,
    ev_ebitda_mult: float,
    revenue_growth_path: list[float] | None = None,
    fcf_margin_path: list[float] | None = None,
    ebit_margin_path: list[float] | None = None,
) -> float | None:
    """5-year staged DCF.

    With no explicit paths this is the original fade heuristic (byte-identical
    to ``dcf_staged``). When the analyst supplies ``revenue_growth_path`` /
    ``fcf_margin_path`` / ``ebit_margin_path`` (schema v2) those authored
    trajectories drive the projection instead of the fade, and the terminal
    year uses the authored terminal margins.
    """
    if revenue <= 0 or shares <= 0 or wacc <= terminal_growth + 0.005:
        return None
    pv_fcf = 0.0
    revenue_y = revenue
    for year in range(1, 6):
        if revenue_growth_path:
            growth_y = _clamp(
                revenue_growth_path[min(year - 1, len(revenue_growth_path) - 1)],
                -0.35,
                0.80,
            )
        else:
            fade = (year - 1) / 4.0
            growth_y = _clamp(
                revenue_cagr * (1.0 - fade) + terminal_growth * fade,
                -0.25,
                0.60,
            )
        revenue_y *= 1.0 + growth_y
        if fcf_margin_path:
            fcf_margin_y = fcf_margin_path[min(year - 1, len(fcf_margin_path) - 1)]
        else:
            margin_fade = min(1.0, year / 3.0)
            fcf_margin_y = (
                current_fcf_margin
                + (target_fcf_margin - current_fcf_margin) * margin_fade
            )
        fcf_y = revenue_y * fcf_margin_y
        if fcf_y > 0:
            pv_fcf += fcf_y / ((1.0 + wacc) ** (year - 0.5))
    terminal_margin = fcf_margin_path[-1] if fcf_margin_path else target_fcf_margin
    terminal_ebit = ebit_margin_path[-1] if ebit_margin_path else ebit_margin
    terminal_revenue = revenue_y * (1.0 + terminal_growth)
    terminal_fcf = terminal_revenue * terminal_margin
    terminal_ebitda = terminal_revenue * max(0.02, terminal_ebit)
    terminal_values = []
    if terminal_fcf > 0 and wacc > terminal_growth + 0.005:
        terminal_values.append(terminal_fcf / (wacc - terminal_growth))
    if terminal_ebitda > 0:
        terminal_values.append(terminal_ebitda * _clamp(ev_ebitda_mult, 4.0, 35.0))
    if not terminal_values:
        return None
    terminal_ev = sum(terminal_values) / len(terminal_values)
    if terminal_ebitda > 0:
        terminal_ev = _clamp(terminal_ev, terminal_ebitda * 4.0, terminal_ebitda * 35.0)
    pv_terminal = terminal_ev / ((1.0 + wacc) ** 5)
    shares_t = max(1.0, shares * ((1.0 + share_change) ** 5))
    equity = pv_fcf + pv_terminal - net_debt
    if equity <= 0:
        return None
    return fa._sane_anchor_price(spot, equity / shares_t)


def _seg_key(name: str) -> str:
    """Loose key for matching authored segment names to PIT segment names."""
    key = str(name or "").strip().lower()
    for token in ("segment", "reportable", "the ", "google ", "& other", "and other"):
        key = key.replace(token, "")
    return "".join(ch for ch in key if ch.isalnum())


def _match_authored_segment(
    pit_name: str, authored: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    if not authored:
        return None
    key = _seg_key(pit_name)
    if key in authored:
        return authored[key]
    for akey, seg in authored.items():
        if akey and (akey in key or key in akey):
            return seg
    return None


def _segment_enterprise_value(
    *,
    base_revenue: float,
    revenue_growth_path: list[float] | None,
    revenue_cagr: float,
    base_ebit_margin: float,
    ebit_margin_path: list[float] | None,
    base_fcf_margin: float,
    fcf_margin_path: list[float] | None,
    wacc: float,
    terminal_growth: float,
    exit_method: str,
    ev_ebitda_mult: float,
    ev_sales_mult: float,
) -> float | None:
    """Enterprise value for one segment (no net debt / share count applied)."""
    if base_revenue <= 0 or wacc <= terminal_growth + 0.005:
        return None
    revenue_y = base_revenue
    pv_fcf = 0.0
    for year in range(1, 6):
        if revenue_growth_path:
            g = _clamp(revenue_growth_path[min(year - 1, len(revenue_growth_path) - 1)],
                       -0.35, 0.80)
        else:
            fade = (year - 1) / 4.0
            g = _clamp(revenue_cagr * (1.0 - fade) + terminal_growth * fade, -0.25, 0.60)
        revenue_y *= 1.0 + g
        if fcf_margin_path:
            m = fcf_margin_path[min(year - 1, len(fcf_margin_path) - 1)]
        else:
            m = base_fcf_margin
        fcf_y = revenue_y * m
        if fcf_y > 0:
            pv_fcf += fcf_y / ((1.0 + wacc) ** (year - 0.5))
    terminal_revenue = revenue_y * (1.0 + terminal_growth)
    term_fcf_margin = fcf_margin_path[-1] if fcf_margin_path else base_fcf_margin
    term_ebit_margin = ebit_margin_path[-1] if ebit_margin_path else base_ebit_margin
    terminal_fcf = terminal_revenue * term_fcf_margin
    terminal_ebitda = terminal_revenue * max(0.02, term_ebit_margin)

    method = str(exit_method or "").lower()
    if method in {"ev_ebitda", "comps"} and terminal_ebitda > 0:
        terminal_ev = terminal_ebitda * _clamp(ev_ebitda_mult, 4.0, 35.0)
    elif method in {"ev_sales"} and terminal_revenue > 0:
        terminal_ev = terminal_revenue * _clamp(ev_sales_mult, 0.3, 12.0)
    else:
        # dcf / dcf_pathed / eps / pe → gordon-growth on segment FCF, blended
        # with an EV/EBITDA sanity anchor when available.
        vals = []
        if terminal_fcf > 0 and wacc > terminal_growth + 0.005:
            vals.append(terminal_fcf / (wacc - terminal_growth))
        if terminal_ebitda > 0:
            vals.append(terminal_ebitda * _clamp(ev_ebitda_mult, 4.0, 35.0))
        if not vals:
            return None
        terminal_ev = sum(vals) / len(vals)
        if terminal_ebitda > 0:
            terminal_ev = _clamp(terminal_ev, terminal_ebitda * 4.0, terminal_ebitda * 35.0)
    pv_terminal = terminal_ev / ((1.0 + wacc) ** 5)
    ev = pv_fcf + pv_terminal
    return ev if ev > 0 else None


def _segment_sotp_price(
    packet: dict[str, Any],
    scenario: dict[str, Any],
    *,
    snapshot: dict[str, Any],
    horizon: int,
) -> float | None:
    """Sum-of-parts price: each PIT segment priced on its own operating model.

    When the analyst authors per-segment paths they drive each segment;
    otherwise a structural SOTP runs — every segment inherits the consolidated
    scenario growth path but keeps its OWN base operating margin and mix, which
    already differentiates a high-margin Cloud/Software segment from a
    low-margin retail one. Returns None (→ consolidated fallback) when the name
    has no leak-proof PIT segment breakdown.
    """
    segments_pit = snapshot.get("segments") or []
    if len(segments_pit) < 2:
        return None
    spot = float(snapshot["spot"])
    total_revenue = float(snapshot["revenue"])
    shares = float(snapshot["shares"])
    net_debt = float(snapshot.get("net_debt") or 0.0)
    fcf_conversion = float(snapshot.get("fcf_conversion") or 0.55)
    peers = snapshot.get("peer_medians") or {}
    sector = str(snapshot.get("sector") or "Unknown")

    cons_rev_path = _as_growth_path(_driver(packet, scenario, "revenue_path"))
    cons_rev_cagr = _as_rate(_driver(packet, scenario, "revenue_cagr"), default=0.03)
    wacc = _as_rate(_driver(packet, scenario, "wacc"), default=0.095, lo=0.04, hi=0.25)
    terminal_growth = _as_rate(
        _driver(packet, scenario, "terminal_growth"),
        default=0.025, lo=-0.03, hi=min(0.06, wacc - 0.01))
    share_change = _as_rate(
        _driver(packet, scenario, "share_count_change"), default=0.0, lo=-0.20, hi=0.30)
    ev_ebitda_default = _as_multiple(
        peers.get("ev_ebitda"),
        default=_sector_default(SECTOR_EV_EBITDA, sector, 12.0), lo=3.0, hi=45.0)
    ev_sales_default = _as_multiple(
        peers.get("ev_sales"),
        default=_sector_default(SECTOR_EV_SALES, sector, 2.0), lo=0.2, hi=35.0)

    authored = {_seg_key(s["name"]): s
                for s in v4.normalize_segments(scenario.get("segments"))}

    years = max(0.05, int(horizon) / 365.0)
    ev_sum = 0.0
    priced_segments = 0
    for seg in segments_pit:
        base_rev = float(seg["fraction"]) * total_revenue
        if base_rev <= 0:
            continue
        a = _match_authored_segment(seg["name"], authored) or {}
        seg_rev_path = a.get("revenue_path") or cons_rev_path
        seg_ebit_path = a.get("ebit_margin_path")
        seg_fcf_path = a.get("fcf_margin_path")
        base_ebit = _as_margin(seg.get("ebit_margin"), default=0.18)
        if seg_ebit_path:
            base_ebit = seg_ebit_path[0]
        base_fcf = _clamp(base_ebit * fcf_conversion, -0.20, 0.55)
        seg_wacc = _as_rate(a.get("wacc"), default=wacc, lo=0.04, hi=0.25)
        seg_tg = _as_rate(a.get("terminal_growth"), default=terminal_growth,
                          lo=-0.03, hi=min(0.06, seg_wacc - 0.01))
        exit_method = v4.normalize_exit_method(a.get("exit_method")) or "dcf_pathed"
        ev_ebitda_mult = _as_multiple(
            a.get("terminal_multiple"), default=ev_ebitda_default, lo=3.0, hi=45.0)
        ev_sales_mult = _as_multiple(
            a.get("terminal_multiple") if exit_method == "ev_sales" else None,
            default=ev_sales_default, lo=0.2, hi=12.0)
        ev_seg = _segment_enterprise_value(
            base_revenue=base_rev,
            revenue_growth_path=seg_rev_path,
            revenue_cagr=cons_rev_cagr,
            base_ebit_margin=base_ebit,
            ebit_margin_path=seg_ebit_path,
            base_fcf_margin=base_fcf,
            fcf_margin_path=seg_fcf_path,
            wacc=seg_wacc,
            terminal_growth=seg_tg,
            exit_method=exit_method,
            ev_ebitda_mult=ev_ebitda_mult,
            ev_sales_mult=ev_sales_mult,
        )
        if ev_seg is None:
            return None
        ev_sum += ev_seg
        priced_segments += 1
    if priced_segments < 2 or ev_sum <= 0:
        return None
    shares_t = max(1.0, shares * ((1.0 + share_change) ** years))
    equity = ev_sum - net_debt
    if equity <= 0:
        return None
    return fa._sane_anchor_price(spot, equity / shares_t)


def _scenario_method_prices(
    packet: dict[str, Any],
    scenario: dict[str, Any],
    *,
    snapshot: dict[str, Any],
    horizon: int,
) -> dict[str, float]:
    spot = float(snapshot["spot"])
    revenue = float(snapshot["revenue"])
    shares = float(snapshot["shares"])
    net_debt = float(snapshot.get("net_debt") or 0.0)
    sector = str(snapshot.get("sector") or "Unknown")
    peers = snapshot.get("peer_medians") or {}
    years = max(0.05, int(horizon) / 365.0)

    current_ebit = _as_margin(snapshot.get("ebitda_margin"), default=0.18)
    current_fcf = _as_margin(snapshot.get("fcf_margin"), default=current_ebit * 0.55)

    # Schema v2: explicit authored trajectories (optional). When absent these
    # stay None and the scalar-CAGR path below runs exactly as before.
    revenue_path = _as_growth_path(_driver(packet, scenario, "revenue_path"))
    ebit_margin_path = _as_level_path(
        _driver(packet, scenario, "ebit_margin_path"), lo=-0.30, hi=0.80)
    fcf_margin_path = _as_level_path(
        _driver(packet, scenario, "fcf_margin_path"), lo=-0.20, hi=0.60)
    flags = v4.normalize_guardrail_flags(scenario.get("guardrail_flags"))

    revenue_cagr = _as_rate(_driver(packet, scenario, "revenue_cagr"), default=0.03)
    eps_cagr = _as_rate(_driver(packet, scenario, "eps_cagr"), default=revenue_cagr)
    ebit_margin = _as_margin(_driver(packet, scenario, "ebit_margin"), default=current_ebit)
    fcf_margin = _as_margin(_driver(packet, scenario, "fcf_margin"), default=current_fcf)
    # If the analyst authored margin paths, the horizon-applicable level should
    # drive the near-term multiples too, not just the DCF.
    ebit_margin = _level_at_year(ebit_margin_path, years, ebit_margin)
    fcf_margin = _level_at_year(fcf_margin_path, years, fcf_margin)
    wacc = _as_rate(_driver(packet, scenario, "wacc"), default=0.095, lo=0.04, hi=0.25)
    terminal_growth = _as_rate(
        _driver(packet, scenario, "terminal_growth"),
        default=0.025,
        lo=-0.03,
        hi=min(0.06, wacc - 0.01),
    )
    share_change = _as_rate(
        _driver(packet, scenario, "share_count_change"),
        default=0.0,
        lo=-0.20,
        hi=0.30,
    )

    share_path = _as_growth_path(_driver(packet, scenario, "share_count_path"))
    if revenue_path:
        revenue_t = max(0.0, _project_along_growth_path(revenue, revenue_path, years))
    else:
        revenue_t = max(0.0, revenue * ((1.0 + revenue_cagr) ** years))
    if share_path:
        shares_t = max(1.0, _project_along_growth_path(shares, share_path, years))
    else:
        shares_t = max(1.0, shares * ((1.0 + share_change) ** years))
    ebitda_t = revenue_t * ebit_margin
    fcf_t = revenue_t * fcf_margin
    base_eps = _safe_float(snapshot.get("eps")) or (revenue * current_ebit * 0.72 / shares)
    eps_t = base_eps * ((1.0 + eps_cagr) ** years) if base_eps > 0 else None

    ev_sales_mult = _as_multiple(
        peers.get("ev_sales"),
        default=_sector_default(SECTOR_EV_SALES, sector, 2.0),
        lo=0.2,
        hi=35.0,
    )
    ev_ebitda_default = _as_multiple(
        peers.get("ev_ebitda"),
        default=_sector_default(SECTOR_EV_EBITDA, sector, 12.0),
        lo=3.0,
        hi=45.0,
    )
    pe_default = _as_multiple(
        peers.get("pe"),
        default=_sector_default(SECTOR_PE, sector, 17.0),
        lo=4.0,
        hi=60.0,
    )
    terminal_mult = _driver(packet, scenario, "terminal_multiple")
    ev_ebitda_mult = _as_multiple(terminal_mult, default=ev_ebitda_default, lo=3.0, hi=45.0)
    pe_mult = _as_multiple(terminal_mult, default=pe_default, lo=4.0, hi=60.0)

    prices: dict[str, float] = {}
    if fcf_t > 0 and wacc > terminal_growth + 0.005:
        ev = fcf_t * (1.0 + terminal_growth) / (wacc - terminal_growth)
        price = fa._sane_anchor_price(spot, (ev - net_debt) / shares_t)
        if price is not None:
            prices["dcf"] = price
    staged_dcf = _staged_dcf_price(
        spot=spot,
        revenue=revenue,
        current_fcf_margin=current_fcf,
        target_fcf_margin=fcf_margin,
        revenue_cagr=revenue_cagr,
        terminal_growth=terminal_growth,
        wacc=wacc,
        shares=shares,
        share_change=share_change,
        net_debt=net_debt,
        ebit_margin=ebit_margin,
        ev_ebitda_mult=ev_ebitda_mult,
    )
    if staged_dcf is not None:
        prices["dcf_staged"] = staged_dcf
    # Path-driven DCF: identical to dcf_staged when no path is authored, but
    # driven by the explicit trajectory when the analyst supplies one.
    pathed_dcf = _staged_dcf_price(
        spot=spot,
        revenue=revenue,
        current_fcf_margin=current_fcf,
        target_fcf_margin=fcf_margin,
        revenue_cagr=revenue_cagr,
        terminal_growth=terminal_growth,
        wacc=wacc,
        shares=shares,
        share_change=share_change,
        net_debt=net_debt,
        ebit_margin=ebit_margin,
        ev_ebitda_mult=ev_ebitda_mult,
        revenue_growth_path=revenue_path,
        fcf_margin_path=fcf_margin_path,
        ebit_margin_path=ebit_margin_path,
    )
    if pathed_dcf is not None:
        prices["dcf_pathed"] = pathed_dcf
    # Segment sum-of-parts: prices each PIT segment independently and sums.
    # Returns None (→ omitted) for single-segment names, so sotp policies
    # gracefully fall back to consolidated methods there.
    sotp_price = _segment_sotp_price(
        packet, scenario, snapshot=snapshot, horizon=horizon)
    if sotp_price is not None:
        prices["sotp"] = sotp_price
    if eps_t is not None and eps_t > 0:
        price = fa._sane_anchor_price(spot, eps_t * pe_mult)
        if price is not None:
            prices["eps"] = price
    if ebitda_t > 0:
        price = fa._sane_anchor_price(spot, (ebitda_t * ev_ebitda_mult - net_debt) / shares_t)
        if price is not None:
            prices["ev_ebitda"] = price
    if revenue_t > 0:
        price = fa._sane_anchor_price(spot, (revenue_t * ev_sales_mult - net_debt) / shares_t)
        if price is not None:
            prices["ev_sales"] = price
        repaired_price = _ev_sales_repaired_price(
            spot=spot,
            revenue_t=revenue_t,
            revenue_cagr=revenue_cagr,
            fcf_margin=fcf_margin,
            shares_t=shares_t,
            net_debt=net_debt,
            sector=sector,
            ev_sales_mult=ev_sales_mult,
            flags=flags,
        )
        if repaired_price is not None:
            prices["ev_sales_repaired"] = repaired_price
    return prices


def operating_quantiles(
    *,
    packet_row: dict[str, Any],
    snapshot: dict[str, Any],
    policy: str,
) -> dict[str, Any] | None:
    packet = _json_load(packet_row.get("packet_json"))
    if not isinstance(packet, dict):
        return None
    scenarios = v4.normalize_probabilities(packet.get("scenarios") or [])
    if not scenarios:
        return None
    horizon = int(packet_row.get("horizon_days") or packet.get("horizon_days") or 0)
    if horizon <= 0:
        return None
    weights = _policy_weights(packet, snapshot, policy)
    points: list[tuple[float, float]] = []
    priced_scenarios = []
    for scenario in scenarios:
        method_prices = _scenario_method_prices(
            packet,
            scenario,
            snapshot=snapshot,
            horizon=horizon,
        )
        scen_weights = _scenario_policy_weights(packet, scenario, snapshot, policy)
        weighted = [
            (price, float(scen_weights[method]))
            for method, price in method_prices.items()
            if method in scen_weights and scen_weights[method] > 0 and price > 0
        ]
        denom = sum(weight for _, weight in weighted)
        if denom <= 0:
            continue
        price = sum(price * weight for price, weight in weighted) / denom
        probability = float(scenario["probability"])
        points.append((price, probability))
        priced_scenarios.append({
            "name": str(scenario.get("name") or f"scenario_{len(priced_scenarios) + 1}"),
            "probability": probability,
            "price": price,
            "method_prices": method_prices,
        })
    if not points:
        return None
    quantiles = {
        "p10": _weighted_quantile(points, 0.10),
        "p50": _weighted_quantile(points, 0.50),
        "p90": _weighted_quantile(points, 0.90),
    }
    if any(_safe_float(vv) is None for vv in quantiles.values()):
        return None
    return {
        "quantiles": quantiles,
        "method_weights": weights,
        "coverage": len(priced_scenarios) / len(scenarios),
        "packet_hash": packet_row.get("packet_hash"),
        "priced_scenarios": priced_scenarios,
    }


def _blend_operating_quantiles(parts: list[dict[str, Any] | None]) -> dict[str, Any] | None:
    ok = [p for p in parts if p and p.get("quantiles")]
    if not ok:
        return None
    n = float(len(ok))
    q = {
        key: sum(float((p.get("quantiles") or {})[key]) for p in ok) / n
        for key in ("p10", "p50", "p90")
    }
    return {
        "quantiles": q,
        "method_weights": {"blend": "equal_weight_available_a1_a2"},
        "coverage": sum(float(p.get("coverage") or 0.0) for p in ok) / n,
        "packet_hash": [p.get("packet_hash") for p in ok],
        "priced_scenarios": [p.get("priced_scenarios") for p in ok],
    }


def _operating_source_quantiles(
    *,
    packets: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    snapshots: dict[tuple[str, str], dict[str, Any]],
    key: tuple[str, str, int],
    source: str,
    policy: str,
) -> dict[str, Any] | None:
    snapshot = snapshots.get((key[0], key[1]))
    if not snapshot:
        return None
    if source == "operating_blend":
        return _blend_operating_quantiles([
            operating_quantiles(
                packet_row=packets.get("a1", {}).get(key) or {},
                snapshot=snapshot,
                policy=policy,
            ),
            operating_quantiles(
                packet_row=packets.get("a2", {}).get(key) or {},
                snapshot=snapshot,
                policy=policy,
            ),
        ])
    row = packets.get(source, {}).get(key)
    if not row:
        return None
    return operating_quantiles(packet_row=row, snapshot=snapshot, policy=policy)


def default_candidates() -> list[OperatingBridgeCandidate]:
    out = [
        OperatingBridgeCandidate(
            "calibrated_passthrough",
            "a1",
            "sector_rules",
            0.0,
            "calibrated",
            1.0,
            0.0,
            "calibrated",
            1.0,
        )
    ]
    seen = {out[0].name}
    for source in ("a1", "a2", "operating_blend"):
        for policy in ("sector_rules", "native_methods", "dcf_comps", "balanced"):
            for weight in (0.25, 0.50, 0.75, 1.0):
                for width_source in ("calibrated", "operating"):
                    for width_mult in (0.90, 1.0, 1.10):
                        name = f"same_{source}_{policy}_cw{weight:.2f}_w{width_source}_m{width_mult:.2f}"
                        if name in seen:
                            continue
                        seen.add(name)
                        out.append(OperatingBridgeCandidate(
                            name,
                            source,
                            policy,
                            weight,
                            width_source,
                            width_mult,
                            weight,
                            width_source,
                            width_mult,
                        ))
    for source in ("a1", "operating_blend"):
        for policy in ("sector_rules", "dcf_comps", "balanced"):
            for weight365 in (0.50, 0.75, 1.0):
                name = f"only365_{source}_{policy}_cw{weight365:.2f}"
                if name in seen:
                    continue
                seen.add(name)
                out.append(OperatingBridgeCandidate(
                    name,
                    source,
                    policy,
                    0.0,
                    "calibrated",
                    1.0,
                    weight365,
                    "operating",
                    1.0,
                ))
    for source in ("a1", "a2", "operating_blend"):
        for policy in ("repaired_sector_rules", "repaired_dcf_comps", "repaired_balanced"):
            for weight in (0.10, 0.20, 0.35, 0.50, 0.75):
                for width_source in ("calibrated", "operating"):
                    for width_mult in (0.90, 1.0, 1.10):
                        name = f"repaired_{source}_{policy}_cw{weight:.2f}_w{width_source}_m{width_mult:.2f}"
                        if name in seen:
                            continue
                        seen.add(name)
                        out.append(OperatingBridgeCandidate(
                            name,
                            source,
                            policy,
                            weight,
                            width_source,
                            width_mult,
                            weight,
                            width_source,
                            width_mult,
                        ))
    for source in ("a1", "operating_blend"):
        for policy in ("repaired_sector_rules", "repaired_dcf_comps", "repaired_balanced"):
            for weight365 in (0.10, 0.20, 0.35, 0.50, 0.75):
                name = f"only365_repaired_{source}_{policy}_cw{weight365:.2f}"
                if name in seen:
                    continue
                seen.add(name)
                out.append(OperatingBridgeCandidate(
                    name,
                    source,
                    policy,
                    0.0,
                    "calibrated",
                    1.0,
                    weight365,
                    "calibrated",
                    1.0,
                ))
    # Schema v2 (2026-07-14): path-driven policies. On today's pathless cached
    # packets these price identically to their staged/repaired siblings, so
    # they are registered here to (a) prove the path plumbing scores
    # end-to-end through the standard sweep and (b) differentiate automatically
    # the moment schema-v2 packets with explicit trajectories/exit_method land,
    # with no bespoke one-off script.
    for source in ("a1", "a2", "operating_blend"):
        for policy in ("pathed_dcf_comps", "pathed_balanced", "native_exit"):
            for weight in (0.20, 0.35, 0.50):
                for width_mult in (0.90, 1.0, 1.10):
                    name = f"pathed_{source}_{policy}_cw{weight:.2f}_m{width_mult:.2f}"
                    if name in seen:
                        continue
                    seen.add(name)
                    out.append(OperatingBridgeCandidate(
                        name,
                        source,
                        policy,
                        weight,
                        "calibrated",
                        width_mult,
                        weight,
                        "calibrated",
                        width_mult,
                    ))
    # Schema v3 (2026-07-14): segment sum-of-parts policies. Even before any
    # analyst authors per-segment paths, the structural SOTP (per-segment base
    # margins + mix, consolidated growth) differentiates multi-segment mega-caps
    # from a single blended path. On single-segment names the sotp method is
    # absent and these renormalise onto the consolidated methods.
    for source in ("a1", "a2", "operating_blend"):
        for policy in ("sotp_dcf_comps", "sotp_balanced", "sotp_pathed_blend"):
            for weight in (0.20, 0.35, 0.50):
                for width_mult in (0.90, 1.0, 1.10):
                    name = f"sotp_{source}_{policy}_cw{weight:.2f}_m{width_mult:.2f}"
                    if name in seen:
                        continue
                    seen.add(name)
                    out.append(OperatingBridgeCandidate(
                        name,
                        source,
                        policy,
                        weight,
                        "calibrated",
                        width_mult,
                        weight,
                        "calibrated",
                        width_mult,
                    ))
    # Diagnostic checkpoint 2026-07-14: full operating-model policies were too
    # noisy, but EV/EBITDA carried the least-bad center and some 365d rank
    # signal. Keep small calibrated-width tilts in the standard sweep so future
    # validators can compare them without bespoke one-off scripts.
    for source in ("a1", "a2"):
        for weight in (0.05, 0.10, 0.15, 0.20, 0.25, 0.35):
            for width_mult in (0.90, 1.0, 1.10):
                name = f"small_ev_ebitda_{source}_cw{weight:.2f}_m{width_mult:.2f}"
                if name in seen:
                    continue
                seen.add(name)
                out.append(OperatingBridgeCandidate(
                    name,
                    source,
                    "ev_ebitda_only",
                    weight,
                    "calibrated",
                    width_mult,
                    weight,
                    "calibrated",
                    width_mult,
                ))
        for weight365 in (0.05, 0.10, 0.15, 0.20, 0.25, 0.35):
            for width_mult365 in (0.90, 1.0, 1.10):
                name = f"only365_ev_ebitda_{source}_cw{weight365:.2f}_m{width_mult365:.2f}"
                if name in seen:
                    continue
                seen.add(name)
                out.append(OperatingBridgeCandidate(
                    name,
                    source,
                    "ev_ebitda_only",
                    0.0,
                    "calibrated",
                    1.0,
                    weight365,
                    "calibrated",
                    width_mult365,
                ))
    for source in ("a1", "a2"):
        for policy in (
            "dcf_only",
            "staged_dcf_only",
            "pathed_dcf_only",
            "sotp_only",
            "eps_only",
            "ev_ebitda_only",
            "ev_sales_only",
            "repaired_ev_sales_only",
        ):
            name = f"diagnostic_{source}_{policy}"
            if name in seen:
                continue
            seen.add(name)
            out.append(OperatingBridgeCandidate(
                name,
                source,
                policy,
                1.0,
                "operating",
                1.0,
                1.0,
                "operating",
                1.0,
            ))
    return out


def _model_version(name: str) -> str:
    return f"{VALIDATION_PREFIX}:{name}"


def _candidate_rows(
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    packets: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    snapshots: dict[tuple[str, str], dict[str, Any]],
    *,
    candidate: OperatingBridgeCandidate,
    region: str,
    model_version: str | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cal_rows = sources.get("calibrated") or {}
    version = model_version or _model_version(candidate.name)
    for key, cal_row in sorted(cal_rows.items()):
        _symbol, _anchor, horizon = key
        cal_q = hybrid._q(cal_row)
        if not cal_q:
            continue
        if candidate.name == "calibrated_passthrough":
            operating_q = {"quantiles": cal_q, "coverage": None, "method_weights": {}}
        else:
            operating_q = _operating_source_quantiles(
                packets=packets,
                snapshots=snapshots,
                key=key,
                source=candidate.source,
                policy=candidate.policy,
            )
        if not operating_q:
            continue
        width_q = cal_q if candidate.width_source(horizon) == "calibrated" else operating_q["quantiles"]
        quantiles = hybrid.hybrid_quantiles(
            calibrated=cal_q,
            center=operating_q["quantiles"],
            width=width_q,
            center_weight=candidate.center_weight(horizon),
            width_mult=candidate.width_mult(horizon),
        )
        if not quantiles:
            continue
        payload = {
            "quantiles": quantiles,
            "basis": "v4_sota_operating_model_bridge",
            "model_version": version,
            "candidate": asdict(candidate),
            "source_models": {
                "calibrated": hybrid.CALIBRATED_MODEL,
                **mb.SOURCE_MODELS,
            },
            "source_quantiles": cal_q,
            "operating_quantiles": operating_q.get("quantiles"),
            "operating_method_weights": operating_q.get("method_weights") or {},
            "operating_price_coverage": operating_q.get("coverage"),
            "packet_hash": operating_q.get("packet_hash"),
            "ship_dark": True,
            "does_not_affect_price": True,
        }
        rows.append({
            "symbol": str(cal_row.get("symbol")).upper(),
            "region": region,
            "run_ts": str(cal_row.get("run_ts"))[:10],
            "model_version": version,
            "object_type": v4.OBJECT_TYPE,
            "payload_json": payload,
            "horizon_days": int(horizon),
            "spot_at_publish": cal_row.get("spot_at_publish"),
        })
    return rows


def _write_rows(conn, rows: list[dict[str, Any]], *, model_version: str) -> dict[str, Any]:
    out = {"rows": len(rows), "written": 0, "skipped": 0}
    for row in rows:
        payload = _json_load(row.get("payload_json")) or {}
        payload["model_version"] = model_version
        wrote = common.insert_ledger_row(
            conn,
            symbol=str(row.get("symbol")).upper(),
            region=str(row.get("region") or DEFAULT_REGION),
            run_ts=row.get("run_ts"),
            model_version=model_version,
            object_type=v4.OBJECT_TYPE,
            payload=payload,
            horizon_days=int(row.get("horizon_days") or 0),
            resolve_at=None,
            consensus_snapshot_json=None,
            spot_at_publish=_safe_float(row.get("spot_at_publish")),
        )
        if wrote:
            out["written"] += 1
        else:
            out["skipped"] += 1
    return out


def run(
    *,
    anchors: list[str],
    horizons: list[int],
    region: str = DEFAULT_REGION,
    candidates: list[OperatingBridgeCandidate] | None = None,
    write_candidate: str | None = None,
    write_best: bool = False,
    write_model_version: str = DEFAULT_WRITE_MODEL,
    dry_run: bool = True,
) -> dict[str, Any]:
    candidates = candidates or default_candidates()
    with get_engine().connect() as conn:
        sources = hybrid._load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        packets = mb._load_packet_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = hybrid._symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_rows = hybrid._load_sell_side_rows(
            conn, symbols=symbols, anchors=anchors, region=region)
        snapshots = _build_operating_snapshots(
            conn, sources=sources, context=context, anchors=anchors)

    candidate_rows = {
        c.name: _candidate_rows(
            sources, packets, snapshots, candidate=c, region=region)
        for c in candidates
    }
    candidate_metric_rows = {
        name: hybrid._candidate_metric_rows(rows, context=context)
        for name, rows in candidate_rows.items()
    }
    fixed = hybrid._fixed_from_metric_rows(candidate_metric_rows, horizons=horizons)
    best = hybrid._best_fixed(fixed)
    loo = {
        objective: hybrid._loo(
            candidates=candidates,  # type: ignore[arg-type]
            candidate_rows=candidate_rows,
            candidate_metric_rows=candidate_metric_rows,
            context=context,
            sell_side_rows=sell_side_rows,
            anchors=anchors,
            horizons=horizons,
            objective=objective,
        )
        for objective in ("crps", "p50", "rank")
    }

    selected_name = write_candidate or (best.get("name") if write_best else None)
    write_result = None
    if selected_name:
        selected_rows = [
            {**row, "model_version": write_model_version}
            for row in (candidate_rows.get(selected_name) or [])
        ]
        if dry_run:
            write_result = {
                "dry_run": True,
                "candidate": selected_name,
                "model_version": write_model_version,
                "rows": len(selected_rows),
                "written": len(selected_rows),
                "skipped": 0,
            }
        else:
            with get_engine().begin() as conn:
                write_result = {
                    "dry_run": False,
                    "candidate": selected_name,
                    "model_version": write_model_version,
                    **_write_rows(conn, selected_rows, model_version=write_model_version),
                }

    operating_counts: dict[str, int] = {}
    for source in ("a1", "a2", "operating_blend"):
        for policy in METHOD_POLICIES:
            count = 0
            for key in sources.get("calibrated", {}):
                if _operating_source_quantiles(
                    packets=packets,
                    snapshots=snapshots,
                    key=key,
                    source=source,
                    policy=policy,
                ):
                    count += 1
            operating_counts[f"{source}:{policy}"] = count

    return {
        "ok": True,
        "version": "v4_operating_bridge_validation:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "source_counts": {k: len(v) for k, v in sources.items()},
        "packet_counts": {k: len(v) for k, v in packets.items()},
        "coverage": {
            "operating_snapshot_cells": len(snapshots),
            "operating_quantile_counts": operating_counts,
        },
        "n_candidates": len(candidates),
        "candidate_rows": {k: len(v) for k, v in candidate_rows.items()},
        "best_fixed": best,
        "fixed": fixed,
        "loo": loo,
        "write": write_result,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--write-candidate", default=None)
    ap.add_argument("--write-best", action="store_true")
    ap.add_argument("--write-model-version", default=DEFAULT_WRITE_MODEL)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    res = run(
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        region=args.region,
        write_candidate=args.write_candidate,
        write_best=args.write_best,
        write_model_version=args.write_model_version,
        dry_run=not args.yes,
    )
    text_out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(text_out + "\n")
    print(text_out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
