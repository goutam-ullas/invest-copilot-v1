"""Ingest configured ECB Data Portal history into the fund vintage store."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_independent_foundation import (  # noqa: E402
    DEFAULT_RESEARCH_CONFIG, load_research_config,
)
from app.fund_policy.ecb_history import (  # noqa: E402
    EcbHistoryClient, ingest_ecb_histories, summarize_ecb_histories,
)
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import (  # noqa: E402
    upgrade as ensure_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def _hash(payload) -> str:
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_RESEARCH_CONFIG)
    parser.add_argument("--json-out", type=pathlib.Path)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    _ensure_env()
    config = load_research_config(args.config)
    from app.db import get_engine
    engine = get_engine()
    with engine.begin() as conn:
        ensure_schema(conn)
        result = (
            summarize_ecb_histories(conn, research_profile_id=config["research_profile_id"])
            if args.report_only else
            ingest_ecb_histories(
                conn, client=EcbHistoryClient(),
                research_profile_id=config["research_profile_id"],
                source_registry_hash=_hash(config["source_registry"]),
                series_specs=config["ecb_history_series"],
            )
        )
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
