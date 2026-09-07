#!/usr/bin/env python3
"""Rebuild the driver model for a list of names, end to end (fix plan).

    python -m scripts.rebuild_driver_models --symbols=AAPL,MSFT [--no-author] [--no-transcripts] [--no-releases] [--no-facts]

Per name, in order: Seam A (forced, against the stated-metric list) ->
observations from every source -> the observability collapse -> Seam B for
whatever is pending -> the consultation, summarised. Prints what each step
did and the price read at the end. Spend per name: one Opus call, a Haiku
call per document, a Sonnet call per untagged claim.
"""
from __future__ import annotations

import json
import sys

from app.integrations.llm_usage import ensure_tracking_for_standalone_run


def main() -> int:
    ensure_tracking_for_standalone_run("rebuild driver models (fix plan)")
    symbols, author, transcripts, releases, facts = [], True, True, True, True
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a == "--no-author":
            author = False
        elif a == "--no-transcripts":
            transcripts = False
        elif a == "--no-releases":
            releases = False
        elif a == "--no-facts":
            facts = False
    if not symbols:
        print("--symbols=A,B required"); return 2
    from app.db import get_engine
    from app.engines.drivers.consultation import consult
    from app.engines.drivers.observations import refresh_driver_kpis, refresh_statement_inputs
    from app.engines.drivers.structure_author import author_structure, collapse_unobserved
    from app.engines.drivers.tagging import tag_claims
    summary = []
    with get_engine().connect() as conn:
        for s in symbols:
            print(f"\n=== {s}")
            if author:
                a = author_structure(s, "us", conn=conn, force=True)
                print(f"  author: status={a.get('status')} v{a.get('version')} archetype={a.get('archetype')} drivers={a.get('drivers')} reasons={a.get('reasons')}")
            if facts:
                si = refresh_statement_inputs(s, "us")
                print(f"  statements: facts={si.get('facts')} segments={si.get('segments')}")
            k = refresh_driver_kpis(s, "us", conn=conn, transcripts=transcripts, releases=releases)
            fe = k.get('filing_events') or {}
            print(f"  material 8-Ks: fetched={(k.get('material_8k_fetch') or {}).get('fetched')} read={fe.get('filings')} claims={fe.get('claims')} rejected={fe.get('rejected')}")
            print(f"  observations: xbrl={k.get('xbrl')} segments={k.get('company_segments')} release={k.get('press_release')} "
                  f"filing={k.get('filing')} release_stats={json.dumps({x: y for x, y in (k.get('press_release_stats') or {}).items() if x != 'documents'})}")
            c = collapse_unobserved(s, "us", conn=conn)
            print(f"  collapse: changed={c.get('changed')} v{c.get('version')} status={c.get('status')} collapsed={[x['segment'] for x in c.get('collapsed') or []]} reasons={c.get('reasons')}")
            if c.get("changed"):
                # a collapse can introduce operating_margin; its XBRL observations exist only once refreshed for the new version
                k2 = refresh_driver_kpis(s, "us", conn=conn, transcripts=False, filings=False)
                print(f"  observations after collapse: xbrl={k2.get('xbrl')} segments={k2.get('company_segments')}")
            t = tag_claims(s, "us", conn=conn, run_model=True)
            print(f"  tags: {t.get('counts')}")
            r = consult(s, "us", conn=conn, persist=True)
            if not r.get("ok"):
                print(f"  consult: NOT OK {r.get('reason')}"); summary.append({"symbol": s, "ok": False}); continue
            st, pr = r["structure"], r["price"]
            unp = [d for d, row in r["drivers"].items() if row["trend"].get("unpriceable")]
            print(f"  consult: v{st['version']} {st['status']} {st['archetype']} spot={pr['spot']} at_trend={pr['at_trend']} "
                  f"common={(pr.get('needs_common_growth_delta') or {}).get('value')} drivers={list(r['drivers'])} unpriceable={unp}")
            summary.append({"symbol": s, "ok": True, "version": st["version"], "drivers": list(r["drivers"]), "unpriceable": unp,
                            "common": (pr.get("needs_common_growth_delta") or {}).get("value")})
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
