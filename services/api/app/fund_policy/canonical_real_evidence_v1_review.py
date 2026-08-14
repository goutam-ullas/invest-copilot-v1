"""Independent fail-closed review gate for canonical Stage 4 real evidence v1."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Mapping

from app.fund_policy import canonical_real_evidence_execution_v1 as replay
from app.fund_policy import canonical_real_evidence_v1 as evidence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-canonical-real-evidence-v1-independent-review-2026-08-08.json"
)
ARTIFACT_SHA256 = "ba1630836dcbe099cdf5bedf264e80bef8e4b2b1e8b524cccade8439f1296af8"
MAX_BYTES = 2_000_000
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
P2_IDS = (
    "P2_fixed_calendar_date_FX_is_not_same_timestamp_NAV_FX",
    "P2_two_strategic_sleeves_are_narrower_product_proxies",
    "P2_182_returns_do_not_support_the_208_return_five_fold_design",
    "P2_FX_snapshot_preserves_payload_hashes_not_raw_FRED_transport_bytes",
)
EXPECTED_PUBLIC_HASHES = {
    "contract": evidence.CONTRACT_SHA256,
    "execution_manifest": replay.ARTIFACT_SHA256,
    "constructor_module": "3bba2c1f05446895e2a743977896e8e04c250868a23fd065aacd5f879c6042dd",
    "constructor_tests": "59084da5d9f5ba947a071b1df18f869a7c6364f4e6c4b461719f1a431a920f48",
    "build_script": "e0445d5452a4264663ddcf43ba3ea9b78aec2b628a11d28fd3f742fe3088824e",
    "replay_verifier": "116fc39306da8cfbdbd67ecf5a99c892a8a492683b4e3dd2f72c046b8346934b",
    "replay_tests": "cfac3101dfe73aa8de1c6cf4436e91b067e4c40bef28b2a3034cb4ec76d362fe",
}
FALSE_AUTHORITY_KEYS = (
    "real_evidence_consumption_by_any_existing_inference_runtime_authorized",
    "expected_return_or_covariance_estimation_authorized",
    "optimizer_execution_authorized",
    "active_inference_authorized",
    "empirical_candidate_selection_authorized",
    "policy_weights_approved",
    "mandate_amendment_approved",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
)


class CanonicalRealEvidenceV1ReviewError(ValueError):
    """Raised when the review or any reviewed evidence differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalRealEvidenceV1ReviewError(message)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _strict_json(raw: bytes) -> dict[str, Any]:
    _require(0 < len(raw) <= MAX_BYTES, "review JSON exceeds byte boundary")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            _require(key not in result, f"duplicate review JSON key: {key}")
            result[key] = value
        return result

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=pairs,
            parse_constant=lambda token: (_ for _ in ()).throw(
                CanonicalRealEvidenceV1ReviewError(f"non-finite JSON number: {token}")
            ),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CanonicalRealEvidenceV1ReviewError("strict ASCII JSON required") from exc
    _require(isinstance(payload, dict), "review JSON object required")
    return payload


def _read_beneath(root: Path, relative: str) -> bytes:
    path = Path(relative)
    _require(
        bool(path.parts)
        and not path.is_absolute()
        and all(part not in {"", ".", ".."} for part in path.parts),
        "unsafe review evidence path",
    )
    current = root.resolve()
    for part in path.parts:
        current = current / part
        _require(not current.is_symlink(), "review evidence symlink rejected")
    try:
        resolved = current.resolve(strict=True)
        resolved.relative_to(root.resolve())
    except (FileNotFoundError, ValueError) as exc:
        raise CanonicalRealEvidenceV1ReviewError("review evidence path escapes or is absent") from exc
    info = resolved.stat()
    _require(stat.S_ISREG(info.st_mode), "review evidence must be a regular file")
    _require(0 < info.st_size <= MAX_BYTES, "review evidence exceeds byte boundary")
    raw = resolved.read_bytes()
    _require(len(raw) == info.st_size, "review evidence changed while read")
    return raw


