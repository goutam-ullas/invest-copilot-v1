"""Named business drivers, priced by the model rather than by the model's author.

The tornado measures how much each input moves the valuation and cannot say what
that input IS for a given company. The agent can name the business meaning and
cannot measure the impact. Previously we asked it to do both, and it did the
second by formula: five of eight drivers on the audited MSFT runs carried the
identical magnitude because all came from one LARGE x HIGH bucket —
price x 0.10 x 0.7, giving $34.75 at a price of 496.37 and $34.42 at 491.71. The
dollar figures tracked the share price, not the business.

So each side now does the half it can do. The agent supplies `name`,
`mechanism`, `maps_to` and `direction`; this module attaches the tornado's
MEASURED span for that input. A driver whose input the tornado never scored gets
no number at all rather than an invented one.

This is Tier 1 — drivers that act through a model parameter. Drivers that do not
(a regulatory outcome, a launch, litigation) need an explicit assumption mapping
and a reprice, which `whatif_valuation` -> `compute_blend` already does; that is
the on-demand second pass.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

_VALID_INPUTS = ("base_growth", "margin_y5", "terminal_growth", "exit_multiple", "wacc")


# Keyword -> model input. Used only when a driver arrives with no `maps_to`.
#
# On every audited MSFT run the agent submitted no valid driver list at all and
# the engine substituted filing seed candidates (`authorship.narrative_drivers`
# reads "machine:filing_seed"), which is why the same four names recur verbatim
# across runs. Those names ARE real business drivers — they come from the
# filing's own risk factors and opportunities — they simply carry no model
# mapping, so nothing could price them.
#
# Inferring the mapping keeps them priceable. It is a heuristic, so it is
# labelled: `maps_to_source` says "agent" when the analyst declared it and
# "inferred" when this table did, and a reader can tell the difference.
_MAPPING_HINTS: dict[str, tuple[str, ...]] = {
    "base_growth": (
        "growth", "demand", "adoption", "revenue", "volume", "share gain",
        "penetration", "expansion", "capacity", "backlog", "bookings",
        "competitive intensity", "competition", "displacement", "churn",
        "monetiz", "monetis", "cross-sell", "upsell", "funnel", "engagement",
        "attach", "arpu", "seats", "usage", "workload",
    ),
    "margin_y5": (
        # "discount" alone collided with "discount rate", a WACC concept —
        # the two tied and every rate driver abstained.
        "margin", "pricing", "price cut", "discounting", "price discount",
        "cost structure",
        "opex", "efficiency", "mix shift", "operating leverage",
        "gross profit", "unit economics", "cogs",
    ),
    "exit_multiple": (
        "multiple", "re-rating", "rerating", "valuation", "sentiment",
        "peer", "comparable", "moat", "premium",
    ),
    "wacc": (
        "interest rate", "discount rate", "cost of capital", "risk premium",
        "leverage", "credit", "regulat", "litigation", "antitrust",
    ),
    "terminal_growth": (
        "terminal", "long-run", "long run", "steady state", "perpetu",
        "maturity", "long-term",
    ),
}

# The name identifies the driver; the mechanism is filing prose that mentions
# many things in passing. Weighting them equally let one incidental word decide.
_NAME_WEIGHT = 3
_MECH_WEIGHT = 1
# How far ahead the winner must be before we trust it. Below this the driver
# stays unmapped and shows as unmeasured, which is the honest outcome — better
# than pricing it against an input it does not actually move.
_MIN_MARGIN = 2


def infer_maps_to(name: str | None, mechanism: str | None) -> str | None:
    """Best-effort model input for a driver that did not declare one.

    Scores every candidate input by keyword hits, weighting the driver's name
    above its mechanism, and returns a winner only when it leads the runner-up
    by `_MIN_MARGIN`. First-match-wins over an ordered list was tried first and
    collapsed 5 of 6 real MSFT drivers onto `margin_y5`, because these
    mechanisms are long filing extracts where words like "costs" and
    "productivity" appear incidentally.
    """
    nm = (name or "").lower()
    mech = (mechanism or "").lower()
    if not nm.strip() and not mech.strip():
        return None

    scores: dict[str, int] = {}
    for target, keys in _MAPPING_HINTS.items():
        score = 0
        for k in keys:
            if k in nm:
                score += _NAME_WEIGHT
            if k in mech:
                score += _MECH_WEIGHT
        if score:
            scores[target] = score
    if not scores:
        return None

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(ranked) == 1:
        return ranked[0][0]
    return ranked[0][0] if ranked[0][1] - ranked[1][1] >= _MIN_MARGIN else None


def _f(v: Any) -> float | None:
    try:
        f = float(v)
        return f if f == f else None       # reject NaN
    except (TypeError, ValueError):
        return None


def _baseline_price(checklist: dict | None) -> float | None:
    """The valuation the tornado shocked around — not spot.

    The measured move is a percentage OF that baseline, so applying it to
    spot would misstate the dollar magnitude whenever the model's value and
    the market price differ, which is exactly the interesting case.
    """
    sa = (checklist or {}).get("sensitivity_analysis")
    if isinstance(sa, dict):
        return _f(sa.get("baseline_price"))
    return None


def _tornado_rows(checklist: dict | None) -> dict[str, dict]:
    """Measured per-input sensitivity, keyed by assumption name."""
    sa = (checklist or {}).get("sensitivity_analysis")
    rows = []
    if isinstance(sa, dict):
        rows = sa.get("ranked") or sa.get("rows") or []
    elif isinstance(sa, list):
        rows = sa
    out = {}
    for r in rows:
        if isinstance(r, dict) and r.get("assumption"):
            out[str(r["assumption"])] = r
    return out


def attach_measured_impact(checklist: dict | None, drivers: list | None,
                           spot: float | None = None) -> list[dict] | None:
    """Pair each named driver with the tornado's measured impact for its input.

    Returns None when there is nothing to attach, so the caller can leave the
    field absent rather than publishing an empty chart.
    """
    if not drivers or not isinstance(drivers, list):
        return None
    tornado = _tornado_rows(checklist)
    if not tornado:
        # No measured sensitivity means no honest magnitude. Names alone are
        # still worth keeping; they just carry no number.
        log.debug("narrative_sensitivity: no tornado rows; drivers stay unpriced")

    out: list[dict] = []
    for d in drivers:
        if not isinstance(d, dict) or not d.get("name"):
            continue
        maps_to = str(d.get("maps_to") or "").strip()
        maps_to_source = "agent" if maps_to in _VALID_INPUTS else None
        if maps_to_source is None:
            maps_to = infer_maps_to(d.get("name"), d.get("mechanism")) or ""
            maps_to_source = "inferred" if maps_to else None
        row = tornado.get(maps_to) if maps_to in _VALID_INPUTS else None
        entry: dict[str, Any] = {
            "name": d.get("name"),
            "mechanism": d.get("mechanism"),
            "maps_to": maps_to or None,
            "maps_to_source": maps_to_source,
            "direction": d.get("direction"),
            "evidence": d.get("evidence"),
        }
        if row:
            span = row.get("span_pct")
            up, down = _f(row.get("delta_up_pct")), _f(row.get("delta_down_pct"))
            # A driver's `direction` means favourable or adverse TO VALUE, not
            # which way the input was shocked. Those are opposite for WACC:
            # shocking it up takes the price down. Reading the leg that matches
            # the shock would report a rate rise as upside.
            legs = [v for v in (up, down) if v is not None]
            signed = None
            if legs:
                signed = (min(legs) if str(d.get("direction")).lower() == "down"
                          else max(legs))
            entry["impact"] = {
                "span_pct": span,
                "move_pct": signed,
                "price_up": row.get("price_up"),
                "price_down": row.get("price_down"),
                "shock_pct": row.get("shock_pct"),
                "source": "tornado_measured",
                "basis": (
                    f"a {row.get('shock_pct')} shock to {maps_to}, repriced "
                    "through the DCF"
                ),
            }
            if isinstance(row.get("price_up"), (int, float)):
                entry["impact"]["dollar_span"] = round(
                    abs(float(row.get("price_up") or 0) - float(row.get("price_down") or 0)), 2)

            # The per-share figure the chart renders. It used to be whatever
            # the agent typed — usually price x a categorical band, which is
            # why distinct drivers kept arriving with identical magnitudes.
            # Now it is the measured move in the driver's own direction,
            # against the valuation the tornado was run from.
            base_price = _baseline_price(checklist) or _f(spot)
            if signed is not None and base_price:
                entry["magnitude_dollar"] = round(base_price * signed / 100.0, 2)
                entry["magnitude_source"] = "tornado_measured"
            asserted = d.get("magnitude_dollar_asserted")
            if asserted is not None:
                entry["magnitude_dollar_asserted"] = asserted
        else:
            # Named but unmeasured. Said out loud: the alternative is a number
            # nobody computed, which is what this replaces.
            entry["impact"] = {
                "source": "unmeasured",
                "why": (
                    f"no tornado row for {maps_to!r}" if maps_to
                    else "driver declared no model input"
                ),
                "note": "needs the on-demand business-sensitivity pass to be priced",
            }
        out.append(entry)

    _mark_shared_inputs(out)
    return out or None


def _mark_shared_inputs(entries: list[dict]) -> None:
    """Flag drivers that resolve to the same model input.

    A tornado span belongs to an INPUT, not to a driver. When several drivers
    map to one input they all inherit the identical span, and a list of eight
    distinct-sounding names carrying one repeated number reads as eight
    independent findings when it is one. That exact pattern was called out
    before: five of eight drivers shared a magnitude across two runs.

    It happens for real. All eight MSFT filing seeds are restatements of one
    AI-demand driver and every one resolves to `base_growth`. So say it in the
    data: `shared_input_with` names the others and `independent` is False, and
    a consumer can group them instead of double-counting.
    """
    by_input: dict[str, list[dict]] = {}
    for e in entries:
        mt = e.get("maps_to")
        if mt and (e.get("impact") or {}).get("source") == "tornado_measured":
            by_input.setdefault(mt, []).append(e)
    for mt, group in by_input.items():
        if len(group) < 2:
            continue
        names = [g.get("name") for g in group]
        for e in group:
            others = [n for n in names if n != e.get("name")]
            e["independent"] = False
            e["shared_input_with"] = others
            e["impact"]["note"] = (
                f"span is the measured sensitivity of {mt}, shared with "
                f"{len(others)} other driver(s) mapped to the same input — "
                "these are not additive"
            )


def rank_by_measured_impact(entries: list[dict] | None) -> list[dict] | None:
    """Order by what the model says matters, not by the order they were written."""
    if not entries:
        return None
    def key(e):
        imp = e.get("impact") or {}
        v = imp.get("span_pct")
        return abs(float(v)) if isinstance(v, (int, float)) else -1.0
    return sorted(entries, key=key, reverse=True)
