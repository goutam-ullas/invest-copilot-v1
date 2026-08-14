from __future__ import annotations

import inspect
import hashlib
import json
import os
import stat
from types import SimpleNamespace

import pytest

import scripts.inventory_authenticated_python_runtime_candidates_v7 as v7


class Governance:
    def __init__(self, review):
        self.review = review
        self.paths = []

    def read(self, path, expected_sha256=None):
        self.paths.append((path, expected_sha256))
        if path == v7.IMPLEMENTATION_REVIEW_PATH:
            return json.dumps(self.review, sort_keys=True, separators=(",", ":")).encode("ascii")
        return b"bound"


class Durable:
    def __init__(self, events):
        self.events = events
        self.files = {}

    def create_authority(self, raw):
        self.events.append("authority")
        if "authority" in self.files:
            return False
        self.files["authority"] = raw
        return True

    def publish(self, leaf, raw):
        self.events.append(("private", leaf))
        self.files[leaf] = raw


def clean_review(source_hash):
    return {
        "artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_implementation_independent_review",
        "owner_acceptance": {"path": v7.ACCEPTANCE_PATH, "sha256": v7.ACCEPTANCE_SHA256},
        "reviewed_files": {
            v7.SCRIPT_PATH: source_hash,
            v7.TEST_PATH: v7.TEST_SHA256,
        },
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    }


def install_clean(monkeypatch, records):
    events = []
    governance = Governance(clean_review("a" * 64))
    durable = Durable(events)
    monkeypatch.setattr(v7, "_current_source_sha256", lambda: "a" * 64)
    monkeypatch.setattr(v7, "ExactBindingReader", lambda: governance)
    monkeypatch.setattr(
        v7,
        "OutputProvisioner",
        lambda: events.append("construct_provisioner") or type(
            "Provisioner", (), {"provision": lambda self: events.append("provision") or v7.OwnedRoot(91)}
        )(),
    )
    monkeypatch.setattr(v7, "PrivateDurablePublisher", lambda root: events.append("construct_private") or durable)
    monkeypatch.setattr(
        v7,
        "CandidateInspector",
        lambda: events.append("construct_inspector") or type(
            "Inspector", (), {"inspect_all": lambda self: events.append("inspect") or records}
        )(),
    )
    monkeypatch.setattr(
        v7,
        "PublicResultPublisher",
        lambda: events.append("construct_public") or type(
            "Public", (), {"publish": lambda self, raw: events.append(("public", json.loads(raw)))}
        )(),
    )
    monkeypatch.setattr(v7.os, "close", lambda descriptor: events.append(("close", descriptor)))
    return events, governance, durable


def test_clean_gate_precedes_provision_and_candidate_inspection(monkeypatch):
    records = [
        {"candidate_path": v7.CANDIDATE_PATHS[0], "status": "MISSING"},
        {"candidate_path": v7.CANDIDATE_PATHS[1], "status": "ELIGIBLE", "sha256": "b" * 64, "size": 10},
    ]
    events, governance, durable = install_clean(monkeypatch, records)
    result = v7.run_once()
    assert result["eligible_count"] == 1
    assert governance.paths[-1][0] == v7.IMPLEMENTATION_REVIEW_PATH
    assert events[:6] == [
        "construct_provisioner", "provision", "construct_private", "authority",
        "construct_inspector", "inspect",
    ]
    assert ("close", 91) == events[-1]
    assert json.loads(durable.files[v7.PRIVATE_INVENTORY_LEAF])["records"] == records
    terminal = json.loads(durable.files[v7.TERMINAL_RECEIPT_LEAF])
    public_event = next(event for event in events if isinstance(event, tuple) and event[0] == "public")
    assert terminal["public_result_sha256"] == hashlib.sha256(
        json.dumps(public_event[1], sort_keys=True, separators=(",", ":")).encode("ascii")
    ).hexdigest()
    assert events.index(public_event) < events.index(("private", v7.TERMINAL_RECEIPT_LEAF))


