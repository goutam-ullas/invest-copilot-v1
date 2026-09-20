"""What the Price Needs, release 3 (2026-09-12): the bar over time, the
"bar moved" card, and the book view.

history()    the read ledger's rows for one driver (what the price needed,
             day by day), beside the prints that landed, with the outcome the
             ledger scored. Deterministic; the ledger is written once a day by
             the daily refresh and never edited.
bar_moved()  a Today card when what the price needs on a held name's top
             driver has moved, since the row a week earlier, by more than half
             the driver's own print-to-print standard deviation. One card per
             real move, not one per tick.
book()       one line per holding: the driver the price rests on, its bar,
             trend, last print, the six-word state against the bar, and the
             user's own bar; then the dependencies holdings share through the
             counterparties on file. Read from the persisted values, no kernel
             run.
"""
from __future__ import annotations

import json
import logging
import statistics
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

_AT_BAND = 0.01
MOVE_WINDOW_DAYS = 7
MIN_MOVE_ABS = 0.02          # with fewer than three prints, a move counts from two points


# ---------------------------------------------------------------------------
# The bar over time
# ---------------------------------------------------------------------------
def history(symbol: str, driver_id: str, conn, region: str = "us", *, limit: int = 400) -> dict[str, Any]:
    sym = symbol.upper()
    try:
        rows = conn.execute(text(
            "SELECT read_at, price_needs, trend, spot, last_print, last_print_period, outcome, next_print, next_print_period, driver_label, unit, structure_version "
            "FROM driver_read_ledger WHERE symbol = :s AND region = :r AND driver_id = :d ORDER BY read_at ASC LIMIT :n"),
            {"s": sym, "r": region, "d": driver_id, "n": limit}).fetchall()
        obs = conn.execute(text(
            "SELECT period_end, value, source FROM driver_kpi_observations WHERE symbol = :s AND region = :r AND driver_id = :d "
            "ORDER BY period_end DESC LIMIT 12"), {"s": sym, "r": region, "d": driver_id}).fetchall()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return {"ok": False, "symbol": sym, "driver_id": driver_id, "error": str(e)[:120]}
    bars = [{"read_at": str(r[0])[:10], "price_needs": float(r[1]), "trend": None if r[2] is None else float(r[2]),
             "spot": None if r[3] is None else float(r[3]), "last_print": None if r[4] is None else float(r[4]),
             "last_print_period": str(r[5])[:10] if r[5] else None, "outcome": r[6],
             "next_print": None if r[7] is None else float(r[7]), "next_print_period": str(r[8])[:10] if r[8] else None,
             "structure_version": r[11]}
            for r in rows]
    prints = [{"period_end": str(o[0])[:10], "value": float(o[1]), "source": o[2]} for o in reversed(obs)]
    from .labels import humanize_label
    label = humanize_label(rows[-1][9] if rows else None, driver_id)
    unit = rows[-1][10] if rows else "pct"
    moved = _moved(bars, prints)
    return {"ok": True, "symbol": sym, "driver_id": driver_id, "label": label or driver_id, "unit": unit or "pct",
            "bars": bars, "prints": prints, "first_read": bars[0]["read_at"] if bars else None, "n_days": len({b["read_at"] for b in bars}),
            "moved": moved,
            "basis": ("each point is what the price needed on that day, sealed in the read ledger; the dots are the prints that landed; "
                      "the ledger is written once a trading day from the daily refresh and never edited")}


def _threshold(prints: list[dict]) -> float:
    vals = [p["value"] for p in prints if p.get("value") is not None]
    if len(vals) >= 3:
        try:
            return max(0.005, 0.5 * statistics.pstdev(vals))
        except Exception:
            pass
    return MIN_MOVE_ABS


def _moved(bars: list[dict], prints: list[dict], window_days: int = MOVE_WINDOW_DAYS) -> dict[str, Any] | None:
    """The change in the bar over the window, against half the prints' sd."""
    if len(bars) < 2:
        return None
    last = bars[-1]
    try:
        cutoff = (date.fromisoformat(last["read_at"]) - timedelta(days=window_days)).isoformat()
    except ValueError:
        return None
    # A bar is compared only with bars of the same structure version: a
    # re-derived model measures a different line, and that is its own event,
    # not a move.
    same = [b for b in bars if b.get("structure_version") == last.get("structure_version")]
    earlier = [b for b in same if b["read_at"] <= cutoff]
    ref = earlier[-1] if earlier else (same[0] if same else bars[0])
    rederived = None
    older = [b for b in bars if b.get("structure_version") != last.get("structure_version") and b["read_at"] < same[0]["read_at"]] if same else []
    if older:
        rederived = {"from_version": older[-1].get("structure_version"), "to_version": last.get("structure_version"),
                     "on": same[0]["read_at"], "bar_before": older[-1]["price_needs"], "bar_after": same[0]["price_needs"]}
    if ref["read_at"] == last["read_at"]:
        return {"from": last["price_needs"], "to": last["price_needs"], "since": last["read_at"], "delta": 0.0,
                "threshold": round(_threshold(prints), 6), "material": False, "rederived": rederived,
                "basis": "one day on this structure version"} if rederived else None
    delta = last["price_needs"] - ref["price_needs"]
    thr = _threshold(prints)
    return {"from": ref["price_needs"], "to": last["price_needs"], "since": ref["read_at"], "delta": round(delta, 6),
            "threshold": round(thr, 6), "material": abs(delta) >= thr, "rederived": rederived,
            "basis": f"half the standard deviation of the last {min(len(prints), 12)} prints" if len(prints) >= 3 else "two points, no print history; a fixed two-point band"}


