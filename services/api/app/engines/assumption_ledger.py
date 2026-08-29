"""What each valuation forecast, marked against what the business actually did.

A DCF returns a present value. It predicts no price on a date, so scoring it
against price at any horizon is a category error rather than a poor result —
which is most of why the DCF read worst in production (MAPE 0.544) while the
sell-side price target read best (0.261): the PT is the only method whose output
IS the quantity being measured.

What a DCF genuinely claims is a forecast about the business — revenue
compounding at some rate, a margin at year five. That is checkable against
realised fundamentals with no reference to price, and it is the only fair basis
for saying whether the analysis was right.

It also separates the two things that get conflated when a name runs away from
its valuation: whether our forecasts were accurate, and whether the multiple
re-rated. A run whose growth and margin calls landed while price went elsewhere
was not wrong about the business, and this ledger is what lets us say so with a
number instead of offering it as an excuse.

Engine pattern: every entry point returns `{"ok": bool, ...}` and never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ASSUMPTION_LEDGER_ENABLED = os.getenv(
    "ASSUMPTION_LEDGER_ENABLED", "1").lower() in ("1", "true", "yes")

# When a forecast becomes checkable is a property of its BASE PERIOD, not of
# when we happened to publish it. A June-2026 run built on FY2025 (period ending
# 2025-06-30) needs FY2026 filed to read one year of realised growth — available
# around September 2026. Gating on `run_ts + 455 days` instead put that same row
# out of reach until August 2027, because it measured the wait from the wrong
# anchor and then waited a second time.
#
# So: a forecast is resolvable for N years once base_period_end + N years + the
# filing lag has passed. The lag covers the gap between a fiscal period closing
# and the 10-K landing in company_facts.
_FILING_LAG_DAYS = int(os.getenv("ASSUMPTION_FILING_LAG_DAYS", "120"))

_SCENARIOS = ("base", "bull", "bear")


def _f(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _i(v: Any) -> int | None:
    f = _f(v)
    return int(f) if f is not None else None


# ---------------------------------------------------------------------------
# Write — at publish time
# ---------------------------------------------------------------------------

def _baseline(conn, symbol: str, anchor_date: str | None = None) -> dict:
    """Where the forecast started: latest revenue, margin, and the period they
    belong to. `_extract_historical` gives the first two but not the period end,
    and without a period end nothing can be resolved later — "growth since we
    said it" needs to know when we said it, in fiscal terms rather than wall
    clock, because that is the axis the actuals arrive on.
    """
    out: dict[str, Any] = {}
    try:
        from .forward_model import _extract_historical
        # `anchor_date` restricts to filings visible on that date. It matters
        # only for backfill: recording a 2026-06 forecast against today's
        # fundamentals would credit it with a starting point it never saw.
        h = _extract_historical(symbol, conn, anchor_date=anchor_date) or {}
        out.update({k: h.get(k) for k in
                    ("latest_revenue", "ebitda_margin_latest", "ebitda_margin_avg")})
        rev = _revenue_series(conn, symbol, anchor_date=anchor_date)
        if rev:
            out["latest_period_end"] = max(str(pe)[:10] for pe, _ in rev)
    except Exception as e:
        log.debug("assumption_ledger: baseline unavailable for %s: %s", symbol, e)
    return out


def _frontier_context(conn, symbol: str, region: str = "us",
                      anchor_date: str | None = None) -> dict:
    """The price-consistent range for one symbol, computed ONCE per run.

    Also carries the reachability percentile -- how unusual the path the price
    requires is against the cohort's realised outcomes. That percentile is what
    licenses an off-frontier call (design v1.1 section 2.4a: if the price needs
    p95+, disagreement is close to the default reading; if it needs p50, the
    disagreement carries the burden), and R4 scores whether the licensing holds.
    It comes from the inversion, not from the kernel, so it is fetched here
    rather than left NULL -- a column that is always empty is worse than absent,
    because it reads as measured-and-nothing-there.

    Returns {} when the name does not invert or has no frontier at the anchor
    (~28 of 94 replayed runs). Never raises.
    """
    try:
        from ..evals.assumption_formation import build_pit_kernel
        from .expectations.implied_frontier import implied_frontier
        from .expectations.expectations_inversion import invert_expectations, kernel_id

        sym = symbol.upper()
        k = build_pit_kernel(sym, conn, anchor_date or _today(),
                             region=region, apply_fix=True)
        if not k:
            return {}
        fr = implied_frontier(k, point_cagr=k.get("implied_5y_cagr"))
        if not fr:
            return {}
        rng = fr.get("cagr_range") or []
        if len(rng) != 2 or rng[0] is None or rng[1] is None:
            return {}

        pctile = sector = None
        try:
            inv = invert_expectations(sym, region=region, conn=conn,
                                      anchor_date=anchor_date, apply_fix=True)
            if inv.get("ok") and inv.get("invertible"):
                pctile = inv.get("growth_durability_pct")
                sector = inv.get("sector")
        except Exception:
            pass

        return {"lo": float(rng[0]), "hi": float(rng[1]),
                "kernel_id": kernel_id(sector),
                "required_growth_pctile": pctile}
    except Exception as e:
        log.debug("_frontier_context(%s) skipped: %s", symbol, e)
        return {}


def _position_in(ctx: dict, growth: float | None) -> dict:
    """Where one growth rate sits in a range already computed by
    `_frontier_context`. An off-frontier rate is not an error -- it is the
    analyst disagreeing with the price -- but it only becomes scoreable if the
    position is recorded AT publication: the frontier moves with spot and, far
    more, with kernel configuration, so recomputing it at resolution would
    answer a different question."""
    if not ctx or growth is None:
        return {}
    lo, hi = ctx["lo"], ctx["hi"]
    span = hi - lo
    inside = lo <= growth <= hi
    dist = 0.0 if inside else (lo - growth if growth < lo else growth - hi)
    return {
        "frontier_position": "on_frontier" if inside else "off_frontier",
        "frontier_cagr_lo": lo,
        "frontier_cagr_hi": hi,
        "distance_outside_pp": round(dist * 100.0, 4),
        "distance_frac_of_span": round(dist / span, 6) if span > 0 else None,
        "kernel_id": ctx.get("kernel_id"),
        "required_growth_pctile": ctx.get("required_growth_pctile"),
    }


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def record_prior_only_baseline(
    symbol: str,
    run_ts: str,
    model_version: str = "lead_analyst:v1",
    region: str = "us",
    conn: Any = None,
    anchor_date: str | None = None,
) -> dict:
    """Write the price's own base-rate answer as a fourth ledger row.

    This is the naive seat R2 scores the authored point against. It is NOT a
    pure cohort forecast -- it is the least-unusual path that still reproduces
    today's price, which is precisely what we would publish with no judgment
    applied, and therefore the right thing for judgment to have to beat.

    Written as `scenario='prior_only'`; the resolver groups by scenario without
    filtering, so it resolves and scores with no further wiring.
    """
    if not ASSUMPTION_LEDGER_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True
        from .expectations.expectations_inversion import invert_expectations
        inv = invert_expectations(symbol.upper(), region=region, conn=conn,
                                  anchor_date=anchor_date, apply_fix=True)
        if not inv.get("ok") or not inv.get("invertible"):
            return {"ok": True, "written": 0,
                    "reason": inv.get("reason") or "not_invertible"}
        imp = inv.get("implied") or {}
        growth = _f(imp.get("implied_5y_cagr"))
        margin = _f(imp.get("terminal_margin"))
        if growth is None and margin is None:
            return {"ok": True, "written": 0, "reason": "no_drivers"}

        h = _baseline(conn, symbol, anchor_date=anchor_date)
        pos = _position_in(_frontier_context(conn, symbol, region, anchor_date), growth)
        try:
            conn.execute(text("""
                INSERT INTO forecast_assumptions
                    (symbol, region, run_ts, model_version, scenario,
                     growth_cagr, margin_y5, base_revenue, base_margin,
                     base_period_end, frontier_position, frontier_cagr_lo,
                     frontier_cagr_hi, distance_outside_pp, distance_frac_of_span,
                     kernel_id, required_growth_pctile)
                VALUES
                    (:sym, :reg, :ts, :mv, 'prior_only',
                     :g, :m, :brev, :bmar, :bpe, :fp, :flo, :fhi, :dpp, :dfs,
                     :kid, :pct)
            """), {
                "sym": symbol.upper(), "reg": region, "ts": run_ts,
                "mv": model_version, "g": growth, "m": margin,
                "brev": _f(h.get("latest_revenue")),
                "bmar": _f(h.get("ebitda_margin_latest")) or _f(h.get("ebitda_margin_avg")),
                "bpe": str(h.get("latest_period_end")) if h.get("latest_period_end") else None,
                "fp": pos.get("frontier_position"),
                "flo": pos.get("frontier_cagr_lo"), "fhi": pos.get("frontier_cagr_hi"),
                "dpp": pos.get("distance_outside_pp"),
                "dfs": pos.get("distance_frac_of_span"),
                "kid": pos.get("kernel_id"), "pct": pos.get("required_growth_pctile"),
            })
            conn.commit()
        except Exception as e:
            log.debug("record_prior_only_baseline(%s): %s", symbol, e)
            return {"ok": True, "written": 0, "reason": "duplicate_or_conflict"}
        return {"ok": True, "written": 1, "growth_cagr": growth,
                "position": pos.get("frontier_position")}
    except Exception as e:
        log.warning("record_prior_only_baseline(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def record_forecast_assumptions(
    symbol: str,
    run_ts: str,
    per_scenario_assumptions: dict | None,
    historical: dict | None = None,
    model_version: str = "lead_analyst:v1",
    region: str = "us",
    conn: Any = None,
    anchor_date: str | None = None,
) -> dict:
    """Persist what this run forecast, per scenario.

    `historical` supplies the starting point. Without it the row is still
    written — a forecast we cannot resolve is better recorded than lost — but
    `base_revenue` stays NULL and the resolver will skip it, so the caller
    should pass it whenever the DCF had it.
    """
    if not ASSUMPTION_LEDGER_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not per_scenario_assumptions:
        return {"ok": True, "written": 0, "reason": "no_assumptions"}

    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True

        # Fetch our own baseline rather than having it threaded through the
        # caller: `run_lead_analyst` has no historical dict in scope (the DCF's
        # lives inside the tool handlers), and self-fetching also lets a
        # backfill script reuse this without reconstructing a run.
        h = historical or _baseline(conn, symbol, anchor_date=anchor_date)
        base_revenue = _f(h.get("latest_revenue"))
        base_margin = _f(h.get("ebitda_margin_latest")) or _f(h.get("ebitda_margin_avg"))
        base_period_end = h.get("latest_period_end")

        # One frontier per run, not one per scenario: all three are judged
        # against the same price.
        fctx = _frontier_context(conn, symbol, region, anchor_date)

        written = 0
        for scenario in _SCENARIOS:
            a = per_scenario_assumptions.get(scenario)
            if not isinstance(a, dict):
                continue
            growth = _f(a.get("growth_cagr"))
            margin = _f(a.get("margin_y5"))
            if growth is None and margin is None:
                # Nothing forecastable — do not write a row that can never
                # be scored, it would only dilute the denominator.
                continue
            try:
                # Where this rate sits against the price-consistent range, at
                # publication. Phase 2.1: 63% inside, 37% outside and structured.
                # Recomputing at resolution would use a different price and a
                # different kernel, so it has to be stamped here or not at all.
                pos = _position_in(fctx, growth)
                conn.execute(text("""
                    INSERT INTO forecast_assumptions
                        (symbol, region, run_ts, model_version, scenario,
                         growth_cagr, margin_y5, terminal_growth, wacc_premium_bps,
                         base_revenue, base_margin, base_period_end,
                         frontier_position, frontier_cagr_lo, frontier_cagr_hi,
                         distance_outside_pp, distance_frac_of_span, kernel_id,
                         required_growth_pctile)
                    VALUES
                        (:sym, :reg, :ts, :mv, :scen,
                         :g, :m, :tg, :wp, :brev, :bmar, :bpe,
                         :fp, :flo, :fhi, :dpp, :dfs, :kid, :pct)
                """), {
                    "sym": symbol.upper(), "reg": region, "ts": run_ts,
                    "mv": model_version, "scen": scenario,
                    "g": growth, "m": margin,
                    "tg": _f(a.get("terminal_growth")),
                    "wp": _i(a.get("wacc_risk_premium_bps")),
                    "brev": base_revenue, "bmar": base_margin,
                    "bpe": str(base_period_end) if base_period_end else None,
                    "fp": pos.get("frontier_position"),
                    "flo": pos.get("frontier_cagr_lo"),
                    "fhi": pos.get("frontier_cagr_hi"),
                    "dpp": pos.get("distance_outside_pp"),
                    "dfs": pos.get("distance_frac_of_span"),
                    "kid": pos.get("kernel_id"),
                    "pct": pos.get("required_growth_pctile"),
                })
                written += 1
            except Exception as e:
                # A duplicate (same symbol+run+scenario) is a re-persist of the
                # same run, not an error worth failing the caller over.
                log.debug("assumption_ledger(%s/%s): %s", symbol, scenario, e)
        if written:
            conn.commit()
        return {"ok": True, "written": written}
    except Exception as e:
        log.warning("record_forecast_assumptions(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Resolve — once the fiscal years have closed
# ---------------------------------------------------------------------------

def _revenue_series(conn, symbol: str, anchor_date: str | None = None) -> list[tuple[str, float]]:
    """Revenue history from whichever concept actually carries the newest data.

    `_fetch_concept` is FIRST-MATCH-WINS across the concept list: it returns the
    first tag with any rows and never looks at the rest. For CMCSA that is
    `Revenues`, whose newest FY is 2023-12-31, while
    `RevenueFromContractWithCustomerExcludingAssessedTax` runs to 2025-12-31.
    A resolver reading the first match would conclude the actuals do not exist
    and mark nothing, for two years.

    Deliberately local rather than a change to `_fetch_concept`: that function
    feeds every DCF in the forward model, and changing which series a valuation
    reads is a far bigger decision than fixing a scorer. Flagged separately.
    """
    from .forward_model import _CONCEPT_MAP, _fetch_concept
    best: list[tuple[str, float]] = []
    best_newest = ""
    for concept in _CONCEPT_MAP["revenue"]:
        try:
            rows = _fetch_concept(symbol, conn, [concept], limit=8, anchor_date=anchor_date)
        except Exception:
            continue
        if not rows:
            continue
        newest = max(str(pe)[:10] for pe, _ in rows)
        if newest > best_newest:
            best, best_newest = rows, newest
    return best


def _realised(conn, symbol: str, since_period_end: str | None, years: int) -> tuple[float | None, float | None]:
    """Annualised revenue growth and latest margin, `years` after the forecast.

    Reads the same concepts the forecast was built from, so the comparison is
    like for like — a differently-sourced actual would not be a fair mark.
    """
    rev = _revenue_series(conn, symbol)
    if not rev or since_period_end is None:
        return None, None

    start = next((v for (pe, v) in rev if str(pe)[:10] <= str(since_period_end)[:10]), None)
    if not start or start <= 0:
        return None, None
    # Newest period at least `years` on from the forecast's base period.
    try:
        base_dt = datetime.strptime(str(since_period_end)[:10], "%Y-%m-%d")
    except ValueError:
        return None, None
    target = (base_dt + timedelta(days=365 * years)).strftime("%Y-%m-%d")
    later = [(pe, v) for (pe, v) in rev if str(pe)[:10] >= target and v and v > 0]
    if not later:
        return None, None
    end_pe, end_val = sorted(later, key=lambda r: str(r[0]))[0]
    try:
        elapsed = (datetime.strptime(str(end_pe)[:10], "%Y-%m-%d") - base_dt).days / 365.25
    except ValueError:
        return None, None
    if elapsed <= 0:
        return None, None
    cagr = (end_val / start) ** (1.0 / elapsed) - 1.0

    margin = None
    try:
        from .forward_model import _CONCEPT_MAP, _fetch_concept
        oi = _fetch_concept(symbol, conn, _CONCEPT_MAP["operating_income"], limit=8)
        oi_at = dict((str(pe)[:10], v) for pe, v in oi).get(str(end_pe)[:10])
        if oi_at is not None and end_val:
            margin = oi_at / end_val
    except Exception as e:
        # Was a bare `except: pass`, which is how this went unnoticed: swapping
        # the revenue read to `_revenue_series` removed the import these two
        # names came from, and the resulting NameError was swallowed. Every
        # growth figure resolved and every margin came back null, silently.
        log.warning(
            "assumption_ledger: margin unresolved for %s at %s: %s",
            symbol, end_pe, e,
        )
    return cagr, margin


def resolve_forecast_assumptions(region: str = "us", limit: int = 500) -> dict:
    """Fill realised growth/margin for forecasts old enough to be checkable."""
    if not ASSUMPTION_LEDGER_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    # A 1-year read needs base_period_end + 1y + filing lag to have passed.
    latest_base = (datetime.now(timezone.utc)
                   - timedelta(days=365 + _FILING_LAG_DAYS)).strftime("%Y-%m-%d")
    updated = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, symbol, run_ts, base_period_end
                FROM forecast_assumptions
                WHERE region = :reg AND base_period_end IS NOT NULL
                  AND base_period_end <= :latest_base
                  AND (realised_growth_1y IS NULL OR realised_growth_3y IS NULL)
                ORDER BY run_ts
                LIMIT :lim
            """), {"reg": region, "latest_base": latest_base, "lim": limit}).fetchall()

            for rid, symbol, _run_ts, base_pe in rows:
                vals: dict[str, Any] = {"id": rid}
                sets = []
                for yrs in (1, 2, 3):
                    g, m = _realised(conn, symbol, base_pe, yrs)
                    if g is not None:
                        sets.append(f"realised_growth_{yrs}y = :g{yrs}")
                        vals[f"g{yrs}"] = g
                    if m is not None:
                        sets.append(f"realised_margin_{yrs}y = :m{yrs}")
                        vals[f"m{yrs}"] = m
                if not sets:
                    continue
                sets.append("resolved_at = :now")
                vals["now"] = datetime.now(timezone.utc).isoformat()
                conn.execute(text(
                    f"UPDATE forecast_assumptions SET {', '.join(sets)} WHERE id = :id"
                ), vals)
                updated += 1
            if updated:
                conn.commit()
        return {"ok": True, "candidates": len(rows), "updated": updated}
    except Exception as e:
        log.warning("resolve_forecast_assumptions failed: %s", e)
        return {"ok": False, "error": str(e)}


