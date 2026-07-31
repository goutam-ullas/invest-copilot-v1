# app/evals/momentum_satellite.py
"""P3.2 — momentum-satellite gate-robustness (zero-LLM, survivorship-free Sharadar panel).

The regime_qv_engine bake-off's best-Sharpe config added a momentum satellite to QV ONLY in trending regimes
(qv_regime_A_mom: Sharpe 0.71/0.66 vs static QV 0.53/0.62) — but with slightly WORSE maxDD, so it failed the
"beat static on BOTH" gate. Is that Sharpe lift ROBUST or gate-luck? Stress it:
  * WM sweep (momentum weight 0.2/0.3/0.5)
  * GATE sweep: always (=qvm, momentum every regime) / not_crisis / trending (vol_z<0, the bake-off gate)
  * NET-OF-COST (momentum is high-turnover — the real test)
  * HELD-OUT sub-periods (first half 2005-2014 vs second half 2015-2024) — is the lift stable or one-era?

Judge each vs static QV (WM=0) on net Sharpe + maxDD + both-halves. Decide if the satellite earns the
aggressive sleeve.

    python -m app.evals.momentum_satellite
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any

from . import realized as _rz
from .regime_qv_engine import build, _score_within, HORIZONS
from .factor_confirm import _pctl, _sharpe, _dd_calmar_sortino, _net_series
from .macro_deep_validate import semiannual_anchors
from .deep_backbone import _finite

log = logging.getLogger(__name__)

GATES = {
    "always": lambda st: True,
    "not_crisis": lambda st: not st["crisis"],
    "trending": lambda st: st["trending"],
}
CONFIGS = [("qv_static", 0.0, "always")]
for _wm in (0.2, 0.3, 0.5):
    for _g in ("always", "not_crisis", "trending"):
        CONFIGS.append((f"mom_wm{_wm}_{_g}", _wm, _g))


def _score(r, wm, gate_fn, st):
    zq, zv, zm = r.get("_z_quality"), r.get("_z_value"), r.get("_z_momentum")
    if not (_finite(zq) and _finite(zv)):
        return None
    s = 0.5 * zq + 0.5 * zv
    if wm > 0 and _finite(zm) and gate_fn(st):
        s += wm * zm
    return s


def _ls(cells, wm, gate_fn, state, h, winsor=0.02, q=1 / 3):
    out = {}
    for a, rows in cells.items():
        st = state[a]
        bysec = defaultdict(list)
        for r in rows:
            sc = _score(r, wm, gate_fn, st); rr = r["realized"].get(h)
            if _finite(sc) and rr is not None:
                bysec[r["sector"]].append((sc, rr, r["ticker"]))
        sec_ls = []; L = set(); S = set()
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
            _b = _rz.clip_bounds([x[1] for x in arr], winsor)
            if _b:
                arr = [(v, _rz.clip(rr, _b), t) for v, rr, t in arr]
            arr.sort(key=lambda x: x[0]); k = max(1, int(len(arr) * q))
            longs, shorts = arr[-k:], arr[:k]
            sec_ls.append(sum(x[1] for x in longs) / k - sum(x[1] for x in shorts) / k)
            L.update(x[2] for x in longs); S.update(x[2] for x in shorts)
        if sec_ls:
            out[a] = {"ls": sum(sec_ls) / len(sec_ls), "long": L, "short": S}
    return out


def run(*, anchors=None, universe_cap=2500) -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    cells, _betas, state = build(anchors, universe_cap=universe_cap)
    _score_within(cells)
    out: dict[str, Any] = {"n_anchors": len(cells), "by_horizon": {}}
    for h in HORIZONS:
        hd = {}
        for name, wm, gname in CONFIGS:
            detail = _ls(cells, wm, GATES[gname], state, h)
            common = sorted(detail.keys())
            net = _net_series(detail, 0.0010)
            _, _, sh = _sharpe(net, 2.0)
            mdd, calmar, _ = _dd_calmar_sortino(net)
            half = len(net) // 2
            _, _, sh1 = _sharpe(net[:half], 2.0)
            _, _, sh2 = _sharpe(net[half:], 2.0)
            hd[name] = {"sharpe_net": sh, "maxdd": mdd, "calmar": calmar,
                        "sharpe_h1": sh1, "sharpe_h2": sh2, "n": len(net)}
        out["by_horizon"][h] = hd
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')}  (net-of-cost winsor L/S; H1=2005-2014 H2=2015-2024)"]
    for h, hd in o.get("by_horizon", {}).items():
        base = hd.get("qv_static", {})
        L.append(f"[{h}d]  config                  netSharpe  maxDD   Calmar   H1     H2   (vs qv_static Sh={base.get('sharpe_net')} DD={base.get('maxdd')})")
        for name, wm, gname in CONFIGS:
            d = hd.get(name, {})
            L.append(f"       {name:22s} {str(d.get('sharpe_net')):>8s}  {str(d.get('maxdd')):>6s}  "
                     f"{str(d.get('calmar')):>6s}  {str(d.get('sharpe_h1')):>5s} {str(d.get('sharpe_h2')):>5s}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[MOMENTUM-SATELLITE]\n" + _summary(res))
