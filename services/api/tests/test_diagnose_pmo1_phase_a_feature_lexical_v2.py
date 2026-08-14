from __future__ import annotations

import os
import json
from types import SimpleNamespace

import pytest

from app.fund_policy import pmo1_phase_a_feature_lexical_diagnostic_v2 as diagnostic
from scripts import diagnose_pmo1_phase_a_feature_lexical_v2 as script


def test_public_governance_hash_constants_are_exact():
    assert script.REQUEST_SHA == "551bd18ff6f07329080cf0c8cc5d585ff80ddf56e4f0dd19d95978c288e939b2"
    assert script.REQUEST_REVIEW_SHA == "786205afb0d9cb3c12fb2f611147e0b88ef783c23f02d2ec704147be5f4e546b"
    assert script.ACCEPTANCE_SHA == "0bc3e38f46f57968f429ce5607cb3dfbbc673650afa16126b3117121efb728be"


def test_implementation_file_set_is_exact():
    assert script.IMPLEMENTATION_FILES == (
        "services/api/app/fund_policy/pmo1_phase_a_feature_lexical_diagnostic_v2.py",
        "services/api/scripts/diagnose_pmo1_phase_a_feature_lexical_v2.py",
        "services/api/tests/test_pmo1_phase_a_feature_lexical_diagnostic_v2.py",
        "services/api/tests/test_diagnose_pmo1_phase_a_feature_lexical_v2.py",
    )


@pytest.mark.parametrize("mutation", ["mode", "nonempty"])
def test_private_root_requires_fresh_mode_0700_directory(tmp_path, monkeypatch, mutation):
    root = tmp_path / "diagnostic"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(script, "PRIVATE_ROOT", root)
    if mutation == "mode":
        root.chmod(0o755)
    else:
        (root / "occupied").write_bytes(b"x")
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="private root"):
        script._validate_root()


def test_exclusive_publication_is_durable_full_write_and_one_shot(tmp_path, monkeypatch):
    path = tmp_path / "artifact.json"
    original = os.write
    monkeypatch.setattr(os, "write", lambda fd, raw: original(fd, raw[:max(1, len(raw) // 2)]))
    script._exclusive(path, b"{}\n")
    assert path.read_bytes() == b"{}\n" and path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        script._exclusive(path, b"{}\n")


def test_governance_fails_before_private_access_when_review_absent(tmp_path, monkeypatch):
    missing = tmp_path / "missing-review.json"
    monkeypatch.setattr(script, "IMPLEMENTATION_REVIEW", missing)
    monkeypatch.setattr(script, "REQUEST", missing)
    with pytest.raises((FileNotFoundError, diagnostic.PMO1FeatureLexicalDiagnosticError)):
        script.validate_governance()
    monkeypatch.setattr(script.sys, "executable", str(tmp_path / "python"))
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="runtime path"):
        script._authenticate_active_runtime()


def test_valid_private_root_returns_anchored_descriptor(tmp_path, monkeypatch):
    root = tmp_path / "diagnostic"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(script, "PRIVATE_ROOT", root)
    descriptor = script._validate_root()
    try:
        assert os.fstat(descriptor).st_ino == root.stat().st_ino
    finally:
        os.close(descriptor)


def test_snapshot_identity_detects_metadata_preserving_scope(tmp_path, monkeypatch):
    snapshot = tmp_path / "snapshot"
    snapshot.write_bytes(b"x" * 156_136)
    snapshot.chmod(0o600)
    monkeypatch.setattr(script, "SNAPSHOT", snapshot)
    before = script._snapshot_identity()
    snapshot.write_bytes(b"y" * 156_136)
    assert script._snapshot_identity() != before


def test_active_runtime_requires_exact_isolated_flags(tmp_path, monkeypatch):
    executable = tmp_path / "services/api/.fund-runtime/cpython-3.13.12/bin/python3.13"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"runtime")
    executable.chmod(0o755)
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script.sys, "executable", str(executable))
    monkeypatch.setattr(script.sys, "flags", SimpleNamespace(dont_write_bytecode=1, isolated=1, no_site=1, ignore_environment=1))
    monkeypatch.setattr(diagnostic, "read_bound", lambda *args, **kwargs: b"runtime")
    script._authenticate_active_runtime()


def test_post_marker_parse_failure_is_terminalized_synthetically(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    public = tmp_path / "public.json"
    pending = tmp_path / ".public.pending"
    monkeypatch.setattr(script, "PRIVATE_ROOT", private)
    monkeypatch.setattr(script, "MARKER", private / "authority-consumed.json")
    monkeypatch.setattr(script, "TERMINAL", private / "terminal-report.json")
    monkeypatch.setattr(script, "PUBLIC", public)
    monkeypatch.setattr(script, "PUBLIC_PENDING", pending)
    monkeypatch.setattr(script, "validate_governance", lambda: "a" * 64)
    monkeypatch.setattr(script, "_authenticate_active_runtime", lambda: None)
    monkeypatch.setattr(script, "_snapshot_identity", lambda: (1, 2, 0o600, 1, 156_136, 3, 4))
    monkeypatch.setattr(diagnostic, "read_bound", lambda *args, **kwargs: b"state")
    monkeypatch.setattr(diagnostic, "diagnose", lambda _raw: (_ for _ in ()).throw(ValueError("synthetic")))
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="failed after authority"):
        script._run_once()
    assert (private / "authority-consumed.json").exists()
    assert (private / "terminal-report.json").exists()
    assert public.exists()


def test_failed_preservation_is_reported_as_unknown_not_expected_hash(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    monkeypatch.setattr(script, "PRIVATE_ROOT", private)
    monkeypatch.setattr(script, "MARKER", private / "authority-consumed.json")
    monkeypatch.setattr(script, "TERMINAL", private / "terminal-report.json")
    monkeypatch.setattr(script, "PUBLIC", tmp_path / "public.json")
    monkeypatch.setattr(script, "PUBLIC_PENDING", tmp_path / ".public.pending")
    monkeypatch.setattr(script, "validate_governance", lambda: "a" * 64)
    monkeypatch.setattr(script, "_authenticate_active_runtime", lambda: None)
    monkeypatch.setattr(script, "_snapshot_identity", lambda: (1, 2, 0o600, 1, 156_136, 3, 4))
    calls = iter((b"state", b"feature", OSError("post-state changed")))
    def bound(*_args, **_kwargs):
        value = next(calls)
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(diagnostic, "read_bound", bound)
    monkeypatch.setattr(diagnostic, "diagnose", lambda _raw: script._zero_aggregate())
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="failed after authority"):
        script._run_once()
    report = json.loads((private / "terminal-report.json").read_bytes())
    assert report["terminal_state_post_sha256"] is None
    assert report["sealed_snapshot_post_sha256"] is None


def test_partial_marker_failure_is_terminalized_without_retry(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    monkeypatch.setattr(script, "PRIVATE_ROOT", private)
    monkeypatch.setattr(script, "MARKER", private / "authority-consumed.json")
    monkeypatch.setattr(script, "TERMINAL", private / "terminal-report.json")
    monkeypatch.setattr(script, "PUBLIC", tmp_path / "public.json")
    monkeypatch.setattr(script, "PUBLIC_PENDING", tmp_path / ".public.pending")
    monkeypatch.setattr(script, "validate_governance", lambda: "a" * 64)
    monkeypatch.setattr(script, "_authenticate_active_runtime", lambda: None)
    monkeypatch.setattr(script, "_snapshot_identity", lambda: (1, 2, 0o600, 1, 156_136, 3, 4))
    monkeypatch.setattr(diagnostic, "read_bound", lambda *args, **kwargs: b"state")
    original = script._exclusive_at
    def partial(root_fd, name, raw):
        if name == "authority-consumed.json":
            descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=root_fd)
            os.write(descriptor, raw[:8])
            os.fsync(descriptor)
            os.close(descriptor)
            raise OSError("synthetic partial marker")
        return original(root_fd, name, raw)
    monkeypatch.setattr(script, "_exclusive_at", partial)
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="marker persistence failed"):
        script._run_once()
    assert (private / "terminal-report.json").exists()
    assert (tmp_path / "public.json").exists()


