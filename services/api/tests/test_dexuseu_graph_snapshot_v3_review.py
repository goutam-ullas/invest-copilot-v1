from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_graph_snapshot_v3 as candidate
from app.fund_policy import dexuseu_graph_snapshot_v3_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _weekdays() -> list:
    result = []
    cursor = candidate.START
    while cursor <= candidate.END:
        if cursor.weekday() < 5:
            result.append(cursor)
        cursor += timedelta(days=1)
    return result


def _raw(dates=None) -> bytes:
    values = dates if dates is not None else _weekdays()
    return (
        "observation_date,DEXUSEU\n"
        + "".join(f"{item.isoformat()},1.1\n" for item in values)
    ).encode("ascii")


def _config(tmp_path: Path) -> candidate.SnapshotConfig:
    root = tmp_path / ".fund-account-truth"
    root.mkdir(mode=0o700)
    return candidate.SnapshotConfig(
        "owner_one",
        root.resolve(),
        "dexuseu-graph-20260731-final",
        "attempt-0123456789abcdef",
    )


def _governance() -> dict:
    return {
        "accepted_review_sha256": "a" * 64,
        "review_validator_sha256": "b" * 64,
        "package_sha256s": {"contract": "c" * 64},
    }


def _receipt(raw: bytes) -> dict:
    parsed = candidate.urlsplit(candidate.SOURCE_URL)
    header_items = [
        ["Content-Type", "text/csv"],
        ["Content-Length", str(len(raw))],
    ]
    selected = [
        [
            name,
            "text/csv"
            if name == "content-type"
            else str(len(raw))
            if name == "content-length"
            else None,
        ]
        for name in candidate.SELECTED_HEADERS
    ]
    return {
        "request": {
            "method": "GET",
            "scheme": "https",
            "host": parsed.hostname,
            "port": 443,
            "target": parsed.path + "?" + parsed.query,
            "final_url": candidate.SOURCE_URL,
            "headers": {
                "Accept": "text/csv, application/csv",
                "User-Agent": "invest-copilot-research/3",
            },
        },
        "response": {
            "status": 200,
            "reason": "OK",
            "header_items": header_items,
            "header_items_sha256": candidate._sha(candidate._canonical(header_items)),
            "selected_headers": selected,
            "selected_headers_sha256": candidate._sha(candidate._canonical(selected)),
            "body_size": len(raw),
            "body_sha256": candidate._sha(raw),
            "read_complete": True,
        },
        "TLS": {
            "version": "TLSv1.3",
            "cipher": "TLS_AES_256_GCM_SHA384",
            "peer_certificate_sha256": "f" * 64,
            "peer_certificate_DER_size": 128,
            "hostname_verified_by_default_context": True,
        },
        "timestamps": {
            "attempt_started_at": "2026-08-08T10:00:00Z",
            "TLS_evidence_captured_at": "2026-08-08T10:00:01Z",
            "response_headers_received_at": "2026-08-08T10:00:02Z",
            "body_completed_at": "2026-08-08T10:00:03Z",
        },
        "evidence_scope": "local_verified_transport_evidence_not_remote_nonrepudiation",
    }


def _install_pending_token(
    config: candidate.SnapshotConfig, acceptance_raw: bytes
) -> Path:
    directory = (
        config.private_truth_base
        / config.owner_profile_id
        / "authorizations"
        / "dexuseu-graph-v3"
    )
    directory.mkdir(parents=True, mode=0o700)
    for parent in (
        config.private_truth_base / config.owner_profile_id,
        config.private_truth_base / config.owner_profile_id / "authorizations",
        directory,
    ):
        os.chmod(parent, 0o700)
    token = directory / f"pending-{config.attempt_id}.token"
    token.write_bytes(
        candidate._canonical(candidate.private_token_preflight(config, acceptance_raw))
        + b"\n"
    )
    os.chmod(token, 0o600)
    return token


def test_repository_review_validates_with_retrieval_rejected() -> None:
    assert review.load_and_validate_review() == {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "owner_acceptance_creation_accepted": False,
        "downstream_use_accepted": False,
        "open_P0_findings": 0,
        "open_P1_findings": 3,
        "package_sha256s": {
            key: value[1] for key, value in review.EXPECTED_BINDINGS.items()
        },
    }


def test_exact_v3_and_predecessor_hashes_are_bound() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_exact_rejected_review_cannot_generate_owner_acceptance() -> None:
    with pytest.raises(PermissionError, match="does not authorize retrieval"):
        candidate.owner_acceptance_preflight(
            "owner_one",
            "dexuseu-graph-20260731-final",
            "attempt-0123456789abcdef",
            "2026-08-09T00:00:00Z",
        )


