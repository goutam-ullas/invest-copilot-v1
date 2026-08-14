from __future__ import annotations

from dataclasses import replace
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

import scripts.run_authenticated_wheel_prerun_inventory_v4 as harness_v4

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import canonical_bytes
from scripts.authenticated_wheel_prerun_live_adapter_v3 import (
    FileIdentity,
    RUNTIME_FIXED_ARGV,
    VerifiedExecutable,
    VerifiedExecutionRequest,
)
from scripts.run_authenticated_wheel_prerun_inventory_v4 import (
    ACCEPTANCE_SHA256,
    AtomicPublisher,
    AuthorityConsumptionError,
    CONFIG_SHA256,
    DurableOneShotAuthority,
    FileIdentityError,
    FileTypeError,
    HASH_EVIDENCE_LEAF,
    MAX_EXECUTABLE_BYTES,
    OUTPUT_ROOT,
    PathPolicyError,
    PosixLowLevelReadOperations,
    PublicationError,
    ReadLimitError,
    RUNTIME_EXECUTABLE_PATH,
    TRUSTED_NONCE,
    TRUSTED_RUN_ID,
    RunAuthorityAbsent,
    RunAuthorityExhausted,
    RunAuthorityInvalid,
    RunBinding,
    RuntimeExecutionError,
    TERMINAL_RECEIPT_LEAF,
    VerifiedDescriptorRuntimeExecutor,
    compiled_launcher_paths,
    execute_compiled_hash_only_once,
    execute_dormant_hash_only_once,
    _derive_binding_nonce,
    hash_executable,
    hash_only_evidence,
    main,
    terminal_receipt,
)


def identity(size: int, *, mode: int = stat.S_IFREG | 0o500, inode: int = 7):
    return SimpleNamespace(
        st_mode=mode,
        st_size=size,
        st_dev=3,
        st_ino=inode,
        st_mtime_ns=11,
        st_ctime_ns=13,
    )


class ReadModel:
    def __init__(self, raw=b"abc", *, before=None, opened=None, after=None):
        self.raw = raw
        self.before = before or identity(len(raw))
        self.opened = opened or self.before
        self.after = after or self.opened
        self.offset = 0
        self.events = []
        self.closed = False
        self.long_read = False
        self.fail_close = False
        self.execute_calls = 0

    def lstat(self, path):
        self.events.append(("lstat", path))
        return self.before if len([e for e in self.events if e[0] == "lstat"]) == 1 else self.after

    def open(self, path, flags, mode=0):
        self.events.append(("open", path, flags, mode))
        return 19

    def fstat(self, descriptor):
        self.events.append(("fstat", descriptor))
        return self.opened if len([e for e in self.events if e[0] == "fstat"]) == 1 else self.after

    def read(self, descriptor, size):
        self.events.append(("read", descriptor, size))
        if self.long_read:
            return b"x" * (size + 1)
        result = self.raw[self.offset:self.offset + size]
        self.offset += len(result)
        return result

    def close(self, descriptor):
        self.events.append(("close", descriptor))
        self.closed = True
        if self.fail_close:
            raise OSError("synthetic close failure")

    def execute(self, request):
        self.execute_calls += 1
        raise AssertionError("runtime execution is forbidden")


class DurableModel:
    def __init__(self):
        self.events = []
        self.files = {}
        self.open_names = {}
        self.next_handle = 1
        self.fail_at = None
        self.event_counts = {}

    def _event(self, *event):
        self.events.append(event)
        self.event_counts[event[0]] = self.event_counts.get(event[0], 0) + 1
        occurrence = self.event_counts[event[0]]
        failures = (
            set(self.fail_at)
            if isinstance(self.fail_at, (tuple, list, set, frozenset))
            else {self.fail_at}
        )
        if event[0] in failures or f"{event[0]}:{occurrence}" in failures:
            raise OSError(f"synthetic {event[0]} failure")

    def open_exclusive(self, directory, leaf):
        self._event("open_exclusive", directory, leaf)
        key = (directory, leaf)
        if key in self.files or leaf in self.open_names.values():
            raise FileExistsError(leaf)
        handle = self.next_handle
        self.next_handle += 1
        self.open_names[handle] = leaf
        self.files[key] = b""
        return handle

    def write_all(self, handle, raw):
        self._event("write", handle, raw)
        leaf = self.open_names[handle]
        self.files[(OUTPUT_ROOT, leaf)] = raw

    def fsync_file(self, handle):
        self._event("fsync_file", handle)

    def close(self, handle):
        self._event("close", handle)
        self.open_names.pop(handle, None)

    def fsync_directory(self, directory):
        self._event("fsync_directory", directory)

    def rename_no_replace(self, directory, source, destination):
        self._event("rename_no_replace", directory, source, destination)
        source_key = (directory, source)
        destination_key = (directory, destination)
        if destination_key in self.files:
            raise FileExistsError(destination)
        self.files[destination_key] = self.files.pop(source_key)

    def unlink(self, directory, leaf):
        self._event("unlink", directory, leaf)
        self.files.pop((directory, leaf), None)


