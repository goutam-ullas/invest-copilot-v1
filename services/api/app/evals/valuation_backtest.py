"""Comprehensive valuation quality evaluation.

Computes 7 industry-standard metrics for evaluating whether Dawo's
BUY/SELL/HOLD predictions and upside_pct forecasts predict future returns:

1. Information Coefficient (IC) — Spearman rank correlation
2. Quintile spread — Q5-Q1 realized return spread
3. Multi-horizon hit rate — % of BUY calls beating SPY at 30/90/180/365d
4. Price target MAE — |predicted upside - realized return|
5. Calibration curve — predicted vs realized by bucket
6. Conviction directional accuracy — accuracy by conviction bracket
7. Bias measurement — systematic over/under-prediction

References:
  - Sharpe (1966), Sortino & van der Meer (1991): risk-adjusted returns
  - Grinold-Kahn Fundamental Law: IR = IC x sqrt(Breadth)
  - Bradshaw, Brown et al. (2013): target price accuracy
  - TipRanks, Seeking Alpha Quant, ExtractAlpha methodology
"""
from __future__ import annotations

import json
import logging
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ── Configuration ────────────────────────────────────────────────────────────
_HORIZONS = [30, 90, 180, 365]          # days
_BENCHMARK = "SPY"
_MIN_SAMPLES = 10                        # minimum evaluable records
_MIN_MONTHLY = 5                         # minimum records per month for IC
_CONVICTION_BINS = [(0, 30), (30, 50), (50, 70), (70, 100)]
_UPSIDE_BUCKETS = [(-999, -0.10), (-0.10, 0.0), (0.0, 0.10), (0.10, 0.20), (0.20, 999)]
_UPSIDE_BUCKET_LABELS = ["< -10%", "-10% to 0%", "0% to 10%", "10% to 20%", "> 20%"]
_LIMIT = 500                             # max records to evaluate


# ── Private helpers ──────────────────────────────────────────────────────────

