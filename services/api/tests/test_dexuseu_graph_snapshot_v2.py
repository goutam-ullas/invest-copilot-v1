from __future__ import annotations

import json
import os
import stat
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_graph_snapshot_v2 as policy


def _raw(*, last: date = policy.END) -> bytes:
    dates = []
    cursor = policy.START
    while cursor <= last:
        if cursor.weekday() < 5:
            dates.append(cursor)
        cursor += timedelta(days=1)
    return ("observation_date,DEXUSEU\n" + "".join(f"{item.isoformat()},1.1\n" for item in dates)).encode()


def _config(tmp_path: Path, batch: str = "dexuseu-graph-20260731-a1") -> policy.SnapshotConfig:
    base = tmp_path / ".fund-account-truth"
    base.mkdir(mode=0o700)
    return policy.SnapshotConfig("owner_one", base.resolve(), batch)


def _governance() -> dict:
    return {"review_sha256": "a" * 64, "review_validator_sha256": "b" * 64, "package_sha256s": {"contract": "c" * 64, "implementation": "d" * 64, "tests": "e" * 64, "v1_independent_review": policy.V1_REVIEW_SHA256}}


def _receipt(raw: bytes) -> dict:
    parsed = policy.urlsplit(policy.SOURCE_URL)
    headers = {name: None for name in policy.SELECTED_HEADERS}
    headers["content-type"] = "text/csv"
    return {"request": {"method": "GET", "scheme": "https", "host": "fred.stlouisfed.org", "port": 443, "target": parsed.path + "?" + parsed.query, "final_url": policy.SOURCE_URL}, "response": {"status": 200, "reason": "OK", "selected_headers": headers, "body_size": len(raw), "body_sha256": policy._sha(raw), "read_complete": True}, "TLS": {"version": "TLSv1.3", "cipher": "TLS_AES_256_GCM_SHA384", "peer_certificate_sha256": "f" * 64, "hostname_verified_by_default_context": True}, "attempt_started_at": "2026-08-08T12:00:00.000000Z", "evidence_scope": "secret_free_local_attempt_evidence_not_remote_nonrepudiation"}


def test_contract_binds_v1_review_semantics_and_zero_authority():
    contract = policy.load_contract()
    assert contract["predecessor_review"]["sha256"] == policy.V1_REVIEW_SHA256
    assert contract["source"]["exact_url"] == policy.SOURCE_URL
    assert contract["response"]["minimum_eligible_dates"] == 6500
    assert not any(contract["authority"].values())


@pytest.mark.parametrize("batch", ["dexuseu-graph-20260731-../escape", "dexuseu-graph-20260731-a/b", "dexuseu-graph-20260731-a_b", "dexuseu-graph-20260731-", "dexuseu-graph-20260731-A"])
def test_batch_id_rejects_traversal_separators_and_nonexact_grammar(tmp_path, batch):
    with pytest.raises(ValueError, match="batch"):
        _config(tmp_path, batch).validate()


def test_parser_enforces_complete_exact_calendar():
    result = policy.parse_official_csv(_raw())
    assert result["eligible_count"] >= policy.MIN_ELIGIBLE
    assert result["first_eligible_date"] == "1999-01-04"
    assert result["last_eligible_date"] == "2026-07-31"
    assert "1.1" not in repr(result)


def test_parser_rejects_sparse_short_wrong_anchors_and_large_gaps():
    with pytest.raises(ValueError, match="completeness"):
        policy.parse_official_csv(b"observation_date,DEXUSEU\n1999-01-04,1.1\n")
    raw = _raw().replace(b"1999-01-04,1.1\n", b"", 1)
    with pytest.raises(ValueError, match="first eligible"):
        policy.parse_official_csv(raw)
    with pytest.raises(ValueError, match="last eligible"):
        policy.parse_official_csv(_raw(last=date(2026, 7, 20)))
    lines = _raw().splitlines()
    gap_start = lines.index(b"2020-01-02,1.1")
    gap_end = lines.index(b"2020-01-13,1.1")
    with pytest.raises(ValueError, match="gap"):
        policy.parse_official_csv(b"\n".join(lines[:gap_start] + lines[gap_end:]) + b"\n")


def test_parser_rejects_duplicate_out_of_order_future_and_invalid_values():
    raw = _raw()
    first = raw.splitlines()[1]
    with pytest.raises(ValueError, match="duplicated"):
        policy.parse_official_csv(raw.replace(first + b"\n", first + b"\n" + first + b"\n", 1))
    with pytest.raises(ValueError, match="frozen"):
        policy.parse_official_csv(raw.replace(b"2026-07-31,1.1", b"2026-08-01,1.1"))
    with pytest.raises(ValueError, match="value"):
        policy.parse_official_csv(raw.replace(b",1.1\n", b",NaN\n", 1))


