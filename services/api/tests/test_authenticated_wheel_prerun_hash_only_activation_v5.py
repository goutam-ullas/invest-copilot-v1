from __future__ import annotations

import hashlib
import ast
import json
from pathlib import Path

import pytest

import scripts.activate_authenticated_wheel_prerun_hash_only_v5 as activation


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def reviewed_files(source_sha256: str) -> dict[str, bytes]:
    files = {path: b"bound" for path in activation.STATIC_BINDINGS}
    review = {
        "artifact": "fund_authenticated_wheel_inventory_prerun_hash_only_v5_activation_independent_review",
        "owner_acceptance": {
            "path": activation.OWNER_ACCEPTANCE_PATH,
            "sha256": activation.OWNER_ACCEPTANCE_SHA256,
        },
        "reviewed_activation": {
            "path": activation.ACTIVATION_PATH,
            "sha256": source_sha256,
        },
        "reviewed_tests": {
            "path": activation.ACTIVATION_TEST_PATH,
            "sha256": activation.ACTIVATION_TEST_SHA256,
        },
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    }
    files[activation.ACTIVATION_REVIEW_PATH] = canonical(review)
    files[activation.ACTIVATION_PATH] = bytes.fromhex(source_sha256)
    return files


class Reader:
    def __init__(self, files: dict[str, bytes], *, rejected_paths: set[str] | None = None):
        self.files = files
        self.rejected_paths = rejected_paths or set()
        self.paths: list[str] = []

    def read(self, path: str, expected_sha256: str | None = None) -> bytes:
        self.paths.append(path)
        raw = self.files[path]
        if path in self.rejected_paths:
            raise activation.ActivationBindingError(f"hash differs: {path}")
        return raw


def test_review_gate_precedes_capability_construction(monkeypatch):
    source_hash = "a" * 64
    reader = Reader(reviewed_files(source_hash))
    events: list[str] = []

    monkeypatch.setattr(activation, "_current_source_sha256", lambda: source_hash)
    monkeypatch.setattr(activation, "ExactBindingReader", lambda: reader)
    monkeypatch.setattr(activation, "OsReadSyscalls", lambda: events.append("read") or object())
    monkeypatch.setattr(activation, "OsDurableFileSyscalls", lambda: events.append("durable") or object())
    monkeypatch.setattr(
        activation,
        "execute_dormant_hash_only_once",
        lambda binding, read, durable: events.append("execute") or (b"evidence", b"receipt"),
    )

    assert activation.activate_once() == (b"evidence", b"receipt")
    assert events == ["read", "durable", "execute"]
    assert reader.paths[-1] == activation.ACTIVATION_REVIEW_PATH


@pytest.mark.parametrize(
    "mutation",
    [
        lambda review: review.update(verdict="fail"),
        lambda review: review["severity_counts"].update(P2=1),
        lambda review: review["reviewed_activation"].update(sha256="b" * 64),
        lambda review: review["reviewed_tests"].update(sha256="c" * 64),
        lambda review: review["owner_acceptance"].update(sha256="d" * 64),
    ],
)
def test_review_mismatch_fails_before_real_capabilities(monkeypatch, mutation):
    source_hash = "a" * 64
    files = reviewed_files(source_hash)
    review = json.loads(files[activation.ACTIVATION_REVIEW_PATH])
    mutation(review)
    files[activation.ACTIVATION_REVIEW_PATH] = canonical(review)
    reader = Reader(files)
    monkeypatch.setattr(activation, "_current_source_sha256", lambda: source_hash)
    monkeypatch.setattr(activation, "ExactBindingReader", lambda: reader)
    monkeypatch.setattr(activation, "OsReadSyscalls", lambda: pytest.fail("read facade constructed"))
    monkeypatch.setattr(activation, "OsDurableFileSyscalls", lambda: pytest.fail("durable facade constructed"))

    with pytest.raises(activation.ActivationReviewError):
        activation.activate_once()


def test_static_binding_mismatch_fails_before_review_or_capabilities(monkeypatch):
    source_hash = "a" * 64
    files = reviewed_files(source_hash)
    first_path = next(iter(activation.STATIC_BINDINGS))
    reader = Reader(files, rejected_paths={first_path})
    monkeypatch.setattr(activation, "_current_source_sha256", lambda: source_hash)
    monkeypatch.setattr(activation, "ExactBindingReader", lambda: reader)
    monkeypatch.setattr(activation, "OsReadSyscalls", lambda: pytest.fail("read facade constructed"))
    monkeypatch.setattr(activation, "OsDurableFileSyscalls", lambda: pytest.fail("durable facade constructed"))

    with pytest.raises(activation.ActivationBindingError):
        activation.activate_once()
    assert activation.ACTIVATION_REVIEW_PATH not in reader.paths


def test_no_arguments_or_runtime_executor_surface():
    parameters = __import__("inspect").signature(activation.main).parameters
    assert not parameters
    activate_parameters = __import__("inspect").signature(activation.activate_once).parameters
    assert not activate_parameters


def test_compiled_run_binding_is_exact():
    binding = activation._compiled_binding()
    assert binding.run_id == "pilot-project_owner-wheel-prerun-v4-hash-only-001"
    assert binding.nonce == "1b90a484595b490e7bd1d906690aae7a24e570d248f4672b982b1fceb7b5889f"
    assert binding.mode == "hash_only"


def test_import_is_inert_and_main_has_no_retry_loop():
    source = Path(activation.__file__).read_text(encoding="ascii")
    module = ast.parse(source)
    guarded = [
        node for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in {"activate_once", "main"}
    ]
    assert len(guarded) == 2
    nodes = [node for root in guarded for node in ast.walk(root)]
    assert not any(isinstance(node, ast.While) for node in nodes)
    loops = [node for node in nodes if isinstance(node, ast.For)]
    assert len(loops) == 1
    assert isinstance(loops[0].iter, ast.Call)
    assert isinstance(loops[0].iter.func, ast.Attribute)
    assert loops[0].iter.func.attr == "items"
    assert "subprocess" not in source
    assert "RuntimeExecutor" not in source
