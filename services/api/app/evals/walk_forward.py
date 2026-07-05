"""Walk-forward backtest harness for the Expectations Engine — calibration +
baseline core.

This is the measurement upgrade that replaces eyeballed hit-rate/coverage on a
handful of anchors with proper out-of-sample scoring, so factors are FALSIFIABLE
rather than overfit-prone. It:

  1. draws the engine forecast for each (symbol, anchor) from the EXISTING PIT
     harness (`pit_backtest.run_engine_pit`) — never re-implements the engine;
  2. scores it in PRICE space with the proper-scoring primitives in
     `backtest_scoring` (CRPS, pinball, interval score, coverage, direction, bias);
  3. splits records into a TRAIN fold (anchors < split_date, inspect-only) and a
     TEST fold (anchors >= split_date, the held-out score we report);
  4. scores AS-OF baselines on the SAME records (naive / momentum / consensus /
     analyst-panel) with strict no-leakage discipline — a baseline that has no
     as-of vintage for a record is SKIPPED for that record (never leaks current
     data), and every baseline reports its own coverage count.

The index-relative PORTFOLIO diagnostic is a DELIBERATE separate follow-up and is
NOT built here.

Everything is pure/guarded/never-raises: a per-record failure is skipped and
counted, and the top-level call always returns a structured report dict.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import backtest_scoring as bs
from .pit_backtest import run_engine_pit, _price_at_or_before

log = logging.getLogger(__name__)

_HORIZON_DAYS_DEFAULT = 365
_SPLIT_DATE_DEFAULT = "2016-01-01"

# The Gneiting-Raftery interval score alpha for the p10..p90 (80%) band.
_INTERVAL_ALPHA = 0.2


# ---------------------------------------------------------------------------
# Small helpers (DB reads are PIT — all bounded at or before the anchor)
# ---------------------------------------------------------------------------
def _mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs)) if xs else None


def _rate(bools: list[bool]) -> float | None:
    bools = [b for b in bools if b is not None]
    return (sum(1 for b in bools if b) / len(bools)) if bools else None


def _trailing_12m_return(conn, symbol: str, anchor_date: str,
                         region: str = "us") -> float | None:
    """Trailing 12-month price return BEFORE the anchor (PIT clean — both legs
    dated <= anchor). Used by the momentum baseline. None if either leg missing."""
    p_now = _price_at_or_before(conn, symbol, anchor_date)
    if p_now is None or p_now <= 0:
        return None
    try:
        anchor_dt = datetime.fromisoformat(anchor_date)
    except ValueError:
        return None
    year_ago = (anchor_dt - timedelta(days=365)).strftime("%Y-%m-%d")
    p_then = _price_at_or_before(conn, symbol, year_ago)
    if p_then is None or p_then <= 0:
        return None
    return p_now / p_then - 1.0


def _consensus_target_asof(conn, symbol: str, anchor_date: str,
                           region: str = "us") -> float | None:
    """As-of 12m sell-side consensus target price with run_ts <= anchor. Returns
    None when no VINTAGE exists for that anchor — i.e. we do NOT leak the current
    target onto a past anchor. Prefers sell_side_ratings.target_mean; falls back
    to analyst_rankings.target_range midpoint if present."""
    try:
        row = conn.execute(text("""
            SELECT target_mean FROM sell_side_ratings
            WHERE symbol = :sym AND run_ts <= :anchor
              AND target_mean IS NOT NULL AND target_mean > 0
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if row and row[0]:
            v = float(row[0])
            if 0 < v < 1e6:
                return v
    except Exception as e:
        log.debug("_consensus_target_asof(%s @ %s) failed: %s", symbol, anchor_date, e)
    return None