def binding(**updates):
    values = dict(
        run_id=TRUSTED_RUN_ID,
        acceptance_sha256=ACCEPTANCE_SHA256,
        config_sha256=CONFIG_SHA256,
        mode="hash_only",
    )
    values.update(updates)
    if "nonce" not in updates:
        values["nonce"] = TRUSTED_NONCE
    return RunBinding(**values)


def authority_leaf():
    digest = hashlib.sha256(TRUSTED_RUN_ID.encode()).hexdigest()
    return f"authority-{digest}.json"


def verified_request(handle=19, **updates):
    executable = VerifiedExecutable(
        handle=handle,
        identity_before_open=FileIdentity(stat.S_IFREG | 0o500, 3, 3, 7),
        identity_after_open=FileIdentity(stat.S_IFREG | 0o500, 3, 3, 7),
        identity_after_hash=FileIdentity(stat.S_IFREG | 0o500, 3, 3, 7),
        sha256="a" * 64,
    )
    values = dict(
        executable=executable,
        argv=RUNTIME_FIXED_ARGV,
        environment=(),
        inherit_environment=False,
        close_inherited_descriptors=True,
        deadline_ms=5000,
        max_output_bytes=4096,
    )
    values.update(updates)
    return VerifiedExecutionRequest(**values)


def test_compiled_bindings_are_exact_and_inert():
    assert compiled_launcher_paths() == {
        "acceptance_path": "docs/fund/fund-authenticated-wheel-inventory-prerun-harness-v4-owner-acceptance-2026-08-10.json",
        "acceptance_sha256": ACCEPTANCE_SHA256,
        "config_path": "services/api/config/fund_execution/pilot_project_owner_wheel_prerun_inventory_v3.json",
        "config_sha256": CONFIG_SHA256,
        "mode": "hash_only",
        "nonce": TRUSTED_NONCE,
        "output_root": OUTPUT_ROOT,
        "run_id": TRUSTED_RUN_ID,
    }


def test_compiled_nonce_is_the_once_derived_canonical_literal():
    assert _derive_binding_nonce(TRUSTED_RUN_ID) == TRUSTED_NONCE


def test_argument_free_main_fails_before_any_operation():
    with pytest.raises(RunAuthorityAbsent, match="separate exact run acceptance"):
        main()


def test_wrapper_and_main_construct_nothing(monkeypatch):
    calls = []

    def forbidden(name):
        def invoke(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"constructed {name}")
        return invoke

    for name in (
        "OsReadSyscalls",
        "OsDurableFileSyscalls",
        "RunBinding",
        "DurableOneShotAuthority",
        "AtomicPublisher",
        "execute_dormant_hash_only_once",
    ):
        monkeypatch.setattr(harness_v4, name, forbidden(name))

    with pytest.raises(RunAuthorityAbsent, match="successor implementation"):
        harness_v4.execute_compiled_hash_only_once()
    with pytest.raises(RunAuthorityAbsent, match="separate exact run acceptance"):
        harness_v4.main()
    assert calls == []


def test_production_wrapper_is_not_exported_but_dormant_injection_is():
    assert "execute_compiled_hash_only_once" not in harness_v4.__all__
    assert "execute_dormant_hash_only_once" in harness_v4.__all__


def test_posix_reader_uses_exact_no_follow_flags():
    model = ReadModel()
    operations = PosixLowLevelReadOperations(model, binding())
    handle = operations.open_no_follow("/exact/file")
    assert handle == 19
    event = model.events[-1]
    assert event[:2] == ("open", "/exact/file")
    assert event[2] == os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    assert event[3] == 0


@pytest.mark.parametrize("bad", [-1, "19", None, True])
def test_posix_reader_rejects_invalid_descriptors(bad):
    operations = PosixLowLevelReadOperations(ReadModel(), binding())
    with pytest.raises(Exception, match="descriptor contract"):
        operations.fstat(bad)


def test_posix_reader_rejects_long_syscall_read():
    model = ReadModel()
    model.long_read = True
    operations = PosixLowLevelReadOperations(model, binding())
    with pytest.raises(Exception, match="read result contract"):
        operations.read(19, 2)


