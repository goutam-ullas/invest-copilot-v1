"""Build a private named-scenario mapping candidate and public preflight."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.named_scenario_mapping import build_named_scenario_mapping  # noqa: E402
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--mapping-config", type=pathlib.Path, required=True)
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument(
        "--calibration",
        action="append",
        default=[],
        metavar="HORIZON=PATH",
        help="Private joint macro-market calibration for a horizon in months.",
    )
    args = parser.parse_args()

    owner = load_owner_profile(args.owner_config)
    mapping_config = json.loads(args.mapping_config.read_text(encoding="utf-8"))
    if (
        mapping_config.get("schema_version") != "1.0"
        or mapping_config.get("owner_profile_id") != owner.profile_id
        or mapping_config.get("policy_currency") != "EUR"
    ):
        raise ValueError("named scenario mapping configuration is invalid or unbound")

    calibrations = {}
    for item in args.calibration:
        raw_horizon, separator, raw_path = item.partition("=")
        if not separator:
            raise ValueError("calibration must use HORIZON=PATH")
        horizon = int(raw_horizon)
        if horizon in calibrations:
            raise ValueError(f"duplicate calibration horizon: {horizon}")
        calibrations[horizon] = json.loads(pathlib.Path(raw_path).read_text(encoding="utf-8"))

    result = build_named_scenario_mapping(
        calibrations_by_horizon=calibrations,
        mapping_contract=mapping_config,
    )
    result["owner_profile_id"] = owner.profile_id
    result["policy_currency"] = "EUR"
    result["content_hash"] = hashlib.sha256(
        json.dumps(
            {key: value for key, value in result.items() if key != "content_hash"},
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    private_path = args.private_root / "scenario-foundation/named-scenario-mapping.json"
    private_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    private_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    os.chmod(private_path, 0o600)

    blocker_categories = sorted({item.split(":", 1)[0] for item in result["remaining_blockers"]})
    summary = {
        "schema_version": "1.0",
        "artifact": "stage3_named_scenario_mapping_preflight",
        "policy_currency": "EUR",
        "scenario_count": len(result["scenario_candidates"]),
        "constructed_scenario_count": sum(
            item["candidate_constructed"] for item in result["scenario_candidates"]
        ),
        "mapping_candidate_constructed": result["candidate_constructed"],
        "mapping_complete": False,
        "mapping_accepted": False,
        "required_horizons_months": sorted({
            item["horizon_periods"] for item in result["scenario_candidates"]
        }),
        "blocker_categories": blocker_categories,
        "remaining_blockers": result["remaining_blockers"],
        "private_mapping_content_hash": result["content_hash"],
        "controls": result["controls"],
    }
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
