"""Run the bounded, research-only FX outcome reconciliation.

This successor deliberately replaces the non-executable v25 launcher chain. It
performs one read-only database transaction and publishes no economic values.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import make_url

from app.fund_policy.macro_vintage_manifest import verify_stored_vintage_manifest
from app.fund_policy.outcome_fx_manifest_universe_v3 import (
    DATASET_HASH,
    ENDPOINT_QUERY,
    ENDPOINT_QUERY_SHA256,
    MANIFEST_HASH,
    MANIFEST_ROW_COUNT,
    PROFILE_ID,
    REGISTRY_HASH,
    SERIES_ID,
    SOURCE_ID,
)
from app.fund_policy.outcome_fx_offline_kernel_v8 import (
    MANIFEST_VERIFICATION,
    evaluate_synthetic_complete_universe_v8,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / "services/.env"
PRIVATE_ROOT = REPO_ROOT / "docs/fund/private/fx-research-reconciliation-v27"
PRIVATE_OUTPUT = PRIVATE_ROOT / "private-result.json"
PUBLIC_OUTPUT = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-research-reconciliation-v27-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-research-reconciliation-v27-terminal-state-2026-08-10.json"
RUN_ID = "stage3_outcome_FX_policy_v3_research_reconciliation_v27_run_1"
V26_RUNNER = REPO_ROOT / "services/api/scripts/run_fx_research_reconciliation_v26.py"
V26_RUNNER_SHA256 = "f913f9bb641dbd4e22978149beaf24f64e7cfb2687567c567666d2945fff587f"
V26_TERMINAL_STATE = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-research-reconciliation-v26-terminal-state-2026-08-10.json"
V26_TERMINAL_STATE_SHA256 = "92b468e8a432b039c56b5dccc3b437b21001edac18e460a2ebd3a627bdf4ad37"
ANCHOR_MANIFEST = REPO_ROOT / "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json"
ANCHOR_MANIFEST_SHA256 = "4798a087642365f04cb4087270b99512a4b68f2e79dae61e808d9e42888d3a43"
EXPECTED_RUNTIME = {
    "implementation": "cpython",
    "version": "3.13.12",
    "system": "Darwin",
    "machine": "arm64",
}
EXPECTED_EXECUTABLE_PATH = str(
    REPO_ROOT / "services/api/private/runtimes/python-3.13.12-20260203/python/bin/python3.13"
)
EXPECTED_EXECUTABLE_SHA256 = "acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6"
EXPECTED_PACKAGES = {
    "packaging": "25.0",
    "psycopg2-binary": "2.9.10",
    "SQLAlchemy": "2.0.36",
    "typing_extensions": "4.16.0",
}
BOUND_SOURCE_HASHES = {
    "services/api/app/fund_policy/macro_vintage_manifest.py": "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f",
    "services/api/app/fund_policy/outcome_fx_manifest_universe_v3.py": "ceafb7077517b2ad29ac0131f19671711054d0c275a9aa19fcb6be7e76b561b0",
    "services/api/app/fund_policy/outcome_fx_manifest_universe_v4.py": "7f7d0ebbb21afcf91ea3150c2f2233d8966dba143c6e764a81ef899644be9593",
    "services/api/app/fund_policy/outcome_fx_manifest_universe_v5.py": "1b32aea1c837c527608c0658b2760b84a251937b9c1d9e60c077879f43e2850a",
    "services/api/app/fund_policy/outcome_fx_offline_kernel_v6.py": "3943a6476bc8d1d744da45052e0b665745a5bcf48f2a39699bdcc175f35e1f20",
    "services/api/app/fund_policy/outcome_fx_offline_kernel_v7.py": "9fd64342b55ce59c8c17a8481ae6a2e474c7d12bd69f3d21045574d43d714ed5",
    "services/api/app/fund_policy/outcome_fx_offline_kernel_v8.py": "bf1e71c2eb3aa5428e8dfde12c677aac458811d084f0ceb1cdd1503079805439",
    "services/api/app/fund_policy/outcome_fx_policy.py": "e4eb9a80682ca610ed73c11257eebf07e43187a1f91679e766846dd1704dded4",
    "services/api/app/fund_policy/outcome_fx_policy_v2.py": "70286ef85a3a980f5e9c0e656e1439e32e0ff8a1686a56f9531428ef9860c0ec",
    "services/api/app/fund_policy/outcome_fx_policy_v3.py": "6645a772ae4438797dacf65ed84433901e6ccb60e4797091848f53ca1a2f3116",
}
EXPECTED_DATABASE_IDENTITY_SHA256 = "01d2c182b94357abd23f1ea1a215660a40bc86562925734b9783bf3d96c8ce43"
EXPECTED_DATABASE_HOST_SHA256 = "39974884fbdf4aaf326153702bcd6bb6d068a4871e4ceb81194dd496da0376b5"
EXPECTED_PACKAGE_TREE_HASHES = {
    "SQLAlchemy": "25ea99f2c1341f10fe5cc6d986ad3ed992b6c30ad1ddce035f93354530beff3d",
    "packaging": "2e0de1b7016d8013df815117befff6253cb446d839b34b930bd751c15be18de4",
    "psycopg2-binary": "7e528bd6935aed9b8c97ee88e1c8e2d667f1939463fce81d05248b2e0c161278",
    "typing_extensions": "d7958041e3de32d8797f42953db4824e56dc4bb582b5cfe4180bded47ad81a90",
}
AUTHORITY = {
    "research_reconciliation_evidence_constructed": True,
    "private_economic_values_stored": True,
    "private_economic_values_publicly_published": False,
    "PIT_admission": False,
    "calibration": False,
    "selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
HASH_RE = re.compile(r"[0-9a-f]{64}\Z")


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def read_database_url(env_file: Path) -> str:
    if not env_file.is_file():
        raise ValueError("environment file is unavailable")
    selected: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if key not in {"DATABASE_URL", "NEON_CONN_STR"}:
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if value:
            selected[key] = value
    database_url = selected.get("DATABASE_URL") or selected.get("NEON_CONN_STR")
    if not database_url:
        raise ValueError("database URL is unavailable")
    parsed = urlsplit(database_url)
    query_pairs = sorted(parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True))
    allowed_query_pairs = [
        [("sslmode", "require")],
        [("sslmode", "verify-full")],
        [("channel_binding", "require"), ("sslmode", "require")],
        [("channel_binding", "require"), ("sslmode", "verify-full")],
    ]
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not parsed.hostname
        or not parsed.hostname.endswith(".neon.tech")
        or query_pairs not in allowed_query_pairs
        or sha256_bytes(parsed.hostname.encode("ascii")) != EXPECTED_DATABASE_HOST_SHA256
    ):
        raise ValueError("database endpoint or TLS policy differs")
    return make_url(database_url).set(
        query={"sslmode": "verify-full", "sslrootcert": "system"}
    ).render_as_string(
        hide_password=False
    )


def verify_failed_v26_predecessor() -> None:
    if sha256_bytes(V26_RUNNER.read_bytes()) != V26_RUNNER_SHA256:
        raise ValueError("v26 runner predecessor bytes differ")
    raw = V26_TERMINAL_STATE.read_bytes()
    if sha256_bytes(raw) != V26_TERMINAL_STATE_SHA256:
        raise ValueError("v26 terminal predecessor bytes differ")
    state = json.loads(raw)
    if (
        state.get("state") != "FAILED_TERMINAL"
        or state.get("progress", {}).get("research_reconciliation_evidence_constructed") is not False
        or state.get("progress", {}).get("private_result_published") is not False
        or state.get("progress", {}).get("public_receipt_published") is not False
    ):
        raise ValueError("v26 predecessor is not a clean pre-query terminal failure")


def verify_bound_sources() -> str:
    observed = {
        path: sha256_bytes((REPO_ROOT / path).read_bytes()) for path in BOUND_SOURCE_HASHES
    }
    if observed != BOUND_SOURCE_HASHES:
        raise ValueError("bound FX source bytes differ")
    if sha256_bytes(ENDPOINT_QUERY.encode("ascii")) != ENDPOINT_QUERY_SHA256:
        raise ValueError("FX endpoint query hash differs")
    return sha256_bytes(canonical_bytes(observed))


def distribution_tree_hash(name: str) -> str:
    distribution = importlib.metadata.distribution(name)
    records = []
    for relative in sorted(distribution.files or [], key=str):
        path = Path(distribution.locate_file(relative)).resolve(strict=True)
        if path.is_file():
            body = path.read_bytes()
            records.append({"path": str(relative), "sha256": sha256_bytes(body), "size": len(body)})
    if not records:
        raise ValueError("installed distribution file inventory is empty")
    return sha256_bytes(canonical_bytes(records))


def runtime_evidence() -> dict[str, Any]:
    executable = Path(sys.executable).resolve(strict=True)
    observed = {
        "implementation": sys.implementation.name,
        "version": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
    }
    if observed != EXPECTED_RUNTIME:
        raise ValueError("runtime identity differs")
    executable_hash = sha256_bytes(executable.read_bytes())
    if str(executable) != EXPECTED_EXECUTABLE_PATH or executable_hash != EXPECTED_EXECUTABLE_SHA256:
        raise ValueError("runtime executable binding differs")
    packages = {name: importlib.metadata.version(name) for name in EXPECTED_PACKAGES}
    if packages != EXPECTED_PACKAGES:
        raise ValueError("runtime package identity differs")
    package_tree_hashes = {
        name: distribution_tree_hash(name) for name in sorted(EXPECTED_PACKAGES)
    }
    if package_tree_hashes != EXPECTED_PACKAGE_TREE_HASHES:
        raise ValueError("runtime package tree binding differs")
    return {
        **observed,
        "executable_path": str(executable),
        "executable_sha256": executable_hash,
        "packages": packages,
        "package_tree_hashes": package_tree_hashes,
    }


def endpoint_dates() -> tuple[str, str]:
    raw = ANCHOR_MANIFEST.read_bytes()
    if sha256_bytes(raw) != ANCHOR_MANIFEST_SHA256:
        raise ValueError("anchor manifest bytes differ")
    manifest = json.loads(raw)
    anchors = manifest["deterministic_replay"]["anchor_dates"]
    count = manifest["sample_assessment"]["joint_anchor_count"]
    if not isinstance(anchors, list) or len(anchors) != count or anchors != sorted(set(anchors)):
        raise ValueError("anchor date universe differs")
    selected = tuple(anchors[-2:])
    parsed = tuple(date.fromisoformat(value) for value in selected)
    if (parsed[1].year * 12 + parsed[1].month) - (parsed[0].year * 12 + parsed[0].month) != 1:
        raise ValueError("endpoint months are not adjacent")
    return selected  # type: ignore[return-value]


def build_public_receipt(
    *, private_bytes: bytes, private_result: dict[str, Any], runtime: dict[str, Any]
) -> dict[str, Any]:
    outcomes = private_result["outcomes"]
    return {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_research_reconciliation_v27_public_receipt",
        "commit_status": "PENDING_TERMINAL_STATE",
        "as_of_date": "2026-08-10",
        "run_id": RUN_ID,
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "research_profile_id": PROFILE_ID,
        "runtime_evidence_sha256": sha256_bytes(canonical_bytes(runtime)),
        "bound_sources_sha256": private_result["bound_sources_sha256"],
        "database_identity_sha256": private_result["database_identity_sha256"],
        "transaction_evidence_sha256": sha256_bytes(canonical_bytes({
            "isolation": "repeatable read",
            "read_only": True,
            "snapshot_identity_sha256": private_result["snapshot_identity_sha256"],
        })),
        "manifest_verification_sha256": sha256_bytes(canonical_bytes(MANIFEST_VERIFICATION)),
        "query_contract_sha256": ENDPOINT_QUERY_SHA256,
        "outcome_proofs_sha256": sha256_bytes(canonical_bytes({
            endpoint: outcomes[endpoint]["proof"] for endpoint in private_result["endpoint_dates"]
        })),
        "private_result": {
            "sha256": sha256_bytes(private_bytes),
            "contains_economic_values": True,
            "economic_values_publicly_published": False,
        },
        "authority": AUTHORITY,
        "limitations": {
            "FX_series": "DEXUSEU is USD per EUR on a reference calendar date",
            "same_timestamp_NAV_translation": False,
            "research_only": True,
        },
    }


def reconcile(database_url: str) -> tuple[dict[str, Any], dict[str, Any]]:
    runtime = runtime_evidence()
    bound_sources_sha256 = verify_bound_sources()
    dates = endpoint_dates()
    engine = create_engine(database_url, pool_pre_ping=False, connect_args={"connect_timeout": 10})
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(text("SET LOCAL statement_timeout = '30000ms'"))
                isolation = str(connection.execute(text("SHOW transaction_isolation")).scalar_one()).casefold()
                read_only = str(connection.execute(text("SHOW transaction_read_only")).scalar_one()).casefold()
                if isolation != "repeatable read" or read_only not in {"on", "true"}:
                    raise ValueError("database transaction is not repeatable-read and read-only")
                snapshot = str(connection.execute(text("SELECT txid_current_snapshot()::text")).scalar_one())
                database_identity = dict(
                    connection.execute(
                        text("SELECT current_database() AS db, current_user AS usr")
                    ).mappings().one()
                )
                database_identity_sha256 = sha256_bytes(canonical_bytes(database_identity))
                if database_identity_sha256 != EXPECTED_DATABASE_IDENTITY_SHA256:
                    raise ValueError("database identity differs")
                verification = verify_stored_vintage_manifest(connection, MANIFEST_HASH)
                if verification != MANIFEST_VERIFICATION:
                    raise ValueError("stored macro manifest verification differs")
                query = text(ENDPOINT_QUERY).bindparams(bindparam("observation_dates", expanding=True))
                rows = list(
                    connection.execute(
                        query,
                        {
                            "research_profile_id": PROFILE_ID,
                            "source_registry_hash": REGISTRY_HASH,
                            "source_id": SOURCE_ID,
                            "series_id": SERIES_ID,
                            "observation_dates": dates,
                            "manifest_cutoff": "2026-08-06T23:59:59.999999+00:00",
                        },
                    ).mappings()
                )
                outcomes = evaluate_synthetic_complete_universe_v8(
                    rows, endpoint_dates=dates, snapshot_id=snapshot
                )
    finally:
        engine.dispose()
    private = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_research_reconciliation_v27_private_result",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "research_profile_id": PROFILE_ID,
        "run_id": RUN_ID,
        "endpoint_dates": list(dates),
        "snapshot_identity_sha256": sha256_bytes(snapshot.encode("ascii")),
        "database_identity_sha256": database_identity_sha256,
        "bound_sources_sha256": bound_sources_sha256,
        "manifest": {
            "hash": MANIFEST_HASH,
            "dataset_hash": DATASET_HASH,
            "row_count": MANIFEST_ROW_COUNT,
        },
        "outcomes": outcomes,
        "authority": AUTHORITY,
    }
    return private, runtime


def fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def stage_file(path: Path, body: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = path.with_name(path.name + ".next")
    descriptor = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    return staging


def write_exclusive(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    fsync_directory(path.parent)


def replace_state(body: bytes) -> None:
    staging = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
    descriptor = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(staging, TERMINAL_STATE)
    fsync_directory(TERMINAL_STATE.parent)


def publish_staged(staging: Path, final: Path) -> None:
    os.link(staging, final)
    staging.unlink()
    fsync_directory(final.parent)


def published_file_evidence(path: Path) -> tuple[bool, str | None]:
    if path.is_symlink() or not path.is_file():
        return False, None
    return True, sha256_bytes(path.read_bytes())


def main() -> None:
    verify_failed_v26_predecessor()
    governed_paths = (PRIVATE_OUTPUT, PUBLIC_OUTPUT, TERMINAL_STATE)
    staging_paths = tuple(path.with_name(path.name + ".next") for path in governed_paths)
    if any(path.exists() or path.is_symlink() for path in (*governed_paths, *staging_paths)):
        raise RuntimeError("FX v27 one-shot run is already occupied or incomplete")
    running = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_research_reconciliation_v27_terminal_state",
        "run_id": RUN_ID,
        "state": "RUNNING",
        "authority": {**AUTHORITY, "research_reconciliation_evidence_constructed": False,
                      "private_economic_values_stored": False},
    }
    write_exclusive(TERMINAL_STATE, canonical_bytes(running))
    evidence_constructed = False
    private_published = False
    public_published = False
    try:
        private, runtime = reconcile(read_database_url(ENV_FILE))
        evidence_constructed = True
        private_bytes = canonical_bytes(private)
        receipt = build_public_receipt(private_bytes=private_bytes, private_result=private, runtime=runtime)
        receipt_bytes = canonical_bytes(receipt)
        terminal = {
            "schema_version": "1.0",
            "artifact": "stage3_outcome_FX_policy_v3_research_reconciliation_v27_terminal_state",
            "run_id": RUN_ID,
            "state": "COMPLETED",
            "private_result_sha256": sha256_bytes(private_bytes),
            "public_receipt_sha256": sha256_bytes(receipt_bytes),
            "authority": AUTHORITY,
        }
        staged_private = stage_file(PRIVATE_OUTPUT, private_bytes)
        staged_public = stage_file(PUBLIC_OUTPUT, receipt_bytes)
        publish_staged(staged_private, PRIVATE_OUTPUT)
        private_published = True
        publish_staged(staged_public, PUBLIC_OUTPUT)
        public_published = True
        replace_state(canonical_bytes(terminal))
    except BaseException as exc:
        private_published, private_hash = published_file_evidence(PRIVATE_OUTPUT)
        public_published, public_hash = published_file_evidence(PUBLIC_OUTPUT)
        failed = {
            "schema_version": "1.0",
            "artifact": "stage3_outcome_FX_policy_v3_research_reconciliation_v27_terminal_state",
            "run_id": RUN_ID,
            "state": "FAILED_TERMINAL",
            "failure_class": type(exc).__name__,
            "progress": {
                "research_reconciliation_evidence_constructed": evidence_constructed,
                "private_result_published": private_published,
                "private_result_sha256": private_hash,
                "public_receipt_published": public_published,
                "public_receipt_sha256": public_hash,
            },
            "authority": {
                **AUTHORITY,
                "research_reconciliation_evidence_constructed": evidence_constructed,
                "private_economic_values_stored": private_published,
            },
        }
        replace_state(canonical_bytes(failed))
        raise
    finally:
        for path in staging_paths:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
