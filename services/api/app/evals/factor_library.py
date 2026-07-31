# app/evals/factor_library.py
"""Expanded FACTOR LIBRARY on the survivorship-free Sharadar panel (zero-LLM, deterministic).

Step 1 of the "strengthen the deterministic factor model before the LLM layer" plan. Deep-backbone
(deep_backbone.py) proved VALUE + MOMENTUM are real + regime-robust survivorship-free. This measures the
CANDIDATE ADDITIONS from the q-factor / FF5-consensus survivor set, each buildable from Sharadar SF1/SEP:

  VALUE       = cheapness composite (ebitda/ev, fcf/mktcap, 1/ps, 1/pe)                [have]
  MOMENTUM    = 12-1 total return from SEP closeadj                                     [have]
  QUALITY     = z-avg(gross profitability gp/assets [Novy-Marx], roe, roic)            [profitability]
  INVESTMENT  = -YoY asset growth (FF5 'CMA'; conservative investment wins)            [investment]
  ACCRUALS    = -(netinc - ncfo)/assets (Sloan; low accruals win, avoids value traps)  [earnings quality]
  LOWVOL      = -annualized trailing daily-return vol (BAB / low-vol anomaly)          [defensive]
  SIZE        = -log(marketcap) (weak post-2000 standalone; kept as a conditioner)     [size]

All z-scored WITHIN (anchor, sector), sign-aligned so a POSITIVE SN-IC = the factor works. PIT throughout
(SF1 datekey <= anchor; ART as-reported only). Reports per-factor OVERALL + per-REGIME SN-IC at 90/180/365d
AND the cross-factor correlation matrix (the diversification map that drives the blend). Reuses the
deep_backbone panel machinery.

    python -m app.evals.factor_library
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import forecast_significance as fs
from .deep_backbone import (
    HORIZONS, MOM_LOOKBACK, MOM_SKIP, REGIMES, COMMON_CATEGORIES,
    _finite, _regime, _z, _sectors, _closeadj_asof, quarterly_anchors,
    ENTRY_WINDOW_DAYS,
    _delist_state, _mna_targets, _forward_mark,          # F3: exit-side terminal marks
    _adv_asof, is_tradeable,                             # PIT tradeable-universe entry filter
)

log = logging.getLogger(__name__)

# factor names in a fixed order (higher composite = higher expected return, sign-aligned)
FACTORS = ("value", "momentum", "quality", "investment", "accruals", "lowvol", "size")


def _sf1_raw_asof(conn, anchor: str) -> dict[str, dict]:
    """Latest ART (trailing, as-reported) SF1 row with datekey <= anchor (PIT) -> raw fields per ticker."""
    # F12: sharesbas + netdebt are fetched so the value denominators can be rebuilt from the ANCHOR
    # price rather than SF1's report-date snapshot. See _value_composite.
    fields = ("gp", "assets", "equity", "roe", "roic", "netinc", "ncfo",
              "ebitda", "ev", "fcf", "marketcap", "ps", "pe", "revenue", "sharesbas", "netdebt")
    rows = conn.execute(text(f"""
        SELECT DISTINCT ON (ticker) ticker, {", ".join(fields)}
          FROM sharadar_sf1
         WHERE dimension='ART' AND datekey <= :a
         ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    out = {}
    for r in rows:
        m = r._mapping
        out[str(m["ticker"])] = {k: (float(m[k]) if m[k] is not None else None) for k in fields}
    return out


