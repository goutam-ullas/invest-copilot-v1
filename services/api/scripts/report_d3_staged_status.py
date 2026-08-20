#!/usr/bin/env python3
"""Write a private, provider-free D3 daily status snapshot."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.execution_evidence_schedule import load_execution_evidence_schedule  # noqa: E402
from app.fund_policy.strategic_d3_staged_evidence import staged_status  # noqa: E402


CONFIG = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_d3.json"
OWNER = "pilot_project_owner_personal_fund"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=("provisional", "full"), default="provisional")
    args = parser.parse_args()
    config = load_execution_evidence_schedule(CONFIG, owner_profile_id=OWNER, repo_root=ROOT)
    result = staged_status(config, stage=args.stage)
    output = config.private_observation_root / f"d3-{args.stage}-status-latest.json"
    pending = output.with_name(f".{output.name}.pending")
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    pending.write_bytes(raw)
    pending.replace(output)
    print(json.dumps({
        "stage": args.stage,
        "all_enabled_slots_satisfied": result["all_enabled_slots_satisfied"],
        "slots": [
            {
                "slot_id": row["slot_id"],
                "eligible_observations": row["eligible_observations"],
                "complete_sessions": row["complete_sessions"],
                "sufficiency_date": row["sufficiency_date"],
                "miss_reason_counts": row["miss_reason_counts"],
                "quote_age_diagnostic": row["quote_age_diagnostic"],
            }
            for row in result["slots"]
        ],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
