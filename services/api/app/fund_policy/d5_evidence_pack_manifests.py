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
SUCCESSOR_PATHS = (
    "docs/fund/d5-successor-candidate-macro-long-only-v1-2026-08-14.json",
    "docs/fund/d5-successor-candidate-funded-managed-futures-v1-2026-08-14.json",
    "docs/fund/d5-successor-candidate-tail-insurance-v1-2026-08-14.json",
    "docs/fund/d5-successor-candidate-qv-long-only-v1-2026-08-14.json",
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

EXPECTED_SUCCESSORS = {
    "d5_macro_long_only_successor:v1": {
        "candidate_kind": "long_only_macro_expression",
        "role": "diversifier",
        "source_pack": {
            "path": PACK_PATHS[0],
            "sha256": "6237c26e11286e640a4f6239e15d3ba5677194e220b63d7816e9fa21b64b3756",
        },
        "semantic_hashes": {
            "hypothesis": "c6e92e5e1a637803d2cb289dbc4be9009ac6206ef8050503388af85696e753ca",
            "null_hypothesis": "3954be1df21d92c285c5dccb31422e13ae354220fb7438058c3d7fb1635749df",
            "instrument_class_constraints": "1a90063b3a4133e04c7b6db743941b56c9301de7ed69745bef0ef809e8853700",
            "falsification_requirements": "61222fb76b6bb4ccf8fdc0bee1ef9ee7ecb3923940477521b229abc17f20c439",
            "forward_ledger_requirements": "2c7ee8ce651a0431d5b8747a85da1f9225b163b310d1e41edf10e5fc36941c0d",
        },
    },
    "d5_funded_managed_futures_successor:v1": {
        "candidate_kind": "funded_managed_futures_vehicle",
        "role": "diversifier",
        "source_pack": {
            "path": PACK_PATHS[1],
            "sha256": "f0b27934d8d2a6410d24539ff36c65e9d60e787d478a0ea984135e1cebaf82ef",
        },
        "semantic_hashes": {
            "hypothesis": "5a90b79f9d523b7a1d1196b0d9af972eb714f4e6dee318c6b2b4192bfabbf668",
            "null_hypothesis": "40a5235f8a1c762528e980da45a53553db49a60a61f36ade695e20d9486bb6ed",
            "instrument_class_constraints": "b3fb94b8ee67d51a18b78b6afc3cc33b82f026cb55da4ed812d31af87c444edc",
            "falsification_requirements": "ee7847e5677457a6d8bb0a4b4ede6f7a2958e253c9f7468680463135cf519a7c",
            "forward_ledger_requirements": "cff6184939338b5b37b0d8e7b7f641c9f062f6f9d7244e7f6518f32b1b0ca529",
        },
    },
    "d5_tail_insurance_successor:v1": {
        "candidate_kind": "tail_insurance_expression",
        "role": "hedge",
        "source_pack": {
            "path": PACK_PATHS[2],
            "sha256": "adff1b24881b8681bb952f306801073702e48e6b316c636c6816c76bab6d3558",
        },
        "semantic_hashes": {
            "hypothesis": "21fe1f4078b253291dbb9403a1c94d21bffadfdf1b59f09fb1ae57206fc905f4",
            "null_hypothesis": "c3d4e092aaa617640d6a9c9b23904a4046f0383fd014a6ab68390785c85f1662",
            "instrument_class_constraints": "9e23588ca1c857e2f76deb174648f9bd039b71a2edfb7a0a08a8150fec199adc",
            "falsification_requirements": "ee6bc8091266d7e0c406477d3a9448393d6eedea7daf9d2a9f7071da4eeb1f2d",
            "forward_ledger_requirements": "59112ecd3ef69a98d6f5b4f10a15b47e1934c9340997b88aea785560cc9896da",
        },
    },
    "d5_qv_long_only_successor:v1": {
        "candidate_kind": "qv_long_only_expression",
        "role": "alpha",
        "source_pack": {
            "path": PACK_PATHS[3],
            "sha256": "b3dbfb3a9f15e7d5f2363a929242db2f19e8d3fcbc4918c27c2066c1e7b33479",
        },
        "semantic_hashes": {
            "hypothesis": "aacfba5928cf8d8eb2ee609c3bb414ff28b30b7a504dd9247e1ac7c5af88b8aa",
            "null_hypothesis": "f3cfb91bf2ba3b7d8059f9a11b252bacb57fc45b926a8993612c548f8e7bbc87",
            "instrument_class_constraints": "66b7999ce2529b794ac498b44826078741552b1a5addfbda576afc8b3938b736",
            "falsification_requirements": "1e1a733580d7d8d0ab74976c19acc9045c4d461c51125d5e7fb3b34cbb84a137",
            "forward_ledger_requirements": "6f55795addd5d0c6a1e8efec2d8491fbcea7d4a36c24f6fe1f7edf5015512646",
        },
    },
}

FALSE_AUTHORITY = {
    "allocation", "candidate_admission", "deployment", "historical_rerun",
    "inherited_performance", "orders", "outcome_evaluation", "private_row_access", "trades",
}
SUCCESSOR_FALSE_AUTHORITY = {
    "allocation", "candidate_admission", "deployment", "historical_research", "orders",
    "outcome_access", "private_data_access", "product_selection", "trades",
}
SUCCESSOR_INHERITANCE = {
    "admission": False,
    "historical_observations": False,
    "historical_performance": False,
    "sample_length": False,
    "statistical_significance": False,
}
SUCCESSOR_TOP_LEVEL_KEYS = {
    "artifact", "as_of_date", "authority", "candidate_id", "candidate_kind",
    "falsification_requirements", "forward_ledger_requirements", "hypothesis",
    "inheritance", "instrument_class_constraints", "new_identity", "null_hypothesis",
    "role", "schema_version", "source_pack", "standing",
}
FORWARD_LEDGER_FIELDS = [
    "candidate_id", "decision_time_utc", "instrument_id", "benchmark_id",
    "target_exposure", "rule_version", "input_cutoff", "expected_costs", "fx_policy",
    "seal_digest",
]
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


def _semantic_sha256(value: Any) -> str:
    payload = json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON key: {key}")
        value[key] = item
    return value


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys
    )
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


