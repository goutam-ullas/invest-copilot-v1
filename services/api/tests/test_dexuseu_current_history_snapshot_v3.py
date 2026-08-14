from __future__ import annotations

import base64
import hashlib
import json
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_current_history_snapshot_v3 as policy
from app.fund_policy.raw_source_archive import canonical_bytes


SNAPSHOT = "2026-08-07"
CREDENTIAL = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"


def _series(note: str = "Official notes.") -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "seriess": [{
            "id": "DEXUSEU",
            "realtime_start": SNAPSHOT,
            "realtime_end": SNAPSHOT,
            "title": "U.S. Dollars to Euro Spot Exchange Rate",
            "observation_start": "1999-01-04",
            "observation_end": SNAPSHOT,
            "frequency": "Daily",
            "frequency_short": "D",
            "units": "U.S. Dollars to One Euro",
            "units_short": "U.S. $ to  1 Euro",
            "seasonal_adjustment": "Not Seasonally Adjusted",
            "seasonal_adjustment_short": "NSA",
            "last_updated": "2026-08-07 15:22:01-05",
            "popularity": 78,
            "notes": note,
        }],
    }, separators=(",", ":")).encode()


def _release(link: str = "http://www.federalreserve.gov/releases/h10/") -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "releases": [{
            "id": 17,
            "realtime_start": SNAPSHOT,
            "realtime_end": SNAPSHOT,
            "name": "H.10 Foreign Exchange Rates",
            "press_release": True,
            "link": link,
            "notes": "Release notes.",
        }],
    }, separators=(",", ":")).encode()


def _source(
    name: str = "Board of Governors of the Federal Reserve System (US)",
    link: str = "https://www.federalreserve.gov/",
) -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "order_by": "source_id",
        "sort_order": "asc",
        "count": 1,
        "offset": 0,
        "limit": 1000,
        "sources": [{
            "id": 1,
            "realtime_start": SNAPSHOT,
            "realtime_end": SNAPSHOT,
            "name": name,
            "link": link,
            "notes": "Source notes.",
        }],
    }, separators=(",", ":")).encode()


def _observations(first_value: str = "1.1812") -> bytes:
    records = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": first_value},
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": SNAPSHOT, "value": "1.1642"},
    ]
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "observation_start": "1999-01-04",
        "observation_end": SNAPSHOT,
        "units": "lin",
        "output_type": 1,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "count": 2,
        "offset": 0,
        "limit": 100000,
        "observations": records,
    }, separators=(",", ":")).encode()


class FakeTransport:
    test_transport = True

    def __init__(self, *, second: int = 0, note: str = "Official notes.", first_value: str = "1.1812"):
        self.second = second
        self.bodies = {
            "series_metadata": _series(note),
            "series_release": _release(),
            "release_source": _source(),
            "observations": _observations(first_value),
        }

    def fetch(self, request, credential):
        return policy.make_test_exchange(
            request,
            self.bodies[request.endpoint_id],
            attempt_second=self.second,
        )


class TlsMutationTransport(FakeTransport):
    def __init__(self, **tls_updates):
        super().__init__()
        self.tls_updates = tls_updates

    def fetch(self, request, credential):
        exchange = super().fetch(request, credential)
        receipt = dict(exchange.receipt)
        receipt["tls"] = {**receipt["tls"], **self.tls_updates}
        return replace(exchange, receipt=receipt)


def _config(tmp_path: Path, mode: str = "test_injected") -> policy.SnapshotConfig:
    return policy.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_base=(tmp_path / ".fund-account-truth").absolute(),
        retrieval_batch_id="dexuseu-current-20260807-v3",
        transport_mode=mode,
    )


def _run(tmp_path: Path, transport=None):
    return policy.retrieve_and_publish(
        _config(tmp_path),
        credential=CREDENTIAL,
        transport=transport or FakeTransport(),
    )


