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
    from app.engines.forward_model import run_forward_model

    eng = get_engine()

    # 1. Get all active coverage symbols
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM coverage_universe "
            "WHERE removed_at IS NULL ORDER BY symbol"
        )).fetchall()
    symbols = [r[0] for r in rows]
    log.info("Found %d symbols in coverage_universe", len(symbols))

    # 2. Use the engine's batch function (handles DELETE + INSERT, savepoints, etc.)
    result = run_forward_model(symbols)
    log.info("Result: %s", result)


if __name__ == "__main__":
    main()
