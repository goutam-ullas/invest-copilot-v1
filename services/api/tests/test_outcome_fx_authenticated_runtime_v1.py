from __future__ import annotations

import copy
import base64
import csv
import hashlib
import io
import zipfile

import pytest

from app.fund_policy import outcome_fx_authenticated_runtime_v1 as runtime
from scripts import launch_authenticated_FX_live_run_v25 as launcher


def digest(character: str) -> str:
    return character * 64


WHEEL_TAG = "py3-none-any"
WHEEL_NOW = "2026-08-09T12:00:00.000000Z"
WHEEL_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
WHEEL_ZIP_EXTERNAL_ATTR = 0o100644 << 16


def _record_digest(raw: bytes) -> str:
    encoded = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    return f"sha256={encoded}"


def _fixed_wheel_zip_info(path: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(path, date_time=WHEEL_ZIP_TIMESTAMP)
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = 3
    info.create_version = 20
    info.extract_version = 20
    info.flag_bits = 0
    info.internal_attr = 0
    info.external_attr = WHEEL_ZIP_EXTERNAL_ATTR
    info.volume = 0
    info.extra = b""
    info.comment = b""
    return info


def _synthetic_wheel() -> tuple[str, bytes, dict[str, dict]]:
    prefix = "demo_dist-1.0.dist-info/"
    members = {
        "demo_dist/__init__.py": b"VALUE = 1\n",
        prefix + "METADATA": b"Metadata-Version: 2.1\nName: demo-dist\nVersion: 1.0\nRequires-Python: >=3.13\n",
        prefix + "WHEEL": b"Wheel-Version: 1.0\nGenerator: synthetic\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    for path, raw in members.items():
        writer.writerow([path, _record_digest(raw), str(len(raw))])
    writer.writerow([prefix + "RECORD", "", ""])
    members[prefix + "RECORD"] = output.getvalue().encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as archive:
        for path, raw in members.items():
            archive.writestr(
                _fixed_wheel_zip_info(path), raw,
                compress_type=zipfile.ZIP_STORED,
            )
    lineage = dict(sorted({
        path: {"sha256": runtime.sha256(raw), "size": len(raw), "installed_path": path}
        for path, raw in members.items()
    }.items()))
    return "demo_dist-1.0-py3-none-any.whl", stream.getvalue(), lineage


def synthetic_project_evidence() -> tuple[dict[str, bytes], dict[str, str]]:
    origins = dict(sorted({
        "app": "services/api/app/__init__.py",
        "app.fund_policy.authenticated_wheel_inventory_acquisition_v1": "services/api/app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py",
        "app.fund_policy.fx_helper_v1": "services/api/app/fund_policy/fx_helper_v1.py",
        "app.fund_policy": "services/api/app/fund_policy/__init__.py",
        "app.fund_policy.outcome_fx_authenticated_runtime_v1": runtime.IMPLEMENTATION_RELATIVE_PATH,
        "app.fund_policy.outcome_fx_live_run_v1": "services/api/app/fund_policy/outcome_fx_live_run_v1.py",
        "app.fund_policy.strategic_metadata_import_guard_v1": "services/api/app/fund_policy/strategic_metadata_import_guard_v1.py",
        "app.shared": "services/api/app/shared/__init__.py",
        "app.shared.risk": "services/api/app/shared/risk.py",
        "scripts": "services/api/scripts/__init__.py",
        "scripts.launch_authenticated_FX_live_run_v25": runtime.LAUNCHER_RELATIVE_PATH,
    }.items()))
    by_module = {
        "scripts.launch_authenticated_FX_live_run_v25": b"from app.fund_policy.outcome_fx_authenticated_runtime_v1 import launch_authenticated_runtime\n",
        "app.fund_policy.outcome_fx_authenticated_runtime_v1": (
            b"from app.fund_policy import strategic_metadata_import_guard_v1\n"
            b"from app.fund_policy import authenticated_wheel_inventory_acquisition_v1\n"
            b"from app.fund_policy.outcome_fx_live_run_v1 import execute_authorized_run\n"
            b"def launch_authenticated_runtime():\n    return execute_authorized_run()\n"
        ),
        "app.fund_policy.outcome_fx_live_run_v1": (
            b"from app.fund_policy.fx_helper_v1 import helper\n"
            b"from app.shared.risk import risk_score\n"
            b"def execute_authorized_run():\n    return helper(), risk_score()\n"
        ),
        "app.fund_policy.strategic_metadata_import_guard_v1": b"GUARD = True\n",
        "app.fund_policy.authenticated_wheel_inventory_acquisition_v1": b"CONSUMER = True\n",
        "app.fund_policy.fx_helper_v1": (
            b"from ..shared.risk import risk_score\n"
            b"def helper():\n    return risk_score()\n"
        ),
        "app": b"\n", "app.fund_policy": b"\n", "app.shared": b"\n",
        "app.shared.risk": b"def risk_score():\n    return 0\n", "scripts": b"\n",
    }
    sources = dict(sorted((origins[module], body) for module, body in by_module.items()))
    return sources, origins


def synthetic_dependency() -> dict:
    project_sources, _ = synthetic_project_evidence()
    launcher_hash = runtime.sha256(project_sources[runtime.LAUNCHER_RELATIVE_PATH])
    builder_hash = runtime.sha256(project_sources[runtime.IMPLEMENTATION_RELATIVE_PATH])
    bootstrap_hash = digest("3")
    wheel_filename, wheel_bytes, members = _synthetic_wheel()
    site_files = {
        record["installed_path"]: {
            "sha256": record["sha256"], "size": record["size"],
            "mode": 0o444, "distribution": "demo-dist",
        }
        for record in members.values()
    }
    project_files = dict(sorted(
        (path, runtime.sha256(body)) for path, body in project_sources.items()
    ))
    construction_bindings = {
        "bootstrap_binary_sha256": bootstrap_hash,
        "bootstrap_build_recipe_path": "services/api/build/fx-bootstrap-v25.recipe",
        "bootstrap_build_recipe_sha256": digest("8"),
        "bootstrap_review_path": "docs/fund/fx-bootstrap-v25-review.json",
        "bootstrap_review_sha256": digest("9"),
        "bootstrap_source_path": "services/api/bootstrap/fx-bootstrap-v25.c",
        "bootstrap_source_sha256": digest("a"),
        "bootstrap_tests_path": "services/api/tests/test_fx_bootstrap_v25.py",
        "bootstrap_tests_sha256": digest("b"),
        "builder_path": "services/api/app/fund_policy/outcome_fx_authenticated_runtime_v1.py",
        "builder_review_path": runtime.IMPLEMENTATION_REVIEW_PATH,
        "builder_review_sha256": digest("d"),
        "builder_sha256": builder_hash,
        "builder_tests_path": "services/api/tests/test_outcome_fx_authenticated_runtime_v1.py",
        "builder_tests_sha256": digest("e"),
        "runtime_tree_manifest_sha256": digest("f"),
    }
    dependency = {
        "schema_version": "2.0",
        "artifact": "stage3_outcome_FX_policy_v3_live_run_dependency_contract_synthetic_fixture",
        "entrypoint": "app.fund_policy.outcome_fx_live_run_v1.execute_authorized_run",
        "bootstrap": {
            "path": "services/api/bootstrap/fx-bootstrap-v25",
            "sha256": bootstrap_hash, "executable_format": "Mach-O",
            "platform": "Darwin", "architecture": "arm64",
        },
        "launcher": {
            "generation_relative_path": runtime.LAUNCHER_RELATIVE_PATH,
            "sha256": launcher_hash, "size": 200, "mode": 0o444,
        },
        "project_files": project_files,
        "requirements_lock": {
            "path": "services/api/requirements-fx-v25.lock", "sha256": digest("0"),
            "direct_roots": ["demo-dist==1.0"],
            "distributions": {
                "demo-dist": {
                    "version": "1.0", "selected_wheel_filename": wheel_filename,
                    "selected_wheel_sha256": runtime.sha256(wheel_bytes),
                },
            },
        },
        "accepted_wheel_inventory": {
            "design_path": runtime.WHEEL_DESIGN_PATH,
            "design_sha256": runtime.WHEEL_DESIGN_SHA256,
            "design_review_path": runtime.WHEEL_DESIGN_REVIEW_PATH,
            "design_review_sha256": runtime.WHEEL_DESIGN_REVIEW_SHA256,
            "owner_construction_acceptance_path": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_PATH,
            "owner_construction_acceptance_sha256": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256,
            "implementation_path": runtime.WHEEL_IMPLEMENTATION_PATH,
            "implementation_sha256": runtime.WHEEL_IMPLEMENTATION_SHA256,
            "tests_path": runtime.WHEEL_TESTS_PATH,
            "tests_sha256": runtime.WHEEL_TESTS_SHA256,
            "implementation_review_path": runtime.WHEEL_IMPLEMENTATION_REVIEW_PATH,
            "implementation_review_sha256": digest("4"),
            "resolution_inputs_path": runtime.WHEEL_RESOLUTION_INPUTS_PATH,
            "resolution_inputs_sha256": digest("5"),
            "run_proposal_path": runtime.WHEEL_RUN_PROPOSAL_PATH,
            "run_proposal_sha256": digest("6"),
            "owner_run_acceptance_path": runtime.WHEEL_OWNER_RUN_ACCEPTANCE_PATH,
            "owner_run_acceptance_sha256": digest("7"),
            "manifest_path": runtime.WHEEL_INVENTORY_MANIFEST_PATH,
            "manifest_sha256": digest("8"), "tree_hash": digest("9"),
            "result_path": runtime.WHEEL_INVENTORY_RESULT_PATH,
            "result_sha256": digest("a"),
            "independent_review_path": runtime.WHEEL_INVENTORY_REVIEW_PATH,
            "independent_review_sha256": digest("b"),
            "owner_acceptance_path": runtime.WHEEL_INVENTORY_ACCEPTANCE_PATH,
            "owner_acceptance_sha256": digest("c"),
        },
        "interpreter_runtime": {
            "python_implementation": "cpython", "python_version": "3.13.12",
            "python_executable_path": "/opt/fx-runtime/bin/python3",
            "python_executable_sha256": digest("5"), "platform_system": "Darwin",
            "platform_machine": "arm64", "uv_version": "0.8.0",
        },
        "installed_distributions": {
            "demo-dist": {
                "normalized_name": "demo-dist", "version": "1.0",
                "selected_wheel_filename": wheel_filename,
                "selected_wheel_sha256": runtime.sha256(wheel_bytes), "wheel_tags": [WHEEL_TAG],
                "wheel_RECORD_sha256": members["demo_dist-1.0.dist-info/RECORD"]["sha256"],
                "wheel_members": members, "installation_generated_files": {},
                "import_origins": {"demo_dist": "demo_dist/__init__.py"},
            }
        },
        "runtime_authentication": {
            "site_packages_root": "site-packages",
            "site_packages_directories": {
                "demo_dist": {"mode": 0o555},
                "demo_dist-1.0.dist-info": {"mode": 0o555},
            },
            "site_packages_files": dict(sorted(site_files.items())),
            "stdlib_files": {
                "json": {
                    "normalized_absolute_path": "/opt/fx-runtime/lib/python3.13/json.py",
                    "sha256": digest("8"), "size": 100, "mode": 0o444,
                }
            },
            "builtin_modules": ["sys"], "frozen_modules": ["importlib._bootstrap"],
            "import_guard": {
                "implementation_path": "services/api/app/fund_policy/outcome_fx_authenticated_runtime_v1.py",
                "implementation_sha256": builder_hash, "policy_sha256": digest("0"),
            },
        },
        "dynamic_entrypoints": [], "construction_bindings": construction_bindings,
        "authority": copy.deepcopy(runtime.DEPENDENCY_AUTHORITY),
    }
    dependency["runtime_authentication"]["import_guard"]["policy_sha256"] = runtime._runtime_policy_sha256(
        dependency["runtime_authentication"]
    )
    return dependency


def validate_synthetic_dependency(value: dict):
    sources, origins = synthetic_project_evidence()
    return runtime._validate_synthetic_dependency_fixture(
        value, project_source_bytes=sources,
    )


def synthetic_wheel_inventory(dependency: dict):
    distribution = dependency["installed_distributions"]["demo-dist"]
    filename, wheel_bytes, _ = _synthetic_wheel()
    provider_raw = runtime.wheel_v7.canonical_bytes({
        "info": {"name": "demo-dist"},
        "releases": {"1.0": [{
            "filename": filename,
            "url": f"https://files.pythonhosted.org/{filename}",
            "packagetype": "bdist_wheel", "python_version": "py3",
            "requires_python": ">=3.13", "yanked": False,
            "size": len(wheel_bytes), "digests": {"sha256": runtime.sha256(wheel_bytes)},
            "upload_time_iso_8601": WHEEL_NOW,
        }]},
    })
    request = {
        "URL": "https://pypi.org/pypi/demo-dist/json", "method": "GET", "status": 200,
        "content_type": "application/json;charset=utf-8", "content_encoding": "identity",
        "content_length": len(provider_raw), "ETag": None, "Last_Modified": None,
        "retrieved_at": WHEEL_NOW, "raw_sha256": runtime.sha256(provider_raw),
        "raw_size": len(provider_raw),
    }
    sidecar = runtime.wheel_v7.normalize_provider_response(
        provider_raw, request, requested_name="demo-dist",
    )
    sidecar_bytes = runtime.wheel_v7.canonical_bytes(sidecar)
    archived = {
        "provider/normalized/demo-dist.json": sidecar_bytes,
        "provider/raw/demo-dist.json": provider_raw,
        f"wheels/{filename}": wheel_bytes,
    }
    files = [
        {"path": path, "sha256": runtime.sha256(raw), "size": len(raw), "mode": "0600"}
        for path, raw in sorted(archived.items())
    ]
    raw_records = [record for record in files if record["path"].startswith("provider/raw/")]
    target_environment = {
        "implementation_name": "cpython", "implementation_version": "3.13.12",
        "os_name": "posix", "platform_machine": "arm64", "platform_release": "",
        "platform_system": "Darwin", "platform_version": "",
        "platform_python_implementation": "CPython", "python_full_version": "3.13.12",
        "python_version": "3.13", "sys_platform": "darwin",
    }
    direct_roots = ["demo-dist==1.0"]
    lock_distributions = {
        "demo-dist": {
            "version": "1.0", "selected_wheel_filename": filename,
            "selected_wheel_sha256": distribution["selected_wheel_sha256"],
        },
    }
    lock_bytes = runtime.canonical_bytes({
        "schema_version": "1.0",
        "artifact": "fund_authenticated_wheel_inventory_requirements_lock",
        "direct_roots": direct_roots, "distributions": lock_distributions,
    })
    dependency["requirements_lock"] = {
        "path": "services/api/requirements-fx-v25.lock",
        "sha256": runtime.sha256(lock_bytes), "direct_roots": direct_roots,
        "distributions": lock_distributions,
    }
    inventory_source = b"VALUE = 1\n"
    import_export_inventory = runtime.wheel_v7.derive_import_export_inventory(
        source_bytes={"synthetic/wheel_fixture.py": inventory_source},
        module_origins={"wheel_fixture": "synthetic/wheel_fixture.py"},
        origin_classes={"wheel_fixture": "PROJECT"},
    )
    wheel_dependency = {
        "requirements_lock": copy.deepcopy(dependency["requirements_lock"]),
        "import_export_inventory": import_export_inventory,
    }
    implementation_review = {
        "schema_version": "1.0",
        "artifact": "fund_authenticated_wheel_inventory_acquisition_v7_implementation_independent_review",
        "owner_profile_id": runtime.OWNER_PROFILE_ID,
        "reviewed_design": {"path": runtime.WHEEL_DESIGN_PATH, "sha256": runtime.WHEEL_DESIGN_SHA256},
        "reviewed_design_review": {"path": runtime.WHEEL_DESIGN_REVIEW_PATH, "sha256": runtime.WHEEL_DESIGN_REVIEW_SHA256},
        "reviewed_owner_construction_acceptance": {"path": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_PATH, "sha256": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256},
        "reviewed_implementation": {"path": runtime.WHEEL_IMPLEMENTATION_PATH, "sha256": runtime.WHEEL_IMPLEMENTATION_SHA256},
        "reviewed_tests": {"path": runtime.WHEEL_TESTS_PATH, "sha256": runtime.WHEEL_TESTS_SHA256},
        "findings": [], "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
        "authority": {
            "independent_implementation_review": True,
            "network_or_package_download": False,
            "runtime_build_or_install": False, "downstream_use": False,
        },
    }
    implementation_review_bytes = runtime.canonical_bytes(implementation_review)
    resolution_inputs = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_resolution_inputs",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "run_id": "synthetic-wheel-v7-run",
        "requirements_lock_sha256": runtime.sha256(lock_bytes),
        "direct_requirements": direct_roots, "target_environment": target_environment,
        "ordered_tags": [WHEEL_TAG],
        "ordered_tags_sha256": runtime.sha256(runtime.canonical_bytes([WHEEL_TAG])),
    }
    resolution_inputs_bytes = runtime.canonical_bytes(resolution_inputs)
    bindings = {
        "design_sha256": runtime.WHEEL_DESIGN_SHA256,
        "design_review_sha256": runtime.WHEEL_DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_sha256": runtime.WHEEL_IMPLEMENTATION_SHA256,
        "tests_sha256": runtime.WHEEL_TESTS_SHA256,
        "dependency_contract_sha256": runtime.sha256(runtime.canonical_bytes(wheel_dependency)),
        "implementation_review_sha256": runtime.sha256(implementation_review_bytes),
        "resolution_inputs_sha256": runtime.sha256(resolution_inputs_bytes),
        "run_proposal_sha256": digest("6"), "owner_run_acceptance_sha256": digest("7"),
    }
    proposal_authority = runtime.wheel_v7.authority(completed=False)
    proposal_authority["one_bounded_PyPI_acquisition"] = True
    run_proposal = {
        "schema_version": "1.0",
        "artifact": "fund_authenticated_wheel_inventory_acquisition_run_proposal",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "run_id": resolution_inputs["run_id"],
        "bindings": {key: bindings[key] for key in runtime.wheel_v7.RUN_BINDING_KEYS},
        "authorization": proposal_authority,
    }
    run_proposal_bytes = runtime.canonical_bytes(run_proposal)
    bindings["run_proposal_sha256"] = runtime.sha256(run_proposal_bytes)
    owner_run_acceptance = {
        "schema_version": "1.0",
        "artifact": "fund_authenticated_wheel_inventory_acquisition_owner_run_acceptance",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "run_id": resolution_inputs["run_id"],
        "accepted_run_proposal_sha256": bindings["run_proposal_sha256"],
        "authorization": proposal_authority,
    }
    owner_run_acceptance_bytes = runtime.canonical_bytes(owner_run_acceptance)
    bindings["owner_run_acceptance_sha256"] = runtime.sha256(owner_run_acceptance_bytes)
    resolution_evidence = {
        "wheel_v7_resolution_evidence": {
            "resolution_inputs_bytes": resolution_inputs_bytes,
            "run_proposal_bytes": run_proposal_bytes,
            "owner_run_acceptance_bytes": owner_run_acceptance_bytes,
            "requirements_lock_bytes": lock_bytes,
            "dependency_contract": wheel_dependency,
        },
        "implementation_review_bytes": implementation_review_bytes,
    }
    manifest = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_manifest",
        "as_of_date": runtime.wheel_v7.AS_OF_DATE, "owner_profile_id": runtime.OWNER_PROFILE_ID,
        "run_id": "synthetic-wheel-v7-run",
        "target_runtime": {
            "python_implementation": "CPython", "python_version": "3.13.12",
            "platform_system": "Darwin", "platform_machine": "arm64",
            "ordered_tags_sha256": runtime.sha256(runtime.canonical_bytes([WHEEL_TAG])),
        },
        "bindings": bindings,
        "provider": {
            "name": "Python Package Index", "allowed_hosts": list(runtime.wheel_v7.ALLOWED_HOSTS),
            "raw_record_count": 1,
            "raw_records_tree_hash": runtime.sha256(runtime.canonical_bytes(raw_records)),
        },
        "distributions": [{
            "normalized_name": "demo-dist", "version": "1.0", "active_requirements": [],
            "selected_wheel_filename": filename,
            "selected_wheel_sha256": distribution["selected_wheel_sha256"],
            "selected_wheel_size": len(wheel_bytes), "selected_tag": WHEEL_TAG,
            "provider_record_sha256": runtime.sha256(sidecar_bytes),
        }],
        "files": files, "tree_hash": runtime.sha256(runtime.canonical_bytes(files)),
        "authority": runtime.wheel_v7.authority(completed=True),
    }
    manifest_bytes = runtime.canonical_bytes(manifest)
    result = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_result",
        "as_of_date": runtime.wheel_v7.AS_OF_DATE, "owner_profile_id": runtime.OWNER_PROFILE_ID,
        "run_id": manifest["run_id"], "terminal_status": "COMPLETED", "bindings": bindings,
        "inventory_manifest_sha256": runtime.sha256(manifest_bytes),
        "inventory_tree_hash": manifest["tree_hash"], "distribution_count": 1,
        "wheel_count": 1, "total_bytes": len(wheel_bytes), "failure_class": None,
        "authority": runtime.wheel_v7.authority(completed=True),
    }
    result_bytes = runtime.canonical_bytes(result)
    review = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_v7_result_independent_review",
        "owner_profile_id": runtime.OWNER_PROFILE_ID,
        "reviewed_result": {"path": runtime.WHEEL_INVENTORY_RESULT_PATH, "sha256": runtime.sha256(result_bytes)},
        "reviewed_manifest": {"path": runtime.WHEEL_INVENTORY_MANIFEST_PATH, "sha256": runtime.sha256(manifest_bytes)},
        "inventory_tree_hash": manifest["tree_hash"], "findings": [],
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass",
        "authority": {"independent_review": True, "runtime_build_or_install": False, "downstream_use": False},
    }
    review_bytes = runtime.canonical_bytes(review)
    acceptance = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_v7_result_owner_acceptance",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "owner_identity": runtime.OWNER_IDENTITY,
        "accepted_result": {"path": runtime.WHEEL_INVENTORY_RESULT_PATH, "sha256": runtime.sha256(result_bytes)},
        "accepted_review": {"path": runtime.WHEEL_INVENTORY_REVIEW_PATH, "sha256": runtime.sha256(review_bytes)},
        "authorization": {"runtime_construction_input": True, "network_or_package_download": False, "downstream_use": False},
    }
    acceptance_bytes = runtime.canonical_bytes(acceptance)
    dependency["accepted_wheel_inventory"] = {
        "design_path": runtime.WHEEL_DESIGN_PATH, "design_sha256": runtime.WHEEL_DESIGN_SHA256,
        "design_review_path": runtime.WHEEL_DESIGN_REVIEW_PATH,
        "design_review_sha256": runtime.WHEEL_DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_path": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_PATH,
        "owner_construction_acceptance_sha256": runtime.WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_path": runtime.WHEEL_IMPLEMENTATION_PATH,
        "implementation_sha256": runtime.WHEEL_IMPLEMENTATION_SHA256,
        "tests_path": runtime.WHEEL_TESTS_PATH, "tests_sha256": runtime.WHEEL_TESTS_SHA256,
        "implementation_review_path": runtime.WHEEL_IMPLEMENTATION_REVIEW_PATH,
        "implementation_review_sha256": runtime.sha256(implementation_review_bytes),
        "resolution_inputs_path": runtime.WHEEL_RESOLUTION_INPUTS_PATH,
        "resolution_inputs_sha256": runtime.sha256(resolution_inputs_bytes),
        "run_proposal_path": runtime.WHEEL_RUN_PROPOSAL_PATH,
        "run_proposal_sha256": runtime.sha256(run_proposal_bytes),
        "owner_run_acceptance_path": runtime.WHEEL_OWNER_RUN_ACCEPTANCE_PATH,
        "owner_run_acceptance_sha256": runtime.sha256(owner_run_acceptance_bytes),
        "manifest_path": runtime.WHEEL_INVENTORY_MANIFEST_PATH,
        "manifest_sha256": runtime.sha256(manifest_bytes), "tree_hash": manifest["tree_hash"],
        "result_path": runtime.WHEEL_INVENTORY_RESULT_PATH,
        "result_sha256": runtime.sha256(result_bytes),
        "independent_review_path": runtime.WHEEL_INVENTORY_REVIEW_PATH,
        "independent_review_sha256": runtime.sha256(review_bytes),
        "owner_acceptance_path": runtime.WHEEL_INVENTORY_ACCEPTANCE_PATH,
        "owner_acceptance_sha256": runtime.sha256(acceptance_bytes),
    }
    return (
        manifest, manifest_bytes, result, result_bytes, review, review_bytes,
        acceptance, acceptance_bytes, archived, [WHEEL_TAG], resolution_evidence,
    )


