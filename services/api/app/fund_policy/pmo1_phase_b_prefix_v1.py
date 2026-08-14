"""Byte-exact PMO1 Phase B prefix construction and dormant publication state machine.

This module is construction-only.  Production execution remains impossible until a
separate owner authorization hash is supplied by a reviewed successor.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import re
import stat
from dataclasses import dataclass
from itertools import product
from typing import BinaryIO, Callable, Mapping, Sequence


class PrefixConstructionError(ValueError):
    pass


V4_REQUEST_SHA256 = "744104d9c02aeb96f26ca435f6e85a45e77f13635f3016b3b7ed245a0a2bb727"
SOURCE_PANEL_SHA256 = "ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e"
LINEAGE_SHA256 = "48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PREFIX_FIRST_MONTH = "2007-09"
PREFIX_LAST_MONTH = "2023-09"
SOURCE_LAST_MONTH = "2026-07"
PREFIX_ROW_COUNT = 26_055
VARIANT_COUNT = 135
SOURCE_MONTH_COUNT = 227
RETAINED_MONTH_COUNT = 193
SOURCE_ROW_COUNT = 30_645
VARIANT_ORDER_SHA256 = "3b0652a85f0c0bb1eb8302e7215b1b1152134d1062b27f71ea5fe5ce0534e1d5"
PRODUCTION_EXECUTION_AUTHORIZATION_SHA256: str | None = None
V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256 = (
    "58be4c74104c5c5b0c85043598229ba3c0bca777c7a38b99b07d37df3481f549"
)
STATE_990_CREATED_AT_UTC = "1970-01-01T00:00:00.000000Z"

ROOT = pathlib.Path("${PROJECT_ROOT}")
PRODUCTION_SOURCE_PANEL = ROOT / (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "strategic-outcomes/extended-panels-v1/extended-panels.csv"
)
PRODUCTION_SOURCE_LINEAGE = ROOT / (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "strategic-outcomes/extended-panels-v1/lineage.json"
)
PRODUCTION_PRIVATE_ROOT = ROOT / (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "pmo1-phase-b-prefix-v1"
)
PRODUCTION_STATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PRODUCTION_PUBLIC_ROOT = ROOT / "docs/fund"
EXECUTION_BINDING_PATH = PRODUCTION_STATE_ROOT / "pmo1-phase-b-prefix-execution-binding-v1.json"
EXECUTION_BINDING_PENDING_PATH = (
    PRODUCTION_STATE_ROOT / ".pmo1-phase-b-prefix-execution-binding-v1.json.pending"
)
# Set only by a separately authorized and reviewed successor after binding publication.
COMPLETED_EXECUTION_BINDING_SHA256: str | None = None
EXECUTION_BINDING_PUBLICATION_AUTHORIZATION_SHA256: str | None = None

_EQUITY_VARIANTS = (
    "eq_55_35_10", "eq_65_25_10", "eq_45_45_10", "eq_50_30_20", "eq_60_40_00",
)
_GOLD_VARIANTS = ("gold_base", "gold_minus_50bp", "gold_plus_50bp")
_BOND_DURATIONS = (5, 7, 9)
_BOND_COUNTRIES = ("DE_NL_IT_equal", "DE_NL_core", "DE_NL_IT_stress")
PRODUCTION_VARIANT_IDS = tuple(
    f"{equity}__{gold}__bond_D{duration}_{countries}"
    for equity, gold, duration, countries in product(
        _EQUITY_VARIANTS, _GOLD_VARIANTS, _BOND_DURATIONS, _BOND_COUNTRIES
    )
)

AUTHORITY = {
    "allocation": False,
    "automatic_portfolio_use": False,
    "deployment": False,
    "orders": False,
    "phase_C": False,
    "trades": False,
}
GOVERNANCE_HASHES = {
    "canonical_contract": "04339e98cfc4a95d71f64d164b9bd2b9ae47a437b84544deaccd176ac0ef5197",
    "owner_acceptance": "9ae2dac6998cbd648f1d0b2ddf8741f4629c2397ca72bf01281ac5e77a04bc0f",
    "pure_review": "cb351f22298da4208338c5677e1bf6cc3750ac8f9fa0ee011799e494015fc6b2",
    "static_anchor_acceptance": "33f643c00b3dec12aef79a33df15b9c72d11982e5d3184ee3d117b600b8b0dc9",
    "static_frontier": "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
    "synthetic_receipt": "1aa000bd48bd889e6ba4d0d765e843fd781620cf0fb4ea5543c36e1cc1840dea",
}

_SHA = re.compile(r"[0-9a-f]{64}")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
_MONTH = re.compile(rb"[0-9]{4}-(?:0[1-9]|1[0-2])")
_VARIANT = re.compile(rb"[A-Za-z0-9_.-]{1,128}")
_STATE_ORDER = (("000", "STARTED"), ("010", "PRIVATE_PENDING"),
                ("020", "PRIVATE_COMPLETE"), ("030", "RECEIPT_PENDING"),
                ("040", "PUBLIC_COMPLETE"))
_STATE_KEYS = {
    "artifact", "attempt_id", "authority", "created_at_utc",
    "embedded_public_artifact", "ordinal", "output_hashes",
    "predecessor_path", "predecessor_sha256", "schema_version", "state",
}
_OUTPUT_HASH_KEYS = {
    "000": {"governance_hashes", "implementation_hashes", "runtime_identity_sha256", "input_identity_hashes"},
    "010": {
        "private_ledger_pending_bytes", "private_ledger_pending_sha256",
        "private_manifest_pending_bytes", "private_manifest_pending_sha256",
    },
    "020": {
        "private_ledger_bytes", "private_ledger_sha256",
        "private_manifest_bytes", "private_manifest_sha256",
    },
    "030": {"public_receipt_pending_bytes", "public_receipt_pending_sha256"},
    "040": {"public_receipt_bytes", "public_receipt_sha256"},
    "900": {"failure_receipt_bytes", "failure_receipt_sha256"},
    "990": {
        "consumed_corrupt_receipt_bytes", "consumed_corrupt_receipt_sha256",
        "torn_state_000_bytes", "torn_state_000_sha256",
    },
}
_PREFIX_MANIFEST_KEYS = {
    "artifact", "attempt_id", "lineage_sha256", "owner_profile_id",
    "prefix_first_month", "prefix_last_month", "prefix_panel_bytes",
    "prefix_panel_sha256", "row_count", "schema_version",
    "source_panel_sha256", "variant_count",
}
_SUCCESS_RECEIPT_KEYS = {
    "active_weight", "artifact", "attempt_id", "authority", "lineage_sha256",
    "manifest_bytes", "manifest_sha256", "prefix_first_month", "prefix_last_month",
    "prefix_panel_bytes", "prefix_panel_sha256", "row_count", "schema_version",
    "source_panel_sha256", "state_020_sha256", "status", "variant_count",
}
_FAILURE_RECEIPT_KEYS = {
    "active_weight", "artifact", "attempt_id", "authority", "error_class",
    "error_message_sha256", "failed_stage", "governance_hashes",
    "schema_version", "status",
}
_CONSUMED_CORRUPT_RECEIPT_KEYS = {
    "active_weight", "artifact", "attempt_id", "authority", "disposition",
    "governance_hashes", "schema_version", "status", "torn_state_000_bytes",
    "torn_state_000_path", "torn_state_000_sha256",
}
_EXECUTION_BINDING_KEYS = {
    "artifact", "construction_authority_sha256", "implementation_hashes",
    "reviewed_at_utc", "runtime_identity_sha256", "schema_version",
}
_FAILURE_ERRORS = {
    "GOVERNANCE_MISMATCH", "RUNTIME_MISMATCH", "INPUT_MISMATCH",
    "SCHEMA_MISMATCH", "CHRONOLOGY_MISMATCH", "NUMERIC_FAILURE",
    "OUTPUT_COLLISION", "STATE_MISMATCH", "PUBLICATION_FAILURE",
}
_FAILURE_STAGES = {
    "PRECONDITION", "AUTHENTICATION", "PREFIX_PARSE", "FORECAST_PARSE",
    "SIMULATION", "EVALUATION", "PRIVATE_PUBLICATION",
    "RECEIPT_PUBLICATION", "RECOVERY",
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


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_json(value: object) -> bytes:
    try:
        raw = json.dumps(
            value, allow_nan=False, ensure_ascii=True, sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PrefixConstructionError("value is not canonical ASCII JSON") from exc
    if json.loads(raw) != value:
        raise PrefixConstructionError("canonical JSON round trip differs")
    return raw


def prefix_attempt_id(source_panel_sha256: str, lineage_sha256: str) -> str:
    _require_sha(source_panel_sha256, "source panel")
    _require_sha(lineage_sha256, "lineage")
    preimage = f"PMO1B_PREFIX_V1|{source_panel_sha256}|{lineage_sha256}|{V4_REQUEST_SHA256}"
    return sha256(preimage.encode("ascii"))


def calendar_months(first: str, last: str) -> tuple[str, ...]:
    if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", first) or not re.fullmatch(
        r"[0-9]{4}-(?:0[1-9]|1[0-2])", last
    ):
        raise PrefixConstructionError("month grammar differs")
    year, month = map(int, first.split("-"))
    end = tuple(map(int, last.split("-")))
    result: list[str] = []
    while (year, month) <= end:
        result.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    if not result or result[-1] != last:
        raise PrefixConstructionError("month range differs")
    return tuple(result)


@dataclass(frozen=True)
class PrefixBytes:
    panel: bytes
    source_panel_sha256: str
    prefix_panel_sha256: str
    prefix_panel_bytes: int
    row_count: int
    variant_count: int


def construct_prefix_bytes(
    source: BinaryIO,
    *,
    expected_source_sha256: str,
    variant_ids: Sequence[str],
    prefix_first_month: str = PREFIX_FIRST_MONTH,
    prefix_last_month: str = PREFIX_LAST_MONTH,
    source_last_month: str = SOURCE_LAST_MONTH,
    maximum_row_bytes: int = 4096,
) -> PrefixBytes:
    """Stream once, retaining prefix rows exactly and keeping withheld values opaque."""
    _require_sha(expected_source_sha256, "source panel")
    if not variant_ids or len(set(variant_ids)) != len(variant_ids):
        raise PrefixConstructionError("variant identities differ")
    encoded_variants = tuple(_ascii_variant(item) for item in variant_ids)
    retained_months = calendar_months(prefix_first_month, prefix_last_month)
    withheld_months = calendar_months(_next_month(prefix_last_month), source_last_month)
    expected_months = retained_months + withheld_months
    digest = hashlib.sha256()
    output = io.BytesIO()

    header = source.readline(maximum_row_bytes + 1)
    _bounded_line(header, maximum_row_bytes, "header")
    digest.update(header)
    header_fields = _csv_field_slices(header[:-1])
    if len(header_fields) < 3 or header_fields[0] != b"variant_id" or header_fields[1] != b"month":
        raise PrefixConstructionError("source header schema differs")
    output.write(header)
    width = len(header_fields)

    retained_count = 0
    for variant in encoded_variants:
        for month in expected_months:
            line = source.readline(maximum_row_bytes + 1)
            _bounded_line(line, maximum_row_bytes, "data row")
            digest.update(line)
            identity, observed_width = _csv_identity_and_width(line[:-1])
            if observed_width != width:
                raise PrefixConstructionError("source row width differs")
            if identity != (variant, month.encode("ascii")):
                raise PrefixConstructionError("source identity, order, or chronology differs")
            if month <= prefix_last_month:
                output.write(line)
                retained_count += 1
            # No field after index 1 is decoded, converted, compared, or retained here.

    extra = source.read(1)
    if extra:
        digest.update(extra)
        while True:
            chunk = source.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
        raise PrefixConstructionError("source contains extra rows or bytes")
    observed_source_sha = digest.hexdigest()
    if observed_source_sha != expected_source_sha256:
        raise PrefixConstructionError("source panel hash differs")
    panel = output.getvalue()
    expected_rows = len(encoded_variants) * len(retained_months)
    if retained_count != expected_rows:
        raise PrefixConstructionError("retained row count differs")
    return PrefixBytes(
        panel=panel,
        source_panel_sha256=observed_source_sha,
        prefix_panel_sha256=sha256(panel),
        prefix_panel_bytes=len(panel),
        row_count=retained_count,
        variant_count=len(encoded_variants),
    )


def construct_production_prefix_bytes(
    source: BinaryIO,
    *,
    source_path: pathlib.Path,
    lineage_path: pathlib.Path,
    authenticated_source_sha256: str,
    authenticated_lineage_sha256: str,
) -> PrefixBytes:
    """Construct only the frozen production prefix after exact identity attestation."""
    validate_production_binding()
    if type(source_path) is not type(PRODUCTION_SOURCE_PANEL) or source_path != PRODUCTION_SOURCE_PANEL:
        raise PrefixConstructionError("production authenticated source path differs")
    if type(lineage_path) is not type(PRODUCTION_SOURCE_LINEAGE) or lineage_path != PRODUCTION_SOURCE_LINEAGE:
        raise PrefixConstructionError("production authenticated lineage path differs")
    if authenticated_source_sha256 != SOURCE_PANEL_SHA256:
        raise PrefixConstructionError("production authenticated source hash differs")
    if authenticated_lineage_sha256 != LINEAGE_SHA256:
        raise PrefixConstructionError("production authenticated lineage hash differs")
    result = construct_prefix_bytes(
        source,
        expected_source_sha256=SOURCE_PANEL_SHA256,
        variant_ids=PRODUCTION_VARIANT_IDS,
        prefix_first_month=PREFIX_FIRST_MONTH,
        prefix_last_month=PREFIX_LAST_MONTH,
        source_last_month=SOURCE_LAST_MONTH,
    )
    if (
        result.source_panel_sha256 != SOURCE_PANEL_SHA256
        or result.row_count != PREFIX_ROW_COUNT
        or result.variant_count != VARIANT_COUNT
    ):
        raise PrefixConstructionError("production constructor cardinality or identity differs")
    return result


def build_manifest(prefix: PrefixBytes, *, lineage_sha256: str, attempt_id: str) -> bytes:
    _require_sha(lineage_sha256, "lineage")
    _require_sha(attempt_id, "attempt")
    return canonical_json({
        "artifact": "PMO1_phase_B_prefix_v1_private_manifest",
        "attempt_id": attempt_id,
        "lineage_sha256": lineage_sha256,
        "owner_profile_id": OWNER_PROFILE_ID,
        "prefix_first_month": PREFIX_FIRST_MONTH,
        "prefix_last_month": PREFIX_LAST_MONTH,
        "prefix_panel_bytes": prefix.prefix_panel_bytes,
        "prefix_panel_sha256": prefix.prefix_panel_sha256,
        "row_count": prefix.row_count,
        "schema_version": "1.0",
        "source_panel_sha256": prefix.source_panel_sha256,
        "variant_count": prefix.variant_count,
    })


@dataclass(frozen=True)
class PrefixLayout:
    private_root: pathlib.Path
    state_root: pathlib.Path
    public_root: pathlib.Path

    def state(self, ordinal: str) -> pathlib.Path:
        return self.state_root / f"pmo1-phase-b-prefix-v1.state-{ordinal}.json"

    def state_pending(self, ordinal: str) -> pathlib.Path:
        return self.state_root / f".pmo1-phase-b-prefix-v1.state-{ordinal}.json.pending"

    @property
    def panel_pending(self) -> pathlib.Path:
        return self.private_root / ".prefix-panel.csv.pending"

    @property
    def panel_final(self) -> pathlib.Path:
        return self.private_root / "prefix-panel.csv"

    @property
    def manifest_pending(self) -> pathlib.Path:
        return self.private_root / ".prefix-manifest.json.pending"

    @property
    def manifest_final(self) -> pathlib.Path:
        return self.private_root / "prefix-manifest.json"

    @property
    def receipt_pending(self) -> pathlib.Path:
        return self.public_root / ".PMO1-phase-B-prefix-v1-public-receipt-2026-08-12.json.pending"

    @property
    def receipt_final(self) -> pathlib.Path:
        return self.public_root / "PMO1-phase-B-prefix-v1-public-receipt-2026-08-12.json"

    @property
    def failure_pending(self) -> pathlib.Path:
        return self.public_root / ".PMO1-phase-B-prefix-v1-failure-receipt-2026-08-12.json.pending"

    @property
    def failure_final(self) -> pathlib.Path:
        return self.public_root / "PMO1-phase-B-prefix-v1-failure-receipt-2026-08-12.json"

    @property
    def consumed_corrupt_pending(self) -> pathlib.Path:
        return self.public_root / ".PMO1-phase-B-prefix-v1-consumed-corrupt-receipt-2026-08-12.json.pending"

    @property
    def consumed_corrupt_final(self) -> pathlib.Path:
        return self.public_root / "PMO1-phase-B-prefix-v1-consumed-corrupt-receipt-2026-08-12.json"

    def all_paths(self) -> tuple[pathlib.Path, ...]:
        state_codes = tuple(code for code, _ in (
            *_STATE_ORDER, ("900", "PUBLIC_FAILED"), ("990", "CONSUMED_CORRUPT")
        ))
        return tuple(self.state(code) for code in state_codes) + tuple(
            self.state_pending(code) for code in state_codes
        ) + (
            self.panel_pending, self.panel_final, self.manifest_pending, self.manifest_final,
            self.receipt_pending, self.receipt_final, self.failure_pending, self.failure_final,
            self.consumed_corrupt_pending, self.consumed_corrupt_final,
        )


@dataclass(frozen=True)
class ProductionPrefixBinding:
    source_panel_path: pathlib.Path = PRODUCTION_SOURCE_PANEL
    source_lineage_path: pathlib.Path = PRODUCTION_SOURCE_LINEAGE
    private_root: pathlib.Path = PRODUCTION_PRIVATE_ROOT
    state_root: pathlib.Path = PRODUCTION_STATE_ROOT
    public_root: pathlib.Path = PRODUCTION_PUBLIC_ROOT
    source_panel_sha256: str = SOURCE_PANEL_SHA256
    lineage_sha256: str = LINEAGE_SHA256
    variant_ids: tuple[str, ...] = PRODUCTION_VARIANT_IDS
    variant_order_sha256: str = VARIANT_ORDER_SHA256
    prefix_first_month: str = PREFIX_FIRST_MONTH
    prefix_last_month: str = PREFIX_LAST_MONTH
    source_last_month: str = SOURCE_LAST_MONTH
    variant_count: int = VARIANT_COUNT
    retained_month_count: int = RETAINED_MONTH_COUNT
    source_month_count: int = SOURCE_MONTH_COUNT
    prefix_row_count: int = PREFIX_ROW_COUNT
    source_row_count: int = SOURCE_ROW_COUNT

    @property
    def layout(self) -> PrefixLayout:
        return PrefixLayout(self.private_root, self.state_root, self.public_root)


PRODUCTION_BINDING = ProductionPrefixBinding()


def validate_production_binding(binding: ProductionPrefixBinding = PRODUCTION_BINDING) -> None:
    exact_scalars = {
        "source_panel_path": PRODUCTION_SOURCE_PANEL,
        "source_lineage_path": PRODUCTION_SOURCE_LINEAGE,
        "private_root": PRODUCTION_PRIVATE_ROOT,
        "state_root": PRODUCTION_STATE_ROOT,
        "public_root": PRODUCTION_PUBLIC_ROOT,
        "source_panel_sha256": SOURCE_PANEL_SHA256,
        "lineage_sha256": LINEAGE_SHA256,
        "variant_order_sha256": VARIANT_ORDER_SHA256,
        "prefix_first_month": PREFIX_FIRST_MONTH,
        "prefix_last_month": PREFIX_LAST_MONTH,
        "source_last_month": SOURCE_LAST_MONTH,
        "variant_count": VARIANT_COUNT,
        "retained_month_count": RETAINED_MONTH_COUNT,
        "source_month_count": SOURCE_MONTH_COUNT,
        "prefix_row_count": PREFIX_ROW_COUNT,
        "source_row_count": SOURCE_ROW_COUNT,
    }
    for field, expected in exact_scalars.items():
        if getattr(binding, field) != expected or type(getattr(binding, field)) is not type(expected):
            raise PrefixConstructionError(f"production {field} binding differs")
    if type(binding.variant_ids) is not tuple or binding.variant_ids != PRODUCTION_VARIANT_IDS:
        raise PrefixConstructionError("production variant lineage or order differs")
    if len(binding.variant_ids) != VARIANT_COUNT or len(set(binding.variant_ids)) != VARIANT_COUNT:
        raise PrefixConstructionError("production variant cardinality differs")
    variant_bytes = canonical_json(list(binding.variant_ids))
    if sha256(variant_bytes) != binding.variant_order_sha256:
        raise PrefixConstructionError("production variant-order hash differs")
    retained = calendar_months(binding.prefix_first_month, binding.prefix_last_month)
    source = calendar_months(binding.prefix_first_month, binding.source_last_month)
    if len(retained) != RETAINED_MONTH_COUNT or len(source) != SOURCE_MONTH_COUNT:
        raise PrefixConstructionError("production chronology cardinality differs")
    if binding.prefix_row_count != len(binding.variant_ids) * len(retained):
        raise PrefixConstructionError("production retained row cardinality differs")
    if binding.source_row_count != len(binding.variant_ids) * len(source):
        raise PrefixConstructionError("production source row cardinality differs")
    expected_layout_paths = {
        binding.layout.panel_final: PRODUCTION_PRIVATE_ROOT / "prefix-panel.csv",
        binding.layout.manifest_final: PRODUCTION_PRIVATE_ROOT / "prefix-manifest.json",
        binding.layout.state("000"): PRODUCTION_STATE_ROOT / "pmo1-phase-b-prefix-v1.state-000.json",
        binding.layout.state("900"): PRODUCTION_STATE_ROOT / "pmo1-phase-b-prefix-v1.state-900.json",
        binding.layout.state("990"): PRODUCTION_STATE_ROOT / "pmo1-phase-b-prefix-v1.state-990.json",
        binding.layout.receipt_final: PRODUCTION_PUBLIC_ROOT / "PMO1-phase-B-prefix-v1-public-receipt-2026-08-12.json",
        binding.layout.failure_final: PRODUCTION_PUBLIC_ROOT / "PMO1-phase-B-prefix-v1-failure-receipt-2026-08-12.json",
        binding.layout.consumed_corrupt_final: PRODUCTION_PUBLIC_ROOT / "PMO1-phase-B-prefix-v1-consumed-corrupt-receipt-2026-08-12.json",
    }
    if any(observed != expected for observed, expected in expected_layout_paths.items()):
        raise PrefixConstructionError("production governed output path differs")


def build_execution_binding_bytes(
    *,
    implementation_hashes: Mapping[str, str],
    runtime_identity_sha256: str,
    reviewed_at_utc: str,
) -> bytes:
    """Build the exact construction binding without publishing or activating it."""
    _validate_implementation_hashes(implementation_hashes)
    _require_sha(runtime_identity_sha256, "binding runtime identity")
    if type(reviewed_at_utc) is not str or _UTC.fullmatch(reviewed_at_utc) is None:
        raise PrefixConstructionError("binding review timestamp differs")
    raw = canonical_json({
        "artifact": "PMO1_phase_B_prefix_execution_binding_v1",
        "construction_authority_sha256": V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_hashes": dict(implementation_hashes),
        "reviewed_at_utc": reviewed_at_utc,
        "runtime_identity_sha256": runtime_identity_sha256,
        "schema_version": "1.0",
    })
    validate_execution_binding_bytes(raw)
    return raw


def validate_execution_binding_bytes(
    raw: bytes, *, expected_sha256: str | None = None,
) -> dict[str, object]:
    """Authenticate the canonical binding schema and its prior construction authority."""
    if type(raw) is not bytes:
        raise PrefixConstructionError("execution binding bytes differ")
    if expected_sha256 is not None:
        _require_sha(expected_sha256, "completed execution binding")
        if sha256(raw) != expected_sha256:
            raise PrefixConstructionError("completed execution binding hash differs")
    value = _load_exact_json(raw)
    if set(value) != _EXECUTION_BINDING_KEYS:
        raise PrefixConstructionError("execution binding schema differs")
    if (
        value["artifact"] != "PMO1_phase_B_prefix_execution_binding_v1"
        or value["schema_version"] != "1.0"
        or value["construction_authority_sha256"]
        != V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256
    ):
        raise PrefixConstructionError("execution binding fixed identity differs")
    _validate_implementation_hashes(value["implementation_hashes"])
    _require_sha(value["runtime_identity_sha256"], "binding runtime identity")  # type: ignore[arg-type]
    reviewed_at = value["reviewed_at_utc"]
    if type(reviewed_at) is not str or _UTC.fullmatch(reviewed_at) is None:
        raise PrefixConstructionError("binding review timestamp differs")
    return value


def validate_execution_binding_paths() -> None:
    expected_final = PRODUCTION_STATE_ROOT / "pmo1-phase-b-prefix-execution-binding-v1.json"
    expected_pending = (
        PRODUCTION_STATE_ROOT / ".pmo1-phase-b-prefix-execution-binding-v1.json.pending"
    )
    if (
        type(EXECUTION_BINDING_PATH) is not type(ROOT)
        or EXECUTION_BINDING_PATH != expected_final
        or type(EXECUTION_BINDING_PENDING_PATH) is not type(ROOT)
        or EXECUTION_BINDING_PENDING_PATH != expected_pending
    ):
        raise PrefixConstructionError("execution binding governed path differs")


def publish_execution_binding_bytes(
    raw: bytes, *, authorization_sha256: str,
) -> str:
    """Dormant exact-path publisher; no publication authority exists in this build."""
    validate_execution_binding_paths()
    if EXECUTION_BINDING_PUBLICATION_AUTHORIZATION_SHA256 is None:
        raise PrefixConstructionError("execution binding publication is not authorized")
    _require_sha(authorization_sha256, "binding publication authorization")
    if authorization_sha256 != EXECUTION_BINDING_PUBLICATION_AUTHORIZATION_SHA256:
        raise PrefixConstructionError("binding publication authorization differs")
    validate_execution_binding_bytes(raw)
    _publish_exact_file(
        EXECUTION_BINDING_PENDING_PATH, EXECUTION_BINDING_PATH, raw, mode=0o600
    )
    return sha256(raw)


def consume_completed_execution_binding() -> None:
    """Permanently dormant binding-only consumer with no execution capability."""
    validate_execution_binding_paths()
    if COMPLETED_EXECUTION_BINDING_SHA256 is None:
        raise PrefixConstructionError("completed execution binding is not authorized")
    _require_sha(COMPLETED_EXECUTION_BINDING_SHA256, "completed execution binding")
    raw = _read_nofollow_regular(
        EXECUTION_BINDING_PATH, maximum_bytes=1 << 20, required_mode=0o600
    )
    validate_execution_binding_bytes(raw, expected_sha256=COMPLETED_EXECUTION_BINDING_SHA256)
    raise PrefixConstructionError("prefix execution remains not authorized")


def execute_authorized_production_prefix() -> None:
    """Compatibility name for the permanently dormant binding-only consumer."""
    consume_completed_execution_binding()


class PrefixLauncher:
    """Immutable one-attempt publisher; source opening is injected and happens after state 000."""

    def __init__(
        self,
        layout: PrefixLayout,
        *,
        required_authorization_sha256: str | None,
        expected_source_sha256: str,
        lineage_sha256: str,
        variant_ids: Sequence[str],
        implementation_hashes: Mapping[str, str],
        runtime_identity_sha256: str,
        created_at_utc: str,
        prefix_first_month: str = PREFIX_FIRST_MONTH,
        prefix_last_month: str = PREFIX_LAST_MONTH,
        source_last_month: str = SOURCE_LAST_MONTH,
        fault: Callable[[str], None] | None = None,
    ) -> None:
        self.layout = layout
        self.required_authorization_sha256 = required_authorization_sha256
        self.expected_source_sha256 = expected_source_sha256
        self.lineage_sha256 = lineage_sha256
        self.variant_ids = tuple(variant_ids)
        self.implementation_hashes = dict(implementation_hashes)
        self.runtime_identity_sha256 = runtime_identity_sha256
        self.created_at_utc = created_at_utc
        self.prefix_first_month = prefix_first_month
        self.prefix_last_month = prefix_last_month
        self.source_last_month = source_last_month
        self.fault = fault or (lambda _point: None)
        self._production_binding: ProductionPrefixBinding | None = None
        _require_sha(expected_source_sha256, "source panel")
        _require_sha(lineage_sha256, "lineage")
        _require_sha(runtime_identity_sha256, "runtime identity")
        if set(implementation_hashes) != IMPLEMENTATION_PATHS or any(
            not isinstance(v, str) or _SHA.fullmatch(v) is None
            for v in implementation_hashes.values()
        ):
            raise PrefixConstructionError("implementation hashes differ")
        if not isinstance(created_at_utc, str) or _UTC.fullmatch(created_at_utc) is None:
            raise PrefixConstructionError("audit timestamp grammar differs")

    @classmethod
    def production(
        cls,
        *,
        implementation_hashes: Mapping[str, str],
        runtime_identity_sha256: str,
        created_at_utc: str,
        fault: Callable[[str], None] | None = None,
    ) -> "PrefixLauncher":
        validate_production_binding()
        launcher = cls(
            PRODUCTION_BINDING.layout,
            required_authorization_sha256=PRODUCTION_EXECUTION_AUTHORIZATION_SHA256,
            expected_source_sha256=PRODUCTION_BINDING.source_panel_sha256,
            lineage_sha256=PRODUCTION_BINDING.lineage_sha256,
            variant_ids=PRODUCTION_BINDING.variant_ids,
            implementation_hashes=implementation_hashes,
            runtime_identity_sha256=runtime_identity_sha256,
            created_at_utc=created_at_utc,
            prefix_first_month=PRODUCTION_BINDING.prefix_first_month,
            prefix_last_month=PRODUCTION_BINDING.prefix_last_month,
            source_last_month=PRODUCTION_BINDING.source_last_month,
            fault=fault,
        )
        launcher._production_binding = PRODUCTION_BINDING
        return launcher

    @property
    def production_binding(self) -> ProductionPrefixBinding | None:
        return self._production_binding

    def launch(self, authorization_sha256: str, source_factory: Callable[[], BinaryIO]) -> bytes:
        if self.required_authorization_sha256 is None:
            raise PrefixConstructionError("prefix execution has not been separately authorized")
        _require_sha(authorization_sha256, "execution authorization")
        if authorization_sha256 != self.required_authorization_sha256:
            raise PrefixConstructionError("execution authorization differs")
        self._require_fresh()
        attempt = prefix_attempt_id(self.expected_source_sha256, self.lineage_sha256)
        state000 = self._state(
            "000", "STARTED", attempt, None, None,
            {
                "governance_hashes": GOVERNANCE_HASHES,
                "implementation_hashes": self.implementation_hashes,
                "runtime_identity_sha256": self.runtime_identity_sha256,
                "input_identity_hashes": {
                    "lineage_sha256": self.lineage_sha256,
                    "source_panel_sha256": self.expected_source_sha256,
                },
            }, None,
        )
        self._publish_state("000", state000)
        self.fault("after_state_000")

        with source_factory() as source:
            prefix = construct_prefix_bytes(
                source,
                expected_source_sha256=self.expected_source_sha256,
                variant_ids=self.variant_ids,
                prefix_first_month=self.prefix_first_month,
                prefix_last_month=self.prefix_last_month,
                source_last_month=self.source_last_month,
            )
        manifest = build_manifest(prefix, lineage_sha256=self.lineage_sha256, attempt_id=attempt)
        self._write_exclusive(self.layout.panel_pending, prefix.panel, 0o600)
        self.fault("after_panel_pending")
        self._write_exclusive(self.layout.manifest_pending, manifest, 0o600)
        state010 = self._state(
            "010", "PRIVATE_PENDING", attempt, self.layout.state("000"), sha256(state000),
            {
                "private_ledger_pending_bytes": prefix.prefix_panel_bytes,
                "private_ledger_pending_sha256": prefix.prefix_panel_sha256,
                "private_manifest_pending_bytes": len(manifest),
                "private_manifest_pending_sha256": sha256(manifest),
            }, None,
        )
        self._publish_state("010", state010)
        self.fault("after_state_010")
        self._promote(self.layout.panel_pending, self.layout.panel_final, 0o600)
        self._promote(self.layout.manifest_pending, self.layout.manifest_final, 0o600)
        state020 = self._state(
            "020", "PRIVATE_COMPLETE", attempt, self.layout.state("010"), sha256(state010),
            {
                "private_ledger_bytes": prefix.prefix_panel_bytes,
                "private_ledger_sha256": prefix.prefix_panel_sha256,
                "private_manifest_bytes": len(manifest),
                "private_manifest_sha256": sha256(manifest),
            }, None,
        )
        self._publish_state("020", state020)
        self.fault("after_state_020")
        receipt = self._receipt(prefix, manifest, attempt, sha256(state020))
        self._write_exclusive(self.layout.receipt_pending, receipt, 0o644)
        state030 = self._state(
            "030", "RECEIPT_PENDING", attempt, self.layout.state("020"), sha256(state020),
            {"public_receipt_pending_bytes": len(receipt), "public_receipt_pending_sha256": sha256(receipt)},
            json.loads(receipt),
        )
        self._publish_state("030", state030)
        self.fault("after_state_030")
        self._promote(self.layout.receipt_pending, self.layout.receipt_final, 0o644)
        state040 = self._state(
            "040", "PUBLIC_COMPLETE", attempt, self.layout.state("030"), sha256(state030),
            {"public_receipt_bytes": len(receipt), "public_receipt_sha256": sha256(receipt)}, None,
        )
        self._publish_state("040", state040)
        if self.recover() != "PUBLIC_COMPLETE":
            raise PrefixConstructionError("terminal prefix publication did not authenticate")
        return _read_regular(self.layout.receipt_final, 0o644)

    def recover(self) -> str:
        try:
            return self._recover_once()
        except PrefixConstructionError as original:
            if (
                self.layout.state("000").exists()
                and not self.layout.state("040").exists()
                and not self.layout.state("900").exists()
            ):
                try:
                    self.publish_failure("STATE_MISMATCH", "RECOVERY")
                    return self._recover_once()
                except PrefixConstructionError:
                    pass
            raise original

    def _recover_once(self) -> str:
        """Inspect only materialized output bytes; never opens the source or retries work."""
        corrupt_evidence = (
            self._consumed_corrupt_evidence_path()
            if self._state000_is_only_consumption()
            else None
        )
        if corrupt_evidence is not None or self._consumed_corrupt_artifact_exists():
            return self._recover_consumed_corrupt()
        failure_path, failure_pending = self.layout.state("900"), self.layout.state_pending("900")
        if self.layout.state("000").exists() and (failure_path.exists() or failure_pending.exists()):
            states = self._final_states_only()
            if not states:
                raise PrefixConstructionError("failure state has no consumed predecessor")
            self._authenticate_state000(states[0][1])
            return self._recover_failure(states)
        states = self._contiguous_states()
        if not states:
            return "FRESH"
        self._authenticate_state000(states[0][1])
        if failure_path.exists() or failure_pending.exists():
            return self._recover_failure(states)
        highest = states[-1][0]
        if highest == "040":
            self._authenticate_terminal(states)
            return "PUBLIC_COMPLETE"
        if highest == "030":
            prefix_value, manifest, state020_raw = self._authenticate_private_complete(states)
            receipt = self._receipt(prefix_value, manifest, states[-1][1]["attempt_id"], sha256(state020_raw))
            if states[-1][1]["embedded_public_artifact"] != json.loads(receipt):
                raise PrefixConstructionError("state-030 embedded receipt differs")
            hashes = states[-1][1]["output_hashes"]
            if len(receipt) != hashes["public_receipt_pending_bytes"] or sha256(receipt) != hashes["public_receipt_pending_sha256"]:
                raise PrefixConstructionError("state-bound receipt differs")
            self._ensure_publication(self.layout.receipt_pending, self.layout.receipt_final, receipt, 0o644, "public receipt")
            state040 = self._state(
                "040", "PUBLIC_COMPLETE", states[-1][1]["attempt_id"], self.layout.state("030"),
                sha256(states[-1][2]),
                {"public_receipt_bytes": len(receipt), "public_receipt_sha256": sha256(receipt)}, None,
            )
            self._publish_state("040", state040)
            return self.recover()
        if highest == "020":
            prefix_value, manifest, state020_raw = self._authenticate_private_complete(states)
            receipt = self._receipt(prefix_value, manifest, states[-1][1]["attempt_id"], sha256(state020_raw))
            self._ensure_pending(self.layout.receipt_pending, self.layout.receipt_final, receipt, 0o644, "public receipt")
            state030 = self._state(
                "030", "RECEIPT_PENDING", states[-1][1]["attempt_id"], self.layout.state("020"), sha256(state020_raw),
                {"public_receipt_pending_bytes": len(receipt), "public_receipt_pending_sha256": sha256(receipt)}, json.loads(receipt),
            )
            self._publish_state("030", state030)
            return self.recover()
        if highest == "010":
            hashes = states[-1][1]["output_hashes"]
            self._materialize_bound(
                self.layout.panel_pending, self.layout.panel_final, 0o600,
                hashes["private_ledger_pending_bytes"], hashes["private_ledger_pending_sha256"], "state-010 panel",
            )
            self._materialize_bound(
                self.layout.manifest_pending, self.layout.manifest_final, 0o600,
                hashes["private_manifest_pending_bytes"], hashes["private_manifest_pending_sha256"], "state-010 manifest",
            )
            state020 = self._state(
                "020", "PRIVATE_COMPLETE", states[-1][1]["attempt_id"], self.layout.state("010"), sha256(states[-1][2]),
                {
                    "private_ledger_bytes": hashes["private_ledger_pending_bytes"],
                    "private_ledger_sha256": hashes["private_ledger_pending_sha256"],
                    "private_manifest_bytes": hashes["private_manifest_pending_bytes"],
                    "private_manifest_sha256": hashes["private_manifest_pending_sha256"],
                }, None,
            )
            self._publish_state("020", state020)
            return self.recover()
        self.publish_failure("STATE_MISMATCH", "RECOVERY")
        return "PUBLIC_FAILED"

    def _consumed_corrupt_artifact_exists(self) -> bool:
        return any(path.exists() for path in (
            self.layout.state("990"), self.layout.state_pending("990"),
            self.layout.consumed_corrupt_final, self.layout.consumed_corrupt_pending,
        ))

    def _state000_is_only_consumption(self) -> bool:
        return not any(
            self.layout.state(ordinal).exists() or self.layout.state_pending(ordinal).exists()
            for ordinal in ("010", "020", "030", "040", "900")
        )

    def _consumed_corrupt_evidence_path(self) -> pathlib.Path | None:
        paths = (
            (self.layout.state("000"),)
            if self.layout.state("000").exists()
            else (self.layout.state_pending("000"),)
        )
        for path in paths:
            if not path.exists():
                continue
            try:
                raw = _read_regular(path, 0o600)
                value = _load_exact_json(raw)
                _validate_state(value, "000", "STARTED")
                self._authenticate_state000(value)
            except PrefixConstructionError:
                return path
        return None

    def _recover_consumed_corrupt(self) -> str:
        if not self._state000_is_only_consumption():
            raise PrefixConstructionError("consumed-corrupt terminal coexists with later state")
        evidence_path = self._consumed_corrupt_evidence_path()
        if evidence_path is None:
            evidence_path = self._evidence_path_from_consumed_artifacts()
        if evidence_path is None or not evidence_path.exists():
            raise PrefixConstructionError("consumed-corrupt terminal has no torn state-000 evidence")
        torn = _read_regular(evidence_path, 0o600)
        receipt = self._consumed_corrupt_receipt(evidence_path, torn)
        self._ensure_state990_publication(
            self.layout.consumed_corrupt_pending, self.layout.consumed_corrupt_final,
            receipt, 0o644, "consumed-corrupt receipt",
        )
        state990 = self._consumed_corrupt_state(evidence_path, torn, receipt)
        self._ensure_state990_publication(
            self.layout.state_pending("990"), self.layout.state("990"),
            state990, 0o600, "consumed-corrupt terminal state",
        )
        return self._authenticate_consumed_corrupt_terminal(evidence_path, torn)

    def _evidence_path_from_consumed_artifacts(self) -> pathlib.Path | None:
        candidates = (
            (self.layout.state("990"), 0o600, True),
            (self.layout.state_pending("990"), 0o600, True),
            (self.layout.consumed_corrupt_final, 0o644, False),
            (self.layout.consumed_corrupt_pending, 0o644, False),
        )
        for path, mode, is_state in candidates:
            if not path.exists():
                continue
            try:
                value = _load_exact_json(_read_regular(path, mode))
                if is_state:
                    _validate_state(value, "990", "CONSUMED_CORRUPT")
                    value = value["embedded_public_artifact"]
                else:
                    _validate_consumed_corrupt_receipt(value)
                evidence = pathlib.Path(value["torn_state_000_path"])
                if evidence in {self.layout.state("000"), self.layout.state_pending("000")}:
                    return evidence
            except PrefixConstructionError:
                continue
        return None

    def _consumed_corrupt_receipt(self, evidence_path: pathlib.Path, torn: bytes) -> bytes:
        return canonical_json({
            "active_weight": 0,
            "artifact": "PMO1_phase_B_prefix_v1_consumed_corrupt_receipt",
            "attempt_id": prefix_attempt_id(self.expected_source_sha256, self.lineage_sha256),
            "authority": AUTHORITY,
            "disposition": "torn_state_000_irrevocably_consumed_no_retry",
            "governance_hashes": GOVERNANCE_HASHES,
            "schema_version": "1.0",
            "status": "consumed_corrupt",
            "torn_state_000_bytes": len(torn),
            "torn_state_000_path": str(evidence_path),
            "torn_state_000_sha256": sha256(torn),
        })

    def _consumed_corrupt_state(
        self, evidence_path: pathlib.Path, torn: bytes, receipt: bytes,
    ) -> bytes:
        return self._state(
            "990", "CONSUMED_CORRUPT",
            prefix_attempt_id(self.expected_source_sha256, self.lineage_sha256),
            evidence_path, sha256(torn),
            {
                "consumed_corrupt_receipt_bytes": len(receipt),
                "consumed_corrupt_receipt_sha256": sha256(receipt),
                "torn_state_000_bytes": len(torn),
                "torn_state_000_sha256": sha256(torn),
            },
            json.loads(receipt),
            created_at_utc=STATE_990_CREATED_AT_UTC,
        )

    def _authenticate_consumed_corrupt_terminal(
        self, evidence_path: pathlib.Path, torn: bytes,
    ) -> str:
        state_raw = _read_regular(self.layout.state("990"), 0o600)
        state = _load_exact_json(state_raw)
        _validate_state(state, "990", "CONSUMED_CORRUPT")
        receipt = _read_regular(self.layout.consumed_corrupt_final, 0o644)
        receipt_value = _load_exact_json(receipt)
        _validate_consumed_corrupt_receipt(receipt_value)
        expected_receipt = self._consumed_corrupt_receipt(evidence_path, torn)
        expected_state = self._consumed_corrupt_state(evidence_path, torn, expected_receipt)
        if receipt != expected_receipt or state_raw != expected_state:
            raise PrefixConstructionError("consumed-corrupt terminal cross-hash differs")
        if self.layout.consumed_corrupt_pending.exists() or self.layout.state_pending("990").exists():
            raise PrefixConstructionError("consumed-corrupt terminal has pending residue")
        return "CONSUMED_CORRUPT"

    def _recover_failure(self, states: Sequence[tuple[str, dict[str, object], bytes]]) -> str:
        failure_path, failure_pending = self.layout.state("900"), self.layout.state_pending("900")
        if not failure_path.exists():
            error_class, failed_stage = self._recoverable_failure_disposition(states[-1][1]["attempt_id"])
            self._repair_failure_publication(states, error_class, failed_stage)
        if failure_path.exists() and failure_pending.exists():
            expected_state = self._expected_failure_state(states, "STATE_MISMATCH", "RECOVERY")
            self._repair_pending_exact(failure_pending, expected_state, 0o600)
            self._promote(failure_pending, failure_path, 0o600)
        failure_raw = _read_regular(failure_path, 0o600)
        failure_state = _load_exact_json(failure_raw)
        _validate_state(failure_state, "900", "PUBLIC_FAILED")
        if (
            failure_state["predecessor_path"] != str(self.layout.state(states[-1][0]))
            or failure_state["predecessor_sha256"] != sha256(states[-1][2])
            or failure_state["attempt_id"] != states[-1][1]["attempt_id"]
        ):
            raise PrefixConstructionError("failure state chain differs")
        embedded = canonical_json(failure_state["embedded_public_artifact"])
        if self.layout.failure_pending.exists():
            self._repair_pending_exact(self.layout.failure_pending, embedded, 0o644)
        self._materialize_bound(
            self.layout.failure_pending, self.layout.failure_final, 0o644,
            len(embedded), sha256(embedded), "failure receipt",
        )
        if _read_regular(self.layout.failure_final, 0o644) != embedded:
            raise PrefixConstructionError("failure receipt binding differs")
        return "PUBLIC_FAILED"

    def _recoverable_failure_disposition(self, attempt: object) -> tuple[str, str]:
        candidates = (
            self.layout.state_pending("900"), self.layout.failure_final, self.layout.failure_pending,
        )
        for path in candidates:
            if not path.exists():
                continue
            mode = 0o600 if path == self.layout.state_pending("900") else 0o644
            try:
                value = _load_exact_json(_read_regular(path, mode))
                if path == self.layout.state_pending("900"):
                    _validate_state(value, "900", "PUBLIC_FAILED")
                    value = value["embedded_public_artifact"]
                else:
                    _validate_failure_receipt(value)
                if value["attempt_id"] == attempt:
                    return value["error_class"], value["failed_stage"]
            except PrefixConstructionError:
                continue
        return "STATE_MISMATCH", "RECOVERY"

    def _repair_failure_publication(
        self, states: Sequence[tuple[str, dict[str, object], bytes]],
        error_class: str = "STATE_MISMATCH", failed_stage: str = "RECOVERY",
    ) -> bytes:
        receipt = self._failure_receipt(states[-1][1]["attempt_id"], error_class, failed_stage)
        self._ensure_repairable_publication(
            self.layout.failure_pending, self.layout.failure_final, receipt, 0o644, "failure receipt"
        )
        state900 = self._expected_failure_state(states, error_class, failed_stage)
        if self.layout.state("900").exists():
            if _read_regular(self.layout.state("900"), 0o600) != state900:
                raise PrefixConstructionError("failure state collision")
        else:
            self._repair_pending_exact(self.layout.state_pending("900"), state900, 0o600)
            self._promote(self.layout.state_pending("900"), self.layout.state("900"), 0o600)
        return receipt

    def _expected_failure_state(
        self, states: Sequence[tuple[str, dict[str, object], bytes]],
        error_class: str, failed_stage: str,
    ) -> bytes:
        receipt = self._failure_receipt(states[-1][1]["attempt_id"], error_class, failed_stage)
        return self._state(
            "900", "PUBLIC_FAILED", states[-1][1]["attempt_id"],
            self.layout.state(states[-1][0]), sha256(states[-1][2]),
            {"failure_receipt_bytes": len(receipt), "failure_receipt_sha256": sha256(receipt)},
            json.loads(receipt),
        )

    def _failure_receipt(self, attempt: object, error_class: str, failed_stage: str) -> bytes:
        if error_class not in _FAILURE_ERRORS or failed_stage not in _FAILURE_STAGES:
            raise PrefixConstructionError("failure enum differs")
        _require_sha(attempt, "attempt")  # type: ignore[arg-type]
        return canonical_json({
            "active_weight": 0,
            "artifact": "PMO1_phase_B_prefix_v1_failure_receipt",
            "attempt_id": attempt,
            "authority": AUTHORITY,
            "error_class": error_class,
            "error_message_sha256": sha256(f"{error_class}:{failed_stage}".encode("ascii")),
            "failed_stage": failed_stage,
            "governance_hashes": GOVERNANCE_HASHES,
            "schema_version": "1.0",
            "status": "failed",
        })

    def _repair_pending_exact(self, pending: pathlib.Path, raw: bytes, mode: int) -> None:
        if pending.exists():
            try:
                observed = _read_regular(pending, mode)
            except PrefixConstructionError:
                observed = None
            if observed == raw:
                return
            self.fault(f"before_repair_unlink:{pending.name}")
            pending.unlink()
            self.fault(f"after_repair_unlink:{pending.name}")
            _fsync_parent(pending)
            self.fault(f"after_repair_parent_fsync:{pending.name}")
        self._write_exclusive(pending, raw, mode)

    def _remove_pending_durably(self, pending: pathlib.Path) -> None:
        self.fault(f"before_repair_unlink:{pending.name}")
        pending.unlink()
        self.fault(f"after_repair_unlink:{pending.name}")
        _fsync_parent(pending)
        self.fault(f"after_repair_parent_fsync:{pending.name}")

    def _ensure_state990_publication(
        self, pending: pathlib.Path, final: pathlib.Path, raw: bytes, mode: int, label: str,
    ) -> bytes:
        """Repair only empty or exact proper-prefix pending bytes for state 990."""
        if final.exists():
            observed_final = _read_regular(final, mode)
            if observed_final != raw:
                raise PrefixConstructionError(f"{label} final collision")
            if pending.exists():
                observed_pending = _read_regular(pending, mode)
                if observed_pending != raw:
                    raise PrefixConstructionError(f"{label} pending conflict")
                self._remove_pending_durably(pending)
            return observed_final
        if pending.exists():
            observed_pending = _read_regular(pending, mode)
            if observed_pending != raw:
                if len(observed_pending) >= len(raw) or not raw.startswith(observed_pending):
                    raise PrefixConstructionError(f"{label} pending conflict")
                self._remove_pending_durably(pending)
        if not pending.exists():
            self._write_exclusive(pending, raw, mode)
        self._promote(pending, final, mode)
        return _read_regular(final, mode)

    def _ensure_repairable_publication(
        self, pending: pathlib.Path, final: pathlib.Path, raw: bytes, mode: int, label: str,
    ) -> bytes:
        if final.exists():
            observed = _read_regular(final, mode)
            if observed != raw:
                raise PrefixConstructionError(f"{label} final collision")
            if pending.exists():
                self._repair_pending_exact(pending, raw, mode)
                self._promote(pending, final, mode)
            return observed
        self._repair_pending_exact(pending, raw, mode)
        self._promote(pending, final, mode)
        return _read_regular(final, mode)

    def _final_states_only(self) -> list[tuple[str, dict[str, object], bytes]]:
        states: list[tuple[str, dict[str, object], bytes]] = []
        for ordinal, name in _STATE_ORDER:
            path = self.layout.state(ordinal)
            if not path.exists():
                break
            raw = _read_regular(path, 0o600)
            value = _load_exact_json(raw)
            _validate_state(value, ordinal, name)
            self._validate_predecessor(value, ordinal, states)
            states.append((ordinal, value, raw))
        return states

    def _contiguous_states(self) -> list[tuple[str, dict[str, object], bytes]]:
        states: list[tuple[str, dict[str, object], bytes]] = []
        for ordinal, name in _STATE_ORDER:
            final, pending = self.layout.state(ordinal), self.layout.state_pending(ordinal)
            if final.exists() and pending.exists():
                self._promote(pending, final, 0o600)
            if not final.exists() and pending.exists():
                candidate = _read_regular(pending, 0o600)
                value = _load_exact_json(candidate)
                _validate_state(value, ordinal, name)
                self._validate_predecessor(value, ordinal, states)
                self._promote(pending, final, 0o600)
            if not final.exists():
                break
            raw = _read_regular(final, 0o600)
            value = _load_exact_json(raw)
            _validate_state(value, ordinal, name)
            self._validate_predecessor(value, ordinal, states)
            states.append((ordinal, value, raw))
        return states

    def _validate_predecessor(
        self, value: Mapping[str, object], ordinal: str,
        states: Sequence[tuple[str, Mapping[str, object], bytes]],
    ) -> None:
        if ordinal == "000":
            return
        if not states or (
            value["predecessor_path"] != str(self.layout.state(states[-1][0]))
            or value["predecessor_sha256"] != sha256(states[-1][2])
            or value["attempt_id"] != states[-1][1]["attempt_id"]
        ):
            raise PrefixConstructionError("immutable state chain differs")

    def _authenticate_private_complete(
        self, states: Sequence[tuple[str, dict[str, object], bytes]],
    ) -> tuple[PrefixBytes, bytes, bytes]:
        by_ordinal = {ordinal: (value, raw) for ordinal, value, raw in states}
        if "010" not in by_ordinal or "020" not in by_ordinal:
            raise PrefixConstructionError("private state chain is incomplete")
        state010, _state010_raw = by_ordinal["010"]
        state020, state020_raw = by_ordinal["020"]
        pending_hashes, final_hashes = state010["output_hashes"], state020["output_hashes"]
        expected_equalities = {
            "private_ledger_bytes": pending_hashes["private_ledger_pending_bytes"],
            "private_ledger_sha256": pending_hashes["private_ledger_pending_sha256"],
            "private_manifest_bytes": pending_hashes["private_manifest_pending_bytes"],
            "private_manifest_sha256": pending_hashes["private_manifest_pending_sha256"],
        }
        if final_hashes != expected_equalities:
            raise PrefixConstructionError("state-010/state-020 cross-hashes differ")
        panel = self._materialize_bound(
            self.layout.panel_pending, self.layout.panel_final, 0o600,
            final_hashes["private_ledger_bytes"], final_hashes["private_ledger_sha256"], "state-020 panel",
        )
        manifest = self._materialize_bound(
            self.layout.manifest_pending, self.layout.manifest_final, 0o600,
            final_hashes["private_manifest_bytes"], final_hashes["private_manifest_sha256"], "state-020 manifest",
        )
        manifest_value = _load_exact_json(manifest)
        _validate_manifest(manifest_value)
        if (
            manifest_value["attempt_id"] != state020["attempt_id"]
            or manifest_value["lineage_sha256"] != self.lineage_sha256
            or manifest_value["source_panel_sha256"] != self.expected_source_sha256
            or manifest_value["prefix_panel_bytes"] != len(panel)
            or manifest_value["prefix_panel_sha256"] != sha256(panel)
            or manifest_value["variant_count"] != len(self.variant_ids)
            or manifest_value["row_count"] != len(self.variant_ids) * len(
                calendar_months(self.prefix_first_month, self.prefix_last_month)
            )
        ):
            raise PrefixConstructionError("state-020 manifest cross-hashes differ")
        return PrefixBytes(
            panel=b"", source_panel_sha256=manifest_value["source_panel_sha256"],
            prefix_panel_sha256=manifest_value["prefix_panel_sha256"],
            prefix_panel_bytes=manifest_value["prefix_panel_bytes"],
            row_count=manifest_value["row_count"], variant_count=manifest_value["variant_count"],
        ), manifest, state020_raw

    def _authenticate_terminal(self, states: Sequence[tuple[str, dict[str, object], bytes]]) -> None:
        by_ordinal = {ordinal: (value, raw) for ordinal, value, raw in states}
        if "030" not in by_ordinal or "040" not in by_ordinal:
            raise PrefixConstructionError("terminal state chain is incomplete")
        prefix_value, manifest, state020_raw = self._authenticate_private_complete(states)
        state030, state030_raw = by_ordinal["030"]
        state040, _state040_raw = by_ordinal["040"]
        expected = self._receipt(prefix_value, manifest, state040["attempt_id"], sha256(state020_raw))
        if state030["embedded_public_artifact"] != json.loads(expected):
            raise PrefixConstructionError("terminal embedded receipt differs")
        if state030["output_hashes"] != {
            "public_receipt_pending_bytes": len(expected),
            "public_receipt_pending_sha256": sha256(expected),
        } or state040["output_hashes"] != {
            "public_receipt_bytes": len(expected),
            "public_receipt_sha256": sha256(expected),
        }:
            raise PrefixConstructionError("state-030/state-040 receipt cross-hashes differ")
        if state040["predecessor_sha256"] != sha256(state030_raw):
            raise PrefixConstructionError("terminal predecessor hash differs")
        actual = self._materialize_bound(
            self.layout.receipt_pending, self.layout.receipt_final, 0o644,
            len(expected), sha256(expected), "state-040 receipt",
        )
        if actual != expected:
            raise PrefixConstructionError("terminal receipt bytes differ")

    def _materialize_bound(
        self, pending: pathlib.Path, final: pathlib.Path, mode: int,
        expected_bytes: object, expected_sha: object, label: str,
    ) -> bytes:
        _require_positive_integer(expected_bytes, f"{label} bytes")
        _require_sha(expected_sha, label)  # type: ignore[arg-type]
        pending_raw = _read_regular(pending, mode) if pending.exists() else None
        final_raw = _read_regular(final, mode) if final.exists() else None
        for raw in (pending_raw, final_raw):
            if raw is not None and (len(raw) != expected_bytes or sha256(raw) != expected_sha):
                raise PrefixConstructionError(f"{label} hash or byte count differs")
        if final_raw is None:
            if pending_raw is None:
                raise PrefixConstructionError(f"{label} is unavailable")
            self._promote(pending, final, mode)
            final_raw = _read_regular(final, mode)
        elif pending_raw is not None:
            self._promote(pending, final, mode)
        return final_raw

    def _ensure_publication(
        self, pending: pathlib.Path, final: pathlib.Path, raw: bytes, mode: int, label: str,
    ) -> bytes:
        if not pending.exists() and not final.exists():
            self._write_exclusive(pending, raw, mode)
        return self._materialize_bound(pending, final, mode, len(raw), sha256(raw), label)

    def _ensure_pending(
        self, pending: pathlib.Path, final: pathlib.Path, raw: bytes, mode: int, label: str,
    ) -> bytes:
        if final.exists():
            raise PrefixConstructionError(f"{label} final exists before its publishing state")
        if pending.exists():
            observed = _read_regular(pending, mode)
            if observed != raw:
                raise PrefixConstructionError(f"{label} pending bytes differ")
            return observed
        self._write_exclusive(pending, raw, mode)
        return raw

    def publish_failure(self, error_class: str, failed_stage: str) -> bytes:
        if error_class not in _FAILURE_ERRORS or failed_stage not in _FAILURE_STAGES:
            raise PrefixConstructionError("failure enum differs")
        if self.layout.state("900").exists():
            raise PrefixConstructionError("failure state already exists")
        predecessor: tuple[str, dict[str, object], bytes] | None = None
        for ordinal, state_name in _STATE_ORDER:
            path = self.layout.state(ordinal)
            if not path.exists():
                break
            raw = _read_regular(path, 0o600)
            value = _load_exact_json(raw)
            _validate_state(value, ordinal, state_name)
            if predecessor and (
                value["predecessor_path"] != str(self.layout.state(predecessor[0]))
                or value["predecessor_sha256"] != sha256(predecessor[2])
            ):
                raise PrefixConstructionError("immutable state chain differs")
            predecessor = (ordinal, value, raw)
        if predecessor is None or predecessor[0] == "040":
            raise PrefixConstructionError("failure transition is not legal")
        states = [(predecessor[0], predecessor[1], predecessor[2])]
        return self._repair_failure_publication(states, error_class, failed_stage)

    def _authenticate_state000(self, value: Mapping[str, object]) -> None:
        expected = {
            "governance_hashes": GOVERNANCE_HASHES,
            "implementation_hashes": self.implementation_hashes,
            "runtime_identity_sha256": self.runtime_identity_sha256,
            "input_identity_hashes": {
                "lineage_sha256": self.lineage_sha256,
                "source_panel_sha256": self.expected_source_sha256,
            },
        }
        if value["output_hashes"] != expected:
            raise PrefixConstructionError("state-000 authenticated inputs differ")
        if value["attempt_id"] != prefix_attempt_id(self.expected_source_sha256, self.lineage_sha256):
            raise PrefixConstructionError("state-000 attempt identity differs")

    def _require_fresh(self) -> None:
        for path in self.layout.all_paths():
            try:
                os.lstat(path)
            except FileNotFoundError:
                continue
            raise PrefixConstructionError("output collision in fresh namespace")

    def _state(self, ordinal: str, state: str, attempt: str, predecessor: pathlib.Path | None,
               predecessor_sha: str | None, output_hashes: Mapping[str, object], embedded: object,
               *, created_at_utc: str | None = None) -> bytes:
        value = {
            "artifact": "PMO1_phase_B_prefix_v1_state",
            "attempt_id": attempt,
            "authority": AUTHORITY,
            "created_at_utc": self.created_at_utc if created_at_utc is None else created_at_utc,
            "embedded_public_artifact": embedded,
            "ordinal": ordinal,
            "output_hashes": dict(output_hashes),
            "predecessor_path": None if predecessor is None else str(predecessor),
            "predecessor_sha256": predecessor_sha,
            "schema_version": "1.0",
            "state": state,
        }
        _validate_state(value, ordinal, state)
        return canonical_json(value)

    def _receipt(self, prefix: PrefixBytes, manifest: bytes, attempt: str, state020_sha: str) -> bytes:
        return canonical_json({
            "active_weight": 0,
            "artifact": "PMO1_phase_B_prefix_v1_public_receipt",
            "attempt_id": attempt,
            "authority": AUTHORITY,
            "lineage_sha256": self.lineage_sha256,
            "manifest_bytes": len(manifest),
            "manifest_sha256": sha256(manifest),
            "prefix_first_month": PREFIX_FIRST_MONTH,
            "prefix_last_month": PREFIX_LAST_MONTH,
            "prefix_panel_bytes": prefix.prefix_panel_bytes,
            "prefix_panel_sha256": prefix.prefix_panel_sha256,
            "row_count": prefix.row_count,
            "schema_version": "1.0",
            "source_panel_sha256": prefix.source_panel_sha256,
            "state_020_sha256": state020_sha,
            "status": "completed_pending_terminal_review",
            "variant_count": prefix.variant_count,
        })

    def _publish_state(self, ordinal: str, raw: bytes) -> None:
        pending = self.layout.state_pending(ordinal)
        self._write_exclusive(pending, raw, 0o600)
        self._promote(pending, self.layout.state(ordinal), 0o600)

    def _write_exclusive(self, path: pathlib.Path, raw: bytes, mode: int) -> None:
        self.fault(f"before_create:{path.name}")
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        try:
            self.fault(f"after_create:{path.name}")
            offset = 0
            while offset < len(raw):
                written = os.write(descriptor, raw[offset:])
                if written <= 0:
                    raise PrefixConstructionError("exclusive write made no progress")
                offset += written
            self.fault(f"after_payload_write:{path.name}")
            os.fsync(descriptor)
            self.fault(f"after_file_fsync:{path.name}")
        finally:
            os.close(descriptor)
        self.fault(f"before_parent_fsync:{path.name}")
        _fsync_parent(path)
        self.fault(f"after_parent_fsync:{path.name}")
        self.fault(f"after_write:{path.name}")

    def _promote(self, pending: pathlib.Path, final: pathlib.Path, mode: int) -> None:
        raw = _read_regular(pending, mode)
        self.fault(f"before_link:{final.name}")
        try:
            os.link(pending, final, follow_symlinks=False)
        except FileExistsError as exc:
            if _read_regular(final, mode) != raw:
                raise PrefixConstructionError("publication collision") from exc
        self.fault(f"after_link:{final.name}")
        self.fault(f"before_final_parent_fsync:{final.name}")
        _fsync_parent(final)
        self.fault(f"after_final_parent_fsync:{final.name}")
        self.fault(f"before_pending_unlink:{pending.name}")
        pending.unlink()
        self.fault(f"after_pending_unlink:{pending.name}")
        self.fault(f"before_pending_parent_fsync:{pending.name}")
        _fsync_parent(pending)
        self.fault(f"after_pending_parent_fsync:{pending.name}")

    def _verify_pending(self, hashes: Mapping[str, object]) -> None:
        panel = _read_regular(self.layout.panel_pending, 0o600)
        manifest = _read_regular(self.layout.manifest_pending, 0o600)
        if len(panel) != hashes["private_ledger_pending_bytes"] or sha256(panel) != hashes["private_ledger_pending_sha256"]:
            raise PrefixConstructionError("state-bound pending panel differs")
        if len(manifest) != hashes["private_manifest_pending_bytes"] or sha256(manifest) != hashes["private_manifest_pending_sha256"]:
            raise PrefixConstructionError("state-bound pending manifest differs")


def _csv_field_slices(row: bytes) -> tuple[bytes, ...]:
    """Validate one ASCII CSV record and return raw, unescaped field slices."""
    if not row or any(byte > 0x7F or byte == 0 for byte in row):
        raise PrefixConstructionError("CSV row is not bounded ASCII")
    fields: list[bytes] = []
    index = 0
    while True:
        if index < len(row) and row[index] == 0x22:
            index += 1
            value = bytearray()
            while True:
                if index >= len(row):
                    raise PrefixConstructionError("CSV quoted field is unterminated")
                if row[index] == 0x22:
                    if index + 1 < len(row) and row[index + 1] == 0x22:
                        value.append(0x22)
                        index += 2
                        continue
                    index += 1
                    break
                value.append(row[index])
                index += 1
            if index < len(row) and row[index] != 0x2C:
                raise PrefixConstructionError("CSV bytes follow a closing quote")
            fields.append(bytes(value))
        else:
            start = index
            while index < len(row) and row[index] != 0x2C:
                if row[index] == 0x22:
                    raise PrefixConstructionError("CSV quote occurs in an unquoted field")
                index += 1
            fields.append(row[start:index])
        if index == len(row):
            break
        index += 1
        if index == len(row):
            fields.append(b"")
            break
    return tuple(fields)


def _csv_identity_and_width(row: bytes) -> tuple[tuple[bytes, bytes], int]:
    """Validate all framing while materializing only the first two identity fields."""
    if not row or any(byte > 0x7F or byte == 0 for byte in row):
        raise PrefixConstructionError("CSV row is not bounded ASCII")
    identities: list[bytes] = []
    field_count = 0
    index = 0
    while True:
        capture = field_count < 2
        value = bytearray() if capture else None
        if index < len(row) and row[index] == 0x22:
            index += 1
            while True:
                if index >= len(row):
                    raise PrefixConstructionError("CSV quoted field is unterminated")
                if row[index] == 0x22:
                    if index + 1 < len(row) and row[index + 1] == 0x22:
                        if value is not None:
                            value.append(0x22)
                        index += 2
                        continue
                    index += 1
                    break
                if value is not None:
                    value.append(row[index])
                index += 1
            if index < len(row) and row[index] != 0x2C:
                raise PrefixConstructionError("CSV bytes follow a closing quote")
        else:
            start = index
            while index < len(row) and row[index] != 0x2C:
                if row[index] == 0x22:
                    raise PrefixConstructionError("CSV quote occurs in an unquoted field")
                index += 1
            if value is not None:
                value.extend(row[start:index])
        if value is not None:
            identities.append(bytes(value))
        field_count += 1
        if index == len(row):
            break
        index += 1
        if index == len(row):
            field_count += 1
            break
    if len(identities) != 2:
        raise PrefixConstructionError("source identity fields are unavailable")
    return (identities[0], identities[1]), field_count


def _bounded_line(line: bytes, maximum: int, label: str) -> None:
    if not line or len(line) > maximum or not line.endswith(b"\n") or b"\r" in line:
        raise PrefixConstructionError(f"{label} framing differs")
    if line.endswith(b"\n\n"):
        raise PrefixConstructionError(f"{label} framing differs")


def _ascii_variant(value: str) -> bytes:
    try:
        raw = value.encode("ascii")
    except (AttributeError, UnicodeEncodeError) as exc:
        raise PrefixConstructionError("variant identity is not ASCII") from exc
    if _VARIANT.fullmatch(raw) is None:
        raise PrefixConstructionError("variant identity grammar differs")
    return raw


def _next_month(value: str) -> str:
    year, month = map(int, value.split("-"))
    return f"{year + (month == 12):04d}-{1 if month == 12 else month + 1:02d}"


def _require_sha(value: str, label: str) -> None:
    if not isinstance(value, str) or _SHA.fullmatch(value) is None:
        raise PrefixConstructionError(f"{label} SHA256 differs")


def _load_exact_json(raw: bytes) -> dict[str, object]:
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise PrefixConstructionError("canonical JSON has duplicate keys")
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PrefixConstructionError("canonical JSON parse failed") from exc
    if type(value) is not dict or canonical_json(value) != raw:
        raise PrefixConstructionError("canonical JSON bytes differ")
    return value


def _validate_state(value: Mapping[str, object], ordinal: str, state: str) -> None:
    if set(value) != _STATE_KEYS:
        raise PrefixConstructionError("state schema differs")
    if value["artifact"] != "PMO1_phase_B_prefix_v1_state" or value["schema_version"] != "1.0":
        raise PrefixConstructionError("state identity differs")
    if value["ordinal"] != ordinal or value["state"] != state or value["authority"] != AUTHORITY:
        raise PrefixConstructionError("state transition differs")
    if not isinstance(value["created_at_utc"], str) or _UTC.fullmatch(value["created_at_utc"]) is None:
        raise PrefixConstructionError("state audit timestamp differs")
    if ordinal == "990" and value["created_at_utc"] != STATE_990_CREATED_AT_UTC:
        raise PrefixConstructionError("state-990 fixed timestamp differs")
    _require_sha(value["attempt_id"], "attempt")  # type: ignore[arg-type]
    output_hashes = value["output_hashes"]
    if type(output_hashes) is not dict or set(output_hashes) != _OUTPUT_HASH_KEYS.get(ordinal):
        raise PrefixConstructionError("ordinal-specific output hash schema differs")
    if ordinal == "000":
        if output_hashes["governance_hashes"] != GOVERNANCE_HASHES:
            raise PrefixConstructionError("state-000 governance hashes differ")
        implementations = output_hashes["implementation_hashes"]
        if type(implementations) is not dict or set(implementations) != IMPLEMENTATION_PATHS:
            raise PrefixConstructionError("state-000 implementation schema differs")
        for implementation_sha in implementations.values():
            _require_sha(implementation_sha, "implementation")
        _require_sha(output_hashes["runtime_identity_sha256"], "runtime identity")
        inputs = output_hashes["input_identity_hashes"]
        if type(inputs) is not dict or set(inputs) != {"lineage_sha256", "source_panel_sha256"}:
            raise PrefixConstructionError("state-000 input identity schema differs")
        _require_sha(inputs["lineage_sha256"], "lineage")
        _require_sha(inputs["source_panel_sha256"], "source panel")
    else:
        for key, item in output_hashes.items():
            if key.endswith("_bytes"):
                if ordinal == "990" and key == "torn_state_000_bytes":
                    _require_nonnegative_integer(item, key)
                else:
                    _require_positive_integer(item, key)
            else:
                _require_sha(item, key)
    if ordinal == "000":
        if value["predecessor_path"] is not None or value["predecessor_sha256"] is not None:
            raise PrefixConstructionError("initial predecessor differs")
    else:
        if not isinstance(value["predecessor_path"], str):
            raise PrefixConstructionError("state predecessor path differs")
        _require_sha(value["predecessor_sha256"], "predecessor")  # type: ignore[arg-type]
        if ordinal == "990" and not (
            value["predecessor_path"].endswith("/pmo1-phase-b-prefix-v1.state-000.json")
            or value["predecessor_path"].endswith("/.pmo1-phase-b-prefix-v1.state-000.json.pending")
        ):
            raise PrefixConstructionError("consumed-corrupt predecessor path differs")
    if ordinal in {"030", "900", "990"}:
        if type(value["embedded_public_artifact"]) is not dict:
            raise PrefixConstructionError("embedded public artifact differs")
        if ordinal == "030":
            _validate_success_receipt(value["embedded_public_artifact"])
        elif ordinal == "900":
            _validate_failure_receipt(value["embedded_public_artifact"])
        else:
            _validate_consumed_corrupt_receipt(value["embedded_public_artifact"])
    elif value["embedded_public_artifact"] is not None:
        raise PrefixConstructionError("unexpected embedded public artifact")


def _validate_manifest(value: Mapping[str, object]) -> None:
    if type(value) is not dict or set(value) != _PREFIX_MANIFEST_KEYS:
        raise PrefixConstructionError("prefix manifest schema differs")
    if (
        value["artifact"] != "PMO1_phase_B_prefix_v1_private_manifest"
        or value["owner_profile_id"] != OWNER_PROFILE_ID
        or value["schema_version"] != "1.0"
        or value["prefix_first_month"] != PREFIX_FIRST_MONTH
        or value["prefix_last_month"] != PREFIX_LAST_MONTH
    ):
        raise PrefixConstructionError("prefix manifest fixed identity differs")
    for key in ("attempt_id", "lineage_sha256", "prefix_panel_sha256", "source_panel_sha256"):
        _require_sha(value[key], key)  # type: ignore[arg-type]
    for key in ("prefix_panel_bytes", "row_count", "variant_count"):
        _require_positive_integer(value[key], key)


def _validate_success_receipt(value: Mapping[str, object]) -> None:
    if type(value) is not dict or set(value) != _SUCCESS_RECEIPT_KEYS:
        raise PrefixConstructionError("prefix success receipt schema differs")
    if (
        value["active_weight"] != 0
        or type(value["active_weight"]) is not int
        or value["artifact"] != "PMO1_phase_B_prefix_v1_public_receipt"
        or value["authority"] != AUTHORITY
        or value["schema_version"] != "1.0"
        or value["status"] != "completed_pending_terminal_review"
        or value["prefix_first_month"] != PREFIX_FIRST_MONTH
        or value["prefix_last_month"] != PREFIX_LAST_MONTH
    ):
        raise PrefixConstructionError("prefix success receipt fixed identity differs")
    for key in (
        "attempt_id", "lineage_sha256", "manifest_sha256", "prefix_panel_sha256",
        "source_panel_sha256", "state_020_sha256",
    ):
        _require_sha(value[key], key)  # type: ignore[arg-type]
    for key in ("manifest_bytes", "prefix_panel_bytes", "row_count", "variant_count"):
        _require_positive_integer(value[key], key)


def _validate_failure_receipt(value: Mapping[str, object]) -> None:
    if type(value) is not dict or set(value) != _FAILURE_RECEIPT_KEYS:
        raise PrefixConstructionError("prefix failure receipt schema differs")
    if (
        value["active_weight"] != 0
        or type(value["active_weight"]) is not int
        or value["artifact"] != "PMO1_phase_B_prefix_v1_failure_receipt"
        or value["authority"] != AUTHORITY
        or value["governance_hashes"] != GOVERNANCE_HASHES
        or value["schema_version"] != "1.0"
        or value["status"] != "failed"
    ):
        raise PrefixConstructionError("prefix failure receipt fixed identity differs")
    _require_sha(value["attempt_id"], "attempt")  # type: ignore[arg-type]
    _require_sha(value["error_message_sha256"], "failure message")  # type: ignore[arg-type]
    if value["error_class"] not in _FAILURE_ERRORS or value["failed_stage"] not in _FAILURE_STAGES:
        raise PrefixConstructionError("prefix failure receipt enum differs")
    expected_message_sha = sha256(f"{value['error_class']}:{value['failed_stage']}".encode("ascii"))
    if value["error_message_sha256"] != expected_message_sha:
        raise PrefixConstructionError("prefix failure receipt message hash differs")


def _validate_consumed_corrupt_receipt(value: Mapping[str, object]) -> None:
    if type(value) is not dict or set(value) != _CONSUMED_CORRUPT_RECEIPT_KEYS:
        raise PrefixConstructionError("consumed-corrupt receipt schema differs")
    if (
        value["active_weight"] != 0
        or type(value["active_weight"]) is not int
        or value["artifact"] != "PMO1_phase_B_prefix_v1_consumed_corrupt_receipt"
        or value["authority"] != AUTHORITY
        or value["disposition"] != "torn_state_000_irrevocably_consumed_no_retry"
        or value["governance_hashes"] != GOVERNANCE_HASHES
        or value["schema_version"] != "1.0"
        or value["status"] != "consumed_corrupt"
    ):
        raise PrefixConstructionError("consumed-corrupt receipt fixed identity differs")
    _require_sha(value["attempt_id"], "consumed-corrupt attempt")  # type: ignore[arg-type]
    _require_sha(value["torn_state_000_sha256"], "torn state-000")  # type: ignore[arg-type]
    _require_nonnegative_integer(value["torn_state_000_bytes"], "torn state-000 bytes")
    if not isinstance(value["torn_state_000_path"], str) or not value["torn_state_000_path"]:
        raise PrefixConstructionError("consumed-corrupt torn path differs")


def _require_positive_integer(value: object, label: str) -> None:
    if type(value) is not int or value <= 0:
        raise PrefixConstructionError(f"{label} must be a positive integer")


def _require_nonnegative_integer(value: object, label: str) -> None:
    if type(value) is not int or value < 0:
        raise PrefixConstructionError(f"{label} must be a nonnegative integer")


def _validate_implementation_hashes(value: object) -> None:
    if type(value) is not dict or set(value) != IMPLEMENTATION_PATHS:
        raise PrefixConstructionError("binding implementation hash schema differs")
    for path, implementation_sha in value.items():
        if type(path) is not str:
            raise PrefixConstructionError("binding implementation path differs")
        _require_sha(implementation_sha, "binding implementation")


def _publish_exact_file(
    pending: pathlib.Path, final: pathlib.Path, raw: bytes, *, mode: int,
) -> None:
    """Durably publish one exact file; collisions and residue always fail closed."""
    if pending.exists() or final.exists():
        raise PrefixConstructionError("execution binding publication collision or residue")
    descriptor = os.open(
        pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode
    )
    try:
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written <= 0:
                raise PrefixConstructionError("execution binding write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_parent(pending)
    try:
        os.link(pending, final, follow_symlinks=False)
    except FileExistsError as exc:
        raise PrefixConstructionError("execution binding publication collision") from exc
    _fsync_parent(final)
    pending.unlink()
    _fsync_parent(pending)


def _read_regular(path: pathlib.Path, mode: int) -> bytes:
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode:
        raise PrefixConstructionError("published file type or mode differs")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        chunks: list[bytes] = []
        remaining = info.st_size
        while remaining:
            chunk = os.read(descriptor, min(1 << 20, remaining))
            if not chunk:
                raise PrefixConstructionError("published file ended early")
            chunks.append(chunk)
            remaining -= len(chunk)
        if os.read(descriptor, 1):
            raise PrefixConstructionError("published file size changed during read")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _open_nofollow_regular(path: pathlib.Path) -> int:
    if type(path) is not type(ROOT) or not path.is_absolute() or path in {ROOT, pathlib.Path("/")}:
        raise PrefixConstructionError("production no-follow path differs")
    components = path.parts[1:]
    directory = os.open("/", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
    descriptor: int | None = None
    try:
        for component in components[:-1]:
            child = os.open(
                component,
                os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY,
                dir_fd=directory,
            )
            os.close(directory)
            directory = child
        descriptor = os.open(
            components[-1], os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=directory
        )
        info = os.fstat(descriptor)
        path_info = os.stat(components[-1], dir_fd=directory, follow_symlinks=False)
        if (
            not stat.S_ISREG(info.st_mode)
            or (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino)
            or info.st_nlink < 1
        ):
            os.close(descriptor)
            raise PrefixConstructionError("production descriptor identity differs")
        return descriptor
    except OSError as exc:
        if descriptor is not None:
            os.close(descriptor)
        raise PrefixConstructionError("production no-follow open failed") from exc
    finally:
        os.close(directory)


def _read_nofollow_regular(
    path: pathlib.Path, *, maximum_bytes: int, required_mode: int | None = None,
) -> bytes:
    if type(maximum_bytes) is not int or maximum_bytes <= 0:
        raise PrefixConstructionError("production read bound differs")
    descriptor = _open_nofollow_regular(path)
    try:
        if required_mode is not None and stat.S_IMODE(os.fstat(descriptor).st_mode) != required_mode:
            raise PrefixConstructionError("production descriptor mode differs")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(1 << 20, maximum_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > maximum_bytes:
                raise PrefixConstructionError("production lineage exceeds read bound")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _fsync_parent(path: pathlib.Path) -> None:
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
