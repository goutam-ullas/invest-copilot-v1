"""Macro history engine — the long-term cycle/regime substrate (Macro Desk Phase 0a).

This is the keystone of the Macro Research Desk: the part an LLM can't fake.
We pull *decades* of FRED history for the regime-driving series, walk it forward
re-classifying each month with the LIVE `macro_regime.classify_regime` ruleset
(so the historical regime labels are consistent with the regime Dawo shows
today), then compute three durable artifacts:

  • EPISODES        — contiguous runs of a single regime → per-regime duration
                      stats (mean / median / p25 / p75). Persisted one row per
                      episode in `macro_regime_episodes`.
  • TRANSITIONS     — empirical P(next regime | current regime) → the transition
                      matrix in `macro_regime_transitions`.
  • BASE RATES      — conditional base rates in `macro_base_rates`, computed as
                      real numerator / denominator over the history. Recessions
                      are ground-truthed against the NBER recession indicator
                      (FRED `USREC`), NOT the classifier's own label, so the
                      "P(recession | signal)" rates are not circular.

`run_macro_history(region)` is the batch entry. Per-read helpers
`get_regime_stats` + `fetch_base_rate` return `dict | None`. Never raises;
no-ops gracefully when FRED is unreachable or returns no data.

Downstream Phases 0c (regime-conditional outcomes) and 0d (Dawo Macro View)
depend on these tables — the base rates must be REAL.
"""
from __future__ import annotations

import logging
import os
import statistics
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ── Feature flag (matches macro_panel convention: WRITE gated, default "1") ──
MACRO_HISTORY_ENABLED = os.getenv(
    "MACRO_HISTORY_ENABLED", "1"
).lower() in ("1", "true", "yes")


# How far back to ask FRED for. RECPROUSM156N goes to 1961, T10Y2Y to 1976,
# USREC to 1854. Asking for "1950-01-01" is harmless — FRED just returns from
# each series' true start. ~70y of monthly data is plenty.
HISTORY_START_DATE = os.getenv("MACRO_HISTORY_START_DATE", "1950-01-01")

# Regimes the classifier can emit (used to seed a complete transition matrix
# even for regimes that never appear in a given history window).
REGIMES = ("expansion", "late_cycle", "recession", "recovery")


# ── FRED history fetch ─────────────────────────────────────────────────


# The regime-driving series macro_regime.classify_regime reads, mapped to the
# FRED ids macro_panel uses, plus the transform needed to match panel keys.
#   recproba       <- RECPROUSM156N  (NY Fed 12-mo-ahead recession prob, %)
#   t10y2y         <- T10Y2Y         (10Y - 2Y spread, %)
#   lei_yoy        <- USPHCI         (coincident activity index → YoY %)
#   bamlh0a0hym2   <- BAMLH0A0HYM2   (HY OAS, %)
#   unrate         <- UNRATE         (unemployment, %)
#   dgs10/dgs2     <- DGS10 / DGS2   (used to derive t10y2y if T10Y2Y is sparse)
_PANEL_SERIES: dict[str, tuple[str, str]] = {
    "recproba": ("RECPROUSM156N", "latest"),
    "t10y2y": ("T10Y2Y", "latest"),
    "lei_yoy": ("USPHCI", "yoy_pct"),
    "bamlh0a0hym2": ("BAMLH0A0HYM2", "latest"),
    "unrate": ("UNRATE", "latest"),
    "dgs10": ("DGS10", "latest"),
    "dgs2": ("DGS2", "latest"),
}

# NBER recession ground-truth (1 = recession month, 0 = not). Used only for the
# base-rate denominators so "P(recession | signal)" is real history, not the
# classifier labelling itself.
_USREC_SERIES = "USREC"


def _fred(series_id: str, api_key: str | None) -> list[dict[str, Any]]:
    """Fetch a full-history FRED series. Returns [{date, value}] or []."""
    try:
        from .macro_sources import fred_client
    except Exception as e:
        log.warning("macro_history: fred_client unavailable: %s", e)
        return []
    resp = fred_client.fetch_series(
        series_id, start_date=HISTORY_START_DATE, api_key=api_key
    )
    if not resp.get("ok"):
        log.warning(
            "macro_history: FRED fetch %s failed: %s",
            series_id, resp.get("reason"),
        )
        return []
    return resp.get("observations") or []


def _month_key(d: str) -> str:
    """Normalise a FRED date to a 'YYYY-MM' month bucket."""
    return str(d)[:7]


