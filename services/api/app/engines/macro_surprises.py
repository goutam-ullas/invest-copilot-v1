# app/engines/macro_surprises.py
"""Dalio-engine Phase 5.2: the surprise objects (realized vs discounted).

Returns price surprises relative to what was discounted — the principle both
Bridgewater states and our own country_cycle:v1 reject demonstrated (published
LEVELS carry no relative-return information; the engine needed the missing
half). This module computes the three observable objects on top of the
vintage-PIT `macro_expectations` panel (WEO editions are dated documents —
genuinely point-in-time for every country):

  1. expectation_revision — how the discounted path MOVED between vintages
     (an observable event; reacting to it is timing-free)
  2. state_surprise — realized outcome minus what was discounted before the
     year began (the historical surprise panel, 2009+, 22 regions)
  3. engine_vs_consensus — our current spine read minus the discounted
     current-year value (the quantified variant-perception object)

Plus `calibrated_band`: empirical surprise quantiles per subject — the honest
forecast ranges (Dalio's published ranges hit 0/20; bands derived from the
realized surprise distribution are what WOULD have covered).

Epistemic status: revision/surprise series are backtest-legitimate (vintage
PIT). `engine_vs_consensus` uses current-vintage realized data and inherits the
cycle-state governance (current-anchor use only). Realized-outcome caveat:
realized values come from the spine's current-vintage series — surprises for
completed years are stable but not immune to later data revisions (documented).
"""
from __future__ import annotations

import logging
from datetime import date as date_cls

import numpy as np
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

SUBJECTS = ("gdp_growth", "cpi_inflation")


# --------------------------------------------------------------------------- #
# Realized annual outcomes from the spine                                     #
# --------------------------------------------------------------------------- #
def realized_annual(conn, region: str, subject: str, year: int) -> float | None:
    """Realized calendar-year value comparable to the WEO subject definitions.

    gdp_growth: yoy % change of annual real GDP (mean of the year's quarterly
    gdp_real levels vs prior year). cpi_inflation: mean of the year's monthly
    cpi_yoy prints (period-average inflation, the PCPIPCH definition).
    """
    try:
        if subject == "gdp_growth":
            rows = conn.execute(
                text(
                    "SELECT date, value FROM macro_country_series "
                    "WHERE region=:r AND source='fred' AND series_id='gdp_real' AND value IS NOT NULL "
                    "AND date >= :lo AND date <= :hi ORDER BY date"
                ),
                {"r": region, "lo": f"{year - 1}-01-01", "hi": f"{year}-12-31"},
            ).fetchall()
            cur = [float(v) for d, v in rows if str(d)[:4] == str(year)]
            prev = [float(v) for d, v in rows if str(d)[:4] == str(year - 1)]
            if len(cur) < 3 or len(prev) < 3:
                return None
            return round((float(np.mean(cur)) / float(np.mean(prev)) - 1.0) * 100.0, 3)
        if subject == "cpi_inflation":
            rows = conn.execute(
                text(
                    "SELECT value FROM macro_country_series "
                    "WHERE region=:r AND source='bis' AND series_id='cpi_yoy' AND value IS NOT NULL "
                    "AND date >= :lo AND date <= :hi"
                ),
                {"r": region, "lo": f"{year}-01-01", "hi": f"{year}-12-31"},
            ).fetchall()
            if len(rows) < 9:
                return None
            return round(float(np.mean([float(v) for (v,) in rows])), 3)
    except Exception as e:
        log.warning("macro_surprises: realized_annual(%s,%s,%s) failed: %s", region, subject, year, e)
    return None


# --------------------------------------------------------------------------- #
# 1. Expectation revisions                                                    #
# --------------------------------------------------------------------------- #
def _vintages(conn, region: str, subject: str, as_of: str) -> list[str]:
    rows = conn.execute(
        text(
            "SELECT DISTINCT vintage_date FROM macro_expectations "
            "WHERE region=:r AND source='imf_weo' AND subject=:s AND vintage_date<=:asof "
            "ORDER BY vintage_date"
        ),
        {"r": region, "s": subject, "asof": as_of},
    ).fetchall()
    return [str(r[0])[:10] for r in rows]


def _path_at_vintage(conn, region: str, subject: str, vintage: str) -> dict[int, float]:
    rows = conn.execute(
        text(
            "SELECT target_period, value FROM macro_expectations "
            "WHERE region=:r AND source='imf_weo' AND subject=:s AND vintage_date=:v"
        ),
        {"r": region, "s": subject, "v": vintage},
    ).fetchall()
    return {int(str(tp)[:4]): float(v) for tp, v in rows if v is not None}


