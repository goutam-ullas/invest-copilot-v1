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

from . import validity as DV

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


def _has_company_print(row: dict) -> bool:
    rep = row.get("reported") or {}
    return rep.get("value") is not None


def _growth_base_ids(driver_id: str) -> list[str]:
    """Underlying line ids for a growth driver, if the structure contains one.

    A segment growth rate is only a usable price-needs line when the reported
    segment it grows is observed. If both `edge_computing_revenue_growth` and
    `edge_computing_revenue` exist and the base line is unobserved, letting the
    growth twin carry the read presents an unmapped line as investable math.
    """
    did = str(driver_id or "")
    out: list[str] = []
    for suffix in ("_growth", "_rate"):
        if did.endswith(suffix):
            out.append(did[: -len(suffix)])
    if did.endswith("_revenue_growth"):
        out.append(did[: -len("_growth")])
    # Preserve order while dropping duplicates.
    seen: set[str] = set()
    return [x for x in out if x and not (x in seen or seen.add(x))]


def _price_admission(read: dict, driver_id: str, row: dict) -> tuple[bool, str | None]:
    """Whether the row may be presented as a line that reaches today's price.

    The kernel may compute a solve for a mathematically present variable. The
    public read has a stricter contract: the variable must also be grounded in
    the company's observed reporting surface.
    """
    pi = (row.get("price_implied") or {}).get("value")
    if pi is None:
        return False, None
    validity = row.get("issuer_driver_validity") or DV.driver_validity(driver_id, row)
    if not validity.get("price_needs_allowed"):
        return False, str(validity.get("root_cause") or "issuer_driver_invalid")
    if bool((row.get("trend") or {}).get("unpriceable")):
        return False, "unobserved"
    if not _has_company_print(row):
        return False, "no_company_print"
    by_id = dict(_rows(read))
    for base_id in _growth_base_ids(driver_id):
        base = by_id.get(base_id)
        if not base:
            continue
        if bool((base.get("trend") or {}).get("unpriceable")) or not _has_company_print(base):
            return False, "base_line_unobserved"
    return True, None


def driver_admissions(read: dict) -> dict[str, dict[str, Any]]:
    """Admission metadata for every driver row in the read.

    Consumers that still render the raw driver table use this to distinguish a
    true "can't reach" from a blocked solve whose arithmetic exists but whose
    line is not investor-ready.
    """
    out: dict[str, dict[str, Any]] = {}
    for did, row in _rows(read):
        admitted, reason = _price_admission(read, did, row)
        pi = (row.get("price_implied") or {}).get("value")
        out[did] = {
            "status": "admitted" if admitted else reason,
            "blocked_price_needs": pi if pi is not None and not admitted else None,
            "issuer_driver_validity": row.get("issuer_driver_validity") or DV.driver_validity(did, row),
        }
    return out


def _spans(read: dict) -> dict[str, float]:
    return {s.get("driver_id"): float(s.get("span_pct") or 0.0) for s in (read.get("sensitivities") or []) if s.get("driver_id")}


def _sens(read: dict, driver_id: str) -> dict | None:
    for s in read.get("sensitivities") or []:
        if s.get("driver_id") == driver_id:
            return s
    return None


def _local_sensitivity_subline(read: dict, driver_id: str, bar: float | None) -> str | None:
    """Describe the shock bracket as local sensitivity, not as the full solve.

    If the solved bar says a driver can reproduce spot but the local ±shock
    bracket stays below spot, presenting the bracket alone looks like a
    contradiction. In that case, make the locality explicit and point back to
    the solved price-needs level.
    """
    s = _sens(read, driver_id)
    if not s or s.get("price_down") is None or s.get("price_up") is None or not s.get("shock_size"):
        return None
    pts = float(s["shock_size"]) * 100
    pts_s = f"{pts:.1f}".rstrip("0").rstrip(".")           # 5, 20.3 — never 20.3408
    down = float(s["price_down"])
    up = float(s["price_up"])
    spot_raw = (read.get("price") or {}).get("spot")
    try:
        spot = float(spot_raw)
    except (TypeError, ValueError):
        spot = None
    if spot and bar is not None:
        lo, hi = min(down, up), max(down, up)
        if hi < spot * 0.98:
            return (
                f"A local {pts_s}-point lower/higher bracket runs ${down:,.0f} to ${up:,.0f}, "
                f"still below today's ${spot:,.0f}; the solved level above is the full price-needs point."
            )
    # Say the direction of the assumption, not "miss/beat". A lower value is
    # bad for revenue but good for some cost lines, and inverted kernels can
    # make loaded labels read as arithmetic errors.
    return (f"A {pts_s}-point move lower on that line prices the model at ${down:,.0f}; "
            f"a {pts_s}-point move higher, ${up:,.0f}.")


