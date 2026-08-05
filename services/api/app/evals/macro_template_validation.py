# app/evals/macro_template_validation.py
"""Dalio-engine Phase 2: template stress-test on the JST macrohistory panel.

Pre-registered protocol: docs/forecasting/prereg-dalio-template-validation-v1.md
(declared before this module was run; tests T1-T5, windows, thresholds, seed).

Epistemic status: DESCRIPTIVE CALIBRATION of historical regularities on
18 advanced economies × ~150 years. NOT an alpha claim, NOT admissible
validation of any trading signal (the power audit caps detectable crisis-EWI
AUROC at ~0.87 given ~8-12 independent crisis clusters — reported against, not
claimed past). Verdicts feed the trust label on `macro_cycle_state` template
priors only.

Data: `macro_reference_series` dataset='jst' (CC BY-NC-SA — INTERNAL ONLY).
All series constructions and the war-year sensitivity split are declared in the
prereg. Deterministic: seed 12345, 1000 cluster-bootstrap draws, numpy only.
"""
from __future__ import annotations

import logging
from collections import defaultdict

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)

SEED = 12345
N_BOOT = 1000
EWI_WINDOW = (1, 5)          # crisis onset within t+1..t+5 (declared)
WAR_YEARS = set(range(1914, 1920)) | set(range(1939, 1949))
INFLATIONARY_CPI_THRESHOLD = 15.0  # max cpi yoy in t..t+3 (declared)


# --------------------------------------------------------------------------- #
# Panel loading + constructions                                               #
# --------------------------------------------------------------------------- #
def load_jst_panel(conn) -> dict[str, dict[str, dict[int, float]]]:
    """{country: {series_id: {year: value}}} from macro_reference_series."""
    rows = conn.execute(
        text(
            "SELECT country, series_id, date, value FROM macro_reference_series "
            "WHERE dataset='jst' AND value IS NOT NULL ORDER BY country, series_id, date"
        )
    ).fetchall()
    panel: dict[str, dict[str, dict[int, float]]] = defaultdict(lambda: defaultdict(dict))
    for country, sid, d, v in rows:
        panel[country][sid][int(str(d)[:4])] = float(v)
    return {c: dict(s) for c, s in panel.items()}


def derive_series(panel: dict) -> dict[str, dict[str, dict[int, float]]]:
    """Adds credit_gdp, real_gdp, cpi_yoy, ngdp_growth, ca_gdp, service_proxy."""
    out: dict[str, dict[str, dict[int, float]]] = {}
    for country, s in panel.items():
        d: dict[str, dict[int, float]] = dict(s)
        loans, gdp, cpi = s.get("total_loans_lcu", {}), s.get("gdp_lcu", {}), s.get("cpi_index", {})
        lt, ca = s.get("long_rate_pct", {}), s.get("current_account_lcu", {})
        d["credit_gdp"] = {y: loans[y] / gdp[y] * 100.0 for y in loans if y in gdp and gdp[y]}
        d["real_gdp"] = {y: gdp[y] / cpi[y] for y in gdp if y in cpi and cpi[y]}
        d["cpi_yoy"] = {
            y: (cpi[y] / cpi[y - 1] - 1.0) * 100.0 for y in cpi if y - 1 in cpi and cpi[y - 1]
        }
        d["ngdp_growth"] = {
            y: (gdp[y] / gdp[y - 1] - 1.0) * 100.0 for y in gdp if y - 1 in gdp and gdp[y - 1]
        }
        d["ca_gdp"] = {y: ca[y] / gdp[y] * 100.0 for y in ca if y in gdp and gdp[y]}
        d["service_proxy"] = {
            y: d["credit_gdp"][y] * lt[y] / 100.0 for y in d["credit_gdp"] if y in lt
        }
        out[country] = d
    return out


def crisis_onsets(panel: dict, exclude_wars: bool = False) -> list[tuple[str, int]]:
    onsets = []
    for country, s in panel.items():
        for y, v in s.get("crisis_flag", {}).items():
            if v >= 1.0 and (not exclude_wars or y not in WAR_YEARS):
                onsets.append((country, y))
    return sorted(onsets)


def _delta(series: dict[int, float], year: int, back: int) -> float | None:
    if year in series and (year - back) in series:
        return series[year] - series[year - back]
    return None


