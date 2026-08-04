"""Build the Netherlands HICP initial-release/revised panel from ECB history."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.inflation_vintages import build_nl_hicp_vintages  # noqa: E402
from app.fund_policy.account_independent_foundation import (  # noqa: E402
    load_research_config,
)
from app.fund_policy.measurement_config import load_measurement_profile  # noqa: E402
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import (  # noqa: E402
    upgrade as ensure_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist the governed panel; preview mode is read-only by default",
    )
    args = parser.parse_args()
    _ensure_env()
    profile = load_measurement_profile()
    research = load_research_config()
    from app.db import get_engine
    with get_engine().begin() as conn:
        ensure_schema(conn)
        result = build_nl_hicp_vintages(
            conn, measurement_profile_id=profile.profile_id,
            research_profile_id=research["research_profile_id"],
            persist=args.apply,
        )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 2 if not result["acceptance_complete"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