# Which forecasts are checkable at which elapsed horizon.
#
# `growth_cagr` is a RATE — "compounds at x% a year" — so realised compounding
# over any elapsed span is a fair mark on it, including one year.
#
# `margin_y5` is a LEVEL AT YEAR FIVE. Differencing it against a year-one actual
# is a horizon mismatch, and it produced a spurious -11.85pp "margin bias" in the
# first read of this ledger: CMCSA was forecast to reach a 31% margin BY year
# five and marked against the 18.8% it posted after one. That is not a miss, and
# reporting it as one would be the same category error this ledger exists to
# remove from price scoring.
_FIELD_CHECKABLE_AT_YEARS = {"growth_cagr": (1, 2, 3, 5), "margin_y5": (5,)}


def forecast_accuracy(region: str = "us", min_sample: int = 5) -> dict:
    """Per-scenario forecast accuracy, each field at a horizon it can be marked at.

    Reports the sample beside every figure and refuses to publish a mean below
    `min_sample`. A number a forecast has not earned is the thing this ledger
    exists to replace.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT scenario,
                       count(*) AS n,
                       avg(abs(realised_growth_1y - growth_cagr)) AS mae_growth_1y,
                       avg(realised_growth_1y - growth_cagr) AS bias_growth_1y
                FROM forecast_assumptions
                WHERE region = :reg AND realised_growth_1y IS NOT NULL
                GROUP BY scenario
            """), {"reg": region}).fetchall()
        out = {}
        for scen, n, mg, bg in rows:
            if n < min_sample:
                out[scen] = {"n": int(n), "sufficient_sample": False,
                             "note": "not yet measured"}
                continue
            out[scen] = {
                "n": int(n),
                "sufficient_sample": True,
                # Absolute error says how close; SIGNED bias says which way we
                # lean, which is the one that tells us what to fix.
                "mae_growth_1y": round(float(mg), 4) if mg is not None else None,
                "bias_growth_1y": round(float(bg), 4) if bg is not None else None,
                "margin": {
                    "checkable": False,
                    "note": "margin_y5 is a year-5 level; it cannot be marked "
                            "against a year-1 actual",
                    "checkable_from_year": 5,
                },
            }
        return {"ok": True, "by_scenario": out,
                "fields_checkable_at": _FIELD_CHECKABLE_AT_YEARS}
    except Exception as e:
        log.warning("forecast_accuracy failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_authored_position(symbol: str, region: str = "us", *,
                            scenario: str = "base", conn: Any = None) -> dict | None:
    """Where the analyst's authored case sits relative to the price-consistent
    frontier, as recorded AT PUBLICATION.

    Read side of `_position_in`. The position is deliberately not recomputed
    here: the frontier moves with spot and, far more, with kernel configuration,
    so recomputing at read time would answer a different question than the one
    the run actually authored.

    Returns None when the latest runs pre-date position recording, which is the
    normal state for any symbol not re-analysed since the columns landed — an
    absence to surface honestly, not a zero to render.

    Never raises.
    """
    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True
        row = conn.execute(text("""
            SELECT run_ts, growth_cagr, margin_y5, frontier_position,
                   frontier_cagr_lo, frontier_cagr_hi, distance_outside_pp,
                   distance_frac_of_span, kernel_id, required_growth_pctile
            FROM forecast_assumptions
            WHERE symbol = :s AND region = :r AND scenario = :sc
              AND frontier_position IS NOT NULL
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"s": symbol.strip().upper(), "r": region, "sc": scenario}).fetchone()
        if not row:
            return None
        m = row._mapping
        return {
            "scenario": scenario,
            "as_of": str(m["run_ts"])[:10],
            "authored_growth_cagr": _f(m["growth_cagr"]),
            "authored_margin_y5": _f(m["margin_y5"]),
            "frontier_position": m["frontier_position"],
            "frontier_cagr_lo": _f(m["frontier_cagr_lo"]),
            "frontier_cagr_hi": _f(m["frontier_cagr_hi"]),
            "distance_outside_pp": _f(m["distance_outside_pp"]),
            "distance_frac_of_span": _f(m["distance_frac_of_span"]),
            "kernel_id": m["kernel_id"],
            "required_growth_pctile": _f(m["required_growth_pctile"]),
        }
    except Exception as e:
        log.debug("fetch_authored_position(%s) failed: %s", symbol, e)
        return None
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
