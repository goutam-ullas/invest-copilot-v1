from __future__ import annotations
# app/core/auth.py
import hmac

from fastapi import Header, HTTPException, status
from .config import settings


def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """
    Dependency for protecting endpoints with X-API-Key.

    Behavior:
    - If ENABLE_AUTH is false: allow all requests.
    - If ENABLE_AUTH is true:
        - Missing header => 401
        - Wrong key => 401
    """
    if not settings.ENABLE_AUTH:
        return

    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key",
        )

    if not hmac.compare_digest(x_api_key or "", settings.SERVICE_API_KEY or ""):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
        )
