from __future__ import annotations

import ast
import base64
import csv
import hashlib
import io
import json
import struct
import zipfile
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy import authenticated_wheel_inventory_acquisition_v1 as wheel


NOW = "2026-08-09T12:00:00.000000Z"
HASH = "a" * 64
TARGET = {
    "implementation_name": "cpython", "implementation_version": "3.13.12",
    "os_name": "posix", "platform_machine": "arm64", "platform_release": "",
    "platform_system": "Darwin", "platform_version": "",
    "platform_python_implementation": "CPython", "python_full_version": "3.13.12",
    "python_version": "3.13", "sys_platform": "darwin",
}
TAG = "cp313-cp313-macosx_11_0_arm64"


def _digest(raw: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def _wheel(name="demo", version="1.0", requirements=(), *, tag=TAG, compression=zipfile.ZIP_STORED):
    normalized = name.replace("-", "_")
    prefix = f"{normalized}-{version}.dist-info/"
    metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\nRequires-Python: >=3.13\n".encode()
    for requirement in requirements:
        metadata += f"Requires-Dist: {requirement}\n".encode()
    wheel_metadata = f"Wheel-Version: 1.0\nGenerator: synthetic\nRoot-Is-Purelib: true\nTag: {tag}\n".encode()
    members = {
        f"{normalized}/__init__.py": b"VALUE = 1\n",
        prefix + "METADATA": metadata,
        prefix + "WHEEL": wheel_metadata,
    }
    record_path = prefix + "RECORD"
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    for path, raw in members.items():
        writer.writerow([path, _digest(raw), str(len(raw))])
    writer.writerow([record_path, "", ""])
    members[record_path] = output.getvalue().encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=compression) as archive:
        for path, raw in members.items():
            archive.writestr(path, raw)
    filename = f"{normalized}-{version}-{tag}.whl"
    return filename, stream.getvalue()


def _request(name: str, raw: bytes):
    normalized = wheel.normalize_project_name(name)
    return {
        "URL": f"https://pypi.org/pypi/{normalized}/json", "method": "GET", "status": 200,
        "content_type": "application/json;charset=utf-8", "content_encoding": "identity",
        "content_length": len(raw), "ETag": None, "Last_Modified": None,
        "retrieved_at": NOW, "raw_sha256": wheel.sha256_bytes(raw), "raw_size": len(raw),
    }


def _provider_raw(name: str, releases: dict[str, list[dict]]):
    return wheel.canonical_bytes({"info": {"name": name}, "releases": releases})


def _provider_file(filename: str, raw: bytes, *, requires_python=">=3.13", yanked=False, url=None, packagetype="bdist_wheel"):
    return {
        "filename": filename,
        "url": url or f"https://files.pythonhosted.org/{filename}",
        "packagetype": packagetype, "python_version": "py3",
        "requires_python": requires_python, "yanked": yanked, "size": len(raw),
        "digests": {"sha256": wheel.sha256_bytes(raw)},
        "upload_time_iso_8601": NOW,
    }


def _sidecar(name: str, versions: list[tuple[str, bytes, tuple[str, ...]]]):
    releases = {}
    raw_wheels = {}
    for version, raw, _ in versions:
        filename = f"{name.replace('-', '_')}-{version}-{TAG}.whl"
        releases[version] = [_provider_file(filename, raw)]
        raw_wheels[filename] = raw
    raw = _provider_raw(name, releases)
    return wheel.normalize_provider_response(raw, _request(name, raw), requested_name=name), raw_wheels


def _nonce(byte: int) -> str:
    return base64.urlsafe_b64encode(bytes([byte]) * 32).decode().rstrip("=")


def _broker_request(sequence=1, nonce=None, hostname="pypi.org"):
    return {"run_id": "run-1", "sequence": sequence, "request_nonce": nonce or _nonce(sequence), "hostname": hostname}


def _broker_record(request=None, *, addresses=None, selected="8.8.8.8", failure=None, created=100, expires=200):
    request = request or _broker_request()
    record = {
        "schema_version": "1.0", "artifact": "fund_wheel_inventory_DNS_broker_record",
        **request, "created_monotonic_ns": created, "expires_monotonic_ns": expires,
        "addresses": addresses or ["8.8.8.8"], "selected_address": selected,
        "failure": failure, "record_sha256": wheel.ZERO_HASH,
    }
    record["record_sha256"] = wheel.broker_record_hash(record)
    return record


def _bindings():
    return {
        "design_sha256": wheel.DESIGN_SHA256, "design_review_sha256": wheel.DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": wheel.OWNER_CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_sha256": "1" * 64, "tests_sha256": "2" * 64,
        "dependency_contract_sha256": "3" * 64, "implementation_review_sha256": "4" * 64,
        "resolution_inputs_sha256": "7" * 64,
        "run_proposal_sha256": "5" * 64, "owner_run_acceptance_sha256": "6" * 64,
    }


def _manifest_bundle():
    filename, wheel_raw = _wheel()
    provider_raw = _provider_raw("demo", {"1.0": [_provider_file(filename, wheel_raw)]})
    sidecar = wheel.normalize_provider_response(provider_raw, _request("demo", provider_raw), requested_name="demo")
    sidecar_raw = wheel.canonical_bytes(sidecar)
    archived = {
        "provider/normalized/demo.json": sidecar_raw,
        "provider/raw/demo.json": provider_raw,
        f"wheels/{filename}": wheel_raw,
    }
    files = [
        {"path": path, "sha256": wheel.sha256_bytes(raw), "size": len(raw), "mode": "0600"}
        for path, raw in sorted(archived.items())
    ]
    raw_records = [item for item in files if item["path"].startswith("provider/raw/")]
    direct_roots = ["demo==1.0"]
    lock_distributions = {
        "demo": {
            "version": "1.0", "selected_wheel_filename": filename,
            "selected_wheel_sha256": wheel.sha256_bytes(wheel_raw),
        },
    }
    lock_raw = wheel.canonical_bytes({
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_requirements_lock",
        "direct_roots": direct_roots, "distributions": lock_distributions,
    })
    dependency_contract = {
        "requirements_lock": {
            "path": "services/api/requirements-acquisition.lock",
            "sha256": wheel.sha256_bytes(lock_raw), "direct_roots": direct_roots,
            "distributions": lock_distributions,
        },
    }
    resolution_inputs = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_resolution_inputs",
        "owner_profile_id": wheel.OWNER_PROFILE_ID, "run_id": "run-1",
        "requirements_lock_sha256": wheel.sha256_bytes(lock_raw), "direct_requirements": direct_roots,
        "target_environment": dict(TARGET), "ordered_tags": [TAG],
        "ordered_tags_sha256": wheel.sha256_bytes(wheel.canonical_bytes([TAG])),
    }
    resolution_raw = wheel.canonical_bytes(resolution_inputs)
    bindings = _bindings()
    bindings["dependency_contract_sha256"] = wheel.sha256_bytes(wheel.canonical_bytes(dependency_contract))
    bindings["resolution_inputs_sha256"] = wheel.sha256_bytes(resolution_raw)
    proposal_authority = wheel.authority(completed=False)
    proposal_authority["one_bounded_PyPI_acquisition"] = True
    proposal = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_run_proposal",
        "owner_profile_id": wheel.OWNER_PROFILE_ID, "run_id": "run-1",
        "bindings": {key: bindings[key] for key in wheel.RUN_BINDING_KEYS},
        "authorization": proposal_authority,
    }
    proposal_raw = wheel.canonical_bytes(proposal)
    bindings["run_proposal_sha256"] = wheel.sha256_bytes(proposal_raw)
    acceptance = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_owner_run_acceptance",
        "owner_profile_id": wheel.OWNER_PROFILE_ID, "run_id": "run-1",
        "accepted_run_proposal_sha256": bindings["run_proposal_sha256"],
        "authorization": proposal_authority,
    }
    acceptance_raw = wheel.canonical_bytes(acceptance)
    bindings["owner_run_acceptance_sha256"] = wheel.sha256_bytes(acceptance_raw)
    manifest = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_manifest",
        "as_of_date": wheel.AS_OF_DATE, "owner_profile_id": wheel.OWNER_PROFILE_ID,
        "run_id": "run-1",
        "target_runtime": {"python_implementation": "CPython", "python_version": "3.13.12", "platform_system": "Darwin", "platform_machine": "arm64", "ordered_tags_sha256": wheel.sha256_bytes(wheel.canonical_bytes([TAG]))},
        "bindings": bindings,
        "provider": {"name": "Python Package Index", "allowed_hosts": list(wheel.ALLOWED_HOSTS), "raw_record_count": 1, "raw_records_tree_hash": wheel.sha256_bytes(wheel.canonical_bytes(raw_records))},
        "distributions": [{"normalized_name": "demo", "version": "1.0", "active_requirements": [], "selected_wheel_filename": filename, "selected_wheel_sha256": wheel.sha256_bytes(wheel_raw), "selected_wheel_size": len(wheel_raw), "selected_tag": TAG, "provider_record_sha256": wheel.sha256_bytes(sidecar_raw)}],
        "files": files, "tree_hash": wheel.sha256_bytes(wheel.canonical_bytes(files)),
        "authority": wheel.authority(completed=True),
    }
    resolution_evidence = {
        "resolution_inputs_bytes": resolution_raw, "run_proposal_bytes": proposal_raw,
        "owner_run_acceptance_bytes": acceptance_raw, "requirements_lock_bytes": lock_raw,
        "dependency_contract": dependency_contract,
    }
    return manifest, archived, [TAG], resolution_evidence


def _completed_receipt(manifest):
    raw = wheel.canonical_bytes(manifest)
    wheel_files = [item for item in manifest["files"] if item["path"].startswith("wheels/")]
    return {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_result",
        "as_of_date": wheel.AS_OF_DATE, "owner_profile_id": wheel.OWNER_PROFILE_ID,
        "run_id": "run-1", "terminal_status": "COMPLETED", "bindings": deepcopy(manifest["bindings"]),
        "inventory_manifest_sha256": wheel.sha256_bytes(raw), "inventory_tree_hash": manifest["tree_hash"],
        "distribution_count": len(manifest["distributions"]), "wheel_count": len(wheel_files),
        "total_bytes": sum(item["size"] for item in wheel_files),
        "failure_class": None, "authority": wheel.authority(completed=True),
    }


def _sync_manifest_file_records(manifest, archived):
    manifest["files"] = [
        {"path": path, "sha256": wheel.sha256_bytes(raw), "size": len(raw), "mode": "0600"}
        for path, raw in sorted(archived.items())
    ]
    manifest["tree_hash"] = wheel.sha256_bytes(wheel.canonical_bytes(manifest["files"]))
    raw_records = [item for item in manifest["files"] if item["path"].startswith("provider/raw/")]
    manifest["provider"]["raw_record_count"] = len(raw_records)
    manifest["provider"]["raw_records_tree_hash"] = wheel.sha256_bytes(wheel.canonical_bytes(raw_records))


def _rebind_resolution_evidence(manifest, resolution):
    resolution_raw = resolution["resolution_inputs_bytes"]
    manifest["bindings"]["resolution_inputs_sha256"] = wheel.sha256_bytes(resolution_raw)
    manifest["bindings"]["dependency_contract_sha256"] = wheel.sha256_bytes(
        wheel.canonical_bytes(resolution["dependency_contract"])
    )
    proposal = wheel.canonical_object(resolution["run_proposal_bytes"])
    proposal["bindings"] = {key: manifest["bindings"][key] for key in wheel.RUN_BINDING_KEYS}
    resolution["run_proposal_bytes"] = wheel.canonical_bytes(proposal)
    manifest["bindings"]["run_proposal_sha256"] = wheel.sha256_bytes(resolution["run_proposal_bytes"])
    acceptance = wheel.canonical_object(resolution["owner_run_acceptance_bytes"])
    acceptance["accepted_run_proposal_sha256"] = manifest["bindings"]["run_proposal_sha256"]
    acceptance["authorization"] = proposal["authorization"]
    resolution["owner_run_acceptance_bytes"] = wheel.canonical_bytes(acceptance)
    manifest["bindings"]["owner_run_acceptance_sha256"] = wheel.sha256_bytes(
        resolution["owner_run_acceptance_bytes"]
    )


def test_module_has_no_operational_surface_or_forbidden_imports():
    source = open(wheel.__file__, encoding="utf-8").read()
    tree = ast.parse(source)
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert not imported.intersection({"socket", "subprocess", "os", "pathlib", "requests", "httpx", "urllib.request", "importlib.metadata"})
    assert "open(" not in source and "getaddrinfo" not in source and "Popen" not in source


def test_canonicalization_is_exact_and_rejects_noncanonical_bytes():
    assert wheel.canonical_bytes({"b": 1, "a": "x"}) == b'{"a":"x","b":1}'
    assert wheel.canonical_object(b'{"a":"x","b":1}') == {"a": "x", "b": 1}
    for raw in (b'{"b":1,"a":"x"}', b'{"a":"x","b":1}\n', b'{"a":NaN}'):
        with pytest.raises(wheel.ContractError):
            wheel.canonical_object(raw)


def test_governance_requires_exact_complete_hash_bound_bundle():
    with pytest.raises(wheel.ContractError, match="closure"):
        wheel.validate_governance_bundle({})


def test_request_record_round_trip_and_nullable_headers():
    body = b"{}"
    record = wheel.request_record_from_headers(
        url="https://pypi.org/pypi/demo/json", status=200,
        headers=[("Content-Type", " application/json "), ("Content-Encoding", "identity"), ("Content-Length", "2")],
        body=body, retrieved_at=NOW, kind="json",
    )
    assert record["ETag"] is None and record["Last_Modified"] is None


@pytest.mark.parametrize("attack", [None, "proxy", "CA", "redirect", "DNS", "descriptor"])
def test_closed_transport_policy(attack):
    policy = {
        "allowed_hosts": list(wheel.ALLOWED_HOSTS), "method": "GET", "redirects": False,
        "proxy": None, "custom_CA": None, "client_certificate": None,
        "minimum_TLS": "TLSv1.2", "child_DNS": False,
        "inherited_descriptors": ["stdin", "stdout", "stderr", "broker_seqpacket"],
        "destination_port": 443,
    }
    if attack == "proxy": policy["proxy"] = "http://proxy"
    elif attack == "CA": policy["custom_CA"] = "ca.pem"
    elif attack == "redirect": policy["redirects"] = True
    elif attack == "DNS": policy["child_DNS"] = True
    elif attack == "descriptor": policy["inherited_descriptors"].append("secret")
    if attack is None:
        wheel.validate_transport_policy(policy)
    else:
        with pytest.raises(wheel.ContractError):
            wheel.validate_transport_policy(policy)


def test_request_state_machine_enforces_shared_deadlines_and_terminal_failure():
    protocol = wheel.RequestProtocol(whole_deadline_ns=1_000, per_request_limit_ns=100)
    protocol.begin(url="https://pypi.org/pypi/demo/json", kind="json", now_monotonic_ns=100)
    record = protocol.response(
        status=200, headers=[("Content-Type", "application/json"), ("Content-Encoding", "identity"), ("Content-Length", "2")],
        body=b"{}", retrieved_at=NOW, now_monotonic_ns=150,
    )
    assert record["status"] == 200
    protocol.begin(url="https://pypi.org/pypi/demo/json", kind="json", now_monotonic_ns=800)
    with pytest.raises(wheel.ContractError, match="deadline"):
        protocol.response(status=200, headers=[], body=b"{}", retrieved_at=NOW, now_monotonic_ns=901)
    with pytest.raises(wheel.ContractError, match="start state"):
        protocol.begin(url="https://pypi.org/pypi/demo/json", kind="json", now_monotonic_ns=902)


@pytest.mark.parametrize("mutation", ["missing_nullable", "duplicate_length", "encoded", "wrong_type", "redirect", "length", "hash"])
def test_request_protocol_attacks(mutation):
    body = b"{}"
    headers = [("Content-Type", "application/json"), ("Content-Encoding", "identity"), ("Content-Length", "2")]
    if mutation == "duplicate_length":
        headers.append(("content-length", "2"))
    if mutation == "encoded":
        headers[1] = ("Content-Encoding", "gzip")
    if mutation == "wrong_type":
        headers[0] = ("Content-Type", "application/zip")
    status = 302 if mutation == "redirect" else 200
    if mutation in {"duplicate_length", "encoded", "wrong_type", "redirect"}:
        with pytest.raises(wheel.ContractError):
            wheel.request_record_from_headers(url="https://pypi.org/pypi/demo/json", status=status, headers=headers, body=body, retrieved_at=NOW, kind="json")
        return
    record = wheel.request_record_from_headers(url="https://pypi.org/pypi/demo/json", status=200, headers=headers, body=body, retrieved_at=NOW, kind="json")
    if mutation == "missing_nullable":
        del record["ETag"]
    elif mutation == "length":
        record["content_length"] = 3
    else:
        record["raw_sha256"] = "0" * 64
    with pytest.raises(wheel.ContractError):
        wheel.validate_request_record(record, body, expected_url="https://pypi.org/pypi/demo/json", kind="json")


@pytest.mark.parametrize("url", [
    "http://pypi.org/pypi/demo/json", "https://evil.example/x", "https://contact@example.com/x",
    "https://pypi.org:443/x", "https://pypi.org:444/x", "https://pypi.org/x?query=1", "https://pypi.org/x#fragment",
])
def test_request_rejects_untrusted_or_ambiguous_urls(url):
    with pytest.raises(wheel.ContractError):
        wheel.request_record_from_headers(url=url, status=200, headers=[("Content-Type", "application/json"), ("Content-Encoding", "identity"), ("Content-Length", "2")], body=b"{}", retrieved_at=NOW, kind="json")


