from __future__ import annotations

import copy
import json
import os
from datetime import date, datetime, timedelta, timezone
from email.message import Message
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_graph_snapshot_v3 as policy


def _weekdays() -> list[date]:
    result = []
    cursor = policy.START
    while cursor <= policy.END:
        if cursor.weekday() < 5:
            result.append(cursor)
        cursor += timedelta(days=1)
    return result


def _raw(dates: list[date] | None = None) -> bytes:
    values = dates or _weekdays()
    return ("observation_date,DEXUSEU\n" + "".join(f"{item.isoformat()},1.1\n" for item in values)).encode()


def _config(tmp_path: Path) -> policy.SnapshotConfig:
    root = tmp_path / ".fund-account-truth"
    root.mkdir(mode=0o700)
    return policy.SnapshotConfig("owner_one", root.resolve(), "dexuseu-graph-20260731-final", "attempt-0123456789abcdef")


def _governance() -> dict:
    return {"accepted_review_sha256": "a" * 64, "review_validator_sha256": "b" * 64, "package_sha256s": {"contract": "c" * 64}}


def _receipt(raw: bytes) -> dict:
    parsed = policy.urlsplit(policy.SOURCE_URL)
    header_items = [["Content-Type", "text/csv"], ["Content-Length", str(len(raw))]]
    selected = [[name, "text/csv" if name == "content-type" else str(len(raw)) if name == "content-length" else None] for name in policy.SELECTED_HEADERS]
    return {"request": {"method": "GET", "scheme": "https", "host": parsed.hostname, "port": 443, "target": parsed.path + "?" + parsed.query, "final_url": policy.SOURCE_URL, "headers": {"Accept": "text/csv, application/csv", "User-Agent": "invest-copilot-research/3"}}, "response": {"status": 200, "reason": "OK", "header_items": header_items, "header_items_sha256": policy._sha(policy._canonical(header_items)), "selected_headers": selected, "selected_headers_sha256": policy._sha(policy._canonical(selected)), "body_size": len(raw), "body_sha256": policy._sha(raw), "read_complete": True}, "TLS": {"version": "TLSv1.3", "cipher": "TLS_AES_256_GCM_SHA384", "peer_certificate_sha256": "f" * 64, "peer_certificate_DER_size": 128, "hostname_verified_by_default_context": True}, "timestamps": {"attempt_started_at": "2026-08-08T10:00:00Z", "TLS_evidence_captured_at": "2026-08-08T10:00:01Z", "response_headers_received_at": "2026-08-08T10:00:02Z", "body_completed_at": "2026-08-08T10:00:03Z"}, "evidence_scope": "local_verified_transport_evidence_not_remote_nonrepudiation"}


def test_contract_binds_exact_v2_review_versioned_query_and_zero_authority():
    value = policy.load_contract()
    assert value["predecessor_review"]["sha256"] == policy.V2_REVIEW_SHA256
    assert "revision_date=2026-08-07" in value["source"]["exact_url"]
    assert "vintage_date=2026-08-07" in value["source"]["exact_url"]
    assert not any(value["authority"].values())


def test_complete_weekday_fixture_passes_without_values_outward():
    result = policy.parse_official_csv(_raw())
    assert result["eligible_count"] >= 6900
    assert result["absent_expected_weekday_count"] == 0
    assert result["first_eligible_date"] == "1999-01-04"
    assert "1.1" not in repr(result)


def test_prior_every_twentieth_weekday_359_deletion_is_reproduced_and_rejected():
    weekdays = _weekdays()
    deleted = {item for index, item in enumerate(weekdays) if index % 20 == 0 and item not in {policy.START, policy.END}}
    assert len(deleted) == 359
    attacked = [item for item in weekdays if item not in deleted]
    with pytest.raises(ValueError, match="6900 completeness"):
        policy.parse_official_csv(_raw(attacked))


def test_month_density_gap_endpoints_weekends_and_order_fail_closed():
    weekdays = _weekdays()
    month = [item for item in weekdays if item.year == 2010 and item.month == 6]
    removed = set(month[::3])
    attacked = [item for item in weekdays if item not in removed]
    with pytest.raises(ValueError, match="interior month"):
        policy.parse_official_csv(_raw(attacked))
    attacked = [item for item in weekdays if not date(2018, 1, 2) <= item <= date(2018, 1, 12)]
    with pytest.raises(ValueError, match="gap"):
        policy.parse_official_csv(_raw(attacked))
    with pytest.raises(ValueError, match="first eligible"):
        policy.parse_official_csv(_raw(weekdays[1:]))
    weekend = copy.copy(weekdays)
    weekend.insert(1, date(1999, 1, 9))
    with pytest.raises(ValueError, match="weekday"):
        policy.parse_official_csv(_raw(weekend))