def literal_implementation_review(dependency: dict):
    review = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_live_run_v25_implementation_independent_review",
        "reviewed_design": {"path": runtime.DESIGN_PATH, "sha256": runtime.DESIGN_SHA256},
        "reviewed_design_review": {
            "path": runtime.DESIGN_REVIEW_PATH, "sha256": runtime.DESIGN_REVIEW_SHA256,
        },
        "reviewed_owner_construction_acceptance": {
            "path": runtime.CONSTRUCTION_ACCEPTANCE_PATH,
            "sha256": runtime.CONSTRUCTION_ACCEPTANCE_SHA256,
        },
        "reviewed_implementation": {
            "path": runtime.IMPLEMENTATION_RELATIVE_PATH,
            "sha256": dependency["project_files"][runtime.IMPLEMENTATION_RELATIVE_PATH],
        },
        "reviewed_launcher": {
            "path": runtime.LAUNCHER_RELATIVE_PATH, "sha256": dependency["launcher"]["sha256"],
        },
        "reviewed_tests": {
            "path": runtime.TESTS_RELATIVE_PATH,
            "sha256": dependency["construction_bindings"]["builder_tests_sha256"],
        },
        "findings": [], "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass", "authority": copy.deepcopy(runtime.IMPLEMENTATION_REVIEW_AUTHORITY),
    }
    review_bytes = runtime.canonical_bytes(review)
    dependency["construction_bindings"]["builder_review_sha256"] = runtime.sha256(review_bytes)
    return review, review_bytes