def expectation_revision(conn, region: str, subject: str, as_of: str) -> dict | None:
    """Latest-vs-previous vintage move of the discounted path at as_of. Never raises."""
    try:
        vs = _vintages(conn, region, subject, as_of)
        if len(vs) < 2:
            return None
        cur_v, prev_v = vs[-1], vs[-2]
        cur = _path_at_vintage(conn, region, subject, cur_v)
        prev = _path_at_vintage(conn, region, subject, prev_v)
        year_now = int(as_of[:4])
        out = {
            "vintage": cur_v,
            "prev_vintage": prev_v,
            "revisions_pp": {
                y: round(cur[y] - prev[y], 3) for y in sorted(set(cur) & set(prev)) if y >= year_now
            },
        }
        nxt = year_now + 1
        out["next_year_revision_pp"] = out["revisions_pp"].get(nxt)
        return out
    except Exception as e:
        log.warning("macro_surprises: expectation_revision(%s,%s) failed: %s", region, subject, e)
        return None


# --------------------------------------------------------------------------- #
# 2. The historical surprise panel                                            #
# --------------------------------------------------------------------------- #
def state_surprise(conn, region: str, subject: str, year: int) -> dict | None:
    """realized(year) − discounted(year, last vintage BEFORE the year began)."""
    try:
        vs = _vintages(conn, region, subject, f"{year}-01-01")
        if not vs:
            return None
        vintage = vs[-1]
        path = _path_at_vintage(conn, region, subject, vintage)
        discounted = path.get(year)
        realized = realized_annual(conn, region, subject, year)
        if discounted is None or realized is None:
            return None
        return {
            "year": year,
            "vintage": vintage,
            "discounted": discounted,
            "realized": realized,
            "surprise_pp": round(realized - discounted, 3),
        }
    except Exception as e:
        log.warning("macro_surprises: state_surprise(%s,%s,%s) failed: %s", region, subject, year, e)
        return None


def surprise_panel(conn, regions: list[str], subject: str, year_lo: int, year_hi: int) -> list[dict]:
    out = []
    for region in regions:
        for year in range(year_lo, year_hi + 1):
            s = state_surprise(conn, region, subject, year)
            if s:
                out.append({"region": region, **s})
    return out


def calibrated_band(panel: list[dict], coverage: float = 0.8) -> dict | None:
    """Empirical surprise quantiles -> the ± band that WOULD have covered.

    The direct answer to published-range overconfidence: a forecast stated as
    consensus ± this band would have contained `coverage` of realized outcomes.
    """
    if len(panel) < 30:
        return None
    s = np.asarray([p["surprise_pp"] for p in panel])
    lo_q, hi_q = (1 - coverage) / 2, 1 - (1 - coverage) / 2
    return {
        "n": len(s),
        "coverage": coverage,
        "band_lo_pp": round(float(np.quantile(s, lo_q)), 2),
        "band_hi_pp": round(float(np.quantile(s, hi_q)), 2),
        "surprise_sd_pp": round(float(s.std()), 2),
        "surprise_mean_pp": round(float(s.mean()), 2),
    }


# --------------------------------------------------------------------------- #
# 3. Engine vs consensus (the variant object; current-anchor use)             #
# --------------------------------------------------------------------------- #
def engine_vs_consensus(conn, region: str, as_of: str) -> dict:
    """Our spine's latest read minus the discounted current-year value. Never raises."""
    out: dict = {"as_of": as_of, "region": region}
    year = int(as_of[:4])
    try:
        for subject, spine_sql, params in (
            (
                "cpi_inflation",
                "SELECT value FROM macro_country_series WHERE region=:r AND source='bis' "
                "AND series_id='cpi_yoy' AND published_at<=:asof ORDER BY date DESC LIMIT 1",
                {"r": region, "asof": as_of},
            ),
        ):
            vs = _vintages(conn, region, subject, as_of)
            if not vs:
                continue
            discounted = _path_at_vintage(conn, region, subject, vs[-1]).get(year)
            row = conn.execute(text(spine_sql), params).fetchone()
            ours = float(row[0]) if row else None
            if discounted is not None and ours is not None:
                out[subject] = {
                    "engine_read": ours,
                    "consensus_current_year": discounted,
                    "variant_pp": round(ours - discounted, 3),
                    "vintage": vs[-1],
                }
    except Exception as e:
        log.warning("macro_surprises: engine_vs_consensus(%s) failed: %s", region, e)
    return out