def _to_month_map(obs: list[dict[str, Any]]) -> dict[str, float]:
    """Reduce observations to {`YYYY-MM`: value} (last value wins per month)."""
    out: dict[str, float] = {}
    for ob in obs:
        try:
            out[_month_key(ob["date"])] = float(ob["value"])
        except Exception:
            continue
    return out


def _yoy_month_map(obs: list[dict[str, Any]]) -> dict[str, float]:
    """YoY % change per month for a level series (e.g. USPHCI → lei_yoy)."""
    lvl = _to_month_map(obs)
    out: dict[str, float] = {}
    for ym, v in lvl.items():
        try:
            y, m = ym.split("-")
            prior_key = f"{int(y) - 1}-{m}"
            prior = lvl.get(prior_key)
            if prior is not None and prior != 0:
                out[ym] = (v / prior - 1.0) * 100.0
        except Exception:
            continue
    return out


# ── Build the historical regime series ─────────────────────────────────


def _build_regime_series(api_key: str | None) -> tuple[list[tuple[str, str]], dict[str, int]]:
    """Walk FRED history month-by-month, classify each month with the live
    classifier, and return:
      • a chronological list of (month 'YYYY-MM', regime)
      • a {month: usrec} ground-truth map (1 = NBER recession month)
    Returns ([], {}) gracefully when FRED yields nothing.
    """
    from .macro_regime import classify_regime  # live classifier — reused

    # Fetch each driving series as a month → value map.
    maps: dict[str, dict[str, float]] = {}
    for key, (fid, transform) in _PANEL_SERIES.items():
        obs = _fred(fid, api_key)
        if not obs:
            continue
        maps[key] = _yoy_month_map(obs) if transform == "yoy_pct" else _to_month_map(obs)

    if not maps:
        return [], {}

    usrec = _to_month_map(_fred(_USREC_SERIES, api_key))

    # Union of all months we have *any* data for, sorted chronologically.
    months = sorted({ym for m in maps.values() for ym in m})
    if not months:
        return [], {}

    series: list[tuple[str, str]] = []
    for ym in months:
        panel: dict[str, float] = {}
        for key, m in maps.items():
            v = m.get(ym)
            if v is not None:
                panel[key] = v
        # Derive t10y2y from dgs10-dgs2 when the spread series is missing this
        # month but both legs exist (FRED T10Y2Y starts 1976; legs go earlier).
        if "t10y2y" not in panel and "dgs10" in panel and "dgs2" in panel:
            panel["t10y2y"] = panel["dgs10"] - panel["dgs2"]
        # Need at least one regime-driving signal to classify meaningfully.
        if not any(k in panel for k in ("recproba", "t10y2y", "lei_yoy", "bamlh0a0hym2")):
            continue
        res = classify_regime(panel)
        regime = (res or {}).get("regime")
        if regime:
            series.append((ym, regime))

    return series, {ym: int(v) for ym, v in usrec.items()}


def _month_to_date(ym: str, *, end: bool = False) -> str:
    """'YYYY-MM' → ISO date. start = 1st, end = ~last day of month."""
    try:
        y, m = (int(x) for x in ym.split("-"))
    except Exception:
        return ym
    if not end:
        return date(y, m, 1).isoformat()
    nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


# ── Episodes + transitions + base rates ────────────────────────────────


def _compute_episodes(series: list[tuple[str, str]]) -> list[dict]:
    """Collapse the month→regime series into contiguous episodes."""
    episodes: list[dict] = []
    if not series:
        return episodes
    cur_regime = series[0][1]
    start_ym = series[0][0]
    prev_ym = series[0][0]
    for ym, regime in series[1:]:
        if regime != cur_regime:
            episodes.append({
                "regime": cur_regime,
                "start_ym": start_ym,
                "end_ym": prev_ym,
            })
            cur_regime = regime
            start_ym = ym
        prev_ym = ym
    episodes.append({"regime": cur_regime, "start_ym": start_ym, "end_ym": prev_ym})

    for ep in episodes:
        sd = _month_to_date(ep["start_ym"])
        ed = _month_to_date(ep["end_ym"], end=True)
        ep["start_date"] = sd
        ep["end_date"] = ed
        try:
            ep["duration_days"] = (date.fromisoformat(ed) - date.fromisoformat(sd)).days + 1
        except Exception:
            ep["duration_days"] = 0
    return episodes