def test_provider_projection_round_trip_and_raw_binding():
    filename, raw_wheel = _wheel()
    raw = _provider_raw("Demo", {"1.0": [_provider_file(filename, raw_wheel)]})
    sidecar = wheel.normalize_provider_response(raw, _request("demo", raw), requested_name="demo")
    wheel.validate_provider_sidecar(sidecar, raw_body=raw)
    assert sidecar["normalized_name"] == "demo"


def test_provider_raw_duplicate_json_key_is_rejected():
    raw = b'{"info":{"name":"demo","name":"evil"},"releases":{}}'
    with pytest.raises(wheel.ContractError, match="duplicate JSON"):
        wheel.normalize_provider_response(raw, _request("demo", raw), requested_name="demo")


@pytest.mark.parametrize("attack", ["last_modified", "requires_python", "filename", "url_port"])
def test_provider_sidecar_fields_are_normalized_without_raw_body(attack):
    filename, raw_wheel = _wheel()
    raw = _provider_raw("demo", {"1.0": [_provider_file(filename, raw_wheel)]})
    sidecar = wheel.normalize_provider_response(raw, _request("demo", raw), requested_name="demo")
    if attack == "last_modified":
        sidecar["request"]["Last_Modified"] = "Mon, 09 Aug 2026 12:00:00 GMT"
    elif attack == "requires_python":
        sidecar["releases"][0]["files"][0]["requires_python"] = " >=3.13"
    elif attack == "filename":
        sidecar["releases"][0]["files"][0]["filename"] = "d\u00e9mo.whl"
    else:
        sidecar["releases"][0]["files"][0]["URL"] = "https://files.pythonhosted.org:443/demo.whl"
    with pytest.raises(wheel.ContractError):
        wheel.validate_provider_sidecar(sidecar)


@pytest.mark.parametrize(("field", "value"), [
    ("size", True), ("filename", " bad.whl"), ("URL", "https://files.pythonhosted.org:443/bad.whl"),
    ("packagetype", "egg"), ("python_version", " py3"), ("requires_python", " >=3.13"),
    ("yanked", 0), ("sha256", "BAD"), ("upload_time_iso_8601", "2026-08-10T00:00:00Z"),
])
def test_exported_provider_file_validator_rejects_every_malformed_field(field, value):
    filename, raw = _wheel()
    record = wheel._provider_file(_provider_file(filename, raw))
    record[field] = value
    with pytest.raises(wheel.ContractError):
        wheel.validate_provider_file_record(record)


@pytest.mark.parametrize("filename", [
    ".", "..", "C:demo.whl", "C:\\demo.whl", "\\\\host\\share\\demo.whl",
    "demo%2fescape.whl", "demo%5cescape.whl", "demo/../escape.whl",
])
def test_provider_filename_rejects_platform_and_encoded_aliases(filename):
    _, raw = _wheel()
    record = wheel._provider_file(_provider_file("demo.whl", raw))
    record["filename"] = filename
    record["URL"] = f"https://files.pythonhosted.org/{filename}"
    with pytest.raises(wheel.ContractError, match="filename"):
        wheel.validate_provider_file_record(record)


def test_provider_filename_must_equal_literal_url_basename():
    filename, raw = _wheel()
    record = wheel._provider_file(_provider_file(filename, raw))
    record["URL"] = "https://files.pythonhosted.org/other.whl"
    with pytest.raises(wheel.ContractError, match="basename"):
        wheel.validate_provider_file_record(record)


def test_last_modified_accepts_only_calendar_correct_imf_fixdate():
    body = b"{}"
    record = _request("demo", body)
    record["Last_Modified"] = "Sun, 09 Aug 2026 12:00:00 GMT"
    wheel.validate_request_record(record, body, expected_url=record["URL"], kind="json")
    record["Last_Modified"] = "Mon, 09 Aug 2026 12:00:00 GMT"
    with pytest.raises(wheel.ContractError, match="IMF-fixdate"):
        wheel.validate_request_record(record, body, expected_url=record["URL"], kind="json")


@pytest.mark.parametrize("attack", ["name", "duplicate_version", "duplicate_filename", "yanked_type", "timestamp", "url", "sidecar_forgery"])
def test_provider_projection_attacks(attack):
    filename, raw_wheel = _wheel()
    files = [_provider_file(filename, raw_wheel)]
    releases = {"1.0": files}
    name = "demo"
    if attack == "name":
        name = "dependency-confusion"
    elif attack == "duplicate_version":
        releases["1.0.0"] = files
    elif attack == "duplicate_filename":
        releases["1.0"] = files + [{**files[0], "url": "https://files.pythonhosted.org/other"}]
    elif attack == "yanked_type":
        releases["1.0"][0]["yanked"] = 1
    elif attack == "timestamp":
        releases["1.0"][0]["upload_time_iso_8601"] = "2026-08-09T12:00:00Z"
    elif attack == "url":
        releases["1.0"][0]["url"] = "https://files.pythonhosted.org/x#fragment"
    raw = _provider_raw(name, releases)
    if attack != "sidecar_forgery":
        with pytest.raises(wheel.ContractError):
            wheel.normalize_provider_response(raw, _request("demo", raw), requested_name="demo")
    else:
        sidecar = wheel.normalize_provider_response(raw, _request("demo", raw), requested_name="demo")
        sidecar["releases"][0]["files"][0]["size"] += 1
        with pytest.raises(wheel.ContractError, match="projection"):
            wheel.validate_provider_sidecar(sidecar, raw_body=raw)


def test_broker_protocol_success_and_egress_revocation():
    protocol = wheel.BrokerProtocol("run-1", parent_pid=42, max_duration_ns=100)
    request = _broker_request()
    protocol.request(request)
    assert protocol.response(_broker_record(request), now_monotonic_ns=150, peer_pid=42, peer_credentials_ok=True) == "8.8.8.8"
    protocol.enable_egress("8.8.8.8")
    protocol.revoke_egress()
    protocol.close({"run_id": "run-1", "sequence": 2, "request_nonce": "CLOSE", "hostname": "CLOSE"})
    assert protocol.closed


def test_peer_address_must_equal_broker_selection():
    wheel.validate_peer_address("8.8.8.8", "8.8.8.8")
    with pytest.raises(wheel.ContractError, match="peer address"):
        wheel.validate_peer_address("8.8.8.8", "1.1.1.1")


@pytest.mark.parametrize("field", ["request_sequence", "direct_request_sequence", "record_sequence", "created", "expires", "now", "duration", "parent_pid", "peer_pid", "close_sequence"])
def test_broker_rejects_bool_for_every_integer_surface(field):
    request = _broker_request()
    record = _broker_record(request)
    if field == "request_sequence":
        request["sequence"] = True
        with pytest.raises(wheel.ContractError):
            wheel.BrokerProtocol("run-1", 42, 100).request(request)
        return
    if field == "direct_request_sequence":
        request["sequence"] = True
        with pytest.raises(wheel.ContractError):
            wheel.validate_broker_record(record, request, now_monotonic_ns=150, max_duration_ns=100)
        return
    if field == "record_sequence": record["sequence"] = True
    elif field == "created": record["created_monotonic_ns"] = True
    elif field == "expires": record["expires_monotonic_ns"] = True
    if field in {"record_sequence", "created", "expires"}:
        record["record_sha256"] = wheel.broker_record_hash(record)
        with pytest.raises(wheel.ContractError):
            wheel.validate_broker_record(record, request, now_monotonic_ns=150, max_duration_ns=100)
        return
    if field in {"now", "duration"}:
        with pytest.raises(wheel.ContractError):
            wheel.validate_broker_record(record, request, now_monotonic_ns=True if field == "now" else 150, max_duration_ns=True if field == "duration" else 100)
        return
    protocol = wheel.BrokerProtocol("run-1", True if field == "parent_pid" else 42, 100)
    if field == "parent_pid":
        with pytest.raises(wheel.ContractError): protocol.request(request)
        return
    protocol.request(request)
    if field == "peer_pid":
        with pytest.raises(wheel.ContractError): protocol.response(record, now_monotonic_ns=150, peer_pid=True, peer_credentials_ok=True)
        return
    protocol.response(record, now_monotonic_ns=150, peer_pid=42, peer_credentials_ok=True)
    with pytest.raises(wheel.ContractError):
        protocol.close({"run_id": "run-1", "sequence": True, "request_nonce": "CLOSE", "hostname": "CLOSE"})


@pytest.mark.parametrize("attack", ["sequence", "nonce_reuse", "pid", "credentials", "expired", "private", "hash", "peer_selection", "no_revoke"])
def test_broker_protocol_attacks(attack):
    protocol = wheel.BrokerProtocol("run-1", parent_pid=42, max_duration_ns=100)
    request = _broker_request(sequence=2 if attack == "sequence" else 1)
    if attack == "sequence":
        with pytest.raises(wheel.ContractError):
            protocol.request(request)
        return
    protocol.request(request)
    record = _broker_record(request)
    now, pid, credentials = 150, 42, True
    if attack == "expired":
        now = 200
    elif attack == "private":
        record = _broker_record(request, addresses=["127.0.0.1"], selected="127.0.0.1")
    elif attack == "hash":
        record["record_sha256"] = "0" * 64
    elif attack == "peer_selection":
        record["selected_address"] = "1.1.1.1"; record["record_sha256"] = wheel.broker_record_hash(record)
    elif attack == "pid":
        pid = 43
    elif attack == "credentials":
        credentials = False
    if attack in {"expired", "private", "hash", "peer_selection", "pid", "credentials"}:
        with pytest.raises(wheel.ContractError):
            protocol.response(record, now_monotonic_ns=now, peer_pid=pid, peer_credentials_ok=credentials)
        return
    protocol.response(record, now_monotonic_ns=now, peer_pid=pid, peer_credentials_ok=credentials)
    if attack == "nonce_reuse":
        with pytest.raises(wheel.ContractError, match="nonce replay"):
            protocol.request(_broker_request(sequence=2, nonce=request["request_nonce"]))
    else:
        protocol.enable_egress("8.8.8.8")
        with pytest.raises(wheel.ContractError, match="close state"):
            protocol.close({"run_id": "run-1", "sequence": 2, "request_nonce": "CLOSE", "hostname": "CLOSE"})


def test_wheel_inspection_accepts_exact_archive():
    filename, raw = _wheel(requirements=("dep>=1; python_version >= '3.13'",))
    result = wheel.inspect_wheel(filename, raw, expected_name="demo", expected_version="1.0", ordered_tags=[TAG])
    assert result["requires_dist"] == ["dep>=1; python_version >= '3.13'"]


def test_downloaded_wheel_binds_request_provider_hash_size_and_url():
    filename, raw = _wheel()
    provider = _provider_file(filename, raw)
    request = wheel.request_record_from_headers(
        url=provider["url"], status=200,
        headers=[("Content-Type", "application/zip"), ("Content-Encoding", "identity"), ("Content-Length", str(len(raw)))],
        body=raw, retrieved_at=NOW, kind="wheel",
    )
    projected = wheel._provider_file(provider)
    wheel.validate_downloaded_wheel(projected, request, raw)
    provider_body = _provider_raw("demo", {"1.0": [provider]})
    sidecar = wheel.normalize_provider_response(provider_body, _request("demo", provider_body), requested_name="demo")
    assert wheel.validate_wheel_acquisition(sidecar, version="1.0", filename=filename, request=request, wheel_bytes=raw)["filename"] == filename
    forged = dict(projected); forged["sha256"] = "0" * 64
    with pytest.raises(wheel.ContractError, match="provenance"):
        wheel.validate_downloaded_wheel(forged, request, raw)


def _rewrite_wheel(raw, transform):
    source = zipfile.ZipFile(io.BytesIO(raw), "r")
    members = [(info.filename, source.read(info)) for info in source.infolist()]
    source.close()
    members = transform(members)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in members:
            archive.writestr(name, data)
    return stream.getvalue()


@pytest.mark.parametrize("attack", ["metadata_name", "wheel_tag", "record_hash", "record_missing", "path", "casefold", "encrypted", "local_header", "member_limit", "size_limit", "ratio"])
def test_wheel_inspection_attacks(attack):
    filename, raw = _wheel()
    kwargs = {}
    if attack == "metadata_name":
        raw = _rewrite_wheel(raw, lambda members: [(name, data.replace(b"Name: demo", b"Name: evil") if name.endswith("METADATA") else data) for name, data in members])
    elif attack == "wheel_tag":
        raw = _rewrite_wheel(raw, lambda members: [(name, data.replace(TAG.encode(), b"py3-none-any") if name.endswith("WHEEL") else data) for name, data in members])
    elif attack == "record_hash":
        raw = _rewrite_wheel(raw, lambda members: [(name, data.replace(b"sha256=", b"sha256=A", 1) if name.endswith("RECORD") else data) for name, data in members])
    elif attack == "record_missing":
        raw = _rewrite_wheel(raw, lambda members: [(name, data) for name, data in members if not name.endswith("__init__.py")])
    elif attack == "path":
        raw = _rewrite_wheel(raw, lambda members: members + [("../escape", b"x")])
    elif attack == "casefold":
        raw = _rewrite_wheel(raw, lambda members: members + [("DEMO/__INIT__.PY", b"x")])
    elif attack == "encrypted":
        raw = bytearray(raw); raw[6:8] = struct.pack("<H", struct.unpack("<H", raw[6:8])[0] | 1); raw = bytes(raw)
    elif attack == "local_header":
        raw = bytearray(raw); raw[8:10] = struct.pack("<H", 8); raw = bytes(raw)
    elif attack == "member_limit":
        kwargs["member_limit"] = 2
    elif attack == "size_limit":
        kwargs["member_bytes_limit"] = 1
    else:
        _, raw = _wheel(compression=zipfile.ZIP_DEFLATED)
        kwargs["ratio_each"] = 1
    with pytest.raises(wheel.ContractError):
        wheel.inspect_wheel(filename, raw, expected_name="demo", expected_version="1.0", ordered_tags=[TAG], **kwargs)


@pytest.mark.parametrize("attack", ["duplicate_requires_python", "invalid_requires_python", "invalid_requires_dist", "metadata_defect", "record_csv"])
def test_wheel_metadata_and_record_parser_defects_fail_closed(attack):
    filename, raw = _wheel()
    if attack == "duplicate_requires_python":
        raw = _rewrite_wheel(raw, lambda members: [(name, data + b"Requires-Python: >=3.13\n" if name.endswith("METADATA") else data) for name, data in members])
    elif attack == "invalid_requires_python":
        raw = _rewrite_wheel(raw, lambda members: [(name, data.replace(b"Requires-Python: >=3.13", b"Requires-Python: =>3.13") if name.endswith("METADATA") else data) for name, data in members])
    elif attack == "invalid_requires_dist":
        raw = _rewrite_wheel(raw, lambda members: [(name, data + b"Requires-Dist: not a requirement @@@\n" if name.endswith("METADATA") else data) for name, data in members])
    elif attack == "metadata_defect":
        raw = _rewrite_wheel(raw, lambda members: [(name, b"Broken header\n" + data if name.endswith("METADATA") else data) for name, data in members])
    else:
        raw = _rewrite_wheel(raw, lambda members: [(name, b'"unterminated\n' if name.endswith("RECORD") else data) for name, data in members])
    with pytest.raises(wheel.ContractError):
        wheel.inspect_wheel(filename, raw, expected_name="demo", expected_version="1.0", ordered_tags=[TAG])


def test_resolver_backtracks_and_evaluates_markers():
    a2_name, a2 = _wheel("alpha", "2.0", ("beta>=2", "ignored; python_version < '3'"))
    a1_name, a1 = _wheel("alpha", "1.0", ("beta<2",))
    b2_name, b2 = _wheel("beta", "2.0")
    b1_name, b1 = _wheel("beta", "1.0")
    a_sidecar, a_wheels = _sidecar("alpha", [("2.0", a2, ()), ("1.0", a1, ())])
    b_sidecar, b_wheels = _sidecar("beta", [("2.0", b2, ()), ("1.0", b1, ())])
    resolved = wheel.deterministic_resolve(
        {"alpha": "1.0", "beta": "1.0"}, {"alpha": a_sidecar, "beta": b_sidecar},
        {**a_wheels, **b_wheels}, ordered_tags=[TAG], target_environment=TARGET,
    )
    assert [(item["normalized_name"], item["version"]) for item in resolved] == [("alpha", "1.0"), ("beta", "1.0")]


def test_resolver_performs_deterministic_transitive_backtracking():
    specifications = {
        "alpha": [("1.0", ("beta>=1", "gamma==1"))],
        "beta": [("2.0", ("delta==2",)), ("1.0", ("delta==1",))],
        "gamma": [("1.0", ("delta==1",))],
        "delta": [("2.0", ()), ("1.0", ())],
    }
    sidecars = {}; wheel_bytes = {}
    for name, releases in specifications.items():
        prepared = []
        for version, requirements in releases:
            _, raw = _wheel(name, version, requirements)
            prepared.append((version, raw, requirements))
        sidecars[name], raws = _sidecar(name, prepared)
        wheel_bytes.update(raws)
    resolved = wheel.deterministic_resolve(
        {"alpha": "1.0"}, sidecars, wheel_bytes,
        ordered_tags=[TAG], target_environment=TARGET,
    )
    assert {item["normalized_name"]: item["version"] for item in resolved} == {
        "alpha": "1.0", "beta": "1.0", "gamma": "1.0", "delta": "1.0",
    }


