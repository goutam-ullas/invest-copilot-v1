from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import struct
import sys
import zlib
from dataclasses import replace
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "recover_pmo1_phase_a_runtime_v1.py"
SPEC = importlib.util.spec_from_file_location("pmo1_recovery_v1", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

CHANGED_PATHS = [
    "lib/python3.13/encodings/__pycache__/__init__.cpython-313.pyc",
    "lib/python3.13/encodings/__pycache__/aliases.cpython-313.pyc",
    "lib/python3.13/encodings/__pycache__/utf_8.cpython-313.pyc",
]
ARCHIVE_PATHS = ["python/" + path for path in CHANGED_PATHS]
OLD = [b"new-init", b"new-aliases", b"new-utf8"]
RESTORED = [b"old-init-value", b"old-aliases-value", b"old-utf8-value"]
EXTRA_DIR = "lib/python3.13/__pycache__"
EXTRA_FILE = EXTRA_DIR + "/linecache.cpython-313.pyc"
EXTRA = b"generated-linecache"


def _field(value: int, width: int) -> bytes:
    return ("%0*o" % (width - 1, value)).encode("ascii") + b"\0"


def _header(name: str, data: bytes = b"", mode: int = 0o664,
            kind: bytes = b"0", target: str = "") -> bytes:
    header = bytearray(512)
    encoded = name.encode("ascii")
    assert len(encoded) <= 100
    header[:len(encoded)] = encoded
    header[100:108] = _field(mode, 8)
    header[108:116] = _field(0, 8)
    header[116:124] = _field(0, 8)
    header[124:136] = _field(len(data), 12)
    header[136:148] = _field(0, 12)
    header[148:156] = b"        "
    header[156:157] = kind
    header[157:157 + len(target)] = target.encode("ascii")
    header[257:263] = b"ustar\0"
    header[263:265] = b"00"
    checksum = sum(header)
    header[148:156] = ("%06o" % checksum).encode("ascii") + b"\0 "
    return bytes(header)


def _archive(members):
    stream = bytearray()
    for name, data, mode, kind, target in members:
        stream.extend(_header(name, data, mode, kind, target))
        stream.extend(data)
        stream.extend(b"\0" * ((-len(data)) % 512))
    stream.extend(b"\0" * 1024)
    stream = bytes(stream)
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    payload = compressor.compress(stream) + compressor.flush()
    raw = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff" + payload + struct.pack(
        "<II", zlib.crc32(stream) & 0xFFFFFFFF, len(stream) & 0xFFFFFFFF)
    return raw, stream


def _manifest(root: Path):
    fd = os.open(root, os.O_RDONLY | MODULE.O_DIRECTORY)
    try:
        return MODULE.enumerate_tree(fd)
    finally:
        os.close(fd)