def _compute_transitions(episodes: list[dict]) -> list[dict]:
    """Empirical P(next regime | current regime) from episode-to-episode
    transitions (episode-level, not month-level — counts how often one regime
    is followed by another)."""
    counts: dict[str, dict[str, int]] = {}
    for a, b in zip(episodes, episodes[1:]):
        fr, to = a["regime"], b["regime"]
        counts.setdefault(fr, {}).setdefault(to, 0)
        counts[fr][to] += 1

    rows: list[dict] = []
    for fr, tos in counts.items():
        total = sum(tos.values())
        for to, c in tos.items():
            rows.append({
                "from_regime": fr,
                "to_regime": to,
                "count": c,
                "prob": round(c / total, 4) if total else None,
            })
    return rows


def _years_span(series: list[tuple[str, str]]) -> float:
    if not series:
        return 0.0
    try:
        s = datetime.strptime(series[0][0], "%Y-%m")
        e = datetime.strptime(series[-1][0], "%Y-%m")
        return round((e - s).days / 365.25, 1)
    except Exception:
        return 0.0


def _recession_within_12m(months: list[str], usrec: dict[str, int], idx: int) -> bool | None:
    """Was there an NBER recession month in (idx, idx+12]? None if the 12-month
    forward window runs off the end of available USREC data."""
    horizon = months[idx + 1: idx + 13]
    if len(horizon) < 1:
        return None
    saw_any = False
    for ym in horizon:
        v = usrec.get(ym)
        if v is None:
            continue
        saw_any = True
        if v == 1:
            return True
    return False if saw_any else None


def _compute_base_rates(
    series: list[tuple[str, str]],
    usrec: dict[str, int],
    api_key: str | None,
) -> list[dict]:
    """Conditional base rates, computed as real numerator/denominator over the
    monthly history. Recession ground-truth = NBER (USREC), not the classifier.

    Conditions computed:
      • curve_inverted_{1,3,6}m -> recession_12m
      • lei_yoy_below_neg2 -> recession_12m
      • hy_oas_above_5 -> recession_12m
      • warning_signal_hit_rate:{curve_inverted,lei_negative,hy_widening}
        (historical hit-rate = P(recession within 12m | signal on this month),
         i.e. how often each warning signal "worked")
    """
    months = [ym for ym, _ in series]
    if not months or not usrec:
        return []

    # Re-fetch the raw driving maps we need for the signal conditions. (Cheap
    # vs. re-classifying; these are the same series already pulled.)
    t10y2y_obs = _fred(_PANEL_SERIES["t10y2y"][0], api_key)
    dgs10_obs = _fred(_PANEL_SERIES["dgs10"][0], api_key)
    dgs2_obs = _fred(_PANEL_SERIES["dgs2"][0], api_key)
    lei_obs = _fred(_PANEL_SERIES["lei_yoy"][0], api_key)
    hy_obs = _fred(_PANEL_SERIES["bamlh0a0hym2"][0], api_key)

    t10y2y = _to_month_map(t10y2y_obs)
    dgs10 = _to_month_map(dgs10_obs)
    dgs2 = _to_month_map(dgs2_obs)
    lei_yoy = _yoy_month_map(lei_obs)
    hy = _to_month_map(hy_obs)

    def curve(ym: str) -> float | None:
        v = t10y2y.get(ym)
        if v is not None:
            return v
        a, b = dgs10.get(ym), dgs2.get(ym)
        return (a - b) if (a is not None and b is not None) else None

    def inverted(ym: str) -> bool:
        c = curve(ym)
        return c is not None and c < 0

    def inverted_for_n_months(idx: int, n: int) -> bool:
        """True if the curve has been inverted for each of the last n months
        (including this one)."""
        window = months[max(0, idx - n + 1): idx + 1]
        if len(window) < n:
            return False
        return all(inverted(ym) for ym in window)

    span_years = _years_span(series)
    rows: list[dict] = []

    def _emit(condition: str, predicate, lookback: float = span_years) -> None:
        num = den = 0
        for i, ym in enumerate(months):
            try:
                if not predicate(i, ym):
                    continue
            except Exception:
                continue
            fut = _recession_within_12m(months, usrec, i)
            if fut is None:
                continue
            den += 1
            if fut:
                num += 1
        rows.append({
            "condition": condition,
            "numerator": num,
            "denominator": den,
            "prob": round(num / den, 4) if den else None,
            "lookback_years": lookback,
        })

    # P(recession within 12m | curve inverted ≥ N months)
    for n in (1, 3, 6):
        _emit(
            f"curve_inverted_{n}m->recession_12m",
            lambda i, ym, n=n: inverted_for_n_months(i, n),
        )

    # P(recession within 12m | LEI YoY < -2%)
    _emit(
        "lei_yoy_below_neg2->recession_12m",
        lambda i, ym: (lei_yoy.get(ym) is not None and lei_yoy[ym] < -2.0),
    )

    # P(recession within 12m | HY OAS > 5%)
    _emit(
        "hy_oas_above_5->recession_12m",
        lambda i, ym: (hy.get(ym) is not None and hy[ym] > 5.0),
    )

    # Warning-signal hit rates (did the signal "work"?). These reuse the same
    # signal definitions classify_regime uses (curve_inverted, lei_negative,
    # hy_widening) so the desk's warnings are calibrated to history.
    _emit(
        "warning_signal_hit_rate:curve_inverted",
        lambda i, ym: inverted(ym),
    )
    _emit(
        "warning_signal_hit_rate:lei_negative",
        lambda i, ym: (lei_yoy.get(ym) is not None and lei_yoy[ym] < 0.0),
    )
    _emit(
        "warning_signal_hit_rate:hy_widening",
        lambda i, ym: (hy.get(ym) is not None and hy[ym] > 4.5),
    )

    return rows


