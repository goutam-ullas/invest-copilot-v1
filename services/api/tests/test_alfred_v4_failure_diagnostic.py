from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from argparse import Namespace
from urllib.parse import urlencode

import pytest

from app.fund_policy import alfred_v4_failure_diagnostic as diagnostic
from app.fund_policy import alfred_v4_predecessor_provenance as provenance
from app.fund_policy.raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
    write_raw_source_package,
)
from scripts import run_alfred_v4_failure_diagnostic as cli


def _entry(name: str, payload: bytes, *, url: str, retrieved_at: str):
    return canonical_archive_entry(
        payload,
        source_id="fred_alfred",
        canonical_url=url,
        retrieved_at=retrieved_at,
        content_type="application/json",
        logical_payload_name=name,
        retrieval_batch_id="test-successor-v4",
        research_profile_id="pilot_project_owner_personal_fund",
    )


def _sidecar(name: str, body, *, retrieved_at: str):
    payload = canonical_bytes(
        {
            "logical_payload_name": name,
            "canonical_url": body["canonical_url"],
            "retrieved_at": retrieved_at,
            "response_metadata": {
                "status_code": 200,
                "attempt": 1,
                "content_sha256": body["payload_sha256"],
                "headers": {"content-type": "text/plain"},
            },
        }
    )
    return _entry(
        name + ".metadata.json",
        payload,
        url=body["canonical_url"],
        retrieved_at=retrieved_at,
    )


def _fixture_package(tmp_path: Path):
    params = {
        "file_type": "json",
        "limit": 100000,
        "observation_end": "2025-01-02",
        "observation_start": "2024-01-01",
        "offset": 0,
        "output_type": 2,
        "series_id": "BAA10Y",
        "sort_order": "asc",
        "units": "lin",
        "vintage_dates": "2025-01-01,2025-01-02",
    }
    url = "https://api.stlouisfed.org/fred/series/observations?" + urlencode(sorted(params.items()))
    secret_values = ("9137.125", "SECRET_ECONOMIC_VALUE")
    response = {
        "realtime_start": "2025-01-01",
        "realtime_end": "2025-01-02",
        "observation_start": "2024-01-01",
        "observation_end": "2025-01-02",
        "units": "lin",
        "output_type": 2,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "count": 2,
        "offset": 0,
        "limit": 100000,
        "observations": [
            {
                "date": "2024-01-01",
                "BAA10Y_20250101": secret_values[0],
                "BAA10Y_20250102": secret_values[1],
            },
            {"date": "2024-01-02", "BAA10Y_20250102": secret_values[1]},
        ],
    }
    raw = canonical_bytes(response)
    entries = []
    for pass_number in (1, 2):
        retrieved = f"2026-08-09T0{pass_number}:00:00+00:00"
        name = f"successor-pass-{pass_number}.BAA10Y.output-2.{('a' if pass_number == 1 else 'b') * 24}.json"
        body = _entry(name, raw, url=url, retrieved_at=retrieved)
        entries.extend((body, _sidecar(name, body, retrieved_at=retrieved)))
    generated_url = "https://api.stlouisfed.org/fred/"
    generated = _entry(
        "successor-acquisition-summary.json",
        canonical_bytes(
            {
                "artifact": "stage4_alfred_successor_reconstruction_v4_private_summary",
                "authority": {"historical_point_in_time_admission": False},
            }
        ),
        url=generated_url,
        retrieved_at="2026-08-09T03:00:00+00:00",
    )
    generated_sidecar = _entry(
        "successor-acquisition-summary.json.metadata.json",
        canonical_bytes(
            {
                "logical_payload_name": "successor-acquisition-summary.json",
                "canonical_url": generated_url,
                "retrieved_at": "2026-08-09T03:00:00+00:00",
                "response_metadata": {
                    "generated": True,
                    "content_sha256": generated["payload_sha256"],
                },
            }
        ),
        url=generated_url,
        retrieved_at="2026-08-09T03:00:00+00:00",
    )
    entries.extend((generated, generated_sidecar))
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    path = tmp_path / "package.json"
    binding = write_raw_source_package(package, path)
    return path, manifest, binding, secret_values


def _patch_fixture_constants(monkeypatch, path, manifest, binding):
    monkeypatch.setattr(diagnostic, "PACKAGE_FILE_BYTES", path.stat().st_size)
    monkeypatch.setattr(diagnostic, "PACKAGE_FILE_SHA256", binding["package_file_sha256"])
    monkeypatch.setattr(diagnostic, "MANIFEST_HASH", manifest["manifest_hash"])
    monkeypatch.setattr(diagnostic, "MANIFEST_PAYLOAD_COUNT", manifest["payload_count"])
    monkeypatch.setattr(
        diagnostic, "MANIFEST_CONTENT_BYTES", manifest["total_content_length"]
    )


def test_streaming_package_diagnoses_sparse_columns_without_value_or_date_leakage(
    monkeypatch, tmp_path
):
    path, manifest, binding, secret_values = _fixture_package(tmp_path)
    _patch_fixture_constants(monkeypatch, path, manifest, binding)
    _manifest, report = diagnostic.scan_successor_package(path)
    row = report["diagnostic"]["series"][0]
    assert row["exact_column_invariant_passed"] is False
    assert row["subset_column_invariant_passed"] is True
    assert row["requested_column_coverage_passed"] is True
    assert report["diagnostic"]["pass_neutral_structural_equality"] is True
    assert report["diagnostic"]["raw_provider_byte_equality"] is True
    encoded = json.dumps(report, sort_keys=True)
    assert all(value not in encoded for value in secret_values)
    assert "2025-01-01" not in encoded
    assert "BAA10Y_20250101" not in encoded