@pytest.mark.parametrize("mutation", [
    lambda review: review.update(verdict="fail"),
    lambda review: review["severity_counts"].update(P2=1),
    lambda review: review["reviewed_files"].update({v7.TEST_PATH: "c" * 64}),
])
def test_review_failure_precedes_provision(monkeypatch, mutation):
    review = clean_review("a" * 64)
    mutation(review)
    monkeypatch.setattr(v7, "_current_source_sha256", lambda: "a" * 64)
    monkeypatch.setattr(v7, "ExactBindingReader", lambda: Governance(review))
    monkeypatch.setattr(v7, "OutputProvisioner", lambda: pytest.fail("provisioned"))
    with pytest.raises(v7.GovernanceError):
        v7.run_once()


def test_symlink_resolution_rejects_escapes_and_normalizes_relative_targets():
    assert v7._resolve_link("/opt/homebrew/bin/python3", "../opt/python/bin/python3") == "/opt/homebrew/opt/python/bin/python3"
    with pytest.raises(v7.CandidateRejected):
        v7._resolve_link("/opt/homebrew/bin/python3", "../../../private/secret")


def identity(mode, size=0, inode=7):
    return SimpleNamespace(
        st_mode=mode,
        st_size=size,
        st_dev=3,
        st_ino=inode,
        st_mtime_ns=11,
        st_ctime_ns=13,
    )


def test_symlink_cycle_and_hop_limit_are_rejected(monkeypatch):
    symlink = identity(stat.S_IFLNK | 0o777)
    monkeypatch.setattr(v7.os, "lstat", lambda path: symlink)
    links = {
        v7.CANDIDATE_PATHS[0]: "/opt/homebrew/bin/loop",
        "/opt/homebrew/bin/loop": v7.CANDIDATE_PATHS[0],
    }
    monkeypatch.setattr(v7.os, "readlink", lambda path: links[path])
    with pytest.raises(v7.CandidateRejected, match="cycle"):
        v7.CandidateInspector().inspect_one(v7.CANDIDATE_PATHS[0])

    monkeypatch.setattr(
        v7.os,
        "readlink",
        lambda path: f"/opt/homebrew/bin/hop-{int(path.rsplit('-', 1)[-1]) + 1}" if "hop-" in path else "/opt/homebrew/bin/hop-1",
    )
    with pytest.raises(v7.CandidateRejected, match="hop limit"):
        v7.CandidateInspector().inspect_one(v7.CANDIDATE_PATHS[0])


def test_terminal_size_limit_and_symlink_identity_race_precede_open(monkeypatch):
    calls = []
    monkeypatch.setattr(v7.os, "lstat", lambda path: identity(stat.S_IFREG | 0o500, v7.MAX_HASH_BYTES + 1))
    monkeypatch.setattr(v7.os, "open", lambda *args, **kwargs: calls.append("open"))
    with pytest.raises(v7.CandidateRejected, match="bounded regular"):
        v7.CandidateInspector().inspect_one(v7.CANDIDATE_PATHS[0])
    assert calls == []

    states = iter((identity(stat.S_IFLNK | 0o777, inode=7), identity(stat.S_IFLNK | 0o777, inode=8)))
    monkeypatch.setattr(v7.os, "lstat", lambda path: next(states))
    monkeypatch.setattr(v7.os, "readlink", lambda path: "/opt/homebrew/bin/python-real")
    with pytest.raises(v7.CandidateRejected, match="identity changed"):
        v7.CandidateInspector().inspect_one(v7.CANDIDATE_PATHS[0])