def test_hash_only_hashes_exact_bytes_and_never_executes():
    model = ReadModel(b"runtime-bytes")
    trusted = binding()
    evidence, opened = hash_only_evidence(
        PosixLowLevelReadOperations(model, trusted), RUNTIME_EXECUTABLE_PATH, trusted
    )
    assert evidence["status"] == "HASHED_NOT_EXECUTED"
    assert evidence["executable_sha256"] == __import__("hashlib").sha256(b"runtime-bytes").hexdigest()
    assert opened.handle == 19
    assert not model.closed
    assert not any(event[0] in {"execute", "spawn", "subprocess"} for event in model.events)


def test_hash_only_rejects_relative_path_without_reads():
    model = ReadModel()
    trusted = binding()
    with pytest.raises(PathPolicyError):
        hash_executable(PosixLowLevelReadOperations(model, trusted), "runtime/python", trusted)
    assert model.events == []


def test_hash_rejects_symlink_and_nonregular_before_open():
    for mode in (stat.S_IFLNK | 0o777, stat.S_IFDIR | 0o700):
        model = ReadModel(before=identity(3, mode=mode))
        trusted = binding()
        with pytest.raises(FileTypeError):
            hash_executable(PosixLowLevelReadOperations(model, trusted), RUNTIME_EXECUTABLE_PATH, trusted)
        assert [event[0] for event in model.events] == ["lstat"]


def test_hash_rejects_oversize_before_open():
    model = ReadModel(before=identity(MAX_EXECUTABLE_BYTES + 1))
    trusted = binding()
    with pytest.raises(ReadLimitError):
        hash_executable(PosixLowLevelReadOperations(model, trusted), RUNTIME_EXECUTABLE_PATH, trusted)
    assert [event[0] for event in model.events] == ["lstat"]


def test_hash_rejects_short_read_and_closes_descriptor():
    model = ReadModel(b"ab", before=identity(3), opened=identity(3), after=identity(3))
    trusted = binding()
    with pytest.raises(FileIdentityError):
        hash_executable(PosixLowLevelReadOperations(model, trusted), RUNTIME_EXECUTABLE_PATH, trusted)
    assert model.closed


def test_hash_rejects_path_or_descriptor_race_and_closes():
    before = identity(3, inode=7)
    changed = identity(3, inode=8)
    model = ReadModel(b"abc", before=before, opened=before, after=changed)
    trusted = binding()
    with pytest.raises(FileIdentityError):
        hash_executable(PosixLowLevelReadOperations(model, trusted), RUNTIME_EXECUTABLE_PATH, trusted)
    assert model.closed


def test_authority_receipt_is_canonical_durable_and_single_use():
    filesystem = DurableModel()
    trusted = binding()
    authority = DurableOneShotAuthority(filesystem, OUTPUT_ROOT, trusted)
    assert authority.consume(TRUSTED_RUN_ID, trusted.nonce) is True
    written = next(event[2] for event in filesystem.events if event[0] == "write")
    assert canonical_bytes(json.loads(written)) == written
    assert json.loads(written)["compiled_bindings"] == {
        "construction_acceptance_sha256": ACCEPTANCE_SHA256,
        "mode": "hash_only",
        "nonce": TRUSTED_NONCE,
        "run_id": TRUSTED_RUN_ID,
        "v3_config_sha256": CONFIG_SHA256,
    }
    names = [event[0] for event in filesystem.events]
    assert names == ["open_exclusive", "write", "fsync_file", "close", "fsync_directory"]
    assert authority.consume(TRUSTED_RUN_ID, trusted.nonce) is False


@pytest.mark.parametrize("run_id,nonce", [("other", None), (TRUSTED_RUN_ID, "0" * 64)])
def test_authority_rejects_binding_mismatch_before_io(run_id, nonce):
    filesystem = DurableModel()
    trusted = binding()
    authority = DurableOneShotAuthority(filesystem, OUTPUT_ROOT, trusted)
    nonce = trusted.nonce if nonce is None else nonce
    with pytest.raises(RunAuthorityInvalid):
        authority.consume(run_id, nonce)
    assert filesystem.events == []


@pytest.mark.parametrize("field,value", [
    ("acceptance_sha256", "0"), ("config_sha256", "A" * 64),
    ("run_id", ""), ("nonce", None), ("mode", "runtime"),
])
def test_authority_binding_validation_is_exact(field, value):
    with pytest.raises(RunAuthorityInvalid):
        DurableOneShotAuthority(DurableModel(), OUTPUT_ROOT, binding(**{field: value}))