def synthetic_manifest(dependency: dict) -> dict:
    files = dict(dependency["project_files"])
    files[dependency["requirements_lock"]["path"]] = dependency["requirements_lock"]["sha256"]
    root = dependency["runtime_authentication"]["site_packages_root"]
    for path, record in dependency["runtime_authentication"]["site_packages_files"].items():
        files[f"{root}/{path}"] = record["sha256"]
    directories = set()
    for path in files:
        parent = runtime.PurePosixPath(path).parent
        while str(parent) != ".":
            directories.add(str(parent)); parent = parent.parent
    nodes = [
        {"path": path, "node_type": "DIRECTORY", "mode": 0o555, "size": 0, "sha256": None}
        for path in directories
    ]
    nodes.extend(
        {"path": path, "node_type": "REGULAR_FILE", "mode": 0o444, "size": 10, "sha256": value}
        for path, value in files.items()
    )
    return runtime.build_runtime_tree_manifest(sorted(nodes, key=lambda item: item["path"]))


def bound_dependency_and_manifest() -> tuple[dict, bytes]:
    dependency = synthetic_dependency()
    manifest = synthetic_manifest(dependency)
    body = runtime.canonical_bytes(manifest)
    dependency["construction_bindings"]["runtime_tree_manifest_sha256"] = runtime.sha256(body)
    runtime._validate_dependency_contract(
        dependency, runtime_manifest_bytes=body,
        project_source_bytes=synthetic_project_evidence()[0],
        _allow_synthetic_fixture=True,
    )
    return dependency, body


def complete_dependency_evidence():
    dependency = synthetic_dependency()
    inventory = synthetic_wheel_inventory(dependency)
    dependency["artifact"] = "stage3_outcome_FX_policy_v3_live_run_dependency_contract"
    manifest = synthetic_manifest(dependency)
    manifest_bytes = runtime.canonical_bytes(manifest)
    dependency["construction_bindings"]["runtime_tree_manifest_sha256"] = runtime.sha256(manifest_bytes)
    implementation_review, implementation_review_bytes = literal_implementation_review(dependency)
    runtime.validate_dependency_contract(
        dependency, runtime_manifest_bytes=manifest_bytes,
        project_source_bytes=synthetic_project_evidence()[0],
        wheel_inventory_manifest_bytes=inventory[1],
        wheel_inventory_result_bytes=inventory[3],
        wheel_inventory_review_bytes=inventory[5],
        wheel_inventory_acceptance_bytes=inventory[7],
        wheel_inventory_archived_files=inventory[8],
        wheel_inventory_ordered_tags=inventory[9],
        wheel_inventory_resolution_evidence=inventory[10],
    )
    runtime.validate_implementation_review(
        implementation_review, dependency, review_bytes=implementation_review_bytes,
    )
    return dependency, manifest, manifest_bytes, inventory, implementation_review, implementation_review_bytes


def synthetic_result(dependency: dict) -> dict:
    interpreter = dependency["interpreter_runtime"]
    return {
        "schema_version": "1.0",
        "artifact": "FX_live_run_v24_Darwin_arm64_launch_capability_test_result",
        "as_of_date": "2026-08-09", "platform": "Darwin", "architecture": "arm64",
        "invocation": {
            "executable_path": interpreter["python_executable_path"],
            "executable_sha256": interpreter["python_executable_sha256"],
            "python_implementation": interpreter["python_implementation"],
            "python_version": interpreter["python_version"],
            "platform_system": interpreter["platform_system"],
            "platform_machine": interpreter["platform_machine"],
            "arguments": ["-I", "-S", "-B", "/runtime/services/api/scripts/launch_authenticated_FX_live_run_v25.py"],
        },
        "environment": {"LC_ALL": "C", "PATH": ""},
        "capability_flags": {"site_disabled": True, "bytecode_disabled": True, "isolated": True},
        "event_sequence": list(runtime.EVENT_SEQUENCE),
        "preimport_modules": [
            {"name": "importlib._bootstrap", "origin_class": "FROZEN", "origin": None, "sha256": None},
            {"name": "sys", "origin_class": "BUILTIN", "origin": None, "sha256": None},
        ],
        "process": {"exit_code": 0, "signal": None},
        "captured_streams": {"stdout_sha256": digest("a"), "stderr_sha256": digest("b")},
        "authority": copy.deepcopy(runtime.CAPABILITY_AUTHORITY),
    }


def synthetic_evidence():
    dependency, manifest, manifest_bytes, inventory, implementation_review, implementation_review_bytes = complete_dependency_evidence()
    dependency_bytes = runtime.canonical_bytes(dependency)
    result = synthetic_result(dependency)
    assert runtime.build_capability_test_result(
        dependency,
        **{key: value for key, value in result.items() if key not in {"schema_version", "artifact", "platform", "architecture"}},
    ) == result
    result_bytes = runtime.canonical_bytes(result)
    implementation = {"path": "services/api/tests/fx_capability_v25.py", "sha256": digest("c")}
    report = runtime.build_capability_report(
        result, dependency, test_implementation=implementation, result_bytes=result_bytes,
    )
    report_bytes = runtime.canonical_bytes(report)
    review = {
        "schema_version": "1.0",
        "artifact": "FX_live_run_v24_Darwin_arm64_launch_capability_independent_review",
        "reviewed_dependency_contract": {
            "path": "docs/fund/stage3-outcome-FX-policy-v3-live-run-v25-dependency-contract.json",
            "sha256": runtime.sha256(dependency_bytes),
        },
        "reviewed_report": {"path": runtime.CAPABILITY_REPORT_PATH, "sha256": runtime.sha256(report_bytes)},
        "reviewed_test_implementation": implementation,
        "reviewed_test_result": {"path": runtime.CAPABILITY_RESULT_PATH, "sha256": runtime.sha256(result_bytes)},
        "reconstruction_verification": {
            "closed_schemas_verified": True, "hashes_verified": True,
            "result_to_report_exact": True, "runtime_interpreter_identity_verified": True,
            "success_state_verified": True,
        },
        "findings": [], "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass_eligible_for_runtime_construction",
        "authority": copy.deepcopy(runtime.REVIEW_AUTHORITY),
    }
    review_bytes = runtime.canonical_bytes(review)
    runtime.validate_capability_review(
        review, dependency_bytes=dependency_bytes, result_bytes=result_bytes,
        report_bytes=report_bytes, test_implementation=implementation,
    )
    return {
        "dependency": dependency, "dependency_bytes": dependency_bytes,
        "manifest": manifest, "manifest_bytes": manifest_bytes,
        "inventory": inventory, "implementation_review": implementation_review,
        "implementation_review_bytes": implementation_review_bytes,
        "result": result, "result_bytes": result_bytes, "report": report,
        "report_bytes": report_bytes, "capability_review": review,
        "capability_review_bytes": review_bytes, "capability_test_implementation": implementation,
    }


def activation_arguments(bundle: dict) -> dict:
    inventory = bundle["inventory"]
    return {
        "dependency_bytes": bundle["dependency_bytes"],
        "runtime_manifest_bytes": bundle["manifest_bytes"],
        "project_source_bytes": synthetic_project_evidence()[0],
        "wheel_inventory_manifest_bytes": inventory[1],
        "wheel_inventory_result_bytes": inventory[3],
        "wheel_inventory_review_bytes": inventory[5],
        "wheel_inventory_acceptance_bytes": inventory[7],
        "wheel_inventory_archived_files": inventory[8],
        "wheel_inventory_ordered_tags": inventory[9],
        "wheel_inventory_resolution_evidence": inventory[10],
        "result_bytes": bundle["result_bytes"], "report_bytes": bundle["report_bytes"],
        "capability_review_bytes": bundle["capability_review_bytes"],
        "implementation_review_bytes": bundle["implementation_review_bytes"],
    }


def synthetic_activation(bundle: dict):
    proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
    proposal_bytes = runtime.canonical_bytes(proposal)
    acceptance = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_owner_acceptance",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "owner_identity": runtime.OWNER_IDENTITY,
        "run_id": runtime.RUN_ID,
        "accepted_proposal": {
            "path": "docs/fund/stage3-outcome-FX-policy-v3-live-run-activation-proposal.json",
            "sha256": runtime.sha256(proposal_bytes),
        },
        "authorization": copy.deepcopy(runtime.ACTIVATION_AUTHORITY),
    }
    return proposal, proposal_bytes, acceptance, runtime.canonical_bytes(acceptance)


def test_offline_builders_and_closed_validators_accept_synthetic_chain():
    dependency, _, manifest_bytes, inventory, _, _ = complete_dependency_evidence()
    evidence = {
        "runtime_manifest_bytes": manifest_bytes,
        "project_source_bytes": synthetic_project_evidence()[0],
        "wheel_inventory_manifest_bytes": inventory[1],
        "wheel_inventory_result_bytes": inventory[3],
        "wheel_inventory_review_bytes": inventory[5],
        "wheel_inventory_acceptance_bytes": inventory[7],
        "wheel_inventory_archived_files": inventory[8],
        "wheel_inventory_ordered_tags": inventory[9],
        "wheel_inventory_resolution_evidence": inventory[10],
    }
    assert runtime.validate_dependency_contract(dependency, **evidence) == dependency
    builder_fields = {
        key: value for key, value in dependency.items()
        if key not in {"schema_version", "artifact", "entrypoint", "dynamic_entrypoints"}
    }
    assert runtime.build_dependency_contract(**builder_fields, **evidence) == dependency
    policy = runtime.build_import_policy(
        dependency, project_source_bytes=synthetic_project_evidence()[0],
    )
    assert runtime.validate_import_policy(
        policy, dependency, project_source_bytes=synthetic_project_evidence()[0],
    ) == policy
    launcher_path = "/runtime/services/api/scripts/launch_authenticated_FX_live_run_v25.py"
    plan = {
        "interpreter_path": dependency["interpreter_runtime"]["python_executable_path"],
        "interpreter_sha256": dependency["interpreter_runtime"]["python_executable_sha256"],
        "launcher_path": launcher_path, "launcher_sha256": dependency["launcher"]["sha256"],
        "arguments": [dependency["interpreter_runtime"]["python_executable_path"], "-I", "-S", "-B", launcher_path],
        "environment": {"LC_ALL": "C", "PATH": ""}, "lock_held": True,
        "pre_spawn_tree_sha256": runtime.sha256(manifest_bytes),
        "first_action_tree_sha256": runtime.sha256(manifest_bytes), "guard_healthy": True,
        "trust_model": "owner_controlled_same_uid_mutation_excluded",
    }
    assert runtime.build_launcher_plan(dependency=dependency, **plan) == plan
    synthetic_evidence()


def test_launcher_is_argument_free_and_hard_closed_without_future_artifacts():
    assert runtime.ACTIVATION_PROPOSAL_SHA256 is None
    assert runtime.OWNER_RUN_ACCEPTANCE_SHA256 is None
    assert launcher.ACTIVATION_PROPOSAL_SHA256 is None
    assert launcher.OWNER_RUN_ACCEPTANCE_SHA256 is None
    with pytest.raises(RuntimeError, match="activation remains closed"):
        launcher.main()


def test_synthetic_wheel_zip_is_byte_identical_across_mocked_wall_clocks(monkeypatch):
    first_name, first_bytes, first_lineage = _synthetic_wheel()
    monkeypatch.setattr(
        zipfile.time, "localtime",
        lambda *_args: (2031, 4, 5, 6, 7, 8, 5, 95, 1),
    )
    second_name, second_bytes, second_lineage = _synthetic_wheel()
    monkeypatch.setattr(
        zipfile.time, "localtime",
        lambda *_args: (2037, 11, 12, 13, 14, 16, 3, 316, 0),
    )
    third_name, third_bytes, third_lineage = _synthetic_wheel()

    assert first_name == second_name == third_name
    assert first_lineage == second_lineage == third_lineage
    assert first_bytes == second_bytes == third_bytes
    assert runtime.sha256(first_bytes) == runtime.sha256(second_bytes) == runtime.sha256(third_bytes)
    with zipfile.ZipFile(io.BytesIO(first_bytes), "r") as archive:
        assert archive.comment == b""
        for info in archive.infolist():
            assert info.date_time == WHEEL_ZIP_TIMESTAMP
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.create_system == 3
            assert info.create_version == 20
            assert info.extract_version == 20
            assert info.flag_bits == 0
            assert info.internal_attr == 0
            assert info.external_attr == WHEEL_ZIP_EXTERNAL_ATTR
            assert info.volume == 0
            assert info.extra == b""
            assert info.comment == b""


def test_canonical_bytes_reject_duplicate_noncanonical_and_bom():
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.parse_canonical_bytes(b'{"a":1,"a":1}')
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.parse_canonical_bytes(b'{"b":1, "a":2}')
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.parse_canonical_bytes(b'\xef\xbb\xbf{}')