def test_exact_contract_review_storage_and_raw_archive_bindings_validate():
    contract = policy.load_and_validate_contract()
    assert contract["frozen_snapshot"]["snapshot_date"] == SNAPSHOT
    assert contract["exact_bindings"]["v2_independent_review"]["sha256"] == policy.V2_REVIEW_SHA256
    assert contract["exact_bindings"]["v2_secure_storage_dependency"]["sha256"] == policy.V2_SHA256
    assert contract["exact_bindings"]["raw_archive_dependency"]["sha256"] == policy.RAW_ARCHIVE_SHA256
    assert hashlib.sha256(policy.RAW_ARCHIVE_PATH.read_bytes()).hexdigest() == policy.RAW_ARCHIVE_SHA256
    assert contract["authority"] == policy.AUTHORITY
    assert not any(contract["authority"].values())


def test_snapshot_date_is_not_runtime_configurable(tmp_path):
    assert "snapshot_date" not in policy.SnapshotConfig.__dataclass_fields__
    with pytest.raises(ValueError, match="20260807"):
        replace(_config(tmp_path), retrieval_batch_id="dexuseu-current-20260808-v3").validate()


def test_requests_are_explicit_https_and_inert_http_link_is_never_transport():
    requests = {request.endpoint_id: request for request in policy.build_requests()}
    assert set(requests) == {"series_metadata", "series_release", "release_source", "observations"}
    assert dict(requests["release_source"].public_parameters) == {
        "file_type": "json",
        "limit": "1000",
        "offset": "0",
        "order_by": "source_id",
        "realtime_end": SNAPSHOT,
        "realtime_start": SNAPSHOT,
        "release_id": "17",
        "sort_order": "asc",
    }
    assert all(request.canonical_public_url.startswith("https://api.stlouisfed.org/") for request in requests.values())
    assert all("federalreserve.gov/releases" not in request.canonical_public_url for request in requests.values())


def test_live_compatible_http_release_link_is_exact_inert_metadata():
    policy.validate_release(_release())
    with pytest.raises(ValueError, match="inert H.10"):
        policy.validate_release(_release("https://www.federalreserve.gov/releases/h10/"))
    with pytest.raises(ValueError, match="inert H.10"):
        policy.validate_release(_release("http://evil.example/"))


def test_release_source_endpoint_establishes_originating_source():
    policy.validate_source(_source())
    policy.validate_source(_source(link="http://www.federalreserve.gov/"))
    with pytest.raises(ValueError, match="source identity"):
        policy.validate_source(_source("Other Source"))


