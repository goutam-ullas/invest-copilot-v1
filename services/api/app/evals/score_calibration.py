# app/evals/score_calibration.py
"""Walk-forward map from a within-sector SCORE to an EXPECTED RETURN.

WHY. Every construction in this stack treats the score as if it were proportional to expected return.
It is not. Measured over 259 anchors (`scripts/measure_ic_by_decile.py`):

    D0 -1.02%  D1 -0.16%  D2..D4 ~0.00%  D5 +0.20%  D6 +0.26%  D7 +0.29%  D8 +0.23%  D9 +0.14%

Three properties break the proportionality assumption: it is NON-MONOTONE at the top (D7 > D8 > D9,
so the best-scoring names are the weakest part of the long side), 88% of the whole spread sits in D0
alone, and D2-D4 are statistically indistinguishable from zero. A mean-variance optimiser fed this
score puts its heaviest long weight on D9 and funds D2-D4 out of the budget -- which is why raising
the transfer coefficient 2.1-2.5x produced no Sharpe gain and made the alpha-bearing book worse
(`docs/forecasting/result-construction-lever-v1.md`).

So the fix is upstream of the optimiser: convert the score into an expected return FIRST.

THE PIT RULE, WHICH IS THE WHOLE POINT. The calibration at anchor t may use only anchors STRICTLY
BEFORE t. A calibrator that sees its own anchor is fitting the returns it is about to predict, and
would manufacture an arbitrarily good backtest. `fit_walk_forward` takes an explicit `anchor` and
filters `a < anchor`; there is no code path that admits `<=`.

DELIBERATELY NON-PARAMETRIC. Bin means, not a fitted curve. The shape is the finding -- imposing
monotonicity (isotonic) would erase the D7>D8>D9 inversion that motivated the work, and fitting a
polynomial would smooth away the D0 cliff carrying 88% of the signal. Thin bins are shrunk toward the
pooled mean by sample size, which is the only regularisation applied.

PRE-REGISTERED: `docs/forecasting/prereg-score-calibration-v1.md`. The kill criterion was fixed
before this file existed.

    from .score_calibration import Calibrator
    c = Calibrator(n_bins=10)
    c.observe(anchor, decile_excess_returns)      # accumulate history
    ev = c.fit_walk_forward(anchor)               # bin -> E[r], PIT
"""
from __future__ import annotations

import logging
import os

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)

N_BINS = int(os.getenv("CALIB_N_BINS", "10"))
# Below this many prior anchors the calibrator REFUSES and the caller falls back to the raw score.
# 36 monthly anchors = 3 years. A bin mean from a handful of anchors is noise wearing a point
# estimate's clothing, and the optimiser would size positions on it.
MIN_PRIOR_ANCHORS = int(os.getenv("CALIB_MIN_PRIOR_ANCHORS", "36"))
# Shrinkage: bin mean is pulled toward the pooled mean with weight n/(n+K). K in ANCHOR units.
SHRINK_K = float(os.getenv("CALIB_SHRINK_K", "24"))


