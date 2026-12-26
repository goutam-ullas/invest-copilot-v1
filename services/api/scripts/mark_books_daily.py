"""Nightly: mark every sealed book to the latest close. Monitoring only — never touches a seal.

The seal settles at 365d and is what any published claim rests on; this is the control instrument
that makes the year in between observable. Safe to run repeatedly: a re-mark UPDATES.

    python scripts/mark_books_daily.py
    python scripts/mark_books_daily.py --date 2026-08-01
"""
from __future__ import annotations

import argparse
import json
import os
import sys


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
    ap.add_argument("--date", default=None, help="mark date; default today")
    ap.add_argument("--model-version", default=None)
    args = ap.parse_args()
    _ensure_env()
    from app.evals.daily_marks import mark_all
    out = mark_all(args.date, model_version=args.model_version)
    slim = {k: v for k, v in out.items() if k != "detail"}
    slim["n_detail"] = len(out.get("detail", []))
    print(json.dumps(slim, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
