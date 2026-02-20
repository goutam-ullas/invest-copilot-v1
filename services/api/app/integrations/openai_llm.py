# app/integrations/openai_llm.py
import json
import requests
from typing import Any
from ..core.config import settings


class LLMError(RuntimeError):
    pass


def call_openai_json(system: str, user: str, schema_hint: dict[str, Any]) -> dict[str, Any]:
    """
    Calls OpenAI Chat Completions and asks for JSON output.
    If your project later migrates to Responses API, you can swap this file only.
    """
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
        "model": settings.ADVISOR_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }

    r = requests.post(url, headers=headers, json=payload, timeout=30)
    if r.status_code >= 400:
        raise LLMError(f"OpenAI error {r.status_code}: {r.text[:500]}")

    data = r.json()
    content = data["choices"][0]["message"]["content"]

    try:
        return json.loads(content)
    except Exception:
        # If model returns extra text, try to salvage first JSON block
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise
