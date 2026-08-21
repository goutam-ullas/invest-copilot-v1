from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


pytestmark = pytest.mark.unit
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/build_d5_factor_satellite_f1_receipt_v1.py"
SPEC = importlib.util.spec_from_file_location("build_d5_factor_satellite_f1_receipt_v1", SCRIPT)
assert SPEC and SPEC.loader
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def test_atomic_publication(tmp_path):
    output = tmp_path / "receipt.json"
    output.write_text("old\n", encoding="ascii")
    builder.atomic_write_json(output, {"complete": True})
    assert json.loads(output.read_text(encoding="ascii")) == {"complete": True}
    assert not list(tmp_path.glob(".receipt.json.*.tmp"))


def test_failed_replace_preserves_destination(tmp_path, monkeypatch):
    output = tmp_path / "receipt.json"
    output.write_text("old\n", encoding="ascii")
    monkeypatch.setattr(builder.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("synthetic")))
    with pytest.raises(OSError, match="synthetic"):
        builder.atomic_write_json(output, {"complete": True})
    assert output.read_text(encoding="ascii") == "old\n"
    assert not list(tmp_path.glob(".receipt.json.*.tmp"))
