"""What the Price Needs, release 2 (2026-09-12): the frontier and the bar in
dollars. Both are deterministic views on the same kernel the read runs on.

The frontier: the two drivers that move the price most, on a 7 x 7 grid; every
cell is the kernel's price for that pair with every other driver at trend; the
cells within ±2% of spot are the line the price sits on. Semantics match the
inversion's exactly: a growth level is the first-year rate on a path that fades
like trend (`fade_path`), a ratio holds -- so the cell at (the bar, trend)
prices to spot within the inversion's tolerance, and the cell at (trend,
trend) is the read's own at-trend price to the cent. The test holds both.

The bar in dollars: the driver's revenue line (its segment's latest fiscal
year, or consolidated revenue) compounded along the bar's path and along the
trend's path. Beside it, what named counterparties have stated with a figure
(the tier-1 cross-entity claims already on file), dated, as sentences. Dawo
does not divide the two: a denominator is a claim with a source, never an
estimate, and the reader does the one division.

Cached in-process for an hour per (region, symbol, structure version, spot,
driver kernel context).
"""
from __future__ import annotations

import json
import logging
import math
import time
from typing import Any

log = logging.getLogger(__name__)

_CACHE: dict[str, tuple[float, dict]] = {}
_TTL_S = 3600
GRID = 7                       # levels per axis, centred
ON_LINE = 0.02                 # a cell within ±2% of spot is "on" the line
YEARS = 5                      # the dollar path's horizon
_RATIO_STEP = 0.025            # a margin axis moves 2.5 points per cell
SECOND_AXIS_MIN_SHARE = 0.2    # the second axis must move the price at least a fifth as much as the first


def _level(v: Any, unit: str) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    if unit == "ratio":
        x = min(1.0, max(0.0, x))
    return round(x, 6)


def _dedup(vals: list[float]) -> list[float]:
    out: list[float] = []
    for v in sorted(vals):
        if not out or abs(v - out[-1]) > 1e-6:
            out.append(v)
    return out


def _levels(center: float, step: float, unit: str, anchors: list[Any] | None = None) -> list[float]:
    """Seven readable axis levels.

    The local grid still starts from the sensitivity step, but it widens when
    the bar, trend or last print would otherwise sit off screen. Those
    reference points are kept as exact ticks, with the remaining slots filled
    into the largest gaps.
    """
    half = GRID // 2
    c = _level(center, unit)
    if c is None:
        c = 0.0
    try:
        st = abs(float(step))
    except (TypeError, ValueError):
        st = _RATIO_STEP if unit == "ratio" else 0.05
    if not math.isfinite(st) or st <= 0:
        st = _RATIO_STEP if unit == "ratio" else 0.05

    required = _dedup([v for v in [_level(c, unit), *[_level(a, unit) for a in (anchors or [])]] if v is not None])
    local = [_level(c - half * st, unit), _level(c + half * st, unit)]
    vals = _dedup([*required, *[v for v in local if v is not None]])
    while len(vals) < GRID:
        vals = _dedup(vals)
        if len(vals) < 2:
            vals.append(round(vals[0] + st, 6) if vals else c)
            continue
        pairs = list(zip(vals, vals[1:]))
        left, right = max(pairs, key=lambda p: p[1] - p[0])
        mid = _level((left + right) / 2.0, unit)
        if mid is None or any(abs(mid - v) <= 1e-6 for v in vals):
            mid = _level(right + st, unit)
        if mid is None:
            break
        vals.append(mid)
    return _dedup(vals)[:GRID]


def _top_two_all(table: dict, sens: list[dict]) -> list[tuple[str, dict, dict]]:
    """The top two without the second-axis rule (to name the line that was dropped)."""
    from . import validity as DV
    spans = {s.get("driver_id"): s for s in sens if s.get("driver_id") and s.get("span_pct") is not None}
    rows = [(did, row, spans[did]) for did, row in (table.get("drivers") or {}).items()
            if not str(did).startswith("__") and not (row.get("trend") or {}).get("unpriceable")
            and DV.display_allowed(str(did), row)
            and ((row.get("trend") or {}).get("path") or [None])[0] is not None and did in spans]
    rows.sort(key=lambda t: (0 if (t[1].get("price_implied") or {}).get("value") is not None else 1, -float(t[2]["span_pct"])))
    return rows[:2]


