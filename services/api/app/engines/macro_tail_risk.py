"""Macro regime-conditional TAIL / crash-risk model (Macro Research Desk).

Phases 0a–0c answer "where are we in the cycle" and "what's the CENTRAL forward
return conditioned on that regime". This engine answers the question the central
tendency can't: **how bad does the left tail get** — the SEVERITY of the downside,
conditioned on the regime. So the desk can say "if it breaks, the 5th-percentile
12-month outcome in THIS regime has historically been −X%, with an expected
shortfall (mean of the worst 5%) of −Y%".

The honest dual approach (because the RETURN history is far longer than the REGIME
classification):

  1. REGIME-CONDITIONAL TAILS — on the modern overlap where the regime labels AND
     the market returns both exist, the left tail of the 12-month forward compounded
     return PER REGIME, plus the worst peak-to-trough drawdown *within* each regime's
     months. Late-cycle / recession come out materially fatter-tailed than expansion.

  2. ALL-HISTORY WORST CASE — on the FULL Ken French market-return series back to
     July 1926 (regime-AGNOSTIC), the max drawdown + 1st/5th-pctile 12m return + ES.
     This series spans the 1929–32 crash, so the ``regime='all_history'`` row carries
     the depression-scale severity number (max drawdown ≈ −80%+) that the post-1960s
     regime classifier alone can never reach.

  3. CAPE-BUCKET CONDITIONING (best-effort) — if the Shiller CAPE monthly history
     (Phase 0b) aligns cleanly to the regime months, also emit (regime × CAPE-tercile)
     rows so "high-CAPE late-cycle" shows a fatter tail than "low-CAPE late-cycle".
     If the alignment isn't clean, regime-level + all-history rows are emitted and
     the CAPE bucketing is REPORTED deferred (never stubbed).

REAL DATA + numpy ONLY (no scipy/sklearn/statsmodels). The market-return series and
the regime month-map are the SAME ones Phase 0c uses (we import 0c's fetch/parse
helpers + ``_regime_month_map`` so this engine and 0c agree). Returns are MONTHLY
TOTAL returns = Ken French (Mkt-RF + RF) — the total-market return, the right series
for a drawdown.

Research-framed: this sizes the *historical* tail of a regime; it does NOT predict
a crash or give advice. ``run_macro_tail_risk(region)`` is the batch entry;
``get_tail_risk(regime, cape_bucket, region)`` is the per-read helper. Never raises;
no-ops gracefully when the flag is off or the return history is unreachable.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)


# ── Feature flag (matches the macro substrate convention: default "1") ──
MACRO_TAIL_RISK_ENABLED = os.getenv("MACRO_TAIL_RISK_ENABLED", "1").lower() in (
    "1", "true", "yes",
)

# Forward horizon for the left-tail return percentiles (months). 12m is the core
# base-rate horizon shared across the desk.
TAIL_HORIZON_MONTHS = int(os.getenv("MACRO_TAIL_HORIZON_MONTHS", "12"))

# Ken French research-data 3-FACTOR file — the LONG (1926+) market-return series.
# It carries BOTH 'Mkt-RF' and 'RF', so total market return = Mkt-RF + RF. The
# 5-factor file 0c uses for factor buckets only reaches 1963 and so cannot see the
# 1929–32 crash; the 3-factor file does. Same Dartmouth host + same zip/parse path.
_FF_3FACTOR_URL = os.getenv(
    "FF_3FACTOR_URL",
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip",
)
_FF_MKT_COL = "Mkt-RF"
_FF_RF_COL = "RF"

# Minimum forward windows before a (regime [× cape_bucket]) tail cell is persisted
# — guards against thin cells that look authoritative but aren't.
_MIN_SAMPLE_N = int(os.getenv("MACRO_TAIL_MIN_SAMPLE", "12"))

# The all-history worst-case row always persists if the series is long enough for a
# single forward window — its whole point is the deep-history depression number.
_ALL_HISTORY = "all_history"


# ── Reuse Phase 0c's fetch/parse + regime-map + window helpers ─────────


def _regime_month_map() -> dict[str, str]:
    """Reuse Phase 0c's regime series builder so labels are IDENTICAL to the
    macro_history / macro_regime_outcomes tables. {} on any failure."""
    try:
        from .macro_regime_outcomes import _regime_month_map as _rmm
        return _rmm() or {}
    except Exception as e:
        log.warning("macro_tail_risk: regime map unavailable: %s", e)
        return {}


def _market_total_returns() -> dict[str, float]:
    """Monthly TOTAL market return {`YYYY-MM`: decimal} from the Ken French 3-factor
    file (Mkt-RF + RF), back to July 1926. Reuses 0c's zip-fetch + monthly-parse so
    this engine reads the SAME source the desk already trusts. {} on any failure."""
    try:
        from .macro_regime_outcomes import _fetch_ff_zip_text, _parse_ff_monthly
    except Exception as e:
        log.warning("macro_tail_risk: 0c fetch/parse helpers unavailable: %s", e)
        return {}
    try:
        csv_text = _fetch_ff_zip_text(_FF_3FACTOR_URL)
        if not csv_text:
            log.info("macro_tail_risk: FF 3-factor file unreachable")
            return {}
        parsed = _parse_ff_monthly(csv_text, (_FF_MKT_COL, _FF_RF_COL))
        mkt = parsed.get(_FF_MKT_COL) or {}
        rf = parsed.get(_FF_RF_COL) or {}
        if not mkt:
            return {}
        # Total return = excess + risk-free. RF is ~always present for the same
        # months; if a stray month lacks RF, fall back to the excess return alone.
        out: dict[str, float] = {}
        for ym, mexc in mkt.items():
            out[ym] = mexc + rf.get(ym, 0.0)
        return out
    except Exception as e:
        log.warning("macro_tail_risk: market return build failed: %s", e)
        return {}


def _forward_window(ym: str, horizon: int) -> list[str]:
    try:
        from .macro_regime_outcomes import _forward_window as _fw
        return _fw(ym, horizon)
    except Exception:
        # Mirror 0c's helper if the import seam ever breaks.
        out: list[str] = []
        cur = ym
        for _ in range(horizon):
            cur = _next_month(cur)
            out.append(cur)
        return out


def _next_month(ym: str) -> str:
    try:
        from .macro_regime_outcomes import _next_month as _nm
        return _nm(ym)
    except Exception:
        try:
            y, m = (int(x) for x in ym.split("-"))
        except Exception:
            return ym
        if m == 12:
            return f"{y + 1}-01"
        return f"{y}-{m + 1:02d}"


def _compound(returns: list[float]) -> float:
    acc = 1.0
    for r in returns:
        acc *= (1.0 + r)
    return acc - 1.0


# ── Tail statistics (numpy only) ───────────────────────────────────────


def _forward_returns_for_anchors(
    monthly_returns: dict[str, float],
    anchor_months: list[str],
    horizon: int,
) -> list[float]:
    """For each anchor month with a FULL forward window of `horizon` consecutive
    monthly returns, the compounded forward return. Anchors with an incomplete
    window (off the end of data) are skipped."""
    months_with_ret = set(monthly_returns)
    out: list[float] = []
    for ym in anchor_months:
        window = _forward_window(ym, horizon)
        if not all(m in months_with_ret for m in window):
            continue
        out.append(_compound([monthly_returns[m] for m in window]))
    return out


def _max_drawdown_over_months(
    monthly_returns: dict[str, float], months: list[str]
) -> float | None:
    """Worst peak-to-trough drawdown (a NEGATIVE decimal, e.g. −0.80) on the
    compounded index built ONLY from `months` (chronological). The index is reset
    at each contiguous run so a gap between in-regime months doesn't manufacture a
    phantom drawdown across the gap. None if fewer than 2 usable months."""
    chrono = sorted(m for m in months if m in monthly_returns)
    if len(chrono) < 2:
        return None
    worst = 0.0
    level = 1.0
    peak = 1.0
    prev: str | None = None
    for ym in chrono:
        if prev is not None and _next_month(prev) != ym:
            # Contiguity break → start a fresh index segment (no cross-gap DD).
            level = 1.0
            peak = 1.0
        level *= (1.0 + monthly_returns[ym])
        if level > peak:
            peak = level
        if peak > 0:
            dd = level / peak - 1.0
            if dd < worst:
                worst = dd
        prev = ym
    return round(float(worst), 6)


def _tail_stats(fwd_returns: list[float]) -> dict[str, Any] | None:
    """p05 / p01 of the forward-return distribution + the expected shortfall (mean
    of the outcomes at-or-below the 5th pctile). numpy-only. None if empty."""
    if not fwd_returns:
        return None
    arr = np.asarray(fwd_returns, dtype=float)
    p05 = float(np.percentile(arr, 5.0))
    p01 = float(np.percentile(arr, 1.0))
    # Expected shortfall = mean of the left-tail mass (returns ≤ p05). Guaranteed
    # to include at least the single worst point, so ES ≤ p05 always holds.
    tail = arr[arr <= p05]
    if tail.size == 0:
        tail = np.asarray([float(arr.min())])
    es = float(tail.mean())
    return {
        "p05_return": round(p05, 6),
        "p01_return": round(p01, 6),
        "expected_shortfall": round(es, 6),
    }


def _lookback_years(months: list[str]) -> float | None:
    ms = sorted(m for m in months if m)
    if len(ms) < 2:
        return None
    try:
        y0, m0 = (int(x) for x in ms[0].split("-"))
        y1, m1 = (int(x) for x in ms[-1].split("-"))
        return round(((y1 - y0) * 12 + (m1 - m0)) / 12.0, 1)
    except Exception:
        return None


# ── CAPE-bucket conditioning (best-effort, Phase 0b source) ────────────


def _cape_month_map() -> dict[str, float]:
    """Reuse Phase 0b's Shiller CAPE monthly history → {`YYYY-MM`: CAPE}. {} on any
    failure (CAPE-bucketing is then reported deferred, never stubbed)."""
    try:
        from .macro_valuation_anchors import _fetch_cape_series
        series, _source = _fetch_cape_series()
        return series or {}
    except Exception as e:
        log.info("macro_tail_risk: CAPE series unavailable for bucketing: %s", e)
        return {}


def _cape_terciles(cape_map: dict[str, float], months: list[str]) -> dict[str, float] | None:
    """Tercile breakpoints (low/mid cutoffs) of CAPE over the supplied months.
    Returns {`lo`: p33, `hi`: p67} or None if too few aligned months."""
    vals = [cape_map[m] for m in months if m in cape_map]
    if len(vals) < 12:
        return None
    arr = np.asarray(vals, dtype=float)
    return {"lo": float(np.percentile(arr, 33.3333)), "hi": float(np.percentile(arr, 66.6667))}


def _cape_bucket_for(value: float, breaks: dict[str, float]) -> str:
    if value <= breaks["lo"]:
        return "low"
    if value >= breaks["hi"]:
        return "high"
    return "mid"


# ── Row builders ───────────────────────────────────────────────────────


def _build_regime_rows(
    monthly_returns: dict[str, float],
    regime_by_month: dict[str, str],
    horizon: int,
) -> list[dict[str, Any]]:
    """One tail row per regime, over the modern overlap where regime + returns
    both exist. Each row carries cape_bucket='all' (the un-bucketed regime read)."""
    months_with_ret = set(monthly_returns)
    anchors_by_regime: dict[str, list[str]] = {}
    for ym, regime in regime_by_month.items():
        if ym in months_with_ret:
            anchors_by_regime.setdefault(regime, []).append(ym)

    rows: list[dict[str, Any]] = []
    for regime, anchors in anchors_by_regime.items():
        fwd = _forward_returns_for_anchors(monthly_returns, anchors, horizon)
        stats = _tail_stats(fwd)
        if stats is None or len(fwd) < _MIN_SAMPLE_N:
            continue
        rows.append({
            "regime": regime,
            "cape_bucket": "all",
            "horizon_months": horizon,
            "max_drawdown": _max_drawdown_over_months(monthly_returns, anchors),
            "sample_n": len(fwd),
            "lookback_years": _lookback_years(anchors),
            **stats,
        })
    return rows


def _build_cape_bucket_rows(
    monthly_returns: dict[str, float],
    regime_by_month: dict[str, str],
    cape_map: dict[str, float],
    horizon: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Best-effort (regime × CAPE-tercile) tail rows. Returns (rows, included).
    `included` is False when CAPE doesn't align cleanly to the regime months — the
    caller then reports cape_bucket deferred (never stubbed)."""
    if not cape_map:
        return [], False

    months_with_ret = set(monthly_returns)
    # Align: months that have a regime, a return, AND a CAPE reading.
    aligned = [
        ym for ym in regime_by_month
        if ym in months_with_ret and ym in cape_map
    ]
    # "Clean" = a meaningful majority of regime+return months also carry CAPE.
    regime_ret_months = [ym for ym in regime_by_month if ym in months_with_ret]
    if not regime_ret_months:
        return [], False
    coverage = len(aligned) / len(regime_ret_months)
    if coverage < 0.8 or len(aligned) < 36:
        return [], False

    breaks = _cape_terciles(cape_map, aligned)
    if breaks is None:
        return [], False

    # Bucket each aligned anchor month, then group by (regime, bucket).
    grouped: dict[tuple[str, str], list[str]] = {}
    for ym in aligned:
        regime = regime_by_month[ym]
        bucket = _cape_bucket_for(cape_map[ym], breaks)
        grouped.setdefault((regime, bucket), []).append(ym)

    rows: list[dict[str, Any]] = []
    for (regime, bucket), anchors in grouped.items():
        fwd = _forward_returns_for_anchors(monthly_returns, anchors, horizon)
        stats = _tail_stats(fwd)
        if stats is None or len(fwd) < _MIN_SAMPLE_N:
            continue
        rows.append({
            "regime": regime,
            "cape_bucket": bucket,
            "horizon_months": horizon,
            "max_drawdown": _max_drawdown_over_months(monthly_returns, anchors),
            "sample_n": len(fwd),
            "lookback_years": _lookback_years(anchors),
            **stats,
        })
    # Only count as "included" if we actually produced bucket rows.
    return rows, bool(rows)