def _order(read: dict) -> list[tuple[str, dict]]:
    spans = _spans(read)
    rows = _rows(read)
    # The driver a price rests on: the priced one with the largest span first;
    # then the rest by span; unpriceable lines last.
    def key(item: tuple[str, dict]) -> tuple[int, int, float]:
        did, row = item
        priced, _ = _price_admission(read, did, row)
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
    top = next(((did, row) for did, row in ordered if _price_admission(read, did, row)[0]), None)
    priced_ids = [did for did, row in ordered if _price_admission(read, did, row)[0]]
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
    if unit != "ratio" and dur.get("years") is not None and last is not None:
        if dur["years"] > 0:
            text += f" Or the last print of {_pct(last, unit)} held for {dur['years']:.1f} years before it fades."
        elif float(last) > bar:
            text += f" Fading from now, the last print of {_pct(last, unit)} would already carry the model above today's price."
    others = [d for d in priced_ids if d != did]
    if not others:
        text += " No other line can reach the price on its own."
    else:
        names = [((read.get("drivers") or {}).get(d) or {}).get("label") or d.replace("_", " ") for d in others]
        text += f" {len(others)} other line{'s' if len(others) != 1 else ''} could reach it alone: {', '.join(names)}."
    sub = _local_sensitivity_subline(read, did, bar)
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
        pi_raw = (row.get("price_implied") or {}).get("value")
        admitted, admission_status = _price_admission(read, did, row)
        pi = pi_raw if admitted else None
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
            "blocked_price_needs": pi_raw if pi_raw is not None and not admitted else None,
            "analysis_admission": "admitted" if admitted else admission_status,
            "alone_unreachable": pi is None and admission_status is None and not bool((row.get("trend") or {}).get("unpriceable")),
            "unpriceable": bool((row.get("trend") or {}).get("unpriceable")) or admission_status in ("unobserved", "no_company_print", "base_line_unobserved"),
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


