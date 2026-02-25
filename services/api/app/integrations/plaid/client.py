# app/integrations/plaid/client.py
"""
Plaid Investments API client.
Wraps plaid-python SDK for link token creation, token exchange,
holdings fetch, and investment transactions fetch.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import plaid
from plaid.api import plaid_api
from plaid.model.country_code import CountryCode
from plaid.model.investments_holdings_get_request import InvestmentsHoldingsGetRequest
from plaid.model.investments_transactions_get_request import InvestmentsTransactionsGetRequest
from plaid.model.investments_transactions_get_request_options import (
    InvestmentsTransactionsGetRequestOptions,
)
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.products import Products

from ...core.config import settings

logger = logging.getLogger(__name__)

_ENV_MAP = {
    "sandbox": plaid.Environment.Sandbox,
    "production": plaid.Environment.Production,
    "development": plaid.Environment.Development,
}


def _client() -> plaid_api.PlaidApi:
    cfg = plaid.Configuration(
        host=_ENV_MAP.get(settings.PLAID_ENV, plaid.Environment.Sandbox),
        api_key={
            "clientId": settings.PLAID_CLIENT_ID,
            "secret": settings.PLAID_SECRET,
        },
    )
    return plaid_api.PlaidApi(plaid.ApiClient(cfg))


def create_link_token(user_id: str) -> str:
    """Create a Plaid Link token for the given user. Returns the link_token string."""
    request = LinkTokenCreateRequest(
        products=[Products("investments")],
        client_name="Invest Copilot",
        country_codes=[
            CountryCode("US"),
            CountryCode("GB"),
            CountryCode("CA"),
        ],
        language="en",
        user=LinkTokenCreateRequestUser(client_user_id=user_id),
    )
    response = _client().link_token_create(request)
    return response["link_token"]


def exchange_public_token(public_token: str) -> tuple[str, str]:
    """Exchange Plaid public_token for (access_token, item_id)."""
    request = ItemPublicTokenExchangeRequest(public_token=public_token)
    response = _client().item_public_token_exchange(request)
    return response["access_token"], response["item_id"]


def get_accounts(access_token: str) -> list[dict]:
    """Return list of account dicts for the given access_token."""
    from plaid.model.accounts_get_request import AccountsGetRequest
    response = _client().accounts_get(AccountsGetRequest(access_token=access_token))
    accounts = []
    for acct in response["accounts"]:
        accounts.append({
            "account_id": acct["account_id"],
            "name": acct.get("name") or acct.get("official_name") or "",
            "type": str(acct.get("type", "")),
            "subtype": str(acct.get("subtype", "")),
        })
    return accounts


def get_holdings(access_token: str) -> tuple[list[dict], dict[str, dict]]:
    """
    Fetch holdings from Plaid.
    Returns (holdings_list, securities_dict) where securities_dict is keyed by security_id.
    Each holding dict has: security_id, account_id, quantity, institution_price, cost_basis.
    """
    request = InvestmentsHoldingsGetRequest(access_token=access_token)
    response = _client().investments_holdings_get(request)

    securities: dict[str, dict] = {}
    for sec in response["securities"]:
        securities[sec["security_id"]] = {
            "security_id": sec["security_id"],
            "ticker_symbol": sec.get("ticker_symbol"),
            "name": sec.get("name"),
            "type": str(sec.get("type", "")),
        }

    holdings = []
    for h in response["holdings"]:
        holdings.append({
            "security_id": h["security_id"],
            "account_id": h["account_id"],
            "quantity": float(h.get("quantity") or 0),
            "institution_price": float(h.get("institution_price") or 0),
            "cost_basis": float(h.get("cost_basis") or 0) if h.get("cost_basis") is not None else None,
        })
    return holdings, securities


def get_investment_transactions(
    access_token: str,
    start_date: date,
    end_date: date,
) -> list[dict]:
    """
    Fetch all investment transactions between start_date and end_date (handles pagination).
    Returns list of transaction dicts with: investment_transaction_id, account_id, security_id,
    date, type, subtype, quantity, price, amount.
    """
    all_txns: list[dict] = []
    offset = 0
    page_size = 500

    while True:
        options = InvestmentsTransactionsGetRequestOptions(offset=offset, count=page_size)
        request = InvestmentsTransactionsGetRequest(
            access_token=access_token,
            start_date=start_date,
            end_date=end_date,
            options=options,
        )
        response = _client().investments_transactions_get(request)
        txns = response["investment_transactions"]
        for t in txns:
            all_txns.append({
                "investment_transaction_id": t["investment_transaction_id"],
                "account_id": t["account_id"],
                "security_id": t.get("security_id"),
                "date": str(t["date"]),
                "type": str(t.get("type", "")),
                "subtype": str(t.get("subtype", "")),
                "quantity": float(t.get("quantity") or 0),
                "price": float(t.get("price") or 0),
                "amount": float(t.get("amount") or 0),
            })

        total = response["total_investment_transactions"]
        offset += len(txns)
        if offset >= total:
            break

    return all_txns