def test_package_hash_tamper_fails_before_diagnostic(monkeypatch, tmp_path):
    path, manifest, binding, _secrets = _fixture_package(tmp_path)
    _patch_fixture_constants(monkeypatch, path, manifest, binding)
    raw = bytearray(path.read_bytes())
    raw[-10] = ord("9") if raw[-10] != ord("9") else ord("8")
    path.write_bytes(raw)
    with pytest.raises(diagnostic.DiagnosticError, match="package file hash"):
        diagnostic.scan_successor_package(path)


def test_internal_package_payload_hash_tamper_is_detected(monkeypatch, tmp_path):
    path, manifest, _binding, _secrets = _fixture_package(tmp_path)
    package = json.loads(path.read_bytes())
    package["package_payload_hash"] = "0" * 64
    path.write_bytes(canonical_bytes(package) + b"\n")
    monkeypatch.setattr(diagnostic, "PACKAGE_FILE_BYTES", path.stat().st_size)
    monkeypatch.setattr(diagnostic, "PACKAGE_FILE_SHA256", diagnostic.sha256_file(path))
    monkeypatch.setattr(diagnostic, "MANIFEST_HASH", manifest["manifest_hash"])
    monkeypatch.setattr(diagnostic, "MANIFEST_PAYLOAD_COUNT", manifest["payload_count"])
    monkeypatch.setattr(diagnostic, "MANIFEST_CONTENT_BYTES", manifest["total_content_length"])
    with pytest.raises(diagnostic.DiagnosticError, match="package payload hash"):
        diagnostic.scan_successor_package(path)


def test_response_parser_reports_unexpected_dynamic_column_without_emitting_it(tmp_path):
    payload = canonical_bytes(
        {
            "count": 1,
            "observations": [{"date": "2024-01-01", "BAA10Y_20990101": "SECRET"}],
            "realtime_start": "2025-01-01",
            "realtime_end": "2025-01-01",
            "observation_start": "2024-01-01",
            "observation_end": "2025-01-01",
            "units": "lin",
            "output_type": 2,
            "file_type": "json",
            "order_by": "observation_date",
            "sort_order": "asc",
            "offset": 0,
            "limit": 100000,
        }
    )
    encoded = json.dumps(base64_for_test(payload)).encode()
    source = diagnostic.Base64DecodedStream(diagnostic.FileJSONReader(_Bytes(encoded)))
    result = diagnostic.inspect_output2(
        source, series_id="BAA10Y", expected_columns={"BAA10Y_20250101"}
    )
    assert result.subset_requested_column_set is False
    assert result.unexpected_column_count == 1
    assert "20990101" not in json.dumps(result.__dict__)


@pytest.mark.parametrize(
    "payload",
    [canonical_bytes({"error_code": 429, "value": "SECRET"}), b'{"ok":'],
)
def test_non_output2_terminal_json_fails_on_error_or_malformed_payload(payload):
    encoded = json.dumps(base64_for_test(payload)).encode()
    source = diagnostic.Base64DecodedStream(diagnostic.FileJSONReader(_Bytes(encoded)))
    with pytest.raises(diagnostic.DiagnosticError):
        diagnostic.validate_terminal_json(source)


class _Bytes:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.position = 0

    def read(self, count: int) -> bytes:
        output = self.payload[self.position : self.position + count]
        self.position += len(output)
        return output


def base64_for_test(payload: bytes) -> str:
    import base64

    return base64.b64encode(payload).decode("ascii")


def test_governance_hash_mismatch_fails(monkeypatch, tmp_path):
    root = tmp_path
    paths = [
        "docs/fund/stage4-alfred-v4-failure-diagnostic-and-provenance-proposal-v4-2026-08-09.json",
        "docs/fund/stage4-alfred-v4-failure-diagnostic-and-provenance-proposal-v4-independent-review-2026-08-09.json",
        "docs/fund/stage4-alfred-v4-failure-diagnostic-and-provenance-owner-acceptance-2026-08-09.json",
    ]
    for relative in paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    with pytest.raises(diagnostic.DiagnosticError, match="governance"):
        diagnostic.require_governance(root)


@pytest.mark.parametrize(
    ("name_suffix", "metadata", "expected_kind"),
    [
        ("attempt-1.oversize-{hash}", {"oversize": True}, "oversize"),
        (
            "attempt-2.http-503.{hash}.error",
            {"provider_error": True, "status_code": 503},
            "http",
        ),
        (
            "attempt-3.content-length-rejected-{hash}",
            {"rejection_category": "content_length_mismatch"},
            "content_length_mismatch",
        ),
        (
            "attempt-4.compressed-rejected-{hash}",
            {"rejection_category": "compressed_success_response"},
            "compressed_success_response",
        ),
        (
            "attempt-1.malformed-json-{hash}",
            {"rejection_category": "malformed_json_success_response"},
            "malformed_json_success_response",
        ),
        (
            "attempt-2.semantic-error-{hash}",
            {"rejection_category": "provider_semantic_error"},
            "provider_semantic_error",
        ),
        (
            "attempt-3.transport-ReadTimeout.error",
            {"transport_error_class": "ReadTimeout"},
            "transport:ReadTimeout",
        ),
    ],
)
def test_closed_rejection_name_and_sidecar_matrix(name_suffix, metadata, expected_kind):
    digest = "a" * 64
    name = (
        "successor-pass-1.BAA10Y.output-2."
        + "f" * 24
        + ".json."
        + name_suffix.format(hash=digest[:12])
    )
    supplied = {"attempt": int(name_suffix.split("-")[1].split(".")[0]), **metadata}
    name_kind = diagnostic._rejected_name_kind(name)
    sidecar_kind = diagnostic._sidecar_rejection_kind(
        {"response_metadata": supplied}
    )
    assert name_kind is not None and sidecar_kind is not None
    assert name_kind[0] == sidecar_kind[0] == expected_kind
    assert name_kind[1] == sidecar_kind[1]