def _build_all_history_row(
    monthly_returns: dict[str, float], horizon: int
) -> dict[str, Any] | None:
    """The regime-AGNOSTIC worst case over the FULL 1926+ series — the
    depression-scale severity number (max drawdown reflects 1929–32). cape_bucket
    is 'all'. None if the series is too short for even one forward window."""
    if not monthly_returns:
        return None
    all_months = sorted(monthly_returns)
    fwd = _forward_returns_for_anchors(monthly_returns, all_months, horizon)
    stats = _tail_stats(fwd)
    max_dd = _max_drawdown_over_months(monthly_returns, all_months)
    if stats is None and max_dd is None:
        return None
    return {
        "regime": _ALL_HISTORY,
        "cape_bucket": "all",
        "horizon_months": horizon,
        "max_drawdown": max_dd,
        "sample_n": len(fwd),
        "lookback_years": _lookback_years(all_months),
        "p05_return": (stats or {}).get("p05_return"),
        "p01_return": (stats or {}).get("p01_return"),
        "expected_shortfall": (stats or {}).get("expected_shortfall"),
    }


# ── Persistence (idempotent: delete + reinsert per region) ─────────────


def _persist(conn, region: str, rows: list[dict[str, Any]]) -> None:
    reg = region.lower()
    conn.execute(text("DELETE FROM macro_tail_risk WHERE region = :r"), {"r": reg})
    for row in rows:
        conn.execute(text("""
            INSERT INTO macro_tail_risk
              (region, regime, cape_bucket, horizon_months,
               p05_return, p01_return, max_drawdown, expected_shortfall,
               sample_n, lookback_years)
            VALUES
              (:region, :regime, :bucket, :horizon,
               :p05, :p01, :mdd, :es, :n, :lb)
        """), {
            "region": reg,
            "regime": row["regime"],
            "bucket": row.get("cape_bucket"),
            "horizon": int(row["horizon_months"]),
            "p05": row.get("p05_return"),
            "p01": row.get("p01_return"),
            "mdd": row.get("max_drawdown"),
            "es": row.get("expected_shortfall"),
            "n": int(row.get("sample_n") or 0),
            "lb": row.get("lookback_years"),
        })


