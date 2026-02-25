# app/integrations/broker_crypto.py
"""
Symmetric encryption for broker OAuth tokens stored in the database.
Uses Fernet (AES-128-CBC + HMAC-SHA256) from the cryptography package.

Generate a key with:
    from cryptography.fernet import Fernet
    print(Fernet.generate_key().decode())
Store it as BROKER_ENCRYPTION_KEY env var.
"""
from __future__ import annotations

from cryptography.fernet import Fernet

from ..core.config import settings


def _fernet() -> Fernet:
    key = settings.BROKER_ENCRYPTION_KEY
    if not key:
        raise RuntimeError(
            "BROKER_ENCRYPTION_KEY is not set. "
            "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_token(token: str) -> str:
    """Encrypt a plaintext token string. Returns a URL-safe base64 ciphertext string."""
    return _fernet().encrypt(token.encode()).decode()


def decrypt_token(enc: str) -> str:
    """Decrypt a Fernet ciphertext string. Returns the original plaintext token."""
    return _fernet().decrypt(enc.encode()).decode()
