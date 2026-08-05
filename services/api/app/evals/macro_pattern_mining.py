# app/evals/macro_pattern_mining.py
"""Atheoretical pattern-mining sweep of the macro data spine.

Spec frozen by docs/forecasting/prereg-macro-pattern-mining-v1.md (declared
BEFORE any correlation was computed). Read this module together with that
document; nothing here may deviate from it.

Classes (the prereg's §3):
  B — cross-country ETF equity returns (1m/3m), monthly predictor panel
  C — realized macro outcomes (Δcpi_yoy 3m, Δpolicy_rate 3m), same predictors
  D — JST annual real equity/bond returns, annual predictor panel
Class A (US time-series → cross-asset) and 12m horizons are EXCLUDED on the
declared power computation and are not implemented.

Statistic: per-date cross-sectional Spearman IC → mean over partition anchors.
Inference: circular moving-block bootstrap over the IC series (L=6 monthly,
L=3 annual, n_boot=4000, seed 20260806). Train screen: BH-FDR q=0.05 over the
pooled computed family + |mean IC| effect floors. Verify: one shot on V1
(train countries × verify time) and V2 (held-out countries × verify time),
one-sided p ≤ 0.05 in the train direction, both required.

Deterministic, numpy-only, zero LLM / zero network. Read-only on the DB.

CLI:
  python -m app.evals.macro_pattern_mining --db /path/to/scratch.db \
      --out /path/to/outdir --stage all
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import os
from collections import defaultdict
from statistics import NormalDist

import numpy as np
from sqlalchemy import create_engine, text

# ------------------------------------------------------------------ constants
SEED = 20260806
N_BOOT = 4000
FDR_Q = 0.05
EFFECT_FLOOR = {"monthly": 0.05, "annual": 0.08}
MIN_CS = {"monthly": 6, "annual": 5}
MIN_ICS = {"monthly": 100, "revision": 36, "annual": 30}
BLOCK_LEN = {"monthly": 6, "annual": 3}

TRAIN_END = "2012-12-31"          # monthly classes (anchor-based split)
REV_TRAIN_END = "2017-12-31"      # WEO-revision predictor family only
VERIFY_START = "2013-01-01"
REV_VERIFY_START = "2018-01-01"
JST_TRAIN_LAST_ANCHOR = 1944      # outcome year <= 1945
JST_VERIFY_FIRST_ANCHOR = 1946
JST_VERIFY_LAST_ANCHOR = 2019
WAR_YEARS = set(range(1914, 1920)) | set(range(1939, 1949))

GRID_START = (1950, 1)
GRID_END = (2026, 7)

ETF_COUNTRY = {
    "SPY": "us", "EWJ": "jp", "EWG": "de", "EWU": "gb", "EWC": "ca",
    "EWA": "au", "EWL": "ch", "EWQ": "fr", "EWP": "es", "EWI": "it",
    "EWD": "se", "EWH": "hk", "EWS": "sg", "EWN": "nl", "EWW": "mx",
    "EWZ": "br", "EWY": "kr", "EZA": "za", "EWM": "my", "EWK": "be",
    "FXI": "cn", "INDA": "in",
}
COUNTRIES_22 = sorted(ETF_COUNTRY.values())
HALF_A = COUNTRIES_22[0::2]   # au br ch de fr hk it kr my se us (train)
HALF_B = COUNTRIES_22[1::2]   # be ca cn es gb in jp mx nl sg za (verify)
COUNTRIES_C = COUNTRIES_22 + ["ea"]          # Class C adds the euro area
HALF_A_C = list(HALF_A)
HALF_B_C = HALF_B + ["ea"]                   # declared: ea appended to half B

ISO2_GPRC = {
    "au": "aus", "be": "bel", "br": "bra", "ca": "can", "ch": "che",
    "cn": "chn", "de": "deu", "es": "esp", "fr": "fra", "gb": "gbr",
    "hk": "hkg", "in": "ind", "it": "ita", "jp": "jpn", "kr": "kor",
    "mx": "mex", "my": "mys", "nl": "nld", "se": "swe", "us": "usa",
    "za": "zaf",  # sg and ea have no GPR country series
}

MONTHLY_SERIES = [
    ("bis", "cpi_yoy"), ("bis", "policy_rate"), ("bis", "credit_gap_bis"),
    ("bis", "dsr_private"), ("bis", "tc_private_pgdp"), ("bis", "tc_govt_pgdp"),
    ("bis", "tc_households_pgdp"), ("bis", "tc_nfc_pgdp"), ("gpr", "gprc"),
]
JST_SERIES = [
    "credit_gdp", "money_gdp", "public_debt_pgdp", "cpi_yoy", "short_rate",
    "long_rate", "term_spread", "house_price_real", "ca_gdp",
    "equity_tr_real_1y",
]
TRANSFORMS = ["level_z", "chg", "accel", "pctile", "xz"]
LAGS_MONTHLY = [0, 3]
LAGS_ANNUAL = [0, 1]
MIN_OBS_Z = {"monthly": 36, "annual": 20}


# ------------------------------------------------------------- date utilities
def _month_iter(start: tuple[int, int], end: tuple[int, int]):
    y, m = start
    while (y, m) <= end:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def month_end(y: int, m: int) -> str:
    return f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"


ANCHORS = [month_end(y, m) for y, m in _month_iter(GRID_START, GRID_END)]
A_IDX = {a: i for i, a in enumerate(ANCHORS)}
NT = len(ANCHORS)


def _anchor_index_for_month(iso: str) -> int | None:
    """Grid index of the month containing iso date; None if outside grid."""
    key = month_end(int(iso[:4]), int(iso[5:7]))
    return A_IDX.get(key)


# ------------------------------------------------------------------ math core
def rank_avg(v: np.ndarray) -> np.ndarray:
    """Average-tie ranks (0-based average positions)."""
    order = np.argsort(v, kind="mergesort")
    sv = v[order]
    ranks = np.empty(len(v), dtype=float)
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and sv[j + 1] == sv[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return ranks


def spearman(x: np.ndarray, y: np.ndarray) -> float | None:
    rx, ry = rank_avg(x), rank_avg(y)
    sx, sy = rx.std(), ry.std()
    if sx == 0 or sy == 0:
        return None
    return float(((rx - rx.mean()) * (ry - ry.mean())).mean() / (sx * sy))


def ic_series(P: np.ndarray, O: np.ndarray, rows: list[int],
              cols: np.ndarray, min_cs: int) -> np.ndarray:
    """Cross-sectional Spearman IC per anchor. P, O: [nc, nt]."""
    out = []
    Pr, Or = P[rows], O[rows]
    for t in cols:
        p, o = Pr[:, t], Or[:, t]
        ok = np.isfinite(p) & np.isfinite(o)
        if int(ok.sum()) < min_cs:
            continue
        ic = spearman(p[ok], o[ok])
        if ic is not None:
            out.append(ic)
    return np.asarray(out, dtype=float)


def block_boot_means(ics: np.ndarray, L: int, n_boot: int,
                     rng: np.random.Generator) -> np.ndarray:
    T = len(ics)
    n_blocks = int(math.ceil(T / L))
    starts = rng.integers(0, T, size=(n_boot, n_blocks))
    idx = (starts[:, :, None] + np.arange(L)[None, None, :]) % T
    idx = idx.reshape(n_boot, -1)[:, :T]
    return ics[idx].mean(axis=1)


def boot_stats(ics: np.ndarray, L: int, seed_key: int,
               direction: float | None = None) -> dict:
    """Two-sided p (train) or one-sided p in `direction` (verify)."""
    rng = np.random.default_rng([SEED, seed_key])
    means = block_boot_means(ics, L, N_BOOT, rng)
    lo, hi = float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))
    se = float(means.std(ddof=1))
    fle = float((means <= 0).mean())
    fge = float((means >= 0).mean())
    p_two = max(2.0 * min(fle, fge), 1.0 / N_BOOT)
    out = {"mean_ic": float(ics.mean()), "n_ics": int(len(ics)),
           "se": se, "ci95": [lo, hi], "p_two": min(p_two, 1.0)}
    if direction is not None:
        p_one = fle if direction > 0 else fge
        out["p_one"] = min(max(p_one, 1.0 / N_BOOT), 1.0)
    return out


def bh_fdr(pvals: list[float], q: float) -> tuple[list[bool], float]:
    """Benjamini-Hochberg. Returns (pass flags, realized p threshold)."""
    m = len(pvals)
    if m == 0:
        return [], 0.0
    order = sorted(range(m), key=lambda i: pvals[i])
    thresh = 0.0
    for rank, idx in enumerate(order, 1):
        if pvals[idx] <= q * rank / m:
            thresh = max(thresh, pvals[idx])
    return [p <= thresh for p in pvals], thresh


# ------------------------------------------------------------------ transforms
def t_level_z(x: np.ndarray, min_obs: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    vals: list[float] = []
    s = s2 = 0.0
    for i, v in enumerate(x):
        if np.isfinite(v):
            vals.append(v)
            s += v
            s2 += v * v
        n = len(vals)
        if np.isfinite(v) and n >= min_obs:
            mu = s / n
            var = (s2 - n * mu * mu) / (n - 1)
            if var > 1e-18:
                out[i] = (v - mu) / math.sqrt(var)
    return out


def t_chg(x: np.ndarray, k: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    out[k:] = x[k:] - x[:-k]
    return out


def t_pctile(x: np.ndarray, min_obs: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    vals: list[float] = []
    for i, v in enumerate(x):
        if np.isfinite(v):
            vals.append(v)
            n = len(vals)
            if n >= min_obs:
                le = sum(1 for w in vals if w <= v)
                out[i] = (le - 1) / (n - 1) if n > 1 else 0.5
    return out


def lag_cols(x: np.ndarray, k: int) -> np.ndarray:
    if k == 0:
        return x
    out = np.full_like(x, np.nan)
    out[:, k:] = x[:, :-k]
    return out


def build_variants(raw: np.ndarray, freq: str, step: int) -> dict[str, np.ndarray]:
    """raw: [nc, nt]. step = 12 (monthly grid) or 3 (annual grid) for chg.
    xz uses the raw level (per-date cross-country z is rank-equivalent to the
    raw level under Spearman; kept as the declared T5)."""
    nc = raw.shape[0]
    if nc == 0:
        return {tr: raw for tr in TRANSFORMS}
    min_obs = MIN_OBS_Z[freq]
    lz = np.vstack([t_level_z(raw[c], min_obs) for c in range(nc)])
    ch = np.vstack([t_chg(raw[c], step) for c in range(nc)])
    ac = np.vstack([t_chg(t_chg(raw[c], step), step) for c in range(nc)])
    pc = np.vstack([t_pctile(raw[c], min_obs) for c in range(nc)])
    return {"level_z": lz, "chg": ch, "accel": ac, "pctile": pc, "xz": raw}


# ------------------------------------------------------------------- loaders
def load_monthly_pit(engine, countries: list[str]) -> dict[tuple[str, str], np.ndarray]:
    """PIT step-function grids for the 9 monthly predictor series."""
    c_idx = {c: i for i, c in enumerate(countries)}
    out: dict[tuple[str, str], np.ndarray] = {}
    with engine.connect() as conn:
        for src, ser in MONTHLY_SERIES:
            grid = np.full((len(countries), NT), np.nan)
            if src == "gpr":
                rows = conn.execute(text(
                    "SELECT series_id, date, value FROM macro_reference_series "
                    "WHERE dataset='gpr' AND series_id LIKE 'gprc_%' "
                    "AND value IS NOT NULL ORDER BY date"
                )).fetchall()
                gprc_iso2 = {v: k for k, v in ISO2_GPRC.items()}
                per: dict[str, list[tuple[str, float]]] = defaultdict(list)
                for sid, d, v in rows:
                    iso2 = gprc_iso2.get(str(sid)[5:])
                    if iso2 in c_idx:
                        per[iso2].append((str(d)[:10], float(v)))
                for iso2, obs in per.items():
                    ci = c_idx[iso2]
                    for d, v in obs:
                        # month-m value available from month-end(m) + 1 month
                        i = _anchor_index_for_month(d)
                        if i is not None and i + 1 < NT:
                            grid[ci, i + 1] = v
                    # forward-fill the step function
                    _ffill_row(grid[ci])
            else:
                rows = conn.execute(text(
                    "SELECT region, date, published_at, value "
                    "FROM macro_country_series WHERE source=:s AND series_id=:sid "
                    "AND value IS NOT NULL ORDER BY region, published_at, date"
                ), {"s": src, "sid": ser}).fetchall()
                per_r: dict[str, list[tuple[str, str, float]]] = defaultdict(list)
                for region, d, pub, v in rows:
                    if region in c_idx:
                        per_r[region].append((str(pub)[:10], str(d)[:10], float(v)))
                for region, obs in per_r.items():
                    ci = c_idx[region]
                    obs.sort()
                    ptr = 0
                    best_date = ""
                    cur = np.nan
                    for t, anchor in enumerate(ANCHORS):
                        while ptr < len(obs) and obs[ptr][0] <= anchor:
                            if obs[ptr][1] >= best_date:
                                best_date = obs[ptr][1]
                                cur = obs[ptr][2]
                            ptr += 1
                        grid[ci, t] = cur
            out[(src, ser)] = grid
    return out


def _ffill_row(row: np.ndarray) -> None:
    cur = np.nan
    for i in range(len(row)):
        if np.isfinite(row[i]):
            cur = row[i]
        else:
            row[i] = cur


def load_etf_returns(engine, countries: list[str]) -> dict[int, np.ndarray]:
    """Forward total returns per horizon on the anchor grid. [nc, nt]."""
    c_idx = {c: i for i, c in enumerate(countries)}
    tr = np.full((len(countries), NT), np.nan)
    syms = ",".join(f"'{s}'" for s in sorted(ETF_COUNTRY))  # constants, no injection
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT symbol, ts, close_tr FROM market_price_daily "
            f"WHERE symbol IN ({syms}) AND close_tr IS NOT NULL "
            "ORDER BY symbol, ts")).fetchall()
    last: dict[tuple[int, int], float] = {}
    for sym, ts, v in rows:
        iso2 = ETF_COUNTRY.get(str(sym))
        if iso2 not in c_idx:
            continue
        i = _anchor_index_for_month(str(ts)[:10])
        if i is not None and float(v) > 0:
            last[(c_idx[iso2], i)] = float(v)   # rows ordered by ts: keep last
    for (ci, i), v in last.items():
        tr[ci, i] = v
    out: dict[int, np.ndarray] = {}
    for h in (1, 3):
        r = np.full_like(tr, np.nan)
        r[:, :NT - h] = tr[:, h:] / tr[:, :NT - h] - 1.0
        out[h] = r
    return out


def load_obs_monthly(engine, countries: list[str], series: str) -> np.ndarray:
    """Raw monthly observations by OBSERVATION date (Class C outcomes)."""
    c_idx = {c: i for i, c in enumerate(countries)}
    grid = np.full((len(countries), NT), np.nan)
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT region, date, value FROM macro_country_series "
            "WHERE source='bis' AND series_id=:sid AND value IS NOT NULL "
            "ORDER BY region, date"
        ), {"sid": series}).fetchall()
    for region, d, v in rows:
        if region in c_idx:
            i = _anchor_index_for_month(str(d)[:10])
            if i is not None:
                grid[c_idx[region], i] = float(v)
    return grid


def load_weo_revision_z(engine, countries: list[str]) -> dict[str, np.ndarray]:
    """Per-country WEO revision z grids (P6-B convention, per prereg §3.1)."""
    c_idx = {c: i for i, c in enumerate(countries)}
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT region, subject, target_period, vintage_date, value "
            "FROM macro_expectations WHERE value IS NOT NULL"
        )).fetchall()
    val: dict[tuple[str, str, str, int], float] = {}
    vintages: set[str] = set()
    for region, subject, tp, vd, v in rows:
        vd = str(vd)[:10]
        vintages.add(vd)
        val[(str(region), str(subject), vd, int(str(tp)[:4]))] = float(v)
    vs = sorted(vintages)
    out: dict[str, np.ndarray] = {}
    for subject in ("gdp_growth", "cpi_inflation"):
        grid = np.full((len(countries), NT), np.nan)
        if not vs:
            out[subject] = grid
            continue
        for region in countries:
            if region not in c_idx:
                continue
            ci = c_idx[region]
            events: list[float] = []
            last_key: tuple[str, int] | None = None
            cur_z = np.nan
            for t, anchor in enumerate(ANCHORS):
                if anchor < vs[0]:
                    continue
                vi = max((i for i, v in enumerate(vs) if v <= anchor), default=-1)
                if vi < 1:
                    continue
                v_cur, v_prev = vs[vi], vs[vi - 1]
                y_target = int(anchor[:4]) + 1
                key = (v_cur, y_target)
                if key != last_key:
                    last_key = key
                    a = val.get((region, subject, v_cur, y_target))
                    b = val.get((region, subject, v_prev, y_target))
                    cur_z = np.nan
                    if a is not None and b is not None:
                        rev = a - b
                        if len(events) >= 6:
                            sd = float(np.std(events, ddof=1))
                            if sd > 1e-12:
                                cur_z = rev / sd
                        events.append(rev)
                grid[ci, t] = cur_z
        out[subject] = grid
    return out


def load_jst(engine) -> tuple[list[str], list[int], dict[str, np.ndarray],
                              dict[str, np.ndarray]]:
    """JST annual predictor panel + outcome arrays."""
    from .macro_template_validation import load_jst_panel
    with engine.connect() as conn:
        panel = load_jst_panel(conn)
    countries = sorted(panel.keys())
    years = list(range(1870, 2021))
    y_idx = {y: i for i, y in enumerate(years)}
    ny = len(years)

    def arr(country: str, sid: str) -> dict[int, float]:
        return panel.get(country, {}).get(sid, {})

    def to_row(d: dict[int, float]) -> np.ndarray:
        row = np.full(ny, np.nan)
        for y, v in d.items():
            if y in y_idx:
                row[y_idx[y]] = v
        return row

    base: dict[str, np.ndarray] = {s: np.full((len(countries), ny), np.nan)
                                   for s in JST_SERIES}
    req = np.full((len(countries), ny), np.nan)
    rbo = np.full((len(countries), ny), np.nan)
    for ci, c in enumerate(countries):
        loans, gdp = arr(c, "total_loans_lcu"), arr(c, "gdp_lcu")
        money, cpi = arr(c, "broad_money_lcu"), arr(c, "cpi_index")
        ca, hp = arr(c, "current_account_lcu"), arr(c, "house_price_index")
        sr, lr = arr(c, "short_rate_pct"), arr(c, "long_rate_pct")
        eq, bo = arr(c, "equity_total_return"), arr(c, "bond_total_return")
        pd_ = arr(c, "public_debt_pgdp")
        cpi_yoy = {y: (cpi[y] / cpi[y - 1] - 1.0) * 100.0
                   for y in cpi if y - 1 in cpi and cpi[y - 1]}
        base["credit_gdp"][ci] = to_row(
            {y: loans[y] / gdp[y] * 100.0 for y in loans if gdp.get(y)})
        base["money_gdp"][ci] = to_row(
            {y: money[y] / gdp[y] * 100.0 for y in money if gdp.get(y)})
        base["public_debt_pgdp"][ci] = to_row(pd_)
        base["cpi_yoy"][ci] = to_row(cpi_yoy)
        base["short_rate"][ci] = to_row(sr)
        base["long_rate"][ci] = to_row(lr)
        base["term_spread"][ci] = to_row(
            {y: lr[y] - sr[y] for y in lr if y in sr})
        base["house_price_real"][ci] = to_row(
            {y: hp[y] / cpi[y] for y in hp if cpi.get(y)})
        base["ca_gdp"][ci] = to_row(
            {y: ca[y] / gdp[y] * 100.0 for y in ca if gdp.get(y)})
        base["equity_tr_real_1y"][ci] = to_row(
            {y: (1.0 + eq[y]) / (1.0 + cpi_yoy[y] / 100.0) - 1.0
             for y in eq if y in cpi_yoy})
        for y in years:
            nxt = y + 1
            if y in WAR_YEARS or nxt in WAR_YEARS:
                continue
            if nxt in eq and nxt in cpi_yoy:
                req[ci, y_idx[y]] = (1.0 + eq[nxt]) / (1.0 + cpi_yoy[nxt] / 100.0) - 1.0
            if nxt in bo and nxt in cpi_yoy:
                rbo[ci, y_idx[y]] = (1.0 + bo[nxt]) / (1.0 + cpi_yoy[nxt] / 100.0) - 1.0
    return countries, years, base, {"eq_real_1y": req, "bond_real_1y": rbo}


# --------------------------------------------------------------- enumeration
def enumerate_tests() -> list[dict]:
    tests: list[dict] = []
    variants_m = [(f"{src}:{ser}", tr, lg)
                  for src, ser in MONTHLY_SERIES for tr in TRANSFORMS
                  for lg in LAGS_MONTHLY]
    variants_m += [(f"weo:rev_{sub}", "rev_z", lg)
                   for sub in ("gdp", "cpi") for lg in LAGS_MONTHLY]
    for name, tr, lg in variants_m:
        fam = "revision" if name.startswith("weo:") else "monthly"
        for h in (1, 3):
            tests.append({"klass": "B", "pred": name, "transform": tr,
                          "lag": lg, "outcome": "cs_etf_ret", "horizon": h,
                          "family": fam, "self_ar": False})
        for oc, base_ser in (("d_cpi_3m", "bis:cpi_yoy"),
                             ("d_policy_3m", "bis:policy_rate")):
            tests.append({"klass": "C", "pred": name, "transform": tr,
                          "lag": lg, "outcome": oc, "horizon": 3,
                          "family": fam, "self_ar": name == base_ser})
    for ser in JST_SERIES:
        for tr in TRANSFORMS:
            for lg in LAGS_ANNUAL:
                for oc in ("eq_real_1y", "bond_real_1y"):
                    tests.append({"klass": "D", "pred": f"jst:{ser}",
                                  "transform": tr, "lag": lg, "outcome": oc,
                                  "horizon": 12, "family": "annual",
                                  "self_ar": False})
    for i, t in enumerate(tests):
        t["test_id"] = (f"{t['klass']}|{t['pred']}|{t['transform']}|"
                        f"l{t['lag']}|{t['outcome']}|h{t['horizon']}")
        t["seed_key"] = i
    return tests


# ------------------------------------------------------------------ pipeline
class MiningData:
    def __init__(self, engine):
        self.pit = load_monthly_pit(engine, COUNTRIES_C)
        self.variant_cache: dict[tuple[str, str], np.ndarray] = {}
        self.etf = load_etf_returns(engine, COUNTRIES_C)
        self.cpi_obs = load_obs_monthly(engine, COUNTRIES_C, "cpi_yoy")
        self.pol_obs = load_obs_monthly(engine, COUNTRIES_C, "policy_rate")
        rev = load_weo_revision_z(engine, COUNTRIES_C)
        self.rev = {"gdp": rev["gdp_growth"], "cpi": rev["cpi_inflation"]}
        (self.jst_countries, self.jst_years,
         self.jst_base, self.jst_out) = load_jst(engine)
        self.jst_variant_cache: dict[tuple[str, str], np.ndarray] = {}
        # Class C outcomes: forward 3m change by observation date
        self.d_cpi = np.full_like(self.cpi_obs, np.nan)
        self.d_cpi[:, :NT - 3] = self.cpi_obs[:, 3:] - self.cpi_obs[:, :NT - 3]
        self.d_pol = np.full_like(self.pol_obs, np.nan)
        self.d_pol[:, :NT - 3] = self.pol_obs[:, 3:] - self.pol_obs[:, :NT - 3]

    def predictor(self, test: dict) -> np.ndarray:
        name, tr, lg = test["pred"], test["transform"], test["lag"]
        if name.startswith("weo:"):
            P = self.rev[name.split("rev_")[1]]
        else:
            src, ser = name.split(":")
            key = (name, tr)
            if key not in self.variant_cache:
                self.variant_cache[key] = build_variants(
                    self.pit[(src, ser)], "monthly", 12)[tr]
            P = self.variant_cache[key]
        return lag_cols(P, lg)

    def jst_predictor(self, test: dict) -> np.ndarray:
        ser = test["pred"].split(":")[1]
        key = (ser, test["transform"])
        if key not in self.jst_variant_cache:
            self.jst_variant_cache[key] = build_variants(
                self.jst_base[ser], "annual", 3)[test["transform"]]
        return lag_cols(self.jst_variant_cache[key], test["lag"])

    def outcome(self, test: dict) -> np.ndarray:
        if test["klass"] == "B":
            return self.etf[test["horizon"]]
        if test["outcome"] == "d_cpi_3m":
            return self.d_cpi
        return self.d_pol


def _partition_cols(test: dict, stage: str) -> np.ndarray:
    if test["klass"] == "D":
        raise ValueError("use _jst_partition_cols")
    train_end = REV_TRAIN_END if test["family"] == "revision" else TRAIN_END
    ver_start = REV_VERIFY_START if test["family"] == "revision" else VERIFY_START
    if stage == "train":
        return np.array([i for i, a in enumerate(ANCHORS) if a <= train_end])
    return np.array([i for i, a in enumerate(ANCHORS) if a >= ver_start])


def _jst_partition_cols(years: list[int], stage: str) -> np.ndarray:
    if stage == "train":
        keep = [i for i, y in enumerate(years)
                if y <= JST_TRAIN_LAST_ANCHOR
                and y not in WAR_YEARS and (y + 1) not in WAR_YEARS]
    else:
        keep = [i for i, y in enumerate(years)
                if JST_VERIFY_FIRST_ANCHOR <= y <= JST_VERIFY_LAST_ANCHOR
                and y not in WAR_YEARS and (y + 1) not in WAR_YEARS]
    return np.array(keep)


def _rows_for(test: dict, data: MiningData, half: str) -> list[int]:
    if test["klass"] == "D":
        cs = sorted(data.jst_countries)
        chosen = cs[0::2] if half == "A" else cs[1::2]
        return [data.jst_countries.index(c) for c in chosen]
    countries = COUNTRIES_C
    if test["klass"] == "B":
        chosen = HALF_A if half == "A" else HALF_B
    else:
        chosen = HALF_A_C if half == "A" else HALF_B_C
    return [countries.index(c) for c in chosen]


def run_one(test: dict, data: MiningData, stage: str, half: str,
            direction: float | None = None) -> dict | None:
    freq = "annual" if test["klass"] == "D" else "monthly"
    if test["klass"] == "D":
        P = data.jst_predictor(test)
        O = data.jst_out[test["outcome"]]
        cols = _jst_partition_cols(data.jst_years, stage)
    else:
        P = data.predictor(test)
        O = data.outcome(test)
        cols = _partition_cols(test, stage)
    rows = _rows_for(test, data, half)
    ics = ic_series(P, O, rows, cols, MIN_CS[freq])
    min_ics = MIN_ICS[test["family"]] if stage == "train" else 12
    if len(ics) < min_ics:
        return None
    return boot_stats(ics, BLOCK_LEN[freq], test["seed_key"],
                      direction=direction)


# ------------------------------------------------------------- stage runners
def stage_train(data: MiningData, out_dir: str) -> list[dict]:
    tests = enumerate_tests()
    ledger: list[dict] = []
    for test in tests:
        st = run_one(test, data, "train", "A")
        row = dict(test)
        if st is None:
            row["status"] = "NOT_COMPUTABLE"
        else:
            row.update({f"train_{k}": v for k, v in st.items()})
            row["status"] = "COMPUTED"
        ledger.append(row)
    computed = [r for r in ledger if r["status"] == "COMPUTED"]
    flags, thresh = bh_fdr([r["train_p_two"] for r in computed], FDR_Q)
    floor = lambda r: EFFECT_FLOOR["annual" if r["klass"] == "D" else "monthly"]
    for r, f in zip(computed, flags):
        r["fdr_pass"] = bool(f)
        r["floor_pass"] = abs(r["train_mean_ic"]) >= floor(r)
        if f and r["floor_pass"]:
            r["status"] = "TRAIN_SURVIVOR"
        elif f:
            r["status"] = "FLOOR_FAIL"
        else:
            r["status"] = "NULL"
    meta = {
        "enumerated": len(tests), "computed": len(computed),
        "not_computable": len(tests) - len(computed),
        "bh_threshold_p": thresh, "fdr_q": FDR_Q,
        "bonferroni_alpha": 0.05 / len(tests),
        "survivors": sum(1 for r in computed if r["status"] == "TRAIN_SURVIVOR"),
    }
    _dump(os.path.join(out_dir, "mining_ckpt_train.json"),
          {"meta": meta, "ledger": ledger})
    return ledger


def stage_verify(data: MiningData, out_dir: str) -> dict:
    ck = _load(os.path.join(out_dir, "mining_ckpt_train.json"))
    ledger = ck["ledger"]
    tests_by_id = {t["test_id"]: t for t in enumerate_tests()}
    for r in ledger:
        if r["status"] != "TRAIN_SURVIVOR":
            continue
        test = tests_by_id[r["test_id"]]
        d = 1.0 if r["train_mean_ic"] > 0 else -1.0
        v1 = run_one(test, data, "verify", "A", direction=d)
        v2 = run_one(test, data, "verify", "B", direction=d)
        r["v1"] = v1
        r["v2"] = v2
        p1 = (v1 is not None and math.copysign(1, v1["mean_ic"]) == d
              and v1["p_one"] <= 0.05)
        p2 = (v2 is not None and math.copysign(1, v2["mean_ic"]) == d
              and v2["p_one"] <= 0.05)
        if p1 and p2:
            r["status"] = "GRADUATED_SELF_AR" if r.get("self_ar") else "GRADUATED"
        elif p1:
            r["status"] = "VERIFY_FAIL_V2"
        elif p2:
            r["status"] = "VERIFY_FAIL_V1"
        else:
            r["status"] = "VERIFY_FAIL_BOTH"
    # achieved-MDE report per the prereg §7
    thresh = ck["meta"]["bh_threshold_p"]
    z_eff = NormalDist().inv_cdf(1 - thresh / 2) if 0 < thresh < 1 else None
    for r in ledger:
        se = r.get("train_se")
        if se and z_eff:
            r["achieved_mde_train"] = (z_eff + 0.8416) * se
    ck["meta"]["bh_z_effective"] = z_eff
    _dump(os.path.join(out_dir, "mining_final.json"), ck)
    return ck


# -------------------------------------------- graduate screens (descriptive)
def _residualize_ranks(p: np.ndarray, c: np.ndarray) -> np.ndarray:
    rp, rc = rank_avg(p), rank_avg(c)
    rc = rc - rc.mean()
    denom = float((rc * rc).sum())
    if denom < 1e-12:
        return rp - rp.mean()
    beta = float(((rp - rp.mean()) * rc).sum()) / denom
    return (rp - rp.mean()) - beta * rc


def residual_ic_series(P, O, C, rows, cols, min_cs) -> np.ndarray:
    out = []
    Pr, Or, Cr = P[rows], O[rows], C[rows]
    for t in cols:
        p, o, c = Pr[:, t], Or[:, t], Cr[:, t]
        ok = np.isfinite(p) & np.isfinite(o) & np.isfinite(c)
        if int(ok.sum()) < min_cs:
            continue
        ic = spearman(_residualize_ranks(p[ok], c[ok]), o[ok])
        if ic is not None:
            out.append(ic)
    return np.asarray(out, dtype=float)


def graduate_screens(data: MiningData, out_dir: str) -> None:
    ck = _load(os.path.join(out_dir, "mining_final.json"))
    tests_by_id = {t["test_id"]: t for t in enumerate_tests()}
    grads = [r for r in ck["ledger"] if r["status"].startswith("GRADUATED")]
    for r in grads:
        test = tests_by_id[r["test_id"]]
        freq = "annual" if test["klass"] == "D" else "monthly"
        if test["klass"] == "D":
            P = data.jst_predictor(test)
            O = data.jst_out[test["outcome"]]
            cols = np.concatenate([_jst_partition_cols(data.jst_years, "train"),
                                   _jst_partition_cols(data.jst_years, "verify")])
            rows = list(range(len(data.jst_countries)))
            mom = data.jst_base["equity_tr_real_1y"]
            carry = data.jst_base["short_rate"]
            stale = lag_cols(data.jst_predictor(test), 1)
        else:
            P = data.predictor(test)
            O = data.outcome(test)
            cols = np.array(range(NT))
            rows = _rows_for(test, data, "A") + _rows_for(test, data, "B")
            # trailing-12m ETF return as the momentum conditioner.
            # tr1[t] is the FORWARD return t -> t+1, so the trailing window at
            # anchor t must end at tr1[t-1] (cum[t-1]/cum[t-13]) — using cum[t]
            # would leak the outcome itself into the conditioner.
            tr1 = data.etf[1]
            cum = np.cumprod(1.0 + np.where(np.isfinite(tr1), tr1, 0.0), axis=1)
            mom = np.full_like(tr1, np.nan)
            mom[:, 13:] = cum[:, 12:-1] / cum[:, :-13] - 1.0
            mom[:, 13:][~np.isfinite(tr1[:, 12:-1])] = np.nan
            carry = data.pit[("bis", "policy_rate")]
            stale = lag_cols(data.predictor(test), 6)
        base = ic_series(P, O, rows, cols, MIN_CS[freq])
        scr: dict = {"full_mean_ic": float(base.mean()) if len(base) else None}
        for label, C in (("momentum", mom), ("carry", carry)):
            ics = residual_ic_series(P, O, C, rows, cols, MIN_CS[freq])
            if len(ics) >= 12:
                st = boot_stats(ics, BLOCK_LEN[freq], test["seed_key"] + 100000)
                keep = (abs(st["mean_ic"]) >= 0.4 * abs(scr["full_mean_ic"] or 0)
                        and st["p_two"] <= 0.05)
                scr[f"resid_{label}"] = {**st, "redundant": not keep}
        ics_stale = ic_series(stale, O, rows, cols, MIN_CS[freq])
        if len(ics_stale) >= 12:
            scr["stale_placebo"] = boot_stats(ics_stale, BLOCK_LEN[freq],
                                              test["seed_key"] + 200000)
        r["screens"] = scr
    _dump(os.path.join(out_dir, "mining_final.json"), ck)


# ---------------------------------------------------------------------- io
def _dump(path: str, obj) -> None:
    class _Enc(json.JSONEncoder):
        def default(self, o):
            if isinstance(o, (np.floating, np.integer)):
                return o.item()
            if isinstance(o, np.ndarray):
                return o.tolist()
            return super().default(o)
    with open(path, "w") as f:
        json.dump(obj, f, cls=_Enc, indent=1)


def _load(path: str):
    with open(path) as f:
        return json.load(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage", default="all",
                    choices=["train", "verify", "screens", "all"])
    args = ap.parse_args()
    engine = create_engine(f"sqlite:///{args.db}")
    os.makedirs(args.out, exist_ok=True)
    data = MiningData(engine)
    if args.stage in ("train", "all"):
        ledger = stage_train(data, args.out)
        n_surv = sum(1 for r in ledger if r["status"] == "TRAIN_SURVIVOR")
        print(f"train: {len(ledger)} enumerated, {n_surv} survivors")
    if args.stage in ("verify", "all"):
        ck = stage_verify(data, args.out)
        counts = defaultdict(int)
        for r in ck["ledger"]:
            counts[r["status"]] += 1
        print("verify:", dict(counts))
    if args.stage in ("screens", "all"):
        graduate_screens(data, args.out)
        print("screens: done")


if __name__ == "__main__":
    main()
