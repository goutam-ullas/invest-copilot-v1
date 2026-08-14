# app/evals/ewi_hedge_sizing.py
"""ewi_hedge:v1 — crisis-EWI-sized VIXM tail hedge (Dalio-engine Phase 3, book #3).

Pre-registered: docs/forecasting/prereg-ewi-hedge-sizing-v1.md (declared before
this ran; ONE spec, four fixed variants, window-level descriptive metrics —
hedge role, no Sharpe bar, forward monitor arbitrates).

Signal: US LTDC pressure = mean of z(one-sided Hamilton credit gap on BIS US
private credit/GDP) and z(US DSR vs own expanding history). Historical inputs
are current revised snapshots with inferred availability lags, so the backtest
is diagnostic rather than historical PIT. Bands are 0.5x / 1.0x / 1.5x on the
10% always-on VIXM overlay.
"""
from __future__ import annotations

import logging
from datetime import date as date_cls
from datetime import timedelta

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)

BASE_ALLOC = 0.10
COST_BPS = 15.0
STRESS_WINDOWS = {
    "china_2015": ("2015-08", "2016-02"),
    "q4_2018": ("2018-10", "2018-12"),
    "covid_2020": ("2020-02", "2020-04"),
    "bear_2022": ("2022-01", "2022-12"),
}
MAJORS = ("covid_2020", "bear_2022")


# --------------------------------------------------------------------------- #
# Inputs                                                                      #
# --------------------------------------------------------------------------- #
def _monthly_returns(conn, symbol: str) -> dict[str, float]:
    rows = conn.execute(
        text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND close_tr IS NOT NULL ORDER BY ts"),
        {"s": symbol},
    ).fetchall()
    month_close: dict[str, float] = {}
    for ts, c in rows:
        month_close[str(ts)[:7]] = float(c)
    months = sorted(month_close)
    return {
        months[i]: month_close[months[i]] / month_close[months[i - 1]] - 1.0
        for i in range(1, len(months))
        if month_close[months[i - 1]]
    }


def _vix_levels(conn) -> dict[str, float]:
    rows = conn.execute(
        text("SELECT ts, close FROM market_price_daily WHERE symbol='VIX' ORDER BY ts")
    ).fetchall()
    out: dict[str, float] = {}
    for ts, c in rows:
        out[str(ts)[:7]] = float(c)
    return out


def _us_series(conn, series_id: str) -> list[tuple[str, str, float]]:
    rows = conn.execute(
        text(
            "SELECT date, published_at, value FROM macro_country_series "
            "WHERE region='us' AND source='bis' AND series_id=:sid AND value IS NOT NULL ORDER BY date"
        ),
        {"sid": series_id},
    ).fetchall()
    return [(str(d)[:10], str(p)[:10], float(v)) for d, p, v in rows]


def _expanding_z(history: list[float], value: float, min_n: int = 20) -> float | None:
    if len(history) < min_n:
        return None
    arr = np.asarray(history)
    sd = arr.std()
    if sd <= 0:
        return None
    return float((value - arr.mean()) / sd)


def ltdc_pressure_series(conn, months: list[str]) -> dict[str, float | None]:
    """Monthly US LTDC pressure at each month-end anchor (published_at-PIT)."""
    from ..engines.macro_cycle_state import hamilton_gap

    credit = _us_series(conn, "tc_private_pgdp")
    dsr = _us_series(conn, "dsr_private")
    gap_cache: dict[int, float | None] = {}
    out: dict[str, float | None] = {}
    for m in months:
        y, mo = int(m[:4]), int(m[5:7])
        ny, nm = divmod(y * 12 + mo, 12)
        anchor = (date_cls(ny, nm + 1, 1) - timedelta(days=1)).isoformat()
        comps = []
        cred_pub = [(d, v) for d, p, v in credit if p <= anchor]
        if len(cred_pub) >= 40:
            # One-sided: the gap at each historical end point uses only data up
            # to that point (expanding sequence of end-point gaps; cached by
            # series length since credit is quarterly).
            gaps = []
            for k in range(40, len(cred_pub) + 1):
                if k not in gap_cache:
                    hg = hamilton_gap(cred_pub[:k])
                    gap_cache[k] = hg["gap"] if hg else None
                if gap_cache[k] is not None:
                    gaps.append(gap_cache[k])
            if gaps:
                z = _expanding_z(gaps[:-1], gaps[-1])
                if z is not None:
                    comps.append(z)
        dsr_pub = [v for d, p, v in dsr if p <= anchor]
        if len(dsr_pub) >= 21:
            z = _expanding_z(dsr_pub[:-1], dsr_pub[-1])
            if z is not None:
                comps.append(z)
        out[m] = float(np.mean(comps)) if comps else None
    return out


