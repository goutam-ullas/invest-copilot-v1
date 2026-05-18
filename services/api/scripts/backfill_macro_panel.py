"""One-shot backfill for the macro_panel table.

Pulls each indicator's full 2-year history into `macro_panel`. Use
after the migration lands so the regime classifier + trend helpers
(`get_trend`) have context out of the gate.

Run from services/api/:

    PYTHONPATH=. .venv/bin/python scripts/backfill_macro_panel.py

Idempotent: re-running just upserts the same rows.
"""
from __future__ import annotations

import sys
import logging
from datetime import date, timedelta


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("backfill_macro_panel")

    try:
        from app.engines.macro_panel import (
            INDICATORS,
            _fetch_fred_observations,
            _value_from_transform,
            _upsert_panel_row,
            _fetch_gpr_index,
        )
        from app.core.config import settings
        from app.db import get_engine
    except Exception as e:
        log.error("backfill: import failed (run from services/api/): %s", e)
        return 1

    api_key = settings.FRED_API_KEY
    if not api_key:
        log.warning("backfill: FRED_API_KEY empty — FRED pulls will fail")

    start_date = (date.today() - timedelta(days=2 * 365)).isoformat()
    eng = get_engine()
    n_series = 0
    n_rows = 0
    with eng.connect() as conn:
        for s in INDICATORS:
            try:
                if s.fred_id is None and s.indicator == "gpr_index":
                    gpr = _fetch_gpr_index()
                    if gpr is None:
                        log.info("backfill: skipped %s (no GPR data)", s.indicator)
                        continue
                    asof, val = gpr
                    _upsert_panel_row(conn, asof, s.indicator, val, "gpr", s.category)
                    n_rows += 1
                    n_series += 1
                    log.info("backfill: %s ← 1 row (gpr)", s.indicator)
                    continue
                if not s.fred_id:
                    continue
                obs = _fetch_fred_observations(s.fred_id, start_date=start_date, api_key=api_key)
                if not obs:
                    log.info("backfill: skipped %s (no FRED data)", s.indicator)
                    continue
                # For backfill we keep ALL points where the transform applies
                # so get_trend() has history. Apply transform monotonically:
                # walk forward, emit value for each obs as we go.
                wrote = 0
                if s.transform == "latest":
                    for ob in obs:
                        try:
                            _upsert_panel_row(
                                conn, str(ob["date"]), s.indicator, float(ob["value"]),
                                "fred", s.category,
                            )
                            wrote += 1
                        except Exception:
                            continue
                else:
                    # For yoy_pct / mom_diff we need a window. Re-derive at
                    # each cutoff by slicing obs[:i+1] and reusing the same
                    # transform helper.
                    for i in range(1, len(obs)):
                        reduced = _value_from_transform(obs[: i + 1], s.transform)
                        if reduced is None:
                            continue
                        asof, val = reduced
                        try:
                            _upsert_panel_row(conn, asof, s.indicator, float(val), "fred", s.category)
                            wrote += 1
                        except Exception:
                            continue
                n_series += 1
                n_rows += wrote
                log.info("backfill: %s ← %d rows", s.indicator, wrote)
            except Exception as e:
                log.warning("backfill: %s failed: %s", s.indicator, e)
        try:
            conn.commit()
        except Exception:
            pass
    log.info("backfill: done — %d series, %d rows", n_series, n_rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