def test_rejection_marker_multiplicity_and_resource_limits_fail_closed(monkeypatch):
    with pytest.raises(diagnostic.DiagnosticError, match="multiple rejection"):
        diagnostic._sidecar_rejection_kind(
            {
                "response_metadata": {
                    "attempt": 1,
                    "oversize": True,
                    "provider_error": True,
                    "status_code": 500,
                }
            }
        )
    guard = diagnostic.ResourceGuard(maximum_seconds=-1)
    with pytest.raises(diagnostic.DiagnosticError, match="wall-clock"):
        guard.check()
    monkeypatch.setattr(diagnostic, "MAX_APPLICATION_MEMORY_BYTES", 0)
    guard = diagnostic.ResourceGuard()
    with pytest.raises(diagnostic.DiagnosticError, match="application-memory"):
        guard.check()


def _direct_entry(name: str, payload: bytes, *, sidecar=None, generated=None):
    return diagnostic.ScannedEntry(
        metadata={
            "logical_payload_name": name,
            "canonical_url": "https://api.stlouisfed.org/fred/test",
            "payload_sha256": hashlib.sha256(payload).hexdigest(),
        },
        sidecar=sidecar,
        generated=generated,
    )


def _direct_pair(name: str, payload: bytes, *, response_metadata=None):
    body = _direct_entry(name, payload)
    sidecar = {
        "logical_payload_name": name,
        "canonical_url": body.metadata["canonical_url"],
        "response_metadata": response_metadata
        or {
            "status_code": 200,
            "attempt": 1,
            "content_sha256": body.metadata["payload_sha256"],
        },
    }
    sidecar_entry = _direct_entry(name + ".metadata.json", canonical_bytes(sidecar), sidecar=sidecar)
    return body, sidecar_entry


def _direct_generated_pair(*, generated_marker: bool = True):
    name = "successor-acquisition-summary.json"
    generated = {
        "artifact": "stage4_alfred_successor_reconstruction_v4_private_summary"
    }
    body = _direct_entry(name, canonical_bytes(generated), generated=generated)
    sidecar = {
        "logical_payload_name": name,
        "canonical_url": body.metadata["canonical_url"],
        "response_metadata": {
            "generated": generated_marker,
            "content_sha256": body.metadata["payload_sha256"],
        },
    }
    return body, _direct_entry(name + ".metadata.json", canonical_bytes(sidecar), sidecar=sidecar)


def test_generated_pair_contract_and_output_presence_are_proven(monkeypatch):
    generated = _direct_generated_pair()
    terminal = []
    for pass_number in (1, 2):
        terminal.extend(
            _direct_pair(
                f"successor-pass-{pass_number}.BAA10Y.output-3.{'a' * 24}.json",
                b"same-terminal-bytes",
            )
        )
    entries = [*generated, *terminal]
    monkeypatch.setattr(diagnostic, "MANIFEST_PAYLOAD_COUNT", len(entries))
    report = diagnostic.classify_and_report(entries)
    baa = next(row for row in report["series"] if row["series_id"] == "BAA10Y")
    assert baa["outputs_3_and_4"] == "request_present_in_sealed_archive"
    broken = [*_direct_generated_pair(generated_marker=False), *terminal]
    with pytest.raises(diagnostic.DiagnosticError, match="generated acquisition pair"):
        diagnostic.classify_and_report(broken)


def test_rejection_subtype_changes_lineage_but_not_terminal_raw_equality(monkeypatch):
    entries = [*_direct_generated_pair()]
    for pass_number in (1, 2):
        entries.extend(
            _direct_pair(
                f"successor-pass-{pass_number}.BAA10Y.output-1.{'a' * 24}.json",
                b"same-terminal-bytes",
            )
        )
        rejected_payload = f"rejected-{pass_number}".encode()
        digest = hashlib.sha256(rejected_payload).hexdigest()
        if pass_number == 1:
            suffix = f"attempt-2.http-503.{digest[:12]}.error"
            metadata = {
                "attempt": 2,
                "provider_error": True,
                "status_code": 503,
                "content_sha256": digest,
            }
        else:
            suffix = f"attempt-2.semantic-error-{digest[:12]}"
            metadata = {
                "attempt": 2,
                "rejection_category": "provider_semantic_error",
                "content_sha256": digest,
            }
        entries.extend(
            _direct_pair(
                f"successor-pass-{pass_number}.BAA10Y.output-2.{'b' * 24}.json.{suffix}",
                rejected_payload,
                response_metadata=metadata,
            )
        )
    monkeypatch.setattr(diagnostic, "MANIFEST_PAYLOAD_COUNT", len(entries))
    report = diagnostic.classify_and_report(entries)
    assert report["normalized_request_lineage_equality"] is False
    assert report["raw_provider_byte_equality"] is True
    for pass_rows in report["private_per_pass_lineage"].values():
        assert all("logical_payload_name" in row for row in pass_rows)
        assert all("sidecar_logical_payload_name" in row for row in pass_rows)