@pytest.mark.parametrize("updates", [
    {"acceptance_sha256": "0" * 64},
    {"config_sha256": "1" * 64},
    {"acceptance_sha256": CONFIG_SHA256, "config_sha256": ACCEPTANCE_SHA256},
    {"config_sha256": ACCEPTANCE_SHA256},
    {"acceptance_sha256": ACCEPTANCE_SHA256.upper()},
    {"config_sha256": CONFIG_SHA256.upper()},
    {"mode": "HASH_ONLY"},
    {"mode": "runtime"},
    {"run_id": "substituted-run", "nonce": TRUSTED_NONCE},
    {"nonce": _derive_binding_nonce("substituted-run")},
    {"run_id": "substituted-run", "nonce": _derive_binding_nonce("substituted-run")},
    {"run_id": TRUSTED_RUN_ID + "-replay", "nonce": TRUSTED_NONCE},
    {"run_id": TRUSTED_RUN_ID + "-replay", "nonce": _derive_binding_nonce(TRUSTED_RUN_ID + "-replay")},
    {"nonce": _derive_binding_nonce(TRUSTED_RUN_ID + "-replay")},
    {"run_id": TRUSTED_RUN_ID.upper(), "nonce": TRUSTED_NONCE},
    {"run_id": "Pilot-" + TRUSTED_RUN_ID[6:], "nonce": TRUSTED_NONCE},
    {"run_id": TRUSTED_RUN_ID + " ", "nonce": TRUSTED_NONCE},
    {"run_id": " " + TRUSTED_RUN_ID, "nonce": TRUSTED_NONCE},
    {"run_id": TRUSTED_RUN_ID.replace("-", "\u2010", 1), "nonce": TRUSTED_NONCE},
    {"nonce": TRUSTED_NONCE.upper()},
    {"nonce": TRUSTED_NONCE + " "},
])
def test_substituted_trust_is_rejected_before_any_capability(updates):
    filesystem = DurableModel()
    reader = ReadModel()
    candidate = binding(**updates)
    with pytest.raises(RunAuthorityInvalid):
        DurableOneShotAuthority(filesystem, OUTPUT_ROOT, candidate)
    with pytest.raises(RunAuthorityInvalid):
        AtomicPublisher(filesystem, OUTPUT_ROOT, candidate)
    with pytest.raises(RunAuthorityInvalid):
        PosixLowLevelReadOperations(reader, candidate)
    assert filesystem.events == []
    assert filesystem.files == {}
    assert reader.events == []


def test_future_replacement_acceptance_hash_requires_compiled_successor():
    future_well_formed_hash = "2" * 64
    candidate = binding(acceptance_sha256=future_well_formed_hash)
    filesystem = DurableModel()
    with pytest.raises(RunAuthorityInvalid, match="compiled trust"):
        DurableOneShotAuthority(filesystem, OUTPUT_ROOT, candidate)
    assert filesystem.events == []
    assert filesystem.files == {}


def test_reader_and_publisher_revalidate_binding_before_operations():
    trusted = binding()
    reader_model = ReadModel()
    filesystem = DurableModel()
    reader = PosixLowLevelReadOperations(reader_model, trusted)
    publisher = AtomicPublisher(filesystem, OUTPUT_ROOT, trusted)
    object.__setattr__(trusted, "config_sha256", "3" * 64)
    with pytest.raises(RunAuthorityInvalid):
        reader.lstat(RUNTIME_EXECUTABLE_PATH)
    with pytest.raises(RunAuthorityInvalid):
        publisher.publish("result", {"status": "should-not-publish"})
    assert reader_model.events == []
    assert filesystem.events == []
    assert filesystem.files == {}


def test_authority_refuses_unowned_output_root_without_io():
    filesystem = DurableModel()
    with pytest.raises(PathPolicyError):
        DurableOneShotAuthority(filesystem, "/tmp/not-owned", binding())
    assert filesystem.events == []


@pytest.mark.parametrize("failure", ["write", "fsync_file"])
def test_authority_crash_boundaries_attempt_cleanup(failure):
    filesystem = DurableModel()
    filesystem.fail_at = failure
    authority = DurableOneShotAuthority(filesystem, OUTPUT_ROOT, binding())
    with pytest.raises(AuthorityConsumptionError) as raised:
        authority.consume(TRUSTED_RUN_ID, binding().nonce)
    assert raised.value.possibly_consumed is True
    assert isinstance(raised.value.__cause__, OSError)
    assert any(event[0] == "close" for event in filesystem.events)
    assert not any(event[0] == "unlink" for event in filesystem.events)
    assert any(name.startswith("authority-") for _, name in filesystem.files)


def test_atomic_publication_order_and_no_replace():
    filesystem = DurableModel()
    publisher = AtomicPublisher(filesystem, OUTPUT_ROOT, binding())
    destination = publisher.publish("result", {"a": 1})
    names = [event[0] for event in filesystem.events]
    assert names == ["open_exclusive", "write", "fsync_file", "close", "rename_no_replace", "fsync_directory"]
    assert (OUTPUT_ROOT, destination) in filesystem.files
    with pytest.raises(PublicationError):
        publisher.publish("result", {"a": 2})
    assert json.loads(filesystem.files[(OUTPUT_ROOT, destination)]) == {"a": 1}