def gap(read: dict) -> dict[str, Any] | None:
    """Where the gap between the at-trend price and today's price could sit
    (register 78): each lever that closes it ALONE, with the reference it is
    measured against, in positional words. The operating line and the
    duration come from the driver solves; the discount rate and the exit
    multiple from the lever solves. Which one the market is using is not
    observable from the price, and the block says so."""
    price = read.get("price") or {}
    spot, at_trend = price.get("spot"), price.get("at_trend")
    if not spot or not at_trend:
        return None
    gap_pct = spot / at_trend - 1.0                      # today's price against the model at trend
    levers: list[dict[str, Any]] = []
    s = sentence(read)
    parts = s.get("parts") or {}
    did = parts.get("driver_id")
    if did and parts.get("bar") is not None:
        unit = parts.get("unit") or "pct"
        levers.append({"lever": "operating", "label": parts.get("label") or did, "needs": parts.get("bar"), "reference": parts.get("trend"),
                       "unit": unit, "state": _state_vs_bar(parts.get("trend"), parts.get("bar")) if parts.get("trend") is not None else "not observable",
                       "detail": f"{parts.get('label') or did} at {_pct(parts.get('bar'), unit)} next year against its trend of {_pct(parts.get('trend'), unit)}"
                                 + (f"; {len(parts.get('others_that_reach') or [])} other line{'s' if len(parts.get('others_that_reach') or []) != 1 else ''} could reach it alone" if parts.get("others_that_reach") else "")})
        dy = parts.get("duration_years")
        if dy is not None and parts.get("last_print") is not None:
            levers.append({"lever": "duration", "label": "How long the last print holds", "needs": dy, "reference": 0.0, "unit": "years",
                           "state": "above" if dy > 0 else "at",
                           "detail": (f"the last print of {_pct(parts.get('last_print'), unit)} held for {dy:.1f} years before it fades, against fading from now"
                                      if dy > 0 else f"the last print of {_pct(parts.get('last_print'), unit)} fading from now already carries the model past today's price")})
    lv = price.get("levers") or {}
    dr = lv.get("discount_rate") or {}
    if dr.get("kernel") is not None:
        w, k = dr.get("value"), float(dr["kernel"])
        comp = ", ".join(x for x in (f"risk-free {dr['risk_free']:.1%}" if dr.get("risk_free") is not None else "",
                                     f"equity premium {dr['erp']:.1%}" if dr.get("erp") is not None else "",
                                     f"beta {dr['beta']:.2f}" if dr.get("beta") is not None else "") if x)
        levers.append({"lever": "discount_rate", "label": "The discount rate", "needs": w, "reference": k, "unit": "rate",
                       "state": ("below" if w is not None and w < k else "above" if w is not None else "not observable"),
                       "detail": (f"a {w:.1%} discount rate against the model's {k:.1%}" + (f" ({comp})" if comp else "") if w is not None
                                  else f"{dr.get('basis')}; the model's rate is {k:.1%}" + (f" ({comp})" if comp else ""))})
    em = lv.get("exit_multiple") or {}
    if em.get("kernel") is not None:
        m, k = em.get("value"), float(em["kernel"])
        levers.append({"lever": "exit_multiple", "label": "The terminal multiple", "needs": m, "reference": k, "unit": "x",
                       "state": ("above" if m is not None and m > k else "below" if m is not None else "not observable"),
                       "detail": (f"a {m:.1f}x EV/EBITDA exit multiple against the model's {k:.1f}x" + (f" for {em['sector']}" if em.get("sector") else "") if m is not None
                                  else f"{em.get('basis')}; the model's multiple is {k:.1f}x" + (f" for {em['sector']}" if em.get("sector") else ""))})
    if not levers:
        return None
    side = "above" if gap_pct > 0 else "below"
    rel = price.get("relative") or {}
    context = [{"label": l.get("label"), "state": l.get("state"), "detail": l.get("detail")} for l in (rel.get("lines") or [])]
    val = (read.get("evidence") or {}).get("_valuation") or {}
    if val.get("claims"):
        f, a_, u = int(val.get("for") or 0), int(val.get("against") or 0), int(val.get("unclear") or 0)
        context.append({"label": "Claims about the price", "state": "lean higher" if f > a_ else "lean lower" if a_ > f else "at",
                        "detail": f"{f} for a higher price, {a_} for a lower one, {u} without a direction: the multiple, rates, buybacks, flows; tagged beside the read, not to a line"})
    return {"spot": spot, "at_trend": at_trend, "gap_pct": round(gap_pct, 4), "levers": levers,
            "context": context, "context_text": rel.get("text"),
            "text": (f"Today's price sits {abs(gap_pct):.0%} {side} the model at trend. Any one of these levers closes that gap alone; "
                     "which of them the market is using is not observable from the price."),
            "basis": "each lever solved alone with every other input at the model's own value; positional words, no verdict"}


def build(read: dict, ctx: dict | None = None) -> dict[str, Any]:
    """Attach-ready: {sentence, ruler, path, against, gap}. Never raises."""
    try:
        return {"sentence": sentence(read), "ruler": ruler(read), "path": path(read, ctx), "against": against(read), "gap": gap(read),
                "basis": "deterministic views of the read; nothing here is a new price or a model's words"}
    except Exception as e:
        log.warning("expectations.build failed: %s", e)
        return {"sentence": {"text": None, "parts": {}, "basis": f"unavailable: {str(e)[:80]}"}, "ruler": [], "path": None, "against": None}