def test_dependency_contract_rejects_capability_cycle_and_runtime_substitution():
    dependency = synthetic_dependency()
    dependency["capability_report_sha256"] = digest("a")
    with pytest.raises(runtime.FXRuntimeValidationError, match="schema|future capability"):
        validate_synthetic_dependency(dependency)
    dependency = synthetic_dependency()
    dependency["accepted_wheel_inventory"]["owner_acceptance_sha256"] = digest("z")
    with pytest.raises(runtime.FXRuntimeValidationError):
        validate_synthetic_dependency(dependency)
    dependency = synthetic_dependency()
    dependency["interpreter_runtime"]["platform_machine"] = "x86_64"
    with pytest.raises(runtime.FXRuntimeValidationError, match="platform"):
        validate_synthetic_dependency(dependency)


def test_runtime_manifest_rejects_writable_symlink_extra_and_missing_nodes():
    dependency, manifest_bytes = bound_dependency_and_manifest()
    manifest = runtime.parse_canonical_bytes(manifest_bytes)
    for mutation in ("writable", "symlink", "extra", "missing"):
        attacked = copy.deepcopy(manifest)
        if mutation == "writable":
            attacked["nodes"][-1]["mode"] = 0o644
        elif mutation == "symlink":
            attacked["nodes"][-1]["node_type"] = "SYMLINK"
        elif mutation == "extra":
            attacked["nodes"].append({"path": "zz-extra", "node_type": "REGULAR_FILE", "mode": 0o444, "size": 1, "sha256": digest("a")})
        else:
            attacked["nodes"].pop()
        attacked["nodes"].sort(key=lambda item: item["path"])
        with pytest.raises(runtime.FXRuntimeValidationError):
            runtime.validate_runtime_tree_manifest(attacked, dependency)


def test_recursive_project_closure_binds_sources_origins_runtime_tree_and_policy():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    assert runtime.validate_project_module_closure(
        dependency["project_files"], source_bytes=sources,
    ) == dependency["project_files"]
    policy = runtime.build_import_policy(
        dependency, project_source_bytes=sources,
    )
    for module, path in origins.items():
        assert policy["modules"][module] == {
            "origin_class": "FILE", "origin": path,
            "sha256": dependency["project_files"][path],
        }
    manifest = synthetic_manifest(dependency)
    manifest_files = {
        item["path"]: item["sha256"] for item in manifest["nodes"]
        if item["node_type"] == "REGULAR_FILE"
    }
    assert all(manifest_files[path] == digest for path, digest in dependency["project_files"].items())

    attacked_sources = dict(sources); attacked_sources.pop(origins["app.fund_policy.fx_helper_v1"])
    with pytest.raises(runtime.FXRuntimeValidationError, match="source universe"):
        runtime.validate_project_module_closure(
            dependency["project_files"], source_bytes=attacked_sources,
        )
    attacked_sources = dict(sources); attacked_sources["services/api/app/fund_policy/extra.py"] = b"X = 1\n"
    with pytest.raises(runtime.FXRuntimeValidationError, match="source universe"):
        runtime.validate_project_module_closure(
            dependency["project_files"], source_bytes=dict(sorted(attacked_sources.items())),
        )
    extra_path = "services/api/app/fund_policy/unreachable_v1.py"
    attacked_sources = dict(sources); attacked_sources[extra_path] = b"X = 1\n"
    attacked_files = dict(dependency["project_files"]); attacked_files[extra_path] = runtime.sha256(attacked_sources[extra_path])
    with pytest.raises(runtime.FXRuntimeValidationError, match="module universe"):
        runtime.validate_project_module_closure(
            dict(sorted(attacked_files.items())), source_bytes=dict(sorted(attacked_sources.items())),
        )
    substituted = dict(sources)
    substituted[origins["app.fund_policy.fx_helper_v1"]] = b"def helper():\n    return 1\n"
    with pytest.raises(runtime.FXRuntimeValidationError, match="project_files"):
        runtime.validate_project_module_closure(
            dependency["project_files"], source_bytes=substituted,
        )

    for omitted_module, message in (
        ("app.shared.risk", "imported module missing"),
        ("app.shared", "parent package missing"),
    ):
        omitted_path = origins[omitted_module]
        omitted_sources = dict(sources); omitted_sources.pop(omitted_path)
        omitted_files = dict(dependency["project_files"]); omitted_files.pop(omitted_path)
        with pytest.raises(runtime.FXRuntimeValidationError, match=message):
            runtime.validate_project_module_closure(
                dict(sorted(omitted_files.items())), source_bytes=dict(sorted(omitted_sources.items())),
            )

    live_path = origins["app.fund_policy.outcome_fx_live_run_v1"]
    for replacement, message in (
        (b"import app.shared.risk.missing\ndef execute_authorized_run():\n    return None\n", "imported module missing"),
        (b"from app.shared.risk import missing\ndef execute_authorized_run():\n    return None\n", "authenticated child missing at import statement"),
        (b"X = __import__('app.shared.risk')\ndef execute_authorized_run():\n    return None\n", "dynamic namespace/code mutation prohibited"),
    ):
        changed_sources = dict(sources); changed_sources[live_path] = replacement
        changed_files = dict(dependency["project_files"]); changed_files[live_path] = runtime.sha256(replacement)
        with pytest.raises(runtime.FXRuntimeValidationError, match=message):
            runtime.validate_project_module_closure(
                dict(sorted(changed_files.items())), source_bytes=dict(sorted(changed_sources.items())),
            )

    shared_path = origins["app.shared"]
    for replacement in (
        b"from . import ghost\n",
        b"__all__ = ['ghost']\n",
        b"from . import ghost as ghost\n__all__ = ['ghost']\n",
    ):
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = dict(dependency["project_files"]); changed_files[shared_path] = runtime.sha256(replacement)
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="authenticated child missing at import statement",
        ):
            runtime.validate_project_module_closure(
                dict(sorted(changed_files.items())), source_bytes=dict(sorted(changed_sources.items())),
            )

    recursive_sources = dict(sources)
    recursive_sources[shared_path] = b"from .risk import risk_score\n__all__ = ['risk_score']\n"
    recursive_sources[live_path] = (
        b"from app.fund_policy.fx_helper_v1 import helper\n"
        b"from app.shared import risk_score\n"
        b"def execute_authorized_run():\n    return helper(), risk_score()\n"
    )
    recursive_files = {
        path: runtime.sha256(body) for path, body in sorted(recursive_sources.items())
    }
    assert runtime.validate_project_module_closure(
        recursive_files, source_bytes=dict(sorted(recursive_sources.items())),
    ) == recursive_files


def test_importfrom_binding_history_cannot_retroactively_authenticate_missing_child():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    attacks = (
        b"from . import ghost\nfrom .risk import risk_score as ghost\n",
        b"from . import ghost\ndef ghost():\n    return 1\n",
        b"from . import ghost\nghost = risk_score\n",
        b"from . import ghost\nfrom .risk import risk_score as ghost\nghost = risk_score\n",
    )
    for replacement in attacks:
        parsed = runtime._parse_project_module("app.shared", replacement, is_package=True)
        history = parsed["binding_histories"]["ghost"]
        assert [binding["position"] for binding in history] == sorted(
            binding["position"] for binding in history
        )
        assert history[0] == {
            "kind": "import_from", "position": (1, 0),
            "target_base": "app.shared", "target_name": "ghost",
        }
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = dict(dependency["project_files"])
        changed_files[shared_path] = runtime.sha256(replacement)
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="authenticated child missing at import statement",
        ):
            runtime.validate_project_module_closure(
                dict(sorted(changed_files.items())),
                source_bytes=dict(sorted(changed_sources.items())),
            )

    for replacement in (
        b"ghost = 1\nfrom . import ghost\n",
        b"from .risk import risk_score as ghost\nfrom . import ghost\n",
    ):
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_importfrom_uses_exact_binding_state_before_statement():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    attacks = (
        b"ghost = 1\ndel ghost\nfrom . import ghost\n",
        b"from .risk import risk_score as ghost\ndel ghost\nfrom . import ghost\n",
        b"ghost: int\nfrom . import ghost\n",
        b"ghost = 1; del ghost; from . import ghost\n",
        b"from .risk import risk_score as ghost; del ghost; from . import ghost\n",
        b"ghost: int; from . import ghost\n",
        b"ghost = 1; other = 2; del ghost, other; from . import ghost\n",
    )
    for replacement in attacks:
        parsed = runtime._parse_project_module("app.shared", replacement, is_package=True)
        history = parsed["binding_histories"].get("ghost", [])
        assert [event["position"] for event in history] == sorted(
            event["position"] for event in history
        )
        if b"del ghost" in replacement:
            assert any(event["kind"] == "delete" for event in history)
        if b"del ghost, other" in replacement:
            assert parsed["binding_histories"]["other"][-1]["kind"] == "delete"
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="authenticated child missing at import statement",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )

    controls = (
        b"ghost = 1\nfrom . import ghost\n",
        b"from .risk import risk_score as ghost\nfrom . import ghost\n",
        b"ghost: int = 1\nfrom . import ghost\n",
        b"ghost = 1; from . import ghost\n",
        b"ghost = 1; del ghost; ghost = 2; from . import ghost\n",
        b"from .risk import risk_score as ghost; del ghost; from .risk import risk_score as ghost; from . import ghost\n",
    )
    for replacement in controls:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_module_compound_control_flow_cannot_hide_binding_mutation():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    attacks = (
        b"ghost = 1\nif True:\n    del ghost\n",
        b"ghost = 1\ntry:\n    del ghost\nexcept Exception:\n    pass\n",
        b"if True:\n    import app.shared.risk\n",
        b"if True:\n    ghost = 1\n",
        b"try:\n    ghost = 1\nexcept Exception:\n    pass\n",
        b"try:\n    pass\nexcept* Exception as ghost:\n    pass\n",
        b"for ghost in ():\n    pass\n",
        b"while False:\n    ghost = 1\n",
        b"with context as ghost:\n    pass\n",
        b"match 1:\n    case ghost:\n        pass\n",
    )
    for replacement in attacks:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="module compound binding mutation prohibited",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )

    controls = (
        b"if True:\n    pass\n",
        b"while False:\n    pass\n",
        b"try:\n    pass\nexcept Exception:\n    pass\n",
        b"with context:\n    pass\n",
        b"match 1:\n    case _:\n        pass\n",
        b"def harmless():\n    if True:\n        local = 1\n",
        b"class Harmless:\n    local = 1\n",
        b"harmless = lambda: (local := 1)\n",
    )
    for replacement in controls:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_dynamic_namespace_and_code_mutation_is_rejected_across_complete_ast():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    attacks = (
        b"globals().pop('ghost', None)\n",
        b"exec('del ghost')\n",
        b"eval('1')\n",
        b"builtins.compile('1', 'x', 'eval')\n",
        b"from importlib import import_module as load\n",
        b"import importlib as harmless_name\n",
        b"from importlib.util import spec_from_file_location\n",
        b"danger = builtins.eval\n",
        b"danger = getattr(builtins, 'exec')\n",
        b"danger = builtins.__dict__['eval']\n",
        b"def hidden():\n    locals()\n",
        b"def hidden(value=exec('pass')):\n    pass\n",
        b"@eval('decorator')\ndef hidden():\n    pass\n",
        b"def hidden():\n    setattr(object(), 'x', 1)\n",
        b"def hidden():\n    delattr(object(), 'x')\n",
        b"def hidden():\n    return importlib.import_module('x')\n",
    )
    for replacement in attacks:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="dynamic namespace/code mutation prohibited",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )


