#!/usr/bin/env python3
"""Regenerate forward models for all active coverage symbols.

Usage:
    cd services/api
    source .venv/bin/activate
    PYTHONPATH=. python scripts/regen_forward_models.py

On Fly.io:
    fly ssh console -C "cd /app && PYTHONPATH=/app python scripts/regen_forward_models.py"
"""
from __future__ import annotations

import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def main():
    from sqlalchemy import text
    from app.db import get_engine
    from app.engines.forward_model import build_forward_model

    eng = get_engine()

    # 1. Get all active coverage symbols
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM coverage_universe "
            "WHERE removed_at IS NULL ORDER BY symbol"
        )).fetchall()
    symbols = [r[0] for r in rows]
    log.info("Found %d symbols in coverage_universe", len(symbols))

    ok = 0
    fail = 0
    skip = 0

    for i, sym in enumerate(symbols):
        try:
            with eng.connect() as conn:
                model = build_forward_model(sym, user_id=None, conn=conn)
                if model is None:
                    skip += 1
                    continue

                # Delete existing rows for this symbol first
                conn.execute(text(
                    "DELETE FROM forward_models WHERE symbol = :sym"
                ), {"sym": sym})

                conn.execute(text("""
                    INSERT INTO forward_models
                      (symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                       size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                       sensitivity_json, reverse_dcf_json, model_version, data_quality, data_notes)
                    VALUES
                      (:symbol, :user_id, :region, :run_ts, :wacc, :beta, :risk_free_rate,
                       :erp, :size_premium, CAST(:scenario_json AS JSONB),
                       CAST(:assumptions_json AS JSONB), CAST(:intrinsic_value_json AS JSONB),
                       CAST(:sensitivity_json AS JSONB), CAST(:reverse_dcf_json AS JSONB),
                       :model_version, :data_quality, :data_notes)
                """), model)
                conn.commit()
                ok += 1
                if (i + 1) % 20 == 0:
                    log.info("[%d/%d] %d ok, %d skipped, %d failed", i + 1, len(symbols), ok, skip, fail)
        except Exception as e:
            fail += 1
            log.warning("  FAIL %s: %s", sym, str(e)[:150])

    log.info("Done: %d ok, %d skipped (no data), %d failed", ok, skip, fail)


if __name__ == "__main__":
    main()