def test_concurrent_marker_loser_exits_without_touching_winner_evidence(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    winner = b'{"winner":true}\n'
    (private / "authority-consumed.json").write_bytes(winner)
    (private / "authority-consumed.json").chmod(0o600)
    monkeypatch.setattr(script, "PRIVATE_ROOT", private)
    monkeypatch.setattr(script, "MARKER", private / "authority-consumed.json")
    monkeypatch.setattr(script, "TERMINAL", private / "terminal-report.json")
    monkeypatch.setattr(script, "PUBLIC", tmp_path / "public.json")
    monkeypatch.setattr(script, "PUBLIC_PENDING", tmp_path / ".public.pending")
    monkeypatch.setattr(script, "validate_governance", lambda: "a" * 64)
    monkeypatch.setattr(script, "_authenticate_active_runtime", lambda: None)
    monkeypatch.setattr(script, "_validate_root", lambda: os.open(private, os.O_RDONLY | os.O_DIRECTORY))
    monkeypatch.setattr(script, "_snapshot_identity", lambda: (1, 2, 0o600, 1, 156_136, 3, 4))
    monkeypatch.setattr(diagnostic, "read_bound", lambda *args, **kwargs: b"state")
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="already owned"):
        script._run_once()
    assert (private / "authority-consumed.json").read_bytes() == winner
    assert not (private / "terminal-report.json").exists()
    assert not (tmp_path / "public.json").exists()


def test_timeout_at_analysis_boundary_is_terminalized(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    monkeypatch.setattr(script, "PRIVATE_ROOT", private)
    monkeypatch.setattr(script, "MARKER", private / "authority-consumed.json")
    monkeypatch.setattr(script, "TERMINAL", private / "terminal-report.json")
    monkeypatch.setattr(script, "PUBLIC", tmp_path / "public.json")
    monkeypatch.setattr(script, "PUBLIC_PENDING", tmp_path / ".public.pending")
    monkeypatch.setattr(script, "validate_governance", lambda: "a" * 64)
    monkeypatch.setattr(script, "_authenticate_active_runtime", lambda: None)
    monkeypatch.setattr(script, "_snapshot_identity", lambda: (1, 2, 0o600, 1, 156_136, 3, 4))
    monkeypatch.setattr(diagnostic, "read_bound", lambda *args, **kwargs: b"state")
    original = script.signal.setitimer
    def timeout_at_arm(which, seconds):
        if seconds:
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("synthetic timeout")
        return original(which, seconds)
    monkeypatch.setattr(script.signal, "setitimer", timeout_at_arm)
    with pytest.raises(diagnostic.PMO1FeatureLexicalDiagnosticError, match="failed after authority"):
        script._run_once()
    report = json.loads((private / "terminal-report.json").read_bytes())
    assert report["status"] == "FAILED_AFTER_AUTHORITY_CONSUMPTION"
    assert (tmp_path / "public.json").exists()