def test_reflection_and_namespace_mapping_access_is_closed_conservatively():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    reviewer_probes = (
        b"vars()\n",
        b"__builtins__['exec']\n",
        b"builtins.__dict__\n",
        b"sys.modules[__name__]\n",
        b"del sys.modules[__name__].ghost\n",
    )
    variants = (
        b"import sys as system\nsystem.modules.pop(__name__, None)\n",
        b"from sys import modules as registry\nregistry.clear()\n",
        b"namespace = vars()\nnamespace.update({})\n",
        b"builtins.__dict__.setdefault('ghost', 1)\n",
        b"del record.value\n",
        b"del mapping['ghost']\n",
        b"del (record.value, mapping['ghost'])\n",
        b"getattr(record, attribute_name)\n",
        b"hasattr(record, attribute_name)\n",
        b"getattr(record, '__dict__')\n",
        b"probe = getattr\nprobe(record, 'value')\n",
        b"import app.shared.risk as module_alias\ngetattr(module_alias, 'risk_score')\n",
        b"setattr(record, attribute_name, 1)\n",
        b"delattr(record, attribute_name)\n",
    )
    for replacement in (*reviewer_probes, *variants):
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="dynamic namespace/code mutation prohibited",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )

    controls = (
        b"value = record.value\n",
        b"value = record.method()\n",
        b"value = getattr(record, 'value')\n",
        b"value = hasattr(record, 'value')\n",
        b"value = mapping.pop('ghost', None)\n",
        b"def cleanup(record):\n    del record.value\n",
    )
    for replacement in controls:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_dunder_and_module_alias_propagation_is_closed_across_scopes():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    attacks = (
        b"import app.shared as me\nme.__delattr__('ghost')\n",
        b"record.__getattribute__('value')\n",
        b"record.__setattr__('value', 1)\n",
        b"record.__delattr__('value')\n",
        b"import sys\nsystem = sys\nsystem.modules.clear()\n",
        b"import sys\nsys.__getattribute__('modules')\n",
        b"import sys\ndef hidden():\n    system = sys\n    return system.modules\n",
        b"import sys\nfirst = second = sys\n",
        b"import sys\nfirst, second = (sys, object())\n",
        b"import sys\nsystem: object = sys\n",
        b"import sys\nvalue = (system := sys)\n",
        b"from . import risk as module_alias\ncopy = module_alias\n",
        b"from . import risk as module_alias\ncopy = (module_alias,)\n",
    )
    for replacement in attacks:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="dynamic namespace/code mutation prohibited",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )

    controls = (
        b"value = ordinary\n",
        b"value = record.value\n",
        b"value: object = record.value\n",
        b"first, second = (record.value, ordinary)\n",
        b"value = (ordinary_value := record.value)\n",
        b"def hidden():\n    value = record.value\n    return value\n",
        b"from .risk import risk_score\nvalue = risk_score()\n",
    )
    for replacement in controls:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_operator_reflection_factories_and_aliases_are_closed():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    reviewer_probes = (
        b"import operator\nselector = operator.attrgetter('__dict__')\n",
        b"import operator\ncaller = operator.methodcaller('__getattribute__', 'modules')\n",
    )
    variants = (
        b"import operator as op\nselector = op.attrgetter('ordinary')\n",
        b"from operator import attrgetter as select\nselector = select('ordinary')\n",
        b"from operator import methodcaller as invoke\ndef hidden():\n    return invoke('ordinary')\n",
        b"import operator\nselector = operator.attrgetter('value.__dict__.leaf')\n",
        b"import operator\nselector = operator.methodcaller('__delattr__', 'value')\n",
        b"import operator\nselector = operator.attrgetter(attribute_name)\n",
        b"from operator import attrgetter as select\nfactory = select\n",
        b"import operator as op\ndef hidden():\n    return op.methodcaller(method_name)\n",
    )
    for replacement in (*reviewer_probes, *variants):
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="dynamic namespace/code mutation prohibited",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )

    controls = (
        b"import operator\nvalue = operator.add(1, 2)\n",
        b"import operator as op\nvalue = op.eq(left, right)\n",
        b"from operator import add as plus\nvalue = plus(1, 2)\n",
        b"import operator\nselector = operator.itemgetter(0)\n",
        b"import operator\ndef hidden():\n    return operator.mul(2, 3)\n",
    )
    for replacement in controls:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_operator_factory_import_declarations_cannot_cross_module_boundaries():
    dependency = synthetic_dependency()
    sources, origins = synthetic_project_evidence()
    shared_path = origins["app.shared"]
    risk_path = origins["app.shared.risk"]
    declarations = (
        b"from operator import attrgetter\n",
        b"from operator import methodcaller as invoke\n",
        b"from operator import attrgetter as first\nsecond = first\n",
        b"from operator import methodcaller as invoke\n__all__ = ['invoke']\n",
        b"from operator import add, attrgetter as hidden\n__all__ = ['add']\n",
    )
    for replacement in declarations:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        with pytest.raises(
            runtime.FXRuntimeValidationError,
            match="dynamic namespace/code mutation prohibited",
        ):
            runtime.validate_project_module_closure(
                changed_files, source_bytes=dict(sorted(changed_sources.items())),
            )

    cross_module_sources = dict(sources)
    cross_module_sources[risk_path] = (
        b"from operator import attrgetter as exported_factory\n"
        b"__all__ = ['exported_factory']\n"
    )
    cross_module_sources[shared_path] = (
        b"from .risk import exported_factory\n"
        b"__all__ = ['exported_factory']\n"
    )
    cross_module_files = {
        path: runtime.sha256(body) for path, body in sorted(cross_module_sources.items())
    }
    with pytest.raises(
        runtime.FXRuntimeValidationError,
        match="dynamic namespace/code mutation prohibited",
    ):
        runtime.validate_project_module_closure(
            cross_module_files,
            source_bytes=dict(sorted(cross_module_sources.items())),
        )

    controls = (
        b"import operator\n",
        b"from operator import add\n",
        b"from operator import add as plus, eq as same, itemgetter as select\n",
        b"from operator import add, eq, itemgetter\n__all__ = ['add', 'eq', 'itemgetter']\n",
        b"def hidden():\n    from operator import add as plus\n    return plus(1, 2)\n",
    )
    for replacement in controls:
        changed_sources = dict(sources); changed_sources[shared_path] = replacement
        changed_files = {
            path: runtime.sha256(body) for path, body in sorted(changed_sources.items())
        }
        assert runtime.validate_project_module_closure(
            changed_files, source_bytes=dict(sorted(changed_sources.items())),
        ) == changed_files


def test_import_policy_rejects_shadow_namespace_and_guard_boundary_changes():
    dependency = synthetic_dependency()
    policy = runtime.build_import_policy(
        dependency, project_source_bytes=synthetic_project_evidence()[0],
    )
    attacks = []
    shadow = copy.deepcopy(policy); shadow["modules"]["shadow"] = {"origin_class": "FILE", "origin": "site-packages/shadow.py", "sha256": digest("a")}; attacks.append(shadow)
    namespace = copy.deepcopy(policy); namespace["namespace_contributors"] = {"demo": ["other"]}; attacks.append(namespace)
    guard = copy.deepcopy(policy); guard["guard_boundaries"].remove("before_database"); attacks.append(guard)
    for attacked in attacks:
        with pytest.raises(runtime.FXRuntimeValidationError):
            runtime.validate_import_policy(
                attacked, dependency, project_source_bytes=synthetic_project_evidence()[0],
            )


def test_capability_result_attacks_are_closed():
    dependency = synthetic_dependency()
    result = synthetic_result(dependency)
    mutations = []
    extra = copy.deepcopy(result); extra["extra"] = False; mutations.append(extra)
    events = copy.deepcopy(result); events["event_sequence"][2:4] = reversed(events["event_sequence"][2:4]); mutations.append(events)
    flags = copy.deepcopy(result); flags["capability_flags"]["isolated"] = False; mutations.append(flags)
    identity = copy.deepcopy(result); identity["invocation"]["executable_path"] = "/different/python"; mutations.append(identity)
    implementation = copy.deepcopy(result); implementation["invocation"]["python_implementation"] = "pypy"; mutations.append(implementation)
    process = copy.deepcopy(result); process["process"]["exit_code"] = True; mutations.append(process)
    preimport = copy.deepcopy(result); preimport["preimport_modules"].reverse(); mutations.append(preimport)
    for attacked in mutations:
        with pytest.raises(runtime.FXRuntimeValidationError):
            runtime.validate_capability_test_result(attacked, dependency)


def test_report_review_and_activation_cross_bindings_are_exact():
    bundle = synthetic_evidence()
    dependency = bundle["dependency"]; result = bundle["result"]; report = bundle["report"]
    result_bytes = bundle["result_bytes"]; report_bytes = bundle["report_bytes"]
    review = bundle["capability_review"]
    attacked_report = copy.deepcopy(report); attacked_report["python_flags"] = ["-S", "-I", "-B"]
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.validate_capability_report(attacked_report, result, dependency, result_bytes=result_bytes)
    attacked_review = copy.deepcopy(review); attacked_review["reconstruction_verification"].pop("runtime_interpreter_identity_verified")
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.validate_capability_review(
            attacked_review, dependency_bytes=bundle["dependency_bytes"], result_bytes=result_bytes,
            report_bytes=report_bytes, test_implementation=bundle["capability_test_implementation"],
        )
    proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
    proposal_bytes = runtime.canonical_bytes(proposal)
    runtime.validate_activation_proposal(
        proposal, proposal_bytes=proposal_bytes, **activation_arguments(bundle),
    )
    attacked = copy.deepcopy(proposal); attacked["bindings"].pop("capability_review_sha256")
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.validate_activation_proposal(
            attacked, proposal_bytes=runtime.canonical_bytes(attacked), **activation_arguments(bundle),
        )


def test_synthetic_state_machine_and_identity_are_fail_closed():
    bundle = synthetic_evidence()
    dependency = bundle["dependency"]; result = bundle["result"]
    proposal, proposal_bytes, _, acceptance_bytes = synthetic_activation(bundle)
    base = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_state",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "run_id": runtime.RUN_ID,
        "activation_proposal_sha256": runtime.sha256(proposal_bytes),
        "owner_run_acceptance_sha256": runtime.sha256(acceptance_bytes),
        "implementation_sha256": proposal["bindings"]["implementation_sha256"],
        "state": "AUTHORIZED_NOT_STARTED", "generation": 0,
        "prior_state_sha256": digest("0"), "terminal_artifact_sha256": digest("0"),
    }
    running = copy.deepcopy(base)
    running.update(state="RUNNING", generation=1, prior_state_sha256=runtime.sha256(runtime.canonical_bytes(base)))
    runtime.validate_state_transition(
        base, running, activation_proposal_bytes=proposal_bytes,
        activation_evidence=activation_arguments(bundle),
        owner_acceptance_bytes=acceptance_bytes,
    )
    receipt = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_completed_receipt",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "run_id": runtime.RUN_ID,
        "activation_proposal_sha256": runtime.sha256(proposal_bytes),
        "owner_run_acceptance_sha256": runtime.sha256(acceptance_bytes),
        "implementation_sha256": proposal["bindings"]["implementation_sha256"],
        "terminal_state": "COMPLETED",
        "authority": {
            "run_execution_completed": True, "reconciliation_admitted": False,
            "PIT_use": False, "downstream_use": False, "orders": False, "trades": False,
        },
    }
    receipt_bytes = runtime.canonical_bytes(receipt)
    completed = copy.deepcopy(running)
    completed.update(state="COMPLETED", generation=2, prior_state_sha256=runtime.sha256(runtime.canonical_bytes(running)), terminal_artifact_sha256=runtime.sha256(receipt_bytes))
    runtime.validate_state_transition(
        running, completed, activation_proposal_bytes=proposal_bytes,
        activation_evidence=activation_arguments(bundle),
        owner_acceptance_bytes=acceptance_bytes,
        prior_prior_state_bytes=runtime.canonical_bytes(base), terminal_receipt_bytes=receipt_bytes,
    )
    attacked = copy.deepcopy(running); attacked["owner_profile_id"] = "other"
    with pytest.raises(runtime.FXRuntimeValidationError, match="identity"):
        runtime.validate_state_transition(
            base, attacked, activation_proposal_bytes=proposal_bytes,
            activation_evidence=activation_arguments(bundle),
            owner_acceptance_bytes=acceptance_bytes,
        )
    attacked = copy.deepcopy(base); attacked["generation"] = False
    with pytest.raises(runtime.FXRuntimeValidationError, match="generation"):
        runtime.validate_state(
            attacked, activation_proposal_bytes=proposal_bytes,
            activation_evidence=activation_arguments(bundle),
            owner_acceptance_bytes=acceptance_bytes,
        )
    forged_receipt = copy.deepcopy(receipt); forged_receipt["implementation_sha256"] = digest("f")
    forged_receipt_bytes = runtime.canonical_bytes(forged_receipt)
    forged_terminal = copy.deepcopy(completed)
    forged_terminal["terminal_artifact_sha256"] = runtime.sha256(forged_receipt_bytes)
    with pytest.raises(runtime.FXRuntimeValidationError, match="receipt binding"):
        runtime.validate_state_transition(
            running, forged_terminal, activation_proposal_bytes=proposal_bytes,
            activation_evidence=activation_arguments(bundle),
            owner_acceptance_bytes=acceptance_bytes,
            prior_prior_state_bytes=runtime.canonical_bytes(base),
            terminal_receipt_bytes=forged_receipt_bytes,
        )
    snapshot = {
        "interpreter_path": dependency["interpreter_runtime"]["python_executable_path"],
        "interpreter_sha256": dependency["interpreter_runtime"]["python_executable_sha256"],
        "python_implementation": "cpython", "python_version": "3.13.12",
        "platform_system": "Darwin", "platform_machine": "arm64",
        "launcher_sha256": dependency["launcher"]["sha256"],
        "runtime_tree_manifest_sha256": dependency["construction_bindings"]["runtime_tree_manifest_sha256"],
        "guard_healthy": True, "lock_held": True,
    }
    runtime.validate_identity_snapshot(snapshot, dependency, result)
    snapshot["guard_healthy"] = False
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.validate_identity_snapshot(snapshot, dependency, result)


def test_import_guard_policy_hash_is_recomputed_from_zeroed_authentication():
    dependency = synthetic_dependency()
    dependency["runtime_authentication"]["import_guard"]["policy_sha256"] = digest("f")
    with pytest.raises(runtime.FXRuntimeValidationError, match="policy hash"):
        validate_synthetic_dependency(dependency)
    dependency = synthetic_dependency()
    dependency["runtime_authentication"]["builtin_modules"].append("time")
    dependency["runtime_authentication"]["builtin_modules"].sort()
    with pytest.raises(runtime.FXRuntimeValidationError, match="policy hash"):
        validate_synthetic_dependency(dependency)