def _top_two(table: dict, sens: list[dict]) -> list[tuple[str, dict, dict]]:
    """The two drivers with the largest price move per shock that have a path
    to shock; the priced one (the bar) first when there is one."""
    from . import validity as DV
    spans = {s.get("driver_id"): s for s in sens if s.get("driver_id") and s.get("span_pct") is not None}
    rows = []
    for did, row in (table.get("drivers") or {}).items():
        if str(did).startswith("__") or (row.get("trend") or {}).get("unpriceable"):
            continue
        if not DV.display_allowed(str(did), row):
            continue
        tp = (row.get("trend") or {}).get("path") or []
        if not tp or tp[0] is None:
            continue
        s = spans.get(did)
        if not s:
            continue
        rows.append((did, row, s))
    rows.sort(key=lambda t: (0 if (t[1].get("price_implied") or {}).get("value") is not None else 1, -float(t[2]["span_pct"])))
    if len(rows) >= 2 and float(rows[1][2]["span_pct"]) < SECOND_AXIS_MIN_SHARE * float(rows[0][2]["span_pct"] or 0.0):
        # A second axis that moves the price by less than a fifth of the first's
        # draws seven near-identical rows: the honest grid is one row.
        return rows[:1]
    return rows[:2]


def frontier_from(ctx: dict, table: dict, sens: list[dict]) -> dict[str, Any]:
    """The grid, from a built table (no I/O). Never raises: an empty answer says why."""
    from .values import fade_path, price_drivers
    spot = ctx.get("spot")
    top = _top_two(table, sens)
    if len(top) < 1 or spot is None:
        return {"ok": False, "reason": "no driver with a path and a sensitivity"}
    eff = table.get("effective_structure") or {}
    trend = table.get("trend_paths") or {}
    axes = []
    row_by_id: dict[str, dict] = {}
    for did, row, s in top:
        row_by_id[did] = row
        unit = row.get("unit") or "pct"
        t0 = float((row.get("trend") or {}).get("path")[0])
        bar = (row.get("price_implied") or {}).get("value")
        center = float(bar) if bar is not None else t0
        step = float(s.get("shock_size") or (_RATIO_STEP if unit == "ratio" else 0.05))
        if unit == "ratio":
            step = min(step, _RATIO_STEP * 2)
        rep = row.get("reported") or {}
        axes.append({"driver_id": did, "label": row.get("label") or did, "unit": unit, "levels": _levels(center, step, unit, [t0, rep.get("value")]),
                     "center": center, "step": step, "trend": t0, "bar": None if bar is None else float(bar),
                     "last_print": rep.get("value"), "last_print_period": str(rep.get("period_end"))[:10] if rep.get("period_end") else None})
    a = axes[0]
    b = axes[1] if len(axes) > 1 else None
    one_row = b is None

    def path_for(did: str, level: float, unit: str) -> list[float | None]:
        row = row_by_id.get(did) or {}
        tp = (row.get("trend") or {}).get("path") or []
        t0 = tp[0] if tp and tp[0] is not None else None
        if t0 is not None and abs(float(level) - float(t0)) <= 1e-6:
            return list(tp)
        return fade_path(level, ctx, unit)

    def price(la: float, lb: float | None) -> float | None:
        paths = dict(trend)
        paths[a["driver_id"]] = path_for(a["driver_id"], la, a["unit"])
        if b is not None and lb is not None:
            paths[b["driver_id"]] = path_for(b["driver_id"], lb, b["unit"])
        return price_drivers(ctx, eff, paths)

    cells: list[list[float | None]] = []
    states: list[list[str | None]] = []
    for lb in (b["levels"] if b else [None]):
        prow, srow = [], []
        for la in a["levels"]:
            p = price(la, lb)
            prow.append(None if p is None else round(float(p), 2))
            if p is None:
                srow.append(None)
            else:
                gap = float(p) / float(spot) - 1.0
                srow.append("on" if abs(gap) <= ON_LINE else "above" if gap > 0 else "below")
        cells.append(prow); states.append(srow)
    anchors = {"at_trend": price(a["trend"], b["trend"] if b else None),
               "at_bar": price(a["bar"], b["trend"] if b else None) if a["bar"] is not None else None,
               "read_at_trend": table.get("trend_price"), "spot": spot}
    second = _top_two_all(table, sens)
    why_one = None
    if one_row:
        why_one = (f"the next line, {second[1][1].get('label') or second[1][0]}, moves the price by less than a fifth as much as {a['label']}, so one row is the honest grid"
                   if len(second) > 1 else "no second line has a measured sensitivity")
    return {"ok": True, "spot": spot, "axes": {"a": a, "b": b}, "one_row": one_row, "why_one_row": why_one,
            "cells": cells, "states": states, "anchors": anchors, "on_line_band": ON_LINE,
            "basis": ((f"each cell is the model price with {a['label']} and {b['label']} at those levels and every other driver at trend; " if b
                       else f"each cell is the model price with {a['label']} at that level and every other driver at trend; ")
                      + "axes include the price-needs point, trend and last print when available; "
                      + "a growth level is the first-year rate fading like trend, a ratio holds; cells within ±2% of today's price are the line")}


