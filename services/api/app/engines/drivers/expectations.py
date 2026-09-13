"""The expectations shape, in a form a person can hold (What the Price Needs,
release 1, 2026-09-12).

Everything here is a deterministic view of the read the kernel already
produced: no new pricing, no model call. Four parts:

  sentence   the one sentence a reader remembers: the driver, the level, the
             horizon semantics ("next year, easing after"), and the two
             comparators (trend, then the last print), positional words only.
  ruler      one scale per driver with every yardstick as a marker: the last
             print, the trend, the street where the read carries it, and what
             the price needs. Ordered by how much the price moves per shock.
  path       the bar written out year by year beside the trend path, so
             "22% a year" is not read as flat for a decade.
  against    each yardstick stated relative to the bar in a six-word
             vocabulary: cleared / above / at / below / lean higher / lean
             lower, plus "not observable".

Language rules (design §6): positional words, never "cheap" or "expensive";
the street is a forecast and is labelled as one; no model-produced magnitude
reaches the evidence lines. The research-only copy test covers every string.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

# Positional words. Distances are in points of the driver's own unit.
_AT_BAND = 0.01          # within one point reads as "at"
_WELL_BAND = 0.15        # beyond fifteen points reads as "well above/below"

STATES = ("cleared", "above", "at", "below", "lean higher", "lean lower", "not observable")


def _pct(v: float | None, unit: str = "pct", digits: int = 0) -> str:
    if v is None:
        return "—"
    if unit == "ratio":
        return f"{v * 100:.{max(digits, 1)}f}%"
    return f"{v * 100:+.{digits}f}%"


def _positional(value: float | None, ref: float | None, *, well: bool = True) -> str | None:
    """Where `value` sits relative to `ref`, in words."""
    if value is None or ref is None:
        return None
    d = float(value) - float(ref)
    if abs(d) <= _AT_BAND:
        return "at"
    if well and abs(d) >= _WELL_BAND:
        return "well below" if d < 0 else "well above"
    return "below" if d < 0 else "above"


def _period_words(period_end: str | None) -> str | None:
    """'quarter to July 2026' from an ISO period end."""
    if not period_end:
        return None
    s = str(period_end)[:10]
    try:
        y, m = int(s[:4]), int(s[5:7])
    except ValueError:
        return None
    month = ("January", "February", "March", "April", "May", "June", "July", "August",
             "September", "October", "November", "December")[m - 1]
    return f"{month} {y}"


def _rows(read: dict) -> list[tuple[str, dict]]:
    return [(did, row) for did, row in (read.get("drivers") or {}).items() if not str(did).startswith("__")]


def _spans(read: dict) -> dict[str, float]:
    return {s.get("driver_id"): float(s.get("span_pct") or 0.0) for s in (read.get("sensitivities") or []) if s.get("driver_id")}


def _sens(read: dict, driver_id: str) -> dict | None:
    for s in read.get("sensitivities") or []:
        if s.get("driver_id") == driver_id:
            return s
    return None


def _order(read: dict) -> list[tuple[str, dict]]:
    spans = _spans(read)
    rows = _rows(read)
    # The driver a price rests on: the priced one with the largest span first;
    # then the rest by span; unpriceable lines last.
    def key(item: tuple[str, dict]) -> tuple[int, int, float]:
        did, row = item
        priced = (row.get("price_implied") or {}).get("value") is not None
        unpriceable = bool((row.get("trend") or {}).get("unpriceable"))
        return (1 if unpriceable else 0, 0 if priced else 1, -spans.get(did, 0.0))
    return sorted(rows, key=key)


def _verb(row: dict) -> str:
    unit = row.get("unit") or "pct"
    kind = (row.get("kind") or "").lower()
    if unit == "ratio":
        return "hold at" if kind in ("margin", "cost") else "run at"
    return "grow"


def sentence(read: dict) -> dict[str, Any]:
    """The one sentence, with the parts it was built from."""
    ordered = _order(read)
    price = read.get("price") or {}
    spot = price.get("spot")
    top = next(((did, row) for did, row in ordered if (row.get("price_implied") or {}).get("value") is not None), None)
    priced_ids = [did for did, row in ordered if (row.get("price_implied") or {}).get("value") is not None]
    if top is None:
        cd = (price.get("needs_common_growth_delta") or {}).get("value")
        if cd is None:
            return {"text": None, "parts": {}, "basis": "no driver solved and no common delta"}
        word = "above" if cd > 0 else "below"
        text = (f"For today's price to be right, every growth line has to run about {abs(cd) * 100:.0f} points a year "
                f"{word} its own trend. No single line can reach the price on its own.")
        return {"text": text, "parts": {"common_delta": cd}, "basis": "no single driver reaches the price; the common delta is the read"}
    did, row = top
    unit = row.get("unit") or "pct"
    label = row.get("label") or did.replace("_", " ")
    bar = float(row["price_implied"]["value"])
    trend_path = (row.get("trend") or {}).get("path") or []
    t0 = trend_path[0] if trend_path and trend_path[0] is not None else None
    rep = row.get("reported") or {}
    last, period = rep.get("value"), rep.get("period_end")
    vs_trend = _positional(bar, t0, well=False)
    vs_print = _positional(bar, last)
    horizon = "next year, easing toward the long run after that" if unit != "ratio" else "for the whole horizon"
    text = (f"For today's price to be right, {label} has to {_verb(row)} about {_pct(bar, unit)} {horizon}, "
            f"with every other line on its own trend.")
    comps = []
    if vs_trend:
        comps.append(f"{vs_trend} its trend ({_pct(t0, unit)})")
    if vs_print:
        comps.append(f"{vs_print} the last print ({_pct(last, unit)}{', ' + _period_words(period) if _period_words(period) else ''})")
    if comps:
        text += " That is " + " and ".join(comps) + "."
    # The other dimension (register 74): the last print held for N years. Said
    # when the print is above the bar, which is when a reader asks "for how long".
    dur = (row.get("price_implied") or {}).get("duration") or {}
    if unit != "ratio" and dur.get("years") is not None and last is not None and float(last) > bar:
        if dur["years"] > 0:
            text += f" Or the last print of {_pct(last, unit)} held for {dur['years']:.1f} years before it fades."
        else:
            text += f" Fading from now, the last print of {_pct(last, unit)} would already carry the model above today's price."
    others = [d for d in priced_ids if d != did]
    if not others:
        text += " No other line can reach the price on its own."
    else:
        names = [((read.get("drivers") or {}).get(d) or {}).get("label") or d.replace("_", " ") for d in others]
        text += f" {len(others)} other line{'s' if len(others) != 1 else ''} could reach it alone: {', '.join(names)}."
    sub = None
    s = _sens(read, did)
    if s and s.get("price_down") is not None and s.get("price_up") is not None and s.get("shock_size"):
        pts = float(s["shock_size"]) * 100
        pts_s = f"{pts:.1f}".rstrip("0").rstrip(".")           # 5, 20.3 — never 20.3408
        sub = (f"A {pts_s}-point miss on that line prices the model at ${float(s['price_down']):,.0f}; "
               f"a {pts_s}-point beat, ${float(s['price_up']):,.0f}.")
    return {"text": text, "sub": sub,
            "parts": {"driver_id": did, "label": label, "unit": unit, "bar": bar, "trend": t0, "last_print": last, "duration_years": dur.get("years"),
                      "last_print_period": str(period)[:10] if period else None, "vs_trend": vs_trend, "vs_print": vs_print,
                      "spot": spot, "others_that_reach": others},
            "basis": "the driver with the largest price move per shock that reaches the price alone, with the rest at trend"}


def ruler(read: dict, limit: int = 8) -> list[dict[str, Any]]:
    """One row per driver: the markers on a shared scale, sorted by sensitivity."""
    spans = _spans(read)
    out = []
    for did, row in _order(read)[:limit]:
        unit = row.get("unit") or "pct"
        rep = row.get("reported") or {}
        trend_path = (row.get("trend") or {}).get("path") or []
        cons = (row.get("consensus") or {}).get("path") or []
        pi = (row.get("price_implied") or {}).get("value")
        t0 = trend_path[0] if trend_path and trend_path[0] is not None else None
        street = cons[0] if cons and cons[0] is not None else None
        # The scale is set by the comparison that matters (the bar, the trend,
        # the street), padded; a hyper-growth print (NVDA's +117%) sits off the
        # scale and the page draws it at the edge with an arrow. Before, the
        # print set the scale and the bar and trend shared 20 px.
        marks = [v for v in (t0, street, pi) if v is not None]
        if not marks and rep.get("value") is not None:
            marks = [rep["value"]]
        if unit == "ratio":
            span = max(0.10, (max(marks) - min(marks)) if marks else 0.10)
            lo = max(0.0, (min(marks) if marks else 0.5) - span * 0.6); hi = min(1.0, (max(marks) if marks else 0.5) + span * 0.6)
        else:
            span = max(0.20, (max(marks) - min(marks)) if marks else 0.20)
            lo = (min(marks) if marks else 0.0) - span * 0.75; hi = (max(marks) if marks else 0.2) + span * 0.75
            lo = min(lo, 0.0) if (min(marks) if marks else 0.0) < 0.15 else lo
        print_off = rep.get("value") is not None and not (lo <= float(rep["value"]) <= hi)
        out.append({
            "driver_id": did, "label": row.get("label") or did.replace("_", " "), "unit": unit,
            "last_print": {"value": rep.get("value"), "period_end": str(rep.get("period_end"))[:10] if rep.get("period_end") else None,
                           "n": rep.get("n_observations")},
            "trend": t0, "street": street, "price_needs": pi,
            "alone_unreachable": pi is None and not bool((row.get("trend") or {}).get("unpriceable")),
            "unpriceable": bool((row.get("trend") or {}).get("unpriceable")),
            "span_pct": spans.get(did),
            "scale": {"min": round(lo, 6), "max": round(hi, 6)},
            "print_off_scale": bool(print_off),
            "street_basis": "a third party's forecast (the street's revenue estimates chained from the last print)" if street is not None else None,
        })
    return out


def path(read: dict, ctx: dict | None = None) -> dict[str, Any] | None:
    """The bar year by year beside the trend for the driver the price rests on."""
    from .values import fade_path, HORIZON
    s = sentence(read)
    did = (s.get("parts") or {}).get("driver_id")
    if not did:
        return None
    row = (read.get("drivers") or {}).get(did) or {}
    unit = row.get("unit") or "pct"
    bar = float(row["price_implied"]["value"])
    trend_path = list((row.get("trend") or {}).get("path") or [])
    if ctx is not None:
        bar_path = fade_path(bar, ctx, unit)
    else:
        # No kernel context (a stored read): fade with the trend's own ratio so
        # the shape is the trend's, anchored on the bar.
        if unit == "ratio" or not trend_path or not trend_path[0]:
            bar_path = [bar] * max(HORIZON, len(trend_path) or HORIZON)
        else:
            t0 = float(trend_path[0])
            bar_path = [bar * (float(t) / t0) if t is not None and t0 else bar for t in trend_path]
    cons = list((row.get("consensus") or {}).get("path") or [])
    rep = row.get("reported") or {}
    st_total = ((read.get("price") or {}).get("street_total") or {}) if isinstance(read, dict) else {}
    st_path = list(st_total.get("path") or []) if unit == "pct" else []
    return {"driver_id": did, "label": row.get("label") or did, "unit": unit,
            "street_total": [None if v is None else round(float(v), 6) for v in st_path] if any(v is not None for v in st_path) else None,
            "street_total_basis": st_total.get("basis") if any(v is not None for v in st_path) else None,
            "years": list(range(1, len(bar_path) + 1)),
            "price_needs": [round(float(v), 6) for v in bar_path],
            "trend": [None if v is None else round(float(v), 6) for v in trend_path],
            "street": [None if v is None else round(float(v), 6) for v in cons] if any(v is not None for v in cons) else None,
            "last_print": {"value": rep.get("value"), "period_end": str(rep.get("period_end"))[:10] if rep.get("period_end") else None},
            "basis": ("the bar is the first-year rate on a path fading to the model's long run with the trend's half-life; "
                      "the trend path is the kernel's own; the street, where shown, is a forecast")}


def _state_vs_bar(value: float | None, bar: float | None, *, print_: bool = False) -> str:
    if value is None or bar is None:
        return "not observable"
    d = float(value) - float(bar)
    if abs(d) <= _AT_BAND:
        return "at"
    if d > 0:
        return "cleared" if print_ else "above"
    return "below"


def against(read: dict) -> dict[str, Any] | None:
    """Each yardstick relative to the bar on the driver the price rests on."""
    s = sentence(read)
    did = (s.get("parts") or {}).get("driver_id")
    if not did:
        return None
    row = (read.get("drivers") or {}).get(did) or {}
    unit = row.get("unit") or "pct"
    bar = float(row["price_implied"]["value"])
    lines: list[dict[str, Any]] = []
    rep = row.get("reported") or {}
    if rep.get("value") is not None:
        st = _state_vs_bar(rep.get("value"), bar, print_=True)
        lines.append({"yardstick": "The last print", "state": st,
                      "detail": f"{_pct(rep.get('value'), unit)} for the period to {str(rep.get('period_end'))[:10]}, against today's bar of {_pct(bar, unit)}",
                      "source": rep.get("source") or "filing", "basis": "against today's bar; the bar on the day it printed is in the read ledger from the day the ledger began"})
    else:
        lines.append({"yardstick": "The last print", "state": "not observable", "detail": "no print on file for this line", "source": None})
    cons = (row.get("consensus") or {}).get("path") or []
    if cons and cons[0] is not None:
        lines.append({"yardstick": "The street", "state": _state_vs_bar(cons[0], bar),
                      "detail": f"the street's estimates imply about {_pct(cons[0], unit)} next year — a forecast, not a print",
                      "source": "consensus"})
    ev = (read.get("evidence") or {}).get(did) or {}
    f, a = int(ev.get("for") or 0), int(ev.get("against") or 0)
    if f or a:
        lean = ev.get("lean")
        st = "lean higher" if lean == "higher" else "lean lower" if lean == "lower" else "at"
        lines.append({"yardstick": "Filings and calls", "state": st,
                      "detail": f"{f} claim{'s' if f != 1 else ''} for, {a} against, on this line", "source": "tagged claims"})
    else:
        lines.append({"yardstick": "Filings and calls", "state": "not observable",
                      "detail": "no claims tagged to this line yet", "source": "tagged claims"})
    for w in read.get("watches") or []:
        if w.get("driver_id") != did:
            continue
        total = int(w.get("total") or len(w.get("conditions") or []) or 0)
        answered = int(w.get("answered") or 0)
        fired = int(w.get("fired") or 0)
        st = "not observable" if answered < total else ("below" if fired else "at")
        lines.append({"yardstick": f"The watch: {w.get('label')}", "state": st,
                      "detail": (f"{answered} of {total} conditions observable; {fired} fired" if total else "no conditions"),
                      "source": "watch"})
    return {"driver_id": did, "label": row.get("label") or did, "bar": bar, "unit": unit, "lines": lines,
            "vocabulary": list(STATES)}


def build(read: dict, ctx: dict | None = None) -> dict[str, Any]:
    """Attach-ready: {sentence, ruler, path, against}. Never raises."""
    try:
        return {"sentence": sentence(read), "ruler": ruler(read), "path": path(read, ctx), "against": against(read),
                "basis": "deterministic views of the read; nothing here is a new price or a model's words"}
    except Exception as e:
        log.warning("expectations.build failed: %s", e)
        return {"sentence": {"text": None, "parts": {}, "basis": f"unavailable: {str(e)[:80]}"}, "ruler": [], "path": None, "against": None}
