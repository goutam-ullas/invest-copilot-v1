"""Run the SPAC 424B4 crawl through the 4A engine. Resumable; a re-run costs nothing for covered rows.

    python scripts/crawl_spac.py --start 2019 --end 2023
"""
from __future__ import annotations
import argparse, json, os, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

def _env():
    if os.getenv("NEON_CONN_STR"): return
    try: from dotenv import load_dotenv
    except Exception: return
    for p in ("${PROJECT_ROOT}/services/.env",):
        if os.path.exists(p): load_dotenv(p)

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=2019)
    ap.add_argument("--end", type=int, default=2023)
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args(); _env()
    from app.evals import edgar_event_crawl as gen
    from app.evals import spac_crawl as sc
    st = gen.crawl(sc.spec(), start_year=a.start, end_year=a.end, limit=a.limit)
    print(json.dumps(st, indent=2, default=str))
    return 0

if __name__ == "__main__":
    sys.exit(main())