def band_multiplier(pressure: float | None) -> float:
    """Declared bands: < -0.5 -> 0.5x; -0.5..+0.5 inclusive -> 1.0x; > +0.5 -> 1.5x."""
    if pressure is None:
        return 1.0
    if pressure < -0.5:
        return 0.5
    if pressure > 0.5:
        return 1.5
    return 1.0


# --------------------------------------------------------------------------- #
# The four declared variants                                                  #
# --------------------------------------------------------------------------- #
def run(conn) -> dict:
    from .tailhedge_pod import tail_weight

    spy = _monthly_returns(conn, "SPY")
    vixm = _monthly_returns(conn, "VIXM")
    vix = _vix_levels(conn)
    months = sorted(m for m in spy if m in vixm and m >= "2011-02")
    vix_ma = {}
    vix_months = sorted(vix)
    for i, m in enumerate(vix_months):
        window = [vix[k] for k in vix_months[max(0, i - 11) : i + 1]]
        vix_ma[m] = float(np.mean(window))

    pressure = ltdc_pressure_series(conn, months)

    def _series(weight_fn) -> list[tuple[str, float]]:
        out, prev_w = [], 0.0
        for i in range(len(months) - 1):
            m, nxt = months[i], months[i + 1]
            w = weight_fn(m)
            cost = COST_BPS / 1e4 * abs(w - prev_w) * BASE_ALLOC
            r = (1 - BASE_ALLOC * w) * spy[nxt] + BASE_ALLOC * w * vixm[nxt] - cost
            out.append((nxt, r))
            prev_w = w
        return out

    variants = {
        "no_hedge": _series(lambda m: 0.0),
        "always_on": _series(lambda m: 1.0),
        "vix_timed": _series(lambda m: tail_weight(vix.get(m) or 0.0, vix_ma.get(m))),
        "ewi_sized": _series(lambda m: band_multiplier(pressure.get(m))),
    }

    def _stats(series: list[tuple[str, float]]) -> dict:
        rets = np.asarray([r for _, r in series])
        cum = np.cumprod(1 + rets)
        dd = float((cum / np.maximum.accumulate(cum) - 1).min())
        ann = float(rets.mean() * 12)
        vol = float(rets.std() * np.sqrt(12)) or 1e-9
        by_month = dict(series)
        windows = {}
        for name, (lo, hi) in STRESS_WINDOWS.items():
            vals = [r for m, r in series if lo <= m <= hi]
            windows[name] = float(np.prod([1 + v for v in vals]) - 1) if vals else None
        calm = [r for m, r in series if not any(lo <= m <= hi for lo, hi in STRESS_WINDOWS.values())]
        return {
            "ann_return": round(ann, 4),
            "sharpe": round(ann / vol, 3),
            "max_dd": round(dd, 3),
            "windows": {k: (round(v, 4) if v is not None else None) for k, v in windows.items()},
            "calm_ann_return": round(float(np.mean(calm) * 12), 4) if calm else None,
        }

    stats = {k: _stats(v) for k, v in variants.items()}

    # Protection per window = variant window return − no_hedge window return
    protection = {}
    for k in ("always_on", "vix_timed", "ewi_sized"):
        protection[k] = {
            w: round(stats[k]["windows"][w] - stats["no_hedge"]["windows"][w], 4)
            for w in STRESS_WINDOWS
            if stats[k]["windows"][w] is not None and stats["no_hedge"]["windows"][w] is not None
        }
    bleed = {
        k: round(stats["no_hedge"]["calm_ann_return"] - stats[k]["calm_ann_return"], 4)
        for k in ("always_on", "vix_timed", "ewi_sized")
    }
    mult_dist = {}
    for m in months:
        mult = band_multiplier(pressure.get(m))
        mult_dist[mult] = mult_dist.get(mult, 0) + 1

    return {
        "ok": True,
        "spec": "ewi_hedge:v1 (pre-registered)",
        "evidence_classification": "diagnostic_current_vintage_not_admission_eligible",
        "admission_eligible": False,
        "n_months": len(months) - 1,
        "start": months[0],
        "end": months[-1],
        "stats": stats,
        "protection_vs_no_hedge": protection,
        "calm_bleed_ann": bleed,
        "ewi_multiplier_distribution": mult_dist,
        "pressure_sample": {m: (round(pressure[m], 2) if pressure[m] is not None else None)
                            for m in months if m.endswith("-12") or m in ("2020-02", "2022-01")},
    }