def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _json_loads_safe(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return {}
    return {}


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    """Pure-Python Spearman rank correlation (no scipy)."""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None

    def _ranks(vals: list[float]) -> list[float]:
        sorted_vals = sorted(enumerate(vals), key=lambda t: t[1])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j < n - 1 and sorted_vals[j + 1][1] == sorted_vals[i][1]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                ranks[sorted_vals[k][0]] = avg_rank
            i = j + 1
        return ranks

    rx, ry = _ranks(xs), _ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    dx = sum((rx[i] - mx) ** 2 for i in range(n)) ** 0.5
    dy = sum((ry[i] - my) ** 2 for i in range(n)) ** 0.5
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def _price_on_or_before(prices: list[tuple[str, float]], date_str: str) -> float | None:
    if not prices:
        return None
    dates = [p[0] for p in prices]
    idx = bisect_right(dates, date_str) - 1
    return prices[idx][1] if idx >= 0 else None


def _price_on_or_after(prices: list[tuple[str, float]], date_str: str) -> float | None:
    if not prices:
        return None
    dates = [p[0] for p in prices]
    idx = bisect_left(dates, date_str)
    return prices[idx][1] if idx < len(prices) else None


def _ols_simple(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    """Simple OLS: returns (slope, intercept, r2). No external deps."""
    n = len(xs)
    if n < 2:
        return (0.0, 0.0, 0.0)
    mx = sum(xs) / n
    my = sum(ys) / n
    ss_xx = sum((x - mx) ** 2 for x in xs)
    ss_yy = sum((y - my) ** 2 for y in ys)
    ss_xy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    if ss_xx == 0:
        return (0.0, my, 0.0)
    slope = ss_xy / ss_xx
    intercept = my - slope * mx
    r2 = (ss_xy ** 2) / (ss_xx * ss_yy) if ss_yy > 0 else 0.0
    return (slope, intercept, r2)


# ── Data loading ─────────────────────────────────────────────────────────────

def _fetch_eval_universe(
    eng,
    primary_horizon: int = 90,
) -> list[dict[str, Any]]:
    """Load evaluable Lead Analyst records with forward returns.

    PR-0.4 (Expectations Engine eval hygiene): source switched
    analyst_rankings → analyst_research WITH the model_version filter.
    analyst_rankings is written by multiple pipelines (legacy debate agent,
    automated labelers) and has no model_version column — the flagship
    IC/calibration numbers were pooling legacy rows with LA v2 rows (the
    same F7 bug eval_valuation_accuracy fixed for itself). Also ports
    pit_harvest's liveness filter (symbol must still be priced) and
    day-dedup (latest run per symbol-day) so dropped-coverage tickers and
    prod seed dupes stop polluting the sample.

    Only includes records where run_ts + primary_horizon <= now
    (anti-look-ahead). Returns list of dicts with: symbol, run_ts,
    analyst_view, conviction, upside_pct, entry_price, and forward returns
    at each horizon.
    """
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=primary_horizon)).isoformat()
    # Liveness floor (ported from pit_harvest): require a price row within
    # the last 30 days so dead/delisted symbols stay out of the sample.
    min_exit_ts = (now - timedelta(days=30)).strftime("%Y-%m-%d")

    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT ar.symbol, ar.run_ts, ar.view AS analyst_view, ar.conviction,
                   ar.upside_pct, ar.price_snapshot, ar.target_range,
                   ar.checklist_json
            FROM analyst_research ar
            WHERE ar.run_ts <= :cutoff
              AND ar.model_version = 'lead_analyst:v1'
              AND ar.upside_pct IS NOT NULL
              AND ar.conviction IS NOT NULL
              AND ar.view IN ('POSITIVE', 'NEGATIVE', 'NEUTRAL')
              AND EXISTS (
                  SELECT 1 FROM market_price_daily mpd
                  WHERE mpd.symbol = ar.symbol
                    AND mpd.ts >= :min_exit_ts
              )
            ORDER BY ar.run_ts DESC
            LIMIT :lim
        """), {"cutoff": cutoff, "min_exit_ts": min_exit_ts,
               "lim": _LIMIT}).fetchall()

    if not rows:
        return []

    # Day-dedup (ported from pit_harvest): keep only the latest row per
    # (symbol, calendar day) — prod seeds can produce 300+ dupes/symbol/day.
    _seen: set[tuple[str, str]] = set()
    _deduped = []
    for row in rows:
        key = (str(row[0]), str(row[1])[:10])
        if key in _seen:
            continue
        _seen.add(key)
        _deduped.append(row)
    rows = _deduped

    # Parse rows into records with entry prices
    records: list[dict[str, Any]] = []
    for row in rows:
        symbol = str(row[0])
        run_ts_raw = row[1]
        view = str(row[2])
        conviction = int(row[3]) if row[3] is not None else None
        upside_pct = _safe_float(row[4])
        price_snap = _json_loads_safe(row[5])
        entry_price = _safe_float(price_snap.get("price"))

        if conviction is None or upside_pct is None:
            continue

        # Parse run_ts
        if isinstance(run_ts_raw, str):
            try:
                run_dt = datetime.fromisoformat(run_ts_raw.replace("Z", "+00:00"))
            except Exception:
                continue
        elif isinstance(run_ts_raw, datetime):
            run_dt = run_ts_raw if run_ts_raw.tzinfo else run_ts_raw.replace(tzinfo=timezone.utc)
        else:
            continue

        # Phase 7.12d: extract per-scenario method prices for directional
        # accuracy scoring. base scenario is preferred (matches the blended
        # target); falls back to None when pre-7.5 rows lack the block.
        checklist = _json_loads_safe(row[7])
        psm = (checklist or {}).get("per_scenario_method_prices") or {}
        base_methods = psm.get("base") if isinstance(psm, dict) else None
        method_prices_base: dict[str, float] = {}
        if isinstance(base_methods, dict):
            for mk in ("dcf", "forward_pe", "peer", "consensus", "peg"):
                v = _safe_float(base_methods.get(mk))
                if v is not None and v > 0:
                    method_prices_base[mk] = v

        records.append({
            "symbol": symbol,
            "run_dt": run_dt,
            "run_ts_str": run_dt.strftime("%Y-%m-%d"),
            "analyst_view": view,
            "conviction": conviction,
            "upside_pct": upside_pct,
            "entry_price": entry_price,
            "method_prices_base": method_prices_base,
        })

    if not records:
        return []

    # Batch-fetch prices for all symbols + SPY
    all_syms = list({r["symbol"] for r in records} | {_BENCHMARK})
    min_date = min(r["run_ts_str"] for r in records)
    max_horizon = max(_HORIZONS)
    max_exit = (max(r["run_dt"] for r in records) + timedelta(days=max_horizon)).strftime("%Y-%m-%d")

    prices: dict[str, list[tuple[str, float]]] = defaultdict(list)
    with eng.connect() as conn:
        try:
            sym_binds = ", ".join(f":s{i}" for i in range(len(all_syms)))
            price_rows = conn.execute(
                text(f"""
                    SELECT symbol, ts, close
                    FROM market_price_daily
                    WHERE symbol IN ({sym_binds})
                      AND ts >= :min_d AND ts <= :max_d
                    ORDER BY symbol, ts ASC
                """),
                {**{f"s{i}": s for i, s in enumerate(all_syms)},
                 "min_d": min_date, "max_d": max_exit},
            ).fetchall()
            for pr in price_rows:
                sym = str(pr[0])
                date_str = str(pr[1])[:10]
                close = _safe_float(pr[2])
                if close is not None and close > 0:
                    prices[sym].append((date_str, close))
        except Exception as exc:
            log.warning("_fetch_eval_universe: price batch fetch failed: %s", exc)

    # Compute forward returns for each record at each horizon
    now_dt = datetime.now(timezone.utc)
    enriched: list[dict[str, Any]] = []

    for rec in records:
        sym = rec["symbol"]
        run_dt = rec["run_dt"]
        entry_date = rec["run_ts_str"]

        # Entry price: from price_snapshot or market_price_daily
        entry_price = rec.get("entry_price")
        if entry_price is None or entry_price <= 0:
            entry_price = _price_on_or_before(prices.get(sym, []), entry_date)
        if entry_price is None or entry_price <= 0:
            continue

        rec["entry_price"] = entry_price
        rec["returns"] = {}
        rec["spy_returns"] = {}
        has_any_return = False

        for h in _HORIZONS:
            exit_dt = run_dt + timedelta(days=h)
            if exit_dt > now_dt:
                continue  # not matured yet
            exit_date = exit_dt.strftime("%Y-%m-%d")

            p_exit = _price_on_or_after(prices.get(sym, []), exit_date)
            if p_exit is None:
                continue

            stock_ret = (p_exit - entry_price) / entry_price
            rec["returns"][h] = stock_ret
            has_any_return = True

            # SPY benchmark return
            sp_entry = _price_on_or_before(prices.get(_BENCHMARK, []), entry_date)
            sp_exit = _price_on_or_after(prices.get(_BENCHMARK, []), exit_date)
            if sp_entry and sp_entry > 0 and sp_exit:
                rec["spy_returns"][h] = (sp_exit - sp_entry) / sp_entry

        if has_any_return:
            enriched.append(rec)

    return enriched


# ── Metric 1: Information Coefficient ────────────────────────────────────────

def compute_information_coefficient(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Spearman IC between upside_pct and realized forward returns.

    Computed cross-sectionally per month, then averaged.
    IC > 0.03 is good; ICIR > 0.4 is significant.
    """
    # Group records by month of run_dt
    monthly: dict[str, list[dict]] = defaultdict(list)
    for rec in records:
        if horizon not in rec["returns"]:
            continue
        month_key = rec["run_dt"].strftime("%Y-%m")
        monthly[month_key].append(rec)

    monthly_ics: list[float] = []
    for month, recs in sorted(monthly.items()):
        if len(recs) < _MIN_MONTHLY:
            continue
        xs = [r["upside_pct"] for r in recs]
        ys = [r["returns"][horizon] for r in recs]
        ic = _spearman(xs, ys)
        if ic is not None:
            monthly_ics.append(ic)

    if not monthly_ics:
        return {"ic": None, "icir": None, "n_months": 0, "monthly_ics": [], "skipped": True}

    ic = sum(monthly_ics) / len(monthly_ics)
    # Use sample std (N-1) for ICIR — population std inflates with small N
    std_ic = (sum((x - ic) ** 2 for x in monthly_ics) / max(len(monthly_ics) - 1, 1)) ** 0.5
    icir = ic / std_ic if std_ic > 0 else None

    return {
        "ic": round(ic, 4),
        "icir": round(icir, 3) if icir is not None else None,
        "n_months": len(monthly_ics),
        "monthly_ics": [round(x, 4) for x in monthly_ics],
        "skipped": False,
    }