def test_future_review_module_is_mandatory_and_review_json_alone_cannot_unlock(tmp_path):
    (tmp_path / policy.REVIEW_REL.parent).mkdir(parents=True)
    (tmp_path / policy.REVIEW_REL).write_text(json.dumps({"verdict": True}))
    with pytest.raises((FileNotFoundError, PermissionError)):
        policy.owner_acceptance_preflight("owner_one", tmp_path)


def test_strict_review_result_must_be_exact(monkeypatch, tmp_path):
    for relative, content in [(policy.CONTRACT_REL, b"c"), (policy.IMPLEMENTATION_REL, b"i"), (policy.TESTS_REL, b"t"), (policy.V1_REVIEW_REL, b"bad"), (policy.REVIEW_REL, b"{}"), (policy.REVIEW_VALIDATOR_REL, b"def validate_review(payload, repo_root): return {'valid': True}\n")]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    monkeypatch.setattr(policy, "V1_REVIEW_SHA256", policy._sha(b"bad"))
    with pytest.raises(PermissionError, match="verdict"):
        policy._load_validated_review(tmp_path)


def test_transport_receipt_rejects_octet_stream_and_forged_tls():
    raw = _raw()
    receipt = _receipt(raw)
    receipt["response"]["selected_headers"]["content-type"] = "application/octet-stream"
    with pytest.raises(ValueError, match="content type"):
        policy._validate_transport_receipt(receipt, raw)
    receipt = _receipt(raw)
    receipt["TLS"]["peer_certificate_sha256"] = "asserted-not-a-certificate-hash"
    with pytest.raises(ValueError, match="TLS"):
        policy._validate_transport_receipt(receipt, raw)


def test_atomic_publish_never_replaces_existing_destination(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    (parent / "source").mkdir()
    (parent / "destination").mkdir()
    marker = parent / "destination" / "marker"
    marker.write_text("unchanged")
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(FileExistsError):
            policy._rename_noreplace(fd, "source", "destination")
    finally:
        os.close(fd)
    assert marker.read_text() == "unchanged"
    assert (parent / "source").is_dir()


def test_seal_is_digest_named_private_verifiable_and_detects_rebinding(tmp_path):
    config = _config(tmp_path)
    raw = _raw()
    governance = _governance()
    result = policy._seal(config, raw, _receipt(raw), governance, "9" * 64)
    root = config.private_truth_base / config.owner_profile_id / "market-data" / "dexuseu-graph-v2" / result["directory_name"]
    assert root.name == "sha256-" + result["root_digest"]
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(item.stat().st_mode) == 0o600 for item in root.iterdir())
    verified = policy.verify_published(root, expected_root_digest=result["root_digest"], expected_owner=config.owner_profile_id, expected_batch=config.retrieval_batch_id, expected_governance=governance, expected_acceptance_sha="9" * 64)
    assert verified["valid"] and not verified["trades_authorized"]
    attestation = root / "attestation.json"
    changed = json.loads(attestation.read_text())
    changed["eligible_observation_count"] += 1
    attestation.write_bytes(policy._canonical(changed) + b"\n")
    with pytest.raises(ValueError):
        policy.verify_published(root, expected_root_digest=result["root_digest"], expected_owner=config.owner_profile_id, expected_batch=config.retrieval_batch_id, expected_governance=governance, expected_acceptance_sha="9" * 64)


def test_seal_rejects_insecure_root_mode(tmp_path):
    config = _config(tmp_path)
    os.chmod(config.private_truth_base, 0o755)
    raw = _raw()
    with pytest.raises(PermissionError, match="mode"):
        policy._seal(config, raw, _receipt(raw), _governance(), "9" * 64)


def test_failed_write_cleans_staging(monkeypatch, tmp_path):
    config = _config(tmp_path)
    raw = _raw()
    original = policy._write_file
    calls = 0
    def fail_second(fd, name, payload):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("interrupted")
        original(fd, name, payload)
    monkeypatch.setattr(policy, "_write_file", fail_second)
    with pytest.raises(OSError, match="interrupted"):
        policy._seal(config, raw, _receipt(raw), _governance(), "9" * 64)
    product = config.private_truth_base / config.owner_profile_id / "market-data" / "dexuseu-graph-v2"
    assert not [item for item in product.iterdir() if item.name.startswith("txn-")]


def test_execute_does_not_get_without_review_and_owner_acceptance(monkeypatch, tmp_path):
    called = False
    def fetch():
        nonlocal called
        called = True
        raise AssertionError("GET must remain closed")
    monkeypatch.setattr(policy, "_fetch_official_csv", fetch)
    with pytest.raises((FileNotFoundError, PermissionError)):
        policy.execute(_config(tmp_path), repo_root=tmp_path)
    assert called is False
