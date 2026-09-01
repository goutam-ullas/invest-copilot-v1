# app/engines/expectations/base_rate_engine.py
"""Base-rate library — the outside-view prior that regularizes the
expectations inversion and shrinks every forward driver toward what
companies in the same reference class have *actually* done.

Two responsibilities:

  RECOMPUTE (heavy; script / nightly job, flag XE_BASE_RATES_ENABLED):
    Own-universe recompute from the deep, clean company_facts (+ market_price_
    daily). For each cohort (sector × sales-size-decile × trailing-3y growth-
    quintile, plus margin-tercile / ROIC-quintile secondary segments) and each
    horizon, the empirical forward-outcome distribution:
      rev_cagr       — forward h-yr revenue CAGR
      margin_delta   — forward h-yr change in EBITDA margin
      roic_fade      — forward h-yr change in ROIC (the CFROI fade)
      multiple_fade  — forward h-yr change in trailing EV/Sales
      fwd_rel_return — forward h-yr sector-relative price return
    Coarser fallback levels (sector×size, sector, global) are stored as their
    own rows so a sparse full cohort falls back to a populated parent with a
    widened SD.

    WHAT THESE RATES ARE CONDITIONAL ON (measured 2026-09-01; an earlier
    version of this note got the mechanism wrong, twice).

    `_harvest_observations` pairs year y with year y+h and does
    `if not fut: continue`, so any company-year without a forward observation
    is dropped. Measured on the live table, for company-years with trailing
    growth >= 60%:

        67 of 107   y+h HAS NOT HAPPENED YET (right-censored by the calendar)
        23 of 107   a gap in our own filings
        17 of 107   have a forward observation

    The dominant exclusion is the calendar, not company death. AHR 2021-2023,
    AEVA 2025 and ALNY 2022 are all alive; their fifth years are in the future.

    The consequence is an ERA BIAS: a 5-year forward rate can only be built
    from company-years old enough to have one, so the distribution describes an
    earlier period and excludes every recent high-growth episode by
    construction.

    The classic survivorship concern is real but sits in the UNIVERSE, not the
    pairing, and it is worse than a filter. company_facts holds 2,172 symbols
    and ZERO stopped filing before FY2023; across the 10,132-symbol price
    universe only 2 series ended more than two years ago, neither of them in
    company_facts. Ingestion is seeded from currently-listed names, so
    historical failures were never collected. They cannot be dropped because
    they were never here, and no change to this file can recover them.

    Two consequences. Treating delisting as an outcome is NOT implementable on
    this data — there are no delistings in it. And every rate is conditional on
    the company still existing today, which flatters all of them by an unknown
    amount.

    Use as a reference class, not as an expected value for a specific company,
    and treat the high-growth cells (n=17 at the 5-year horizon) as indicative
    at best.

  READ API (light; used by expectations_inversion + shrinkage):
    get_prior(cohort, metric, horizon)      -> dict | None
    score_driver(value, cohort, metric, h)  -> {percentile, mean, sd, r_direct}
    shrink(claim, cohort, metric, horizon)  -> Mauboussin posterior

THE THREE ENCODED RULES (asserted in tests — they ARE the fix):
  1. DIRECT multi-horizon r. `r_direct` at horizon h is the cross-sectional
     correlation of the metric level at t vs t+h, computed DIRECTLY from
     (t, t+h) pairs — never a compounded 1-yr fade (r_4y != r_1y**4). A 4-yr
     fade uses r_4y.
  2. ASYMMETRIC persistence. Margins / ROIC are level-persistent (r high);
     growth is not (r ~ 0), so growth priors regress hard to the cohort mean.
  3. COHORT CONDITIONING on trailing growth. A hypergrower is scored against
     the fat-right-tailed forward distribution of *past hypergrowers* (its
     trailing-growth quintile), not the pooled mega-cap median.

Mauboussin's Base Rate Book is loaded as a SEED (cold-start fallback) + a
guardrail (in-house cells whose r_direct / mean diverge wildly from their
Mauboussin analog are flagged low_confidence). The in-house recompute is the
load-bearing path.

Engine contract: entry points return {"ok": bool, ...} / dict | None, never
raise. Reads are cheap and safe-on; the recompute is flag-gated off.
"""
from __future__ import annotations

import json
import logging
import math
import os
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ...db import get_engine  # noqa: F401 — re-exported for test monkeypatching

log = logging.getLogger(__name__)

# --- tunables (env, safe defaults) -----------------------------------------
MIN_COHORT_N = int(os.getenv("XE_BASE_RATE_MIN_N", "30"))
# Winsorization — base-rate persistence + moment estimates are destroyed by
# data-error outliers (tiny-base 1y CAGRs, corrupt future-dated period_ends,
# margins > 100%, absurd EV/Sales). Clip observations to economically-plausible
# ranges before aggregation so mean/sd/r_direct reflect the real distribution,
# not a handful of garbage rows. (Quantiles are already robust; these guards
# fix the moments the inversion's driver priors actually consume.)
_MIN_REV_BASE = float(os.getenv("XE_BASE_RATE_MIN_REV", "1e7"))  # $10M sales floor
_FY_YEAR_MIN = int(os.getenv("XE_BASE_RATE_FY_MIN", "1985"))
_CAGR_BOUNDS = (-0.95, 3.0)      # -95%..+300% 1y-equiv; beyond = M&A/data error
_MARGIN_BOUNDS = (-1.0, 1.0)     # EBITDA margin cannot plausibly exceed |100%|
_EV_SALES_MAX = 50.0             # EV/Sales above this is a data artifact
_RELRET_BOUNDS = (-0.95, 5.0)    # sector-relative return clip
_DEFAULT_HORIZONS = (1, 3, 5, 10)


def _clip(x: float | None, bounds: tuple[float, float]) -> float | None:
    """Winsorize x into [lo, hi]; pass None through."""
    if x is None:
        return None
    return max(bounds[0], min(bounds[1], x))
_QUANTILE_LEVELS = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
# Divergence factor above which an in-house cell is flagged vs its Mauboussin
# analog (relative gap in r_direct or mean).
_CROSSCHECK_DIVERGENCE = float(os.getenv("XE_BASE_RATE_CROSSCHECK_DIV", "0.5"))

METRICS = ("rev_cagr", "margin_delta", "roic_fade", "multiple_fade", "fwd_rel_return")
# Which secondary segment each metric conditions on (beyond sector×size×growth).
_SECONDARY_KEY: dict[str, str | None] = {
    "rev_cagr": None,
    "margin_delta": "mt",       # margin tercile
    "roic_fade": "rq",          # ROIC quintile
    "multiple_fade": None,
    "fwd_rel_return": None,
}