def test_resolver_excludes_transitive_prerelease_but_allows_exact_direct_prerelease():
    alpha_name, alpha_raw = _wheel("alpha", "1.0", ("beta>=1",))
    beta_name, beta_raw = _wheel("beta", "2.0rc1")
    alpha_sidecar, alpha_wheels = _sidecar("alpha", [("1.0", alpha_raw, ())])
    beta_sidecar, beta_wheels = _sidecar("beta", [("2.0rc1", beta_raw, ())])
    with pytest.raises(wheel.ResolutionError):
        wheel.deterministic_resolve({"alpha": "1.0"}, {"alpha": alpha_sidecar, "beta": beta_sidecar}, {**alpha_wheels, **beta_wheels}, ordered_tags=[TAG], target_environment=TARGET)
    direct = wheel.deterministic_resolve({"beta": "2.0rc1"}, {"beta": beta_sidecar}, beta_wheels, ordered_tags=[TAG], target_environment=TARGET)
    assert direct[0]["version"] == "2.0rc1"


def test_resolver_rejects_provider_metadata_requires_python_divergence():
    filename, raw = _wheel("alpha", "1.0")
    provider_raw = _provider_raw("alpha", {"1.0": [_provider_file(filename, raw, requires_python=">=3.12")]})
    sidecar = wheel.normalize_provider_response(provider_raw, _request("alpha", provider_raw), requested_name="alpha")
    with pytest.raises(wheel.ContractError, match="Requires-Python"):
        wheel.deterministic_resolve({"alpha": "1.0"}, {"alpha": sidecar}, {filename: raw}, ordered_tags=[TAG], target_environment=TARGET)


def test_resolver_propagates_limit_error_from_wheel_inspection():
    filename, raw = _wheel("alpha", "1.0")
    raw = _rewrite_wheel(
        raw,
        lambda members: members + [(f"alpha/overflow_{index}.py", b"") for index in range(4096)],
    )
    provider_raw = _provider_raw("alpha", {"1.0": [_provider_file(filename, raw)]})
    sidecar = wheel.normalize_provider_response(provider_raw, _request("alpha", provider_raw), requested_name="alpha")
    with pytest.raises(wheel.LimitError, match="wheel member count exceeded"):
        wheel.deterministic_resolve({"alpha": "1.0"}, {"alpha": sidecar}, {filename: raw}, ordered_tags=[TAG], target_environment=TARGET)


def test_resolver_propagates_malformed_record_instead_of_skipping_release():
    filename, raw = _wheel("alpha", "1.0")
    malformed = _rewrite_wheel(raw, lambda members: [(name, data.replace(b"sha256=", b"sha256=A", 1) if name.endswith("RECORD") else data) for name, data in members])
    provider_raw = _provider_raw("alpha", {"1.0": [_provider_file(filename, malformed)]})
    sidecar = wheel.normalize_provider_response(provider_raw, _request("alpha", provider_raw), requested_name="alpha")
    with pytest.raises(wheel.ContractError, match="RECORD"):
        wheel.deterministic_resolve({"alpha": "1.0"}, {"alpha": sidecar}, {filename: malformed}, ordered_tags=[TAG], target_environment=TARGET)


def test_resolver_skips_only_explicit_wheel_compatibility():
    filename, raw = _wheel("alpha", "1.0", tag="py3-none-any")
    provider_raw = _provider_raw("alpha", {"1.0": [_provider_file(filename, raw)]})
    sidecar = wheel.normalize_provider_response(provider_raw, _request("alpha", provider_raw), requested_name="alpha")
    with pytest.raises(wheel.ResolutionError, match="exhausted"):
        wheel.deterministic_resolve({"alpha": "1.0"}, {"alpha": sidecar}, {filename: raw}, ordered_tags=[TAG], target_environment=TARGET)


@pytest.mark.parametrize("attack", ["conflict", "sdist", "yanked", "requires_python", "hash", "normalization", "state_limit", "edge_limit"])
def test_resolver_attacks(attack):
    filename, raw = _wheel("alpha", "1.0", ("beta>=2",) if attack in {"conflict", "edge_limit"} else ())
    alpha_raw = _provider_raw("alpha", {"1.0": [_provider_file(filename, raw)]})
    alpha = wheel.normalize_provider_response(alpha_raw, _request("alpha", alpha_raw), requested_name="alpha")
    wheels = {filename: raw}; sidecars = {"alpha": alpha}; pins = {"alpha": "1.0"}; kwargs = {}
    if attack in {"conflict", "edge_limit"}:
        bname, braw = _wheel("beta", "1.0")
        provider = _provider_file(bname, braw)
        beta_raw = _provider_raw("beta", {"1.0": [provider]})
        sidecars["beta"] = wheel.normalize_provider_response(beta_raw, _request("beta", beta_raw), requested_name="beta")
        wheels[bname] = braw; pins["beta"] = "1.0"
        if attack == "edge_limit":
            kwargs["edge_limit"] = 0
    elif attack in {"sdist", "yanked", "requires_python"}:
        file_record = _provider_file(filename, raw, packagetype="sdist" if attack == "sdist" else "bdist_wheel", yanked=attack == "yanked", requires_python=">=4" if attack == "requires_python" else ">=3.13")
        provider_raw = _provider_raw("alpha", {"1.0": [file_record]})
        sidecars["alpha"] = wheel.normalize_provider_response(provider_raw, _request("alpha", provider_raw), requested_name="alpha")
    elif attack == "hash":
        wheels[filename] = raw + b"x"
    elif attack == "normalization":
        sidecars["Alpha"] = alpha
    else:
        kwargs["state_limit"] = 0
    with pytest.raises(wheel.ContractError):
        wheel.deterministic_resolve(pins, sidecars, wheels, ordered_tags=[TAG], target_environment=TARGET, **kwargs)


def test_manifest_and_completed_receipt_round_trip():
    manifest, archived, tags, resolution = _manifest_bundle(); raw = wheel.canonical_bytes(manifest)
    wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)
    wheel.validate_receipt(_completed_receipt(manifest), manifest_bytes=raw, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_completed_result_authority_does_not_claim_future_run_authority():
    completed = wheel.authority(completed=True)
    assert completed["acquisition_completed"] is True
    assert completed["one_bounded_PyPI_acquisition"] is False
    assert all(value is False for key, value in completed.items() if key != "acquisition_completed")
    completed["one_bounded_PyPI_acquisition"] = True
    with pytest.raises(wheel.ContractError, match="authority relation"):
        wheel.validate_authority(completed, completed=True)


@pytest.mark.parametrize("attack", [
    "missing_wheel", "extra_wheel", "extra_sidecar", "provider_hash", "raw_count",
    "raw_tree", "selected_version", "selected_tag", "selected_size", "multiply_referenced_wheel",
])
def test_manifest_reconstructs_complete_mutual_archive_relations(attack):
    manifest, archived, tags, resolution = _manifest_bundle()
    archived = dict(archived)
    distribution = manifest["distributions"][0]
    wheel_path = next(path for path in archived if path.startswith("wheels/"))
    sidecar_path = "provider/normalized/demo.json"
    if attack == "missing_wheel":
        del archived[wheel_path]
    elif attack == "extra_wheel":
        archived["wheels/unreferenced.whl"] = archived[wheel_path]
        _sync_manifest_file_records(manifest, archived)
    elif attack == "extra_sidecar":
        archived["provider/normalized/unreferenced.json"] = archived[sidecar_path]
        _sync_manifest_file_records(manifest, archived)
    elif attack == "provider_hash":
        distribution["provider_record_sha256"] = "0" * 64
    elif attack == "raw_count":
        manifest["provider"]["raw_record_count"] += 1
    elif attack == "raw_tree":
        manifest["provider"]["raw_records_tree_hash"] = "0" * 64
    elif attack == "selected_version":
        distribution["version"] = "2.0"
    elif attack == "selected_tag":
        distribution["selected_tag"] = "py3-none-any"
    elif attack == "selected_size":
        distribution["selected_wheel_size"] += 1
    else:
        second = deepcopy(distribution)
        second["normalized_name"] = "other"
        manifest["distributions"].append(second)
    with pytest.raises(wheel.ContractError):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_manifest_rejects_raw_provider_bytes_not_matching_normalized_sidecar():
    manifest, archived, tags, resolution = _manifest_bundle()
    archived = dict(archived)
    raw_path = "provider/raw/demo.json"
    forged = json.loads(archived[raw_path])
    forged["releases"] = {}
    archived[raw_path] = wheel.canonical_bytes(forged)
    sidecar = json.loads(archived["provider/normalized/demo.json"])
    sidecar["request"]["content_length"] = len(archived[raw_path])
    sidecar["request"]["raw_size"] = len(archived[raw_path])
    sidecar["request"]["raw_sha256"] = wheel.sha256_bytes(archived[raw_path])
    archived["provider/normalized/demo.json"] = wheel.canonical_bytes(sidecar)
    manifest["distributions"][0]["provider_record_sha256"] = wheel.sha256_bytes(archived["provider/normalized/demo.json"])
    _sync_manifest_file_records(manifest, archived)
    with pytest.raises(wheel.ContractError, match="projection"):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_manifest_rejects_forged_active_requirement_after_resolver_replay():
    manifest, archived, tags, resolution = _manifest_bundle()
    manifest["distributions"][0]["active_requirements"] = ["forged>=1"]
    with pytest.raises(wheel.ContractError, match="resolution fixed point"):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_manifest_rejects_omitted_transitive_selected_distribution():
    manifest, archived, tags, resolution = _manifest_bundle()
    filename, raw = _wheel("demo", "1.0", ("dependency>=1",))
    provider_raw = _provider_raw("demo", {"1.0": [_provider_file(filename, raw)]})
    sidecar = wheel.normalize_provider_response(provider_raw, _request("demo", provider_raw), requested_name="demo")
    archived = {
        "provider/normalized/demo.json": wheel.canonical_bytes(sidecar),
        "provider/raw/demo.json": provider_raw,
        f"wheels/{filename}": raw,
    }
    distribution = manifest["distributions"][0]
    distribution.update({
        "selected_wheel_filename": filename, "selected_wheel_sha256": wheel.sha256_bytes(raw),
        "selected_wheel_size": len(raw), "provider_record_sha256": wheel.sha256_bytes(wheel.canonical_bytes(sidecar)),
    })
    _sync_manifest_file_records(manifest, archived)
    with pytest.raises(wheel.ResolutionError, match="exhausted"):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_manifest_rejects_hash_bound_resolver_input_drift():
    manifest, archived, tags, resolution = _manifest_bundle()
    lock = wheel.canonical_object(resolution["requirements_lock_bytes"])
    lock["direct_roots"] = ["demo==2.0"]
    resolution["requirements_lock_bytes"] = wheel.canonical_bytes(lock)
    with pytest.raises(wheel.ContractError, match="requirements lock binding"):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_resolution_input_hash_cannot_alias_run_proposal_hash():
    manifest, archived, tags, resolution = _manifest_bundle()
    manifest["bindings"]["run_proposal_sha256"] = manifest["bindings"]["resolution_inputs_sha256"]
    with pytest.raises(wheel.ContractError, match="proposal"):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


@pytest.mark.parametrize("attack", ["omit", "substitute"])
def test_run_proposal_requires_exact_resolution_input_binding(attack):
    manifest, archived, tags, resolution = _manifest_bundle()
    proposal = wheel.canonical_object(resolution["run_proposal_bytes"])
    if attack == "omit":
        del proposal["bindings"]["resolution_inputs_sha256"]
    else:
        proposal["bindings"]["resolution_inputs_sha256"] = "8" * 64
    resolution["run_proposal_bytes"] = wheel.canonical_bytes(proposal)
    manifest["bindings"]["run_proposal_sha256"] = wheel.sha256_bytes(resolution["run_proposal_bytes"])
    acceptance = wheel.canonical_object(resolution["owner_run_acceptance_bytes"])
    acceptance["accepted_run_proposal_sha256"] = manifest["bindings"]["run_proposal_sha256"]
    resolution["owner_run_acceptance_bytes"] = wheel.canonical_bytes(acceptance)
    manifest["bindings"]["owner_run_acceptance_sha256"] = wheel.sha256_bytes(resolution["owner_run_acceptance_bytes"])
    with pytest.raises(wheel.ContractError, match="proposal"):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


@pytest.mark.parametrize("direct_roots", [
    ["demo>=1.0"], ["demo==1.0;python_version>='3.13'"], ["demo[extra]==1.0"],
    ["demo @ https://example.test/demo.whl"], [" Demo==1.0"], ["Demo==1.0"],
    ["demo==1.0", "demo==1.0"], ["demo==2.0"], ["other==1.0"],
])
def test_resolution_direct_roots_are_exact_and_bijective(direct_roots):
    manifest, archived, tags, resolution = _manifest_bundle()
    lock = wheel.canonical_object(resolution["requirements_lock_bytes"])
    lock["direct_roots"] = direct_roots
    resolution["requirements_lock_bytes"] = wheel.canonical_bytes(lock)
    inputs = wheel.canonical_object(resolution["resolution_inputs_bytes"])
    inputs["direct_requirements"] = direct_roots
    inputs["requirements_lock_sha256"] = wheel.sha256_bytes(resolution["requirements_lock_bytes"])
    resolution["resolution_inputs_bytes"] = wheel.canonical_bytes(inputs)
    resolution["dependency_contract"]["requirements_lock"].update({
        "sha256": inputs["requirements_lock_sha256"], "direct_roots": direct_roots,
    })
    _rebind_resolution_evidence(manifest, resolution)
    with pytest.raises(wheel.ContractError):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


@pytest.mark.parametrize("attack", ["target", "tag", "lock_relation"])
def test_resolution_target_tag_and_lock_relations_are_hash_bound(attack):
    manifest, archived, tags, resolution = _manifest_bundle()
    inputs = wheel.canonical_object(resolution["resolution_inputs_bytes"])
    if attack == "target":
        inputs["target_environment"]["platform_machine"] = "x86_64"
    elif attack == "tag":
        inputs["ordered_tags"] = ["py3-none-any"]
        inputs["ordered_tags_sha256"] = wheel.sha256_bytes(wheel.canonical_bytes(inputs["ordered_tags"]))
    else:
        resolution["dependency_contract"]["requirements_lock"]["sha256"] = "9" * 64
    resolution["resolution_inputs_bytes"] = wheel.canonical_bytes(inputs)
    _rebind_resolution_evidence(manifest, resolution)
    with pytest.raises(wheel.ContractError):
        wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


@pytest.mark.parametrize("attack", ["binding", "tree", "self", "reorder", "bool_count", "receipt_binding", "failed_cross", "authority"])
def test_manifest_receipt_attacks(attack):
    manifest, archived, tags, resolution = _manifest_bundle(); receipt = _completed_receipt(manifest)
    if attack == "binding":
        del manifest["bindings"]["tests_sha256"]
    elif attack == "tree":
        manifest["tree_hash"] = "0" * 64
    elif attack == "self":
        manifest["files"].append({"path": "manifest.json", "sha256": HASH, "size": 1, "mode": "0600"})
    elif attack == "reorder":
        manifest["files"].reverse()
    elif attack == "bool_count":
        receipt["distribution_count"] = True
    elif attack == "receipt_binding":
        receipt["bindings"]["tests_sha256"] = "f" * 64
    elif attack == "failed_cross":
        receipt.update({"terminal_status": "FAILED_TERMINAL", "failure_class": "LIMIT_FAILURE", "distribution_count": 0, "wheel_count": 0, "total_bytes": 0, "authority": wheel.authority(completed=False)})
    else:
        receipt["authority"]["network_reuse"] = True
    with pytest.raises(wheel.ContractError):
        if attack in {"binding", "tree", "self", "reorder"}:
            wheel.validate_manifest(manifest, archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)
        else:
            wheel.validate_receipt(receipt, manifest_bytes=wheel.canonical_bytes(manifest), archived_files=archived, ordered_tags=tags, resolution_evidence=resolution)


def test_failed_receipt_exact_relations():
    manifest, _, _, _ = _manifest_bundle()
    receipt = _completed_receipt(manifest)
    receipt.update({
        "terminal_status": "FAILED_TERMINAL", "inventory_manifest_sha256": None,
        "inventory_tree_hash": None, "distribution_count": 0, "wheel_count": 0,
        "total_bytes": 0, "failure_class": "NETWORK_POLICY_FAILURE",
        "authority": wheel.authority(completed=False),
    })
    wheel.validate_receipt(receipt, manifest_bytes=None)


def _dependency_bundle():
    packaging_modules = (
        "__init__", "_elffile", "_manylinux", "_musllinux", "_parser", "_structures",
        "_tokenizer", "markers", "requirements", "specifiers", "tags", "utils", "version",
    )
    project_paths = (
        "services/api/app/__init__.py",
        "services/api/app/fund_policy/__init__.py",
        "services/api/app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py",
        "services/api/scripts/__init__.py",
        "services/api/scripts/acquire_authenticated_fund_wheel_inventory_v1.py",
        "services/api/tests/__init__.py",
        "services/api/tests/test_authenticated_wheel_inventory_acquisition_v1.py",
    )
    stdlib_modules = (
        "ast", "base64", "csv", "dataclasses", "email", "email.parser", "email.policy",
        "email.utils", "hashlib", "io", "ipaddress", "json", "posixpath", "re",
        "struct", "typing", "urllib", "urllib.parse", "zipfile",
    )
    main_source = ("\n".join(
        [f"import {name}" for name in stdlib_modules]
        + [f"import packaging.{name}" for name in ("requirements", "specifiers", "utils", "version")]
    ) + "\n").encode()
    sources = {path: b"\n" for path in project_paths}
    sources["services/api/app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py"] = main_source
    packaging_sources = {
        "__init__": b"\n",
        "requirements": b"import packaging._parser\nimport packaging._tokenizer\nimport packaging.markers\n",
        "utils": b"import packaging.tags\nimport packaging.version\n",
        "tags": b"import packaging._manylinux\nimport packaging._musllinux\nimport packaging._elffile\n",
        "version": b"import packaging._structures\n",
    }
    def packaging_path(name):
        return "site/packaging/__init__.py" if name == "__init__" else f"site/packaging/{name}.py"

    def stdlib_path(name):
        if name in {"email", "urllib"}:
            return f"stdlib/{name}/__init__.py"
        return f"stdlib/{name.replace('.', '/')}.py"

    for name in packaging_modules:
        sources[packaging_path(name)] = packaging_sources.get(name, b"\n")
    for name in stdlib_modules:
        sources[stdlib_path(name)] = b"Literal = object()\n" if name == "typing" else b"\n"
    files = [
        {"path": packaging_path(name), "sha256": wheel.sha256_bytes(sources[packaging_path(name)]), "size": len(sources[packaging_path(name)]), "mode": "0644"}
        for name in packaging_modules
    ]
    files.sort(key=lambda item: item["path"])
    locked = {"version": "25.0", "selected_wheel_filename": "packaging-25.0-py3-none-any.whl", "selected_wheel_sha256": "2" * 64}
    contract = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_acquisition_dependency_contract",
        "entrypoint": "services/api/scripts/acquire_authenticated_fund_wheel_inventory_v1.py",
        "project_files": {path: wheel.sha256_bytes(sources[path]) for path in project_paths},
        "requirements_lock": {"path": "services/api/requirements-acquisition.lock", "sha256": "4" * 64, "direct_roots": ["packaging==25.0"], "distributions": {"packaging": locked}},
        "interpreter_runtime": {"implementation": "CPython", "version": "3.13.12", "executable_path": "usr/bin/python3", "executable_sha256": "5" * 64, "platform_system": "Darwin", "platform_machine": "arm64", "builtin_modules": ["sys"], "frozen_modules": ["os"]},
        "external_distributions": {"packaging": {**locked, "installed_files": files, "import_origins": {("packaging" if name == "__init__" else f"packaging.{name}"): packaging_path(name) for name in packaging_modules}}},
        "stdlib_files": {
            name: {"path": stdlib_path(name), "sha256": wheel.sha256_bytes(sources[stdlib_path(name)]), "size": len(sources[stdlib_path(name)]), "mode": "0644"}
            for name in stdlib_modules
        },
        "dynamic_entrypoints": [],
        "import_export_inventory": {},
        "authority": {
            "dependency_contract_constructed": True,
            "acquisition_network_or_package_download": False,
            "runtime_build_or_install": False, "database_or_private_value_query": False,
            "economic_value_use": False, "PIT_use": False, "feature_construction": False,
            "calibration": False, "selection": False, "admission": False,
            "allocation": False, "deployment": False, "orders": False, "trades": False,
        },
    }
    origins = {
        **{wheel._project_module_name(path): path for path in project_paths},
        **contract["external_distributions"]["packaging"]["import_origins"],
        **{name: stdlib_path(name) for name in stdlib_modules},
    }
    origins = dict(sorted(origins.items()))
    origin_classes = {
        module: ("PROJECT" if path in project_paths else "EXTERNAL" if path.startswith("site/") else "STDLIB")
        for module, path in origins.items()
    }
    contract["import_export_inventory"] = wheel.derive_import_export_inventory(
        source_bytes=sources, module_origins=origins, origin_classes=origin_classes,
    )
    return contract, sources, origins