# ── Estrella-Mishkin curve-model forward recession probability ─────────
#
# Ground the curve-based 12-month-ahead recession probability in real history
# instead of inventing a "~15% derived" figure. We fit the canonical
# Estrella-Mishkin logistic model
#
#     P(NBER recession within the next 12 months) = sigmoid(alpha + beta * spread)
#
# where `spread` is the yield-curve slope. The canonical Estrella spread is the
# 10y-3m (DGS10 - DGS3MO); 0a already loads T10Y2Y (10y-2y) for the regime
# classifier + the curve-inversion base rates, so we default to T10Y2Y for
# CONSISTENCY with those existing rates (both then read the same spread). We
# expect beta < 0 — an inverted (negative) curve raises the forward recession
# probability.
#
# Fit is a numpy-only IRLS (iteratively reweighted least squares / Newton-Raphson)
# loop — NO scipy / sklearn / statsmodels (not in the venv). Never raises; returns
# None when there is too little overlapping history to fit.

# Which spread the curve model is fit on. Default T10Y2Y for consistency with the
# existing curve-inversion base rates (both read the same spread). Set to
# "10y3m" to use the canonical Estrella DGS10-DGS3MO spread instead.
CURVE_MODEL_SPREAD = os.getenv("MACRO_CURVE_MODEL_SPREAD", "10y2y").lower()

# Base-rate condition keys the curve model persists into macro_base_rates.
CURVE_FWD_REC_CONDITION = "curve_forward_recession_12m"
CURVE_FWD_REC_ALPHA_CONDITION = "curve_forward_recession_12m:coef_alpha"
CURVE_FWD_REC_BETA_CONDITION = "curve_forward_recession_12m:coef_beta"
CURVE_FWD_REC_ACC_CONDITION = "curve_forward_recession_12m:in_sample_accuracy"


def _sigmoid(z):
    """Numerically stable logistic sigmoid (numpy array in → array out)."""
    import numpy as np

    z = np.asarray(z, dtype=float)
    out = np.empty_like(z)
    pos = z >= 0
    out[pos] = 1.0 / (1.0 + np.exp(-z[pos]))
    ez = np.exp(z[~pos])
    out[~pos] = ez / (1.0 + ez)
    return out


