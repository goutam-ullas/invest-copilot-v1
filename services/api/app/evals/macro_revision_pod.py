# app/evals/macro_revision_pod.py
"""macro_revision:v1 — revision-reactive cross-asset sleeve (Dalio-engine P6-B).

Pre-registered: docs/forecasting/prereg-macro-revision-pod-v1.md (declared
before this ran; ONE spec, integer bias map, no decay parameters). Reacts to
availability-bound WEO revisions (historical DBnomics indexed-at dates;
current IMF publication dates) across asset classes: growth revised up -> pro-growth assets;
inflation revised up -> inflation assets. React-and-hold; never anticipates.

Power (declared): ~213 monthly obs but only ~36 independent vintage events ->
Sharpe MDE ~0.66 -> NO alpha claim; diversifier-role bars only.
"""
from __future__ import annotations

import logging
from collections import defaultdict

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)

ASSETS = ("SPY", "TLT", "GLD", "DBC")
BIAS = {
    "SPY": {"gdp_growth": 1.0, "cpi_inflation": -1.0},
    "TLT": {"gdp_growth": -1.0, "cpi_inflation": -1.0},
    "GLD": {"gdp_growth": 0.0, "cpi_inflation": 1.0},
    "DBC": {"gdp_growth": 1.0, "cpi_inflation": 1.0},
}
SUBJECTS = ("gdp_growth", "cpi_inflation")
Z_CLAMP = 2.0
MIN_PRIOR_REVISIONS = 6
COST_BPS = 15.0
REGION = "us"
MACRO_REVISION_MODEL_VERSION = "macro_revision:v1"
MACRO_REVISION_HORIZON_DAYS = 30


# --------------------------------------------------------------------------- #
# Data                                                                        #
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


def revision_events(conn, subject: str) -> list[tuple[str, float]]:
    """[(vintage_date, revision_pp)] ascending — mean of shared current+next-year
    target revisions between adjacent vintages."""
    rows = conn.execute(
        text(
            "SELECT vintage_date, target_period, value FROM macro_expectations "
            "WHERE region=:r AND source='imf_weo' AND subject=:s ORDER BY vintage_date, target_period"
        ),
        {"r": REGION, "s": subject},
    ).fetchall()
    by_vintage: dict[str, dict[int, float]] = defaultdict(dict)
    for v, tp, val in rows:
        by_vintage[str(v)[:10]][int(str(tp)[:4])] = float(val)
    vintages = sorted(by_vintage)
    out: list[tuple[str, float]] = []
    for i in range(1, len(vintages)):
        cur_v, prev_v = vintages[i], vintages[i - 1]
        cur, prev = by_vintage[cur_v], by_vintage[prev_v]
        vy = int(cur_v[:4])
        revs = [cur[y] - prev[y] for y in (vy, vy + 1) if y in cur and y in prev]
        if revs:
            out.append((cur_v, float(np.mean(revs))))
    return out


def signal_at(events_by_subject: dict[str, list[tuple[str, float]]], as_of: str, *, stale_by_one: bool = False) -> dict[str, float]:
    """z per subject at as_of from the latest (or one-stale, for R1) vintage."""
    z: dict[str, float] = {}
    for subject, events in events_by_subject.items():
        past = [e for e in events if e[0] <= as_of]
        idx = len(past) - 1 - (1 if stale_by_one else 0)
        if idx < MIN_PRIOR_REVISIONS:  # needs >= MIN_PRIOR earlier revisions for sigma
            continue
        rev = past[idx][1]
        sigma = float(np.std([r for _, r in past[:idx]]))
        if sigma <= 0:
            continue
        z[subject] = float(np.clip(rev / sigma, -Z_CLAMP, Z_CLAMP))
    return z


def weights_from_z(z: dict[str, float]) -> dict[str, float]:
    raw = {
        a: float(np.clip(sum(BIAS[a].get(k, 0.0) * z.get(k, 0.0) for k in SUBJECTS), -1.0, 1.0))
        for a in ASSETS
    }
    gross = sum(abs(v) for v in raw.values())
    if gross <= 1e-9:
        return {}
    return {a: v / gross for a, v in raw.items() if abs(v) > 1e-9}