def _exact_implementation_dependency_bundle():
    contract, sources, origins = _dependency_bundle()
    implementation_path = Path(wheel.__file__)
    implementation = implementation_path.read_bytes()
    exports = {
        "ast": {
            "AST", "Add", "AnnAssign", "Assign", "AsyncFor", "AsyncFunctionDef",
            "AsyncWith", "Attribute", "AugAssign", "BinOp", "BitOr", "BoolOp",
            "Call", "ClassDef", "Constant", "Del", "Delete", "Dict", "ExceptHandler",
            "For", "FunctionDef", "If", "IfExp", "Import", "ImportFrom", "JoinedStr",
            "Lambda", "List", "Load", "Match", "MatchAs", "MatchStar", "Module",
            "Name", "NamedExpr", "Return", "Set", "Starred", "Store", "Subscript",
            "Try", "TryStar", "Tuple", "TypeAlias", "UAdd", "USub", "UnaryOp",
            "While", "With", "Yield", "YieldFrom", "copy_location", "expr",
            "iter_child_nodes", "iter_fields", "parse", "stmt", "walk",
        },
        "base64": {"urlsafe_b64decode", "urlsafe_b64encode"},
        "csv": {"Error", "reader"},
        "dataclasses": {"dataclass", "field"},
        "email.parser": {"BytesParser"},
        "email.policy": {"compat32"},
        "email.utils": {"format_datetime", "parsedate_to_datetime"},
        "hashlib": {"sha256"},
        "io": {"BytesIO", "StringIO"},
        "ipaddress": {"ip_address"},
        "json": {"JSONDecodeError", "dumps", "loads"},
        "posixpath": {"normpath"},
        "re": {"fullmatch", "sub"},
        "struct": {"unpack"},
        "typing": {"Any", "Mapping", "Sequence"},
        "urllib.parse": {"urlsplit"},
        "zipfile": {"BadZipFile", "ZIP_DEFLATED", "ZIP_STORED", "ZipFile"},
        "packaging.requirements": {"InvalidRequirement", "Requirement"},
        "packaging.specifiers": {"InvalidSpecifier", "SpecifierSet"},
        "packaging.utils": {
            "InvalidWheelFilename", "canonicalize_name", "parse_wheel_filename",
        },
        "packaging.version": {"InvalidVersion", "Version"},
    }
    for module, names in exports.items():
        raw = sources[origins[module]] + "".join(
            f"class {name}:\n    pass\n" for name in sorted(names)
        ).encode()
        if module == "typing":
            raw += b"class Literal:\n    pass\n"
        _replace_authenticated_source_without_inventory(
            contract, sources, origins, module, raw,
        )
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, implementation,
    )
    _refresh_import_export_inventory(contract, sources, origins)
    return contract, sources, origins, implementation


def _refresh_import_export_inventory(contract, sources, origins):
    project_paths = set(contract["project_files"])
    origin_classes = {
        module: ("PROJECT" if path in project_paths else "EXTERNAL" if path.startswith("site/") else "STDLIB")
        for module, path in origins.items()
    }
    contract["import_export_inventory"] = wheel.derive_import_export_inventory(
        source_bytes=sources, module_origins=origins, origin_classes=origin_classes,
    )


def _replace_authenticated_source(contract, sources, origins, module, raw):
    path = origins[module]
    sources[path] = raw
    digest = wheel.sha256_bytes(raw)
    if path in contract["project_files"]:
        contract["project_files"][path] = digest
    elif module in contract["stdlib_files"]:
        contract["stdlib_files"][module].update({"sha256": digest, "size": len(raw)})
    else:
        records = contract["external_distributions"]["packaging"]["installed_files"]
        record = next(item for item in records if item["path"] == path)
        record.update({"sha256": digest, "size": len(raw)})
    _refresh_import_export_inventory(contract, sources, origins)


def _replace_authenticated_source_without_inventory(contract, sources, origins, module, raw):
    path = origins[module]
    sources[path] = raw
    digest = wheel.sha256_bytes(raw)
    if path in contract["project_files"]:
        contract["project_files"][path] = digest
    elif module in contract["stdlib_files"]:
        contract["stdlib_files"][module].update({"sha256": digest, "size": len(raw)})
    else:
        record = next(
            item for item in contract["external_distributions"]["packaging"]["installed_files"]
            if item["path"] == path
        )
        record.update({"sha256": digest, "size": len(raw)})


def _single_module_export_record(source):
    path = "synthetic/module.py"
    inventory = wheel.derive_import_export_inventory(
        source_bytes={path: source}, module_origins={"synthetic": path},
        origin_classes={"synthetic": "PROJECT"},
    )
    return inventory["modules"][0]


@pytest.mark.parametrize("attack", [None, "lock", "origin", "extra", "parser_mutation", "dynamic", "authority"])
def test_dependency_contract_closure(attack):
    contract, sources, origins = _dependency_bundle()
    if attack == "lock":
        contract["external_distributions"]["packaging"]["version"] = "24.0"
    elif attack == "origin":
        contract["external_distributions"]["packaging"]["import_origins"]["packaging"] = "site/evil.py"
    elif attack == "extra":
        contract["external_distributions"]["evil"] = deepcopy(contract["external_distributions"]["packaging"])
    elif attack == "parser_mutation":
        contract["stdlib_files"]["json"]["sha256"] = "bad"
    elif attack == "dynamic":
        contract["dynamic_entrypoints"] = ["evil"]
    elif attack == "authority":
        contract["authority"]["runtime_build_or_install"] = True
    if attack is None:
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)
    else:
        with pytest.raises(wheel.ContractError):
            wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_accepts_exact_implementation_source_baseline():
    contract, sources, origins, implementation = _exact_implementation_dependency_bundle()
    root_path = "services/api/app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py"
    assert sources[root_path] == implementation
    assert contract["project_files"][root_path] == wheel.sha256_bytes(implementation)
    wheel.validate_dependency_contract(
        contract, source_bytes=sources, module_origins=origins,
    )


def test_dependency_contract_uses_lexical_shadowing_for_nested_closure():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"from email import parser as capability\n"
        + b"def outer():\n"
        + b"    capability = 1\n"
        + b"    def inner():\n"
        + b"        return capability\n"
        + b"    return inner()\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, source)
    wheel.validate_dependency_contract(
        contract, source_bytes=sources, module_origins=origins,
    )


def test_dependency_contract_rejects_forbidden_nested_closure_once_lexically():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"from email import parser as capability\n"
        + b"def outer():\n"
        + b"    def inner():\n"
        + b"        return capability\n"
        + b"    return inner()\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, source,
    )
    with pytest.raises(wheel.ContractError, match="callable capability result"):
        wheel.validate_dependency_contract(
            contract, source_bytes=sources, module_origins=origins,
        )


def test_authenticated_source_byte_limit_boundary_and_boundary_plus_one():
    boundary = b"#" + b" " * (wheel.MAX_AUTHENTICATED_SOURCE_BYTES - 1)
    assert isinstance(wheel._parse_source("boundary.py", boundary), ast.Module)
    with pytest.raises(wheel.LimitError, match="source byte limit"):
        wheel._parse_source("over.py", boundary + b" ")


def test_authenticated_aggregate_source_byte_limit_and_order_are_deterministic():
    count = 9
    quotient, remainder = divmod(wheel.MAX_AUTHENTICATED_SOURCE_TOTAL_BYTES, count)
    sizes = [quotient + (index < remainder) for index in range(count)]
    assert max(sizes) <= wheel.MAX_AUTHENTICATED_SOURCE_BYTES
    boundary = {
        f"source_{index}.py": b"#" + b" " * (size - 1)
        for index, size in enumerate(sizes)
    }
    wheel._validate_source_closure_limits(boundary)
    over = dict(boundary)
    over["source_0.py"] += b" "
    messages = []
    for candidate in (over, dict(reversed(list(over.items())))):
        with pytest.raises(wheel.LimitError) as error:
            wheel._validate_source_closure_limits(candidate)
        messages.append(str(error.value))
    assert messages == [
        "authenticated dependency aggregate source byte limit exceeded",
        "authenticated dependency aggregate source byte limit exceeded",
    ]


def test_authenticated_source_ast_node_limit_boundary_and_boundary_plus_one():
    repetitions = (wheel.MAX_AUTHENTICATED_SOURCE_AST_NODES - 1) // 3
    boundary = b"x\n" * repetitions
    assert sum(1 for _ in ast.walk(ast.parse(boundary))) == wheel.MAX_AUTHENTICATED_SOURCE_AST_NODES
    wheel._parse_source("boundary.py", boundary)
    with pytest.raises(wheel.LimitError, match="AST node limit"):
        wheel._parse_source("over.py", boundary + b"x\n")


def test_authenticated_aggregate_ast_node_limit_boundary_and_boundary_plus_one():
    repetitions = (wheel.MAX_AUTHENTICATED_SOURCE_AST_NODES - 1) // 3
    boundary_source = b"x\n" * repetitions
    source_count = (
        wheel.MAX_AUTHENTICATED_SOURCE_TOTAL_AST_NODES
        // wheel.MAX_AUTHENTICATED_SOURCE_AST_NODES
    )
    boundary = {
        f"source_{index}.py": boundary_source for index in range(source_count)
    }
    assert source_count * wheel.MAX_AUTHENTICATED_SOURCE_AST_NODES == (
        wheel.MAX_AUTHENTICATED_SOURCE_TOTAL_AST_NODES
    )
    wheel._validate_source_closure_limits(boundary)
    over = {**boundary, "source_over.py": b"pass\n"}
    with pytest.raises(wheel.LimitError, match="aggregate AST node limit"):
        wheel._validate_source_closure_limits(over)


def test_authenticated_source_ast_depth_limit_boundary_and_boundary_plus_one():
    def nested_not(count):
        return b"value = " + b"not " * count + b"value\n"

    boundary = nested_not(wheel.MAX_AUTHENTICATED_SOURCE_AST_DEPTH - 3)
    tree = ast.parse(boundary)
    stack = [(tree, 0)]
    maximum = 0
    while stack:
        node, depth = stack.pop()
        maximum = max(maximum, depth)
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    assert maximum == wheel.MAX_AUTHENTICATED_SOURCE_AST_DEPTH
    wheel._parse_source("boundary.py", boundary)
    with pytest.raises(wheel.LimitError, match="AST nesting limit"):
        wheel._parse_source("over.py", nested_not(wheel.MAX_AUTHENTICATED_SOURCE_AST_DEPTH - 2))


@pytest.mark.parametrize(
    ("raw", "message"),
    [(b"\xff", "parser defect"), (b"def broken(:\n", "parser defect")],
)
def test_authenticated_source_parse_defects_are_deterministic(raw, message):
    with pytest.raises(wheel.ContractError, match=message):
        wheel._parse_source("defect.py", raw)


@pytest.mark.parametrize("failure", [MemoryError, RecursionError])
def test_authenticated_source_parser_resource_failures_are_limits(monkeypatch, failure):
    def fail_parse(*args, **kwargs):
        raise failure("synthetic")

    monkeypatch.setattr(wheel.ast, "parse", fail_parse)
    with pytest.raises(wheel.LimitError, match="parser resource limit"):
        wheel._parse_source("resource.py", b"pass\n")


@pytest.mark.parametrize("failure", [MemoryError, RecursionError])
def test_authenticated_source_validation_resource_failures_are_limits(monkeypatch, failure):
    def fail_iteration(*args, **kwargs):
        raise failure("synthetic")

    monkeypatch.setattr(wheel.ast, "iter_child_nodes", fail_iteration)
    with pytest.raises(wheel.LimitError, match="validation resource limit"):
        wheel._parse_source("resource.py", b"pass\n")


@pytest.mark.parametrize("failure", [MemoryError, RecursionError])
def test_authenticated_aggregate_validation_resource_failures_are_limits(monkeypatch, failure):
    def fail_walk(*args, **kwargs):
        raise failure("synthetic")

    monkeypatch.setattr(wheel.ast, "walk", fail_walk)
    with pytest.raises(wheel.LimitError, match="aggregate validation resource limit"):
        wheel._validate_source_closure_limits({"resource.py": b"pass\n"})