def test_installed_file_mapping_binds_wheel_hash_size_mode_record_and_generation():
    dependency = synthetic_dependency()
    for field, value in (("sha256", digest("f")), ("size", 8), ("mode", 0o555)):
        attacked = copy.deepcopy(dependency)
        attacked["runtime_authentication"]["site_packages_files"]["demo_dist/__init__.py"][field] = value
        attacked["runtime_authentication"]["import_guard"]["policy_sha256"] = runtime._runtime_policy_sha256(attacked["runtime_authentication"])
        with pytest.raises(runtime.FXRuntimeValidationError, match="identity|lineage"):
            validate_synthetic_dependency(attacked)
    attacked = copy.deepcopy(dependency)
    attacked["installed_distributions"]["demo-dist"]["wheel_RECORD_sha256"] = digest("f")
    inventory = synthetic_wheel_inventory(attacked)
    original_inventory = synthetic_wheel_inventory(dependency)
    with pytest.raises(runtime.FXRuntimeValidationError, match="binding|lineage|RECORD hash"):
        runtime._validate_accepted_wheel_inventory_artifacts(
            attacked, manifest_bytes=original_inventory[1], result_bytes=original_inventory[3],
            review_bytes=original_inventory[5], acceptance_bytes=original_inventory[7],
            archived_files=original_inventory[8], ordered_tags=original_inventory[9],
            resolution_evidence=original_inventory[10],
        )
    generated = copy.deepcopy(dependency)
    generated_record = {
        "sha256": runtime.sha256(b""), "size": 0,
        "mode": 0o444, "generation_rule": "empty_file",
    }
    generated["installed_distributions"]["demo-dist"]["installation_generated_files"] = {
        "demo_dist-1.0.dist-info/INSTALLER": generated_record,
    }
    generated["runtime_authentication"]["site_packages_files"]["demo_dist-1.0.dist-info/INSTALLER"] = {
        "sha256": runtime.sha256(b""), "size": 1,
        "mode": 0o444, "distribution": "demo-dist",
    }
    generated["runtime_authentication"]["site_packages_files"] = dict(sorted(generated["runtime_authentication"]["site_packages_files"].items()))
    generated["runtime_authentication"]["import_guard"]["policy_sha256"] = runtime._runtime_policy_sha256(generated["runtime_authentication"])
    with pytest.raises(runtime.FXRuntimeValidationError, match="lineage"):
        validate_synthetic_dependency(generated)


def test_generated_installed_files_are_derived_from_exact_rules():
    for rule, raw in (("empty_file", b""), ("literal_base64url", b"installer\n")):
        dependency = synthetic_dependency()
        path = "demo_dist-1.0.dist-info/INSTALLER"
        generated = {
            "sha256": runtime.sha256(raw), "size": len(raw), "mode": 0o444,
            "generation_rule": rule,
        }
        if rule == "literal_base64url":
            generated["literal_base64url"] = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        dependency["installed_distributions"]["demo-dist"]["installation_generated_files"] = {path: generated}
        dependency["runtime_authentication"]["site_packages_files"][path] = {
            "sha256": runtime.sha256(raw), "size": len(raw), "mode": 0o444,
            "distribution": "demo-dist",
        }
        dependency["runtime_authentication"]["site_packages_files"] = dict(sorted(
            dependency["runtime_authentication"]["site_packages_files"].items()
        ))
        dependency["runtime_authentication"]["import_guard"]["policy_sha256"] = runtime._runtime_policy_sha256(
            dependency["runtime_authentication"]
        )
        validate_synthetic_dependency(dependency)

    attacks = [
        ({"sha256": digest("f"), "size": 0, "mode": 0o444, "generation_rule": "empty_file"}, "derivation"),
        ({"sha256": runtime.sha256(b"x"), "size": 1, "mode": 0o444, "generation_rule": "literal_base64url", "literal_base64url": "eA=="}, "base64url"),
        ({"sha256": runtime.sha256(b"x"), "size": 1, "mode": 0o444, "generation_rule": "literal_base64url", "literal_base64url": "AB"}, "noncanonical"),
        ({"sha256": runtime.sha256(b""), "size": 0, "mode": 0o444, "generation_rule": "copy_file"}, "rule"),
    ]
    for generated, message in attacks:
        dependency = synthetic_dependency()
        dependency["installed_distributions"]["demo-dist"]["installation_generated_files"] = {
            "demo_dist-1.0.dist-info/INSTALLER": generated,
        }
        with pytest.raises(runtime.FXRuntimeValidationError, match=message):
            validate_synthetic_dependency(dependency)


def test_wheel_inventory_full_chain_cannot_substitute_selected_wheel_lineage():
    bundle = synthetic_evidence()
    dependency = copy.deepcopy(bundle["dependency"])
    dependency["installed_distributions"]["demo-dist"]["selected_wheel_sha256"] = digest("f")
    with pytest.raises(runtime.FXRuntimeValidationError, match="selected wheel lineage"):
        runtime.validate_dependency_contract(
            dependency, runtime_manifest_bytes=bundle["manifest_bytes"],
            project_source_bytes=synthetic_project_evidence()[0],
            wheel_inventory_manifest_bytes=bundle["inventory"][1],
            wheel_inventory_result_bytes=bundle["inventory"][3],
            wheel_inventory_review_bytes=bundle["inventory"][5],
            wheel_inventory_acceptance_bytes=bundle["inventory"][7],
            wheel_inventory_archived_files=bundle["inventory"][8],
            wheel_inventory_ordered_tags=bundle["inventory"][9],
            wheel_inventory_resolution_evidence=bundle["inventory"][10],
        )


def test_wheel_v7_convergence_bindings_reject_legacy_missing_and_substituted_evidence():
    dependency = synthetic_dependency()
    inventory = synthetic_wheel_inventory(dependency)
    manifest = inventory[0]
    envelope = inventory[10]
    inner = envelope["wheel_v7_resolution_evidence"]
    accepted = dependency["accepted_wheel_inventory"]
    assert manifest["bindings"]["design_sha256"] == runtime.WHEEL_DESIGN_SHA256
    assert manifest["bindings"]["implementation_sha256"] == runtime.WHEEL_IMPLEMENTATION_SHA256
    assert manifest["bindings"]["tests_sha256"] == runtime.WHEEL_TESTS_SHA256
    assert manifest["bindings"]["resolution_inputs_sha256"] != manifest["bindings"]["run_proposal_sha256"]
    assert inner["dependency_contract"]["requirements_lock"] == dependency["requirements_lock"]
    assert dependency["requirements_lock"]["direct_roots"] == ["demo-dist==1.0"]
    runtime._validate_wheel_v7_import_export_inventory(
        inner["dependency_contract"]["import_export_inventory"],
    )
    assert accepted["implementation_review_path"] == runtime.WHEEL_IMPLEMENTATION_REVIEW_PATH
    assert accepted["result_path"] == runtime.WHEEL_INVENTORY_RESULT_PATH
    assert accepted["owner_run_acceptance_path"] == runtime.WHEEL_OWNER_RUN_ACCEPTANCE_PATH

    legacy = copy.deepcopy(dependency)
    legacy["accepted_wheel_inventory"]["design_sha256"] = runtime.wheel_v7.PRIOR_V5_DESIGN_SHA256
    with pytest.raises(runtime.FXRuntimeValidationError, match="v7 governance"):
        validate_synthetic_dependency(legacy)

    missing = copy.deepcopy(dependency)
    del missing["accepted_wheel_inventory"]["resolution_inputs_sha256"]
    with pytest.raises(runtime.FXRuntimeValidationError, match="schema"):
        validate_synthetic_dependency(missing)

    aliased = copy.deepcopy(dependency)
    aliased["accepted_wheel_inventory"]["resolution_inputs_sha256"] = (
        aliased["accepted_wheel_inventory"]["run_proposal_sha256"]
    )
    with pytest.raises(runtime.FXRuntimeValidationError, match="aliases run proposal"):
        validate_synthetic_dependency(aliased)

    legacy_review = copy.deepcopy(inventory[4])
    legacy_review["artifact"] = "fund_authenticated_wheel_inventory_acquisition_v5_result_independent_review"
    with pytest.raises(runtime.FXRuntimeValidationError, match="review identity"):
        runtime._validate_accepted_wheel_inventory_artifacts(
            dependency, manifest_bytes=inventory[1], result_bytes=inventory[3],
            review_bytes=runtime.canonical_bytes(legacy_review),
            acceptance_bytes=inventory[7], archived_files=inventory[8],
            ordered_tags=inventory[9], resolution_evidence=envelope,
        )

    forged_implementation_review = runtime.parse_canonical_bytes(
        envelope["implementation_review_bytes"],
    )
    forged_implementation_review["reviewed_implementation"]["sha256"] = digest("f")
    forged_envelope = copy.deepcopy(envelope)
    forged_envelope["implementation_review_bytes"] = runtime.canonical_bytes(
        forged_implementation_review,
    )
    with pytest.raises(runtime.FXRuntimeValidationError, match="implementation review binding"):
        runtime._validate_accepted_wheel_inventory_artifacts(
            dependency, manifest_bytes=inventory[1], result_bytes=inventory[3],
            review_bytes=inventory[5], acceptance_bytes=inventory[7],
            archived_files=inventory[8], ordered_tags=inventory[9],
            resolution_evidence=forged_envelope,
        )

    substituted_inventory = copy.deepcopy(
        inner["dependency_contract"]["import_export_inventory"],
    )
    substituted_inventory["modules"][0]["source_sha256"] = digest("f")
    with pytest.raises(runtime.FXRuntimeValidationError, match="inventory tree"):
        runtime._validate_wheel_v7_import_export_inventory(substituted_inventory)

    drifted_lock = copy.deepcopy(dependency)
    drifted_lock["requirements_lock"]["direct_roots"] = ["demo-dist==2.0"]
    with pytest.raises(runtime.FXRuntimeValidationError, match="direct root lock binding"):
        runtime._validate_accepted_wheel_inventory_artifacts(
            drifted_lock, manifest_bytes=inventory[1], result_bytes=inventory[3],
            review_bytes=inventory[5], acceptance_bytes=inventory[7],
            archived_files=inventory[8], ordered_tags=inventory[9],
            resolution_evidence=envelope,
        )


def test_independent_reviews_are_input_only_and_forgery_fails_activation():
    assert not hasattr(runtime, "build_capability_review")
    bundle = synthetic_evidence()
    forged = copy.deepcopy(bundle["implementation_review"])
    forged["reviewed_implementation"]["sha256"] = digest("f")
    forged_bytes = runtime.canonical_bytes(forged)
    arguments = activation_arguments(bundle)
    arguments["implementation_review_bytes"] = forged_bytes
    with pytest.raises(runtime.FXRuntimeValidationError, match="implementation review"):
        runtime.build_activation_proposal(**arguments)
    forged = copy.deepcopy(bundle["capability_review"])
    forged["findings"] = [{"severity": "P1", "message": "forged clean disposition"}]
    arguments = activation_arguments(bundle)
    arguments["capability_review_bytes"] = runtime.canonical_bytes(forged)
    with pytest.raises(runtime.FXRuntimeValidationError, match="not clean"):
        runtime.build_activation_proposal(**arguments)


def test_production_dependency_and_activation_reject_evidence_free_or_synthetic_identity():
    synthetic = synthetic_dependency()
    production = copy.deepcopy(synthetic)
    production["artifact"] = "stage3_outcome_FX_policy_v3_live_run_dependency_contract"
    with pytest.raises(TypeError):
        runtime.validate_dependency_contract(production)
    fields = {
        key: value for key, value in production.items()
        if key not in {"schema_version", "artifact", "entrypoint", "dynamic_entrypoints"}
    }
    with pytest.raises(TypeError):
        runtime.build_dependency_contract(**fields)
    bundle = synthetic_evidence()
    attacked = copy.deepcopy(bundle["dependency"])
    attacked["artifact"] = "stage3_outcome_FX_policy_v3_live_run_dependency_contract_synthetic_fixture"
    arguments = activation_arguments(bundle)
    arguments["dependency_bytes"] = runtime.canonical_bytes(attacked)
    with pytest.raises(runtime.FXRuntimeValidationError, match="dependency contract identity"):
        runtime.build_activation_proposal(**arguments)


def test_generation_zero_replays_full_activation_and_review_authority_chain():
    bundle = synthetic_evidence()
    proposal, proposal_bytes, _, acceptance_bytes = synthetic_activation(bundle)
    base = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_state",
        "owner_profile_id": runtime.OWNER_PROFILE_ID, "run_id": runtime.RUN_ID,
        "activation_proposal_sha256": runtime.sha256(proposal_bytes),
        "owner_run_acceptance_sha256": runtime.sha256(acceptance_bytes),
        "implementation_sha256": proposal["bindings"]["implementation_sha256"],
        "state": "AUTHORIZED_NOT_STARTED", "generation": 0,
        "prior_state_sha256": digest("0"), "terminal_artifact_sha256": digest("0"),
    }
    with pytest.raises(runtime.FXRuntimeValidationError, match="state activation evidence"):
        runtime.validate_state(
            base, activation_proposal_bytes=proposal_bytes, activation_evidence={},
            owner_acceptance_bytes=acceptance_bytes,
        )
    forged_review = copy.deepcopy(bundle["implementation_review"])
    forged_review["reviewed_design"]["sha256"] = digest("f")
    evidence = activation_arguments(bundle)
    evidence["implementation_review_bytes"] = runtime.canonical_bytes(forged_review)
    with pytest.raises(runtime.FXRuntimeValidationError, match="authority binding"):
        runtime.validate_state(
            base, activation_proposal_bytes=proposal_bytes, activation_evidence=evidence,
            owner_acceptance_bytes=acceptance_bytes,
        )
