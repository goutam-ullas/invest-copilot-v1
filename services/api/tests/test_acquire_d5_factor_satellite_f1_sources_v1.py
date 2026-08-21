from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

from app.fund_policy.d5_factor_satellite_f1_sources import SOURCE_REGISTRY
from tests.test_d5_factor_satellite_f1_sources import _pdf


pytestmark = pytest.mark.unit
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/acquire_d5_factor_satellite_f1_sources_v1.py"
SPEC = importlib.util.spec_from_file_location("acquire_d5_factor_satellite_f1_sources_v1", SCRIPT)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_synthetic_acquisition_writes_exact_private_set_and_public_receipt(tmp_path):
    private = tmp_path / "private"
    manifest, receipt = runner.acquire_sources(
        private,
        fetcher=lambda url: (_pdf(url.encode("ascii")), "application/pdf"),
        retrieved_at_utc="2026-08-16T00:00:00Z",
    )
    assert receipt["private_manifest_sha256"] == manifest["manifest_sha256"]
    assert {path.name for path in private.iterdir()} == {
        "avwc-prospectus.pdf", "avwc-kid-nl.pdf", "is3r-prospectus.pdf",
        "is3r-kid-en.pdf", "private-manifest.json"
    }
    assert all(os.stat(path).st_mode & 0o777 == 0o600 for path in private.iterdir())
    assert os.stat(private).st_mode & 0o777 == 0o700
    assert runner.receipt_from_private(private) == receipt


def test_existing_or_symlinked_package_is_refused_without_fetch(tmp_path):
    existing = tmp_path / "existing"
    existing.mkdir(mode=0o755)
    calls = []
    with pytest.raises(FileExistsError):
        runner.acquire_sources(existing, fetcher=lambda url: calls.append(url))
    assert calls == []
    link = tmp_path / "link"
    link.symlink_to(existing, target_is_directory=True)
    with pytest.raises(FileExistsError):
        runner.acquire_sources(link, fetcher=lambda url: calls.append(url))
    assert calls == []


@pytest.mark.parametrize(
    "final",
    [
        "http://res.avantisinvestors.com/file.pdf",
        "https://evil.example/file.pdf",
        "https://res.avantisinvestors.com/other.pdf",
    ],
)
def test_redirect_escape_is_rejected(final):
    with pytest.raises(ValueError, match="escaped"):
        runner._validate_final_url(SOURCE_REGISTRY[0]["url"], final)


def test_failed_later_source_leaves_no_partial_package(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) == 2:
            return b"wrong", "application/pdf"
        return _pdf(), "application/pdf"

    root = tmp_path / "private"
    with pytest.raises(ValueError):
        runner.acquire_sources(root, fetcher=fetch)
    assert not root.exists()
    assert not list(tmp_path.glob(".private.*"))


def test_receipt_recovery_rehashes_private_pdf_bytes(tmp_path):
    root = tmp_path / "private"
    runner.acquire_sources(root, fetcher=lambda url: (_pdf(), "application/pdf"))
    target = root / SOURCE_REGISTRY[0]["filename"]
    target.write_bytes(_pdf(b"altered"))
    os.chmod(target, 0o600)
    with pytest.raises(ValueError, match="authenticated entry"):
        runner.receipt_from_private(root)


def test_failed_atomic_replace_preserves_existing_file(tmp_path, monkeypatch):
    target = tmp_path / "target"
    target.write_bytes(b"old")
    monkeypatch.setattr(runner.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("synthetic")))
    with pytest.raises(OSError, match="synthetic"):
        runner._atomic_write(target, b"new")
    assert target.read_bytes() == b"old"
    assert not list(tmp_path.glob(".target.*.tmp"))
