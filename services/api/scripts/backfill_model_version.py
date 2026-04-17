"""One-shot: rewrite all `lead_analyst:v2` rows to `lead_analyst:v1`.

Pre-launch cleanup. Both Lead Analyst write paths now use the single
`LEAD_ANALYST_MODEL_VERSION='lead_analyst:v1'` constant. This script
brings the historical rows in line so the strict equality filter in
`opportunities.py::_load_deep_pool` catches them.

Idempotent — safe to re-run. Reports the count before and after.

Usage:
  Local:  PYTHONPATH=. python -m scripts.backfill_model_version
  Fly:    fly ssh console -a api-morning-silence-6501 \\
            -C 'cd /app && python -m scripts.backfill_model_version'
"""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine


def main() -> int:
    eng = get_engine()
    with eng.begin() as conn:
        before_v2 = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research "
            "WHERE model_version = 'lead_analyst:v2'"
        )).scalar()
        before_v1 = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research "
            "WHERE model_version = 'lead_analyst:v1'"
        )).scalar()
        print(f"Before: lead_analyst:v1={before_v1}, lead_analyst:v2={before_v2}")

        if before_v2 == 0:
            print("Nothing to do — no v2 rows found.")
            return 0

        conn.execute(text(
            "UPDATE analyst_research "
            "SET model_version = 'lead_analyst:v1' "
            "WHERE model_version = 'lead_analyst:v2'"
        ))

        after_v2 = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research "
            "WHERE model_version = 'lead_analyst:v2'"
        )).scalar()
        after_v1 = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research "
            "WHERE model_version = 'lead_analyst:v1'"
        )).scalar()
        print(f"After:  lead_analyst:v1={after_v1}, lead_analyst:v2={after_v2}")
        print(f"Migrated {before_v2} rows.")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
