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
        row = tornado.get(maps_to) if maps_to in _VALID_INPUTS else None
        entry: dict[str, Any] = {
            "name": d.get("name"),
            "mechanism": d.get("mechanism"),
            "maps_to": maps_to or None,
            "direction": d.get("direction"),
            "evidence": d.get("evidence"),
        }
        if row:
            span = row.get("span_pct")
            up, down = row.get("delta_up_pct"), row.get("delta_down_pct")
            # The signed move in the driver's OWN direction, so "capacity
            # constraints (down)" reports the downside leg rather than the span.
            signed = down if str(d.get("direction")).lower() == "down" else up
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
            if spot and isinstance(row.get("price_up"), (int, float)):
                entry["impact"]["dollar_span"] = round(
                    abs(float(row.get("price_up") or 0) - float(row.get("price_down") or 0)), 2)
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
    return out or None


def rank_by_measured_impact(entries: list[dict] | None) -> list[dict] | None:
    """Order by what the model says matters, not by the order they were written."""
    if not entries:
        return None
    def key(e):
        imp = e.get("impact") or {}
        v = imp.get("span_pct")
        return abs(float(v)) if isinstance(v, (int, float)) else -1.0
    return sorted(entries, key=key, reverse=True)
