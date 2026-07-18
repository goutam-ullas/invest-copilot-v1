# app/evals/factor_blend.py
"""Static multi-factor BLEND on the survivorship-free Sharadar panel (zero-LLM, deterministic).

Step 2 of strengthen-the-deterministic-model. factor_library.py established the near-orthogonal winners:
VALUE (+0.046@365d), QUALITY (+0.086, best + positive in all 7 regimes), MOMENTUM (+0.069), pairwise |corr|<=0.06.
This tests whether combining them actually delivers the diversification Sharpe lift — the concrete payoff.

Signals scored: the 4 raw winners (value/quality/momentum/lowvol) + blends:
  BLEND3 = equal(value, quality, momentum)               -- the core engine
  BLEND4 = equal(value, quality, momentum, lowvol)       -- + defensive sleeve
  CONS   = 0.40 quality + 0.30 value + 0.30 lowvol        -- conservative (no momentum -> crash-averse)
  AGG    = 0.50 momentum + 0.50 value                     -- aggressive
Each is z-of-z (components are ~unit-variance within sector, so equal-weight z ~ equal-RISK weight).

For every signal + horizon: sector-neutral tercile L/S return series per anchor -> annualized Sharpe (180d,
~non-overlapping at semi-annual anchors) + tercile spread + sn_ic. Key test: does BLEND3 beat the best single
factor (quality) on sn_ic (anchor-block paired bootstrap + MDE) AND on Sharpe?

    python -m app.evals.factor_blend
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from typing import Any

from . import forecast_significance as fs
from .deep_backbone import HORIZONS, REGIMES, _regime, _finite
from .factor_library import build, _score_factors, semiannual_anchors, _ic_rows

log = logging.getLogger(__name__)

# blends: name -> {component_z_factor: weight}
BLENDS = {
    "blend3": {"value": 1 / 3, "quality": 1 / 3, "momentum": 1 / 3},
    "blend4": {"value": 0.25, "quality": 0.25, "momentum": 0.25, "lowvol": 0.25},
    "cons":   {"quality": 0.40, "value": 0.30, "lowvol": 0.30},
    "agg":    {"momentum": 0.50, "value": 0.50},
}
SINGLES = ("value", "quality", "momentum", "lowvol")
ALL_SIGNALS = SINGLES + tuple(BLENDS.keys())


def _add_blends(cells):
    """Attach r['_z_<blend>'] = weighted mean of available component z's (renormalized over present comps)."""
    for rows in cells.values():
        for r in rows:
            for name, wts in BLENDS.items():
                num = 0.0; wsum = 0.0
                for f, w in wts.items():
                    z = r.get(f"_z_{f}")
                    if _finite(z):
                        num += w * z; wsum += w
                r[f"_z_{name}"] = (num / wsum) if wsum > 0 else None


def _pctl(sorted_vals, p):
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, max(0, int(round(p * (len(sorted_vals) - 1)))))
    return sorted_vals[i]


def _ls_series(cells, sig, h, regime=None, q=1 / 3, winsor=0.0):
    """Sector-neutral tercile L/S forward-return series (one value per anchor) for `sig` at horizon h.
    winsor>0 caps forward returns at the [winsor, 1-winsor] percentile WITHIN each (anchor,sector) before the
    tercile means — removes the fat right tail of crushed/high-vol names that explode (survivorship-free artefact)."""
    out = {}
    for a, rows in cells.items():
        if regime and _regime(a) != regime:
            continue
        bysec = defaultdict(list)
        for r in rows:
            v, rr = r.get(f"_z_{sig}"), r["realized"].get(h)
            if _finite(v) and rr is not None:
                bysec[r["sector"]].append((v, rr))
        sec_ls = []
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            if winsor > 0:
                rets = sorted(x[1] for x in arr)
                lo, hi = _pctl(rets, winsor), _pctl(rets, 1 - winsor)
                arr = [(v, min(hi, max(lo, rr))) for v, rr in arr]
            arr.sort(key=lambda x: x[0])
            k = max(1, int(len(arr) * q))
            longs = arr[-k:]; shorts = arr[:k]
            sec_ls.append(sum(x[1] for x in longs) / k - sum(x[1] for x in shorts) / k)
        if sec_ls:
            out[a] = sum(sec_ls) / len(sec_ls)
    return [out[a] for a in sorted(out)]