def test_durable_run_claim_rejects_path_changes_and_completed_reuse(tmp_path):
    binding = {"implementation": "a" * 64}
    package = tmp_path / "package.json"
    report = tmp_path / "report.json"
    receipt = tmp_path / "receipt.json"
    bundle = tmp_path / "bundle.json"
    package.write_bytes(b"sealed")
    state_path = tmp_path / "run-state.json"
    kwargs = {
        "binding": binding,
        "implementation_review_sha256": "b" * 64,
        "package": package,
        "private_report": report,
        "public_receipt": receipt,
        "private_bundle": bundle,
    }
    state = cli.claim_or_resume_run(state_path, **kwargs)
    with pytest.raises(diagnostic.DiagnosticError, match="different durable"):
        cli.claim_or_resume_run(
            state_path, **{**kwargs, "private_bundle": tmp_path / "alternate.json"}
        )
    report.write_bytes(canonical_bytes({"report": True}) + b"\n")
    state = cli.advance_run_state(
        state_path, state, "report_written", private_report_sha256="c" * 64
    )
    receipt.write_bytes(canonical_bytes({"receipt": True}) + b"\n")
    state = cli.advance_run_state(
        state_path, state, "receipt_written", public_receipt_sha256="d" * 64
    )
    bundle.write_bytes(canonical_bytes({"bundle": True}) + b"\n")
    resumed = cli.claim_or_resume_run(state_path, **kwargs)
    assert resumed["step"] == "receipt_written"
    stale = dict(resumed)
    cli.advance_run_state(state_path, resumed, "completed", provenance_bundle_sha256="e" * 64)
    with pytest.raises(diagnostic.DiagnosticError, match="compare-and-swap"):
        cli.advance_run_state(
            state_path, stale, "completed", provenance_bundle_sha256="e" * 64
        )
    with pytest.raises(diagnostic.DiagnosticError, match="already completed"):
        cli.claim_or_resume_run(state_path, **kwargs)


def test_exclusive_lock_rejects_a_second_process(tmp_path):
    lock = tmp_path / "run.lock"
    code = (
        "from pathlib import Path\n"
        "from scripts.run_alfred_v4_failure_diagnostic import exclusive_run_lock, DiagnosticError\n"
        "try:\n"
        f"  with exclusive_run_lock(Path({str(lock)!r})):\n"
        "    raise SystemExit(2)\n"
        "except DiagnosticError:\n"
        "  raise SystemExit(0)\n"
    )
    with cli.exclusive_run_lock(lock):
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(cli.__file__).resolve().parents[1],
            check=False,
        )
    assert result.returncode == 0


def test_private_atomic_write_permissions_and_cleanup(monkeypatch, tmp_path):
    directory = tmp_path / "private"
    output = directory / "artifact.json"
    cli._write_private(output, {"ok": True})
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert not output.with_name(output.name + ".tmp").exists()
    output.unlink()
    original_fsync = cli.os.fsync
    calls = 0

    def fail_first_fsync(descriptor):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("injected fsync failure")
        return original_fsync(descriptor)

    monkeypatch.setattr(cli.os, "fsync", fail_first_fsync)
    with pytest.raises(OSError, match="injected"):
        cli._write_private(output, {"ok": False})
    assert not output.exists()
    assert not output.with_name(output.name + ".tmp").exists()


def test_continuation_governance_and_review_are_exact_gates(monkeypatch, tmp_path):
    cli.require_continuation_governance(cli.ROOT)
    real_sha = cli.sha256_file

    def stale_one(path, *args, **kwargs):
        if path.name.endswith("proposal-v4-2026-08-09.json"):
            return "0" * 64
        return real_sha(path, *args, **kwargs)

    monkeypatch.setattr(cli, "sha256_file", stale_one)
    with pytest.raises(diagnostic.DiagnosticError, match="governance"):
        cli.require_continuation_governance(cli.ROOT)
    monkeypatch.setattr(cli, "sha256_file", real_sha)
    binding = {"module_sha256": "a" * 64}
    review = {
        "artifact": cli.CONTINUATION_IMPLEMENTATION_REVIEW_ARTIFACT,
        "reviewed_continuation_design_chain": dict(provenance.CONTINUATION_DESIGN_CHAIN),
        "owner_acceptance_sha256": provenance.CONTINUATION_OWNER_ACCEPTANCE_SHA256,
        "implementation_binding": binding,
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "disposition": {
            "accepted_for_same_single_run_provenance_continuation": True
        },
        "economic_values_inspected_or_emitted": False,
        "authority": {"diagnostic_rerun": False, **diagnostic.ZERO_AUTHORITY},
    }
    path = tmp_path / "review.json"
    path.write_bytes(canonical_bytes(review) + b"\n")
    cli.require_continuation_implementation_review(path, binding)
    for key in provenance.CONTINUATION_DESIGN_CHAIN:
        forged = copy.deepcopy(review)
        forged["reviewed_continuation_design_chain"][key] = "0" * 64
        path.write_bytes(canonical_bytes(forged) + b"\n")
        with pytest.raises(diagnostic.DiagnosticError, match="activation"):
            cli.require_continuation_implementation_review(path, binding)
    forged = copy.deepcopy(review)
    forged["owner_acceptance_sha256"] = "0" * 64
    path.write_bytes(canonical_bytes(forged) + b"\n")
    with pytest.raises(diagnostic.DiagnosticError, match="activation"):
        cli.require_continuation_implementation_review(path, binding)
    forged = copy.deepcopy(review)
    forged["unexpected"] = False
    path.write_bytes(canonical_bytes(forged) + b"\n")
    with pytest.raises(diagnostic.DiagnosticError, match="activation"):
        cli.require_continuation_implementation_review(path, binding)
    forged = copy.deepcopy(review)
    forged["authority"]["unknown_authority"] = False
    path.write_bytes(canonical_bytes(forged) + b"\n")
    with pytest.raises(diagnostic.DiagnosticError, match="activation"):
        cli.require_continuation_implementation_review(path, binding)


