"""Build a value-blind inventory of existing macro-vintage coverage."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.local_regime_history_inventory_v1 import (  # noqa: E402
    build_inventory,
    canonical_bytes,
    inventory_sha256,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT source_id, series_id, observation_date, available_at,
                       source_payload_hash
                FROM fund_macro_source_vintages
                WHERE research_profile_id='account_independent_v1'
                ORDER BY source_id, series_id, observation_date, available_at
                """
            )
        ).mappings().all()
    inventory = build_inventory(rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(canonical_bytes(inventory))
    print(inventory_sha256(inventory))


if __name__ == "__main__":
    main()