def test_validator_bytes_are_hashed_before_execution(tmp_path):
    config = _config(tmp_path)
    review = tmp_path / policy.REVIEW_REL
    validator = tmp_path / policy.REVIEW_VALIDATOR_REL
    review.parent.mkdir(parents=True)
    validator.parent.mkdir(parents=True)
    marker = tmp_path / "marker"
    review.write_text("{}")
    validator.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\ndef validate_review(payload, repo_root): return {{}}\n")
    acceptance = {"accepted_review_sha256": policy._sha(b"{}"), "review_validator_sha256": "0" * 64, "package_sha256s": {}}
    with pytest.raises(PermissionError, match="exact bytes"):
        policy._authenticate_and_validate_review(acceptance, tmp_path)
    assert not marker.exists()


def _install_pending_token(config: policy.SnapshotConfig, acceptance_raw: bytes) -> Path:
    directory = config.private_truth_base / config.owner_profile_id / "authorizations" / "dexuseu-graph-v3"
    directory.mkdir(parents=True, mode=0o700)
    for parent in [config.private_truth_base / config.owner_profile_id, config.private_truth_base / config.owner_profile_id / "authorizations", directory]:
        os.chmod(parent, 0o700)
    token = directory / f"pending-{config.attempt_id}.token"
    token.write_bytes(policy._canonical(policy.private_token_preflight(config, acceptance_raw)) + b"\n")
    os.chmod(token, 0o600)
    return token


def test_one_shot_token_is_consumed_atomically_and_never_reusable(tmp_path):
    config = _config(tmp_path)
    acceptance_raw = b"accepted\n"
    pending = _install_pending_token(config, acceptance_raw)
    attempt_fd = policy._consume_one_shot(config, acceptance_raw)
    os.close(attempt_fd)
    consumed = pending.with_name(f"consumed-{config.attempt_id}.token")
    assert consumed.exists() and not pending.exists()
    with pytest.raises((FileNotFoundError, FileExistsError, PermissionError)):
        policy._consume_one_shot(config, acceptance_raw)


class _Socket:
    def version(self): return "TLSv1.3"
    def cipher(self): return ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)
    def getpeercert(self, binary_form=False): return b"certificate" if binary_form else {}


class _Response:
    status, reason, length = 200, "OK", 0
    def __init__(self, raw):
        self.raw = raw
        self.headers = Message()
        self.headers["Content-Type"] = "text/csv"
        self.headers["Content-Length"] = str(len(raw))
    def read(self, limit): return self.raw


def test_transport_connects_and_captures_TLS_before_request_without_close_header(monkeypatch):
    events = []
    raw = _raw()
    class Connection:
        sock = None
        def __init__(self, *args, **kwargs): pass
        def connect(self):
            events.append("connect")
            self.sock = _Socket()
        def request(self, method, target, headers):
            assert self.sock is not None
            assert "Connection" not in headers
            events.append("request")
        def getresponse(self):
            events.append("response")
            return _Response(raw)
        def close(self): events.append("close")
    monkeypatch.setattr(policy.http.client, "HTTPSConnection", Connection)
    fetched, receipt = policy._fetch_official_csv()
    assert fetched == raw
    assert events[:3] == ["connect", "request", "response"]
    assert receipt["TLS"]["peer_certificate_sha256"] == policy._sha(b"certificate")


def test_descriptor_relative_publication_verification_and_recovery(tmp_path):
    config = _config(tmp_path)
    raw = _raw()
    receipt = _receipt(raw)
    governance = _governance()
    acceptance_raw = b"accepted\n"
    _install_pending_token(config, acceptance_raw)
    attempt_fd = policy._consume_one_shot(config, acceptance_raw)
    digest = policy._seal(config, raw, receipt, governance, "9" * 64)
    policy._record_state(attempt_fd, "030-published.json", {"state": "published", "root_digest": digest})
    os.close(attempt_fd)
    result = policy.verify_published(config, digest, governance, "9" * 64)
    assert result["valid"] and not result["trades_authorized"]
    recovered = policy.recover_published(config, digest, governance, "9" * 64)
    assert recovered == result
    root = config.private_truth_base / config.owner_profile_id / "market-data" / "dexuseu-graph-v3" / f"sha256-{digest}"
    attestation = root / "attestation.json"
    changed = json.loads(attestation.read_text())
    changed["eligible_count"] += 1
    attestation.write_bytes(policy._canonical(changed) + b"\n")
    with pytest.raises(ValueError):
        policy.verify_published(config, digest, governance, "9" * 64)


def test_execution_never_reaches_network_without_exact_gate_and_token(monkeypatch, tmp_path):
    called = False
    def fetch():
        nonlocal called
        called = True
        raise AssertionError("network must remain closed")
    monkeypatch.setattr(policy, "_fetch_official_csv", fetch)
    with pytest.raises((FileNotFoundError, PermissionError)):
        policy.execute(_config(tmp_path), repo_root=tmp_path, now=datetime(2026, 8, 8, tzinfo=timezone.utc))
    assert called is False
