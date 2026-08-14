from __future__ import annotations

import errno
import importlib.util
import itertools
import json
import os
import pathlib
import select
import stat
import sys
from types import SimpleNamespace

import pytest


ROOT = pathlib.Path(__file__).resolve().parents[3]
MODULE_PATH = ROOT / "services/api/scripts/attest_pmo1_phase_a_runtime_identity_v3.py"
SPEC = importlib.util.spec_from_file_location("pmo1_identity_v3", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
identity = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = identity
SPEC.loader.exec_module(identity)


def write(path: pathlib.Path, raw: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def canonical(value):
    return identity.canonical_json(value)


def make_dirs(root: pathlib.Path) -> None:
    for relative in identity.DescriptorTree.REQUIRED:
        (root / relative).mkdir(parents=True, exist_ok=True)


def runtime_fixture(tmp_path: pathlib.Path):
    root = tmp_path / "runtime"
    (root / "bin").mkdir(parents=True)
    (root / "lib").mkdir()
    (root / "bin/tool").write_bytes(b"tool")
    (root / "lib/data").write_bytes(b"data")
    (root / "alias").symlink_to("bin/tool")
    for path in (root, root / "bin", root / "lib"):
        path.chmod(0o755)
    (root / "bin/tool").chmod(0o755)
    (root / "lib/data").chmod(0o644)
    manifest = [
        {"path": "alias", "target": "bin/tool", "type": "symbolic_link"},
        {"mode": "0755", "path": "bin", "type": "directory"},
        {"bytes": 4, "mode": "0755", "path": "bin/tool", "sha256": identity.sha256_bytes(b"tool"), "type": "regular_file"},
        {"mode": "0755", "path": "lib", "type": "directory"},
        {"bytes": 4, "mode": "0644", "path": "lib/data", "sha256": identity.sha256_bytes(b"data"), "type": "regular_file"},
    ]
    return root, manifest


def open_root(path: pathlib.Path) -> int:
    return os.open(str(path), os.O_RDONLY | identity.O_DIRECTORY | identity.O_NOFOLLOW)


class PipeProcess:
    """A process-free Popen fixture backed only by local pipes."""

    def __init__(self, stdout=b"", stderr=b"", exit_code=0, running=False):
        out_r, self.out_w = os.pipe()
        err_r, self.err_w = os.pipe()
        self.stdout = os.fdopen(out_r, "rb", buffering=0)
        self.stderr = os.fdopen(err_r, "rb", buffering=0)
        os.write(self.out_w, stdout)
        os.write(self.err_w, stderr)
        self.returncode = None if running else exit_code
        self.final_code = exit_code
        self.kills = 0
        self.waits = 0
        if not running:
            os.close(self.out_w)
            os.close(self.err_w)
            self.out_w = self.err_w = -1

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        del timeout
        self.waits += 1
        return self.returncode

    def kill(self):
        self.kills += 1
        self.returncode = -9
        for name in ("out_w", "err_w"):
            fd = getattr(self, name)
            if fd >= 0:
                os.close(fd)
                setattr(self, name, -1)


class ImmediateSelector:
    def __init__(self):
        self.fds = {}

    def register(self, fd, events):
        del events
        self.fds[fd] = SimpleNamespace(fd=fd)

    def unregister(self, fd):
        self.fds.pop(fd, None)

    def select(self, timeout=None):
        del timeout
        if not self.fds:
            return []
        ready, _, _ = select.select(list(self.fds), [], [], 0)
        return [(self.fds[fd], 1) for fd in ready]

    def close(self):
        pass


class Clock:
    def __init__(self, step=0.1):
        self.value = 0.0
        self.step = step

    def __call__(self):
        self.value += self.step
        return self.value


def popen_for(process, observed=None):
    def factory(*args, **kwargs):
        if observed is not None:
            observed.append((args, kwargs))
        return process
    return factory


def test_module_import_has_no_outputs():
    assert not hasattr(identity, "_PRODUCTION_RESULT")


def test_private_construction_manifest_is_bound_at_mode_0600(monkeypatch):
    observed = {}
    manifest = {
        "archive_sha256": "740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37",
        "artifact": "PMO1_phase_A_runtime_construction_v7_tree_manifest",
        "destination_root": identity.RUNTIME_REL,
        "entries": [{"mode": "0755", "path": "d%04d" % i, "type": "directory"}
                    for i in range(2051)],
        "run_id": "pilot-project_owner-pmo1-runtime-construction-v7-001",
        "schema_version": "1.0",
    }
    def fake_read(tree, relative, expected_sha, canonical, mode="0644", maximum=0):
        del tree, expected_sha, canonical, maximum
        observed.update(relative=relative, mode=mode)
        return manifest, identity.MANIFEST_SHA256
    monkeypatch.setattr(identity, "_read_bound", fake_read)
    entries = identity.parse_manifest(object())
    assert len(entries) == 2051
    assert observed == {"relative": identity.MANIFEST_REL, "mode": "0600"}


def test_canonical_json_is_ascii_sorted_and_lf():
    assert canonical({"z": 1, "a": "\N{SNOWMAN}"}) == b'{"a":"\\u2603","z":1}\n'


def test_canonical_json_rejects_nan():
    with pytest.raises(identity.IdentityError):
        canonical({"x": float("nan")})


def test_parse_json_accepts_hash_bound_pretty_json():
    assert identity.parse_json(b'{\n  "x": 1\n}\n', False) == {"x": 1}


def test_parse_json_rejects_noncanonical_when_required():
    with pytest.raises(identity.IdentityError):
        identity.parse_json(b'{ "x": 1 }\n', True)


def test_parse_json_rejects_duplicate_keys():
    with pytest.raises(identity.IdentityError):
        identity.parse_json(b'{"x":1,"x":2}\n', False)


def test_parse_json_rejects_non_ascii():
    with pytest.raises(identity.IdentityError):
        identity.parse_json('{"x":"\N{SNOWMAN}"}\n'.encode(), False)


def test_sha256_known_value():
    assert identity.sha256_bytes(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_parse_args_accepts_exact_contract():
    identity.parse_args(identity.EXPECTED_ARGV[2:])


def test_child_command_is_bytecode_disabled_with_exact_seven_field_output():
    assert identity.CHILD_ARGV[1:5] == ["-B", "-I", "-S", "-E"]
    assert identity.EXPECTED_STDOUT == b"cpython|3.13.12|darwin|arm64|1|1|1\n"
    assert identity.EXPECTED_STDOUT.rstrip(b"\n").count(b"|") == 6
    assert "dont_write_bytecode" in identity.IDENTITY_CODE


@pytest.mark.parametrize("index", range(0, 16, 2))
def test_parse_args_rejects_each_substituted_path(index):
    argv = identity.EXPECTED_ARGV[2:].copy()
    argv[index + 1] += ".substituted"
    with pytest.raises(identity.IdentityError):
        identity.parse_args(argv)


def test_descriptor_tree_retains_complete_ancestry(tmp_path):
    make_dirs(tmp_path)
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert set(tree.fds) == {"", *identity.DescriptorTree.REQUIRED}
        assert all(stat.S_ISDIR(os.fstat(fd).st_mode) for fd in tree.fds.values())
    assert tree.fds == {}


def test_descriptor_tree_rejects_symlink_ancestor(tmp_path):
    make_dirs(tmp_path)
    target = tmp_path / "real-bin"
    target.mkdir()
    (tmp_path / identity.RUNTIME_REL / "bin").rmdir()
    (tmp_path / identity.RUNTIME_REL / "bin").symlink_to(target)
    with pytest.raises(OSError):
        with identity.DescriptorTree(str(tmp_path)):
            pass


def test_runtime_tree_exact_match(tmp_path):
    root, manifest = runtime_fixture(tmp_path)
    fd = open_root(root)
    try:
        assert identity.authenticate_runtime_tree(fd, manifest) == identity.MANIFEST_SHA256
    finally:
        os.close(fd)


@pytest.mark.parametrize("mutation", ["extra", "missing", "bytes", "file_mode", "dir_mode", "symlink", "fifo"])
def test_runtime_tree_rejects_drift(tmp_path, mutation):
    root, manifest = runtime_fixture(tmp_path)
    if mutation == "extra":
        (root / "extra").write_bytes(b"x")
    elif mutation == "missing":
        (root / "lib/data").unlink()
    elif mutation == "bytes":
        (root / "lib/data").write_bytes(b"xxxx")
    elif mutation == "file_mode":
        (root / "lib/data").chmod(0o600)
    elif mutation == "dir_mode":
        (root / "lib").chmod(0o700)
    elif mutation == "symlink":
        (root / "alias").unlink()
        (root / "alias").symlink_to("lib/data")
    else:
        (root / "pipe").unlink(missing_ok=True)
        os.mkfifo(root / "pipe")
    fd = open_root(root)
    try:
        with pytest.raises(identity.IdentityError) as error:
            identity.authenticate_runtime_tree(fd, manifest)
        assert error.value.code == "TREE_AUTHENTICATION"
    finally:
        os.close(fd)


def test_runtime_tree_rejects_hardlink(tmp_path):
    root, manifest = runtime_fixture(tmp_path)
    os.link(root / "lib/data", root / "lib/hard")
    fd = open_root(root)
    try:
        with pytest.raises(identity.IdentityError, match="hard-linked"):
            identity.authenticate_runtime_tree(fd, manifest)
    finally:
        os.close(fd)


@pytest.mark.parametrize(
    "stdout,stderr,exit_code,expected",
    [
        (identity.EXPECTED_STDOUT, b"", 0, None),
        (identity.EXPECTED_STDOUT, b"", 7, "CHILD_EXIT"),
        (identity.EXPECTED_STDOUT, b"warning", 0, "STDERR_DIFFER"),
        (b"wrong\n", b"", 0, "STDOUT_DIFFER"),
        (b"wrong\n", b"warning", 9, "CHILD_EXIT"),
    ],
)
def test_supervision_normal_classification_precedence(stdout, stderr, exit_code, expected):
    process = PipeProcess(stdout, stderr, exit_code)
    observed = []
    result = identity.supervise_child(popen_for(process, observed), ImmediateSelector, Clock())
    assert result.code == expected
    assert observed[0][0][0] == identity.CHILD_ARGV
    kwargs = observed[0][1]
    assert kwargs["env"] == {} and kwargs["shell"] is False and kwargs["cwd"] == identity.WORKSPACE
    assert kwargs["executable"] == identity.EXECUTABLE_ABS and kwargs["close_fds"] is True


@pytest.mark.parametrize("stream,expected", [("stdout", "STDOUT_LIMIT"), ("stderr", "STDERR_LIMIT")])
def test_supervision_enforces_incremental_stream_limit(stream, expected):
    payloads = {"stdout": b"", "stderr": b""}
    payloads[stream] = b"x" * 129
    result = identity.supervise_child(popen_for(PipeProcess(**payloads)), ImmediateSelector, Clock())
    assert result.code == expected
    assert len(getattr(result, stream)) == 129


def test_supervision_stdout_overflow_precedes_stderr_overflow():
    result = identity.supervise_child(
        popen_for(PipeProcess(b"x" * 129, b"y" * 129)), ImmediateSelector, Clock())
    assert result.code == "STDOUT_LIMIT"


def test_supervision_timeout_kills_and_reaps():
    process = PipeProcess(running=True)
    result = identity.supervise_child(popen_for(process), ImmediateSelector, Clock(step=1.1))
    assert result.code == "TIMEOUT"
    assert process.kills == 1 and process.returncode == -9 and process.waits >= 1


class RaisingSelector(ImmediateSelector):
    def select(self, timeout=None):
        del timeout
        raise OSError("synthetic selector failure")


def test_supervision_selector_exception_kills_and_reaps():
    process = PipeProcess(running=True)
    with pytest.raises(OSError, match="selector failure"):
        identity.supervise_child(popen_for(process), RaisingSelector, Clock())
    assert process.kills == 1 and process.waits >= 1 and process.returncode == -9


def test_supervision_exceptional_cleanup_deadline_is_classified_after_reap():
    class SlowCleanupProcess(PipeProcess):
        def wait(self, timeout=None):
            self.waits += 1
            if timeout is not None:
                raise identity.subprocess.TimeoutExpired(identity.CHILD_ARGV, timeout)
            self.returncode = -9
            return self.returncode

    process = SlowCleanupProcess(running=True)
    result = identity.supervise_child(popen_for(process), RaisingSelector, Clock())
    assert result.code == "CLEANUP_DEADLINE"
    assert process.kills == 1 and process.waits == 2 and process.returncode == -9


def test_supervision_drain_exception_kills_and_reaps(monkeypatch):
    process = PipeProcess(stdout=b"x", running=True)
    monkeypatch.setattr(identity, "_drain", lambda *args: (_ for _ in ()).throw(OSError("drain failure")))
    with pytest.raises(OSError, match="drain failure"):
        identity.supervise_child(popen_for(process), ImmediateSelector, Clock())
    assert process.kills == 1 and process.waits >= 1 and process.returncode == -9


def test_supervision_missing_pipe_kills_and_reaps():
    process = PipeProcess(running=True)
    process.stdout.close()
    process.stdout = None
    with pytest.raises(identity.IdentityError, match="pipes unavailable"):
        identity.supervise_child(popen_for(process), ImmediateSelector, Clock())
    assert process.kills == 1 and process.waits >= 1


def test_supervision_set_blocking_failure_kills_and_reaps(monkeypatch):
    process = PipeProcess(running=True)
    monkeypatch.setattr(identity.os, "set_blocking", lambda *args: (_ for _ in ()).throw(OSError("blocking failure")))
    with pytest.raises(OSError, match="blocking failure"):
        identity.supervise_child(popen_for(process), ImmediateSelector, Clock())
    assert process.kills == 1 and process.waits >= 1


def test_supervision_selector_construction_failure_kills_and_reaps():
    process = PipeProcess(running=True)
    def fail_selector():
        raise OSError("selector construction failure")
    with pytest.raises(OSError, match="selector construction failure"):
        identity.supervise_child(popen_for(process), fail_selector, Clock())
    assert process.kills == 1 and process.waits >= 1


class RegisterFailureSelector(ImmediateSelector):
    def register(self, fd, events):
        del fd, events
        raise OSError("register failure")


def test_supervision_selector_registration_failure_kills_and_reaps():
    process = PipeProcess(running=True)
    with pytest.raises(OSError, match="register failure"):
        identity.supervise_child(popen_for(process), RegisterFailureSelector, Clock())
    assert process.kills == 1 and process.waits >= 1


def test_supervision_initial_clock_failure_kills_and_reaps():
    process = PipeProcess(running=True)
    def fail_clock():
        raise OSError("clock failure")
    with pytest.raises(OSError, match="clock failure"):
        identity.supervise_child(popen_for(process), ImmediateSelector, fail_clock)
    assert process.kills == 1 and process.waits >= 1


class CloseFailureSelector(ImmediateSelector):
    def close(self):
        raise OSError("close failure")


def test_supervision_selector_close_does_not_mask_result_or_reaping():
    process = PipeProcess(identity.EXPECTED_STDOUT, b"", 0)
    result = identity.supervise_child(popen_for(process), CloseFailureSelector, Clock())
    assert result.code is None and process.waits >= 1


def test_public_receipt_exact_runner_shape():
    receipt = identity.public_receipt()
    assert set(receipt) == {"artifact", "authority", "executable", "schema_version", "status"}
    assert receipt["authority"] == identity.ZERO_AUTHORITY
    assert receipt["executable"]["version"] == "3.13.12"


def test_private_evidence_exact_hash_relationships():
    executable = {"bytes": 50264, "device": 1, "inode": 2, "mode": "0755", "sha256": identity.EXECUTABLE_SHA256}
    child = identity.ChildResult(None, 0, identity.EXPECTED_STDOUT, b"")
    value = identity.private_evidence("a" * 64, executable, executable, child)
    assert value["child"]["argv_sha256"] == identity.sha256_bytes(canonical(identity.CHILD_ARGV))
    assert value["child"]["stdout_sha256"] == identity.sha256_bytes(identity.EXPECTED_STDOUT)
    assert value["child"]["stderr_sha256"] == identity.sha256_bytes(b"")


def test_private_evidence_rejects_pre_post_identity_change():
    pre = {"bytes": 50264, "device": 1, "inode": 2, "mode": "0755", "sha256": identity.EXECUTABLE_SHA256}
    post = dict(pre, inode=3)
    with pytest.raises(identity.IdentityError) as error:
        identity.private_evidence("a" * 64, pre, post, identity.ChildResult(None, 0, identity.EXPECTED_STDOUT, b""))
    assert error.value.code == "POST_RUNTIME_DRIFT"


def output_tree(tmp_path):
    make_dirs(tmp_path)
    return identity.DescriptorTree(str(tmp_path))


def test_atomic_publish_is_canonical_durable_and_absent_only(tmp_path):
    with output_tree(tmp_path) as tree:
        digest = identity.atomic_publish(tree, identity.OUTPUTS["authority_marker_pending"],
                                         identity.OUTPUTS["authority_marker_final"], {"z": 1, "a": 2}, 0o600)
        final = tmp_path / identity.OUTPUTS["authority_marker_final"]
        assert final.read_bytes() == b'{"a":2,"z":1}\n'
        assert stat.S_IMODE(final.stat().st_mode) == 0o600
        assert digest == identity.sha256_bytes(final.read_bytes())
        assert not (tmp_path / identity.OUTPUTS["authority_marker_pending"]).exists()
        with pytest.raises(FileExistsError):
            identity.atomic_publish(tree, identity.OUTPUTS["authority_marker_pending"],
                                    identity.OUTPUTS["authority_marker_final"], {"a": 3}, 0o600)


def test_recover_matching_terminal_pending_hardlink(tmp_path):
    with output_tree(tmp_path) as tree:
        identity.atomic_publish(tree, identity.OUTPUTS["public_receipt_pending"],
                                identity.OUTPUTS["public_receipt_final"], identity.public_receipt(), 0o644)
        final = tmp_path / identity.OUTPUTS["public_receipt_final"]
        pending = tmp_path / identity.OUTPUTS["public_receipt_pending"]
        os.link(final, pending)
        digest = identity.recover_pending(tree, "public_receipt_pending", "public_receipt_final", None, False)
        assert digest == identity.sha256_bytes(final.read_bytes()) and not pending.exists()


def test_recover_rejects_different_pending_and_final(tmp_path):
    with output_tree(tmp_path) as tree:
        write(tmp_path / identity.OUTPUTS["public_receipt_final"], canonical(identity.public_receipt()), 0o644)
        write(tmp_path / identity.OUTPUTS["public_receipt_pending"], canonical({"bad": True}), 0o644)
        with pytest.raises(identity.IdentityError):
            identity.recover_pending(tree, "public_receipt_pending", "public_receipt_final", None, False)


def test_preauthority_marker_pending_recovery_requires_exact_bytes(tmp_path):
    with output_tree(tmp_path) as tree:
        expected = canonical({"marker": True})
        write(tmp_path / identity.OUTPUTS["authority_marker_pending"], expected, 0o600)
        assert identity.recover_pending(tree, "authority_marker_pending", None, expected, True) == identity.sha256_bytes(expected)
        write(tmp_path / identity.OUTPUTS["authority_marker_pending"], canonical({"marker": False}), 0o600)
        with pytest.raises(identity.IdentityError):
            identity.recover_pending(tree, "authority_marker_pending", None, expected, True)


def expected_publication_action(authority, private, public, failure):
    if authority == "ABSENT":
        return "FRESH" if (private, public, failure) == ("ABSENT",) * 3 else "CONFLICT"
    if authority == "PENDING":
        return "PREFLIGHT_MARKER_PENDING" if (private, public, failure) == ("ABSENT",) * 3 else "CONFLICT"
    public_final = public in ("FINAL", "BOTH")
    failure_final = failure in ("FINAL", "BOTH")
    if public_final and failure_final:
        return "CONFLICT"
    if public_final:
        return "PUBLIC_TERMINAL" if failure == "ABSENT" and private in ("FINAL", "BOTH") else "CONFLICT"
    if failure_final:
        return "FAILURE_TERMINAL" if public == "ABSENT" and private in ("ABSENT", "FINAL", "BOTH") else "CONFLICT"
    if public == "PENDING":
        return "PUBLIC_PENDING" if failure == "ABSENT" and private in ("FINAL", "BOTH") else "CONFLICT"
    if failure == "PENDING":
        return "FAILURE_PENDING" if public == "ABSENT" and private in ("ABSENT", "FINAL", "BOTH") else "CONFLICT"
    if private in ("PENDING", "FINAL", "BOTH"):
        return "PRIVATE_CONTINUE"
    return "INTERRUPTED_AFTER_AUTHORITY"


@pytest.mark.parametrize(
    "authority,private,public,failure",
    list(itertools.product(identity.PAIR_STATES, repeat=4)),
)
def test_exhaustive_four_pair_publication_state_matrix(authority, private, public, failure):
    expected = expected_publication_action(authority, private, public, failure)
    assert identity.classify_publication_state(authority, private, public, failure) == expected
    assert identity.classify_publication_state(authority, private, public, failure) == expected


@pytest.mark.parametrize("pair", ["authority_marker", "private_execution_evidence",
                                  "public_receipt", "failure_receipt"])
@pytest.mark.parametrize("state", identity.PAIR_STATES)
def test_publication_pair_state_observation_covers_all_pair_states(tmp_path, pair, state):
    with output_tree(tmp_path) as tree:
        pending = tmp_path / identity.OUTPUTS[pair + "_pending"]
        final = tmp_path / identity.OUTPUTS[pair + "_final"]
        mode = 0o644 if pair == "public_receipt" else 0o600
        if state in ("PENDING", "BOTH"):
            write(pending, b"pending", mode)
        if state in ("FINAL", "BOTH"):
            write(final, b"final", mode)
        assert identity.publication_pair_states(tree)[pair] == state


@pytest.mark.parametrize("kind,expected", [
    ("absent", "ABSENT"), ("regular", "PRESENT_REGULAR"), ("directory", "PRESENT_DIRECTORY"),
    ("symlink", "PRESENT_SYMLINK"), ("fifo", "PRESENT_OTHER"),
])
def test_path_snapshot_closed_result_grammar(tmp_path, kind, expected):
    with output_tree(tmp_path) as tree:
        path = tmp_path / identity.OUTPUTS["authority_marker_final"]
        if kind == "regular":
            write(path, b"x", 0o600)
        elif kind == "directory":
            path.mkdir()
        elif kind == "symlink":
            path.symlink_to("missing")
        elif kind == "fifo":
            os.mkfifo(path)
        row = identity.path_snapshot(tree)[0]
        assert row == {"errno": None, "path": identity.OUTPUTS["authority_marker_final"],
                       "result": expected, "sequence": 1}


@pytest.mark.parametrize("code", [
    "CHILD_EXIT", "CLEANUP_DEADLINE", "EVIDENCE_CONFLICT", "INTERRUPTED_AFTER_AUTHORITY",
    "POST_RUNTIME_DRIFT", "STDERR_DIFFER", "STDERR_LIMIT", "STDOUT_DIFFER", "STDOUT_LIMIT",
    "TIMEOUT", "TREE_AUTHENTICATION",
])
def test_failure_receipt_accepts_every_closed_error_code(tmp_path, code):
    with output_tree(tmp_path) as tree:
        hashes = {key: None for key in ("authority_marker_pending", "failure_receipt_pending",
                                        "private_execution_evidence_pending", "public_receipt_pending")}
        value = identity.failure_receipt(tree, "a" * 64, code, hashes)
        assert value["error_code"] == code and len(value["observed_paths"]) == 8


def test_failure_receipt_rejects_unknown_code(tmp_path):
    with output_tree(tmp_path) as tree:
        hashes = {key: None for key in ("authority_marker_pending", "failure_receipt_pending",
                                        "private_execution_evidence_pending", "public_receipt_pending")}
        with pytest.raises(identity.IdentityError):
            identity.failure_receipt(tree, "a" * 64, "RETRY", hashes)


def make_gate_workspace(tmp_path, monkeypatch):
    make_dirs(tmp_path)
    for version, relative in identity.DESIGN_RELS.items():
        write(tmp_path / relative, (ROOT / relative).read_bytes())
    write(tmp_path / identity.REVIEW_REL, (ROOT / identity.REVIEW_REL).read_bytes())
    write(tmp_path / identity.ACCEPTANCE_REL, (ROOT / identity.ACCEPTANCE_REL).read_bytes())
    write(tmp_path / identity.CONSTRUCTION_REVIEW_REL, (ROOT / identity.CONSTRUCTION_REVIEW_REL).read_bytes())
    script_rel = "services/api/scripts/synthetic_identity.py"
    test_rel = "services/api/tests/test_synthetic_identity.py"
    write(tmp_path / script_rel, b"script\n")
    write(tmp_path / test_rel, b"tests\n")
    monkeypatch.setattr(identity, "SCRIPT_REL", script_rel)
    monkeypatch.setattr(identity, "TEST_REL", test_rel)
    reviewed = {script_rel: identity.sha256_bytes(b"script\n"), test_rel: identity.sha256_bytes(b"tests\n")}
    governing = {"owner_acceptance": identity.ACCEPTANCE_SHA256, "request_review": identity.REQUEST_REVIEW_SHA256,
                 **{version + "_request": digest for version, digest in identity.DESIGN_HASHES.items()}}
    implementation = {
        "artifact": "PMO1_phase_A_runtime_identity_v3_implementation_independent_review",
        "findings": [], "governing_hashes": governing,
        "reviewed_files": {key: reviewed[key] for key in sorted(reviewed)},
        "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True, "no_files_modified": True},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "test_evidence": {"passed": True, "synthetic_only": True, "test_file": test_rel, "tests_run": 73},
        "verdict": "pass_for_later_owner_execution_gate",
    }
    write(tmp_path / identity.IMPLEMENTATION_REVIEW_REL, canonical(implementation))
    implementation_hash = identity.sha256_bytes(canonical(implementation))
    recovery = {"artifact": "PMO1_phase_A_runtime_recovery_v1_success_receipt",
                "runtime_tree_manifest_sha256": identity.MANIFEST_SHA256, "status": "RECOVERY_COMPLETE"}
    write(tmp_path / identity.RECOVERY_SUCCESS_REL, canonical(recovery), 0o600)
    recovery_hash = identity.sha256_bytes(canonical(recovery))
    recovery_review = {"artifact": "PMO1_phase_A_runtime_recovery_v1_terminal_independent_review",
                       "findings": [], "reviewed_success_receipt_sha256": recovery_hash,
                       "reviewer": {"identity": "independent_codex_reviewer",
                                    "independent_from_implementation_and_execution": True,
                                    "no_files_modified": True},
                       "runtime_tree_manifest_sha256": identity.MANIFEST_SHA256, "schema_version": "1.0",
                       "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
                       "verdict": "accept_runtime_recovery_complete"}
    write(tmp_path / identity.RECOVERY_TERMINAL_REVIEW_REL, canonical(recovery_review))
    recovery_review_hash = identity.sha256_bytes(canonical(recovery_review))
    execution = {
        "artifact": "PMO1_phase_A_runtime_identity_v3_execution_owner_acceptance",
        "authority": {"identity_successor_execution": True, "runtime_recovery_execution": False,
                      "allocation": False, "deployment": False, "orders": False, "trades": False},
        "bindings": {"implementation_review_sha256": implementation_hash,
                     "recovery_success_sha256": recovery_hash,
                     "recovery_terminal_review_sha256": recovery_review_hash,
                     "script_sha256": reviewed[script_rel], "tests_sha256": reviewed[test_rel]},
        "owner_profile_id": "pilot_project_owner_personal_fund", "run_id": identity.RUN_ID,
        "schema_version": "1.0", "status": "accepted_for_exactly_one_identity_v3_attempt_only",
    }
    write(tmp_path / identity.EXECUTION_ACCEPTANCE_REL, canonical(execution))
    governing.update({"recovery_success": recovery_hash,
                      "recovery_terminal_review": recovery_review_hash,
                      "execution_acceptance": identity.sha256_bytes(canonical(execution))})
    return governing, reviewed


def test_validate_gates_exact_composite(tmp_path, monkeypatch):
    governing, reviewed = make_gate_workspace(tmp_path, monkeypatch)
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.validate_gates(tree) == (governing, reviewed)


@pytest.mark.parametrize("field", ["artifact", "reviewer_identity", "reviewer_independence",
                                    "reviewer_no_files_modified", "schema_version"])
def test_validate_gates_rejects_inexact_recovery_review_schema(tmp_path, monkeypatch, field):
    make_gate_workspace(tmp_path, monkeypatch)
    path = tmp_path / identity.RECOVERY_TERMINAL_REVIEW_REL
    value = json.loads(path.read_text())
    if field == "artifact":
        value["artifact"] += "_changed"
    elif field == "reviewer_identity":
        value["reviewer"]["identity"] = "implementation_author"
    elif field == "reviewer_independence":
        value["reviewer"]["independent_from_implementation_and_execution"] = False
    elif field == "reviewer_no_files_modified":
        value["reviewer"]["no_files_modified"] = False
    else:
        value["schema_version"] = "2.0"
    path.write_bytes(canonical(value))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        with pytest.raises(identity.IdentityError, match="recovery terminal review"):
            identity.validate_gates(tree)


@pytest.mark.parametrize("target", ["v1", "v4", "review", "acceptance", "implementation", "construction",
                                     "recovery", "recovery_review", "execution"])
def test_validate_gates_rejects_each_tampered_layer(tmp_path, monkeypatch, target):
    make_gate_workspace(tmp_path, monkeypatch)
    paths = {"review": identity.REVIEW_REL, "acceptance": identity.ACCEPTANCE_REL,
             "implementation": identity.IMPLEMENTATION_REVIEW_REL, "construction": identity.CONSTRUCTION_REVIEW_REL,
             "recovery": identity.RECOVERY_SUCCESS_REL, "recovery_review": identity.RECOVERY_TERMINAL_REVIEW_REL,
             "execution": identity.EXECUTION_ACCEPTANCE_REL}
    relative = identity.DESIGN_RELS[target] if target in identity.DESIGN_RELS else paths[target]
    path = tmp_path / relative
    path.write_bytes(path.read_bytes() + b" ")
    with identity.DescriptorTree(str(tmp_path)) as tree:
        with pytest.raises(identity.IdentityError):
            identity.validate_gates(tree)


def orchestration_workspace(tmp_path, monkeypatch, child=None):
    make_dirs(tmp_path)
    host = tmp_path / "host-python"
    host.write_bytes(b"host")
    host.chmod(0o755)
    monkeypatch.setattr(identity, "HOST_RUNTIME", str(host))
    monkeypatch.setattr(identity, "HOST_RUNTIME_BYTES", 4)
    monkeypatch.setattr(identity, "HOST_RUNTIME_SHA256", identity.sha256_bytes(b"host"))
    governing = {"owner_acceptance": "a" * 64}
    implementation = {identity.SCRIPT_REL: "b" * 64, identity.TEST_REL: "c" * 64}
    monkeypatch.setattr(identity, "validate_gates", lambda tree: (governing, implementation))
    monkeypatch.setattr(identity, "parse_manifest", lambda tree: [])
    monkeypatch.setattr(identity, "authenticate_runtime_tree", lambda fd, manifest: identity.MANIFEST_SHA256)
    executable = {"bytes": 50264, "device": 1, "inode": 2, "mode": "0755", "sha256": identity.EXECUTABLE_SHA256}
    devnull = os.open("/dev/null", os.O_RDONLY)
    monkeypatch.setattr(identity, "executable_identity", lambda bin_fd, retained_fd=None: (devnull, dict(executable)))
    result = child or identity.ChildResult(None, 0, identity.EXPECTED_STDOUT, b"")
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: result)
    return governing, implementation, devnull


def test_run_identity_success_then_terminal_reentry_never_invokes_again(tmp_path, monkeypatch):
    orchestration_workspace(tmp_path, monkeypatch)
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "COMPLETE"
        assert (tmp_path / identity.OUTPUTS["public_receipt_final"]).exists()
        assert (tmp_path / identity.OUTPUTS["private_execution_evidence_final"]).exists()
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: pytest.fail("re-entry invoked child"))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "COMPLETE"


def test_run_identity_cleans_valid_private_pending_and_final_beside_terminal(tmp_path, monkeypatch):
    orchestration_workspace(tmp_path, monkeypatch)
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "COMPLETE"
    private_final = tmp_path / identity.OUTPUTS["private_execution_evidence_final"]
    private_pending = tmp_path / identity.OUTPUTS["private_execution_evidence_pending"]
    os.link(private_final, private_pending)
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: pytest.fail("terminal cleanup invoked child"))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "COMPLETE"
    assert private_final.exists() and not private_pending.exists()