def _sharpe(series, periods_per_year):
    if len(series) < 3:
        return None, None, None
    mu = sum(series) / len(series)
    var = sum((x - mu) ** 2 for x in series) / (len(series) - 1)
    sd = math.sqrt(var) or 1e-9
    return round(mu, 4), round(mu / sd, 3), round((mu / sd) * math.sqrt(periods_per_year), 3)


def run(*, anchors=None, with_vol=True, n_boot=120, progress_path="/tmp/fb.sum") -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    cells = build(anchors, with_vol=with_vol)
    _score_factors(cells)
    _add_blends(cells)
    # free raw cell payload (keep _z_* + realized + sector)
    for rows in cells.values():
        for r in rows:
            for k in ("value_c", "quality_c", "momentum", "investment", "accruals", "lowvol", "size"):
                r.pop(k, None)

    out: dict[str, Any] = {"n_anchors": len(cells), "signals": {}, "paired": {}}

    def _flush():
        if progress_path:
            try: open(progress_path, "w").write(_summary(out))
            except Exception: pass

    # per-signal: sn_ic (all H) + L/S Sharpe @180d (clean) + @365d (overlapping, IR only)
    for sig in ALL_SIGNALS:
        d = {"ic": {}, "ls": {}}
        for h in HORIZONS:
            d["ic"][h] = round(fs.sn_ic(_ic_rows(cells, sig, h)) or 0, 4)
        for h, ppy in ((180, 2.0), (365, 1.0)):
            ser = _ls_series(cells, sig, h)
            serw = _ls_series(cells, sig, h, winsor=0.02)   # fat-tail-trimmed (survivorship-free robust)
            mu, ir, sh = _sharpe(ser, ppy)
            muw, irw, shw = _sharpe(serw, ppy)
            d["ls"][h] = {"mean": mu, "ann_sharpe": sh,
                          "mean_w": muw, "ann_sharpe_w": shw, "n": len(ser)}
        out["signals"][sig] = d
        _flush()

    # KEY paired tests (anchor-block): blend3 vs each single factor on sn_ic @365d + @180d.
    if n_boot and n_boot > 0:
        for base in ("quality", "momentum", "value"):
            out["paired"][f"blend3_vs_{base}"] = {}
            for h in (180, 365):
                Rb = _ic_rows(cells, "blend3", h)
                R0 = _ic_rows(cells, base, h)
                pd = fs.paired_diff(Rb, R0, "sn_ic", n_boot=n_boot, block="anchor")
                diff = pd.get("diff_point")
                mde = pd.get("min_detectable_effect_80pw")
                out["paired"][f"blend3_vs_{base}"][h] = {
                    "diff": round(diff, 4) if diff is not None else None,
                    "ci95": [round(x, 4) if x is not None else None for x in (pd.get("diff_ci95") or [None, None])],
                    "mde": round(mde, 4) if mde is not None else None,
                    "above_mde": (diff is not None and mde is not None and abs(diff) > mde),
                    "p": pd.get("bootstrap_p_two_sided"),
                }
            _flush()
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')}"]
    sig = o.get("signals", {})
    if sig:
        L.append("SIGNAL      IC@365   annSharpe@180 raw/winsor   annSharpe@365 raw/winsor")
        for s in ALL_SIGNALS:
            if s in sig:
                d = sig[s]; ic = d["ic"]; l180 = d["ls"].get(180, {}); l365 = d["ls"].get(365, {})
                L.append(f"  {s:9s} {ic.get(365,0):+.4f}   "
                         f"{str(l180.get('ann_sharpe')):>7s} / {str(l180.get('ann_sharpe_w')):>7s}     "
                         f"{str(l365.get('ann_sharpe')):>7s} / {str(l365.get('ann_sharpe_w')):>7s}")
    pr = o.get("paired", {})
    if pr:
        L.append("PAIRED (blend3 vs single, sn_ic, anchor-block):")
        for k, hd in pr.items():
            for h, v in hd.items():
                L.append(f"  {k} @{h}d: diff={v['diff']} ci={v['ci95']} mde={v['mde']} above_mde={v['above_mde']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[FACTOR-BLEND]\n" + _summary(res))