def _fit_logistic_irls(
    x: list[float], y: list[int], *, max_iter: int = 50, tol: float = 1e-8
) -> tuple[float, float, float] | None:
    """Fit P(y=1) = sigmoid(alpha + beta*x) by numpy-only IRLS (Newton-Raphson on
    the logistic log-likelihood). Returns (alpha, beta, in_sample_accuracy) or
    None when the problem is degenerate (too few points, no class variation, or a
    singular Hessian). Never raises."""
    try:
        import numpy as np

        xa = np.asarray(x, dtype=float)
        ya = np.asarray(y, dtype=float)
        n = xa.shape[0]
        # Need enough points AND both classes present for a meaningful fit.
        if n < 24:
            return None
        if ya.min() == ya.max():
            return None
        if np.allclose(xa.min(), xa.max()):
            return None

        # Design matrix [1, x].
        X = np.column_stack([np.ones(n), xa])
        beta = np.zeros(2)  # [alpha, beta]
        ridge = 1e-6  # tiny ridge keeps the Hessian invertible if x is collinear

        # Silence benign intermediate overflow warnings — a Newton step can
        # momentarily blow `eta` up before damping back; `_sigmoid` is stable and
        # we clip below, so the math is correct, just noisy.
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            for _ in range(max_iter):
                # Clip eta to a sane range so exp() can't overflow mid-iteration.
                eta = np.clip(X @ beta, -50.0, 50.0)
                p = _sigmoid(eta)
                p = np.clip(p, 1e-9, 1 - 1e-9)
                w = p * (1.0 - p)
                # Gradient of the log-likelihood and the (negative) Hessian.
                grad = X.T @ (ya - p)
                H = X.T @ (X * w[:, None]) + ridge * np.eye(2)
                try:
                    step = np.linalg.solve(H, grad)
                except Exception:
                    return None
                beta_new = beta + step
                if not np.all(np.isfinite(beta_new)):
                    return None
                if np.max(np.abs(beta_new - beta)) < tol:
                    beta = beta_new
                    break
                beta = beta_new

            alpha_hat, beta_hat = float(beta[0]), float(beta[1])
            if not (np.isfinite(alpha_hat) and np.isfinite(beta_hat)):
                return None

            # In-sample accuracy at a 0.5 threshold (a lightweight sanity number).
            preds = (_sigmoid(np.clip(X @ beta, -50.0, 50.0)) >= 0.5).astype(float)
            acc = float(np.mean(preds == ya))
        return alpha_hat, beta_hat, acc
    except Exception as e:
        log.warning("macro_history: IRLS fit failed: %s", e)
        return None


def _curve_forward_recession(
    series: list[tuple[str, str]],
    usrec: dict[str, int],
    api_key: str | None,
) -> dict | None:
    """Fit the Estrella-Mishkin curve→recession logistic model over the full
    overlapping history and compute the CURRENT 12-month-ahead recession
    probability from the latest spread.

    Returns a dict with everything needed to persist + audit:
      {prob, alpha, beta, in_sample_accuracy, current_spread, spread_label,
       num_uncond, den_uncond, lookback_years}
    or None when there is not enough history to fit. Never raises.
    """
    months = [ym for ym, _ in series]
    if not months or not usrec:
        return None

    # Build the spread month-map. Default T10Y2Y (consistency with the existing
    # curve-inversion base rates); fall back to DGS10-DGS2; optionally the
    # canonical 10y-3m (DGS10 - DGS3MO) when configured + cleanly available.
    t10y2y = _to_month_map(_fred(_PANEL_SERIES["t10y2y"][0], api_key))
    dgs10 = _to_month_map(_fred(_PANEL_SERIES["dgs10"][0], api_key))
    dgs2 = _to_month_map(_fred(_PANEL_SERIES["dgs2"][0], api_key))

    spread_label = "10y2y (T10Y2Y)"
    spread_map: dict[str, float] = {}

    use_10y3m = CURVE_MODEL_SPREAD in ("10y3m", "10y-3m", "dgs3mo")
    dgs3mo: dict[str, float] = {}
    if use_10y3m:
        dgs3mo = _to_month_map(_fred("DGS3MO", api_key))

    if use_10y3m and dgs3mo:
        # Canonical Estrella spread; needs both legs in a month.
        for ym, ten in dgs10.items():
            tre = dgs3mo.get(ym)
            if tre is not None:
                spread_map[ym] = ten - tre
        if spread_map:
            spread_label = "10y3m (DGS10-DGS3MO)"
        else:
            use_10y3m = False  # fall through to T10Y2Y

    if not spread_map:
        # T10Y2Y where present, else DGS10 - DGS2.
        for ym in months:
            v = t10y2y.get(ym)
            if v is None:
                a, b = dgs10.get(ym), dgs2.get(ym)
                v = (a - b) if (a is not None and b is not None) else None
            if v is not None:
                spread_map[ym] = v

    if not spread_map:
        return None

    # Training pairs (spread_t, y_t): y_t = 1 if NBER recession in ANY of t+1..t+12.
    # Use the full ordered set of months for which we have a spread, so the
    # forward window is well-defined.
    spread_months = sorted(spread_map)
    xs: list[float] = []
    ys: list[int] = []
    for i, ym in enumerate(spread_months):
        fut = _recession_within_12m(spread_months, usrec, i)
        if fut is None:
            continue
        xs.append(spread_map[ym])
        ys.append(1 if fut else 0)

    if len(xs) < 24 or not xs:
        return None

    fit = _fit_logistic_irls(xs, ys)
    if fit is None:
        return None
    alpha_hat, beta_hat, acc = fit

    # Current spread = the latest available month's spread.
    current_ym = spread_months[-1]
    current_spread = spread_map[current_ym]
    try:
        import numpy as np

        current_prob = float(_sigmoid(np.array([alpha_hat + beta_hat * current_spread]))[0])
    except Exception:
        return None
    if not (0.0 <= current_prob <= 1.0):
        return None

    # Unconditional reference: how often a recession occurred within 12m at ALL.
    num_uncond = int(sum(ys))
    den_uncond = int(len(ys))

    return {
        "prob": round(current_prob, 4),
        "alpha": round(alpha_hat, 6),
        "beta": round(beta_hat, 6),
        "in_sample_accuracy": round(acc, 4),
        "current_spread": round(float(current_spread), 4),
        "spread_label": spread_label,
        "num_uncond": num_uncond,
        "den_uncond": den_uncond,
        "lookback_years": _years_span(series),
    }


