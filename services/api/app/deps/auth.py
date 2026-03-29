from __future__ import annotations
# app/deps/auth.py
from fastapi import Header, HTTPException
from ..core.config import settings


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """
    Simple API key guard.
    Client sends:  X-API-Key: <SERVICE_API_KEY>
    """
    if not settings.ENABLE_AUTH:
        return

    if not settings.SERVICE_API_KEY:
        raise HTTPException(status_code=500, detail="SERVICE_API_KEY not set on server")

    if not x_api_key or x_api_key != settings.SERVICE_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")
