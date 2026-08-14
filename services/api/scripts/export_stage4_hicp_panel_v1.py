"""Export the governed Netherlands HICP panel to deterministic private JSON."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.stage4_hicp_panel_export_v1 import (
    GEOGRAPHY_CODE,
    PROFILE_ID,
    SERIES_ID,
    build_panel,
    canonical_bytes,
    panel_sha256,
)
from scripts.audit_starting_portfolio import _ensure_env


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
                SELECT observation_month, value, release_type, published_at,
                       source_vintage, content_hash
                FROM fund_inflation_vintages
                WHERE measurement_profile_id=:profile_id
                  AND geography_code=:geography_code
                  AND series_id=:series_id
                ORDER BY observation_month, release_type
                """
            ),
            {
                "profile_id": PROFILE_ID,
                "geography_code": GEOGRAPHY_CODE,
                "series_id": SERIES_ID,
            },
        ).mappings().all()
    panel = build_panel(rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(canonical_bytes(panel))
    print(panel_sha256(panel))


if __name__ == "__main__":
    main()