def test_pagination_governance_and_implementation_review_are_exact(
    monkeypatch, tmp_path
):
    cli.require_pagination_governance(cli.ROOT)
    governance_files = (
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v1-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v1-independent-review-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v2-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v2-independent-review-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v3-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v3-independent-review-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v4-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v4-independent-review-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-owner-acceptance-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-preimplementation-audit-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v5-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v5-independent-review-2026-08-09.json",
        "stage4-alfred-v4-output1-chunk-pagination-remediation-v5-owner-acceptance-2026-08-09.json",
    )
    real_sha = cli.sha256_file
    for stale_name in governance_files:
        monkeypatch.setattr(
            cli,
            "sha256_file",
            lambda path, name=stale_name: "0" * 64
            if path.name == name
            else real_sha(path),
        )
        with pytest.raises(diagnostic.DiagnosticError, match="governance"):
            cli.require_pagination_governance(cli.ROOT)
    monkeypatch.setattr(cli, "sha256_file", real_sha)
    binding = {"module_sha256": "a" * 64}
    review = {
        "artifact": cli.PAGINATION_IMPLEMENTATION_REVIEW_ARTIFACT,
        "reviewed_pagination_design_chain": dict(provenance.PAGINATION_DESIGN_CHAIN),
        "owner_acceptance_sha256": provenance.PAGINATION_OWNER_ACCEPTANCE_SHA256,
        "source_revision_3_state_sha256": provenance.PAGINATION_SOURCE_STATE_SHA256,
        "implementation_binding": binding,
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "disposition": {
            "accepted_for_existing_single_provenance_continuation": True
        },
        "economic_values_inspected_or_emitted": False,
        "authority": {"diagnostic_rerun": False, **diagnostic.ZERO_AUTHORITY},
    }
    path = tmp_path / "pagination-review.json"
    path.write_bytes(canonical_bytes(review) + b"\n")
    cli.require_pagination_implementation_review(path, binding)
    for key in provenance.PAGINATION_DESIGN_CHAIN:
        forged = copy.deepcopy(review)
        forged["reviewed_pagination_design_chain"][key] = "0" * 64
        path.write_bytes(canonical_bytes(forged) + b"\n")
        with pytest.raises(diagnostic.DiagnosticError, match="activation"):
            cli.require_pagination_implementation_review(path, binding)
    for mutation in (
        ("owner_acceptance_sha256", "0" * 64),
        ("source_revision_3_state_sha256", "0" * 64),
    ):
        forged = copy.deepcopy(review)
        forged[mutation[0]] = mutation[1]
        path.write_bytes(canonical_bytes(forged) + b"\n")
        with pytest.raises(diagnostic.DiagnosticError, match="activation"):
            cli.require_pagination_implementation_review(path, binding)
    review_mutations = []
    forged = copy.deepcopy(review)
    forged["implementation_binding"]["module_sha256"] = "0" * 64
    review_mutations.append(forged)
    forged = copy.deepcopy(review)
    forged["severity_counts"]["P2"] = 1
    review_mutations.append(forged)
    forged = copy.deepcopy(review)
    forged["disposition"][
        "accepted_for_existing_single_provenance_continuation"
    ] = False
    review_mutations.append(forged)
    forged = copy.deepcopy(review)
    forged["economic_values_inspected_or_emitted"] = True
    review_mutations.append(forged)
    for authority_key in review["authority"]:
        forged = copy.deepcopy(review)
        forged["authority"][authority_key] = True
        review_mutations.append(forged)
    forged = copy.deepcopy(review)
    forged["authority"]["extra_authority"] = False
    review_mutations.append(forged)
    for forged in review_mutations:
        path.write_bytes(canonical_bytes(forged) + b"\n")
        with pytest.raises(diagnostic.DiagnosticError, match="activation"):
            cli.require_pagination_implementation_review(path, binding)


def test_source_reconstruction_rejects_self_consistent_count_mutations():
    reconstructed = {
        "series_evidence": [
            {
                "pagination_proof": {
                    "preimage": {
                        "vintage_date_count": 1,
                        "expected_chunk_count": 1,
                    },
                    "aggregate_proof_sha256": "a" * 64,
                }
            }
        ],
        "internal_bundle_sha256": "b" * 64,
    }
    for key, value in (("vintage_date_count", 2), ("expected_chunk_count", 2)):
        forged = copy.deepcopy(reconstructed)
        forged["series_evidence"][0]["pagination_proof"]["preimage"][key] = value
        forged["series_evidence"][0]["pagination_proof"][
            "aggregate_proof_sha256"
        ] = "c" * 64
        forged["internal_bundle_sha256"] = "d" * 64
        with pytest.raises(diagnostic.DiagnosticError, match="source reconstruction"):
            cli.require_exact_source_reconstruction(forged, reconstructed)