@pytest.mark.parametrize("attack", ["entrypoint", "project_extra", "stdlib_base64", "stdlib_extra", "packaging_origin", "packaging_origin_file", "authority_key"])
def test_dependency_contract_exact_static_and_external_import_closure(attack):
    contract, sources, origins = _dependency_bundle()
    if attack == "entrypoint":
        del contract["project_files"]["services/api/scripts/acquire_authenticated_fund_wheel_inventory_v1.py"]
    elif attack == "project_extra":
        contract["project_files"]["services/api/app/unauthorized.py"] = "7" * 64
        contract["project_files"] = dict(sorted(contract["project_files"].items()))
    elif attack == "stdlib_base64":
        del contract["stdlib_files"]["base64"]
    elif attack == "stdlib_extra":
        contract["stdlib_files"]["socket"] = {"path": "stdlib/socket.py", "sha256": "7" * 64, "size": 10, "mode": "0644"}
        contract["stdlib_files"] = dict(sorted(contract["stdlib_files"].items()))
    elif attack == "packaging_origin":
        del contract["external_distributions"]["packaging"]["import_origins"]["packaging.tags"]
    elif attack == "packaging_origin_file":
        contract["external_distributions"]["packaging"]["import_origins"]["packaging.tags"] = "site/packaging/missing.py"
    else:
        del contract["authority"]["orders"]
    with pytest.raises(wheel.ContractError):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize(("module", "missing_dependency"), [
    ("zipfile", "zlib"), ("email.parser", "email.feedparser"),
    ("dataclasses", "copy"), ("typing", "collections.abc"),
])
def test_dependency_contract_rejects_missing_recursive_stdlib_origin(module, missing_dependency):
    contract, sources, origins = _dependency_bundle()
    path = origins[module]
    sources[path] = f"import {missing_dependency}\n".encode()
    contract["stdlib_files"][module]["sha256"] = wheel.sha256_bytes(sources[path])
    contract["stdlib_files"][module]["size"] = len(sources[path])
    _refresh_import_export_inventory(contract, sources, origins)
    with pytest.raises(wheel.ContractError, match="unresolved recursive import"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_authenticated_source_substitution_and_extra_origin():
    contract, sources, origins = _dependency_bundle()
    sources[origins["zipfile"]] = b"# substituted\n"
    with pytest.raises(wheel.ContractError, match="source substitution"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)
    contract, sources, origins = _dependency_bundle()
    origins["unreachable.extra"] = origins["zipfile"]
    origins = dict(sorted(origins.items()))
    with pytest.raises(wheel.ContractError, match="origin closure"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize(("runtime_class", "module", "attack"), [
    ("builtin_modules", "_imp", b"import _imp as loader\nvalue = loader.create_dynamic(spec)\n"),
    ("frozen_modules", "os", b"import os as runtime\nstatus = runtime.system(command)\n"),
    ("builtin_modules", "posix", b"import posix as runtime\nstatus = runtime.system(command)\n"),
    ("frozen_modules", "os", b"from os import system as runner\nstatus = runner(command)\n"),
    ("frozen_modules", "os", b"import os as runtime\nholder = [runtime.system]\n"),
    ("frozen_modules", "os", b"import os as runtime\nalias = runtime\nstatus = alias.system(command)\n"),
    ("frozen_modules", "os", b"import os as runtime\ndel runtime\nimport os as runtime\nstatus = runtime.system(command)\n"),
])
def test_dependency_contract_rejects_sourceless_module_capability_attacks(
    runtime_class, module, attack,
):
    contract, sources, origins = _dependency_bundle()
    modules = contract["interpreter_runtime"][runtime_class]
    contract["interpreter_runtime"][runtime_class] = sorted(set(modules) | {module})
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + attack,
    )
    with pytest.raises(wheel.ContractError, match="source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("selector", [
    "create_dynamic", "exec_dynamic", "create_builtin",
])
def test_dependency_contract_rejects_all_dynamic_imp_loader_relations(selector):
    contract, sources, origins = _dependency_bundle()
    contract["interpreter_runtime"]["builtin_modules"] = sorted(
        set(contract["interpreter_runtime"]["builtin_modules"]) | {"_imp"}
    )
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    attack = f"import _imp as loader\nvalue = loader.{selector}(spec)\n".encode()
    _replace_authenticated_source(contract, sources, origins, root, sources[origins[root]] + attack)
    with pytest.raises(wheel.ContractError, match="source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("selector", [
    "system", "popen", "spawnl", "spawnve", "execl", "execve", "fork", "forkpty",
    "startfile",
])
def test_dependency_contract_rejects_frozen_os_process_relations(selector):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    attack = f"import os as runtime\nvalue = runtime.{selector}\n".encode()
    _replace_authenticated_source(contract, sources, origins, root, sources[origins[root]] + attack)
    with pytest.raises(wheel.ContractError, match="source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_sourceless_capability_export():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"import os as runtime\nexported = runtime.system\n",
    )
    _replace_authenticated_source(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.markers import exported\nvalue = exported\n",
    )
    with pytest.raises(wheel.ContractError, match="source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("transfer", [
    b"def producer():\n    return runtime.system\n",
    b"def consumer(callback=runtime.system):\n    return callback\n",
    b"@runtime.system\ndef decorated():\n    return None\n",
    b"class Box:\n    capability = runtime.system\n",
    b"holder = []\nholder.append(runtime.system)\n",
])
def test_dependency_contract_rejects_sourceless_callable_and_state_transfers(transfer):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"import os as runtime\n" + transfer,
    )
    with pytest.raises(wheel.ContractError, match="capability|source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_computed_sourceless_process_attribute():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    attack = sources[origins[root]] + b"import os as runtime\nvalue = getattr(runtime, 'sys' + 'tem')\n"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, attack,
    )
    with pytest.raises(wheel.ContractError, match="reflection primitive"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("benign", [
    b"import sys as runtime\nassert runtime.version_info\n",
    b"from sys import version_info as current_version\nassert current_version\n",
])
def test_dependency_contract_allows_explicit_sourceless_capability_controls(benign):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + benign,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_accepts_authenticated_reachable_recursive_origin():
    contract, sources, origins = _dependency_bundle()
    zip_path = origins["zipfile"]
    sources[zip_path] = b"import zlib\n"
    contract["stdlib_files"]["zipfile"]["sha256"] = wheel.sha256_bytes(sources[zip_path])
    contract["stdlib_files"]["zipfile"]["size"] = len(sources[zip_path])
    zlib_path = "stdlib/zlib.py"
    sources[zlib_path] = b"\n"
    contract["stdlib_files"]["zlib"] = {
        "path": zlib_path, "sha256": wheel.sha256_bytes(sources[zlib_path]),
        "size": len(sources[zlib_path]), "mode": "0644",
    }
    contract["stdlib_files"] = dict(sorted(contract["stdlib_files"].items()))
    origins["zlib"] = zlib_path
    origins = dict(sorted(origins.items()))
    _refresh_import_export_inventory(contract, sources, origins)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("attack", ["source_hash", "tree_hash", "member_omitted", "member_extra"])
def test_import_export_inventory_is_exactly_source_derived(attack):
    contract, sources, origins = _dependency_bundle()
    inventory = contract["import_export_inventory"]
    packaging = next(item for item in inventory["modules"] if item["module"] == "packaging")
    if attack == "source_hash":
        packaging["source_sha256"] = "0" * 64
    elif attack == "tree_hash":
        inventory["tree_hash"] = "0" * 64
    elif attack == "member_omitted":
        packaging["package_members"].remove("requirements")
        inventory["tree_hash"] = wheel.sha256_bytes(wheel.canonical_bytes(inventory["modules"]))
    else:
        packaging["package_members"].append("phantom")
        packaging["package_members"].sort()
        inventory["tree_hash"] = wheel.sha256_bytes(wheel.canonical_bytes(inventory["modules"]))
    with pytest.raises(wheel.ContractError, match="inventory derivation"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_absolute_importfrom_authenticates_package_member_and_rejects_unknown_alias():
    contract, sources, origins = _dependency_bundle()
    module = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    original = sources[origins[module]]
    _replace_authenticated_source(contract, sources, origins, module, original + b"from packaging import requirements\n")
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)
    _replace_authenticated_source(contract, sources, origins, module, original + b"from packaging import phantom\n")
    with pytest.raises(wheel.ContractError, match="unknown package export"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_relative_importfrom_authenticates_child_and_rejects_missing_member():
    contract, sources, origins = _dependency_bundle()
    original = sources[origins["packaging.requirements"]]
    _replace_authenticated_source(contract, sources, origins, "packaging.requirements", original + b"from . import markers\n")
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)
    _replace_authenticated_source(contract, sources, origins, "packaging.requirements", original + b"from . import phantom\n")
    with pytest.raises(wheel.ContractError, match="unknown package export"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("package_source", [
    b"\n", b"__all__ = ['requirements']\ndef __getattr__(name): return None\n",
    b"__all__ = ['requirements', 'phantom']\n",
])
def test_star_import_requires_static_complete_literal_all(package_source):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(contract, sources, origins, root, sources[origins[root]] + b"from packaging import *\n")
    _replace_authenticated_source(contract, sources, origins, "packaging", package_source)
    with pytest.raises(wheel.ContractError):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_star_import_with_literal_all_authenticates_each_member():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(contract, sources, origins, root, sources[origins[root]] + b"from packaging import *\n")
    _replace_authenticated_source(contract, sources, origins, "packaging", b"__all__ = ['requirements']\n")
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_relative_import_cannot_escape_authenticated_package_root():
    contract, sources, origins = _dependency_bundle()
    _replace_authenticated_source(contract, sources, origins, "packaging.requirements", b"from ... import phantom\n")
    with pytest.raises(wheel.ContractError, match="escapes"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_annotation_only_is_not_a_live_module_binding_but_valued_annotation_is():
    record = _single_module_export_record(b"ghost: int\nlive: int = 1\n")
    assert "ghost" not in record["defined_names"]
    assert "live" in record["defined_names"]
    assert record["dynamic_exports"] is False


@pytest.mark.parametrize("source", [
    b"ghost: int\n",
    b"ghost = 1\ndel ghost\n",
    b"ghost = 1; del ghost\n",
])
def test_annotation_and_direct_delete_cannot_prove_dependency_export(source):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.requirements import ghost\n",
    )
    _replace_authenticated_source(contract, sources, origins, "packaging.requirements", source)
    with pytest.raises(wheel.ContractError, match="unknown nonpackage export"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("source", [
    b"ghost = 1\nif condition:\n    del ghost\n",
    b"if condition:\n    ghost = 1\n",
    b"if condition:\n    import json as ghost\n",
    b"if condition:\n    def ghost():\n        pass\n",
])
def test_module_scope_compound_binding_mutations_fail_closed(source):
    with pytest.raises(wheel.ContractError, match="compound binding mutation"):
        _single_module_export_record(source)


def test_binding_replay_uses_same_line_positions_and_allows_exact_restoration():
    deleted = _single_module_export_record(b"ghost = 1; del ghost\n")
    restored = _single_module_export_record(b"ghost = 1; del ghost; ghost = 2\n")
    deleted_last = _single_module_export_record(b"ghost = 1; ghost = 2; del ghost\n")
    assert "ghost" not in deleted["defined_names"]
    assert "ghost" in restored["defined_names"]
    assert "ghost" not in deleted_last["defined_names"]


def test_definition_import_and_assignment_restoration_are_live_exports():
    record = _single_module_export_record(
        b"import json as restored\ndel restored\ndef restored():\n    pass\n"
        b"value = 1\ndel value\nvalue = 2\n"
    )
    assert {"restored", "value"} <= set(record["defined_names"])
    assert record["dynamic_exports"] is False


def test_restored_deleted_dependency_export_is_admissible():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.requirements import ghost\n",
    )
    _replace_authenticated_source(
        contract, sources, origins, "packaging.requirements",
        sources[origins["packaging.requirements"]] + b"ghost = 1; del ghost; ghost = 2\n",
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_literal_all_cannot_self_certify_an_absent_or_deleted_name():
    absent = _single_module_export_record(b"__all__ = ['ghost']\n")
    deleted = _single_module_export_record(b"ghost = 1\ndel ghost\n__all__ = ['ghost']\n")
    for record in (absent, deleted):
        assert record["literal_all"] == ["ghost"]
        assert "ghost" not in record["defined_names"]
        assert record["dynamic_exports"] is True


def test_literal_all_positive_and_exact_restoration_controls():
    direct = _single_module_export_record(b"ghost = 1\n__all__ = ['ghost']\n")
    restored = _single_module_export_record(
        b"ghost = 1\n__all__ = ['ghost']\ndel __all__\n__all__ = ['ghost']\n"
    )
    for record in (direct, restored):
        assert record["literal_all"] == ["ghost"]
        assert {"ghost", "__all__"} <= set(record["defined_names"])
        assert record["dynamic_exports"] is False


@pytest.mark.parametrize("source", [
    b"exec('ghost = 1')\n", b"eval('1')\n", b"globals()\n", b"locals()\n",
    b"vars()\n", b"getattr(object(), attribute_name)\n", b"setattr(object(), 'x', 1)\n",
    b"delattr(object(), 'x')\n", b"hasattr(object(), attribute_name)\n", b"dir()\n",
    b"compile('1', 'x', 'eval')\n", b"__import__('json')\n", b"object().__dict__\n",
    b"sys.modules\n", b"builtins.setattr(object(), 'x', 1)\n",
    b"namespace.value = 1\n", b"namespace['value'] = 1\n", b"del namespace.value\n",
    b"import sys as system\nsystem.modules\n", b"from sys import modules as registry\n",
    b"import json as module_alias\ngetattr(module_alias, 'loads')\n",
    b"probe = getattr\n", b"import operator\nselector = operator.attrgetter('value')\n",
    b"from operator import methodcaller as invoke\ninvoke\n",
])
def test_dynamic_namespace_code_and_reflection_surfaces_are_rejected(source):
    with pytest.raises(wheel.ContractError, match="dynamic|prohibited"):
        _single_module_export_record(source)


@pytest.mark.parametrize("source", [
    b"value = 1\nvalue += 1\n",
    b"(value := 1)\n",
    b"outer = (value := 1)\n",
    b"__all__ = exported_names\n",
    b"value = 1\n__all__ = ['value']\n__all__.append('ghost')\n",
])
def test_unresolved_binding_events_are_dynamic_and_cannot_prove_exports(source):
    record = _single_module_export_record(source)
    assert record["dynamic_exports"] is True
    if b"append" not in source:
        assert "value" not in record["defined_names"]
    if b"__all__" in source:
        assert "__all__" not in record["defined_names"]
        assert record["literal_all"] is None


def test_nonmutating_module_scope_compound_statement_is_allowed():
    record = _single_module_export_record(b"if condition:\n    pass\nvalue = 1\n")
    assert record["defined_names"] == ["value"]
    assert record["dynamic_exports"] is False


@pytest.mark.parametrize("source", [
    b"value = mapping.pop('ghost', None)\n",
    b"def cleanup(record):\n    del record.value\n",
    b"import operator\nvalue = operator.add(1, 2)\n",
])
def test_static_ordinary_access_positive_controls(source):
    record = _single_module_export_record(source)
    assert record["dynamic_exports"] is False


@pytest.mark.parametrize("consumer", [
    b"import email.parser as module_alias\nghost = getattr(module_alias, 'definitely_absent')\n",
    b"import email.parser\nghost = hasattr(email.parser, 'definitely_absent')\n",
    b"from email import parser as module_alias\nghost = getattr(module_alias, 'definitely_absent')\n",
    b"from email import parser as module_alias\ncopy = module_alias\nghost = hasattr(copy, 'definitely_absent')\n",
    b"from email import parser as module_alias\nfirst = module_alias\nsecond = first\nghost = getattr(second, 'definitely_absent')\n",
    b"from email import parser as module_alias\ndel module_alias\nfrom email import parser as module_alias\nghost = getattr(module_alias, 'definitely_absent')\n",
    b"from email import parser as module_alias\ndef consume():\n    nested = module_alias\n    return getattr(nested, 'definitely_absent')\n",
    b"def consume():\n    from email import parser as module_alias\n    nested = module_alias\n    return hasattr(nested, 'definitely_absent')\n",
])
def test_dependency_contract_rejects_authenticated_module_reflection_aliases(consumer):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="reflection on authenticated module alias|callable capability result"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_deleted_module_alias_restored_as_ordinary_value():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from email import parser as module_alias\n"
        + b"del module_alias\nordinary_record = object()\nmodule_alias = ordinary_record\n"
        + b"ghost = module_alias.ordinary\n",
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("consumer", [
    b"from operator import attrgetter as factory\nfactory\n",
    b"from operator import methodcaller as factory\nalias = factory\n",
    b"from operator import attrgetter as factory\ndel factory\nfrom operator import methodcaller as factory\nfactory\n",
    b"from operator import attrgetter as factory\ndef consume():\n    nested = factory\n    return nested('value')\n",
    b"import operator\nfactory = operator.attrgetter\n",
])
def test_dependency_contract_rejects_operator_factory_references_and_aliases(consumer):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="operator reflection factory reference"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_operator_factory_delete_then_ordinary_restore_remains_globally_prohibited():
    with pytest.raises(wheel.ContractError, match="reflection primitive is prohibited"):
        _single_module_export_record(
            b"from operator import attrgetter as factory\n"
            b"del factory\nordinary_callable = object()\nfactory = ordinary_callable\nvalue = factory\n"
        )


def test_dependency_contract_rejects_cross_module_operator_factory_reexport_and_invocation():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"from operator import attrgetter as exported_factory\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import exported_factory\n"
        + b"ghost = exported_factory('definitely_absent')\n",
    )
    with pytest.raises(wheel.ContractError, match="operator reflection factory reference"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_authenticated_module_reexport():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"from email import parser as exported_module\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import exported_module as module_alias\n"
        + b"ghost = getattr(module_alias, 'definitely_absent')\n",
    )
    with pytest.raises(wheel.ContractError, match="reflection on authenticated module alias"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("consumer", [
    b"from email import parser as module_alias\nconsumer = lambda: getattr(module_alias, 'definitely_absent')\n",
    b"from email import parser as module_alias\nconsumer = lambda: getattr((copy := module_alias), 'definitely_absent')\n",
    b"from email import parser as module_alias\ndel module_alias\nfrom email import parser as module_alias\nconsumer = lambda: hasattr(module_alias, 'definitely_absent')\n",
    b"from operator import attrgetter as factory\nconsumer = lambda: factory('value')\n",
    b"from operator import methodcaller as factory\nconsumer = lambda: (copy := factory)\n",
    b"from operator import attrgetter as factory\ndel factory\nfrom operator import methodcaller as factory\nconsumer = lambda: factory\n",
])
def test_dependency_contract_rejects_lambda_capability_consumers(consumer):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="reflection|factory|lambda capability"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("definition", [
    b"def consumer(value=module_alias):\n    return getattr(value, 'definitely_absent')\n",
    b"def consumer(value=module_alias, /):\n    return hasattr(value, 'definitely_absent')\n",
    b"def consumer(*, value=module_alias):\n    return getattr(value, 'definitely_absent')\n",
    b"def consumer(value=module_alias, *args, **kwargs):\n    return hasattr(value, 'definitely_absent')\n",
    b"consumer = lambda value=module_alias: getattr(value, 'definitely_absent')\n",
])
def test_dependency_contract_rejects_authenticated_module_parameter_defaults(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = b"from email import parser as module_alias\n" + definition
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="reflection on authenticated module alias"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("definition", [
    b"def consumer(value=factory):\n    return value('x')\n",
    b"def consumer(value=factory, /):\n    return value\n",
    b"def consumer(*, value=factory):\n    return value('x')\n",
    b"def consumer(value=factory, *args, **kwargs):\n    return value\n",
    b"consumer = lambda value=factory: value('x')\n",
])
def test_dependency_contract_rejects_operator_factory_parameter_defaults(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = b"from operator import attrgetter as factory\n" + definition
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="operator reflection factory reference"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


FORBIDDEN_ANNOTATION_CASES = [
    b"import os\ndef consumer(value: os.system):\n    return value\n",
    b"from os import system\ndef consumer(value: system):\n    return value\n",
    b"import os as runtime\ndef consumer(value: runtime.system):\n    return value\n",
    b"import os as runtime\ndef consumer(value: runtime.system()):\n    return value\n",
    b"import os as runtime\ndef consumer(value: 'runtime.system') -> 'runtime.system':\n    return value\n",
    b"from os import system as forbidden\ndef consumer(value: 'forbidden'):\n    return value\n",
    b"import os as runtime\ndef consumer(value: runtime.system, /, other: runtime.system = None, *, named: runtime.system = None, **extra: runtime.system) -> runtime.system:\n    return value\n",
    b"import os as runtime\ndef outer():\n    def nested(value: runtime.system):\n        return value\n    return nested\n",
    b"import os as runtime\nasync def consumer(value: runtime.system) -> runtime.system:\n    return value\n",
    b"import os as runtime\nclass Consumer:\n    def method(self, value: runtime.system) -> runtime.system:\n        return value\n",
    b"import os as runtime\ndef consumer(*values: runtime.system, **named: runtime.system):\n    return values\n",
    b"import _imp as loader\ndef consumer(value: loader.create_dynamic):\n    return value\n",
    b"import posix as runtime\ndef consumer(value: runtime.system):\n    return value\n",
]


@pytest.mark.parametrize("definition", FORBIDDEN_ANNOTATION_CASES)
def test_dependency_contract_rejects_forbidden_definition_annotations(definition):
    contract, sources, origins = _dependency_bundle()
    for runtime_class, module in (("builtin_modules", "_imp"), ("builtin_modules", "posix")):
        values = contract["interpreter_runtime"][runtime_class]
        contract["interpreter_runtime"][runtime_class] = sorted(set(values) | {module})
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + definition,
    )
    with pytest.raises(wheel.ContractError, match="definition-time|source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_forbidden_postponed_annotation():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        b"from __future__ import annotations\nimport os as runtime\n"
        + sources[origins[root]]
        + b"def consumer(value: runtime.system) -> runtime.system:\n    return value\n"
    )
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, source)
    with pytest.raises(wheel.ContractError, match="definition-time"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_forbidden_annotation():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]]
        + b"import os as runtime\ndef exported(value: runtime.system):\n    return value\n",
    )
    with pytest.raises(wheel.ContractError, match="definition-time"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


QUOTED_ANNOTATION_PROBES = [
    "__import__('os').system('true')",
    "eval('1')",
    "object.__subclasses__()",
    "sys._getframe()",
]


@pytest.mark.parametrize("probe", QUOTED_ANNOTATION_PROBES)
@pytest.mark.parametrize("shape", ["top", "generic"])
def test_dependency_contract_rejects_quoted_and_nested_forward_reference_probes(probe, shape):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    annotation = repr(probe) if shape == "top" else f"list[{probe!r}]"
    definition = f"def consumer(value: {annotation}):\n    return value\n".encode()
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + definition,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("definition", [
    b"import os\ndef consumer(value: 'os.system', /, other: 'os.system' = None, *values: 'os.system', named: 'os.system' = None, **extra: 'os.system') -> 'os.system':\n    return value\n",
    b"import os\nasync def consumer(value: 'os.system') -> 'os.system':\n    return value\n",
    b"import os\ndef outer():\n    def nested(value: 'os.system') -> 'os.system':\n        return value\n    return nested\n",
    b"import os\nclass Consumer:\n    def method(self, value: 'os.system') -> 'os.system':\n        return value\n",
])
def test_dependency_contract_rejects_quoted_source_less_relations_in_all_definitions(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + definition,
    )
    with pytest.raises(wheel.ContractError, match="definition-time|source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_postponed_nested_quoted_probe():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        b"from __future__ import annotations\n"
        + sources[origins[root]]
        + b"def consumer(value: list[\"__import__('os').system('true')\"]):\n    return value\n"
    )
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, source)
    with pytest.raises(wheel.ContractError, match="dynamic namespace"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_quoted_probe():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]]
        + b"def exported(value: \"object.__subclasses__()\"):\n    return value\n",
    )
    with pytest.raises(wheel.ContractError, match="introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"import os\nmodule_value: 'os.system'\n",
    b"import os\nclass Consumer:\n    class_value: 'os.system'\n",
    b"import os\ndef consumer():\n    local_value: 'os.system'\n    return None\n",
    b"import os\ndef outer():\n    def nested():\n        local_value: list['os.system']\n        return None\n    return nested\n",
    b"import os\nasync def consumer():\n    local_value: 'os.system'\n    return None\n",
    b"import os\nclass Consumer:\n    async def method(self):\n        local_value: 'os.system'\n        return None\n",
    b"import os\ndef consumer(flag):\n    if flag:\n        local_value: 'os.system'\n    return None\n",
    b"import os\ndef consumer():\n    try:\n        local_value: list['os.system']\n    finally:\n        pass\n    return None\n",
])
def test_dependency_contract_rejects_annotated_assignment_forward_references_in_all_scopes(
    declaration,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="definition-time|source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("probe", QUOTED_ANNOTATION_PROBES)
def test_dependency_contract_rejects_global_producers_in_annotated_assignments(probe):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    declaration = f"value: {probe!r}\n".encode()
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_annotated_assignment_probe():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"value: \"sys._getframe()\"\n",
    )
    with pytest.raises(wheel.ContractError, match="introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_postponed_annotated_assignment_probe():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        b"from __future__ import annotations\n"
        + sources[origins[root]]
        + b"value: list[\"eval('1')\"]\n"
    )
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, source)
    with pytest.raises(wheel.ContractError, match="dynamic namespace"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"type Alias = \"__import__('os').system('true')\"\n",
    b"type Alias = list[\"object.__subclasses__()\"]\n",
    b"import os\ntype Alias = 'os.system'\n",
    b"import os\ntype Alias[T: 'os.system'] = list[T]\n",
])
def test_dependency_contract_rejects_pep695_type_alias_capabilities_when_supported(declaration):
    try:
        ast.parse(declaration)
    except SyntaxError:
        pytest.skip("PEP 695 type aliases are unavailable in this parser")
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection|definition-time|source-less"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_definition_collector_rejects_synthetic_type_alias_value_and_parameter_default():
    if not hasattr(ast, "TypeAlias"):
        pytest.skip("TypeAlias AST is unavailable")

    class SyntheticTypeParameter(ast.AST):
        _fields = ("name", "default_value")

        def __init__(self, name, default_value):
            self.name = name
            self.default_value = default_value

    alias = ast.parse("type Alias = int").body[0]
    alias.value = ast.copy_location(
        ast.Constant(value="__import__('os').system('true')"), alias.value,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace"):
        wheel._definition_time_expressions(alias)

    alias = ast.parse("type Alias = int").body[0]
    alias.type_params = [SyntheticTypeParameter(
        "T", ast.copy_location(ast.Constant(value="sys._getframe()"), alias.value),
    )]
    with pytest.raises(wheel.ContractError, match="introspection"):
        wheel._definition_time_expressions(alias)


@pytest.mark.parametrize("probe", QUOTED_ANNOTATION_PROBES)
def test_definition_collector_rejects_synthetic_type_parameter_bound_strings(probe):
    definition = ast.parse("def consumer[T: int](value: T):\n    return value\n").body[0]
    bound = definition.type_params[0].bound
    definition.type_params[0].bound = ast.copy_location(ast.Constant(value=probe), bound)
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection"):
        wheel._definition_time_expressions(definition)


def test_definition_collector_rejects_synthetic_type_parameter_default_string():
    class SyntheticTypeParameter(ast.AST):
        _fields = ("name", "default_value")

        def __init__(self, name, default_value):
            self.name = name
            self.default_value = default_value

    definition = ast.parse("def consumer(value: int):\n    return value\n").body[0]
    location = definition.args.args[0].annotation
    definition.type_params = [SyntheticTypeParameter(
        "T", ast.copy_location(ast.Constant(value="sys._getframe()"), location),
    )]
    with pytest.raises(wheel.ContractError, match="introspection"):
        wheel._definition_time_expressions(definition)


@pytest.mark.parametrize(("annotation", "message"), [
    (ast.Constant(value="not valid !"), "parser defect"),
    (ast.Constant(value="x" * (wheel.ANNOTATION_STRING_MAX_UTF8_BYTES + 1)), "text limit"),
    (ast.parse("tuple[" + ",".join(repr(f"T{index}") for index in range(wheel.ANNOTATION_STRING_MAX_COUNT + 1)) + "]", mode="eval").body, "text limit"),
    (ast.parse("tuple['list[int]', 'list[int]']", mode="eval").body, "repeated ambiguous"),
    (ast.Constant(value=repr(repr(repr(repr(repr(repr(repr(repr("T"))))))))), "recursion limit"),
])
def test_definition_collector_bounds_quoted_forward_reference_expansion(annotation, message):
    definition = ast.parse("def consumer(value: int):\n    return value\n").body[0]
    definition.args.args[0].annotation = ast.copy_location(
        annotation, definition.args.args[0].annotation,
    )
    with pytest.raises(wheel.ContractError, match=message):
        wheel._definition_time_expressions(definition)


def test_definition_collector_bounds_total_quoted_forward_reference_ast_nodes():
    raw = "(" + ",".join("T" for _ in range(wheel.ANNOTATION_STRING_MAX_AST_NODES + 1)) + ")"
    definition = ast.parse("def consumer(value: int):\n    return value\n").body[0]
    definition.args.args[0].annotation = ast.copy_location(
        ast.Constant(value=raw), definition.args.args[0].annotation,
    )
    with pytest.raises(wheel.ContractError, match="AST limit"):
        wheel._definition_time_expressions(definition)


def test_definition_collector_bounds_static_annotation_fold_depth():
    expression = ast.Constant(value="Model")
    for _ in range(wheel.ANNOTATION_STATIC_FOLD_MAX_DEPTH + 1):
        expression = ast.BinOp(left=expression, op=ast.Add(), right=ast.Constant(value=""))
    definition = ast.parse("def consumer(value: int):\n    return value\n").body[0]
    definition.args.args[0].annotation = ast.copy_location(
        expression, definition.args.args[0].annotation,
    )
    with pytest.raises(wheel.ContractError, match="fold depth"):
        wheel._definition_time_expressions(definition)


@pytest.mark.parametrize("definition", [
    b"import os as runtime\ndef consumer[T: runtime.system](value: T):\n    return value\n",
    b"import os as runtime\ndef consumer[T: (int, runtime.system)](value: T):\n    return value\n",
    b"import os as runtime\nclass Consumer[T: runtime.system]:\n    pass\n",
])
def test_dependency_contract_rejects_forbidden_type_parameter_bounds(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + definition,
    )
    with pytest.raises(wheel.ContractError, match="definition-time"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


TYPE_PARAMETER_DEFAULT_CASES = []
for _candidate in (
    b"import os as runtime\ndef consumer[T = runtime.system](value: T):\n    return value\n",
    b"import os as runtime\nclass Consumer[T = runtime.system]:\n    pass\n",
):
    try:
        ast.parse(_candidate)
    except SyntaxError:
        continue
    TYPE_PARAMETER_DEFAULT_CASES.append(_candidate)


@pytest.mark.parametrize("definition", TYPE_PARAMETER_DEFAULT_CASES)
def test_dependency_contract_rejects_forbidden_type_parameter_defaults_when_supported(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + definition,
    )
    with pytest.raises(wheel.ContractError, match="definition-time"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("definition", [
    b"def consumer(value: int, /, other: str = '', *values: bytes, named: float = 0.0, **extra: object) -> bool:\n    return True\n",
    b"async def consumer(value: list[int]) -> tuple[int, ...]:\n    return tuple(value)\n",
    b"class Consumer:\n    def method(self, value: dict[str, int]) -> None:\n        return None\n",
    b"def outer():\n    def nested(value: int) -> int:\n        return value\n    return nested\n",
    b"def identity[T: object](value: T) -> T:\n    return value\n",
    b"class Consumer[T: object]:\n    pass\n",
    b"def consumer(value: 'list[int]') -> 'tuple[int, ...]':\n    return tuple(value)\n",
    b"def consumer(value: list['Model']) -> dict[str, 'pkg.Model']:\n    return {}\n",
])
def test_dependency_contract_allows_benign_definition_annotations(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + definition,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"from typing import Literal\ndef consumer(value: Literal['ordinary metadata']) -> Literal[7]:\n    return value\n",
    b"from typing import Literal as L\nvalue: L['ordinary metadata']\n",
    b"import typing\ntype Alias = typing.Literal['ordinary metadata', 7, True, None]\n",
])
def test_dependency_contract_allows_authenticated_literal_direct_scalar_metadata(declaration):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"class Literal:\n    pass\nvalue: Literal[\"eval('1')\"]\n",
    b"class Literal:\n    pass\nAlias = Literal\nvalue: Alias[\"__import__('os').system('true')\"]\n",
    b"Literal = object()\nvalue: Literal[\"object.__subclasses__()\"]\n",
])
def test_dependency_contract_rejects_shadowed_or_spelling_only_literal_exemptions(declaration):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"from typing import Literal\nvalue: Literal[list[\"__import__('os').system('true')\"]]\n",
    b"from typing import Literal\ndef consumer(value: Literal[tuple[\"eval('1')\"]]):\n    return value\n",
    b"from typing import Literal\nclass Consumer:\n    value: Literal[dict[str, \"object.__subclasses__()\"]]\n",
    b"from typing import Literal\ntype Alias = Literal[list[\"sys._getframe()\"]]\n",
])
def test_dependency_contract_rejects_nested_type_nodes_under_authenticated_literal(declaration):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_capability_closure_authenticates_typing_extensions_literal_origin_and_alias():
    sources = {
        "site/typing_extensions.py": b"Literal = object()\n",
        "project/consumer.py": (
            b"from typing_extensions import Literal as L\n"
            b"value: L['ordinary scalar metadata']\n"
        ),
    }
    origins = {
        "consumer": "project/consumer.py",
        "typing_extensions": "site/typing_extensions.py",
    }
    wheel._validate_reflection_capability_closure(
        source_bytes=sources, module_origins=origins,
    )

    sources["project/consumer.py"] = (
        b"from typing_extensions import Literal as L\n"
        b"value: L[list[\"eval('1')\"]]\n"
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace"):
        wheel._validate_reflection_capability_closure(
            source_bytes=sources, module_origins=origins,
        )


COMPOSED_ANNOTATION_DECLARATIONS = [
    b"def consumer(value: (\"__import__('os')\" + \".system('true')\")):\n    return value\n",
    b"module_value: (\"ev\" + \"al('1')\")\n",
    b"class Consumer:\n    class_value: list[\"object.\" + \"__subclasses__()\"]\n",
    b"def consumer():\n    local_value: (\"sys.\" + \"_getframe()\")\n    return None\n",
    b"async def consumer(value: f\"eval('1')\"):\n    return value\n",
    b"type Alias = (\"__import__('os')\" \".system('true')\")\n",
    b"def outer():\n    def nested(value: list[\"object.\" + \"__subclasses__()\"]):\n        return value\n    return nested\n",
]


@pytest.mark.parametrize("declaration", COMPOSED_ANNOTATION_DECLARATIONS)
def test_dependency_contract_rejects_composed_static_annotation_strings(declaration):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_composed_annotation_string():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"value: (\"sys.\" + \"_getframe()\")\n",
    )
    with pytest.raises(wheel.ContractError, match="introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("annotation", [
    b"prefix + 'Model'",
    b"'Model'.format()",
    b"''.join(parts)",
    b"'Model'.replace('M', 'm')",
    b"str('Model')",
    b"'Model' if dynamic else prefix",
    b"'Model' or dynamic",
    b"f'{dynamic}'",
])
def test_dependency_contract_rejects_unprovable_dynamic_annotation_strings(annotation):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    declaration = b"prefix = 'pkg.'\nparts = ['Model']\ndynamic = 'Model'\nvalue: " + annotation + b"\n"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic annotation"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("base", [
    "(L if flag else Other)",
    "(L if flag else TE)",
    "(L or Other)",
    "(L,)[0]",
    "[L][0]",
    "identity(L)",
])
def test_dependency_contract_rejects_non_unanimous_or_derived_literal_bases(base):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    declaration = (
        "from typing import Literal as L\n"
        "from typing_extensions import Literal as TE\n"
        "flag = True\nOther = object()\n"
        "def identity(value):\n    return value\n"
        f"value: {base}[\"eval('1')\"]\n"
    ).encode()
    # Authenticate a synthetic typing_extensions origin for the mixed-origin branch.
    typing_extensions_path = "stdlib/typing_extensions.py"
    typing_extensions_source = b"Literal = object()\n"
    sources[typing_extensions_path] = typing_extensions_source
    contract["stdlib_files"]["typing_extensions"] = {
        "path": typing_extensions_path,
        "sha256": wheel.sha256_bytes(typing_extensions_source),
        "size": len(typing_extensions_source), "mode": "0644",
    }
    contract["stdlib_files"] = dict(sorted(contract["stdlib_files"].items()))
    origins["typing_extensions"] = typing_extensions_path
    origins = dict(sorted(origins.items()))
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="dynamic namespace|closed type grammar"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("base", [
    "(L if flag else L)",
    "(L or L)",
])
def test_dependency_contract_allows_unanimous_same_origin_literal_branches(base):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    declaration = (
        "from typing import Literal as L\nflag = True\n"
        f"value: {base}['ordinary scalar metadata']\n"
    ).encode()
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize(("provider_binding", "metadata", "accepted"), [
    (b"Same = L if flag else L\n", "ordinary scalar metadata", True),
    (b"Other = object()\nMixed = L if flag else Other\n", "eval('1')", False),
])
def test_dependency_contract_enforces_literal_lattice_across_modules(
    provider_binding, metadata, accepted,
):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]]
        + b"from typing import Literal as L\nflag = True\n" + provider_binding,
    )
    exported = "Same" if accepted else "Mixed"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + f"from packaging.markers import {exported}\nvalue: {exported}[{metadata!r}]\n".encode(),
    )
    if accepted:
        _refresh_import_export_inventory(contract, sources, origins)
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)
    else:
        with pytest.raises(wheel.ContractError, match="dynamic namespace|ordinary value|tainted capability"):
            wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("annotation", [
    b"factory()",
    b"b'list[int]'.decode()",
    b"(lambda: int)()",
    b"[int]",
    b"{'type': int}",
])
def test_dependency_contract_rejects_runtime_value_producing_type_expressions(annotation):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    declaration = b"def factory():\n    return int\nvalue: " + annotation + b"\n"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    with pytest.raises(wheel.ContractError, match="closed type grammar"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("binding", [
    b"Alias = 7\nvalue: Alias\n",
    b"int = 7\nvalue: int\n",
    b"def factory():\n    return int\nAlias = factory()\nvalue: Alias\n",
])
def test_dependency_contract_rejects_annotation_names_bound_to_ordinary_values(binding):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + binding,
    )
    with pytest.raises(wheel.ContractError, match="ordinary value"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_resolves_and_scans_chronological_string_name_bindings():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = sources[origins[root]] + b"Alias = \"eval('1')\"\nvalue: Alias\n"
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, source)
    with pytest.raises(wheel.ContractError, match="dynamic namespace"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_resolves_cross_module_string_annotation_bindings():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"Alias = \"sys._getframe()\"\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.markers import Alias\nvalue: Alias\n",
    )
    with pytest.raises(wheel.ContractError, match="introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_declared_classes_aliases_builtins_and_unions():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    declaration = (
        b"class Model:\n    pass\n"
        b"type Alias = list[Model]\n"
        b"value: Alias | None\n"
        b"def consumer(item: tuple[int, str] | Model) -> list[Alias]:\n    return []\n"
    )
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"value: ('pkg.' + 'Model')\n",
    b"def consumer(value: f'pkg.Model') -> ('pkg.' + 'Model'):\n    return value\n",
    b"type Alias = list['pkg.' + 'Model']\n",
])
def test_dependency_contract_allows_benign_static_composed_annotations(declaration):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"module_value: 'Model'\n",
    b"class Consumer:\n    class_value: list['Model']\n",
    b"def consumer():\n    local_value: dict[str, 'Model']\n    return None\n",
    b"async def consumer():\n    local_value: tuple['Model', ...]\n    return None\n",
])
def test_dependency_contract_allows_benign_annotated_assignments(declaration):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("declaration", [
    b"type Alias = list['Model']\n",
    b"type Alias[T: object] = dict[str, T]\n",
])
def test_dependency_contract_allows_benign_pep695_type_aliases_when_supported(declaration):
    try:
        ast.parse(declaration)
    except SyntaxError:
        pytest.skip("PEP 695 type aliases are unavailable in this parser")
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source(
        contract, sources, origins, root, sources[origins[root]] + declaration,
    )
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_definition_collector_conservatively_rejects_ambiguous_annotated_string_metadata():
    definition = ast.parse(
        "def consumer(value: Annotated[int, 'ordinary metadata value']):\n    return value\n"
    ).body[0]
    with pytest.raises(wheel.ContractError, match="parser defect"):
        wheel._definition_time_expressions(definition)