def test_run_identity_child_failure_is_terminal_no_retry(tmp_path, monkeypatch):
    orchestration_workspace(tmp_path, monkeypatch, identity.ChildResult("STDOUT_DIFFER", 0, b"wrong\n", b""))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "FAILED_NO_RETRY"
    failure = json.loads((tmp_path / identity.OUTPUTS["failure_receipt_final"]).read_text())
    assert failure["error_code"] == "STDOUT_DIFFER"
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: pytest.fail("failure re-entry invoked child"))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "FAILED_NO_RETRY"


def test_run_identity_interrupted_marker_becomes_failure_without_child(tmp_path, monkeypatch):
    governing, implementation, _ = orchestration_workspace(tmp_path, monkeypatch)
    marker = identity.authority_marker(governing, implementation)
    write(tmp_path / identity.OUTPUTS["authority_marker_final"], canonical(marker), 0o600)
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: pytest.fail("interrupted re-entry invoked child"))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "FAILED_NO_RETRY"
    failure = json.loads((tmp_path / identity.OUTPUTS["failure_receipt_final"]).read_text())
    assert failure["error_code"] == "INTERRUPTED_AFTER_AUTHORITY"


def test_run_identity_promotes_valid_failure_pending_without_child(tmp_path, monkeypatch):
    governing, implementation, _ = orchestration_workspace(tmp_path, monkeypatch)
    marker = identity.authority_marker(governing, implementation)
    marker_raw = canonical(marker)
    marker_hash = identity.sha256_bytes(marker_raw)
    write(tmp_path / identity.OUTPUTS["authority_marker_final"], marker_raw, 0o600)
    hashes = {key: None for key in ("authority_marker_pending", "failure_receipt_pending",
                                    "private_execution_evidence_pending", "public_receipt_pending")}
    with identity.DescriptorTree(str(tmp_path)) as tree:
        failure = identity.failure_receipt(tree, marker_hash, "TIMEOUT", hashes)
    write(tmp_path / identity.OUTPUTS["failure_receipt_pending"], canonical(failure), 0o600)
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: pytest.fail("pending promotion invoked child"))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "FAILED_NO_RETRY"
    assert (tmp_path / identity.OUTPUTS["failure_receipt_final"]).exists()
    assert not (tmp_path / identity.OUTPUTS["failure_receipt_pending"]).exists()


