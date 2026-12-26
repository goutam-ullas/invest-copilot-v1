"""Validate the SPAC extraction schema on a HANDFUL of real 424B4 filings, before the full crawl.

~20 filings at $0.0037 each is about SEVEN CENTS. The full narrow crawl is ~$15. A schema that
extracts the wrong field — a total trust size instead of the per-share amount, a warrant strike, a
share count — would produce plausible-looking numbers at full cost and define a redemption floor
that does not exist. That is worse than extracting nothing, because the strategy would be measured
against a fiction.

So: run a few, PRINT THE EXTRACTIONS, and look at them.

    python scripts/validate_spac_extraction.py --n 20
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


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
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--year", type=int, default=2021)   # peak SPAC vintage -> dense 424B4 supply
    ap.add_argument("--q", type=int, default=1)
    args = ap.parse_args()
    _ensure_env()

    from app.evals import merger_crawl as mc
    from app.evals import edgar_event_crawl as gen
    from app.evals import spac_crawl as sc

    spec = sc.spec()
    print(f"enumerating {args.year} Q{args.q} for {sorted(spec.forms)} ...", flush=True)
    # reuse the merger crawl's index reader, then filter to THIS spec's forms
    # the ENGINE's reader, with THIS spec's forms — merger_crawl's version hardcoded its own
    cand = gen.index_filings(args.year, args.q, spec.forms)
    print(f"  {sorted(spec.forms)} filings found: {len(cand)}", flush=True)
    if spec.name_prefilter:
        before = len(cand)
        cand = [f for f in cand if spec.name_prefilter(f)]
        print(f"  after the name pre-filter: {len(cand)}  ({before - len(cand)} model calls avoided)",
              flush=True)
    if not cand:
        print("  no candidates — check the form code or the quarter")
        return 1

    cand = cand[:args.n]
    rows = []
    for i, f in enumerate(cand):
        raw = mc._fetch_text(f["txt_url"])
        if not raw:
            rows.append({"company": f.get("company"), "error": "fetch_failed"})
            continue
        terms = gen.extract(raw, spec)
        rows.append({"company": f.get("company"), "date": f.get("date"), "terms": terms})
        print(f"  [{i+1}/{len(cand)}] {str(f.get('company'))[:38]:38s} -> "
              f"spac={terms and terms.get('is_spac_ipo')} "
              f"trust={terms and terms.get('trust_per_share')} "
              f"unit={terms and terms.get('unit_price')} "
              f"mo={terms and terms.get('deadline_months')}", flush=True)
        time.sleep(gen.FETCH_SLEEP)

    def _num(v):
        # the model emits '<UNKNOWN>'/'null' placeholders; float() on those raised in the first run
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    ok = [r for r in rows if _num((r.get("terms") or {}).get("trust_per_share")) is not None]
    inband = [r for r in ok if sc.TRUST_MIN <= _num(r["terms"]["trust_per_share"]) <= sc.TRUST_MAX]
    print(json.dumps({
        "attempted": len(cand), "extracted_trust": len(ok),
        "in_plausible_band": len(inband),
        "est_cost_usd": round(len(cand) * 0.0037, 4),
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