def _assets_prioryear(conn, anchor: str) -> dict[str, float]:
    """Total assets from the latest ART row knowable ~1yr before the anchor (datekey <= anchor-300d)."""
    d0 = (datetime.strptime(anchor, "%Y-%m-%d").date() - timedelta(days=300)).isoformat()
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, assets
          FROM sharadar_sf1
         WHERE dimension='ART' AND datekey <= :d AND assets IS NOT NULL
         ORDER BY ticker, datekey DESC"""), {"d": d0}).fetchall()
    return {str(r[0]): float(r[1]) for r in rows if r[1] is not None}


def _trailing_vol_asof(conn, anchor: str, window: int = 365) -> dict[str, float]:
    """Annualized stdev of WEEKLY log returns over the trailing `window` days (from SEP closeadj).
    Weekly-sampled (Wednesdays) to keep the row volume ~5x lighter than daily — standard for vol/beta and
    plenty for a low-vol factor rank. Annualized via sqrt(52)."""
    d1 = datetime.strptime(anchor, "%Y-%m-%d").date()
    d0 = (d1 - timedelta(days=window)).isoformat()
    rows = conn.execute(text("""
        SELECT ticker, date, closeadj FROM sharadar_sep
         WHERE date <= :a AND date >= :d0 AND closeadj IS NOT NULL AND closeadj > 0
           AND EXTRACT(DOW FROM date) = 3
         ORDER BY ticker, date"""), {"a": anchor, "d0": d0}).fetchall()
    series: dict[str, list] = defaultdict(list)
    for r in rows:
        series[str(r[0])].append(float(r[2]))
    out = {}
    for t, px in series.items():
        if len(px) < 12:
            continue
        rets = [math.log(px[i] / px[i - 1]) for i in range(1, len(px)) if px[i - 1] > 0]
        if len(rets) < 10:
            continue
        mu = sum(rets) / len(rets)
        var = sum((x - mu) ** 2 for x in rets) / (len(rets) - 1)
        out[t] = math.sqrt(var) * math.sqrt(52.0)
    return out


def _value_composite(f: dict, px: float | None = None) -> dict | None:
    """Value yields. With `px` (the ANCHOR close) the price-bearing denominators are rebuilt from the
    anchor-date market cap; without it, SF1's report-date snapshot is used (the legacy path).

    F12 — WHY THIS MATTERS. SF1's `ev`, `marketcap`, `ps` and `pe` are computed as of the REPORT
    date, not the anchor. Using them means up to a full quarter of price movement is missing from the
    denominator, so a name that fell 35% since its last filing still scores as expensive. That is
    point-in-time SAFE (no look-ahead — the report-date values were knowable) but it is not a value
    factor: it is value blended with roughly one quarter of price reversal, and it will not behave
    like the thing it is labelled as.

    Numerators stay PIT-as-reported (datekey <= anchor); only the denominators move to the anchor
    price. EV is rebuilt as anchor market cap + net debt. Falls back per-yield when an input is
    missing rather than dropping the name."""
    ys: dict = {}
    shares = f.get("sharesbas")
    mc = (px * shares) if (px and shares and px > 0 and shares > 0) else None
    if mc:
        nd = f.get("netdebt")
        ev = (mc + nd) if nd is not None else None
        if f.get("ebitda") is not None and ev and ev > 0:
            ys["ebitda_ev"] = f["ebitda"] / ev
        if f.get("fcf") is not None:
            ys["fcf_mc"] = f["fcf"] / mc
        if f.get("revenue") is not None and f["revenue"] > 0:
            ys["sales_yield"] = f["revenue"] / mc
        if f.get("netinc") is not None:
            ys["earn_yield"] = f["netinc"] / mc
        if ys:
            return ys
    # Legacy report-date path — kept so the pre-F12 figures stay reproducible.
    if f.get("ebitda") is not None and f.get("ev") and f["ev"] > 0:
        ys["ebitda_ev"] = f["ebitda"] / f["ev"]
    if f.get("fcf") is not None and f.get("marketcap") and f["marketcap"] > 0:
        ys["fcf_mc"] = f["fcf"] / f["marketcap"]
    if f.get("ps") and f["ps"] > 0:
        ys["sales_yield"] = 1.0 / f["ps"]
    if f.get("pe") and f["pe"] > 0:
        ys["earn_yield"] = 1.0 / f["pe"]
    return ys or None


def _quality_composite(f: dict) -> dict | None:
    ys = {}
    if f.get("gp") is not None and f.get("assets") and f["assets"] > 0:
        ys["gp_assets"] = f["gp"] / f["assets"]      # Novy-Marx gross profitability
    if f.get("roe") is not None:
        ys["roe"] = f["roe"]
    if f.get("roic") is not None:
        ys["roic"] = f["roic"]
    return ys or None


def build(anchors: list[str], with_vol: bool = True) -> dict[str, list[dict]]:
    eng = get_engine()
    cells: dict[str, list[dict]] = {}
    with eng.connect() as conn:
        sec = _sectors(conn)
        delist = _delist_state(conn)      # F3: exit-side terminal marks
        mna = _mna_targets(conn)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            at = _closeadj_asof(conn, a, window=ENTRY_WINDOW_DAYS)  # entry price must be fresh
            back = _closeadj_asof(conn, (ad - timedelta(days=MOM_LOOKBACK)).isoformat())
            skip = _closeadj_asof(conn, (ad - timedelta(days=MOM_SKIP)).isoformat())
            fwd = {h: _closeadj_asof(conn, (ad + timedelta(days=h)).isoformat(), window=15) for h in HORIZONS}
            sf1 = _sf1_raw_asof(conn, a)
            adv = _adv_asof(conn, a)                     # PIT liquidity for the entry filter
            a_prior = _assets_prioryear(conn, a)
            vol = _trailing_vol_asof(conn, a) if with_vol else {}
            rows = []
            n_untradeable = 0
            for t, c0 in at.items():
                s = sec.get(t)
                if not s:
                    continue
                if not is_tradeable(c0, adv.get(t)):     # PIT entry filter — see MIN_PRICE/MIN_DOLLAR_VOL
                    n_untradeable += 1
                    continue
                f = sf1.get(t) or {}
                b, k = back.get(t), skip.get(t)
                mom = (k / b - 1.0) if (b and k and b > 0) else None
                # investment = -asset growth
                ap, an = a_prior.get(t), f.get("assets")
                inv = -(an / ap - 1.0) if (ap and an and ap > 0) else None
                # accruals = -(netinc - ncfo)/assets
                ni, cf, asr = f.get("netinc"), f.get("ncfo"), f.get("assets")
                acc = -((ni - cf) / asr) if (ni is not None and cf is not None and asr and asr > 0) else None
                mc = f.get("marketcap")
                realized = {}
                for h in HORIZONS:
                    # F3: a name that delists mid-hold gets its TERMINAL mark instead of being
                    # dropped from the cross-section. See deep_backbone._forward_mark.
                    dl = delist.get(t)
                    realized[h] = _forward_mark(
                        entry_px=c0, fwd_px=fwd[h].get(t),
                        last_px=(dl[2] if dl else None), is_delisted=bool(dl),
                        delist_kind=(mna.get(t) if dl else None),
                        last_date=(dl[1] if dl else None), anchor=a,
                        horizon_end=(ad + timedelta(days=h)).isoformat())
                rows.append({
                    "ticker": t, "anchor": a, "sector": s, "realized": realized,
                    # F12: c0 is the ANCHOR close, so value denominators are rebuilt at the anchor
                    # rather than taken from SF1's report-date snapshot.
                    "value_c": _value_composite(f, c0), "quality_c": _quality_composite(f),
                    "momentum": mom, "investment": inv, "accruals": acc,
                    "lowvol": (-vol[t] if t in vol else None),
                    "size": (-math.log(mc) if (mc and mc > 0) else None),
                    # PIT characteristics kept raw for the borrow/capacity layers, which need levels
                    # rather than the log-transform (qv_capacity was reconstructing mktcap as
                    # exp(-size); carrying it directly removes that round-trip).
                    "_px": c0, "_mktcap": mc,
                })
            cells[a] = rows
            log.info("anchor %s: %d names (sf1=%d vol=%d; %d excluded as untradeable)",
                     a, len(rows), len(sf1), len(vol), n_untradeable)
    return cells


def _score_factors(cells, regime=None):
    """Attach within-(anchor,sector) z for every factor. Composites (value,quality) are z-avg of components."""
    for a, rows in cells.items():
        if regime and _regime(a) != regime:
            continue
        bysec = defaultdict(list)
        for r in rows:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            # single-value factors
            for fac in ("momentum", "investment", "accruals", "lowvol", "size"):
                z = _z({r["ticker"]: r[fac] for r in grp if _finite(r.get(fac))})
                for r in grp:
                    r[f"_z_{fac}"] = z.get(r["ticker"])
            # composite factors: z each component within sector, then average available
            for fac, key in (("value", "value_c"), ("quality", "quality_c")):
                comps = defaultdict(dict)
                for r in grp:
                    for cn, cv in (r.get(key) or {}).items():
                        comps[cn][r["ticker"]] = cv
                compz = {cn: _z(cv) for cn, cv in comps.items()}
                for r in grp:
                    vs = [compz[cn].get(r["ticker"]) for cn in compz if _finite(compz[cn].get(r["ticker"]))]
                    r[f"_z_{fac}"] = (sum(vs) / len(vs)) if vs else None


def _ic_rows(cells, fac, h, regime=None):
    out = []
    for a, rows in cells.items():
        if regime and _regime(a) != regime:
            continue
        for r in rows:
            v, rr = r.get(f"_z_{fac}"), r["realized"].get(h)
            if not _finite(v) or rr is None:
                continue
            out.append({"symbol": r["ticker"], "anchor": r["anchor"], "horizon": h,
                        "sector": r["sector"], "implied_return": v, "realized_return": rr})
    return out


def _corr_matrix(cells):
    """Pearson correlation of the within-sector factor z-scores across all cells (the diversification map)."""
    cols = {f: [] for f in FACTORS}
    idx = []
    for a, rows in cells.items():
        for r in rows:
            zs = {f: r.get(f"_z_{f}") for f in FACTORS}
            idx.append(zs)
    n = len(idx)
    mat = {}
    for i, f1 in enumerate(FACTORS):
        for f2 in FACTORS[i:]:
            xs = [(row[f1], row[f2]) for row in idx if _finite(row.get(f1)) and _finite(row.get(f2))]
            if len(xs) < 50:
                mat[f"{f1}|{f2}"] = None
                continue
            x = [a for a, _ in xs]; y = [b for _, b in xs]
            mx, my = sum(x) / len(x), sum(y) / len(y)
            sx = math.sqrt(sum((a - mx) ** 2 for a in x)) or 1.0
            sy = math.sqrt(sum((b - my) ** 2 for b in y)) or 1.0
            cov = sum((a - mx) * (b - my) for a, b in xs)
            mat[f"{f1}|{f2}"] = round(cov / (sx * sy), 3)
    return mat


def semiannual_anchors(start="2000-01-03", end="2024-07-02") -> list[str]:
    """Jan + Jul anchors only (~50 vs ~99) — halves the resident panel to fit worker RAM; still covers all
    7 regimes with real power at ~50 anchors × ~5,700 names."""
    return [a for a in quarterly_anchors(start, end) if a[5:7] in ("01", "07")]


def run(*, anchors=None, with_vol=True, n_boot=120, progress_path="/tmp/fl.sum") -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    cells = build(anchors, with_vol=with_vol)
    _score_factors(cells)  # overall z (regime blocks re-use the same z; z is within anchor,sector so scope-free)
    # free the raw per-cell dicts/floats once z is computed — keep only _z_* + realized + sector (fits RAM).
    for rows in cells.values():
        for r in rows:
            for k in ("value_c", "quality_c", "momentum", "investment", "accruals", "lowvol", "size"):
                r.pop(k, None)
    out: dict[str, Any] = {"n_anchors": len(cells),
                           "avg_names": round(sum(len(v) for v in cells.values()) / max(1, len(cells))),
                           "overall": {}, "by_regime": {}, "corr": {}}

    def _flush():
        if progress_path:
            try:
                open(progress_path, "w").write(_summary(out))
            except Exception:
                pass

    # PASS 1 — all POINT estimates first (fast), flush as we go so the headline lands early.
    for fac in FACTORS:
        d = {}
        for h in HORIZONS:
            R = _ic_rows(cells, fac, h)
            d[h] = {"ic": round(fs.sn_ic(R) or 0, 4), "n": len(R), "ci": [None, None]}
        out["overall"][fac] = d
    _flush()
    for _lo, _hi, lab in REGIMES:
        out["by_regime"][lab] = {}
        for fac in FACTORS:
            R = _ic_rows(cells, fac, 365, regime=lab)
            out["by_regime"][lab][fac] = {"ic": round(fs.sn_ic(R) or 0, 4), "n": len(R)}
        _flush()
    out["corr"] = _corr_matrix(cells)
    _flush()
    # PASS 2 — anchor-block CI on the 365d overall IC per factor (the slow part; optional).
    if n_boot and n_boot > 0:
        for fac in FACTORS:
            R = _ic_rows(cells, fac, 365)
            if len(R) > 30:
                ci = fs.bootstrap_ci(R, "sn_ic", n_boot=n_boot, block="anchor")
                out["overall"][fac][365]["ci"] = [round(x, 4) if x is not None else None
                                                  for x in (ci.get("ci95") or [None, None])]
            _flush()
    return out


def _summary(o):
    lines = [f"anchors={o.get('n_anchors')} avg_names={o.get('avg_names')}"]
    ov = o.get("overall", {})
    if ov:
        lines.append("OVERALL SN-IC (90/180/365d):")
        for fac in FACTORS:
            if fac in ov:
                d = ov[fac]
                lines.append(f"  {fac:11s} {d[90]['ic']:+.4f} / {d[180]['ic']:+.4f} / {d[365]['ic']:+.4f}"
                             f"  ci365={d[365]['ci']} n={d[365]['n']}")
    br = o.get("by_regime", {})
    if br:
        lines.append("BY REGIME @365d SN-IC:")
        header = "  " + " ".join(f"{f[:4]:>7s}" for f in FACTORS)
        lines.append(header)
        for lab, d in br.items():
            lines.append(f"  [{lab:11s}] " + " ".join(f"{d[f]['ic']:+7.3f}" for f in FACTORS))
    cm = o.get("corr", {})
    if cm:
        lines.append("CORR (within-sector z):")
        for k, v in cm.items():
            if "|" in k and k.split("|")[0] != k.split("|")[1] and v is not None and abs(v) >= 0.15:
                lines.append(f"  {k} = {v}")
    return "\n".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[FACTOR-LIBRARY]\n" + _summary(res))
