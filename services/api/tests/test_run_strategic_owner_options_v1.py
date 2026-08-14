from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_strategic_owner_options_v1 as runner


def test_review_gate_is_exact_and_includes_transitive_executors(tmp_path: Path):
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": runner.reviewed_files()}
    path = tmp_path / "review.json"
    path.write_text(json.dumps(payload))
    runner.require_review(path)
    assert "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py" in runner.reviewed_files()
    payload["reviewed_files"]["services/api/app/fund_policy/canonical_strategic_runtime_v5.py"] = "0" * 64
    path.write_text(json.dumps(payload))
    with pytest.raises(runner.options.StrategicOwnerOptionsError, match="binding"):
        runner.require_review(path)


def test_missing_review_fails_closed(tmp_path: Path):
    with pytest.raises(runner.options.StrategicOwnerOptionsError, match="unavailable"):
        runner.require_review(tmp_path / "missing.json")