# ---------------------------------------------------------------------------
# The bar-moved card
# ---------------------------------------------------------------------------
def _top_driver(conn, symbol: str, region: str, *, model_version: int | None = None) -> str | None:
    """The driver with the largest price move per shock in the newest persisted sensitivities."""
    try:
        if model_version is not None:
            row = conn.execute(text(
                "SELECT driver_id FROM driver_sensitivities WHERE symbol = :s AND region = :r "
                "AND model_version = :v AND price_up IS NOT NULL AND price_down IS NOT NULL "
                "ORDER BY ABS(price_up - price_down) DESC LIMIT 1"),
                {"s": symbol, "r": region, "v": int(model_version)}).fetchone()
        else:
            row = conn.execute(text(
                "SELECT driver_id FROM driver_sensitivities WHERE symbol = :s AND region = :r "
                "AND model_version = (SELECT MAX(model_version) FROM driver_sensitivities WHERE symbol = :s AND region = :r) "
                "AND price_up IS NOT NULL AND price_down IS NOT NULL "
                "ORDER BY ABS(price_up - price_down) DESC LIMIT 1"), {"s": symbol, "r": region}).fetchone()
        return str(row[0]) if row else None
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def bar_moved(conn, user_id: str, region: str = "us") -> tuple[list[dict], dict]:
    """Holding-altitude cards: the bar on a held name's top driver moved materially this week."""
    cards: list[dict] = []
    try:
        syms = [str(r[0]).upper() for r in conn.execute(text(
            "SELECT DISTINCT symbol FROM portfolio_positions WHERE user_id = :u AND symbol IS NOT NULL AND COALESCE(qty, 0) > 0"),
            {"u": user_id}).fetchall() if r[0]]
        checked = 0
        for sym in syms:
            did = _top_driver(conn, sym, region)
            if not did:
                continue
            h = history(sym, did, conn, region)
            if not h.get("ok") or not h.get("moved"):
                continue
            checked += 1
            m = h["moved"]
            unit = h.get("unit") or "pct"
            fmt = (lambda v: f"{v * 100:.1f}%") if unit == "ratio" else (lambda v: f"{v * 100:+.1f}%")
            rd = m.get("rederived")
            if rd and rd.get("on") and rd["on"] >= (h["bars"][-1]["read_at"] if h["bars"] else ""):
                # A re-derivation is its own card, once, on the day it lands.
                cards.append({
                    "id": f"rederived:{sym}:{did}:{rd['on']}", "altitude": "holding", "symbol": sym,
                    "kind": "bar_rederived", "materiality": 0.8, "exposure_pct": None,
                    "headline": (f"The model for {sym} was re-derived (v{rd['from_version']} → v{rd['to_version']}); "
                                 f"what the price needs from {h['label']} is now measured on the new lines: {fmt(rd['bar_after'])} against {fmt(rd['bar_before'])} on the old"),
                    "detail": {"driver_id": did, "label": h["label"], **rd, "spot": h["bars"][-1].get("spot")},
                })
                continue
            if not m["material"]:
                continue
            cards.append({
                "id": f"bar_moved:{sym}:{did}:{h['bars'][-1]['read_at']}", "altitude": "holding", "symbol": sym,
                "kind": "bar_moved", "materiality": 1.0, "exposure_pct": None,
                "headline": (f"What the price needs from {h['label']} moved from {fmt(m['from'])} to {fmt(m['to'])} "
                             f"since {m['since']}"),
                "detail": {"driver_id": did, "label": h["label"], "from": m["from"], "to": m["to"], "since": m["since"],
                           "threshold": m["threshold"], "basis": m["basis"], "spot": h["bars"][-1].get("spot")},
            })
        return cards, {"name": "bar_moved", "ran": True, "detail": f"{checked} held names with a bar history, {len(cards)} moved"}
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("triage: bar-moved source failed: %s", e)
        return [], {"name": "bar_moved", "ran": False, "reason": str(e)}