def _persist_curve_forward_recession(conn, region: str, cm: dict) -> None:
    """Persist the curve-model forward recession probability into macro_base_rates
    (no migration — reuses the existing table). One primary row holds the current
    prob; three lightweight extra rows stash alpha / beta / in-sample accuracy in
    the `prob` column so the value is auditable (the table has no JSON column)."""
    reg = region.lower()
    # Idempotent: clear any prior curve-model rows for this region first.
    conn.execute(
        text(
            "DELETE FROM macro_base_rates WHERE region = :r AND condition IN "
            "(:c0, :c1, :c2, :c3)"
        ),
        {
            "r": reg,
            "c0": CURVE_FWD_REC_CONDITION,
            "c1": CURVE_FWD_REC_ALPHA_CONDITION,
            "c2": CURVE_FWD_REC_BETA_CONDITION,
            "c3": CURVE_FWD_REC_ACC_CONDITION,
        },
    )

    def _ins(condition: str, prob: float | None, num: int, den: int) -> None:
        conn.execute(
            text(
                "INSERT INTO macro_base_rates "
                "(region, condition, numerator, denominator, prob, lookback_years) "
                "VALUES (:region, :cond, :num, :den, :prob, :lb)"
            ),
            {
                "region": reg,
                "cond": condition,
                "num": int(num),
                "den": int(den),
                "prob": prob,
                "lb": cm.get("lookback_years"),
            },
        )

    # Primary row: current forward-recession prob; num/den = the historical
    # UNCONDITIONAL recession-within-12m count (for reference).
    _ins(CURVE_FWD_REC_CONDITION, cm["prob"], cm["num_uncond"], cm["den_uncond"])
    # Auditable coefficients + accuracy stashed in `prob` (no JSON column).
    _ins(CURVE_FWD_REC_ALPHA_CONDITION, cm["alpha"], 0, 0)
    _ins(CURVE_FWD_REC_BETA_CONDITION, cm["beta"], 0, 0)
    _ins(CURVE_FWD_REC_ACC_CONDITION, cm["in_sample_accuracy"], 0, 0)


# ── Persistence (idempotent: delete + reinsert per region) ─────────────


