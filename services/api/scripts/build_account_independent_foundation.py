"""Build the read-only Stage 2A/3A empirical research artifact."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_independent_foundation import (  # noqa: E402
    DEFAULT_RESEARCH_CONFIG,
    build_account_independent_foundation,
    load_research_config,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_RESEARCH_CONFIG)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    with get_engine().connect() as conn:
        report = build_account_independent_foundation(
            conn, load_research_config(args.config), as_of_date=args.as_of
        )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "json_out": str(args.json_out),
        "content_hash": report["content_hash"],
        "stage2a_implementation_complete": report["stage2a"]["implementation_complete"],
        "stage3a_implementation_complete": report["stage3a"]["implementation_complete"],
        "acceptance_complete": False,
    }, indent=2))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
