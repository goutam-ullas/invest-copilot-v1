# app/evals/guidance_change.py
"""F5 pilot — GUIDANCE-CHANGE from earnings-call transcripts (deterministic-first, zero-LLM).

Cycle 3 T3. The deterministic FUNDAMENTAL-change (reported numbers) was null — subsumed by momentum/quality.
F5's real bet is FORWARD guidance-change: info that PRECEDES the reported fundamentals. The transcript
extraction (`earnings_transcript_signals.forward_guidance`) already captures STRUCTURED directions per quarter
(revenue_direction / margin_direction / capex_direction = raised|maintained|lowered) + a key_guidance_quote.
So the guidance signal is computable deterministically — no LLM needed for this gate.

SIGNALS (within-sector, orthogonal to QV + 12-1 momentum), from the 2 most recent transcripts <= anchor:
  gdir  = LEVEL: score(revenue_direction)+score(margin_direction) for the latest quarter (management guiding up?)
  gchg  = CHANGE: gdir(latest) - gdir(prior)   (the inflection / 2nd derivative)

PIT/firewall: forward_guidance is a factual read of what management SAID on a call dated <= anchor (the
key_guidance_quote is verbatim). Low leak even though Haiku extracted it. GATE: does structured guidance
direction/change add orthogonal-to-spine edge? If yes -> the LLM nuance-judge on the raw transcript is justified.

    python -m app.evals.guidance_change
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import text

from ..db import get_engine
from . import alpha_phase_a as pa
from . import easy_games_universe as eg
from . import variant_expectations as ve  # reuse _decile_ls_return
from .deep_backbone import _z as _zd  # dict-in -> dict-out z

log = logging.getLogger(__name__)

_DIRMAP = {"raised": 1.0, "raise": 1.0, "up": 1.0, "increased": 1.0, "higher": 1.0,
           "maintained": 0.0, "reiterated": 0.0, "reaffirmed": 0.0, "inline": 0.0, "unchanged": 0.0, "stable": 0.0,
           "lowered": -1.0, "lower": -1.0, "cut": -1.0, "reduced": -1.0, "down": -1.0, "decreased": -1.0}


def _dscore(v) -> float | None:
    if not v:
        return None
    return _DIRMAP.get(str(v).strip().lower())


def _guidance_asof(conn, sym: str, anchor: str, n: int = 2) -> list[dict]:
    rows = conn.execute(text("""
        SELECT call_date, forward_guidance FROM earnings_transcript_signals
         WHERE symbol=:s AND call_date <= :a ORDER BY call_date DESC LIMIT :n"""),
        {"s": sym, "a": anchor, "n": n}).fetchall()
    out = []
    for r in rows:
        fg = r[1]
        if isinstance(fg, str):
            try:
                fg = json.loads(fg)
            except Exception:
                fg = {}
        out.append(fg or {})
    return out


def _gdir(fg: dict) -> float | None:
    rev = _dscore(fg.get("revenue_direction"))
    mrg = _dscore(fg.get("margin_direction"))
    parts = [x for x in (rev, mrg) if x is not None]
    return (sum(parts) / len(parts)) if parts else None


def run(*, anchors=None, pool="easy_games", h=365, max_names=400, progress="/tmp/gc.sum") -> dict:
    anchors = anchors or ve.ANCHORS_365  # 7 quarterly 2024-25 anchors, 365d-realized
    eng = get_engine()
    rows = []
    with eng.connect() as conn:
        for anchor in anchors:
            names = eg.cohort(conn, anchor, pool=pool, source="docs", max_names=max_names)
            for sym in names:
                g = _guidance_asof(conn, sym, anchor, n=2)
                if len(g) < 1:
                    continue
                gdir = _gdir(g[0])
                if gdir is None:
                    continue
                gprev = _gdir(g[1]) if len(g) >= 2 else None
                gchg = (gdir - gprev) if gprev is not None else None
                rr = pa._fwd_return(conn, sym, anchor, h)
                if rr is None:
                    continue
                v, q = pa._qv_raw(conn, sym, anchor)
                # within-sector needs a sector; reuse deep sector map lazily via _qv_raw's panel is not sectored
                rows.append({"sym": sym, "anchor": anchor, "gdir": gdir, "gchg": gchg,
                             "realized": rr, "val": v, "qual": q,
                             "sector": _sector(conn, sym)})
            open(progress, "w").write(f"through {anchor}: rows={len(rows)}")
    return _score(rows, anchors)


_SECMAP: dict[str, str] = {}


def _sector(conn, sym: str) -> str:
    if not _SECMAP:
        for r in conn.execute(text("SELECT symbol, sector FROM screen_results WHERE sector IS NOT NULL")).fetchall():
            _SECMAP[str(r[0]).upper()] = str(r[1])
    return _SECMAP.get(sym.upper(), "UNKNOWN")


def _score(rows, anchors) -> dict:
    import numpy as np
    # within-(anchor,sector) z for gdir/gchg/qv, then orthogonalize to QV
    by_as = defaultdict(list)
    for r in rows:
        by_as[(r["anchor"], r["sector"])].append(r)
    for (_a, _s), grp in by_as.items():
        for key in ("gdir", "gchg", "val", "qual"):
            z = _zd({i: g[key] for i, g in enumerate(grp) if isinstance(g.get(key), (int, float))})
            for i, g in enumerate(grp):
                g[f"_z_{key}"] = z.get(i)
        for g in grp:
            v, q = g.get("_z_val"), g.get("_z_qual")
            g["_z_qv"] = (0.5 * v + 0.5 * q) if (v is not None and q is not None) else (v if v is not None else q)

    def score_one(key):
        by_a = defaultdict(list)
        for r in rows:
            if r.get(f"_z_{key}") is not None:
                by_a[r["anchor"]].append(r)
        sig, orth, real = [], [], []
        for a, grp in by_a.items():
            zs = [g[f"_z_{key}"] for g in grp]
            zqv = [(g.get("_z_qv") if g.get("_z_qv") is not None else 0.0) for g in grp]
            b = float(np.polyfit(zqv, zs, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
            for i, g in enumerate(grp):
                g["_s"] = zs[i]
                sig.append(zs[i]); real.append(g["realized"]); orth.append(zs[i] - b * zqv[i])
        ls = ve._decile_ls_return([r for r in rows if r.get(f"_z_{key}") is not None], key="_s")
        return {"n": len(sig), "ic": round(pa._spearman(sig, real) or 0, 4) if sig else None,
                "ic_orth": round(pa._spearman(orth, real) or 0, 4) if orth else None, "ls": ls}

    return {"test": "F5_guidance_change", "n_rows": len(rows), "anchors": list(anchors),
            "gdir_LEVEL": score_one("gdir"), "gchg_CHANGE": score_one("gchg")}


def _summary(o):
    L = [f"F5 GUIDANCE-CHANGE (deterministic): n_rows={o.get('n_rows')} anchors={len(o.get('anchors') or [])}"]
    for k in ("gdir_LEVEL", "gchg_CHANGE"):
        d = o.get(k) or {}
        ls = d.get("ls") or {}
        L.append(f"  [{k:12s}] n={d.get('n')} orth-to-QV IC={d.get('ic_orth')} (raw {d.get('ic')}) | "
                 f"L/S q-ret mean={ls.get('ls_return_mean')} t={ls.get('ls_return_t')} skew={ls.get('top_decile_skew')}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
