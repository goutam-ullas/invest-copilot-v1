# app/evals/demand_signals.py
"""L1 add-on — a point-in-time DEMAND-SURPRISE signal (zero LLM).

The one real-economy/forward-demand proxy that is honestly PIT-backtestable from
prod data. `consensus_estimates` is NOT vintaged (every snapshot is fetched from
2026-03 onward), so estimate-*revision* momentum would leak the future for any
2024/2025 anchor and is deliberately excluded. `earnings_actuals`, by contrast,
carries a true `reported_at` date, so at any anchor we can read the company's most
recent earnings report that was already public and measure how actual demand and
earnings landed versus what the Street modeled:

  * eps_surprise  — most recent reported surprise_pct (actual vs estimated EPS)
  * rev_surprise  — (revenue_actual - revenue_estimated) / |revenue_estimated|,
                    the direct DEMAND surprise (real end-demand vs the Street model)
  * surprise_mom  — mean surprise_pct over the last <=4 reports before the anchor
                    (a persistent beat/miss trend; the PEAD-drift proxy)

Strictly as-of: only rows with reported_at < anchor are ever read, so the feature
changes as the anchor moves and never sees a report the market hadn't. Higher raw
is always more bullish. Cross-sectionally z-scored WITHIN the anchor (and, as a
variant, within (anchor, sector)) — same convention as `quant_signals`. No fitting,
no LLM.
"""
from __future__ import annotations

import logging
import math
from typing import Any

from sqlalchemy import text

from ..engines.expectations import common

log = logging.getLogger(__name__)

DEMAND_FEATURES = ("eps_surprise", "rev_surprise", "surprise_mom")
FEATURE_SIGN: dict[str, int] = {  # +1 => higher raw already more bullish
    "eps_surprise": +1,
    "rev_surprise": +1,
    "surprise_mom": +1,
}
_MOM_WINDOW = 4  # trailing reports for the surprise-trend feature


def load_earnings(conn, symbol: str) -> list[dict[str, Any]]:
    """Full earnings-report history ascending by report date. One query/symbol.

    Returns [{date, eps_surprise_pct, rev_actual, rev_est}, ...] with `date` the
    PIT `reported_at` (when the report became public).
    """
    rows = conn.execute(text(
        "SELECT reported_at, surprise_pct, revenue_actual, revenue_estimated "
        "FROM earnings_actuals WHERE symbol=:s AND reported_at IS NOT NULL "
        "ORDER BY reported_at"
    ), {"s": symbol.upper()}).fetchall()
    out: list[dict[str, Any]] = []
    for reported_at, sp, ra, re_ in rows:
        d = common._to_dt(str(reported_at)[:10])
        if d is None:
            continue
        out.append({
            "date": d,
            "eps_surprise_pct": (float(sp) if sp is not None else None),
            "rev_actual": (float(ra) if ra is not None else None),
            "rev_est": (float(re_) if re_ is not None else None),
        })
    return out


def _rev_surprise(rep: dict[str, Any]) -> float | None:
    ra, re_ = rep.get("rev_actual"), rep.get("rev_est")
    if ra is None or re_ is None or re_ == 0:
        return None
    return (ra - re_) / abs(re_)


def demand_features_asof(earnings: list[dict[str, Any]], anchor: str
                         ) -> dict[str, float | None]:
    """PIT demand-surprise features for one (symbol, anchor). Pure over `earnings`.

    Only reports with reported_at STRICTLY before the anchor are considered.
    """
    a = common._to_dt(anchor)
    if a is None or not earnings:
        return {k: None for k in DEMAND_FEATURES}
    past = [r for r in earnings if r["date"] < a]           # strict PIT cutoff
    if not past:
        return {k: None for k in DEMAND_FEATURES}
    latest = past[-1]
    window = past[-_MOM_WINDOW:]
    sp_hist = [r["eps_surprise_pct"] for r in window if r["eps_surprise_pct"] is not None]
    return {
        "eps_surprise": latest.get("eps_surprise_pct"),
        "rev_surprise": _rev_surprise(latest),
        "surprise_mom": (sum(sp_hist) / len(sp_hist)) if sp_hist else None,
    }