def test_run_identity_promotes_private_pending_and_terminalizes_without_child(tmp_path, monkeypatch):
    governing, implementation, _ = orchestration_workspace(tmp_path, monkeypatch)
    marker = identity.authority_marker(governing, implementation)
    marker_raw = canonical(marker)
    marker_hash = identity.sha256_bytes(marker_raw)
    executable = {"bytes": 50264, "device": 1, "inode": 2, "mode": "0755",
                  "sha256": identity.EXECUTABLE_SHA256}
    private = identity.private_evidence(
        marker_hash, executable, executable,
        identity.ChildResult(None, 0, identity.EXPECTED_STDOUT, b""))
    write(tmp_path / identity.OUTPUTS["authority_marker_final"], marker_raw, 0o600)
    write(tmp_path / identity.OUTPUTS["private_execution_evidence_pending"], canonical(private), 0o600)
    monkeypatch.setattr(identity, "supervise_child", lambda *args, **kwargs: pytest.fail("private reentry invoked child"))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        assert identity.run_identity(tree) == "COMPLETE"
    assert (tmp_path / identity.OUTPUTS["private_execution_evidence_final"]).exists()
    assert (tmp_path / identity.OUTPUTS["public_receipt_final"]).exists()


def test_run_identity_rejects_unrelated_pending_without_promotion(tmp_path, monkeypatch):
    governing, implementation, _ = orchestration_workspace(tmp_path, monkeypatch)
    marker = identity.authority_marker(governing, implementation)
    marker_raw = canonical(marker)
    marker_hash = identity.sha256_bytes(marker_raw)
    write(tmp_path / identity.OUTPUTS["authority_marker_final"], marker_raw, 0o600)
    hashes = {key: None for key in ("authority_marker_pending", "failure_receipt_pending",
                                    "private_execution_evidence_pending", "public_receipt_pending")}
    with identity.DescriptorTree(str(tmp_path)) as tree:
        failure = identity.failure_receipt(tree, marker_hash, "TIMEOUT", hashes)
    write(tmp_path / identity.OUTPUTS["failure_receipt_pending"], canonical(failure), 0o600)
    write(tmp_path / identity.OUTPUTS["private_execution_evidence_final"], canonical({"bad": True}), 0o600)
    with identity.DescriptorTree(str(tmp_path)) as tree:
        with pytest.raises(identity.IdentityError, match="private evidence"):
            identity.run_identity(tree)
    assert not (tmp_path / identity.OUTPUTS["failure_receipt_final"]).exists()


