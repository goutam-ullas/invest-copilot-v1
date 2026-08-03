"""Read-only verification of brokerage identity from authenticated SnapTrade metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping


def _plain(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    converter = getattr(value, "to_dict", None)
    return dict(converter()) if callable(converter) else {}


def _normalized(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


@dataclass(frozen=True)
class ProviderIdentityValidation:
    verified: bool
    retrieved_at: datetime | None
    account_authorization_pairs: frozenset[tuple[str, str]]
    canonical_brokerage_ids: frozenset[str]
    blockers: tuple[str, ...]


def verify_snaptrade_ibkr_identity(engine, email: str) -> ProviderIdentityValidation:
    """Query provider metadata without syncing holdings or mutating broker state."""
    try:
        from sqlalchemy import text
        from app.core.config import settings
        from app.integrations.broker_crypto import decrypt_token
        from app.integrations.snaptrade.client import _client

        if not settings.SNAPTRADE_ENABLED:
            raise RuntimeError("snaptrade_provider_verification_disabled")
        with engine.connect() as connection:
            user = connection.execute(
                text("SELECT id FROM app_users WHERE lower(email) = lower(:email)"),
                {"email": email},
            ).mappings().all()
            if len(user) != 1:
                raise RuntimeError("snaptrade_provider_user_identity_ambiguous")
            secret = connection.execute(
                text(
                    "SELECT snaptrade_user_id, user_secret_enc "
                    "FROM snaptrade_user_secrets WHERE user_id = :user_id"
                ),
                {"user_id": str(user[0]["id"])},
            ).mappings().first()
        if not secret:
            raise RuntimeError("snaptrade_provider_credentials_missing")

        user_secret = decrypt_token(secret["user_secret_enc"])
        client = _client()
        response = client.connections.list_brokerage_authorizations(
            user_id=secret["snaptrade_user_id"], user_secret=user_secret
        )
        pairs: set[tuple[str, str]] = set()
        brokerage_ids: set[str] = set()
        for raw_authorization in response.body or []:
            authorization = _plain(raw_authorization)
            authorization_id = str(authorization.get("id") or authorization.get("ID") or "").strip()
            brokerage = _plain(authorization.get("brokerage"))
            brokerage_name = brokerage.get("name") or authorization.get("brokerage_name")
            brokerage_id = str(
                brokerage.get("id") or brokerage.get("slug") or authorization.get("brokerage_id") or ""
            ).strip()
            if _normalized(brokerage_name) not in {"interactivebrokers", "interactivebrokersllc"}:
                continue
            # Provider identity is live evidence only when SnapTrade explicitly
            # reports that the authorization is enabled.
            if authorization.get("disabled") is not False:
                continue
            if not authorization_id or not brokerage_id:
                continue
            accounts_response = client.connections.list_brokerage_authorization_accounts(
                authorization_id=authorization_id,
                user_id=secret["snaptrade_user_id"],
                user_secret=user_secret,
            )
            for raw_account in accounts_response.body or []:
                account = _plain(raw_account)
                provider_account_id = str(account.get("id") or "").strip()
                if provider_account_id:
                    pairs.add((provider_account_id, authorization_id))
            brokerage_ids.add(brokerage_id)
        retrieved_at = datetime.now(timezone.utc)
        if not pairs:
            raise RuntimeError("authenticated_snaptrade_ibkr_accounts_not_found")
        return ProviderIdentityValidation(
            verified=True,
            retrieved_at=retrieved_at,
            account_authorization_pairs=frozenset(pairs),
            canonical_brokerage_ids=frozenset(brokerage_ids),
            blockers=(),
        )
    except Exception as exc:
        reason = str(exc).strip() or type(exc).__name__
        return ProviderIdentityValidation(
            verified=False,
            retrieved_at=None,
            account_authorization_pairs=frozenset(),
            canonical_brokerage_ids=frozenset(),
            blockers=(f"authenticated_snaptrade_identity_unavailable:{reason[:120]}",),
        )
