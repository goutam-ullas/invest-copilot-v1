from __future__ import annotations

import hashlib
import json
import os
import base64
from pathlib import Path

import pytest

import app.fund_policy.macro_pit_archive_materializer_v1 as materializer
from app.fund_policy.macro_pit_admission_v1 import PayloadBinding
from app.fund_policy.macro_pit_archive_materializer_v1 import (
    MaterializationError,
    PackageContract,
    REVIEW_ARTIFACT,
    canonical_bytes as artifact_bytes,
    claim_run_state,
    materialize_package,
    recover_publication,
    synthetic_extraction_plan,
    validate_implementation_review,
)
from app.fund_policy.raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
)


def _entry(name: str, raw: bytes):
    return canonical_archive_entry(raw, source_id="synthetic", canonical_url="https://example.test/data",
        retrieved_at="2026-08-11T00:00:00Z", content_type="application/json",
        logical_payload_name=name, retrieval_batch_id="synthetic-batch",
        research_profile_id="synthetic-profile")


def _fixture(tmp_path: Path):
    items = []
    bindings = []
    for pass_number in (1, 2):
        body_name = f"synthetic.pass-{pass_number}.SERIES.output-1.json"
        body = b'{"observations":[]}'
        side_name = body_name + ".metadata.json"
        side = json.dumps({"logical_payload_name": body_name}, sort_keys=True,
                          separators=(",", ":")).encode()
        body_entry, side_entry = _entry(body_name, body), _entry(side_name, side)
        items.extend((body_entry, side_entry))
        bindings.append(PayloadBinding("SERIES", pass_number, "output_type_1", body_name,
            hashlib.sha256(body).hexdigest(), len(body), side_name, hashlib.sha256(side).hexdigest()))
    manifest = build_raw_source_manifest(items)
    package = build_raw_source_package(manifest, items)
    raw = canonical_bytes(package) + b"\n"
    package_path = tmp_path / "package.json"
    package_path.write_bytes(raw)
    contract = PackageContract(hashlib.sha256(raw).hexdigest(), len(raw), manifest["manifest_hash"],
                               manifest["payload_count"], manifest["total_content_length"])
    return package_path, synthetic_extraction_plan(bindings), contract


def test_materializes_exact_universe_atomically_and_value_free_receipt(tmp_path: Path):
    package, plan, contract = _fixture(tmp_path)
    final, receipt_path = tmp_path / "private", tmp_path / "receipt.json"
    receipt = materialize_package(package, final, receipt_path, plan, contract)
    assert receipt["status"] == "COMPLETED"
    assert receipt["materialized_file_count"] == 4
    assert "observations" not in receipt_path.read_text()
    assert {path.name for path in final.iterdir()} == set(plan.expected) | {"materialization-manifest.json"}
    assert oct(final.stat().st_mode & 0o777) == "0o700"
    assert all((path.stat().st_mode & 0o777) == 0o600 for path in final.iterdir())


def test_rejects_package_hash_and_leaves_no_output(tmp_path: Path):
    package, plan, contract = _fixture(tmp_path)
    bad = PackageContract("0" * 64, contract.file_bytes, contract.manifest_hash,
                          contract.payload_count, contract.total_content_length)
    with pytest.raises(MaterializationError):
        materialize_package(package, tmp_path / "private", tmp_path / "receipt.json", plan, bad)
    assert not (tmp_path / "private").exists()


def test_rejects_payload_corruption(tmp_path: Path):
    package, plan, contract = _fixture(tmp_path)
    encoded = base64.b64encode(b'{"observations":[]}')
    replacement = encoded[:-1] + (b"A" if encoded[-1:] != b"A" else b"B")
    raw = package.read_bytes().replace(encoded, replacement, 1)
    package.write_bytes(raw)
    altered = PackageContract(hashlib.sha256(raw).hexdigest(), len(raw), contract.manifest_hash,
                              contract.payload_count, contract.total_content_length)
    with pytest.raises(MaterializationError):
        materialize_package(package, tmp_path / "private", tmp_path / "receipt.json", plan, altered)


def test_rejects_extra_or_symlink_output(tmp_path: Path):
    package, plan, contract = _fixture(tmp_path)
    final = tmp_path / "private"
    os.symlink(tmp_path, final)
    with pytest.raises(MaterializationError):
        materialize_package(package, final, tmp_path / "receipt.json", plan, contract)


def test_plan_requires_equal_complete_passes():
    digest = hashlib.sha256(b"x").hexdigest()
    binding = PayloadBinding("SERIES", 1, "metadata", "synthetic.pass-1.SERIES.metadata.json",
                             digest, 1, "synthetic.pass-1.SERIES.metadata.json.metadata.json", digest)
    with pytest.raises(MaterializationError):
        synthetic_extraction_plan([binding])


