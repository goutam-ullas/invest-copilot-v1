"""Build a private joint calibration from exact-instrument research histories."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.historical_scenario_calibration import (  # noqa: E402
    build_horizon_matched_joint_calibration,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def _monthly_levels(path: pathlib.Path) -> dict[str, float]:
    by_month: dict[str, tuple[str, float]] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            observed_at = str(row["date"])
            month = observed_at[:7]
            value = float(row["value"])
            if month not in by_month or observed_at > by_month[month][0]:
                by_month[month] = (observed_at, value)
    return {month: item[1] for month, item in sorted(by_month.items())}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--sleeve-config", type=pathlib.Path, required=True)
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument("--horizon-months", type=int, default=12)
    parser.add_argument("--minimum-windows", type=int, default=60)
    args = parser.parse_args()
    quarantine = (
        args.private_root
        / "scenario-foundation/quarantined/joint-sleeve-calibration-pre-results-blind-freeze.json"
    )
    if quarantine.exists():
        raise RuntimeError(
            "prior joint-sleeve calibration is quarantined; a successor owner-accepted "
            "preregistration is required before value processing"
        )
    owner = load_owner_profile(args.owner_config)
    sleeve_config = json.loads(args.sleeve_config.read_text(encoding="utf-8"))
    configured = sleeve_config.get("joint_calibration_instruments") or []
    identities = [
        (str(item.get("instrument_id") or ""), str(item.get("sleeve") or ""))
        for item in configured if isinstance(item, dict)
    ]
    if (
        sleeve_config.get("owner_profile_id") != owner.profile_id
        or len(identities) < 2
        or any(not instrument_id or not sleeve for instrument_id, sleeve in identities)
        or len({item[0] for item in identities}) != len(identities)
        or len({item[1] for item in identities}) != len(identities)
    ):
        raise ValueError("joint calibration universe is invalid or duplicated")
    histories: dict[str, dict[str, float]] = {}
    lineages: dict[str, dict] = {}
    input_limitations: set[str] = set()
    for instrument_id, sleeve in identities:
        history = args.private_root / "issuer-measurement" / f"{instrument_id}-policy-eur.csv"
        lineage_path = (
            args.private_root / "issuer-measurement"
            / f"{instrument_id}-policy-lineage.json"
        )
        lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
        if (
            hashlib.sha256(history.read_bytes()).hexdigest() != lineage.get("normalized_sha256")
            or lineage.get("instrument_id") != instrument_id
            or lineage.get("sleeve") != sleeve
            or lineage.get("policy_currency") != "EUR"
            or lineage.get("controls", {}).get("candidate_admitted") is not False
        ):
            raise ValueError("exact sleeve history is invalid or unbound")
        controls = lineage.get("controls", {})
        if controls.get("methodology_accepted") is not True:
            input_limitations.add("input_methodologies_not_accepted")
        if controls.get("same_valuation_timestamp_verified") is not True:
            input_limitations.add("same_valuation_timestamp_not_verified_for_all_inputs")
        histories[sleeve] = _monthly_levels(history)
        lineages[sleeve] = {
            "source_id": f"exact_instrument_eur_history:{instrument_id}",
            "source_vintage": str(lineage["last_date"])[:10],
            "point_in_time": False,
            "semantic_measure": "total_return_pct",
            "instrument_id": instrument_id,
            "series_content_hash": lineage["normalized_sha256"],
            "lineage_content_hash": hashlib.sha256(lineage_path.read_bytes()).hexdigest(),
            "methodology_version": lineage["methodology_version"],
            "source_content_hash": hashlib.sha256(
                (lineage["normalized_sha256"] + hashlib.sha256(lineage_path.read_bytes()).hexdigest()).encode()
            ).hexdigest(),
            "candidate_admitted": False,
            "methodology_accepted": controls.get("methodology_accepted") is True,
            "same_valuation_timestamp_verified": controls.get(
                "same_valuation_timestamp_verified"
            ) is True,
        }
    shared_months = sorted(set.intersection(*(set(values) for values in histories.values())))
    if len(shared_months) < args.horizon_months + args.minimum_windows + 1:
        raise ValueError("insufficient exact shared sleeve history")
    factor_series = {}
    for sleeve in sorted(histories):
        levels = histories[sleeve]
        returns = [
            {
                "date": f"{month}-01",
                "value": levels[month] / levels[previous] - 1.0,
            }
            for previous, month in zip(shared_months, shared_months[1:])
        ]
        factor_series[sleeve] = {
            "series_kind": "return",
            "change_method": "compound_return",
            "unit": "decimal_return",
            "observations": returns,
            "lineage": lineages[sleeve],
        }
    calibration = build_horizon_matched_joint_calibration(
        factor_series,
        horizon_periods=args.horizon_months,
        observation_frequency="monthly",
        minimum_windows=args.minimum_windows,
    )
    calibration["owner_profile_id"] = owner.profile_id
    calibration["policy_currency"] = "EUR"
    calibration["calibration_scope"] = "configured_exact_instrument_eur_research_histories"
    calibration["content_hash"] = hashlib.sha256(
        json.dumps(
            {key: value for key, value in calibration.items() if key != "content_hash"},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    private_path = args.private_root / "scenario-foundation/joint-sleeve-calibration.json"
    private_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    private_path.write_text(json.dumps(calibration, indent=2, sort_keys=True) + "\n")
    os.chmod(private_path, 0o600)
    summary = {
        "schema_version": "1.0",
        "artifact": "stage3_joint_sleeve_calibration_preflight",
        "owner_profile_id": owner.profile_id,
        "policy_currency": "EUR",
        "factor_order": calibration["factor_order"],
        "horizon": calibration["horizon"],
        "observation_alignment": calibration["observation_alignment"],
        "private_calibration_content_hash": calibration["content_hash"],
        "calibration_accepted": False,
        "status": "joint_research_candidate_built_input_methodology_named_mapping_and_review_pending",
        "remaining_blockers": [
            *sorted(input_limitations),
            "named_scenario_factor_mapping_required",
            "macro_factor_joint_calibration_required",
            "independent_calibration_review_required",
            "owner_acceptance_required",
        ],
        "controls": calibration["controls"],
    }
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
