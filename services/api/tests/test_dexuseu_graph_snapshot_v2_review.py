from __future__ import annotations

import copy
import hashlib
import inspect
import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_graph_snapshot_v2 as candidate
from app.fund_policy import dexuseu_graph_snapshot_v2_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _raw(*, omit_every: int | None = None) -> tuple[bytes, int]:
    dates = []
    omitted = 0
    ordinal = 0
    cursor = candidate.START
    while cursor <= candidate.END:
        if cursor.weekday() < 5:
            ordinal += 1
            if (
                omit_every
                and ordinal % omit_every == 0
                and cursor not in {candidate.START, candidate.END}
            ):
                omitted += 1
            else:
                dates.append(cursor)
        cursor += timedelta(days=1)
    body = "observation_date,DEXUSEU\n" + "".join(
        f"{item.isoformat()},1.1\n" for item in dates
    )
    return body.encode("ascii"), omitted


def _governance() -> dict:
    return {
        "review_sha256": "a" * 64,
        "review_validator_sha256": "b" * 64,
        "package_sha256s": {
            "contract": "c" * 64,
            "implementation": "d" * 64,
            "tests": "e" * 64,
            "v1_independent_review": candidate.V1_REVIEW_SHA256,
        },
    }


def _receipt(raw: bytes, attempt: int = 1) -> dict:
    parsed = candidate.urlsplit(candidate.SOURCE_URL)
    headers = {name: None for name in candidate.SELECTED_HEADERS}
    headers["content-type"] = "text/csv"
    return {
        "request": {
            "method": "GET",
            "scheme": "https",
            "host": parsed.hostname,
            "port": 443,
            "target": parsed.path + "?" + parsed.query,
            "final_url": candidate.SOURCE_URL,
        },
        "response": {
            "status": 200,
            "reason": "OK",
            "selected_headers": headers,
            "body_size": len(raw),
            "body_sha256": candidate._sha(raw),
            "read_complete": True,
        },
        "TLS": {
            "version": "TLSv1.3",
            "cipher": "TLS_AES_256_GCM_SHA384",
            "peer_certificate_sha256": "f" * 64,
            "hostname_verified_by_default_context": True,
        },
        "attempt_started_at": f"2026-08-08T12:00:{attempt:02d}.000000Z",
        "evidence_scope": "secret_free_local_attempt_evidence_not_remote_nonrepudiation",
    }


def test_repository_review_validates_with_retrieval_rejected() -> None:
    result = review.load_and_validate_review()
    assert result == {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "owner_acceptance_creation_accepted": False,
        "downstream_use_accepted": False,
        "open_P0_findings": 0,
        "open_P1_findings": 4,
        "package_sha256s": {
            key: value[1] for key, value in review.EXPECTED_BINDINGS.items()
        },
    }


def test_exact_v2_and_predecessor_hashes_are_bound() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_exact_rejected_review_cannot_unlock_candidate_gate() -> None:
    with pytest.raises(PermissionError, match="does not authorize retrieval"):
        candidate._load_validated_review()


def test_materially_incomplete_weekday_history_passes_completeness_rules() -> None:
    raw, omitted = _raw(omit_every=20)
    result = candidate.parse_official_csv(raw)
    assert omitted == 359
    assert result["eligible_count"] == 6836
    assert result["first_eligible_date"] == candidate.START.isoformat()
    assert result["last_eligible_date"] == candidate.END.isoformat()


def test_same_accepted_governance_can_drive_two_GET_attempts(
    tmp_path: Path, monkeypatch
) -> None:
    base = tmp_path / ".fund-account-truth"
    base.mkdir(mode=0o700)
    config = candidate.SnapshotConfig(
        "owner_one", base.resolve(), "dexuseu-graph-20260731-a1"
    )
    raw, _ = _raw()
    governance = _governance()
    attempts = 0

    def accepted(_config, _repo_root):
        return {"validated_review": governance}, "9" * 64

    def fetched():
        nonlocal attempts
        attempts += 1
        return raw, _receipt(raw, attempts)

    monkeypatch.setattr(candidate, "_validated_owner_acceptance", accepted)
    monkeypatch.setattr(candidate, "_fetch_official_csv", fetched)
    first = candidate.execute(config)
    second = candidate.execute(config)
    assert attempts == 2
    assert first["root_digest"] != second["root_digest"]


def test_mutable_validator_executes_before_verdict_rejection(tmp_path: Path) -> None:
    marker = tmp_path / "validator-ran"
    for relative in (
        candidate.CONTRACT_REL,
        candidate.IMPLEMENTATION_REL,
        candidate.TESTS_REL,
        candidate.V1_REVIEW_REL,
    ):
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(candidate.REPO_ROOT / relative, destination)
    review_path = tmp_path / candidate.REVIEW_REL
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text("{}", encoding="ascii")
    validator_path = tmp_path / candidate.REVIEW_VALIDATOR_REL
    validator_path.parent.mkdir(parents=True, exist_ok=True)
    validator_path.write_text(
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('executed')\n"
        "def validate_review(payload, repo_root): return {}\n",
        encoding="ascii",
    )

    with pytest.raises(PermissionError, match="verdict"):
        candidate._load_validated_review(tmp_path)
    assert marker.read_text(encoding="ascii") == "executed"


def test_connection_close_socket_detachment_fails_before_body_access(monkeypatch) -> None:
    class ClosedConnection:
        def __init__(self, *_args, **_kwargs):
            self.sock = object()

        def request(self, *_args, **_kwargs):
            return None

        def getresponse(self):
            self.sock = None
            return object()

        def close(self):
            return None

    monkeypatch.setattr(candidate.http.client, "HTTPSConnection", ClosedConnection)
    with pytest.raises(ValueError, match="TLS socket evidence unavailable"):
        candidate._fetch_official_csv()


def test_standard_library_closes_connection_object_for_close_response() -> None:
    source = inspect.getsource(candidate.http.client.HTTPConnection.getresponse)
    assert "if response.will_close:" in source
    assert "self.close()" in source


def test_octet_stream_remains_rejected() -> None:
    raw, _ = _raw()
    receipt = _receipt(raw)
    receipt["response"]["selected_headers"]["content-type"] = (
        "application/octet-stream"
    )
    with pytest.raises(ValueError, match="content type"):
        candidate._validate_transport_receipt(receipt, raw)


def test_verifier_uses_path_resolution_after_no_follow_publication() -> None:
    source = inspect.getsource(candidate.verify_published)
    assert "path.iterdir()" in source
    assert ".read_bytes()" in source
    assert "os.O_NOFOLLOW" not in source


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="retrieval_accepted"), "identity"),
        (lambda p: p["bindings"].pop("tests"), "binding registry"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["findings"][0].update(severity="P3"), "findings"),
        (lambda p: p["findings"][0].update(finding="weakened"), "finding semantics"),
        (lambda p: p["verdict"].update(provider_retrieval_execution_accepted=True), "verdict"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
        (lambda p: p["review_boundary"].update(live_GET_response_body_accessed=True), "complete semantics"),
    ],
)
def test_material_review_rebindings_fail(mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    with pytest.raises(ValueError, match=message):
        review.validate_review(payload)


def test_review_is_ascii_and_records_no_GET_body_or_values() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    boundary = _payload()["review_boundary"]
    assert boundary["reviewed_v2_files_edited"] is False
    assert boundary["live_GET_request_performed"] is False
    assert boundary["live_GET_response_body_accessed"] is False
    assert boundary["live_observation_or_FX_values_accessed"] is False
    assert not any(_payload()["preserved_authority"].values())
