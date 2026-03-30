"""Shared fixtures for LLM eval tests.

These tests call real LLM APIs and cost money. They are NOT run in CI —
only in the nightly eval job or manually via:

    PYTHONPATH=. pytest tests/llm/ -v --run-llm
"""
from __future__ import annotations

import os
import pytest


def pytest_addoption(parser):
    parser.addoption("--run-llm", action="store_true", default=False,
                     help="Run LLM eval tests (requires API keys, costs money)")


def pytest_configure(config):
    config.addinivalue_line("markers", "llm: mark test as LLM eval (requires --run-llm)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-llm"):
        return
    skip_llm = pytest.mark.skip(reason="Need --run-llm option to run")
    for item in items:
        # Only skip tests explicitly marked with @pytest.mark.llm
        if item.get_closest_marker("llm") is not None:
            item.add_marker(skip_llm)


@pytest.fixture(scope="session")
def anthropic_api_key():
    key = os.getenv("ANTHROPIC_API_KEY", "")
    if not key:
        pytest.skip("ANTHROPIC_API_KEY not set")
    return key