def test_preflight_generates_exact_repository_binding_request():
    preflight = policy.generate_owner_acceptance_preflight("owner_one")
    assert preflight["snapshot_date"] == SNAPSHOT
    assert set(preflight["bindings"]) == {
        "v3_contract", "v3_implementation", "v3_tests", "v2_independent_review",
        "v2_secure_storage_dependency", "raw_archive_dependency",
    }
    for binding in preflight["bindings"].values():
        assert hashlib.sha256((policy.REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_owner_acceptance_is_canonical_repository_artifact_not_caller_json(tmp_path):
    repo = tmp_path / "repo"
    preflight_paths = policy._package_bindings()
    for binding in preflight_paths.values():
        target = repo / binding["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((policy.REPO_ROOT / binding["path"]).read_bytes())
    request = policy.generate_owner_acceptance_preflight("owner_one", repo_root=repo)
    acceptance = {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_current_history_snapshot_v3_owner_acceptance",
        "owner_profile_id": "owner_one",
        "snapshot_date": SNAPSHOT,
        "decision": "accepted_for_one_bounded_provider_snapshot_retrieval_only",
        "bindings": request["bindings"],
        "authority": dict(policy.AUTHORITY),
    }
    path = policy.owner_acceptance_path("owner_one", repo)
    path.write_bytes(canonical_bytes(acceptance) + b"\n")
    result = policy._validate_owner_acceptance("owner_one", repo)
    assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    acceptance["bindings"]["v3_tests"]["sha256"] = "0" * 64
    path.write_bytes(canonical_bytes(acceptance) + b"\n")
    with pytest.raises(ValueError, match="bindings differ"):
        policy._validate_owner_acceptance("owner_one", repo)


def test_production_is_closed_without_canonical_acceptance_and_rejects_injection(tmp_path):
    config = _config(tmp_path, "production_https")
    with pytest.raises(ValueError, match="prohibits injected"):
        policy.retrieve_and_publish(config, credential=CREDENTIAL, transport=FakeTransport())
    with pytest.raises(ValueError, match="owner acceptance is absent"):
        policy.retrieve_and_publish(config, credential=CREDENTIAL)


@pytest.mark.parametrize("bad", ["a" * 31, "a" * 33, "A" * 32, "a" * 31 + "+", "a" * 31 + "_", "ａ" * 32])
def test_credential_grammar_is_exact(tmp_path, bad):
    with pytest.raises(ValueError, match="32 lowercase"):
        policy.retrieve_and_publish(_config(tmp_path), credential=bad, transport=FakeTransport())


@pytest.mark.parametrize(
    "variant",
    [
        CREDENTIAL.upper(),
        "".join(f"%{ord(character):02X}" for character in CREDENTIAL),
        "".join(f"%{ord(character):02x}" for character in CREDENTIAL),
        "".join(chr(ord(character) + 0xFEE0) if character.isalnum() else character for character in CREDENTIAL),
    ],
)
def test_raw_case_percent_and_unicode_credential_echoes_are_rejected(tmp_path, variant):
    with pytest.raises(ValueError, match="credential echo variant"):
        _run(tmp_path, FakeTransport(note=variant))
    assert not _config(tmp_path).private_truth_base.exists()


def test_plus_and_nested_percent_decoding_are_scanned():
    raw = ("prefix+" + "".join(f"%25{ord(c):02X}" for c in CREDENTIAL) + "+suffix").encode()
    with pytest.raises(ValueError, match="credential echo variant"):
        policy.reject_credential_echo(raw, CREDENTIAL)


@pytest.mark.parametrize(
    "updates",
    [
        {"tls_version": "SSLv3"},
        {"tls_version": "TLSv1.1"},
        {"cipher": "NULL"},
        {"cipher": "RC4-MD5"},
        {"peer_certificate_sha256": "0" * 64},
    ],
)
def test_tls_version_cipher_and_peer_evidence_policy_is_enforced(tmp_path, updates):
    with pytest.raises(ValueError, match="TLS version, cipher, or peer"):
        _run(tmp_path, TlsMutationTransport(**updates))


def test_same_content_new_receipt_appends_attempt_without_changing_stable_identity(tmp_path):
    first = _run(tmp_path, FakeTransport(second=1))
    second = _run(tmp_path, FakeTransport(second=2))
    assert first["stable_content_id"] == second["stable_content_id"]
    assert first["attempt_id"] != second["attempt_id"]
    assert first["attempt_appended"] is True and second["attempt_appended"] is True
    committed = _config(tmp_path).private_truth_base / first["committed_relative_directory"]
    attempts = committed / "attempts"
    assert len(list(attempts.glob("attempt-*.json"))) == 2
    assert stat.S_IMODE(attempts.stat().st_mode) == 0o700
    for attempt in attempts.iterdir():
        assert stat.S_IMODE(attempt.stat().st_mode) == 0o600
        assert CREDENTIAL.encode() not in attempt.read_bytes()


def test_exact_attempt_retry_is_idempotent_and_does_not_duplicate(tmp_path):
    first = _run(tmp_path, FakeTransport(second=1))
    second = _run(tmp_path, FakeTransport(second=1))
    assert first["attempt_id"] == second["attempt_id"]
    assert second["attempt_appended"] is False
    committed = _config(tmp_path).private_truth_base / first["committed_relative_directory"]
    assert len(list((committed / "attempts").glob("attempt-*.json"))) == 1


def test_same_batch_different_response_content_fails_closed(tmp_path):
    _run(tmp_path)
    with pytest.raises(ValueError, match="different stable response content"):
        _run(tmp_path, FakeTransport(first_value="1.1813"))


def test_stable_archive_excludes_attempt_receipts_and_remains_zero_authority(tmp_path):
    result = _run(tmp_path)
    committed = _config(tmp_path).private_truth_base / result["committed_relative_directory"]
    package = json.loads((committed / "stable-content-package.json").read_bytes())
    names = {item["logical_payload_name"] for item in package["payloads"]}
    assert names == {
        "series_metadata-response-body", "series_release-response-body",
        "release_source-response-body", "observations-response-body",
    }
    assert not any(result["authority"].values())
    assert result["values_or_raw_bytes_outward"] is False


def test_no_live_provider_output_was_created_in_pilot_truth():
    path = (
        policy.REPO_ROOT
        / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data/dexuseu-current-history-v3"
    )
    assert not path.exists()