def _segment_revenue(symbol: str, conn, structure: dict, driver_row: dict, driver_id: str) -> dict | None:
    """The dollar level the driver's growth applies to: its segment's latest
    fiscal-year revenue, or consolidated revenue for a total-revenue driver."""
    from . import model as M
    try:
        layer = M.segment_layer_from_data(symbol, conn)
    except Exception as e:
        log.debug("segment layer for %s: %s", symbol, e)
        return None
    rev = layer.get("revenue_by_fy") or {}
    seg_rev = layer.get("segment_revenue_by_fy") or {}
    seg = driver_row.get("segment")
    segd = next((s for s in structure.get("segments") or [] if s.get("id") == seg), None) if seg else None
    if seg:
        fys = sorted(fy for fy, m in seg_rev.items() if isinstance(m, dict) and m.get(seg) is not None)
        if fys:
            fy = fys[-1]
            label = (segd or {}).get("label") or seg.replace("_", " ")
            return {"level": float(seg_rev[fy][seg]), "fy": str(fy), "line": f"{label} revenue", "source": "company_segments"}
    fys = sorted(rev)
    if not fys:
        return None
    fy = fys[-1]
    weight = float((segd or {}).get("weight") or 0.0) if segd else 0.0
    if not seg or weight >= 0.999 or len(structure.get("segments") or []) <= 1:
        return {"level": float(rev[fy]), "fy": str(fy), "line": "revenue", "source": "xbrl"}
    if weight > 0:
        # No segment table on file: the structure's own share of revenue (from the
        # latest fiscal year's partition) times consolidated revenue, said as such.
        label = (segd or {}).get("label") or seg.replace("_", " ")
        return {"level": float(rev[fy]) * weight, "fy": str(fy), "line": f"{label} revenue ({weight:.0%} of revenue, the structure's share)",
                "source": "xbrl revenue × segment share"}
    return None


def _compound(level: float, path: list[float | None], years: int = YEARS) -> list[float]:
    out, v = [], level
    for t in range(years):
        g = path[t] if t < len(path) and path[t] is not None else (path[-1] if path and path[-1] is not None else 0.0)
        v = v * (1.0 + float(g))
        out.append(round(v, 2))
    return out


def _stated_figures(symbol: str, conn, region: str = "us", limit: int = 6) -> list[dict]:
    """Quantified claims by the company's counterparties, newest first, with
    their sources. Sentences, not numbers: Dawo does not parse the figure."""
    try:
        from .cross_entity import claims_of, counterparties_of
        out: list[dict] = []
        for cp, meta in (counterparties_of(symbol, conn) or {}).items():
            for c in claims_of(conn, cp, region, limit=20):
                if not c.get("quantified"):
                    continue
                out.append({"counterparty": cp, "relation": meta.get("relation") or meta.get("role"), "kind": c.get("kind"),
                            "title": c.get("title"), "description": c.get("description"), "filed": c.get("filed"),
                            "url": c.get("url"), "source": c.get("source"), "is_guidance": bool(c.get("is_guidance"))})
        # Spend-shaped claims first (they are the denominators a reader wants),
        # newest first within a kind, and no counterparty takes every slot.
        rank = {"capex": 0, "spend": 0, "capacity": 1, "backlog": 1, "demand": 2, "commitment": 3}
        out.sort(key=lambda x: (rank.get(str(x.get("kind") or ""), 4), 0 if x["is_guidance"] else 1, -int(str(x.get("filed") or "0").replace("-", "")[:8] or 0)))
        picked: list[dict] = []
        seen: dict[str, int] = {}
        for x in out:
            if seen.get(x["counterparty"], 0) >= 2:
                continue
            picked.append(x); seen[x["counterparty"]] = seen.get(x["counterparty"], 0) + 1
            if len(picked) >= limit:
                break
        return picked
    except Exception as e:
        log.debug("stated figures for %s: %s", symbol, e)
        return []