def _persist(conn, region: str, episodes: list[dict], transitions: list[dict], base_rates: list[dict]) -> None:
    reg = region.lower()
    conn.execute(text("DELETE FROM macro_regime_episodes WHERE region = :r"), {"r": reg})
    conn.execute(text("DELETE FROM macro_regime_transitions WHERE region = :r"), {"r": reg})
    conn.execute(text("DELETE FROM macro_base_rates WHERE region = :r"), {"r": reg})

    for ep in episodes:
        conn.execute(text("""
            INSERT INTO macro_regime_episodes
              (region, regime, start_date, end_date, duration_days)
            VALUES (:region, :regime, :sd, :ed, :dur)
        """), {
            "region": reg, "regime": ep["regime"],
            "sd": ep["start_date"], "ed": ep["end_date"],
            "dur": int(ep["duration_days"]),
        })

    for tr in transitions:
        conn.execute(text("""
            INSERT INTO macro_regime_transitions
              (region, from_regime, to_regime, count, prob)
            VALUES (:region, :fr, :to, :cnt, :prob)
        """), {
            "region": reg, "fr": tr["from_regime"], "to": tr["to_regime"],
            "cnt": int(tr["count"]), "prob": tr["prob"],
        })

    for br in base_rates:
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES (:region, :cond, :num, :den, :prob, :lb)
        """), {
            "region": reg, "cond": br["condition"],
            "num": int(br["numerator"]), "den": int(br["denominator"]),
            "prob": br["prob"], "lb": br.get("lookback_years"),
        })


# ── Public batch entry ─────────────────────────────────────────────────


def run_macro_history(region: str = "us") -> dict:
    """Batch entry. Pulls decades of FRED history, re-classifies each month with
    the live regime classifier, computes episodes + transition matrix +
    conditional base rates, and persists idempotently for the region.

    Returns {ok, episodes, transitions, base_rates}. Never raises.
    No-ops gracefully ({ok: False, ...}) when disabled, FRED is unreachable, or
    there is no usable history.
    """
    if not MACRO_HISTORY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        api_key = (
            settings.FRED_API_KEY
            if hasattr(settings, "FRED_API_KEY")
            else os.getenv("FRED_API_KEY")
        )

        series, usrec = _build_regime_series(api_key)
        if not series:
            log.warning("macro_history: no usable FRED history, skipping")
            return {"ok": False, "reason": "no_history", "episodes": 0, "transitions": 0, "base_rates": 0}

        episodes = _compute_episodes(series)
        transitions = _compute_transitions(episodes)
        base_rates = _compute_base_rates(series, usrec, api_key)

        # Estrella-Mishkin curve→recession logistic fit (numpy-only IRLS). Best-
        # effort: None when there is too little history. Persisted into
        # macro_base_rates alongside the conditional base rates (no migration).
        curve_model = None
        try:
            curve_model = _curve_forward_recession(series, usrec, api_key)
        except Exception as e:
            log.warning("macro_history: curve forward-recession fit failed: %s", e)

        from ..db import get_engine
        with get_engine().connect() as conn:
            _persist(conn, region, episodes, transitions, base_rates)
            if curve_model is not None:
                try:
                    _persist_curve_forward_recession(conn, region, curve_model)
                except Exception as e:
                    log.warning("macro_history: persist curve model failed: %s", e)
            try:
                conn.commit()
            except Exception:
                pass

        if curve_model is not None:
            log.info(
                "macro_history: curve forward-recession (%s) — prob=%.1f%% "
                "alpha=%.3f beta=%.3f acc=%.2f spread=%.2f",
                curve_model.get("spread_label"),
                (curve_model.get("prob") or 0) * 100,
                curve_model.get("alpha"), curve_model.get("beta"),
                curve_model.get("in_sample_accuracy"), curve_model.get("current_spread"),
            )

        log.info(
            "macro_history: %s — %d episodes, %d transitions, %d base_rates over ~%sy",
            region, len(episodes), len(transitions), len(base_rates), _years_span(series),
        )
        return {
            "ok": True,
            "episodes": len(episodes),
            "transitions": len(transitions),
            "base_rates": len(base_rates),
            "curve_forward_recession_prob": (curve_model or {}).get("prob"),
        }
    except Exception as e:
        log.exception("macro_history: run failed: %s", e)
        return {"ok": False, "error": str(e)}


# ── Per-read helpers (dict | None, never raise) ────────────────────────


def get_regime_stats(regime: str, region: str = "us") -> dict | None:
    """Duration stats for a regime + what historically follows it.

    Returns:
      {
        regime, region, n_episodes,
        duration_days: {mean, median, p25, p75, min, max},
        follows: [{to_regime, count, prob}, ...]  (sorted by prob desc)
      }
    None on empty / error.
    """
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            rows = conn.execute(text("""
                SELECT duration_days FROM macro_regime_episodes
                WHERE region = :r AND regime = :reg
            """), {"r": region.lower(), "reg": regime}).fetchall()
            if not rows:
                return None
            durations = sorted(int(x[0]) for x in rows if x[0] is not None)
            if not durations:
                return None

            trows = conn.execute(text("""
                SELECT to_regime, count, prob FROM macro_regime_transitions
                WHERE region = :r AND from_regime = :reg
                ORDER BY prob DESC NULLS LAST
            """), {"r": region.lower(), "reg": regime}).fetchall() if conn.engine.dialect.name != "sqlite" else conn.execute(text("""
                SELECT to_regime, count, prob FROM macro_regime_transitions
                WHERE region = :r AND from_regime = :reg
                ORDER BY prob DESC
            """), {"r": region.lower(), "reg": regime}).fetchall()

        n = len(durations)
        def _pct(p: float) -> float:
            if n == 1:
                return float(durations[0])
            idx = min(n - 1, max(0, int(round(p * (n - 1)))))
            return float(durations[idx])

        return {
            "regime": regime,
            "region": region.lower(),
            "n_episodes": n,
            "duration_days": {
                "mean": round(statistics.mean(durations), 1),
                "median": round(statistics.median(durations), 1),
                "p25": _pct(0.25),
                "p75": _pct(0.75),
                "min": durations[0],
                "max": durations[-1],
            },
            "follows": [
                {"to_regime": r[0], "count": int(r[1]), "prob": float(r[2]) if r[2] is not None else None}
                for r in trows
            ],
        }
    except Exception as e:
        log.debug("get_regime_stats(%s) failed: %s", regime, e)
        return None


def fetch_base_rate(condition: str, region: str = "us") -> dict | None:
    """Look up a single conditional base rate by its condition key.
    Returns {condition, region, numerator, denominator, prob, lookback_years}
    or None on miss / error."""
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            row = conn.execute(text("""
                SELECT condition, numerator, denominator, prob, lookback_years
                FROM macro_base_rates
                WHERE region = :r AND condition = :c
                ORDER BY id DESC LIMIT 1
            """), {"r": region.lower(), "c": condition}).fetchone()
        if not row:
            return None
        return {
            "condition": row[0],
            "region": region.lower(),
            "numerator": int(row[1]) if row[1] is not None else None,
            "denominator": int(row[2]) if row[2] is not None else None,
            "prob": float(row[3]) if row[3] is not None else None,
            "lookback_years": float(row[4]) if row[4] is not None else None,
        }
    except Exception as e:
        log.debug("fetch_base_rate(%s) failed: %s", condition, e)
        return None


def get_forward_recession_prob(region: str = "us") -> dict | None:
    """Read the stored Estrella-Mishkin curve-model 12-month-AHEAD recession
    probability + its fitted coefficients.

    Returns ``{prob, alpha, beta, in_sample_accuracy, as_of, lookback_years}``
    (prob on a 0..1 fraction scale, e.g. 0.12 = 12%) or None on miss / error.
    Never raises."""
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            rows = conn.execute(text("""
                SELECT condition, prob, lookback_years, created_at
                FROM macro_base_rates
                WHERE region = :r AND condition IN (:c0, :c1, :c2, :c3)
                ORDER BY id DESC
            """), {
                "r": region.lower(),
                "c0": CURVE_FWD_REC_CONDITION,
                "c1": CURVE_FWD_REC_ALPHA_CONDITION,
                "c2": CURVE_FWD_REC_BETA_CONDITION,
                "c3": CURVE_FWD_REC_ACC_CONDITION,
            }).fetchall()
        if not rows:
            return None
        # Latest value per condition (rows are ORDER BY id DESC → first wins).
        vals: dict[str, float | None] = {}
        as_of = None
        for cond, prob, _lb, created in rows:
            if cond not in vals:
                vals[cond] = float(prob) if prob is not None else None
            if cond == CURVE_FWD_REC_CONDITION and as_of is None:
                as_of = str(created) if created is not None else None
        prob = vals.get(CURVE_FWD_REC_CONDITION)
        if prob is None:
            return None
        lb = None
        for cond, _prob, lookback, _created in rows:
            if cond == CURVE_FWD_REC_CONDITION:
                lb = float(lookback) if lookback is not None else None
                break
        return {
            "prob": prob,
            "alpha": vals.get(CURVE_FWD_REC_ALPHA_CONDITION),
            "beta": vals.get(CURVE_FWD_REC_BETA_CONDITION),
            "in_sample_accuracy": vals.get(CURVE_FWD_REC_ACC_CONDITION),
            "lookback_years": lb,
            "as_of": as_of,
        }
    except Exception as e:
        log.debug("get_forward_recession_prob failed: %s", e)
        return None
