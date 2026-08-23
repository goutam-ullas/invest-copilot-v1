"""Criterion (b) for the B.4.1 kernel repair — implied-CAGR variance decomposition.

    var(implied CAGR) = between-sector + within-sector

    between-sector must FALL  (that IS criterion b — the sector-shaped misattribution)
    within-sector  must be PRESERVED  (that is the floor)

Flattening the bar toward a constant kills BOTH components and therefore fails, so
gate and floor are one measurement on one decomposition. Computed from the kernel
alone — no LLM packet required, which is why this is evaluable while gate (a) is not.

Declared in docs/forecasting/prereg-b41-kernel-repair-criteria-2026-08-20.md.

WHY THIS FILE EXISTS
    The baseline (between 17.48e-4, within 110.54e-4, 13.7% share) was measured with
    an ad-hoc harness that was never committed, so the number could be cited but not
    reproduced. Every later configuration has to be compared against it on identical
    machinery or the comparison is not like-for-like.

HAZARD 3 — SABOTAGE THE KEYS BEFORE TRUSTING ANY RUN
    Enabling a channel is a TWO-KEY turn: `apply_fix=True` AND the channel's
    XE_INVERSION_* env flag. A first attempt at the #2b/#3 re-grade passed apply_fix
    at its default False, so all four configs returned byte-identical output and it
    would have been reported as "the fixes are inert" with the switch never connected.
    `--sabotage` proves both keys move the number before any measurement is believed.

    cd services/api && PYTHONPATH=. python scripts/measure_kernel_sector_dispersion.py --sabotage
    cd services/api && PYTHONPATH=. python scripts/measure_kernel_sector_dispersion.py --symbols AAPL,KO,...
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from sqlalchemy import text

from app.db import get_engine
from app.engines.expectations import expectations_inversion as xe

# --------------------------------------------------------------------------
# THE PINNED UNIVERSE — declared 2026-08-21, before the repair is written.
# --------------------------------------------------------------------------
# ru:v2 xe_coverable() = the frozen research CORE minus the names the FCF
# inversion structurally cannot price. 103 names, sha recorded below.
#
# Why this one, and why it is not a choice made to flatter a result:
#   * FROZEN IN CODE with a membership hash (research_universe.universe_sha()),
#     so a silent change is detectable. Its own docstring says git history is the
#     pre-registration, precisely because a table row can be edited quietly.
#   * REPRESENTATIVE BY CONSTRUCTION — stratified on sector, size and style, which
#     is exactly what a between/within-SECTOR decomposition requires. A
#     holdings-weighted universe (ru:v1) would have weighted the sector means by
#     one seeded portfolio.
#   * DERIVED 2026-07-30 FOR AN UNRELATED PURPOSE, three weeks before this repair.
#   * CORE ONLY, never the tail. research_universe is explicit that the tail is
#     deliberately unfrozen because "nothing is scored cross-sectionally on the
#     tail" — and this is a cross-sectional score.
#   * xe_coverable() rather than CORE, so structurally non-invertible names are out
#     of the denominator from the start and a config cannot move `n` by changing
#     invertibility on names that were never invertible anyway.
#
# The recorded 94-symbol baseline in the prereg cannot be reproduced: which 94 was
# never written down. That is why this is pinned now.
UNIVERSE_ID = "ru:v2/xe_coverable"
UNIVERSE_SHA = "20375c1a71c06a1f7db3ed3660b8232f289f5a89e462a7ef5a53796550db8118"


def pinned_universe() -> tuple:
    """The declared measurement universe, with its hash verified.

    Raises if the frozen membership has drifted — a moved universe silently
    invalidates every comparison against the baseline, which is the whole reason
    criterion (b) was unfalsifiable before this was pinned.
    """
    from app.evals import research_universe as ru
    sha = ru.universe_sha()
    if sha != UNIVERSE_SHA:
        raise RuntimeError(
            f"ru:v2 membership has changed: {sha} != declared {UNIVERSE_SHA}. "
            "Every comparison against the frozen baseline is invalid until this "
            "is reconciled deliberately.")
    return ru.xe_coverable()


CHANNELS = {
    "buyback": "XE_INVERSION_BUYBACK_ENABLED",
    "exit_multiple": "XE_INVERSION_EXIT_MULTIPLE_ENABLED",
    "quality_wacc": "XE_INVERSION_QUALITY_WACC_ENABLED",
    "quality_exit_premium": "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED",
    "margin_headroom": "XE_INVERSION_MARGIN_HEADROOM_ENABLED",
}
# Production runs #1+#2 only; #3 and #2b are built but deliberately unset.
BASELINE_CHANNELS = ("buyback", "exit_multiple")


# The module reads these env vars ONCE, at import, into module-level constants
# (expectations_inversion.py:74, :93). Setting os.environ afterwards does nothing —
# the first version of this harness did exactly that and the sabotage test caught it:
# key 2 read "0 names moved" not because the flags were inert but because they had
# been baked at import, and on prod they are already set to 1. Patch the constants.
# (was a second copy of CHANNELS; it drifted the moment a channel was added —
#  margin_headroom reached os.environ but never the module constant, so the
#  channel measured as inert. One mapping now, no second place to forget.)


def set_channels(names) -> None:
    wanted = set(names)
    for key, const in CHANNELS.items():
        # FAIL LOUD. An earlier version guarded this with hasattr and skipped
        # silently when the constant was absent -- which is exactly what happens
        # when the running image predates the channel. The measurement then
        # returned a perfectly clean "no effect" for a channel that was never
        # switched on, and the zero looked like a result. A channel under test
        # that does not exist is an error, not a null.
        if not hasattr(xe, const):
            raise RuntimeError(
                f"channel {key!r} ({const}) is absent from the loaded "
                f"expectations_inversion at {getattr(xe, '__file__', '?')}. "
                "The running image predates it -- shadow-load the modified module "
                "before measuring, or the result is meaningless.")
        setattr(xe, const, key in wanted)
        os.environ[const] = "1" if key in wanted else "0"


def collect(conn, symbols, *, apply_fix: bool = True) -> list[dict]:
    """Implied 5y CAGR + sector per symbol. Non-invertible names are DROPPED and
    counted — a config must not improve a statistic by shedding names, so the
    caller compares n as well as the components."""
    rows = []
    for sym in symbols:
        try:
            r = xe.invert_expectations(sym, conn=conn, apply_fix=apply_fix)
        except Exception:
            continue
        if not r or not r.get("ok") or not r.get("invertible"):
            continue
        # GOTCHA: implied_5y_cagr is NESTED under result["implied"], not top-level.
        g = ((r.get("implied") or {}).get("implied_5y_cagr"))
        sec = r.get("sector") or (r.get("meta") or {}).get("sector")
        if g is None or not sec:
            continue
        rows.append({"symbol": sym, "sector": sec, "implied_5y_cagr": float(g)})
    return rows


def decompose(rows) -> dict:
    """One-way ANOVA of implied CAGR on sector. Population variances (÷n), matching
    the recorded baseline convention."""
    if len(rows) < 2:
        return {"ok": False, "reason": "too_few", "n": len(rows)}
    vals = [r["implied_5y_cagr"] for r in rows]
    n = len(vals)
    grand = sum(vals) / n
    by_sec: dict[str, list[float]] = {}
    for r in rows:
        by_sec.setdefault(r["sector"], []).append(r["implied_5y_cagr"])
    between = sum(len(v) * (sum(v) / len(v) - grand) ** 2 for v in by_sec.values()) / n
    within = sum(sum((x - sum(v) / len(v)) ** 2 for x in v) for v in by_sec.values()) / n
    total = sum((x - grand) ** 2 for x in vals) / n
    return {
        "ok": True, "n": n, "n_sectors": len(by_sec),
        "total_e4": round(total * 1e4, 2),
        "between_e4": round(between * 1e4, 2),
        "within_e4": round(within * 1e4, 2),
        "between_share": round(between / total, 4) if total > 0 else None,
        "total_sd_pp": round(total ** 0.5 * 100, 2),
        "sector_means": {s: round(sum(v) / len(v) * 100, 1) for s, v in sorted(by_sec.items())},
    }


def sabotage(conn, symbols, under_test=None) -> dict:
    """Prove BOTH keys move the number, FOR THE CHANNEL UNDER TEST.

    `under_test` defaults to the baseline channels, which is what the first
    version silently did — and it reported "BOTH KEYS CONNECTED" while the
    channel actually being measured was never switched on. Always pass the
    channel you are about to measure.
    """
    chans = tuple(under_test) if under_test else BASELINE_CHANNELS
    set_channels(chans)
    base = collect(conn, symbols, apply_fix=True)
    set_channels(tuple(c for c in chans if c not in (under_test or ())) if under_test else ())
    off = collect(conn, symbols, apply_fix=True)
    set_channels(chans)
    on = collect(conn, symbols, apply_fix=True)
    fix_off = collect(conn, symbols, apply_fix=False)

    def gmap(rs):
        return {r["symbol"]: round(r["implied_5y_cagr"], 6) for r in rs}
    k1 = sum(1 for s in gmap(on) if gmap(fix_off).get(s) != gmap(on)[s])
    k2 = sum(1 for s in gmap(on) if gmap(off).get(s) != gmap(on)[s])
    return {
        "key1_apply_fix_moves_n_names": k1,
        "key2_env_flags_move_n_names": k2,
        "key1_connected": k1 > 0,
        "key2_connected": k2 > 0,
        "verdict": ("BOTH KEYS CONNECTED" if k1 > 0 and k2 > 0
                    else "A KEY IS INERT — do not trust any measurement"),
        "_n_base": len(base),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="")
    ap.add_argument("--channels", default=",".join(BASELINE_CHANNELS))
    ap.add_argument("--sabotage", action="store_true")
    ap.add_argument("--limit", type=int, default=120)
    a = ap.parse_args()

    eng = get_engine()
    with eng.connect() as conn:
        if a.symbols:
            syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
        else:
            syms = list(pinned_universe())
        if a.sabotage:
            print(json.dumps(sabotage(conn, syms), indent=2))
            return
        chans = tuple(c for c in a.channels.split(",") if c)
        set_channels(chans)
        out = decompose(collect(conn, syms, apply_fix=True))
        out["channels"] = list(chans)
        print(json.dumps(out, indent=2))


if __name__ == "__main__":
    sys.exit(main())