# ── Metric 2: Quintile Spread ───────────────────────────────────────────────

def compute_quintile_spread(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Sort by upside_pct, divide into quintiles, measure Q5-Q1 spread."""
    evaluable = [r for r in records if horizon in r["returns"]]
    if len(evaluable) < _MIN_SAMPLES:
        return {"spread": None, "monotonic": None, "quintiles": {}, "skipped": True}

    evaluable.sort(key=lambda r: r["upside_pct"])
    n = len(evaluable)

    quintiles: dict[str, dict] = {}
    medians: list[float] = []
    for q in range(5):
        # Evenly distribute remainder across quintiles (no Q5 bloat)
        start = q * n // 5
        end = (q + 1) * n // 5
        bucket = evaluable[start:end]
        rets = [r["returns"][horizon] for r in bucket]
        med = _median(rets)
        label = f"Q{q + 1}"
        quintiles[label] = {
            "count": len(bucket),
            "median_return": round(med, 4) if med is not None else None,
            "avg_upside_pct": round(sum(r["upside_pct"] for r in bucket) / len(bucket), 4),
        }
        if med is not None:
            medians.append(med)

    spread = medians[-1] - medians[0] if len(medians) >= 2 else None
    # Check monotonicity: at least 3 of 4 adjacent pairs increasing
    monotone_pairs = sum(1 for i in range(len(medians) - 1) if medians[i + 1] >= medians[i])
    monotonic = monotone_pairs >= 3 if len(medians) >= 5 else None

    return {
        "spread": round(spread, 4) if spread is not None else None,
        "monotonic": monotonic,
        "quintiles": quintiles,
        "n_evaluated": len(evaluable),
        "skipped": False,
    }


# ── Metric 3: Multi-Horizon Hit Rate ────────────────────────────────────────

def compute_multi_horizon_hit_rate(
    records: list[dict],
) -> dict[str, Any]:
    """% of BUY calls beating SPY at each horizon."""
    buy_records = [r for r in records if r["analyst_view"] == "POSITIVE"]
    result: dict[str, Any] = {}

    for h in _HORIZONS:
        evaluable = [r for r in buy_records if h in r["returns"]]
        if len(evaluable) < _MIN_SAMPLES:
            result[f"{h}d"] = {"hit_rate": None, "evaluated": len(evaluable), "skipped": True}
            continue

        beats = 0
        alphas: list[float] = []
        for r in evaluable:
            stock_ret = r["returns"][h]
            spy_ret = r["spy_returns"].get(h)
            # Beat SPY if available, else beat 0
            beat = stock_ret > spy_ret if spy_ret is not None else stock_ret > 0
            if beat:
                beats += 1
            if spy_ret is not None:
                alphas.append(stock_ret - spy_ret)

        hit_rate = beats / len(evaluable)
        avg_alpha = sum(alphas) / len(alphas) if alphas else None

        result[f"{h}d"] = {
            "hit_rate": round(hit_rate, 4),
            "evaluated": len(evaluable),
            "beats": beats,
            "avg_alpha": round(avg_alpha, 4) if avg_alpha is not None else None,
            "skipped": False,
        }

    return result


# ── Metric 4: Price Target MAE ──────────────────────────────────────────────

def compute_price_target_mae(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Mean absolute error between predicted upside_pct and realized return."""
    evaluable = [r for r in records if horizon in r["returns"]]
    if len(evaluable) < _MIN_SAMPLES:
        return {"mae": None, "mdae": None, "n": len(evaluable), "skipped": True}

    errors = [abs(r["upside_pct"] - r["returns"][horizon]) for r in evaluable]
    mae = sum(errors) / len(errors)
    mdae = _median(errors)

    return {
        "mae": round(mae, 4),
        "mdae": round(mdae, 4) if mdae is not None else None,
        "n": len(evaluable),
        "skipped": False,
    }


# ── Metric 5: Calibration Curve ─────────────────────────────────────────────

def compute_calibration_curve(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Bucket by predicted upside, measure realized return per bucket."""
    evaluable = [r for r in records if horizon in r["returns"]]
    if len(evaluable) < _MIN_SAMPLES:
        return {"slope": None, "r2": None, "buckets": [], "skipped": True}

    buckets: list[dict] = []
    avg_predicted_list: list[float] = []
    avg_realized_list: list[float] = []

    for (lo, hi), label in zip(_UPSIDE_BUCKETS, _UPSIDE_BUCKET_LABELS):
        bucket_recs = [r for r in evaluable if lo <= r["upside_pct"] < hi]
        if not bucket_recs:
            continue
        avg_pred = sum(r["upside_pct"] for r in bucket_recs) / len(bucket_recs)
        avg_real = sum(r["returns"][horizon] for r in bucket_recs) / len(bucket_recs)
        buckets.append({
            "label": label,
            "count": len(bucket_recs),
            "avg_predicted": round(avg_pred, 4),
            "avg_realized": round(avg_real, 4),
        })
        avg_predicted_list.append(avg_pred)
        avg_realized_list.append(avg_real)

    if len(avg_predicted_list) < 2:
        return {"slope": None, "r2": None, "buckets": buckets, "skipped": True}

    slope, intercept, r2 = _ols_simple(avg_predicted_list, avg_realized_list)

    return {
        "slope": round(slope, 4),
        "intercept": round(intercept, 4),
        "r2": round(r2, 4),
        "buckets": buckets,
        "n_buckets": len(buckets),
        "skipped": False,
    }


# ── Metric 6: Conviction Directional Accuracy ───────────────────────────────

def compute_conviction_directional(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Directional accuracy by conviction bracket."""
    evaluable = [r for r in records if horizon in r["returns"]]
    result: dict[str, Any] = {}

    for lo, hi in _CONVICTION_BINS:
        label = f"{lo}-{hi}"
        bucket = [r for r in evaluable if lo <= r["conviction"] < hi]
        if len(bucket) < 3:
            result[label] = {"accuracy": None, "count": len(bucket), "skipped": True}
            continue

        correct = 0
        for r in bucket:
            pred_dir = 1 if r["upside_pct"] > 0 else -1
            real_dir = 1 if r["returns"][horizon] > 0 else -1
            if pred_dir == real_dir:
                correct += 1

        result[label] = {
            "accuracy": round(correct / len(bucket), 4),
            "correct": correct,
            "count": len(bucket),
            "skipped": False,
        }

    return result


# ── Metric 7: Bias Measurement ──────────────────────────────────────────────

def compute_bias_measurement(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Measure systematic prediction bias."""
    evaluable = [r for r in records if horizon in r["returns"]]
    if len(evaluable) < _MIN_SAMPLES:
        return {"mean_bias": None, "median_bias": None, "by_view": {}, "skipped": True}

    biases = [r["upside_pct"] - r["returns"][horizon] for r in evaluable]
    mean_bias = sum(biases) / len(biases)
    median_bias = _median(biases)

    # By view
    by_view: dict[str, dict] = {}
    for view in ("POSITIVE", "NEGATIVE", "NEUTRAL"):
        view_recs = [r for r in evaluable if r["analyst_view"] == view]
        if len(view_recs) < 3:
            continue
        view_biases = [r["upside_pct"] - r["returns"][horizon] for r in view_recs]
        by_view[view] = {
            "mean_bias": round(sum(view_biases) / len(view_biases), 4),
            "count": len(view_recs),
        }

    return {
        "mean_bias": round(mean_bias, 4),
        "median_bias": round(median_bias, 4) if median_bias is not None else None,
        "by_view": by_view,
        "flagged": abs(mean_bias) > 0.15 + 1e-9,
        "n": len(evaluable),
        "skipped": False,
    }


# ── Metric 8: Signal Decay / Half-Life ─────────────────────────────────────

def compute_signal_decay(
    records: list[dict],
) -> dict[str, Any]:
    """Measure how IC degrades over time across horizons (30d, 90d, 180d, 365d).

    Shows whether signals are actionable or stale by the time users see them.
    A good signal has high IC at short horizons that decays gradually.
    Half-life = the horizon where IC drops below 50% of its peak.
    """
    ic_by_horizon: dict[int, float | None] = {}

    for h in _HORIZONS:
        evaluable = [r for r in records if h in r["returns"]]
        if len(evaluable) < _MIN_SAMPLES:
            ic_by_horizon[h] = None
            continue
        xs = [r["upside_pct"] for r in evaluable]
        ys = [r["returns"][h] for r in evaluable]
        ic_val = _spearman(xs, ys)
        ic_by_horizon[h] = round(ic_val, 4) if ic_val is not None else None

    # Find peak IC and half-life
    valid_ics = {h: v for h, v in ic_by_horizon.items() if v is not None}
    peak_horizon: int | None = None
    peak_ic: float | None = None
    half_life: int | None = None

    if valid_ics:
        peak_horizon = max(valid_ics, key=lambda h: valid_ics[h])
        peak_ic = valid_ics[peak_horizon]

        if peak_ic is not None and peak_ic > 0:
            threshold = peak_ic * 0.5
            # Find first horizon after peak where IC drops below 50% of peak
            for h in sorted(valid_ics.keys()):
                if h > peak_horizon and valid_ics[h] < threshold:
                    half_life = h
                    break

    decay_curve = [
        {"horizon_days": h, "ic": v, "n": len([r for r in records if h in r["returns"]])}
        for h, v in sorted(ic_by_horizon.items())
    ]

    return {
        "decay_curve": decay_curve,
        "peak_horizon_days": peak_horizon,
        "peak_ic": peak_ic,
        "half_life_days": half_life,
        "skipped": len(valid_ics) < 2,
    }


# ── Metric 8: Per-method directional accuracy (Phase 7.12d) ──────────────────

def compute_per_method_directional_accuracy(
    records: list[dict], horizon: int = 90
) -> dict[str, Any]:
    """Score each valuation method's directional accuracy vs realized return.

    For each record with method_prices_base (Phase 7.5+ rows only):
      - Compute implied upside per method: (method_price - entry) / entry
      - Compare sign vs realized forward return
      - Aggregate per method: sample_size, hit_rate, bias (mean signed error)

    Informational output — no pass/fail. The intent is to spot systematic
    bias (e.g. "DCF is 8% pessimistic vs realized over 90d") that would
    inform rebalancing _DEFAULT_METHOD_WEIGHTS in analyst_tools.py.
    """
    methods = ("dcf", "forward_pe", "peer", "consensus", "peg")
    buckets: dict[str, dict[str, list]] = {
        m: {"implied_upsides": [], "realized": [], "signed_errors": []}
        for m in methods
    }

    for rec in records:
        mp = rec.get("method_prices_base") or {}
        if not mp:
            continue
        entry = _safe_float(rec.get("entry_price"))
        if entry is None or entry <= 0:
            continue
        realized = rec.get("returns", {}).get(horizon)
        if realized is None:
            continue

        for m in methods:
            pm = mp.get(m)
            if pm is None:
                continue
            implied_upside = (pm - entry) / entry
            buckets[m]["implied_upsides"].append(implied_upside)
            buckets[m]["realized"].append(realized)
            buckets[m]["signed_errors"].append(implied_upside - realized)

    out: dict[str, Any] = {}
    for m, b in buckets.items():
        n = len(b["implied_upsides"])
        if n < 3:
            out[m] = {"sample_size": n, "skipped": True}
            continue
        # Hit rate: directional agreement between predicted and realized
        hits = sum(
            1 for iu, r in zip(b["implied_upsides"], b["realized"])
            if (iu >= 0) == (r >= 0)
        )
        mean_bias = sum(b["signed_errors"]) / n
        mean_abs_err = sum(abs(e) for e in b["signed_errors"]) / n
        out[m] = {
            "sample_size": n,
            "hit_rate": round(hits / n, 4),
            "bias": round(mean_bias, 4),           # positive = method over-predicts
            "mae": round(mean_abs_err, 4),
            "skipped": False,
        }

    total_samples = sum(b["sample_size"] for b in out.values() if isinstance(b, dict))
    return {
        "horizon_days": horizon,
        "total_method_samples": total_samples,
        "methods": out,
        "skipped": total_samples == 0,
    }


# ── Orchestrator ─────────────────────────────────────────────────────────────

def eval_valuation_backtest(primary_horizon: int = 30) -> dict:
    """Run all 7 valuation quality metrics. Returns standard eval result dict.

    Phase 7.20b: lowered default primary_horizon 90→30 days. The historical
    rows aged ≥90d on prod are old NSE tickers from January with no
    upside_pct populated. With 30d horizon, 2979 US-equity rows have real
    predictions and forward returns. Raise back when LA prediction history
    matures past 90 days.
    """
    try:
        eng = get_engine()
        records = _fetch_eval_universe(eng, primary_horizon=primary_horizon)

        if len(records) < _MIN_SAMPLES:
            return {
                "ok": True,
                "passed": None,
                "skipped": True,
                "reason": f"only_{len(records)}_records_need_{_MIN_SAMPLES}",
                "metrics": {"universe_size": len(records)},
                "failures": [],
            }

        # Compute all 8 metrics (7 original + signal decay)
        ic = compute_information_coefficient(records, horizon=primary_horizon)
        quintile = compute_quintile_spread(records, horizon=primary_horizon)
        hit_rates = compute_multi_horizon_hit_rate(records)
        mae = compute_price_target_mae(records, horizon=primary_horizon)
        calibration = compute_calibration_curve(records, horizon=primary_horizon)
        conviction_dir = compute_conviction_directional(records, horizon=primary_horizon)
        bias = compute_bias_measurement(records, horizon=primary_horizon)
        signal_decay = compute_signal_decay(records)
        # Phase 7.12d: per-method directional accuracy (informational).
        per_method = compute_per_method_directional_accuracy(records, horizon=primary_horizon)

        # Determine pass/fail
        failures: list[str] = []

        # IC check
        if ic.get("ic") is not None and ic["ic"] < 0.02:
            failures.append(f"IC={ic['ic']:.4f} < 0.02 threshold")

        # Hit rate check (primary horizon)
        hr_key = f"{primary_horizon}d"
        hr = hit_rates.get(hr_key, {})
        if hr.get("hit_rate") is not None and hr["hit_rate"] < 0.50:
            failures.append(f"Hit rate {hr_key}={hr['hit_rate']:.1%} < 50%")

        # Quintile spread
        if quintile.get("spread") is not None and quintile["spread"] <= 0:
            failures.append(f"Quintile spread={quintile['spread']:.4f} <= 0")

        passed = len(failures) == 0

        return {
            "ok": True,
            "passed": passed,
            "skipped": False,
            "metrics": {
                "information_coefficient": ic,
                "quintile_spread": quintile,
                "hit_rates": hit_rates,
                "price_target_mae": mae,
                "calibration": calibration,
                "conviction_directional": conviction_dir,
                "bias": bias,
                "signal_decay": signal_decay,
                "per_method_accuracy": per_method,
                "universe_size": len(records),
                "primary_horizon_days": primary_horizon,
            },
            "failures": failures,
        }

    except Exception as e:
        log.exception("eval_valuation_backtest failed: %s", e)
        return {"ok": False, "passed": False, "skipped": False, "metrics": {}, "failures": [str(e)]}
