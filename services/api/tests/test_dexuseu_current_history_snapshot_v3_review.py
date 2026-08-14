from __future__ import annotations

import copy
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

import pytest

from app.fund_policy import dexuseu_current_history_snapshot_v3 as candidate
from app.fund_policy import dexuseu_current_history_snapshot_v3_review as review
from app.fund_policy.raw_source_archive import canonical_bytes


CREDENTIAL = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"
SNAPSHOT = candidate.SNAPSHOT_DATE


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _series() -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "seriess": [{
            "id": "DEXUSEU", "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
            "title": "U.S. Dollars to Euro Spot Exchange Rate",
            "observation_start": "1999-01-04", "observation_end": SNAPSHOT,
            "frequency": "Daily", "frequency_short": "D",
            "units": "U.S. Dollars to One Euro", "units_short": "U.S. $ to  1 Euro",
            "seasonal_adjustment": "Not Seasonally Adjusted",
            "seasonal_adjustment_short": "NSA", "last_updated": "2026-08-07 15:22:01-05",
            "popularity": 78, "notes": "Synthetic metadata fixture."
        }],
    }, separators=(",", ":")).encode()


def _release() -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
        "releases": [{
            "id": 17, "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
            "name": "H.10 Foreign Exchange Rates", "press_release": True,
            "link": "http://www.federalreserve.gov/releases/h10/"
        }],
    }, separators=(",", ":")).encode()


def _source_v3_fixture() -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
        "order_by": "source_id", "sort_order": "asc", "count": 1,
        "offset": 0, "limit": 1000,
        "sources": [{
            "id": 1, "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
            "name": "Board of Governors of the Federal Reserve System (US)",
            "link": "https://www.federalreserve.gov/"
        }],
    }, separators=(",", ":")).encode()


def _live_source_shape() -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
        "sources": [{
            "id": 1, "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
            "name": "Board of Governors of the Federal Reserve System (US)",
            "link": "https://www.federalreserve.gov"
        }],
    }, separators=(",", ":")).encode()


def _observations() -> bytes:
    records = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "1"},
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": SNAPSHOT, "value": "1"},
    ]
    return json.dumps({
        "realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT,
        "observation_start": "1999-01-04", "observation_end": SNAPSHOT,
        "units": "lin", "output_type": 1, "file_type": "json",
        "order_by": "observation_date", "sort_order": "asc", "count": 2,
        "offset": 0, "limit": 100000, "observations": records,
    }, separators=(",", ":")).encode()


class SyntheticTransport:
    test_transport = True

    def fetch(self, request, credential):
        bodies = {
            "series_metadata": _series(),
            "series_release": _release(),
            "release_source": _source_v3_fixture(),
            "observations": _observations(),
        }
        return candidate.make_test_exchange(request, bodies[request.endpoint_id])


def _config(tmp_path: Path) -> candidate.SnapshotConfig:
    return candidate.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_base=(tmp_path / ".fund-account-truth").absolute(),
        retrieval_batch_id="dexuseu-current-20260807-v3",
        transport_mode="test_injected",
    )


def _run(tmp_path: Path):
    return candidate.retrieve_and_publish(
        _config(tmp_path), credential=CREDENTIAL, transport=SyntheticTransport()
    )


def test_repository_review_validates_with_retrieval_rejected() -> None:
    assert review.load_and_validate_review() == {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "downstream_use_accepted": False,
        "secure_transaction_primitives_accepted": True,
        "open_P1_findings": 4,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def test_exact_v3_and_dependency_hashes_are_bound() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_live_release_source_shape_is_rejected() -> None:
    with pytest.raises(ValueError, match="source response keys differ"):
        candidate.validate_source(_live_source_shape())


def test_four_layer_percent_encoding_bypasses_scanner() -> None:
    encoded = "".join(f"%{ord(character):02X}" for character in CREDENTIAL)
    for _ in range(3):
        encoded = quote(encoded, safe="")
    candidate.reject_credential_echo(encoded.encode(), CREDENTIAL)


def test_owner_preflight_omits_final_v3_review_binding() -> None:
    bindings = candidate.generate_owner_acceptance_preflight("owner_one")["bindings"]
    assert "v3_independent_review" not in bindings
    assert all("snapshot-v3-independent-review" not in item["path"] for item in bindings.values())


def test_actual_wire_request_hash_relation_is_not_recomputed() -> None:
    request = candidate.build_requests()[0]
    exchange = candidate.make_test_exchange(request, _series())
    receipt = dict(exchange.receipt)
    receipt["actual_wire_request_sha256"] = "0" * 64
    accepted = candidate._validate_exchange(
        request, replace(exchange, receipt=receipt), CREDENTIAL
    )
    assert accepted["actual_wire_request_sha256"] == "0" * 64


def test_stored_attestation_semantic_rebinding_passes_verification(tmp_path: Path) -> None:
    result = _run(tmp_path)
    batch = _config(tmp_path).private_truth_base / result["committed_relative_directory"]
    attestation_path = batch / "date-only-attestation.json"
    marker_path = batch / "CONTENT.json"
    attestation = json.loads(attestation_path.read_bytes())
    attestation["eligible_observation_count"] = 999
    attestation["source_identity_validated"] = False
    attestation["values_or_raw_bytes_outward"] = True
    changed_attestation = canonical_bytes(attestation) + b"\n"
    attestation_path.write_bytes(changed_attestation)
    marker = json.loads(marker_path.read_bytes())
    marker["file_sha256s"]["date-only-attestation.json"] = hashlib.sha256(
        changed_attestation
    ).hexdigest()
    marker_path.write_bytes(canonical_bytes(marker) + b"\n")

    fd = os.open(batch, os.O_RDONLY | os.O_DIRECTORY)
    try:
        candidate._verify_content(fd, result["stable_content_id"])
    finally:
        os.close(fd)
    assert json.loads(attestation_path.read_bytes())["eligible_observation_count"] == 999


def test_deleted_attempt_is_not_detected_by_stable_verifier(tmp_path: Path) -> None:
    result = _run(tmp_path)
    batch = _config(tmp_path).private_truth_base / result["committed_relative_directory"]
    attempts = batch / "attempts"
    only_attempt = next(attempts.iterdir())
    only_attempt.unlink()
    fd = os.open(batch, os.O_RDONLY | os.O_DIRECTORY)
    try:
        candidate._verify_content(fd, result["stable_content_id"])
    finally:
        os.close(fd)
    assert list(attempts.iterdir()) == []


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="retrieval_accepted"), "identity"),
        (lambda p: p["bindings"].pop("v3_tests"), "binding registry"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["findings"][0].update(severity="P3"), "findings"),
        (lambda p: p["review_boundary"].update(live_observation_or_FX_values_accessed=True), "boundary"),
        (lambda p: p["live_value_free_compatibility"].update(release_source_passes_v3_exact_validator=True), "live compatibility"),
        (lambda p: p["attack_evidence"].update(four_layer_percent_encoded_credential_echo_accepted_by_scanner=False), "attack evidence"),
        (lambda p: p["verdict"].update(provider_retrieval_execution_accepted=True), "verdict"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_material_review_rebindings_fail(mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    with pytest.raises(ValueError, match=message):
        review.validate_review(payload)


def test_review_is_ascii_and_no_live_observations_were_accessed() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    boundary = _payload()["review_boundary"]
    assert boundary["live_observation_endpoint_accessed"] is False
    assert boundary["live_observation_or_FX_values_accessed"] is False
    assert boundary["reviewed_v3_files_edited"] is False