def test_terminal_hash_uses_no_follow_and_rechecks_identity(monkeypatch):
    details = identity(stat.S_IFREG | 0o500, 3)
    events = []
    monkeypatch.setattr(v7.os, "lstat", lambda path: details)
    monkeypatch.setattr(v7.os, "open", lambda path, flags: events.append(("open", path, flags)) or 17)
    monkeypatch.setattr(v7.os, "fstat", lambda descriptor: details)
    monkeypatch.setattr(v7.os, "read", lambda descriptor, size: b"abc")
    monkeypatch.setattr(v7.os, "close", lambda descriptor: events.append(("close", descriptor)))
    result = v7.CandidateInspector().inspect_one(v7.CANDIDATE_PATHS[0])
    assert result["sha256"] == hashlib.sha256(b"abc").hexdigest()
    assert events[0][2] == os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    assert events[-1] == ("close", 17)


def test_publication_failure_prevents_complete_terminal(monkeypatch):
    records = [{"candidate_path": path, "status": "MISSING"} for path in v7.CANDIDATE_PATHS]
    events, _, durable = install_clean(monkeypatch, records)

    class FailingPublic:
        def publish(self, raw):
            events.append("public_failure")
            raise v7.PublicationError("synthetic public failure")

    monkeypatch.setattr(v7, "PublicResultPublisher", FailingPublic)
    with pytest.raises(v7.PublicationError):
        v7.run_once()
    terminal = json.loads(durable.files[v7.TERMINAL_RECEIPT_LEAF])
    assert terminal["status"] == "FAILED"
    assert terminal["error"]["code"] == "PUBLICATION_FAILED"


def test_public_stage_is_cleaned_and_fsynced_after_write_failure(monkeypatch):
    descriptors = iter((1, 2, 3, 4))
    events = []
    monkeypatch.setattr(v7.os, "open", lambda *args, **kwargs: next(descriptors))
    monkeypatch.setattr(v7.os, "fstat", lambda descriptor: SimpleNamespace(st_mode=0o40700, st_uid=501))
    monkeypatch.setattr(v7.os, "geteuid", lambda: 501)
    monkeypatch.setattr(v7.os, "write", lambda descriptor, raw: (_ for _ in ()).throw(OSError("synthetic write")))
    monkeypatch.setattr(v7.os, "close", lambda descriptor: events.append(("close", descriptor)))
    monkeypatch.setattr(v7.os, "unlink", lambda leaf, *, dir_fd: events.append(("unlink", dir_fd, leaf)))
    monkeypatch.setattr(v7.os, "fsync", lambda descriptor: events.append(("fsync", descriptor)))
    with pytest.raises(v7.PublicationError):
        v7.PublicResultPublisher().publish(b"result")
    assert ("unlink", 3, ".fund-authenticated-python-runtime-candidate-inventory-v7-result.stage") in events
    assert ("fsync", 3) in events


def test_public_cleanup_never_targets_ancestor_before_stage_creation(monkeypatch):
    events = []
    monkeypatch.setattr(v7.os, "open", lambda *args, **kwargs: 1)
    monkeypatch.setattr(v7.os, "fstat", lambda descriptor: SimpleNamespace(st_mode=0o40777, st_uid=501))
    monkeypatch.setattr(v7.os, "geteuid", lambda: 501)
    monkeypatch.setattr(v7.os, "close", lambda descriptor: events.append(("close", descriptor)))
    monkeypatch.setattr(v7.os, "unlink", lambda leaf, *, dir_fd: events.append(("unlink", dir_fd, leaf)))
    with pytest.raises(v7.PublicationError, match="untrusted directory"):
        v7.PublicResultPublisher().publish(b"result")
    assert not any(event[0] == "unlink" for event in events)


def test_exact_candidate_surface_and_no_process_execution():
    assert len(v7.CANDIDATE_PATHS) == 8
    assert len(set(v7.CANDIDATE_PATHS)) == 8
    assert not inspect.signature(v7.run_once).parameters
    assert not inspect.signature(v7.main).parameters
    source = open(v7.__file__, encoding="ascii").read()
    for forbidden in ("subprocess", "execv", "spawn", "system(", "listdir", "scandir", "environ", "getenv"):
        assert forbidden not in source