@pytest.mark.parametrize("failure", ["write", "fsync_file", "rename_no_replace"])
def test_publication_failure_cleans_partial_stage(failure):
    filesystem = DurableModel()
    filesystem.fail_at = failure
    with pytest.raises(PublicationError):
        AtomicPublisher(filesystem, OUTPUT_ROOT, binding()).publish("blocker", {"blocked": True})
    assert not any(name.endswith(".stage") for _, name in filesystem.files)


def test_publisher_accepts_result_blocker_and_hash_preflight_kinds():
    filesystem = DurableModel()
    publisher = AtomicPublisher(filesystem, OUTPUT_ROOT, binding())
    for kind in ("result", "blocker", "runtime-hash-preflight"):
        assert publisher.publish(kind, {"kind": kind}).endswith(f".{kind}.json")


def test_hash_only_orchestration_exact_order_and_canonical_outputs():
    reader = ReadModel(b"authenticated-runtime")
    durable = DurableModel()
    evidence_bytes, receipt_bytes = execute_dormant_hash_only_once(binding(), reader, durable)

    evidence = json.loads(evidence_bytes)
    receipt = json.loads(receipt_bytes)
    assert canonical_bytes(evidence) == evidence_bytes
    assert canonical_bytes(receipt) == receipt_bytes
    assert evidence["run_id"] == TRUSTED_RUN_ID
    assert evidence["status"] == "HASHED_NOT_EXECUTED"
    assert receipt["status"] == "COMPLETE"
    assert receipt["evidence_leaf"] == HASH_EVIDENCE_LEAF
    assert receipt["evidence_sha256"] == __import__("hashlib").sha256(evidence_bytes).hexdigest()
    assert durable.files[(OUTPUT_ROOT, HASH_EVIDENCE_LEAF)] == evidence_bytes
    assert durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)] == receipt_bytes
    assert reader.closed
    assert reader.execute_calls == 0

    names = [event[0] for event in durable.events]
    assert names == [
        "open_exclusive", "write", "fsync_file", "close", "fsync_directory",
        "open_exclusive", "write", "fsync_file", "close", "rename_no_replace",
        "fsync_directory", "open_exclusive", "write", "fsync_file", "close",
        "rename_no_replace", "fsync_directory",
    ]
    evidence_rename = next(i for i, event in enumerate(durable.events) if event[0] == "rename_no_replace")
    terminal_write = next(
        i for i, event in enumerate(durable.events)
        if event[0] == "write" and TERMINAL_RECEIPT_LEAF.encode() not in event[2]
        and b'"status":"COMPLETE"' in event[2]
    )
    assert evidence_rename < terminal_write


def test_hash_only_orchestration_replay_never_reads_or_stages_again():
    durable = DurableModel()
    execute_dormant_hash_only_once(binding(), ReadModel(b"runtime"), durable)
    replay_reader = ReadModel(b"runtime")
    event_count = len(durable.events)
    with pytest.raises(RunAuthorityExhausted):
        execute_dormant_hash_only_once(binding(), replay_reader, durable)
    assert replay_reader.events == []
    assert durable.events[event_count][0] == "open_exclusive"
    assert len(durable.events) == event_count + 1


@pytest.mark.parametrize("failure", ["write:1", "fsync_file:1"])
def test_hash_only_authority_failure_attempts_failed_terminal_after_create(failure):
    reader = ReadModel(b"runtime")
    durable = DurableModel()
    durable.fail_at = failure
    with pytest.raises(AuthorityConsumptionError) as raised:
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert raised.value.possibly_consumed is True
    assert isinstance(raised.value.__cause__, OSError)
    assert reader.events == []
    assert (OUTPUT_ROOT, HASH_EVIDENCE_LEAF) not in durable.files
    failed = json.loads(durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)])
    assert failed["status"] == "FAILED"
    failing_index = next(
        i for i, event in enumerate(durable.events)
        if event[0] == failure.split(":")[0]
    )
    terminal_open_index = next(
        i for i, event in enumerate(durable.events)
        if event[0] == "open_exclusive" and event[2] == ".terminal-receipt.json.stage"
    )
    assert failing_index < terminal_open_index