def test_287_distributed_weekday_deletions_pass_all_completeness_rules() -> None:
    weekdays = _weekdays()
    deleted = {
        item
        for index, item in enumerate(weekdays, 1)
        if index % 25 == 0 and item not in {candidate.START, candidate.END}
    }
    result = candidate.parse_official_csv(
        _raw([item for item in weekdays if item not in deleted])
    )
    assert len(deleted) == 287
    assert result["eligible_count"] == 6908
    assert result["absent_expected_weekday_count"] == 287


def test_prior_359_deletion_and_concentrated_month_deletion_remain_closed() -> None:
    weekdays = _weekdays()
    deleted = {
        item
        for index, item in enumerate(weekdays)
        if index % 20 == 0 and item not in {candidate.START, candidate.END}
    }
    with pytest.raises(ValueError, match="6900 completeness"):
        candidate.parse_official_csv(
            _raw([item for item in weekdays if item not in deleted])
        )
    month = [item for item in weekdays if item.year == 2010 and item.month == 6]
    removed = set(month[::3])
    with pytest.raises(ValueError, match="interior month"):
        candidate.parse_official_csv(
            _raw([item for item in weekdays if item not in removed])
        )


def test_owner_preflight_executes_validator_before_acceptance_exists(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "preflight-validator-ran"
    for relative in (
        candidate.CONTRACT_REL,
        candidate.IMPLEMENTATION_REL,
        candidate.TESTS_REL,
        candidate.V2_REVIEW_REL,
        candidate.V2_REVIEW_VALIDATOR_REL,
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
        candidate.owner_acceptance_preflight(
            "owner_one",
            "dexuseu-graph-20260731-final",
            "attempt-0123456789abcdef",
            "2026-08-09T00:00:00Z",
            repo_root=tmp_path,
        )
    assert marker.read_text(encoding="ascii") == "executed"


def test_consumed_attempt_cannot_replay_after_network_failure(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    acceptance_raw = b"accepted\n"
    _install_pending_token(config, acceptance_raw)
    fetches = 0

    monkeypatch.setattr(candidate, "load_contract", lambda *_args: {})
    monkeypatch.setattr(
        candidate,
        "_load_acceptance_data",
        lambda *_args: ({"accepted": True}, acceptance_raw),
    )
    monkeypatch.setattr(
        candidate,
        "_authenticate_and_validate_review",
        lambda *_args: _governance(),
    )

    def fail_fetch():
        nonlocal fetches
        fetches += 1
        raise OSError("synthetic network failure")

    monkeypatch.setattr(candidate, "_fetch_official_csv", fail_fetch)
    for _ in range(2):
        with pytest.raises((OSError, FileNotFoundError, FileExistsError)):
            candidate.execute(
                config,
                now=datetime(2026, 8, 8, tzinfo=timezone.utc),
            )
    assert fetches == 1


def test_durable_root_without_030_state_is_not_recoverable(tmp_path: Path) -> None:
    config = _config(tmp_path)
    raw = _raw()
    governance = _governance()
    acceptance_raw = b"accepted\n"
    _install_pending_token(config, acceptance_raw)
    attempt_fd = candidate._consume_one_shot(config, acceptance_raw)
    candidate._record_state(
        attempt_fd,
        "010-network-started.json",
        {"state": "network_started", "attempt_id": config.attempt_id},
    )
    digest = candidate._seal(config, raw, _receipt(raw), governance, "9" * 64)
    os.close(attempt_fd)

    assert candidate.verify_published(
        config, digest, governance, "9" * 64
    )["valid"]
    with pytest.raises(ValueError, match="no recoverable publication state"):
        candidate.recover_published(config, digest, governance, "9" * 64)


def test_receipt_validator_accepts_false_request_TLS_and_time_semantics() -> None:
    raw = _raw()
    receipt = _receipt(raw)
    receipt["request"].update(
        method="POST", scheme="http", host="evil.invalid", port=80, target="/wrong"
    )
    receipt["request"]["headers"] = {}
    receipt["TLS"]["cipher"] = ""
    receipt["TLS"]["peer_certificate_DER_size"] = 0
    receipt["timestamps"] = {
        "attempt_started_at": "later",
        "TLS_evidence_captured_at": "earlier",
        "response_headers_received_at": "before",
        "body_completed_at": "first",
    }
    receipt["evidence_scope"] = "anything"
    candidate._validate_receipt(receipt, raw)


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


def test_review_is_ascii_and_records_no_live_GET_body_or_values() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    boundary = _payload()["review_boundary"]
    assert boundary["reviewed_v3_files_edited"] is False
    assert boundary["live_GET_request_performed"] is False
    assert boundary["live_GET_response_body_accessed"] is False
    assert boundary["live_observation_or_FX_values_accessed"] is False
    assert not any(_payload()["preserved_authority"].values())