def _analyst_panel_asof(conn, symbol: str, anchor_date: str,
                        region: str = "us") -> list[float] | None:
    """Best-effort as-of set of analyst price-target points for the anchor. There
    is no per-analyst target table, so we proxy the cross-sectional panel from the
    dated aggregate (target_low / target_mean / target_high) of the most recent
    sell_side_ratings row with run_ts <= anchor. Returns the distinct positive
    points, or None if no as-of vintage. NEVER uses a current-vintage target on a
    past anchor (bounded by run_ts <= anchor)."""
    try:
        row = conn.execute(text("""
            SELECT target_low, target_mean, target_high
            FROM sell_side_ratings
            WHERE symbol = :sym AND run_ts <= :anchor
              AND target_mean IS NOT NULL AND target_mean > 0
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if not row:
            return None
        pts: list[float] = []
        for v in (row[0], row[1], row[2]):
            if v is None:
                continue
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if 0 < fv < 1e6:
                pts.append(fv)
        pts = sorted(set(pts))
        return pts if len(pts) >= 2 else None
    except Exception as e:
        log.debug("_analyst_panel_asof(%s @ %s) failed: %s", symbol, anchor_date, e)
        return None


def _regime_label(conn, anchor_date: str, region: str = "us") -> str | None:
    """Best-effort regime label as-of the anchor (skip silently if unavailable)."""
    try:
        from ..engines.expectations.sector_conditioner import _regime_as_of
        anchor_dt = datetime.fromisoformat(anchor_date).replace(tzinfo=timezone.utc)
        return _regime_as_of(conn, anchor_dt, region)
    except Exception as e:
        log.debug("_regime_label(%s) unavailable: %s", anchor_date, e)
        return None


# ---------------------------------------------------------------------------
# Per-record scoring
# ---------------------------------------------------------------------------
def _score_engine_record(rec: dict) -> dict:
    """Score one collected record in PRICE space. rec carries absolute-price
    quantiles, the anchor spot, and the realized return. Returns a dict of
    per-record engine metrics (None where inputs are missing)."""
    spot = rec["spot"]
    realized_return = rec["realized_return"]
    quantiles = rec["quantiles"]        # ABSOLUTE price levels
    median = rec.get("median")

    realized_price = spot * (1.0 + realized_return) if (
        spot is not None and realized_return is not None) else None

    p10 = quantiles.get("p10")
    p90 = quantiles.get("p90")

    return {
        "crps": bs.crps_numeric(quantiles, realized_price),
        "pinball": bs.avg_pinball(quantiles, realized_price),
        "coverage_hit": bs.coverage_hit(p10, p90, realized_price),
        "interval_score": bs.interval_score(p10, p90, realized_price,
                                             alpha=_INTERVAL_ALPHA),
        "directional_hit": bs.directional_hit(median, spot, realized_return),
        "signed_error_pct": bs.signed_error_pct(median, spot, realized_return),
    }


def _fold_engine_summary(scored: list[dict]) -> dict:
    """Aggregate per-record engine metrics into a fold summary."""
    return {
        "n": len(scored),
        "crps_mean": _mean([s["crps"] for s in scored]),
        "pinball_mean": _mean([s["pinball"] for s in scored]),
        "coverage": _rate([s["coverage_hit"] for s in scored]),
        "interval_score_mean": _mean([s["interval_score"] for s in scored]),
        "dir_hit": _rate([s["directional_hit"] for s in scored]),
        # bias in percentage POINTS (mean signed error, positive = over-optimistic)
        "bias_pp": (lambda m: round(m * 100.0, 3) if m is not None else None)(
            _mean([s["signed_error_pct"] for s in scored])),
    }


def _fold_baseline_summary(records: list[dict]) -> dict:
    """Score the AS-OF baselines on the same fold's records. Each baseline is
    strictly as-of (no current-data leakage); a record without an as-of vintage is
    skipped for that baseline and NOT counted in its coverage."""
    # naive / random-walk: implied return 0 (predicted median = spot).
    naive_dir, naive_bias = [], []
    # momentum: trailing 12m return as implied return.
    mom_dir, mom_bias, mom_cov = [], [], 0
    # consensus target: as-of 12m target -> implied return.
    con_dir, con_bias, con_cov = [], [], 0
    # analyst panel: engine's percentile within the as-of |signed error| set.
    panel_percentiles, panel_cov = [], 0

    for rec in records:
        spot = rec["spot"]
        rr = rec["realized_return"]
        median = rec.get("median")
        if spot is None or rr is None or spot <= 0:
            continue

        # --- naive (predicted median == spot -> implied 0%) ---
        naive_dir.append(bs.directional_hit(spot, spot, rr))
        naive_bias.append(bs.signed_error_pct(spot, spot, rr))

        # --- momentum ---
        trailing = rec.get("_trailing_12m")
        if trailing is not None:
            mom_median = spot * (1.0 + trailing)
            mom_dir.append(bs.directional_hit(mom_median, spot, rr))
            mom_bias.append(bs.signed_error_pct(mom_median, spot, rr))
            mom_cov += 1

        # --- consensus target (as-of) ---
        con_target = rec.get("_consensus_target")
        if con_target is not None and con_target > 0:
            con_dir.append(bs.directional_hit(con_target, spot, rr))
            con_bias.append(bs.signed_error_pct(con_target, spot, rr))
            con_cov += 1

        # --- analyst panel percentile ---
        panel = rec.get("_analyst_panel")
        if panel and median is not None:
            # each analyst target -> implied return -> |signed error| vs realized
            errs = []
            for tgt in panel:
                if tgt is None or tgt <= 0:
                    continue
                se = bs.signed_error_pct(tgt, spot, rr)
                if se is not None:
                    errs.append(abs(se))
            eng_se = bs.signed_error_pct(median, spot, rr)
            if errs and eng_se is not None:
                eng_abs = abs(eng_se)
                # percentile = fraction of analysts the engine is AT LEAST as good
                # as (lower |error| == better). 100 = engine beats all analysts.
                better_or_equal = sum(1 for e in errs if eng_abs <= e)
                panel_percentiles.append(100.0 * better_or_equal / len(errs))
                panel_cov += 1

    return {
        "naive": {
            "dir_hit": _rate(naive_dir),
            "bias_pp": (lambda m: round(m * 100.0, 3) if m is not None else None)(
                _mean(naive_bias)),
            "coverage_n": len(naive_dir),
        },
        "momentum": {
            "dir_hit": _rate(mom_dir),
            "bias_pp": (lambda m: round(m * 100.0, 3) if m is not None else None)(
                _mean(mom_bias)),
            "coverage_n": mom_cov,
        },
        "consensus": {
            "dir_hit": _rate(con_dir),
            "bias_pp": (lambda m: round(m * 100.0, 3) if m is not None else None)(
                _mean(con_bias)),
            "coverage_n": con_cov,
        },
        "analyst_panel": {
            "engine_percentile": _mean(panel_percentiles),
            "coverage_n": panel_cov,
        },
    }


def _fold_report(records: list[dict]) -> dict:
    scored = [_score_engine_record(r) for r in records]
    return {
        "n": len(records),
        "engine": _fold_engine_summary(scored),
        "baselines": _fold_baseline_summary(records),
    }


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def run_walk_forward(universe: list[str], anchors: list[str], region: str = "us",
                     horizon_days: int = _HORIZON_DAYS_DEFAULT,
                     split_date: str = _SPLIT_DATE_DEFAULT,
                     conn=None,
                     pre_registration: dict | None = None) -> dict:
    """Run the walk-forward backtest over (universe x anchors).

    For each (symbol, anchor) draw the engine forecast from run_engine_pit and
    keep it only when it is ok & invertible & NOT abstained & has a realized 365d
    return & the fair_value carries >= 2 quantile points. Score in price space,
    split into train (anchor < split_date, inspect-only) and test (anchor >=
    split_date, reported), bucket by regime best-effort, and score the as-of
    baselines on the same records.

    Never raises: per-record errors are skipped and counted in `n_skipped`.
    Returns the structured report.
    """
    owns = conn is None
    if owns:
        conn = get_engine().connect()

    records: list[dict] = []
    n_attempted = 0
    n_skipped = 0
    skip_reasons: dict[str, int] = {}

    def _skip(reason: str) -> None:
        nonlocal n_skipped
        n_skipped += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    try:
        for symbol in universe:
            sym = (symbol or "").strip().upper()
            if not sym:
                continue
            for anchor in anchors:
                n_attempted += 1
                try:
                    fc = run_engine_pit(sym, anchor, region=region, conn=conn,
                                        run_llm=False)
                except Exception as e:
                    log.debug("run_engine_pit(%s @ %s) raised: %s", sym, anchor, e)
                    _skip("engine_raised")
                    continue

                if not fc or not fc.get("ok"):
                    _skip("engine_not_ok")
                    continue
                if not fc.get("invertible"):
                    _skip("not_invertible")
                    continue
                if fc.get("abstained"):
                    _skip("abstained")
                    continue

                realized_return = fc.get(f"realized_{horizon_days}d_return")
                if realized_return is None:
                    _skip("no_realized")
                    continue

                spot = fc.get("spot_at_anchor")
                if spot is None or spot <= 0:
                    _skip("no_spot")
                    continue

                fv = fc.get("fair_value") or {}
                quantiles = {k: fv.get(k) for k in ("p10", "p25", "p50", "p75", "p90")
                             if fv.get(k) is not None}
                # need >= 2 distinct quantile points for distributional scoring
                distinct_vals = {round(float(v), 12) for v in quantiles.values()}
                if len(distinct_vals) < 2:
                    _skip("degenerate_quantiles")
                    continue

                median = quantiles.get("p50")

                rec = {
                    "symbol": sym,
                    "anchor": anchor,
                    "spot": float(spot),
                    "realized_return": float(realized_return),
                    "quantiles": quantiles,
                    "median": median,
                    "regime": _regime_label(conn, anchor, region),
                    # AS-OF baseline inputs (each None-safe / vintage-gated)
                    "_trailing_12m": _trailing_12m_return(conn, sym, anchor, region),
                    "_consensus_target": _consensus_target_asof(conn, sym, anchor, region),
                    "_analyst_panel": _analyst_panel_asof(conn, sym, anchor, region),
                }
                records.append(rec)
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    # --- fold split by anchor date ---
    train = [r for r in records if r["anchor"] < split_date]
    test = [r for r in records if r["anchor"] >= split_date]

    # --- regime buckets (over all records; best-effort) ---
    by_regime: dict[str, dict] = {}
    regimes = sorted({r["regime"] for r in records if r.get("regime")})
    for reg in regimes:
        reg_recs = [r for r in records if r.get("regime") == reg]
        by_regime[reg] = _fold_report(reg_recs)

    pre_reg = dict(pre_registration or {})
    pre_reg.setdefault("hypothesis", None)
    pre_reg.setdefault("bar", None)
    pre_reg["split_date"] = split_date
    pre_reg.setdefault(
        "note",
        "Pre-register hypothesis + bar BEFORE inspecting the test fold. Train "
        "(anchors < split_date) is inspect-only; test (>= split_date) is the "
        "held-out score. Baselines are strictly as-of the anchor.")

    dof_note = (
        "Degrees-of-freedom caution: the engine's factor weights, interval "
        "calibration map, and cell-skill table are fit on resolutions accrued up "
        "to TODAY, so even the anchored PIT replay can carry mild post-anchor "
        "contamination (recorded per-record in run_engine_pit's leakage_report). "
        "Treat the TEST fold as the primary arbiter; do NOT tune factor weights "
        "on this report — that would convert out-of-sample scoring back into "
        "in-sample fitting. n_records is small; report metrics with their n.")

    return {
        "n_records": len(records),
        "n_attempted": n_attempted,
        "n_skipped": n_skipped,
        "skip_reasons": skip_reasons,
        "horizon_days": horizon_days,
        "region": region,
        "folds": {
            "train": _fold_report(train),
            "test": _fold_report(test),
        },
        "by_regime": by_regime,
        "pre_registration": pre_reg,
        "dof_note": dof_note,
    }