# ── Public batch entry ─────────────────────────────────────────────────


def run_macro_tail_risk(region: str = "us") -> dict:
    """Batch entry. Builds the regime-conditional left-tail rows (on the modern
    regime∩return overlap), the regime-agnostic ALL-HISTORY worst case (full 1926+
    series — the depression-scale number), and the best-effort (regime × CAPE
    tercile) rows. Persists idempotently for `region`.

    Returns ``{ok, rows, regimes, all_history_max_drawdown, cape_bucketed,
    deferred, overlap_years}``. Never raises. No-ops gracefully when the flag is off,
    the market-return history is unreachable, or no regime overlap exists.
    """
    if not MACRO_TAIL_RISK_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        monthly_returns = _market_total_returns()
        if not monthly_returns:
            log.warning("macro_tail_risk: no market-return history, skipping")
            return {"ok": False, "reason": "no_return_history", "rows": 0}

        horizon = TAIL_HORIZON_MONTHS
        all_rows: list[dict[str, Any]] = []
        deferred: list[str] = []

        # ── All-history (regime-agnostic) worst case — always attempted first. ──
        all_hist = _build_all_history_row(monthly_returns, horizon)
        if all_hist:
            all_rows.append(all_hist)

        # ── Regime-conditional tails (modern overlap). ──
        regime_by_month = _regime_month_map()
        regimes: list[str] = []
        overlap_years: float | None = None
        if regime_by_month:
            overlap_months = [ym for ym in regime_by_month if ym in monthly_returns]
            overlap_years = _lookback_years(overlap_months)
            regime_rows = _build_regime_rows(monthly_returns, regime_by_month, horizon)
            if regime_rows:
                all_rows.extend(regime_rows)
                regimes = sorted({r["regime"] for r in regime_rows})

            # ── CAPE-bucket conditioning (best-effort). ──
            cape_map = _cape_month_map()
            cape_rows, cape_included = _build_cape_bucket_rows(
                monthly_returns, regime_by_month, cape_map, horizon
            )
            if cape_rows:
                all_rows.extend(cape_rows)
            if not cape_included:
                deferred.append("cape_bucket")
        else:
            log.info("macro_tail_risk: no regime series — all-history row only")
            deferred.append("regime_conditional")
            deferred.append("cape_bucket")

        if not all_rows:
            log.warning("macro_tail_risk: no usable tail rows, skipping persist")
            return {"ok": False, "reason": "no_tail_rows", "rows": 0,
                    "deferred": deferred}

        from ..db import get_engine
        with get_engine().connect() as conn:
            _persist(conn, region, all_rows)
            try:
                conn.commit()
            except Exception:
                pass

        all_history_max_drawdown = all_hist.get("max_drawdown") if all_hist else None
        log.info(
            "macro_tail_risk: %s — %d rows, regimes=%s, all_history_max_dd=%s, "
            "cape_bucketed=%s, deferred=%s",
            region, len(all_rows), regimes, all_history_max_drawdown,
            "cape_bucket" not in deferred, deferred,
        )
        return {
            "ok": True,
            "rows": len(all_rows),
            "regimes": regimes,
            "all_history_max_drawdown": all_history_max_drawdown,
            "cape_bucketed": "cape_bucket" not in deferred,
            "deferred": deferred,
            "overlap_years": overlap_years,
        }
    except Exception as e:
        log.exception("macro_tail_risk: run failed: %s", e)
        return {"ok": False, "error": str(e)}


