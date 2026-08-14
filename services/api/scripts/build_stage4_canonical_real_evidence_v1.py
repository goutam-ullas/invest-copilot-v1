"""Build the owner-private canonical Stage 4 evidence package and public manifest."""

from __future__ import annotations

import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from sqlalchemy import text


API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parents[1]
sys.path.insert(0, str(API_ROOT))

from app.fund_policy import canonical_real_evidence_v1 as evidence  # noqa: E402


PRIVATE_ROOT = (
    API_ROOT
    / ".fund-account-truth/pilot_project_owner_personal_fund/stage4-canonical-evidence-v1"
)
PUBLIC_MANIFEST = (
    REPO_ROOT / "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json"
)


def _write_private(path: Path, raw: bytes) -> dict[str, object]:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    path.write_bytes(raw)
    os.chmod(path, 0o600)
    return {"path": path.relative_to(REPO_ROOT).as_posix(), "sha256": evidence._sha256(raw)}


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"


def _fx_snapshot(connection) -> tuple[dict[date, Decimal], bytes, str]:
    rows = connection.execute(
        text(
            """
            SELECT CAST(date AS DATE) AS observation_date,
                   value,
                   COALESCE(source_ref, '') AS source_ref,
                   payload_json
            FROM macro_fred_series
            WHERE series_id = 'DEXUSEU'
              AND CAST(date AS DATE) BETWEEN DATE '1999-01-04' AND DATE '2026-07-31'
              AND value IS NOT NULL
            ORDER BY CAST(date AS DATE) ASC
            """
        )
    ).mappings().all()
    if not rows:
        raise ValueError("DEXUSEU standard-history snapshot is empty")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=("date", "value", "source_ref", "payload_sha256"),
        lineterminator="\n",
    )
    writer.writeheader()
    values: dict[date, Decimal] = {}
    lineage_rows = []
    for row in rows:
        observed = row["observation_date"]
        if observed in values:
            raise ValueError("duplicate DEXUSEU standard-history date")
        value_text = str(row["value"])
        value = evidence._decimal(value_text)
        payload_raw = json.dumps(
            row["payload_json"], sort_keys=True, separators=(",", ":"), default=str
        ).encode("utf-8")
        payload_sha256 = hashlib.sha256(payload_raw).hexdigest()
        source_ref = str(row["source_ref"])
        writer.writerow(
            {
                "date": observed.isoformat(),
                "value": evidence._text(value),
                "source_ref": source_ref,
                "payload_sha256": payload_sha256,
            }
        )
        values[observed] = value
        lineage_rows.append(
            {
                "date": observed.isoformat(),
                "value_text": evidence._text(value),
                "source_ref": source_ref,
                "payload_sha256": payload_sha256,
            }
        )
    return values, output.getvalue().encode("ascii"), evidence._sha256(evidence._canonical(lineage_rows))