def test_run_identity_gate_failure_consumes_no_authority(tmp_path, monkeypatch):
    make_dirs(tmp_path)
    monkeypatch.setattr(identity, "validate_gates", lambda tree: (_ for _ in ()).throw(identity.IdentityError("EVIDENCE_CONFLICT", "bad gate")))
    with identity.DescriptorTree(str(tmp_path)) as tree:
        with pytest.raises(identity.IdentityError):
            identity.run_identity(tree)
    assert not (tmp_path / identity.OUTPUTS["authority_marker_final"]).exists()


def test_run_identity_rejects_contradictory_terminals(tmp_path, monkeypatch):
    governing, implementation, _ = orchestration_workspace(tmp_path, monkeypatch)
    marker = identity.authority_marker(governing, implementation)
    write(tmp_path / identity.OUTPUTS["authority_marker_final"], canonical(marker), 0o600)
    write(tmp_path / identity.OUTPUTS["public_receipt_final"], canonical(identity.public_receipt()), 0o644)
    write(tmp_path / identity.OUTPUTS["failure_receipt_final"], canonical({"bad": True}), 0o600)
    with identity.DescriptorTree(str(tmp_path)) as tree:
        with pytest.raises(identity.IdentityError, match="publication pair state conflict"):
            identity.run_identity(tree)


def test_main_only_maps_terminal_states_to_zero(monkeypatch):
    class Context:
        def __enter__(self):
            return object()
        def __exit__(self, *args):
            pass
    monkeypatch.setattr(identity, "parse_args", lambda argv: None)
    monkeypatch.setattr(identity, "DescriptorTree", Context)
    monkeypatch.setattr(identity, "run_identity", lambda tree: "COMPLETE")
    assert identity.main([]) == 0
