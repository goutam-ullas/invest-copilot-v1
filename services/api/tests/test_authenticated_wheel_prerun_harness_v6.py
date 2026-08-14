from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

import scripts.run_authenticated_wheel_prerun_inventory_v6 as v6


class Reader:
    def __init__(self, *, failure: Exception | None = None):
        self.failure = failure
        self.calls = 0

    def hash_exact_executable(self):
        self.calls += 1
        if self.failure:
            raise self.failure
        return hashlib.sha256(b"runtime").hexdigest(), 7


class Durable:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.events: list[tuple] = []

    def create_once(self, leaf, raw):
        self.events.append(("create_once", leaf))
        if leaf in self.files:
            return False
        self.files[leaf] = raw
        return True

    def publish(self, stage, destination, raw):
        self.events.append(("publish", stage, destination))
        if destination in self.files:
            raise v6.PublicationError("destination exists")
        self.files[destination] = raw


def test_compiled_binding_is_new_and_exact():
    binding = v6.RunBinding()
    binding.validate()
    assert binding.run_id == "pilot-project_owner-wheel-prerun-v6-hash-only-001"
    assert binding.nonce == "3aadf5d832fa01334a10e9a3db0dd18a1f6248f810e5caa0a2b6f1bb04f298c3"
    assert binding.mode == "hash_only"
    assert "v4" not in binding.run_id


@pytest.mark.parametrize("updates", [
    {"run_id": "pilot-project_owner-wheel-prerun-v4-hash-only-001"},
    {"nonce": "0" * 64},
    {"mode": "runtime"},
])
def test_binding_substitution_fails_before_io(updates):
    reader = Reader()
    durable = Durable()
    with pytest.raises(v6.BindingError):
        v6.execute_hash_only_once(v6.RunBinding(**updates), reader, durable)
    assert reader.calls == 0
    assert durable.events == []


def test_hash_only_success_consumes_then_publishes_in_order():
    reader = Reader()
    durable = Durable()
    evidence_raw, receipt_raw = v6.execute_hash_only_once(v6.RunBinding(), reader, durable)
    evidence = json.loads(evidence_raw)
    receipt = json.loads(receipt_raw)
    assert evidence["status"] == "HASHED_NOT_EXECUTED"
    assert receipt["status"] == "COMPLETE"
    assert receipt["evidence_sha256"] == hashlib.sha256(evidence_raw).hexdigest()
    assert durable.events == [
        ("create_once", v6.authority_leaf(v6.RunBinding())),
        ("publish", ".runtime-hash-preflight.json.stage", v6.HASH_EVIDENCE_LEAF),
        ("publish", ".terminal-receipt.json.stage", v6.TERMINAL_RECEIPT_LEAF),
    ]
    assert reader.calls == 1


def test_replay_never_reads_target():
    durable = Durable()
    v6.execute_hash_only_once(v6.RunBinding(), Reader(), durable)
    replay = Reader()
    with pytest.raises(v6.AuthorityExhausted):
        v6.execute_hash_only_once(v6.RunBinding(), replay, durable)
    assert replay.calls == 0


def test_read_failure_consumes_and_publishes_failed_terminal():
    durable = Durable()
    reader = Reader(failure=v6.ReadError("synthetic identity race"))
    with pytest.raises(v6.ReadError):
        v6.execute_hash_only_once(v6.RunBinding(), reader, durable)
    failed = json.loads(durable.files[v6.TERMINAL_RECEIPT_LEAF])
    assert failed["status"] == "FAILED"
    assert failed["error"]["code"] == "EXECUTABLE_READ_FAILED"
    assert v6.authority_leaf(v6.RunBinding()) in durable.files


def test_directory_policy_rejects_non_owner_and_writable(monkeypatch):
    provisioner = v6.OsAnchoredProvisioner()
    for details in (
        SimpleNamespace(st_mode=0o40700, st_uid=999999),
        SimpleNamespace(st_mode=0o40770, st_uid=501),
        SimpleNamespace(st_mode=0o100600, st_uid=501),
    ):
        monkeypatch.setattr(v6.os, "fstat", lambda descriptor, value=details: value)
        monkeypatch.setattr(v6.os, "geteuid", lambda: 501)
        with pytest.raises(v6.ProvisioningError):
            provisioner._validate_directory(7, "synthetic")


def test_created_directory_entries_are_fsynced_in_their_parents(monkeypatch):
    events = []
    next_descriptor = iter((10, 11, 12, 13, 14))
    missing_once = {(12, "private"), (13, "authenticated-wheel-prerun-v6")}

    def fake_open(path, flags, mode=0o777, *, dir_fd=None):
        key = (dir_fd, path)
        events.append(("open", dir_fd, path))
        if key in missing_once:
            missing_once.remove(key)
            raise FileNotFoundError(path)
        return next(next_descriptor)

    monkeypatch.setattr(v6.os, "open", fake_open)
    monkeypatch.setattr(v6.os, "mkdir", lambda leaf, mode, *, dir_fd: events.append(("mkdir", dir_fd, leaf, mode)))
    monkeypatch.setattr(v6.os, "fsync", lambda descriptor: events.append(("fsync", descriptor)))
    monkeypatch.setattr(v6.os, "close", lambda descriptor: events.append(("close", descriptor)))
    monkeypatch.setattr(
        v6.os,
        "fstat",
        lambda descriptor: SimpleNamespace(st_mode=0o40700, st_uid=501),
    )
    monkeypatch.setattr(v6.os, "geteuid", lambda: 501)

    owned = v6.OsAnchoredProvisioner().provision()
    assert owned.descriptor == 14
    assert owned.created_parent and owned.created_root
    assert events.index(("mkdir", 12, "private", 0o700)) < events.index(("fsync", 12))
    assert events.index(("mkdir", 13, "authenticated-wheel-prerun-v6", 0o700)) < events.index(("fsync", 13))


def test_possibly_consumed_authority_failure_attempts_terminal_receipt():
    class FailingDurable(Durable):
        def create_once(self, leaf, raw):
            self.events.append(("create_once", leaf))
            raise v6.AuthorityCreationError(True, OSError("synthetic fsync failure"))

    durable = FailingDurable()
    with pytest.raises(v6.AuthorityCreationError):
        v6.execute_hash_only_once(v6.RunBinding(), Reader(), durable)
    assert durable.events[-1] == (
        "publish",
        ".terminal-receipt.json.stage",
        v6.TERMINAL_RECEIPT_LEAF,
    )
    assert json.loads(durable.files[v6.TERMINAL_RECEIPT_LEAF])["status"] == "FAILED"


def test_precreate_authority_failure_does_not_claim_terminal_output():
    class FailingDurable(Durable):
        def create_once(self, leaf, raw):
            raise v6.AuthorityCreationError(False, OSError("synthetic open failure"))

    durable = FailingDurable()
    with pytest.raises(v6.AuthorityCreationError):
        v6.execute_hash_only_once(v6.RunBinding(), Reader(), durable)
    assert durable.events == []
    assert durable.files == {}


def test_source_has_no_process_execution_surface():
    source = open(v6.__file__, encoding="ascii").read()
    assert "subprocess" not in source
    assert "execv" not in source
    assert "spawn" not in source
    assert "system(" not in source