def _validate_successor(repo_root: Path, declaration: Mapping[str, Any]) -> None:
    if set(declaration) != SUCCESSOR_TOP_LEVEL_KEYS:
        raise ValueError("D5 successor top-level schema differs")
    if declaration.get("schema_version") != "1.0":
        raise ValueError("D5 successor schema version differs")
    if declaration.get("as_of_date") != "2026-08-14":
        raise ValueError("D5 successor as-of date differs")
    if declaration.get("artifact") != "d5_successor_candidate_declaration":
        raise ValueError("D5 successor artifact identity differs")
    candidate_id = str(declaration.get("candidate_id"))
    expected = EXPECTED_SUCCESSORS.get(candidate_id)
    if expected is None:
        raise ValueError("unexpected D5 successor candidate identity")
    if declaration.get("candidate_kind") != expected["candidate_kind"]:
        raise ValueError("D5 successor candidate kind differs")
    if declaration.get("role") != expected["role"]:
        raise ValueError("D5 successor role differs")
    if declaration.get("new_identity") is not True:
        raise ValueError("D5 successor is not declared as a new identity")
    if declaration.get("standing") != "declared_research_candidate_not_admitted":
        raise ValueError("D5 successor standing differs")
    authority = declaration.get("authority", {})
    if set(authority) != SUCCESSOR_FALSE_AUTHORITY | {"declaration_validation"}:
        raise ValueError("D5 successor authority schema differs")
    if authority.get("declaration_validation") is not True or any(
        authority.get(key) is not False for key in SUCCESSOR_FALSE_AUTHORITY
    ):
        raise ValueError("D5 successor authority is too broad")
    if declaration.get("inheritance") != SUCCESSOR_INHERITANCE:
        raise ValueError("D5 successor inheritance differs")
    if declaration.get("source_pack") != expected["source_pack"]:
        raise ValueError("D5 successor source-pack binding differs")
    _verify_binding(repo_root, declaration["source_pack"])
    for field, expected_hash in expected["semantic_hashes"].items():
        if _semantic_sha256(declaration.get(field)) != expected_hash:
            raise ValueError(f"D5 successor frozen semantic field differs: {field}")
    constraints = declaration["instrument_class_constraints"]
    if constraints.get("exact_product_selected") is not False:
        raise ValueError("D5 successor selects an exact product")
    if not constraints.get("allowed") or not constraints.get("prohibited"):
        raise ValueError("D5 successor instrument constraints are incomplete")
    if not constraints.get("selection_basis_allowed") or not constraints.get("selection_basis_prohibited"):
        raise ValueError("D5 successor product-selection constraints are incomplete")
    falsification = declaration["falsification_requirements"]
    falsification_ids = [item.get("id") for item in falsification]
    if len(falsification_ids) != 4 or len(set(falsification_ids)) != 4:
        raise ValueError("D5 successor falsification identities differ")
    ledger = declaration["forward_ledger_requirements"]
    if ledger.get("required") is not True or ledger.get("automatic_admission") is not False:
        raise ValueError("D5 successor forward-ledger authority differs")
    if ledger.get("backfill_policy") != "prohibited_as_forward_evidence":
        raise ValueError("D5 successor permits forward backfill")
    if ledger.get("missing_data_policy") != "missing_is_not_zero":
        raise ValueError("D5 successor missing-data policy differs")
    if ledger.get("required_fields") != FORWARD_LEDGER_FIELDS:
        raise ValueError("D5 successor forward-ledger fields differ")
    _assert_no_private_row_keys(declaration)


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
    successors = [_load(repo_root / path) for path in SUCCESSOR_PATHS]
    if len({item.get("candidate_id") for item in successors}) != len(EXPECTED_SUCCESSORS):
        raise ValueError("D5 successor candidate identities are not unique")
    for declaration in successors:
        _validate_successor(repo_root, declaration)
    log = _load(repo_root / REJECTION_LOG_PATH)
    _validate_rejection_log(repo_root, log)
    return {
        "evidence_packs": len(packs),
        "successor_candidates": len(successors),
        "rejection_entries": len(log["entries"]),
    }