@pytest.mark.parametrize("failure,stage", [
    ("close:1", "POST_CREATE"),
    ("fsync_directory:1", "POST_CREATE_DURABILITY"),
])
def test_authority_close_and_directory_fsync_are_possibly_consumed(failure, stage):
    reader = ReadModel(b"runtime")
    durable = DurableModel()
    durable.fail_at = failure
    with pytest.raises(AuthorityConsumptionError) as raised:
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert raised.value.stage == stage
    assert raised.value.possibly_consumed is True
    assert isinstance(raised.value.__cause__, OSError)
    assert reader.events == []
    failed = json.loads(durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)])
    assert failed["status"] == "FAILED"
    assert failed["error"]["code"] == "AUTHORITY_CONSUMPTION_FAILED"
    terminal_open = next(
        index for index, event in enumerate(durable.events)
        if event[0] == "open_exclusive" and event[2] == ".terminal-receipt.json.stage"
    )
    failed_event = next(
        index for index, event in enumerate(durable.events)
        if event[0] == failure.split(":")[0]
    )
    assert failed_event < terminal_open


def test_token_write_primary_survives_close_cleanup_failure():
    durable = DurableModel()
    durable.fail_at = ("write:1", "close:1")
    with pytest.raises(AuthorityConsumptionError) as raised:
        execute_dormant_hash_only_once(binding(), ReadModel(b"runtime"), durable)
    assert raised.value.stage == "POST_CREATE"
    assert raised.value.possibly_consumed is True
    assert isinstance(raised.value.__cause__, OSError)
    assert str(raised.value.__cause__) == "synthetic write failure"
    assert raised.value.cleanup_failures == ("OSError",)
    assert json.loads(durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)])["status"] == "FAILED"


def test_authority_and_failed_terminal_double_failure_preserves_authority_error():
    durable = DurableModel()
    durable.fail_at = ("write:1", "open_exclusive:2")
    with pytest.raises(AuthorityConsumptionError) as raised:
        execute_dormant_hash_only_once(binding(), ReadModel(b"runtime"), durable)
    assert isinstance(raised.value.__cause__, OSError)
    assert str(raised.value.__cause__) == "synthetic write failure"
    assert raised.value.terminal_publication_failure == {
        "code": "PUBLICATION_FAILED",
        "type": "PublicationError",
    }
    assert (OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF) not in durable.files


def test_precreate_failure_is_classified_and_does_not_publish_terminal():
    durable = DurableModel()
    durable.fail_at = "open_exclusive:1"
    reader = ReadModel(b"runtime")
    with pytest.raises(AuthorityConsumptionError) as raised:
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert raised.value.stage == "PRE_CREATE"
    assert raised.value.possibly_consumed is False
    assert reader.events == []
    assert (OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF) not in durable.files


def test_invalid_consume_return_is_conservatively_possibly_consumed(monkeypatch):
    durable = DurableModel()
    reader = ReadModel(b"runtime")
    monkeypatch.setattr(harness_v4.DurableOneShotAuthority, "consume", lambda *args: None)
    with pytest.raises(RunAuthorityInvalid) as raised:
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert reader.events == []
    assert json.loads(durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)])["status"] == "FAILED"
    assert not hasattr(raised.value, "terminal_publication_failure")


@pytest.mark.parametrize("failure", [
    "write:1", "fsync_file:1", "close:1", "fsync_directory:1",
])
def test_every_postcreate_authority_failure_exhausts_replay(failure):
    durable = DurableModel()
    durable.fail_at = failure
    first_reader = ReadModel(b"runtime")
    with pytest.raises(AuthorityConsumptionError) as first:
        execute_dormant_hash_only_once(binding(), first_reader, durable)
    assert first.value.possibly_consumed is True
    assert isinstance(first.value.__cause__, OSError)
    assert (OUTPUT_ROOT, authority_leaf()) in durable.files
    assert first_reader.events == []

    replay_reader = ReadModel(b"must-not-read")
    before = len(durable.events)
    with pytest.raises(RunAuthorityExhausted):
        execute_dormant_hash_only_once(binding(), replay_reader, durable)
    assert replay_reader.events == []
    assert durable.events[before:] == [
        ("open_exclusive", OUTPUT_ROOT, authority_leaf())
    ]
    assert (OUTPUT_ROOT, HASH_EVIDENCE_LEAF) not in durable.files


@pytest.mark.parametrize("terminal_failure", ["open_exclusive:2", "write:2"])
def test_replay_stops_after_authority_and_failed_receipt_double_failure(terminal_failure):
    durable = DurableModel()
    durable.fail_at = ("write:1", terminal_failure)
    first_reader = ReadModel(b"runtime")
    with pytest.raises(AuthorityConsumptionError) as first:
        execute_dormant_hash_only_once(binding(), first_reader, durable)
    assert isinstance(first.value.__cause__, OSError)
    assert first.value.terminal_publication_failure == {
        "code": "PUBLICATION_FAILED",
        "type": "PublicationError",
    }
    assert (OUTPUT_ROOT, authority_leaf()) in durable.files

    replay_reader = ReadModel(b"must-not-read")
    before = len(durable.events)
    with pytest.raises(RunAuthorityExhausted):
        execute_dormant_hash_only_once(binding(), replay_reader, durable)
    assert replay_reader.events == []
    assert durable.events[before:] == [
        ("open_exclusive", OUTPUT_ROOT, authority_leaf())
    ]


