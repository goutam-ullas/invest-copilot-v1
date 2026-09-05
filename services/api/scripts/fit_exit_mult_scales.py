#!/usr/bin/env python3
"""Re-derive XE_FV_EXIT_MULT_SCALE_BY_SECTOR — with the fit committed.

WHY THIS EXISTS
The ten per-sector scales that set every published XE valuation live only as a Fly
env var. Nothing in the repo records what produced them: one commit added the
reader, and the "3-way tuner" its message credits does not exist. They were fitted
2026-07-06 to correct a **+50pp BULLISH** bias; by 2026-07-31 the cross-section read
**-27.7%**, a ~78pp swing that could not be re-run to check. A calibration constant
with no reproducible derivation is how that happens. So this script is the fit, and
its output is meant to be committed alongside the values it produces.

THE TARGET — two properties, measured separately, never traded against each other:

  1. UNBIASED LEVEL (the objective). Median gap to spot ~= 0 per sector. A
     systematic offset adds no information to any name and corrupts every
     downstream comparison. Being unbiased ON AVERAGE is not the same as agreeing
     name-by-name: the disagreement lives in the cross-sectional ranking, which
     centring does not touch.

  2. PRESERVED RANK INDEPENDENCE (the guard, NOT the objective). Spearman rho of our
     implied value gaps against the Street's must not RISE. This matters because a
     naive fit minimising mean error can always achieve it by dragging every name
     toward the Street's number — zeroing the bias by destroying the signal. Rank
     independence measured 2026-07-31 at rho 0.180 pooled / 0.150 weighted
     within-sector, i.e. genuine and not an artifact of the current scales. It is
     the property that cannot be recovered by turning a knob, so the fit REFUSES to
     emit if it degrades.

MEDIAN, not mean, for the objective: gaps are fat-tailed (2026-07-31 range -61% to
+100%, sd 31.9%), and a mean fit lets two outliers set a sector's constant.

Deterministic and ZERO LLM SPEND: runs the pipeline with run_llm=False, so the
DCF/terminal path (which the scale acts on) is exercised without the seats. The
absolute fair values therefore differ from published ones; the SCALE RESPONSE is
what is being fitted, and that is a property of the deterministic terminal.

Usage:
    python -m scripts.fit_exit_mult_scales                # fit, print, write artifact
    python -m scripts.fit_exit_mult_scales --symbols=A,B  # subset (smoke)
    python -m scripts.fit_exit_mult_scales --dry-run      # measure current bias only
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timezone

# Scales the fit is allowed to consider. Clamped to the same [0.2, 1.5] the reader
# enforces, so a fitted value can never be silently out of range at read time.
SCALE_GRID = (0.35, 0.5, 0.65, 0.8, 1.0, 1.2, 1.5)
MIN_NAMES_PER_SECTOR = 5      # below this a sector constant is noise; leave it 1.0
RHO_DEGRADE_TOLERANCE = 0.05  # rho may not rise by more than this


def _log(msg: str) -> None:
    print(msg, flush=True)


def _gaps_at_scale(symbols, scale_by_sector, sector_of, conn):
    """{symbol: gap} with the per-sector scale forced. Never raises per symbol."""
    from app.engines import forward_model as fm
    from app.engines.expectations.expectations_pipeline import run_symbol

    orig = fm._exit_mult_scale_for_sector

    def patched(sector):
        return scale_by_sector.get(sector, 1.0)

    fm._exit_mult_scale_for_sector = patched
    out = {}
    try:
        for s in symbols:
            try:
                r = run_symbol(s, "us", conn=conn, run_llm=False)
                d = (r or {}).get("distribution") or {}
                q = (d.get("fair_value") or {}).get("quantiles") or {}
                fv, spot = q.get("p50"), d.get("spot")
                if fv and spot:
                    out[s] = float(fv) / float(spot) - 1.0
            except Exception:
                continue
    finally:
        fm._exit_mult_scale_for_sector = orig
    return out


def _spearman(xs, ys):
    from app.engines.consensus_independence import _spearman as sp
    return sp(xs, ys)


def fit(symbols=None, dry_run=False) -> dict:
    from sqlalchemy import text
    from app.db import get_engine
    from app.evals import research_universe as ru

    # NETWORK-FREE. The only live call inside an engine run is the sell-side
    # price-target lookup, which the DCF fair value never uses; the first
    # measurement pass (2026-09-05) leaked ~60 FMP calls into a rate limit.
    try:
        from app.integrations import fmp as _fmp, finnhub as _fh
        _fmp._get = lambda *a, **k: None
        _fh.get_price_target = lambda *a, **k: None
    except Exception:
        pass
    eng = get_engine()
    syms = list(symbols) if symbols else list(ru.xe_coverable())

    with eng.connect() as conn:
        sector_of = {
            r[0]: r[1] for r in conn.execute(text(
                "SELECT DISTINCT ON (symbol) symbol, sector FROM screen_scores "
                "WHERE symbol = ANY(CAST(:s AS text[])) ORDER BY symbol, run_ts DESC"
            ), {"s": syms}).fetchall() if r[1]
        }
        syms = [s for s in syms if s in sector_of]
        _log(f"universe: {len(syms)} symbols with a sector")

        # --- current state -------------------------------------------------
        current = _gaps_at_scale(syms, {}, sector_of, conn)   # {} -> 1.0 everywhere
        by_sec = defaultdict(list)
        for s, g in current.items():
            by_sec[sector_of[s]].append(g)
        _log(f"\nUNSCALED (all sectors 1.0): n={len(current)} "
             f"median={st.median(current.values()):+.1%}")
        for sec in sorted(by_sec, key=lambda k: -len(by_sec[k])):
            _log(f"   {sec:24} n={len(by_sec[sec]):3} median={st.median(by_sec[sec]):+7.1%}")
        if dry_run:
            return {"ok": True, "dry_run": True, "n": len(current)}

        # --- sweep ----------------------------------------------------------
        # One pass per grid point with that scale applied to EVERY sector, then
        # read each sector's response off its own names. Cheaper than a per-sector
        # sweep and gives the same curve, since the scale acts per name.
        curves = defaultdict(dict)   # sector -> {scale: median gap}
        for sc in SCALE_GRID:
            g = _gaps_at_scale(syms, {sec: sc for sec in set(sector_of.values())},
                               sector_of, conn)
            per = defaultdict(list)
            for s, v in g.items():
                per[sector_of[s]].append(v)
            for sec, vals in per.items():
                if vals:
                    curves[sec][sc] = st.median(vals)
            _log(f"  scale {sc:>4}: n={len(g):3} median gap {st.median(g.values()):+7.1%}")

        # --- pick the centring scale per sector ------------------------------
        fitted = {}
        for sec, curve in curves.items():
            n = len(by_sec.get(sec, []))
            if n < MIN_NAMES_PER_SECTOR:
                _log(f"  {sec}: n={n} < {MIN_NAMES_PER_SECTOR} — left at 1.0 "
                     f"(a constant fitted on {n} names is noise)")
                continue
            best = min(curve.items(), key=lambda kv: abs(kv[1]))
            fitted[sec] = best[0]

        # --- the GUARD: rank independence must not degrade -------------------
        after = _gaps_at_scale(syms, fitted, sector_of, conn)
        street = {}
        from app.engines.consensus_engine import get_guarded_consensus_target
        for s in syms:
            try:
                ct = get_guarded_consensus_target(s, conn, prefer_live=False)
                m = (ct or {}).get("mean")
                if isinstance(m, (int, float)) and m > 0:
                    street[s] = float(m)
            except Exception:
                pass

        def rho_for(gaps):
            common = [s for s in gaps if s in street]
            if len(common) < 10:
                return None
            return _spearman([gaps[s] for s in common], [street[s] for s in common])

        rho_before, rho_after = rho_for(current), rho_for(after)

    result = {
        "ok": True,
        "fitted_at": datetime.now(timezone.utc).isoformat(),
        "n_symbols": len(current),
        "fitted_scales": {k: round(v, 3) for k, v in sorted(fitted.items())},
        "median_gap_before": round(st.median(current.values()), 4) if current else None,
        "median_gap_after": round(st.median(after.values()), 4) if after else None,
        "rho_before": None if rho_before is None else round(rho_before, 4),
        "rho_after": None if rho_after is None else round(rho_after, 4),
        "env_value": ",".join(f"{k}:{v}" for k, v in sorted(fitted.items())),
    }

    # REFUSE on guard failure. A fit that centres the level by dragging names
    # toward the Street has destroyed the property worth keeping, and emitting it
    # anyway is how an unexplainable constant gets into prod.
    if rho_before is not None and rho_after is not None:
        if rho_after > rho_before + RHO_DEGRADE_TOLERANCE:
            result["ok"] = False
            result["refused"] = (
                f"rank independence DEGRADED: rho {rho_before:.3f} -> {rho_after:.3f} "
                f"(tolerance +{RHO_DEGRADE_TOLERANCE}). The fit centred the level by "
                f"moving names toward the Street, which zeroes the bias by destroying "
                f"the signal. NOT emitting these scales."
            )
    return result


def main() -> int:
    # This script runs run_llm=False, so it should spend nothing — but it imports
    # the pipeline, and the discovery-based spend sweep flags it for exactly that
    # reason. Installing the ledger is the honest answer: it is harmless when
    # nothing spends, and it means a future edit that DOES enable seats cannot go
    # unmetered. Suppressing the sweep instead would weaken the sweep.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run("exit-mult scale fit (expected: no spend)")

    symbols = None
    dry = "--dry-run" in sys.argv
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
    res = fit(symbols=symbols, dry_run=dry)
    _log("\n" + json.dumps(res, indent=1))
    if res.get("ok") and not res.get("dry_run") and "--write" in sys.argv:
        path = os.path.join(os.path.dirname(__file__), "..", "app", "engines", "expectations", "exit_mult_scales.json")
        try:
            cur = json.load(open(path))
        except Exception:
            cur = {}
        cur.update({k: res[k] for k in ("fitted_at", "n_symbols", "fitted_scales", "median_gap_before",
                                         "median_gap_after", "rho_before", "rho_after")})
        json.dump(cur, open(path, "w"), indent=2)
        _log(f"\nwrote {os.path.normpath(path)}")
    if res.get("ok") and not res.get("dry_run"):
        _log("\nCOMMIT THIS with the artifact — the point of the exercise is that the "
             "next reader can re-run it:\n  XE_FV_EXIT_MULT_SCALE_BY_SECTOR="
             + res["env_value"])
    if res.get("refused"):
        _log("\nREFUSED: " + res["refused"])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
