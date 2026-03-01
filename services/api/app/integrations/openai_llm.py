# app/integrations/openai_llm.py
from __future__ import annotations

import json
import requests
from typing import Any

from ..core.config import settings


class LLMError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Provider detection
# ---------------------------------------------------------------------------

def _is_claude(model: str) -> bool:
    return model.startswith("claude-")


# ---------------------------------------------------------------------------
# Schema hint → Anthropic tool definition
# ---------------------------------------------------------------------------

def _schema_hint_to_tool(schema_hint: dict[str, Any]) -> dict:
    """Convert a schema_hint dict → Anthropic tool definition for structured output."""
    properties: dict[str, Any] = {}
    for key, hint in schema_hint.items():
        s = str(hint).lower()
        if "float" in s or "0-1" in s or "0..1" in s or (
            ".." in s and any(c.isdigit() for c in s)
        ):
            prop = {"type": "number", "description": str(hint)}
        elif "int" in s and "list" not in s and "[" not in s:
            prop = {"type": "integer", "description": str(hint)}
        elif "bool" in s:
            prop = {"type": "boolean", "description": str(hint)}
        elif isinstance(hint, list) or s.startswith("[") or "list" in s or "array" in s:
            prop = {"type": "array", "items": {"type": "string"}, "description": str(hint)}
        elif isinstance(hint, dict):
            prop = {"type": "object", "description": str(hint)}
        else:
            prop = {"type": "string", "description": str(hint)}
        properties[key] = prop
    return {
        "name": "json_result",
        "description": "Return the structured JSON result",
        "input_schema": {"type": "object", "properties": properties},
    }


# ---------------------------------------------------------------------------
# Claude path — tool_use for guaranteed structured output (MCP improvement 1)
# ---------------------------------------------------------------------------

def _call_claude(system: str, user: str, schema_hint: dict[str, Any], model: str) -> dict[str, Any]:
    """Call Claude via Anthropic SDK with tool_use for guaranteed structured output."""
    if not settings.ANTHROPIC_API_KEY:
        raise LLMError("ANTHROPIC_API_KEY not set")
    import anthropic
    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    tool = (
        _schema_hint_to_tool(schema_hint)
        if schema_hint
        else {
            "name": "json_result",
            "description": "Return the JSON result",
            "input_schema": {"type": "object", "properties": {}},
        }
    )
    response = client.messages.create(
        model=model,
        max_tokens=4096,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": "json_result"},
        messages=[{"role": "user", "content": user}],
    )
    for block in response.content:
        if block.type == "tool_use":
            return dict(block.input)
    raise LLMError("Claude returned no tool_use block")


# ---------------------------------------------------------------------------
# OpenAI path — original HTTP implementation
# ---------------------------------------------------------------------------

def _call_openai(system: str, user: str, schema_hint: dict[str, Any], model: str) -> dict[str, Any]:
    """Call OpenAI Chat Completions and parse JSON from response."""
    if not settings.OPENAI_API_KEY:
        raise LLMError("OPENAI_API_KEY not set")
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    prompt = (
        "Return ONLY valid JSON.\n"
        "JSON schema hint:\n"
        f"{json.dumps(schema_hint, indent=2)}\n\n"
        f"{user}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }
    r = requests.post(url, headers=headers, json=payload, timeout=30)
    if r.status_code >= 400:
        raise LLMError(f"OpenAI error {r.status_code}: {r.text[:500]}")
    content = r.json()["choices"][0]["message"]["content"]
    try:
        return json.loads(content)
    except Exception:
        # Salvage first JSON block if model returns extra text
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise


# ---------------------------------------------------------------------------
# Public API — routes to Claude or OpenAI based on ADVISOR_MODEL
# ---------------------------------------------------------------------------

def call_openai_json(system: str, user: str, schema_hint: dict[str, Any]) -> dict[str, Any]:
    """
    Route to Claude (tool_use) or OpenAI based on ADVISOR_MODEL.

    Primary:  ADVISOR_MODEL starts with 'claude-' and ANTHROPIC_API_KEY is set → Claude path.
    Fallback: OPENAI_API_KEY is set → OpenAI path using OPENAI_FALLBACK_MODEL (not the Claude
              model name, which would be rejected by the OpenAI API).
    Callers do not need to change.
    """
    model = settings.ADVISOR_MODEL
    if _is_claude(model) and settings.ANTHROPIC_API_KEY:
        return _call_claude(system, user, schema_hint, model)
    if settings.OPENAI_API_KEY:
        # When ADVISOR_MODEL is a Claude name but no Anthropic key is available, use the
        # dedicated OpenAI fallback model instead of passing the Claude name to OpenAI.
        openai_model = settings.OPENAI_FALLBACK_MODEL if _is_claude(model) else model
        return _call_openai(system, user, schema_hint, openai_model)
    raise LLMError(
        "No API key configured: set ANTHROPIC_API_KEY (for Claude) or OPENAI_API_KEY (for OpenAI)"
    )
