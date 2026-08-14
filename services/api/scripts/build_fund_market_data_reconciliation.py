"""Build private IBKR/issuer reconciliation and historical-spread diagnostics."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.market_data_reconciliation import (  # noqa: E402
    METHODOLOGY_VERSION,
    asynchronous_quote_bar_diagnostics,
    instrument_governance,
    reconcile_returns,
    safe_child,
    safe_subdirectory,
    ten_year_history_met,
    validate_private_inputs,
    write_private_diagnostics,
)
from app.integrations.ibkr.market_data import load_market_data_registry  # noqa: E402


def _rows(path: pathlib.Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _evidence_chain_current(repo_root: pathlib.Path, evidence: list[dict[str, str]]) -> bool:
    for item in evidence:
        reference = str(item.get("reference") or "")
        path = (repo_root / reference).resolve()
        if repo_root not in path.parents or not path.is_file() or _sha256(path) != item.get("sha256"):
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Private Stage 2 market-data reconciliation")
    parser.add_argument("--registry", type=pathlib.Path, required=True)
    parser.add_argument("--acquisition-summary", type=pathlib.Path, required=True)
    parser.add_argument("--post-acquisition-review", type=pathlib.Path, required=True)
    parser.add_argument("--issuer-preflight", type=pathlib.Path, required=True)
    parser.add_argument("--issuer-research-acceptance", type=pathlib.Path, required=True)
    parser.add_argument("--managed-futures-acceptance", type=pathlib.Path, required=True)
    parser.add_argument("--summary-output", type=pathlib.Path)
    args = parser.parse_args()
    repo_root = pathlib.Path(__file__).resolve().parents[3]
    registry_path = args.registry.resolve()
    registry_unchecked = json.loads(registry_path.read_text(encoding="utf-8"))
    owner_id = str(registry_unchecked["owner_profile_id"])
    registry, _ = load_market_data_registry(
        registry_path, owner_profile_id=owner_id, repo_root=repo_root
    )
    registry_sha256 = _sha256(registry_path)
    acquisition_path = args.acquisition_summary.resolve()
    acquisition = json.loads(acquisition_path.read_text(encoding="utf-8"))
    review = json.loads(args.post_acquisition_review.resolve().read_text(encoding="utf-8"))
    reviewed_acquisition = [
        item for item in review.get("reviewed_artifacts", [])
        if item.get("reference") == str(acquisition_path.relative_to(repo_root))
    ]
    if (
        acquisition.get("owner_profile_id") != owner_id
        or acquisition.get("accepted_registry_sha256") != registry_sha256
        or review.get("owner_profile_id") != owner_id
        or review.get("final_disposition") != "clean_no_remaining_actionable_findings"
        or len(reviewed_acquisition) != 1
        or reviewed_acquisition[0].get("sha256") != _sha256(acquisition_path)
    ):
        raise ValueError("market-data acquisition is not bound to its independent review")
    acquisition_items = acquisition.get("instruments", [])
    acquisition_by_id = {item["instrument_id"]: item for item in acquisition_items}
    registry_ids = {item["instrument_id"] for item in registry["instruments"]}
    if len(acquisition_by_id) != len(acquisition_items) or set(acquisition_by_id) != registry_ids:
        raise ValueError("reviewed acquisition instrument set does not match registry")

    preflight_path = args.issuer_preflight.resolve()
    acceptance = json.loads(
        args.issuer_research_acceptance.resolve().read_text(encoding="utf-8")
    )
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    accepted_evidence = acceptance.get("accepted_evidence") or {}
    if (
        preflight.get("owner_profile_id") != owner_id
        or acceptance.get("owner_profile_id") != owner_id
        or acceptance.get("decision") != "accepted_for_research_only"
        or accepted_evidence.get("measurement_preflight_reference")
        != str(preflight_path.relative_to(repo_root))
        or accepted_evidence.get("measurement_preflight_sha256") != _sha256(preflight_path)
    ):
        raise ValueError("issuer preflight is not bound to owner research acceptance")
    preflight_items = preflight.get("series", [])
    preflight_by_id = {item["instrument_id"]: item for item in preflight_items}
    if len(preflight_by_id) != len(preflight_items) or not set(preflight_by_id) <= registry_ids:
        raise ValueError("issuer preflight instrument set is invalid")
    managed_acceptance_path = args.managed_futures_acceptance.resolve()
    managed_acceptance = json.loads(managed_acceptance_path.read_text(encoding="utf-8"))
    deployment_policy = managed_acceptance.get("deployment_policy") or {}
    if (
        managed_acceptance.get("owner_profile_id") != owner_id
        or managed_acceptance.get("decision") != "accepted_for_research_paper_only"
        or deployment_policy.get("deployable_weight") != 0
        or deployment_policy.get("capital_allocation_permitted") is not False
    ):
        raise ValueError("managed-futures paper-only owner acceptance is invalid")
    managed_acceptance_evidence_current = _evidence_chain_current(
        repo_root, managed_acceptance.get("evidence", [])
    )
    private_base = pathlib.Path(__file__).resolve().parents[1] / ".fund-account-truth"
    owner_root = safe_child(private_base, owner_id)
    market_root = safe_subdirectory(owner_root, "market-data")
    issuer_root = safe_subdirectory(owner_root, "issuer-measurement")
    output_root = safe_subdirectory(owner_root, "market-data-reconciliation")
    manifests = []
    for instrument in registry["instruments"]:
        instrument_id = instrument["instrument_id"]
        safe_child(market_root, instrument_id)
        issuer_preflight = preflight_by_id.get(instrument_id)
        has_issuer = issuer_preflight is not None
        acquisition_instrument = acquisition_by_id.get(instrument_id)
        if acquisition_instrument is None:
            raise ValueError("registry instrument is absent from reviewed acquisition")
        adjusted_acquisition = acquisition_instrument["ADJUSTED_LAST"]
        history_met = ten_year_history_met(
            str(adjusted_acquisition["first"]), str(adjusted_acquisition["last"]),
            int(adjusted_acquisition["rows"]),
        )
        governance = instrument_governance(
            sleeve=instrument["sleeve"], history_met=history_met,
            managed_futures_decision_record_bound=True,
            managed_futures_evidence_chain_current=managed_acceptance_evidence_current,
        )
        market_lineage, issuer_lineage = validate_private_inputs(
            market_root, issuer_root if has_issuer else None,
            instrument_id=instrument_id, expected_instrument=instrument,
            acquisition_instrument=acquisition_instrument,
            issuer_preflight_sha256=(
                issuer_preflight["normalized_sha256"] if issuer_preflight else None
            ),
        )
        adjusted_path = market_root / market_lineage["series"]["ADJUSTED_LAST"]["path"]
        bid_path = market_root / market_lineage["series"]["BID"]["path"]
        ask_path = market_root / market_lineage["series"]["ASK"]["path"]
        reconciliation = None
        reconciliation_rows: list[dict[str, str]] = []
        input_hashes = {
            "market_lineage_sha256": _sha256(market_root / f"{instrument_id}-lineage.json"),
            "adjusted_last_sha256": _sha256(adjusted_path),
            "bid_sha256": _sha256(bid_path), "ask_sha256": _sha256(ask_path),
        }
        if issuer_lineage is not None:
            issuer_path = issuer_root / f"{instrument_id}-policy-eur.csv"
            reconciliation, reconciliation_rows = reconcile_returns(
                _rows(issuer_path), _rows(adjusted_path)
            )
            input_hashes.update({
                "issuer_policy_lineage_sha256": _sha256(
                    issuer_root / f"{instrument_id}-policy-lineage.json"
                ),
                "issuer_policy_series_sha256": _sha256(issuer_path),
            })
        quote_bar_proxy, quote_bar_rows = asynchronous_quote_bar_diagnostics(
            _rows(bid_path), _rows(ask_path)
        )
        manifests.append(write_private_diagnostics(
            output_root, instrument_id=instrument_id,
            reconciliation=reconciliation, reconciliation_rows=reconciliation_rows,
            quote_bar_proxy=quote_bar_proxy, quote_bar_rows=quote_bar_rows,
            input_hashes=input_hashes, governance=governance,
        ))
    comparator_count = sum(item["reconciliation"] is not None for item in manifests)
    public_summary = {
        "schema_version": "1.0", "artifact": "stage2_ibkr_issuer_reconciliation_summary",
        "as_of_date": "2026-08-05", "owner_profile_id": owner_id,
        "methodology_version": METHODOLOGY_VERSION,
        "registry_reference": str(registry_path.relative_to(repo_root)),
        "registry_sha256": registry_sha256,
        "evidence_bindings": {
            "reviewed_acquisition_reference": str(acquisition_path.relative_to(repo_root)),
            "reviewed_acquisition_sha256": _sha256(acquisition_path),
            "post_acquisition_review_reference": str(
                args.post_acquisition_review.resolve().relative_to(repo_root)
            ),
            "post_acquisition_review_sha256": _sha256(args.post_acquisition_review.resolve()),
            "issuer_preflight_reference": str(preflight_path.relative_to(repo_root)),
            "issuer_preflight_sha256": _sha256(preflight_path),
            "issuer_research_acceptance_reference": str(
                args.issuer_research_acceptance.resolve().relative_to(repo_root)
            ),
            "issuer_research_acceptance_sha256": _sha256(
                args.issuer_research_acceptance.resolve()
            ),
            "managed_futures_acceptance_reference": str(
                managed_acceptance_path.relative_to(repo_root)
            ),
            "managed_futures_acceptance_sha256": _sha256(managed_acceptance_path),
        },
        "implementation_lineage": {
            "reconciliation_module_sha256": _sha256(
                pathlib.Path(__file__).resolve().parents[1]
                / "app/fund_policy/market_data_reconciliation.py"
            ),
            "builder_script_sha256": _sha256(pathlib.Path(__file__).resolve()),
        },
        "instruments": [{
            "instrument_id": item["instrument_id"],
            "reconciliation": item["reconciliation"],
            "asynchronous_quote_bar_close_proxy": item["asynchronous_quote_bar_close_proxy"],
            "governance": item["governance"],
            "private_manifest_sha256": _sha256(
                output_root / f"{item['instrument_id']}-lineage.json"
            ),
        } for item in manifests],
        "interpretation": {
            "issuer_comparison_count": comparator_count,
            "economic_continuity_gate_resolved": False,
            "reason": "no_admission_threshold_was_preregistered_before_diagnostics_were_observed",
            "daily_same_timestamp_alignment_verified": False,
            "managed_futures_long_history_resolved": False,
            "asynchronous_quote_bar_close_gap_is_not_a_spread_or_execution_capacity_measure": True,
            "reconciliation_admission_gate_remains_open": True,
        },
        "work_products_completed": {
            "issuer_listing_return_diagnostics": comparator_count,
            "asynchronous_quote_bar_close_gap_diagnostics": len(manifests),
        },
        "remaining_blockers": [
            "daily_valuation_timestamp_and_for_usd_issuer_series_same_timestamp_fx_alignment_not_verified",
            "reconciliation_admission_thresholds_must_be_preregistered_and_independently_reviewed_before_results_can_be_classified",
            "asynchronous_bid_ask_bar_closes_do_not_establish_spread_transaction_cost_depth_market_impact_or_capacity",
            "managed_futures_listed_histories_are_materially_shorter_than_ten_years_and_have_no_official_long_history_comparator",
            "managed_futures_owner_decision_internal_evidence_hashes_require_refresh_and_reacceptance",
            "gold_exact_eur_listing_adjusted_history_is_short_of_ten_years_and_requires_governed_coverage_treatment",
            "allfunds_man_trend_requires_separate_fund_data_and_dealing_term_route",
            "ibkr_trading_permission_not_tested_because_no_order_or_what_if_order_was_submitted",
            "event_level_distribution_and_corporate_action_reconciliation_not_completed",
            "instrument_structure_tracking_tax_replacement_and_independent_admission_review_remain_open",
        ],
        "controls": {
            "committed_summary_contains_raw_private_rows": False,
            "committed_summary_contains_derived_private_statistics": True,
            "licensed_data_redistribution_authorized": False,
            "canonical_database_mutation_performed": False,
            "candidate_admission_granted": False, "orders_created": False,
            "trades_authorized": False, "capital_deployment_authorized": False,
        },
    }
    rendered = json.dumps(public_summary, indent=2, sort_keys=True) + "\n"
    if args.summary_output:
        output_path = args.summary_output.resolve()
        if repo_root not in output_path.parents:
            raise ValueError("summary output must remain inside the repository")
        output_path.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
