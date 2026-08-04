"""Export authenticated SnapTrade account scope without holdings or credentials."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

DEFAULT_OWNER_PROFILE_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "config/fund_owners/pilot_project_owner_personal_fund.json"
)


def _plain(value) -> dict:
    if isinstance(value, dict):
        return value
    converter = getattr(value, "to_dict", None)
    return dict(converter()) if callable(converter) else dict(value)


def _provider_scope(engine, email: str) -> dict | None:
    from sqlalchemy import text
    from app.core.config import settings
    from app.integrations.broker_crypto import decrypt_token
    from snaptrade_client import SnapTrade
    try:
        from snaptrade_client import SnapTradeAuth
    except ImportError:
        SnapTradeAuth = None

    with engine.connect() as connection:
        user = connection.execute(
            text("SELECT id FROM app_users WHERE lower(email) = lower(:email)"),
            {"email": email},
        ).mappings().all()
        if len(user) != 1:
            return None
        secret = connection.execute(
            text(
                "SELECT snaptrade_user_id, user_secret_enc "
                "FROM snaptrade_user_secrets WHERE user_id = :user_id"
            ),
            {"user_id": str(user[0]["id"])},
        ).mappings().first()
    if not secret:
        return None
    client = (
        SnapTrade(auth=SnapTradeAuth.commercial_api_key(
            consumer_key=settings.SNAPTRADE_CONSUMER_KEY,
            client_id=settings.SNAPTRADE_CLIENT_ID,
        ))
        if SnapTradeAuth is not None
        else SnapTrade(
            consumer_key=settings.SNAPTRADE_CONSUMER_KEY,
            client_id=settings.SNAPTRADE_CLIENT_ID,
        )
    )
    user_secret = decrypt_token(secret["user_secret_enc"])
    authorizations = client.connections.list_brokerage_authorizations(
        user_id=secret["snaptrade_user_id"], user_secret=user_secret
    )
    numbers: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    brokerage_ids: set[str] = set()
    for raw in authorizations.body or []:
        item = _plain(raw)
        if item.get("disabled") is not False:
            continue
        brokerage = _plain(item.get("brokerage") or {})
        brokerage_name = brokerage.get("name") or item.get("brokerage_name")
        if re.sub(r"[^a-z0-9]", "", str(brokerage_name or "").lower()) not in {
            "interactivebrokers", "interactivebrokersllc",
        }:
            continue
        authorization_id = str(item.get("id") or "").strip()
        brokerage_id = str(
            brokerage.get("id") or brokerage.get("slug") or item.get("brokerage_id") or ""
        ).strip()
        if not authorization_id or not brokerage_id:
            continue
        response = client.connections.list_brokerage_authorization_accounts(
            authorization_id=authorization_id,
            user_id=secret["snaptrade_user_id"],
            user_secret=user_secret,
        )
        for raw_account in response.body or []:
            account = _plain(raw_account)
            provider_account_id = str(account.get("id") or "").strip()
            number = str(account.get("number") or account.get("account_number") or "").strip()
            if provider_account_id and number:
                pairs.add((provider_account_id, authorization_id))
                numbers.add(number)
        brokerage_ids.add(brokerage_id)
    if not numbers or not pairs or not brokerage_ids:
        return None
    return {
        "schema_version": "1.0",
        "source_provider": "SnapTrade",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "canonical_brokerage_ids": sorted(brokerage_ids),
        "account_authorization_pairs": [
            {"provider_account_id": account, "authorization_id": authorization}
            for account, authorization in sorted(pairs)
        ],
        "native_account_numbers": sorted(numbers),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export authenticated SnapTrade account scope")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--email")
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    try:
        from dotenv import load_dotenv
        parents = pathlib.Path(__file__).resolve().parents
        env_root = parents[2] if len(parents) > 2 else pathlib.Path.cwd()
        load_dotenv(env_root / ".env")
    except ImportError:
        pass
    from app.db import get_engine

    profile_email = ""
    if args.owner_config.exists():
        profile_payload = json.loads(args.owner_config.read_text(encoding="utf-8"))
        profile_email = str(profile_payload.get("portfolio_lookup", {}).get("primary_email") or "")
    email = str(args.email or profile_email).strip().lower()
    if not email:
        print("owner email is required", file=sys.stderr)
        return 1
    payload = _provider_scope(get_engine(), email)
    if payload is None:
        print(json.dumps({"verified": False, "blockers": ["provider_scope_unavailable"]}))
        return 2
    args.json_out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(
        args.json_out,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        rendered = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()
        written = 0
        while written < len(rendered):
            written += os.write(descriptor, rendered[written:])
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)
    print(json.dumps({
        "verified": True,
        "account_count": len(payload["native_account_numbers"]),
        "authorization_pair_count": len(payload["account_authorization_pairs"]),
        "brokerage_count": len(payload["canonical_brokerage_ids"]),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