_META_KEY = "__meta__"
_BREAKPOINTS_METRIC = "breakpoints"
SOURCE_XBRL = "xbrl"
SOURCE_MAUBOUSSIN = "mauboussin"
# As-of cohort VINTAGE tag scheme (T3, PIT backtest): a snapshot built from
# facts filed <= anchor is stored under source = 'xbrl@YYYY-MM-DD' in the SAME
# base_rate_cohorts table (the unique key already includes source, so vintages
# coexist with the live 'xbrl' + 'mauboussin' rows). The LIVE read path never
# sees these (it reads source='xbrl' exactly, as today); the PIT path selects
# the NEAREST tag <= its anchor via resolve_vintage_tag().
VINTAGE_PREFIX = SOURCE_XBRL + "@"

_SEED_PATH = Path(__file__).parent / "data" / "base_rate_book_seed.json"


def _flag_enabled() -> bool:
    return os.getenv("XE_BASE_RATES_ENABLED", "0").lower() in ("1", "true", "yes")


# ===========================================================================
# Pure statistics (no DB, no I/O)
# ===========================================================================

def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    m = n // 2
    return s[m] if n % 2 else (s[m - 1] + s[m]) / 2.0


def _sd(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    mu = sum(xs) / len(xs)
    return (sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    """Cross-sectional Pearson correlation. None when degenerate."""
    n = min(len(xs), len(ys))
    if n < 3:
        return None
    xs, ys = xs[:n], ys[:n]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def _quantiles(xs: list[float], levels=_QUANTILE_LEVELS) -> dict[str, float]:
    """Type-7 (linear-interpolation) empirical quantiles → {"p5":..,"p95":..}."""
    if not xs:
        return {}
    s = sorted(xs)
    n = len(s)
    out: dict[str, float] = {}
    for q in levels:
        if n == 1:
            out[_plabel(q)] = s[0]
            continue
        pos = q * (n - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, n - 1)
        frac = pos - lo
        out[_plabel(q)] = s[lo] * (1.0 - frac) + s[hi] * frac
    return out


def _plabel(q: float) -> str:
    return "p" + str(int(round(q * 100)))


def percentile_of(value: float, quantiles: dict | None) -> float | None:
    """Percentile (0..1) of `value` under a distribution given by its stored
    quantile points, via piecewise-linear inverse-CDF interpolation. Monotone
    non-decreasing in `value` (asserted in tests). Extrapolates flat outside
    [p_min, p_max]."""
    if not isinstance(quantiles, dict):
        return None
    pts: list[tuple[float, float]] = []
    for k, v in quantiles.items():
        ks = str(k).strip().lower()
        if not ks.startswith("p"):
            continue
        try:
            lvl = float(ks[1:]) / 100.0
            val = float(v)
        except (TypeError, ValueError):
            continue
        if 0.0 <= lvl <= 1.0:
            pts.append((val, lvl))
    if not pts:
        return None
    pts.sort()  # by value ascending
    try:
        y = float(value)
    except (TypeError, ValueError):
        return None
    if y <= pts[0][0]:
        return pts[0][1]
    if y >= pts[-1][0]:
        return pts[-1][1]
    for (v0, l0), (v1, l1) in zip(pts, pts[1:]):
        if v0 <= y <= v1:
            if v1 == v0:
                return max(l0, l1)
            frac = (y - v0) / (v1 - v0)
            return l0 + frac * (l1 - l0)
    return pts[-1][1]


# ===========================================================================
# Cohort keys + breakpoint assignment
# ===========================================================================

def norm_sector(sector: str | None) -> str:
    if not sector:
        return "UNKNOWN"
    return str(sector).strip() or "UNKNOWN"


def _bucket_index(value: float | None, cuts: list[float] | None) -> int | None:
    """Ascending-breakpoint bucket index. cuts of length k → indices 0..k."""
    if value is None or not cuts:
        return None
    return bisect_right(sorted(cuts), float(value))


def build_cohort_key(sector: str, size_decile: int | None,
                     growth_quintile: int | None,
                     secondary_tag: str | None = None,
                     secondary_idx: int | None = None) -> str:
    """Full cohort key string. Progressively shorter keys are the fallback
    parents (see cohort_levels)."""
    parts = [norm_sector(sector)]
    if size_decile is not None:
        parts.append(f"sd{size_decile}")
    if growth_quintile is not None:
        parts.append(f"gq{growth_quintile}")
    if secondary_tag and secondary_idx is not None:
        parts.append(f"{secondary_tag}{secondary_idx}")
    return "|".join(parts)


def cohort_levels(sector: str, size_decile: int | None, growth_quintile: int | None,
                  secondary_tag: str | None = None,
                  secondary_idx: int | None = None) -> list[tuple[str, str]]:
    """Ordered (cohort_key, level) fallback chain, most-specific first:
    full → size (sector×size) → sector → global. The full level includes the
    secondary segment when the metric has one."""
    sec = norm_sector(sector)
    chain: list[tuple[str, str]] = []
    chain.append((build_cohort_key(sec, size_decile, growth_quintile,
                                   secondary_tag, secondary_idx), "full"))
    chain.append((build_cohort_key(sec, size_decile, None), "size"))
    chain.append((sec, "sector"))
    chain.append(("ALL", "global"))
    # de-dup while preserving order (when size/growth are None, full==size etc.)
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for k, lvl in chain:
        if k in seen:
            continue
        seen.add(k)
        out.append((k, lvl))
    return out


def assign_cohort(historical: dict, breakpoints: dict | None) -> dict[str, Any] | None:
    """Map a live symbol's `historical` (from forward_model._extract_historical)
    to its cohort dimensions using stored breakpoints. Returns
    {sector, size_decile, growth_quintile, margin_tercile, roic_quintile} or
    None when breakpoints are unavailable (→ inversion runs unregularized)."""
    if not breakpoints:
        return None
    sales = historical.get("latest_revenue")
    log_sales = math.log10(sales) if (sales and sales > 0) else None
    growth = historical.get("rev_cagr_5y")
    margin = historical.get("ebitda_margin_avg")
    if margin is None:
        margin = historical.get("ebitda_margin_latest")
    roic = historical.get("hist_roic")
    return {
        "sector": norm_sector(historical.get("sector")),
        "size_decile": _bucket_index(log_sales, breakpoints.get("size_decile")),
        "growth_quintile": _bucket_index(growth, breakpoints.get("growth_quintile")),
        "margin_tercile": _bucket_index(margin, breakpoints.get("margin_tercile")),
        "roic_quintile": _bucket_index(roic, breakpoints.get("roic_quintile")),
    }


def _secondary_for(cohort: dict, metric: str) -> tuple[str | None, int | None]:
    tag = _SECONDARY_KEY.get(metric)
    if tag == "mt":
        return "mt", cohort.get("margin_tercile")
    if tag == "rq":
        return "rq", cohort.get("roic_quintile")
    return None, None


# ===========================================================================
# READ API
# ===========================================================================

def _load_breakpoints(conn, source: str = SOURCE_XBRL) -> dict | None:
    # NOTE: the source filter was added with the as-of vintage snapshots (T3).
    # Before vintages existed the only __meta__ row was source='xbrl', so the
    # default-source read returns exactly what the unfiltered LIMIT-1 read did;
    # WITHOUT the filter a persisted vintage meta row could be returned
    # nondeterministically on the LIVE path (LIMIT 1, no ORDER BY).
    try:
        row = conn.execute(text(
            "SELECT quantiles_json FROM base_rate_cohorts "
            "WHERE cohort_key = :k AND metric = :m AND source = :src LIMIT 1"
        ), {"k": _META_KEY, "m": _BREAKPOINTS_METRIC, "src": source}).fetchone()
        if row and row[0]:
            return json.loads(row[0]) if isinstance(row[0], str) else row[0]
    except Exception as e:
        log.debug("_load_breakpoints failed: %s", e)
    return None


def _fetch_cell(conn, cohort_key: str, metric: str, horizon: int,
                source: str = SOURCE_XBRL) -> dict | None:
    try:
        row = conn.execute(text(
            "SELECT cohort_key, cohort_level, n, mean, median, sd, r_direct, "
            "       quantiles_json, low_confidence, source "
            "FROM base_rate_cohorts "
            "WHERE cohort_key = :k AND metric = :m AND horizon_yrs = :h "
            "  AND source = :src LIMIT 1"
        ), {"k": cohort_key, "m": metric, "h": int(horizon), "src": source}).fetchone()
    except Exception as e:
        log.debug("_fetch_cell(%s,%s,%s) failed: %s", cohort_key, metric, horizon, e)
        return None
    if not row:
        return None
    q = row[7]
    if isinstance(q, str):
        try:
            q = json.loads(q)
        except Exception:
            q = None
    return {
        "cohort_key": row[0], "cohort_level": row[1], "n": row[2],
        "mean": row[3], "median": row[4], "sd": row[5], "r_direct": row[6],
        "quantiles": q, "low_confidence": bool(row[8]), "source": row[9],
    }


def get_prior(cohort: dict | None, metric: str, horizon: int,
              conn=None, vintage: str | None = None) -> dict | None:
    """Empirical prior for (cohort, metric, horizon) with the fallback walk.

    `cohort` is an assign_cohort() dict (or None). Walks the level chain
    full → sector×size → sector → global, returning the most specific cell
    with n >= MIN_COHORT_N. When it had to fall back, `fell_back=True` and the
    SD is widened (× the number of levels skipped) so downstream regularization
    is less confident. Cold start: falls back to the Mauboussin seed cell.

    `vintage` (T3, PIT path only): an as-of snapshot tag ('xbrl@YYYY-MM-DD',
    from resolve_vintage_tag). The xbrl walk then reads ONLY that snapshot —
    never the current 'xbrl' rows (which contain post-anchor outcomes) — and
    the Mauboussin seed (a static published book, PIT-safe by construction)
    remains the cold-start fallback. None (the live default) reads exactly as
    before.

    Never raises; returns None when nothing (not even global / seed) exists."""
    if metric not in METRICS:
        return None
    own_conn = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own_conn = True
        except Exception:
            return None
    try:
        best: dict | None = None
        skipped = 0
        if cohort:
            sec_tag, sec_idx = _secondary_for(cohort, metric)
            chain = cohort_levels(
                cohort.get("sector"), cohort.get("size_decile"),
                cohort.get("growth_quintile"), sec_tag, sec_idx,
            )
        else:
            chain = [("ALL", "global")]
        xbrl_source = vintage or SOURCE_XBRL
        for i, (key, level) in enumerate(chain):
            cell = _fetch_cell(conn, key, metric, horizon, xbrl_source)
            if cell and (cell["n"] or 0) >= MIN_COHORT_N:
                best = cell
                skipped = i
                break
        if best is None:
            # cold-start / sparse universe → Mauboussin seed (global or sector)
            for key in ([norm_sector(cohort.get("sector"))] if cohort else []) + ["ALL"]:
                seed = _fetch_cell(conn, key, metric, horizon, SOURCE_MAUBOUSSIN)
                if seed:
                    seed["fell_back"] = True
                    seed["source"] = SOURCE_MAUBOUSSIN
                    return seed
            return None
        result = dict(best)
        result["fell_back"] = skipped > 0
        result["levels_skipped"] = skipped
        if skipped > 0 and result.get("sd") is not None:
            # widen SD for each specificity level we lost
            result["sd"] = float(result["sd"]) * (1.0 + 0.35 * skipped)
            result["low_confidence"] = True
        return result
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:
                pass


def value_at_percentile(p: float, quantiles: dict | None) -> float | None:
    """The inverse of `percentile_of`: what value sits at percentile `p`.

    `percentile_of` answers "how unusual is this path"; the falsifier needs the
    other direction -- "what is the most a cohort has plausibly done", so a
    printed quarter can be turned into the rate still required over the
    REMAINING horizon and compared against something the cohort has actually
    produced. Piecewise-linear on the same stored quantile points, clamped at
    the ends rather than extrapolated (a p99 request on a p5..p95 grid returns
    p95, never an invented tail).
    """
    if not isinstance(quantiles, dict):
        return None
    pts: list[tuple[float, float]] = []
    for k, v in quantiles.items():
        ks = str(k).strip().lower()
        if not ks.startswith("p"):
            continue
        try:
            lvl = float(ks[1:]) / 100.0
            val = float(v)
        except (TypeError, ValueError):
            continue
        if 0.0 <= lvl <= 1.0:
            pts.append((lvl, val))
    if not pts:
        return None
    pts.sort()
    if p <= pts[0][0]:
        return pts[0][1]
    if p >= pts[-1][0]:
        return pts[-1][1]
    for (l0, v0), (l1, v1) in zip(pts, pts[1:]):
        if l0 <= p <= l1:
            if l1 == l0:
                return v1
            f = (p - l0) / (l1 - l0)
            return v0 + f * (v1 - v0)
    return pts[-1][1]


def driver_at_percentile(cohort: dict | None, metric: str, horizon: int,
                         p: float, conn=None) -> float | None:
    """`value_at_percentile` against a cohort's stored forward distribution."""
    prior = get_prior(cohort, metric, horizon, conn=conn)
    if prior is None:
        return None
    return value_at_percentile(p, prior.get("quantiles"))


def score_driver(value: float, cohort: dict | None, metric: str, horizon: int,
                 conn=None) -> dict | None:
    """Locate `value` within its cohort's forward distribution.

    Returns {percentile, mean, sd, r_direct, n, cohort_level, source,
    low_confidence}. `percentile` is monotone non-decreasing in `value`.
    None when no prior is available."""
    prior = get_prior(cohort, metric, horizon, conn=conn)
    if prior is None:
        return None
    pct = percentile_of(value, prior.get("quantiles"))
    return {
        "value": value,
        "percentile": pct,
        "mean": prior.get("mean"),
        "median": prior.get("median"),
        "sd": prior.get("sd"),
        "r_direct": prior.get("r_direct"),
        "n": prior.get("n"),
        "cohort_level": prior.get("cohort_level"),
        "source": prior.get("source"),
        "low_confidence": prior.get("low_confidence", False),
        "fell_back": prior.get("fell_back", False),
    }


def shrink(claim: float, cohort: dict | None, metric: str, horizon: int,
           conn=None) -> dict | None:
    """Mauboussin shrinkage toward the cohort base rate, using the DIRECT
    horizon-h persistence r (never a compounded 1-yr fade):

        posterior = cohort_mean + r_direct * (claim - cohort_mean)

    For growth (r ~ 0) this regresses hard to the base rate; for margins /
    ROIC (r high) it stays near the claim. Returns the posterior + the inputs
    used. None when no prior / no r_direct."""
    prior = get_prior(cohort, metric, horizon, conn=conn)
    if prior is None:
        return None
    r = prior.get("r_direct")
    mean = prior.get("mean")
    if r is None or mean is None:
        return None
    r = max(-1.0, min(1.0, float(r)))
    posterior = float(mean) + r * (float(claim) - float(mean))
    return {
        "claim": claim, "posterior": posterior, "r_direct": r,
        "cohort_mean": mean, "horizon": horizon, "metric": metric,
        "cohort_level": prior.get("cohort_level"), "source": prior.get("source"),
    }


# ===========================================================================
# RECOMPUTE — per-symbol annual fact extraction
# ===========================================================================

def _annual_fy(conn, symbol: str, concepts: list[str],
               anchor_date: str | None = None) -> dict[int, float]:
    """Full FY history {fiscal_year: value} for the first matching concept.
    Mirrors forward_model._fetch_concept (first-match-wins, FY only, USD/
    shares/pure units) but returns the whole series keyed by year.

    `anchor_date` (T3, as-of cohort builds only) applies the same filed-date
    filter as forward_model._fetch_concept: only facts with a NON-NULL
    `filed <= anchor` are visible (a NULL filed can't be proven pre-anchor).
    None (the live default) renders exactly today's SQL."""
    sym = symbol.upper()
    anchor_clause = " AND filed IS NOT NULL AND filed <= :anchor" if anchor_date else ""
    for concept in concepts:
        try:
            # savepoint so a query error (bad data, missing relation) is rolled
            # back locally and can never poison the shared harvest transaction —
            # on Postgres one uncontained error aborts every later statement.
            with conn.begin_nested():
                params: dict = {"sym": sym, "c": concept}
                if anchor_date:
                    params["anchor"] = anchor_date
                rows = conn.execute(text(f"""
                    SELECT period_end, value FROM company_facts
                    WHERE symbol = :sym AND concept = :c AND fp = 'FY'
                      AND unit IN ('USD','shares','pure') AND value IS NOT NULL
                      {anchor_clause}
                    ORDER BY period_end DESC
                """), params).fetchall()
        except Exception:
            rows = []
        if rows:
            out: dict[int, float] = {}
            for pe, v in rows:
                try:
                    yr = int(str(pe)[:4])
                    val = float(v)
                except (TypeError, ValueError):
                    continue
                # latest period_end per year wins (rows are DESC → first seen)
                out.setdefault(yr, val)
            if out:
                return out
    return {}


def _price_on_year_end(conn, symbol: str, region: str, year: int,
                       anchor_date: str | None = None) -> float | None:
    """Latest close on/before Dec-31 of `year` (best-effort, for EV / returns).

    `anchor_date` (T3, as-of builds only): a year-end price NOT yet knowable at
    the anchor (Dec-31 of `year` > anchor) returns None — the observation is
    DROPPED rather than approximated, so an as-of harvest can never consume a
    post-anchor price. None (live default) = unchanged."""
    if anchor_date and f"{year}-12-31" > str(anchor_date)[:10]:
        return None
    try:
        with conn.begin_nested():  # contain any query error to a savepoint
            row = conn.execute(text(
                "SELECT close FROM market_price_daily "
                "WHERE symbol = :s AND region = :r AND ts <= :t "
                "ORDER BY ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region, "t": f"{year}-12-31T23:59:59+00:00"}).fetchone()
        if row and row[0] and float(row[0]) > 0:
            return float(row[0])
    except Exception:
        pass
    return None


# concept lists are imported lazily from forward_model to avoid duplication
def _concept_map() -> dict:
    from ..forward_model import _CONCEPT_MAP
    return _CONCEPT_MAP


def build_symbol_series(conn, symbol: str, region: str = "us",
                        anchor_date: str | None = None) -> dict[int, dict] | None:
    """Per-fiscal-year fundamentals for one symbol:
      {year: {revenue, ebitda_margin, roic, ev_sales}}
    EBITDA margin = (operating_income + D&A) / revenue (matching the inversion's
    margin definition). ROIC = NOPAT / invested capital. ev_sales is best-effort
    (needs a year-end price + shares). None when < 2 revenue years.

    `anchor_date` (T3, as-of cohort builds): every fact read is filed-date
    filtered to <= anchor and year-end prices unknowable at the anchor are
    dropped. None (live default) = unchanged."""
    cm = _concept_map()
    rev = _annual_fy(conn, symbol, cm["revenue"], anchor_date=anchor_date)
    if len(rev) < 2:
        return None
    oi = _annual_fy(conn, symbol, cm["operating_income"], anchor_date=anchor_date)
    da = _annual_fy(conn, symbol, cm["d_and_a"], anchor_date=anchor_date)
    debt = _annual_fy(conn, symbol, cm["total_debt"], anchor_date=anchor_date)
    cash = _annual_fy(conn, symbol, cm["cash_and_equivalents"], anchor_date=anchor_date)
    equity = _annual_fy(conn, symbol, cm["stockholders_equity"], anchor_date=anchor_date)
    tax = _annual_fy(conn, symbol, cm["income_tax_expense"], anchor_date=anchor_date)
    ebt = _annual_fy(conn, symbol, cm["income_before_tax"], anchor_date=anchor_date)
    shares = _annual_fy(conn, symbol, cm["shares_outstanding"], anchor_date=anchor_date)

    out: dict[int, dict] = {}
    _year_max = datetime.now(timezone.utc).year + 1
    if anchor_date:
        # a fiscal year label beyond the anchor year is either a corrupt
        # period_end or an early filer of a not-yet-complete year — cap it.
        try:
            _year_max = min(_year_max, int(str(anchor_date)[:4]) + 1)
        except ValueError:
            pass
    for yr, r in rev.items():
        # drop corrupt / future-dated fiscal years (e.g. a typo'd 2106 period_end)
        if yr < _FY_YEAR_MIN or yr > _year_max:
            continue
        if r is None or r <= 0:
            continue
        rec: dict[str, Any] = {"revenue": r}
        # EBITDA margin — clip implausible values (data errors) rather than let a
        # 500%-margin garbage row destroy the level-persistence correlation.
        o = oi.get(yr)
        if o is not None:
            ebitda = o + (da.get(yr) or 0.0)
            m = ebitda / r
            if _MARGIN_BOUNDS[0] <= m <= _MARGIN_BOUNDS[1]:
                rec["ebitda_margin"] = m
        # ROIC = NOPAT / invested capital
        if o is not None:
            ebit = o  # operating income proxy for EBIT
            eff_tax = 0.21
            tv, bv = tax.get(yr), ebt.get(yr)
            if tv is not None and bv not in (None, 0) and abs(bv) > 0:
                cr = abs(tv) / abs(bv)
                if 0.0 < cr < 0.60:
                    eff_tax = cr
            nopat = ebit * (1.0 - eff_tax)
            inv_cap = None
            if equity.get(yr) is not None:
                inv_cap = equity[yr] + (debt.get(yr) or 0.0) - (cash.get(yr) or 0.0)
            if inv_cap and inv_cap > 0:
                rec["roic"] = max(-1.0, min(2.0, nopat / inv_cap))
        # EV / Sales (best-effort)
        px = _price_on_year_end(conn, symbol, region, yr, anchor_date=anchor_date)
        sh = shares.get(yr)
        if px and sh and sh > 0:
            ev = px * sh + (debt.get(yr) or 0.0) - (cash.get(yr) or 0.0)
            evs = ev / r
            if 0.0 < evs <= _EV_SALES_MAX:   # clip data-artifact multiples
                rec["ev_sales"] = evs
        out[yr] = rec
    return out or None


def _trailing_cagr(series: dict[int, dict], year: int, span: int = 3) -> float | None:
    """Trailing `span`-yr revenue CAGR ending at `year`."""
    r_end = series.get(year, {}).get("revenue")
    r_start = series.get(year - span, {}).get("revenue")
    if r_end and r_start and r_start > 0 and r_end > 0:
        return (r_end / r_start) ** (1.0 / span) - 1.0
    return None


# ===========================================================================
# RECOMPUTE — observation harvest + aggregation
# ===========================================================================

def _harvest_observations(conn, symbols: list[str], horizons: tuple[int, ...],
                          region: str = "us",
                          anchor_date: str | None = None) -> tuple[list[dict], list[dict]]:
    """Walk every symbol's annual series and emit forward-outcome observations.

    Returns (observations, conditioning_points):
      observation = {metric, horizon, sector, log_sales, trailing_growth,
                     margin, roic, value, level_t, level_tph}
      conditioning_points feed the global breakpoint fit.
    `level_t`/`level_tph` carry the raw metric level at t and t+h so the
    aggregator can compute the DIRECT persistence r_direct.

    `anchor_date` (T3, as-of cohort builds): the harvest sees only facts filed
    <= anchor and prices <= anchor — a forward (t, t+h) outcome pair exists
    only when BOTH ends were knowable at the anchor. None (live) = unchanged."""
    obs: list[dict] = []
    cond: list[dict] = []
    hmax = max(horizons)
    for raw in symbols:
        sym = (raw or "").strip().upper()
        if not sym:
            continue
        series = build_symbol_series(conn, sym, region, anchor_date=anchor_date)
        if not series:
            continue
        sector = norm_sector(_symbol_sector(conn, sym))
        years = sorted(series.keys())
        for y in years:
            rec = series[y]
            rev = rec.get("revenue")
            if not rev or rev <= 0:
                continue
            log_sales = math.log10(rev)
            # winsorize trailing growth at the source so both the breakpoint
            # conditioning and the level_t persistence pair are bounded.
            tg = _clip(_trailing_cagr(series, y, 3), _CAGR_BOUNDS)
            margin = rec.get("ebitda_margin")
            roic = rec.get("roic")
            # conditioning point (for breakpoints) — one per (symbol, year)
            cond.append({"log_sales": log_sales, "trailing_growth": tg,
                         "margin": margin, "roic": roic})
            for h in horizons:
                if h > hmax:
                    continue
                fut = series.get(y + h)
                if not fut:
                    continue
                base = {"horizon": h, "sector": sector, "log_sales": log_sales,
                        "trailing_growth": tg, "margin": margin, "roic": roic}
                # rev_cagr — require a real revenue base (tiny bases explode the
                # 1y CAGR) and winsorize to plausible bounds.
                r0, r1 = rev, fut.get("revenue")
                if r0 >= _MIN_REV_BASE and r1 and r1 > 0:
                    cagr = _clip((r1 / r0) ** (1.0 / h) - 1.0, _CAGR_BOUNDS)
                    obs.append({**base, "metric": "rev_cagr", "value": cagr,
                                "level_t": tg, "level_tph": cagr})
                # margin_delta (level persistence r on margin level)
                m0, m1 = margin, fut.get("ebitda_margin")
                if m0 is not None and m1 is not None:
                    obs.append({**base, "metric": "margin_delta", "value": m1 - m0,
                                "level_t": m0, "level_tph": m1})
                # roic_fade
                q0, q1 = roic, fut.get("roic")
                if q0 is not None and q1 is not None:
                    obs.append({**base, "metric": "roic_fade", "value": q1 - q0,
                                "level_t": q0, "level_tph": q1})
                # multiple_fade (EV/Sales)
                e0, e1 = rec.get("ev_sales"), fut.get("ev_sales")
                if e0 is not None and e1 is not None:
                    obs.append({**base, "metric": "multiple_fade", "value": e1 - e0,
                                "level_t": e0, "level_tph": e1})
                # fwd_rel_return (sector-relative price return) — winsorized
                rr = _fwd_rel_return(conn, sym, region, y, h, anchor_date=anchor_date)
                if rr is not None:
                    obs.append({**base, "metric": "fwd_rel_return",
                                "value": _clip(rr, _RELRET_BOUNDS),
                                "level_t": None, "level_tph": None})
    return obs, cond


_SECTOR_ETF = {
    "Technology": "XLK", "Information Technology": "XLK",
    "Health Care": "XLV", "Healthcare": "XLV",
    "Financials": "XLF", "Financial Services": "XLF", "Financial": "XLF",
    "Energy": "XLE", "Consumer Discretionary": "XLY", "Consumer Cyclical": "XLY",
    "Consumer Staples": "XLP", "Consumer Defensive": "XLP",
    "Industrials": "XLI", "Materials": "XLB", "Basic Materials": "XLB",
    "Utilities": "XLU", "Real Estate": "XLRE", "Communication Services": "XLC",
}


def _fwd_rel_return(conn, symbol: str, region: str, year: int, h: int,
                    anchor_date: str | None = None) -> float | None:
    p0 = _price_on_year_end(conn, symbol, region, year, anchor_date=anchor_date)
    p1 = _price_on_year_end(conn, symbol, region, year + h, anchor_date=anchor_date)
    if not p0 or not p1 or p0 <= 0:
        return None
    sym_ret = p1 / p0 - 1.0
    sector = norm_sector(_symbol_sector(conn, symbol))
    etf = _SECTOR_ETF.get(sector)
    if etf:
        b0 = _price_on_year_end(conn, etf, region, year, anchor_date=anchor_date)
        b1 = _price_on_year_end(conn, etf, region, year + h, anchor_date=anchor_date)
        if b0 and b1 and b0 > 0:
            return sym_ret - (b1 / b0 - 1.0)
    return sym_ret  # fall back to absolute when the ETF series is missing


def _symbol_sector(conn, symbol: str) -> str | None:
    for tbl, col in (("screen_results", "sector"), ("company_profiles", "sector"),
                     ("symbol_enrichment", "sector")):
        try:
            # savepoint: a missing relation (e.g. symbol_enrichment absent on
            # prod) or bad row must NOT abort the shared harvest transaction.
            with conn.begin_nested():
                row = conn.execute(text(
                    f"SELECT {col} FROM {tbl} WHERE symbol = :s AND {col} IS NOT NULL "
                    f"ORDER BY 1 LIMIT 1"
                ), {"s": symbol.upper()}).fetchone()
            if row and row[0]:
                return str(row[0])
        except Exception:
            continue
    return None


def _fit_breakpoints(cond: list[dict]) -> dict:
    """Global cross-sectional breakpoints from the conditioning points:
    size decile (9 cuts on log-sales), growth quintile (4 on trailing 3y),
    margin tercile (2 on margin), ROIC quintile (4 on ROIC)."""
    def cuts(vals: list[float], k: int) -> list[float]:
        xs = sorted(v for v in vals if v is not None and not math.isnan(v))
        if len(xs) < k + 1:
            return []
        out = []
        for i in range(1, k + 1):
            pos = (i / (k + 1)) * (len(xs) - 1)
            lo = int(math.floor(pos))
            hi = min(lo + 1, len(xs) - 1)
            frac = pos - lo
            out.append(xs[lo] * (1 - frac) + xs[hi] * frac)
        return out
    return {
        "size_decile": cuts([c.get("log_sales") for c in cond], 9),
        "growth_quintile": cuts([c.get("trailing_growth") for c in cond], 4),
        "margin_tercile": cuts([c.get("margin") for c in cond], 2),
        "roic_quintile": cuts([c.get("roic") for c in cond], 4),
    }


def _cohort_dims_for_obs(o: dict, bp: dict) -> dict:
    return {
        "sector": o["sector"],
        "size_decile": _bucket_index(o.get("log_sales"), bp.get("size_decile")),
        "growth_quintile": _bucket_index(o.get("trailing_growth"), bp.get("growth_quintile")),
        "margin_tercile": _bucket_index(o.get("margin"), bp.get("margin_tercile")),
        "roic_quintile": _bucket_index(o.get("roic"), bp.get("roic_quintile")),
    }


def _level_of_key(key: str) -> str:
    """Derive the cohort level from the key structure. Two observations that
    reach the same key from different levels (e.g. an obs with no growth
    quintile whose 'full' key collapses to 'SECTOR|sd5') belong to ONE cohort
    — bucketing by key (not key+level) merges their n correctly."""
    if key == "ALL":
        return "global"
    parts = key.split("|")
    if len(parts) == 1:
        return "sector"
    tags = {p[:2] for p in parts[1:]}
    return "full" if ("gq" in tags) else "size"


def _aggregate(obs: list[dict], bp: dict) -> list[dict]:
    """Group observations into cohort cells (bucketed by cohort_key so n merges
    correctly across the levels an observation was reached from) and compute the
    distribution + DIRECT persistence r_direct. Returns cell dicts ready to
    persist."""
    # buckets keyed by (cohort_key, metric, horizon) — the unique persist key.
    buckets: dict[tuple, dict] = {}

    def add(key: str, metric: str, h: int, o: dict):
        k = (key, metric, h)
        b = buckets.get(k)
        if b is None:
            b = {"values": [], "lt": [], "ltph": [], "sector": o["sector"]}
            buckets[k] = b
        b["values"].append(o["value"])
        if o.get("level_t") is not None and o.get("level_tph") is not None:
            b["lt"].append(o["level_t"])
            b["ltph"].append(o["level_tph"])

    for o in obs:
        metric, h = o["metric"], o["horizon"]
        dims = _cohort_dims_for_obs(o, bp)
        sec_tag = _SECONDARY_KEY.get(metric)
        sec_idx = dims.get("margin_tercile") if sec_tag == "mt" else (
            dims.get("roic_quintile") if sec_tag == "rq" else None)
        for key, _level in cohort_levels(dims["sector"], dims["size_decile"],
                                         dims["growth_quintile"], sec_tag, sec_idx):
            add(key, metric, h, o)

    rows: list[dict] = []
    for (key, metric, h), b in buckets.items():
        vals = b["values"]
        if len(vals) < 3:
            continue
        r_direct = _pearson(b["lt"], b["ltph"]) if len(b["lt"]) >= 3 else None
        rows.append({
            "cohort_key": key, "cohort_level": _level_of_key(key), "sector": b["sector"],
            "metric": metric, "horizon_yrs": h, "n": len(vals),
            "mean": _mean(vals), "median": _median(vals), "sd": _sd(vals),
            "r_direct": r_direct, "quantiles": _quantiles(vals),
            "low_confidence": 1 if len(vals) < MIN_COHORT_N else 0,
        })
    return rows


# ===========================================================================
# Mauboussin seed → rows + cross-check
# ===========================================================================

def load_mauboussin_seed() -> dict | None:
    try:
        with open(_SEED_PATH, "r") as f:
            return json.load(f)
    except Exception as e:
        log.warning("load_mauboussin_seed failed: %s", e)
        return None


def _seed_rows() -> list[dict]:
    """Materialize the documented Mauboussin constants as source='mauboussin'
    cells (global + a couple of sector cells). Real sales growth is inflation-
    adjusted to nominal at load. These are the cold-start fallback + guardrail."""
    seed = load_mauboussin_seed()
    if not seed:
        return []
    infl = float(seed.get("meta", {}).get("real_to_nominal_inflation", 0.025))
    rows: list[dict] = []

    # margin persistence r (global margin_delta cells at 1/3/5y)
    mpr = seed.get("margin_persistence_r", {})
    for hz in (1, 3, 5):
        r = mpr.get(str(hz))
        if r is not None:
            rows.append(_seed_cell("ALL", "global", "margin_delta", hz,
                                   r_direct=float(r), mean=0.0, sd=0.03))
    # sector margin persistence
    for sec, r in (seed.get("sector_margin_persistence_r", {}) or {}).items():
        if sec == "note" or not isinstance(r, (int, float)):
            continue
        rows.append(_seed_cell(norm_sector(sec), "sector", "margin_delta", 1,
                               r_direct=float(r), mean=0.0, sd=0.03))
    # ROIC / CFROI level persistence (roic_fade cells)
    lpr = (seed.get("cfroi_fade", {}) or {}).get("level_persistence_r", {})
    for hz_s, r in lpr.items():
        if not str(hz_s).isdigit():
            continue
        rows.append(_seed_cell("ALL", "global", "roic_fade", int(hz_s),
                               r_direct=float(r), mean=0.0, sd=0.05))
    # sales growth 10y → the mega-cap (>$50B) bucket is the conservative
    # broad-market anchor stored at the GLOBAL key (all three size buckets
    # would collide on 'ALL'; the mega-cap decay is the anti-hypergrowth
    # anchor the blueprint calls out). Real median is inflation-adjusted to
    # the nominal basis of XBRL revenue.
    mega = (seed.get("sales_growth", {}).get("by_size_bucket", {}) or {}).get("gt_50b")
    if isinstance(mega, dict) and mega.get("median_real_cagr") is not None:
        med_nom = float(mega["median_real_cagr"]) + infl
        sdv = float(mega.get("sd_real_cagr") or 0.06)
        q = {
            "p5": med_nom - 1.645 * sdv, "p10": med_nom - 1.282 * sdv,
            "p25": med_nom - 0.674 * sdv, "p50": med_nom,
            "p75": med_nom + 0.674 * sdv, "p90": med_nom + 1.282 * sdv,
            "p95": med_nom + 1.645 * sdv,
        }
        rows.append(_seed_cell("ALL", "global", "rev_cagr", 10,
                               r_direct=None, mean=med_nom, median=med_nom,
                               sd=sdv, quantiles=q, bucket="gt_50b"))
    return rows


def _seed_cell(cohort_key: str, level: str, metric: str, horizon: int, *,
               r_direct=None, mean=None, median=None, sd=None,
               quantiles=None, bucket=None) -> dict:
    return {
        "cohort_key": cohort_key, "cohort_level": level,
        "sector": cohort_key if level == "sector" else "ALL",
        "metric": metric, "horizon_yrs": horizon, "n": None,
        "mean": mean, "median": median if median is not None else mean,
        "sd": sd, "r_direct": r_direct, "quantiles": quantiles or {},
        "low_confidence": 1, "_bucket": bucket,
    }


def crosscheck_against_seed(xbrl_rows: list[dict]) -> int:
    """Flag in-house cells whose r_direct or mean diverges from the Mauboussin
    analog by more than the divergence threshold. Mutates low_confidence in
    place and returns the count flagged. Guardrail only — never blocks."""
    seed_rows = _seed_rows()
    seed_idx: dict[tuple, dict] = {}
    for s in seed_rows:
        seed_idx[(s["cohort_key"], s["metric"], s["horizon_yrs"])] = s
    flagged = 0
    for row in xbrl_rows:
        # Only cross-check cells that have a DIRECT seed analog (same key) —
        # the seed only anchors global / sector cells, so comparing a specific
        # small-cap cohort to the mega-cap 'ALL' seed would spuriously flag.
        analog = seed_idx.get((row["cohort_key"], row["metric"], row["horizon_yrs"]))
        if not analog:
            continue
        for field in ("r_direct", "mean"):
            a, b = row.get(field), analog.get(field)
            if a is None or b is None:
                continue
            denom = max(abs(b), 0.05)
            if abs(a - b) / denom > _CROSSCHECK_DIVERGENCE:
                row["low_confidence"] = 1
                row["_diverges_from_seed"] = f"{field}: xbrl={a:.3f} seed={b:.3f}"
                flagged += 1
                break
    return flagged


# ===========================================================================
# Persistence + entry points
# ===========================================================================

def _persist_rows(conn, rows: list[dict], source: str, breakpoints: dict | None) -> int:
    written = 0
    now = datetime.now(timezone.utc).isoformat()
    # store breakpoints as a __meta__ row (xbrl source)
    if breakpoints is not None:
        _upsert_cell(conn, {
            "cohort_key": _META_KEY, "cohort_level": "meta", "sector": "ALL",
            "metric": _BREAKPOINTS_METRIC, "horizon_yrs": 0, "n": None,
            "mean": None, "median": None, "sd": None, "r_direct": None,
            "quantiles": breakpoints, "low_confidence": 0,
        }, source, now)
    for row in rows:
        if _upsert_cell(conn, row, source, now):
            written += 1
    return written


def _upsert_cell(conn, row: dict, source: str, now: str) -> bool:
    q = row.get("quantiles")
    qj = json.dumps(q, default=str) if q is not None else None
    params = {
        "k": row["cohort_key"], "sector": row.get("sector", "ALL"),
        "lvl": row.get("cohort_level", "full"), "m": row["metric"],
        "h": int(row["horizon_yrs"]), "n": row.get("n"),
        "mean": row.get("mean"), "median": row.get("median"), "sd": row.get("sd"),
        "r": row.get("r_direct"), "qj": qj,
        # bool, not int — the column is BOOLEAN on Postgres (int 0/1 → insert
        # error → swallowed → zero rows written; SQLite is lenient so tests pass)
        "lc": bool(row.get("low_confidence")), "src": source, "ca": now,
    }
    try:
        # savepoint per row so one bad cell (e.g. a NaN/out-of-range value) rolls
        # back locally instead of aborting the whole write batch on Postgres.
        with conn.begin_nested():
            # delete-then-insert = portable upsert on the unique key (SQLite + PG)
            conn.execute(text(
                "DELETE FROM base_rate_cohorts WHERE cohort_key = :k AND metric = :m "
                "AND horizon_yrs = :h AND source = :src"
            ), {"k": params["k"], "m": params["m"], "h": params["h"], "src": source})
            conn.execute(text("""
                INSERT INTO base_rate_cohorts
                  (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
                   median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
                VALUES
                  (:k, :sector, :lvl, :m, :h, :n, :mean, :median, :sd, :r, :qj,
                   :lc, :src, :ca)
            """), params)
        return True
    except Exception as e:
        log.debug("_upsert_cell(%s,%s) failed: %s", row.get("cohort_key"), row.get("metric"), e)
        return False


def rebuild_base_rate_cohorts(symbols: list[str] | None = None,
                              horizons: tuple[int, ...] = _DEFAULT_HORIZONS,
                              region: str = "us",
                              max_symbols: int | None = None) -> dict:
    """Full recompute entry point (script / nightly job). Harvests forward-
    outcome observations across the universe, fits breakpoints, aggregates
    cohort cells at every fallback level, cross-checks vs the Mauboussin seed,
    and persists (+ seed rows). Flag-gated (XE_BASE_RATES_ENABLED). Returns
    {"ok": bool, ...}; never raises."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if symbols is None:
                symbols = _universe(conn, max_symbols)
            obs, cond = _harvest_observations(conn, symbols, horizons, region)
            if not obs:
                return {"ok": True, "symbols": len(symbols), "observations": 0,
                        "cohorts_written": 0, "reason": "no_observations"}
            bp = _fit_breakpoints(cond)
            rows = _aggregate(obs, bp)
            flagged = crosscheck_against_seed(rows)
            written = _persist_rows(conn, rows, SOURCE_XBRL, bp)
            seed_written = _persist_rows(conn, _seed_rows(), SOURCE_MAUBOUSSIN, None)
            conn.commit()
        return {"ok": True, "symbols": len(symbols), "observations": len(obs),
                "cohorts_written": written, "seed_rows": seed_written,
                "flagged_divergent": flagged, "horizons": list(horizons)}
    except Exception as e:
        log.exception("rebuild_base_rate_cohorts failed: %s", e)
        return {"ok": False, "error": str(e)}


# ===========================================================================
# As-of vintage snapshots (T3 — PIT backtest only; never on the live path)
# ===========================================================================

def vintage_source_tag(anchor_date: str) -> str:
    """The source tag for an as-of cohort snapshot: 'xbrl@YYYY-MM-DD'."""
    return VINTAGE_PREFIX + str(anchor_date)[:10]


def resolve_vintage_tag(conn, anchor_date: str) -> str | None:
    """The NEAREST as-of vintage tag at or before `anchor_date`, or None when
    no vintage snapshot <= anchor exists (→ the PIT caller falls back to the
    current cohorts and keeps base_rate_cohorts leak-marked, honestly).

    Selection: lexical max over the 'xbrl@YYYY-MM-DD' dates <= anchor (ISO
    dates compare correctly as strings). Savepoint-wrapped; never raises."""
    try:
        anchor = str(anchor_date)[:10]
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT DISTINCT source FROM base_rate_cohorts "
                "WHERE source LIKE :p"
            ), {"p": VINTAGE_PREFIX + "%"}).fetchall()
        best: str | None = None
        for (src,) in rows:
            d = str(src)[len(VINTAGE_PREFIX):]
            if len(d) == 10 and d <= anchor and (best is None or d > best):
                best = d
        return (VINTAGE_PREFIX + best) if best else None
    except Exception as e:
        log.debug("resolve_vintage_tag(%s) failed: %s", anchor_date, e)
        return None


def build_cohorts_asof(anchor_date: str, symbols: list[str] | None = None,
                       region: str = "us",
                       horizons: tuple[int, ...] = _DEFAULT_HORIZONS,
                       conn=None, max_symbols: int | None = None) -> dict:
    """Build + persist an AS-OF cohort snapshot: the full recompute restricted
    to facts filed <= `anchor_date` (and prices <= anchor), stored under
    source = 'xbrl@YYYY-MM-DD' in base_rate_cohorts (breakpoints meta row
    included, under the same vintage source).

    PIT-backtest substrate ONLY — it is never called on the live path and
    writes only vintage-tagged rows the live reads (source='xbrl' exact) can
    never see. Not gated behind XE_BASE_RATES_ENABLED (that flag governs the
    live nightly rebuild; an explicit PIT tool run must not depend on it).

    Idempotent: skips when the vintage tag already has rows. Universe is
    bounded by `max_symbols` (default: XE_BASE_RATE_MAX_SYMBOLS, 800 — the
    same cap the scheduler applies to the live rebuild).

    Caller-owned `conn` → the caller commits; own connection → commits here.
    Returns {"ok": bool, ...}; never raises."""
    tag = vintage_source_tag(anchor_date)
    own_conn = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own_conn = True
        except Exception as e:
            return {"ok": False, "error": f"no_engine: {e}", "source": tag}
    try:
        # idempotency — a vintage snapshot is immutable once written
        try:
            with conn.begin_nested():
                row = conn.execute(text(
                    "SELECT COUNT(*) FROM base_rate_cohorts WHERE source = :s"
                ), {"s": tag}).fetchone()
            existing = int(row[0] or 0) if row else 0
        except Exception:
            existing = 0
        if existing > 0:
            return {"ok": True, "skipped": True, "reason": "vintage_exists",
                    "source": tag, "rows": existing}

        if max_symbols is None:
            try:
                max_symbols = int(os.getenv("XE_BASE_RATE_MAX_SYMBOLS", "800"))
            except ValueError:
                max_symbols = 800
        if symbols is None:
            symbols = _universe(conn, max_symbols)
        anchor = str(anchor_date)[:10]
        obs, cond = _harvest_observations(conn, symbols, horizons, region,
                                          anchor_date=anchor)
        if not obs:
            return {"ok": True, "source": tag, "symbols": len(symbols),
                    "observations": 0, "cohorts_written": 0,
                    "reason": "no_observations"}
        bp = _fit_breakpoints(cond)
        rows = _aggregate(obs, bp)
        flagged = crosscheck_against_seed(rows)
        written = _persist_rows(conn, rows, tag, bp)
        if own_conn:
            conn.commit()
        return {"ok": True, "source": tag, "symbols": len(symbols),
                "observations": len(obs), "cohorts_written": written,
                "flagged_divergent": flagged, "horizons": list(horizons)}
    except Exception as e:
        log.exception("build_cohorts_asof(%s) failed: %s", anchor_date, e)
        return {"ok": False, "error": str(e), "source": tag}
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:
                pass


def _universe(conn, max_symbols: int | None) -> list[str]:
    """Symbols with FY revenue facts (survivorship-aware — delisted CIKs with
    ingested facts are included)."""
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM company_facts WHERE fp = 'FY' "
            "AND value IS NOT NULL ORDER BY symbol"
        )).fetchall()
        syms = [str(r[0]).upper() for r in rows if r[0]]
        if max_symbols and len(syms) > max_symbols:
            log.warning(
                "base_rate _universe: capping %d symbols to %d — cohorts will "
                "under-cover; raise XE_BASE_RATE_MAX_SYMBOLS or run the populate "
                "script on the worker VM", len(syms), max_symbols)
            syms = syms[:max_symbols]
        return syms
    except Exception as e:
        log.warning("_universe failed: %s", e)
        return []


def load_breakpoints(conn=None, vintage: str | None = None) -> dict | None:
    """Public helper for the inversion: the stored global breakpoints.

    `vintage` (T3, PIT path only) selects an as-of snapshot's breakpoints
    ('xbrl@YYYY-MM-DD'). None (the live default) reads the current 'xbrl'
    meta row exactly as before."""
    own = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own = True
        except Exception:
            return None
    try:
        return _load_breakpoints(conn, vintage or SOURCE_XBRL)
    finally:
        if own:
            try:
                conn.close()
            except Exception:
                pass