MODULE_COMPOUND_CONSUMERS = [
    b"def consume(flag):\n    if flag:\n        local = capability\n    else:\n        local = ordinary\n    return getattr(local, 'x')\n",
    b"def consume(items):\n    for local in (capability,):\n        pass\n    return hasattr(local, 'x')\n",
    b"def consume(flag):\n    while flag:\n        local = capability\n        break\n    return getattr(local, 'x')\n",
    b"def consume(manager):\n    with manager as local:\n        local = capability\n    return hasattr(local, 'x')\n",
    b"def consume():\n    try:\n        local = capability\n    except Exception:\n        local = ordinary\n    finally:\n        cleanup = ordinary\n    return getattr(local, 'x')\n",
    b"def consume():\n    match capability:\n        case _ as local:\n            pass\n    return hasattr(local, 'x')\n",
    b"def consume(flag):\n    local = capability\n    if flag:\n        del local\n    else:\n        local = capability\n    return getattr(local, 'x')\n",
]


@pytest.mark.parametrize("consumer", MODULE_COMPOUND_CONSUMERS)
def test_dependency_contract_rejects_nested_compound_module_capability_mutations(consumer):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = b"from email import parser as capability\nordinary = object()\n" + consumer
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + source,
    )
    with pytest.raises(wheel.ContractError, match="compound capability binding mutation"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


FACTORY_COMPOUND_CONSUMERS = [
    consumer.replace(b"getattr(local, 'x')", b"local('x')").replace(b"hasattr(local, 'x')", b"local('x')")
    for consumer in MODULE_COMPOUND_CONSUMERS
]


@pytest.mark.parametrize("consumer", FACTORY_COMPOUND_CONSUMERS)
def test_dependency_contract_rejects_nested_compound_factory_capability_mutations(consumer):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = b"from operator import methodcaller as capability\nordinary = object()\n" + consumer
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + source,
    )
    with pytest.raises(wheel.ContractError, match="compound capability binding mutation|operator reflection factory reference"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


EXPRESSION_CAPABILITY_WRAPPERS = [
    b"(capability,)",
    b"[capability]",
    b"{'key': capability}",
    b"{capability}",
    b"(capability,)[0]",
    b"(capability,)[0:1]",
    b"capability if flag else ordinary",
    b"capability or ordinary",
    b"not capability",
    b"capability | ordinary",
    b"capability == ordinary",
    b"[*[capability]]",
    b"(wrapped := capability)",
    b"[item for item in (capability,)]",
    b"(item for item in (capability,))",
    b"f'{capability}'",
    b"wrapper(capability)",
    b"wrapper(value=capability)",
    b"lambda: capability",
]


@pytest.mark.parametrize("expression", EXPRESSION_CAPABILITY_WRAPPERS)
def test_dependency_contract_rejects_every_wrapped_authenticated_module_capability(expression):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = (
        b"from email import parser as capability\nordinary = object()\nflag = True\n"
        + b"hidden = " + expression + b"\n"
        + b"ghost = getattr(hidden, 'definitely_absent')\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(
        wheel.ContractError,
        match="reflection on authenticated module alias|callable capability result",
    ):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize(("wrapper", "access"), [
    (b"(operator_module,)", b"hidden[0].attrgetter"),
    (b"operator_module if flag else ordinary", b"hidden.methodcaller"),
    (b"{'operator': operator_module}", b"hidden['operator'].attrgetter"),
])
def test_dependency_contract_rejects_wrapped_operator_module_factory_access(wrapper, access):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = (
        b"import operator as operator_module\nordinary = object()\nflag = True\n"
        + b"hidden = " + wrapper + b"\nfactory = " + access + b"\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="operator reflection factory reference"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_mixed_module_and_factory_expression_taint():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = (
        b"from email import parser as module_alias\n"
        b"from operator import attrgetter as factory\n"
        b"hidden = (module_alias, factory)\n"
        b"ghost = getattr(hidden, 'definitely_absent')\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="factory|reflection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("definition", [
    b"def consumer(value=(capability,)):\n    return getattr(value, 'x')\n",
    b"def consumer(value=[capability], /):\n    return hasattr(value, 'x')\n",
    b"def consumer(*, value={'key': capability}):\n    return getattr(value, 'x')\n",
    b"consumer = lambda value=(capability if flag else ordinary): getattr(value, 'x')\n",
])
def test_dependency_contract_rejects_wrapped_capabilities_in_function_and_lambda_defaults(definition):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = (
        b"from email import parser as capability\nordinary = object()\nflag = True\n"
        + definition
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="reflection on authenticated module alias"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_wrapped_capability_in_nested_and_compound_consumers():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = (
        b"from email import parser as capability\n"
        b"def consume(flag):\n"
        b"    if flag:\n        hidden = [capability]\n"
        b"    else:\n        hidden = {'key': capability}\n"
        b"    return getattr(hidden, 'x')\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="compound capability binding mutation"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_wrapped_module_export():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]]
        + b"from email import parser as exported_module\nwrapped_export = (exported_module,)\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import wrapped_export\n"
        + b"ghost = getattr(wrapped_export, 'definitely_absent')\n",
    )
    with pytest.raises(wheel.ContractError, match="reflection on authenticated module alias"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_wrapped_capability_delete_then_ordinary_restore_is_safe_but_capability_restore_rejects():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    safe = (
        sources[origins[root]]
        + b"from email import parser as capability\nordinary = object()\n"
        + b"hidden = (capability,)\ndel hidden\nhidden = ordinary\n"
        + b"ghost = hidden.ordinary\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, safe)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)

    contract, sources, origins = _dependency_bundle()
    restored = (
        sources[origins[root]]
        + b"from email import parser as capability\n"
        + b"hidden = (capability,)\ndel hidden\nhidden = [capability]\n"
        + b"ghost = hasattr(hidden, 'definitely_absent')\n"
    )
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, restored)
    with pytest.raises(wheel.ContractError, match="reflection on authenticated module alias"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_operator_wrapper_delete_and_capability_restoration_rejects():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    consumer = (
        b"import operator as operator_module\n"
        b"hidden = (operator_module,)\ndel hidden\nhidden = [operator_module]\n"
        b"factory = hidden[0].methodcaller\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root, sources[origins[root]] + consumer,
    )
    with pytest.raises(wheel.ContractError, match="operator reflection factory reference"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


CALLABLE_RESULT_CASES = [
    b"def producer():\n    return capability\nresult = producer()\n",
    b"def outer():\n    def inner():\n        return capability\n    return inner()\nresult = outer()\n",
    b"def producer(flag):\n    if flag:\n        return capability\n    return producer(True)\nresult = producer(False)\n",
    b"async def producer():\n    return capability\nasync def consumer():\n    return await producer()\n",
    b"async def producer():\n    yield capability\nresult = producer()\n",
    b"def producer():\n    yield capability\nresult = producer()\n",
    b"def producer():\n    yield from (capability,)\nresult = producer()\n",
    b"def inner():\n    yield capability\ndef outer():\n    yield from inner()\nresult = outer()\n",
    b"producer = lambda: capability\nresult = producer()\n",
    b"def producer(value=capability):\n    return value\nresult = producer()\n",
]


@pytest.mark.parametrize("producer", CALLABLE_RESULT_CASES)
@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
    b"from operator import methodcaller as capability\n",
])
def test_dependency_contract_rejects_capability_bearing_callable_results(
    capability_import, producer,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + capability_import + producer,
    )
    with pytest.raises(
        wheel.ContractError,
        match="callable capability result|operator reflection factory reference|compound capability binding mutation",
    ):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
    b"from operator import methodcaller as capability\n",
])
def test_dependency_contract_rejects_cross_module_callable_capability_results(capability_import):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    provider_source = (
        sources[origins[provider]] + capability_import
        + b"def exported_producer():\n    return capability\n"
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider, provider_source,
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import exported_producer\nresult = exported_producer()\n",
    )
    with pytest.raises(
        wheel.ContractError,
        match="callable capability result|operator reflection factory reference",
    ):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


CLASS_ATTRIBUTE_CASES = [
    b"class Box:\n    value = capability\nresult = Box.value\n",
    b"class Box:\n    value: object = capability\nresult = Box.value\n",
    b"class Outer:\n    class Box:\n        value = capability\nresult = Outer.Box.value\n",
    b"class Box:\n    def __init__(self):\n        self.value = capability\nresult = Box().value\n",
    b"class Box:\n    def __init__(self):\n        alias = capability\n        self.value = alias\nresult = Box().value\n",
    b"class Box:\n    value = (capability,)\nresult = Box.value\n",
]


@pytest.mark.parametrize("class_source", CLASS_ATTRIBUTE_CASES)
@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
    b"from operator import methodcaller as capability\n",
])
def test_dependency_contract_rejects_capabilities_stored_on_classes_and_instances(
    capability_import, class_source,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + capability_import + class_source,
    )
    with pytest.raises(
        wheel.ContractError,
        match="class or instance capability attribute|operator reflection factory reference",
    ):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
    b"from operator import methodcaller as capability\n",
])
def test_dependency_contract_rejects_cross_module_capability_bearing_classes(capability_import):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + capability_import
        + b"class ExportedBox:\n    value = capability\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import ExportedBox\nresult = ExportedBox.value\n",
    )
    with pytest.raises(
        wheel.ContractError,
        match="class or instance capability attribute|operator reflection factory reference",
    ):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_ordinary_callable_results_and_attributes():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    ordinary = (
        sources[origins[root]]
        + b"ordinary = object()\n"
        + b"def producer():\n    return ordinary\n"
        + b"def generator():\n    yield ordinary\n"
        + b"class Box:\n    value = ordinary\n"
        + b"class InstanceBox:\n    def __init__(self):\n        self.value = ordinary\n"
        + b"first = producer()\nsecond = generator()\nthird = Box.value\nfourth = InstanceBox().value\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, ordinary)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
])
@pytest.mark.parametrize("consumer", [
    b"def producer():\n    return capability\nresult = producer()\n",
    b"class Box:\n    value = capability\nresult = Box.value\n",
])
def test_dependency_contract_rejects_restored_callable_and_attribute_capabilities(
    capability_import, consumer,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]] + capability_import
        + b"del capability\n" + capability_import + consumer
    )
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, source)
    with pytest.raises(
        wheel.ContractError,
        match="callable capability result|class or instance capability attribute|operator reflection factory reference",
    ):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_deleted_capability_restored_before_callable_and_class_storage():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"from email import parser as capability\ndel capability\ncapability = object()\n"
        + b"def producer():\n    return capability\n"
        + b"class Box:\n    value = capability\n"
        + b"first = producer()\nsecond = Box.value\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, source)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("reflection_source", [
    b"value = getattr(record, 'value')\n",
    b"value = hasattr(record, 'value')\n",
    b"setattr(record, 'value', 1)\n",
    b"delattr(record, 'value')\n",
    b"from builtins import getattr as probe\nvalue = probe(record, 'value')\n",
    b"probe = getattr\ndel probe\nprobe = ordinary\nvalue = probe\n",
    b"def nested():\n    probe = hasattr\n    return probe(record, 'value')\n",
    b"import operator as op\nprobe = op.attrgetter\n",
    b"from operator import methodcaller as probe\ndel probe\nprobe = ordinary\n",
])
def test_dependency_contract_globally_rejects_reflection_primitives(reflection_source):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"ordinary = object()\nrecord = ordinary\n" + reflection_source,
    )
    with pytest.raises(wheel.ContractError, match="prohibited"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("provider_source", [
    b"exported_probe = getattr\n",
    b"from operator import attrgetter as exported_probe\n",
])
def test_dependency_contract_rejects_cross_module_reflection_primitive_origins(provider_source):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider, sources[origins[provider]] + provider_source,
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.markers import exported_probe\nvalue = exported_probe\n",
    )
    with pytest.raises(wheel.ContractError, match="prohibited"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


RUNTIME_NAMESPACE_INTROSPECTION_CASES = [
    b"def function():\n    return None\nvalue = function.__globals__['__builtins__']\n",
    b"def function():\n    return None\nvalue = function.__globals__.get('__' + 'builtins__')\n",
    b"import sys\nvalue = sys._getframe().f_builtins\n",
    b"value = __builtins__['nested']['eval']\n",
    b"def capture(error):\n    return error.__traceback__.tb_frame.f_globals\n",
    b"def capture(error):\n    return error.__traceback__.tb_next\n",
    b"def inspect_generator(generator):\n    return generator.gi_frame.f_builtins\n",
    b"def inspect_generator(generator):\n    return generator.gi_code\n",
    b"def inspect_coroutine(coroutine):\n    return coroutine.cr_frame.f_globals\n",
    b"def inspect_coroutine(coroutine):\n    return coroutine.cr_code\n",
    b"def inspect_coroutine(coroutine):\n    return coroutine.cr_await\n",
    b"def inspect_async_generator(generator):\n    return generator.ag_frame.f_globals\n",
    b"def inspect_async_generator(generator):\n    return generator.ag_code\n",
    b"def inspect_async_generator(generator):\n    return generator.ag_await\n",
    b"from inspect import currentframe as frame_probe\nvalue = frame_probe()\n",
    b"import inspect as inspection\nprobe = inspection.stack\n",
    b"from inspect import getouterframes as outer\nvalue = outer(record)\n",
    b"import traceback as traceback_module\nprobe = traceback_module.walk_tb\n",
    b"def function():\n    return None\nalias = function.__globals__\nholder = [alias]\n",
    b"def function():\n    return None\n@function.__globals__['decorator']\ndef decorated():\n    return None\n",
    b"def function():\n    return None\nclass Box:\n    namespace = function.__globals__\n",
    b"import sys\nprobe = sys._getframe\ndel probe\nprobe = ordinary\n",
    b"namespace = globals\ndel namespace\nnamespace = ordinary\n",
    b"value = mapping.get('__glo' + 'bals__')\n",
]


@pytest.mark.parametrize("attack", RUNTIME_NAMESPACE_INTROSPECTION_CASES)
def test_dependency_contract_categorically_rejects_runtime_namespace_and_frame_introspection(attack):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"ordinary = object()\nrecord = ordinary\nmapping = {}\n" + attack,
    )
    with pytest.raises(wheel.ContractError, match="runtime namespace, frame, code, or traceback introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("provider_attack", [
    b"def function():\n    return None\nexported_namespace = function.__globals__\n",
    b"import sys\nexported_frame = sys._getframe\n",
    b"import traceback\nexported_walker = traceback.walk_tb\n",
])
def test_dependency_contract_rejects_cross_module_runtime_introspection_origins(provider_attack):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + provider_attack,
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.markers import exported_namespace\n",
    )
    with pytest.raises(wheel.ContractError, match="runtime namespace, frame, code, or traceback introspection"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_ordinary_attribute_and_mapping_access_controls():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"class Record:\n    value = 1\n"
        + b"record = Record()\nvalue = record.value\n"
        + b"mapping = {'ordinary': 1}\nfirst = mapping['ordinary']\n"
        + b"second = mapping.get('ordi' + 'nary')\n"
        + b"def function():\n    return None\nname = function.__name__\n"
        + b"class Box:\n    ordinary = value\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, source)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


INTROSPECTION_AND_RECONSTRUCTION_PRODUCERS = [
    b"import sys\nregistry = sys._current_frames\n",
    b"import sys as runtime\nregistry = runtime._current_frames()\n",
    b"from sys import _current_frames as registry\nvalue = registry\n",
    b"import sys\ndef callback(frame, event, argument):\n    return callback\nsys.settrace(callback)\n",
    b"import sys\ncallback = sys.gettrace()\n",
    b"import sys\nsys.setprofile(callback)\n",
    b"import sys\ncallback = sys.getprofile()\n",
    b"import sys\nstate = sys.exc_info()\n",
    b"import sys\nsys.addaudithook(callback)\n",
    b"import sys\nsys.audit('event')\n",
    b"subclasses = object.__subclasses__()\n",
    b"bases = object.__bases__\n",
    b"lineage = object.__mro__\n",
    b"def function():\n    return None\ncells = function.__closure__\n",
    b"def function():\n    return None\nvalue = function.__closure__[0].cell_contents\n",
    b"value = descriptor.__func__.__globals__\n",
    b"value = descriptor.__self__\n",
    b"import pickle\nloader = pickle.loads\n",
    b"from pickle import loads as neutral_loader\n",
    b"import marshal as serialization\nvalue = serialization.loads(payload)\n",
    b"import shelve as neutral_store\n",
    b"import copyreg as neutral_registry\n",
    b"import cloudpickle as neutral_serializer\n",
    b"import dill as neutral_serializer\n",
    b"import types\nconstructor = types.FunctionType\n",
    b"from types import CodeType as neutral_constructor\n",
    b"import types\nconstructor = types.CellType\n",
    b"import types\nconstructor = types.MethodType\n",
    b"import types\nconstructor = types.GeneratorType\n",
    b"import types\nconstructor = types.CoroutineType\n",
    b"import types\nconstructor = types.AsyncGeneratorType\n",
    b"import gc\nobjects = gc.get_objects()\n",
    b"import gc\nobjects = gc.get_referrers(target)\n",
    b"import gc\nobjects = gc.get_referents(target)\n",
    b"import sys\ncontainer = [sys._current_frames]\n",
    b"import sys\ndef producer():\n    return sys.exc_info\n",
    b"import sys\contact@example.com\ndef callback():\n    return None\n",
    b"import sys\nclass Box:\n    producer = sys._current_frames\n",
    b"import sys\nholder = []\nholder.append(sys._current_frames)\n",
    b"import sys\nproducer = sys._current_frames\ndel producer\nproducer = ordinary\n",
]


@pytest.mark.parametrize("attack", INTROSPECTION_AND_RECONSTRUCTION_PRODUCERS)
def test_dependency_contract_rejects_introspection_and_reconstruction_producers_by_origin(attack):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"ordinary = object()\ncallback = ordinary\npayload = b''\ntarget = ordinary\nholder = []\n"
        + attack,
    )
    with pytest.raises(wheel.ContractError, match="object-graph reconstruction producer"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("provider_attack", [
    b"import sys\nexported_producer = sys._current_frames\n",
    b"import pickle\nexported_producer = pickle.loads\n",
    b"import types\nexported_producer = types.FunctionType\n",
    b"import gc\nexported_producer = gc.get_objects\n",
])
def test_dependency_contract_rejects_cross_module_reconstruction_producer_origins(provider_attack):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + provider_attack,
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"from packaging.markers import exported_producer\nneutral = exported_producer\n",
    )
    with pytest.raises(wheel.ContractError, match="object-graph reconstruction producer"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_neutral_destination_identifiers_and_ordinary_producers():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"registry = object()\nframes = registry\nstack = frames\nexc_info = stack\n"
        + b"FunctionType = exc_info\nCodeType = FunctionType\ntraceback = CodeType\n"
        + b"def ordinary_producer():\n    return traceback\n"
        + b"container = [ordinary_producer]\n"
        + b"class OrdinaryBox:\n    frames = registry\n"
        + b"neutral = OrdinaryBox.frames\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, source)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


EQUIVALENT_INTROSPECTION_PRODUCERS = [
    b"import types as neutral_module\nvalue = neutral_module\n",
    b"from types import LambdaType as neutral_constructor\nvalue = neutral_constructor\n",
    b"from types import new_class as neutral_constructor\nvalue = neutral_constructor\n",
    b"from types import prepare_class as neutral_constructor\nvalue = neutral_constructor\n",
    b"import types as neutral_module\ncontainer = [neutral_module.LambdaType]\n",
    b"import types as neutral_module\nvalue = getattr(neutral_module, 'Lambda' + 'Type')\n",
    b"import types as neutral_module\n@neutral_module.new_class\ndef decorated():\n    return None\n",
    b"import types as neutral_module\nclass Box:\n    constructor = neutral_module.prepare_class\n",
    b"import types as neutral_module\nholder = []\nholder.append(neutral_module.LambdaType)\n",
    b"import types as neutral_module\nproducer = neutral_module.LambdaType\ndel producer\nproducer = ordinary\n",
    b"import weakref as neutral_module\nreference = neutral_module.ref(target, callback)\n",
    b"from weakref import proxy as neutral_proxy\nvalue = neutral_proxy(target, callback)\n",
    b"from weakref import getweakrefs as neutral_query\nvalue = neutral_query(target)\n",
    b"from weakref import getweakrefcount as neutral_query\nvalue = neutral_query(target)\n",
    b"import greenlet as neutral_module\nvalue = neutral_module.getcurrent().gr_frame\n",
    b"from greenlet import getcurrent as neutral_current\nvalue = neutral_current().gr_frame\n",
    b"def inspect_task(task):\n    return task.get_stack()\n",
    b"def inspect_task(task):\n    return task.print_stack()\n",
    b"import asyncio as task_runtime\ntasks = task_runtime.all_tasks()\n",
    b"import asyncio as task_runtime\ntask = task_runtime.current_task()\n",
    b"def attach(error, trace):\n    return error.with_traceback(trace)\n",
    b"def inspect_greenlet(value):\n    return value.gr_frame\n",
    b"def inspect_reference(value):\n    return value.__callback__\n",
    b"import gc as neutral_module\nvalue = neutral_module\n",
    b"import pickle as neutral_module\nvalue = neutral_module\n",
    b"import marshal as neutral_module\nvalue = neutral_module\n",
    b"import shelve as neutral_module\nvalue = neutral_module\n",
    b"import copyreg as neutral_module\nvalue = neutral_module\n",
    b"import cloudpickle as neutral_module\nvalue = neutral_module\n",
    b"import dill as neutral_module\nvalue = neutral_module\n",
]


@pytest.mark.parametrize("attack", EQUIVALENT_INTROSPECTION_PRODUCERS)
def test_dependency_contract_rejects_equivalent_introspection_and_construction_producers(attack):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"ordinary = object()\ntarget = ordinary\ncallback = ordinary\nholder = []\n"
        + attack,
    )
    with pytest.raises(wheel.ContractError, match="object-graph reconstruction producer|reflection primitive"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


@pytest.mark.parametrize("provider_attack", [
    b"import types as neutral_module\nexported_producer = neutral_module.LambdaType\n",
    b"import weakref as neutral_module\nexported_producer = neutral_module.ref\n",
    b"import greenlet as neutral_module\nexported_producer = neutral_module.getcurrent\n",
    b"import gc as neutral_module\nexported_producer = neutral_module.get_objects\n",
])
def test_dependency_contract_rejects_cross_module_equivalent_producer_origins(provider_attack):
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + provider_attack,
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import exported_producer\nneutral = exported_producer\n",
    )
    with pytest.raises(wheel.ContractError, match="object-graph reconstruction producer"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_benign_semantic_lookalikes_and_constructor_identifiers():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"class Ordinary:\n"
        + b"    def get_status(self):\n        return 'ready'\n"
        + b"    gr_label = 'ordinary'\n"
        + b"ordinary = Ordinary()\nstatus = ordinary.get_status()\nlabel = ordinary.gr_label\n"
        + b"def LambdaType(value):\n    return value\n"
        + b"def new_class(value):\n    return value\n"
        + b"def prepare_class(value):\n    return value\n"
        + b"def ref(value):\n    return value\n"
        + b"def proxy(value):\n    return value\n"
        + b"constructor = LambdaType\nfirst = new_class\nsecond = prepare_class\n"
        + b"third = ref\nfourth = proxy\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, source)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


DESTRUCTURING_CAPABILITY_CASES = [
    b"left, right = wrapper(capability)\ndef producer():\n    return left\n",
    b"left, (middle, right) = wrapper(capability)\ndef producer():\n    return middle\n",
    b"head, *tail = wrapper(capability)\ndef producer():\n    return tail\n",
    b"[left, right] = wrapper(capability)\nclass Box:\n    value = right\n",
    b"def consume():\n    left, right = wrapper(capability)\n    return right\n",
]


@pytest.mark.parametrize("consumer", DESTRUCTURING_CAPABILITY_CASES)
@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
])
def test_dependency_contract_rejects_conservative_destructuring_capability_transfer(
    capability_import, consumer,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + capability_import + b"wrapper = object()\n" + consumer,
    )
    with pytest.raises(wheel.ContractError, match="capability|reflection primitive"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


MUTABLE_CAPABILITY_CASES = [
    b"holder = []\nholder.append(capability)\n",
    b"holder = []\nholder.extend([capability])\n",
    b"holder = {}\nholder.update(value=capability)\n",
    b"holder = {}\nholder.setdefault('value', capability)\n",
    b"holder = set()\nholder.add(capability)\n",
    b"holder = [capability]\nholder.append(ordinary)\n",
    b"holder = capability\nholder |= ordinary\n",
    b"holder = ordinary\nholder |= capability\n",
    b"def mutate():\n    capability.value = ordinary\n",
    b"def mutate():\n    capability['value'] = ordinary\n",
    b"def mutate():\n    del capability.value\n",
]


@pytest.mark.parametrize("consumer", MUTABLE_CAPABILITY_CASES)
@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import methodcaller as capability\n",
])
def test_dependency_contract_rejects_capability_bearing_mutable_state_transfer(
    capability_import, consumer,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + capability_import + b"ordinary = object()\n" + consumer,
    )
    with pytest.raises(wheel.ContractError, match="mutable state|augmented assignment|reflection primitive"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_operator_ior_mutation_surface():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + b"import operator\nleft = object()\nright = object()\nvalue = operator.ior(left, right)\n",
    )
    with pytest.raises(wheel.ContractError, match="mutable state transfer"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_mutable_capability_transfer():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"from email import parser as exported_capability\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import exported_capability\nholder = []\nholder.append(exported_capability)\n",
    )
    with pytest.raises(wheel.ContractError, match="mutable state transfer"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


CONSTRUCTION_CAPABILITY_CASES = [
    b"@capability\ndef constructed():\n    return None\n",
    b"@capability\nasync def constructed():\n    return None\n",
    b"@capability\nclass Constructed:\n    pass\n",
    b"class Constructed(capability):\n    pass\n",
    b"class Constructed(metaclass=capability):\n    pass\n",
    b"class Outer:\n    @capability\n    class Constructed:\n        pass\n",
]


@pytest.mark.parametrize("construction", CONSTRUCTION_CAPABILITY_CASES)
@pytest.mark.parametrize("capability_import", [
    b"from email import parser as capability\n",
    b"from operator import attrgetter as capability\n",
])
def test_dependency_contract_rejects_capability_bearing_decorated_and_class_construction(
    capability_import, construction,
):
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]] + capability_import + construction,
    )
    with pytest.raises(wheel.ContractError, match="decorated definition|reflection primitive"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_cross_module_capability_bearing_class_construction():
    contract, sources, origins = _dependency_bundle()
    provider = "packaging.markers"
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, provider,
        sources[origins[provider]] + b"from email import parser as exported_capability\n",
    )
    _replace_authenticated_source_without_inventory(
        contract, sources, origins, root,
        sources[origins[root]]
        + b"from packaging.markers import exported_capability\n"
        + b"class Constructed(exported_capability):\n    pass\n",
    )
    with pytest.raises(wheel.ContractError, match="decorated definition or class construction"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_rejects_restored_capability_decorator_and_base():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"from email import parser as capability\ndel capability\n"
        + b"from email import parser as capability\n"
        + b"@capability\ndef constructed():\n    return None\n"
    )
    _replace_authenticated_source_without_inventory(contract, sources, origins, root, source)
    with pytest.raises(wheel.ContractError, match="decorated definition or class construction"):
        wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_dependency_contract_allows_ordinary_destructuring_mutation_and_construction():
    contract, sources, origins = _dependency_bundle()
    root = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
    source = (
        sources[origins[root]]
        + b"left, (middle, right) = (1, (2, 3))\nhead, *tail = [1, 2, 3]\n"
        + b"items = []\nitems.append(left)\nitems.extend(tail)\n"
        + b"mapping = {}\nmapping.update(value=middle)\nmapping.setdefault('right', right)\n"
        + b"members = set()\nmembers.add(right)\n"
        + b"def increment():\n    total = 1\n    total += 2\n    return total\n"
        + b"def decorator(function):\n    return function\n"
        + b"@decorator\ndef constructed():\n    return None\n"
        + b"class Base:\n    pass\nclass Constructed(Base, metaclass=type):\n    pass\n"
    )
    _replace_authenticated_source(contract, sources, origins, root, source)
    wheel.validate_dependency_contract(contract, source_bytes=sources, module_origins=origins)