def scale_from(symbol: str, conn, structure: dict, table: dict, ctx: dict, driver_id: str, region: str = "us") -> dict[str, Any]:
    """The bar in dollars for one driver. Never raises."""
    from .values import fade_path
    row = (table.get("drivers") or {}).get(driver_id) or {}
    unit = row.get("unit") or "pct"
    figures = _stated_figures(symbol, conn, region)
    if unit == "ratio":
        return {
            "ok": False,
            "driver_id": driver_id,
            "label": row.get("label") or driver_id,
            "unit": unit,
            "reason": "this line is a margin, so its dollar effect depends on the revenue path above; Dawo shows it in the frontier rather than inventing a standalone dollar path",
            "stated_figures": figures,
            "basis": "Margins convert revenue into profit; the standalone dollars view is reserved for revenue drivers with a sourced revenue level.",
        }
    base = _segment_revenue(symbol, conn, structure, row, driver_id)
    if not base:
        return {"ok": False, "driver_id": driver_id, "reason": "no revenue level on file for this line", "stated_figures": figures}
    bar = (row.get("price_implied") or {}).get("value")
    trend_path = (row.get("trend") or {}).get("path") or []
    bar_path = fade_path(float(bar), ctx, unit) if bar is not None else None
    return {"ok": True, "driver_id": driver_id, "label": row.get("label") or driver_id, "unit": unit,
            "line": base["line"], "fy": base["fy"], "level": base["level"], "level_source": base["source"], "years": YEARS,
            "at_bar": _compound(base["level"], bar_path) if bar_path else None,
            "at_trend": _compound(base["level"], trend_path) if trend_path else None,
            "stated_figures": figures,
            "basis": (f"{base['line']} in FY{base['fy']} compounded along the bar's path and along the trend's path for {YEARS} years; "
                      "the figures beside it are what named counterparties stated, with sources; Dawo does not divide the two")}


def compute(symbol: str, region: str = "us", conn=None, *, require_active: bool = False) -> dict[str, Any]:
    """The frontier and the bar in dollars for a name, cached an hour. Never raises."""
    sym = symbol.upper()
    owns = conn is None
    try:
        if owns:
            from ...db import get_engine
            conn = get_engine().connect()
        from .structure_author import ensure_structure
        from . import values as V, inversion as I, sensitivity as S
        row = ensure_structure(sym, region, conn=conn)
        if not row:
            return {"ok": False, "symbol": sym, "reason": "no structure"}
        if require_active and row.get("status") != "active":
            return {"ok": False, "symbol": sym, "reason": "no active structure"}
        ctx = V.pricing_context(sym, conn, region)
        if not ctx:
            return {"ok": False, "symbol": sym, "reason": "no DCF inputs for this name"}
        structure = row["structure"]
        ctx = V.enrich_pricing_context(sym, conn, structure, ctx, region)
        kernel_sig = json.dumps(ctx.get("driver_kernel_context") or {}, sort_keys=True, default=str)
        key = f"{region}:{sym}:{row['version']}:{ctx.get('spot')}:{kernel_sig}"
        hit = _CACHE.get(key)
        if hit and time.time() - hit[0] < _TTL_S:
            return hit[1]
        table = V.build_table(sym, conn, structure, ctx, region)
        I.solve_all(ctx, structure, table)
        obs = V.observations(sym, conn, region)
        sens = S.measure(ctx, structure, table, obs)
        fr = frontier_from(ctx, table, sens)
        top_id = fr["axes"]["a"]["driver_id"] if fr.get("ok") else None
        if top_id is None:
            top = _top_two(table, sens)
            top_id = top[0][0] if top else None
        sc = scale_from(sym, conn, structure, table, ctx, top_id, region) if top_id else {"ok": False, "reason": "no driver to scale"}
        out = {"ok": True, "symbol": sym, "structure": {"version": row["version"], "status": row["status"]},
               "frontier": fr, "scale": sc,
               "note": "Research, not advice. Every cell is the model's arithmetic on the read's inputs; nothing here is a verdict."}
        _CACHE[key] = (time.time(), out)
        return out
    except Exception as e:
        log.exception("frontier.compute(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