def _write(path: Path, raw: bytes, mode: int = 0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def _fixture(tmp_path: Path):
    for path in ["docs/fund", "services/api/.fund-runtime", "private"]:
        (tmp_path / path).mkdir(parents=True, exist_ok=True)
    runtime = tmp_path / "services/api/.fund-runtime/cpython-3.13.12"
    for path, raw in zip(CHANGED_PATHS, RESTORED):
        _write(runtime / path, raw)
    _write(runtime / "bin/python3.13", b"runtime", 0o755)
    manifest = _manifest(runtime)
    for path, raw in zip(CHANGED_PATHS, OLD):
        _write(runtime / path, raw)
    _write(runtime / EXTRA_FILE, EXTRA)
    (runtime / EXTRA_DIR).chmod(0o755)

    members = [(path, raw, 0o664, b"0", "") for path, raw in zip(ARCHIVE_PATHS, RESTORED)]
    members += [("python/bin/python3.13", b"runtime", 0o755, b"0", ""),
                ("python/lib/link", b"", 0o777, b"2", "../bin/python3.13")]
    archive, stream = _archive(members)
    archive_path = tmp_path / "private/runtime.tar.gz"
    archive_path.write_bytes(archive)
    changed = {}
    selected = {}
    for path, member, old, restored in zip(CHANGED_PATHS, ARCHIVE_PATHS, OLD, RESTORED):
        binding = {"archive_member": member, "archive_mode": "0664",
                   "current_bytes": len(old), "current_mode": "0644",
                   "current_sha256": hashlib.sha256(old).hexdigest(),
                   "restored_bytes": len(restored), "restored_mode": "0644",
                   "restored_sha256": hashlib.sha256(restored).hexdigest()}
        changed[path] = binding
        selected[member] = binding
    policy = MODULE.ArchivePolicy(
        compressed_bytes=len(archive), compressed_sha256=hashlib.sha256(archive).hexdigest(),
        uncompressed_bytes=len(stream), uncompressed_sha256=hashlib.sha256(stream).hexdigest(),
        member_count=len(members), regular_count=4, symlink_count=1, selected=selected)
    marker = {"artifact": "synthetic_recovery_authority", "run_id": MODULE.RUN_ID,
              "status": "CONSUMED"}
    config = MODULE.RecoveryConfig(
        archive_path="private/runtime.tar.gz", runtime_root="services/api/.fund-runtime/cpython-3.13.12",
        manifest_entries=manifest, archive_policy=policy, changed=changed,
        extra_directory=EXTRA_DIR, extra_file=EXTRA_FILE,
        extra_file_binding={"bytes": len(EXTRA), "sha256": hashlib.sha256(EXTRA).hexdigest()},
        authority_pending="docs/fund/.authority.pending", authority_final="docs/fund/.authority",
        success_pending="docs/fund/.success.pending", success_final="docs/fund/success.json",
        failure_pending="docs/fund/.failure.pending", failure_final="docs/fund/failure.json",
        staging_root="services/api/.fund-runtime/.recovery.staging",
        quarantine_root="services/api/.fund-runtime/.recovery.quarantine", marker=marker,
        execution_authorized=True)
    root_fd = os.open(tmp_path, os.O_RDONLY | MODULE.O_DIRECTORY)
    return MODULE.RecoveryEngine(root_fd, config), config, runtime, archive, root_fd


def _receipt(path: Path):
    return json.loads(path.read_text("ascii"))


def test_import_is_inert_and_production_entry_is_dormant():
    source = SCRIPT.read_text("ascii")
    assert "subprocess" not in source and "os.system" not in source and "os.exec" not in source
    assert MODULE.ACCEPTANCE_SHA256 == "9101f9e706499738b307706428cc037aaed7091a05f3f8cc1d3e5ff603670aef"
    full = MODULE.EXPECTED_CLI + MODULE.EXECUTION_CLI_SUFFIX + ("a" * 64,)
    assert MODULE.parse_production_cli(full) == "a" * 64
    with pytest.raises(MODULE.RecoveryError):
        MODULE.parse_production_cli(MODULE.EXPECTED_CLI)
    with pytest.raises(MODULE.RecoveryError):
        MODULE.parse_production_cli(full[:-1] + ("A" * 64,))


def test_dormant_configuration_cannot_enter_state_machine(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        engine.config = replace(config, execution_authorized=False)
        before = _manifest(runtime)
        with pytest.raises(MODULE.RecoveryError, match="no recovery execution authority"):
            engine.run()
        assert _manifest(runtime) == before
        assert not (tmp_path / config.authority_final).exists()
    finally:
        os.close(root_fd)


def test_future_execution_authorization_requires_exact_hash_schema_files_and_clean_review(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        implementation = {}
        for relative, source in ((MODULE.SCRIPT_REL, SCRIPT), (MODULE.TEST_REL, Path(__file__))):
            destination = tmp_path / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
            implementation[relative] = hashlib.sha256(destination.read_bytes()).hexdigest()
        review = {
            "artifact": "PMO1_phase_A_runtime_recovery_v1_remediation_4_independent_review",
            "findings": [], "reviewed_files": implementation,
            "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True,
                         "no_files_modified": True, "runtime_executed": False},
            "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass_for_future_execution_authorization",
        }
        review_path = tmp_path / MODULE.FUTURE_CLEAN_REVIEW_REL
        review_path.parent.mkdir(parents=True, exist_ok=True)
        review_raw = MODULE.canonical_json(review)
        review_path.write_bytes(review_raw)
        review_path.chmod(0o644)
        authorization = {
            "accepted_authority": {"attempts": 1, "identity_execution": False,
                                   "investment_actions": False, "network_or_private_data": False,
                                   "runtime_recovery_execution": True},
            "artifact": "PMO1_phase_A_runtime_recovery_v1_execution_authorization",
            "clean_implementation_review": {"path": MODULE.FUTURE_CLEAN_REVIEW_REL,
                                            "sha256": hashlib.sha256(review_raw).hexdigest()},
            "governing_acceptance_sha256": MODULE.ACCEPTANCE_SHA256,
            "implementation_files": implementation, "nonce": "b" * 64,
            "run_id": MODULE.RUN_ID, "schema_version": "1.0",
            "status": "AUTHORIZED_FOR_EXACTLY_ONE_RECOVERY_ATTEMPT",
            "trust_model": MODULE.TRUST_MODEL,
        }
        auth_path = tmp_path / MODULE.FUTURE_EXECUTION_AUTHORIZATION_REL
        auth_path.parent.mkdir(parents=True, exist_ok=True)
        auth_raw = MODULE.canonical_json(authorization)
        auth_path.write_bytes(auth_raw)
        auth_path.chmod(0o600)
        authorized = MODULE.authenticate_future_execution_authorization(
            root_fd, hashlib.sha256(auth_raw).hexdigest(), config)
        assert authorized.execution_authorized is True
        assert authorized.marker["execution_authorization_sha256"] == hashlib.sha256(auth_raw).hexdigest()
        with pytest.raises(MODULE.RecoveryError):
            MODULE.authenticate_future_execution_authorization(root_fd, "0" * 64, config)
        authorization["accepted_authority"]["attempts"] = 2
        bad_raw = MODULE.canonical_json(authorization)
        auth_path.write_bytes(bad_raw)
        with pytest.raises(MODULE.RecoveryError, match="semantics differ"):
            MODULE.authenticate_future_execution_authorization(root_fd, hashlib.sha256(bad_raw).hexdigest(), config)
    finally:
        os.close(root_fd)


def test_canonical_json_rejects_noncanonical():
    raw = MODULE.canonical_json({"b": 2, "a": 1})
    assert raw == b'{"a":1,"b":2}\n'
    assert MODULE.parse_canonical_json(raw) == {"a": 1, "b": 2}
    with pytest.raises(MODULE.RecoveryError):
        MODULE.parse_canonical_json(b'{"a": 1}\n')


def test_selective_archive_parser_scans_all_and_extracts_exactly_three(tmp_path):
    engine, config, _, archive, root_fd = _fixture(tmp_path)
    try:
        selected = MODULE.extract_three_members(archive, config.archive_policy)
        assert selected == dict(zip(ARCHIVE_PATHS, RESTORED))
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("mutation", ["compressed", "gzip_header", "tar_checksum", "selected_value"])
def test_archive_authentication_fails_closed(tmp_path, mutation):
    engine, config, _, archive, root_fd = _fixture(tmp_path)
    try:
        raw = bytearray(archive)
        policy = config.archive_policy
        if mutation == "compressed":
            raw[-1] ^= 1
        elif mutation == "gzip_header":
            raw[4] = 1
        else:
            stream = bytearray(MODULE.decode_single_gzip(archive, policy))
            if mutation == "tar_checksum":
                stream[148] ^= 1
            else:
                stream[512] ^= 1
            compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
            payload = compressor.compress(bytes(stream)) + compressor.flush()
            raw = bytearray(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff" + payload +
                            struct.pack("<II", zlib.crc32(stream) & 0xFFFFFFFF, len(stream)))
            policy = MODULE.ArchivePolicy(len(raw), hashlib.sha256(raw).hexdigest(), len(stream),
                                          hashlib.sha256(stream).hexdigest(), policy.member_count,
                                          policy.regular_count, policy.symlink_count, policy.selected)
        with pytest.raises(MODULE.RecoveryError) as exc:
            MODULE.extract_three_members(bytes(raw), policy)
        assert exc.value.code == "ARCHIVE_AUTHENTICATION"
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("bad_member", [
    ("outside/value.pyc", b"x", 0o664, b"0", ""),
    ("python/lib/../value.pyc", b"x", 0o664, b"0", ""),
    ("python/escape", b"", 0o777, b"2", "../../outside"),
])
def test_archive_rejects_unconfined_paths_and_links(tmp_path, bad_member):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        members = [(path, raw, 0o664, b"0", "") for path, raw in zip(ARCHIVE_PATHS, RESTORED)]
        members.append(bad_member)
        archive, stream = _archive(members)
        policy = MODULE.ArchivePolicy(
            len(archive), hashlib.sha256(archive).hexdigest(), len(stream), hashlib.sha256(stream).hexdigest(),
            len(members), sum(item[3] == b"0" for item in members), sum(item[3] == b"2" for item in members),
            config.archive_policy.selected)
        with pytest.raises(MODULE.RecoveryError) as exc:
            MODULE.extract_three_members(archive, policy)
        assert exc.value.code == "ARCHIVE_AUTHENTICATION"
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("change", ["sixth_file", "missing_extra", "wrong_changed", "extra_child", "symlink_changed"])
def test_exact_five_entry_precondition(tmp_path, change):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        if change == "sixth_file":
            _write(runtime / "unexpected", b"x")
        elif change == "missing_extra":
            (runtime / EXTRA_FILE).unlink()
            (runtime / EXTRA_DIR).rmdir()
        elif change == "wrong_changed":
            _write(runtime / CHANGED_PATHS[0], b"wrong")
        elif change == "extra_child":
            _write(runtime / EXTRA_DIR / "other.pyc", b"x")
        else:
            target = runtime / CHANGED_PATHS[0]
            target.unlink()
            target.symlink_to("aliases.cpython-313.pyc")
        with pytest.raises(MODULE.RecoveryError) as exc:
            engine._authenticate_precondition()
        assert exc.value.code == "PRECONDITION_DRIFT"
    finally:
        os.close(root_fd)


def test_complete_synthetic_recovery_and_quarantine_topology(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        assert engine.run() == "RECOVERY_COMPLETE"
        assert _manifest(runtime) == list(config.manifest_entries)
        assert not (tmp_path / config.staging_root).exists()
        quarantine = tmp_path / config.quarantine_root
        assert stat.S_IMODE(quarantine.stat().st_mode) == 0o700
        for name, raw in zip(MODULE.STAGE_NAMES, OLD):
            assert (quarantine / "changed" / name).read_bytes() == raw
        assert (quarantine / "extra-pycache/__pycache__/linecache.cpython-313.pyc").read_bytes() == EXTRA
        success = _receipt(tmp_path / config.success_final)
        assert success["status"] == "RECOVERY_COMPLETE"
        assert success["runtime_tree_manifest_sha256"] == MODULE.MANIFEST_SHA256
        assert success["staging_absent"] is True
        assert len(success["quarantine_manifest"]) == 7
        assert not (tmp_path / config.failure_final).exists()
    finally:
        os.close(root_fd)


def test_success_receipt_matches_identity_v3_expected_recovery_gate_without_identity_execution(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        assert engine.run() == "RECOVERY_COMPLETE"
        receipt = _receipt(tmp_path / config.success_final)

        def identity_v3_expected_gate(value):
            return (
                value.get("artifact") == "PMO1_phase_A_runtime_recovery_v1_success_receipt"
                and value.get("status") == "RECOVERY_COMPLETE"
                and value.get("runtime_tree_manifest_sha256") == MODULE.MANIFEST_SHA256
            )

        assert identity_v3_expected_gate(receipt)
        for key, replacement in (
            ("artifact", "wrong"),
            ("status", "FAILED"),
            ("runtime_tree_manifest_sha256", "0" * 64),
        ):
            attacked = dict(receipt)
            attacked[key] = replacement
            assert not identity_v3_expected_gate(attacked)
    finally:
        os.close(root_fd)


def test_success_reentry_rejects_missing_or_wrong_top_level_runtime_manifest_binding(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        assert engine.run() == "RECOVERY_COMPLETE"
        final = tmp_path / config.success_final
        receipt = _receipt(final)
        before = _manifest(runtime)
        for mutation in ("missing", "wrong"):
            attacked = dict(receipt)
            if mutation == "missing":
                attacked.pop("runtime_tree_manifest_sha256")
            else:
                attacked["runtime_tree_manifest_sha256"] = "0" * 64
            final.write_bytes(MODULE.canonical_json(attacked))
            final.chmod(0o600)
            with pytest.raises(MODULE.RecoveryError):
                engine.run()
            assert _manifest(runtime) == before
        final.write_bytes(MODULE.canonical_json(receipt))
        final.chmod(0o600)
        assert engine.run() == "TERMINAL"
    finally:
        os.close(root_fd)


def test_reentry_with_valid_success_is_evidence_only(tmp_path, monkeypatch):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        engine.run()
        before = _manifest(runtime)
        monkeypatch.setattr(engine, "_mutate", lambda: pytest.fail("reentry mutated runtime"))
        assert engine.run() == "TERMINAL"
        assert _manifest(runtime) == before
    finally:
        os.close(root_fd)


def test_fresh_authority_pending_is_removed_and_attempt_restarts(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        pending = tmp_path / config.authority_pending
        pending.write_bytes(MODULE.canonical_json(config.marker))
        pending.chmod(0o600)
        assert engine.run() == "RECOVERY_COMPLETE"
        assert not pending.exists()
        assert _manifest(runtime) == list(config.manifest_entries)
    finally:
        os.close(root_fd)


def test_malformed_fresh_authority_pending_fails_without_runtime_mutation(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        before = _manifest(runtime)
        pending = tmp_path / config.authority_pending
        pending.write_bytes(b"{}\n")
        pending.chmod(0o600)
        with pytest.raises(MODULE.RecoveryError):
            engine.run()
        assert _manifest(runtime) == before
        assert pending.exists() and not (tmp_path / config.authority_final).exists()
    finally:
        os.close(root_fd)


def test_marker_without_terminal_publishes_interruption_only(tmp_path, monkeypatch):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        before = _manifest(runtime)
        marker = tmp_path / config.authority_final
        marker.write_bytes(MODULE.canonical_json(config.marker))
        marker.chmod(0o600)
        monkeypatch.setattr(engine, "_mutate", lambda: pytest.fail("reentry mutated runtime"))
        assert engine.run() == "TERMINAL"
        assert _receipt(tmp_path / config.failure_final)["error_code"] == "INTERRUPTED_AFTER_AUTHORITY"
        assert _manifest(runtime) == before
        assert engine.run() == "TERMINAL"
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("terminal", ["success", "failure"])
def test_terminal_pending_is_promoted_without_mutation(tmp_path, terminal, monkeypatch):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        marker = tmp_path / config.authority_final
        marker.write_bytes(MODULE.canonical_json(config.marker))
        marker.chmod(0o600)
        if terminal == "success":
            # Build a real terminal success first, then convert it to pending-only.
            marker.unlink()
            assert engine.run() == "RECOVERY_COMPLETE"
            final_path = tmp_path / config.success_final
            raw = final_path.read_bytes()
            final_path.unlink()
            path = tmp_path / config.success_pending
            path.write_bytes(raw)
            path.chmod(0o600)
            pending, final = config.success_pending, config.success_final
            monkeypatch.setattr(engine, "_mutate", lambda: pytest.fail("pending promotion mutated runtime"))
            assert engine.run() == "TERMINAL"
            assert (tmp_path / final).exists() and not path.exists()
            return
        else:
            engine._publish_failure("INTERRUPTED_AFTER_AUTHORITY")
            final_path = tmp_path / config.failure_final
            value = _receipt(final_path)
            final_path.unlink()
            pending, final = config.failure_pending, config.failure_final
        path = tmp_path / pending
        path.write_bytes(MODULE.canonical_json(value))
        path.chmod(0o600)
        monkeypatch.setattr(engine, "_mutate", lambda: pytest.fail("pending promotion mutated runtime"))
        assert engine.run() == "TERMINAL"
        assert (tmp_path / final).exists() and not path.exists()
    finally:
        os.close(root_fd)


def test_pending_plus_final_requires_same_hard_link(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        marker = tmp_path / config.authority_final
        marker.write_bytes(MODULE.canonical_json(config.marker))
        marker.chmod(0o600)
        engine._publish_failure("INTERRUPTED_AFTER_AUTHORITY")
        value = _receipt(tmp_path / config.failure_final)
        (tmp_path / config.failure_final).unlink()
        raw = MODULE.canonical_json(value)
        for path in (config.failure_pending, config.failure_final):
            (tmp_path / path).write_bytes(raw)
            (tmp_path / path).chmod(0o600)
        with pytest.raises(MODULE.RecoveryError, match="same hard link"):
            engine.run()
    finally:
        os.close(root_fd)


def test_pending_plus_final_same_hard_link_cleans_pending(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        marker = tmp_path / config.authority_final
        marker.write_bytes(MODULE.canonical_json(config.marker))
        marker.chmod(0o600)
        engine._publish_failure("INTERRUPTED_AFTER_AUTHORITY")
        value = _receipt(tmp_path / config.failure_final)
        (tmp_path / config.failure_final).unlink()
        pending = tmp_path / config.failure_pending
        final = tmp_path / config.failure_final
        pending.write_bytes(MODULE.canonical_json(value))
        pending.chmod(0o600)
        os.link(pending, final)
        assert engine.run() == "TERMINAL"
        assert final.exists() and not pending.exists()
    finally:
        os.close(root_fd)


def test_authority_pending_plus_final_same_hard_link_is_cleaned(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        pending = tmp_path / config.authority_pending
        final = tmp_path / config.authority_final
        pending.write_bytes(MODULE.canonical_json(config.marker))
        pending.chmod(0o600)
        os.link(pending, final)
        assert engine.run() == "TERMINAL"
        assert not pending.exists()
        assert _receipt(tmp_path / config.failure_final)["error_code"] == "INTERRUPTED_AFTER_AUTHORITY"
    finally:
        os.close(root_fd)


def test_authority_pending_plus_final_separate_inodes_fails_closed(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        raw = MODULE.canonical_json(config.marker)
        for path in (config.authority_pending, config.authority_final):
            (tmp_path / path).write_bytes(raw)
            (tmp_path / path).chmod(0o600)
        with pytest.raises(MODULE.RecoveryError, match="same hard link"):
            engine.run()
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("state", [
    "pending_malformed", "pending_directory", "pending_symlink",
    "final_malformed", "final_directory", "final_symlink",
    "both_hardlink", "both_separate_equal", "both_separate_different",
])
def test_exhaustive_authority_pair_malformed_and_type_matrix(tmp_path, state):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    pending = tmp_path / config.authority_pending
    final = tmp_path / config.authority_final
    valid = MODULE.canonical_json(config.marker)
    try:
        if state.startswith("pending_"):
            target = pending
            kind = state[len("pending_"):]
        elif state.startswith("final_"):
            target = final
            kind = state[len("final_"):]
        else:
            kind = state
            target = pending
        if kind == "malformed":
            target.write_bytes(b"{}\n")
            target.chmod(0o600)
        elif kind == "directory":
            target.mkdir()
        elif kind == "symlink":
            target.symlink_to(tmp_path / "private")
        elif state == "both_hardlink":
            pending.write_bytes(valid)
            pending.chmod(0o600)
            os.link(pending, final)
        elif state == "both_separate_equal":
            pending.write_bytes(valid)
            final.write_bytes(valid)
            pending.chmod(0o600)
            final.chmod(0o600)
        else:
            pending.write_bytes(valid)
            final.write_bytes(b"{}\n")
            pending.chmod(0o600)
            final.chmod(0o600)
        before = _manifest(runtime)
        if state == "both_hardlink":
            assert engine.run() == "TERMINAL"
            assert not pending.exists()
            assert _receipt(tmp_path / config.failure_final)["error_code"] == "INTERRUPTED_AFTER_AUTHORITY"
        else:
            with pytest.raises((MODULE.RecoveryError, OSError)):
                engine.run()
        assert _manifest(runtime) == before
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("pending_state,final_state", [
    (pending, final)
    for pending in ("absent", "valid", "malformed", "directory", "symlink")
    for final in ("absent", "valid", "malformed", "directory", "symlink")
])
def test_authority_pending_final_full_cross_product(tmp_path, pending_state, final_state):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    pending = tmp_path / config.authority_pending
    final = tmp_path / config.authority_final
    valid = MODULE.canonical_json(config.marker)

    def materialize(path, state):
        if state == "absent":
            return
        if state in ("valid", "malformed"):
            path.write_bytes(valid if state == "valid" else b"{}\n")
            path.chmod(0o600)
        elif state == "directory":
            path.mkdir()
        else:
            path.symlink_to(tmp_path / "private")

    try:
        materialize(pending, pending_state)
        materialize(final, final_state)
        before = _manifest(runtime)
        if (pending_state, final_state) in (("absent", "absent"), ("valid", "absent")):
            assert engine.run() == "RECOVERY_COMPLETE"
            assert _manifest(runtime) == list(config.manifest_entries)
        elif (pending_state, final_state) == ("absent", "valid"):
            assert engine.run() == "TERMINAL"
            assert _receipt(tmp_path / config.failure_final)["error_code"] == "INTERRUPTED_AFTER_AUTHORITY"
            assert _manifest(runtime) == before
        else:
            with pytest.raises((MODULE.RecoveryError, OSError)):
                engine.run()
            assert _manifest(runtime) == before
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("unrelated", [
    "success_pending", "success_final", "failure_pending", "failure_final",
    "staging_root", "quarantine_root",
])
def test_every_unrelated_governed_state_blocks_absent_authority(tmp_path, unrelated):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        path = tmp_path / getattr(config, unrelated)
        if unrelated.endswith("root"):
            path.mkdir()
        else:
            path.write_bytes(b"{}\n")
            path.chmod(0o600)
        before = _manifest(runtime)
        with pytest.raises(MODULE.RecoveryError, match="unrelated"):
            engine.run()
        assert _manifest(runtime) == before
        assert not (tmp_path / config.authority_final).exists()
    finally:
        os.close(root_fd)


def test_success_pending_plus_final_hard_link_is_cleaned(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        assert engine.run() == "RECOVERY_COMPLETE"
        final = tmp_path / config.success_final
        pending = tmp_path / config.success_pending
        os.link(final, pending)
        assert engine.run() == "TERMINAL"
        assert final.exists() and not pending.exists()
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("pending_name", ["success_pending", "failure_pending"])
def test_unrelated_terminal_pending_blocks_fresh_start(tmp_path, pending_name):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        before = _manifest(runtime)
        pending = tmp_path / getattr(config, pending_name)
        pending.write_bytes(b"{}\n")
        pending.chmod(0o600)
        with pytest.raises(MODULE.RecoveryError, match="unrelated"):
            engine.run()
        assert _manifest(runtime) == before
        assert not (tmp_path / config.authority_final).exists()
    finally:
        os.close(root_fd)


def test_malformed_terminal_receipt_is_not_promoted(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        marker = tmp_path / config.authority_final
        marker.write_bytes(MODULE.canonical_json(config.marker))
        marker.chmod(0o600)
        pending = tmp_path / config.success_pending
        pending.write_bytes(MODULE.canonical_json({
            "artifact": "PMO1_phase_A_runtime_recovery_v1_success_receipt",
            "marker_sha256": engine._marker_sha(), "run_id": MODULE.RUN_ID,
            "status": "RECOVERY_COMPLETE",
        }))
        pending.chmod(0o600)
        with pytest.raises(MODULE.RecoveryError):
            engine.run()
        assert pending.exists() and not (tmp_path / config.success_final).exists()
    finally:
        os.close(root_fd)


def test_runtime_reauthenticated_immediately_before_rename(tmp_path, monkeypatch):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        original_stage = engine._stage
        def stage_then_tamper(selected):
            original_stage(selected)
            _write(runtime / CHANGED_PATHS[0], b"concurrent-change")
        monkeypatch.setattr(engine, "_stage", stage_then_tamper)
        with pytest.raises(MODULE.RecoveryError) as exc:
            engine.run()
        assert exc.value.code == "RUNTIME_MUTATION_FAILURE"
        failure = _receipt(tmp_path / config.failure_final)
        assert failure["error_code"] == "RUNTIME_MUTATION_FAILURE"
        assert not (tmp_path / config.success_final).exists()
    finally:
        os.close(root_fd)


def test_contradictory_terminal_pair_fails_closed(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        marker = tmp_path / config.authority_final
        marker.write_bytes(MODULE.canonical_json(config.marker))
        marker.chmod(0o600)
        for success, path in [(True, config.success_final), (False, config.failure_final)]:
            value = {"artifact": "PMO1_phase_A_runtime_recovery_v1_" +
                     ("success_receipt" if success else "failure_receipt"),
                     "marker_sha256": engine._marker_sha(), "run_id": MODULE.RUN_ID,
                     "status": "RECOVERY_COMPLETE" if success else "FAILED"}
            if not success:
                value["error_code"] = "INTERRUPTED_AFTER_AUTHORITY"
            (tmp_path / path).write_bytes(MODULE.canonical_json(value))
            (tmp_path / path).chmod(0o600)
        with pytest.raises(MODULE.RecoveryError, match="contradictory"):
            engine.run()
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("terminal,state", [
    (terminal, state)
    for terminal in ("success", "failure")
    for state in ("final_only", "pending_only", "pending_final_hardlink",
                  "pending_final_separate", "malformed_pending", "malformed_final")
])
def test_complete_terminal_pending_final_matrix(tmp_path, terminal, state):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        if terminal == "success":
            assert engine.run() == "RECOVERY_COMPLETE"
            pending_rel, final_rel = config.success_pending, config.success_final
        else:
            marker = tmp_path / config.authority_final
            marker.write_bytes(MODULE.canonical_json(config.marker))
            marker.chmod(0o600)
            engine._publish_failure("INTERRUPTED_AFTER_AUTHORITY")
            pending_rel, final_rel = config.failure_pending, config.failure_final
        pending, final = tmp_path / pending_rel, tmp_path / final_rel
        valid_raw = final.read_bytes()
        if state == "pending_only":
            final.rename(pending)
        elif state == "pending_final_hardlink":
            os.link(final, pending)
        elif state == "pending_final_separate":
            pending.write_bytes(valid_raw)
            pending.chmod(0o600)
        elif state == "malformed_pending":
            final.unlink()
            pending.write_bytes(b"{}\n")
            pending.chmod(0o600)
        elif state == "malformed_final":
            final.unlink()
            final.write_bytes(b"{}\n")
            final.chmod(0o600)

        before = _manifest(runtime)
        if state in ("final_only", "pending_only", "pending_final_hardlink"):
            assert engine.run() == "TERMINAL"
            assert final.exists() and not pending.exists()
        else:
            with pytest.raises(MODULE.RecoveryError):
                engine.run()
        assert _manifest(runtime) == before
    finally:
        os.close(root_fd)


def test_post_authority_failure_is_terminal_and_nonresumable(tmp_path, monkeypatch):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    try:
        original = engine._mutate
        def fail_after_first_move():
            original()
            raise MODULE.RecoveryError("POSTCONDITION_AUTHENTICATION", "synthetic failure")
        monkeypatch.setattr(engine, "_mutate", fail_after_first_move)
        with pytest.raises(MODULE.RecoveryError):
            engine.run()
        receipt = _receipt(tmp_path / config.failure_final)
        assert receipt["error_code"] == "POSTCONDITION_AUTHENTICATION"
        assert len(receipt["ordered_path_snapshot"]) == len(engine._snapshot_paths())
        monkeypatch.setattr(engine, "_mutate", lambda: pytest.fail("failure reentry mutated runtime"))
        assert engine.run() == "TERMINAL"
        assert _manifest(runtime) == list(config.manifest_entries)
    finally:
        os.close(root_fd)


def test_symlinked_governed_parent_fails_closed(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        docs = tmp_path / "docs"
        (docs / "fund").rmdir()
        (docs / "fund").symlink_to(tmp_path / "private", target_is_directory=True)
        with pytest.raises(OSError):
            engine.run()
    finally:
        os.close(root_fd)


def test_every_rename_and_fsync_interruption_is_terminal_and_nonresumable(tmp_path):
    discovery_root = tmp_path / "discovery"
    engine, _, _, _, root_fd = _fixture(discovery_root)
    labels = []
    try:
        engine._checkpoint = labels.append
        assert engine.run() == "RECOVERY_COMPLETE"
    finally:
        os.close(root_fd)
    assert len(labels) == 76
    assert len(labels) == len(set(labels))
    assert sum("rename" in label for label in labels) == 14
    assert sum("fsync" in label for label in labels) == 60
    assert sum("rmdir" in label for label in labels) == 2

    for index, target in enumerate(labels):
        case_root = tmp_path / ("interruption-%02d" % index)
        engine, config, _, _, root_fd = _fixture(case_root)
        fired = []
        try:
            def interrupt(label):
                if label == target and not fired:
                    fired.append(label)
                    raise RuntimeError("synthetic interruption at " + label)
            engine._checkpoint = interrupt
            with pytest.raises(RuntimeError, match="synthetic interruption"):
                engine.run()
            assert fired == [target]
            engine._checkpoint = lambda label: None
            if target.startswith("authority_publication.pending_file_fsync"):
                assert not (case_root / config.authority_final).exists()
                assert engine.run() == "RECOVERY_COMPLETE"
            elif (target.startswith("success_publication.final_parent_fsync") or
                  target.startswith("success_publication.pending_unlink_parent_fsync")):
                assert (case_root / config.success_final).exists()
                engine._checkpoint = lambda label: pytest.fail("success reentry crossed " + label)
                assert engine.run() == "TERMINAL"
            elif target.startswith("success_publication.pending_file_fsync"):
                assert (case_root / config.failure_final).exists()
                assert (case_root / config.success_pending).exists()
                with pytest.raises(MODULE.RecoveryError, match="contradictory"):
                    engine.run()
            else:
                assert (case_root / config.authority_final).exists()
                assert not (case_root / config.success_final).exists()
                failure = _receipt(case_root / config.failure_final)
                assert failure["error_code"] in ("PUBLICATION_FAILURE", "RUNTIME_MUTATION_FAILURE")
                engine._checkpoint = lambda label: pytest.fail("terminal reentry crossed " + label)
                assert engine.run() == "TERMINAL"
        finally:
            os.close(root_fd)


@pytest.mark.parametrize("target", [
    "mutate.rename_extra.before",
    "mutate.changed_1.rename_current.before",
    "mutate.changed_1.rename_replacement.before",
])
def test_inode_substitution_immediately_before_each_rename_class_fails_closed(tmp_path, target):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    fired = []
    try:
        def substitute(label):
            if label != target or fired:
                return
            fired.append(label)
            if label == "mutate.rename_extra.before":
                directory = runtime / EXTRA_DIR
                replacement = runtime / (EXTRA_DIR + ".replacement")
                directory.rename(runtime / (EXTRA_DIR + ".original"))
                replacement.mkdir()
                _write(replacement / "linecache.cpython-313.pyc", EXTRA)
                replacement.rename(directory)
            elif label.endswith("rename_current.before"):
                path = runtime / CHANGED_PATHS[0]
                path.rename(path.with_suffix(".original"))
                _write(path, OLD[0])
            else:
                path = tmp_path / config.staging_root / MODULE.STAGE_NAMES[0]
                path.rename(path.with_suffix(".original"))
                _write(path, RESTORED[0])
        engine._checkpoint = substitute
        with pytest.raises(MODULE.RecoveryError) as exc:
            engine.run()
        assert fired == [target]
        assert exc.value.code == "RUNTIME_MUTATION_FAILURE"
        assert _receipt(tmp_path / config.failure_final)["error_code"] == "RUNTIME_MUTATION_FAILURE"
    finally:
        os.close(root_fd)


def test_destination_insertion_inside_syscall_wrapper_is_kernel_atomically_rejected(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    calls = []
    try:
        native = engine._rename_syscall
        def inserting_syscall(source_parent, source_name, destination_parent, destination_name, flags):
            calls.append((source_name, destination_name))
            fd = os.open(destination_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600,
                         dir_fd=destination_parent)
            os.write(fd, b"racer")
            os.close(fd)
            return native(source_parent, source_name, destination_parent, destination_name, flags)
        engine._rename_syscall = inserting_syscall
        with pytest.raises(MODULE.RecoveryError, match="EEXIST") as exc:
            engine.run()
        assert exc.value.code == "RUNTIME_MUTATION_FAILURE"
        assert calls == [(b"__pycache__", b"__pycache__")]
        assert (runtime / EXTRA_DIR).is_dir()
        assert (tmp_path / config.quarantine_root / "extra-pycache/__pycache__").read_bytes() == b"racer"
        assert _receipt(tmp_path / config.failure_final)["error_code"] == "RUNTIME_MUTATION_FAILURE"
    finally:
        os.close(root_fd)


def test_source_substitution_inside_final_syscall_wrapper_is_out_of_model_and_terminal(tmp_path):
    engine, config, runtime, _, root_fd = _fixture(tmp_path)
    calls = []
    try:
        native = engine._rename_syscall
        def substituting_syscall(source_parent, source_name, destination_parent, destination_name, flags):
            calls.append(source_name)
            if len(calls) == 2:
                os.rename(source_name, source_name + b".out-of-model-original",
                          src_dir_fd=source_parent, dst_dir_fd=source_parent)
                fd = os.open(source_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644,
                             dir_fd=source_parent)
                os.write(fd, b"substituted-after-final-lstat")
                os.close(fd)
            return native(source_parent, source_name, destination_parent, destination_name, flags)
        engine._rename_syscall = substituting_syscall
        with pytest.raises(MODULE.RecoveryError):
            engine.run()
        assert calls[:2] == [b"__pycache__", b"__init__.cpython-313.pyc"]
        original = runtime / (CHANGED_PATHS[0] + ".out-of-model-original")
        assert original.read_bytes() == OLD[0]
        assert MODULE.TRUST_MODEL["concurrent_writer"] is False
        assert "irreducible" in MODULE.TRUST_MODEL["source_path_race"]
        assert _receipt(tmp_path / config.failure_final)["error_code"] in (
            "POSTCONDITION_AUTHENTICATION", "RUNTIME_MUTATION_FAILURE")
    finally:
        os.close(root_fd)


def _valid_failure_receipt(tmp_path):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    marker = tmp_path / config.authority_final
    marker.write_bytes(MODULE.canonical_json(config.marker))
    marker.chmod(0o600)
    engine._publish_failure("INTERRUPTED_AFTER_AUTHORITY")
    return engine, config, _receipt(tmp_path / config.failure_final), root_fd


@pytest.mark.parametrize("mutation", [
    "absent_with_mode", "lookup_without_errno", "lookup_with_content", "unknown_errno",
    "regular_without_bytes", "regular_with_children", "directory_with_hash",
    "directory_unsorted", "directory_duplicate", "symlink_with_bytes", "unknown_type",
    "bad_mode", "bad_sha", "wrong_sequence", "wrong_path", "unknown_lookup",
])
def test_malformed_failure_snapshot_relationships_are_rejected(tmp_path, mutation):
    engine, config, receipt, root_fd = _valid_failure_receipt(tmp_path)
    try:
        entry = dict(receipt["ordered_path_snapshot"][0])
        if mutation == "absent_with_mode":
            entry["mode_or_null"] = "0600"
        elif mutation == "lookup_without_errno":
            entry.update({"lookup_result": "LOOKUP_ERROR", "errno_name_or_null": None})
        elif mutation == "lookup_with_content":
            entry.update({"lookup_result": "LOOKUP_ERROR", "errno_name_or_null": "EIO", "bytes": 1})
        elif mutation == "unknown_errno":
            entry.update({"lookup_result": "LOOKUP_ERROR", "errno_name_or_null": "EBUSY"})
        elif mutation in ("regular_without_bytes", "regular_with_children", "bad_sha"):
            entry.update({"lookup_result": "PRESENT", "type_or_null": "regular_file", "mode_or_null": "0600",
                          "bytes": 1, "sha256_or_null": "a" * 64})
            if mutation == "regular_without_bytes":
                entry["bytes"] = None
            elif mutation == "regular_with_children":
                entry["exact_sorted_child_names_or_null"] = []
            else:
                entry["sha256_or_null"] = "A" * 64
        elif mutation in ("directory_with_hash", "directory_unsorted", "directory_duplicate"):
            entry.update({"lookup_result": "PRESENT", "type_or_null": "directory", "mode_or_null": "0700",
                          "exact_sorted_child_names_or_null": ["a", "b"]})
            if mutation == "directory_with_hash":
                entry["sha256_or_null"] = "a" * 64
            elif mutation == "directory_unsorted":
                entry["exact_sorted_child_names_or_null"] = ["b", "a"]
            else:
                entry["exact_sorted_child_names_or_null"] = ["a", "a"]
        elif mutation == "symlink_with_bytes":
            entry.update({"lookup_result": "PRESENT", "type_or_null": "symbolic_link",
                          "mode_or_null": "0777", "bytes": 1})
        elif mutation == "unknown_type":
            entry.update({"lookup_result": "PRESENT", "type_or_null": "socket", "mode_or_null": "0600"})
        elif mutation == "bad_mode":
            entry.update({"lookup_result": "PRESENT", "type_or_null": "symbolic_link", "mode_or_null": "09aa"})
        elif mutation == "wrong_sequence":
            entry["sequence"] = 2
        elif mutation == "wrong_path":
            entry["repository_relative_path"] = "elsewhere"
        else:
            entry["lookup_result"] = "UNKNOWN"
        receipt["ordered_path_snapshot"][0] = entry
        with pytest.raises(MODULE.RecoveryError):
            engine._validate_receipt(MODULE.canonical_json(receipt), False)
    finally:
        os.close(root_fd)


def test_observation_closed_error_set_and_unknown_file_type(tmp_path, monkeypatch):
    engine, config, _, _, root_fd = _fixture(tmp_path)
    try:
        target = engine._snapshot_paths()[0]
        original_stat = MODULE.os.stat
        def eio_stat(path, *args, **kwargs):
            if path == target.rsplit("/", 1)[-1]:
                raise OSError(MODULE.errno.EIO, "synthetic")
            return original_stat(path, *args, **kwargs)
        monkeypatch.setattr(MODULE.os, "stat", eio_stat)
        observed = engine._observe(1, target)
        assert observed["lookup_result"] == "LOOKUP_ERROR" and observed["errno_name_or_null"] == "EIO"
        MODULE.validate_snapshot_entry(observed, 1, target)

        def ebusy_stat(path, *args, **kwargs):
            if path == target.rsplit("/", 1)[-1]:
                raise OSError(MODULE.errno.EBUSY, "synthetic")
            return original_stat(path, *args, **kwargs)
        monkeypatch.setattr(MODULE.os, "stat", ebusy_stat)
        with pytest.raises(MODULE.RecoveryError) as exc:
            engine._observe(1, target)
        assert exc.value.code == "PUBLICATION_FAILURE"
        monkeypatch.setattr(MODULE.os, "stat", original_stat)

        fifo = tmp_path / config.staging_root
        os.mkfifo(fifo)
        with pytest.raises(MODULE.RecoveryError) as exc:
            engine._observe(1, config.staging_root)
        assert exc.value.code == "PUBLICATION_FAILURE"
    finally:
        os.close(root_fd)
