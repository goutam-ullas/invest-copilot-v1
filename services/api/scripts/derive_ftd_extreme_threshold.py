"""Derive `ftd_pod.EXTREME_INTENSITY` from Reg SHO — WITHOUT looking at returns.

The constant proxies "hard to borrow / untradable short". Setting it from what maximises Sharpe
would make it the fit rather than the threshold, so it is derived from an EXTERNAL regulatory line:

    SEC Reg SHO threshold security: fails-to-deliver >= 0.5% of SHARES OUTSTANDING
    (and >= 10,000 shares) for five consecutive settlement days.

Threshold securities are precisely the persistently-failing, hard-to-borrow names the guard exists
to exclude, and the 0.5% figure is published rather than estimated here.

METHOD. For each (symbol, month): FTD_shares / shares_outstanding using PIT `sharadar_sf1.sharesbas`
(datekey <= month start). Flag Reg-SHO-like months. Then find the value on the pod's OWN
FTD/share-ADV scale that best separates flagged from unflagged — by Youden's J, so the cut is chosen
by separation quality, not by any return.

NO RETURN SERIES IS LOADED BY THIS SCRIPT. That is the point.

    python scripts/derive_ftd_extreme_threshold.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

REG_SHO_FRACTION = 0.005          # 0.5% of shares outstanding — the published line
REG_SHO_MIN_SHARES = 10_000


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def main() -> int:
    _ensure_env()
    from sqlalchemy import text

    from app.db import get_engine
    from app.evals import ftd_pod as fp

    eng = get_engine()
    with eng.connect() as conn:
        ftd, adv, ret, shv = fp._load(conn)
        del ret                                     # returns are NOT used here, by design

        # PIT shares outstanding: the newest sharesbas reported on/before each month start.
        syms = sorted(set(ftd) & set(shv))
        shares: dict = {}
        CH = 500
        for i in range(0, len(syms), CH):
            chunk = syms[i:i + CH]
            rows = conn.execute(text(
                "SELECT ticker, substr(CAST(datekey AS text),1,7) ym, sharesbas "
                "FROM sharadar_sf1 WHERE ticker = ANY(:s) AND sharesbas IS NOT NULL "
                "AND sharesbas > 0 AND dimension='ARQ' ORDER BY ticker, datekey"), {"s": chunk}).fetchall()
            for t, ym, sb in rows:
                shares.setdefault(str(t), {})[str(ym)] = float(sb)

    def shares_asof(sym: str, ym: str) -> float | None:
        m = shares.get(sym)
        if not m:
            return None
        keys = [k for k in m if k <= ym]
        return m[max(keys)] if keys else None

    # Build paired observations: (pod-scale intensity, Reg-SHO flag). No returns anywhere.
    obs: list[tuple[float, int]] = []
    for sym, fm in ftd.items():
        sm = shv.get(sym) or {}
        for ym, q in fm.items():
            sv = sm.get(ym)
            if not sv or sv <= 0 or q is None:
                continue
            so = shares_asof(sym, ym)
            if not so:
                continue
            intensity = q / sv                              # the pod's own scale
            flag = 1 if (q >= REG_SHO_MIN_SHARES and q / so >= REG_SHO_FRACTION) else 0
            obs.append((intensity, flag))

    if len(obs) < 1000:
        raise SystemExit(f"too few paired observations ({len(obs)}) to derive a threshold")

    pos = sum(f for _i, f in obs)
    out = {"n_observations": len(obs), "n_reg_sho_flagged": pos,
           "reg_sho_base_rate": round(pos / len(obs), 5)}

    # Youden's J over candidate cuts drawn from the intensity distribution itself.
    vals = sorted(i for i, _f in obs)
    cands = sorted({vals[int(len(vals) * p)] for p in
                    (0.80, 0.85, 0.90, 0.925, 0.95, 0.96, 0.97, 0.975, 0.98, 0.985, 0.99, 0.995)})
    best = None
    table = []
    for c in cands:
        tp = sum(1 for i, f in obs if i > c and f == 1)
        fp_ = sum(1 for i, f in obs if i > c and f == 0)
        fn = sum(1 for i, f in obs if i <= c and f == 1)
        tn = sum(1 for i, f in obs if i <= c and f == 0)
        tpr = tp / (tp + fn) if (tp + fn) else 0.0
        fpr = fp_ / (fp_ + tn) if (fp_ + tn) else 0.0
        j = tpr - fpr
        excl = (tp + fp_) / len(obs)
        table.append({"cut": round(c, 4), "tpr": round(tpr, 4), "fpr": round(fpr, 4),
                      "youden_j": round(j, 4), "fraction_excluded": round(excl, 5)})
        if best is None or j > best["youden_j"]:
            best = table[-1]

    out["candidates"] = table
    out["derived_extreme_intensity"] = best["cut"]
    out["at_derived"] = best
    out["incumbent_constant"] = fp.EXTREME_INTENSITY

    # Pre-registered plausibility bounds. Outside them this is a FAILED derivation, reported as such.
    ex = best["fraction_excluded"]
    out["derivation_ok"] = bool(0.001 <= ex <= 0.20)
    out["verdict"] = ("DERIVED" if out["derivation_ok"] else
                      f"FAILED DERIVATION — excludes {ex:.2%}, outside the pre-registered [0.1%, 20%]")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
