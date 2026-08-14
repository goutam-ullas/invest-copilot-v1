# app/evals/country_cycle_pod.py
"""country_cycle:v1 — cycle-conditioned country rotation (Dalio-engine Phase 3, book #1).

Pre-registered: docs/forecasting/prereg-country-cycle-pod-v1.md (declared before
this module ran; ONE spec, no grid). Cross-country monthly L/S: long the 3 most
early-cycle-like countries (easing policy, cool credit, cool inflation), short
the 3 most late-cycle-like, dollar-neutral, hold 1 month, net 15 bps × turnover,
total returns (close_tr).

Diagnostic timing: every signal input is filtered by published_at <= anchor,
but the underlying BIS histories are current revised snapshots with inferred
release lags. This is not historical PIT and cannot support admission. Power
(declared): ~350 monthly anchors -> Sharpe MDE
≈ 0.52 → NO alpha claim; DIVERSIFIER-role admission bars only.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date as date_cls
from datetime import timedelta

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)

ETF_COUNTRY = {
    "SPY": "us", "EWJ": "jp", "EWG": "de", "EWU": "gb", "EWC": "ca", "EWA": "au",
    "EWL": "ch", "EWQ": "fr", "EWP": "es", "EWI": "it", "EWD": "se", "EWH": "hk",
    "EWS": "sg", "EWN": "nl", "EWW": "mx", "EWZ": "br", "EWY": "kr", "EZA": "za",
    "EWM": "my", "EWK": "be", "FXI": "cn", "INDA": "in",
}
EM_3PCT_TARGET = {"cn", "in", "br", "mx", "za", "my"}
TOP_K = 3
COST_BPS = 15.0
MIN_COUNTRIES = 8
MAX_AGE_DAYS = {"policy_rate": 100, "cpi_yoy": 100, "tc_private_pgdp": 400}


# --------------------------------------------------------------------------- #
# Data loading                                                                #
# --------------------------------------------------------------------------- #
def load_signal_panel(conn) -> dict[str, dict[str, list[tuple[str, str, float]]]]:
    """{country: {series: [(obs_date, published_at, value)] ascending}}."""
    rows = conn.execute(
        text(
            "SELECT region, series_id, date, published_at, value FROM macro_country_series "
            "WHERE source='bis' AND series_id IN ('policy_rate','cpi_yoy','tc_private_pgdp') "
            "AND value IS NOT NULL ORDER BY region, series_id, date"
        )
    ).fetchall()
    panel: dict[str, dict[str, list[tuple[str, str, float]]]] = defaultdict(lambda: defaultdict(list))
    for region, sid, d, pub, v in rows:
        panel[region][sid].append((str(d)[:10], str(pub)[:10], float(v)))
    return {c: dict(s) for c, s in panel.items()}


def load_monthly_returns(conn) -> dict[str, dict[str, float]]:
    """{etf: {'YYYY-MM': total return of that month}} from close_tr month-ends."""
    out: dict[str, dict[str, float]] = {}
    for etf in ETF_COUNTRY:
        rows = conn.execute(
            text(
                "SELECT ts, close_tr FROM market_price_daily "
                "WHERE symbol=:s AND close_tr IS NOT NULL ORDER BY ts"
            ),
            {"s": etf},
        ).fetchall()
        month_close: dict[str, float] = {}
        for ts, c in rows:
            month_close[str(ts)[:7]] = float(c)  # last obs per month wins
        months = sorted(month_close)
        out[etf] = {
            months[i]: month_close[months[i]] / month_close[months[i - 1]] - 1.0
            for i in range(1, len(months))
            if month_close[months[i - 1]]
        }
    return out


# --------------------------------------------------------------------------- #
# Signal                                                                      #
# --------------------------------------------------------------------------- #
def _published_series(series: list[tuple[str, str, float]], as_of: str) -> list[tuple[str, float]]:
    return [(d, v) for d, pub, v in series if pub <= as_of]


def _latest_and_offset(series: list[tuple[str, float]], months_back: int) -> tuple[float, float] | None:
    """(latest value, value exactly months_back calendar months earlier) or None."""
    if not series:
        return None
    by_month = {d[:7]: v for d, v in series}
    last = date_cls.fromisoformat(series[-1][0])
    idx = last.year * 12 + last.month - 1 - months_back
    yy, mm = divmod(idx, 12)
    prev = by_month.get(f"{yy:04d}-{mm + 1:02d}")
    if prev is None:
        return None
    return series[-1][1], prev


def _fresh(series: list[tuple[str, float]], as_of: str, max_age_days: int) -> bool:
    if not series:
        return False
    gap = (date_cls.fromisoformat(as_of) - date_cls.fromisoformat(series[-1][0])).days
    return gap <= max_age_days


def country_components(panel_c: dict, as_of: str, country: str) -> dict[str, float]:
    """Declared components for one country at as_of. Missing -> absent key."""
    out: dict[str, float] = {}
    pol = _published_series(panel_c.get("policy_rate", []), as_of)
    if _fresh(pol, as_of, MAX_AGE_DAYS["policy_rate"]):
        pair = _latest_and_offset(pol, 6)
        if pair:
            out["easing_impulse"] = -(pair[0] - pair[1])
    cred = _published_series(panel_c.get("tc_private_pgdp", []), as_of)
    if _fresh(cred, as_of, MAX_AGE_DAYS["tc_private_pgdp"]):
        pair = _latest_and_offset(cred, 36)
        if pair:
            out["credit_coolness"] = -(pair[0] - pair[1])
    cpi = _published_series(panel_c.get("cpi_yoy", []), as_of)
    if _fresh(cpi, as_of, MAX_AGE_DAYS["cpi_yoy"]):
        target = 3.0 if country in EM_3PCT_TARGET else 2.0
        out["inflation_coolness"] = -(cpi[-1][1] - target)
    return out


def cycle_scores(panel: dict, countries: list[str], as_of: str) -> dict[str, float]:
    """Cross-sectional composite: mean of per-component z-scores; >=2 components."""
    comps = {c: country_components(panel.get(c, {}), as_of, c) for c in countries}
    z: dict[str, dict[str, float]] = defaultdict(dict)
    for key in ("easing_impulse", "credit_coolness", "inflation_coolness"):
        vals = {c: comps[c][key] for c in countries if key in comps[c]}
        if len(vals) < 5:
            continue
        arr = np.asarray(list(vals.values()))
        sd = arr.std()
        if sd <= 0:
            continue
        for c, v in vals.items():
            z[c][key] = float((v - arr.mean()) / sd)
    return {c: float(np.mean(list(zz.values()))) for c, zz in z.items() if len(zz) >= 2}


# --------------------------------------------------------------------------- #
# Backtest (the ONE declared spec)                                            #
# --------------------------------------------------------------------------- #
def _month_ends(returns: dict[str, dict[str, float]]) -> list[str]:
    months = sorted({m for r in returns.values() for m in r})
    return months


def _weights_from_scores(scores: dict[str, float], eligible_etfs: dict[str, str]) -> dict[str, float]:
    scored = [(etf, scores[c]) for etf, c in eligible_etfs.items() if c in scores]
    if len(scored) < MIN_COUNTRIES:
        return {}
    ranked = sorted(scored, key=lambda kv: kv[1])
    w: dict[str, float] = {}
    for etf, _ in ranked[-TOP_K:]:
        w[etf] = 1.0 / TOP_K
    for etf, _ in ranked[:TOP_K]:
        w[etf] = -1.0 / TOP_K
    return w


def backtest(conn, *, signal_extra_lag_months: int = 0) -> dict:
    """Run the declared spec. signal_extra_lag_months=6 is the R1 placebo."""
    panel = load_signal_panel(conn)
    returns = load_monthly_returns(conn)
    months = _month_ends(returns)
    countries = sorted(set(ETF_COUNTRY.values()))

    net_series: list[tuple[str, float]] = []
    prev_w: dict[str, float] = {}
    for i in range(len(months) - 1):
        m, m_next = months[i], months[i + 1]
        # anchor = last calendar day of month m
        y, mo = int(m[:4]), int(m[5:7])
        idx = y * 12 + mo - 1 - signal_extra_lag_months
        ay, am = divmod(idx, 12)
        ny, nm = divmod(ay * 12 + am + 1, 12)
        anchor = (date_cls(ny, nm + 1, 1) - timedelta(days=1)).isoformat()
        eligible = {etf: c for etf, c in ETF_COUNTRY.items() if m in returns.get(etf, {}) and m_next in returns.get(etf, {})}
        scores = cycle_scores(panel, [c for c in countries if c in set(eligible.values())], anchor)
        w = _weights_from_scores(scores, eligible)
        if not w:
            prev_w = {}
            continue
        gross = sum(wt * returns[etf].get(m_next, 0.0) for etf, wt in w.items())
        turnover = sum(abs(w.get(e, 0.0) - prev_w.get(e, 0.0)) for e in set(w) | set(prev_w))
        net = gross - COST_BPS / 1e4 * turnover
        net_series.append((m_next, net))
        prev_w = w

    if not net_series:
        return {"ok": False, "reason": "no_months"}
    rets = np.asarray([r for _, r in net_series])
    mean_ann = float(rets.mean() * 12)
    vol_ann = float(rets.std() * np.sqrt(12)) or 1e-9
    cum = np.cumprod(1 + rets)
    dd = float((cum / np.maximum.accumulate(cum) - 1).min())
    half = len(rets) // 2
    spy = returns.get("SPY", {})
    spy_al = np.asarray([spy.get(m, 0.0) for m, _ in net_series])
    corr_spy = float(np.corrcoef(rets, spy_al)[0, 1]) if len(rets) > 24 else None

    def _window(lo: str, hi: str) -> float | None:
        vals = [r for m, r in net_series if lo <= m <= hi]
        return float(np.prod([1 + v for v in vals]) - 1) if vals else None

    return {
        "ok": True,
        "spec": "country_cycle:v1 (pre-registered, single spec)",
        "evidence_classification": "diagnostic_current_vintage_not_admission_eligible",
        "admission_eligible": False,
        "n_months": len(net_series),
        "start": net_series[0][0],
        "end": net_series[-1][0],
        "net_ann_return": round(mean_ann, 4),
        "net_ann_vol": round(vol_ann, 4),
        "net_sharpe_descriptive": round(mean_ann / vol_ann, 3),
        "max_drawdown": round(dd, 3),
        "h1_mean_ann": round(float(rets[:half].mean() * 12), 4),
        "h2_mean_ann": round(float(rets[half:].mean() * 12), 4),
        "corr_to_spy": round(corr_spy, 3) if corr_spy is not None else None,
        "crisis_windows": {
            "gfc_2008_09_to_2009_03": _window("2008-09", "2009-03"),
            "covid_2020_02_to_2020_04": _window("2020-02", "2020-04"),
            "bear_2022": _window("2022-01", "2022-12"),
        },
        "series": net_series,
    }