@pytest.mark.parametrize("partial", [b"", b"{", b'{"status":"partial"'])
def test_preexisting_partial_authority_marker_exhausts_without_other_operations(partial):
    durable = DurableModel()
    durable.files[(OUTPUT_ROOT, authority_leaf())] = partial
    durable.files[(OUTPUT_ROOT, HASH_EVIDENCE_LEAF)] = b"prior-evidence"
    durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)] = b"prior-terminal"
    reader = ReadModel(b"must-not-read")
    with pytest.raises(RunAuthorityExhausted):
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert reader.events == []
    assert durable.events == [("open_exclusive", OUTPUT_ROOT, authority_leaf())]
    assert durable.files[(OUTPUT_ROOT, authority_leaf())] == partial
    assert durable.files[(OUTPUT_ROOT, HASH_EVIDENCE_LEAF)] == b"prior-evidence"
    assert durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)] == b"prior-terminal"


@pytest.mark.parametrize("kind", ["long_read", "identity_race", "close"])
def test_hash_or_close_failure_closes_and_publishes_failed_terminal(kind):
    if kind == "identity_race":
        before = identity(3, inode=7)
        reader = ReadModel(b"abc", before=before, opened=before, after=identity(3, inode=8))
    else:
        reader = ReadModel(b"abc")
    reader.long_read = kind == "long_read"
    reader.fail_close = kind == "close"
    durable = DurableModel()
    with pytest.raises((Exception, OSError)):
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert reader.closed
    assert reader.execute_calls == 0
    assert (OUTPUT_ROOT, HASH_EVIDENCE_LEAF) not in durable.files
    failed = json.loads(durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)])
    assert failed["status"] == "FAILED"
    assert failed["evidence_sha256"] is None


@pytest.mark.parametrize("failure", [
    "open_exclusive:2", "write:2", "fsync_file:2", "rename_no_replace:1",
    "fsync_directory:2", "open_exclusive:3", "write:3", "fsync_file:3",
    "rename_no_replace:2", "fsync_directory:3",
])
def test_hash_only_publication_boundaries_preserve_original_failure(failure):
    reader = ReadModel(b"runtime")
    durable = DurableModel()
    durable.fail_at = failure
    with pytest.raises(PublicationError) as raised:
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert raised.value.code == "PUBLICATION_FAILED"
    assert reader.closed
    assert reader.execute_calls == 0
    terminal = durable.files.get((OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF))
    if terminal is not None:
        terminal_status = json.loads(terminal)["status"]
        if failure == "fsync_directory:3":
            assert terminal_status == "COMPLETE"
        else:
            assert terminal_status == "FAILED"


@pytest.mark.parametrize("preexisting", [HASH_EVIDENCE_LEAF, TERMINAL_RECEIPT_LEAF])
def test_hash_only_preexisting_output_is_never_overwritten(preexisting):
    reader = ReadModel(b"runtime")
    durable = DurableModel()
    original = b'{"preexisting":true}'
    durable.files[(OUTPUT_ROOT, preexisting)] = original
    with pytest.raises(PublicationError):
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert durable.files[(OUTPUT_ROOT, preexisting)] == original
    assert reader.closed
    assert reader.execute_calls == 0


def test_hash_only_preserves_original_typed_hash_failure_after_failed_receipt():
    reader = ReadModel(b"abc")
    reader.long_read = True
    durable = DurableModel()
    durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)] = b"occupied"
    with pytest.raises(Exception, match="read result contract") as raised:
        execute_dormant_hash_only_once(binding(), reader, durable)
    assert raised.value.code == "HARNESS_ERROR"
    assert durable.files[(OUTPUT_ROOT, TERMINAL_RECEIPT_LEAF)] == b"occupied"
    assert reader.closed


def test_orchestration_rejects_noncompiled_binding_before_all_facades():
    reader = ReadModel(b"runtime")
    durable = DurableModel()
    candidate = binding(run_id="other", nonce=_derive_binding_nonce("other"))
    with pytest.raises(RunAuthorityInvalid):
        execute_dormant_hash_only_once(candidate, reader, durable)
    assert reader.events == []
    assert durable.events == []
    assert durable.files == {}


