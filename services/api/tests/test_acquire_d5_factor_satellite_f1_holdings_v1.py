from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from app.fund_policy import d5_factor_satellite_f1_holdings as holdings
from tests.test_d5_factor_satellite_f1_holdings import _avwc_body, _is3r_body, _spyi_xlsx


pytestmark = pytest.mark.unit
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "acquire_d5_factor_satellite_f1_holdings_v1.py"
SPEC = importlib.util.spec_from_file_location("acquire_f1_holdings", SCRIPT)
module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(module)


def _fetcher(url: str):
    source = next(item for item in holdings.SOURCE_REGISTRY if item["url"] == url)
    return {
        "xlsx": (_spyi_xlsx(), "application/octet-stream"),
        "html": (_avwc_body(), "text/html"),
        "json": (_is3r_body(), "application/json"),
    }[source["format"]]


def test_acquisition_writes_private_raw_sources_and_manifest_atomically(tmp_path):
    root = tmp_path / "private"
    snapshots, receipt = module.acquire_holdings(root, fetcher=_fetcher)
    assert list(snapshots) == [item["source_id"] for item in holdings.SOURCE_REGISTRY]
    assert receipt["program_id"] == "d5_factor_satellite_dose:f1:holdings:v1"
    for source in holdings.SOURCE_REGISTRY:
        path = root / source["filename"]
        assert path.exists() and path.stat().st_mode & 0o777 == 0o600
    manifest = json.loads((root / "private-manifest.json").read_text())
    assert manifest["public_receipt_content_sha256"] == receipt["content_sha256"]
    assert root.stat().st_mode & 0o777 == 0o700
    assert module.receipt_from_private(root) == receipt


def test_failed_second_source_never_publishes_later_sources(tmp_path):
    calls = []

    def fail(url):
        calls.append(url)
        if len(calls) == 2:
            return b"wrong", "text/html"
        return _fetcher(url)

    with pytest.raises(ValueError, match="identity"):
        module.acquire_holdings(tmp_path / "private", fetcher=fail)
    assert len(calls) == 2
    assert not (tmp_path / "private").exists()
    assert not list(tmp_path.glob(".private.*"))


def test_existing_and_redirected_package_sources_are_refused(tmp_path):
    root = tmp_path / "private"
    root.mkdir(mode=0o755)
    with pytest.raises(FileExistsError):
        module.acquire_holdings(root, fetcher=_fetcher)
    with pytest.raises(ValueError, match="escaped"):
        module._validate_final_url(holdings.SOURCE_REGISTRY[0]["url"], "https://evil.example/holdings.xlsx")


def test_receipt_recovery_reparses_raw_bytes_and_checks_manifest_binding(tmp_path):
    root = tmp_path / "private"
    module.acquire_holdings(root, fetcher=_fetcher)
    target = root / holdings.SOURCE_REGISTRY[1]["filename"]
    target.write_bytes(_avwc_body((55.0, 45.0)))
    target.chmod(0o600)
    with pytest.raises(ValueError, match="authenticated snapshot"):
        module.receipt_from_private(root)

    clean = tmp_path / "clean"
    module.acquire_holdings(clean, fetcher=_fetcher)
    manifest = clean / "private-manifest.json"
    value = json.loads(manifest.read_text())
    value["program_id"] = "substitute"
    manifest.write_text(json.dumps(value))
    manifest.chmod(0o600)
    with pytest.raises(ValueError, match="identity differs|self-binding differs"):
        module.receipt_from_private(clean)
