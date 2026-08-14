"""Authenticated PMO1 Phase B historical research runner.

The module is inert unless a caller supplies an exact execution authorization.
It never discovers inputs: all private byte streams are injected after immutable
state 000 consumes the single attempt.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as strategic
from app.fund_policy import pmo1_phase_a_kernel_v1 as phase_a
from app.fund_policy import pmo1_phase_a_runner_v4 as phase_a_runner
from app.fund_policy import pmo1_phase_b_kernel_v1 as kernel
from app.fund_policy.canonical_strategic_runtime_v5 import AdaptedPanel


class PMO1PhaseBRunnerError(ValueError):
    pass


OWNER = "pilot_project_owner_personal_fund"
PROJECT_ROOT = Path("${PROJECT_ROOT}")
PREFIX_PANEL_PATH = PROJECT_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-prefix-v1/prefix-panel.csv"
PREFIX_MANIFEST_PATH = PROJECT_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-prefix-v1/prefix-manifest.json"
FORECAST_PANEL_PATH = PROJECT_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/selected-forecast-panel.json"
LINEAGE_DOCUMENT_PATH = PROJECT_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json"
RUNNER_PRIVATE_ROOT = PROJECT_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-v1"
RUNNER_STATE_ROOT = PROJECT_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
RUNNER_PUBLIC_ROOT = PROJECT_ROOT / "docs/fund"
BASE_VARIANT = "eq_55_35_10__gold_base__bond_D7_DE_NL_IT_equal"
FORECAST_SHA256 = "092f80591d5de505e4a999ee9658f994cad48cad5d75110aa46f131e6b6fa3f7"
SOURCE_PANEL_SHA256 = "ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e"
LINEAGE_SHA256 = kernel.LINEAGE_SHA256
V4_REQUEST_SHA256 = "744104d9c02aeb96f26ca435f6e85a45e77f13635f3016b3b7ed245a0a2bb727"
V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256 = "58be4c74104c5c5b0c85043598229ba3c0bca777c7a38b99b07d37df3481f549"
FRONTIERS = {
    "F1_defensive_25_equity": ((0.25, 0.30, 0.15, 0.10, 0.05, 0.15), 0.065),
    "F2_balanced_45_equity": ((0.45, 0.20, 0.10, 0.10, 0.05, 0.10), 0.0875),
    "F3_growth_65_equity": ((0.65, 0.15, 0.05, 0.05, 0.05, 0.05), 0.115),
    "F4_aggressive_80_equity": ((0.80, 0.10, 0.00, 0.05, 0.00, 0.05), 0.145),
    "F5_maximum_liquid_growth_100_equity": ((1.00, 0.00, 0.00, 0.00, 0.00, 0.00), 0.19),
}
AUTHORITY = {"allocation": False, "automatic_portfolio_use": False, "deployment": False,
             "orders": False, "phase_C": False, "trades": False}
GOVERNANCE_HASHES = {
    "canonical_contract": "04339e98cfc4a95d71f64d164b9bd2b9ae47a437b84544deaccd176ac0ef5197",
    "owner_acceptance": "9ae2dac6998cbd648f1d0b2ddf8741f4629c2397ca72bf01281ac5e77a04bc0f",
    "pure_review": "cb351f22298da4208338c5677e1bf6cc3750ac8f9fa0ee011799e494015fc6b2",
    "static_anchor_acceptance": "33f643c00b3dec12aef79a33df15b9c72d11982e5d3184ee3d117b600b8b0dc9",
    "static_frontier": "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
    "synthetic_receipt": "1aa000bd48bd889e6ba4d0d765e843fd781620cf0fb4ea5543c36e1cc1840dea",
}
RUNTIME_IDENTITY = {
    "executable_sha256": "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805",
    "math_extension_sha256": "9e66f43574ae40fb361b243c4288c841398999db8198895ec0d06be7f9273a8a",
    "numpy_tree_entries": 1002,
    "numpy_tree_sha256": "cefdd8ddc007d78a7bb5a014722252c9975275b4d9cb172dd5dcc84c9d07d84f",
    "numpy_version": "2.1.3",
    "os_identity": "26.3.1|Darwin|25.3.0|Darwin Kernel Version 25.3.0: Wed Jan 28 20:56:42 PST 2026; root:xnu-12377.91.3~2/RELEASE_ARM64_T8142|arm64",
    "python_native_tree_entries": 77,
    "python_native_tree_sha256": "ece46c7ab0a0122b51770ff9a6186c86c5af5dcdcddb296926e5cea3d62fecdc",
    "python_version": "3.12.13",
}
IMPLEMENTATION_PATHS = {
    "services/api/app/fund_policy/pmo1_phase_b_prefix_v1.py",
    "services/api/app/fund_policy/pmo1_phase_b_runner_v1.py",
    "services/api/scripts/build_pmo1_phase_b_prefix_v1.py",
    "services/api/scripts/run_pmo1_phase_b_v1.py",
    "services/api/tests/test_pmo1_phase_b_prefix_v1.py",
    "services/api/tests/test_pmo1_phase_b_runner_v1.py",
    "services/api/tests/test_run_pmo1_phase_b_v1.py",
}
STATES = {"000": "STARTED", "010": "PRIVATE_PENDING", "020": "PRIVATE_COMPLETE",
          "030": "RECEIPT_PENDING", "040": "PUBLIC_COMPLETE", "900": "PUBLIC_FAILED"}
LEGAL_EDGES = {(None, "000"), ("000", "010"), ("010", "020"), ("020", "030"),
               ("030", "040"), ("000", "900"), ("010", "900"),
               ("020", "900"), ("030", "900")}
FAILURE_STAGES = {"PRECONDITION", "AUTHENTICATION", "PREFIX_PARSE", "FORECAST_PARSE",
                  "SIMULATION", "EVALUATION", "PRIVATE_PUBLICATION", "RECEIPT_PUBLICATION", "RECOVERY"}
ERROR_CLASSES = {"GOVERNANCE_MISMATCH", "RUNTIME_MISMATCH", "INPUT_MISMATCH", "SCHEMA_MISMATCH",
                 "CHRONOLOGY_MISMATCH", "NUMERIC_FAILURE", "OUTPUT_COLLISION", "STATE_MISMATCH",
                 "PUBLICATION_FAILURE"}
DISPOSITIONS = {"INVALID", "TRAINING_FAIL", "HOLM_FAIL", "VALIDATION_FAIL", "TRANSPORT_FAIL",
                "PASS_NOT_SELECTED", "SELECTED"}
PRIVATE_PATH_FAILURES = {
    "PATH_CHRONOLOGY_FAILURE", "PATH_FEASIBILITY_FAILURE", "PATH_NUMERIC_FAILURE", "PATH_SCHEMA_FAILURE",
}
_SHA = re.compile(r"[0-9a-f]{64}")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z")


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_bytes(value: object) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True,
                          separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PMO1PhaseBRunnerError("canonical JSON differs") from exc


def parse_canonical(raw: bytes) -> object:
    if not isinstance(raw, bytes) or not raw.endswith(b"\n") or raw.endswith(b"\n\n") or b"\r" in raw:
        raise PMO1PhaseBRunnerError("canonical JSON framing differs")
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise PMO1PhaseBRunnerError("duplicate JSON key")
            out[key] = value
        return out
    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PMO1PhaseBRunnerError("canonical JSON parse differs") from exc
    if canonical_bytes(value) != raw:
        raise PMO1PhaseBRunnerError("canonical JSON serialization differs")
    return value


def _require_sha(value: object, name: str) -> str:
    if not isinstance(value, str) or _SHA.fullmatch(value) is None:
        raise PMO1PhaseBRunnerError(f"{name} hash differs")
    return value


def _finite_probability(value: object) -> float:
    if isinstance(value, bool):
        raise PMO1PhaseBRunnerError("forecast probability differs")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise PMO1PhaseBRunnerError("forecast probability differs") from exc
    if not math.isfinite(numeric) or not 0.0 <= numeric <= 1.0:
        raise PMO1PhaseBRunnerError("forecast probability differs")
    return numeric


def adapt_forecast_panel(raw: bytes, *, expected_sha256: str = FORECAST_SHA256) -> tuple[Mapping[str, object], ...]:
    if sha256(raw) != expected_sha256:
        raise PMO1PhaseBRunnerError("forecast panel hash differs")
    value = parse_canonical(raw)
    if not isinstance(value, Mapping):
        raise PMO1PhaseBRunnerError("forecast panel schema differs")
    attempt, snapshot = value.get("attempt_id"), value.get("snapshot_sha256")
    if not isinstance(attempt, str) or not isinstance(snapshot, str):
        raise PMO1PhaseBRunnerError("forecast identity differs")
    try:
        phase_a_runner.validate_selected_artifact(value, attempt, snapshot)
    except Exception as exc:
        raise PMO1PhaseBRunnerError("forecast schema differs") from exc
    if value["selected_global_candidate"] != "C2_fixed_linear_pool":
        raise PMO1PhaseBRunnerError("forecast candidate differs")
    rows = value["rows"]
    by_identity = {(row["origin"], row["claim"]): row for row in rows}
    origins = tuple(origin for _fold, origin in phase_a.OUTER_ORIGINS)
    if len(set(origins)) != 72 or len(rows) != 288:
        raise PMO1PhaseBRunnerError("forecast origin family differs")
    output = []
    for origin in origins:
        parsed = date.fromisoformat(origin)
        if parsed.isoformat() != origin:
            raise PMO1PhaseBRunnerError("forecast date differs")
        probabilities: dict[str, float | None] = {}
        statuses: dict[str, str] = {}
        for claim in kernel.CLAIMS:
            row = by_identity.get((origin, claim))
            if row is None:
                raise PMO1PhaseBRunnerError("forecast row missing")
            status, probability = row["status"], row["probability"]
            if status == "PROBABILITY":
                probabilities[claim] = _finite_probability(probability)
            elif status in kernel.ALLOWED_STATUSES - {"PROBABILITY"} and probability is None:
                probabilities[claim] = None
            else:
                raise PMO1PhaseBRunnerError("forecast status payload differs")
            statuses[claim] = status
        output.append({"origin": origin, "probabilities": probabilities, "statuses": statuses})
    return tuple(output)


def authenticate_prefix(prefix_panel: bytes, prefix_manifest: bytes,
                        *, expected_panel_sha256: str | None = None,
                        expected_manifest_sha256: str | None = None) -> tuple[AdaptedPanel, Mapping[str, object]]:
    if expected_panel_sha256 is not None and sha256(prefix_panel) != _require_sha(expected_panel_sha256, "prefix panel"):
        raise PMO1PhaseBRunnerError("prefix panel hash differs")
    if expected_manifest_sha256 is not None and sha256(prefix_manifest) != _require_sha(expected_manifest_sha256, "prefix manifest"):
        raise PMO1PhaseBRunnerError("prefix manifest hash differs")
    manifest = parse_canonical(prefix_manifest)
    keys = {"artifact", "attempt_id", "lineage_sha256", "owner_profile_id", "prefix_first_month",
            "prefix_last_month", "prefix_panel_bytes", "prefix_panel_sha256", "row_count",
            "schema_version", "source_panel_sha256", "variant_count"}
    fixed = {"artifact": "PMO1_phase_B_prefix_v1_private_manifest", "owner_profile_id": OWNER,
             "prefix_first_month": "2007-09", "prefix_last_month": "2023-09", "row_count": 26055,
             "schema_version": "1.0", "source_panel_sha256": SOURCE_PANEL_SHA256, "variant_count": 135,
             "lineage_sha256": LINEAGE_SHA256}
    if not isinstance(manifest, dict) or set(manifest) != keys or any(manifest.get(k) != v for k, v in fixed.items()):
        raise PMO1PhaseBRunnerError("prefix manifest schema differs")
    _require_sha(manifest["attempt_id"], "prefix attempt")
    expected_prefix_attempt = sha256(f"PMO1B_PREFIX_V1|{SOURCE_PANEL_SHA256}|{LINEAGE_SHA256}|{V4_REQUEST_SHA256}".encode("ascii"))
    if manifest["attempt_id"] != expected_prefix_attempt:
        raise PMO1PhaseBRunnerError("prefix attempt identity differs")
    if manifest["prefix_panel_sha256"] != sha256(prefix_panel) or manifest["prefix_panel_bytes"] != len(prefix_panel):
        raise PMO1PhaseBRunnerError("prefix manifest binding differs")
    try:
        text = prefix_panel.decode("ascii")
        if "\r" in text or not text.endswith("\n"):
            raise ValueError
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(reader)
    except (UnicodeDecodeError, csv.Error, StopIteration, ValueError) as exc:
        raise PMO1PhaseBRunnerError("prefix CSV framing differs") from exc
    expected_header = ["variant_id", "month", *strategic.SOURCE_SLEEVES]
    if header != expected_header:
        raise PMO1PhaseBRunnerError("prefix CSV header differs")
    variants = strategic.CANONICAL_VARIANT_IDS
    months = strategic._calendar_months("2007-09", "2023-09")
    values = np.empty((135, 193, 6), dtype=np.float64)
    count = 0
    try:
        for variant_index, variant in enumerate(variants):
            for month_index, month in enumerate(months):
                row = next(reader)
                if len(row) != 8 or row[:2] != [variant, month]:
                    raise PMO1PhaseBRunnerError("prefix identity order differs")
                for sleeve_index, raw in enumerate(row[2:]):
                    number = float(raw)
                    if not math.isfinite(number) or number <= -1.0:
                        raise PMO1PhaseBRunnerError("prefix return differs")
                    values[variant_index, month_index, sleeve_index] = number
                count += 1
        try:
            next(reader)
            raise PMO1PhaseBRunnerError("prefix contains extra rows")
        except StopIteration:
            pass
    except (StopIteration, csv.Error, ValueError, OverflowError) as exc:
        raise PMO1PhaseBRunnerError("prefix panel schema differs") from exc
    if count != 26055:
        raise PMO1PhaseBRunnerError("prefix row count differs")
    values.setflags(write=False)
    return AdaptedPanel("authenticated_prefix", sha256(prefix_panel), variants, months,
                        strategic.POLICY_SLEEVES, values), manifest


def _month_index(panel: AdaptedPanel, month: str) -> int:
    try:
        return panel.months.index(month)
    except ValueError as exc:
        raise PMO1PhaseBRunnerError("prefix chronology differs") from exc


def _month_end(month: str) -> date:
    year, number = map(int, month.split("-"))
    next_year, next_month = (year + 1, 1) if number == 12 else (year, number + 1)
    return date(next_year, next_month, 1) - timedelta(days=1)


def kernel_inputs(panel: AdaptedPanel, variant_id: str, forecasts: Sequence[Mapping[str, object]]) -> tuple[tuple[kernel.PrehistoryInput, ...], tuple[kernel.MonthInput, ...]]:
    if panel.sleeve_order != kernel.SLEEVES or variant_id not in panel.variant_ids or len(forecasts) != 72:
        raise PMO1PhaseBRunnerError("kernel input identity differs")
    variant = panel.variant_ids.index(variant_id)
    pre_start, pre_stop = _month_index(panel, "2012-10"), _month_index(panel, "2017-09")
    hold_start, hold_stop = _month_index(panel, "2017-10"), _month_index(panel, "2023-09")
    if pre_stop - pre_start + 1 != 60 or hold_stop - hold_start + 1 != 72:
        raise PMO1PhaseBRunnerError("kernel chronology differs")
    prehistory = tuple(kernel.PrehistoryInput(_month_end(panel.months[i]), tuple(float(v) for v in panel.returns[variant, i, :])) for i in range(pre_start, pre_stop + 1))
    months = tuple(kernel.MonthInput(date.fromisoformat(str(forecasts[o]["origin"])),
                                    dict(forecasts[o]["probabilities"]), dict(forecasts[o]["statuses"]),
                                    tuple(float(v) for v in panel.returns[variant, i, :]))
                   for o, i in enumerate(range(hold_start, hold_stop + 1)))
    return prehistory, months


def input_path_sha256(anchor: Sequence[float], forecasts: Sequence[Mapping[str, object]], frontier_id: str,
                      lineage_sha256: str, midpoint: float, prehistory: Sequence[kernel.PrehistoryInput],
                      months: Sequence[kernel.MonthInput], variant_id: str) -> str:
    return sha256(canonical_bytes(input_path_preimage(
        anchor, forecasts, frontier_id, lineage_sha256, midpoint, prehistory, months, variant_id)))


def input_path_preimage(anchor: Sequence[float], forecasts: Sequence[Mapping[str, object]], frontier_id: str,
                        lineage_sha256: str, midpoint: float, prehistory: Sequence[kernel.PrehistoryInput],
                        months: Sequence[kernel.MonthInput], variant_id: str) -> Mapping[str, object]:
    return {"anchor": list(anchor), "forecast_rows": [{"origin": str(r["origin"]),
             "probabilities": dict(r["probabilities"]), "statuses": dict(r["statuses"])} for r in forecasts],
             "frontier_id": frontier_id, "lineage_sha256": lineage_sha256, "midpoint": midpoint,
             "prehistory_returns": [{"month_end": x.month_end.isoformat(), "sleeve_returns": list(x.sleeve_returns)} for x in prehistory],
             "sleeve_returns": [list(x.sleeve_returns) for x in months], "variant_id": variant_id}


def output_path_sha256(result: kernel.SimulationResult) -> str:
    value = {"comparator_targets": [list(row) for row in result.comparator_targets],
             "generator_returns": list(result.generator_returns),
             "paths": {name: _path_as_private(result.paths[name]) for name in ("N0", "N1", "N2", *kernel.CANDIDATES)}}
    return sha256(canonical_bytes(value))


def _private_failure(value: str | None) -> str | None:
    if value is None: return None
    lowered = value.lower()
    if any(word in lowered for word in ("month", "chronolog", "history", "window", "cardinality")):
        return "PATH_CHRONOLOGY_FAILURE"
    if any(word in lowered for word in ("finite", "numeric", "volatil", "covariance", "denominator")):
        return "PATH_NUMERIC_FAILURE"
    if any(word in lowered for word in ("weight", "turnover", "tracking", "overlay", "feasib", "bound", "sum")):
        return "PATH_FEASIBILITY_FAILURE"
    return "PATH_SCHEMA_FAILURE"


def _path_as_private(path: kernel.PathResult) -> Mapping[str, object]:
    value = asdict(path)
    value["failure"] = _private_failure(path.failure)
    return value


def _frontier_evidence(frontier_id: str, base: kernel.PathResult, null: kernel.PathResult,
                       variants: Sequence[kernel.VariantEvidence], lineage_document: bytes) -> kernel.FrontierEvidence:
    if not base.valid or len(base.returns) != 72:
        return kernel.FrontierEvidence(frontier_id, -1.0, 1.0, 1.0, 1.0, 1.0, (0.0,) * 24,
                                       lineage_document, tuple(variants), False)
    validation = slice(48, 72)
    base_es, null_es = kernel.expected_shortfall_5(base.returns[validation]), kernel.expected_shortfall_5(null.returns[validation])
    es_relative = 1.0 if null_es <= 1e-12 else (base_es - null_es) / null_es
    return kernel.FrontierEvidence(frontier_id,
        kernel._annualized_difference(base.returns[validation], null.returns[validation]),
        kernel._annualized_turnover(base.turnovers[validation]),
        abs(kernel.annualized_volatility(base.returns[validation]) - kernel.annualized_volatility(null.returns[validation])),
        kernel.maximum_drawdown(base.returns[validation]) - kernel.maximum_drawdown(null.returns[validation]),
        es_relative, base.active_l1[validation], lineage_document, tuple(variants), True)


def _simulation_path(result: kernel.SimulationResult, candidate: str) -> Mapping[str, object]:
    return {"comparator_targets": result.comparator_targets, "generator_returns": result.generator_returns,
            "paths": {name: _path_as_private(result.paths[name]) for name in (candidate, "N0", "N1", "N2")}}


def _frontier_as_private(item: kernel.FrontierEvidence) -> Mapping[str, object]:
    value = asdict(item)
    value.pop("lineage_document")
    value["lineage_sha256"] = LINEAGE_SHA256
    return value


def authenticated_input_path_bindings(
    panel: AdaptedPanel, forecasts: Sequence[Mapping[str, object]], lineage_sha256: str,
) -> list[Mapping[str, object]]:
    if lineage_sha256 != LINEAGE_SHA256:
        raise PMO1PhaseBRunnerError("input binding lineage differs")
    bindings = []
    for frontier_id, (anchor, midpoint) in FRONTIERS.items():
        for variant_id in panel.variant_ids:
            prehistory, months = kernel_inputs(panel, variant_id, forecasts)
            preimage = input_path_preimage(
                anchor, forecasts, frontier_id, lineage_sha256, midpoint, prehistory, months, variant_id)
            bindings.append({"frontier_id": frontier_id, "input_path_preimage": preimage,
                             "input_path_sha256": sha256(canonical_bytes(preimage)), "variant_id": variant_id})
    return bindings


def execute_research(panel: AdaptedPanel, forecasts: Sequence[Mapping[str, object]], lineage_document: bytes,
                     *, attempt_id: str = "0" * 64) -> tuple[kernel.EvaluationResult, Mapping[str, object]]:
    if sha256(lineage_document) != LINEAGE_SHA256 or tuple(panel.variant_ids) != strategic.CANONICAL_VARIANT_IDS:
        raise PMO1PhaseBRunnerError("research input identity differs")
    simulations: dict[tuple[str, str, str], kernel.SimulationResult] = {}
    hashes: dict[tuple[str, str, str], tuple[str, str]] = {}
    for candidate in kernel.CANDIDATES:
      for frontier_id, (anchor, midpoint) in FRONTIERS.items():
        for variant_id in panel.variant_ids:
            prehistory, months = kernel_inputs(panel, variant_id, forecasts)
            result = kernel.simulate_family(months, anchor, midpoint, prehistory)
            simulations[(candidate, frontier_id, variant_id)] = result
            hashes[(candidate, frontier_id, variant_id)] = (input_path_sha256(anchor, forecasts, frontier_id,
                LINEAGE_SHA256, midpoint, prehistory, months, variant_id), output_path_sha256(result))
            if candidate != kernel.CANDIDATES[0]:
                first = simulations[(kernel.CANDIDATES[0], frontier_id, variant_id)]
                if any(asdict(result.paths[control]) != asdict(first.paths[control]) for control in ("N0", "N1", "N2")):
                    raise PMO1PhaseBRunnerError("synchronized control path differs")
    evidence: dict[str, tuple[kernel.FrontierEvidence, ...]] = {}
    for candidate in kernel.CANDIDATES:
        candidate_frontiers = []
        for frontier_id in FRONTIERS:
            variants = []
            for variant_id in panel.variant_ids:
                result = simulations[(candidate, frontier_id, variant_id)]
                path, null = result.paths[candidate], result.paths["N0"]
                difference = kernel._annualized_difference(path.returns[48:], null.returns[48:]) if path.valid and len(path.returns) == 72 else -1.0
                variants.append(kernel.VariantEvidence(variant_id, difference, *hashes[(candidate, frontier_id, variant_id)]))
            base = simulations[(candidate, frontier_id, BASE_VARIANT)]
            candidate_frontiers.append(_frontier_evidence(frontier_id, base.paths[candidate], base.paths["N0"], variants, lineage_document))
        evidence[candidate] = tuple(candidate_frontiers)
    base_paths = simulations[(kernel.CANDIDATES[0], "F2_balanced_45_equity", BASE_VARIANT)].paths
    evaluation = kernel.evaluate_translation(base_paths, evidence)
    records = []
    for candidate in kernel.CANDIDATES:
        evaluation_inputs = {"frontiers": [_frontier_as_private(x) for x in evidence[candidate]],
                             "paths": {name: _path_as_private(base_paths[name]) for name in ("N0", "N1", "N2", *kernel.CANDIDATES)}}
        for frontier_id in FRONTIERS:
            for variant_id in panel.variant_ids:
                result = simulations[(candidate, frontier_id, variant_id)]
                path = result.paths[candidate]
                records.append({"candidate_id": candidate, "evaluation_inputs": evaluation_inputs,
                    "failure": _private_failure(path.failure), "frontier_id": frontier_id, "input_path_sha256": hashes[(candidate, frontier_id, variant_id)][0],
                    "output_path_sha256": hashes[(candidate, frontier_id, variant_id)][1], "reporting_metrics": path.reporting_metrics,
                    "simulation_path": _simulation_path(result, candidate), "valid": path.valid, "variant_id": variant_id})
    input_preimages = authenticated_input_path_bindings(panel, forecasts, LINEAGE_SHA256)
    ledger = {"artifact": "PMO1_phase_B_v1_private_ledger", "attempt_id": attempt_id,
              "candidate_order": list(kernel.CANDIDATES), "claims": list(kernel.CLAIMS), "forecast_rows": 288,
              "frontier_order": list(FRONTIERS), "input_path_preimages": input_preimages,
              "records": records, "schema_version": "1.0",
              "selected_candidate": evaluation.selected, "sleeve_order": list(kernel.SLEEVES),
              "variant_order": list(panel.variant_ids)}
    validate_private_ledger(
        ledger,
        authenticated_input_preimages=input_preimages,
    )
    return evaluation, ledger


def runner_attempt_id(prefix_panel_sha256: str, prefix_manifest_sha256: str, forecast_sha256: str) -> str:
    for name, value in (("prefix panel", prefix_panel_sha256), ("prefix manifest", prefix_manifest_sha256), ("forecast", forecast_sha256)):
        _require_sha(value, name)
    return sha256(
        f"PMO1B_RUNNER_V1|{prefix_panel_sha256}|{prefix_manifest_sha256}|{forecast_sha256}|"
        f"{V4_REQUEST_SHA256}|{V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256}".encode("ascii")
    )


@dataclass(frozen=True)
class RunnerLayout:
    private_root: Path
    state_root: Path
    public_root: Path

    def state(self, ordinal: str) -> Path: return self.state_root / f"pmo1-phase-b-v1.state-{ordinal}.json"
    def state_pending(self, ordinal: str) -> Path: return self.state_root / f".pmo1-phase-b-v1.state-{ordinal}.json.pending"
    @property
    def ledger_pending(self) -> Path: return self.private_root / ".private-ledger.json.pending"
    @property
    def ledger_final(self) -> Path: return self.private_root / "private-ledger.json"
    @property
    def manifest_pending(self) -> Path: return self.private_root / ".private-manifest.json.pending"
    @property
    def manifest_final(self) -> Path: return self.private_root / "private-manifest.json"
    @property
    def receipt_pending(self) -> Path: return self.public_root / ".PMO1-phase-B-v1-public-receipt-2026-08-12.json.pending"
    @property
    def receipt_final(self) -> Path: return self.public_root / "PMO1-phase-B-v1-public-receipt-2026-08-12.json"
    @property
    def failure_pending(self) -> Path: return self.public_root / ".PMO1-phase-B-v1-failure-receipt-2026-08-12.json.pending"
    @property
    def failure_final(self) -> Path: return self.public_root / "PMO1-phase-B-v1-failure-receipt-2026-08-12.json"
    def all_paths(self) -> tuple[Path, ...]:
        codes = ("000", "010", "020", "030", "040", "900")
        return tuple(self.state(x) for x in codes) + tuple(self.state_pending(x) for x in codes) + (
            self.ledger_pending, self.ledger_final, self.manifest_pending, self.manifest_final,
            self.receipt_pending, self.receipt_final, self.failure_pending, self.failure_final)


def _state(ordinal: str, attempt: str, created: str, predecessor_path: Path | None,
           predecessor: Mapping[str, object] | None, output_hashes: Mapping[str, object],
           embedded: Mapping[str, object] | None) -> Mapping[str, object]:
    return {"artifact": "PMO1_phase_B_runner_v1_state", "attempt_id": attempt, "authority": AUTHORITY,
            "created_at_utc": created, "embedded_public_artifact": embedded, "ordinal": ordinal,
            "output_hashes": dict(output_hashes), "predecessor_path": None if predecessor_path is None else str(predecessor_path),
            "predecessor_sha256": None if predecessor is None else sha256(canonical_bytes(predecessor)),
            "schema_version": "1.0", "state": STATES[ordinal]}


_OUTPUT_KEYS = {"000": {"governance_hashes", "implementation_hashes", "runtime_identity_sha256", "input_identity_hashes"},
                "010": {"private_ledger_pending_bytes", "private_ledger_pending_sha256", "private_manifest_pending_bytes", "private_manifest_pending_sha256"},
                "020": {"private_ledger_bytes", "private_ledger_sha256", "private_manifest_bytes", "private_manifest_sha256"},
                "030": {"public_receipt_pending_bytes", "public_receipt_pending_sha256"},
                "040": {"public_receipt_bytes", "public_receipt_sha256"},
                "900": {"failure_receipt_bytes", "failure_receipt_sha256"}}


def validate_state(value: Mapping[str, object], *, expected_ordinal: str, predecessor: Mapping[str, object] | None,
                   predecessor_path: Path | None = None) -> None:
    keys = {"artifact", "attempt_id", "authority", "created_at_utc", "embedded_public_artifact", "ordinal",
            "output_hashes", "predecessor_path", "predecessor_sha256", "schema_version", "state"}
    if set(value) != keys or value["artifact"] != "PMO1_phase_B_runner_v1_state" or value["ordinal"] != expected_ordinal or value["state"] != STATES[expected_ordinal]:
        raise PMO1PhaseBRunnerError("immutable state differs")
    if value["authority"] != AUTHORITY or value["schema_version"] != "1.0" or _UTC.fullmatch(str(value["created_at_utc"])) is None:
        raise PMO1PhaseBRunnerError("state authority or time differs")
    _require_sha(value["attempt_id"], "attempt")
    if not isinstance(value["output_hashes"], dict) or set(value["output_hashes"]) != _OUTPUT_KEYS[expected_ordinal]:
        raise PMO1PhaseBRunnerError("state output schema differs")
    outputs = value["output_hashes"]
    if expected_ordinal == "000":
        if outputs["governance_hashes"] != GOVERNANCE_HASHES:
            raise PMO1PhaseBRunnerError("state governance differs")
        _validate_hash_map(outputs["implementation_hashes"], exact_keys=IMPLEMENTATION_PATHS)
        _require_sha(outputs["runtime_identity_sha256"], "runtime identity")
        _validate_hash_map(outputs["input_identity_hashes"], exact_keys={
            "forecast_panel_sha256", "lineage_sha256", "prefix_manifest_sha256", "prefix_panel_sha256"})
        identities = outputs["input_identity_hashes"]
        if identities["forecast_panel_sha256"] != FORECAST_SHA256 or identities["lineage_sha256"] != LINEAGE_SHA256:
            raise PMO1PhaseBRunnerError("state fixed input identity differs")
        expected_attempt = runner_attempt_id(identities["prefix_panel_sha256"], identities["prefix_manifest_sha256"], identities["forecast_panel_sha256"])
        if value["attempt_id"] != expected_attempt: raise PMO1PhaseBRunnerError("state attempt identity differs")
    else:
        for key, item in outputs.items():
            if key.endswith("_bytes"):
                if type(item) is not int or item <= 0: raise PMO1PhaseBRunnerError("state byte count differs")
            elif key.endswith("_sha256"):
                _require_sha(item, key)
    previous = None if predecessor is None else str(predecessor["ordinal"])
    if (previous, expected_ordinal) not in LEGAL_EDGES:
        raise PMO1PhaseBRunnerError("state transition differs")
    if predecessor is None:
        if value["predecessor_path"] is not None or value["predecessor_sha256"] is not None:
            raise PMO1PhaseBRunnerError("initial predecessor differs")
    else:
        if predecessor_path is not None and value["predecessor_path"] != str(predecessor_path):
            raise PMO1PhaseBRunnerError("predecessor path differs")
        if value["predecessor_sha256"] != sha256(canonical_bytes(predecessor)) or value["attempt_id"] != predecessor["attempt_id"]:
            raise PMO1PhaseBRunnerError("predecessor binding differs")
    if (expected_ordinal in {"030", "900"}) != isinstance(value["embedded_public_artifact"], dict):
        raise PMO1PhaseBRunnerError("embedded public artifact differs")
    if expected_ordinal not in {"030", "900"} and value["embedded_public_artifact"] is not None:
        raise PMO1PhaseBRunnerError("unexpected embedded artifact")
    if predecessor is not None and expected_ordinal == "020":
        expected = {key.replace("_pending", ""): item for key, item in predecessor["output_hashes"].items()}
        if outputs != expected: raise PMO1PhaseBRunnerError("private state cross-hash differs")
    if predecessor is not None and expected_ordinal == "030":
        receipt = value["embedded_public_artifact"]; validate_public_artifact(receipt, failure=False)
        if (receipt["private_ledger_sha256"] != predecessor["output_hashes"]["private_ledger_sha256"]
                or receipt["private_manifest_sha256"] != predecessor["output_hashes"]["private_manifest_sha256"]):
            raise PMO1PhaseBRunnerError("receipt private cross-hash differs")
    if predecessor is not None and expected_ordinal == "040":
        prior = predecessor["output_hashes"]
        if outputs != {"public_receipt_bytes": prior["public_receipt_pending_bytes"],
                       "public_receipt_sha256": prior["public_receipt_pending_sha256"]}:
            raise PMO1PhaseBRunnerError("public state cross-hash differs")
    if expected_ordinal == "900":
        receipt = value["embedded_public_artifact"]; validate_public_artifact(receipt, failure=True)
        expected_message = sha256(f"{receipt['error_class']}:{receipt['failed_stage']}".encode("ascii"))
        if receipt["error_message_sha256"] != expected_message: raise PMO1PhaseBRunnerError("failure message binding differs")


def _validate_hash_map(value: object, *, exact_keys: set[str] | None = None) -> Mapping[str, str]:
    if not isinstance(value, dict) or (exact_keys is not None and set(value) != exact_keys):
        raise PMO1PhaseBRunnerError("hash map schema differs")
    for key, item in value.items():
        if not isinstance(key, str): raise PMO1PhaseBRunnerError("hash map key differs")
        _require_sha(item, key)
    return value


def validate_private_ledger(
    value: Mapping[str, object], *,
    authenticated_input_preimages: Sequence[Mapping[str, object]] | None = None,
    committed_ledger: bool = False,
) -> None:
    if committed_ledger == (authenticated_input_preimages is not None):
        raise PMO1PhaseBRunnerError("exactly one path-binding authority is required")
    keys = {"artifact", "attempt_id", "candidate_order", "claims", "forecast_rows", "frontier_order",
            "input_path_preimages", "records", "schema_version", "selected_candidate", "sleeve_order", "variant_order"}
    if not isinstance(value, dict) or set(value) != keys or value["artifact"] != "PMO1_phase_B_v1_private_ledger" or value["schema_version"] != "1.0":
        raise PMO1PhaseBRunnerError("private ledger schema differs")
    _require_sha(value["attempt_id"], "attempt")
    if tuple(value["candidate_order"]) != kernel.CANDIDATES or tuple(value["claims"]) != kernel.CLAIMS or value["forecast_rows"] != 288:
        raise PMO1PhaseBRunnerError("private ledger identities differ")
    if tuple(value["frontier_order"]) != tuple(FRONTIERS) or tuple(value["variant_order"]) != strategic.CANONICAL_VARIANT_IDS or tuple(value["sleeve_order"]) != kernel.SLEEVES:
        raise PMO1PhaseBRunnerError("private ledger ordered families differ")
    if value["selected_candidate"] not in {*kernel.CANDIDATES, "N0"} or not isinstance(value["records"], list) or len(value["records"]) != 2700:
        raise PMO1PhaseBRunnerError("private ledger cardinality differs")
    preimage_keys = {"frontier_id", "input_path_preimage", "input_path_sha256", "variant_id"}
    expected_cells = tuple((frontier, variant) for frontier in FRONTIERS for variant in strategic.CANONICAL_VARIANT_IDS)
    table = value["input_path_preimages"]
    if type(table) is not list or len(table) != 675:
        raise PMO1PhaseBRunnerError("input preimage table cardinality differs")
    recomputed_input_hashes: dict[tuple[str, str], str] = {}
    for entry, identity in zip(table, expected_cells):
        if not isinstance(entry, dict) or set(entry) != preimage_keys or (entry["frontier_id"], entry["variant_id"]) != identity:
            raise PMO1PhaseBRunnerError("input preimage table schema or order differs")
        _validate_input_path_preimage(entry["input_path_preimage"], frontier_id=identity[0], variant_id=identity[1])
        recomputed = sha256(canonical_bytes(entry["input_path_preimage"]))
        if entry["input_path_sha256"] != recomputed:
            raise PMO1PhaseBRunnerError("input preimage table hash differs")
        recomputed_input_hashes[identity] = recomputed
    if authenticated_input_preimages is not None and canonical_bytes(list(table)) != canonical_bytes(list(authenticated_input_preimages)):
        raise PMO1PhaseBRunnerError("authenticated canonical input preimage table differs")
    record_keys = {"candidate_id", "frontier_id", "variant_id", "valid", "failure", "simulation_path",
                   "evaluation_inputs", "reporting_metrics", "input_path_sha256", "output_path_sha256"}
    expected = ((candidate, frontier, variant) for candidate in kernel.CANDIDATES for frontier in FRONTIERS for variant in strategic.CANONICAL_VARIANT_IDS)
    evaluation_by_candidate: dict[str, bytes] = {}
    controls_by_cell: dict[tuple[str, str], bytes] = {}
    path_hashes_by_cell: dict[tuple[str, str], tuple[str, str]] = {}
    evaluation_paths_raw: bytes | None = None
    evidence_hashes: dict[tuple[str, str, str], tuple[str, str]] = {}
    evidence_differences: dict[tuple[str, str, str], float] = {}
    frontier_by_candidate: dict[tuple[str, str], Mapping[str, object]] = {}
    records_by_cell: dict[tuple[str, str], dict[str, Mapping[str, object]]] = {}
    for record, identity in zip(value["records"], expected):
        if not isinstance(record, dict) or set(record) != record_keys or (record["candidate_id"], record["frontier_id"], record["variant_id"]) != identity:
            raise PMO1PhaseBRunnerError("private record order or schema differs")
        if (type(record["valid"]) is not bool
                or (record["valid"] and record["failure"] is not None)
                or (not record["valid"] and record["failure"] not in PRIVATE_PATH_FAILURES)):
            raise PMO1PhaseBRunnerError("private record validity differs")
        _require_sha(record["input_path_sha256"], "input path")
        _require_sha(record["output_path_sha256"], "output path")
        if not isinstance(record["simulation_path"], dict) or set(record["simulation_path"]) != {"comparator_targets", "generator_returns", "paths"}:
            raise PMO1PhaseBRunnerError("simulation path schema differs")
        if set(record["simulation_path"]["paths"]) != {record["candidate_id"], "N0", "N1", "N2"}:
            raise PMO1PhaseBRunnerError("simulation path family differs")
        simulation = record["simulation_path"]
        if len(simulation["generator_returns"]) != 72 or len(simulation["comparator_targets"]) != 72:
            raise PMO1PhaseBRunnerError("simulation path chronology differs")
        _require_finite_vector(simulation["generator_returns"], 72, "generator returns")
        for target in simulation["comparator_targets"]: _require_weight_vector(target, "comparator target")
        for path_id, path in simulation["paths"].items(): _validate_private_path(path, expected_candidate=path_id)
        candidate_path = simulation["paths"][record["candidate_id"]]
        if (record["valid"] != candidate_path["valid"] or record["failure"] != candidate_path["failure"]
                or record["reporting_metrics"] != candidate_path["reporting_metrics"]):
            raise PMO1PhaseBRunnerError("private record candidate cross-equality differs")
        control_raw = canonical_bytes({"comparator_targets": simulation["comparator_targets"],
            "generator_returns": simulation["generator_returns"],
            "paths": {key: simulation["paths"][key] for key in ("N0", "N1", "N2")}})
        control_key = (record["frontier_id"], record["variant_id"])
        if control_key in controls_by_cell and controls_by_cell[control_key] != control_raw:
            raise PMO1PhaseBRunnerError("synchronized private controls differ")
        controls_by_cell[control_key] = control_raw
        records_by_cell.setdefault(control_key, {})[record["candidate_id"]] = record
        observed_hashes = (record["input_path_sha256"], record["output_path_sha256"])
        prior_hashes = path_hashes_by_cell.setdefault(control_key, observed_hashes)
        if prior_hashes != observed_hashes:
            raise PMO1PhaseBRunnerError("synchronized cell path hashes differ")
        if not isinstance(record["evaluation_inputs"], dict) or set(record["evaluation_inputs"]) != {"frontiers", "paths"}:
            raise PMO1PhaseBRunnerError("evaluation inputs schema differs")
        evaluation_inputs = record["evaluation_inputs"]
        if len(evaluation_inputs["frontiers"]) != 5 or set(evaluation_inputs["paths"]) != {"N0", "N1", "N2", *kernel.CANDIDATES}:
            raise PMO1PhaseBRunnerError("evaluation input family differs")
        evaluation_raw = canonical_bytes(evaluation_inputs)
        prior_evaluation = evaluation_by_candidate.setdefault(record["candidate_id"], evaluation_raw)
        if prior_evaluation != evaluation_raw:
            raise PMO1PhaseBRunnerError("candidate evaluation inputs differ across records")
        observed_evaluation_paths = canonical_bytes(evaluation_inputs["paths"])
        if evaluation_paths_raw is None: evaluation_paths_raw = observed_evaluation_paths
        elif evaluation_paths_raw != observed_evaluation_paths:
            raise PMO1PhaseBRunnerError("evaluation base paths differ across candidates")
    for candidate_index, candidate in enumerate(kernel.CANDIDATES):
        sample = value["records"][candidate_index * 675]["evaluation_inputs"]
        for path_id, path in sample["paths"].items(): _validate_private_path(path, expected_candidate=path_id)
        for frontier, expected_frontier in zip(sample["frontiers"], FRONTIERS):
            _validate_frontier_evidence(frontier, expected_frontier=expected_frontier)
            frontier_by_candidate[(candidate, expected_frontier)] = frontier
            for variant, expected_variant in zip(frontier["variants"], strategic.CANONICAL_VARIANT_IDS):
                evidence_hashes[(candidate, expected_frontier, expected_variant)] = (
                    variant["input_path_sha256"], variant["output_path_sha256"])
                evidence_differences[(candidate, expected_frontier, expected_variant)] = float(
                    variant["validation_log_growth_difference"])
    for record in value["records"]:
        expected_hashes = evidence_hashes[(record["candidate_id"], record["frontier_id"], record["variant_id"])]
        if (record["input_path_sha256"], record["output_path_sha256"]) != expected_hashes:
            raise PMO1PhaseBRunnerError("record and transport path hashes differ")
        if record["input_path_sha256"] != recomputed_input_hashes[(record["frontier_id"], record["variant_id"])]:
            raise PMO1PhaseBRunnerError("record input hash differs from authenticated canonical preimage")
        candidate_path = _path_from_private(record["simulation_path"]["paths"][record["candidate_id"]])
        null_path = _path_from_private(record["simulation_path"]["paths"]["N0"])
        expected_difference = (kernel._annualized_difference(candidate_path.returns[48:], null_path.returns[48:])
                               if candidate_path.valid and len(candidate_path.returns) == 72 else -1.0)
        if evidence_differences[(record["candidate_id"], record["frontier_id"], record["variant_id"])] != expected_difference:
            raise PMO1PhaseBRunnerError("variant evidence and simulation difference differ")
        if record["frontier_id"] == "F2_balanced_45_equity" and record["variant_id"] == BASE_VARIANT:
            simulation_paths = record["simulation_path"]["paths"]
            evaluation_paths = record["evaluation_inputs"]["paths"]
            if any(simulation_paths[path_id] != evaluation_paths[path_id] for path_id in simulation_paths):
                raise PMO1PhaseBRunnerError("F2 base evaluation path differs")
        if record["variant_id"] == BASE_VARIANT:
            frontier = frontier_by_candidate[(record["candidate_id"], record["frontier_id"])]
            expected_frontier = _frontier_evidence(record["frontier_id"], candidate_path, null_path, (), b"")
            expected_summary = {
                "active_l1": tuple(expected_frontier.active_l1),
                "drawdown_worsening": expected_frontier.drawdown_worsening,
                "es_relative_worsening": expected_frontier.es_relative_worsening,
                "monthly_feasibility_passed": expected_frontier.monthly_feasibility_passed,
                "validation_log_growth_difference": expected_frontier.validation_log_growth_difference,
                "validation_turnover": expected_frontier.validation_turnover,
                "volatility_mismatch": expected_frontier.volatility_mismatch,
            }
            observed_summary = dict(frontier)
            observed_summary["active_l1"] = tuple(frontier["active_l1"])
            if any(observed_summary[key] != expected for key, expected in expected_summary.items()):
                raise PMO1PhaseBRunnerError("frontier evidence and base simulation differ")
    for cell, candidate_records in records_by_cell.items():
        if set(candidate_records) != set(kernel.CANDIDATES):
            raise PMO1PhaseBRunnerError("cell candidate family differs")
        first = candidate_records[kernel.CANDIDATES[0]]["simulation_path"]
        complete_paths = {name: first["paths"][name] for name in ("N0", "N1", "N2")}
        complete_paths.update({candidate: candidate_records[candidate]["simulation_path"]["paths"][candidate]
                               for candidate in kernel.CANDIDATES})
        recomputed_output = sha256(canonical_bytes({
            "comparator_targets": first["comparator_targets"],
            "generator_returns": first["generator_returns"],
            "paths": complete_paths,
        }))
        if any(record["output_path_sha256"] != recomputed_output for record in candidate_records.values()):
            raise PMO1PhaseBRunnerError("record output hash differs from assembled canonical path")


def _require_finite_vector(value: object, length: int, name: str, *, minimum: float | None = None) -> None:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise PMO1PhaseBRunnerError(f"{name} cardinality differs")
    for item in value:
        if type(item) not in (int, float) or not math.isfinite(item) or (minimum is not None and item < minimum):
            raise PMO1PhaseBRunnerError(f"{name} numeric differs")


def _require_weight_vector(value: object, name: str) -> None:
    _require_finite_vector(value, 6, name, minimum=0.0)
    if any(item > 1.0 for item in value) or abs(math.fsum(value) - 1.0) > 1e-12:
        raise PMO1PhaseBRunnerError(f"{name} weights differ")


def _validate_input_path_preimage(value: object, *, frontier_id: str, variant_id: str) -> None:
    keys = {"anchor", "forecast_rows", "frontier_id", "lineage_sha256", "midpoint",
            "prehistory_returns", "sleeve_returns", "variant_id"}
    if not isinstance(value, dict) or set(value) != keys or value["frontier_id"] != frontier_id or value["variant_id"] != variant_id:
        raise PMO1PhaseBRunnerError("input path preimage schema or identity differs")
    anchor, midpoint = FRONTIERS[frontier_id]
    if (type(value["anchor"]) is not list or tuple(value["anchor"]) != anchor
            or type(value["midpoint"]) not in (int, float) or not math.isfinite(value["midpoint"])
            or value["midpoint"] != midpoint or value["lineage_sha256"] != LINEAGE_SHA256):
        raise PMO1PhaseBRunnerError("input path preimage fixed binding differs")
    forecasts = value["forecast_rows"]
    if not isinstance(forecasts, list) or len(forecasts) != 72:
        raise PMO1PhaseBRunnerError("input path forecast cardinality differs")
    for row, (_fold, expected_origin) in zip(forecasts, phase_a.OUTER_ORIGINS):
        if not isinstance(row, dict) or set(row) != {"origin", "probabilities", "statuses"} or row["origin"] != expected_origin:
            raise PMO1PhaseBRunnerError("input path forecast schema or chronology differs")
        if (type(row["probabilities"]) is not dict or type(row["statuses"]) is not dict
                or set(row["probabilities"]) != set(kernel.CLAIMS) or set(row["statuses"]) != set(kernel.CLAIMS)):
            raise PMO1PhaseBRunnerError("input path forecast claims differ")
        for claim in kernel.CLAIMS:
            status, probability = row["statuses"][claim], row["probabilities"][claim]
            if status == "PROBABILITY": _finite_probability(probability)
            elif status not in kernel.ALLOWED_STATUSES - {"PROBABILITY"} or probability is not None:
                raise PMO1PhaseBRunnerError("input path forecast status differs")
    prehistory = value["prehistory_returns"]
    if not isinstance(prehistory, list) or len(prehistory) != 60:
        raise PMO1PhaseBRunnerError("input path prehistory cardinality differs")
    expected_prehistory = strategic._calendar_months("2012-10", "2017-09")
    for row, expected_month in zip(prehistory, expected_prehistory):
        if not isinstance(row, dict) or set(row) != {"month_end", "sleeve_returns"} or row["month_end"] != _month_end(expected_month).isoformat():
            raise PMO1PhaseBRunnerError("input path prehistory schema or chronology differs")
        if type(row["sleeve_returns"]) is not list:
            raise PMO1PhaseBRunnerError("input path prehistory return type differs")
        _require_finite_vector(row["sleeve_returns"], 6, "input prehistory returns")
    returns = value["sleeve_returns"]
    if not isinstance(returns, list) or len(returns) != 72:
        raise PMO1PhaseBRunnerError("input path holding return cardinality differs")
    for row in returns:
        if type(row) is not list:
            raise PMO1PhaseBRunnerError("input path holding return type differs")
        _require_finite_vector(row, 6, "input holding returns")


def _validate_variant_evidence(value: object, *, expected_variant: str) -> None:
    keys = {"variant_id", "validation_log_growth_difference", "input_path_sha256", "output_path_sha256"}
    if not isinstance(value, dict) or set(value) != keys or value["variant_id"] != expected_variant:
        raise PMO1PhaseBRunnerError("variant evidence schema or identity differs")
    difference = value["validation_log_growth_difference"]
    if type(difference) not in (int, float) or not math.isfinite(difference):
        raise PMO1PhaseBRunnerError("variant evidence numeric differs")
    _require_sha(value["input_path_sha256"], "variant input path")
    _require_sha(value["output_path_sha256"], "variant output path")


def _validate_frontier_evidence(value: object, *, expected_frontier: str) -> None:
    keys = {"frontier_id", "validation_log_growth_difference", "validation_turnover", "volatility_mismatch",
            "drawdown_worsening", "es_relative_worsening", "active_l1", "lineage_sha256", "variants",
            "monthly_feasibility_passed"}
    if not isinstance(value, dict) or set(value) != keys or value["frontier_id"] != expected_frontier or value["lineage_sha256"] != LINEAGE_SHA256 or type(value["monthly_feasibility_passed"]) is not bool:
        raise PMO1PhaseBRunnerError("frontier evidence schema differs")
    if not isinstance(value["variants"], (list, tuple)) or len(value["variants"]) != 135:
        raise PMO1PhaseBRunnerError("frontier evidence cardinality differs")
    _require_finite_vector(value["active_l1"], 24, "frontier active L1", minimum=0.0)
    for numeric in ("validation_log_growth_difference", "validation_turnover", "volatility_mismatch", "drawdown_worsening", "es_relative_worsening"):
        if type(value[numeric]) not in (int, float) or not math.isfinite(value[numeric]):
            raise PMO1PhaseBRunnerError("frontier numeric differs")
    for variant, expected_variant in zip(value["variants"], strategic.CANONICAL_VARIANT_IDS):
        _validate_variant_evidence(variant, expected_variant=expected_variant)


def _validate_metric_map(value: object) -> None:
    metric_keys = {"annualized_arithmetic_return", "annualized_geometric_return"}
    primary_keys = metric_keys | {"annualized_volatility", "maximum_drawdown", "expected_shortfall_5", "annualized_turnover"}
    series = {"primary", "zero_cost", "cost_1_5x", "cost_2x", "fx_plus_3bps", "provisional_dutch_tax"}
    if (not isinstance(value, dict) or set(value) != series or not isinstance(value["primary"], dict)
            or set(value["primary"]) != primary_keys or any(
                not isinstance(value[key], dict) or set(value[key]) != metric_keys for key in series - {"primary"})):
        raise PMO1PhaseBRunnerError("reporting metrics schema differs")
    for metrics in value.values():
        if any(type(item) not in (int, float) or not math.isfinite(item) for item in metrics.values()):
            raise PMO1PhaseBRunnerError("reporting metrics numeric differs")


def _validate_private_path(value: object, *, expected_candidate: str | None = None) -> None:
    keys = set(kernel.PathResult.__dataclass_fields__)
    if not isinstance(value, dict) or set(value) != keys or type(value["valid"]) is not bool:
        raise PMO1PhaseBRunnerError("private path schema differs")
    if expected_candidate is not None and value["candidate_id"] != expected_candidate:
        raise PMO1PhaseBRunnerError("private path candidate identity differs")
    if value["candidate_id"] not in {"N0", "N1", "N2", *kernel.CANDIDATES}:
        raise PMO1PhaseBRunnerError("private path candidate enum differs")
    valid = value["valid"]
    if valid and value["failure"] is not None:
        raise PMO1PhaseBRunnerError("valid private path has failure")
    if not valid and value["failure"] not in PRIVATE_PATH_FAILURES:
        raise PMO1PhaseBRunnerError("invalid private path failure differs")
    arrays = ("returns", "turnovers", "costs", "active_l1", "targets", "zero_cost_returns",
              "cost_1_5x_returns", "cost_2x_returns", "fx_sensitivity_returns", "tax_sensitivity_returns")
    if any(not isinstance(value[key], (list, tuple)) for key in arrays):
        raise PMO1PhaseBRunnerError("private path array schema differs")
    lengths = {len(value[key]) for key in arrays}
    if len(lengths) != 1:
        raise PMO1PhaseBRunnerError("private path chronology differs")
    observed_length = next(iter(lengths))
    if (valid and observed_length != 72) or (not valid and not 0 <= observed_length < 72):
        raise PMO1PhaseBRunnerError("private path valid chronology differs")
    def finite_tree(item: object) -> bool:
        if isinstance(item, (list, tuple)): return all(finite_tree(child) for child in item)
        return type(item) in (int, float) and math.isfinite(item)
    if any(not finite_tree(value[key]) for key in arrays): raise PMO1PhaseBRunnerError("private path nonfinite")
    for target in value["targets"]: _require_weight_vector(target, "private target")
    _require_finite_vector(value["active_l1"], observed_length, "private active L1", minimum=0.0)
    _require_finite_vector(value["turnovers"], observed_length, "private turnover", minimum=0.0)
    _require_finite_vector(value["costs"], observed_length, "private costs", minimum=0.0)
    for returns_key in ("returns", "zero_cost_returns", "cost_1_5x_returns", "cost_2x_returns", "fx_sensitivity_returns", "tax_sensitivity_returns"):
        _require_finite_vector(value[returns_key], observed_length, returns_key)
        if any(item <= -1.0 for item in value[returns_key]): raise PMO1PhaseBRunnerError("private return bound differs")
    if valid:
        if not isinstance(value["cost_drag"], dict) or set(value["cost_drag"]) != {"cumulative_cost_fraction", "terminal_wealth_cost_drag", "annualized_geometric_cost_drag"}:
            raise PMO1PhaseBRunnerError("cost drag schema differs")
        if any(type(item) not in (int, float) or not math.isfinite(item) for item in value["cost_drag"].values()):
            raise PMO1PhaseBRunnerError("cost drag numeric differs")
        _validate_metric_map(value["reporting_metrics"])
    elif value["cost_drag"] is not None or value["reporting_metrics"] is not None:
        raise PMO1PhaseBRunnerError("invalid path metrics differ")


def validate_private_manifest(value: Mapping[str, object], ledger_raw: bytes | None = None) -> None:
    keys = {"artifact", "attempt_id", "forecast_panel_sha256", "governance_hashes", "implementation_hashes",
            "lineage_sha256", "owner_profile_id", "prefix_manifest_sha256", "prefix_panel_sha256",
            "input_path_preimages_sha256", "private_ledger_bytes", "private_ledger_sha256", "record_count",
            "runtime_identity", "schema_version"}
    if not isinstance(value, dict) or set(value) != keys or value["artifact"] != "PMO1_phase_B_v1_private_manifest" or value["owner_profile_id"] != OWNER or value["schema_version"] != "1.0" or value["record_count"] != 2700:
        raise PMO1PhaseBRunnerError("private manifest schema differs")
    _require_sha(value["attempt_id"], "attempt")
    if value["governance_hashes"] != GOVERNANCE_HASHES or value["lineage_sha256"] != LINEAGE_SHA256:
        raise PMO1PhaseBRunnerError("private manifest governance differs")
    _validate_hash_map(value["implementation_hashes"], exact_keys=IMPLEMENTATION_PATHS)
    for key in ("forecast_panel_sha256", "prefix_manifest_sha256", "prefix_panel_sha256",
                "input_path_preimages_sha256", "private_ledger_sha256"):
        _require_sha(value[key], key)
    if type(value["private_ledger_bytes"]) is not int or value["private_ledger_bytes"] <= 0 or value["runtime_identity"] != RUNTIME_IDENTITY:
        raise PMO1PhaseBRunnerError("private manifest nested schema differs")
    if ledger_raw is not None:
        ledger = parse_canonical(ledger_raw)
        preimages = ledger.get("input_path_preimages") if isinstance(ledger, dict) else None
        if (not isinstance(ledger, dict) or type(preimages) is not list or len(preimages) != 675
                or value["private_ledger_bytes"] != len(ledger_raw)
                or value["private_ledger_sha256"] != sha256(ledger_raw)
                or value["input_path_preimages_sha256"] != sha256(canonical_bytes(preimages))):
            raise PMO1PhaseBRunnerError("private manifest ledger binding differs")


def candidate_dispositions(evaluation: kernel.EvaluationResult, ledger: Mapping[str, object]) -> Mapping[str, str]:
    records = ledger["records"]
    result = {}
    for candidate in kernel.CANDIDATES:
        candidate_records = [r for r in records if r["candidate_id"] == candidate]
        if not all(r["valid"] for r in candidate_records): disposition = "INVALID"
        elif not evaluation.training_passed[candidate]: disposition = "TRAINING_FAIL"
        elif not evaluation.holm_rejected[candidate]: disposition = "HOLM_FAIL"
        elif not _pretransport_pass(candidate_records[0]["evaluation_inputs"]["paths"], candidate): disposition = "VALIDATION_FAIL"
        elif not evaluation.validation_passed[candidate]: disposition = "TRANSPORT_FAIL"
        elif evaluation.selected == candidate: disposition = "SELECTED"
        else: disposition = "PASS_NOT_SELECTED"
        result[candidate] = disposition
    return result


def _path_from_private(value: Mapping[str, object]) -> kernel.PathResult:
    expected = {field for field in kernel.PathResult.__dataclass_fields__}
    if not isinstance(value, dict) or set(value) != expected:
        raise PMO1PhaseBRunnerError("private path result schema differs")
    return kernel.PathResult(**value)


def _pretransport_pass(paths: Mapping[str, object], candidate: str) -> bool:
    path, null = _path_from_private(paths[candidate]), _path_from_private(paths["N0"])
    if not path.valid or len(path.returns) != 72 or len(path.turnovers) != 72 or len(path.active_l1) != 72:
        return False
    validation = slice(48, 72)
    try:
        null_es = kernel.expected_shortfall_5(null.returns[validation])
        if null_es <= 1e-12: return False
        return bool(
            kernel._annualized_difference(path.returns[validation], null.returns[validation]) > 0.0
            and kernel._annualized_difference(path.returns[48:60], null.returns[48:60]) >= 0.0
            and kernel._annualized_difference(path.returns[60:72], null.returns[60:72]) >= 0.0
            and kernel._annualized_turnover(path.turnovers[validation]) <= 0.25
            and abs(kernel.annualized_volatility(path.returns[validation]) - kernel.annualized_volatility(null.returns[validation])) <= 0.005
            and kernel.maximum_drawdown(path.returns[validation]) - kernel.maximum_drawdown(null.returns[validation]) <= 0.03
            and (kernel.expected_shortfall_5(path.returns[validation]) - null_es) / null_es <= 0.10
            and kernel.informative_transport(path.active_l1[validation]))
    except kernel.PMO1PhaseBError:
        return False


def _stored_transport_gate(frontiers: Sequence[Mapping[str, object]]) -> bool:
    if len(frontiers) != 5 or tuple(item.get("frontier_id") for item in frontiers) != tuple(FRONTIERS):
        raise PMO1PhaseBRunnerError("stored frontier family differs")
    for item in frontiers:
        if item.get("lineage_sha256") != LINEAGE_SHA256 or len(item.get("variants", ())) != 135:
            raise PMO1PhaseBRunnerError("stored frontier binding differs")
        variants = item["variants"]
        if tuple(v.get("variant_id") for v in variants) != strategic.CANONICAL_VARIANT_IDS:
            raise PMO1PhaseBRunnerError("stored variant order differs")
        active = item.get("active_l1")
        informative = kernel.informative_transport(active)
        if item["frontier_id"] == "F2_balanced_45_equity" and not informative: return False
        if not informative: continue
        try:
            passed = (item.get("monthly_feasibility_passed") is True
                and float(item["validation_log_growth_difference"]) >= -0.005
                and float(item["validation_turnover"]) <= 0.25
                and float(item["volatility_mismatch"]) <= 0.005
                and float(item["drawdown_worsening"]) <= 0.03
                and float(item["es_relative_worsening"]) <= 0.10
                and kernel.nearest_rank_10(tuple(float(v["validation_log_growth_difference"]) for v in variants)) >= -0.010)
        except (KeyError, TypeError, ValueError, kernel.PMO1PhaseBError) as exc:
            raise PMO1PhaseBRunnerError("stored transport evidence differs") from exc
        if not passed: return False
    return True


def _evaluation_from_ledger(ledger: Mapping[str, object]) -> kernel.EvaluationResult:
    validate_private_ledger(ledger, committed_ledger=True)
    first = {candidate: next(record for record in ledger["records"] if record["candidate_id"] == candidate)
             for candidate in kernel.CANDIDATES}
    paths = {name: _path_from_private(first[kernel.CANDIDATES[0]]["evaluation_inputs"]["paths"][name])
             for name in ("N0", "N1", "N2", *kernel.CANDIDATES)}
    raw_p: dict[str, float] = {}
    training: dict[str, bool] = {}
    validation_difference: dict[str, float | None] = {}
    pre_holm: dict[str, bool] = {}
    n0, n1, n2 = paths["N0"], paths["N1"], paths["N2"]
    for candidate in kernel.CANDIDATES:
        path = paths[candidate]
        trained = False
        difference = None
        try:
            if path.valid and len(path.returns) == len(path.turnovers) == len(path.active_l1) == 72:
                trained = (kernel._annualized_difference(path.returns[:48], n0.returns[:48]) > 0.0
                    and kernel._annualized_difference(path.returns[:48], n1.returns[:48]) >= -0.005
                    and kernel._annualized_difference(path.returns[:48], n2.returns[:48]) >= -0.005
                    and kernel._annualized_turnover(path.turnovers[:48]) <= 0.25
                    and abs(kernel.annualized_volatility(path.returns[:48]) - kernel.annualized_volatility(n0.returns[:48])) <= 0.005
                    and kernel.maximum_drawdown(path.returns[:48]) - kernel.maximum_drawdown(n0.returns[:48]) <= 0.03)
            if trained:
                raw_p[candidate] = max(kernel.bootstrap_p_value(kernel._log_differentials(path.returns[48:], comparator.returns[48:]), candidate, comparator_id)
                                       for comparator_id, comparator in (("N0", n0), ("N1", n1), ("N2", n2)))
                difference = kernel._annualized_difference(path.returns[48:], n0.returns[48:])
            else: raw_p[candidate] = 1.0
        except kernel.PMO1PhaseBError:
            trained, raw_p[candidate] = False, 1.0
        training[candidate], validation_difference[candidate] = trained, difference
        pre_holm[candidate] = trained and _pretransport_pass(first[candidate]["evaluation_inputs"]["paths"], candidate)
    rejected = kernel.holm(raw_p)
    validation = {candidate: bool(rejected[candidate] and pre_holm[candidate]
                  and _stored_transport_gate(first[candidate]["evaluation_inputs"]["frontiers"])) for candidate in kernel.CANDIDATES}
    passing = [candidate for candidate in kernel.CANDIDATES if validation[candidate]]
    selected = "N0" if not passing else sorted(passing, key=lambda c: (-float(validation_difference[c]),
        kernel._annualized_turnover(paths[c].turnovers[48:]), kernel.CANDIDATES.index(c)))[0]
    if selected != ledger["selected_candidate"]: raise PMO1PhaseBRunnerError("ledger selection differs")
    return kernel.EvaluationResult(raw_p, rejected, training, validation, validation_difference, selected)


_SUCCESS_KEYS = {"active_weight", "artifact", "attempt_id", "authority", "candidate_dispositions", "counts",
                 "governance_hashes", "holm_rejected", "implementation_hashes", "input_hashes", "private_manifest_sha256",
                 "private_ledger_sha256", "raw_p", "schema_version", "selected_candidate", "status"}
_FAILURE_KEYS = {"active_weight", "artifact", "attempt_id", "authority", "error_class", "error_message_sha256",
                 "failed_stage", "governance_hashes", "schema_version", "status"}


def validate_public_artifact(value: Mapping[str, object], *, failure: bool) -> None:
    if not isinstance(value, dict) or set(value) != (_FAILURE_KEYS if failure else _SUCCESS_KEYS):
        raise PMO1PhaseBRunnerError("public artifact allowlist differs")
    if value["authority"] != AUTHORITY or value["active_weight"] != 0 or value["schema_version"] != "1.0":
        raise PMO1PhaseBRunnerError("public authority differs")
    _require_sha(value["attempt_id"], "attempt")
    if value["governance_hashes"] != GOVERNANCE_HASHES:
        raise PMO1PhaseBRunnerError("public governance differs")
    if failure:
        if value["artifact"] != "PMO1_phase_B_v1_failure_receipt" or value["status"] != "failed" or value["failed_stage"] not in FAILURE_STAGES or value["error_class"] not in ERROR_CLASSES:
            raise PMO1PhaseBRunnerError("failure enum differs")
        _require_sha(value["error_message_sha256"], "error message")
        return
    if value["artifact"] != "PMO1_phase_B_v1_public_receipt" or value["status"] != "completed_pending_terminal_review":
        raise PMO1PhaseBRunnerError("success identity differs")
    candidates = set(kernel.CANDIDATES)
    if set(value["candidate_dispositions"]) != candidates or set(value["candidate_dispositions"].values()) - DISPOSITIONS:
        raise PMO1PhaseBRunnerError("candidate dispositions differ")
    if set(value["raw_p"]) != candidates or any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= 1 for x in value["raw_p"].values()):
        raise PMO1PhaseBRunnerError("raw p differs")
    if set(value["holm_rejected"]) != candidates or any(type(x) is not bool for x in value["holm_rejected"].values()):
        raise PMO1PhaseBRunnerError("Holm schema differs")
    expected_counts = {"candidates": 4, "frontiers": 5, "variants": 135, "records": 2700,
                       "forecast_rows": 288, "phase_B_origins": 72, "prefix_rows": 26055,
                       "selected_count": 0 if value["selected_candidate"] == "N0" else 1}
    if value["counts"] != expected_counts or any(type(item) is not int for item in value["counts"].values()) or value["selected_candidate"] not in {*kernel.CANDIDATES, "N0"}:
        raise PMO1PhaseBRunnerError("public counts differ")
    selected_dispositions = [candidate for candidate, disposition in value["candidate_dispositions"].items() if disposition == "SELECTED"]
    if selected_dispositions != ([] if value["selected_candidate"] == "N0" else [value["selected_candidate"]]):
        raise PMO1PhaseBRunnerError("public selection disposition differs")
    _validate_hash_map(value["implementation_hashes"], exact_keys=IMPLEMENTATION_PATHS)
    _validate_hash_map(value["input_hashes"], exact_keys={"forecast_panel_sha256", "lineage_sha256", "prefix_manifest_sha256", "prefix_panel_sha256"})
    inputs = value["input_hashes"]
    if inputs["forecast_panel_sha256"] != FORECAST_SHA256 or inputs["lineage_sha256"] != LINEAGE_SHA256:
        raise PMO1PhaseBRunnerError("public fixed input differs")
    if value["attempt_id"] != runner_attempt_id(inputs["prefix_panel_sha256"], inputs["prefix_manifest_sha256"], inputs["forecast_panel_sha256"]):
        raise PMO1PhaseBRunnerError("public attempt binding differs")
    _require_sha(value["private_manifest_sha256"], "private manifest")
    _require_sha(value["private_ledger_sha256"], "private ledger")
    canonical_bytes(value)


def _success_receipt(attempt: str, evaluation: kernel.EvaluationResult, ledger: Mapping[str, object],
                     implementation_hashes: Mapping[str, str], input_hashes: Mapping[str, str],
                     ledger_sha: str, manifest_sha: str) -> Mapping[str, object]:
    value = {"active_weight": 0, "artifact": "PMO1_phase_B_v1_public_receipt", "attempt_id": attempt,
             "authority": AUTHORITY, "candidate_dispositions": candidate_dispositions(evaluation, ledger),
             "counts": {"candidates": 4, "frontiers": 5, "variants": 135, "records": 2700,
                        "forecast_rows": 288, "phase_B_origins": 72, "prefix_rows": 26055,
                        "selected_count": 0 if evaluation.selected == "N0" else 1},
             "governance_hashes": GOVERNANCE_HASHES, "holm_rejected": dict(evaluation.holm_rejected),
             "implementation_hashes": dict(implementation_hashes), "input_hashes": dict(input_hashes),
             "private_manifest_sha256": manifest_sha, "private_ledger_sha256": ledger_sha,
             "raw_p": dict(evaluation.raw_p), "schema_version": "1.0", "selected_candidate": evaluation.selected,
             "status": "completed_pending_terminal_review"}
    validate_public_artifact(value, failure=False)
    return value


def _private_manifest(attempt: str, input_hashes: Mapping[str, str], implementation_hashes: Mapping[str, str],
                      runtime_identity: Mapping[str, object], ledger_raw: bytes) -> Mapping[str, object]:
    ledger = parse_canonical(ledger_raw)
    if not isinstance(ledger, dict): raise PMO1PhaseBRunnerError("private ledger schema differs")
    return {"artifact": "PMO1_phase_B_v1_private_manifest", "attempt_id": attempt,
            "forecast_panel_sha256": input_hashes["forecast_panel_sha256"], "governance_hashes": GOVERNANCE_HASHES,
            "implementation_hashes": dict(implementation_hashes), "lineage_sha256": LINEAGE_SHA256,
            "owner_profile_id": OWNER, "prefix_manifest_sha256": input_hashes["prefix_manifest_sha256"],
            "prefix_panel_sha256": input_hashes["prefix_panel_sha256"],
            "input_path_preimages_sha256": sha256(canonical_bytes(ledger["input_path_preimages"])),
            "private_ledger_bytes": len(ledger_raw),
            "private_ledger_sha256": sha256(ledger_raw), "record_count": 2700,
            "runtime_identity": dict(runtime_identity), "schema_version": "1.0"}


def publish_no_replace(path: Path, raw: bytes, *, mode: int, fault: Callable[[str], None] | None = None,
                       label: str = "publish") -> None:
    fault = fault or (lambda _point: None)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fault(f"before_{label}_write")
    descriptor = os.open(path, flags, mode)
    try:
        os.fchmod(descriptor, mode)
        fault(f"after_{label}_create")
        first = max(1, len(raw) // 2) if raw else 0
        offset = 0
        while offset < first:
            written = os.write(descriptor, raw[offset:first])
            if written <= 0: raise OSError("short publication write")
            offset += written
        fault(f"after_{label}_partial_write")
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written <= 0: raise OSError("short publication write")
            offset += written
        fault(f"after_{label}_write")
        fault(f"before_{label}_fsync"); os.fsync(descriptor); fault(f"after_{label}_fsync")
    finally:
        os.close(descriptor)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        fault(f"before_{label}_parent_fsync"); os.fsync(directory); fault(f"after_{label}_parent_fsync")
    finally:
        os.close(directory)


def promote_no_replace(pending: Path, final: Path, *, mode: int, fault: Callable[[str], None] | None = None,
                       label: str = "promote") -> None:
    fault = fault or (lambda _point: None)
    if final.exists(): raise FileExistsError(final)
    metadata = pending.lstat()
    if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != mode:
        raise PMO1PhaseBRunnerError("pending publication type or mode differs")
    fault(f"before_{label}_link"); os.link(pending, final, follow_symlinks=False); fault(f"after_{label}_link")
    os.chmod(final, mode, follow_symlinks=False)
    directory = os.open(final.parent, os.O_RDONLY)
    try:
        fault(f"before_{label}_parent_fsync_1"); os.fsync(directory); fault(f"after_{label}_parent_fsync_1")
        fault(f"before_{label}_unlink"); pending.unlink(); fault(f"after_{label}_unlink")
        fault(f"before_{label}_parent_fsync_2"); os.fsync(directory); fault(f"after_{label}_parent_fsync_2")
    finally:
        os.close(directory)


def _read_exact(path: Path, expected_sha: str, expected_bytes: int, *, mode: int) -> bytes:
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise PMO1PhaseBRunnerError("committed path differs") from exc
    if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != mode:
        raise PMO1PhaseBRunnerError("committed path type or mode differs")
    raw = path.read_bytes()
    if len(raw) != expected_bytes or sha256(raw) != expected_sha: raise PMO1PhaseBRunnerError("committed bytes differ")
    return raw


def _read_canonical_file(path: Path, *, mode: int, label: str) -> Mapping[str, object]:
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise PMO1PhaseBRunnerError(f"{label} path differs") from exc
    if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != mode:
        raise PMO1PhaseBRunnerError(f"{label} mode differs")
    value = parse_canonical(path.read_bytes())
    if not isinstance(value, dict): raise PMO1PhaseBRunnerError(f"{label} schema differs")
    return value


def read_bound_production_input(
    path: Path, *, expected_path: Path, expected_sha256: str, mode: int = 0o600,
    descriptor_opened: Callable[[int], None] | None = None,
) -> bytes:
    if path != expected_path:
        raise PMO1PhaseBRunnerError("production input path differs")
    if not path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts[1:]):
        raise PMO1PhaseBRunnerError("production input path grammar differs")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow
    descriptor = os.open("/", directory_flags)
    try:
        for component in path.parts[1:-1]:
            try: child = os.open(component, directory_flags, dir_fd=descriptor)
            except OSError as exc: raise PMO1PhaseBRunnerError("production input directory component differs") from exc
            os.close(descriptor)
            descriptor = child
        try: file_descriptor = os.open(path.name, os.O_RDONLY | nofollow, dir_fd=descriptor)
        except OSError as exc: raise PMO1PhaseBRunnerError("production input terminal component differs") from exc
        try:
            metadata = os.fstat(file_descriptor)
            if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != mode:
                raise PMO1PhaseBRunnerError("production input type or mode differs")
            if descriptor_opened is not None: descriptor_opened(file_descriptor)
            chunks = []
            while True:
                chunk = os.read(file_descriptor, 1 << 20)
                if not chunk: break
                chunks.append(chunk)
            raw = b"".join(chunks)
            final_metadata = os.fstat(file_descriptor)
            if (final_metadata.st_dev, final_metadata.st_ino, final_metadata.st_size) != (
                    metadata.st_dev, metadata.st_ino, metadata.st_size):
                raise PMO1PhaseBRunnerError("production input descriptor identity changed")
        finally:
            os.close(file_descriptor)
    finally:
        os.close(descriptor)
    if sha256(raw) != _require_sha(expected_sha256, "production input"):
        raise PMO1PhaseBRunnerError("production input hash differs")
    return raw


class AuthenticatedRunner:
    def __init__(self, layout: RunnerLayout, *, required_authorization_sha256: str | None,
                 prefix_panel_sha256: str, prefix_manifest_sha256: str,
                 implementation_hashes: Mapping[str, str], runtime_identity: Mapping[str, object],
                 created_at_utc: str, fault: Callable[[str], None] | None = None) -> None:
        self.layout, self.required_authorization_sha256 = layout, required_authorization_sha256
        self.prefix_panel_sha256 = _require_sha(prefix_panel_sha256, "prefix panel")
        self.prefix_manifest_sha256 = _require_sha(prefix_manifest_sha256, "prefix manifest")
        self.implementation_hashes = dict(_validate_hash_map(dict(implementation_hashes), exact_keys=IMPLEMENTATION_PATHS))
        if dict(runtime_identity) != RUNTIME_IDENTITY: raise PMO1PhaseBRunnerError("runtime identity differs")
        self.runtime_identity = dict(runtime_identity)
        self.runtime_identity_sha256 = sha256(canonical_bytes(self.runtime_identity))
        if _UTC.fullmatch(created_at_utc) is None: raise PMO1PhaseBRunnerError("audit time differs")
        self.created_at_utc, self.fault = created_at_utc, fault or (lambda _point: None)

    def _publish_state(self, ordinal: str, value: Mapping[str, object]) -> None:
        validate_state(value, expected_ordinal=ordinal, predecessor=None if ordinal == "000" else self._predecessor(value),
                       predecessor_path=None if ordinal == "000" else Path(str(value["predecessor_path"])))
        raw = canonical_bytes(value)
        if ordinal == "000":
            publish_no_replace(self.layout.state(ordinal), raw, mode=0o600, fault=self.fault, label="state_000")
        else:
            pending = self.layout.state_pending(ordinal)
            final = self.layout.state(ordinal)
            if final.exists():
                _read_exact(final, sha256(raw), len(raw), mode=0o600)
                self._discard_pending(pending)
                return
            self._stage_pending(pending, raw, mode=0o600, label=f"state_{ordinal}_pending")
            promote_no_replace(pending, final, mode=0o600, fault=self.fault, label=f"state_{ordinal}")

    def _predecessor(self, value: Mapping[str, object]) -> Mapping[str, object]:
        return _read_canonical_file(Path(str(value["predecessor_path"])), mode=0o600, label="predecessor")

    def _require_fresh(self) -> None:
        if any(path.exists() or path.is_symlink() for path in self.layout.all_paths()):
            raise PMO1PhaseBRunnerError("runner namespace is not fresh")

    def _discard_pending(self, path: Path) -> None:
        if not (path.exists() or path.is_symlink()): return
        path.unlink()
        directory = os.open(path.parent, os.O_RDONLY)
        try: os.fsync(directory)
        finally: os.close(directory)

    def _stage_pending(self, path: Path, raw: bytes, *, mode: int, label: str) -> None:
        if path.exists() or path.is_symlink():
            try: _read_exact(path, sha256(raw), len(raw), mode=mode)
            except PMO1PhaseBRunnerError: self._discard_pending(path)
        if not path.exists(): publish_no_replace(path, raw, mode=mode, fault=self.fault, label=label)

    def launch(self, authorization_sha256: str, *, prefix_panel_factory: Callable[[], bytes],
               prefix_manifest_factory: Callable[[], bytes], forecast_factory: Callable[[], bytes],
               lineage_factory: Callable[[], bytes]) -> bytes:
        if self.required_authorization_sha256 is None or authorization_sha256 != self.required_authorization_sha256:
            raise PMO1PhaseBRunnerError("historical execution is not authorized")
        self._require_fresh()
        attempt = runner_attempt_id(self.prefix_panel_sha256, self.prefix_manifest_sha256, FORECAST_SHA256)
        input_hashes = {"forecast_panel_sha256": FORECAST_SHA256, "lineage_sha256": LINEAGE_SHA256,
                        "prefix_manifest_sha256": self.prefix_manifest_sha256, "prefix_panel_sha256": self.prefix_panel_sha256}
        state000 = _state("000", attempt, self.created_at_utc, None, None,
            {"governance_hashes": GOVERNANCE_HASHES, "implementation_hashes": self.implementation_hashes,
             "runtime_identity_sha256": self.runtime_identity_sha256, "input_identity_hashes": input_hashes}, None)
        self._publish_state("000", state000)
        self.fault("after_state_000")
        try:
            prefix_raw, manifest_raw = prefix_panel_factory(), prefix_manifest_factory()
            panel, _manifest = authenticate_prefix(prefix_raw, manifest_raw,
                expected_panel_sha256=self.prefix_panel_sha256, expected_manifest_sha256=self.prefix_manifest_sha256)
            forecast_raw, lineage_raw = forecast_factory(), lineage_factory()
            forecasts = adapt_forecast_panel(forecast_raw)
            if sha256(lineage_raw) != LINEAGE_SHA256: raise PMO1PhaseBRunnerError("lineage hash differs")
            evaluation, ledger = execute_research(panel, forecasts, lineage_raw, attempt_id=attempt)
            ledger_raw = canonical_bytes(ledger)
            manifest = _private_manifest(attempt, input_hashes, self.implementation_hashes, self.runtime_identity, ledger_raw)
            validate_private_manifest(manifest, ledger_raw)
            manifest_raw_out = canonical_bytes(manifest)
            self._stage_pending(self.layout.ledger_pending, ledger_raw, mode=0o600, label="ledger_pending")
            self._stage_pending(self.layout.manifest_pending, manifest_raw_out, mode=0o600, label="manifest_pending")
            state010 = _state("010", attempt, self.created_at_utc, self.layout.state("000"), state000,
                {"private_ledger_pending_bytes": len(ledger_raw), "private_ledger_pending_sha256": sha256(ledger_raw),
                 "private_manifest_pending_bytes": len(manifest_raw_out), "private_manifest_pending_sha256": sha256(manifest_raw_out)}, None)
            self._publish_state("010", state010)
            promote_no_replace(self.layout.ledger_pending, self.layout.ledger_final, mode=0o600, fault=self.fault, label="ledger")
            promote_no_replace(self.layout.manifest_pending, self.layout.manifest_final, mode=0o600, fault=self.fault, label="manifest")
            state020 = _state("020", attempt, self.created_at_utc, self.layout.state("010"), state010,
                {"private_ledger_bytes": len(ledger_raw), "private_ledger_sha256": sha256(ledger_raw),
                 "private_manifest_bytes": len(manifest_raw_out), "private_manifest_sha256": sha256(manifest_raw_out)}, None)
            self._publish_state("020", state020)
            receipt = _success_receipt(attempt, evaluation, ledger, self.implementation_hashes, input_hashes,
                                       sha256(ledger_raw), sha256(manifest_raw_out))
            receipt_raw = canonical_bytes(receipt)
            self._stage_pending(self.layout.receipt_pending, receipt_raw, mode=0o644, label="receipt_pending")
            state030 = _state("030", attempt, self.created_at_utc, self.layout.state("020"), state020,
                {"public_receipt_pending_bytes": len(receipt_raw), "public_receipt_pending_sha256": sha256(receipt_raw)}, receipt)
            self._publish_state("030", state030)
            promote_no_replace(self.layout.receipt_pending, self.layout.receipt_final, mode=0o644, fault=self.fault, label="receipt")
            state040 = _state("040", attempt, self.created_at_utc, self.layout.state("030"), state030,
                {"public_receipt_bytes": len(receipt_raw), "public_receipt_sha256": sha256(receipt_raw)}, None)
            self._publish_state("040", state040)
            return receipt_raw
        except (PMO1PhaseBRunnerError, kernel.PMO1PhaseBError) as exc:
            stage = "AUTHENTICATION" if not self.layout.state("010").exists() else "PRIVATE_PUBLICATION"
            error_class = "INPUT_MISMATCH" if stage == "AUTHENTICATION" else "PUBLICATION_FAILURE"
            self._fail_from(self._load_states()[-1][1], stage, error_class)
            return canonical_bytes(_read_canonical_file(self.layout.failure_final, mode=0o644, label="failure receipt"))

    def _load_states(self) -> list[tuple[str, Mapping[str, object]]]:
        found = []
        predecessor = None
        for code in ("000", "010", "020", "030", "040"):
            path = self.layout.state(code)
            pending = self.layout.state_pending(code)
            if not path.exists() and pending.exists():
                try:
                    pending_value = _read_canonical_file(pending, mode=0o600, label="pending state")
                    validate_state(pending_value, expected_ordinal=code, predecessor=predecessor,
                                   predecessor_path=None if predecessor is None else self.layout.state(found[-1][0]))
                except PMO1PhaseBRunnerError:
                    self._discard_pending(pending)
                    break
                else:
                    promote_no_replace(pending, path, mode=0o600, fault=self.fault, label=f"recovery_state_{code}")
            if not path.exists(): break
            value = _read_canonical_file(path, mode=0o600, label="state")
            validate_state(value, expected_ordinal=code, predecessor=predecessor,
                           predecessor_path=None if predecessor is None else self.layout.state(found[-1][0]))
            found.append((code, value)); predecessor = value
        failed = self.layout.state("900")
        failed_pending = self.layout.state_pending("900")
        if not failed.exists() and failed_pending.exists():
            try:
                pending_value = _read_canonical_file(failed_pending, mode=0o600, label="pending failure state")
                predecessor_code = str(pending_value.get("predecessor_path", "")).split("state-")[-1].split(".")[0]
                prior = next((v for c, v in found if c == predecessor_code), None)
                validate_state(pending_value, expected_ordinal="900", predecessor=prior,
                               predecessor_path=self.layout.state(predecessor_code) if prior else None)
            except PMO1PhaseBRunnerError:
                self._discard_pending(failed_pending)
            else:
                promote_no_replace(failed_pending, failed, mode=0o600, fault=self.fault, label="recovery_state_900")
        if failed.exists():
            value = _read_canonical_file(failed, mode=0o600, label="failure state")
            predecessor_code = str(value.get("predecessor_path", "")).split("state-")[-1].split(".")[0]
            prior = next((v for c, v in found if c == predecessor_code), None)
            validate_state(value, expected_ordinal="900", predecessor=prior,
                           predecessor_path=self.layout.state(predecessor_code) if prior else None)
            found.append(("900", value))
        if found and found[0][0] == "000":
            started_outputs = found[0][1]["output_hashes"]
            pending_receipt = next((value["embedded_public_artifact"] for code, value in found if code == "030"), None)
            if pending_receipt is not None and (
                pending_receipt["implementation_hashes"] != started_outputs["implementation_hashes"]
                or pending_receipt["input_hashes"] != started_outputs["input_identity_hashes"]):
                raise PMO1PhaseBRunnerError("receipt initial-state binding differs")
        return found

    def _coalesce(self, pending: Path, final: Path, expected_sha: str, expected_bytes: int,
                  *, mode: int, label: str) -> bytes:
        if final.exists():
            raw = _read_exact(final, expected_sha, expected_bytes, mode=mode)
            if pending.exists():
                self._discard_pending(pending)
            return raw
        raw = _read_exact(pending, expected_sha, expected_bytes, mode=mode)
        promote_no_replace(pending, final, mode=mode, fault=self.fault, label=label)
        return raw

    def _expected_attempt(self) -> str:
        return runner_attempt_id(self.prefix_panel_sha256, self.prefix_manifest_sha256, FORECAST_SHA256)

    def _consumed_corrupt_receipt(self) -> Mapping[str, object]:
        receipt = {"active_weight": 0, "artifact": "PMO1_phase_B_v1_failure_receipt",
                   "attempt_id": self._expected_attempt(), "authority": AUTHORITY,
                   "error_class": "STATE_MISMATCH",
                   "error_message_sha256": sha256(b"STATE_MISMATCH:RECOVERY"), "failed_stage": "RECOVERY",
                   "governance_hashes": GOVERNANCE_HASHES, "schema_version": "1.0", "status": "failed"}
        validate_public_artifact(receipt, failure=True)
        return receipt

    def _validate_consumed_corrupt_terminal(self, state000_raw: bytes) -> None:
        receipt = _read_canonical_file(self.layout.failure_final, mode=0o644, label="consumed-corrupt receipt")
        validate_public_artifact(receipt, failure=True)
        state900 = _read_canonical_file(self.layout.state("900"), mode=0o600, label="consumed-corrupt state")
        expected_keys = {"artifact", "attempt_id", "authority", "created_at_utc", "embedded_public_artifact",
                         "ordinal", "output_hashes", "predecessor_path", "predecessor_sha256", "schema_version", "state"}
        raw = canonical_bytes(receipt)
        if (set(state900) != expected_keys or state900["artifact"] != "PMO1_phase_B_runner_v1_state"
                or state900["attempt_id"] != self._expected_attempt() or state900["authority"] != AUTHORITY
                or state900["ordinal"] != "900" or state900["state"] != "PUBLIC_FAILED"
                or state900["schema_version"] != "1.0" or state900["predecessor_path"] != str(self.layout.state("000"))
                or state900["predecessor_sha256"] != sha256(state000_raw)
                or state900["embedded_public_artifact"] != receipt
                or state900["output_hashes"] != {"failure_receipt_bytes": len(raw), "failure_receipt_sha256": sha256(raw)}):
            raise PMO1PhaseBRunnerError("consumed-corrupt terminal binding differs")

    def _terminalize_consumed_corrupt(self, state000_raw: bytes) -> str:
        receipt = self._consumed_corrupt_receipt(); raw = canonical_bytes(receipt)
        self._stage_pending(self.layout.failure_pending, raw, mode=0o644, label="consumed_corrupt_failure_pending")
        self._coalesce(self.layout.failure_pending, self.layout.failure_final, sha256(raw), len(raw),
                       mode=0o644, label="consumed_corrupt_failure")
        state900 = {"artifact": "PMO1_phase_B_runner_v1_state", "attempt_id": self._expected_attempt(),
            "authority": AUTHORITY, "created_at_utc": self.created_at_utc, "embedded_public_artifact": receipt,
            "ordinal": "900", "output_hashes": {"failure_receipt_bytes": len(raw), "failure_receipt_sha256": sha256(raw)},
            "predecessor_path": str(self.layout.state("000")), "predecessor_sha256": sha256(state000_raw),
            "schema_version": "1.0", "state": "PUBLIC_FAILED"}
        state_raw = canonical_bytes(state900)
        self._stage_pending(self.layout.state_pending("900"), state_raw, mode=0o600,
                            label="consumed_corrupt_state_900_pending")
        self._coalesce(self.layout.state_pending("900"), self.layout.state("900"), sha256(state_raw), len(state_raw),
                       mode=0o600, label="consumed_corrupt_state_900")
        self._validate_consumed_corrupt_terminal(state000_raw)
        return "PUBLIC_FAILED"

    def recover(self) -> str:
        state000_path = self.layout.state("000")
        if state000_path.exists() or state000_path.is_symlink():
            try:
                started = _read_canonical_file(state000_path, mode=0o600, label="state 000")
                validate_state(started, expected_ordinal="000", predecessor=None)
            except (OSError, PMO1PhaseBRunnerError):
                try:
                    metadata = state000_path.lstat()
                    state000_raw = state000_path.read_bytes() if stat.S_ISREG(metadata.st_mode) else b"UNREADABLE_STATE_000"
                except OSError:
                    state000_raw = b"UNREADABLE_STATE_000"
                if self.layout.state("900").exists():
                    self._validate_consumed_corrupt_terminal(state000_raw)
                    return "PUBLIC_FAILED"
                return self._terminalize_consumed_corrupt(state000_raw)
        states = self._load_states()
        if not states:
            if any(path.exists() for path in self.layout.all_paths()): raise PMO1PhaseBRunnerError("orphan runner artifact")
            return "FRESH"
        code, value = states[-1]
        if code == "040":
            raw = self._coalesce(self.layout.receipt_pending, self.layout.receipt_final,
                value["output_hashes"]["public_receipt_sha256"], value["output_hashes"]["public_receipt_bytes"],
                mode=0o644, label="terminal_receipt")
            receipt = parse_canonical(raw); validate_public_artifact(receipt, failure=False)
            prior = states[-2][1]
            if sha256(raw) != prior["output_hashes"]["public_receipt_pending_sha256"] or receipt != prior["embedded_public_artifact"]:
                raise PMO1PhaseBRunnerError("terminal receipt binding differs")
            return "PUBLIC_COMPLETE"
        if code == "900":
            raw = self._coalesce(self.layout.failure_pending, self.layout.failure_final,
                value["output_hashes"]["failure_receipt_sha256"], value["output_hashes"]["failure_receipt_bytes"],
                mode=0o644, label="terminal_failure")
            receipt = parse_canonical(raw); validate_public_artifact(receipt, failure=True)
            if receipt != value["embedded_public_artifact"]: raise PMO1PhaseBRunnerError("terminal failure binding differs")
            return "PUBLIC_FAILED"
        if code == "030":
            hashes = value["output_hashes"]
            embedded_raw = canonical_bytes(value["embedded_public_artifact"])
            self._stage_pending(self.layout.receipt_pending, embedded_raw, mode=0o644, label="recovery_receipt_pending")
            raw = self._coalesce(self.layout.receipt_pending, self.layout.receipt_final,
                hashes["public_receipt_pending_sha256"], hashes["public_receipt_pending_bytes"],
                mode=0o644, label="recovery_receipt")
            receipt = parse_canonical(raw); validate_public_artifact(receipt, failure=False)
            if receipt != value["embedded_public_artifact"]: raise PMO1PhaseBRunnerError("receipt state binding differs")
            state040 = _state("040", value["attempt_id"], self.created_at_utc, self.layout.state("030"), value,
                              {"public_receipt_bytes": len(raw), "public_receipt_sha256": sha256(raw)}, None)
            self._publish_state("040", state040); return "PUBLIC_COMPLETE"
        if code == "020":
            hashes = value["output_hashes"]
            ledger_raw = _read_exact(self.layout.ledger_final, hashes["private_ledger_sha256"], hashes["private_ledger_bytes"], mode=0o600)
            manifest_raw = _read_exact(self.layout.manifest_final, hashes["private_manifest_sha256"], hashes["private_manifest_bytes"], mode=0o600)
            ledger, manifest = parse_canonical(ledger_raw), parse_canonical(manifest_raw)
            validate_private_ledger(ledger, committed_ledger=True); validate_private_manifest(manifest, ledger_raw)
            if ledger["attempt_id"] != value["attempt_id"] or manifest["attempt_id"] != value["attempt_id"]:
                raise PMO1PhaseBRunnerError("private attempt binding differs")
            started = states[0][1]["output_hashes"]
            expected_inputs = started["input_identity_hashes"]
            if (manifest["implementation_hashes"] != started["implementation_hashes"]
                    or sha256(canonical_bytes(manifest["runtime_identity"])) != started["runtime_identity_sha256"]
                    or manifest["forecast_panel_sha256"] != expected_inputs["forecast_panel_sha256"]
                    or manifest["lineage_sha256"] != expected_inputs["lineage_sha256"]
                    or manifest["prefix_manifest_sha256"] != expected_inputs["prefix_manifest_sha256"]
                    or manifest["prefix_panel_sha256"] != expected_inputs["prefix_panel_sha256"]):
                raise PMO1PhaseBRunnerError("private initial-state binding differs")
            # Recovery never reruns research; the public summary is committed in the ledger.
            evaluation = _evaluation_from_ledger(ledger)
            input_hashes = {"forecast_panel_sha256": manifest["forecast_panel_sha256"], "lineage_sha256": manifest["lineage_sha256"],
                            "prefix_manifest_sha256": manifest["prefix_manifest_sha256"], "prefix_panel_sha256": manifest["prefix_panel_sha256"]}
            receipt = _success_receipt(value["attempt_id"], evaluation, ledger, manifest["implementation_hashes"], input_hashes,
                                       sha256(ledger_raw), sha256(manifest_raw)); raw = canonical_bytes(receipt)
            self._stage_pending(self.layout.receipt_pending, raw, mode=0o644, label="recovery_receipt_pending")
            state030 = _state("030", value["attempt_id"], self.created_at_utc, self.layout.state("020"), value,
                              {"public_receipt_pending_bytes": len(raw), "public_receipt_pending_sha256": sha256(raw)}, receipt)
            self._publish_state("030", state030); return self.recover()
        if code == "010":
            hashes = value["output_hashes"]
            for pending, final, hash_key, bytes_key, label in (
                (self.layout.ledger_pending, self.layout.ledger_final, "private_ledger_pending_sha256", "private_ledger_pending_bytes", "recovery_ledger"),
                (self.layout.manifest_pending, self.layout.manifest_final, "private_manifest_pending_sha256", "private_manifest_pending_bytes", "recovery_manifest")):
                try:
                    self._coalesce(pending, final, hashes[hash_key], hashes[bytes_key], mode=0o600, label=label)
                except PMO1PhaseBRunnerError:
                    self._discard_pending(pending)
                    return self._fail_from(value, "RECOVERY", "STATE_MISMATCH")
            state020 = _state("020", value["attempt_id"], self.created_at_utc, self.layout.state("010"), value,
                {"private_ledger_bytes": hashes["private_ledger_pending_bytes"], "private_ledger_sha256": hashes["private_ledger_pending_sha256"],
                 "private_manifest_bytes": hashes["private_manifest_pending_bytes"], "private_manifest_sha256": hashes["private_manifest_pending_sha256"]}, None)
            self._publish_state("020", state020); return self.recover()
        if self.layout.failure_final.exists() or self.layout.failure_pending.exists():
            source = self.layout.failure_final if self.layout.failure_final.exists() else self.layout.failure_pending
            try:
                receipt = _read_canonical_file(source, mode=0o644, label="failure receipt")
                raw = canonical_bytes(receipt); validate_public_artifact(receipt, failure=True)
                if receipt["attempt_id"] != value["attempt_id"]: raise PMO1PhaseBRunnerError("failure attempt differs")
            except PMO1PhaseBRunnerError:
                if source == self.layout.failure_pending: self._discard_pending(source)
                else: raise PMO1PhaseBRunnerError("immutable failure receipt is corrupt")
            else:
                self._coalesce(self.layout.failure_pending, self.layout.failure_final, sha256(raw), len(raw), mode=0o644,
                               label="recovery_failure")
                state900 = _state("900", value["attempt_id"], self.created_at_utc, self.layout.state(code), value,
                    {"failure_receipt_bytes": len(raw), "failure_receipt_sha256": sha256(raw)}, receipt)
                self._publish_state("900", state900); return "PUBLIC_FAILED"
        if code == "000":
            for pending in (self.layout.ledger_pending, self.layout.manifest_pending, self.layout.receipt_pending):
                self._discard_pending(pending)
        return self._fail_from(value, "RECOVERY", "STATE_MISMATCH")

    def _fail_from(self, predecessor: Mapping[str, object], stage: str, error_class: str) -> str:
        if stage not in FAILURE_STAGES or error_class not in ERROR_CLASSES: raise PMO1PhaseBRunnerError("failure enum differs")
        receipt = {"active_weight": 0, "artifact": "PMO1_phase_B_v1_failure_receipt",
                   "attempt_id": predecessor["attempt_id"], "authority": AUTHORITY, "error_class": error_class,
                   "error_message_sha256": sha256(f"{error_class}:{stage}".encode("ascii")), "failed_stage": stage,
                   "governance_hashes": GOVERNANCE_HASHES, "schema_version": "1.0", "status": "failed"}
        validate_public_artifact(receipt, failure=True); raw = canonical_bytes(receipt)
        self._stage_pending(self.layout.failure_pending, raw, mode=0o644, label="failure_pending")
        self._coalesce(self.layout.failure_pending, self.layout.failure_final, sha256(raw), len(raw), mode=0o644, label="failure")
        code = str(predecessor["ordinal"])
        state900 = _state("900", predecessor["attempt_id"], self.created_at_utc, self.layout.state(code), predecessor,
                          {"failure_receipt_bytes": len(raw), "failure_receipt_sha256": sha256(raw)}, receipt)
        self._publish_state("900", state900); return "PUBLIC_FAILED"


__all__ = ["AUTHORITY", "AuthenticatedRunner", "BASE_VARIANT", "FORECAST_SHA256", "FRONTIERS",
           "GOVERNANCE_HASHES", "IMPLEMENTATION_PATHS", "PMO1PhaseBRunnerError", "RunnerLayout",
           "adapt_forecast_panel", "authenticate_prefix", "candidate_dispositions", "canonical_bytes",
           "execute_research", "input_path_sha256", "kernel_inputs", "output_path_sha256", "parse_canonical",
           "promote_no_replace", "publish_no_replace", "runner_attempt_id", "sha256", "validate_public_artifact",
           "validate_state"]