def test_exact_partial_state_migrates_once_and_rejects_forgery(monkeypatch, tmp_path):
    state_path = tmp_path / "state" / "run-state.json"
    args = Namespace(
        package=tmp_path / "package.json",
        private_report=tmp_path / "private" / "report.json",
        public_receipt=tmp_path / "public" / "receipt.json",
        private_provenance_bundle=tmp_path / "private" / "bundle.json",
        implementation_review=tmp_path / "review.json",
    )
    args.package.write_bytes(b"sealed")
    report_hash = hashlib.sha256(
        canonical_bytes({"report": True}) + b"\n"
    ).hexdigest()
    receipt_hash = hashlib.sha256(
        canonical_bytes({"receipt": True}) + b"\n"
    ).hexdigest()
    state = cli.claim_or_resume_run(
        state_path,
        binding=cli.DIAGNOSTIC_EXECUTION_BINDING,
        implementation_review_sha256=cli.DIAGNOSTIC_EXECUTION_REVIEW_SHA256,
        package=args.package,
        private_report=args.private_report,
        public_receipt=args.public_receipt,
        private_bundle=args.private_provenance_bundle,
    )
    # Recreate the two legitimate state transitions around installed artifacts.
    cli._write_private(args.private_report, {"report": True})
    state = cli.advance_run_state(
        state_path, state, "report_written", private_report_sha256=report_hash
    )
    cli._write_public(args.public_receipt, {"receipt": True})
    state = cli.advance_run_state(
        state_path, state, "receipt_written", public_receipt_sha256=receipt_hash
    )
    receipt_written_hash = diagnostic.sha256_file(state_path)
    monkeypatch.setattr(cli, "PARTIAL_RUN_STATE_SHA256", receipt_written_hash)
    monkeypatch.setattr(cli, "PARTIAL_REPORT_SHA256", report_hash)
    monkeypatch.setattr(cli, "PARTIAL_RECEIPT_SHA256", receipt_hash)
    monkeypatch.setattr(cli, "ORIGINAL_RUN_IDENTITY_SHA256", state["run_identity_sha256"])
    monkeypatch.setattr(cli, "ORIGINAL_IDENTITY", state["identity"])
    state = {
        **state,
        "schema_version": "2.0",
        "artifact": "stage4_alfred_v4_provenance_continuation_durable_run_state",
        "step": "provenance_continuation_authorized",
        "revision": 3,
        "source_receipt_written_state_sha256": receipt_written_hash,
        "diagnostic_execution": {
            "implementation": cli.DIAGNOSTIC_EXECUTION_BINDING,
            "implementation_review_sha256": cli.DIAGNOSTIC_EXECUTION_REVIEW_SHA256,
        },
        "continuation": {
            "design_chain": cli.CONTINUATION_DESIGN_CHAIN,
            "owner_acceptance_sha256": cli.CONTINUATION_OWNER_ACCEPTANCE_SHA256,
            "implementation": cli.CONTINUATION_IMPLEMENTATION_BINDING,
            "implementation_review_sha256": cli.CONTINUATION_IMPLEMENTATION_REVIEW_SHA256,
        },
    }
    cli._write_run_state(state_path, state)
    monkeypatch.setattr(
        cli, "PAGINATION_SOURCE_STATE_SHA256", diagnostic.sha256_file(state_path)
    )
    binding = {"pagination": "c" * 64}
    migrated = cli.migrate_or_resume_pagination_state(
        state_path,
        args=args,
        pagination_binding=binding,
        pagination_review_sha256="d" * 64,
    )
    assert migrated["step"] == "provenance_pagination_remediation_authorized"
    assert migrated["revision"] == 4
    resumed = cli.migrate_or_resume_pagination_state(
        state_path,
        args=args,
        pagination_binding=binding,
        pagination_review_sha256="d" * 64,
    )
    assert resumed == migrated
    forged = copy.deepcopy(migrated)
    forged["continuation"]["design_chain"]["v1_design_sha256"] = "0" * 64
    cli._write_run_state(state_path, forged)
    with pytest.raises(diagnostic.DiagnosticError, match="contract"):
        cli.migrate_or_resume_pagination_state(
            state_path,
            args=args,
            pagination_binding=binding,
            pagination_review_sha256="d" * 64,
        )
    generation_2_mutations = []
    for key in migrated["generation_2"]["design_chain"]:
        candidate = copy.deepcopy(migrated)
        candidate["generation_2"]["design_chain"][key] = "0" * 64
        generation_2_mutations.append(candidate)
    for key in migrated["generation_2"]["implementation"]:
        candidate = copy.deepcopy(migrated)
        candidate["generation_2"]["implementation"][key] = "0" * 64
        generation_2_mutations.append(candidate)
    for key in (
        "owner_acceptance_sha256",
        "implementation_review_sha256",
        "source_revision_3_state_sha256",
    ):
        candidate = copy.deepcopy(migrated)
        candidate["generation_2"][key] = "0" * 64
        generation_2_mutations.append(candidate)
    candidate = copy.deepcopy(migrated)
    candidate["generation_2"]["extra"] = False
    generation_2_mutations.append(candidate)
    for candidate in generation_2_mutations:
        cli._write_run_state(state_path, candidate)
        with pytest.raises(diagnostic.DiagnosticError, match="contract"):
            cli.migrate_or_resume_pagination_state(
                state_path,
                args=args,
                pagination_binding=binding,
                pagination_review_sha256="d" * 64,
            )
    completed = copy.deepcopy(migrated)
    completed["step"] = "completed"
    completed["completed"] = True
    completed["revision"] = 5
    completed["artifact_hashes"].update(
        {"bundle_file_sha256": "e" * 64, "internal_bundle_sha256": "f" * 64}
    )
    cli._write_run_state(state_path, completed)
    with pytest.raises(diagnostic.DiagnosticError, match="already completed"):
        cli.migrate_or_resume_pagination_state(
            state_path,
            args=args,
            pagination_binding=binding,
            pagination_review_sha256="d" * 64,
        )
    mutations = []
    for key, value in (("revision", 6), ("completed", False)):
        candidate = copy.deepcopy(completed)
        candidate[key] = value
        mutations.append(candidate)
    candidate = copy.deepcopy(completed)
    candidate["step"] = "provenance_pagination_remediation_authorized"
    mutations.append(candidate)
    candidate = copy.deepcopy(completed)
    candidate["artifact_hashes"]["bundle_file_sha256"] = "not-a-hash"
    mutations.append(candidate)
    candidate = copy.deepcopy(completed)
    candidate["artifact_hashes"].pop("internal_bundle_sha256")
    mutations.append(candidate)
    candidate = copy.deepcopy(completed)
    candidate["artifact_hashes"]["extra_sha256"] = "1" * 64
    mutations.append(candidate)
    for candidate in mutations:
        cli._write_run_state(state_path, candidate)
        with pytest.raises(diagnostic.DiagnosticError, match="contract|invalid|malformed"):
            cli.migrate_or_resume_pagination_state(
                state_path,
                args=args,
                pagination_binding=binding,
                pagination_review_sha256="d" * 64,
            )
    malformed_active = copy.deepcopy(migrated)
    malformed_active["artifact_hashes"]["private_report_sha256"] = "A" * 64
    cli._write_run_state(state_path, malformed_active)
    with pytest.raises(diagnostic.DiagnosticError, match="contract|malformed"):
        cli.migrate_or_resume_pagination_state(
            state_path,
            args=args,
            pagination_binding=binding,
            pagination_review_sha256="d" * 64,
        )
    forged = copy.deepcopy(migrated)
    forged["identity"]["package_sha256"] = "0" * 64
    forged["run_identity_sha256"] = hashlib.sha256(
        canonical_bytes(forged["identity"])
    ).hexdigest()
    cli._write_run_state(state_path, forged)
    with pytest.raises(diagnostic.DiagnosticError, match="contract"):
        cli.migrate_or_resume_pagination_state(
            state_path,
            args=args,
            pagination_binding=binding,
            pagination_review_sha256="d" * 64,
        )