def hamilton_gap_annual(series: dict[int, float], year: int, h: int = 2, lags: int = 2, min_obs: int = 20) -> float | None:
    """One-sided per-point Hamilton projection residual (annual; fit on data <= year)."""
    years = sorted(y for y in series if y <= year)
    if len(years) < min_obs or year not in series:
        return None
    y_map = series
    rows_x, rows_y = [], []
    for t in years:
        past = [y_map.get(t - h - j) for j in range(lags)]
        if any(p is None for p in past):
            continue
        rows_x.append([1.0] + past)
        rows_y.append(y_map[t])
    if len(rows_y) < min_obs // 2:
        return None
    X, Y = np.asarray(rows_x), np.asarray(rows_y)
    try:
        beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    except Exception:
        return None
    past_now = [y_map.get(year - h - j) for j in range(lags)]
    if any(p is None for p in past_now):
        return None
    return float(y_map[year] - (np.asarray([1.0] + past_now) @ beta))


# --------------------------------------------------------------------------- #
# Statistics                                                                  #
# --------------------------------------------------------------------------- #
def auc(labels: list[int], scores: list[float]) -> float | None:
    """Mann-Whitney AUC."""
    pos = [s for l, s in zip(labels, scores) if l == 1]
    neg = [s for l, s in zip(labels, scores) if l == 0]
    if not pos or not neg:
        return None
    all_scores = np.asarray(pos + neg)
    ranks = np.argsort(np.argsort(all_scores)) + 1.0
    # midranks for ties
    order = np.argsort(all_scores, kind="mergesort")
    sorted_scores = all_scores[order]
    midranks = np.empty_like(ranks)
    i = 0
    while i < len(sorted_scores):
        j = i
        while j + 1 < len(sorted_scores) and sorted_scores[j + 1] == sorted_scores[i]:
            j += 1
        midranks[order[i : j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    r_pos = midranks[: len(pos)].sum()
    n1, n0 = len(pos), len(neg)
    return float((r_pos - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def cluster_bootstrap(
    values_by_country: dict[str, list], stat_fn, n_boot: int = N_BOOT, seed: int = SEED
) -> dict:
    """Resample countries with replacement; stat_fn(pooled list) -> float|None."""
    rng = np.random.default_rng(seed)
    countries = sorted(values_by_country)
    point = stat_fn([v for c in countries for v in values_by_country[c]])
    draws = []
    for _ in range(n_boot):
        picked = rng.choice(countries, size=len(countries), replace=True)
        pooled = [v for c in picked for v in values_by_country[c]]
        s = stat_fn(pooled)
        if s is not None:
            draws.append(s)
    if not draws:
        return {"point": point, "ci95": None, "ci68": None, "n_draws": 0}
    arr = np.asarray(draws)
    return {
        "point": point,
        "ci95": [float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))],
        "ci68": [float(np.percentile(arr, 16)), float(np.percentile(arr, 84))],
        "n_draws": len(draws),
    }


def _diff_of_means_p(values_by_country_a: dict, values_by_country_b: dict) -> dict:
    """Cluster-bootstrap two-sided p for mean(A) - mean(B)."""
    rng = np.random.default_rng(SEED)
    countries = sorted(set(values_by_country_a) | set(values_by_country_b))

    def _diff(picked) -> float | None:
        a = [v for c in picked for v in values_by_country_a.get(c, [])]
        b = [v for c in picked for v in values_by_country_b.get(c, [])]
        if not a or not b:
            return None
        return float(np.mean(a) - np.mean(b))

    point = _diff(countries)
    draws = []
    for _ in range(N_BOOT):
        picked = rng.choice(countries, size=len(countries), replace=True)
        d = _diff(picked)
        if d is not None:
            draws.append(d)
    if point is None or not draws:
        return {"diff": point, "p_two_sided": None, "n_draws": len(draws)}
    arr = np.asarray(draws)
    frac_opp = float((arr <= 0).mean()) if point > 0 else float((arr >= 0).mean())
    return {"diff": point, "p_two_sided": min(1.0, 2 * frac_opp), "n_draws": len(draws)}


# --------------------------------------------------------------------------- #
# T1 — archetype event study                                                  #
# --------------------------------------------------------------------------- #
def t1_event_study(panel: dict, exclude_wars: bool) -> dict:
    onsets = crisis_onsets(panel, exclude_wars)
    onset_set = set(onsets)

    crisis_d3, base_d3 = defaultdict(list), defaultdict(list)
    crisis_eq, base_eq = defaultdict(list), defaultdict(list)
    declines, recoveries, debt_bust = defaultdict(list), defaultdict(list), defaultdict(list)

    for country, s in panel.items():
        cg, eq, cpi_yoy, rg = s["credit_gdp"], s.get("equity_total_return", {}), s["cpi_yoy"], s["real_gdp"]
        years = sorted(s.get("gdp_lcu", {}))
        for y in years:
            if exclude_wars and y in WAR_YEARS:
                continue
            d3 = _delta(cg, y, 3)
            eq_real = None
            if all(k in eq and k in cpi_yoy for k in (y, y + 1, y + 2)):
                cum = 1.0
                for k in (y, y + 1, y + 2):
                    cum *= (1.0 + eq[k]) / (1.0 + cpi_yoy[k] / 100.0)
                eq_real = (cum - 1.0) * 100.0
            is_onset = (country, y) in onset_set
            if d3 is not None:
                (crisis_d3 if is_onset else base_d3)[country].append(d3)
            if eq_real is not None:
                (crisis_eq if is_onset else base_eq)[country].append(eq_real)
            if is_onset:
                pk = max((rg.get(k) for k in (y - 1, y) if k in rg), default=None)
                window = [rg[k] for k in range(y, y + 4) if k in rg]
                if pk and window:
                    declines[country].append((min(window) / pk - 1.0) * 100.0)
                    rec = next((k for k in range(1, 11) if rg.get(y + k, 0) >= pk), None)
                    recoveries[country].append(rec if rec is not None else 11)
                d_bust = None
                if y in cg and (y + 3) in cg:
                    d_bust = cg[y + 3] - cg[y]
                if d_bust is not None:
                    debt_bust[country].append(d_bust)

    mean = lambda d: float(np.mean([v for vs in d.values() for v in vs])) if d else None
    return {
        "n_onsets": len(onsets),
        "t1a_credit_runup": {
            "crisis_mean_d3_pp": mean(crisis_d3),
            "baseline_mean_d3_pp": mean(base_d3),
            **_diff_of_means_p(crisis_d3, base_d3),
        },
        "t1b_equity_bust": {
            "crisis_mean_real_3y_pct": mean(crisis_eq),
            "baseline_mean_real_3y_pct": mean(base_eq),
            **_diff_of_means_p(crisis_eq, base_eq),
        },
        "t1c_output_decline_pct": mean(declines),
        "t1d_recovery_years_median": (
            float(np.median([v for vs in recoveries.values() for v in vs])) if recoveries else None
        ),
        "t1e_debt_gdp_change_in_bust_pp": mean(debt_bust),
    }


# --------------------------------------------------------------------------- #
# T2 — crisis EWIs                                                            #
# --------------------------------------------------------------------------- #
def _ewi_dataset(panel: dict, signal_fn, exclude_wars: bool) -> dict[str, list[tuple[int, float]]]:
    """{country: [(label, signal)]} for the declared t+1..t+5 window."""
    onset_years = defaultdict(set)
    for c, y in crisis_onsets(panel, exclude_wars=False):
        onset_years[c].add(y)
    out: dict[str, list[tuple[int, float]]] = defaultdict(list)
    lo, hi = EWI_WINDOW
    for country, s in panel.items():
        for y in sorted(s.get("gdp_lcu", {})):
            if exclude_wars and y in WAR_YEARS:
                continue
            sig = signal_fn(s, y)
            if sig is None:
                continue
            label = int(any((y + k) in onset_years[country] for k in range(lo, hi + 1)))
            out[country].append((label, sig))
    return dict(out)


def t2_ewi(panel: dict, exclude_wars: bool) -> dict:
    signals = {
        "credit_d3": lambda s, y: _delta(s["credit_gdp"], y, 3),
        "hamilton_gap": lambda s, y: hamilton_gap_annual(s["credit_gdp"], y),
        "service_proxy_d3": lambda s, y: _delta(s["service_proxy"], y, 3),
    }
    out = {}
    for name, fn in signals.items():
        ds = _ewi_dataset(panel, fn, exclude_wars)
        stat = cluster_bootstrap(
            ds, lambda pooled: auc([l for l, _ in pooled], [s for _, s in pooled])
        )
        n = sum(len(v) for v in ds.values())
        n_pos = sum(l for v in ds.values() for l, _ in v)
        out[name] = {**stat, "n_country_years": n, "n_positive": n_pos}
    return out


# --------------------------------------------------------------------------- #
# T3 — inflationary vs deflationary discriminator (declared PROXY)            #
# --------------------------------------------------------------------------- #
def t3_discriminator(panel: dict, exclude_wars: bool) -> dict:
    rows = []
    for country, y in crisis_onsets(panel, exclude_wars):
        s = panel[country]
        cpi_win = [s["cpi_yoy"].get(y + k) for k in range(0, 4)]
        cpi_win = [v for v in cpi_win if v is not None]
        if not cpi_win:
            continue
        inflationary = int(max(cpi_win) >= INFLATIONARY_CPI_THRESHOLD)
        ca_pre = [s["ca_gdp"].get(y - k) for k in (1, 2, 3)]
        ca_pre = [v for v in ca_pre if v is not None]
        infl_hist = [s["cpi_yoy"].get(y - k) for k in range(1, 11)]
        infl_hist = [v for v in infl_hist if v is not None]
        rows.append(
            {
                "country": country,
                "year": y,
                "inflationary": inflationary,
                "ca_gdp_pre3": float(np.mean(ca_pre)) if ca_pre else None,
                "cpi_hist10": float(np.mean(infl_hist)) if len(infl_hist) >= 5 else None,
            }
        )
    result = {"n_crises_classified": len(rows), "n_inflationary": sum(r["inflationary"] for r in rows)}
    for feat, direction in (("ca_gdp_pre3", -1.0), ("cpi_hist10", +1.0)):
        sub = [(r["inflationary"], direction * r[feat]) for r in rows if r[feat] is not None]
        if len(sub) >= 10 and 0 < sum(l for l, _ in sub) < len(sub):
            result[feat] = {"auc_toward_inflationary": auc([l for l, _ in sub], [v for _, v in sub]), "n": len(sub)}
        else:
            result[feat] = {"auc_toward_inflationary": None, "n": len(sub)}
    return result


# --------------------------------------------------------------------------- #
# T4 — beautiful-deleveraging condition                                       #
# --------------------------------------------------------------------------- #
def t4_beautiful_deleveraging(panel: dict, exclude_wars: bool) -> dict:
    group_pos, group_neg = defaultdict(list), defaultdict(list)
    for country, y in crisis_onsets(panel, exclude_wars):
        s = panel[country]
        gaps = []
        for k in range(2, 8):
            g = s["ngdp_growth"].get(y + k)
            r = s.get("long_rate_pct", {}).get(y + k)
            if g is not None and r is not None:
                gaps.append(g - r)
        if len(gaps) < 4:
            continue
        d_credit = None
        cg = s["credit_gdp"]
        if (y + 2) in cg and (y + 7) in cg:
            d_credit = cg[y + 7] - cg[y + 2]
        if d_credit is None:
            continue
        (group_pos if float(np.mean(gaps)) > 0 else group_neg)[country].append(d_credit)
    return {
        "n_growth_above_rates": sum(len(v) for v in group_pos.values()),
        "n_growth_below_rates": sum(len(v) for v in group_neg.values()),
        "mean_d_credit_gdp_when_g_gt_r_pp": (
            float(np.mean([v for vs in group_pos.values() for v in vs])) if group_pos else None
        ),
        "mean_d_credit_gdp_when_g_lt_r_pp": (
            float(np.mean([v for vs in group_neg.values() for v in vs])) if group_neg else None
        ),
        **_diff_of_means_p(group_pos, group_neg),
    }


# --------------------------------------------------------------------------- #
# T5 — Dalio 2015 growth projections scoring (inputs supplied by the driver)  #
# --------------------------------------------------------------------------- #
def t5_score_projections(projections: dict[str, float], realized: dict[str, float]) -> dict:
    common = sorted(set(projections) & set(realized))
    if len(common) < 8:
        return {"scoreable": False, "n_common": len(common)}
    p = np.asarray([projections[c] for c in common])
    r = np.asarray([realized[c] for c in common])
    err = r - p
    rank_p = np.argsort(np.argsort(p))
    rank_r = np.argsort(np.argsort(r))
    rank_corr = float(np.corrcoef(rank_p, rank_r)[0, 1])
    return {
        "scoreable": True,
        "n_common": len(common),
        "countries": common,
        "mae_pp": float(np.mean(np.abs(err))),
        "bias_pp": float(np.mean(err)),
        "share_within_1pp": float((np.abs(err) <= 1.0).mean()),
        "share_within_2pp": float((np.abs(err) <= 2.0).mean()),
        "pearson_corr": float(np.corrcoef(p, r)[0, 1]),
        "rank_corr": rank_corr,
        "per_country": {c: {"projected": projections[c], "realized": realized[c]} for c in common},
    }


# --------------------------------------------------------------------------- #
# Driver                                                                      #
# --------------------------------------------------------------------------- #
def run_all(conn) -> dict:
    raw = load_jst_panel(conn)
    panel = derive_series(raw)
    out = {}
    for label, exclude_wars in (("all_years", False), ("ex_war_years", True)):
        out[label] = {
            "t1": t1_event_study(panel, exclude_wars),
            "t2": t2_ewi(panel, exclude_wars),
            "t3": t3_discriminator(panel, exclude_wars),
            "t4": t4_beautiful_deleveraging(panel, exclude_wars),
        }
    out["n_countries"] = len(panel)
    return out
