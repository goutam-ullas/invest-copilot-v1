"""Every LLM-spending entry point must install the usage ledger.

The ledger is a startup monkeypatch installed by main.py. Anything invoked as a
standalone `python -m` bypasses it — so llm_usage read ZERO through a batch that
was really spending ~$0.10/symbol across 4 LLM seats. A spend check against that
table reported "nothing spent" while the meter was unplugged, which is worse than
having no meter at all: it produces confident wrong answers.
"""
from __future__ import annotations

import pathlib

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"

# Entry points that drive LLM seats/agents directly.
LLM_SPENDING_SCRIPTS = ("run_expectations_batch.py",)


@pytest.mark.parametrize("name", LLM_SPENDING_SCRIPTS)
def test_the_batch_installs_the_usage_ledger(name):
    src = (SCRIPTS / name).read_text()
    assert "install_llm_usage_tracking" in src, (
        f"{name} spends on LLM seats but never installs the usage ledger, so its "
        f"cost is invisible to llm_usage")


@pytest.mark.parametrize("name", LLM_SPENDING_SCRIPTS)
def test_tracking_failure_does_not_block_the_run(name):
    """Observability must not be able to stop a paid job it only watches."""
    src = (SCRIPTS / name).read_text()
    i = src.index("install_llm_usage_tracking")
    window = src[max(0, i - 300): i + 400]
    assert "try:" in window and "except" in window


def test_the_batch_reports_whether_tracking_is_on():
    """Silent installation is how this went unnoticed. The run has to SAY whether
    its spend is being recorded, so a zero in llm_usage can be read correctly."""
    src = (SCRIPTS / "run_expectations_batch.py").read_text()
    assert "tracking installed" in src or "UNAVAILABLE" in src