def test_runtime_executor_uses_descriptor_path_and_fixed_request():
    class Process:
        request = None
        def execute(self, request):
            self.request = request
            return b"{}"

    process = Process()
    result = VerifiedDescriptorRuntimeExecutor(process).execute_verified(verified_request())
    assert result == b"{}"
    assert process.request.executable_descriptor == 19
    assert process.request.executable_descriptor_path == "/dev/fd/19"
    assert process.request.argv == RUNTIME_FIXED_ARGV
    assert process.request.environment == ()
    assert process.request.close_inherited_descriptors is True


@pytest.mark.parametrize("change", [
    {"handle": "19"},
    {"argv": ("python",)},
    {"environment": (("PATH", "/bin"),)},
    {"inherit_environment": True},
    {"close_inherited_descriptors": False},
    {"deadline_ms": 0},
    {"max_output_bytes": 0},
])
def test_runtime_executor_rejects_nonfixed_requests_without_process_call(change):
    class Process:
        called = False
        def execute(self, request):
            self.called = True
            return b""

    process = Process()
    request = verified_request()
    if "handle" in change:
        request = replace(request, executable=replace(request.executable, handle=change["handle"]))
    else:
        request = replace(request, **change)
    with pytest.raises(RuntimeExecutionError):
        VerifiedDescriptorRuntimeExecutor(process).execute_verified(request)
    assert not process.called


def test_runtime_executor_enforces_output_cap():
    class Process:
        def execute(self, request):
            return b"abc"
    with pytest.raises(RuntimeExecutionError):
        VerifiedDescriptorRuntimeExecutor(Process()).execute_verified(
            verified_request(max_output_bytes=2)
        )


def test_runtime_mode_is_rejected_and_main_remains_absent():
    with pytest.raises(RunAuthorityInvalid):
        binding(mode="runtime").validate()
    with pytest.raises(RunAuthorityAbsent):
        main()


def test_terminal_receipts_have_exact_taxonomy():
    receipt = terminal_receipt("run-v4", "FAILED", RunAuthorityAbsent("missing"))
    assert receipt["error"] == {"code": "RUN_AUTHORITY_ABSENT", "detail": "missing"}
    assert receipt["forbidden_actions_observed"] == []
    assert canonical_bytes(receipt) == canonical_bytes(json.loads(canonical_bytes(receipt)))


def test_cold_import_and_main_have_no_hidden_operations(tmp_path):
    source = Path(__file__).parents[1] / "scripts" / "run_authenticated_wheel_prerun_inventory_v4.py"
    harness = r'''
import builtins, glob, os, pathlib, socket, subprocess, sys, types, urllib.request
source = sys.argv[1]
root = sys.argv[2]
sys.path.insert(0, root)
source_raw = open(source, "rb").read()
import app.fund_policy.authenticated_wheel_inventory_acquisition_v1
import scripts.authenticated_wheel_prerun_live_adapter_v3
def blocked(*args, **kwargs): raise AssertionError("hidden operation")
for name in ("open",): setattr(builtins, name, blocked)
for name in ("listdir", "scandir", "walk", "getenv", "putenv", "system", "popen", "stat", "lstat", "open", "read", "write", "fsync", "rename", "replace", "unlink"):
    if hasattr(os, name): setattr(os, name, blocked)
for name in ("glob", "iglob"): setattr(glob, name, blocked)
for name in ("run", "Popen", "call", "check_call", "check_output"): setattr(subprocess, name, blocked)
socket.socket = blocked; socket.create_connection = blocked; socket.getaddrinfo = blocked
urllib.request.urlopen = blocked
for name in ("read_bytes", "read_text", "write_bytes", "write_text", "iterdir", "glob", "rglob", "stat", "open"):
    setattr(pathlib.Path, name, blocked)
module = types.ModuleType("cold_v4")
module.__file__ = source
sys.modules[module.__name__] = module
exec(compile(source_raw, source, "exec"), module.__dict__)
try: module.main()
except module.RunAuthorityAbsent: pass
else: raise AssertionError("main did not fail closed")
direct = types.ModuleType("__main__")
direct.__file__ = source
sys.modules["__main__"] = direct
try:
    exec(compile(source_raw, source, "exec"), direct.__dict__)
except BaseException as exc:
    if getattr(exc, "code", None) != "RUN_AUTHORITY_ABSENT": raise
else:
    raise AssertionError("direct execution did not fail closed")
'''
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-c", harness, str(source), str(Path(__file__).parents[1])],
        cwd=str(Path(__file__).parents[1]),
        env={},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stderr.decode()


def test_source_contains_no_enumeration_or_pathname_execution_fallback():
    source = (Path(__file__).parents[1] / "scripts" / "run_authenticated_wheel_prerun_inventory_v4.py").read_text()
    for forbidden in ("os.listdir(", "os.scandir(", "os.walk(", "glob.glob(", "subprocess.run(", "subprocess.Popen("):
        assert forbidden not in source
    assert 'f"/dev/fd/{handle}"' in source
