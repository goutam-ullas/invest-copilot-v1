# app/integrations/schwab/client.py
"""
Schwab Trader API client using direct HTTP (requests).
Implements OAuth2 PKCE flow and trading account data endpoints.
"""
from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import requests

from ...core.config import settings

logger = logging.getLogger(__name__)

_AUTH_BASE = "https://api.schwabapi.com/v1/oauth"
_API_BASE = "https://api.schwabapi.com/trader/v1"


def _basic_auth() -> str:
    raw = f"{settings.SCHWAB_CLIENT_ID}:{settings.SCHWAB_CLIENT_SECRET}"
    return base64.b64encode(raw.encode()).decode()


def get_auth_url(state: str) -> str:
    """Return the Schwab OAuth2 authorization URL for the user to visit."""
    params = {
        "client_id": settings.SCHWAB_CLIENT_ID,
        "redirect_uri": settings.SCHWAB_REDIRECT_URI,
        "response_type": "code",
        "scope": "readonly",
        "state": state,
    }
    return f"{_AUTH_BASE}/authorize?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    """Exchange authorization code for tokens. Returns dict with access_token, refresh_token, expires_in."""
    resp = requests.post(
        f"{_AUTH_BASE}/token",
        headers={
            "Authorization": f"Basic {_basic_auth()}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.SCHWAB_REDIRECT_URI,
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def refresh_access_token(refresh_token: str) -> dict:
    """Refresh an expired access token. Returns dict with access_token, expires_in."""
    resp = requests.post(
        f"{_AUTH_BASE}/token",
        headers={
            "Authorization": f"Basic {_basic_auth()}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def get_accounts(access_token: str) -> list[dict]:
    """Return list of account dicts: {accountNumber, accountNumberHash, type}."""
    resp = requests.get(
        f"{_API_BASE}/accounts/accountNumbers",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    accounts = []
    for item in data:
        accounts.append({
            "accountNumber": item.get("accountNumber", ""),
            "accountNumberHash": item.get("hashValue", ""),
            "type": "",
        })
    return accounts


def get_positions(access_token: str, account_hash: str) -> list[dict]:
    """Return raw position list for the given account hash."""
    resp = requests.get(
        f"{_API_BASE}/accounts/{account_hash}",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"fields": "positions"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return data.get("securitiesAccount", {}).get("positions", [])


def get_transactions(
    access_token: str,
    account_hash: str,
    start_date: str,
    end_date: str,
) -> list[dict]:
    """
    Fetch transactions for an account. start_date/end_date are ISO date strings (YYYY-MM-DD).
    Returns raw transaction list.
    """
    resp = requests.get(
        f"{_API_BASE}/accounts/{account_hash}/transactions",
        headers={"Authorization": f"Bearer {access_token}"},
        params={
            "startDate": f"{start_date}T00:00:00.000Z",
            "endDate": f"{end_date}T23:59:59.999Z",
            "types": "TRADE",
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json() or []
