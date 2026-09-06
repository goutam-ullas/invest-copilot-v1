#!/usr/bin/env python3
"""KPI observations for a list of names (driver-model plan, Phase 2).

    python -m scripts.refresh_driver_kpis --symbols=AAPL,MSFT [--no-transcripts] [--model=claude-haiku-4-5]

Prints, per name, how many observations each source wrote, what the extractor
reported vs admitted (and why it rejected the rest), and the coverage gate.
"""
from __future__ import annotations

import json
import sys

from app.integrations.llm_usage import ensure_tracking_for_standalone_run


def main() -> int:
    ensure_tracking_for_standalone_run("driver KPI observations (Phase 2)")
    symbols, transcripts, model, filings, releases = [], True, None, True, True
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a == "--no-transcripts":
            transcripts = False
        elif a == "--no-releases":
            releases = False
        elif a == "--no-filings":
            filings = False
        elif a.startswith("--model="):
            model = a.split("=", 1)[1]
    if not symbols:
        print("--symbols=A,B required"); return 2
    from app.engines.drivers.observations import refresh_driver_kpis
    summary = []
    for s in symbols:
        r = refresh_driver_kpis(s, "us", transcripts=transcripts, model=model, filings=filings, releases=releases)
        cov = r.get("coverage") or {}
        print(f"\n{s}: ok={r.get('ok')} v{r.get('structure_version')} xbrl={r.get('xbrl')} segments={r.get('company_segments')} "
              f"press_release={r.get('press_release')} transcript={r.get('transcript')}"
              + (f"  error={r.get('error')}" if r.get('error') else ""))
        print(f"   filing={r.get('filing')} stats={json.dumps({k: v for k, v in (r.get('filing_stats') or {}).items() if k != 'documents'})}")
        print(f"   8-K fetch: {json.dumps(r.get('press_release_fetch'))}")
        print(f"   release extraction: {json.dumps(r.get('press_release_stats'))}")
        for did, c in (cov.get("drivers") or {}).items():
            print(f"   {did:44s} n={c['n']:3d} quarterly={c['quarterly']:2d} sources={','.join(c['sources']) or '-':30s} gate={'ok' if c['meets_gate'] else '--'}")
        share = cov.get("share_with_4_quarterly")
        print(f"   GATE share of drivers with >=4 quarterly + provenance: {share if share is None else f'{share:.0%}'} ({cov.get('n_meeting')}/{cov.get('n_drivers')})")
        summary.append({"symbol": s, "share": share, "n_meeting": cov.get("n_meeting"), "n_drivers": cov.get("n_drivers")})
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