def test_activation_semantically_rejects_canonical_evidence_substitution():
    bundle = synthetic_evidence()
    proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
    proposal_bytes = runtime.canonical_bytes(proposal)
    substituted = copy.deepcopy(bundle["result"])
    substituted["captured_streams"]["stdout_sha256"] = digest("f")
    arguments = activation_arguments(bundle)
    arguments["result_bytes"] = runtime.canonical_bytes(substituted)
    with pytest.raises(runtime.FXRuntimeValidationError, match="report reconstruction|binding"):
        runtime.validate_activation_proposal(
            proposal, proposal_bytes=proposal_bytes, **arguments,
        )
    noncanonical = b'{"schema_version":"1.0", "artifact":"x"}'
    arguments = activation_arguments(bundle); arguments["report_bytes"] = noncanonical
    with pytest.raises(runtime.FXRuntimeValidationError, match="canonical"):
        runtime.validate_activation_proposal(
            proposal, proposal_bytes=proposal_bytes, **arguments,
        )


REQUIRED_ATTACKS = {
    "current_environment_same_version_mutation", "unloaded_shadow_module", "lazy_import_after_lock",
    "alternate_namespace_contributor", "wheel_inventory_substitution", "metadata_runtime_cross_binding",
    "guard_removal_before_database_or_CAS", "extra_distribution_or_stdlib_file",
    "old_v3_dependency_pointer_resurrection", "omit_or_reorder_retained_pair",
    "launcher_wrong_interpreter_or_argv", "bootstrap_import_before_hash_validation",
    "project_or_site_path_shadowing", "dependency_contract_runtime_or_wheel_inventory_substitution",
    "extra_activation_binding_key", "guard_removal_at_runner_return", "missing_nested_dependency_key",
    "wheel_inventory_owner_acceptance_substitution", "bootstrap_hash_or_architecture_mismatch",
    "launcher_path_TOCTOU_after_open", "fd3_replacement_or_close", "environment_key_addition",
    "writable_runtime_generation", "mutable_current_symlink",
    "proposal_extra_runtime_key_or_dependency_contract_cycle", "interpreter_path_swap_after_descriptor_hash",
    "fexecve_unavailable", "fd3_writable_alias_or_nonzero_offset", "openat_ancestor_symlink",
    "bootstrap_binary_not_reviewed_output", "toolchain_header_or_SDK_substitution",
    "dependency_authority_missing_design_or_runtime_key", "omit_or_reorder_-I_-S_-B",
    "global_site_or_pth_exec_before_launcher", "writable_generation_node", "lock_not_held",
    "interpreter_or_launcher_mutation_detected_pre_spawn_or_first_action",
    "claim_malicious_owner_resistance", "capability_result_substitution",
    "capability_report_contains_review_hash", "flag_reorder_or_environment_extra",
    "preimport_duplicate_or_wrong_origin_hash", "test_result_nonzero_or_stream_hash_mismatch",
    "review_report_substitution", "dependency_contract_omits_capability_review",
    "test_result_extra_key_or_duplicate_key", "test_result_noncanonical_bytes",
    "event_marker_missing_duplicate_or_reordered", "flag_or_environment_reconstruction_mismatch",
    "preimport_record_reordered_or_transformed", "stream_hash_or_exit_code_mismatch",
    "report_authority_not_exact_result_authority", "capability_report_contains_review_field",
    "review_reconstruction_boolean_false_or_extra", "dependency_contract_omits_test_result",
    "capability_test_from_different_interpreter_same_version",
    "capability_test_path_hash_not_dependency_contract", "runtime_implementation_or_version_mismatch",
    "runtime_platform_or_architecture_mismatch", "review_omits_runtime_identity_boolean",
    "dependency_contract_contains_future_capability_hash",
    "activation_omits_or_substitutes_capability_artifact",
}


DELETE = object()
REVERSE = object()


ATTACK_MUTATIONS = {
    "current_environment_same_version_mutation": ("result_dependency", ("interpreter_runtime", "python_executable_sha256"), digest("f")),
    "unloaded_shadow_module": ("shadow_module", (), None),
    "lazy_import_after_lock": ("policy", ("guard_boundaries",), REVERSE),
    "alternate_namespace_contributor": ("policy", ("namespace_contributors",), {"demo": ["other"]}),
    "wheel_inventory_substitution": ("wheel_acceptance", ("accepted_result", "sha256"), digest("f")),
    "metadata_runtime_cross_binding": ("dependency", ("artifact",), "strategic_metadata_dependency_contract"),
    "guard_removal_before_database_or_CAS": ("policy", ("guard_boundaries",), ["before_lock"]),
    "extra_distribution_or_stdlib_file": ("extra_stdlib", (), None),
    "old_v3_dependency_pointer_resurrection": ("dependency", ("schema_version",), "1.0"),
    "omit_or_reorder_retained_pair": ("dependency", ("dynamic_entrypoints",), ["old.v3"]),
    "launcher_wrong_interpreter_or_argv": ("result", ("invocation", "arguments"), ["-S", "-I", "-B", "/runtime/x.py"]),
    "bootstrap_import_before_hash_validation": ("capability_ordering_activation", (), None),
    "project_or_site_path_shadowing": ("project_shadow", (), None),
    "dependency_contract_runtime_or_wheel_inventory_substitution": ("dependency", ("accepted_wheel_inventory", "manifest_path"), "docs/fund/substituted.json"),
    "extra_activation_binding_key": ("activation", ("bindings", "unexpected_sha256"), digest("f")),
    "guard_removal_at_runner_return": ("policy", ("guard_boundaries",), ["before_return"]),
    "missing_nested_dependency_key": ("dependency", ("bootstrap", "architecture"), DELETE),
    "wheel_inventory_owner_acceptance_substitution": ("wheel_acceptance", ("owner_identity",), "contact@example.com"),
    "bootstrap_hash_or_architecture_mismatch": ("dependency", ("bootstrap", "architecture"), "x86_64"),
    "launcher_path_TOCTOU_after_open": ("launcher", ("launcher_path",), "/runtime/replaced_launcher.py"),
    "fd3_replacement_or_close": ("obsolete_activation", (), "descriptor"),
    "environment_key_addition": ("result", ("environment", "HOME"), "/tmp"),
    "writable_runtime_generation": ("manifest", ("nodes", -1, "mode"), 0o644),
    "mutable_current_symlink": ("manifest", ("nodes", -1, "node_type"), "SYMLINK"),
    "proposal_extra_runtime_key_or_dependency_contract_cycle": ("activation", ("bindings", "runtime_sha256"), digest("f")),
    "interpreter_path_swap_after_descriptor_hash": ("result", ("invocation", "executable_path"), "/different/python"),
    "fexecve_unavailable": ("obsolete_activation", (), "fexecve"),
    "fd3_writable_alias_or_nonzero_offset": ("obsolete_activation", (), "fd3_alias"),
    "openat_ancestor_symlink": ("dependency", ("bootstrap", "path"), "services/../bootstrap"),
    "bootstrap_binary_not_reviewed_output": ("dependency", ("construction_bindings", "bootstrap_binary_sha256"), digest("f")),
    "toolchain_header_or_SDK_substitution": ("obsolete_activation", (), "toolchain"),
    "dependency_authority_missing_design_or_runtime_key": ("dependency", ("authority", "runtime_constructed"), DELETE),
    "omit_or_reorder_-I_-S_-B": ("result", ("invocation", "arguments"), ["-I", "-B", "-S", "/runtime/x.py"]),
    "global_site_or_pth_exec_before_launcher": ("result", ("capability_flags", "site_disabled"), False),
    "writable_generation_node": ("manifest", ("nodes", -1, "mode"), 0o666),
    "lock_not_held": ("launcher", ("lock_held",), False),
    "interpreter_or_launcher_mutation_detected_pre_spawn_or_first_action": ("launcher", ("launcher_sha256",), digest("e")),
    "claim_malicious_owner_resistance": ("launcher", ("trust_model",), "malicious_owner_resistant"),
    "capability_result_substitution": ("result_report", ("captured_streams", "stdout_sha256"), digest("f")),
    "capability_report_contains_review_hash": ("report", ("review_sha256",), digest("f")),
    "flag_reorder_or_environment_extra": ("result", ("environment", "PYTHONPATH"), "/tmp"),
    "preimport_duplicate_or_wrong_origin_hash": ("result", ("preimport_modules", 1, "origin_class"), "FILE"),
    "test_result_nonzero_or_stream_hash_mismatch": ("result", ("process", "exit_code"), 1),
    "review_report_substitution": ("review", ("reviewed_report", "sha256"), digest("f")),
    "dependency_contract_omits_capability_review": ("review", ("reviewed_dependency_contract",), DELETE),
    "test_result_extra_key_or_duplicate_key": ("raw_duplicate_result", (), None),
    "test_result_noncanonical_bytes": ("noncanonical_result", (), None),
    "event_marker_missing_duplicate_or_reordered": ("result", ("event_sequence",), REVERSE),
    "flag_or_environment_reconstruction_mismatch": ("report", ("environment", "PATH"), "/usr/bin"),
    "preimport_record_reordered_or_transformed": ("result", ("preimport_modules",), REVERSE),
    "stream_hash_or_exit_code_mismatch": ("report", ("test_result", "stderr_sha256"), digest("f")),
    "report_authority_not_exact_result_authority": ("report", ("authority", "downstream_use"), True),
    "capability_report_contains_review_field": ("report", ("review",), {}),
    "review_reconstruction_boolean_false_or_extra": ("review", ("reconstruction_verification", "hashes_verified"), False),
    "dependency_contract_omits_test_result": ("review", ("reviewed_test_result",), DELETE),
    "capability_test_from_different_interpreter_same_version": ("result", ("invocation", "executable_sha256"), digest("f")),
    "capability_test_path_hash_not_dependency_contract": ("result", ("invocation", "executable_path"), "/other/cpython"),
    "runtime_implementation_or_version_mismatch": ("result", ("invocation", "python_implementation"), "pypy"),
    "runtime_platform_or_architecture_mismatch": ("result", ("invocation", "platform_machine"), "x86_64"),
    "review_omits_runtime_identity_boolean": ("review", ("reconstruction_verification", "runtime_interpreter_identity_verified"), DELETE),
    "dependency_contract_contains_future_capability_hash": ("dependency", ("construction_bindings", "capability_review_sha256"), digest("f")),
    "activation_omits_or_substitutes_capability_artifact": ("activation", ("bindings", "capability_review_sha256"), digest("f")),
}

ATTACK_EXPECTED_CHECKPOINTS = {
    "activation_omits_or_substitutes_capability_artifact": "activation binding differs",
    "alternate_namespace_contributor": "alternate namespace contributor",
    "bootstrap_binary_not_reviewed_output": "bootstrap binary review binding differs",
    "bootstrap_hash_or_architecture_mismatch": "bootstrap identity differs",
    "bootstrap_import_before_hash_validation": "capability event sequence differs",
    "capability_report_contains_review_field": "capability report schema differs",
    "capability_report_contains_review_hash": "capability report schema differs",
    "capability_result_substitution": "capability report reconstruction differs",
    "capability_test_from_different_interpreter_same_version": "capability interpreter identity differs",
    "capability_test_path_hash_not_dependency_contract": "capability interpreter identity differs",
    "claim_malicious_owner_resistance": "launcher trust-model claim differs",
    "current_environment_same_version_mutation": "capability interpreter identity differs",
    "dependency_authority_missing_design_or_runtime_key": "dependency authority differs",
    "dependency_contract_contains_future_capability_hash": "construction bindings schema differs",
    "dependency_contract_omits_capability_review": "capability review schema differs",
    "dependency_contract_omits_test_result": "capability review schema differs",
    "dependency_contract_runtime_or_wheel_inventory_substitution": "wheel inventory cross-binding differs",
    "environment_key_addition": "capability environment differs",
    "event_marker_missing_duplicate_or_reordered": "capability event sequence differs",
    "extra_activation_binding_key": "activation bindings schema differs",
    "extra_distribution_or_stdlib_file": "import policy differs from runtime contract",
    "fd3_replacement_or_close": "obsolete descriptor/toolchain evidence prohibited",
    "fd3_writable_alias_or_nonzero_offset": "obsolete descriptor/toolchain evidence prohibited",
    "fexecve_unavailable": "obsolete descriptor/toolchain evidence prohibited",
    "flag_or_environment_reconstruction_mismatch": "capability report reconstruction differs",
    "flag_reorder_or_environment_extra": "capability environment differs",
    "global_site_or_pth_exec_before_launcher": "capability flags differ",
    "guard_removal_at_runner_return": "import policy differs from runtime contract",
    "guard_removal_before_database_or_CAS": "import policy differs from runtime contract",
    "interpreter_or_launcher_mutation_detected_pre_spawn_or_first_action": "launcher hash differs",
    "interpreter_path_swap_after_descriptor_hash": "capability interpreter identity differs",
    "launcher_path_TOCTOU_after_open": "launcher arguments differ",
    "launcher_wrong_interpreter_or_argv": "capability arguments differ",
    "lazy_import_after_lock": "import policy differs from runtime contract",
    "lock_not_held": "launcher lock or guard differs",
    "metadata_runtime_cross_binding": "dependency contract identity differs",
    "missing_nested_dependency_key": "bootstrap schema differs",
    "mutable_current_symlink": "runtime node type differs",
    "old_v3_dependency_pointer_resurrection": "dependency contract identity differs",
    "omit_or_reorder_-I_-S_-B": "capability arguments differ",
    "omit_or_reorder_retained_pair": "dependency contract identity differs",
    "openat_ancestor_symlink": "bootstrap path differs",
    "preimport_duplicate_or_wrong_origin_hash": "preimport file origin differs",
    "preimport_record_reordered_or_transformed": "preimport module order differs",
    "project_or_site_path_shadowing": "project closure canonical module collision",
    "proposal_extra_runtime_key_or_dependency_contract_cycle": "activation bindings schema differs",
    "report_authority_not_exact_result_authority": "capability report reconstruction differs",
    "review_omits_runtime_identity_boolean": "capability review reconstruction differs",
    "review_reconstruction_boolean_false_or_extra": "capability review reconstruction differs",
    "review_report_substitution": "reviewed_report binding differs",
    "runtime_implementation_or_version_mismatch": "capability interpreter identity differs",
    "runtime_platform_or_architecture_mismatch": "capability interpreter identity differs",
    "stream_hash_or_exit_code_mismatch": "capability report reconstruction differs",
    "test_result_extra_key_or_duplicate_key": "canonical JSON bytes differ",
    "test_result_noncanonical_bytes": "canonical JSON bytes differ",
    "test_result_nonzero_or_stream_hash_mismatch": "capability process differs",
    "toolchain_header_or_SDK_substitution": "obsolete descriptor/toolchain evidence prohibited",
    "unloaded_shadow_module": "shadow module ownership differs",
    "wheel_inventory_owner_acceptance_substitution": "wheel inventory acceptance identity differs",
    "wheel_inventory_substitution": "wheel inventory acceptance binding differs",
    "writable_generation_node": "writable runtime generation",
    "writable_runtime_generation": "writable runtime generation",
}