# ── Per-read helper (dict | None, never raise) ─────────────────────────


def get_tail_risk(
    regime: str,
    cape_bucket: str | None = None,
    region: str = "us",
) -> dict | None:
    """Look up the tail/crash-risk row for a regime (or ``'all_history'`` for the
    depression-scale worst case), optionally for a CAPE tercile.

    ``cape_bucket=None`` returns the un-bucketed regime row (stored as 'all'); pass
    'high'/'mid'/'low' for the CAPE-conditional row. Returns
      {regime, region, cape_bucket, horizon_months, p05_return, p01_return,
       max_drawdown, expected_shortfall, sample_n, lookback_years}
    or None on miss / error.
    """
    try:
        from ..db import get_engine
        want_bucket = cape_bucket or "all"
        params: dict[str, Any] = {"r": region.lower(), "reg": regime, "b": want_bucket}
        sql = """
            SELECT regime, cape_bucket, horizon_months, p05_return, p01_return,
                   max_drawdown, expected_shortfall, sample_n, lookback_years
            FROM macro_tail_risk
            WHERE region = :r AND regime = :reg AND cape_bucket = :b
            ORDER BY id DESC
            LIMIT 1
        """
        with get_engine().connect() as conn:
            row = conn.execute(text(sql), params).fetchone()
        if not row:
            return None
        return {
            "regime": row[0],
            "region": region.lower(),
            "cape_bucket": row[1],
            "horizon_months": int(row[2]) if row[2] is not None else None,
            "p05_return": float(row[3]) if row[3] is not None else None,
            "p01_return": float(row[4]) if row[4] is not None else None,
            "max_drawdown": float(row[5]) if row[5] is not None else None,
            "expected_shortfall": float(row[6]) if row[6] is not None else None,
            "sample_n": int(row[7]) if row[7] is not None else None,
            "lookback_years": float(row[8]) if row[8] is not None else None,
        }
    except Exception as e:
        log.debug("get_tail_risk(%s, %s) failed: %s", regime, cape_bucket, e)
        return None
