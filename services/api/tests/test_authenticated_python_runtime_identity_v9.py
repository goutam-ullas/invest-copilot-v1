from __future__ import annotations

import inspect
import json
import os
import stat
from types import SimpleNamespace

import pytest

import scripts.identify_authenticated_python_runtime_candidates_v9 as v9


class Governance:
    def __init__(self, review):
        self.review = review

    def read(self, path, expected_sha256=None):
        if path == v9.IMPLEMENTATION_REVIEW_PATH:
            return json.dumps(self.review, sort_keys=True, separators=(",", ":")).encode("ascii")
        return b"bound"


def clean_review(source_hash):
    return {
        "artifact": "fund_authenticated_python_runtime_identity_v9_implementation_independent_review",
        "owner_acceptance": {"path": v9.ACCEPTANCE_PATH, "sha256": v9.ACCEPTANCE_SHA256},
        "reviewed_files": {v9.SCRIPT_PATH: source_hash, v9.TEST_PATH: v9.TEST_SHA256},
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    }


class Private:
    def __init__(self, events):
        self.events = events
        self.files = {}

    def create_authority(self, raw):
        self.events.append("authority")
        self.files["authority"] = raw
        return True

    def publish(self, leaf, raw):
        self.events.append(("private", leaf))
        self.files[leaf] = raw


def install_clean(monkeypatch, identities):
    events = []
    private = Private(events)
    monkeypatch.setattr(v9, "_current_source_sha256", lambda: "a" * 64)
    monkeypatch.setattr(v9, "ExactBindingReader", lambda: Governance(clean_review("a" * 64)))
    monkeypatch.setattr(v9, "OutputProvisioner", lambda: type("P", (), {"provision": lambda self: v9.OwnedRoot(90)})())
    monkeypatch.setattr(v9, "PrivatePublisher", lambda root: private)
    monkeypatch.setattr(
        v9,
        "RuntimeIdentifier",
        lambda: type("Identifier", (), {"identify_all": lambda self: identities})(),
    )
    monkeypatch.setattr(
        v9,
        "PublicPublisher",
        lambda: type("Public", (), {"publish": lambda self, raw: events.append(("public", json.loads(raw)))})(),
    )
    monkeypatch.setattr(v9.os, "close", lambda descriptor: events.append(("close", descriptor)))
    return events, private


def test_clean_run_commits_terminal_after_public(monkeypatch):
    identities = [
        {"candidate_path": path, "implementation": "cpython", "version": "3.12.0", "compatible": False}
        for path, _, _ in v9.CANDIDATES
    ]
    events, private = install_clean(monkeypatch, identities)
    public = v9.run_once()
    assert public["compatible_count"] == 0
    assert events.index(next(event for event in events if isinstance(event, tuple) and event[0] == "public")) < events.index(("private", v9.TERMINAL_LEAF))
    assert json.loads(private.files[v9.TERMINAL_LEAF])["status"] == "COMPLETE"
    assert events[-1] == ("close", 90)


def test_bad_review_fails_before_provision(monkeypatch):
    review = clean_review("a" * 64)
    review["severity_counts"]["P1"] = 1
    monkeypatch.setattr(v9, "_current_source_sha256", lambda: "a" * 64)
    monkeypatch.setattr(v9, "ExactBindingReader", lambda: Governance(review))
    monkeypatch.setattr(v9, "OutputProvisioner", lambda: pytest.fail("provisioned"))
    with pytest.raises(v9.GovernanceError):
        v9.run_once()


def identity(size=3, inode=7):
    return SimpleNamespace(
        st_mode=stat.S_IFREG | 0o500,
        st_size=size,
        st_dev=3,
        st_ino=inode,
        st_mtime_ns=11,
        st_ctime_ns=13,
    )


def test_verified_open_uses_no_follow_and_exact_hash(monkeypatch):
    candidate = ("/usr/bin/python3", __import__("hashlib").sha256(b"abc").hexdigest(), 3)
    details = identity()
    events = []
    monkeypatch.setattr(v9, "CANDIDATES", (candidate,))
    monkeypatch.setattr(v9.os, "lstat", lambda path: details)
    monkeypatch.setattr(v9.os, "open", lambda path, flags: events.append((path, flags)) or 17)
    monkeypatch.setattr(v9.os, "fstat", lambda descriptor: details)
    monkeypatch.setattr(v9.os, "read", lambda descriptor, size: b"abc")
    monkeypatch.setattr(v9.os, "lseek", lambda descriptor, offset, whence: events.append(("seek", offset, whence)))
    opened = v9.VerifiedCandidate.open(candidate)
    assert opened.descriptor == 17
    assert events[0][1] == os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW


def test_descriptor_executor_has_no_path_fallback(monkeypatch):
    opened = v9.VerifiedCandidate("/usr/bin/python3", "a" * 64, 3, 19, identity())
    captured = {}
    monkeypatch.setattr(v9, "CANDIDATES", ((opened.path, opened.sha256, opened.size),))

    class Process:
        stdout = object()
        stderr = object()

    def fake_popen(args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return Process()

    monkeypatch.setattr(v9.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(v9.DescriptorExecutor, "_bounded_collect", lambda self, process: (b"cpython|3.12.0\n", b"", 0))
    monkeypatch.setattr(v9.os, "fstat", lambda descriptor: opened.identity)
    monkeypatch.setattr(v9.os, "lstat", lambda path: opened.identity)
    result = v9.DescriptorExecutor().execute(opened)
    assert captured["executable"] == "/dev/fd/19"
    assert captured["pass_fds"] == (19,)
    assert captured["close_fds"] is True
    assert captured["env"] == {}
    assert captured["args"][0] == "/dev/fd/19"
    assert "/usr/bin/python3" not in captured["args"]
    assert result["version"] == "3.12.0"


def test_cleanup_failure_is_explicit_and_post_identity_runs_on_collect_failure(monkeypatch):
    class Unstoppable:
        def kill(self):
            raise OSError("kill")

        def wait(self, timeout):
            raise TimeoutError("wait")

    with pytest.raises(v9.IdentityError, match="termination unproven"):
        v9.DescriptorExecutor._stop(Unstoppable())

    opened = v9.VerifiedCandidate("/usr/bin/python3", "a" * 64, 3, 19, identity())
    monkeypatch.setattr(v9, "CANDIDATES", ((opened.path, opened.sha256, opened.size),))
    monkeypatch.setattr(v9.subprocess, "Popen", lambda *args, **kwargs: object())
    monkeypatch.setattr(v9.DescriptorExecutor, "_bounded_collect", lambda self, process: (_ for _ in ()).throw(v9.IdentityError("timeout")))
    states = iter((opened.identity, identity(inode=8)))
    monkeypatch.setattr(v9.os, "fstat", lambda descriptor: next(states))
    monkeypatch.setattr(v9.os, "lstat", lambda path: opened.identity)
    with pytest.raises(v9.IdentityError, match="execution and post-identity failures"):
        v9.DescriptorExecutor().execute(opened)


def test_stream_overflow_kills_and_reaps(monkeypatch):
    events = []

    class Stream:
        def __init__(self, descriptor):
            self.descriptor = descriptor

        def fileno(self):
            return self.descriptor

        def close(self):
            events.append(("close", self.descriptor))

    class Process:
        stdout = Stream(31)
        stderr = Stream(32)

        def kill(self):
            events.append("kill")

        def wait(self, timeout):
            events.append(("wait", timeout))
            return 1

    class Selector:
        def __init__(self):
            self.items = {}

        def register(self, stream, event, name):
            self.items[name] = stream

        def get_map(self):
            return self.items

        def select(self, remaining):
            return [(SimpleNamespace(fileobj=self.items["stdout"], data="stdout"), None)]

        def unregister(self, stream):
            self.items = {key: value for key, value in self.items.items() if value is not stream}

        def close(self):
            events.append("selector_close")

    monkeypatch.setattr(v9.selectors, "DefaultSelector", Selector)
    monkeypatch.setattr(v9.os, "set_blocking", lambda descriptor, enabled: None)
    monkeypatch.setattr(v9.os, "read", lambda descriptor, size: b"x" * size)
    with pytest.raises(v9.IdentityError, match="stdout exceeds limit"):
        v9.DescriptorExecutor()._bounded_collect(Process())
    assert "kill" in events
    assert any(isinstance(event, tuple) and event[0] == "wait" for event in events)


def test_replay_never_constructs_runtime_identifier(monkeypatch):
    events, private = install_clean(monkeypatch, [])
    private.create_authority = lambda raw: False
    monkeypatch.setattr(v9, "PrivatePublisher", lambda root: private)
    monkeypatch.setattr(v9, "RuntimeIdentifier", lambda: pytest.fail("identifier constructed"))
    with pytest.raises(v9.AuthorityExhausted):
        v9.run_once()


def test_public_failure_prevents_complete_terminal(monkeypatch):
    identities = [
        {"candidate_path": path, "implementation": "cpython", "version": "3.12.0", "compatible": False}
        for path, _, _ in v9.CANDIDATES
    ]
    _, private = install_clean(monkeypatch, identities)

    class FailingPublic:
        def publish(self, raw):
            raise v9.PublicationError("synthetic public failure")

    monkeypatch.setattr(v9, "PublicPublisher", FailingPublic)
    with pytest.raises(v9.PublicationError):
        v9.run_once()
    assert json.loads(private.files[v9.TERMINAL_LEAF])["status"] == "FAILED"


@pytest.mark.parametrize("stdout,stderr,code", [
    (b"cpython|3.13.12", b"", 0),
    (b"cpython|3.13.12\nextra\n", b"", 0),
    (b"cpython|3.13.12\n", b"warning", 0),
    (b"cpython|3.13.12\n", b"", 1),
    (b"CPython|3.13.12\n", b"", 0),
])
def test_output_grammar_is_exact(stdout, stderr, code):
    with pytest.raises(v9.IdentityError):
        v9._parse_output(stdout, stderr, code)


def test_no_caller_or_general_execution_surface():
    assert not inspect.signature(v9.run_once).parameters
    assert not inspect.signature(v9.main).parameters
    source = open(v9.__file__, encoding="ascii").read()
    for forbidden in ("shell=True", "listdir", "scandir", "environ", "getenv", "which("):
        assert forbidden not in source