def test_publication_protocol_exact_durability_order():
    protocol = wheel.PublicationProtocol()
    for event in ("STAGING_CREATED", "PROVIDER_FILES_FSYNCED", "WHEELS_FSYNCED", "MANIFEST_FSYNCED", "STAGING_DIRS_FSYNCED", "ROOT_RENAMED_NO_REPLACE", "ROOT_PARENT_FSYNCED", "RECEIPT_PUBLISHED_NO_REPLACE", "RECEIPT_PARENT_FSYNCED"):
        protocol.record(event)
    assert protocol.closed


@pytest.mark.parametrize("events", [
    ["RECEIPT_PUBLISHED_NO_REPLACE"],
    ["STAGING_CREATED", "WHEELS_FSYNCED"],
    ["STAGING_CREATED", "PROVIDER_FILES_FSYNCED", "WHEELS_FSYNCED", "MANIFEST_FSYNCED", "ROOT_RENAMED_NO_REPLACE"],
])
def test_publication_crash_boundary_attacks(events):
    protocol = wheel.PublicationProtocol()
    with pytest.raises(wheel.ContractError):
        for event in events:
            protocol.record(event)


def test_existing_inventory_substitution_is_rejected():
    manifest, actual, tags, resolution = _manifest_bundle()
    actual = dict(actual)
    wheel_path = next(path for path in actual if path.startswith("wheels/"))
    actual[wheel_path] += b"x"
    with pytest.raises(wheel.ContractError, match="selected wheel/provider relation"):
        wheel.validate_existing_inventory(wheel.canonical_bytes(manifest), actual, expected_manifest=manifest, ordered_tags=tags, resolution_evidence=resolution)
