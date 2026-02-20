from __future__ import annotations

import jwt
from jwt import PyJWKClient
from fastapi import Header, HTTPException

from ..core.config import settings


_jwk_client: PyJWKClient | None = None
_jwks_url_cache: str | None = None


def _get_jwk_client() -> PyJWKClient:
    global _jwk_client, _jwks_url_cache
    if not settings.SUPABASE_URL:
        raise HTTPException(status_code=503, detail="Supabase auth is not configured")

    jwks_url = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"
    if _jwk_client is None or _jwks_url_cache != jwks_url:
        _jwk_client = PyJWKClient(jwks_url)
        _jwks_url_cache = jwks_url
    return _jwk_client


def _extract_bearer_token(authorization: str | None) -> str | None:
    raw = (authorization or "").strip()
    if not raw:
        return None
    if not raw.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization header format")
    token = raw.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    return token


def decode_access_token(token: str) -> dict:
    try:
        header = jwt.get_unverified_header(token) or {}
        alg = str(header.get("alg") or "").upper()
        if alg.startswith("HS"):
            if not settings.SUPABASE_JWT_SECRET:
                raise HTTPException(
                    status_code=503,
                    detail="SUPABASE_JWT_SECRET is required to validate HS* Supabase tokens",
                )
            return jwt.decode(
                token,
                settings.SUPABASE_JWT_SECRET,
                algorithms=[alg],
                audience=settings.SUPABASE_JWT_AUD,
                options={"verify_exp": True},
            )

        # Default Supabase asymmetric mode (RS256 via JWKS)
        if not alg:
            raise HTTPException(status_code=401, detail="Invalid token: missing alg header")
        signing_key = _get_jwk_client().get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            signing_key,
            algorithms=[alg],
            audience=settings.SUPABASE_JWT_AUD,
            options={"verify_exp": True},
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


def user_id_from_authorization(authorization: str | None, *, required: bool) -> str | None:
    token = _extract_bearer_token(authorization)
    if token is None:
        if required:
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        return None

    payload = decode_access_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Token missing sub")
    return str(user_id)


def get_current_user_id(authorization: str = Header(default="")) -> str:
    """
    Expects: Authorization: Bearer <supabase_access_token>
    Returns: user_id (sub)
    """
    user_id = user_id_from_authorization(authorization, required=True)
    if not user_id:
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    return user_id