def test_bundle_replace_crash_resumes_without_diagnostic_or_rewrite(monkeypatch, tmp_path):
    state_path = tmp_path / "state" / "run-state.json"
    monkeypatch.setattr(cli, "RUN_STATE_PATH", state_path)
    args = Namespace(
        package=tmp_path / "must-not-open.json",
        private_report=tmp_path / "private" / "report.json",
        public_receipt=tmp_path / "public" / "receipt.json",
        private_provenance_bundle=tmp_path / "private" / "bundle.json",
        implementation_review=tmp_path / "review.json",
    )
    report_hash = cli._write_private(
        args.private_report,
        {
            "artifact": "stage4_alfred_v4_value_blind_failure_diagnostic_private_report"
        },
    )
    receipt_hash = cli._write_public(args.public_receipt, {"receipt": True})
    monkeypatch.setattr(cli, "PARTIAL_REPORT_SHA256", report_hash)
    monkeypatch.setattr(cli, "PARTIAL_RECEIPT_SHA256", receipt_hash)
    bundle = {"internal_bundle_sha256": "f" * 64, "construction_only": True}
    bundle_file_hash = cli._write_private(args.private_provenance_bundle, bundle)
    original_mtime = args.private_provenance_bundle.stat().st_mtime_ns
    state = {
        "step": "provenance_pagination_remediation_authorized",
        "revision": 4,
        "completed": False,
        "artifact_hashes": {
            "private_report_sha256": report_hash,
            "public_receipt_sha256": receipt_hash,
        },
    }
    cli._write_run_state(state_path, state)
    monkeypatch.setattr(cli, "require_governance", lambda _root: None)
    monkeypatch.setattr(cli, "require_continuation_governance", lambda _root: None)
    monkeypatch.setattr(cli, "require_pagination_governance", lambda _root: None)
    monkeypatch.setattr(cli, "implementation_binding", lambda: {"module": "a" * 64})
    monkeypatch.setattr(
        cli, "require_pagination_implementation_review", lambda *_args: "b" * 64
    )
    monkeypatch.setattr(
        cli,
        "migrate_or_resume_pagination_state",
        lambda *_args, **_kwargs: json.loads(state_path.read_bytes()),
    )
    monkeypatch.setattr(
        cli, "validate_constructed_predecessor_bundle", lambda *_args, **_kwargs: True
    )
    monkeypatch.setattr(
        cli,
        "construct_bundle_from_database",
        lambda _kwargs: {"internal_bundle_sha256": "0" * 64, "construction_only": True},
    )
    monkeypatch.setattr(
        cli,
        "scan_successor_package",
        lambda _path: pytest.fail("diagnostic scanner was reached"),
    )
    with pytest.raises(diagnostic.DiagnosticError, match="source reconstruction"):
        cli._run_continuation(args)
    assert args.private_provenance_bundle.stat().st_mtime_ns == original_mtime
    monkeypatch.setattr(
        cli, "construct_bundle_from_database", lambda _kwargs: copy.deepcopy(bundle)
    )
    real_advance = cli.advance_run_state

    def crash_before_completion(*_args, **_kwargs):
        raise RuntimeError("completion crash")

    monkeypatch.setattr(cli, "advance_run_state", crash_before_completion)
    with pytest.raises(RuntimeError, match="completion crash"):
        cli._run_continuation(args)
    assert args.private_provenance_bundle.stat().st_mtime_ns == original_mtime
    assert diagnostic.sha256_file(args.private_provenance_bundle) == bundle_file_hash
    assert bundle_file_hash != bundle["internal_bundle_sha256"]
    monkeypatch.setattr(cli, "advance_run_state", real_advance)
    cli._run_continuation(args)
    completed = json.loads(state_path.read_bytes())
    assert completed["step"] == "completed"
    assert completed["revision"] == 5
    assert completed["artifact_hashes"]["bundle_file_sha256"] == bundle_file_hash