def test_review_gate_requires_canonical_exact_clean_bindings():
    files = {"module.py": "1" * 64, "script.py": "2" * 64, "tests.py": "3" * 64}
    helpers = {"stream.py": "4" * 64}
    review = {"artifact": REVIEW_ARTIFACT, "schema_version": "1.0",
              "reviewed_files": files, "imported_helpers": helpers,
              "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
              "findings": [], "verdict": "pass"}
    validate_implementation_review(artifact_bytes(review), files, helpers)
    review["severity_counts"]["P2"] = 1
    with pytest.raises(MaterializationError):
        validate_implementation_review(artifact_bytes(review), files, helpers)
    review["severity_counts"]["P2"] = 0
    with pytest.raises(MaterializationError):
        validate_implementation_review(b" " + artifact_bytes(review), files, helpers)


def test_run_state_is_exclusive_durable_and_identity_bound(tmp_path: Path):
    state = tmp_path / "run-state.json"
    identity = {"run_id": "synthetic-v1", "package_sha256": "a" * 64}
    assert claim_run_state(state, identity) is True
    assert claim_run_state(state, identity) is False
    assert stat_mode(state) == 0o600
    with pytest.raises(MaterializationError):
        claim_run_state(state, {**identity, "run_id": "different"})


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_recovery_validates_final_root_without_package_access(tmp_path: Path):
    package, plan, contract = _fixture(tmp_path)
    final, first_receipt = tmp_path / "private", tmp_path / "first.json"
    materialize_package(package, final, first_receipt, plan, contract)
    first_receipt.unlink()
    package.unlink()
    receipt = recover_publication(final, tmp_path / "recovered.json", plan, contract)
    assert receipt["status"] == "COMPLETED"
    assert (tmp_path / "recovered.json").read_bytes() == artifact_bytes(receipt)


def test_all_exception_cleanup_removes_created_stage(tmp_path: Path, monkeypatch):
    package, plan, contract = _fixture(tmp_path)
    final = tmp_path / "private"

    def interrupt(*_args, **_kwargs):
        raise KeyboardInterrupt("synthetic interruption")

    monkeypatch.setattr(materializer, "_read_entry", interrupt)
    with pytest.raises(MaterializationError):
        materialize_package(package, final, tmp_path / "receipt.json", plan, contract)
    assert not final.with_name(".private.pending").exists()
    assert not final.exists()


def test_receipt_pending_cleanup_and_recovery_after_private_commit(tmp_path: Path, monkeypatch):
    package, plan, contract = _fixture(tmp_path)
    final, receipt = tmp_path / "private", tmp_path / "receipt.json"
    original = materializer._rename_exclusive
    calls = 0

    def fail_second(source: Path, target: Path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("synthetic receipt publication failure")
        original(source, target)

    monkeypatch.setattr(materializer, "_rename_exclusive", fail_second)
    with pytest.raises(MaterializationError):
        materialize_package(package, final, receipt, plan, contract)
    assert final.is_dir()
    assert not receipt.exists()
    assert not receipt.with_name(".receipt.json.pending").exists()
    monkeypatch.setattr(materializer, "_rename_exclusive", original)
    recover_publication(final, receipt, plan, contract)
    assert receipt.is_file()


def test_final_publication_is_exclusive_and_preserves_racing_target(tmp_path: Path, monkeypatch):
    package, plan, contract = _fixture(tmp_path)
    final = tmp_path / "private"
    original = materializer._rename_exclusive

    def race(source: Path, target: Path):
        target.mkdir(mode=0o700)
        original(source, target)

    monkeypatch.setattr(materializer, "_rename_exclusive", race)
    with pytest.raises(MaterializationError):
        materialize_package(package, final, tmp_path / "receipt.json", plan, contract)
    assert final.is_dir()
    assert list(final.iterdir()) == []
    assert not final.with_name(".private.pending").exists()


def test_private_and_receipt_publication_fsync_their_parents(tmp_path: Path, monkeypatch):
    package, plan, contract = _fixture(tmp_path)
    final, receipt = tmp_path / "private", tmp_path / "receipt.json"
    supplied: list[Path] = []
    original = materializer._fsync_parent

    def observe(path: Path):
        supplied.append(path)
        original(path)

    monkeypatch.setattr(materializer, "_fsync_parent", observe)
    materialize_package(package, final, receipt, plan, contract)
    assert supplied == [final, receipt]
