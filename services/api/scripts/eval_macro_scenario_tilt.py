#!/usr/bin/env python3
"""Macro Research Desk — Track A1 eval harness (read-only, no writes).

Loads a sample of persisted `lead_analyst:v1` verdicts spanning sectors, applies
`compute_macro_scenario_tilt` to each, and prints a table:
  symbol | sector | pre {bull/base/bear} | post {bull/base/bear} | Δbear_pp | rationale

Use it to sanity-check the tilt DIRECTION is sensible given the CURRENT regime:
  • cyclicals tilt more bearish than defensives in a late-cycle/inverted regime,
  • defensives / constructive (lean_into / top-tercile) names barely move or
    tilt bullish,
  • names whose base-rate conditions aren't met don't get spurious recession tilt.

Run (against prod, read-only):
  cd services/api && source .venv/bin/activate
  PYTHONPATH=. python scripts/eval_macro_scenario_tilt.py [--limit 60] [--region us]

Pipe over Fly ssh if you don't have NEON_CONN_STR locally:
  cat scripts/eval_macro_scenario_tilt.py | fly ssh console -a api-morning-silence-6501 -C "python -"
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

logging.basicConfig(level=logging.ERROR, format="%(name)s: %(message)s")

from sqlalchemy import text

from app.db import get_engine
from app.engines.macro_scenario_tilt import compute_macro_scenario_tilt


def _jload(v):
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def _probs_from_row(checklist, target_range) -> dict | None:
    """Extract {bull, base, bear} from a persisted row. Prefer the checklist's
    scenario_probabilities, fall back to target_range.probabilities."""
    for src in (checklist, target_range):
        d = _jload(src) or {}
        sp = d.get("scenario_probabilities") or d.get("probabilities")
        if isinstance(sp, dict) and all(k in sp for k in ("bull", "base", "bear")):
            return {"bull": sp["bull"], "base": sp["base"], "bear": sp["bear"]}
    return None


def _fmt_triad(p: dict | None) -> str:
    if not isinstance(p, dict):
        return "      n/a      "
    try:
        return f"{float(p['bull']):.2f}/{float(p['base']):.2f}/{float(p['bear']):.2f}"
    except Exception:
        return "      n/a      "


def _load_sample(eng, limit: int, region: str) -> list[dict]:
    is_pg = eng.dialect.name != "sqlite"
    # One latest row per symbol, spanning sectors. Join sector from
    # company_profiles when available.
    if is_pg:
        sql = """
            SELECT ar.symbol, ar.checklist_json, ar.target_range, cp.sector
            FROM (
                SELECT DISTINCT ON (symbol) symbol, checklist_json, target_range, run_ts
                FROM analyst_research
                WHERE model_version = 'lead_analyst:v1'
                  AND region = :region
                ORDER BY symbol, run_ts DESC
            ) ar
            LEFT JOIN company_profiles cp ON cp.symbol = ar.symbol
            ORDER BY cp.sector NULLS LAST, ar.symbol
            LIMIT :limit
        """
    else:
        sql = """
            SELECT ar.symbol, ar.checklist_json, ar.target_range, cp.sector
            FROM analyst_research ar
            LEFT JOIN company_profiles cp ON cp.symbol = ar.symbol
            WHERE ar.model_version = 'lead_analyst:v1' AND ar.region = :region
            GROUP BY ar.symbol
            ORDER BY cp.sector, ar.symbol
            LIMIT :limit
        """
    with eng.connect() as conn:
        rows = conn.execute(text(sql), {"region": region.lower(), "limit": limit}).fetchall()
    out = []
    for r in rows:
        m = r._mapping
        out.append({
            "symbol": m["symbol"],
            "checklist": m["checklist_json"],
            "target_range": m["target_range"],
            "sector": m["sector"],
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--region", default="us")
    args = ap.parse_args()

    eng = get_engine()
    sample = _load_sample(eng, args.limit, args.region)
    if not sample:
        print("No lead_analyst:v1 rows found.")
        return 1

    # Show the live macro context up front so the directionality reads in
    # context (regime + the live recession-condition signals).
    try:
        from app.engines.macro_regime import get_latest_regime
        from app.engines.macro_panel import get_latest_panel
        from app.engines.macro_view import get_macro_view
        reg = (get_latest_regime() or {}).get("regime")
        panel = get_latest_panel() or {}
        view = get_macro_view(args.region) or {}
        fe = view.get("favored_exposures") or {}
        print("=" * 110)
        print(f"LIVE MACRO CONTEXT (region={args.region})")
        print(f"  regime           : {reg}")
        print(f"  t10y2y           : {panel.get('t10y2y')}  (curve inverted if < 0)")
        print(f"  lei_yoy          : {panel.get('lei_yoy')}  (LEI condition if < -2)")
        print(f"  bamlh0a0hym2     : {panel.get('bamlh0a0hym2')}  (HY condition if > 5)")
        print(f"  vixcls / gpr     : {panel.get('vixcls')} / {panel.get('gpr_index')}")
        print(f"  view.confidence  : {view.get('confidence')}")
        print(f"  lean_into        : {fe.get('lean_into')}")
        print(f"  avoid            : {fe.get('avoid')}")
        print("=" * 110)
    except Exception as e:
        print(f"(macro context unavailable: {e})")

    header = f"{'SYMBOL':<8} {'SECTOR':<24} {'PRE bull/base/bear':<20} {'POST bull/base/bear':<20} {'ΔBEAR':>7}  RATIONALE"
    print(header)
    print("-" * len(header))

    applied_n = 0
    deltas: list[float] = []
    for row in sample:
        pre = _probs_from_row(row["checklist"], row["target_range"])
        if pre is None:
            continue
        res = compute_macro_scenario_tilt(
            scenario_probs=pre,
            symbol=row["symbol"],
            sector=row["sector"],
            region=args.region,
        )
        post = res["tilted"]
        db = res["delta_bear_pp"]
        if res["applied"]:
            applied_n += 1
            deltas.append(db)
        sector = (row["sector"] or "?")[:24]
        print(
            f"{row['symbol']:<8} {sector:<24} {_fmt_triad(pre):<20} "
            f"{_fmt_triad(post):<20} {db:>+6.1f}  {res['rationale'][:60]}"
        )

    print("-" * len(header))
    print(f"rows={len(sample)}  applied={applied_n}")
    if deltas:
        bear = [d for d in deltas if d > 0]
        bull = [d for d in deltas if d < 0]
        print(
            f"  Δbear>0 (bear tilt): {len(bear)}   "
            f"Δbear<0 (bull tilt): {len(bull)}   "
            f"mean Δbear: {sum(deltas)/len(deltas):+.1f}pp   "
            f"max bear: {max(deltas):+.1f}pp   max bull: {min(deltas):+.1f}pp"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