def _minimal_diagnostic_report():
    series = [
        {
            "series_id": series_id,
            "exact_column_invariant_passed": False,
            "subset_column_invariant_passed": False,
            "requested_column_coverage_passed": False,
            "outputs_3_and_4": "not_acquired_after_output_2_fail_fast",
        }
        for series_id in diagnostic.APPROVED_SERIES
    ]
    return {
        "diagnostic": {
            "exactly_once_entry_classification": True,
            "pass_neutral_structural_equality": True,
            "normalized_request_lineage_equality": True,
            "raw_provider_byte_equality": True,
            "series": series,
        }
    }


def test_report_and_receipt_post_replace_crashes_resume_exactly(monkeypatch, tmp_path):
    state_path = tmp_path / "state" / "run-state.json"
    monkeypatch.setattr(cli, "RUN_STATE_PATH", state_path)
    monkeypatch.setattr(cli, "require_governance", lambda _root: None)
    monkeypatch.setattr(cli, "implementation_binding", lambda: {"module": "a" * 64})
    monkeypatch.setattr(cli, "require_implementation_review", lambda _path, _binding: "b" * 64)
    expected_report = _minimal_diagnostic_report()
    monkeypatch.setattr(cli, "scan_successor_package", lambda _path: ({}, expected_report))
    args = Namespace(
        package=tmp_path / "package.json",
        private_report=tmp_path / "private" / "report.json",
        public_receipt=tmp_path / "public" / "receipt.json",
        private_provenance_bundle=tmp_path / "private" / "bundle.json",
        implementation_review=tmp_path / "review.json",
    )
    real_advance = cli.advance_run_state

    def crash_after_report_replace(path, state, step, **hashes):
        if step == "report_written":
            raise RuntimeError("report crash")
        return real_advance(path, state, step, **hashes)

    monkeypatch.setattr(cli, "advance_run_state", crash_after_report_replace)
    with pytest.raises(RuntimeError, match="report crash"):
        cli._run(args)
    assert args.private_report.exists()
    assert json.loads(state_path.read_bytes())["step"] == "claimed"

    monkeypatch.setattr(cli, "advance_run_state", real_advance)

    with pytest.raises(diagnostic.DiagnosticError, match="continuation gate"):
        cli._run(args)
    assert json.loads(state_path.read_bytes())["step"] == "receipt_written"

    # Rewind one transition to inject the equivalent receipt-write crash window.
    state = json.loads(state_path.read_bytes())
    receipt_hash = state["artifact_hashes"].pop("public_receipt_sha256")
    state["step"] = "report_written"
    state["revision"] -= 1
    cli._write_run_state(state_path, state)
    assert receipt_hash == diagnostic.sha256_file(args.public_receipt)

    def crash_after_receipt_replace(path, supplied, step, **hashes):
        if step == "receipt_written":
            raise RuntimeError("receipt crash")
        return real_advance(path, supplied, step, **hashes)

    monkeypatch.setattr(cli, "advance_run_state", crash_after_receipt_replace)
    with pytest.raises(RuntimeError, match="receipt crash"):
        cli._run(args)
    monkeypatch.setattr(cli, "advance_run_state", real_advance)
    with pytest.raises(diagnostic.DiagnosticError, match="continuation gate"):
        cli._run(args)
    assert json.loads(state_path.read_bytes())["step"] == "receipt_written"


def test_implementation_review_is_exact_activation_gate(tmp_path):
    binding = {
        "diagnostic_module_sha256": "a" * 64,
        "provenance_module_sha256": "b" * 64,
        "cli_sha256": "c" * 64,
        "diagnostic_tests_sha256": "d" * 64,
        "provenance_tests_sha256": "e" * 64,
    }
    review = {
        "artifact": cli.IMPLEMENTATION_REVIEW_ARTIFACT,
        "reviewed_design_sha256": diagnostic.DESIGN_SHA256,
        "reviewed_design_review_sha256": diagnostic.DESIGN_REVIEW_SHA256,
        "owner_acceptance_sha256": diagnostic.OWNER_ACCEPTANCE_SHA256,
        "implementation_binding": binding,
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "disposition": {"accepted_for_exactly_one_bounded_offline_run": True},
        "authority": dict(diagnostic.ZERO_AUTHORITY),
    }
    path = tmp_path / "review.json"
    payload = canonical_bytes(review) + b"\n"
    path.write_bytes(payload)
    assert cli.require_implementation_review(path, binding) == hashlib.sha256(payload).hexdigest()
    review["authority"]["provider_calls"] = True
    path.write_bytes(canonical_bytes(review) + b"\n")
    with pytest.raises(diagnostic.DiagnosticError, match="activation gate"):
        cli.require_implementation_review(path, binding)