def _validate_binding(root: Path, binding: Mapping[str, Any]) -> bytes:
    _require(set(binding) >= {"path", "sha256"}, "review binding schema differs")
    _require(isinstance(binding["path"], str), "review binding path differs")
    _require(
        isinstance(binding["sha256"], str) and HASH_PATTERN.fullmatch(binding["sha256"]),
        "review binding hash differs",
    )
    raw = _read_beneath(root, binding["path"])
    _require(_sha256(raw) == binding["sha256"], f"bound evidence differs: {binding['path']}")
    return raw


def _decimal(text: str, *, positive: bool) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise CanonicalRealEvidenceV1ReviewError("non-decimal private observation") from exc
    _require(value.is_finite(), "non-finite private observation")
    if positive:
        _require(value > 0, "non-positive private level")
    return value


def _month_end(observed: date) -> date:
    next_month = date(
        observed.year + (observed.month == 12),
        1 if observed.month == 12 else observed.month + 1,
        1,
    )
    return next_month - timedelta(days=1)


def _month_index(observed: date) -> int:
    return observed.year * 12 + observed.month


def _csv_rows(raw: bytes, expected_fields: list[str]) -> list[dict[str, str]]:
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("ascii"), newline=""), strict=True)
        _require(reader.fieldnames == expected_fields, "private CSV schema differs")
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise CanonicalRealEvidenceV1ReviewError("strict ASCII CSV required") from exc
    _require(all(set(row) == set(expected_fields) for row in rows), "private CSV row schema differs")
    return rows


def validate_fx_snapshot(raw: bytes, expected_lineage_sha256: str) -> list[dict[str, str]]:
    rows = _csv_rows(raw, ["date", "value", "source_ref", "payload_sha256"])
    _require(len(rows) == 6911, "FX row count differs")
    dates: list[date] = []
    lineage_rows: list[dict[str, str]] = []
    for row in rows:
        observed = date.fromisoformat(row["date"])
        _decimal(row["value"], positive=True)
        _require(row["source_ref"] == "fred:DEXUSEU", "FX source reference differs")
        _require(HASH_PATTERN.fullmatch(row["payload_sha256"]) is not None, "FX payload hash differs")
        dates.append(observed)
        lineage_rows.append(
            {
                "date": row["date"],
                "value_text": row["value"],
                "source_ref": row["source_ref"],
                "payload_sha256": row["payload_sha256"],
            }
        )
    _require(dates == sorted(set(dates)), "FX dates are duplicate or nonascending")
    _require((dates[0], dates[-1]) == (date(1999, 1, 4), date(2026, 7, 24)), "FX date range differs")
    _require(
        _sha256(_canonical(lineage_rows)) == expected_lineage_sha256,
        "FX lineage digest differs",
    )
    return rows