# --------------------------------------------------------------------------- #
# Live persist — standalone forward track (CANDIDATE-ADMIT per                #
# result-macro-revision-pod-v1: seals its OWN track, NOT in the multistrat    #
# roster; full roster admission needs the fair-weather delta + operational    #
# evidence pack and is a separate declaration).                               #
# --------------------------------------------------------------------------- #
def persist_revision_book(anchor: str | None = None, *, model_version: str = MACRO_REVISION_MODEL_VERSION,
                          book_type: str = "macro_revision", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the revision-reactive cross-asset book at
    `anchor` from the latest WEO vintages. Write-once sealed. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date

    anchor = anchor or _date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            events = {s: revision_events(conn, s) for s in SUBJECTS}
            z = signal_at(events, anchor)
            weights = weights_from_z(z)
            if not weights:
                return {"ok": False, "error": "flat_or_insufficient_history", "anchor": anchor,
                        "signal_z": z}
            sectors = {a: "cross_asset" for a in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_revision_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "master_plan_status": "research_forward_only_stage7_not_admitted",
            "capital_deployment_authorized": False,
            "n_positions": len(weights), "signal_z": {k: round(v, 3) for k, v in z.items()},
            "weights": {k: round(v, 3) for k, v in weights.items()},
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# --------------------------------------------------------------------------- #
# Backtest (the ONE declared spec)                                            #
# --------------------------------------------------------------------------- #
def backtest(conn, *, stale_by_one: bool = False) -> dict:
    returns = {a: _monthly_returns(conn, a) for a in ASSETS}
    events = {s: revision_events(conn, s) for s in SUBJECTS}
    months = sorted(set.intersection(*(set(r) for r in returns.values())))

    series: list[tuple[str, float]] = []
    prev_w: dict[str, float] = {}
    for i in range(len(months) - 1):
        m, nxt = months[i], months[i + 1]
        anchor = f"{m}-28"
        z = signal_at(events, anchor, stale_by_one=stale_by_one)
        w = weights_from_z(z)
        if not w and not prev_w:
            continue
        gross_ret = sum(wt * returns[a].get(nxt, 0.0) for a, wt in w.items())
        turnover = sum(abs(w.get(a, 0.0) - prev_w.get(a, 0.0)) for a in set(w) | set(prev_w))
        series.append((nxt, gross_ret - COST_BPS / 1e4 * turnover))
        prev_w = w

    if len(series) < 24:
        return {"ok": False, "reason": "insufficient_months", "n": len(series)}
    rets = np.asarray([r for _, r in series])
    ann = float(rets.mean() * 12)
    vol = float(rets.std() * np.sqrt(12)) or 1e-9
    cum = np.cumprod(1 + rets)
    dd = float((cum / np.maximum.accumulate(cum) - 1).min())
    half = len(rets) // 2
    spy = returns["SPY"]
    spy_al = np.asarray([spy.get(m, 0.0) for m, _ in series])

    def _window(lo: str, hi: str):
        vals = [r for m, r in series if lo <= m <= hi]
        return round(float(np.prod([1 + v for v in vals]) - 1), 4) if vals else None

    n_events = sum(len(e) for e in events.values())
    return {
        "ok": True,
        "spec": "macro_revision:v1 (pre-registered, single spec)" + (" [R1 stale placebo]" if stale_by_one else ""),
        "master_plan_status": "research_forward_only_stage7_not_admitted",
        "admission_eligible": False,
        "n_months": len(series),
        "n_vintage_events": n_events,
        "start": series[0][0],
        "end": series[-1][0],
        "net_ann_return": round(ann, 4),
        "net_ann_vol": round(vol, 4),
        "net_sharpe_descriptive": round(ann / vol, 3),
        "max_drawdown": round(dd, 3),
        "h1_mean_ann": round(float(rets[:half].mean() * 12), 4),
        "h2_mean_ann": round(float(rets[half:].mean() * 12), 4),
        "corr_to_spy": round(float(np.corrcoef(rets, spy_al)[0, 1]), 3),
        "crisis_windows": {
            "gfc_tail_2008_11_to_2009_06": _window("2008-11", "2009-06"),
            "covid_2020_02_to_2020_04": _window("2020-02", "2020-04"),
            "bear_2022": _window("2022-01", "2022-12"),
        },
        "series": series,
    }
