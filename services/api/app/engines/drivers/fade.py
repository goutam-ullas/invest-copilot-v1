"""The growth fade as a base rate, not a constant (2026-09-13, register 74).

How fast a company's revenue growth fades is an empirical fact the facts
table already holds: for every company-year with a starting growth rate, the
realised growth over the following years. Binned by the starting rate, the
median path per bin gives a half-life with provenance ("the median of 1,420
company-years that started between 25% and 40%"), which replaces the fixed
three-year half-life every growth driver's trend used to fade with.

PRE-REGISTERED bins on the starting rate, chosen where the kernel's own
caps sit (its growth floor and ceiling) rather than fitted to the data:
    below 0%, 0-10%, 10-25%, 25-40%, 40% and above.
The fit is one number per bin, a half-life h minimising the squared error
of 0.5^(t/h) against the normalised median path, with the panel's own
median growth as the asymptote. Deterministic; no model call; a script
refits it (`scripts/fit_growth_fade.py`), the read carries the fitted
value with its sample size in every trend basis.
"""
from __future__ import annotations

import json
import logging
import statistics as st
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

BINS: list[tuple[float, float, str]] = [(-9.0, 0.0, "below 0%"), (0.0, 0.10, "0% to 10%"), (0.10, 0.25, "10% to 25%"),
                                        (0.25, 0.40, "25% to 40%"), (0.40, 9.0, "40% and above")]
HORIZON = 5
MIN_SERIES = 6                 # fiscal years a name needs to enter the panel
MAX_ABS_GROWTH = 3.0           # a print beyond +300% or below -90% is a data error or a corporate event, not growth
MIN_ABS_GROWTH = -0.90
FALLBACK_HALF_LIFE = 3.0
CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")
_cache: dict[str, Any] = {"priors": None, "at": None}


def revenue_growth_paths(conn, *, universe: list[str] | None = None) -> list[tuple[str, str, list[float]]]:
    """[(symbol, start_period_end, [g0, g1, ..., gH])] for every company-year with a
    starting growth and at least one realised year after it."""
    sql = f"""SELECT symbol, period_end, concept, MAX(value) FROM company_facts
              WHERE fp = 'FY' AND value > 0 AND concept IN ({','.join(repr(c) for c in CONCEPTS)})"""
    params: dict[str, Any] = {}
    if universe:
        sql += " AND symbol IN :u"
        params["u"] = tuple(universe)
    sql += " GROUP BY symbol, period_end, concept"
    rows = conn.execute(text(sql), params).fetchall()
    by: dict[str, dict[str, tuple[int, float]]] = {}
    rank = {c: i for i, c in enumerate(CONCEPTS)}
    for sym, pe, concept, v in rows:
        pe = str(pe)[:10]
        cur = by.setdefault(sym, {}).get(pe)
        if cur is None or rank[concept] < cur[0]:
            by[sym][pe] = (rank[concept], float(v))
    out: list[tuple[str, str, list[float]]] = []
    for sym, series in by.items():
        pes = sorted(series)
        if len(pes) < MIN_SERIES:
            continue
        # consecutive fiscal years only (300..430 days apart)
        growth: list[tuple[str, float]] = []
        for a, b in zip(pes, pes[1:]):
            try:
                gap = (date.fromisoformat(b) - date.fromisoformat(a)).days
            except Exception:
                continue
            if not 300 <= gap <= 430:
                growth.append((b, float("nan")))
                continue
            va, vb = series[a][1], series[b][1]
            g = vb / va - 1.0
            growth.append((b, g if MIN_ABS_GROWTH <= g <= MAX_ABS_GROWTH else float("nan")))
        for i, (pe, g0) in enumerate(growth):
            if g0 != g0:
                continue
            path = [g0]
            for k in range(1, HORIZON + 1):
                if i + k < len(growth) and growth[i + k][1] == growth[i + k][1]:
                    path.append(growth[i + k][1])
                else:
                    break
            if len(path) >= 2:
                out.append((sym, pe, path))
    return out


def _fit_half_life(medians: list[float], long_run: float) -> float | None:
    """h minimising sum_t (r_t - 0.5^(t/h))^2, r_t = (m_t - L)/(m_0 - L), on a grid."""
    m0 = medians[0]
    if abs(m0 - long_run) < 0.01 or len(medians) < 3:
        return None
    r = [(m - long_run) / (m0 - long_run) for m in medians]
    best, best_err = None, None
    h = 0.5
    while h <= 15.0:
        err = sum((r[t] - 0.5 ** (t / h)) ** 2 for t in range(1, len(r)))
        if best_err is None or err < best_err:
            best, best_err = h, err
        h += 0.1
    return round(best, 1) if best is not None else None


