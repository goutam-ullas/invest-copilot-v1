from __future__ import annotations

import sys
import types

import pytest

from app.integrations import openai_llm as llm


def test_openai_client_kwargs_include_optional_org_and_project(monkeypatch):
    monkeypatch.setattr(
        llm,
        "settings",
        types.SimpleNamespace(
            OPENAI_API_KEY="sk-test",
            OPENAI_ORGANIZATION="org_test",
            OPENAI_PROJECT="proj_test",
        ),
    )

    assert llm._openai_client_kwargs() == {
        "api_key": "sk-test",
        "organization": "org_test",
        "project": "proj_test",
    }
    assert llm._openai_headers()["OpenAI-Organization"] == "org_test"
    assert llm._openai_headers()["OpenAI-Project"] == "proj_test"


def test_call_openai_does_not_chat_fallback_on_insufficient_quota(monkeypatch):
    class FakeRateLimitError(Exception):
        pass

    class FakeResponses:
        def create(self, **kwargs):
            raise FakeRateLimitError("insufficient_quota: exceeded current quota")

    class FakeChatCompletions:
        def create(self, **kwargs):
            raise AssertionError("chat fallback should not run on quota failure")

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()
            self.chat = types.SimpleNamespace(completions=FakeChatCompletions())

    fake_module = types.SimpleNamespace(OpenAI=FakeOpenAI)
    monkeypatch.setitem(sys.modules, "openai", fake_module)
    monkeypatch.setattr(
        llm,
        "settings",
        types.SimpleNamespace(
            OPENAI_API_KEY="sk-test",
            OPENAI_ORGANIZATION="",
            OPENAI_PROJECT="",
        ),
    )

    with pytest.raises(llm.LLMError, match="insufficient_quota"):
        llm._call_openai("system", "user", {"ok": "bool"}, "gpt-test")