class Calibrator:
    """Accumulates per-anchor, per-bin mean excess returns; emits a PIT bin -> E[r] map."""

    def __init__(self, n_bins: int = N_BINS, min_prior: int = MIN_PRIOR_ANCHORS,
                 shrink_k: float = SHRINK_K):
        self.n_bins = int(n_bins)
        self.min_prior = int(min_prior)
        self.shrink_k = float(shrink_k)
        self._hist: dict = {}          # anchor -> {bin: mean excess return that anchor}

    def observe(self, anchor: str, bin_means: dict) -> None:
        """Record one anchor's realised per-bin mean excess return. Idempotent per anchor."""
        if bin_means:
            self._hist[anchor] = {int(b): float(v) for b, v in bin_means.items()
                                  if v is not None and v == v}

    def n_prior(self, anchor: str) -> int:
        return sum(1 for a in self._hist if a < anchor)

    def fit_walk_forward(self, anchor: str) -> dict | None:
        """{bin: expected return} using ONLY anchors strictly before `anchor`, or None if too thin.

        Returning None rather than a weak map is deliberate: the caller must fall back to the raw
        score explicitly, so a thin calibration can never silently size a book."""
        prior = [h for a, h in self._hist.items() if a < anchor]      # STRICTLY before. Never <=.
        if len(prior) < self.min_prior:
            return None
        per_bin: dict = {}
        for h in prior:
            for b, v in h.items():
                per_bin.setdefault(b, []).append(v)
        if not per_bin:
            return None
        allv = [v for vs in per_bin.values() for v in vs]
        pooled = float(np.mean(allv)) if allv else 0.0
        out = {}
        for b, vs in per_bin.items():
            n = len(vs)
            m = float(np.mean(vs))
            w = n / (n + self.shrink_k)                # thin bins pulled toward the pooled mean
            out[int(b)] = w * m + (1.0 - w) * pooled
        return out

    def shape_stability(self) -> dict:
        """Does the fitted shape hold across the window, or is it tracking noise?

        Pre-registered as a distrust condition: a calibrator whose bin ordering flips sign between
        halves of the sample is not a mapping, whatever its aggregate Sharpe says. Reported, not
        gated -- the gate is the pre-declared bar in the registration."""
        anchors = sorted(self._hist)
        if len(anchors) < 2 * self.min_prior:
            return {"ok": False, "reason": "insufficient history"}
        mid = len(anchors) // 2
        halves = []
        for part in (anchors[:mid], anchors[mid:]):
            per_bin: dict = {}
            for a in part:
                for b, v in self._hist[a].items():
                    per_bin.setdefault(b, []).append(v)
            halves.append({b: float(np.mean(vs)) for b, vs in per_bin.items()})
        common = sorted(set(halves[0]) & set(halves[1]))
        if len(common) < 3:
            return {"ok": False, "reason": "too few common bins"}
        x = np.array([halves[0][b] for b in common])
        y = np.array([halves[1][b] for b in common])
        xc, yc = x - x.mean(), y - y.mean()
        den = float(np.sqrt(xc @ xc) * np.sqrt(yc @ yc))
        return {"ok": True, "n_bins": len(common),
                "corr_first_vs_second_half": round(float(xc @ yc / den), 4) if den > 0 else None,
                "sign_flips": int(sum(1 for b in common
                                      if halves[0][b] * halves[1][b] < 0)),
                "first_half": {b: round(halves[0][b], 6) for b in common},
                "second_half": {b: round(halves[1][b], 6) for b in common}}