def fit_priors(conn, *, universe: list[str] | None = None) -> dict[str, Any]:
    paths = revenue_growth_paths(conn, universe=universe)
    all_g = [g for _, _, p in paths for g in p]
    long_run = st.median(all_g) if all_g else 0.05
    rows = []
    for lo, hi, name in BINS:
        inb = [p for _, _, p in paths if lo <= p[0] < hi]
        if len(inb) < 30:
            rows.append({"bin_lo": lo, "bin_hi": hi, "name": name, "n": len(inb), "half_life": None, "medians": [], "note": "fewer than 30 company-years"})
            continue
        medians = []
        for t in range(HORIZON + 1):
            vals = [p[t] for p in inb if len(p) > t]
            if len(vals) < 30:
                break
            medians.append(st.median(vals))
        h = _fit_half_life(medians, long_run)
        rows.append({"bin_lo": lo, "bin_hi": hi, "name": name, "n": len(inb), "half_life": h, "medians": [round(m, 4) for m in medians],
                     "n_by_year": [len([p for p in inb if len(p) > t]) for t in range(len(medians))]})
    return {"fitted_at": datetime.now(timezone.utc).isoformat(), "long_run": round(long_run, 4), "company_years": len(paths),
            "names": len({s for s, _, _ in paths}), "universe": "all names with six or more fiscal years of revenue on file" if not universe else f"{len(universe)} names",
            "bins": rows}


def persist_priors(conn, fit: dict) -> int:
    n = 0
    try:
        with conn.begin_nested():
            conn.execute(text("DELETE FROM driver_fade_priors"))
            for b in fit["bins"]:
                conn.execute(text("""INSERT INTO driver_fade_priors (bin_lo, bin_hi, bin_name, n, half_life, medians_json, long_run, company_years, names, universe, fitted_at)
                                     VALUES (:lo, :hi, :name, :n, :h, :m, :lr, :cy, :nm, :u, :at)"""),
                             {"lo": b["bin_lo"], "hi": b["bin_hi"], "name": b["name"], "n": b["n"], "h": b.get("half_life"), "m": json.dumps(b.get("medians") or []),
                              "lr": fit["long_run"], "cy": fit["company_years"], "nm": fit["names"], "u": fit["universe"], "at": fit["fitted_at"]})
                n += 1
        conn.commit()
        _cache["priors"] = None
    except Exception as e:
        conn.rollback()
        log.warning("fade priors persist: %s", e)
    return n


def load_priors(conn) -> list[dict]:
    """The fitted bins, cached in-process for an hour; [] when none are stored."""
    now = datetime.now(timezone.utc)
    if _cache["priors"] is not None and _cache["at"] and (now - _cache["at"]).total_seconds() < 3600:
        return _cache["priors"]
    try:
        rows = conn.execute(text("SELECT bin_lo, bin_hi, bin_name, n, half_life, medians_json, long_run, fitted_at FROM driver_fade_priors ORDER BY bin_lo")).fetchall()
        priors = [{"bin_lo": float(r[0]), "bin_hi": float(r[1]), "name": r[2], "n": int(r[3] or 0), "half_life": (float(r[4]) if r[4] is not None else None),
                   "medians": (json.loads(r[5]) if isinstance(r[5], str) else (r[5] or [])), "long_run": r[6], "fitted_at": str(r[7])[:10] if r[7] else None} for r in rows]
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.debug("fade priors load: %s", e)
        priors = []
    _cache["priors"], _cache["at"] = priors, now
    return priors


def half_life_for(start: float | None, priors: list[dict] | None) -> tuple[float, str]:
    """The half-life for a path starting at `start`, and where it came from."""
    if start is None or not priors:
        return FALLBACK_HALF_LIFE, f"the model's default {FALLBACK_HALF_LIFE:.0f}-year half-life (no fitted base rate)"
    for b in priors:
        if b["bin_lo"] <= float(start) < b["bin_hi"] and b.get("half_life"):
            return float(b["half_life"]), f"a {b['half_life']:.1f}-year half-life, the base rate for lines starting {b['name']} ({b['n']:,} company-years)"
    return FALLBACK_HALF_LIFE, f"the model's default {FALLBACK_HALF_LIFE:.0f}-year half-life (no fitted bin for a {start:+.0%} start)"
