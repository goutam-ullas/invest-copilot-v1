"""Validation for D5 role manifests and the Program 4 negative-shelf import."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


PACK_PATHS = (
    "docs/fund/d5-evidence-pack-macro-revision-v1-2026-08-14.json",
    "docs/fund/d5-evidence-pack-futures-trend-v1-2026-08-14.json",
    "docs/fund/d5-evidence-pack-long-vol-tail-mt-v1-2026-08-14.json",
    "docs/fund/d5-evidence-pack-qv-v1-2026-08-14.json",
)
REJECTION_LOG_PATH = "docs/fund/program4-documented-negative-shelf-v1-2026-08-14.json"

QV_MODEL_VERSIONS = (
    "qv_factor:v1",
    "qv_factor:v1r2",
    "qv_factor:v1r3_b00",
    "qv_factor:v1r3_b05",
    "qv_factor:v1r3_b10",
    "qv_factor:v1r3_b20",
    "qv_factor:v1r4_ftd",
    "qv_factor:v2",
    "qv_factor:v2r2",
    "qv_factor:v5_f9f12",
)

PRIVATE_FILENAMES = {
    "sealed_positions": "sealed-positions.jsonl",
    "seal_commitments": "seal-commitments.jsonl",
    "daily_marks": "daily-marks.jsonl",
    "qv_factor_series": "qv-factor-series.jsonl",
}

EXPECTED_RECEIPT_GROUP_COUNTS = {
    "sealed_positions": {
        "futures_tsmom:v1|futures_trend": 42,
        "long_vol_tail_mt:v1|long_vol_tail_mt": 3,
        "macro_revision:v1|macro_revision": 4,
        "qv_factor:v1|qv_factor": 14938,
    },
    "seal_commitments": {
        "futures_tsmom:v1|futures_trend": 3,
        "long_vol_tail_mt:v1|long_vol_tail_mt": 3,
        "macro_revision:v1|macro_revision": 1,
        "qv_factor:v1|qv_factor": 3,
    },
    "daily_marks": {
        "futures_tsmom:v1|futures_trend": 6,
        "long_vol_tail_mt:v1|long_vol_tail_mt": 39,
        "macro_revision:v1|macro_revision": 8,
        "qv_factor:v1|qv_factor": 33,
    },
    "qv_factor_series": {model: 259 for model in QV_MODEL_VERSIONS},
}


def _book_bindings(model: str, book: str, *, positions: int, seals: int, marks: int) -> dict[str, Any]:
    return {
        "sealed_positions": {
            "private_filename": PRIVATE_FILENAMES["sealed_positions"],
            "selector": {"book_type": book, "model_version": model},
            "expected_row_count": positions,
        },
        "seal_commitments": {
            "private_filename": PRIVATE_FILENAMES["seal_commitments"],
            "selector": {"model_version": model, "scope": book},
            "expected_row_count": seals,
        },
        "daily_marks": {
            "private_filename": PRIVATE_FILENAMES["daily_marks"],
            "selector": {"book_type": book, "model_version": model},
            "expected_row_count": marks,
        },
    }


EXPECTED_PACKS = {
    "d5_macro_revision_v1_diversifier_research": {
        "subject": {
            "model_version": "macro_revision:v1",
            "book_type": "macro_revision",
            "scope": "macro_revision",
        },
        "role": "diversifier_research",
        "bindings": _book_bindings(
            "macro_revision:v1", "macro_revision", positions=4, seals=1, marks=8
        ),
    },
    "d5_futures_trend_funded_vehicle_research": {
        "subject": {
            "model_version": "futures_tsmom:v1",
            "book_type": "futures_trend",
            "scope": "futures_trend",
        },
        "role": "funded_vehicle_due_diligence_research",
        "bindings": _book_bindings(
            "futures_tsmom:v1", "futures_trend", positions=42, seals=3, marks=6
        ),
    },
    "d5_long_vol_tail_mt_insurance_reunderwriting": {
        "subject": {
            "model_version": "long_vol_tail_mt:v1",
            "book_type": "long_vol_tail_mt",
            "scope": "long_vol_tail_mt",
        },
        "role": "hedge_insurance_reunderwriting",
        "bindings": _book_bindings(
            "long_vol_tail_mt:v1", "long_vol_tail_mt", positions=3, seals=3, marks=39
        ),
    },
    "d5_qv_mechanism_and_long_only_design_research": {
        "subject": {
            "model_version": "qv_factor:v1",
            "book_type": "qv_factor",
            "scope": "qv_factor",
        },
        "role": "alpha_mechanism_research_long_only_design_only",
        "bindings": {
            **_book_bindings(
                "qv_factor:v1", "qv_factor", positions=14938, seals=3, marks=33
            ),
            "qv_factor_series": {
                "private_filename": PRIVATE_FILENAMES["qv_factor_series"],
                "selector": {"model_versions": list(QV_MODEL_VERSIONS)},
                "expected_row_count": 2590,
            },
        },
    },
}

FALSE_AUTHORITY = {
    "allocation", "candidate_admission", "deployment", "historical_rerun",
    "inherited_performance", "orders", "outcome_evaluation", "private_row_access", "trades",
}
PRIVATE_ROW_KEYS = {
    "symbol", "weight", "sector", "realized_365d", "scored_at", "net_return",
    "book_return", "benchmark_return", "active_return", "priced_weight",
}
EXPECTED_REJECTIONS = {
    "program4.country_cycle_level.v1",
    "program4.macro_rotation.v1",
    "program4.macro_unpriced_leading.v1",
    "program4.sector_trajectory.v1",
    "program4.merger_arb.incumbent",
    "program4.qv.value_weight_switch.v1",
    "program4.qv.concentration_rescue.v1",
    "program4.qv.exclusion_book.v1",
    "program4.qv.long_short",
    "program4.spac_trust_arb.v1",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"artifact is not an object: {path}")
    return value


def _assert_no_private_row_keys(value: Any) -> None:
    if isinstance(value, Mapping):
        leaked = PRIVATE_ROW_KEYS.intersection(value)
        if leaked:
            raise ValueError(f"public artifact contains private row fields: {sorted(leaked)}")
        for child in value.values():
            _assert_no_private_row_keys(child)
    elif isinstance(value, list):
        for child in value:
            _assert_no_private_row_keys(child)


def _verify_binding(repo_root: Path, binding: Mapping[str, Any]) -> None:
    if set(binding) != {"path", "sha256"}:
        raise ValueError("source binding schema differs")
    relative = Path(str(binding["path"]))
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("source binding escapes the repository")
    root = repo_root.resolve()
    path = (root / relative).resolve()
    if path != root and root not in path.parents:
        raise ValueError("source binding escapes the repository")
    if not path.is_file() or _sha256(path) != binding["sha256"]:
        raise ValueError(f"source binding differs: {binding['path']}")


def _validate_receipt_semantics(receipt: Mapping[str, Any]) -> None:
    extracts = receipt.get("extracts")
    if not isinstance(extracts, Mapping) or set(extracts) != set(EXPECTED_RECEIPT_GROUP_COUNTS):
        raise ValueError("D5 public receipt logical extract set differs")
    for name, expected_groups in EXPECTED_RECEIPT_GROUP_COUNTS.items():
        extract = extracts[name]
        if not isinstance(extract, Mapping) or extract.get("group_counts") != expected_groups:
            raise ValueError(f"D5 public receipt group counts differ: {name}")
        if extract.get("row_count") != sum(expected_groups.values()):
            raise ValueError(f"D5 public receipt total row count differs: {name}")


def _validate_pack(repo_root: Path, pack: Mapping[str, Any], receipt: Mapping[str, Any]) -> None:
    if pack.get("artifact") != "d5_role_specific_evidence_pack_manifest":
        raise ValueError("D5 pack artifact identity differs")
    expected = EXPECTED_PACKS.get(str(pack.get("pack_id")))
    if expected is None:
        raise ValueError("unexpected D5 pack")
    subject = pack.get("subject", {})
    if subject != expected["subject"]:
        raise ValueError("D5 pack subject differs")
    if pack.get("role") != expected["role"]:
        raise ValueError("D5 pack role differs")
    authority = pack.get("authority", {})
    if authority.get("manifest_validation") is not True or any(authority.get(key) is not False for key in FALSE_AUTHORITY):
        raise ValueError("D5 pack authority is broader than manifest validation")
    if not pack.get("permitted_consumption") or not pack.get("prohibited_consumption"):
        raise ValueError("D5 pack consumption rules are incomplete")
    if pack.get("new_candidate_rule", {}).get("inherits_historical_performance") is not False:
        raise ValueError("D5 pack allows inherited performance")
    _assert_no_private_row_keys(pack)
    shared = pack.get("shared_bindings", {})
    _verify_binding(repo_root, shared["reuse_contract"])
    _verify_binding(repo_root, shared["public_export_receipt"])
    if shared.get("private_export_receipt_sha256") != receipt.get("private_receipt_sha256"):
        raise ValueError("D5 private receipt binding differs")
    bindings = pack.get("private_extract_bindings")
    if not isinstance(bindings, list):
        raise ValueError("D5 private extract bindings are not a list")
    actual: dict[str, Mapping[str, Any]] = {}
    for extract in bindings:
        if not isinstance(extract, Mapping) or "logical_extract" not in extract:
            raise ValueError("D5 private extract binding is malformed")
        name = str(extract["logical_extract"])
        if name in actual:
            raise ValueError("D5 private logical extract is duplicated")
        actual[name] = extract
    expected_bindings = expected["bindings"]
    if set(actual) != set(expected_bindings):
        raise ValueError("D5 private logical extract set differs")
    for name, expected_binding in expected_bindings.items():
        extract = actual[name]
        if set(extract) != {
            "logical_extract", "private_filename", "selector", "expected_row_count", "sha256"
        }:
            raise ValueError(f"D5 private binding fields differ: {name}")
        if extract.get("private_filename") != expected_binding["private_filename"]:
            raise ValueError(f"D5 private filename differs: {name}")
        if extract.get("selector") != expected_binding["selector"]:
            raise ValueError(f"D5 private selector differs: {name}")
        if extract.get("expected_row_count") != expected_binding["expected_row_count"]:
            raise ValueError(f"D5 private selector count differs: {name}")
        receipt_extract = receipt["extracts"].get(name)
        if receipt_extract is None or extract["sha256"] != receipt_extract["sha256"]:
            raise ValueError("D5 private extract hash differs from public receipt")
        selector = expected_binding["selector"]
        if name == "qv_factor_series":
            expected_groups = {model: 259 for model in selector["model_versions"]}
            if receipt_extract["group_counts"] != expected_groups:
                raise ValueError("D5 QV receipt groups differ from selector")
        else:
            group_key = (
                f"{selector['model_version']}|"
                f"{selector.get('book_type', selector.get('scope'))}"
            )
            if receipt_extract["group_counts"].get(group_key) != expected_binding["expected_row_count"]:
                raise ValueError(f"D5 receipt group differs from selector: {name}")
    for binding in pack.get("public_source_bindings", []):
        _verify_binding(repo_root, binding)


def _validate_rejection_log(repo_root: Path, log: Mapping[str, Any]) -> None:
    if log.get("artifact") != "program4_canonical_rejection_log_import":
        raise ValueError("Program 4 rejection artifact identity differs")
    authority = log.get("authority", {})
    if authority.get("rejection_memory_import") is not True:
        raise ValueError("Program 4 rejection import authority is missing")
    for key in ("allocation", "candidate_admission", "deployment", "historical_rerun", "orders", "outcome_evaluation", "trades"):
        if authority.get(key) is not False:
            raise ValueError("Program 4 rejection import authority is too broad")
    _verify_binding(repo_root, log["source_inventory"])
    entries = log.get("entries", [])
    ids = {entry.get("rejection_id") for entry in entries}
    if len(entries) != len(ids) or ids != EXPECTED_REJECTIONS:
        raise ValueError("Program 4 rejection set differs")
    for entry in entries:
        if not entry.get("disposition") or not entry.get("summary") or not entry.get("reconsideration_rule"):
            raise ValueError("Program 4 rejection entry is incomplete")
        for binding in entry.get("source_bindings", []):
            _verify_binding(repo_root, binding)
    rules = log.get("global_consumption_rules", {})
    if not rules.get("permitted") or not rules.get("prohibited"):
        raise ValueError("Program 4 rejection consumption rules are incomplete")
    _assert_no_private_row_keys(log)


def validate_repository_artifacts(repo_root: Path) -> dict[str, int]:
    receipt = _load(repo_root / "docs/fund/d5-claude-sealed-evidence-v1-public-receipt-2026-08-14.json")
    _validate_receipt_semantics(receipt)
    packs = [_load(repo_root / path) for path in PACK_PATHS]
    if len({pack.get("pack_id") for pack in packs}) != len(EXPECTED_PACKS):
        raise ValueError("D5 pack identifiers are not unique")
    for pack in packs:
        _validate_pack(repo_root, pack, receipt)
    log = _load(repo_root / REJECTION_LOG_PATH)
    _validate_rejection_log(repo_root, log)
    return {"evidence_packs": len(packs), "rejection_entries": len(log["entries"])}
