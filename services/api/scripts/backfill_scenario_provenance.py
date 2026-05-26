from __future__ import annotations

"""
Backfill per-scenario source attribution + independence onto existing verdicts.

Deterministic, no LLM. For every persisted Lead Analyst verdict
(`lead_analyst:v1` + `lead_analyst:sonnet:v1`) that carries
`checklist_json.per_scenario_assumptions`, resolve each scenario's free-text
`evidence_citations` into classified, source-linked citations and a
per-scenario independence ratio (scenario_provenance.attach_scenario_provenance)
and write the enriched bundle back into checklist_json.

Honest by construction: citations we can't classify are tagged `unclassified`;
scenarios with no independent citation get a 0% independence ratio (we can't
manufacture independent sourcing retroactively — the forward-only validator
fixes that for new runs).

Usage:
    PYTHONPATH=. python scripts/backfill_scenario_provenance.py [--limit N] [--dry-run]
"""

import argparse
import json
import sys

from sqlalchemy import text

sys.path.insert(0, ".")

from app.db import get_engine
from app.engines.scenario_provenance import attach_scenario_provenance


def _loads(v):
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="0 = all")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    eng = get_engine()
    is_sqlite = eng.dialect.name == "sqlite"
    q = (
        "SELECT id, symbol, checklist_json FROM analyst_research "
        "WHERE model_version IN ('lead_analyst:v1', 'lead_analyst:sonnet:v1') "
        "ORDER BY run_ts DESC"
    )
    if args.limit:
        q += f" LIMIT {int(args.limit)}"

    scanned = updated = scenarios_done = no_independent = 0
    with eng.connect() as conn:
        rows = conn.execute(text(q)).fetchall()
        for rid, symbol, cj_raw in rows:
            scanned += 1
            checklist = _loads(cj_raw)
            if not isinstance(checklist, dict):
                continue
            psa = checklist.get("per_scenario_assumptions")
            if not isinstance(psa, dict) or not psa:
                continue
            changed = False
            for scen_name, scen in psa.items():
                if not isinstance(scen, dict):
                    continue
                attach_scenario_provenance(symbol, scen, conn)
                ind = scen.get("independence") or {}
                scenarios_done += 1
                if not ind.get("has_independent"):
                    no_independent += 1
                changed = True
            if not changed:
                continue
            checklist["per_scenario_assumptions"] = psa
            if args.dry_run:
                updated += 1
                continue
            new_cj = json.dumps(checklist)
            if is_sqlite:
                conn.execute(text(
                    "UPDATE analyst_research SET checklist_json = :cj WHERE id = :id"
                ), {"cj": new_cj, "id": rid})
            else:
                conn.execute(text(
                    "UPDATE analyst_research SET checklist_json = CAST(:cj AS JSONB) WHERE id = :id"
                ), {"cj": new_cj, "id": rid})
            updated += 1
        if not args.dry_run:
            conn.commit()

    print(json.dumps({
        "scanned": scanned,
        "rows_updated": updated,
        "scenarios_enriched": scenarios_done,
        "scenarios_lacking_independent": no_independent,
        "dry_run": args.dry_run,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