def assign_bins(scores: dict, sectors: dict, n_bins: int = N_BINS) -> dict:
    """{symbol: bin} by WITHIN-SECTOR score rank, matching how the book is built (sector-neutral).

    Sectors with fewer names than bins are skipped entirely rather than collapsed: a 4-name sector
    spread over 10 bins produces bin means from single observations, which the shrinkage would then
    dutifully propagate."""
    out: dict = {}
    bysec: dict = {}
    for s, v in (scores or {}).items():
        if v is None or v != v:
            continue
        bysec.setdefault(sectors.get(s) or "_UNK_", []).append((float(v), s))
    for _sec, arr in bysec.items():
        if len(arr) < n_bins:
            continue
        arr.sort(key=lambda x: x[0])
        n = len(arr)
        for j, (_v, sym) in enumerate(arr):
            out[sym] = min(n_bins - 1, j * n_bins // n)
    return out


def bin_excess_returns(bins: dict, rets: dict, sectors: dict) -> dict:
    """{bin: mean excess forward return} for ONE anchor, excess vs each name's own sector mean.

    Sector-demeaned because the book is sector-neutral: a raw bin mean would carry whichever sectors
    happened to land in that bin, and the calibrator would learn sector rotation instead of the
    score's own information."""
    sec_vals: dict = {}
    for s, r in rets.items():
        if s in bins and r is not None and r == r:
            sec_vals.setdefault(sectors.get(s) or "_UNK_", []).append(float(r))
    sec_mu = {k: float(np.mean(v)) for k, v in sec_vals.items() if v}
    agg: dict = {}
    for s, b in bins.items():
        r = rets.get(s)
        if r is None or r != r:
            continue
        mu = sec_mu.get(sectors.get(s) or "_UNK_")
        if mu is None:
            continue
        agg.setdefault(int(b), []).append(float(r) - mu)
    return {b: float(np.mean(v)) for b, v in agg.items() if v}


# --------------------------------------------------------------------------------------------------
# persistence — the calibrator's memory, so a FORWARD seal need not replay twenty years each month
# --------------------------------------------------------------------------------------------------

CALIB_MODEL_VERSION = os.getenv("CALIB_MODEL_VERSION", "qv_calib:v1")


def save_history(conn, anchor: str, bin_means: dict, n_by_bin: dict | None = None, *,
                 model_version: str = CALIB_MODEL_VERSION, region: str = "us") -> int:
    """UPSERT one anchor's per-bin realised excess returns. Idempotent by (mv, region, anchor, bin).

    Upsert rather than insert because a backfill will be re-run: duplicated rows would silently
    double-weight the replayed anchors in every later fit, and nothing downstream would notice."""
    if not bin_means:
        return 0
    is_sqlite = conn.engine.dialect.name == "sqlite"
    sql = ("INSERT OR REPLACE INTO score_calibration_history"
           "(model_version,region,anchor,bin,mean_excess,n_names) VALUES(:mv,:r,:a,:b,:v,:n)"
           if is_sqlite else
           "INSERT INTO score_calibration_history(model_version,region,anchor,bin,mean_excess,n_names) "
           "VALUES(:mv,:r,:a,:b,:v,:n) ON CONFLICT (model_version,region,anchor,bin) "
           "DO UPDATE SET mean_excess=EXCLUDED.mean_excess, n_names=EXCLUDED.n_names")
    rows = [{"mv": model_version, "r": region, "a": anchor, "b": int(b), "v": float(v),
             "n": int((n_by_bin or {}).get(b, 0))}
            for b, v in bin_means.items() if v is not None and v == v]
    if rows:
        conn.execute(text(sql), rows)
    return len(rows)


def load_history(conn, *, before: str | None = None, model_version: str = CALIB_MODEL_VERSION,
                 region: str = "us") -> dict:
    """{anchor: {bin: mean_excess}}. `before` applies the PIT filter IN SQL — `anchor < :before`.

    Filtering here as well as in `fit_walk_forward` is deliberate belt-and-braces: the SQL bound is
    what stops a caller from loading the full history and then forgetting to pass the anchor."""
    q = ("SELECT anchor, bin, mean_excess FROM score_calibration_history "
         "WHERE model_version=:mv AND region=:r")
    p = {"mv": model_version, "r": region}
    if before:
        q += " AND anchor < :before"          # STRICTLY before. Never <=.
        p["before"] = before
    out: dict = {}
    for a, b, v in conn.execute(text(q), p).fetchall():
        if v is not None:
            out.setdefault(str(a), {})[int(b)] = float(v)
    return out


def calibrator_from_db(conn, anchor: str, *, model_version: str = CALIB_MODEL_VERSION,
                       region: str = "us", **kw) -> "Calibrator":
    """A Calibrator loaded with history strictly before `anchor`. Never raises."""
    c = Calibrator(**kw)
    try:
        for a, bm in load_history(conn, before=anchor, model_version=model_version,
                                  region=region).items():
            c.observe(a, bm)
    except Exception as e:  # noqa: BLE001
        log.warning("calibrator_from_db(%s) failed: %s", anchor, e)
    return c
