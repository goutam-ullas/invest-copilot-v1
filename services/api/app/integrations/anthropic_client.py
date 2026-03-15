# app/integrations/anthropic_client.py
from __future__ import annotations

import anthropic

from ..core.config import settings

_client: anthropic.Anthropic | None = None


def get_anthropic_client() -> anthropic.Anthropic:
    """Return a shared Anthropic client (lazy singleton)."""
    global _client
    if _client is None:
        if not settings.ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        _client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    return _client
