#!/usr/bin/env python
"""Re-stamp `gdp_potential.published_at` with real CBO/ALFRED release dates.

THE DEFECT (audited against prod 2026-08-20)
    All 352 rows of `gdp_potential` in `macro_country_series` carried
    `published_at == date`, because the country-indicator ingest applied a
    documented publication LAG — of zero days — to a series that is a CBO
    PROJECTION rather than a measurement. Every consumer filters
    `published_at <= anchor`, so a PIT read at any historical anchor returned
    today's revised CBO estimate stamped as if it had been available in real
    time. That is a lookahead leak. It was the only such series in the spine:
    bis / nyfed / treasurydirect / imf_cofer / fiscaldata had zero violations.

WHAT THIS DOES
    Resolves, per observation, the first ALFRED vintage in which it appeared,
    and writes that as `published_at`. Also rewrites `source_ref` so a
    backfilled row is byte-identical to one the fixed ingest would write.

WHAT THIS DOES NOT DO
    The stored VALUE stays the current vintage. See
    `app/evals/layer1_states.PROJECTION_SERIES` for the measured size of that
    residual and why fixing it for this series alone would be worse.

USAGE
    python scripts/backfill_gdp_potential_release_dates.py           # dry run
    python scripts/backfill_gdp_potential_release_dates.py --apply
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

from app.db import get_engine
from app.engines.macro_sources.country_indicators import _period_end
from app.engines.macro_sources.fred_release_dates import first_release_dates

FRED_ID = "GDPPOT"
SERIES_ID = "gdp_potential"
SOURCE = "fred"
FREQUENCY = "quarterly"
NEW_SOURCE_REF = f"fred_alfred_release_dated:{FRED_ID}:{FREQUENCY}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args()

    resolved = first_release_dates(FRED_ID)
    if not resolved:
        print("FAILED: could not resolve ALFRED release dates (FRED_API_KEY set?). "
              "Refusing to guess — the series stays as it is.")
        return 1
    by_period_end = {
        _period_end(obs, FREQUENCY): rel for obs, rel in resolved["released"].items()
    }
    print(f"ALFRED: {resolved['vintage_count']} vintages, floor {resolved['archive_floor']} "
          f"({resolved['floor_count']} observations sit on it), "
          f"{len(by_period_end)} dated periods")

    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, date, published_at FROM macro_country_series "
            "WHERE series_id=:sid AND source=:src ORDER BY date"
        ), {"sid": SERIES_ID, "src": SOURCE}).fetchall()

        updates, unmatched, unchanged = [], [], 0
        for row_id, d, pub in rows:
            ds, pubs = str(d)[:10], str(pub)[:10] if pub is not None else None
            new_pub = by_period_end.get(ds)
            if not new_pub:
                unmatched.append(ds)
            elif new_pub == pubs:
                unchanged += 1
            else:
                updates.append((row_id, ds, pubs, new_pub))

        print(f"\nrows={len(rows)}  to_update={len(updates)}  unchanged={unchanged}  "
              f"unmatched={len(unmatched)}")
        if unmatched:
            print(f"  UNMATCHED (left as-is, will keep failing the audit): "
                  f"{unmatched[:5]}{' ...' if len(unmatched) > 5 else ''}")
        for _, ds, old, new in updates[:4] + updates[-4:]:
            print(f"  {ds}: {old} -> {new}")

        after_eq = sum(1 for _, ds, _, new in updates if new == ds) + len(unmatched)
        print(f"\npublished_at == date after backfill: {after_eq} (must be 0)")

        if not args.apply:
            print("\nDRY RUN — nothing written. Re-run with --apply.")
            return 0
        if not updates:
            print("\nnothing to do.")
            return 0

        for row_id, _, _, new_pub in updates:
            conn.execute(text(
                "UPDATE macro_country_series SET published_at=:p, source_ref=:ref, "
                "updated_at=now() WHERE id=:id"
            ), {"p": new_pub, "ref": NEW_SOURCE_REF, "id": row_id})
        conn.commit()
        print(f"\nAPPLIED: {len(updates)} rows re-stamped.")

        chk = conn.execute(text(
            "SELECT count(*), SUM(CASE WHEN published_at = date THEN 1 ELSE 0 END), "
            "MIN(published_at), MAX(published_at) "
            "FROM macro_country_series WHERE series_id=:sid AND source=:src"
        ), {"sid": SERIES_ID, "src": SOURCE}).first()
        print(f"VERIFY: n={chk[0]}  published_at==date={chk[1]}  "
              f"published_at range {str(chk[2])[:10]} .. {str(chk[3])[:10]}")
        return 0 if chk[1] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