def main() -> int:
    contract = evidence.load_and_validate_contract()
    load_dotenv(API_ROOT / ".env", override=False)
    from app.db import get_engine

    source_levels = {}
    for sleeve in evidence.SLEEVE_ORDER:
        binding = contract["source_payloads"][sleeve]
        raw = (REPO_ROOT / binding["path"]).read_bytes()
        if evidence._sha256(raw) != binding["sha256"]:
            raise ValueError(f"source changed before execution: {sleeve}")
        source_levels[sleeve] = evidence.parse_level_csv(raw)

    with get_engine().connect() as connection:
        fx_levels, fx_raw, fx_lineage_sha256 = _fx_snapshot(connection)
    result = evidence.build_joint_evidence(source_levels, fx_levels)

    fx_binding = _write_private(PRIVATE_ROOT / "DEXUSEU-standard-history-snapshot.csv", fx_raw)
    level_fields = ("month_end", "anchor_date", *evidence.SLEEVE_ORDER)
    return_fields = (
        "month_end",
        "prior_anchor_date",
        "current_anchor_date",
        *evidence.SLEEVE_ORDER,
    )
    levels_raw = evidence.csv_bytes(result["level_rows"], level_fields)
    returns_raw = evidence.csv_bytes(result["return_rows"], return_fields)
    ledger_payload = {
        "schema_version": "1.0",
        "artifact": "stage4_forward_prior_input_ledger_v1",
        "minimum_prior_months": evidence.MIN_PRIOR_MONTHS,
        "entries": result["forward_prior_ledger"],
        "abstentions": result["abstentions"],
        "authority": {
            "information_set_evidence_only": True,
            "expected_return_or_covariance_estimate": False,
            "optimizer_or_inference_authority": False,
        },
    }
    private_files = {
        "DEXUSEU_snapshot": fx_binding,
        "joint_EUR_levels": _write_private(PRIVATE_ROOT / "joint-monthly-EUR-levels.csv", levels_raw),
        "joint_EUR_returns": _write_private(PRIVATE_ROOT / "joint-monthly-EUR-returns.csv", returns_raw),
        "forward_prior_input_ledger": _write_private(
            PRIVATE_ROOT / "forward-prior-input-ledger.json", _json_bytes(ledger_payload)
        ),
    }
    for name, binding in private_files.items():
        path = REPO_ROOT / str(binding["path"])
        binding["bytes"] = path.stat().st_size
        if name == "DEXUSEU_snapshot":
            binding.update(
                row_count=len(fx_levels),
                first_date=min(fx_levels).isoformat(),
                last_date=max(fx_levels).isoformat(),
            )
        elif name == "joint_EUR_levels":
            binding.update(
                row_count=len(result["level_rows"]),
                first_date=result["level_rows"][0]["month_end"],
                last_date=result["level_rows"][-1]["month_end"],
            )
        elif name == "joint_EUR_returns":
            binding.update(
                row_count=len(result["return_rows"]),
                first_date=result["return_rows"][0]["month_end"],
                last_date=result["return_rows"][-1]["month_end"],
            )
        else:
            binding.update(
                row_count=len(result["forward_prior_ledger"]),
                first_date=(result["forward_prior_ledger"][0]["origin_month"] if result["forward_prior_ledger"] else None),
                last_date=(result["forward_prior_ledger"][-1]["origin_month"] if result["forward_prior_ledger"] else None),
            )

    return_count = len(result["return_rows"])
    if return_count >= 208:
        sample_disposition = "five_fold_calendar_count_available_subject_to_independent_review"
    elif return_count >= 148:
        sample_disposition = "lower_data_research_only_five_fold_design_infeasible"
    else:
        sample_disposition = "hybrid_empirical_evaluation_blocked_fewer_than_148_returns"
    manifest = {
        "schema_version": "1.0",
        "artifact": "stage4_canonical_real_evidence_execution_manifest_v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "canonical_private_evidence_constructed_pending_independent_review",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "contract": {
            "path": evidence.DEFAULT_CONTRACT_PATH.relative_to(REPO_ROOT).as_posix(),
            "sha256": evidence.CONTRACT_SHA256,
        },
        "implementation": {
            "module_path": Path(evidence.__file__).relative_to(REPO_ROOT).as_posix(),
            "module_sha256": evidence._sha256(Path(evidence.__file__).read_bytes()),
            "script_path": Path(__file__).relative_to(REPO_ROOT).as_posix(),
            "script_sha256": evidence._sha256(Path(__file__).read_bytes()),
        },
        "source_payloads": contract["source_payloads"],
        "FX_snapshot_lineage_sha256": fx_lineage_sha256,
        "private_files": private_files,
        "deterministic_replay": result["replay"],
        "sample_assessment": {
            "joint_anchor_count": len(result["level_rows"]),
            "joint_return_count": return_count,
            "forward_prior_origin_count": len(result["forward_prior_ledger"]),
            "abstention_count": len(result["abstentions"]),
            "five_fold_required_return_count": 208,
            "lower_data_minimum_return_count": 148,
            "disposition": sample_disposition,
        },
        "semantic_limitations": {
            "fixed_reference_calendar_date_FX_not_same_timestamp_NAV_translation": True,
            "nominal_bond_product_is_not_complete_global_high_quality_bond_universe": True,
            "inflation_linked_product_is_not_global_EUR_hedged_universe": True,
            "historical_product_inception_limits_joint_sample": True,
            "values_are_private": True,
        },
        "authority": {
            "canonical_evidence_constructed": True,
            "independent_review_required": True,
            "real_evidence_consumption_for_inference_authorized": False,
            "expected_return_or_covariance_estimation_authorized": False,
            "optimizer_execution_authorized": False,
            "active_inference_authorized": False,
            "empirical_candidate_selection_authorized": False,
            "policy_weights_approved": False,
            "allocation_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    PUBLIC_MANIFEST.write_bytes(_json_bytes(manifest))
    print(
        json.dumps(
            {
                "ok": True,
                "public_manifest": PUBLIC_MANIFEST.relative_to(REPO_ROOT).as_posix(),
                "public_manifest_sha256": evidence._sha256(PUBLIC_MANIFEST.read_bytes()),
                "joint_return_count": return_count,
                "sample_disposition": sample_disposition,
                "inference_authorized": False,
                "trades_authorized": False,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
