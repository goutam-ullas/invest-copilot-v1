from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import os
import stat
import struct
import sys
import zlib
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "construct_pmo1_phase_a_runtime_v7.py"
SPEC = importlib.util.spec_from_file_location("pmo1_runtime_v7", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def _field(value: int, width: int) -> bytes:
    digits = ("%0*o" % (width - 1, value)).encode("ascii")
    assert len(digits) == width - 1
    return digits + b"\0"


def _header(name: str, data: bytes = b"", mode: int = 0o644,
            kind: bytes = b"0", target: str = "", prefix: str = "") -> bytes:
    header = bytearray(512)
    encoded_name = name.encode("ascii")
    encoded_prefix = prefix.encode("ascii")
    encoded_target = target.encode("ascii")
    assert len(encoded_name) <= 100 and len(encoded_prefix) <= 155 and len(encoded_target) < 100
    header[:len(encoded_name)] = encoded_name
    header[100:108] = _field(mode, 8)
    header[108:116] = _field(0, 8)
    header[116:124] = _field(0, 8)
    header[124:136] = _field(len(data), 12)
    header[136:148] = _field(0, 12)
    header[148:156] = b"        "
    header[156:157] = kind
    header[157:157 + len(encoded_target)] = encoded_target
    header[257:263] = b"ustar\0"
    header[263:265] = b"00"
    header[345:345 + len(encoded_prefix)] = encoded_prefix
    checksum = sum(header)
    header[148:156] = ("%06o" % checksum).encode("ascii") + b"\0 "
    return bytes(header)


def _tar(members, trailing_blocks: int = 2) -> bytes:
    result = bytearray()
    for member in members:
        data = member.get("data", b"")
        result.extend(_header(member["name"], data, member.get("mode", 0o644),
                              member.get("kind", b"0"), member.get("target", ""),
                              member.get("prefix", "")))
        result.extend(data)
        result.extend(b"\0" * ((-len(data)) % 512))
    result.extend(b"\0" * (512 * trailing_blocks))
    return bytes(result)


def _gzip(stream: bytes, *, header: bytes = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff") -> bytes:
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    payload = compressor.compress(stream) + compressor.flush()
    return header + payload + struct.pack("<II", zlib.crc32(stream) & 0xFFFFFFFF, len(stream) & 0xFFFFFFFF)


def _members():
    return [
        {"name": "python/bin/python3.13", "data": b"synthetic-runtime", "mode": 0o755},
        {"name": "python/lib/module.py", "data": b"value = 1\n", "mode": 0o644},
        {"name": "python/lib/runtime", "kind": b"2", "target": "../bin/python3.13"},
    ]


def _policy(raw: bytes, stream: bytes, members=None):
    members = _members() if members is None else members
    regular = [m for m in members if m.get("kind", b"0") == b"0"]
    links = [m for m in members if m.get("kind", b"0") == b"2"]
    executable = next(m for m in members if m["name"] == "python/bin/python3.13")
    return MODULE.ArchivePolicy(
        compressed_bytes=len(raw), compressed_sha256=hashlib.sha256(raw).hexdigest(),
        uncompressed_bytes=len(stream), uncompressed_sha256=hashlib.sha256(stream).hexdigest(),
        member_count=len(members), regular_count=len(regular), symlink_count=len(links),
        prefix="python/", executable_member="python/bin/python3.13",
        executable_bytes=len(executable["data"]), executable_sha256=hashlib.sha256(executable["data"]).hexdigest(),
    )


def _valid_archive():
    members = _members()
    stream = _tar(members)
    raw = _gzip(stream)
    return raw, stream, _policy(raw, stream, members)


def _synthetic_request(raw: bytes, policy):
    governed = {
        "authority_marker_final": "docs/fund/.marker.json",
        "authority_marker_pending": "docs/fund/.marker.json.pending",
        "destination_parent": "services/api/.fund-runtime",
        "destination_root": "services/api/.fund-runtime/cpython-3.13.12",
        "temporary_root": "services/api/.fund-runtime/.runtime.pending",
        "archive_snapshot": "services/api/.fund-runtime/.archive.snapshot",
        "manifest_final": "docs/fund/private/manifest.json",
        "manifest_pending": "docs/fund/private/.manifest.json.pending",
        "success_receipt_final": "docs/fund/success.json",
        "success_receipt_pending": "docs/fund/.success.json.pending",
        "failure_receipt_final": "docs/fund/failure.json",
        "failure_receipt_pending": "docs/fund/.failure.json.pending",
    }
    return {
        "bindings": {
            "archive": {
                "path": "services/api/private/runtimes/acquisition/python-3.13.12-20260203/synthetic.tar.gz",
                "bytes": len(raw), "sha256": policy.compressed_sha256,
            },
            "archive_executable": {
                "archive_member": policy.executable_member,
                "destination_path": "services/api/.fund-runtime/cpython-3.13.12/bin/python3.13",
                "bytes": policy.executable_bytes, "mode": "0755", "sha256": policy.executable_sha256,
            },
        },
        "governed_paths": governed,
    }


def _synthetic_workspace(tmp_path, monkeypatch):
    raw, _, policy = _valid_archive()
    workspace = MODULE.BoundWorkspace.synthetic(tmp_path)
    archive = tmp_path / "services/api/private/runtimes/acquisition/python-3.13.12-20260203/synthetic.tar.gz"
    archive.write_bytes(raw)
    request = _synthetic_request(raw, policy)
    marker = MODULE.authority_marker("1" * 64, "2" * 64, "3" * 64, "4" * 64,
                                     {MODULE.SCRIPT_REL: "5" * 64, MODULE.TEST_REL: "6" * 64})
    monkeypatch.setattr(MODULE, "REAL_ARCHIVE_POLICY", policy)

    def synthetic_rename(parent_fd, source, destination):
        os.rename(source, destination, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        os.fsync(parent_fd)

    monkeypatch.setattr(MODULE, "rename_exclusive", synthetic_rename)
    return workspace, request, marker


def _assert_archive_policy(raw: bytes, stream: bytes, members=None):
    with pytest.raises(MODULE.ConstructionError) as exc:
        MODULE.validate_archive(raw, _policy(raw, stream, members))
    assert exc.value.code == "ARCHIVE_POLICY"


def test_import_has_no_filesystem_or_process_side_effect(monkeypatch):
    source = SCRIPT.read_text(encoding="ascii")
    assert "subprocess" not in source
    assert "os.system" not in source
    assert "os.exec" not in source
    assert "__main__" in source
    assert MODULE.REAL_ARCHIVE_POLICY.compressed_sha256 == "740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37"


def test_canonical_json_round_trip_and_rejects_noncanonical():
    value = {"z": [1, True], "a": "\N{SNOWMAN}"}
    raw = MODULE.canonical_json(value)
    assert raw == b'{"a":"\\u2603","z":[1,true]}\n'
    assert MODULE.parse_canonical_json(raw) == value
    with pytest.raises(MODULE.ConstructionError):
        MODULE.parse_canonical_json(b'{"z":1, "a":2}\n')


def test_valid_single_member_gzip_and_ustar():
    raw, _, policy = _valid_archive()
    entries = MODULE.validate_archive(raw, policy)
    assert [(e.path, e.kind, e.mode) for e in entries] == [
        ("bin/python3.13", "regular_file", 0o755),
        ("lib/module.py", "regular_file", 0o644),
        ("lib/runtime", "symbolic_link", 0),
    ]


@pytest.mark.parametrize("mutation", ["magic", "flags", "mtime", "xfl", "os"])
def test_gzip_rejects_nonexact_header(mutation):
    _, stream, _ = _valid_archive()
    header = bytearray(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff")
    offsets = {"magic": 0, "flags": 3, "mtime": 4, "xfl": 8, "os": 9}
    header[offsets[mutation]] ^= 1
    raw = _gzip(stream, header=bytes(header))
    _assert_archive_policy(raw, stream)


def test_gzip_rejects_bad_crc_and_concatenated_member():
    raw, stream, _ = _valid_archive()
    bad = raw[:-8] + struct.pack("<II", 0, len(stream))
    _assert_archive_policy(bad, stream)
    concatenated = raw + raw
    _assert_archive_policy(concatenated, stream)


def test_tar_rejects_bad_magic_version_checksum_and_type():
    _, valid, _ = _valid_archive()
    for offset, value in [(257, ord("x")), (263, ord("1")), (148, ord("7")), (156, ord("5"))]:
        stream = bytearray(valid)
        stream[offset] = value
        stream = bytes(stream)
        _assert_archive_policy(_gzip(stream), stream)


def test_tar_rejects_base256_numeric_and_nonzero_padding():
    _, valid, _ = _valid_archive()
    base256 = bytearray(valid)
    base256[124] = 0x80
    _assert_archive_policy(_gzip(bytes(base256)), bytes(base256))
    padding = bytearray(valid)
    first_size = len(b"synthetic-runtime")
    padding[512 + first_size] = 1
    _assert_archive_policy(_gzip(bytes(padding)), bytes(padding))


def test_tar_rejects_missing_end_block_and_trailing_nonzero():
    members = _members()
    one_end = _tar(members, trailing_blocks=1)
    _assert_archive_policy(_gzip(one_end), one_end, members)
    trailing = _tar(members) + b"x"
    _assert_archive_policy(_gzip(trailing), trailing, members)


@pytest.mark.parametrize("name", [
    "/python/bin/python3.13", "python/../bin/python3.13", "python//bin/python3.13",
    "other/bin/python3.13",
])
def test_tar_rejects_absolute_traversal_empty_and_wrong_prefix(name):
    members = _members()
    members[0] = dict(members[0], name=name)
    stream = _tar(members)
    executable = members[0]
    policy = MODULE.ArchivePolicy(
        compressed_bytes=len(_gzip(stream)), compressed_sha256=hashlib.sha256(_gzip(stream)).hexdigest(),
        uncompressed_bytes=len(stream), uncompressed_sha256=hashlib.sha256(stream).hexdigest(),
        member_count=3, regular_count=2, symlink_count=1, prefix="python/",
        executable_member=name, executable_bytes=len(executable["data"]),
        executable_sha256=hashlib.sha256(executable["data"]).hexdigest(),
    )
    with pytest.raises(MODULE.ConstructionError) as exc:
        MODULE.validate_archive(_gzip(stream), policy)
    assert exc.value.code == "ARCHIVE_POLICY"


def test_tar_rejects_duplicate_and_payload_ancestor():
    for members in [
        [_members()[0], _members()[0]],
        [_members()[0], {"name": "python/lib", "data": b"file"}, _members()[1]],
    ]:
        stream = _tar(members)
        policy = MODULE.ArchivePolicy(
            len(_gzip(stream)), hashlib.sha256(_gzip(stream)).hexdigest(), len(stream), hashlib.sha256(stream).hexdigest(),
            len(members), len(members), 0, "python/", "python/bin/python3.13",
            len(members[0]["data"]), hashlib.sha256(members[0]["data"]).hexdigest(),
        )
        with pytest.raises(MODULE.ConstructionError):
            MODULE.validate_archive(_gzip(stream), policy)


@pytest.mark.parametrize("target", ["/etc/passwd", "../../../outside", "", "./module.py", "a//b"])
def test_tar_rejects_escaping_or_nonnormal_symlink(target):
    members = _members()
    members[2] = dict(members[2], target=target)
    stream = _tar(members)
    _assert_archive_policy(_gzip(stream), stream, members)


def test_archive_executable_identity_is_mandatory():
    raw, stream, policy = _valid_archive()
    changed = MODULE.ArchivePolicy(**{**policy.__dict__, "executable_sha256": "0" * 64})
    with pytest.raises(MODULE.ConstructionError):
        MODULE.validate_archive(raw, changed)


def test_manifest_is_complete_canonical_and_ascii_sorted():
    raw, _, policy = _valid_archive()
    manifest = MODULE.build_manifest(MODULE.validate_archive(raw, policy), policy.compressed_sha256, "root/runtime")
    paths = [entry["path"] for entry in manifest["entries"]]
    assert paths == sorted(paths)
    assert paths == ["bin", "bin/python3.13", "lib", "lib/module.py", "lib/runtime"]
    assert MODULE.parse_canonical_json(MODULE.canonical_json(manifest)) == manifest


def test_extraction_never_follows_symlinks_and_enumeration_matches(tmp_path):
    raw, _, policy = _valid_archive()
    entries = MODULE.validate_archive(raw, policy)
    root = tmp_path / "runtime"
    root.mkdir(mode=0o700)
    root_fd = os.open(str(root), os.O_RDONLY | MODULE.O_DIRECTORY | MODULE.O_NOFOLLOW)
    try:
        MODULE.extract_entries(root_fd, entries)
        os.fchmod(root_fd, 0o755)
        observed = MODULE.enumerate_tree(root_fd)
    finally:
        os.close(root_fd)
    manifest = MODULE.build_manifest(entries, policy.compressed_sha256, "root/runtime")
    assert observed == manifest["entries"]
    assert (root / "lib" / "runtime").is_symlink()
    assert os.readlink(root / "lib" / "runtime") == "../bin/python3.13"
    assert stat.S_IMODE((root / "bin" / "python3.13").stat().st_mode) == 0o755


def test_extraction_rejects_preexisting_collision_without_overwrite(tmp_path):
    raw, _, policy = _valid_archive()
    entries = MODULE.validate_archive(raw, policy)
    root = tmp_path / "runtime"
    (root / "bin").mkdir(parents=True)
    original = root / "bin" / "python3.13"
    original.write_bytes(b"do-not-replace")
    root_fd = os.open(str(root), os.O_RDONLY | MODULE.O_DIRECTORY | MODULE.O_NOFOLLOW)
    try:
        with pytest.raises(FileExistsError):
            MODULE.extract_entries(root_fd, entries)
    finally:
        os.close(root_fd)
    assert original.read_bytes() == b"do-not-replace"


def test_extraction_rejects_parent_symlink_without_following_it(tmp_path):
    raw, _, policy = _valid_archive()
    entries = MODULE.validate_archive(raw, policy)
    root = tmp_path / "runtime"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    os.symlink(outside, root / "bin")
    root_fd = os.open(str(root), os.O_RDONLY | MODULE.O_DIRECTORY | MODULE.O_NOFOLLOW)
    try:
        with pytest.raises(FileExistsError):
            MODULE.extract_entries(root_fd, entries)
    finally:
        os.close(root_fd)
    assert list(outside.iterdir()) == []


def test_descriptor_snapshot_copies_and_reauthenticates_exact_bytes(tmp_path):
    raw, _, _ = _valid_archive()
    source = tmp_path / "source.gz"
    destination = tmp_path / "snapshot.gz"
    source.write_bytes(raw)
    source_fd = os.open(str(source), os.O_RDONLY | MODULE.O_NOFOLLOW)
    destination_fd = os.open(str(destination), os.O_RDWR | os.O_CREAT | os.O_EXCL | MODULE.O_NOFOLLOW, 0o600)
    try:
        observed = MODULE.copy_authenticated_descriptor(
            source_fd, destination_fd, len(raw), hashlib.sha256(raw).hexdigest())
    finally:
        os.close(destination_fd)
        os.close(source_fd)
    assert observed == raw == destination.read_bytes()


def test_atomic_publication_is_canonical_hardlink_then_cleans_pending(tmp_path):
    directory = os.open(str(tmp_path), os.O_RDONLY | MODULE.O_DIRECTORY)
    try:
        digest = MODULE.atomic_publish_json(directory, "receipt.pending", "receipt.json", {"z": 1, "a": 2})
    finally:
        os.close(directory)
    expected = b'{"a":2,"z":1}\n'
    assert (tmp_path / "receipt.json").read_bytes() == expected
    assert digest == hashlib.sha256(expected).hexdigest()
    assert not (tmp_path / "receipt.pending").exists()


def test_regular_tar_member_rejects_nonempty_linkname():
    raw, stream_original, policy = _valid_archive()
    stream = bytearray(zlib.decompress(raw[10:-8], -zlib.MAX_WBITS))
    assert bytes(stream) == stream_original
    stream[157:161] = b"link"
    stream[148:156] = b"        "
    checksum = sum(stream[:512])
    stream[148:156] = ("%06o\0 " % checksum).encode("ascii")
    attacked = _gzip(bytes(stream))
    attacked_policy = dataclasses.replace(
        policy, compressed_bytes=len(attacked), compressed_sha256=hashlib.sha256(attacked).hexdigest(),
        uncompressed_sha256=hashlib.sha256(stream).hexdigest())
    with pytest.raises(MODULE.ConstructionError):
        MODULE.validate_archive(attacked, attacked_policy)


def test_only_name_and_prefix_accept_full_width_ascii_fields():
    name = b"n" * 100
    prefix = b"p" * 155
    assert MODULE._cstring(name, "name", allow_full_width=True) == "n" * 100
    assert MODULE._cstring(prefix, "prefix", allow_empty=True, allow_full_width=True) == "p" * 155
    with pytest.raises(MODULE.ConstructionError):
        MODULE._cstring(name, "linkname")
    with pytest.raises(MODULE.ConstructionError):
        MODULE._cstring(b"n" * 99 + b"\xff", "name", allow_full_width=True)


def test_archive_accepts_exact_100_byte_ustar_name_under_all_other_rules():
    full_name = "python/" + "n" * 93
    members = [{"name": full_name, "data": b"x", "mode": 0o644}]
    stream = _tar(members)
    raw = _gzip(stream)
    policy = MODULE.ArchivePolicy(
        compressed_bytes=len(raw), compressed_sha256=hashlib.sha256(raw).hexdigest(),
        uncompressed_bytes=len(stream), uncompressed_sha256=hashlib.sha256(stream).hexdigest(),
        member_count=1, regular_count=1, symlink_count=0, prefix="python/",
        executable_member=full_name, executable_bytes=1,
        executable_sha256=hashlib.sha256(b"x").hexdigest(),
    )
    entries = MODULE.validate_archive(raw, policy)
    assert [entry.archive_path for entry in entries] == [full_name]


def test_only_name_may_ignore_authenticated_bytes_after_first_nul():
    field = b"python/path\0stale-authenticated-tail".ljust(100, b"\0")
    assert MODULE._cstring(
        field, "name", allow_full_width=True,
        ignore_tail_after_nul=True) == "python/path"
    with pytest.raises(MODULE.ConstructionError):
        MODULE._cstring(field, "prefix", allow_empty=True, allow_full_width=True)
    with pytest.raises(MODULE.ConstructionError):
        MODULE._cstring(field, "linkname")


def test_archive_uses_first_nul_name_and_still_validates_resulting_path():
    raw, stream, policy = _valid_archive()
    attacked_stream = bytearray(stream)
    nul = attacked_stream[:100].index(0)
    attacked_stream[nul + 1:nul + 6] = b"stale"
    attacked_stream[148:156] = b"        "
    checksum = sum(attacked_stream[:512])
    attacked_stream[148:156] = ("%06o\0 " % checksum).encode("ascii")
    attacked = _gzip(bytes(attacked_stream))
    attacked_policy = dataclasses.replace(
        policy, compressed_bytes=len(attacked),
        compressed_sha256=hashlib.sha256(attacked).hexdigest(),
        uncompressed_sha256=hashlib.sha256(attacked_stream).hexdigest())
    entries = MODULE.validate_archive(attacked, attacked_policy)
    assert entries[0].archive_path == _members()[0]["name"]


def test_marker_link_visible_then_publication_error_terminalizes_same_run(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    governed = request["governed_paths"]
    original_publish = MODULE.atomic_publish_json

    def fail_after_marker_visible(parent_fd, pending, final, value):
        digest = original_publish(parent_fd, pending, final, value)
        if final == os.path.basename(governed["authority_marker_final"]):
            raise OSError("synthetic post-link crash")
        return digest

    monkeypatch.setattr(MODULE, "atomic_publish_json", fail_after_marker_visible)
    try:
        with pytest.raises(OSError):
            MODULE._run_production(workspace, request, marker)
        assert (tmp_path / governed["authority_marker_final"]).exists()
        failure = MODULE.parse_canonical_json(
            (tmp_path / governed["failure_receipt_final"]).read_bytes())
        assert failure["error_code"] == "TERMINAL_PUBLICATION"
        assert not (tmp_path / governed["success_receipt_final"]).exists()
    finally:
        workspace.close()


def test_atomic_publication_never_replaces_final_and_preserves_it(tmp_path):
    final = tmp_path / "marker.json"
    final.write_bytes(b"existing\n")
    directory = os.open(str(tmp_path), os.O_RDONLY | MODULE.O_DIRECTORY)
    try:
        with pytest.raises(FileExistsError):
            MODULE.atomic_publish_json(directory, "marker.pending", "marker.json", {"status": "CONSUMED"})
    finally:
        os.close(directory)
    assert final.read_bytes() == b"existing\n"
    assert (tmp_path / "marker.pending").exists()


def test_pre_authority_pending_recovery_requires_exact_canonical_bytes(tmp_path):
    expected = MODULE.canonical_json({"status": "CONSUMED"})
    (tmp_path / "marker.pending").write_bytes(expected)
    directory = os.open(str(tmp_path), os.O_RDONLY | MODULE.O_DIRECTORY)
    try:
        digest = MODULE.recover_matching_pending(directory, "marker.pending", "marker.json", expected)
    finally:
        os.close(directory)
    assert digest == hashlib.sha256(expected).hexdigest()
    assert not (tmp_path / "marker.pending").exists()


def test_terminal_pending_recovery_only_unlinks_same_hardlink(tmp_path):
    final = tmp_path / "receipt.json"
    final.write_bytes(MODULE.canonical_json({"status": "FAILED"}))
    os.link(final, tmp_path / "receipt.pending")
    directory = os.open(str(tmp_path), os.O_RDONLY | MODULE.O_DIRECTORY)
    try:
        MODULE.recover_matching_pending(directory, "receipt.pending", "receipt.json")
    finally:
        os.close(directory)
    assert final.exists() and not (tmp_path / "receipt.pending").exists()


def test_terminal_pending_recovery_preserves_unrelated_evidence(tmp_path):
    (tmp_path / "receipt.json").write_bytes(MODULE.canonical_json({"status": "FAILED"}))
    (tmp_path / "receipt.pending").write_bytes(MODULE.canonical_json({"status": "OTHER"}))
    directory = os.open(str(tmp_path), os.O_RDONLY | MODULE.O_DIRECTORY)
    try:
        with pytest.raises(MODULE.ConstructionError):
            MODULE.recover_matching_pending(directory, "receipt.pending", "receipt.json")
    finally:
        os.close(directory)
    assert (tmp_path / "receipt.pending").exists()


def test_authority_marker_binds_every_governing_hash():
    file_hashes = {MODULE.SCRIPT_REL: "1" * 64, MODULE.TEST_REL: "2" * 64}
    marker = MODULE.authority_marker("3" * 64, "4" * 64, "5" * 64, "6" * 64, file_hashes)
    assert marker["status"] == "CONSUMED"
    assert marker["implementation_file_hashes"] == file_hashes
    assert marker["nonce"] == MODULE.NONCE


def test_request_review_rejects_nonzero_findings():
    review = {
        "artifact": "PMO1_phase_A_runtime_construction_v7_owner_decision_request_independent_review",
        "authority_assessment": {"least_authority": True, "prohibited_actions_preserved": True},
        "findings": ["bad"], "reviewed_request": {"path": MODULE.REQUEST_REL, "sha256": "a" * 64},
        "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True,
                     "no_files_modified": True}, "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass_for_owner_acceptance",
    }
    with pytest.raises(MODULE.ConstructionError):
        MODULE._validate_request_review(review, "a" * 64)


def test_one_attempt_marker_cannot_be_published_twice(tmp_path):
    directory = os.open(str(tmp_path), os.O_RDONLY | MODULE.O_DIRECTORY)
    value = {"status": "CONSUMED"}
    try:
        MODULE.atomic_publish_json(directory, "marker.pending", "marker.json", value)
        with pytest.raises(FileExistsError):
            MODULE.atomic_publish_json(directory, "marker.pending", "marker.json", value)
    finally:
        os.close(directory)
    assert json.loads((tmp_path / "marker.json").read_text()) == value


def test_wrong_invocation_fails_before_opening_host_runtime(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    opened = []
    monkeypatch.setattr(MODULE.os, "open", lambda *args, **kwargs: opened.append(args) or 0)
    with pytest.raises(MODULE.ConstructionError):
        MODULE.validate_invocation([])
    assert opened == []


def test_real_constructor_is_not_called_by_synthetic_suite(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("production constructor must not run in synthetic tests")
    monkeypatch.setattr(MODULE, "_run_production", forbidden)
    raw, _, policy = _valid_archive()
    assert len(MODULE.validate_archive(raw, policy)) == 3


def test_synthetic_end_to_end_construction_and_terminal_reentry(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    try:
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is True
        assert MODULE._run_production(workspace, request, marker) == 0
        assert (tmp_path / request["governed_paths"]["destination_root"] / "bin/python3.13").read_bytes() == b"synthetic-runtime"
        receipt = MODULE.parse_canonical_json((tmp_path / request["governed_paths"]["success_receipt_final"]).read_bytes())
        manifest_raw = (tmp_path / request["governed_paths"]["manifest_final"]).read_bytes()
        MODULE._validate_terminal_receipt(receipt, hashlib.sha256(MODULE.canonical_json(marker)).hexdigest(),
                                          True, request, manifest_raw)
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is False
        assert not (tmp_path / request["governed_paths"]["failure_receipt_final"]).exists()
    finally:
        workspace.close()


def test_interrupted_marker_reentry_publishes_failure_once(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    governed = request["governed_paths"]
    try:
        docs = workspace.directory("docs/fund")
        MODULE.atomic_publish_json(docs, ".marker.json.pending", ".marker.json", marker)
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is False
        failure_raw = (tmp_path / governed["failure_receipt_final"]).read_bytes()
        failure = MODULE.parse_canonical_json(failure_raw)
        assert failure["error_code"] == "INTERRUPTED_AFTER_CONSUMPTION"
        MODULE._validate_terminal_receipt(failure, hashlib.sha256(MODULE.canonical_json(marker)).hexdigest(),
                                          False, request, None)
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is False
        assert (tmp_path / governed["failure_receipt_final"]).read_bytes() == failure_raw
    finally:
        workspace.close()


def test_malformed_terminal_fails_before_pending_cleanup(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    governed = request["governed_paths"]
    try:
        docs = workspace.directory("docs/fund")
        MODULE.atomic_publish_json(docs, ".marker.json.pending", ".marker.json", marker)
        malformed = MODULE.canonical_json({"status": "FILESYSTEM_CONSTRUCTION_COMPLETE"})
        (tmp_path / governed["success_receipt_final"]).write_bytes(malformed)
        os.link(tmp_path / governed["success_receipt_final"], tmp_path / governed["success_receipt_pending"])
        with pytest.raises(MODULE.ConstructionError):
            MODULE.preflight_or_handle_reentry(workspace, request, marker)
        assert (tmp_path / governed["success_receipt_pending"]).exists()
        assert not (tmp_path / governed["failure_receipt_final"]).exists()
    finally:
        workspace.close()


def test_post_marker_failure_records_pending_hash_and_never_retries(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    governed = request["governed_paths"]
    original_publish = MODULE.atomic_publish_json

    def crash_at_manifest(parent_fd, pending, final, value):
        if final == "manifest.json":
            raw = MODULE.canonical_json(value)
            fd = os.open(pending, os.O_RDWR | os.O_CREAT | os.O_EXCL | MODULE.O_NOFOLLOW,
                         0o600, dir_fd=parent_fd)
            try:
                os.write(fd, raw)
                os.fsync(fd)
            finally:
                os.close(fd)
            raise MODULE.ConstructionError("MANIFEST_PUBLICATION", "synthetic crash")
        return original_publish(parent_fd, pending, final, value)

    monkeypatch.setattr(MODULE, "atomic_publish_json", crash_at_manifest)
    try:
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is True
        with pytest.raises(MODULE.ConstructionError):
            MODULE._run_production(workspace, request, marker)
        failure = MODULE.parse_canonical_json((tmp_path / governed["failure_receipt_final"]).read_bytes())
        assert failure["error_code"] == "MANIFEST_PUBLICATION"
        assert MODULE.lowercase_sha(failure["orphan_pending_hashes"]["manifest_pending"])
        assert not (tmp_path / governed["manifest_pending"]).exists()
        assert (tmp_path / governed["temporary_root"]).exists()
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is False
    finally:
        workspace.close()


def test_destination_parent_race_is_not_reused(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    governed = request["governed_paths"]
    try:
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is True
        raced = tmp_path / governed["destination_parent"]
        raced.mkdir()
        sentinel = raced / "owner-evidence"
        sentinel.write_bytes(b"preserve")
        with pytest.raises(FileExistsError):
            MODULE._run_production(workspace, request, marker)
        assert sentinel.read_bytes() == b"preserve"
        assert (tmp_path / governed["failure_receipt_final"]).exists()
        assert not (tmp_path / governed["destination_root"]).exists()
    finally:
        workspace.close()


def test_normal_failure_never_publishes_over_valid_success(tmp_path, monkeypatch):
    workspace, request, marker = _synthetic_workspace(tmp_path, monkeypatch)
    governed = request["governed_paths"]
    try:
        assert MODULE.preflight_or_handle_reentry(workspace, request, marker) is True
        MODULE._run_production(workspace, request, marker)
        marker_raw = MODULE.canonical_json(marker)
        MODULE._normal_failure(workspace, request, marker_raw, hashlib.sha256(marker_raw).hexdigest(),
                               "CONSTRUCTION_IO")
        assert (tmp_path / governed["success_receipt_final"]).exists()
        assert not (tmp_path / governed["failure_receipt_final"]).exists()
    finally:
        workspace.close()


def test_bound_workspace_operations_do_not_retraverse_repository(tmp_path, monkeypatch):
    workspace = MODULE.BoundWorkspace.synthetic(tmp_path)
    target = tmp_path / MODULE.REQUEST_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(MODULE.canonical_json({"artifact": "synthetic"}))
    monkeypatch.setattr(MODULE, "_walk_dir", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("retraversal")))
    try:
        value, digest = MODULE.load_gate(workspace, MODULE.REQUEST_REL)
        assert value == {"artifact": "synthetic"}
        assert digest == hashlib.sha256(target.read_bytes()).hexdigest()
    finally:
        workspace.close()


def test_hash_bound_gate_accepts_human_readable_json_without_weakening_hash(tmp_path):
    workspace = MODULE.BoundWorkspace.synthetic(tmp_path)
    target = tmp_path / MODULE.REQUEST_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = b'{\n  "artifact": "synthetic",\n  "schema_version": "1.0"\n}\n'
    target.write_bytes(raw)
    try:
        value, digest = MODULE.load_gate(
            workspace, MODULE.REQUEST_REL, hashlib.sha256(raw).hexdigest())
        assert value == {"artifact": "synthetic", "schema_version": "1.0"}
        assert digest == hashlib.sha256(raw).hexdigest()
        with pytest.raises(MODULE.ConstructionError):
            MODULE.load_gate(workspace, MODULE.REQUEST_REL, "0" * 64)
    finally:
        workspace.close()


def test_bound_runner_and_review_identity_reject_mutation(tmp_path):
    workspace = MODULE.BoundWorkspace.synthetic(tmp_path)
    runner = tmp_path / "services/api/app/fund_policy/runner.py"
    runner.write_bytes(b"runner\n")
    binding = {"path": "services/api/app/fund_policy/runner.py",
               "sha256": hashlib.sha256(b"runner\n").hexdigest()}
    try:
        MODULE.authenticate_bound_regular(workspace, binding)
        runner.write_bytes(b"changed\n")
        with pytest.raises(MODULE.ConstructionError):
            MODULE.authenticate_bound_regular(workspace, binding)
    finally:
        workspace.close()


def test_governed_option_tail_matches_main_argument_shape(tmp_path, monkeypatch):
    monkeypatch.chdir(MODULE.WORKSPACE)
    monkeypatch.setattr(MODULE.os, "environ", dict(MODULE.EXPECTED_ENV))
    host_bytes = b"host-runtime"
    monkeypatch.setattr(MODULE, "HOST_RUNTIME", str(tmp_path / "python3"))
    monkeypatch.setattr(MODULE, "HOST_RUNTIME_BYTES", len(host_bytes))
    monkeypatch.setattr(MODULE, "HOST_RUNTIME_SHA256", hashlib.sha256(host_bytes).hexdigest())
    (tmp_path / "python3").write_bytes(host_bytes)

    MODULE.validate_invocation(MODULE.EXPECTED_ARGV[2:])
    with pytest.raises(MODULE.ConstructionError):
        MODULE.validate_invocation(MODULE.EXPECTED_ARGV[1:])


def test_exact_apple_host_injections_are_normalized_but_substitutions_fail(tmp_path, monkeypatch):
    monkeypatch.chdir(MODULE.WORKSPACE)
    host_bytes = b"host-runtime"
    monkeypatch.setattr(MODULE, "HOST_RUNTIME", str(tmp_path / "python3"))
    monkeypatch.setattr(MODULE, "HOST_RUNTIME_BYTES", len(host_bytes))
    monkeypatch.setattr(MODULE, "HOST_RUNTIME_SHA256", hashlib.sha256(host_bytes).hexdigest())
    (tmp_path / "python3").write_bytes(host_bytes)
    supplied = dict(MODULE.EXPECTED_ENV)
    supplied.update(MODULE.HOST_INJECTED_ENV)
    monkeypatch.setattr(MODULE.os, "environ", supplied)
    MODULE.validate_invocation(MODULE.EXPECTED_ARGV[2:])
    supplied["SDKROOT"] = "/unexpected"
    with pytest.raises(MODULE.ConstructionError):
        MODULE.validate_invocation(MODULE.EXPECTED_ARGV[2:])
