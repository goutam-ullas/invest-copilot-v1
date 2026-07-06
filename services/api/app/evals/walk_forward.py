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
import os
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


def _trailing_daily_vol(conn, symbol: str, anchor_date: str,
                        region: str = "us", lookback_days: int = 365) -> float | None:
    """Trailing daily log-return volatility BEFORE the anchor (PIT clean — all
    prices dated <= anchor). Std-dev of daily simple returns over the trailing
    window. Used by the momentum-DISTRIBUTION baseline to size its band. Returns
    None if fewer than ~20 usable observations. Never raises."""
    try:
        anchor_dt = datetime.fromisoformat(anchor_date)
    except ValueError:
        return None
    start = (anchor_dt - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        rows = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts <= :anchor AND ts >= :start
            ORDER BY ts ASC
        """), {"sym": symbol.upper(), "anchor": anchor_date, "start": start}).fetchall()
    except Exception as e:
        log.debug("_trailing_daily_vol(%s @ %s) failed: %s", symbol, anchor_date, e)
        return None
    closes = [float(r[0]) for r in rows if r and r[0] and float(r[0]) > 0]
    if len(closes) < 21:
        return None
    rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))
            if closes[i - 1] > 0]
    if len(rets) < 20:
        return None
    m = sum(rets) / len(rets)
    var = sum((x - m) ** 2 for x in rets) / (len(rets) - 1)  # sample variance
    if var < 0:
        return None
    return var ** 0.5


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
        # |bias| in pp — the objective for CALIBRATION/de-bias tuning (lower=better)
        "abs_bias_pp": (lambda m: round(abs(m) * 100.0, 3) if m is not None else None)(
            _mean([s["signed_error_pct"] for s in scored])),
    }


def _fold_baseline_summary(records: list[dict]) -> dict:
    """Score the AS-OF baselines on the same fold's records. Each baseline is
    strictly as-of (no current-data leakage); a record without an as-of vintage is
    skipped for that baseline and NOT counted in its coverage."""
    # naive / random-walk: implied return 0 (predicted median = spot).
    naive_dir, naive_bias = [], []
    # momentum (point): trailing 12m return as implied return.
    mom_dir, mom_bias, mom_cov = [], [], 0
    # momentum (DISTRIBUTION): normal band = trailing return center + trailing-vol
    # width -> a full quantile forecast scorable with CRPS/coverage/interval.
    momd_crps, momd_cover, momd_is, momd_cov = [], [], [], 0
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

        realized_price = spot * (1.0 + rr)

        # --- naive (predicted median == spot -> implied 0%) ---
        naive_dir.append(bs.directional_hit(spot, spot, rr))
        naive_bias.append(bs.signed_error_pct(spot, spot, rr))

        # --- momentum (point) ---
        trailing = rec.get("_trailing_12m")
        if trailing is not None:
            mom_median = spot * (1.0 + trailing)
            mom_dir.append(bs.directional_hit(mom_median, spot, rr))
            mom_bias.append(bs.signed_error_pct(mom_median, spot, rr))
            mom_cov += 1

        # --- momentum (DISTRIBUTION) ---
        daily_vol = rec.get("_trailing_daily_vol")
        if trailing is not None and daily_vol is not None:
            mdist = bs.momentum_distribution(spot, trailing, daily_vol,
                                             horizon_days=_HORIZON_DAYS_DEFAULT)
            if mdist is not None:
                c = bs.crps_numeric(mdist, realized_price)
                if c is not None:
                    momd_crps.append(c)
                cov = bs.coverage_hit(mdist.get("p10"), mdist.get("p90"),
                                      realized_price)
                if cov is not None:
                    momd_cover.append(cov)
                iscore = bs.interval_score(mdist.get("p10"), mdist.get("p90"),
                                           realized_price, alpha=_INTERVAL_ALPHA)
                if iscore is not None:
                    momd_is.append(iscore)
                momd_cov += 1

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
        "momentum_dist": {
            "crps_mean": _mean(momd_crps),
            "coverage": _rate(momd_cover),
            "interval_score_mean": _mean(momd_is),
            "coverage_n": momd_cov,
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
    scored = [_score_record(r) for r in records]
    return {
        "n": len(records),
        "engine": _fold_engine_summary(scored),
        "baselines": _fold_baseline_summary(records),
    }


# Shared per-record scorer. `run_walk_forward` and `run_walk_forward_ab` both go
# through this single entry point so the two harnesses can NEVER diverge in how a
# record is scored. It is a thin alias over `_score_engine_record` (kept for
# backward compat); behavior is byte-for-byte identical.
def _score_record(rec: dict) -> dict:
    return _score_engine_record(rec)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def run_walk_forward(universe: list[str], anchors: list[str], region: str = "us",
                     horizon_days: int = _HORIZON_DAYS_DEFAULT,
                     split_date: str = _SPLIT_DATE_DEFAULT,
                     conn=None,
                     pre_registration: dict | None = None,
                     convergence_kappa: float | None = None) -> dict:
    """Run the walk-forward backtest over (universe x anchors).

    For each (symbol, anchor) draw the engine forecast from run_engine_pit and
    keep it only when it is ok & invertible & NOT abstained & has a realized 365d
    return & the fair_value carries >= 2 quantile points. Score in price space,
    split into train (anchor < split_date, inspect-only) and test (anchor >=
    split_date, reported), bucket by regime best-effort, and score the as-of
    baselines on the same records.

    `convergence_kappa` (HARNESS-SIDE, no engine change): when not None and != 1.0,
    each record's absolute-price quantiles are RE-CENTERED toward spot via
    `backtest_scoring.converge_quantiles(quantiles, spot, convergence_kappa)`
    BEFORE scoring — mapping the fair-value gap to an expected return (the
    center/bias fix), width preserved. Default None (or 1.0) is the IDENTITY: the
    existing behavior is byte-for-byte unchanged.

    Never raises: per-record errors are skipped and counted in `n_skipped`.
    Returns the structured report.
    """
    _apply_convergence = (convergence_kappa is not None
                          and float(convergence_kappa) != 1.0)
    owns = conn is None
    if owns:
        conn = get_engine().connect()

    # Single-apply guard: κ can be applied engine-side (XE_FV_CONVERGENCE_KAPPA,
    # since it was wired into the engine) OR harness-side (convergence_kappa). They
    # apply the SAME transform at different sites and would STACK multiplicatively.
    # When we re-center harness-side, force the engine knob to identity so κ is
    # applied EXACTLY ONCE. Restored in the finally.
    _kappa_env_snap = None
    if _apply_convergence:
        _kappa_env_snap = _snapshot_env(["XE_FV_CONVERGENCE_KAPPA"])
        os.environ["XE_FV_CONVERGENCE_KAPPA"] = "1.0"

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

                # HARNESS-SIDE convergence re-centering (no engine change): map the
                # fair-value gap to an expected return, width preserved. Identity
                # when convergence_kappa is None/1.0.
                if _apply_convergence:
                    quantiles = bs.converge_quantiles(
                        quantiles, float(spot), float(convergence_kappa))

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
                    "_trailing_daily_vol": _trailing_daily_vol(conn, sym, anchor, region),
                    "_consensus_target": _consensus_target_asof(conn, sym, anchor, region),
                    "_analyst_panel": _analyst_panel_asof(conn, sym, anchor, region),
                }
                records.append(rec)
    finally:
        if _kappa_env_snap is not None:
            _restore_env(_kappa_env_snap)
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


# ===========================================================================
# PAIRED A/B mode — factor-OFF vs factor-ON on the SAME (symbol, anchor)
# ===========================================================================
#
# The one-shot falsification the harness was built for: do the regime + sector
# conditioners improve OUT-OF-SAMPLE calibration on the held-out test fold?
#
# Design = PAIRED (same records, per-record deltas), which is far stronger than
# comparing two independent runs: the (symbol, anchor) idiosyncratic variance is
# DIFFERENCED AWAY, so a small-but-consistent factor effect is detectable where a
# two-sample mean comparison would drown it in cross-name noise.
#
# Mechanism: the conditioners read their flags at CALL TIME via os.getenv
# (regime_conditioner.conditioner_enabled / sector_conditioner.conditioner_enabled
# → XE_REGIME_CONDITIONER_ENABLED / XE_SECTOR_CONDITIONER_ENABLED). So for each
# (symbol, anchor) we call run_engine_pit TWICE, mutating os.environ between the
# two calls (arm A env, then arm B env), and ALWAYS restore os.environ to its
# exact prior state in a try/finally. No memoization inside run_engine_pit means
# the second call recomputes the full pipeline fresh (verified 2026-07-05); the
# sector-median cache keys on (as_of day, region) and stores the RAW cross-sector
# median (flag-independent), so it is safe — and correct — to persist across arms.

# Default arms: A = both conditioners off, B = both conditioners on.
_ARM_A_DEFAULT = {"XE_REGIME_CONDITIONER_ENABLED": "0",
                  "XE_SECTOR_CONDITIONER_ENABLED": "0"}
_ARM_B_DEFAULT = {"XE_REGIME_CONDITIONER_ENABLED": "1",
                  "XE_SECTOR_CONDITIONER_ENABLED": "1"}


def _snapshot_env(keys: list[str]) -> dict[str, str | None]:
    """Snapshot the CURRENT value of each key (None where absent) so it can be
    restored exactly — including deleting keys that did not exist before."""
    return {k: os.environ.get(k) for k in keys}


def _restore_env(snapshot: dict[str, str | None]) -> None:
    """Restore os.environ to the snapshot: set keys back to their prior value,
    and DELETE keys that were absent before (snapshot value None)."""
    for k, v in snapshot.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _run_arm_pit(symbol: str, anchor: str, region: str, conn,
                 arm_env: dict[str, str]) -> dict:
    """Apply `arm_env` to os.environ, run one fresh run_engine_pit, then ALWAYS
    restore os.environ to its exact prior state (try/finally). Guarantees a fresh
    per-arm computation because run_engine_pit carries no per-(symbol,anchor)
    memo — each call re-runs prior_assembler → seats → aggregator → calibration
    from scratch, reading the conditioner flags live from the now-mutated env."""
    touched = list(arm_env.keys())
    snap = _snapshot_env(touched)
    try:
        for k, v in arm_env.items():
            os.environ[k] = str(v)
        return run_engine_pit(symbol, anchor, region=region, conn=conn,
                              run_llm=False)
    finally:
        _restore_env(snap)


def _usable_arm(fc: dict | None, horizon_days: int) -> bool:
    """A forecast arm is usable iff ok & invertible & not abstained & realized
    present & carries >= 2 distinct quantile points."""
    if not fc or not fc.get("ok"):
        return False
    if not fc.get("invertible") or fc.get("abstained"):
        return False
    if fc.get(f"realized_{horizon_days}d_return") is None:
        return False
    spot = fc.get("spot_at_anchor")
    if spot is None or spot <= 0:
        return False
    fv = fc.get("fair_value") or {}
    q = {k: fv.get(k) for k in ("p10", "p25", "p50", "p75", "p90")
         if fv.get(k) is not None}
    distinct = {round(float(v), 12) for v in q.values()}
    return len(distinct) >= 2


def _rec_from_fc(symbol: str, anchor: str, fc: dict) -> dict:
    """Build a scoring record (price-space quantiles + spot + realized) from a
    usable forecast arm. Baselines are NOT attached — the A/B compares the two
    engine arms to each other, not to the as-of baselines."""
    fv = fc.get("fair_value") or {}
    q = {k: fv.get(k) for k in ("p10", "p25", "p50", "p75", "p90")
         if fv.get(k) is not None}
    return {
        "symbol": symbol,
        "anchor": anchor,
        "spot": float(fc["spot_at_anchor"]),
        "realized_return": float(fc[[k for k in fc if k.startswith("realized_")
                                     and k.endswith("d_return")
                                     and fc[k] is not None][0]]),
        "quantiles": q,
        "median": q.get("p50"),
    }


def _paired_deltas(pairs: list[dict]) -> dict:
    """Given a list of paired {'a': scored_a, 'b': scored_b} records on the SAME
    (symbol, anchor), compute paired deltas (b − a). All None-safe: a pair where
    either arm's metric is None is skipped for THAT metric only."""
    d_crps, d_bias_abs, d_cover, d_dir = [], [], [], []
    n_better = n_worse = n_equal = 0  # on CRPS (b vs a; lower is better)

    for p in pairs:
        a, b = p["a"], p["b"]
        ca, cb = a.get("crps"), b.get("crps")
        if ca is not None and cb is not None:
            d_crps.append(cb - ca)
            if cb < ca:
                n_better += 1
            elif cb > ca:
                n_worse += 1
            else:
                n_equal += 1

        sea, seb = a.get("signed_error_pct"), b.get("signed_error_pct")
        if sea is not None and seb is not None:
            # does B reduce ABSOLUTE bias? (positive delta = B worse)
            d_bias_abs.append(abs(seb) - abs(sea))

        cova, covb = a.get("coverage_hit"), b.get("coverage_hit")
        if cova is not None and covb is not None:
            d_cover.append((1.0 if covb else 0.0) - (1.0 if cova else 0.0))

        dira, dirb = a.get("directional_hit"), b.get("directional_hit")
        if dira is not None and dirb is not None:
            d_dir.append((1.0 if dirb else 0.0) - (1.0 if dira else 0.0))

    n_crps = len(d_crps)
    n_improved = n_better  # records where B's CRPS strictly beats A's
    return {
        "n_paired": len(pairs),
        "mean_delta_crps": _mean(d_crps),          # b − a; NEGATIVE = B better
        "mean_delta_abs_bias_pp": (
            (lambda m: round(m * 100.0, 3) if m is not None else None)(
                _mean(d_bias_abs))),               # NEGATIVE = B less biased
        "mean_delta_coverage": _mean(d_cover),     # POSITIVE = B covers more
        "mean_delta_dir": _mean(d_dir),            # POSITIVE = B more directional
        "n_improved": n_improved,
        "n_scored_crps": n_crps,
        "frac_improved": (n_improved / n_crps) if n_crps else None,
        "sign": {"n_better": n_better, "n_worse": n_worse, "n_equal": n_equal},
    }


def _ab_fold_report(pairs: list[dict]) -> dict:
    """Report one fold of paired records: arm_a metrics, arm_b metrics (each an
    independent fold summary over that arm's scored records), and the PAIRED
    deltas on the shared records."""
    scored_a = [p["a"] for p in pairs]
    scored_b = [p["b"] for p in pairs]
    return {
        "n": len(pairs),
        "arm_a": _fold_engine_summary(scored_a),
        "arm_b": _fold_engine_summary(scored_b),
        "paired": _paired_deltas(pairs),
    }


def run_walk_forward_ab(universe: list[str], anchors: list[str],
                        region: str = "us",
                        horizon_days: int = _HORIZON_DAYS_DEFAULT,
                        split_date: str = _SPLIT_DATE_DEFAULT,
                        arm_a_env: dict | None = None,
                        arm_b_env: dict | None = None,
                        conn=None,
                        pre_registration: dict | None = None) -> dict:
    """PAIRED factor-ON/OFF A/B over (universe x anchors).

    For each (symbol, anchor): run the engine twice — once under `arm_a_env`
    (default: both conditioners OFF), once under `arm_b_env` (default: both ON) —
    mutating os.environ around each call and ALWAYS restoring it. The record is
    kept ONLY when BOTH arms are usable (ok & invertible & not abstained &
    realized present & >= 2 quantiles) AND they share the same spot & realized
    (i.e. it is a genuine PAIR — only the conditioner toggle differs). Both arms
    are scored per-record with the SAME `_score_record` used by run_walk_forward.

    Reports per fold (train/test): arm_a metrics + arm_b metrics + PAIRED deltas
    (mean ΔCRPS, mean Δ|bias|, Δcoverage, Δdir, n_improved / n, and a paired SIGN
    summary) so a consistent improvement is distinguishable from a noisy mean.

    Never raises: per-record failures are skipped and counted in skip_reasons.
    """
    arm_a_env = dict(arm_a_env if arm_a_env is not None else _ARM_A_DEFAULT)
    arm_b_env = dict(arm_b_env if arm_b_env is not None else _ARM_B_DEFAULT)

    owns = conn is None
    if owns:
        conn = get_engine().connect()

    pairs: list[dict] = []          # each: {symbol, anchor, a: scored, b: scored}
    n_attempted = 0
    n_skipped = 0
    skip_reasons: dict[str, int] = {}

    def _skip(reason: str) -> None:
        nonlocal n_skipped
        n_skipped += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    def _same_pair(fa: dict, fb: dict) -> bool:
        """Confirm the two arms are anchored to the SAME spot & realized so the
        per-record delta reflects ONLY the conditioner toggle."""
        sa, sb = fa.get("spot_at_anchor"), fb.get("spot_at_anchor")
        ra = fa.get(f"realized_{horizon_days}d_return")
        rb = fb.get(f"realized_{horizon_days}d_return")
        if sa is None or sb is None or ra is None or rb is None:
            return False
        return (abs(float(sa) - float(sb)) < 1e-9
                and abs(float(ra) - float(rb)) < 1e-12)

    try:
        for symbol in universe:
            sym = (symbol or "").strip().upper()
            if not sym:
                continue
            for anchor in anchors:
                n_attempted += 1
                try:
                    fa = _run_arm_pit(sym, anchor, region, conn, arm_a_env)
                except Exception as e:
                    log.debug("arm_a pit(%s @ %s) raised: %s", sym, anchor, e)
                    _skip("arm_a_raised")
                    continue
                try:
                    fb = _run_arm_pit(sym, anchor, region, conn, arm_b_env)
                except Exception as e:
                    log.debug("arm_b pit(%s @ %s) raised: %s", sym, anchor, e)
                    _skip("arm_b_raised")
                    continue

                if not _usable_arm(fa, horizon_days):
                    _skip("arm_a_unusable")
                    continue
                if not _usable_arm(fb, horizon_days):
                    _skip("arm_b_unusable")
                    continue
                if not _same_pair(fa, fb):
                    _skip("unpaired_spot_or_realized")
                    continue

                rec_a = _rec_from_fc(sym, anchor, fa)
                rec_b = _rec_from_fc(sym, anchor, fb)
                pairs.append({
                    "symbol": sym,
                    "anchor": anchor,
                    "a": _score_record(rec_a),
                    "b": _score_record(rec_b),
                })
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    train = [p for p in pairs if p["anchor"] < split_date]
    test = [p for p in pairs if p["anchor"] >= split_date]

    pre_reg = dict(pre_registration or {})
    pre_reg.setdefault(
        "hypothesis",
        "The regime + sector conditioners (arm B) improve out-of-sample "
        "calibration vs conditioners-off (arm A) on the SAME records: lower "
        "paired CRPS, reduced |bias|, coverage nearer nominal.")
    pre_reg.setdefault(
        "bar",
        "TEST-fold mean ΔCRPS (B−A) < 0 AND a paired SIGN majority "
        "(n_better > n_worse), i.e. a consistent improvement, not a noisy mean.")
    pre_reg["split_date"] = split_date
    pre_reg.setdefault(
        "note",
        "PAIRED design: same (symbol, anchor) scored under conditioners OFF then "
        "ON, per-record deltas differenced. Pre-register the bar BEFORE inspecting "
        "the test fold; train (< split_date) is inspect-only.")

    dof_note = (
        "Degrees-of-freedom caution: the conditioners' parameters and the "
        "engine's calibration map / cell-skill table are fit on resolutions "
        "accrued up to TODAY, so the anchored PIT replay can carry mild "
        "post-anchor contamination (per-record in run_engine_pit's "
        "leakage_report) — IDENTICAL for both arms, so it largely cancels in the "
        "PAIRED delta but does not vanish. Treat the TEST fold as the arbiter; do "
        "NOT tune conditioner params on this report. n_records is small; read "
        "the sign summary alongside the mean.")

    return {
        "mode": "paired_ab",
        "n_pairs": len(pairs),
        "n_attempted": n_attempted,
        "n_skipped": n_skipped,
        "skip_reasons": skip_reasons,
        "horizon_days": horizon_days,
        "region": region,
        "arms": {
            "arm_a_env": arm_a_env,
            "arm_b_env": arm_b_env,
        },
        "folds": {
            "train": _ab_fold_report(train),
            "test": _ab_fold_report(test),
        },
        "pre_registration": pre_reg,
        "dof_note": dof_note,
    }


# ===========================================================================
# TUNE mode — the founder-corrected THREE-WAY split (train / validation / test)
# ===========================================================================
#
# Founder correction (2026-07-05): tuning engine weights is NOT leakage or
# force-fitting. The ONLY failure mode is tuning AND grading on the SAME data.
# The fix is a proper three-way split:
#
#   TRAIN       (anchor <  train_end)              — where each setting is scored.
#   VALIDATION  (train_end <= anchor < val_end)    — where the winner is SELECTED.
#   TEST        (anchor >= val_end)                — confirmed ONCE, never selected on.
#
# This makes engine weights (e.g. XE_FV_REVERSION_WEIGHT) LEGITIMATELY tunable:
# the reported TEST number is an honest out-of-sample estimate of the setting we
# picked WITHOUT ever looking at the test fold.
#
# Mechanism reuse: exactly the A/B env machinery. Each `param_grid` entry carries
# an `env` dict applied around a fresh `run_engine_pit` via _snapshot_env /
# _restore_env in try/finally. The pipeline reads the swept param LIVE at call
# time (verified for XE_FV_REVERSION_WEIGHT — prior_assembler._fv_reversion_weight
# calls os.getenv on every build), so mutating os.environ before the call changes
# the forecast; restoring after leaves the process env byte-for-byte unchanged.

_TRAIN_END_DEFAULT = "2017-01-01"
_VAL_END_DEFAULT = "2020-01-01"


def _obj_key(objective: str) -> str:
    """Map the objective name to the fold-summary metric key (lower = better)."""
    if objective == "pinball":
        return "pinball_mean"
    if objective == "bias":          # |bias| — for calibration/de-bias tuning
        return "abs_bias_pp"
    return "crps_mean"


def _collect_setting_records(universe: list[str], anchors: list[str],
                             env: dict[str, str], region: str,
                             horizon_days: int, conn) -> tuple[list[dict], int, dict]:
    """Run run_engine_pit under `env` for every (symbol, anchor), keep the usable
    ones as scored records (with anchor tagged for fold-splitting). Reuses the A/B
    env snapshot/restore around EACH call so the pipeline reads the swept param
    live and the process env is always restored. Never raises per-record."""
    records: list[dict] = []
    n_skipped = 0
    skip_reasons: dict[str, int] = {}

    def _skip(reason: str) -> None:
        nonlocal n_skipped
        n_skipped += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    for symbol in universe:
        sym = (symbol or "").strip().upper()
        if not sym:
            continue
        for anchor in anchors:
            try:
                fc = _run_arm_pit(sym, anchor, region, conn, env)
            except Exception as e:
                log.debug("tune pit(%s @ %s) raised: %s", sym, anchor, e)
                _skip("engine_raised")
                continue
            if not _usable_arm(fc, horizon_days):
                _skip("unusable")
                continue
            rec = _rec_from_fc(sym, anchor, fc)
            rec["anchor"] = anchor
            records.append(rec)
    return records, n_skipped, skip_reasons


def _confirmed_test_metrics(records: list[dict]) -> dict:
    """Full engine fold summary over the SELECTED setting's TEST-fold records —
    the honest out-of-sample estimate."""
    scored = [_score_record(r) for r in records]
    return _fold_engine_summary(scored)


# ---------------------------------------------------------------------------
# CONVERGENCE sweep — HARNESS-SIDE re-centering param (NOT an engine env var)
# ---------------------------------------------------------------------------
# The convergence kappa is a pure POST-TRANSFORM on the fair_value quantiles that
# run_engine_pit returns (see backtest_scoring.converge_quantiles). So unlike an
# env-var sweep, run_engine_pit is called ONCE per (symbol, anchor) and its raw
# fair_value is REUSED across every kappa setting — the sweep only re-centers the
# SAME raw quantiles per kappa (N engine calls, not N*len(grid); faster + cleaner).
HARNESS_PARAM_CONVERGENCE = "convergence"


def _collect_raw_records(universe: list[str], anchors: list[str], region: str,
                         horizon_days: int, conn) -> tuple[list[dict], int, dict]:
    """Run run_engine_pit ONCE per (symbol, anchor) under the AMBIENT env (no arm
    mutation), keep the usable ones as RAW scoring records (raw fair_value
    quantiles + spot + realized, anchor tagged). These raw records are reused
    across every convergence kappa. Never raises per-record."""
    records: list[dict] = []
    n_skipped = 0
    skip_reasons: dict[str, int] = {}

    def _skip(reason: str) -> None:
        nonlocal n_skipped
        n_skipped += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    # Single-apply guard: these raw records get re-centered harness-side per kappa
    # (_converged_record). Force the engine-side knob to identity so κ is never
    # applied twice (see run_walk_forward). Restored in the finally.
    _kappa_env_snap = _snapshot_env(["XE_FV_CONVERGENCE_KAPPA"])
    os.environ["XE_FV_CONVERGENCE_KAPPA"] = "1.0"
    try:
      for symbol in universe:
        sym = (symbol or "").strip().upper()
        if not sym:
            continue
        for anchor in anchors:
            try:
                fc = run_engine_pit(sym, anchor, region=region, conn=conn,
                                    run_llm=False)
            except Exception as e:
                log.debug("converge pit(%s @ %s) raised: %s", sym, anchor, e)
                _skip("engine_raised")
                continue
            if not _usable_arm(fc, horizon_days):
                _skip("unusable")
                continue
            rec = _rec_from_fc(sym, anchor, fc)
            rec["anchor"] = anchor
            records.append(rec)
    finally:
        _restore_env(_kappa_env_snap)
    return records, n_skipped, skip_reasons


def _converged_record(raw: dict, kappa: float) -> dict:
    """Return a NEW scoring record with the raw fair_value quantiles re-centered
    toward spot via converge_quantiles(kappa). Reuses the SAME raw quantiles — the
    engine is NOT re-run. Identity when kappa == 1.0."""
    q = bs.converge_quantiles(raw.get("quantiles"), raw.get("spot"), kappa)
    out = dict(raw)
    out["quantiles"] = q
    out["median"] = q.get("p50") if isinstance(q, dict) else raw.get("median")
    return out


def _run_tune_convergence(universe: list[str], anchors: list[str],
                          param_grid: list[dict], region: str, horizon_days: int,
                          train_end: str, val_end: str, objective: str, conn,
                          obj_key: str) -> dict:
    """Convergence-sweep body: collect RAW records ONCE (run_engine_pit called
    once per (symbol,anchor)), then score EACH kappa by re-centering the SAME raw
    quantiles. Same 3-way split + validation-selection + confirmed-on-test +
    baselines discipline as the env-var tuner.

    Each `param_grid` entry supplies a kappa: {"label": str, "kappa": float}
    (a "convergence_kappa" key is also accepted)."""
    raw_records, n_skipped, skip_reasons = _collect_raw_records(
        universe, anchors, region, horizon_days, conn)

    per_setting: list[dict] = []
    setting_test_records: dict[str, list[dict]] = {}

    for setting in (param_grid or []):
        if "kappa" in setting:
            kappa = float(setting.get("kappa"))
        else:
            kappa = float(setting.get("convergence_kappa"))
        label = setting.get("label") or f"convergence_kappa={kappa}"

        # re-center the SAME raw records for this kappa (no engine re-run)
        recs = [_converged_record(r, kappa) for r in raw_records]

        train = [r for r in recs if r["anchor"] < train_end]
        val = [r for r in recs if train_end <= r["anchor"] < val_end]
        test = [r for r in recs if r["anchor"] >= val_end]
        setting_test_records[label] = test

        train_sum = _fold_engine_summary([_score_record(r) for r in train])
        val_sum = _fold_engine_summary([_score_record(r) for r in val])
        test_sum = _fold_engine_summary([_score_record(r) for r in test])

        per_setting.append({
            "label": label,
            "env": {"convergence_kappa": kappa},
            "train_obj": train_sum.get(obj_key),
            "val_obj": val_sum.get(obj_key),
            "test_obj": test_sum.get(obj_key),
            "n_train": len(train),
            "n_val": len(val),
            "n_test": len(test),
        })

    selectable = [s for s in per_setting if s.get("val_obj") is not None]
    selected_row = (min(selectable, key=lambda s: s["val_obj"])
                    if selectable else None)

    confirmed = None
    baselines = None
    selected = None
    if selected_row is not None:
        selected = {
            "label": selected_row["label"],
            "env": selected_row["env"],
            "val_obj": selected_row["val_obj"],
        }
        test_recs = setting_test_records.get(selected_row["label"], [])
        for r in test_recs:
            _attach_asof_baselines(conn, r, region)
        confirmed = _confirmed_test_metrics(test_recs)
        baselines = _fold_baseline_summary(test_recs)

    return {
        "per_setting": per_setting,
        "selected": selected,
        "confirmed": confirmed,
        "baselines": baselines,
        "n_skipped": n_skipped,
        "skip_reasons": skip_reasons,
        "n_engine_calls": len(raw_records) + n_skipped,
    }


def run_walk_forward_tune(universe: list[str], anchors: list[str],
                          param_grid: list[dict], region: str = "us",
                          horizon_days: int = _HORIZON_DAYS_DEFAULT,
                          train_end: str = _TRAIN_END_DEFAULT,
                          val_end: str = _VAL_END_DEFAULT,
                          objective: str = "crps",
                          conn=None,
                          pre_registration: dict | None = None,
                          harness_param: str | None = None) -> dict:
    """Three-way-split tuning of engine params — the founder-corrected protocol.

    `harness_param="convergence"` switches to the HARNESS-SIDE convergence sweep
    (`_run_tune_convergence`): run_engine_pit is called ONCE per (symbol,anchor)
    and each param_grid entry's `kappa` re-centers the SAME raw quantiles via
    `backtest_scoring.converge_quantiles` — no engine env mutation, engine
    untouched. Default (None) is the env-var sweep below.

    `param_grid` = [{"label": str, "env": {ENV_VAR: "value", ...}}, ...]. Each
    entry is ONE parameter setting, applied via the A/B env machinery
    (_snapshot_env/_restore_env around each fresh run_engine_pit — the pipeline
    reads the mutated env live).

    Protocol
    --------
    * For EACH setting: run every (symbol, anchor), score usable records with
      `_score_record`, split by anchor date into
        TRAIN      (anchor <  train_end),
        VALIDATION (train_end <= anchor < val_end),
        TEST       (anchor >= val_end),
      and aggregate the `objective` (crps -> crps_mean, pinball -> pinball_mean)
      per fold.
    * SELECT the setting with the BEST (lowest) VALIDATION objective. The TEST
      fold NEVER drives selection.
    * CONFIRM the selected setting's full TEST-fold metrics ONCE — the honest
      out-of-sample number.

    Returns per_setting (all settings, incl. a DIAGNOSTIC-only test_obj),
    selected, confirmed (selected setting on TEST), baselines on the TEST fold
    (incl. the momentum-DISTRIBUTION baseline), pre_registration, a CAVEAT, and a
    dof note. Never raises; per-record failures skipped+counted. os.environ is
    identical before/after the whole call.
    """
    owns = conn is None
    if owns:
        conn = get_engine().connect()

    obj_key = _obj_key(objective)

    # --- CONVERGENCE dispatch (harness-side re-centering; engine untouched) ---
    if harness_param == HARNESS_PARAM_CONVERGENCE:
        try:
            core = _run_tune_convergence(
                universe, anchors, param_grid, region, horizon_days,
                train_end, val_end, objective, conn, obj_key)
        finally:
            if owns and conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        pre_reg = dict(pre_registration or {})
        pre_reg.setdefault(
            "hypothesis",
            "Re-centering the fair-value distribution toward spot by a "
            "convergence rate kappa<1 (mapping the valuation gap to an expected "
            "365d return) cuts the systematic bullish bias and improves "
            "out-of-sample calibration; the validation-selected kappa confirms "
            "on the untouched test fold.")
        pre_reg["train_end"] = train_end
        pre_reg["val_end"] = val_end
        pre_reg["objective"] = objective
        pre_reg.setdefault(
            "note",
            "THREE-WAY split: tune on TRAIN, SELECT by VALIDATION, CONFIRM ONCE "
            "on TEST. Convergence is a pure HARNESS post-transform on the SAME "
            "raw engine quantiles (engine untouched, run_engine_pit called once "
            "per record) — bias_pp is the headline: does convergence kill it?")
        dof_note = (
            "Degrees-of-freedom: n_kappa tried = %d. The three-way split keeps "
            "the TEST estimate honest for the SELECTED kappa; prefer a coarse "
            "grid. n_records per fold is small — read metrics with their n."
            % len(param_grid or []))
        return {
            "mode": "tune-convergence",
            "objective": objective,
            "obj_key": obj_key,
            "train_end": train_end,
            "val_end": val_end,
            "horizon_days": horizon_days,
            "region": region,
            "n_attempted": core.get("n_engine_calls"),
            "n_skipped": core.get("n_skipped"),
            "skip_reasons": core.get("skip_reasons"),
            "per_setting": core.get("per_setting"),
            "selected": core.get("selected"),
            "confirmed": core.get("confirmed"),
            "baselines": core.get("baselines"),
            "pre_registration": pre_reg,
            "caveat": ("Convergence re-centers the CENTER (bias), judged by "
                       "bias/pinball/directional — trustworthy now. Absolute "
                       "CRPS still carries the width residual leak until the "
                       "interval-calibration layer is PIT."),
            "dof_note": dof_note,
        }

    per_setting: list[dict] = []
    n_attempted = len(universe) * len(anchors) * len(param_grid)
    total_skipped = 0
    skip_reasons: dict[str, int] = {}
    # keep the SELECTED setting's test records so we can confirm + baseline them.
    setting_test_records: dict[str, list[dict]] = {}

    try:
        for setting in (param_grid or []):
            label = setting.get("label") or str(setting.get("env"))
            env = dict(setting.get("env") or {})

            records, n_skipped, sr = _collect_setting_records(
                universe, anchors, env, region, horizon_days, conn)
            total_skipped += n_skipped
            for k, v in sr.items():
                skip_reasons[k] = skip_reasons.get(k, 0) + v

            train = [r for r in records if r["anchor"] < train_end]
            val = [r for r in records
                   if train_end <= r["anchor"] < val_end]
            test = [r for r in records if r["anchor"] >= val_end]
            setting_test_records[label] = test

            train_sum = _fold_engine_summary([_score_record(r) for r in train])
            val_sum = _fold_engine_summary([_score_record(r) for r in val])
            test_sum = _fold_engine_summary([_score_record(r) for r in test])

            per_setting.append({
                "label": label,
                "env": env,
                "train_obj": train_sum.get(obj_key),
                "val_obj": val_sum.get(obj_key),
                # DIAGNOSTIC ONLY — generalization view; NOT used for selection.
                "test_obj": test_sum.get(obj_key),
                "n_train": len(train),
                "n_val": len(val),
                "n_test": len(test),
            })

        # --- SELECTION: lowest VALIDATION objective; test never consulted here ---
        selectable = [s for s in per_setting if s.get("val_obj") is not None]
        selected_row = (min(selectable, key=lambda s: s["val_obj"])
                        if selectable else None)

        confirmed = None
        baselines = None
        selected = None
        if selected_row is not None:
            selected = {
                "label": selected_row["label"],
                "env": selected_row["env"],
                "val_obj": selected_row["val_obj"],
            }
            test_recs = setting_test_records.get(selected_row["label"], [])
            # attach as-of baseline inputs so the momentum-dist + others can be
            # scored on the SELECTED setting's test fold.
            for r in test_recs:
                _attach_asof_baselines(conn, r, region)
            confirmed = _confirmed_test_metrics(test_recs)
            baselines = _fold_baseline_summary(test_recs)
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    pre_reg = dict(pre_registration or {})
    pre_reg.setdefault(
        "hypothesis",
        "A non-default setting of the swept engine param improves out-of-sample "
        "calibration; the validation-selected setting confirms on the untouched "
        "test fold.")
    pre_reg["train_end"] = train_end
    pre_reg["val_end"] = val_end
    pre_reg["objective"] = objective
    pre_reg.setdefault(
        "note",
        "THREE-WAY split: tune on TRAIN, SELECT by VALIDATION, CONFIRM ONCE on "
        "TEST. Tuning is legitimate BECAUSE selection never touches the test "
        "fold. Pre-register hypothesis + bar before reading `confirmed`.")

    caveat = (
        "Absolute-CRPS tuning of WIDTH-affecting params is PROVISIONAL until the "
        "interval-calibration / cell-skill layer is made PIT: the residual leak "
        "in the calibration map CANCELS in a paired A/B delta but NOT in an "
        "absolute weight sweep, so a width param can look good for a leaky "
        "reason. CENTER-affecting params (e.g. XE_FV_REVERSION_WEIGHT) judged by "
        "pinball / directional / bias are more trustworthy right now than "
        "width-driven CRPS gains.")

    dof_note = (
        "Degrees-of-freedom: n_settings tried = %d (each is a researcher choice "
        "on the validation fold). The three-way split keeps the TEST estimate "
        "honest for the SELECTED setting, but the more settings swept, the more "
        "the validation-selected winner can be validation-lucky — report n_val "
        "alongside, and prefer a coarse grid. n_records per fold is small; read "
        "metrics with their n." % len(param_grid or []))

    return {
        "mode": "tune",
        "objective": objective,
        "obj_key": obj_key,
        "train_end": train_end,
        "val_end": val_end,
        "horizon_days": horizon_days,
        "region": region,
        "n_attempted": n_attempted,
        "n_skipped": total_skipped,
        "skip_reasons": skip_reasons,
        "per_setting": per_setting,
        "selected": selected,
        # confirmed = the SELECTED setting's honest TEST-fold metrics.
        "confirmed": confirmed,
        "baselines": baselines,
        "pre_registration": pre_reg,
        "caveat": caveat,
        "dof_note": dof_note,
    }


def _attach_asof_baselines(conn, rec: dict, region: str) -> None:
    """Attach the as-of baseline inputs (PIT, vintage-gated) to a scoring record
    so _fold_baseline_summary can score the naive/momentum/momentum-dist/
    consensus/analyst-panel baselines on it. Never raises."""
    sym = rec.get("symbol")
    anchor = rec.get("anchor")
    if not sym or not anchor:
        return
    try:
        rec["_trailing_12m"] = _trailing_12m_return(conn, sym, anchor, region)
        rec["_trailing_daily_vol"] = _trailing_daily_vol(conn, sym, anchor, region)
        rec["_consensus_target"] = _consensus_target_asof(conn, sym, anchor, region)
        rec["_analyst_panel"] = _analyst_panel_asof(conn, sym, anchor, region)
    except Exception as e:
        log.debug("_attach_asof_baselines(%s @ %s) failed: %s", sym, anchor, e)