# ---------------------------------------------------------------------------
# The book
# ---------------------------------------------------------------------------
def _state(value: float | None, bar: float | None, *, print_: bool = False) -> str:
    if value is None or bar is None:
        return "not observable"
    d = float(value) - float(bar)
    if abs(d) <= _AT_BAND:
        return "at"
    if d > 0:
        return "cleared" if print_ else "above"
    return "below"


def _labels(conn, symbol: str, region: str) -> dict[str, str]:
    try:
        from .store import latest_structure
        row = latest_structure(conn, symbol, region)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        row = None
    from .labels import humanize_label
    out: dict[str, str] = {}
    st = (row or {}).get("structure") or {}
    for seg in st.get("segments") or []:
        for d in seg.get("drivers") or []:
            if d.get("id"):
                out[d["id"]] = humanize_label(d.get("label"), d["id"])
    for d in st.get("margin_drivers") or []:
        if d.get("id"):
            out[d["id"]] = humanize_label(d.get("label"), d["id"])
    return out


def rests_on(conn, symbol: str, region: str = "us", *, user_id: str | None = None,
             model_version: int | None = None) -> dict[str, Any] | None:
    """The driver the price rests on and its bar, from the persisted values."""
    sym = symbol.upper()
    did = _top_driver(conn, sym, region, model_version=model_version)
    if not did:
        return None
    try:
        if model_version is not None:
            rows = conn.execute(text(
                "SELECT source, horizon_idx, value FROM driver_values WHERE symbol = :s AND region = :r AND driver_id = :d "
                "AND model_version = :v AND source IN ('reported', 'trend', 'price_implied') AND horizon_idx IN (0, 1)"),
                {"s": sym, "r": region, "d": did, "v": int(model_version)}).fetchall()
        else:
            rows = conn.execute(text(
                "SELECT source, horizon_idx, value FROM driver_values WHERE symbol = :s AND region = :r AND driver_id = :d "
                "AND model_version = (SELECT MAX(model_version) FROM driver_values WHERE symbol = :s AND region = :r) "
                "AND source IN ('reported', 'trend', 'price_implied') AND horizon_idx IN (0, 1)"),
                {"s": sym, "r": region, "d": did}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    vals = {(r[0], int(r[1])): (None if r[2] is None else float(r[2])) for r in rows}
    bar = vals.get(("price_implied", 1))
    trend = vals.get(("trend", 1))
    last = vals.get(("reported", 0))
    your = None
    if user_id:
        try:
            row = conn.execute(text(
                "SELECT user_driver_values_json FROM examined_conviction WHERE user_id = :u AND symbol = :s "
                "AND user_driver_values_json IS NOT NULL ORDER BY id DESC LIMIT 1"), {"u": user_id, "s": sym}).fetchone()
            if row and row[0]:
                dv = json.loads(row[0]) if isinstance(row[0], str) else row[0]
                if isinstance(dv, dict) and dv.get(did) is not None:
                    your = float(dv[did])
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
    from .labels import humanize_label
    label = _labels(conn, sym, region).get(did) or humanize_label(None, did)
    return {"driver_id": did, "label": label, "bar": bar, "trend": trend, "last_print": last,
            "analysis_version": model_version,
            "alone_unreachable": bar is None,
            "state": _state(last, bar, print_=True) if bar is not None else "not observable",
            "your_bar": your, "your_state": _state(your, bar) if (your is not None and bar is not None) else None}


def shared_dependencies(conn, holdings: list[dict], region: str = "us") -> list[dict]:
    """Counterparties two or more holdings depend on, with the weight resting on each."""
    from .cross_entity import counterparties_of
    by_cp: dict[str, list[dict]] = {}
    for h in holdings:
        if not h.get("structure"):
            continue
        try:
            cps = counterparties_of(h["symbol"], conn) or {}
        except Exception:
            cps = {}
        for cp, meta in cps.items():
            role = (meta or {}).get("role")
            if role != "customer":
                continue
            by_cp.setdefault(cp, []).append({
                "symbol": h["symbol"],
                "weight_pct": h.get("weight_pct"),
                "role": role,
            })
    out = []
    for cp, members in by_cp.items():
        if len(members) < 2:
            continue
        w = sum(float(m.get("weight_pct") or 0.0) for m in members)
        out.append({"counterparty": cp, "symbols": [m["symbol"] for m in members], "weight_pct": round(w, 2),
                    "basis": "these holdings' drivers carry claims from the same counterparty (the cross-entity table)"})
    out.sort(key=lambda x: -x["weight_pct"])
    return out
