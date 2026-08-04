"""Build private Stage 2 NAV, flow, and performance ledgers without database writes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.fund_policy.performance_ledger import (  # noqa: E402
    METHODOLOGY_VERSION,
    build_performance_ledgers,
)


def _write_csv(path: pathlib.Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    os.chmod(path, 0o600)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    repo_root = pathlib.Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument(
        "--signed-account-truth",
        type=pathlib.Path,
        default=repo_root / "docs/fund/account-truth-stage1-2026-08-03.json",
    )
    parser.add_argument(
        "--signed-stage1-completion",
        type=pathlib.Path,
        default=repo_root / "docs/fund/stage1-signed-completion-2026-08-04.json",
    )
    parser.add_argument(
        "--source-binding",
        type=pathlib.Path,
        default=repo_root / "docs/fund/stage2-performance-source-binding-2026-08-04.json",
    )
    parser.add_argument(
        "--source-binding-acceptance",
        type=pathlib.Path,
        default=repo_root
        / "docs/fund/stage2-performance-source-binding-owner-acceptance-2026-08-05.json",
    )
    args = parser.parse_args()
    owner = load_owner_profile(args.owner_config)
    root = args.private_root
    try:
        acceptance_reference = args.source_binding_acceptance.resolve().relative_to(
            repo_root.resolve()
        ).as_posix()
    except ValueError:
        acceptance_reference = args.source_binding_acceptance.as_posix()
    package = build_performance_ledgers(
        normalized_root=root / "normalized-online",
        normalized_lineage_path=root / "normalized-online/normalization-lineage.json",
        activity_ledger_path=root / "canonical-ledger/activity-ledger.csv",
        activity_lineage_path=root / "canonical-ledger/ledger-lineage.json",
        benchmark_path=root / "issuer-measurement/global-equity-spdr-acwi-imi-acc-policy-eur.csv",
        benchmark_lineage_path=root / "issuer-measurement/global-equity-spdr-acwi-imi-acc-policy-lineage.json",
        signed_account_truth_path=args.signed_account_truth,
        signed_stage1_completion_path=args.signed_stage1_completion,
        source_binding_path=args.source_binding,
        source_binding_acceptance_path=args.source_binding_acceptance,
        owner_profile_id=owner.profile_id,
    )
    output_root = root / "performance-ledger"
    output_hashes = {
        "portfolio_nav_history.csv": _write_csv(output_root / "portfolio_nav_history.csv", package["nav_rows"]),
        "portfolio_cash_flows.csv": _write_csv(output_root / "portfolio_cash_flows.csv", package["flow_rows"]),
        "fund_performance_ledger.csv": _write_csv(output_root / "fund_performance_ledger.csv", package["performance_rows"]),
    }
    lineage = {
        "schema_version": "1.0",
        "artifact": "stage2_private_performance_ledger_lineage",
        "owner_profile_id": owner.profile_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "methodology_version": METHODOLOGY_VERSION,
        "row_count": len(package["nav_rows"]),
        "first_date": package["nav_rows"][0]["date"],
        "last_date": package["nav_rows"][-1]["date"],
        "source_lineage": package["source_lineage"],
        "output_sha256": output_hashes,
        "benchmark_role": "research_global_equity_comparator_not_policy_benchmark",
        "measurement_scope": package["measurement_scope"],
        "flow_timing_reconciliation": package["flow_timing_reconciliation"],
        "flow_timing_convention": "external_flow_on_statement_date_treated_as_beginning_of_day",
        "controls": {
            "private_observations": True,
            "database_mutation_performed": False,
            "tax_methodology_confirmed": False,
            "policy_benchmark_selected": False,
            "capital_deployment_authorized": False,
            "trade_execution_authorized": False,
        },
    }
    lineage_path = output_root / "performance-ledger-lineage.json"
    lineage_path.write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")
    os.chmod(lineage_path, 0o600)
    summary = {
        "schema_version": "1.0",
        "artifact": "stage2_performance_ledger_preflight",
        "as_of_date": package["nav_rows"][-1]["date"],
        "owner_profile_id": owner.profile_id,
        "status": "private_nav_net_of_broker_costs_and_withholding_pre_dutch_personal_tax_subperiod_independently_reviewed",
        "row_count": len(package["nav_rows"]),
        "first_date": package["nav_rows"][0]["date"],
        "last_date": package["nav_rows"][-1]["date"],
        "lineage_sha256": hashlib.sha256(lineage_path.read_bytes()).hexdigest(),
        "remaining_blockers": [
            "dutch_tax_specialist_confirmation_pending",
            "explicit_canonical_database_apply_authorization_required",
        ],
        "deferred_decisions": {
            "pre_2021_12_31_nav_reconstruction": (
                "optional_owner_personal_history_decision_not_required_for_strategy_research"
            ),
            "final_policy_benchmark": (
                "selected_with_strategic_policy_after_candidate_tournament"
            ),
        },
        "source_binding_owner_acceptance": {
            "reference": acceptance_reference,
            "sha256": package["source_lineage"]["source_binding_owner_acceptance_sha256"],
            "decision": "accepted_for_stage2_research_measurement",
        },
        "controls": lineage["controls"],
    }
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
