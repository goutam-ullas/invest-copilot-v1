# app/evals/pit_survivorship_test.py
"""STEP 4 (first cut) — MEASURE SURVIVORSHIP BIAS DIRECTLY, and re-adjudicate momentum at real power.

WHY THIS TEST FIRST. Every within-sector result this session was measured on ~580 names/anchor drawn from
TODAY's survivors, with MDE ~0.02-0.05 against effects of 0.01-0.03. Two defects, one fix:
  * BIAS: a survivors-only universe silently excludes every name that blew up or got acquired. The distortion is
    plausibly the same order of magnitude as the effects we were adjudicating.
  * POWER: MDE scales ~1/sqrt(cells) (verified: 1466 cells -> MDE 0.115; 8535 -> 0.044 ~= sqrt(5.8)).
`pit_price_daily` fixes both: ~5000 liquid names/anchor, survivorship-free by construction.

THE DESIGN: compute the SAME signal two ways on the SAME anchors —
  (A) FULL PIT universe (survivorship-free: includes names later delisted/acquired), and
  (B) SURVIVORS-ONLY (restricted to tickers still active today — i.e. what our old panel could see).
The difference IS the survivorship bias, measured rather than assumed. If momentum's within-sector IC holds on
(A), the floor is real. If it only exists in (B), our floor was an artifact and the architecture changes.

WHAT THIS CAN AND CANNOT RE-ADJUDICATE (honest scope):
  * CAN: price-only signals — momentum (12-1), 52w-high proximity, short-term reversal. No extra data needed.
  * CANNOT YET: the mom+fund BLEND (+0.018) and FUND@63d (+0.023). Those need `company_facts` fundamentals,
    which we only ever fetched for TODAY's universe -> the fund leg would be survivor-biased even on this panel.
    Fixing that needs an SEC XBRL backfill for delisted CIKs (we do hold `cik` in pit_ticker_reference).
  * CANNOT YET: H3 demand-change, which needs the FMP industry taxonomy; the panel has SIC. A SIC->demand-driver
    map is the (deterministic) bridge — SIC is arguably better anyway since it's PIT-stable.

MEMORY: all feature extraction is done in SQL (as-of closes via DISTINCT ON), never by pulling the panel into
Python — the worker OOM-kills anything large (5000 names x 1245 days would not fit).

    python -m app.evals.pit_survivorship_test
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

log = logging.getLogger(__name__)

HORIZONS = (90, 180, 365)
MOM_LOOKBACK = 365          # 12-month
MOM_SKIP = 21               # ...minus the most recent month (12-1)
MIN_DOLLAR_VOL = 1_000_000.0


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def quarterly_anchors(start="2022-08-01", end="2026-04-01") -> list[str]:
    """Panel starts 2021-07-16, and 12-1 momentum needs a full year of history -> first usable anchor is
    ~2022-08. Fewer anchors than the old survivor panel, but ~9x the names per anchor."""
    out, y, m = [], int(start[:4]), int(start[5:7])
    while f"{y}-{m:02d}-02" <= end:
        out.append(f"{y}-{m:02d}-02")
        m += 3
        if m > 12:
            m, y = m - 12, y + 1
    return out


def monthly_anchors(start="2022-08-01", end="2026-04-01") -> list[str]:
    out, y, m = [], int(start[:4]), int(start[5:7])
    while f"{y}-{m:02d}-02" <= end:
        out.append(f"{y}-{m:02d}-02")
        m += 1
        if m > 12:
            m, y = m - 12, y + 1
    return out


def _asof_closes(conn, d: str, window: int = 12) -> dict[str, tuple[float, float]]:
    """{symbol: (close, dollar_vol)} as of date d — one indexed scan, no Python-side panel load.

    The lower bound is computed in Python (not `:d::date - :w`) because Postgres can't infer the bind
    parameter's type in date arithmetic and errors out.
    """
    d0 = (datetime.strptime(d, "%Y-%m-%d").date() - timedelta(days=window)).isoformat()
    rows = conn.execute(text("""
        SELECT DISTINCT ON (symbol) symbol, close, close*volume AS dv
          FROM pit_price_daily
         WHERE ts <= :d AND ts >= :d0
         ORDER BY symbol, ts DESC
    """), {"d": d, "d0": d0}).fetchall()
    return {str(r[0]): (float(r[1]), float(r[2] or 0)) for r in rows if r[1]}


def _sectors(conn, active_only: bool = False) -> dict[str, str]:
    q = ("SELECT symbol, sector FROM pit_ticker_reference "
         "WHERE sector IS NOT NULL AND ticker_type='CS'")
    if active_only:
        q += " AND active = true"
    return {str(r[0]): r[1] for r in conn.execute(text(q)).fetchall()}


def build(anchors: list[str], horizons=HORIZONS) -> dict[str, list[dict]]:
    """Per anchor: momentum(12-1) + realized returns, for every listed+liquid name. Survivorship-free."""
    eng = get_engine()
    cells: dict[str, list[dict]] = {}
    with eng.connect() as conn:
        sec_all = _sectors(conn)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            at = _asof_closes(conn, a)
            back = _asof_closes(conn, (ad - timedelta(days=MOM_LOOKBACK)).isoformat())
            skip = _asof_closes(conn, (ad - timedelta(days=MOM_SKIP)).isoformat())
            fwd = {h: _asof_closes(conn, (ad + timedelta(days=h)).isoformat()) for h in horizons}
            rows = []
            for s, (c0, dv) in at.items():
                sec = sec_all.get(s)
                if not sec or dv < MIN_DOLLAR_VOL:
                    continue
                b = back.get(s)
                k = skip.get(s)
                if not b or not k or b[0] <= 0 or k[0] <= 0:
                    continue
                mom = k[0] / b[0] - 1.0            # 12-1: return from t-12m to t-1m
                realized = {}
                for h in horizons:
                    f = fwd[h].get(s)
                    realized[h] = (f[0] / c0 - 1.0) if (f and c0 > 0) else None
                rows.append({"symbol": s, "anchor": a, "sector": sec, "mom": mom, "realized": realized})
            cells[a] = rows
            log.info("anchor %s: %d names", a, len(rows))
    return cells


def _z_within_sector(rows: list[dict], key="mom") -> None:
    by = defaultdict(list)
    for r in rows:
        if _finite(r.get(key)):
            by[r["sector"]].append(r)
    for _sec, grp in by.items():
        vals = [r[key] for r in grp]
        if len(vals) < 5:
            for r in grp:
                r[key + "_z"] = None
            continue
        mu = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)) or 1.0
        for r in grp:
            r[key + "_z"] = (r[key] - mu) / sd


def _rows_for(cells, h, survivors: set | None):
    out = []
    for a, rows in cells.items():
        sub = [r for r in rows if (survivors is None or r["symbol"] in survivors)]
        _z_within_sector(sub)
        for r in sub:
            v, rr = r.get("mom_z"), r["realized"].get(h)
            if not _finite(v) or rr is None:
                continue
            out.append({"symbol": r["symbol"], "anchor": a, "horizon": h, "sector": r["sector"],
                        "implied_return": v, "realized_return": rr})
    return out


def run(*, anchors=None, n_boot=300) -> dict[str, Any]:
    anchors = anchors or quarterly_anchors()
    eng = get_engine()
    with eng.connect() as conn:
        survivors = set(_sectors(conn, active_only=True))
    cells = build(anchors)
    out: dict[str, Any] = {
        "n_anchors": len(cells),
        "avg_names_per_anchor": round(sum(len(v) for v in cells.values()) / max(1, len(cells))),
        "n_survivors_in_ref": len(survivors),
        "by_horizon": {},
    }
    for h in HORIZONS:
        R_all = _rows_for(cells, h, None)          # survivorship-FREE
        R_surv = _rows_for(cells, h, survivors)    # survivors-only (what the old panel could see)

        def stat(rws):
            ic = fs.sn_ic(rws)
            ci = fs.bootstrap_ci(rws, "sn_ic", n_boot=n_boot)
            return {"sn_ic": round(ic, 4) if ic is not None else None,
                    "ci95": [round(x, 4) if x is not None else None for x in (ci.get("ci95") or [None, None])],
                    "decile": round(fs.top_bottom_spread(rws, top_frac=0.1) or 0, 4),
                    "n": len(rws), "names": len({r["symbol"] for r in rws})}
        a_s, s_s = stat(R_all), stat(R_surv)
        pd = fs.paired_diff(R_surv, R_all, "sn_ic", n_boot=n_boot)
        out["by_horizon"][h] = {
            "momentum_survivorship_free": a_s,
            "momentum_survivors_only": s_s,
            "survivorship_bias": {
                "ic_gap_survivors_minus_free": (round(s_s["sn_ic"] - a_s["sn_ic"], 4)
                                                if a_s["sn_ic"] is not None and s_s["sn_ic"] is not None else None),
                "paired_diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                "p": round(pd["bootstrap_p_two_sided"], 3) if pd["bootstrap_p_two_sided"] is not None else None,
                "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
            },
        }
    return out


def _summary(o):
    lines = [f"anchors={o['n_anchors']} avg_names/anchor={o['avg_names_per_anchor']} "
             f"survivors_in_ref={o['n_survivors_in_ref']}"]
    for h, d in o["by_horizon"].items():
        f_, s_ = d["momentum_survivorship_free"], d["momentum_survivors_only"]
        b = d["survivorship_bias"]
        lines.append(
            f"[{h}d] FREE ic={f_['sn_ic']} ci={f_['ci95']} n={f_['n']} names={f_['names']} | "
            f"SURV-ONLY ic={s_['sn_ic']} ci={s_['ci95']} n={s_['n']} names={s_['names']} | "
            f"BIAS gap={b['ic_gap_survivors_minus_free']} paired={b['paired_diff']} p={b['p']} MDE={b['mde']}")
    return " || ".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[PIT-SURVIVORSHIP] " + _summary(res))