# --------------------------------------------------------------------------- #
# Cross-sectional z-scoring (mirrors quant_signals convention)                #
# --------------------------------------------------------------------------- #
def _zscore(cells: list[dict[str, Any]], feat: str, out_key: str,
            group_keys: tuple[str, ...]) -> None:
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for c in cells:
        groups.setdefault(tuple(c[k] for k in group_keys), []).append(c)
    sign = FEATURE_SIGN.get(feat, 1)
    for grp in groups.values():
        present = [c["raw"].get(feat) for c in grp
                   if c["raw"].get(feat) is not None and math.isfinite(c["raw"].get(feat))]
        if len(present) < 3:
            for c in grp:
                c.setdefault("z", {})[out_key] = None
            continue
        m = sum(present) / len(present)
        sd = math.sqrt(sum((v - m) ** 2 for v in present) / len(present)) or 1.0
        for c in grp:
            v = c["raw"].get(feat)
            c.setdefault("z", {})[out_key] = (sign * (v - m) / sd) if (
                v is not None and math.isfinite(v)) else None


def build_cells(conn, *, symbols: list[str], anchors: list[str],
                context: dict[tuple[str, str], dict[str, Any]]
                ) -> list[dict[str, Any]]:
    """Raw demand-feature cells for every (symbol, anchor) present in context."""
    cells: list[dict[str, Any]] = []
    for sym in symbols:
        earnings = load_earnings(conn, sym)
        for anc in anchors:
            meta = context.get((sym.upper(), str(anc)[:10]))
            if not meta:
                continue
            cells.append({
                "symbol": sym.upper(), "anchor": str(anc)[:10],
                "sector": meta.get("sector") or "UNKNOWN",
                "raw": demand_features_asof(earnings, str(anc)[:10]), "meta": meta,
            })
    return cells


def feature_matrix(conn, *, symbols: list[str], anchors: list[str],
                   context: dict[tuple[str, str], dict[str, Any]],
                   sector_neutral: bool = False
                   ) -> dict[tuple[str, str], dict[str, float]]:
    """{(symbol, anchor): {feature: z}} demand substrate."""
    cells = build_cells(conn, symbols=symbols, anchors=anchors, context=context)
    for feat in DEMAND_FEATURES:
        _zscore(cells, feat, feat, group_keys=("anchor",))
        _zscore(cells, feat, feat + "__sn", group_keys=("anchor", "sector"))
    suffix = "__sn" if sector_neutral else ""
    out: dict[tuple[str, str], dict[str, float]] = {}
    for c in cells:
        row: dict[str, float] = {}
        for feat in DEMAND_FEATURES:
            z = c["z"].get(feat + suffix)
            if z is not None and math.isfinite(z):
                row[feat] = float(z)
        out[(c["symbol"], c["anchor"])] = row
    return out


def leak_audit(conn, *, symbols: list[str], anchors: list[str],
               context: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    """Does every demand feature MOVE as the anchor moves? (PIT sanity probe.)

    A strictly-PIT feature must change across anchors for the same symbol. A
    feature that is constant across all anchors for many symbols is suspect
    (would mean it is not reading an as-of cutoff). Returns per-feature the
    fraction of multi-anchor symbols whose value changed at least once.
    """
    by_sym: dict[str, dict[str, dict[str, float | None]]] = {}
    for sym in symbols:
        earnings = load_earnings(conn, sym)
        for anc in anchors:
            if (sym.upper(), str(anc)[:10]) not in context:
                continue
            by_sym.setdefault(sym.upper(), {})[str(anc)[:10]] = \
                demand_features_asof(earnings, str(anc)[:10])
    moved: dict[str, list[bool]] = {f: [] for f in DEMAND_FEATURES}
    for sym, per in by_sym.items():
        if len(per) < 2:
            continue
        for f in DEMAND_FEATURES:
            vals = [v.get(f) for v in per.values() if v.get(f) is not None]
            if len(vals) >= 2:
                moved[f].append(len(set(round(x, 8) for x in vals)) > 1)
    frac = {f: (sum(b) / len(b) if b else None) for f, b in moved.items()}
    return {"pit_moves_frac": frac,
            "pit_clean": all((v is None or v >= 0.5) for v in frac.values())}