def _mutate(value, path, replacement):
    target = value
    for key in path[:-1]:
        target = target[key]
    key = path[-1]
    if replacement is DELETE:
        del target[key]
    elif replacement is REVERSE:
        target[key] = list(reversed(target[key]))
    else:
        target[key] = replacement


def _obsolete_v21_evidence(kind: str, dependency: dict) -> tuple[str, dict]:
    common = {
        "schema_version": "1.0",
        "bootstrap_sha256": dependency["bootstrap"]["sha256"],
        "launcher_sha256": dependency["launcher"]["sha256"],
    }
    if kind == "descriptor":
        return "descriptor_execution_evidence", {
            **common, "artifact": "FX_live_run_v21_descriptor_execution_evidence",
            "descriptor_number": 3, "descriptor_sha256": digest("1"),
            "replacement_or_close_detected": True,
        }
    if kind == "fexecve":
        return "fexecve_capability_evidence", {
            **common, "artifact": "FX_live_run_v21_fexecve_capability_evidence",
            "available": False, "probe_sha256": digest("2"),
        }
    if kind == "fd3_alias":
        return "fd3_alias_evidence", {
            **common, "artifact": "FX_live_run_v21_fd3_alias_evidence",
            "descriptor_number": 3, "mode": 0o644, "offset": 1,
            "observation_sha256": digest("3"),
        }
    if kind == "toolchain":
        return "bootstrap_toolchain_manifest_evidence", {
            **common, "artifact": "FX_live_run_v21_bootstrap_toolchain_manifest_evidence",
            "manifest_sha256": digest("4"), "sdk_sha256": digest("5"),
            "headers_tree_sha256": digest("6"),
        }
    raise AssertionError(f"unknown obsolete evidence kind: {kind}")


def _execute_obsolete_activation_attack(kind: str) -> None:
    bundle = synthetic_evidence()
    proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
    dependency = copy.deepcopy(bundle["dependency"])
    key, evidence = _obsolete_v21_evidence(kind, dependency)
    dependency["construction_bindings"][key] = evidence
    arguments = activation_arguments(bundle)
    arguments["dependency_bytes"] = runtime.canonical_bytes(dependency)
    runtime.validate_activation_proposal(
        proposal, proposal_bytes=runtime.canonical_bytes(proposal), **arguments,
    )


def _execute_capability_ordering_activation_attack() -> None:
    bundle = synthetic_evidence()
    proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
    result = copy.deepcopy(bundle["result"])
    result["event_sequence"].insert(1, "project_imported_before_first_validation")
    result_bytes = runtime.canonical_bytes(result)
    report = runtime._expected_capability_report(
        result, bundle["capability_test_implementation"], result_bytes,
    )
    report_bytes = runtime.canonical_bytes(report)
    review = copy.deepcopy(bundle["capability_review"])
    review["reviewed_test_result"]["sha256"] = runtime.sha256(result_bytes)
    review["reviewed_report"]["sha256"] = runtime.sha256(report_bytes)
    review_bytes = runtime.canonical_bytes(review)
    proposal["bindings"]["capability_test_result_sha256"] = runtime.sha256(result_bytes)
    proposal["bindings"]["capability_report_sha256"] = runtime.sha256(report_bytes)
    proposal["bindings"]["capability_review_sha256"] = runtime.sha256(review_bytes)
    arguments = activation_arguments(bundle)
    arguments.update(
        result_bytes=result_bytes, report_bytes=report_bytes,
        capability_review_bytes=review_bytes,
    )
    runtime.validate_activation_proposal(
        proposal, proposal_bytes=runtime.canonical_bytes(proposal), **arguments,
    )


def _execute_attack(domain, path, replacement):
    bundle = synthetic_evidence()
    dependency = bundle["dependency"]
    if domain == "dependency":
        value = synthetic_dependency(); _mutate(value, path, replacement)
        validate_synthetic_dependency(value)
    elif domain == "result_dependency":
        value = copy.deepcopy(dependency); _mutate(value, path, replacement)
        runtime.validate_capability_test_result(bundle["result"], value)
    elif domain == "result_report":
        value = copy.deepcopy(bundle["result"]); _mutate(value, path, replacement)
        runtime.validate_capability_report(
            bundle["report"], value, dependency,
            result_bytes=runtime.canonical_bytes(value),
        )
    elif domain == "result":
        value = copy.deepcopy(bundle["result"]); _mutate(value, path, replacement)
        runtime.validate_capability_test_result(value, dependency)
    elif domain == "report":
        value = copy.deepcopy(bundle["report"]); _mutate(value, path, replacement)
        runtime.validate_capability_report(value, bundle["result"], dependency, result_bytes=bundle["result_bytes"])
    elif domain == "review":
        value = copy.deepcopy(bundle["capability_review"]); _mutate(value, path, replacement)
        runtime.validate_capability_review(
            value, dependency_bytes=bundle["dependency_bytes"], result_bytes=bundle["result_bytes"],
            report_bytes=bundle["report_bytes"], test_implementation=bundle["capability_test_implementation"],
        )
    elif domain == "activation":
        value = runtime.build_activation_proposal(**activation_arguments(bundle)); _mutate(value, path, replacement)
        runtime.validate_activation_proposal(
            value, proposal_bytes=runtime.canonical_bytes(value), **activation_arguments(bundle),
        )
    elif domain == "policy":
        value = runtime.build_import_policy(
            synthetic_dependency(), project_source_bytes=synthetic_project_evidence()[0],
        ); _mutate(value, path, replacement)
        runtime.validate_import_policy(
            value, synthetic_dependency(), project_source_bytes=synthetic_project_evidence()[0],
        )
    elif domain == "extra_stdlib":
        value = synthetic_dependency()
        policy = runtime.build_import_policy(
            value, project_source_bytes=synthetic_project_evidence()[0],
        )
        value["runtime_authentication"]["stdlib_files"]["decimal"] = {
            "normalized_absolute_path": "/opt/fx-runtime/lib/python3.13/decimal.py",
            "sha256": digest("f"), "size": 200, "mode": 0o444,
        }
        value["runtime_authentication"]["stdlib_files"] = dict(sorted(
            value["runtime_authentication"]["stdlib_files"].items()
        ))
        value["runtime_authentication"]["import_guard"]["policy_sha256"] = runtime._runtime_policy_sha256(
            value["runtime_authentication"]
        )
        runtime.validate_import_policy(
            policy, value, project_source_bytes=synthetic_project_evidence()[0],
        )
    elif domain == "shadow_module":
        value = synthetic_dependency()
        value["runtime_authentication"]["stdlib_files"]["demo_dist"] = {
            "normalized_absolute_path": "/opt/fx-runtime/lib/python3.13/demo_dist.py",
            "sha256": digest("f"), "size": 200, "mode": 0o444,
        }
        value["runtime_authentication"]["stdlib_files"] = dict(sorted(
            value["runtime_authentication"]["stdlib_files"].items()
        ))
        value["runtime_authentication"]["import_guard"]["policy_sha256"] = runtime._runtime_policy_sha256(
            value["runtime_authentication"]
        )
        validate_synthetic_dependency(value)
    elif domain == "project_shadow":
        sources, _ = synthetic_project_evidence()
        shadow_path = "services/api/app/fund_policy/fx_helper_v1/__init__.py"
        sources[shadow_path] = b"\n"
        project_files = dict(dependency["project_files"])
        project_files[shadow_path] = runtime.sha256(b"\n")
        runtime.validate_project_module_closure(
            dict(sorted(project_files.items())), source_bytes=dict(sorted(sources.items())),
        )
    elif domain == "manifest":
        value = copy.deepcopy(bundle["manifest"]); _mutate(value, path, replacement)
        runtime.validate_runtime_tree_manifest(value, dependency)
    elif domain == "obsolete_activation":
        _execute_obsolete_activation_attack(replacement)
    elif domain == "capability_ordering_activation":
        _execute_capability_ordering_activation_attack()
    elif domain == "launcher":
        manifest_hash = runtime.sha256(bundle["manifest_bytes"])
        launcher_path = "/runtime/services/api/scripts/launch_authenticated_FX_live_run_v25.py"
        value = {
            "interpreter_path": dependency["interpreter_runtime"]["python_executable_path"],
            "interpreter_sha256": dependency["interpreter_runtime"]["python_executable_sha256"],
            "launcher_path": launcher_path, "launcher_sha256": dependency["launcher"]["sha256"],
            "arguments": [dependency["interpreter_runtime"]["python_executable_path"], "-I", "-S", "-B", launcher_path],
            "environment": {"LC_ALL": "C", "PATH": ""}, "lock_held": True,
            "pre_spawn_tree_sha256": manifest_hash, "first_action_tree_sha256": manifest_hash,
            "guard_healthy": True, "trust_model": "owner_controlled_same_uid_mutation_excluded",
        }
        _mutate(value, path, replacement); runtime.validate_launcher_plan(value, dependency)
    elif domain == "wheel_acceptance":
        inventory = bundle["inventory"]
        acceptance = copy.deepcopy(inventory[6]); _mutate(acceptance, path, replacement)
        runtime._validate_accepted_wheel_inventory_artifacts(
            dependency, manifest_bytes=inventory[1], result_bytes=inventory[3],
            review_bytes=inventory[5], acceptance_bytes=runtime.canonical_bytes(acceptance),
            archived_files=inventory[8], ordered_tags=inventory[9],
            resolution_evidence=inventory[10],
        )
    elif domain == "noncanonical_result":
        proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
        arguments = activation_arguments(bundle); arguments["result_bytes"] += b"\n"
        runtime.validate_activation_proposal(
            proposal, proposal_bytes=runtime.canonical_bytes(proposal), **arguments,
        )
    elif domain == "raw_duplicate_result":
        proposal = runtime.build_activation_proposal(**activation_arguments(bundle))
        arguments = activation_arguments(bundle)
        body = arguments["result_bytes"]
        arguments["result_bytes"] = body.replace(
            b'{"architecture":"arm64"',
            b'{"architecture":"arm64","architecture":"arm64"', 1,
        )
        runtime.validate_activation_proposal(
            proposal, proposal_bytes=runtime.canonical_bytes(proposal), **arguments,
        )
    else:
        raise AssertionError(f"unregistered semantic domain: {domain}")


@pytest.mark.parametrize("attack_name", sorted(REQUIRED_ATTACKS))
def test_each_v18_through_v25_attack_executes_a_semantic_rejection(attack_name):
    assert set(ATTACK_MUTATIONS) == REQUIRED_ATTACKS
    assert set(ATTACK_EXPECTED_CHECKPOINTS) == REQUIRED_ATTACKS
    with pytest.raises(
        runtime.FXRuntimeValidationError,
        match=ATTACK_EXPECTED_CHECKPOINTS[attack_name],
    ) as caught:
        _execute_attack(*ATTACK_MUTATIONS[attack_name])
    assert type(caught.value) is runtime.FXRuntimeValidationError


def test_design_authority_is_exactly_v18_through_v25():
    assert len(ATTACK_MUTATIONS) == 62
    assert set(runtime.DESIGN_CHAIN) == set(range(18, 26))
    with pytest.raises(runtime.FXRuntimeValidationError):
        runtime.validate_design_authority({})