def validate_joint_chronology(
    levels_raw: bytes, returns_raw: bytes
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    sleeves = list(evidence.SLEEVE_ORDER)
    levels = _csv_rows(levels_raw, ["month_end", "anchor_date", *sleeves])
    returns = _csv_rows(
        returns_raw, ["month_end", "prior_anchor_date", "current_anchor_date", *sleeves]
    )
    _require(len(levels) == 183 and len(returns) == 182, "joint panel row count differs")
    for index, row in enumerate(levels):
        month_end = date.fromisoformat(row["month_end"])
        anchor = date.fromisoformat(row["anchor_date"])
        _require(month_end == _month_end(month_end), "joint month label is not month end")
        _require(anchor.year == month_end.year and anchor.month == month_end.month, "anchor month differs")
        _require(0 <= (month_end - anchor).days <= 7, "anchor exceeds seven-day rule")
        if index:
            prior_month = date.fromisoformat(levels[index - 1]["month_end"])
            _require(_month_index(month_end) - _month_index(prior_month) == 1, "joint months differ")
        for sleeve in sleeves:
            _decimal(row[sleeve], positive=True)
    for index, row in enumerate(returns):
        prior = levels[index]
        current = levels[index + 1]
        _require(row["month_end"] == current["month_end"], "return month differs")
        _require(row["prior_anchor_date"] == prior["anchor_date"], "prior anchor differs")
        _require(row["current_anchor_date"] == current["anchor_date"], "current anchor differs")
        with localcontext() as context:
            context.prec = 50
            for sleeve in sleeves:
                actual = _decimal(row[sleeve], positive=False)
                expected = Decimal(current[sleeve]) / Decimal(prior[sleeve]) - Decimal(1)
                _require(actual == expected, "joint return recomputation differs")
    return levels, returns


def validate_forward_prior_ledger(raw: bytes, returns: list[dict[str, str]]) -> dict[str, Any]:
    payload = _strict_json(raw)
    _require(
        (payload.get("schema_version"), payload.get("artifact"), payload.get("minimum_prior_months"))
        == ("1.0", "stage4_forward_prior_input_ledger_v1", 60),
        "forward-prior ledger identity differs",
    )
    entries = payload.get("entries")
    _require(isinstance(entries, list) and len(entries) == 122, "forward-prior entry count differs")
    _require(payload.get("abstentions") == [], "forward-prior abstention ledger differs")
    for offset, entry in enumerate(entries):
        index = 60 + offset
        prior_rows = returns[:index]
        expected = {
            "origin_month": returns[index]["month_end"],
            "prior_start_month": prior_rows[0]["month_end"],
            "prior_end_month": prior_rows[-1]["month_end"],
            "prior_row_count": index,
            "prior_rows_sha256": _sha256(_canonical(prior_rows)),
        }
        _require(entry == expected, "forward-prior chronology or digest differs")
        _require(entry["prior_end_month"] < entry["origin_month"], "forward-prior lookahead detected")
    _require(
        payload.get("authority")
        == {
            "information_set_evidence_only": True,
            "expected_return_or_covariance_estimate": False,
            "optimizer_or_inference_authority": False,
        },
        "forward-prior authority differs",
    )
    return payload


def _validate_private_permissions(root: Path, bindings: Mapping[str, Mapping[str, Any]]) -> None:
    for binding in bindings.values():
        path = root / binding["path"]
        _require(stat.S_IMODE(path.stat().st_mode) == 0o600, "private evidence mode must be 0600")
        _require(stat.S_IMODE(path.parent.stat().st_mode) == 0o700, "private directory mode must be 0700")
    gitignore = _read_beneath(root, ".gitignore").decode("utf-8")
    _require("services/api/.fund-account-truth/" in gitignore.splitlines(), "private root is not gitignored")


def _validate_transitive_source_lineage(
    root: Path, source_manifest: Mapping[str, Any], normalized_hashes: set[str]
) -> None:
    source_root = source_manifest.get("source_root")
    series = source_manifest.get("series")
    _require(isinstance(source_root, str), "transitive source root differs")
    _require(isinstance(series, list) and len(series) == 6, "transitive source inventory differs")
    seen_normalized: set[str] = set()
    for item in series:
        _require(isinstance(item, Mapping), "transitive source entry differs")
        for field in ("raw", "normalized", "lineage"):
            binding = item.get(field)
            _require(isinstance(binding, Mapping), f"transitive {field} binding differs")
            relative = f"{source_root}/{binding['path']}"
            _validate_binding(root, {"path": relative, "sha256": binding["sha256"]})
        seen_normalized.add(item["normalized"]["sha256"])
        corporate_action = item.get("corporate_action_evidence")
        if corporate_action is not None:
            _require(isinstance(corporate_action, Mapping), "corporate-action binding differs")
            _validate_binding(
                root,
                {
                    "path": f"{source_root}/{corporate_action['path']}",
                    "sha256": corporate_action["sha256"],
                },
            )
    _require(seen_normalized == normalized_hashes, "transitive normalized source set differs")


def validate_review_payload(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, perform_replay: bool = True
) -> dict[str, Any]:
    expected_top = {
        "schema_version",
        "artifact",
        "as_of_date",
        "owner_profile_id",
        "reviewer_role",
        "status",
        "reviewed_public_files",
        "upstream_bindings",
        "source_payloads",
        "private_files",
        "review_boundary",
        "verified_controls",
        "findings",
        "successor_admission",
        "authority",
        "verdict",
    }
    _require(set(payload) == expected_top, "review schema differs")
    _require(
        (
            payload["schema_version"],
            payload["artifact"],
            payload["as_of_date"],
            payload["owner_profile_id"],
            payload["status"],
        )
        == (
            "1.0",
            "stage4_canonical_real_evidence_v1_independent_review",
            "2026-08-08",
            "pilot_project_owner_personal_fund",
            "independent_review_complete_accepted_for_later_code_controlled_lower_data_research_inference_successor",
        ),
        "review identity differs",
    )
    _require(all(value is False for value in payload["review_boundary"].values()), "review boundary opened")

    public = payload["reviewed_public_files"]
    _require(set(public) == set(EXPECTED_PUBLIC_HASHES), "reviewed public inventory differs")
    public_raw: dict[str, bytes] = {}
    for name, expected_hash in EXPECTED_PUBLIC_HASHES.items():
        _require(public[name]["sha256"] == expected_hash, f"reviewed public identity differs: {name}")
        public_raw[name] = _validate_binding(repo_root, public[name])

    contract = _strict_json(public_raw["contract"])
    manifest = _strict_json(public_raw["execution_manifest"])
    _require(contract["artifact"] == "stage4_canonical_real_evidence_contract_v1", "contract identity differs")
    _require(
        manifest["artifact"] == "stage4_canonical_real_evidence_execution_manifest_v1",
        "execution manifest identity differs",
    )
    _require(manifest["contract"] == public["contract"], "execution contract binding differs")
    _require(
        manifest["implementation"]
        == {
            "module_path": public["constructor_module"]["path"],
            "module_sha256": public["constructor_module"]["sha256"],
            "script_path": public["build_script"]["path"],
            "script_sha256": public["build_script"]["sha256"],
        },
        "implementation binding differs",
    )

    upstream = payload["upstream_bindings"]
    _require(upstream == contract["bindings"], "upstream binding ledger differs")
    upstream_raw = {
        name: _validate_binding(repo_root, binding) for name, binding in upstream.items()
    }

    sources = payload["source_payloads"]
    _require(set(sources) == set(evidence.SLEEVE_ORDER), "source payload inventory differs")
    for sleeve, binding in sources.items():
        _require(
            binding["path"] == contract["source_payloads"][sleeve]["path"]
            and binding["sha256"] == contract["source_payloads"][sleeve]["sha256"],
            f"source binding differs: {sleeve}",
        )
        _validate_binding(repo_root, binding)
    _validate_transitive_source_lineage(
        repo_root,
        _strict_json(upstream_raw["outcome_source_manifest"]),
        {binding["sha256"] for binding in sources.values()},
    )

    private = payload["private_files"]
    _require(private == manifest["private_files"], "private evidence ledger differs")
    private_raw = {name: _validate_binding(repo_root, binding) for name, binding in private.items()}
    _validate_private_permissions(repo_root, private)
    validate_fx_snapshot(private_raw["DEXUSEU_snapshot"], manifest["FX_snapshot_lineage_sha256"])
    levels, returns = validate_joint_chronology(
        private_raw["joint_EUR_levels"], private_raw["joint_EUR_returns"]
    )
    validate_forward_prior_ledger(private_raw["forward_prior_input_ledger"], returns)

    _require(len(levels) == 183 and len(returns) == 182, "reviewed sample differs")
    assessment = manifest["sample_assessment"]
    _require(
        assessment
        == {
            "abstention_count": 0,
            "disposition": "lower_data_research_only_five_fold_design_infeasible",
            "five_fold_required_return_count": 208,
            "forward_prior_origin_count": 122,
            "joint_anchor_count": 183,
            "joint_return_count": 182,
            "lower_data_minimum_return_count": 148,
        },
        "sample disposition differs",
    )
    _require(
        manifest["semantic_limitations"]
        == {
            "fixed_reference_calendar_date_FX_not_same_timestamp_NAV_translation": True,
            "historical_product_inception_limits_joint_sample": True,
            "inflation_linked_product_is_not_global_EUR_hedged_universe": True,
            "nominal_bond_product_is_not_complete_global_high_quality_bond_universe": True,
            "values_are_private": True,
        },
        "proxy or FX semantic limitations differ",
    )
    _require(contract["output_contract"]["public_observation_values_permitted"] is False, "public values opened")
    _require("level_rows" not in manifest and "return_rows" not in manifest, "public observations exposed")

    for authority in (contract["authority"], manifest["authority"]):
        for key in (
            "expected_return_or_covariance_estimation_authorized",
            "optimizer_execution_authorized",
            "active_inference_authorized",
            "empirical_candidate_selection_authorized",
            "policy_weights_approved",
            "allocation_authorized",
            "capital_deployment_authorized",
            "orders_authorized",
            "trades_authorized",
        ):
            _require(authority[key] is False, f"reviewed package authority opened: {key}")

    findings = payload["findings"]
    _require(findings["P0"] == [] and findings["P1"] == [], "blocking finding ledger differs")
    _require(tuple(row["finding_id"] for row in findings["P2"]) == P2_IDS, "P2 ledger differs")
    _require(all(row["severity"] == "P2" for row in findings["P2"]), "P2 severity differs")
    verdict = payload["verdict"]
    _require(
        (verdict["P0_findings"], verdict["P1_findings"], verdict["P2_findings"])
        == (0, 0, 4),
        "finding counts differ",
    )
    admission = payload["successor_admission"]
    _require(admission["accepted_for_later_code_controlled_inference_successor"] is True, "successor closed")
    _require(admission["five_fold_equivalence_authorized"] is False, "five-fold equivalence opened")
    authority = payload["authority"]
    _require(authority["canonical_evidence_independent_review_complete"] is True, "review completion differs")
    _require(
        authority["later_code_controlled_lower_data_inference_successor_may_be_constructed"] is True,
        "successor construction authority differs",
    )
    _require(all(authority[key] is False for key in FALSE_AUTHORITY_KEYS), "downstream authority opened")

    if perform_replay:
        replay_result = replay.load_validate_and_recompute(
            path=repo_root / public["execution_manifest"]["path"], repo_root=repo_root
        )
        _require(replay_result["deterministic_recomputation_matches"] is True, "byte replay differs")
        _require(replay_result["joint_return_count"] == 182, "replay sample differs")
        _require(replay_result["inference_authorized"] is False, "replay inference authority opened")
        _require(replay_result["trades_authorized"] is False, "replay trade authority opened")

    return {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 4,
        "joint_return_count": 182,
        "five_fold_design_feasible": False,
        "accepted_for_later_code_controlled_lower_data_inference_successor": True,
        "existing_inference_runtime_authorized": False,
        "capital_or_trades_authorized": False,
    }


def load_validate_and_accept(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT, perform_replay: bool = True
) -> dict[str, Any]:
    raw = path.read_bytes()
    _require(_sha256(raw) == ARTIFACT_SHA256, "independent review exact bytes differ")
    return validate_review_payload(_strict_json(raw), repo_root=repo_root, perform_replay=perform_replay)
